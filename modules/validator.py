"""SRT Validation Module — Hard Gate.

Checks for:
  1. Encoding inconsistencies (null bytes, low-confidence detection, undecodable chars)
  2. Broken formatting (missing/malformed blocks, bad indices, invalid timestamps,
     start >= end, empty content)
  3. Overlapping timestamps between consecutive entries
"""
from __future__ import annotations

import re

import chardet
import srt


_TS_RE = re.compile(
    r'^(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})'
)


def _ts_to_seconds(ts: str) -> float:
    h, rest = ts.split(':', 1)
    m, s_ms = rest.split(':', 1)
    s, ms = s_ms.split(',')
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


class SRTValidator:
    def __init__(self, srt_path: str) -> None:
        self.path = srt_path

    def validate(self) -> list[str]:
        """Run all checks. Returns issue strings; empty list = valid."""
        issues: list[str] = []

        encoding_issues, raw, encoding = self._check_encoding()
        issues.extend(encoding_issues)
        if encoding_issues:
            return issues

        print(f"  Encoding detected: {encoding}")

        content = raw.decode(encoding, errors='replace').lstrip('﻿')

        format_issues = self._check_format(content)
        issues.extend(format_issues)
        if format_issues:
            return issues

        entries = list(srt.parse(content))
        overlap_issues = self._check_overlaps(entries)
        issues.extend(overlap_issues)

        if not issues:
            print(f"  Entries parsed: {len(entries)}")

        return issues

    # ── Encoding ─────────────────────────────────────────────────────────────

    def _check_encoding(self) -> tuple[list[str], bytes, str]:
        issues: list[str] = []

        with open(self.path, 'rb') as f:
            raw = f.read()

        if b'\x00' in raw:
            issues.append(
                "Encoding: File contains null bytes. "
                "It may be UTF-16 without BOM, binary, or corrupted."
            )
            return issues, raw, 'utf-8'

        detected = chardet.detect(raw)
        encoding: str = detected.get('encoding') or 'utf-8'
        confidence: float = detected.get('confidence') or 0.0

        if confidence < 0.70:
            issues.append(
                f"Encoding: Low detection confidence ({confidence:.0%}) for '{encoding}'. "
                "File may use mixed or inconsistent encoding."
            )
            return issues, raw, encoding

        try:
            decoded = raw.decode(encoding)
        except (UnicodeDecodeError, LookupError) as exc:
            issues.append(f"Encoding: Cannot decode file as '{encoding}': {exc}")
            return issues, raw, 'utf-8'

        bad = decoded.count('�')
        if bad > 0:
            issues.append(
                f"Encoding: {bad} character(s) could not be decoded with '{encoding}'. "
                "Encoding inconsistency detected."
            )

        return issues, raw, encoding

    # ── Format ───────────────────────────────────────────────────────────────

    def _check_format(self, content: str) -> list[str]:
        issues: list[str] = []
        blocks = [b.strip() for b in re.split(r'\n{2,}', content.strip()) if b.strip()]

        if not blocks:
            issues.append("Format: File is empty or contains no subtitle blocks.")
            return issues

        for position, block in enumerate(blocks, start=1):
            issues.extend(self._check_block(block, position))

        return issues

    def _check_block(self, block: str, position: int) -> list[str]:
        issues: list[str] = []
        lines = block.split('\n')

        if len(lines) < 3:
            issues.append(
                f"Format: Block {position} has only {len(lines)} line(s); "
                "needs at least index, timestamp, and content."
            )
            return issues

        # ── Index line ──
        try:
            idx = int(lines[0].strip())
            if idx != position:
                issues.append(
                    f"Format: Block {position} has index {idx} (expected {position})."
                )
        except ValueError:
            issues.append(
                f"Format: Block {position} has non-numeric index: {lines[0].strip()!r}"
            )

        # ── Timestamp line ──
        m = _TS_RE.match(lines[1].strip())
        if not m:
            issues.append(
                f"Format: Block {position} has malformed timestamp: {lines[1].strip()!r}"
            )
        else:
            start_s = _ts_to_seconds(m.group(1))
            end_s = _ts_to_seconds(m.group(2))
            if start_s >= end_s:
                issues.append(
                    f"Format: Block {position} start ({m.group(1)}) >= end ({m.group(2)})."
                )

        # ── Content ──
        content_text = '\n'.join(lines[2:]).strip()
        if not content_text:
            issues.append(f"Format: Block {position} has empty content.")

        return issues

    # ── Overlaps ─────────────────────────────────────────────────────────────

    def _check_overlaps(self, entries: list[srt.Subtitle]) -> list[str]:
        issues: list[str] = []
        for i in range(len(entries) - 1):
            a, b = entries[i], entries[i + 1]
            if a.end > b.start:
                overlap_ms = (a.end - b.start).total_seconds() * 1000
                issues.append(
                    f"Overlap: Entry {a.index} ends at {a.end} but entry {b.index} "
                    f"starts at {b.start} — overlap of {overlap_ms:.0f} ms."
                )
        return issues
