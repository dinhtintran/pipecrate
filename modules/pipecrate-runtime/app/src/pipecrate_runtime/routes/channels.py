"""Channel actions beyond CRUD: send a test message, and find Telegram chats."""

# No `from __future__ import annotations`: FastAPI resolves route annotations at runtime.
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from pipecrate_runtime.channels.telegram import TelegramError, find_chats
from pipecrate_runtime.db import NotificationChannel
from pipecrate_runtime.deps import AppVault, Db, current_user
from pipecrate_runtime.notifier import Notifier
from pipecrate_runtime.routes.connectors import CHANNELS, connector_view

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def get_notifier(request: Request) -> Notifier:
    return request.app.state.notifier


AppNotifier = Annotated[Notifier, Depends(get_notifier)]


class ChatsIn(BaseModel):
    botToken: str = Field(default="", max_length=128)
    id: int | None = Field(default=None, description="Use this channel's stored token")


@router.post("/channels/{channel_id}/send-test")
def send_test(channel_id: int, db: Db, notifier: AppNotifier):
    """Post a test message now and report whether it was delivered."""
    with db.session() as session:
        if session.get(NotificationChannel, channel_id) is None:
            raise HTTPException(404, "Channel not found.")
    error = notifier.send(channel_id, notifier.test_message())
    with db.session() as session:
        view = connector_view(CHANNELS, session.get(NotificationChannel, channel_id))
    return {**view, "delivery": {"ok": error is None,
                                 "message": error or "Sent. Check the channel for it."}}


@router.post("/channels/telegram/chats")
def telegram_chats(body: ChatsIn, db: Db, vault: AppVault):
    """Chats that recently messaged the bot (send it any message first)."""
    token = body.botToken.strip()
    if not token and body.id is not None:
        with db.session() as session:
            row = session.get(NotificationChannel, body.id)
            if row is None or row.type != "telegram":
                raise HTTPException(404, "Channel not found.")
            token = (vault.decrypt(row.secret) or {}).get("botToken", "") if row.secret else ""
    if not token:
        raise HTTPException(422, {"message": "Enter the bot token first.",
                                  "fields": {"botToken": "Required."}})
    try:
        return find_chats(token)
    except TelegramError as exc:
        raise HTTPException(502, f"Telegram: {exc}") from exc
