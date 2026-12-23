"""和声计划的编配层（2026-12-22 升级）：钢琴排列与声部连接、和弦织体、贝斯型、鼓、摇摆、人性化、lead sheet 文本。

只被 midi_sketch.py 调用（sp.py midi），自己没有命令行。计划里不写这些字段时，midi_sketch 的输出和以前完全一样。
只用标准库。鼓的内置型是通行写法，数据集里逐条核过的网格在原子库 R 维（用 drums: {from_atom: R.kit.xxx} 直接取）。
lead sheet 的文本写法来自 felixroos/leetsheet（ISC），解析和展开是另写的。
下面标“待确认假设”的数都没有听感依据，只是起点。
"""
from __future__ import annotations

import random
import re

# ------------------------------------------------------------------ 排列与声部连接
VOICINGS = ("root", "close", "open", "drop2", "drop3", "rootless", "shell", "block")
COMPS = ("block", "half", "quarter", "eighth", "push", "arp-up", "arp-updown", "alberti", "offbeat", "charleston", "tresillo")
CENTER = 62.0            # 排列的平均音高往这里靠（待确认假设）
LOW_LIMIT = 52           # E3 以下不放小于纯四度的间距
PARALLEL_PENALTY = 8.0   # 平行五八度的罚分（待确认假设；舞曲可以更低）
COMMON_TONE_BONUS = 1.0


def pick_tones(intervals: list[int], voices: int = 4, rootless: bool = False) -> list[int]:
    """按重要性挑音：三音（挂留用二、四度）、七音（没有就六音）、变化五音、九以上的延伸音、根音、纯五度。"""
    iv = sorted(set(intervals))
    third = [i for i in iv if i in (3, 4)] or [i for i in iv if i in (2, 5)]
    seventh = [i for i in iv if i in (10, 11)] or [i for i in iv if i == 9]
    ext = [i for i in iv if i > 11]
    order = third + seventh + [i for i in iv if i in (6, 8)] + ext + ([] if rootless else [0]) + ([7] if 7 in iv else []) + iv
    out: list[int] = []
    for i in order:
        if rootless and i % 12 == 0:
            continue
        if i % 12 not in out:
            out.append(i % 12)
    return out[:voices]


def _close(pcs_rel: list[int], root: int, lo: int, hi: int) -> list[tuple[int, ...]]:
    pcs = sorted({(root + t) % 12 for t in pcs_rel})
    out = []
    for inv in range(len(pcs)):
        order = pcs[inv:] + pcs[:inv]
        for base in range(lo, hi + 1):
            if base % 12 != order[0]:
                continue
            v = [base]
            for pc in order[1:]:
                n = v[-1] + 1
                while n % 12 != pc:
                    n += 1
                v.append(n)
            out.append(tuple(v))
    return out


def _drop(v: tuple[int, ...], k: int) -> tuple[int, ...]:
    if len(v) < max(3, k):
        return v
    w = list(v)
    w[-k] -= 12
    return tuple(sorted(w))


def candidates(ch: dict, kind: str, lo: int, hi: int) -> list[tuple[int, ...]]:
    """一个和弦在音区里的全部可用排列；一个都放不下时退回密集排列（可能略超音区）。"""
    iv = ch["intervals"]
    if kind == "shell":
        t = [0] + pick_tones(iv, 2, rootless=True)
    else:
        t = pick_tones(iv, 4, rootless=kind == "rootless")
    base = _close(t, ch["root"], lo - 12, hi + 12)
    if kind in ("drop2", "drop3"):
        base = [_drop(v, int(kind[-1])) for v in base]
    elif kind == "open":
        base = [tuple(sorted(p + 12 if j % 2 else p for j, p in enumerate(v))) for v in base]
    elif kind == "shell":
        base = [v for v in base if (v[0] - ch["root"]) % 12 == 0] or base
    fit = [v for v in base if v[0] >= lo and v[-1] <= hi]
    return sorted(set(fit)) or [min(base, key=lambda v: abs(sum(v) / len(v) - (lo + hi) / 2))]


def own_cost(v: tuple[int, ...], bass: int | None, top_limit: int | None) -> float:
    c = abs(sum(v) / len(v) - CENTER) * 0.35
    if len(v) > 1 and v[-1] - v[-2] == 1:
        c += 4.0
    c += sum(3.0 for a, b in zip(v, v[1:]) if a < LOW_LIMIT and b - a < 5)
    if bass is not None:
        c += sum(2.0 for p in v if (p - bass) % 12 == 1)
    if top_limit is not None and v[-1] > top_limit:
        c += 1.5 * (v[-1] - top_limit)
    return c


def lead_cost(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    a, b = list(a), list(b)
    while len(a) < len(b):
        a.append(a[-1])
    while len(b) < len(a):
        b.append(b[-1])
    mv = [y - x for x, y in zip(a, b)]
    w = [2.0] + [1.0] * (len(a) - 2) + [2.0] if len(a) > 1 else [1.0]
    cost = sum(abs(m) * k for m, k in zip(mv, w)) - COMMON_TONE_BONUS * len({x % 12 for x in a} & {y % 12 for y in b})
    for i in range(len(a)):
        for j in range(i + 1, len(a)):
            ia, ib = (a[j] - a[i]) % 12, (b[j] - b[i]) % 12
            if ia == ib and ia in (0, 7) and mv[i] and mv[j] and (mv[i] > 0) == (mv[j] > 0):
                cost += PARALLEL_PENALTY
    return cost


def lead_voices(chords: list[dict], kind: str, lo: int, hi: int, basses: list[int | None], tops: list[int | None],
                prev: tuple[int, ...] | None = None, connect: bool = True) -> list[tuple[int, ...]]:
    """给一串和弦选排列。connect=True 时用动态规划选总代价最小的一路，否则每个和弦各选各的。"""
    if not chords:
        return []
    cands = [candidates(c, kind, lo, hi) for c in chords]
    own = [[own_cost(v, basses[i], tops[i]) for v in cs] for i, cs in enumerate(cands)]
    if not connect:
        return [cs[min(range(len(cs)), key=own[i].__getitem__)] for i, cs in enumerate(cands)]
    best = [[own[0][j] + (lead_cost(prev, v) if prev else 0.0) for j, v in enumerate(cands[0])]]
    back: list[list[int]] = [[0] * len(cands[0])]
    for t in range(1, len(cands)):
        row, bk = [], []
        for j, v in enumerate(cands[t]):
            costs = [best[-1][k] + lead_cost(u, v) for k, u in enumerate(cands[t - 1])]
            k = min(range(len(costs)), key=costs.__getitem__)
            row.append(costs[k] + own[t][j])
            bk.append(k)
        best.append(row)
        back.append(bk)
    j = min(range(len(best[-1])), key=best[-1].__getitem__)
    path = [j]
    for t in range(len(cands) - 1, 0, -1):
        j = back[t][j]
        path.append(j)
    return [cands[t][j] for t, j in enumerate(reversed(path))]


def voice_stats(vs: list[tuple[int, ...]]) -> dict:
    """声部连接的事实：每次换和弦的平均移动半音数、平行五八度次数。只报数，不判好坏。"""
    move, par = 0, 0
    for a, b in zip(vs, vs[1:]):
        move += sum(min(abs(x - y) for x in a) for y in b)
        if len(a) == len(b):
            mv = [y - x for x, y in zip(a, b)]
            par += sum(1 for i in range(len(a)) for j in range(i + 1, len(a))
                       if (a[j] - a[i]) % 12 == (b[j] - b[i]) % 12 and (a[j] - a[i]) % 12 in (0, 7) and mv[i] and mv[j] and (mv[i] > 0) == (mv[j] > 0))
    n = max(1, len(vs) - 1)
    return {"avg_move_semitones": round(move / n, 2), "parallel_fifths_octaves": par}


# ------------------------------------------------------------------ 和弦织体
def comp_events(kind: str, v: tuple[int, ...], dur: float, pulse: float) -> list[tuple[float, tuple[int, ...], float, float]]:
    """一个和弦格 -> [(起点, 音, 时值, 力度系数)]，单位四分音符。"""
    if kind == "block":
        return [(0.0, v, dur, 1.0)]
    if kind == "push":
        return [(-0.5, v, dur, 1.0)]
    if kind in ("half", "quarter", "eighth"):
        step = {"half": 2 * pulse, "quarter": pulse, "eighth": pulse / 2}[kind]
        n = max(1, int(round(dur / step)))
        return [(i * dur / n, v, dur / n * 0.9, 1.0 if i % 2 == 0 else 0.86) for i in range(n)]
    if kind == "offbeat":
        n = max(1, int(round(dur / pulse)))
        return [((i + 0.5) * pulse, v, pulse * 0.4, 1.0) for i in range(n) if (i + 0.5) * pulse < dur]
    if kind in ("charleston", "tresillo"):
        hits = [0.0, 1.5] if kind == "charleston" else [0.0, 1.5, 3.0]
        hits = [h for h in hits if h < dur]
        return [(h, v, (hits[i + 1] if i + 1 < len(hits) else dur) - h, 1.0 if i == 0 else 0.9) for i, h in enumerate(hits)]
    step = pulse / 2
    n = max(1, int(round(dur / step)))
    if kind == "arp-up":
        seq = list(v)
    elif kind == "arp-updown":
        seq = list(v) + list(v[-2:0:-1])
    else:  # alberti：低 高 中 高
        seq = [v[0], v[-1], v[len(v) // 2] if len(v) > 2 else v[0], v[-1]]
    return [(i * step, (seq[i % len(seq)],), min(step * 1.8, dur - i * step), 1.0 if i % len(seq) == 0 else 0.84) for i in range(n)]


# ------------------------------------------------------------------ 贝斯
BASS_LO, BASS_HI = 28, 55
BASS_TABLES = {  # (拍位, 角色, 时值)，单位四分音符，按 4 个四分音符一小节写。R 根 5 五音 8 高八度 3 三音 P 经过音 A 靠近下一个根音
    "octave": [(0, "R", 0.5), (0.5, "8", 0.5), (1, "R", 1), (2, "R", 0.5), (2.5, "5", 0.5), (3, "R", 0.5), (3.5, "A", 0.5)],
    "octave-bounce": [(b + o, r, 0.45) for b in range(4) for o, r in ((0, "R"), (0.5, "8"))],
    "syncopated": [(0, "R", 1), (1.5, "5", 0.5), (2, "R", 1), (3.5, "A", 0.5)],
    "tresillo": [(0, "R", 1.5), (1.5, "5", 1.5), (3, "R", 1)],
    "walking": [(0, "R", 1), (1, "P", 1), (2, "5", 1), (3, "A", 1)],
    "offbeat": [(b + 0.5, "R", 0.45) for b in range(4)],
    "sub808": [(0, "R", 3.5), (3.5, "A", 0.5)],
    "late16": [(0, "R", 0.75), (1.25, "R", 0.5), (2.25, "R", 0.5), (3.25, "R", 0.5)],
    "rnb": [(0, "R", 1), (1, "P", 0.5), (1.5, "3", 0.5), (2, "5", 1), (3, "A", 1)],
    "tumbao": [(1.5, "5", 1.5), (3, "N", 1)],
}
BASS_EXTRA = tuple(BASS_TABLES) + ("pedal-tonic", "pedal-dominant")
APPROACHES = ("none", "chromatic", "step", "dominant", "auto")


def fit_range(p: int, lo: int = BASS_LO, hi: int = BASS_HI) -> int:
    while p < lo:
        p += 12
    while p > hi:
        p -= 12
    return p


def approach_note(cur: int, nxt: int, how: str, scale: list[int]) -> int:
    """进下一个根音之前的那个音（音高写成贴着 nxt 的绝对音高）。"""
    if how == "auto":
        d = abs((nxt - cur + 6) % 12 - 6)
        how = "none" if d == 0 else "chromatic" if d <= 4 else "step" if d == 5 else "dominant"
    if how == "none":
        return cur
    if how == "chromatic":
        return nxt - 1
    if how == "dominant":
        return nxt - 5
    return nxt - (1 if (nxt - 1) % 12 in scale else 2)


def bass_events(kind: str, ch: dict, base: int, dur: float, nxt: int | None, approach: str, scale: list[int]) -> list[tuple[float, int, float, float]]:
    iv = ch["intervals"]
    third = next((i for i in iv if i in (3, 4)), next((i for i in iv if i in (5, 2)), 4))
    fifth = next((i for i in iv if i in (7, 6, 8)), 7)
    out = []
    for q, role, d in BASS_TABLES[kind]:
        if q >= dur - 1e-9:
            break
        p = {"R": base, "8": base + 12, "5": base + fifth, "3": base + third}.get(role)
        if role == "N":        # 拉丁 tumbao：第四拍提前踩下一个和弦的根音
            p = nxt if nxt is not None else base
        elif role == "P":
            t = base + third
            p = next((x for x in range(base + 1, t) if x % 12 in scale), t)
        elif role == "A":
            p = approach_note(base, nxt, approach, scale) if nxt is not None else base + fifth
        out.append((q, p, min(d, dur - q) * (0.98 if d >= 1 else 0.92), 1.0 if q == 0 else 0.88))
    return out


# ------------------------------------------------------------------ 鼓
GM_DRUM = {"kick": 36, "snare": 38, "clap": 39, "rim": 37, "hat": 42, "ohat": 46, "pedal": 44, "ride": 51, "crash": 49, "splash": 55,
           "tom": 45, "tom_lo": 45, "tom_mid": 47, "tom_hi": 50, "cowbell": 56, "bell": 53, "tamb": 54, "cabasa": 69, "shaker": 82, "maracas": 70,
           "claves": 75, "conga": 63, "conga_lo": 64, "bongo": 60, "bongo_lo": 61, "timbale": 65, "agogo": 67, "guiro": 73, "triangle": 81,
           "woodblock": 76, "woodblock_lo": 77, "surdo": 41, "perc": 76, "snap": 39, "brush": 38}
ALIAS = {"a": "woodblock", "b": "woodblock_lo", "bass": "surdo", "slap": "rim", "scraper": "guiro", "llamador": "conga", "caixa": "snare", "accent": "kick",
         "chord": "clap", "example": "perc", "prep": "perc", "hat_roll": "hat", "ghost_snare": "snare"}    # 原子库里用过的别的行名
UNIT_Q = {"4th": 1.0, "quarter": 1.0, "beat": 1.0, "matra": 1.0, "16th-quintuplet": 0.2, "8th": 0.5, "16th": 0.25, "32nd": 0.125, "8th-triplet": 1 / 3, "16th-triplet": 1 / 6}
DRUM_VEL = {"kick": 100, "snare": 96, "clap": 94, "hat": 64, "ohat": 74, "ride": 72, "rim": 80}   # 待确认假设
ACCENT, GHOST = 1.18, 0.45                                                                         # 待确认假设
PATTERNS = {
    "backbeat": {"kick": "x.......x.x.....", "snare": "....X.......X...", "hat": "x.x.x.x.x.x.x.x."},
    "four-floor": {"kick": "X...X...X...X...", "clap": "....x.......x...", "ohat": "..x...x...x...x."},
    "half-time": {"kick": "X.........x.....", "snare": "........X.......", "hat": "x.x.x.x.x.x.x.x."},
    "boom-bap": {"kick": "X......x..x.....", "snare": "....X.......X...", "hat": "x.x.x.x.x.x.x.x."},
    "dembow": {"kick": "X...x...X...x...", "snare": "...x..x....x..x.", "hat": "x.x.x.x.x.x.x.x."},
    "bossa": {"kick": "x.....x.x.....x.", "rim": "x..x..x...x..x..", "hat": "x.x.x.x.x.x.x.x."},
    "trap": {"kick": "X.....x...x.....", "snare": "........X.......", "hat": "xxxxxxxxxxxxxxxx"},
    "train": {"kick": "x...x...x...x...", "snare": "gxXxgxXxgxXxgxXx"},
    "shuffle": {"unit": "8th-triplet", "kick": "X.....X.....", "snare": "...X.....X..", "hat": "x.xx.xx.xx.x"},
    "six-eight": {"meter": "6/8", "unit": "8th", "kick": "X.....", "snare": "...X..", "hat": "xxxxxx"},
    "waltz": {"meter": "3/4", "unit": "8th", "kick": "X.....", "snare": "..x.x.", "hat": "x.x.x."},
}


def euclid(hits: int, steps: int, rotation: int = 0) -> str:
    """欧几里得节奏：euclid(3, 8) -> 'x..x..x.'"""
    if steps <= 0 or not 0 <= hits <= steps:
        raise ValueError(f"欧几里得节奏要 0 ≤ 击数 ≤ 格数：{hits}, {steps}")
    pat = ["x" if (i * hits) % steps < hits else "." for i in range(steps)]
    r = rotation % steps
    return "".join(pat[r:] + pat[:r])


def _mid(x) -> float:
    return (float(x[0]) + float(x[-1])) / 2 if isinstance(x, (list, tuple)) else float(x)


def drum_spec(raw, atom_params=None) -> dict:
    """段落的 drums 字段 -> {rows: {件: (网格, 单位)}, swing, swing_unit, offset_ms, vel, humanize, warnings}。
    raw 可以是内置型的名字，或映射：pattern / from_atom / rows / unit / swing_pct / swing_unit / offset_ms / vel / humanize。"""
    spec = {"rows": {}, "offset_ms": {}, "vel": {}, "swing": None, "swing_unit": None, "humanize": None, "bars": 1, "warnings": []}
    if isinstance(raw, str):
        raw = {"pattern": raw}
    if not isinstance(raw, dict):
        raise ValueError(f"drums 要写内置型的名字或映射：{raw!r}")

    def take(src: dict, unit: str) -> None:
        unit = str(src.get("unit", unit))
        for k, v in src.items():
            name = k[5:] if k.startswith("grid_") else k
            if k == "grid":
                name = "perc"
            elif not k.startswith("grid_") and src is not rows:
                continue
            if name in ("note", "source", "unit", "bars", "meter", "vocal_chop") or name.startswith("unit_"):
                continue
            if isinstance(v, dict) and "hits" in v:
                v = euclid(int(v["hits"]), int(v["steps"]), int(v.get("rotation", 0)))
            if not isinstance(v, str):
                continue
            u = str(src.get(f"unit_{name}", unit))
            if u not in UNIT_Q:
                spec["warnings"].append(f"鼓行 {name}: 不认识的单位 {u}，跳过")
                continue
            m = re.match(r"^(.*?)_(?:32|16t|8t)$", name)
            inst = m.group(1) if m else ALIAS.get(name, name)
            if name.endswith("_accented"):                                      # 同一件带重音的写法：代替平的那一行，不叠两遍
                inst = ALIAS.get(name[:-9], name[:-9])
                spec["rows"].pop(name[:-9], None)
            elif spec["rows"].get(f"{name}_accented"):
                continue
            if name == "alt" or re.fullmatch(r"[\d_]+", name) and name != "808":    # 同一条原子的另几种分法，不是同时响的几件：只取第一种
                if spec["rows"]:
                    continue
                inst = "perc"
            if inst not in GM_DRUM and inst != "808":
                spec["warnings"].append(f"鼓行 {name}: 不认识这件，按 perc 排")
                inst = "perc"
            spec["rows"][name] = (inst, re.sub(r"[|\s]", "", v), u)

    rows: dict = {}
    if raw.get("pattern"):
        if raw["pattern"] == "none":
            return spec
        if raw["pattern"] not in PATTERNS:
            raise ValueError(f"没有这个鼓型 {raw['pattern']!r}（可用: {', '.join(PATTERNS)}）")
        rows = dict(PATTERNS[raw["pattern"]])
        rows.pop("meter", None)
        take(rows, "16th")
    if raw.get("from_atom"):
        p = atom_params or {}
        rows = {}
        take(p, "16th")
        if not spec["rows"]:
            raise ValueError(f"原子 {raw['from_atom']} 的 params 里没有网格")
        for k in ("swing_pct", "swing_unit", "offset_ms", "vel", "humanize"):
            if k in p and k not in raw:
                raw = {**raw, k: p[k]}
    if raw.get("rows"):
        rows = dict(raw["rows"])
        take(rows, str(raw.get("unit", "16th")))
    if raw.get("swing_pct") is not None:
        spec["swing"] = _mid(raw["swing_pct"])
    spec["swing_unit"] = raw.get("swing_unit")
    spec["offset_ms"] = {k: _mid(v) for k, v in (raw.get("offset_ms") or {}).items()}
    spec["vel"] = {k: _mid(v) for k, v in (raw.get("vel") or {}).items() if k in ("accent", "normal", "ghost")}
    spec["humanize"] = raw.get("humanize")
    return spec


def drum_events(spec: dict, bars: int, bar_q: float, fill: str = "none", crash: bool = False) -> list[tuple[float, str, int, float, float]]:
    """-> [(起点, 件, GM 音, 时值, 力度)]，单位四分音符；808 行的 GM 音给 -1，由贝斯通道接。"""
    total = bars * bar_q
    ev = []
    for name, (inst, grid, unit) in spec["rows"].items():
        if not grid:
            continue
        u = UNIT_Q[unit]
        base = DRUM_VEL.get(inst, 72)
        for i in range(int(round(total / u))):
            c = grid[i % len(grid)]
            if c in ".-_":
                continue
            v = spec["vel"].get("accent", base * ACCENT) if c == "X" else spec["vel"].get("ghost", base * GHOST) if c in "gG" else spec["vel"].get("normal", base)
            it = "ohat" if inst == "hat" and c in "oO" else inst
            ev.append([i * u, it, GM_DRUM.get(it, -1), min(0.125, u), v])
    if fill == "stop":
        cut = total - 1.0
        ev = [e for e in ev if e[0] < cut - 1e-9]
    elif fill == "last-bar":
        cut = total - bar_q / 2
        ev = [e for e in ev if e[0] < cut - 1e-9 or e[1] == "kick"]
        n = int(round(bar_q / 2 / 0.25))
        toms = ["snare", "snare", "tom_hi", "tom_hi", "tom_mid", "tom_mid", "tom_lo", "tom_lo"]
        ev += [[cut + i * 0.25, toms[i * len(toms) // n], GM_DRUM[toms[i * len(toms) // n]], 0.125, 78 + 30 * i / n] for i in range(n)]
    elif fill != "none":
        raise ValueError(f"fill 只能是 none / last-bar / stop：{fill!r}")
    if crash and ev:
        ev.append([0.0, "crash", GM_DRUM["crash"], 1.0, 98])
    ev.sort(key=lambda e: (e[0], e[2]))
    hats = [e for e in ev if e[1] in ("hat", "ohat", "pedal")]     # 开镲响到下一个镲为止
    for a, b in zip(hats, hats[1:] + [None]):
        if a[1] == "ohat":
            a[3] = max(0.1, min(1.0, (b[0] if b else total) - a[0]))
    return [tuple(e) for e in ev]


# ------------------------------------------------------------------ 摇摆与人性化
def swing_warp(q: float, pct: float, unit_q: float) -> float:
    """把直的时间位置映到摇摆后的位置：每两格一对，前一格占 pct%。50 = 不变。"""
    if pct == 50:
        return q
    pair = 2 * unit_q
    k = int(q // pair)
    p = q - k * pair
    s = pct / 100.0
    return k * pair + (p * 2 * s if p <= unit_q else pair * s + (p - unit_q) * 2 * (1 - s))


class Human:
    """力度和时间的小偏差。固定种子，同一份计划每次出来一样。时间偏差带惯性，不是白噪声（系数是待确认假设）。"""

    def __init__(self, amount, seed: int = 1):
        self.rng = random.Random(seed)
        self.drift: dict = {}
        if isinstance(amount, dict):
            self.vel, self.ms, self.scale = float(amount.get("vel", 0)), float(amount.get("ms", 0)), 0.0
        else:
            self.scale = max(0.0, min(1.0, float(amount or 0)))
            self.vel = self.ms = 0.0
        self.on = bool(self.vel or self.ms or self.scale)

    def __call__(self, part: str, lock_time: bool = False) -> tuple[float, float]:
        """-> (力度加减, 毫秒加减)"""
        if not self.on:
            return 0.0, 0.0
        if self.scale:
            d = 0.7 * self.drift.get(part, 0.0) + self.rng.gauss(0, 1)
            self.drift[part] = d
            return self.rng.gauss(0, 6 * self.scale), 0.0 if lock_time else self.scale * (2 * d + self.rng.gauss(0, 3))
        return self.rng.uniform(-self.vel, self.vel), 0.0 if lock_time else self.rng.uniform(-self.ms, self.ms)


# ------------------------------------------------------------------ lead sheet 文本
SIGNS = {"dc": "DC", "ds": "DS", "segno": "Segno", "s": "Segno", "fine": "Fine", "fi": "Fine", "tocoda": "ToCoda", "2q": "ToCoda",
         "coda": "Coda", "q": "Coda", "dc.fine": "DC.Fine", "ds.fine": "DS.Fine", "dc.coda": "DC.Coda", "ds.coda": "DS.Coda"}
_IREAL = [(r"^\^7|^\^$", "maj7"), (r"^\^9", "maj9"), (r"^\^13", "maj13"), (r"^-\^7", "mmaj7"), (r"^h7?|^ø7?", "m7b5"), (r"^o7", "dim7"), (r"^o$", "dim"), (r"^-", "m")]


def sheet_chord(tok: str) -> str:
    """iReal 写法 -> 本脚本认的和弦名：D-7 -> Dm7，F^7 -> Fmaj7，Eh7 -> Em7b5。"""
    m = re.match(r"^([A-G][#b♯♭]?)([^/]*)(/.*)?$", tok)
    if not m:
        return tok
    q = m.group(2)
    for pat, rep in _IREAL:
        if re.search(pat, q):
            q = re.sub(pat, rep, q, count=1)
            break
    return m.group(1) + q + (m.group(3) or "")


def parse_sheet(text: str) -> dict:
    """lead sheet 文本 -> 和声计划。头部可写 title: / bpm: / key: / mode: / meter:；[段名] 开新段；其余按 | 分小节。
    `|:` `:|` 反复，小节开头的 1 2 是房子，% 重复上一小节，(DC) (DS) (Segno) (Fine) (ToCoda) (Coda) 是跳转。"""
    plan: dict = {"bpm": 100, "meter": "4/4", "key": "C", "mode": "major"}
    bars: list[dict] = []
    name = "A"
    for raw in text.splitlines():
        ln = raw.strip()
        if not ln or ln.startswith("//"):
            continue
        m = re.match(r"^(title|bpm|key|mode|meter)\s*:\s*(.+)$", ln, re.I)
        if m:
            k = m.group(1).lower()
            plan[k] = float(m.group(2)) if k == "bpm" else m.group(2).strip()
            continue
        m = re.match(r"^\[(.+)\]$", ln)
        if m:
            name = m.group(1).strip()
            continue
        parts = ln.split("|")
        if parts and not parts[0].strip():
            parts = parts[1:]
        if parts and not parts[-1].strip():
            parts = parts[:-1]
        for p in parts:
            toks = []
            b = {"body": [], "start": False, "end": False, "house": None, "signs": [], "section": name}
            p = p.strip()
            if p.startswith(":"):
                b["start"], p = True, p[1:]
            if p.endswith(":"):
                b["end"], p = True, p[:-1]
            toks = p.replace("(", " (").replace(")", ") ").split()
            if toks and re.fullmatch(r"[1-9]\.?", toks[0]):
                b["house"] = int(toks[0][0])
                toks = toks[1:]
            for t in toks:
                if t.startswith("(") and t.endswith(")"):
                    s = SIGNS.get(t[1:-1].lower().replace(" ", ""))
                    if not s:
                        raise ValueError(f"看不懂的记号 {t}")
                    b["signs"].append(s)
                elif t in ("%", "x"):
                    if not bars:
                        raise ValueError("第一小节不能写 %")
                    b["body"] = list(bars[-1]["body"])
                else:
                    b["body"].append(sheet_chord(t))
            bars.append(b)
    if not bars:
        raise ValueError("谱里没有小节")
    order = expand(bars)
    secs: list[dict] = []
    for i in order:
        b = bars[i]
        if not secs or secs[-1]["name"] != b["section"] or secs[-1]["_last"] >= i:
            secs.append({"name": b["section"], "bars": 0, "chords": [], "_last": -1})
        s = secs[-1]
        s["bars"] += 1
        s["chords"].append(" ".join(b["body"]) or "-")
        s["_last"] = i
    seen: dict[str, int] = {}
    for s in secs:
        s.pop("_last")
        seen[s["name"]] = seen.get(s["name"], 0) + 1
        if seen[s["name"]] > 1:
            s["name"] += f" ({seen[s['name']]})"
    plan["sections"] = secs
    return plan


def expand(bars: list[dict], limit: int = 2000) -> list[int]:
    """反复、房子、D.C. / D.S. / Fine / Coda -> 实际演奏的小节下标。"""
    out: list[int] = []
    i, passes, jumped = 0, {}, False    # jumped: False / True / "Coda"
    start_of = {}
    st = 0
    for k, b in enumerate(bars):
        if b["start"]:
            st = k
        start_of[k] = st
        if b["end"] and not (k + 1 < len(bars) and bars[k + 1]["house"]):
            st = k + 1
    seg = next((k for k, b in enumerate(bars) if "Segno" in b["signs"]), 0)
    coda = next((k for k, b in enumerate(bars) if "Coda" in b["signs"]), None)
    while i < len(bars):
        if len(out) > limit:
            raise ValueError("反复记号展开超过 2000 小节，检查有没有配错")
        b = bars[i]
        if b["house"]:
            n = passes.get(start_of[i], 0) + 1
            if jumped:
                n = max(x["house"] or 0 for k, x in enumerate(bars) if start_of[k] == start_of[i])
            if b["house"] != n:
                j = next((k for k in range(i + 1, len(bars)) if bars[k]["house"] == n and start_of[k] == start_of[i]), None)
                if j is not None:
                    i = j
                    b = bars[i]
        out.append(i)
        s = b["signs"]
        if jumped and "Fine" in s:
            break
        if jumped == "Coda" and "ToCoda" in s and coda is not None:
            i, jumped = coda, True
            continue
        if b["end"] and not jumped:
            st0 = start_of[i]
            done = passes.get(st0, 0)
            houses = [x["house"] for k, x in enumerate(bars) if start_of[k] == st0 and x["house"]]
            want = max(houses) - 1 if houses else 1
            if done < want:
                passes[st0] = done + 1
                i = st0
                continue
        jump = next((x for x in s if x[:2] in ("DC", "DS")), None)
        if jump and not jumped:
            jumped = "Coda" if jump.endswith("Coda") or (coda is not None and not jump.endswith("Fine")) else True
            i = 0 if jump.startswith("DC") else seg
            continue
        i += 1
    return out
