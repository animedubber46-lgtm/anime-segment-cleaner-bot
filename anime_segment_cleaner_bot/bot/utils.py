"""Miscellaneous bot utilities."""

import os
import logging
import shutil
from typing import Optional

logger = logging.getLogger(__name__)


def cleanup_dir(path: str) -> None:
    """Recursively remove a temporary directory."""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
            logger.debug("Cleaned up directory: %s", path)
    except Exception as exc:
        logger.warning("Failed to clean up %s: %s", path, exc)


def cleanup_file(path: Optional[str]) -> None:
    """Remove a single file if it exists."""
    if path and os.path.isfile(path):
        try:
            os.remove(path)
            logger.debug("Cleaned up file: %s", path)
        except Exception as exc:
            logger.warning("Failed to clean up file %s: %s", path, exc)


def make_job_dir(temp_dir: str, job_id: str) -> str:
    """Create and return a unique temp directory for a job."""
    job_dir = os.path.join(temp_dir, job_id)
    os.makedirs(job_dir, exist_ok=True)
    return job_dir


def human_size(n_bytes: int) -> str:
    """Return a human-readable file size string."""
    for unit in ("B", "KB", "MB", "GB"):
        if n_bytes < 1024:
            return f"{n_bytes:.1f} {unit}"
        n_bytes /= 1024
    return f"{n_bytes:.1f} TB"
