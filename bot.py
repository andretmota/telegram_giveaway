import os
import logging
import random
import asyncpg
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatMemberStatus
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
# Channel the user must join. Use @username for public channels or numeric -100... id for private.
CHANNEL_ID = os.environ["CHANNEL_ID"]
# Admins allowed to draw winners (comma-separated numeric Telegram user ids)
ADMIN_IDS = {
    int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()
}
DATABASE_URL = os.environ["DATABASE_URL"]

JOINED_STATUSES = {
    ChatMemberStatus.MEMBER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.OWNER,
}


# ---------- Database ----------
async def init_db(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS participants (
                user_id     BIGINT PRIMARY KEY,
                username    TEXT,
                first_name  TEXT,
                joined_at   TIMESTAMPTZ DEFAULT NOW()
            );
            """
        )


async def add_participant(pool, user_id, username, first_name) -> bool:
    """Returns True if newly added, False if already present."""
    async with pool.acquire() as conn:
        result = await conn.execute(
            """
            INSERT INTO participants (user_id, username, first_name)
            VALUES ($1, $2, $3)
            ON CONFLICT (user_id) DO NOTHING;
            """,
            user_id,
            username,
            first_name,
        )
    return result.endswith("1")


async def count_participants(pool) -> int:
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT COUNT(*) FROM participants;")


async def fetch_participants(pool):
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT user_id, username, first_name FROM participants;"
        )


async def reset_participants(pool) -> None:
    async with pool.acquire() as conn:
        await conn.execute("TRUNCATE participants;")


# ---------- Membership check ----------
async def is_member(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    try:
        member = await context.bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status in JOINED_STATUSES
    except Exception as e:
        logger.warning("Membership check failed for %s: %s", user_id, e)
        return False


# ---------- Handlers ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [InlineKeyboardButton("✅ Enter Giveaway", callback_data="enter")],
    ]
    await update.message.reply_text(
        "🎉 Welcome to the giveaway!\n\n"
        "To participate you must be a member of our channel. "
        "Join it, then tap the button below to enter.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def enter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user

    if not await is_member(context, user.id):
        await query.edit_message_text(
            "⚠️ You're not in the channel yet.\n\n"
            "Please join the channel first, then tap /start and try again."
        )
        return

    is_new = await add_participant(
        context.application.bot_data["pool"],
        user.id,
        user.username,
        user.first_name,
    )
    total = await count_participants(context.application.bot_data["pool"])

    if is_new:
        await query.edit_message_text(
            f"✅ You're in, {user.first_name}! Good luck.\n\n"
            f"Total participants: {total}"
        )
    else:
        await query.edit_message_text(
            f"👍 You already entered, {user.first_name}.\n\n"
            f"Total participants: {total}"
        )


async def participants(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user.id not in ADMIN_IDS:
        return
    total = await count_participants(context.application.bot_data["pool"])
    await update.message.reply_text(f"📊 Participants: {total}")


async def draw(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Only admins can draw winners.")
        return

    pool = context.application.bot_data["pool"]
    rows = await fetch_participants(pool)
    if not rows:
        await update.message.reply_text("No participants yet.")
        return

    n = 1
    if context.args and context.args[0].isdigit():
        n = min(int(context.args[0]), len(rows))

    winners = random.sample(list(rows), n)
    lines = ["🏆 Winner(s):"]
    for w in winners:
        handle = f"@{w['username']}" if w["username"] else w["first_name"]
        lines.append(f"• {handle} (id: {w['user_id']})")
    await update.message.reply_text("\n".join(lines))


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user.id not in ADMIN_IDS:
        return
    await reset_participants(context.application.bot_data["pool"])
    await update.message.reply_text("🧹 Participant list cleared.")


# ---------- Startup ----------
async def post_init(application: Application) -> None:
    pool = await asyncpg.create_pool(DATABASE_URL)
    await init_db(pool)
    application.bot_data["pool"] = pool
    logger.info("DB pool ready.")


async def post_shutdown(application: Application) -> None:
    pool = application.bot_data.get("pool")
    if pool:
        await pool.close()


def main() -> None:
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("participants", participants))
    app.add_handler(CommandHandler("draw", draw))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CallbackQueryHandler(enter, pattern="^enter$"))

    logger.info("Bot starting (polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
