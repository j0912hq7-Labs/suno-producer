"""instrument_upgrade.py — sp.py upgrade：给伴奏分轨叠新层，补低频、鼓、采样乐器、被截断的高频，修音质（后期层第 3 轮，2026-12-22）。

原则：新层写成新文件放在旁边，原分轨一个字节都不动；每一层能单独开关、单独退回；没有测出问题就不做，只写明原因。

用法
  sp.py upgrade <项目|分轨目录>                                量一遍，写计划，按计划做触发了的层
  sp.py upgrade <…> --what bass,drums                          只看这几类：bass、drums、replay、bandwidth、repair、all
  sp.py upgrade <…> --write-plan-only                          只写 upgrade-plan.yaml，不渲染
  sp.py upgrade <…> --plan upgrade-plan.yaml                   按改过的计划做（enabled: true 的才做）
  sp.py upgrade <…> --enable keyboard-piano --disable bass-di  点名打开、关掉某一层
  sp.py upgrade <…> --midi bass=贝斯.mid                       指定某条轨用哪个 MIDI；也可以给一个目录。不给就在项目的 inbox/ 里按文件名认
  sp.py upgrade --list-instruments                             列出能用的采样乐器和许可

输出（项目默认 06_mix/upgrade/，分轨目录默认旁边的 upgrade/）
  upgrade-plan.yaml            每一层的开关、触发原因、参数，可以改
  <角色>.layer-<名>.wav        新层，32-bit float，和原分轨同采样率、同长度；文件里已经是建议电平，和原轨一起放就是叠好的样子
  <角色>.fix-repair.wav        修过的分轨（代替原轨用，原轨还在）
  upgrade-layers.yaml          给混音引擎的清单：layers（叠加的）和 replacements（代替的）
  <角色>.hits.csv / .mid       找到的击打（只在用到鼓的层时写）
  upgrade-report.json / .md    为什么做、前后的数、没做的原因、听题
  preview/<角色>.A-original.wav、.B-upgraded.wav   最响的 25 秒，调到一样响，用来答听题（B 是这条轨做了的层全叠上）
输出不放进 05_stems：那里每个角色只能有一个文件，多出来的会让后面的命令报错。

退出码  0 完成（包括“都没触发，什么都没做”）；1 有的层渲染或处理失败；2 参数、计划或输入有误；3 要做的层缺工具或音色库。

做法和出处：合成低音的基频跟踪用 fx_space.track_f0（YIN），相位用复解调锁到原轨的基频；击打检测是分频带的对数能量通量；叠层的频段、电平、
触发线见 references/post/upgrade/recipes.yaml（多数来自 r13）。都是待确认假设，没有盲听过。算法自己写，没有抄 GPL 代码。
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import sampler_render as sr_  # noqa: E402
from fx_base import as2d, db2lin  # noqa: E402

EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_TOOL = 0, 1, 2, 3
VERSION = 1
SEED = 20261222
WHAT = ("bass", "drums", "replay", "bandwidth", "repair")
DATA = Path(__file__).resolve().parent.parent / "references" / "post" / "upgrade"
# 分轨文件的角色名 → 后期层的角色名；人声不在这个命令里动
POST_ROLE = {"bass": "bass", "drums": "drums", "percussion": "percussion", "keyboard": "keys", "piano": "keys", "guitar": "guitar", "strings": "strings",
             "woodwinds": "winds", "brass": "winds", "winds": "winds", "synth": "synth", "fx": "fx", "keys": "keys", "other": "synth"}
BUS = {"bass": "bass_bus", "drums": "drum_bus", "percussion": "drum_bus"}
OFFSET_TRUST = 0.25      # MIDI 和音频起音的互相关到这个数才算自己可信（待确认假设；参考歌的鼓是 0.43，别的轨 0.05–0.15）
MIDI_ALIAS = {"piano": "keyboard", "keys": "keyboard", "vocals": "lead_vocals"}
EPS = 1e-12


class UpgradeError(ValueError):
    """参数、计划或输入有误。"""


class NothingToDo(RuntimeError):
    """量下来不用做，或素材不适合做。不算失败。"""


# ============================================================ 小工具
def _r(v, nd: int = 2):
    return None if v is None or not math.isfinite(float(v)) else round(float(v), nd)


def _db(p: float) -> float:
    return 10.0 * math.log10(max(float(p), 1e-20))


def _lin(db: np.ndarray) -> np.ndarray:
    """一串 dB → 线性增益。"""
    return np.power(10.0, np.asarray(db, dtype=np.float64) / 20.0)


def _power_db(x) -> float:
    return _db(np.mean(np.square(x))) if np.size(x) else -200.0


def _mono(x) -> np.ndarray:
    return as2d(x).mean(axis=1)


def _bandpass(v: np.ndarray, sr: int, lo: float, hi: float, order: int = 2) -> np.ndarray:
    """零相位带通（正反各滤一遍），不挪时间。lo 或 hi 给 0 表示那一边不限。"""
    from scipy import signal

    v = np.asarray(v, dtype=np.float64)
    hi = 0.0 if hi and hi >= 0.48 * sr else hi
    kind, edge = ("band", (lo, hi)) if lo and hi else ("highpass", lo) if lo else ("lowpass", hi)
    if not lo and not hi:
        return v.copy()
    sos = signal.butter(order, edge, btype=kind, fs=sr, output="sos")
    pad = min(v.shape[0] - 1, int(3 * sr / max(lo or hi, 10.0)))
    return signal.sosfiltfilt(sos, v, axis=0, padlen=max(0, pad))


def band_db(x, sr: int, lo: float, hi: float) -> float:
    """折成单声道后这一段的平均能量，dB。"""
    return _power_db(_bandpass(_mono(x), sr, lo, hi))


def _low_change(x, layer, sr: int, hz: float = 8000.0) -> float:
    """新层在 hz 以下的能量比原轨低多少 dB（负得越多，这一段动得越少）。整段 FFT，没有滤波器的裙边。"""
    n = as2d(x).shape[0]
    k = int(hz * n / sr)
    a, b = (float(np.sum(np.square(np.abs(np.fft.rfft(as2d(v), axis=0)[:k])))) for v in (layer, x))
    return max(-160.0, 10 * math.log10(max(a, 1e-30) / max(b, 1e-30)))


def _smooth(v: np.ndarray, w: int) -> np.ndarray:
    """汉宁窗滑动平均，居中，两头不塌。"""
    from scipy import signal

    w = max(1, int(w)) | 1
    if w <= 1 or v.size < 3:
        return v
    h = np.hanning(w + 2)[1:-1]
    p = w // 2
    return signal.fftconvolve(np.pad(v, p, mode="edge"), h / h.sum(), mode="valid")[: v.size]


def _gate(mask: np.ndarray, sr: int, attack_ms: float, release_ms: float) -> np.ndarray:
    """0/1 开关 → 平滑的增益：attack_ms 内升起来，按 release_ms 放下去。"""
    from fx_core import _coef, _decay_max

    g = _decay_max(mask.astype(np.float64), _coef(sr, release_ms))
    return np.clip(_smooth(g, int(2 * attack_ms * sr / 1000)), 0.0, 1.0)


# ============================================================ 1. 低频
def bass_line(x, sr: int, notes: list[dict] | None = None, fmin: float = 28.0, fmax: float = 330.0) -> dict:
    """跟踪贝斯的基频，切成一个个音，再把原轨的基频解调出来（幅度和相位）。

    notes 可选（实际音高的 MIDI 音符，已经对好时间）：只用来纠正跳八度，音高的细节、滑音照原轨走。"""
    from fx_space import track_f0
    from scipy import ndimage, signal

    mono = _mono(x)
    n = mono.size
    t, f, c = track_f0(_bandpass(mono, sr, 0, 1000.0, 4)[:, None], sr, fmin, fmax, hop_ms=5.0)
    ok = np.isfinite(f) & (c > 0.7)
    out = {"n": n, "sr": sr, "mono": mono, "t": t, "segs": [], "voiced_ratio": round(float(ok.mean()), 3) if ok.size else 0.0}
    if ok.sum() < 20:
        return out
    lf = np.interp(np.arange(t.size), np.where(ok)[0], np.log2(f[ok]))
    d = lf - ndimage.median_filter(lf, 15, mode="nearest")
    lf = np.where(np.abs(np.abs(d) - 1.0) < 0.2, lf - np.round(d), lf)          # 只有几帧跳了八度：拉回来
    fixed = 0
    if notes:
        want = np.full(t.size, np.nan)
        for m in notes:
            want[int(m["t0"] / 0.005): int(m["t1"] / 0.005) + 1] = m["pitch"]
        have = np.isfinite(want) & ok
        if have.sum() > 20:
            w = math.log2(440.0) + (want - 69) / 12.0
            k = round(float(np.median((lf - w)[have])))                          # MIDI 整体写高或写低几个八度
            off = np.where(have, np.round(lf - w - k), 0.0)
            far = np.abs(lf - w - k - off) < 0.15
            fixed = int(np.sum((off != 0) & far))
            lf = lf - np.where(far, off, 0.0)
            out["midi_octave"] = int(k)
    out["octave_fixed_frames"] = fixed
    # 分音：断开 60 毫秒以上，或一帧里跳了 1 个半音以上（滑音每帧变得少，不会被切开）
    idx = np.where(ok)[0]
    cut = (np.diff(idx) > 12) | (np.abs(np.diff(lf[idx])) / np.maximum(np.diff(idx), 1) > 1 / 12)
    segs = [(int(s[0]), int(s[-1]) + 1) for s in np.split(idx, np.where(cut)[0] + 1) if s[-1] - s[0] >= 8]
    if not segs:
        return out
    held = np.full(t.size, np.nan)
    for a, b in segs:
        held[a:b] = lf[a:b]
    good = np.where(np.isfinite(held))[0]
    prev = good[np.clip(np.searchsorted(good, np.arange(t.size), side="right") - 1, 0, good.size - 1)]
    held = held[prev]                                                            # 音和音之间：停在上一个音的音高
    f_s = 2.0 ** np.interp(np.arange(n) / sr, t, held)
    phi = 2.0 * np.pi * np.cumsum(f_s) / sr
    lp = signal.butter(2, 12.0, fs=sr, output="sos")
    q = 2.0 * mono * np.exp(-1j * phi)
    z = signal.sosfiltfilt(lp, q.real) + 1j * signal.sosfiltfilt(lp, q.imag)
    env = np.sqrt(np.maximum(_smooth(np.square(_bandpass(mono, sr, 0, 400.0)), int(0.04 * sr)), 0.0))
    rows = []
    for a, b in segs:
        i, j = int(t[a] * sr), min(n, int(t[b - 1] * sr) + 1)
        e = float(np.sqrt(np.mean(env[i:j] ** 2))) if j > i else 0.0
        rows.append({"a": i, "b": j, "f": float(2.0 ** np.median(held[a:b])), "fund_db": 20 * math.log10(max(float(np.mean(np.abs(z[i:j]))) / math.sqrt(2) / max(e, 1e-9), 1e-6)), "env": e})
    out.update(segs=rows, phase=phi + np.unwrap(np.angle(z)), fund=np.abs(z), env=env, phi=phi)
    top = max(r["env"] for r in rows)
    use = [r["fund_db"] for r in rows if r["env"] > 0.05 * top]
    out.update(notes=len(rows), f_low=_r(np.percentile([r["f"] for r in rows], 5), 1), f_high=_r(np.percentile([r["f"] for r in rows], 95), 1),
               fund_spread_db=_r(np.percentile(use, 90) - np.percentile(use, 10), 1) if len(use) >= 4 else None, fund_median_db=_r(np.median(use), 1))
    return out


def sub_layer(x, sr: int, line: dict, p: dict, kick_hits: list[dict] | None = None) -> tuple[np.ndarray, dict]:
    """跟着基频的正弦（或低通过的三角波），相位锁在原轨的基频上。返回单声道居中的层和说明。"""
    if not line["segs"]:
        raise NothingToDo("测不到稳定的基频（可能是和弦、噪声或太短），没法跟着做低音")
    n, mono = line["n"], line["mono"]
    hi, floor = float(p["octave_above_hz"]), 26.0
    use = {1: np.zeros(n, bool), 2: np.zeros(n, bool)}
    skipped = 0
    for s in line["segs"]:
        d = 2 if s["f"] > hi else 1
        if s["f"] / d < floor:
            skipped += 1
            continue
        use[d][s["a"]:s["b"]] = True
    if not use[1].any() and not use[2].any():
        raise NothingToDo("每个音减半以后都低于 26 Hz，加了也听不到")
    wave = (lambda th: np.cos(th) + np.cos(3 * th) / 9 + np.cos(5 * th) / 25) if p["wave"] == "triangle" else np.cos
    amp = {d: _gate(m, sr, p["attack_ms"], p["release_ms"]) for d, m in use.items() if m.any()}
    env = line["env"]
    if p["mode"] == "fill":
        want = db2lin(np.percentile([s["fund_db"] for s in line["segs"]], 60)) * math.sqrt(2) * env
        env = np.maximum(0.0, want - line["fund"])                                # 只补基频不够的那一段
        env = _smooth(env, int(0.04 * sr))
        amp.pop(2, None)
        if not amp:
            raise NothingToDo("基频都高于上限，没有要补的音")
    y = np.zeros(n)
    for d, g in amp.items():
        y += g * env * wave(line["phase"] / d) * (db2lin(p["octave_down_db"]) if d == 2 else 1.0)
    if float(p.get("duck_db") or 0) > 0 and kick_hits:
        m = np.zeros(n, bool)
        for h in kick_hits:
            m[h["i"]: h["i"] + int(0.06 * sr)] = True
        y *= _lin(-float(p["duck_db"]) * _gate(m, sr, 4, 60))
    y = _bandpass(y, sr, 0, float(p["lowpass_hz"]))                               # 二阶巴特沃斯正反各一遍 = 24 dB/oct，不转相位
    o, s = _bandpass(mono, sr, 30, 100), _bandpass(y, sr, 30, 100)
    eo, es, co = float(np.mean(o * o)), float(np.mean(s * s)), float(np.mean(o * s))
    if es <= 1e-14:
        raise NothingToDo("合成出来的低音没有能量")
    info = {"notes": len(line["segs"]), "notes_skipped": skipped, "f0_hz": [line["f_low"], line["f_high"]], "octave_down_notes": sum(1 for q in line["segs"] if q["f"] > hi)}
    if p["mode"] != "fill":
        rise = float(np.clip(p["rise_db"], 0.5, p["max_rise_db"]))
        # (o + g·s) 的能量 = o 的能量 × 10^(rise/10)，解一元二次方程得到 g
        tgt = max(eo, 1e-12) * (10 ** (rise / 10) - 1)
        g = (-co + math.sqrt(co * co + es * tgt)) / es
        y, info["rise_db"] = y * g, _r(rise)
        s = s * g
    # 同相误差：把层也解调到同一个相位上，和原轨的基频比
    if 1 in amp and np.any(use[1]):
        from scipy import signal

        lp = signal.butter(2, 12.0, fs=sr, output="sos")
        qa, qb = (2.0 * v * np.exp(-1j * line["phi"]) for v in (y, mono))
        za, zb = (signal.sosfiltfilt(lp, q.real) + 1j * signal.sosfiltfilt(lp, q.imag) for q in (qa, qb))
        w = use[1] & (np.abs(za) > 0.1 * np.max(np.abs(za))) & (np.abs(zb) > 0.02 * np.max(np.abs(zb)))
        if w.any():
            e = np.abs(np.degrees(np.angle(za[w] * np.conj(zb[w]))))
            info["phase_error_deg"] = {"median": _r(np.median(e), 1), "p90": _r(np.percentile(e, 90), 1)}
    worse = 0
    for q in line["segs"]:
        a, b = q["a"], q["b"]
        if _power_db(o[a:b] + s[a:b]) < _power_db(o[a:b]) - 0.5:
            worse += 1
    info["notes_cancelled"] = worse
    return np.repeat(y[:, None], as2d(x).shape[1], axis=1), info


# ============================================================ 2. 鼓
PIECES = {
    # lo、hi 检测频段；fine、back 细找起音用的频段和往前看多少毫秒；gap 最小间隔；rise 起音前后至少涨多少 dB；floor 比最响的一击低多少就不算
    "kick": {"lo": 40.0, "hi": 110.0, "fine": (30.0, 1500.0), "back": 32.0, "gap": 0.09, "rise": 6.0, "floor": 20.0, "gm": 36},
    "snare": {"lo": 2000.0, "hi": 6000.0, "fine": (150.0, 0.0), "back": 16.0, "gap": 0.09, "rise": 6.0, "floor": 16.0, "gm": 38},
    "hat": {"lo": 7000.0, "hi": 0.0, "fine": (7000.0, 0.0), "back": 12.0, "gap": 0.045, "rise": 5.0, "floor": 32.0, "gm": 42},
}
SNARE_BODY_HZ, SNARE_BODY_FLOOR_DB, SNARE_OVER_KICK_DB = (250.0, 700.0), 16.0, -10.0   # 鼓身频段；鼓身比最响的低多少以内；2–6 kHz 比 40–110 Hz 至少高多少


def _band_env(mono: np.ndarray, sr: int, lo: float, hi: float, hop: int, win: int) -> tuple[np.ndarray, np.ndarray]:
    v = _bandpass(mono, sr, lo, hi)
    p = _smooth(v * v, win)
    return v, p[::hop]


def refine_hit(v: np.ndarray, sr: int, i: int, back_ms: float = 16.0, ahead_ms: float = 10.0) -> int:
    """在粗位置附近找起音的样本：先找 3 毫秒里电平涨得最多的地方，再在它前后几毫秒里取第一次超过“底 + 15% 涨幅”的样本。"""
    a, b = max(0, i - int(back_ms * sr / 1000)), min(v.size, i + int(ahead_ms * sr / 1000))
    ms = sr / 1000.0
    if b - a < 12 * ms:
        return int(i)
    e = np.square(v[max(0, a - int(6 * ms)): b + int(6 * ms)])
    c = np.concatenate([[0.0], np.cumsum(e)])
    w = int(3 * ms)
    k = np.arange(w, e.size - w)
    up, down = c[k + w] - c[k], c[k] - c[k - w]
    fl = 1e-3 * float(up.max()) + 1e-12                                           # 比峰低 30 dB 以下的起伏不算
    rise = np.log(up + fl) - np.log(down + fl)                                    # 后 3 毫秒比前 3 毫秒
    m = max(0, a - int(6 * ms)) + int(k[np.argmax(rise)])
    s0, s1 = max(0, m - int(4 * ms)), min(v.size, m + int(5 * ms))
    q = np.abs(v[s0:s1])
    base = float(np.median(np.abs(v[max(0, s0 - int(3 * ms)): s0 + 1])))
    hit = np.where(q > base + 0.15 * (float(q.max()) - base))[0]
    return s0 + (int(hit[0]) if hit.size else 0)


def detect_hits(x, sr: int, pieces=("kick", "snare", "hat")) -> dict:
    """分件找击打：时间（到样本）、峰值、力度。返回 {件: [{i, t, peak, vel}]}。

    每件看自己的频段：对数能量的正向变化，阈值 = 前后 100 毫秒的中位数 × 1.5 + 常数，±30 毫秒里的最大值才算（r13 第 4.1 节）。
    军鼓另要三个条件：鼓身频段（250–700 Hz）同时起来而且够响（踩镲没有这一段）、2–6 kHz 起音后 15–60 毫秒还响着（底鼓的点头很快
    就没了）、2–6 kHz 不比 40–110 Hz 弱太多（底鼓反过来）。代价是军鼓和很重的底鼓同时响时可能漏掉军鼓。"""
    from scipy import ndimage

    mono = _mono(x)
    hop, win = max(1, int(round(sr * 128 / 48000))), int(round(sr * 480 / 48000))
    out: dict = {}
    n = mono.size
    if n < int(0.1 * sr):
        return {k: [] for k in pieces}
    el = _band_env(mono, sr, *SNARE_BODY_HZ, hop, win)[1]
    ek = _band_env(mono, sr, PIECES["kick"]["lo"], PIECES["kick"]["hi"], hop, win)[1]
    el_top = float(np.percentile(el, 99.8))
    for k in pieces:
        c = PIECES[k]
        v, e = _band_env(mono, sr, c["lo"], c["hi"], hop, win)
        fine = _bandpass(mono, sr, *c["fine"])
        ref = float(np.percentile(e, 99.8))
        if ref <= 1e-12:
            out[k] = []
            continue
        fr = hop / sr
        lv = np.log1p(1000.0 * e / ref)
        flux = np.zeros_like(lv)
        flux[3:] = np.maximum(0.0, lv[3:] - lv[:-3])
        w = max(3, int(0.1 / fr)) * 2 + 1
        thr = ndimage.median_filter(flux, w, mode="nearest") * 1.5 + 0.08 * float(np.percentile(flux, 99.8))
        pk = np.where((flux >= ndimage.maximum_filter1d(flux, 2 * int(0.03 / fr) + 1)) & (flux > thr))[0]
        edb = 10 * np.log10(e / ref + 1e-9)
        a5, a10, a30 = int(0.005 / fr), int(0.012 / fr), int(0.03 / fr)
        hits, last = [], -1e9
        for p in pk:
            after = float(edb[p: p + a30 + 1].max())
            before = float(np.mean(edb[max(0, p - a30): max(1, p - a10)]))
            if after < -c["floor"] or after - before < c["rise"]:
                continue
            if k == "snare":
                top = float(el[p: p + a30 + 1].max())
                body = 10 * np.log10((top + EPS) / (np.mean(el[max(0, p - a30): max(1, p - a10)]) + EPS))
                over = 10 * np.log10((e[p: p + a30 + 1].mean() + EPS) / (ek[p: p + a30 + 1].mean() + EPS))
                late = float(np.mean(edb[p + 3 * a5: p + 12 * a5 + 1])) if p + 12 * a5 < edb.size else -99.0
                if body < 4.0 or late < after - 12.0 or top < el_top * 10 ** (-SNARE_BODY_FLOOR_DB / 10) or over < SNARE_OVER_KICK_DB:
                    continue
            i = refine_hit(fine, sr, int(p * hop), c["back"])
            if i / sr - last < c["gap"]:
                continue
            last = i / sr
            hits.append({"i": i, "t": round(i / sr, 5), "peak": float(np.max(np.abs(v[i: i + int(0.03 * sr)]), initial=0.0)),
                         "full": float(np.max(np.abs(mono[i: i + int(0.03 * sr)]), initial=0.0))})
        if k == "snare" and hits:                                                 # 底鼓的点头、漏进来的踩镲通常轻得多
            med = float(np.median([h["peak"] for h in hits]))
            hits = [h for h in hits if h["peak"] > 0.25 * med]
        if hits:
            r = float(np.median([h["peak"] for h in hits]))
            for h in hits:
                h["vel"] = int(np.clip(round(96 * (h["peak"] / max(r, 1e-9)) ** 0.7), 1, 127))
        out[k] = hits
    return out


def match_hits(got: list[float], want: list[float], tol: float = 0.03) -> dict:
    """击打检测和已知时间比：召回、误报、时间差（毫秒）。先扣掉两边固定的时间差，每个已知击打最多配一个检测。"""
    got, want = np.sort(np.asarray(got, float)), np.sort(np.asarray(want, float))
    shift = 0.0
    if got.size and want.size:
        d = got[np.argmin(np.abs(got[None, :] - want[:, None]), axis=1)] - want
        d = d[np.abs(d) < 0.06]
        shift = float(np.median(d)) if d.size else 0.0
    want = want + shift
    used, err = set(), []
    for w in want:
        if not got.size:
            break
        for j in np.argsort(np.abs(got - w))[:3]:
            if abs(got[j] - w) <= tol and int(j) not in used:
                used.add(int(j))
                err.append(1000 * (got[j] - w))
                break
    return {"want": int(want.size), "got": int(got.size), "hit": len(used), "recall": _r(len(used) / max(1, want.size), 3), "false": int(got.size - len(used)),
            "offset_ms": _r(1000 * shift + np.median(err), 2) if err else None, "spread_ms": _r(np.percentile(np.abs(np.array(err) - np.median(err)), 90), 2) if err else None}


def synth_drum(piece: str, sr: int, freq: float = 55.0, seed: int = SEED) -> np.ndarray:
    """numpy 合成的单发：kick 底鼓、snare 军鼓、clap 拍手、hat 镲。峰值 1，第 0 个样本就开始响。"""
    rng = np.random.default_rng(seed)
    t = np.arange(int(sr * {"kick": 0.45, "snare": 0.3, "clap": 0.3, "hat": 0.12}[piece])) / sr
    if piece == "kick":
        ph = 2 * np.pi * (freq * t + freq * 1.8 * 0.018 * (1 - np.exp(-t / 0.018)))
        y = np.sin(ph + 0.35) * np.exp(-t / 0.13) + 0.15 * rng.standard_normal(t.size) * np.exp(-t / 0.002)
    elif piece == "snare":
        noise = _bandpass(rng.standard_normal(t.size), sr, 1200.0, 0)
        y = 0.6 * np.sin(2 * np.pi * 185 * t + 0.4) * np.exp(-t / 0.05) + 0.3 * np.sin(2 * np.pi * 330 * t) * np.exp(-t / 0.035) + 0.5 * noise * np.exp(-t / 0.09)
    elif piece == "clap":
        noise = _bandpass(rng.standard_normal(t.size), sr, 900.0, 5000.0)
        y = noise * (sum(np.where(t >= d, np.exp(-(t - d) / 0.006), 0.0) for d in (0.0, 0.010, 0.021)) + np.where(t >= 0.031, 0.8 * np.exp(-(t - 0.031) / 0.06), 0.0))
    else:
        y = _bandpass(rng.standard_normal(t.size), sr, 7000.0, 0) * np.exp(-t / 0.025)
    y[-int(0.01 * sr):] *= np.linspace(1, 0, int(0.01 * sr))
    return y / max(np.max(np.abs(y)), 1e-9)


def kick_pitch(mono: np.ndarray, sr: int, hits: list[dict]) -> float | None:
    """底鼓鼓身的音高：响的那几下起音后 30–230 毫秒的平均谱在 35–120 Hz 的峰。"""
    top = sorted(hits, key=lambda h: -h["peak"])[:24]
    n = int(0.2 * sr)
    rows = [mono[h["i"] + int(0.03 * sr): h["i"] + int(0.03 * sr) + n] for h in top]
    rows = [r * np.hanning(n) for r in rows if r.size == n]
    if not rows:
        return None
    nf = 1 << 17
    p = np.mean([np.abs(np.fft.rfft(r, nf)) ** 2 for r in rows], axis=0)
    f = np.fft.rfftfreq(nf, 1 / sr)
    sel = (f >= 35) & (f <= 120)
    return float(f[sel][np.argmax(p[sel])])


def own_shots(mono: np.ndarray, sr: int, hits: list[dict], others: list[float], length: float, count: int = 4) -> list[np.ndarray]:
    """从这首歌自己的鼓轨里挑最干净的几下：前面安静、后面一段时间里没有别的件。"""
    if not hits:
        return []
    o, n, rank = np.sort(np.asarray(others, float)), int(length * sr), []
    med = float(np.median([h["peak"] for h in hits]))
    for h in hits:
        i = h["i"]
        if i + n > mono.size or h["peak"] < 0.7 * med:
            continue
        near = o[(o > h["t"] - 0.02) & (o < h["t"] + length)]
        pre = _power_db(mono[max(0, i - int(0.04 * sr)): max(1, i - int(0.004 * sr))])
        rank.append((near.size * 12 + pre - 20 * math.log10(h["peak"] + 1e-9), i))
    return [mono[i: i + n].copy() for _, i in sorted(rank)[:count]]


def make_shots(p: dict, sr: int, x, hits: dict, catalog: dict, log=None) -> tuple[list[np.ndarray], dict]:
    """准备单发。返回 (几个轮换用的单声道单发, {source, license, …})。采样库不在时退到合成的，并写明。"""
    want, piece, mono = str(p["sample"]), p["piece"], _mono(x)
    if want.startswith("synth"):
        kind = want[6:] or piece
        f = kick_pitch(mono, sr, hits[piece]) if kind == "kick" else None
        return [synth_drum(kind, sr, f or 55.0, SEED + k) for k in range(3)], {"source": f"合成的{ {'kick': '底鼓', 'snare': '军鼓', 'clap': '拍手', 'hat': '镲'}[kind]}" + (f"，调到 {f:.1f} Hz" if f else ""), "license": "本脚本合成", "pitch_hz": _r(f, 1)}
    if want == "own":
        rest = [h["t"] for k, v in hits.items() if k != piece for h in v]
        shots = own_shots(mono, sr, hits[piece], rest, float(p["length_ms"]) / 1000)
        if not shots:
            raise NothingToDo("这条鼓轨里挑不出干净的单发")
        return shots, {"source": f"这条鼓轨自己最干净的 {len(shots)} 下", "license": "来自原分轨"}
    if want in catalog:
        e = catalog[want]
        try:
            kw = sr_.resolve_instrument(e)
            y, inf = sr_.render([{"t0": 0.05 + 1.2 * k, "t1": 0.9 + 1.2 * k, "pitch": PIECES[piece]["gm"], "vel": 112 + 3 * k} for k in range(4)], sr, 5.0, log=log, **kw)
            m, shots = _mono(y), []
            for k in range(4):
                s = m[int((0.05 + 1.2 * k) * sr): int((1.1 + 1.2 * k) * sr)]
                shots.append(s[max(0, (sr_.onset_index(s, 0.05) or 0) - int(0.0005 * sr)):])
            return [s / max(np.max(np.abs(s)), 1e-9) for s in shots if s.size > int(0.05 * sr)], {"source": f"采样 {e['id']}（{e['name']}）", "license": e["license"], "engine": inf["engine"]}
        except sr_.ToolMissing as err:
            kind = piece
            return [synth_drum(kind, sr, 55.0, SEED + k) for k in range(3)], {"source": f"合成的{kind}（本来要用采样 {want}，{err}）", "license": "本脚本合成", "fallback": True}
    f = Path(want)
    if not f.is_file():
        raise UpgradeError(f"sample 认不出：{want}（可以写 synth、synth-clap、own、音色映射里的 id，或一个 WAV 路径）")
    y, got = common.read_audio(f)
    if got != sr:
        from fractions import Fraction

        from scipy import signal

        q = Fraction(sr, got)
        y = signal.resample_poly(y, q.numerator, q.denominator, axis=0)
    s = _mono(y)
    s = s[max(0, (sr_.onset_index(s, 0.05) or 0) - int(0.0005 * sr)):]
    return [s / max(np.max(np.abs(s)), 1e-9)], {"source": f"用户给的单发 {f.name}", "license": "用户提供，由用户确认", "sha256": common.sha256_file(f)}


def hit_layer(x, sr: int, hits: dict, p: dict, catalog: dict, log=None) -> tuple[np.ndarray, dict]:
    """在每一击上叠一个单发：起音对到样本，力度跟着原来走，极性按低频相加来定。"""
    from scipy import signal

    piece = p["piece"]
    rows = hits.get(piece) or []
    if len(rows) < 4:
        raise NothingToDo(f"只找到 {len(rows)} 下 {piece}，太少，不叠")
    mono = _mono(x)
    shots, meta = make_shots(p, sr, x, hits, catalog, log)
    lo, hi = p["band_hz"]
    sos = signal.butter(4, (lo, min(hi, 0.45 * sr)), btype="band", fs=sr, output="sos")
    n_len, fade_in = int(p["length_ms"] * sr / 1000), max(1, int(0.0003 * sr))
    ready = []
    for s in shots:
        s = signal.sosfilt(sos, np.pad(s, (0, max(0, n_len - s.size))))[:n_len]   # 单向滤波：不会在起音前面响
        on = sr_.onset_index(s, 0.15) or 0
        s = s[on:]
        s = np.pad(s, (0, n_len - s.size))
        s[:fade_in] *= np.linspace(0.3, 1, fade_in)
        k = int(0.4 * n_len)
        s[-k:] *= 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, k))
        ready.append(s / max(np.max(np.abs(s)), 1e-9))
    band = _bandpass(mono, sr, lo, min(hi, 0.45 * sr))
    seg = int(min(0.06, p["length_ms"] / 1000) * sr)
    reach = int(round(float(p["phase_ms"]) * sr / 1000))
    # 极性：全部击打一起投票，同一个采样不能一会儿正一会儿反
    dots = [float(np.dot(band[h["i"]: h["i"] + seg], ready[k % len(ready)][:seg])) for k, h in enumerate(rows) if h["i"] + seg <= mono.size]
    sign = -1.0 if sum(dots) < 0 else 1.0
    ref = float(np.median([h["full"] for h in rows]))
    y, moved, gains = np.zeros(mono.size + n_len), [], []
    for k, h in enumerate(rows):
        s, i, d = ready[k % len(ready)] * sign, h["i"], 0
        if reach:
            a = band[max(0, i - reach): i + seg + reach]
            if a.size == seg + 2 * reach:
                c = np.correlate(a, s[:seg], mode="valid")
                d = int(np.argmax(c)) - reach
        g = ref * (max(h["full"], 1e-9) / max(ref, 1e-9)) ** float(p["follow"]) * db2lin(p["level_db"])
        i = max(0, i + d)
        y[i: i + n_len] += s * g
        moved.append(1000 * d / sr)
        gains.append(g)
    y = y[: mono.size]
    # 对齐误差：在层自己身上再找一次起音，和原轨的起音比
    err = []
    for h, d in zip(rows, moved):
        i = h["i"] + int(round(d * sr / 1000))
        s = np.abs(y[max(0, i - int(0.004 * sr)): i + int(0.012 * sr)])
        if s.size and s.max() > 0:
            err.append(1000 * (max(0, i - int(0.004 * sr)) + int(np.argmax(s >= 0.15 * s.max())) - h["i"]) / sr)
    info = {"piece": piece, "hits": len(rows), "polarity": int(sign), **meta, "phase_shift_ms": _r(np.median(moved), 2),
            "align_error_ms": {"median": _r(np.median(np.abs(err)), 3), "p95": _r(np.percentile(np.abs(err), 95), 3)}}
    return np.repeat(y[:, None], as2d(x).shape[1], axis=1), info


def fx_layer(x, sr: int, p: dict, ctx: dict | None = None) -> tuple[np.ndarray, dict]:
    """只用处理器做的层。take=difference 取处理前后的差，按 level_db 缩放（和原轨相加就是处理过的样子）；
    take=wet 取处理后的声音，响度放到比原轨低 -level_lu 的地方。"""
    import fx_registry
    import post_measure as pm

    y, _ = fx_registry.apply_chain(x, sr, p["chain"], ctx or {})
    if p.get("take") == "difference":
        y = (y - x) * db2lin(p.get("level_db", 0.0))
    if _power_db(y) < -120:
        raise NothingToDo("处理器没有改动任何东西")
    if p.get("take") == "wet":
        a, b = pm.lufs_i(x, sr), pm.lufs_i(y, sr)
        if a is None or b is None:
            raise NothingToDo("太短或太轻，量不出响度")
        y = y * db2lin(a + float(p.get("level_lu", -10.0)) - b)
    return y, {"chain": p["chain"], "source": "原轨处理得到", "license": "来自原分轨"}


# ============================================================ 3. MIDI 重演
def tuning_offset(x, sr: int, lo: float = 80.0, hi: float = 2000.0) -> dict:
    """整条轨比 A=440 的十二平均律偏多少音分。看频谱峰（和弦也能量），按幅度做圆周平均。spread 越接近 1 越集中，越可信。"""
    m = _mono(x)
    nf = 1 << int(math.ceil(math.log2(0.18 * sr)))
    if m.size < 2 * nf:
        return {"cents": 0.0, "focus": 0.0}
    st = np.arange(0, m.size - nf, nf // 2)
    st = st[:: max(1, st.size // 600)]
    fr = np.stack([m[i: i + nf] for i in st]) * np.hanning(nf)
    X = np.abs(np.fft.rfft(fr, 2 * nf, axis=1))
    df = sr / (2 * nf)
    a, b = int(lo / df), int(min(hi, 0.4 * sr) / df)
    L = np.log(X[:, a - 1: b + 1] + 1e-12)
    mid = L[:, 1:-1]
    peak = (mid > L[:, :-2]) & (mid >= L[:, 2:]) & (mid > L.max(axis=1, keepdims=True) - 4.6)
    r, c = np.where(peak)
    if r.size < 20:
        return {"cents": 0.0, "focus": 0.0}
    l0, l1, l2 = L[r, c], L[r, c + 1], L[r, c + 2]
    d = 0.5 * (l0 - l2) / np.minimum(l0 - 2 * l1 + l2, -1e-9)
    f = (a + c + d) * df
    z = np.sum(np.exp(l1) * np.exp(2j * np.pi * 12 * np.log2(f / 440.0))) / np.sum(np.exp(l1))
    return {"cents": round(float(np.angle(z)) / (2 * np.pi) * 100, 1), "focus": round(float(abs(z)), 3)}


def _onset_env(m: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    from sac_compat import onset_envelope

    k = max(1, int(round(sr / 48000)))
    return onset_envelope(m.astype(np.float32), sr, n_fft=1024 * k, hop=128 * k).astype(np.float64), 128 * k / sr


def _env_lag(a: np.ndarray, b: np.ndarray, fr: float, reach_s: float) -> tuple[float, float]:
    """b 要往后挪多少秒才对上 a，以及归一化相关。先各减去自己 0.6 秒的滑动平均：不减的话，“哪里有声、哪里没声”就能让相关很高，
    而且怎么挪都一样高，看不出时间差（2026-12-22 在弦乐、铺底轨上实测过）。"""
    from scipy import signal

    n, w = min(a.size, b.size), int(0.6 / fr)
    a, b = a[:n] - _smooth(a[:n], w), b[:n] - _smooth(b[:n], w)
    den = math.sqrt(float(np.dot(a, a) * np.dot(b, b)))
    if den <= 0:
        return 0.0, 0.0
    c = signal.correlate(a, b, mode="full", method="fft") / den
    r = min(n - 1, int(reach_s / fr))
    c = c[n - 1 - r: n + r]
    k = int(np.argmax(c))
    d = 0.0
    if 0 < k < c.size - 1:
        q = c[k - 1] - 2 * c[k] + c[k + 1]
        d = 0.5 * (c[k - 1] - c[k + 1]) / q if q < 0 else 0.0
    return (k - r + d) * fr, float(c[k])


def midi_offset(notes: list[dict], x, sr: int, reach_s: float = 0.5) -> dict:
    """MIDI 要整体往后挪多少秒才对上音频：音符起点做成脉冲串，和音频的起音包络互相关。"""
    env, fr = _onset_env(_mono(x), sr)
    train = np.zeros(env.size)
    for m in notes:
        i = int(round(m["t0"] / fr))
        if 0 <= i < train.size:
            train[i] += m["vel"] / 127.0
    train = _smooth(train, max(3, int(0.012 / fr)))
    lag, r = _env_lag(np.minimum(env, np.percentile(env, 99.5)), np.minimum(train, np.percentile(train, 99.9) + EPS), fr, reach_s)
    return {"offset_s": lag, "corr": round(r, 3)}


def _near(ref: np.ndarray, t: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """ref 里离 t 最近、并且落在 [t+lo, t+hi] 的那个，没有给 NaN。"""
    if not ref.size:
        return np.full(t.size, np.nan)
    j = np.clip(np.searchsorted(ref, t), 1, max(1, ref.size - 1))
    pick = np.where(np.abs(ref[np.minimum(j - 1, ref.size - 1)] - t) <= np.abs(ref[np.minimum(j, ref.size - 1)] - t), ref[np.minimum(j - 1, ref.size - 1)], ref[np.minimum(j, ref.size - 1)])
    d = pick - t
    return np.where((d >= lo) & (d <= hi), pick, np.nan)


def onset_times(x, sr: int) -> np.ndarray:
    """起音时间（秒），粗找用 cut_audio.detect_onsets，再细到样本。两条轨用同一个函数，偏差互相抵消。"""
    from cut_audio import detect_onsets, refine_onset

    m = _mono(x)
    return np.array([refine_onset(m, sr, t) / sr for t in detect_onsets(m, sr, 0.05, 4.0)])


def follow_gain(x, layer, sr: int, band, range_db: float = 6.0, smooth_ms: float = 40.0, floor_db: float = -50.0) -> np.ndarray:
    """新层跟着原轨起伏的增益（线性）：同一频段里两边的短时电平差，限在 ±range_db；原轨低于 floor_db 的地方收掉。"""
    lo, hi = band
    hop, win = int(0.01 * sr), int(0.05 * sr)
    pa, pb = (10 * np.log10(np.maximum(_smooth(np.square(_bandpass(_mono(v), sr, lo, hi)), win)[::hop], 1e-14)) for v in (x, layer))
    full = 10 * np.log10(np.maximum(_smooth(np.square(_mono(x)), win)[::hop], 1e-14))
    act = (pb > np.max(pb) - 45) & (full > floor_db)
    d = pa - pb
    d = np.clip(d - (np.median(d[act]) if act.any() else 0.0), -range_db, range_db)
    d = np.where(act, d, 0.0)
    g = _lin(_smooth(d, int(smooth_ms / 10))) * _smooth((full > floor_db).astype(float), 5)
    return np.interp(np.arange(as2d(x).shape[0]) / hop, np.arange(g.size), g)


def clash_bands(x, sr: int, band, count: int = 2, cut_db: float = -3.0) -> list[dict]:
    """原轨在新层频段里最响的一两个 1/3 倍频程：新层在这里各让 3 dB。"""
    from fx_core import ltas, octave_smooth

    f, p, _ = ltas(x, sr)
    grid = np.geomspace(max(band[0], 40), min(band[1], 0.4 * sr), 60)
    s = 10 * np.log10(octave_smooth(f, p, grid, 1 / 3) * grid + 1e-20)
    out = []
    for _ in range(count):
        k = int(np.argmax(s))
        if out and s[k] < s_top - 6:
            break
        s_top = s[k]
        out.append({"type": "peak", "freq": round(float(grid[k]), 1), "gain_db": cut_db, "q": 1.4})
        s = np.where(np.abs(np.log2(grid / grid[k])) < 0.6, -300.0, s)
    return out


def rotate_to_fit(x, layer, sr: int, band) -> tuple[np.ndarray, dict]:
    """常数相位旋转：找一个角度，让层和原轨在低频段相加最大。有闭式解，不用逐档试。"""
    from scipy import signal

    lo, hi = max(40.0, band[0]), min(250.0, band[1])
    if hi <= lo * 1.2:
        return layer, {}
    m = _mono(layer)
    h = np.imag(signal.hilbert(m, 1 << int(math.ceil(math.log2(m.size)))))[: m.size]
    o, a, b = _bandpass(_mono(x), sr, lo, hi), _bandpass(m, sr, lo, hi), _bandpass(h, sr, lo, hi)
    c1, c2 = float(np.dot(o, a)), float(np.dot(o, b))
    th = math.atan2(-c2, c1)
    y = math.cos(th) * m - math.sin(th) * h
    e = lambda v: _power_db(o + v)  # noqa: E731
    return np.repeat(y[:, None], as2d(layer).shape[1], axis=1), {"rotate_deg": round(math.degrees(th), 0), "low_sum_gain_db": _r(e(math.cos(th) * a - math.sin(th) * b) - e(a))}


def replay_layer(x, sr: int, notes: list[dict], inst: dict, p: dict, line: dict | None = None, log=None, offset: dict | None = None) -> tuple[np.ndarray, dict]:
    """把一串音符用采样乐器弹出来，对上原轨的时间、音准、起伏，只留自己的频段，按 level_lu 垫在下面。

    时间：先整体平移（±500 毫秒内互相关），再逐个起音把差的那几毫秒补上（改音符的起点，不剪音频），不量化。"""
    import post_measure as pm

    x = as2d(x)
    dur = x.shape[0] / sr
    drums = inst["role"] == "drums"
    rows = [n for n in notes if (n.get("ch") == 9) == drums] or ([] if drums and any(n.get("ch") == 9 for n in notes) else list(notes))
    if not drums and inst["role"] != "bass":
        rows = [n for n in rows if not 32 <= n.get("program", 0) <= 39] or rows     # 键盘 MIDI 里夹着的贝斯声部不弹
    rows = [dict(n, pitch=n["pitch"] + int(p.get("transpose") or 0)) for n in rows if n["t0"] < dur]
    info: dict = {"instrument": inst["id"], "source": f"采样 {inst['id']}（{inst['name']}）按 MIDI 重演", "license": inst["license"], "notes_in_midi": len(notes)}
    if not rows:
        raise NothingToDo("MIDI 里没有适合这件乐器的音符")
    off = offset or midi_offset(rows, x, sr)
    info["midi_offset_ms"], info["midi_offset_corr"] = _r(1000 * off["offset_s"], 1), off["corr"]
    if off.get("from"):
        info["midi_offset_from"] = off["from"]
    rows = [dict(n, t0=max(0.0, n["t0"] + off["offset_s"]), t1=n["t1"] + off["offset_s"]) for n in rows if n["t1"] + off["offset_s"] > 0.01]
    if line and line.get("segs") and not drums:
        # 单声部轨：MIDI 写高或写低整八度时按原轨的基频改回来
        d = []
        for m in rows:
            f = [s["f"] for s in line["segs"] if s["a"] / sr < m["t1"] and s["b"] / sr > m["t0"]]
            if f:
                d.append(12 * math.log2(f[0] / 440) + 69 - m["pitch"])
        k = 12 * round(float(np.median(d)) / 12) if d else 0
        if k:
            rows = [dict(n, pitch=n["pitch"] + k) for n in rows]
        info["octave_fix"] = int(k)
    lo, hi = inst["range"]
    keep = [n for n in rows if lo <= n["pitch"] <= hi]
    info["notes_out_of_range"] = len(rows) - len(keep)
    if len(keep) < 0.6 * len(rows) or not keep:
        raise NothingToDo(f"{len(rows)} 个音里有 {len(rows) - len(keep)} 个超出 {inst['id']} 的音域（{lo}–{hi}），换一件乐器")
    base = [dict(n, pitch=n["pitch"] - 12 * int(inst.get("octave") or 0)) for n in keep]
    kw = sr_.resolve_instrument(inst)
    a4 = [440.0]

    def play(ns):
        y, inf = sr_.render(ns, sr, dur, a4=a4[0], log=log, **kw)
        return y, inf

    y, inf = play(base)
    tune = {"source": tuning_offset(x, sr), "layer": tuning_offset(y, sr)}
    if not drums and min(tune["source"]["focus"], tune["layer"]["focus"]) > 0.3:
        diff = tune["source"]["cents"] - tune["layer"]["cents"]
        diff = (diff + 50) % 100 - 50
        info["tuning_diff_cents"] = _r(diff, 1)
        if abs(diff) > 5:
            a4[0] = 440.0 * 2 ** (diff / 1200)
            info["a4_hz"] = _r(a4[0], 2)
    # 逐个起音补齐：原轨的起音 − 渲染的起音。两边用同一个检测函数，也就把乐器自己的起音延迟算进去了
    ox, oy = onset_times(x, sr), onset_times(y, sr)
    t0 = np.array(sorted({round(n["t0"], 3) for n in base}))
    d = _near(ox, t0, -0.05, 0.05) - _near(oy, t0, -0.01, 0.09)
    good = np.isfinite(d)
    med = float(np.median(d[good])) if good.sum() >= 4 else 0.0
    d = np.where(good & (np.abs(d - med) < 0.035), d, med)
    shift = dict(zip(t0.tolist(), d.tolist()))
    info["onsets_matched"] = f"{int(good.sum())}/{t0.size}"
    moved = [dict(n, t0=max(0.0, n["t0"] + shift[round(n["t0"], 3)]), t1=n["t1"] + shift[round(n["t0"], 3)]) for n in base]
    if p.get("double"):
        rng, w, parts = np.random.default_rng(SEED), float(p.get("spread", 0.8)), []
        for k in range(2):
            jit = rng.uniform(-1, 1, len(moved)) * float(p.get("jitter_ms", 8)) / 1000
            v = rng.uniform(0.88, 1.08, len(moved))
            z, inf = play([dict(n, t0=max(0.0, n["t0"] + j), t1=n["t1"] + j, vel=n["vel"] * q) for n, j, q in zip(moved, jit, v)])
            parts.append(_mono(z))
        y = np.stack([parts[0] * (1 + w) / 2 + parts[1] * (1 - w) / 2, parts[1] * (1 + w) / 2 + parts[0] * (1 - w) / 2], axis=1)
    else:
        y, inf = play(moved)
    info["render"] = {k: inf.get(k) for k in ("engine", "peak_dbfs", "seconds_used", "fallback_from", "a4_ignored") if inf.get(k) is not None}
    env_x, fr = _onset_env(_mono(x), sr)

    def errors(v):
        e = _near(ox, o := onset_times(v, sr), -0.04, 0.04) - o
        return 1000 * e[np.isfinite(e)]

    e = errors(y)
    if e.size < 8:
        # 长音、铺底没有清楚的起音可对：看起音包络的互相关；它也说不准就只靠 MIDI 的整体偏移，写明没核对过
        left, corr = _env_lag(env_x, _onset_env(_mono(y), sr)[0], fr, 0.08)
        if corr >= 0.2:
            k = int(round(left * sr))
            if k:
                y = np.vstack([np.zeros((k, 2)), y[:-k]]) if k > 0 else np.vstack([y[-k:], np.zeros((-k, 2))])
                info["final_shift_ms"] = _r(1000 * left, 2)
            left, corr = _env_lag(env_x, _onset_env(_mono(y), sr)[0], fr, 0.08)
            info["align_error_ms"] = {"median": _r(abs(1000 * left), 2), "p95": None, "onsets": int(e.size), "method": "起音包络互相关（起音太少，单个音没有核对）", "corr": _r(corr, 3)}
        else:
            info["align_error_ms"] = {"median": None, "p95": None, "onsets": int(e.size), "method": "没法核对：这条轨没有清楚的起音，只按 MIDI 的整体偏移放", "corr": _r(corr, 3)}
            info["align_unchecked"] = off["corr"] >= OFFSET_TRUST
    else:
        if abs(np.median(e)) > 0.5:
            k = int(round(float(np.median(e)) * sr / 1000))
            y = np.vstack([np.zeros((k, 2)), y[:-k]]) if k > 0 else np.vstack([y[-k:], np.zeros((-k, 2))])
            info["final_shift_ms"] = _r(1000 * k / sr, 2)
            e = errors(y)
        info["align_error_ms"] = {"median": _r(np.median(np.abs(e)), 2), "p95": _r(np.percentile(np.abs(e), 95), 2), "onsets": int(e.size), "method": "逐个起音"}
    if p.get("mono"):
        y = np.repeat(_mono(y)[:, None], 2, axis=1)
    band = p["band_hz"]
    from fx_core import _band_or_full, eq_sos
    from scipy import signal

    y = _band_or_full(y, sr, band[0], band[1])
    cuts = [] if drums else clash_bands(x, sr, band)
    if cuts:
        y = signal.sosfiltfilt(eq_sos([dict(c, gain_db=c["gain_db"] / 2) for c in cuts], sr), y, axis=0)      # 正反各一遍，每遍减一半
        info["clash_cuts_hz"] = [c["freq"] for c in cuts]
    y = y * follow_gain(x, y, sr, band)[:, None]
    if p.get("rotate"):
        y, rot = rotate_to_fit(x, y, sr, band)
        info.update(rot)
    else:
        a, b = _bandpass(_mono(x), sr, *band), _bandpass(_mono(y), sr, *band)
        if float(np.dot(a, b)) < 0:
            y, info["polarity"] = -y, -1
    lx, ly = pm.lufs_i(x, sr), pm.lufs_i(y, sr)
    if ly is None or lx is None:
        raise NothingToDo("渲染出来的层在留下的频段里几乎没有声音")
    y = y * db2lin(lx + float(p["level_lu"]) - ly)
    return y if x.shape[1] == 2 else _mono(y)[:, None], info


# ============================================================ 5. 修复
def declip(x, sr: int) -> tuple[np.ndarray, dict]:
    """用 ffmpeg 的 adeclip 补削平的峰。没有 ffmpeg 抛 ToolMissing。"""
    ff = common.find_tool("ffmpeg")
    if not ff:
        raise sr_.ToolMissing("没有 ffmpeg，修不了削波")
    import studio_tools

    with tempfile.TemporaryDirectory(prefix="sp-declip-") as td:
        a, b = Path(td) / "a.wav", Path(td) / "b.wav"
        common.write_wav(a, as2d(x), sr, "DOUBLE")
        studio_tools.run_external([ff, "-v", "error", "-y", "-i", a, "-af", "adeclip", "-c:a", "pcm_f64le", b], None, timeout=1200)
        import soundfile as sf

        y, got = sf.read(b, dtype="float64", always_2d=True)
    n = as2d(x).shape[0]
    y = np.vstack([y, np.zeros((max(0, n - y.shape[0]), y.shape[1]))])[:n]
    return y, {"tool": "ffmpeg adeclip", "sample_rate": got}


def repair_steps(ms: dict, post: str, family: str, skip=(), want=()) -> list[dict]:
    """这个角色的处理链里属于修复的那几步，按量到的数判要不要做。"""
    import post_atoms as pa

    lib = pa.load_library()
    chain = pa.load_chain(post, family)
    chain["steps"] = [s for s in chain["steps"] if lib["atoms"][s["atom"]]["stage"] == "repair" and s["atom"] not in skip]
    return pa.resolve(chain, ms, family=family, want=[w for w in want if w not in skip])


def run_repair(x, sr: int, stem: str, ms: dict, steps: list[dict], log=lambda s: None) -> tuple[np.ndarray, list[dict]]:
    """一步一验：没达到目的或伤了声音就减半再试，还不行退回这一步之前。返回 (处理后, 每步的记录)。"""
    import fx_base
    import fx_registry
    import post_atoms as pa
    import post_measure as pm

    y, rows, now = as2d(x), [], ms
    for st in steps:
        if st["status"] == "recheck":
            st = pa.recheck(st, now)
        row = {"atom": st["atom"], "name": st["name"], "reason": st["reason"], "status": st["status"]}
        rows.append(row)
        if st["status"] == "manual" and st["atom"] == "REP.clip.declip":
            z, inf = declip(y, sr)
            cmp = pm.compare_versions(y, z, sr, stem)
            v = pa.verify(st, now, cmp["after"], cmp, inf)
        elif st["status"] == "run":
            for tries in range(2):
                z, inf = fx_base.run(fx_registry.get(st["fx"]), y, sr, st["params"], {})
                if inf.get("applied") is False or np.array_equal(z, y):
                    v, cmp = {"passed": True, "why": inf.get("reason") or "处理器没找到要修的东西，没有动", "noop": True}, None
                    break
                cmp = pm.compare_versions(y, z, sr, stem)
                v = pa.verify(st, now, cmp["after"], cmp, inf)
                if v["passed"] is not False or v["action"] != "halve" or tries:
                    break
                log(f"{stem} {st['atom']} 没过（{v['why']}），减半再试")
                st = pa.halve(st)
            row["params"] = st["params"]
        else:
            if st["status"] == "manual":
                row["advice"] = st.get("tool")
            continue
        if v.get("noop"):
            row.update(status="noop", why=v["why"])
        elif v["passed"] is False:
            row.update(status="reverted", why=v["why"])
        else:
            y, row["status"], row["why"] = z, "done", v["why"]
            now = pa.metrics_for(cmp["after"], now["role"])
            row["midband_loss_db"] = cmp["metrics"].get("midband_loss_db")
        log(f"{stem} {st['atom']}: {row['status']}（{row.get('why', '')}）")
    return y, rows


# ============================================================ 素材
def load_recipes(path=None) -> dict:
    import yaml

    return yaml.safe_load((Path(path) if path else DATA / "recipes.yaml").read_text(encoding="utf-8-sig"))


def find_midi(folder: Path | None, given: list[str]) -> dict:
    """{分轨角色: MIDI 路径}。given 里的 角色=路径 优先，其次给的目录或文件，最后项目的 inbox/。"""
    from session_build import classify

    out: dict = {}

    def add(p: Path, force: bool) -> None:
        role = classify(p.stem, audio=False) or p.stem.lower()
        role = MIDI_ALIAS.get(role, role)
        if force or role not in out:
            out[role] = p

    if folder and folder.is_dir():
        for p in sorted([*folder.glob("*.mid"), *folder.glob("*.midi")]):
            add(p, False)
    for g in given or []:
        role, _, rest = g.partition("=")
        if rest and "/" not in role and "\\" not in role:
            if not Path(rest).is_file():
                raise UpgradeError(f"找不到 MIDI: {rest}")
            out[MIDI_ALIAS.get(role, role)] = Path(rest)
        elif Path(g).is_dir():
            for p in sorted([*Path(g).glob("*.mid"), *Path(g).glob("*.midi")]):
                add(p, True)
        elif Path(g).is_file():
            add(Path(g), True)
        else:
            raise UpgradeError(f"找不到 MIDI: {g}")
    return out


class Source:
    """一首歌的分轨、测量和中间结果。中间结果算一次就存着。"""

    def __init__(self, target: str, midi: list[str] | None = None, family: str | None = None, log=lambda s: None):
        import post_measure as pm
        import session_fx

        try:
            meta, _ = session_fx.open_source(target)
        except session_fx.SessionError as e:
            raise UpgradeError(str(e)) from None
        self.log, self.meta, self.folder = log, meta, Path(meta["source"])
        proj = self.folder.parent if (self.folder.parent / "project.json").is_file() else None
        self.out = proj / "06_mix" / "upgrade" if proj else self.folder.parent / "upgrade"
        self.title = proj.name if proj else self.folder.name
        self.family = family or (pm.family_for(meta["genre"]) if meta.get("genre") else "default")
        if self.family not in pm.families():
            raise UpgradeError(f"没有这个流派族: {self.family}（有 {', '.join(pm.families())}）")
        audio, self.inputs, self.notes = pm.load_parts(self.folder)
        self.audio = {k: (np.asarray(v[0], dtype=np.float64), v[1]) for k, v in audio.items()}
        if not self.audio:
            raise UpgradeError(f"{self.folder} 里没有能认出角色的分轨")
        self.path = {i["role"]: Path(i["path"]) for i in self.inputs}
        self.sr = {k: v[1] for k, v in self.audio.items()}
        self.midi = find_midi(proj / "inbox" if proj else self.folder, midi or [])
        self.mix = None
        if meta.get("reference"):
            self.mix, inp = pm._load_mix(Path(meta["reference"]))
            self.inputs.append(inp)
        self.catalog, self.report, self._cache = sr_.load_catalog(), {"tracks": {}, "relations": None}, {}

    def measure(self, stems: list[str]) -> None:
        import post_measure as pm
        from concurrent.futures import ThreadPoolExecutor

        need = [s for s in stems if s not in self.report["tracks"]]
        with ThreadPoolExecutor(max_workers=4) as ex:
            for s, res in zip(need, ex.map(lambda s: pm.measure_track(*self.audio[s], s), need)):
                self.report["tracks"][s] = res
        if self.report["relations"] is None and (len(self.audio) >= 2 or self.mix is not None) and len(set(self.sr.values())) == 1:
            try:
                self.report["relations"] = pm.measure_mix(self.audio, self.mix)
            except ValueError as e:                      # stems and song at two sample rates
                raise UpgradeError(str(e)) from None

    def flat(self, stem: str) -> dict:
        import post_atoms as pa

        return pa.metrics_for(self.report, POST_ROLE[stem], track=stem)

    def once(self, key: str, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    # midi 是这一步自己点名的 MIDI；不写就用这条轨的那一份。一条轨可以有几步各用各的
    def _tag(self, stem: str, midi=None) -> str:
        return stem if midi is None or midi == self.midi.get(stem) else f"{stem}|{midi}"

    def notes_for(self, stem: str, midi: Path | None = None) -> list[dict]:
        p = midi or self.midi.get(stem)
        if p is None:
            raise NothingToDo("没有这条轨的 MIDI：把 Suno 的 .mid 放进 inbox/，或用 --midi 角色=文件 指定（也可以先用 sp.py audio2midi 转一份）")
        from audio_to_midi import SMFError

        try:
            return self.once(f"midi:{self._tag(stem, midi)}", lambda: sr_.load_notes(p)[0])
        except SMFError as e:
            raise UpgradeError(f"{p.name} 不是合法的 MIDI 文件: {e}") from None

    def offset(self, stem: str, midi: Path | None = None) -> dict:
        """这条轨的 MIDI 偏移。同一次导出的几个 MIDI 偏移相同，自己的互相关太弱时用最可信的那条轨的（通常是鼓）。"""
        def one(k, m=None):
            return self.once(f"off:{self._tag(k, m)}", lambda: midi_offset(self.notes_for(k, m), *self.audio[k]))
        own = one(stem, midi)
        same = [k for k in self.midi if k in self.audio and k != stem and self.midi[k].parent == (midi or self.midi[stem]).parent]
        if own["corr"] >= OFFSET_TRUST or not same:
            return own
        for k in sorted(same, key=lambda k: ("drums", "percussion", "bass").index(k) if k in ("drums", "percussion", "bass") else 9)[:3]:
            try:
                best = one(k)
            except (UpgradeError, NothingToDo):
                continue
            if best["corr"] >= OFFSET_TRUST:
                return {**best, "from": f"{k}（自己的互相关只有 {own['corr']}）", "own_ms": _r(1000 * own["offset_s"], 1)}
        return own

    def line(self, stem: str, midi: Path | None = None) -> dict:
        def go():
            x, sr = self.audio[stem]
            notes = None
            if midi or stem in self.midi:
                raw = [n for n in self.notes_for(stem, midi) if n["ch"] != 9]
                if raw:
                    off = self.offset(stem, midi)["offset_s"]
                    notes = [dict(n, t0=max(0.0, n["t0"] + off), t1=max(0.0, n["t1"] + off)) for n in raw]
            return bass_line(x, sr, notes)
        return self.once(f"line:{self._tag(stem, midi)}", go)

    def hits(self, stem: str) -> dict:
        return self.once(f"hits:{stem}", lambda: detect_hits(*self.audio[stem]))


# ============================================================ 计划
def _trigger(src: Source, rec: dict, stem: str, unstable: dict) -> tuple[bool, str]:
    """这一层该不该建议。返回 (触发, 原因)。"""
    import post_atoms as pa

    ms, aid = src.flat(stem), rec.get("atom")
    if ms["silent"]:
        return False, "这条轨是静音占位"
    if rec["trigger"] == "request":
        return False, "点名才做（--enable 或在计划里改 enabled: true）"
    if rec["trigger"] == "cutoff":
        from fx_space import find_cutoff

        x, sr = src.audio[stem]
        c = find_cutoff(x, sr)
        if c["cutoff_hz"] is None:
            return False, f"没有测到高频截断（只有自然的滚降，频宽上沿约 {ms['m'].get('hf_cutoff_hz') or 0:.0f} Hz），不需要补"
        st = pa.resolve([aid], ms, src.family)[0]
        return st["status"] == "run", f"高频在 {c['cutoff_hz']:.0f} Hz 被截断，落差 {c['drop_db']:.0f} dB；{st['reason']}"
    st = pa.resolve([aid], ms, src.family)[0]
    hit = st["status"] in ("run", "manual")
    why = st["reason"]
    if not hit and rec.get("also_unstable"):
        line = src.line(stem)
        sp, lim = line.get("fund_spread_db"), unstable["value"]
        if sp is not None and line["notes"] >= unstable["min_notes"] and sp > lim:
            return True, f"各音的基频忽强忽弱：10%–90% 差 {sp} dB，超过 {lim} dB（整体低频够：{why}）"
        why += f"；各音基频的强弱差 {sp} dB，没超过 {lim} dB" if sp is not None else "；音太少或测不到基频，没法判断稳不稳"
    return hit, why


def build_plan(src: Source, what: list[str], recipes: dict, enable=(), disable=()) -> dict:
    """量一遍，把每条可能的层都列出来：开没开、为什么、参数。"""
    steps, unknown = [], set(enable) | set(disable)
    stems = [s for s in src.audio if s in POST_ROLE]
    rec_roles = {r for rec in recipes["layers"] if rec["what"] in what for r in rec["roles"]} | (set(recipes["repair"]["roles"]) if "repair" in what else set())
    todo = [s for s in stems if POST_ROLE[s] in rec_roles]
    src.log(f"测量 {'、'.join(todo) or '（没有对得上的分轨）'}")
    src.measure(todo)
    for s in todo:
        for rec in recipes["layers"]:
            if rec["what"] not in what or POST_ROLE[s] not in rec["roles"]:
                continue
            sid = f"{s}-{rec['id']}"
            try:
                hit, why = _trigger(src, rec, s, recipes["sub_unstable_db"])
            except (UpgradeError, NothingToDo) as e:
                hit, why = False, str(e)
            on = hit
            if rec["kind"] == "replay" and s not in src.midi:
                on, why = False, why + "；没有这条轨的 MIDI（放进 inbox/ 或用 --midi 指定）"
            params = copy.deepcopy(rec["params"])
            if rec["kind"] == "sub" and hit and rec["trigger"] == "atom":
                v = src.flat(s)["m"].get("band_sub_db")
                if "忽强忽弱" in why:
                    params["mode"] = "fill"
                elif v is not None:
                    params["rise_db"] = round(float(np.clip(-10.0 - v + 1.5, 1.5, params["max_rise_db"])), 1)
            row = {"id": sid, "name": rec["name"], "what": rec["what"], "kind": rec["kind"], "stem": s, "file": f"{s}.layer-{rec['id']}.wav", "atom": rec.get("atom"),
                   "triggered": bool(hit), "enabled": bool(on), "reason": why, "trim_db": 0.0}
            if rec.get("instrument"):
                row["instrument"] = rec["instrument"]
                if s in src.midi:
                    row["midi"] = str(src.midi[s])
            row["params"] = params
            if rec.get("replaces_atoms"):
                row["replaces_atoms"] = rec["replaces_atoms"]
            steps.append(row)
        if "repair" in what and POST_ROLE[s] in recipes["repair"]["roles"]:
            st = repair_steps(src.flat(s), POST_ROLE[s], src.family, recipes["repair"]["skip"])
            live = [q for q in st if q["status"] in ("run", "recheck") or (q["status"] == "manual" and q["atom"] == "REP.clip.declip")]
            adv = [f"{q['name']}：{q['reason']}。{q['tool']}" for q in st if q["status"] == "manual" and q["atom"] != "REP.clip.declip"]
            why = "；".join(f"{q['name']}（{q['reason']}）" for q in live) or "链里的修复步骤都没有触发"
            row = {"id": f"{s}-repair", "name": "音质修复", "what": "repair", "kind": "repair", "stem": s, "file": f"{s}.fix-repair.wav", "atom": None, "triggered": bool(live), "enabled": bool(live),
                   "reason": why, "trim_db": 0.0, "params": {"skip": [], "want": []}}
            b = src.flat(s)["m"].get("bleed_db")
            if b is not None and b > recipes["repair"]["bleed_advice_db"]["value"] and not any("分" in a for a in adv):
                adv.append(f"串音 {b} dB，太重：在 Suno 里用 Split from Mix 重取这条轨，或跑 sp.py separate")
            if adv:
                row["advice"] = adv
            steps.append(row)
    for row in steps:
        for names, val in ((enable, True), (disable, False)):
            if row["id"] in names:
                row["enabled"] = val
                unknown.discard(row["id"])
    if unknown:
        raise UpgradeError(f"没有这些层: {', '.join(sorted(unknown))}（有 {', '.join(r['id'] for r in steps)}）")
    return {"version": VERSION, "tool": "sp.py upgrade", "created": common.now_iso(), "title": src.title, "source": str(src.folder), "family": src.family, "what": list(what), "steps": steps}


def write_plan(plan: dict, path: Path) -> None:
    import yaml

    head = ("# 伴奏升级计划。改完用 sp.py upgrade <项目> --plan <这个文件> 重跑。\n"
            "# enabled 是开关；triggered 和 reason 是量出来的，不影响执行；trim_db 是在建议电平上再加减多少。\n"
            "# params 里的数都能改，含义见 references/post/instrument-upgrade.md。原分轨不会被改。\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(head + yaml.safe_dump(plan, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8", newline="\n")


def read_plan(path: Path, src: Source, recipes: dict) -> dict:
    """读计划并核对：层认得、轨在、必要的键齐。参数缺的用配方的默认值补。"""
    import yaml

    try:
        plan = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as e:
        raise UpgradeError(f"计划读不了: {e}") from None
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        raise UpgradeError("计划要是一个映射，里面有 steps 列表")
    base, seen, files = {r["id"]: r for r in recipes["layers"]}, set(), {}
    kinds = {r["kind"] for r in recipes["layers"]} | {"repair"}
    for i, s in enumerate(plan["steps"]):
        where = f"steps[{i}]"
        if not isinstance(s, dict) or not all(isinstance(s.get(k), str) for k in ("id", "kind", "stem")):
            raise UpgradeError(f"{where} 要有 id、kind、stem")
        if s["id"] in seen:
            raise UpgradeError(f"{where}: id {s['id']} 重复了")
        seen.add(s["id"])
        if s["kind"] not in kinds:
            raise UpgradeError(f"{where}: 不认识的 kind {s['kind']}（可以写 {'、'.join(sorted(kinds))}）")
        if not isinstance(s.get("enabled", False), bool):
            raise UpgradeError(f"{where}: enabled 要写 true 或 false")
        if s.get("enabled") and s["stem"] not in src.audio:
            raise UpgradeError(f"{where}: 没有 {s['stem']} 这条分轨（有 {'、'.join(src.audio)}）")
        rec = base.get(s["id"].partition("-")[2], {})
        s["params"] = {**copy.deepcopy(rec.get("params") or {}), **(s.get("params") or {})}
        s.setdefault("name", rec.get("name", s["id"]))
        s.setdefault("atom", rec.get("atom"))
        s.setdefault("what", rec.get("what", "repair" if s["kind"] == "repair" else "replay"))
        s.setdefault("reason", "计划里写的")
        s.setdefault("triggered", False)
        s.setdefault("trim_db", 0.0)
        name = Path(str(s.get("file") or f"{s['stem']}.layer-{s['id'].partition('-')[2] or s['id']}.wav")).name
        if Path(name).suffix.lower() != ".wav":
            raise UpgradeError(f"{where}: file 要以 .wav 结尾，现在是 {name}")
        if name.lower() in files:                   # Windows 不分大小写：同名的后一个会盖掉前一个，清单里却有两行，等于叠两遍
            raise UpgradeError(f"{where}: {s['id']} 和 {files[name.lower()]} 写的是同一个文件 {name}，改一个名字")
        files[name.lower()] = s["id"]
        s["file"] = name
        if s["kind"] == "replay":
            s.setdefault("instrument", rec.get("instrument"))
            if s["instrument"] not in src.catalog or s["instrument"] == "_broken":
                raise UpgradeError(f"{where}: 音色映射里没有 {s.get('instrument')}（用 --list-instruments 看）")
            if s.get("midi"):
                if not Path(s["midi"]).is_file():
                    raise UpgradeError(f"{where}: 找不到 MIDI {s['midi']}")
                src.midi.setdefault(s["stem"], Path(s["midi"]))
    return plan


# ============================================================ 渲染一层并验收
def render_step(src: Source, st: dict, log_path: Path | None) -> tuple[np.ndarray, dict]:
    x, sr = src.audio[st["stem"]]
    p, kind, stem = st["params"], st["kind"], st["stem"]
    if kind == "sub":
        drums = next((s for s in src.audio if s == "drums"), None)
        hits = src.hits(drums)["kick"] if drums and float(p.get("duck_db") or 0) > 0 else None
        y, info = sub_layer(x, sr, src.line(stem), p, hits)
        return y, {**info, "source": "跟着原轨基频合成的正弦" if p["wave"] == "sine" else "跟着原轨基频合成的三角波（低通过）", "license": "本脚本合成"}
    if kind in ("harmonics", "hf"):
        import fx_base
        import fx_registry
        import post_atoms as pa

        q = pa.resolve([st["atom"]], src.flat(stem), src.family, want=[st["atom"]])[0]
        y, inf = fx_base.run(fx_registry.get(q["fx"]), x, sr, {**q["params"], **p}, {})
        if inf.get("applied") is False or inf.get("skipped") or np.array_equal(y, x):
            raise NothingToDo(inf.get("reason") or inf.get("skipped") or "处理器没有改动")
        note = "由低音段生成的谐波" if kind == "harmonics" else "按截止频率以下的内容推出来的高频。补出来的高频不是原录音里的"
        return y - x, {**{k: v for k, v in inf.items() if k != "params"}, "source": note, "license": "来自原分轨"}
    if kind == "hits":
        return hit_layer(x, sr, src.hits(stem), p, src.catalog, log_path)
    if kind == "fx":
        return fx_layer(x, sr, p)
    inst = dict(src.catalog[st["instrument"]])
    midi = Path(st["midi"]) if st.get("midi") else None
    line = src.line(stem, midi) if inst["role"] == "bass" else None
    return replay_layer(x, sr, src.notes_for(stem, midi), inst, p, line, log_path, src.offset(stem, midi))


SHOW = ("lufs_i", "true_peak_dbtp", "crest_db", "transient_index_db", "band_sub_db", "band_bass_db", "band_low_mid_db", "band_mid_db", "band_presence_db", "band_high_db", "band_air_db", "hf_cutoff_hz", "low_corr", "width_db")


def judge(src: Source, st: dict, x: np.ndarray, layer: np.ndarray, info: dict, guards: dict) -> tuple[np.ndarray, dict]:
    """叠上去量一遍：响度超了就减，低频抵消、对不齐、没达到原子的目的就不收。返回 (可能减过电平的层, 结论)。"""
    import post_atoms as pa
    import post_measure as pm

    sr = src.sr[st["stem"]]
    lx, trim, res_note = pm.lufs_i(x, sr), 0.0, None
    lim = guards["max_lufs_rise_lu"]["value"]
    for _ in range(25):
        la = pm.lufs_i(x + layer, sr)
        rise = None if la is None or lx is None else la - lx
        if rise is None or rise <= lim:
            break
        layer, trim = layer * db2lin(-1.0), trim - 1.0
    y = x + layer
    # 频宽那一层要“8 kHz 以下没变”这种两版对比的数；别的层只加东西，前后各量一遍相减就够，省一半时间
    cmp = pm.compare_versions(x, y, sr, st["stem"]) if st["kind"] == "hf" else None
    if cmp:
        # compare_versions 先把两版调到一样响再比，补高频让整条轨响 0.2 LU，光这点增益差就会让 8 kHz 以下显示成 −31 dB；这里直接量新层
        cmp["metrics"]["below8k_diff_db"] = _r(_low_change(x, layer, sr), 1)
    pair = pm.measure_pair(x, layer, sr)["metrics"]
    before = src.report["tracks"][st["stem"]]["metrics"]
    after = cmp["after"]["metrics"] if cmp else pm.measure_track(y, sr, st["stem"])["metrics"]
    lo, hi = {"sub": (30, 100), "harmonics": (110, 800), "hf": (8000, 0)}.get(st["kind"]) or st["params"].get("band_hz") or (40, 0)
    low = {"30–60 Hz": (30, 60), "60–120 Hz": (60, 120), "层的频段": (lo, hi)}
    bands = {k: _r(band_db(y, sr, *v) - band_db(x, sr, *v)) for k, v in low.items()}
    checks = [{"name": "整条轨响度变化", "value": _r(rise), "limit": f"≤ {lim} LU", "passed": rise is None or rise <= lim + 0.01},
              {"name": "单声道里层的频段不变弱", "value": bands["层的频段"], "limit": f"≥ -{guards['max_band_loss_db']['value']} dB", "passed": bands["层的频段"] >= -guards["max_band_loss_db"]["value"]}]
    if st["kind"] in ("hits", "replay"):
        checks.append({"name": "单声道 40–120 Hz 不变弱", "value": _r(band_db(y, sr, 40, 120) - band_db(x, sr, 40, 120)), "limit": f"≥ -{guards['max_band_loss_db']['value']} dB",
                       "passed": band_db(y, sr, 40, 120) - band_db(x, sr, 40, 120) >= -guards["max_band_loss_db"]["value"]})
        e, cap = info["align_error_ms"], guards["max_align_ms" if st["kind"] == "hits" else "replay_align_ms"]["value"] + (float(st["params"].get("phase_ms") or 0))
        if info.get("align_unchecked"):
            res_note = "起音对没对齐量不出来（没有清楚的起音），位置按同一批 MIDI 的整体偏移放，要听"
        else:
            checks.append({"name": "起音差的中位数", "value": "量不出来" if e["median"] is None else e["median"], "limit": f"≤ {cap:g} ms", "passed": e["median"] is not None and e["median"] <= cap})
    if st["kind"] == "replay":
        ll = pm.lufs_i(layer, sr)
        d = None if ll is None or lx is None else _r(lx - ll)
        checks.append({"name": "比原轨低多少", "value": d, "limit": f"≥ {guards['min_below_source_lu']['value']} LU", "passed": d is not None and d >= guards["min_below_source_lu"]["value"] - 0.05})
    if st["kind"] == "sub":
        ph = info.get("phase_error_deg")
        checks.append({"name": "被抵消的音", "value": info["notes_cancelled"], "limit": "≤ 5%", "passed": info["notes_cancelled"] <= 0.05 * max(1, info["notes"])})
        if ph:
            checks.append({"name": "和原轨基频的相位差（90% 分位）", "value": ph["p90"], "limit": "≤ 20°", "passed": ph["p90"] <= 20})
    before, after = dict(before), dict(after, lufs_i=_r(la), true_peak_dbtp=_r(common.true_peak_db(y)))
    res = {"checks": checks, **({"caution": res_note} if res_note else {}), "band_change_db": bands, "level_cut_db": trim or None, "pair": {k: v for k, v in pair.items() if v is not None},
           "before": {k: before.get(k) for k in SHOW if before.get(k) is not None}, "after": {k: after.get(k) for k in SHOW if after.get(k) is not None}}
    if st.get("atom"):
        fit = {**{k: v for k, v in after.items()}, **{k: v for k, v in pair.items() if v is not None}}
        v = pa.verify(st["atom"], before, fit, cmp, None, src.family)
        # 有的原子是按“整条换掉”写的验收（例如铺底要求没有高频细线）。叠层时原轨还在，原轨自己就不满足、叠了也没变坏的，不算这一层的错
        bad = [c for c in v["checks"] if c["passed"] is False]
        sign = {"<=": -1, "<": -1, ">=": 1, ">": 1}
        same = [c for c in bad if c["basis"] == "after" and c["metric"] not in pair and before.get(c["metric"]) is not None and c["op"] in sign
                and (c["value"] - before[c["metric"]]) * sign[c["op"]] >= 0]
        if bad and len(same) == len(bad):
            v = {**v, "passed": None, "why": "；".join(c["why"] for c in same) + "。原轨本来就是这样，叠上以后没有变坏，不算这一层的问题（可以先做音质修复）"}
        res["atom_verify"] = {"passed": v["passed"], "why": v["why"]}
        if v.get("ear"):
            res["ear"] = v["ear"]
        if v["passed"] is False and not st.get("force"):
            checks.append({"name": f"原子 {st['atom']} 的验收", "value": v["why"], "limit": "", "passed": False})
    if st["stem"] == "bass" and "drums" in src.audio and st["what"] in ("bass", "replay") and src.sr["drums"] == sr:
        a, b = (pm._kick_bass(_mono(src.audio["drums"][0]), _mono(v), sr) for v in (x, y))
        res["kick_conflict"] = {k: [a.get(k), b.get(k)] for k in ("kick_bass_overlap", "kick_masked_ratio") if k in a or k in b}
    res["passed"] = all(c["passed"] for c in checks)
    return layer, res


EARS = {
    "sub": {"question": "低音", "options": ["B 更沉更稳", "听不出差别", "B 轰、发闷"]},
    "harmonics": {"question": "用手机外放听贝斯", "options": ["B 更听得见", "听不出差别", "B 发毛"]},
    "hits": {"question": "鼓", "options": ["B 更清楚更有力", "听不出差别", "B 像多敲了一下"]},
    "fx": {"question": "鼓", "options": ["B 更有力", "听不出差别", "B 太硬"]},
    "replay": {"question": "这件乐器", "options": ["B 更真更清楚", "听不出差别", "B 有错音，或像两件乐器没对齐"]},
    "hf": {"question": "高频", "options": ["B 更通透", "听不出差别", "B 有沙沙声"]},
    "repair": {"question": "修过的这条轨", "options": ["B 更干净", "听不出差别", "B 声音变闷了"]},
}


def write_preview(x, y, sr: int, stem: str, folder: Path, seconds: float = 25.0) -> list[str]:
    """最响的一段，A 是原轨、B 是叠好的，调到一样响再存（免得只是因为响就觉得好）。"""
    import post_measure as pm

    n, w = as2d(x).shape[0], int(seconds * sr)
    a = 0
    if n > w:
        hop = sr // 2
        p = np.add.reduceat(np.square(_mono(x)), np.arange(0, n, hop))
        c = np.concatenate([[0.0], np.cumsum(p)])
        k = min(int(seconds * 2), p.size)
        a = min(int(np.argmax(c[k:] - c[:-k])) * hop, n - w)
    pa_, pb = as2d(x)[a: a + w], as2d(y)[a: a + w]
    la, lb = pm.lufs_i(pa_, sr), pm.lufs_i(pb, sr)
    if la is not None and lb is not None:
        pb = pb * db2lin(la - lb)
    g = min(1.0, 0.98 / max(np.max(np.abs(pa_)), np.max(np.abs(pb)), 1e-9))
    out = []
    for name, v in (("A-original", pa_), ("B-upgraded", pb)):
        f = folder / f"{stem}.{name}.wav"
        common.write_wav(f, v * g, sr, "PCM_24")
        out.append(str(f))
    return out


# ============================================================ 主流程
def run_plan(src: Source, plan: dict, out: Path, recipes: dict, preview: bool = True) -> dict:
    """按计划做。返回报告；清单和音频写进 out。"""
    import yaml

    guards, results, layers, repl, t_all = recipes["guards"], [], [], [], time.perf_counter()
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "upgrade.log"
    stacked: dict[str, list[tuple[dict, np.ndarray]]] = {}
    for st in plan["steps"]:
        row = {k: st.get(k) for k in ("id", "name", "what", "kind", "stem", "atom", "triggered", "enabled", "reason", "advice") if st.get(k) is not None}
        results.append(row)
        if not st.get("enabled"):
            row["status"] = "disabled" if st.get("triggered") else "not_triggered"
            continue
        stem, t0 = st["stem"], time.perf_counter()
        x, sr = src.audio[stem]
        src.log(f"{st['id']} …")
        try:
            if stem not in POST_ROLE:
                raise UpgradeError(f"{stem} 不是伴奏分轨")
            if stem not in src.report["tracks"]:
                src.measure([stem])
            if st["kind"] == "repair":
                steps = repair_steps(src.flat(stem), POST_ROLE[stem], src.family, [*recipes["repair"]["skip"], *(st["params"].get("skip") or [])], st["params"].get("want") or [])
                y, rows = run_repair(x, sr, stem, src.flat(stem), steps, src.log)
                row["steps"] = [r for r in rows if r["status"] != "skip"]
                if not any(r["status"] == "done" for r in rows):
                    raise NothingToDo("没有一步真的改了声音：" + "；".join(f"{r['name']} {r['status']}" for r in row["steps"]))
                common.write_wav(out / st["file"], y.astype(np.float32), sr, "FLOAT")
                repl.append({"file": st["file"], "bus": BUS.get(POST_ROLE[stem], "music_bus"), "role": stem, "gain_db": 0.0, "source": str(src.path[stem].name), "what": "修过的分轨，代替原轨用；原轨没有动"})
                row.update(status="done", file=st["file"], ear=EARS["repair"])
                stacked.setdefault(stem, []).insert(0, (st, y - x))
            else:
                layer, info = render_step(src, st, log_path)
                if layer.shape != x.shape:
                    raise RuntimeError(f"层的形状 {layer.shape} 和原轨 {x.shape} 不一样")
                if float(st.get("trim_db") or 0):
                    layer = layer * db2lin(float(st["trim_db"]))
                layer, verdict = judge(src, st, x, layer, info, guards)
                row.update(info=info, **verdict)
                if not verdict["passed"]:
                    row["status"] = "reverted"
                    row["why"] = "；".join(f"{c['name']} {c['value']}（要 {c['limit']}）" if c["limit"] else str(c["value"]) for c in verdict["checks"] if not c["passed"])
                else:
                    common.write_wav(out / st["file"], layer.astype(np.float32), sr, "FLOAT")
                    row.update(status="done", file=st["file"], ear=row.get("ear") or EARS[st["kind"]])
                    al = info.get("align_error_ms", {}).get("median")
                    layers.append({"file": st["file"], "bus": BUS.get(POST_ROLE[stem], "music_bus"), "role": stem, "gain_db": 0.0,
                                   "align_checked": True if st["kind"] in ("sub", "harmonics", "fx", "hf") else bool(al is not None), "source": info["source"], "license": info["license"], "id": st["id"],
                                   **({"skip_atoms": st["replaces_atoms"]} if st.get("replaces_atoms") else {})})
                    stacked.setdefault(stem, []).append((st, layer))
        except NothingToDo as e:
            row.update(status="skipped", why=str(e))
        except sr_.ToolMissing as e:
            row.update(status="missing_tool", why=str(e))
        except Exception as e:  # noqa: BLE001 —— 一层坏了不影响别的层，原因写进报告
            row.update(status="failed", why=f"{type(e).__name__}: {e}"[:600])
        row["seconds"] = round(time.perf_counter() - t0, 1)
        src.log(f"  {row['status']}，{row['seconds']} 秒" + (f"：{row['why']}" if row.get("why") else ""))
    for key, hits in list(src._cache.items()):                                    # 找到的击打也留一份，能拿去改或导进工程
        if key.startswith("hits:"):
            write_hits(hits, key[5:], out)
    combined = combine(src, stacked, layers, guards, out, preview, results)
    for r in [*layers, *repl]:
        r["sha256"] = common.sha256_file(out / r["file"])
    man = {"version": VERSION, "tool": "sp.py upgrade", "created": common.now_iso(), "title": src.title, "base": str(src.folder),
           "base_sha256": {i["role"]: i["sha256"] for i in src.inputs if i["role"] in {r["role"] for r in [*layers, *repl]}},
           "how": "layers 里的文件和同名角色的分轨同采样率、同长度、同起点，直接相加；gain_db 是在文件自己的电平上再加多少，跟着这个角色的推子走。replacements 里的代替原分轨。skip_atoms 列的处理已经做在这一层里，混音链里不要再做一次。",
           "layers": layers, "replacements": repl}
    (out / "upgrade-layers.yaml").write_text(yaml.safe_dump(man, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8", newline="\n")
    same = {i["role"]: common.sha256_file(Path(i["path"])) == i["sha256"] for i in src.inputs}
    if not all(same.values()):
        raise RuntimeError(f"原文件在处理期间变了: {[k for k, v in same.items() if not v]}")
    return {"tool": "sp.py upgrade", "script": "instrument_upgrade.py", "version": VERSION, "created": common.now_iso(), "title": src.title, "source": str(src.folder), "family": src.family,
            "inputs": src.inputs, "originals_unchanged": True, "midi": {k: str(v) for k, v in src.midi.items()}, "notes": src.notes + (src.meta.get("notes") or []), "steps": results, "combined": combined,
            "outputs": [r["file"] for r in results if r.get("file")] + ["upgrade-layers.yaml"], "seconds": round(time.perf_counter() - t_all, 1),
            "assumptions": "触发线、电平、频段、验收线都是待确认假设（references/post/upgrade/recipes.yaml 和后期原子），没有盲听过"}


def write_hits(hits: dict, stem: str, out: Path) -> None:
    """击打表：CSV（件、秒、力度、峰值）和一份 MIDI（GM 键位）。"""
    rows = sorted(({"piece": k, "time_s": h["t"], "velocity": h["vel"], "peak": round(h["peak"], 4)} for k, v in hits.items() for h in v), key=lambda r: r["time_s"])
    if not rows:
        return
    (out / f"{stem}.hits.csv").write_text("piece,time_s,velocity,peak\n" + "".join(f"{r['piece']},{r['time_s']},{r['velocity']},{r['peak']}\n" for r in rows), encoding="utf-8", newline="\n")
    sr_.write_smf([{"t0": r["time_s"], "t1": r["time_s"] + 0.05, "pitch": PIECES[r["piece"]]["gm"], "vel": r["velocity"]} for r in rows], out / f"{stem}.hits.mid", drum=True)


def combine(src: Source, stacked: dict, layers: list[dict], guards: dict, out: Path, preview: bool, results: list[dict] | None = None) -> dict:
    """同一条轨叠了几层时，合起来再量一次；响度超了就把每一层一起往下减，写进清单的 gain_db。

    每一层单独过了，合起来不一定过：减到底还超，或者几层互相抵消让低频变弱，就从最响的一层开始撤，撤到过为止。
    起音没对过的层默认不进混音，要用户听过才打开，所以不管要不要试听片段都给这条轨写一份。"""
    import post_measure as pm

    res: dict = {}
    lim, loss = guards["max_lufs_rise_lu"]["value"], guards["max_band_loss_db"]["value"]
    for stem, rows in stacked.items():
        x, sr = src.audio[stem]
        fix = sum((v for s, v in rows if s["kind"] == "repair"), np.zeros_like(x))
        live = [(s, v) for s, v in rows if s["kind"] != "repair"]
        base, dropped = x + fix, []
        lx = pm.lufs_i(base, sr)
        rise = lambda y: 0.0 if lx is None else (pm.lufs_i(y, sr) or lx) - lx  # noqa: E731
        while True:
            add, cut = [v for _, v in live], 0.0
            total = sum(add, np.zeros_like(x))
            while add and cut > -12 and rise(base + total * db2lin(cut)) > lim:
                cut -= 0.5
            y = base + total * db2lin(cut)
            if len(add) + bool(np.any(fix)) < 2:          # 只有一份：judge 已经单独判过
                break
            low = band_db(y, sr, 40, 120) - band_db(base, sr, 40, 120)
            why = [f"减了 {-cut:g} dB 整条轨还是响了 {rise(y):.1f} LU（要 ≤ {lim:g}）"] if rise(y) > lim + 0.01 else []
            why += [f"单声道 40–120 Hz 变了 {low:+.1f} dB（要 ≥ -{loss:g}）"] if low < -loss else []
            if not why:
                break
            i = max(range(len(live)), key=lambda i: pm.lufs_i(live[i][1], sr) or -200.0)
            st, _ = live.pop(i)
            dropped.append(st["id"])
            layers[:] = [r for r in layers if r.get("id") != st["id"]]
            (out / st["file"]).unlink(missing_ok=True)
            for r in results or []:
                if r["id"] == st["id"]:
                    r.pop("file", None)
                    r.update(status="reverted", why="单独叠上过了，和这条轨的别的层或修复合起来没过，撤掉：" + "；".join(why))
        if not live and not np.any(fix):
            continue
        if cut:
            for r in layers:
                if r["role"] == stem:
                    r["gain_db"] = round(r["gain_db"] + cut, 1)
        res[stem] = {"layers": len(add), **({"dropped": dropped} if dropped else {}), "repaired": bool(np.any(fix)), "extra_cut_db": cut, "lufs": [_r(pm.lufs_i(x, sr)), _r(pm.lufs_i(y, sr))],
                     "true_peak_db": [_r(common.true_peak_db(x)), _r(common.true_peak_db(y))], "band_sub_change_db": _r(band_db(y, sr, 30, 60) - band_db(x, sr, 30, 60)),
                     "kinds": sorted({s["kind"] for s, _ in rows if s["id"] not in dropped})}
        if preview or any(r["role"] == stem and not r.get("align_checked") for r in layers):
            res[stem]["preview"] = [str(Path(p).relative_to(out)).replace("\\", "/") for p in write_preview(x, y, sr, stem, out / "preview")]
    return res


STATUS_ZH = {"done": "做了", "not_triggered": "没触发", "disabled": "触发了，计划里关着", "reverted": "做了又退回", "skipped": "不适合做", "missing_tool": "缺工具", "failed": "失败"}


def report_md(rep: dict) -> str:
    """报告的可读版。"""
    L = [f"# 伴奏升级报告：{rep['title']}", "", f"- 分轨：`{rep['source']}`；流派族：{rep['family']}；用时 {rep['seconds']} 秒", "- 原分轨没有改动（处理前后的 sha256 一致）", f"- {rep['assumptions']}", ""]
    done = [s for s in rep["steps"] if s["status"] == "done"]
    L += ["## 做了的层" if done else "## 没有做任何一层：没有测出需要做的问题，或没有通过验收", ""]
    for s in done:
        L += [f"### {s['id']}（{s['name']}）", f"- 文件：`{s['file']}`", f"- 为什么做：{s['reason']}"]
        inf = s.get("info") or {}
        if inf:
            L.append(f"- 来源：{inf['source']}；许可：{inf['license']}")
        if s["kind"] == "hf":
            L.append("- **补出来的高频不是原录音里的**，是按低一段的内容推出来的")
        for q in s.get("steps") or []:
            L.append(f"  - {q['name']}：{STATUS_ZH.get(q['status'], q['status'])}；{q.get('why') or q['reason']}")
        if s.get("checks"):
            L.append("- 验收：" + "；".join(f"{c['name']} {c['value']}（{c['limit']}）" for c in s["checks"] if c["limit"]))
        if s.get("caution"):
            L.append(f"- 注意：{s['caution']}")
        if s.get("atom_verify"):
            L.append(f"- 原子验收：{ {True: '过', False: '没过', None: '判不了'}[s['atom_verify']['passed']]}；{s['atom_verify']['why']}")
        if s.get("band_change_db"):
            L.append("- 能量变化：" + "，".join(f"{k} {v:+.1f} dB" for k, v in s["band_change_db"].items() if v is not None))
        for k, zh in (("align_error_ms", "起音差（毫秒）"), ("phase_error_deg", "和原轨基频的相位差（度）"), ("midi_offset_ms", "MIDI 整体要挪（毫秒）"), ("tuning_diff_cents", "音准差（音分）"), ("hits", "击打数")):
            if inf.get(k) is not None:
                v = inf[k]
                L.append(f"- {zh}：" + ("，".join(f"{a} {b}" for a, b in v.items()) if isinstance(v, dict) else str(v)))
        if s.get("kick_conflict"):
            L.append("- 和底鼓：" + "；".join(f"{ {'kick_bass_overlap': '低频重叠', 'kick_masked_ratio': '底鼓被盖住的比例'}[k]} {v[0]} → {v[1]}" for k, v in s["kick_conflict"].items()))
        if s.get("before"):
            L += ["", "| 指标 | 原轨 | 叠上以后 |", "|---|---|---|"] + [f"| {k} | {v} | {s['after'].get(k)} |" for k, v in s["before"].items()]
        L.append("")
    if rep.get("combined"):
        L += ["## 合起来", ""]
        for k, c in rep["combined"].items():
            L.append(f"- {k}：叠 {c['layers']} 层{'，另有修复' if c['repaired'] else ''}；响度 {c['lufs'][0]} → {c['lufs'][1]} LUFS；真峰值 {c['true_peak_db'][0]} → {c['true_peak_db'][1]} dBTP" + (f"；合起来超过 1 LU，每层再减 {-c['extra_cut_db']} dB（写在清单的 gain_db 里）" if c["extra_cut_db"] else "")
                     + (f"；合起来没过，撤掉了 {'、'.join(c['dropped'])}" if c.get("dropped") else ""))
        L += ["", "## 听题（A、B 两段一样响，先听 A 再听 B）", ""]
        n = 0
        for k, c in rep["combined"].items():
            if c.get("preview"):
                n += 1
                mine = [s for s in done if s["stem"] == k]
                kinds = [s["kind"] for s in mine]
                e = EARS[next((t for t in ("replay", "hits", "sub", "harmonics", "fx", "hf") if t in kinds), "repair")]   # 最容易听出毛病的那一类先问
                L.append(f"{n}. {k}：`{c['preview'][0]}` 和 `{c['preview'][1]}`（B 里有：{'、'.join(s['name'] for s in mine)}）。{e['question']}：  " + "　".join(f"{q} {o}" for q, o in zip("甲乙丙", e["options"])))
        L.append("")
    rest = [s for s in rep["steps"] if s["status"] != "done"]
    if rest:
        L += ["## 没做的，和原因", "", "| 层 | 结果 | 原因 |", "|---|---|---|"]
        L += [f"| {s['id']}（{s['name']}） | {STATUS_ZH[s['status']]} | {str(s.get('why') or s['reason']).replace('|', '/')} |" for s in rest] + [""]
    adv = [f"- {s['stem']}：{a}" for s in rep["steps"] for a in s.get("advice") or []]
    if adv:
        L += ["## 要你来定的", "", *adv, ""]
    if rep["notes"]:
        L += ["## 备注", "", *[f"- {n}" for n in rep["notes"]], ""]
    return "\n".join(L)


def list_instruments(as_json: bool) -> None:
    import studio_tools

    cat = sr_.load_catalog()
    rows = [{**e, "installed": bool(studio_tools.tool("sfz_library") and (studio_tools.tool("sfz_library") / e["file"]).is_file()) if "file" in e else studio_tools.soundfont() is not None} for k, e in cat.items() if k != "_broken"]
    if as_json:
        print(json.dumps({"instruments": rows, "broken": cat["_broken"]}, ensure_ascii=False, indent=1, default=str))
        return
    for e in rows:
        print(f"{e['id']:<20} {e['role']:<8} {e['name']}  音域 {e['range'][0]}–{e['range'][1]}  {e['license']}  {'能用' if e['status'] == 'ok' else '能用，缺部分功能'}{'' if e['installed'] else '  （本机没有）'}")
    for b in cat["_broken"]:
        print(f"不能用: {b['file']}：{b['symptom']}")


def main(argv=None, log=None) -> int:
    """log 是别的脚本调用时给的输出函数：进度和错误都走它，不碰标准输出。"""
    say = log or (lambda s: print(s, flush=True))
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py upgrade", description="伴奏升级：叠低音、鼓、采样乐器、被截断的高频，修音质。写新文件，不改原分轨；没测出问题就不做")
    ap.add_argument("target", nargs="?", help="项目名、项目目录，或分轨目录")
    ap.add_argument("--what", default="all", help="bass,drums,replay,bandwidth,repair,all（默认 all）")
    ap.add_argument("--plan", help="改过的 upgrade-plan.yaml；给了就不再重新判断触发")
    ap.add_argument("--write-plan-only", action="store_true", help="只写计划，不渲染")
    ap.add_argument("--enable", default="", help="点名打开的层，逗号分隔，例如 keyboard-piano")
    ap.add_argument("--disable", default="", help="点名关掉的层")
    ap.add_argument("--midi", action="append", default=[], help="角色=文件.mid，或一个目录；可以写几次")
    ap.add_argument("--family", help="流派族；不写按项目的模板认，认不出用 default")
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--no-preview", action="store_true", help="不写 A/B 试听片段（起音没对过、要听了才能用的那几条轨照写）")
    ap.add_argument("--list-instruments", action="store_true", help="列出采样乐器、音域、许可")
    ap.add_argument("--json", action="store_true", help="结果用 JSON 打到标准输出")
    a = ap.parse_args(argv)
    if a.list_instruments:
        list_instruments(a.json)
        return EXIT_OK
    if not a.target:
        say("要给一个项目或分轨目录（或用 --list-instruments）")
        return EXIT_INPUT
    log = (lambda s: None) if a.json and log is None else say
    split = lambda s: [v.strip() for v in s.split(",") if v.strip()]  # noqa: E731
    try:
        what = split(a.what)
        if bad := [w for w in what if w not in (*WHAT, "all")]:
            raise UpgradeError(f"--what 不认识 {', '.join(bad)}（可以写 {', '.join(WHAT)}, all）")
        what = list(WHAT) if "all" in what or not what else what
        recipes = load_recipes()
        t0 = time.perf_counter()
        src = Source(a.target, a.midi, a.family, log)
        out = Path(a.out).resolve() if a.out else src.out
        if out == src.folder.resolve():
            raise UpgradeError("输出目录不能是分轨目录自己：多出来的文件会让 05_stems 里一个角色对上两个文件")
        if a.plan:
            plan = read_plan(Path(a.plan), src, recipes)
            plan["steps"] = [s for s in plan["steps"] if s["what"] in what]
            ids = {s["id"] for s in plan["steps"]}
            if miss := [i for i in split(a.enable) + split(a.disable) if i not in ids]:
                raise UpgradeError(f"计划里没有这些层: {', '.join(miss)}")
            for s in plan["steps"]:
                s["enabled"] = (s.get("enabled", False) or s["id"] in split(a.enable)) and s["id"] not in split(a.disable)
        else:
            plan = build_plan(src, what, recipes, split(a.enable), split(a.disable))
        plan_path = out / "upgrade-plan.yaml"
        if not (a.plan and Path(a.plan).resolve() == plan_path):
            write_plan(plan, plan_path)
        prep = round(time.perf_counter() - t0, 1)
        if a.write_plan_only:
            if a.json:
                print(json.dumps({"plan": str(plan_path), "steps": plan["steps"], "seconds": prep}, ensure_ascii=False, indent=1))
            for s in plan["steps"]:
                log(f"[{'开' if s['enabled'] else '关'}] {s['id']}：{s['reason']}")
            log(f"计划写在 {plan_path}（{prep} 秒）")
            return EXIT_OK
        rep = run_plan(src, plan, out, recipes, not a.no_preview)
        rep["prepare_seconds"] = prep
        common.write_json(out / "upgrade-report.json", rep)
        (out / "upgrade-report.md").write_text(report_md(rep), encoding="utf-8", newline="\n")
    except UpgradeError as e:
        say(f"没有开始做: {e}")
        return EXIT_INPUT
    n = {k: sum(s["status"] == k for s in rep["steps"]) for k in STATUS_ZH}
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
    log(f"{'，'.join(f'{STATUS_ZH[k]} {v}' for k, v in n.items() if v)}。报告：{out / 'upgrade-report.md'}（测量 {prep} 秒，渲染和验收 {rep['seconds']} 秒）")
    return EXIT_FAIL if n["failed"] else EXIT_TOOL if n["missing_tool"] else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
