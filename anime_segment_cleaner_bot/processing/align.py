"""
Timeline alignment: combine visual and audio matches into a unified
list of matched regions, then invert to find the inserted/unmatched segments.
"""

import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

# Minimum duration (seconds) for a matched region to be kept
MIN_MATCH_DURATION = 2.0
# Maximum gap between two matched regions to merge them
MAX_GAP_TO_MERGE = 3.0
# Minimum duration for an unmatched segment to be considered an "insertion"
MIN_INSERT_DURATION = 1.5


Region = Tuple[float, float, float, float]  # v1_start, v1_end, v2_start, v2_end
Segment = Tuple[float, float]               # start, end (in Video 1 seconds)


def _merge_regions(regions: List[Region], max_gap: float = MAX_GAP_TO_MERGE) -> List[Region]:
    """Merge overlapping or close regions in Video-1 time."""
    if not regions:
        return []
    sorted_r = sorted(regions, key=lambda r: r[0])
    merged = [list(sorted_r[0])]
    for cur in sorted_r[1:]:
        prev = merged[-1]
        if cur[0] <= prev[1] + max_gap:
            prev[1] = max(prev[1], cur[1])
            prev[3] = max(prev[3], cur[3])
        else:
            merged.append(list(cur))
    return [tuple(m) for m in merged]


def combine_matches(
    visual_matches: List[Region],
    audio_matches: List[Region],
) -> List[Region]:
    """
    Combine visual and audio matched regions into a single unified list.

    Strategy:
    - Pool all regions from both sources.
    - Merge overlapping/adjacent regions.
    - Discard regions shorter than MIN_MATCH_DURATION.
    """
    all_regions = visual_matches + audio_matches
    if not all_regions:
        return []
    merged = _merge_regions(all_regions, max_gap=MAX_GAP_TO_MERGE)
    filtered = [r for r in merged if r[1] - r[0] >= MIN_MATCH_DURATION]
    logger.info(
        "Combined %d visual + %d audio → %d merged → %d filtered regions",
        len(visual_matches), len(audio_matches), len(merged), len(filtered),
    )
    return filtered


def detect_inserted_segments(
    matched_regions: List[Region],
    video1_duration: float,
) -> List[Segment]:
    """
    Invert the matched regions to find the parts of Video 1 NOT matched.

    These are the inserted/extra segments (intro, outro, branded clips, etc.).

    Args:
        matched_regions: Regions in Video 1 that match Video 2 (sorted by v1_start).
        video1_duration: Total duration of Video 1 in seconds.

    Returns:
        List of (start, end) inserted segments in Video 1.
    """
    if not matched_regions:
        # No matches at all — can't detect anything useful
        logger.warning("No matched regions found; cannot detect insertions.")
        return []

    sorted_matched = sorted(matched_regions, key=lambda r: r[0])
    inserted: List[Segment] = []

    # Gap before first matched region
    first_start = sorted_matched[0][0]
    if first_start > MIN_INSERT_DURATION:
        inserted.append((0.0, first_start))

    # Gaps between matched regions
    for i in range(len(sorted_matched) - 1):
        gap_start = sorted_matched[i][1]
        gap_end = sorted_matched[i + 1][0]
        if gap_end - gap_start >= MIN_INSERT_DURATION:
            inserted.append((gap_start, gap_end))

    # Gap after last matched region
    last_end = sorted_matched[-1][1]
    if video1_duration - last_end >= MIN_INSERT_DURATION:
        inserted.append((last_end, video1_duration))

    logger.info(
        "Detected %d inserted segments in Video 1 (duration=%.2fs)",
        len(inserted), video1_duration,
    )
    for seg in inserted:
        logger.info("  Inserted segment: %.2f → %.2f", seg[0], seg[1])
    return inserted


def get_keep_segments(
    inserted: List[Segment],
    video1_duration: float,
) -> List[Segment]:
    """
    Invert the inserted segments to get the parts to KEEP.

    Returns:
        List of (start, end) segments to retain from Video 1.
    """
    if not inserted:
        return [(0.0, video1_duration)]

    sorted_ins = sorted(inserted)
    keep: List[Segment] = []

    prev_end = 0.0
    for start, end in sorted_ins:
        if start > prev_end:
            keep.append((prev_end, start))
        prev_end = end

    if prev_end < video1_duration:
        keep.append((prev_end, video1_duration))

    return [s for s in keep if s[1] - s[0] >= MIN_INSERT_DURATION]
