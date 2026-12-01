"""Slack, through an incoming webhook of a Slack app in the user's own workspace."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from pipecrate.channels import DeliveryError, Message, merged_secret, post_json, validate
from pipecrate.connectors import Check, ConfigError, TestResult, clean
from pipecrate.connectors import Field as FormField
from pipecrate.settings import Settings

WEBHOOK_RE = re.compile(r"^https://hooks\.slack\.com/services/[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)+$")
# Answers to an empty payload that prove the webhook exists (nothing is posted).
EXISTS = ("no_text", "invalid_payload", "missing_text_or_fallback_or_attachments")
GONE = {"no_service": "The webhook was removed, or the URL is wrong.",
        "invalid_token": "The webhook URL is wrong.",
        "channel_not_found": "The webhook's channel no longer exists.",
        "channel_is_archived": "The webhook's channel is archived.",
        "no_active_hooks": "The webhook is turned off in the Slack app.",
        "action_prohibited": "A Slack admin blocked this webhook."}


class SlackConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: str = Field(default="", max_length=80)


class SlackChannel:
    id = "slack"
    title = "Slack"
    description = "Post to a Slack channel through an incoming webhook."
    fields = (
        FormField("webhookUrl", "Webhook URL", doc="slack-webhook",
                  kind="password", required=True, secret=True,
                  placeholder="https://hooks.slack.com/services/…",
                  help="In Slack: create an app, turn on Incoming Webhooks, add one for the "
                       "channel, and copy its URL."),
        FormField("channel", "Channel name", placeholder="#data-alerts",
                  help="For your reference only; the webhook decides the channel."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        parsed = validate(SlackConfig, config, {"channel": "Up to 80 characters."})
        parsed["channel"] = parsed["channel"].strip()
        url = str(merged_secret(secret, stored_secret).get("webhookUrl", "")).strip()
        if not url:
            raise ConfigError({"webhookUrl": "Required."})
        if not WEBHOOK_RE.match(url):
            raise ConfigError({"webhookUrl": "Paste an incoming webhook URL that starts with "
                                             "https://hooks.slack.com/services/."})
        return parsed, {"webhookUrl": url}

    def target(self, config: dict) -> str:
        return config.get("channel") or "Slack webhook"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("webhookUrl", "")]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        url = (secret or {}).get("webhookUrl", "")
        label = "Webhook exists"
        try:
            status, body = post_json(url, {})
        except OSError as exc:
            return TestResult(False, [Check("reach", "Reach Slack", False,
                                            clean(str(exc), [url]))])
        reach = Check("reach", "Reach Slack", True, "hooks.slack.com answered.")
        answer = body.strip()
        if status == 400 and answer in EXISTS:
            return TestResult(True, [reach, Check("webhook", label, True,
                                                  "The webhook is active. Use Send test "
                                                  "message to post to the channel.")])
        detail = GONE.get(answer, f"Slack answered {status}: {clean(answer, [url])[:200]}")
        return TestResult(False, [reach, Check("webhook", label, False, detail)])

    def send(self, config: dict, secret: dict | None, message: Message) -> None:
        url = (secret or {}).get("webhookUrl", "")
        icon = ":white_check_mark:" if message.ok else ":x:"
        text = f"{icon} *{_escape(message.subject)}*\n{_escape(message.text)}"
        if message.url:
            text += f"\n<{message.url}|Open in PipeCrate>"
        try:
            status, body = post_json(url, {"text": text, "unfurl_links": False})
        except OSError as exc:
            raise DeliveryError(clean(str(exc), [url])) from exc
        if status != 200:
            answer = body.strip()
            raise DeliveryError(GONE.get(answer, f"Slack answered {status}: "
                                                 f"{clean(answer, [url])[:200]}"))


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
