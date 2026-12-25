#!/usr/bin/env python3
"""Build the final Hebrew .srt from the base skeleton + a translations JSON.

skeleton.json     produced by align_subtitles.py: [{index, start, end, text}, ...].
translations.json maps each base cue index to its Hebrew lines. Both of these forms
                  are accepted:
                    {"1": ["line a", "line b"], "2": ["line"], ...}   (index -> lines)
                    {"1": "single line", ...}                          (string allowed)
                  Keys may be the cue index (recommended) or, if you prefer position,
                  pass --by-position to treat keys 0..N-1 as the Nth cue in order.

Use JSON, not a Python dict literal: Hebrew text contains " and ' (e.g. היו״ר), which
break .py string literals but are fine in JSON.

Output is written UTF-8 WITH BOM and CRLF line endings -- the combination real .srt
players (especially on Windows, with RTL text) handle most reliably and what source
.srt files typically already use. Any cue with no translation is written with a
placeholder and reported, so nothing is silently dropped.

Usage:
  python build_srt.py skeleton.json translations.json -o hebrew.srt [--by-position]
"""
import argparse
import json
import sys


def load(path):
    with open(path, 'r', encoding='utf-8-sig') as f:
        return json.load(f)


def ms_to_ts(ms):
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return '%02d:%02d:%02d,%03d' % (h, m, s, ms)


def as_lines(val):
    if isinstance(val, list):
        return [str(x) for x in val]
    return [str(val)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('skeleton')
    ap.add_argument('translations')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--by-position', action='store_true',
                    help='treat translation keys as 0-based position, not cue index')
    args = ap.parse_args()

    skeleton = load(args.skeleton)
    trans = load(args.translations)

    missing = []
    blocks = []
    for pos, cue in enumerate(skeleton):
        # JSON object keys are always strings, so a string lookup is all that can match.
        key = str(pos) if args.by_position else str(cue['index'])
        if key in trans:
            lines = as_lines(trans[key])
        else:
            lines = ['[[MISSING TRANSLATION]]']
            missing.append(cue['index'])
        block = '%d\r\n%s --> %s\r\n%s' % (
            cue['index'], ms_to_ts(cue['start']), ms_to_ts(cue['end']),
            '\r\n'.join(lines))
        blocks.append(block)

    content = '\r\n\r\n'.join(blocks) + '\r\n'
    with open(args.output, 'w', encoding='utf-8-sig', newline='') as f:
        f.write(content)

    print('wrote %d cues -> %s' % (len(skeleton), args.output))
    if missing:
        print('WARNING: %d cue(s) had no translation: %s'
              % (len(missing), ', '.join(map(str, missing[:50]))))
    else:
        print('all cues translated')


if __name__ == '__main__':
    sys.exit(main())
