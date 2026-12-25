#!/usr/bin/env python3
"""
srt_sync.py — helpers for syncing a translation SRT to a ground-truth SRT.

This script does the mechanical, error-prone parts (parsing SRT timestamps,
computing offsets in milliseconds, walking entry-to-entry, rewriting timing
lines) so that the offset-range *decisions* can be made by a human/LLM looking
at the printed report, instead of by hand-counting milliseconds across an
800-entry file.

Typical flow:
  1. python srt_sync.py report translation.srt ground_truth.srt
     -> prints offset (ground_truth_start - translation_start) at evenly
        spaced sample points across the file, content included, so you can
        see where it's constant and where it jumps.
  2. python srt_sync.py narrow translation.srt ground_truth.srt --around 317
     -> prints fine-grained offsets entry-by-entry around a suspected
        transition, to pin down the exact boundary entry.
  3. python srt_sync.py apply translation.srt ground_truth.srt out.srt \
        --ranges "1-167:0,168-317:-1598,318-504:-4392"
     -> writes the corrected SRT, applying offset_ms to every entry's
        start/end time within its index range. Text is untouched.

All entry indices below refer to the *translation* file's own numbering
(the numbers printed before each timestamp line in translation.srt),
since that's the file being corrected and the one whose ranges you specify.
"""
import argparse
import bisect
import re
import sys

import numpy as np


TS_RE = re.compile(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)")


def parse_ts(h, m, s, ms):
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def fmt_ts(total_ms):
    total_ms = max(0, total_ms)
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_srt(path):
    """Return a list of dicts: {index, start_ms, end_ms, text, raw_index}."""
    with open(path, encoding="utf-8-sig") as f:
        content = f.read()
    blocks = re.split(r"\r?\n\r?\n", content.strip())
    entries = []
    for block in blocks:
        lines = [l.rstrip("\r") for l in block.split("\n")]
        if len(lines) < 2:
            continue
        idx_line = lines[0].strip()
        ts_line = lines[1].strip()
        m = TS_RE.match(ts_line)
        if not m or not idx_line.lstrip("-").isdigit():
            continue
        start_ms = parse_ts(*m.groups()[0:4])
        end_ms = parse_ts(*m.groups()[4:8])
        text = " ".join(l.strip() for l in lines[2:] if l.strip())
        entries.append({
            "index": int(idx_line),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": text,
            "lines": lines,
        })
    return entries


def normalize(text):
    """Loose normalization for content comparison: strip tags, case, punctuation."""
    text = re.sub(r"</?i>", "", text)
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def word_overlap_ratio(a, b):
    """Fraction of the shorter normalized text's words found in the longer
    one. This is a cheap, dependency-free fallback used only when sentence
    embeddings aren't available (see ContentMatcher below) — it's a much
    weaker signal, since plain word overlap can't tell that "somersault" and
    "flip" mean the same thing, and short sentences full of function words
    ("a", "he", "to"...) can look similar purely by coincidence. Prefer the
    embedding path whenever possible."""
    wa, wb = normalize(a).split(), normalize(b).split()
    if not wa or not wb:
        return 0.0
    sa, sb = set(wa), set(wb)
    shorter, longer = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
    if not shorter:
        return 0.0
    return len(shorter & longer) / len(shorter)


class ContentMatcher:
    """Scores how likely two entries (one per file) describe the same line
    of dialogue, using sentence embeddings rather than literal word overlap.

    Why embeddings, and why not just compare each line in isolation: heavily
    paraphrased translations routinely produce sentence pairs that mean the
    same thing but share almost no words at all (e.g. "He did a fine
    somersault." vs "That was a beautiful flip."). Word overlap treats those
    as unrelated; an embedding model trained on meaning rather than exact
    wording correctly places them close together.

    Single isolated short lines are still a trap for embeddings, though —
    very short, generic sentences (single exclamations, "What people?",
    etc.) can land close to many unrelated lines just by sharing a similar
    grammatical shape. To fix that, each entry is embedded together with a
    little of what immediately follows it (a 2-entry rolling window), which
    is exactly the kind of "check the neighbors agree" trick used by hand
    earlier when confirming ambiguous matches — it gives the model enough
    context to disambiguate without blurring the timestamp (we still anchor
    on the first entry's own start time).

    Falls back to word_overlap_ratio (no embeddings, no extra dependency)
    if sentence-transformers isn't installed, so the script still runs
    somewhere it isn't available — just with a weaker matching signal.
    """

    def __init__(self, orig, gt, context_window=2):
        self.orig, self.gt = orig, gt
        self._emb_orig = self._embed(orig, context_window)
        self._emb_gt = self._embed(gt, context_window)

    @staticmethod
    def _context_text(entries, i, window):
        parts = [entries[k]["text"] for k in range(i, min(len(entries), i + window))]
        return re.sub(r"</?i>", "", " ".join(parts))

    def _embed(self, entries, window):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            return None
        model = self._model(SentenceTransformer)
        texts = [self._context_text(entries, i, window) for i in range(len(entries))]
        return model.encode(texts, normalize_embeddings=True, show_progress_bar=False)

    _shared_model = None

    @classmethod
    def _model(cls, SentenceTransformer):
        if cls._shared_model is None:
            cls._shared_model = SentenceTransformer("all-MiniLM-L6-v2")
        return cls._shared_model

    @property
    def using_embeddings(self):
        return self._emb_orig is not None and self._emb_gt is not None

    def score(self, oi, gj):
        if self.using_embeddings:
            return float(np.dot(self._emb_orig[oi], self._emb_gt[gj]))
        return word_overlap_ratio(self.orig[oi]["text"], self.gt[gj]["text"])


def match_forward(orig, gt, base_radius_ms=6000, max_radius_ms=180000, bootstrap_pool=80):
    """Walk orig and gt together, yielding (o, g, text_score, widened) for
    every orig entry.

    The search window is anchored by *time*, not by index or by "wherever
    the last best text match happened to be." That distinction matters: an
    index/text-driven walk can be hijacked by a single coincidental word
    overlap with some unrelated, far-away line (very real risk with heavily
    paraphrased translations, where genuinely-corresponding lines may share
    almost no words), and once it jumps to a wrong anchor it has no way to
    recover — every subsequent search window is built on the bad position.
    Searching by predicted timestamp instead means a stray text coincidence
    only wins if it also happens to land at the right time, which is far
    less likely.

    Once an offset is established, each next entry is expected near
    `o_start + running_offset`; we binary-search gt for entries within
    `base_radius_ms` of that prediction and break ties with text overlap.
    If nothing is found (a real offset transition, or a stretch of
    paraphrase/timing too far off to land in the tight window), the radius
    widens geometrically until something turns up — `widened=True` flags
    that this entry's match is less certain and deserves a human look,
    rather than silently presenting it with the same confidence as a normal
    tight-window match.

    Before any offset is known (the very first entries, or after a long
    stretch of failed matches), there's nothing to anchor a time window to,
    so we fall back to scanning for the best text overlap among the first
    `bootstrap_pool` entries of gt — deliberately *not* the whole file.
    Both files are subtitle tracks for the same video, so the opening lines
    of the translation must correspond to something near the opening of
    ground truth too, regardless of how large any offset turns out to be
    further in. Scanning the whole file for a bootstrap anchor invites the
    same hijacking problem described above: with heavy paraphrase, true
    corresponding lines may share almost no words, so a single coincidental
    overlap anywhere in a 1000+ entry file can easily outscore the real
    (but weakly-worded) match. Restricting to nearby entries removes nearly
    all of those false candidates before text score ever gets a vote.
    """
    matcher = ContentMatcher(orig, gt)
    gt_starts = [g["start_ms"] for g in gt]
    running_offset = None
    for oi, o in enumerate(orig):
        if running_offset is None:
            pool_hi = min(len(gt), bootstrap_pool)
            best_j, best_score = 0, -1.0
            for j in range(pool_hi):
                score = matcher.score(oi, j)
                if score > best_score:
                    best_score, best_j = score, j
            g = gt[best_j]
            # Threshold is low on purpose: heavy paraphrase can leave even the
            # genuinely-correct opening line with a middling embedding score.
            # The small bootstrap_pool already did the heavy lifting of
            # ruling out false positives, so we don't need a strict score
            # here too — we just need *some* signal to lock onto.
            if best_score >= 0.2:
                running_offset = g["start_ms"] - o["start_ms"]
            yield o, g, best_score, running_offset is None
            continue

        predicted = o["start_ms"] + running_offset
        radius = base_radius_ms
        widened = False
        lo_j = bisect.bisect_left(gt_starts, predicted - radius)
        hi_j = bisect.bisect_right(gt_starts, predicted + radius)
        while hi_j <= lo_j and radius < max_radius_ms:
            radius *= 4
            widened = True
            lo_j = bisect.bisect_left(gt_starts, predicted - radius)
            hi_j = bisect.bisect_right(gt_starts, predicted + radius)
        if hi_j <= lo_j:
            # even the max radius found nothing — take the single nearest entry
            # so the walk can keep going, but flag it clearly as a guess.
            best_j = min(range(len(gt)), key=lambda k: abs(gt_starts[k] - predicted))
        else:
            best_j, best_combined = lo_j, -1.0
            for j in range(lo_j, hi_j):
                text_score = matcher.score(oi, j)
                time_dist_s = abs(gt[j]["start_ms"] - predicted) / 1000.0
                combined = text_score - 0.02 * time_dist_s
                if combined > best_combined:
                    best_combined, best_j = combined, j
        g = gt[best_j]
        text_score = matcher.score(oi, best_j)
        running_offset = g["start_ms"] - o["start_ms"]
        yield o, g, text_score, widened


def cmd_report(args):
    orig = parse_srt(args.translation)
    gt = parse_srt(args.ground_truth)
    print(f"translation: {len(orig)} entries, ground_truth: {len(gt)} entries\n")

    step = max(1, len(orig) // args.samples)
    for i, (o, g, score, widened) in enumerate(match_forward(orig, gt)):
        if i % step != 0:
            continue
        offset = g["start_ms"] - o["start_ms"]
        flag = "  <-- widened search, low confidence, verify by hand" if widened else ""
        print(f"orig#{o['index']:<4} {fmt_ts(o['start_ms'])}  vs  "
              f"gt#{g['index']:<4} {fmt_ts(g['start_ms'])}   "
              f"offset={offset:+7d}ms  match={score:.2f}{flag}")
        print(f"    orig: {o['text'][:70]}")
        print(f"    gt:   {g['text'][:70]}")


def cmd_narrow(args):
    orig = parse_srt(args.translation)
    gt = parse_srt(args.ground_truth)

    lo = max(1, args.around - args.window)
    hi = args.around + args.window
    for o, g, score, widened in match_forward(orig, gt):
        if o["index"] > hi:
            break
        if o["index"] < lo:
            continue
        offset = g["start_ms"] - o["start_ms"]
        flag = "  <-- widened search, low confidence, verify by hand" if widened else ""
        print(f"orig#{o['index']:<4} {fmt_ts(o['start_ms'])}  vs  "
              f"gt#{g['index']:<4} {fmt_ts(g['start_ms'])}   "
              f"offset={offset:+7d}ms  match={score:.2f}{flag}")
        print(f"    orig: {o['text'][:70]}")
        print(f"    gt:   {g['text'][:70]}")


def parse_ranges(spec):
    """'1-167:0,168-317:-1598' -> [(1,167,0), (168,317,-1598)]"""
    ranges = []
    for part in spec.split(","):
        bounds, off = part.split(":")
        lo, hi = bounds.split("-")
        hi = 10**9 if hi.strip().lower() in ("end", "") else int(hi)
        ranges.append((int(lo), hi, int(off)))
    return ranges


def cmd_apply(args):
    ranges = parse_ranges(args.ranges)

    def offset_for(idx):
        for lo, hi, off in ranges:
            if lo <= idx <= hi:
                return off
        raise ValueError(
            f"entry #{idx} isn't covered by any --ranges segment; "
            f"ranges must cover every entry index in the translation file"
        )

    with open(args.translation, encoding="utf-8-sig") as f:
        content = f.read()
    blocks = re.split(r"\r?\n\r?\n", content.strip())

    out_blocks = []
    n_fixed = 0
    for block in blocks:
        lines = [l.rstrip("\r") for l in block.split("\n")]
        if len(lines) < 2:
            out_blocks.append(block)
            continue
        idx_line = lines[0].strip()
        ts_line = lines[1].strip()
        m = TS_RE.match(ts_line)
        if not m or not idx_line.lstrip("-").isdigit():
            out_blocks.append(block)
            continue
        idx = int(idx_line)
        start_ms = parse_ts(*m.groups()[0:4])
        end_ms = parse_ts(*m.groups()[4:8])
        off = offset_for(idx)
        new_ts = f"{fmt_ts(start_ms + off)} --> {fmt_ts(end_ms + off)}"
        out_blocks.append("\n".join([idx_line, new_ts] + lines[2:]))
        n_fixed += 1

    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n\n".join(out_blocks) + "\n")
    print(f"Wrote {n_fixed} entries to {args.output}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("report", help="print sampled offsets across the whole file")
    pr.add_argument("translation")
    pr.add_argument("ground_truth")
    pr.add_argument("--samples", type=int, default=40, help="number of sample points (default 40)")
    pr.set_defaults(func=cmd_report)

    pn = sub.add_parser("narrow", help="print entry-by-entry offsets around a suspected transition")
    pn.add_argument("translation")
    pn.add_argument("ground_truth")
    pn.add_argument("--around", type=int, required=True, help="translation entry index to center on")
    pn.add_argument("--window", type=int, default=10, help="entries before/after to show (default 10)")
    pn.set_defaults(func=cmd_narrow)

    pa = sub.add_parser("apply", help="write a corrected SRT given offset ranges")
    pa.add_argument("translation")
    pa.add_argument("ground_truth", help="not read for timing, kept for symmetry/logging")
    pa.add_argument("output")
    pa.add_argument("--ranges", required=True,
                     help="comma-separated lo-hi:offset_ms segments covering all entries, "
                          "e.g. '1-167:0,168-317:-1598,318-end:-4392'")
    pa.set_defaults(func=cmd_apply)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
