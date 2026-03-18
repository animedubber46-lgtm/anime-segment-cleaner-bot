"""
Cut individual segments from a video using FFmpeg.
Each segment is extracted as a separate file (lossless stream copy where possible).
"""

import asyncio
import logging
import os
from typing import List, Tuple

from processing.ffmpeg_runner import run_ffmpeg, verify_output

logger = logging.getLogger(__name__)

Segment = Tuple[float, float]


async def cut_segment(
    video_path: str,
    start: float,
    end: float,
    out_path: str,
    log_file: str | None = None,
) -> None:
    """
    Cut a single segment [start, end] from `video_path` into `out_path`.

    Uses stream copy for speed; falls back to re-encode if stream copy fails.
    """
    duration = end - start
    if duration <= 0:
        raise ValueError(f"Invalid segment: start={start}, end={end}")

    try:
        await run_ffmpeg(
            [
                "-ss", str(start),
                "-i", video_path,
                "-t", str(duration),
                "-c", "copy",
                "-avoid_negative_ts", "make_zero",
                "-map_metadata", "-1",
                "-map_chapters", "-1",
                out_path,
            ],
            log_file=log_file,
            timeout=1800,
        )
        await verify_output(out_path)
    except Exception as exc:
        logger.warning("Stream copy failed for segment %.2f-%.2f: %s — trying re-encode", start, end, exc)
        # Remove partial output
        if os.path.exists(out_path):
            os.remove(out_path)
        await run_ffmpeg(
            [
                "-ss", str(start),
                "-i", video_path,
                "-t", str(duration),
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "18",
                "-c:a", "aac",
                "-b:a", "192k",
                "-map_metadata", "-1",
                "-map_chapters", "-1",
                out_path,
            ],
            log_file=log_file,
            timeout=3600,
        )
        await verify_output(out_path)


async def cut_all_segments(
    video_path: str,
    segments: List[Segment],
    out_dir: str,
    prefix: str = "segment",
    log_file: str | None = None,
) -> List[str]:
    """
    Cut multiple segments and return a list of output file paths.

    Args:
        video_path: Source video.
        segments: List of (start, end) in seconds.
        out_dir: Directory for output files.
        prefix: Filename prefix (e.g. "removed", "keep").
        log_file: FFmpeg log path.

    Returns:
        List of output file paths.
    """
    os.makedirs(out_dir, exist_ok=True)
    tasks = []
    out_paths = []
    for i, (start, end) in enumerate(segments):
        ext = os.path.splitext(video_path)[1] or ".mp4"
        out_path = os.path.join(out_dir, f"{prefix}_{i + 1:03d}{ext}")
        out_paths.append(out_path)
        tasks.append(cut_segment(video_path, start, end, out_path, log_file=log_file))

    # Run cuts concurrently (each ffmpeg is an independent subprocess)
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for i, res in enumerate(results):
        if isinstance(res, Exception):
            logger.error("Failed to cut segment %d: %s", i + 1, res)

    # Filter to paths that were successfully created
    return [p for p in out_paths if os.path.isfile(p) and os.path.getsize(p) > 0]
