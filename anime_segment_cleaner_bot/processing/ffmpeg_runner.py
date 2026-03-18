"""Safe async FFmpeg / ffprobe subprocess runner."""

import asyncio
import json
import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Default flags applied to every ffmpeg call
FFMPEG_BASE_FLAGS = [
    "-nostdin",
    "-hide_banner",
    "-fflags", "+genpts+igndts",
    "-err_detect", "ignore_err",
    "-ignore_unknown",
]


async def run_ffmpeg(
    args: List[str],
    log_file: Optional[str] = None,
    timeout: int = 7200,
) -> int:
    """
    Run ffmpeg with safety flags.

    Args:
        args: Command arguments (do NOT include the 'ffmpeg' binary itself).
        log_file: If given, stderr is written to this path.
        timeout: Seconds before the process is killed (default 2 hours).

    Returns:
        The process return-code.

    Raises:
        RuntimeError: If the process exits with a non-zero code.
    """
    cmd = ["ffmpeg"] + FFMPEG_BASE_FLAGS + args
    logger.debug("Running: %s", " ".join(cmd))

    stderr_target = asyncio.subprocess.PIPE

    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        log_fh = open(log_file, "ab")  # noqa: WPS515
    else:
        log_fh = None

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr_data = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise RuntimeError(f"ffmpeg timed out after {timeout}s: {' '.join(args[:6])}")

        if log_fh and stderr_data:
            log_fh.write(stderr_data)

        if proc.returncode != 0:
            snippet = stderr_data[-2000:].decode(errors="replace") if stderr_data else ""
            raise RuntimeError(
                f"ffmpeg exited with code {proc.returncode}.\n"
                f"Last stderr:\n{snippet}"
            )
        return proc.returncode
    finally:
        if log_fh:
            log_fh.close()


async def run_ffprobe(path: str) -> Dict[str, Any]:
    """
    Run ffprobe and return parsed JSON output.

    Returns:
        Parsed ffprobe JSON dict.

    Raises:
        RuntimeError on ffprobe failure.
    """
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        "-show_format",
        path,
    ]
    logger.debug("Running: %s", " ".join(cmd))
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on: {path}")
    return json.loads(stdout)


async def get_duration(path: str) -> float:
    """Return video/audio duration in seconds."""
    info = await run_ffprobe(path)
    # Try format-level duration first
    fmt_dur = info.get("format", {}).get("duration")
    if fmt_dur:
        return float(fmt_dur)
    # Fallback: first stream with a duration
    for stream in info.get("streams", []):
        dur = stream.get("duration")
        if dur:
            return float(dur)
    raise RuntimeError(f"Could not determine duration for: {path}")


async def verify_output(path: str) -> None:
    """Raise RuntimeError if output file does not exist or is empty."""
    if not os.path.isfile(path):
        raise RuntimeError(f"Expected output file not found: {path}")
    if os.path.getsize(path) == 0:
        raise RuntimeError(f"Output file is empty: {path}")
