"""Progress messaging helpers."""

import asyncio
import logging
from typing import Optional

from pyrogram import Client
from pyrogram.types import Message

logger = logging.getLogger(__name__)


async def send_progress(client: Client, chat_id: int, text: str) -> Optional[Message]:
    """Send a progress update message."""
    try:
        return await client.send_message(chat_id, text)
    except Exception as exc:
        logger.warning("Could not send progress message: %s", exc)
        return None


async def edit_progress(message: Optional[Message], text: str) -> None:
    """Edit an existing progress message."""
    if message is None:
        return
    try:
        await message.edit_text(text)
    except Exception as exc:
        logger.warning("Could not edit progress message: %s", exc)


# ── Canned progress messages ───────────────────────────────────────────────────

MSG_ANALYZING = (
    "🔍 **Analyzing videos...**\n\n"
    "Stage 1/4 · Extracting fingerprints from both videos.\n"
    "This may take a few minutes for large files."
)

MSG_AUDIO_MATCH = (
    "🎵 **Matching audio timeline...**\n\n"
    "Stage 2/4 · Comparing audio fingerprints (MFCC + spectrogram).\n"
    "Aligning common sections between the two videos."
)

MSG_ALIGN = (
    "🎬 **Aligning scenes...**\n\n"
    "Stage 3/4 · Mapping matched regions and detecting inserted segments.\n"
    "Identifying which parts of Video 1 are NOT in Video 2."
)

MSG_CUTTING = (
    "✂️ **Removing inserted parts...**\n\n"
    "Stage 4/4 · Cutting out inserted segments and concatenating the clean video.\n"
    "Exporting removed clips separately."
)

MSG_UPLOADING = "📤 **Uploading result...**\nAlmost done! Sending the cleaned video and removed clips."

MSG_DONE_TEMPLATE = (
    "✅ **Processing Complete!**\n\n"
    "📊 **Summary**\n"
    "{summary}"
)


def format_timestamp(seconds: float) -> str:
    """Convert seconds to HH:MM:SS format."""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def build_summary(
    original_duration: float,
    final_duration: float,
    removed_segments: list,
) -> str:
    removed_duration = original_duration - final_duration
    lines = [
        f"• **Original duration:** {format_timestamp(original_duration)}",
        f"• **Final duration:** {format_timestamp(final_duration)}",
        f"• **Removed duration:** {format_timestamp(removed_duration)}",
        f"• **Inserted segments detected:** {len(removed_segments)}",
    ]
    if removed_segments:
        lines.append("\n🗑 **Removed segments:**")
        for i, seg in enumerate(removed_segments, 1):
            start = format_timestamp(seg["start"])
            end = format_timestamp(seg["end"])
            lines.append(f"  {i}. `{start}` → `{end}`")
    return "\n".join(lines)
