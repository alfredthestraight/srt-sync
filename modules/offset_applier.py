"""Apply piecewise-constant offsets to a translation SRT file."""
from __future__ import annotations

import bisect
import datetime
from pathlib import Path

import srt

from modules.offset_estimator import OffsetSegment, _parse_srt_entries


def _shift_timedelta(td: datetime.timedelta, offset_ms: float) -> datetime.timedelta:
    shifted_ms = td.total_seconds() * 1000.0 + offset_ms
    shifted_ms = max(shifted_ms, 0.0)
    return datetime.timedelta(milliseconds=shifted_ms)


def apply_offsets(
    transl_path: str,
    offset_segments: list[OffsetSegment],
    output_path: str,
) -> None:
    """Write a corrected SRT to output_path with offsets applied.

    Each entry's segment is determined by its start time.  Both start and
    end are shifted by the segment's offset_ms.  Timestamps are clamped to
    ≥ 0.  If clamping would make start ≥ end, end is set to start + original
    duration.  Consecutive entries whose end > next entry's start are trimmed.
    """
    entries = _parse_srt_entries(transl_path)
    if not entries or not offset_segments:
        Path(output_path).write_text(
            srt.compose(entries), encoding="utf-8"
        )
        return

    # Sort segments by start_time for bisect lookup
    seg_starts = [s.start_time for s in offset_segments]

    def _find_offset_ms(entry_start_s: float) -> float:
        idx = bisect.bisect_right(seg_starts, entry_start_s) - 1
        idx = max(idx, 0)
        return offset_segments[idx].offset_ms

    shifted: list[srt.Subtitle] = []
    for entry in entries:
        orig_dur = entry.end - entry.start
        offset_ms = _find_offset_ms(entry.start.total_seconds())
        new_start = _shift_timedelta(entry.start, offset_ms)
        new_end = _shift_timedelta(entry.end, offset_ms)
        # Preserve duration if clamping collapsed the interval
        if new_start >= new_end:
            new_end = new_start + orig_dur
        shifted.append(
            srt.Subtitle(
                index=entry.index,
                start=new_start,
                end=new_end,
                content=entry.content,
                proprietary=entry.proprietary,
            )
        )

    # Repair overlaps: trim entry[i].end if it reaches into entry[i+1].start
    one_ms = datetime.timedelta(milliseconds=1)
    for i in range(len(shifted) - 1):
        if shifted[i].end > shifted[i + 1].start:
            trimmed = max(shifted[i + 1].start - one_ms, shifted[i].start + one_ms)
            shifted[i] = srt.Subtitle(
                index=shifted[i].index,
                start=shifted[i].start,
                end=trimmed,
                content=shifted[i].content,
                proprietary=shifted[i].proprietary,
            )

    Path(output_path).write_text(srt.compose(shifted), encoding="utf-8")
