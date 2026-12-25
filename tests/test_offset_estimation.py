"""
Tests for offset_estimator and offset_applier.

Learning examples used (all relative to learning_examples/):
  Example 1: step-wise offset — entries 1-167 in sync, entries 168+ shifted ~-1593 ms
             (original runs late by ~1.593 s starting at entry 168)
  Example 2: constant +1000 ms (original runs 1 s early; add +1000 ms to fix)
  Example 3: constant +700 ms
  Example 4: constant +2000 ms
  Example 5: perfectly in sync (offset ~0)

Run with:
    .venv\\Scripts\\python -m pytest tests/test_offset_estimation.py -v
"""
from __future__ import annotations

import math
import os
import random
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from modules.offset_applier import apply_offsets
from modules.offset_estimator import OffsetSegment, estimate_offsets, _parse_srt_entries
from modules.sync_evaluator import are_srt_files_synced
from modules.validator import SRTValidator

EXAMPLES = Path(__file__).parent.parent / "learning_examples"


# ---------------------------------------------------------------------------
# SRT test helpers
# ---------------------------------------------------------------------------

def _srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _make_srt(entries: list[tuple[float, float, str]]) -> str:
    lines: list[str] = []
    for i, (start, end, text) in enumerate(entries, 1):
        lines += [str(i), f"{_srt_time(start)} --> {_srt_time(end)}", text, ""]
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".srt", delete=False, encoding="utf-8"
    )
    tmp.write("\n".join(lines))
    tmp.close()
    return tmp.name


def _apply_and_verify(
    transl_path: str,
    transc_path: str,
    method: str = "structural",
    video_path: str | None = None,
) -> tuple[bool, list[OffsetSegment]]:
    """Full pipeline: estimate → apply → check sync. Returns (is_synced, segments)."""
    segments = estimate_offsets(transl_path, transc_path, method=method, video_path=video_path)
    with tempfile.NamedTemporaryFile(suffix=".srt", delete=False) as f:
        output_path = f.name
    try:
        apply_offsets(transl_path, segments, output_path)
        synced = are_srt_files_synced(output_path, transc_path)
    finally:
        os.unlink(output_path)
    return synced, segments


# ---------------------------------------------------------------------------
# Group 1 — Integration: estimate → apply → are_srt_files_synced returns True
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("example_num", [2, 3, 4])
def test_constant_offset_pipeline(example_num: int) -> None:
    folder = EXAMPLES / f"Example_{example_num}"
    synced, _ = _apply_and_verify(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert synced, (
        f"Example {example_num}: pipeline did not produce synced output"
    )


def test_step_wise_offset_pipeline() -> None:
    folder = EXAMPLES / "Example_1"
    synced, segments = _apply_and_verify(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert synced, "Example 1: step-wise pipeline did not produce synced output"
    assert len(segments) == 2, f"Example 1: expected 2 segments, got {len(segments)}"


def test_already_synced_is_near_zero_offset() -> None:
    folder = EXAMPLES / "Example_5"
    _, segments = _apply_and_verify(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    for seg in segments:
        assert abs(seg.offset_ms) < 150, (
            f"Example 5 (already synced): expected near-zero offset, got {seg.offset_ms:.1f} ms"
        )


# ---------------------------------------------------------------------------
# Group 2 — Offset value assertions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("example_num,expected_ms,tol_ms", [
    (2, 1000.0, 150),
    (3,  700.0, 150),
    (4, 2000.0, 150),
])
def test_constant_offset_value(example_num: int, expected_ms: float, tol_ms: float) -> None:
    folder = EXAMPLES / f"Example_{example_num}"
    segments = estimate_offsets(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert len(segments) == 1, (
        f"Example {example_num}: expected 1 segment, got {len(segments)}"
    )
    actual = segments[0].offset_ms
    assert abs(actual - expected_ms) <= tol_ms, (
        f"Example {example_num}: offset {actual:.1f} ms not within {tol_ms} ms "
        f"of expected {expected_ms:.1f} ms"
    )


def test_step_wise_offset_values() -> None:
    """Example 1: seg1 offset ≈ 0 ms, seg2 offset ≈ -1593 ms, breakpoint ~541-546 s."""
    folder = EXAMPLES / "Example_1"
    segments = estimate_offsets(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert len(segments) == 2, f"Expected 2 segments, got {len(segments)}: {segments}"

    seg1, seg2 = segments
    assert abs(seg1.offset_ms) < 150, (
        f"Segment 1 (entries 1-167, in sync): offset {seg1.offset_ms:.1f} ms should be ~0"
    )
    # Entry 168: original=545.620s, gt=544.027s → offset = 544.027-545.620 = -1.593s = -1593ms
    assert abs(seg2.offset_ms - (-1593.0)) < 150, (
        f"Segment 2 (entries 168+): offset {seg2.offset_ms:.1f} ms should be ~-1593 ms"
    )
    # Entry 167 ends at 541.375s; entry 168 starts at 545.620s in original
    # Breakpoint midpoint ≈ 543.5s.  Accept a generous window around that.
    assert 530.0 < seg1.end_time < 560.0, (
        f"Breakpoint at {seg1.end_time:.1f} s is outside expected window [530, 560]"
    )


# ---------------------------------------------------------------------------
# Group 3 — Synthetic tests with known offsets
# ---------------------------------------------------------------------------

def test_synthetic_constant_offset() -> None:
    OFFSET_S = 2.5
    transl_entries = [(i * 3.0, i * 3.0 + 2.0, f"Entry {i}") for i in range(50)]
    transc_entries = [(s + OFFSET_S, e + OFFSET_S, t) for s, e, t in transl_entries]
    transl = _make_srt(transl_entries)
    transc = _make_srt(transc_entries)
    try:
        segs = estimate_offsets(transl, transc)
        assert len(segs) == 1, f"Expected 1 segment, got {len(segs)}"
        assert abs(segs[0].offset_ms - OFFSET_S * 1000) < 150, (
            f"Expected {OFFSET_S*1000:.0f} ms, got {segs[0].offset_ms:.1f} ms"
        )
    finally:
        os.unlink(transl)
        os.unlink(transc)


def test_synthetic_step_wise_offset() -> None:
    dur, gap = 2.0, 1.0
    n_per = 40
    step = dur + gap

    seg1_entries = [(i * step, i * step + dur, f"E{i}") for i in range(n_per)]
    bp_start = n_per * step
    seg2_transl = [(bp_start + i * step, bp_start + i * step + dur, f"E{n_per+i}")
                   for i in range(n_per)]
    seg2_transc = [(bp_start + i * step + 3.0, bp_start + i * step + dur + 3.0, f"E{n_per+i}")
                   for i in range(n_per)]

    transl = _make_srt(seg1_entries + seg2_transl)
    transc = _make_srt(seg1_entries + seg2_transc)
    try:
        segs = estimate_offsets(transl, transc)
        assert len(segs) == 2, f"Expected 2 segments, got {len(segs)}"
        assert abs(segs[0].offset_ms) < 150, (
            f"Segment 1: expected ~0 ms, got {segs[0].offset_ms:.1f} ms"
        )
        assert abs(segs[1].offset_ms - 3000.0) < 150, (
            f"Segment 2: expected +3000 ms, got {segs[1].offset_ms:.1f} ms"
        )
    finally:
        os.unlink(transl)
        os.unlink(transc)


def test_synthetic_with_omissions() -> None:
    random.seed(42)
    N = 100
    OFFSET_S = 1.5
    all_entries = [(i * 3.0, i * 3.0 + 2.0, f"Entry {i}") for i in range(N)]
    transl = _make_srt(all_entries)
    transc_entries = [
        (s + OFFSET_S, e + OFFSET_S, t)
        for s, e, t in all_entries
        if random.random() > 0.05
    ]
    transc = _make_srt(transc_entries)
    try:
        segs = estimate_offsets(transl, transc)
        assert len(segs) == 1, f"Expected 1 segment, got {len(segs)}"
        assert abs(segs[0].offset_ms - OFFSET_S * 1000) < 150, (
            f"Expected {OFFSET_S*1000:.0f} ms, got {segs[0].offset_ms:.1f} ms"
        )
    finally:
        os.unlink(transl)
        os.unlink(transc)


# ---------------------------------------------------------------------------
# Group 4 — Applier unit tests
# ---------------------------------------------------------------------------

def test_applier_no_negative_timestamps() -> None:
    transl = _make_srt([(5.0, 7.0, "Early subtitle")])
    segs = [OffsetSegment(0.0, math.inf, -10_000.0)]
    with tempfile.NamedTemporaryFile(suffix=".srt", delete=False) as f:
        out = f.name
    try:
        apply_offsets(transl, segs, out)
        parsed = _parse_srt_entries(out)
        assert all(e.start.total_seconds() >= 0 for e in parsed)
        assert all(e.end.total_seconds() >= 0 for e in parsed)
        assert all(e.end >= e.start for e in parsed)
    finally:
        os.unlink(transl)
        os.unlink(out)


def test_applier_segment_boundary_assignment() -> None:
    transl = _make_srt([
        (10.0, 12.0, "Before break"),
        (50.0, 52.0, "After break"),
    ])
    segs = [
        OffsetSegment(0.0, 30.0, 1_000.0),
        OffsetSegment(30.0, math.inf, 2_000.0),
    ]
    with tempfile.NamedTemporaryFile(suffix=".srt", delete=False) as f:
        out = f.name
    try:
        apply_offsets(transl, segs, out)
        parsed = _parse_srt_entries(out)
        assert abs(parsed[0].start.total_seconds() - 11.0) < 0.01, (
            f"Entry at t=10 + 1000ms: expected 11.0 s, got {parsed[0].start.total_seconds():.3f}"
        )
        assert abs(parsed[1].start.total_seconds() - 52.0) < 0.01, (
            f"Entry at t=50 + 2000ms: expected 52.0 s, got {parsed[1].start.total_seconds():.3f}"
        )
    finally:
        os.unlink(transl)
        os.unlink(out)


def test_applier_output_passes_validator() -> None:
    folder = EXAMPLES / "Example_2"
    segs = estimate_offsets(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    with tempfile.NamedTemporaryFile(suffix=".srt", delete=False) as f:
        out = f.name
    try:
        apply_offsets(str(folder / "subs_original.srt"), segs, out)
        issues = SRTValidator(out).validate()
        assert not issues, f"Output SRT has validation issues: {issues}"
    finally:
        os.unlink(out)


# ---------------------------------------------------------------------------
# Group 5 — Contract invariants
# ---------------------------------------------------------------------------

def test_segments_cover_zero_to_inf() -> None:
    folder = EXAMPLES / "Example_2"
    segs = estimate_offsets(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert segs[0].start_time == 0.0, f"First segment must start at 0.0, got {segs[0].start_time}"
    assert segs[-1].end_time == math.inf, (
        f"Last segment must end at inf, got {segs[-1].end_time}"
    )
    for i in range(len(segs) - 1):
        assert segs[i].end_time == segs[i + 1].start_time, (
            f"Gap or overlap between segments {i} and {i+1}: "
            f"{segs[i].end_time} vs {segs[i+1].start_time}"
        )


def test_single_entry_srt() -> None:
    transl = _make_srt([(5.0, 7.0, "Hello")])
    transc = _make_srt([(6.0, 8.0, "Hello")])
    try:
        segs = estimate_offsets(transl, transc)
        assert len(segs) == 1
        assert abs(segs[0].offset_ms - 1000.0) < 150, (
            f"Single entry: expected +1000 ms, got {segs[0].offset_ms:.1f} ms"
        )
    finally:
        os.unlink(transl)
        os.unlink(transc)


def test_empty_srt_returns_one_zero_segment() -> None:
    transl = _make_srt([])
    transc = _make_srt([(1.0, 2.0, "Something")])
    try:
        segs = estimate_offsets(transl, transc)
        assert len(segs) == 1
        assert segs[0].offset_ms == 0.0
        assert segs[0].start_time == 0.0
        assert segs[0].end_time == math.inf
    finally:
        os.unlink(transl)
        os.unlink(transc)
