"""Compare two SRT files to determine if their timestamps are in sync."""
from __future__ import annotations

from pathlib import Path

import chardet
import srt


def _parse_srt(path: str) -> list[srt.Subtitle]:
    raw = Path(path).read_bytes()
    enc = chardet.detect(raw).get("encoding") or "utf-8"
    content = raw.decode(enc, errors="replace").lstrip("﻿")
    return list(srt.parse(content))


def _srt_compatible(
    a_start: float, a_end: float,
    b_start: float, b_end: float,
    start_tol: float,
    end_tol: float = 0.2,
    containment_ratio: float = 0.95,
) -> bool:
    """
    True if two subtitle intervals describe the same speech.

    Case 1 — start times are close: handles trivial matches and minor
    timing differences (e.g. Whisper segmentation rounding, ±200 ms
    subtitle re-timing).

    Case 2 — one interval is almost fully contained in the other AND
    their end times are close: handles chunking/segmentation mismatches
    where one file splits an entry into two.  The "second half" of the
    split is fully inside the longer entry and ends at roughly the same
    time.  The end-time check prevents false positives where an offset
    entry accidentally fits inside a longer entry (e.g. a +2 s offset on
    a 3 s parent produces an 80 % contained child whose end differs by
    ~2 s from the parent's end — well above end_tol).
    """
    if abs(a_start - b_start) <= start_tol:
        return True
    overlap = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    min_dur = min(a_end - a_start, b_end - b_start)
    if min_dur > 0 and overlap / min_dur >= containment_ratio:
        if abs(a_end - b_end) <= end_tol:
            return True
    return False


def are_srt_files_synced(
    path_a: str,
    path_b: str,
    threshold_ms: float = 500.0,
    min_match_pct: float = 0.95,
) -> bool:
    """
    Return True if the two SRT files are considered in sync.

    Uses bidirectional compatibility matching that is robust to
    chunking/segmentation differences between the two files.  For each
    entry in A, at least one entry in B must be compatible; and vice
    versa.  Both directions must reach min_match_pct coverage.

    Two entries are compatible if:
      - their start times are within threshold_ms ms of each other, OR
      - one is ≥95 % contained within the other AND their end times are
        within 200 ms (the split-entry case).

    Parameters
    ----------
    path_a, path_b  : paths to the two SRT files being compared
    threshold_ms    : max acceptable start-time difference (default 500 ms)
    min_match_pct   : fraction of entries that must be covered in each
                      direction (default 0.95)
    """
    entries_a = _parse_srt(path_a)
    entries_b = _parse_srt(path_b)

    if not entries_a or not entries_b:
        return False

    start_tol = threshold_ms / 1000.0
    segs_a = [(e.start.total_seconds(), e.end.total_seconds()) for e in entries_a]
    segs_b = [(e.start.total_seconds(), e.end.total_seconds()) for e in entries_b]

    def _coverage(source, target):
        return sum(
            1 for (xs, xe) in source
            if any(_srt_compatible(xs, xe, ys, ye, start_tol) for (ys, ye) in target)
        )

    pct_a = _coverage(segs_a, segs_b) / len(segs_a)
    pct_b = _coverage(segs_b, segs_a) / len(segs_b)
    return pct_a >= min_match_pct and pct_b >= min_match_pct
