"""Python sessions of notebooks: Jupyter kernels run by Jupyter Kernel Gateway.

Each (notebook, user) pair gets its own kernel, started on its first Python cell. The app
sends code over the kernel's websocket and turns the replies into cell outputs. A kernel
gets a random token at start; its sql() helper sends that token back to the app, which
runs the query read-only (see routes/notebooks.py). Tokens live in memory only, so the
app stops every kernel when it starts.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field

from pipecrate.settings import Notebooks

log = logging.getLogger(__name__)
TABLE_MIME = "application/vnd.pipecrate.table+json"
IMAGE_MIMES = ("image/png", "image/jpeg", "image/svg+xml")
MAX_OUTPUT = 4_000_000  # characters of output kept per run (images included)
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
STOPPED = ("The Python session stopped while running (often because it ran out of memory). "
           "Its variables are gone; run the cells again.")


class GatewayError(Exception):
    """The kernel gateway could not be reached or refused a request."""


class KernelGone(Exception):
    """The kernel no longer exists (stopped after being idle, or the gateway restarted)."""


class Gateway:
    """REST and websocket client of Jupyter Kernel Gateway."""

    def __init__(self, config: Notebooks, timeout: float = 15):
        self.url = config.gateway_url
        self.headers = {"Authorization": f"token {config.gateway_token}"}
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST"
                                                                   else None)
        request = urllib.request.Request(
            self.url + path, data=data, method=method,
            headers={**self.headers, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise KernelGone() from exc
            reason = _reason(exc)
            if exc.code == 403 and "maximum" in reason.lower():
                raise GatewayError("Too many Python sessions are open. Restart or close "
                                   "Python in notebooks you are not using.") from exc
            raise GatewayError(f"The Python service refused the request: {reason}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise GatewayError(f"The Python service is not reachable: {exc}") from exc
        return json.loads(raw) if raw else None

    def start(self) -> str:
        return self._call("POST", "/api/kernels", {"name": "python3"})["id"]

    def kernels(self) -> list[str]:
        return [k["id"] for k in self._call("GET", "/api/kernels") or []]

    def interrupt(self, kernel_id: str) -> None:
        self._call("POST", f"/api/kernels/{kernel_id}/interrupt")

    def shutdown(self, kernel_id: str) -> None:
        with contextlib.suppress(KernelGone):
            self._call("DELETE", f"/api/kernels/{kernel_id}")

    def execute(self, kernel_id: str, code: str, silent: bool = False) -> dict:
        """Run code and wait until the kernel is idle again. Returns the cell output."""
        from websockets.exceptions import ConnectionClosed, InvalidStatus
        from websockets.sync.client import connect

        ws_url = re.sub(r"^http", "ws", self.url) + f"/api/kernels/{kernel_id}/channels"
        message_id = uuid.uuid4().hex
        output = Output()
        started = time.monotonic()
        try:
            with connect(ws_url, additional_headers=self.headers, open_timeout=self.timeout,
                         max_size=2 ** 27, close_timeout=2) as ws:
                ws.send(json.dumps(_execute_request(message_id, code, silent)))
                while not output.done:
                    output.add(json.loads(ws.recv()), message_id)
        except InvalidStatus as exc:
            if exc.response.status_code == 404:
                raise KernelGone() from exc
            raise GatewayError(f"The Python service refused the request: {exc}") from exc
        except ConnectionClosed:
            output.fail(STOPPED)
        except OSError as exc:
            raise GatewayError(f"The Python service is not reachable: {exc}") from exc
        return output.result(round((time.monotonic() - started) * 1000))


def _reason(exc: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(exc.read()).get("message") or exc.reason)
    except (ValueError, AttributeError):
        return str(exc.reason)


def _execute_request(message_id: str, code: str, silent: bool) -> dict:
    return {"header": {"msg_id": message_id, "username": "pipecrate", "session": message_id,
                       "msg_type": "execute_request", "version": "5.3"},
            "parent_header": {}, "metadata": {}, "channel": "shell", "buffers": [],
            "content": {"code": code, "silent": silent, "store_history": not silent,
                        "user_expressions": {}, "allow_stdin": False, "stop_on_error": True}}


class Output:
    """Collects the kernel messages of one execution into the cell output format.

    Items: stream {name, text}, text {text}, table {columns, rows, rowCount, truncated},
    image {mime, data}, error {ename, evalue, traceback}.
    """

    def __init__(self):
        self.items: list[dict] = []
        self.status = "ok"
        self.count: int | None = None
        self.size = 0
        self.truncated = False
        self.done = False
        # Idle (iopub) and the reply (shell) come on different channels, in either order.
        self._idle = self._replied = False

    def add(self, message: dict, message_id: str) -> None:
        kind = message.get("msg_type")
        content = message.get("content") or {}
        if kind == "status" and content.get("execution_state") in ("restarting", "dead"):
            self.fail(STOPPED)
            return
        if (message.get("parent_header") or {}).get("msg_id") != message_id:
            return
        if kind == "status" and content.get("execution_state") == "idle":
            self._idle = True
            self.done = self._replied
        elif kind == "execute_reply":
            self.status = content.get("status", "ok")
            self.count = content.get("execution_count")
            self._replied = True
            self.done = self._idle
        elif kind == "stream":
            self._stream(content.get("name", "stdout"), content.get("text", ""))
        elif kind in ("execute_result", "display_data"):
            item = _display(content.get("data") or {})
            if item:
                self._keep(item, len(json.dumps(item)))
        elif kind == "error":
            self.status = "error"
            traceback = ANSI.sub("", "\n".join(content.get("traceback") or []))
            self._keep({"type": "error", "ename": content.get("ename", "Error"),
                        "evalue": content.get("evalue", ""), "traceback": traceback[-20000:]},
                       min(len(traceback), 20000))
        elif kind == "clear_output":
            self.items, self.size = [], 0

    def fail(self, text: str) -> None:
        self.status, self.done = "error", True
        self.items.append({"type": "error", "ename": "Python stopped", "evalue": text,
                           "traceback": ""})

    def _stream(self, name: str, text: str) -> None:
        last = self.items[-1] if self.items else None
        if last and last["type"] == "stream" and last["name"] == name:
            if self._room(len(text)):
                last["text"] += text
                self.size += len(text)
        else:
            self._keep({"type": "stream", "name": name, "text": text}, len(text))

    def _room(self, size: int) -> bool:
        if self.truncated:
            return False
        if self.size + size > MAX_OUTPUT:
            self.truncated = True
            self.items.append({"type": "stream", "name": "stderr",
                               "text": "\n[More output was produced; only the first part is "
                                       "shown.]\n"})
            return False
        return True

    def _keep(self, item: dict, size: int) -> None:
        if self._room(size):
            self.items.append(item)
            self.size += size

    def result(self, elapsed_ms: int) -> dict:
        return {"status": self.status, "executionCount": self.count, "items": self.items,
                "elapsedMs": elapsed_ms}


def _display(data: dict) -> dict | None:
    table = data.get(TABLE_MIME)
    if isinstance(table, dict) and isinstance(table.get("columns"), list) \
            and isinstance(table.get("rows"), list):
        return {"type": "table", "columns": table["columns"], "rows": table["rows"],
                "rowCount": table.get("rowCount", len(table["rows"])),
                "truncated": bool(table.get("truncated"))}
    for mime in IMAGE_MIMES:
        value = data.get(mime)
        if isinstance(value, str) and value:
            if mime == "image/svg+xml":
                import base64

                value = base64.b64encode(value.encode()).decode()
            return {"type": "image", "mime": mime, "data": value.replace("\n", "")}
    text = data.get("text/plain")
    return {"type": "text", "text": text} if isinstance(text, str) else None


@dataclass
class Session:
    kernel_id: str
    token: str
    notebook_id: int
    user_id: int
    lock: threading.Lock = field(default_factory=threading.Lock)
    busy: bool = False
    started_at: float = field(default_factory=time.time)


class Kernels:
    """The Python sessions of the app, one per (notebook, user)."""

    def __init__(self, config: Notebooks | None, gateway: Gateway | None = None):
        self.gateway = gateway or (Gateway(config) if config else None)
        self._sessions: dict[tuple[int, int], Session] = {}
        self._gates: dict[tuple[int, int], threading.Lock] = {}  # one per session being made
        self._mutex = threading.Lock()

    @property
    def available(self) -> bool:
        return self.gateway is not None

    def reset(self) -> None:
        """Stop kernels left by an earlier app process (their tokens are lost)."""
        if not self.gateway:
            return
        try:
            for kernel_id in self.gateway.kernels():
                self.gateway.shutdown(kernel_id)
        except GatewayError:
            pass

    def by_token(self, token: str) -> Session | None:
        with self._mutex:
            for session in self._sessions.values():
                if secrets.compare_digest(session.token, token):
                    return session
        return None

    def status(self, notebook_id: int, user_id: int) -> dict:
        session = self._sessions.get((notebook_id, user_id))
        state = "off" if session is None else "busy" if session.busy else "idle"
        return {"available": self.available, "state": state}

    def execute(self, notebook_id: int, user_id: int, code: str) -> dict:
        session, fresh = self._session(notebook_id, user_id)
        restarted = False
        with session.lock:
            session.busy = True
            try:
                try:
                    result = self.gateway.execute(session.kernel_id, code)
                except KernelGone:
                    # Stopped after being idle; start a new one and say so.
                    self._forget(session)
                    session, fresh = self._session(notebook_id, user_id)
                    restarted = True
                    result = self.gateway.execute(session.kernel_id, code)
            finally:
                session.busy = False
        result["session"] = "restarted" if restarted else "new" if fresh else "same"
        return result

    def interrupt(self, notebook_id: int, user_id: int) -> bool:
        session = self._sessions.get((notebook_id, user_id))
        if session is None or not session.busy:
            return False
        try:
            self.gateway.interrupt(session.kernel_id)
        except KernelGone:
            self._forget(session)
        return True

    def stop(self, notebook_id: int, user_id: int | None = None) -> None:
        """Stop the session of one user, or of everyone when user_id is None."""
        with self._mutex:
            doomed = [s for (n, u), s in self._sessions.items()
                      if n == notebook_id and (user_id is None or u == user_id)]
            for session in doomed:
                del self._sessions[(session.notebook_id, session.user_id)]
        for session in doomed:
            self.gateway.shutdown(session.kernel_id)

    def revoke_user(self, user_id: int) -> None:
        """Forget the user's tokens before attempting to shut down their kernels."""
        with self._mutex:
            doomed = [key for key in self._sessions if key[1] == user_id]
            sessions = [self._sessions.pop(key) for key in doomed]
        for session in sessions:
            try:
                self.gateway.shutdown(session.kernel_id)
            except GatewayError:
                log.warning("Could not stop a revoked notebook kernel", exc_info=True)

    def _session(self, notebook_id: int, user_id: int) -> tuple[Session, bool]:
        if not self.gateway:
            raise GatewayError("Python is not set up on this platform.")
        key = (notebook_id, user_id)
        with self._mutex:
            session = self._sessions.get(key)
            if session is not None:
                return session, False
            gate = self._gates.setdefault(key, threading.Lock())
        # Starting a kernel can take seconds. Only callers wanting the same session wait for
        # it; by_token() (sql() of other kernels), status() and stop() are never blocked.
        with gate:
            with self._mutex:
                session = self._sessions.get(key)
                if session is not None:  # another caller created it while this one waited
                    return session, False
            kernel_id = self.gateway.start()
            session = Session(kernel_id, secrets.token_urlsafe(32), notebook_id, user_id)
            # Nobody runs code in the kernel before it knows its token: later callers get
            # the session at once and wait on its lock in execute().
            session.lock.acquire()
            with self._mutex:
                self._sessions[key] = session
        try:
            setup = self.gateway.execute(
                kernel_id, f"__import__('pipecrate_notebook')._configure({session.token!r})",
                silent=True)
        except (GatewayError, KernelGone):
            setup = {"status": "error"}
        finally:
            session.lock.release()
        if setup["status"] != "ok":
            self.stop(notebook_id, user_id)
            raise GatewayError("The Python session could not be prepared.")
        return session, True

    def _forget(self, session: Session) -> None:
        with self._mutex:
            key = (session.notebook_id, session.user_id)
            if self._sessions.get(key) is session:
                del self._sessions[key]
