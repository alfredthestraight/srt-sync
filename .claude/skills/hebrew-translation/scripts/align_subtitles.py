#!/usr/bin/env python3
"""Parse two or more SRT files, treat the FIRST as the timing/structure skeleton,
and align the rest to it by timestamp so the cues line up side by side.

Why a skeleton + time alignment: differently-segmented subtitle files rarely share
cue counts (one language merges or splits lines, another adds translator credits,
another leaves a line untranslated). So cue N in the base is not reliably cue N in a
reference. Locking onto ONE file's numbering and timestamps keeps the Hebrew output a
clean drop-in replacement, and matching the other files by start time gives a correct
per-cue meaning cross-reference regardless of how they were segmented.

Outputs (into --out-dir, default = base file's directory):
  _skeleton.json   the base file's cues [{index, start, end, text}] -- the structure
                   the Hebrew output must preserve verbatim. Do not edit it.
  _alignment.tsv   one row per base cue: base text beside each reference's nearest-in-
                   time cue text, plus that match's OWN cue index in a <refname>_idx
                   column (so you can map "English cue 321" back to the base cue when
                   the user cites a reference file's numbering). Read this to translate
                   from; newlines in a cue are shown as the marker || so each cue stays
                   on one TSV row.

Usage:
  python align_subtitles.py BASE.srt REF1.srt [REF2.srt ...]
                            [--out-dir DIR] [--tolerance-ms 3000]
"""
import argparse
import json
import os
import re
import sys

TS = re.compile(r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})')
LINE_MARKER = '||'


def read_text(path):
    # utf-8-sig transparently strips a BOM if present; falls back for odd encodings.
    with open(path, 'r', encoding='utf-8-sig', errors='replace') as f:
        return f.read()


def to_ms(h, m, s, ms):
    ms = ms.ljust(3, '0')  # "12" -> "120"
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def parse_srt(text):
    """Return [{index, start, end, text}] tolerant of CRLF, blank-line drift, and the
    occasional malformed block (a stray index/timestamp leaking into the text). We key
    each cue off the line that actually contains '-->'; anything before it in the block
    is treated as the index, anything after it is the text."""
    blocks = re.split(r'\r?\n\r?\n+', text.strip())
    cues = []
    for block in blocks:
        lines = [ln for ln in block.split('\n')]
        # find the timestamp line
        ts_idx = next((i for i, ln in enumerate(lines) if '-->' in ln), None)
        if ts_idx is None:
            continue
        stamps = TS.findall(lines[ts_idx])
        if len(stamps) < 2:
            continue
        start = to_ms(*stamps[0])
        end = to_ms(*stamps[1])
        # index: first numeric-only line at or before the timestamp line, else position
        index = None
        for i in range(ts_idx, -1, -1):
            cand = lines[i].strip()
            if cand.isdigit():
                index = int(cand)
                break
        text_lines = [ln.rstrip('\r') for ln in lines[ts_idx + 1:]]
        # drop trailing empties
        while text_lines and not text_lines[-1].strip():
            text_lines.pop()
        cues.append({
            'index': index if index is not None else len(cues) + 1,
            'start': start,
            'end': end,
            'text': text_lines,
        })
    return cues


def align(base, ref, tol):
    """For each base cue, pick the ref cue whose start time is closest, within tol ms.
    Returns a list (parallel to base) of ref cue or None."""
    out = []
    for b in base:
        best, best_d = None, None
        for r in ref:
            d = abs(r['start'] - b['start'])
            if d <= tol and (best_d is None or d < best_d):
                best, best_d = r, d
        out.append(best)
    return out


def flat(cue):
    return LINE_MARKER.join(cue['text']) if cue else ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('base')
    ap.add_argument('refs', nargs='+')
    ap.add_argument('--out-dir')
    ap.add_argument('--tolerance-ms', type=int, default=3000)
    args = ap.parse_args()

    out_dir = args.out_dir or os.path.dirname(os.path.abspath(args.base))
    os.makedirs(out_dir, exist_ok=True)

    base = parse_srt(read_text(args.base))
    ref_names = [os.path.splitext(os.path.basename(p))[0] for p in args.refs]
    aligned = [align(base, parse_srt(read_text(p)), args.tolerance_ms) for p in args.refs]

    # _skeleton.json
    sk_path = os.path.join(out_dir, '_skeleton.json')
    with open(sk_path, 'w', encoding='utf-8') as f:
        json.dump(base, f, ensure_ascii=False, indent=2)

    # _alignment.tsv -- each reference contributes two columns: its matched text and
    # that match's OWN cue index (<refname>_idx). The index column matters because the
    # files don't share numbering: when the user later cites "cue 321" they may mean a
    # reference file's number, and this column maps it straight back to the base cue.
    base_name = os.path.splitext(os.path.basename(args.base))[0]
    header = ['index', 'start_ms', base_name]
    for name in ref_names:
        header += [name, name + '_idx']
    tsv_path = os.path.join(out_dir, '_alignment.tsv')
    with open(tsv_path, 'w', encoding='utf-8', newline='') as f:
        f.write('\t'.join(header) + '\n')
        for i, b in enumerate(base):
            row = [str(b['index']), str(b['start']), flat(b)]
            for j in range(len(args.refs)):
                match = aligned[j][i]
                row += [flat(match), str(match['index']) if match else '']
            f.write('\t'.join(c.replace('\t', ' ') for c in row) + '\n')

    # report match rates to stderr-safe stdout (ascii only)
    print('base cues: %d  (tolerance %d ms)' % (len(base), args.tolerance_ms))
    for j, name in enumerate(ref_names):
        matched = sum(1 for c in aligned[j] if c is not None)
        print('  %-20s matched %d / %d' % (name, matched, len(base)))
    print('wrote: %s' % sk_path)
    print('wrote: %s' % tsv_path)


if __name__ == '__main__':
    sys.exit(main())
