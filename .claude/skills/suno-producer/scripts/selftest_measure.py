"""selftest_measure.py — 后期测量（post_measure.py）的自测：全部用自己合成的、真值已知的信号。

用法  sp.py selftest-measure [--only 关键字]     （没登记进 sp.py 之前：python selftest_measure.py）
输出  逐条 [PASS] / [FAIL]，末行“后期测量自测: N/M 通过”。
退出码  0 全过；1 有没过的。

不读 projects 里的任何文件，不联网；临时文件写在系统临时目录，跑完删掉。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy import signal

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import post_measure as pm  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
RATES = (44100, 48000)


def check(name: str, ok, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""), flush=True)


def near(name: str, got, want: float, tol: float, unit: str = "") -> None:
    ok = got is not None and abs(got - want) <= tol
    check(name, ok, f"量到 {got}，应为 {want:g}±{tol:g} {unit}".rstrip())


# ---------------------------------------------------------------- 合成信号
def rng(seed: int):
    return np.random.default_rng(seed)


def colored(n: int, sr: int, slope_db_oct: float, seed: int, rms: float = 0.1) -> np.ndarray:
    """谱斜率已知的高斯噪声（逐频点每倍频程 slope dB；白 0，粉 -3.01）。10 Hz 以下清零。"""
    X = np.fft.rfft(rng(seed).standard_normal(n))
    f = np.fft.rfftfreq(n, 1.0 / sr)
    g = np.zeros(f.size)
    ok = f >= 10.0
    g[ok] = (f[ok] / 1000.0) ** (slope_db_oct / (20 * math.log10(2)))
    y = np.fft.irfft(X * g, n)
    return y * rms / np.sqrt(np.mean(y ** 2))


def pink(n: int, sr: int, seed: int, rms: float = 0.1) -> np.ndarray:
    return colored(n, sr, -20 * math.log10(2) / 2, seed, rms)


def sine(n: int, sr: int, f: float, amp: float = 0.1, ph: float = 0.0) -> np.ndarray:
    return amp * np.sin(2 * np.pi * f * np.arange(n) / sr + ph)


def brick(x: np.ndarray, sr: int, lo: float | None, hi: float | None) -> np.ndarray:
    """频域直接切（理想砖墙）。"""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(x.size, 1.0 / sr)
    if lo is not None:
        X[f < lo] = 0
    if hi is not None:
        X[f > hi] = 0
    return np.fft.irfft(X, x.size)


def st(a: np.ndarray, b: np.ndarray | None = None) -> np.ndarray:
    return np.stack([a, a if b is None else b], axis=1)


def tone(n: int, sr: int, f0, amp: float = 0.1) -> np.ndarray:
    """类似浊音的谐波音：到 4 kHz 为止、每倍频程 -9 dB。f0 是常数或逐样本的数组。"""
    f0 = np.broadcast_to(np.asarray(f0, dtype=float), (n,))
    ph = 2 * np.pi * np.cumsum(f0) / sr
    y = np.zeros(n)
    for k in range(1, int(4000 / f0.max()) + 1):
        y += k ** -1.5 * np.sin(k * ph + 0.7 * k)
    return y * amp / np.sqrt(np.mean(y ** 2))


def fade(y: np.ndarray, sr: int, ms: float = 8.0) -> np.ndarray:
    k = min(int(ms * sr / 1000), y.size // 2)
    w = np.ones(y.size)
    r = 0.5 - 0.5 * np.cos(np.pi * np.arange(k) / k)
    w[:k], w[y.size - k:] = r, r[::-1]
    return y * w


def cents(x: float) -> float:
    return 2 ** (x / 1200)


def vocal(sr: int, notes: list[dict], seed: int = 5, sib_db: float = -10.0, breath_db: float = -20.0, vib=(0.0, 0.0), sib: bool = True,
          breath: bool = True, plosive: int = 0) -> tuple[np.ndarray, dict]:
    """假人声：每个音 = [气口 0.3 s] + [齿音 0.1 s] + 浊音 0.9 s + 停 0.4 s。电平都相对浊音的均方根（0.1）。"""
    out, info = [], {"breath": 0, "sib": 0, "plosive": 0}
    r = rng(seed)
    for i, nt in enumerate(notes):
        gap = np.zeros(int(0.4 * sr))
        seg = [gap]
        if breath:
            k = int(0.3 * sr)
            b = brick(colored(k, sr, -6.0, seed * 100 + i), sr, 500, 9000)
            seg.append(fade(b * 0.1 * 10 ** (breath_db / 20) / np.sqrt(np.mean(b ** 2)), sr, 30))
            info["breath"] += 1
        if sib:
            k = int(0.1 * sr)
            s = brick(r.standard_normal(k), sr, 5500, 9500)
            seg.append(fade(s * 0.1 * 10 ** (sib_db / 20) / np.sqrt(np.mean(s ** 2)), sr, 5))
            info["sib"] += 1
        n = int(0.9 * sr)
        t = np.arange(n) / sr
        f0 = nt["hz"] * 2 ** (vib[1] / 1200 * np.sin(2 * np.pi * vib[0] * t))
        v = fade(tone(n, sr, f0), sr, 10)
        if i < plosive:
            k = int(0.06 * sr)
            v[:k] += 0.45 * np.sin(2 * np.pi * 35 * np.arange(k) / sr) * np.hanning(k)
            info["plosive"] += 1
        seg.append(v)
        out.append(np.concatenate(seg))
    return np.concatenate(out + [np.zeros(int(0.4 * sr))]), info


def drum_hits(n: int, sr: int, times, tau: float, seed: int, amp: float = 0.5, lo=None, hi=None) -> np.ndarray:
    """噪声鼓：瞬间起音，振幅按 exp(-t/tau) 衰减。"""
    y = np.zeros(n)
    r = rng(seed)
    for t in times:
        i = int(t * sr)
        k = min(n - i, int(8 * tau * sr))
        y[i: i + k] += amp * r.standard_normal(k) / 3 * np.exp(-np.arange(k) / sr / tau)
    return brick(y, sr, lo, hi) if lo or hi else y


def m1(x, sr, role=None, **kw) -> dict:
    return pm.measure_track(x, sr, role, **kw)["metrics"]


# ---------------------------------------------------------------- 各组
def t_registry() -> None:
    need = ("lufs_i lra_lu true_peak_dbtp sample_peak_dbfs crest_db plr_db psr_db dc_offset clip_runs clip_longest_samples click_count noise_floor_dbfs silence_ratio "
            "hf_cutoff_hz hf_cliff_db hf_cliff_db_oct spectral_tilt_db_oct band_presence_db band_presence_dev_db resonance_count resonance_max_db resonance_max_hz low_corr stereo_corr "
            "width_db balance_db mono_fold_loss_db sibilance_ratio_db plosive_count breath_count breath_level_db reverb_tail_s reverb_level_db f0_voiced_ratio pitch_dev_cents "
            "vibrato_rate_hz vibrato_depth_cents onset_density_hz bleed_db vocal_to_inst_db vocal_masked_ratio pair_polarity pair_lag_samples kick_bass_overlap stems_residual_db "
            "consonant_loss_db").split()
    miss = [k for k in need if k not in pm.METRICS]
    check("登记表 任务要求的指标都在", not miss, f"共 {len(pm.METRICS)} 个" + (f"，缺 {miss}" if miss else ""))
    bad = [m.name for m in pm.METRICS.values() if not (m.unit and m.meaning and m.how and m.source) or m.scope not in ("track", "mix", "stem", "pair", "compare")]
    check("登记表 每项都写了单位、含义、算法、出处", not bad, str(bad or ""))
    x = st(pink(3 * 48000, 48000, 1))
    r = pm.measure_track(x, 48000, "lead_vocals")
    extra = [k for k in r["metrics"] if k not in pm.METRICS]
    check("登记表 输出里没有登记表以外的名字", not extra, str(extra or ""))
    check("登记表 不是人声的角色不出人声指标", "f0_median_hz" not in pm.measure_track(x, 48000, "bass")["metrics"])


def t_loudness() -> None:
    import pyloudnorm as pyln

    for sr in RATES:
        n = 10 * sr
        x = st(sine(n, sr, 997, 0.1))
        q = m1(x, sr)
        near(f"响度 立体声 997 Hz 正弦峰值 -20 dBFS（{sr}）", q["lufs_i"], -20.0, 0.1, "LUFS")
        near(f"响度 单声道同一正弦低 3.01（{sr}）", m1(x[:, :1], sr)["lufs_i"], -23.01, 0.1, "LUFS")
        near(f"响度 短时最大值等于积分（{sr}）", q["lufs_s_max"], q["lufs_i"], 0.05, "LUFS")
        near(f"动态 正弦峰均比（{sr}）", q["crest_db"], 3.01, 0.05, "dB")
        y = st(pink(20 * sr, sr, 2) * np.repeat(rng(3).uniform(0.05, 1.0, 40), sr // 2), pink(20 * sr, sr, 4) * 0.5)
        near(f"响度 忽大忽小的噪声和 pyloudnorm 对照（{sr}）", pm.lufs_i(y, sr), float(pyln.Meter(sr).integrated_loudness(y)), 0.05, "LUFS")
    sr = 48000
    x = np.concatenate([sine(20 * sr, sr, 1000, 0.1), sine(20 * sr, sr, 1000, 0.1 * 10 ** -0.5)])
    near("响度范围 -20 和 -30 dBFS 各 20 秒（EBU Tech 3342 例 1）", m1(st(x), sr)["lra_lu"], 10.0, 1.0, "LU")
    x = np.concatenate([sine(20 * sr, sr, 1000, 0.1), sine(20 * sr, sr, 1000, 0.1 * 10 ** 0.25)])
    near("响度范围 -20 和 -15 dBFS 各 20 秒（EBU Tech 3342 例 2）", m1(st(x), sr)["lra_lu"], 5.0, 1.0, "LU")
    q = m1(st(sine(4 * sr, sr, sr / 4, 0.5, math.pi / 4)), sr)
    near("真峰值 采样点错开波峰的 fs/4 正弦", q["true_peak_dbtp"], -6.02, 0.15, "dBTP")
    near("样本峰值 同一信号低 3.01", q["sample_peak_dbfs"], -9.03, 0.02, "dBFS")
    n = 12 * sr
    x = pink(n, sr, 6, 0.05)
    x[::sr] = 0.5  # 每秒一个样本的尖峰：3 s 窗里的峰值都是 0.5
    q = m1(st(x), sr)
    near("PSR 已知样本峰值减短时响度", q["psr_db"], 20 * math.log10(0.5) - q["lufs_s_max"], 0.4, "dB")
    x = np.tile(np.concatenate([np.full(sr, 0.2), np.full(sr, 0.02)]), 5) * sine(10 * sr, sr, 500, 1.0)
    near("发声段均方根 不被安静段拉低", m1(st(x), sr)["active_rms_dbfs"], 10 * math.log10((0.2 ** 2 + 0.02 ** 2) / 4), 0.2, "dBFS")


def t_defects() -> None:
    for sr in RATES:
        n = 4 * sr
        x = st(pink(n, sr, 11, 0.05))
        x[:, 1] += 0.01
        near(f"直流 只加在右声道的 0.01（{sr}）", m1(x, sr)["dc_offset"], 0.01, 1e-4)
        t = np.arange(n) / sr
        y = np.clip(0.9 * np.sin(2 * np.pi * 101 * t), -0.6, 0.6)
        q = m1(st(y), sr)
        near(f"削波 101 Hz 正弦削到 0.6，每周期 2 段（{sr}）", q["clip_runs"], 2 * 101 * 4, 2, "段")
        want = sr / 101 * (math.pi - 2 * math.asin(0.6 / 0.9)) / (2 * math.pi)
        near(f"削波 最长一段（{sr}）", q["clip_longest_samples"], want, 2, "样本")
        q = m1(st(0.9 * np.sin(2 * np.pi * 40 * t)), sr)
        check(f"削波 没削的 40 Hz 正弦不误报（{sr}）", q["clip_runs"] == 0, f"{q['clip_runs']} 段")
        v = pink(n, sr, 12, 0.035)
        pos = np.array([0.31, 0.77, 1.234, 1.9, 2.5, 3.01, 3.6])
        v[(pos * sr).astype(int)] += 0.4
        r = pm.measure_track(st(v), sr)
        got = np.array(r["detail"]["click_times_s"])
        ok = r["metrics"]["click_count"] == 7 and np.all(np.abs(got - pos) < 0.0015)
        check(f"咔哒 粉噪里 7 个单样本跳变，个数和位置（{sr}）", ok, f"{got.tolist()}")
        d = drum_hits(n, sr, np.arange(0.2, 3.8, 0.25), 0.05, 13)
        q = m1(st(d), sr)
        check(f"咔哒 噪声鼓的起音不误报（{sr}）", q["click_count"] == 0, f"{q['click_count']} 个")
    sr = 48000
    n = 6 * sr
    q = m1(st(np.full(n, 0.0) + np.clip(sine(n, sr, 200, 1.4), -1, 1)), sr)
    check("满刻度样本 削到 0 dBFS 的正弦能数出来", q["over_fs_count"] > 1000 and q["clip_runs"] > 2000, f"{q['over_fs_count']} 个样本，{q['clip_runs']} 段")
    noise = 10 ** (-70 / 20) * rng(14).standard_normal(n)
    x = noise.copy()
    for k in range(3):
        x[2 * k * sr: (2 * k + 1) * sr] += sine(sr, sr, 440, 0.2)
    q = m1(st(x), sr)
    near("底噪 间断正弦下面的 -70 dBFS 白噪", q["noise_floor_dbfs"], -70.0, 1.0, "dBFS")
    near("停顿处电平 相对正弦", q["gap_level_db"], -70 - 20 * math.log10(0.2 / math.sqrt(2)), 1.0, "dB")
    near("静音占比 一半时间在 -60 以下", q["silence_ratio"], 0.5, 0.02)
    z = np.concatenate([np.zeros(sr), sine(3 * sr, sr, 440, 0.2), np.zeros(2 * sr)])
    q = m1(st(z), sr)
    near("数字静音占比 6 秒里 3 秒", q["digital_silence_ratio"], 0.5, 0.02)
    near("开头静音", q["lead_silence_s"], 1.0, 0.11, "s")
    near("结尾静音", q["tail_silence_s"], 2.0, 0.11, "s")


def t_spectrum() -> None:
    for sr in RATES:
        n = 12 * sr
        for nm, sl, want in (("白噪", 0.0, 0.0), ("粉噪", -10 * math.log10(2), -3.01), ("每倍频程 -5 dB 的噪声", -5.0, -5.0)):
            near(f"倾斜 {nm}（{sr}）", m1(st(colored(n, sr, sl, 21)), sr)["spectral_tilt_db_oct"], want, 0.15, "dB/oct")
        w = colored(n, sr, -10 * math.log10(2), 22)
        for fc in (16000.0, 11000.0):
            q = m1(st(brick(w, sr, None, fc)), sr)
            near(f"高频截止 粉噪切在 {fc:g}（{sr}）", q["hf_cutoff_hz"], fc, 150, "Hz")
            check(f"截断陡度 砖墙很陡、很深（{sr}，{fc:g}）", q["hf_cliff_db"] > 40 and (q["hf_cliff_db_oct"] or 0) > 500, f"深 {q['hf_cliff_db']} dB，{q['hf_cliff_db_oct']} dB/oct")
        r = pm.measure_track(st(w), sr)
        check(f"高频截止 没切的粉噪不报截断（{sr}）", not r["detail"]["hf_has_cliff"] and r["metrics"]["hf_cutoff_hz"] > 0.44 * sr, f"上沿 {r['metrics']['hf_cutoff_hz']} Hz，落差 {r['metrics']['hf_cliff_db']} dB")
        soft = signal.sosfilt(signal.butter(1, 5000, fs=sr, output="sos"), w)
        check(f"高频截止 一阶低通的缓滚降不当截断（{sr}）", not pm.measure_track(st(soft), sr)["detail"]["hf_has_cliff"])
        shp = r["detail"]["band_shape_db"]
        off = max(abs(shp[k]) for k in pm.BANDS if k != "air" and k != "sub")
        check(f"频带形状 粉噪每倍频程一样多（{sr}）", off < 0.6, f"最大偏离 {off:.2f} dB")
    sr = 48000
    n = 12 * sr
    q = m1(st(sine(n, sr, 3000, 0.1)), sr)
    near("频带占比 3 kHz 正弦全在 2–5 kHz", q["band_presence_db"], 0.0, 0.05, "dB")
    near("谱重心 3 kHz 正弦", q["centroid_hz"], 3000, 15, "Hz")
    tg = pm.load_targets("pop")
    q = m1(st(pink(n, sr, 23)), sr, "mix", targets=tg)
    want = -tg["band_target"]["bands"]["low_mid"]["value"]
    near("频带偏差 粉噪对目标 = 0 减目标值", q["band_low_mid_dev_db"], want, 0.4, "dB")
    p = pink(n, sr, 24)
    q0 = pm.measure_track(st(p), sr)
    check("共振 粉噪里没有", q0["metrics"]["resonance_count"] == 0 and q0["metrics"]["hf_ring_count"] == 0, f"最大起伏 {q0['metrics']['resonance_max_db']} dB")
    for f0, g, qf in ((900.0, 10.0, 8.0), (3000.0, 8.0, 10.0)):
        A, w0 = 10 ** (g / 40), 2 * math.pi * f0 / sr
        al = math.sin(w0) / 2 / qf
        y = signal.lfilter([1 + al * A, -2 * math.cos(w0), 1 - al * A], [1 + al / A, -2 * math.cos(w0), 1 - al / A], p)
        r = pm.measure_track(st(y), sr)["metrics"]
        ok = r["resonance_count"] == 1 and abs(r["resonance_max_hz"] / f0 - 1) < 0.03 and g - 5 < r["resonance_max_db"] <= g + 0.5
        check(f"共振 粉噪加 {f0:g} Hz +{g:g} dB 的钟形", ok, f"{r['resonance_count']} 个，{r['resonance_max_hz']} Hz，突出 {r['resonance_max_db']} dB")
    r = pm.measure_track(st(p + sine(n, sr, 12000, 0.006)), sr)
    ring = r["detail"]["hf_rings"]
    check("高频细线 12 kHz 弱正弦", len(ring) == 1 and abs(ring[0]["hz"] - 12000) < 10, str(ring))
    near("次低频占比 20 Hz 以下", m1(st(sine(n, sr, 12, 0.1) + sine(n, sr, 200, 0.1)), sr)["subsonic_share_db"], 0.0, 0.3, "dB")


def t_stereo() -> None:
    for sr in RATES:
        n = 10 * sr
        a, b = pink(n, sr, 31), pink(n, sr, 32)
        rho = 0.6
        q = m1(st(a, rho * a + math.sqrt(1 - rho ** 2) * b), sr)
        near(f"相关 构造的 0.6（{sr}）", q["stereo_corr"], rho, 0.02)
        near(f"宽度 相关 0.6 时的理论值（{sr}）", q["width_db"], 10 * math.log10((1 - rho) / (1 + rho)), 0.2, "dB")
        near(f"折叠损失 相关 0.6 时的理论值（{sr}）", q["mono_fold_loss_db"], 10 * math.log10(2 / (1 + rho)), 0.1, "dB")
        d = int(0.005 * sr)
        r = pm.measure_track(st(a, np.concatenate([np.zeros(d), a[:-d]])), sr)
        near(f"左右时间差 右声道晚 5 ms（{sr}）", r["metrics"]["lr_lag_ms"], -d / sr * 1000, 0.03, "ms")
        check(f"立体声类型 延迟式展宽（{sr}）", r["detail"]["stereo_kind"] == "延迟式展宽", r["detail"]["stereo_kind"])
    sr, n = 48000, 10 * 48000
    a, b = pink(n, sr, 31), pink(n, sr, 32)
    r = pm.measure_track(st(a), sr)
    q = r["metrics"]
    check("完全一样的两声道", q["stereo_corr"] == 1.0 and q["mono_fold_loss_db"] == 0.0 and q["lr_lag_ms"] == 0.0 and r["detail"]["stereo_kind"] == "实际单声道",
          f"相关 {q['stereo_corr']}，折叠 {q['mono_fold_loss_db']} dB，{r['detail']['stereo_kind']}")
    q = m1(st(a, -a), sr)
    check("完全反相的两声道", q["stereo_corr"] == -1.0 and q["neg_corr_ratio"] == 1.0 and q["mono_fold_loss_db"] >= 60, f"相关 {q['stereo_corr']}，折叠损失 {q['mono_fold_loss_db']} dB")
    near("左右平衡 右声道响 3 dB", m1(st(a, a * 10 ** 0.15), sr)["balance_db"], 3.0, 0.02, "dB")
    lo, hi = brick(a, sr, None, 118), brick(a, sr, 300, None)
    q = m1(st(lo + hi, -lo + hi), sr)
    check("低频反相、其余同相", q["low_corr"] < -0.9 and q["low_width_db"] > 10 and q["mono_fold_worst_hz"] in (63, 125), f"低频相关 {q['low_corr']}，掉得最多的带 {q['mono_fold_worst_hz']} Hz")
    half = np.where(np.arange(n) < n // 4, -1.0, 1.0)
    near("反相时间占比 前四分之一反相", m1(st(a, a * half), sr)["neg_corr_ratio"], 0.25, 0.02)
    r = pm.measure_track(st(a, b), sr)
    check("左右不相关", abs(r["metrics"]["stereo_corr"]) < 0.05 and r["detail"]["stereo_kind"] == "去相关式展宽", f"相关 {r['metrics']['stereo_corr']}，{r['detail']['stereo_kind']}")
    near("折叠损失 不相关时 3.01", r["metrics"]["mono_fold_loss_db"], 3.01, 0.1, "dB")


def t_transient_space() -> None:
    for sr in RATES:
        n = 12 * sr
        ts = np.arange(0.25, 11.6, 0.25)
        for tau in (0.03, 0.12):
            d = drum_hits(n, sr, ts, tau, 41)
            q = m1(st(d), sr, "drums")
            near(f"瞬态密度 每秒 4 下，余音 {tau * 1000:g} ms（{sr}）", q["onset_density_hz"], len(ts) / 12, 0.1, "个/s")
            P = lambda a, b: tau / 2 * (math.exp(-2 * a / tau) - math.exp(-2 * b / tau)) / (b - a)  # noqa: E731  指数衰减在 [a,b] 的平均功率
            near(f"瞬态突出度 指数衰减的理论值（{sr}，{tau * 1000:g} ms）", q["transient_index_db"], 10 * math.log10(P(0, 0.005) / P(0.02, 0.12)), 1.5, "dB")
        q = m1(st(pink(n, sr, 42)), sr)
        check(f"瞬态密度 平稳噪声里几乎没有起音（{sr}）", q["onset_density_hz"] < 0.5, f"{q['onset_density_hz']} 个/s")
    sr = 48000
    for rt in (0.8, 2.0):
        seg = []
        for k in range(8):
            src = np.concatenate([fade(tone(int(0.8 * sr), sr, 220.0 + 20 * k), sr, 5), np.zeros(int(1.4 * sr))])
            ir = rng(50 + k).standard_normal(int(rt * sr)) * 10 ** (-3 * np.arange(int(rt * sr)) / (rt * sr))
            wet = signal.fftconvolve(src, ir)[: src.size]
            seg.append(src + wet * 0.5 * np.sqrt(np.mean(src ** 2) / np.mean(wet ** 2)))
        y = np.concatenate(seg)
        q = m1(st(y), sr, "lead_vocals")
        near(f"混响尾 指数衰减 RT60 = {rt:g} s", q["reverb_tail_s"], rt, 0.15 * rt, "s")
        wetlv = q["reverb_level_db"]
        check(f"收声后电平 RT60 = {rt:g} s 时在 -30 和 -3 dB 之间", wetlv is not None and -30 < wetlv < -3, f"{wetlv} dB")
    y = np.concatenate([np.concatenate([fade(tone(int(0.8 * sr), sr, 220.0 + 20 * k), sr, 5), np.zeros(int(0.7 * sr))]) for k in range(8)])
    q = m1(st(y), sr, "lead_vocals")
    check("收声后电平 干的短音到封底", q["reverb_level_db"] is not None and q["reverb_level_db"] <= -50, f"{q['reverb_level_db']} dB")


def t_vocal() -> None:
    for sr in RATES:
        bad = []
        for f in (82.4, 110.0, 220.0, 440.0, 880.0):
            f0, _ = pm.track_f0(tone(sr, sr, f), sr)
            v = f0[np.isfinite(f0)]
            e = 1200 * math.log2(np.median(v) / f) if v.size else 999
            if v.size < 80 or abs(e) > 3:
                bad.append((f, v.size, round(e, 1)))
        check(f"基频 82–880 Hz 谐波音误差 3 音分以内（{sr}）", not bad, str(bad or ""))
        f0, _ = pm.track_f0(rng(60).standard_normal(3 * sr) * 0.1, sr)
        check(f"基频 白噪几乎不报有声（{sr}）", np.isfinite(f0).mean() < 0.05, f"{np.isfinite(f0).mean():.3f}")
        notes = [{"hz": 220.0 * cents(100 * s + 20)} for s in (0, 2, 4, 5, 7, 5, 4, 2, 0, 3)]
        x, info = vocal(sr, notes, vib=(5.5, 50.0))
        r = pm.measure_track(st(x), sr, "lead_vocals")
        q = r["metrics"]
        near(f"颤音率 5.5 Hz（{sr}）", q["vibrato_rate_hz"], 5.5, 0.3, "Hz")
        near(f"颤音深度 ±50 音分（{sr}）", q["vibrato_depth_cents"], 50.0, 6.0, "音分")
        near(f"颤音占比 每个长音都有（{sr}）", q["vibrato_ratio"], 1.0, 0.11)
        x, info = vocal(sr, notes)
        r = pm.measure_track(st(x), sr, "lead_vocals")
        q = r["metrics"]
        near(f"整体音高偏移 +20 音分（{sr}）", q["tuning_offset_cents"], 20.0, 2.0, "音分")
        check(f"音准偏差 只有整体偏移时接近 0（{sr}）", q["pitch_dev_p90_cents"] is not None and q["pitch_dev_p90_cents"] <= 3, f"P90 {q['pitch_dev_p90_cents']} 音分")
        check(f"颤音占比 直音为 0（{sr}）", q["vibrato_ratio"] == 0.0, str(q["vibrato_ratio"]))
        near(f"齿音比 齿音比浊音低 10 dB（{sr}）", q["sibilance_ratio_db"], -10.0, 1.5, "dB")
        near(f"齿音对元音的电平差（{sr}）", q["ess_to_vowel_db"], -10.0, 1.5, "dB")
        check(f"齿音频率落在 5.5–9.5 kHz（{sr}）", q["sibilance_hz"] and 5300 <= q["sibilance_hz"] <= 9800, f"{q['sibilance_hz']} Hz")
        near(f"齿音次数（{sr}）", q["sibilance_per_min"], info["sib"] / (x.size / sr) * 60, 0.6, "次/分")
        near(f"气口段数（{sr}）", q["breath_count"], info["breath"], 1, "段")
        near(f"气口电平 -20 dB（{sr}）", q["breath_level_db"], -20.0, 2.5, "dB")
        check(f"爆破音 没有时为 0（{sr}）", q["plosive_count"] == 0, str(q["plosive_count"]))
        x2, info = vocal(sr, notes, plosive=4, breath=False)
        near(f"爆破音 4 个 35 Hz 短冲击（{sr}）", m1(st(x2), sr, "lead_vocals")["plosive_count"], 4, 0, "次")
        x3, _ = vocal(sr, notes, sib_db=-16.0)
        near(f"齿音比 齿音再压 6 dB 就低 6 dB（{sr}）", m1(st(x3), sr, "lead_vocals")["sibilance_ratio_db"] - q["sibilance_ratio_db"], -6.0, 1.0, "dB")
    sr = 48000
    dev = [0, 0, 30, 0, -30, 0, 0, 30, 0, -30]
    x, _ = vocal(sr, [{"hz": 220.0 * cents(100 * s + d)} for s, d in zip((0, 2, 4, 5, 7, 5, 4, 2, 0, 3), dev)], sib=False, breath=False)
    q = m1(st(x), sr, "lead_vocals")
    near("音准偏差 十个音里四个偏 30 音分，P90", q["pitch_dev_p90_cents"], 30.0, 3.0, "音分")
    check("音准偏差 中位数仍接近 0", q["pitch_dev_cents"] <= 3, f"{q['pitch_dev_cents']} 音分")
    near("有声占比 纯谐波音接近 1", m1(st(tone(4 * sr, sr, 300.0)), sr, "lead_vocals")["f0_voiced_ratio"], 1.0, 0.05)


def t_pair() -> None:
    for sr in RATES:
        a = pink(6 * sr, sr, 71)
        d = 137
        late = -0.5 * np.concatenate([np.zeros(d), a[:-d]])
        q = pm.measure_pair(late, a, sr)["metrics"]
        near(f"两轨 晚 137 个样本（{sr}）", q["pair_lag_samples"], 137, 0.1, "样本")
        check(f"两轨 反相（{sr}）", q["pair_polarity"] == -1 and q["pair_corr"] < -0.99, f"极性 {q['pair_polarity']}，相关 {q['pair_corr']}")
        near(f"两轨 增益 -6.02 dB（{sr}）", q["pair_gain_db"], -6.02, 0.05, "dB")
        check(f"两轨 对齐后残差很小（{sr}）", q["pair_residual_db"] < -40, f"{q['pair_residual_db']} dB")
        near(f"两轨 响度差（{sr}）", q["pair_level_diff_lu"], -6.02, 0.1, "LU")
    sr = 48000
    a = brick(pink(6 * sr, sr, 71), sr, None, 12000)
    F = np.fft.rfft(a) * np.exp(-2j * np.pi * np.fft.rfftfreq(a.size) * 10.4)
    near("两轨 小数延时 10.4 个样本", pm.measure_pair(np.fft.irfft(F, a.size), a, sr)["metrics"]["pair_lag_samples"], 10.4, 0.15, "样本")
    q = pm.measure_pair(pink(6 * sr, sr, 72), a, sr)["metrics"]
    check("两轨 不相关时不报极性", abs(q["pair_corr"]) < 0.1 and q["pair_polarity"] is None, f"相关 {q['pair_corr']}")
    b = 0.1 * pink(6 * sr, sr, 73)
    near("两轨 混了 -20 dB 别的东西时的残差", pm.measure_pair(a + b, a, sr)["metrics"]["pair_residual_db"], -20.0, 0.5, "dB")
    lo = brick(a, sr, 45, 190)
    check("两轨 低频反相时相加更小", pm.measure_pair(lo, -lo * 0.9, sr)["metrics"]["pair_low_sum_gain_db"] < -20)


def _band(sr: int):
    """一组简单的假分轨：主唱前一半在唱；鼓每 0.5 s 一下底鼓；贝斯在底鼓响时让 6 dB；吉他里漏进 -20 dB 的鼓。"""
    n = 16 * sr
    on = np.zeros(n)
    on[: 8 * sr] = 1.0
    lead = pink(n, sr, 81, 0.1) * on
    ts = np.arange(0.5, 15.6, 0.5)
    t = np.arange(n) / sr
    kick = np.zeros(n)
    env = np.ones(n)
    for x in ts:
        i, k = int(x * sr), int(0.12 * sr)
        kick[i: i + k] += 0.6 * np.sin(2 * np.pi * 60 * np.arange(k) / sr) * np.exp(-np.arange(k) / sr / 0.05)
        env[i: i + int(0.08 * sr)] = 10 ** (-6 / 20)
    drums = kick + drum_hits(n, sr, ts + 0.25, 0.06, 82, 0.3, 300, None)
    bass = 0.15 * np.sin(2 * np.pi * 83.3 * t) * env  # 83.3 Hz：每拍的相位都不同，不和底鼓锁相
    own = pink(n, sr, 83, 0.03)
    guitar = own + 0.1 * drums
    return {"lead_vocals": lead, "drums": drums, "bass": bass, "guitar": guitar}, own


def t_mix() -> None:
    for sr in RATES:
        n = 16 * sr
        v, i = pink(n, sr, 85, 0.1), pink(n, sr, 86, 0.1 * 10 ** (-3 / 20))
        v[8 * sr:] = 0.0
        r = pm.measure_mix({"lead_vocals": (st(v), sr), "keyboard": (st(i), sr)}, sections=[{"name": "A", "start": 0, "end": 4}, {"name": "B", "start_s": 4, "end_s": 8}, {"name": "C", "start_s": 9, "end_s": 16}])
        near(f"主唱对伴奏 同谱噪声差 3 dB，只算在唱的一半（{sr}）", r["metrics"]["vocal_to_inst_db"], 3.0, 0.15, "dB")
        s = {x["name"]: x["vocal_to_inst_db"] for x in r["sections"]}
        check(f"主唱对伴奏 分段：两段约 3 dB，没唱的段给空（{sr}）", s["C"] is None and abs(s["A"] - 3) < 0.3 and abs(s["B"] - 3) < 0.3, str(s))
        near(f"2–5 kHz 主唱余量（{sr}）", r["metrics"]["vocal_presence_margin_db"], 3.0, 0.5, "dB")
        r = pm.measure_mix({"lead_vocals": (st(v), sr), "keyboard": (st(i * 10 ** 0.8), sr)})
        check(f"被盖住占比 伴奏大 13 dB 时接近 1（{sr}）", r["metrics"]["vocal_masked_ratio"] > 0.98, str(r["metrics"]["vocal_masked_ratio"]))
        r = pm.measure_mix({"lead_vocals": (st(v), sr), "keyboard": (st(i * 0.1), sr)})
        check(f"被盖住占比 伴奏小 23 dB 时接近 0（{sr}）", r["metrics"]["vocal_masked_ratio"] < 0.02, str(r["metrics"]["vocal_masked_ratio"]))
    sr = 48000
    S, own = _band(sr)
    stems = {k: (st(x), sr) for k, x in S.items()}
    total = sum(S.values())
    r = pm.measure_mix(stems, (st(total), sr))
    q, p = r["metrics"], r["per_stem"]
    share = 0.01 * np.mean(S["drums"] ** 2) / np.mean(S["guitar"] ** 2)
    near("串音 吉他里 -20 dB 的鼓，占吉他能量的份额", p["guitar"]["bleed_db"], 10 * math.log10(share), 1.5, "dB")
    check("串音 指出来源是鼓", p["guitar"]["bleed_from"] == "drums", str(p["guitar"]["bleed_from"]))
    lim = {k: p[k]["bleed_db"] for k in ("lead_vocals", "bass")}
    check("串音 干净的轨不越过规则的 -20 dB", all(x is not None and x < -20 for x in lim.values()), str(lim))
    check("对主混 分轨之和就是整曲", q["stems_residual_db"] < -90 and q["stems_corr"] > 0.999 and q["stems_lag_ms"] == 0.0, f"残差 {q['stems_residual_db']} dB")
    near("底鼓响时贝斯让 6 dB", q["bass_duck_db"], -6.0, 1.0, "dB")
    k = 48
    late = np.concatenate([np.zeros(k), total[:-k]]) * 10 ** (-2 / 20)
    q = pm.measure_mix(stems, (st(late), sr))["metrics"]
    near("对主混 整曲晚 1 ms", q["stems_lag_ms"], -1.0, 0.02, "ms")
    near("对主混 整曲低 2 dB", q["stems_gain_db"], -2.0, 0.05, "dB")
    check("对主混 对齐配增益后残差很小，直接相减残差很大", q["stems_residual_fit_db"] < -50 and q["stems_residual_db"] > -15, f"{q['stems_residual_fit_db']} / {q['stems_residual_db']} dB")
    other = pm.measure_mix(stems, (st(total + 0.35 * np.sqrt(np.mean(total ** 2)) * pink(total.size, sr, 88, 1.0)), sr))["metrics"]
    near("对主混 另加 -9.1 dB 的东西时的残差", other["stems_residual_db"], 20 * math.log10(0.35) - 10 * math.log10(1 + 0.35 ** 2), 0.3, "dB")
    inv = dict(stems, guitar=(st(-S["guitar"]), sr))
    pr = pm.measure_mix(inv, (st(total), sr))["per_stem"]
    check("每轨对整曲 反相的吉他相关为负", pr["guitar"]["mix_corr"] < 0 < pr["drums"]["mix_corr"], f"吉他 {pr['guitar']['mix_corr']}，鼓 {pr['drums']['mix_corr']}")
    n = 8 * sr
    lo = brick(pink(n, sr, 89), sr, 40, 150)
    q = pm.measure_mix({"drums": (st(lo), sr), "bass": (st(-0.8 * lo), sr)})["metrics"]
    check("低频抵消 贝斯是鼓的反相拷贝", q["low_pair_corr_min"] < -0.95 and q["low_pair_sum_gain_db"] < -10, f"相关 {q['low_pair_corr_min']}，相加对相减 {q['low_pair_sum_gain_db']} dB")
    check("底鼓贝斯重叠 同谱时接近 1", q["kick_bass_overlap"] > 0.95 and q["kick_bass_env_corr"] > 0.95, f"{q['kick_bass_overlap']}")
    q = pm.measure_mix({"drums": (st(sine(n, sr, 45, 0.2)), sr), "bass": (st(sine(n, sr, 110, 0.2)), sr)})["metrics"]
    check("底鼓贝斯重叠 不同频率时接近 0", q["kick_bass_overlap"] < 0.05, f"{q['kick_bass_overlap']}")
    b = pm.measure_mix({"lead_vocals": (st(pink(n, sr, 85, 0.1)), sr), "backing_vocals": (st(pink(n, sr, 90, 0.05)), sr), "keyboard": (st(pink(n, sr, 86, 0.1)), sr)})["metrics"]
    near("和声对主唱 小 6 dB", b["bgv_to_lead_db"], -6.02, 0.2, "dB")
    near("主唱加和声对器乐", b["vocals_to_inst_db"], 10 * math.log10(1.25), 0.2, "dB")
    near("分轨相对整首的响度", pm.measure_mix({"drums": (st(pink(n, sr, 1)), sr), "bass": (st(pink(n, sr, 2)), sr)})["per_stem"]["drums"]["stem_rel_lu"], -3.01, 0.15, "LU")
    try:
        pm.measure_mix({"drums": (st(lo), 48000), "bass": (st(lo), 44100)})
        check("采样率不一致要报错", False)
    except ValueError as e:
        check("采样率不一致要报错", True, str(e))
    r = pm.measure_mix({"drums": (st(lo), sr), "bass": (st(lo[: n // 2]), sr)})
    check("长度不同时尾部补零并写明", any("补零" in x for x in r["notes"]), str(r["notes"]))


def t_compare() -> None:
    sr = 48000
    x, _ = vocal(sr, [{"hz": 220.0 * cents(100 * s)} for s in (0, 2, 4, 5, 7, 5, 4, 2)], sib_db=-8.0)
    x = st(x + 1e-4 * rng(91).standard_normal(x.size))
    r = pm.compare_versions(x, x * 10 ** (-4 / 20), sr, "lead_vocals")
    q = r["metrics"]
    near("前后 只降 4 dB：等响增益", q["gain_match_db"], 4.0, 0.02, "dB")
    check("前后 只降 4 dB：等响后几乎没有差别", q["null_residual_db"] < -80, f"{q['null_residual_db']} dB")
    same = pm.compare_versions(x, x, sr, "lead_vocals")["metrics"]
    check("前后 同一个文件：频谱距离正好是 0，起音相关没有数", same["spectral_distance"] == 0.0 and same["delta_onset_corr"] is None, f"{same['spectral_distance']}，{same['delta_onset_corr']}")
    check("前后 只降 4 dB：频谱距离几乎是 0", q["spectral_distance"] < 0.001, q["spectral_distance"])
    drift = {k: v for k, v in r["delta"].items() if v is not None and abs(v) > (30 if pm.METRICS[k].unit == "Hz" else 0.15)}
    check("前后 只降 4 dB：各指标的差接近 0", not drift, str(drift or ""))
    d = np.vstack([np.zeros((100, 2)), x[:-100]])
    r = pm.compare_versions(x, d, sr, "lead_vocals")
    check("前后 晚 100 个样本能找到并移回", r["metrics"]["align_lag_samples"] == 100 and r["metrics"]["null_residual_db"] < -40, f"{r['metrics']['align_lag_samples']}，{r['metrics']['null_residual_db']} dB")
    # 低音重的素材过 20 Hz 高通：低频相位变了，但没有整体挪位
    from scipy import signal as ss  # noqa: PLC0415
    n0 = sr * 6
    lo = sum(sine(n0, sr, f, 0.2, ph) for f, ph in ((27.5, 0.3), (36.7, 1.1), (41.2, 2.0))) + pink(n0, sr, 93, 0.02)
    hp = ss.sosfilt(ss.butter(4, 20, "highpass", fs=sr, output="sos"), lo)
    lag = pm.compare_versions(st(lo), st(hp), sr, "bass")["metrics"]["align_lag_samples"]
    check("前后 低音过 20 Hz 高通不会误判成挪位", abs(lag) <= 1, f"{lag} 个样本")
    # 只把 2–5 kHz 压 6 dB：辅音损失 = 6 减等响补回来的量
    sib, _ = vocal(sr, [{"hz": 220.0}] * 6, sib=False)
    r0 = rng(92)
    k = int(0.1 * sr)
    y = sib.copy()
    for i in range(6):  # 起唱前 0.1 s 放一段 2–9 kHz 的辅音噪声
        a = int((0.7 + 1.6 * i) * sr) - k
        y[a: a + k] += fade(0.05 * brick(r0.standard_normal(k), sr, 2000, 9500), sr, 5)
    F = np.fft.rfft(y)
    f = np.fft.rfftfreq(y.size, 1.0 / sr)
    F[(f >= 1900) & (f <= 5100)] *= 10 ** (-6 / 20)
    q = pm.compare_versions(st(y), st(np.fft.irfft(F, y.size)), sr, "lead_vocals")["metrics"]
    near("前后 2–5 kHz 压 6 dB：辅音损失", q["consonant_loss_db"], 6.0 - q["gain_match_db"], 0.5, "dB")
    p = pink(8 * sr, sr, 93)
    F = np.fft.rfft(p)
    f = np.fft.rfftfreq(p.size, 1.0 / sr)
    G = F.copy()
    G[(f >= 950) & (f <= 4100)] *= 10 ** (-4 / 20)
    q = pm.compare_versions(st(p), st(np.fft.irfft(G, p.size)), sr)["metrics"]
    near("前后 1–4 kHz 压 4 dB：中频损失", q["midband_loss_db"], 4.0 - q["gain_match_db"], 0.3, "dB")
    G = F.copy()
    G[f >= 8000] *= 10 ** (-12 / 20)
    r = pm.compare_versions(st(p), st(np.fft.irfft(G, p.size)), sr)
    near("前后 只动 8 kHz 以上：高频变化", r["metrics"]["above8k_change_db"], -12.0 + r["metrics"]["gain_match_db"], 0.4, "dB")
    # 等响要补回一点增益 g，8 kHz 以下的差就是 g 倍的原信号
    g = 10 ** (r["metrics"]["gain_match_db"] / 20) - 1
    near("前后 只动 8 kHz 以上：8 kHz 以下只剩等响补的增益", r["metrics"]["below8k_diff_db"], 20 * math.log10(max(g, 1e-8)), 1.5, "dB")
    r = pm.compare_versions(st(p), st(np.clip(p * 4, -0.3, 0.3)), sr)
    check("前后 削波会体现在频谱距离里", r["metrics"]["spectral_distance"] > 0.1, r["metrics"]["spectral_distance"])
    check("前后 削波会体现在 delta 里", r["delta"]["clip_runs"] > 100 and r["delta"]["crest_db"] < -3, f"削波 +{r['delta']['clip_runs']:g} 段，峰均比 {r['delta']['crest_db']} dB")
    ev = pm.evaluate(r, pm.load_targets("default"))
    check("前后 触发里有削波这一条", any(t["id"] == "cmp_clip" for t in ev), str([t["id"] for t in ev]))


def t_targets() -> None:
    fam = pm.families()
    need = {"default", "pop", "rap", "rnb", "rock", "edm", "ballad", "jazz_acoustic", "cinematic"}
    check("目标 九个流派族都在", need <= set(fam), ", ".join(fam))
    bad = []
    for x in fam:
        try:
            t = pm.load_targets(x)
        except ValueError as e:
            bad.append(str(e))
            continue
        b = t["band_target"]["bands"]
        if set(b) != set(pm.BANDS):
            bad.append(f"{x}: 频带不全")
        if abs(sum(b[k]["value"] for k in pm.SHAPE_REF_BANDS)) > 0.3:
            bad.append(f"{x}: 五个参照频带的均值不是 0，和 band_shape 的对齐方式不一致")
        if any(not str(r.get("source")).strip() or r["status"] != "assumption" for r in t["rules"]):
            bad.append(f"{x}: 有规则没写出处，或没标待确认假设")
    check("目标 每份都能读、每个数有出处并标了待确认假设", not bad, "; ".join(bad))
    check("目标 流派族覆盖 default 的同名规则", next(r for r in pm.load_targets("rap")["rules"] if r["id"] == "vocal_level")["value"] != next(r for r in pm.load_targets("default")["rules"] if r["id"] == "vocal_level")["value"])
    gt = [p.stem for p in (common.REFERENCES_DIR / "genre-templates").glob("*.yaml") if not p.stem.startswith("_")]
    un = [g for g in gt if pm.family_for(g) == "default"]
    check("目标 每个 genre-templates 模板都对得上一个流派族", gt and not un, f"{len(gt)} 个模板" + (f"，没对上 {un}" if un else ""))
    try:
        pm.load_targets("no-such-family")
        check("目标 不存在的流派族要报错", False)
    except ValueError:
        check("目标 不存在的流派族要报错", True)
    probs = pm._check_targets({"rules": [{"id": "a", "metric": "nope", "op": ">", "value": 1, "status": "assumption", "source": "x", "suggest": "y"},
                                         {"id": "b", "metric": "dc_offset", "op": "~", "value": 1, "status": "assumption", "source": "x", "suggest": "y"},
                                         {"id": "c", "metric": "dc_offset", "op": ">", "value": 1},
                                         {"id": "d", "metric": "dc_offset", "op": ">", "value": 1, "scope": "section", "status": "assumption", "source": "x", "suggest": "y"},
                                         {"id": "e", "metric": "dc_offset", "op": ">", "value": 1, "roles": ["guitarist"], "status": "assumption", "source": "x", "suggest": "y"}]}, "t")
    check("目标 写错的指标、比较、出处、范围、角色都能查出来", len(probs) == 5, f"{len(probs)} 条")
    sr = 48000
    tg = pm.load_targets("pop")
    x = st(pink(6 * sr, sr, 95, 0.05))
    x[:, 0] += 0.02
    ids = {t["id"]: t for t in pm.evaluate(pm.measure_track(x, sr, "drums"), tg)}
    check("触发 直流越线、写明数和建议", "dc" in ids and ids["dc"]["value"] > 0.001 and ids["dc"]["suggest"] and ids["dc"]["status"] == "assumption", str(sorted(ids)))
    check("触发 只对整曲的规则不落到鼓轨", "plr_low" not in ids and "band.sub" not in ids)
    silent = pm.evaluate(pm.measure_track(np.zeros((3 * sr, 2)), sr, "fx"), tg)
    check("触发 静音占位轨不判", silent == [], str(silent))
    fake = {"tool": "post_measure.measure_mix", "metrics": {"vocal_to_inst_db": 9.0, "bass_duck_db": 0.0, "kick_masked_ratio": 0.1}, "per_stem": {"guitar": {"bleed_db": -12.0, "bleed_from": "drums"}},
            "sections": [{"name": "Verse", "start_s": 0.0, "end_s": 9.0, "vocal_to_inst_db": -4.0, "vocal_masked_ratio": 0.1}]}
    ev = pm.evaluate(fake, pm.load_targets("edm"))
    got = {(t["id"], t.get("section") or t.get("role")) for t in ev}
    check("触发 整首、段落、单轨三种范围", {("vocal_level", None), ("vocal_level_section", "Verse"), ("bleed", "guitar")} <= got, str(sorted(map(str, got))))
    check("触发 if 条件不满足时不触发", not any(t["id"] == "duck" for t in ev))
    fake["metrics"]["kick_masked_ratio"] = 0.6
    check("触发 if 条件满足时触发", any(t["id"] == "duck" for t in pm.evaluate(fake, pm.load_targets("edm"))))


def t_edges() -> None:
    roles = (None, "lead_vocals", "drums", "mix")
    errs, bad_json = [], []
    tg = pm.load_targets("default")
    for sr in RATES:
        cases = {"静音": np.zeros((2 * sr, 2)), "空": np.zeros((0, 2)), "100 个样本": 0.1 * rng(1).standard_normal((100, 2)), "1 个样本": np.full((1, 2), 0.5),
                 "1000 个样本": 0.1 * rng(2).standard_normal((1000, 1)), "0.1 秒": 0.1 * rng(3).standard_normal((sr // 10, 2)), "0.45 秒": 0.1 * rng(4).standard_normal((int(0.45 * sr), 2)),
                 "单声道": pink(2 * sr, sr, 5)[:, None], "一维数组": pink(2 * sr, sr, 5), "只有直流": np.full((2 * sr, 2), 0.3), "满刻度方波": st(np.sign(sine(2 * sr, sr, 100, 1.0) + 1e-9)),
                 "一个声道静音": st(pink(2 * sr, sr, 6), np.zeros(2 * sr)), "超过 0 dBFS": st(2.0 * sine(2 * sr, sr, 100, 1.0)), "float32": st(pink(2 * sr, sr, 7)).astype(np.float32)}
        for nm, x in cases.items():
            for role in roles:
                try:
                    r = pm.measure_track(x, sr, role, sections=[{"name": "A", "start": 0, "end": 1}], targets=tg)
                    pm.evaluate(r, tg)
                    json.dumps(r, allow_nan=False)
                    none = [k for k, v in r["metrics"].items() if v is None and k not in r["skipped"]]
                    if none:
                        bad_json.append(f"{nm}/{role}: 空值没写原因 {none[:3]}")
                except ValueError as e:
                    bad_json.append(f"{nm}/{role}: {e}")
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{sr}/{nm}/{role}: {type(e).__name__}: {e}")
        for nm in ("静音", "100 个样本", "1 个样本", "0.1 秒", "只有直流", "单声道"):
            x = pm.as2d(cases[nm])
            y = st(pink(max(x.shape[0], 1), sr, 8)) if x.shape[0] > 40 else np.ones((x.shape[0], 2)) * 0.1
            for fn, call in (("pair", lambda: pm.measure_pair(x, y, sr)), ("compare", lambda: pm.compare_versions(x, x * 0.5, sr, "lead_vocals")),
                             ("mix", lambda: pm.measure_mix({"lead_vocals": (x, sr), "drums": (y, sr), "bass": (x, sr), "backing_vocals": (y, sr)}, (y, sr)))):
                try:
                    json.dumps(call(), allow_nan=False)
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{sr}/{nm}/{fn}: {type(e).__name__}: {e}")
    check("边界 各种怪输入都不崩（14 种信号、4 个角色、两种采样率，加三个多轨函数）", not errs, "; ".join(errs[:4]))
    check("边界 输出能写成 JSON（没有 inf、nan），空值都写了原因", not bad_json, "; ".join(bad_json[:4]))
    for nm, x in (("nan", np.array([[0.0, np.nan]] * 100)), ("3 声道", np.zeros((100, 3)))):
        try:
            pm.measure_track(x, 48000)
            check(f"边界 {nm} 要报错", False)
        except ValueError:
            check(f"边界 {nm} 要报错", True)
    q = m1(np.zeros((48000 * 2, 2)), 48000)
    check("边界 静音：静音占比 1，响度为空", q["silence_ratio"] == 1.0 and q["lufs_i"] is None and q["click_count"] is None, "")
    q = m1(st(pink(48000 * 3, 48000, 9)) + 0.05, 48000)
    q2 = m1(st(pink(48000 * 3, 48000, 9)), 48000)
    near("边界 含直流时倾斜和不含时一样", q["spectral_tilt_db_oct"], q2["spectral_tilt_db_oct"], 0.05, "dB/oct")
    r = pm.measure_track(np.zeros((48000, 1)) + pink(48000, 48000, 9)[:, None], 48000)
    check("边界 单声道文件的立体声指标为空并写了原因", r["metrics"]["stereo_corr"] is None and r["skipped"]["stereo_corr"] == "单声道文件")


def t_cli() -> None:
    def run(*argv) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pm.main(list(argv))
        return code, buf.getvalue()

    with tempfile.TemporaryDirectory(prefix="pm-selftest-") as td:
        td = Path(td)
        sr = 48000
        S, _ = _band(sr)
        (td / "stems").mkdir()
        for k, v in S.items():
            common.write_wav(td / "stems" / f"{k}.wav", st(v).astype(np.float32), sr, "PCM_24")
        common.write_wav(td / "stems" / "fx.wav", np.zeros((16 * sr, 2), dtype=np.float32), sr, "PCM_24")
        common.write_wav(td / "song.wav", st(sum(S.values())).astype(np.float32), sr, "PCM_24")
        c, o = run("--list")
        check("命令 --list", c == 0 and all(k in o for k in ("lufs_i", "bleed_db", "consonant_loss_db")), f"退出码 {c}")
        c, o = run("--list", "--json")
        check("命令 --list --json 能解析", c == 0 and len(json.loads(o)) == len(pm.METRICS))
        c, _ = run(str(td / "none.wav"))
        c2, _ = run(str(td / "song.wav"), "--role", "singer")
        c3, _ = run(str(td / "song.wav"), "--family", "polka")
        c4, _ = run()
        c5, _ = run(str(td / "song.wav"), "--stems", str(td / "nope"))
        check("命令 参数或输入有误都是退出码 2", (c, c2, c3, c4, c5) == (2, 2, 2, 2, 2), str((c, c2, c3, c4, c5)))
        c, o = run(str(td / "song.wav"), "--json")
        d = json.loads(o)
        check("命令 单个文件 --json", c == 0 and d["tracks"]["song"]["metrics"]["lufs_i"] is not None and not (td / "post-measure.json").exists(), f"退出码 {c}")
        c, o = run(str(td / "stems"), "--mix", str(td / "song.wav"), "--family", "pop", "--out", str(td / "out"))
        j, md = td / "out" / "post-measure.json", td / "out" / "post-measure.md"
        rep = json.loads(j.read_text(encoding="utf-8")) if j.is_file() else {}
        ok = c == 0 and set(rep.get("tracks", {})) == set(S) and rep["mix"] and rep["relations"] and md.is_file() and rep["inputs"][0]["sha256"]
        check("命令 分轨目录加整曲，写 json 和 md", ok, f"退出码 {c}，{len(rep.get('tracks', {}))} 条轨")
        check("命令 静音占位轨跳过并写明", any("静音占位" in x for x in rep.get("notes", [])), str(rep.get("notes")))
        text = md.read_text(encoding="utf-8") if md.is_file() else ""
        check("命令 报告有触发一节、频带和分轨之间", all(k in text for k in ("## 触发", "## 分轨之间", "整曲频带形状")))
        c, o = run(str(td / "song.wav"), "--stems", str(td / "stems"), "--out", str(td / "out2"))
        check("命令 整曲加 --stems", c == 0 and (td / "out2" / "post-measure.json").is_file(), f"退出码 {c}")
        proj = td / "proj"
        (proj / "05_stems").mkdir(parents=True)
        (proj / "04_takes").mkdir()
        for k, v in S.items():
            common.write_wav(proj / "05_stems" / f"{k}.wav", st(v).astype(np.float32), sr, "PCM_24")
        common.write_wav(proj / "04_takes" / "t.wav", st(sum(S.values())).astype(np.float32), sr, "PCM_24")
        common.write_json(proj / "project.json", {"name": "proj", "genre_template": "trot-edm-oneshot", "selected_take": "t.wav", "sections": [{"name": "Verse", "start_s": 0.5, "end_s": 7.5}, {"name": "Out", "start_s": 8.5, "end_s": 16.0}]})
        c, o = run(str(proj))
        rep = common.read_json(proj / "01_analysis" / "post-measure.json", {}) or {}
        ok = c == 0 and rep.get("family") == "edm" and [s["name"] for s in rep["relations"]["sections"]] == ["Verse", "Out"]
        check("命令 项目模式：读分轨、选定的整曲、段落和模板，写进 01_analysis", ok, f"退出码 {c}，流派族 {rep.get('family')}")


GROUPS = [("登记表", t_registry), ("响度", t_loudness), ("瑕疵", t_defects), ("频谱", t_spectrum), ("立体声", t_stereo), ("瞬态和空间", t_transient_space), ("人声", t_vocal),
          ("两条轨", t_pair), ("分轨之间", t_mix), ("处理前后", t_compare), ("目标和触发", t_targets), ("边界", t_edges), ("命令", t_cli)]


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py selftest-measure", description="后期测量（post_measure）的自测，全部用合成信号")
    ap.add_argument("--only", help="只跑名字里带这几个字的组：" + "、".join(g for g, _ in GROUPS))
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    for name, fn in GROUPS:
        if args.only and args.only not in name:
            continue
        print(f"—— {name}")
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            check(f"{name} 这一组中途出错", False, f"{type(e).__name__}: {e}")
    ok = sum(1 for _, p, _ in RESULTS if p)
    print(f"用时 {time.perf_counter() - t0:.0f} 秒")
    for n, p, d in RESULTS:
        if not p:
            print(f"  没过: {n}  {d}")
    print(f"后期测量自测: {ok}/{len(RESULTS)} 通过")
    return 0 if RESULTS and ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
