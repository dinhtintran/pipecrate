"""Failure notifications: message every channel when a connection starts failing, and once
more when it works again.

Repeated failures send nothing new, so a connection that fails every 15 minutes does not
flood the chat. Cancelled and skipped runs are ignored. Delivery happens on a background
thread so a slow mail server never holds up the runner; each channel records its last
delivery and error.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from sqlalchemy import select

from pipecrate.channels import DeliveryError, Message
from pipecrate.channels import registry as channel_types
from pipecrate.db import (
    Connection,
    Database,
    NotificationChannel,
    Run,
    Transformation,
    utcnow,
)
from pipecrate.security import Vault
from pipecrate.settings import Settings

log = logging.getLogger("pipecrate.notifier")
FINISHED = ("succeeded", "failed")
MAX_ERROR = 600
Submit = Callable[[Callable[[], None]], object]


class Notifier:
    def __init__(self, settings: Settings, db: Database, *, submit: Submit | None = None):
        self.settings, self.db = settings, db
        self._vault = Vault(settings.secret_key)
        self._pool: ThreadPoolExecutor | None = None
        self._submit = submit or self._background

    def _background(self, job: Callable[[], None]) -> object:
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pipecrate-notify")
        return self._pool.submit(job)

    def close(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)

    # -- deciding -----------------------------------------------------------------------

    def run_finished(self, run_id: int) -> None:
        """Called once a run has its final status. Never raises."""
        try:
            message = self.message_for(run_id)
            if message is not None:
                self._submit(lambda: self.deliver(message))
        except Exception:  # noqa: BLE001 - notifications must not break the runner
            log.exception("could not prepare the notification for run %s", run_id)

    def message_for(self, run_id: int) -> Message | None:
        with self.db.session() as session:
            run = session.get(Run, run_id)
            if run is None or run.status not in FINISHED:
                return None
            if run.connection_id is not None:
                same_owner = Run.connection_id == run.connection_id
                label = "Connection"
                name = session.get(Connection, run.connection_id).name
            else:
                same_owner = Run.transformation_id == run.transformation_id
                label = "Transformation"
                name = session.get(Transformation, run.transformation_id).name
            previous = session.scalar(
                select(Run.status).where(same_owner, Run.id < run.id,
                                         Run.status.in_(FINISHED))
                .order_by(Run.id.desc()).limit(1))
            if run.status == "failed" and previous != "failed":
                return self._failed(run, label, name)
            if run.status == "succeeded" and previous == "failed":
                return self._recovered(run, label, name)
        return None

    def _failed(self, run: Run, label: str, name: str) -> Message:
        error = (run.error or "No error message was recorded.")[:MAX_ERROR]
        return Message(
            subject=f"PipeCrate: {name} failed",
            text=(f"{label} \"{name}\" failed.\n"
                  f"Run #{run.id} ({_trigger(run.trigger)}) at {self._local(run.finished_at)}.\n"
                  f"Error: {error}\n\n"
                  "You will get one more message when it works again."),
            url=self._link(run.id))

    def _recovered(self, run: Run, label: str, name: str) -> Message:
        rows = run.rows_loaded or 0
        verb = "loaded" if label == "Connection" else "wrote"
        return Message(
            subject=f"PipeCrate: {name} works again",
            text=(f"{label} \"{name}\" works again.\n"
                  f"Run #{run.id} ({_trigger(run.trigger)}) at {self._local(run.finished_at)} "
                  f"{verb} {rows:,} row{'' if rows == 1 else 's'}."),
            url=self._link(run.id), ok=True)

    def test_message(self) -> Message:
        return Message(subject="PipeCrate: test message",
                       text=("This channel works. PipeCrate will post here when a connection "
                             "starts failing, and when it works again."),
                       url=self._link(None), ok=True)

    def _local(self, moment: datetime | None) -> str:
        moment = moment or utcnow()
        return moment.astimezone(self.settings.tz).strftime("%Y-%m-%d %H:%M ") \
            + self.settings.timezone

    def _link(self, run_id: int | None) -> str | None:
        base = self.settings.public_url
        if not base:
            return None
        return f"{base}/#/runs/{run_id}" if run_id else f"{base}/"

    # -- delivering ---------------------------------------------------------------------

    def deliver(self, message: Message) -> None:
        with self.db.session() as session:
            ids = session.scalars(select(NotificationChannel.id)
                                  .order_by(NotificationChannel.id)).all()
        for channel_id in ids:
            self.send(channel_id, message)

    def send(self, channel_id: int, message: Message) -> str | None:
        """Send to one channel and record the outcome. Returns the error, or None."""
        with self.db.session() as session:
            row = session.get(NotificationChannel, channel_id)
            if row is None:
                return "Channel not found."
            type_id, config, name = row.type, dict(row.config), row.name
            secret = self._vault.decrypt(row.secret) if row.secret else None
        kind = channel_types().get(type_id)
        error = None
        if kind is None:
            error = f"Unknown channel type {type_id!r}."
        else:
            try:
                kind.send(config, secret, message)
            except DeliveryError as exc:
                error = str(exc) or "Delivery failed."
            except Exception as exc:  # noqa: BLE001 - report anything as a failed delivery
                error = f"Delivery failed: {type(exc).__name__}"
                log.exception("sending to channel %s failed", name)
        if error:
            log.warning("notification to %s failed: %s", name, error)
        with self.db.session() as session:
            row = session.get(NotificationChannel, channel_id)
            if row is not None:
                row.last_sent_at, row.last_send_error = utcnow(), error
        return error


def _trigger(trigger: str) -> str:
    return {"manual": "Run now", "schedule": "scheduled",
            "connection": "after its connection"}.get(trigger, trigger)
