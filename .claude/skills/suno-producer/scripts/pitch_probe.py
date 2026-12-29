"""pitch_probe.py — 用频谱量单声部的音高，给修音验收用（2026-12-28）。

为什么另写一把尺子：修音自己用 fx_space.track_f0（时域的 YIN）决定改哪里、改多少，再用它验收等于自己给自己打分。
本机实测过（probe-pitch）：一个偏高 30 音分的音修完还剩 9 音分，PESTO 读成 0。这里只看频谱：高斯窗下，正弦的对数幅度谱
就是一条抛物线，三点插值能精确找到谐波峰，再按谐波次数做加权最小二乘，得到基频。和修音的检测器没有共用的代码和假设。

  spectral_f0     逐帧量基频。默认全音域找，能发现八度错误；也可以给每帧一个猜测，只在它附近找
  harmonic_share  每帧的能量有几成落在这个基频的各次谐波上；单个人声接近 1，和声、伴奏、重混响会低（自测里挑干净的音用）

合成人声上的误差由 selftest_tune.py 检查：中位数小于 1 音分，95% 的帧小于 3 音分。
只读，不改音频；没有命令行。依赖只有 numpy、scipy。
"""
from __future__ import annotations

import math

import numpy as np
from scipy import fft as sfft
from scipy import signal

TOP_HZ = 4200.0  # 用到的谐波不超过这里
_CHUNK = 512


def cents(f, ref: float = 440.0):
    """赫兹转音分（A4 = 6900）。"""
    with np.errstate(divide="ignore", invalid="ignore"):
        return 6900.0 + 1200.0 * np.log2(np.asarray(f, dtype=np.float64) / ref)


def _down(x, sr: int) -> tuple[np.ndarray, float]:
    """取中间声道，降到 11–12 kHz 左右：只量基频，高频用不着。"""
    x = np.asarray(x, dtype=np.float64)
    m = x if x.ndim == 1 else x.mean(axis=1)
    q = max(1, int(sr // 11000))
    return (signal.resample_poly(m, 1, q) if q > 1 else m), sr / q


def _spectra(v: np.ndarray, fs: float, times: np.ndarray, sigma_s: float, nfft: int) -> np.ndarray:
    """每个时刻一帧高斯窗的幅度谱（补零到 nfft）。"""
    half = int(math.ceil(3.2 * sigma_s * fs))
    k = np.arange(-half, half + 1)
    at = np.round(times * fs).astype(np.int64)
    frac = times * fs - at  # 窗心不取整，帧时刻才准
    pad = np.concatenate([np.zeros(half + 1), v, np.zeros(half + 1)])
    idx = np.clip(at, 0, len(v) - 1)[:, None] + k[None, :] + half + 1
    w = np.exp(-0.5 * ((k[None, :] - frac[:, None]) / (sigma_s * fs)) ** 2)
    return np.abs(sfft.rfft(pad[idx] * w, nfft, axis=1))


def _coarse(mag: np.ndarray, df: float, lo: float, hi: float, harmonics: int, guess=None, span: float = 300.0):
    """谐波处的对数幅度减去谐波之间的对数幅度，取最大的候选；给了 guess 就只看它上下 span 音分。返回 (基频, 得分)。

    只加谐波的话，低八度的候选能把所有峰都收进来，高八度的候选也只踩在真的峰上。减掉谐波之间 1/2、1/3、2/3 处的幅度以后，
    低八度候选踩空一半，高八度候选的 1/2 处、三倍频候选的 1/3 和 2/3 处都是真的峰，会被扣掉。
    先把谱换到对数频率轴（10 音分一格），第 h 次谐波就只是平移固定的格数。
    """
    step = 10.0
    axis = lo / 3.0 * 2 ** (np.arange(0, 1200 * math.log2(3.0 * TOP_HZ / lo), step) / 1200.0)
    lg = np.log(np.maximum(mag, 1e-3 * mag.max(axis=1, keepdims=True) + 1e-15))
    b = axis / df
    i = np.minimum(b.astype(np.int64), mag.shape[1] - 2)
    fr = b - i
    q = lg[:, i] * (1 - fr) + lg[:, i + 1] * fr
    first = int(round(1200 * math.log2(3.0) / step))
    count = int(1200 * math.log2(hi / lo) / step) + 1
    score, used = np.zeros((mag.shape[0], count)), np.zeros(count)
    for h in range(1, harmonics + 1):
        top = first + int(round(1200 * math.log2(h) / step))
        m = min(count, axis.size - top)
        if m <= 0:
            break
        w = h ** -0.4
        used[:m] += w
        for at, sign in ((h, 1.0), (h - 0.5, -0.5), (h - 1 / 3, -0.25), (h - 2 / 3, -0.25)):
            k = first + int(round(1200 * math.log2(at) / step))
            score[:, :m] += sign * w * q[:, k: k + m]
    score /= np.maximum(used, 1e-9)
    grid = axis[first: first + count]
    if guess is not None:
        score[np.abs(cents(grid)[None, :] - cents(guess)[:, None]) > span] = -np.inf
    k = score.argmax(axis=1)
    return grid[k], score[np.arange(len(k)), k]


def _refine(mag: np.ndarray, df: float, guess: np.ndarray, harmonics: int) -> tuple[np.ndarray, np.ndarray]:
    """在每次谐波附近找真正的峰（对数谱三点抛物线），按 幅度 × 次数 加权求基频；离群的谐波丢掉再算一次。返回 (基频, 用上的谐波数)。"""
    n, bins = mag.shape
    rows = np.arange(n)
    f = guess.copy()
    hs = np.arange(1, harmonics + 1)
    peak = np.full((n, hs.size), np.nan)
    amp = np.zeros((n, hs.size))
    for j, h in enumerate(hs):
        c = f * h / df
        w = np.maximum(np.minimum(0.30 * f, 0.06 * f * h + 12.0) / df, 2.0)
        ok = (f * h < TOP_HZ) & (c + w + 2 < bins)
        span = int(np.ceil(np.nanmax(np.where(ok, w, 2.0)))) + 1
        k = np.clip(np.round(np.where(ok, c, 5)).astype(np.int64)[:, None] + np.arange(-span, span + 1)[None, :], 1, bins - 2)
        near = np.abs(k - np.where(ok, c, 5)[:, None]) <= w[:, None]
        z = np.where(near, mag[rows[:, None], k], -1.0)
        best = k[rows, z.argmax(axis=1)]
        a, b, d = (np.log(np.maximum(mag[rows, best + o], 1e-15)) for o in (-1, 0, 1))
        den = a - 2 * b + d
        real = ok & (b >= a) & (b >= d) & (den < 0)
        off = np.where(real, 0.5 * (a - d) / np.where(den == 0, -1.0, den), 0.0)
        peak[:, j] = np.where(real, (best + off) * df, np.nan)
        amp[:, j] = np.where(real, mag[rows, best], 0.0)
    amp /= np.maximum(amp.max(axis=1, keepdims=True), 1e-15)
    amp[amp < 0.01] = 0.0  # 比最强的谐波低 40 dB 以上的不用
    for lim in (0.03, 0.012):
        dev = np.abs(np.nan_to_num(peak, nan=0.0) / hs / f[:, None] - 1.0)
        w = np.where(np.isfinite(peak) & (dev < lim), amp, 0.0)
        num, den = (w * hs * np.nan_to_num(peak)).sum(axis=1), (w * hs * hs).sum(axis=1)
        f = np.where(den > 0, num / np.maximum(den, 1e-15), np.nan)
    return f, (w > 0).sum(axis=1)


def spectral_f0(x, sr: int, times, guess=None, *, span_cents: float = 300.0, lo: float = 60.0, hi: float = 1100.0,
                harmonics: int = 12, min_score: float = 1.0, floor_db: float = -55.0) -> np.ndarray:
    """逐帧量基频（赫兹），量不出来的帧是 NaN。

    不给 guess 就在 lo–hi 全音域找，能发现八度错误；给了（每帧一个赫兹数，NaN 的帧不量）就只在它上下 span_cents 音分里找。
    先粗找（10 音分一格），再在每次谐波附近找真正的峰。窗是高斯窗，标准差按音高取 7–13 毫秒，等于看前后约 20 毫秒。
    """
    times = np.asarray(times, dtype=np.float64)
    v, fs = _down(x, sr)
    out = np.full(times.size, np.nan)
    if v.size < 64 or not times.size:
        return out
    nfft = 1 << int(math.ceil(math.log2(fs / 3.0)))  # 频点间隔约 2–3 Hz，抛物线插值再细分
    df = fs / nfft
    n = max(3, int(0.03 * fs))
    env = np.sqrt(np.maximum(signal.oaconvolve(v**2, np.ones(n) / n, mode="same"), 0.0))
    level = env[np.clip(np.round(times * fs).astype(np.int64), 0, v.size - 1)]
    live = level > max(float(env.max()) * 10 ** (floor_db / 20.0), 1e-7)
    if guess is not None:
        guess = np.broadcast_to(np.asarray(guess, dtype=np.float64), times.shape)
        live = live & np.isfinite(guess)
    rough = np.full(times.size, np.nan)
    todo = np.flatnonzero(live)
    for s in range(0, todo.size, _CHUNK):
        i = todo[s:s + _CHUNK]
        f, sc = _coarse(_spectra(v, fs, times[i], 0.012, nfft), df, lo, hi, harmonics, None if guess is None else guess[i], span_cents)
        rough[i] = np.where(sc >= min_score, f, np.nan)
    todo = np.flatnonzero(np.isfinite(rough))
    sig = np.clip(1.25 / rough, 0.007, 0.013)
    for lo_s, hi_s in ((0.0, 0.0085), (0.0085, 0.0105), (0.0105, 1.0)):  # 窗长分三档，同档一起算
        g = todo[(sig[todo] >= lo_s) & (sig[todo] < hi_s)]
        for s in range(0, g.size, _CHUNK):
            i = g[s:s + _CHUNK]
            f, used = _refine(_spectra(v, fs, times[i], float(np.median(sig[g])), nfft), df, rough[i], harmonics)
            need = np.where(rough[i] * 3 < TOP_HZ, 2, 1)
            out[i] = np.where((used >= need) & (np.abs(cents(f) - cents(rough[i])) < 60.0), f, np.nan)
    return out


def harmonic_share(x, sr: int, times, f0, *, sigma_s: float = 0.016, top_hz: float = 3000.0) -> np.ndarray:
    """每帧 60–3000 Hz 的能量有几成落在 f0 的各次谐波上（0–1）。f0 是 NaN 的帧给 NaN。

    窗标准差 16 毫秒（谱线半宽约 10 Hz），每条谐波收上下 2.6 个谱线宽。另一个声部、混响里上一个音的尾巴、伴奏都落在谐波之间。
    """
    times, f0 = np.asarray(times, dtype=np.float64), np.asarray(f0, dtype=np.float64)
    v, fs = _down(x, sr)
    out = np.full(times.size, np.nan)
    if v.size < 64:
        return out
    nfft = 1 << int(math.ceil(math.log2(fs / 3.0)))
    df = fs / nfft
    wide = 2.6 / (2 * math.pi * sigma_s)
    k = np.arange(nfft // 2 + 1) * df
    band = (k >= 60.0) & (k <= top_hz)
    todo = np.flatnonzero(np.isfinite(f0))
    for s in range(0, todo.size, _CHUNK):
        i = todo[s:s + _CHUNK]
        p = _spectra(v, fs, times[i], sigma_s, nfft)[:, band] ** 2
        h = k[band][None, :] / f0[i][:, None]
        gap = np.abs(h - np.maximum(np.round(h), 1.0)) * f0[i][:, None]
        tot = p.sum(axis=1)
        out[i] = np.where(tot > 1e-20, (p * (gap <= wide * np.maximum(1.0, h * 0.12))).sum(axis=1) / np.maximum(tot, 1e-20), np.nan)
    return out
