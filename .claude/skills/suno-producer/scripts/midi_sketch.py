"""和声计划 -> 标准 MIDI（Type 1）+ 预听 WAV（升级设计稿 6.7 硬控制通道 / U13）。

用法:
  sp.py midi <plan.yaml> --out 目录 [--name 文件名] [--no-wav]
  sp.py midi --from-sheet <谱.txt> --out 目录            # lead sheet 文本（| 分小节、|: :| 反复、1 2 房子、% 重复、(DC) (Fine) (Coda)）
  sp.py midi --groove R.kit.xxx [--bars 4] --out 目录    # 只排原子库里一条节奏原子的鼓网格，听型用

产出: <name>.mid（钢琴、贝斯、可选旋律三轨，外加一条指挥轨）、<name>_preview.wav（44.1 kHz / 24-bit，numpy 加法合成，
只用于预听或当作自有音频上传 Cover，不是成品）、<name>_midi-report.json（每段起点、解析后的和弦音）。
MIDI 只用标准库 struct 写，不用 midiutil / mido。用途见 references/producer-playbook.md：MIDI 起歌（Simple 模式，由用户本人上传）、
或渲染 WAV 走 Advanced 模式的 Cover（待测 E7）。

计划格式（YAML，示例见 templates/harmony-plan.yaml）:
  title: 末班车            # 可选，写进 MIDI 轨名
  bpm: 96                  # 全曲速度；段内可用 bpm 覆盖（一段一个速度）
  meter: 4/4               # 拍号 n/d；6/8、12/8 这类复拍子按附点四分音符为一拍
  key: A                   # 主音：C、F#、Bb ...
  mode: minor              # major / minor(aeolian) / dorian / phrygian / lydian / mixolydian / locrian / harmonic_minor / melodic_minor
  sections:
    - name: Verse 1
      bars: 8
      chords: [i, VI, III, VII]      # 每项占一小节；数量不够时循环，多了截掉并警告
      bass: root                     # root（每个和弦一个长音，默认）/ pulse（每拍）/ eighths / fifths（根音五音交替）/ none
    - name: Chorus
      bars: 8
      key: B                         # 本段转调（可只写 key 或 mode）
      chords: ["i VI", "III VII"]    # 一项里用空格分开 = 一小节平分给几个和弦；也可写成列表 [[i, VI], [III, VII]]
      melody: "F#4:1 A4:1 B4:2 r:1 C#5:3"   # 可选：音名+八度:时值（以四分音符为 1），r 为休止
      velocity: 90                   # 可选：本段力度 1–127

编配字段（2026-12-22，都可选；写在顶层 = 全曲默认，写在段里 = 覆盖；不写就和以前的输出一样）:
  voicing: root          # root（默认，根音位置往上叠）/ close / open / drop2 / drop3 / rootless / shell（根三七）/ block（旋律在最上面）
  voice_lead: true       # 相邻和弦选移动最少的排列；写了 root 以外的 voicing 时默认 true
  piano_range: [C3, G5]
  comp: block            # 和弦织体：block / half / quarter / eighth / push / arp-up / arp-updown / alberti / offbeat / charleston / tresillo
  bass: walking          # 另有 octave / octave-bounce / syncopated / tresillo / offbeat / sub808 / late16 / rnb / tumbao / pedal-tonic / pedal-dominant
  approach: auto         # 进下一个根音前的音：none / chromatic / step / dominant / auto（默认）
  drums: backbeat        # 内置型的名字（见 midi_arrange.PATTERNS），或 {from_atom: R.kit.xxx}，或
                         # {rows: {kick: 'x...x...', snare: {hits: 3, steps: 8}}, unit: 16th, swing_pct: 58, offset_ms: {snare: 12}}
  fill: last-bar         # none / last-bar（最后半小节过门）/ stop（最后一拍停）；crash: true 段首一下吊镲
  swing: 58              # 50–75，作用在所有声部；swing_unit: 16（默认）或 8
  humanize: 0.3          # 只写在顶层：0–1，或 {vel: 4, ms: 3}；seed 固定，每次出来一样
  pad: true              # 另加一轨长音铺底；counter: 第二条旋律，写法同 melody
  programs: {piano: 4, bass: 38, melody: 81, pad: 89}   # 只写在顶层，GM 音色号 0–127
  meter: 3/4             # 段内换拍号；bpm_end: 72 段内渐慢或渐快到这个速度
  lyrics: "末 班 车 _"    # 按顺序挂到旋律音上，_ 表示这个音接着唱上一个字

和弦写法:
  罗马数字  I ii iii IV V vi vii°，大写 = 大三和弦、小写 = 小三和弦；° / dim 减，ø 半减七，+ / aug 增；
            后缀 7（大写 = 属七，小写 = 小七）、maj7、6、9、add9、sus2、sus4；V/V 这类副属和弦；/E 指定低音。
            级数按本段的调式取音（D dorian 的 IV = G 大三）；带升降号的级数（bVII、bIII、#iv°）按大调音阶算
            （bVII 永远是主音上方小七度），这样流行乐的级数写法和调式写法都能用。
  和弦名    C、Am、F#m7、Bbmaj7、Gsus4、Ddim、Eaug、C/G、Cadd9 ...
            另有 7no5（意大利增六的音）、7b5（法兰西增六的音）、maj7#11、9#11、11、m11、13、maj13、m13、7b9、7#9、7b13、7alt、69、m69、add11、add2、mmaj9、7sus2、9sus4；
            q4 = 四个音的四度叠置，q4x5 = 五个音的四度叠置，q5 = 五度叠置，cl = 半音音簇，cl3 = 全音加半音音簇，wt = 全音叠置（2026-11-21）
  休止      -、N.C.
"""
from __future__ import annotations

import argparse
import functools
import math
import re
import struct
import sys
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import midi_arrange as ar  # noqa: E402
from common import now_iso, write_json, write_wav  # noqa: E402

PPQ = 480                 # 每四分音符的 tick 数
RENDER_SR = 44100
RENDER_TAIL_S = 1.0       # 预听 WAV 在最后一个小节之后留的尾巴（秒）
PEAK_DBFS = -3.0
CH_PIANO, CH_BASS, CH_MELODY = 0, 1, 2
CH_PAD, CH_COUNTER, CH_DRUMS = 3, 4, 9    # 2026-12-22：铺底、第二旋律、鼓（MIDI 第 10 通道，不发音色号）
PROGRAMS = {CH_PIANO: 0, CH_BASS: 33, CH_MELODY: 73, CH_PAD: 48, CH_COUNTER: 42}  # GM: Acoustic Grand / Fingered Bass / Flute / Strings / Cello
VEL = {CH_PIANO: 72, CH_BASS: 92, CH_MELODY: 96, CH_PAD: 58, CH_COUNTER: 84}
PART_CH = {"piano": CH_PIANO, "bass": CH_BASS, "melody": CH_MELODY, "pad": CH_PAD, "counter": CH_COUNTER}

NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MODES = {
    "major": [0, 2, 4, 5, 7, 9, 11], "ionian": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10], "aeolian": [0, 2, 3, 5, 7, 8, 10],
    "dorian": [0, 2, 3, 5, 7, 9, 10], "phrygian": [0, 1, 3, 5, 7, 8, 10], "lydian": [0, 2, 4, 6, 7, 9, 11], "mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "locrian": [0, 1, 3, 5, 6, 8, 10], "harmonic_minor": [0, 2, 3, 5, 7, 8, 11], "melodic_minor": [0, 2, 3, 5, 7, 9, 11],
}
MODE_TO_MAJOR = {"major": 0, "ionian": 0, "dorian": 2, "phrygian": 4, "lydian": 5, "mixolydian": 7, "minor": 9, "aeolian": 9,
                 "locrian": 11, "harmonic_minor": 9, "melodic_minor": 9}
MINORISH = {"minor", "aeolian", "harmonic_minor", "melodic_minor", "dorian", "phrygian", "locrian"}
SF_OF_MAJOR = {0: 0, 7: 1, 2: 2, 9: 3, 4: 4, 11: 5, 6: 6, 1: -5, 8: -4, 3: -3, 10: -2, 5: -1}
MAJOR = MODES["major"]
ROMAN = ["vii", "vi", "v", "iv", "iii", "ii", "i"]
ROMAN_DEG = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7}
QUAL = {  # 和弦名后缀 -> 音程
    "": [0, 4, 7], "maj": [0, 4, 7], "m": [0, 3, 7], "min": [0, 3, 7], "-": [0, 3, 7], "7": [0, 4, 7, 10], "maj7": [0, 4, 7, 11],
    "M7": [0, 4, 7, 11], "m7": [0, 3, 7, 10], "min7": [0, 3, 7, 10], "mmaj7": [0, 3, 7, 11], "m7b5": [0, 3, 6, 10], "ø": [0, 3, 6, 10],
    "ø7": [0, 3, 6, 10], "dim": [0, 3, 6], "°": [0, 3, 6], "o": [0, 3, 6], "dim7": [0, 3, 6, 9], "°7": [0, 3, 6, 9], "o7": [0, 3, 6, 9],
    "aug": [0, 4, 8], "+": [0, 4, 8], "sus2": [0, 2, 7], "sus4": [0, 5, 7], "sus": [0, 5, 7], "6": [0, 4, 7, 9], "m6": [0, 3, 7, 9],
    "9": [0, 4, 7, 10, 14], "maj9": [0, 4, 7, 11, 14], "m9": [0, 3, 7, 10, 14], "add9": [0, 4, 7, 14], "madd9": [0, 3, 7, 14],
    "5": [0, 7], "7sus4": [0, 5, 7, 10],
    # 2026-11-21 原子化升级 P1b：给和声原子的例子补的后缀（只新增，原有写法不变）
    "maj7#11": [0, 4, 7, 11, 18], "maj9#11": [0, 4, 7, 11, 14, 18], "7#11": [0, 4, 7, 10, 18], "9#11": [0, 4, 7, 10, 14, 18],
    "11": [0, 7, 10, 14, 17], "m11": [0, 3, 7, 10, 14, 17], "13": [0, 4, 7, 10, 14, 21], "maj13": [0, 4, 7, 11, 14, 21],
    "m13": [0, 3, 7, 10, 14, 21], "7b9": [0, 4, 7, 10, 13], "7#9": [0, 4, 7, 10, 15], "7b13": [0, 4, 7, 10, 20],
    "7b9b13": [0, 4, 10, 13, 20], "7alt": [0, 4, 10, 13, 15, 20], "13b9": [0, 4, 10, 13, 21], "7#5": [0, 4, 8, 10],
    "69": [0, 4, 7, 9, 14], "m69": [0, 3, 7, 9, 14], "add11": [0, 4, 7, 17], "madd11": [0, 3, 7, 17], "add2": [0, 2, 4, 7],
    "mmaj9": [0, 3, 7, 11, 14], "maj7#5": [0, 4, 8, 11], "m7#5": [0, 3, 8, 10], "7sus2": [0, 2, 7, 10], "9sus4": [0, 5, 7, 10, 14],
    "7no5": [0, 4, 10], "7b5": [0, 4, 6, 10],
    "q4": [0, 5, 10, 15], "q4x5": [0, 5, 10, 15, 20], "q5": [0, 7, 14, 21], "cl": [0, 1, 2], "cl3": [0, 2, 3, 5], "wt": [0, 2, 4, 6],
}
ROMAN_RE = re.compile(r"^(?P<acc>[b#♭♯]*)(?P<num>VII|VI|IV|V|III|II|I|vii|vi|iv|v|iii|ii|i)(?P<q>°|o|ø|\+|dim|aug)?(?P<ext>.+)?$")
NAME_RE = re.compile(r"^(?P<root>[A-G])(?P<acc>[#b♯♭]?)(?P<q>.*)$")


class PlanError(ValueError):
    pass


# ------------------------------------------------------------------ 音名与和弦
def acc_value(s: str) -> int:
    return sum(1 if c in "#♯" else -1 for c in s)


def parse_pc(name: str) -> int:
    m = re.match(r"^\s*([A-Ga-g])\s*([#b♯♭]*)\s*$", str(name))
    if not m:
        raise PlanError(f"看不懂的主音: {name!r}")
    return (NOTE_PC[m.group(1).upper()] + acc_value(m.group(2))) % 12


def parse_note(tok: str) -> int:
    """'C#4' -> 61（C4 = 60）。"""
    m = re.match(r"^([A-Ga-g])([#b♯♭]*)(-?\d)$", tok)
    if not m:
        raise PlanError(f"看不懂的旋律音: {tok!r}（写成 音名+八度，例如 E4、F#5、Bb3）")
    return 12 * (int(m.group(3)) + 1) + NOTE_PC[m.group(1).upper()] + acc_value(m.group(2))


def _roman_root(acc: str, num: str, tonic: int, mode: str) -> int:
    deg = ROMAN_DEG[num.lower()] - 1
    if acc:
        return (tonic + MAJOR[deg] + acc_value(acc)) % 12  # 带升降号：按大调音阶算
    return (tonic + MODES[mode][deg]) % 12


def _roman_intervals(num: str, q: str | None, ext: str | None) -> list[int]:
    upper = num.isupper()
    if ext and ext not in ("maj7", "M7", "7", "6", "9", "add9", "sus2", "sus4"):   # 2026-12-22：QUAL 里的后缀都能接在级数后面
        iv = None
        if not q and ext not in ("-", "°", "o", "ø", "+", "dim", "aug", "min", "maj") and (ext[0] != "m" or ext.startswith("maj")):
            iv = QUAL.get(ext) if upper else QUAL.get({"maj9": "mmaj9"}.get(ext, "m" + ext)) or (QUAL.get(ext) if "sus" in ext or ext == "5" else None)
        if iv is None:
            raise PlanError(f"级数后缀看不懂: {num}{q or ''}{ext}")
        return list(iv)
    if q in ("°", "o", "dim"):
        base = [0, 3, 6, 9] if ext == "7" else [0, 3, 6]
        return base
    if q == "ø":
        return [0, 3, 6, 10]
    if q in ("+", "aug"):
        return [0, 4, 8] + ([10] if ext == "7" else [])
    third = 4 if upper else 3
    iv = [0, third, 7]
    if ext == "7":
        iv.append(10)
    elif ext in ("maj7", "M7"):
        iv.append(11)
    elif ext == "6":
        iv.append(9)
    elif ext == "9":
        iv += [10, 14]
    elif ext == "add9":
        iv.append(14)
    elif ext == "sus2":
        iv = [0, 2, 7]
    elif ext == "sus4":
        iv = [0, 5, 7]
    return iv


def resolve_chord(sym: str, tonic: int, mode: str) -> dict | None:
    """和弦符号 -> {symbol, root, pcs, intervals, bass}。休止给 None。"""
    s = str(sym).strip()
    if s in ("-", "N.C.", "NC", "n.c.", "rest"):
        return None
    head, slash = (s.split("/", 1) + [None])[:2] if "/" in s else (s, None)
    m = ROMAN_RE.match(head)
    if m:
        root = _roman_root(m.group("acc"), m.group("num"), tonic, mode)
        iv = _roman_intervals(m.group("num"), m.group("q"), m.group("ext"))
        bass = None
        if slash:
            m2 = ROMAN_RE.match(slash)
            if m2:  # 副属和弦：V/V = 以 V 级为主音的 V
                target = _roman_root(m2.group("acc"), m2.group("num"), tonic, mode)
                root = _roman_root(m.group("acc"), m.group("num"), target, "major")
            else:
                bass = parse_pc(slash)
        return {"symbol": s, "root": root, "intervals": iv, "bass": bass}
    m = NAME_RE.match(head)
    if m and m.group("q") in QUAL:
        root = (NOTE_PC[m.group("root")] + acc_value(m.group("acc"))) % 12
        return {"symbol": s, "root": root, "intervals": QUAL[m.group("q")], "bass": parse_pc(slash) if slash else None}
    raise PlanError(f"看不懂的和弦: {s!r}（罗马数字如 IV、vi7、bVII、V/V，或和弦名如 F#m7、Bbmaj7、C/G）")


def voicing(ch: dict) -> list[int]:
    """钢琴：根音放在 C3–B3（48–59），其余和弦音按音程往上叠。"""
    r = 48 + ch["root"]
    return [r + i for i in ch["intervals"]]


def bass_note(ch: dict) -> int:
    return 36 + (ch["bass"] if ch["bass"] is not None else ch["root"])


# ------------------------------------------------------------------ 计划 -> 事件
def _meter(m) -> tuple[int, int]:
    mm = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", str(m or "4/4"))
    if not mm or int(mm.group(2)) not in (1, 2, 4, 8, 16, 32):
        raise PlanError(f"看不懂的拍号: {m!r}（写成 4/4、3/4、6/8 ...）")
    return int(mm.group(1)), int(mm.group(2))


@functools.lru_cache(maxsize=1)
def _library() -> dict:
    import atoms  # noqa: PLC0415 - only when a plan points at the atom library; parsing it takes seconds, so once per process

    return atoms.load_library()[1]


def _atom_params(aid: str) -> dict:
    lib = _library()
    if aid not in lib:
        raise PlanError(f"原子库里没有 {aid}")
    return lib[aid].get("params") or {}


def _drum_spec(raw) -> dict:
    try:
        aid = raw.get("from_atom") if isinstance(raw, dict) else None
        return ar.drum_spec(raw, _atom_params(str(aid)) if aid else None)
    except (ValueError, KeyError, TypeError) as e:
        raise e if isinstance(e, PlanError) else PlanError(f"drums: {e}") from None


def _choice(v, allowed, what: str) -> str:
    v = str(v).lower()
    if v not in allowed:
        raise PlanError(f"{what} 只能是 {' / '.join(allowed)}：{v!r}")
    return v


def _pitch(x) -> int:
    return int(x) if isinstance(x, (int, float)) else parse_note(str(x))


def _line(text: str, name: str, what: str, bars: int, bar_q: float, warnings: list[str]) -> list[tuple[int | None, float, float]]:
    """'E4:1 r:1 G4:2' -> [(音或 None, 起点, 时值)]"""
    out, q = [], 0.0
    for tok in str(text).split():
        if ":" not in tok:
            raise PlanError(f"段 {name}: {what}记号 {tok!r} 要写成 音名:时值，例如 E4:1")
        nt, dur = tok.rsplit(":", 1)
        try:
            d = float(dur)
        except ValueError:
            raise PlanError(f"段 {name}: {what}时值 {dur!r} 不是数字") from None
        if not math.isfinite(d) or d <= 0:
            raise PlanError(f"段 {name}: {what}时值必须大于 0（{tok!r}）")
        if q + d > bars * bar_q + 1e-9:
            warnings.append(f"段 {name}: {what}超出本段 {bars} 小节，超出部分截掉")
            break
        out.append((None if nt.lower() in ("r", "rest", "-") else parse_note(nt), q, d))
        q += d
    return out


SECTION_OPTS = ("voicing", "voice_lead", "piano_range", "comp", "approach", "drums", "fill", "crash", "swing", "swing_unit", "offset_ms", "pad", "bass")


class _Ramp:
    """段内渐慢或渐快：每拍一个速度。用法和 spq（每四分音符秒数）一样：四分音符数 * _Ramp = 秒。"""

    def __init__(self, a: float, b: float, total_q: float, pulse_q: float):
        n = max(1, int(round(total_q / pulse_q)))
        self.w = total_q / n
        self.steps = [(i * self.w, a + (b - a) * (i / max(1, n - 1))) for i in range(n)]

    def __rmul__(self, q: float) -> float:
        if q < 0:
            return q * 60.0 / self.steps[0][1]
        s = 0.0
        for q0, bpm in self.steps:
            if q <= q0:
                break
            s += (q - q0 if q0 == self.steps[-1][0] else min(q - q0, self.w)) * 60.0 / bpm
        return s


def _groove(ns, tick0, sec0, spq, swing, unit_q, offs, hum, drums_only: bool) -> None:
    """就地改一段音符的时间：先摇摆，再加分件偏移和人性化。0 之前的夹到 0；时值至少一个 tick。"""
    part_of = {v: k for k, v in PART_CH.items()}
    for n in ns:
        part = n.get("inst") or part_of.get(n["ch"], "piano")
        q0, q1 = (n["t0"] - tick0) / PPQ, (n["t1"] - tick0) / PPQ
        w0 = ar.swing_warp(q0, swing, unit_q)
        w1 = w0 + (q1 - q0) if n["ch"] == CH_DRUMS else max(w0 + 1 / PPQ, ar.swing_warp(q1, swing, unit_q))
        dv, ms = (0.0, 0.0) if drums_only and n["ch"] != CH_DRUMS else hum(part, lock_time=part == "kick")
        beat_s = max(1e-6, (w0 + 1) * spq - w0 * spq)
        dq = (ms + offs.get(part, 0.0)) / 1000.0 / beat_s
        w0, w1 = max(-tick0 / PPQ, w0 + dq), max((1 - tick0) / PPQ, w1 + dq)
        n["vel"] = int(max(1, min(127, round(n["vel"] + dv))))
        n["t0"] = tick0 + int(round(w0 * PPQ))
        n["t1"] = max(n["t0"] + 1, tick0 + int(round(w1 * PPQ)))
        n["s0"], n["s1"] = max(0.0, sec0 + w0 * spq), max(1e-3, sec0 + w1 * spq)


def _melody_stats(line, slots) -> dict:
    """旋律和和弦的事实：落在整拍上的音里和弦音占多少；大跳（≥5 半音）之后反向级进的次数。只报数，不判好坏。"""
    on = tone = leap = fixed = 0
    ns = [(p, q) for p, q, _d in line if p is not None]
    for p, q in ns:
        c = next((s[4] for s in reversed(slots) if s[1] <= q + 1e-9), None)
        if c and abs(q - round(q)) < 1e-6:
            on += 1
            tone += (p - c["root"]) % 12 in {i % 12 for i in c["intervals"]}
    ps = [p for p, _q in ns]
    for a, b, c in zip(ps, ps[1:], ps[2:]):
        if abs(b - a) >= 5:
            leap += 1
            fixed += (c - b) * (b - a) < 0 and abs(c - b) <= 2
    return {"on_beat": on, "chord_tone_ratio": round(tone / on, 2) if on else None, "leaps": leap, "leaps_resolved_by_step": fixed,
            "range_semitones": max(ps) - min(ps) if ps else 0}


def _bar_slots(entry) -> list[str]:
    if isinstance(entry, (list, tuple)):
        return [str(e) for e in entry]
    return str(entry).split()


def build(plan: dict) -> dict:
    """解析计划，排出所有音符（tick 与秒同时记录）、指挥轨事件和报告。"""
    if not isinstance(plan, dict) or not plan.get("sections"):
        raise PlanError("计划里没有 sections")
    num, den = _meter(plan.get("meter"))
    bar_q = num * 4.0 / den                      # 一小节几个四分音符
    compound = den == 8 and num % 3 == 0 and num > 3
    pulse_q = 1.5 if compound else 4.0 / den      # 贝斯 pulse 的一拍
    g_bpm = float(plan.get("bpm") or 0)
    if not 20 <= g_bpm <= 300:
        raise PlanError(f"bpm 应在 20–300 之间: {plan.get('bpm')!r}")
    tonic = parse_pc(plan.get("key", "C"))
    mode = str(plan.get("mode", "major")).lower()
    if mode not in MODES:
        raise PlanError(f"不认识的调式 {mode!r}（可用: {', '.join(MODES)}）")

    notes: list[dict] = []  # {ch, pitch, vel, t0, t1(tick), s0, s1(秒)}
    meta: list[tuple[int, bytes]] = []
    warnings: list[str] = []
    modulations: list[str] = []
    report = []
    lyr: list[tuple[int, bytes]] = []
    programs = dict(PROGRAMS)
    for part, prog in (plan.get("programs") or {}).items():
        if part not in PART_CH or not str(prog).isdigit() or int(prog) > 127:
            raise PlanError(f"programs 的键是 {' / '.join(PART_CH)}，值是 0–127：{part}: {prog}")
        programs[PART_CH[part]] = int(prog)
    human = ar.Human(plan.get("humanize"), int(plan.get("seed") or 1))
    last_voicing = None
    num0, den0 = num, den
    prev_meter = (num, den)
    tick, sec = 0, 0.0
    prev = (None, None, None)
    for si, sec_plan in enumerate(plan["sections"]):
        name = str(sec_plan.get("name") or f"Section {si + 1}")
        opt = {**{k: v for k, v in plan.items() if k in SECTION_OPTS}, **sec_plan}   # 顶层默认，段里覆盖
        num, den = _meter(sec_plan["meter"]) if "meter" in sec_plan else (num0, den0)
        if (num, den) != prev_meter:
            meta.append((tick, b"\xff\x58\x04" + bytes([num, int(math.log2(den)), 24, 8])))
            prev_meter = (num, den)
        bar_q = num * 4.0 / den
        pulse_q = 1.5 if den == 8 and num % 3 == 0 and num > 3 else 4.0 / den
        n_before = len(notes)
        bars = int(sec_plan.get("bars") or 0)
        if bars <= 0:
            raise PlanError(f"段 {name}: bars 必须是正整数")
        raw_bpm = sec_plan.get("bpm")
        bpm = float(raw_bpm) if raw_bpm is not None else g_bpm   # an explicit 0 is an error, not "use the global tempo"
        if not math.isfinite(bpm) or not 20 <= bpm <= 300:
            raise PlanError(f"段 {name}: bpm 应在 20–300 之间: {sec_plan.get('bpm')!r}")
        if "key" in sec_plan:
            tonic = parse_pc(sec_plan["key"])
        if "mode" in sec_plan:
            mode = str(sec_plan["mode"]).lower()
            if mode not in MODES:
                raise PlanError(f"段 {name}: 不认识的调式 {mode!r}")
        spq = 60.0 / bpm  # 每四分音符秒数
        if bpm != prev[0]:
            us = int(round(60_000_000 / bpm))
            meta.append((tick, b"\xff\x51\x03" + us.to_bytes(3, "big")))
        if (tonic, mode) != prev[1:]:
            sf = SF_OF_MAJOR[(tonic - MODE_TO_MAJOR[mode]) % 12]
            mi = 1 if mode in ("minor", "aeolian", "harmonic_minor", "melodic_minor") else 0
            meta.append((tick, b"\xff\x59\x02" + struct.pack(">bB", sf, mi)))
            if prev[1] is not None:
                modulations.append(f"段 {name}: 转到 {NAMES[tonic]} {mode}")
        prev = (bpm, tonic, mode)
        if sec_plan.get("bpm_end") is not None:
            end_bpm = float(sec_plan["bpm_end"])
            if not math.isfinite(end_bpm) or not 20 <= end_bpm <= 300:
                raise PlanError(f"段 {name}: bpm_end 应在 20–300 之间: {sec_plan['bpm_end']!r}")
            spq = _Ramp(bpm, end_bpm, bars * bar_q, pulse_q)
            meta += [(tick + int(round(q * PPQ)), b"\xff\x51\x03" + int(round(60_000_000 / t)).to_bytes(3, "big")) for q, t in spq.steps[1:]]
            prev = (spq.steps[-1][1], tonic, mode)
        nm = name.encode("utf-8")
        meta.append((tick, b"\xff\x06" + _vlq(len(nm)) + nm))
        vel_scale = float(sec_plan.get("velocity", 0) or 0) / 100.0 if sec_plan.get("velocity") else 1.0

        chords = sec_plan.get("chords") or []
        if isinstance(chords, str):
            chords = [c.strip() for c in chords.split("|") if c.strip()] if "|" in chords else [chords]
        if not chords and not sec_plan.get("drums"):
            warnings.append(f"段 {name}: 没有和弦，只排旋律")
        if len(chords) > bars:
            warnings.append(f"段 {name}: 和弦 {len(chords)} 项多于 {bars} 小节，多的截掉")
        dspec = _drum_spec(opt["drums"]) if opt.get("drums") not in (None, False, "none") else None
        if dspec:
            warnings += [f"段 {name}: {w}" for w in dspec["warnings"]]
        has808 = bool(dspec) and "808" in dspec["rows"]
        bass_mode = str(opt.get("bass", "none" if has808 else "root")).lower()
        if bass_mode not in ("root", "pulse", "eighths", "fifths", "none") + ar.BASS_EXTRA:
            raise PlanError(f"段 {name}: bass 只能是 root / pulse / eighths / fifths / none / {' / '.join(ar.BASS_EXTRA)}")
        approach = _choice(opt.get("approach", "auto"), ar.APPROACHES, f"段 {name}: approach")
        comp = _choice(opt.get("comp", "block"), ar.COMPS, f"段 {name}: comp")
        vkind = _choice(opt.get("voicing", "root"), ar.VOICINGS, f"段 {name}: voicing")
        mel_line = _line(opt["melody"], name, "旋律", bars, bar_q, warnings) if opt.get("melody") else []
        slots_all = []       # [(小节, 起点, 时值, 写法, 和弦)]，休止不在里面
        for b in range(bars if chords else 0):
            slots = _bar_slots(chords[b % len(chords)])
            slot_q = bar_q / len(slots)
            for k, sym in enumerate(slots):
                c = resolve_chord(sym, tonic, mode)
                if c is not None:
                    slots_all.append((b, b * bar_q + k * slot_q, slot_q, sym, c))
        if vkind == "root" and opt.get("voice_lead"):
            vkind = "close"
        if vkind == "rootless" and bass_mode == "none" and not has808:
            warnings.append(f"段 {name}: 没有贝斯时不用 rootless，改成 close")
            vkind = "close"
        if vkind == "block" and not mel_line:
            warnings.append(f"段 {name}: block 排列要有旋律，改成 close")
            vkind = "close"
        voiced = None
        if vkind == "root":
            last_voicing = None
        elif slots_all:
            lo, hi = [_pitch(x) for x in opt.get("piano_range") or (48, 79)]
            if hi - lo < 12:
                raise PlanError(f"段 {name}: piano_range 至少要一个八度")
            tops = [min((p - 1 for p, q, d in mel_line if p is not None and q < q0 + dq and q + d > q0), default=None) for _b, q0, dq, _s, _c in slots_all]
            voiced = ar.lead_voices([s[4] for s in slots_all], "close" if vkind == "block" else vkind, lo, hi,
                                    [bass_note(s[4]) if bass_mode != "none" else None for s in slots_all], tops,
                                    last_voicing, opt.get("voice_lead", True) is not False)
            last_voicing = voiced[-1]
        rich = voiced is not None or comp != "block" or bass_mode in ar.BASS_EXTRA    # 用到编配字段的段走新写法，其余走原来的循环
        scale = [(tonic + s) % 12 for s in MODES[mode]]
        sec_chords = []
        for i, (b, q0, slot_q, sym, ch) in enumerate(slots_all if rich else []):
            v = voiced[i] if voiced else tuple(voicing(ch))
            sec_chords.append({"bar": b + 1, "beat_q": round(q0 - b * bar_q, 3), "symbol": sym, "notes": [NAMES[p % 12] for p in v], "midi": list(v)})
            if vkind == "block":           # 旋律在最上面，和弦音密集排在下面，最低音重复旋律低八度
                pcs = [(ch["root"] + t) % 12 for t in ar.pick_tones(ch["intervals"])]
                for p, q, d in mel_line:
                    if p is not None and q0 <= q < q0 + slot_q:
                        under = sorted({p - ((p - pc) % 12 or 12) for pc in pcs} | {p - 12})
                        _add(notes, CH_PIANO, [x for x in under if x >= 0], VEL[CH_PIANO] * vel_scale, tick, sec, q, d, spq)
            else:
                for dq, ps, d, kv in ar.comp_events(comp, v, slot_q, pulse_q):
                    if tick == 0 and q0 + dq < 0:
                        d, dq = d + dq, 0.0
                    _add(notes, CH_PIANO, ps, VEL[CH_PIANO] * vel_scale * kv, tick, sec, q0 + dq, d, spq)
            bn = bass_note(ch)
            if bass_mode == "root":
                _add(notes, CH_BASS, [bn], VEL[CH_BASS] * vel_scale, tick, sec, q0, slot_q, spq)
            elif bass_mode in ("pedal-tonic", "pedal-dominant"):
                p = ar.fit_range(36 + (tonic + (7 if bass_mode == "pedal-dominant" else 0)) % 12)
                _add(notes, CH_BASS, [p], VEL[CH_BASS] * vel_scale, tick, sec, q0, slot_q, spq)
            elif bass_mode in ar.BASS_TABLES:
                nx = slots_all[i + 1][4] if i + 1 < len(slots_all) else None
                nxt = None if nx is None else bn + (bass_note(nx) - bn + 6) % 12 - 6
                low = 24 if bass_mode == "sub808" else ar.BASS_LO
                for q, p, d, kv in ar.bass_events(bass_mode, ch, bn, slot_q, nxt, approach, scale):
                    _add(notes, CH_BASS, [ar.fit_range(p - 12 if bass_mode == "sub808" else p, low)], VEL[CH_BASS] * vel_scale * kv, tick, sec, q0 + q, d, spq)
            elif bass_mode != "none":
                step = pulse_q / 2 if bass_mode == "eighths" else pulse_q
                fifth = next((x for x in (7, 6, 8) if x in ch["intervals"]), 7)
                for h in range(max(1, int(round(slot_q / step)))):
                    _add(notes, CH_BASS, [bn + (fifth if bass_mode == "fifths" and h % 2 else 0)], VEL[CH_BASS] * vel_scale, tick, sec, q0 + h * step, step * 0.9, spq)
        if opt.get("pad") and slots_all:
            none = [None] * len(slots_all)
            pads = ar.lead_voices([s[4] for s in slots_all], "open" if opt["pad"] == "open" else "close", 55, 84, none, none)
            for (_b, q0, slot_q, _s, _c), v in zip(slots_all, pads):
                _add(notes, CH_PAD, v, VEL[CH_PAD] * vel_scale, tick, sec, q0, slot_q, spq)
        for p, q, d in _line(opt["counter"], name, "第二旋律", bars, bar_q, warnings) if opt.get("counter") else []:
            if p is not None:
                _add(notes, CH_COUNTER, [p], VEL[CH_COUNTER] * vel_scale, tick, sec, q, d, spq)
        n_drum = 0
        if dspec:
            try:
                evs = ar.drum_events(dspec, bars, bar_q, str(opt.get("fill") or "none"), bool(opt.get("crash")))
            except ValueError as e:
                raise PlanError(f"段 {name}: {e}") from None
            for q, inst, gm, d, vel in evs:
                if inst == "808":          # 网格只给起音位置；音高落在当时和弦的低音上，写进贝斯轨
                    c = next((s for s in reversed(slots_all) if s[1] <= q + 1e-9), None)
                    root = 24 + (bass_note(c[4]) % 12 if c else tonic)
                    nq = next((e[0] for e in evs if e[1] == "808" and e[0] > q), bars * bar_q)
                    _add(notes, CH_BASS, [root + (12 if root < 28 else 0)], VEL[CH_BASS] * vel_scale, tick, sec, q, max(0.1, min(4.0, nq - q) * 0.95), spq)
                else:
                    _add(notes, CH_DRUMS, [gm], vel * vel_scale, tick, sec, q, d, spq, inst)
                    n_drum += 1
        if not rich:
            sec_chords = []
        for b in range(bars):
            if not chords or rich:
                break
            slots = _bar_slots(chords[b % len(chords)])
            slot_q = bar_q / len(slots)
            for k, sym in enumerate(slots):
                ch = resolve_chord(sym, tonic, mode)
                q0 = b * bar_q + k * slot_q
                if ch is None:
                    continue
                sec_chords.append({"bar": b + 1, "beat_q": round(k * slot_q, 3), "symbol": sym, "notes": [NAMES[p % 12] for p in voicing(ch)]})
                _add(notes, CH_PIANO, voicing(ch), VEL[CH_PIANO] * vel_scale, tick, sec, q0, slot_q, spq)
                bn = bass_note(ch)
                if bass_mode == "root":
                    _add(notes, CH_BASS, [bn], VEL[CH_BASS] * vel_scale, tick, sec, q0, slot_q, spq)
                elif bass_mode != "none":
                    step = pulse_q / 2 if bass_mode == "eighths" else pulse_q
                    n_hits = max(1, int(round(slot_q / step)))
                    for h in range(n_hits):
                        fifth = next((i for i in (7, 6, 8) if i in ch["intervals"]), 7)  # diminished chords use the flat fifth
                        p = bn + (fifth if bass_mode == "fifths" and h % 2 else 0)
                        _add(notes, CH_BASS, [p], VEL[CH_BASS] * vel_scale, tick, sec, q0 + h * step, step * 0.9, spq)
        n_mel = 0
        words = str(sec_plan.get("lyrics") or "").split()
        for p, q, d in mel_line:
            if p is None:
                continue
            _add(notes, CH_MELODY, [p], VEL[CH_MELODY] * vel_scale, tick, sec, q, d, spq)
            if n_mel < len(words) and words[n_mel] != "_":
                w = words[n_mel].encode("utf-8")
                lyr.append((tick + int(round(q * PPQ)), b"\xff\x05" + _vlq(len(w)) + w))
            n_mel += 1
        if words and len(words) != n_mel:
            warnings.append(f"段 {name}: 歌词 {len(words)} 个字，旋律 {n_mel} 个音，对不上")
        sec_q = bars * bar_q
        sw = opt.get("swing", dspec["swing"] if dspec else None)
        offs = {**(dspec["offset_ms"] if dspec else {}), **{k: ar._mid(v) for k, v in (opt.get("offset_ms") or {}).items()}}
        only = bool(dspec and dspec["humanize"]) and not human.on    # 原子自带的人性化只管鼓
        hum = ar.Human(dspec["humanize"], int(plan.get("seed") or 1)) if only else human
        if sw not in (None, 50) or offs or hum.on:
            sw = float(sw or 50)
            if not 50 <= sw <= 75:
                raise PlanError(f"段 {name}: swing 应在 50–75 之间: {sw}")
            su = str(opt.get("swing_unit") or (dspec or {}).get("swing_unit") or 16)
            _groove(notes[n_before:], tick, sec, spq, sw, 0.5 if su.startswith("8") else 0.25, offs, hum, only)
        report.append({"name": name, "bars": bars, "start_tick": tick, "start_s": round(sec, 3), "bpm": bpm, "key": f"{NAMES[tonic]} {mode}",
                       "bass": bass_mode, "melody_notes": n_mel, "chords": sec_chords})
        if voiced:
            report[-1].update({"voicing": vkind, "voice_leading": ar.voice_stats(voiced)})
        if rich:
            report[-1]["comp"] = comp
        if dspec:
            report[-1].update({"drums": opt["drums"], "drum_hits": n_drum})
        if mel_line and slots_all:
            report[-1]["melody_vs_chords"] = _melody_stats(mel_line, slots_all)
        tick += int(round(sec_q * PPQ))
        sec += sec_q * spq
    ts = b"\xff\x58\x04" + bytes([num0, int(math.log2(den0)), 24, 8])
    if any(t == 0 and d[1] == 0x58 for t, d in meta):    # 第一段自己换了拍号：默认拍号排在它前面
        meta.insert(0, (0, ts))
    else:
        meta.append((0, ts))
    return {"notes": notes, "meta": meta, "lyrics": lyr, "programs": programs, "end_tick": tick, "end_s": sec, "meter": f"{num0}/{den0}", "sections": report, "warnings": warnings, "modulations": modulations,
            "title": str(plan.get("title") or ""), "has_melody": any(n["ch"] == CH_MELODY for n in notes)}


def _add(notes, ch, pitches, vel, tick0, sec0, q0, dur_q, spq, inst=None):
    for p in pitches:
        if not 0 <= p <= 127:
            raise PlanError(f"音高超出 MIDI 范围: {p}")
        t0 = tick0 + int(round(q0 * PPQ))
        t1 = max(t0 + 1, tick0 + int(round((q0 + dur_q) * PPQ)))  # at least one tick, or Note-Off sorts before Note-On (stuck note)
        notes.append({"ch": ch, "pitch": int(p), "vel": int(max(1, min(127, round(vel)))), "t0": t0,
                      "t1": t1, "s0": sec0 + q0 * spq, "s1": sec0 + (q0 + dur_q) * spq, **({"inst": inst} if inst else {})})


# ------------------------------------------------------------------ MIDI 文件
def _vlq(n: int) -> bytes:
    n = max(0, int(n))  # a negative delta would loop forever (n >>= 7 stays -1)
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _track(events: list[tuple[int, int, bytes]], end_tick: int) -> bytes:
    """events: (绝对 tick, 同 tick 内的顺序, 字节)。返回完整 MTrk 块。"""
    body = b""
    last = 0
    for t, _o, data in sorted(events, key=lambda e: (e[0], e[1])):
        body += _vlq(t - last) + data
        last = t
    body += _vlq(max(0, end_tick - last)) + b"\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(body)) + body


def _no_overlap(ns: list[dict]) -> list[dict]:
    """同一轨同一个音高前后叠住时，把前一个收短，否则前一个的 Note-Off 会把后一个掐掉。没有重叠时原样返回。"""
    last: dict[int, dict] = {}
    out = []
    for n in sorted(ns, key=lambda x: x["t0"]):
        p = last.get(n["pitch"])
        if p is not None and p["t1"] > n["t0"]:
            if p["t0"] == n["t0"]:
                p["t1"], p["vel"] = max(p["t1"], n["t1"]), max(p["vel"], n["vel"])
                continue
            p["t1"] = n["t0"]
        n = dict(n)
        last[n["pitch"]] = n
        out.append(n)
    return out


def write_midi(b: dict, path: Path) -> dict:
    title = (b["title"] or "harmony sketch").encode("utf-8")
    tracks = [_track([(0, 0, b"\xff\x03" + _vlq(len(title)) + title)] + [(t, 1, d) for t, d in b["meta"]], b["end_tick"])]
    counts = {}
    programs = b.get("programs") or PROGRAMS
    for ch, label in ((CH_PIANO, "Piano"), (CH_BASS, "Bass"), (CH_MELODY, "Melody"), (CH_PAD, "Pad"), (CH_COUNTER, "Counter"), (CH_DRUMS, "Drums")):
        ns = _no_overlap([n for n in b["notes"] if n["ch"] == ch])
        if ch not in (CH_PIANO, CH_BASS) and not ns:
            continue
        nm = label.encode()
        ev = [(0, 0, b"\xff\x03" + _vlq(len(nm)) + nm)]
        if ch != CH_DRUMS:
            ev.append((0, 1, bytes([0xC0 | ch, programs[ch]])))
        if ch == CH_MELODY:
            ev += [(t, 2.5, d) for t, d in b.get("lyrics") or []]
        for n in ns:
            ev.append((n["t0"], 3, bytes([0x90 | ch, n["pitch"], n["vel"]])))
            ev.append((n["t1"], 2, bytes([0x80 | ch, n["pitch"], 64])))  # 同一 tick 先关后开
        tracks.append(_track(ev, b["end_tick"]))
        counts[label] = len(ns)
    data = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), PPQ) + b"".join(tracks)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)
    return {"tracks": len(tracks), "notes": counts}


# ------------------------------------------------------------------ 预听渲染
def _voice(ch: int, f: float, n: int, sr: int, vel: float) -> np.ndarray:
    t = np.arange(n) / sr
    if ch == CH_PIANO:
        w = sum((1.0 / k ** 1.6) * np.exp(-t * (0.8 + 0.6 * k)) * np.sin(2 * np.pi * k * f * t) for k in range(1, 7) if k * f < sr / 2)
    elif ch == CH_BASS:
        w = sum(a * np.exp(-t * 0.7) * np.sin(2 * np.pi * k * f * t) for k, a in ((1, 1.0), (2, 0.35), (3, 0.12)))
    else:
        vib = 1 + 0.003 * np.sin(2 * np.pi * 5.0 * t)
        ph = 2 * np.pi * f * np.cumsum(vib) / sr
        w = sum(a * np.sin(k * ph) for k, a in ((1, 1.0), (2, 0.3), (3, 0.15), (4, 0.08)))
    att = np.minimum(1.0, t / (0.003 if ch != CH_MELODY else 0.01))
    return w * att * (vel / 127.0)


def _drum_voice(inst: str, sr: int, vel: float, length_s: float) -> np.ndarray:
    """听型用的示意鼓声：底鼓是下滑的正弦，军鼓、镲、拍手是滤过的噪声。不是成品音色。"""
    rng = np.random.default_rng(sum((i + 1) * ord(c) for i, c in enumerate(inst)))
    dur = {"kick": 0.2, "snare": 0.16, "clap": 0.16, "hat": 0.05, "ohat": max(0.12, min(0.4, length_s)), "crash": 1.2, "ride": 0.35, "tom_hi": 0.25,
           "tom_mid": 0.28, "tom_lo": 0.32, "tom": 0.3, "surdo": 0.4}.get(inst, 0.09)
    t = np.arange(int(dur * sr)) / sr
    hp = np.diff(rng.standard_normal(len(t)), prepend=0.0)
    skins = {"tom_hi": 190, "tom_mid": 145, "tom_lo": 105, "tom": 110, "surdo": 62, "conga": 210, "conga_lo": 160, "bongo": 380, "bongo_lo": 270, "timbale": 320}
    if inst == "kick":
        w = np.sin(2 * np.pi * np.cumsum(45 + 75 * np.exp(-t * 35)) / sr) * np.exp(-t * 14) * 1.3
    elif inst in ("snare", "brush"):
        w = (0.5 * np.sin(2 * np.pi * 185 * t) + 0.35 * hp) * np.exp(-t * 24)
    elif inst in ("clap", "snap"):
        w = 0.3 * hp * (sum(np.where(t >= o, np.exp(-np.maximum(t - o, 0) * 90), 0.0) for o in (0.0, 0.01, 0.02)) + 0.4 * np.exp(-t * 26))
    elif inst in ("hat", "ohat", "pedal", "ride", "crash", "shaker", "cabasa", "maracas", "tamb", "splash", "guiro"):
        w = 0.28 * np.diff(hp, prepend=0.0) * np.exp(-t * (4.0 / dur))
    elif inst in skins:
        w = np.sin(2 * np.pi * skins[inst] * t * (1 - 0.15 * t / dur)) * np.exp(-t * (5.0 / dur))
    elif inst in ("cowbell", "agogo", "bell", "triangle"):
        w = 0.25 * (np.sign(np.sin(2 * np.pi * 540 * t)) + np.sign(np.sin(2 * np.pi * 800 * t))) * np.exp(-t * 40)
    else:
        w = np.sin(2 * np.pi * 1500 * t) * np.exp(-t * 70) + 0.1 * hp * np.exp(-t * 80)
    return w * (vel / 127.0)


def render(b: dict, path: Path, sr: int = RENDER_SR) -> dict:
    total = b["end_s"] + RENDER_TAIL_S
    out = np.zeros((int(round(total * sr)), 2))
    pan = {CH_PIANO: (0.55, 0.45), CH_BASS: (0.5, 0.5), CH_MELODY: (0.48, 0.52), CH_PAD: (0.42, 0.58), CH_COUNTER: (0.6, 0.4)}
    gain = {CH_PIANO: 0.22, CH_BASS: 0.5, CH_MELODY: 0.3, CH_PAD: 0.1, CH_COUNTER: 0.2}
    rel = int(0.08 * sr)
    for n in b["notes"]:
        a = int(round(n["s0"] * sr))
        if n["ch"] == CH_DRUMS:
            w = _drum_voice(n.get("inst", "perc"), sr, n["vel"], n["s1"] - n["s0"])[: max(0, out.shape[0] - a)] * 0.21
            out[a : a + len(w)] += w[:, None]
            continue
        body = max(1, int(round((n["s1"] - n["s0"]) * sr)))
        L = min(body + rel, out.shape[0] - a)
        if L <= 0:
            continue
        f = 440.0 * 2 ** ((n["pitch"] - 69) / 12)
        w = _voice(n["ch"], f, L, sr, n["vel"]) * gain[n["ch"]]
        if L > body:
            w[body:] *= np.linspace(1.0, 0.0, L - body)
        out[a : a + L, 0] += w * pan[n["ch"]][0]
        out[a : a + L, 1] += w * pan[n["ch"]][1]
    pk = float(np.max(np.abs(out))) or 1.0
    out *= 10 ** (PEAK_DBFS / 20) / pk
    write_wav(path, out.astype(np.float32), sr, "PCM_24")
    return {"duration_s": round(out.shape[0] / sr, 3), "sample_rate": sr}


# ------------------------------------------------------------------ CLI
def load_plan(path: Path) -> dict:
    import yaml

    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8-sig")) or {}
    except yaml.YAMLError as e:
        raise SystemExit(f"计划 YAML 写错了: {e}")


def make(plan: dict, out_dir: Path, name: str, wav: bool = True) -> dict:
    b = build(plan)
    out_dir = Path(out_dir)
    mid = out_dir / f"{name}.mid"
    info = write_midi(b, mid)
    rep = {"tool": "midi_sketch", "created": now_iso(), "midi": str(mid), "meter": b["meter"], "duration_s": round(b["end_s"], 3),
           "tracks": info["tracks"], "notes": info["notes"], "sections": b["sections"], "warnings": b["warnings"], "modulations": b["modulations"]}
    if wav:
        w = out_dir / f"{name}_preview.wav"
        rep["preview_wav"] = str(w)
        rep["preview"] = render(b, w)
    write_json(out_dir / f"{name}_midi-report.json", rep)
    return rep


def groove_plan(aid: str, bars: int = 4, bpm: float | None = None) -> dict:
    """一条节奏原子 -> 只有鼓（和 808）的计划。"""
    lib = _library()
    if aid not in lib:
        raise PlanError(f"原子库里没有 {aid}")
    p = lib[aid].get("params") or {}
    if not any(str(k).startswith("grid") for k in p):
        raise PlanError(f"{aid} 的 params 里没有网格，排不出来")
    band = (lib[aid].get("claims") or {}).get("tempo_band")
    beats = p.get("cycle") or next(iter(re.findall(r"^(\d+) ?拍", str(p.get("meter") or ""))), None)      # 十二拍循环、塔拉这类没有 n/d 拍号的
    meter = f"{beats}/4" if beats else (re.findall(r"^\d+/\d+", str(p.get("meter") or "")) or ["4/4"])[0]
    return {"title": str(lib[aid].get("name") or aid), "bpm": bpm or (ar._mid(band) if isinstance(band, list) else 100), "meter": meter,
            "key": "A", "mode": "minor", "sections": [{"name": "groove", "bars": bars, "drums": {"from_atom": aid}}]}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plan", nargs="?", help="和声计划 YAML")
    ap.add_argument("--from-sheet", metavar="TXT", help="改读 lead sheet 文本，另写一份展开后的计划 <name>_plan.yaml")
    ap.add_argument("--groove", metavar="R.ID", help="只排这条节奏原子的鼓网格（听型用）")
    ap.add_argument("--bars", type=int, default=4, help="--groove 排几小节，默认 4")
    ap.add_argument("--bpm", type=float, help="--groove 的速度，默认取原子 tempo_band 的中点，没有就 100")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--name", help="输出文件名（默认取计划文件名）")
    ap.add_argument("--no-wav", action="store_true", help="只写 MIDI，不渲染预听 WAV")
    args = ap.parse_args(argv)
    if sum(bool(x) for x in (args.plan, args.from_sheet, args.groove)) != 1:
        print("⛔ 计划文件、--from-sheet、--groove 三个里给且只给一个")
        return 2
    src = args.plan or args.from_sheet
    if src and not Path(src).is_file():
        print(f"⛔ 找不到文件: {src}")
        return 2
    try:
        if args.groove:
            plan, stem = groove_plan(args.groove, args.bars, args.bpm), args.groove.replace(".", "-")
        elif args.from_sheet:
            stem = Path(src).stem
            try:
                plan = ar.parse_sheet(Path(src).read_text(encoding="utf-8-sig"))
            except ValueError as e:
                raise PlanError(str(e)) from None
        else:
            plan, stem = load_plan(Path(src)), Path(src).stem
        rep = make(plan, Path(args.out), args.name or stem, wav=not args.no_wav)
        if args.from_sheet:
            import yaml

            pp = Path(args.out) / f"{args.name or stem}_plan.yaml"
            pp.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False), encoding="utf-8")
            print(f"展开后的计划: {pp}")
    except PlanError as e:
        print(f"⛔ 计划有问题: {e}")
        return 1
    print(f"MIDI: {rep['midi']}（{rep['tracks']} 轨，音符 {rep['notes']}，{rep['meter']}，{rep['duration_s']} s）")
    for s in rep["sections"]:
        chords = " ".join(c["symbol"] for c in s["chords"][:8]) + (" …" if len(s["chords"]) > 8 else "")
        print(f"  {s['name']:<14} {s['start_s']:>7.2f} s  {s['key']:<16} {s['bars']} 小节  {chords}")
    for m in rep["modulations"]:
        print("  转调/换调式: " + m)
    for w in rep["warnings"]:
        print("  ⚠ " + w)
    if "preview_wav" in rep:
        print(f"预听: {rep['preview_wav']}（{rep['preview']['duration_s']} s，只用于预听 / 自有渲染，不是成品）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
