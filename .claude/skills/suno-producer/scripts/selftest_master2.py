"""master.py（v2）、post_gates.py、deliver.py 的自测。全部用合成信号和临时目录，不联网，不碰真实项目。

用法
  python selftest_master2.py [--only 关键字] [--numbers] [--keep 目录]
    --only     只跑名字里带这个关键字的分组：limiter legacy master chain auto gates bwf id3 lyrics clips deliver static
    --numbers  通过的条目也打印量到的数
退出码  0 全部通过；1 有失败。末行“母带与交付自测: N/M 通过”。

旧限幅和升级前逐样本比较，用的是升级备份里的 master.py（只读）：默认在工作区的 _backup/suno-producer-2026-12-22-pre-upgrade，
别的位置用环境变量 SUNO_PRE_UPGRADE 指。备份不在就跳过那几条并打印 [SKIP]。没有 ffmpeg 时编码、标签、交付几组也跳过。
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import importlib.util
import io
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import deliver as dl  # noqa: E402
import fx_core as fc  # noqa: E402
import master  # noqa: E402
import post_gates as pg  # noqa: E402
import post_measure as pm  # noqa: E402

SR = 48000
RESULTS: list[tuple[str, bool, str]] = []
SKIPS: list[str] = []
ALLOWED = {"numpy", "scipy", "soundfile", "pyloudnorm", "yaml", "soxr"}


def expect(name: str, ok, detail="") -> None:
    RESULTS.append((name, bool(ok), str(detail)))


def near(name: str, got, want: float, tol: float, unit: str = "") -> None:
    expect(name, got is not None and math.isfinite(got) and abs(got - want) <= tol, f"量到 {got}{unit}，应为 {want:g} ±{tol:g}{unit}")


def below(name: str, got, limit: float, unit: str = "") -> None:
    expect(name, got is not None and math.isfinite(got) and got <= limit, f"量到 {got:.4g}{unit}，上限 {limit:g}{unit}")


def above(name: str, got, limit: float, unit: str = "") -> None:
    expect(name, got is not None and math.isfinite(got) and got >= limit, f"量到 {got:.4g}{unit}，下限 {limit:g}{unit}")


def raises(name: str, fn, exc=ValueError, has: str = "") -> None:
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn()
    except exc as e:
        expect(name, has in str(e), str(e))
    except Exception as e:  # noqa: BLE001
        expect(name, False, f"抛的是 {type(e).__name__}: {e}")
    else:
        expect(name, False, "没有报错")


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


# ============================================================ 合成信号
def shaped_noise(sec: float, bands_db: dict, seed: int, side: float = 0.25) -> np.ndarray:
    """按八个频段的电平塑形的噪声，立体声。bands_db 是各段能量（和 post_measure.BANDS 一一对应）。"""
    rng = np.random.default_rng(seed)
    n = int(sec * SR)
    f = np.fft.rfftfreq(n, 1 / SR)
    amp = np.zeros(f.size)
    for k, (lo, hi) in pm.BANDS.items():
        i = (f >= lo) & (f < hi)
        if i.any():
            amp[i] = 10 ** (bands_db[k] / 20) / np.sqrt(np.maximum(f[i], 1.0) * math.log(hi / lo))

    def one():
        s = amp * np.exp(2j * np.pi * rng.random(f.size))
        return np.fft.irfft(s, n) * math.sqrt(n)

    m, s = one(), one() * side
    f2 = np.fft.rfftfreq(n, 1 / SR)
    s = np.fft.irfft(np.fft.rfft(s) * (f2 > 150), n)  # 低频居中
    x = np.stack([m + s, m - s], axis=1)
    return x / np.abs(x).max()


def band_levels(family: str = "pop") -> dict:
    return {k: float(v["value"]) for k, v in pm.load_targets(family)["band_target"]["bands"].items()}


def beat_env(n: int, bpm: float = 120.0, floor: float = 0.45) -> np.ndarray:
    """每拍一下、慢慢落下去的包络，让信号有拍点也有瞬态。"""
    t = np.arange(n) / SR
    ph = (t * bpm / 60.0) % 1.0
    return floor + (1 - floor) * np.exp(-6.0 * ph) * np.minimum(1.0, ph * 60.0 / bpm / 0.002)


def song(sec: float = 12.0, seed: int = 1, tweak: dict | None = None, peak_db: float = -3.0, sections=None, family: str = "pop") -> np.ndarray:
    b = band_levels(family)
    for k, v in (tweak or {}).items():
        b[k] += v
    x = shaped_noise(sec, b, seed)
    env = beat_env(x.shape[0])
    for s in sections or []:
        env[int(s["start_s"] * SR) :] = env[int(s["start_s"] * SR) :] * 0 + beat_env(x.shape[0])[int(s["start_s"] * SR) :] * 10 ** (s.get("db", 0.0) / 20)
    x = x * env[:, None]
    k = int(0.03 * SR)
    x[:k] *= np.linspace(0, 1, k)[:, None]
    x[-SR:] *= (np.linspace(1, 0, SR) ** 3)[:, None]
    x[-int(0.4 * SR) :] = 0.0
    x[: int(0.05 * SR)] = 0.0
    return x * 10 ** (peak_db / 20) / np.abs(x).max()


def tone(f: float, sec: float, amp: float = 1.0) -> np.ndarray:
    t = np.arange(int(sec * SR)) / SR
    return np.repeat((amp * np.sin(2 * np.pi * f * t))[:, None], 2, axis=1)


def amp_at(v: np.ndarray, f: float) -> float:
    w = np.hanning(v.size)
    return float(abs(np.sum(v * w * np.exp(-2j * np.pi * f * np.arange(v.size) / SR))) / w.sum() * 2)


def thd_db(v: np.ndarray, f: float) -> float:
    h = math.sqrt(sum(amp_at(v, f * k) ** 2 for k in range(2, 12)))
    return 20 * math.log10(max(h, 1e-12) / amp_at(v, f))


def rms_db(x: np.ndarray) -> float:
    return 10 * math.log10(max(float(np.mean(np.square(x, dtype=np.float64))), 1e-15))


def load_wav(p) -> np.ndarray:
    import soundfile as sf

    return sf.read(str(p), dtype="int32")[0]


# ============================================================ 限幅
def t_limiter(td: Path) -> None:
    ceil = -1.3
    for f, old_floor in ((30.0, -50.0), (35.0, -52.0), (41.2, -60.0)):
        x = tone(f, 6.0, 0.5)
        g = ceil + 6.0 - 20 * math.log10(0.5)  # 正好过顶 6 dB
        i = slice(2 * SR, 5 * SR)
        y, info = fc.limit_true_peak(x, SR, g, ceil)
        below(f"真峰值限幅：{f:g} Hz 过顶 6 dB 时谐波失真 ≤ −80 dB", thd_db(np.asarray(y)[i, 0], f), -80.0, " dB")
        p = master.peak_envelope(x.astype(np.float32))
        z, _ = master.limit(x.astype(np.float32), p, 10 ** (g / 20), SR, ceil, 150.0, master._release_pass())
        above(f"旧限幅：同一条件下失真确实更大（{f:g} Hz）", thd_db(np.asarray(z, dtype=np.float64)[i, 0], f), old_floor, " dB")
    below("真峰值限幅：不越过天花板", fc.true_peak_db(np.asarray(y), SR), ceil + 0.02, " dBTP")
    # 41.2 Hz + 1 kHz 的互调：看 1 kHz 旁边的边带
    x = tone(41.2, 6.0, 0.45) + tone(1000.0, 6.0, 0.05)
    y, _ = fc.limit_true_peak(x, SR, 5.0, ceil)
    v = np.asarray(y)[2 * SR : 5 * SR, 0]
    side = max(amp_at(v, 1000.0 + k * 41.2) for k in (-2, -1, 1, 2))
    below("真峰值限幅：低音对 1 kHz 的互调 ≤ −60 dB", 20 * math.log10(side / amp_at(v, 1000.0)), -60.0, " dB")


def _old_master():
    root = Path(os.environ.get("SUNO_PRE_UPGRADE") or common.SUNO_ROOT / "_backup" / "suno-producer-2026-12-22-pre-upgrade")
    f = root / "scripts" / "master.py"
    if not f.is_file():
        return None
    spec = importlib.util.spec_from_file_location("master_pre_upgrade", f)
    m = importlib.util.module_from_spec(spec)
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # 备份目录只读，不在里面留 __pycache__
    try:
        spec.loader.exec_module(m)
    finally:
        sys.dont_write_bytecode = old
    return m


def t_legacy(td: Path) -> None:
    old = _old_master()
    if old is None:
        SKIPS.append("升级备份不在，没有和升级前的 master.py 逐样本比较")
        return
    cases = {"正常动态": song(12, 1), "很轻": song(12, 2, peak_db=-22.0), "过顶很多": song(12, 3, peak_db=-0.2) * np.where(np.arange(12 * SR) % (SR // 2) < 200, 1.0, 0.35)[:, None]}
    gen = common.load_genre("pop-mandopop")
    for i, (nm, x) in enumerate(cases.items()):
        src = td / f"in{i}.wav"
        common.write_wav(src, x, SR, "PCM_24")
        g = gen if i == 0 else common.load_genre(None)
        a = old.process(src, td / f"old{i}", "s", g)
        b = master.process(src, td / f"new{i}", "s", g, limiter_mode="legacy")
        for k, lab in (("master_24bit", "24-bit"), ("master_16bit_dither", "16-bit")):
            expect(f"legacy 和升级前逐样本相同：{nm}，{lab}", np.array_equal(load_wav(a["outputs"][k]), load_wav(b["outputs"][k])), f"衰减 {a['limiter']['max_gain_reduction_db']} dB")
        if i == 0:
            miss = sorted(set(a) - set(b)) + sorted(set(a["limiter"]) - set(b["limiter"])) + sorted(set(a["outputs"]) - set(b["outputs"]))
            expect("报告里以前有的字段都还在", not miss, f"缺 {miss}")
            same = {k: (a[k], b[k]) for k in ("before", "pre_gain_db", "converged", "target_lufs") if a[k] != b[k]}
            expect("报告里的响度、增益、收敛和以前一样", not same and a["after"]["integrated_lufs"] == b["after"]["integrated_lufs"], same)


# ============================================================ 母带默认路径
def t_master(td: Path) -> None:
    x = song(12, 1)
    src = td / "in.wav"
    common.write_wav(src, x, SR, "PCM_24")
    seen = {}
    real = master.render

    def spy(y, *a, **k):
        seen[mode] = np.array(y, copy=True)
        return real(y, *a, **k)

    master.render = spy
    try:
        mode = "tp"
        r = master.process(src, td / "tp", "s")
        mode = "legacy"
        r2 = master.process(src, td / "lg", "s", limiter_mode="legacy")
    finally:
        master.render = real
    expect("不写链时，进限幅器之前的信号和旧算法那条路逐样本相同", np.array_equal(seen["tp"], seen["legacy"]))
    expect("默认就是真峰值限幅，报告写明", r["limiter"]["mode"] == "tp" and r["limiter"]["hold_ms"] > 0 and r["post_chain"] is None and r["auto"] is None, r["limiter"])
    near("默认母带的响度", r["after"]["integrated_lufs"], -14.0, 0.3, " LUFS")
    below("默认母带的真峰值", r["after"]["true_peak_dbtp"], -1.0, " dBTP")
    expect("收敛", r["converged"] and r2["converged"])
    expect("输出和以前一样是 24-bit、16-bit 两个 WAV，采样率不变", _spec(r["outputs"]["master_24bit"]) == ("PCM_24", SR, x.shape[0]) and _spec(r["outputs"]["master_16bit_dither"]) == ("PCM_16", SR, x.shape[0]))
    g = common.load_genre(None)
    g["master"] = {**g["master"], "limiter_mode": "legacy"}
    r3 = master.process(src, td / "tpl", "s", g)
    expect("模板写 limiter_mode: legacy 就走旧算法", r3["limiter"]["mode"] == "legacy" and np.array_equal(load_wav(r3["outputs"]["master_24bit"]), load_wav(r2["outputs"]["master_24bit"])))
    g = common.load_genre(None)
    g["master"] = {**g["master"], "chain": [{"fx": "mono_below", "params": {"freq_hz": 100}}]}
    r4 = master.process(src, td / "tplc", "s", g)
    r5 = master.process(src, td / "none", "s", g, chain="none")
    expect("模板写 master.chain 就启用；chain=none 时连模板的也不用", r4["post_chain"] and r4["post_chain"]["source"] == "模板" and r5["post_chain"] is None and np.array_equal(load_wav(r5["outputs"]["master_24bit"]), load_wav(r["outputs"]["master_24bit"])))
    m44 = td / "mono44.wav"
    common.write_wav(m44, song(6, 4)[:, :1], 44100, "PCM_16")
    r6 = master.process(m44, td / "m44", "s")
    expect("44.1 kHz 单声道照样能做，不改采样率", _spec(r6["outputs"]["master_24bit"])[1] == 44100 and r6["after"]["true_peak_dbtp"] <= -1.0 and r6["converged"], r6["after"])
    g["master"]["limiter_mode"] = "best"
    raises("limiter_mode 写错会说明", lambda: master.process(src, td / "x", "s", g), SystemExit)
    common.write_wav(td / "zero.wav", np.zeros((SR * 2, 2)), SR, "PCM_24")
    raises("静音照旧拒绝", lambda: master.process(td / "zero.wav", td / "z", "s"), SystemExit, "静音")
    expect("命令行：找不到输入返回 2", quiet(master.main, [str(td / "nope.wav"), "--out", str(td)]) == 2)
    expect("命令行：正常返回 0", quiet(master.main, [str(src), "--out", str(td / "cli"), "--name", "c"]) == 0 and (td / "cli" / "c_master-report.json").is_file())
    expect("命令行：--apply-auto 和 --chain 一起用返回 2", quiet(master.main, [str(src), "--out", str(td), "--chain", "chain-example.yaml", "--apply-auto"]) == 2)


def _spec(p) -> tuple:
    import soundfile as sf

    i = sf.info(str(p))
    return i.subtype, i.samplerate, i.frames


# ============================================================ 可选链
def _write(p: Path, text: str) -> Path:
    p.write_text(text, encoding="utf-8")
    return p


def _step(x: np.ndarray, spec: dict, ctx=None, sections=None, family="pop") -> tuple[np.ndarray, dict]:
    st = master.settings()
    y, rows = master.run_chain(np.asarray(x, dtype=np.float32), SR, master.load_chain([spec], st), ctx or {}, sections or [], family, st)
    return np.asarray(y, dtype=np.float64), rows[0]


def _bands(x) -> dict:
    return {k[5:-3]: v for k, v in master.quick_measure(np.asarray(x), SR).items() if k.startswith("band_")}


def t_chain(td: Path) -> None:
    x = song(8, 5)
    y, r = _step(x + 0.02, {"fx": "dc_remove"})
    below("去直流：平均值归零", float(np.abs(y.mean(axis=0)).max()), 1e-5)
    expect("每一步都记 info 和前后测量", r["info"] and r["before"] and r["after"] and r["delta"], sorted(r))
    for nm in ("linear_phase_eq", "eq"):
        t = tone(1000.0, 3.0, 0.2)
        y, _ = _step(t, {"fx": nm, "params": {"bands": [{"type": "peak", "freq": 1000, "gain_db": -2.0, "q": 1.0}]}})
        near(f"{nm}：中心频率压 2 dB", round(rms_db(y[SR : 2 * SR]) - rms_db(t[SR : 2 * SR]), 3), -2.0, 0.05, " dB")
    hot = song(8, 6, {"presence": 9.0})
    y, r = _step(hot, {"fx": "dynamic_eq", "params": {"freq_hz": 3200, "q": 1.0, "threshold_mode": "relative", "threshold_db": -12, "ratio": 2, "range_db": 3}})
    expect("动态 EQ：偏多的频段往下走，不超过 range", -3.05 <= r["delta"]["band_presence_db"] < -0.3, r["delta"]["band_presence_db"])
    ring = x + tone(3100.0, 8.0, 0.05)
    y, _ = _step(ring, {"fx": "resonance_suppressor", "params": {"max_cut_db": 4.0}})
    cut = 20 * math.log10(amp_at(y[2 * SR : 6 * SR, 0], 3100.0) / amp_at(ring[2 * SR : 6 * SR, 0], 3100.0))
    expect("抑制谐振：3.1 kHz 固定突起变小，不超过上限", -4.3 <= cut <= -1.0, f"{cut:.2f} dB")
    y, r = _step(x * 2, {"fx": "multiband_comp", "params": {"threshold_db": -24, "ratio": 2.0, "range_db": 4}})
    expect("多段压缩：有衰减，每段不超过 range", 0.05 < max(b["avg_gr_db"] for b in r["info"]["bands"]) and max(b["max_gr_db"] for b in r["info"]["bands"]) <= 4.01, r["info"]["bands"])
    y, r = _step(x * 2, {"fx": "compressor", "params": {"threshold_db": -12, "ratio": 2.0, "attack_ms": 30, "release_ms": 200}})
    expect("总线压缩：响度往下走", r["delta"]["lufs_i"] < -0.1, r["delta"]["lufs_i"])
    t = tone(200.0, 3.0, 0.7)
    y, _ = _step(t, {"fx": "saturate", "params": {"kind": "tanh", "drive_db": 6, "mix": 0.5}})
    expect("饱和：多出三次谐波", amp_at(y[SR : 2 * SR, 0], 600.0) > 20 * amp_at(t[SR : 2 * SR, 0], 600.0) + 1e-4, amp_at(y[SR : 2 * SR, 0], 600.0))
    dark = song(8, 7, {"high": -15.0, "air": -20.0})
    y, r = _step(dark, {"fx": "exciter", "params": {"freq_hz": 4000, "amount_db": -3}})
    expect("激励：高频段增加", r["delta"]["band_high_db"] + r["delta"]["band_air_db"] > 0.3, r["delta"])
    y, r = _step(x, {"fx": "ms_eq", "params": {"mid_peak_hz": 1000, "mid_peak_db": 2.0}})
    expect("中侧 EQ：中间提 1 kHz，声场相对变窄", r["delta"]["band_mid_db"] > 0.2 and r["delta"]["width_db"] < 0, r["delta"])
    n = x.shape[0]
    lowside = 0.2 * np.sin(2 * np.pi * 60 * np.arange(n) / SR)
    wob = x + np.stack([lowside, -lowside], axis=1)
    y, r = _step(wob, {"fx": "mono_below", "params": {"freq_hz": 120}})
    expect("低频收单声道：左右相关变好", r["after"]["low_corr"] > 0.95 and r["before"]["low_corr"] < 0, (r["before"]["low_corr"], r["after"]["low_corr"]))
    y, r = _step(x, {"fx": "ms_width", "params": {"width": 0.5}})
    near("声场宽度减半：侧声道少 6 dB", r["delta"]["width_db"], -6.02, 0.2, " dB")
    st = master.settings()
    top = max(st["match_eq_defaults"]["max_boost_db"], st["match_eq_defaults"]["max_cut_db"])
    b0 = _bands(dark)
    y, r = _step(dark, {"fx": "match_eq", "params": {"target": "family"}})
    b1 = _bands(y)
    expect("匹配目标曲线：暗的往亮走，单点不超过上限", 0.3 < b1["high"] - b0["high"] and r["info"]["max_boost_db"] <= top + 0.01, r["info"])
    y, r = _step(dark, {"fx": "match_eq"}, ctx={"reference": x, "reference_sr": SR})
    expect("匹配参考曲：同方向", _bands(y)["high"] - b0["high"] > 0.3, _bands(y)["high"] - b0["high"])

    secs = [{"name": "Verse 1", "start_s": 0.0}, {"name": "Pre-Chorus", "start_s": 3.0}, {"name": "Chorus", "start_s": 5.0}]
    g, info = master.section_gain_curve(8 * SR, SR, secs, {"Verse": -1.0, "Chorus": 0.5}, 400)
    expect("段落增益：各段的值对，Chorus 不会碰到 Pre-Chorus", g[SR] == -1.0 and g[4 * SR] == 0.0 and g[7 * SR] == 0.5, (g[SR], g[4 * SR], g[7 * SR]))
    d = np.diff(g[int(2.5 * SR) : int(3.1 * SR)])
    expect("段落增益：斜坡平滑，在下一段开始前走完", (d >= 0).all() and d.max() < 1e-3 and g[3 * SR] == 0.0 and g[int(2.59 * SR)] == -1.0, d.max())
    y, r = _step(x, {"fx": "sections", "params": {"gains_db": {"Verse": -1.0, "Chorus": 0.5}}}, sections=secs)
    near("段落增益：主歌真的低了 1 dB", round(rms_db(y[SR : 2 * SR]) - rms_db(x[SR : 2 * SR]), 3), -1.0, 0.01, " dB")
    raises("段落名对不上会说明", lambda: _step(x, {"fx": "sections", "params": {"gains_db": {"Drop": 1.0}}}, sections=secs), ValueError, "Drop")
    raises("段落增益超过上限会拒绝", lambda: master.load_chain([{"fx": "sections", "params": {"gains_db": {"Verse": 5}}}]), ValueError)
    raises("链里不能写限幅器", lambda: master.load_chain([{"fx": "limiter_tp"}]), ValueError, "limiter_tp")
    raises("削波只能放最后", lambda: master.load_chain([{"fx": "clipper"}, {"fx": "dc_remove"}]), ValueError, "最后")
    raises("不认识的环节会说明", lambda: master.load_chain([{"fx": "magic"}]), ValueError, "magic")
    raises("参数名写错会说明", lambda: master.load_chain([{"fx": "saturate", "params": {"drve_db": 3}}]), ValueError)
    expect("命令行：链写错返回 2", quiet(master.main, [str(Path(__file__)), "--out", str(td), "--chain", str(_write(td / "bad.yaml", "chain: [{fx: magic}]"))]) == 2)
    expect("示例链能读", len(master.load_chain("chain-example.yaml")) == 9)

    # 整条走一遍
    src = td / "in.wav"
    common.write_wav(src, song(12, 5, peak_db=-1.0), SR, "PCM_24")
    base = master.process(src, td / "base", "s")
    ok = master.process(src, td / "ok", "s", chain=[{"fx": "dc_remove"}, {"fx": "clipper", "params": {"max_shave_db": 1.0}}])
    pc = ok["post_chain"]
    expect("可选链：报告里有步骤、等响对比、没有倒退就不留退回版", len(pc["steps"]) == 2 and pc["compare"]["values"] and not pc["compare"]["regressions"] and pc["default_version"]["file"] is None, pc["compare"]["regressions"])
    expect("削波 + 限幅：限幅压得比不削时少", ok["limiter"]["max_gain_reduction_db"] < base["limiter"]["max_gain_reduction_db"], (ok["limiter"]["max_gain_reduction_db"], base["limiter"]["max_gain_reduction_db"]))
    below("削波 + 限幅：真峰值照样合格", ok["after"]["true_peak_dbtp"], -1.0, " dBTP")
    bad = master.process(src, td / "bad", "s", chain=[{"fx": "eq", "params": {"bands": [{"type": "peak", "freq": 2000, "gain_db": -8, "q": 0.6}]}}])
    ids = {q["metric"] for q in bad["post_chain"]["compare"]["regressions"]}
    f = bad["outputs"]["master_24bit"]
    expect("可选链把中频挖掉：标出倒退并写进 notes", "midband_loss_db" in ids and any("倒退" in q for q in bad["notes"]), ids)
    same = all(np.array_equal(load_wav(bad["outputs"][k]), load_wav(base["outputs"][k])) for k in ("master_24bit", "master_16bit_dither"))
    other = bad["outputs"].get("with_chain_24bit")
    expect("有倒退：正式输出（24-bit、16-bit）逐样本等于不加链的母带，带链的另存一份", same and bad["post_chain"]["used"] == "default" and other and not np.array_equal(load_wav(other), load_wav(f))
           and bad["after"] == base["after"] and not (td / "bad" / "default-chain").exists(), (f, other, bad["after"], base["after"]))
    forced = master.process(src, td / "bad", "s", chain=[{"fx": "eq", "params": {"bands": [{"type": "peak", "freq": 2000, "gain_db": -8, "q": 0.6}]}}], force_chain=True)
    expect("点名照用带链的：正式输出是带链那版，默认链的留着", np.array_equal(load_wav(forced["outputs"]["default_chain_24bit"]), load_wav(base["outputs"]["master_24bit"]))
           and not np.array_equal(load_wav(forced["outputs"]["master_24bit"]), load_wav(base["outputs"]["master_24bit"])) and not (td / "bad" / "chain-version").exists(), forced["outputs"])
    ref = td / "ref.wav"
    common.write_wav(ref, song(10, 9), SR, "PCM_24")
    m = master.process(src, td / "ref_out", "s", match_reference=ref)
    q = m["references"][0]
    expect("参考曲只在报告里写文件名和 sha256", q["file"] == "ref.wav" and q["sha256"] == common.sha256_file(ref) and set(q) == {"file", "sha256", "used_by"}, q)


# ============================================================ 自动建议
def _suggest(x, secs=None) -> dict:
    st = master.settings()
    return master.suggest(np.asarray(x, dtype=np.float32), SR, st, "pop", secs or [], -14.0, -1.3)


def t_auto(td: Path) -> None:
    def gains(a) -> dict:
        return {s["id"][5:]: s["params"]["bands"][0]["gain_db"] for s in a["suggestions"] if s["id"].startswith("band.")}

    flat = _suggest(song(12, 1))
    expect("频谱接近目标的混音：不建议 EQ", not gains(flat), gains(flat))
    cap = master.settings()["auto"]["max_eq_db"]
    for nm, tw, sign in (("闷（高频少 9 dB）", {"high": -9.0, "air": -9.0}, 1), ("刺（高频多 9 dB）", {"high": 9.0, "air": 9.0}, -1), ("浑（低中频多 9 dB）", {"low_mid": 9.0}, -1), ("低音过多（多 9 dB）", {"bass": 9.0}, -1)):
        a = _suggest(song(12, 2, tw))
        g = {k: v for k, v in gains(a).items() if k in tw}
        expect(f"--auto：{nm}，方向对", g and all(v * sign > 0 for v in g.values()), gains(a))
        expect(f"--auto：{nm}，单段不超过 ±{cap:g} dB", all(abs(v) <= cap for v in gains(a).values()), gains(a))
        expect(f"--auto：{nm}，每条都写了指标、数、线、出处", all(all(s.get(k) not in (None, "") for k in ("metric", "value", "op", "limit", "source", "why")) for s in a["suggestions"]), a["suggestions"][:1])
    x = song(12, 1)
    lows = 0.3 * np.sin(2 * np.pi * 60 * np.arange(x.shape[0]) / SR)
    fx = {s["fx"] for s in _suggest(x + np.stack([lows, -lows], axis=1))["suggestions"]}
    expect("--auto：低频左右反相，建议收单声道", "mono_below" in fx, fx)
    pk = song(12, 1, peak_db=-12.0)
    pk[SR : -SR : SR // 2] += 0.8
    a = _suggest(pk)
    c = [s for s in a["suggestions"] if s["fx"] == "clipper"]
    expect("--auto：峰太高，建议削波", c and c[0]["params"]["max_shave_db"] <= 2.0, {s["fx"] for s in a["suggestions"]})
    mb = [s for s in a["suggestions"] if s["fx"] == "multiband_comp"]
    if mb:
        lim = master.settings()["auto"]["max_avg_gr_db"]
        w = master._loudest(np.asarray(pk, dtype=np.float32), SR, 30.0)
        _, r = _step(w, {"fx": "multiband_comp", "params": mb[0]["params"]})
        below("--auto：建议的多段压缩平均衰减不超过上限", max(b["avg_gr_db"] for b in r["info"]["bands"]), lim, " dB")
    secs = [{"name": "Verse 1", "start_s": 0.0}, {"name": "Chorus", "start_s": 6.0}]
    fx = {s["fx"] for s in _suggest(song(12, 1), secs)["suggestions"]}
    expect("--auto：副歌不比主歌响，建议收主歌", "sections" in fx, fx)
    up = [{"name": "Verse 1", "start_s": 0.0, "db": -3.0}, {"name": "Chorus", "start_s": 6.0, "db": 0.0}]
    fx = {s["fx"] for s in _suggest(song(12, 1, sections=up), up)["suggestions"]}
    expect("--auto：副歌已经响 3 dB，不建议段落增益", "sections" not in fx, fx)

    src = td / "dark.wav"
    common.write_wav(src, song(12, 2, {"high": -9.0, "air": -9.0}), SR, "PCM_24")
    base = master.process(src, td / "base", "s")
    a = master.process(src, td / "auto", "s", auto=True, family="pop")
    expect("--auto 只建议不动声音：输出和默认逐样本相同", np.array_equal(load_wav(a["outputs"]["master_24bit"]), load_wav(base["outputs"]["master_24bit"])) and not a["auto"]["applied"])
    expect("建议链写成文件，能直接当 --chain 用", master.load_chain(a["outputs"]["suggested_chain"]) == master.load_chain(a["auto"]["chain"]), a["outputs"].get("suggested_chain"))
    b = master.process(src, td / "apply", "s", apply_auto=True, family="pop")
    lift = _bands(common.read_audio(Path(b["outputs"]["master_24bit"]))[0])["high"] - _bands(common.read_audio(Path(base["outputs"]["master_24bit"]))[0])["high"]
    expect("--apply-auto 才照做：高频确实提了", b["auto"]["applied"] and 0.2 < lift <= 2.6, f"{lift:.2f} dB")


# ============================================================ 闸门
def _gate(x, td: Path, name: str, sr: int = SR, subtype: str = "FLOAT", **kw) -> dict:
    p = td / f"{name}.wav"
    common.write_wav(p, x, sr, subtype)
    spec, plats = pg.load_spec()
    return pg.gate_file(p, spec, plats, **kw)


def _st(r: dict, cid: str) -> str | None:
    s = [c["status"] for c in r["checks"] if c["id"] == cid or c["id"].startswith(cid + ".")]
    return None if not s else "WARN" if "WARN" in s else "INFO" if "INFO" in s else "PASS"


def t_gates(td: Path) -> None:
    pre = song(12, 1)
    pre_f = td / "pre.wav"
    common.write_wav(pre_f, pre, SR, "FLOAT")
    r0 = master.process(pre_f, td / "m", "s")
    mf = Path(r0["outputs"]["master_24bit"])
    spec, plats = pg.load_spec()
    good = pg.gate_file(mf, spec, plats, premaster=pre_f, version_of=mf)
    warn = [c["id"] for c in good["checks"] if c["status"] == "WARN"]
    expect("正常母带：没有 WARN", not warn, warn)
    expect("每条都有阈值状态和出处", all(c.get("source") and c["threshold"] == "assumption" for c in good["checks"] if c["op"]))

    n = 12 * SR
    x = song(12, 1, peak_db=-0.05)
    x = np.clip(x * 3.0, -0.999, 0.999)      # 很满、削平
    x[: int(0.05 * SR)] = x[SR : SR + int(0.05 * SR)]  # 一上来就有声音
    x[0] = 0.5
    x[-SR:] = x[3 * SR : 4 * SR]             # 结尾没有收
    x[-1] = 0.4
    x[5 * SR : int(5.2 * SR)] = 0.0          # 中间掉一段
    x = x + 0.004
    x[5 * SR : int(5.2 * SR)] = 0.0
    x[int(2.0 * SR) :: SR // 2, 0] += 0.0
    bad = _gate(x, td, "bad", premaster=pre_f)
    if bad["codecs"]:
        expect("编码后真峰值：正常母带过，削平的那版 WARN", _st(good, "codec_true_peak") == "PASS" and _st(bad, "codec_true_peak") == "WARN", [c.get("true_peak_dbtp") for c in bad["codecs"]])
        expect("编码后超过满刻度：同上", _st(good, "codec_over_fs") == "PASS" and _st(bad, "codec_over_fs") == "WARN", [c.get("samples_over_fs") for c in bad["codecs"]])
        expect("三种编码器都量了", len(good["codecs"]) == 3 and all("error" not in c for c in good["codecs"]), good["codecs"])
    else:
        SKIPS.append("没有 ffmpeg，编码后真峰值没测")
    for cid, lab in (("start_step", "起头就有电平"), ("tail_level", "尾巴被截"), ("tail_step", "末样本不在零"), ("dc", "直流"), ("digital_silence", "中间数字静音"), ("loud_true_peak", "比 −14 响时真峰值太高"), ("plr_drop", "峰值余量掉很多")):
        expect(f"{lab}：坏例 WARN，好例不报", _st(bad, cid) == "WARN" and _st(good, cid) in ("PASS", None), (_st(bad, cid), _st(good, cid)))
    z = next(c for c in bad["checks"] if c["id"] == "digital_silence")
    expect("数字静音的位置对", z["where"] and abs(z["where"][0]["start_s"] - 5.0) < 0.01, z.get("where"))
    expect("开头太短：0 毫秒给 INFO", _st(bad, "lead_short") == "INFO" and _st(good, "lead_short") == "PASS")

    y = np.concatenate([np.zeros((2 * SR, 2)), pre[: 8 * SR] * 0.5, np.zeros((3 * SR, 2))])
    r = _gate(y, td, "pads")
    expect("开头静音 2 秒 WARN，结尾静音 3 秒 INFO", _st(r, "lead_long") == "WARN" and _st(r, "tail_silence_long") == "INFO" and _st(good, "lead_long") == "PASS", (_st(r, "lead_long"), _st(r, "tail_silence_long")))
    f = song(12, 3)
    f[-4 * SR :] *= np.geomspace(1, 1e-3, 4 * SR)[:, None]
    e = pg.edges(f, SR, spec["fade"])
    e2 = pg.edges(pre[: 6 * SR], SR, spec["fade"])
    expect("淡出：4 秒淡出认得出，没淡出的不报", e["fade"] and 2.0 <= e["fade"]["length_s"] <= 5.5 and e2["fade"] is None, (e["fade"], e2["fade"]))

    k = pre.copy()
    for i in range(14):
        k[SR // 2 + i * int(0.7 * SR)] = 0.9 * (-1) ** i
    r = _gate(k, td, "clicks", premaster=pre_f)
    expect("咔哒：14 个单样本脉冲 WARN，也算作新增", _st(r, "clicks") == "WARN" and _st(r, "new_clicks") == "WARN" and _st(good, "new_clicks") == "PASS", next(c["value"] for c in r["checks"] if c["id"] == "clicks"))

    s = shaped_noise(12, band_levels(), 8)[:, 0] * 0.3
    anti = np.stack([pre[:, 0] * 0.2 + s, pre[:, 0] * 0.2 - s], axis=1)
    r = _gate(anti, td, "anti", premaster=pre_f)
    expect("折单声道、低频相关、宽度变化：左右反相 WARN", {_st(r, c) for c in ("mono_fold", "mono_fold_band", "low_corr", "low_corr_drop", "width_change")} == {"WARN"}, {c: _st(r, c) for c in ("mono_fold", "mono_fold_band", "low_corr", "low_corr_drop", "width_change")})

    t = np.arange(n) / SR
    sub = np.repeat((0.6 * np.sin(2 * np.pi * 50 * t))[:, None], 2, axis=1) + pre * 0.03
    r = _gate(sub, td, "sub", premaster=pre_f)
    expect("小喇叭：能量全在 50 Hz 的 WARN，正常的不报", _st(r, "small_loudness") == "WARN" and _st(good, "small_loudness") == "PASS", (r["small_speaker"], good["small_speaker"]))
    expect("频段偏移、中频损失：和母带前差很多时 WARN", _st(r, "band_shift") == "WARN" and _st(r, "midband_loss") == "WARN", (_st(r, "band_shift"), _st(r, "midband_loss")))

    voc = np.repeat((0.2 * np.sin(2 * np.pi * 150 * t) * (np.sin(2 * np.pi * 0.5 * t) > 0))[:, None], 2, axis=1)
    voc2 = np.repeat((0.2 * np.sin(2 * np.pi * 1000 * t) * (np.sin(2 * np.pi * 0.5 * t) > 0))[:, None], 2, axis=1)
    for nm, v in (("v150", voc), ("v1k", voc2), ("inst", pre * 0.4)):
        common.write_wav(td / f"{nm}.wav", v, SR, "FLOAT")
    r1 = pg.gate_file(mf, spec, plats, vocal=td / "v150.wav", instrumental=td / "inst.wav")
    r2 = pg.gate_file(mf, spec, plats, vocal=td / "v1k.wav", instrumental=td / "inst.wav")
    expect("小喇叭上的主唱：只有 150 Hz 的掉下去，1 kHz 的还在", _st(r1, "small_vocal_drop") == "WARN" and _st(r2, "small_vocal_drop") == "PASS", (r1["small_speaker"], r2["small_speaker"]))
    expect("没有分轨时写明没量", any("主唱" in q for q in good["skipped"]), good["skipped"])

    late = np.concatenate([np.zeros((480, 2)), pre[:-480]])
    r = _gate(late, td, "late", premaster=pre_f, version_of=pre_f)
    expect("挪了 10 毫秒：和母带前、和主版本都 WARN", _st(r, "align_lag") == "WARN" and _st(r, "version_lag") == "WARN" and _st(r, "length_diff") == "PASS", {c: _st(r, c) for c in ("align_lag", "version_lag", "length_diff")})
    r = _gate(pre[: -SR // 2], td, "short", version_of=pre_f)
    expect("比主版本短半秒：WARN", _st(r, "length_diff") == "WARN" and _st(good, "length_diff") == "PASS")
    sq = np.clip(pre * 8, -0.3, 0.3)
    r = _gate(sq, td, "squash", premaster=pre_f)
    expect("瞬态被压平：PSR WARN", _st(r, "psr_drop") == "WARN" and _st(good, "psr_drop") == "PASS", next(c["value"] for c in r["checks"] if c["id"] == "psr_drop"))

    from scipy.signal import butter, sosfilt

    low = np.repeat((0.5 * np.sin(2 * np.pi * 42 * t) * beat_env(n))[:, None], 2, axis=1) + pre * 0.05
    hp = sosfilt(butter(4, 20.0, "highpass", fs=SR, output="sos"), low, axis=0)
    lag = pg.time_lag(hp, low, SR)
    expect("低音重的伴奏过 20 Hz 高通：不会误报整体挪位", lag and round(lag[0]) == 0, lag)
    P = {p["id"]: p for p in plats["platforms"]}
    a = pg.playback(-10.0, -1.0, P["spotify"])
    expect("平台推算：比目标响就往下降", a["gain_db"] == -4.0 and a["playback_true_peak_dbtp"] == -5.0, a)
    a = pg.playback(-18.0, -3.0, P["spotify"])
    expect("平台推算：往上抬但留 1 dB 余量", a["gain_db"] == 2.0 and a["playback_lufs"] == -16.0 and a["note"], a)
    expect("平台推算：YouTube 不往上抬", pg.playback(-18.0, -3.0, P["youtube"])["gain_db"] == 0.0)
    a = pg.playback(-14.0, -1.0, P["spotify_loud"])
    expect("平台推算：Spotify Loud 会用限幅器，写出压多少", a["playback_lufs"] == -11.0 and a["playback_true_peak_dbtp"] == -1.0 and "3" in (a["note"] or ""), a)
    expect("平台推算：没有可靠数字的不编", pg.playback(-14.0, -1.0, P["tiktok"])["playback_lufs"] is None)
    expect("平台数字写了核对日期和出处", str(plats["checked"]) == "2026-12-22" and all(p["source"] and p["confidence"] for p in plats["platforms"]))
    rc = quiet(pg.main, [str(mf), "--premaster", str(pre_f), "--out", str(td / "rep")])
    j = json.loads((td / "rep" / "s_master_24bit_gates-report.json").read_text(encoding="utf-8"))
    expect("命令行：返回 0，写出 json 和 md", rc == 0 and j["tool"] == "gates" and (td / "rep" / "s_master_24bit_gates-report.md").is_file())
    expect("命令行：有 WARN 也返回 0，找不到文件返回 2", quiet(pg.main, [str(td / "bad.wav"), "--out", str(td / "rep")]) == 0 and quiet(pg.main, [str(td / "none.wav")]) == 2)


# ============================================================ 写标签
def t_bwf(td: Path) -> None:
    rng = np.random.default_rng(3)
    mono = rng.uniform(-0.5, 0.5, (4801, 1))  # 24-bit 单声道奇数个样本：data 块长度是奇数，要补零
    common.write_wav(td / "a.wav", mono, SR, "PCM_24")
    r = dl.write_bwf(td / "a.wav", td / "b.wav", "灯还亮着 & <测试>", "说明：本机处理", "processed locally")
    a, b = (td / "a.wav").read_bytes(), (td / "b.wav").read_bytes()
    da, db_ = ([bs[o : o + n] for k, o, n in dl.riff_chunks(bs) if k == b"data"][0] for bs in (a, b))
    expect("bext / iXML：音频数据逐字节不变", da == db_ and r["audio_bytes_identical"], (len(da), len(db_)))
    expect("RIFF 总长度字段对、奇数块补零", struct.unpack("<I", b[4:8])[0] == len(b) - 8 and len(b) % 2 == 0, len(b))
    t = dl.read_wav_tags(td / "b.wav")
    expect("bext 读回：描述、日期、版本、编码历史", t["bext"]["description"] == "processed locally" and len(t["bext"]["date"]) == 10 and t["bext"]["version"] == 1 and "F=48000,W=24,M=mono" in t["bext"]["coding_history"], t["bext"])
    expect("iXML 读回：中文标题，特殊字符转义", "灯还亮着 &amp; &lt;测试&gt;" in t["ixml"])
    import xml.etree.ElementTree as ET

    expect("iXML 是合法的 XML", ET.fromstring(t["ixml"].encode("utf-8")).findtext("PROJECT") == "灯还亮着 & <测试>")
    import soundfile as sf

    expect("加了块的 WAV 照样能读，样本相同", np.array_equal(sf.read(str(td / "a.wav"), dtype="int32")[0], sf.read(str(td / "b.wav"), dtype="int32")[0]))
    (td / "x.wav").write_bytes(b"not a wav file at all")
    raises("不是 WAV 会说明", lambda: dl.write_bwf(td / "x.wav", td / "y.wav", "t", "n", "n"), dl.DeliverError)


def t_id3(td: Path) -> None:
    b = dl.build_id3({"title": "测试", "artist": "待填艺人", "bpm": "98", "lyrics": "第一行\nline two\n둘째", "comment": "c"}, "zho", ("image/jpeg", b"\xff\xd8" + b"z" * 5000))
    (td / "t.mp3").write_bytes(b)
    r = dl.read_id3(td / "t.mp3")
    expect("ID3：标题、速度、语言、歌词读回一致", r.get("TIT2") == "测试" and r.get("TBPM") == "98" and r.get("TLAN") == "zho" and r.get("USLT") == "第一行\nline two\n둘째" and r.get("USLT.lang") == "zho", r)
    expect("ID3：没给的字段不写（不编 ISRC）", "TSRC" not in r and "TCOM" not in r)
    for k, w in (("G minor", "Gm"), ("C# major", "C#"), ("Bb大调", "Bb"), ("f♯ min", "F#m"), ("不知道", None), (None, None)):
        expect(f"调号写法：{k} → {w}", dl.key_tag(k) == w, dl.key_tag(k))


# ============================================================ 歌词时间轴
LYR = """<!-- keep: AF03 测试 -->
[Verse 1 - soft]
Hello morning light on the window
今晚灯还亮着

[Chorus]
Keep the kettle warm for me
This line was never sung at all
Keep the kettle warm for me
[End]
"""


def _words(spec: list[tuple[str, float]], step: float = 0.3) -> list[dict]:
    out = []
    for text, t0 in spec:
        toks = text.split() if text.isascii() else list(text)
        for i, w in enumerate(toks):
            out.append({"word": (" " if text.isascii() else "") + w, "start": round(t0 + i * step, 3), "end": round(t0 + (i + 1) * step - 0.02, 3)})
    return out


def _transcript(extra=()) -> dict:
    rows = [("Hello morning light on the window", 4.0), ("今晚灯还亮着", 7.0), ("Keep the kettle warm for me", 12.0), *extra, ("Keep the kettle warm for me", 28.0)]
    segs = []
    for text, t in rows:
        w = _words([(text, t)])
        segs.append({"start": w[0]["start"], "end": w[-1]["end"], "text": text, "words": w})
    return {"tool": "transcribe", "segments": segs}


META = {"title": "Test Song", "values": {"artist": "待填艺人", "album": None}}


def _parse_srt(s: str) -> list[tuple[float, float, str]]:
    def t(v):
        h, m, r = v.split(":")
        a, b = r.split(",")
        return int(h) * 3600 + int(m) * 60 + int(a) + int(b) / 1000

    out = []
    for blk in s.strip().split("\n\n"):
        ln = blk.split("\n")
        a, b = ln[1].split(" --> ")
        out.append((t(a), t(b), "\n".join(ln[2:])))
    return out


def t_lyrics(td: Path) -> None:
    cfg = dl.load_spec()["lyrics"]
    lines = dl.lyric_lines(LYR)
    expect("歌词：去掉注释和标签，留下 5 行和段名", [q["text"] for q in lines][:2] == ["Hello morning light on the window", "今晚灯还亮着"] and len(lines) == 5 and lines[0]["section"].startswith("Verse"), lines)
    rows, miss = dl.time_lines(lines, _transcript()["segments"], cfg, 40.0)
    expect("对上的 4 行有时间，没唱的那行不编时间、列进 missing", len(rows) == 4 and [m["text"] for m in miss] == ["This line was never sung at all"], (len(rows), miss))
    expect("开始时间来自转写", [round(r["start"], 2) for r in rows] == [4.0, 7.0, 12.0, 28.0], [r["start"] for r in rows])
    expect("时间合法：结束晚于开始、不重叠", not dl.check_timing(rows, 40.0), dl.check_timing(rows, 40.0))
    expect("逐字：英文按词、中文按字", [w["text"].strip() for w in rows[1]["words"]] == list("今晚灯还亮着") and len(rows[0]["words"]) == 6, rows[1]["words"][:2])
    srt = dl.to_srt(rows)
    p = _parse_srt(srt)
    expect("SRT：能解析，时间递增，文字一致", len(p) == 4 and all(b > a for a, b, _ in p) and all(p[i][0] >= p[i - 1][1] for i in range(1, 4)) and p[1][2] == "今晚灯还亮着", p)
    lrc = dl.to_lrc(rows, META, 40.0)
    ts = [ln for ln in lrc.splitlines() if ln[1:3].isdigit()]
    expect("LRC：标签头和 [mm:ss.xx] 行，长间奏后清屏", "[ti:Test Song]" in lrc and "[length:00:40]" in lrc and "[00:04.00]Hello morning light on the window" in ts and any(ln.endswith("]") for ln in ts), ts)
    wl = dl.to_lrc(rows, META, 40.0, words=True)
    expect("逐字 LRC：每个词前有 <时间>", "<00:07.00>今<00:07.30>晚" in wl and "<00:04.00>Hello <00:04.30>morning" in wl, wl.splitlines()[-6:])
    v = dl.to_vtt(rows)
    expect("VTT：有文件头，用点号毫秒", v.startswith("WEBVTT\n\n00:00:04.000 --> "), v[:60])
    a = dl.to_ass(rows, "Test Song")
    ks = [int(k.split("}")[0]) for k in a.split("Dialogue:")[1].split("\\k")[1:]]
    expect("ASS：卡拉OK 时长加起来等于这一行", "[V4+ Styles]" in a and a.count("Dialogue:") == 4 and abs(sum(ks) - round((rows[0]["words"][-1]["end"] - rows[0]["start"]) * 100)) <= 1, ks)

    over = _transcript()["segments"]
    over[0]["words"][-1]["end"] = 9.0  # 第一行拖到第二行后面
    r2, _ = dl.time_lines(lines, over, cfg, 40.0)
    expect("上一行拖过界：截到下一行之前", not dl.check_timing(r2, 40.0) and r2[0]["end"] < r2[1]["start"], (r2[0]["end"], r2[1]["start"]))
    bad = [{"start": 1.0, "end": 1.0}, {"start": 0.5, "end": 50.0}]
    expect("校验：长度为零、重叠、超时长都能查出来", len(dl.check_timing(bad, 40.0)) == 3, dl.check_timing(bad, 40.0))
    seg = _transcript()["segments"]
    seg[0]["words"] = seg[0]["words"][1:]  # 转写漏了第一个词
    r3, _ = dl.time_lines(lines, seg, cfg, 40.0)
    expect("漏了行首一个词：往前推一个词的时长并标出来", r3[0]["backdated"] and 3.9 <= r3[0]["start"] < 4.3, r3[0]["start"])

    v = np.zeros((40 * SR, 2))
    v[int(4.2 * SR) : 6 * SR] = v[7 * SR : 9 * SR] = v[int(12.02 * SR) : 14 * SR] = v[28 * SR : 30 * SR] = 0.3
    v += np.random.default_rng(1).normal(0, 1e-4, v.shape)
    common.write_wav(td / "voc.wav", v, SR, "FLOAT")
    r5, _ = dl.time_lines(lines, _transcript()["segments"], cfg, 40.0)
    q = dl.refine_starts(r5, td / "voc.wav", cfg)
    expect("转写标早了 0.2 秒：按主唱分轨挪到开口的地方，本来就对的不动", abs(r5[0]["start"] - 4.2) <= 0.02 and r5[1]["start"] == 7.0 and q["moved_lines"] == 1 and not dl.check_timing(r5, 40.0), (q, [r["start"] for r in r5]))

    al = {"audio_id": "abc", "words": [{"word": "[Verse", "start_s": 0, "end_s": 0.1, "success": True}, {"word": " 1]\nHello ", "start_s": 4.0, "end_s": 4.3, "success": True}, {"word": "morning\n", "start_s": 4.3, "end_s": 4.7, "success": True}, {"word": "gone ", "start_s": -1, "end_s": -1, "success": False}]}
    (td / "al.json").write_text(json.dumps(al), encoding="utf-8")
    segs, kind, _ = dl.read_timing(td / "al.json")
    r4, _ = dl.time_lines([{"section": "V", "text": "Hello morning"}], segs, cfg, 40.0)
    expect("Suno 对齐结果：标签跳过，没成功的词不用", kind == "Suno 对齐" and r4 and r4[0]["start"] == 4.0 and len(r4[0]["words"]) == 2, r4)
    (td / "no.json").write_text("{}", encoding="utf-8")
    raises("时间文件里没有时间会说明", lambda: dl.read_timing(td / "no.json"), dl.DeliverError, "没有逐词时间")


# ============================================================ 剪辑
SECS = [{"name": "Intro", "start_s": 0.0, "end_s": 4.0}, {"name": "Verse 1", "start_s": 4.0, "end_s": 12.0}, {"name": "Chorus", "start_s": 12.0, "end_s": 20.0},
        {"name": "Verse 2", "start_s": 20.0, "end_s": 28.0}, {"name": "Chorus", "start_s": 28.0, "end_s": 36.0}, {"name": "Outro", "start_s": 36.0, "end_s": 40.0}]


def t_clips(td: Path) -> None:
    grid = {"bpm": 120.0, "beats": [k * 0.5 for k in range(80)], "bpb": 4, "downbeat": 0, "how": "t"}
    p = dl.plan_clip(SECS, 40.0, 30.0, grid, 0.5)
    expect("30 秒：整小节，从副歌占得最多的段落开头起", p["length_s"] == 30.0 and p["bars"] == 15 and p["start_s"] == 4.0 and p["from_section"] == "Verse 1", p)
    p = dl.plan_clip(SECS, 40.0, 10.0, grid, 0.5)
    expect("10 秒：从副歌起", p["from_section"] == "Chorus" and p["start_s"] in (12.0, 28.0) and p["length_s"] == 10.0, p)
    g2 = {**grid, "bpm": 98.0, "beats": [0.11 + k * 60 / 98 for k in range(280)]}
    s = [{"name": "Chorus", "start_s": 49.86, "end_s": 71.96}, {"name": "Verse 2", "start_s": 71.96, "end_s": 170.0}]
    p = dl.plan_clip(s, 170.0, 30.0, g2, 0.5)
    k = (p["start_s"] - 0.11) / (60 / 98)
    expect("98 BPM：整小节数，长度不超过目标 0.5 秒，起点在拍上、不晚于段落开头", p["length_s"] <= 30.5 and abs(p["length_s"] / (240 / 98) - p["bars"]) < 1e-9 and abs(k - round(k)) < 1e-6 and p["start_s"] <= 49.86 + 0.1, p)
    expect("没有段落：取中间并写明", dl.plan_clip([], 40.0, 10.0, grid, 0.5)["from_section"] is None)


# ============================================================ 交付
def make_project(root: Path) -> Path:
    """一个小项目：40 秒、120 BPM，有母带、伴奏、带和声伴奏、清唱、歌词、转写、封面。"""
    pj = root / "test-song"
    x = song(40, 11, sections=[{"start_s": s["start_s"], "db": 0.0 if s["name"] == "Chorus" else -3.0} for s in SECS])
    for d in ("inbox", "04_takes", "05_stems", "06_mix", "07_master/main", "07_master/instrumental", "01_analysis", "02_brief", "08_delivery/01_final_music", "00_input"):
        (pj / d).mkdir(parents=True)
    w = common.write_wav
    w(pj / "04_takes" / "take.wav", x, SR, "PCM_16")
    shutil.copy2(pj / "04_takes" / "take.wav", pj / "inbox" / "take.wav")
    v = np.repeat((0.15 * np.sin(2 * np.pi * 440 * np.arange(x.shape[0]) / SR) * (np.arange(x.shape[0]) % SR < SR // 2))[:, None], 2, axis=1)
    w(pj / "05_stems" / "lead_vocals.wav", v, SR, "PCM_24")
    w(pj / "06_mix" / "acapella.wav", v, SR, "FLOAT")
    for n in ("instrumental", "instrumental_with_bgv"):
        w(pj / "06_mix" / f"{n}.wav", x * 0.6, SR, "FLOAT")
    y = np.asarray(fc.limit_true_peak(x, SR, 3.0, -1.3)[0])
    w(pj / "07_master" / "main" / "test-song_master_24bit.wav", y, SR, "PCM_24")
    w(pj / "07_master" / "instrumental" / "test-song_instrumental_master_24bit.wav", y * 0.8, SR, "PCM_24")
    common.write_json(pj / "07_master" / "main" / "test-song_master-report.json", {"input": str(pj / "04_takes" / "take.wav")})
    common.write_json(pj / "07_master" / "instrumental" / "test-song_instrumental_master-report.json", {"input": str(pj / "06_mix" / "instrumental.wav")})
    shutil.copy2(pj / "07_master" / "main" / "test-song_master_24bit.wav", pj / "08_delivery" / "01_final_music")
    common.write_json(pj / "project.json", {"name": "test-song", "title": "灯还亮着", "bpm": 120, "key": "G minor", "genre_template": "pop-mandopop", "last_take": "take.wav", "status": "TECH_PASS",
                                            "sections": [{"name": s["name"], "start_s": s["start_s"]} for s in SECS], "suno": {"model": "v6"}})
    (pj / "02_brief" / "lyrics.md").write_text(LYR, encoding="utf-8")
    common.write_json(pj / "01_analysis" / "transcript.json", _transcript())
    common.run([common.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=navy:s=1600x1600", "-frames:v", "1", pj / "cover.jpg"])
    return pj


def _snap(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): common.sha256_file(p) for p in root.rglob("*") if p.is_file()}


def t_deliver(td: Path) -> None:
    if not (common.find_tool("ffmpeg") and common.find_tool("ffprobe")):
        SKIPS.append("没有 ffmpeg / ffprobe，交付这一组没测")
        return
    pj = make_project(td)
    before = _snap(pj)
    r = quiet(dl.deliver, pj, cd=True, log=lambda *_: None)
    expect("交付跑完，没有失败的组", not r["failed"], r["failed"])
    after = _snap(pj)
    expect("原有文件一个没改、没删", all(after.get(k) == v for k, v in before.items()), [k for k, v in before.items() if after.get(k) != v])
    rel = pj / "08_delivery" / "07_release"
    names = {p.relative_to(rel).as_posix() for p in rel.rglob("*") if p.is_file()}
    want = {"tagged/test-song.wav", "tagged/test-song.flac", "tagged/test-song.mp3", "tagged/test-song.m4a", "tagged/test-song_instrumental.flac", "tagged/test-song_tv.flac", "lyrics/test-song.lrc", "lyrics/test-song.srt",
            "lyrics/test-song.vtt", "lyrics/test-song.ass", "lyrics/test-song.words.lrc", "clips/test-song_clip30s_24bit.wav", "versions/test-song_cd_16bit_44k1.wav", "versions/tv/test-song_tv_master_24bit.wav",
            "metadata.json", "delivery-manifest.json", "delivery-manifest.md"}
    expect("该有的文件都在", want <= names, sorted(want - names))
    expect("每个带标签的文件读回都对得上", r["tag_checks"] and all(c["ok"] for c in r["tag_checks"]), [c for c in r["tag_checks"] if not c["ok"]])
    main = load_wav(pj / "07_master" / "main" / "test-song_master_24bit.wav")
    expect("WAV、FLAC 解出来和母带逐样本相同", np.array_equal(main, load_wav(rel / "tagged" / "test-song.wav")) and np.array_equal(main, load_wav(rel / "tagged" / "test-song.flac")))
    g = dl._ff_tags(rel / "tagged" / "test-song.flac")
    expect("FLAC：标题、艺人占位、速度、调、歌词、封面", g["tags"].get("title") == "灯还亮着" and g["tags"].get("artist") == "待填艺人" and g["tags"].get("bpm") == "120" and g["tags"].get("initialkey") == "Gm" and "今晚灯还亮着" in g["tags"].get("lyrics", "") and g["pictures"] == 1, g)
    i = dl.read_id3(rel / "tagged" / "test-song.mp3")
    expect("MP3：歌词在 USLT 里，封面缩小嵌入", "Keep the kettle warm for me" in i.get("USLT", "") and i.get("APIC", {}).get("mime") == "image/jpeg", {k: v for k, v in i.items() if k != "USLT"})
    m = json.loads((rel / "metadata.json").read_text(encoding="utf-8"))
    expect("ISRC、UPC、版权行都空着，列进要你填", m["isrc"] is None and m["upc"] is None and m["p_line"] is None and "isrc" in m["to_fill"] and "artist" in m["to_fill"], m["to_fill"])
    files = {f["file"]: f for f in r["files"]}
    on_disk = {k[len("08_delivery/") :]: v for k, v in after.items() if k.startswith("08_delivery/") and "delivery-manifest" not in k}
    expect("清单覆盖整个交付包，sha256 都对", {k: v["sha256"] for k, v in files.items()} == on_disk, sorted(set(files) ^ set(on_disk)))
    a = files["tagged/test-song.wav" if "tagged/test-song.wav" in files else "07_release/tagged/test-song.wav"]
    expect("清单里音频有采样率、位深、声道、时长、响度、真峰值、来源", a["sample_rate"] == SR and a["bit_depth"] == 24 and a["channels"] == 2 and abs(a["duration_s"] - 40) < 0.01 and a["lufs_i"] is not None and a["true_peak_dbtp"] is not None and a["source"], a)
    expect("原始下载件列了 sha256，相同的标出来", {o["file"]: o["sha256"] for o in r["originals"]} == {k: v for k, v in before.items() if k.split("/")[0] in ("inbox", "04_takes", "05_stems")} and any(o.get("same_as") for o in r["originals"]))
    c = next(q for q in r["clips"] if q["id"] == "clip30")
    y = common.read_audio(rel / "clips" / "test-song_clip30s_24bit.wav")[0]
    near("30 秒剪辑的长度（15 小节）", y.shape[0] / SR, 30.0, 0.001, " s")
    near("剪辑起点在段落开头的那一拍上", c["start_s"], 4.0, 0.03, " s")
    expect("剪辑头尾有淡入淡出", np.abs(y[0]).max() < 1e-3 and np.abs(y[-1]).max() < 1e-3 and rms_db(y[SR : 2 * SR]) > -40)
    expect("整曲不够 61 秒就不出 60 秒剪辑，写明原因", any("60 秒剪辑" in p for p in r["problems"]) and not any("clip60" in n for n in names), r["problems"])
    s = _spec(rel / "versions" / "test-song_cd_16bit_44k1.wav")
    q = files["07_release/versions/test-song_cd_16bit_44k1.wav"]
    expect("CD 规格：16-bit/44.1 kHz，写明是重采样得到的", s[:2] == ("PCM_16", 44100) and "重采样" in q["note"], (s, q.get("note")))
    below("CD 规格：重采样后真峰值照样合格", q["true_peak_dbtp"], -1.0, " dBTP")
    tv = files["07_release/versions/tv/test-song_tv_master_24bit.wav"]
    near("TV 版响度和主版本同一目标", tv["lufs_i"], -14.0, 0.5, " LUFS")
    miss = r["lyrics"]["missing"]
    expect("没唱的那行没有时间，清单里说明", len(miss) == 1 and any("没有时间" in p for p in r["problems"]), r["problems"])

    r2 = quiet(dl.deliver, pj, groups=("clips",), clip_lengths=[10.0], log=lambda *_: None)
    expect("再跑一次写进新目录，不覆盖", r2["release_dir"].endswith("07_release_2") and _snap(rel) == {k[len("08_delivery/07_release/") :]: v for k, v in after.items() if k.startswith("08_delivery/07_release/")}, r2["release_dir"])
    expect("默认不出 CD 规格", not any("44k1" in f["file"] for f in r2["files"] if f["file"].startswith("07_release_2")))
    rc = quiet(dl.main, [str(pj), "--out", str(rel)])
    expect("--out 不是空目录就拒绝，返回 2", rc == 2)
    (td / "m.yaml").write_text("artist: 某人\nisrc: KR-A1B-26-00001\nlanguage: zh\n", encoding="utf-8")
    r3 = quiet(dl.deliver, pj, groups=("tags",), meta_given={"artist": "某人", "isrc": "KR-A1B-26-00001"}, log=lambda *_: None)
    k = dl.read_id3(pj / r3["release_dir"] / "tagged" / "test-song.mp3")
    expect("你给的艺人和 ISRC 照抄进去；伴奏版不用同一个 ISRC", k.get("TPE1") == "某人" and k.get("TSRC") == "KRA1B2600001" and "TSRC" not in dl.read_id3(pj / r3["release_dir"] / "tagged" / "test-song_instrumental.mp3"), k.get("TSRC"))
    raises("ISRC 格式不对会拒绝", lambda: dl.deliver(pj, groups=("tags",), meta_given={"isrc": "123"}, out=td / "o1", log=lambda *_: None), dl.DeliverError, "ISRC")
    (pj / "01_analysis" / "transcript.json").unlink()
    r4 = quiet(dl.deliver, pj, groups=("lyrics",), out=td / "o2", log=lambda *_: None)
    got = {p.name for p in (td / "o2" / "lyrics").glob("*")}
    expect("没有时间来源：只出纯文本，说明缺什么，不编时间", got == {"test-song.txt"} and any("transcribe" in p for p in r4["problems"]), (got, r4["problems"]))
    common.write_json(pj / "01_analysis" / "audio-lyrics-alignment-zz.json", {"audio_id": "other-id", "words": [{"word": "a", "start_s": 0, "end_s": 1, "success": True}]})
    expect("别的 take 的对齐结果不拿来用", dl.find_timing(pj, None, "take.wav")[0] is None)
    (pj / "07_master" / "main" / "test-song_master_24bit.wav").rename(td / "gone.wav")
    expect("还没有母带：返回 2", quiet(dl.main, [str(pj)]) == 2)
    (td / "gone.wav").rename(pj / "07_master" / "main" / "test-song_master_24bit.wav")
    g = quiet(pg.gate_project, pj, *pg.load_spec())
    expect("gates 项目模式：完整版和伴奏版都查，自动找到母带前文件", [q["label"] for q in g] == ["完整版", "伴奏版"] and all(q["premaster"] for q in g) and any(c["id"] == "length_diff.acapella" for c in g[0]["checks"]), [q["premaster"] for q in g])


# ============================================================ 静态检查
def t_static(td: Path) -> None:
    local = {p.stem for p in Path(_HERE).glob("*.py")}
    for n in ("master", "post_gates", "deliver", "selftest_master2"):
        src = (Path(_HERE) / f"{n}.py").read_text(encoding="utf-8")
        mods = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.add(node.module.split(".")[0])
        extra = {m for m in mods if m not in sys.stdlib_module_names and m not in ALLOWED and m not in local}
        expect(f"{n}.py 只 import 标准库和允许的包", not extra, extra)
        home = Path.home().name
        expect(f"{n}.py 没有用户目录和 CRLF", home not in src and "\r\n" not in (Path(_HERE) / f"{n}.py").read_bytes().decode("utf-8"))
    import yaml

    for f in sorted(pg.DATA_DIR.glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        expect(f"{f.name} 能读，写了 schema", isinstance(d, dict) and d.get("schema") == 1)
    spec, _ = pg.load_spec()
    expect("闸门每条都有线、结果等级、提示、出处，等级只有 WARN / INFO", all(c["op"] in pm.OPS and c["level"] in ("WARN", "INFO") and c["hint"] and c["source"] for c in spec["checks"].values()))


GROUPS = (("limiter", t_limiter), ("legacy", t_legacy), ("master", t_master), ("chain", t_chain), ("auto", t_auto), ("gates", t_gates), ("bwf", t_bwf), ("id3", t_id3), ("lyrics", t_lyrics), ("clips", t_clips), ("deliver", t_deliver), ("static", t_static))


def main(argv: list[str] | None = None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_master2.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="只跑名字里带这个关键字的分组")
    ap.add_argument("--numbers", action="store_true", help="通过的条目也打印量到的数")
    a = ap.parse_args(argv)
    RESULTS.clear()
    SKIPS.clear()
    root = Path(tempfile.mkdtemp(prefix="master2-"))
    t0 = time.time()
    try:
        for name, fn in GROUPS:
            if a.only and a.only not in name:
                continue
            n, t1 = len(RESULTS), time.time()
            d = root / name
            d.mkdir()
            try:
                fn(d)
            except Exception as e:  # noqa: BLE001  一组崩了接着跑下一组
                expect(f"{name}：中途出错", False, f"{type(e).__name__}: {e} | {traceback.format_exc().strip().splitlines()[-3].strip()}")
            shutil.rmtree(d, ignore_errors=True)
            print(f"— {name}（{time.time() - t1:.1f} 秒）")
            for nm, ok, det in RESULTS[n:]:
                print(f"  [{'PASS' if ok else 'FAIL'}] {nm}" + (f"  {det[:400]}" if det and (a.numbers or not ok) else ""))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    for s in SKIPS:
        print(f"  [SKIP] {s}")
    ok = sum(1 for r in RESULTS if r[1])
    print(f"用时 {time.time() - t0:.0f} 秒")
    print(f"母带与交付自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) and RESULTS else 1


if __name__ == "__main__":
    sys.exit(main())
