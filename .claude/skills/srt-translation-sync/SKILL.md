---
name: srt-translation-sync
description: Syncs a translation SRT subtitle file to a ground-truth transcription SRT by detecting and correcting timing offsets, producing a new corrected SRT. Use this whenever the user has two SRT files — a translated/foreign subtitle track and a reference transcription (or "original-language" track assumed correctly timed) — and wants to fix subtitle timing drift, offsets, "subtitles out of sync," delayed/early subtitles, or step-wise timing shifts partway through a movie/show. Also use it to merely *diagnose* whether two subtitle files are in sync, or to find where in a file the sync breaks, even if the user doesn't ask for a corrected file yet.
---

# SRT Translation Sync

## The problem this solves

You have two `.srt` files for the same video:

- a **ground-truth track** (a transcription in the source language, or any
  track assumed to already be correctly timed to the video), and
- a **translation track** that may be out of sync with it.

The translation's timing offset relative to ground truth is not necessarily
zero, and not necessarily constant. Real-world subtitle files are usually
re-timed by hand in chunks (e.g. after an editor cuts a scene, or a fansubber
retimes one act of an episode), so the offset is **piecewise-constant**: it
holds steady for a stretch of entries, then jumps to a new constant value,
almost always right at a scene cut or a gap in subtitle timing. It is *not*
linear drift (that would imply a frame-rate mismatch, which is a different
problem and out of scope here — don't reach for fractional speed-scaling
fixes).

The two files may also **chunk the same dialogue differently** — one entry in
file A might correspond to two entries in file B, sentences may be split at
different points, and a handful of lines may be paraphrased, censored
differently, or simply missing. None of that should be mistaken for a timing
problem; it's just how independently-authored subtitle tracks differ.

Translations also vary enormously in how literal they are. Some are close to
word-for-word; others are heavily localized, to the point where a correctly
corresponding line pair can share almost no words at all (e.g. "He did a
fine somersault." vs "That was a beautiful flip." — same moment, same
meaning, zero shared vocabulary). The matching approach below is built to
survive that.

Your job: figure out the offset in every region of the file, and produce a
corrected version of the translation file whose timestamps line up with
ground truth, while leaving the translation's *text* and entry indices
untouched.

## Why you need a script for this, not mental math

Computing `ground_truth_start_ms - translation_start_ms` across hundreds of
entries, by hand, in your head, while also fuzzy-matching paraphrased text —
is exactly the kind of repetitive, error-prone arithmetic a script should do
instead. Use `scripts/srt_sync.py`, bundled with this skill, for every
numeric step below. Reserve your own judgment for the parts that need it:
deciding where a transition *really* is, whether two lines are equivalent
content, and how to draw the final range boundaries. Don't hand-add
millisecond timestamps yourself when the script can do it exactly.

## Procedure

### 1. Get the lay of the land

Run:

```bash
python scripts/srt_sync.py report <translation.srt> <ground_truth.srt> --samples 40
```

This walks both files together using fuzzy content matching (so chunking
differences don't throw it off — see "How matching works" below) and prints
the offset at ~40 evenly spaced sample points, along with the matched text
from both sides. Skim this output for two things:

- **Does the matched text actually correspond at each sample?** If
  `match=` is low (under ~0.5) at a point, that pairing is unreliable —
  don't trust the offset there. This usually means that region has heavily
  paraphrased or missing content; widen `--samples` or use `narrow` (below)
  to get cleaner anchors nearby.
- **Where does the offset value change?** A jump between adjacent samples
  is your signal that a transition happened somewhere in between.

### 2. Pin down each transition precisely

For every place the sampled offset changes, narrow in on the exact boundary
entry — don't eyeball it from samples 40 entries apart, since the
transition could be hiding anywhere in that gap and you want the boundary
entry itself, not an estimate:

```bash
python scripts/srt_sync.py narrow <translation.srt> <ground_truth.srt> --around <entry_index> --window 10
```

Use the midpoint between your two samples as `--around`, look at the printed
range, and re-run with a smaller `--around`/`--window` to close in until you
can see the exact entry where the offset flips from one constant value to
the next. In practice the transition is usually obvious — the offset holds
dead steady (within a few ms — that's just rounding, not a second
transition) and then jumps cleanly to a new steady value at one specific
entry.

### 3. Sanity-check ambiguous matches by looking at neighbors

If `narrow` shows a low `match` score right at a candidate boundary, don't
assume that means the transition is "fuzzy" — it usually just means that
particular line is paraphrased or chunked differently between the two
files. Look at the entries immediately before and after: if *they* match
cleanly and agree on the same offset on both sides of the ambiguous line,
the ambiguous line is content-equivalent and belongs to whichever
offset its neighbors agree on. This adjacency check is more reliable than
trying to force a better text-similarity score out of one line in
isolation.

Likewise, watch for a **single isolated entry** whose offset looks different
from everything around it (one entry off, then immediately back to the
surrounding value). That's far more likely to be a one-off timestamp typo in
the source file than a real one-entry-long offset range — real transitions
persist for many entries afterward. Don't carve out a tiny range for it;
just note it and move on, treating it as part of whichever surrounding range
it sits in.

### 4. Write down the full set of ranges

Once you've walked the entire file, you should have a list like:

```
1-167:      0ms
168-317: -1598ms
318-504: -4392ms
505-670: -8895ms
671-801: -9895ms
802-end: -17897ms
```

These index ranges refer to the **translation file's own entry numbers**
(the integer on the line above each timestamp), and together they must
cover every entry in the file with no gaps. Report this breakdown to the
user before applying it — it's the kind of thing worth a sanity-check,
especially if a range is surprisingly short or the offsets don't look like
round numbers (small irregularities of a few ms between same-range samples
are normal rounding noise, not a problem).

**If a range's offset drifts by more than ~500ms from one end to the other,
split it into 20-entry sub-ranges rather than reporting one averaged
number for the whole thing.** Some files genuinely don't hold a single flat
offset for hundreds of entries at a stretch — they were retimed scene by
scene in much smaller chunks than other files, so what first looks like one
big range is really several with small step sizes (often only a few hundred
ms apart) packed close together. A single averaged offset across a range
like that leaves real per-entry error on the table; chopping it into ~20-
entry sub-ranges and computing each sub-range's own representative offset
(e.g. the average of its reliable, high-`match` sample points) tightens
this up substantially with very little extra effort, since you're not
hunting for exact boundaries — just accepting that the correction will be
piecewise at a finer grain in these stretches. 500ms is a reasonable
trigger because it's close to the point where a viewer would actually
notice the residual lag; ranges with less drift than that aren't worth the
extra granularity. After applying, spot-check a few entries inside each
20-entry sub-range with `report` — don't be surprised if one or two
individual entries still show a larger residual than their neighbors, since
isolated bad content matches (see "Common pitfalls" below) produce their
own apparent offset regardless of how finely you've sliced the ranges
around them.

### 5. Apply and write the corrected file

```bash
python scripts/srt_sync.py apply <translation.srt> <ground_truth.srt> <output.srt> \
  --ranges "1-167:0,168-317:-1598,318-504:-4392,505-670:-8895,671-801:-9895,802-end:-17897"
```

This rewrites every entry's start/end timestamp by adding that entry's
range offset (negative offsets that would push a timestamp below zero are
clamped to `00:00:00,000`), leaves all text and entry indices exactly as
they were in the input, and writes the result to `<output.srt>`. A sensible
default output name is `<translation-stem>_synced.srt` next to the input,
unless the user wants it elsewhere.

### 6. Verify

Re-run `report` comparing your new output file against ground truth — the
offset should now read `0ms` everywhere (modulo a few ms of rounding noise).
This is a cheap, mechanical confirmation that you didn't mis-transcribe a
range boundary; do it before telling the user you're done.

## How matching works (so you can judge when to trust it)

`report` and `narrow` walk the ground-truth file forward in lockstep with
the translation file. Two design choices matter for judging the output:

**Content similarity uses sentence embeddings, not word overlap.**
Early versions of this script scored similarity by counting shared words,
which works fine for literal translations but falls apart on paraphrase —
"He did a fine somersault." and "That was a beautiful flip." share zero
words despite being the same line. Embeddings (via `sentence-transformers`,
falling back to word overlap if that package isn't installed) compare
*meaning* instead, so paraphrase, synonym swaps, and loose localization
don't break the match. Each entry is embedded together with the entry right
after it (a small rolling context window), not in isolation — single short
generic lines ("What people?", "Sir...", exclamations) otherwise embed
close to lots of unrelated lines that happen to share the same grammatical
shape, and a little surrounding context resolves that ambiguity the same
way checking adjacent entries resolves it for you by hand.

**The search window is anchored by time, not by index or by "wherever the
text match happened to land."** Once a rough offset is established, the
script predicts where the next translation entry should land in
ground-truth time and only searches nearby for a match, widening the search
window if nothing is found there. This matters because a *content*-driven
walk (or one that drifts its search position based on the text match alone)
can be hijacked: a single coincidental match with some unrelated, far-away
line moves the search position there, and every subsequent search builds on
that wrong position with no way back. Anchoring on the predicted timestamp
means a stray match only wins if it's also plausible in time — which is far
less likely once a few entries have established a real offset.

Before any offset is known at all (the very first entries of the file), the
script falls back to scanning for the best match among only the first ~80
entries of ground truth — deliberately not the whole file. Both files are
subtitle tracks for the same video, so the opening lines of one must
correspond to something near the opening of the other no matter how large
the offset turns out to be further in; scanning the whole file for this
initial anchor reintroduces the same hijacking risk described above, since
heavy paraphrase makes far-away coincidental matches a real threat across a
1000+ entry file.

The printed `match` score and a `widened` flag tell you how much to trust
each line. `widened` means the script had to expand its search radius to
find anything — i.e. either a real offset transition is happening right
there, or this stretch has unusually weak content correspondence (missing
lines, heavy rewriting). Treat both the score and the flag as prompts to go
read the actual two text lines printed, not as a verdict to accept or reject
on their own.

## Common pitfalls

- **Don't assume true frame-rate drift.** A real, file-wide *linear* offset
  that grows or shrinks proportionally to elapsed time would mean a
  frame-rate mismatch — that's a different problem (fractional
  speed-scaling, not a millisecond shift) and out of scope here.
- **But do expect some scenes to drift gradually rather than step cleanly.**
  This is a real pattern, not just noise: in some files, a handful of
  scenes — especially dense, rapid-dialogue ones — show the offset creeping
  smoothly entry-by-entry across dozens of lines instead of jumping at one
  boundary, apparently because each line in that stretch was hand-retimed
  individually rather than the whole scene shifted as a block. Don't force
  these into a single clean range out of a desire for tidiness, and don't
  mistake them for file-wide linear drift either — they're localized. If
  `narrow` shows the offset changing by a little bit on *every* entry across
  a long stretch rather than holding steady and then jumping, report that
  stretch honestly as a gradual/irregular zone with its start and end
  offsets, rather than picking one number for the whole thing.
- **Don't let one bad match collapse a whole range.** A single paraphrased
  or missing line will show a low match score and possibly a garbage
  offset — that's expected and is not evidence of a transition by itself.
  Confirm with neighbors before concluding anything.
- **Watch for localized clusters of content that simply don't exist in the
  other file** — e.g. a phone call or aside that one version trims and the
  other doesn't. A handful of consecutive entries all matching poorly,
  surrounded on both sides by entries that match cleanly and agree on the
  same offset, usually means exactly this: those entries have no real
  counterpart, not that the offset is unstable there. Don't over-fit a
  transition to a gap like this.
- **Trailing or leading entries with no counterpart at all aren't a sync
  problem.** Title cards, "subtitles by ..." credits, or a translated-only
  cold open can appear at either end of one file with nothing to match in
  the other. If `narrow`/`report` show match scores collapsing to near-zero
  only in the last (or first) few entries of the file, check whether those
  entries are actually credits/titles before assuming the offset model
  broke down — there's just nothing there to sync against, so leave them
  at the nearest established offset rather than chasing a transition that
  isn't real.
- **Don't forget the file might not need any correction at all.** Some
  files are already in sync throughout (offset 0ms everywhere) — that's a
  valid and common outcome, not a failure to find a transition.
- **Ranges must cover every index with no gaps**, or `apply` will error
  out (loudly, by design) rather than silently skip entries.

## Reference examples

`scripts/srt_sync.py` was validated against this project's
`learning_examples/` directory, which contains several `subs_original.srt`
+ `subs_ground_truth.srt` pairs with known answers — useful if you want to
sanity-check a change to the script itself, or to see worked examples of:

- clean step functions and already-in-sync files with chunking-only
  differences (Examples 1, 2, 6),
- a heavily-paraphrased translation with localized missing-content
  clusters, trailing-credits-with-no-counterpart, and genuine gradual-drift
  scenes alongside clean steps, all in the same file (Example 7) — this is
  the case that drove the switch from word-overlap to embeddings and from
  index/text-anchored to time-anchored search, so it's the best stress test
  if you're modifying the matching logic.
- a file retimed in many small chunks rather than a handful of big ones,
  where what looks like a handful of wide ranges at coarse sampling turns
  out to be dozens of small steps a few hundred ms apart (Example 8) — this
  is the case that motivated the 20-entry sub-range rule above; a good
  stress test if you're tuning when to subdivide a range.

## Dependencies

`scripts/srt_sync.py` uses `numpy` and, for the embedding-based matching
described above, `sentence-transformers` (downloads the small
`all-MiniLM-L6-v2` model on first use, a few hundred MB including its torch
dependency). Both are listed in this project's `requirements.txt`. If
`sentence-transformers` isn't installed in whatever environment the skill
runs in, the script still works — it silently falls back to plain word
overlap — but matching will be noticeably weaker on paraphrase-heavy
translations, so prefer having the real dependency installed when you can.
