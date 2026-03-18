"""
Concatenate multiple video segments into one final video using FFmpeg concat demuxer.
"""

import logging
import os
import tempfile
from typing import List

from processing.ffmpeg_runner import run_ffmpeg, verify_output

logger = logging.getLogger(__name__)


async def concat_videos(
    segment_paths: List[str],
    out_path: str,
    log_file: str | None = None,
) -> None:
    """
    Concatenate a list of video segment files into `out_path`.

    Uses the FFmpeg concat demuxer (stream copy). Falls back to filter_complex
    concat if stream copy fails (different codecs / containers).

    Args:
        segment_paths: Ordered list of video file paths to join.
        out_path: Destination file path.
        log_file: FFmpeg stderr log path.
    """
    if not segment_paths:
        raise ValueError("No segments provided to concatenate.")

    if len(segment_paths) == 1:
        # Single segment — just copy it
        import shutil
        shutil.copy2(segment_paths[0], out_path)
        return

    # Write concat list file
    list_file = out_path + ".concat_list.txt"
    try:
        with open(list_file, "w", encoding="utf-8") as fh:
            for path in segment_paths:
                # ffmpeg concat demuxer requires absolute paths or properly escaped paths
                abs_path = os.path.abspath(path)
                fh.write(f"file '{abs_path}'\n")

        try:
            await run_ffmpeg(
                [
                    "-f", "concat",
                    "-safe", "0",
                    "-i", list_file,
                    "-c", "copy",
                    "-map_metadata", "-1",
                    "-map_chapters", "-1",
                    out_path,
                ],
                log_file=log_file,
                timeout=3600,
            )
            await verify_output(out_path)
        except Exception as exc:
            logger.warning("Stream copy concat failed: %s — trying re-encode concat", exc)
            if os.path.exists(out_path):
                os.remove(out_path)
            # Build filter_complex concat
            inputs = []
            for path in segment_paths:
                inputs += ["-i", path]
            n = len(segment_paths)
            filter_str = "".join(f"[{i}:v][{i}:a]" for i in range(n))
            filter_str += f"concat=n={n}:v=1:a=1[vout][aout]"
            await run_ffmpeg(
                inputs + [
                    "-filter_complex", filter_str,
                    "-map", "[vout]",
                    "-map", "[aout]",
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
                timeout=7200,
            )
            await verify_output(out_path)
    finally:
        if os.path.exists(list_file):
            os.remove(list_file)
