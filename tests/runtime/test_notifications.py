"""Notification channels (email, Slack, Telegram) and when messages are sent."""

from __future__ import annotations

import smtplib

import pytest

from pipecrate_runtime.channels import DeliveryError, Message, slack, telegram
from pipecrate_runtime.channels.email import EmailChannel
from pipecrate_runtime.channels.slack import SlackChannel
from pipecrate_runtime.channels.telegram import TelegramChannel
from pipecrate_runtime.connectors import Check, ConfigError, TestResult
from pipecrate_runtime.db import NotificationChannel, Run, utcnow
from pipecrate_runtime.notifier import Notifier

from runtime_helpers import (  # noqa: F401 - app_parts, setup are fixtures
    app_parts,
    new_connection,
    queue_run,
    setup,
)

HOOK = "https://hooks.slack.com/services/T000/B000/abcdefghijklmnop"
TOKEN = "123456789:AAE" + "x" * 32
EMAIL = {"host": "smtp.example.com", "port": 587, "security": "starttls",
         "username": "bot@example.com", "sender": "bot@example.com",
         "recipients": "a@example.com; b@example.com, a@example.com"}


# -- parsing --------------------------------------------------------------------------

def test_email_settings_are_validated(app_parts):
    _, _, settings = app_parts
    email = EmailChannel()
    config, secret = email.parse(EMAIL, {"password": "pw"}, None, settings)
    assert config["recipients"] == "a@example.com, b@example.com" and secret == {"password": "pw"}
    _, kept = email.parse(EMAIL, {"password": ""}, {"password": "old"}, settings)
    assert kept == {"password": "old"}
    for change, field in [({"recipients": "nobody"}, "recipients"),
                          ({"sender": "a@b"}, "sender"),
                          ({"security": "none"}, "security"),
                          ({"port": 0}, "port")]:
        with pytest.raises(ConfigError) as caught:
            email.parse({**EMAIL, **change}, {"password": "pw"}, None, settings)
        assert field in caught.value.fields
    with pytest.raises(ConfigError) as caught:
        email.parse(EMAIL, None, None, settings)
    assert caught.value.fields == {"password": "Required when a username is set."}
    no_login, none = email.parse({**EMAIL, "username": ""}, None, None, settings)
    assert no_login["username"] is None and none is None


def test_slack_and_telegram_settings_are_validated(app_parts):
    _, _, settings = app_parts
    _, secret = SlackChannel().parse({"channel": " #alerts "}, {"webhookUrl": HOOK}, None,
                                     settings)
    assert secret == {"webhookUrl": HOOK}
    for url in ("http://hooks.slack.com/services/T/B/x", "https://evil.example/services/T/B",
                "https://hooks.slack.com/triggers/T/1"):
        with pytest.raises(ConfigError):
            SlackChannel().parse({}, {"webhookUrl": url}, None, settings)
    config, secret = TelegramChannel().parse({"chatId": " -100123 "}, {"botToken": TOKEN},
                                             None, settings)
    assert config == {"chatId": "-100123"} and secret == {"botToken": TOKEN}
    with pytest.raises(ConfigError) as caught:
        TelegramChannel().parse({"chatId": "me"}, {"botToken": "nope"}, None, settings)
    assert set(caught.value.fields) == {"chatId", "botToken"}


# -- checking and sending -------------------------------------------------------------

def test_slack_test_posts_nothing_and_reads_the_answer(monkeypatch):
    answers = {"no_text": (400, "no_text"), "gone": (404, "no_service")}
    posted: list[dict] = []

    def fake_post(url, payload):
        posted.append(payload)
        return answers[current]

    monkeypatch.setattr(slack, "post_json", fake_post)
    current = "no_text"
    assert SlackChannel().test({}, {"webhookUrl": HOOK}, None).ok
    current = "gone"
    result = SlackChannel().test({}, {"webhookUrl": HOOK}, None)
    assert not result.ok and "removed" in result.message
    assert posted == [{}, {}]


def test_slack_send_escapes_and_reports_errors(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(slack, "post_json", lambda url, p: (sent.append(p), (200, "ok"))[1])
    SlackChannel().send({}, {"webhookUrl": HOOK},
                        Message("A <b> failed", "x & y", url="https://pc.example/#/runs/1"))
    assert sent[0]["text"].startswith(":x: *A &lt;b&gt; failed*\nx &amp; y\n<https://pc")
    monkeypatch.setattr(slack, "post_json", lambda url, p: (410, "channel_is_archived"))
    with pytest.raises(DeliveryError, match="archived"):
        SlackChannel().send({}, {"webhookUrl": HOOK}, Message("s", "t"))


def test_telegram_check_send_and_find_chats(monkeypatch):
    calls: list[tuple[str, dict]] = []
    results = {
        "getMe": {"username": "pc_bot"},
        "getChat": {"title": "Data team"},
        "sendMessage": {},
        "getUpdates": [{"message": {"chat": {"id": 42, "first_name": "An", "type": "private"}}},
                       {"my_chat_member": {"chat": {"id": -100, "title": "Ops",
                                                   "type": "group"}}},
                       {"message": {"chat": {"id": 42, "first_name": "An"}}}],
    }

    def fake_call(token, method, payload=None):
        calls.append((method, payload or {}))
        return results[method]

    monkeypatch.setattr(telegram, "call", fake_call)
    result = TelegramChannel().test({"chatId": "-100"}, {"botToken": TOKEN}, None)
    assert result.ok and "@pc_bot" in result.checks[0].detail
    TelegramChannel().send({"chatId": "-100"}, {"botToken": TOKEN}, Message("S", "T"))
    assert calls[-1][1]["text"] == "❌ S\n\nT" and calls[-1][1]["chat_id"] == "-100"
    found = telegram.find_chats(TOKEN)
    assert found == {"bot": "@pc_bot", "chats": [
        {"id": "42", "title": "An", "type": "private"},
        {"id": "-100", "title": "Ops", "type": "group"}]}


def test_telegram_errors_never_show_the_token(monkeypatch):
    def fake_post(url, payload):
        raise OSError(f"cannot connect to {url}")

    monkeypatch.setattr(telegram, "post_json", fake_post)
    result = TelegramChannel().test({"chatId": "1"}, {"botToken": TOKEN}, None)
    assert not result.ok and TOKEN not in result.message and "******" in result.message


class FakeSMTP:
    sent: list = []
    fail_login = False

    def __init__(self, host, port, timeout):
        self.host = host

    def ehlo(self):
        pass

    def starttls(self, context):
        self.tls = True

    def login(self, user, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 bad credentials")

    def send_message(self, message):
        FakeSMTP.sent.append(message)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_email_check_and_send(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    config = {**EMAIL, "recipients": "a@example.com"}
    assert EmailChannel().test(config, {"password": "pw"}, None).ok
    EmailChannel().send(config, {"password": "pw"}, Message("Subj", "Body", url="https://x/"))
    message = FakeSMTP.sent[-1]
    assert message["Subject"] == "Subj" and message["To"] == "a@example.com"
    assert "Open: https://x/" in message.get_content()
    FakeSMTP.fail_login = True
    try:
        result = EmailChannel().test(config, {"password": "pw"}, None)
        assert not result.ok and "Wrong username or password" in result.message
        with pytest.raises(DeliveryError, match="535"):
            EmailChannel().send(config, {"password": "pw"}, Message("s", "t"))
    finally:
        FakeSMTP.fail_login = False


# -- API ------------------------------------------------------------------------------

def ok_check(self, config, secret, settings):
    return TestResult(True, [Check("bot", "Bot token", True, "Signed in.")])


def test_channel_crud_and_send_test(app_parts, monkeypatch):
    client, _, _ = app_parts
    monkeypatch.setattr(TelegramChannel, "test", ok_check)
    delivered: list[Message] = []
    monkeypatch.setattr(TelegramChannel, "send",
                        lambda self, config, secret, message: delivered.append(message))
    types = [t["id"] for t in client.get("/api/channel-types").json()["types"]]
    assert types == ["email", "slack", "telegram"]
    created = client.post("/api/channels", json={"name": "Ops chat", "type": "telegram",
                                                 "config": {"chatId": "-100"},
                                                 "secret": {"botToken": TOKEN}})
    assert created.status_code == 201 and created.json()["test"]["ok"]
    channel = created.json()
    assert TOKEN not in client.get("/api/channels").text and channel["lastSent"] is None

    sent = client.post(f"/api/channels/{channel['id']}/send-test").json()
    assert sent["delivery"]["ok"] and sent["lastSent"]["ok"]
    assert delivered[0].subject == "PipeCrate: test message"

    def broken(self, config, secret, message):
        raise DeliveryError("chat not found")

    monkeypatch.setattr(TelegramChannel, "send", broken)
    failed = client.post(f"/api/channels/{channel['id']}/send-test").json()
    assert failed["delivery"] == {"ok": False, "message": "chat not found"}
    assert failed["lastSent"]["message"] == "chat not found"
    assert client.delete(f"/api/channels/{channel['id']}").status_code == 204


def test_find_telegram_chats_uses_the_stored_token(app_parts, monkeypatch):
    client, _, _ = app_parts
    monkeypatch.setattr(TelegramChannel, "test", ok_check)
    seen: list[str] = []
    monkeypatch.setattr("pipecrate_runtime.routes.channels.find_chats",
                        lambda token: (seen.append(token), {"bot": "@b", "chats": []})[1])
    channel = client.post("/api/channels", json={"name": "T", "type": "telegram",
                                                 "config": {"chatId": "1"},
                                                 "secret": {"botToken": TOKEN}}).json()
    assert client.post("/api/channels/telegram/chats",
                       json={"id": channel["id"]}).json() == {"bot": "@b", "chats": []}
    assert seen == [TOKEN]
    assert client.post("/api/channels/telegram/chats", json={}).status_code == 422


# -- when to notify -------------------------------------------------------------------

def finish(db, run_id, status, error=None, rows=None):
    with db.session() as session:
        run = session.get(Run, run_id)
        run.status, run.finished_at, run.error, run.rows_loaded = status, utcnow(), error, rows


def test_only_the_first_failure_and_the_recovery_are_sent(setup, monkeypatch):
    client, db, settings, source, dest = setup
    connection = new_connection(client, source, dest).json()
    notifier = Notifier(settings, db, submit=lambda job: job())
    delivered: list[Message] = []
    monkeypatch.setattr(notifier, "deliver", delivered.append)

    outcomes = [("failed", "boom"), ("failed", "boom again"), ("cancelled", None),
                ("skipped", None), ("succeeded", None), ("succeeded", None),
                ("failed", "later")]
    for status, error in outcomes:
        run_id = queue_run(db, connection["id"])
        finish(db, run_id, status, error, rows=1200 if status == "succeeded" else None)
        notifier.run_finished(run_id)
    assert [m.subject for m in delivered] == [
        "PipeCrate: Shop to warehouse failed",
        "PipeCrate: Shop to warehouse works again",
        "PipeCrate: Shop to warehouse failed"]
    assert "Error: boom" in delivered[0].text and "Asia/Ho_Chi_Minh" in delivered[0].text
    assert "loaded 1,200 rows" in delivered[1].text and delivered[1].ok
    assert delivered[0].url is None  # no public URL configured


def test_delivery_goes_to_every_channel_and_records_errors(setup, monkeypatch):
    client, db, settings, _, _ = setup
    with db.session() as session:
        session.add_all([
            NotificationChannel(name="a", type="slack", config={"channel": ""}, secret=None),
            NotificationChannel(name="b", type="telegram", config={"chatId": "1"},
                                secret=None)])
    monkeypatch.setattr(SlackChannel, "send", lambda *a: None)

    def broken(self, config, secret, message):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(TelegramChannel, "send", broken)
    Notifier(settings, db).deliver(Message("s", "t"))
    with db.session() as session:
        rows = {r.name: r for r in session.query(NotificationChannel)}
        assert rows["a"].last_sent_at and rows["a"].last_send_error is None
        assert rows["b"].last_send_error == "Delivery failed: RuntimeError"
