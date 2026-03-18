"""
Video fingerprinting via perceptual hashing of sampled frames.

Frames are extracted at a fixed interval using FFmpeg and then hashed
with the dHash algorithm (difference hash) via imagehash / Pillow.
"""

import asyncio
import logging
import os
from typing import List, Tuple

import imagehash
from PIL import Image

from processing.ffmpeg_runner import run_ffmpeg

logger = logging.getLogger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────────

# Seconds between sampled frames (keyframe-level pass)
SAMPLE_INTERVAL_COARSE = 2.0
# Seconds between frames for denser analysis pass
SAMPLE_INTERVAL_FINE = 0.5
# Resize target for hashing (keeps computation fast)
HASH_RESIZE = (64, 36)


# ── Frame extraction ───────────────────────────────────────────────────────────

async def extract_frames(
    video_path: str,
    out_dir: str,
    interval: float = SAMPLE_INTERVAL_COARSE,
    log_file: str | None = None,
) -> List[Tuple[float, str]]:
    """
    Extract one frame per `interval` seconds from `video_path` into `out_dir`.

    Returns:
        List of (timestamp_seconds, frame_path) sorted by timestamp.
    """
    os.makedirs(out_dir, exist_ok=True)
    # Pattern: frame_%07d.jpg
    pattern = os.path.join(out_dir, "frame_%07d.jpg")
    fps_expr = f"1/{interval}"

    await run_ffmpeg(
        [
            "-i", video_path,
            "-vf", f"fps={fps_expr},scale={HASH_RESIZE[0]}:{HASH_RESIZE[1]}",
            "-vsync", "vfr",
            "-q:v", "3",
            "-map_metadata", "-1",
            "-map_chapters", "-1",
            pattern,
        ],
        log_file=log_file,
        timeout=1800,
    )

    frames = sorted(
        [f for f in os.listdir(out_dir) if f.startswith("frame_") and f.endswith(".jpg")]
    )
    result: List[Tuple[float, str]] = []
    for i, fname in enumerate(frames):
        ts = i * interval
        result.append((ts, os.path.join(out_dir, fname)))
    return result


# ── Perceptual hashing ─────────────────────────────────────────────────────────

def hash_frame(path: str) -> imagehash.ImageHash:
    """Return a dHash for a frame image file."""
    img = Image.open(path).convert("L")  # grayscale
    return imagehash.dhash(img, hash_size=8)


def build_fingerprint(frames: List[Tuple[float, str]]) -> List[Tuple[float, imagehash.ImageHash]]:
    """
    Build a fingerprint sequence: list of (timestamp, hash) pairs.

    Args:
        frames: Output from extract_frames().

    Returns:
        List of (timestamp, ImageHash).
    """
    fingerprint = []
    for ts, path in frames:
        try:
            h = hash_frame(path)
            fingerprint.append((ts, h))
        except Exception as exc:
            logger.warning("Skipping frame %s due to error: %s", path, exc)
    return fingerprint


def hash_distance(h1: imagehash.ImageHash, h2: imagehash.ImageHash) -> int:
    """Return Hamming distance between two hashes (0 = identical)."""
    return h1 - h2


# ── Coarse + fine extraction ───────────────────────────────────────────────────

async def fingerprint_video(
    video_path: str,
    work_dir: str,
    label: str = "video",
    fine: bool = False,
    log_file: str | None = None,
) -> List[Tuple[float, imagehash.ImageHash]]:
    """
    Full pipeline: extract frames → hash → return fingerprint.

    Args:
        video_path: Path to the video file.
        work_dir: Directory for temporary frame images.
        label: Subfolder name within work_dir.
        fine: If True, use finer sampling interval.
        log_file: FFmpeg log file path.

    Returns:
        Fingerprint (list of (timestamp, hash)).
    """
    interval = SAMPLE_INTERVAL_FINE if fine else SAMPLE_INTERVAL_COARSE
    frame_dir = os.path.join(work_dir, f"frames_{label}")
    logger.info(
        "Extracting frames from %s (interval=%.1fs, dir=%s)",
        label, interval, frame_dir,
    )
    frames = await extract_frames(video_path, frame_dir, interval=interval, log_file=log_file)
    logger.info("Extracted %d frames from %s. Building hashes...", len(frames), label)
    fp = build_fingerprint(frames)
    logger.info("Fingerprint ready: %d hashes for %s", len(fp), label)
    return fp
