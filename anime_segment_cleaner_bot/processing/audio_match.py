"""
Audio fingerprinting and matching using MFCC features via librosa.

Pipeline:
1. Extract WAV audio from both videos using FFmpeg.
2. Compute MFCC features with delta + delta-delta.
3. Use sliding-window cross-correlation to find the best audio alignment.
4. Return a list of (v1_start, v1_end, v2_start, v2_end) matched regions.
"""

import asyncio
import logging
import os
from typing import List, Tuple

import librosa
import numpy as np

from processing.ffmpeg_runner import run_ffmpeg, get_duration

logger = logging.getLogger(__name__)

# ── Config ─────────────────────────────────────────────────────────────────────

SAMPLE_RATE = 11025       # Low SR is fast and sufficient for fingerprinting
HOP_LENGTH = 512
N_MFCC = 20
CHUNK_SEC = 30.0          # Seconds per MFCC chunk for sliding window
MIN_MATCH_DURATION = 1.0  # Minimum length (s) for a region to be considered matched


# ── Audio extraction ───────────────────────────────────────────────────────────

async def extract_audio(video_path: str, out_wav: str, log_file: str | None = None) -> None:
    """Extract mono 11025 Hz WAV from a video."""
    await run_ffmpeg(
        [
            "-i", video_path,
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", str(SAMPLE_RATE),
            "-ac", "1",
            "-map_metadata", "-1",
            "-map_chapters", "-1",
            out_wav,
        ],
        log_file=log_file,
        timeout=1800,
    )


# ── MFCC computation ───────────────────────────────────────────────────────────

def compute_mfcc(wav_path: str) -> np.ndarray:
    """
    Compute normalized MFCC + delta + delta-delta for the entire WAV.

    Returns:
        ndarray of shape (n_frames, n_features).
    """
    y, sr = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=N_MFCC, hop_length=HOP_LENGTH)
    delta = librosa.feature.delta(mfcc)
    delta2 = librosa.feature.delta(mfcc, order=2)
    features = np.vstack([mfcc, delta, delta2]).T  # (n_frames, 3 * N_MFCC)
    # Z-score normalize per feature
    mean = features.mean(axis=0, keepdims=True)
    std = features.std(axis=0, keepdims=True) + 1e-9
    return (features - mean) / std


def frames_to_seconds(n_frames: int) -> float:
    return n_frames * HOP_LENGTH / SAMPLE_RATE


def seconds_to_frames(sec: float) -> int:
    return int(sec * SAMPLE_RATE / HOP_LENGTH)


# ── Sliding-window matching ────────────────────────────────────────────────────

def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Mean cosine similarity between two equal-length feature matrices."""
    dot = np.sum(a * b, axis=1)
    norm_a = np.linalg.norm(a, axis=1) + 1e-9
    norm_b = np.linalg.norm(b, axis=1) + 1e-9
    return float(np.mean(dot / (norm_a * norm_b)))


def _sliding_match(
    feat1: np.ndarray,
    feat2: np.ndarray,
    chunk_frames: int,
    step_frames: int,
    similarity_threshold: float = 0.75,
) -> List[Tuple[int, int, int, int]]:
    """
    Slide a window over feat1 and find the best matching position in feat2.

    Returns list of (v1_start_frame, v1_end_frame, v2_start_frame, v2_end_frame).
    """
    matches: List[Tuple[int, int, int, int]] = []
    n1 = len(feat1)
    n2 = len(feat2)

    if n1 < chunk_frames or n2 < chunk_frames:
        return matches

    i = 0
    while i + chunk_frames <= n1:
        query = feat1[i : i + chunk_frames]
        best_score = -1.0
        best_j = -1
        j = 0
        while j + chunk_frames <= n2:
            candidate = feat2[j : j + chunk_frames]
            score = cosine_similarity(query, candidate)
            if score > best_score:
                best_score = score
                best_j = j
            j += step_frames

        if best_score >= similarity_threshold and best_j >= 0:
            matches.append((i, i + chunk_frames, best_j, best_j + chunk_frames))
        i += step_frames

    return matches


def merge_match_regions(
    raw_matches: List[Tuple[int, int, int, int]],
    gap_frames: int = 10,
) -> List[Tuple[int, int, int, int]]:
    """
    Merge overlapping/adjacent match regions into contiguous blocks.

    Input/output: (v1_start, v1_end, v2_start, v2_end) in frames.
    """
    if not raw_matches:
        return []
    sorted_matches = sorted(raw_matches, key=lambda x: x[0])
    merged = [list(sorted_matches[0])]
    for cur in sorted_matches[1:]:
        prev = merged[-1]
        if cur[0] <= prev[1] + gap_frames:
            prev[1] = max(prev[1], cur[1])
            prev[3] = max(prev[3], cur[3])
        else:
            merged.append(list(cur))
    return [tuple(m) for m in merged]


# ── Public API ─────────────────────────────────────────────────────────────────

async def match_audio_timelines(
    wav1: str,
    wav2: str,
    similarity_threshold: float = 0.75,
) -> List[Tuple[float, float, float, float]]:
    """
    Match audio timelines between two WAV files.

    Returns:
        List of (v1_start_sec, v1_end_sec, v2_start_sec, v2_end_sec)
        representing regions in Video 1 that have a matching region in Video 2.
    """
    logger.info("Computing MFCC for video 1 audio...")
    feat1 = await asyncio.to_thread(compute_mfcc, wav1)
    logger.info("Computing MFCC for video 2 audio... (feat1 shape=%s)", feat1.shape)
    feat2 = await asyncio.to_thread(compute_mfcc, wav2)
    logger.info("feat2 shape=%s", feat2.shape)

    chunk_frames = seconds_to_frames(CHUNK_SEC)
    step_frames = max(1, chunk_frames // 4)

    logger.info(
        "Sliding window match: chunk=%d frames (%.1fs), step=%d frames",
        chunk_frames, CHUNK_SEC, step_frames,
    )

    raw = await asyncio.to_thread(
        _sliding_match, feat1, feat2, chunk_frames, step_frames, similarity_threshold
    )
    merged = merge_match_regions(raw, gap_frames=step_frames)

    # Convert to seconds
    result = []
    for v1s, v1e, v2s, v2e in merged:
        s1 = frames_to_seconds(v1s)
        e1 = frames_to_seconds(v1e)
        s2 = frames_to_seconds(v2s)
        e2 = frames_to_seconds(v2e)
        if e1 - s1 >= MIN_MATCH_DURATION:
            result.append((s1, e1, s2, e2))

    logger.info("Audio match found %d matched regions", len(result))
    return result
