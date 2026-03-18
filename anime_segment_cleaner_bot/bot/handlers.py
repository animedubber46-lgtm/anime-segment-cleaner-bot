"""
Pyrogram message handlers.

Flow:
    /start → create job, state=waiting_first_video
    user sends Video 1 → download, state=waiting_second_video
    user sends Video 2 → download, enqueue analysis task
    analysis task → fingerprint → match → cut → upload → done
"""

import asyncio
import logging
import os
import zipfile
from typing import Optional

from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

import config
import db
from bot import states
from bot.progress import (
    send_progress, edit_progress,
    MSG_ANALYZING, MSG_AUDIO_MATCH, MSG_ALIGN, MSG_CUTTING, MSG_UPLOADING,
    build_summary, MSG_DONE_TEMPLATE, format_timestamp,
)
from bot.utils import make_job_dir, cleanup_dir, cleanup_file, human_size
from processing.segment_detector import detect_segments
from processing.cutter import cut_all_segments
from processing.concat import concat_videos

logger = logging.getLogger(__name__)

# Global semaphore to cap concurrent processing tasks
_semaphore: Optional[asyncio.Semaphore] = None


def get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(config.MAX_CONCURRENT_TASKS)
    return _semaphore


# ── /start ─────────────────────────────────────────────────────────────────────

def _full_name(user) -> str:
    return f"{user.first_name or ''} {user.last_name or ''}".strip()


async def cmd_start(client: Client, message: Message) -> None:
    user = message.from_user
    await db.upsert_user(user.id, user.username, _full_name(user))

    # Cancel any stuck active job
    existing = await db.get_active_job(user.id)
    if existing:
        await db.update_job(str(existing["_id"]), state=states.FAILED, error="Reset by /start")

    # Create a fresh job
    job_id = await db.create_job(user.id, message.chat.id)

    await message.reply_text(
        "👋 **Welcome to Anime Segment Cleaner Bot!**\n\n"
        "This bot removes inserted intros, outros, and branded clips from anime episodes "
        "by comparing your edited video with a clean reference.\n\n"
        "**Step 1 of 2 — Send the edited video** (the one with the extra segments).\n\n"
        "_Supported formats: MP4, MKV, AVI, MOV, WEBM_",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("ℹ️ How it works", callback_data="howto")]]
        ),
    )
    logger.info("New job %s created for user %d", job_id, user.id)


# ── /cancel ────────────────────────────────────────────────────────────────────

async def cmd_cancel(client: Client, message: Message) -> None:
    user = message.from_user
    job = await db.get_active_job(user.id)
    if not job:
        await message.reply_text("No active task to cancel.")
        return
    job_id = str(job["_id"])
    await db.update_job(job_id, state=states.FAILED, error="Cancelled by user")
    # Attempt cleanup
    job_dir = make_job_dir(config.TEMP_DIR, job_id)
    cleanup_dir(job_dir)
    await message.reply_text("✅ Task cancelled.")


# ── /status ────────────────────────────────────────────────────────────────────

async def cmd_status(client: Client, message: Message) -> None:
    user = message.from_user
    job = await db.get_active_job(user.id)
    if not job:
        await message.reply_text("No active task. Send /start to begin.")
        return
    state_label = job.get("state", "unknown")
    await message.reply_text(f"📋 Current task state: **{state_label}**")


# ── Owner commands ─────────────────────────────────────────────────────────────

async def cmd_stats(client: Client, message: Message) -> None:
    if message.from_user.id != config.OWNER_ID:
        return
    active = await db.count_active_jobs()
    total = await db.count_total_jobs()
    users = await db.count_users()
    await message.reply_text(
        f"📊 **Bot Stats**\n\n"
        f"• Active jobs: {active}\n"
        f"• Total jobs: {total}\n"
        f"• Total users: {users}\n"
        f"• Max concurrent: {config.MAX_CONCURRENT_TASKS}"
    )


async def cmd_logs(client: Client, message: Message) -> None:
    if message.from_user.id != config.OWNER_ID:
        return
    failures = await db.get_recent_failures(limit=10)
    if not failures:
        await message.reply_text("No recent failures. 🎉")
        return
    lines = []
    for f in failures:
        ts = f.get("created_at", "?")
        msg = f.get("message", "?")[:200]
        uid = f.get("user_id", "?")
        lines.append(f"• [{ts}] uid={uid}: {msg}")
    await message.reply_text("🔴 **Recent Failures:**\n\n" + "\n".join(lines))


async def cmd_broadcast(client: Client, message: Message) -> None:
    if message.from_user.id != config.OWNER_ID:
        return
    await message.reply_text(
        "📢 Broadcast is not yet implemented. "
        "Add your broadcast logic in `handlers.py::cmd_broadcast`."
    )


# ── Callback queries ───────────────────────────────────────────────────────────

async def on_callback(client: Client, callback_query) -> None:
    if callback_query.data == "howto":
        await callback_query.answer(
            "Send your edited anime video first, then send the clean reference video. "
            "The bot will compare them and remove any inserted segments.",
            show_alert=True,
        )


# ── Video handler ──────────────────────────────────────────────────────────────

async def on_video(client: Client, message: Message) -> None:
    user = message.from_user
    await db.upsert_user(user.id, user.username, _full_name(user))

    job = await db.get_active_job(user.id)
    if not job:
        await message.reply_text(
            "⚠️ No active session. Please send /start first."
        )
        return

    job_id = str(job["_id"])
    state = job.get("state")

    video_obj = message.video or message.document
    if video_obj is None:
        return

    if state == states.WAITING_FIRST_VIDEO:
        await _handle_first_video(client, message, job_id, video_obj, user.id)
    elif state == states.WAITING_SECOND_VIDEO:
        await _handle_second_video(client, message, job_id, video_obj, user.id)
    else:
        await message.reply_text(
            f"⏳ Your task is currently in state **{state}**. Please wait or send /cancel to reset."
        )


async def _handle_first_video(
    client: Client, message: Message, job_id: str, video_obj, user_id: int
) -> None:
    prog_msg = await send_progress(
        client, message.chat.id, "⬇️ **Downloading Video 1...**"
    )
    job_dir = make_job_dir(config.TEMP_DIR, job_id)
    ext = _get_extension(video_obj)
    v1_path = os.path.join(job_dir, f"video1{ext}")

    try:
        await client.download_media(message, file_name=v1_path)
    except Exception as exc:
        logger.error("Failed to download video 1 for job %s: %s", job_id, exc)
        await edit_progress(prog_msg, f"❌ Failed to download video: {exc}")
        await db.update_job(job_id, state=states.FAILED, error=str(exc))
        return

    await db.update_job(
        job_id,
        state=states.WAITING_SECOND_VIDEO,
        video1_path=v1_path,
    )

    size = human_size(os.path.getsize(v1_path))
    await edit_progress(
        prog_msg,
        f"✅ **Video 1 received** ({size})\n\n"
        "Now send the **clean/original reference video** (Video 2).\n\n"
        "_This is the version without the added intro/outro/branded segments._",
    )


async def _handle_second_video(
    client: Client, message: Message, job_id: str, video_obj, user_id: int
) -> None:
    prog_msg = await send_progress(
        client, message.chat.id, "⬇️ **Downloading Video 2...**"
    )
    job_dir = make_job_dir(config.TEMP_DIR, job_id)
    ext = _get_extension(video_obj)
    v2_path = os.path.join(job_dir, f"video2{ext}")

    try:
        await client.download_media(message, file_name=v2_path)
    except Exception as exc:
        logger.error("Failed to download video 2 for job %s: %s", job_id, exc)
        await edit_progress(prog_msg, f"❌ Failed to download video: {exc}")
        await db.update_job(job_id, state=states.FAILED, error=str(exc))
        return

    await db.update_job(job_id, state=states.ANALYZING, video2_path=v2_path)
    size = human_size(os.path.getsize(v2_path))
    await edit_progress(
        prog_msg,
        f"✅ **Video 2 received** ({size})\n\n"
        "🚀 Starting analysis pipeline...",
    )

    # Schedule processing
    asyncio.create_task(
        _process_job(client, message.chat.id, job_id, user_id, prog_msg)
    )


# ── Core processing ────────────────────────────────────────────────────────────

async def _process_job(
    client: Client,
    chat_id: int,
    job_id: str,
    user_id: int,
    prog_msg,
) -> None:
    sem = get_semaphore()
    job = await db.get_job(job_id)
    job_dir = make_job_dir(config.TEMP_DIR, job_id)
    log_file = os.path.join(config.LOGS_DIR, f"{job_id}.ffmpeg.log")

    try:
        async with sem:
            await _run_pipeline(client, chat_id, job_id, job, job_dir, log_file, prog_msg, user_id)
    except Exception as exc:
        logger.exception("Unhandled error in processing job %s", job_id)
        await db.update_job(job_id, state=states.FAILED, error=str(exc))
        await db.save_log(job_id, user_id, "ERROR", str(exc))
        try:
            await client.send_message(
                chat_id,
                f"❌ **Processing failed:**\n`{exc}`\n\nSend /start to try again.",
            )
        except Exception:
            pass
    finally:
        cleanup_dir(job_dir)


async def _run_pipeline(
    client: Client,
    chat_id: int,
    job_id: str,
    job: dict,
    job_dir: str,
    log_file: str,
    prog_msg,
    user_id: int,
) -> None:
    v1_path = job["video1_path"]
    v2_path = job["video2_path"]
    work_dir = os.path.join(job_dir, "work")

    # ── Stage 1 & 2: Fingerprint + audio ──────────────────────────────────────
    await edit_progress(prog_msg, MSG_ANALYZING)
    await asyncio.sleep(0.5)

    await edit_progress(prog_msg, MSG_AUDIO_MATCH)
    detection = await detect_segments(v1_path, v2_path, work_dir, log_file=log_file)

    inserted = detection["inserted_segments"]
    keep = detection["keep_segments"]
    v1_dur = detection["video1_duration"]

    # ── Stage 3: Scene alignment message ──────────────────────────────────────
    await edit_progress(prog_msg, MSG_ALIGN)
    await asyncio.sleep(0.5)

    # ── Stage 4: Cut ───────────────────────────────────────────────────────────
    await edit_progress(prog_msg, MSG_CUTTING)
    await db.update_job(job_id, state=states.CUTTING)

    cut_dir = os.path.join(job_dir, "cuts")
    removed_paths: list = []
    keep_paths: list = []

    # Cut removed segments
    if inserted:
        removed_paths = await cut_all_segments(
            v1_path, inserted, cut_dir, prefix="removed", log_file=log_file
        )

    # Cut keep segments
    if keep:
        keep_paths = await cut_all_segments(
            v1_path, keep, cut_dir, prefix="keep", log_file=log_file
        )

    # Concatenate keep segments into final video
    ext = os.path.splitext(v1_path)[1] or ".mp4"
    final_path = os.path.join(job_dir, f"cleaned{ext}")
    if keep_paths:
        await concat_videos(keep_paths, final_path, log_file=log_file)
    else:
        # Nothing to remove — return original
        import shutil
        shutil.copy2(v1_path, final_path)

    from processing.ffmpeg_runner import get_duration, verify_output
    await verify_output(final_path)
    final_dur = await get_duration(final_path)

    # ── Upload ─────────────────────────────────────────────────────────────────
    await edit_progress(prog_msg, MSG_UPLOADING)
    await db.update_job(
        job_id,
        state=states.UPLOADING,
        result_path=final_path,
        removed_clips=[{"start": s, "end": e} for s, e in inserted],
    )

    # Send cleaned video
    await client.send_video(
        chat_id,
        final_path,
        caption="✅ **Cleaned Video** — inserted segments removed.",
        supports_streaming=True,
    )

    # Send removed segments (zip if multiple)
    if removed_paths:
        if len(removed_paths) == 1:
            await client.send_video(
                chat_id,
                removed_paths[0],
                caption="🗑 **Removed Segment 1**",
                supports_streaming=True,
            )
        else:
            zip_path = os.path.join(job_dir, "removed_segments.zip")
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for p in removed_paths:
                    zf.write(p, os.path.basename(p))
            await client.send_document(
                chat_id,
                zip_path,
                caption=f"🗑 **Removed Segments** ({len(removed_paths)} clips, zipped)",
            )

    # Send summary
    seg_dicts = [{"start": s, "end": e} for s, e in inserted]
    summary_text = build_summary(v1_dur, final_dur, seg_dicts)
    await client.send_message(
        chat_id,
        MSG_DONE_TEMPLATE.format(summary=summary_text),
    )

    await db.update_job(job_id, state=states.COMPLETED, summary=summary_text)
    await db.increment_user_jobs(user_id)
    logger.info("Job %s completed successfully.", job_id)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _get_extension(video_obj) -> str:
    """Guess file extension from MIME type or file name."""
    mime_map = {
        "video/mp4": ".mp4",
        "video/x-matroska": ".mkv",
        "video/x-msvideo": ".avi",
        "video/quicktime": ".mov",
        "video/webm": ".webm",
    }
    mime = getattr(video_obj, "mime_type", None)
    if mime and mime in mime_map:
        return mime_map[mime]
    fname = getattr(video_obj, "file_name", None)
    if fname:
        _, ext = os.path.splitext(fname)
        if ext:
            return ext.lower()
    return ".mp4"
