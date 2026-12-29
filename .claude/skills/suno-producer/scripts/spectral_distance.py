"""spectral_distance.py — 改前改后差多少、差在哪（2026-12-28）。只说改动的大小和位置，不说哪版好听。

  频谱距离  两版放在三种窗长（约 21、43、171 毫秒）的频谱上比，和声道、差声道分开算再平均。每种窗长算两样再相加：
            幅度谱之差的总量，占两版里较响那版的比例；对数幅度差的平均，每个听觉频带（ERB）算一份，免得听不太见的高频占一半。
            0 = 一模一样，改得越多越大；两版对调结果不变。
            多分辨率加和差声道的思路来自 auraloss（Apache-2.0，Steinmetz 与 Reiss），公式自己写的，没有用它的代码。
  起音相关  每一帧里，原曲的能量被拿走了几成，和原曲那一刻起音有多强，两条曲线的相关（−1 到 1）。
            接近 0：改动和鼓头无关；明显大于 0：鼓头被带走了；明显小于 0：起音反而被抬了，或者拿走的是起音以外的部分。
            “差值和起音强度求相关”的思路来自 Deshimmer（MIT）。它直接拿差值的包络去比，分不出拿走还是加进去，所以这里改成带正负的比例。
  听感距离  可选，Zimtohrli（Apache-2.0），在独立环境 .venv-post 里由 zimtohrli_worker.py 跑。没装就不算。

post_measure.compare_versions 调 compare()，post_run 调 delta() 和 zimtohrli()。输入都要先对齐、等响。
"""
from __future__ import annotations

import json
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import fft as sfft

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

RESOLUTIONS = ((1024, 256), (2048, 1024), (8192, 4096))      # (窗长, 步长)，50 kHz 以下用；采样率翻倍就翻倍，时间上一样长。第一种还用来看起音，步长要密
BLOCK_S = 10.0           # 一次算这么长，顺便得到“差在哪一段”
FLOOR = 1e-7             # 比处理前的平均频点能量低 70 dB 以下的不算差别（听不见的底）。status: assumption
LOW_DEN = 1e-3           # 分母不小于全曲能量的这么多：安静的段落、很窄的差声道不会把比例放大到没有意义。status: assumption
SAME = 1e-9              # 差值能量不到原曲的这么多，就当两版一样，起音相关没有意义
TIMEOUT_S = 900.0
_ONE = threading.Lock()


def _mid_side(x: np.ndarray) -> list[np.ndarray]:
    if x.shape[1] == 1:
        return [x[:, 0].astype(np.float32)]
    return [((x[:, 0] + x[:, 1]) * 0.5).astype(np.float32), ((x[:, 0] - x[:, 1]) * 0.5).astype(np.float32)]


def _corr(a: np.ndarray, b: np.ndarray) -> float | None:
    a, b = a - a.mean(), b - b.mean()
    d = float(np.sqrt((a @ a) * (b @ b)))
    return float(a @ b) / d if d > 1e-12 else None


def _onset(P: np.ndarray, energy: np.ndarray, taken: np.ndarray, diff: np.ndarray) -> dict:
    """P 是处理前每帧各频带的能量（60 Hz 到 16 kHz，按倍频程分的二十多个）。起音强度 = 各频带两帧之内涨了多少分贝（只看涨）的平均，再抹平一点。"""
    ref = float(energy.mean())
    if ref <= 0 or float(diff.mean()) < SAME * ref:
        return {"corr": None, "why": "两版几乎没有差别"}
    L = 10 * np.log10(P + 1e-6 * ref)
    o = np.zeros(len(L))
    o[2:] = np.maximum(0.0, L[2:] - L[:-2]).mean(axis=1)
    k = np.hanning(7)[1:-1]
    o = np.convolve(o, k / k.sum(), "same")[:-1]      # 能量比起音晚一帧到顶，错开一帧再比
    e, t, d = energy[1:], taken[1:], diff[1:]
    on = e > ref * 1e-4
    if on.sum() < 50 or float(o[on].std()) < 1e-6:
        return {"corr": None, "why": "太短，或没有起音"}
    share = t[on] / e[on]                             # 正 = 这一帧被拿走了几成，负 = 加进去了
    q = float(np.quantile(o[on], 0.9))
    hit = o[on] >= q if q > 0 else o[on] > 0          # 起音很稀时九成以上的帧是 0，只拿真有起音的那些去比
    r, raw = _corr(share, o[on]), _corr(np.sqrt(d[on]), o[on])
    left = [max(1e-3, 1.0 - float(np.median(share[m]))) if m.any() else None for m in (hit, ~hit)]
    return {"corr": None if r is None else round(r, 3), "envelope_corr": None if raw is None else round(raw, 3), "extra_loss_db": None if None in left else round(20 * float(np.log10(left[1] / left[0])), 2)}


def _erb_weights(n: int, sr: int) -> np.ndarray:
    """每个频点占几个听觉频带（ERB 数，Glasberg 与 Moore 1990 的公式），加起来是 1。"""
    edge = np.clip((np.arange(n // 2 + 2) - 0.5) * sr / n, 20.0, 20000.0)
    w = np.diff(21.4 * np.log10(1 + 0.00437 * edge))
    return (w / w.sum()).astype(np.float32)


def _block(xs, ys, use, res, s: int, step: int, power: float, wins, erbs, edges) -> tuple[np.ndarray, tuple | None]:
    """一块（约 10 秒）的累加量：[声道, 窗长] → (Σ差², Σ前², Σ后², Σ加权对数差, 帧数)；还有看起音用的每帧能量。"""
    part, acc = np.zeros((len(xs), len(res), 5)), None
    for j, (n, h) in enumerate(res):
        stop = min(s + step - h + n, len(xs[0]))      # 帧跨过分块的边界，接得上
        if stop - s < n:
            continue
        w = wins[j]
        floor = np.float32(FLOOR * power * float(np.sum(w.astype(np.float64) ** 2)))
        for i in use:
            X, Y = (sfft.rfft(np.lib.stride_tricks.sliding_window_view(v[s:stop], n)[::h] * w, axis=1) for v in (xs[i], ys[i]))
            Px, Py = X.real ** 2 + X.imag ** 2, Y.real ** 2 + Y.imag ** 2
            part[i, j] = (float(((np.sqrt(Px) - np.sqrt(Py)) ** 2).sum(dtype=np.float64)), float(Px.sum(dtype=np.float64)), float(Py.sum(dtype=np.float64)),
                          0.5 * float((np.abs(np.log(np.maximum(Px, floor)) - np.log(np.maximum(Py, floor))) @ erbs[j]).sum(dtype=np.float64)), len(Px))
            if j == 0:
                D = X - Y
                now = (np.add.reduceat(Px[:, :edges[-1]], edges[:-1], axis=1), Px.sum(1), (X.real * D.real + X.imag * D.imag).sum(1), (D.real ** 2 + D.imag ** 2).sum(1))
                acc = now if acc is None else tuple(p + q for p, q in zip(acc, now))
    return part, acc


def _distance(t: np.ndarray, use: list[int], res, power: float) -> float | None:
    out = []
    for i in use:
        for j, (n, _) in enumerate(res):
            num, p, q, logs, frames = t[i, j]
            if frames:
                low = LOW_DEN * power * (3 / 8 * n) * (n // 2 + 1) * frames      # 汉宁窗：一个频点的平均能量 = 均方值 × Σw²
                out.append(float(np.sqrt(num / max(p, q, low))) + logs / frames)
    return float(np.mean(out)) if out else None


def compare(before: np.ndarray, after: np.ndarray, sr: int) -> dict:
    """两版要一样长、已经对齐和等响，形状 (样本, 声道)。返回 {distance, channels, log_db, windows, top, onset}；太短或全静音时 distance 是 None。"""
    b, a = np.asarray(before), np.asarray(after)
    if b.shape != a.shape:
        raise ValueError(f"两版形状不一样：{b.shape} 和 {a.shape}")
    mul = 2 ** int(round(np.log2(sr / 48000))) if sr > 50000 else 1
    res = [(n * mul, h * mul) for n, h in RESOLUTIONS]
    xs, ys, names = _mid_side(b), _mid_side(a), ("mid", "side")
    ms = lambda v: float(np.mean(v.astype(np.float64) ** 2)) if len(v) else 0.0  # noqa: E731
    power = sum(map(ms, xs))
    if power < 1e-12 or len(b) < res[0][0] * 2:
        return {"distance": None, "why": "太短或全静音", "channels": {}, "windows": [], "top": [], "onset": {"corr": None, "why": "太短或全静音"}}
    use = [i for i in range(len(xs)) if i == 0 or max(ms(xs[i]), ms(ys[i])) > 1e-8 * power]      # 单声道的歌没有差声道
    step = max(1, int(round(BLOCK_S * sr / res[-1][1]))) * res[-1][1]
    wins = [(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32) for n, _ in res]
    erbs = [_erb_weights(n, sr) for n, _ in res]
    edges = np.unique(np.searchsorted(np.fft.rfftfreq(res[0][0], 1.0 / sr), np.geomspace(60.0, min(16000.0, sr * 0.45), 25)))      # 低处几条线落在同一个频点上，只留一条
    starts = list(range(0, len(b), step))
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(lambda s: _block(xs, ys, use, res, s, step, power, wins, erbs, edges), starts))
    tot = sum(p for p, _ in got)
    windows = [{"start_s": round(s / sr, 2), "end_s": round(min(s + step, len(b)) / sr, 2), "distance": round(v, 4)} for s, (p, _) in zip(starts, got) if (v := _distance(p, use, res, power)) is not None]
    frames = [np.concatenate([acc[k] for _, acc in got if acc is not None]).astype(np.float64) for k in range(4)]
    logs = [tot[i, j, 3] / tot[i, j, 4] for i in use for j in range(len(res)) if tot[i, j, 4]]
    return {"distance": round(_distance(tot, use, res, power), 4), "channels": {names[i]: round(_distance(tot, [i], res, power), 4) for i in use}, "log_db": round(float(np.mean(logs)) * 20 / float(np.log(10)), 2),
            "windows": windows, "top": sorted(windows, key=lambda q: -q["distance"])[:3], "onset": _onset(*frames)}


def align(before: np.ndarray, after: np.ndarray, lag: int, gain_db: float) -> tuple[np.ndarray, np.ndarray, int]:
    """按 compare_versions 量到的延时（after 晚了 lag 个样本）和增益，取两版都有内容的那一段。返回 (处理前, 处理后, 这一段从处理前的第几个样本开始)。"""
    lo, hi = max(0, -lag), min(len(before), len(after) - lag, len(after))
    hi = max(lo, hi)
    return before[lo:hi], after[lo + lag: hi + lag] * 10 ** (gain_db / 20), lo


def delta(before: np.ndarray, after: np.ndarray, lag: int, gain_db: float) -> tuple[np.ndarray, dict]:
    """差值 = 处理前 − 处理后（先对齐、等响），长度和处理前一样，没有放大。"""
    b, a, lo = align(np.asarray(before, dtype=np.float64), np.asarray(after, dtype=np.float64), lag, gain_db)
    y = np.zeros(np.shape(before))
    y[lo: lo + len(b)] = b - a
    ms, left = (float(np.mean(v ** 2)) if len(v) else 0.0 for v in (b, b - a))
    return y, {"below_original_db": round(10 * float(np.log10(max(left, 1e-20) / ms)), 1) if ms > 1e-14 else None, "peak_dbfs": round(20 * float(np.log10(max(float(np.abs(y).max()) if len(y) else 0.0, 1e-10))), 1)}


# ---------------------------------------------------------------------------------------------- 听感距离（可选）
def zimtohrli(before: np.ndarray, after: np.ndarray, sr: int, work: Path) -> dict:
    """两版听起来差多少（0 = 听不出差别，越大越不像）。左、右、和、差四路分开算，distance 是最大的那一路。
    没装、太短、跑失败都不拦：distance 是 None，why 写原因。量的时候换成 48 kHz，只用来量，不影响任何成品。"""
    import studio_tools
    from common import ensure_stereo, write_wav
    from sac_compat import resample

    py = studio_tools.studio_paths()["post_python"]
    v = studio_tools.env_version(py, "zimtohrli") if py.exists() else None
    if not v:
        return {"distance": None, "why": "没装 Zimtohrli（可选），这个数没有算"}
    b, a = (ensure_stereo(np.asarray(x, dtype=np.float32)) for x in (before, after))
    n = min(len(a), len(b))
    d = Path(work) / "zimtohrli_tmp"
    with _ONE:                                        # 几个线程一起来也一个一个量：临时文件夹只有一个
        try:
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True)
            for name, x in (("before", b), ("after", a)):
                write_wav(d / f"{name}.wav", resample(x[:n], sr, 48000), 48000, "FLOAT")
            (d / "job.json").write_text(json.dumps({"before": str(d / "before.wav"), "after": str(d / "after.wav"), "block_s": BLOCK_S}, ensure_ascii=False), encoding="utf-8")
            p = studio_tools.run_external([py, "-I", _HERE / "zimtohrli_worker.py", d / "job.json"], timeout=TIMEOUT_S)
            return {**studio_tools.last_json(p.stdout), "version": v}
        except Exception as e:  # noqa: BLE001  可选的数，算不出来就不写
            said = studio_tools.last_json(str(e)) or {}
            return {"distance": None, "version": v, "why": f"没有算成：{said.get('error') or type(e).__name__ + ': ' + str(e)[-200:]}"}
        finally:
            shutil.rmtree(d, ignore_errors=True)
