"""
Verify that are_srt_files_synced correctly distinguishes synced from unsynced pairs.

Examples 1–4: subs_original.srt is out of sync with subs_ground_truth.srt
  - Example 1: step-wise offset (~1.594 s shift beginning at entry 168)
  - Example 2: constant +1.000 s offset throughout
  - Example 3: constant ~0.700 s offset throughout
  - Example 4: constant ~2.000 s offset throughout

Example 5: subs_original.srt IS in sync (identical timing to subs_ground_truth.srt)

Example 6: subs_original.srt IS in sync with subs_ground_truth.srt despite a
  chunking/segmentation mismatch (one file splits an entry the other file merges)

Run with:
    .venv\\Scripts\\python -m pytest tests/ -v
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from modules.sync_evaluator import are_srt_files_synced


# ── SRT helper ────────────────────────────────────────────────────────────────

def _srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    h,  ms = divmod(ms, 3_600_000)
    m,  ms = divmod(ms, 60_000)
    s,  ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

4
def _make_srt(entries: list[tuple[float, float, str]]) -> str:
    lines: list[str] = []
    for i, (start, end, text) in enumerate(entries, start=1):
        lines += [str(i), f"{_srt_time(start)} --> {_srt_time(end)}", text, ""]
    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".srt", delete=False, encoding="utf-8"
    )
    tmp.write("\n".join(lines))
    tmp.close()
    return tmp.name

EXAMPLES = Path(__file__).parent.parent / "learning_examples"


@pytest.mark.parametrize(
    "example_num, reason",
    [
        (1, "step-wise ~1.594 s offset starting at entry 168"),
        (2, "constant +1.000 s offset throughout"),
        (3, "constant ~0.700 s offset throughout"),
        (4, "constant ~2.000 s offset throughout"),
    ],
)
def test_unsynced_pair_detected(example_num: int, reason: str) -> None:
    folder = EXAMPLES / f"Example_{example_num}"
    result = are_srt_files_synced(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert not result, (
        f"Example {example_num} ({reason}): "
        f"expected subs_original to be detected as NOT in sync with subs_ground_truth"
    )


def test_synced_pair_detected() -> None:
    folder = EXAMPLES / "Example_5"
    result = are_srt_files_synced(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert result, (
        "Example 5: expected already-synced SRT files to be detected as in sync"
    )


def test_chunking_mismatch_real_files_is_synced() -> None:
    folder = EXAMPLES / "Example_6"
    result = are_srt_files_synced(
        str(folder / "subs_original.srt"),
        str(folder / "subs_ground_truth.srt"),
    )
    assert result, (
        "Example 6: transcription (split segmentation) and subtitles (merged entry) "
        "describe the same speech — expected to be detected as in sync"
    )


# ── Chunking / segmentation mismatch tests ───────────────────────────────────

def test_chunking_mismatch_with_aligned_starts_is_synced() -> None:
    """
    A has 1 entry for a sentence; B splits it into 2 with identical start times.
    Same timing, different segmentation → must be detected as synced.
    """
    path_a = _make_srt([
        ( 5.00, 10.00, "Earlier sentence."),
        (25.40, 28.29, "Here, stick that person at table 21."),
        (35.00, 40.00, "Later sentence."),
    ])
    path_b = _make_srt([
        ( 5.00, 10.00, "Earlier sentence."),
        (25.40, 26.00, "Here"),
        (26.40, 28.29, "Stick that person at table 21."),
        (35.00, 40.00, "Later sentence."),
    ])
    try:
        assert are_srt_files_synced(path_a, path_b), (
            "Chunking mismatch (aligned starts): expected synced"
        )
    finally:
        os.unlink(path_a)
        os.unlink(path_b)


def test_chunking_mismatch_with_skewed_starts_is_synced() -> None:
    """
    A has 1 entry [25.40, 28.29]; B splits it into 2 where the first part
    starts 200 ms early at 25.20.  The intervals still overlap, so this
    must be detected as synced despite the start-time discrepancy.
    """
    path_a = _make_srt([
        ( 5.00, 10.00, "Earlier sentence."),
        (25.40, 28.29, "Here, stick that person at table 21."),
        (35.00, 40.00, "Later sentence."),
    ])
    path_b = _make_srt([
        ( 5.00, 10.00, "Earlier sentence."),
        (25.20, 26.00, "Here"),          # 200 ms early start
        (26.40, 28.29, "Stick that person at table 21."),
        (35.00, 40.00, "Later sentence."),
    ])
    try:
        assert are_srt_files_synced(path_a, path_b), (
            "Chunking mismatch (200 ms skewed start): expected synced"
        )
    finally:
        os.unlink(path_a)
        os.unlink(path_b)


def test_chunking_mismatch_with_real_offset_is_unsynced() -> None:
    """
    Same chunking mismatch as above, but every B entry is shifted +2 s.
    Despite the segmentation difference, the timing is wrong → must be NOT synced.
    """
    offset = 2.0
    path_a = _make_srt([
        ( 5.00,        10.00,        "Earlier sentence."),
        (25.40,        28.29,        "Here, stick that person at table 21."),
        (35.00,        40.00,        "Later sentence."),
    ])
    path_b = _make_srt([
        ( 5.00 + offset, 10.00 + offset, "Earlier sentence."),
        (25.20 + offset, 26.00 + offset, "Here"),
        (26.40 + offset, 28.29 + offset, "Stick that person at table 21."),
        (35.00 + offset, 40.00 + offset, "Later sentence."),
    ])
    try:
        assert not are_srt_files_synced(path_a, path_b), (
            "Chunking mismatch with +2 s offset: expected NOT synced"
        )
    finally:
        os.unlink(path_a)
        os.unlink(path_b)
