"""fx_core.py — 后期层的核心效果器：工具、EQ、动态、饱和、限幅、抖动（2026-12-22）。

约定见 fx_base.py。每个适配器是模块里的一个函数 fx_<名字>(x, sr, ctx=None, **参数) -> (y, info)，参数的默认值和范围只写在
它上面的 @_fx(...) 里，一处为准；汇总在模块底部的 ADAPTERS，由 fx_registry.py（sp.py fx）取用。

别的模块可以直接用的函数（不是适配器）
  split_bands(x, sr, [f1, f2…], phase)     LR4 分频，各段相加平坦
  eq_sos(bands, sr) / sos_mag(sos, f, sr)  多段 EQ 的系数、幅频
  linear_phase_fir(sos, sr, taps)          把一组 IIR 的幅频做成线性相位 FIR
  ltas(x, sr) / octave_smooth(...)         长期平均谱、按倍频程平滑
  gain_reduction_curve(...) / smooth_gr(...)  压缩静态曲线、起音释放平滑（向量化）
  nonlinear_delta(x, fn, factor)           过采样跑一个无记忆非线性，只返回它带来的变化
  true_peak_envelope(x, sr) / true_peak_db(x, sr)  过采样峰值包络、真峰值
  limit_tp(x, p, gain_lin, sr, …)          真峰值限幅的一遍（给 master.py 的响度搜索循环用）
  limit_true_peak(x, sr, …)                限幅加复核，保证真峰值不过天花板
  quantize_dither(x, bits, …)              降位深，带 TPDF 或噪声整形抖动
  vocal_ride_curve(x, sr, …)               人声骑行的增益曲线（可写成 REAPER 的音量包络）

几条共同的做法
  - 动态处理一律用一条增益曲线乘所有声道（取各声道最大值或平均能量检波），左右比例不变，声像不漂。
  - 离线处理，能零相位的就零相位（分频、动态 EQ、去齿音、激励），前视和 FIR 延迟都已补偿，输出和输入对齐、等长。
  - 没有逐样本的 Python 循环：指数释放用 sac_compat.release_pass（对数域累积最大值），一阶平滑用 scipy.signal.lfilter，
    保持段用 maximum_filter1d。
  - 非线性环节过采样后只取“变化量”再降回来，干声本身不经过重采样滤波，所以最高频不会掉，湿声为零时输出逐样本等于输入。
  - 电平单位是 dBFS：峰值检波读采样峰值；RMS 检波读真实有效值（满刻度正弦读 -3.01 dB）。

算法出处（按公式和原理自己写的，没有抄代码）
  双二阶        R. Bristow-Johnson, Audio EQ Cookbook。峰值段直接用 sac_compat.peaking_sos，和母带现有 EQ 同一套系数。
  LR4 分频      S. Linkwitz & R. Riley, 1976, JAES 24(1)。零相位版：二阶巴特沃斯正反各滤一遍，低通和高通的幅度加起来正好是 1。
  压缩器        D. Giannoulis, M. Massberg, J. Reiss, 2012, JAES 60(6)：对数域前馈、软拐点、解耦的起音和释放。
  限幅器        G. Luff (Signalsmith), 2022 的文章：滑动最小值加保持段、指数释放、多级矩形平滑；真峰值估计按 ITU-R BS.1770-5 附件 2。
  K 加权        ITU-R BS.1770-5 附件 1；换采样率时用的模拟原型参数和 pyloudnorm（MIT）的 DeMan 滤波器是同一组数。
  低频谐波      切比雪夫多项式：T_n(cos θ) = cos nθ，用来由基频生成第 n 次谐波。
  噪声整形      误差反馈量化的等价写法：先除以整系数多项式、量化、再乘回来（见 quantize_dither）。
没有经过听感验证：默认值是保守起点，来源是调研记录 r08、r09、r12，全部是待确认假设。
"""
from __future__ import annotations

import functools
import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import fx_base
from fx_base import Adapter, Param, as2d, db2lin, lin2db

_REGISTERED: list[Adapter] = []
_WORKERS = max(1, min(8, (os.cpu_count() or 2) // 2))
FLOOR_DB = -120.0  # 电平下限：再小都当作它，避免 log(0)


# ============================================================ 登记
def _check_types(adapter: Adapter, clean: dict) -> dict:
    """clean_params 会放过 None 和字符串；这里把数字型、开关型参数再核对一遍，写错了就报清楚。"""
    out = dict(clean)
    for key, spec in adapter.params.items():
        v = out[key]
        if spec.choices or isinstance(spec.default, (list, tuple, dict, str)):
            continue
        if isinstance(spec.default, bool):
            if isinstance(v, str) or v not in (True, False):
                raise ValueError(f"{adapter.name}.{key} 要写 true 或 false，现在是 {v!r}")
            out[key] = bool(v)
        elif v is None:
            if spec.default is not None:
                raise ValueError(f"{adapter.name}.{key} 要给一个数")
        elif isinstance(v, (bool, str)) or not np.isscalar(v):
            if not (spec.default is None and spec.lo is None and spec.hi is None):
                raise ValueError(f"{adapter.name}.{key} 要是一个数，现在是 {v!r}")
    return out


def _fx(stage: str, doc: str, params: dict, needs: tuple = ()):
    """把 fx_<名字> 登记成适配器。直接调用和经 fx_base.run 调用走同一套默认值和范围检查。"""

    def deco(fn):
        name = fn.__name__.removeprefix("fx_")

        @functools.wraps(fn)
        def func(x, sr, ctx=None, **kw):
            x = as2d(x)
            clean, notes = fx_base.clean_params(adapter, kw)
            clean = _check_types(adapter, clean)
            if x.shape[0] == 0 or x.shape[1] == 0:
                return x.copy(), {"skipped": "空信号"}
            if not np.all(np.isfinite(x)):
                raise ValueError(f"{name}: 输入里有非有限数")
            y, info = fn(x, int(sr), dict(ctx or {}), **clean)
            if notes:
                info = {**info, "param_notes": notes}
            return y, info

        adapter = Adapter(name=name, func=func, params=dict(params), stage=stage, doc=doc, needs=tuple(needs))
        _REGISTERED.append(adapter)
        return func

    return deco


def _r(v, nd: int = 3):
    """给 info 用的普通数字；不是有限数就写 None。"""
    v = float(v)
    return round(v, nd) + 0.0 if math.isfinite(v) else None


# ============================================================ 小工具
def _coef(sr: int, ms: float) -> float:
    """一阶平滑的系数 exp(-1/(τ·sr))；τ 是走完 63.2% 的时间。0 毫秒 = 不平滑。"""
    return math.exp(-1000.0 / (float(ms) * sr)) if ms > 0 else 0.0


def _samples(sr: int, ms: float) -> int:
    return max(0, int(round(sr * float(ms) / 1000.0)))


def _safe_freq(f: float, sr: int) -> float:
    return float(min(max(float(f), 1.0), 0.49 * sr))


# 递归滤波器遇到长段数字静音，状态会衰减成非规格化数（小于 2e-308），那时每次乘法慢几十倍。滤波前垫一个 -600 dB 的常数，
# 滤完把 -500 dB 以下的清零：静音仍然是全零，别处的改变小于 float64 的舍入误差。
_TINY = 1e-30


def _flush(y: np.ndarray) -> np.ndarray:
    y[np.abs(y) < 1e-25] = 0.0
    return y


def _onepole(v: np.ndarray, coef: float, start: float = 0.0) -> np.ndarray:
    if coef <= 0.0:
        return v
    from scipy.signal import lfilter

    return _flush(lfilter([1.0 - coef], [1.0, -coef], v + _TINY, zi=[coef * start])[0])


def _decay_max(v: np.ndarray, coef: float) -> np.ndarray:
    """d[n] = max(v[n], coef·d[n-1])：立刻跟上去，按指数放下来。v 要 >= 0。"""
    if coef <= 0.0:
        return np.maximum(v, 0.0)
    from sac_compat import release_pass

    return 1.0 - release_pass(1.0 - v, coef)


def _window_max(v: np.ndarray, back: int, ahead: int) -> np.ndarray:
    """m[n] = max(v[n-back … n+ahead])，两头以外按 0 算。"""
    back, ahead = int(back), int(ahead)
    if back + ahead <= 0:
        return v.copy()
    from scipy.ndimage import maximum_filter1d

    if (back + ahead) % 2:
        back += 1  # 凑成奇数窗，中心才明确
    size = back + ahead + 1
    half = size // 2
    padded = np.concatenate([np.zeros(size), v, np.zeros(size)])
    m = maximum_filter1d(padded, size=size, mode="constant", cval=0.0)
    i0 = size + ahead - half
    return m[i0 : i0 + v.shape[0]]


def _moving_mean(v: np.ndarray, w: int, align: str = "past") -> np.ndarray:
    """w 个样本的滑动平均。past = 只看过去（因果）；center = 居中。两头以外按 0 算。"""
    w = max(1, int(w))
    if w == 1:
        return v.copy()
    from scipy.ndimage import uniform_filter1d

    if align == "center":
        w += 1 - w % 2
        return uniform_filter1d(v, size=w, mode="constant", cval=0.0)
    w += 1 - w % 2
    padded = np.concatenate([np.zeros(w), v])
    m = uniform_filter1d(padded, size=w, mode="constant", cval=0.0)
    i0 = w - w // 2
    return m[i0 : i0 + v.shape[0]]


def _advance(s: np.ndarray, k: int) -> np.ndarray:
    """把控制曲线提前 k 个样本（前视）。"""
    k = min(int(k), s.shape[0] - 1)
    return s if k <= 0 else np.concatenate([s[k:], np.full(k, s[-1])])


def _filtfilt(sos: np.ndarray, x: np.ndarray, sr: int, fc: float) -> np.ndarray:
    """零相位滤波。两头镜像延长约三个周期（信号太短时能延多少算多少）。

    用偶对称而不是 scipy 默认的奇对称：文件停在波形半路时，奇对称会把端点的值当成新的中心，等于在边上加一段直流，低频段里会
    凭空多出一块；镜像延长没有这个问题，直流信号也照样是直流。"""
    from scipy.signal import sosfiltfilt

    n = x.shape[0]
    if n < 2:
        return x * float(sos_mag(sos, np.array([0.0]), sr)[0]) ** 2
    return _flush(sosfiltfilt(sos, x + _TINY, axis=0, padtype="even", padlen=min(n - 1, int(3 * sr / max(fc, 1.0)))))


def _key_signal(ctx: dict, x: np.ndarray, which: str) -> np.ndarray:
    """检波用的信号：self = 自己；sidechain = ctx['sidechain']（长度不同时截断或补零）。"""
    if which == "self":
        return x
    sc = ctx.get("sidechain")
    if sc is None:
        raise ValueError("选了外部侧链（key=sidechain），但 ctx 里没有 sidechain")
    sc = as2d(sc)
    if not np.all(np.isfinite(sc)):
        raise ValueError("侧链信号里有非有限数")
    n = x.shape[0]
    return sc[:n] if sc.shape[0] >= n else np.vstack([sc, np.zeros((n - sc.shape[0], sc.shape[1]))])


def _level_db(key: np.ndarray, sr: int, mode: str = "peak", rms_ms: float = 10.0, hold_ms: float = 0.0, align: str = "past") -> np.ndarray:
    """联动检波：峰值取各声道最大的 |x|，RMS 取各声道平均能量。返回 (n,) 的 dBFS。"""
    if mode == "rms":
        p = np.maximum(_moving_mean(np.mean(key * key, axis=1), _samples(sr, rms_ms), align), 0.0)
        lv = 10.0 * np.log10(np.maximum(p, 10.0 ** (FLOOR_DB / 10.0)))
        if hold_ms > 0:
            lv = _window_max(lv - FLOOR_DB, _samples(sr, hold_ms), 0) + FLOOR_DB
        return lv
    p = np.max(np.abs(key), axis=1)
    if hold_ms > 0:
        p = _window_max(p, _samples(sr, hold_ms), 0)
    return 20.0 * np.log10(np.maximum(p, 10.0 ** (FLOOR_DB / 20.0)))


def _apply_gain_db(x: np.ndarray, g_db: np.ndarray) -> np.ndarray:
    return x * np.power(10.0, g_db / 20.0)[:, None]


def _loudness(x: np.ndarray, sr: int) -> float | None:
    """BS.1770 积分响度（pyloudnorm，和 master.py 同一把尺）。短于 0.4 秒或低于 -70 LUFS 时量不出，返回 None。"""
    if x.shape[0] <= int(0.4 * sr) or not np.any(x):
        return None
    import pyloudnorm as pyln

    v = float(pyln.Meter(sr).integrated_loudness(x[:, :2]))
    return v if math.isfinite(v) and v > -70.0 else None


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


def _match_gain_db(dry: np.ndarray, wet: np.ndarray, sr: int, limit: float = 24.0) -> float:
    """把 wet 补到和 dry 一样响要多少 dB。先比 LUFS，量不出就比 RMS，再不行就是 0。"""
    a, b = _loudness(dry, sr), _loudness(wet, sr)
    if a is not None and b is not None:
        d = a - b
    else:
        ra, rb = _rms(dry), _rms(wet)
        d = 20.0 * math.log10(ra / rb) if ra > 1e-9 and rb > 1e-9 else 0.0
    return float(np.clip(d, -limit, limit))


def _gr_info(s: np.ndarray, level: np.ndarray, floor_db: float = -60.0) -> dict:
    """增益衰减的统计。平均值和 95% 分位只算有信号的样本（检波电平高于 floor_db）。"""
    act = level > floor_db
    v = s[act]
    out = {"max_gr_db": _r(np.max(s)) if s.size else 0.0}
    out["avg_gr_db"] = _r(np.mean(v)) if v.size else 0.0
    out["p95_gr_db"] = _r(np.percentile(v[:: max(1, v.size // 200000)], 95)) if v.size else 0.0
    out["gr_time_pct"] = _r(100.0 * np.count_nonzero(v > 0.5) / v.size, 1) if v.size else 0.0
    return out


def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """连续为真的段：返回 (起点, 终点) 两个数组，终点不含。"""
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return np.flatnonzero(d == 1), np.flatnonzero(d == -1)


# ============================================================ 滤波器系数
def biquad_sos(kind: str, freq: float, sr: int, gain_db: float = 0.0, q: float = 0.7071) -> np.ndarray:
    """RBJ 双二阶，一行 SOS。kind: peak / low_shelf / high_shelf / notch / bandpass（中心增益 0 dB）。

    搁架的 freq 是增益走到一半（dB）的位置；q=0.7071 是没有过冲的最陡一档，越小越缓。"""
    f = _safe_freq(freq, sr)
    if kind == "peak":
        from sac_compat import peaking_sos

        return peaking_sos(f, gain_db, q, sr)
    w = 2.0 * math.pi * f / sr
    cw, alpha = math.cos(w), math.sin(w) / (2.0 * q)
    if kind in ("low_shelf", "high_shelf"):
        A = 10.0 ** (gain_db / 40.0)
        k = 2.0 * math.sqrt(A) * alpha
        s = 1.0 if kind == "low_shelf" else -1.0  # 高搁架 = 低搁架把 cos 反号
        c = s * cw
        b0 = A * ((A + 1) - (A - 1) * c + k)
        b1 = s * 2 * A * ((A - 1) - (A + 1) * c)
        b2 = A * ((A + 1) - (A - 1) * c - k)
        a0 = (A + 1) + (A - 1) * c + k
        a1 = -s * 2 * ((A - 1) + (A + 1) * c)
        a2 = (A + 1) + (A - 1) * c - k
    elif kind == "notch":
        b0, b1, b2 = 1.0, -2.0 * cw, 1.0
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif kind == "bandpass":
        b0, b1, b2 = alpha, 0.0, -alpha
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    else:
        raise ValueError(f"不认识的滤波器类型: {kind}")
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]])


def tilt_sos(pivot: float, gain_db: float, sr: int) -> np.ndarray:
    """倾斜 EQ：一阶，H(s) = (r·s + w0)/(s + r·w0)，r = 10^(gain/40)。

    支点处正好 0 dB；最低端 -gain/2，最高端 +gain/2，两端之差就是 gain_db。正数 = 更亮。"""
    r = 10.0 ** (gain_db / 40.0)
    t = math.tan(math.pi * _safe_freq(pivot, sr) / sr)
    a0 = 1.0 + r * t
    return np.array([[(r + t) / a0, (t - r) / a0, 0.0, 1.0, (r * t - 1.0) / a0, 0.0]])


SLOPES = (12, 24, 48)


def pass_sos(kind: str, freq: float, slope: int, sr: int, zero_phase: bool = False) -> np.ndarray:
    """高通或低通的巴特沃斯系数。zero_phase 时给一半的阶数（正反各滤一遍后斜率才是标称值，截止点 -6 dB）。"""
    from scipy.signal import butter

    order = int(slope) // 6
    if zero_phase:
        order //= 2
    return butter(order, _safe_freq(freq, sr), "highpass" if kind == "hpf" else "lowpass", fs=sr, output="sos")


EQ_TYPES = ("peak", "low_shelf", "high_shelf", "notch", "tilt", "hpf", "lpf")
_EQ_KEYS = {"type", "freq", "gain_db", "q", "slope"}


def normalize_bands(bands) -> list[dict]:
    """整理多段 EQ 的列表：[{type, freq, gain_db, q, slope}]。没写 type 按 peak（和流派模板的 master.eq 兼容）。"""
    if isinstance(bands, dict):
        bands = [bands]
    if not isinstance(bands, (list, tuple)):
        raise ValueError("EQ 的 bands 要是一个列表")
    out = []
    for i, b in enumerate(bands, 1):
        if not isinstance(b, dict):
            raise ValueError(f"EQ 第 {i} 段要是映射 {{type, freq, gain_db, q}}")
        extra = sorted(set(b) - _EQ_KEYS)
        if extra:
            raise ValueError(f"EQ 第 {i} 段有不认识的键: {', '.join(map(str, extra))}")
        kind = b.get("type", "peak")
        if kind not in EQ_TYPES:
            raise ValueError(f"EQ 第 {i} 段的 type 只能是 {list(EQ_TYPES)}，现在是 {kind!r}")
        try:
            row = {"type": kind, "freq": float(b["freq"]), "gain_db": float(b.get("gain_db", 0.0)),
                   "q": float(b.get("q", 1.0 if kind == "peak" else 0.7071)), "slope": int(b.get("slope", 12))}
        except KeyError:
            raise ValueError(f"EQ 第 {i} 段缺 freq") from None
        except TypeError:
            raise ValueError(f"EQ 第 {i} 段的数值写错了: {b}") from None
        if not all(math.isfinite(row[k]) for k in ("freq", "gain_db", "q")):
            raise ValueError(f"EQ 第 {i} 段有非有限数")
        if not 5.0 <= row["freq"] <= 96000.0:
            raise ValueError(f"EQ 第 {i} 段的 freq 超出 5–96000 Hz: {row['freq']:g}")
        if abs(row["gain_db"]) > 24.0:
            raise ValueError(f"EQ 第 {i} 段的 gain_db 超出 ±24: {row['gain_db']:g}")
        if not 0.1 <= row["q"] <= 40.0:
            raise ValueError(f"EQ 第 {i} 段的 q 超出 0.1–40: {row['q']:g}")
        if row["slope"] not in SLOPES:
            raise ValueError(f"EQ 第 {i} 段的 slope 只能是 {list(SLOPES)}")
        out.append(row)
    return out


def eq_sos(bands, sr: int) -> np.ndarray:
    """多段 EQ 的 SOS（各段串联）。空列表返回直通。高于奈奎斯特的低通、峰值等段没有意义，直接略过。"""
    rows = []
    for b in normalize_bands(bands):
        if b["freq"] >= 0.5 * sr:
            continue
        if b["type"] in ("hpf", "lpf"):
            rows.append(pass_sos(b["type"], b["freq"], b["slope"], sr))
        elif b["type"] == "tilt":
            rows.append(tilt_sos(b["freq"], b["gain_db"], sr))
        elif b["type"] == "notch" or b["gain_db"] != 0.0:
            rows.append(biquad_sos(b["type"], b["freq"], sr, b["gain_db"], b["q"]))
    return np.vstack(rows) if rows else np.array([[1.0, 0.0, 0.0, 1.0, 0.0, 0.0]])


def sos_mag(sos: np.ndarray, freqs, sr: int) -> np.ndarray:
    """|H(f)|，线性值。"""
    z = np.exp(-2j * np.pi * np.asarray(freqs, dtype=np.float64) / sr)
    h = np.ones(z.shape, dtype=complex)
    for b0, b1, b2, a0, a1, a2 in np.atleast_2d(sos):
        h *= (b0 + b1 * z + b2 * z * z) / (a0 + a1 * z + a2 * z * z)
    return np.abs(h)


def _sosfilt(sos: np.ndarray, x: np.ndarray) -> np.ndarray:
    from scipy.signal import sosfilt

    return _flush(sosfilt(sos, x + _TINY, axis=0))


def k_weight_sos(sr: int) -> np.ndarray:
    """BS.1770 的 K 加权（高搁架加高通），任意采样率。48 kHz 下和标准给的系数表一致（自测里核对）。"""
    f0, g, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = math.tan(math.pi * f0 / sr)
    vh = 10.0 ** (g / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    shelf = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0, 1.0,
             2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    f0, q = 38.13547087602444, 0.5003270373238773
    k = math.tan(math.pi * f0 / sr)
    a0 = 1.0 + k / q + k * k
    return np.array([shelf, [1.0, -2.0, 1.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]])


# ============================================================ 分频
def split_bands(x, sr: int, crossovers, phase: str = "zero") -> list[np.ndarray]:
    """LR4（24 dB/oct）分频，返回从低到高的各段，段数 = 分频点数 + 1。

    phase="zero"     二阶巴特沃斯正反各滤一遍，幅度就是 LR4 的 1/(1+w^4)；高段 = 余下的部分，各段相加逐样本等于输入。
    phase="minimum"  两级二阶巴特沃斯串联（实时设备的做法）；较低的段补上后面分频点的全通，相加后幅频平坦，但相位转过去了。
    分频点要递增，并且在 (0, 0.49·sr) 里面。"""
    from scipy.signal import butter

    x = as2d(x)
    fs = [float(f) for f in np.atleast_1d(np.asarray(crossovers, dtype=np.float64))]
    if not fs or any(b <= a for a, b in zip(fs, fs[1:])) or fs[0] <= 0 or fs[-1] >= 0.49 * sr:
        raise ValueError(f"分频点要递增并且在 0 到 {0.49 * sr:g} Hz 之间: {fs}")
    if phase not in ("zero", "minimum"):
        raise ValueError(f"phase 只能是 zero 或 minimum: {phase!r}")
    out, rest = [], x
    for f in fs:
        lp = butter(2, f, "lowpass", fs=sr, output="sos")
        if phase == "zero":
            low = _filtfilt(lp, rest, sr, f)
            high = rest - low
        else:
            hp = butter(2, f, "highpass", fs=sr, output="sos")
            lp2, hp2 = np.vstack([lp, lp]), np.vstack([hp, hp])
            out = [_sosfilt(lp2, b) + _sosfilt(hp2, b) for b in out]  # 前面的段补这个分频点的全通
            low, high = _sosfilt(lp2, rest), _sosfilt(hp2, rest)
        out.append(low)
        rest = high
    out.append(rest)
    return out


def _band_or_full(x: np.ndarray, sr: int, lo: float, hi: float) -> np.ndarray:
    """取 lo–hi 这一段（零相位）。lo <= 0 = 不限下限，hi <= 0 或过高 = 不限上限。"""
    lo = 0.0 if lo <= 0 else float(lo)
    hi = 0.0 if hi <= 0 or hi >= 0.48 * sr else float(hi)
    if lo and lo >= 0.48 * sr:
        return np.zeros_like(x)
    if lo and hi:
        if hi <= lo:
            raise ValueError(f"频段上限要大于下限: {lo:g}–{hi:g} Hz")
        return split_bands(x, sr, [lo, hi])[1]
    if lo:
        return split_bands(x, sr, [lo])[1]
    if hi:
        return split_bands(x, sr, [hi])[0]
    return x


# ============================================================ util
@_fx("util", "固定增益", {"gain_db": Param(0.0, -96.0, 24.0, " dB", doc="增益，正数变大")})
def fx_gain(x, sr, ctx, *, gain_db):
    return x * db2lin(gain_db), {"gain_db": _r(gain_db)}


@_fx("util", "去直流", {
    "mode": Param("mean", choices=("mean", "hpf"), doc="mean = 每个声道减去自己的平均值；hpf = 零相位一阶高通，能去掉缓慢漂移的直流"),
    "freq_hz": Param(5.0, 1.0, 20.0, " Hz", doc="hpf 模式的截止频率（-6 dB 处）"),
})
def fx_dc_remove(x, sr, ctx, *, mode, freq_hz):
    from scipy.signal import butter

    before = np.max(np.abs(np.mean(x, axis=0)))
    if mode == "mean":
        y = x - np.mean(x, axis=0, keepdims=True)
    else:
        y = x - _filtfilt(butter(1, freq_hz, "lowpass", fs=sr, output="sos"), x, sr, freq_hz)
    return y, {"dc_before": _r(before, 7), "dc_after": _r(np.max(np.abs(np.mean(y, axis=0))), 7)}


@_fx("util", "淡入淡出", {
    "fade_in_ms": Param(5.0, 0.0, 60000.0, " ms", doc="淡入长度，0 = 不做"),
    "fade_out_ms": Param(20.0, 0.0, 60000.0, " ms", doc="淡出长度，0 = 不做"),
    "curve": Param("cosine", choices=("linear", "cosine"), doc="linear = 直线；cosine = 升余弦，两头平滑"),
})
def fx_fade(x, sr, ctx, *, fade_in_ms, fade_out_ms, curve):
    n = x.shape[0]
    a, b = min(n, _samples(sr, fade_in_ms)), min(n, _samples(sr, fade_out_ms))
    w = np.ones(n)
    for k, rev in ((a, False), (b, True)):
        if k <= 0:
            continue
        r = np.arange(k) / k
        if curve == "cosine":
            r = 0.5 - 0.5 * np.cos(np.pi * r)
        if rev:
            w[n - k :] *= r[::-1]
        else:
            w[:k] *= r
    return x * w[:, None], {"fade_in_samples": int(a), "fade_out_samples": int(b)}


@_fx("util", "翻转极性，可以只翻一个声道", {
    "channel": Param("both", choices=("both", "left", "right"), doc="翻哪个声道；单声道文件只认 both 和 left"),
})
def fx_polarity(x, sr, ctx, *, channel):
    sign = np.ones(x.shape[1])
    if channel == "both":
        sign[:] = -1.0
    elif channel == "left":
        sign[0] = -1.0
    elif x.shape[1] > 1:
        sign[1] = -1.0
    else:
        raise ValueError("单声道信号没有右声道可翻")
    return x * sign, {"flipped_channels": [int(i) for i in np.flatnonzero(sign < 0)]}


@_fx("util", "按积分响度（LUFS-I）补偿增益", {
    "target_lufs": Param(-18.0, -60.0, -5.0, " LUFS", doc="目标响度；to=reference 时不用"),
    "measured_lufs": Param(None, -70.0, 5.0, " LUFS", doc="已经量好的响度；不给就现量"),
    "to": Param("target", choices=("target", "reference"), doc="reference = 拉到和 ctx['reference']（同采样率的音频）一样响，用于等响度对比"),
    "max_boost_db": Param(12.0, 0.0, 40.0, " dB", doc="最多提多少"),
    "max_cut_db": Param(24.0, 0.0, 60.0, " dB", doc="最多压多少"),
    "peak_ceiling_db": Param(None, -24.0, 0.0, " dBTP", doc="给了就不让真峰值超过它（会因此达不到目标，info 里写明）"),
})
def fx_lufs_gain(x, sr, ctx, *, target_lufs, measured_lufs, to, max_boost_db, max_cut_db, peak_ceiling_db):
    if to == "reference":
        if ctx.get("reference") is None:
            raise ValueError("lufs_gain: to=reference 需要 ctx 里的 reference")
        target_lufs = _loudness(as2d(ctx["reference"]), sr)
    have = _loudness(x, sr) if measured_lufs is None else float(measured_lufs)
    if have is None or target_lufs is None:
        return x.copy(), {"gain_db": 0.0, "skipped": "短于 0.4 秒或低于 -70 LUFS，量不出响度，没有动"}
    want = target_lufs - have
    g = float(np.clip(want, -max_cut_db, max_boost_db))
    info = {"measured_lufs": _r(have, 2), "target_lufs": _r(target_lufs, 2)}
    if peak_ceiling_db is not None and np.any(x):
        room = peak_ceiling_db - true_peak_db(x, sr)
        if g > room:
            g, info["limited_by_peak"] = room, True
    info["gain_db"] = _r(g)
    if abs(g - want) > 1e-6:
        info["missed_by_db"] = _r(want - g)
    return x * db2lin(g), info


@_fx("util", "整体平移，用来补偿分轨之间的延迟；空出来的地方补零", {
    "shift_samples": Param(0.0, -192000.0, 192000.0, " 采样", doc="正数 = 往后移，负数 = 往前移；可以是小数"),
    "shift_ms": Param(0.0, -1000.0, 1000.0, " ms", doc="同上，按毫秒给；两个会相加"),
})
def fx_time_shift(x, sr, ctx, *, shift_samples, shift_ms):
    total = float(shift_samples) + float(shift_ms) * sr / 1000.0
    whole = math.floor(total + 1e-9)
    frac = total - whole
    if abs(frac) < 1e-6:
        frac = 0.0
    y, half = x, 0
    if frac > 0.0:
        from scipy.signal import oaconvolve

        half = 64
        k = np.arange(-half, half + 1) - frac
        h = np.sinc(k) * np.i0(9.0 * np.sqrt(np.maximum(0.0, 1.0 - (k / (half + 1)) ** 2))) / np.i0(9.0)
        y = oaconvolve(x, (h / np.sum(h))[:, None], mode="full", axes=0)  # 比输入长 2·half，第 half 个样本对应原来的第 0 个
    n = x.shape[0]
    out = np.zeros_like(x)
    lead = whole - half  # y 的第 0 个样本落在输出的哪一格
    a, b = max(0, lead), min(n, lead + y.shape[0])
    if b > a:
        out[a:b] = y[a - lead : b - lead]
    return out, {"shift_samples": _r(total, 4), "shift_ms": _r(total * 1000.0 / sr, 4)}


# ============================================================ eq
def _FREQ(default, doc="频率") -> Param:
    return Param(float(default), 10.0, 22000.0, " Hz", doc=doc)


_GAIN = Param(0.0, -18.0, 18.0, " dB", doc="增益；母带上超过 ±3 dB 说明该回混音去改")


def _pass_filter(kind, x, sr, freq_hz, slope_db_oct, phase):
    if freq_hz >= 0.49 * sr:
        if kind == "lpf":
            return x.copy(), {"skipped": "截止频率高于奈奎斯特，没有东西可切"}
        raise ValueError(f"高通的截止频率 {freq_hz:g} Hz 超过了采样率 {sr} 的一半")
    zero = phase == "zero"
    sos = pass_sos(kind, freq_hz, slope_db_oct, sr, zero)
    y = _filtfilt(sos, x, sr, freq_hz) if zero else _sosfilt(sos, x)
    e0, e1 = _rms(x), _rms(y)
    return y, {"at_cutoff_db": -6.02 if zero else -3.01, "level_change_db": _r(lin2db(e1) - lin2db(e0)) if e0 > 0 else 0.0}


_SLOPE = Param(12, choices=SLOPES, unit=" dB/oct", doc="斜率")
_PHASE = Param("minimum", choices=("minimum", "zero"), doc="minimum = 普通单向滤波，截止点 -3 dB；zero = 零相位，截止点 -6 dB，不动相位和峰形")


@_fx("eq", "高通（低切）", {"freq_hz": _FREQ(30, "截止频率"), "slope_db_oct": _SLOPE, "phase": _PHASE})
def fx_hpf(x, sr, ctx, *, freq_hz, slope_db_oct, phase):
    return _pass_filter("hpf", x, sr, freq_hz, slope_db_oct, phase)


@_fx("eq", "低通（高切）", {"freq_hz": _FREQ(18000, "截止频率"), "slope_db_oct": _SLOPE, "phase": _PHASE})
def fx_lpf(x, sr, ctx, *, freq_hz, slope_db_oct, phase):
    return _pass_filter("lpf", x, sr, freq_hz, slope_db_oct, phase)


def _run_eq(x, sr, bands):
    sos = eq_sos(bands, sr)
    return _sosfilt(sos, x), {"bands": len(normalize_bands(bands)), "largest_gain_db": _r(_eq_extreme(sos, sr), 2)}


def _eq_extreme(sos, sr) -> float:
    """20 Hz 到 0.45·sr 之间离 0 dB 最远的那一点（只看实际曲线，不看设定值）。"""
    f = np.geomspace(20.0, 0.45 * sr, 512)
    d = 20.0 * np.log10(np.maximum(sos_mag(sos, f, sr), 1e-6))
    return float(d[np.argmax(np.abs(d))])


@_fx("eq", "峰值（钟形）EQ", {"freq_hz": _FREQ(1000, "中心频率"), "gain_db": _GAIN, "q": Param(1.0, 0.1, 30.0, doc="越大越窄")})
def fx_peak(x, sr, ctx, *, freq_hz, gain_db, q):
    return _run_eq(x, sr, [{"type": "peak", "freq": freq_hz, "gain_db": gain_db, "q": q}])


_SHELF_Q = Param(0.7071, 0.1, 1.5, doc="0.7071 是不过冲的最陡一档；越小越缓")


@_fx("eq", "低搁架", {"freq_hz": _FREQ(120, "增益走到一半的频率"), "gain_db": _GAIN, "q": _SHELF_Q})
def fx_low_shelf(x, sr, ctx, *, freq_hz, gain_db, q):
    return _run_eq(x, sr, [{"type": "low_shelf", "freq": freq_hz, "gain_db": gain_db, "q": q}])


@_fx("eq", "高搁架", {"freq_hz": _FREQ(9000, "增益走到一半的频率"), "gain_db": _GAIN, "q": _SHELF_Q})
def fx_high_shelf(x, sr, ctx, *, freq_hz, gain_db, q):
    return _run_eq(x, sr, [{"type": "high_shelf", "freq": freq_hz, "gain_db": gain_db, "q": q}])


@_fx("eq", "陷波，切一个窄频率；可以连它的整数倍一起切（交流哼声）", {
    "freq_hz": _FREQ(50, "要切的频率"),
    "q": Param(20.0, 1.0, 40.0, doc="-3 dB 宽度 = 频率 / q"),
    "harmonics": Param(1, 1, 20, " 个", doc="连同整数倍一共切几个；1 = 只切自己"),
})
def fx_notch(x, sr, ctx, *, freq_hz, q, harmonics):
    fs = [freq_hz * k for k in range(1, harmonics + 1) if freq_hz * k < 0.49 * sr]
    y, _ = _run_eq(x, sr, [{"type": "notch", "freq": f, "q": q} for f in fs])
    return y, {"notched_hz": [_r(f, 2) for f in fs]}


@_fx("eq", "倾斜 EQ：绕支点一头抬一头压", {
    "pivot_hz": _FREQ(650, "支点，这里不变"),
    "gain_db": Param(0.0, -12.0, 12.0, " dB", doc="两端之差；正数更亮（高端 +一半，低端 -一半）"),
})
def fx_tilt(x, sr, ctx, *, pivot_hz, gain_db):
    return _run_eq(x, sr, [{"type": "tilt", "freq": pivot_hz, "gain_db": gain_db}])


_BANDS = Param([], doc="列表 [{type, freq, gain_db, q, slope}]；type: " + " / ".join(EQ_TYPES) + "，不写按 peak；slope 只给 hpf / lpf 用")


@_fx("eq", "多段 EQ（最小相位，串联）", {"bands": _BANDS})
def fx_eq(x, sr, ctx, *, bands):
    return _run_eq(x, sr, bands)


def _design_error_db(h: np.ndarray, mag_of, sr: int) -> float:
    """FIR 的实际幅频和目标在 40 Hz 到 18 kHz 之间最多差多少 dB。目标低于 -30 dB 的地方（切掉的部分）不比。"""
    f = np.geomspace(40.0, min(18000.0, 0.45 * sr), 256)
    want, got = mag_of(f), np.abs(fir_mag(h, f, sr))
    use = want > 0.03
    return float(np.max(np.abs(lin2db(got[use]) - lin2db(want[use])))) if np.any(use) else 0.0


def _fit_fir(mag_of, sr: int, taps: int = 0, tol_db: float = 0.05) -> tuple[np.ndarray, float]:
    """按幅频函数 mag_of(f) 设计对称 FIR，返回 (系数, 设计误差 dB)。taps=0 时从 4095 起翻倍，直到误差不超过 tol_db 或到 65535。"""
    sizes = [int(taps) | 1] if taps else [4095, 8191, 16383, 32767, 65535]
    for size in sizes:
        nfft = 1 << int(math.ceil(math.log2(size * 4)))
        h = _mag_to_fir(mag_of(np.fft.rfftfreq(nfft, 1.0 / sr)), size)
        err = _design_error_db(h, mag_of, sr)
        if err <= tol_db:
            break
    return h, err


def linear_phase_fir(sos, sr: int, taps: int = 0) -> np.ndarray:
    """把一组 IIR 的幅频做成对称 FIR（频率采样后加 Kaiser 窗），中心在 len//2。taps=0 自动选长度。"""
    return _fit_fir(lambda f: sos_mag(sos, f, sr), sr, taps)[0]


def _mag_to_fir(mag: np.ndarray, taps: int) -> np.ndarray:
    """rfft 网格上的幅度（零相位）-> 对称 FIR。"""
    taps = int(taps) | 1
    h = np.fft.irfft(mag)
    half = taps // 2
    return np.concatenate([h[-half:], h[: half + 1]]) * np.kaiser(taps, 8.0)


def fir_mag(h: np.ndarray, freqs, sr: int) -> np.ndarray:
    """对称 FIR 在这些频率上的（带符号的）零相位响应。"""
    half = h.shape[0] // 2
    w = 2.0 * np.pi * np.asarray(freqs, dtype=np.float64) / sr
    return h[half] + 2.0 * np.cos(np.outer(w, np.arange(1, half + 1))) @ h[half + 1 :]


def _apply_fir(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    from scipy.signal import oaconvolve

    half = h.shape[0] // 2
    return oaconvolve(x, h[:, None], mode="full", axes=0)[half : half + x.shape[0]]


_TAPS = Param(0, 0, 65535, " 个", doc="FIR 抽头数，越多低频越准、预振铃越长；0 = 自动，加到幅频误差不超过 0.05 dB 为止")


@_fx("eq", "线性相位多段 EQ（FIR，延迟已补偿）；不转相位，但瞬态前面会有很小的预振铃", {"bands": _BANDS, "taps": _TAPS})
def fx_linear_phase_eq(x, sr, ctx, *, bands, taps):
    if not normalize_bands(bands):
        return x.copy(), {"bands": 0}
    sos = eq_sos(bands, sr)
    h, err = _fit_fir(lambda f: sos_mag(sos, f, sr), sr, taps)
    return _apply_fir(x, h), {"bands": len(normalize_bands(bands)), "taps": int(h.shape[0]), "largest_gain_db": _r(_eq_extreme(sos, sr), 2),
                              "design_error_db": _r(err)}


# ------------------------------------------------------------ 长期平均谱和匹配
def ltas(x, sr: int, nfft: int = 8192, gate_db: float = -20.0) -> tuple[np.ndarray, np.ndarray, int]:
    """长期平均功率谱密度（汉宁窗、50% 重叠、各声道平均）。只统计能量不低于平均值 gate_db 的帧，安静的地方不算进来。

    返回 (频率 Hz, 功率谱密度, 用了多少帧)。全静音时功率是 0、帧数是 0。"""
    x = as2d(x)
    n = x.shape[0]
    if n < nfft:
        x = np.vstack([x, np.zeros((nfft - n, x.shape[1]))])
        n = nfft
    hop = nfft // 2
    win = np.hanning(nfft + 1)[:-1]
    count = (n - nfft) // hop + 1
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    spec = np.zeros((count, f.size), dtype=np.float32)
    for c in range(x.shape[1]):
        frames = np.lib.stride_tricks.sliding_window_view(x[:, c], nfft)[::hop]
        for s in range(0, count, 256):
            spec[s : s + 256] += (np.abs(np.fft.rfft(frames[s : s + 256] * win, axis=1)) ** 2).astype(np.float32)
    e = spec.sum(axis=1, dtype=np.float64)
    if not np.any(e > 0):
        return f, np.zeros(f.size), 0
    use = e >= np.mean(e[e > 0]) * 10.0 ** (gate_db / 10.0)
    return f, spec[use].mean(axis=0, dtype=np.float64) * 2.0 / (sr * np.sum(win**2) * x.shape[1]), int(np.count_nonzero(use))


def octave_smooth(f: np.ndarray, p: np.ndarray, grid: np.ndarray, octaves: float) -> np.ndarray:
    """功率谱在 grid 各点附近 ±octaves/2 倍频程里的平均密度（先积分再相除，低频频点稀疏时也不跳）。"""
    df = f[1] - f[0]
    edges = np.concatenate([[0.0], f + df / 2])
    cum = np.concatenate([[0.0], np.cumsum(p) * df])
    r = 2.0 ** (max(octaves, 1e-3) / 2.0)
    lo, hi = grid / r, np.minimum(grid * r, edges[-1])
    return (np.interp(hi, edges, cum) - np.interp(lo, edges, cum)) / np.maximum(hi - lo, 1e-9)


def _curve_points(curve, basis: str) -> tuple[np.ndarray, np.ndarray]:
    """目标曲线 -> (频率, 功率谱密度 dB)。收 [[Hz, dB], …] 或 {freq_hz: […], db: […], basis: …}。"""
    if isinstance(curve, dict):
        basis = curve.get("basis", basis)
        f, d = curve.get("freq_hz"), curve.get("db")
        if f is None or d is None:
            raise ValueError("目标曲线要有 freq_hz 和 db 两列")
    else:
        arr = np.asarray(curve, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != 2:
            raise ValueError("目标曲线要写成 [[Hz, dB], …]")
        f, d = arr[:, 0], arr[:, 1]
    f, d = np.asarray(f, dtype=np.float64), np.asarray(d, dtype=np.float64)
    if f.shape != d.shape or f.size < 2 or np.any(f <= 0) or not (np.all(np.isfinite(f)) and np.all(np.isfinite(d))):
        raise ValueError("目标曲线至少两个点，频率要大于 0，数值要有限")
    if basis not in ("psd", "octave_band"):
        raise ValueError(f"目标曲线的 basis 只能是 psd 或 octave_band: {basis!r}")
    i = np.argsort(f)
    f, d = f[i], d[i]
    return f, d - 10.0 * np.log10(f) if basis == "octave_band" else d


def match_curve(x, sr: int, target_f: np.ndarray, target_db: np.ndarray, *, strength: float, max_boost_db: float, max_cut_db: float,
                smooth_oct: float, freq_lo_hz: float, freq_hi_hz: float) -> tuple[np.ndarray, np.ndarray] | None:
    """算出把 x 的长期平均谱往目标拉的 EQ 曲线：(频率网格, dB)。整体电平差先扣掉，只改形状。全静音返回 None。"""
    from scipy.ndimage import uniform_filter1d

    f, p, used = ltas(x, sr)
    if used == 0:
        return None
    grid = np.geomspace(20.0, 0.49 * sr, 480)
    step = math.log2(grid[1] / grid[0])
    have = 10.0 * np.log10(np.maximum(octave_smooth(f, p, grid, smooth_oct), 1e-20))
    want = np.interp(np.log(grid), np.log(target_f), target_db)
    lo = max(freq_lo_hz, float(target_f[0]), 20.0)
    hi = min(freq_hi_hz, float(target_f[-1]), 0.45 * sr)
    if hi <= lo * 1.5:
        raise ValueError(f"能比较的频率范围太窄: {lo:g}–{hi:g} Hz")
    inside = (grid >= lo) & (grid <= hi)
    diff = want - have
    ref = inside & (grid >= 100.0) & (grid <= 8000.0)
    diff = diff - np.mean(diff[ref if np.any(ref) else inside])
    # 范围以外沿用边上的值，再在半个倍频程里退到 0
    diff = np.interp(np.log(grid), np.log(grid[inside]), diff[inside])
    fade = np.clip(1.0 - 2.0 * np.maximum(np.log2(lo / grid), np.log2(grid / hi)), 0.0, 1.0)
    curve = np.clip(diff, -max_cut_db, max_boost_db) * fade
    curve = uniform_filter1d(curve, size=max(1, int(round(smooth_oct / 2 / step))) | 1, mode="nearest")
    return grid, np.clip(curve * strength, -max_cut_db, max_boost_db)


@_fx("eq", "匹配 EQ：把长期平均谱往目标曲线或参考曲拉，线性相位", {
    "curve": Param(None, doc="目标曲线 [[Hz, dB], …] 或 {freq_hz, db, basis}；不给就用 ctx['ref_spectrum']，再没有就量 ctx['reference']（音频）"),
    "basis": Param("psd", choices=("psd", "octave_band"), doc="目标曲线的单位：psd = 功率谱密度（粉噪每倍频程 -3 dB）；octave_band = 等比频带的能量（粉噪是平的）"),
    "strength": Param(0.5, 0.0, 1.0, doc="只走这个比例；1 = 完全照目标"),
    "max_boost_db": Param(3.0, 0.0, 12.0, " dB", doc="任何频率最多提多少"),
    "max_cut_db": Param(4.0, 0.0, 12.0, " dB", doc="任何频率最多压多少"),
    "smooth_oct": Param(0.5, 0.1, 2.0, " 倍频程", doc="平滑宽度；越宽越只改大轮廓"),
    "freq_lo_hz": Param(40.0, 20.0, 1000.0, " Hz", doc="只改这个频率以上"),
    "freq_hi_hz": Param(14000.0, 1000.0, 22000.0, " Hz", doc="只改这个频率以下"),
    "taps": _TAPS,
})
def fx_match_eq(x, sr, ctx, *, curve, basis, strength, max_boost_db, max_cut_db, smooth_oct, freq_lo_hz, freq_hi_hz, taps):
    if curve is None:
        curve = ctx.get("ref_spectrum")
    if curve is not None:
        tf, td = _curve_points(curve, basis)
        source = "curve"
    elif ctx.get("reference") is not None:
        rsr = int(ctx.get("reference_sr") or sr)
        f, p, used = ltas(ctx["reference"], rsr)
        if used == 0:
            raise ValueError("参考音频是静音")
        tf = np.geomspace(20.0, 0.49 * rsr, 480)
        td = 10.0 * np.log10(np.maximum(octave_smooth(f, p, tf, smooth_oct), 1e-20))
        source = "reference"
    else:
        raise ValueError("match_eq 要给 curve，或者 ctx 里有 ref_spectrum / reference")
    got = match_curve(x, sr, tf, td, strength=strength, max_boost_db=max_boost_db, max_cut_db=max_cut_db, smooth_oct=smooth_oct,
                      freq_lo_hz=freq_lo_hz, freq_hi_hz=freq_hi_hz)
    if got is None:
        return x.copy(), {"skipped": "全静音，没有谱可比", "source": source}
    grid, eq = got
    pts = np.unique(np.searchsorted(grid, 1000.0 * 2.0 ** (np.arange(-17, 14) / 3.0)).clip(0, grid.size - 1))
    info = {"source": source, "max_boost_db": _r(max(0.0, eq.max()), 2), "max_cut_db": _r(max(0.0, -eq.min()), 2),
            "curve": [[_r(grid[i], 1), _r(eq[i], 2)] for i in pts]}
    if not np.any(np.abs(eq) > 1e-9):
        return x.copy(), info
    h, info["design_error_db"] = _fit_fir(lambda f: np.power(10.0, np.interp(np.log(np.maximum(f, 1e-3)), np.log(grid), eq) / 20.0), sr, taps)
    info["design_error_db"], info["taps"] = _r(info["design_error_db"]), int(h.shape[0])
    return _apply_fir(x, h), info


# ============================================================ 动态：公共部分
def gain_reduction_curve(level_db, threshold_db: float, ratio: float, knee_db: float) -> np.ndarray:
    """压缩的静态曲线：输入电平（dB）-> 衰减量（dB，>= 0）。软拐点是二次曲线，在拐点两端和直线段相切。"""
    slope = 1.0 - 1.0 / max(float(ratio), 1.0)
    over = np.asarray(level_db, dtype=np.float64) - threshold_db
    w = float(knee_db)
    if w <= 0.0:
        return slope * np.maximum(over, 0.0)
    k = np.clip(over + w / 2.0, 0.0, w)
    return slope * (k * k / (2.0 * w) + np.maximum(over - w / 2.0, 0.0))


def smooth_gr(c: np.ndarray, sr: int, attack_ms: float, release_ms: float, start: float = 0.0) -> np.ndarray:
    """解耦的起音和释放（Giannoulis 等 2012）：先按指数释放跟峰，再过一阶起音。时间常数都是走完 63.2% 的时间；
    释放段同时受起音平滑影响，所以实际释放略长于标称值。"""
    return _onepole(_decay_max(c, _coef(sr, release_ms)), _coef(sr, attack_ms), start)


def _finish_dyn(x, y, sr, info, makeup_db, auto_makeup, mix):
    """补偿增益和干湿混合。自动补偿按处理前后的响度算，加在湿声上。"""
    g = float(makeup_db)
    if auto_makeup:
        g += _match_gain_db(x, y, sr)
    y = y * db2lin(g)
    info["makeup_db"] = _r(g, 2)
    if mix < 1.0:
        y = mix * y + (1.0 - mix) * x
        info["mix"] = _r(mix)
    return y, info


_KEY = Param("self", choices=("self", "sidechain"), doc="用谁来检波：self = 自己；sidechain = ctx['sidechain']")
_MAKEUP = Param(0.0, -24.0, 24.0, " dB", doc="手动补偿增益")
_AUTO = Param(False, doc="按处理前后的响度自动补回")
_MIX = Param(1.0, 0.0, 1.0, doc="湿声比例；小于 1 就是并联压缩")


def _LOOK(default) -> Param:
    return Param(float(default), 0.0, 20.0, " ms", doc="前视：增益提前这么久开始动")


# ============================================================ 动态：适配器
@_fx("dyn", "压缩器：峰值或 RMS 检波、软拐点、前视、侧链高通、外部侧链、并联；声道联动", {
    "threshold_db": Param(-18.0, -60.0, 0.0, " dBFS", doc="从这个电平开始压"),
    "ratio": Param(2.0, 1.0, 100.0, doc="压缩比，2 = 超出 2 dB 只留 1 dB"),
    "knee_db": Param(6.0, 0.0, 24.0, " dB", doc="软拐点宽度，0 = 硬拐点"),
    "attack_ms": Param(10.0, 0.0, 300.0, " ms", doc="走完 63% 衰减的时间"),
    "release_ms": Param(120.0, 1.0, 5000.0, " ms", doc="衰减放掉 63% 的时间"),
    "detector": Param("peak", choices=("peak", "rms"), doc="峰值检波反应快；RMS 更接近听到的响度"),
    "rms_ms": Param(20.0, 1.0, 300.0, " ms", doc="RMS 窗长（只在 detector=rms 时用）"),
    "hold_ms": Param(8.0, 0.0, 100.0, " ms", doc="峰值检波的保持时间；盖住半个周期就不会跟着波形抖（8 ms 对应 62 Hz 以上）"),
    "lookahead_ms": _LOOK(0),
    "sc_hpf_hz": Param(0.0, 0.0, 1000.0, " Hz", doc="只对检波信号做的 12 dB/oct 高通，免得低频带着整体抽动；0 = 不做"),
    "key": _KEY,
    "range_db": Param(24.0, 0.0, 60.0, " dB", doc="最多压多少"),
    "makeup_db": _MAKEUP,
    "auto_makeup": _AUTO,
    "mix": _MIX,
})
def fx_compressor(x, sr, ctx, *, threshold_db, ratio, knee_db, attack_ms, release_ms, detector, rms_ms, hold_ms, lookahead_ms, sc_hpf_hz, key,
                  range_db, makeup_db, auto_makeup, mix):
    k = _key_signal(ctx, x, key)
    if sc_hpf_hz > 0:
        k = _sosfilt(pass_sos("hpf", sc_hpf_hz, 12, sr), k)
    level = _level_db(k, sr, detector, rms_ms, hold_ms)
    c = np.minimum(gain_reduction_curve(level, threshold_db, ratio, knee_db), range_db)
    s = _advance(smooth_gr(c, sr, attack_ms, release_ms), _samples(sr, lookahead_ms))
    return _finish_dyn(x, _apply_gain_db(x, -s), sr, _gr_info(s, level), makeup_db, auto_makeup, mix)


@_fx("dyn", "门 / 向下扩展：低于阈值的地方压低，不切成数字静音", {
    "threshold_db": Param(-45.0, -90.0, 0.0, " dBFS", doc="低于它开始压低"),
    "ratio": Param(2.0, 1.0, 50.0, doc="扩展比，2 = 每低 1 dB 再多低 1 dB；10 以上接近门"),
    "range_db": Param(12.0, 0.0, 90.0, " dB", doc="最多压低多少"),
    "knee_db": Param(6.0, 0.0, 24.0, " dB", doc="软拐点宽度"),
    "attack_ms": Param(1.0, 0.0, 100.0, " ms", doc="打开的快慢"),
    "hold_ms": Param(50.0, 0.0, 1000.0, " ms", doc="电平掉下去以后先等这么久"),
    "release_ms": Param(120.0, 1.0, 5000.0, " ms", doc="关上的快慢"),
    "lookahead_ms": _LOOK(2),
    "sc_hpf_hz": Param(0.0, 0.0, 1000.0, " Hz", doc="只对检波信号做的高通；0 = 不做"),
    "key": _KEY,
})
def fx_gate_expander(x, sr, ctx, *, threshold_db, ratio, range_db, knee_db, attack_ms, hold_ms, release_ms, lookahead_ms, sc_hpf_hz, key):
    k = _key_signal(ctx, x, key)
    if sc_hpf_hz > 0:
        k = _sosfilt(pass_sos("hpf", sc_hpf_hz, 12, sr), k)
    level = _level_db(k, sr, "peak", hold_ms=max(hold_ms, 1.0))
    # 向下扩展就是把“低于阈值多少”当成超出量；平滑在“开度”上做：打开快、关上慢
    under = gain_reduction_curve(-level, -threshold_db, 1e9, knee_db) * (ratio - 1.0)
    opening = range_db - np.minimum(under, range_db)
    s = range_db - _advance(smooth_gr(opening, sr, attack_ms, release_ms, start=float(opening[0])), _samples(sr, lookahead_ms))
    s = np.maximum(s, 0.0)
    return _apply_gain_db(x, -s), {"max_atten_db": _r(np.max(s)), "attenuated_time_pct": _r(100.0 * np.mean(s > 0.5), 1),
                                   "closed_time_pct": _r(100.0 * np.mean(s > 0.9 * range_db), 1) if range_db > 0 else 0.0}


_MB_KEYS = {"threshold_db": (-80.0, 0.0), "ratio": (1.0, 100.0), "attack_ms": (0.0, 300.0), "release_ms": (1.0, 5000.0),
            "knee_db": (0.0, 24.0), "range_db": (0.0, 60.0), "makeup_db": (-12.0, 12.0)}


@_fx("dyn", "多段压缩：LR4 零相位分频，各段单独压，再加回来", {
    "crossovers_hz": Param([200.0, 5000.0], doc="分频点，递增，1 到 5 个"),
    "threshold_db": Param(-24.0, -80.0, 0.0, " dBFS", doc="各段共用的阈值（段内电平）"),
    "ratio": Param(1.5, 1.0, 20.0, doc="各段共用的压缩比；1 = 不压"),
    "knee_db": Param(6.0, 0.0, 24.0, " dB", doc="软拐点宽度"),
    "attack_ms": Param(20.0, 0.0, 300.0, " ms", doc="起音"),
    "release_ms": Param(150.0, 1.0, 5000.0, " ms", doc="释放"),
    "range_db": Param(6.0, 0.0, 40.0, " dB", doc="每段最多压多少"),
    "bands": Param([], doc="按段覆盖上面的值：[{threshold_db, ratio, attack_ms, release_ms, knee_db, range_db, makeup_db}, …]，从低段到高段，可以只写前几段，不改的段写 {}"),
    "rms_ms": Param(10.0, 1.0, 100.0, " ms", doc="RMS 检波窗长"),
    "auto_makeup": _AUTO,
    "mix": _MIX,
})
def fx_multiband_comp(x, sr, ctx, *, crossovers_hz, threshold_db, ratio, knee_db, attack_ms, release_ms, range_db, bands, rms_ms, auto_makeup, mix):
    fs = np.atleast_1d(np.asarray(crossovers_hz, dtype=np.float64))
    if not 1 <= fs.size <= 5:
        raise ValueError("分频点要 1 到 5 个")
    if not isinstance(bands, (list, tuple)) or len(bands) > fs.size + 1:
        raise ValueError(f"bands 要是列表，最多 {fs.size + 1} 段")
    base = {"threshold_db": threshold_db, "ratio": ratio, "attack_ms": attack_ms, "release_ms": release_ms, "knee_db": knee_db,
            "range_db": range_db, "makeup_db": 0.0}
    y = np.zeros_like(x)
    rows = []
    edges = [0.0, *fs.tolist(), sr / 2.0]
    for i, band in enumerate(split_bands(x, sr, fs)):
        p = dict(base)
        over = bands[i] if i < len(bands) and bands[i] is not None else {}
        if not isinstance(over, dict) or set(over) - set(_MB_KEYS):
            raise ValueError(f"bands 第 {i + 1} 段只能写 {sorted(_MB_KEYS)}")
        for k, v in over.items():
            lo, hi = _MB_KEYS[k]
            if isinstance(v, (str, bool)) or v is None or not lo <= float(v) <= hi:
                raise ValueError(f"bands 第 {i + 1} 段的 {k} 要在 {lo:g} 到 {hi:g} 之间: {v!r}")
            p[k] = float(v)
        level = _level_db(band, sr, "rms", rms_ms)
        c = np.minimum(gain_reduction_curve(level, p["threshold_db"], p["ratio"], p["knee_db"]), p["range_db"])
        s = smooth_gr(c, sr, p["attack_ms"], p["release_ms"])
        y += _apply_gain_db(band, p["makeup_db"] - s)
        rows.append({"band_hz": [_r(edges[i], 1), _r(edges[i + 1], 1)], **_gr_info(s, level), "makeup_db": _r(p["makeup_db"], 2)})
    return _finish_dyn(x, y, sr, {"bands": rows, "max_gr_db": max(b["max_gr_db"] for b in rows)}, 0.0, auto_makeup, mix)


@_fx("eq", "动态 EQ：某个频段超过（或低于）阈值时才压或提", {
    "freq_hz": _FREQ(3000, "中心频率；搁架是转折频率"),
    "q": Param(1.0, 0.2, 12.0, doc="钟形的宽度：半幅宽度 = 频率 / q；搁架不用"),
    "shape": Param("bell", choices=("bell", "low_shelf", "high_shelf"), doc="作用的形状"),
    "mode": Param("cut_above", choices=("cut_above", "boost_above", "boost_below", "cut_below"),
                  doc="cut_above = 超过阈值就压；boost_above = 超过就提；boost_below = 太弱就提；cut_below = 太弱就再压"),
    "threshold_db": Param(-30.0, -80.0, 24.0, " dB", doc="这一频段的 RMS 电平阈值；relative 时是和全频段电平之差"),
    "threshold_mode": Param("absolute", choices=("absolute", "relative"), doc="absolute = dBFS；relative = 频段电平减全频段电平，和整体音量无关"),
    "ratio": Param(2.0, 1.0, 20.0, doc="比；越大越快碰到 range_db"),
    "range_db": Param(4.0, 0.0, 18.0, " dB", doc="最多改多少"),
    "knee_db": Param(4.0, 0.0, 24.0, " dB", doc="软拐点宽度"),
    "attack_ms": Param(5.0, 0.0, 300.0, " ms", doc="电平升高时反应的快慢"),
    "release_ms": Param(80.0, 1.0, 5000.0, " ms", doc="电平降低时恢复的快慢"),
    "lookahead_ms": _LOOK(2),
    "rms_ms": Param(8.0, 1.0, 100.0, " ms", doc="检波窗长"),
    "floor_db": Param(-60.0, -100.0, -20.0, " dBFS", doc="boost_below 和 relative 用：频段电平低于它就不动，不去抬底噪"),
    "key": _KEY,
})
def fx_dynamic_eq(x, sr, ctx, *, freq_hz, q, shape, mode, threshold_db, threshold_mode, ratio, range_db, knee_db, attack_ms, release_ms,
                  lookahead_ms, rms_ms, floor_db, key):
    from scipy.signal import butter

    if freq_hz >= 0.49 * sr:
        raise ValueError(f"频率 {freq_hz:g} Hz 太接近采样率 {sr} 的一半")
    if shape == "bell":
        sos = biquad_sos("bandpass", freq_hz, sr, q=q)
    else:
        sos = butter(2, freq_hz, "lowpass" if shape == "low_shelf" else "highpass", fs=sr, output="sos")
    band = _filtfilt(sos, x, sr, freq_hz / max(q, 1.0) if shape == "bell" else freq_hz)
    k = _key_signal(ctx, x, key)
    kband = band if key == "self" else _filtfilt(sos, k, sr, freq_hz)
    level = _level_db(kband, sr, "rms", rms_ms, align="center")
    det = level - _level_db(k, sr, "rms", max(rms_ms, 20.0), align="center") if threshold_mode == "relative" else level
    if mode in ("cut_above", "boost_above"):
        amount = np.minimum(gain_reduction_curve(det, threshold_db, ratio, knee_db), range_db)
        if threshold_mode == "relative":
            amount = np.where(level > floor_db, amount, 0.0)
        s = smooth_gr(amount, sr, attack_ms, release_ms)
    else:
        slope_ratio = 1e9 if mode == "cut_below" else ratio
        amount = gain_reduction_curve(-det, -threshold_db, slope_ratio, knee_db)
        if mode == "cut_below":
            amount = amount * (ratio - 1.0)
        else:
            amount = np.minimum(amount, np.maximum(level - floor_db, 0.0))
        rest = range_db - np.minimum(amount, range_db)
        s = np.maximum(range_db - smooth_gr(rest, sr, attack_ms, release_ms, start=float(rest[0])), 0.0)
    s = _advance(s, _samples(sr, lookahead_ms))
    sign = -1.0 if mode.startswith("cut") else 1.0
    y = x + band * (np.power(10.0, sign * s / 20.0) - 1.0)[:, None]
    act = level > -60.0
    return y, {"direction": "cut" if sign < 0 else "boost", "max_change_db": _r(np.max(s)), "avg_change_db": _r(np.mean(s[act])) if np.any(act) else 0.0,
               "active_time_pct": _r(100.0 * np.mean(s > 0.5), 1), "band_level_p95_db": _r(np.percentile(level[:: max(1, level.size // 200000)], 95), 2)}


@_fx("dyn", "去齿音：只在齿音出现时压高频段；用“高频段比 1–4 kHz 高多少”判断，和整体音量无关", {
    "freq_lo": Param(5500.0, 3000.0, 11000.0, " Hz", doc="齿音频段下限，也是被压的频段下限；男声偏低、女声偏高"),
    "freq_hi": Param(10500.0, 5000.0, 18000.0, " Hz", doc="判断齿音用的频段上限（被压的是 freq_lo 以上全部）"),
    "threshold_db": Param(-2.0, -60.0, 24.0, " dB", doc="高频段比 1–4 kHz 高出多少开始压；absolute 时是高频段的 dBFS，常用 −45 到 −25"),
    "threshold_mode": Param("relative", choices=("relative", "absolute"), doc="relative = 和 1–4 kHz 比；absolute = 看高频段自己的电平"),
    "ratio": Param(4.0, 1.0, 20.0, doc="超出部分压掉的比例"),
    "max_reduction_db": Param(6.0, 0.0, 18.0, " dB", doc="最多压多少；压过头会咬字发虚"),
    "knee_db": Param(3.0, 0.0, 12.0, " dB", doc="软拐点宽度"),
    "attack_ms": Param(1.0, 0.0, 20.0, " ms", doc="起音"),
    "release_ms": Param(50.0, 5.0, 500.0, " ms", doc="释放"),
    "lookahead_ms": _LOOK(2),
    "floor_db": Param(-50.0, -90.0, -10.0, " dBFS", doc="高频段低于这个电平就不管，免得在静音和底噪里乱动"),
    "mode": Param("split", choices=("split", "wide"), doc="split = 只压 freq_lo 以上；wide = 齿音出现时整条一起压低"),
})
def fx_deesser(x, sr, ctx, *, freq_lo, freq_hi, threshold_db, threshold_mode, ratio, max_reduction_db, knee_db, attack_ms, release_ms, lookahead_ms,
               floor_db, mode):
    from scipy.signal import butter

    if freq_lo >= 0.45 * sr:
        return x.copy(), {"skipped": "采样率太低，没有这个频段", "max_gr_db": 0.0, "avg_gr_db": 0.0, "events": 0}
    if freq_hi <= freq_lo:
        raise ValueError(f"freq_hi 要大于 freq_lo: {freq_lo:g}–{freq_hi:g}")
    # 36 dB/oct ×2（零相位六阶）：比 LR4 陡，齿音刚过 freq_lo 时压下去的量也接近设定值；两段相加仍等于输入
    low = _filtfilt(butter(6, freq_lo, "lowpass", fs=sr, output="sos"), x, sr, freq_lo)
    high = x - low
    det = high if freq_hi >= 0.48 * sr else split_bands(high, sr, [freq_hi])[0]
    e_hi = _level_db(det, sr, "rms", 5.0, align="center")
    over = e_hi
    if threshold_mode == "relative":
        over = e_hi - _level_db(_band_or_full(low, sr, 1000.0, min(4000.0, freq_lo)), sr, "rms", 5.0, align="center")
    c = np.minimum(gain_reduction_curve(over, threshold_db, ratio, knee_db), max_reduction_db)
    # 刚过下限的 6 dB 里逐渐放开，不在下限处突然开关
    c = c * np.clip((e_hi - floor_db) / 6.0, 0.0, 1.0)
    s = _advance(smooth_gr(c, sr, attack_ms, release_ms), _samples(sr, lookahead_ms))
    s = np.where(s < 1e-4, 0.0, s)
    if mode == "wide":
        y = _apply_gain_db(x, -s)
    else:
        y = x + high * (np.power(10.0, -s / 20.0) - 1.0)[:, None]
    on = s > 0.5
    starts, ends = _runs(on)
    voiced = _level_db(x, sr, "rms", 5.0, align="center") > -60.0
    return y, {"max_gr_db": _r(np.max(s)), "avg_gr_db": _r(np.mean(s[on])) if np.any(on) else 0.0, "events": int(starts.size),
               "active_s": _r(np.sum(ends - starts) / sr, 2), "active_time_pct": _r(100.0 * np.count_nonzero(on & voiced) / max(1, np.count_nonzero(voiced)), 1)}


@_fx("dyn", "瞬态整形：起音和延音分开加减，和绝对电平无关", {
    "attack_db": Param(0.0, -18.0, 18.0, " dB", doc="起音部分最多加（减）多少"),
    "sustain_db": Param(0.0, -18.0, 18.0, " dB", doc="衰减尾巴最多加（减）多少；稳定的长音不动"),
    "attack_ms": Param(20.0, 2.0, 100.0, " ms", doc="起音段的长度：起音增益在这段时间里退掉"),
    "sustain_ms": Param(250.0, 50.0, 2000.0, " ms", doc="参照的衰减时间：比它衰减得快的才算尾巴"),
    "floor_db": Param(-60.0, -90.0, -20.0, " dBFS", doc="低于这个电平逐渐不动，不去抬底噪"),
})
def fx_transient_shaper(x, sr, ctx, *, attack_db, sustain_db, attack_ms, sustain_ms, floor_db):
    # 差分包络：快慢两条包络之差就是“正在起音”或“正在衰减”的程度，差 6 dB（起音）或 12 dB（尾巴）算满量
    p = _window_max(np.max(np.abs(x), axis=1), _samples(sr, 12.0), 0)
    eps = db2lin(floor_db)
    fast = _decay_max(p, _coef(sr, 60.0))
    slow = _onepole(fast, _coef(sr, attack_ms))
    w_att = np.clip(20.0 * np.log10((fast + eps) / (slow + eps)) / 6.0, 0.0, 1.0)
    tail_fast, tail_slow = _decay_max(p, _coef(sr, 15.0)), _decay_max(p, _coef(sr, sustain_ms))
    w_sus = np.clip(20.0 * np.log10((tail_slow + eps) / (tail_fast + eps)) / 12.0, 0.0, 1.0)
    w_sus = w_sus * np.clip(20.0 * np.log10(np.maximum(tail_fast, 1e-9) / eps) / 6.0 + 1.0, 0.0, 1.0)  # 尾巴掉到下限以下时收手
    g = _edge_mean(attack_db * w_att + sustain_db * w_sus, _samples(sr, 1.0))
    y = _apply_gain_db(x, g)
    hits, _ = _runs(w_att > 0.5)
    return y, {"max_gain_db": _r(np.max(g)), "min_gain_db": _r(np.min(g)), "onsets": int(hits.size),
               "peak_change_db": _r(lin2db(np.max(np.abs(y))) - lin2db(np.max(np.abs(x)))) if np.any(x) else 0.0}


def _edge_mean(v: np.ndarray, w: int) -> np.ndarray:
    """居中的滑动平均，两头用边上的值延长（控制曲线用，边上不会塌到 0）。"""
    from scipy.ndimage import uniform_filter1d

    w = max(1, int(w)) | 1
    return uniform_filter1d(v, size=w, mode="nearest") if w > 1 else v


# ------------------------------------------------------------ 人声骑行
RIDE_HOP_S = 0.01


def _lipschitz(v: np.ndarray, step: float) -> np.ndarray:
    """相邻两点之差不超过 step 的曲线：取“从下面贴着”和“从上面贴着”两条极限曲线的平均。"""
    i = np.arange(v.size) * step
    lower = np.minimum(np.minimum.accumulate(v - i) + i, (np.minimum.accumulate((v + i)[::-1])[::-1]) - i)
    upper = np.maximum(np.maximum.accumulate(v + i) - i, (np.maximum.accumulate((v - i)[::-1])[::-1]) + i)
    return 0.5 * (lower + upper)


def _block_energy(x: np.ndarray, sr: int, hop: int) -> np.ndarray:
    """K 加权后每 hop 个样本的平均能量（各声道相加，BS.1770 的口径）。"""
    y = _sosfilt(k_weight_sos(sr), x)
    e = np.sum(y * y, axis=1)
    n = e.shape[0]
    m = int(math.ceil(n / hop))
    e = np.concatenate([e, np.zeros(m * hop - n)]).reshape(m, hop).sum(axis=1)
    cnt = np.full(m, float(hop))
    cnt[-1] = n - (m - 1) * hop
    return e / cnt


def vocal_ride_curve(x, sr: int, sidechain=None, *, target: str = "median", target_lufs: float = -20.0, over_music_db: float = 0.0,
                     range_up_db: float = 3.0, range_down_db: float = 4.0, speed_db_s: float = 12.0, window_ms: float = 400.0,
                     sensitivity_db: float = -18.0, keep_sections: float = 0.7, sections=None) -> tuple[np.ndarray, np.ndarray, dict]:
    """人声骑行的增益曲线：(时间 s, 增益 dB, 统计)。每 10 ms 一个点。

    target=section 时每段拉向自己的中位数，段和段的差留 keep_sections 那么多（1 = 全留，0 = 和 median 一样）；没有段落信息就按 median。

    响度是 K 加权、window_ms 窗、只算窗里唱着的部分，所以句首句尾不会因为窗里有静音而被误判成小声。
    没在唱的地方：短空隙沿用两边的增益，长空隙回到 0 dB。相邻两点的变化不超过 speed_db_s。"""
    from scipy.ndimage import uniform_filter1d

    x = as2d(x)
    hop = max(1, int(round(RIDE_HOP_S * sr)))
    e = _block_energy(x, sr, hop)
    t = (np.arange(e.size) + 0.5) * hop / sr
    lb = -0.691 + 10.0 * np.log10(np.maximum(e, 1e-12))
    stats = {"active_time_pct": 0.0, "max_up_db": 0.0, "max_down_db": 0.0}
    gate = lb > -60.0
    if not np.any(gate):
        return t, np.zeros(e.size), {**stats, "skipped": "没有高于 -60 LUFS 的内容"}
    gate &= lb > -0.691 + 10.0 * math.log10(float(np.mean(e[gate]))) - 20.0
    active = lb > float(np.median(lb[gate])) + sensitivity_db
    w = max(1, int(round(window_ms / 1000.0 / RIDE_HOP_S))) | 1
    den = uniform_filter1d(active.astype(np.float64), size=w, mode="constant")
    num = uniform_filter1d(np.where(active, e, 0.0), size=w, mode="constant")
    level = -0.691 + 10.0 * np.log10(np.maximum(num, 1e-12) / np.maximum(den, 1e-9))
    use = active & (den * w >= min(3, w))
    if not np.any(use):
        return t, np.zeros(e.size), {**stats, "skipped": "唱着的部分太短"}
    mid = float(np.median(level[use]))
    if target == "fixed":
        goal = np.full(e.size, float(target_lufs))
    elif target == "follow":
        if sidechain is None:
            raise ValueError("vocal_rider: target=follow 需要 ctx 里的 sidechain（伴奏）")
        # 伴奏先切掉 150 Hz 以下再量 3 秒的响度，免得底鼓带着人声抽
        se = _block_energy(_sosfilt(pass_sos("hpf", 150.0, 24, sr), _key_signal({"sidechain": sidechain}, x, "sidechain")), sr, hop)
        sw = min(se.size, int(round(3.0 / RIDE_HOP_S))) | 1
        sm = uniform_filter1d(se, size=sw, mode="nearest")
        goal = -0.691 + 10.0 * np.log10(np.maximum(sm, 1e-7)) + over_music_db
    else:
        goal, spans = np.full(e.size, mid), []
        if target == "section":
            rows = sorted((float(s.get("start_s", s.get("start", 0.0)) or 0.0), s.get("end_s", s.get("end"))) for s in sections or [])
            for i, (a, b) in enumerate(rows):
                b = float(b) if b is not None else rows[i + 1][0] if i + 1 < len(rows) else math.inf
                m = (t >= a) & (t < b)
                if (m & use).sum() * RIDE_HOP_S >= 2.0:          # 唱不到 2 秒的段，中位数不可靠
                    goal[m] = mid + keep_sections * (float(np.median(level[m & use])) - mid)
                    spans.append(goal[m][0])
            stats["sections"] = len(spans)
    g = np.clip(goal - level, -range_down_db, range_up_db)
    # 空隙：先在两边的有效值之间直线连过去；够长的空隙中间回到 0
    idx = np.flatnonzero(use)
    g = np.interp(np.arange(e.size), idx, g[idx])
    step = speed_db_s * RIDE_HOP_S
    margin = int(math.ceil((max(range_up_db, range_down_db) / max(step, 1e-9)) + 0.3 / RIDE_HOP_S))
    off = np.ones(e.size, dtype=bool)
    off[idx] = False
    for a, b in zip(*_runs(off)):  # 段的个数，不是样本数
        lo = 0 if a == 0 else a + margin
        hi = e.size if b == e.size else b - margin
        if hi > lo:
            g[lo:hi] = 0.0
    g = _lipschitz(g, step)
    g = _edge_mean(_edge_mean(g, 9), 9)  # 90 ms 两遍，把折角磨圆；平均不会让变化变快
    now = level + g
    stats = {**({"sections": stats["sections"]} if "sections" in stats else {}), "active_time_pct": _r(100.0 * np.mean(active), 1), "target_lufs": _r(np.median(goal[use]), 2), "median_lufs": _r(mid, 2),
             "max_up_db": _r(max(0.0, np.max(g)), 2), "max_down_db": _r(max(0.0, -np.min(g)), 2),
             "spread_before_db": _r(np.percentile(level[use], 90) - np.percentile(level[use], 10), 2),
             "spread_after_db": _r(np.percentile(now[use], 90) - np.percentile(now[use], 10), 2)}
    return t, g, stats


@_fx("dyn", "人声骑行：按短时响度慢慢拉平，像推子不像压缩器；停顿处不往上拉", {
    "target": Param("median", choices=("median", "section", "fixed", "follow"), doc="median = 拉向自己的中位数；section = 每段拉向这一段的中位数，副歌比主歌响的那点差留着（要 ctx['sections']）；fixed = 拉向 target_lufs；follow = 跟着 ctx['sidechain']（伴奏）走"),
    "target_lufs": Param(-20.0, -50.0, -6.0, " LUFS", doc="target=fixed 时的目标短时响度"),
    "over_music_db": Param(0.0, -12.0, 12.0, " dB", doc="target=follow 时人声比伴奏高多少"),
    "range_up_db": Param(3.0, 0.0, 12.0, " dB", doc="最多往上推多少"),
    "range_down_db": Param(4.0, 0.0, 12.0, " dB", doc="最多往下拉多少"),
    "speed_db_s": Param(12.0, 0.5, 60.0, " dB/s", doc="推子最快走多快"),
    "window_ms": Param(400.0, 100.0, 3000.0, " ms", doc="量响度的窗长"),
    "sensitivity_db": Param(-18.0, -40.0, -6.0, " dB", doc="比唱着时的中位电平低这么多就算没在唱（气口、串音不管）"),
    "keep_sections": Param(0.7, 0.0, 1.0, "", doc="target=section 时，段和段之间的响度差留多少；1 = 全留"),
})
def fx_vocal_rider(x, sr, ctx, **p):
    t, g, stats = vocal_ride_curve(x, sr, ctx.get("sidechain"), sections=ctx.get("sections"), **p)
    gn = np.interp(np.arange(x.shape[0]) / sr, t, g) if g.size > 1 else np.full(x.shape[0], g[0] if g.size else 0.0)
    return _apply_gain_db(x, gn), stats


@_fx("dyn", "侧链闪避：ctx['sidechain'] 响的时候把自己压下去，可以只压某个频段", {
    "threshold_db": Param(-30.0, -80.0, 0.0, " dBFS", doc="键控信号超过它就开始让"),
    "ratio": Param(4.0, 1.0, 100.0, doc="让的比例；大了就等于一超过阈值就压到 range_db"),
    "range_db": Param(3.0, 0.0, 40.0, " dB", doc="最多让多少"),
    "knee_db": Param(6.0, 0.0, 24.0, " dB", doc="软拐点宽度"),
    "attack_ms": Param(5.0, 0.0, 300.0, " ms", doc="让开的快慢"),
    "hold_ms": Param(20.0, 0.0, 500.0, " ms", doc="键控信号停了以后先等这么久"),
    "release_ms": Param(120.0, 1.0, 5000.0, " ms", doc="回来的快慢"),
    "lookahead_ms": _LOOK(2),
    "freq_lo_hz": Param(0.0, 0.0, 16000.0, " Hz", doc="只压这个频率以上；0 = 不限"),
    "freq_hi_hz": Param(0.0, 0.0, 20000.0, " Hz", doc="只压这个频率以下；0 = 不限"),
    "key_lo_hz": Param(0.0, 0.0, 16000.0, " Hz", doc="键控信号先只留这个频率以上；0 = 不限"),
    "key_hi_hz": Param(0.0, 0.0, 20000.0, " Hz", doc="键控信号先只留这个频率以下；0 = 不限。例：用底鼓触发时填 120"),
}, needs=("sidechain",))
def fx_ducker(x, sr, ctx, *, threshold_db, ratio, range_db, knee_db, attack_ms, hold_ms, release_ms, lookahead_ms, freq_lo_hz, freq_hi_hz, key_lo_hz,
              key_hi_hz):
    k = _band_or_full(_key_signal(ctx, x, "sidechain"), sr, key_lo_hz, key_hi_hz)
    level = _level_db(k, sr, "peak", hold_ms=max(hold_ms, 1.0))
    c = np.minimum(gain_reduction_curve(level, threshold_db, ratio, knee_db), range_db)
    s = _advance(smooth_gr(c, sr, attack_ms, release_ms), _samples(sr, lookahead_ms))
    band = _band_or_full(x, sr, freq_lo_hz, freq_hi_hz)
    y = _apply_gain_db(x, -s) if band is x else x + band * (np.power(10.0, -s / 20.0) - 1.0)[:, None]
    return y, {"max_gr_db": _r(np.max(s)), "avg_gr_db": _r(np.mean(s)), "active_time_pct": _r(100.0 * np.mean(s > 0.5), 1),
               "ducks": int(_runs(c > 0.5 * range_db)[0].size) if range_db > 0 else 0}


@_fx("dyn", "向上压缩：把小声的细节抬起来，响的地方不动；底噪附近逐渐不抬", {
    "threshold_db": Param(-35.0, -70.0, 0.0, " dBFS", doc="低于它开始抬（RMS）"),
    "ratio": Param(1.5, 1.0, 10.0, doc="抬的比例，2 = 低 2 dB 就抬 1 dB"),
    "max_boost_db": Param(4.0, 0.0, 18.0, " dB", doc="最多抬多少"),
    "knee_db": Param(6.0, 0.0, 24.0, " dB", doc="软拐点宽度"),
    "floor_db": Param(-60.0, -100.0, -30.0, " dBFS", doc="低到这里就完全不抬；往上每高 1 dB 最多多抬 1 dB"),
    "attack_ms": Param(5.0, 0.0, 300.0, " ms", doc="变响时收回增益的快慢"),
    "release_ms": Param(150.0, 1.0, 5000.0, " ms", doc="变轻时抬起来的快慢"),
    "rms_ms": Param(20.0, 1.0, 300.0, " ms", doc="检波窗长"),
    "mix": _MIX,
})
def fx_upward_comp(x, sr, ctx, *, threshold_db, ratio, max_boost_db, knee_db, floor_db, attack_ms, release_ms, rms_ms, mix):
    if floor_db >= threshold_db:
        raise ValueError(f"floor_db（{floor_db:g}）要低于 threshold_db（{threshold_db:g}）")
    level = _level_db(x, sr, "rms", rms_ms)
    boost = np.minimum(gain_reduction_curve(-level, -threshold_db, ratio, knee_db), max_boost_db)
    boost = np.minimum(boost, np.maximum(level - floor_db, 0.0))
    rest = max_boost_db - boost
    s = np.clip(max_boost_db - smooth_gr(rest, sr, attack_ms, release_ms, start=float(rest[0])), 0.0, None)
    act = level > floor_db
    info = {"max_boost_db": _r(np.max(s)), "avg_boost_db": _r(np.mean(s[act])) if np.any(act) else 0.0}
    return _finish_dyn(x, _apply_gain_db(x, s), sr, info, 0.0, False, mix)


@_fx("dyn", "光电式慢压：RMS 检波、软拐点、两段释放（快段先放一半，压得越久剩下的放得越慢）", {
    "threshold_db": Param(-24.0, -60.0, 0.0, " dBFS", doc="从这个 RMS 电平开始压"),
    "ratio": Param(3.0, 1.0, 20.0, doc="压缩比"),
    "knee_db": Param(10.0, 0.0, 24.0, " dB", doc="软拐点宽度"),
    "attack_ms": Param(10.0, 0.0, 300.0, " ms", doc="起音"),
    "release_fast_ms": Param(60.0, 5.0, 1000.0, " ms", doc="快段的时间常数"),
    "release_slow_ms": Param(1000.0, 50.0, 10000.0, " ms", doc="慢段的时间常数"),
    "memory_ms": Param(300.0, 0.0, 5000.0, " ms", doc="压缩要持续这么久，慢段才算充满；短促的峰只走快段"),
    "rms_ms": Param(40.0, 5.0, 300.0, " ms", doc="检波窗长"),
    "range_db": Param(12.0, 0.0, 40.0, " dB", doc="最多压多少"),
    "key": _KEY,
    "makeup_db": _MAKEUP,
    "auto_makeup": _AUTO,
    "mix": _MIX,
})
def fx_opto_leveler(x, sr, ctx, *, threshold_db, ratio, knee_db, attack_ms, release_fast_ms, release_slow_ms, memory_ms, rms_ms, range_db, key,
                    makeup_db, auto_makeup, mix):
    level = _level_db(_key_signal(ctx, x, key), sr, "rms", rms_ms)
    c = np.minimum(gain_reduction_curve(level, threshold_db, ratio, knee_db), range_db)
    fast = _decay_max(c, _coef(sr, release_fast_ms))
    slow = _decay_max(_onepole(fast, _coef(sr, memory_ms)), _coef(sr, release_slow_ms))  # 先按 memory_ms 充满，再按慢段放
    s = _onepole(np.maximum(fast, 0.5 * slow), _coef(sr, attack_ms))
    return _finish_dyn(x, _apply_gain_db(x, -s), sr, _gr_info(s, level), makeup_db, auto_makeup, mix)


# ============================================================ 过采样
_OS_HALF = 32  # FIR 半长，按原采样率的样本数算


@functools.lru_cache(maxsize=32)
def _os_fir(factor: int, half: int = _OS_HALF, beta: float = 8.0, cut: float = 1.0) -> np.ndarray:
    """过采样用的 Kaiser 窗低通。默认阻带约 -80 dB，过渡带以奈奎斯特为中心、总宽约 3.8 kHz（48 kHz 时）。

    cut  截止点占奈奎斯特的比例。降采样时用 0.92，让阻带从奈奎斯特就开始；用 1.0 的话，25 kHz 的谐波只衰减 24 dB，
         会折到 23 kHz。"""
    from scipy.signal import firwin

    return firwin(2 * half * factor + 1, cut / factor, window=("kaiser", beta))


def _map_blocks(one, n: int, block: int) -> list:
    """按块算，块多时用线程（scipy 的多相滤波会放开 GIL）。结果和线程数无关。"""
    starts = list(range(0, n, block))
    if len(starts) == 1 or _WORKERS == 1:
        return [one(s) for s in starts]
    with ThreadPoolExecutor(_WORKERS) as ex:
        return list(ex.map(one, starts))


def nonlinear_delta(x, fn, factor: int = 4, block: int = 1 << 17) -> np.ndarray:
    """在 factor 倍采样率上算 fn(u) - u，再降回来。fn 要逐样本、没有记忆。x + 结果 = 处理后的信号。

    x 本身不经过重采样滤波，所以高频不掉；新增的部分只到 0.84 倍奈奎斯特（48 kHz 时约 20 kHz）为止，再往上逐渐切掉，换来不混叠。"""
    from scipy.signal import resample_poly

    x = as2d(x)
    n, factor = x.shape[0], int(factor)
    if factor <= 1:
        return fn(x) - x
    pad = 2 * _OS_HALF + 8

    def one(s):
        a, b = max(0, s - pad), min(n, s + block + pad)
        u = resample_poly(x[a:b], factor, 1, axis=0, window=_os_fir(factor).copy())
        d = resample_poly(fn(u) - u, 1, factor, axis=0, window=_os_fir(factor, cut=0.92).copy())
        return d[s - a : s - a + min(block, n - s)]

    return np.concatenate(_map_blocks(one, n, block))


# 量真峰值用的几种插值滤波器 (半长, β)：陡的一条、和 ffmpeg 的 swresample 同款的一条、和 scipy.resample_poly 默认（common.true_peak_db）同款的一条
_TP_FILTERS = ((_OS_HALF, 8.0), (16, 9.0), (10, 5.0))


@functools.lru_cache(maxsize=8)
def _interp_matrix(factor: int, filters: tuple) -> np.ndarray:
    """(2·_OS_HALF, factor·滤波器数) 的插值矩阵：x[n-HALF+1 … n+HALF] 乘上它，得到 n + j/factor 处各种滤波器的插值。"""
    i = np.arange(-_OS_HALF + 1, _OS_HALF + 1)[:, None]
    j = np.arange(factor)[None, :]
    out = []
    for half, beta in filters:
        h = np.concatenate([_os_fir(factor, half, beta) * factor, [0.0]])
        k = j - i * factor + half * factor
        out.append(h[np.where((k < 0) | (k >= h.size - 1), h.size - 1, k)])
    return np.hstack(out)


def _refine_peaks(x: np.ndarray, q: np.ndarray, idx: np.ndarray, filters: tuple, factor: int = 32) -> None:
    """把 q[idx]（管 [n, n+1) 的峰值）用 factor 倍插值重算一遍，读数更大就替换。只算点名的几处，所以快。"""
    if idx.size == 0:
        return
    H = _interp_matrix(factor, filters)
    ext = np.vstack([np.zeros((_OS_HALF, x.shape[1])), x, np.zeros((_OS_HALF, x.shape[1]))])
    offs = np.arange(1, 2 * _OS_HALF + 1)  # ext 里 n 的位置是 n+HALF，窗从 n-HALF+1 开始

    def one(s):
        part = idx[s : s + 8192]
        best = np.zeros(part.size)
        for c in range(x.shape[1]):
            best = np.maximum(best, np.max(np.abs(ext[part[:, None] + offs, c] @ H), axis=1))
        return best

    q[idx] = np.maximum(q[idx], np.concatenate(_map_blocks(one, idx.size, 8192)))


def true_peak_envelope(x, sr: int, oversample: int = 8, *, wide: bool = True, refine_above: float | None = None, block: int = 1 << 17) -> np.ndarray:
    """逐样本的真峰值包络 (n,)：各声道里，本样本到左右相邻样本之间所有过采样点的最大绝对值（线性值）。

    插值点同时算给左右两个样本，这样按它求出来的增益在两边都够用。oversample 是相对 48 kHz 的倍数，采样率到 96 kHz 减半、
    到 192 kHz 再减半。倍数不够会少读：最坏 4 倍 0.55–0.69 dB、8 倍 0.14–0.17 dB、32 倍 0.01 dB（ITU-R BS.1770-5 附件 2）。
    refine_above  给一个线性电平：可能超过它的地方再用 32 倍细看，这样在它附近的读数误差只有 0.01 dB。
    wide  各家的表插值滤波器不一样，20 kHz 以上内容很多的信号，读数能差 0.2 dB。True 时按 _TP_FILTERS 里几种取大，
          免得限完以后换把尺子又超；False 只用陡的一条。"""
    from scipy.signal import resample_poly

    x = as2d(x)
    n = x.shape[0]
    if n == 0:
        return np.zeros(0)
    os_ = max(2, int(oversample) // (4 if sr >= 176400 else 2 if sr >= 88200 else 1))
    pad = 2 * _OS_HALF + 8
    filters = _TP_FILTERS if wide else _TP_FILTERS[:1]

    def one(s):
        a, b = max(0, s - pad), min(n, s + block + pad)
        m = min(block, n - s)
        seg = np.max(np.abs(x[s : s + m]), axis=1)
        for half, beta in {filters[0], filters[-1]}:  # 中间那条的读数夹在两头之间，细看时才单独算
            up = np.abs(resample_poly(x[a:b], os_, 1, axis=0, window=_os_fir(os_, half, beta).copy()))
            seg = np.maximum(seg, up[(s - a) * os_ : (s - a + m) * os_].reshape(m, -1).max(axis=1))
        return seg

    q = np.concatenate(_map_blocks(one, n, block))  # q[n] 管 [n, n+1)
    if refine_above is not None:
        least = math.cos(math.pi / (2 * os_)) * 0.99  # 少读再多也不会低于真值的这个比例
        _refine_peaks(x, q, np.flatnonzero(q >= least * refine_above), filters)
    q[1:] = np.maximum(q[1:], q[:-1].copy())
    return q


def true_peak_db(x, sr: int) -> float:
    """真峰值（dBTP）：先 8 倍找出最高的几处，再在那里用 32 倍、三种插值滤波器细看，取最大。"""
    x = as2d(x)
    top = float(np.max(np.abs(x))) if x.size else 0.0
    if top <= 0.0:
        return -240.0
    return float(lin2db(np.max(true_peak_envelope(x, sr, refine_above=top))))


# ============================================================ sat
def _shaper(kind: str, k: float, bias: float, knee: float):
    """逐样本的饱和曲线，小信号增益都是 1（驱动只决定弯得多厉害，不改小信号的音量）。"""
    if kind == "tube":
        tb = math.tanh(bias)
        norm = k * (1.0 - tb * tb)
        return lambda u: (np.tanh(k * u + bias) - tb) / norm
    if kind == "softclip":
        return lambda u: soft_clip(k * u, knee) / k
    return lambda u: np.tanh(k * u) / k


def soft_clip(u: np.ndarray, knee: float) -> np.ndarray:
    """|u| 在 1-knee 以内不动，以上用 tanh 收到 1；在转折处数值和斜率都连续。knee=0 就是硬削波。"""
    if knee <= 1e-6:
        return np.clip(u, -1.0, 1.0)
    t = 1.0 - float(knee)
    a = np.abs(u)
    return np.where(a <= t, u, np.sign(u) * (t + knee * np.tanh((a - t) / knee)))


def _distortion_db(x: np.ndarray, y: np.ndarray) -> float | None:
    """y 里和 x 不成比例的部分（谐波、互调）相对 y 的电平，dB。"""
    xx = float(np.sum(x * x))
    if xx <= 0:
        return None
    r = y - x * (float(np.sum(x * y)) / xx)
    yy = float(np.sum(y * y))
    return _r(10.0 * math.log10(max(float(np.sum(r * r)), 1e-30) / yy), 1) if yy > 0 else None


_OS = Param(4, choices=(1, 2, 4, 8), unit=" 倍", doc="过采样倍数；1 = 不过采样（会混叠，只用来对比）")


@_fx("sat", "饱和：tanh / 磁带 / 电子管 / 软削波，过采样，默认并联少量", {
    "kind": Param("tanh", choices=("tanh", "tape", "tube", "softclip"),
                  doc="tanh = 对称，奇次谐波；tape = 高频先饱和（预加重后再还原）；tube = 不对称，多偶次谐波；softclip = 低于拐点完全不动"),
    "drive_db": Param(6.0, 0.0, 36.0, " dB", doc="推多狠；以 0 dBFS 为准，电平低的信号同样的驱动量效果也小"),
    "mix": Param(0.25, 0.0, 1.0, doc="湿声比例"),
    "bias": Param(0.15, 0.0, 0.8, doc="tube 的不对称程度，越大偶次谐波越多"),
    "knee": Param(0.5, 0.0, 1.0, doc="softclip 的拐点宽度，0 = 硬削"),
    "auto_gain": Param(True, doc="按响度补回，让前后一样响"),
    "output_db": Param(0.0, -24.0, 24.0, " dB", doc="最后再加的增益"),
    "oversample": _OS,
})
def fx_saturate(x, sr, ctx, *, kind, drive_db, mix, bias, knee, auto_gain, output_db, oversample):
    from scipy.signal import butter

    fn = _shaper(kind, db2lin(drive_db), bias, knee)
    if kind == "tape":
        f = min(5000.0, 0.4 * sr)
        d = _sosfilt(biquad_sos("high_shelf", f, sr, -6.0), nonlinear_delta(_sosfilt(biquad_sos("high_shelf", f, sr, 6.0), x), fn, oversample))
    else:
        d = nonlinear_delta(x, fn, oversample)
    if kind == "tube":
        d = d - _filtfilt(butter(1, 10.0, "lowpass", fs=sr, output="sos"), d, sr, 10.0)  # 不对称会带出直流
    y = x + mix * d
    g = _match_gain_db(x, y, sr) if auto_gain else 0.0
    info = {"distortion_db": _distortion_db(x, y), "auto_gain_db": _r(g), "peak_change_db": _r(lin2db(np.max(np.abs(y))) + g - lin2db(np.max(np.abs(x)))) if np.any(x) else 0.0}
    return y * db2lin(g + output_db), info


@_fx("sat", "激励：只从高频段产生谐波，按给定的量混回；原信号不动", {
    "freq_hz": Param(6000.0, 1500.0, 14000.0, " Hz", doc="从这个频率以上取材，谐波也只留这个频率以上"),
    "amount_db": Param(-15.0, -40.0, 0.0, " dB", doc="新增谐波的有效值相对原高频段的电平"),
    "drive_db": Param(9.0, 0.0, 30.0, " dB", doc="推多狠；以高频段自己的峰值为准，和整体音量无关"),
    "bias": Param(0.3, 0.0, 0.8, doc="不对称程度，越大偶次谐波越多"),
    "oversample": _OS,
})
def fx_exciter(x, sr, ctx, *, freq_hz, amount_db, drive_db, bias, oversample):
    if freq_hz >= 0.4 * sr:
        return x.copy(), {"skipped": "频率太接近奈奎斯特，放不下谐波"}
    h = split_bands(x, sr, [freq_hz])[1]
    ref = float(np.percentile(np.max(np.abs(h), axis=1), 99.9))
    level = _rms(h)
    if ref < 1e-5 or level <= 0:
        return x.copy(), {"skipped": "这个频段没有内容"}
    u = h / ref
    g = u + nonlinear_delta(u, _shaper("tube", db2lin(drive_db), bias, 0.0), oversample)
    g = g - u * (float(np.sum(g * u)) / float(np.sum(u * u)))  # 去掉和原来成比例的部分，只留新东西
    g = split_bands(g, sr, [freq_hz])[1]
    r = _rms(g)
    if r <= 1e-12:
        return x.copy(), {"skipped": "没有产生谐波"}
    y = x + g * (level * db2lin(amount_db) / r)
    return y, {"harmonics_rel_band_db": _r(amount_db, 2), "band_rms_dbfs": _r(lin2db(level), 2),
               "level_change_db": _r(lin2db(_rms(y)) - lin2db(_rms(x)))}


@_fx("sat", "低频谐波：由低音段生成 2–5 次谐波，让放不出低频的小喇叭也听得到低音线（不是往下加八度）", {
    "freq_hz": Param(110.0, 50.0, 250.0, " Hz", doc="低音段的上限；谐波只加在它以上"),
    "amount_db": Param(-12.0, -40.0, 0.0, " dB", doc="新增谐波的有效值相对低音段的电平"),
    "harmonics": Param("both", choices=("even", "odd", "both"), doc="even = 2、4 次；odd = 3、5 次；both = 2、3、4 次"),
})
def fx_sub_harmonic(x, sr, ctx, *, freq_hz, amount_db, harmonics):
    from scipy.signal import butter

    low = split_bands(x, sr, [freq_hz])[0]
    level = _rms(low)
    if level < max(1e-4, 0.01 * _rms(x)):
        return x.copy(), {"skipped": "没有低音内容（低音段低于 -80 dBFS，或比整体低 40 dB 以上）"}
    low = low - _filtfilt(butter(2, 15.0, "lowpass", fs=sr, output="sos"), low, sr, 15.0)  # 直流和次声不参与生成
    # 每个声道用自己的包络归一到 ±1，再过切比雪夫多项式：T_n(cos θ) = cos nθ，谐波跟着低音的起伏走
    w = _samples(sr, 20.0)
    add = np.empty_like(low)
    # 正负号挑的是让谐波在基频的峰顶互相抵消：同样的量，全取正号时峰值要涨 3 dB，这样只涨 0.1 dB（纯正弦、-12 dB 时）
    weights = {"even": {2: 1.0, 4: -0.5}, "odd": {3: -1.0, 5: 0.5}, "both": {2: 1.0, 3: -0.7, 4: -0.4}}[harmonics]
    for c in range(low.shape[1]):
        env = _window_max(np.abs(low[:, c]), w, w)
        env = _edge_mean(_edge_mean(env, w - 1), w - 1)  # 平滑的总跨度不超过取最大值的窗，包络始终盖住波形
        u = np.clip(low[:, c] / np.maximum(env, 1e-7), -1.0, 1.0)
        poly = np.polynomial.chebyshev.chebval(u, [0.0, 0.0] + [weights.get(k, 0.0) for k in range(2, 6)])
        add[:, c] = poly * env
    top = min(10.0 * freq_hz, 0.4 * sr)
    add = split_bands(add, sr, [freq_hz, top])[1]
    r = _rms(add)
    if r <= 1e-12:
        return x.copy(), {"skipped": "没有产生谐波"}
    y = x + add * (level * db2lin(amount_db) / r)
    return y, {"harmonics_rel_bass_db": _r(amount_db, 2), "bass_rms_dbfs": _r(lin2db(level), 2), "level_change_db": _r(lin2db(_rms(y)) - lin2db(_rms(x))),
               "peak_change_db": _r(lin2db(np.max(np.abs(y))) - lin2db(np.max(np.abs(x))))}


@_fx("sat", "降位深、降采样率的做旧效果（故意混叠）", {
    "bits": Param(12, 2, 24, " bit", doc="量化位数"),
    "rate_hz": Param(0.0, 0.0, 96000.0, " Hz", doc="采样保持的频率；0 或不低于原采样率 = 不做"),
    "mix": Param(1.0, 0.0, 1.0, doc="湿声比例"),
})
def fx_bitcrush(x, sr, ctx, *, bits, rate_hz, mix):
    y = x
    hold = 0.0 < rate_hz < sr
    if hold:
        i = np.arange(x.shape[0])
        y = x[np.ceil(np.floor(i * rate_hz / sr + 1e-9) * sr / rate_hz - 1e-9).astype(np.int64)]
    q = 2.0 ** (bits - 1)
    y = np.clip(np.round(y * q), -q, q - 1) / q
    y = mix * y + (1.0 - mix) * x
    return y, {"levels": int(2**bits), "held_rate_hz": _r(rate_hz, 1) if hold else sr, "error_db": _r(lin2db(_rms(y - x)), 1)}


@_fx("sat", "母带削波器：过采样，只削最高的峰，减轻后面限幅器的负担；后面必须还有真峰值限幅器", {
    "ceiling_db": Param(-1.0, -24.0, 0.0, " dBFS", doc="削到这个电平"),
    "knee": Param(0.2, 0.0, 1.0, doc="拐点宽度占天花板的比例：0 = 硬削，越大弯得越早、混叠越少"),
    "max_shave_db": Param(1.5, 0.0, 12.0, " dB", doc="最多从最高的峰上削多少；峰太高时天花板自动抬上去"),
    "drive_db": Param(0.0, -12.0, 24.0, " dB", doc="削之前先加的增益"),
    "oversample": _OS,
})
def fx_clipper(x, sr, ctx, *, ceiling_db, knee, max_shave_db, drive_db, oversample):
    z = x * db2lin(drive_db)
    tp = true_peak_db(z, sr)
    ceil_db = max(ceiling_db, tp - max_shave_db)
    c = db2lin(ceil_db)
    info = {"ceiling_db": _r(ceil_db, 2), "true_peak_in_db": _r(tp, 2)}
    if ceil_db > ceiling_db + 1e-9:
        info["ceiling_raised_db"] = _r(ceil_db - ceiling_db, 2)
    start = c * (1.0 - knee)
    if np.max(np.abs(z)) <= start and tp <= lin2db(start):
        return z, {**info, "true_peak_out_db": _r(tp, 2), "clipped_time_pct": 0.0, "distortion_db": None}
    y = z + nonlinear_delta(z, lambda u: soft_clip(u / c, knee) * c, oversample)
    # 降回原采样率会把削平的峰弹回来一点，所以这里只报数，不保证不超
    return y, {**info, "true_peak_out_db": _r(true_peak_db(y, sr), 2),
               "clipped_time_pct": _r(100.0 * np.mean(np.max(np.abs(z), axis=1) > c), 3), "distortion_db": _distortion_db(z, y)}


# ============================================================ limit
def limit_tp(x, p: np.ndarray, gain_lin: float, sr: int, ceiling_db: float = -1.0, *, lookahead_ms: float = 5.0, hold_ms: float = 20.0,
             release_ms: float = 150.0, slow_release_ms: float = 0.0, slow_mix: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """先乘 gain_lin 再限幅，走一遍。p 是没加增益的 x 的 true_peak_envelope()，响度搜索时只用算一次。返回 (y, 衰减曲线 dB)。

    1. 需要压掉的比例 a[n] = max(0, 1 - 天花板 / (p[n]·gain))
    2. 滑动最大值，看 [n - 保持, n + 前视]：保持段盖住低频的半个周期，增益就不跟着波形抖（25 ms 对应 20 Hz）
    3. 指数释放，和 master.limit() 同一个递推（1 - 增益 按 exp(-1/(τ·sr)) 往回收），所以 release_ms 的含义没变；
       slow_mix > 0 时再和一条慢释放取大：max(快, slow_mix·慢)
    4. 三级矩形平滑，总跨度不超过前视，只看过去；释放在平滑之前，起音和释放的折角都被磨圆
    第 4 步平均的每一项都不小于 a[n]（它们的窗都盖着 n），所以每个样本的衰减都够：这一步之后 p·增益 不会超过天花板。
    增益曲线乘上去以后，采样点之间的峰还可能有千分之几 dB 的偏差，要绝对保证用 limit_true_peak()。"""
    from scipy.ndimage import uniform_filter1d

    x = as2d(x)
    n = x.shape[0]
    la = max(1, _samples(sr, lookahead_ms))
    need = 1.0 - 1.0 / np.maximum(np.asarray(p, dtype=np.float64) * (gain_lin / db2lin(ceiling_db)), 1.0)
    if not np.any(need):
        return x * gain_lin, np.zeros(n)
    m = _window_max(np.concatenate([np.zeros(la), need]), _samples(sr, hold_ms), la)  # 前面补 la 个样本，开头的峰也有起音的地方
    s = _decay_max(m, _coef(sr, release_ms))
    if slow_mix > 0.0 and slow_release_ms > release_ms:
        s = np.maximum(s, slow_mix * _decay_max(m, _coef(sr, slow_release_ms)))
    w = (la // 3) | 1
    if 3 * (w - 1) > la:
        w = max(1, w - 2)
    off = 3 * (w - 1) // 2
    for _ in range(3 if w > 1 else 0):
        s = uniform_filter1d(s, size=w, mode="nearest")
    g = 1.0 - s[la - off : la - off + n]
    return x * (gain_lin * g)[:, None], -20.0 * np.log10(np.maximum(g, 1e-12))


def limit_true_peak(x, sr: int, gain_db: float = 0.0, ceiling_db: float = -1.0, *, lookahead_ms: float = 5.0, hold_ms: float = 20.0,
                    release_ms: float = 150.0, slow_release_ms: float = 0.0, slow_mix: float = 0.0, oversample: int = 8,
                    envelope: np.ndarray | None = None) -> tuple[np.ndarray, dict]:
    """真峰值限幅，出来以后用更严的尺子（true_peak_db：峰附近 32 倍，三种插值滤波器取大）复核，保证不超过天花板。返回 (y, info)。

    复核超出时，先对超出的地方再限一遍（最多 3 遍）；还超就整体降那一点点。envelope 可以传算好的 true_peak_envelope(x)。"""
    x = as2d(x)
    p = true_peak_envelope(x, sr, oversample) if envelope is None else envelope
    kw = dict(lookahead_ms=lookahead_ms, hold_ms=hold_ms, release_ms=release_ms, slow_release_ms=slow_release_ms, slow_mix=slow_mix)
    y, s = limit_tp(x, p, db2lin(gain_db), sr, ceiling_db, **kw)
    c = db2lin(ceiling_db)
    passes, trim = 1, 0.0
    if np.any(s) or (p.size and np.max(p) * db2lin(gain_db) > c * (1.0 - 1e-9)):
        q = true_peak_envelope(y, sr, refine_above=c)
        while q.size and np.max(q) > c * (1.0 + 1e-9) and passes < 4:
            y, s2 = limit_tp(y, q * 1.0005, 1.0, sr, ceiling_db, **kw)
            s = s + s2
            q = true_peak_envelope(y, sr, refine_above=c)
            passes += 1
        top = float(np.max(q)) if q.size else 0.0
        if top > c:
            trim = float(lin2db(top)) - ceiling_db
            y, top = y * (c / top), c
    else:
        top = float(np.max(p)) * db2lin(gain_db) if p.size else 0.0
    return y, {"max_gr_db": _r(np.max(s) + trim) if s.size else 0.0, "avg_gr_db": _r(np.mean(s) + trim) if s.size else 0.0,
               "gr_over_1db_pct": _r(100.0 * np.mean(s > 1.0), 2) if s.size else 0.0,
               "true_peak_in_db": _r(lin2db(np.max(p)) + gain_db) if p.size and np.max(p) > 0 else None,
               "true_peak_out_db": _r(lin2db(top)) if top > 0 else None, "passes": passes, "final_trim_db": _r(trim, 4)}


@_fx("limit", "真峰值限幅器：过采样检测、前视、保持段（低频不失真）、平滑释放；出来的真峰值不超过天花板", {
    "ceiling_db": Param(-1.0, -24.0, 0.0, " dBTP", doc="天花板"),
    "gain_db": Param(0.0, -24.0, 36.0, " dB", doc="限幅之前先加的增益"),
    "lookahead_ms": Param(5.0, 0.5, 20.0, " ms", doc="前视，也就是起音时间"),
    "hold_ms": Param(20.0, 0.0, 100.0, " ms", doc="保持段；前视加保持要盖住最低频率的半个周期，5+20 ms 对应 20 Hz"),
    "release_ms": Param(150.0, 10.0, 2000.0, " ms", doc="释放"),
    "slow_release_ms": Param(600.0, 50.0, 5000.0, " ms", doc="慢释放的时间；slow_mix=0 时不起作用"),
    "slow_mix": Param(0.0, 0.0, 1.0, doc="慢释放占多少；大了更稳但鼓点之间会把铺底带下去"),
    "oversample": Param(8, choices=(4, 8, 16), unit=" 倍", doc="检测真峰值的过采样倍数"),
})
def fx_limiter_tp(x, sr, ctx, *, ceiling_db, gain_db, lookahead_ms, hold_ms, release_ms, slow_release_ms, slow_mix, oversample):
    return limit_true_peak(x, sr, gain_db, ceiling_db, lookahead_ms=lookahead_ms, hold_ms=hold_ms, release_ms=release_ms,
                           slow_release_ms=slow_release_ms, slow_mix=slow_mix, oversample=oversample)


# ------------------------------------------------------------ 抖动
# 噪声整形的分母多项式（z^-1 的系数）。都是首一整系数：
#   shaped  (1 - z^-1)(1 - z^-1 + z^-2) = 1 - 2z^-1 + 2z^-2 - z^-3，零点在直流和 sr/6（48 kHz 时是 8 kHz）
_NTF_STAGES = {"tpdf": (), "shaped": ((1.0, -1.0), (1.0, -1.0, 1.0))}


def quantize_dither(x, bits: int = 16, noise: str = "tpdf", seed: int = 20261105, blank_samples: int = 960) -> tuple[np.ndarray, dict]:
    """量化到 bits 位的整数格点并加抖动，返回的仍是浮点（每个值都是 1/2^(bits-1) 的整数倍，写成同位深的 PCM 不会再变）。

    tpdf    两个均匀分布相减，±1 LSB，量化误差和信号无关，噪声是白的。和 master.py 现有的 16-bit 抖动同一做法。
    shaped  同样的抖动，再把误差推到高频。整数系数多项式 A(z) 首项为 1 时，先除以 A、量化、再乘 A，输出还是整数，
            误差变成 A(z)·E(z)，和误差反馈量化器逐样本相等；除以 A 是积分和谐振，可以用 cumsum / lfilter，不用逐样本循环。
            整数部分除以 A 仍是整数，直接穿过量化器，所以只对小数部分积分，不会越加越大丢精度。
    blank_samples > 0 时，连续这么多样本都已经落在格点上的地方（数字静音、没改过的原片段）不加抖动，原样通过。"""
    from scipy.signal import lfilter

    x = as2d(x)
    if noise not in _NTF_STAGES:
        raise ValueError(f"noise 只能是 {list(_NTF_STAGES)}: {noise!r}")
    q = 2.0 ** (int(bits) - 1)
    v = x * q
    rng = np.random.default_rng(int(seed))
    d = rng.random(x.shape) - rng.random(x.shape)
    whole = np.round(v)
    stages = _NTF_STAGES[noise]
    if not stages:
        y = np.round(v + d)
    else:
        f = v - whole
        ints = []  # 每一级除法之后的整数部分：后面的级不用再过量化器
        for a in stages:
            g = lfilter([1.0], a, f, axis=0)
            k = np.round(g)
            ints.append(k)
            f = g - k
        r = np.round(f + d)
        for a, k in zip(reversed(stages), reversed(ints)):
            r = lfilter(a, [1.0], r + k, axis=0)
        y = whole + np.round(r)
    blank = 0
    keep = np.all(np.abs(v - whole) < 1e-9, axis=1)
    if blank_samples > 0 and np.any(keep):
        a, b = _runs(keep)
        long_ = (b - a) >= min(int(blank_samples), x.shape[0])
        mask = np.zeros(x.shape[0] + 1, dtype=np.int32)
        np.add.at(mask, a[long_], 1)
        np.add.at(mask, b[long_], -1)
        mask = np.cumsum(mask)[:-1] > 0
        y = np.where(mask[:, None], whole, y)
        blank = int(np.count_nonzero(mask))
    over = int(np.count_nonzero((y > q - 1) | (y < -q)))
    y = np.clip(y, -q, q - 1)
    err = (y - v)[: 1 << 22]
    return y / q, {"bits": int(bits), "noise": noise, "noise_rms_lsb": _r(np.sqrt(np.mean(err * err))), "blanked_samples": blank, "clipped_samples": over}


@_fx("limit", "降位深抖动：TPDF 或噪声整形；放在全链最后，后面不能再改电平", {
    "bits": Param(16, 8, 24, " bit", doc="目标位深"),
    "noise": Param("tpdf", choices=tuple(_NTF_STAGES), doc="tpdf = 平直；shaped = 把噪声从 2–8 kHz 推到 12 kHz 以上（总噪声更大）"),
    "seed": Param(20261105, 0, 2147483647, doc="随机种子；同样的种子结果逐样本相同"),
    "auto_blank": Param(True, doc="数字静音、没改过的整数格点片段不加抖动"),
})
def fx_dither(x, sr, ctx, *, bits, noise, seed, auto_blank):
    return quantize_dither(x, bits, noise, seed, blank_samples=_samples(sr, 20.0) if auto_blank else 0)


ADAPTERS: dict[str, Adapter] = {a.name: a for a in _REGISTERED}
