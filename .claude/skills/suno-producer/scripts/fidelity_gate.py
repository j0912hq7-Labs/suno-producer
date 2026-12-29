"""fidelity_gate.py — 公用保真门：修过的声音值不值得用、用几成（后期层，2026-12-28）。

修复类的效果都可能顺手弄坏别的东西。门拿处理前、处理后两条信号，依次试 100%、75%、50%、25% 的比例（不满 100% 就是
原声加上一部分改动），第一个全过的就用；四档都不过就旁路，把处理前的那个数组原样还回去，一个样本都不动。

  from fidelity_gate import gate, ADD, CLEAN
  r = gate(dry, wet, sr, band_hz=(5000, 20000), score=lambda y: 毛病的量(y), limits=ADD)
  r["y"], r["mix"], r["status"]（run 全量 / reduced 打折 / bypass 旁路）, r["why"], r["tried"]

看七样，全过才算过
  频段以外   处理频段再各让出 500 Hz，外面的原信号要比改动大 50 dB 以上（整首合起来算）
  每一小块   同样是频段以外的改动，每 85 毫秒和那一块自己比：能量低 50 dB 以上，峰值低 40 dB 以上。安静的主歌里混进来的一声咔嗒，
             整首合起来看不出，这里看得出。峰值低 40 dB，等于这一块的真峰值高低都差不到 0.1 dB。文件开头结尾不到 0.1 秒的那两小段，声音被
             文件切断，断口是宽频的，分不出频段，只要求改动的峰值不比原来的声音高 1 dB 以上。频段里的不按块看：那正是效果该动的地方，
             只看整首的能量和毛病指标，某一处动过头了看不出来
  频段能量   处理后 / 处理前：往上补的 0.99–2.0 倍（ADD），往下清的 0.5–1.05 倍（CLEAN）
  真峰值     整首不比处理前高 0.3 dB 以上。低了多少只在没给频段时才查（CLEAN，0.5 dB）：给了频段，拿掉的东西本身就可能是峰值，
             低了不说明削掉了起音，要看的是频段以外，上一条已经查了
  单声道     折成单声道的损失（立体声能量比单声道能量）不多出 0.1 dB
  左右相关   不降 0.05 以上
             这两项给了频段就只看频段里，上限是 0.5 dB 和 0.1；频段外面几乎不许动，不用再查。往下清的频段里也不查：变了只说明拿掉的
             东西本来就在正中间
  毛病指标   score 由调用方给，越小越好；要真的变小，至少 0.002 × 这次用的比例
score 会先拿 dry 本身问一次，再问每一档的结果；调用方手里已经有处理前的数，可以在 score 里认 `y is dry` 直接还。

做法参考 sidespread 的 src/repair/safety.rs（Apache-2.0，Copyright 2026 Sidespread contributors）：四档比例、频段外 50 dB、能量比、
“指标没变好就不用”、“坏了就还原声”。这里改成一遍频谱算出四档的能量，另加按小块比、真峰值上限、单声道和左右相关四项。门槛都是待确认假设。
"""
from __future__ import annotations

import math

import numpy as np
from scipy import fft as sfft

import common
from fx_base import as2d
from fx_space import _WORKERS

LIMITS = {"guard_hz": 500.0, "snr_db": 50.0, "local_snr_db": 50.0, "local_peak_db": 40.0, "edge_peak_db": -1.0, "hf_ratio": (0.5, 2.0), "peak_rise_db": 0.3, "peak_drop_db": None,
          "fold_db": 0.1, "band_fold_db": 0.5, "corr_drop": 0.05, "band_corr_drop": 0.1, "band_corr_min": None, "score_gain": 0.002}
ADD = {"hf_ratio": (0.99, 2.0)}
CLEAN = {"hf_ratio": (0.5, 1.05), "peak_drop_db": 0.5, "fold_db": 0.3, "band_fold_db": None, "band_corr_drop": None}


def _db(a: float, b: float) -> float:
    return 10.0 * math.log10(max(a, 1e-30) / max(b, 1e-30))


class _Spectra:
    """中、侧和它们的改动量在“频段里、频段外、整条”的能量和互能量，另加频段外的改动在每一小块里有多大。混几成都从这一遍里算，不用重做频谱。"""

    def __init__(self, dry: np.ndarray, wet: np.ndarray, sr: int, band_hz, guard: float):
        self.stereo = dry.shape[1] == 2
        d = wet - dry
        z = [0.5 * (v[:, 0] + q * v[:, 1]) for v in (dry, d) for q in (1, -1)] if self.stereo else [dry[:, 0], d[:, 0]]
        k, n = len(z), 1 << int(round(math.log2(sr * 0.17)))                       # 48 kHz 时 8192 点、一半重叠，窗的平方和恒为 1：各帧能量加起来正好是总能量
        win = np.sin(np.pi / 2 * np.sin(np.pi * (np.arange(n) + 0.5) / n) ** 2)    # Vorbis 用的窗：很响的一条线漏到 100 Hz 以外的只有 −76 dB（根号汉宁窗是 −60），不会误算成频段外的改动
        z, short = np.stack(z), max(n - len(d), 0)
        z = np.pad(z, ((0, 0), (short // 2, short - short // 2)))
        skip = (z.shape[1] - n) % (n // 2) // 2                                    # 只用整个窗都在文件里的帧，零头两边平分：声音在文件头尾被切断，断口是宽频的，会误算成频段外的改动
        fr = np.lib.stride_tricks.sliding_window_view(z, n, axis=1)[:, skip :: n // 2]
        spans = [(float(lo), sr / 2 if hi is None else min(float(hi), sr / 2)) for lo, hi in (band_hz or [(0.0, None)])]
        f = np.fft.rfftfreq(n, 1.0 / sr)
        away = np.min([np.maximum(np.maximum(lo - f, f - hi), 0.0) for lo, hi in spans], axis=0)
        part = {"in": away == 0, "out": away > guard}
        part["gap"] = ~(part["in"] | part["out"])
        part["between"] = part["out"] & (f > min(s[0] for s in spans)) & (f < max(s[1] for s in spans))
        self.has_outside, self.has_between = bool(part["out"].any()), bool(part["between"].any())
        self.G = {q: np.zeros((k, k)) for q in part}
        half, mid = k // 2, slice(n // 4, n - n // 4)                              # 每帧中间一半首尾相接，正好铺满整条
        tot, leak, top, pop = [], [], [], []
        for a in range(0, fr.shape[1], 128):
            x = fr[:, a : a + 128]
            Z = sfft.rfft(x * win, axis=2, workers=_WORKERS)
            for q, m in part.items():
                V = Z[:, :, m].reshape(k, -1)
                V = np.concatenate([V.real, V.imag], axis=1)
                self.G[q] += V @ V.T
            if self.has_outside:
                D = Z[half:] * part["out"]
                tot.append(np.sum(Z[:half].real ** 2 + Z[:half].imag ** 2, axis=(0, 2)))
                leak.append(np.sum(D.real ** 2 + D.imag ** 2, axis=(0, 2)))
                top.append(np.abs(x[:half, :, mid]).sum(axis=0).max(axis=1))       # |中| + |侧| 就是左右两边里较大的那个
                pop.append((np.abs(sfft.irfft(D, n, axis=2, workers=_WORKERS)[:, :, mid]).sum(axis=0) / win[mid]).max(axis=1))
        self.G["all"] = self.G["in"] + self.G["out"] + self.G["gap"]
        self.local = {}
        if self.has_outside:                                                       # 比整首平均还低 50 dB 以上的安静块，按低 50 dB 算：再小就听不见了
            tot, leak, top, pop = (np.concatenate(v) for v in (tot, leak, top, pop))
            edge = [np.abs(v).reshape(2, half, -1).sum(axis=1).max(axis=1) for v in (z[:, : skip + n // 4], z[:, skip + (len(tot) + 1) * (n // 2) - n // 4 :])]
            floor = 10 ** -2.5 * top.max()
            worst = {"local_snr_db": (tot + 1e-5 * tot.mean()) / np.maximum(leak, 1e-30), "local_peak_db": ((top + floor) / np.maximum(pop, 1e-15)) ** 2,
                     "edge_peak_db": np.array([((a + floor) / max(b, 1e-15)) ** 2 for a, b in edge])}
            when = lambda q, i: ("开头", "结尾")[i] if q == "edge_peak_db" else f"{(skip + (i + 1) * (n // 2)) / sr:.1f} 秒附近"  # noqa: E731
            self.local = {q: (10 * math.log10(max(float(v.min()), 1e-30)), when(q, int(np.argmin(v)))) for q, v in worst.items()}

    def at(self, mix: float, where: str) -> tuple[float, float, float]:
        """(中声道能量, 侧声道能量, 中侧互能量)；单声道的后两个是 0。"""
        G = self.G[where]
        if not self.stereo:
            v = np.array([1.0, mix])
            return float(v @ G @ v), 0.0, 0.0
        m, s = np.array([1.0, 0.0, mix, 0.0]), np.array([0.0, 1.0, 0.0, mix])
        return float(m @ G @ m), float(s @ G @ s), float(m @ G @ s)

    def change(self, mix: float, where: str = "out") -> float:
        """改动量在频段以外（或几段之间）的能量。"""
        half = len(self.G[where]) // 2
        return float(np.trace(self.G[where][half:, half:])) * mix * mix


def _corr(e: tuple[float, float, float]) -> float | None:
    m, s, x = e
    d = (m + s) ** 2 - (2 * x) ** 2
    return (m - s) / math.sqrt(d) if d > 1e-30 else None


def gate(dry, wet, sr, *, band_hz=None, score=None, limits=None, steps=(1.0, 0.75, 0.5, 0.25)) -> dict:
    """依次试 100%、75%、50%、25%，第一个全过的就用；全不过就旁路，返回 dry 本身。

    dry、wet    同形状的 (n,) 或 (n, ch)；band_hz 是 (起, 止)，止写 None = 到顶；几段不相连的写成 [(起, 止), …]，中间没写进去的也算频段外，
                而且单独和那里原来的声音比一遍。不给就当整个频段都在处理。
    score       y -> 数，越小越好；不给就不查这一项。limits 覆盖 LIMITS 里的键，写 None = 不查这一项。
    返回 {"y", "mix", "status": "run|reduced|bypass", "why", "tried": [...]}。旁路时 y 就是传进来的 dry，mix 是 0。
    """
    lim = {**LIMITS, **(limits or {})}
    unknown = sorted(set(lim) - set(LIMITS))
    if unknown:
        raise ValueError(f"保真门没有这些限值: {', '.join(unknown)}")
    out = {"y": dry, "mix": 0.0, "status": "bypass", "why": "", "tried": []}
    if np.shape(dry) != np.shape(wet):
        return {**out, "why": f"处理前后形状不同: {np.shape(dry)} 和 {np.shape(wet)}"}
    a, b = as2d(dry), as2d(wet)
    if not a.shape[0] or a.shape[1] > 2:
        return {**out, "why": "空信号，或者不是单声道、立体声"}
    if not (np.all(np.isfinite(a)) and np.all(np.isfinite(b))):
        return {**out, "why": "有非有限数"}
    if np.array_equal(a, b):
        return {**out, "why": "处理前后一样"}
    bands = None if band_hz is None else [band_hz] if np.ndim(band_hz[0]) == 0 else list(band_hz)
    sp = _Spectra(a, b, int(sr), bands, float(lim["guard_hz"] or 0.0))
    split = bands is not None and sp.has_outside                                  # 频段里、频段外分开看
    peak0, s0 = common.true_peak_db(a), None
    base = {q: sp.at(0.0, q) for q in ("in", "all")}
    for mix in steps:
        mix = float(mix)
        y = wet if mix == 1.0 else np.asarray(dry) + mix * (np.asarray(wet) - np.asarray(dry))
        rec: dict = {"mix": mix}
        bad: list[str] = []
        now = sp.at(mix, "in")
        if split:
            for q, name, zh in (("out", "outside", "频段外"), ("between", "between", "几段之间")):
                if q == "between" and not sp.has_between:
                    continue
                rec[f"{name}_snr_db"] = v = round(min(_db(sum(sp.at(0.0, q)[:2]), sp.change(mix, q)), 200.0), 1)
                if lim["snr_db"] is not None and v < lim["snr_db"]:
                    bad.append(f"{zh}的信噪比 {v:g} dB，不到 {lim['snr_db']:g}")
            for q, zh in (("local_snr_db", "，频段外改动只比那一块低"), ("local_peak_db", "，频段外改动的峰值只比那一块低"), ("edge_peak_db", "不到 0.1 秒里，改动的峰值只比原来的声音低")):
                v, at = sp.local[q]
                rec[q] = round(min(v - 20 * math.log10(mix), 200.0), 1)
                if lim[q] is not None and rec[q] < lim[q]:
                    bad.append(f"{at}{zh} {rec[q]:g} dB，不到 {lim[q]:g}")
        rec["band_ratio"] = round((now[0] + now[1]) / max(base["in"][0] + base["in"][1], 1e-30), 4)
        if lim["hf_ratio"] is not None and not lim["hf_ratio"][0] <= rec["band_ratio"] <= lim["hf_ratio"][1]:
            bad.append(f"频段能量变成 {rec['band_ratio']:g} 倍，不在 {lim['hf_ratio'][0]:g}–{lim['hf_ratio'][1]:g}")
        rec["true_peak_change_db"] = round(common.true_peak_db(as2d(y)) - peak0, 3)
        if lim["peak_rise_db"] is not None and rec["true_peak_change_db"] > lim["peak_rise_db"]:
            bad.append(f"真峰值高了 {rec['true_peak_change_db']:g} dB，上限 {lim['peak_rise_db']:g}")
        if not split and lim["peak_drop_db"] is not None and rec["true_peak_change_db"] < -lim["peak_drop_db"]:
            bad.append(f"真峰值低了 {-rec['true_peak_change_db']:g} dB，起音可能被削")
        if sp.stereo:
            rec["mono_change_db"] = round(_db(now[0], base["in"][0]), 3)
            for q, name, fold, drop in (("in", "band", "band_fold_db", "band_corr_drop"), ("all", "whole", "fold_db", "corr_drop")):
                e, e0, zh = sp.at(mix, q), base[q], "频段里" if q == "in" else "整条"
                more = _db(e[0] + e[1], e[0]) - _db(e0[0] + e0[1], e0[0])
                rec[f"fold_{name}_change_db"] = round(more, 3)
                judge = (q == "in") == split                                      # 给了频段只看频段里，没给才看整条
                if judge and lim[fold] is not None and more > lim[fold]:
                    bad.append(f"折成单声道的损失多了 {more:.2f} dB（{zh}），上限 {lim[fold]:g}")
                c, c0 = _corr(e), _corr(e0)
                if c is None or c0 is None:
                    continue
                rec[f"corr_{name}_change"] = round(c - c0, 4)
                if judge and lim[drop] is not None and c0 - c > lim[drop]:
                    bad.append(f"左右相关降了 {c0 - c:.3f}（{zh}），上限 {lim[drop]:g}")
                if judge and q == "in" and lim["band_corr_min"] is not None and c < min(c0, lim["band_corr_min"]):
                    bad.append(f"左右相关从 {c0:.2f} 降到 {c:.2f}（{zh}），不能低过 {lim['band_corr_min']:g}")
        if score is not None and lim["score_gain"] is not None and not bad:       # 最费时间，别的都过了才问
            if s0 is None:
                s0 = score(dry)
            s1 = score(y)
            if s0 is None or s1 is None or not (math.isfinite(s0) and math.isfinite(s1)):
                bad.append("毛病指标量不出来")
            else:
                rec["score"] = [round(float(s0), 5), round(float(s1), 5)]
                if s0 - s1 < lim["score_gain"] * mix:
                    bad.append(f"毛病没有变轻（{s0:.4g} → {s1:.4g}）")
        rec["fail"] = bad
        out["tried"].append(rec)
        if not bad:
            return {**out, "y": y, "mix": mix, "status": "run" if mix == 1.0 else "reduced",
                    "why": "各项都过" if mix == 1.0 else f"用 {mix:.0%}；再多就不行：{'；'.join(out['tried'][-2]['fail'])}" if len(out["tried"]) > 1 else f"用 {mix:.0%}"}
    return {**out, "why": f"最少的一档（{float(steps[-1]):.0%}）也没过：{'；'.join(out['tried'][-1]['fail'])}" if out["tried"] else "没有给比例"}
