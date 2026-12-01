"""Telegram, through a bot the user creates with @BotFather."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict, Field

from pipecrate.channels import DeliveryError, Message, merged_secret, post_json, validate
from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

TOKEN_RE = re.compile(r"^\d{3,20}:[A-Za-z0-9_\-]{30,64}$")
API = "https://api.telegram.org/bot{token}/{method}"
MAX_TEXT = 4000


class TelegramConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chatId: str = Field(pattern=r"^(-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")


class TelegramError(RuntimeError):
    pass


def call(token: str, method: str, payload: dict | None = None) -> dict:
    """Call the Bot API. Returns `result`; raises TelegramError (token masked) or OSError."""
    try:
        status, body = post_json(API.format(token=token, method=method), payload or {})
    except OSError as exc:
        raise TelegramError(f"Cannot reach Telegram: {clean(str(exc), [token])}") from exc
    try:
        data = json.loads(body)
    except ValueError:
        data = {}
    if not data.get("ok"):
        description = data.get("description") or f"HTTP {status}"
        raise TelegramError(clean(str(description), [token]))
    return data["result"]


def find_chats(token: str) -> dict:
    """Chats that recently messaged the bot, so users need not look up a chat ID."""
    bot = call(token, "getMe")
    seen: dict[str, dict] = {}
    for update in call(token, "getUpdates", {"limit": 100, "timeout": 0}):
        for key in ("message", "channel_post", "my_chat_member", "edited_message"):
            chat = (update.get(key) or {}).get("chat")
            if chat:
                title = chat.get("title") or " ".join(
                    p for p in (chat.get("first_name"), chat.get("last_name")) if p) \
                    or chat.get("username") or str(chat["id"])
                seen.setdefault(str(chat["id"]), {"id": str(chat["id"]), "title": title,
                                                  "type": chat.get("type", "")})
    return {"bot": f"@{bot.get('username', '')}", "chats": list(seen.values())}


class TelegramChannel:
    id = "telegram"
    title = "Telegram"
    description = "Message a Telegram chat or group through your own bot."
    fields = (
        FormField("botToken", "Bot token", doc="telegram-bot",
                  kind="password", required=True, secret=True,
                  placeholder="123456789:AA…",
                  help="Create a bot with @BotFather in Telegram and copy the token it gives "
                       "you."),
        FormField("chatId", "Chat ID", required=True, placeholder="-1001234567890",
                  help="Send any message to the bot (or add it to a group), then press Find "
                       "chats."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        errors: dict[str, str] = {}
        try:
            parsed = validate(TelegramConfig,
                              {**config, "chatId": str(config.get("chatId") or "").strip()},
                              {"chatId": "A number such as -1001234567890, or @channelname."})
        except ConfigError as exc:
            errors.update(exc.fields)
        token = str(merged_secret(secret, stored_secret).get("botToken", "")).strip()
        if not token:
            errors["botToken"] = "Required."
        elif not TOKEN_RE.match(token):
            errors["botToken"] = "Paste the whole token from @BotFather, such as 123456789:AAE…"
        if errors:
            raise ConfigError(errors)
        return parsed, {"botToken": token}

    def target(self, config: dict) -> str:
        return f"Chat {config['chatId']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("botToken", "")]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        token = (secret or {}).get("botToken", "")
        checks: list[Check] = []
        try:
            bot = call(token, "getMe")
            checks.append(Check("bot", "Bot token", True, f"Signed in as @{bot['username']}."))
            chat = call(token, "getChat", {"chat_id": config["chatId"]})
            name = chat.get("title") or chat.get("first_name") or chat.get("username") \
                or config["chatId"]
            checks.append(Check("chat", "Bot can reach the chat", True, f"Found {name}."))
        except TelegramError as exc:
            text = str(exc)
            if not checks:
                if "unauthorized" in text.lower() or "not found" in text.lower():
                    text = f"Telegram does not know this token. ({text})"
                checks.append(Check("bot", "Bot token", False, text))
            else:
                checks.append(Check("chat", "Bot can reach the chat", False,
                                    f"{text}. Send the bot a message first, or add it to the "
                                    "group."))
        return TestResult(all(c.ok for c in checks), checks)

    def send(self, config: dict, secret: dict | None, message: Message) -> None:
        token = (secret or {}).get("botToken", "")
        icon = "✅" if message.ok else "❌"
        text = f"{icon} {message.subject}\n\n{message.text}"
        if message.url:
            text += f"\n\n{message.url}"
        try:
            call(token, "sendMessage", {"chat_id": config["chatId"], "text": text[:MAX_TEXT],
                                        "link_preview_options": {"is_disabled": True}})
        except TelegramError as exc:
            raise DeliveryError(str(exc)) from exc
