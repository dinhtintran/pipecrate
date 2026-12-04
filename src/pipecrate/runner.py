"""Background dispatcher: starts queued runs as worker processes and collects their logs.

One thread in the web app polls the `runs` table. A run is claimed atomically
(queued -> running), then `python -m pipecrate.worker <id>` runs it with stdout and
stderr written to a log file. When the process exits, the log (secrets masked, last
LOG_LIMIT characters) is stored on the run. If the worker died without recording an
outcome, the run is marked failed. On startup, runs left "running" by a previous process
are failed (they were interrupted); queued runs simply start.

Each tick also queues scheduled runs (scheduler.py). Cancelling a running run sends SIGTERM
to the worker's process group, then SIGKILL if it is still alive after KILL_GRACE seconds.
When a run reaches its final status, the notifier decides whether to send a message.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select, update

from pipecrate import scheduler
from pipecrate.db import Connection, Database, Destination, Run, Source, utcnow
from pipecrate.destinations import registry as destination_types
from pipecrate.notifier import Notifier
from pipecrate.security import Vault
from pipecrate.settings import Settings
from pipecrate.sources import registry as source_types

log = logging.getLogger("pipecrate.runner")
LOG_LIMIT = 512 * 1024
KILL_GRACE = 15.0
Launcher = Callable[[int, Path], subprocess.Popen]
Killer = Callable[[subprocess.Popen, int], None]


def default_launcher(run_id: int, log_path: Path) -> subprocess.Popen:
    with log_path.open("ab") as out:
        return subprocess.Popen([sys.executable, "-m", "pipecrate.worker", str(run_id)],
                                stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                env=os.environ.copy(), start_new_session=True)


# The platform runs on Linux. Windows (where developers may run the tests) has neither
# SIGKILL nor process groups: there, stopping and killing both end the worker process.
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)


def default_kill(process: subprocess.Popen, sig: int) -> None:
    """Signal the worker and anything it started (it leads its own process group)."""
    with contextlib.suppress(ProcessLookupError):
        if hasattr(os, "killpg"):
            os.killpg(process.pid, sig)
        elif sig == KILL:
            process.kill()
        else:
            process.terminate()


@dataclass
class _Active:
    process: subprocess.Popen
    log_path: Path
    kill_at: float | None = None


class Runner:
    def __init__(self, settings: Settings, db: Database, *, max_parallel: int = 2,
                 poll_seconds: float = 1.0, launcher: Launcher = default_launcher,
                 log_dir: Path | None = None, notifier: Notifier | None = None,
                 kill: Killer = default_kill):
        self.settings, self.db = settings, db
        self.max_parallel, self.poll_seconds = max_parallel, poll_seconds
        self._launch, self._kill = launcher, kill
        self.notifier = notifier
        self._vault = Vault(settings.secret_key)
        self._active: dict[int, _Active] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.log_dir = log_dir or Path(tempfile.gettempdir()) / "pipecrate-runs"

    # -- lifecycle --------------------------------------------------------------------

    def start(self) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.recover()
        scheduler.refresh(self.db, utcnow(), self.settings.tz)
        self._thread = threading.Thread(target=self._loop, name="pipecrate-runner",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self.notifier:
            self.notifier.close()

    def recover(self) -> None:
        with self.db.session() as session:
            interrupted = session.scalars(select(Run.id).where(Run.status == "running")).all()
            session.execute(update(Run).where(Run.id.in_(interrupted)).values(
                status="failed", finished_at=utcnow(),
                error="Interrupted: the app restarted while this run was in progress."))
        for run_id in interrupted:
            self._notify(run_id)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep dispatching whatever happens
                log.exception("runner tick failed")
            self._stop.wait(self.poll_seconds)

    # -- dispatching ------------------------------------------------------------------

    def tick(self) -> None:
        """Queue due scheduled runs, reap finished workers, then start queued runs while
        there is capacity."""
        scheduler.enqueue_due(self.db, utcnow(), self.settings.tz)
        with self._lock:
            for run_id, active in list(self._active.items()):
                code = active.process.poll()
                if code is not None:
                    self._finish(run_id, active, code)
                    del self._active[run_id]
                    self._notify(run_id)
                    self._chain(run_id)
                elif active.kill_at is not None and time.monotonic() >= active.kill_at:
                    log.warning("run %s ignored SIGTERM; killing it", run_id)
                    self._kill(active.process, KILL)
                    active.kill_at = time.monotonic() + KILL_GRACE
            while len(self._active) < self.max_parallel:
                run_id = self._claim()
                if run_id is None:
                    break
                log_path = self.log_dir / f"run-{run_id}.log"
                log_path.unlink(missing_ok=True)
                try:
                    self._active[run_id] = _Active(self._launch(run_id, log_path), log_path)
                except OSError as exc:
                    self._fail(run_id, f"Could not start the worker: {exc}")
                    self._notify(run_id)

    def terminate(self, run_id: int) -> bool:
        """Stop a running worker (the caller has already marked the run cancelled)."""
        with self._lock:
            active = self._active.get(run_id)
            if active is None:
                return False
            if active.kill_at is None:
                self._kill(active.process, signal.SIGTERM)
                active.kill_at = time.monotonic() + KILL_GRACE
            return True

    def _chain(self, run_id: int) -> None:
        """Queue the transformations that follow this run's connection."""
        try:
            scheduler.enqueue_after(self.db, run_id, utcnow())
        except Exception:  # noqa: BLE001 - one failure must not stop the other runs
            log.exception("could not queue the transformations after run %s", run_id)

    def _notify(self, run_id: int) -> None:
        if self.notifier:
            self.notifier.run_finished(run_id)

    def _claim(self) -> int | None:
        with self.db.session() as session:
            run_id = session.scalar(select(Run.id).where(Run.status == "queued")
                                    .order_by(Run.created_at, Run.id).limit(1))
            if run_id is None:
                return None
            claimed = session.execute(update(Run).where(Run.id == run_id,
                                                        Run.status == "queued")
                                      .values(status="running", started_at=utcnow()))
            return run_id if claimed.rowcount == 1 else None

    def _finish(self, run_id: int, active: _Active, code: int) -> None:
        text = self._read(active.log_path, run_id)
        active.log_path.unlink(missing_ok=True)
        with self.db.session() as session:
            run = session.get(Run, run_id)
            if run is None:  # connection deleted meanwhile
                return
            run.log = text
            if run.status == "running":
                run.status, run.finished_at = "failed", utcnow()
                run.error = f"The worker stopped unexpectedly (exit code {code})."

    def _fail(self, run_id: int, error: str) -> None:
        with self.db.session() as session:
            run = session.get(Run, run_id)
            run.status, run.finished_at, run.error = "failed", utcnow(), error

    # -- logs -------------------------------------------------------------------------

    def live_log(self, run_id: int) -> str | None:
        """The log of a run in progress, or None when it is not running here."""
        with self._lock:
            active = self._active.get(run_id)
        return self._read(active.log_path, run_id) if active else None

    def _read(self, path: Path, run_id: int) -> str:
        try:
            with path.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - LOG_LIMIT))
                text = fh.read().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""
        if size > LOG_LIMIT:
            text = "[earlier output truncated]\n" + text.split("\n", 1)[-1]
        for secret in self.secrets_for(run_id):
            text = text.replace(secret, "******")
        return text

    def secrets_for(self, run_id: int) -> list[str]:
        """Credential values of the run's source and destination (masked in logs)."""
        try:
            with self.db.session() as session:
                run = session.get(Run, run_id)
                connection = session.get(Connection, run.connection_id) \
                    if run and run.connection_id is not None else None
                if connection is None:
                    return []
                values: list[str] = []
                for row, types in ((session.get(Source, connection.source_id), source_types()),
                                   (session.get(Destination, connection.destination_id),
                                    destination_types())):
                    secret = self._vault.decrypt(row.secret) if row.secret else None
                    values += types[row.type].secrets(dict(row.config), secret, self.settings)
        except Exception:  # noqa: BLE001 - masking must never break log reading
            return []
        return sorted({v for v in values if v and len(v) >= 4}, key=len, reverse=True)
