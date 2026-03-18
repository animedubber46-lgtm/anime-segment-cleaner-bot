"""
main.py — Bot entry point.

Run with:
    python3 main.py
"""

import asyncio
import logging
import os
import sys

from pyrogram import Client, filters
from pyrogram.types import Message

import config
import db
from bot.handlers import (
    cmd_start,
    cmd_cancel,
    cmd_status,
    cmd_stats,
    cmd_logs,
    cmd_broadcast,
    on_video,
    on_callback,
)

# ── Logging setup ──────────────────────────────────────────────────────────────

os.makedirs(config.LOGS_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(os.path.join(config.LOGS_DIR, "bot.log"), encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


# ── Bot factory ────────────────────────────────────────────────────────────────

def create_app() -> Client:
    return Client(
        name="anime_cleaner_bot",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        bot_token=config.BOT_TOKEN,
        workdir=config.TEMP_DIR,
    )


# ── Register handlers ──────────────────────────────────────────────────────────

def register_handlers(app: Client) -> None:
    # Commands
    app.on_message(filters.command("start") & filters.private)(cmd_start)
    app.on_message(filters.command("cancel") & filters.private)(cmd_cancel)
    app.on_message(filters.command("status") & filters.private)(cmd_status)
    app.on_message(filters.command("stats") & filters.private)(cmd_stats)
    app.on_message(filters.command("logs") & filters.private)(cmd_logs)
    app.on_message(filters.command("broadcast") & filters.private)(cmd_broadcast)

    # Video/document uploads (handle both video and document messages for MKV etc.)
    app.on_message(
        (filters.video | filters.document) & filters.private
    )(on_video)

    # Callback queries
    app.on_callback_query()(on_callback)


# ── Main ───────────────────────────────────────────────────────────────────────

async def main() -> None:
    logger.info("Initializing database...")
    await db.init_db()

    app = create_app()
    register_handlers(app)

    logger.info("Starting bot (max concurrent tasks: %d)...", config.MAX_CONCURRENT_TASKS)

    async with app:
        me = await app.get_me()
        logger.info("Bot started as @%s (id=%d)", me.username, me.id)
        logger.info("Owner ID: %d", config.OWNER_ID)
        await asyncio.Event().wait()  # Run forever


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")
