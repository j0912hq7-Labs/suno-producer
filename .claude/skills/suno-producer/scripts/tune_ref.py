"""tune_ref.py — 伴奏的标准音：这首歌的 A 是多少赫兹（2026-12-28）。

修音要修到和伴奏对得上，不是修到 440。变过速的歌、老录音、故意调低的歌，整首都离 440 几十音分；只看人声、往 440 拉，人声就和伴奏错开了。
给 vocal_chain.py（sp.py vocal）和 mix_tune.py（sp.py mix、post）用，点名修音时才量；没有自己的命令。只量，不碰音频。

量法：伴奏里 100 到 1200 Hz 的谱峰离十二平均律的格子多远，按强弱加权做圆周平均（一个半音绕一圈），每 20 秒一段各量一次再合起来。
峰不朝一边、或者各段对不上，就当没量到：鼓、噪声、和声很糊的伴奏都会这样，宁可说不知道。
量的是有音高的伴奏分轨相加；一条都没有，或者量不准，再量整曲减去人声剩下的。阈值在 references/post/tune-notes.yaml 的 reference，都是待确认假设。
"""
from __future__ import annotations

import math

import numpy as np
from scipy import signal

from tune_notes import config

A440 = 440.0
VOICES = ("lead_vocals", "backing_vocals", "rap_vocal", "vocals", "acapella", "harmony")
NO_PITCH = ("drums", "percussion")


def cents(hz: float) -> float:
    """标准音 hz 比 440 高多少音分。"""
    return 1200.0 * math.log2(hz / A440)


def relative(offset: float, a4_hz: float) -> float:
    """对着 440 量出来的整体偏差，换成对着 a4_hz 的，−50 到 50。"""
    return (offset - cents(a4_hz) + 50.0) % 100.0 - 50.0


def shifted(offset: float | None, a4_hz: float) -> float | None:
    """同 relative；量不出来的（None）还是 None，标准音是 440 的原样。"""
    return offset if offset is None or a4_hz == A440 else round(relative(offset, a4_hz), 1)


def measure(x: np.ndarray, sr: int, cfg: dict | None = None) -> dict | None:
    """一段声音整体离 440 多少音分：{cents, strength 峰有多朝一边（0 到 1）, spread 各段和整首差多少音分（中位数）}。没有声音、太短是 None。"""
    g = (cfg or config())["reference"]
    m = np.asarray(x, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    size = int(round(g["window_s"] * sr))
    size += size % 2
    if m.size < size or not np.any(m):
        return None
    nf = 1 << math.ceil(math.log2(size))
    f, t, z = signal.stft(m, sr, nperseg=size, noverlap=size // 2, nfft=nf, window="hann", boundary=None, padded=False)
    a = np.abs(z)
    lo, hi = np.searchsorted(f, [g["low_hz"], g["high_hz"]])
    p, mid = np.log(a + 1e-12), a[lo:hi]
    top = (mid > a[lo - 1: hi - 1]) & (mid >= a[lo + 1: hi + 1]) & (mid > g["peak_share"] * mid.max(axis=0, keepdims=True)) & (mid > 1e-3 * a.max())
    u, v, w = p[lo - 1: hi - 1], p[lo:hi], p[lo + 1: hi + 1]
    at = np.arange(lo, hi)[:, None] + np.clip(0.5 * (u - w) / (u - 2 * v + w - 1e-12), -0.5, 0.5)  # 三点抛物线，峰的位置准到格子以内
    w = np.where(top, mid, 0.0)
    turn = (w * np.exp(2j * np.pi * 12.0 * np.log2(at * sr / nf / A440))).sum(axis=0)
    k, w = (t // g["segment_s"]).astype(int), w.sum(axis=0)
    turn, w = (np.bincount(k, turn.real) + 1j * np.bincount(k, turn.imag)), np.bincount(k, w)
    live = w > 0.1 * w.max()  # 很安静的段（前奏、尾巴）不算
    if not live.any() or w.max() <= 0:
        return None
    each = turn[live] / w[live]
    both = each.mean()
    deg = lambda q: 100.0 * np.angle(q) / (2 * np.pi)  # noqa: E731
    c = float(deg(both))
    return {"cents": round(c, 1), "strength": round(float(abs(both)), 3), "spread": round(float(np.median(np.abs((deg(each) - c + 50.0) % 100.0 - 50.0))), 1)}


def _rest(mix: np.ndarray, voices: list[np.ndarray], sr: int) -> np.ndarray | None:
    """整曲减去人声分轨：先对齐，再按最小二乘的增益减。什么都不剩（清唱）是 None。"""
    import post_measure as pm

    n = min([mix.shape[0], *(v.shape[0] for v in voices)])
    mono = lambda v: np.asarray(v[:n], dtype=np.float64).mean(axis=1)  # noqa: E731
    y = mono(mix)
    for v in sorted((mono(v) for v in voices), key=lambda v: -float(v @ v)):
        if not np.any(v):
            continue
        got = pm._xcorr(y, v, sr, 50.0)
        if got is None:  # 已经减干净了，或者这一条里没有声音
            continue
        lag = int(round(got[0]))
        v = np.roll(v, lag)
        v[: max(lag, 0)] = 0.0
        if lag < 0:
            v[lag:] = 0.0
        if np.any(v):
            y = y - v * float(y @ v) / float(v @ v)
    whole = mono(mix)
    return y if float(y @ y) > 1e-8 * float(whole @ whole) else None  # 比整曲低 80 dB：只剩算出来的零头


def reference(stems: dict[str, np.ndarray], sr: int, mix=None, cfg: dict | None = None) -> dict:
    """这首歌的标准音。stems 是 {角色: 声音}，mix 是整曲（可以没有，也可以是到用时才读的函数）。

    返回 {a4_hz 修音对着它修, sure 量准了没有, cents 伴奏离 440 多少音分, strength, spread, used 量的是什么, why 没量准的原因}。
    伴奏离 440 不到 min_offset_cents 时 a4_hz 就是 440.0，和不量完全一样。"""
    cfg = cfg or config()
    g, tried = cfg["reference"], []
    band = {k: v for k, v in stems.items() if k not in VOICES + NO_PITCH and np.any(v)}
    if band:
        n = max(v.shape[0] for v in band.values())
        s = np.zeros(n)
        for v in band.values():
            s[: v.shape[0]] += np.asarray(v, dtype=np.float64).mean(axis=1)
        tried.append(("、".join(band), s))
    voices = [v for k, v in stems.items() if k in VOICES]

    def later():  # 分轨够用就不用读整曲
        m = mix() if callable(mix) else mix
        return None if m is None or not voices else _rest(m, voices, sr)

    why = "没有带音高的伴奏分轨，也没有整曲"
    for used, s in [*tried, ("整曲减去人声", None)]:
        s = later() if s is None else s
        got = None if s is None else measure(s, sr, cfg)
        if got is None:
            continue
        if got["strength"] < g["min_strength"] or got["spread"] > g["max_spread_cents"]:
            why = f"伴奏的标准音量不准（量的是{used}）"
            continue
        off = abs(got["cents"]) >= g["min_offset_cents"]
        return {"a4_hz": round(A440 * 2.0 ** (got["cents"] / 1200.0), 2) if off else A440, "sure": True, **got, "used": used, "why": ""}
    return {"a4_hz": A440, "sure": False, "cents": None, "strength": None, "spread": None, "used": None, "why": why}


def words(ref: dict, a4_hz: float, lead_cents: float | None, cfg: dict | None = None, *, table: str | None = None) -> list[str]:
    """写进报告的话。伴奏就在 440 附近时一句都没有。lead_cents 是主唱整条离 440 多少音分；table 是照着修的逐音表，它记着出表时用的标准音。"""
    g, out = (cfg or config())["reference"], []
    side = lambda c: f"比 440 {'高' if c > 0 else '低'} {abs(c):.0f} 音分" if abs(c) >= 0.5 else "就在 440"  # noqa: E731
    there = ref["sure"] and abs(relative(ref["cents"], a4_hz)) < g["min_offset_cents"]  # 不是的话，就是计划里自己写的数
    if a4_hz != A440:
        c = cents(a4_hz)
        out.append(f"修音对着 {a4_hz:g} Hz 修，不往 440 拉：" + (f"{table} 就是照这个标准音出的" if table else f"伴奏的标准音就在那里，{side(c)}（量的是{ref['used']}）" if there else "计划的 tune 里写的 a4_hz")
                   + "。逐音表里的音名也按它算" + ("；离得这么远，音名可能和你平时写的差半个音，调也要按它来给" if abs(c) > 35 else ""))
    if ref["sure"] and not there:
        out.append(f"伴奏的标准音量出来{side(ref['cents'])}，{table or '计划'}用的是 {a4_hz:g} Hz：照它修，人声和伴奏会差 {abs(relative(ref['cents'], a4_hz)):.0f} 音分。要跟着伴奏，就不给{'表，重新出一张' if table else '计划，重新跑一遍'}")
    if not ref["sure"] and a4_hz == A440 and lead_cents is not None and abs(lead_cents) > g["no_ref_warn_cents"]:
        out.append(f"没有伴奏可对，按 440 拉的；人声整条{side(lead_cents)}，要是整首歌都偏，别用这版。{ref['why']}：把伴奏一起给进来就会对着它修")
    return out
