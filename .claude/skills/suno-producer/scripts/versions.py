"""versions.py — 从做好的成品再出一版：加速版、放慢加混响版、补尾巴、几段拼接（后期层，2026-12-28）。

都是用户点名才做。输入文件不动，一律写新文件，旁边另有同名的 .versions.json（来源 sha256、倍率、实测数）。
先写临时文件，全做完才换成正式名字；已经有同名的旧文件就改名 .old1、.old2 … 留着，正开着改不了名的，新的另起名 -2。

用法
  sp.py versions sped-up <母带.wav> --out <目录> [--rate 1.25] [--genre 模板id]
  sp.py versions slowed  <母带.wav> --out <目录> [--rate 0.85] [--decay 3] [--wet-db -8] [--genre 模板id]
  sp.py versions tail    <输入.wav> --out <输出.wav> [--decay 2.5] [--match-db -2]
  sp.py versions splice  --part <文件@起-止> --part <文件@起-止> … --out <输出.wav> [--bpm 98] [--offset 0.42] [--fade-ms 40]

sped-up、slowed  速度和音高一起变，像唱片转快、转慢；只变速不变调用 sp.py stretch。变完重新过一遍响度和真峰值
      （目标从模板的 qc 读，默认 −14 LUFS、真峰值 −1 dBTP），不再做 EQ 和压缩。文件名带倍率（x1.25、x0.85），是派生版本。
      整个交付包里要的话：sp.py deliver <项目> --sped-up [倍率] --slowed [倍率]。
tail  结尾被切断、最后一个音还很响时，接一段自然衰减再淡出。剪断的地方带着一小段淡出（大约 100 毫秒以内）的，那一段不要，从淡出
      开始的地方接；从哪里开始改的写在说明里（cut_at_s），再往前逐样本不变。结尾已经自己收住的、有长淡出的不动。
splice  把几段接成一首。起止写秒数、1:23.5 或 b小节.拍（要 --bpm），不写就是文件的头或尾；文件名里可以有空格。
      --offset 是第 1 小节在第几秒，每段不一样就按段的顺序写几个。接点在半拍以内找两边最像的位置，再等功率交叉淡化；
      淡化的地方不会比两边原来更高，淡化以外逐样本不变。
      只对齐、不变速：速度或调不同的先用 sp.py stretch 对好。

退出码  0 做完；1 做了但响度、真峰值或结尾没达标，或处理失败；2 输入有误；3 缺 ffmpeg。
"""
from __future__ import annotations

import argparse
import contextlib
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
from fx_base import as2d, db2lin, lin2db  # noqa: E402

RATE = {"sped-up": (1.25, 1.01, 2.0), "slowed": (0.85, 0.5, 0.99)}   # 默认、下限、上限
LABEL = {"sped-up": "加速版", "slowed": "放慢加混响版"}
MIN_DECAY_S = 2.5            # 放慢版的混响至少这么长（任务要求）
TAIL_MAX_DBFS = -50.0        # 最后 1 秒要低于它，和 common.DEFAULT_QC 的 tail_rms_max_db 一样
FADE_MAX_MS = 100.0          # 结尾的淡出不超过它，当成剪断时顺手淡的；更长的当音乐自己收尾（长短量不准，见 _end_fade）
SAME_SONG = 0.9              # 接点处波形相关高过它，就当两边是同一段录音，按波形对齐
FINE_MS = 8.0                # 不是同一段录音时，节奏对好以后再为波形挪动的上限
LEVEL_WARN_DB = 1.5          # 两边响度差过它就提醒


class VersionError(ValueError):
    """输入有误。"""


def _f(v, nd: int = 3):
    v = float(v)
    return round(v, nd) if math.isfinite(v) else None


def _rms_db(x) -> float:
    return 10.0 * math.log10(float(np.mean(np.square(x))) + 1e-20) if np.size(x) else -200.0


def _peak(x) -> float:
    return float(np.max(np.abs(x))) if np.size(x) else 0.0


def _within(v, name: str, lo: float, hi: float):
    """命令行写进来的数：不是数、超出范围都直接说。没写的（None）放过。"""
    if v is not None and not (math.isfinite(v) and lo <= v <= hi):
        raise VersionError(f"{name} 要在 {lo:g} 到 {hi:g} 之间: {v:g}")
    return v


# ===================================================================================== 变速
def semitones(rate: float) -> float:
    return 12.0 * math.log2(rate)


def speed(x, sr: int, rate: float) -> np.ndarray:
    """速度和音高一起变：把采样率当成 sr·rate 来读，再高质量重采样回 sr。长度正好是 原长 / rate。

    rate 1.25 = 快四分之一，高 3.86 个半音。加速时会超出上限的高频由重采样的低通滤掉，不会折回来变成杂音。
    """
    x = as2d(x)
    if not 0.25 <= rate <= 4.0:
        raise VersionError(f"倍率要在 0.25 到 4 之间: {rate}")
    n = int(round(x.shape[0] / rate))
    if x.shape[0] == 0 or abs(rate - 1.0) < 1e-12:
        return x.copy()
    try:
        import soxr

        y = soxr.resample(np.ascontiguousarray(x, dtype=np.float64), sr * float(rate), float(sr), quality="VHQ")
    except ImportError:
        from sac_compat import resample  # 没有 soxr 时退回 scipy 的多相滤波

        y = resample(x, int(round(sr * rate)), sr)
    out = np.zeros((n, x.shape[1]))
    m = min(n, y.shape[0])
    out[:m] = y[:m]
    return out


def rate_name(rate: float) -> str:
    return f"x{rate:.4f}".rstrip("0").rstrip(".")


# ===================================================================================== 结尾被切断：找断点
# 淡出的几种曲线：u 是离淡完还有多远（0 到 1）；后一个是反函数
_FADES = {"直线": (lambda u: u, lambda g: g), "升余弦": (lambda u: 0.5 - 0.5 * np.cos(np.pi * u), lambda g: math.acos(1.0 - 2.0 * g) / math.pi),
          "等功率": (lambda u: np.sin(np.pi / 2 * u), lambda g: math.asin(g) * 2.0 / math.pi), "平方": (lambda u: u * u, math.sqrt)}


def _lpc(past: np.ndarray, order: int, floor_db: float = -40.0) -> np.ndarray:
    """每个声道的线性预测系数 (声道, 阶数 + 1)。floor_db 是垫进谱里的白噪声有多低：垫得少续得准，垫得多，历史对不上时也稳。"""
    from scipy import fft as sfft

    import fx_space as fs

    m = past.shape[0]
    p = min(order, m // 3)
    r = sfft.irfft(np.abs(sfft.rfft(past.T * np.hanning(m + 2)[1:-1], 2 * m, axis=1)) ** 2, axis=1)[:, : p + 1].copy()
    r[:, 0] = r[:, 0] * (1.0 + 10.0 ** (floor_db / 10.0)) + 1e-18
    return fs._levinson(r, p)


def _fade_by_sound(x: np.ndarray, sr: int, end: int, max_ms: float = 160.0) -> tuple[int, str]:
    """end 前面有没有一小段淡出：把猜的淡出除掉以后，线性预测的残差应该和更前面一样匀，哪种猜法最像就是哪种（最大似然）。

    窗口从 4 毫秒逐档放宽，直到把整段淡出都装进去。返回 (多少个样本, 曲线)，没有就是 (0, "")。
    """
    from scipy import fft as sfft

    w_ms, best = 4.0, (0, "", 0.0)
    while w_ms <= max_ms:
        n = int(w_ms * sr / 1000)
        clean = x[max(0, end - n - int(0.2 * sr)): end - n]
        if clean.shape[0] < int(0.03 * sr):
            break
        ev, rot = np.linalg.eigh(clean.T @ clean)                  # 左右拆成互不相关的两份：一样的那份只算一次
        rot = rot[:, ev > 1e-6 * max(float(ev[-1]), 1e-30)]
        if not rot.shape[1]:
            break
        clean = clean @ rot
        a = _lpc(clean, int(0.02 * sr))
        p = a.shape[1] - 1
        nf = sfft.next_fast_len(2 * p + n, real=True)
        fa = sfft.rfft(a, nf, axis=1)

        def left(seg):                                             # 预测不了的部分，前 p 个样本用来喂历史
            return sfft.irfft(sfft.rfft(seg.T, nf, axis=1) * fa, nf, axis=1)[:, p: seg.shape[0]]

        ref = np.mean(left(clean[-(p + n):]) ** 2, axis=1)
        floor = 0.01 * ref + 1e-5 * np.mean(clean ** 2, axis=0) + 1e-20
        seg, d = x[end - n - p: end] @ rot, np.arange(p + n, 0, -1) - 1

        def misfit(g):                                             # 负对数似然；残差的大小允许整体差几 dB
            g = np.maximum(g, 1e-4)
            e2 = (left(seg / g[:, None]) * g[p:]) ** 2
            v = [(g[p:] ** 2)[None, :] * (ref * 10.0 ** (q / 10.0))[:, None] + floor[:, None] for q in (-10.0, -5.0, 0.0, 5.0, 10.0, 15.0, 20.0)]
            return min(0.5 * float(np.sum(np.log(u) + e2 / u)) + 0.5 * (q / 6.0) ** 2 for q, u in zip((-10.0, -5.0, 0.0, 5.0, 10.0, 15.0, 20.0), v))

        none, rows = misfit(np.ones(p + n)), []
        quiet = min(1e-3 / max(float(np.sqrt(np.mean(clean ** 2))), 1e-3), 0.5)      # end 是最后一个高过 −60 dBFS 的样本，真正淡完还在后面一点
        for k in np.unique(np.round(np.geomspace(6, max(n * 3.0, 0.15 * sr), 36)).astype(int)):
            q = max(8, k // 10)
            was = x[max(0, end - k - max(k, int(0.05 * sr))): end - k]
            if not was.size or np.mean(x[end - q: end] ** 2) > 0.04 * np.mean(was ** 2):       # 淡出的话，最后一成至少比前面低 14 dB
                continue
            for name, (curve, inv) in _FADES.items():
                rows += [(misfit(curve(np.clip((d + z) / k, 0.0, 1.0))), int(k), z, name) for z in sorted({1, 1 + int(k * inv(quiet))})]
        m, k, z, name = min(rows) if rows else (none, 0, 1, "")
        if none - m >= 25.0:
            best = (k - z + 1, name, none - m)
            if k <= 0.8 * n:
                break
        elif not best[0] and w_ms > 40.0:
            break
        w_ms *= 1.5
    return best[:2]


def _fade_by_level(x: np.ndarray, sr: int, end: int) -> tuple[float, str, float, float, np.ndarray, np.ndarray, float] | None:
    """离结尾 2 毫秒到 1.5 秒、按对数分格看响度，拿 3 毫秒到 3 秒的淡出去套。误差取绝对值平均，单个鼓点带不偏。

    返回 (套得最好的长度（毫秒）, 曲线, 误差 dB, 不淡时的误差 dB, 试过的长度（毫秒）, 每种长度的误差, 照这条曲线最后 3 毫秒该有多响 dBFS)；
    太短量不了是 None。
    """
    if end < int(0.1 * sr):
        return None
    e = np.unique(np.round(np.geomspace(0.002, min(1.5, 0.98 * end / sr), 22) * sr).astype(int))
    c = np.concatenate([[0.0], np.cumsum(np.mean(x[end - e[-1]: end][::-1] ** 2, axis=1))])
    lv, at = 10.0 * np.log10((c[e[1:]] - c[e[:-1]]) / np.diff(e) + 1e-14), np.sqrt(e[1:] * e[:-1].astype(float))
    loud = float(np.max(lv[at > 0.05 * sr]))
    quiet = min(1e-3 / max(db2lin(loud), 1e-3), 0.5)
    long = np.geomspace(0.003, 3.0, 45) * sr
    names = ("直线", "升余弦", "等功率")
    g = np.stack([_FADES[q][0](np.clip((at + long[:, None] * _FADES[q][1](quiet)) / long[:, None], 0.0, 1.0)) for q in names])
    r = np.concatenate([lv[None, None] - 20.0 * np.log10(np.maximum(g, 1e-6)), np.broadcast_to(lv, (3, 1, lv.size))], axis=1)
    full = np.median(r, axis=2, keepdims=True)                      # 没淡的时候有多响
    err = np.mean(np.abs(r - full), axis=2)
    q, i = np.unravel_index(int(np.argmin(err[:, :-1])), (3, long.size))
    curve, inv = _FADES[names[q]]
    low = min(float(full[q, i, 0]), loud + 6.0) + lin2db(math.sqrt(float(np.mean(curve(np.clip(np.arange(int(0.003 * sr)) / long[i] + inv(quiet), 0.0, 1.0)) ** 2))))
    return 1000.0 * long[i] / sr, names[q], float(err[q, i]), float(err[0, -1]), 1000.0 * long / sr, err[:, :-1].min(axis=0), low


def _end_fade(x: np.ndarray, sr: int, end: int) -> tuple[int, str, float]:
    """结尾是怎么没的。返回 (要去掉多少样本, 曲线, 自己收尾的淡出有多少毫秒)：
    (0, "", 0) 硬断；(n, 曲线, 0) 剪断时顺手淡了一小段，n 从淡出开始的地方再往前让一点；(0, "", 毫秒) 长的淡出，是音乐自己收尾。

    长短用两种办法各量一次，因为单看一种都会被结尾那一下鼓、那一个字带偏：都超过 FADE_MAX_MS，或者有一种超过它的两倍，才算长的。
    """
    k, name = _fade_by_sound(x, sr, end)
    ms, lv = 1000.0 * k / sr, _fade_by_level(x, sr, end)
    if lv:
        t, shape, err, none, long, errs, low = lv
        i = int(np.argmin(np.abs(np.log(long / max(ms, 0.1)))))
        near = float(np.min(errs[max(i - 3, 0): i + 4])) - 0.5 if ms else none              # 按残差认出来的那个长度，拿响度套得怎么样
        last, before = _rms_db(x[end - int(0.003 * sr): end]), _rms_db(x[max(0, end - int(0.04 * sr)): end - int(0.02 * sr)])
        faded = err < none - 4.0 and last < low + 8.0                                      # 响度真照着这条曲线往下走，最后也真淡到了底；淡到一半就被剪断的不算
        if faded and t > FADE_MAX_MS and (ms > FADE_MAX_MS or (t > 2.0 * FADE_MAX_MS and err < near)):
            return 0, "", t
        if not k and err < none - 2.0 and last < before - 14.0:                            # 残差没看出来，可是最后几毫秒确实淡没了
            k, name = int(1.15 * t * sr / 1000), shape
        elif faded and ms > FADE_MAX_MS:                                                   # 两种说法差得远，按短的去
            k = min(k, int(1.15 * t * sr / 1000))
        ms = 1000.0 * k / sr
    if ms > 2.0 * FADE_MAX_MS:
        return 0, "", ms
    return (int(round(1.2 * k)) + int(0.0001 * sr), name, 0.0) if k else (0, "", 0.0)


# ===================================================================================== 混响尾巴和收尾
def _carry_on(past: np.ndarray, count: int, order: int, top: float | None = None) -> np.ndarray:
    """按最后这一小段的谱往下续 count 个样本（线性预测），每个声道各算各的。

    先只垫 −40 dB 的噪声，续得准、接得平。续出来比 top（默认是这一小段的峰）还高，说明最后几个样本和前面对不上
    （有一小段没认出来的淡出），这样的历史能让预测器冲高几十 dB：那就只用它的头一两毫秒，后面换成噪声垫得更多的。
    """
    from scipy import signal

    still = np.zeros((count, past.shape[1]))
    if min(order, past.shape[0] // 3) < 2:
        return still
    top = 1.06 * _peak(past) if top is None else top

    def run(floor_db):
        a = _lpc(past, order, floor_db)
        p = a.shape[1] - 1
        return np.stack([signal.lfilter([1.0], a[c], still[:, c], zi=signal.lfiltic([1.0], a[c], past[::-1][:p, c]))[0] for c in range(past.shape[1])], axis=1)

    first = y = run(-40.0)
    for floor_db in (-30.0, -20.0, -10.0):
        if _peak(y) <= top:
            break
        y = run(floor_db)
    if y is first:
        return y
    over = np.max(np.abs(first), axis=1) > top
    m = min(int(np.clip(int(np.argmax(over)) if over.any() else count, 16, max(order // 10, 16))), count)
    s = np.ones((count, 1))
    s[:m, 0] = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
    return first * (1.0 - s) + y * s


def _up4(v: np.ndarray, before: np.ndarray | None = None) -> np.ndarray:
    """四倍过采样，原来的样本一个不改。before 是前面紧挨着的一小段，免得开头被当成从零跳上来。"""
    from scipy.signal import resample_poly

    n = 0 if before is None else before.shape[0]
    u = resample_poly(v if before is None else np.concatenate([before, v]), 4, 1, axis=0)[4 * n:]
    u[::4] = v
    return u


def _each_sample(f: np.ndarray) -> np.ndarray:
    """四倍网格上的增益 → 每个样本的增益：自己和左右两边的插值点都要够。"""
    q = np.min(f.reshape(-1, 4), axis=1)
    return np.minimum(q, np.minimum(np.r_[q[0], q[:-1]], np.r_[q[1:], q[-1]]))


def _smooth_under(r: np.ndarray, half: int) -> np.ndarray:
    """把增益曲线抹平，前后各看 half 个样本，处处不高过原来的。"""
    from scipy.ndimage import minimum_filter1d

    m = minimum_filter1d(np.concatenate([np.full(half, r[0]), r, np.full(half, r[-1])]), 2 * half + 1)
    k = np.hanning(2 * half + 3)[1:-1]
    return np.convolve(m, k / k.sum(), "valid")


def _frames_db(v: np.ndarray, sr: int, ms: float) -> np.ndarray:
    """每 1 毫秒看一次、一次 ms 毫秒的响度。"""
    n, hop = max(int(ms * sr / 1000), 1), max(int(0.001 * sr), 1)
    c = np.concatenate([[0.0], np.cumsum(np.mean(v ** 2, axis=1))])
    i = np.arange(0, max(v.shape[0] - n, 0) + 1, hop)
    return 10.0 * np.log10((c[np.minimum(i + n, v.shape[0])] - c[i]) / n + 1e-20)


def _keep_under(dry: np.ndarray, wet: np.ndarray, old: np.ndarray, sr: int) -> np.ndarray:
    """dry + wet，样本峰和真峰都不高过 old（断点前 300 毫秒）的。先保证 dry 自己不超，再看每个样本还剩多少余地给 wet，只压 wet。"""
    top = max(_peak(old) - 2.0 ** -22, 0.0)                        # 让出 24 位的两个最小刻度，写盘取整也不会超
    top_tp = max(_peak(_up4(old)[:-40]), top)                      # 最后 10 个样本后面是断口，那里的插值不算数
    on = np.flatnonzero(np.max(np.abs(dry) + np.abs(wet), axis=1) > 0.6 * top)
    if not on.size:
        return dry + wet
    n, before = min(int(on[-1]) + 1 + int(0.005 * sr), wet.shape[0]), old[-32:]
    d, w = dry[:n].copy(), wet[:n]
    r = _each_sample(np.minimum(1.0, np.tile([top, top_tp, top_tp, top_tp], n) / np.maximum(np.max(np.abs(_up4(d, before)), axis=1), 1e-12)))
    if r.min() < 1.0:
        half = int(np.clip(np.argmax(r < 1.0), 8, int(0.005 * sr)))
        g = _smooth_under(r, half)
        g[:half] += (1.0 - g[0]) * (0.5 + 0.5 * np.cos(np.pi * np.arange(half) / half))       # 第一个样本不动，接缝才平
        d *= np.minimum(g, r)[:, None]
    lim, d4, w4 = top_tp, _up4(d, before), _up4(w)
    for _ in range(4):
        room = np.clip((np.tile([top, lim, lim, lim], n)[:, None] - np.sign(w4) * d4) / np.maximum(np.abs(w4), 1e-12), 0.0, 1.0)
        z = d + w * _smooth_under(_each_sample(np.min(room, axis=1)), max(int(0.0005 * sr), 4))[:, None]
        over = _peak(_up4(z, before)) / max(top_tp, 1e-12)
        if over <= 1.0002:
            break
        lim /= over ** 1.5
    return np.concatenate([z, dry[n:] + wet[n:]])


def _new_tail(x: np.ndarray, sr: int, cut: int, decay_s: float, match_db: float, source_ms: float, bridge_ms: float) -> tuple[np.ndarray, float]:
    """从 cut 开始的新尾巴。返回 (信号, 混响的增益 dB)。

    原来的声音按波形往下续，60 毫秒里淡出，混响接上来，两边总功率不变。混响从断点前 300 毫秒就开始喂，到断点时已经在响，
    所以它也续得出下一刻是什么样：续得出的部分（长音）跟着慢慢进来，续不出的部分（噪声、气声）立刻顶上，断点后面不会空一块。
    """
    import fx_space as fs

    ch, b, order = x.shape[1], int(bridge_ms * sr / 1000), int(0.02 * sr)
    old = x[max(0, cut - int(0.3 * sr)): cut]
    level = min(_rms_db(old[-int(0.1 * sr):]), _rms_db(old[-int(0.03 * sr):]) + 2.0)
    th = np.linspace(0.0, np.pi / 2, b)[:, None]
    s2 = np.sin(2.0 * th)
    ext = _carry_on(old[-int(0.2 * sr):], b, order)
    n0 = min(int(source_ms * sr / 1000), cut)
    src = np.concatenate([x[cut - n0: cut], ext * np.cos(th)])
    k = min(int(0.02 * sr), n0 // 4)
    src[:k] *= (0.5 - 0.5 * np.cos(np.pi * (np.arange(k) + 0.5) / k))[:, None]
    low = _frames_db(old[-int(0.2 * sr):], sr, 5.0).min() + min(-3.5, match_db - 1.5)       # 接点附近 5 毫秒一格不该低过这条线（和断点前最低的一格比）
    best = None
    for i in range(6):                                              # 混响是随机噪声做的，碰巧和原声抵消出一个坑时换一组
        h = fs.synth_ir(sr, "plate", decay_s, 0.4, 30.0, 16000.0, 1.0, seed=20261222 + i)    # 低频不切，免得接上以后突然变薄
        if ch == 1:
            h = h.sum(axis=1)[:, None, :1]
        w = fs._fft_conv(src, h)
        gain = level + match_db - _rms_db(w[n0: n0 + int(0.1 * sr)])
        w *= db2lin(gain)
        hop = int(0.05 * sr)
        m = max((w.shape[0] - n0) // hop, 1)
        lv = 10.0 * np.log10(np.mean(np.resize(w[n0: n0 + m * hop], (m, hop, ch)) ** 2, axis=(1, 2)) + 1e-20)
        t = max(int(np.flatnonzero(lv > -55.0)[-1]) + 1 if (lv > -55.0).any() else 0, 8) * hop + sr      # 降到 −55 dBFS 以后再留 1 秒
        w = np.concatenate([w, np.zeros((max(n0 + t - w.shape[0], 0), ch))])[: n0 + t]
        more = _carry_on(w[max(0, n0 - int(0.2 * sr)): n0], b, order, 1.2 * max(_peak(w[n0: n0 + b]), _peak(w[n0 - 1: n0])))
        c = float(np.sum(ext * more * s2))
        if c < 0.0:                                                # 反相的翻过来，不然交叉的地方会抵消
            w, more, c = -w, -more, -c
        den = math.sqrt(float(np.sum(ext ** 2 * s2)) * float(np.sum(more ** 2 * s2)))
        q = np.sqrt(1.0 + (min(c / den, 1.0) if den > 1e-20 else 0.0) * s2)
        wet, dry = w[n0:].copy(), np.zeros((t, ch))
        wet[:b] += more * (np.sin(th) / q - 1.0)
        dry[:b] = ext * np.cos(th) / q
        y = _keep_under(dry, wet, old, sr)
        dip = _frames_db(np.concatenate([old[-int(0.004 * sr):], y[: b + int(0.02 * sr)]]), sr, 5.0).min() - low
        if best is None or dip > best[0]:
            best = (dip, y, gain)
        if dip >= 0.0:
            break
    y = best[1]
    e = min(sr, int(0.6 * y.shape[0]))
    y[-e:] *= (0.5 + 0.5 * np.cos(np.pi * (np.arange(e) + 1.0) / e))[:, None]
    return y, best[2]


def rebuild_tail(x, sr: int, decay_s: float = 2.5, match_db: float = -2.0, source_ms: float = 300.0, bridge_ms: float = 60.0) -> tuple[np.ndarray, dict]:
    """结尾被切断时补一段尾巴。返回 (变长后的信号, 说明)；说明里的 cut_at_s 以前逐样本不变。

    剪断的文件结尾常有 1 到几十毫秒的淡出，那一段已经不是原来的声音，接着它往下续会冲得很高，或者先弱下去再冒出混响。
    所以先找淡出从哪开始，那一小段不要，从那里接（fade_ms 是去掉了多少）。几百毫秒的长淡出当音乐自己收尾，不动。
    接点以后的样本峰和真峰都不超过断点前 300 毫秒的。总长按响度算，保证最后 1 秒低于 −50 dBFS，再淡到零。
    """
    from analyze_audio import silence_info

    x = as2d(x).astype(np.float64)
    loud = np.flatnonzero(np.max(np.abs(x), axis=1) > db2lin(-60.0)) if x.size else np.zeros(0, int)
    if not loud.size:
        return x.copy(), {"applied": False, "note": "没有声音"}
    end = int(loud[-1]) + 1
    k, shape, own = _end_fade(x, sr, end)
    cut = max(end - k, 0)
    level, near = _rms_db(x[max(0, cut - int(0.1 * sr)): cut]), _rms_db(x[max(0, cut - int(0.02 * sr)): cut])
    info = {"cut_at_s": _f(cut / sr, 6), "level_at_cut_dbfs": _f(level, 1), "fade_ms": _f(1000.0 * k / sr, 2), "fade_shape": shape}
    if own:
        return x.copy(), {**info, "applied": False, "note": "结尾自己轻下去了（长的淡出），当作音乐自己收尾，没有动。要是确实断了，先把变轻的这一段剪掉再来"}
    if near < -45.0:
        return x.copy(), {**info, "applied": False, "note": f"结尾已经自己收住了（{'淡出前' if k else ''}最后 20 毫秒 {near:.1f} dBFS），没有动"}
    if cut < int(0.03 * sr):
        raise VersionError("断点前面不到 30 毫秒，没有东西可以接")
    tail, gain = _new_tail(x, sr, cut, decay_s, match_db, source_ms, bridge_ms)
    t = tail.shape[0]
    y = np.zeros((max(cut + t, x.shape[0]), x.shape[1]))
    y[:cut], y[cut: cut + t] = x[:cut], tail
    d = np.max(np.abs(np.diff(y[max(0, cut - int(0.02 * sr)): cut + 1], axis=0)), axis=1)
    old = x[max(0, cut - int(0.3 * sr)): cut]
    return y, {**info, "applied": True, "added_s": _f((y.shape[0] - x.shape[0]) / sr), "tail_s": _f(t / sr), "decay_s": decay_s, "reverb_gain_db": _f(gain, 2),
               "seam_step": _f(d[-1] / max(float(np.max(d[:-1])), 1e-12)), "peak_change_db": _f(lin2db(_peak(tail)) - lin2db(_peak(old)), 2),
               "tail_rms_dbfs": silence_info(y.mean(axis=1), sr)["tail_rms_db"]}


def _settle_end(y: np.ndarray, sr: int, floor_db: float = -62.0) -> np.ndarray:
    """把很轻的尾巴收干净：低到 floor_db 以后再留 1 秒，用这 1 秒淡到零，后面的不要。"""
    hop = int(0.05 * sr)
    m = y.shape[0] // hop
    if m < 1:
        return y
    lv = 10.0 * np.log10(np.mean(y[: m * hop].reshape(m, hop, -1) ** 2, axis=(1, 2)) + 1e-20)
    on = np.flatnonzero(lv > floor_db)
    end = min(y.shape[0], ((int(on[-1]) + 1) * hop if on.size else 0) + sr)
    y = y[:end].copy()
    k = min(sr, end)
    y[end - k:] *= (0.5 + 0.5 * np.cos(np.pi * (np.arange(k) + 1.0) / k))[:, None]
    return y


def with_space(y: np.ndarray, sr: int, decay_s: float, wet_db: float) -> tuple[np.ndarray, dict]:
    """放慢版的混响：大厅，文件加长到尾巴落完。wet_db 是湿声比干声低多少。"""
    import fx_space as fs

    z = np.concatenate([y, np.zeros((int((1.3 * decay_s + 0.5) * sr), y.shape[1]))])
    wet, info = fs.reverb(z, sr, {}, kind="hall", decay_s=decay_s, predelay_ms=25.0, hf_damp=0.5, lf_cut_hz=180.0, hf_cut_hz=8000.0, mix=1.0)
    return z + db2lin(wet_db) * wet, {"decay_s": decay_s, "wet_db": wet_db, "rt60_1k_s": info["rt60_1k_s"]}


# ===================================================================================== 响度和真峰值
def finish_loudness(y: np.ndarray, sr: int, f24: Path, genre_id: str | None = None) -> dict:
    """重新过一遍母带的最后一步：找增益让响度到目标、真峰值限幅、写 24 位、ffmpeg 复核。不做 EQ、压缩和高通。直接写 f24，所以给它临时文件。"""
    import master
    from analyze_audio import ebur128, silence_info

    g = common.load_genre(genre_id)
    qc, notes = g["qc"], []
    r = master.render(np.asarray(y, dtype=np.float32), sr, float(qc["lufs_target"]), float(qc["true_peak_max_dbtp"]), master.limiter_params(g["master"], master.settings()), f24, notes)
    m = ebur128(f24) or {}
    lufs = m.get("integrated_lufs") if m.get("integrated_lufs") is not None else r["lufs"]
    tail = silence_info(np.asarray(r["z"], dtype=np.float64).mean(axis=1), sr)["tail_rms_db"]
    return {"lufs_target": qc["lufs_target"], "lufs_tol": qc["lufs_tol"], "true_peak_max_dbtp": qc["true_peak_max_dbtp"], "integrated_lufs": _f(lufs, 2), "true_peak_dbtp": _f(r["true_peak"], 2),
            "gain_db": _f(r["pre_gain_db"], 2), "max_gain_reduction_db": _f(r["max_gr_db"], 2), "tail_rms_dbfs": tail, "notes": notes,
            "ok": abs(lufs - qc["lufs_target"]) <= qc["lufs_tol"] and r["true_peak"] <= qc["true_peak_max_dbtp"]}


def check_rate(kind: str, rate: float | None = None) -> float:
    """倍率：没写用默认，超出范围就说。"""
    dflt, lo, hi = RATE[kind]
    rate = float(dflt if rate is None else rate)
    if not lo <= rate <= hi:
        raise VersionError(f"{LABEL[kind]}的倍率要在 {lo:g} 到 {hi:g} 之间: {rate:g}")
    return rate


def make_version(kind: str, src: Path, out_dir: Path, name: str | None = None, rate: float | None = None, genre_id: str | None = None, decay_s: float = 3.0, wet_db: float = -8.0) -> dict:
    """加速版或放慢加混响版。写 24 位 WAV 和说明，返回说明（file 是写出的文件，problems 是没达标的地方，said 是改名留着的旧文件）。"""
    rate = check_rate(kind, rate)
    if kind == "slowed" and decay_s < MIN_DECAY_S:
        raise VersionError(f"放慢版的混响至少 {MIN_DECAY_S:g} 秒: {decay_s:g}")
    _within(decay_s, "混响长度", 0.0, 20.0)
    _within(wet_db, "混响的大小", -80.0, 12.0)
    src = Path(src)
    f = Path(out_dir) / f"{name or src.stem}_{'sped-up' if kind == 'sped-up' else 'slowed-reverb'}_{rate_name(rate)}_24bit.wav"
    _check_target(f, [src], folder=True)
    x, sr = common.read_audio(src)
    if x.shape[0] < sr:
        raise VersionError(f"{src.name} 不到 1 秒")
    y = speed(x, sr, rate)
    rep: dict = {"tool": "versions", "kind": kind, "created": common.now_iso(), "derived": True, "rate": rate, "semitones": _f(semitones(rate), 3),
                 "note": f"派生版本：由 {src.name} 变速 {rate:g} 倍得到，音高{'升' if rate > 1 else '降'} {abs(semitones(rate)):.2f} 个半音" + ("，另加混响" if kind == "slowed" else ""),
                 "source": {"file": src.name, "sha256": common.sha256_file(src), "sample_rate": sr, "duration_s": _f(x.shape[0] / sr)}, "speed_only_duration_s": _f(y.shape[0] / sr)}
    if kind == "slowed":
        from post_measure import lufs_i

        y, rep["reverb"] = with_space(y, sr, decay_s, wet_db)
        now = lufs_i(y, sr)
        y = _settle_end(y, sr, -62.0 if now is None else -62.0 - (float(common.load_genre(genre_id)["qc"]["lufs_target"]) - now))      # 后面还要整条加增益：按加完以后的响度截尾
    rep.update(duration_s=_f(y.shape[0] / sr), sample_rate=sr)

    def write(tmp: Path) -> dict:
        q, bad = finish_loudness(y, sr, tmp, genre_id), []
        if not q["ok"]:
            bad.append(f"响度 {q['integrated_lufs']} LUFS、真峰值 {q['true_peak_dbtp']} dBTP，没到目标（{q['lufs_target']:g} ±{q['lufs_tol']:g}，≤ {q['true_peak_max_dbtp']:g}）")
        if kind == "slowed" and q["tail_rms_dbfs"] is not None and q["tail_rms_dbfs"] > TAIL_MAX_DBFS:
            bad.append(f"最后 1 秒还有 {q['tail_rms_dbfs']} dBFS，尾巴没收住")
        rep.update(loudness=q, problems=bad)
        return rep

    f, said = _publish(f, [src], write)
    return {**rep, "file": str(f), "said": said}


# ===================================================================================== 拼接
def _xcorr(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """模板 a 在 b 里每个位置的归一化相关，长度 len(b) − len(a) + 1。多个声道合起来算。"""
    from scipy.signal import fftconvolve

    m = a.shape[0]
    c = sum(fftconvolve(b[:, q], a[::-1, q], mode="valid") for q in range(a.shape[1]))
    e = np.concatenate([[0.0], np.cumsum(np.sum(b * b, axis=1))])
    den = np.sqrt(np.maximum(e[m:] - e[:-m], 0.0) * float(np.sum(a * a)))
    return np.where(den > 1e-9 * max(float(den.max()), 1e-12), c / np.maximum(den, 1e-30), 0.0) if den.max() > 0 else np.zeros_like(c)


def _best_lag(a: np.ndarray, ia: int, b: np.ndarray, ib: int, half: int, pre: int, post: int, centre: int = 0, lo: int = 0, hi: int | None = None) -> tuple[int, float]:
    """b 要挪多少样本（正 = 从更晚处接），才和 a 在接点前后最像。只在 centre ± half 里找，挪过以后的 ib 不出 lo 到 hi（默认是文件的头和尾）。

    b 在文件头尾不够长的地方，只比两边都有的那一截（至少要有四分之一）；一样像的时候选挪得少的，循环的鼓点才不会挪出去一整格。
    """
    pre, post, hi = min(pre, ia), min(post, a.shape[0] - ia), b.shape[0] if hi is None else hi
    first, last = max(centre - half, lo - ib), min(centre + half, hi - ib)
    if pre + post < 256 or last < first:
        return int(np.clip(centre, lo - ib, max(hi, lo) - ib)), 0.0
    t, s, e = a[ia - pre: ia + post], ib + first - pre, ib + last + post
    v = np.concatenate([np.zeros((max(-s, 0), b.shape[1])), b[max(s, 0): max(e, 0)], np.zeros((max(e - max(b.shape[0], s), 0), b.shape[1]))])[: e - s]
    at = np.arange(first, last + 1) + ib - pre                      # 每种挪法里，模板的第一个样本对着 b 的第几个
    u, w = np.clip(-at, 0, pre + post), np.clip(b.shape[0] - at, 0, pre + post)            # 模板里真有东西可比的那一截
    own = np.concatenate([[0.0], np.cumsum(np.sum(t * t, axis=1))])
    c = _xcorr(t, v) * math.sqrt(own[-1]) / np.sqrt(np.maximum(own[np.maximum(w, u)] - own[u], 1e-12 * max(own[-1], 1e-30)))
    c = np.where(w - u >= max(256, (pre + post) // 4), c, 0.0)
    if c.max() <= 0.0:                                              # 没有一处能比（接点两边都没有声音）：按给的位置，不挪
        return int(np.clip(centre, first, last)), 0.0
    i = int(np.argmax(c * (1.0 - 0.02 * np.abs(np.arange(first, last + 1) - centre) / max(half, 1))))
    return first + i, float(c[i])


def _rhythm_lag(a, ia: int, b, ib: int, sr: int, half: int, beat: int, lo: int = 0, hi: int | None = None) -> tuple[int, float, int]:
    """两个 take 不是同一个录音时，按鼓点（起音包络）对齐。返回 (挪多少样本, 相关, 最合适的位置在文件外面多少样本)。"""
    from sac_compat import onset_envelope

    hop, span = 128, 4 * beat
    pre, post = min(span, ia, ib), min(span, a.shape[0] - ia, b.shape[0] - ib)
    if pre + post < 2 * beat:
        return 0, 0.0, 0
    ea, eb = (onset_envelope(v[i - pre: i + post].mean(axis=1).astype(np.float32), sr, n_fft=1024, hop=hop).astype(np.float64) for v, i in ((a, ia), (b, ib)))
    m = min(ea.size, eb.size)
    ea, eb = ea[:m] - ea[:m].mean(), eb[:m] - eb[:m].mean()
    h = half // hop
    if m < 4 * h + 8 or not ea.any() or not eb.any():
        return 0, 0.0, 0
    q = np.arange(-h, h + 1)
    c = np.array([np.dot(ea[h: m - h], eb[h + i: m - h + i]) / (np.linalg.norm(ea[h: m - h]) * np.linalg.norm(eb[h + i: m - h + i]) + 1e-12) for i in q])
    c = c * (1.0 - 0.3 * np.abs(q) / max(h, 1))     # 一样像的时候选挪得少的
    ok = (ib + q * hop >= lo) & (ib + q * hop <= (b.shape[0] if hi is None else hi))
    i, j = int(np.argmax(np.where(ok, c, -2.0))), int(np.argmax(c))
    out = max(lo - (ib + int(q[j]) * hop), 0) if c[j] > max(float(c[i]), 0.3) + 0.1 else 0
    return int(q[i]) * hop, float(c[i]), out


def crossfade(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, float]:
    """a 淡出、b 淡入，总功率不变。两边越像，淡化曲线越接近直线相加：完全一样时加起来正好等于原样，毫不相干时就是普通的等功率淡化。

    等功率淡化时两边的系数加起来大于 1，两边都很满就会冲过头。样本峰或真峰高过两边原来的地方，前后 1 毫秒往直线淡化靠
    （系数加起来正好是 1，绝不会比两边高），靠到刚好不高为止，别处不动。
    """
    n = a.shape[0]
    d = math.sqrt(float(np.sum(a * a)) * float(np.sum(b * b)))
    rho = min(max(float(np.sum(a * b)) / d, 0.0), 1.0) if d > 1e-20 else 0.0
    u = (np.arange(n) + 0.5) / n
    th = u * np.pi / 2
    k = np.sqrt(1.0 + rho * np.sin(2.0 * th))
    z, line = a * (np.cos(th) / k)[:, None] + b * (np.sin(th) / k)[:, None], a * (1.0 - u)[:, None] + b * u[:, None]
    top, z4, l4 = max(_peak(a), _peak(b)), _up4(z), _up4(line)
    top4 = lim = max(_peak(_up4(a)), _peak(_up4(b)), _peak(l4))
    out = z
    for _ in range(4):
        if _peak(out) <= top and _peak(_up4(out)) <= 1.0002 * top4:
            break
        cap = np.tile([top, lim, lim, lim], n)[:, None]
        q = np.sign(z4)
        stay = np.where(q * z4 > cap, np.clip((cap - q * l4) / np.maximum(q * (z4 - l4), 1e-12), 0.0, 1.0), 1.0)      # 等功率的那一份最多留多少
        out = line + (z - line) * _smooth_under(_each_sample(np.min(stay, axis=1)), min(48, max(n // 4, 1)))[:, None]
        lim *= min(top4 / max(_peak(_up4(out)), 1e-12), 1.0) ** 1.5
    return out, rho


def _level_gap(a, ia: int, b, ib: int, sr: int, span: int) -> tuple[float | None, str]:
    """接点前后一小节，a 比 b 响多少（K 计权）。两边都有的时间才比；凑不到 1 秒就拿 a 的接点前比 b 的接点后。"""
    from post_measure import k_power

    pre, post = min(span, ia, ib), min(span, a.shape[0] - ia, b.shape[0] - ib)
    how = "同一段音乐里两边比"
    pa, pb = a[ia - pre: ia + post], b[ib - pre: ib + post]
    if pre + post < sr:
        pa, pb, how = a[max(0, ia - span): ia], b[ib: ib + span], "接点前的 a 和接点后的 b 比"
    if min(pa.shape[0], pb.shape[0]) < int(0.2 * sr):
        return None, "太短，没法比"
    va, vb = float(np.mean(k_power(pa, sr))), float(np.mean(k_power(pb, sr)))
    return (10.0 * math.log10(va / vb), how) if va > 1e-12 and vb > 1e-12 else (None, "有一边没有声音")


def splice(parts: list[dict], sr: int, beat_s: float | None = None, fade_ms: float = 40.0) -> tuple[np.ndarray, list[dict]]:
    """把几段接起来。parts 每段是 {x: 整个文件的信号, a: 从第几个样本, b: 到第几个样本, name}。返回 (信号, 每个接点的记录)。

    1. 后一段在 ± 半拍里挪动，找和前一段最像的位置：波形相关过 0.9 就当同一段录音；否则先按鼓点对齐，再在 ±8 毫秒里对波形。
       只在文件里真有声音的范围里挪，不会从文件开头以前接。前一段到文件结尾、后一段从文件开头的，没有重叠的声音可以比，按原位接。
    2. 交叉淡化放在接点前面，所以接点上那一拍的起音全是后一段的。后一段前面没有余量时放在接点后面；两边都没有余量就直接接，
       有台阶才各收 5 毫秒。
    """
    if len(parts) < 2:
        raise VersionError("拼接至少要两段")
    chs = sorted({as2d(p["x"]).shape[1] for p in parts})
    ch = chs[-1]
    if set(chs) - {1, ch}:
        raise VersionError(f"几段的声道数不一样（{'、'.join(map(str, chs))}），又不是单声道，对不上：先统一声道数")
    xs: dict[int, np.ndarray] = {}
    for p in parts:
        v = as2d(p["x"]).astype(np.float64)
        xs[id(p)] = np.repeat(v, ch, axis=1) if v.shape[1] == 1 and ch > 1 else v
        if not 0 <= p["a"] < p["b"] <= v.shape[0]:
            raise VersionError(f"{p['name']} 的起止不对：{p['a'] / sr:.3f} 到 {p['b'] / sr:.3f} 秒，文件长 {v.shape[0] / sr:.3f} 秒")
    beat = int(round((beat_s or 0.6) * sr))
    half, f, guard = beat // 2, max(int(round(fade_ms * sr / 1000)), 2), int(0.003 * sr)
    need = 2 * (f + guard)                                    # 每段挪过以后至少还要剩这么长，头尾才各放得下一次淡化
    for p in parts:
        if p["b"] - p["a"] < need + half:
            raise VersionError(f"{p['name']} 太短：每段至少要有 {(need + half) / sr:.2f} 秒")
    p = parts[0]
    y, recs, at = [xs[id(p)][p["a"]: p["b"]].copy()], [], p["b"] - p["a"]
    for i, (p, q) in enumerate(zip(parts[:-1], parts[1:]), 1):
        A, B, ia, ib = xs[id(p)], xs[id(q)], p["b"], q["a"]
        win, hi, out = int(0.25 * sr), q["b"] - need, 0
        lag, corr = _best_lag(A, ia, B, ib, half, win, win, hi=hi)
        how, like = "同一段录音，按波形对齐", 0
        # 给的位置上两边没有重叠的声音（前一段到了文件结尾，后一段从文件开头起），就没有东西能证明要挪。循环素材首尾相接就是这样，挪了节拍就错
        here = min(win, ia, ib) + min(win, A.shape[0] - ia, B.shape[0] - ib)
        blind = here < max(256, (min(win, ia) + min(win, A.shape[0] - ia)) // 4)
        if blind:
            like, lag, corr = lag if corr >= SAME_SONG else 0, 0, 0.0
            how = "前一段到文件结尾、后一段从文件开头，没有重叠的声音可以比，按给的位置接"
        elif corr < SAME_SONG:
            rl, rc, out = _rhythm_lag(A, ia, B, ib, sr, half, beat, hi=hi)
            rl = rl if rc >= 0.3 else 0
            lag, corr = _best_lag(A, ia, B, ib, int(FINE_MS * sr / 1000), win, win, rl, hi=hi)
            how = f"不是同一段录音，先按鼓点对齐（挪 {1000 * rl / sr:+.1f} 毫秒），再对波形" if rc >= 0.3 else "不是同一段录音，鼓点也对不上，按给的位置接，只对波形"
        gap, gap_how = _level_gap(A, ia, B, ib + lag, sr, 4 * beat)
        ib += lag
        rec = {"join": i, "from": p["name"], "to": q["name"], "lag_ms": _f(1000.0 * lag / sr, 3), "similarity": _f(corr), "how": how, "level_gap_db": None if gap is None else _f(gap, 2), "level_gap_how": gap_how}
        cur = y[-1]
        if ib >= f + guard:                                   # 后一段前面有余量：在接点前淡化
            z, rho = crossfade(A[ia - f - guard: ia - guard], B[ib - f - guard: ib - guard])
            cur[cur.shape[0] - f - guard: cur.shape[0] - guard] = z
            cur[cur.shape[0] - guard:] = B[ib - guard: ib]
            y.append(B[ib: q["b"]].copy())
            rec.update(at_s=_f(at / sr), fade="接点前", fade_ms=_f(1000.0 * f / sr, 1), fade_similarity=_f(rho))
        elif A.shape[0] - ia >= (g := min(f, int(0.01 * sr))):   # 前一段后面有余量：前一段多响一会儿
            nxt = B[ib: q["b"]].copy()
            nxt[:g], rho = crossfade(A[ia: ia + g], nxt[:g])
            y.append(nxt)
            rec.update(at_s=_f(at / sr), fade="接点后", fade_ms=_f(1000.0 * g / sr, 1), fade_similarity=_f(rho))
        else:                                                 # 两边都没有余量
            nxt = B[ib: q["b"]].copy()
            near = np.concatenate([np.diff(cur[-256:], axis=0), np.diff(nxt[:256], axis=0)])
            step = _peak(nxt[0] - cur[-1])
            rec.update(at_s=_f(at / sr), fade="直接接", fade_ms=0.0)
            if step > 2.0 * max(_peak(near), 1e-9):
                k = int(0.005 * sr)
                r = 0.5 - 0.5 * np.cos(np.pi * (np.arange(k) + 0.5) / k)
                cur[-k:] *= r[::-1][:, None]
                nxt[:k] *= r[:, None]
                rec.update(fade="两边各收 5 毫秒", fade_ms=5.0)
            y.append(nxt)
        warn = []
        if out:
            warn.append(f"鼓点要对得更准，得从 {q['name']} 的文件开头再往前 {1000 * out / sr:.0f} 毫秒接，可是那里没有声音：起点往后写一拍再接")
        if gap is not None and abs(gap) > LEVEL_WARN_DB:
            warn.append(f"前一段比后一段{'响' if gap > 0 else '轻'} {abs(gap):.1f} dB，超过 {LEVEL_WARN_DB:g} dB：先用 sp.py fx apply --fx gain 配平再接")
        if like > 0:
            warn.append(f"{q['name']} 开头 {1000 * like / sr:.0f} 毫秒和前一段的结尾几乎一样。循环素材不用管；要是两段录音重叠了一截，把它的起点往后写 {like / sr:.3f} 秒再接")
        if corr < SAME_SONG and how.endswith("只对波形"):
            warn.append("两边的鼓点对不上，先核对速度和小节位置")
        rec["warnings"] = warn
        recs.append(rec)
        at += y[-1].shape[0]
    return np.concatenate(y), recs


# ===================================================================================== 命令行
def _subtype(files) -> str:
    """输入都是 24 位以内的定点就写 24 位（读进来再写出去一个样本都不变），别的写 32 位浮点。"""
    import soundfile as sf

    try:
        return "PCM_24" if all(sf.info(str(f)).subtype in ("PCM_16", "PCM_24", "PCM_U8", "PCM_S8") for f in files) else "FLOAT"
    except Exception:  # noqa: BLE001  libsndfile 读不了的格式（m4a 等）
        return "FLOAT"


def parse_part(text: str, clock, i: int) -> dict:
    """“文件@起-止”。起止可以空着。"""
    from moves import PlanError

    path, _, span = text.rpartition("@") if "@" in text and not Path(text).is_file() else (text, "", "")   # 文件名自己带 @ 的整个文件也认
    f = Path(path)
    if not f.is_file():
        raise VersionError(f"第 {i} 段找不到文件: {path}")
    a, _, b = span.partition("-")
    x, sr = common.read_audio(f)
    try:
        t0 = clock.seconds(a.strip(), f"第 {i} 段的起点") if a.strip() else 0.0
        t1 = clock.seconds(b.strip(), f"第 {i} 段的终点") if b.strip() else x.shape[0] / sr
    except PlanError as e:
        raise VersionError(str(e)) from e
    dur = x.shape[0] / sr
    over = f"第 {i} 段写到 {t1:.2f} 秒，{f.name} 只有 {dur:.2f} 秒：接到文件结尾为止" if t1 > dur + 0.01 else ""
    return {"file": f, "name": f"{f.name}@{span or '整个文件'}", "x": x, "sr": sr, "a": int(round(t0 * sr)), "b": min(int(round(t1 * sr)), x.shape[0]), "over": over}


def _check_target(dst: Path, sources, folder: bool = False) -> None:
    """动手以前先看输出能不能写：不能是输入自己（写法、大小写不一样，硬链接，都算同一个），上一层要是目录。folder 是 --out 本来就写目录的命令。"""
    for s in map(Path, sources):
        if dst.resolve() == s.resolve() or (dst.exists() and s.exists() and os.path.samefile(dst, s)):
            raise VersionError(f"输出不能覆盖输入 {s.name}：一律写成新文件，换个名字或换个目录")
    if dst.is_dir():
        raise VersionError(f"--out 要写文件名，{dst} 是一个目录")
    up = next((p for p in dst.parents if p.exists()), None)
    if up is not None and not up.is_dir():
        raise VersionError(f"--out 要写目录，{up} 是一个文件" if folder else f"--out 放不进去：{up} 是一个文件，不是目录")


def _side(f: Path) -> Path:
    return f.with_suffix(".versions.json")


def _same_file(a: Path, b: Path) -> bool:
    try:
        return b.is_file() and common.sha256_file(a) == common.sha256_file(b)
    except OSError:                                                             # 被别的程序锁着，读不了：当成不一样，照“正开着”处理
        return False


def _step_aside(dst: Path, new: Path, moved: list[tuple[Path, Path]]) -> Path:
    """dst 已经有了：和新的一模一样就不用留；不一样，旧的连同它的说明改名成 .old1、.old2 … 留着，记进 moved（原名, 改成什么）。
    旧的正开着、改不了名，就不动它，新的另起名 -2、-3。返回写到哪里。"""
    if not (dst.exists() or _side(dst).exists()) or _same_file(new, dst):
        return dst
    k = 1
    while (keep := dst.with_name(f"{dst.stem}.old{k}{dst.suffix}")).exists() or _side(keep).exists():
        k += 1
    try:
        for a, b in ((dst, keep), (_side(dst), _side(keep))):
            if a.exists():
                moved.append((a, b))
                a.rename(b)
        return dst
    except PermissionError:
        _put_back(moved)
        moved.clear()
    k = 2
    while (other := dst.with_name(f"{dst.stem}-{k}{dst.suffix}")).exists() or _side(other).exists():
        k += 1
    return other


def _put_back(moved) -> None:
    for a, b in reversed(moved):
        with contextlib.suppress(OSError):
            if not a.exists():
                b.rename(a)


def _swap_in(tmp: Path, dst: Path) -> None:
    """临时文件换成正式名字。刚写完的文件有时被杀毒软件占着，等一下再试。"""
    for i in range(6):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if i == 5:
                raise
            time.sleep(0.3)


def _publish(dst: Path, sources, write) -> tuple[Path, list[str]]:
    """write(临时文件) 写好声音、返回说明。都做完了才换成正式名字；半路出错或被打断，临时文件删掉，旧文件还在原处。
    返回 (写到了哪里, 要告诉用户的话)。"""
    dst = Path(dst)
    _check_target(dst, sources)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.stem}.{os.getpid()}.tmp{dst.suffix}")
    moved, placed, done, first = [], [], False, dst
    try:
        rep = write(tmp)
        dst = _step_aside(dst, tmp, moved)
        common.write_json(_side(tmp), {**rep, "file": dst.name})
        for a, b in ((tmp, dst), (_side(tmp), _side(dst))):
            if not b.exists():
                placed.append(b)                                                # 后面再出错，刚换上的也要退掉，不留下只有一半的成品
            elif _same_file(a, b):
                continue                                                        # 一模一样，不用换：它可能正开着
            _swap_in(a, b)
        done = True
    finally:
        for p in (tmp, _side(tmp), *([] if done else placed)):
            with contextlib.suppress(OSError):
                p.unlink(missing_ok=True)
        if not done:
            _put_back(moved)
    said = [f"原来的 {a.name} 改名成 {b.name} 留着" for a, b in moved if a.suffix != ".json"]
    return dst, said + ([f"{first.name} 正开着，没有动它，新的写成 {dst.name}"] if dst != first else [])


def _write_new(dst: Path, sources, y, sr: int, rep: dict) -> tuple[Path, list[str]]:
    def write(tmp: Path) -> dict:
        try:
            common.write_wav(tmp, y, sr, _subtype(sources))
        except (TypeError, ValueError) as e:
            raise VersionError(f"写不了 {dst.suffix or '没有扩展名的'} 文件，--out 用 .wav（{e}）") from e
        return {"tool": "versions", "created": common.now_iso(), **rep, "sample_rate": sr, "duration_s": _f(y.shape[0] / sr),
                "sources": [{"file": Path(s).name, "sha256": common.sha256_file(s)} for s in dict.fromkeys(map(str, sources))], "true_peak_dbtp": _f(common.true_peak_db(y), 2)}

    return _publish(dst, sources, write)


def _cmd_speed(a) -> int:
    if not common.find_tool("ffmpeg"):
        print("⛔ 要 ffmpeg 复核响度和真峰值：先装 ffmpeg")
        return 3
    src = Path(a.input)
    if not src.is_file():
        raise VersionError(f"找不到输入文件: {src}")
    more = {} if a.cmd == "sped-up" else {"decay_s": a.decay, "wet_db": a.wet_db}
    r = make_version(a.cmd, src, Path(a.out), a.name, a.rate, a.genre, **more)
    q = r["loudness"]
    print(f"{LABEL[a.cmd]}: {r['file']}\n  {r['rate']:g} 倍，音高 {r['semitones']:+.2f} 个半音；{r['source']['duration_s']:.2f} 秒 → {r['duration_s']:.2f} 秒；{q['integrated_lufs']} LUFS，真峰值 {q['true_peak_dbtp']} dBTP（增益 {q['gain_db']:+.2f} dB，限幅最多压 {q['max_gain_reduction_db']} dB）")
    for p in r["said"]:
        print("  " + p)
    for p in r["problems"]:
        print("  ⚠ " + p)
    return 1 if r["problems"] else 0


def _cmd_tail(a) -> int:
    src = Path(a.input)
    if not src.is_file():
        raise VersionError(f"找不到输入文件: {src}")
    _within(a.decay, "--decay", 0.2, 20.0)
    _within(a.match_db, "--match-db", -40.0, 6.0)
    _check_target(Path(a.out), [src])
    x, sr = common.read_audio(src)
    y, info = rebuild_tail(x, sr, a.decay, a.match_db)
    if not info["applied"]:
        print(f"没有写文件：{info['note']}")
        return 0
    f, said = _write_new(Path(a.out), [src], y, sr, {"kind": "tail", "tail": info})
    print(f"补好尾巴: {f}\n  断在 {info['cut_at_s']:.3f} 秒（{info['level_at_cut_dbfs']} dBFS），接了 {info['tail_s']:.2f} 秒；最后 1 秒 {info['tail_rms_dbfs']} dBFS")
    print(f"  断口带着 {info['fade_ms']:.1f} 毫秒的淡出，去掉了，从 {info['cut_at_s']:.3f} 秒开始是新做的，再往前一个样本都没变" if info["fade_ms"] else "  断点以前一个样本都没变")
    for p in said:
        print("  " + p)
    return 0 if info["tail_rms_dbfs"] <= TAIL_MAX_DBFS else 1


def _cmd_splice(a) -> int:
    from moves import Clock

    _within(a.bpm, "--bpm", 20.0, 400.0)
    _within(a.beats, "--beats", 1.0, 32.0)
    _within(a.fade_ms, "--fade-ms", 0.0, 2000.0)
    offs = a.offset or [0.0]
    for v in offs:
        _within(v, "--offset", -3600.0, 36000.0)
    if len(offs) not in (1, len(a.part)):
        raise VersionError(f"--offset 写一个（每段一样）或 {len(a.part)} 个（每段一个），现在是 {len(offs)} 个")
    parts = [parse_part(s, Clock(a.bpm, offs[min(i, len(offs) - 1)], a.beats), i + 1) for i, s in enumerate(a.part)]
    rates = {p["sr"] for p in parts}
    if len(rates) > 1:
        raise VersionError(f"几段的采样率不一样（{sorted(rates)}），不重采样，先统一")
    sr = rates.pop()
    _check_target(Path(a.out), [p["file"] for p in parts])
    y, recs = splice(parts, sr, 60.0 / a.bpm if a.bpm else None, a.fade_ms)
    f, said = _write_new(Path(a.out), [p["file"] for p in parts], y, sr, {"kind": "splice", "bpm": a.bpm, "parts": [{"name": p["name"], "from_s": _f(p["a"] / sr), "to_s": _f(p["b"] / sr), **({"note": p["over"]} if p["over"] else {})} for p in parts], "joins": recs})
    print(f"拼好: {f}（{len(parts)} 段，{y.shape[0] / sr:.2f} 秒）")
    for p in said + [f"⚠ {p['over']}" for p in parts if p["over"]]:
        print("  " + p)
    for r in recs:
        print(f"  接点 {r['join']} 在 {r['at_s']:.3f} 秒：后一段挪了 {r['lag_ms']:+.1f} 毫秒，相似度 {r['similarity']:.2f}，{r['how']}；淡化 {r['fade_ms']:g} 毫秒（{r['fade']}）" + ("" if r["level_gap_db"] is None else f"，响度差 {r['level_gap_db']:+.1f} dB"))
        for w in r["warnings"]:
            print("  ⚠ " + w)
    return 0


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py versions", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    for k in ("sped-up", "slowed"):
        p = sub.add_parser(k, help=LABEL[k])
        p.add_argument("input", help="做好的母带或混音（WAV）")
        p.add_argument("--out", required=True, help="输出目录；文件名自动带上倍率")
        p.add_argument("--rate", type=float, help=f"倍率，默认 {RATE[k][0]:g}（{RATE[k][1]:g} 到 {RATE[k][2]:g}）")
        p.add_argument("--name", help="文件名前半，默认用输入的文件名")
        p.add_argument("--genre", help="流派模板 id：响度和真峰值目标从它的 qc 读")
        if k == "slowed":
            p.add_argument("--decay", type=float, default=3.0, help="混响多长（秒），默认 3，至少 2.5")
            p.add_argument("--wet-db", type=float, default=-8.0, help="混响比原声低多少 dB，默认 -8")
    p = sub.add_parser("tail", help="补尾巴")
    p.add_argument("input")
    p.add_argument("--out", required=True)
    p.add_argument("--decay", type=float, default=2.5, help="混响多长（秒），默认 2.5")
    p.add_argument("--match-db", type=float, default=-2.0, help="接上的混响比断点前低多少 dB，默认 -2")
    p = sub.add_parser("splice", help="几段拼接")
    p.add_argument("--part", action="append", required=True, help="文件@起-止，按顺序写几次")
    p.add_argument("--out", required=True)
    p.add_argument("--bpm", type=float, help="起止用小节写时要有；半拍的搜索范围也按它算")
    p.add_argument("--offset", type=float, action="append", help="第 1 小节在第几秒")
    p.add_argument("--beats", type=float, default=4.0, help="一小节几拍，默认 4")
    p.add_argument("--fade-ms", type=float, default=40.0, help="交叉淡化多长，默认 40 毫秒")
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        return {"sped-up": _cmd_speed, "slowed": _cmd_speed, "tail": _cmd_tail, "splice": _cmd_splice}[a.cmd](a)
    except (VersionError, SystemExit) as e:
        print(f"⛔ {e}")
        return 2
    except (OSError, RuntimeError) as e:                            # 磁盘满、没有权限、文件正开着、读不出来
        print(f"⛔ 没做成，没有留下半个文件: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
