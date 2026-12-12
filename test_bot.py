"""End-to-end tests for Movie Hub Bug Report & Customer Support Bot."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from ai_support import AIResponse, AISupportClient
from db import Database
from main import (
    admin_command,
    escalate_ticket_to_admin,
    handle_callback,
    handle_user_message,
    reply_command,
    resolve_command,
    run_ai_troubleshooting,
)


@pytest.fixture
def db(tmp_path):
    return Database(db_path=str(tmp_path / "test_support.db"))


def _make_context(db: Database, ai: AISupportClient | None = None):
    ctx = MagicMock()
    ctx.bot_data = {"db": db, "ai": ai or AISupportClient(api_key="test-key")}
    ctx.user_data = {}
    ctx.args = []
    ctx.bot = MagicMock()
    ctx.bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=999))
    ctx.bot.send_photo = AsyncMock()
    ctx.bot.send_document = AsyncMock()
    return ctx


def _make_update(user_id: int, username: str = "tester", text: str = "App crashes"):
    msg = MagicMock()
    msg.text = text
    msg.caption = None
    msg.photo = []
    msg.document = None
    msg.reply_to_message = None
    msg.reply_text = AsyncMock()
    user = SimpleNamespace(id=user_id, username=username, first_name="Test")
    return SimpleNamespace(
        effective_user=user,
        effective_message=msg,
        callback_query=None,
    )


def test_database_ticket_lifecycle(db: Database):
    ticket = db.create_ticket(
        user_id=1001,
        username="alice",
        first_name="Alice",
        description="Video player freezes on startup",
        app_version="2.4.1",
        device_info="Pixel 7",
        android_version="Android 14",
    )
    assert ticket["ticket_code"] == "MH-0001"
    assert ticket["status"] == "open"

    db.add_attachment(ticket["id"], "file_123", "photo", "screen.jpg", "Freeze screen")
    db.add_message(ticket["id"], "user", "Video player freezes on startup")

    assert len(db.get_attachments(ticket["id"])) == 1
    assert len(db.get_messages(ticket["id"])) == 1
    assert db.get_stats() == {"total": 1, "resolved": 0, "pending": 1, "escalated": 0}

    db.update_ticket(ticket["id"], status="resolved")
    assert db.get_stats() == {"total": 1, "resolved": 1, "pending": 0, "escalated": 0}


@pytest.mark.asyncio
async def test_ai_troubleshooting_and_escalation(monkeypatch, db: Database):
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "777777")
    ai = AISupportClient(api_key="test-key")
    ai.analyze_bug = AsyncMock(
        return_value=AIResponse(
            reply="Try clearing the Movie Hub app cache. Did this work?",
            analysis="Corrupted local cache.",
            attempted_solution="Clear app cache.",
            should_escalate=False,
        )
    )

    ctx = _make_context(db, ai)
    update = _make_update(user_id=2002, text="App crashes when opening Downloads")

    await handle_user_message(update, ctx)
    ticket = db.get_ticket_by_code("MH-0001")
    assert ticket is not None
    assert ticket["status"] == "open"
    assert "Corrupted local cache" in ticket["ai_analysis"]
    update.effective_message.reply_text.assert_awaited_once()

    # User clicks "No, still broken"
    query = MagicMock()
    query.data = "escalate:MH-0001"
    query.answer = AsyncMock()
    query.edit_message_reply_markup = AsyncMock()
    query.message = MagicMock()
    query.message.reply_text = AsyncMock()
    cb_update = SimpleNamespace(callback_query=query)

    await handle_callback(cb_update, ctx)
    escalated_ticket = db.get_ticket_by_code("MH-0001")
    assert escalated_ticket["status"] == "escalated"
    assert escalated_ticket["escalated"] == 1
    assert escalated_ticket["admin_forwarded_msg_id"] == 999
    ctx.bot.send_message.assert_awaited()


@pytest.mark.asyncio
async def test_admin_reply_and_resolve_and_auth(monkeypatch, db: Database):
    monkeypatch.setenv("TELEGRAM_ADMIN_ID", "777777")
    ticket = db.create_ticket(
        user_id=3003,
        username="bob",
        first_name="Bob",
        description="Login error 500",
    )
    db.update_ticket(ticket["id"], status="escalated", admin_forwarded_msg_id=555)
    ctx = _make_context(db)

    # Non-admin blocked
    non_admin_update = _make_update(user_id=12345)
    await admin_command(non_admin_update, ctx)
    assert "Unauthorized" in non_admin_update.effective_message.reply_text.call_args[0][0]

    # Admin /reply command
    admin_update = _make_update(user_id=777777)
    ctx.args = ["MH-0001", "We", "fixed", "the", "server", "issue."]
    await reply_command(admin_update, ctx)
    ctx.bot.send_message.assert_awaited()
    assert "We fixed the server issue." in ctx.bot.send_message.call_args.kwargs["text"]

    # Admin direct reply to forwarded message
    direct_reply_update = _make_update(user_id=777777, text="Please update to v2.4.2")
    direct_reply_update.effective_message.reply_to_message = SimpleNamespace(message_id=555)
    await handle_user_message(direct_reply_update, ctx)
    assert "Please update to v2.4.2" in ctx.bot.send_message.call_args.kwargs["text"]

    # Admin /resolve command
    ctx.args = ["MH-0001"]
    await resolve_command(admin_update, ctx)
    resolved = db.get_ticket_by_code("MH-0001")
    assert resolved["status"] == "resolved"
