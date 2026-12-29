"""selftest_fx_space.py — fx_space.py 的自测：空间、调制、立体声、频谱修复、音高（2026-12-22）。

用法: python selftest_fx_space.py
全用合成信号和临时目录，不联网，不碰项目文件。每条断言都是可以量的数和容差；全过返回 0，否则返回 1。
"""
from __future__ import annotations

import ast
import inspect
import math
import sys
import tempfile
import time
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np
from scipy import signal

import common
import fx_base
import fx_space as fx

RESULTS: list[tuple[str, bool, str]] = []
SR = 48000


def check(name: str, ok, detail="") -> None:
    ok = bool(ok)
    RESULTS.append((name, ok, str(detail)))
    print(f"[PASS] {name}" if ok else f"[FAIL] {name} {detail}")


def raises(func, text: str = "") -> bool:
    try:
        func()
    except ValueError as exc:
        return text in str(exc)
    return False


# ------------------------------------------------------------------------------------- 合成信号和量法
def go(name, x, sr=SR, ctx=None, **params):
    y, info = fx_base.run(fx.ADAPTERS[name], x, sr, params, ctx)
    return y, info


def st(v):
    return np.stack([v, v], axis=1)


def db(v) -> float:
    return 10.0 * math.log10(float(np.mean(np.asarray(v) ** 2)) + 1e-30)


def pdb(v) -> float:
    return 20.0 * math.log10(float(np.max(np.abs(v))) + 1e-30)


def cents(a, b):
    return 1200.0 * np.log2(np.asarray(a) / b)


def noise(n, seed=0, level=0.1):
    return level * np.random.default_rng(seed).standard_normal(n)


def pink(n, sr=SR, seed=0, level=0.05):
    spec = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    spec /= np.sqrt(np.maximum(np.arange(len(spec)) + 1.0, 20.0 * n / sr))
    z = np.fft.irfft(spec, n)
    return level * z / z.std()


def voice(f, sr=SR, k=1.0):
    """锯齿源过四个共振峰的合成人声；k 是共振峰倍数。"""
    ph = 2 * np.pi * np.cumsum(f) / sr
    x = sum(np.sin(h * ph) / h for h in range(1, int(0.45 * sr / np.max(f))))
    y = signal.lfilter([1.0], formant_poly(sr, k), x)
    return 0.5 * y / np.max(np.abs(y))


def formant_poly(sr, k=1.0):
    a = [1.0]
    for fc, bw in ((700, 90), (1200, 110), (2600, 160), (3500, 200)):
        r = math.exp(-math.pi * bw / sr)
        a = np.convolve(a, [1.0, -2 * r * math.cos(2 * math.pi * fc * k / sr), r * r])
    return a


def sung(sr=SR, seconds=9.0, f0=220.0, segs=((0.5, 2.5), (3.2, 5.2), (6.0, 8.0))):
    n = int(sr * seconds)
    t = np.arange(n) / sr
    e = np.zeros(n)
    for a, b in segs:
        e[int(a * sr) : int(b * sr)] = 1.0
    w = np.hanning(int(0.02 * sr) | 1)
    return voice(f0 * 2 ** (0.3 * np.sin(2 * np.pi * 5.5 * t) / 12), sr) * np.convolve(e, w / w.sum(), "same")


def inst_hz(v, sr=SR):
    return np.diff(np.unwrap(np.angle(signal.hilbert(v)))) * sr / (2 * np.pi)


def lag(a, b, span=2000) -> int:
    """b 比 a 晚多少个样本（互相关的峰）。"""
    n = 1 << int(math.ceil(math.log2(len(a) * 2)))
    r = np.fft.irfft(np.conj(np.fft.rfft(a, n)) * np.fft.rfft(b, n), n)
    r = np.concatenate([r[-span:], r[: span + 1]])
    return int(np.argmax(np.abs(r))) - span


def band_gain(y, x, sr, hz) -> float:
    f, p = signal.welch(y, sr, nperseg=8192)
    _, q = signal.welch(x, sr, nperseg=8192)
    i = int(np.argmin(np.abs(f - hz)))
    return 10 * math.log10(p[i] / q[i])


# ------------------------------------------------------------------------------------- 登记表和边界
IR_FILE = ""


def _args(name):
    return {"path": IR_FILE} if name == "ir_reverb" else {}


def test_registry():
    want = {"space": 5, "mod": 6, "stereo": 6, "spectral": 8, "pitch": 3}
    got = {s: sum(a.stage == s for a in fx.ADAPTERS.values()) for s in want}
    check("登记表：每组的个数", got == want and len(fx.ADAPTERS) == 28, got)
    bad = []
    for name, ad in fx.ADAPTERS.items():
        sig = {k: p.default for k, p in list(inspect.signature(ad.func).parameters.items())[3:]}
        reg = {k: p.default for k, p in ad.params.items()}
        clean, notes = fx_base.clean_params(ad, {})
        if sig != reg or notes or clean != reg or not ad.doc or any(not p.doc for p in ad.params.values()):
            bad.append(name)
    check("登记表：默认值和函数签名一致、都在范围内、都有说明", not bad, bad)
    tree = ast.parse(Path(fx.__file__).read_text(encoding="utf-8"))
    mods = {(n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0]
            for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    extra = mods - {"numpy", "scipy", "soundfile", "fx_base", "sac_compat", "tune_notes"} - set(sys.stdlib_module_names)  # 加了 tune_notes
    check("只用标准库、numpy、scipy、soundfile 和本 skill 的模块", not extra, extra)


def test_edges():
    for sr in (44100, 48000):
        n = sr // 2
        t = np.arange(n) / sr
        cases = {
            "静音": np.zeros((n, 2)),
            "单声道": noise(n)[:, None],
            "100 个采样": np.stack([noise(100, 1), noise(100, 2)], 1),
            "1 个采样": np.full((1, 2), 0.5),
            "含直流": np.stack([noise(n, 3) + 0.3, noise(n, 4) - 0.2], 1),
            "纯直流": np.full((n, 2), 0.5),
            "满刻度": st(np.sign(np.sin(2 * np.pi * 997 * t))),
        }
        for case, x in cases.items():
            bad = []
            for name in fx.ADAPTERS:
                keep = x.copy()
                try:
                    y, _ = go(name, x, sr, {"bpm": 120.0}, **_args(name))
                    if not np.array_equal(x, keep):
                        bad.append(f"{name} 改了输入")
                    if case == "静音" and np.any(y != 0):
                        bad.append(f"{name} 静音进去有声音出来")
                    if case == "满刻度" and np.max(np.abs(y)) > 12.0:
                        bad.append(f"{name} 输出 {np.max(np.abs(y)):.1f}")
                except Exception as exc:  # 自测要把所有失败收齐再报
                    bad.append(f"{name}: {type(exc).__name__} {exc}")
            check(f"边界 {sr} Hz {case}：28 个都能跑、形状不变、数都有限", not bad, bad)


def test_ranges():
    """每个参数单独拉到最小、最大，每个选项都选一遍：都要能跑，输出有限，不发散。"""
    n = 12000
    x = np.stack([sung(seconds=1.0, segs=((0.1, 0.9),))[SR // 2 : SR // 2 + n], noise(n, 2, 0.05)], 1)
    bad, count = [], 0
    for name, ad in fx.ADAPTERS.items():
        for key, p in ad.params.items():
            if key in ("path", "seed"):
                continue
            values = p.choices or ((True, False) if isinstance(p.default, bool) else (p.lo, p.hi))
            for v in values:
                if v is None:
                    continue
                count += 1
                try:
                    y, _ = go(name, x, SR, {"bpm": 90.0}, **{**_args(name), key: v})
                    if np.max(np.abs(y)) > 30.0:
                        bad.append(f"{name}.{key}={v} 峰值 {np.max(np.abs(y)):.0f}")
                except Exception as exc:
                    bad.append(f"{name}.{key}={v}: {type(exc).__name__} {exc}")
    check(f"参数边界：{count} 种取法都能跑、不发散", not bad, bad)
    for fb in (-0.9, -0.5, 0.05, 0.3, 0.6, 0.77, 0.9):
        for stages in (2, 4, 6, 8, 12):
            for hz in (50.0, 900.0, 11999.9999, 12000.0, 20000.0):
                poles = np.concatenate([np.roots(r[3:]) for r in fx._phaser_sos(hz, stages, fb, SR)])
                if np.max(np.abs(poles)) >= 1.0:
                    bad.append((fb, stages, hz))
    check("移相：各种反馈、级数、频率下滤波器都稳定", not bad, bad)


def test_repeat():
    x = np.stack([sung(seconds=4.0), 0.7 * sung(seconds=4.0)], 1) + np.stack([noise(4 * SR, 5, 1e-3), noise(4 * SR, 6, 1e-3)], 1)
    bad = []
    for name in fx.ADAPTERS:
        p = {**_args(name), **({"semitones": 2.0} if name == "pitch_shift" else {})}
        if not np.array_equal(go(name, x, **p)[0], go(name, x, **p)[0]):
            bad.append(name)
    check("重复跑两次逐样本相同", not bad, bad)
    a, b = go("reverb", x, seed=1, mix=1.0)[0], go("reverb", x, seed=2, mix=1.0)[0]
    check("换种子结果不同", not np.array_equal(a, b))


def test_align():
    """宽带噪声过一遍，互相关的峰必须在 0：没有没补偿的延迟。延时类效果看干声，按默认 mix。

    移调把波形改了，跟原波形做互相关没有意义，另外用脉冲的能量重心和包络来量。
    """
    w = noise(2 * SR, 7)
    x = np.stack([w, w + noise(2 * SR, 8, 0.03)], 1)
    bad = []
    for name in fx.ADAPTERS:
        if name == "pitch_shift":
            continue
        y, _ = go(name, x, **_args(name))
        k = lag(x[:, 0], y[:, 0])
        if k != 0:
            bad.append((name, k))
    check("延迟都补偿了：互相关的峰在 0", not bad, bad)
    imp = np.zeros((2 * SR, 2))
    at = SR + 137
    imp[at] = 1.0
    off = []
    for s in (-4.0, 0.3, 4.0):
        e = go("pitch_shift", imp, semitones=s)[0][:, 0] ** 2
        off.append(float(np.sum(np.arange(len(e)) * e) / np.sum(e)) - at)
    check("移调 ±4 半音以内，单个脉冲的能量重心挪不到 1 ms", max(map(abs, off)) < 48, off)
    v = st(voice(np.full(3 * SR, 220.0)) * np.repeat(np.tile([1.0, 0.2], 15), SR // 10))
    y, _ = go("pitch_shift", v, semitones=3.0)
    ex = fx._smooth(v[:, 0] ** 2, 480)
    ey = fx._smooth(y[:, 0] ** 2, 480)
    k = lag(ex - ex.mean(), ey - ey.mean())
    check("移调后时间不挪：包络的互相关峰在 2 ms 以内", abs(k) <= 96, k)


# ------------------------------------------------------------------------------------- 公共工具
def test_tools():
    x = np.stack([noise(3 * SR, 1), noise(3 * SR, 2)], 1)
    s = fx._Stft(x, SR)
    e0 = pdb(s.apply(None) - x) - pdb(x)
    e1 = pdb(s.apply(np.ones((s.frames, s.n // 2 + 1), np.float32)) - x) - pdb(x)
    check("STFT 不处理时的重建误差 < −280 dB", max(e0, e1) < -280, (e0, e1))
    n = np.arange(4000)
    for fr, lim in ((0.1, -90), (0.4, -90)):
        r = fx._Reader(np.cos(2 * np.pi * fr * n))
        r.prepare(100, 3900)
        p = np.linspace(150, 3800, 9973)
        e = pdb(r.read(p) - np.cos(2 * np.pi * fr * p))
        check(f"分数延时插值：{fr} 倍采样率处误差 < {lim} dB", e < lim, e)
    h = np.random.default_rng(0).standard_normal((3000, 2, 2))
    a = fx._fft_conv(x[:20000], h)
    b = np.stack([sum(np.convolve(x[:20000, i], h[:, i, o]) for i in (0, 1)) for o in (0, 1)], 1)
    check("分块 FFT 卷积和直接卷积一致", np.max(np.abs(a - b)) < 1e-10, np.max(np.abs(a - b)))


# ------------------------------------------------------------------------------------- space
def test_reverb():
    for sr in (44100, 48000):
        for kind in ("plate", "room", "hall", "chamber", "spring"):
            errs = [fx.rt60_from_ir(fx.synth_ir(sr, kind, d), sr) / d - 1 for d in (0.4, 1.8, 5.0)]
            check(f"混响 {kind} {sr} Hz：RT60 和 decay_s 差 10% 以内", max(map(abs, errs)) < 0.10, np.round(errs, 3))
    r8 = fx.rt60_from_ir(fx.synth_ir(SR, "plate", 2.0, hf_damp=0.8), SR, 8000)
    r0 = fx.rt60_from_ir(fx.synth_ir(SR, "plate", 2.0, hf_damp=0.0), SR, 8000)
    check("混响 hf_damp 越大高频衰减越快", r8 < 0.4 * r0 and abs(r0 / 2.0 - 1) < 0.1, (r8, r0))
    imp = np.zeros((SR, 2))
    imp[1000] = 1.0
    for kind in ("plate", "room", "hall", "chamber"):
        y, _ = go("reverb", imp, kind=kind, predelay_ms=50.0, mix=1.0)
        first = int(np.argmax(np.any(np.abs(y) > 1e-12, axis=1)))
        check(f"混响 {kind}：mix=1 没有干声，湿声不早于预延时", 1000 + 2400 <= first <= 1000 + 2400 + 2400, first)
    y, _ = go("reverb", imp, mix=0.25)
    check("混响 mix：干声乘 1−mix", abs(y[1000, 0] - 0.75) < 1e-9, y[1000])
    x = st(pink(6 * SR))
    y0, i0 = go("reverb", x, mix=0.0)
    check("混响 mix=0 等于输入", np.array_equal(y0, x))
    y1, i1 = go("reverb", x, mix=1.0, width=0.0)
    check("混响 width=0 左右相同", np.max(np.abs(y1[:, 0] - y1[:, 1])) < 1e-12)
    y2, i2 = go("reverb", x, mix=1.0)
    c = np.corrcoef(y2.T)[0, 1]
    check("混响 width=1 左右相关性低于 0.2，折单声道约 −3 dB", abs(c) < 0.2 and abs(i2["wet_mono_fold_db"] + 3) < 0.6, (c, i2))
    lv = [go("reverb", x, kind=k, mix=1.0)[1]["wet_level_db"] for k in ("plate", "room", "hall", "chamber", "spring")]
    check("混响各类型的湿声电平一致（粉噪声，差 0.5 dB 以内）", max(lv) - min(lv) < 0.5, lv)
    e_on = np.sum(fx.synth_ir(SR, "room", 1.0, early_level=6.0)[: SR // 20] ** 2)
    e_off = np.sum(fx.synth_ir(SR, "room", 1.0, early_level=-60.0)[: SR // 20] ** 2)
    check("混响 early_level 改得动前 50 ms 的能量", e_on > 1.5 * e_off, (e_on, e_off))


def test_ir_reverb(tmp: Path):
    import soundfile as sf

    d = np.zeros((4800, 2))
    d[240] = 1.0
    sf.write(tmp / "delta.wav", d, SR, subtype="FLOAT")
    x = np.stack([noise(SR, 1), noise(SR, 2)], 1)
    y, i = go("ir_reverb", x, path=str(tmp / "delta.wav"), mix=1.0, normalize=False)
    check("冲激响应是单个脉冲、切掉空白后输出等于输入", np.max(np.abs(y - x)) < 1e-9 and i["onset_trimmed_ms"] == 5.0, i)
    y, _ = go("ir_reverb", x, path=str(tmp / "delta.wav"), mix=1.0, normalize=False, trim_onset=False, predelay_ms=10.0)
    check("不切空白、加预延时：晚 240 + 480 个样本", np.max(np.abs(y[720:] - x[:-720])) < 1e-9)
    check("采样率不同就报错，不重采样", raises(lambda: go("ir_reverb", noise(44100)[:, None], 44100, path=str(tmp / "delta.wav")), "不重采样"))
    check("没给路径、文件不在都报错", raises(lambda: go("ir_reverb", x), "path") and raises(lambda: go("ir_reverb", x, path="no-such.wav"), "找不到"))
    quad = np.zeros((10, 4))
    quad[0] = (1, 0, 0, 0)  # 只有左入左出
    quad[3, 2] = 0.5  # 右入左出
    sf.write(tmp / "quad.wav", quad, SR, subtype="FLOAT")
    y, _ = go("ir_reverb", x, path=str(tmp / "quad.wav"), mix=1.0, normalize=False)
    want = x[:, 0].copy()
    want[3:] += 0.5 * x[:-3, 1]
    check("四声道冲激响应的走线", np.max(np.abs(y[:, 0] - want)) < 1e-7 and np.max(np.abs(y[:, 1])) < 1e-9)
    sf.write(tmp / "zero.wav", np.zeros((100, 2)), SR)
    check("全静音的冲激响应报错", raises(lambda: go("ir_reverb", x, path=str(tmp / "zero.wav")), "静音"))


def test_delay():
    imp = np.zeros((2 * SR, 2))
    imp[100] = 1.0
    y, i = go("delay", imp, time_ms=123.4, feedback=0.5, lf_cut_hz=0, hf_cut_hz=0, mix=1.0)
    at = np.flatnonzero(np.abs(y[:, 0]) > 1e-9)[:4] - 100
    d = round(123.4 * SR / 1000)
    check("延迟：回声位置精确到采样，每次减半", list(at) == [d, 2 * d, 3 * d, 4 * d] and np.allclose(y[at + 100, 0], [1, .5, .25, .125]), at)
    for sr in (44100, 48000):
        imp2 = np.zeros((3 * sr, 2))
        imp2[0] = 1.0
        y, i = go("delay", imp2, sr, {"bpm": 96.0}, note="1/8d", lf_cut_hz=0, hf_cut_hz=0, mix=1.0)
        check(f"延迟按速度：96 BPM 的附点八分 = 468.75 ms，{sr} Hz", int(np.argmax(np.abs(y[:, 0]))) == round(0.46875 * sr), i["delay_samples"])
    check("要按音符却没有 bpm 就报错", raises(lambda: go("delay", imp, note="1/4"), "bpm"))
    y, _ = go("delay", imp, time_ms=200, ping_pong=True, feedback=0.5, lf_cut_hz=0, hf_cut_hz=0, mix=1.0)
    l, r = np.flatnonzero(np.abs(y[:, 0]) > 1e-9)[:2] - 100, np.flatnonzero(np.abs(y[:, 1]) > 1e-9)[:2] - 100
    check("乒乓：左 1、3 次，右 2、4 次", list(l) == [9600, 28800] and list(r) == [19200, 38400], (l, r))
    y, _ = go("delay", imp, time_ms=200, spread_ms=-10, lf_cut_hz=0, hf_cut_hz=0, mix=1.0)
    check("spread_ms 只挪右声道", np.argmax(np.abs(y[:, 0])) == 9700 and np.argmax(np.abs(y[:, 1])) == 9220)
    v = noise(4000, 3)
    sos = fx._band_sos(250.0, 5000.0, SR)
    fast = fx._echo(v[:, None], (240, 240), 0.6, sos)[:, 0]
    line, ref, zi = np.zeros(4000), np.zeros(4000), np.zeros((sos.shape[0], 2))
    for n in range(4000):  # 自测里的逐样本参考实现
        o, zi = signal.sosfilt(sos, [line[n - 240] if n >= 240 else 0.0], zi=zi)
        ref[n] = o[0]
        line[n] = v[n] + 0.6 * o[0]
    check("带滤波反馈的分块计算和逐样本递归一致", np.max(np.abs(fast - ref)) < 1e-12, np.max(np.abs(fast - ref)))
    burst = np.zeros(3 * SR)
    burst[: SR] = noise(SR, 4)
    a, _ = go("delay", st(burst), feedback=0.6, mix=1.0)
    b, i = go("delay", st(burst), feedback=0.6, mix=1.0, duck_db=12.0)
    q, z = slice(SR // 2, SR), slice(int(2.5 * SR), 3 * SR)
    check("闪避：干声在时压 12 dB，干声停后 1.5 s 回到 0.1 dB 以内", abs(db(b[q]) - db(a[q]) + 12) < 0.5 and abs(db(b[z]) - db(a[z])) < 0.1,
          (db(b[q]) - db(a[q]), db(b[z]) - db(a[z])))
    y, _ = go("slapback", imp, time_ms=110, lf_cut_hz=0, hf_cut_hz=0, mix=1.0)
    check("slapback 只有一次、位置精确", list(np.flatnonzero(np.abs(y[:, 0]) > 1e-9)) == [100 + 5280])
    y, i = go("tape_echo", imp, time_ms=300, feedback=0.5, lf_cut_hz=0, mix=1.0)
    k = int(np.argmax(np.abs(y[:, 0])))
    check("磁带回声：第一次回声在标称位置加减抖动范围内", abs(k - 100 - 14400) <= i["wobble_max_ms"] * 48 + 8, (k, i["wobble_max_ms"]))
    t = np.arange(4 * SR) / SR
    y, _ = go("tape_echo", st(0.3 * np.sin(2 * np.pi * 1000 * t)), feedback=0.0, drive_db=0.0, wow_cents=10.0, flutter_cents=0.0, lf_cut_hz=0, mix=1.0)
    c = cents(inst_hz(y[:, 0])[SR:-SR // 4], 1000.0)
    check("磁带抖动：wow 10 音分时音高偏差峰值 5–11 音分", 5.0 < np.max(np.abs(c)) < 11.0, np.max(np.abs(c)))
    y, _ = go("tape_echo", st(0.9 * np.sin(2 * np.pi * 500 * t)), feedback=0.9, drive_db=12.0, mix=1.0)
    check("磁带回声反馈 0.9、推 12 dB 也不发散", np.max(np.abs(y)) < 0.3, np.max(np.abs(y)))


# ------------------------------------------------------------------------------------- mod
def test_mod():
    t = np.arange(5 * SR) / SR
    s = 0.3 * np.sin(2 * np.pi * 1000 * t)
    y, i = go("chorus", st(s), voices=1, mix=1.0, lf_cut_hz=0)
    c = np.max(cents(inst_hz(y[:, 0])[SR:-SR], 1000.0))
    check("合唱：量到的失谐和 info 报的一致（差 0.3 音分以内）", abs(c - i["peak_detune_cents"]) < 0.3, (c, i))
    w = st(pink(4 * SR, seed=2, level=0.1))
    y, i = go("chorus", w)
    fold = db(y.mean(axis=1)) - db(np.sqrt(np.mean(y**2, axis=1)))
    check("合唱：info 里的单声道折叠损失和自己量的一致", abs(fold - i["mono_fold_after_db"]) < 0.05 and i["mono_fold_before_db"] == 0.0, (fold, i))
    d = 48
    b, a = np.zeros(d + 1), np.zeros(d + 1)
    b[d], a[0], a[d] = 1.0, 1.0, -0.5
    lo = signal.sosfilt(signal.butter(6, 15000, fs=SR, output="sos"), noise(2 * SR, 3))
    y, _ = go("flanger", st(lo), depth_ms=0.0, delay_ms=1.0, feedback=0.5, mix=0.5)
    e = db(y[4000:-4000, 0] - 0.5 * (lo + signal.lfilter(b, a, lo))[4000:-4000]) - db(lo)
    check("镶边：不扫动时等于带反馈的梳状滤波（误差 < −45 dB）", e < -45, e)
    f, h = signal.sosfreqz(fx._phaser_sos(900.0, 4, 0.5, SR), 4096, fs=SR)
    tt = math.tan(math.pi * 900 / SR)
    a1 = (tt - 1) / (tt + 1)
    ap = ((a1 + np.exp(-2j * np.pi * f / SR)) / (1 + a1 * np.exp(-2j * np.pi * f / SR))) ** 4
    check("移相：滤波器和四级全通加反馈的公式一致", np.max(np.abs(h - ap / (1 - 0.5 * ap))) < 1e-9)
    y, i = go("tremolo", st(s), rate_hz=5.0, depth=0.4)
    e = np.abs(signal.hilbert(y[:, 0]))[SR:-SR] / 0.3
    check("颤音：增益在 1 和 0.6 之间", abs(e.max() - 1) < 1e-3 and abs(e.min() - 0.6) < 1e-3, (e.max(), e.min()))
    y, i = go("tremolo", st(s), ctx={"bpm": 120.0}, note="1/8")
    check("颤音按速度：120 BPM 的八分音符 = 4 Hz", abs(i["rate_hz"] - 4.0) < 1e-6, i)
    y, _ = go("auto_pan", st(s), depth=1.0)
    check("自动声像：两边功率和不变", np.max(np.abs(np.sum(y**2, axis=1) - 2 * s**2)) < 1e-12)
    y, i = go("doubler", st(s), detune_cents=9.0, wet_only=True, level_db=0.0, lf_cut_hz=0, hf_cut_hz=0)
    cl, cr = (float(np.median(cents(inst_hz(y[:, c])[SR:-SR], 1000.0))) for c in (0, 1))
    check("叠声：左 +9、右 −9 音分（差 0.1 以内）", abs(cl - 9) < 0.1 and abs(cr + 9) < 0.1, (cl, cr))
    v = st(voice(np.full(4 * SR, 200.0)))
    y, i = go("doubler", v)
    fold = db(y.mean(axis=1)) - db(v.mean(axis=1))
    check("叠声：info 报的单声道电平变化对得上，默认设置在 1 dB 以内", abs(fold - i["mono_level_change_db"]) < 0.02 and abs(fold) < 1.0, (fold, i))


# ------------------------------------------------------------------------------------- stereo
def test_stereo():
    a, b = noise(3 * SR, 1), noise(3 * SR, 2)
    x = np.stack([a + 0.4 * b, 0.6 * a - 0.5 * b], 1)
    total = x.sum(axis=1)
    for name, p in (("ms_width", {"width": 1.8}), ("mono_below", {}), ("stereoize", {}), ("stereoize", {"method": "decorrelate"}),
                    ("mid_side_gain", {"side_db": -9.0})):
        y, _ = go(name, x, **p)
        check(f"{name} {p or ''}：左右相加等于原来的和", np.max(np.abs(y.sum(axis=1) - total)) < 1e-12, np.max(np.abs(y.sum(axis=1) - total)))
    y, _ = go("ms_width", x, width=0.0)
    check("ms_width 0 = 单声道", np.array_equal(y[:, 0], y[:, 1]))
    check("ms_width 1 = 不变", np.max(np.abs(go("ms_width", x)[0] - x)) < 1e-15)
    y, _ = go("mid_side_gain", x, mid_db=-60.0)
    check("mid_side_gain：中间 −60 = 只剩侧声道", np.max(np.abs(y.sum(axis=1))) < 1e-12 and db(y) > -40)
    lp = signal.butter(8, 60, fs=SR, output="sos")
    y, i = go("mono_below", x, freq_hz=150.0)
    c0, c1 = (np.corrcoef(signal.sosfiltfilt(lp, z, axis=0)[SR // 2 : -SR // 2].T)[0, 1] for z in (x, y))
    hp = [db(z[:, 0] - z[:, 1]) for z in (signal.sosfiltfilt(signal.butter(8, 600, "highpass", fs=SR, output="sos"), q, axis=0) for q in (x, y))]
    check("mono_below：60 Hz 以下相关性到 0.99 以上，600 Hz 以上的侧声道不变", c0 < 0.9 and c1 > 0.99 and abs(hp[0] - hp[1]) < 0.05, (c0, c1, hp))
    y, _ = go("ms_eq", x, mid_peak_hz=3000.0, mid_peak_db=4.0, side_high_hz=6000.0, side_high_db=-6.0)
    gm, gs = band_gain(y.sum(axis=1), total, SR, 3000), band_gain(y[:, 0] - y[:, 1], x[:, 0] - x[:, 1], SR, 16000)
    check("ms_eq：中间 3 kHz +4 dB、侧 16 kHz −6 dB（差 0.15 dB 以内）", abs(gm - 4) < 0.15 and abs(gs + 6) < 0.15, (gm, gs))
    check("ms_eq 全 0 = 不变", np.max(np.abs(go("ms_eq", x)[0] - x)) < 1e-14)
    w = st(a)
    y, i = go("haas", w, delay_ms=10.0)
    notch = band_gain(y.sum(axis=1), w.sum(axis=1), SR, 50 * 21)
    check("haas：晚 480 个样本，单声道第一个谷报 50 Hz 并有警告", np.array_equal(y[480:, 1], a[:-480]) and i["mono_first_notch_hz"] == 50.0 and i.get("warning"), i)
    check("haas：实测单声道在谷上掉 10 dB 以上", notch < -10, notch)
    y, i = go("stereoize", w)
    check("stereoize：单声道内容铺开后侧声道不为空，200 Hz 以下仍在中间", i["side_mid_after_db"] > -15
          and db(signal.sosfiltfilt(signal.butter(6, 100, fs=SR, output="sos"), y[:, 0] - y[:, 1])) < db(signal.sosfiltfilt(signal.butter(6, 100, fs=SR, output="sos"), a)) - 20, i)


# ------------------------------------------------------------------------------------- spectral
def test_spectral():
    n = 8 * SR
    t = np.arange(n) / SR
    p = pink(n)
    ring = np.where((t > 3) & (t < 5), 0.02 * np.sin(2 * np.pi * 7300 * t), 0.0)
    x = st(p + ring)
    y, i = go("resonance_suppressor", x)
    bp = signal.butter(4, [7250, 7350], "bandpass", fs=SR, output="sos")
    q = slice(int(3.3 * SR), int(4.8 * SR))
    drop = db(signal.sosfiltfilt(bp, y[:, 0])[q]) - db(signal.sosfiltfilt(bp, x[:, 0])[q])
    away = db((y - x)[: int(2.7 * SR)]) - db(x)
    check("共振抑制：7300 Hz 那条压 4–6.5 dB，没有共振的时段改动 < −55 dB", -6.5 < drop < -4 and away < -55, (drop, away))
    y, i = go("resonance_suppressor", st(p))
    check("共振抑制：粉噪声上几乎不动（最多压 1.5 dB）", i.get("max_gr_db", 0.0) < 1.5, i)

    hump = p + 3.0 * signal.sosfilt(signal.butter(2, [8000, 12000], "bandpass", fs=SR, output="sos"), p)  # 齿音那样的宽包，约 +12 dB
    y, i = go("resonance_suppressor", st(hump))
    band = signal.butter(4, [9000, 11000], "bandpass", fs=SR, output="sos")
    moved = db(signal.sosfiltfilt(band, y[:, 0])) - db(signal.sosfiltfilt(band, hump))
    check("共振抑制：4 kHz 宽的包不算窄共振，那一段电平变化 0.2 dB 以内", abs(moved) < 0.2, (moved, i))

    v = sung()
    hiss = np.stack([noise(len(v), 5, 1e-3), noise(len(v), 6, 1e-3)], 1)
    y, i = go("denoise", st(v) + hiss, reduction_db=10.0)
    gap, on = slice(int(2.75 * SR), int(3.0 * SR)), slice(int(3.5 * SR), int(5.0 * SR))
    drop = db(y[gap]) - db(hiss[gap])
    err = db((y - st(v))[on]) - db(st(v)[on])
    check("降噪：空白处降 10 dB（差 0.7 以内），唱的地方误差 < −45 dB", abs(drop + 10) < 0.7 and err < -45, (drop, err))
    y, i = go("denoise", st(p))
    check("降噪：估不出底噪就原样返回", np.array_equal(y, st(p)) and i["applied"] is False and i.get("note"), i)

    clean = st(v)
    bad = clean.copy()
    pos = [int(k * SR) for k in (1.0, 1.7, 3.9, 6.5)]
    for k, s in enumerate(pos):
        bad[s : s + 1 + 4 * k, 0] += 0.3 * (-1) ** k
    y, i = go("declick", bad)
    near = np.zeros(len(v), bool)
    for s in pos:
        near[s - 100 : s + 200] = True
    check("去咔哒：4 处都修好，残差 < −80 dB", i["repaired"] == 4 and pdb((y - clean)[near]) < -80, (i, pdb((y - clean)[near])))
    check("去咔哒：别处逐样本不变，右声道不碰", np.array_equal(y[~near], bad[~near]) and np.array_equal(y[:, 1], bad[:, 1]))
    drum = np.zeros(4 * SR)
    for k in range(8):
        e = np.arange(SR // 5) / SR
        drum[k * SR // 2 : k * SR // 2 + SR // 5] += 0.7 * np.sin(2 * np.pi * (60 * e + 6 * (1 - np.exp(-40 * e)))) * np.exp(-18 * e) + (
            0.4 * np.random.default_rng(k).standard_normal(SR // 5) * np.exp(-60 * e) if k % 2 else 0.0)
    for nm, z in (("人声", clean), ("鼓", st(drum)), ("粉噪声", st(p))):
        y, i = go("declick", z)
        check(f"去咔哒：干净的{nm}原样返回", np.array_equal(y, z) and i["repaired"] == 0, i)

    long = np.tile(v, 3)
    tl = np.arange(len(long)) / SR
    for hz in (50.0, 60.0):
        hum = sum(10 ** (-(45 + 5 * k) / 20) * np.sin(2 * np.pi * hz * (k + 1) * tl + k) for k in range(4))
        y, i = go("dehum", st(long + hum))
        e = db(y[SR:-SR, 0] - long[SR:-SR])
        check(f"去嗡声：认出 {hz:.0f} Hz，残余比嗡声低 10 dB 以上", i["applied"] and i["base_hz"] == hz and e < db(hum) - 10, (i, e, db(hum)))
    y, i = go("dehum", st(long))
    check("去嗡声：没有嗡声就原样返回", np.array_equal(y, st(long)) and i["applied"] is False, i)
    for hz in (49.0, 61.74):
        z = st(0.3 * np.sin(2 * np.pi * hz * tl) + 0.1 * np.sin(4 * np.pi * hz * tl))
        y, i = go("dehum", z)
        check(f"去嗡声：{hz} Hz 的贝斯长音不当嗡声", np.array_equal(y, z), i)

    for sr in (44100, 48000):
        s = sung(sr)
        pop = np.zeros(len(s))
        L = int(0.09 * sr)
        ev = [0.6, 3.3]
        for a in ev:
            k = int(a * sr)
            pop[k : k + L] += 0.45 * np.sin(2 * np.pi * 45 * np.arange(L) / sr) * np.hanning(L)
        x = st(s + pop)
        y, i = go("deplosive", x, sr)
        lp = signal.butter(4, 120, fs=sr, output="sos")
        dr = [db(signal.sosfiltfilt(lp, y[:, 0])[int(a * sr) :][:L]) - db(signal.sosfiltfilt(lp, x[:, 0])[int(a * sr) :][:L]) for a in ev]
        q = slice(int(6.1 * sr), int(7.9 * sr))
        check(f"去喷麦 {sr} Hz：两处低频各降 5 dB 以上，别处不变", i["events"] == 2 and max(dr) < -5 and np.array_equal(y[q], x[q]), (i, dr))
        y, i = go("deplosive", st(s), sr)
        check(f"去喷麦 {sr} Hz：没有喷麦就原样返回", np.array_equal(y, st(s)) and i["events"] == 0, i)

        br = signal.sosfilt(signal.butter(2, [700, 7000], "bandpass", fs=sr, output="sos"), noise(len(s), 9, 1.0))
        g = np.zeros(len(s))
        segs = [(2.7, 3.1), (5.4, 5.85)]
        for a, b in segs:
            g[int(a * sr) : int(b * sr)] = 1.0
        w = np.hanning(int(0.04 * sr) | 1)
        x = st(s + 0.012 * br / br.std() * np.convolve(g, w / w.sum(), "same"))
        y, i = go("breath_control", x, sr, reduction_db=6.0)
        dr = [db(y[int((a + 0.05) * sr) : int((b - 0.05) * sr)]) - db(x[int((a + 0.05) * sr) : int((b - 0.05) * sr)]) for a, b in segs]
        q = slice(int(3.3 * sr), int(5.1 * sr))
        check(f"气口 {sr} Hz：两处各降 6.0 dB，唱的地方不变", i["breaths"] == 2 and np.allclose(dr, -6, atol=0.05) and np.array_equal(y[q], x[q]), (i, dr))

        f = pink(6 * sr, sr, 3)
        y, i = go("hf_extend", st(f), sr)
        check(f"高频补 {sr} Hz：全频素材原样返回并写明原因", np.array_equal(y, st(f)) and i["applied"] is False and i.get("note"), i)
        cut = np.convolve(f, signal.firwin(801, 11000, fs=sr), "same")
        y, i = go("hf_extend", st(cut), sr)
        bp = signal.butter(6, [12000, 15000], "bandpass", fs=sr, output="sos")
        miss = db(signal.sosfiltfilt(bp, y[:, 0])) - db(signal.sosfiltfilt(bp, f))
        lo = signal.butter(8, 9000, fs=sr, output="sos")
        same = db(signal.sosfiltfilt(lo, y[:, 0] - cut)) - db(cut)
        check(f"高频补 {sr} Hz：11 kHz 截断测准到 300 Hz，补回后比原来低 3 dB 左右，9 kHz 以下不变",
              abs(i["cutoff_hz"] - 11000) < 300 and -5 < miss < -1 and same < -60, (i, miss, same))

    dry = st(v)
    room, _ = go("reverb", dry, kind="room", decay_s=1.0, predelay_ms=0.0, mix=1.0)
    wet = dry + 0.7 * room
    y, i = go("dereverb_light", wet, rt60_s=1.0, amount=1.0)
    tail = slice(int(5.32 * SR), int(5.7 * SR))
    check("去混响：尾巴降 4 dB 以上，唱的地方降不到 1 dB", db(y[tail]) - db(wet[tail]) < -4 and db(y[on]) - db(wet[on]) > -1,
          (db(y[tail]) - db(wet[tail]), db(y[on]) - db(wet[on])))
    y, i = go("dereverb_light", dry)
    e = db((y - dry)[on]) - db(dry[on])
    check("去混响：干声的长音改动 < −25 dB", e < -25, e)


# ------------------------------------------------------------------------------------- pitch
def test_pitch():
    for sr in (44100, 48000):
        t = np.arange(4 * sr) / sr
        worst = []
        for f0 in (90.0, 220.0, 440.0, 900.0):
            f = f0 * 2 ** (0.4 * np.sin(2 * np.pi * 5.5 * t) / 12)
            ts, g, c = fx.track_f0(voice(f, sr), sr)
            m = (ts > 0.1) & (ts < 3.9)
            ok = m & np.isfinite(g)
            worst.append((ok.sum() / m.sum(), float(np.max(np.abs(cents(g[ok], np.interp(ts[ok], t, f)))))))
        check(f"测基频 {sr} Hz：90–900 Hz 全部测到，最大误差 10 音分以内", all(a > 0.99 and b < 10 for a, b in worst), worst)
        ts, g, c = fx.track_f0(noise(2 * sr, 1), sr)
        check(f"测基频 {sr} Hz：白噪声没有可信的基频", np.mean(np.isfinite(g) & (c > 0.75)) < 0.01, np.mean(np.isfinite(g)))

        f = 220.0 * 2 ** (-30 / 1200) * 2 ** (0.4 * np.sin(2 * np.pi * 5.5 * t) / 12)
        v = voice(f, sr)
        x = np.stack([v, 0.8 * v], 1)
        y, i = go("pitch_correct", x, sr, key="A", scale="minor")
        ts, g, _ = fx.track_f0(y, sr)
        c = cents(g[(ts > 1) & (ts < 3.5)], 220.0)
        depth = math.sqrt(2) * float(np.std(c))
        check(f"修音 {sr} Hz：偏 −30 音分的长音修到 5 音分以内", abs(np.median(c)) < 5, np.median(c))
        check(f"修音 {sr} Hz：40 音分的颤音留住 90% 以上", 36 < depth < 42, depth)
        mid = slice(sr, 3 * sr)
        check(f"修音 {sr} Hz：左右比例不变", np.max(np.abs(y[mid, 1] - 0.8 * y[mid, 0])) < 1e-9)
        y, _ = go("pitch_correct", x, sr, key="A", scale="minor", speed_ms=0.0, keep_vibrato=0.0, keep_slides=0.0)
        ts, g, _ = fx.track_f0(y, sr)
        c = cents(g[(ts > 1) & (ts < 3.5)], 220.0)
        check(f"修音 {sr} Hz：颤音不留时剩不到 4 音分", math.sqrt(2) * np.std(c) < 4 and abs(np.median(c)) < 5, (np.median(c), math.sqrt(2) * np.std(c)))
    # 一串 160 ms 的短音符，各自偏 ±20–40 音分，音头从低 2 个半音处滑上来（单边的滑动，慢变化会把中段推偏）
    n1 = int(0.16 * SR)
    u = np.arange(n1) / n1
    notes = [(57, -30), (60, 35), (64, -25), (60, 40), (57, 20), (62, -35), (64, 30), (57, -40)]
    curve = np.concatenate([m + c / 100.0 - 2.0 * np.exp(-u * 9) for m, c in notes])
    line = st(voice(440.0 * 2 ** ((curve - 69) / 12)))

    def note_error(z):
        ts, g, _ = fx.track_f0(z, SR)
        k = [(ts > (j + 0.3) * 0.16) & (ts < (j + 0.7) * 0.16) for j in range(len(notes))]
        return [abs(float(np.nanmedian(cents(g[q], 440.0 * 2 ** ((m - 69) / 12))))) for q, (m, _) in zip(k, notes)]

    before = note_error(line)
    for slides in (0.0, 0.5, 1.0):
        after = note_error(go("pitch_correct", line, key="A", scale="minor", speed_ms=0.0, keep_slides=slides)[0])
        check(f"修音：160 ms 的短音符带滑动，keep_slides={slides}，平均偏差从 20 音分以上降到 3 以内",
              np.mean(before) > 20 and np.mean(after) < 3, (np.round(before, 1), np.round(after, 1)))
    x = st(voice(np.full(3 * SR, 220.0)))
    y, i = go("pitch_correct", x)
    check("修音：本来就准的音原样返回", np.array_equal(y, x) and i["applied"] is False, i)
    w = st(noise(2 * SR, 2))
    check("修音：没有可信基频（噪声）原样返回", np.array_equal(go("pitch_correct", w)[0], w))
    off = st(voice(np.full(3 * SR, 220.0 * 2 ** (45 / 1200))))
    y, i = go("pitch_correct", off, max_shift_cents=20.0)
    check("修音：偏差超过上限的音不修，只报告", np.array_equal(y, off) and i["notes"] == 1, i)
    mix = np.concatenate([noise(SR, 3, 0.05), voice(np.full(2 * SR, 220 * 2 ** (-30 / 1200))), noise(SR, 4, 0.05)])
    y, i = go("pitch_correct", st(mix))
    check("修音：清音段逐样本不变，浊音段修了", np.array_equal(y[: int(0.95 * SR), 0], mix[: int(0.95 * SR)])
          and np.array_equal(y[int(3.05 * SR) :, 0], mix[int(3.05 * SR) :]) and i["applied"], i)
    y, i = go("pitch_correct", off, strength=0.5, keep_slides=1.0)
    g = fx.track_f0(y, SR)[1]
    check("修音 strength=0.5：45 音分修掉一半", abs(np.nanmedian(cents(g, 220.0)) - 22.5) < 2, np.nanmedian(cents(g, 220.0)))

    for method in ("vocoder", "psola"):
        for s in (-3.0, 0.5, 4.0):
            y, i = go("pitch_shift", x, semitones=s, method=method)
            ts, g, _ = fx.track_f0(y, SR)
            c = cents(g[(ts > 0.3) & (ts < 2.7)], 220.0 * 2 ** (s / 12))
            check(f"移调 {method} {s:+.1f} 半音：基频误差 1 音分以内，时长不变", np.max(np.abs(c)) < 1 and y.shape == x.shape, np.max(np.abs(c)))
    tt = np.arange(3 * SR) / SR
    y, _ = go("pitch_shift", st(0.3 * np.sin(2 * np.pi * 440 * tt)), semitones=2.0)
    pw = np.abs(np.fft.rfft(y[SR // 2 : SR // 2 + 2 * SR, 0] * np.blackman(2 * SR))) ** 2
    k = int(round(440 * 2 ** (2 / 12) * 2))
    side = 10 * math.log10((pw.sum() - pw[k - 6 : k + 7].sum()) / pw.sum())
    check("移调 vocoder：单音移完杂音 < −50 dB", side < -50, side)
    poly = formant_poly(SR)
    ks = np.arange(1, 16)

    def envelope(z, f0):
        sp = np.abs(np.fft.rfft(z[SR // 2 : SR // 2 + 2 * SR] * np.blackman(2 * SR)))
        return np.array([20 * np.log10(sp[int(round(k * f0 * 2)) - 3 : int(round(k * f0 * 2)) + 4].max()) for k in ks])

    f1 = 220 * 2 ** (3 / 12)
    e = {}
    for method in ("vocoder", "psola"):
        got = envelope(go("pitch_shift", x, semitones=3.0, method=method)[0][:, 0], f1) + 20 * np.log10(ks)
        d = got - 20 * np.log10(np.abs(signal.freqz([1.0], poly, ks * f1, fs=SR)[1]))
        e[method] = float(np.std(d))
    check("移调 psola 保共振峰：谐波包络误差 < 3 dB，而且比 vocoder 小一半以上", e["psola"] < 3 and e["psola"] < 0.5 * e["vocoder"], e)
    y, i = go("formant_shift", x, semitones=2.0)
    g = fx.track_f0(y, SR)[1]
    d = envelope(y[:, 0], 220.0) + 20 * np.log10(ks)
    right = np.std(d - 20 * np.log10(np.abs(signal.freqz([1.0], formant_poly(SR, 2 ** (2 / 12)), ks * 220.0, fs=SR)[1])))
    stay = np.std(d - 20 * np.log10(np.abs(signal.freqz([1.0], poly, ks * 220.0, fs=SR)[1])))
    check("移共振峰：基频不动（0.5 音分以内），包络跟着移", abs(np.nanmedian(cents(g, 220.0))) < 0.5 and right < 3 and right < stay, (right, stay))


def main(argv=None) -> int:
    global IR_FILE
    common.utf8_stdio()
    t0 = time.time()
    import soundfile as sf

    with tempfile.TemporaryDirectory(prefix="fx_space_") as d:
        tmp = Path(d)
        IR_FILE = str(tmp / "ir_44100.wav")
        paths = {}
        for sr in (44100, 48000):
            paths[sr] = str(tmp / f"ir_{sr}.wav")
            sf.write(paths[sr], fx.synth_ir(sr, "room", 0.5).sum(axis=1), sr, subtype="FLOAT")
        run = fx_base.run

        def run_with_ir(adapter, x, sr, params=None, ctx=None):  # 边界测试里两种采样率各用自己的冲激响应
            params = dict(params or {})
            if params.get("path") == IR_FILE:
                params["path"] = paths[sr]
            return run(adapter, x, sr, params, ctx)

        fx_base.run = run_with_ir
        try:
            for func in (test_registry, test_edges, test_ranges, test_repeat, test_align, test_tools, test_reverb, lambda: test_ir_reverb(tmp),
                         test_delay, test_mod, test_stereo, test_spectral, test_pitch):
                func()
        finally:
            fx_base.run = run
    ok = sum(r[1] for r in RESULTS)
    print(f"用时 {time.time() - t0:.0f} 秒")
    print(f"空间与修复自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
