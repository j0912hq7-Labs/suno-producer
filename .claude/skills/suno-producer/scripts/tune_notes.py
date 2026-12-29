"""tune_notes.py — 逐音修音：切音、定每个音的中心和目标、决定修不修、只重做要修的那几个音（2026-12-28）。

给 fx_space.pitch_correct（method: note / track）和 vocal_chain.py（--tune、--notes-table）用。没有自己的命令。

分五步
  1. 切音     把基频曲线切成音符。维特比动态规划：每 25 音分一个状态，换音要付固定的代价，所以颤音、抖动不会切碎，
              差半个音的相邻两个音能分开。太短又站不稳的一截（滑音、装饰音）并进旁边的音；重音起头的地方允许切开同音反复。
  2. 音中心   一个音唱在哪：汉宁窗加权的中位数，两头滑进滑出的地方少算。
  3. 目标音   整条一起选，候选是上下的半音。代价：离得远、调外、长音不在和弦上、跳得别扭。
              有旋律 MIDI 就听它的。第一名和第二名差不多就是拿不准，不修。唱准的音有一半以上不在调里的那一段（多半转调了）不看调。
  4. 修不修   够准的不动；差太多当作故意的不动；有方向的弯音、落点是准的不动；太短、测不稳的不动。每个音都写理由。
  5. 重做     只对要修的音做基音同步叠加，共振峰不动。一个音只有一个修正量，颤音和滑音原样留着；别的样本一个都不改。

规矩：拿不准就不修。真人声里大多数音本来就准，修坏比漏修更糟。
阈值在 references/post/tune-notes.yaml，都是待确认假设。测音高用 fx_space.track_f0；修完用 pitch_probe（频谱法）复测，两把尺子互不相干。

思路来源（公式和代码都是自己写的）：切音的代价结构、每次换气后修正从零开始，来自 synkopa（AGPL-3.0，只借思路，没有抄代码）；
加权中位数当音中心，来自 BERT-APC 论文；目标音的四项代价来自 MIDIBack；小而有方向的弯音不修，来自 Mahogany（MIT）。
"""
from __future__ import annotations

import functools
import math
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

CONFIG = Path(__file__).resolve().parent.parent / "references" / "post" / "tune-notes.yaml"
NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
MORE = "可以先拆开或去混响：`sp.py vocal-models split` 或 `sp.py vocal-models dereverb`。"


class TuneError(ValueError):
    """参数、表格或输入有误。"""


@functools.lru_cache(maxsize=4)
def _load(path: str) -> dict:
    import yaml

    d = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    if d.get("schema") != "suno-tune-notes/1":
        raise TuneError(f"{path} 的 schema 不认识: {d.get('schema')}")
    return {k: {n: v["value"] for n, v in g.items()} for k, g in d.items() if isinstance(g, dict)}


def config(**over) -> dict:
    """阈值。over 写 组__名字=数，测试里改一个数用。"""
    c = {k: dict(v) for k, v in _load(str(CONFIG)).items()}
    for k, v in over.items():
        g, n = k.split("__")
        c[g][n] = v
    return c


def note_name(midi: float) -> str:
    m = int(round(midi))
    return f"{NAMES[m % 12]}{m // 12 - 1}"


# ===================================================================================== 八度核对
def _presence(x: np.ndarray, sr: int, t: np.ndarray, f0: np.ndarray, g: dict) -> dict[str, np.ndarray]:
    """每帧几样数（dB，0–25）：
    N[:, m]  不是 m 的倍数的那些谐波，平均高出底噪多少；M[:, m] 是 m 的倍数的那些
    half     两个谐波正中间有没有峰（有 = 认高了一倍）；third 三等分的地方有没有峰（有 = 认高了两倍）"""
    m = x if x.ndim == 1 else x.mean(axis=1)
    q = max(1, int(sr // 11000))
    v, fs = (signal.resample_poly(m, 1, q) if q > 1 else m), sr / q
    size = int(g["window_s"] * fs) // 2 * 2
    nf = 1 << int(math.ceil(math.log2(fs / 2.5)))
    df = fs / nf
    big, n = int(g["max_multiple"]), t.size
    out = {"N": np.full((n, big + 1), np.nan), "M": np.full((n, big + 1), np.nan), "half": np.full(n, np.nan), "third": np.full(n, np.nan)}
    ok = np.flatnonzero(np.isfinite(f0))
    if not ok.size:
        return out
    pad = np.concatenate([np.zeros(size // 2), v, np.zeros(size + 2)])
    view = np.lib.stride_tricks.sliding_window_view(pad, size)
    at = np.minimum(np.round(t[ok] * fs).astype(np.int64), view.shape[0] - 1)
    win = np.hanning(size)
    for s in range(0, ok.size, 1024):
        i = ok[s: s + 1024]
        P = np.abs(np.fft.rfft(view[at[s: s + 1024]] * win, nf, axis=1)) ** 2
        cum = np.cumsum(np.pad(P, ((0, 0), (1, 0))), axis=1)
        F, rows = f0[i], np.arange(i.size)

        def at_(mult):  # F 的 mult 倍处 ±12 Hz 里的功率，dB
            pos = F * mult
            a = np.clip(np.round((pos - 12) / df).astype(np.int64), 0, P.shape[1] - 1)
            b = np.clip(np.round((pos + 12) / df).astype(np.int64) + 1, 1, P.shape[1])
            return 10 * np.log10(cum[rows, b] - cum[rows, a] + 1e-14)

        def avg(z, w):
            return np.where(w.any(axis=1), (z * w).sum(axis=1) / np.maximum(w.sum(axis=1), 1), np.nan)

        k = np.arange(1, max(2, int(g["top_hz"] / F.min())) + 1)
        line = np.stack([at_(j) for j in k], axis=1)
        mid = np.stack([at_(j - 0.5) for j in range(1, k.size + 2)], axis=1)
        live = F[:, None] * k <= g["top_hz"]
        up = np.clip(line - np.maximum(mid[:, :-1], mid[:, 1:]), 0, 25)
        for m_ in range(2, big + 1):
            out["N"][i, m_], out["M"][i, m_] = avg(up, live & (k % m_ != 0)), avg(up, live & (k % m_ == 0))
        few = np.arange(1, 7)
        w = F[:, None] * (few - 0.5) <= g["top_hz"]
        quarter = np.stack([np.maximum(at_(j - 0.75), at_(j - 0.25)) for j in few], axis=1)
        out["half"][i] = avg(np.clip(mid[:, :6] - quarter if mid.shape[1] >= 6 else np.stack([at_(j - 0.5) for j in few], axis=1) - quarter, 0, 25), w)
        lo = np.stack([at_(j - 2 / 3) - np.maximum(at_(j - 5 / 6), at_(j - 0.5)) for j in few], axis=1)
        hi = np.stack([at_(j - 1 / 3) - np.maximum(at_(j - 0.5), at_(j - 1 / 6)) for j in few], axis=1)
        out["third"][i] = avg((np.clip(lo, 0, 25) + np.clip(hi, 0, 25)) / 2, w)
    return out


def fix_octaves(x, sr: int, t: np.ndarray, f0: np.ndarray, cfg: dict | None = None) -> tuple[np.ndarray, int]:
    """改正基频跟踪认错的倍数，返回 (改过的 f0, 改了多少帧)。

    时域的检测器在有底噪的人声上会认成真基频的 1/2 到 1/6（三倍、五倍不是整八度，直接拿去修会修歪）。
    判断：认低了的话，只有每隔 m 个的谐波是真的，别的位置只有底噪；认高了的话，两个谐波中间还有峰。按一段连续的基频一起判。
    往上改过的段再查一遍有没有改过头。"""
    cfg = cfg or config()
    g = cfg["octave"]
    out = f0.copy()
    ok = np.isfinite(f0)
    if ok.sum() < 3:
        return out, 0
    x = np.asarray(x, dtype=np.float64)
    lf = np.where(ok, np.log2(np.where(ok, f0, 1.0)), np.nan)
    d = np.diff(np.concatenate([[0], ok.astype(np.int8), [0]]))
    parts = []
    for a, b in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
        cut = np.flatnonzero(np.abs(np.diff(lf[a:b])) > 2.0 / 12) + 1 + a
        parts += [(int(s), int(e)) for s, e in zip([a, *cut], [*cut, b])]
    step = max(1, int(round(0.01 / (t[1] - t[0]))))  # 10 毫秒看一帧就够，按段取中位数

    def look(f, which):
        z = np.full(f.size, np.nan)
        for s, e in which:
            z[s:e:step] = f[s:e:step]
        return _presence(x, sr, t, z, g)

    def med(z):
        z = z[np.isfinite(z)]
        return float(np.median(z)) if z.size else math.nan

    p, changed = look(f0, parts), []
    for s, e in parts:
        best, mult = 0.0, 1.0
        for m in range(2, int(g["max_multiple"]) + 1):
            n_, m_ = med(p["N"][s:e, m]), med(p["M"][s:e, m])
            if n_ < g["absent_db"] and m_ - n_ > max(g["contrast_db"], best) and f0[s:e].max() * m <= g["max_hz"]:
                best, mult = m_ - n_, float(m)
        if mult == 1.0:
            for key, div in (("half", 2.0), ("third", 3.0)):
                if med(p[key][s:e]) > g["half_db"] and f0[s:e].min() / div >= g["min_hz"]:
                    mult = 1.0 / div
                    break
        if mult != 1.0:
            out[s:e] *= mult
            changed.append((s, e))
    todo = [(s, e) for s, e in changed if out[s] > f0[s]]
    for _ in range(2):  # 往上改过的再查：真有那么高的话，谐波中间不该还有峰
        if not todo:
            break
        p, back = look(out, todo), []
        for s, e in todo:
            for key, div in (("half", 2.0), ("third", 3.0)):
                if med(p[key][s:e]) > g["recheck_db"] and out[s:e].min() / div >= g["min_hz"]:
                    out[s:e] /= div
                    back.append((s, e))
                    break
        todo = back
    return out, int(np.sum(ok & (np.abs(np.where(ok, out, 1.0) / np.where(ok, f0, 1.0) - 1.0) > 0.01)))


# ===================================================================================== 切音
def _box(c: np.ndarray, ok: np.ndarray, n: int) -> np.ndarray:
    """滑动平均，只算 ok 的帧，边上按剩下的帧数归一。"""
    n = max(1, int(n)) | 1
    w = ndimage.uniform_filter1d(ok.astype(float), n, mode="constant")
    return ndimage.uniform_filter1d(np.where(ok, c, 0.0), n, mode="constant") / np.maximum(w, 1e-9)


def onset_strength(x: np.ndarray, sr: int, hop_s: float, n: int) -> np.ndarray:
    """每帧“有新的字起头”的强度：各频段对数能量比 15 毫秒前涨了多少，加起来，再换成高过平时多少倍离差（z 分数）。"""
    m = x if x.ndim == 1 else x.mean(axis=1)
    q = max(1, int(sr // 16000))
    v, fs = (signal.resample_poly(m, 1, q) if q > 1 else m), sr / q
    size = int(0.02 * fs) // 2 * 2
    at = np.round(np.arange(n) * hop_s * fs).astype(np.int64)
    pad = np.concatenate([np.zeros(size), v, np.zeros(size + int(hop_s * fs) + 8)])
    fr = np.lib.stride_tricks.sliding_window_view(pad, size)[np.minimum(at + size // 2, pad.size - size)]
    p = np.abs(np.fft.rfft(fr * np.hanning(size), axis=1)) ** 2
    f = np.fft.rfftfreq(size, 1 / fs)
    edges = np.geomspace(150.0, min(7000.0, 0.45 * fs), 19)
    band = np.stack([p[:, (f >= a) & (f < b)].sum(axis=1) if ((f >= a) & (f < b)).any() else np.zeros(n) for a, b in zip(edges[:-1], edges[1:])], axis=1)
    lg = 10 * np.log10(band + 1e-9 * max(band.max(), 1e-12) + 1e-15)
    d = np.zeros(n)
    d[3:] = np.clip(lg[3:] - lg[:-3], 0, 20).mean(axis=1)
    live = lg.max(axis=1) > lg.max() - 50
    if live.sum() < 20:
        return np.zeros(n)
    med = float(np.median(d[live]))
    return (d - med) / max(1.4826 * float(np.median(np.abs(d[live] - med))), 0.15)


def _islands(f0: np.ndarray, c: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """有基频的段；中间断了不到 gap 帧、两边音高又接得上的连起来。"""
    ok = np.isfinite(f0)
    d = np.diff(np.concatenate([[0], ok.astype(np.int8), [0]]))
    runs = list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))
    out: list[tuple[int, int]] = []
    for a, b in runs:
        if out and a - out[-1][1] <= gap and abs(c[a] - c[out[-1][1] - 1]) < 1.0:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _viterbi(c: np.ndarray, w: np.ndarray, change: np.ndarray, sigma: float, step: float) -> list[tuple[int, int, float]]:
    """一段连续的浊音切成几截平的：每帧离状态多远付多少，换状态付 change[t]。返回 [(起, 止, 状态的音高)]。"""
    lo, hi = math.floor(c.min() / step) - 1, math.ceil(c.max() / step) + 1
    grid = np.arange(lo, hi + 1) * step
    emit = np.minimum((c[:, None] - grid[None, :]) ** 2 / (2 * sigma**2), 6.0) * w[:, None]
    n, s = emit.shape
    cost, back = emit[0].copy(), np.empty((n, s), dtype=np.int32)
    back[0] = np.arange(s)
    ids = np.arange(s)
    for t in range(1, n):  # 逐帧；一首三分钟的歌约两万帧浊音
        k = int(cost.argmin())
        far = cost[k] + change[t]
        stay = cost <= far
        back[t] = np.where(stay, ids, k)
        cost = np.where(stay, cost, far) + emit[t]
    path = np.empty(n, dtype=np.int64)
    path[-1] = int(cost.argmin())
    for t in range(n - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    cut = np.flatnonzero(np.diff(path)) + 1
    ends = [0, *cut.tolist(), n]
    return [(a, b, float(grid[path[a]])) for a, b in zip(ends[:-1], ends[1:])]


def centre(c: np.ndarray, ok: np.ndarray) -> float:
    """一个音唱在哪（半音）：汉宁窗加权的中位数，两头少算。

    比“中间六成的中位数”准（selftest_tune 里比过）。先平滑掉颤音再取反而更差：滑进来的那一截会被抹进站稳的部分。"""
    if ok.sum() < 3:
        return float(np.median(c[ok])) if ok.any() else float("nan")
    w = np.hanning(c.size + 2)[1:-1] * ok
    i = np.argsort(np.where(ok, c, np.inf))[: int(ok.sum())]
    cum = np.cumsum(w[i])
    return float(np.interp(0.5 * cum[-1], cum - 0.5 * w[i], c[i]))


def _steady(c: np.ndarray, ok: np.ndarray, hop: float, cfg: dict) -> bool:
    """有没有站住：找得到一截 stable_s 长、上下不超过 stable_band 的。"""
    n = max(2, int(round(cfg["segment"]["stable_s"] / hop)))
    if c.size < n:
        return False
    z = np.where(ok, c, np.nan)
    v = np.lib.stride_tricks.sliding_window_view(z, n)
    with np.errstate(invalid="ignore"):
        good = np.isfinite(v).all(axis=1)
        return bool(np.any(good & (np.where(good, v.max(axis=1) - v.min(axis=1), 9.0) <= 2 * cfg["segment"]["stable_band"])))


def segment(t: np.ndarray, f0: np.ndarray, onset: np.ndarray | None = None, cfg: dict | None = None, a4_hz: float = 440.0) -> list[dict]:
    """切音。返回按时间排的音符：{a, b 帧号, start, end 秒, island 第几段连续的浊音, centre 半音, steady}。

    f0 里 NaN 的帧是没有音高的地方。"""
    cfg = cfg or config()
    g = cfg["segment"]
    hop = float(t[1] - t[0]) if len(t) > 1 else 0.005
    with np.errstate(divide="ignore", invalid="ignore"):
        c = 69.0 + 12.0 * np.log2(f0 / a4_hz)
    fr = lambda s: max(1, int(round(s / hop)))  # noqa: E731
    out: list[dict] = []
    for k, (a, b) in enumerate(_islands(f0, c, fr(g["bridge_s"]))):
        ok = np.isfinite(c[a:b])
        z = np.interp(np.arange(b - a), np.flatnonzero(ok), c[a:b][ok])
        n = b - a
        if n * hop < g["min_note_s"]:
            out.append({"a": a, "b": b, "island": k})
            continue
        s = _box(z, np.ones(n, bool), fr(g["smooth_s"]))
        slope = np.abs(np.gradient(s)) / hop
        w = np.where(slope > g["slide_semitone_per_s"], 0.1, 1.0) * np.where(ok, 1.0, 0.3)
        change = np.full(n, float(g["change_cost"]))
        if onset is not None:
            change *= 1.0 - g["onset_discount"] * np.clip(onset[a:b] / g["onset_split_z"], 0, 1)
        seg = [[p, q, v] for p, q, v in _viterbi(s, w, change, g["sigma_semitone"], g["step_semitone"])]
        # 同音反复：字头很明显、两边音高又真的不一样，就从字头切开
        if onset is not None:
            m = fr(0.10)
            new = []
            for p, q, v in seg:
                cut = p
                o = onset[a + p: a + q]
                for i in np.argsort(-o)[:4]:
                    i = int(i)
                    if o[i] < g["onset_split_z"] or i + p - cut < m or q - (i + p) < m:
                        continue
                    left, right = slice(cut, p + i), slice(p + i, q)
                    d = centre(z[left], ok[left]) - centre(z[right], ok[right])
                    if 100 * abs(d) >= g["onset_split_cents"]:
                        new.append([cut, p + i, v])
                        cut = p + i
                        break
                new.append([cut, q, v])
            seg = new
        # 太短又站不稳的一截（滑进来、甩出去、装饰音）并进音高更近的那个邻居
        i = 0
        while len(seg) > 1 and i < len(seg):
            p, q, v = seg[i]
            if (q - p) * hop < g["merge_short_s"] and not ((q - p) * hop >= g["min_note_s"] and _steady(z[p:q], ok[p:q], hop, cfg)):
                left = abs(seg[i - 1][2] - v) if i else math.inf
                right = abs(seg[i + 1][2] - v) if i + 1 < len(seg) else math.inf
                if right <= left:
                    seg[i + 1][0] = p
                else:
                    seg[i - 1][1] = q
                seg.pop(i)
                i = max(0, i - 1)
                continue
            i += 1
        if onset is not None:  # 分界挪到附近的字头上
            m = fr(g["onset_snap_s"])
            for u, v in zip(seg[:-1], seg[1:]):
                p, q = max(u[0] + 2, v[0] - m), min(v[1] - 2, v[0] + m)
                if q > p:
                    i = int(np.argmax(onset[a + p: a + q])) + p
                    if onset[a + i] >= g["onset_snap_z"]:
                        u[1] = v[0] = i
        out += [{"a": a + p, "b": a + q, "island": k} for p, q, _ in seg]
    for v in out:
        z = c[v["a"]: v["b"]]
        ok = np.isfinite(z)
        z = np.interp(np.arange(z.size), np.flatnonzero(ok), z[ok])
        v.update(start=float(t[v["a"]]), end=float(t[v["b"] - 1] + hop), centre=centre(z, ok), steady=_steady(z, ok, hop, cfg))
    return out


# ===================================================================================== 目标音
LEAP = np.array([0, 0, 0, 0, 0, 0, 10, 0, 3, 3, 10, 15, 0], dtype=float)  # 相邻两个音隔几个半音，付多少音分：只罚三全音、六度和七度


def _chord_at(chords: list[dict] | None, a: float, b: float, floor: float) -> tuple[set, float]:
    """这个音唱的时候占得最久的和弦：返回 (和弦音的音级, 可信度)；没有、是 N、或可信度不够就是空。"""
    best, share = None, 0.0
    for c in chords or []:
        o = min(b, c["end"]) - max(a, c["start"])
        if o > share:
            best, share = c, o
    if best is None or not best.get("pcs") or float(best.get("confidence") or 0) < floor or share < 0.5 * (b - a):
        return set(), 0.0
    return set(best["pcs"]), float(best["confidence"])


def choose_targets(notes: list[dict], pcs: set[int], cfg: dict, *, chords: list[dict] | None = None, melody: list[dict] | None = None, snap: bool = False) -> None:
    """整条一起选目标音，写进每个音：target 半音整数、margin 第二名比第一名多付多少音分、by 凭什么。

    候选是上下 reach 以内的半音。代价（音分）= 离得多远 + 调外 + 长音不在和弦上 × 和弦的可信度 + 和前一个音的跳进。
    调外的音唱得准照样留着：离它 0 音分、只付调外那一项，比挪到隔壁便宜。
    snap=True 时只许落在调内（硬修音要的就是这个）。有旋律 MIDI 的地方只听旋律。free 的音（key_changes 找出来的那几段）不看调。"""
    g = cfg["target"]
    if not notes:
        return
    cand, unary = [], []
    for v in notes:
        c, d = v["centre"], v["end"] - v["start"]
        m = _melody_at(melody, v["start"], v["end"]) if melody else None
        if m is not None:
            v["by"] = "旋律"
            cand.append(np.array([m + 12.0 * round((c - m) / 12.0)]))
            unary.append(np.array([0.0]))
            continue
        k = np.arange(math.ceil(c - g["reach_semitone"]), math.floor(c + g["reach_semitone"]) + 1, dtype=float)
        inside = np.array([bool(v.get("free")) or int(x) % 12 in pcs for x in k])
        if snap and inside.any():
            k, inside = k[inside], inside[inside]
        u = 100.0 * np.abs(k - c) + np.where(inside, 0.0, g["out_of_key_cents"])
        if d >= g["chord_note_s"]:
            on, conf = _chord_at(chords, v["start"], v["end"], g["chord_min_confidence"])
            if on:
                v["chord"] = True
                u = u + g["off_chord_cents"] * conf * np.array([int(x) % 12 not in on for x in k], dtype=float)
        v["by"] = ("和弦" if v.get("chord") else "最近的半音") if v.get("free") else "和弦和调" if v.get("chord") else "调和前后音"
        cand.append(k)
        unary.append(u)
    n = len(notes)

    def step(i):  # 第 i-1 个音到第 i 个音的跳进代价，(前, 后)
        if notes[i]["start"] - notes[i - 1]["end"] > g["phrase_gap_s"]:
            return np.zeros((cand[i - 1].size, cand[i].size))
        d = np.abs(cand[i][None, :] - cand[i - 1][:, None]).astype(int)
        return g["leap_scale"] * np.where(d <= 12, LEAP[np.minimum(d, 12)], 20.0)

    fwd, bwd = [unary[0]], [np.zeros_like(unary[-1])]
    for i in range(1, n):
        fwd.append(unary[i] + (fwd[-1][:, None] + step(i)).min(axis=0))
    for i in range(n - 1, 0, -1):
        bwd.append((step(i) + (unary[i] + bwd[-1])[None, :]).min(axis=1))
    bwd.reverse()
    for v, k, f, b in zip(notes, cand, fwd, bwd):
        tot = f + b
        j = int(tot.argmin())
        v["target"] = int(round(k[j]))
        v["margin"] = float(np.partition(tot, 1)[1] - tot[j]) if tot.size > 1 else math.inf


def _melody_at(melody: list[dict], a: float, b: float) -> float | None:
    """旋律在 a–b 秒之间占得最久的那个音；盖不到一半就当没有。"""
    best, share = None, 0.0
    for m in melody:
        o = min(b, m["end"]) - max(a, m["start"])
        if o > share:
            best, share = m["midi"], o
    return float(best) if best is not None and share >= 0.5 * (b - a) else None


def key_changes(notes: list[dict], pcs: set[int], cfg: dict) -> list[dict]:
    """哪几段像是转了调：连着 change_notes 个站得稳、唱得准的音里，不在给的调里的超过 change_share；而且把调整个移几个半音，
    就装得下这一段 change_fit 以上的音（东一个西一个跑到隔壁半音的，换哪个调都装不下，不算）。返回 [{start, end, notes, out}]。

    这几段里的音记上 free，选目标音时不看调。段的两头放宽到下一个唱准的调内音：夹在中间、跑了调的音也不按老调选。
    五声、布鲁斯音阶本来就缺音，唱到缺的音不说明转调，不查。"""
    g = cfg["target"]
    sure = [i for i, v in enumerate(notes) if v["steady"] and v["end"] - v["start"] >= g["change_note_s"] and 100.0 * abs(v["centre"] - round(v["centre"])) <= g["change_near_cents"]]
    n = int(g["change_notes"])
    if len(pcs) < 7 or len(sure) < n:
        return []
    off = np.array([int(round(notes[i]["centre"])) % 12 not in pcs for i in sure])
    hot = np.flatnonzero(np.convolve(off, np.ones(n), "valid") > g["change_share"] * n + 1e-6)
    out = []
    for w in np.split(hot, np.flatnonzero(np.diff(hot) > n) + 1) if hot.size else []:
        sung = [int(round(notes[i]["centre"])) for i in sure[w[0]: w[-1] + n]]
        if max(np.mean([(p - up) % 12 in pcs for p in sung]) for up in range(1, 12)) < g["change_fit"]:
            continue
        k = w[0] + np.flatnonzero(off[w[0]: w[-1] + n])  # 窗口连起来的那一截里，调外的音
        a = 0 if w[0] == 0 else sure[k[0] - 1] + 1
        b = len(notes) if w[-1] + n == len(sure) else sure[k[-1] + 1]
        for v in notes[a:b]:
            v["free"] = True
        out.append({"start": notes[sure[k[0]]]["start"], "end": notes[b - 1]["end"] if b == len(notes) else notes[sure[k[-1]]]["end"], "notes": int(k[-1] - k[0] + 1), "out": int(k.size)})
    return out


def key_words(changes: list[dict]) -> str:
    """转调的那几段写成一句话。"""
    if not changes:
        return ""
    at = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"  # noqa: E731
    return (f"{'、'.join(at(v['start']) + '–' + at(v['end']) for v in changes)} 唱准的音里有一半以上不在给的调里，可能转调了（也可能是调给错了）：这一段没有按调选目标，只往最近的半音修。"
            "要按新调修，就用 --key 写新调、加 --dry-run 另出一张逐音表，把这一段的“目标音”和“修不修”两格都抄过来（两张表的序号一样）")


# ===================================================================================== 修不修
def _level(t: np.ndarray, z: np.ndarray, g: dict) -> float | None:
    """很短的音里的颤音绕着哪个音高转（半音）：拿一个平的加一个起伏去合，合得上、而且看得到一上一下才算；不像颤音的（站平了的、滑过去的）是 None。"""
    best = None
    for f in np.arange(g["short_low_hz"], g["short_high_hz"] + 0.01, 0.25):
        a = np.stack([np.ones(t.size), np.cos(2 * np.pi * f * t), np.sin(2 * np.pi * f * t)], axis=1)
        q = np.linalg.lstsq(a, z, rcond=None)[0]
        e = float(np.sqrt(np.mean((z - a @ q) ** 2)))
        if best is None or e < best[0]:
            best = e, float(np.hypot(q[1], q[2])), float(q[0])
    e, deep, level = best
    return level if 100.0 * deep >= g["short_deep_cents"] and e <= g["short_fit"] * deep and float(np.ptp(z)) >= g["short_seen"] * deep else None


def _wobbly(t: np.ndarray, z: np.ndarray, v: dict, g: dict, tolerance: float) -> bool:
    """很短的音里装不下整数个颤音，加权的中心会跟着峰或谷走。里面是颤音的，再按它绕着转的那个音高量一次：按它算已经够准，或者两种差得多，就是量不准。
    一路滑过去的看着像半个颤音，也会走到这里：它没有站住的地方，中心同样定不了。"""
    level = _level(t, z, g)
    if level is None:
        return False
    d = 100.0 * (level - v["target"])
    return abs(d) <= tolerance or abs(v["dev"] - d) > g["short_agree_cents"]


def _bend(c: np.ndarray, ok: np.ndarray, target: float, hop: float, cfg: dict) -> bool:
    """有方向的弯音、落点是准的：整个音朝一个方向走了一段，最后停在目标音上。这是唱法，不是跑调。"""
    g = cfg["decide"]
    n = max(1, int(round(g["bend_smooth_s"] / hop)))
    if c.size < 2 * n:
        return False
    s = _box(c, ok, n)
    s = s[n // 2: s.size - n // 2]
    tail = s[int(0.7 * s.size):]
    net = 100.0 * (float(np.median(tail)) - float(np.median(s[: max(1, int(0.15 * s.size))])))
    run = 100.0 * float(np.abs(np.diff(s)).sum())
    return abs(net) >= g["bend_cents"] and abs(net) >= g["bend_straight"] * run and 100.0 * abs(float(np.median(tail)) - target) <= g["bend_landing_cents"]


def decide(notes: list[dict], c: np.ndarray, hop: float, prm: dict, cfg: dict) -> None:
    """每个音修不修、修多少，理由写成人话。c 是每帧的音高（半音，没有的帧是 NaN）。写进 fix、shift（音分）、dev（偏多少）、why、code。"""
    g = cfg["decide"]
    snap = prm["method"] == "snap"
    floor = cfg["segment"]["min_note_s"] if snap else g["min_note_s"]
    for v in notes:
        v["dev"] = 100.0 * (v["centre"] - v["target"])
        v["fix"], v["shift"] = False, 0.0
        z = c[v["a"]: v["b"]]
        ok = np.isfinite(z)
        lim = max(prm["max_shift_cents"], g["melody_max_cents"]) if v["by"] == "旋律" else prm["max_shift_cents"]

        def no(code, why, v=v):
            v["code"], v["why"] = code, why

        if v["end"] - v["start"] < floor:
            no("短", "太短，不修")
        elif v.get("doubt", 0.0) > g["doubt_share"]:
            no("存疑", f"两个检测器对不上的占 {v['doubt']:.0%}，不修")
        elif v.get("hole", 0.0) > g["hole_s"]:
            no("存疑", f"中间有 {1000 * v['hole']:.0f} 毫秒两个检测器对不上，断开修会抖，不修")
        elif snap and abs(v["dev"]) <= lim:  # 硬修音是效果：每个音都压平，不管准不准
            v["fix"], v["shift"], v["code"], v["why"] = True, -v["dev"] * prm["strength"], "修", f"硬修音，压到{note_name(v['target'])}"
        elif not v["steady"] and abs(v["dev"]) > prm["tolerance_cents"]:
            no("不稳", "没有站住的地方，量不准，不修")
        elif abs(v["dev"]) <= prm["tolerance_cents"]:
            no("够准", "够准")
        elif abs(v["dev"]) > lim:
            no("超限", f"差 {abs(v['dev']):.0f} 音分，超过 {lim:.0f}，当作故意的，不修")
        elif v["margin"] < g["unsure_cents"]:
            no("拿不准", "目标音拿不准，不修")
        elif abs(v["dev"]) <= g["bend_max_cents"] and _bend(np.interp(np.arange(z.size), np.flatnonzero(ok), z[ok]), ok, v["target"], hop, cfg):
            no("弯音", "滑过去的弯音，落点是准的，不修")
        elif v["end"] - v["start"] < g["short_s"] and _wobbly(np.flatnonzero(ok) * hop, z[ok], v, g, prm["tolerance_cents"]):
            no("不稳", "音太短，里面一直在颤或在滑，音中心量不准，不修")
        else:
            v["fix"], v["shift"] = True, -v["dev"] * prm["strength"]
            v["code"], v["why"] = "修", f"偏{'高' if v['dev'] > 0 else '低'} {abs(v['dev']):.0f} 音分（凭{v['by']}）"


# ===================================================================================== 重做要修的音
def _smooth_step(u):
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(u, 0.0, 1.0))


def _groups(notes: list[dict]) -> list[list[dict]]:
    """要修的音里，前后脚挨着、中间不断声的连成一组；组和组之间修正从零开始。"""
    out: list[list[dict]] = []
    for v in notes:
        if not v["fix"]:
            continue
        if out and out[-1][-1]["island"] == v["island"] and v["lo"] <= out[-1][-1]["hi"] + 1:
            out[-1].append(v)
        else:
            out.append([v])
    return out


def _want(group: list[dict], c: np.ndarray, hop: float, prm: dict, cfg: dict) -> np.ndarray:
    """一组音逐帧要改多少音分（从组的第一帧开始）。每段连续的声音都从零开始修。

    note   一个音一个数，音和音之间、起头处用 speed_ms 长的弧线过渡
    track  音内的慢变化也按 1 − keep_slides 收，颤音按 1 − keep_vibrato 收，再用时间常数 speed_ms 追过去"""
    a, b = group[0]["lo"], group[-1]["hi"]
    n = b - a
    k = np.arange(n)
    if prm["method"] == "note":
        out = np.zeros(n)
        now = 0.0
        for v in group:
            w = max(g_min(cfg, hop), min(prm["speed_ms"] / 1000.0 / hop, cfg["render"]["glide_share"] * (v["hi"] - v["lo"])))
            s = v["lo"] - a
            begin = s if v is group[0] else s - w / 2
            out = np.where(k >= begin, now + (v["shift"] - now) * _smooth_step((k + 0.5 - begin) / w), out)
            now = v["shift"]
        return out
    want, vib = np.zeros(n), np.zeros(n)
    lim = prm["max_shift_cents"]
    for v in group:
        q = slice(v["lo"] - a, v["hi"] - a)
        z = c[v["lo"]: v["hi"]]
        ok = np.isfinite(z)
        z = np.interp(np.arange(z.size), np.flatnonzero(ok), z[ok])
        inner = _gauss(z, 0.080 / hop)
        flat = 100.0 * (1.0 - prm["keep_slides"]) * (v["centre"] - inner)
        m = max(1, z.size // 5)
        core = slice(m, z.size - m) if z.size > 2 * m else slice(None)
        vib[q] = 100.0 * (1.0 - prm["keep_vibrato"]) * (z - inner)
        flat = flat - (np.median((100.0 * z + flat - vib[q])[core]) - 100.0 * np.median(z[core]))  # 收掉滑动以后中段会偏，重新对准
        whole = v["shift"] / max(prm["strength"], 1e-6)
        want[q] = np.clip(whole + flat, -max(lim, abs(whole)), max(lim, abs(whole))) * prm["strength"]
    tau = max(prm["speed_ms"], 1000.0 * g_min(cfg, hop) * hop / 3.0)
    coef = math.exp(-hop * 1000.0 / tau)
    return signal.lfilter([1.0 - coef], [1.0, -coef], want) - vib * _smooth_step((k + 0.5) / g_min(cfg, hop))


def g_min(cfg: dict, hop: float) -> float:
    """最短的过渡，单位是帧。"""
    return max(1.0, cfg["render"]["min_glide_s"] / hop)


def _gauss(z: np.ndarray, sigma: float) -> np.ndarray:
    if z.size < 3:
        return z.copy()
    return ndimage.gaussian_filter1d(z, sigma, mode="constant") / ndimage.gaussian_filter1d(np.ones(z.size), sigma, mode="constant")


def _close_phase(mk: np.ndarray, corr, legato: bool, f0_hz: float, last_s: float, lean: float, sr: int, cfg: dict) -> tuple[int, np.ndarray, float]:
    """定这一组在哪个基音标记收尾、每个周期的变调比，让新旧波形在收尾处正好差整数个周期，接回去才不互相抵消。

    mk 是这一组里的基音标记，corr(样本位置, 收尾的样本位置) 给出音分，last_s 是最后一个音多长。先挑收尾点（连音可以早一点收），差的零头先摊到整个音
    （最多 body_cents），再放到最后几十毫秒的过渡里（最多 tail_cents），还不够再多摊一点（到 body_max_cents）。
    lean 是修正的方向：只拉七成的档宁可多拉几音分也不少拉；0 = 两边一样。
    返回 (收尾的标记号, 变调比, 还剩几分之几个周期没对上)。"""
    g = cfg["render"]
    n = mk.size
    mid = 0.5 * (mk[1:] + mk[:-1])
    ends = [n - 1]
    if legato:
        back = min(g["early_s"], 0.25 * last_s) * f0_hz
        ends = list(range(n - 1, max(3, int(n - 1 - back)) - 1, -1))
    best = None
    for e in ends:
        r = 2.0 ** (corr(mid[:e], mk[e]) / 1200.0)
        phi = float(r.sum()) - e
        for d in (math.floor(phi) - phi, math.ceil(phi) - phi):
            pay = abs(d) + g["early_weight"] * (n - 1 - e) / (last_s * f0_hz)  # 早收尾等于少修一截，也要付代价
            pay += g["lean_weight"] * (legato and d * lean < 0)
            if best is None or pay < best[0]:
                best = (pay, e, r, d)
    _, e, r, d = best
    t = mid[:e]
    edge = 0.02 * sr
    body = _smooth_step((t - mk[0]) / edge) * _smooth_step((mk[e] - t) / edge)
    span = max(3.0 / f0_hz, min(g["tail_s"], 0.3 * last_s)) * sr
    tail = np.sin(np.pi * np.clip((t - (mk[e] - span)) / span, 0.0, 1.0)) ** 2
    more = (g["body_max_cents"] - g["body_cents"]) * legato
    for w, lim, floor in ((body, g["body_cents"], 0.0), (tail, g["tail_cents"] if legato else g["tail_end_cents"], 0.0), (body, more, 0.08)):
        room = float(w.sum()) * (2.0 ** (lim / 1200.0) - 1.0)
        if room > 1e-9 and abs(d) > floor:
            use = float(np.clip(d, -room, room))
            r = r + w * use / w.sum()
            d -= use
    return e, r, d


def _consonants(m: np.ndarray, sr: int, a: int, b: int, hz, g: dict) -> list[tuple[int, int]]:
    """第 a–b 个样本里，夹在元音中间的短齿音、送气、爆破：返回要留原声的 [(起, 止)]。hz(秒) 给出那里的基频。

    两样都占才算：能量重心高过 keep_hz，连着 keep_min_s 以上；和前后一两个周期都不像。亮的元音重心也高，但一个周期和下一个差不多，
    那里换回原声会对不上相位，所以不能只看重心。"""
    lag = np.concatenate([np.arange(0.85, 1.155, 0.01), np.arange(1.8, 2.205, 0.01)])  # 气泡音隔两个周期才像
    a = max(1, a)
    z, blur = m[a - 1: b], lambda v: ndimage.uniform_filter1d(v, max(3, int(g["keep_window_s"] * sr)))
    hiss = blur(np.diff(z) ** 2) > np.maximum(blur(z[1:] ** 2), 1e-14) * (2 * math.sin(math.pi * g["keep_hz"] / sr)) ** 2
    d = np.diff(np.concatenate([[0], ndimage.binary_closing(hiss, np.ones(max(1, int(0.001 * sr)))).astype(np.int8), [0]]))
    out = []
    for p, q in zip(np.flatnonzero(d == 1) + a, np.flatnonzero(d == -1) + a):
        if q - p < g["keep_min_s"] * sr:
            continue
        u, like = m[p:q] - m[p:q].mean(), 0.0
        for k in np.round(np.concatenate([-lag, lag]) * sr / float(hz(0.5 * (p + q) / sr))).astype(int) + p:
            if k >= 0 and k + q - p <= m.size:
                v = m[k: k + q - p] - m[k: k + q - p].mean()
                like = max(like, float(u @ v) / math.sqrt(max(float(u @ u) * float(v @ v), 1e-30)))
        if like < g["keep_max_like"]:
            out.append((int(p), int(q)))
    return out


def render(x: np.ndarray, sr: int, plan: dict, prm: dict, cfg: dict) -> tuple[np.ndarray, dict]:
    """只重做 plan 里 fix 的音，返回 (输出, 统计)。没修的样本和 x 逐位相同；修的那一段两头各 fade_s 过渡，中间的短齿音留原声。"""
    from fx_space import _pitch_marks, _psola

    t, f0, hop = plan["t"], plan["f0"], plan["hop"]
    y = x.copy()
    groups = _groups(plan["notes"])
    stat = {"groups": len(groups), "grains": 0, "open_phase": [], "kept": 0}
    plan["applied"] = np.zeros(t.size)  # 每帧真的改了多少音分，复测时拿来比
    if not groups:
        return y, stat
    with np.errstate(divide="ignore", invalid="ignore"):
        c = 69.0 + 12.0 * np.log2(f0 / plan["a4_hz"])
    need = np.full(f0.size, np.nan)
    for k in {v["island"] for q in groups for v in q}:
        own = [v for v in plan["notes"] if v["island"] == k]
        a, b = own[0]["a"], own[-1]["b"]
        z = f0[a:b]
        ok = np.isfinite(z)
        need[a:b] = np.exp(np.interp(np.arange(b - a), np.flatnonzero(ok), np.log(z[ok])))  # 几毫秒的断点补上，标记才连得起来
    m = x.mean(axis=1)
    marks = _pitch_marks(m, sr, t, need)
    fade, edge = cfg["render"]["fade_s"] * sr, cfg["render"]["keep_edge_s"] * sr
    for q in groups:
        want = _want(q, c, hop, prm, cfg)
        a, b = t[q[0]["lo"]] * sr, (t[q[-1]["hi"] - 1] + hop) * sr
        at = np.arange(q[0]["lo"], q[-1]["hi"]) * hop * sr + t[0] * sr
        lean = float(np.sign(sum(v["shift"] * (v["hi"] - v["lo"]) for v in q))) if prm["strength"] < 0.9 else 0.0
        done = False
        for mk in marks:
            i = np.flatnonzero((mk >= a) & (mk <= b))
            if i.size < 5:
                continue
            i0, i1 = int(i[0]), int(i[-1])
            legato = i1 + 1 < mk.size and mk[i1 + 1] - mk[i1] < 2.2 * (mk[i1] - mk[i1 - 1])
            last = min(q[-1]["hi"] - q[-1]["lo"], q[-1]["hi"] - q[0]["lo"]) * hop
            glide = min(cfg["render"]["glide_s"], cfg["render"]["glide_share"] * last) * sr

            def corr(p, end, want=want, at=at, legato=legato, glide=glide):
                z = np.interp(p, at, want)
                return z * _smooth_step((end - p) / glide) if legato else z

            hz = sr * (i1 - i0) / (mk[i1] - mk[i0])
            e, r, left = _close_phase(mk[i0: i1 + 1], corr, legato, hz, min(last, (mk[i1] - mk[i0]) / sr), lean, sr, cfg)
            lo_i, hi_i = max(0, i0 - 3), min(mk.size - 1, i0 + e + 3)  # 两头各多带三个周期，变调比是 1，拿来和原声交叉
            use = mk[lo_i: hi_i + 1]
            ratio = np.ones(use.size - 1)
            ratio[i0 - lo_i: i0 - lo_i + e] = r
            mids = 0.5 * (use[1:] + use[:-1])
            s0, s1 = max(0, int(use[0]) - 4096), min(x.shape[0], int(use[-1]) + 4096)
            z, grains = _psola(x[s0:s1], sr, [use - s0], lambda p, mids=mids - s0, ratio=ratio: np.interp(p, mids, ratio))
            stat["grains"] += grains
            k = np.arange(np.searchsorted(t, mk[i0] / sr), np.searchsorted(t, mk[i0 + e] / sr))
            if e > 0:
                plan["applied"][k] = np.interp(t[k] * sr, 0.5 * (mk[i0 + 1: i0 + e + 1] + mk[i0: i0 + e]), 1200.0 * np.log2(r))
            stat["open_phase"].append(round(abs(left), 3))
            p0, p1 = int(math.ceil(mk[i0])), int(mk[i0 + e])
            at_ = np.arange(p0, p1)
            w = min(fade, (p1 - p0) / 2.0)
            mix = (_smooth_step((at_ + 1 - p0) / w) * _smooth_step((p1 - at_) / w))[:, None]
            for u0, u1 in _consonants(m, sr, p0, p1, lambda s_: np.interp(s_, t[q[0]["lo"]: q[-1]["hi"]], need[q[0]["lo"]: q[-1]["hi"]]), cfg["render"]):
                mix *= (1.0 - _smooth_step((at_ + 1 - u0) / edge) * _smooth_step((u1 - at_) / edge))[:, None]
                stat["kept"] += 1
            y[p0:p1] = x[p0:p1] + mix * (z[p0 - s0: p1 - s0] - x[p0:p1])
            done = True
        for v in q:
            v["done"] = done
            if not done:
                v.update(fix=False, code="没标记", why="基音标记不够，没有修")
    return y, stat


# ===================================================================================== 第二个检测器
def second_opinion(x: np.ndarray, sr: int, log=None) -> tuple[dict | None, str]:
    """用 SwiftF0（独立环境 .venv-post）再量一遍基频，返回 ({t, hz, conf}, 说明)。只量音高，不碰音频。

    环境不在、跑不成都不报错：返回 (None, 为什么)，后面照常用一个检测器。"""
    import json
    import tempfile

    import soundfile as sf
    from studio_tools import run_external, tool

    py = tool("post_python")
    if py is None:
        return None, "没有装第二个检测器（.venv-post），投票跳过了"
    if log:
        log("第二个检测器再量一遍 …")
    try:
        with tempfile.TemporaryDirectory(prefix="tune-") as d:
            w, j, o = Path(d) / "voice.wav", Path(d) / "job.json", Path(d) / "f0.npz"
            sf.write(str(w), np.asarray(x).mean(axis=1).astype(np.float32), sr, subtype="FLOAT")
            j.write_text(json.dumps({"task": "f0", "audio": str(w), "out": str(o)}), encoding="utf-8")
            run_external([py, "-I", Path(__file__).resolve().parent / "tune_worker.py", j], timeout=900)
            with np.load(o) as z:
                got = {k: z[k] for k in ("t", "hz", "conf")}
        if not got["t"].size or not got["t"].size == got["hz"].size == got["conf"].size:
            return None, "第二个检测器什么都没量到，投票跳过了"
        return got, "用第二个检测器（SwiftF0）核对过，对不上的音不修"
    except (RuntimeError, OSError, KeyError, ValueError) as e:
        return None, f"第二个检测器没跑成，投票跳过了（{str(e).splitlines()[-1][:120] if str(e) else type(e).__name__}）"
    except Exception as e:  # noqa: BLE001  超时之类：投票是加一道保险，缺了不该让修音停下
        return None, f"第二个检测器没跑成，投票跳过了（{type(e).__name__}）"


def doubtful(t: np.ndarray, f0: np.ndarray, second: dict, cfg: dict) -> np.ndarray:
    """哪些帧两个检测器对不上：差 vote_cents 以上（差八度也算），或者第二个检测器自己没把握、给的不是数。它什么都没给就当没装，没有一帧算对不上。"""
    g = cfg["vote"]
    ok = np.isfinite(f0)
    if not np.size(second["t"]):
        return np.zeros(ok.shape, bool)
    hz = np.interp(t, second["t"], np.log2(np.maximum(second["hz"], 1.0)))
    conf = np.interp(t, second["t"], second["conf"], right=0.0)
    d = 1200.0 * np.abs(np.where(ok, np.log2(np.where(ok, f0, 1.0)), 0.0) - hz)
    with np.errstate(invalid="ignore"):
        return ok & ~((conf >= g["min_confidence"]) & (d <= g["max_cents"]))  # 反着写：NaN 不满足任何一条，算对不上


# ===================================================================================== 能不能修
def _tail_db(x: np.ndarray, sr: int, t: np.ndarray, f0: np.ndarray, notes: list[dict]) -> tuple[float | None, int]:
    """换音以后 0.11 秒，上一个音的谐波还有多响（对着新音的谐波比，dB）：干的人声在 −25 以下，混响重或几个声部叠着就高。

    只看前后脚挨着、差 1.5 到 12.5 个半音的两个音；和新音的谐波撞在一起的不算，再减掉别处同样量法的底噪。返回 (中位数, 看了几处)。"""
    m = x.mean(axis=1)
    q = max(1, int(sr // 11000))
    v, fs = (signal.resample_poly(m, 1, q) if q > 1 else m), sr / q
    size, nf = int(0.09 * fs), 8192
    win, df, got = np.hanning(size), fs / nf, []
    hop = float(t[1] - t[0]) if t.size > 1 else 0.005
    long_ = [n for n in notes if n["end"] - n["start"] >= 0.1]
    for old, new in zip(long_[:-1], long_[1:]):
        if new["start"] - old["end"] > 0.15 or new["end"] - new["start"] < 0.16 or not 1.5 <= abs(old["centre"] - new["centre"]) <= 12.5:
            continue
        at = new["start"] + 0.11
        j = int(round((at - t[0]) / hop))
        z, u = f0[max(new["a"], j - 6): min(new["b"], j + 7)], f0[max(old["a"], old["b"] - 24): max(old["a"] + 1, old["b"] - 4)]
        i = int(at * fs) - size // 2
        if z.size < 13 or not np.isfinite(z).all() or not np.isfinite(u).any() or i < 0 or i + size > v.size:
            continue
        fn, fo = float(np.median(z)), float(np.nanmedian(u))
        cum = np.concatenate([[0.0], np.cumsum(np.abs(np.fft.rfft(v[i: i + size] * win, nf)) ** 2)])

        def power(hz):
            return cum[np.minimum(np.round((hz + 7) / df).astype(int) + 1, cum.size - 1)] - cum[np.maximum(np.round((hz - 7) / df).astype(int), 0)]

        def clear(hz):  # 离新音的谐波 32 Hz 以上的
            return hz[(hz > 50) & (np.abs(hz - np.round(hz / fn) * fn) > 32)]

        k = np.arange(1, int(2600 / fo) + 1) * fo
        mine, other = clear(k), clear(np.concatenate([k - fo / 3, k + fo / 3]))
        if mine.size < 3 or other.size < 2:
            continue
        was, floor = float(power(mine).sum()), float(np.median(power(other))) * mine.size
        now = float(power(np.arange(1, int(2600 / fn) + 1) * fn).sum())
        got.append(10 * math.log10(max(was - floor, 1e-6 * now) / now) if was > 2 * floor and now > 0 else -60.0)
    return (float(np.median(got)) if got else None), len(got)


def _agree(x: np.ndarray, sr: int, t: np.ndarray, f0: np.ndarray, notes: list[dict]) -> float | None:
    """基频跟踪和频谱法有几成对得上（差 50 音分以内，按音长加权）。

    三和弦叠轨会让基频跟踪锁在几个音的公共周期上（根音的四分之一），看着像一个很稳的音；频谱法不会，所以对不上。"""
    import pitch_probe as probe

    long_ = [v for v in notes if v["end"] - v["start"] >= 0.1]
    if len(long_) < 5:
        return None
    long_ = long_[:: max(1, len(long_) // 150)]
    d = np.array([v["end"] - v["start"] for v in long_])
    at = np.concatenate([v["start"] + (v["end"] - v["start"]) * np.array([0.35, 0.5, 0.65]) for v in long_])
    ok = np.isfinite(f0)
    own = np.interp(at, t[ok], np.log2(f0[ok]))
    with np.errstate(invalid="ignore"):
        near = np.abs(1200.0 * (np.log2(probe.spectral_f0(x, sr, at)) - own)) < 50.0  # 量不出的是 NaN，算对不上
    return float((near.reshape(-1, 3).mean(axis=1) * d).sum() / d.sum())


def fit_check(x: np.ndarray, sr: int, t: np.ndarray, f0: np.ndarray, notes: list[dict], cfg: dict) -> dict:
    """这条轨能不能修：要是单声部，混响不能太重。返回 {ok, why, voiced_share, agree, tail_db}。

    看三样：唱元音的地方有几成量得到单独一个音高；基频跟踪和频谱法对不对得上；换音以后上一个音还剩多响。"""
    g = cfg["fit"]
    m = x.mean(axis=1)
    win = max(1, int(0.02 * sr))
    e = np.maximum(ndimage.uniform_filter1d(m**2, win), 0.0)  # 滑动平均的舍入误差会给出极小的负数
    d = ndimage.uniform_filter1d(np.diff(m, prepend=m[:1]) ** 2, win)
    i = np.minimum((t * sr).astype(np.int64), m.size - 1)
    e, d = e[i], d[i]
    loud = 10 * np.log10(e + 1e-14) > 10 * np.log10(np.percentile(e, 95) + 1e-14) - 25.0
    vowel = loud & (d < e * (2 * math.sin(math.pi * 2500.0 / sr)) ** 2)  # 能量重心在 2.5 kHz 以下，不是齿音
    out = {"ok": True, "why": "", "voiced_share": None, "agree": None, "tail_db": None}
    if vowel.sum() < 20:
        return dict(out, ok=False, why="唱的部分太短，没法修")
    share = float((np.isfinite(f0) & vowel).sum() / vowel.sum())
    tail, places = _tail_db(x, sr, t, f0, notes)
    agree = _agree(x, sr, t, f0, notes)
    out.update(voiced_share=round(share, 3), agree=None if agree is None else round(agree, 3), tail_db=None if tail is None else round(tail, 1))
    if share < g["min_voiced_share"]:
        out.update(ok=False, why=f"有声音的地方只有 {share:.0%} 量得到单独一个音高（线是 {g['min_voiced_share']:.0%}）：像是和声、整曲，或者混响很重。修音只做单声部的主唱。{MORE}")
    elif agree is not None and agree < g["min_agree"]:
        out.update(ok=False, why=f"两种量音高的办法只有 {agree:.0%} 对得上（线是 {g['min_agree']:.0%}）：几个声部叠在一起，或者混着伴奏、很重的混响。修音只做单声部的主唱。{MORE}")
    elif tail is not None and places >= g["min_places"] and tail > g["max_tail_db"]:
        out.update(ok=False, why=f"换音以后上一个音还剩 {tail:.0f} dB（线是 {g['max_tail_db']:.0f}）：混响太重或者几个声部叠着，修的时候尾巴会跟着变调。先去混响，或换干的主唱轨。{MORE}")
    return out


# ===================================================================================== 整条的计划
def cents_of(f0: np.ndarray, a4_hz: float) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return 69.0 + 12.0 * np.log2(f0 / a4_hz)


def make_plan(x: np.ndarray, sr: int, pcs: set[int], prm: dict, *, f0: tuple | None = None, second: dict | None = None, chords: list[dict] | None = None,
              melody=None, cfg: dict | None = None, a4_hz: float = 440.0, min_confidence: float = 0.75, check: bool = True) -> dict:
    """量、切音、定目标、决定修不修。不动音频。返回 {notes, t, f0, hop, a4_hz, fit, doubt_share, octave_frames, key_changes}。

    prm 是修音的参数：method、strength、speed_ms、keep_vibrato、keep_slides、max_shift_cents、tolerance_cents。
    second 是第二个检测器的结果（second_opinion）；没有就只靠一个检测器。
    melody 是旋律 [{start, end, midi}]，或者一个函数：给它切好的音，它返回旋律（要先对齐的时候用）。
    check=True 时，要修的音再用频谱法核对一次音高。"""
    from fx_space import track_f0

    cfg = cfg or config()
    x = np.asarray(x, dtype=np.float64)
    t, f, conf = f0 if f0 is not None else track_f0(x, sr)
    f = np.where(conf >= min_confidence, f, np.nan)
    f, moved = fix_octaves(x, sr, t, f, cfg)
    hop = float(t[1] - t[0]) if len(t) > 1 else 0.005
    notes = segment(t, f, onset_strength(x, sr, hop, t.size), cfg, a4_hz)
    c = cents_of(f, a4_hz)
    for v in notes:
        v["lo"], v["hi"] = v["a"], v["b"]
    fit = fit_check(x, sr, t, f, notes, cfg)
    bad = doubtful(t, f, second, cfg) if second is not None and np.size(second["t"]) else None
    if bad is not None:
        _vote(notes, c, bad, hop)
    changes = key_changes(notes, pcs, cfg)
    choose_targets(notes, pcs, cfg, chords=chords, melody=melody(notes) if callable(melody) else melody, snap=prm["method"] == "snap")
    decide(notes, c, hop, prm, cfg)
    for i, v in enumerate([v for v in notes if v["code"] != "短"]):  # 太短的碎片不编号，也不进逐音表
        v["no"] = i + 1
    plan = {"notes": notes, "t": t, "f0": f, "hop": hop, "a4_hz": a4_hz, "fit": fit, "octave_frames": moved, "key_changes": changes,
            "doubt_share": None if bad is None else float(bad.sum() / max(np.isfinite(f).sum(), 1))}
    if check and fit["ok"]:
        _cross_check(x, sr, plan, cfg)
    return plan


def _vote(notes: list[dict], c: np.ndarray, bad: np.ndarray, hop: float) -> None:
    """把两个检测器对不上的帧记到每个音上：不拿来算音中心；在两头的不修；doubt 是占几成，hole 是中间最长断多久。"""
    for v in notes:
        z, q = c[v["a"]: v["b"]], bad[v["a"]: v["b"]]
        ok = np.isfinite(z)
        v["doubt"] = float(q[ok].mean()) if ok.any() else 1.0
        use = np.flatnonzero(ok & ~q)
        if use.size < 5:
            v["doubt"] = 1.0
            continue
        v["centre"] = centre(np.interp(np.arange(z.size), np.flatnonzero(ok), z[ok]), ok & ~q)
        v["lo"], v["hi"] = v["a"] + int(use[0]), v["a"] + int(use[-1]) + 1
        d = np.diff(np.concatenate([[0], q[use[0]: use[-1] + 1].astype(np.int8), [0]]))
        gaps = np.flatnonzero(d == -1) - np.flatnonzero(d == 1)
        v["hole"] = float(gaps.max() * hop) if gaps.size else 0.0


def shift_plan(plan: dict, semitones: float) -> None:
    """整条已经平移过了：基频和标准音一起跟着挪，每个音离目标多远不变。"""
    r = 2.0 ** (semitones / 12.0)
    plan["f0"], plan["a4_hz"] = plan["f0"] * r, plan["a4_hz"] * r


def _core_times(v: dict, t: np.ndarray, step_s: float = 0.01) -> np.ndarray:
    a, b = t[v["lo"]], t[v["hi"] - 1]
    pad = min(0.035, 0.25 * (b - a))
    return np.arange(a + pad, b - pad, step_s)


def _cross_check(x: np.ndarray, sr: int, plan: dict, cfg: dict) -> None:
    """要修的音用频谱法再量一次：和自己的检测器差太多（认错倍数、和声串进来），就不修。把量到的音高存下来，修完再比。"""
    import pitch_probe as probe

    g, t = cfg["check"], plan["t"]
    todo = [v for v in plan["notes"] if v["fix"]]
    if not todo:
        return
    at = [_core_times(v, t) for v in todo]
    flat = np.concatenate(at)
    got = probe.cents(probe.spectral_f0(x, sr, flat), plan["a4_hz"]) / 100.0
    c = cents_of(plan["f0"], plan["a4_hz"])
    i = 0
    for v, a in zip(todo, at):
        z = got[i: i + a.size]
        i += a.size
        own = np.interp(a, t, np.interp(np.arange(t.size), np.flatnonzero(np.isfinite(c)), c[np.isfinite(c)]))
        ok = np.isfinite(z)
        d = 100.0 * float(np.median((z - own)[ok])) if ok.sum() >= max(3, 0.5 * a.size) else None
        v["probe_t"], v["probe"] = a, z
        if d is None or abs(d) > g["agree_cents"]:
            v.update(fix=False, shift=0.0, code="存疑", why="频谱法量不出这个音，不修" if d is None else f"频谱法量出来差 {abs(d):.0f} 音分，不修")


def apply(x: np.ndarray, sr: int, plan: dict, prm: dict, cfg: dict | None = None) -> tuple[np.ndarray, dict]:
    """按计划重做要修的音，再用频谱法复测：挪的和打算挪的差太多就退回那个音，去掉它重做一遍，直到剩下的都对。返回 (输出, 统计)。"""
    import pitch_probe as probe

    cfg = cfg or config()
    g, t = cfg["check"], plan["t"]
    back = 0
    while True:  # 每一轮至少退回一个音，退完就停；不能提前停，不然表里写“退回”，声音却还是修过的
        y, stat = render(x, sr, plan, prm, cfg)
        todo = [v for v in plan["notes"] if v["fix"]]
        if not todo:
            break
        at = [v["probe_t"] if "probe_t" in v else _core_times(v, t) for v in todo]
        flat = np.concatenate(at)
        new = probe.cents(probe.spectral_f0(y, sr, flat), plan["a4_hz"]) / 100.0
        old = np.concatenate([v["probe"] for v in todo]) if all("probe" in v for v in todo) else probe.cents(probe.spectral_f0(x, sr, flat), plan["a4_hz"]) / 100.0
        want = np.interp(flat, t, plan["applied"])
        wrong, i = [], 0
        for v, a in zip(todo, at):
            q = slice(i, i + a.size)
            i += a.size
            d = 100.0 * (new[q] - old[q])
            ok = np.isfinite(d)
            if ok.sum() < max(3, 0.4 * a.size):
                wrong.append((v, "修完量不出音高，退回"))
                continue
            off = float(np.median((d - want[q])[ok]))
            v["moved"], v["left"] = float(np.median(d[ok])), 100.0 * (float(np.median(new[q][ok])) - v["target"])
            if abs(off) > g["redo_cents"]:
                wrong.append((v, f"复测：打算挪 {float(np.median(want[q])):+.0f} 音分，实际 {v['moved']:+.0f}，退回"))
        for v, why in wrong:
            v.update(fix=False, shift=0.0, code="退回", why=why)
            for k in ("moved", "left", "cents"):
                v.pop(k, None)
        back += len(wrong)
        if not wrong:
            break
    stat.update(fixed=sum(v["fix"] for v in plan["notes"]), reverted=back)
    return y, stat


# ===================================================================================== 给 fx_space.pitch_correct 用的入口
def correct(x: np.ndarray, sr: int, ctx: dict, prm: dict, *, pcs: set[int], a4_hz: float, min_confidence: float, fmin_hz: float, fmax_hz: float) -> tuple[np.ndarray, dict]:
    """逐音修音。ctx["tune_plan"] 有现成的计划（vocal_chain 先做好的、或照用户改过的表）就用它，没有就现做一份。返回 (输出, 说明)。"""
    from fx_space import track_f0

    plan, said = ctx.get("tune_plan"), {}
    if plan is None:
        got = ctx.get("f0")
        got = tuple(np.asarray(v, dtype=np.float64) for v in got) if isinstance(got, (tuple, list)) and len(got) == 3 else track_f0(x.mean(axis=1), sr, fmin_hz, fmax_hz)
        if not np.any(np.isfinite(got[1]) & (got[2] >= min_confidence)):
            return x.copy(), {"applied": False, "note": "没有可信的基频"}
        plan = make_plan(x, sr, pcs, prm, f0=got, a4_hz=a4_hz, min_confidence=min_confidence)
        said = {"note": key_words(plan["key_changes"])} if plan["key_changes"] else {}  # 先做好计划的（逐音表）由做计划的那一头说
    notes = plan["notes"]
    if not plan["fit"]["ok"]:
        return x.copy(), {"applied": False, "note": plan["fit"]["why"], "notes": len(notes)}
    if not any(v["fix"] for v in notes):
        return x.copy(), {"applied": False, "note": "没有要修的音", "notes": len(notes)}
    y, stat = apply(x, sr, plan, prm)
    if not stat["fixed"]:
        return x.copy(), {"applied": False, "note": "要修的音复测都没过，全部退回", "notes": len(notes), "notes_reverted": stat["reverted"]}
    real = [v for v in notes if v["code"] != "短"]
    off, lens = np.array([abs(v["dev"]) for v in real]), np.array([v["end"] - v["start"] for v in real])
    return y, {"applied": True, "voiced_share": round(float(np.isfinite(plan["f0"]).mean()), 4), "notes": len(notes), "notes_fixed": stat["fixed"], "notes_reverted": stat["reverted"],
               "notes_over_limit": sum(v["code"] == "超限" for v in notes), "mean_abs_offset_cents": round(float(np.average(off, weights=lens)), 1),
               "notes_over_50_cents_share": round(float((off > 50).mean()), 4), "max_shift_cents": round(float(np.max(np.abs(plan["applied"]))), 1), "grains": stat["grains"], **said}
