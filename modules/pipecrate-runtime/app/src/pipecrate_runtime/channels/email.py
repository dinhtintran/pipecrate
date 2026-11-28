"""Email through any SMTP server (company mail server, Gmail, Microsoft 365, SES ...)."""

from __future__ import annotations

import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from pipecrate_runtime.channels import TIMEOUT, DeliveryError, Message, merged_secret, validate
from pipecrate_runtime.connectors import Check, ConfigError, TestResult, clean, explain
from pipecrate_runtime.connectors import Field as FormField
from pipecrate_runtime.settings import Settings

_HOST = r"^[A-Za-z0-9]([A-Za-z0-9.\-]{0,251}[A-Za-z0-9])?$|^\[?[0-9A-Fa-f:.]+\]?$"
EMAIL_RE = re.compile(r"^[^@\s,;<>\"]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,63}$")
MAX_RECIPIENTS = 20

HINTS = {
    "host": "Enter the SMTP server's host name, such as smtp.gmail.com.",
    "port": "Enter a port between 1 and 65535 (usually 587, or 465 for SSL).",
    "security": "Choose one of: starttls, ssl, none.",
    "username": "Up to 254 characters.",
}


class EmailConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(max_length=253, pattern=_HOST)
    port: int = Field(default=587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str | None = Field(default=None, max_length=254)
    sender: str
    recipients: str

    @field_validator("sender")
    @classmethod
    def _sender(cls, value: str) -> str:
        value = value.strip()
        if not EMAIL_RE.match(value):
            raise ValueError("Enter one email address, such as pipecrate@example.com.")
        return value

    @field_validator("recipients")
    @classmethod
    def _recipients(cls, value: str) -> str:
        found = [v for v in re.split(r"[,;\s]+", value) if v]
        bad = [v for v in found if not EMAIL_RE.match(v)]
        if bad:
            raise ValueError(f"{bad[0]!r} is not an email address.")
        if not found:
            raise ValueError("Enter at least one email address.")
        if len(found) > MAX_RECIPIENTS:
            raise ValueError(f"Up to {MAX_RECIPIENTS} addresses.")
        return ", ".join(dict.fromkeys(found))

    @model_validator(mode="after")
    def _plain_login(self) -> EmailConfig:
        self.username = (self.username or "").strip() or None
        if self.security == "none" and self.username:
            raise ValueError("security: use STARTTLS or SSL to send a password")
        return self


class EmailChannel:
    id = "email"
    title = "Email"
    description = "Send messages through your SMTP mail server."
    fields = (
        FormField("host", "SMTP server", required=True, placeholder="smtp.gmail.com"),
        FormField("port", "Port", kind="number", default=587),
        FormField("security", "Security", kind="select", default="starttls",
                  options=("starttls", "ssl", "none"),
                  help="starttls for port 587, ssl for port 465. none only on a trusted "
                       "network."),
        FormField("username", "Username", placeholder="pipecrate@example.com",
                  help="Leave blank if the server needs no sign-in."),
        FormField("password", "Password", kind="password", secret=True,
                  help="For Gmail or Microsoft 365, create an app password."),
        FormField("sender", "From", required=True, placeholder="pipecrate@example.com"),
        FormField("recipients", "To", required=True, placeholder="data-team@example.com",
                  help="One or more addresses, separated by commas."),
    )

    def parse(self, config: dict, secret: dict | None, stored_secret: dict | None,
              settings: Settings) -> tuple[dict, dict | None]:
        try:
            parsed = validate(EmailConfig, config, HINTS)
        except ConfigError as exc:
            if exc.fields.get("_", "").startswith("security:"):
                exc.fields.pop("_")
                exc.fields["security"] = "Use STARTTLS or SSL to send a password."
            raise
        merged = merged_secret(secret, stored_secret)
        if parsed["username"] and not merged.get("password"):
            raise ConfigError({"password": "Required when a username is set."})
        if not parsed["username"]:
            return parsed, None
        return parsed, {"password": str(merged["password"])[:1024]}

    def target(self, config: dict) -> str:
        return f"{config['recipients']} via {config['host']}"

    def secrets(self, config: dict, secret: dict | None, settings: Settings) -> list[str]:
        return [(secret or {}).get("password", "")]

    def test(self, config: dict, secret: dict | None, settings: Settings) -> TestResult:
        password = (secret or {}).get("password", "")
        checks: list[Check] = []
        try:
            with _connect(config) as smtp:
                checks.append(Check("connect", "Reach the mail server", True,
                                    f"Connected to {config['host']}:{config['port']}"
                                    + (" over TLS." if config["security"] != "none" else ".")))
                if config.get("username"):
                    smtp.login(config["username"], password)
                    checks.append(Check("login", "Sign in", True,
                                        f"Signed in as {config['username']}."))
        except smtplib.SMTPAuthenticationError as exc:
            checks.append(Check("login", "Sign in", False,
                                "Wrong username or password. "
                                + clean(_smtp_text(exc), [password])))
        except (OSError, smtplib.SMTPException) as exc:
            detail = explain(str(exc) or type(exc).__name__, config["host"], config["port"],
                             [password])
            checks.append(Check("connect" if not checks else "login",
                                "Reach the mail server" if not checks else "Sign in",
                                False, detail))
        return TestResult(all(c.ok for c in checks), checks)

    def send(self, config: dict, secret: dict | None, message: Message) -> None:
        email = EmailMessage()
        email["Subject"] = message.subject
        email["From"] = config["sender"]
        email["To"] = config["recipients"]
        email["Date"] = formatdate(localtime=False)
        email["Message-ID"] = make_msgid(domain=config["sender"].rsplit("@", 1)[-1])
        email.set_content(message.text + (f"\n\nOpen: {message.url}" if message.url else "")
                          + "\n\n-- \nSent by PipeCrate.\n")
        password = (secret or {}).get("password", "")
        try:
            with _connect(config) as smtp:
                if config.get("username"):
                    smtp.login(config["username"], password)
                smtp.send_message(email)
        except (OSError, smtplib.SMTPException) as exc:
            raise DeliveryError(clean(_smtp_text(exc), [password])) from exc


def _connect(config: dict) -> smtplib.SMTP:
    context = ssl.create_default_context()
    if config["security"] == "ssl":
        return smtplib.SMTP_SSL(config["host"], config["port"], timeout=TIMEOUT,
                                context=context)
    smtp = smtplib.SMTP(config["host"], config["port"], timeout=TIMEOUT)
    try:
        smtp.ehlo()
        if config["security"] == "starttls":
            smtp.starttls(context=context)
            smtp.ehlo()
    except BaseException:
        smtp.close()
        raise
    return smtp


def _smtp_text(exc: BaseException) -> str:
    if isinstance(exc, smtplib.SMTPResponseException):
        error = exc.smtp_error
        text = error.decode("utf-8", "replace") if isinstance(error, bytes) else str(error)
        return f"{exc.smtp_code} {text}"
    return str(exc) or type(exc).__name__
