"""instrument_upgrade.py 和 sampler_render.py 的自测：合成信号，断言都是能量出来的数。不联网、不碰真实项目。

用法    python selftest_upgrade_instr.py
退出码  0 全部通过；1 有失败。本机没有 sfizz、FluidSynth、音色库、ffmpeg 时对应的几条记 [SKIP]，不算失败。
末行“伴奏升级自测: N/M 通过”。
"""
from __future__ import annotations

import ast
import contextlib
import io
import json
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import instrument_upgrade as iu  # noqa: E402
import sampler_render as sr_  # noqa: E402

SR = 48000
RESULTS: list[tuple[str, bool, str]] = []
SKIPPED: list[str] = []


def expect(name: str, ok, detail="") -> None:
    RESULTS.append((name, bool(ok), str(detail)))


def near(name: str, got, want: float, tol: float, unit: str = "") -> None:
    ok = got is not None and math.isfinite(float(got)) and abs(float(got) - want) <= tol
    expect(name, ok, f"量到 {got}{unit}，应为 {want:g} ±{tol:g}{unit}")


def skip(name: str, why: str) -> None:
    SKIPPED.append(f"{name}（{why}）")


def raises(name: str, err, fn) -> None:
    try:
        fn()
    except err as e:
        expect(name, True, str(e))
    except Exception as e:  # noqa: BLE001
        expect(name, False, f"抛的是 {type(e).__name__}: {e}")
    else:
        expect(name, False, "没有报错")


def stereo(m) -> np.ndarray:
    return np.repeat(np.asarray(m, dtype=np.float64)[:, None], 2, axis=1)


def bass_note(f, dur: float, fund_db: float = 0.0, amp: float = 0.2) -> np.ndarray:
    """一个贝斯音：基频加 2–6 次谐波。f 可以是数，也可以是逐样本的频率（滑音）。"""
    n = int(dur * SR)
    f = np.full(n, float(f)) if np.isscalar(f) else np.asarray(f)[:n]
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = 10 ** (fund_db / 20) * np.sin(ph + 0.7) + sum(0.6 / k * np.sin(k * ph + 0.3 * k) for k in range(2, 7))
    t = np.arange(n)
    env = np.minimum(1, t / (0.006 * SR)) * np.exp(-t / SR / 1.2) * np.minimum(1, (n - t) / (0.02 * SR))
    return amp * y * env


def bass_song(fund_db, freqs=(41.2, 55.0, 73.4, 49.0, 61.7, 55.0, 41.2, 65.4), dur=0.7, gap=0.08) -> np.ndarray:
    parts = []
    for k, f in enumerate(freqs * 2):
        d = fund_db[k % len(fund_db)] if isinstance(fund_db, (list, tuple)) else fund_db
        parts += [bass_note(f, dur, d), np.zeros(int(gap * SR))]
    return np.concatenate(parts)


SUB = {"wave": "sine", "mode": "follow", "rise_db": 4.0, "max_rise_db": 6.0, "octave_above_hz": 90, "octave_down_db": -6.0,
       "lowpass_hz": 100, "attack_ms": 8, "release_ms": 60, "duck_db": 0}


# ============================================================ 1. 低频
def test_sub() -> None:
    x = stereo(bass_song(-22.0))
    keep = x.copy()
    line = iu.bass_line(x, SR)
    expect("贝斯：16 个音都分出来", line["notes"] == 16, line["notes"])
    near("贝斯：基频下沿", line["f_low"], 41.2, 0.6, " Hz")
    y, info = iu.sub_layer(x, SR, line, SUB)
    expect("低音层：原轨逐样本没动", np.array_equal(x, keep))
    near("低音层：30–100 Hz 抬高到要的量", iu.band_db(x + y, SR, 30, 100) - iu.band_db(x, SR, 30, 100), 4.0, 0.4, " dB")
    expect("低音层：和原基频同相，90% 分位误差 < 20 度", info["phase_error_deg"]["p90"] < 20, info["phase_error_deg"])
    expect("低音层：没有一个音被抵消", info["notes_cancelled"] == 0, info["notes_cancelled"])
    expect("低音层：居中单声道", np.array_equal(y[:, 0], y[:, 1]))
    up = iu.band_db(y, SR, 200, 0) - iu.band_db(y, SR, 30, 100)
    expect("低音层：200 Hz 以上没有多东西", up < -40, up)
    gap, body = slice(int(0.735 * SR), int(0.775 * SR)), slice(int(0.2 * SR), int(0.4 * SR))
    expect("低音层：音和音之间收下来", iu._power_db(y[gap]) < iu._power_db(y[body]) - 6, iu._power_db(y[gap]) - iu._power_db(y[body]))
    flip, _ = iu.sub_layer(-x, SR, iu.bass_line(-x, SR), SUB)
    near("低音层：原轨反相，层也跟着反", float(np.sum(flip * y) / math.sqrt(np.sum(flip**2) * np.sum(y**2))), -1.0, 0.02)
    t3, _ = iu.sub_layer(x, SR, line, {**SUB, "wave": "triangle"})
    expect("低音层：三角波低通后 3 次谐波比基频低 25 dB 以上", iu.band_db(t3, SR, 190, 260) < iu.band_db(t3, SR, 30, 100) - 25)


def test_glide() -> None:
    n = int(1.6 * SR)
    f = 41.2 * 2 ** (np.interp(np.arange(n) / SR, [0, 0.5, 0.9, 1.6], [12, 12, 0, 0]) / 12)      # 82 Hz 滑到 41 Hz
    x = stereo(np.concatenate([bass_note(f, 1.6, -20.0), np.zeros(4800)] * 3))
    line = iu.bass_line(x, SR)
    y, info = iu.sub_layer(x, SR, line, SUB)
    from fx_space import track_f0

    t, g, _ = track_f0(y[:n], SR, 28, 200)
    want = np.interp(t, np.arange(n) / SR, f)
    ok = np.isfinite(g) & (t > 0.1) & (t < 1.4)
    cents = np.abs(1200 * np.log2(g[ok] / want[ok]))
    expect("滑音：合成的低音跟着滑，90% 的时间差 35 音分以内", ok.sum() > 150 and np.percentile(cents, 90) < 35, f"{np.percentile(cents, 90):.1f} 音分，{ok.sum()} 帧")
    expect("滑音：相位也跟得上", info["phase_error_deg"]["p90"] < 20 and info["notes_cancelled"] == 0, info["phase_error_deg"])


def test_sub_modes() -> None:
    hi = stereo(bass_song(0.0, freqs=(130.8, 146.8, 123.5, 110.0)))
    y, info = iu.sub_layer(hi, SR, iu.bass_line(hi, SR), SUB)
    expect("高音区：改用低八度", info["octave_down_notes"] == 8 and iu.band_db(y, SR, 50, 80) > iu.band_db(hi, SR, 50, 80) + 6, info)
    low = stereo(bass_song([0.0, -26.0]))
    line = iu.bass_line(low, SR)
    expect("忽强忽弱：量得出来", line["fund_spread_db"] > 15, line["fund_spread_db"])
    y, _ = iu.sub_layer(low, SR, line, {**SUB, "mode": "fill"})
    after = iu.bass_line(low + y, SR)
    expect("忽强忽弱：补完以后差距缩小一半以上", after["fund_spread_db"] < line["fund_spread_db"] / 2, f"{line['fund_spread_db']} → {after['fund_spread_db']} dB")
    strong = slice(int(0.1 * SR), int(0.5 * SR))
    d = iu._power_db(y[strong]) - iu._power_db(low[strong])
    expect("忽强忽弱：本来够的音基本不加", d < -12, d)
    noise = stereo(0.05 * np.random.default_rng(1).standard_normal(3 * SR))
    raises("噪声：测不到基频就不做", iu.NothingToDo, lambda: iu.sub_layer(noise, SR, iu.bass_line(noise, SR), SUB))
    kicks = [{"i": int(k * 0.5 * SR)} for k in range(8)]
    x = stereo(bass_song(-20.0))
    a, _ = iu.sub_layer(x, SR, iu.bass_line(x, SR), SUB)
    b, _ = iu.sub_layer(x, SR, iu.bass_line(x, SR), {**SUB, "duck_db": 6}, kicks)

    def level(v, i):
        return iu._power_db(v[i + int(0.02 * SR): i + int(0.05 * SR)])

    i = kicks[1]["i"]
    more = (level(a, i) - level(b, i)) - (level(a, i + 12000) - level(b, i + 12000))
    expect("避让：底鼓处比别处多让 3 dB 以上", more > 3, more)


# ============================================================ 2. 鼓
def drum_song(bars: int = 6, flip: bool = False) -> tuple[np.ndarray, dict]:
    rng = np.random.default_rng(7)
    step = 60 / 96 / 4
    n = int(bars * 16 * step * SR) + SR
    y, at = np.zeros(n), {"kick": [], "snare": [], "hat": []}
    # 每一格错开 ±6 毫秒，同一格里的几件一起错开。两件相差几毫秒时，弱的那件的起音会被认到强的那件上，这是已知限制，这里不测
    late = rng.uniform(-0.006, 0.006, bars * 16)
    one = {k: iu.synth_drum(k, SR, 52.0) for k in at}
    amp = {"kick": 0.5, "snare": 0.35, "hat": 0.07}
    for k, pos in (("kick", (0, 6, 10)), ("snare", (4, 12)), ("hat", range(0, 16, 2))):
        for b in range(bars):
            for s in pos:
                t = 0.1 + (b * 16 + s) * step + late[b * 16 + s]
                g = amp[k] * rng.uniform(0.6, 1.0)
                i = int(round(t * SR))
                y[i: i + one[k].size] += g * one[k]
                at[k].append((i / SR, g))
    return stereo(-y if flip else y), at


def test_hits() -> None:
    import fx_registry

    x, at = drum_song()
    h = iu.detect_hits(x, SR)
    for k in ("kick", "snare", "hat"):
        m = iu.match_hits([q["t"] for q in h[k]], [t for t, _ in at[k]])
        expect(f"击打检测：{k} 召回 ≥ 95%", m["recall"] >= 0.95, m)
        expect(f"击打检测：{k} 误报 ≤ 5%", m["false"] <= 0.05 * m["want"], m)
        expect(f"击打检测：{k} 时间误差 < 1 毫秒", m["offset_ms"] is not None and abs(m["offset_ms"]) < 1.0 and m["spread_ms"] < 1.0, m)
    got = [(q["t"], q["vel"]) for q in h["kick"]]
    pairs = [(g, v) for t, g in at["kick"] for u, v in got if abs(u - t) < 0.01]
    expect("击打检测：力度跟着实际强弱", len(pairs) > 10 and np.corrcoef(np.array(pairs, float).T)[0, 1] > 0.9, len(pairs))
    expect("击打检测：静音里没有误报", not any(iu.detect_hits(np.zeros((SR, 2)), SR).values()))
    p = {"piece": "kick", "sample": "synth", "band_hz": [1800, 12000], "level_db": -8, "length_ms": 60, "follow": 0.7, "phase_ms": 0}
    y, info = iu.hit_layer(x, SR, h, p, {})
    expect("鼓叠层：对齐误差 95% 分位 < 1 毫秒", info["align_error_ms"]["p95"] < 1.0, info["align_error_ms"])
    expect("鼓叠层：只在自己的频段", iu.band_db(y, SR, 30, 300) < iu.band_db(y, SR, 1800, 12000) - 25)
    first = []
    for t, _ in at["kick"][:6]:
        a = int((t - 0.004) * SR)
        seg = np.abs(y[a: int((t + 0.03) * SR), 0])
        first.append(1000 * abs((a + int(np.argmax(seg > 0.1 * seg.max()))) / SR - t))
    expect("鼓叠层：每一下开始响的地方离真实击打 < 1.5 毫秒", max(first) < 1.5, np.round(first, 2))
    body = {"piece": "kick", "sample": "synth", "band_hz": [40, 120], "level_db": -6, "length_ms": 260, "follow": 0.7, "phase_ms": 2}
    y, info = iu.hit_layer(x, SR, h, body, {})
    near("鼓叠层：身体层调到原来的音高", info["pitch_hz"], 52.0, 3.0, " Hz")
    up = iu.band_db(x + y, SR, 40, 120) - iu.band_db(x, SR, 40, 120)
    expect("鼓叠层：身体层让 40–120 Hz 变强", up > 1.0, up)
    z, inf2 = iu.hit_layer(-x, SR, iu.detect_hits(-x, SR), body, {})
    up = iu.band_db(z - x, SR, 40, 120) - iu.band_db(x, SR, 40, 120)
    expect("鼓叠层：原轨反相时层也反相，低频照样变强", inf2["polarity"] == -info["polarity"] and up > 1.0, (info["polarity"], inf2["polarity"], up))
    own, inf3 = iu.hit_layer(x, SR, h, {**body, "sample": "own", "band_hz": [40, 8000], "phase_ms": 1}, {})
    expect("鼓叠层：能用这条轨自己的单发", own.shape == x.shape and "自己" in inf3["source"], inf3["source"])
    raises("鼓叠层：击打太少就不做", iu.NothingToDo, lambda: iu.hit_layer(x, SR, {"kick": h["kick"][:2]}, p, {}))
    raises("鼓叠层：认不出的单发要报错", iu.UpgradeError, lambda: iu.hit_layer(x, SR, h, {**p, "sample": "没有这个"}, {}))
    chain = [{"fx": "transient_shaper", "params": {"attack_db": 4}}]
    d, _ = iu.fx_layer(x, SR, {"chain": chain, "take": "difference"})
    want, _ = fx_registry.apply_chain(x, SR, chain, {})
    expect("只加强：差值层加回原轨等于处理过的轨", np.max(np.abs(x + d - want)) < 1e-9, float(np.max(np.abs(x + d - want))))


# ============================================================ 3. 渲染封装和重演
def tiny_sfz(folder: Path) -> Path:
    """自己做一个小 SFZ：一个 440 Hz 的衰减音当采样，不靠外面的音色库。目录名带中文，顺便测路径。"""
    d = folder / "小音色"
    d.mkdir(parents=True, exist_ok=True)
    t = np.arange(int(2.0 * SR)) / SR
    y = sum(0.5 / k * np.sin(2 * np.pi * 440 * k * t) for k in range(1, 5)) * np.exp(-t / 0.5) * np.minimum(1, t / 0.002)
    common.write_wav(d / "a4.wav", (0.5 * y).astype(np.float32), SR, "PCM_24")
    (d / "tiny.sfz").write_text("<region> sample=a4.wav pitch_keycenter=69 lokey=21 hikey=108 ampeg_release=0.05 amp_veltrack=100\n", encoding="utf-8")
    return d / "tiny.sfz"


NOTES = [{"t0": 0.2 + 0.37 * k, "t1": 0.5 + 0.37 * k, "pitch": p, "vel": v}
         for k, (p, v) in enumerate(zip([57, 60, 64, 69, 67, 64, 60, 62, 65, 69, 72, 67] * 2, [100, 70, 90, 60, 110, 80, 95, 75, 100, 88, 70, 105] * 2))]


def test_smf(td: Path) -> None:
    p = sr_.write_smf(NOTES, td / "a.mid", seconds=12.0, program=33)
    got, _ = sr_.load_notes(p)
    expect("写 MIDI：读回来音符一样多、音高一样", [n["pitch"] for n in got] == [n["pitch"] for n in NOTES], len(got))
    expect("写 MIDI：时间误差 < 0.1 毫秒", max(abs(a["t0"] - b["t0"]) for a, b in zip(got, NOTES)) < 1e-4)
    over = sr_._clean_notes([{"t0": 0, "t1": 1.0, "pitch": 60, "vel": 90}, {"t0": 0.5, "t1": 1.2, "pitch": 60, "vel": 90}])
    expect("写 MIDI：同音重叠时前一个先收", over[0]["t1"] < over[1]["t0"], over)
    f = tiny_sfz(td / "坏库")
    expect("音色库检查：好的 WAV 不报", sr_.library_damage(f)["bad"] == 0, sr_.library_damage(f))
    w = f.with_name("a4.wav")
    w.write_bytes(w.read_bytes().replace(b"\n", b"\r\n"))
    expect("音色库检查：被转过换行符的 WAV 查得出来", sr_.library_damage(f)["bad"] == 1, sr_.library_damage(f))


def pitch_of(y, a: float, b: float) -> float:
    from fx_space import track_f0

    _, f, _ = track_f0(y[int(a * SR): int(b * SR)], SR, 80, 900)
    return float(np.nanmedian(f))


def test_render(td: Path) -> bool:
    if sr_.dll_path() is None:
        skip("sfizz 渲染", "本机没有 sfizz.dll")
        return False
    f = tiny_sfz(td)
    ns = [{"t0": 0.25, "t1": 0.9, "pitch": 57, "vel": 100}, {"t0": 1.25, "t1": 1.9, "pitch": 69, "vel": 50}]
    y, info = sr_.render(ns, SR, 2.5, sfz=f, engine="dll")
    expect("渲染：长度正好是要的秒数", y.shape == (int(2.5 * SR), 2), y.shape)
    near("渲染：音高对", 1200 * math.log2(pitch_of(y, 0.3, 0.8) / 220.0), 0.0, 5.0, " 音分")
    near("渲染：起音位置", 1000 * sr_.onset_index(y, 0.05) / SR, 250.0, 2.0, " 毫秒")
    expect("渲染：峰值和报告一致，没有削波", abs(info["peak_dbfs"] - 20 * math.log10(np.max(np.abs(y)))) < 0.02 and info["peak_dbfs"] < -1, info["peak_dbfs"])
    loud, soft = (float(np.max(np.abs(y[int(a * SR): int((a + 0.5) * SR)]))) for a in (0.25, 1.25))
    expect("渲染：力度大的更响", loud > 1.5 * soft, (loud, soft))
    z, _ = sr_.render(ns, SR, 2.5, sfz=f, engine="dll", a4=445.0)
    near("渲染：标准音能调", 1200 * math.log2(pitch_of(z, 0.3, 0.8) / pitch_of(y, 0.3, 0.8)), 1200 * math.log2(445 / 440), 3.0, " 音分")
    try:
        w, i16 = sr_.render([dict(n, vel=127) for n in ns], SR, 2.5, sfz=f, engine="exe")
        expect("渲染：16-bit 的 exe 先压力度，结果不顶满刻度", w.shape == y.shape and i16["peak_dbfs"] < -0.1 and i16["vel_scale"] < 1, i16)
    except sr_.ToolMissing as e:
        skip("sfizz_render.exe", str(e)[:60])
    raises("渲染：没有音符要报错", sr_.RenderError, lambda: sr_.render([], SR, 1.0, sfz=f))
    raises("渲染：SFZ 不在算缺工具", sr_.ToolMissing, lambda: sr_.render(ns, SR, 1.0, sfz=td / "没有.sfz"))
    import studio_tools

    if studio_tools.tool("fluidsynth") and studio_tools.soundfont():
        y, info = sr_.render([{"t0": 0.25, "t1": 1.4, "pitch": 69, "vel": 100}], SR, 2.0, program=73)
        cents = abs(1200 * math.log2(pitch_of(y, 0.5, 1.2) / 440.0))
        expect("渲染：FluidSynth 长度和音高对", y.shape == (2 * SR, 2) and cents < 15, (cents, info))
    else:
        skip("FluidSynth 渲染", "本机没有 FluidSynth 或 SoundFont")
    return True


def test_replay(td: Path, have: bool) -> None:
    from scipy import signal

    rng = np.random.default_rng(3)
    t = np.arange(4 * SR) / SR
    chord = sum(np.sin(2 * np.pi * f * 2 ** (17 / 1200) * t + rng.uniform(0, 6)) for f in (220.0, 277.18, 329.63, 440.0, 554.37))
    near("音准：和弦偏 17 音分量得出来", iu.tuning_offset(stereo(0.1 * chord), SR)["cents"], 17.0, 2.0, " 音分")
    a = stereo(bass_song(0.0))
    h = np.imag(signal.hilbert(a[:, 0]))
    y, info = iu.rotate_to_fit(a, stereo(0.3 * (math.cos(2.0) * a[:, 0] - math.sin(2.0) * h)), SR, (40, 250))
    near("相位旋转：转回同相", float(np.sum(y * a) / math.sqrt(np.sum(y * y) * np.sum(a * a))), 1.0, 0.05)
    quiet = np.r_[np.zeros(200), np.random.default_rng(4).random(800), np.zeros(200)]
    lag, corr = iu._env_lag(quiet, np.roll(quiet, -7), 0.005, 0.08)
    near("包络互相关：量得出差多少", 1000 * lag, 35.0, 1.0, " 毫秒")
    _, corr = iu._env_lag(quiet, np.r_[np.zeros(200), np.random.default_rng(5).random(800), np.zeros(200)], 0.005, 0.08)
    expect("包络互相关：只是有声没声的地方一样，不算对上", corr < 0.2, corr)
    if not have:
        skip("MIDI 重演", "本机没有 sfizz")
        return
    f = tiny_sfz(td)
    inst = {"id": "tiny", "role": "keys", "name": "自测音色", "license": "自测", "range": [21, 108], "octave": 0, "path_key": "sfz_library", "file": "tiny.sfz"}
    keep = sr_.resolve_instrument
    sr_.resolve_instrument = lambda e: {"sfz": f}
    try:
        jit = rng.uniform(-0.008, 0.008, len(NOTES))
        src, _ = sr_.render([dict(n, t0=n["t0"] + 0.18 + j, t1=n["t1"] + 0.18 + j) for n, j in zip(NOTES, jit)], SR, 10.5, sfz=f, a4=440 * 2 ** (20 / 1200))
        src = src + 1e-5 * rng.standard_normal(src.shape)
        p = {"level_lu": -10, "band_hz": [200, 6000], "mono": False, "rotate": False}
        y, info = iu.replay_layer(src, SR, NOTES, inst, p)
        near("重演：MIDI 整体早了多少", info["midi_offset_ms"], 180.0, 6.0, " 毫秒")
        near("重演：音准差", info["tuning_diff_cents"], 20.0, 3.0, " 音分")
        m = info["align_error_ms"]["median"]
        expect("重演：起音差中位数 < 1 毫秒（源里每个音错开了 ±8 毫秒）", m is not None and m < 1.0, info["align_error_ms"])
        import post_measure as pm

        near("重演：比原轨低 10 LU", pm.lufs_i(src, SR) - pm.lufs_i(y, SR), 10.0, 0.2, " LU")
        expect("重演：100 Hz 以下滤掉", iu.band_db(y, SR, 0, 100) < iu.band_db(y, SR, 200, 6000) - 30)
        tail = slice(int(10.1 * SR), int(10.45 * SR))
        expect("重演：原轨没声的地方新层也没声", iu._power_db(y[tail]) < -90, iu._power_db(y[tail]))
        d, _ = iu.replay_layer(src, SR, NOTES, inst, {**p, "double": True, "spread": 1.0, "jitter_ms": 8})
        c = float(np.corrcoef(d[:, 0], d[:, 1])[0, 1])
        expect("重演：弹两遍时左右不一样", c < 0.9, c)
        raises("重演：音域外的音太多就不做", iu.NothingToDo, lambda: iu.replay_layer(src, SR, NOTES, {**inst, "range": [100, 108]}, p))
    finally:
        sr_.resolve_instrument = keep


# ============================================================ 4、5. 频宽和修复
def wide_noise(sec: float = 6.0, seed: int = 5) -> np.ndarray:
    n = int(sec * SR)
    X = np.fft.rfft(np.random.default_rng(seed).standard_normal((n, 2)), axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    y = np.fft.irfft(X * (1 / np.maximum(f, 100.0) ** 0.6)[:, None], n, axis=0)
    return 0.1 * y / np.max(np.abs(y))


def cut_at(x, hz: float) -> np.ndarray:
    X = np.fft.rfft(x, axis=0)
    X[np.fft.rfftfreq(x.shape[0], 1 / SR) > hz] = 0
    return np.fft.irfft(X, x.shape[0], axis=0)


class Fake:
    """只有几条轨的素材，不走文件。"""

    def __init__(self, **tracks):
        import post_measure as pm

        self.audio = {k: (v, SR) for k, v in tracks.items()}
        self.sr = {k: SR for k in tracks}
        self.report = {"tracks": {k: pm.measure_track(v, SR, k) for k, v in tracks.items()}, "relations": None}
        self.family, self.midi, self.catalog, self._cache = "default", {}, {}, {}

    flat, once, line, hits, offset, notes_for = iu.Source.flat, iu.Source.once, iu.Source.line, iu.Source.hits, iu.Source.offset, iu.Source.notes_for
    _tag = iu.Source._tag


def test_bandwidth_and_repair() -> None:
    import fx_base
    import fx_registry

    rec = iu.load_recipes()
    air = next(r for r in rec["layers"] if r["id"] == "air")
    full = wide_noise()
    src = Fake(synth=full)
    hit, why = iu._trigger(src, air, "synth", rec["sub_unstable_db"])
    expect("频宽：没有截断就不触发，写明不需要", not hit and "不需要补" in why, why)
    same, info = fx_base.run(fx_registry.get("hf_extend"), full, SR, {}, {})
    expect("频宽：没有截断时逐样本不改", np.array_equal(same, full), info)
    st = {"id": "synth-air", "stem": "synth", "kind": "hf", "what": "bandwidth", "atom": "REP.hf.extend", "params": {}}
    raises("频宽：没有截断时硬要做也不产出层", iu.NothingToDo, lambda: iu.render_step(src, st, None))
    cut = cut_at(full, 11000.0)
    src = Fake(synth=cut)
    hit, why = iu._trigger(src, air, "synth", rec["sub_unstable_db"])
    expect("频宽：11 kHz 截断触发", hit, why)
    y, info = iu.render_step(src, st, None)
    f = np.fft.rfftfreq(cut.shape[0], 1 / SR)
    a, b = (10 * math.log10(np.sum(np.abs(np.fft.rfft(v[:, 0]))[(f > 12000) & (f < 16000)] ** 2) + 1e-20) for v in (cut + y, full))
    expect("频宽：12–16 kHz 补出来的量和切掉之前差 12 dB 以内", abs(a - b) < 12, (a, b))
    low = iu._low_change(cut, y, SR)
    expect("频宽：8 kHz 以下没变", low < -40, low)
    expect("频宽：写明不是原录音里的", "不是原录音里的" in info["source"], info["source"])
    _, v = iu.judge(src, st, cut, y, info, rec["guards"])
    expect("频宽：验收通过", v["passed"], v["checks"])
    # 去咔哒
    base = stereo(0.2 * np.sin(2 * np.pi * 220 * np.arange(6 * SR) / SR)) + 0.02 * wide_noise()
    bad = base.copy()
    for k in range(24):
        i = int((0.2 + 0.23 * k) * SR)
        bad[i: i + 3] += np.array([0.5, -0.6, 0.3])[:, None]
    src = Fake(keyboard=bad)
    steps = iu.repair_steps(src.flat("keyboard"), "keys", "default")
    live = [s for s in steps if s["atom"] == "REP.click.isolated" and s["status"] == "run"]
    expect("修复：24 个咔哒触发去咔哒", live, [(s["atom"], s["status"], s.get("reason")) for s in steps if s["atom"].startswith("REP.click")])
    if live:
        y, rows = iu.run_repair(bad, SR, "keyboard", src.flat("keyboard"), live)
        left, before = float(np.max(np.abs(y - base))), float(np.max(np.abs(bad - base)))
        expect("修复：咔哒少了 20 dB 以上", rows[0]["status"] == "done" and left < 0.1 * before, (rows[0], left, before))
    src = Fake(keyboard=base)
    y, rows = iu.run_repair(base, SR, "keyboard", src.flat("keyboard"), iu.repair_steps(src.flat("keyboard"), "keys", "default"))
    expect("修复：干净的轨逐样本不改", np.array_equal(y, base) and not any(r["status"] == "done" for r in rows), [r for r in rows if r["status"] != "skip"])
    if common.find_tool("ffmpeg"):
        t = np.arange(3 * SR) / SR
        s = stereo(1.6 * np.sin(2 * np.pi * 197 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t)))
        y, _ = iu.declip(np.clip(s, -1, 1), SR)
        e0, e1 = (float(np.sqrt(np.mean((v - s) ** 2))) for v in (np.clip(s, -1, 1), y))
        expect("修复：补削波后离原来更近", y.shape == s.shape and e1 < 0.5 * e0, (e0, e1))
    else:
        skip("修削波", "本机没有 ffmpeg")


def test_guards() -> None:
    g = iu.load_recipes()["guards"]
    x = stereo(bass_song(0.0))
    src = Fake(bass=x)
    st = {"id": "bass-x", "stem": "bass", "kind": "sub", "what": "bass", "atom": None, "params": {}}
    info = {"notes": 10, "notes_cancelled": 0}
    _, v = iu.judge(src, st, x, -0.4 * x, info, g)
    expect("验收：让低频变弱的层会被退回", not v["passed"], v["checks"])
    _, v = iu.judge(src, st, x, 0.6 * x, info, g)
    n = np.arange(6 * SR) / SR
    ring = stereo(0.15 * np.sin(2 * np.pi * 300 * n) * (0.6 + 0.4 * np.sin(2 * np.pi * 2 * n)) + 0.004 * np.sin(2 * np.pi * 9600 * n))
    src2 = Fake(synth=ring)
    st2 = {"id": "synth-pad", "stem": "synth", "kind": "replay", "what": "replay", "atom": "UPG.pad.rebuild", "params": {"band_hz": [300, 8000]}}
    _, w = iu.judge(src2, st2, ring, stereo(0.03 * np.sin(2 * np.pi * 450 * n)), {"align_error_ms": {"median": 0.0}}, g)
    had = src2.report["tracks"]["synth"]["metrics"].get("hf_ring_count")
    expect("验收：原轨自己就有的毛病不算在新层头上", (had or 0) > 0 and w["passed"] and w["atom_verify"]["passed"] is None, (had, w["atom_verify"], w["checks"]))
    expect("验收：超过 1 LU 的层自动减到 1 LU 以内", v["passed"] and v["level_cut_db"] is not None and v["checks"][0]["value"] <= 1.0, (v["level_cut_db"], v["checks"]))


def test_combine(td: Path) -> None:
    """叠了几层合起来不过时，撤最响的那层；只有一层的不重判。"""
    g = iu.load_recipes()["guards"]
    x = stereo(bass_song(0.0))
    td.mkdir(parents=True, exist_ok=True)

    def go(*vs):
        st = [{"id": f"l{i}", "kind": "sub", "file": f"l{i}.wav"} for i in range(len(vs))]
        rows = [{"id": s["id"], "role": "bass", "gain_db": 0.0, "align_checked": False} for s in st]
        res = [{"id": s["id"], "status": "done", "file": s["file"]} for s in st]
        for s in st:
            (td / s["file"]).write_bytes(b"x")
        return iu.combine(Fake(bass=x), {"bass": list(zip(st, vs))}, rows, g, td, False, res)["bass"], rows, res

    c, rows, res = go(-0.03 * x, -0.12 * x, 0.02 * x)
    expect("几层合起来让低频变弱：从最响的撤起，撤到过为止，文件和清单里都没有它", c["dropped"] == ["l1"] and [r["id"] for r in rows] == ["l0", "l2"] and res[1]["status"] == "reverted" and "file" not in res[1]
           and not (td / "l1.wav").exists() and (td / "l0.wav").exists(), (c, rows, res))
    expect("起音没对过的层：不要试听片段也照写一份", len(c["preview"]) == 2 and all((td / p).is_file() for p in c["preview"]), c.get("preview"))
    c, rows, res = go(-0.4 * x)
    expect("只有一层：单独验收过就不重判", "dropped" not in c and len(rows) == 1 and res[0]["status"] == "done", c)


def test_quiet_main(td: Path) -> None:
    """别的脚本调用时，输出都走给的函数，不碰标准输出（--json 的结果才不会被弄脏）。"""
    import contextlib
    import io

    said, o = [], io.StringIO()
    with contextlib.redirect_stdout(o):
        rc = iu.main([str(td / "没有这个目录"), "--out", str(td / "o")], log=said.append)
    expect("别的脚本调用：标准输出是空的，原因给了调用方", rc == 2 and not o.getvalue() and said, (rc, o.getvalue(), said))


# ============================================================ 6. 数据文件和命令行
def test_data() -> None:
    import fx_registry
    import post_atoms as pa

    rec, cat, lib = iu.load_recipes(), sr_.load_catalog(), pa.load_library()
    bad = [r["id"] for r in rec["layers"] if r.get("atom") and r["atom"] not in lib["atoms"]]
    expect("配方：引用的原子都在库里", not bad, bad)
    bad = [r["id"] for r in rec["layers"] if r.get("instrument") and r["instrument"] not in cat]
    for r in rec["layers"]:
        s = str(r["params"].get("sample") or "")
        if r["kind"] == "hits" and not (s in cat or s.startswith("synth") or s == "own"):
            bad.append(r["id"])
    expect("配方：用到的乐器都在映射里", not bad, bad)
    expect("配方：每条都有出处和已知的类别", all(r.get("source") and r["what"] in iu.WHAT and set(r["roles"]) <= set(iu.POST_ROLE.values()) for r in rec["layers"]))
    names = [c["fx"] for r in rec["layers"] if r["kind"] == "fx" for c in r["params"]["chain"]]
    expect("配方：用到的处理器都登记过", names and all(fx_registry.get(n) for n in names), names)
    need = {"id", "role", "bus", "name", "path_key", "license", "octave", "range", "band_hz", "level_lu", "status"}
    items = {k: e for k, e in cat.items() if k != "_broken"}
    miss = [(k, need - set(e)) for k, e in items.items() if need - set(e)]
    expect("音色映射：每条都有许可、路径键、音域", not miss, miss)
    expect("音色映射：没写绝对路径", not any(":" in str(e.get("file", "")) or str(e.get("file", "")).startswith("/") for e in items.values()))
    expect("音色映射：没有非商用许可", not any("-NC" in e["license"].upper() or "非商用" in e["license"] for e in items.values()))
    ears = [s["options"] for s in iu.EARS.values()]
    expect("听题：每题最多三个选项", all(2 <= len(o) <= 3 for o in ears))


def run(*argv) -> tuple[int, str]:
    buf = io.StringIO()
    keep = common.utf8_stdio
    common.utf8_stdio = lambda: None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = iu.main([str(a) for a in argv])
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    finally:
        common.utf8_stdio = keep
    return code, buf.getvalue()


def test_cli(td: Path) -> None:
    import studio_tools
    import yaml

    stems = td / "歌" / "stems"
    weak = np.pad(bass_song(-24.0), (0, SR))
    drums, _ = drum_song(4)
    n = min(weak.size, drums.shape[0])
    common.write_wav(stems / "bass.wav", stereo(weak[:n]).astype(np.float32), SR, "PCM_24")
    common.write_wav(stems / "drums.wav", drums[:n].astype(np.float32), SR, "PCM_24")
    sha = {p.name: common.sha256_file(p) for p in stems.glob("*.wav")}
    out = td / "歌" / "upgrade"
    code, text = run(stems, "--what", "bass", "--write-plan-only")
    plan = yaml.safe_load((out / "upgrade-plan.yaml").read_text(encoding="utf-8"))
    by = {s["id"]: s for s in plan["steps"]}
    expect("命令：只写计划时不出音频", code == 0 and not list(out.glob("*.wav")), text[-300:])
    expect("命令：低频弱的贝斯触发低音层", by["bass-sub"]["enabled"] and by["bass-sub"]["triggered"], by["bass-sub"])
    expect("命令：点名才做的默认关", not by["bass-sub-octave"]["enabled"])
    code, text = run(stems, "--what", "bass", "--disable", "bass-harmonics")
    rep = json.loads((out / "upgrade-report.json").read_text(encoding="utf-8"))
    st = {s["id"]: s for s in rep["steps"]}
    f = out / "bass.layer-sub.wav"
    expect("命令：低音层做出来并通过验收", code == 0 and st["bass-sub"]["status"] == "done" and f.is_file(), (code, st["bass-sub"].get("why"), text[-300:]))
    expect("命令：关掉的层没有文件", not (out / "bass.layer-harmonics.wav").exists() and st["bass-harmonics"]["status"] in ("disabled", "not_triggered"), st["bass-harmonics"]["status"])
    now = {p.name: common.sha256_file(p) for p in stems.glob("*.wav")}
    expect("命令：原分轨逐字节没动", sha == now and len(list(stems.iterdir())) == 2)
    if f.is_file():
        y, sr = common.read_audio(f)
        x, _ = common.read_audio(stems / "bass.wav")
        expect("命令：层和原轨同采样率、同长度，能直接相加", sr == SR and y.shape == x.shape)
        rise = iu.band_db(x.astype(float) + y, SR, 30, 100) - iu.band_db(x, SR, 30, 100)
        expect("命令：相加后 30–100 Hz 变强", rise > 1.0, rise)
    man = yaml.safe_load((out / "upgrade-layers.yaml").read_text(encoding="utf-8"))
    row = (man["layers"] or [{}])[0]
    expect("清单：键齐全", {"file", "bus", "role", "gain_db", "align_checked", "source", "license"} <= set(row) and row["bus"] == "bass_bus" and row["align_checked"] is True, row)
    md = (out / "upgrade-report.md").read_text(encoding="utf-8")
    miss = [k for k in ("为什么做", "听题", "没做的", "待确认假设") if k not in md]
    expect("报告：有原因、听题、没做的表", not miss, miss)
    pre = [out / "preview" / f"bass.{k}.wav" for k in ("A-original", "B-upgraded")]
    expect("报告：A、B 试听片段一样长", all(p.is_file() for p in pre) and pre[0].stat().st_size == pre[1].stat().st_size)
    # 改计划：低音关掉，鼓的点头层打开
    two = td / "二"
    run(stems, "--what", "bass,drums", "--write-plan-only", "--out", two)
    p2 = two / "upgrade-plan.yaml"
    plan = yaml.safe_load(p2.read_text(encoding="utf-8"))
    for s in plan["steps"]:
        s["enabled"] = s["id"] == "drums-kick-click"
        if s["enabled"]:
            s["params"]["sample"], s["force"] = "synth", True
    p2.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    code, text = run(stems, "--plan", p2, "--out", two, "--no-preview", "--json")
    rep = json.loads((two / "upgrade-report.json").read_text(encoding="utf-8"))
    done = [s["id"] for s in rep["steps"] if s["status"] == "done"]
    why = [(s["id"], s.get("why")) for s in rep["steps"] if s.get("enabled")]
    expect("计划：只做打开的那一层", code == 0 and done == ["drums-kick-click"] and [p.name for p in two.glob("*.wav")] == ["drums.layer-kick-click.wav"], (code, done, why))
    try:
        ok = json.loads(text)["steps"] is not None
    except ValueError:
        ok = False
    expect("命令：--json 只输出能解析的 JSON", ok, text[:200])
    expect("计划：击打表也写出来", (two / "drums.hits.csv").is_file() and (two / "drums.hits.mid").is_file())
    # 低频本来就够
    s2 = td / "够" / "stems"
    common.write_wav(s2 / "bass.wav", stereo(bass_song(6.0)).astype(np.float32), SR, "PCM_24")
    code, _ = run(s2, "--what", "bass", "--no-preview")
    rep = json.loads((td / "够" / "upgrade" / "upgrade-report.json").read_text(encoding="utf-8"))
    s = next(s for s in rep["steps"] if s["id"] == "bass-sub")
    expect("低频足够时不触发低音层，写明原因", code == 0 and s["status"] == "not_triggered" and not (td / "够" / "upgrade" / "bass.layer-sub.wav").exists() and s["reason"], s)
    for name, args in (("--what 写错", (stems, "--what", "guitar")), ("找不到目录", (td / "没有",)), ("输出放进分轨目录", (stems, "--out", stems)),
                       ("--enable 写错", (stems, "--what", "bass", "--enable", "bass-nope", "--out", td / "四")), ("没给目标", ())):
        code, text = run(*args)
        expect(f"命令：{name}返回 2", code == 2, (code, text[-200:]))
    p2.write_text("steps: [{id: bass-sub, kind: 乱写, stem: bass, enabled: true}]\n", encoding="utf-8")
    code, text = run(stems, "--plan", p2, "--out", two)
    expect("计划：不认识的 kind 返回 2", code == 2 and "kind" in text, (code, text[-200:]))
    code, text = run("--list-instruments")
    expect("命令：列得出采样乐器和许可", code == 0 and "piano-natural" in text and "CC0" in text)
    mid = sr_.write_smf(NOTES, td / "b.mid")
    p2.write_text(yaml.safe_dump({"steps": [{"id": "bass-di", "kind": "replay", "stem": "bass", "enabled": True, "instrument": "bass-growl", "midi": str(mid)}]}, allow_unicode=True), encoding="utf-8")
    keep = studio_tools.tool
    studio_tools.tool = lambda *a, **k: None
    try:
        code, text = run(stems, "--plan", p2, "--out", td / "三", "--no-preview")
    finally:
        studio_tools.tool = keep
    expect("命令：工具或音色库不在时返回 3 并写明", code == 3, (code, text[-300:]))


def test_imports() -> None:
    own = {p.stem for p in Path(_HERE).glob("*.py")}
    for name in ("instrument_upgrade.py", "sampler_render.py"):
        tree = ast.parse((Path(_HERE) / name).read_text(encoding="utf-8"))
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                names.add((n.module or "").split(".")[0])
            elif isinstance(n, ast.Import):
                names |= {a.name.split(".")[0] for a in n.names}
        extra = names - set(sys.stdlib_module_names) - {"numpy", "scipy", "yaml", "soundfile"} - own
        expect(f"{name} 只用主环境允许的库", not extra, extra)


def main(argv=None) -> int:
    common.utf8_stdio()
    t0 = time.perf_counter()
    test_sub()
    test_glide()
    test_sub_modes()
    test_hits()
    with tempfile.TemporaryDirectory(prefix="sp-up-", ignore_cleanup_errors=True) as d:
        td = Path(d)
        test_smf(td)
        have = test_render(td)
        test_replay(td, have)
        test_bandwidth_and_repair()
        test_guards()
        test_combine(td / "combine")
        test_quiet_main(td)
        test_data()
        test_cli(td)
    test_imports()
    ok = sum(r[1] for r in RESULTS)
    for name, good, detail in RESULTS:
        print(f"[{'PASS' if good else 'FAIL'}] {name}" + ("" if good else f"  {detail}"))
    for s in SKIPPED:
        print(f"[SKIP] {s}")
    print(f"用时 {time.perf_counter() - t0:.0f} 秒")
    print(f"伴奏升级自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
