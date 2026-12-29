"""fx_core.py 的自测：全部用合成信号，断言都是能量出来的数和容差。不联网、不碰真实项目。

用法
  python selftest_fx_core.py [--only 关键字] [--numbers]
    --only     只跑名字里带这个关键字的分组（contract util eq split match dyn rider sat limit dither）
    --numbers  通过的条目也打印量到的数
退出码  0 全部通过；1 有失败。末行“效果器核心自测: N/M 通过”。
有 ffmpeg 时，限幅器的真峰值另用 ffmpeg ebur128（QC 闸门用的那把尺）核对；没有就跳过并写明，不算失败。
"""
from __future__ import annotations

import argparse
import ast
import math
import sys
import tempfile
import time
import warnings
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import fx_base  # noqa: E402
import fx_core as fc  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
SKIPS: list[str] = []
ALLOWED_IMPORTS = {"numpy", "scipy", "soundfile", "pyloudnorm", "yaml", "soxr", "fx_base", "sac_compat"}


def expect(name: str, ok, detail="") -> None:
    RESULTS.append((name, bool(ok), str(detail)))


def near(name: str, got: float, want: float, tol: float, unit: str = "") -> None:
    expect(name, math.isfinite(got) and abs(got - want) <= tol, f"量到 {got:.4f}{unit}，应为 {want:.4f} ±{tol:g}{unit}")


def below(name: str, got: float, limit: float, unit: str = "") -> None:
    expect(name, math.isfinite(got) and got <= limit, f"量到 {got:.4f}{unit}，上限 {limit:g}{unit}")


def raises(name: str, fn, exc=ValueError) -> None:
    try:
        fn()
    except exc as e:
        expect(name, True, str(e))
    except Exception as e:  # noqa: BLE001
        expect(name, False, f"抛的是 {type(e).__name__}: {e}")
    else:
        expect(name, False, "没有报错")


# ============================================================ 量具
def run(name: str, x, sr: int, ctx=None, **params):
    return fx_base.run(fc.ADAPTERS[name], x, sr, params, ctx)


def tone(f: float, sec: float, sr: int, amp: float = 1.0, ch: int = 1, phase: float = 0.0) -> np.ndarray:
    t = np.arange(int(round(sec * sr))) / sr
    return np.repeat((amp * np.sin(2 * np.pi * f * t + phase))[:, None], ch, axis=1)


def amp_at(y: np.ndarray, f: float, sr: int) -> float:
    """频率 f 处的正弦幅度（汉宁窗投影）。"""
    y = np.asarray(y, dtype=np.float64).ravel()
    n = y.size
    w = np.hanning(n)
    return float(abs(np.sum(y * w * np.exp(-2j * np.pi * f * np.arange(n) / sr))) / np.sum(w) * 2)


def dbv(v: float) -> float:
    return 20.0 * math.log10(max(float(v), 1e-15))


def thd_db(y: np.ndarray, f: float, sr: int, kmax: int = 20) -> float:
    h = [amp_at(y, f * k, sr) for k in range(1, kmax + 1) if f * k < 0.49 * sr]
    return dbv(math.sqrt(sum(v * v for v in h[1:])) / h[0])


def inharmonic_db(y: np.ndarray, f: float, sr: int) -> float:
    """谐波以外的分量（混叠）里最高的那一根，相对基频，dB。

    取正中间整一秒、f 是整数赫兹：基波、谐波、混叠都正好落在 1 Hz 的格子上，不用加窗，也就没有窗的旁瓣挡着。"""
    y = np.asarray(y, dtype=np.float64)
    a = (y.shape[0] - sr) // 2
    s = np.abs(np.fft.rfft(y[a : a + sr].reshape(sr, -1)[:, 0]))
    keep = np.ones(s.size, dtype=bool)
    keep[:: int(f)] = False
    return dbv(np.max(s[keep]) / s[int(f)])


def response(name: str, freqs, sr: int, n: int = 1 << 17, **params) -> np.ndarray:
    """适配器的实际幅频（dB）：给一个冲激，量输出的谱。只对线性的适配器有意义。"""
    x = np.zeros((n, 1))
    x[n // 2] = 1.0
    y, _ = run(name, x, sr, **params)
    h = np.fft.rfft(y[:, 0])
    grid = np.fft.rfftfreq(n, 1.0 / sr)
    return 20.0 * np.log10(np.maximum(np.interp(np.atleast_1d(freqs), grid, np.abs(h)), 1e-12))


def noise(sec: float, sr: int, ch: int = 2, amp: float = 0.1, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal((int(sec * sr), ch)) * amp


def bursts(f: float, sec: float, sr: int, amp: float, every: float, length: float, start: float = 0.5) -> np.ndarray:
    """每 every 秒一段 length 秒的正弦，两头 2 ms 升余弦。"""
    x = np.zeros((int(sec * sr), 1))
    m = int(length * sr)
    e = np.minimum(1.0, np.minimum(np.arange(m), np.arange(m)[::-1]) / (0.002 * sr))
    seg = amp * np.sin(2 * np.pi * f * np.arange(m) / sr) * (0.5 - 0.5 * np.cos(np.pi * e))
    t = start
    while (t + length) * sr < x.shape[0]:
        a = int(t * sr)
        x[a : a + m, 0] += seg
        t += every
    return x


def peak_db(y) -> float:
    return dbv(np.max(np.abs(y)))


# ============================================================ 约定
DYN_LINK = {  # 立体声联动检查用的参数：都要真的动起来
    "compressor": dict(threshold_db=-30.0, ratio=4.0),
    "gate_expander": dict(threshold_db=-12.0, ratio=4.0, range_db=20.0, hold_ms=5.0, release_ms=20.0),
    "multiband_comp": dict(threshold_db=-40.0, ratio=3.0),
    "dynamic_eq": dict(threshold_db=-50.0, range_db=8.0, ratio=4.0),
    "deesser": dict(threshold_db=-20.0),
    "transient_shaper": dict(attack_db=8.0, sustain_db=-8.0),
    "vocal_rider": dict(target="fixed", target_lufs=-30.0),
    "ducker": dict(threshold_db=-40.0, range_db=9.0),
    "upward_comp": dict(threshold_db=-8.0, ratio=4.0, max_boost_db=8.0),
    "opto_leveler": dict(threshold_db=-35.0),
    "limiter_tp": dict(gain_db=12.0),
}
GAIN_KEYS = ("max_gr_db", "max_atten_db", "max_change_db", "max_gain_db", "max_boost_db", "max_down_db")


def group_contract() -> None:
    tree = ast.parse(Path(fc.__file__).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add((node.module or "").split(".")[0])
    extra = sorted(m for m in mods if m not in ALLOWED_IMPORTS and m not in sys.stdlib_module_names)
    expect("约定: 只 import 标准库和允许的包", not extra, extra)

    need = {"gain", "dc_remove", "fade", "polarity", "lufs_gain", "time_shift", "hpf", "lpf", "peak", "low_shelf", "high_shelf", "notch", "tilt", "eq",
            "linear_phase_eq", "match_eq", "dynamic_eq", "compressor", "gate_expander", "multiband_comp", "deesser", "transient_shaper", "vocal_rider",
            "ducker", "upward_comp", "opto_leveler", "saturate", "exciter", "sub_harmonic", "bitcrush", "clipper", "limiter_tp", "dither"}
    expect("约定: 任务点名的适配器都在", need <= set(fc.ADAPTERS), sorted(need - set(fc.ADAPTERS)))
    bad = []
    for n, a in fc.ADAPTERS.items():
        if n != a.name or n != n.lower() or " " in n or a.stage not in fx_base.STAGES or not a.doc:
            bad.append(n)
        for k, p in a.params.items():
            if not p.doc:
                bad.append(f"{n}.{k} 没有说明")
            if p.choices and p.default not in p.choices:
                bad.append(f"{n}.{k} 默认值不在选项里")
            if isinstance(p.default, (int, float)) and not isinstance(p.default, bool) and not p.choices:
                if p.lo is None or p.hi is None or not p.lo <= p.default <= p.hi:
                    bad.append(f"{n}.{k} 默认值不在范围里")
    expect("约定: 名字、stage、说明、默认值都合规", not bad, bad)

    # 边界信号：每个适配器默认参数各跑一遍。fx_base.run 会核对形状和有限数
    fails, silent, mutated, slow = [], [], [], []
    for sr in (44100, 48000):
        n = int(0.6 * sr)
        r = np.random.default_rng(5)
        cases = {
            "静音": np.zeros((n, 2)), "单声道": r.standard_normal((n, 1)) * 0.2, "100 个采样": r.standard_normal((100, 2)) * 0.3,
            "1 个采样": np.array([[0.5, -0.5]]), "空": np.zeros((0, 2)), "直流": np.full((n, 2), 0.25),
            "满刻度方波": np.where(np.arange(n)[:, None] // 50 % 2 == 0, 1.0, -1.0) * np.ones((1, 2)),
            "满刻度噪声": np.clip(r.standard_normal((n, 2)), -1, 1),
            "声音后接静音": np.vstack([r.standard_normal((n // 2, 2)) * 0.3, np.zeros((n // 2, 2))]),
            "只有左声道": np.hstack([r.standard_normal((n, 1)) * 0.2, np.zeros((n, 1))]),
        }
        for cname, x in cases.items():
            ctx = {"sidechain": np.roll(x, 7, axis=0) * 0.8, "reference": r.standard_normal((n, 2)) * 0.1}
            for name, a in fc.ADAPTERS.items():
                keep = x.copy()
                t0, c0 = time.perf_counter(), time.process_time()
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("error")
                        y, info = fx_base.run(a, x, sr, {}, ctx)
                except Exception as e:  # noqa: BLE001
                    fails.append(f"{name}/{cname}/{sr}: {type(e).__name__} {e}")
                    continue
                if min(time.perf_counter() - t0, time.process_time() - c0) > 3.0:  # 电脑忙时墙上时间会超，两样都超才算慢
                    slow.append(f"{name}/{cname}/{sr}")
                if not np.array_equal(x, keep):
                    mutated.append(f"{name}/{cname}")
                if cname == "静音" and np.max(np.abs(y)) > 0.0:
                    silent.append(f"{name}/{sr}")
                if not isinstance(info, dict):
                    fails.append(f"{name}: info 不是 dict")
    expect("边界: 静音/单声道/100采样/1采样/空/直流/满刻度 × 44.1k/48k 都不出错、不出警告", not fails, fails[:6])
    expect("边界: 静音进、静音出（逐样本为零）", not silent, silent)
    expect("边界: 不改动传进来的数组", not mutated, mutated[:6])
    expect("边界: 短信号每次都在 3 秒内", not slow, slow)

    # 长段数字静音里，递归滤波器的状态会掉进非规格化数，慢好几倍。用 CPU 时间比，各取三次里最快的一次
    x = np.vstack([noise(1.0, 48000, 2, 0.2), np.zeros((20 * 48000, 2))])
    t = []
    for v in (x, x + noise(21.0, 48000, 2, 1e-9)):
        best = 1e9
        for _ in range(3):
            c0 = time.process_time()
            fx_base.run(fc.ADAPTERS["deesser"], v, 48000, {}, {})
            best = min(best, time.process_time() - c0)
        t.append(max(best, 0.02))
    expect("边界: 长段数字静音不会让滤波变慢（和垫了 -180 dB 噪声的耗时之比 < 2）", t[0] < 2.0 * t[1], np.round(t, 2))

    # 每个数字参数取上下限、每个选项各跑一次
    sr, fails = 48000, []
    x = noise(0.35, sr, 2, 0.2) + tone(220, 0.35, sr, 0.2, 2)
    ctx = {"sidechain": noise(0.35, sr, 1, 0.3, 9), "reference": noise(0.35, sr, 2, 0.1, 4)}
    count = 0
    for name, a in fc.ADAPTERS.items():
        for k, p in a.params.items():
            vals = list(p.choices) or [v for v in (p.lo, p.hi) if v is not None] or ([True, False] if isinstance(p.default, bool) else [])
            for v in vals:
                count += 1
                try:
                    fx_base.run(a, x, sr, {k: v}, ctx)
                except Exception as e:  # noqa: BLE001
                    if (name, k) in {("deesser", "freq_lo"), ("deesser", "freq_hi"), ("upward_comp", "threshold_db"), ("upward_comp", "floor_db"),
                                     ("match_eq", "freq_lo_hz"), ("match_eq", "freq_hi_hz")} and isinstance(e, ValueError):
                        continue  # 两个参数互相矛盾时报错是对的
                    fails.append(f"{name}.{k}={v}: {type(e).__name__} {e}")
    expect(f"边界: 参数取到上下限和每个选项（{count} 组）都能跑", not fails, fails[:6])

    # 左右联动：右声道是左声道的 0.5 倍，处理后必须还是 0.5 倍
    drift, idle = {}, []
    left = np.vstack([noise(0.5, sr, 1, 0.3), noise(0.5, sr, 1, 0.02, 2), noise(0.5, sr, 1, 0.3, 3)])
    x = np.hstack([left, 0.5 * left])
    key = np.vstack([noise(0.5, sr, 2, 0.4), np.zeros((left.shape[0] - sr // 2, 2))])
    for name, params in DYN_LINK.items():
        y, info = run(name, x, sr, {"sidechain": key}, **params)
        drift[name] = float(np.max(np.abs(y[:, 1] - 0.5 * y[:, 0])))
        if max([abs(info.get(k) or 0.0) for k in GAIN_KEYS]) < 1.0:
            idle.append(name)
    expect("联动: 动态类处理后左右比例不变（误差 < 1e-12）", max(drift.values()) < 1e-12, {k: v for k, v in drift.items() if v >= 1e-12})
    expect("联动: 上面每一个都真的动了 1 dB 以上", not idle, idle)

    # 对齐：默认参数下输出和输入的互相关峰在 0。最小相位的低通本来就带零点几个样本的相位延迟，所以低通用零相位那一档
    x = noise(1.0, sr, 1, 0.25, 11)
    off = []
    for name, a in fc.ADAPTERS.items():
        y, _ = fx_base.run(a, x, sr, {"phase": "zero"} if name == "lpf" else {}, {"sidechain": x, "reference": x})
        c = np.fft.irfft(np.fft.rfft(y[:, 0], 1 << 17) * np.conj(np.fft.rfft(x[:, 0], 1 << 17)))
        lag = int(np.argmax(np.abs(c)))
        if min(lag, (1 << 17) - lag) != 0:
            off.append(f"{name}:{lag}")
    expect("对齐: 每个适配器的输出和输入没有时间差", not off, off)

    x = noise(0.1, sr)
    raises("报错: 不认识的参数", lambda: fc.fx_gain(x, sr, nope=1))
    raises("报错: 数字参数写成文字", lambda: run("gain", x, sr, gain_db="大"))
    raises("报错: 数字参数写成空", lambda: run("compressor", x, sr, ratio=None))
    raises("报错: 选项之外的值", lambda: run("hpf", x, sr, slope_db_oct=18))
    raises("报错: 输入里有 NaN", lambda: fc.fx_gain(np.array([[np.nan], [0.0]]), sr))
    raises("报错: 闪避没给侧链", lambda: run("ducker", x, sr))
    raises("报错: 压缩器选了外部侧链却没给", lambda: run("compressor", x, sr, key="sidechain"))
    raises("报错: EQ 段写错键", lambda: run("eq", x, sr, bands=[{"freq": 100, "gain": 3}]))
    raises("报错: EQ 段增益过大", lambda: run("eq", x, sr, bands=[{"freq": 100, "gain_db": 40}]))
    raises("报错: 分频点不递增", lambda: fc.split_bands(x, sr, [500, 200]))
    _, info = run("gain", x, sr, gain_db=99.0)
    expect("参数: 超出范围会夹回并写明", info["params"]["gain_db"] == 24.0 and info.get("param_notes"), info)


# ============================================================ util
def group_util() -> None:
    for sr in (44100, 48000):
        x = noise(1.0, sr)
        y, _ = run("gain", x, sr, gain_db=-6.0)
        near(f"增益: -6 dB @{sr}", dbv(np.sqrt(np.mean(y**2) / np.mean(x**2))), -6.0, 1e-9, " dB")
    sr = 48000
    t = tone(100, 1.0, sr, 0.5, 2)
    y, i = run("dc_remove", t + np.array([0.1, -0.05]), sr)
    below("去直流 mean: 剩余直流", float(np.max(np.abs(np.mean(y, axis=0)))), 1e-12)
    below("去直流 mean: 正弦本身不变", float(np.max(np.abs(y - t))), 1e-9)
    y, _ = run("dc_remove", t + 0.1, sr, mode="hpf")
    below("去直流 hpf: 中段剩余直流", float(abs(np.mean(y[sr // 4 : 3 * sr // 4, 0]))), 1e-4)
    near("去直流 hpf: 100 Hz 不受影响", dbv(amp_at(y[sr // 4 : 3 * sr // 4, 0], 100, sr) / 0.5), 0.0, 0.03, " dB")

    one = np.ones((sr, 1))
    for curve, mid in (("linear", 0.5), ("cosine", 0.5)):
        y, _ = run("fade", one, sr, fade_in_ms=100.0, fade_out_ms=200.0, curve=curve)
        ok = y[0, 0] == 0.0 and y[-1, 0] == 0.0 and abs(y[2400, 0] - mid) < 1e-12 and y[sr // 2, 0] == 1.0
        expect(f"淡化 {curve}: 两头为 0、中点 0.5、中间为 1", ok, (y[0, 0], y[2400, 0], y[-1, 0]))
        expect(f"淡化 {curve}: 单调", np.all(np.diff(y[:4800, 0]) >= 0) and np.all(np.diff(y[-9600:, 0]) <= 0))
    y, _ = run("fade", np.ones((100, 1)), sr, fade_in_ms=5.0, fade_out_ms=20.0)
    expect("淡化: 比淡化长度还短的信号", y[0, 0] == 0 and y[-1, 0] == 0 and np.max(y) <= 1.0)

    x = noise(0.1, sr)
    y, _ = run("polarity", x, sr, channel="right")
    expect("极性: 只翻右声道", np.array_equal(y[:, 0], x[:, 0]) and np.array_equal(y[:, 1], -x[:, 1]))
    y, _ = run("polarity", x, sr)
    expect("极性: 两个都翻", np.array_equal(y, -x))

    import pyloudnorm as pyln

    for sr in (44100, 48000):
        x = noise(4.0, sr, 2, 0.02)
        y, i = run("lufs_gain", x, sr, target_lufs=-18.0, max_boost_db=30.0)
        near(f"响度增益: 到 -18 LUFS @{sr}", float(pyln.Meter(sr).integrated_loudness(y)), -18.0, 0.02, " LUFS")
    y, i = run("lufs_gain", x, sr, target_lufs=-6.0, max_boost_db=6.0)
    expect("响度增益: 最多提 6 dB 并写明差多少", i["gain_db"] == 6.0 and i["missed_by_db"] > 0, i)
    y, i = run("lufs_gain", x, sr, target_lufs=-10.0, max_boost_db=30.0, peak_ceiling_db=-3.0)
    below("响度增益: 不让真峰值超过 -3", fc.true_peak_db(y, sr), -3.0 + 1e-6, " dBTP")
    y, i = run("lufs_gain", x, sr, {"reference": x * 0.25}, to="reference")
    near("响度增益: 和参考拉到一样响", i["gain_db"], -12.041, 0.01, " dB")
    y, i = run("lufs_gain", x[:1000], sr)
    expect("响度增益: 太短量不出就不动并写明", i["gain_db"] == 0.0 and "skipped" in i, i)

    x = noise(1.0, sr, 1)
    y, _ = run("time_shift", x, sr, shift_samples=37.0)
    expect("平移: 整数 +37 逐样本正确", np.array_equal(y[37:], x[:-37]) and not np.any(y[:37]))
    y, _ = run("time_shift", x, sr, shift_samples=-37.0)
    expect("平移: 整数 -37 逐样本正确", np.array_equal(y[:-37], x[37:]) and not np.any(y[-37:]))
    y, _ = run("time_shift", x, sr, shift_samples=192000.0)
    expect("平移: 移出整段就是静音", not np.any(y))
    for f in (100.0, 5000.0, 18000.0):
        x = tone(f, 1.0, sr, 0.5)
        y, _ = run("time_shift", x, sr, shift_samples=10.3)
        want = 0.5 * np.sin(2 * np.pi * f * (np.arange(sr) - 10.3) / sr)
        below(f"平移: 小数 10.3 样本在 {f:g} Hz 的误差", dbv(np.max(np.abs(y[1000:-1000, 0] - want[1000:-1000]))), -80.0, " dBFS")
    y, i = run("time_shift", x, sr, shift_ms=1.0)
    near("平移: 1 ms = 48 样本", i["shift_samples"], 48.0, 1e-9)


# ============================================================ eq
def group_eq() -> None:
    from scipy.signal import sosfreqz

    for sr in (44100, 48000):
        errs = [abs(response("peak", f, sr, freq_hz=float(f), gain_db=g, q=q)[0] - g) for f in (60, 1000, 10000) for g in (6.0, -4.5) for q in (0.7, 4.0)]
        below(f"峰值 EQ: 中心频率增益误差 @{sr}", max(errs), 0.02, " dB")
        for kind, g in (("low_shelf", 4.0), ("low_shelf", -6.0), ("high_shelf", 5.0), ("high_shelf", -3.0)):
            r = response(kind, [15.0, 1000.0, 0.499 * sr], sr, freq_hz=1000.0, gain_db=g)
            inn, out = (r[0], r[2]) if kind == "low_shelf" else (r[2], r[0])
            expect(f"{kind} {g:+g} dB @{sr}: 有效端=设定、另一端=0、转折处=一半（±0.05 dB）",
                   abs(inn - g) < 0.05 and abs(out) < 0.05 and abs(r[1] - g / 2) < 0.05, np.round(r, 3))
        r = response("tilt", [10.0, 650.0, 0.499 * sr], sr, pivot_hz=650.0, gain_db=3.0)
        expect(f"倾斜 +3 dB @{sr}: 低端 -1.5、支点 0、高端 +1.5（±0.05 dB）", np.max(np.abs(r - [-1.5, 0.0, 1.5])) < 0.05, np.round(r, 3))
        for kind in ("hpf", "lpf"):
            for slope in (12, 24, 48):
                for phase, cut in (("minimum", -3.0103), ("zero", -6.0206)):
                    at = np.array([1000.0, 250.0, 500.0, 2000.0, 4000.0])
                    r = response(kind, at, sr, freq_hz=1000.0, slope_db_oct=slope, phase=phase)
                    # 闭式：巴特沃斯加双线性变换，频率轴按 tan(πf/sr) 弯曲；零相位是半阶的平方
                    w = np.tan(np.pi * at / sr) / math.tan(math.pi * 1000 / sr)
                    w = 1 / w if kind == "hpf" else w
                    p = slope // 6 if phase == "zero" else slope // 3
                    want = (-20 if phase == "zero" else -10) * np.log10(1 + w**p)
                    expect(f"{kind} {slope} dB/oct {phase} @{sr}: 截止点 {cut:.2f} dB、五个频率和闭式解差 < 0.05 dB",
                           abs(r[0] - cut) < 0.05 and np.max(np.abs(r - want)) < 0.05, np.round([r, want], 2).tolist())
        g = []
        for f in (50.0, 100.0, 75.0, 50.0 * (math.sqrt(1 + 1 / 1600) + 1 / 40)):  # 最后一个是第一道陷波的上侧 -3 dB 点
            y, _ = run("notch", tone(f, 6.0, sr, 0.5), sr, freq_hz=50.0, q=20.0, harmonics=3)
            g.append(dbv(amp_at(y[2 * sr :], f, sr) / 0.5))
        expect(f"陷波 50 Hz 连同 100、150 @{sr}: 中心 ≤ -80 dB、两者之间不动、-3 dB 宽 = f/q",
               g[0] < -80 and g[1] < -80 and abs(g[2]) < 0.1 and abs(g[3] + 3.01) < 0.1, np.round(g, 2))

    sr = 48000
    bands = [{"type": "low_shelf", "freq": 100, "gain_db": 2.0}, {"type": "peak", "freq": 300, "gain_db": -3.0, "q": 1.2},
             {"type": "high_shelf", "freq": 9000, "gain_db": 1.5}, {"type": "tilt", "freq": 650, "gain_db": -1.0}, {"type": "hpf", "freq": 30, "slope": 24}]
    f = np.geomspace(20.0, 20000.0, 80)
    _, h = sosfreqz(fc.eq_sos(bands, sr), worN=f, fs=sr)
    want = 20 * np.log10(np.abs(h))
    below("多段 EQ: 实测幅频和 scipy 算的一致", float(np.max(np.abs(response("eq", f, sr, n=1 << 18, bands=bands) - want))), 0.03, " dB")
    from sac_compat import apply_peaking_eq

    x = noise(0.5, sr)
    old = [{"freq": 3500, "gain_db": -1.0, "q": 1.0}]
    y, _ = run("eq", x, sr, bands=old)
    below("多段 EQ: 没写 type 的旧模板写法和 master 现有 EQ 一致", float(np.max(np.abs(y - apply_peaking_eq(x, sr, old)))), 1e-7)

    for sr in (44100, 48000):
        f = np.geomspace(40.0, 18000.0, 120)
        _, h = sosfreqz(fc.eq_sos(bands, sr), worN=f, fs=sr)
        got = response("linear_phase_eq", f, sr, bands=bands)
        below(f"线性相位 EQ: 40 Hz–18 kHz 和最小相位版的幅频差 @{sr}", float(np.max(np.abs(got - 20 * np.log10(np.abs(h))))), 0.1, " dB")
    imp = np.zeros((40001, 1))
    imp[20000] = 1.0
    y, i = run("linear_phase_eq", imp, sr, bands=bands)
    below("线性相位 EQ: 冲激响应左右对称", float(np.max(np.abs(y - y[::-1]))), 1e-12)
    expect("线性相位 EQ: 冲激峰值位置不变", int(np.argmax(np.abs(y))) == 20000)
    below("线性相位 EQ: 报告的设计误差", i["design_error_db"], 0.1, " dB")


def group_split() -> None:
    for sr in (44100, 48000):
        x = noise(1.0, sr)
        for fs in ([200.0], [200.0, 5000.0], [80.0, 400.0, 2500.0, 9000.0]):
            b = fc.split_bands(x, sr, fs)
            below(f"分频 零相位 {len(fs) + 1} 段 @{sr}: 相加等于输入", float(np.max(np.abs(sum(b) - x))), 1e-13)
        n = 1 << 17
        imp = np.zeros((n, 1))
        imp[n // 2] = 1.0
        fr = np.geomspace(20.0, 20000.0, 200)
        grid = np.fft.rfftfreq(n, 1 / sr)

        def mag(v):
            return 20 * np.log10(np.maximum(np.interp(fr, grid, np.abs(np.fft.rfft(v[:, 0]))), 1e-12))

        b = fc.split_bands(imp, sr, [200.0, 5000.0], "minimum")
        below(f"分频 最小相位三段 @{sr}: 相加后幅频起伏", float(np.max(np.abs(mag(sum(b))))), 0.01, " dB")
        for phase in ("zero", "minimum"):
            b = fc.split_bands(imp, sr, [1000.0], phase)
            at = [float(np.interp(1000.0, fr, mag(v))) for v in b]
            lo, hi = mag(b[0]), mag(b[1])
            s1 = float(np.interp(4000, fr, lo) - np.interp(2000, fr, lo)) if phase == "zero" else None
            expect(f"分频 {phase} @{sr}: 分频点两段都是 -6.02 dB", max(abs(a + 6.02) for a in at) < 0.05, at)
            if phase == "zero":
                w2, w4 = math.tan(math.pi * 2000 / sr) / math.tan(math.pi * 1000 / sr), math.tan(math.pi * 4000 / sr) / math.tan(math.pi * 1000 / sr)
                near(f"分频 LR4 低段 2k 到 4k 的衰减斜率 @{sr}", s1, -20 * math.log10((1 + w4**4) / (1 + w2**4)), 0.1, " dB")
                below(f"分频 LR4 高段在 62.5 Hz 的泄漏 @{sr}", float(np.interp(62.5, fr, hi)), -90.0, " dB")


def group_match() -> None:
    sr = 48000
    x = noise(8.0, sr, 2, 0.1)
    shape = [{"type": "low_shelf", "freq": 200, "gain_db": 4.0, "q": 0.5}, {"type": "high_shelf", "freq": 5000, "gain_db": -4.0, "q": 0.5}]
    ref, _ = run("eq", x, sr, bands=shape)
    y, i = run("match_eq", x, sr, {"reference": ref}, strength=1.0, max_boost_db=12.0, max_cut_db=12.0, smooth_oct=0.33)
    f, pa, _ = fc.ltas(y, sr)
    _, pb, _ = fc.ltas(ref, sr)
    g = np.geomspace(100.0, 10000.0, 60)
    d = 10 * np.log10(fc.octave_smooth(f, pa, g, 0.33) / fc.octave_smooth(f, pb, g, 0.33))
    below("匹配 EQ: 强度 1 时 100 Hz–10 kHz 的 1/3 倍频程谱形和参考之差", float(np.max(np.abs(d - np.mean(d)))), 0.8, " dB")
    _, half = run("match_eq", x, sr, {"reference": ref}, strength=0.5, max_boost_db=12.0, max_cut_db=12.0, smooth_oct=0.33)
    a, b = np.array(i["curve"])[:, 1], np.array(half["curve"])[:, 1]
    below("匹配 EQ: 强度 0.5 的曲线是强度 1 的一半", float(np.max(np.abs(a / 2 - b))), 0.011, " dB")
    y, _ = run("match_eq", x, sr, {"reference": ref}, strength=0.0)
    expect("匹配 EQ: 强度 0 逐样本不变", np.array_equal(x, y))
    _, i = run("match_eq", x, sr, {"reference": ref}, strength=1.0, max_boost_db=1.0, max_cut_db=2.0)
    expect("匹配 EQ: 封顶有效", i["max_boost_db"] <= 1.0 and i["max_cut_db"] <= 2.0, i)
    y, i = run("match_eq", x * 0.1, sr, {"reference": ref}, strength=1.0)
    y2, i2 = run("match_eq", x, sr, {"reference": ref}, strength=1.0)
    below("匹配 EQ: 只看谱形，不看音量", float(np.max(np.abs(np.array(i["curve"]) - np.array(i2["curve"])))), 0.02)
    # 目标曲线：白噪拉向粉噪。psd 每倍频程 -3 dB 和等比频带 0 dB 是同一条
    pts = [[20.0, 0.0], [20000.0, -10 * math.log10(1000.0)]]
    _, p1 = run("match_eq", x, sr, curve=pts, strength=1.0, max_boost_db=12.0, max_cut_db=12.0)
    _, p2 = run("match_eq", x, sr, curve={"freq_hz": [20, 20000], "db": [0, 0], "basis": "octave_band"}, strength=1.0, max_boost_db=12.0, max_cut_db=12.0)
    c = dict((round(k), v) for k, v in p1["curve"])
    lo, hi = min(c, key=lambda k: abs(k - 250)), min(c, key=lambda k: abs(k - 4000))
    near("匹配 EQ: 白噪拉向粉噪，250 Hz 到 4 kHz 差", c[hi] - c[lo], -10 * math.log10(hi / lo), 0.5, " dB")
    below("匹配 EQ: psd 和 octave_band 两种写法一致", float(np.max(np.abs(np.array(p1["curve"]) - np.array(p2["curve"])))), 0.02)
    f, p, _ = fc.ltas(noise(20.0, sr, 1, 0.1), sr)
    g = np.array([200.0, 1000.0, 5000.0])
    below("长期平均谱: 白噪的功率谱密度等于 σ²/(sr/2)", float(np.max(np.abs(10 * np.log10(fc.octave_smooth(f, p, g, 1.0) / (0.01 / (sr / 2)))))), 0.15, " dB")
    raises("匹配 EQ: 没给目标就报错", lambda: run("match_eq", x[:9600], sr))


# ============================================================ dyn
def _curve(level, thr, ratio, knee):
    """静态曲线的教科书写法，逐点算，用来核对向量化的版本。"""
    o = level - thr
    if knee > 0 and abs(o) <= knee / 2:
        return (1 - 1 / ratio) * (o + knee / 2) ** 2 / (2 * knee)
    return (1 - 1 / ratio) * o if o > 0 else 0.0


def group_dyn() -> None:
    lv = np.linspace(-60, 0, 1201)
    err = max(abs(a - _curve(v, -20.0, r, k)) for r in (1.5, 4.0, 100.0) for k in (0.0, 6.0) for v, a in zip(lv, fc.gain_reduction_curve(lv, -20.0, r, k)))
    below("压缩曲线: 向量化版和逐点公式一致", err, 1e-12)

    for sr in (44100, 48000):
        worst = 0.0
        for det, off in (("peak", 0.0), ("rms", -3.0103)):
            for a_db in (-30.0, -21.0, -12.0, -3.0):
                x = tone(400.0, 1.2, sr, 10 ** (a_db / 20), 2)
                y, _ = run("compressor", x, sr, threshold_db=-20.0, ratio=4.0, knee_db=6.0, detector=det, rms_ms=50.0, attack_ms=5.0, release_ms=100.0)
                s = slice(sr // 2, sr)
                got = dbv(amp_at(x[s, 0], 400, sr)) - dbv(amp_at(y[s, 0], 400, sr))
                worst = max(worst, abs(got - _curve(a_db + off, -20.0, 4.0, 6.0)))
        below(f"压缩器: 稳态正弦的衰减量和公式之差 @{sr}", worst, 0.05, " dB")

        # 时间常数：1 kHz 正弦从 -40 跳到 -10 dBFS，再跳回去
        x = np.vstack([tone(1000, 0.5, sr, 0.01), tone(1000, 0.5, sr, 10 ** (-10 / 20)), tone(1000, 1.0, sr, 0.01)])
        for att, rel in ((10.0, 100.0), (30.0, 300.0)):
            lvl = fc._level_db(x, sr, "peak", hold_ms=2.0)
            gr = fc.smooth_gr(fc.gain_reduction_curve(lvl, -20.0, 4.0, 0.0), sr, att, 100.0)
            full = 7.5
            t63 = np.argmax(gr[sr // 2 :] >= 0.632 * full) / sr * 1000
            near(f"压缩器: 起音 {att:g} ms 走到 63% 的时间 @{sr}", float(t63), att, 0.1 * att, " ms")
            gr = fc.smooth_gr(fc.gain_reduction_curve(lvl, -20.0, 4.0, 0.0), sr, 0.0, rel)
            t37 = np.argmax(gr[sr + int(0.002 * sr) :] <= 0.368 * full) / sr * 1000
            near(f"压缩器: 释放 {rel:g} ms 放到 37% 的时间 @{sr}", float(t37), rel, 0.05 * rel, " ms")

    sr = 48000
    x = noise(1.0, sr, 2, 0.3)
    y, _ = run("compressor", x, sr, ratio=1.0)
    expect("压缩器: 比 1:1 时逐样本不变", np.array_equal(x, y))
    dry_wet, _ = run("compressor", x, sr, threshold_db=-30.0, ratio=8.0, mix=0.3)
    wet, _ = run("compressor", x, sr, threshold_db=-30.0, ratio=8.0)
    below("压缩器: 并联 30% = 0.3 湿 + 0.7 干", float(np.max(np.abs(dry_wet - 0.3 * wet - 0.7 * x))), 1e-14)
    y, i = run("compressor", noise(4.0, sr, 2, 0.3), sr, threshold_db=-30.0, ratio=4.0, auto_makeup=True)
    near("压缩器: 自动补偿后前后一样响", fc._loudness(y, sr), fc._loudness(noise(4.0, sr, 2, 0.3), sr), 0.05, " LUFS")
    y, i = run("compressor", x, sr, threshold_db=-60.0, ratio=100.0, range_db=5.0)
    near("压缩器: 最多压 5 dB", i["max_gr_db"], 5.0, 0.01, " dB")
    low, hi = tone(50, 1.0, sr, 0.5), tone(1000, 1.0, sr, 0.05)
    _, a = run("compressor", low + hi, sr, threshold_db=-20.0, ratio=4.0)
    _, b = run("compressor", low + hi, sr, threshold_db=-20.0, ratio=4.0, sc_hpf_hz=500.0)
    expect("压缩器: 侧链高通后低频不再触发", a["max_gr_db"] > 8.0 and b["max_gr_db"] < 0.5, (a["max_gr_db"], b["max_gr_db"]))
    key = np.vstack([np.zeros((sr // 2, 1)), tone(1000, 0.5, sr, 0.8)])
    y, _ = run("compressor", hi, sr, {"sidechain": key}, key="sidechain", threshold_db=-20.0, ratio=4.0, knee_db=0.0)
    e = [dbv(amp_at(y[s, 0], 1000, sr) / 0.05) for s in (slice(4800, 19200), slice(sr // 2 + 9600, sr))]
    expect("压缩器: 外部侧链响时才压", abs(e[0]) < 0.01 and abs(e[1] + _curve(dbv(0.8), -20, 4, 0)) < 0.05, np.round(e, 3))
    step = np.vstack([tone(1000, 0.5, sr, 0.01), tone(1000, 0.5, sr, 0.9)])
    a, b = run("compressor", step, sr, ratio=10.0, attack_ms=5.0)[0], run("compressor", step, sr, ratio=10.0, attack_ms=5.0, lookahead_ms=10.0)[0]
    s = slice(sr // 2, sr // 2 + 48)
    expect("压缩器: 前视让第一毫秒的峰更低", peak_db(b[s]) < peak_db(a[s]) - 6.0, (peak_db(a[s]), peak_db(b[s])))

    # 门
    worst = 0.0
    for a_db in (-50.0, -55.0, -58.0, -70.0):
        x = tone(1000, 1.0, sr, 10 ** (a_db / 20))
        y, _ = run("gate_expander", x, sr, threshold_db=-45.0, ratio=2.5, range_db=15.0, knee_db=4.0)
        want = min(15.0, 1.5 * (-45.0 - a_db))
        worst = max(worst, abs(dbv(amp_at(x, 1000, sr)) - dbv(amp_at(y, 1000, sr)) - want))
    below("扩展器: 低于阈值的衰减量和公式之差", worst, 0.05, " dB")
    x = tone(1000, 1.0, sr, 10 ** (-40 / 20))
    y, _ = run("gate_expander", x, sr, threshold_db=-45.0, knee_db=4.0)
    below("扩展器: 高于阈值的不动（开头 50 ms 是门在打开）", float(np.max(np.abs(y - x)[2400:])), 1e-12)
    x = np.vstack([tone(1000, 0.5, sr, 1e-3), tone(1000, 0.3, sr, 0.5), tone(1000, 0.7, sr, 1e-3)])
    y, _ = run("gate_expander", x, sr, threshold_db=-40.0, ratio=10.0, range_db=30.0, hold_ms=100.0, release_ms=50.0)
    on, held, shut = (peak_db(y[int(a * sr) : int(b * sr)]) - peak_db(x[int(a * sr) : int(b * sr)]) for a, b in ((0.5, 0.51), (0.81, 0.88), (1.3, 1.45)))
    expect("扩展器: 起音不被吃掉、保持段内不关、之后关到 -30 dB", abs(on) < 0.1 and abs(held) < 0.1 and abs(shut + 30) < 0.2, np.round((on, held, shut), 2))

    # 多段
    x = noise(1.0, sr, 2, 0.3)
    y, _ = run("multiband_comp", x, sr, ratio=1.0)
    below("多段压缩: 各段比 1:1 时和输入对消", peak_db(y - x), -240.0, " dBFS")
    x = tone(60, 1.5, sr, 0.5) + tone(1500, 1.5, sr, 0.5)
    y, i = run("multiband_comp", x, sr, bands=[{"threshold_db": -20.0, "ratio": 4.0, "range_db": 12.0, "knee_db": 0.0}, {"ratio": 1.0}, {"ratio": 1.0}], rms_ms=50.0)
    s = slice(sr // 2, 3 * sr // 2)
    b = 1 / (1 + (math.tan(math.pi * 60 / sr) / math.tan(math.pi * 200 / sr)) ** 4)  # 60 Hz 落在低段里的比例，其余在中段、不压
    want = -dbv(b * 10 ** (-_curve(dbv(0.5 * b) - 3.0103, -20, 4, 0) / 20) + 1 - b)
    near("多段压缩: 只压低段，60 Hz 的衰减", dbv(amp_at(x[s], 60, sr) / amp_at(y[s], 60, sr)), want, 0.05, " dB")
    near("多段压缩: 只压低段，1.5 kHz 不动", dbv(amp_at(y[s], 1500, sr) / 0.5), 0.0, 0.01, " dB")
    raises("多段压缩: 段内写错键", lambda: run("multiband_comp", x[:4800], sr, bands=[{"thr": -20}]))

    # 动态 EQ
    for mode, amp, want in (("cut_above", 0.5, -4.0), ("boost_above", 0.5, 4.0), ("cut_above", 0.005, 0.0), ("boost_below", 0.005, 4.0),
                            ("cut_below", 0.005, -4.0), ("boost_below", 0.5, 0.0), ("boost_below", 3e-4, 0.0)):
        x = tone(3000, 1.0, sr, amp) + tone(200, 1.0, sr, 0.3)
        y, _ = run("dynamic_eq", x, sr, freq_hz=3000.0, q=2.0, mode=mode, threshold_db=-30.0, ratio=8.0, range_db=4.0)
        s = slice(sr // 4, 3 * sr // 4)
        near(f"动态 EQ: {mode}，频段电平 {dbv(amp) - 3:.0f} dBFS", dbv(amp_at(y[s], 3000, sr) / amp), want, 0.05, " dB")
        if mode == "cut_above" and amp == 0.5:
            near("动态 EQ: 离开的频率（200 Hz）不动", dbv(amp_at(y[s], 200, sr) / 0.3), 0.0, 0.05, " dB")
    for shape, f_in, f_out in (("low_shelf", 60, 4000), ("high_shelf", 8000, 100)):
        x = tone(f_in, 1.0, sr, 0.4) + tone(f_out, 1.0, sr, 0.2)
        y, _ = run("dynamic_eq", x, sr, freq_hz=700.0, shape=shape, threshold_db=-40.0, ratio=20.0, range_db=6.0)
        s = slice(sr // 4, 3 * sr // 4)
        g = dbv(amp_at(y[s], f_in, sr) / 0.4), dbv(amp_at(y[s], f_out, sr) / 0.2)
        expect(f"动态 EQ {shape}: 作用端 -6 dB、另一端不动", abs(g[0] + 6) < 0.05 and abs(g[1]) < 0.05, np.round(g, 3))
    key = np.vstack([np.zeros((sr // 2, 1)), tone(3000, 0.5, sr, 0.5)])
    x = tone(3000, 1.0, sr, 0.1)
    y, _ = run("dynamic_eq", x, sr, {"sidechain": key}, key="sidechain", freq_hz=3000.0, threshold_db=-30.0, ratio=8.0, range_db=3.0)
    g = [dbv(amp_at(y[s], 3000, sr) / 0.1) for s in (slice(4800, 19200), slice(sr // 2 + 4800, sr - 2400))]
    expect("动态 EQ: 外部侧链在这个频段响时才压", abs(g[0]) < 0.01 and abs(g[1] + 3) < 0.05, np.round(g, 3))

    # 去齿音：1 kHz 稳态 + 每秒一次 100 ms 的 7 kHz 突发
    for sr in (44100, 48000):
        steady, ess = tone(1000, 4.0, sr, 0.1), bursts(7000, 4.0, sr, 0.3, 1.0, 0.1)
        x = steady + ess
        for level in (1.0, 0.2):
            y, i = run("deesser", x * level, sr, max_reduction_db=5.0, ratio=10.0)
            s = slice(int(1.52 * sr), int(1.58 * sr))
            near(f"去齿音 @{sr}，音量×{level:g}: 突发段 7 kHz 下降量", dbv(amp_at(y[s], 7000, sr) / amp_at(x[s] * level, 7000, sr)), -5.0, 0.3, " dB")
            near(f"去齿音 @{sr}，音量×{level:g}: 突发段里 1 kHz 不动", dbv(amp_at(y[s], 1000, sr) / amp_at(x[s] * level, 1000, sr)), 0.0, 0.05, " dB")
            q = slice(int(1.0 * sr), int(1.4 * sr))
            below(f"去齿音 @{sr}，音量×{level:g}: 没有齿音的地方改变", peak_db(y[q] - x[q] * level), -90.0, " dBFS")
            expect(f"去齿音 @{sr}，音量×{level:g}: 数出 4 次", i["events"] == 4 and abs(i["max_gr_db"] - 5.0) < 0.1, i)
    sr = 48000
    y, i = run("deesser", x if x.shape[0] == 4 * sr else noise(1, sr), sr, mode="wide", max_reduction_db=6.0, ratio=10.0)
    s = slice(int(1.52 * sr), int(1.58 * sr))
    near("去齿音 wide: 突发段 1 kHz 也一起压低", dbv(amp_at(y[s], 1000, sr) / amp_at(x[s], 1000, sr)), -6.0, 0.3, " dB")
    _, i = run("deesser", tone(300, 1.0, sr, 0.5) + noise(1.0, sr, 1, 1e-4), sr)
    expect("去齿音: 没有齿音的信号一次都不触发", i["events"] == 0 and i["max_gr_db"] == 0.0, i)

    # 瞬态
    n = 2 * sr
    env = np.zeros(n)
    for k in range(4):
        m = sr // 2
        env[k * m : (k + 1) * m] = np.exp(-np.arange(m) / (0.08 * sr))
    x = (env * np.sin(2 * np.pi * 180 * np.arange(n) / sr + 1.2))[:, None] * 0.5
    near_on, tail = slice(sr // 2, sr // 2 + 240), slice(sr // 2 + int(0.2 * sr), sr // 2 + int(0.35 * sr))
    for level in (1.0, 0.1):
        y, _ = run("transient_shaper", x * level, sr, attack_db=6.0)
        a, b = peak_db(y[near_on]) - peak_db(x[near_on] * level), dbv(np.sqrt(np.mean(y[tail] ** 2) / np.mean((x[tail] * level) ** 2)))
        expect(f"瞬态整形，音量×{level:g}: 起音 +6 dB、尾巴不变", abs(a - 6) < 0.5 and abs(b) < 0.3, (round(a, 2), round(b, 2)))
    y, _ = run("transient_shaper", x, sr, sustain_db=-9.0)
    a, b = peak_db(y[near_on]) - peak_db(x[near_on]), dbv(np.sqrt(np.mean(y[tail] ** 2) / np.mean(x[tail] ** 2)))
    expect("瞬态整形: 延音 -9 dB 时尾巴低 8–9 dB、起音基本不动", abs(a) < 1.0 and -9.1 < b < -8.0, (round(a, 2), round(b, 2)))
    x = tone(300, 2.0, sr, 0.3)
    y, _ = run("transient_shaper", x, sr, attack_db=9.0, sustain_db=9.0)
    near("瞬态整形: 稳定长音不受影响", dbv(amp_at(y[sr:-sr // 4], 300, sr) / 0.3), 0.0, 0.05, " dB")

    # 闪避
    key = bursts(60, 3.0, sr, 0.8, 0.5, 0.1)
    x = tone(80, 3.0, sr, 0.3) + tone(2000, 3.0, sr, 0.3)
    inside, outside = slice(int(1.03 * sr), int(1.09 * sr)), slice(int(1.44 * sr), int(1.49 * sr))
    y, i = run("ducker", x, sr, {"sidechain": key}, range_db=6.0, ratio=20.0, release_ms=40.0)
    a, b = (peak_db(y[s]) - peak_db(x[s]) for s in (inside, outside))
    expect("闪避: 键控响时 -6 dB、停了以后回来、次数对", abs(a + 6) < 0.1 and abs(b) < 0.1 and i["ducks"] == 5, (round(a, 2), round(b, 2), i["ducks"]))
    y, _ = run("ducker", x, sr, {"sidechain": key}, range_db=6.0, ratio=20.0, freq_hi_hz=400.0)
    s = slice(int(1.02 * sr), int(1.095 * sr))
    g = [dbv(amp_at(y[s], f, sr) / amp_at(x[s], f, sr)) for f in (80, 2000)]
    expect("闪避: 只压 400 Hz 以下时 2 kHz 不动", abs(g[0] + 6) < 0.3 and abs(g[1]) < 0.05, np.round(g, 3))
    _, i = run("ducker", x, sr, {"sidechain": key}, key_lo_hz=1000.0)
    expect("闪避: 键控信号先滤波，60 Hz 的键在 1 kHz 以上触发不了", i["max_gr_db"] < 0.05, i)

    # 向上压缩
    worst = 0.0
    for a_db in (-55.0, -48.0, -43.0, -20.0):
        x = tone(1000, 1.2, sr, 10 ** ((a_db + 3.0103) / 20))
        y, _ = run("upward_comp", x, sr, threshold_db=-35.0, ratio=2.0, max_boost_db=5.0, knee_db=0.0, floor_db=-60.0)
        s = slice(sr // 2, sr)
        worst = max(worst, abs(dbv(amp_at(y[s], 1000, sr) / amp_at(x[s], 1000, sr)) - min(5.0, max(0.0, (-35.0 - a_db) / 2), max(0.0, a_db + 60.0))))
    below("向上压缩: 提升量和公式之差（含底噪附近逐渐收手）", worst, 0.05, " dB")
    y, _ = run("upward_comp", tone(1000, 0.5, sr, 5e-4), sr, max_boost_db=12.0, ratio=10.0)
    near("向上压缩: 低于下限的底噪一点不抬", dbv(np.max(np.abs(y)) / 5e-4), 0.0, 0.01, " dB")

    # 光电式
    x = np.vstack([tone(1000, 3.0, sr, 0.5), tone(1000, 3.0, sr, 1e-3)])
    y, i = run("opto_leveler", x, sr, threshold_db=-24.0, ratio=3.0, knee_db=0.0, range_db=20.0)
    full = _curve(dbv(0.5) - 3.0103, -24.0, 3.0, 0.0)
    near("光电慢压: 稳态衰减量和公式", dbv(amp_at(x[2 * sr : 3 * sr], 1000, sr) / amp_at(y[2 * sr : 3 * sr], 1000, sr)), full, 0.05, " dB")
    e = -20 * np.log10(np.maximum(fc._window_max(np.abs(y[:, 0]), 48, 0), 1e-9) / np.maximum(fc._window_max(np.abs(x[:, 0]), 48, 0), 1e-9))[3 * sr + 2400 :]
    t50, t25 = (50 + 1000 * np.argmax(e <= k * full) / sr for k in (0.5, 0.25))
    expect("光电慢压: 两段释放，一半在 0.15 秒内放掉，到四分之一要 0.5–0.9 秒", t50 < 150 and 500 < t25 < 900, (round(t50), round(t25)))
    x = np.vstack([tone(1000, 1.0, sr, 1e-3), tone(1000, 0.04, sr, 0.5), tone(1000, 1.0, sr, 1e-3)])
    y, _ = run("opto_leveler", x, sr, threshold_db=-24.0, ratio=3.0, knee_db=0.0)
    e = -dbv(np.max(np.abs(y[int(1.35 * sr) : int(1.4 * sr)])) / 1e-3)
    below("光电慢压: 40 ms 的短峰过后 0.3 秒，残留衰减", e, 1.0, " dB")


def group_rider() -> None:
    for sr in (44100, 48000):
        # 三句：-26、-18、-22 LUFS 左右，中间隔 0.4 秒和 2.5 秒静音（静音里有 -65 dBFS 的底噪）
        parts, spans, pos = [], [], 0.0
        for lv, dur, gap in ((0.10, 3.0, 0.4), (0.25, 3.0, 2.5), (0.16, 3.0, 0.5)):
            parts += [tone(1000, dur, sr, lv), np.zeros((int(gap * sr), 1))]
            spans.append((pos, pos + dur))
            pos += dur + gap
        x = np.vstack(parts) + noise(sum(p.shape[0] for p in parts) / sr + 0.01, sr, 1, 5e-4)[: sum(p.shape[0] for p in parts)]
        y, i = run("vocal_rider", x, sr, range_up_db=6.0, range_down_db=6.0)
        lv = [fc._loudness(y[int((a + 0.7) * sr) : int((b - 0.7) * sr)], sr) for a, b in spans]
        l0 = [fc._loudness(x[int((a + 0.7) * sr) : int((b - 0.7) * sr)], sr) for a, b in spans]
        expect(f"骑行 @{sr}: 三句的响度差从 {max(l0) - min(l0):.1f} 缩到 0.3 dB 以内", max(lv) - min(lv) < 0.3 and max(l0) - min(l0) > 7, np.round(lv, 2))
        near(f"骑行 @{sr}: 拉向自己的中位数", lv[2], l0[2], 0.2, " LUFS")
        t, g, _ = fc.vocal_ride_curve(x, sr, range_up_db=6.0, range_down_db=6.0)
        below(f"骑行 @{sr}: 推子速度", float(np.max(np.abs(np.diff(g)))) / fc.RIDE_HOP_S, 12.0 + 1e-6, " dB/s")
        mid = (t > 7.6) & (t < 7.9)
        near(f"骑行 @{sr}: 长停顿中间回到 0 dB", float(np.max(np.abs(g[mid]))), 0.0, 0.05, " dB")
        expect(f"骑行 @{sr}: 短停顿里不高过两边的增益", np.max(g[(t > 3.0) & (t < 3.4)]) <= np.max(g[(t > 2.0) & (t < 4.4)]) + 1e-9)
        y, i = run("vocal_rider", x, sr, range_up_db=2.0, range_down_db=1.0)
        expect(f"骑行 @{sr}: 幅度封顶", i["max_up_db"] <= 2.0 and i["max_down_db"] <= 1.0, i)
    # 主歌轻、副歌响，段里各有一句突出：按段骑行要压掉段里的起伏，留住段和段的差
    lv = [0.08, 0.12, 0.08, 0.20, 0.28, 0.20]
    x = np.vstack([np.vstack([tone(1000, 3.0, sr, v), np.zeros((int(0.3 * sr), 1))]) for v in lv])
    secs = [{"name": "Verse", "start_s": 0.0}, {"name": "Chorus", "start_s": 9.9}]
    at = lambda y: np.array([fc._loudness(y[int((3.3 * k + 0.8) * sr) : int((3.3 * k + 2.2) * sr)], sr) for k in range(6)])  # noqa: E731
    l0 = at(x)
    y, i = run("vocal_rider", x, sr, {"sections": secs}, target="section", keep_sections=1.0, range_up_db=6.0, range_down_db=6.0)
    l1 = at(y)
    expect("骑行 section: 段里的起伏压到 0.3 dB 以内，段和段的差还在", np.ptp(l1[:3]) < 0.3 and np.ptp(l1[3:]) < 0.3 and abs((l1[3] - l1[0]) - (l0[3] - l0[0])) < 0.3 and i["sections"] == 2, (np.round(l1, 2), i))
    y, i = run("vocal_rider", x, sr, target="section", range_up_db=6.0, range_down_db=6.0)
    z, _ = run("vocal_rider", x, sr, target="median", range_up_db=6.0, range_down_db=6.0)
    expect("骑行 section: 没有段落信息时和 median 一样", np.array_equal(y, z) and i["sections"] == 0, i)
    x = tone(1000, 6.0, sr, 0.1)
    back = np.vstack([tone(1000, 3.0, sr, 0.05), tone(1000, 3.0, sr, 0.1)])
    t, g, i = fc.vocal_ride_curve(x, sr, back, target="follow", over_music_db=3.0, range_up_db=6.0, range_down_db=6.0)
    near("骑行 follow: 伴奏轻的段，人声比伴奏高 3 dB", float(np.interp(0.8, t, g)), -3.02, 0.25, " dB")
    near("骑行 follow: 伴奏响的段跟着抬", float(np.interp(5.4, t, g)), 3.0, 0.25, " dB")
    near("K 加权: -20 dBFS 的 997 Hz 双声道正弦是 -20.0 LUFS（BS.1770 的校准点）",
         -0.691 + 10 * math.log10(float(np.mean(fc._block_energy(tone(997, 5, 48000, 0.1, 2), 48000, 480)[50:]))), -20.0, 0.02, " LUFS")
    itu = [[1.53512485958697, -2.69169618940638, 1.19839281085285, 1.0, -1.69065929318241, 0.73248077421585],
           [1.0, -2.0, 1.0, 1.0, -1.99004745483398, 0.99007225036621]]
    below("K 加权: 48 kHz 系数和 BS.1770 的表一致", float(np.max(np.abs(fc.k_weight_sos(48000) - np.array(itu)))), 1e-7)


# ============================================================ sat
def group_sat() -> None:
    for sr in (44100, 48000):
        x = tone(1000, 2.0, sr, 10 ** (-12 / 20), 2)
        s = slice(sr // 2, 3 * sr // 2)
        for kind in ("tanh", "tape", "tube"):
            y, i = run("saturate", x, sr, kind=kind)
            d = thd_db(y[s, 0], 1000, sr)
            expect(f"饱和 {kind} @{sr}: -12 dBFS 的 1 kHz 用默认值，总谐波失真 0.1%–1%", -60 <= d <= -40, f"{d:.1f} dB = {100 * 10 ** (d / 20):.2f}%")
            near(f"饱和 {kind} @{sr}: 补偿后响度不变", fc._loudness(y, sr), fc._loudness(x, sr), 0.05, " LUFS")
        f = 7000
        x = tone(f, 2.0, sr, 0.5)
        a, b = (inharmonic_db(run("saturate", x, sr, drive_db=12.0, mix=1.0, oversample=k)[0], f, sr) for k in (4, 1))
        expect(f"饱和 @{sr}: 4 倍过采样时 7 kHz 的混叠 ≤ -80 dBc（不过采样是 {b:.0f}）", a <= -80.0 and b > a + 20, f"{a:.1f}")
    sr = 48000
    x = noise(0.5, sr, 2, 0.3)
    y, _ = run("saturate", x, sr, mix=0.0)
    expect("饱和: 湿声 0 时逐样本不变", np.array_equal(x, y))
    x = tone(200, 1.0, sr, 0.5)
    a, b = (dbv(amp_at(run("saturate", x, sr, kind=k, mix=1.0)[0], 400, sr) / 0.5) for k in ("tanh", "tube"))
    expect("饱和: tube 有 2 次谐波、tanh 没有", a < -140 and -45 < b < -15, (round(a), round(b, 1)))
    y, _ = run("saturate", x, sr, kind="tube", mix=1.0, drive_db=12.0)
    below("饱和 tube: 不带出直流", abs(float(np.mean(y[sr // 4 : 3 * sr // 4]))), 1e-4)
    d = [thd_db(run("saturate", tone(f, 1.0, sr, 0.25), sr, kind="tape", mix=1.0)[0], f, sr) for f in (150, 5000)]
    expect("饱和 tape: 同样电平，5 kHz 的失真比 150 Hz 多", d[1] > d[0] + 1.0, np.round(d, 1))
    x = tone(500, 0.5, sr, 0.2)
    y, _ = run("saturate", x, sr, kind="softclip", drive_db=6.0, knee=0.5, mix=1.0, auto_gain=False)
    below("饱和 softclip: 拐点以下完全不动", peak_db(y - x), -120.0, " dBFS")
    y, _ = run("saturate", tone(20000, 0.5, sr, 0.05), sr, mix=1.0, drive_db=0.0)
    near("饱和: 20 kHz 的干声不因过采样掉电平", dbv(amp_at(y[2400:-2400], 20000, sr) / 0.05), 0.0, 0.05, " dB")

    for sr in (44100, 48000):
        x = tone(300, 1.0, sr, 0.3) + tone(7000, 1.0, sr, 0.05)
        y, i = run("exciter", x, sr, amount_db=-15.0)
        d = y - x
        s = slice(sr // 4, 3 * sr // 4)
        band = np.sqrt(np.mean(fc.split_bands(x, sr, [6000.0])[1] ** 2))
        near(f"激励 @{sr}: 新增谐波比高频段低 15 dB", dbv(np.sqrt(np.mean(d**2)) / band), -15.0, 0.05, " dB")
        near(f"激励 @{sr}: 300 Hz 不动", dbv(amp_at(y[s], 300, sr) / 0.3), 0.0, 0.001, " dB")
        h = [amp_at(d[s], f, sr) for f in (14000, 21000)]
        expect(f"激励 @{sr}: 新增的就是 7 kHz 的 2 次和 3 次谐波（占新增能量的 95% 以上）",
               min(h) > 0 and (h[0] ** 2 + h[1] ** 2) / 2 > 0.95 * np.mean(d[s] ** 2), [round(dbv(v / 0.05), 1) for v in h])
        below(f"激励 @{sr}: 新增部分在 1 kHz 以下的分量", max(dbv(amp_at(d[s], f, sr)) for f in (300, 700, 1000)), -90.0, " dBFS")
        for level in (1.0, 0.05):
            _, i = run("exciter", x * level, sr)
            near(f"激励 @{sr}: 音量×{level:g} 时谐波量的比例不变", i["harmonics_rel_band_db"], -15.0, 1e-6, " dB")

        for f0 in (45, 80):
            x = tone(f0, 2.0, sr, 0.4)
            y, i = run("sub_harmonic", x, sr, amount_db=-12.0)
            d = (y - x)[sr // 2 : 3 * sr // 2]
            low = fc.split_bands(x, sr, [110.0])[0]
            near(f"低频谐波 {f0} Hz @{sr}: 新增量比低音段低 12 dB", dbv(np.sqrt(np.mean((y - x) ** 2)) / np.sqrt(np.mean(low**2))), -12.0, 0.15, " dB")
            h = [dbv(amp_at(d, f0 * k, sr) / 0.4) for k in range(1, 6)]
            expect(f"低频谐波 {f0} Hz @{sr}: 只有 2、3、4 次，没有 5 次", min(h[1:4]) > -40 and h[4] < -70 and h[0] < -60, np.round(h, 1))
            below(f"低频谐波 {f0} Hz @{sr}: 加了谐波以后峰值的涨幅", i["peak_change_db"], 1.0, " dB")
            near(f"低频谐波 {f0} Hz @{sr}: 基频不动", dbv(amp_at(y[sr // 2 : 3 * sr // 2], f0, sr) / 0.4), 0.0, 0.02, " dB")
    sr = 48000
    _, i = run("sub_harmonic", tone(2000, 0.5, sr, 0.5), sr)
    expect("低频谐波: 没有低音时写明跳过", "skipped" in i, i)

    y, _ = run("bitcrush", noise(0.5, sr, 1, 0.3), sr, bits=4)
    expect("降位深: 4 bit 只剩 16 个值以内", np.unique(y).size <= 16 and np.allclose(y * 8, np.round(y * 8)))
    y, _ = run("bitcrush", noise(0.5, sr, 1, 0.3), sr, bits=24, rate_hz=12000.0)
    expect("降采样率: 12 kHz 保持 = 每 4 个样本相同", np.array_equal(y[::4], y[1::4]) and np.array_equal(y[::4], y[3::4]) and not np.array_equal(y[::4][1:], y[::4][:-1]))

    x = tone(5000, 2.0, sr, 10 ** (2 / 20))  # 比天花板（-1）高 3 dB
    y, i = run("clipper", x, sr, max_shave_db=12.0)
    below("削波器: 高 3 dB 的 5 kHz，默认参数的混叠", inharmonic_db(y, 5000, sr), -80.0, " dBc")
    expect("削波器: 峰值降下来了", i["true_peak_out_db"] < i["true_peak_in_db"] - 1.5, i)
    _, i = run("clipper", x, sr, max_shave_db=1.0)
    near("削波器: 最多削 1 dB 时天花板自动抬高", i["ceiling_db"], 1.0, 0.03, " dB")
    x = tone(500, 0.5, sr, 0.5)
    y, i = run("clipper", x, sr)
    expect("削波器: 够不着拐点时逐样本不变", np.array_equal(x, y), i)


# ============================================================ limit
def _imd_db(y: np.ndarray, sr: int) -> float:
    side = math.sqrt(sum(amp_at(y, 1000 + k * 41.2, sr) ** 2 for k in range(-6, 7) if k))
    return dbv(side / amp_at(y, 1000, sr))


def _pump_db(x: np.ndarray, y: np.ndarray, sr: int) -> float:
    """鼓点之后 250–450 ms，220 Hz 铺底比原来低多少。"""
    def lvl(z):
        return np.mean([amp_at(z[k * sr // 2 + int(0.25 * sr) : k * sr // 2 + int(0.45 * sr), 0], 220, sr) for k in range(4, 15)])

    return dbv(lvl(x)) - dbv(lvl(y))


def _ruler(y: np.ndarray, sr: int, filters=((16, 9.0), (10, 5.0), (32, 8.0)), factor: int = 64) -> float:
    """自测专用的真峰值尺子：全程 64 倍过采样，不走 fx_core 的“先粗后细”。(16, 9.0) 和 ffmpeg 的 swresample 是同一条滤波器，
    (10, 5.0) 和 common.true_peak_db 是同一条，(32, 8.0) 更陡。"""
    from concurrent.futures import ThreadPoolExecutor

    from scipy.signal import firwin, resample_poly

    n, step = y.shape[0], 12000

    def one(job):
        a, (half, beta) = job
        pad = 2 * half + 8
        s, e, m = max(0, a - pad), min(n, a + step + pad), min(step, n - a)
        h = firwin(2 * half * factor + 1, 1 / factor, window=("kaiser", beta))
        return peak_db(resample_poly(y[s:e], factor, 1, axis=0, window=h)[(a - s) * factor : (a - s + m) * factor])

    with ThreadPoolExecutor(8) as ex:
        return max(ex.map(one, [(a, f) for a in range(0, n, step) for f in filters]))


def group_limit() -> None:
    import master
    from sac_compat import release_pass

    sr = 48000

    def legacy(x):
        p = master.peak_envelope(x.astype(np.float32))
        return master.limit(x.astype(np.float32), p, 1.0, sr, -1.0, 150.0, release_pass)[0].astype(np.float64)

    s = slice(2 * sr, 5 * sr)
    for f in (30.0, 35.0, 41.2):
        x = tone(f, 6.0, sr, 10 ** (5 / 20), 2)
        y, i = run("limiter_tp", x, sr)
        old, new = thd_db(legacy(x)[s, 0], f, sr), thd_db(y[s, 0], f, sr)
        expect(f"限幅器: {f:g} Hz 正弦压 6 dB 的总谐波失真 ≤ -80 dB，现有 master.limit 是 {old:.1f} dB", new <= -80 and new < old - 30, f"{new:.1f} dB")
    x = tone(41.2, 6.0, sr, 0.8, 2) + tone(1000, 6.0, sr, 0.2, 2)
    x = x / np.max(np.abs(x)) * 10 ** (5 / 20)
    old, new = _imd_db(legacy(x)[s, 0], sr), _imd_db(run("limiter_tp", x, sr)[0][s, 0], sr)
    expect(f"限幅器: 41.2 Hz + 1 kHz 的互调 ≤ -60 dB，现有是 {old:.1f} dB", new <= -60, f"{new:.1f} dB")
    n = 8 * sr
    kick, tk = np.zeros(n), np.arange(int(0.2 * sr)) / sr
    for k in range(16):
        kick[k * sr // 2 : k * sr // 2 + tk.size] += 1.8 * np.sin(2 * np.pi * 55 * tk) * np.exp(-tk / 0.045)
    x = np.repeat((kick + tone(220, 8.0, sr, 0.12)[:, 0])[:, None], 2, axis=1)
    below(f"限幅器: 鼓点之间铺底掉的电平（现有 {_pump_db(x, legacy(x), sr):.2f} dB）", _pump_db(x, run("limiter_tp", x, sr)[0], sr), 0.5, " dB")

    # 任何输入，按几把不同的尺子量都不过天花板
    ffmpeg = common.find_tool("ffmpeg")
    if not ffmpeg:
        SKIPS.append("没找到 ffmpeg：限幅器真峰值没有用 ebur128 核对")
    over, seen, ffbad = [], [], []
    for sr in (44100, 48000):
        r, m = np.random.default_rng(3), sr + 4800
        k = np.arange(m)
        isp = np.zeros(m)
        for c0 in range(500, m - 500, 3000):  # 采样点只有 ±1，采样点之间能冒到 +10 dB 以上的最坏排列
            isp[c0 - 200 : c0 + 200] = np.sign(np.sinc(np.arange(-200, 200) - 0.5))
        cases = {
            "白噪 +12 dB": r.standard_normal((m, 2)) * 4, "方波": np.repeat(np.sign(np.sin(2 * np.pi * 997 * k / sr))[:, None], 2, 1) * 2,
            "sr/4 相位 45°": (np.sin(np.pi / 2 * k + np.pi / 4) * 1.5)[:, None], "奈奎斯特": np.where(k % 2, 1.2, -1.2)[:, None],
            "0.45 sr": np.sin(2 * np.pi * 0.45 * k + 0.3)[:, None] * 1.5, "单样本脉冲": np.where(k % 997 == 0, 3.0, 0.0)[:, None],
            "直流": np.full((m, 1), 2.0), "采样点之间的最坏情况": isp[:, None], "100 个采样": r.standard_normal((100, 2)) * 3, "1 个采样": np.array([[2.5]]),
            "扫频": np.sin(2 * np.pi * 50 * (400 ** (k / m) - 1) / math.log(400) * m / sr)[:, None] * 3,
            "已削波的噪声": np.clip(r.standard_normal((m, 2)), -1, 1),
        }
        for cname, x in cases.items():
            for params in ({}, {"ceiling_db": -0.1, "hold_ms": 0.0, "release_ms": 10.0, "lookahead_ms": 0.5}, {"gain_db": 18.0, "slow_mix": 0.7}):
                y, info = run("limiter_tp", x, sr, **params)
                c = params.get("ceiling_db", -1.0)
                got = max(_ruler(y, sr), common.true_peak_db(y), peak_db(y))
                seen.append(got - c)
                if got > c + 0.01:
                    over.append(f"{cname}@{sr} {params}: {got:.3f}")
            if ffmpeg and x.shape[0] > sr:
                from analyze_audio import ebur128

                y, _ = run("limiter_tp", x, sr)
                # 文件从响声中间突然开始时，ffmpeg 的重采样器会把开头镜像延长，读数是假的，所以两头各淡 5 ms 再量
                y, _ = run("fade", y, sr, fade_in_ms=5.0, fade_out_ms=5.0)
                with tempfile.TemporaryDirectory(prefix="sp-fxcore-") as td:
                    p = Path(td) / "t.wav"
                    common.write_wav(p, y, sr, "FLOAT")
                    v = (ebur128(p) or {}).get("true_peak_dbtp")
                if v is None or v > -1.0 + 0.05:
                    ffbad.append(f"{cname}@{sr}: {v}")
    expect(f"限幅器: {len(seen)} 组极端输入，三种滤波器 64 倍过采样和 common.true_peak_db 量的真峰值都 ≤ 天花板（容差 0.01 dB，最高 {max(seen):+.4f}）", not over, over[:5])
    if ffmpeg:
        expect("限幅器: 同样的输入用 ffmpeg ebur128 量也 ≤ -1.0 dBTP", not ffbad, ffbad)

    sr = 48000
    # 更长更陡的滤波器（半长 128）和上面几条只在 20 kHz 以上有分别：内容到 20 kHz 为止时，读数也不能超
    x = fc.fx_lpf(noise(1.2, sr, 2, 2.0, 21), sr, freq_hz=17000.0, slope_db_oct=48)[0]
    y, _ = run("limiter_tp", x, sr)
    below("限幅器: 内容到 20 kHz 为止的噪声，用半长 128 的陡滤波器量", _ruler(y, sr, ((128, 9.0),)), -1.0 + 0.02, " dBTP")

    x = tone(1000, 1.0, sr, 0.5, 2)
    y, i = run("limiter_tp", x, sr)
    expect("限幅器: 没超天花板时逐样本不变", np.array_equal(x, y) and i["max_gr_db"] == 0.0, i)
    _, i = run("limiter_tp", tone(1000, 1.0, sr, 0.5, 2), sr, gain_db=10.0)
    near("限幅器: 报的最大衰减", i["max_gr_db"], dbv(0.5) + 10.0 + 1.0, 0.03, " dB")
    x = np.full((sr, 1), 0.1)
    x[sr // 2 : sr // 2 + 48] = 1.0
    p = fc.true_peak_envelope(x, sr)
    y, gr = fc.limit_tp(x, p, 1.0, sr, -6.0)
    first, back = (sr // 2 - np.argmax(gr > 1e-6)) / sr * 1000, None
    aft = gr[sr // 2 + 48 :]
    back = np.argmax(aft < 1.0) / sr * 1000
    expect("限幅器: 只在峰前 5 ms 开始动，峰后保持 20 ms 再放开", 4.5 < first < 5.6 and np.min(aft[: int(0.019 * sr)]) > gr.max() - 0.01 and 200 < back < 330,
           (round(first, 2), round(back), round(gr.max(), 2)))
    below("限幅器: 每个样本的增益都够（包络×增益 ≤ 天花板）", float(np.max(p * 10 ** (-gr / 20)) - 10 ** (-6 / 20)), 1e-12)
    a, _ = fc.limit_tp(x, p, 1.0, sr, -6.0, slow_release_ms=600.0, slow_mix=0.0)
    expect("限幅器: slow_mix=0 和不写慢释放逐样本相同", np.array_equal(a, y))
    x = noise(2.0, sr, 2, 0.3)
    a, i1 = fc.limit_true_peak(x, sr, 6.0, -1.0)
    b, i2 = fc.limit_true_peak(x, sr, 6.0, -1.0, envelope=fc.true_peak_envelope(x, sr))
    expect("限幅器: 传进算好的包络结果相同", np.array_equal(a, b))
    for f, amp in ((997.0, 1.0), (12000.0, 0.8)):
        near(f"真峰值: {f:g} Hz 正弦（相位 45°）", fc.true_peak_db(tone(f, 0.5, sr, amp, 1, math.pi / 4)[2400:-2400] * np.hanning(sr // 2 - 4800)[:, None], sr), dbv(amp), 0.02, " dBTP")


def _ef_loop(v: np.ndarray, d: np.ndarray, h) -> np.ndarray:
    """误差反馈量化器的教科书逐样本写法（只在自测里用）：y = round(v + Σ h[k]·e[n-1-k] + d)，e 是总误差。"""
    y, e = np.empty(v.size), [0.0] * len(h)
    for n in range(v.size):
        w = v[n] + sum(a * b for a, b in zip(h, e))
        y[n] = np.round(w + d[n])
        e = [y[n] - w] + e[:-1]
    return y


def group_dither() -> None:
    for sr in (44100, 48000):
        x = tone(997, 4.0, sr, 1e-3) * 0.7
        for bits in (16, 8):
            q = 2.0 ** (bits - 1)
            for kind in ("tpdf", "shaped"):
                y, i = run("dither", x, sr, bits=bits, noise=kind)
                expect(f"抖动 {kind} {bits} bit @{sr}: 每个值都落在整数格点上", np.array_equal(y * q, np.round(y * q)))
        y, _ = run("dither", x, sr)
        e = (y - x) * 32768
        near(f"抖动 tpdf @{sr}: 误差功率 = 1/4 LSB²", float(np.mean(e**2)), 0.25, 0.006)
        below(f"抖动 tpdf @{sr}: 误差均值", abs(float(np.mean(e))), 0.01, " LSB")
        h = max(amp_at(y, 997 * k, sr) for k in (2, 3, 4, 5, 7))
        h0 = max(amp_at(np.round(x * 32768) / 32768, 997 * k, sr) for k in (2, 3, 4, 5, 7))
        expect(f"抖动 @{sr}: -63 dBFS 正弦量化后谐波 ≤ -110 dBFS（不抖动是 {dbv(h0):.0f}）", dbv(h) <= -110, f"{dbv(h):.1f}")
        a, b = ((run("dither", x, sr, noise=k)[0] - x)[:, 0] for k in ("tpdf", "shaped"))
        from scipy.signal import welch

        f, pa = welch(a, sr, nperseg=4096)
        _, pb = welch(b, sr, nperseg=4096)
        band = (f >= 2000) & (f <= 6000)
        worst = max(10 * np.log10(np.mean(pb[(f >= lo) & (f < lo + 500)]) / np.mean(pa[(f >= lo) & (f < lo + 500)])) for lo in range(2000, 6000, 500))
        below(f"抖动 shaped @{sr}: 2–6 kHz 每 500 Hz 的噪声比平直的低", worst, -6.0, " dB")
        w = 2 * np.pi * f[band] / sr
        theory = 10 * np.log10(np.mean(np.abs((1 - np.exp(-1j * w)) * (1 - np.exp(-1j * w) + np.exp(-2j * w))) ** 2))
        near(f"抖动 shaped @{sr}: 2–6 kHz 的下降量和理论一致", 10 * np.log10(np.mean(pb[band]) / np.mean(pa[band])), theory, 0.4, " dB")
    sr = 48000
    x = tone(440, 0.25, sr, 0.3) + noise(0.25, sr, 1, 0.05)
    y, _ = fc.quantize_dither(x, 16, "shaped", seed=7)
    r = np.random.default_rng(7)
    d = (r.random(x.shape) - r.random(x.shape))[:, 0]
    loop = _ef_loop(x[:, 0] * 32768, d, [-2.0, 2.0, -1.0])
    expect("抖动 shaped: 和逐样本的误差反馈量化器逐样本相等", np.array_equal(loop, y[:, 0] * 32768), int(np.count_nonzero(loop != y[:, 0] * 32768)))
    long_dc = np.full((20 * sr, 1), 0.3 / 32768)
    y, _ = run("dither", long_dc, sr, noise="shaped", auto_blank=False)
    near("抖动 shaped: 20 秒的 0.3 LSB 直流不跑偏", float(np.mean(y)) * 32768, 0.3, 1e-4, " LSB")
    a, b = run("dither", x, sr)[0], run("dither", x, sr)[0]
    expect("抖动: 同一个种子逐样本相同，换种子就不同", np.array_equal(a, b) and not np.array_equal(a, run("dither", x, sr, seed=1)[0]))
    z = np.vstack([x, np.zeros((sr // 4, 1)), x])
    y, i = run("dither", z, sr)
    mid = slice(x.shape[0], x.shape[0] + sr // 4)
    expect("抖动: 数字静音段保持全零", not np.any(y[mid]) and i["blanked_samples"] >= sr // 4, i)
    y, _ = run("dither", z, sr, auto_blank=False)
    expect("抖动: 关掉 auto_blank 后静音段也有抖动", np.any(y[mid]))
    grid = np.round(x * 32768) / 32768
    y, i = run("dither", grid, sr)
    expect("抖动: 已经是 16 bit 格点的信号原样通过", np.array_equal(y, grid) and i["blanked_samples"] == grid.shape[0])
    y, i = run("dither", np.full((sr // 10, 1), 1.0 - 1e-6), sr)
    expect("抖动: 满刻度不越界，越界的样本数有报告", np.max(y) <= 32767 / 32768 and i["clipped_samples"] > 0, i)
    import io

    import soundfile as sf

    buf = io.BytesIO()
    y, _ = run("dither", x, sr)
    sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
    buf.seek(0)
    back, _ = sf.read(buf, dtype="float64", always_2d=True)
    expect("抖动: 写成 16 bit WAV 再读回逐样本相同", np.array_equal(back, y))


GROUPS = {"contract": group_contract, "util": group_util, "eq": group_eq, "split": group_split, "match": group_match, "dyn": group_dyn,
          "rider": group_rider, "sat": group_sat, "limit": group_limit, "dither": group_dither}


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="只跑名字带这个关键字的分组")
    ap.add_argument("--numbers", action="store_true", help="通过的条目也打印量到的数")
    args = ap.parse_args(argv)
    RESULTS.clear()
    SKIPS.clear()
    for name, fn in GROUPS.items():
        if args.only and args.only not in name:
            continue
        t0 = time.perf_counter()
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback

            expect(f"{name}: 分组没有跑完", False, f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
        if args.numbers:
            print(f"-- {name} {time.perf_counter() - t0:.1f} 秒")
    for n, ok, d in RESULTS:
        print(f"[{'PASS' if ok else 'FAIL'}] {n}" + (f"  {d[:1500]}" if d and (not ok or args.numbers) else ""))
    for s in SKIPS:
        print(f"[SKIP] {s}")
    good = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n效果器核心自测: {good}/{len(RESULTS)} 通过")
    return 0 if RESULTS and good == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
