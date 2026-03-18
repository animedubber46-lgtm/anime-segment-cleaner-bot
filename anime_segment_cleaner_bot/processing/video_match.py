"""
Visual frame-level matching between two video fingerprints.

Given two fingerprints (list of (timestamp, hash)), find the matching
timeline segments using a sliding window approach similar to audio matching,
but using Hamming distance of perceptual hashes.
"""

import logging
from typing import List, Tuple

import imagehash

logger = logging.getLogger(__name__)

# Hamming distance threshold: lower = stricter matching.
# dHash 8x8 = 64 bits; a distance ≤ 10 (~16%) is typically a match.
HASH_MATCH_THRESHOLD = 10

# Window (in frame count) used for region-level voting
WINDOW_SIZE = 5

# Minimum fraction of frames in a window that must match
WINDOW_MATCH_RATIO = 0.6


Fingerprint = List[Tuple[float, imagehash.ImageHash]]
MatchedRegion = Tuple[float, float, float, float]  # v1_start, v1_end, v2_start, v2_end


def _frames_match(h1: imagehash.ImageHash, h2: imagehash.ImageHash) -> bool:
    return (h1 - h2) <= HASH_MATCH_THRESHOLD


def _best_match_in_v2(
    query_hash: imagehash.ImageHash,
    fp2: Fingerprint,
    search_start_idx: int,
    search_window: int = 60,
) -> Tuple[int, float]:
    """
    Find the best matching frame in fp2 near search_start_idx.

    Returns (index_in_fp2, timestamp_in_v2) or (-1, -1.0) if none found.
    """
    end_idx = min(len(fp2), search_start_idx + search_window)
    start_idx = max(0, search_start_idx - search_window // 2)
    best_dist = 9999
    best_idx = -1
    for idx in range(start_idx, end_idx):
        d = query_hash - fp2[idx][1]
        if d < best_dist:
            best_dist = d
            best_idx = idx
    if best_dist <= HASH_MATCH_THRESHOLD:
        return best_idx, fp2[best_idx][0]
    return -1, -1.0


def match_visual_fingerprints(
    fp1: Fingerprint,
    fp2: Fingerprint,
) -> List[MatchedRegion]:
    """
    Find matching continuous regions between fp1 (video 1) and fp2 (video 2).

    Uses a greedy scan: for each frame in fp1, try to find a matching frame
    in fp2 near the expected position, then grow/shrink regions.

    Returns:
        List of (v1_start, v1_end, v2_start, v2_end) in seconds.
    """
    if not fp1 or not fp2:
        return []

    n1 = len(fp1)
    n2 = len(fp2)

    # Map: fp1_idx -> best fp2_idx (-1 = no match)
    fp2_ptr = 0
    matches: List[Tuple[int, int]] = []  # (fp1_idx, fp2_idx)

    for i, (ts1, h1) in enumerate(fp1):
        j, _ = _best_match_in_v2(h1, fp2, fp2_ptr, search_window=max(30, n2 // 10))
        if j >= 0:
            matches.append((i, j))
            fp2_ptr = j  # advance anchor
        else:
            matches.append((i, -1))

    # Smooth: use a rolling window to suppress isolated false matches
    matched_flags = [m[1] >= 0 for m in matches]
    smoothed = list(matched_flags)
    half = WINDOW_SIZE // 2
    for i in range(n1):
        window = matched_flags[max(0, i - half) : i + half + 1]
        ratio = sum(window) / len(window)
        smoothed[i] = ratio >= WINDOW_MATCH_RATIO

    # Convert smoothed bool array to contiguous matched regions
    regions: List[MatchedRegion] = []
    in_region = False
    region_start_v1 = 0.0
    region_start_v2 = 0.0
    region_end_v1 = 0.0
    region_end_v2 = 0.0

    for i, is_match in enumerate(smoothed):
        ts1 = fp1[i][0]
        v2_idx = matches[i][1]
        ts2 = fp2[v2_idx][0] if v2_idx >= 0 else -1.0

        if is_match and not in_region:
            in_region = True
            region_start_v1 = ts1
            region_start_v2 = ts2 if ts2 >= 0 else ts1
        elif is_match and in_region:
            region_end_v1 = ts1
            if ts2 >= 0:
                region_end_v2 = ts2
        elif not is_match and in_region:
            in_region = False
            if region_end_v1 > region_start_v1:
                regions.append(
                    (region_start_v1, region_end_v1, region_start_v2, region_end_v2)
                )

    if in_region and region_end_v1 > region_start_v1:
        regions.append(
            (region_start_v1, region_end_v1, region_start_v2, region_end_v2)
        )

    logger.info("Visual matching found %d matched regions", len(regions))
    return regions
