"""生成后审计（升级设计稿 6.8 / U14）：Suno 照做了没有、有没有落进 AI 默认（8.1 登记表）。下载后、母带前运行，finish 也会调用。

用法:
  sp.py audit <take.wav 或 项目目录> [--out 目录] [--sections-from project.json] [--stems 分轨目录] [--project 项目目录]

写 audit.json（和一页 audit.md），打印摘要。所有结论都是“信息 + 待听”，不改变任何通过判定。
开关 atoms 打开、项目有原子配方时另加原子层（atoms_audit.py，结果在 audit.json 的 "atoms"）：配方里能自动核对的原子
逐个核对；A1、A2、A4 只在配方选了对应原子时判，没要求的记 None 只作信息；照做率用能量轮廓代替“能量至少下降一次”。

指标（算法都只用 numpy / scipy / pyloudnorm / sac_compat，不用 librosa 等被拦截的库）：
  能量弧        全曲等分 8 段算 LUFS，归类 flat / building / arch / valley / other            -> A2、评分卡
  能量下降      0.5 s 一点的 RMS 包络平滑后找谷，find_peaks(prominence=3 dB)                  -> A2、照做率
  段落对比      读 project.json 的 sections（段落按转写定位，不看波形），算每段 LUFS 与 step_lu；
                没有 sections 就只报候选边界（拍同步色度 + 响度的新颖度曲线）                  -> A1
  人声频带占比  300 Hz–3.4 kHz 能量占比，按段；有人声分轨时用分轨（分轨带内能量 / 整曲带内能量）
  编制变化      有分轨：按段算每条分轨的 RMS、onset 密度、是否在场；没有分轨：按段比较 4 频带形状与
                onset 密度（mix-estimate，只是近似）                                               -> A1
  副歌每遍相似  拍同步色度按时间归一到 32 步后的余弦，加响度 / 频带形状 / onset 密度 / 分轨差      -> A4
  重复度        拍同步色度自相似矩阵；60 s 之后按 2–16 小节的滞后找最强循环                       -> H5
  和声变化率    拍同步色度对 24 个三和弦模板，数每小节换几次和弦                                    -> H2
  网格偏移      onset 相对 16 分音符网格（每 8 s 窗按圆周均值对相位）的偏移分布                    -> R4
  半速/倍速     相邻拍强弱交替程度、反拍强度；声明 BPM 的 ±3% / 半速 / 倍速命中                    -> 照做率
  分窗调        20 s 一窗、10 s 窗移估计调，找转调；声明调 vs 全曲估计调                           -> 照做率、H

阈值全部写在下面的常量里，全部是待确认假设（按强规则 / 倾向 / 手法 / 挂起分级，见 FLAG_TIERS），攒到证据后再调。

P7（2026-11-22）：开关打开、有配方时另算 audit.json 的 "atom_measures"（atom_measures()），给原子层的明暗、宽度、人声频带
三项核对用：每段（或 8 等分段）和全曲的高频占比、频谱倾斜、谱质心，侧/中能量比、左右相关，人声分轨在人声频带里的占比、
人声停顿处伴奏的带内能量差；各分轨的宽度。参数和阈值在 atoms_audit.py 顶部（P7 暂定）。开关关着时一项都不算，输出和以前逐字相同。
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from analyze_audio import (  # noqa: E402
    KEY_HOP_S, KEY_WIN_S, NOTE_NAMES, VOCAL_BAND_HZ, band_ratio, chroma_track, equal_bounds, estimate_key, key_name,
    key_relation, parse_key, segment_lufs, windowed_keys,
)
from common import AUDIO_EXTS, db, is_placeholder, now_iso, read_audio, read_json, resolve_project, write_json  # noqa: E402

# ============================================================== 阈值（全部是待确认假设；未在本账号的歌上校准，不作为否决）
MIN_COMPLIANCE_ITEMS = 3          # 可评估项少于这个数时，照做率不用于极致线
N_SEGMENTS = 8                 # 能量弧分几段（设计稿 6.8）
FLAT_RANGE_LU = 3.0            # 8 段 LUFS 极差小于它 = 能量平直
SHAPE_STEP_LU = 2.0            # 能量弧归类时“明显高 / 低”的最小差
ENERGY_FRAME_S = 0.05          # RMS 帧长
ENERGY_HOP_S = 0.5             # 能量包络取点间隔
ENERGY_SMOOTH_S = 4.0          # 能量包络滑动平均窗
DROP_PROMINENCE_DB = 3.0       # 能量下降：谷的显著度（设计稿 6.8：prominence=3）
DROP_EDGE_S = 5.0              # 首尾这么多秒（或时长的 6%，取大）内的谷不算（前奏、淡出）
DROP_EDGE_FRAC = 0.06
DROP_MIN_GAP_S = 8.0           # 两个谷至少隔多远
BANDS_HZ = ((20, 150), (150, 800), (800, 4000), (4000, 16000))  # 编制近似用的 4 个频带
STEM_ACTIVE_ABS_DB = -55.0     # 分轨在某段的 RMS 高于它，且不低于该分轨整体 RMS 20 dB，才算“在场”
STEM_ACTIVE_REL_DB = -20.0
A1_STEM_CHANGE_DB = 3.0        # A1（有分轨）：所有分轨相邻段 RMS 变化都小于它，且在场组合从不变化
A1_SHAPE_DB = 2.0              # A1（无分轨近似）：相邻段 4 频带形状最大差都小于它
A1_ONSET_RATIO = 0.15          # ……且 onset 密度相对变化都小于它，且能量平直
A4_CHROMA_MIN = 0.90           # A4：两遍副歌色度余弦 ≥ 它（同一套和声）
A4_DELTA_LU = 1.0              # ……且响度差 < 1 LU
A4_SHAPE_DB = 1.5              # ……且频带形状差 < 1.5 dB
A4_ONSET_RATIO = 0.15          # ……且 onset 密度相对差 < 15%
A4_STEM_DB = 3.0               # ……且（有分轨时）每条分轨 RMS 差 < 3 dB
CHORD_MIN_SIM = 0.55           # 拍同步色度与三和弦模板的余弦低于它 = 这一拍不判和弦
H2_RATE = (0.65, 1.30)         # H2：每小节换和弦次数落在这个区间（同一和弦偶尔连两小节时约 0.75）……
H2_SPREAD = 0.5                # ……且 8 段之间的变化率极差 ≤ 它（= 一小节一个和弦到底）
REP_SIM = 0.90                 # 重复度：拍同步色度余弦 ≥ 它算“重复”
REP_MIN_LAG_BEATS = 8          # 重复度只看相隔 ≥ 2 小节的拍对
LOOP_LAG_BARS = (2, 16)        # 循环检测的滞后范围（小节）
H5_AFTER_S = 60.0              # H5：60 s 之后
H5_LOOP_SCORE = 0.92           # ……某个滞后上的平均色度余弦 ≥ 它 = 循环
H5_MIN_REGION_S = 45.0         # 60 s 之后至少还有这么长才判
ONSET_MAD_K = 4.0              # onset 检测：包络 > 中位数 + K × MAD
ONSET_MIN_GAP_S = 0.05
GRID_SUBDIV = 4                # 网格 = 每拍 4 格（16 分音符）
GRID_WINDOW_S = 8.0            # 每 8 s 重新对一次网格相位（容忍轻微漂移）
R4_MEDIAN_MS = 8.0             # R4：onset 偏移中位数 ≤ 8 ms……
R4_WITHIN_MS = 15.0            # ……且 ±15 ms 内的 onset 比例 ≥ 80% = 全贴网格
R4_WITHIN_FRAC = 0.80
TEMPO_RANGE_BPM = (50.0, 220.0)  # 速度候选的范围
TEMPO_N_CANDIDATES = 6         # 取自相关最高的几个峰作候选
TEMPO_PRIOR_BPM = 120.0        # 速度先验的中心与宽度（八度）
TEMPO_PRIOR_OCT = 1.0
TEMPO_KEEP_SEED = 0.80         # 赢家与原估计只差一个八度、原估计得分 ≥ 赢家的 80% 时，保留原估计
TEMPO_HALF_ALT = 0.60          # 相邻拍强弱比 < 它 = 半速也说得通
TEMPO_DOUBLE_OFF = 0.85        # 反拍强度 / 正拍强度 > 它 = 倍速也说得通
BPM_TOL = 0.03                 # 照做率：BPM 在声明值 ±3% 内（设计稿 17.1）
MOD_MIN_WINDOWS = 2            # 转调：新调至少连续 2 个窗
EXIT_STEP_LU = -1.5            # 退场提示兑现：该段比上一段至少低 1.5 LU……
EXIT_ONSET_DROP = 0.20         # ……或 onset 密度降 20%……
EXIT_STEM_DROP_DB = 6.0        # ……或（有分轨时）某条分轨退场 / 降 6 dB
EXIT_RE = re.compile(r"\b(?:out|drops?\s*out|strip(?:ped)?(?:\s*back)?|without|only|alone|bare|a\s*cappella|acapella|"
                     r"break\s*down|breakdown|sparse|solo\s+vocals?|half[-\s]?time)\b|退场|撤掉|抽掉|去掉|只留|清唱|留白", re.I)
CHORUS_RE = re.compile(r"chorus|副歌|후렴|サビ|hook", re.I)
NOT_CHORUS_RE = re.compile(r"pre[-\s]?chorus|post[-\s]?chorus|预副歌|預副歌|프리", re.I)


def is_pre(name: str) -> bool:
    """段名是不是预副歌、副歌后这一类。"""
    n = str(name or "")
    return bool(NOT_CHORUS_RE.search(n) or re.search(r"^\W*(pre|post)|预|預", n, re.I))


def section_kind(name: str) -> str:
    """段名 → chorus、verse 或空。预副歌、副歌后不算副歌。后期各脚本都用这一个判断。"""
    n = str(name or "")
    if is_pre(n):
        return ""
    if CHORUS_RE.search(n) or re.search(r"\bdrop\b", n, re.I):
        return "chorus"
    return "verse" if re.search(r"verse|主歌|벌스|Aメロ", n, re.I) else ""
VERSE_RE = re.compile(r"verse|主歌|벌스|Aメロ", re.I)

# 旗标分级（设计稿 6.8：强规则 / 倾向 / 手法 / 挂起）。A1、A2、A4 是极致线（17.1）里“一条都不能出现”的，列为强规则。
FLAG_TIERS = {"A1": "强规则", "A2": "强规则", "A4": "强规则", "H5": "倾向", "H2": "手法", "R4": "挂起"}
FLAG_NAMES = {"A1": "编制不变", "A2": "能量一路上升（没有下降）", "A4": "副歌每遍一样", "H5": "60 秒后循环",
              "H2": "一小节一个和弦到底", "R4": "全贴网格"}
TRIADS = [(r, q) for q in ("major", "minor") for r in range(12)]


def thresholds() -> dict:
    return {k: v for k, v in globals().items() if k.isupper() and isinstance(v, (int, float, tuple)) and not k.startswith("_")}


# ============================================================== 小工具
def _r(v, n=2):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else round(float(v), n)


def _moving_avg(v: np.ndarray, n: int) -> np.ndarray:
    if n <= 1:
        return v
    k = np.ones(n)
    return np.convolve(v, k, mode="same") / np.convolve(np.ones_like(v), k, mode="same")


def rms_envelope(mono: np.ndarray, sr: int) -> tuple[np.ndarray, float]:
    """0.5 s 一点、平滑过的 RMS 包络（dBFS）。"""
    hop = int(ENERGY_FRAME_S * sr)
    n = len(mono) // hop
    if n < 2:
        return np.array([db(np.sqrt(np.mean(mono.astype(np.float64) ** 2)) if len(mono) else 0.0)]), ENERGY_HOP_S
    p = np.mean(mono[: n * hop].astype(np.float64).reshape(n, hop) ** 2, axis=1)
    p = _moving_avg(p, int(round(ENERGY_SMOOTH_S / ENERGY_FRAME_S)))
    step = int(round(ENERGY_HOP_S / ENERGY_FRAME_S))
    return 10 * np.log10(np.maximum(p[::step], 1e-12)), ENERGY_HOP_S


def onset_times(y: np.ndarray, sr: int, n_fft: int = 1024, hop: int = 128) -> tuple[np.ndarray, np.ndarray, float]:
    """onset 时间（秒，抛物线插值到亚帧）、强度，以及所用包络的帧率。"""
    from scipy.signal import find_peaks

    from sac_compat import onset_envelope

    env = onset_envelope(y, sr, n_fft=n_fft, hop=hop).astype(np.float64)
    fps = sr / hop
    if env.size < 5 or not np.any(env > 0):
        return np.array([]), np.array([]), fps
    med = float(np.median(env))
    mad = float(np.median(np.abs(env - med))) * 1.4826
    thr = med + ONSET_MAD_K * max(mad, 1e-9)
    pk, props = find_peaks(env, height=thr, distance=max(1, int(ONSET_MIN_GAP_S * fps)))
    t = []
    for i in pk:
        if 0 < i < env.size - 1:
            a, b, c = env[i - 1], env[i], env[i + 1]
            den = a - 2 * b + c
            t.append(i + (0.5 * (a - c) / den if den != 0 else 0.0))
        else:
            t.append(float(i))
    return np.asarray(t) / fps, props["peak_heights"], fps


def band_shape(sig: np.ndarray, sr: int) -> list | None:
    """4 个频带各占总能量的 dB（形状，与响度无关）。"""
    from scipy.signal import welch

    if sig.shape[0] < 4096:
        return None
    f, p = welch(sig.astype(np.float64), fs=sr, nperseg=4096)
    tot = float(p.sum())
    if tot <= 1e-20:
        return None
    return [round(10 * math.log10(max(float(p[(f >= lo) & (f < hi)].sum()) / tot, 1e-9)), 2) for lo, hi in BANDS_HZ]


def _shape_diff(a, b) -> float | None:
    return None if a is None or b is None else round(max(abs(x - y) for x, y in zip(a, b)), 2)


def _ratio_change(a, b) -> float | None:
    if a is None or b is None or max(a, b) <= 0:
        return None
    return round(abs(a - b) / max(a, b), 3)


# ============================================================== 节拍与网格
def grid_fit(env: np.ndarray, fps: float, bpm: float) -> tuple[float, float, float]:
    """在 bpm ±1.5% 内细调速度与相位，使拍点上的 onset 强度均值最大。返回 (bpm, 相位帧, 得分)。"""
    idx = np.arange(env.size, dtype=np.float64)
    best = (bpm, 0.0, -1.0)
    for scale in np.linspace(0.985, 1.015, 61):
        p = 60.0 * fps / (bpm * scale)
        nb = int((env.size - 1) / p)
        if nb < 4:
            continue
        phases = np.arange(0.0, p, 0.25)
        pos = phases[:, None] + p * np.arange(nb)[None, :]
        vals = np.interp(pos, idx, env)
        valid = pos <= env.size - 1
        score = (vals * valid).sum(axis=1) / np.maximum(valid.sum(axis=1), 1)
        k = int(np.argmax(score))
        if score[k] > best[2]:
            best = (bpm * scale, float(phases[k]), float(score[k]))
    return best


def tempo_candidates(env: np.ndarray, fps: float, k: int = TEMPO_N_CANDIDATES) -> list[float]:
    """onset 包络自相关在 TEMPO_RANGE_BPM 内最高的 k 个峰（BPM）。"""
    from scipy.signal import find_peaks

    e = env - env.mean()
    n = e.size
    if n < 16:
        return []
    size = 1 << int(math.ceil(math.log2(2 * n)))
    spec = np.fft.rfft(e, size)
    ac = np.fft.irfft(spec * np.conj(spec), size)[:n]
    lo = max(2, int(60.0 * fps / TEMPO_RANGE_BPM[1]))
    hi = min(n - 2, int(60.0 * fps / TEMPO_RANGE_BPM[0]) + 1)
    if hi <= lo + 2:
        return []
    pk, pr = find_peaks(ac[lo:hi], height=0)
    order = np.argsort(pr["peak_heights"])[::-1][:k]
    out = []
    for i in order:
        j = lo + int(pk[i])
        a, b, c = ac[j - 1], ac[j], ac[j + 1]
        den = a - 2 * b + c
        sh = float(np.clip(0.5 * (a - c) / den, -0.5, 0.5)) if den != 0 else 0.0
        out.append(round(60.0 * fps / (j + sh), 2))
    return out


def pulse_contrast(env: np.ndarray, fps: float, bpm: float) -> tuple[float, float, float]:
    """细调后的 (bpm, 相位, 得分)。得分 = (拍点上的 onset 强度均值 − 全曲均值) × 速度先验（以 TEMPO_PRIOR_BPM 为中心、
    标准差一个八度的对数正态，与 librosa / sac_compat.tempo 的先验相同），压住“半速只挑最强拍”的偏向。"""
    b, phase, score = grid_fit(env, fps, bpm)
    prior = math.exp(-0.5 * (math.log2(b / TEMPO_PRIOR_BPM) / TEMPO_PRIOR_OCT) ** 2)
    return b, phase, (score - float(env.mean())) * prior


def tempo_block(y22: np.ndarray, declared_bpm) -> dict:
    from sac_compat import onset_envelope, tempo as tempo_of

    env = onset_envelope(y22, 22050, n_fft=2048, hop=256).astype(np.float64)
    fps = 22050 / 256
    bpm0 = float(tempo_of(y22, 22050))
    if not math.isfinite(bpm0):
        return {"bpm_est": None, "note": "节拍估计失败（信号太短或没有起音）"}
    seeds = [bpm0, *tempo_candidates(env, fps)]
    cands = sorted({round(c * f, 2) for c in seeds for f in (0.5, 1.0, 2.0) if TEMPO_RANGE_BPM[0] <= c * f <= TEMPO_RANGE_BPM[1]} or {round(bpm0, 2)})
    scored = [(pulse_contrast(env, fps, c), c) for c in cands]
    (bpm, phase, contrast), _seed = max(scored, key=lambda t: t[0][2])
    # 赢家只是 sac_compat.tempo 估计的半速 / 倍速，而原估计得分不差时，保留原估计的八度（和 analyze 的 bpm_est 一致）
    own = pulse_contrast(env, fps, bpm0)
    if any(abs(bpm / (own[0] * f) - 1) <= 0.02 for f in (0.5, 2.0)) and own[2] >= TEMPO_KEEP_SEED * contrast:
        bpm, phase, contrast = own
    p = 60.0 * fps / bpm
    nb = int((env.size - 1 - phase) / p)
    idx = np.arange(env.size, dtype=np.float64)
    beats = phase + p * np.arange(max(nb, 0))
    bvals = np.interp(beats, idx, env) if nb else np.array([])
    offs = np.interp(beats[:-1] + p / 2, idx, env) if nb > 1 else np.array([])
    even, odd = (float(bvals[0::2].mean()), float(bvals[1::2].mean())) if bvals.size >= 4 else (None, None)
    alt = (min(even, odd) / max(even, odd)) if even and odd and max(even, odd) > 0 else None
    off_ratio = float(offs.mean() / bvals.mean()) if offs.size and bvals.mean() > 0 else None
    half_ok = alt is not None and alt < TEMPO_HALF_ALT
    double_ok = off_ratio is not None and off_ratio > TEMPO_DOUBLE_OFF
    out = {
        "bpm_est": _r(bpm0, 1), "bpm_refined": _r(bpm, 2), "candidates": [_r(bpm / 2, 1), _r(bpm, 1), _r(bpm * 2, 1)],
        "seed_candidates": [_r(c, 1) for c in cands], "pulse_score": _r(contrast, 4),
        "method": "sac_compat.tempo 与自相关峰（及其半速、倍速）作候选，各自细调后取拍点显著度 × 速度先验最高的",
        "beat_alternation": _r(alt, 3), "offbeat_ratio": _r(off_ratio, 3),
        "half_plausible": bool(half_ok), "double_plausible": bool(double_ok), "ambiguous": bool(half_ok or double_ok),
        "beat_times_s": [round(float(b) / fps, 3) for b in beats],
        "declared_bpm": declared_bpm, "bpm_match": None,
    }
    if declared_bpm:
        d = float(declared_bpm)
        if abs(bpm - d) / d <= BPM_TOL:
            out["bpm_match"] = "exact"
        elif abs(bpm - 2 * d) / (2 * d) <= BPM_TOL or abs(bpm - d / 2) / (d / 2) <= BPM_TOL:
            out["bpm_match"] = "half_or_double"
        else:
            out["bpm_match"] = "miss"
    return out


def grid_block(on_t: np.ndarray, bpm: float | None) -> dict:
    """onset 相对 16 分音符网格的偏移。每 GRID_WINDOW_S 秒用圆周均值重新对相位（吸收分析延迟和轻微漂移）。"""
    if not bpm or on_t.size < 8:
        return {"n_onsets": int(on_t.size), "median_abs_ms": None, "note": "onset 太少或没有速度估计"}
    S = 60.0 / bpm / GRID_SUBDIV
    devs, Rs, ws = [], [], []
    t_end = float(on_t.max())
    w0 = 0.0
    while w0 <= t_end:
        sel = on_t[(on_t >= w0) & (on_t < w0 + GRID_WINDOW_S)]
        if sel.size >= 4:
            z = np.exp(2j * np.pi * sel / S)
            m = z.mean()
            phi = np.angle(m) / (2 * np.pi) * S
            d = ((sel - phi) / S + 0.5) % 1.0 - 0.5
            devs.append(d * S)
            Rs.append(abs(m))
            ws.append(sel.size)
        w0 += GRID_WINDOW_S
    if not devs:
        return {"n_onsets": int(on_t.size), "median_abs_ms": None, "note": "每个窗里的 onset 都太少"}
    a = np.abs(np.concatenate(devs)) * 1000.0
    return {
        "n_onsets": int(a.size), "sixteenth_ms": _r(S * 1000, 1), "median_abs_ms": _r(np.median(a), 2), "p90_abs_ms": _r(np.percentile(a, 90), 2),
        "frac_within_10ms": _r(float((a <= 10).mean()), 3), "frac_within_15ms": _r(float((a <= 15).mean()), 3),
        "resultant_length": _r(float(np.average(Rs, weights=ws)), 3),
        "note": "偏移按 16 分音符网格算；速度估成倍速时网格变密，偏移会偏小。onset 取频谱通量峰：起音慢或带滑音的声音峰值偏后，偏移会偏大（所以 R4 列为挂起）",
    }


# ============================================================== 色度：拍同步、和弦、重复
def beat_chroma(C: np.ndarray, cfps: float, beats_s: list) -> np.ndarray:
    """(12, 拍数) 每拍的平均色度（按 L2 归一，静音拍为 0 向量）。"""
    if len(beats_s) < 2:
        return np.zeros((12, 0))
    edges = np.asarray(beats_s)
    out = np.zeros((12, len(edges) - 1))
    for i in range(len(edges) - 1):
        a, b = int(edges[i] * cfps), max(int(edges[i] * cfps) + 1, int(edges[i + 1] * cfps))
        seg = C[:, a:min(b, C.shape[1])]
        if seg.size:
            v = seg.mean(axis=1)
            n = np.linalg.norm(v)
            out[:, i] = v / n if n > 1e-9 else 0.0
    return out


def chord_labels(B: np.ndarray) -> list:
    T = np.zeros((24, 12))
    for k, (r, q) in enumerate(TRIADS):
        T[k, [r, (r + (4 if q == "major" else 3)) % 12, (r + 7) % 12]] = 1.0
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    sims = T @ B if B.size else np.zeros((24, 0))
    labels = []
    for i in range(B.shape[1]):
        k = int(np.argmax(sims[:, i]))
        labels.append(k if sims[k, i] >= CHORD_MIN_SIM else None)
    for i in range(1, len(labels) - 1):  # 孤立的一拍（旋律经过音）跟随两边
        if labels[i - 1] is not None and labels[i - 1] == labels[i + 1] and labels[i] != labels[i - 1]:
            labels[i] = labels[i - 1]
    return labels


def _chord_name(k: int) -> str:
    r, q = TRIADS[k]
    return NOTE_NAMES[r] + ("" if q == "major" else "m")


def harmony_block(labels: list, beats_s: list, beats_per_bar: int, duration: float) -> dict:
    def rate(ls):
        lab = [x for x in ls if x is not None]
        if len(lab) < beats_per_bar * 2:
            return None
        ch = sum(1 for a, b in zip(lab, lab[1:]) if a != b)
        return ch / (len(lab) / beats_per_bar)

    total = rate(labels)
    per_seg = []
    for s, e in equal_bounds(duration, N_SEGMENTS):
        per_seg.append(_r(rate([lb for lb, t in zip(labels, beats_s) if s <= t < e]), 2))
    vals = [v for v in per_seg if v is not None]
    cnt = Counter(x for x in labels if x is not None)
    n = sum(cnt.values())
    return {
        "beats": len(labels), "beats_per_bar": beats_per_bar, "labeled_frac": _r(n / len(labels), 3) if labels else None,
        "changes_per_bar": _r(total, 2), "per_segment_changes_per_bar": per_seg, "spread": _r(max(vals) - min(vals), 2) if len(vals) >= 2 else None,
        "top_chords": [{"chord": _chord_name(k), "share": round(c / n, 3)} for k, c in cnt.most_common(6)] if n else [],
        "note": "三和弦模板粗判（不认七和弦、挂留），只用来看换和弦的疏密，不是和弦记谱",
    }


def repetition_block(B: np.ndarray, beats_s: list, beats_per_bar: int) -> dict:
    nb = B.shape[1]
    if nb < REP_MIN_LAG_BEATS * 2:
        return {"repetition_ratio": None, "note": "拍数太少"}
    S = B.T @ B  # 余弦（列已 L2 归一）
    iu = np.triu_indices(nb, k=REP_MIN_LAG_BEATS)
    ratio = float((S[iu] >= REP_SIM).mean()) if iu[0].size else None
    t = np.asarray(beats_s[:nb])

    def loop(mask):
        idx = np.where(mask)[0]
        if idx.size < LOOP_LAG_BARS[0] * beats_per_bar * 2:
            return None, None
        a0, a1 = idx[0], idx[-1] + 1
        best = (None, -1.0)
        for bars in range(LOOP_LAG_BARS[0], LOOP_LAG_BARS[1] + 1):
            L = bars * beats_per_bar
            if a1 - a0 - L < beats_per_bar * 2:
                break
            d = np.einsum("ij,ij->j", B[:, a0 : a1 - L], B[:, a0 + L : a1])
            voiced = (np.linalg.norm(B[:, a0 : a1 - L], axis=0) > 0) & (np.linalg.norm(B[:, a0 + L : a1], axis=0) > 0)
            if voiced.sum() < beats_per_bar * 2:
                continue
            v = float(d[voiced].mean())
            if v > best[1] + 1e-6:
                best = (bars, v)
        return best

    bars_a, score_a = loop(t >= H5_AFTER_S)
    bars_b, score_b = loop(t < H5_AFTER_S)
    beat_s = float(np.median(np.diff(t))) if t.size > 1 else None
    region = float(t[-1] - H5_AFTER_S) if t.size and t[-1] > H5_AFTER_S else 0.0
    return {
        "repetition_ratio": _r(ratio, 3), "loop_bars_after_60s": bars_a, "loop_score_after_60s": _r(score_a, 3),
        "loop_lag_s_after_60s": _r(bars_a * beats_per_bar * beat_s, 1) if bars_a and beat_s else None,
        "loop_bars_before_60s": bars_b, "loop_score_before_60s": _r(score_b, 3), "region_after_60s_s": _r(region, 1),
    }


def novelty_boundaries(B: np.ndarray, beat_db: np.ndarray, beats_s: list, half: int = 8, top: int = 12) -> list:
    """没有 sections 时的候选边界：拍同步色度 + 响度的自相似矩阵，棋盘核新颖度的峰。只是候选，段落以转写为准。"""
    from scipy.signal import find_peaks

    nb = B.shape[1]
    if nb < half * 4:
        return []
    S = 0.5 * (B.T @ B) + 0.5 * np.exp(-np.abs(beat_db[:, None] - beat_db[None, :]) / 6.0)
    g = np.exp(-0.5 * ((np.arange(-half, half) + 0.5) / (half / 2)) ** 2)
    K = np.outer(g, g) * np.outer(np.sign(np.arange(-half, half) + 0.5), np.sign(np.arange(-half, half) + 0.5))
    nov = np.zeros(nb)
    for i in range(half, nb - half):
        nov[i] = float((S[i - half : i + half, i - half : i + half] * K).sum())
    nov = np.maximum(nov, 0)
    if nov.max() <= 0:
        return []
    pk, pr = find_peaks(nov, distance=half, prominence=0.1 * nov.max())
    order = np.argsort(pr["prominences"])[::-1][:top]
    return sorted(round(float(beats_s[pk[i]]), 1) for i in order)


# ============================================================== 原子层的 P7 测量（开关 atoms 打开、有配方时才算）
def _psd(sig: np.ndarray, sr: int):
    from scipy.signal import welch

    return welch(np.asarray(sig, dtype=np.float64), fs=sr, nperseg=8192)


def brightness_of(sig: np.ndarray, sr: int) -> dict | None:
    """明暗（P7）：高频占比 = BRIGHT_HF_HZ 以上能量 / 20 Hz 以上能量（dB）；频谱倾斜 = TILT_BAND_HZ 内 1/3 倍频程带电平对
    倍频程数的直线斜率（dB/oct）；谱质心（Hz）。不足 8192 个样本或静音给 None。"""
    import atoms_audit as AA  # noqa: PLC0415
    from analyze_audio import THIRD_OCT  # noqa: PLC0415

    sig = np.asarray(sig)
    if sig.ndim > 1:
        sig = sig.mean(axis=1)
    if sig.shape[0] < 8192:
        return None
    f, p = _psd(sig, sr)
    band = f >= 20.0
    tot = float(p[band].sum())
    if tot <= 1e-20:
        return None
    xs, ys = [], []
    lo, hi = AA.TILT_BAND_HZ
    for fc in THIRD_OCT:
        m = (f >= fc / 2 ** (1 / 6)) & (f < fc * 2 ** (1 / 6))
        e = float(p[m].sum())
        if lo <= fc <= hi and fc * 2 ** (1 / 6) < sr / 2 and e > 0:
            xs.append(math.log2(fc))
            ys.append(10 * math.log10(e))
    tilt = float(np.polyfit(xs, ys, 1)[0]) if len(xs) >= 6 else None
    hf = float(p[f >= AA.BRIGHT_HF_HZ].sum())
    return {"hf_share_db": _r(10 * math.log10(max(hf / tot, 1e-12)), 2), "tilt_db_oct": _r(tilt, 2),
            "centroid_hz": _r(float((f[band] * p[band]).sum()) / tot, 0)}


def stereo_width(x2: np.ndarray, sr: int) -> dict | None:
    """宽度（P7）：侧/中能量比（dB，全频带和 WIDTH_HP_HZ 以上）与左右声道相关。单声道、太短或静音给 None。"""
    import atoms_audit as AA  # noqa: PLC0415

    x2 = np.asarray(x2)
    if x2.ndim < 2 or x2.shape[1] < 2 or x2.shape[0] < 8192:
        return None
    L, R = x2[:, 0].astype(np.float64), x2[:, 1].astype(np.float64)
    M, S = (L + R) / 2, (L - R) / 2
    em, es = float(np.mean(M ** 2)), float(np.mean(S ** 2))
    if em <= 1e-20:
        return None
    f, pm = _psd(M, sr)
    _f, ps = _psd(S, sr)
    hp = f >= AA.WIDTH_HP_HZ
    hm = float(pm[hp].sum())
    corr = float(np.corrcoef(L, R)[0, 1]) if np.std(L) > 1e-9 and np.std(R) > 1e-9 else 1.0
    return {"side_mid_db": _r(10 * math.log10(max(es / em, 1e-12)), 2),
            "side_mid_hp_db": _r(10 * math.log10(max(float(ps[hp].sum()) / hm, 1e-12)), 2) if hm > 1e-20 else None,
            "corr": _r(corr, 3)}


def band_frames(sig: np.ndarray, sr: int, frame_s: float, lo: float = VOCAL_BAND_HZ[0], hi: float = VOCAL_BAND_HZ[1]) -> np.ndarray:
    """lo–hi 带内的均方能量，按 frame_s 秒不重叠分帧（汉宁窗，单位同 dBFS 的功率）。"""
    sig = np.asarray(sig)
    if sig.ndim > 1:
        sig = sig.mean(axis=1)
    n = max(16, int(round(frame_s * sr)))
    k = sig.shape[0] // n
    if k < 1:
        return np.zeros(0)
    w = np.hanning(n)
    fr = np.fft.rfftfreq(n, 1.0 / sr)
    m = (fr >= lo) & (fr < hi)
    scale = 2.0 / (n * float((w ** 2).sum()))
    out = np.empty(k)
    for i in range(0, k, 256):
        j = min(k, i + 256)
        blk = sig[i * n: j * n].astype(np.float64).reshape(j - i, n) * w
        out[i:j] = scale * (np.abs(np.fft.rfft(blk, axis=1)[:, m]) ** 2).sum(axis=1)
    return out


def vocal_gaps(vocal: np.ndarray, acc: np.ndarray, start_s: float, end_s: float, frame_s: float) -> dict:
    """人声停顿处的伴奏（P7）：这一段里人声分轨在唱的帧和停顿的帧，伴奏分轨（合计）在人声频带里的平均能量差（dB，正 = 停顿处更满）。
    在唱 = 带内能量不低于本段最响 10% 的帧 VB_ACTIVE_REL_DB 以内，且高于 VB_SILENT_DB。唱或停的帧少于 1 秒、或几乎一直在唱时给 None。
    另记 vocal_share_singing：在唱的帧里人声占（人声 + 伴奏分轨）带内能量的比例（只作诊断，判定用 stem_share）。"""
    import atoms_audit as AA  # noqa: PLC0415

    i0, i1 = int(start_s / frame_s), min(int(end_s / frame_s), vocal.shape[0], acc.shape[0])
    out = {"vocal_active_frac": None, "gap_fill_db": None, "vocal_share_singing": None}
    need = int(round(1.0 / frame_s))
    if i1 - i0 < 2 * need:
        return out
    v, a = vocal[i0:i1], acc[i0:i1]
    vdb = 10 * np.log10(np.maximum(v, 1e-12))
    on = (vdb >= np.percentile(vdb, 90) - AA.VB_ACTIVE_REL_DB) & (vdb > AA.VB_SILENT_DB)
    out["vocal_active_frac"] = _r(float(on.mean()), 3)
    if on.sum() >= need and float(v[on].sum() + a[on].sum()) > 1e-20:
        out["vocal_share_singing"] = _r(float(v[on].sum()) / float(v[on].sum() + a[on].sum()), 3)
    if on.sum() < need or (~on).sum() < need or on.mean() > AA.VB_MAX_ACTIVE_FRAC:
        return out
    sing, gap = float(a[on].mean()), float(a[~on].mean())
    if sing > 1e-20 and gap > 1e-20:
        out["gap_fill_db"] = _r(10 * math.log10(gap / sing), 2)
    return out


def atom_measures(x: np.ndarray, sr: int, units: list, unit_kind: str, stem_audio: dict, vocal_role: str | None,
                  stem_width: dict) -> dict:
    """P7（2026-11-22）：原子层明暗、宽度、人声频带三项核对用的数，每个单元（段落或 8 等分段）一行加全曲一行。
    开关 atoms 打开、项目有配方时 audit() 才调用；结果在 audit.json 的 "atom_measures"。"""
    import atoms_audit as AA  # noqa: PLC0415

    mono = x.mean(axis=1)
    fs = AA.VB_FRAME_S
    vocal = acc = None
    acc_roles = [r for r in stem_audio if "vocal" not in r]
    if vocal_role and acc_roles:
        vm, vsr, _, _ = stem_audio[vocal_role]
        vocal = band_frames(vm, vsr, fs)
        parts = [band_frames(stem_audio[r][0], stem_audio[r][1], fs) for r in acc_roles]
        k = min([vocal.shape[0]] + [p.shape[0] for p in parts])
        vocal, acc = vocal[:k], np.sum([p[:k] for p in parts], axis=0)
    rows = []
    for u in units:
        a, b = int(u["start_s"] * sr), int(u["end_s"] * sr)
        row = {"name": u.get("name"), "start_s": u["start_s"], "end_s": u["end_s"]}
        row.update(brightness_of(mono[a:b], sr) or {"hf_share_db": None, "tilt_db_oct": None, "centroid_hz": None})
        row.update(stereo_width(x[a:b], sr) or {"side_mid_db": None, "side_mid_hp_db": None, "corr": None})
        row["mix_ratio"] = u.get("vocal_band_ratio_mix")
        row["stem_share"] = u.get("vocal_band_share_stem")
        vs = (u.get("stems") or {}).get(vocal_role) if vocal_role else None
        row["vocal_active"] = bool(vs["active"]) if vs else None
        row.update(vocal_gaps(vocal, acc, u["start_s"], u["end_s"], fs) if vocal is not None
                   else {"vocal_active_frac": None, "gap_fill_db": None, "vocal_share_singing": None})
        rows.append(row)
    overall = {**(brightness_of(mono, sr) or {}), **(stereo_width(x, sr) or {})}
    return {"units": unit_kind, "per_unit": rows, "overall": overall, "stems_width": {r: w for r, w in stem_width.items() if w},
            "vocal_stem": vocal_role, "accompaniment_stems": acc_roles if vocal is not None else [], "params": AA.measure_params(),
            "note": "P7 暂定的测量，给原子层的明暗、宽度、人声频带三项核对用（只作信息，待试点校准）；单声道文件没有宽度"}


# ============================================================== 项目信息
def find_project(p: Path) -> Path | None:
    for d in [p] + list(p.parents):
        if (d / "project.json").is_file():
            return d
    return None


def _card_style(project: Path) -> str:
    card = project / "03_suno_inputs" / "suno-input.md"
    try:  # P6 review M2: an A-tier recipe was compiled to suno-input-A.md (atom layer on only)
        if atoms_audit_on(project):
            import atoms_audit  # noqa: PLC0415
            import atoms_matrix as AM  # noqa: PLC0415

            card = atoms_audit.card_path(project, AM.load_recipe(project)[0])
    except Exception:  # noqa: BLE001
        pass
    if not card.is_file():
        return ""
    from char_budget import parse_sections  # noqa: PLC0415

    return parse_sections(card.read_text(encoding="utf-8-sig")).get("style", "")


def declared_info(project: Path | None) -> dict:
    """声明的 BPM / 调 / 拍号：project.json > 输入卡 Style > brief.md。读不到就是 None（对应的照做项跳过）。"""
    out = {"bpm": None, "bpm_source": None, "key": None, "key_source": None, "beats_per_bar": 4, "meter_source": "默认 4/4"}
    if not project:
        return out
    pj = read_json(project / "project.json", {}) or {}
    style = _card_style(project)
    try:
        if pj.get("bpm"):
            out["bpm"], out["bpm_source"] = float(pj["bpm"]), "project.json"
    except (TypeError, ValueError):
        pass
    if out["bpm"] is None and style:
        bpms = {float(m) for m in re.findall(r"(\d{2,3}(?:\.\d+)?)\s*BPM", style, re.I)}
        if len(bpms) == 1:
            out["bpm"], out["bpm_source"] = bpms.pop(), "suno-input.md Style"
    if pj.get("key") and parse_key(pj["key"]):
        out["key"], out["key_source"] = str(pj["key"]), "project.json"
    if out["key"] is None and style:
        m = re.search(r"\bin\s+([A-G][#b♯♭]?\s*(?:major|minor))", style, re.I)
        if m and parse_key(m.group(1)):
            out["key"], out["key_source"] = m.group(1), "suno-input.md Style"
    brief = project / "02_brief" / "brief.md"
    if out["key"] is None and brief.is_file():
        for m in re.finditer(r"(?:调性|調性|\bkey\b)\s*[:：|]\s*([^\n|，,；;]+)", brief.read_text(encoding="utf-8-sig"), re.I):
            if parse_key(m.group(1).strip()):
                out["key"], out["key_source"] = m.group(1).strip(), "02_brief/brief.md"
                break
    meter = str(pj.get("meter") or "")
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)", meter)
    if m:
        n, d = int(m.group(1)), int(m.group(2))
        out["beats_per_bar"] = n // 3 if (d == 8 and n % 3 == 0 and n > 3) else n
        out["meter_source"] = f"project.json meter {meter}"
    return out


def load_sections(project: Path | None, sections_from: Path | None, duration: float) -> tuple[list[dict], str | None, list[str]]:
    """[{name, start_s, end_s}]，来源说明，问题列表。格式与 pack_project.parse_sections 一致。"""
    src = Path(sections_from) if sections_from else (project / "project.json" if project else None)
    if not src or not src.is_file():
        return [], None, []
    raw = (read_json(src, {}) or {}).get("sections")
    from pack_project import parse_sections  # noqa: PLC0415

    marks, flags = parse_sections(raw)
    marks = sorted((m for m in marks if 0 <= m["start_s"] < duration), key=lambda m: m["start_s"])
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1]["start_s"] if i + 1 < len(marks) else duration
        if end - m["start_s"] >= 1.0:
            out.append({"name": m["name"], "start_s": round(m["start_s"], 2), "end_s": round(end, 2)})
    return out, (str(src) if out else None), flags


def find_stems(stems_dir: Path | None) -> list[dict]:
    if not stems_dir or not Path(stems_dir).is_dir():
        return []
    out = []
    for p in sorted(Path(stems_dir).iterdir()):
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            role = re.sub(r"_\d+$", "", p.stem).lower()
            out.append({"role": role, "path": p})
    return out


# ============================================================== 主函数
def audit(wav_path, project_dir=None, stems_dir=None, sections_from=None) -> dict:
    """审计一条整曲。project_dir 给出时读声明的 BPM / 调 / sections / 输入卡；stems_dir 默认是项目的 05_stems。"""
    from sac_compat import onset_envelope, resample

    wav = Path(wav_path)
    project = Path(project_dir) if project_dir else find_project(wav.resolve().parent)
    if stems_dir is None and project and (project / "05_stems").is_dir():
        stems_dir = project / "05_stems"
    x, sr = read_audio(wav)
    mono = x.mean(axis=1)
    dur = x.shape[0] / sr
    notes: list[str] = []
    decl = declared_info(project)
    measure = atom_measures_wanted(project)      # P7: the atom layer's brightness / width / vocal-band numbers (switch on only)
    y22 = np.asarray(resample(mono.astype(np.float32), sr, 22050), dtype=np.float32) if sr != 22050 else mono.astype(np.float32)

    # ---- 能量弧与下降
    seg_bounds = equal_bounds(dur, N_SEGMENTS)
    seg_l = segment_lufs(x, sr, seg_bounds)
    env_db, hop_s = rms_envelope(mono, sr)
    from scipy.signal import find_peaks

    edge = max(DROP_EDGE_S, DROP_EDGE_FRAC * dur)
    drops = []
    if env_db.size >= 5:
        pk, pr = find_peaks(-env_db, prominence=DROP_PROMINENCE_DB, distance=max(1, int(DROP_MIN_GAP_S / hop_s)))
        for i, prom in zip(pk, pr["prominences"]):
            t = float(i) * hop_s
            if edge <= t <= dur - edge:
                drops.append({"t_s": round(t, 1), "depth_db": round(float(prom), 1), "level_db": round(float(env_db[i]), 1)})
    shape, rng = classify_shape(seg_l)

    # ---- 节拍、onset、网格
    tempo = tempo_block(y22, decl["bpm"])
    on_t, _on_h, _ = onset_times(y22, 22050)
    grid = grid_block(on_t, tempo.get("bpm_refined"))
    beats_s = tempo.pop("beat_times_s", []) if tempo.get("bpm_est") else []
    bpb = decl["beats_per_bar"]

    # ---- 色度：分窗调、拍同步、和弦、重复
    C, cfps = chroma_track(mono, sr)
    gkey = estimate_key(C.mean(axis=1)) if np.std(C.mean(axis=1)) > 1e-6 else None
    wins = windowed_keys(None, sr, chroma=(C, cfps))
    changes, modulated = key_changes(wins)
    B = beat_chroma(C, cfps, beats_s)
    labels = chord_labels(B)
    harmony = harmony_block(labels, beats_s[: B.shape[1]], bpb, dur)
    rep = repetition_block(B, beats_s, bpb)
    beat_db = np.array([float(np.interp((beats_s[i] + beats_s[i + 1]) / 2, np.arange(env_db.size) * hop_s, env_db)) for i in range(B.shape[1])]) if B.shape[1] else np.zeros(0)

    # ---- 分轨
    stems = find_stems(stems_dir)
    stem_audio: dict[str, tuple] = {}
    stem_width: dict[str, dict | None] = {}
    vocal_role = None
    for s in stems:
        try:
            sx, ssr = read_audio(s["path"])
        except Exception as e:  # noqa: BLE001
            notes.append(f"分轨 {s['path'].name} 读不了: {e}")
            continue
        sm = sx.mean(axis=1)
        rms_all = db(float(np.sqrt(np.mean(sm.astype(np.float64) ** 2)))) if sm.size else -240.0
        peak = db(float(np.max(np.abs(sx)))) if sx.size else -240.0
        if is_placeholder(rms_all, peak):
            continue
        if measure:
            stem_width[s["role"]] = stereo_width(sx, ssr)
        s22 = np.asarray(resample(sm.astype(np.float32), ssr, 22050), dtype=np.float32) if ssr != 22050 else sm.astype(np.float32)
        senv = onset_envelope(s22, 22050, n_fft=2048, hop=256).astype(np.float64)
        med = float(np.median(senv))
        thr = med + ONSET_MAD_K * max(float(np.median(np.abs(senv - med))) * 1.4826, 1e-9)
        spk, _ = find_peaks(senv, height=thr, distance=max(1, int(ONSET_MIN_GAP_S * 22050 / 256)))
        stem_audio[s["role"]] = (sm, ssr, rms_all, spk / (22050 / 256))
        if vocal_role is None and ("lead_vocal" in s["role"] or s["role"] in ("vocals", "vocal", "lead vocals")):
            vocal_role = s["role"]
    if vocal_role is None:
        vocal_role = next((r for r in stem_audio if "vocal" in r and "backing" not in r), None)

    # ---- 单元（段落或 8 等分段）指标
    secs, sec_src, sec_flags = load_sections(project, sections_from, dur)
    notes += sec_flags

    def unit_metrics(units):
        lufs = segment_lufs(x, sr, [(u["start_s"], u["end_s"]) for u in units])
        out = []
        for u, lu in zip(units, lufs):
            a, b = int(u["start_s"] * sr), int(u["end_s"] * sr)
            length = max(u["end_s"] - u["start_s"], 1e-6)
            m = {"name": u.get("name"), "start_s": u["start_s"], "end_s": u["end_s"], "lufs": lu,
                 "onset_density": _r(float(((on_t >= u["start_s"]) & (on_t < u["end_s"])).sum()) / length, 2),
                 "band_shape_db": band_shape(mono[a:b], sr), "vocal_band_ratio_mix": band_ratio(mono[a:b], sr)}
            if vocal_role:
                vm, vsr, _, _ = stem_audio[vocal_role]
                va, vb = int(u["start_s"] * vsr), int(u["end_s"] * vsr)
                m["vocal_band_share_stem"] = band_ratio(vm[va:vb], vsr, ref=mono[a:b]) if vsr == sr else None
                vr = float(np.sqrt(np.mean(vm[va:vb].astype(np.float64) ** 2))) if vb > va else 0.0
                mr = float(np.sqrt(np.mean(mono[a:b].astype(np.float64) ** 2))) if b > a else 0.0
                m["vocal_to_mix_db"] = _r(db(vr) - db(mr), 1) if vr > 0 and mr > 0 else None
            st = {}
            for role, (sm, ssr, rms_all, son) in stem_audio.items():
                sa, sb = int(u["start_s"] * ssr), int(u["end_s"] * ssr)
                r = db(float(np.sqrt(np.mean(sm[sa:sb].astype(np.float64) ** 2)))) if sb > sa else -240.0
                st[role] = {"rms_db": round(max(r, -120.0), 1), "onset_density": _r(float(((son >= u["start_s"]) & (son < u["end_s"])).sum()) / length, 2),
                            "active": bool(r > STEM_ACTIVE_ABS_DB and r > rms_all + STEM_ACTIVE_REL_DB)}
            if st:
                m["stems"] = st
            out.append(m)
        return out

    seg_units = unit_metrics([{"name": f"seg{i + 1}", "start_s": s, "end_s": e} for i, (s, e) in enumerate(seg_bounds)])
    sec_units = unit_metrics(secs) if secs else []
    for i, u in enumerate(sec_units):
        prev = sec_units[i - 1]["lufs"] if i else None
        u["step_lu"] = _r(u["lufs"] - prev, 2) if (u["lufs"] is not None and prev is not None) else None
    units, unit_kind = (sec_units, "sections") if len(sec_units) >= 2 else (seg_units, "segments")

    # ---- 编制变化（A1）
    arrangement = arrangement_block(units, unit_kind, bool(stem_audio), rng)

    # ---- 副歌（A4）
    chorus = chorus_block(sec_units, B, beats_s, bool(stem_audio))

    # ---- 段落汇总
    ch_l = [u["lufs"] for u in sec_units if u["lufs"] is not None and CHORUS_RE.search(u["name"] or "") and not NOT_CHORUS_RE.search(u["name"] or "")]
    vs_l = [u["lufs"] for u in sec_units if u["lufs"] is not None and VERSE_RE.search(u["name"] or "")]
    first_ch = next((u["start_s"] for u in sec_units if CHORUS_RE.search(u["name"] or "") and not NOT_CHORUS_RE.search(u["name"] or "")), None)
    cand = [] if sec_units else novelty_boundaries(B, beat_db, beats_s)

    # ---- 调
    rel = key_relation(decl["key"], gkey["key"]) if (decl["key"] and gkey) else None
    key = {"global": gkey, "windows": wins, "window_s": KEY_WIN_S, "hop_s": KEY_HOP_S, "changes": changes, "modulation_detected": modulated,
           "declared": decl["key"], "declared_source": decl["key_source"], "relation": rel}

    # ---- 退场提示
    exits = exit_cues(project, sec_units, bool(stem_audio))

    # ---- 照做率
    bpm_ok = {"exact": True, "half_or_double": None, "miss": False}.get(tempo.get("bpm_match"))
    key_ok = {"same": True, "mode_only_match": True, "relative": None, "parallel": False, "other": False}.get(rel)
    # energy drop is only "asked for" when the card wrote exit / thinning cues; ambient or continuous-build songs that did
    # not ask for a dip are not penalised (2026-11-17 review M2)
    drop_asked = bool(exits.get("cues"))
    comp = {"bpm_ok": bpm_ok, "bpm_match": tempo.get("bpm_match"), "key_ok": key_ok, "key_relation": rel,
            "energy_drop_ok": bool(drops) if drop_asked else None, "exit_cues_ok": exits["ok"]}
    ev = [v for k, v in comp.items() if k.endswith("_ok") and v is not None]
    comp.update(evaluated=len(ev), passed=sum(1 for v in ev if v), rate=_r(sum(1 for v in ev if v) / len(ev), 3) if ev else None,
                enough=len(ev) >= MIN_COMPLIANCE_ITEMS,
                note=f"None = 没有声明值或需要听（半速/倍速、关系大小调），或卡里没要求能量下降，不计入照做率；"
                     f"可评估项少于 {MIN_COMPLIANCE_ITEMS} 个时照做率只作参考，不用于极致线")

    # ---- 旗标
    flags = []

    def flag(fid, flagged, basis, evidence):
        flags.append({"id": fid, "name": FLAG_NAMES[fid], "tier": FLAG_TIERS[fid], "flagged": flagged, "basis": basis, "evidence": evidence})

    flag("A1", arrangement["flagged"], arrangement["basis"], {"changes": arrangement["changes"], "units": unit_kind})
    flag("A2", not drops, "能量包络没有 ≥ %.0f dB 的谷" % DROP_PROMINENCE_DB if not drops else "有能量下降", {"drops": len(drops), "shape": shape})
    flag("A4", chorus["flagged"], chorus["basis"], {"n_choruses": chorus["n"]})
    h5 = None
    if rep.get("loop_score_after_60s") is not None and (rep.get("region_after_60s_s") or 0) >= H5_MIN_REGION_S:
        h5 = rep["loop_score_after_60s"] >= H5_LOOP_SCORE
    flag("H5", h5, f"60 s 后 {rep.get('loop_bars_after_60s')} 小节滞后的色度余弦 {rep.get('loop_score_after_60s')}" if h5 is not None else "60 s 之后太短或没有拍", {})
    cpb = harmony.get("changes_per_bar")
    h2 = None if cpb is None else bool(H2_RATE[0] <= cpb <= H2_RATE[1] and (harmony.get("spread") or 0) <= H2_SPREAD)
    flag("H2", h2, f"每小节换和弦 {cpb} 次，8 段极差 {harmony.get('spread')}" if cpb is not None else "拍或和弦判不出来", {})
    md = grid.get("median_abs_ms")
    r4 = None if md is None else bool(md <= R4_MEDIAN_MS and (grid.get("frac_within_15ms") or 0) >= R4_WITHIN_FRAC)
    flag("R4", r4, f"onset 偏移中位数 {md} ms，±15 ms 内 {grid.get('frac_within_15ms')}" if md is not None else "onset 太少", {})
    flagged = [f["id"] for f in flags if f["flagged"]]
    strong = [f for f in flagged if FLAG_TIERS[f] == "强规则"]

    res = {
        "tool": "form_audit", "version": 1, "analyzed": now_iso(), "wav": str(wav), "project": str(project) if project else None,
        "duration_s": round(dur, 3), "sample_rate": sr,
        "declared": decl,
        "energy": {"segments": [{"start_s": s, "end_s": e, "lufs": v} for (s, e), v in zip(seg_bounds, seg_l)], "segments_lufs": seg_l,
                   "shape": shape, "range_lu": rng, "drops": drops, "envelope_hop_s": hop_s},
        "sections": {"source": sec_src, "items": sec_units, "chorus_minus_verse_lu": _r(np.mean(ch_l) - np.mean(vs_l), 2) if ch_l and vs_l else None,
                     "first_chorus_s": first_ch, "candidate_boundaries_s": cand,
                     "note": "sections 来自 project.json（transcribe 写入或手填）" if sec_units else "没有 sections：只给候选边界，段落以转写或听为准，不看波形定段"},
        "segments": seg_units,
        "vocal_band": {"band_hz": list(VOCAL_BAND_HZ), "stem": vocal_role,
                       "per_unit": [{"name": u.get("name"), "mix_ratio": u.get("vocal_band_ratio_mix"), "stem_share": u.get("vocal_band_share_stem"),
                                     "vocal_to_mix_db": u.get("vocal_to_mix_db")} for u in units],
                       "overall_mix_ratio": band_ratio(mono, sr)},
        "arrangement": arrangement,
        "chorus_similarity": chorus,
        "repetition": rep,
        "harmony": harmony,
        "tempo": tempo,
        "grid": grid,
        "key": key,
        "exit_cues": exits,
        "compliance": comp,
        "ai_default_flags": flags,
        "flags": flagged,
        "flag_count": len(flagged),
        "strong_flags": strong,
        "other_flag_count": len(flagged) - len(strong),
        "thresholds": thresholds(),
        "notes": notes + ["所有阈值都是待确认假设；旗标只作信息，听的项以你的判断为准"],
    }
    if measure:  # P7: the numbers behind the atom layer's brightness / width / vocal-band checks; never breaks the audit
        try:
            res["atom_measures"] = atom_measures(x, sr, units, unit_kind, stem_audio, vocal_role, stem_width)
        except Exception as e:  # noqa: BLE001
            res["notes"].append(f"原子层的明暗、宽度、人声频带测量没跑成（{type(e).__name__}: {e}），这三项核对不判")
    # atom layer (atomic upgrade P5): only when the switch atoms is on for this project and it has a recipe
    if project:
        blk, err = None, None
        try:
            import atoms_audit  # noqa: PLC0415

            blk = atoms_audit.atom_checks(res, project, stems_dir)
        except Exception as e:  # noqa: BLE001  the atom layer must never break the audit
            err = e
        if blk is not None:
            apply_atoms(res, blk)
        elif err is not None and atoms_audit_on(project):
            res["notes"].append(f"原子层没跑成（{type(err).__name__}: {err}），旗标和照做率按旧口径")
    return res


def atoms_audit_on(project) -> bool:
    try:
        import atoms_audit  # noqa: PLC0415

        return atoms_audit.active(project)
    except Exception:  # noqa: BLE001
        return False


def atom_measures_wanted(project) -> bool:
    """P7: the atom layer will run for this project (switch atoms on and a recipe), so the audit measures what it needs."""
    if not project:
        return False
    try:
        import atoms_audit  # noqa: PLC0415

        return atoms_audit.wants_measures(project)
    except Exception:  # noqa: BLE001  a broken switch or recipe means the old audit
        return False


def apply_atoms(res: dict, blk: dict) -> None:
    """Atom layer (plan FA-01, FA-02, FA-10): A1 / A2 / A4 are judged only when the recipe asked for them; compliance
    checks the declared tempo / key, the planned energy contour instead of 'at least one dip', and the atom items."""
    import atoms_audit as AA  # noqa: PLC0415

    res["atoms"] = blk
    asked = blk.get("asked") or {}
    for f in res["ai_default_flags"]:
        if f["id"] in asked and not asked[f["id"]]:
            f["measured"] = {"flagged": f["flagged"], "basis": f["basis"]}
            f["flagged"], f["basis"] = None, AA.NOT_ASKED_BASIS
    flagged = [f["id"] for f in res["ai_default_flags"] if f["flagged"]]
    strong = [f for f in flagged if FLAG_TIERS[f] == "强规则"]
    res.update(flags=flagged, flag_count=len(flagged), strong_flags=strong, other_flag_count=len(flagged) - len(strong))
    old = res["compliance"]
    decl = blk.get("declared") or {}
    t, k = AA.own_result(blk, "tempo"), AA.own_result(blk, "key")
    key_info = decl.get("key_sent") is False          # P7f (review M2): a key Suno was never given is information only
    contour = (blk.get("energy_contour") or {}).get("realized")
    extra = AA.compliance_items(blk)
    comp = {"bpm_ok": old["bpm_ok"] if t == "absent" else t,
            "bpm_match": old["bpm_match"] if t == "absent" else decl.get("tempo_match"),
            "key_ok": None if key_info else (old["key_ok"] if k == "absent" else k),
            "key_relation": decl.get("key_relation") if key_info else (old["key_relation"] if k == "absent" else decl.get("key_relation")),
            "energy_contour_ok": contour, "exit_cues_ok": old["exit_cues_ok"], "atom_items": extra}
    ev = [v for v in (comp["bpm_ok"], comp["key_ok"], contour, comp["exit_cues_ok"], *extra.values()) if v is not None]
    src = "、".join(x for x in (decl.get("tempo_source") and f"速度按{decl['tempo_source']}",
                                  decl.get("key_source") and f"调按{decl['key_source']}") if x)
    comp.update(evaluated=len(ev), passed=sum(1 for v in ev if v), rate=_r(sum(1 for v in ev if v) / len(ev), 3) if ev else None,
                enough=len(ev) >= MIN_COMPLIANCE_ITEMS, mode="atoms",
                note=(f"原子层：{'速度、调按声明值核对（' + src + '）；' if src else ''}能量轮廓（矩阵能量和实测段落响度的排序相关）代替“能量至少下降一次”；"
                      + (f"调{AA.KEY_NOT_SENT}（key_ok 记 None）；" if key_info else "") +
                      f"另计配方原子的自动核对 {len(extra)} 项（{'、'.join(extra) or '无'}）。None = 没有声明值、要听或测不到，"
                      f"不计入照做率；可评估项少于 {MIN_COMPLIANCE_ITEMS} 个时照做率只作参考，不用于极致线"))
    res["compliance"] = comp


def classify_shape(seg_l: list) -> tuple[str, float | None]:
    """8 段 LUFS -> flat / building / arch / valley / other。"""
    v = [x for x in seg_l if x is not None]
    if len(v) < 4:
        return "unknown", None
    v = np.asarray(v)
    rng = float(v.max() - v.min())
    if rng < FLAT_RANGE_LU:
        return "flat", round(rng, 2)
    pk = int(np.argmax(v))
    runmax = np.maximum.accumulate(v)
    if pk >= len(v) - 3 and float((runmax[:pk + 1] - v[:pk + 1]).max()) < SHAPE_STEP_LU:
        return "building", round(rng, 2)
    lo = int(np.argmin(v[1:-1])) + 1
    if 1 < lo < len(v) - 2 and v[:lo].max() - v[lo] >= SHAPE_STEP_LU and v[lo + 1:].max() - v[lo] >= SHAPE_STEP_LU:
        return "valley", round(rng, 2)
    if 1 <= pk <= len(v) - 3 and v[pk] - v[0] >= SHAPE_STEP_LU and v[pk] - v[-1] >= SHAPE_STEP_LU:
        return "arch", round(rng, 2)
    return "other", round(rng, 2)


def key_changes(wins: list) -> tuple[list, bool]:
    """连续 MOD_MIN_WINDOWS 个窗以上的稳定调之间的变化。关系大小调之间的切换列出来，但不算转调（估计器常混淆）。"""
    runs = []
    for w in wins:
        if runs and runs[-1]["key"] == w["key"]:
            runs[-1]["wins"].append(w)
        else:
            runs.append({"key": w["key"], "wins": [w]})
    stable = [r for r in runs if len(r["wins"]) >= MOD_MIN_WINDOWS]
    out = []
    for a, b in zip(stable, stable[1:]):
        if a["key"] == b["key"]:
            continue
        rel = key_relation(a["key"], b["key"])
        t = (a["wins"][-1]["end_s"] + b["wins"][0]["start_s"]) / 2
        out.append({"t_s": round(t, 1), "from": a["key"], "to": b["key"], "relation": rel, "precision_s": KEY_HOP_S})
    return out, any(c["relation"] != "relative" for c in out)


def arrangement_block(units: list, kind: str, has_stems: bool, energy_range) -> dict:
    n = len(units)
    if n < 3:
        return {"basis": "单元太少", "flagged": None, "changes": None, "units": kind}
    if has_stems:
        sets = [sorted(r for r, s in (u.get("stems") or {}).items() if s["active"]) for u in units]
        changes = sum(1 for a, b in zip(sets, sets[1:]) if a != b)
        deltas = []
        for a, b in zip(units, units[1:]):
            sa, sb = a.get("stems") or {}, b.get("stems") or {}
            deltas.append(max((abs(max(sa[r]["rms_db"], -80) - max(sb[r]["rms_db"], -80)) for r in sa if r in sb), default=0.0))
        flagged = changes == 0 and max(deltas) < A1_STEM_CHANGE_DB
        return {"basis": "stems", "units": kind, "changes": changes, "active_sets": sets, "max_stem_change_db": _r(max(deltas), 1), "flagged": bool(flagged)}
    shapes = [_shape_diff(a.get("band_shape_db"), b.get("band_shape_db")) for a, b in zip(units, units[1:])]
    onsets = [_ratio_change(a.get("onset_density"), b.get("onset_density")) for a, b in zip(units, units[1:])]
    changes = sum(1 for s, o in zip(shapes, onsets) if (s or 0) >= A1_SHAPE_DB or (o or 0) >= A1_ONSET_RATIO)
    flat = energy_range is not None and energy_range < FLAT_RANGE_LU
    flagged = changes == 0 and flat
    return {"basis": "mix-estimate（没有分轨，按频带形状与 onset 密度近似）", "units": kind, "changes": changes,
            "band_shape_changes_db": shapes, "onset_density_changes": onsets, "flagged": bool(flagged)}


def chorus_block(sec_units: list, B: np.ndarray, beats_s: list, has_stems: bool) -> dict:
    ch = [u for u in sec_units if CHORUS_RE.search(u["name"] or "") and not NOT_CHORUS_RE.search(u["name"] or "")]
    if not sec_units:
        return {"n": 0, "pairs": [], "flagged": None, "basis": "没有 sections：先 transcribe 或手填 project.json 的 sections"}
    if len(ch) < 2:
        return {"n": len(ch), "pairs": [], "flagged": None, "basis": "副歌少于两遍"}
    bt = np.asarray(beats_s[: B.shape[1]])

    def prof(u):
        sel = np.where((bt >= u["start_s"]) & (bt < u["end_s"]))[0]
        if sel.size < 4:
            return None
        M = B[:, sel]
        grid = np.linspace(0, sel.size - 1, 32)
        P = np.stack([np.interp(grid, np.arange(sel.size), M[k]) for k in range(12)])
        v = P.ravel()
        n = np.linalg.norm(v)
        return v / n if n > 0 else None

    pairs = []
    for a, b in zip(ch, ch[1:]):
        pa, pb = prof(a), prof(b)
        cos = float(pa @ pb) if pa is not None and pb is not None else None
        dl = abs(a["lufs"] - b["lufs"]) if a["lufs"] is not None and b["lufs"] is not None else None
        sd = _shape_diff(a.get("band_shape_db"), b.get("band_shape_db"))
        od = _ratio_change(a.get("onset_density"), b.get("onset_density"))
        stem_d = None
        if has_stems:
            sa, sb = a.get("stems") or {}, b.get("stems") or {}
            stem_d = max((abs(max(sa[r]["rms_db"], -80) - max(sb[r]["rms_db"], -80)) for r in sa if r in sb), default=0.0)
        same = (cos is not None and cos >= A4_CHROMA_MIN and (dl or 0) < A4_DELTA_LU and (sd or 0) < A4_SHAPE_DB and (od or 0) < A4_ONSET_RATIO
                and (stem_d is None or stem_d < A4_STEM_DB))
        pairs.append({"a": f"{a['name']}@{a['start_s']}", "b": f"{b['name']}@{b['start_s']}", "chroma_cos": _r(cos, 3), "delta_lu": _r(dl, 2),
                      "band_shape_diff_db": sd, "onset_density_change": od, "max_stem_change_db": _r(stem_d, 1), "same": bool(same)})
    flagged = all(p["same"] for p in pairs)
    return {"n": len(ch), "pairs": pairs, "flagged": flagged,
            "basis": "每遍副歌：色度相同，且响度、频带形状、onset 密度%s都几乎不变" % ("、分轨" if has_stems else "") if flagged else "至少有一遍副歌在编制或能量上有差别"}


def exit_cues(project: Path | None, sec_units: list, has_stems: bool) -> dict:
    """输入卡段落标签里的退场提示（out、stripped、只留……）是否兑现：该段比上一段明显变薄。"""
    if not project:
        return {"ok": None, "cues": [], "note": "没有项目"}
    try:
        from transcribe import read_project_lyrics, section_key  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        return {"ok": None, "cues": [], "note": f"读不了歌词卡: {e}"}
    lyr, card = read_project_lyrics(project)
    cues = []
    seen: Counter = Counter()
    for s in lyr:
        k = section_key(s["name"])
        seen[k] += 1
        txt = s["tag"]
        if EXIT_RE.search(txt):  # 单独的 drop（电子乐的高潮）不算退场；drop out 算
            cues.append({"tag": f"[{s['tag']}]", "key": k, "occurrence": seen[k]})
    if not cues:
        return {"ok": None, "cues": [], "note": "输入卡里没有退场提示" if card else "没有输入卡"}
    if not sec_units:
        return {"ok": None, "cues": cues, "note": "没有 sections，无法对上段落"}
    occ: Counter = Counter()
    pos = {}
    for i, u in enumerate(sec_units):
        k = section_key(u["name"])
        occ[k] += 1
        pos[(k, occ[k])] = i
    results = []
    for c in cues:
        i = pos.get((c["key"], c["occurrence"]))
        if i is None or i == 0:
            results.append({**c, "honored": None, "why": "sections 里找不到这一段，或它是第一段"})
            continue
        u, p = sec_units[i], sec_units[i - 1]
        why = []
        if u.get("step_lu") is not None and u["step_lu"] <= EXIT_STEP_LU:
            why.append(f"响度降 {u['step_lu']} LU")
        if p.get("onset_density") and u.get("onset_density") is not None and (p["onset_density"] - u["onset_density"]) / p["onset_density"] >= EXIT_ONSET_DROP:
            why.append(f"onset 密度 {p['onset_density']}→{u['onset_density']}/s")
        if has_stems:
            for r, sp in (p.get("stems") or {}).items():
                su = (u.get("stems") or {}).get(r)
                if su and sp["active"] and (not su["active"] or sp["rms_db"] - su["rms_db"] >= EXIT_STEM_DROP_DB):
                    why.append(f"{r} 退场或降 ≥{EXIT_STEM_DROP_DB:.0f} dB")
        results.append({**c, "section": u["name"], "start_s": u["start_s"], "honored": bool(why), "why": "；".join(why) or "没有明显变薄"})
    judged = [r["honored"] for r in results if r["honored"] is not None]
    return {"ok": all(judged) if judged else None, "cues": results}


# ============================================================== 输出
def render_md(a: dict) -> str:
    yn = {True: "是", False: "否", None: "—"}
    c = a["compliance"]
    lines = [f"# 生成后审计 — {Path(a['wav']).name}", "", f"- 时间: {a['analyzed']}", f"- 时长: {a['duration_s']} s",
             f"- 能量弧: {a['energy']['shape']}（8 段极差 {a['energy']['range_lu']} LU），能量下降 {len(a['energy']['drops'])} 处",
             f"- 速度: 估计 {a['tempo'].get('bpm_refined')} BPM（声明 {a['declared']['bpm']}，{c['bpm_match']}），半速/倍速歧义: {yn[a['tempo'].get('ambiguous')]}",
             f"- 调: 估计 {(a['key']['global'] or {}).get('key')}（声明 {a['declared']['key']}，关系 {c['key_relation']}），转调: {yn[a['key']['modulation_detected']]}",
             (f"- 照做率: {c['passed']}/{c['evaluated']}（{c['rate']}）  bpm_ok={yn[c['bpm_ok']]} key_ok={yn[c['key_ok']]} energy_contour_ok={yn[c['energy_contour_ok']]} exit_cues_ok={yn[c['exit_cues_ok']]}"
              + "".join(f" {k}={yn[v]}" for k, v in (c.get("atom_items") or {}).items()) if c.get("mode") == "atoms" else
              f"- 照做率: {c['passed']}/{c['evaluated']}（{c['rate']}）  bpm_ok={yn[c['bpm_ok']]} key_ok={yn[c['key_ok']]} energy_drop_ok={yn[c['energy_drop_ok']]} exit_cues_ok={yn[c['exit_cues_ok']]}"),
             "", "| 旗标 | 名称 | 分级 | 出现 | 依据 |", "|---|---|---|---|---|"]
    for f in a["ai_default_flags"]:
        lines.append(f"| {f['id']} | {f['name']} | {f['tier']} | {yn[f['flagged']]} | {f['basis']} |")
    if a["sections"]["items"]:
        lines += ["", "| 段落 | 起点 s | LUFS | step_lu | onset/s |", "|---|---|---|---|---|"]
        lines += [f"| {u['name']} | {u['start_s']} | {u['lufs']} | {u.get('step_lu')} | {u['onset_density']} |" for u in a["sections"]["items"]]
    else:
        lines += ["", f"没有 sections。候选边界（秒，只供参考）: {a['sections']['candidate_boundaries_s']}"]
    if a.get("atoms"):
        import atoms_audit  # noqa: PLC0415

        lines += atoms_audit.render_lines(a["atoms"])
    if a.get("atom_measures"):  # P7: switch atoms on with a recipe only
        import atoms_audit  # noqa: PLC0415

        lines += atoms_audit.render_measures(a["atom_measures"])
    lines += ["", "> 阈值都是待确认假设；旗标是信息，不改变技术验收结论。听的项（五题、评分卡）以你的判断为准。"]
    return "\n".join(lines) + "\n"


def summary_lines(a: dict) -> list[str]:
    c = a["compliance"]
    fl = ", ".join(f"{f}（{FLAG_NAMES[f]}）" for f in a["flags"]) or "无"
    out = [
        f"能量弧 {a['energy']['shape']}（极差 {a['energy']['range_lu']} LU），下降 {len(a['energy']['drops'])} 处",
        f"速度 {a['tempo'].get('bpm_refined')} BPM（声明 {a['declared']['bpm']} → {c['bpm_match']}）；调 {(a['key']['global'] or {}).get('key')}（声明 {a['declared']['key']} → {c['key_relation']}）；转调 {a['key']['modulation_detected']}",
        f"网格偏移中位数 {a['grid'].get('median_abs_ms')} ms；每小节换和弦 {a['harmony'].get('changes_per_bar')} 次；60 s 后循环分 {a['repetition'].get('loop_score_after_60s')}",
        f"照做率 {c['passed']}/{c['evaluated']}（{c['rate']}）",
        f"AI 默认旗标: {fl}",
    ]
    if a.get("atoms"):
        import atoms_audit  # noqa: PLC0415

        out.append(atoms_audit.summary_line(a["atoms"]))
    return out


def resolve_target(arg: str) -> tuple[Path, Path | None]:
    p = Path(arg)
    if p.is_file():
        return p, find_project(p.resolve().parent)
    if p.is_dir() and (p / "project.json").is_file():
        pj = read_json(p / "project.json", {}) or {}
        takes = p / "04_takes"
        for key in ("selected_take", "last_take"):
            if pj.get(key) and (takes / pj[key]).is_file():
                return takes / pj[key], p
        cands = [f for f in sorted(takes.glob("*")) if f.suffix.lower() in AUDIO_EXTS] if takes.is_dir() else []
        if len(cands) == 1:
            return cands[0], p
        raise SystemExit(f"项目里没有选定整曲（selected_take），04_takes 里有 {len(cands)} 个文件：请直接给出 take.wav 路径")
    raise SystemExit(f"找不到 {arg}（应为 take.wav 或含 project.json 的项目目录）")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="take.wav 或项目目录")
    ap.add_argument("--out", help="输出目录（默认 项目/01_analysis；没有项目时放在 take 旁边）")
    ap.add_argument("--sections-from", help="从这个 JSON（project.json 格式）读 sections")
    ap.add_argument("--stems", help="分轨目录（默认 项目/05_stems）")
    ap.add_argument("--project", help="项目目录（默认按 take 所在位置找）：声明值、sections、配方和段落矩阵都从这里读")
    args = ap.parse_args(argv)
    wav, project = resolve_target(args.target)
    if args.project:
        project = resolve_project(args.project)
    res = audit(wav, project, Path(args.stems) if args.stems else None, Path(args.sections_from) if args.sections_from else None)
    out = Path(args.out) if args.out else ((project / "01_analysis") if project else wav.parent)
    write_json(out / "audit.json", res)
    (out / "audit.md").write_text(render_md(res), encoding="utf-8")
    print(f"{wav.name}: {res['duration_s']} s")
    for line in summary_lines(res):
        print("  " + line)
    print(f"  已写入 {out / 'audit.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
