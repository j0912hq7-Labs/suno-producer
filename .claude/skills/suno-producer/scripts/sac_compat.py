"""Run without the native modules Windows Smart App Control tends to block.

Smart App Control refuses unsigned .pyd files that have no reputation, and the list changes from day to day: numba,
pandas, pedalboard_native, msgpack and sklearn have all been refused on one machine. Everything here needs numpy and
scipy only, plus soxr when it loads. New scripts must not depend on numba, llvmlite, pandas, librosa, pedalboard or
resampy (see references/software-stack.md). Never switch Smart App Control off, re-sign or replace a blocked file:
that is the user's security setting.

What replaced what (results are unchanged unless marked):
  limiter release  numba loop               -> release_pass(), exact vectorised form (|diff| < 1e-9)
  master EQ        pedalboard.PeakFilter    -> peaking_sos(), the same RBJ / JUCE biquad, run by scipy
  Matchering       statsmodels.api, resampy -> import_matchering(): statsmodels' own compiled lowess without the
                                               package init that imports pandas; soxr / scipy for the one resample
  chroma, tempo    librosa                  -> chroma(), tempo() — CHANGED: same kind of estimate, not identical
"""
from __future__ import annotations

import importlib
import importlib.util
import math
import sys
import types
from pathlib import Path

import numpy as np

# Text Windows puts in the ImportError when Code Integrity refuses a DLL (Korean, English, Chinese, Japanese).
BLOCK_MARKERS = ("애플리케이션 제어 정책", "Application Control policy", "应用程序控制策略", "應用程式控制原則", "アプリケーション制御ポリシー")
AVOID = ("numba", "llvmlite", "pandas", "librosa", "pedalboard", "resampy", "sklearn")


def is_blocked_message(text: str) -> bool:
    return any(m in (text or "") for m in BLOCK_MARKERS)


# --------------------------------------------------------------------------------------------- limiter release
def release_pass(g_smooth, rel_coef: float, block: int = 1 << 18) -> np.ndarray:
    """Exact vectorised form of the release loop

        out[i] = min(g[i], 1 - (1 - out[i-1]) * c),  out[-1] = 1

    With d = 1 - out and a = 1 - g this is d[i] = max(a[i], c * d[i-1]) = max_{j<=i} a[j] * c**(i-j), i.e. a
    cumulative maximum in the log domain. Done block by block so the exponents stay small and nothing overflows.
    """
    g = np.asarray(g_smooth, dtype=np.float64)
    n = g.shape[0]
    out = np.empty(n)
    if n == 0:
        return out
    c = float(rel_coef)
    a = np.clip(1.0 - g, 0.0, None)
    if c <= 0.0:
        return 1.0 - a
    lc = math.log(min(c, 1.0))
    d_prev = 0.0
    for s in range(0, n, block):
        aa = a[s : s + block]
        j = np.arange(aa.shape[0], dtype=np.float64)
        with np.errstate(divide="ignore"):
            la = np.log(aa)
        logd = np.maximum.accumulate(la - j * lc) + j * lc
        if d_prev > 0.0:
            logd = np.maximum(logd, math.log(d_prev) + (j + 1.0) * lc)
        d = np.exp(logd)
        out[s : s + aa.shape[0]] = 1.0 - d
        d_prev = float(d[-1])
    return out


def release_pass_loop(g_smooth, rel_coef: float) -> np.ndarray:
    """The original per-sample loop, kept as the reference the self-test compares against (slow: tests only)."""
    g = np.asarray(g_smooth, dtype=np.float64)
    out = np.empty(g.shape[0])
    prev = 1.0
    for i in range(g.shape[0]):
        up = 1.0 - (1.0 - prev) * rel_coef
        prev = out[i] = g[i] if g[i] < up else up
    return out


# --------------------------------------------------------------------------------------------- EQ
def peaking_sos(freq_hz: float, gain_db: float, q: float, sr: int) -> np.ndarray:
    """RBJ peaking biquad as one SOS row. Same coefficients as JUCE's makePeakFilter, which pedalboard.PeakFilter uses."""
    A = 10.0 ** (gain_db / 40.0)
    w = 2.0 * math.pi * max(float(freq_hz), 2.0) / sr
    alpha = math.sin(w) / (2.0 * q)
    c2 = -2.0 * math.cos(w)
    b0, b1, b2 = 1.0 + alpha * A, c2, 1.0 - alpha * A
    a0, a1, a2 = 1.0 + alpha / A, c2, 1.0 - alpha / A
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]])


def apply_peaking_eq(x: np.ndarray, sr: int, bands) -> np.ndarray:
    """x is (n, channels). bands: [{freq, gain_db, q}] as in the genre templates."""
    bands = list(bands or [])
    if not bands:
        return x.astype(np.float32)
    from scipy.signal import sosfilt

    sos = np.vstack([peaking_sos(float(b["freq"]), float(b["gain_db"]), float(b.get("q", 1.0)), sr) for b in bands])
    return sosfilt(sos, x.astype(np.float64), axis=0).astype(np.float32)


# --------------------------------------------------------------------------------------------- resampling
def resample(x, sr_from: int, sr_to: int, axis: int = 0):
    """soxr (very high quality) when it loads, otherwise scipy's polyphase filter."""
    sr_from, sr_to = int(sr_from), int(sr_to)
    if sr_from == sr_to:
        return x
    x = np.asarray(x)
    moved = axis not in (0, -x.ndim) and x.ndim > 1
    xx = np.moveaxis(x, axis, 0) if moved else x
    try:
        import soxr

        y = soxr.resample(np.ascontiguousarray(xx, dtype=np.float64 if xx.dtype == np.float64 else np.float32), sr_from, sr_to, quality="VHQ")
    except Exception:  # noqa: BLE001  (missing, or refused by Smart App Control)
        from scipy.signal import resample_poly

        g = math.gcd(sr_from, sr_to)
        y = resample_poly(xx, sr_to // g, sr_from // g, axis=0)
    return np.moveaxis(y, 0, axis) if moved else y


# --------------------------------------------------------------------------------------------- Matchering
def matchering_version() -> str | None:
    """Version of the matchering installed in THIS environment (None = not installed). Does not import it."""
    from importlib import metadata

    try:
        return metadata.version("matchering")
    except metadata.PackageNotFoundError:
        return None


def _bundles_its_own(version: str | None) -> bool:
    """True from 2.1 on. An unreadable version is treated as old: the shims below are harmless then."""
    parts = [int(p) for p in (version or "").split(".")[:2] if p.isdigit()]
    return len(parts) == 2 and tuple(parts) >= (2, 1)


def import_matchering():
    """Import matchering without statsmodels.api (which imports pandas) and resampy (which imports numba).

    Matchering itself uses two things from them: statsmodels' compiled lowess, loaded here from its own module with
    the package initialiser skipped, and resampy.resample(x, sr_from, sr_to, axis=0), served by resample() above.
    """
    if "matchering" in sys.modules:
        return sys.modules["matchering"]
    if _bundles_its_own(matchering_version()):   # : nothing to shim, and statsmodels may be absent
        return importlib.import_module("matchering")
    if "resampy" not in sys.modules:
        shim = types.ModuleType("resampy")
        shim.resample = lambda x, sr_orig, sr_new, axis=-1, **_: resample(x, sr_orig, sr_new, axis=axis)
        shim.__suno_shim__ = True
        sys.modules["resampy"] = shim
    if "statsmodels.api" not in sys.modules:
        spec = importlib.util.find_spec("statsmodels")
        if spec is None or not spec.origin:
            raise ImportError("没有安装 statsmodels（Matchering 用它的 lowess 平滑）")
        sm = importlib.import_module("statsmodels")  # its __init__ only reads the version
        if "statsmodels.nonparametric" not in sys.modules:
            pkg = types.ModuleType("statsmodels.nonparametric")
            pkg.__path__ = [str(Path(spec.origin).parent / "nonparametric")]
            pkg.__package__ = "statsmodels.nonparametric"
            sys.modules["statsmodels.nonparametric"] = pkg
        lowess_mod = importlib.import_module("statsmodels.nonparametric.smoothers_lowess")
        api = types.ModuleType("statsmodels.api")
        api.nonparametric = types.SimpleNamespace(lowess=lowess_mod.lowess)
        api.__suno_shim__ = True
        sys.modules["statsmodels.api"] = api
        sm.api = api
    return importlib.import_module("matchering")


# --------------------------------------------------------------------------------------------- chroma / tempo
def _frames_mag(y: np.ndarray, n_fft: int, hop: int) -> np.ndarray:
    """|STFT| as (frames, bins), Hann window, frames centred like librosa (reflect padding)."""
    y = np.asarray(y, dtype=np.float32)
    y = np.pad(y, n_fft // 2, mode="reflect") if y.shape[0] > n_fft // 2 else np.pad(y, (n_fft // 2, n_fft // 2))
    if y.shape[0] < n_fft:
        y = np.pad(y, (0, n_fft - y.shape[0]))
    win = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(y, n_fft)[::hop]
    out = np.empty((frames.shape[0], n_fft // 2 + 1), dtype=np.float32)
    step = 2048
    for s in range(0, frames.shape[0], step):  # bounded memory
        out[s : s + step] = np.abs(np.fft.rfft(frames[s : s + step] * win, axis=1))
    return out


def chroma(y: np.ndarray, sr: int, n_fft: int = 4096, hop: int = 4096, fmin: float = 65.0, fmax: float = 2100.0) -> np.ndarray:
    """12 x frames pitch-class energy (C = 0) from an STFT, each frame scaled to max 1 like librosa's norm=inf.

    Replaces librosa.feature.chroma_stft / chroma_cqt: the same kind of estimate, not numerically identical.
    """
    mag = _frames_mag(y, n_fft, hop)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    sel = (freqs >= fmin) & (freqs <= fmax)
    pc = (np.round(12.0 * np.log2(freqs[sel] / 440.0)).astype(int) + 9) % 12
    m = np.zeros((sel.sum(), 12), dtype=np.float32)
    m[np.arange(sel.sum()), pc] = 1.0
    c = (mag[:, sel] ** 2) @ m  # (frames, 12)
    peak = c.max(axis=1, keepdims=True)
    c = np.divide(c, peak, out=np.zeros_like(c), where=peak > 0)
    return c.T


def onset_envelope(y: np.ndarray, sr: int, n_fft: int = 2048, hop: int = 256) -> np.ndarray:
    """Spectral flux of the log-compressed magnitude, half-wave rectified, averaged over bins up to 8 kHz."""
    mag = _frames_mag(y, n_fft, hop)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    s = np.log1p(100.0 * mag[:, freqs <= 8000.0])
    flux = np.maximum(0.0, np.diff(s, axis=0)).mean(axis=1)
    return np.concatenate([[0.0], flux])


def tempo(y: np.ndarray, sr: int, hop: int = 256, start_bpm: float = 120.0, lo_bpm: float = 30.0, hi_bpm: float = 300.0) -> float:
    """Global tempo from the autocorrelation of the onset envelope, weighted by a log-normal prior around start_bpm
    (one octave standard deviation, as librosa does), refined with parabolic interpolation.

    Replaces librosa.beat.beat_track's tempo: the same kind of estimate, not numerically identical. Half or double
    tempo is always possible; the caller reports bpm/2, bpm and bpm*2 as candidates.
    """
    env = onset_envelope(y, sr, hop=hop)
    env = env - env.mean()
    fps = sr / hop
    n = env.shape[0]
    if n < 4:
        return float("nan")
    size = 1 << int(math.ceil(math.log2(2 * n)))
    spec = np.fft.rfft(env, size)
    ac = np.fft.irfft(spec * np.conj(spec), size)[:n]
    ac = ac / (ac[0] if ac[0] > 0 else 1.0)
    lags = np.arange(n, dtype=np.float64)
    lag_lo = max(1, int(math.floor(60.0 * fps / hi_bpm)))
    lag_hi = min(n - 2, int(math.ceil(60.0 * fps / lo_bpm)))
    if lag_hi <= lag_lo:
        return float("nan")
    L = lags[lag_lo : lag_hi + 1]
    bpm = 60.0 * fps / L
    prior = np.exp(-0.5 * (np.log2(bpm / start_bpm) / 1.0) ** 2)
    score = ac[lag_lo : lag_hi + 1] * prior
    k = int(np.argmax(score))
    i = lag_lo + k
    a, b, c = ac[i - 1], ac[i], ac[i + 1]
    denom = a - 2 * b + c
    shift = 0.5 * (a - c) / denom if denom != 0 else 0.0
    shift = float(np.clip(shift, -0.5, 0.5))
    return 60.0 * fps / (i + shift)
