---
name: hebrew-translation
description: >-
  Produce a Hebrew translation of subtitle (.srt) or text files using one or more
  existing non-Hebrew translations as the base/skeleton and one or more others as
  cross-reference, then self-review the Hebrew for grammatical errors and unnatural
  phrasing and report the judgment calls worth flagging. Use this whenever the user
  wants a Hebrew version of subtitles, captions, scripts, or documents built from
  existing-language files (e.g. Arabic, English, Polish, Japanese), wants a Hebrew
  .srt that mirrors an existing-language .srt's cue numbering and timing, asks to
  cross-check meaning across several source languages, or asks to audit/fix the
  grammar and naturalness of a Hebrew translation — even if they don't say "skill".
---

# Hebrew translation from non-Hebrew sources

Translating into Hebrew from a single source is risky: any ambiguity, idiom, or
gender/number choice in that one source propagates straight into your output with
nothing to catch it. This skill leans on **two or more** existing translations —
one as the structural base, the rest as meaning cross-references — so that where
the languages disagree you can see the ambiguity and resolve it deliberately
instead of guessing. It then runs a dedicated review pass for the errors Hebrew is
specifically prone to, and surfaces the calls a careful translator would want a
human to know about.

## When to use this

Use it whenever the deliverable is Hebrew text derived from other-language files:
subtitle/caption tracks (`.srt`), scripts, or prose documents. It is most valuable
when at least two source languages are available, because the second source is what
makes the Hebrew trustworthy rather than just plausible. A single source still works
— you simply lose the cross-check and should flag more aggressively.

## Step 1 — Identify the base and the references

Look at the files the user provided and decide their roles. State your choice so the
user can correct it before you invest in translating.

- **Base (skeleton):** the file whose *structure* the Hebrew output must reproduce
  exactly. For subtitles this means cue numbering, timestamps, and line breaks are
  copied verbatim; only the text changes language. Pick the base the user named; if
  they didn't, pick the one whose timing/segmentation the output should match (often
  the original-language track, or whichever the user calls "primary").
- **Reference(s):** every other file. These are *not* re-translated — they exist to
  resolve meaning: idioms, names, who is speaking, and especially grammatical gender
  and number, which Hebrew marks heavily but English (for instance) does not.

If the user gave only non-Hebrew files and didn't say which is the base, default to
the one that reads as the original/most-complete track and tell them you did.

## Step 2 — Align the sources (subtitles)

Differently-segmented files rarely share cue counts: one language merges two lines
into one cue, another adds translator credits, another leaves a line untranslated.
So cue *N* in the base is **not** reliably cue *N* in a reference. Align by time
instead of by number.

Run the bundled aligner — it parses every file (tolerant of BOM, CRLF, and
occasional malformed blocks), locks onto the base's structure, and matches each base
cue to the nearest-in-time cue of each reference:

```bash
python scripts/align_subtitles.py BASE.srt REF1.srt [REF2.srt ...] --out-dir <dir>
```

It writes two files into `--out-dir`:
- `_skeleton.json` — the base's cues (index, start, end, text). This is the structure
  the Hebrew output must preserve; do not edit it.
- `_alignment.tsv` — one row per base cue with the base text beside each reference's
  best-matching text. **Read this to translate from** — it is the side-by-side view
  that makes disagreements between sources visible.

The aligner also prints how many base cues found a match in each reference and the
timestamp tolerance used (default 3s). If many cues go unmatched, the tracks may be
out of sync — report that rather than translating blindly.

Each reference in `_alignment.tsv` gets a `<refname>_idx` column holding that match's
*own* cue number. This matters because the files don't share numbering — cue 315 in
the base can be cue 321 in English — so when the user later says "cue 321" they may be
counting in a reference file, not your Hebrew output. Before acting on any cue number
they cite after delivery, confirm **which file's** numbering they mean, and use these
`_idx` columns to map between them rather than assuming they mean the base/Hebrew cue.

For **prose / non-subtitle** files there is no timeline to align on: just read the
files directly with the Read tool and translate paragraph by paragraph, keeping the
base's paragraph/heading structure.

## Step 3 — Translate from the base, cross-checking the references

Go cue by cue (or paragraph by paragraph). For each unit:

- Translate the **base** text — it sets segmentation, line breaks, and dialogue dashes.
- Consult the aligned **references** to fix meaning: disambiguate idioms, confirm
  names/places, and — critically — settle **gender and number**, which the base may
  leave open but Hebrew forces you to commit to. When the references themselves
  disagree or are all gender-neutral, make a reasoned choice and note it for Step 6.
- Leave **names and places** transliterated, not "corrected" — they have no canonical
  Hebrew form and inventing one is worse than a clean transliteration.

Record the translation as a **JSON** file mapping each base cue index to its list of
Hebrew lines (see `scripts/build_srt.py` for the exact shape). Use JSON, not a Python
dict in a `.py` file — Hebrew text routinely contains `"` (e.g. the abbreviation
היו״ר) and `'`, which break Python string literals but are fine in JSON.

> **Windows console encoding:** printing Hebrew/Arabic to stdout raises
> `UnicodeEncodeError` (cp1252). Always write results to files with explicit
> `encoding='utf-8'` and read them back with the Read tool instead of printing.

## Step 4 — Build the output file

```bash
python scripts/build_srt.py _skeleton.json translations.json -o hebrew.srt
```

This stitches the base's indices and timestamps together with your Hebrew lines and
writes **UTF-8 with BOM and CRLF** line endings — the combination real-world `.srt`
players (especially on Windows, with RTL text) handle most reliably, and what the
source `.srt` files typically already use. It warns about any base cue with no
translation so nothing is silently dropped.

## Step 5 — Self-review the Hebrew (the part that matters most)

A first-pass Hebrew translation is almost always *understandable* but not yet
*correct and natural*. Re-read the entire output file and fix two distinct classes
of problem. Read `references/hebrew-pitfalls.md` first — it lists the specific traps
with the exact wrong/right forms — then sweep the file for them.

1. **Outright grammatical errors** — verb gender/number agreement, hollow-root verbs
   that wrongly keep their middle י in 1st/2nd person (הביאת → **הבאת**), נהיה
   conjugation (נהיית → **נהייתי** in 1st person), and so on. These are objectively
   wrong and must be fixed.
2. **Technically-correct-but-unnatural phrasing** — calques that no native speaker
   would say, an invented idiom where Hebrew has a standard one (קרירת עור → **עור
   ברד** for goosebumps), or a noun used where an imperative is wanted (הנאה →
   **תהנו!** for "enjoy!"). Rewrite these to what a native speaker would actually say,
   while keeping the meaning and the line length subtitle-appropriate.

Use targeted Grep passes to catch systematic errors across the whole file, e.g.
search for `את ` immediately followed by a masculine-only verb form, or `הביא`/`נהיי`
to audit those specific conjugations — manual reading misses some, regex catches the
rest. Apply fixes in place with Edit.

After editing, re-run the structure check to prove you didn't disturb the timing:

```bash
python scripts/verify_srt.py _skeleton.json hebrew.srt
```

It confirms the output has the same cue count, indices, and timestamps as the base.

## Step 6 — Report the judgment calls

Translation that hides its uncertainty is untrustworthy. Finish with a concise report
to the user covering the decisions a careful reviewer would want to know about — not
every line, just the ones where you made a real choice:

- **Gender/number resolved from context**, especially where the references were
  silent or disagreed (e.g. "treated the speaker in cue 1115 as masculine based on
  the Polish; English was ambiguous").
- **Idioms / non-literal renderings** where you departed from a word-for-word reading
  to sound natural, and why.
- **Errors you found and fixed** in the review pass (the Step 5 corrections), so the
  user can spot-check them.
- **Names/places left transliterated**, and any you were unsure how to transliterate.
- **Alignment or source problems** — untranslated lines, malformed cues, or tracks
  that didn't line up — and how you handled each.

Keep it scannable (a short list grouped by category), and reference cue numbers so the
user can jump straight to anything they want to verify.

## Files in this skill

- `scripts/align_subtitles.py` — parse 2+ `.srt` files, treat the first as the
  skeleton, align the rest by timestamp; emit `_skeleton.json` and `_alignment.tsv`.
- `scripts/build_srt.py` — build the final Hebrew `.srt` from skeleton + translations
  JSON (UTF-8 BOM, CRLF).
- `scripts/verify_srt.py` — confirm the output preserves the base's count/indices/timing.
- `references/hebrew-pitfalls.md` — the specific Hebrew grammar and naturalness traps,
  with concrete wrong→right examples, to drive the Step 5 review.
