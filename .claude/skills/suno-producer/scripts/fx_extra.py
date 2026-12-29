"""fx_extra.py — 补的几个小效果：闪光混响、哇音（后期层，2026-12-28）。

约定见 fx_base.py：func(x, sr, ctx=None, **params) -> (y, info)，出来等长、对齐、同声道数。
由 fx_registry.py 汇总，命令是 `sp.py fx`。这个文件没有自己的命令；自测是 selftest_extra.py。

  shimmer   混响的尾巴里一层一层叠高八度。用现有的混响和移调拼，不接真的反馈环
  wah       窄峰上下扫：跟着弹的力度走，或者按拍走

都是用户点名才做。混响、移调、滤波器组的做法见 fx_space.py，这里只有拼法，没有搬别人的代码。
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import signal

import fx_space as fs
from fx_base import Adapter, Param, db2lin

_LN60 = 2.0 * fs.LN1000  # 能量掉 60 dB 对应的自然对数


# ===================================================================================== 闪光混响
def stage_decay(decay_s: float, feedback: float, octaves: int) -> float:
    """每一层混响自己该有多长，整条尾巴才正好在 decay_s 掉 60 dB。

    混响套混响会越套越长：k 层套起来，能量包络是 e^(−u)·u^k/k!（u = 2·ln1000·t/每层的时间）。各层按 feedback^2k 相加，
    解出总和掉到百万分之一的 u，按比例把每一层缩短。
    """
    c, u = feedback * feedback, _LN60
    for _ in range(60):  # 不动点：右边对 u 的导数小于 c < 1，一定收敛
        u = _LN60 + math.log(sum((c * u) ** k / math.factorial(k) for k in range(octaves + 1)))
    return decay_s * _LN60 / u


@fs._adapter
def shimmer(x, sr, ctx, decay_s=4.0, feedback=0.6, octaves=2, kind="hall", predelay_ms=30.0, hf_damp=0.35, lf_cut_hz=250.0,
            hf_cut_hz=10000.0, width=1.0, mix=1.0, seed=20261222):
    """闪光混响：混响的声音升高八度，再送回同一个混响，一层比一层晚、一层比一层高。

    真的反馈环要逐块递归，参数一大就自激。这里把环展开成有限几层：
      w₀ = 混响(x)，w_k = 混响(升八度(w_{k−1}))，湿声 = Σ feedback^k·w_k
    层数有限、每层都是会衰减的冲激响应，所以输入停了以后只会越来越小，不会自激。
    回送的那一路先合成单声道再移调（省一半时间），混响自己把它重新铺到左右。
    """
    octaves = int(octaves)
    layers = octaves if feedback > 1e-3 else 0
    each = stage_decay(decay_s, feedback, layers)
    h = fs.synth_ir(sr, kind, each, hf_damp, lf_cut_hz, hf_cut_hz, width, 0.0, seed)
    pre = int(round(predelay_ms * sr / 1000.0))
    w, cut = fs._reverb_wet(x, h, pre)
    wet, levels, g = w.copy(), [fs._level_db(w)], 1.0
    both = h.sum(axis=1)[:, None, : x.shape[1]]  # 单声道送进去：左右两列输入相加
    for _ in range(layers):
        m = fs._mid(w)
        lost = fs.mono_fold_db(w)
        m = fs._vocoder_shift(m[:, None], sr, 2.0) * db2lin(min(-lost, 6.0))  # 折成单声道掉的电平补回来
        full = fs._fft_conv(m, both)
        w = np.zeros_like(x)
        if pre < x.shape[0]:
            w[pre:] = full[: x.shape[0] - pre]
        g *= feedback
        wet += g * w
        levels.append(fs._level_db(g * w))
    wet /= math.sqrt(sum(feedback ** (2 * k) for k in range(layers + 1)))  # 加了几层，总电平不变
    y = fs._mixdown(x, wet, mix)
    return y, {"layers": layers, "layer_levels_db": [fs._f(v, 1) for v in levels], "decay_s": fs._f(decay_s), "each_decay_s": fs._f(each),
               "wet_ends_after_s": fs._f((layers + 1) * h.shape[0] / sr + (layers + 1) * pre / sr), "wet_level_db": fs._f(fs._level_db(wet), 2),
               "dry_level_db": fs._f(fs._level_db(x), 2), "wet_mono_fold_db": fs._f(fs.mono_fold_db(wet), 2), "first_layer_tail_cut_db": fs._f(cut, 1)}


# ===================================================================================== 哇音
def _bandpass_sos(freq: float, q: float, sr: int) -> np.ndarray:
    """RBJ《Audio EQ Cookbook》的带通，峰顶正好 0 dB。"""
    w = 2.0 * math.pi * fs._safe_hz(freq, sr) / sr
    al = math.sin(w) / (2.0 * q)
    return np.array([[al, 0.0, -al, 1.0 + al, -2.0 * math.cos(w), 1.0 - al]]) / (1.0 + al)


def _pick_position(x: np.ndarray, sr: int, range_db: float, attack_ms: float, release_ms: float) -> np.ndarray:
    """弹得多重 → 峰在哪（0 = 最低，1 = 最高）。以这条轨自己最响的地方为准，所以和录得多大声没有关系。"""
    from fx_core import _coef, _decay_max

    env = _decay_max(np.sqrt(np.mean(x * x, axis=1)), _coef(sr, release_ms))
    a = _coef(sr, attack_ms)
    env = signal.lfilter([1.0 - a], [1.0, -a], env)
    lv = 20.0 * np.log10(np.maximum(env, 1e-10))
    if lv.max(initial=-200.0) < -120.0:
        return np.zeros(x.shape[0])
    top = float(np.percentile(lv[lv > lv.max() - 50.0], 95))  # 只看有声音的地方；门限跟着最响处走，录得小声也一样扫
    return np.clip((lv - (top - range_db)) / range_db, 0.0, 1.0)


def _ear_db(x: np.ndarray, sr: int) -> float:
    """按耳朵的灵敏度加权（IEC 61672 的 A 曲线）以后的电平。窄峰落在 1 kHz 上下，耳朵正灵；拿均方根去补会补过头三四 dB。"""
    f, p = signal.welch(x, sr, nperseg=min(8192, x.shape[0]), axis=0)
    f2 = f * f
    a = 12194.0 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2))
    return 10.0 * math.log10(float(np.sum(p.sum(axis=1) * a * a)) + 1e-30)


@fs._adapter
def wah(x, sr, ctx, mode="auto", freq_lo_hz=400.0, freq_hi_hz=1800.0, q=5.0, range_db=18.0, attack_ms=10.0, release_ms=150.0,
        rate_hz=1.0, note="", offset_s=0.0, match_level=True, mix=0.8):
    """哇音：一个窄峰在 freq_lo_hz 和 freq_hi_hz 之间上下扫。

    auto  弹得越重峰越高（跟包络）；beat  按拍来回，每个来回从最低处开始，走到一半在最高处。
    时变的窄滤波没法整段算，做法和 fx_space.phaser 一样：按每倍频程 4q 档摆一排固定的带通，整段滤完再按峰的位置
    在相邻两档之间线性过渡。过渡是连续的，所以扫的时候没有咔嗒声。
    match_level 把哇音补到和原来听着一样响，最多补 20 dB，并且峰值最多比原来高 3 dB。真吉他、键盘自动扫时要补 12–20 dB，
    不补的话这件乐器在混音里就没了。
    """
    n = x.shape[0]
    lo, hi = sorted((fs._safe_hz(freq_lo_hz, sr), fs._safe_hz(freq_hi_hz, sr)))
    octs = math.log2(hi / lo)
    count = max(2, int(math.ceil(octs * 4.0 * q)) + 1)
    rate = None
    if mode == "beat":
        rate = fs._rate_from(ctx, note, rate_hz)
        first = offset_s + float((ctx or {}).get("beat_offset_s") or 0.0)  # moves 的窗口前面有预热段，它会告诉我们窗口从哪开始
        where = 0.5 - 0.5 * np.cos(2.0 * math.pi * rate * (np.arange(n) / sr - first))
    else:
        where = _pick_position(x, sr, range_db, attack_ms, release_ms)
    pos = where * (count - 1)

    def work(j):
        w = np.clip(1.0 - np.abs(pos - j), 0.0, None)
        if not w.any():
            return None
        return signal.sosfilt(_bandpass_sos(lo * 2.0 ** (octs * j / (count - 1)), q, sr), x, axis=0) * w[:, None]

    wet = np.zeros_like(x)
    with ThreadPoolExecutor(min(fs._WORKERS, 6)) as ex:
        for s in range(0, count, 6):  # 分批，免得内存里同时放太多整段
            for part in ex.map(work, range(s, min(s + 6, count))):
                if part is not None:
                    wet += part
    gain = 0.0
    if match_level:
        gain = min(max(_ear_db(x, sr) - _ear_db(wet, sr), 0.0), 20.0)
        pk_in, pk_wet = float(np.max(np.abs(x))), float(np.max(np.abs(wet)))
        if pk_in > 0 and pk_wet > 0:
            gain = max(min(gain, 20.0 * math.log10(pk_in / pk_wet) + 3.0), 0.0)
    y = fs._mixdown(x, wet * db2lin(gain), mix)
    a, b = np.percentile(where, (2, 98))
    return y, {"mode": mode, "rate_hz": fs._f(rate, 4) if rate else None, "sweep_hz": [fs._f(lo * 2 ** (octs * a), 1), fs._f(lo * 2 ** (octs * b), 1)],
               "filters": count, "makeup_db": fs._f(gain, 2), "level_change_db": fs._f(fs._level_db(y) - fs._level_db(x), 2),
               "peak_change_db": fs._f(20.0 * math.log10((np.max(np.abs(y)) + 1e-12) / (np.max(np.abs(x)) + 1e-12)), 2)}


# ===================================================================================== 登记
ADAPTERS: dict[str, Adapter] = {a.name: a for a in [
    Adapter("shimmer", shimmer, {
        "decay_s": Param(4.0, 0.5, 12.0, "s", doc="整条尾巴（含高八度的几层）掉 60 dB 要多久"),
        "feedback": Param(0.6, 0.0, 0.9, "", doc="每一层高八度比前一层小多少（倍数）；0 = 普通混响。层数有限，调到顶也不自激"),
        "octaves": Param(2, 1, 4, "个", doc="往上叠几个八度"),
        "kind": Param("hall", choices=("plate", "room", "hall", "chamber"), doc="用哪种混响"),
        "predelay_ms": Param(30.0, 0.0, 250.0, "ms", doc="预延时，每一层都晚这么多"),
        "hf_damp": Param(0.35, 0.0, 1.0, "", doc="高频衰减得多快，大了闪光就暗"),
        "lf_cut_hz": Param(250.0, 0.0, 1000.0, "Hz", doc="湿声高通；0 = 不加"),
        "hf_cut_hz": Param(10000.0, 0.0, 24000.0, "Hz", doc="湿声低通；0 = 不加"),
        "width": Param(1.0, 0.0, 1.5, "", doc="湿声的宽度：0 = 单声道，1 = 左右不相关"),
        "mix": Param(1.0, 0.0, 1.0, "", doc=fs._P_MIX), "seed": fs._SEED},
        "space", "闪光混响：尾巴里一层层叠高八度，默认只出湿声"),
    Adapter("wah", wah, {
        "mode": Param("auto", choices=("auto", "beat"), doc="auto = 弹得越重峰越高；beat = 按拍来回扫"),
        "freq_lo_hz": Param(400.0, 100.0, 2000.0, "Hz", doc="峰最低到哪"), "freq_hi_hz": Param(1800.0, 400.0, 8000.0, "Hz", doc="峰最高到哪"),
        "q": Param(5.0, 1.0, 12.0, "", doc="峰有多窄，越大越尖"),
        "range_db": Param(18.0, 3.0, 48.0, "dB", doc="auto：比最响处低这么多时峰在最低处"),
        "attack_ms": Param(10.0, 1.0, 100.0, "ms", doc="auto：往上开得多快"), "release_ms": Param(150.0, 20.0, 1000.0, "ms", doc="auto：往回关得多快"),
        **fs._bpm_params(Param(1.0, 0.05, 8.0, "Hz", doc="beat：扫动速度")),
        "offset_s": Param(0.0, 0.0, 600.0, "s", doc="beat：第一拍在第几秒，每个来回从那里数"),
        "match_level": Param(True, doc="补到和原来听着一样响，最多 20 dB"), "mix": Param(0.8, 0.0, 1.0, "", doc=fs._P_MIX)},
        "mod", "哇音：窄峰上下扫，跟力度或按拍"),
]}
