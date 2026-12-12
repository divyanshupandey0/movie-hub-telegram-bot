"""Movie Hub Android App - AI-Powered Bug Report & Customer Support Bot."""

import logging
import os
from typing import Any

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from ai_support import AISupportClient
from db import Database

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# Conversation states for /report
ASK_DESCRIPTION, ASK_APP_VERSION, ASK_DEVICE_INFO, ASK_ATTACHMENTS = range(4)


def get_admin_id() -> int:
    raw = os.getenv("TELEGRAM_ADMIN_ID", "0").strip()
    try:
        return int(raw)
    except ValueError:
        return 0


def is_admin(user_id: int) -> bool:
    admin_id = get_admin_id()
    return admin_id != 0 and user_id == admin_id


def _solution_feedback_keyboard(ticket_code: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Yes, it worked ✅", callback_data=f"worked:{ticket_code}"
                ),
                InlineKeyboardButton(
                    "No, still broken ❌", callback_data=f"escalate:{ticket_code}"
                ),
            ]
        ]
    )


async def escalate_ticket_to_admin(
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    ticket: dict[str, Any],
    reason: str = "",
) -> None:
    """Forward a ticket with full context and attachments to the owner."""
    admin_id = get_admin_id()
    if not admin_id:
        logger.error("TELEGRAM_ADMIN_ID is not set; cannot escalate ticket %s.", ticket["ticket_code"])
        return

    db.update_ticket(ticket["id"], status="escalated", escalated=1)
    ticket = db.get_ticket_by_id(ticket["id"]) or ticket
    attachments = db.get_attachments(ticket["id"])
    history = db.get_messages(ticket["id"], limit=15)

    history_text = "\n".join(
        f"[{m['sender'].upper()}] {m['content']}" for m in history
    ) or "No conversation history."

    username_str = f"@{ticket['username']}" if ticket.get("username") else "N/A"
    summary = (
        f"🚨 *ESCALATED BUG REPORT: {ticket['ticket_code']}*\n\n"
        f"👤 *User:* {ticket.get('first_name') or 'Unknown'} ({username_str})\n"
        f"🆔 *Telegram ID:* `{ticket['user_id']}`\n"
        f"📱 *App Version:* {ticket.get('app_version') or 'Not provided'}\n"
        f"📲 *Device & Android:* {ticket.get('device_info') or 'Not provided'} "
        f"{ticket.get('android_version') or ''}\n"
        f"⚠️ *Escalation Reason:* {reason or 'Requires developer intervention'}\n\n"
        f"📝 *Bug Description:*\n{ticket.get('description') or 'Not provided'}\n\n"
        f"🤖 *AI Analysis:*\n{ticket.get('ai_analysis') or 'N/A'}\n\n"
        f"🛠 *AI Attempted Solutions:*\n{ticket.get('ai_solution') or 'None'}\n\n"
        f"💬 *Conversation History:*\n{history_text[:1500]}\n\n"
        f"↩️ _Reply directly to this message or use_ `/reply {ticket['ticket_code']} <message>`"
    )

    sent = await context.bot.send_message(
        chat_id=admin_id,
        text=summary,
        parse_mode="Markdown",
    )
    db.update_ticket(ticket["id"], admin_forwarded_msg_id=sent.message_id)

    for att in attachments:
        caption = f"📎 {ticket['ticket_code']} attachment"
        if att.get("caption"):
            caption += f": {att['caption']}"
        if att["file_type"] == "photo":
            await context.bot.send_photo(
                chat_id=admin_id, photo=att["file_id"], caption=caption
            )
        else:
            await context.bot.send_document(
                chat_id=admin_id, document=att["file_id"], caption=caption
            )


async def run_ai_troubleshooting(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    ai: AISupportClient,
    ticket: dict[str, Any],
) -> None:
    """Run AI analysis on the ticket and either reply with steps or escalate."""
    history = db.get_messages(ticket["id"], limit=15)
    attachments = db.get_attachments(ticket["id"])
    ai_resp = await ai.analyze_bug(
        ticket=ticket,
        history=history,
        has_attachments=bool(attachments),
    )

    db.update_ticket(
        ticket["id"],
        ai_analysis=ai_resp.analysis,
        ai_solution=ai_resp.attempted_solution,
    )
    db.add_message(ticket["id"], "ai", ai_resp.reply)

    target_msg = update.effective_message
    if ai_resp.should_escalate:
        await escalate_ticket_to_admin(
            context, db, ticket, reason=ai_resp.escalation_reason
        )
        if target_msg:
            await target_msg.reply_text(
                f"🎫 Ticket *{ticket['ticket_code']}*\n\n"
                f"{ai_resp.reply}\n\n"
                "Your report has been escalated to the Movie Hub developer. "
                "You will receive a reply here once reviewed.",
                parse_mode="Markdown",
            )
    else:
        if target_msg:
            await target_msg.reply_text(
                f"🎫 Ticket *{ticket['ticket_code']}*\n\n{ai_resp.reply}",
                parse_mode="Markdown",
                reply_markup=_solution_feedback_keyboard(ticket["ticket_code"]),
            )


# ---------------------------------------------------------------------------
# User Commands
# ---------------------------------------------------------------------------

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text(
        "👋 Welcome to *Movie Hub Support*!\n\n"
        "I am the official AI-powered Bug Report & Customer Support assistant "
        "for the *Movie Hub Android app*.\n\n"
        "• Use /report to submit a structured bug report.\n"
        "• Or simply describe your issue in a normal message (you can also "
        "send screenshots or error logs).\n"
        "• Use /status to check your submitted tickets.\n"
        "• Use /help for reporting tips.",
        parse_mode="Markdown",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text(
        "🆘 *How to Report a Bug in Movie Hub*\n\n"
        "1. Run /report for a guided bug report, or just type your problem.\n"
        "2. Include helpful details:\n"
        "   • What happened vs. what you expected\n"
        "   • Movie Hub app version (e.g. v2.4.1)\n"
        "   • Device model & Android version (e.g. Pixel 7, Android 14)\n"
        "3. Attach screenshots or error log files if you have them.\n"
        "4. I will analyze the issue and suggest troubleshooting steps.\n"
        "5. If my steps don't fix it, I will escalate your ticket directly "
        "to the Movie Hub developer.\n\n"
        "Use /status anytime to check your ticket status.",
        parse_mode="Markdown",
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return
    db: Database = context.bot_data["db"]
    tickets = db.get_user_tickets(update.effective_user.id, limit=5)
    if not tickets:
        await update.effective_message.reply_text(
            "You haven't submitted any bug reports yet. Use /report to create one."
        )
        return

    lines = ["📋 *Your Recent Bug Reports:*\n"]
    for t in tickets:
        status_emoji = {"open": "🟡", "escalated": "🔴", "resolved": "🟢"}.get(
            t["status"], "⚪"
        )
        desc_preview = (t.get("description") or "No description")[:60]
        lines.append(
            f"{status_emoji} *{t['ticket_code']}* — `{t['status'].upper()}`\n"
            f"   _{desc_preview}_\n"
            f"   Updated: {t['updated_at']}"
        )
    await update.effective_message.reply_text("\n".join(lines), parse_mode="Markdown")


# ---------------------------------------------------------------------------
# Guided /report Conversation
# ---------------------------------------------------------------------------

async def report_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.effective_message:
        return ConversationHandler.END
    context.user_data["report_draft"] = {}
    await update.effective_message.reply_text(
        "🐞 *New Movie Hub Bug Report*\n\n"
        "Please describe the bug or issue you're experiencing.\n"
        "(Send /cancel anytime to abort.)",
        parse_mode="Markdown",
    )
    return ASK_DESCRIPTION


async def report_description(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.effective_message or not update.effective_message.text:
        return ASK_DESCRIPTION
    context.user_data.setdefault("report_draft", {})[
        "description"
    ] = update.effective_message.text.strip()
    await update.effective_message.reply_text(
        "📱 What *Movie Hub app version* are you using? (e.g., `2.4.1`, or type `skip`)",
        parse_mode="Markdown",
    )
    return ASK_APP_VERSION


async def report_app_version(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.effective_message or not update.effective_message.text:
        return ASK_APP_VERSION
    text = update.effective_message.text.strip()
    context.user_data["report_draft"]["app_version"] = (
        "" if text.lower() == "skip" else text
    )
    await update.effective_message.reply_text(
        "📲 What is your *device model and Android version*? "
        "(e.g., `Samsung S23, Android 14`, or type `skip`)",
        parse_mode="Markdown",
    )
    return ASK_DEVICE_INFO


async def report_device_info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.effective_message or not update.effective_message.text:
        return ASK_DEVICE_INFO
    text = update.effective_message.text.strip()
    context.user_data["report_draft"]["device_info"] = (
        "" if text.lower() == "skip" else text
    )
    await update.effective_message.reply_text(
        "📎 You can now send a *screenshot or error log file*, or type `done` to submit.",
        parse_mode="Markdown",
    )
    return ASK_ATTACHMENTS


async def report_attachments(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not update.effective_message or not update.effective_user:
        return ASK_ATTACHMENTS
    msg = update.effective_message
    draft = context.user_data.setdefault("report_draft", {})
    attachments = draft.setdefault("attachments", [])

    if msg.photo:
        attachments.append(
            {
                "file_id": msg.photo[-1].file_id,
                "file_type": "photo",
                "file_name": "screenshot.jpg",
                "caption": msg.caption or "",
            }
        )
        await msg.reply_text(
            "✅ Screenshot attached! Send another file or type `done` to submit.",
            parse_mode="Markdown",
        )
        return ASK_ATTACHMENTS

    if msg.document:
        attachments.append(
            {
                "file_id": msg.document.file_id,
                "file_type": "document",
                "file_name": msg.document.file_name or "log.txt",
                "caption": msg.caption or "",
            }
        )
        await msg.reply_text(
            "✅ File attached! Send another file or type `done` to submit.",
            parse_mode="Markdown",
        )
        return ASK_ATTACHMENTS

    if msg.text and msg.text.strip().lower() in {"done", "submit", "skip"}:
        return await _finalize_report(update, context)

    await msg.reply_text(
        "Please send a screenshot/log file, or type `done` to submit your report.",
        parse_mode="Markdown",
    )
    return ASK_ATTACHMENTS


async def _finalize_report(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    db: Database = context.bot_data["db"]
    ai: AISupportClient = context.bot_data["ai"]
    user = update.effective_user
    draft = context.user_data.pop("report_draft", {})

    ticket = db.create_ticket(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        description=draft.get("description", ""),
        app_version=draft.get("app_version", ""),
        device_info=draft.get("device_info", ""),
    )
    db.add_message(ticket["id"], "user", draft.get("description", ""))

    for att in draft.get("attachments", []):
        db.add_attachment(
            ticket_id=ticket["id"],
            file_id=att["file_id"],
            file_type=att["file_type"],
            file_name=att["file_name"],
            caption=att["caption"],
        )

    await update.effective_message.reply_text(
        f"🎫 Ticket *{ticket['ticket_code']}* created! Analyzing your issue...",
        parse_mode="Markdown",
    )
    await run_ai_troubleshooting(update, context, db, ai, ticket)
    return ConversationHandler.END


async def report_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("report_draft", None)
    if update.effective_message:
        await update.effective_message.reply_text("❌ Bug report cancelled.")
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# Normal Messages, Attachments & Inline Feedback
# ---------------------------------------------------------------------------

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()

    db: Database = context.bot_data["db"]
    action, _, ticket_code = query.data.partition(":")
    ticket = db.get_ticket_by_code(ticket_code)
    if not ticket:
        await query.edit_message_reply_markup(reply_markup=None)
        return

    if action == "worked":
        db.update_ticket(ticket["id"], status="resolved")
        db.add_message(ticket["id"], "user", "Confirmed: suggested solution worked.")
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(
            f"🎉 Glad to hear that! Ticket *{ticket['ticket_code']}* is now marked as resolved.",
            parse_mode="Markdown",
        )
    elif action == "escalate":
        db.add_message(ticket["id"], "user", "Reported: suggested solution did not work.")
        await query.edit_message_reply_markup(reply_markup=None)
        await escalate_ticket_to_admin(
            context,
            db,
            ticket,
            reason="User reported that the AI-suggested solution did not work.",
        )
        await query.message.reply_text(
            f"📨 Ticket *{ticket['ticket_code']}* has been escalated to the Movie Hub "
            "developer. They will reply to you here soon.",
            parse_mode="Markdown",
        )


async def handle_user_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle normal text messages, screenshots, and log files from users."""
    if not update.effective_user or not update.effective_message:
        return
    user = update.effective_user
    msg = update.effective_message
    db: Database = context.bot_data["db"]
    ai: AISupportClient = context.bot_data["ai"]

    # If admin is replying to a forwarded ticket message, route reply to user
    if is_admin(user.id) and msg.reply_to_message:
        replied_ticket = db.get_ticket_by_admin_msg_id(msg.reply_to_message.message_id)
        if replied_ticket and msg.text:
            await _deliver_admin_reply(context, db, replied_ticket, msg.text)
            await msg.reply_text(
                f"✅ Reply delivered to user for *{replied_ticket['ticket_code']}*.",
                parse_mode="Markdown",
            )
            return

    ticket = db.get_active_ticket_for_user(user.id)
    text_content = (msg.text or msg.caption or "").strip()

    if not ticket:
        ticket = db.create_ticket(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
            description=text_content or "Attachment-only bug report",
        )
    elif text_content and not ticket.get("description"):
        db.update_ticket(ticket["id"], description=text_content)

    if msg.photo:
        db.add_attachment(
            ticket_id=ticket["id"],
            file_id=msg.photo[-1].file_id,
            file_type="photo",
            file_name="screenshot.jpg",
            caption=msg.caption or "",
        )
    elif msg.document:
        db.add_attachment(
            ticket_id=ticket["id"],
            file_id=msg.document.file_id,
            file_type="document",
            file_name=msg.document.file_name or "log.txt",
            caption=msg.caption or "",
        )

    if text_content:
        db.add_message(ticket["id"], "user", text_content)
    elif msg.photo or msg.document:
        db.add_message(ticket["id"], "user", "[Sent screenshot/log attachment]")

    # If already escalated, forward new user updates to admin
    if ticket["status"] == "escalated":
        admin_id = get_admin_id()
        if admin_id:
            await context.bot.send_message(
                chat_id=admin_id,
                text=(
                    f"💬 *Update on {ticket['ticket_code']}* from user:\n"
                    f"{text_content or '[Attachment]'}"
                ),
                parse_mode="Markdown",
            )
            if msg.photo:
                await context.bot.send_photo(
                    chat_id=admin_id, photo=msg.photo[-1].file_id
                )
            elif msg.document:
                await context.bot.send_document(
                    chat_id=admin_id, document=msg.document.file_id
                )
        await msg.reply_text(
            f"📩 Your update has been added to escalated ticket *{ticket['ticket_code']}*.",
            parse_mode="Markdown",
        )
        return

    await run_ai_troubleshooting(update, context, db, ai, ticket)


async def _deliver_admin_reply(
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    ticket: dict[str, Any],
    reply_text: str,
) -> None:
    db.add_message(ticket["id"], "admin", reply_text)
    await context.bot.send_message(
        chat_id=ticket["user_id"],
        text=(
            f"👨‍💻 *Developer Reply ({ticket['ticket_code']}):*\n\n"
            f"{reply_text}"
        ),
        parse_mode="Markdown",
    )


# ---------------------------------------------------------------------------
# Admin Commands (Restricted to TELEGRAM_ADMIN_ID)
# ---------------------------------------------------------------------------

async def _require_admin(update: Update) -> bool:
    if not update.effective_user or not is_admin(update.effective_user.id):
        if update.effective_message:
            await update.effective_message.reply_text("⛔ Unauthorized. Admin only.")
        return False
    return True


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update):
        return
    db: Database = context.bot_data["db"]
    stats = db.get_stats()
    await update.effective_message.reply_text(
        "🛠 *Movie Hub Support — Admin Dashboard*\n\n"
        f"📊 Total: *{stats['total']}* | 🟡 Pending: *{stats['pending']}* | "
        f"🔴 Escalated: *{stats['escalated']}* | 🟢 Resolved: *{stats['resolved']}*\n\n"
        "*Commands:*\n"
        "• /reports — View pending reports\n"
        "• /pending — View unresolved issues\n"
        "• /reply `<ticket_id> <message>` — Reply to a user\n"
        "• /resolve `<ticket_id>` — Mark ticket resolved\n"
        "• /stats — View ticket statistics\n\n"
        "💡 _Tip: You can also reply directly to any forwarded ticket message._",
        parse_mode="Markdown",
    )


async def reports_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update):
        return
    db: Database = context.bot_data["db"]
    pending = db.get_pending_tickets(limit=15)
    if not pending:
        await update.effective_message.reply_text("✅ No pending bug reports!")
        return

    lines = ["📋 *Pending Bug Reports:*\n"]
    for t in pending:
        badge = "🔴 ESCALATED" if t["status"] == "escalated" else "🟡 OPEN"
        desc = (t.get("description") or "No description")[:70]
        lines.append(
            f"• *{t['ticket_code']}* [{badge}] — User `{t['user_id']}`\n"
            f"  _{desc}_"
        )
    await update.effective_message.reply_text("\n".join(lines), parse_mode="Markdown")


async def pending_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reports_command(update, context)


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update):
        return
    db: Database = context.bot_data["db"]
    stats = db.get_stats()
    await update.effective_message.reply_text(
        "📈 *Movie Hub Support Statistics*\n\n"
        f"• Total Reports: *{stats['total']}*\n"
        f"• Resolved: *{stats['resolved']}*\n"
        f"• Pending: *{stats['pending']}*\n"
        f"• Escalated: *{stats['escalated']}*",
        parse_mode="Markdown",
    )


async def reply_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update):
        return
    if not context.args or len(context.args) < 2:
        await update.effective_message.reply_text(
            "Usage: `/reply <ticket_id> <message>`", parse_mode="Markdown"
        )
        return

    db: Database = context.bot_data["db"]
    ticket_code = context.args[0]
    reply_text = " ".join(context.args[1:])
    ticket = db.get_ticket_by_code(ticket_code)
    if not ticket:
        await update.effective_message.reply_text(
            f"❌ Ticket `{ticket_code}` not found.", parse_mode="Markdown"
        )
        return

    await _deliver_admin_reply(context, db, ticket, reply_text)
    await update.effective_message.reply_text(
        f"✅ Reply sent to user for *{ticket['ticket_code']}*.",
        parse_mode="Markdown",
    )


async def resolve_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update):
        return
    if not context.args:
        await update.effective_message.reply_text(
            "Usage: `/resolve <ticket_id>`", parse_mode="Markdown"
        )
        return

    db: Database = context.bot_data["db"]
    ticket_code = context.args[0]
    ticket = db.get_ticket_by_code(ticket_code)
    if not ticket:
        await update.effective_message.reply_text(
            f"❌ Ticket `{ticket_code}` not found.", parse_mode="Markdown"
        )
        return

    db.update_ticket(ticket["id"], status="resolved")
    db.add_message(ticket["id"], "system", "Ticket marked as resolved by admin.")
    await update.effective_message.reply_text(
        f"✅ Ticket *{ticket['ticket_code']}* marked as resolved.",
        parse_mode="Markdown",
    )
    try:
        await context.bot.send_message(
            chat_id=ticket["user_id"],
            text=(
                f"✅ Your Movie Hub support ticket *{ticket['ticket_code']}* "
                "has been marked as resolved. If you still experience issues, "
                "feel free to send a new message or use /report."
            ),
            parse_mode="Markdown",
        )
    except Exception as exc:
        logger.warning("Could not notify user %s: %s", ticket["user_id"], exc)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled exception while processing update: %s", context.error)


def build_application() -> Application:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN environment variable is required.")

    db_path = os.getenv("DB_PATH", "movie_hub_support.db")
    db = Database(db_path=db_path)
    ai = AISupportClient()

    app = ApplicationBuilder().token(token).build()
    app.bot_data["db"] = db
    app.bot_data["ai"] = ai

    report_conv = ConversationHandler(
        entry_points=[CommandHandler("report", report_start)],
        states={
            ASK_DESCRIPTION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, report_description)
            ],
            ASK_APP_VERSION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, report_app_version)
            ],
            ASK_DEVICE_INFO: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, report_device_info)
            ],
            ASK_ATTACHMENTS: [
                MessageHandler(
                    (filters.PHOTO | filters.Document.ALL | filters.TEXT)
                    & ~filters.COMMAND,
                    report_attachments,
                )
            ],
        },
        fallbacks=[CommandHandler("cancel", report_cancel)],
    )

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(report_conv)

    # Admin commands
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("reports", reports_command))
    app.add_handler(CommandHandler("pending", pending_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("reply", reply_command))
    app.add_handler(CommandHandler("resolve", resolve_command))

    # Inline button callbacks & general user messages/attachments
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(
        MessageHandler(
            (filters.TEXT | filters.PHOTO | filters.Document.ALL) & ~filters.COMMAND,
            handle_user_message,
        )
    )
    app.add_error_handler(error_handler)
    return app


def main() -> None:
    app = build_application()
    logger.info("Starting Movie Hub Bug Report & Support Bot (long polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
