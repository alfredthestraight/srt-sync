#!/usr/bin/env python3
"""Confirm a built .srt preserves the base skeleton's structure exactly: same cue
count, same indices, same start/end timestamps. Text is intentionally ignored -- this
checks that translation didn't disturb the timing the user is relying on.

Exit code 0 = identical structure, 1 = mismatch (details printed).

Usage:
  python verify_srt.py skeleton.json hebrew.srt
"""
import json
import re
import sys

TS = re.compile(r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})')


def to_ms(h, m, s, ms):
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms.ljust(3, '0'))


def parse_srt(path):
    with open(path, 'r', encoding='utf-8-sig', errors='replace') as f:
        text = f.read()
    cues = []
    for block in re.split(r'\r?\n\r?\n+', text.strip()):
        lines = block.split('\n')
        ts_idx = next((i for i, ln in enumerate(lines) if '-->' in ln), None)
        if ts_idx is None:
            continue
        stamps = TS.findall(lines[ts_idx])
        if len(stamps) < 2:
            continue
        index = None
        for i in range(ts_idx, -1, -1):
            if lines[i].strip().isdigit():
                index = int(lines[i].strip())
                break
        cues.append({'index': index, 'start': to_ms(*stamps[0]), 'end': to_ms(*stamps[1])})
    return cues


def main():
    if len(sys.argv) != 3:
        print('usage: python verify_srt.py skeleton.json output.srt')
        return 2
    with open(sys.argv[1], 'r', encoding='utf-8-sig') as f:
        skeleton = json.load(f)
    out = parse_srt(sys.argv[2])

    problems = []
    if len(out) != len(skeleton):
        problems.append('cue count: skeleton %d, output %d' % (len(skeleton), len(out)))

    for i in range(min(len(out), len(skeleton))):
        s, o = skeleton[i], out[i]
        if s['index'] != o['index']:
            problems.append('cue #%d: index %s vs %s' % (i, s['index'], o['index']))
        if s['start'] != o['start'] or s['end'] != o['end']:
            problems.append('cue index %s: timing %d-%d vs %d-%d'
                            % (s['index'], s['start'], s['end'], o['start'], o['end']))

    if problems:
        print('STRUCTURE MISMATCH (%d issue(s)):' % len(problems))
        for p in problems[:50]:
            print('  ' + p)
        return 1
    print('OK: %d cues, indices and timestamps identical to skeleton' % len(out))
    return 0


if __name__ == '__main__':
    sys.exit(main())
