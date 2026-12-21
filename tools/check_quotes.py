#!/usr/bin/env python3
"""Check that quoted source text in analysis/draft Markdown matches the corpus.

Usage: python3 tools/check_quotes.py FILE.md [FILE.md ...]

A quotation is 「…」 followed (optionally after spaces) by a citation 〔…〕 that
contains one or more line IDs such as AFF-l00815 or AFF-l00815〜00820 /
AFF-l00815〜AFF-l00820. The quote passes when its text occurs, exactly, inside
one line of the cited range or inside the concatenation of the range's
utterances. Citations to unknown line IDs are reported as well.
Exit status is 1 when any problem is found.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / 'work/corpus/corpus.jsonl'

QUOTE_RE = re.compile(r'「([^「」]*)」[ \t　]*〔([^〕]*)〕')
CITE_RE = re.compile(r'([A-Z]+)-l(\d{5})(?:〜(?:([A-Z]+)-l)?(\d{5}))?')
ANY_LID_RE = re.compile(r'\b([A-Z]+)-l(\d{5})\b')


def load_corpus():
    lines = {}
    with CORPUS.open(encoding='utf-8') as f:
        for raw in f:
            rec = json.loads(raw)
            lines[rec['lid']] = rec
    return lines


def expand(cite, lines):
    """Return list of lids for every range in a citation string."""
    out, missing = [], []
    for m in CITE_RE.finditer(cite):
        prefix, start = m.group(1), int(m.group(2))
        end = int(m.group(4)) if m.group(4) else start
        if m.group(3) and m.group(3) != prefix:
            missing.append(m.group(0))
            continue
        if end < start:
            missing.append(m.group(0))
            continue
        for n in range(start, end + 1):
            lid = f'{prefix}-l{n:05d}'
            if lid in lines:
                out.append(lid)
            else:
                missing.append(lid)
    return out, missing


def check_file(path, lines):
    text = Path(path).read_text(encoding='utf-8')
    problems = []
    n_quotes = 0
    for m in QUOTE_RE.finditer(text):
        quote, cite = m.group(1), m.group(2)
        lids, missing = expand(cite, lines)
        if not lids and not missing:
            continue  # citation without line IDs (e.g. VIS-p, official pages)
        n_quotes += 1
        lineno = text.count('\n', 0, m.start()) + 1
        if missing:
            problems.append((lineno, 'unknown-lid', quote, cite, ','.join(missing)))
            continue
        recs = [lines[l] for l in lids]
        ok = any(quote in r['text'] for r in recs)
        if not ok:
            joined = ''.join((r.get('utterance') or r['text']) for r in recs)
            ok = quote in joined
        if not ok:
            problems.append((lineno, 'mismatch', quote, cite, ''))
    # bare citations to unknown lids anywhere in the file
    for m in ANY_LID_RE.finditer(text):
        lid = f'{m.group(1)}-l{m.group(2)}'
        if lid not in lines:
            lineno = text.count('\n', 0, m.start()) + 1
            problems.append((lineno, 'unknown-lid', '', lid, lid))
    return n_quotes, problems


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    lines = load_corpus()
    bad = 0
    for path in argv[1:]:
        n, problems = check_file(path, lines)
        seen = set()
        uniq = []
        for p in problems:
            key = (p[0], p[1], p[3])
            if key not in seen:
                seen.add(key)
                uniq.append(p)
        print(f'{path}: quotes checked {n}, problems {len(uniq)}')
        for lineno, kind, quote, cite, extra in uniq:
            q = quote if len(quote) <= 40 else quote[:40] + '…'
            print(f'  L{lineno} {kind}: 「{q}」〔{cite}〕 {extra}'.rstrip())
        bad += len(uniq)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
