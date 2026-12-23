"""score_build.py — 扒谱：把 sp.py notes 的结果写成五线谱、鼓谱、和弦谱、简谱（sp.py score）。

用法
  sp.py score <notes 输出目录|项目> [--parts lead,chords,bass,drums,jianpu,keys,tab,full] [--lyrics 歌词文件] [--words 时间文件]
              [--title 歌名] [--out 目录] [--pdf] [--png] [--json]
  项目      读 <项目>/10_transcription（先跑 sp.py notes），写进 <项目>/10_transcription/score_sheets
  --parts   不写就把能出的都出：lead 主旋律谱（旋律、和弦、歌词、段落），chords 和弦谱文本（字母版、级数版），bass 贝斯谱，
            drums 鼓谱，jianpu 简谱，keys 键盘左右手分谱，tab 吉他五线谱加六线谱，full 总谱
  --lyrics  歌词文本；项目默认用 02_brief/lyrics.md，再没有就用转写听到的词
  --words   逐字时间（transcript.json 或 Suno 对齐结果）；默认用 notes.json 里记着的那一份
  --pdf     再出 PDF：五线谱用 MuseScore 4，简谱用 jianpu-ly（.venv-notes）加 LilyPond

输出（<out>）
  lead.musicxml  bass.musicxml  drums.musicxml  keys.musicxml  tab.musicxml  full.musicxml  chord_chart.txt  chord_chart_roman.txt
  jianpu.txt（jianpu-ly 的输入）  加 --pdf 时另有同名 .pdf  score-report.json  score-report.md

退出码  0 完成；1 处理失败（含小节时值对不上）；2 参数或输入有误；3 要 PDF 但缺 MuseScore、LilyPond 或 jianpu-ly（MusicXML 和文本照出）。
谱子是对用户自己歌曲的转写；自动转写只能当草稿。MusicXML 按 W3C MusicXML 4.0 的元素顺序自己写，没有抄别家代码。
"""
from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import shutil
import statistics
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import notes as nt  # noqa: E402
from common import now_iso, read_json, resolve_project, sha256_file, utf8_stdio, write_json  # noqa: E402

VERSION = "1.0 (2026-12-22)"
COPYRIGHT = "谱子是对用户自己歌曲的转写；自动转写，只能当草稿"
PPQ = nt.PPQ
DIV = 24                     # MusicXML 里一个四分音符分成几份：十六分 6、三连八分 8，都是整数
TICK = PPQ // DIV
PARTS = ("lead", "chords", "bass", "drums", "jianpu", "keys", "tab", "full")
SPLIT_AT = 60                # 键盘左右手的分界（中央 C），待确认假设
WIDE_RANGE = 26              # 合成器、弦乐这类轨九成的音跨过多少个半音就写成高低两行谱，待确认假设
MATCH_S = 0.6                # 字和音符的起点差多少秒以内才算对得上（待确认假设）
SKIP_SYL, SKIP_NOTE = 0.7, 0.16
VALUES = [(1920, "whole", 0), (1440, "half", 1), (960, "half", 0), (720, "quarter", 1), (480, "quarter", 0), (360, "eighth", 1), (240, "eighth", 0),
          (180, "16th", 1), (120, "16th", 0), (60, "32nd", 0)]
TRIPLET = [(320, "quarter"), (160, "eighth"), (80, "16th")]
LEVEL = {"eighth": 1, "16th": 2, "32nd": 3}
KINDS = {"maj": ("major", ""), "min": ("minor", "m"), "7": ("dominant", "7"), "maj7": ("major-seventh", "maj7"), "m7": ("minor-seventh", "m7"), "sus2": ("suspended-second", "sus2"),
         "sus4": ("suspended-fourth", "sus4"), "dim": ("diminished", "dim"), "aug": ("augmented", "aug")}
LY_KIND = {"maj": "", "min": ":m", "7": ":7", "maj7": ":maj7", "m7": ":m7", "sus2": ":sus2", "sus4": ":sus4", "dim": ":dim", "aug": ":aug"}
# 鼓谱线位：常用的五线鼓谱记法（底鼓第一间，军鼓第三间，镲用叉头写在上加间）。(音名, 八度, 符头, 名字)
DRUM_MAP = {35: ("F", 4, None, "底鼓"), 36: ("F", 4, None, "底鼓"), 37: ("C", 5, "x", "鼓边"), 38: ("C", 5, None, "军鼓"), 39: ("C", 5, "x", "拍手"), 40: ("C", 5, None, "军鼓"),
            42: ("G", 5, "x", "闭镲"), 44: ("D", 4, "x", "踩镲"), 46: ("G", 5, "circle-x", "开镲"), 49: ("A", 5, "x", "吊镲"), 51: ("F", 5, "x", "叮叮镲"), 41: ("A", 4, None, "落地嗵"),
            43: ("A", 4, None, "落地嗵"), 45: ("A", 4, None, "低嗵"), 47: ("D", 5, None, "中嗵"), 48: ("D", 5, None, "中嗵"), 50: ("E", 5, None, "高嗵"), 54: ("B", 5, "x", "铃鼓"),
            63: ("G", 4, None, "康加（高）"), 64: ("E", 4, None, "康加（低）"), 70: ("G", 5, "x", "沙锤")}
# 导 PDF 时给 MuseScore 的样式：默认的歌词间距 0.25 格，英文词会挤成一串
MSCORE_STYLE = """<?xml version="1.0" encoding="UTF-8"?>
<museScore version="4.20"><Style><lyricsMinDistance>0.75</lyricsMinDistance><minMeasureWidth>8</minMeasureWidth></Style></museScore>
"""
GUITAR = (64, 59, 55, 50, 45, 40)
COMPOUND = {w.replace("-", ""): w.split("-") for w in (
    "some-thing some-times some-one some-where some-how some-day ev-ery ev-ery-thing ev-ery-one ev-ery-where ev-ery-day no-thing any-thing any-one fire-light "
    "for-ev-er nev-er ev-er o-ver riv-er moon-light sun-light mid-night home-town some-body no-body any-more be-fore").split()}


class ScoreError(ValueError):
    """输入有误。"""


# ================================================================== 音名
def spell(pitch: int, fifths: int) -> tuple[str, int, int]:
    """MIDI 音高 → (音名, 升降, 八度)。在五度链上取调号附近的写法：调内音照调号，升四、升五、降三、降七按习惯写。"""
    pc = pitch % 12
    lof = next(k for k in range(fifths - 3, fifths + 9) if (k * 7) % 12 == pc)
    step, alter = "FCGDAEB"[(lof + 1) % 7], (lof + 1) // 7
    base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[step]
    return step, alter, (pitch - alter - base) // 12 - 1


# ================================================================== 时值
def _fits(p: int, d: int, bar: int, rest: bool) -> bool:
    """时值 d 能不能从小节里的 p 起写成一个符号：不跨过看不见的强拍，切分音只在半小节以内。"""
    half = 960 if bar % 960 == 0 else bar
    same = p // half == (p + d - 1) // half
    if d == 1920:
        return p == 0
    if d == 1440:
        return p == 0 and not (rest and bar != 1440)
    if d == 960:
        return p % 960 == 0 if rest and bar % 960 == 0 else p % 480 == 0 and (p % 960 == 0 or bar % 960 != 0 or bar == 1920)
    if d == 720:
        return not rest and same and p % 240 == 0 and p % 480 in (0, 240)
    if d == 480:
        return p % 480 == 0 or (not rest and p % 480 == 240 and same)
    if d == 360:
        return not rest and p % 480 in (0, 120)
    if d == 240:
        return p % 240 == 0 or (not rest and p % 480 == 120)
    if d == 180:
        return not rest and p % 240 in (0, 60)
    return p % d == 0


def split_span(a: int, b: int, bar: int, trip: set[int], rest: bool) -> list[dict]:
    """小节里 [a, b) 这一段拆成能写的符号。trip: 哪几拍是三连音。"""
    out, p = [], a
    while p < b:
        beat = p // PPQ
        if beat in trip:
            end = min(b, (beat + 1) * PPQ)
            d, t = next(((d, t) for d, t in TRIPLET if p + d <= end and (p % PPQ) % 80 == 0 and (d != 320 or p % PPQ in (0, 160))), (0, ""))
            if not d:
                raise ScoreError(f"三连音里有放不下的时值: {p}–{end}")
            out.append({"p": p, "d": d, "type": t, "dots": 0, "trip": True})
        else:
            stop = min([b] + [k * PPQ for k in trip if k * PPQ > p])
            d, t, dots = next(((d, t, k) for d, t, k in VALUES if p + d <= stop and _fits(p, d, bar, rest)), (0, "", 0))
            if not d:
                raise ScoreError(f"放不下的时值: {p}–{b}")
            out.append({"p": p, "d": d, "type": t, "dots": dots, "trip": False})
        p += out[-1]["d"]
    return out


def make_bars(first: int, last: int, bar: int, full_pickup: bool = False) -> list[dict]:
    """小节表。first < 0 时前面有弱起：五线谱写成第 0 小节（只写实际有的几拍），简谱写满一整小节。"""
    bars = []
    if first < 0:
        k = math.floor(first / bar)
        for j in range(k, 0):
            bars.append({"no": j + 1, "t0": j * bar, "len": bar, "implicit": False, "skip": 0})
        if not full_pickup and k == -1:
            skip = ((first - k * bar) // PPQ) * PPQ
            bars[-1].update(no=0, t0=bars[-1]["t0"] + skip, len=bar - skip, implicit=skip > 0, skip=skip)
    n = max(1, math.ceil(last / bar))
    return bars + [{"no": j + 1, "t0": j * bar, "len": bar, "implicit": False, "skip": 0} for j in range(n)]


def lay(events: list[dict], bars: list[dict], bar: int) -> list[list[dict]]:
    """单声部的事件（不重叠，按时间排好）排进小节：拆时值、连音线、补休止。每小节返回一串符号。"""
    out = []
    i = 0
    for b in bars:
        t0, t1 = b["t0"], b["t0"] + b["len"]
        spans, p = [], t0
        while i < len(events) and events[i]["t1"] <= t0:
            i += 1
        j = i
        while j < len(events) and events[j]["t0"] < t1:
            e = events[j]
            s, z = max(e["t0"], t0), min(e["t1"], t1)
            if s > p:
                spans.append((p, s, None))
            spans.append((s, z, e))
            p = z
            j += 1
        if p < t1:
            spans.append((p, t1, None))
        off = b["skip"] - t0  # 小节里的位置；弱起小节从它在整小节里的位置算
        trip = {(x + off) // PPQ for s, z, _ in spans for x in (s, z) if (x + off) % 60 and (x + off) % 80 == 0}
        items = []
        if len(spans) == 1 and spans[0][2] is None and not b["implicit"]:
            items.append({"p": 0, "d": b["len"], "type": None, "dots": 0, "trip": False, "ev": None, "whole": True})
        else:
            for s, z, e in spans:
                ps = split_span(s + off, z + off, bar, trip, e is None)
                for k, q in enumerate(ps):
                    q["ev"] = e
                    q["first"] = e is not None and k == 0 and s == e["t0"]
                    q["tie_stop"] = e is not None and not q["first"]
                    q["tie_start"] = e is not None and not (k == len(ps) - 1 and z == e["t1"])
                items += ps
        _beam(items)
        out.append(items)
    return out


def _beam(items: list[dict]) -> None:
    """符杠：一拍一组；三连音标起止。"""
    groups: dict[int, list[dict]] = {}
    for q in items:
        if q.get("whole"):
            continue
        groups.setdefault(q["p"] // PPQ, []).append(q)
    for g in groups.values():
        tr = [q for q in g if q["trip"]]
        if tr:
            tr[0]["tup"], tr[-1]["tup_end"] = True, True
        runs, cur = [], []
        for q in g:
            if q["ev"] is not None and q["type"] in LEVEL:
                cur.append(q)
            elif cur:
                runs.append(cur)
                cur = []
        runs.append(cur)
        for r in runs:
            if len(r) < 2:
                continue
            for lv in range(1, 4):
                on = [LEVEL[q["type"]] >= lv for q in r]
                for k, q in enumerate(r):
                    if not on[k]:
                        continue
                    pre, nxt = k > 0 and on[k - 1], k + 1 < len(r) and on[k + 1]
                    v = "continue" if pre and nxt else "end" if pre else "begin" if nxt else "forward hook" if k == 0 else "backward hook"
                    q.setdefault("beams", []).append((lv, v))


def chordify(notes: list[dict]) -> tuple[list[dict], int]:
    """复音写成一个声部：同一起点的音合成和弦，后面有新的起音就在那里收住。返回 (事件, 收短了几个音)。"""
    by: dict[int, list[dict]] = {}
    for n in notes:
        by.setdefault(n["q0"], []).append(n)
    ts = sorted(by)
    ev, cut = [], 0
    for i, t in enumerate(ts):
        g = {}
        for n in by[t]:  # 同音高只留一个
            if n["pitch"] not in g or n["q1"] > g[n["pitch"]]["q1"]:
                g[n["pitch"]] = n
        end = max(n["q1"] for n in g.values())
        if i + 1 < len(ts) and end > ts[i + 1]:
            end = ts[i + 1]
        cut += sum(n["q1"] > end for n in g.values())
        ev.append({"t0": t, "t1": max(end, t + 60), "notes": [g[p] for p in sorted(g)]})
    return ev, cut


def drum_events(notes: list[dict], step: int) -> list[dict]:
    """鼓：每一下写到下一下或这一拍结束为止，这样休止最少，符杠按拍分组。"""
    by: dict[int, dict[tuple, dict]] = {}
    for n in notes:
        m = DRUM_MAP.get(n["pitch"], ("E", 4, None, f"打击乐 {n['pitch']}"))
        by.setdefault(n["q0"], {}).setdefault(m[:3], n)
    ts = sorted(by)
    return [{"t0": t, "t1": min((t // PPQ + 1) * PPQ, ts[i + 1] if i + 1 < len(ts) else 10 ** 9), "notes": list(by[t].values())} for i, t in enumerate(ts)]


# ================================================================== 歌词
SMALL_KANA = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")
UNIT = re.compile(r"th|sh|ch|ph|wh|ck|gh|ng|[bcdfgpkt][lr]|s[cklmnptw]|tw|qu|[a-z]")


def syllables(word: str) -> list[str]:
    """一个词拆成音节（标点跟着走）。汉字、谚文、假名本来就一字一块；英文按元音组拆，只求唱词够用。"""
    from lyric_lint import en_syllables

    m = re.search(r"[A-Za-z][A-Za-z'’]*", word)
    if not m:
        return [word]
    core = m.group()
    low = core.lower().replace("’", "'")
    parts = COMPOUND.get(low)
    if parts is None:
        n = en_syllables(low)
        if n <= 1:
            return [word]
        vow = [(g.start(), g.end()) for g in re.finditer(r"[aeiouy]+", low)]
        if low[0] == "y" and vow and vow[0] == (0, 1) and len(vow) > n:
            vow = vow[1:]
        vow = vow[:n]  # 词尾不发音的 e 在最后，去掉
        cuts = []
        for (_, e), (s, _) in zip(vow[:-1], vow[1:]):
            u = UNIT.findall(low[e:s])
            keep = "" if len(u) <= 1 else u[0]
            cuts.append(e + len(keep))
        parts = [core[a:b] for a, b in zip([0, *cuts], [*cuts, len(core)])]
    out, k = [], 0
    for p in parts:
        out.append(core[k:k + len(p)])
        k += len(p)
    out[0] = word[:m.start()] + out[0]
    out[-1] += word[m.end():]
    return [x for x in out if x]


def timed_syllables(lines: list[dict] | None, segments: list[dict]) -> tuple[list[dict], dict]:
    """歌词 + 逐字时间 → [{text, t, end, syllabic, line}]。没命中的词在前后命中的词之间内插。"""
    from deliver import _items
    from transcribe import _transcript_tokens, tokenize

    tr = _transcript_tokens(segments)
    if not lines:
        lines = [{"text": str(s.get("text") or " ".join(str(w.get("word", "")).strip() for w in s.get("words") or []))} for s in segments]
    items = [{"text": it["text"], "tokens": tokenize(it["text"]), "line": i} for i, ln in enumerate(lines) for it in _items(ln["text"])]
    items = [it for it in items if it["tokens"]]
    flat = [(t, i) for i, it in enumerate(items) for t in it["tokens"]]
    hit = 0
    for blk in difflib.SequenceMatcher(None, [t for t, _ in flat], [t[0] for t in tr], autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            it, (_, a, b) = items[flat[blk.a + k][1]], tr[blk.b + k]
            it["t"], it["end"] = min(it.get("t", a), a), max(it.get("end", b), b)
            hit += 1
    known = [i for i, it in enumerate(items) if "t" in it]
    for i, it in enumerate(items):
        if "t" in it:
            continue
        a = max((k for k in known if k < i), default=None)
        b = min((k for k in known if k > i), default=None)
        if a is None or b is None:
            it["drop"] = True  # 头尾没有参照，不猜
            continue
        lo, hi = items[a]["end"], items[b]["t"]
        it["t"], it["end"] = lo + (hi - lo) * (i - a - 1) / (b - a - 1), lo + (hi - lo) * (i - a) / (b - a - 1)
        it["guess"] = True
    out = []
    for i, it in enumerate(items):
        if it.get("drop"):
            continue
        s = syllables(it["text"])
        if out and len(it["text"]) == 1 and it["text"] in SMALL_KANA:
            out[-1]["text"] += it["text"]
            continue
        for k, x in enumerate(s):
            out.append({"text": x, "t": it["t"] + (it["end"] - it["t"]) * k / len(s), "end": it["t"] + (it["end"] - it["t"]) * (k + 1) / len(s), "line": it["line"],
                        "syllabic": "single" if len(s) == 1 else "begin" if k == 0 else "end" if k == len(s) - 1 else "middle", "guess": bool(it.get("guess"))})
    return out, {"words": len(items), "tokens_matched": round(hit / max(len(flat), 1), 3), "interpolated": sum(bool(i.get("guess")) for i in items), "dropped": sum(bool(i.get("drop")) for i in items)}


def attach_lyrics(notes: list[dict], syl: list[dict], grid: nt.Grid, step: int, unwarp=lambda b: b) -> tuple[list[dict], dict]:
    """单调对齐：每个音节最多配一个音符，起点越近越好；一字多音的后几个音用连线和延长线；一个音里挤了两个字就把音断开。"""
    ns = sorted((dict(n) for n in notes), key=lambda n: n["q0"])
    N, M = len(ns), len(syl)
    if not N or not M:
        return ns, {"syllables": M, "matched": 0, "match_rate": 0.0}
    INF = 1e9
    cost = [[INF] * (N + 1) for _ in range(M + 1)]
    back = [[0] * (N + 1) for _ in range(M + 1)]
    cost[0][0] = 0.0
    for i in range(M + 1):
        for j in range(N + 1):
            c = cost[i][j]
            if c >= INF:
                continue
            if j < N and c + SKIP_NOTE < cost[i][j + 1]:
                cost[i][j + 1], back[i][j + 1] = c + SKIP_NOTE, 2
            if i < M and c + SKIP_SYL < cost[i + 1][j]:
                cost[i + 1][j], back[i + 1][j] = c + SKIP_SYL, 1
            if i < M and j < N:
                d = abs(syl[i]["t"] - ns[j]["on"])
                if d <= MATCH_S and c + d < cost[i + 1][j + 1]:
                    cost[i + 1][j + 1], back[i + 1][j + 1] = c + d, 3
    pair: dict[int, int] = {}
    i, j = M, N
    while i or j:
        k = back[i][j]
        if k == 3:
            i, j = i - 1, j - 1
            pair[i] = j
        elif k == 1:
            i -= 1
        else:
            j -= 1
    for i, j in pair.items():
        ns[j]["syl"] = i
    direct = len(pair)
    diffs = [abs(syl[i]["t"] - ns[j]["on"]) for i, j in pair.items()]
    # 没配上的字：它落在哪个音里，就在最近的格子上把那个音断开
    split = 0
    lost = []
    for i in range(M):
        if i in pair:
            continue
        q = int(round(float(unwarp(grid.beat(syl[i]["t"]))) * PPQ / step)) * step
        prev = max((n["syl"] for n in ns if n.get("syl", -1) >= 0 and n["syl"] < i), default=-1)
        host = next((n for n in ns if n["q0"] < q < n["q1"] and n.get("syl", prev) <= i), None)
        if host is None:  # 起点估得太早也算：上一个字的音够长就从中间断
            host = next((n for n in ns if n.get("syl") == i - 1 and n["q1"] - n["q0"] >= 2 * step), None)
            q = host["q0"] + max(step, ((host["q1"] - host["q0"]) // (2 * step)) * step) if host else q
        after = min((n["q0"] for n in ns if n.get("syl", -1) > i), default=10 ** 9)
        if host is None or q >= after or not host["q0"] < q < host["q1"]:
            lost.append(i)
            continue
        new = {**host, "q0": q, "on": float(syl[i]["t"]), "syl": i}
        host["q1"] = q
        ns.append(new)
        ns.sort(key=lambda n: n["q0"])
        split += 1
    # 还剩下的字：并到前一个字下面，歌词不丢
    for i in lost:
        host = max((n for n in ns if n.get("syl", 10 ** 9) < i), key=lambda n: n["syl"], default=None)
        if host is not None:
            host.setdefault("extra", []).append(i)
    # 写成符号上的歌词；后面紧挨着的没字的音 = 一字多音
    bare = melisma = 0
    lead = None
    for k, n in enumerate(ns):
        if "syl" in n:
            s = syl[n["syl"]]
            more = [syl[x] for x in n.get("extra", [])]
            txt = s["text"]
            for x in more:
                txt += ("" if x["syllabic"] in ("middle", "end") else " ") + x["text"]
            head, tail = s["syllabic"] in ("middle", "end"), (more or [s])[-1]["syllabic"] in ("begin", "middle")
            n["lyric"] = {"text": txt, "syllabic": {(0, 0): "single", (0, 1): "begin", (1, 0): "end", (1, 1): "middle"}[(int(head), int(tail))], "extend": False}
            lead = n
        elif lead is not None and n["q0"] - ns[k - 1]["q1"] <= 0:
            lead["lyric"]["extend"] = True
            lead["slur"] = "start"
            n["melisma"] = True
            melisma += 1
            if k + 1 == len(ns) or "syl" in ns[k + 1] or ns[k + 1]["q0"] > n["q1"]:
                n["slur"] = "stop"
        else:
            lead = None
            bare += 1
    return ns, {"syllables": M, "matched": direct, "split_notes": split, "unmatched": len(lost), "match_rate": round((direct + split) / M, 3), "direct_rate": round(direct / M, 3),
                "median_gap_ms": round(1000 * statistics.median(diffs), 0) if diffs else None, "melisma_notes": melisma, "notes_without_lyric": bare,
                "unmatched_at": [{"text": syl[i]["text"], "t": round(syl[i]["t"], 2)} for i in lost[:12]]}


# ================================================================== MusicXML
def _el(parent, tag, content=None, /, **attr):
    e = ET.SubElement(parent, tag, {k.replace("_", "-"): str(v) for k, v in attr.items()})
    if content is not None:
        e.text = str(content)
    return e


def _pitch(parent, pitch: int, fifths: int):
    st, al, oc = spell(pitch, fifths)
    p = _el(parent, "pitch")
    _el(p, "step", st)
    if al:
        _el(p, "alter", al)
    _el(p, "octave", oc)


def _harmony(meas, h: dict, offset: int):
    e = _el(meas, "harmony")
    root = _el(e, "root")
    if h["quality"] == "N":
        _el(root, "root-step", "C", text="")
        _el(e, "kind", "none", text="N.C.")
    else:
        _el(root, "root-step", h["root"][0])
        if len(h["root"]) > 1:
            _el(root, "root-alter", h["root"].count("#") - h["root"].count("b"))
        k, txt = KINDS[h["quality"]]
        _el(e, "kind", k, text=txt)
    if offset:
        _el(e, "offset", offset)


def musicxml(title: str, parts: list[dict], bars: list[dict], bpb: int, key: dict, bpm: float, harmony: list[dict], marks: list[dict], swing: str | None, scale_mm: float = 7.0, subtitle: str = "") -> bytes:
    """parts: [{name, abbr, program, drums, staves: [{clef, events, tab}]}]。音高写实际发声的高度。harmony、段落标记、速度写在第一个声部上。"""
    bar = bpb * PPQ
    fifths = key.get("fifths") or 0
    root = ET.Element("score-partwise", version="4.0")
    w = _el(root, "work")
    _el(w, "work-title", title)
    ident = _el(root, "identification")
    _el(ident, "creator", subtitle or "自动转写草稿", type="composer")
    _el(ident, "rights", COPYRIGHT)
    enc = _el(ident, "encoding")
    _el(enc, "software", f"suno-producer score_build {VERSION}")
    _el(enc, "encoding-date", now_iso()[:10])
    _el(enc, "supports", element="beam", type="yes")
    d = _el(root, "defaults")
    sc = _el(d, "scaling")
    _el(sc, "millimeters", scale_mm)
    _el(sc, "tenths", 40)
    pg = _el(d, "page-layout")
    _el(pg, "page-height", round(297 / scale_mm * 40))
    _el(pg, "page-width", round(210 / scale_mm * 40))
    mg = _el(pg, "page-margins", type="both")
    for side in ("left-margin", "right-margin", "top-margin", "bottom-margin"):
        _el(mg, side, round(12 / scale_mm * 40))
    pl = _el(root, "part-list")
    chan = 0
    for i, p in enumerate(parts, 1):
        s = _el(pl, "score-part", id=f"P{i}")
        _el(s, "part-name", p["name"])
        _el(s, "part-abbreviation", p.get("abbr") or p["name"])
        if p["drums"]:
            used = sorted({n["pitch"] for st in p["staves"] for e in st["events"] for n in e["notes"]})
            for q in used:
                _el(_el(s, "score-instrument", id=f"P{i}-I{q}"), "instrument-name", DRUM_MAP.get(q, ("", 0, None, f"打击乐 {q}"))[3])
            for q in used:
                mi = _el(s, "midi-instrument", id=f"P{i}-I{q}")
                _el(mi, "midi-channel", 10)
                _el(mi, "midi-program", 1)
                _el(mi, "midi-unpitched", q + 1)
        else:
            _el(_el(s, "score-instrument", id=f"P{i}-I1"), "instrument-name", p["name"])
            mi = _el(s, "midi-instrument", id=f"P{i}-I1")
            chan += 1 + (chan == 8)
            _el(mi, "midi-channel", min(chan, 16))
            _el(mi, "midi-program", p["program"] + 1)
    last_bar = len(bars) - 1
    for i, p in enumerate(parts, 1):
        pe = _el(root, "part", id=f"P{i}")
        rows = [lay(st["events"], bars, bar) for st in p["staves"]]
        multi = len(rows) > 1
        for bi, b in enumerate(bars):
            m = _el(pe, "measure", number=b["no"], **({"implicit": "yes"} if b["implicit"] else {}))
            if bi == 0:
                at = _el(m, "attributes")
                _el(at, "divisions", DIV)
                if not p["drums"]:
                    k = _el(at, "key")
                    _el(k, "fifths", fifths)
                    if key.get("mode"):
                        _el(k, "mode", key["mode"])
                t = _el(at, "time")
                _el(t, "beats", bpb)
                _el(t, "beat-type", 4)
                if multi:
                    _el(at, "staves", len(rows))
                for si, st in enumerate(p["staves"], 1):
                    c = _el(at, "clef", **({"number": si} if multi else {}))
                    sign, line, oc = st["clef"]
                    _el(c, "sign", sign)
                    if line:
                        _el(c, "line", line)
                    if oc:
                        _el(c, "clef-octave-change", oc)
                for si, st in enumerate(p["staves"], 1):
                    if st.get("tab"):
                        sd = _el(at, "staff-details", number=si)
                        _el(sd, "staff-lines", 6)
                        for li, tun in enumerate(reversed(GUITAR), 1):
                            stp, al, oct_ = spell(tun, 0)
                            tn = _el(sd, "staff-tuning", line=li)
                            _el(tn, "tuning-step", stp)
                            _el(tn, "tuning-octave", oct_)
            if i == 1:
                if bi == 0:
                    di = _el(m, "direction", placement="above")
                    mt = _el(_el(di, "direction-type"), "metronome")
                    _el(mt, "beat-unit", "quarter")
                    _el(mt, "per-minute", round(bpm))
                    if swing:
                        _el(_el(di, "direction-type"), "words", swing)
                    _el(di, "sound", tempo=round(bpm, 2))
                for mk in marks:
                    if mk["bar"] == b["no"] or (bi == 0 and mk["bar"] < b["no"]):
                        di = _el(m, "direction", placement="above")
                        _el(_el(di, "direction-type"), "rehearsal", mk["name"])
            here = [h for h in harmony if b["t0"] <= h["t"] < b["t0"] + b["len"]] if i == 1 else []
            for si, (st, row) in enumerate(zip(p["staves"], rows), 1):
                if si > 1:
                    bk = _el(m, "backup")
                    _el(bk, "duration", b["len"] // TICK)
                voice = (si - 1) * 4 + 1
                for q in row[bi]:
                    pos = b["t0"] + (0 if q.get("whole") else q["p"] - b["skip"])
                    if si == 1:
                        while here and here[0]["t"] < pos + q["d"]:
                            h = here.pop(0)
                            _harmony(m, h, max(0, h["t"] - pos) // TICK)
                    ev = q["ev"]
                    for ci, n in enumerate(ev["notes"] if ev else [None]):
                        e = _el(m, "note")
                        if ci:
                            _el(e, "chord")
                        if n is None:
                            _el(e, "rest", **({"measure": "yes"} if q.get("whole") else {}))
                        elif p["drums"]:
                            dm = DRUM_MAP.get(n["pitch"], ("E", 4, None, ""))
                            u = _el(e, "unpitched")
                            _el(u, "display-step", dm[0])
                            _el(u, "display-octave", dm[1])
                        else:
                            _pitch(e, n["pitch"], fifths)
                        _el(e, "duration", q["d"] // TICK)
                        if n is not None and not p["drums"]:
                            if q["tie_stop"]:
                                _el(e, "tie", type="stop")
                            if q["tie_start"]:
                                _el(e, "tie", type="start")
                        if n is not None and p["drums"]:
                            _el(e, "instrument", id=f"P{i}-I{n['pitch']}")
                        _el(e, "voice", voice)
                        if q["type"]:
                            _el(e, "type", q["type"])
                        for _ in range(q["dots"]):
                            _el(e, "dot")
                        if q["trip"]:
                            tm = _el(e, "time-modification")
                            _el(tm, "actual-notes", 3)
                            _el(tm, "normal-notes", 2)
                            _el(tm, "normal-type", "eighth")
                        if n is not None and p["drums"]:
                            _el(e, "stem", "up")
                            if dm[2]:
                                _el(e, "notehead", dm[2])
                        if multi:
                            _el(e, "staff", si)
                        if n is not None and not st.get("tab"):
                            for lv, v in q.get("beams", []) if ci == 0 else []:
                                _el(e, "beam", v, number=lv)
                        nota = []
                        if n is not None and not p["drums"]:
                            nota += [("tied", {"type": "stop"})] * bool(q["tie_stop"]) + [("tied", {"type": "start"})] * bool(q["tie_start"])
                            if ci == 0 and ev.get("slur") == "start" and q["first"]:
                                nota.append(("slur", {"type": "start", "number": "1"}))
                            if ci == 0 and ev.get("slur") == "stop" and not q["tie_start"]:
                                nota.append(("slur", {"type": "stop", "number": "1"}))
                        if ci == 0 and not st.get("tab"):
                            nota += [("tuplet", {"type": "start", "bracket": "yes"})] * bool(q.get("tup")) + [("tuplet", {"type": "stop"})] * bool(q.get("tup_end"))
                        if nota or (n is not None and st.get("tab")):
                            ne = _el(e, "notations")
                            for tag, at_ in nota:
                                _el(ne, tag, **at_)
                            if n is not None and st.get("tab"):
                                te = _el(ne, "technical")
                                _el(te, "string", n["string"])
                                _el(te, "fret", n["fret"])
                        ly = ev.get("lyric") if ev and ci == 0 and q.get("first") else None
                        if ly:
                            le = _el(e, "lyric", number=1)
                            _el(le, "syllabic", ly["syllabic"])
                            _el(le, "text", ly["text"])
                            if ly["extend"]:
                                _el(le, "extend")
            if bi == last_bar:
                _el(_el(m, "barline", location="right"), "bar-style", "light-heavy")
    ET.indent(root, " ")
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">\n' + ET.tostring(root, encoding="utf-8")


def check_musicxml(data: bytes) -> dict:
    """自检：重新解析，逐小节、逐声部把时值加起来，和拍号（弱起小节和它自己的长度）比；再查连音线成对、小节里的符号时值和 type 对得上。"""
    root = ET.fromstring(data)
    bad: list[str] = []
    n_meas = n_note = 0
    typ = {"whole": 96, "half": 48, "quarter": 24, "eighth": 12, "16th": 6, "32nd": 3}
    for part in root.findall("part"):
        div, beats = DIV, 4
        ties: dict[tuple, int] = {}
        for m in part.findall("measure"):
            n_meas += 1
            a = m.find("attributes")
            if a is not None and a.find("divisions") is not None:
                div = int(a.find("divisions").text)
            if a is not None and a.find("time") is not None:
                beats = int(a.find("time/beats").text) * 4 // int(a.find("time/beat-type").text)
            want = beats * div
            total: dict[str, int] = {}
            pos = longest = 0
            for e in m:
                if e.tag == "backup":
                    pos -= int(e.find("duration").text)
                elif e.tag == "note":
                    n_note += 1
                    dur = int(e.find("duration").text)
                    v = e.find("voice").text
                    if e.find("type") is not None:
                        x = typ[e.find("type").text]
                        x = x * 3 // 2 if e.find("dot") is not None else x
                        x = x * 2 // 3 if e.find("time-modification") is not None else x
                        if x != dur:
                            bad.append(f"{part.get('id')} 第 {m.get('number')} 小节：{e.find('type').text} 写成了 {dur} 份")
                    if e.find("chord") is None:
                        total[v] = total.get(v, 0) + dur
                        pos += dur
                        longest = max(longest, pos)
                    p = e.find("pitch")
                    if p is not None:
                        k = (v, p.findtext("step"), p.findtext("alter"), p.findtext("octave"))
                        kinds = [t.get("type") for t in e.findall("tie")]
                        if "stop" in kinds:
                            if not ties.pop(k, 0):
                                bad.append(f"{part.get('id')} 第 {m.get('number')} 小节：连音线没有开头")
                        if "start" in kinds:
                            ties[k] = 1
            if m.get("implicit") == "yes":
                want = longest
                if not 0 < longest < beats * div:
                    bad.append(f"{part.get('id')} 弱起小节长度不对: {longest}")
            for v, t in total.items():
                if t != want:
                    bad.append(f"{part.get('id')} 第 {m.get('number')} 小节声部 {v}：{t / div:g} 拍，应是 {want / div:g} 拍")
        if ties:
            bad.append(f"{part.get('id')}：{len(ties)} 条连音线没有结尾")
    return {"measures": n_meas, "notes": n_note, "problems": bad}


# ================================================================== 吉他六线谱
def fingering(pitches: list[int], prev: float) -> list[tuple[int, int]] | None:
    """高音到低音，各占一根弦（1 弦最细），按着的品位跨度不超过 4 品。返回 [(弦, 品)]，排不下返回 None。"""
    best = [1e9, None]

    def go(i, s, acc):
        if i == len(pitches):
            fr = [f for _, f in acc if f]
            span = max(fr) - min(fr) if fr else 0
            if span > 4:
                return
            c = span + 0.4 * sum(fr) / max(len(fr), 1) + (0.5 * abs(sum(fr) / len(fr) - prev) if fr else 0)
            if c < best[0]:
                best[:] = [c, list(acc)]
            return
        for k in range(s, 6):
            f = pitches[i] - GUITAR[k]
            if 0 <= f <= 17:
                go(i + 1, k + 1, [*acc, (k + 1, f)])

    go(0, 0, [])
    return best[1]


def tab_events(events: list[dict]) -> tuple[list[dict], int]:
    """给每个和弦配弦和品。排不下的去掉力度最小的音再试。返回 (事件, 去掉了几个音)。"""
    out, prev, dropped = [], 3.0, 0
    for e in events:
        ns = sorted(e["notes"], key=lambda n: -n["pitch"])
        while ns:
            f = fingering([n["pitch"] for n in ns], prev) if len(ns) <= 6 else None
            if f:
                break
            ns.remove(min(ns, key=lambda n: n["vel"]))
            dropped += 1
        if not ns:
            continue
        fr = [x for _, x in f if x]
        prev = sum(fr) / len(fr) if fr else prev
        out.append({**e, "notes": [{**n, "string": s, "fret": q} for n, (s, q) in sorted(zip(ns, f), key=lambda z: z[0]["pitch"])]})
    return out, dropped


# ================================================================== 简谱
def jianpu(title: str, events: list[dict], bpb: int, key: dict, bpm: float, harmony: list[dict], marks: list[dict], last: int) -> tuple[str, dict]:
    """jianpu-ly（Apache-2.0，Silas S. Brown）的输入文本。小调用 6= 记，数字按关系大调走。"""
    bar = bpb * PPQ
    first = min([e["t0"] for e in events] + [0])
    bars = make_bars(first, last, bar, full_pickup=True)
    fifths = key.get("fifths") or 0
    do = (fifths * 7) % 12
    ps = sorted(n["pitch"] for e in events for n in e["notes"])
    med = ps[len(ps) // 2] if ps else 60
    base = do + 12 * round((med - 4 - do) / 12)  # 让中间那个音落在不加点的一组里
    letters = "CDEFGAB"
    ds, da, _ = spell(do + 60, fifths)

    def figure(p):
        st, al, oc = spell(p, fifths)
        deg = (letters.index(st) - letters.index(ds)) % 7
        nat = do + [0, 2, 4, 5, 7, 9, 11][deg]
        acc = (p - nat + 6) % 12 - 6
        o = (p - acc - nat - (base - do)) // 12
        return ("#" * acc if acc > 0 else "b" * -acc) + str(deg + 1) + ("'" * o if o > 0 else "," * -o)

    pre = {"16th": "s", "eighth": "q", "32nd": "d"}
    rows, words = [], []
    dots = 0
    for b, items in zip(bars, lay(events, bars, bar)):
        mark = " ".join(m["name"] for m in marks if m["bar"] == b["no"] or (b is bars[0] and m["bar"] < b["no"]))
        toks: list[str] = []
        tagged = False

        def tag():
            nonlocal tagged
            if mark and not tagged:
                toks.append(f'^"{mark}"')
                tagged = True

        for q in items:
            if q.get("whole"):
                for k in range(bpb):
                    toks.append("0")
                    tag()
                continue
            ev = q["ev"]
            if q.get("tup"):
                toks.append("3[")
            f = "0" if ev is None else figure(ev["notes"][-1]["pitch"])
            if ev is None and q["type"] in ("half", "whole"):
                for k in range(q["d"] // PPQ):
                    toks.append("0")
                    tag()
            else:
                beats = {"half": 2 + q["dots"], "whole": 4}.get(q["type"])
                toks.append(f if beats else pre.get(q["type"], "") + f + "." * q["dots"])
                tag()
                toks += ["-"] * ((beats or 1) - 1)
            if ev is not None:
                if q["tie_start"]:
                    toks.append("~")
                if q["first"]:
                    if ev.get("slur") == "start":
                        toks.append("(")
                    if not ev.get("melisma"):
                        words.append((ev.get("lyric") or {"text": "_", "syllabic": "single"}))
                if ev.get("slur") == "stop" and not q["tie_start"]:
                    toks.append(")")
                dots += f.count("'") + f.count(",")
            if q.get("tup_end"):
                toks.append("]")
        rows.append(" ".join(toks))
    ly = {"C": "c", "D": "d", "E": "e", "F": "f", "G": "g", "A": "a", "B": "b"}
    ch, t, end = [], bars[0]["t0"], bars[-1]["t0"] + bar
    hs = [h for h in harmony if h["t"] < end]
    if not hs or hs[0]["t"] > t:
        hs = [{"t": t, "quality": "N"}, *hs]
    for h, nx in zip(hs, [*[x["t"] for x in hs[1:]], end]):
        n = (nx - max(h["t"], t)) // PPQ
        if n > 0:
            ch.append(f"r4*{n}" if h["quality"] == "N" else f"{ly[h['root'][0]]}{'es' * h['root'].count('b') + 'is' * h['root'].count('#')}4*{n}{LY_KIND[h['quality']]}")
    tonic = key.get("tonic") or "C"
    head = [f"title={title}", "subtitle=自动转写草稿", f"{'6' if key.get('mode') == 'minor' else '1'}={tonic}", f"{bpb}/4", f"4={round(bpm)}", "chords=" + " ".join(ch)]
    lyr = []
    for w in words:
        s = re.sub(r"\s+", "‿", w["text"]).strip('"') or "_"
        lyr.append(s + ("-" if w["syllabic"] in ("begin", "middle") else ""))
    tail = ["L: " + " ".join(lyr)] if any(x != "_" for x in lyr) else []
    return "\n".join([*head, "", *rows, *tail]) + "\n", {"bars": len(rows), "base_octave_do": base, "dots": dots}


def check_jianpu(text: str, bpb: int) -> list[str]:
    """每行一小节，把时值加起来和拍号比。"""
    bad = []
    rows = [r for r in text.splitlines() if re.match(r"^(?:3\[|[#b]*[0-7]|[qsd][#b]*[0-7])", r) and "=" not in r and not re.match(r"^\d+/\d+$", r)]
    for i, r in enumerate(rows, 1):
        r = re.sub(r'\^"[^"]*"', "", r)
        tot, trip = 0.0, False
        for t in r.split():
            if t == "3[":
                trip = True
            elif t == "]":
                trip = False
            elif t == "-":
                tot += 1
            elif t in ("~", "(", ")"):
                continue
            else:
                m = re.fullmatch(r"([qsd]?)[#b]*[0-7][',]*(\.?)", t)
                if not m:
                    bad.append(f"第 {i} 小节有不认识的记号 {t}")
                    continue
                v = {"": 1.0, "q": 0.5, "s": 0.25, "d": 0.125}[m.group(1)] * (1.5 if m.group(2) else 1.0)
                tot += v * (2 / 3 if trip else 1.0)
        if abs(tot - bpb) > 1e-6:
            bad.append(f"第 {i} 小节 {tot:g} 拍，应是 {bpb} 拍")
    return bad


# ================================================================== 和弦谱文本
def chord_chart(title: str, chords: dict, bars: int, marks: list[dict], bpb: int, roman: bool = False) -> str:
    """四小节一行；斜线 = 这一拍还是前一个和弦。"""
    key = chords["key"]
    at: dict[int, str] = {}
    for s in chords["segments"]:
        t = (s["bar"] - 1) * bpb + s["beat_in_bar"] - 1
        at[t] = "N.C." if s["chord"] == "N" else (s.get("roman") or "?") if roman else s["chord"]
    cur = next((v for k, v in sorted(at.items(), reverse=True) if k <= 0), "N.C.")
    cells = []
    for b in range(bars):
        c = []
        for k in range(bpb):
            v = at.get(b * bpb + k)
            c.append(v if v and (v != cur or k == 0 or (b == 0 and k == 0)) else cur if k == 0 else "/")
            cur = v or cur
        cells.append(c[0] if all(x == "/" for x in c[1:]) else " ".join(c))
    L = [f"{title}  和弦谱（{'级数' if roman else '字母'}）", f"调 {key.get('name')}  拍号 {chords['meter']}  速度 {chords['bpm']}", chords.get("hint", "和弦是自动识别的，当草稿用"), COPYRIGHT, ""]
    start = {m["bar"]: m["name"] for m in marks}
    if 1 not in start:
        start[1] = "开头" if marks else ""
    edges = sorted(k for k in start if k <= bars) + [bars + 1]
    w = max(6, max(len(c) for c in cells))
    for a, b in zip(edges[:-1], edges[1:]):
        if start[a]:
            L.append(f"[{start[a]}]")
        for r in range(a, b, 4):
            row = cells[r - 1:min(r + 3, b - 1)]
            L.append(f"{r:>3} | " + " | ".join(c.ljust(w) for c in row) + " |")
        L.append("")
    return "\n".join(L)


# ================================================================== 导出 PDF
def export(xml: Path, dst: Path, timeout: float = 240) -> None:
    """MuseScore 4 命令行。它出错时也可能返回 0，所以看文件有没有写出来；路径换成临时的英文路径。"""
    import studio_tools

    ms = studio_tools.tool("musescore")
    with tempfile.TemporaryDirectory(prefix="sp-score-") as td:
        src, out = Path(td) / "in.musicxml", Path(td) / f"out{dst.suffix}"
        shutil.copyfile(xml, src)
        try:
            style = Path(td) / "s.mss"
            style.write_text(MSCORE_STYLE, encoding="utf-8")
            studio_tools.run_external([ms, *(["-r", 120] if dst.suffix == ".png" else []), "-S", style, "-o", out, src], Path(td) / "ms.log", timeout=timeout)
        except RuntimeError as e:
            if not list(Path(td).glob(f"out*{dst.suffix}")):
                raise RuntimeError(f"MuseScore 没导出 {dst.name}: {str(e)[-300:]}") from e
        made = sorted(Path(td).glob(f"out*{dst.suffix}"))
        if not made or made[0].stat().st_size < 500:
            raise RuntimeError(f"MuseScore 没写出 {dst.name}")
        for f in made:
            shutil.copyfile(f, dst if len(made) == 1 or dst.suffix == ".pdf" else dst.with_name(dst.stem + f.stem[3:] + dst.suffix))


def export_jianpu(txt: Path, dst: Path, png: bool = False) -> None:
    import studio_tools

    py, lily = studio_tools.tool("notes_python"), Path(studio_tools.tool("lilypond"))
    with tempfile.TemporaryDirectory(prefix="sp-jianpu-") as td:
        t = Path(td)
        shutil.copyfile(txt, t / "in.txt")
        write_json(t / "job.json", {"task": "jianpu", "text": str(t / "in.txt"), "out": str(t / "out.ly")})
        env = {**os.environ, "PATH": str(lily.parent) + os.pathsep + os.environ.get("PATH", "")}  # jianpu-ly 按 PATH 上的 LilyPond 版本写法
        studio_tools.run_external([py, "-I", Path(_HERE) / "notes_worker.py", t / "job.json"], t / "jp.log", timeout=120, env=env)
        shutil.copyfile(t / "out.ly", dst.with_suffix(".ly"))
        studio_tools.run_external([lily, "-dno-point-and-click", "--pdf", *(["--png", "-dresolution=110"] if png else []), "-o", t / "out", t / "out.ly"], t / "lily.log", timeout=300, cwd=t, env=env)
        if not (t / "out.pdf").is_file():
            raise RuntimeError("LilyPond 没写出 PDF")
        shutil.copyfile(t / "out.pdf", dst)
        for f in t.glob("out*.png") if png else []:
            shutil.copyfile(f, dst.with_name(dst.stem + f.stem[3:] + ".png"))


# ================================================================== 主流程
def load(src: str) -> tuple[Path, dict, dict, dict, dict]:
    p = Path(src)
    if not (p / "notes.json").is_file():
        try:
            proj = p if (p / "project.json").is_file() else resolve_project(src)
        except SystemExit as e:
            raise ScoreError(str(e)) from e
        p = proj / "10_transcription"
    if not (p / "notes.json").is_file():
        raise ScoreError(f"没有 {p / 'notes.json'}，先跑 sp.py notes")
    d = [read_json(p / f, None) for f in ("notes.json", "beats.json", "chords.json", "notes-report.json")]
    if any(x is None for x in d[:3]):
        raise ScoreError(f"{p} 里缺 beats.json 或 chords.json，重跑 sp.py notes")
    return p, d[0], d[1], d[2], d[3] or {}


def find_lyrics(a, notes: dict) -> tuple[list[dict] | None, list[dict] | None, dict]:
    """返回 (歌词行, 逐字时间 segments, 来源)。"""
    from deliver import lyric_lines, project_lyrics, read_timing

    src = {"lyrics": None, "words": None}
    lines = None
    if a.lyrics:
        f = Path(a.lyrics)
        if not f.is_file():
            raise ScoreError(f"找不到歌词文件: {f}")
        lines, src["lyrics"] = lyric_lines(f.read_text(encoding="utf-8-sig")), str(f)
    elif notes.get("project") and Path(notes["project"]).is_dir():
        lines, f = project_lyrics(Path(notes["project"]))
        src["lyrics"] = str(f) if f else None
    w = a.words or notes.get("words_file")
    if a.words and not Path(w).is_file():
        raise ScoreError(f"找不到时间文件: {w}")
    seg = None
    if w and Path(w).is_file():
        try:
            seg = read_timing(Path(w))[0]
            src["words"] = str(w)
        except ValueError as e:
            raise ScoreError(str(e)) from e
    return lines or None, seg, src


def build(a) -> tuple[dict, int]:
    folder, notes, beats, chords, nrep = load(a.source)
    out = Path(a.out) if a.out else folder / "score_sheets"
    out.mkdir(parents=True, exist_ok=True)
    want = [x.strip() for x in a.parts.split(",") if x.strip()] if a.parts else list(PARTS)
    bad = [x for x in want if x not in PARTS]
    if bad:
        raise ScoreError(f"--parts 里不认识 {', '.join(bad)}（可用: {', '.join(PARTS)}）")
    tracks = {r: [n for n in ns if not n.get("score_skip")] for r, ns in notes["tracks"].items()}
    tracks = {r: ns for r, ns in tracks.items() if ns}
    bpb, key, bpm = int(notes["beats_per_bar"]), notes["key"], float(notes["bpm"])
    bar = bpb * PPQ
    grid = nt.Grid(beats["grid_anchors"]["beats"], beats["grid_anchors"]["times"])
    proj = Path(notes["project"]) if notes.get("project") else None
    title = a.title or ((read_json(proj / "project.json", {}) or {}).get("title") or (read_json(proj / "project.json", {}) or {}).get("name") or proj.name if proj else folder.name.removesuffix("_notes"))
    hint = {r: bool((nrep.get("tracks") or {}).get(r, {}).get("hint_only")) for r in tracks}
    warn: list[str] = []
    stat: dict[str, dict] = {}
    harmony = [{"t": max(((s["bar"] - 1) * bpb + s["beat_in_bar"] - 1) * PPQ, -bar), "root": s["root"], "quality": s["quality"]} for s in chords["segments"]]
    song_end = max([math.ceil(max(n["q1"] for n in ns) / bar) for ns in tracks.values()] + [chords["bar_starts"][-1]["bar"] if chords["bar_starts"] else 1]) * bar
    marks = [{"name": s["name"], "bar": s["bar"]} for s in notes.get("sections") or []]
    feel = notes["feel"]
    swing = "Swing" if any(v.startswith("swing") for v in feel.values()) else None

    # 主唱和歌词
    lyr: dict = {}
    if "lead_vocals" in tracks and set(want) & {"lead", "jianpu", "full"}:
        lines, seg, src = find_lyrics(a, notes)
        if seg:
            fl = feel["lead_vocals"]
            syl, info = timed_syllables(lines, seg)
            tracks["lead_vocals"], lyr = attach_lyrics(tracks["lead_vocals"], syl, grid, PPQ // (3 if fl == "triplet" else 4), lambda b: nt.warp(b, fl, notes.get("swing_ratio")))
            lyr = {**src, **info, **lyr}
            if lyr["match_rate"] < 0.8:
                warn.append(f"只有 {lyr['match_rate']:.0%} 的字对上了音符，歌词位置要人工核对")
        else:
            warn.append("没有逐字时间，谱上不写歌词；先跑 sp.py transcribe，或用 --words 给 Suno 对齐结果")

    def mono_events(ns):
        ev = []
        for n in sorted(ns, key=lambda n: n["q0"]):
            if ev and ev[-1]["t1"] > n["q0"]:
                ev[-1]["t1"] = n["q0"]
            ev.append({"t0": n["q0"], "t1": max(n["q1"], n["q0"] + 60), "notes": [n], **{k: n[k] for k in ("lyric", "slur", "melisma") if k in n}})
        return [e for e in ev if e["t1"] > e["t0"]]

    def wide(ns) -> bool:
        q = sorted(n["pitch"] for n in ns)
        return q[int(0.95 * (len(q) - 1))] - q[int(0.05 * (len(q) - 1))] > WIDE_RANGE

    def part(role: str, tab: bool = False) -> dict:
        spec, ns = nt.ROLES[role], tracks[role]
        name = spec["label"] + ("（提示）" if hint[role] else "")
        p = {"name": name, "abbr": spec["label"], "program": spec["program"], "drums": spec["kind"] == "drums"}
        st = stat.setdefault(role, {"notes": len(ns)})
        if p["drums"]:
            p["staves"] = [{"clef": ("percussion", None, 0), "events": drum_events(ns, 120)}]
        elif spec["kind"] == "mono":
            if role == "bass":
                p["staves"] = [{"clef": ("F", 4, -1), "events": mono_events(ns)}]  # 贝斯、吉他用低八度谱号写实际音高，不用移调记号：读谱软件对只移八度的处理不一样
            else:
                low = statistics.median(n["pitch"] for n in ns) < 60
                p["staves"] = [{"clef": ("G", 2, -1 if low else 0), "events": mono_events(ns)}]
        elif role == "keyboard" or role != "guitar" and wide(ns):
            up, c1 = chordify([n for n in ns if n["pitch"] >= SPLIT_AT])
            dn, c2 = chordify([n for n in ns if n["pitch"] < SPLIT_AT])
            st["shortened"] = c1 + c2
            p["staves"] = [{"clef": ("G", 2, 0), "events": up}, {"clef": ("F", 4, 0), "events": dn}]
        elif role == "guitar":
            ev, st["shortened"] = chordify(ns)
            p["staves"] = [{"clef": ("G", 2, -1), "events": ev}]
            if tab:
                te, st["tab_dropped"] = tab_events(ev)
                p["staves"] = [{"clef": ("G", 2, -1), "events": te}, {"clef": ("TAB", 5, 0), "events": te, "tab": True}]
        else:
            ev, st["shortened"] = chordify(ns)
            low = statistics.median(n["pitch"] for n in ns) < 58
            p["staves"] = [{"clef": ("F", 4, 0) if low else ("G", 2, 0), "events": ev}]
        return p

    files: dict[str, Path] = {}
    checks: dict[str, dict] = {}

    def write(name: str, parts: list[dict], scale: float, with_harmony: bool):
        first = min([e["t0"] for p in parts for s in p["staves"] for e in s["events"]] + [0])
        data = musicxml(title, parts, make_bars(first, song_end, bar), bpb, key, bpm, harmony if with_harmony else [], marks, swing, scale, "自动转写草稿")
        (out / f"{name}.musicxml").write_bytes(data)
        files[name] = out / f"{name}.musicxml"
        checks[name] = check_musicxml(data)

    absent = {"lead": "lead_vocals", "jianpu": "lead_vocals", "bass": "bass", "drums": "drums", "keys": "keyboard", "tab": "guitar"}
    skipped = {}
    for w in want:
        role = absent.get(w)
        if role and role not in tracks:
            skipped[w] = f"没有{nt.ROLES[role]['label']}轨"
            continue
        if w == "lead":
            write("lead", [part("lead_vocals")], 6.6, True)
        elif w in ("bass", "drums"):
            write(w, [part(w)], 6.6, w == "bass")
        elif w == "keys":
            write("keys", [part("keyboard")], 6.2, True)
        elif w == "tab":
            write("tab", [part("guitar", tab=True)], 6.2, True)
        elif w == "full":
            write("full", [part(r) for r in nt.ORDER if r in tracks], 4.2, True)
        elif w == "chords":
            for nm, ro in (("chord_chart", False), ("chord_chart_roman", True)):
                (out / f"{nm}.txt").write_text(chord_chart(title, chords, song_end // bar, marks, bpb, ro), encoding="utf-8", newline="\n")
        elif w == "jianpu":
            txt, jp = jianpu(title, mono_events(tracks["lead_vocals"]), bpb, key, bpm, harmony, marks, song_end)
            (out / "jianpu.txt").write_text(txt, encoding="utf-8", newline="\n")
            files["jianpu"] = out / "jianpu.txt"
            checks["jianpu"] = {"measures": jp["bars"], "problems": check_jianpu(txt, bpb)}
    code = 0
    pdf: dict[str, str] = {}
    if a.pdf or a.png:
        import studio_tools

        have = {k: studio_tools.tool(k) for k in ("musescore", "lilypond", "notes_python")}
        miss = set()
        for nm, f in files.items():
            need = ("lilypond", "notes_python") if nm == "jianpu" else ("musescore",)
            if any(not have[k] for k in need):
                miss |= {k for k in need if not have[k]}
                continue
            try:
                if nm == "jianpu":
                    export_jianpu(f, out / "jianpu.pdf", a.png)
                else:
                    if a.pdf:
                        export(f, out / f"{nm}.pdf")
                    if a.png:
                        export(f, out / f"{nm}.png")
                pdf[nm] = f"{nm}.pdf"
            except Exception as e:  # noqa: BLE001
                warn.append(f"{nm} 没导出: {str(e)[-300:]}")
                code = 1
        if miss:
            nm = {"musescore": "MuseScore 4", "lilypond": "LilyPond", "notes_python": "jianpu-ly 的环境（.venv-notes）"}
            warn.append(f"缺 {'、'.join(nm[k] for k in sorted(miss))}，相应的 PDF 没出；MusicXML 和文本照出")
            code = 3
    problems = {k: v["problems"] for k, v in checks.items() if v["problems"]}
    if problems:
        code = 1
        warn += [f"{k}：{len(v)} 处时值或连音线不对，如 {v[0]}" for k, v in problems.items()]
    rep = {"tool": "sp.py score", "version": VERSION, "created": now_iso(), "notice": COPYRIGHT, "title": title, "params": vars(a),
           "inputs": [{"path": str(folder / f), "sha256": sha256_file(folder / f)} for f in ("notes.json", "beats.json", "chords.json")],
           "bars": song_end // bar, "meter": f"{bpb}/4", "key": key.get("name"), "bpm": bpm, "swing": swing, "lyrics": lyr, "parts": stat, "hint_only": [r for r, v in hint.items() if v],
           "checks": {k: {**{x: y for x, y in v.items() if x != "problems"}, "ok": not v["problems"], "problems": v["problems"][:20]} for k, v in checks.items()},
           "skipped": skipped, "pdf": pdf, "warnings": warn, "out": str(out), "outputs": []}
    (out / "score-report.md").write_text(report_md(rep), encoding="utf-8", newline="\n")
    rep["outputs"] = sorted(f.name for f in out.iterdir() if f.is_file() and f.name != "score-report.json") + ["score-report.json"]
    write_json(out / "score-report.json", rep)
    return rep, code


def report_md(r: dict) -> str:
    L = [f"# 扒谱报告（{r['created']}）", "", f"{r['title']}：{r['bars']} 小节，{r['meter']}，{r['key']}，{r['bpm']} BPM。{r['notice']}。", "", "| 谱 | 小节 | 时值自检 | PDF |", "|---|---|---|---|"]
    for k, v in r["checks"].items():
        L.append(f"| {k} | {v['measures']} | {'通过' if v['ok'] else '；'.join(v['problems'][:3])} | {r['pdf'].get(k, '—')} |")
    y = r["lyrics"]
    if y.get("syllables"):
        L += ["", f"歌词：{y['syllables']} 个音节，{y['match_rate']:.0%} 对上音符（直接对上 {y['matched']} 个，断开音符放下 {y['split_notes']} 个，没对上 {y['unmatched']} 个），起点差中位数 {y['median_gap_ms']:.0f} 毫秒；"
              f"一字多音的后续音 {y['melisma_notes']} 个，没有字的音 {y['notes_without_lyric']} 个。"]
    if r["hint_only"]:
        L += ["", "只能当提示的轨（谱上标了“提示”）：" + "、".join(nt.ROLES[x]["label"] for x in r["hint_only"])]
    cut = {k: v["shortened"] for k, v in r["parts"].items() if v.get("shortened")}
    if cut:
        L += ["", "复音轨写成一个声部，后面有新的音就收住，被收短的音：" + "，".join(f"{nt.ROLES[k]['label']} {v}" for k, v in cut.items())]
    if r["skipped"]:
        L += ["", "没出的谱：" + "；".join(f"{k}（{v}）" for k, v in r["skipped"].items())]
    if r["warnings"]:
        L += ["", "提醒：", *[f"- {w}" for w in r["warnings"]]]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py score", description="扒谱：主旋律谱、鼓谱、贝斯谱、和弦谱、简谱、总谱", epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="sp.py notes 的输出目录，或项目名、项目目录")
    ap.add_argument("--parts", help=f"出哪几份，逗号分隔：{', '.join(PARTS)}；默认能出的都出")
    ap.add_argument("--lyrics", help="歌词文本文件")
    ap.add_argument("--words", help="逐字时间：transcript.json 或 Suno 对齐结果")
    ap.add_argument("--title", help="谱上的歌名，默认用项目名")
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--pdf", action="store_true", help="再出 PDF（要 MuseScore 4；简谱要 LilyPond 和 jianpu-ly）")
    ap.add_argument("--png", action="store_true", help="再出 PNG，看排版用")
    ap.add_argument("--json", action="store_true", help="只打印 JSON 报告")
    a = ap.parse_args(argv)
    try:
        rep, code = build(a)
    except ScoreError as e:
        print(f"⛔ {e}")
        return 2
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
        return code
    print("\n".join(report_md(rep).splitlines()[2:]))
    print(f"输出: {rep['out']}")
    return code


if __name__ == "__main__":
    sys.exit(main())
