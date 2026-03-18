"""
High-level orchestrator: run all matching stages and return detected segments.
"""

import asyncio
import logging
import os
from typing import Dict, List, Tuple

from processing.ffmpeg_runner import get_duration
from processing.fingerprint import fingerprint_video
from processing.audio_match import extract_audio, match_audio_timelines
from processing.video_match import match_visual_fingerprints
from processing.align import combine_matches, detect_inserted_segments, get_keep_segments

logger = logging.getLogger(__name__)

Segment = Tuple[float, float]


async def detect_segments(
    video1_path: str,
    video2_path: str,
    work_dir: str,
    log_file: str | None = None,
) -> Dict:
    """
    Full detection pipeline.

    Returns a dict with:
        - video1_duration (float)
        - video2_duration (float)
        - matched_regions (list of tuples)
        - inserted_segments (list of (start, end))
        - keep_segments (list of (start, end))
    """
    os.makedirs(work_dir, exist_ok=True)

    # ── Durations ──────────────────────────────────────────────────────────────
    logger.info("Getting durations...")
    v1_dur, v2_dur = await asyncio.gather(
        get_duration(video1_path),
        get_duration(video2_path),
    )
    logger.info("V1 duration=%.2fs  V2 duration=%.2fs", v1_dur, v2_dur)

    # ── Stage 1: Visual fingerprinting ─────────────────────────────────────────
    logger.info("Stage 1: Visual fingerprinting...")
    fp1, fp2 = await asyncio.gather(
        fingerprint_video(video1_path, work_dir, "v1", log_file=log_file),
        fingerprint_video(video2_path, work_dir, "v2", log_file=log_file),
    )

    visual_matches = await asyncio.to_thread(match_visual_fingerprints, fp1, fp2)
    logger.info("Visual matches: %d", len(visual_matches))

    # ── Stage 2: Audio matching ────────────────────────────────────────────────
    logger.info("Stage 2: Audio fingerprinting and matching...")
    wav1 = os.path.join(work_dir, "v1_audio.wav")
    wav2 = os.path.join(work_dir, "v2_audio.wav")
    await asyncio.gather(
        extract_audio(video1_path, wav1, log_file=log_file),
        extract_audio(video2_path, wav2, log_file=log_file),
    )
    audio_matches = await match_audio_timelines(wav1, wav2)
    logger.info("Audio matches: %d", len(audio_matches))

    # ── Stage 3: Combine and align ─────────────────────────────────────────────
    logger.info("Stage 3: Aligning timeline...")
    matched = combine_matches(visual_matches, audio_matches)

    # ── Stage 4: Detect insertions ─────────────────────────────────────────────
    logger.info("Stage 4: Detecting inserted segments...")
    inserted = detect_inserted_segments(matched, v1_dur)
    keep = get_keep_segments(inserted, v1_dur)

    return {
        "video1_duration": v1_dur,
        "video2_duration": v2_dur,
        "matched_regions": matched,
        "inserted_segments": inserted,
        "keep_segments": keep,
    }
