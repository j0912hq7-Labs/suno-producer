"""fx_space.py — 空间、调制、立体声、频谱修复、音高的适配器（后期层，2026-12-22）。

约定见 fx_base.py：func(x, sr, ctx=None, **params) -> (y, info)，信号是 float64 的 (n, ch)，出来等长、对齐、同声道数。
由 fx_registry.py 汇总，命令是 `sp.py fx`。这个文件没有自己的命令；自测是 selftest_fx_space.py。

分组
  space     reverb、ir_reverb、delay、slapback、tape_echo
  mod       chorus、flanger、phaser、tremolo、auto_pan、doubler
  stereo    ms_width、mono_below、ms_eq、haas、stereoize、mid_side_gain
  spectral  resonance_suppressor、denoise、declick、dehum、deplosive、breath_control、hf_extend、dereverb_light
  pitch     pitch_correct、pitch_shift、formant_shift；函数 track_f0（别的模块也用）

共同的规矩
  mix       有 mix 的适配器一律 y = (1 − mix)·干声 + mix·湿声。mix=1 就是纯湿声，可以当发送返回用。
  单声道    输入是 (n, 1) 时输出也是 (n, 1)。靠左右差别起作用的效果（声像、加宽）对它不做处理，在 info 里说明；
            要铺宽先把单声道复制成两个声道再进来。
  没问题就不动   修复类先检测，没测到就把输入原样返回（逐样本相同），info 里 applied=false 并写原因。
  尾巴      输出和输入等长，混响和回声拖到文件结尾以外的部分会被截掉；info 的 tail_cut_db 是截掉的能量占湿声的比例。
  目的      降噪、修复、频宽补全只为音质；不是为了抹掉生成特征，也不处理水印。

依赖只有标准库、numpy、scipy、soundfile（读冲激响应文件）。算法都是按论文和公式自己写的，出处写在各函数里。

耗时（2026-12-22 实测，5 分钟 48 kHz 立体声人声分轨，24 线程桌面 CPU，numpy 2.5 / scipy 1.18，当时机器上还有别的任务）
  12–17 秒  pitch_shift（vocoder 17，psola 10）、dereverb_light 12
  6–9 秒    phaser 9、pitch_correct 9、formant_shift 9、denoise 9、resonance_suppressor 8、doubler 6、declick 6
  5 秒以内  其余；track_f0 单独跑 3 秒
  超过 30 秒的只有一种极端设置：phaser 反馈 0.9 又从 50 Hz 扫到 12 kHz，46 秒（反馈 0.9、默认扫频范围是 19 秒）
"""
from __future__ import annotations

import functools
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import fft as sfft
from scipy import ndimage, signal

from fx_base import Adapter, Param, as2d, db2lin
from sac_compat import release_pass

LN1000 = math.log(1000.0)  # 振幅降到千分之一 = 60 dB
_WORKERS = max(1, min(8, os.cpu_count() or 1))
NOTES = ("", "1/1", "1/2", "1/2d", "1/2t", "1/4", "1/4d", "1/4t", "1/8", "1/8d", "1/8t", "1/16", "1/16d", "1/16t",
         "1/32", "1/64")
_P_MIX = "干湿比：y = (1−mix)·干声 + mix·湿声；1 = 纯湿声，当发送返回用"
_P_NOTE = "按速度取音符长度（d = 附点，t = 三连音），要 ctx 里有 bpm；空 = 不用"


# ===================================================================================== 公共工具
def _f(v, nd: int = 3):
    """info 里的数：转成普通 float 并取小数位；不是有限数就给 None（json 里不能有 NaN）。"""
    v = float(v)
    return round(v, nd) if math.isfinite(v) else None


def _pow_db(p, floor: float = 1e-20) -> float:
    return 10.0 * math.log10(max(float(p), floor))


def _level_db(x) -> float:
    return _pow_db(np.mean(np.square(x))) if np.size(x) else -200.0


def _mid(x: np.ndarray) -> np.ndarray:
    return x[:, 0] if x.shape[1] == 1 else 0.5 * (x[:, 0] + x[:, 1])


def mono_fold_db(x) -> float:
    """折成单声道损失多少 dB：10·log10( P((L+R)/2) / ((P(L)+P(R))/2) )。0 = 左右完全一样，−3 = 不相关，更低 = 有反相。"""
    x = as2d(x)
    if x.shape[1] == 1 or not x.size:
        return 0.0
    both = 0.5 * (np.mean(x[:, 0] ** 2) + np.mean(x[:, 1] ** 2))
    if both <= 1e-20:
        return 0.0
    return _pow_db(np.mean(_mid(x) ** 2) / both)


def _adapter(func):
    """公共的进出口：转成 float64 的 (n, ch)、不改输入、空信号直接返回。"""

    @functools.wraps(func)
    def wrapped(x, sr, ctx=None, **params):
        x = as2d(x)
        if x.shape[0] == 0:
            return x.copy(), {"applied": False, "note": "空信号"}
        if x.shape[1] > 2:
            raise ValueError(f"只收单声道或立体声，现在是 {x.shape[1]} 个声道")
        return func(x, int(sr), dict(ctx or {}), **params)

    return wrapped


def _mixdown(x, wet, mix: float):
    return (1.0 - mix) * x + mix * wet


def note_ms(note: str, bpm: float) -> float:
    """音符长度（毫秒）。1/4 = 60000/BPM。"""
    base = note.rstrip("dt")
    num, den = base.split("/")
    ms = 60000.0 / float(bpm) * 4.0 * int(num) / int(den)
    return ms * (1.5 if note.endswith("d") else 2.0 / 3.0 if note.endswith("t") else 1.0)


def _time_from(ctx: dict, note: str, ms: float) -> float:
    if not note:
        return float(ms)
    bpm = ctx.get("bpm")
    if not bpm or float(bpm) <= 0:
        raise ValueError(f"note={note} 要用速度，ctx 里没有 bpm")
    return note_ms(note, float(bpm))


def _safe_hz(freq: float, sr: int) -> float:
    return float(min(max(freq, 1.0), 0.49 * sr))


def rbj_sos(kind: str, freq: float, gain_db: float, q: float, sr: int) -> np.ndarray:
    """RBJ《Audio EQ Cookbook》的双二阶：peak、low_shelf、high_shelf。搁架的 q 按 Q 用（0.707 = 没有过冲）。"""
    a = 10.0 ** (gain_db / 40.0)
    w = 2.0 * math.pi * _safe_hz(freq, sr) / sr
    c, al = math.cos(w), math.sin(w) / (2.0 * max(q, 1e-3))
    if kind == "peak":
        b = (1 + al * a, -2 * c, 1 - al * a)
        d = (1 + al / a, -2 * c, 1 - al / a)
    elif kind in ("low_shelf", "high_shelf"):
        s = 1.0 if kind == "low_shelf" else -1.0
        r = 2.0 * math.sqrt(a) * al
        b = (a * ((a + 1) - s * (a - 1) * c + r), s * 2 * a * ((a - 1) - s * (a + 1) * c),
             a * ((a + 1) - s * (a - 1) * c - r))
        d = ((a + 1) + s * (a - 1) * c + r, -s * 2 * ((a - 1) + s * (a + 1) * c), (a + 1) + s * (a - 1) * c - r)
    else:
        raise ValueError(f"不认识的滤波器: {kind}")
    return np.array([[b[0] / d[0], b[1] / d[0], b[2] / d[0], 1.0, d[1] / d[0], d[2] / d[0]]])


def _band_sos(lf_cut_hz: float, hf_cut_hz: float, sr: int, order: int = 2):
    """高通 + 低通（各 order 阶巴特沃斯）。lf_cut ≤ 0 或 hf_cut 到了奈奎斯特附近就不加那一头；都不加返回 None。"""
    parts = []
    if lf_cut_hz > 0:
        parts.append(signal.butter(order, _safe_hz(lf_cut_hz, sr), "highpass", fs=sr, output="sos"))
    if 0 < hf_cut_hz < 0.45 * sr:
        parts.append(signal.butter(order, hf_cut_hz, "lowpass", fs=sr, output="sos"))
    return np.vstack(parts) if parts else None


def _ring_samples(sos: np.ndarray, n: int, eps: float = 1e-7) -> int:
    """滤波器尾巴衰减到 eps 要多少样本（看离单位圆最近的极点），给零相位滤波留补零长度。"""
    r = max((abs(p) for s in sos for p in np.roots(s[3:])), default=0.0)
    if r <= 0:
        return 16
    if r >= 1:
        return 1 << 20
    return int(min(math.log(eps) / math.log(r) + 16, 1 << 20))


def _zero_phase(sos: np.ndarray, x: np.ndarray) -> np.ndarray:
    """正反各滤一遍（零相位，幅度是平方）。两头补零而不是镜像，任意短的信号都能用；文件外面当成静音。"""
    pad = _ring_samples(sos, x.shape[0])
    z = np.concatenate([x, np.zeros((pad,) + x.shape[1:])], axis=0)
    y = signal.sosfilt(sos, z, axis=0)[::-1]
    y = np.concatenate([y, np.zeros((pad,) + x.shape[1:])], axis=0)
    y = signal.sosfilt(sos, y, axis=0)[::-1]
    return y[pad : pad + x.shape[0]]


def _smooth(x: np.ndarray, n: int) -> np.ndarray:
    """居中滑动平均，奇数长度，边上按重复边值算。"""
    n = int(n) | 1
    return x if n <= 1 else ndimage.uniform_filter1d(x, n, axis=0, mode="nearest")


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """布尔序列里连续为真的段 [(起, 止))。"""
    m = np.concatenate([[0], np.asarray(mask, dtype=np.int8), [0]])
    d = np.diff(m)
    return list(zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()))


# ------------------------------------------------------------------------------------- 分数延时
@functools.lru_cache(maxsize=4)
def _farrow(taps: int = 32, order: int = 7, beta: float = 9.0) -> np.ndarray:
    """分数延时插值核：Kaiser 窗 sinc，每个抽头写成小数部分的多项式（Farrow 1988）。返回 (order+1, taps)。

    多项式在 Chebyshev-Lobatto 节点上插值，节点包含两个端点，所以位置正好是整数时结果就是原样本。
    """
    half = taps // 2
    nodes = -np.cos(np.pi * np.arange(order + 1) / order)  # v = 2·mu − 1，含 −1 和 1
    mu = (nodes + 1.0) / 2.0
    k = np.arange(-half + 1, half + 1)
    t = k[None, :] - mu[:, None]
    win = np.i0(beta * np.sqrt(np.clip(1.0 - (t / half) ** 2, 0.0, None))) / np.i0(beta)
    h = np.sinc(t) * win
    return np.linalg.solve(np.vander(nodes, order + 1, increasing=True), h)


class _Reader:
    """在任意（非整数）位置读一段信号，界外当 0。先 prepare 一段区间，再读落在里面的位置。"""

    def __init__(self, x1: np.ndarray, taps: int = 32):
        self.x, self.n = x1, x1.shape[0]
        self.c = _farrow(taps)
        self.taps, self.half = taps, taps // 2

    def prepare(self, lo: int, hi: int) -> None:
        """准备好读 [lo, hi] 之间的位置（样本号）。"""
        a, b = lo - self.half + 1, hi + self.half + 2
        seg = np.zeros(b - a)
        s, e = max(a, 0), min(b, self.n)
        if e > s:
            seg[s - a : e - a] = self.x[s:e]
        frames = np.ascontiguousarray(np.lib.stride_tricks.sliding_window_view(seg, self.taps))
        self.f = np.ascontiguousarray((frames @ self.c.T).T)
        self.lo = lo

    def read(self, pos: np.ndarray) -> np.ndarray:
        base = np.floor(pos)
        v = 2.0 * (pos - base) - 1.0
        i = base.astype(np.int64) - self.lo
        y = self.f[-1].take(i)
        for row in self.f[-2::-1]:
            y *= v
            y += row.take(i)
        return y


def _mod_read(x1: np.ndarray, delays, max_delay: float, chunk: int = 1 << 16) -> list[np.ndarray]:
    """按时变延时读信号：每个 delays[k](t) 给出样本号 t 处的延时（样本），返回 x(t − d(t))。分块并行，结果和顺序无关。"""
    n = x1.shape[0]
    outs = [np.empty(n) for _ in delays]

    def work(a: int) -> None:
        b = min(a + chunk, n)
        t = np.arange(a, b, dtype=np.float64)
        rd = _Reader(x1)
        rd.prepare(a - int(math.ceil(max_delay)) - 2, b + 2)
        for o, fn in zip(outs, delays):
            o[a:b] = rd.read(t - fn(t))

    with ThreadPoolExecutor(_WORKERS) as ex:
        list(ex.map(work, range(0, n, chunk)))
    return outs


# ------------------------------------------------------------------------------------- 分块卷积
def _fft_conv(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """x (n, ci) 和冲激响应矩阵 h (m, ci, co) 的完整卷积 (n+m−1, co)，重叠相加。"""
    n, ci = x.shape
    m, _, co = h.shape
    total = n + m - 1
    nfft = sfft.next_fast_len(min(total, max(4 * m, 1 << 16)), real=True)
    step = nfft - m + 1
    hf = sfft.rfft(h, nfft, axis=0, workers=_WORKERS)
    y = np.zeros((total, co))
    for s in range(0, n, step):
        xf = sfft.rfft(x[s : s + step], nfft, axis=0, workers=_WORKERS)
        seg = sfft.irfft(np.einsum("fi,fio->fo", xf, hf), nfft, axis=0, workers=_WORKERS)
        e = min(s + nfft, total)
        y[s:e] += seg[: e - s]
    return y


# ------------------------------------------------------------------------------------- STFT
class _Stft:
    """根号汉宁窗、75% 重叠的短时傅里叶分析和重叠相加。增益全为 1 时实测重建误差 −308 dB。

    frames 是帧数；第 k 帧的中心在样本 (k·hop − n/2) 处（前面补了一整窗的零）。
    """

    def __init__(self, x: np.ndarray, sr: int, ms: float = 42.7):
        self.x = x
        self.n = max(256, 1 << int(round(math.log2(sr * ms / 1000.0))))
        self.hop = self.n // 4
        self.win = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.n) / self.n))
        self.frames = (x.shape[0] + self.n) // self.hop + 1
        self.freqs = np.arange(self.n // 2 + 1) * sr / self.n
        self.sr = sr
        self.times = (np.arange(self.frames) * self.hop - self.n / 2) / sr
        self.frame_s = self.hop / sr

    def _spec(self, k0: int, k1: int, ch: int) -> np.ndarray:
        a = k0 * self.hop - self.n
        b = (k1 - 1) * self.hop
        seg = np.zeros(b - a)
        s, e = max(a, 0), min(b, self.x.shape[0])
        if e > s:
            seg[s - a : e - a] = self.x[s:e, ch]
        fr = np.lib.stride_tricks.sliding_window_view(seg, self.n)[:: self.hop] * self.win
        return sfft.rfft(fr, axis=1, workers=_WORKERS)

    def power(self, how: str = "max", block: int = 1024) -> np.ndarray:
        """|X|² 的 (frames, bins) float32；立体声取两边较大的（max）或平均（mean）。"""
        out = np.zeros((self.frames, self.n // 2 + 1), dtype=np.float32)
        ch_n = self.x.shape[1]
        for k in range(0, self.frames, block):
            k1 = min(k + block, self.frames)
            for ch in range(ch_n):
                z = self._spec(k, k1, ch)
                p = (z.real**2 + z.imag**2).astype(np.float32)
                if how == "max":
                    np.maximum(out[k:k1], p, out=out[k:k1])
                else:
                    out[k:k1] += p / ch_n
        return out

    def apply(self, gain=None, extra=None, block: int = 1024) -> np.ndarray:
        """乘上 (frames, bins) 的增益后重建。gain 为 None = 不改。extra(Z, k0) 可以返回另一份谱（频宽修复用）。"""
        n_all = self.x.shape[0]
        y = np.zeros_like(self.x)
        for ch in range(self.x.shape[1]):
            buf = np.zeros((self.frames - 1) * self.hop + self.n)
            for k in range(0, self.frames, block):
                k1 = min(k + block, self.frames)
                z = self._spec(k, k1, ch)
                if extra is not None:
                    z = extra(z, k)
                if gain is not None:
                    z *= gain[k:k1]
                fr = sfft.irfft(z, self.n, axis=1, workers=_WORKERS) * self.win
                for r in range(4):  # 隔 4 帧互不重叠，可以整段相加
                    part = fr[r::4]
                    if part.shape[0]:
                        s = (k + r) * self.hop
                        buf[s : s + part.size] += part.reshape(-1)
            y[:, ch] = 0.5 * buf[self.n : self.n + n_all]  # 汉宁窗 75% 重叠的和恒为 2
        return y


def _ballistics(v: np.ndarray, frame_s: float, up_ms: float, down_ms: float) -> np.ndarray:
    """逐帧的一阶平滑：数值变大时用 up_ms，变小时用 down_ms。v 是 (frames, bins)，就地改。"""
    a = math.exp(-frame_s * 1000.0 / max(up_ms, 1e-3))
    r = math.exp(-frame_s * 1000.0 / max(down_ms, 1e-3))
    a, r = np.float32(a), np.float32(r)
    s = np.zeros_like(v[0])
    for k in range(v.shape[0]):
        cur = v[k]
        co = np.where(cur > s, a, r)
        s = co * s + (1.0 - co) * cur
        v[k] = s
    return v


def _db32(p: np.ndarray) -> np.ndarray:
    return 10.0 * np.log10(np.maximum(p, np.float32(1e-20)))


# ===================================================================================== space：混响
_ROOMS = {
    # lf：1 kHz 以下的衰减时间倍数；build：密度渐入毫秒；t0：尾巴从多少毫秒开始；early：(条数, 起, 止 毫秒, 占尾巴能量比, 每条散开的毫秒)
    "plate": {"lf": 1.10, "build": 4.0, "t0": 0.0, "early": (6, 1.0, 12.0, 0.05, 0.7), "disp": 6.0},
    "room": {"lf": 1.00, "build": 10.0, "t0": 5.0, "early": (10, 3.0, 35.0, 0.45, 0.7), "disp": 0.0},
    "hall": {"lf": 1.20, "build": 45.0, "t0": 15.0, "early": (12, 12.0, 90.0, 0.20, 2.5), "disp": 0.0},
    "chamber": {"lf": 1.05, "build": 15.0, "t0": 6.0, "early": (16, 4.0, 45.0, 0.35, 1.5), "disp": 0.0},
}


def _rt_curve(f, decay_s: float, hf_damp: float, lf: float):
    """各频率的 60 dB 衰减时间：1 kHz 正好是 decay_s；往上按 hf_damp 变短，往下按房间类型变长。"""
    f = np.asarray(f, dtype=np.float64)
    a = 4.0 * hf_damp
    up = decay_s * (1 + a * 0.125**1.5) / (1 + a * (np.maximum(f, 1000.0) / 8000.0) ** 1.5)
    down = decay_s * (1.0 + (lf - 1.0) * np.clip(np.log2(1000.0 / np.maximum(f, 30.0)) / 3.0, 0.0, 1.0))
    return np.where(f >= 1000.0, up, down)


def _pink_energy(h: np.ndarray, sr: int) -> float:
    """冲激响应对粉噪声（20 Hz–20 kHz）的功率增益，h 是 (m,) 或 (m, k)，多列取平均。"""
    nf = sfft.next_fast_len(max(h.shape[0], 8192), real=True)
    p = np.abs(sfft.rfft(h, nf, axis=0)) ** 2
    p = p if p.ndim == 1 else p.mean(axis=1)
    f = np.arange(p.shape[0]) * sr / nf
    m = (f >= 20.0) & (f <= min(20000.0, 0.499 * sr))
    return float(np.sum(p[m] / f[m]) / np.sum(1.0 / f[m]))


def synth_ir(sr: int, kind: str = "plate", decay_s: float = 1.8, hf_damp: float = 0.5, lf_cut_hz: float = 200.0,
             hf_cut_hz: float = 9000.0, width: float = 1.0, early_level: float = 0.0, seed: int = 20261222) -> np.ndarray:
    """合成混响的冲激响应，返回 (m, 2, 2)：[样本, 输入声道, 输出声道]，固定种子。

    板式、房间、厅堂、混响室：分倍频程的高斯噪声各自按指数衰减（Moorer 1979，《About This Reverberation Business》），
    四条通路用互不相关的噪声，再按类型加早期反射和密度渐入。
    弹簧：低于截止频率的弯曲波色散，回声一次比一次拖得开（Parker 与 Bilbao，DAFx 2009；Abel 等，AES 2006），
    在频域里直接写相位 −2π(2k+1)·T·fc·asin(f/fc)，幅度按每个频率走过的时间衰减。
    归一：粉噪声居中（左右相同）送进来，湿声每个声道的功率等于输入的功率。
    """
    rng = np.random.default_rng(int(seed))
    decay_s = max(float(decay_s), 0.05)
    if kind == "spring":
        m = int(sr * (decay_s * 1.25 + 0.1))
        h = _spring_ir(sr, m, decay_s, hf_damp, rng)
    else:
        spec = _ROOMS[kind]
        t0 = spec["t0"] / 1000.0
        m = int(sr * (decay_s * spec["lf"] * 1.25 + t0 + 0.05))
        t = np.arange(m) / sr
        nz = sfft.rfft(rng.standard_normal((m, 4)), axis=0)
        fr = np.maximum(np.arange(nz.shape[0]) * sr / m, 1.0)
        centers = 62.5 * 2.0 ** np.arange(0, 9)
        centers = centers[centers < 0.5 * sr]
        pos = np.clip(np.log2(fr / centers[0]), 0.0, len(centers) - 1.0)
        tail = np.zeros((m, 4))
        for b, fc in enumerate(centers):
            w = np.cos(np.clip(np.abs(pos - b), 0.0, 1.0) * np.pi / 2) ** 2  # 相邻两段相加恒为 1
            on = t0 + spec["disp"] / 1000.0 * math.sqrt(62.5 / fc)  # 板：高频先到
            tt = np.clip(t - on, 0.0, None)
            env = np.exp(-LN1000 * tt / float(_rt_curve(fc, decay_s, hf_damp, spec["lf"])))
            env *= 1.0 - np.exp(-tt / (spec["build"] / 1000.0))
            tail += sfft.irfft(nz * w[:, None], m, axis=0) * env[:, None]
        n_e, e0, e1, share, smear = spec["early"]
        early = np.zeros((m, 4))
        ks = int(sr * smear * 4 / 1000.0)
        for path in range(4):
            cross = path in (1, 2)  # 0=LL 1=LR 2=RL 3=RR
            when = np.sort(rng.uniform(e0, e1, n_e)) + (rng.uniform(0.3, 3.0) if cross else 0.0)
            for w_ms in when:
                i = int(sr * w_ms / 1000.0)
                burst = rng.standard_normal(ks) * np.exp(-np.arange(ks) / (sr * smear / 1000.0))
                burst /= math.sqrt(np.sum(burst**2) + 1e-30)
                e = min(m, i + ks)
                if e > i:
                    early[i:e, path] += burst[: e - i] * rng.choice((-1.0, 1.0)) * (e0 / w_ms) ** 0.7 * (0.6 if cross else 1.0)
        ee, et = np.sum(early**2), np.sum(tail**2)
        if ee > 0:
            early *= math.sqrt(share / (1.0 - share) * et / ee) * db2lin(early_level)
        h = (tail + early).reshape(m, 2, 2)
    sos = _band_sos(lf_cut_hz, hf_cut_hz, sr)
    if sos is not None:
        h = signal.sosfilt(sos, h, axis=0)
    fade = max(1, int(0.05 * m))
    h[-fade:] *= (0.5 + 0.5 * np.cos(np.pi * np.arange(fade) / fade))[:, None, None]
    mid, side = 0.5 * (h[:, :, 0] + h[:, :, 1]), 0.5 * (h[:, :, 0] - h[:, :, 1])
    h = np.stack([mid + width * side, mid - width * side], axis=2)
    e = _pink_energy(h.sum(axis=1), sr)
    return h / math.sqrt(e) if e > 0 else h


def _spring_ir(sr: int, m: int, decay_s: float, hf_damp: float, rng) -> np.ndarray:
    fc = min(4500.0, 0.42 * sr)
    nf = sfft.next_fast_len(2 * m, real=True)
    f = np.arange(nf // 2 + 1) * sr / nf
    u = np.clip(f / fc, 0.0, 0.985)
    stretch = 1.0 / np.sqrt(1.0 - u**2)
    taper = np.where(f < 0.85 * fc, 1.0, np.cos(np.clip((f / fc - 0.85) / 0.13, 0.0, 1.0) * np.pi / 2) ** 2)
    rt = _rt_curve(f, decay_s, hf_damp, 1.0)
    out = np.zeros((m, 4))
    t = np.arange(m) / sr
    for path in range(4):
        spec = np.zeros(nf // 2 + 1, dtype=np.complex128)
        for td in (0.0165, 0.0205):  # 两根弹簧的单程时间
            td = td * (1.0 + 0.03 * rng.uniform(-1, 1))
            q = np.exp(-LN1000 * td * stretch / rt - 2j * np.pi * td * fc * np.arcsin(u))
            spec += q / (1.0 + q * q)  # 第 k 次回声是 (−1)^k·q^(2k+1)，几何级数直接求和
        chirp = sfft.irfft(spec * taper, nf)[:m]
        noise = sfft.irfft(sfft.rfft(rng.standard_normal(m), nf) * taper, nf)[:m] * np.exp(-LN1000 * t / decay_s)
        noise *= np.clip(t / 0.02, 0.0, 1.0)
        noise *= db2lin(-12.0) * math.sqrt(np.sum(chirp**2) / (np.sum(noise**2) + 1e-30))
        out[:, path] = chirp + noise
    return out.reshape(m, 2, 2)


def rt60_from_ir(h, sr: int, freq: float | None = 1000.0) -> float | None:
    """由冲激响应量 60 dB 衰减时间：Schroeder 反向积分（JASA 1965），取 −5 到 −35 dB 拟合再乘 2（T30）。

    freq 给了就先滤出那个倍频程；None = 全频带。量不出来返回 None。
    """
    h = np.asarray(h, dtype=np.float64).reshape(np.asarray(h).shape[0], -1)
    if freq:
        lo, hi = freq / math.sqrt(2), min(freq * math.sqrt(2), 0.49 * sr)
        h = _zero_phase(signal.butter(3, [lo, hi], "bandpass", fs=sr, output="sos"), h)
    e = np.cumsum(np.sum(h**2, axis=1)[::-1])[::-1]
    if e[0] <= 0:
        return None
    d = 10.0 * np.log10(np.maximum(e / e[0], 1e-12))
    i0, i1 = int(np.argmax(d <= -5.0)), int(np.argmax(d <= -35.0))
    if i1 <= i0 + 8:
        return None
    slope = np.polyfit(np.arange(i0, i1) / sr, d[i0:i1], 1)[0]
    return float(-60.0 / slope) if slope < 0 else None


def _reverb_wet(x: np.ndarray, h: np.ndarray, pre: int) -> tuple[np.ndarray, float]:
    """卷积、预延时、截到原长。返回 (湿声, 截掉的能量占比 dB)。"""
    n = x.shape[0]
    if x.shape[1] == 1:
        h = h.sum(axis=1)[:, None, :1]  # 单声道文件：左右同样送进去，取左边的输出
    full = _fft_conv(x, h)
    wet = np.zeros_like(x)
    if pre < n:
        wet[pre:] = full[: n - pre]
    total = float(np.sum(full**2))
    cut = float(np.sum(full[max(n - pre, 0) :] ** 2))
    return wet, (_pow_db(cut / total) if total > 0 and cut > 0 else -200.0)


@_adapter
def reverb(x, sr, ctx, kind="plate", decay_s=1.8, predelay_ms=20.0, hf_damp=0.5, lf_cut_hz=200.0, hf_cut_hz=9000.0,
           width=1.0, early_level=0.0, mix=0.2, seed=20261222):
    h = synth_ir(sr, kind, decay_s, hf_damp, lf_cut_hz, hf_cut_hz, width, early_level, seed)
    pre = int(round(predelay_ms * sr / 1000.0))
    wet, cut = _reverb_wet(x, h, pre)
    rt = rt60_from_ir(h, sr, 1000.0)
    info = {"rt60_1k_s": _f(rt) if rt else None, "ir_s": _f(h.shape[0] / sr), "predelay_samples": pre,
            "wet_level_db": _f(_level_db(wet), 2), "dry_level_db": _f(_level_db(x), 2),
            "wet_mono_fold_db": _f(mono_fold_db(wet), 2), "tail_cut_db": _f(cut, 1)}
    if kind == "spring":
        info["note"] = "弹簧没有单独的早期反射，early_level 不起作用"
    return _mixdown(x, wet, mix), info


@_adapter
def ir_reverb(x, sr, ctx, path="", mix=0.2, predelay_ms=0.0, gain_db=0.0, normalize=True, trim_onset=True,
              lf_cut_hz=0.0, hf_cut_hz=0.0, max_s=12.0):
    import soundfile as sf

    if not path:
        raise ValueError("ir_reverb 要给 path（冲激响应 WAV）")
    p = Path(str(path))
    if not p.is_file():
        raise ValueError(f"找不到冲激响应文件: {p}")
    ir, ir_sr = sf.read(str(p), dtype="float64", always_2d=True)
    if ir_sr != sr:
        raise ValueError(f"冲激响应是 {ir_sr} Hz，素材是 {sr} Hz；不重采样，请换同采样率的冲激响应")
    if ir.shape[1] not in (1, 2, 4):
        raise ValueError(f"冲激响应要是 1、2 或 4 个声道（4 个按 左入左出、左入右出、右入左出、右入右出 排），现在是 {ir.shape[1]}")
    peak = float(np.max(np.abs(ir))) if ir.size else 0.0
    if peak <= 0 or not np.all(np.isfinite(ir)):
        raise ValueError("冲激响应是空的、全静音，或者有非有限数")
    onset = 0
    if trim_onset:
        onset = int(np.argmax(np.max(np.abs(ir), axis=1) >= peak * db2lin(-40.0)))
        ir = ir[onset:]
    limit = int(max_s * sr)
    truncated = ir.shape[0] > limit
    if truncated:
        ir = ir[:limit].copy()
        fade = max(1, int(0.05 * limit))
        ir[-fade:] *= (0.5 + 0.5 * np.cos(np.pi * np.arange(fade) / fade))[:, None]
    h = np.zeros((ir.shape[0], 2, 2))
    if ir.shape[1] == 4:
        h[:] = ir.reshape(-1, 2, 2)
    else:
        h[:, 0, 0], h[:, 1, 1] = ir[:, 0], ir[:, -1]
    sos = _band_sos(lf_cut_hz, hf_cut_hz, sr)
    if sos is not None:
        h = signal.sosfilt(sos, h, axis=0)
    if normalize:
        e = _pink_energy(h.sum(axis=1), sr)
        h = h / math.sqrt(e) if e > 0 else h
    h = h * db2lin(gain_db)
    pre = int(round(predelay_ms * sr / 1000.0))
    wet, cut = _reverb_wet(x, h, pre)
    rt = rt60_from_ir(h, sr, 1000.0)
    return _mixdown(x, wet, mix), {
        "ir_file": p.name, "ir_channels": int(ir.shape[1]), "ir_s": _f(ir.shape[0] / sr), "ir_truncated": truncated,
        "onset_trimmed_ms": _f(onset * 1000.0 / sr), "rt60_1k_s": _f(rt) if rt else None, "predelay_samples": pre,
        "wet_level_db": _f(_level_db(wet), 2), "dry_level_db": _f(_level_db(x), 2), "tail_cut_db": _f(cut, 1)}


# ===================================================================================== space：延迟
def _echo(x: np.ndarray, d: tuple[int, int], fb: float, sos, pingpong: bool = False, drive: float = 0.0,
          wobble=None) -> np.ndarray:
    """带反馈的延迟线，返回纯湿声。反馈环里先滤波、再（可选）轻饱和，所以第 k 次回声滤了 k 遍。

    按“块长 ≤ 最短延时”分块：一块里要读的延迟线全是已经写好的，块内可以整段算，结果和逐样本递归完全一样。
    wobble(t, ch) 给出延时的抖动（样本），用四点三次插值读。
    """
    n, ch = x.shape
    lead = max(d) + 4
    line = np.zeros((lead + n, ch))
    wet = np.zeros((n, ch))
    zi = np.zeros((sos.shape[0], 2, ch)) if sos is not None else None
    if pingpong:
        src = np.zeros_like(x)
        src[:, 0] = _mid(x)
    else:
        src = x
    slack = 0
    if wobble is not None:
        slack = int(math.ceil(wobble.depth)) + 3
    block = max(1, min(d[:ch]) - slack)
    g = db2lin(drive)
    for s in range(0, n, block):
        e = min(s + block, n)
        tap = np.empty((e - s, ch))
        for c in range(ch):
            if wobble is None:
                tap[:, c] = line[lead + s - d[c] : lead + e - d[c], c]
            else:
                t = np.arange(s, e, dtype=np.float64)
                p = np.maximum(t - d[c] - wobble(t, c), -lead + 1.0) + lead
                i = p.astype(np.int64)
                u = p - i
                ln = line[:, c]
                ym, y0, y1, y2 = ln[i - 1], ln[i], ln[i + 1], ln[i + 2]
                tap[:, c] = (-u * (u - 1) * (u - 2) / 6 * ym + (u + 1) * (u - 1) * (u - 2) / 2 * y0
                             - (u + 1) * u * (u - 2) / 2 * y1 + (u + 1) * u * (u - 1) / 6 * y2)
        if sos is not None:
            tap, zi = signal.sosfilt(sos, tap, axis=0, zi=zi)
        if drive > 0:
            tap = np.tanh(g * tap) / g
        wet[s:e] = tap
        line[lead + s : lead + e] = src[s:e] + fb * (tap[:, ::-1] if pingpong else tap)
    return wet


def _duck_gain(dry: np.ndarray, sr: int, duck_db: float) -> np.ndarray:
    """干声响的时候把回声压下去：电平在活动段 95% 分位往下 24 dB 开始，到 −12 dB 压满；放开约 250 ms。"""
    p = np.max(dry**2, axis=1)
    env = signal.lfilter([1 - math.exp(-1 / (0.010 * sr))], [1, -math.exp(-1 / (0.010 * sr))], p)
    lv = 10 * np.log10(np.maximum(env, 1e-20))
    top = float(np.percentile(lv[:: max(1, sr // 200)], 95))
    if top < -90:
        return np.ones(dry.shape[0])
    amt = np.clip((lv - (top - 24.0)) / 12.0, 0.0, 1.0)
    g = release_pass(10 ** (-duck_db * amt / 20.0), math.exp(-1.0 / (0.250 * sr)))
    return _smooth(g, int(0.005 * sr))


def _delay_info(x, wet, d, sr, note, extra=None):
    info = {"delay_ms": [_f(v * 1000.0 / sr) for v in d[: x.shape[1]]], "delay_samples": [int(v) for v in d[: x.shape[1]]],
            "wet_level_db": _f(_level_db(wet), 2), "dry_level_db": _f(_level_db(x), 2)}
    if note:
        info["note_value"] = note
    if x.shape[1] == 2:
        info["wet_mono_fold_db"] = _f(mono_fold_db(wet), 2)
    info.update(extra or {})
    return info


def _delay_samples(ms: float, spread_ms: float, sr: int) -> tuple[int, int]:
    a = max(1, int(round(ms * sr / 1000.0)))
    b = max(1, int(round((ms + spread_ms) * sr / 1000.0)))
    return a, b


@_adapter
def delay(x, sr, ctx, time_ms=350.0, note="", feedback=0.25, lf_cut_hz=250.0, hf_cut_hz=5000.0, spread_ms=0.0,
          ping_pong=False, duck_db=0.0, mix=0.2):
    ms = _time_from(ctx, note, time_ms)
    d = _delay_samples(ms, spread_ms if x.shape[1] == 2 else 0.0, sr)
    pp = bool(ping_pong) and x.shape[1] == 2
    wet = _echo(x, d, feedback, _band_sos(lf_cut_hz, hf_cut_hz, sr), pp)
    extra = {"ping_pong": pp}
    if ping_pong and not pp:
        extra["note"] = "单声道文件没有乒乓，按普通延迟做"
    if duck_db > 0:
        g = _duck_gain(x, sr, duck_db)
        wet = wet * g[:, None]
        extra["duck_max_db"] = _f(-20 * math.log10(max(float(g.min()), 1e-6)), 2)
    if feedback > 0:
        extra["repeats_to_minus60"] = int(math.ceil(60.0 / (-20.0 * math.log10(feedback)))) if feedback < 1 else None
    return _mixdown(x, wet, mix), _delay_info(x, wet, d, sr, note, extra)


@_adapter
def slapback(x, sr, ctx, time_ms=110.0, spread_ms=0.0, lf_cut_hz=200.0, hf_cut_hz=5000.0, mix=0.2):
    d = _delay_samples(time_ms, spread_ms if x.shape[1] == 2 else 0.0, sr)
    wet = _echo(x, d, 0.0, _band_sos(lf_cut_hz, hf_cut_hz, sr))
    return _mixdown(x, wet, mix), _delay_info(x, wet, d, sr, "")


class _Wobble:
    """磁带走带不稳：一个慢的抖（wow）和一个快的颤（flutter），相位由种子定，左右共用同一根轴所以相位相同。

    速度偏差的峰值 c 音分、频率 f 时，延时的摆幅 = (2^(c/1200) − 1)·sr/(2πf) 个样本。
    """

    def __init__(self, sr: int, wow_cents: float, flutter_cents: float, seed: int):
        rng = np.random.default_rng(int(seed))
        self.parts = []
        for cents, hz in ((wow_cents * 0.7, 0.55), (wow_cents * 0.3, 0.83), (flutter_cents, 7.3)):
            amp = (2.0 ** (cents / 1200.0) - 1.0) * sr / (2 * math.pi * hz)
            self.parts.append((amp, 2 * math.pi * hz / sr, float(rng.uniform(0, 2 * math.pi))))
        self.depth = sum(p[0] for p in self.parts)

    def __call__(self, t, ch=0):
        return sum(a * np.sin(w * t + p) for a, w, p in self.parts if a > 0) if self.depth > 0 else np.zeros_like(t)


@_adapter
def tape_echo(x, sr, ctx, time_ms=320.0, note="", feedback=0.35, drive_db=6.0, wow_cents=6.0, flutter_cents=2.0,
              lf_cut_hz=150.0, hf_cut_hz=4000.0, mix=0.2, seed=20261222):
    ms = _time_from(ctx, note, time_ms)
    d = _delay_samples(ms, 0.0, sr)
    wob = _Wobble(sr, wow_cents, flutter_cents, seed)
    if d[0] <= 2 * wob.depth + 8:
        raise ValueError(f"延时 {ms:.1f} ms 太短，装不下这么大的抖动（±{wob.depth * 1000 / sr:.1f} ms）")
    wet = _echo(x, d, feedback, _band_sos(lf_cut_hz, hf_cut_hz, sr), False, drive_db, wob)
    return _mixdown(x, wet, mix), _delay_info(x, wet, d, sr, note, {"wobble_max_ms": _f(wob.depth * 1000.0 / sr)})


# ===================================================================================== mod
def _rate_from(ctx: dict, note: str, rate_hz: float) -> float:
    return 1000.0 / _time_from(ctx, note, 0.0) if note else float(rate_hz)


@_adapter
def chorus(x, sr, ctx, rate_hz=0.6, note="", depth_ms=2.0, delay_ms=14.0, voices=3, width=1.0, lf_cut_hz=150.0, mix=0.35):
    """合唱：几条慢慢摆动的短延时相加（Dattorro《Effect Design, Part 2》，JAES 1997）。每条的相位错开，左右再错四分之一圈。"""
    rate = _rate_from(ctx, note, rate_hz)
    voices = max(1, int(voices))
    base = delay_ms * sr / 1000.0
    dep = min(depth_ms * sr / 1000.0, max(base - 1.0, 0.0))
    w = 2 * math.pi * rate / sr
    n, ch = x.shape
    wet = np.zeros_like(x)
    src = x if lf_cut_hz <= 0 else signal.sosfilt(_band_sos(lf_cut_hz, 0.0, sr), x, axis=0)
    for c in range(ch):
        fns = []
        for v in range(voices):
            ph = 2 * math.pi * v / voices + (math.pi / 2 * width if c == 1 else 0.0)
            b = base * (1.0 + 0.13 * v)
            fns.append(lambda t, b=b, ph=ph: b + dep * np.sin(w * t + ph))
        for o in _mod_read(src[:, c], fns, base * (1 + 0.13 * voices) + dep):
            wet[:, c] += o
    wet /= math.sqrt(voices)
    y = _mixdown(x, wet, mix)
    return y, {"rate_hz": _f(rate, 4), "peak_detune_cents": _f(1200 * math.log2(1 + 2 * math.pi * rate * dep / sr), 2),
               "mono_fold_before_db": _f(mono_fold_db(x), 2), "mono_fold_after_db": _f(mono_fold_db(y), 2)}


@_adapter
def flanger(x, sr, ctx, rate_hz=0.25, note="", delay_ms=1.0, depth_ms=2.5, feedback=0.4, width=0.5, mix=0.5):
    """镶边：很短的摆动延时加反馈。

    反馈不能分块递归（延时只有几十个样本），改用等价的展开：第 k 次回声读的位置是
    p₀=t，p_k = p_{k−1} − d(p_{k−1})，增益 fb^(k−1)。d 是已知的正弦，所以这个展开就是递归式本身，截到 −60 dB。
    """
    rate = _rate_from(ctx, note, rate_hz)
    w = 2 * math.pi * rate / sr
    lo, dep = max(delay_ms * sr / 1000.0, 1.0), depth_ms * sr / 1000.0
    fb = float(feedback)
    reps = 1 if abs(fb) < 1e-3 else int(math.ceil(-60.0 / (20 * math.log10(abs(fb)))))
    n, ch = x.shape
    wet = np.zeros_like(x)
    chunk = 1 << 16
    for c in range(ch):
        ph = math.pi * width if c == 1 else 0.0
        maxd = int(math.ceil(reps * (lo + dep))) + 2

        def work(a, c=c, ph=ph):
            b = min(a + chunk, n)
            p = np.arange(a, b, dtype=np.float64)
            rd = _Reader(x[:, c])
            rd.prepare(a - maxd, b + 2)
            acc, g = np.zeros(b - a), 1.0
            for _ in range(reps):
                p = p - (lo + dep * (0.5 - 0.5 * np.cos(w * p + ph)))
                acc += g * rd.read(p)
                g *= fb
            wet[a:b, c] = acc

        with ThreadPoolExecutor(_WORKERS) as ex:
            list(ex.map(work, range(0, n, chunk)))
    y = _mixdown(x, wet, mix)
    return y, {"rate_hz": _f(rate, 4), "delay_range_ms": [_f(lo * 1000 / sr), _f((lo + dep) * 1000 / sr)], "echoes": reps,
               "mono_fold_before_db": _f(mono_fold_db(x), 2), "mono_fold_after_db": _f(mono_fold_db(y), 2)}


def _phaser_sos(freq: float, stages: int, fb: float, sr: int) -> np.ndarray:
    """stages 个一阶全通级联、外加反馈 fb 的闭环滤波器，直接解出极点写成双二阶。

    一阶全通 A(z) = (a + z⁻¹)/(1 + a·z⁻¹)，相移到 90° 的频率是 freq；闭环 A^N/(1 − fb·A^N)。
    极点满足 A = w，w^N = 1/fb，所以 z⁻¹ = (w − a)/(1 − a·w)，每个都有闭式解，不用对高次多项式求根。
    """
    t = math.tan(math.pi * _safe_hz(freq, sr) / sr)
    a = (t - 1.0) / (t + 1.0)
    a = a if abs(a) > 1e-4 else 1e-4  # 正好在四分之一采样率时零点跑到无穷远，偏一点点避开
    zeros = np.full(stages, -1.0 / a)
    k = np.arange(stages)
    if abs(fb) < 1e-6:
        poles = np.full(stages, -a, dtype=np.complex128)
        gain = a**stages
    else:
        w = abs(fb) ** (-1.0 / stages) * np.exp(1j * (2 * np.pi * k + (np.pi if fb < 0 else 0.0)) / stages)
        p = (1 - a * w) / (w - a)
        flat, up = np.abs(w.imag) < 1e-9 * np.abs(w), w.imag > 1e-9 * np.abs(w)
        poles = np.concatenate([p[flat].real, p[up], np.conj(p[up])])  # 共轭对写成严格共轭，否则配对会因为舍入失败
        gain = a**stages / (1 - fb * a**stages)
    return signal.zpk2sos(zeros, poles, gain)


@_adapter
def phaser(x, sr, ctx, rate_hz=0.3, note="", freq_lo_hz=300.0, freq_hi_hz=2400.0, stages=4, feedback=0.3, width=0.25, mix=0.5):
    """移相：全通级联，陷波随低频振荡器来回扫（J. O. Smith，《An Allpass Approach to Digital Phasing and Flanging》，1984）。

    时变的递归滤波没法整段算，所以把扫频范围按每倍频程 8 档（反馈大时 16 或 24 档）分成若干个固定滤波器，整段滤完再按
    扫描位置在相邻两档之间线性过渡。和逐样本更新系数的参考比（4 级、扫频 0.8 Hz 以内）：反馈 0.6 以下误差低于 −46 dB、
    频谱差 0.2 dB 以内；反馈到 ±0.9 时共振峰比档距还窄，频谱最多差 3.5 dB。扫到 4 Hz 误差再大 8 dB 左右。
    """
    rate = _rate_from(ctx, note, rate_hz)
    stages = max(2, int(stages) // 2 * 2)
    lo, hi = sorted((_safe_hz(freq_lo_hz, sr), _safe_hz(freq_hi_hz, sr)))
    octs = math.log2(hi / lo)
    per_oct = 8 if abs(feedback) <= 0.4 else 16 if abs(feedback) <= 0.7 else 24
    count = max(2, int(math.ceil(octs * per_oct)) + 1)
    n, ch = x.shape
    t = np.arange(n)
    pos = np.stack([(0.5 - 0.5 * np.cos(2 * np.pi * rate / sr * t + (math.pi * width if c == 1 else 0.0))) * (count - 1)
                    for c in range(ch)], axis=1)

    def work(j):
        sos = _phaser_sos(lo * 2 ** (octs * j / (count - 1)), stages, feedback, sr)
        return signal.sosfilt(sos, x, axis=0) * np.clip(1.0 - np.abs(pos - j), 0.0, None)

    wet = np.zeros_like(x)
    with ThreadPoolExecutor(min(_WORKERS, 6)) as ex:
        for s in range(0, count, 6):  # 分批，免得内存里同时放太多整段
            for part in ex.map(work, range(s, min(s + 6, count))):
                wet += part
    y = _mixdown(x, wet, mix)
    return y, {"rate_hz": _f(rate, 4), "sweep_hz": [_f(lo, 1), _f(hi, 1)], "filters": count,
               "mono_fold_before_db": _f(mono_fold_db(x), 2), "mono_fold_after_db": _f(mono_fold_db(y), 2)}


def _lfo(t, rate: float, sr: int, shape: str, ph: float = 0.0):
    s = np.sin(2 * np.pi * rate / sr * t + ph)
    if shape == "triangle":
        return 2 / np.pi * np.arcsin(s)
    if shape == "square":  # 圆角方波，免得开关处咔哒
        return np.tanh(6.0 * s) / math.tanh(6.0)
    return s


@_adapter
def tremolo(x, sr, ctx, rate_hz=5.0, note="", depth=0.4, shape="sine", stereo_phase_deg=0.0):
    """颤音（音量）：增益在 1 和 1 − depth 之间来回。没有延时。"""
    rate = _rate_from(ctx, note, rate_hz)
    t = np.arange(x.shape[0])
    ph = [0.0, math.radians(stereo_phase_deg)]
    g = np.stack([1.0 - depth * (0.5 - 0.5 * _lfo(t, rate, sr, shape, ph[c] + math.pi / 2)) for c in range(x.shape[1])], axis=1)
    y = x * g
    return y, {"rate_hz": _f(rate, 4), "gain_range_db": [_f(20 * math.log10(max(1 - depth, 1e-6)), 2), 0.0],
               "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


@_adapter
def auto_pan(x, sr, ctx, rate_hz=0.5, note="", depth=0.5, shape="sine"):
    """自动声像：等功率，左右增益平方和恒为 2。立体声素材按平衡处理（一边升一边降）。"""
    if x.shape[1] == 1:
        return x.copy(), {"applied": False, "note": "单声道文件没有声像，原样返回"}
    rate = _rate_from(ctx, note, rate_hz)
    th = np.pi / 4 * (1.0 + depth * _lfo(np.arange(x.shape[0]), rate, sr, shape))
    y = x * (math.sqrt(2.0) * np.stack([np.cos(th), np.sin(th)], axis=1))
    return y, {"rate_hz": _f(rate, 4), "mono_fold_before_db": _f(mono_fold_db(x), 2),
               "mono_fold_after_db": _f(mono_fold_db(y), 2)}


def _detune_path(x1: np.ndarray, sr: int, cents: float, base: float, span: float) -> list[tuple[int, int, float]]:
    """微移调的读取计划：延时按固定斜率慢慢变，走到边界就跳回去。跳多远由波形互相关定，让接缝两边对得上。

    返回 [(起, 止, 起点处的延时)]，单位样本。±9 音分时每秒只漂 5 ms 左右，所以几秒才跳一次。
    """
    slope = 1.0 - 2.0 ** (cents / 1200.0)  # 每个样本延时变多少；升调时为负
    n = x1.shape[0]
    if abs(slope) < 1e-9:
        return [(0, n, base + span / 2)]
    step = max(1, int(sr // 16000))
    out, s = [], 0
    d = base + (span if slope < 0 else 0.0)
    win = int(0.012 * sr)
    while s < n:
        edge = base if slope < 0 else base + span
        run = int(max((edge - d) / slope, sr * 0.05))
        e = min(n, s + run)
        out.append((s, e, d))
        d_end = d + slope * (e - s)
        s = e
        if s >= n:
            break
        best, goal = None, d_end + (span if slope < 0 else -span)
        a, b = s - win, s + win
        i = np.arange(a, b, step)
        ref_i = i - int(round(d_end))
        if ref_i[0] >= 0 and b < n:
            ref = x1[ref_i]
            lags = np.arange(0, int(span * 0.6), step)  # 在目标附近找最像的位置
            cand = goal - np.sign(goal - d_end) * lags
            idx = i[None, :] - np.round(cand).astype(np.int64)[:, None]
            ok = (idx[:, 0] >= 0) & (idx[:, -1] < n)
            if ok.any() and np.any(ref):
                m = x1[np.clip(idx, 0, n - 1)]
                score = (m @ ref) / (np.sqrt(np.sum(m**2, axis=1)) + 1e-12)
                score[~ok] = -np.inf
                c0 = int(np.round(cand[int(np.argmax(score))]))
                i = np.arange(a, b)
                fine = np.arange(c0 - step, c0 + step + 1)
                near = x1[np.clip(i[None, :] - fine[:, None], 0, n - 1)]
                score = (near @ x1[np.clip(i - int(round(d_end)), 0, n - 1)]) / (np.sqrt(np.sum(near**2, axis=1)) + 1e-12)
                best = float(fine[int(np.argmax(score))] + (d_end - round(d_end)))
        d = best if best is not None else goal
    return out


@_adapter
def doubler(x, sr, ctx, detune_cents=7.0, delay_ms=12.0, spread_ms=5.0, mode="detune", lf_cut_hz=200.0, hf_cut_hz=8000.0,
            level_db=-10.0, width=1.0, wet_only=False, seed=20261222):
    """叠声：取中间声道复制两份，一份微微升、一份微微降，各延时一点，分到左右。

    detune：固定移调（延时匀速漂移，走到头按互相关找接口跳回去，20 ms 交叉淡化），硬件微移调机的做法。
    drift：延时慢慢地不规则摆动，峰值偏移 detune_cents，没有接缝。
    """
    n, ch = x.shape
    src = _mid(x)
    sos = _band_sos(lf_cut_hz, hf_cut_hz, sr)
    if sos is not None:
        src = signal.sosfilt(sos, src)
    voices, splices = [], 0
    for k, (sign, ms) in enumerate(((1.0, delay_ms), (-1.0, delay_ms + spread_ms))):
        base = ms * sr / 1000.0
        if mode == "drift":
            rng = np.random.default_rng(int(seed) + k)
            fs, phs = np.array([0.31, 0.53, 0.89]), rng.uniform(0, 2 * np.pi, 3)
            amps = (2.0 ** (detune_cents / 3 / 1200.0) - 1.0) * sr / (2 * np.pi * fs)
            amps *= min(1.0, 0.9 * base / amps.sum()) if amps.sum() > 0 else 1.0

            def fn(t, amps=amps, fs=fs, phs=phs, base=base):
                return base + sum(a * np.sin(2 * np.pi * f / sr * t + p) for a, f, p in zip(amps, fs, phs))

            voices.append(_mod_read(src, [fn], base + amps.sum())[0])
            continue
        span = min(0.010 * sr, 1.6 * base)
        plan = _detune_path(src, sr, sign * detune_cents, base - span / 2, span)
        splices += len(plan) - 1
        slope = 1.0 - 2.0 ** (sign * detune_cents / 1200.0)
        out = np.zeros(n)
        xf = int(0.020 * sr)
        rd = _Reader(src)
        for j, (s, e, d) in enumerate(plan):
            s0, e0 = (s if j == 0 else s - xf // 2), (e if j == len(plan) - 1 else min(n, e + xf - xf // 2))
            s0 = max(0, s0)
            for a in range(s0, e0, 1 << 16):
                b = min(a + (1 << 16), e0)
                t = np.arange(a, b, dtype=np.float64)
                p = t - (d + slope * (t - s))
                rd.prepare(int(p.min()) - 2, int(p.max()) + 2)
                g = np.ones(b - a)
                if j > 0:
                    g *= np.clip((t - (s - xf // 2)) / xf, 0.0, 1.0)
                if j < len(plan) - 1:
                    g *= 1.0 - np.clip((t - (e - xf // 2)) / xf, 0.0, 1.0)
                out[a:b] += g * rd.read(p)
        voices.append(out)
    a, b = voices
    if ch == 1:
        wet = ((a + b) / math.sqrt(2.0))[:, None]
    else:
        m, s = 0.5 * (a + b), 0.5 * (a - b)
        wet = np.stack([m + width * s, m - width * s], axis=1)
    wet *= db2lin(level_db)
    y = wet if wet_only else x + wet
    info = {"splices": splices, "mono_fold_before_db": _f(mono_fold_db(x), 2), "mono_fold_after_db": _f(mono_fold_db(y), 2),
            "level_change_db": _f(_level_db(y) - _level_db(x), 2)}
    if ch == 2:
        info["mono_level_change_db"] = _f(_level_db(_mid(y)) - _level_db(_mid(x)), 2)
    else:
        info["note"] = "单声道文件：两份叠声混在一起，没有左右"
    return y, info


# ===================================================================================== stereo
_MONO_NOTE = {"applied": False, "note": "单声道文件没有侧声道，原样返回（要铺宽先复制成两个声道）"}


def _ms(x):
    return 0.5 * (x[:, 0] + x[:, 1]), 0.5 * (x[:, 0] - x[:, 1])


def _lr(m, s):
    return np.stack([m + s, m - s], axis=1)


def _sm_db(m, s):
    pm, ps = float(np.mean(m**2)), float(np.mean(s**2))
    return _f(_pow_db(ps / pm), 2) if pm > 1e-20 and ps > 0 else None


@_adapter
def ms_width(x, sr, ctx, width=1.0):
    """宽度：只把侧声道乘上 width，中间声道不动，所以单声道和（L+R）不变。"""
    if x.shape[1] == 1:
        return x.copy(), dict(_MONO_NOTE)
    m, s = _ms(x)
    y = _lr(m, width * s)
    return y, {"side_mid_before_db": _sm_db(m, s), "side_mid_after_db": _sm_db(m, width * s),
               "mono_fold_after_db": _f(mono_fold_db(y), 2), "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


@_adapter
def mid_side_gain(x, sr, ctx, mid_db=0.0, side_db=0.0):
    """中间和侧声道各给一个增益。−60 dB 当静音。"""
    if x.shape[1] == 1:
        return x * (0.0 if mid_db <= -60 else db2lin(mid_db)), {"note": "单声道文件只有中间声道，只用 mid_db"}
    m, s = _ms(x)
    gm, gs = (0.0 if g <= -60 else db2lin(g) for g in (mid_db, side_db))
    y = _lr(gm * m, gs * s)
    return y, {"side_mid_before_db": _sm_db(m, s), "side_mid_after_db": _sm_db(gm * m, gs * s),
               "mono_fold_after_db": _f(mono_fold_db(y), 2)}


@_adapter
def mono_below(x, sr, ctx, freq_hz=120.0, slope="24"):
    """低频收到中间：侧声道过零相位高通（分频点处 −6 dB），中间声道一个样本都不改，所以单声道和不变、没有相位差。"""
    if x.shape[1] == 1:
        return x.copy(), dict(_MONO_NOTE)
    m, s = _ms(x)
    sos = signal.butter(int(slope) // 12, _safe_hz(freq_hz, sr), "highpass", fs=sr, output="sos")
    s2 = _zero_phase(sos, s)
    y = _lr(m, s2)
    lp = signal.butter(4, _safe_hz(freq_hz * 0.7, sr), "lowpass", fs=sr, output="sos")
    a, b = _zero_phase(lp, x), _zero_phase(lp, y)

    def corr(z):
        d = math.sqrt(float(np.sum(z[:, 0] ** 2)) * float(np.sum(z[:, 1] ** 2)))
        return _f(np.sum(z[:, 0] * z[:, 1]) / d, 4) if d > 1e-12 else None

    return y, {"low_corr_before": corr(a), "low_corr_after": corr(b), "side_mid_before_db": _sm_db(m, s),
               "side_mid_after_db": _sm_db(m, s2), "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


@_adapter
def ms_eq(x, sr, ctx, mid_low_hz=150.0, mid_low_db=0.0, mid_peak_hz=3000.0, mid_peak_db=0.0, mid_peak_q=1.0,
          mid_high_hz=9000.0, mid_high_db=0.0, side_hp_hz=0.0, side_low_hz=200.0, side_low_db=0.0, side_peak_hz=1200.0,
          side_peak_db=0.0, side_peak_q=1.0, side_high_hz=8000.0, side_high_db=0.0, phase="zero"):
    """中间和侧声道各一组 EQ：低搁架、钟形、高搁架，侧声道另有高通。

    phase=zero：正反各滤一遍、每遍一半的 dB，没有相位变化，中间和侧之间不会错位；minimum：普通的双二阶。
    """
    if x.shape[1] == 1:
        m, s = x[:, 0], None
    else:
        m, s = _ms(x)
    zero = phase == "zero"

    def chain(v, bands, hp):
        k = 0.5 if zero else 1.0
        rows = [rbj_sos(kind, f, g * k, q, sr) for kind, f, g, q in bands if abs(g) > 1e-9]
        if hp > 0:
            rows.append(signal.butter(2, _safe_hz(hp, sr), "highpass", fs=sr, output="sos"))
        if not rows:
            return v
        sos = np.vstack(rows)
        return _zero_phase(sos, v) if zero else signal.sosfilt(sos, v)

    m2 = chain(m, [("low_shelf", mid_low_hz, mid_low_db, 0.707), ("peak", mid_peak_hz, mid_peak_db, mid_peak_q),
                   ("high_shelf", mid_high_hz, mid_high_db, 0.707)], 0.0)
    if s is None:
        return m2[:, None].copy(), {"note": "单声道文件只有中间声道，只用 mid_* 的几项"}
    s2 = chain(s, [("low_shelf", side_low_hz, side_low_db, 0.707), ("peak", side_peak_hz, side_peak_db, side_peak_q),
                   ("high_shelf", side_high_hz, side_high_db, 0.707)], side_hp_hz)
    y = _lr(m2, s2)
    return y, {"side_mid_before_db": _sm_db(m, s), "side_mid_after_db": _sm_db(m2, s2),
               "mono_fold_after_db": _f(mono_fold_db(y), 2), "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


@_adapter
def haas(x, sr, ctx, delay_ms=12.0, side="right", level_db=0.0):
    """哈斯展宽：一边晚几毫秒。折成单声道会变成梳状滤波，info 里报第一个谷在哪、单声道掉多少，要不要用由调用方定。"""
    if x.shape[1] == 1:
        return x.copy(), {"applied": False, "note": "单声道文件不能一边延时，原样返回"}
    d = int(round(delay_ms * sr / 1000.0))
    c = 1 if side == "right" else 0
    y = x.copy()
    g = db2lin(level_db)
    y[:, c] = 0.0
    if d < x.shape[0]:
        y[d:, c] = g * x[: x.shape[0] - d, c]
    before, after = _level_db(_mid(x)), _level_db(_mid(y))
    notch = sr / (2.0 * d) if d else None
    depth = 20 * math.log10(max(abs(1 - g), 1e-6) / (1 + g)) if d else 0.0
    return y, {"delay_samples": d, "mono_first_notch_hz": _f(notch, 1) if notch else None,
               "mono_notch_spacing_hz": _f(sr / d, 1) if d else None, "mono_notch_depth_db": _f(max(depth, -120.0), 1),
               "mono_level_change_db": _f(after - before, 2) if before > -150 else None,
               "mono_fold_after_db": _f(mono_fold_db(y), 2),
               "warning": f"折成单声道会有梳状滤波：第一个谷在 {notch:.0f} Hz，之后每隔 {sr / d:.0f} Hz 一个" if d else ""}


@_adapter
def stereoize(x, sr, ctx, width=0.5, method="bands", lf_mono_hz=200.0, bands_per_octave=1.5, decor_ms=12.0, seed=20261222):
    """把单声道内容铺开，左右相加仍等于原来的左右相加。

    中间声道 M 不动，另造一个侧信号 S = width·D(M) 加到原来的侧声道上：L = M + S，R = M − S，所以 L + R = 2M。
    bands：D 是零相位的“一段加一段减”的频响（互补滤波；Lauridsen 1954、Schroeder 1958 的伪立体声思路），
    冲激响应左右对称，实测 99.9% 的能量在 ±4.6 ms 以内（每倍频程 4 段时 ±11 ms）。
    decorrelate：D 是固定种子的短噪声串卷积（时长 decor_ms），左右的细节不同、整体频谱相近。
    lf_mono_hz 以下不铺。
    """
    if x.shape[1] == 1:
        return x.copy(), {"applied": False, "note": "单声道文件只有一个声道，装不下左右；先复制成两个声道再用"}
    m, s = _ms(x)
    n = m.shape[0]
    if method == "bands":
        taps = 4096 if sr < 64000 else 8192
        f = np.arange(taps // 2 + 1) * sr / taps
        g = np.sin(np.pi * bands_per_octave * np.log2(np.maximum(f, 1.0) / 1000.0))
        ramp = np.clip(np.log2(np.maximum(f, 1.0) / max(lf_mono_hz, 1.0)) + 0.5, 0.0, 1.0) if lf_mono_hz > 0 else 1.0
        g = g * ramp
        g[0] = 0.0
        h = np.roll(sfft.irfft(g, taps), taps // 2) * np.hanning(taps + 1)[:-1]
        lat = taps // 2
    else:
        rng = np.random.default_rng(int(seed))
        k = max(16, int(decor_ms * sr / 1000.0))
        h = rng.standard_normal(k) * np.exp(-3.0 * np.arange(k) / k)
        h -= h.mean()
        h /= math.sqrt(np.sum(h**2))
        if lf_mono_hz > 0:
            h = signal.sosfilt(signal.butter(2, _safe_hz(lf_mono_hz, sr), "highpass", fs=sr, output="sos"), np.pad(h, (0, k)))
        lat = 0
    d = _fft_conv(m[:, None], h[:, None, None])[lat : lat + n, 0]
    s2 = s + width * d
    y = _lr(m, s2)
    return y, {"side_mid_before_db": _sm_db(m, s), "side_mid_after_db": _sm_db(m, s2),
               "mono_fold_after_db": _f(mono_fold_db(y), 2), "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


# ===================================================================================== spectral
def _unchanged(x, reason: str, **more):
    return x.copy(), {"applied": False, "note": reason, **more}


@_adapter
def resonance_suppressor(x, sr, ctx, freq_lo_hz=1500.0, freq_hi_hz=14000.0, threshold_db=4.0, amount=0.7, max_cut_db=6.0,
                         attack_ms=15.0, release_ms=120.0, neighbor_hz=350.0, width_oct=1.0):
    """动态压窄峰：逐帧找高过周围包络的频点，只压超出的那部分。

    基线的取法要绕开谐波：人声和乐器的谐波本来就是一串窄峰，不能都当共振。先沿频率取 neighbor_hz 宽的滑动最大值
    （宽过谐波间隔，包络就搭在谐波顶上），再分别在 width_oct 宽和 3 × neighbor_hz 宽的范围里取中位数，两者较高的当
    基线，所以齿音、气声那种一千赫兹以上宽的包不算共振；一个频点比基线高出 threshold_db 以上才算。检测用时间上平滑过的功率，随机起伏不会触发。衰减 = amount × 超出量，不超过 max_cut_db。
    只压不提；没有触发的帧和频点增益是 1。
    """
    st = _Stft(x, sr)
    p = st.power("max")
    k = max(1, int(round(0.030 / st.frame_s)))
    s = _db32(ndimage.uniform_filter1d(p, 2 * k + 1, axis=0, mode="constant"))
    df = sr / st.n
    lo = max(2, int(freq_lo_hz / df))
    hi = min(len(st.freqs) - 1, int(min(freq_hi_hz, 0.48 * sr) / df))
    if hi - lo < 16:
        return _unchanged(x, "处理频段太窄")
    ext_lo, ext_hi = max(1, int(lo / 2 ** (width_oct / 2))), min(len(st.freqs), int(hi * 2 ** (width_oct / 2)) + 1)
    env = ndimage.maximum_filter1d(s[:, ext_lo:ext_hi], max(3, int(neighbor_hz / df)) | 1, axis=1, mode="nearest")
    grid = np.geomspace(ext_lo + 0.5, ext_hi - 1.5, max(8, int(24 * math.log2(ext_hi / ext_lo))))
    idx = np.clip(np.round(grid).astype(int) - ext_lo, 0, env.shape[1] - 1)
    size = max(3, int(24 * width_oct)) | 1
    base = ndimage.median_filter(env[:, idx], size=(1, size), mode="nearest")
    bins = np.arange(lo, hi)
    j = np.clip(np.interp(np.log(bins + 0.0), np.log(grid), np.arange(len(grid))), 0, len(grid) - 1.001)
    j0 = j.astype(int)
    fr = (j - j0).astype(np.float32)
    ref = base[:, j0] * (1 - fr) + base[:, j0 + 1] * fr
    step = max(1, int(neighbor_hz / df / 3))  # 局部基线：三个 neighbor_hz 宽的中位数，跟得上齿音那种几千赫兹宽的包
    near = ndimage.median_filter(env[:, ::step], size=(1, 9), mode="nearest")
    j = np.clip((bins - ext_lo) / step, 0, near.shape[1] - 1.001)
    j0 = j.astype(int)
    fr = (j - j0).astype(np.float32)
    ref = np.maximum(ref, near[:, j0] * (1 - fr) + near[:, j0 + 1] * fr)
    over = s[:, lo:hi] - ref - np.float32(threshold_db)
    loud = s[:, ext_lo:ext_hi].max(axis=1, keepdims=True)
    over[(s[:, lo:hi] < loud - 60) | (s[:, lo:hi] < -60 + 20 * math.log10(st.n / 4))] = 0.0
    cut = np.clip(np.float32(amount) * over, 0.0, np.float32(max_cut_db))
    if not np.any(cut > 0):
        return _unchanged(x, "没有找到高过阈值的窄峰", max_cut_db=0.0)
    cut = ndimage.maximum_filter1d(cut, 3, axis=1, mode="constant")  # 峰的主瓣占 3 个频点，一起压
    cut = _ballistics(cut, st.frame_s, attack_ms, release_ms)
    act = ndimage.maximum_filter1d(cut, 3, axis=1)
    share = (act > 0.5).mean(axis=0)
    top = [int(i) for i in signal.find_peaks(np.pad(share, 1), distance=6)[0] - 1]
    top = sorted(top, key=lambda i: -share[i])[:5]
    gain = np.ones((st.frames, len(st.freqs)), dtype=np.float32)
    gain[:, lo:hi] = 10 ** (-cut / 20)
    y = st.apply(gain)
    return y, {"applied": True, "max_gr_db": _f(cut.max(), 2), "active_frames": _f((cut.max(axis=1) > 0.5).mean(), 4),
               "active_bins": _f((cut > 0.5).mean(), 4), "removed_level_db": _f(_level_db(y - x) - _level_db(x), 1),
               "top_hz": [{"hz": _f(st.freqs[lo + i], 0), "time_share": _f(share[i], 3)} for i in top if share[i] > 0.02]}


@_adapter
def denoise(x, sr, ctx, reduction_db=6.0, noise_start_s=0.0, noise_end_s=0.0, quantile=0.05, knee_db=9.0, min_range_db=30.0,
            attack_ms=8.0, release_ms=80.0):
    """保守的频谱降噪：只把持续的底噪压低 reduction_db，不追求抹干净。目的是音质修复，不是抹掉生成特征。

    底噪谱取自给定的静音段（noise_start_s–noise_end_s），没给就取最安静的 quantile 比例的帧（数字静音不算）。
    最安静的帧和响的帧相差不到 min_range_db 时说明没有像样的静音段，会把音乐当噪声，直接原样返回。
    每个时频点按“平滑后的电平比底噪高多少”定衰减：不高于底噪 3 dB 时压满，高出 3 + knee_db 以上不动（谱减类方法，
    Boll 1979、Berouti 1979；这里用固定的衰减下限和时频平滑来避免“水声”）。
    """
    st = _Stft(x, sr)
    p = st.power("mean")
    fr = p.sum(axis=1)
    lv = _db32(fr) - 20 * math.log10(st.n / 2)  # 折算成均方根 dBFS
    inside = (st.times > 0) & (st.times < x.shape[0] / sr)
    live = inside & (lv > -110)
    if live.sum() < 20:
        return _unchanged(x, "能用的帧太少")
    loud = float(np.percentile(lv[live], 90))
    if noise_end_s > noise_start_s:
        pick = live & (st.times >= noise_start_s) & (st.times <= noise_end_s)
        if pick.sum() < 5:
            return _unchanged(x, "给的静音段里没有够长的非静音内容")
    else:
        pick = live & (lv <= np.percentile(lv[live], 100.0 * quantile))
    quiet = float(np.median(lv[pick]))
    base = {"noise_level_db": _f(quiet, 1), "loud_level_db": _f(loud, 1), "noise_frames": int(pick.sum())}
    if noise_end_s <= noise_start_s and loud - quiet < min_range_db:
        return _unchanged(x, f"最安静的段只比响的段低 {loud - quiet:.0f} dB，没有可靠的底噪可估", **base)
    noise = ndimage.uniform_filter1d(p[pick].mean(axis=0), 5, mode="nearest")
    kt = max(1, int(round(0.025 / st.frame_s)))
    ps = ndimage.uniform_filter(p, size=(2 * kt + 1, 5), mode="nearest")
    snr = _db32(ps) - _db32(noise)[None, :]
    keep = np.clip((snr - 3.0) / np.float32(max(knee_db, 1e-3)), 0.0, 1.0)  # 0 = 压满，1 = 不动
    keep = _ballistics(keep, st.frame_s, attack_ms, release_ms)
    keep = np.maximum(keep, np.pad(keep[1:], ((0, 1), (0, 0))))  # 起音前一帧先放开，不吃字头
    gain = 10 ** (np.float32(-reduction_db / 20) * (1.0 - keep))
    y = st.apply(gain)
    q = np.flatnonzero(pick)
    a = (q * st.hop - st.n // 2).clip(0, x.shape[0] - 1)
    qx = np.concatenate([x[i : i + st.hop] for i in a[:2000]])
    qy = np.concatenate([y[i : i + st.hop] for i in a[:2000]])
    base.update({"applied": True, "noise_drop_db": _f(_level_db(qx) - _level_db(qy), 2),
                 "level_change_db": _f(_level_db(y) - _level_db(x), 3), "removed_level_db": _f(_level_db(y - x) - _level_db(x), 1)})
    return y, base


# ------------------------------------------------------------------------------------- 去咔哒
def _levinson(r: np.ndarray, order: int) -> np.ndarray:
    """一批自相关 (blocks, order+1) 一起解线性预测（Levinson-Durbin），返回 (blocks, order+1)，首项是 1。"""
    b = r.shape[0]
    a = np.zeros((b, order + 1))
    a[:, 0] = 1.0
    err = r[:, 0].copy()
    for i in range(1, order + 1):
        k = -np.einsum("bj,bj->b", a[:, :i], r[:, i:0:-1]) / err
        a[:, 1 : i + 1] += k[:, None] * a[:, i - 1 :: -1][:, :i]
        err *= np.maximum(1.0 - k * k, 1e-12)
    return a


def _lpc_residual(v: np.ndarray, order: int, block: int) -> np.ndarray:
    """分块线性预测的残差：每块用自己居中加窗的两倍长数据求系数。"""
    n = v.shape[0]
    pad = block // 2
    cnt = max(1, int(math.ceil(n / block)))
    z = np.concatenate([np.zeros(pad), v, np.zeros(cnt * block - n + pad + block)])
    fr = np.lib.stride_tricks.sliding_window_view(z, 2 * block)[::block][:cnt] * np.hanning(2 * block)
    sp = np.abs(sfft.rfft(fr, sfft.next_fast_len(2 * block + order + 1, real=True), axis=1, workers=_WORKERS)) ** 2
    r = sfft.irfft(sp, axis=1, workers=_WORKERS)[:, : order + 1].copy()
    r[:, 0] = r[:, 0] * (1 + 1e-9) + 1e-18
    a = _levinson(r, order)
    src = np.concatenate([np.zeros(order), v, np.zeros(cnt * block - n)])
    seg = np.lib.stride_tricks.sliding_window_view(src, block + order)[::block][:cnt]
    nf = sfft.next_fast_len(block + 2 * order, real=True)
    e = sfft.irfft(sfft.rfft(seg, nf, axis=1, workers=_WORKERS) * sfft.rfft(a, nf, axis=1, workers=_WORKERS), nf, axis=1,
                   workers=_WORKERS)
    return e[:, order : order + block].reshape(-1)[:n]


def _ar_fill(v: np.ndarray, i0: int, i1: int, order: int, ctx_len: int, rounds: int = 2) -> np.ndarray:
    """按自回归模型补 [i0, i1) 这几个样本：让整段的预测误差平方和最小（Janssen 等，1986；Godsill 与 Rayner 1998）。"""
    a0, b0 = max(0, i0 - ctx_len), min(v.shape[0], i1 + ctx_len)
    seg = v[a0:b0].copy()
    u0, u1 = i0 - a0, i1 - a0
    left = seg[u0 - 1] if u0 > 0 else (seg[u1] if u1 < seg.shape[0] else 0.0)
    right = seg[u1] if u1 < seg.shape[0] else left
    seg[u0:u1] = np.linspace(left, right, u1 - u0 + 2)[1:-1]
    p = min(order, max(2, (seg.shape[0] - (u1 - u0)) // 3))
    for _ in range(rounds):
        w = seg * np.hanning(seg.shape[0] + 2)[1:-1]
        r = np.array([[float(np.dot(w[: w.shape[0] - k], w[k:])) for k in range(p + 1)]])
        if r[0, 0] <= 1e-20:
            seg[u0:u1] = 0.0
            break
        r[0, 0] *= 1 + 1e-9
        a = _levinson(r, p)[0]
        s, e = max(u0, p), min(seg.shape[0], u1 + p)  # 含未知样本的误差方程
        if e <= s:
            break
        rows = np.arange(s, e)[:, None] - np.arange(p + 1)[None, :]
        c = np.zeros((e - s, u1 - u0))
        hit = (rows >= u0) & (rows < u1)
        ri, ci = np.nonzero(hit)
        c[ri, rows[ri, ci] - u0] = a[ci]
        known = np.where(hit, 0.0, seg[rows]) @ a
        seg[u0:u1] = np.linalg.lstsq(c, -known, rcond=None)[0]
    return seg[u0:u1]


@_adapter
def declick(x, sr, ctx, threshold=12.0, isolation_db=9.0, max_ms=0.5, min_peak_db=-60.0, passes=2, max_repairs=2000):
    """去咔哒：找孤立的短脉冲，用两边的波形补上那几个样本，其余样本一个都不改。

    检测：分块线性预测的残差，某处高过本块残差稳健标准差的 threshold 倍，而且比前后 15 ms 里的残差最大值还高
    isolation_db 以上，长度不超过 max_ms，残差本身不低于 min_peak_db。比前后都高这一条把鼓的起音（后面还有能量）和声带
    脉冲（前后都有同样的脉冲）排除掉；电平下限排除 16 位文件静音段里末位的跳动。
    补完再量一次残差：没压到原来的三分之一以下就往两边各多补几个样本，还不行就还原，不留半截的修补。
    人声的爆破辅音里有 1 ms 左右的尖峰，max_ms 调到 1 以上时会开始误修它们。
    """
    order, block = 24, 2048 if sr < 64000 else 4096
    if x.shape[0] < 8 * order:
        return _unchanged(x, "信号太短", repaired=0)
    y = x.copy()
    limit = max(1, int(max_ms * sr / 1000.0))
    guard, wide = order + limit, int(0.015 * sr)
    spots, skipped = [], 0
    for c in range(x.shape[1]):
        for _ in range(max(1, int(passes))):
            v = y[:, c]
            r = np.abs(_lpc_residual(v, order, block))
            k = int(math.ceil(r.shape[0] / block))
            med = np.array([np.median(r[i * block : (i + 1) * block]) for i in range(k)]) / 0.6745
            med = np.maximum(ndimage.minimum_filter1d(med, 3, mode="nearest"), 1e-9)
            hot = np.flatnonzero(r > np.maximum(threshold * np.repeat(med, block)[: r.shape[0]], db2lin(min_peak_db)))
            if hot.size == 0:
                break
            peaks = [g[int(np.argmax(r[g]))] for g in np.split(hot, np.flatnonzero(np.diff(hot) > guard) + 1)]
            side = ndimage.maximum_filter1d(r, wide, mode="constant")
            found = 0
            for i in peaks:
                l, rr = i - guard - wide // 2 - 1, i + guard + wide // 2 + 1
                near = max(side[l] if l >= 0 else 0.0, side[rr] if rr < r.shape[0] else 0.0)
                if r[i] < near * db2lin(isolation_db):
                    continue
                if len(spots) >= int(max_repairs):
                    skipped += 1
                    continue
                got = _repair_click(v, i, order, limit, guard)
                if got is None:
                    continue
                i0, i1, fill = got
                y[i0:i1, c] = fill
                spots.append({"s": _f(i0 / sr, 4), "samples": int(i1 - i0), "ch": c})
                found += 1
            if not found:
                break
    if not spots:
        return _unchanged(x, "没有找到孤立的咔哒", repaired=0)
    return y, {"applied": True, "repaired": len(spots), "skipped_over_limit": skipped,
               "changed_samples": int(sum(p["samples"] for p in spots)), "spots": spots[:50]}


def _repair_click(v: np.ndarray, i: int, order: int, limit: int, guard: int):
    """找出 i 处的咔哒占了哪几个样本并补上。返回 (起点, 终点, 补好的样本)，修不好返回 None。

    正向残差从开头响到结尾后 order 个样本，反向残差反过来，两个都响的才是真正坏的样本。补完用正向残差验收。
    """
    a, b = max(0, i - 2 * guard - 512), min(v.shape[0], i + 2 * guard + 512)
    seg = v[a:b]
    clean = seg.copy()
    lo, hi = max(0, i - a - guard), min(seg.shape[0], i - a + guard)
    clean[lo:hi] = np.linspace(seg[max(lo - 1, 0)], seg[min(hi, seg.shape[0] - 1)], hi - lo)
    w = clean * np.hanning(clean.shape[0] + 2)[1:-1]
    r = np.array([[float(np.dot(w[: w.shape[0] - k], w[k:])) for k in range(order + 1)]])
    r[0, 0] = r[0, 0] * (1 + 1e-6) + 1e-18
    lp = _levinson(r, order)[0]
    f = np.abs(signal.lfilter(lp, [1.0], seg))
    g = np.abs(signal.lfilter(lp, [1.0], seg[::-1]))[::-1]
    rest = np.ones(seg.shape[0], dtype=bool)
    rest[lo:hi] = False
    rest[:order] = rest[-order:] = False
    if rest.sum() < 32:
        return None
    both = np.minimum(f, g)
    level = max(4.0 * float(np.median(f[rest])) / 0.6745, 0.02 * float(both[lo:hi].max()), 1e-7)
    hot = np.flatnonzero(both[lo:hi] > level) + lo
    if hot.size == 0:
        return None
    i0, i1 = int(hot[0]), int(hot[-1]) + 1
    if i1 - i0 > limit:
        return None
    before = float(f[lo:hi].max())
    for more in (0, 2, 4, 8, 16):  # 平顶的脉冲中间残差小，头尾可能漏掉几个样本
        j0, j1 = max(1, i0 - more), min(seg.shape[0] - 1, i1 + more)
        fixed = seg.copy()
        fixed[j0:j1] = _ar_fill(v, j0 + a, j1 + a, 40, max(256, 24 * (j1 - j0)))
        after = float(np.abs(signal.lfilter(lp, [1.0], fixed))[lo:hi].max())
        if after <= before / 3.0 and after <= max(1.5 * level, before / 30.0):
            return j0 + a, j1 + a, fixed[j0:j1]
    return None


# ------------------------------------------------------------------------------------- 去嗡声
def _hum_scan(m: np.ndarray, sr: int, base: float, harmonics: int, min_db: float):
    """量 base 及谐波处的窄峰。返回 [(频率, 高出邻域 dB, 稳定出现的段占比)]；窗长 2.7 秒左右。"""
    nseg = min(m.shape[0], 1 << int(round(math.log2(2.73 * sr))))
    cnt = max(1, m.shape[0] // nseg)
    nf = 4 * nseg
    win = np.hanning(nseg)
    top = int((base * harmonics + 20) * nf / sr) + 2
    spec = np.stack([np.abs(sfft.rfft(m[i * nseg : (i + 1) * nseg] * win, nf)[:top]) ** 2 for i in range(cnt)])
    lv = spec.sum(axis=1)
    use = lv > 1e-3 * np.median(lv) if np.median(lv) > 0 else lv > 0
    if not use.any():
        return []
    spec = spec[use]
    df = sr / nf
    out = []
    for h in range(1, harmonics + 1):
        f0 = base * h
        if f0 > 0.45 * sr:
            break
        i0, i1 = int(math.floor((f0 - 0.35 * max(1, h / 4)) / df)), int(math.ceil((f0 + 0.35 * max(1, h / 4)) / df)) + 1
        pk = spec[:, i0:i1]
        side = np.concatenate([spec[:, int((f0 - 10) / df) : int((f0 - 3) / df)],
                               spec[:, int((f0 + 3) / df) : int((f0 + 10) / df)]], axis=1)
        ratio = 10 * np.log10(np.maximum(pk.max(axis=1), 1e-30) / np.maximum(np.median(side, axis=1) / 0.693, 1e-30))
        # 峰必须真的落在这个窗里，而不是旁边音符的坡
        inner = np.all([pk.max(axis=1) >= spec[:, i0 - 3], pk.max(axis=1) >= spec[:, i1 + 2]], axis=0)
        ok = (ratio > min_db) & inner
        mean = spec.mean(axis=0)
        i = i0 + int(np.argmax(mean[i0:i1]))
        y0, y1, y2 = np.log(np.maximum(mean[i - 1 : i + 2], 1e-30))
        den = y0 - 2 * y1 + y2
        fr = (i + (0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0)) * df
        out.append((fr, float(np.median(ratio)), float(ok.mean())))
    return out


@_adapter
def dehum(x, sr, ctx, freq_hz=0.0, harmonics=8, min_prominence_db=12.0, width_hz=2.0, max_cut_db=30.0):
    """去电源嗡声：先确认真有，再在 50/60 Hz 和谐波处各挖一个很窄的坑，深度等于它高出邻域的量，不多挖。

    G1 是 49.0 Hz、B1 是 61.7 Hz，贝斯音会挨得很近，所以要三个条件都满足才动手：峰在 ±0.35 Hz 以内；80% 以上的
    2.7 秒分段里都在；基波加至少一个谐波，或者三个以上谐波。freq_hz=0 自动判 50 还是 60。
    滤波正反各一遍（零相位）。
    """
    if x.shape[0] < sr:
        return _unchanged(x, "不到 1 秒，频率分辨不开，不判断")
    m, side = _mid(x), False
    if x.shape[1] == 2 and _level_db(m) < _level_db(x) - 20:  # 两边几乎反相，中间声道是空的
        m, side = x[:, 0], True
    best = None
    for base in ([float(freq_hz)] if freq_hz > 0 else [50.0, 60.0]):
        rows = _hum_scan(m, sr, base, int(harmonics), min_prominence_db)
        hit = [(h + 1, *r) for h, r in enumerate(rows) if r[2] >= 0.8]
        fund = any(h[0] == 1 for h in hit)
        if (fund and len(hit) >= 2) or len(hit) >= 3:
            score = sum(h[2] for h in hit)
            if best is None or score > best[2]:
                best = (base, hit, score)
    if best is None:
        return _unchanged(x, "没有检测到稳定的 50/60 Hz 嗡声")
    base, hit, _ = best
    rows = []
    for _, f, prom, _ in hit:
        cut = min(prom, max_cut_db)
        # 钟形的 Q 按 −3 dB 宽度给：挖得越深，RBJ 的有效带宽越宽，除以线性增益的平方根修回来
        rows.append(rbj_sos("peak", f, -cut / 2.0, f / width_hz * 10 ** (cut / 80.0), sr))
    y = _zero_phase(np.vstack(rows), x)
    after = {round(r[0]): r for r in _hum_scan(y[:, 0] if side else _mid(y), sr, base, int(harmonics), min_prominence_db)}
    return y, {"applied": True, "base_hz": base, "level_change_db": _f(_level_db(y) - _level_db(x), 3),
               "detected": [{"hz": _f(f, 2), "prominence_db": _f(p, 1), "after_db": _f(after.get(round(f), (0, 0, 0))[1], 1)}
                            for _, f, p, _ in hit]}


# ------------------------------------------------------------------------------------- 爆破音、气口
def _frame_level(v: np.ndarray, sr: int, hop_ms: float = 5.0, win_ms: float = 20.0):
    """每 hop_ms 一帧的均方（居中窗），返回 (帧中心样本号, 均方)。"""
    hop, win = max(1, int(sr * hop_ms / 1000)), max(1, int(sr * win_ms / 1000))
    n = v.shape[0]
    at = np.arange(0, n, hop)
    cs = np.concatenate([[0.0], np.cumsum(v * v)])
    a, b = np.clip(at - win // 2, 0, n), np.clip(at + win - win // 2, 0, n)
    return at, np.maximum(cs[b] - cs[a], 0.0) / np.maximum(b - a, 1)


def _segments_gain(n: int, segs, sr: int, cut_db: float, fade_ms: float) -> np.ndarray:
    """给一串 (起, 止) 段做增益曲线：段里是 −cut_db，两头各 fade_ms 的余弦过渡（过渡在段内）。"""
    g = np.zeros(n)
    fade = max(1, int(fade_ms * sr / 1000.0))
    for a, b in segs:
        f = min(fade, max(1, (b - a) // 2))
        w = np.ones(b - a)
        ramp = 0.5 - 0.5 * np.cos(np.pi * (np.arange(f) + 0.5) / f)
        w[:f] = ramp
        w[b - a - f :] = ramp[::-1]
        g[a:b] = np.maximum(g[a:b], w)
    return 10 ** (-cut_db * g / 20.0)


@_adapter
def deplosive(x, sr, ctx, freq_hz=140.0, threshold_db=12.0, max_cut_db=12.0, max_ms=180.0):
    """压喷麦：只在检测到爆破音时把 freq_hz 以下压低，其余时间和其余频段不动。

    爆破音的样子：低频电平在几毫秒里窜上去，比前后一秒的低频中位数高 threshold_db 以上，比同一时刻 200–2000 Hz 还响，
    而且不超过 max_ms。低音唱段持续得久，不会被当成爆破音。只给人声用：放到鼓轨上会把底鼓当成喷麦压掉。
    """
    m = _mid(x)
    if x.shape[0] < int(0.2 * sr):
        return _unchanged(x, "信号太短", events=0)
    lp = signal.butter(2, _safe_hz(freq_hz, sr), "lowpass", fs=sr, output="sos")
    low = _zero_phase(lp, x)
    mb = signal.sosfilt(signal.butter(2, [200, 2000], "bandpass", fs=sr, output="sos"), m)
    at, pl = _frame_level(_mid(low), sr)
    _, pm = _frame_level(mb, sr)
    dl, dm = 10 * np.log10(np.maximum(pl, 1e-12)), 10 * np.log10(np.maximum(pm, 1e-12))
    k = int(1000 / 5) | 1
    live = dl > -70
    ref = ndimage.median_filter(dl, size=k, mode="nearest")
    ref = np.maximum(ref, float(np.percentile(dl[live], 30)) if live.any() else -70.0)
    hot = live & (dl > ref + threshold_db) & (dl > dm + 3.0) & (dl > float(dl.max()) - 30.0)
    hot = ndimage.binary_closing(hot, structure=np.ones(5))
    segs = []
    for a, b in _runs(hot):
        ms = (b - a) * 5.0
        if ms > max_ms or b >= len(dl) and a == 0:
            continue
        pre = dl[max(0, a - 12) : a]
        if pre.size and dl[a:b].max() - pre.min() < threshold_db * 0.75:  # 要窜得快
            continue
        cut = float(np.clip(dl[a:b].max() - ref[a:b].min() - threshold_db / 2, 3.0, max_cut_db))
        segs.append((max(0, int(at[a]) - int(0.015 * sr)), min(x.shape[0], int(at[b - 1]) + int(0.040 * sr)), cut))
    if not segs:
        return _unchanged(x, "没有检测到爆破音", events=0)
    y = x.copy()
    g = np.ones(x.shape[0])
    for a, b, cut in segs:
        w = _segments_gain(b - a, [(0, b - a)], sr, cut, 12.0)
        g[a:b] = np.minimum(g[a:b], w)
    on = g < 1.0
    y[on] -= (1.0 - g[on])[:, None] * low[on]
    return y, {"applied": True, "events": len(segs), "max_gr_db": _f(max(s[2] for s in segs), 2),
               "at_s": [_f(s[0] / sr) for s in segs[:50]], "changed_share": _f(on.mean(), 5)}


@_adapter
def breath_control(x, sr, ctx, reduction_db=6.0, min_ms=120.0, max_ms=700.0, below_db=12.0, floor_db=45.0, fade_ms=15.0):
    """压气口：找乐句之间的吸气声，降低 reduction_db，不删掉。

    判定：没有基频；电平比唱词的中位数低 below_db 到 floor_db；1–6 kHz 占主要能量、又不是齿音（6 kHz 以上没有比它更响）；
    时长在 min_ms–max_ms；后面 250 ms 内接着有唱词。四条都满足才算。
    ctx 里有 f0（track_f0 的返回值）就直接用，没有就自己算。
    """
    if x.shape[0] < int(0.3 * sr):
        return _unchanged(x, "信号太短", breaths=0)
    m = _mid(x)
    t, f0, _ = _f0_from(ctx, m, sr)
    at, p = _frame_level(m, sr)
    lv = 10 * np.log10(np.maximum(p, 1e-14))
    voiced = np.interp(at / sr, t, np.isfinite(f0).astype(float), left=0, right=0) > 0.5
    if voiced.sum() < 20:
        return _unchanged(x, "没有找到带基频的唱词，判不了气口", breaths=0)
    ref = float(np.median(lv[voiced]))

    def band(lo, hi):
        hi = min(hi, 0.45 * sr)
        z = signal.sosfilt(signal.butter(2, [lo, hi], "bandpass", fs=sr, output="sos"), m)
        return 10 * np.log10(np.maximum(_frame_level(z, sr)[1], 1e-14))

    low, mid, high = band(60, 400), band(800, 6000), band(6500, 14000)
    near = ndimage.binary_dilation(voiced, structure=np.ones(7))  # 唱词前后 15 ms 不碰
    cand = ~near & (lv < ref - below_db) & (lv > ref - floor_db) & (mid > low - 3.0) & (high < mid)
    cand = ndimage.binary_closing(cand, structure=np.ones(5)) & ~near
    segs = []
    for a, b in _runs(cand):
        ms = (b - a) * 5.0
        if not min_ms <= ms <= max_ms or not voiced[b : b + 50].any():
            continue
        segs.append((int(at[a]), min(x.shape[0], int(at[b - 1]) + int(0.005 * sr))))
    if not segs:
        return _unchanged(x, "没有找到气口", breaths=0, voiced_level_db=_f(ref, 1))
    y = x.copy()
    for a, b in segs:
        y[a:b] *= _segments_gain(b - a, [(0, b - a)], sr, reduction_db, fade_ms)[:, None]
    before = float(np.mean([_level_db(x[a:b]) for a, b in segs]))
    return y, {"applied": True, "breaths": len(segs), "voiced_level_db": _f(ref, 1), "breath_level_before_db": _f(before, 1),
               "total_s": _f(sum(b - a for a, b in segs) / sr, 2), "segments_s": [[_f(a / sr), _f(b / sr)] for a, b in segs[:100]]}


# ------------------------------------------------------------------------------------- 频宽修复
def find_cutoff(x, sr: int, drop_db: float = 25.0, lo_hz: float = 4000.0) -> dict:
    """找高频截断：某个频率以上整段掉下去 drop_db 以上，而且一直到奈奎斯特都没回来。

    返回 {"cutoff_hz": 频率或 None, "drop_db": 台阶高度}。平缓的高频滚降不算截断：台阶两侧只隔 1/6 倍频程左右。
    """
    x = as2d(x)
    st = _Stft(x, sr, 85.0)
    if st.frames < 8:
        return {"cutoff_hz": None, "drop_db": 0.0}
    p = st.power("mean")
    e = p.sum(axis=1)
    act = e > np.percentile(e, 60) * 0.1
    if e.max() <= 1e-12 or not act.any():
        return {"cutoff_hz": None, "drop_db": 0.0}
    s = 10 * np.log10(np.maximum(p[act].astype(np.float64).mean(axis=0), 1e-20))
    s = np.maximum(ndimage.uniform_filter1d(s, 9, mode="nearest"), s.max() - 140.0)
    df = sr / st.n
    f = st.freqs
    best = (None, 0.0)
    top = int(0.93 * len(f))
    cum = np.concatenate([[0.0], np.cumsum(s)])
    peak_above = np.maximum.accumulate(s[::-1])[::-1]
    for i in range(int(lo_hz / df), top, 2):
        a, b = int(i * 0.86), int(i * 0.97)
        c, d = int(i * 1.03) + 1, min(int(i * 1.15) + 2, len(f))
        below, above = (cum[b] - cum[a]) / (b - a), (cum[d] - cum[c]) / max(d - c, 1)
        if below - above > max(best[1], drop_db) and peak_above[c] < below - drop_db * 0.7:
            best = (i, below - above)
    if best[0] is None:
        return {"cutoff_hz": None, "drop_db": 0.0}
    i = best[0]
    ref = (cum[int(i * 0.97)] - cum[int(i * 0.86)]) / (int(i * 0.97) - int(i * 0.86))
    j = int(i * 0.9)
    while j < len(f) - 1 and s[j] > ref - best[1] / 2:  # 台阶中点
        j += 1
    return {"cutoff_hz": float(f[j]), "drop_db": float(best[1])}


@_adapter
def hf_extend(x, sr, ctx, amount_db=-3.0, max_cutoff_hz=18500.0, top_hz=20000.0, min_drop_db=25.0, max_slope_db_oct=24.0):
    """频宽修复：测出高频被截断才做，把截止频率以下一段的频谱搬上去、按原来的斜率整形（频带复制，Dietz 等，AES 2002）。

    没截断，或截止已经在 max_cutoff_hz 以上，就原样返回。截止频率以下的内容不改；采样率不变。
    补出来的是按低一段推出来的替代品，不是原来丢掉的内容，输出要标成新文件。
    """
    c = find_cutoff(x, sr, min_drop_db)
    base = {"cutoff_hz": _f(c["cutoff_hz"], 0) if c["cutoff_hz"] else None, "drop_db": _f(c["drop_db"], 1)}
    if c["cutoff_hz"] is None:
        return _unchanged(x, "没有测到高频截断", **base)
    if c["cutoff_hz"] > min(max_cutoff_hz, 0.42 * sr):
        return _unchanged(x, "截止频率已经够高，不用补", **base)
    st = _Stft(x, sr)
    df = sr / st.n
    kc = int(c["cutoff_hz"] * 0.985 / df)
    end = min(int(min(top_hz, 0.49 * sr) / df), len(st.freqs) - 1)
    shift = int(kc * 0.45) // 4 * 4  # 4 的倍数：每帧前进 n/4，搬移后的相位自然连续
    p = st.power("mean").astype(np.float64)
    e = p.sum(axis=1)
    s = 10 * np.log10(np.maximum(p[e > np.percentile(e, 60) * 0.1].mean(axis=0), 1e-20))
    s = ndimage.uniform_filter1d(s, 15, mode="nearest")
    fit = np.arange(int(kc * 0.5), int(kc * 0.93))
    k, b0 = np.polyfit(np.log2(fit), s[fit], 1)
    k = float(np.clip(k, -max_slope_db_oct, 0.0))
    b0 = float(np.mean(s[fit] - k * np.log2(fit)))
    dst = np.arange(kc, end)
    src = kc - shift + (dst - kc) % shift
    want = k * np.log2(dst) + b0 + amount_db
    gain = 10 ** (np.clip(want - s[src], -60.0, 12.0) / 20.0)
    ramp = max(4, int(0.03 * kc))
    gain[:ramp] *= np.sin(np.linspace(0, np.pi / 2, min(ramp, gain.size)))[: gain.size]
    tail = max(4, int(0.08 * end))
    fade = np.clip((end - dst) / tail, 0.0, 1.0)
    gain = gain * np.sin(fade * np.pi / 2)

    def extra(z, k0):
        out = np.zeros_like(z)
        out[:, dst] = z[:, src] * gain
        return out

    add = st.apply(None, extra)
    y = x + add
    lo_hz = c["cutoff_hz"]
    hp = signal.butter(4, min(lo_hz * 1.05, 0.48 * sr), "highpass", fs=sr, output="sos")
    base.update({"applied": True, "filled_to_hz": _f(st.freqs[end], 0), "slope_db_oct": _f(k, 1),
                 "added_level_db": _f(_level_db(add) - _level_db(x), 1),
                 "band_before_db": _f(_level_db(signal.sosfilt(hp, x, axis=0)), 1),
                 "band_after_db": _f(_level_db(signal.sosfilt(hp, y, axis=0)), 1)})
    return y, base


@_adapter
def dereverb_light(x, sr, ctx, rt60_s=0.8, late_ms=60.0, amount=0.7, max_cut_db=6.0, freq_lo_hz=150.0, attack_ms=5.0, release_ms=60.0):
    """轻度去混响：把“late_ms 以前的能量按 rt60_s 衰减到现在还剩多少”当成晚期混响，从当前电平里压掉一部分。

    晚期混响的统计模型见 Lebart、Boucher、Denbigh，Acta Acustica 2001。那个模型分不清“持续的长音”和“拖着的尾巴”，
    所以这里多乘一个权重：和 late_ms 以前比，电平掉得有混响衰减的一半那么快才压满，没在往下掉的地方不压。
    只减尾巴，最多压 max_cut_db；盖在新音符底下的混响、早期反射和染色去不掉，湿得厉害的素材要用分离模型。
    """
    st = _Stft(x, sr, 21.3)
    p = st.power("mean")
    k = max(1, int(round(late_ms / 1000.0 / st.frame_s)))
    if st.frames <= k + 4:
        return _unchanged(x, "信号太短")
    ps = ndimage.uniform_filter(p, size=(3, 3), mode="nearest")
    late = np.zeros_like(ps)
    decay = 10 ** (-6.0 * (k * st.frame_s) / max(rt60_s, 0.05))
    a = np.float32(math.exp(-st.frame_s / 0.030))
    acc = signal.lfilter([1 - a], [1, -a], ps, axis=0).astype(np.float32)  # 30 ms 平滑的过去电平
    late[k:] = acc[:-k] * np.float32(decay)
    ratio = np.clip(np.float32(amount) * late / np.maximum(ps, 1e-20), 0.0, 1.0)
    cut = np.minimum(-10 * np.log10(np.maximum(1.0 - ratio, 1e-4)), np.float32(max_cut_db))
    wide = ndimage.uniform_filter1d(ps, 9, axis=1, mode="nearest")  # 约 400 Hz 宽，颤音让谐波在相邻频点间走不算往下掉
    fall = np.zeros_like(wide)
    fall[k:] = _db32(ndimage.uniform_filter1d(acc, 9, axis=1, mode="nearest")[:-k]) - _db32(wide[k:])
    cut *= np.clip(fall / np.float32(-5.0 * math.log10(decay)), 0.0, 1.0)
    cut[:, st.freqs < freq_lo_hz] = 0.0
    cut[p <= 1e-14] = 0.0
    if not np.any(cut > 0.05):
        return _unchanged(x, "没有可减的混响尾巴")
    cut = ndimage.uniform_filter1d(cut, 3, axis=1, mode="nearest")
    cut = _ballistics(cut, st.frame_s, release_ms, attack_ms)  # 起音要立刻放开，压下去要慢
    y = st.apply(10 ** (-cut / 20))
    return y, {"applied": True, "max_gr_db": _f(cut.max(), 2), "avg_gr_db": _f(cut[p.sum(axis=1) > 1e-10].mean(), 2)
               if np.any(p.sum(axis=1) > 1e-10) else 0.0, "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


# ===================================================================================== pitch：测基频
def track_f0(x, sr: int, fmin: float = 65.0, fmax: float = 1000.0, hop_ms: float = 5.0, max_aperiodicity: float = 0.25,
             floor_db: float = -60.0):
    """测单声部的基频。返回 (时间秒, f0 赫兹, 可信度 0–1)，等间隔 hop_ms；没有可信基频的帧 f0 是 NaN。

    差分函数和累积均值归一照 YIN（de Cheveigné 与 Kawahara，JASA 2002），差分用 FFT 算。每帧留 5 个候选，再用动态规划
    选一条连续的路径（pYIN 的思路，Mauch 与 Dixon，ICASSP 2014），避免跳八度。可信度 = 1 − 归一化差分的谷值。
    x 可以是一维或 (n, ch)；立体声取中间声道。多声部、伴奏、鼓测出来的数没有意义。
    """
    m = _mid(as2d(x))
    n = m.shape[0]
    times = np.arange(0, max(1, int(math.ceil(n / sr * 1000.0 / hop_ms)))) * hop_ms / 1000.0
    empty = (times, np.full(times.shape, np.nan), np.zeros(times.shape))
    if n < int(0.02 * sr):
        return empty
    q = max(1, int(sr // 22050))
    v = signal.resample_poly(m, 1, q) if q > 1 else m
    fs = sr / q
    tmax = int(math.ceil(fs / fmin)) + 2
    tmin = max(2, int(math.floor(fs / fmax)))
    w = int(0.025 * fs)
    size = w + tmax
    nf = sfft.next_fast_len(w + size, real=True)
    centre = (w + 0.5 * (tmin + tmax)) / 2.0
    start = np.round(times * fs - centre).astype(np.int64)
    lead = int(max(0, -start.min())) + 1
    z = np.concatenate([np.zeros(lead), v, np.zeros(size + 2)])
    start = np.minimum(start + lead, z.shape[0] - size)
    view = np.lib.stride_tricks.sliding_window_view(z, size)
    taus = np.arange(tmax)
    kc = 5
    fr_n = times.shape[0]
    cand_t = np.zeros((fr_n, kc))
    cand_c = np.full((fr_n, kc), 9.0)
    level = np.zeros(fr_n)
    bias = 0.02 * np.log2(np.maximum(taus, 1) / tmin)  # 稍微偏向短周期：两倍周期的谷和一倍的一样深

    def work(s):
        fr = view[start[s : s + 2048]]
        fa = sfft.rfft(fr[:, :w], nf, axis=1)
        fb = sfft.rfft(fr, nf, axis=1)
        r = sfft.irfft(np.conj(fa) * fb, nf, axis=1)[:, :tmax]
        cs = np.concatenate([np.zeros((fr.shape[0], 1)), np.cumsum(fr**2, axis=1)], axis=1)
        e = cs[:, w : w + tmax] - cs[:, :tmax]
        d = np.maximum(e[:, :1] + e - 2 * r, 0.0)
        cum = np.cumsum(d, axis=1)
        c = np.ones_like(d)
        c[:, 1:] = d[:, 1:] * taus[1:] / np.maximum(cum[:, 1:], 1e-30)
        level[s : s + 2048] = e[:, 0] / w
        inner = c[:, 1:-1]
        low = (inner <= c[:, :-2]) & (inner < c[:, 2:])
        low[:, : tmin - 1] = False
        score = np.where(low, inner + bias[1:-1], 9.0)
        pick = np.argpartition(score, kc, axis=1)[:, :kc]
        rows = np.arange(fr.shape[0])[:, None]
        sc = score[rows, pick]
        i = pick + 1
        y0, y1, y2 = d[rows, i - 1], d[rows, i], d[rows, i + 1]
        den = y0 - 2 * y1 + y2
        off = np.where(np.abs(den) > 1e-20, 0.5 * (y0 - y2) / np.where(den == 0, 1.0, den), 0.0)
        cand_t[s : s + 2048] = i + np.clip(off, -0.5, 0.5)
        cand_c[s : s + 2048] = np.where(sc < 9.0, np.clip(sc, 0.0, 2.0), 9.0)

    with ThreadPoolExecutor(_WORKERS) as ex:
        list(ex.map(work, range(0, fr_n, 2048)))
    lv = 10 * np.log10(np.maximum(level, 1e-20))
    cand_c[lv < max(floor_db, float(lv.max()) - 55.0)] = 9.0
    lf = np.log2(fs / np.maximum(cand_t, 1.0))
    jump = 0.6 * np.abs(lf[1:, :, None] - lf[:-1, None, :])  # (帧, 现在, 上一帧)
    un_cost, swap = max_aperiodicity, 0.06
    cost = np.concatenate([cand_c[0], [un_cost]])
    back = np.zeros((fr_n, kc + 1), dtype=np.int8)
    trans = np.full((kc + 1, kc + 1), swap)
    trans[kc, kc] = 0.0
    ids = np.arange(kc + 1)
    for t in range(1, fr_n):  # 逐帧，5 分钟约 6 万帧
        trans[:kc, :kc] = jump[t - 1]
        tot = trans + cost
        k = tot.argmin(axis=1)
        back[t] = k
        cost = tot[ids, k]
        cost[:kc] += cand_c[t]
        cost[kc] += un_cost
        cost -= cost.min()
    path = np.empty(fr_n, dtype=np.int64)
    path[-1] = int(cost.argmin())
    for t in range(fr_n - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    rows = np.arange(fr_n)
    pk = np.minimum(path, kc - 1)
    ok = (path < kc) & (cand_c[rows, pk] < 2.0)
    tau = np.where(ok, cand_t[rows, pk], np.nan)
    f0 = np.full(fr_n, np.nan)
    conf = np.zeros(fr_n)
    # 差分的有效中心在 起点 + (窗长 + 周期)/2，随周期变；把它折回等间隔的时间
    t_eff = (start - lead + (w + np.nan_to_num(tau, nan=0.0)) / 2.0) / fs
    for a, b in _runs(ok):
        if b - a < 3:
            continue
        f0[a:b] = 2 ** np.interp(times[a:b], t_eff[a:b], np.log2(fs / tau[a:b]))
        conf[a:b] = np.clip(1.0 - cand_c[np.arange(a, b), pk[a:b]], 0.0, 1.0)
    return times, f0, conf


def _f0_from(ctx: dict, m: np.ndarray, sr: int):
    """ctx["f0"] 可以是 track_f0 的返回值 (时间, f0, 可信度)；没有就现算。"""
    got = ctx.get("f0")
    if isinstance(got, (tuple, list)) and len(got) == 3:
        return tuple(np.asarray(v, dtype=np.float64) for v in got)
    return track_f0(m, sr)


# ------------------------------------------------------------------------------------- 基音同步叠加
def _pitch_marks(m: np.ndarray, sr: int, t: np.ndarray, f0: np.ndarray, min_ms: float = 40.0) -> list[np.ndarray]:
    """给每段浊音标基音位置（样本号，可以是小数），相邻两个相距一个周期。

    先把 f0 积分得到相位，整数相位处就是标记；再用每个周期里基频分量的相位纠正慢漂移；最后整体挪到每周期能量集中的
    位置（声门脉冲附近），这样窗的两端落在能量小的地方。三步都是整段算、沿时间平滑过，标记不会一个个抖。
    """
    hop = t[1] - t[0] if len(t) > 1 else 0.005
    n = m.shape[0]
    energy = np.diff(m, prepend=m[:1]) ** 2
    phase = np.arange(32) / 32.0 - 0.5
    rot = np.exp(-2j * np.pi * phase)
    out = []
    for a, b in _runs(np.isfinite(f0)):
        if (b - a) * hop * 1000.0 < min_ms:
            continue
        s0, s1 = max(0.0, t[a] * sr), min(n - 1.0, t[b - 1] * sr)
        g = np.arange(s0, s1, 16.0)
        if g.size < 4:
            continue
        fr = np.interp(g / sr, t[a:b], f0[a:b])
        ph = np.concatenate([[0.0], np.cumsum(0.5 * (fr[1:] + fr[:-1]) * 16.0 / sr)])
        marks = np.interp(np.arange(0.5, ph[-1]), ph, g)
        if marks.size < 4:
            continue
        lo, hi = int(max(0, s0 - sr / 40)), int(min(n, s1 + sr / 40))
        xs = np.arange(lo, hi)
        for sig, span in ((m, 5), (energy, 25)):
            per = sr / np.interp(marks / sr, t[a:b], f0[a:b])
            at = marks[:, None] + phase[None, :] * per[:, None]
            z = np.interp(at.ravel(), xs, sig[lo:hi]).reshape(at.shape) @ rot
            z = (ndimage.uniform_filter1d(z.real, span, mode="nearest") + 1j * ndimage.uniform_filter1d(z.imag, span, mode="nearest"))
            if not np.any(np.abs(z) > 1e-15):
                break
            ang = np.unwrap(np.angle(z)) / (2 * np.pi)
            marks = marks - (ang - round(float(np.median(ang)))) * per  # 余弦 cos(2πp + θ) 的峰在 p = −θ/2π
        marks = marks[(marks >= s0) & (marks <= s1)]
        if marks.size:
            marks = marks[np.concatenate([[True], np.diff(marks) > 8])]
        if marks.size >= 4:
            out.append(marks)
    return out


def _psola(x: np.ndarray, sr: int, marks: list[np.ndarray], ratio, formant: float = 1.0) -> tuple[np.ndarray, int]:
    """时域基音同步叠加（TD-PSOLA，Moulines 与 Charpentier，Speech Communication 1990）。返回 (输出, 粒子数)。

    ratio(样本号数组) 给出变调比；formant 是共振峰的倍数（1 = 不动）。每个周期切一个窗、按新周期重排，频谱包络留在
    粒子里，所以变调不带着共振峰走。窗的左右半边取“新间隔和原间隔里较短的那个”：不变调时窗正好互补，输出等于输入。
    粒子落在非整数位置，读取用 32 抽头插值，不取整，没有周期抖动。
    浊音段外原样保留，段两头各用两个周期交叉淡化；变调比全程为 1 而且共振峰不动的段一个样本都不改。
    """
    y = x.copy()
    n, ch = x.shape
    grains = 0
    for mk in marks:
        r = ratio(0.5 * (mk[1:] + mk[:-1]))
        if formant == 1.0 and np.all(np.abs(r - 1.0) < 1e-6):
            continue
        phase = np.concatenate([[0.0], np.cumsum(r)])
        ts = np.interp(np.arange(0, int(math.floor(phase[-1] + 1e-9)) + 1), phase, mk)
        if ts.size < 4:
            continue
        src = np.clip(np.round(np.interp(ts, mk, np.arange(mk.size))).astype(np.int64), 0, mk.size - 1)
        gap_s, gap_a = np.diff(ts), np.diff(mk)
        left = np.minimum(np.concatenate([gap_s[:1], gap_s]), gap_a[np.maximum(src - 1, 0)])
        right = np.minimum(np.concatenate([gap_s, gap_s[-1:]]), gap_a[np.minimum(src, gap_a.size - 1)])
        base, end = max(0, int(ts[0]) - 1), min(n, int(ts[-1]) + 2)
        if end - base < 16:
            continue
        acc = np.zeros((end - base, ch))
        for g0 in range(0, ts.size, 512):
            g = slice(g0, min(g0 + 512, ts.size))
            i0 = np.ceil(ts[g] - left[g]).astype(np.int64)
            cnt = np.maximum(np.floor(ts[g] + right[g]).astype(np.int64) - i0 + 1, 0)
            own = np.repeat(np.arange(cnt.size), cnt)
            if own.size == 0:
                continue
            idx = np.arange(own.size) - np.repeat(np.cumsum(cnt) - cnt, cnt) + i0[own]
            u = idx - ts[g][own]
            wide = np.where(u < 0, left[g][own], right[g][own])
            w = 0.5 + 0.5 * np.cos(np.pi * np.clip(u / wide, -1.0, 1.0))
            pos = mk[src[g]][own] + u * formant
            keep = (idx >= base) & (idx < end)
            for c in range(ch):
                rd = _Reader(x[:, c])
                rd.prepare(int(pos.min()) - 1, int(pos.max()) + 1)
                acc[:, c] += np.bincount(idx[keep] - base, (w * rd.read(pos))[keep], end - base)
        grains += ts.size
        at = np.arange(base, end)
        room = (ts[-1] - ts[0]) / 2.0
        f_in, f_out = min(2 * gap_a[0], room), min(2 * gap_a[-1], room)
        w = np.clip((at - ts[0]) / f_in, 0, 1) * np.clip((ts[-1] - at) / f_out, 0, 1)
        w = (0.5 - 0.5 * np.cos(np.pi * w))[:, None]
        y[base:end] = (1 - w) * x[base:end] + w * acc
    return y, grains


# ------------------------------------------------------------------------------------- 修音
KEYS = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8,
        "A": 9, "A#": 10, "Bb": 10, "B": 11}
SCALES = {"chromatic": tuple(range(12)), "major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10),
          "harmonic_minor": (0, 2, 3, 5, 7, 8, 11), "melodic_minor": (0, 2, 3, 5, 7, 9, 11), "dorian": (0, 2, 3, 5, 7, 9, 10),
          "phrygian": (0, 1, 3, 5, 7, 8, 10), "lydian": (0, 2, 4, 6, 7, 9, 11), "mixolydian": (0, 2, 4, 5, 7, 9, 10),
          "major_pentatonic": (0, 2, 4, 7, 9), "minor_pentatonic": (0, 3, 5, 7, 10), "blues": (0, 3, 5, 6, 7, 10)}


def _nearest(c, allowed: np.ndarray):
    """离 c（MIDI 小数）最近的调内音。allowed 是 0–127 里允许的音，从小到大。"""
    c = np.asarray(c, dtype=np.float64)
    i = np.clip(np.searchsorted(allowed, c), 1, len(allowed) - 1)
    lo, hi = allowed[i - 1], allowed[i]
    return np.where(c - lo <= hi - c, lo, hi)


def _gauss_in(c: np.ndarray, sigma: float) -> np.ndarray:
    """只在这一段里做高斯平滑，边上按剩下的权重归一，不把隔壁音符带进来。"""
    if len(c) < 3:
        return c.copy()
    return ndimage.gaussian_filter1d(c, sigma, mode="constant") / ndimage.gaussian_filter1d(np.ones(len(c)), sigma, mode="constant")


def pitch_curve(t, f0, key: str = "C", scale: str = "chromatic", strength: float = 1.0, speed_ms: float = 40.0,
                keep_vibrato: float = 1.0, max_shift_cents: float = 100.0, tolerance_cents: float = 8.0,
                keep_slides: float = 0.5, a4_hz: float = 440.0):
    """由基频曲线算修正量（半音），返回 (每帧的修正量, 音符表)。没有基频的帧是 0。

    1. 把曲线用 60 ms 的高斯平滑掉颤音，按最近的调内音分成音符；越过分界 10 音分以上、并且站住 60 ms 才换音。
    2. 每个音符取中间六成的中位数，和目标音差多少就是这个音的偏差；小于 tolerance 不平移，大于 max_shift 不修只报告。
    3. 修正 = 偏差（整个音平移）+ (1 − keep_slides) × 音内的慢变化；再乘 strength，用时间常数 speed_ms 的一阶跟踪追过去。
    4. 颤音 = 原曲线 − 音内慢曲线（80 ms 高斯，5.5 Hz 处剩 2%），按 1 − keep_vibrato 的比例减掉。
    """
    hop = t[1] - t[0] if len(t) > 1 else 0.005
    pcs = {(KEYS[key] + s) % 12 for s in SCALES[scale]}
    allowed = np.array([m for m in range(128) if m % 12 in pcs], dtype=np.float64)
    corr = np.zeros(len(t))
    notes = []
    hold = max(1, int(round(0.060 / hop)))
    coef = math.exp(-hop * 1000.0 / speed_ms) if speed_ms > 0.01 else 0.0
    for a, b in _runs(np.isfinite(f0)):
        if (b - a) * hop < 0.04:
            continue
        c = 69.0 + 12.0 * np.log2(f0[a:b] / a4_hz)
        slow = _gauss_in(c, 0.060 / hop)
        near = _nearest(slow, allowed)
        cur, cuts, since = near[0], [0], 0
        for i in range(1, len(c)):  # 逐帧的状态机：带回差地换音
            if near[i] != cur and abs(slow[i] - near[i]) + 0.2 <= abs(slow[i] - cur):
                since += 1
                if since >= hold:
                    cuts.append(i - hold + 1)
                    cur, since = near[i], 0
            else:
                since = 0
        cuts.append(len(c))
        want, vib = np.zeros(len(c)), np.zeros(len(c))
        for s, e in zip(cuts[:-1], cuts[1:]):
            q = max(1, (e - s) // 5)
            core = slice(q, e - s - q) if e - s > 2 * q else slice(None)
            med = float(np.median(c[s:e][core]))
            target = float(_nearest(med, allowed))
            off = target - med
            rec = {"start": a + s, "end": a + e, "target": target, "offset_cents": 100.0 * off, "state": "修"}
            notes.append(rec)
            if (e - s) * hop < 0.06:
                rec["state"] = "太短"
                continue
            if abs(off) * 100.0 > max_shift_cents:
                rec["state"] = "超限不修"
                continue
            inner = _gauss_in(c[s:e], 0.080 / hop)
            if abs(off) * 100.0 < tolerance_cents:
                rec["state"], off = "够准", 0.0
            lim = max_shift_cents / 100.0
            vib[s:e] = c[s:e] - inner
            flat = (1.0 - keep_slides) * (med - inner)
            flat -= np.median((c[s:e] + flat - (1.0 - keep_vibrato) * vib[s:e])[core]) - med  # 短音符减掉滑动后中段会偏，重新对准
            want[s:e] = np.clip(off + flat, -lim, lim) * strength
        got = signal.lfilter([1.0 - coef], [1.0, -coef], want) if coef > 0 else want
        corr[a:b] = got - (1.0 - keep_vibrato) * vib
    return corr, notes


@_adapter
def pitch_correct(x, sr, ctx, key="C", scale="chromatic", strength=1.0, speed_ms=40.0, keep_vibrato=1.0, max_shift_cents=100.0,
                  tolerance_cents=8.0, keep_slides=0.5, a4_hz=440.0, min_confidence=0.75, fmin_hz=65.0, fmax_hz=1000.0, method="frame"):
    """修音：把单声部人声的音高拉向调内音。曲线见 pitch_curve，变调用 TD-PSOLA，共振峰不动。

    可信度低于 min_confidence 的帧当没有基频，原样通过。立体声两边用同一组基音标记，声像不变。
    只适合单声部、混响不大的人声分轨；和声叠在一起的轨不要用。
    """
    if x.shape[0] < int(0.1 * sr):
        return _unchanged(x, "信号太短")
    if method != "frame":
        from tune_notes import correct

        prm = dict(method=method, strength=strength, speed_ms=speed_ms, keep_vibrato=keep_vibrato, keep_slides=keep_slides, max_shift_cents=max_shift_cents, tolerance_cents=tolerance_cents)
        return correct(x, sr, ctx, prm, pcs={(KEYS[key] + s) % 12 for s in SCALES[scale]}, a4_hz=a4_hz, min_confidence=min_confidence, fmin_hz=fmin_hz, fmax_hz=fmax_hz)
    m = _mid(x)
    t, f0, conf = _f0_from(ctx, m, sr) if ctx.get("f0") is not None else track_f0(m, sr, fmin_hz, fmax_hz)
    f0 = np.where(conf >= min_confidence, f0, np.nan)
    if not np.isfinite(f0).any():
        return _unchanged(x, "没有可信的基频")
    corr, notes = pitch_curve(t, f0, key, scale, strength, speed_ms, keep_vibrato, max_shift_cents, tolerance_cents, keep_slides, a4_hz)
    if np.max(np.abs(corr)) < 0.01:  # 全程都不到 1 音分，不值得为它重新合成
        return _unchanged(x, "没有要修的音", notes=len(notes))
    y, grains = _psola(x, sr, _pitch_marks(m, sr, t, f0), lambda p: 2.0 ** (np.interp(p / sr, t, corr) / 12.0))
    real = [v for v in notes if v["state"] != "太短"]
    off = np.array([abs(v["offset_cents"]) for v in real])
    lens = np.array([v["end"] - v["start"] for v in real], dtype=float)
    return y, {"applied": True, "voiced_share": _f(np.isfinite(f0).mean()), "notes": len(notes),
               "notes_over_limit": sum(v["state"] == "超限不修" for v in notes),
               "mean_abs_offset_cents": _f(np.average(off, weights=lens), 1) if off.size else None,
               "notes_over_50_cents_share": _f((off > 50).mean()) if off.size else None,
               "max_shift_cents": _f(100 * np.max(np.abs(corr)), 1), "grains": grains}


# ------------------------------------------------------------------------------------- 移调
def _vocoder_shift(x: np.ndarray, sr: int, ratio: float) -> np.ndarray:
    """相位声码器移调：先拉长到 ratio 倍、再按 ratio 倍速读回来，时长不变。

    峰值锁相（Laroche 与 Dolson，IEEE Trans. SAP 1999）：每个谱峰和它周围的频点一起转同一个角度，角度由上一合成帧和
    “往前一个合成步长的分析帧”直接相比得到（Puckette 1995 的两次 FFT 做法），不用展开相位。帧能量突然升高 6 dB 以上时
    把相位对回原信号，直到能量不再升高，保住起音；起音不在帧中央时位置会差 (ratio − 1) 倍，用线性相位挪回去
    （瞬态处理的思路见 Röbel，DAFx 2003）。立体声两边转同样的角度，声像不变。
    """
    n, ch = x.shape
    size = 1 << int(round(math.log2(0.0853 * sr)))
    hop = size // 4
    win = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(size) / size))
    count = (int(math.ceil(n * ratio)) + size) // hop + 3
    pad = 2 * size
    z = np.concatenate([np.zeros((pad, ch)), x, np.zeros((pad + 2 * size, ch))])
    ts = np.arange(count) * hop - size // 2  # 合成帧的中心（拉长后的时间）
    ta = np.minimum(np.round(ts / ratio).astype(np.int64), n + size) + pad - size // 2  # 分析帧的起点
    view = [np.lib.stride_tricks.sliding_window_view(z[:, c], size) for c in range(ch)]
    out = np.zeros((count * hop + size, ch))
    top = size // 2 + 1 if ratio <= 1 else int((size // 2) / ratio) + 1  # 往上移时先去掉会折回来的高频
    bins = np.arange(size // 2 + 1)
    prev, last_e, attack = None, 0.0, False
    for k0 in range(0, count, 256):
        k1 = min(k0 + 256, count)
        cur = np.stack([sfft.rfft(v[ta[k0:k1]] * win, axis=1, workers=_WORKERS) for v in view])
        old = np.stack([sfft.rfft(v[ta[k0:k1] - hop] * win, axis=1, workers=_WORKERS) for v in view])
        cur[:, :, top:] = 0.0
        mag = np.sum(cur.real**2 + cur.imag**2, axis=0)
        en = mag.sum(axis=1)
        for i in range(k1 - k0):  # 逐帧，5 分钟约 1.4 万帧
            g = mag[i]
            attack = en[i] > (1.0 if attack else 4.0) * last_e
            last_e = en[i]
            if attack and en[i] > 1e-16:
                p = sum((v[ta[k0 + i]] * win) ** 2 for v in view)
                off = float(np.dot(p, np.arange(size) - size / 2) / p.sum())
                cur[:, i] *= np.exp(-2j * np.pi * bins / size * off * (ratio - 1.0))
            if prev is not None and en[i] > 1e-16 and not attack:
                c = g[2:-2]
                pk = np.flatnonzero((c > g[1:-3]) & (c >= g[3:-1]) & (c > g[:-4]) & (c >= g[4:])) + 2
                if pk.size:
                    rot = np.sum(prev[:, pk] * np.conj(old[:, i][:, pk]), axis=0)
                    mg = np.abs(rot)
                    rot = np.where(mg > 1e-24, rot / np.maximum(mg, 1e-24), 1.0)
                    cur[:, i] *= rot[np.searchsorted((pk[1:] + pk[:-1]) * 0.5, bins)]
            prev = cur[:, i].copy()
        fr = sfft.irfft(cur, size, axis=2, workers=_WORKERS) * win
        for r in range(4):
            part = fr[:, r::4]
            if part.shape[1]:
                s = (k0 + r) * hop
                out[s : s + part.shape[1] * size] += part.reshape(ch, -1).T
    out *= 0.5
    y = np.empty_like(x)
    chunk = 1 << 16
    for c in range(ch):
        rd = _Reader(out[:, c])
        for a in range(0, n, chunk):
            p = np.arange(a, min(a + chunk, n)) * ratio + size  # 第 k 帧从 out 的 k·hop 开始，中心 k·hop + size/2 对应 ts
            rd.prepare(int(p[0]) - 1, int(p[-1]) + 2)
            y[a : a + p.size, c] = rd.read(p)
    return y


@_adapter
def pitch_shift(x, sr, ctx, semitones=0.0, method="vocoder", formant_semitones=0.0, min_confidence=0.7):
    """移调，时长不变。

    vocoder：任何素材都能用，共振峰跟着一起移，鼓的起音会比原来软一点。
    psola：只给单声部人声，共振峰不跟着移（formant_semitones 可以另外给），清音和测不出基频的段原样保留。
    """
    if abs(semitones) < 1e-6 and (method != "psola" or abs(formant_semitones) < 1e-6):
        return _unchanged(x, "移调量是 0")
    ratio = 2.0 ** (semitones / 12.0)
    if method == "psola":
        m = _mid(x)
        t, f0, conf = _f0_from(ctx, m, sr)
        f0 = np.where(conf >= min_confidence, f0, np.nan)
        marks = _pitch_marks(m, sr, t, f0) if np.isfinite(f0).any() else []
        if not marks:
            return _unchanged(x, "没有可信的基频，这个方法只给单声部人声")
        y, grains = _psola(x, sr, marks, lambda p: np.full(p.shape, ratio), 2.0 ** (formant_semitones / 12.0))
        return y, {"applied": True, "ratio": _f(ratio, 6), "voiced_share": _f(np.isfinite(f0).mean()), "grains": grains,
                   "level_change_db": _f(_level_db(y) - _level_db(x), 2)}
    y = _vocoder_shift(x, sr, ratio)
    return y, {"applied": True, "ratio": _f(ratio, 6), "level_change_db": _f(_level_db(y) - _level_db(x), 2)}


@_adapter
def formant_shift(x, sr, ctx, semitones=1.0, min_confidence=0.7):
    """只移共振峰，音高不变（单声部人声）。做法是把每个基音周期的粒子压短或拉长。清音原样保留。"""
    if abs(semitones) < 1e-6:
        return _unchanged(x, "移动量是 0")
    y, info = pitch_shift(x, sr, ctx, semitones=0.0, method="psola", formant_semitones=semitones, min_confidence=min_confidence)
    info.pop("ratio", None)
    return y, info


# ===================================================================================== 登记
def _bpm_params(rate: Param) -> dict:
    return {"rate_hz": rate, "note": Param("", choices=NOTES, doc=_P_NOTE + "；给了就不看 rate_hz，一个来回 = 这个音符长")}


_SEED = Param(20261222, 0, 2**31 - 1, "", doc="随机种子；同一个种子每次结果逐样本相同")
_MIX = Param(0.2, 0.0, 1.0, "", doc=_P_MIX)

ADAPTERS: dict[str, Adapter] = {a.name: a for a in [
    # ---- space
    Adapter("reverb", reverb, {
        "kind": Param("plate", choices=("plate", "room", "hall", "chamber", "spring"), doc="类型：板式、房间、厅堂、混响室、弹簧"),
        "decay_s": Param(1.8, 0.1, 12.0, "s", doc="1 kHz 处的 RT60"),
        "predelay_ms": Param(20.0, 0.0, 250.0, "ms", doc="预延时，精确到样本"),
        "hf_damp": Param(0.5, 0.0, 1.0, "", doc="高频衰减得多快：0 = 和中频一样，0.5 时 8 kHz 的 RT60 约是 1 kHz 的 36%"),
        "lf_cut_hz": Param(200.0, 0.0, 1000.0, "Hz", doc="湿声高通，12 dB/倍频程；0 = 不加"),
        "hf_cut_hz": Param(9000.0, 0.0, 24000.0, "Hz", doc="湿声低通，12 dB/倍频程；0 = 不加"),
        "width": Param(1.0, 0.0, 1.5, "", doc="湿声的宽度：0 = 单声道，1 = 左右不相关"),
        "early_level": Param(0.0, -60.0, 12.0, "dB", doc="早期反射相对这个类型的默认量；弹簧没有这一项"),
        "mix": _MIX, "seed": _SEED},
        "space", "合成冲激响应的卷积混响（板式、房间、厅堂、混响室、弹簧）"),
    Adapter("ir_reverb", ir_reverb, {
        "path": Param("", doc="冲激响应 WAV 的路径；1、2 或 4 声道，采样率要和素材相同"),
        "mix": _MIX, "predelay_ms": Param(0.0, 0.0, 250.0, "ms", doc="预延时"),
        "gain_db": Param(0.0, -40.0, 20.0, "dB", doc="湿声增益"),
        "normalize": Param(True, doc="按粉噪声归一，换冲激响应时响度不跳"),
        "trim_onset": Param(True, doc="切掉开头低于峰值 40 dB 的空白"),
        "lf_cut_hz": Param(0.0, 0.0, 1000.0, "Hz", doc="湿声高通；0 = 不加"),
        "hf_cut_hz": Param(0.0, 0.0, 24000.0, "Hz", doc="湿声低通；0 = 不加"),
        "max_s": Param(12.0, 0.1, 30.0, "s", doc="冲激响应最多用多长，超出的淡出截掉")},
        "space", "读冲激响应文件做卷积混响；采样率不同就报错，不重采样"),
    Adapter("delay", delay, {
        "time_ms": Param(350.0, 5.0, 4000.0, "ms", doc="延时；给了 note 就不看这个"),
        "note": Param("", choices=NOTES, doc=_P_NOTE), "feedback": Param(0.25, 0.0, 0.95, "", doc="反馈"),
        "lf_cut_hz": Param(250.0, 0.0, 2000.0, "Hz", doc="反馈回路里的高通，每次回声都过一遍；0 = 不加"),
        "hf_cut_hz": Param(5000.0, 0.0, 24000.0, "Hz", doc="反馈回路里的低通；0 = 不加"),
        "spread_ms": Param(0.0, -100.0, 100.0, "ms", doc="右声道比左声道多延时多少"),
        "ping_pong": Param(False, doc="左右来回跳；输入先合成单声道"),
        "duck_db": Param(0.0, 0.0, 24.0, "dB", doc="干声响的时候把回声压低多少；0 = 不压"),
        "mix": _MIX}, "space", "延迟：毫秒或音符长度，反馈回路带滤波，可乒乓、可闪避"),
    Adapter("slapback", slapback, {
        "time_ms": Param(110.0, 40.0, 250.0, "ms", doc="一次反射的延时"),
        "spread_ms": Param(0.0, -40.0, 40.0, "ms", doc="右声道比左声道多延时多少"),
        "lf_cut_hz": Param(200.0, 0.0, 2000.0, "Hz", doc="湿声高通；0 = 不加"),
        "hf_cut_hz": Param(5000.0, 0.0, 24000.0, "Hz", doc="湿声低通；0 = 不加"),
        "mix": _MIX}, "space", "单次短回声，没有反馈"),
    Adapter("tape_echo", tape_echo, {
        "time_ms": Param(320.0, 30.0, 2000.0, "ms", doc="延时；给了 note 就不看这个"), "note": Param("", choices=NOTES, doc=_P_NOTE),
        "feedback": Param(0.35, 0.0, 0.95, "", doc="反馈"),
        "drive_db": Param(6.0, 0.0, 24.0, "dB", doc="反馈环里 tanh 饱和的推入量；0 = 不饱和"),
        "wow_cents": Param(6.0, 0.0, 40.0, "cent", doc="慢抖（0.55 和 0.83 Hz）的音高峰值"),
        "flutter_cents": Param(2.0, 0.0, 20.0, "cent", doc="快颤（7.3 Hz）的音高峰值"),
        "lf_cut_hz": Param(150.0, 0.0, 2000.0, "Hz", doc="反馈环里的高通"),
        "hf_cut_hz": Param(4000.0, 500.0, 12000.0, "Hz", doc="反馈环里的低通，在饱和前面"),
        "mix": _MIX, "seed": _SEED}, "space", "磁带回声：反馈里有轻饱和、滤波和走带抖晃"),
    # ---- mod
    Adapter("chorus", chorus, {
        **_bpm_params(Param(0.6, 0.01, 10.0, "Hz", doc="摆动速度")), "depth_ms": Param(2.0, 0.0, 10.0, "ms", doc="延时摆幅（峰值）"),
        "delay_ms": Param(14.0, 2.0, 50.0, "ms", doc="中心延时"), "voices": Param(3, 1, 6, "", doc="声部数"),
        "width": Param(1.0, 0.0, 1.0, "", doc="左右摆动错开多少；0 = 左右一样"),
        "lf_cut_hz": Param(150.0, 0.0, 1000.0, "Hz", doc="湿声高通，低频不参与"),
        "mix": Param(0.35, 0.0, 1.0, "", doc=_P_MIX)},
        "mod", "合唱；info 报折成单声道后的电平损失"),
    Adapter("flanger", flanger, {
        **_bpm_params(Param(0.25, 0.01, 10.0, "Hz", doc="扫动速度")), "delay_ms": Param(1.0, 0.1, 10.0, "ms", doc="最短延时"),
        "depth_ms": Param(2.5, 0.0, 10.0, "ms", doc="扫动范围"), "feedback": Param(0.4, -0.85, 0.85, "", doc="反馈，负数是反相"),
        "width": Param(0.5, 0.0, 1.0, "", doc="左右扫动错开多少"), "mix": Param(0.5, 0.0, 1.0, "", doc=_P_MIX)},
        "mod", "镶边（带反馈的短延时扫动）"),
    Adapter("phaser", phaser, {
        **_bpm_params(Param(0.3, 0.01, 10.0, "Hz", doc="扫动速度")), "freq_lo_hz": Param(300.0, 50.0, 5000.0, "Hz", doc="扫频下限"),
        "freq_hi_hz": Param(2400.0, 100.0, 12000.0, "Hz", doc="扫频上限"),
        "stages": Param(4, 2, 12, "", doc="全通级数，按偶数取；陷波数 = 级数/2"),
        "feedback": Param(0.3, -0.9, 0.9, "", doc="反馈"), "width": Param(0.25, 0.0, 1.0, "", doc="左右扫动错开多少"),
        "mix": Param(0.5, 0.0, 1.0, "", doc=_P_MIX + "；0.5 时陷波最深")}, "mod", "移相（全通级联扫频）"),
    Adapter("tremolo", tremolo, {
        **_bpm_params(Param(5.0, 0.05, 20.0, "Hz", doc="速度")), "depth": Param(0.4, 0.0, 1.0, "", doc="增益在 1 和 1−depth 之间"),
        "shape": Param("sine", choices=("sine", "triangle", "square"), doc="波形；square 的角是圆的"),
        "stereo_phase_deg": Param(0.0, 0.0, 180.0, "deg", doc="右声道相位差")}, "mod", "音量颤动"),
    Adapter("auto_pan", auto_pan, {
        **_bpm_params(Param(0.5, 0.01, 20.0, "Hz", doc="速度")), "depth": Param(0.5, 0.0, 1.0, "", doc="摆多宽；1 = 摆到底"),
        "shape": Param("sine", choices=("sine", "triangle", "square"), doc="波形")}, "mod", "自动声像，等功率"),
    Adapter("doubler", doubler, {
        "detune_cents": Param(7.0, 0.0, 50.0, "cent", doc="左边升、右边降多少"),
        "delay_ms": Param(12.0, 3.0, 40.0, "ms", doc="左边那份的平均延时"),
        "spread_ms": Param(5.0, 0.0, 30.0, "ms", doc="右边那份再多延时多少"),
        "mode": Param("detune", choices=("detune", "drift"), doc="detune = 固定移调；drift = 慢慢地不规则漂"),
        "lf_cut_hz": Param(200.0, 0.0, 1000.0, "Hz", doc="叠声高通；0 = 不加"),
        "hf_cut_hz": Param(8000.0, 0.0, 24000.0, "Hz", doc="叠声低通；0 = 不加"),
        "level_db": Param(-10.0, -40.0, 6.0, "dB", doc="叠声相对原声的电平"), "width": Param(1.0, 0.0, 1.0, "", doc="两份叠声分多开"),
        "wet_only": Param(False, doc="只出叠声（发送返回用）"), "seed": _SEED},
        "mod", "叠声：微小的延时和音高差铺到左右，原声不变；info 报单声道电平变化"),
    # ---- stereo
    Adapter("ms_width", ms_width, {"width": Param(1.0, 0.0, 2.0, "", doc="侧声道倍数；0 = 单声道，1 = 不变")},
            "stereo", "宽度：只动侧声道，单声道和不变"),
    Adapter("mid_side_gain", mid_side_gain, {
        "mid_db": Param(0.0, -60.0, 12.0, "dB", doc="中间增益；−60 = 静音"),
        "side_db": Param(0.0, -60.0, 12.0, "dB", doc="侧声道增益；−60 = 静音")},
        "stereo", "中间、侧声道各给一个增益"),
    Adapter("mono_below", mono_below, {
        "freq_hz": Param(120.0, 30.0, 500.0, "Hz", doc="分频点，侧声道在这里 −6 dB"),
        "slope": Param("24", choices=("24", "48"), doc="斜率，dB/倍频程")},
        "stereo", "低频收到中间；中间声道不改"),
    Adapter("ms_eq", ms_eq, {
        "mid_low_hz": Param(150.0, 20.0, 1000.0, "Hz", doc="中间低搁架频率"), "mid_low_db": Param(0.0, -12.0, 12.0, "dB", doc="中间低搁架增益"),
        "mid_peak_hz": Param(3000.0, 40.0, 18000.0, "Hz", doc="中间钟形频率"), "mid_peak_db": Param(0.0, -12.0, 12.0, "dB", doc="中间钟形增益"),
        "mid_peak_q": Param(1.0, 0.2, 12.0, "", doc="中间钟形 Q"), "mid_high_hz": Param(9000.0, 1000.0, 20000.0, "Hz", doc="中间高搁架频率"),
        "mid_high_db": Param(0.0, -12.0, 12.0, "dB", doc="中间高搁架增益"),
        "side_hp_hz": Param(0.0, 0.0, 1000.0, "Hz", doc="侧声道高通；0 = 不加"),
        "side_low_hz": Param(200.0, 20.0, 1000.0, "Hz", doc="侧低搁架频率"), "side_low_db": Param(0.0, -24.0, 12.0, "dB", doc="侧低搁架增益"),
        "side_peak_hz": Param(1200.0, 40.0, 18000.0, "Hz", doc="侧钟形频率"), "side_peak_db": Param(0.0, -12.0, 12.0, "dB", doc="侧钟形增益"),
        "side_peak_q": Param(1.0, 0.2, 12.0, "", doc="侧钟形 Q"), "side_high_hz": Param(8000.0, 1000.0, 20000.0, "Hz", doc="侧高搁架频率"),
        "side_high_db": Param(0.0, -12.0, 12.0, "dB", doc="侧高搁架增益"),
        "phase": Param("zero", choices=("zero", "minimum"), doc="zero = 零相位；minimum = 普通双二阶")},
        "stereo", "中间和侧声道分开 EQ"),
    Adapter("haas", haas, {
        "delay_ms": Param(12.0, 0.5, 35.0, "ms", doc="晚多少"), "side": Param("right", choices=("left", "right"), doc="哪一边晚"),
        "level_db": Param(0.0, -12.0, 6.0, "dB", doc="晚的那边的增益")},
        "stereo", "一边延时的展宽；折成单声道会梳状滤波，info 报第一个谷的频率"),
    Adapter("stereoize", stereoize, {
        "width": Param(0.5, 0.0, 1.5, "", doc="造出来的侧信号的量"),
        "method": Param("bands", choices=("bands", "decorrelate"), doc="bands = 一段偏左一段偏右；decorrelate = 短噪声串去相关"),
        "lf_mono_hz": Param(200.0, 0.0, 1000.0, "Hz", doc="这个频率以下不铺"),
        "bands_per_octave": Param(1.5, 0.5, 4.0, "", doc="bands 用：每倍频程有几段"),
        "decor_ms": Param(12.0, 2.0, 40.0, "ms", doc="decorrelate 用：噪声串多长"), "seed": _SEED},
        "stereo", "单声道内容铺宽，左右相加等于原来"),
    # ---- spectral
    Adapter("resonance_suppressor", resonance_suppressor, {
        "freq_lo_hz": Param(1500.0, 200.0, 12000.0, "Hz", doc="处理下限；1 kHz 以下谐波稀，不好和共振区分"),
        "freq_hi_hz": Param(14000.0, 1000.0, 20000.0, "Hz", doc="处理上限"),
        "threshold_db": Param(4.0, 0.0, 24.0, "dB", doc="高过基线多少才算"),
        "amount": Param(0.7, 0.0, 1.0, "", doc="超出部分压掉几成"), "max_cut_db": Param(6.0, 0.0, 18.0, "dB", doc="最多压多少"),
        "attack_ms": Param(15.0, 1.0, 200.0, "ms", doc="压下去的时间常数"),
        "release_ms": Param(120.0, 10.0, 1000.0, "ms", doc="放开的时间常数"),
        "neighbor_hz": Param(350.0, 100.0, 1500.0, "Hz", doc="包络的窗宽，要宽过谐波间隔"),
        "width_oct": Param(1.0, 0.3, 3.0, "oct", doc="基线取多宽范围的中位数")},
        "spectral", "动态压随时间变化的窄峰"),
    Adapter("denoise", denoise, {
        "reduction_db": Param(6.0, 0.0, 18.0, "dB", doc="底噪最多降多少"),
        "noise_start_s": Param(0.0, 0.0, None, "s", doc="噪声样段起点"),
        "noise_end_s": Param(0.0, 0.0, None, "s", doc="噪声样段终点；不大于起点 = 自动找"),
        "quantile": Param(0.05, 0.005, 0.5, "", doc="自动找时取最安静的几成帧"),
        "knee_db": Param(9.0, 1.0, 30.0, "dB", doc="从压满到不动的过渡宽度"),
        "min_range_db": Param(30.0, 6.0, 80.0, "dB", doc="响的段要比底噪高多少才敢自动估"),
        "attack_ms": Param(8.0, 1.0, 100.0, "ms", doc="放开的时间常数"), "release_ms": Param(80.0, 10.0, 1000.0, "ms", doc="压下去的时间常数")},
        "spectral", "保守的频谱降噪，目的是音质修复；估不出底噪就不动"),
    Adapter("declick", declick, {
        "threshold": Param(12.0, 5.0, 60.0, "倍", doc="残差高过稳健标准差多少倍"),
        "isolation_db": Param(9.0, 3.0, 40.0, "dB", doc="比前后 15 ms 的残差高多少才算孤立"),
        "max_ms": Param(0.5, 0.05, 5.0, "ms", doc="最长多长算咔哒；调到 1 以上会误修爆破辅音"),
        "min_peak_db": Param(-60.0, -120.0, 0.0, "dBFS", doc="残差低于这个电平的不管"), "passes": Param(2, 1, 5, "", doc="找几遍"),
        "max_repairs": Param(2000, 1, 100000, "", doc="最多修多少处")}, "spectral", "补掉孤立的咔哒，其余样本不改"),
    Adapter("dehum", dehum, {
        "freq_hz": Param(0.0, 0.0, 70.0, "Hz", doc="50 或 60；0 = 自动判断"), "harmonics": Param(8, 1, 20, "", doc="查到第几次谐波"),
        "min_prominence_db": Param(12.0, 6.0, 40.0, "dB", doc="高出邻域多少才算嗡声"),
        "width_hz": Param(2.0, 0.5, 8.0, "Hz", doc="坑有多宽"),
        "max_cut_db": Param(30.0, 3.0, 60.0, "dB", doc="最多挖多深")}, "spectral", "检测到 50/60 Hz 嗡声才去"),
    Adapter("deplosive", deplosive, {
        "freq_hz": Param(140.0, 60.0, 300.0, "Hz", doc="这个频率以下受控"),
        "threshold_db": Param(12.0, 6.0, 30.0, "dB", doc="比平时的低频高多少才算"),
        "max_cut_db": Param(12.0, 3.0, 30.0, "dB", doc="最多压多少"), "max_ms": Param(180.0, 40.0, 400.0, "ms", doc="超过这么长就不是爆破音")},
        "spectral", "检测到喷麦才压低频；只给人声轨用"),
    Adapter("breath_control", breath_control, {
        "reduction_db": Param(6.0, 0.0, 24.0, "dB", doc="气口降低多少"), "min_ms": Param(120.0, 40.0, 500.0, "ms", doc="最短"),
        "max_ms": Param(700.0, 200.0, 2000.0, "ms", doc="最长"), "below_db": Param(12.0, 3.0, 40.0, "dB", doc="至少比唱词低多少"),
        "floor_db": Param(45.0, 20.0, 80.0, "dB", doc="比唱词低过这么多就不算气口"), "fade_ms": Param(15.0, 2.0, 60.0, "ms", doc="两头过渡")},
        "spectral", "找气口并降低几 dB，不删掉"),
    Adapter("hf_extend", hf_extend, {
        "amount_db": Param(-3.0, -24.0, 6.0, "dB", doc="补上的部分相对推出来的斜线高多少"),
        "max_cutoff_hz": Param(18500.0, 6000.0, 20000.0, "Hz", doc="截止高过这里就不补"),
        "top_hz": Param(20000.0, 8000.0, 24000.0, "Hz", doc="补到哪里"), "min_drop_db": Param(25.0, 12.0, 60.0, "dB", doc="台阶多高才算截断"),
        "max_slope_db_oct": Param(24.0, 3.0, 60.0, "dB/oct", doc="外推斜率最陡多少")},
        "spectral", "测到高频截断才补，按低一段的频谱搬移整形；不改采样率"),
    Adapter("dereverb_light", dereverb_light, {
        "rt60_s": Param(0.8, 0.1, 6.0, "s", doc="估计的混响时间"), "late_ms": Param(60.0, 20.0, 200.0, "ms", doc="多久以后算晚期混响"),
        "amount": Param(0.7, 0.0, 1.0, "", doc="减多少"), "max_cut_db": Param(6.0, 0.0, 18.0, "dB", doc="最多压多少"),
        "freq_lo_hz": Param(150.0, 0.0, 1000.0, "Hz", doc="这个频率以下不动"),
        "attack_ms": Param(5.0, 1.0, 100.0, "ms", doc="有新声音时放开的时间常数"),
        "release_ms": Param(60.0, 5.0, 500.0, "ms", doc="压下去的时间常数")}, "spectral", "轻度去混响，只减晚期尾巴"),
    # ---- pitch
    Adapter("pitch_correct", pitch_correct, {
        "key": Param("C", choices=tuple(KEYS), doc="主音"), "scale": Param("chromatic", choices=tuple(SCALES), doc="音阶；chromatic = 就近半音"),
        "strength": Param(1.0, 0.0, 1.0, "", doc="拉多少；1 = 拉到目标音"), "speed_ms": Param(40.0, 0.0, 400.0, "ms", doc="追过去的时间常数；0 = 立刻"),
        "keep_vibrato": Param(1.0, 0.0, 1.0, "", doc="颤音保留几成"),
        "max_shift_cents": Param(100.0, 5.0, 600.0, "cent", doc="偏差超过这么多的音不修，只报告"),
        "tolerance_cents": Param(8.0, 0.0, 50.0, "cent", doc="偏差小于这么多不平移"),
        "keep_slides": Param(0.5, 0.0, 1.0, "", doc="音内滑动保留几成；1 = 整个音只平移"),
        "a4_hz": Param(440.0, 400.0, 480.0, "Hz", doc="标准音"), "min_confidence": Param(0.75, 0.3, 0.99, "", doc="可信度低于它的帧不碰"),
        "fmin_hz": Param(65.0, 40.0, 400.0, "Hz", doc="基频下限"), "fmax_hz": Param(1000.0, 200.0, 1600.0, "Hz", doc="基频上限"),
        "method": Param("frame", choices=("frame", "note", "track", "snap"), doc="frame = 逐帧追（老做法）；note = 只修不准的音，一个音一个修正量；track = 只修不准的音，音里慢慢追；snap = 每个音都压平（硬修音）")},
        "pitch", "修音：把单声部人声拉向调内音，共振峰不动"),
    Adapter("pitch_shift", pitch_shift, {
        "semitones": Param(0.0, -7.0, 7.0, "半音", doc="移多少"),
        "method": Param("vocoder", choices=("vocoder", "psola"), doc="vocoder = 任何素材；psola = 单声部人声，保共振峰"),
        "formant_semitones": Param(0.0, -4.0, 4.0, "半音", doc="psola 用：共振峰另外移多少"),
        "min_confidence": Param(0.7, 0.3, 0.99, "", doc="psola 用：可信度低于它的帧不碰")},
        "pitch", "移调，时长不变"),
    Adapter("formant_shift", formant_shift, {
        "semitones": Param(1.0, -4.0, 4.0, "半音", doc="共振峰移多少"), "min_confidence": Param(0.7, 0.3, 0.99, "", doc="可信度低于它的帧不碰")},
        "pitch", "只移共振峰，音高不变（单声部人声）"),
]}
