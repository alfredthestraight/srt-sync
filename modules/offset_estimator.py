"""Estimate piecewise-constant timing offsets between two SRT files."""
from __future__ import annotations

import bisect
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import chardet
import numpy as np
import srt


# ---------------------------------------------------------------------------
# Public data structure
# ---------------------------------------------------------------------------

@dataclass
class OffsetSegment:
    """One piece of a piecewise-constant offset covering [start_time, end_time).

    offset_ms is the number of milliseconds to ADD to translation timestamps
    so they align with the transcription.  Sign convention:
        offset_ms = (transc_start − transl_start) × 1000
    Positive = translation runs too early; negative = runs too late.
    """
    start_time: float   # seconds; 0.0 for the first segment
    end_time: float     # seconds; math.inf for the last segment
    offset_ms: float    # milliseconds to add to translation timestamps


# ---------------------------------------------------------------------------
# Internal types
# ---------------------------------------------------------------------------

class _Candidate(NamedTuple):
    entry_idx: int      # index into transl_entries
    offset_ms: float    # candidate offset = (transc_start - transl_start)*1000


# ---------------------------------------------------------------------------
# SRT parsing (own copy to avoid coupling to sync_evaluator private names)
# ---------------------------------------------------------------------------

def _parse_srt_entries(path: str) -> list[srt.Subtitle]:
    raw = Path(path).read_bytes()
    enc = chardet.detect(raw).get("encoding") or "utf-8"
    content = raw.decode(enc, errors="replace").lstrip("﻿")
    return list(srt.parse(content))


# ---------------------------------------------------------------------------
# Step 1 — candidate offsets
# ---------------------------------------------------------------------------

def _build_candidates(
    transl_entries: list[srt.Subtitle],
    transc_entries: list[srt.Subtitle],
    search_range_s: float = 30.0,
) -> list[_Candidate]:
    """For every transl entry i, pair with every transc entry j whose start time
    falls within ±search_range_s.  Returns one _Candidate per valid pair.
    """
    transc_starts = [e.start.total_seconds() for e in transc_entries]
    candidates: list[_Candidate] = []
    for i, t_entry in enumerate(transl_entries):
        s_i = t_entry.start.total_seconds()
        lo = bisect.bisect_left(transc_starts, s_i - search_range_s)
        hi = bisect.bisect_right(transc_starts, s_i + search_range_s)
        for j in range(lo, hi):
            offset_ms = (transc_starts[j] - s_i) * 1000.0
            candidates.append(_Candidate(i, offset_ms))
    return candidates


# ---------------------------------------------------------------------------
# Step 2 — find global histogram peaks
# ---------------------------------------------------------------------------

_BIN_WIDTH_MS = 50.0      # histogram bucket width
_MERGE_RADIUS_MS = 100.0  # bins within this distance are merged into one peak


def _find_histogram_peaks(
    candidates: list[_Candidate],
    n_transl: int,
    min_vote_fraction: float = 0.30,
) -> list[float]:
    """Return precise peak offset values (ms), sorted by descending vote count.

    Each peak is the weighted mean of candidate offsets that fall into its
    bin cluster.  A peak must get at least min_vote_fraction × n_transl votes.
    'Votes' are counted by entry (one entry can contribute at most one vote
    per peak), so the threshold is robust to varying window sizes.
    """
    if not candidates:
        return []

    offsets_ms = [c.offset_ms for c in candidates]
    min_o = min(offsets_ms)
    max_o = max(offsets_ms)
    n_bins = int((max_o - min_o) / _BIN_WIDTH_MS) + 2

    # Per-entry votes: count distinct entry indices falling into each bin
    entry_by_bin: dict[int, set[int]] = defaultdict(set)
    for c in candidates:
        idx = int((c.offset_ms - min_o) / _BIN_WIDTH_MS)
        entry_by_bin[idx].add(c.entry_idx)

    entry_votes = {
        bin_idx: len(entries) for bin_idx, entries in entry_by_bin.items()
    }

    min_votes = min_vote_fraction * n_transl

    # Collect bins above threshold, merge adjacent ones
    hot_bins = sorted(
        [(i, entry_votes.get(i, 0)) for i in range(n_bins)
         if entry_votes.get(i, 0) >= min_votes],
        key=lambda x: x[0],
    )

    if not hot_bins:
        # Nothing passes threshold — take the single most-voted bin
        best = int(np.argmax([entry_votes.get(i, 0) for i in range(n_bins)]))
        hot_bins = [(best, entry_votes.get(best, 0))]

    # Merge adjacent bins into clusters; compute precise peak as weighted mean
    clusters: list[tuple[float, float]] = []  # (precise_peak_ms, total_entry_votes)
    for bin_idx, votes in hot_bins:
        center_ms = min_o + (bin_idx + 0.5) * _BIN_WIDTH_MS
        if clusters and abs(center_ms - clusters[-1][0]) <= _MERGE_RADIUS_MS:
            prev_ms, prev_v = clusters[-1]
            new_v = prev_v + votes
            new_ms = (prev_ms * prev_v + center_ms * votes) / new_v
            clusters[-1] = (new_ms, new_v)
        else:
            clusters.append((center_ms, votes))

    # Compute precise peak value as the mean of candidates near each cluster center
    precise_peaks: list[tuple[float, float]] = []  # (precise_ms, entry_vote_count)
    for cluster_ms, cluster_v in clusters:
        if cluster_v < min_votes:
            continue
        nearby = [o for o in offsets_ms if abs(o - cluster_ms) <= _MERGE_RADIUS_MS]
        precise_ms = float(np.mean(nearby)) if nearby else cluster_ms
        precise_peaks.append((precise_ms, cluster_v))

    if not precise_peaks:
        precise_peaks = [(clusters[0][0], clusters[0][1])]

    # Return sorted by descending vote count (dominant peak first)
    precise_peaks.sort(key=lambda x: -x[1])
    return [ms for ms, _ in precise_peaks]


# ---------------------------------------------------------------------------
# Step 3 — assign each entry to a peak
# ---------------------------------------------------------------------------

_PEAK_WINDOW_MS = 200.0   # candidate must be within this of a peak to count


def _assign_entries_to_peaks(
    transl_entries: list[srt.Subtitle],
    candidates: list[_Candidate],
    peaks: list[float],
) -> tuple[np.ndarray, float, float]:
    """Return (per_entry_offsets, peak_clarity, nan_frac).

    per_entry_offsets[i] = the peak value that won the plurality of entry i's
    candidate votes, or NaN if no peak claimed any candidates from entry i.

    peak_clarity = fraction of entries that voted for the dominant (first) peak.
    nan_frac     = fraction of entries with NaN.
    """
    # Group candidates by entry index
    entry_cands: dict[int, list[float]] = defaultdict(list)
    for c in candidates:
        entry_cands[c.entry_idx].append(c.offset_ms)

    per_entry = np.full(len(transl_entries), np.nan)
    dominant_peak = peaks[0] if peaks else None
    dominant_votes = 0

    for i in range(len(transl_entries)):
        cands = entry_cands.get(i, [])
        if not cands:
            continue
        votes: Counter = Counter()
        for o in cands:
            for pk in peaks:
                if abs(o - pk) <= _PEAK_WINDOW_MS:
                    votes[pk] += 1
                    break
        if votes:
            best_peak = votes.most_common(1)[0][0]
            per_entry[i] = best_peak
            if best_peak == dominant_peak:
                dominant_votes += 1

    n = len(transl_entries)
    peak_clarity = dominant_votes / n if n > 0 else 0.0
    nan_frac = float(np.sum(np.isnan(per_entry))) / n if n > 0 else 0.0
    return per_entry, peak_clarity, nan_frac


# ---------------------------------------------------------------------------
# Step 4 — change-point detection via binary segmentation
# ---------------------------------------------------------------------------

_MIN_JUMP_MS = 300.0  # minimum jump to declare a breakpoint
_MAX_DEPTH = 4        # max recursion depth → up to 2^4 segments


def _find_breakpoints(
    per_entry: np.ndarray,
    transl_entries: list[srt.Subtitle],
    lo: int,
    hi: int,
    depth: int = 0,
) -> list[float]:
    """Return sorted wall-clock breakpoint times (seconds) within index range [lo, hi).

    Uses binary segmentation: scan for the position with the largest
    |median(right_window) − median(left_window)|, accept it if the jump
    exceeds _MIN_JUMP_MS, then recurse on each half.
    """
    if depth >= _MAX_DEPTH:
        return []

    n = hi - lo
    window = max(10, n // 20)
    if n < 2 * window + 1:
        return []

    best_k = -1
    best_score = 0.0

    for k in range(window, n - window):
        left_vals = per_entry[lo + k - window: lo + k]
        right_vals = per_entry[lo + k: lo + k + window]
        left_valid = left_vals[~np.isnan(left_vals)]
        right_valid = right_vals[~np.isnan(right_vals)]
        if len(left_valid) == 0 or len(right_valid) == 0:
            continue
        score = abs(float(np.median(right_valid)) - float(np.median(left_valid)))
        if score > best_score:
            best_score = score
            best_k = k

    if best_k < 0 or best_score < _MIN_JUMP_MS:
        return []

    abs_k = lo + best_k
    t_left = transl_entries[abs_k - 1].end.total_seconds()
    t_right = transl_entries[abs_k].start.total_seconds()
    bp_time = (t_left + t_right) / 2.0

    left_bps = _find_breakpoints(per_entry, transl_entries, lo, abs_k, depth + 1)
    right_bps = _find_breakpoints(per_entry, transl_entries, abs_k, hi, depth + 1)
    return sorted(left_bps + [bp_time] + right_bps)


# ---------------------------------------------------------------------------
# Step 5 — build OffsetSegment list
# ---------------------------------------------------------------------------

def _segment_offset(
    per_entry: np.ndarray,
    transl_starts: np.ndarray,
    seg_start: float,
    seg_end: float,
    guard: int,
) -> float:
    lo = int(np.searchsorted(transl_starts, seg_start, side="left"))
    hi = int(np.searchsorted(transl_starts, seg_end, side="left"))
    inner_lo = min(lo + guard, hi)
    inner_hi = max(hi - guard, lo)
    if inner_lo >= inner_hi:
        inner_lo, inner_hi = lo, hi
    vals = per_entry[inner_lo:inner_hi]
    valid = vals[~np.isnan(vals)]
    if len(valid) == 0:
        return 0.0
    return float(np.median(valid))


def _build_segments(
    per_entry: np.ndarray,
    transl_entries: list[srt.Subtitle],
    breakpoints: list[float],
) -> list[OffsetSegment]:
    boundaries = [0.0] + sorted(breakpoints) + [math.inf]
    transl_starts = np.array([e.start.total_seconds() for e in transl_entries])
    n = len(transl_entries)
    guard = max(5, (max(10, n // 20)) // 2)

    segments: list[OffsetSegment] = []
    for i in range(len(boundaries) - 1):
        offset_ms = _segment_offset(
            per_entry, transl_starts, boundaries[i], boundaries[i + 1], guard
        )
        segments.append(OffsetSegment(boundaries[i], boundaries[i + 1], offset_ms))
    return segments


# ---------------------------------------------------------------------------
# Structural estimation (Method A)
# ---------------------------------------------------------------------------

def _structural_estimate(
    transl_path: str,
    transc_path: str,
    search_range_s: float = 30.0,
) -> tuple[list[OffsetSegment], float, float]:
    """Return (segments, peak_clarity, nan_frac).

    peak_clarity = fraction of entries that voted for the dominant offset peak.
    nan_frac     = fraction of entries with no candidate near any peak.
    """
    transl_entries = _parse_srt_entries(transl_path)
    transc_entries = _parse_srt_entries(transc_path)

    if not transl_entries or not transc_entries:
        return [OffsetSegment(0.0, math.inf, 0.0)], 0.0, 0.0

    candidates = _build_candidates(transl_entries, transc_entries, search_range_s)
    if not candidates:
        return [OffsetSegment(0.0, math.inf, 0.0)], 0.0, 1.0

    peaks = _find_histogram_peaks(candidates, len(transl_entries))
    per_entry, peak_clarity, nan_frac = _assign_entries_to_peaks(
        transl_entries, candidates, peaks
    )
    breakpoints = _find_breakpoints(per_entry, transl_entries, 0, len(transl_entries))
    segments = _build_segments(per_entry, transl_entries, breakpoints)

    return segments, peak_clarity, nan_frac


# ---------------------------------------------------------------------------
# Semantic estimation (Method C)
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_RTL_RE = re.compile(r"[‎‏‪-‮]")


def _clean_text(subtitle: srt.Subtitle) -> str:
    text = _TAG_RE.sub("", subtitle.content)
    text = _RTL_RE.sub("", text)
    return text.strip()


def _semantic_estimate(
    transl_path: str,
    transc_path: str,
    model_name: str = "paraphrase-multilingual-MiniLM-L12-v2",
) -> tuple[list[OffsetSegment], float]:
    """Return (segments, match_coverage).

    Requires sentence-transformers.  Lazy-imported so the module loads when
    only the structural method is used.
    """
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "The semantic method requires sentence-transformers. "
            "Install it with: pip install sentence-transformers"
        ) from exc

    transl_entries = _parse_srt_entries(transl_path)
    transc_entries = _parse_srt_entries(transc_path)

    if not transl_entries or not transc_entries:
        return [OffsetSegment(0.0, math.inf, 0.0)], 0.0

    model = SentenceTransformer(model_name)
    transl_texts = [_clean_text(e) for e in transl_entries]
    transc_texts = [_clean_text(e) for e in transc_entries]

    transl_embs = model.encode(transl_texts, normalize_embeddings=True, show_progress_bar=False)
    transc_embs = model.encode(transc_texts, normalize_embeddings=True, show_progress_bar=False)

    # Cosine similarity (vectors are normalized → dot product = cosine)
    sim = transl_embs @ transc_embs.T  # shape (M, N)
    M, N = sim.shape
    MATCH_THRESHOLD = 0.55

    # DP monotone matching: skip either side, or match at similarity reward
    dp = np.zeros((M + 1, N + 1), dtype=np.float64)
    choice = np.zeros((M + 1, N + 1), dtype=np.int8)  # 0=skip-i,1=skip-j,2=match

    for i in range(1, M + 1):
        for j in range(1, N + 1):
            s = float(sim[i - 1, j - 1])
            match_val = (dp[i - 1, j - 1] + s) if s >= MATCH_THRESHOLD else -math.inf
            skip_i = dp[i - 1, j]
            skip_j = dp[i, j - 1]
            best = max(skip_i, skip_j, match_val)
            dp[i, j] = best
            if best == match_val:
                choice[i, j] = 2
            elif best == skip_i:
                choice[i, j] = 0
            else:
                choice[i, j] = 1

    matched_pairs: list[tuple[int, int]] = []
    i, j = M, N
    while i > 0 and j > 0:
        c = choice[i, j]
        if c == 2:
            matched_pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif c == 0:
            i -= 1
        else:
            j -= 1
    matched_pairs.reverse()

    match_coverage = len(matched_pairs) / M if M > 0 else 0.0

    per_entry = np.full(M, np.nan)
    for ti, ci in matched_pairs:
        ts = transl_entries[ti].start.total_seconds()
        cs = transc_entries[ci].start.total_seconds()
        per_entry[ti] = (cs - ts) * 1000.0

    breakpoints = _find_breakpoints(per_entry, transl_entries, 0, M)
    segments = _build_segments(per_entry, transl_entries, breakpoints)
    return segments, match_coverage


# ---------------------------------------------------------------------------
# Language detection (heuristic for combined method)
# ---------------------------------------------------------------------------

_HEBREW_RE = re.compile(r"[֐-׿]")
_ARABIC_RE = re.compile(r"[؀-ۿ]")
_CJK_RE = re.compile(r"[一-鿿぀-ヿ]")


def _dominant_script(path: str) -> str:
    raw = Path(path).read_bytes()
    enc = chardet.detect(raw).get("encoding") or "utf-8"
    text = raw.decode(enc, errors="replace")[:4000]
    if _HEBREW_RE.search(text):
        return "hebrew"
    if _ARABIC_RE.search(text):
        return "arabic"
    if _CJK_RE.search(text):
        return "cjk"
    return "latin"


def _is_cross_lingual(transl_path: str, transc_path: str) -> bool:
    return _dominant_script(transl_path) != _dominant_script(transc_path)


# ---------------------------------------------------------------------------
# Combined cascade (Method D)
# ---------------------------------------------------------------------------

_STRUCT_RELIABLE_CLARITY = 0.85
_STRUCT_RELIABLE_NAN_FRAC = 0.10
_SEM_RELIABLE_COVERAGE = 0.70
_AGREE_THRESHOLD_MS = 200.0


def _segments_agree(a: list[OffsetSegment], b: list[OffsetSegment]) -> bool:
    if len(a) != len(b):
        return False
    return all(abs(sa.offset_ms - sb.offset_ms) <= _AGREE_THRESHOLD_MS for sa, sb in zip(a, b))


def _average_segments(a: list[OffsetSegment], b: list[OffsetSegment]) -> list[OffsetSegment]:
    return [
        OffsetSegment(sa.start_time, sa.end_time, (sa.offset_ms + sb.offset_ms) / 2.0)
        for sa, sb in zip(a, b)
    ]


def _audio_estimate(
    transl_path: str,
    video_path: str,
    search_range_s: float,
) -> list[OffsetSegment]:
    """Transcribe audio with Whisper, build a temp SRT, then run structural."""
    import tempfile
    import whisper  # type: ignore

    model = whisper.load_model("base")
    result = model.transcribe(video_path, word_timestamps=True)

    def _fmt(s: float) -> str:
        ms = round(s * 1000)
        h, ms = divmod(ms, 3_600_000)
        m, ms = divmod(ms, 60_000)
        s2, ms = divmod(ms, 1_000)
        return f"{h:02d}:{m:02d}:{s2:02d},{ms:03d}"

    lines: list[str] = []
    for idx, seg in enumerate(result.get("segments", []), 1):
        text = seg["text"].strip()
        if text:
            lines += [str(idx), f"{_fmt(seg['start'])} --> {_fmt(seg['end'])}", text, ""]

    if not lines:
        return [OffsetSegment(0.0, math.inf, 0.0)]

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".srt", delete=False, encoding="utf-8"
    ) as f:
        f.write("\n".join(lines))
        tmp_path = f.name

    try:
        segs, _, _ = _structural_estimate(transl_path, tmp_path, search_range_s)
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    return segs


def _combined_estimate(
    transl_path: str,
    transc_path: str,
    video_path: str | None,
    search_range_s: float,
) -> list[OffsetSegment]:
    segs_struct, clarity, nan_frac = _structural_estimate(
        transl_path, transc_path, search_range_s
    )
    struct_reliable = (
        clarity >= _STRUCT_RELIABLE_CLARITY and nan_frac <= _STRUCT_RELIABLE_NAN_FRAC
    )
    if struct_reliable:
        return segs_struct

    # Stage 2 — semantic
    try:
        segs_sem, coverage = _semantic_estimate(transl_path, transc_path)
        sem_reliable = coverage >= _SEM_RELIABLE_COVERAGE
    except ImportError:
        segs_sem, sem_reliable = segs_struct, False

    if sem_reliable and _segments_agree(segs_struct, segs_sem):
        return _average_segments(segs_struct, segs_sem)

    if sem_reliable:
        return segs_sem if _is_cross_lingual(transl_path, transc_path) else segs_struct

    # Stage 3 — audio fallback
    if video_path is not None:
        try:
            return _audio_estimate(transl_path, video_path, search_range_s)
        except Exception:
            pass

    return segs_sem if sem_reliable else segs_struct


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def estimate_offsets(
    transl_path: str,
    transc_path: str,
    method: str = "structural",
    video_path: str | None = None,
    search_range_s: float = 30.0,
) -> list[OffsetSegment]:
    """Return a piecewise-constant offset schedule covering [0, ∞).

    Parameters
    ----------
    transl_path     Path to the translation SRT (potentially out of sync).
    transc_path     Path to the transcription SRT (timing reference).
    method          "structural" | "semantic" | "combined"
    video_path      Path to the video file (only used by "combined" audio fallback).
    search_range_s  How far (seconds) to search for matching transcription entries.

    Returns
    -------
    list[OffsetSegment]
        Contiguous segments covering [0.0, math.inf).  Add each segment's
        offset_ms to translation timestamps within that time range.
    """
    if method == "structural":
        segs, _, _ = _structural_estimate(transl_path, transc_path, search_range_s)
        return segs
    if method == "semantic":
        segs, _ = _semantic_estimate(transl_path, transc_path)
        return segs
    if method == "combined":
        return _combined_estimate(transl_path, transc_path, video_path, search_range_s)
    raise ValueError(
        f"Unknown method {method!r}. Choose 'structural', 'semantic', or 'combined'."
    )
