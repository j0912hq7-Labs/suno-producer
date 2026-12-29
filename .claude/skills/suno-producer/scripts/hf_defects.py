"""hf_defects.py — 高频毛病的检测：两侧缺块、会动的闪烁、高频不跟音乐走、固定细线（后期层，2026-12-28）。只量，不改声音。

post_measure.py 用它出指标，fx_repair.py 用它定修哪里：两边是同一套口径，修完能用同一把尺复量。没有自己的命令；
指标看 `sp.py measure <音频>`，自测是 selftest_repair.py（sp.py selftest-post --only repair）。

四样毛病
  两侧缺块    侧声道 (L-R)/2 的高频一块一块地突然没了，中间声道还在响。听感是左右一会儿宽一会儿缩到中间。
  会动的闪烁  高频里零点几秒就没的孤立小尖峰，像水声、沙沙的亮点。
  不跟音乐走  高频自己响自己的，和低一个八度的起伏对不上，像盖了一层噪声。
  固定细线    一直停在同一个频率的哨音。

读数怎么看（2026-12-28 实测：24 个 Suno 官方 WAV；对照是 7 份 192k–320k mp3，来源各不相同；括号里是中位数）
  两侧缺块    大体分得开。10–16 kHz：Suno 3–28%（15%），对照 0–9%（3%），24 首里 21 首高过对照的最高值。4 份 YouTube 转存 20–27%，原因没查：
              可能是有损编码，也可能本来就是生成的（其中两份有和 Suno 同频率的固定细线）。遇到别处来的文件先问清来源。
  会动的闪烁  只分出一部分。Suno 每秒 5.0–13.6 个（8.3），对照 1.9–8.8 个（5.1）。沙锤、碎镲、气声也会数进来：单独的打击乐轨 6.3，
              主唱轨 5.4，鼓轨 1.7。只和同一首的另一版比。
  不跟音乐走  分不开：Suno 0.23–0.39（0.28），对照 0.21–0.43（0.28）。原来担心的鼓轨不误报（鼓 0.11、打击乐 0.06），偏高的是平的铺底
              （合成器轨 0.61）。只当参考。

出处和许可
  两侧缺块    锚点带、500 Hz 分带、缺损强度、时间平滑来自 sidespread 的 src/analysis/defects.rs（Apache-2.0，
              Copyright 2026 Sidespread contributors）。改动：原算法把“比锚点窄”都算缺损，窄的混音整首都会中；这里另要求
              侧声道自己比前后 2 秒该有的电平掉下去，两条同时成立才算缺块。
  会动的闪烁  频率中值残差、噪声感、窄度、非瞬态三个门来自 Deshimmer 的 core/stages/shimmer.py、core/context.py（MIT，
              Copyright (c) 2025-2026 TheApeMachine）。改动：先在时间上平滑 3 帧（不然白噪声自己的起伏也中）；按 2 kHz 分带；
              噪声感看前后半秒的中位数，强的闪点不会自己把自己当成音高；多两道门，长音和颤音的谐波（不够短）、镲片的固有频率
              （一直在）不算；按整块判，不是一帧一帧判。
  不跟音乐走  低一个八度的包络相关来自 noslop 的 app/restoration.py（MIT，Copyright (c) 2026 Klaus (leckminartor)）。
              改动：单个频点改成 250 Hz 一带，免得把频点自己的随机起伏算成不相关。
所有常数都是“怎么量”的定义，按上面的实测定的，待确认假设。目的只是音质，不是为了抹掉生成特征，也不处理水印。
"""
from __future__ import annotations

import math

import numpy as np
from scipy import ndimage, signal

from fx_base import as2d
from fx_space import _Stft, _db32

# ---- 两侧缺块
SIDE_MS = 85.0                     # 4096 点（48 kHz），步长 1024
SIDE_ANCHOR_HZ = (3000.0, 4500.0)  # 锚点带：这里的侧/中比当“这一刻该多宽”
SIDE_HZ = (5000.0, 20000.0)
SIDE_BAND_HZ = 500.0
SIDE_REF_S, SIDE_REF_PCT = 2.0, 70  # “该有的电平” = 前后各 2 秒的 70% 分位
SIDE_GONE_DB = (6.0, 15.0)          # 比该有的低 6 dB 开始算，低 15 dB 算全没了
SIDE_RANGES = {"5_10k": (5000.0, 10000.0), "10_16k": (10000.0, 16000.0), "16_20k": (16000.0, 20000.0)}

# ---- 会动的闪烁
SHIM_MS = 42.7                     # 2048 点，步长 512
SHIM_HZ = (5000.0, 16000.0)
SHIM_THR_DB = 8.0                  # 比左右 9 个频点的中位数高这么多才算尖峰
SHIM_BINS = 9
SHIM_SUB_HZ = 2000.0               # 三个门按 2 kHz 一段各算各的
SHIM_DUR_MS = (38.0, 100.0, 150.0)  # 短于第一个（不到 4 帧）是噪声起伏；到第二个为止全算；过了第三个当音乐
SHIM_STAY = (0.4, 3.0, 12.0)       # 看多少秒、平均高出多少 dB 就开始当音乐、每帧最多按多少 dB 计
SHIM_TONE_S = 0.5                  # 有没有音高，看前后一共这么久的中位数：一个强闪点不会自己把自己当成音高

# ---- 不跟音乐走
INC_BAND_HZ = 250.0
INC_SMOOTH_S, INC_WIN_S = 0.06, 1.0
INC_FLAT = 0.02                    # 一秒里包络的起伏（标准差比平均数）不到这么多，就是没有起伏可比，这一秒不算

# ---- 固定细线（和 post_measure 的 hf_ring_* 同一口径）
LINE_NFFT, LINE_HOP, LINE_BINS = 8192, 4096, 61


def _smooth01(v):
    v = np.clip(v, 0.0, 1.0)
    return v * v * (3.0 - 2.0 * v)


def _db(p, floor: float = 1e-20):
    return 10.0 * np.log10(np.maximum(p, floor))


def _near(v: np.ndarray, half_s: float, pct: float, hop_s: float) -> np.ndarray:
    """每一列前后各 half_s 秒的分位数。隔 4 帧算一次再插回来，省时间。"""
    step = 4
    size = int(round(2 * half_s / hop_s / step)) | 1
    r = ndimage.percentile_filter(v[::step], pct, size=(size, 1), mode="nearest")
    at = np.arange(v.shape[0]) / step
    i = np.minimum(at.astype(int), r.shape[0] - 1)
    j = np.minimum(i + 1, r.shape[0] - 1)
    w = (at - i)[:, None]
    return r[i] * (1 - w) + r[j] * w


# ===================================================================================== 两侧缺块
def mid_side(x) -> np.ndarray:
    x = as2d(x)
    return np.stack([0.5 * (x[:, 0] + x[:, 1]), 0.5 * (x[:, 0] - x[:, 1])], axis=1)


def side_bands(x, sr: int, block: int = 512) -> dict:
    """中、侧声道在每 500 Hz 一带里的平均功率（帧 × 带）和互谱实部。前 3 带是锚点，5 kHz 起才检测。"""
    st = _Stft(mid_side(x), sr, SIDE_MS)
    edges = np.arange(SIDE_ANCHOR_HZ[0], min(SIDE_HZ[1], sr / 2 - SIDE_BAND_HZ) + 1.0, SIDE_BAND_HZ)
    cut = np.searchsorted(st.freqs, edges)
    a, z, at, cnt = int(cut[0]), int(cut[-1]), cut[:-1] - cut[0], np.diff(cut)
    out = [np.zeros((st.frames, len(cnt))) for _ in range(3)]
    for k in range(0, st.frames, block):
        k1 = min(k + block, st.frames)
        m, s = st._spec(k, k1, 0)[:, a:z], st._spec(k, k1, 1)[:, a:z]
        for o, v in zip(out, (m.real ** 2 + m.imag ** 2, s.real ** 2 + s.imag ** 2, m.real * s.real + m.imag * s.imag)):
            o[k:k1] = np.add.reduceat(v, at, axis=1) / cnt
    return {"mid": out[0], "side": out[1], "cross": out[2], "lo": edges[:-1], "count": cnt, "stft": st}


def side_holes(x, sr: int, bands: dict | None = None) -> dict | None:
    """两侧缺块在哪：hole（帧 × 带，0–1）。同时给出修补要用的量。采样率太低、5 kHz 以上放不下两带时给 None。

    两条都成立才算：
      narrow  侧/中比锚点带窄（sidespread：比值/锚点从 0.78 往下算，0.30 封顶，时间上前后 2 帧按 1/(1+距离) 平均）
      gone    侧声道比“该有的”低 6–15 dB。该有的 = 前后 2 秒的 70% 分位；中间声道这一带弱了、或锚点带的侧声道
              也一起弱了，该有的就跟着降，所以宽的声音自己停下、渐弱，居中的踩镲打在宽的铺底上，都不算。
    """
    if sr / 2 < SIDE_HZ[0] + 3 * SIDE_BAND_HZ:
        return None
    b = bands or side_bands(x, sr)
    st, lo, n = b["stft"], b["lo"], b["count"]
    anc, hf = lo < SIDE_ANCHOR_HZ[1], lo >= SIDE_HZ[0]
    am, as_ = (b[q][:, anc] @ n[anc] / n[anc].sum() for q in ("mid", "side"))
    m, s = b["mid"][:, hf], b["side"][:, hf]
    top = m.max(axis=1)
    quiet = 1e-12 * st.n / 2                                   # 约 -120 dBFS 以下当没有声音
    act = (m >= 0.02 * np.maximum(am, top)[:, None]) & (m > quiet)
    ratio = s / np.maximum(m, 1e-30)
    rk = np.sort(np.where(act, ratio, np.inf), axis=1)         # 锚点带没声音时，改用这一帧各带的 75% 分位
    cnt = act.sum(axis=1)
    q75 = np.where(cnt > 0, rk[np.arange(len(rk)), np.maximum(np.ceil(0.75 * cnt).astype(int) - 1, 0)], 0.05)
    anchor = np.clip(np.where(am >= 0.02 * top, as_ / np.maximum(am, 1e-30), q75), 0.0025, 4.0)
    w = np.array([1 / 3, 1 / 2, 1.0, 1 / 2, 1 / 3])

    def settle(v):
        num = ndimage.convolve1d(np.where(act, v, 0.0), w, axis=0, mode="constant")
        den = ndimage.convolve1d(act.astype(float), w, axis=0, mode="constant")
        return np.where(act, _smooth01((num / np.maximum(den, 1e-9) - 0.15) / 0.70), 0.0)

    narrow = settle(_smooth01((0.78 - ratio / anchor[:, None]) / 0.48))
    md, sd, ad = _db(m), _db(s), _db(as_)[:, None]
    near = lambda v: _near(v, SIDE_REF_S, SIDE_REF_PCT, st.frame_s)  # noqa: E731
    expect = near(sd) + np.minimum(np.minimum(md - near(md), ad - near(ad)), 0.0)
    gone = _smooth01((expect - sd - SIDE_GONE_DB[0]) / (SIDE_GONE_DB[1] - SIDE_GONE_DB[0]))
    return {"hole": narrow * gone, "narrow": narrow, "active": act, "expect_db": expect, "mid_db": md, "side_db": sd, "anchor": anchor,
            "anchor_mid": am, "anchor_side": as_, "cross": b["cross"][:, hf], "lo": lo[hf], "count": n[hf], "stft": st}


def hole_share(h: dict, lo_hz: float = SIDE_HZ[0], hi_hz: float = SIDE_HZ[1], what: str = "hole") -> float | None:
    """缺块占比：中间声道在响的“帧 × 500 Hz”格子里，有多少格的侧声道没了。这一段几乎没有声音时给 None。"""
    b = (h["lo"] >= lo_hz) & (h["lo"] < hi_hz)
    act = h["active"][:, b]
    return float((h[what][:, b] >= 0.5)[act].mean()) if act.sum() >= 50 else None


# ===================================================================================== 会动的闪烁
def spectrum(x, sr: int) -> tuple:
    """闪烁和“不跟音乐走”共用的频谱：(_Stft, 功率, 全频带功率, 第一列是第几个频点)。"""
    st = _Stft(as2d(x), sr, SHIM_MS)
    df = sr / st.n
    b0 = int(0.375 * SHIM_HZ[0] / df)
    P, full = hf_power(st, b0, min(int(min(SHIM_HZ[1], sr / 2 - 500) / df) + 12, st.n // 2))
    return st, P, full, b0


def hf_power(st: _Stft, b0: int, b1: int, block: int = 1024) -> tuple[np.ndarray, np.ndarray]:
    """各声道平均的 |X|²，只留 [b0, b1) 这几列（float32）；另给每帧全频带的功率。"""
    out, full, ch = np.zeros((st.frames, b1 - b0), dtype=np.float32), np.zeros(st.frames), st.x.shape[1]
    for k in range(0, st.frames, block):
        k1 = min(k + block, st.frames)
        for c in range(ch):
            z = st._spec(k, k1, c)
            p = (z.real ** 2 + z.imag ** 2) / ch
            out[k:k1] += p[:, b0:b1].astype(np.float32)
            full[k:k1] += p.sum(axis=1)
    return out, full


def shimmer(x, sr: int, lo_hz: float = SHIM_HZ[0], hi_hz: float = SHIM_HZ[1], thr_db: float = SHIM_THR_DB, pw: tuple | None = None) -> dict | None:
    """会动的闪烁在哪：over（帧 × 频点，是不是尖峰）和 weight（0–1，几道门的乘积）。门按整块判：看一块尖峰最高的那一点，整块同一个数，
    不会只算到边上、漏掉正中间。held 是照门 5、门 6 看一定不是闪烁的地方（一直在响的）。

    1 尖峰    平滑 3 帧后的功率比左右 9 个频点的中位数高 thr_db 以上。
    2 噪声感  这 2 kHz 里的谱平坦度（前后共 0.5 秒的中位数）从 0.25 到 0.70 线性打开：一直有明显音高的地方不算。
    3 窄度    超过阈值的频点占比从 2% 到 15% 线性关上：太多就当是音乐。
    4 非瞬态  全频带或高频的电平一帧里跳 6–14 dB 时关上，跳的那一帧起护 4 帧（一个窗长）：鼓头不算。
    5 够短    连成一片的尖峰持续 38–100 毫秒全算，到 150 毫秒为止渐渐不算：长音、颤音的谐波不算。
    6 不常驻  同一频率前后 0.4 秒的平均高出量在 3 dB 以下全算，到 5 dB 为止渐渐不算：镲片的固有频率不算。
    频段太窄或信号太短给 None。pw 是 spectrum() 的结果，几样一起量时共用。
    """
    x = as2d(x)
    st, P, full, b0 = pw or (_Stft(x, sr, SHIM_MS), None, None, 0)
    pad, df = SHIM_BINS // 2, sr / st.n
    a, z = int(math.ceil(lo_hz / df)), int(min(hi_hz, sr / 2 - 500) / df)
    if z - a < 40 or x.shape[0] < 4 * st.n:
        return None
    if P is None:
        P, full = hf_power(st, a - pad, z + pad)
    else:
        P = P[:, a - pad - b0 : z + pad - b0]
    lv = _db32(ndimage.uniform_filter1d(P, 3, axis=0))
    lv -= ndimage.median_filter(lv, size=(1, SHIM_BINS), mode="nearest")
    lv, P = lv[:, pad:-pad], P[:, pad:-pad]
    over = lv >= thr_db
    # 门 4
    jump = np.zeros(st.frames)
    for p in (full, P.sum(axis=1, dtype=np.float64)):
        d = _db(p, 1e-12 * st.n)
        jump[1:] = np.maximum(jump[1:], np.diff(d))
    calm = 1.0 - ndimage.maximum_filter1d(np.clip((jump - 6.0) / 8.0, 0.0, 1.0), 5, origin=1)   # 看自己、前 3 帧和后 1 帧
    # 门 2、3
    width = max(20, int(round(SHIM_SUB_HZ / df)))
    cuts = [i for i in range(0, z - a, width)]
    if z - a - cuts[-1] < width // 2 and len(cuts) > 1:
        cuts.pop()
    soft, sub = np.zeros((st.frames, len(cuts))), np.zeros(z - a, dtype=int)
    for i, c in enumerate(cuts):
        s = slice(c, cuts[i + 1] if i + 1 < len(cuts) else z - a)
        sub[s] = i
        q = P[:, s].astype(np.float64) + 1e-14
        flat = np.exp(np.log(q).mean(axis=1)) / q.mean(axis=1)
        flat = ndimage.median_filter(flat, size=max(3, int(round(SHIM_TONE_S / st.frame_s)) | 1), mode="nearest")
        noisy = np.clip((flat - 0.25) / 0.45, 0.0, 1.0)
        slim = 1.0 - np.clip((over[:, s].mean(axis=1) - 0.02) / 0.13, 0.0, 1.0)
        soft[:, i] = noisy * slim * calm
    # 门 5：尖峰左右各放宽 1 个频点再连片，一帧里漂 3 个频点以内算同一个
    lab, num = ndimage.label(ndimage.maximum_filter1d(over, 3, axis=1), structure=np.ones((3, 3), dtype=int))
    dur = np.zeros(num + 1)
    dur[1:] = [(q[0].stop - q[0].start) for q in ndimage.find_objects(lab)]
    dur *= st.frame_s * 1000.0
    short = np.where(dur < SHIM_DUR_MS[0], 0.0, np.clip((SHIM_DUR_MS[2] - dur) / (SHIM_DUR_MS[2] - SHIM_DUR_MS[1]), 0.0, 1.0))
    # 门 6：这个频率前后 0.4 秒平均下来一直偏高，是镲片、铃的固有频率在门槛上下晃，不是闪烁
    stay = ndimage.uniform_filter1d(np.clip(lv, 0.0, SHIM_STAY[2]), max(3, int(round(SHIM_STAY[0] / st.frame_s)) | 1), axis=0, mode="nearest")
    stay = ndimage.maximum_filter1d(stay, 3, axis=1)
    # 每块取最高的那一点，六道门在那里的乘积就是整块的权重
    at = np.flatnonzero(over)
    ids = lab.ravel()[at]
    order = np.lexsort((lv.ravel()[at], ids))
    at, ids = at[order], ids[order]
    last = np.append(ids[1:] != ids[:-1], True)[: len(ids)]
    at, ids = at[last], ids[last]
    t, k = at // over.shape[1], at % over.shape[1]
    blob = np.zeros(num + 1, dtype=np.float32)
    blob[ids] = short[ids] * soft[t, sub[k]] * (1.0 - np.clip((stay[t, k] - SHIM_STAY[1]) / 2.0, 0.0, 1.0))
    weight = blob[lab]
    ld = _db(full, 1e-12 * st.n)
    live = ld > max(float(np.percentile(ld, 95)) - 40.0, -100.0 + 10 * math.log10(st.n * st.n / 4))
    return {"stft": st, "b0": a, "b1": z, "freqs": st.freqs[a:z], "over": over, "rise_db": lv, "weight": weight, "calm": calm, "label": lab, "num": num, "live": live,
            "held": (dur > SHIM_DUR_MS[2])[lab] | (stay > SHIM_STAY[1] + 2.0)}


def shimmer_rate(h: dict | None, lo_hz: float = 0.0, hi_hz: float = 1e9, min_weight: float = 0.25) -> float | None:
    """每秒多少个闪点：过了几道门（权重 ≥ min_weight）的孤立尖峰的个数，除以有声音的秒数。"""
    if h is None or not h["live"].any():
        return None
    if not h["num"]:
        return 0.0
    f = (h["freqs"] >= lo_hz) & (h["freqs"] < hi_hz)
    on = (h["weight"] >= min_weight) & h["over"] & h["live"][:, None] & f
    ids = np.unique(h["label"][on])
    return float((ids > 0).sum()) / (float(h["live"].sum()) * h["stft"].frame_s)


# ===================================================================================== 不跟音乐走
def incoherence(x, sr: int, lo_hz: float = SHIM_HZ[0], hi_hz: float = SHIM_HZ[1], pw: tuple | None = None) -> dict | None:
    """每 250 Hz 一带的包络和低一个八度的包络（中心频率一半处，±25%）做 1 秒滑动相关，1 − 平均相关，夹 0–1。

    接近 0 是跟着音乐起伏的真高频；接近 1 是自己响自己的。没有内容的带（比最响的带低 50 dB 以上）不算；两个包络里有一个几乎不动的那几秒
    也不算（一直不变的长音没有起伏可比，硬算只剩舍入误差）。一个能用的都没有就给 None。
    """
    x = as2d(x)
    if x.shape[0] < 3 * sr:
        return None
    st, P, _, b0 = pw or spectrum(x, sr)
    df, hi_hz = sr / st.n, min(hi_hz, sr / 2 - 500)
    w = max(3, int(round(INC_BAND_HZ / df)))
    k = P.shape[1] // w
    P = P[st.n // st.hop : x.shape[0] // st.hop + 1, : k * w]               # 只要整个窗都在音频里的帧：头尾那几帧有一半是补的零，会被当成一起变响、一起变轻
    E = np.sqrt(np.add.reduceat(P, np.arange(0, k * w, w), axis=1, dtype=np.float64) / w)
    E = ndimage.median_filter(E, size=(max(3, int(round(INC_SMOOTH_S / st.frame_s)) | 1), 1), mode="nearest")
    f = (b0 + (np.arange(k) + 0.5) * w) * df
    win = max(8, int(round(INC_WIN_S / st.frame_s)) | 1)
    mean = lambda v: ndimage.uniform_filter1d(v, win, axis=0, mode="nearest")  # noqa: E731
    lv = _db((E ** 2).mean(axis=0))
    at, val = [], []
    for j in np.flatnonzero((f >= lo_hz) & (f < hi_hz)):
        low = (f >= 0.375 * f[j]) & (f <= 0.625 * f[j])
        if lv[j] < lv.max() - 50 or not low.any():
            continue
        e, r = E[:, j], E[:, low].mean(axis=1)
        me, mr = mean(e), mean(r)
        ve, vr = mean(e * e) - me * me, mean(r * r) - mr * mr
        ok = (me > 1e-9) & (mr > 1e-9) & (ve > (INC_FLAT * me) ** 2) & (vr > (INC_FLAT * mr) ** 2)
        c = np.clip((mean(e * r) - me * mr) / np.sqrt(np.maximum(ve, 1e-30) * np.maximum(vr, 1e-30)), -1.0, 1.0)
        if ok.any():
            at.append(float(f[j]))
            val.append(float(np.clip(1.0 - c[ok].mean(), 0.0, 1.0)))
    return {"hz": np.array(at), "value": np.array(val)} if at else None


# ===================================================================================== 固定细线
def line_spectrum(x, sr: int, lo_hz: float, hi_hz: float) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """(频率, 高出邻域多少 dB, 中位数谱 dB)：发声帧的中位数谱减左右 61 个频点的中位数。发声的帧不到 30 个给 None。"""
    from post_measure import _active, _pdb, _stft_power

    x = as2d(x)
    if x.shape[0] < LINE_NFFT + 30 * LINE_HOP:
        return None
    f = np.fft.rfftfreq(LINE_NFFT, 1.0 / sr)
    keep = (f >= max(100.0, lo_hz - 500.0)) & (f <= min(hi_hz, sr / 2 - 500))
    if keep.sum() < LINE_BINS:
        return None
    H, T = [], []
    for _, P in _stft_power(x - x.mean(axis=0), LINE_NFFT, LINE_HOP, 256):
        H.append(P[:, keep])
        T.append(P.sum(axis=1))
    on = _active(_pdb(np.concatenate(T)))
    if on.sum() < 30:
        return None
    med = _pdb(np.median(np.concatenate(H)[on], axis=0))
    e = med - ndimage.median_filter(med, size=LINE_BINS, mode="nearest")
    e[med < med.max() - 80] = 0.0
    e[f[keep] < lo_hz] = 0.0
    return f[keep], e, med


def tops(f, e, med, min_db: float) -> list[tuple[float, float]]:
    """尖峰的 (频率, 高出多少 dB)，频率用抛物线插到零点几赫兹。e 的峰不一定是 med 的峰：强音的裙边正好被频段的边切断时也会冒出一个，
    那种不算；差一点的，顶点最多挪半个频点。"""
    out = []
    for i in signal.find_peaks(e, height=min_db, distance=5)[0]:
        a, b, c = med[max(i - 1, 0)], med[i], med[min(i + 1, len(med) - 1)]
        if max(a, b, c) < max(med[max(i - 2, 0)], med[min(i + 2, len(med) - 1)]):
            continue
        d = float(np.clip(0.5 * (a - c) / (a - 2 * b + c), -0.5, 0.5)) if a - 2 * b + c < 0 else 0.0
        out.append((float(f[i] + d * (f[1] - f[0])), float(e[i])))
    return out


def find_lines(x, sr: int, lo_hz: float = 5000.0, hi_hz: float = 19000.0, min_db: float = 6.0) -> list[dict]:
    """一直停在同一频率的细线：[{hz, prominence_db}]，从最突出的排起。

    和 post_measure._resonances 里的 hf_rings 同一口径（自测核对），多出来的只是频段和门槛可以改，频率用抛物线插到零点几赫兹，
    强音的裙边在频段边上冒出来的假峰不算。
    """
    sp = line_spectrum(x, sr, lo_hz, hi_hz)
    if sp is None:
        return []
    return sorted(({"hz": round(hz, 1), "prominence_db": round(up, 1)} for hz, up in tops(*sp, min_db)), key=lambda r: -r["prominence_db"])


# ===================================================================================== 给 post_measure 的一组数
def measure(x, sr: int, what=("side", "shimmer", "incoherence")) -> tuple[dict, dict, dict]:
    """返回 (指标, 细节, 量不出来的原因)。what 选量哪几样。"""
    x = as2d(x)
    m: dict = {}
    d: dict = {}
    why: dict = {}
    rnd = lambda v, n: None if v is None else round(float(v), n)  # noqa: E731
    if "side" in what:
        keys = ["side_hole_ratio"] + [f"side_hole_{k}" for k in SIDE_RANGES]
        h = side_holes(x, sr) if x.shape[1] == 2 and x.shape[0] >= sr else None
        if h is None:
            why.update({k: "单声道文件" if x.shape[1] != 2 else "不到 1 秒" if x.shape[0] < sr else "采样率太低" for k in keys})
        else:
            m["side_hole_ratio"] = rnd(hole_share(h), 3)
            for k, (a, b) in SIDE_RANGES.items():
                m[f"side_hole_{k}"] = rnd(hole_share(h, a, b), 3)
            d["side_narrow"] = {k: rnd(hole_share(h, a, b, "narrow"), 3) for k, (a, b) in SIDE_RANGES.items()}
            if m["side_hole_ratio"]:
                t = np.where(h["active"], h["hole"] >= 0.5, False).mean(axis=1)
                k = max(1, int(round(20.0 / h["stft"].frame_s)))
                c = np.concatenate([[0.0], np.cumsum(t)])
                i = int(np.argmax(c[k:] - c[:-k])) if len(t) > k else 0
                d["side_hole_worst_20s_at"] = round(max(0.0, float(h["stft"].times[i])), 1)
            why.update({k: "这一段几乎没有声音" for k in keys if m.get(k) is None})
    pw = spectrum(x, sr) if "shimmer" in what and "incoherence" in what else None
    if "shimmer" in what:
        h = shimmer(x, sr, pw=pw)
        m["hf_shimmer_per_s"] = rnd(shimmer_rate(h), 2)
        if m["hf_shimmer_per_s"] is None:
            why["hf_shimmer_per_s"] = "信号太短，或采样率太低" if h is None else "这一段几乎没有声音"
        else:
            d["hf_shimmer_by_band"] = {k: rnd(shimmer_rate(h, a, b), 2) for k, (a, b) in (("5_8k", (5e3, 8e3)), ("8_12k", (8e3, 12e3)), ("12_16k", (12e3, 16e3)))}
    if "incoherence" in what:
        h = incoherence(x, sr, pw=pw)
        m["hf_incoherence"] = rnd(h["value"].mean(), 3) if h else None
        if h:
            d["hf_incoherence_by_band"] = {k: rnd(h["value"][q].mean(), 3) for k, q in (("5_10k", h["hz"] < 1e4), ("10_16k", h["hz"] >= 1e4)) if q.any()}
        else:
            why["hf_incoherence"] = "不到 3 秒，或 5 kHz 以上几乎没有内容，或电平一直不变、没有起伏可比"
    return m, d, why
