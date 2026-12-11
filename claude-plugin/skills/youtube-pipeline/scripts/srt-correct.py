#!/usr/bin/env python3
"""Correct SRT text against the TTS source script (ground truth).

Keeps Whisper's segment count + timing exactly. Replaces each segment's
display text with the aligned span of the script (Whisper drift ->
script-accurate wording). SRT-side hallucinations (chars with no script
counterpart) are dropped.

Non-spoken structural markdown in the script (headings, chapter
timestamps, code fences, blockquote version notes, hashtag tail) is
stripped before alignment so it never leaks into subtitles.

Usage: python3 srt_correct.py <script.txt> <in.srt> <out.srt>
"""
import re
import sys
import difflib
from pathlib import Path

MAX_CHARS = 20
WS = re.compile(r'\s+')
MARKER = re.compile(r'<#\d+(?:\.\d+)?#>')

# Non-spoken structure (mirrors generate-srt.py _clean_script_for_alignment,
# plus code fences + single-timestamp chapter lines)
CODE_FENCE = re.compile(r'```.*?```', re.DOTALL)
MD_HEADING = re.compile(r'^#{1,6}\s+.*$', re.MULTILINE)
# Visual cues（畫面，...) are NotebookLM slide instructions, not spoken
# (added 2026-09-24; without this they leak into subtitle text as inserts)
VISUAL_CUE = re.compile(r'^\s*[（(][畫画]面[，,].*$', re.MULTILINE)
TS_LINE = re.compile(
    r'^\s*\d{1,2}:\d{2}(?::\d{2})?\s*(?:[–—-]\s*\d{1,2}:\d{2}(?::\d{2})?)?\b.*$',
    re.MULTILINE)
BLOCKQUOTE = re.compile(r'^>\s.*$', re.MULTILINE)
HR_LINE = re.compile(r'^---+\s*$', re.MULTILINE)
HASHTAG_HEADER = re.compile(r'^\*\*Hashtags[：:]\*\*\s*$', re.MULTILINE)
HASHTAG_LIST = re.compile(r'^#[^\n]+\s*$', re.MULTILINE)
INLINE_BOLD = re.compile(r'\*\*(.+?)\*\*')
MULTI_NL = re.compile(r'\n{3,}')


def strip_nonspoken(text):
    """Remove structural markdown that has no corresponding audio."""
    text = CODE_FENCE.sub('', text)
    text = MD_HEADING.sub('', text)
    text = VISUAL_CUE.sub('', text)
    text = TS_LINE.sub('', text)
    text = BLOCKQUOTE.sub('', text)
    text = HR_LINE.sub('', text)
    text = HASHTAG_HEADER.sub('', text)
    text = HASHTAG_LIST.sub('', text)
    text = INLINE_BOLD.sub(r'\1', text)
    text = MULTI_NL.sub('\n\n', text)
    return text.strip()


def norm_keep(ch):
    """Match-relevant char: CJK or ASCII alnum (lowercased)."""
    if '一' <= ch <= '鿿':
        return ch
    if ch.isascii() and ch.isalnum():
        return ch.lower()
    return None


def parse_srt(path):
    blocks = Path(path).read_text(encoding='utf-8').strip().split('\n\n')
    segs = []
    for b in blocks:
        lines = b.split('\n')
        segs.append({'idx': lines[0], 'time': lines[1],
                     'text': ''.join(lines[2:])})
    return segs


def build_norm_map(text):
    """Return (norm_string, norm_pos -> orig_pos list)."""
    norm, positions = [], []
    for i, ch in enumerate(text):
        k = norm_keep(ch)
        if k is not None:
            norm.append(k)
            positions.append(i)
    return ''.join(norm), positions


def visible_len(s):
    return len(WS.sub('', s))


def main():
    script_path, in_srt, out_srt = sys.argv[1], sys.argv[2], sys.argv[3]

    raw = Path(script_path).read_text(encoding='utf-8')
    script = strip_nonspoken(MARKER.sub('', raw))
    script_norm, script_pos = build_norm_map(script)

    segs = parse_srt(in_srt)
    seg_texts = ''.join(s['text'] for s in segs)
    srt_norm, _ = build_norm_map(seg_texts)
    # map srt norm position -> segment index
    seg_of = []
    for k, s in enumerate(segs):
        seg_of += [k] * len(build_norm_map(s['text'])[0])

    sm = difflib.SequenceMatcher(None, script_norm, srt_norm, autojunk=False)

    # per-segment script norm-index ranges [lo, hi] (inclusive)
    ranges = {}

    def extend(k, si):
        if k < 0 or k >= len(segs):
            return
        if k not in ranges:
            ranges[k] = [si, si]
        else:
            ranges[k][0] = min(ranges[k][0], si)
            ranges[k][1] = max(ranges[k][1], si)

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            for d in range(i2 - i1):
                extend(seg_of[j1 + d], i1 + d)
        elif tag == 'replace':
            # pair srt chars with script chars in order; extra script chars
            # attach to the last srt segment of the block
            n_srt, n_scr = j2 - j1, i2 - i1
            for d in range(max(n_srt, n_scr)):
                si = i1 + min(d, n_scr - 1)
                k = seg_of[j1 + min(d, n_srt - 1)] if n_srt else None
                if n_srt == 0:
                    continue
                extend(k, si)
            if n_scr > n_srt and n_srt > 0:
                for si in range(i1 + n_srt, i2):
                    extend(seg_of[j2 - 1], si)
        elif tag == 'insert':
            # script-only text: attach to segment of the next srt char,
            # else the last segment
            if j2 < len(seg_of):
                k = seg_of[j2]
            elif seg_of:
                k = len(segs) - 1
            else:
                k = 0
            for si in range(i1, i2):
                extend(k, si)
        # 'delete': srt-side hallucination -> drop silently

    # render display text from script original chars
    for k, s in enumerate(segs):
        if k in ranges:
            lo, hi = ranges[k]
            a, b = script_pos[lo], script_pos[hi]
            text = script[a:b + 1]
        else:
            text = ''  # pure hallucination segment (blanked below)
        s['new_text'] = WS.sub(' ', text).strip()

    texts = [s['new_text'] for s in segs]

    def tail_unit(t):
        """Last movable unit: trailing punct run, ascii word, or 1 CJK char."""
        if not t:
            return ''
        last = t[-1]
        if not norm_keep(last):
            i = len(t)
            while i > 0 and not norm_keep(t[i - 1]):
                i -= 1
            return t[i:]
        if last.isascii() and last.isalnum():
            i = len(t)
            while i > 0 and t[i - 1].isascii() and t[i - 1].isalnum():
                i -= 1
            return t[i:]
        return t[-1]

    def head_unit(t):
        if not t:
            return ''
        first = t[0]
        if not norm_keep(first):
            i = 0
            while i < len(t) and not norm_keep(t[i]):
                i += 1
            return t[:i]
        if first.isascii() and first.isalnum():
            i = 0
            while i < len(t) and t[i].isascii() and t[i].isalnum():
                i += 1
            return t[:i]
        return t[0]

    # rebalance: push overflow tails forward, then pull heads backward
    for _pass in range(3):
        for k in range(len(texts)):
            while visible_len(texts[k]) > MAX_CHARS:
                u = tail_unit(texts[k])
                if (not u or k + 1 >= len(texts)
                        or visible_len(texts[k + 1]) + len(u) > MAX_CHARS):
                    break
                texts[k] = texts[k][:-len(u)].rstrip()
                glue = (u and texts[k + 1]
                        and (norm_keep(u[-1]) is not None
                             and norm_keep(texts[k + 1][0]) is not None)
                        and (u[-1].isascii() != texts[k + 1][0].isascii()))
                texts[k + 1] = u + (' ' if glue else '') + texts[k + 1]
        for k in range(len(texts) - 1, -1, -1):
            while visible_len(texts[k]) > MAX_CHARS:
                u = head_unit(texts[k])
                if (not u or k == 0
                        or visible_len(texts[k - 1]) + len(u) > MAX_CHARS):
                    break
                texts[k] = texts[k][len(u):].lstrip()
                texts[k - 1] = texts[k - 1] + u

    problems = []
    for k, s in enumerate(segs):
        s['new_text'] = texts[k]
        if visible_len(texts[k]) > MAX_CHARS:
            problems.append((k + 1, 'STILL-OVER', texts[k]))

    # report script coverage
    consumed = sum(r[1] - r[0] + 1 for r in ranges.values())
    # union coverage (ranges may overlap slightly)
    cov = [False] * len(script_norm)
    for lo, hi in ranges.values():
        for i in range(lo, hi + 1):
            cov[i] = True
    print(f"script norm chars: {len(script_norm)}, covered: {sum(cov)} "
          f"({sum(cov)/len(script_norm)*100:.1f}%)")
    print(f"segments with script span: {len(ranges)}/{len(segs)}")
    print(f"problems: {len(problems)}")
    for p in problems[:15]:
        print("  ", p)

    blocks = []
    for s in segs:
        lines = [s['idx'], s['time']] + ([s['new_text']] if s['new_text'] else [])
        blocks.append('\n'.join(lines))
    Path(out_srt).write_text('\n\n'.join(blocks) + '\n', encoding='utf-8')
    print(f"written: {out_srt}")

    # change summary
    changed = sum(1 for s in segs
                  if WS.sub('', s['text']) != WS.sub('', s['new_text']))
    print(f"segments text changed: {changed}/{len(segs)}")


if __name__ == '__main__':
    main()
