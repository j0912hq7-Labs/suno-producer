"""selftest_tune.py — 修音的回归测试：往已知音高的人声里注入跑调，看修回来多少、有没有修坏（2026-12-28）。

用法
  python selftest_tune.py                 跑全部断言，最后一行是“修音自测: N/M 通过”；分成几份、每份一个子进程同时跑
  python selftest_tune.py --part 混音,规矩   只跑这几份，就在这个进程里跑
  python selftest_tune.py --bench [--json 文件] [--only 合成,真人]   只打印指标表，不判（改算法前后各跑一次，拿来对照）

测什么
  注入      ±25、±50、±100 音分；±35 音分加每秒 30 音分的漂移；几处 ±200 音分当作歌手故意的；四成的音不动，当作本来就准的
  合成人声  男女声各两段，音高逐样本已知：颤音、滑音、装饰音、甩尾、呼吸、清辅音、连音里的元音切换，有共振峰和谐波
  真人声    项目里一条 Suno 主唱分轨，只读。先用频谱法认出唱得准的音当标注，再用变速的办法把跑调注入进去；文件不在就跳过
  接进混音  一首合成的小歌走 sp.py mix 和 sp.py post：点名出表、照改过的表再跑、拿计划重跑、表和人声轨对不上
  标准音    同一首小歌整个高 30 音分：人声要对着伴奏修，不往 440 拉；伴奏就在 440 的什么都不变
  复核      独立复核找出来的：两行时间叠着、第二个检测器给空的或 NaN、短音里的颤音、短齿音、转调、欧洲 Excel 存的表、表被独占
  打架      命令行、计划、逐音表说的不一样：停下来说清楚，或者照命令行的做并写明

指标（都按“一个音”算，音高用 pitch_probe 的频谱法重新量，不用修音自己的检测器）
  修好率    注入过的音，修完离该唱的音 20 音分以内的比例；修之前就是 0（±25 起）
  误动率    本来准的音被挪动超过 15 音分的比例。整音 = 整个音的中位数；逐帧 = 所有准的音里被挪动超过 15 音分的帧
  保留率    故意偏 200 音分的音，挪动不超过 15 音分的比例
  颤音      有颤音的音，颤音深度修完是修前的几倍
  起音      每个音的起点前后挪了多少毫秒
  八度错误  修完离该唱的音超过 600 音分的音有几个
阈值是待确认假设。全部用合成信号和临时目录，不联网，不写项目文件。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np
from scipy import ndimage, signal

import common
import fx_space as fx
import pitch_probe as probe
import tune_notes as tn
import tune_table as tt
import vocal_chain as vc

RESULTS: list[tuple[str, bool, str]] = []
SKIPS: list[str] = []
FIXED, MOVED, OCTAVE = 20.0, 15.0, 600.0  # 音分
KINDS = ("+25", "-25", "+50", "-50", "+100", "-100", "+35漂", "-35漂", "+200", "-200")


def check(name: str, ok, detail="") -> None:
    ok = bool(ok)
    RESULTS.append((name, ok, str(detail)))
    print(f"[PASS] {name}" if ok else f"[FAIL] {name} {detail}")


def skip(name: str) -> None:
    SKIPS.append(name)
    print(f"[跳过] {name}")


# ===================================================================================== 合成人声
VOWELS = {
    "male": {"a": (730, 1090, 2440, 3400), "e": (530, 1840, 2480, 3500), "i": (290, 2250, 2950, 3600),
             "o": (570, 840, 2410, 3300), "u": (320, 870, 2240, 3300)},
    "female": {"a": (850, 1220, 2810, 3800), "e": (610, 2330, 2990, 4000), "i": (370, 2700, 3310, 4200),
               "o": (590, 920, 2710, 3700), "u": (430, 950, 2670, 3700)}}
BANDS = np.array([85.0, 105.0, 150.0, 210.0])
HOP = 0.005


def melody(rng, key: str, scale: str, lo: int, hi: int, count: int) -> list[int]:
    """调内的随机走步：大多级进，偶尔跳三到五度，长一点的乐句回到主和弦的音。"""
    pcs = {(fx.KEYS[key] + s) % 12 for s in fx.SCALES[scale]}
    deg = [m for m in range(lo, hi + 1) if m % 12 in pcs]
    k = len(deg) // 2
    out = []
    for _ in range(count):
        step = int(rng.choice([-4, -3, -2, -1, 0, 1, 2, 3, 4], p=[.03, .05, .13, .25, .08, .25, .13, .05, .03]))
        k = int(np.clip(k + step, 0, len(deg) - 1))
        out.append(deg[k])
    return out


def make_notes(rng, key: str, scale: str, lo: int, hi: int, seconds: float) -> list[dict]:
    """排一段旋律：八分到二分音符，六到九个音一句，句间换气；连音、辅音断开、滑入、装饰音、甩尾、颤音按比例出现。"""
    beat = 60.0 / 98.0
    pitch = iter(melody(rng, key, scale, lo, hi, 400))
    notes, t, left, new = [], 0.4, 0, True
    while t < seconds - 1.5:
        if left == 0:
            if notes:
                t += float(rng.uniform(0.35, 0.6))  # 换气
            left, new = int(rng.integers(6, 10)), True
        dur = beat * float(rng.choice([0.25, 0.5, 1.0, 1.5, 2.0], p=[.12, .40, .27, .12, .09]))
        n = {"midi": next(pitch), "vowel": str(rng.choice(list("aeiou"))), "dev": float(np.clip(rng.normal(0, 5), -9, 9)),
             "join": "breath" if new else str(rng.choice(["legato", "voiced", "unvoiced"], p=[.35, .30, .35])),
             "vib": (0.0, 0.0), "scoop": 0.0, "grace": 0.0, "fall": 0.0, "kind": "准", "inj": 0.0, "drift": 0.0}
        if n["join"] == "unvoiced":
            gap = float(rng.uniform(0.06, 0.11))
            t, dur = t + gap, max(0.12, dur - gap)
        n["start"], n["end"] = t, t + dur
        if dur > 0.5 and rng.random() < 0.75:
            n["vib"] = (float(rng.uniform(25, 60)), float(rng.uniform(5.0, 6.3)))
        if n["join"] in ("breath", "unvoiced") and rng.random() < 0.35 and dur > 0.25:
            n["scoop"] = float(rng.uniform(80, 200))
        elif dur > 0.28 and rng.random() < 0.12:
            n["grace"] = float(rng.choice([-2, -1, 1, 2]))
        left -= 1
        if left == 0 and dur > 0.35 and rng.random() < 0.4:
            n["fall"] = float(rng.uniform(100, 220))
        notes.append(n)
        t, new = t + dur, False
    return notes


def inject(notes: list[dict], rng) -> None:
    """四成的音不动，其余平均分给十种注入。"""
    order = rng.permutation(len(notes))
    bad = order[int(0.4 * len(notes)):]
    for i, j in enumerate(bad):
        n, k = notes[j], KINDS[i % len(KINDS)]
        n["kind"] = k
        n["inj"] = float(k.replace("漂", ""))
        n["drift"] = float(rng.choice([-30.0, 30.0])) if k.endswith("漂") else 0.0


def curve(notes: list[dict], t: np.ndarray, rng, injected: bool) -> np.ndarray:
    """逐样本的音高（音分，A4 = 6900）；injected=False 是没跑调时该有的样子。"""
    lev = np.zeros(t.size)
    n = len(notes)
    for i, v in enumerate(notes):
        a = 0.0 if i == 0 else 0.5 * (notes[i - 1]["end"] + v["start"])
        b = t[-1] + 1.0 if i == n - 1 else 0.5 * (v["end"] + notes[i + 1]["start"])
        q = (t >= a) & (t < b)
        u, d = t[q] - v["start"], v["end"] - v["start"]
        c = np.full(u.size, 100.0 * v["midi"] + v["dev"])
        if injected:
            c += v["inj"] + v["drift"] * (np.clip(u, 0, d) - d / 2)
        lev[q] = c
    w = np.hanning(int(0.055 / (t[1] - t[0])) | 1)  # 连音之间 55 毫秒的滑动
    lev = signal.oaconvolve(np.pad(lev, w.size // 2, mode="edge"), w / w.sum(), mode="valid")
    for v in notes:
        q = (t >= v["start"] - 0.02) & (t < v["end"] + 0.03)
        u, d = t[q] - v["start"], v["end"] - v["start"]
        dep, rate = v["vib"]
        if dep:
            lev[q] += dep * np.clip((u - 0.15) / 0.2, 0, 1) * np.clip((d - u) / 0.06, 0, 1) * np.sin(2 * np.pi * rate * u)
        if v["scoop"]:
            lev[q] -= v["scoop"] * (0.5 + 0.5 * np.cos(np.pi * np.clip(u / 0.11, 0, 1)))
        if v["grace"]:
            lev[q] += 100.0 * v["grace"] * np.clip((u + 0.005) / 0.015, 0, 1) * (0.5 + 0.5 * np.cos(np.pi * np.clip((u - 0.055) / 0.025, 0, 1)))
        if v["fall"]:
            lev[q] -= v["fall"] * np.clip((u - (d - 0.12)) / 0.12, 0, 1) ** 2
    w = rng.standard_normal(int(t[-1] / 0.05) + 3)
    lev += 2.5 * np.interp(t, np.arange(w.size) * 0.05, w)  # 人声本来就有的几音分微抖
    return lev


def sing(notes: list[dict], sr: int, seconds: float, sex: str, seed: int, injected: bool = True, audio: bool = True) -> dict:
    """加法合成：每次谐波按那一刻的频率过共振峰，所以注入的跑调不带着共振峰走。返回信号和逐样本的真实音高。

    谐波只到 9 kHz，所以先按一半的采样率合成再升回来，快一倍。
    """
    out_sr, sr = sr, sr // 2
    n = int(seconds * sr)
    t = np.arange(n) / sr
    c = curve(notes, t, np.random.default_rng(seed + 1), injected)
    if not audio:
        return {"cents": c, "sr": sr}
    f0 = 440.0 * 2 ** ((c - 6900.0) / 1200.0)
    grid = np.arange(0, n + 64, 64)
    gt = grid / sr
    form = np.zeros((4, gt.size))
    amp = np.zeros(gt.size)
    for i, v in enumerate(notes):
        a = -1.0 if i == 0 else v["start"]
        q = gt >= a
        form[:, q] = np.array(VOWELS[sex][v["vowel"]])[:, None]
    form = ndimage.gaussian_filter1d(form, 0.018 * sr / 64, axis=1, mode="nearest")
    for i, v in enumerate(notes):
        nxt = notes[i + 1]["join"] if i + 1 < len(notes) else "breath"
        up = 0.012 if v["join"] in ("breath", "unvoiced") else 0.0
        down = 0.05 if nxt == "breath" else 0.012 if nxt == "unvoiced" else 0.0
        q = (gt >= v["start"]) & (gt < v["end"])
        u, d = gt[q] - v["start"], v["end"] - v["start"]
        e = np.ones(u.size)
        e *= np.clip(u / up, 0, 1) if up else 1.0
        e *= np.clip((d - u) / down, 0, 1) if down else 1.0
        amp[q] = e * (1.0 - 0.25 * u / max(d, 0.3) * 0.5)
        if v["join"] == "voiced":  # 浊辅音：不断声，响度凹一下
            q = np.abs(gt - v["start"]) < 0.035
            amp[q] *= 1.0 - 0.6 * (0.5 + 0.5 * np.cos(np.pi * (gt[q] - v["start"]) / 0.035))
    amp = ndimage.gaussian_filter1d(amp, 0.0025 * sr / 64)
    fg = np.interp(gt, t, f0)
    s = 2j * np.pi

    def tract(f):
        z = np.ones(f.shape, complex)
        for k in range(4):
            z = z * form[k] ** 2 / (form[k] ** 2 - f**2 + 1j * BANDS[k] * f)
        return z * (1.0 + (f / 3800.0) ** 2) ** 0.5

    ph = np.exp(s * (np.cumsum(f0) - f0[0]) / sr)
    z = np.ones(n, complex)
    x = np.zeros(n)
    for h in range(1, int(min(9000.0, 0.45 * sr) / fg.max()) + 1):
        z *= ph
        g = tract(h * fg) * amp / h**1.1
        x += (z * (np.interp(t, gt, g.real) + 1j * np.interp(t, gt, g.imag))).imag
    x *= 0.25 / np.sqrt(np.mean(x[np.interp(t, gt, amp) > 0.5] ** 2))
    x = signal.resample_poly(x, 2, 1)
    sr, n = out_sr, x.size
    t = np.arange(n) / sr
    rng = np.random.default_rng(seed + 2)
    hiss = signal.sosfilt(signal.butter(2, [900, 6500], "bandpass", fs=sr, output="sos"), rng.standard_normal(n))
    hiss /= hiss.std()
    noise = np.interp(t, gt, amp) * 0.0035  # 气声
    for v in notes:
        if v["join"] == "breath":
            q = (t > v["start"] - 0.30) & (t < v["start"] - 0.03)
            u = (t[q] - v["start"] + 0.30) / 0.27
            noise[q] = np.maximum(noise[q], 0.02 * np.sin(np.pi * u) ** 1.5)
        elif v["join"] == "unvoiced":
            q = (t > v["start"] - 0.075) & (t < v["start"] + 0.004)
            u = (t[q] - v["start"] + 0.075) / 0.079
            noise[q] = np.maximum(noise[q], 0.05 * np.sin(np.pi * u))
    x += hiss * noise
    return {"x": np.stack([x, 0.92 * x], axis=1), "cents": c, "sr": out_sr // 2}


def synth_case(sex: str, seed: int, sr: int, key: str, scale: str, seconds: float) -> dict:
    """一段合成人声：注入过的信号、该有的音高、注入后的音高、音符表。"""
    rng = np.random.default_rng(seed)
    lo, hi = (45, 62) if sex == "male" else (57, 76)
    notes = make_notes(rng, key, scale, lo, hi, seconds)
    inject(notes, rng)
    bad, good = sing(notes, sr, seconds, sex, seed), sing(notes, sr, seconds, sex, seed, injected=False, audio=False)
    times = np.arange(0, seconds, HOP)
    ts = np.arange(bad["cents"].size) / bad["sr"]
    return {"name": f"{'男声' if sex == 'male' else '女声'}{seed}", "x": bad["x"], "sr": sr, "key": key, "scale": scale, "times": times,
            "want": np.interp(times, ts, good["cents"]), "was": np.interp(times, ts, bad["cents"]), "notes": notes,
            "midi": [dict(start=v["start"], end=v["end"], midi=v["midi"]) for v in notes]}


# ===================================================================================== 真人声
def real_files() -> Path | None:
    for p in (common.SUNO_ROOT / "projects" / "selftest-song" / "05_stems" / "lead_vocals.wav",):
        if p.is_file():
            return p
    return None


def label_real(x, sr: int, a4: float = 440.0) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """在没动过的真人声上认出“唱得准、站得稳”的音当标注：只用频谱法，和修音的切音没有关系。"""
    times = np.arange(0, x.shape[0] / sr, HOP)
    f = probe.spectral_f0(x, sr, times)
    share = probe.harmonic_share(x, sr, times, f)
    c = probe.cents(f, a4)
    good = np.isfinite(c) & (share > 0.8)
    near = np.round(c / 100.0)
    out = []
    a = 0
    n = times.size
    while a < n:
        if not good[a]:
            a += 1
            continue
        b, miss, last = a, 0, a
        while b < n and miss <= 6:  # 容许 30 毫秒的缺口和颤音越界
            ok = good[b] and abs(c[b] - 100.0 * near[a]) < 70.0
            miss = 0 if ok else miss + 1
            last = b if ok else last
            b += 1
        seg = slice(a, last + 1)
        z = c[seg][good[seg]]
        d = (last - a) * HOP
        if d >= 0.14 and z.size > 0.85 * (last - a):
            core = z[z.size // 5: z.size - z.size // 5]
            dev = float(np.median(core)) - 100.0 * near[a]
            if abs(dev) < 12.0 and np.percentile(core, 75) - np.percentile(core, 25) < 45.0:
                s = a  # 往前找到音高开始的地方；再往前 40 毫秒都没有音高，就是断声以后的起音，用来量起音漂移
                while s > 0 and a - s < 41 and np.isfinite(c[s - 1]):
                    s -= 1
                gap = s >= 8 and a - s < 41 and not np.isfinite(c[s - 8: s]).any()
                out.append({"start": times[a], "end": times[last], "midi": int(near[a]), "dev": dev, "on": times[s] if gap else None})
        a = max(last + 1, a + 1)
    return times, c, out


def warp(x: np.ndarray, sr: int, labels: list[dict], seed: int) -> dict:
    """把跑调注入真人声：在标注的音里改播放速度（音高跟着变），别处照原速。时间轴的对应关系逐样本已知，所以标注仍然准。

    不用修音自己的变调算法来注入，免得测试和被测的东西带同样的毛病。
    """
    rng = np.random.default_rng(seed)
    notes = [dict(v, kind="准", inj=0.0, drift=0.0) for v in labels]
    inject(notes, rng)
    n = x.shape[0]
    t = np.arange(n) / sr
    inj = np.zeros(n)
    for v in notes:
        if v["inj"]:
            q = (t >= v["start"] - 0.015) & (t < v["end"] + 0.015)
            d = v["end"] - v["start"]
            inj[q] = v["inj"] + v["drift"] * (np.clip(t[q] - v["start"], 0, d) - d / 2)
    w = np.hanning(int(0.03 * sr) | 1)
    inj = signal.oaconvolve(np.pad(inj, w.size // 2, mode="edge"), w / w.sum(), mode="valid")
    out_at = np.concatenate([[0.0], np.cumsum(2 ** (-inj / 1200.0))])[:-1]  # 原来第 i 个样本落在新时间轴的哪里
    m = int(out_at[-1])
    src = np.interp(np.arange(m), out_at, np.arange(n))
    up = 4
    y = np.empty((m, x.shape[1]))
    for ch in range(x.shape[1]):
        z = signal.resample_poly(x[:, ch], up, 1, window=("kaiser", 9.0))
        p = src * up
        i = np.clip(p.astype(np.int64), 1, z.size - 3)
        u = p - i
        y0, y1, y2, y3 = z[i - 1], z[i], z[i + 1], z[i + 2]  # 四倍过采样上的三次插值
        y[:, ch] = y1 + 0.5 * u * (y2 - y0 + u * (2 * y0 - 5 * y1 + 4 * y2 - y3 + u * (3 * (y1 - y2) + y3 - y0)))
    for v in notes:
        v.update({k: float(np.interp(v[k] * sr, np.arange(n), out_at)) / sr for k in ("start", "end", "on") if v[k] is not None})
    return {"x": y, "src": src, "inj": np.interp(src, np.arange(n), inj), "notes": notes}


def real_case(path: Path, seed: int, windows=((20.0, 48.0), (52.0, 92.0), (100.0, 140.0))) -> dict | None:
    import soundfile as sf

    info = sf.info(str(path))
    parts = []
    for a, b in windows:
        z, sr = sf.read(str(path), start=int(a * info.samplerate), stop=min(int(b * info.samplerate), info.frames), always_2d=True,
                        dtype="float64")
        parts.append(z)
    x = np.concatenate(parts)
    times0, c0, labels = label_real(x, sr)
    if len(labels) < 40:
        return None
    w = warp(x, sr, labels, seed)
    times = np.arange(0, w["x"].shape[0] / sr, HOP)
    at = np.interp(times * sr, np.arange(w["src"].size), w["src"]) / sr
    ok = np.isfinite(c0)
    base = np.interp(at, times0[ok], c0[ok])
    base[~ok[np.clip(np.round(at / HOP).astype(int), 0, ok.size - 1)]] = np.nan
    was = base + np.interp(times * sr, np.arange(w["inj"].size), w["inj"])
    notes = [dict(v, vib=(0.0, 0.0), scoop=0.0, grace=0.0, fall=0.0, join="?") for v in w["notes"]]
    pcs = np.zeros(12)
    for v in labels:
        pcs[v["midi"] % 12] += v["end"] - v["start"]
    return {"name": f"真人声{seed}", "x": w["x"], "sr": sr, "times": times, "want": base, "was": was, "notes": notes, "pcs": pcs, "clean": x,
            "midi": [dict(start=v["start"], end=v["end"], midi=v["midi"]) for v in notes], "real": True}


def best_key(pcs: np.ndarray) -> tuple[str, str]:
    """按唱过的音找调：调外时长最少的自然大小调，平手按主音时长挑。"""
    best = None
    for scale in ("major", "minor"):
        for k in ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"):
            r = fx.KEYS[k]
            out = sum(pcs[p] for p in range(12) if (p - r) % 12 not in fx.SCALES[scale])
            s = (round(out, 3), -pcs[r])
            if best is None or s < best[0]:
                best = (s, k, scale)
    return best[1], best[2]


# ===================================================================================== 指标
def vib_depth(c: np.ndarray, t: np.ndarray, rate: float) -> float:
    """在已知速度上拟合颤音（连同二次的慢变化），返回幅度（音分）。"""
    ok = np.isfinite(c)
    if ok.sum() < 20:
        return float("nan")
    u = t[ok] - t[ok].mean()
    a = np.stack([np.ones(u.size), u, u**2, np.sin(2 * np.pi * rate * u), np.cos(2 * np.pi * rate * u)], axis=1)
    k = np.linalg.lstsq(a, c[ok], rcond=None)[0]
    return float(math.hypot(k[3], k[4]))


def onset_shift(x: np.ndarray, y: np.ndarray, sr: int, at: float) -> float:
    """起点附近的响度包络前后挪了多少毫秒（y 比 x 晚为正）。"""
    k = np.hanning(int(0.024 * sr) | 1)  # 半高宽 12 毫秒，盖过一个基音周期；再窄会把周期的起伏当成起点
    h = k.size // 2
    a, b = int((at - 0.07) * sr) - h, int((at + 0.09) * sr) + h
    if a < 0 or b > min(x.shape[0], y.shape[0]):
        return float("nan")
    e = []
    for v in (x, y):
        # 用 valid：窗口两头要是截断，会冒出一个两边位置一样的假起落，盖过真的起点，怎么量都是 0
        z = np.sqrt(np.convolve(v[a:b].mean(axis=1) ** 2, k / k.sum(), "valid"))[:: max(1, sr // 8000)]
        e.append(np.diff(z))
    fs = sr / max(1, sr // 8000)
    if np.abs(e[0]).max() < 1e-6:
        return float("nan")
    r = np.correlate(e[1] - e[1].mean(), e[0] - e[0].mean(), "full")
    mid, span = e[0].size - 1, int(0.02 * fs)
    z = r[mid - span: mid + span + 1]
    i = int(z.argmax())
    if 0 < i < z.size - 1:
        den = z[i - 1] - 2 * z[i] + z[i + 1]
        i = i + (0.5 * (z[i - 1] - z[i + 1]) / den if den < 0 else 0.0)
    return 1000.0 * (i - span) / fs


def score(case: dict, y: np.ndarray) -> dict:
    """一段的逐音结果：离该唱的音多少（err）、挪了多少（moved）、颤音前后、起音。"""
    sr, t = case["sr"], case["times"]
    got = probe.cents(probe.spectral_f0(y, sr, t))
    rows = []
    for v in case["notes"]:
        d = v["end"] - v["start"]
        lead = 0.13 if v["scoop"] else 0.09 if v["grace"] else 0.035
        q = (t >= v["start"] + min(lead, 0.4 * d)) & (t < v["end"] - (0.13 if v["fall"] else min(0.035, 0.25 * d)))
        e, m = got[q] - case["want"][q], got[q] - case["was"][q]
        ok = np.isfinite(e)
        r = {"kind": v["kind"], "inj": v["inj"], "dur": d, "start": v["start"], "midi": v["midi"], "dev": v["dev"], "seen": float(ok.mean()) if ok.size else 0.0}
        if ok.sum() >= 5:
            # 该唱的音 = 标称的半音；want 里带着歌手自己的几音分偏差，减掉
            r["err"] = float(np.median(e[ok])) + v["dev"]
            r["moved"] = float(np.median(m[ok]))
            r["frames"], r["frames_moved"] = int(ok.sum()), int((np.abs(m[ok]) > MOVED).sum())
            if v["vib"][0]:
                w = (t >= v["start"] + 0.3) & (t < v["end"] - 0.07)
                if (w & np.isfinite(got)).sum() * HOP > 0.33:
                    r["vib"] = (vib_depth(case["was"][w], t[w], v["vib"][1]), vib_depth(got[w], t[w], v["vib"][1]))
        at = v["start"] if v["join"] in ("breath", "unvoiced") else v.get("on")
        r["onset_ms"] = None if at is None else onset_shift(case["x"], y, sr, at)
        rows.append(r)
    return {"rows": rows}


def summary(rows: list[dict]) -> dict:
    """把逐音结果汇总成一行指标。"""
    ok = [r for r in rows if "err" in r]

    def rate(sel, f):
        z = [f(r) for r in ok if sel(r)]
        return (float(np.mean(z)), len(z)) if z else (None, 0)

    out = {"音符": len(rows), "量到": len(ok)}
    for name, ks in (("±25", ("+25", "-25")), ("±50", ("+50", "-50")), ("±100", ("+100", "-100")), ("±35漂", ("+35漂", "-35漂"))):
        out[f"修好 {name}"] = rate(lambda r, ks=ks: r["kind"] in ks, lambda r: abs(r["err"]) <= FIXED)
    good = [r for r in ok if r["kind"] == "准"]
    out["误动 整音"] = rate(lambda r: r["kind"] == "准", lambda r: abs(r["moved"]) > MOVED)
    fr = sum(r["frames"] for r in good)
    out["误动 逐帧"] = (sum(r["frames_moved"] for r in good) / fr if fr else None, fr)
    out["故意的保留"] = rate(lambda r: "200" in r["kind"], lambda r: abs(r["moved"]) <= MOVED)
    v = np.array([r["vib"][1] / r["vib"][0] for r in ok if r.get("vib") and r["vib"][0] > 12])
    out["颤音深度比"] = [round(float(q), 3) for q in np.percentile(v, [5, 50, 95])] if v.size else None
    on = np.array([abs(r["onset_ms"]) for r in rows if r.get("onset_ms") is not None and math.isfinite(r["onset_ms"])])
    out["起音漂移 ms"] = [round(float(np.percentile(on, q)), 2) for q in (50, 95, 100)] if on.size else None
    out["八度错误"] = sum(abs(r["err"]) > OCTAVE for r in ok)
    out["修歪"] = sum(abs(r["err"]) > abs(r["inj"] + r["dev"]) + 10 for r in ok if "200" not in r["kind"])
    return out


_CASES: list[dict] = []
_REAL: list[dict] = []


def cases_synth() -> list[dict]:
    """两段男声、两段女声，44.1 和 48 kHz 都有；只合成一次。"""
    if not _CASES:
        spec = (("male", 11, 44100, "A", "minor"), ("male", 12, 48000, "E", "major"), ("female", 21, 48000, "C", "major"),
                ("female", 22, 44100, "D", "minor"))
        with ThreadPoolExecutor(4) as ex:
            _CASES.extend(ex.map(lambda a: synth_case(*a, 46.0), spec))
    return _CASES


def preset(name: str) -> dict:
    return {k: v for k, v in vc.defaults()["tune"][name]["params"].items()}


def f0_of(case: dict):
    """这一段的基频，只算一次。"""
    if "f0" not in case:
        case["f0"] = fx.track_f0(case["x"].mean(axis=1), case["sr"])
    return case["f0"]


def tune_with(name: str, case: dict, **more):
    """用某一档修一段，返回 (输出, 说明)。“原样”= 什么都不做，给指标表当底。"""
    if name == "原样":
        return case["x"], {}
    return fx.pitch_correct(case["x"], case["sr"], {"f0": f0_of(case), **more.pop("ctx", {})}, key=case["key"], scale=case["scale"], **{**preset(name), **more})


def cases_real() -> list[dict]:
    """真主唱注入两遍（换注入的位置）；文件不在就是空的。只做一次。"""
    p = real_files()
    if not _REAL and p:
        with ThreadPoolExecutor(2) as ex:
            _REAL.extend(c for c in ex.map(lambda s: real_case(p, s), (31, 32)) if c)
        for c in _REAL:
            c["key"], c["scale"] = best_key(c["pcs"])
    return _REAL


def grade(cases: list[dict], name: str, tuner=tune_with) -> tuple[dict, list[dict]]:
    """一档在一组素材上的指标：返回 (汇总, 逐音)。"""
    with ThreadPoolExecutor(4) as ex:
        rows = [dict(r, case=c["name"]) for c, q in zip(cases, ex.map(lambda c: score(c, tuner(name, c)[0]), cases)) for r in q["rows"]]
    return summary(rows), rows


def bench(only: str = "", json_path: str = "", tuner=tune_with, names=("原样", "natural", "polished", "hard")) -> dict:
    """打印指标表；不判。"""
    groups = {}
    if not only or "合成" in only:
        groups["合成"] = cases_synth()
    if not only or "真人" in only:
        groups["真人"] = cases_real()
    out = {}
    for g, cases in groups.items():
        for name in names if cases else ():
            t0 = time.time()
            s, rows = grade(cases, name, tuner)
            s["用时"] = round(time.time() - t0, 1)
            out[f"{g} {name}"] = {"summary": s, "rows": rows}
            print(f"\n== {g} · {name}")
            for k, v in s.items():
                print(f"  {k:<10} {v[0]:.1%}（{v[1]}）" if isinstance(v, tuple) and v[0] is not None else f"  {k:<10} {v}")
    if json_path:
        Path(json_path).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return out


# ===================================================================================== 断言
def test_probe() -> None:
    """先证明尺子本身准：在音高已知的合成人声上，频谱法的误差要小于 3 音分。"""
    for c in cases_synth():
        t = c["times"]
        got = probe.cents(probe.spectral_f0(c["x"], c["sr"], t))
        # 尺子每帧看前后约 20 毫秒，真值也按同样的窗平均：高于 150 Hz 时窗的标准差是 7 毫秒，更低的音约 11 毫秒
        short, long = (ndimage.gaussian_filter1d(c["was"], s / HOP, mode="nearest") for s in (0.007, 0.011))
        true = np.where(c["was"] > probe.cents(150.0), short, long)
        e, frames, seen = [], 0, 0
        for v in c["notes"]:
            q = (t > v["start"] + 0.05) & (t < v["end"] - 0.05)
            z = got[q] - true[q]
            frames, seen = frames + z.size, seen + int(np.isfinite(z).sum())
            e.append(z[np.isfinite(z)])
        med = np.array([abs(np.median(z)) for z in e if z.size > 5])
        z = np.abs(np.concatenate(e))
        check(f"尺子·{c['name']}：逐帧误差中位数 < 1 音分、95% < 3 音分", np.median(z) < 1.0 and np.percentile(z, 95) < 3.0,
              f"{np.median(z):.2f} / {np.percentile(z, 95):.2f}")
        check(f"尺子·{c['name']}：每个音的中位数误差都 < 3 音分", med.max() < 3.0, f"最大 {med.max():.2f}")
        late = np.concatenate([np.zeros((int(0.003 * c["sr"]), 2)), c["x"]])
        on = [onset_shift(c["x"], late, c["sr"], v["start"]) for v in c["notes"] if v["join"] in ("breath", "unvoiced")]
        check(f"尺子·{c['name']}：起点真的晚了 3 毫秒，量得出来", abs(float(np.nanmedian(on)) - 3.0) < 0.3, round(float(np.nanmedian(on)), 2))
        check(f"尺子·{c['name']}：没有八度错误，量到 95% 以上的帧", (z > 600).sum() == 0 and seen / frames > 0.95, f"{(z > 600).sum()} 帧，{seen / frames:.3f}")


# 2026-12-28 改之前的代码在同一批音上的修好率（同样的种子、同样的量法），当底线：新做法要比它高
BEFORE = {"合成": {"±25": 0.854, "±50": 0.475, "±35漂": 0.789}, "真人": {"±25": 0.722, "±50": 0.306, "±35漂": 0.765}}
_NATURAL: dict[str, list] = {}


def plan_of(case: dict, name: str = "natural", **more) -> tuple[dict, dict]:
    """某一档在一段上的计划，返回 (计划, 参数)。"""
    prm = {**preset(name), **more.pop("prm", {})}
    pcs = {(fx.KEYS[case["key"]] + i) % 12 for i in fx.SCALES[case["scale"]]}
    return tn.make_plan(case["x"], case["sr"], pcs, prm, f0=f0_of(case), **more), prm


def natural_of(group: str) -> list[tuple[dict, dict, dict, np.ndarray]]:
    """natural 在一组素材上：[(素材, 计划, 参数, 输出)]，只算一次。"""
    if group not in _NATURAL:
        def go(c):
            pl, prm = plan_of(c)
            return c, pl, prm, tn.apply(c["x"], c["sr"], pl, prm)[0]

        with ThreadPoolExecutor(4) as ex:
            _NATURAL[group] = list(ex.map(go, cases_synth() if group == "合成" else cases_real()))
    return _NATURAL[group]


def test_accept(group: str) -> None:
    """验收：注入的跑调修回来多少，有没有修坏。"""
    if not (cases_synth() if group == "合成" else cases_real()):
        skip(f"{group}：项目里没有那条 Suno 主唱，没有验收")
        return
    got = {id(c): y for c, _, _, y in natural_of(group)}
    s, _ = grade([c for c, *_ in natural_of(group)], "natural", lambda name, c: (got[id(c)], {}))
    pct = lambda k: s[k][0]  # noqa: E731
    say = {k: (round(v[0], 3), v[1]) if isinstance(v, tuple) and v[0] is not None else v for k, v in s.items()}
    check(f"{group}·natural：本来准的音被挪动超过 15 音分的不到 5%", pct("误动 整音") <= 0.05 and pct("误动 逐帧") <= 0.05, say)
    check(f"{group}·natural：故意偏 200 音分的保留 95% 以上", pct("故意的保留") >= 0.95, say["故意的保留"])
    for k, was in BEFORE[group].items():
        check(f"{group}·natural：注入 {k} 修到 20 音分内的比例高于改之前（{was:.1%}）", pct(f"修好 {k}") > was, say[f"修好 {k}"])
    check(f"{group}·natural：没有八度错误", s["八度错误"] == 0, s["八度错误"])
    check(f"{group}·natural：起音没有挪（95% 的音不到 2 毫秒）", s["起音漂移 ms"] is not None and s["起音漂移 ms"][1] < 2.0, s["起音漂移 ms"])
    if group == "合成":
        lo, _, hi = s["颤音深度比"]
        check("合成·natural：颤音深度变化不到 10%（5% 到 95% 的音）", lo >= 0.9 and hi <= 1.1, s["颤音深度比"])
    for name in ("polished", "hard"):
        s, _ = grade([c for c, *_ in natural_of(group)], name)
        ok = s["八度错误"] == 0 and s["修好 ±25"][0] >= BEFORE[group]["±25"] and s["修好 ±50"][0] >= BEFORE[group]["±50"]
        check(f"{group}·{name}：没有八度错误，修好率不低于改之前的 natural", ok, {k: s[k] for k in ("八度错误", "修好 ±25", "修好 ±50")})
        if name == "polished":
            check(f"{group}·polished：准的音不动，故意偏的留着", s["误动 整音"][0] <= 0.05 and s["故意的保留"][0] >= 0.95, (s["误动 整音"], s["故意的保留"]))


def spans(plan: dict, sr: int) -> list[tuple[int, int]]:
    """计划里要修的音占哪些样本。"""
    t, hop = plan["t"], plan["hop"]
    return [(int(t[v["lo"]] * sr), int(math.ceil((t[v["hi"] - 1] + hop) * sr)) + 1) for v in plan["notes"] if v["fix"]]


def test_untouched(only: str) -> None:
    """没修的地方逐样本等于原来；修的那一段两头是慢慢换过去的；每次断声以后修正从零开始。"""
    for group in (only,):
        for c, pl, _, y in natural_of(group) if group == "合成" or cases_real() else ():
            x, sr = c["x"], c["sr"]
            free = np.ones(x.shape[0], bool)
            for a, b in spans(pl, sr):
                free[a:b] = False
            n = sum(v["fix"] for v in pl["notes"])
            check(f"没标记的地方逐样本不变·{c['name']}：{n} 个音以外", n > 5 and np.array_equal(x[free], y[free]) and not np.array_equal(x, y), f"{np.abs(x - y)[free].max():.2g}")
            d = np.abs(y - x).max(axis=1)
            hit = np.flatnonzero(d > 0)
            runs = np.split(hit, np.flatnonzero(np.diff(hit) > int(0.004 * sr)) + 1)
            m, worst = int(0.0015 * sr), 0.0
            for r in runs:
                if r.size > 12 * m:
                    body = np.sqrt(np.mean(d[r[0]: r[-1] + 1] ** 2))
                    worst = max(worst, *(float(np.sqrt(np.mean(z**2)) / body) for z in (d[r[0]: r[0] + m], d[r[-1] - m: r[-1] + 1])))
            check(f"修的那一段两头是慢慢换过去的·{c['name']}（头尾 1.5 毫秒的改动不到中间的一成）", 0 < worst < 0.1, round(worst, 3))
    if only != "合成":
        return
    first, full = [], []
    for c, pl, prm, _ in natural_of("合成"):
        for q in tn._groups(pl["notes"]):
            a, v = q[0]["lo"], q[0]
            if v["end"] - v["start"] > 0.2:
                first.append(abs(pl["applied"][a + 1] / v["shift"]))
                full.append(pl["applied"][a + round(0.07 / pl["hop"])] / v["shift"])
    check("每一组修正都从零开始，70 毫秒以内到位", len(first) > 20 and np.percentile(first, 90) < 0.35 and np.median(full) > 0.9, (len(first), np.round(np.percentile(first, [50, 90]), 2), round(float(np.median(full)), 2)))


def test_redo() -> None:
    """修前核对、修后复测：挪错的音退回，声音也真的还原；基频认偏了、叠着别的声部的音不修。"""
    from unittest.mock import patch

    c = cases_synth()[0]
    x, sr = c["x"], c["sr"]
    pl, prm = plan_of(c)
    bad = {v["no"] for v in [v for v in pl["notes"] if v["fix"]][1::2][:5]}
    real, rounds = tn.render, []

    def broken(x, sr, plan, prm, cfg):  # 每一轮弄坏一个点了名的音（高了 51 音分），要好几轮才退得完
        y, stat = real(x, sr, plan, prm, cfg)
        v = next((v for v in plan["notes"] if v["fix"] and v["no"] in bad), None)
        rounds.append(v)
        if v:
            a, b = int(plan["t"][v["lo"]] * sr), int(plan["t"][v["hi"] - 1] * sr)
            y[a:b] = np.interp(a + np.arange(b - a) * 1.03, np.arange(x.shape[0]), x[:, 0])[:, None]
        return y, stat

    with patch.object(tn, "render", broken):
        y, stat = tn.apply(x, sr, pl, prm)
    clean = real(x, sr, pl, prm, tn.config())[0]
    back = {v["no"] for v in pl["notes"] if v["code"] == "退回"}
    check("修完复测：挪错的音退回，一轮退不完就接着退，输出里也真的还原了", len(bad) == 5 and back == bad and stat["reverted"] == 5 and stat["fixed"] > 5 and np.array_equal(y, clean), (sorted(bad), sorted(back), len(rounds), int((y != clean).sum())))

    v = next(v for v in c["notes"] if v["kind"] == "准" and v["end"] - v["start"] > 0.4 and v["join"] in ("breath", "unvoiced"))
    q = (c["times"] >= v["start"]) & (c["times"] < v["end"])
    at = lambda plan: next(w for w in plan["notes"] if min(w["end"], v["end"]) - max(w["start"], v["start"]) > 0.6 * (v["end"] - v["start"]))  # noqa: E731
    t, f, conf = f0_of(c)
    off = {**c, "f0": (t, np.where(q, f * 2.0 ** (45 / 1200), f), conf)}
    w = at(plan_of(off)[0])
    check("修前核对：基频认高了 45 音分的准音，频谱法说它是准的，不修", not w["fix"] and w["code"] == "存疑" and "频谱法" in w["why"], w["why"])
    n = np.arange(x.shape[0]) / sr
    hz = 440.0 * 2.0 ** ((v["midi"] - 69 + 0.4) / 12.0)
    up = sum(np.sin(2 * np.pi * k * hz * n) / k for k in range(1, 12))
    fifth = sum(np.sin(2 * np.pi * k * hz * 1.5 * n + k) / k for k in range(1, 12))
    on = ((n >= v["start"]) & (n < v["end"])).astype(float)
    on = np.convolve(on, np.ones(int(0.01 * sr)) / int(0.01 * sr), "same")
    level = float(np.sqrt(np.mean(x[(n >= v["start"]) & (n < v["end"])] ** 2)))
    for name, other, want in (("只有一个声音", 0.0, True), ("叠着高五度、低 3 dB 的另一个声部", 0.7, False)):  # 五度叠上去，基频跟踪会认低一个八度，而且很有把握
        z = x * (1 - on)[:, None] + (level * on * (up + other * fifth) / up.std())[:, None]
        w = at(plan_of({k: u for k, u in c.items() if k != "f0"} | {"x": z})[0])
        check(f"修前核对：偏高 40 音分的音，{name}，{'修' if want else '不修'}", w["fix"] == want and (want or w["code"] == "存疑"), (w["code"], w["why"]))


def test_centre() -> None:
    """音中心：汉宁窗加权中位数要比原来的“中间六成取中位数”准，才值得换。切音的边界给正负 30 毫秒的误差。"""
    rng = np.random.default_rng(5)
    a, b = [], []
    for c in cases_synth():
        t, f, conf = f0_of(c)
        z = 69.0 + 12.0 * np.log2(np.where(conf >= 0.75, f, np.nan) / 440.0)
        for v in c["notes"]:
            i, j = (int(round((v[k] + rng.uniform(-0.03, 0.03)) / HOP)) for k in ("start", "end"))
            q = z[i:j]
            ok = np.isfinite(q)
            if v["end"] - v["start"] < 0.15 or ok.sum() < 0.8 * (j - i):
                continue
            q = np.interp(np.arange(q.size), np.flatnonzero(ok), q[ok])
            true, m = (100 * v["midi"] + v["dev"] + v["inj"] - 6900) / 100 + 69, max(1, q.size // 5)
            a.append(100 * abs(tn.centre(q, ok) - true))
            b.append(100 * abs(float(np.median(q[m: q.size - m])) - true))
    p = lambda e: tuple(round(float(np.percentile(e, k)), 2) for k in (50, 90, 95))  # noqa: E731
    check(f"音中心：汉宁窗加权中位数比中间六成的中位数准（{len(a)} 个音，50/90/95% 误差）", p(a)[1] < p(b)[1] and p(a)[2] < p(b)[2] and p(a)[0] <= p(b)[0] + 0.05, (p(a), p(b)))


def test_segment() -> None:
    """切音：新的切法给出的音中心，错得多的要比原来的状态机少一半以上。"""
    bad = {"新": 0, "旧": 0}
    n = 0
    for c in cases_synth():
        t, f, conf = f0_of(c)
        f = np.where(conf >= 0.75, f, np.nan)
        new = [(v["start"], v["end"], v["centre"]) for v in tn.segment(t, tn.fix_octaves(c["x"], c["sr"], t, f)[0], tn.onset_strength(c["x"], c["sr"], HOP, t.size))]
        old = [(t[v["start"]], t[v["end"] - 1] + HOP, v["target"] - v["offset_cents"] / 100) for v in fx.pitch_curve(t, f, c["key"], c["scale"])[1]]
        for v in c["notes"]:
            if v["end"] - v["start"] < 0.15:
                continue
            n += 1
            true = 69 + (100 * v["midi"] + v["dev"] + v["inj"] - 6900) / 100
            for k, z in (("新", new), ("旧", old)):
                got = max(z, key=lambda q: min(q[1], v["end"]) - max(q[0], v["start"]))
                bad[k] += abs(got[2] - true) > 0.15
    check(f"切音：音中心错 15 音分以上的，新的不到旧的一半（{n} 个音）", bad["新"] < 0.5 * bad["旧"], bad)
    pl = natural_of("合成")[0][1]
    check("切出来的音按时间排好、不重叠、八成以上的帧有基频", all(u["b"] <= v["a"] for u, v in zip(pl["notes"][:-1], pl["notes"][1:])) and all(np.isfinite(pl["f0"][v["a"]: v["b"]]).mean() > 0.8 for v in pl["notes"]))


def test_octave() -> None:
    """基频认错倍数（一半、三分之一、两倍）的帧要能改回来，本来对的不动。"""
    for c in cases_synth()[1:3]:
        t, f, conf = f0_of(c)
        f = np.where(conf >= 0.75, f, np.nan)
        same, k = tn.fix_octaves(c["x"], c["sr"], t, f)
        check(f"倍数核对·{c['name']}：本来认对的不动", k <= 0.01 * np.isfinite(f).sum(), k)
        for r in (0.5, 1 / 3, 2.0):
            wrong = np.where(f * r >= 65, f * r, np.nan)  # 跟踪器最低只给到 65 Hz
            got, _ = tn.fix_octaves(c["x"], c["sr"], t, wrong)
            ok = np.isfinite(wrong)
            back = np.mean(np.abs(1200 * np.log2(got[ok] / f[ok])) < 50)
            check(f"倍数核对·{c['name']}：全认成 {r:.2g} 倍，九成以上改得回来", back > 0.9, round(float(back), 3))


def _hand(spec: list[tuple[float, float]], gap: float = 0.0) -> tuple[list[dict], np.ndarray]:
    """手写几个音：[(音高 半音, 时长)] → (音符, 逐帧音高)。"""
    notes, c, t = [], [], 0.0
    for k, d in spec:
        n = int(round(d / HOP))
        a = len(c)
        c += [k] * n
        notes.append({"a": a, "b": a + n, "lo": a, "hi": a + n, "island": 0, "start": t, "end": t + d, "centre": k, "steady": True})
        t += d + gap
        c += [np.nan] * int(round(gap / HOP))
    return notes, np.array(c)


def test_targets() -> None:
    """目标音：旋律优先，其次可信的和弦，再是调和前后音；两可的不修。"""
    cfg, prm, major = tn.config(), preset("natural"), {0, 2, 4, 5, 7, 9, 11}

    def one(spec, chords=None, melody=None, pcs=major, i=-1):
        n, c = _hand(spec)
        tn.choose_targets(n, pcs, cfg, chords=chords, melody=melody)
        tn.decide(n, c, HOP, prm, cfg)
        return n[i]

    f_chord = lambda conf: [{"start": 0, "end": 9, "pcs": {5, 9, 0}, "confidence": conf}]  # noqa: E731
    v = one([(64.5, 0.6)])
    check("目标音：E 和 F 正中间，没有别的凭据，不修", not v["fix"] and v["code"] == "拿不准", (v["code"], v["margin"]))
    v = one([(64.5, 0.6)], f_chord(0.9))
    check("目标音：同一个音，下面是可信的 F 和弦，就修到 F", v["fix"] and v["target"] == 65 and v["shift"] > 0, (v["target"], v["shift"], v["code"]))
    v = one([(64.5, 0.6)], [{"start": 0, "end": 9, "pcs": {0, 4, 7}, "confidence": 0.9}])
    check("目标音：下面是 C 和弦，就修到 E", v["fix"] and v["target"] == 64 and v["shift"] < 0, (v["target"], v["shift"]))
    check("目标音：和弦识别不可信（0.4）就不听它的", one([(64.5, 0.6)], f_chord(0.4))["code"] == "拿不准")
    check("目标音：短音不看和弦", one([(64.5, 0.25)], f_chord(0.9))["code"] == "拿不准")
    v = one([(64.7, 0.5)], f_chord(0.9), [{"start": 0, "end": 1, "midi": 64}])
    check("目标音：有旋律就只听旋律，和弦也让开", v["fix"] and v["target"] == 64 and v["by"] == "旋律", (v["target"], v["by"]))
    v = one([(64.7, 0.5)], None, [{"start": 0, "end": 1, "midi": 52}])
    check("目标音：旋律写低一个八度也认得", v["target"] == 64, v["target"])
    v = one([(66.03, 0.5)])
    check("目标音：调外的音唱得准，不拉进调里", not v["fix"] and v["target"] == 66 and v["code"] == "够准", (v["target"], v["code"]))
    v = one([(62.35, 0.5)])
    check("目标音：调内的音偏高 35 音分，拉回七成", v["fix"] and v["target"] == 62 and abs(v["shift"] + 24.5) < 0.01, (v["target"], v["shift"]))
    v = one([(61.0, 0.4), (62.02, 0.4), (64.0, 0.4)], i=1)
    check("目标音：旁边的音不会把唱准的音带歪", v["target"] == 62 and not v["fix"], v["target"])
    v = one([(61.0, 0.5)], None, [{"start": 0, "end": 1, "midi": 62}])
    check("目标音：有旋律时，差一整个半音也敢修", v["fix"] and abs(v["shift"] - 70) < 0.01, (v["shift"], v["code"]))


def test_bend() -> None:
    """有方向、落点准的小弯音不修；一直偏着的、滑完没落准的照修。"""
    cfg, prm = tn.config(), preset("natural")

    def one(z):
        n, c = _hand([(62.0, z.size * HOP)])
        c[:] = z
        n[0]["centre"] = tn.centre(z, np.ones(z.size, bool))
        tn.choose_targets(n, {0, 2, 4, 5, 7, 9, 11}, cfg)
        tn.decide(n, c, HOP, prm, cfg)
        return n[0]

    k = np.arange(160)
    slide = 62.0 - 0.9 * np.clip(1 - k / 120, 0, 1)
    v = one(slide)
    check("小弯音：慢慢滑上来、最后落准，不修", v["code"] == "弯音" and abs(v["dev"]) > prm["tolerance_cents"], (v["code"], round(v["dev"], 1)))
    v = one(slide - 0.18)
    check("小弯音：滑完还低 18 音分，照修", v["fix"], (v["code"], round(v["dev"], 1)))
    v = one(np.full(160, 61.72) + 0.4 * np.sin(2 * np.pi * 5.5 * k * HOP))
    check("小弯音：整个音一直低 28 音分、带颤音，照修", v["fix"], (v["code"], round(v["dev"], 1)))


def write_smf(path: Path, notes: list[dict], shift: float = 0.0, transpose: int = 0) -> Path:
    """最小的标准 MIDI：一轨，120 BPM，480 ppq。"""
    ev = []
    for v in notes:
        a, b = (max(0, int(round((v[k] + shift) * 960))) for k in ("start", "end"))
        ev += [(a, 1, v["midi"] + transpose), (max(b, a + 1), 0, v["midi"] + transpose)]
    out, now = bytearray(b"\x00\xff\x51\x03\x07\xa1\x20"), 0
    for at, on, k in sorted(ev):
        d, now = at - now, at
        q = [d & 127]
        while d := d >> 7:
            q.append(d & 127 | 128)
        out += bytes(reversed(q)) + bytes([0x90 if on else 0x80, k, 80 if on else 0])
    out += b"\x00\xff\x2f\x00"
    path.write_bytes(b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + (480).to_bytes(2, "big") + b"MTrk" + len(out).to_bytes(4, "big") + bytes(out))
    return path


def test_melody(tmp: Path) -> None:
    """给了旋律 MIDI：差一整个半音的也修得回来；对不上的旋律要拒绝。"""
    c = cases_synth()[2]
    mid = write_smf(tmp / "旋律.mid", c["midi"], shift=0.12, transpose=-12)
    said = []

    def tune_in(notes):
        got, how = tt.load_melody(mid, notes)
        said.append(how)
        return got

    pl, prm = plan_of(c, melody=tune_in)
    y, _ = tn.apply(c["x"], c["sr"], pl, prm)
    s, base = summary(score(c, y)["rows"]), summary(score(c, natural_of("合成")[2][3])["rows"])
    # natural 只拉七成：±100 音分最好也剩 30，所以看挪了多少，不看进没进 20 音分
    hit = [v for v in pl["notes"] if v["fix"] and v["by"] == "旋律" and abs(v["dev"]) > 80]
    check("旋律 MIDI：早晚差 0.12 秒、低一个八度也对得上", said and "-0.12" in said[0], said)
    check("旋律 MIDI：偏了一个半音的音也敢修，方向对", len(hit) >= 5 and all(abs(v["moved"] + 0.7 * v["dev"]) < 12 for v in hit), [(round(v["dev"]), round(v["moved"])) for v in hit][:8])
    check("旋律 MIDI：±50 音分修好的比不给旋律多，准的音照样不动，故意偏两个半音的留着", s["修好 ±50"][0] > base["修好 ±50"][0] and s["误动 整音"][0] <= 0.05 and s["故意的保留"][0] >= 0.95, (s["修好 ±50"], base["修好 ±50"], s["误动 整音"], s["故意的保留"]))
    wrong = write_smf(tmp / "别的歌.mid", [dict(v, start=v["start"] * 1.7, end=v["end"] * 1.7, midi=v["midi"] + (i * 5) % 7) for i, v in enumerate(c["midi"])])
    for f, why in ((wrong, "对不上"), (tmp / "没有.mid", "没有这个旋律")):
        try:
            tt.load_melody(f, pl["notes"])
            check(f"旋律 MIDI：{f.name} 要拒绝", False, "没有报错")
        except tn.TuneError as e:
            check(f"旋律 MIDI：{f.name} 要拒绝，说清原因", why in str(e), e)


def test_table(tmp: Path) -> None:
    """逐音表：写出去读回来声音一样；改一格只影响那一个音；写错的说清第几行。"""
    c, pl, prm, y = natural_of("合成")[2]
    cfg, x, sr = tn.config(), c["x"], c["sr"]
    words = [{"text": f"词{i}", "start": v["start"], "end": v["end"]} for i, v in enumerate(c["notes"])]
    words[0]["text"] = "=1+1"
    made = f"natural {c['key']} {c['scale']}"
    f = tt.write(tmp / "tune-notes.csv", tt.rows_of(pl, made, [{"name": "Verse", "start_s": 0, "end_s": 20.0}, {"name": "Chorus", "start_s": 20.0, "end_s": 99.0}], words))
    raw = f.read_bytes()
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()
    check("逐音表：带 BOM 的 UTF-8，第一行是列名", raw[:3] == b"\xef\xbb\xbf" and lines[0].split(",") == list(tt.COLUMNS), lines[0])
    check("逐音表：段落、歌词、理由都有；会被 Excel 当公式的歌词前面垫了撇号", "Verse" in text and "Chorus" in text and "词5" in text and "够准" in text and "'=1+1" in text and not any(q.split(",")[4].startswith("=") for q in lines[1:]))

    def again(path, name="natural"):
        q, p2 = plan_of(c, name, check=False)
        say = tt.use_table(q, tt.read(path), p2, cfg, path.name)
        return q, tn.apply(x, sr, q, p2)[0], say

    def edited(name, change, enc="utf-8-sig", sep=","):
        import csv
        import io

        t = list(csv.reader(io.StringIO(text)))
        change(t)
        b = io.StringIO()
        csv.writer(b, delimiter=sep).writerows(t)
        (tmp / name).write_bytes(b.getvalue().encode(enc))
        return tmp / name

    _, z, say = again(f)
    check("逐音表：原样读回来再修，和直接修逐样本一样", np.array_equal(z, y), say)
    _, z, _ = again(edited("换编码.csv", lambda t: None, "gb18030", ";"))
    check("逐音表：GB18030 编码、分号隔开的也读得了", np.array_equal(z, y))
    col = {k: i for i, k in enumerate(tt.COLUMNS)}
    rows = [i for i, q in enumerate(lines) if i and q.split(",")[col["修不修"]] == "修"]
    alone = next(i for i in rows if i - 1 not in rows and i + 1 not in rows)
    note = next(v for v in pl["notes"] if v.get("no") == int(lines[alone].split(",")[0]))
    a, b = spans({**pl, "notes": [note]}, sr)[0]

    def put(row, key, value):
        return lambda t: t[row].__setitem__(col[key], value)

    q, z, _ = again(edited("不修.csv", put(alone, "修不修", "不修")))
    out = np.ones(x.shape[0], bool)
    out[a:b] = False
    check("改一格“不修”：那个音还原成原声，别的音和之前逐样本一样", np.array_equal(z[a:b], x[a:b]) and np.array_equal(z[out], y[out]) and not np.array_equal(y[a:b], x[a:b]))
    q, z, _ = again(edited("音分.csv", put(alone, "修正音分", "60")))
    v = next(v for v in q["notes"] if v.get("no") == note["no"])
    check("改一格“修正音分”：照写的数挪（频谱法量）", abs(v["moved"] - 60) < 5 and np.array_equal(z[out], y[out]), v.get("moved"))
    f2 = tt.write(tmp / "再来.csv", tt.rows_of(q, made, None, words))
    q2, z2, _ = again(f2)
    check("手写的音分写进新表以后，再跑一次还认得", np.array_equal(z2, z) and next(v for v in q2["notes"] if v.get("no") == note["no"])["cents"] == 60)
    near = note["target"] + (1 if note["centre"] > note["target"] else -1)
    q, z, _ = again(edited("目标.csv", put(alone, "目标音", tn.note_name(near))))
    v = next(v for v in q["notes"] if v.get("no") == note["no"])
    check("改一格“目标音”：按新的目标重算，还是拉七成", v["target"] == near and abs(v["moved"] - 0.7 * 100 * (near - note["centre"])) < 6, (v.get("moved"), near - note["centre"]))
    quiet = next(i for i, r in enumerate(lines) if i and r.split(",")[col["修不修"]] == "不修" and "够准" in r)
    q, z, _ = again(edited("点名修.csv", put(quiet, "修不修", "修")))
    check("把“够准”的音改成修：照修", next(v for v in q["notes"] if v.get("no") == int(lines[quiet].split(",")[0]))["fix"])
    q, z, say = again(edited("删行.csv", lambda t: t.pop(alone)))
    check("删掉一行：那个音不修，并写明少了哪一行", np.array_equal(z[a:b], x[a:b]) and any(str(note["no"]) in w for w in say), say)
    keep = f.read_bytes()
    tt.write(f, tt.rows_of(q, made))
    check("重新出表时，旧表改名留着", (tmp / "tune-notes.old1.csv").read_bytes() == keep)

    def swap(t):
        t[3][col["开始秒"]], t[3][col["结束秒"]] = t[3][col["结束秒"]], t[3][col["开始秒"]]

    bad = [("音名", put(4, "目标音", "H9"), ["第 5 行", "目标音"]), ("修不修", put(6, "修不修", "也许"), ["第 7 行", "修不修"]), ("不是数字", put(2, "修正音分", "一点点"), ["第 3 行", "修正音分"]),
           ("太大", put(9, "修正音分", "500"), ["第 10 行", "太大"]), ("序号重复", put(5, "序号", lines[4].split(",")[0]), ["第 6 行", "重了"]), ("时间反了", swap, ["第 4 行", "结束秒"]),
           ("缺列", lambda t: [r.pop(col["目标音"]) for r in t], ["第 1 行", "目标音"]), ("原值被改", put(8, "原值（别改）", "?"), ["第 9 行", "原值"])]
    for name, change, want in bad:
        try:
            tt.read(edited(f"错-{name}.csv", change))
            check(f"写错的表·{name}：要报错", False, "没有报错")
        except tn.TuneError as e:
            check(f"写错的表·{name}：说清第几行、什么问题", all(w in str(e) for w in want), e)
    try:
        two = edited("错-两处.csv", lambda t: (put(4, "目标音", "H9")(t), put(6, "修不修", "也许")(t)))
        tt.read(two)
        check("写错的表：两处错要一次列全", False)
    except tn.TuneError as e:
        check("写错的表：两处错一次列全", "第 5 行" in str(e) and "第 7 行" in str(e), e)
    other, _ = plan_of(cases_synth()[1], check=False)
    try:
        tt.use_table(other, tt.read(edited("别的歌.csv", lambda t: None)), prm, cfg)
        check("别的歌的表：要拒绝", False)
    except tn.TuneError as e:
        check("别的歌的表：要拒绝，说清哪一行对不上", "第 " in str(e) and "对不上" in str(e), str(e)[:80])


def test_gate() -> None:
    """只修单声部、不太湿的主唱：和声叠轨、混着伴奏的、混响很重的量出来就不修。"""
    sr, sec = 48000, 20.0
    rms = lambda z: float(np.sqrt(np.mean(z**2)))  # noqa: E731
    prm = preset("natural")

    def fit(x):
        return tn.make_plan(x, sr, set(range(12)), prm, check=False)["fit"]

    for sex, seed in (("female", 25), ("male", 15)):
        rng = np.random.default_rng(seed)
        base = make_notes(rng, "G", "major", *((45, 62) if sex == "male" else (57, 76)), sec)

        def part(up, s, base=base, sex=sex):
            r = np.random.default_rng(s)
            return sing([dict(v, midi=v["midi"] + up, dev=float(np.clip(r.normal(0, 7), -15, 15))) for v in base], sr, sec, sex, s)["x"]

        lead = part(0, seed)
        n = lead.shape[0]
        t = np.arange(n) / sr
        band = np.zeros(n)
        for i, root in enumerate((55, 60, 62, 57, 55, 60, 62, 55, 57, 60)):
            q = (t >= 2 * i) & (t < 2 * i + 2)
            for iv in (0, 4, 7, 12):
                band[q] += signal.sawtooth(2 * np.pi * 440 * 2 ** ((root + iv - 69) / 12) * t[q])
        band = signal.lfilter(*signal.butter(2, 4000 / (sr / 2)), band)
        ir = np.random.default_rng(seed + 3).standard_normal(int(1.2 * sr))
        ir *= np.exp(-6.91 * np.arange(ir.size) / ir.size)
        room = signal.oaconvolve(lead[:, 0], ir)[:n]
        who = "女声" if sex == "female" else "男声"
        f = fit(lead)
        check(f"闸门·{who}：单声部主唱，能修", f["ok"], f)
        f = fit(lead + (10 ** (-15 / 20) * rms(lead) / rms(room) * room)[:, None])
        check(f"闸门·{who}：带一点混响（低 15 dB），能修", f["ok"], f)
        f = fit(lead + part(4, seed + 50) + part(7, seed + 60))
        check(f"闸门·{who}：三个声部的和声叠轨，不修，说清原因", not f["ok"] and "主唱" in f["why"], f)
        f = fit(lead + (rms(lead) / rms(band) * band)[:, None])
        check(f"闸门·{who}：人声和伴奏一样响，不修", not f["ok"], f)
    c = synth_case("male", 102, 44100, "D", "major", 24.0)  # 这一条别的两项都过得去，只有尾音那条线挡得住
    ir = np.random.default_rng(525).standard_normal((int(2.5 * c["sr"]), 2))
    ir *= np.exp(-6.91 * np.arange(ir.shape[0]) / ir.shape[0])[:, None]
    ir[: int(0.012 * c["sr"])] = 0.0
    room = signal.oaconvolve(c["x"], ir, axes=0)[: c["x"].shape[0]]
    f = tn.make_plan(c["x"] + rms(c["x"]) / rms(room) * room, c["sr"], set(range(12)), prm, check=False)["fit"]
    check("闸门：混响和干声一样响，不修，说清是混响", not f["ok"] and "混响太重" in f["why"], f)
    for k, v in (("min_voiced_share", 1.1), ("min_agree", 1.1), ("max_tail_db", -99.0)):  # 三种原因各来一次，看说明
        f = tn.make_plan(lead, sr, set(range(12)), prm, cfg=tn.config(**{f"fit__{k}": v}), check=False)["fit"]
        check(f"闸门：不能修的原因后面都说了先拆开、去混响用哪条命令（{k}）", not f["ok"] and all(w in f["why"] for w in ("sp.py vocal-models split", "sp.py vocal-models dereverb")), f)
    d = common.SUNO_ROOT / "projects" / "selftest-song"
    for name, path, want in (("Suno 主唱", d / "05_stems" / "lead_vocals.wav", True), ("Suno 和声叠轨", d / "05_stems" / "backing_vocals.wav", False), ("整曲", next(iter(sorted((d / "04_takes").glob("*.wav"))), d / "没有"), False)):
        if not path.is_file():
            skip(f"闸门：{name}（文件不在）")
            continue
        import soundfile as sf

        z, r = sf.read(str(path), start=int(48 * 48000), stop=int(108 * 48000), always_2d=True, dtype="float64")
        f = tn.make_plan(z, r, set(range(12)), prm, check=False)["fit"]
        check(f"闸门·真素材：{name}{'能修' if want else '不修'}", f["ok"] is want, f)


def test_vote(tmp: Path) -> None:
    """两个检测器投票：对不上的音不修；没有第二个检测器照样能修。"""
    import os
    import subprocess

    c, base, prm, y = natural_of("合成")[2]
    t = base["t"]
    hz = np.exp(np.interp(t, t[np.isfinite(base["f0"])], np.log(base["f0"][np.isfinite(base["f0"])])))
    good = {"t": t, "hz": hz.copy(), "conf": np.ones(t.size)}
    fixed = [v for v in base["notes"] if v["fix"] and v["end"] - v["start"] > 0.25]
    pl, _ = plan_of(c, second=good)
    check("投票：两家一致时，和不投票修得一样", np.array_equal(tn.apply(c["x"], c["sr"], pl, prm)[0], y))
    bad = {k: v.copy() for k, v in good.items()}
    one, two, three = fixed[0], fixed[1], fixed[2]
    bad["hz"][one["a"]: one["b"]] *= 2.0
    bad["conf"][two["a"]: two["a"] + int(0.6 * (two["b"] - two["a"]))] = 0.2
    bad["hz"][three["a"]: three["a"] + 8] *= 2 ** (80 / 1200)
    pl, _ = plan_of(c, second=bad)
    z = tn.apply(c["x"], c["sr"], pl, prm)[0]
    by = {(v["a"], v["b"]): v for v in pl["notes"]}
    a, b = spans({**base, "notes": [one]}, c["sr"])[0]
    check("投票：差一个八度的音，整个不修，表里写存疑", by[one["a"], one["b"]]["code"] == "存疑" and np.array_equal(z[a:b], c["x"][a:b]), by[one["a"], one["b"]]["why"])
    check("投票：一半以上的帧没把握，整个音不修", by[two["a"], two["b"]]["code"] == "存疑", by[two["a"], two["b"]]["why"])
    v = by[three["a"], three["b"]]
    a = int(t[three["a"]] * c["sr"])
    check("投票：只有开头 40 毫秒对不上，那一小段不碰，后面照修", v["fix"] and v["lo"] == three["a"] + 8 and np.array_equal(z[a: a + int(0.038 * c["sr"])], c["x"][a: a + int(0.038 * c["sr"])]), (v["code"], v["lo"] - three["a"]))

    old = os.environ.get("SUNO_STUDIO_POST_PYTHON")
    os.environ["SUNO_STUDIO_POST_PYTHON"] = str(tmp / "没有" / "python.exe")
    try:
        got, how = tn.second_opinion(c["x"][: 2 * c["sr"]], c["sr"])
        check("投票：没装第二个检测器，跳过并写明，不报错", got is None and "跳过" in how, how)
        os.environ["SUNO_STUDIO_POST_PYTHON"] = sys.executable
        got, how = tn.second_opinion(c["x"][: 2 * c["sr"]], c["sr"])
        check("投票：环境在但缺 swift_f0，也是跳过并写明", got is None and "跳过" in how, how)
    finally:
        os.environ.pop("SUNO_STUDIO_POST_PYTHON") if old is None else os.environ.__setitem__("SUNO_STUDIO_POST_PYTHON", old)
    w = Path(_HERE) / "tune_worker.py"
    (tmp / "坏.json").write_text("{", encoding="utf-8")
    (tmp / "好.json").write_text(json.dumps({"task": "f0", "audio": str(tmp / "没有.wav"), "out": str(tmp / "o.npz")}), encoding="utf-8")
    (tmp / "版本.json").write_text(json.dumps({"task": "packages"}), encoding="utf-8")
    code = lambda j, py=sys.executable: subprocess.run([str(py), "-I", str(w), str(j)], capture_output=True).returncode  # noqa: E731
    check("投票的小脚本：任务写坏返回 2，缺包返回 3", (code(tmp / "坏.json"), code(tmp / "好.json")) == (2, 3), (code(tmp / "坏.json"), code(tmp / "好.json")))
    from studio_tools import tool

    if tool("post_python") is None or code(tmp / "版本.json", tool("post_python")) == 3:
        skip("投票：真的跑 SwiftF0（没有 .venv-post，或者里面没装 swift-f0）")
        return
    got, how = tn.second_opinion(c["x"], c["sr"])
    if got is None:
        check("投票：真的跑 SwiftF0", False, how)
        return
    ok = np.isfinite(base["f0"])
    d = 1200 * np.abs(np.interp(t, got["t"], np.log2(np.maximum(got["hz"], 1))) - np.log2(np.where(ok, base["f0"], 1)))[ok]
    check("投票：真的跑 SwiftF0，和自己的检测器九成五以上的帧差不到 50 音分", np.mean(d < 50) > 0.95, round(float(np.mean(d < 50)), 3))


def test_chain(tmp: Path) -> None:
    """接在人声链里：报告、逐音表、照表再修、整条平移以后不重复修、不能修的轨不动。"""
    from contextlib import redirect_stderr, redirect_stdout
    from unittest.mock import patch
    import io

    import post_atoms as pa

    c = small_song()
    sr = c["sr"]
    only = {a for a in pa.load_library()["atoms"] if not a.startswith("VOC.tune")}

    def run(x, **kw):
        inp = {"x": x, "sr": sr, "track": "lead_vocals", "stems": {}, "mix": None, "sections": [], "bpm": None, "notes": [], "project": None}
        return vc.process(inp, "lead_vocals", family="pop", skip=only, **kw)

    r = run(c["x"], tune="natural", key=("G", "major"), key_from="自测")
    q = r["report"]["tune_notes"]
    f = tt.write(tmp / "链.csv", r["notes_table"])
    n = summary(score(c, r["dry"])["rows"])
    check("人声链：natural 修了几个音，报告和表对得上", q["fixed"] >= 3 and sum(w["修不修"] == "修" for w in r["notes_table"]) == q["fixed"] and q["after_median_cents"] < q["before_median_cents"], {k: q[k] for k in ("fixed", "count", "before_median_cents", "after_median_cents")})
    check("人声链：准的音没有动", n["误动 整音"][0] == 0, n["误动 整音"])
    check("人声链：报告里有逐音修音一节", "## 逐音修音" in vc.render_md({"name": "x", "created": "x", **r["report"]}))
    r2 = run(c["x"], tune="natural", notes_table=tt.read(f))
    check("人声链：不给调、照表修，和原来逐样本一样", np.array_equal(r2["dry"], r["dry"]))

    # 整条偏高 33 音分：先整条平移，再按平移以后的音高逐个修，同一份偏差不能修两遍；平移没过验收被退回，就要改成逐个音修
    real_verify = pa.verify
    for keep in (True, False):
        more = ("+50", "+35漂") if keep else ()  # 平移以后还各自偏高的音，要接着修
        up = [dict(v, inj=33.0 + (v["inj"] if v["kind"] in more else 0.0), drift=0.0) for v in c["notes"]]

        def verify(step, *a, **k):  # 合成声的辅音损失卡在验收线上，过不过看运气；这里测的是后面的计划，所以平移那一步过不过由测试定
            got = real_verify(step, *a, **k)
            return dict(got, passed=keep, action="revert") if step["atom"] == "VOC.tune.global-offset" else got

        with patch.object(pa, "verify", verify):
            r3 = run(sing(up, sr, 16.0, "female", 23)["x"], tune="natural", key=("G", "major"), key_from="自测")
        how = next(s["status"] for s in r3["report"]["steps"] if s["atom"] == "VOC.tune.global-offset")
        got = probe.cents(probe.spectral_f0(r3["dry"], sr, c["times"]))
        long_ = [v for v in up if v["end"] - v["start"] > 0.35]
        left = np.array([float(np.nanmedian(got[(c["times"] > v["start"] + 0.12) & (c["times"] < v["end"] - 0.12)])) - 100 * v["midi"] - v["dev"] for v in long_])
        own = np.array([v["kind"] in more for v in long_])
        say = (how, r3["report"]["tune_notes"]["fixed"], np.round(left[~own], 1).tolist(), np.round(left[own], 1).tolist())
        if keep:
            check("人声链：整条偏高 33 音分，平移留下以后，准的音不再重复修，自己跑调的音照修", how == "run" and np.percentile(np.abs(left[~own]), 90) < 12 and own.sum() >= 2 and np.all(np.abs(left[own]) < 25), say)
        else:
            check("人声链：整条平移没过验收、被退回，就改成一个音一个音修", how == "reverted" and 5 < float(np.median(left)) < 16 and any("整条平移没有留下" in w for w in r3["report"]["notes"]), say)

    part = lambda k, s: sing([dict(v, midi=v["midi"] + k, inj=0.0, drift=0.0) for v in c["notes"]], sr, 16.0, "female", s)["x"]  # noqa: E731
    stack = c["x"] + part(4, 71) + part(7, 72)
    r4 = run(stack, tune="natural", key=("G", "major"), key_from="自测")
    check("人声链：和声叠轨点名修音也不修，原样返回，报告写明原因", np.array_equal(r4["dry"], stack) and "notes_table" not in r4 and any("主唱" in w for w in r4["report"]["notes"]), r4["report"]["notes"])

    # 命令行
    w = tmp / "主唱.wav"
    common.write_wav(w, c["x"], sr, "PCM_24")

    def cli(*a):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = vc.main([str(w), *map(str, a)])
        return code, out.getvalue() + err.getvalue()

    code, _ = cli("--tune", "natural", "--key", "G major", "--dry-run", "--out", tmp / "只看")
    check("命令行：--dry-run 出逐音表，不出声音", code == 0 and (tmp / "只看" / "tune-notes.csv").is_file() and not list((tmp / "只看").glob("*.wav")))
    bad = (tmp / "只看" / "tune-notes.csv").read_text(encoding="utf-8-sig").replace(",不修,", ",随便,", 1)
    (tmp / "坏表.csv").write_text(bad, encoding="utf-8")
    code, said = cli("--notes-table", tmp / "坏表.csv", "--out", tmp / "坏")
    check("命令行：表写错返回 2，说清第几行，不出文件", code == 2 and "行" in said and "修不修" in said and not (tmp / "坏").exists(), said[-200:])
    code, said = cli("--melody", tmp / "旋律.mid", "--out", tmp / "坏2")
    check("命令行：给了旋律没点修音，返回 2 并提醒", code == 2 and "--tune" in said, said[-200:])


# ===================================================================================== 接进混音（sp.py mix、sp.py post）
NOTE = "VOC.tune.notes"


def small_song(up: float = 0.0) -> dict:
    """人声链和混音共用的一段主唱：16 秒，G 大调，注入过跑调。只合成一次。up 是整首歌比 440 高多少音分（变过速的歌），该唱的音跟着高。"""
    if "小歌" not in _NATURAL:
        _NATURAL["小歌"] = synth_case("female", 23, 48000, "G", "major", 16.0)
    c = _NATURAL["小歌"]
    if not up:
        return c
    k = f"小歌 {up:+g}"
    if k not in _NATURAL:
        _NATURAL[k] = {**{q: v for q, v in c.items() if q != "f0"}, "x": sing([dict(v, inj=v["inj"] + up) for v in c["notes"]], c["sr"], 16.0, "female", 23)["x"], "want": c["want"] + up, "was": c["was"] + up}
    return _NATURAL[k]


def mix_song(root: Path, lead=None, late: int = 0, cut: float = 0.0, up: float = 0.0, tail: float = 0.0) -> Path:
    """写成一个项目：主唱、三个声部叠在一起的和声、鼓、贝斯、铺底；整曲里还有一层分轨里没有的主唱（低 24 dB）。
    late 是分轨比整曲晚多少个样本；cut 是主唱分轨末尾少几秒；up 是整首歌比 440 高多少音分；tail 是鼓的分轨比整曲长几秒。"""
    c = small_song(up)
    sr, x = c["sr"], c["x"] if lead is None else lead
    n = x.shape[0]
    t, rng, beat = np.arange(n) / sr, np.random.default_rng(1), np.arange(n) / sr % 0.612
    bv, f = "和声" + (f" {up:+g}" if up else ""), 2.0 ** (up / 1200)
    if bv not in _NATURAL:
        _NATURAL[bv] = 0.35 * sum(sing([dict(v, midi=v["midi"] + k, inj=up, drift=0.0) for v in c["notes"]], sr, 16.0, "female", s)["x"] for k, s in ((4, 71), (7, 72), (0, 73)))
    two = lambda z: np.stack([z, z], axis=1)  # noqa: E731
    parts = {"lead_vocals": x, "backing_vocals": _NATURAL[bv],
             "drums": two(0.5 * np.sin(2 * np.pi * 55 * beat) * np.exp(-beat / 0.08) + 0.1 * rng.standard_normal(n) * np.exp(-((t + 0.306) % 0.612) / 0.03)),
             "bass": two(0.12 * np.sin(2 * np.pi * 98 * f * t) + 0.04 * np.sin(2 * np.pi * 196 * f * t)), "synth": two(0.02 * sum(np.sin(2 * np.pi * q * f * t + i) for i, q in enumerate((196.0, 246.9, 293.7))))}
    d = root / "歌"
    for q in ("inbox", "01_analysis", "02_brief", "04_takes", "05_stems", "06_mix", "07_master", "08_delivery"):
        (d / q).mkdir(parents=True, exist_ok=True)
    common.write_wav(d / "04_takes" / "take.wav", sum(parts.values()) + 10 ** (-24 / 20) * x, sr, "PCM_24")
    for k, v in parts.items():
        v = np.concatenate([np.zeros((late, 2)), v])[:n] if late else v
        v = np.concatenate([v, np.zeros((int(tail * sr), 2))]) if tail and k == "drums" else v
        common.write_wav(d / "05_stems" / f"{k}.wav", v[: n - int(cut * sr)] if k == "lead_vocals" and cut else v, sr, "PCM_24")
    common.write_json(d / "project.json", {"name": "歌", "slug": "ge", "genre_template": "pop-mandopop", "bpm": 98, "key": "G major", "selected_take": "take.wav",
                                           "sections": [{"name": "Verse 1", "start_s": 0, "end_s": 8}, {"name": "Chorus", "start_s": 8, "end_s": 16}]})
    return d


def mix_run(proj: Path, out: Path, **kw) -> tuple[dict, object]:
    """跑一次混音，返回 (报告, 内存里的结果)。"""
    import mix_engine as me

    r = me.build(me.load_song(str(proj)), out=out, **kw)
    return r, r.get("_mixer")


def refuse(fn) -> str:
    """该拦下来的：返回报错的话；没拦是空的。崩了的写明，算没拦好，后面的检查照样跑。"""
    import mix_engine as me

    try:
        fn()
    except (tn.TuneError, me.MixError, vc.VocalError) as e:
        return str(e)
    except Exception as e:  # noqa: BLE001
        return f"崩了 {type(e).__name__}: {e}"
    return ""


def cli_of(main_, *a) -> tuple[int, str]:
    """在这个进程里跑一条命令，返回 (退出码, 打印的字)。"""
    from contextlib import redirect_stderr, redirect_stdout
    import io

    o, e = io.StringIO(), io.StringIO()
    with redirect_stdout(o), redirect_stderr(e):
        try:
            code = main_([str(v) for v in a])
        except Exception as q:  # noqa: BLE001
            code = f"崩了 {type(q).__name__}: {q}"
    return code, o.getvalue() + e.getvalue()


def change_table(src: Path, dst: Path, cells: dict) -> Path:
    """像用户那样改表：{序号: {列名: 新的值}}，存成另一张（或者原地改）。"""
    import csv
    import io

    t = list(csv.reader(io.StringIO(src.read_bytes().decode("utf-8-sig"))))
    for q in t[1:]:
        for k, v in cells.get(int(q[0]), {}).items():
            q[t[0].index(k)] = str(v)
    b = io.StringIO()
    csv.writer(b).writerows(t)
    dst.write_bytes(b.getvalue().encode("utf-8-sig"))
    return dst


def three(table: Path) -> dict:
    """挑三个旁边都没在修的音各改一格：一个修的改成不修，一个改目标音，一个“够准”的改成修。"""
    rows, out, used = tt.read(table), {}, set()
    for k in ("不修", "目标音", "修"):
        for i in range(1, len(rows) - 1):
            r = rows[i]
            if r["fix"] == (k == "修") or rows[i - 1]["fix"] or rows[i + 1]["fix"] or used & {i - 1, i, i + 1}:
                continue
            used |= {i - 1, i, i + 1}
            name, off = (r["sung"].split() + ["0"])[:2]
            out[r["no"]] = {"修不修": k} if k != "目标音" else {k: tn.note_name(r["target"] + (1 if tt.parse_note(name) + float(off) / 100 > r["target"] else -1))}
            break
    return out


def test_mix(tmp: Path) -> None:
    """混音里修音：点名就出表；照改过的表再跑，只有改过的那几个音变；拿计划重跑一样；表没了要说。"""
    import shutil

    import mix_engine as me
    import yaml

    c, sr = small_song(), small_song()["sr"]
    proj = mix_song(tmp)
    r1, m1 = mix_run(proj, tmp / "一", auto=False, want=[NOTE])
    rep, a, f1, q = r1["_rep"], m1.out["lead_vocals"], tmp / "一" / "tune-notes.csv", r1["tune_notes"]
    text = (tmp / "一" / "mix-report.md").read_text(encoding="utf-8")
    fixed = [r["no"] for r in tt.read(f1) if r["fix"]]
    check("混音：点名修音，表写在输出目录里，修了几个和表对得上，报告写着表在哪、改完怎么再跑", q["fixed"] >= 5 and len(fixed) == q["fixed"] and Path(q["file"]) == f1 and all(w in text for w in ("## 逐音修音", str(f1), f'sp.py mix "{proj.resolve()}" --plan "{tmp / "一" / "mix-plan.yaml"}" --notes-table')), (q, text[text.find("## 逐音修音"):][:700]))
    s = summary(score(c, a.astype(np.float64))["rows"])
    check("混音：准的音没动，跑调的修回来了", s["误动 整音"][0] == 0 and s["修好 ±25"][0] >= 0.8, (s["误动 整音"], s["修好 ±25"]))
    b = m1.steps["backing_vocals"]
    check("混音：和声叠轨照规矩不修，声音没动，报告写明原因", not any(v["status"] in ("run", "halved") for v in b) and np.array_equal(m1.out["backing_vocals"], m1.song["stems"]["backing_vocals"]) and any("backing_vocals：没有修" in w and "主唱" in w for w in q["said"]), (b, q["said"]))
    check("混音：以原整曲为底时，写明修过的音下面还留着一点原声", any("留着一层很轻的原声" in w and "rebuild" in w for w in q["said"]), q["said"])
    r, m = mix_run(proj, tmp / "重混", auto=False, want=[NOTE], mode="rebuild", rep=rep)
    x = m.song["stems"]["lead_vocals"]
    like = lambda z: float(common.db(abs(np.vdot(z.astype(np.float64), x)) / np.vdot(x, x)))  # z 里有多少原来的主唱  # noqa: E731
    base = like(sum(v for k, v in m.song["stems"].items() if k != "lead_vocals"))  # 别的分轨里本来就有的（和声里有一条和主唱同音）
    left = [like(z.premaster[: x.shape[0]] - z.out["lead_vocals"]) for z in (m1, m)]
    check("混音：量一下也是这样：以原整曲为底时，底下还剩一层 −24 dB 的原声；rebuild 里不比别的分轨本来就有的多", abs(left[0] + 24) < 1.5 and left[0] > base + 12 and abs(left[1] - base) < 0.1, (left, base))
    check("混音：rebuild 时修出来的主唱一样，也不再提留着原声", np.array_equal(m.out["lead_vocals"], a) and not any("留着一层" in w for w in r["tune_notes"]["said"]), r["tune_notes"]["said"])

    # 改三格再跑
    cells = three(f1)
    t2 = change_table(f1, tmp / "改过的表.csv", cells)
    r2, m2 = mix_run(proj, tmp / "二", plan_path=tmp / "一" / "mix-plan.yaml", notes_table=t2, rep=rep)
    b = m2.out["lead_vocals"]
    pick = [next(v for v in m2.tune["plan"]["notes"] if v.get("no") == no) for no in cells]
    free, hit = np.ones(a.shape[0], bool), []
    for v in pick:
        u, w = spans({**m2.tune["plan"], "notes": [dict(v, fix=True)]}, sr)[0]
        free[u:w] = False
        hit.append(not np.array_equal(a[u:w], b[u:w]))
    check(f"混音：表里改三格（{'；'.join(k + ' ' + v for d in cells.values() for k, v in d.items())}）再跑，只有那三个音变了", len(cells) == 3 and all(hit) and np.array_equal(a[free], b[free]), (cells, hit, int(np.any(a[free] != b[free], axis=1).sum())))
    p, z = m1.premaster[: a.shape[0]], m2.premaster[: a.shape[0]]
    check("混音：三个音以外，整个混音也逐样本不变", np.array_equal(p[free], z[free]) and not np.array_equal(p, z))
    u, w = spans({**m2.tune["plan"], "notes": [dict(pick[0], fix=True)]}, sr)[0]
    check("混音：改成“不修”的那个音还原成分轨里的原声", np.array_equal(b[u:w], m2.song["stems"]["lead_vocals"][u:w]))
    p2 = tmp / "二" / "mix-plan.yaml"
    d = yaml.safe_load(p2.read_text(encoding="utf-8"))["tune"]
    check("混音：照哪张表写进计划（完整路径和校验值）", d["notes_table"] == str(t2) and d["sha256"] == common.sha256_file(t2), d)
    r3, m3 = mix_run(proj, tmp / "三", plan_path=p2, rep=rep)
    check("混音：拿这份计划重跑，结果逐样本一样", np.array_equal(m3.out["lead_vocals"], b) and np.array_equal(m3.premaster, m2.premaster) and r3["tune_notes"]["notes_table"] == str(t2))
    row = next(v for v in m2.steps["lead_vocals"] if v["atom"] == NOTE)
    check("混音：REAPER 工程里先处理好的主唱，照的也是这张表", np.array_equal(np.asarray(me._replay(m2.song["stems"]["lead_vocals"], sr, [row], m2, "lead_vocals"), dtype=np.float32), b))
    t2.unlink()
    said = refuse(lambda: mix_run(proj, tmp / "四", plan_path=p2, rep=rep))
    check("混音：计划里的表不在了，停下来说清楚，不改成自动，什么都不写", str(t2) in said and "没有改成自动" in said and not (tmp / "四").exists(), said)

    # 原地改表；finish 把上一轮搬走以后再拿计划重跑
    keep, old1 = change_table(f1, f1, cells).read_bytes(), tmp / "一" / "tune-notes.old1.csv"
    kept = lambda: old1.is_file() and old1.read_bytes() == keep  # noqa: E731
    said = [w for w in mix_run(proj, tmp / "一", want=[NOTE], auto=False, rep=rep, plan_only=True)[0]["tune_notes"]["said"] if "old1" in w]
    check("混音：在输出目录里改了表、又忘了给，旧表改名留着，并说清这次没有照它修", kept() and said and "没有照它修" in said[0], said)
    old1.unlink(missing_ok=True)
    f1.write_bytes(keep)
    r5, m5 = mix_run(proj, tmp / "一", plan_path=tmp / "一" / "mix-plan.yaml", notes_table=f1, rep=rep)
    d = yaml.safe_load((tmp / "一" / "mix-plan.yaml").read_text(encoding="utf-8"))["tune"]
    check("混音：照输出目录里那张改过的表跑，改过的留成 old1，原处换成修完重新出的，计划里的校验值跟着换",
          np.array_equal(m5.out["lead_vocals"], b) and kept() and f1.read_bytes() != keep and (d["notes_table"], d["sha256"]) == (str(f1), common.sha256_file(f1)), (d, r5["tune_notes"]["said"]))
    shutil.move(str(tmp / "一"), str(tmp / "归档"))
    (tmp / "一").mkdir()
    tt.write(f1, tt.rows_of({**m1.tune["plan"], "notes": m1.tune["plan"]["notes"][:9]}, m1.tune["stamp"]))
    r6, m6 = mix_run(proj, tmp / "五", plan_path=tmp / "归档" / "mix-plan.yaml", rep=rep)
    check("混音：上一轮整个搬走、原处又有了别的表，用计划旁边内容对得上的那张，结果一样，并写明", np.array_equal(m6.out["lead_vocals"], b) and any("计划旁边" in w for w in r6["notes"]), r6["notes"])


def test_mix_voice(tmp: Path) -> None:
    """表和人声轨对不对得上：换过分轨、别的人唱的要拦下来；分轨整体晚一点、整条平移过的，和 sp.py vocal 的表能互用。"""
    from unittest.mock import patch

    import post_atoms as pa

    c, sr = small_song(), small_song()["sr"]
    only = ",".join([s["atom"] for s in pa.load_chain("lead_vocals")["steps"] if not s["atom"].startswith("VOC.tune")] + ["SPC.*"])  # 只留修音
    voice = lambda proj, out, *a: cli_of(vc.main, proj, "--out", out, "--skip", only, *a)  # noqa: E731
    dry = lambda out: common.read_audio(next(out.glob("*_dry.wav")))[0]  # noqa: E731

    late = 1777  # 37 毫秒，不是整数帧
    proj = mix_song(tmp / "晚", late=late)
    code, said = voice(proj, tmp / "人声", "--tune", "natural")
    t1 = tmp / "人声" / "tune-notes.csv"
    cells = three(t1)
    cells[next(r["no"] for r in tt.read(t1) if r["fix"] and r["no"] not in cells)] = {"修正音分": 60}
    t2 = change_table(t1, tmp / "人声表.csv", cells)
    voice(proj, tmp / "人声2", "--notes-table", t2)
    r, m = mix_run(proj, tmp / "混", auto=False, notes_table=t2)
    got = [probe.cents(probe.spectral_f0(z.astype(np.float64), sr, c["times"] + d)) for z, d in ((dry(tmp / "人声2"), late / sr), (m.out["lead_vocals"], 0.0))]
    diff = np.abs(got[0] - got[1])
    check("混音：分轨比整曲晚 37 毫秒，照 sp.py vocal 出的表修，每个音和 vocal 修的一样（99% 的帧差不到 3 音分）", code == 0 and r["alignment"]["shifted"] == late and np.isfinite(diff).sum() > 1500 and np.nanpercentile(diff, 99) < 3, (said[-200:], r["alignment"], np.nanpercentile(diff, [50, 99, 100])))
    at = lambda f: {q["no"]: (q["start"], q["end"], q["target"], q["fix"]) for q in tt.read(f)}  # noqa: E731
    p, q = at(tmp / "人声2" / "tune-notes.csv"), at(tmp / "混" / "tune-notes.csv")
    check("混音：重新出的表写的还是分轨文件里的时间，和 vocal 出的对得上", p.keys() == q.keys() and all(abs(p[k][0] - q[k][0]) < 0.003 and p[k][2:] == q[k][2:] for k in p), [(p[k], q.get(k)) for k in p if p[k] != q.get(k)][:3])

    short = mix_song(tmp / "短", cut=0.2)
    said = refuse(lambda: mix_run(short, tmp / "短混", auto=False, notes_table=t2))
    check("混音：换过分轨、长度不一样，拦下来说清楚，什么都不写", "16.000" in said and "15.800" in said and "没有照它修" in said and not (tmp / "短混").exists(), said)
    code, said = voice(short, tmp / "短声", "--notes-table", t2)
    check("人声链：长度不一样的表也拦", code == 2 and "15.800" in said and not (tmp / "短声").exists(), said[-200:])
    other = mix_song(tmp / "别人", lead=synth_case("female", 24, sr, "G", "major", 16.0)["x"])
    said = refuse(lambda: mix_run(other, tmp / "别人混", auto=False, notes_table=t1))  # 没改过的表：只靠“唱的和表里写的对不上”拦
    check("混音：一样长、但不是这条人声的表，拦下来说清哪几行对不上，什么都不写", "对不上" in said and "表里写唱的是" in said and not (tmp / "别人混").exists(), said[:200])

    # 整条偏高 33 音分
    up = mix_song(tmp / "高", lead=sing([dict(v, inj=33.0 + (v["inj"] if v["kind"] in ("+50", "+35漂") else 0.0), drift=0.0) for v in c["notes"]], sr, 16.0, "female", 23)["x"])
    real = pa.verify

    def keep(step, *a, **k):  # 平移那一步过不过验收由测试定，见 test_chain
        got = real(step, *a, **k)
        return dict(got, passed=True) if step["atom"] == "VOC.tune.global-offset" else got

    with patch.object(pa, "verify", keep):
        voice(up, tmp / "高声", "--tune", "natural")
        f = tmp / "高声" / "tune-notes.csv"
        r, m = mix_run(up, tmp / "高混", auto=False, notes_table=f)
        whole, moved, want = next((s for s in m.steps["lead_vocals"] if s["atom"] == "VOC.tune.global-offset"), {}), tt.read(f)[0]["shift_cents"], dry(tmp / "高声")
        check("混音：vocal 出表时整条平移过，照表修也先平移同样多，声音和 vocal 的一样", moved is not None and -40 < moved < -25 and whole.get("status") == "run" and abs(whole["params"]["semitones"] * 100 - moved) < 1e-6 and np.allclose(m.out["lead_vocals"], want, atol=2e-6),
              (moved, whole.get("status"), float(np.abs(m.out["lead_vocals"] - want).max())))
        r, m = mix_run(up, tmp / "高混2", auto=False, want=[NOTE], rep=r["_rep"])
        f = tmp / "高混2" / "tune-notes.csv"
        code, said = voice(up, tmp / "高声2", "--notes-table", f)
        check("人声链：混音里没有整条平移过的表，拿到 vocal 也不平移，声音和混音里的一样", tt.read(f)[0]["shift_cents"] == 0 and code == 0 and np.allclose(m.out["lead_vocals"], dry(tmp / "高声2"), atol=2e-6), (code, said[-300:]))


def test_mix_rules(tmp: Path) -> None:
    """参数怎么配、计划怎么改；调只当提示。"""
    import os
    from unittest.mock import patch

    import mix_engine as me
    import post_atoms as pa
    import yaml

    c = small_song()
    proj = mix_song(tmp)
    r0, m0 = mix_run(proj, tmp / "没点", auto=False)
    rep, stem, p0 = r0["_rep"], m0.song["stems"]["lead_vocals"], tmp / "没点" / "mix-plan.yaml"
    load, dump = lambda p: yaml.safe_load(p.read_text(encoding="utf-8")), lambda name, d: (tmp / name).write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8") and tmp / name  # noqa: E731
    check("混音：没点名修音，计划里没有修音的事，也没有表，主唱没动", "tune" not in load(p0) and not (tmp / "没点" / "tune-notes.csv").exists() and "tune_notes" not in r0 and np.array_equal(m0.out["lead_vocals"], stem))
    look = lambda out, **kw: mix_run(proj, tmp / out, rep=rep, plan_only=True, **kw)[0]  # noqa: E731
    r = look("只看", auto=False, want=[NOTE])
    f, p1 = tmp / "只看" / "tune-notes.csv", tmp / "只看" / "mix-plan.yaml"
    check("混音：只写计划也出表，不出声音", r["tune_notes"]["planned"] and len(tt.read(f)) > 20 and not list((tmp / "只看").rglob("*.wav")))
    rows = lambda plan, k="lead_vocals": {s["atom"]: s for s in next(t for t in plan["tracks"] if t["id"] == k)["steps"]}  # noqa: E731

    r, m = mix_run(proj, tmp / "补点", plan_path=p0, notes_table=f, rep=rep)
    check("混音：旧计划里没修音，给表就只把主唱那一步打开，和声的不动", r["tune_notes"]["fixed"] >= 5 and not np.array_equal(m.out["lead_vocals"], stem) and rows(m.plan, "backing_vocals")[NOTE]["status"] == "skip", rows(m.plan, "backing_vocals")[NOTE])
    ids = list(rows(m.plan))
    check("混音：修音排在切低频、压缩前面", ids.index(NOTE) < ids.index("VOC.hpf.body") < ids.index("VOC.comp.slow-level"), ids)
    late = {k: [a for a in ids[: ids.index(NOTE)] if a.startswith(("VOC.hpf", "VOC.eq", "VOC.comp"))] if NOTE in ids else "没有这一步" for k in ("lead_vocals", "rap_vocal", "backing_vocals") for ids in [[s["atom"] for s in pa.load_chain(k)["steps"]]]}
    check("混音：主唱、说唱、和声的链里都写着修音，都排在切低频、压缩前面", not any(late.values()), late)
    d = load(p1)
    rows(d)[NOTE]["status"] = "skip"
    off = dump("关掉.yaml", d)
    r = look("关掉", plan_path=off)
    check("混音：计划里把修音改成 skip 就不修，并写明", "tune_notes" not in r and any("主唱没有修" in w for w in r["notes"]), r["notes"])
    r = look("关掉2", plan_path=off, notes_table=f)
    check("混音：计划里关着、命令行给了表，听命令行的", rows(r["_plan"])[NOTE]["status"] == "run" and r["tune_notes"]["notes_table"] == str(f))
    d = load(p1)
    rows(d)[NOTE]["params"]["strength"] = 0.5
    r = look("自己改", plan_path=dump("自己改.yaml", d), notes_table=f)
    check("混音：计划里自己改过的力度留着，照表重算，并说明和表里写的数不一样", rows(r["_plan"])[NOTE]["params"]["strength"] == 0.5 and any("力度这些参数和出表时不一样" in w for w in r["tune_notes"]["said"]), r["tune_notes"]["said"])
    (tmp / "利落.csv").write_text(f.read_bytes().decode("utf-8-sig").replace("natural G major", "polished G major"), encoding="utf-8")
    r = look("利落", auto=False, notes_table=tmp / "利落.csv")
    check("混音：表是哪一档出的，就用那一档的参数", {k: rows(r["_plan"])[NOTE]["params"][k] for k in preset("polished")} == preset("polished"), rows(r["_plan"])[NOTE]["params"])

    for name, kw, want in (("表和 --skip 一起给", dict(notes_table=f, skip=[NOTE]), "去掉一样"), ("表和 VOC.tune.light 一起给", dict(notes_table=f, want=["VOC.tune.light"]), "不能一起用"), ("表不存在", dict(notes_table=tmp / "没有.csv"), "没有这张表"),
                           ("给了旋律没点名修音", dict(melody=f), "--want"), ("旋律不存在", dict(melody=tmp / "没有.mid", want=[NOTE]), "没有这个旋律")):
        said = refuse(lambda kw=kw: look("拦", **kw))
        check(f"混音：{name}，拦下来说清楚，什么都不写", want in said and not (tmp / "拦").exists(), said)
    check("混音：计划里的 tune 写错了，说清楚", "tune 写错了" in refuse(lambda: look("拦", plan_path=dump("写错.yaml", {**load(p1), "tune": {"表": 1}}))))

    r = look("轻修", auto=False, want=["VOC.tune.light"])
    check("混音：点名 VOC.tune.light 不出逐音表，并写明", "tune_notes" not in r and any("不出逐音表" in w for w in r["notes"]), r["notes"])
    real = me.anchor_check
    with patch.object(me, "anchor_check", lambda *a: {**real(*a), "skip_tracks": ["lead_vocals"]}):  # 主唱在整曲里太小声、或者和分轨对不上时是这样
        said, r = refuse(lambda: look("拦", notes_table=f)), look("对不上", auto=False, want=[NOTE])
    check("混音：主唱在整曲里和分轨对不上、anchor 不处理它时，给了表就拦下来，只点名就写明没有修", "用不上" in said and "rebuild" in said and not (tmp / "拦").exists() and "tune_notes" not in r and any("主唱没有修" in w and "rebuild" in w for w in r["notes"]), (said, r["notes"]))

    # 旋律、第二个检测器：记进计划，重跑还在
    mid = write_smf(tmp / "旋律.mid", c["midi"])
    r = look("旋律", auto=False, want=[NOTE], melody=mid)
    r2 = look("旋律2", plan_path=tmp / "旋律" / "mix-plan.yaml")
    far = lambda f: [v["no"] for v in tt.read(f) if v["fix"] and abs(v["was"]) > 60]  # noqa: E731
    check("混音：目标音听旋律 MIDI，差一个半音的也修；拿计划重跑还听它", far(tmp / "旋律" / "tune-notes.csv") and not far(f) and (tmp / "旋律2" / "tune-notes.csv").read_bytes() == (tmp / "旋律" / "tune-notes.csv").read_bytes() and any("旋律 MIDI" in w for w in r2["tune_notes"]["said"]),
          (far(tmp / "旋律" / "tune-notes.csv"), far(f), r2["tune_notes"]["said"]))
    mid.unlink()
    said = refuse(lambda: look("拦", plan_path=tmp / "旋律" / "mix-plan.yaml"))
    check("混音：计划里的旋律不在了，停下来说清楚", "没有这个旋律" in said and "计划" in said, said)
    with patch.dict(os.environ, {"SUNO_STUDIO_POST_PYTHON": str(tmp / "没有" / "python.exe")}):
        r = look("投票", auto=False, want=[NOTE], tune_vote=True)
        r2 = look("投票2", plan_path=tmp / "投票" / "mix-plan.yaml")
    check("混音：第二个检测器没装就跳过并写明，重跑还记得要投票", all(any("跳过" in w for w in q["tune_notes"]["said"]) for q in (r, r2)), (r["tune_notes"]["said"], r2["tune_notes"]["said"]))
    if os.name == "nt":  # Windows 上别的程序开着的文件改不了名，和表正开在 Excel 里一样
        old, t3 = f.read_bytes(), change_table(f, tmp / "表3.csv", three(f))
        with f.open("rb"):
            r = look("只看", plan_path=p1, notes_table=t3)
        check("混音：表正开在 Excel 里，不动它，新表另起名字并写明", f.read_bytes() == old and Path(r["tune_notes"]["file"]).name == "tune-notes-2.csv" and any("没有动它" in w for w in r["tune_notes"]["said"]), r["tune_notes"])
    else:
        skip("混音：表正开在 Excel 里（只有 Windows 这样）")

    # 命令行
    code, said = cli_of(me.main, proj, "--no-auto", "--write-plan-only", "--notes-table", f, "--out", tmp / "行")
    check("命令行 sp.py mix：--notes-table 等于点名，屏幕上写着表在哪", code == 0 and str(tmp / "行" / "tune-notes.csv") in said, said[-300:])
    code, said = cli_of(me.main, proj, "--write-plan-only", "--notes-table", tmp / "没有.csv", "--out", tmp / "行2")
    check("命令行 sp.py mix：表不在返回 2，不出文件", code == 2 and "没有这张表" in said and not (tmp / "行2").exists(), said[-300:])
    code, said = cli_of(me.main, proj, "--key", "H 大调", "--out", tmp / "行2")
    check("命令行 sp.py mix：调写错返回 2", code == 2 and "认不出这个调" in said and not (tmp / "行2").exists(), said[-300:])

    code, said = cli_of(me.main, proj / "05_stems", "--mix", proj / "04_takes" / "take.wav", "--no-auto", "--write-plan-only", "--want", NOTE, "--key", "G major", "--out", tmp / "散轨")
    pick = lambda p: [(v["no"], v["start"], v["target"], v["fix"], v["was"]) for v in tt.read(p)]  # noqa: E731
    check("命令行 sp.py mix：只给分轨目录、没有项目，写了 --key 照样修，出的表和项目里跑的一样", code == 0 and pick(tmp / "散轨" / "tune-notes.csv") == pick(tmp / "行" / "tune-notes.csv"), said[-300:])

    # 调：和弦识别估的只当提示
    auto = f.read_bytes()
    common.write_json(proj / "project.json", {**common.read_json(proj / "project.json"), "key": None})
    (proj / "01_analysis" / "和弦").mkdir()
    common.write_json(proj / "01_analysis" / "和弦" / "chords.json", {"key": {"name": "Ab major", "tonic": "Ab", "tonic_pc": 8, "mode": "major", "corr": 0.859}, "duration_s": 16.0, "chords": []})
    hint = "和弦识别估的调是 Ab major"
    k, how = vc.project_key(proj, 16.0)
    check("调：读得出 chords.json 里的调名，但只当提示，不拿来修音", k is None and hint in how and "没有用来修音" in how and '--key "Ab major"' in how, (k, how))
    k, how = vc.project_key(proj, 180.0)
    check("调：时长对不上的 chords.json 是别的歌的，不提它的调", k is None and "Ab major" not in how and "对不上" in how, how)
    r, m = mix_run(proj, tmp / "没调", auto=False, want=[NOTE], rep=rep)
    check("混音：没写调就不修，报告里写着和弦识别估的调", "tune_notes" not in r and np.array_equal(m.out["lead_vocals"], stem) and hint in (tmp / "没调" / "mix-report.md").read_text(encoding="utf-8"), r["notes"])
    look("给调", auto=False, want=[NOTE], key=("G", "major"))
    check("混音：用 --key 给了调就修，出的表和项目里写着调时一样", (tmp / "给调" / "tune-notes.csv").read_bytes() == auto)
    r = look("表里的调", auto=False, notes_table=f)
    check("混音：没写调、给了表，就用出表时的调", r["key"] == "G major" and rows(r["_plan"])[NOTE]["params"]["key"] == "G", r["key"])
    code, said = cli_of(vc.main, proj, "--tune", "natural", "--dry-run", "--out", tmp / "人声")
    check("人声链：没写调就不修，报告里写着和弦识别估的调", code == 0 and not (tmp / "人声" / "tune-notes.csv").exists() and hint in (tmp / "人声" / "vocal-report.md").read_text(encoding="utf-8"), said[-300:])


def test_mix_hard(tmp: Path) -> None:
    """硬修音在混音里也出表；表原样拿回来时换成逐音那一步做，声音一样。"""
    proj, hard = mix_song(tmp), "VOC.tune.hard"
    r1, m1 = mix_run(proj, tmp / "一", auto=False, want=[hard])
    t = tt.read(tmp / "一" / "tune-notes.csv")
    check("混音：点名硬修音也出表，表里的音都修", r1["tune_notes"]["preset"] == t[0]["preset"] == "hard" and len(t) > 20 and all(v["fix"] for v in t), r1["tune_notes"])
    _, m2 = mix_run(proj, tmp / "二", plan_path=tmp / "一" / "mix-plan.yaml", notes_table=tmp / "一" / "tune-notes.csv", rep=r1["_rep"])
    how = {s["atom"]: s["status"] for t in m2.plan["tracks"] if t["id"] == "lead_vocals" for s in t["steps"] if s["atom"] in (NOTE, hard)}
    check("混音：硬修音的表原样拿回来，换成逐音那一步做、原来那一步关掉，声音逐样本一样", how == {NOTE: "run", hard: "skip"} and np.array_equal(m1.out["lead_vocals"], m2.out["lead_vocals"]), how)


def test_mix_post(tmp: Path) -> None:
    """sp.py post：表和参数传得到混音里；报告里写着表；用不上、不存在的先拦。"""
    from unittest.mock import patch

    import post_run

    c = small_song()
    proj = mix_song(tmp)
    r, _ = mix_run(proj, tmp / "看", auto=False, want=[NOTE], plan_only=True)
    f, plan = tmp / "看" / "tune-notes.csv", tmp / "看" / "mix-plan.yaml"
    t2 = change_table(f, tmp / "改过.csv", three(f))
    code, said = cli_of(post_run.main, proj, "--notes-table", tmp / "没有.csv", "--upgrade", "--out", tmp / "拦")
    check("后期：表不在返回 2，升级和母带都还没开始", code == 2 and "没有这张表" in said and "伴奏升级 …" not in said and not (tmp / "拦").exists(), said[-300:])
    code, said = cli_of(post_run.main, proj, "--mode", "master-only", "--notes-table", t2, "--out", tmp / "拦")
    check("后期：只做母带时给表，返回 2 并说明用不上", code == 2 and "用不上" in said and not (tmp / "拦").exists(), said[-300:])
    code, said = cli_of(post_run.main, proj, "--dry-run", "--notes-table", t2, "--out", tmp / "先看")
    check("后期：--dry-run 出计划和表，屏幕上写着表在哪", code == 0 and str(tmp / "先看" / "mix" / "tune-notes.csv") in said and not list((tmp / "先看").rglob("*.wav")), said[-300:])
    seen, mid = {}, write_smf(tmp / "旋律.mid", c["midi"])

    class Stop(Exception):
        pass

    def spy(song, **kw):
        seen.update(kw)
        raise Stop

    with patch.object(post_run.me, "build", spy), patch.object(post_run.master_mod, "process", lambda *a, **k: {"outputs": {"master_24bit": "x"}}):
        try:
            post_run.run(str(proj), out=tmp / "截住", melody=mid, tune_vote=True, key=("G", "major"), want=[NOTE])
        except Stop:
            pass
    check("后期：旋律、投票、调原样传给混音", [seen.get(k) for k in ("melody", "tune_vote", "key", "notes_table")] == [mid, True, ("G", "major"), None], seen)
    code, said = cli_of(post_run.main, proj, "--plan", plan, "--notes-table", t2, "--out", tmp / "整套")
    d = tmp / "整套"
    _, m = mix_run(proj, tmp / "对照", plan_path=plan, notes_table=t2)
    got = common.read_audio(d / "mix" / "mix_premaster.wav")[0] if (d / "mix" / "mix_premaster.wav").is_file() else None
    check("后期：照表修，混出来的和 sp.py mix 的逐样本一样", code in (0, 1) and got is not None and np.array_equal(got, np.asarray(m.premaster[: m.song["mix_len"]], dtype=np.float32)), said[-400:])
    md, js = d / "master" / "post-report.md", common.read_json(d / "master" / "post-report.json", {}) or {}
    text = md.read_text(encoding="utf-8") if md.is_file() else ""
    check("后期：报告里有逐音修音一节，写着表在哪、怎么再跑", all(w in text for w in ("## 逐音修音", str(d / "mix" / "tune-notes.csv"), f'sp.py post "{proj.resolve()}" --plan', "--notes-table")) and (js.get("tune_notes") or {}).get("notes_table") == str(t2), text[text.find("## 逐音修音"):][:700])


# ===================================================================================== 独立复核以后补的
WHOLE_, HARD_, LIGHT_ = "VOC.tune.global-offset", "VOC.tune.hard", "VOC.tune.light"


def voice_of(target, out: Path, *a, skip_too: str = "") -> tuple[int, str]:
    """跑一次 sp.py vocal，除了修音都跳过。返回 (退出码, 打印的字)。"""
    import post_atoms as pa

    only = [s["atom"] for s in pa.load_chain("lead_vocals")["steps"] if not s["atom"].startswith("VOC.tune")] + ["SPC.*"]
    return cli_of(vc.main, target, "--out", out, "--skip", ",".join([*only, *([skip_too] if skip_too else [])]), *a)


def wav_of(out: Path, which: str = "dry") -> np.ndarray:
    """sp.py vocal 写出来的那个文件；没写就是一段静音（让检查没过，不让后面的跟着停）。"""
    f = next(out.glob(f"*_{which}.wav"), None)
    return common.read_audio(f)[0] if f else np.zeros((16 * 48000, 2))


def test_ref(tmp: Path) -> None:
    """整首歌都比 440 高 30 音分（变过速的、老录音）：人声对着伴奏修，不往 440 拉，vocal、mix、post 都一样；伴奏就在 440 附近的什么都不变。"""
    import re
    from unittest.mock import patch

    import mix_engine as me
    import post_atoms as pa
    import post_run
    import yaml

    try:
        import tune_ref
    except ImportError:
        return check("标准音：有量伴奏标准音的 tune_ref.py", False, "没有这个文件")
    c, base, sr = small_song(30.0), small_song(), small_song()["sr"]
    proj, hz = mix_song(tmp / "偏", up=30.0), 440.0 * 2 ** (30 / 1200)
    load, dump = lambda p: yaml.safe_load(p.read_text(encoding="utf-8")), lambda name, d: (tmp / name).write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8") and tmp / name  # noqa: E731
    near_hz = lambda v: abs(1200 * math.log2((v or 1.0) / hz)) < 2  # noqa: E731
    near = lambda f: near_hz(tt.read(f)[0].get("a4_hz"))  # noqa: E731

    def good(y, low=0.8):
        s = summary(score(c, np.asarray(y, dtype=np.float64))["rows"])
        return s["误动 整音"][0] == 0 and s["修好 ±25"][0] >= low, {k: s[k] for k in ("误动 整音", "误动 逐帧", "修好 ±25")}

    def touched(f):  # 准的音里，表上写着要修的有几个
        rows = tt.read(f)
        return sum(max(rows, key=lambda q: min(q["end"], v["end"]) - max(q["start"], v["start"]))["fix"] for v in c["notes"] if v["kind"] == "准" and v["end"] - v["start"] > 0.2)

    def off(y):  # 和声离“高 30 音分的格子”多少音分（中位数）
        z = probe.cents(probe.spectral_f0(np.asarray(y, dtype=np.float64), sr, c["times"]))
        return float(np.nanmedian((z - 30.0 + 50.0) % 100.0 - 50.0))

    code, said = voice_of(proj, tmp / "人声", "--tune", "natural", "--make-harmony", "3rd-above", "--sections", "all")
    t1, ok, notes = tmp / "人声" / "tune-notes.csv", good(wav_of(tmp / "人声")), common.read_json(tmp / "人声" / "vocal-report.json")["notes"]
    check("标准音·vocal：整首歌高 30 音分，准的音不动，跑调的修到伴奏的标准音上", code == 0 and ok[0], (ok[1], said[-300:]))
    check("标准音·vocal：报告写清对着多少赫兹修、为什么", any("不往 440 拉" in w and re.search(r"447\.[5-9]", w) and "高 30 音分" in w for w in notes), notes)
    check("标准音·vocal：逐音表里记着用的标准音", near(t1), tt.read(t1)[0].get("a4_hz"))
    check("标准音·vocal：合成的和声也和伴奏对得上", abs(off(wav_of(tmp / "人声", "harmony"))) < 6, off(wav_of(tmp / "人声", "harmony")))

    r, m = mix_run(proj, tmp / "混", auto=False, want=[NOTE])
    rep, f, p, ok = r["_rep"], tmp / "混" / "tune-notes.csv", tmp / "混" / "mix-plan.yaml", good(m.out["lead_vocals"])
    check("标准音·mix：一样，表和报告也一样写", ok[0] and near(f) and any("不往 440 拉" in w for w in r["notes"]), (ok[1], r["notes"]))
    d = load(p)
    d["harmony"]["use"] = True
    p2 = dump("加和声.yaml", d)
    r2, m2 = mix_run(proj, tmp / "混2", plan_path=p2, rep=rep)
    check("标准音·mix：计划里记着用的标准音，拿计划重跑逐样本一样", abs((d["tune"].get("a4_hz") or 0) - hz) < 0.6 and d["tune"] == load(tmp / "混2" / "mix-plan.yaml")["tune"] and np.array_equal(m2.out["lead_vocals"], m.out["lead_vocals"]), d["tune"])
    check("标准音·mix：计划里打开合成和声，和声也和伴奏对得上", abs(off(m2.out["harmony"])) < 6, off(m2.out["harmony"]))
    _, m3 = mix_run(proj, tmp / "轻", auto=False, want=[LIGHT_], rep=rep)
    s = good(m3.out["lead_vocals"], 0.0)
    check("标准音·mix：VOC.tune.light 也对着伴奏修", s[0] and not np.array_equal(m3.out["lead_vocals"], m3.song["stems"]["lead_vocals"]), s[1])
    mix_run(proj, tmp / "没点", auto=False, rep=rep, plan_only=True)
    d = load(tmp / "没点" / "mix-plan.yaml")
    d["harmony"]["use"] = True
    _, m3 = mix_run(proj, tmp / "只和声", plan_path=dump("只和声.yaml", d), rep=rep)
    voice_of(proj, tmp / "只和声声", "--make-harmony", "3rd-above", "--sections", "all")
    got = [off(m3.out["harmony"]), off(wav_of(tmp / "只和声声", "harmony"))]
    check("标准音：没点修音、只合成和声，mix 和 vocal 的和声也和伴奏对得上", all(abs(v) < 6 for v in got), got)
    d = load(tmp / "没点" / "mix-plan.yaml")
    d["local_post"] = [{"id": "L.x", "post": [LIGHT_], "use": True}]
    _, m3 = mix_run(proj, tmp / "单子", plan_path=dump("单子.yaml", d), rep=rep)
    how = next((v for v in m3.steps["lead_vocals"] if v["atom"] == LIGHT_), {})
    check("标准音·mix：从 local_post 打开的修音也对着伴奏修", good(m3.out["lead_vocals"], 0.0)[0] and how.get("status") in ("run", "halved") and near_hz(how["params"].get("a4_hz")), (how.get("status"), (how.get("params") or {}).get("a4_hz")))
    code, said = cli_of(post_run.main, proj, "--dry-run", "--want", NOTE, "--out", tmp / "后期")
    mix_run(proj, tmp / "看", want=[NOTE], rep=rep, plan_only=True)
    g = tmp / "后期" / "mix" / "tune-notes.csv"
    check("标准音·post：一样，出的表和 sp.py mix 的一模一样，准的音都写着不修", code == 0 and near(g) and touched(g) == 0 and g.read_bytes() == (tmp / "看" / "tune-notes.csv").read_bytes(), (touched(g), said[-300:]))

    # 人声比伴奏再高 33 音分：整条平移到伴奏上，不是平移到 440
    high = mix_song(tmp / "更高", lead=sing([dict(v, inj=63.0, drift=0.0) for v in base["notes"]], sr, 16.0, "female", 23)["x"], up=30.0)
    real, left = pa.verify, []

    def keep(step, *a, **k):  # 平移那一步过不过验收由测试定，见 test_chain；验收时量到还偏多少，记下来单独查
        got = real(step, *a, **k)
        if step["atom"] != WHOLE_:
            return got
        left.append(a[1].get("tuning_offset_cents"))
        return dict(got, passed=True)

    def above(y):  # 长音比 440 的格子高多少音分
        z, t = probe.cents(probe.spectral_f0(np.asarray(y, dtype=np.float64), sr, c["times"])), c["times"]
        return float(np.median([np.nanmedian(z[(t > v["start"] + 0.12) & (t < v["end"] - 0.12)]) - 100 * v["midi"] - v["dev"] for v in base["notes"] if v["end"] - v["start"] > 0.35]))

    with patch.object(pa, "verify", keep):
        voice_of(high, tmp / "更高声", "--tune", "natural")
        _, m4 = mix_run(high, tmp / "更高混", auto=False, want=[WHOLE_])
        at = above(wav_of(tmp / "更高声")), above(m4.out["lead_vocals"])
        check("标准音：人声比伴奏再高 33 音分，vocal 和 mix 的整条平移都落在伴奏的标准音上", all(abs(v - 30) < 5 for v in at), at)
        check("标准音：整条平移以后的验收也对着伴奏的标准音量，不是对着 440", len(left) >= 2 and all(v is not None and abs(v) < 8 for v in left), left)
        d = load(tmp / "更高混" / "mix-plan.yaml")
        both = {t["id"]: v for t in d["tracks"] for v in t["steps"] if v["atom"] == WHOLE_ and v["status"] == "run"}
        whole = both["lead_vocals"]
        whole["params"]["semitones"] = 0.37  # 以前的算法是往 440 拉的，写好的计划还在
        mixed = mix_run(high, tmp / "旧计划", plan_path=dump("旧计划.yaml", d), plan_only=True)[0]["notes"]
        for k, v in both.items():
            v["params"]["semitones"] = 0.37 if k == "lead_vocals" else -0.3
        said = mix_run(high, tmp / "旧计划二", plan_path=dump("旧计划二.yaml", d), plan_only=True)[0]["notes"]
    check("标准音：旧计划里的整条平移是往 440 拉的，照计划做，但提醒平移以后和伴奏差多少", whole["status"] == "run" and any("lead_vocals 的整条平移" in w and re.search("会差 (69|70|71) 音分", w) and "--plan" in w for w in said) and not any("不往 440 拉" in w or "照计划做" in w for w in said), said)  # 平移完离伴奏更远，验收会退回，不能说成照做了
    check("标准音：只有一条轨的平移是旧的，说成例外", len(both) == 2 and any("不往 440 拉" in w for w in mixed) and sum(w.startswith("例外：计划里 lead_vocals") for w in mixed) == 1 and not any("backing_vocals 的整条平移" in w for w in mixed), mixed)

    # 没有伴奏可对；给了伴奏；照表重跑用表里的
    solo = proj / "05_stems" / "lead_vocals.wav"
    code, said = voice_of(high / "05_stems" / "lead_vocals.wav", tmp / "没伴奏", "--tune", "natural", "--key", "G major", "--dry-run")
    check("标准音：没有伴奏可对、人声整条又偏得多，照 440 修，提醒一句", code == 0 and "没有伴奏可对，按 440 拉的" in said and "别用这版" in said, said[-400:])
    s = {k: common.read_audio(proj / "05_stems" / f"{k}.wav")[0] for k in ("lead_vocals", "backing_vocals", "drums", "bass", "synth")}
    common.write_wav(tmp / "伴奏.wav", s["drums"] + s["bass"] + s["synth"], sr, "PCM_24")
    code, said = voice_of(solo, tmp / "给伴奏", "--tune", "natural", "--key", "G major", "--music", tmp / "伴奏.wav")
    ok = good(wav_of(tmp / "给伴奏"))
    check("标准音：单个文件加 --music，也对着伴奏修", code == 0 and ok[0], (ok[1], said[-300:]))
    code, said = voice_of(solo, tmp / "照表", "--notes-table", t1)
    check("标准音：照表重跑用表里记的，手边没有伴奏也修得一样", code == 0 and near(tmp / "照表" / "tune-notes.csv") and np.array_equal(wav_of(tmp / "照表"), wav_of(tmp / "人声")), said[-300:])
    (tmp / "老表.csv").write_text(re.sub(r" A=[\d.]+", "", t1.read_text(encoding="utf-8-sig")), encoding="utf-8-sig")
    code, said = voice_of(proj, tmp / "老表声", "--notes-table", tmp / "老表.csv", "--dry-run")
    check("标准音：表是按 440 出的、伴奏不在 440，照表修，并提醒会差多少", code == 0 and "人声和伴奏会差 30 音分" in said, said[-400:])
    d = load(p)
    d["tune"]["a4_hz"] = 440
    got: dict = {}
    said = refuse(lambda: got.update(mix_run(proj, tmp / "手写", plan_path=dump("手写.yaml", d), rep=rep, plan_only=True)[0]))
    check("标准音：计划的 tune 里可以自己写 a4_hz，写了听计划的，和伴奏对不上就提醒", not said and load(tmp / "手写" / "mix-plan.yaml")["tune"].get("a4_hz") == 440 and " A=" not in (tmp / "手写" / "tune-notes.csv").read_text(encoding="utf-8-sig") and any("人声和伴奏会差 30 音分" in w for w in got["notes"]), (said, got.get("notes")))
    d["tune"]["a4_hz"] = 220
    check("标准音：计划里写的 a4_hz 不像话，说清楚", "tune 写错了" in refuse(lambda: mix_run(proj, tmp / "手写2", plan_path=dump("手写2.yaml", d), rep=rep, plan_only=True)))

    w = " ".join(tune_ref.words({"a4_hz": 440.0, "sure": True, "cents": 0.0, "used": "bass", "why": ""}, 432.0, 0.0))
    check("标准音：伴奏就在 440、计划里自己写了 432，报告不把 432 说成量出来的", "计划的 tune 里写的 a4_hz" in w and "就在那里" not in w and "量出来就在 440" in w and "会差 32 音分" in w, w)

    import mix_tune

    ref = {"a4_hz": 436.96, "sure": True, "cents": -12.0, "strength": 0.6, "spread": 0.5, "used": "bass", "why": ""}
    got = {}
    for semis in (-0.40, -0.52, 0.48):  # 人声高 40、伴奏低 12：差 52，也可以说成低 48
        plan = {"tracks": [{"id": "lead_vocals", "use": True, "steps": [{"atom": WHOLE_, "status": "run", "params": {"semitones": semis}}]}], "local_post": []}
        got[semis] = " ".join(mix_tune.remarks({"a4_hz": 436.96, "a4_ref": ref}, plan, {"tracks": {"lead_vocals": {"metrics": {"tuning_offset_cents": 40.0}}}}, None, False))
    check("标准音：人声和伴奏差将近半个音，旧计划挪完还差多少按它挪的方向算，不会说成差将近一个音", "会差 12 音分" in got[-0.40] and "改成 -0.52" in got[-0.40] and "整条平移写的是" not in got[-0.52] + got[0.48], got)

    # 尺子本身
    v, z = s["lead_vocals"], np.zeros_like(s["lead_vocals"])
    for name, more, whole in (("整曲就是清唱", 0.3 * v[::-1], v), ("整曲没有声音", 0.3 * v[::-1], z), ("和声轨里没有声音，只有直流", z + 1e-3, v)):
        try:
            q = tune_ref.reference({"lead_vocals": v, "backing_vocals": more}, sr, whole)
        except (TypeError, ZeroDivisionError) as e:
            q = {"sure": f"崩了 {e}"}
        check(f"标准音：没有伴奏分轨，{name}：当没量到，照 440，不崩", q["sure"] is False and q["a4_hz"] == 440.0, q)
    q = tune_ref.reference({k: s[k] for k in ("lead_vocals", "drums")}, sr)
    check("标准音：只有鼓，说量不准，不瞎猜", not q["sure"] and q["a4_hz"] == 440.0 and q["why"], q)
    q = tune_ref.reference({k: s[k] for k in ("lead_vocals", "backing_vocals", "drums")}, sr, lambda: common.read_audio(proj / "04_takes" / "take.wav")[0])
    check("标准音：伴奏分轨里只有鼓，就量整曲减去人声剩下的", q["sure"] and abs(q["cents"] - 30) < 2, q)

    k = 2 * np.pi * 2 ** (5 / 1200) * np.arange(16 * sr) / sr
    q = tune_ref.reference({"synth": np.stack([0.1 * (np.sin(196 * k) + np.sin(246.9 * k) + np.sin(293.7 * k))] * 2, axis=1)}, sr)
    check("标准音：伴奏只高 5 音分，量得准，但不挪标准音", q["sure"] and abs(q["cents"] - 5) < 1.5 and q["a4_hz"] == 440.0, q)

    # 伴奏就在 440 附近：一个字都不变
    proj0 = mix_song(tmp / "正")
    r0 = mix_run(proj0, tmp / "正看", auto=False, want=[NOTE], plan_only=True)[0]
    q = tune_ref.reference(me.load_song(str(proj0))["stems"], sr)
    check("标准音：伴奏就在 440 附近，用的正好是 440，表、计划、报告里一个字都不多", q["sure"] and q["a4_hz"] == 440.0 and " A=" not in (tmp / "正看" / "tune-notes.csv").read_text(encoding="utf-8-sig") and "a4_hz" not in load(tmp / "正看" / "mix-plan.yaml")["tune"]
          and not any("标准音" in w or "440" in w for w in [*r0["notes"], *r0["tune_notes"]["said"]]), (q, r0["notes"]))


def test_overlap(tmp: Path) -> None:
    """表里两行时间叠着：读表时就说清是哪两行，不会修到一半崩。"""
    c, cfg = small_song(), tn.config()
    pl, _ = plan_of(c)
    f = tt.write(tmp / "表.csv", tt.rows_of(pl, "natural G major"))
    t = tt.read(f)
    i = next(i for i in range(3, len(t) - 1) if t[i]["end"] - t[i]["start"] > 0.3 and t[i + 1]["end"] - t[i + 1]["start"] > 0.3)
    bad = change_table(f, tmp / "叠.csv", {t[i]["no"]: {"结束秒": f"{t[i + 1]['start'] + 0.12:.3f}"}})
    said = refuse(lambda: tt.read(bad))
    check("两行时间叠着：读表时说清是哪两行、几秒到几秒", all(w in said for w in (f"第 {t[i]['row']} 行", f"第 {t[i + 1]['row']} 行", "叠", f"{t[i + 1]['start']:.2f}")), said)
    common.write_wav(tmp / "主唱.wav", c["x"], c["sr"], "PCM_24")
    code, said = voice_of(tmp / "主唱.wav", tmp / "叠", "--notes-table", bad)
    check("两行时间叠着：退出码 2，不出文件", code == 2 and "叠" in said and not (tmp / "叠").exists(), said[-300:])
    rows = [dict(q, end=t[i + 1]["start"] + 0.12) if k == i else q for k, q in enumerate(t)]
    rows[i]["fix"] = rows[i + 1]["fix"] = True
    for name in ("natural", "polished", "hard"):
        q, prm = plan_of(c, name, check=False)
        said = refuse(lambda: (tt.use_table(q, rows, prm, cfg), tn.apply(c["x"], c["sr"], q, prm, cfg)))
        check(f"两行时间叠着：不经过读表直接给进来，{name} 也拦下来，不崩", "叠" in said and "崩了" not in said, said[:200])


def test_second(tmp: Path) -> None:
    """第二个检测器给空的，当成没装；给 NaN，算对不上。"""
    from unittest.mock import patch

    import studio_tools

    c, none = small_song(), {k: np.zeros(0) for k in ("t", "hz", "conf")}
    base, _ = plan_of(c)
    key = lambda pl: [(v["a"], v["b"], v["fix"], v["shift"]) for v in pl["notes"]]  # noqa: E731
    got: dict = {}
    said = refuse(lambda: got.update(plan_of(c, second=none)[0]))
    check("第二个检测器什么都没给：当成没装，照样修", not said and key(got) == key(base) and got["doubt_share"] is None, said)
    t = base["t"]
    ok = np.isfinite(base["f0"])
    hz = np.exp(np.interp(t, t[ok], np.log(base["f0"][ok])))
    one, two = [v for v in base["notes"] if v["fix"] and v["end"] - v["start"] > 0.25][:2]
    for v, name, k in ((one, "音高", "hz"), (two, "把握", "conf")):
        bad = {"t": t, "hz": hz.copy(), "conf": np.ones(t.size)}
        bad[k][v["a"]: v["b"]] = np.nan
        w = next(w for w in plan_of(c, second=bad)[0]["notes"] if w["a"] == v["a"])
        check(f"第二个检测器在一个音上给的{name}是 NaN：算对不上，这个音不修", w["code"] == "存疑" and not w["fix"], (w["code"], w["why"], w.get("doubt")))

    def empty(cmd, **k):  # 小脚本跑完了，结果是空的
        np.savez(json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))["out"], **none)

    with patch.object(studio_tools, "tool", lambda k: sys.executable), patch.object(studio_tools, "run_external", empty):
        r, how = tn.second_opinion(c["x"][: 2 * c["sr"]], c["sr"])
    check("第二个检测器跑完了、结果是空的：跳过并写明", r is None and "跳过" in how, (r is None, how))


def test_short() -> None:
    """很短的音里有一次颤音：音中心读不准，不修；真跑调的短音照修。"""
    cfg = tn.config()

    def one(z, prm):
        n, c = _hand([(62.0, z.size * HOP)])  # D：上下半音都不在 C 大调里，目标音没有歧义
        c[:] = z
        n[0]["centre"] = tn.centre(z, np.ones(z.size, bool))
        tn.choose_targets(n, {0, 2, 4, 5, 7, 9, 11}, cfg)
        tn.decide(n, c, HOP, prm, cfg)
        return n[0]

    for name in ("natural", "polished"):
        prm, bad, all_, miss, off = preset(name), 0, 0, [], 0
        for dur in (0.16, 0.18, 0.2, 0.22, 0.25):
            k = np.arange(round(dur / HOP)) * HOP
            for rate in (5.0, 5.5, 6.0, 6.5):
                for ph in np.linspace(0, 2 * np.pi, 12, endpoint=False):
                    bad, all_ = bad + one(62 + 0.35 * np.cos(2 * np.pi * rate * k + ph), prm)["fix"], all_ + 1
            for dev in (-0.4, -0.3, 0.3, 0.4):  # 真的偏了，带一点本来就有的抖
                for ph in (0.0, 2.0, 4.0):
                    v, off = one(62 + dev + 0.04 * np.cos(2 * np.pi * 5.5 * k + ph), prm), off + 1
                    miss += [(dur, dev, v["code"])] * (not v["fix"])
        for dur in (0.2, 0.24, 0.28):  # 滑进来、站平、收尾掉下去：平的那一截量得准
            k = np.arange(round(dur / HOP)) * HOP
            for dev in (-0.3, 0.3):
                v, off = one(62 + dev - 2.2 * np.exp(-k / 0.018) - 0.9 * np.exp((k - k[-1]) / 0.02), prm), off + 1
                miss += [("滑进来", dur, dev, v["code"], round(v["dev"]))] * (not v["fix"])
        check(f"短音·{name}：0.16 到 0.25 秒、唱准的颤音（上下 35 音分），被当成跑调的不到 5%", bad <= 0.05 * all_, f"{bad}/{all_}")
        check(f"短音·{name}：真偏了 30、40 音分的短音照修，两头带滑音的也一样", not miss, (len(miss), off, miss[:5]))


def test_sibilant() -> None:
    """音中间很短的齿音：修音以后还是原声，后面的元音照样修到位。"""
    c = small_song()
    sr, n = c["sr"], int(1.8 * c["sr"])
    v = dict(c["notes"][0], midi=69, dev=0.0, inj=40.0, drift=0.0, vib=(0.0, 0.0), scoop=0.0, grace=0.0, fall=0.0, vowel="a", join="breath", start=0.3, end=1.5)
    noise = signal.sosfilt(signal.butter(4, 3500, "highpass", fs=sr, output="sos"), np.random.default_rng(8).standard_normal(n))
    for what, ms, shut in (("短齿音", 12, 0), ("短齿音", 16, 0), ("短齿音", 22, 0), ("短齿音", 28, 0), ("爆破音（先闭住 15 毫秒）", 8, 15)):
        x = sing([v], sr, 1.8, "female", 5)["x"]
        a, m = int(0.9 * sr), int(ms / 1000 * sr)
        x[a - int(shut / 1000 * sr): a] *= 0.001
        x[a: a + m] = (0.06 / noise.std() * noise[a: a + m])[:, None]
        pl = tn.make_plan(x, sr, {2, 4, 6, 7, 9, 11, 1}, preset("natural"))
        y, stat = tn.apply(x, sr, pl, preset("natural"))
        k = slice(a + int(0.15 * m), a + int(0.85 * m))
        like, loud = float(np.corrcoef(x[k, 0], y[k, 0])[0, 1]), 20 * math.log10(y[k, 0].std() / x[k, 0].std())
        t = np.arange(1.0, 1.4, 0.01)
        was, now = (float(np.nanmedian(probe.cents(probe.spectral_f0(z, sr, t)))) - 6900 for z in (x, y))
        check(f"{what} {ms} 毫秒：修音以后还是原来那一截（相关、响度），后面的元音照样修到位", stat["fixed"] >= 1 and like > 0.9 and abs(loud) < 0.6 and abs(now - 0.3 * was) < 6, (stat["fixed"], round(like, 3), round(loud, 2), round(was, 1), round(now, 1)))


def test_key_change(tmp: Path) -> None:
    """最后一段升了半音：新调里唱准的音不往老调里掰，拿不准的不往错的方向拉；报告说清几分几秒可能转调了。"""
    c = small_song()
    sr, notes = c["sr"], [dict(v, inj=0.0, drift=0.0, kind="准") for v in c["notes"]]
    up = [dict(v, midi=v["midi"] + 1, inj=[0.0, 0.0, 42.0, 0.0, -42.0][i % 5]) for i, v in enumerate(notes)]
    x = np.concatenate([sing(notes, sr, 16.0, "female", 23)["x"], sing(up, sr, 16.0, "female", 24)["x"]])
    f0 = fx.track_f0(x, sr)
    late = [dict(v, start=v["start"] + 16.0, end=v["end"] + 16.0) for v in up if v["end"] - v["start"] > 0.2]
    of = lambda pl, v: max(pl["notes"], key=lambda q: min(q["end"], v["end"]) - max(q["start"], v["start"]))  # noqa: E731
    first = {}
    for name in ("hard", "polished", "natural"):
        prm = preset(name)
        pl = tn.make_plan(x, sr, {7, 9, 11, 0, 2, 4, 6}, prm, f0=f0)
        got = [(round(v["start"], 1), v["inj"], round(q["shift"])) for v in late for q in [of(pl, v)] if q["fix"]]
        bad = [g for g in got if abs(g[2] + g[1]) > 40]
        check(f"转调·{name}：最后 16 秒升了半音，新调里的音没有被掰回老调、也没有拉错方向；跑了调的照修", not bad and sum(g[1] != 0 for g in got) >= 4, (bad, got))
        first[name] = pl
        kc = pl.get("key_changes") or []
        check(f"转调·{name}：认出是哪一段", len(kc) == 1 and 14 < kc[0]["start"] < 20 and kc[0]["end"] > 28, kc)
    alone = tn.make_plan(x[: 16 * sr], sr, {7, 9, 11, 0, 2, 4, 6}, preset("hard"))
    pick = lambda pl: [(v["a"], v["target"]) for v in pl["notes"] if v["end"] < 13]  # noqa: E731
    check("转调：没转调的那一段，目标音和单独修它时一样", pick(first["hard"]) == pick(alone) and len(pick(alone)) > 10)
    said = " ".join(tt.prepare(x, sr, "hard", preset("hard"), ("G", "major"), f0=f0)["say"])
    check("转调：报告写几分几秒到几分几秒、可能转调了、怎么办", "0:1" in said and "0:3" in said and "转调" in said and "逐音表" in said and "--key" in said, said)
    mid = write_smf(tmp / "旋律.mid", [*notes, *(dict(v, start=v["start"] + 16.0, end=v["end"] + 16.0) for v in up)])
    said = " ".join(tt.prepare(x, sr, "natural", preset("natural"), ("G", "major"), f0=f0, melody=mid)["say"])
    check("转调：目标音都听旋律 MIDI 的，就不说“没有按调选、只往最近的半音修”", "转调" not in said, said)
    go = lambda key, table=None: tt.prepare(x, sr, "natural", preset("natural"), key, f0=f0, table=table, source={"seconds": x.shape[0] / sr, "sha256": "0" * 64})  # noqa: E731
    old, new = go(("G", "major")), go(("G#", "major"))
    t0, rows = (old["plan"].get("key_changes") or [{"start": 16.4}])[0]["start"], tt.rows_of(old["plan"], old["stamp"])
    fixed = lambda q: [(v["no"], round(v["shift"])) for v in q["plan"]["notes"] if v["fix"] and v["start"] >= t0 - 0.01]  # noqa: E731
    for u, v in zip(rows, tt.rows_of(new["plan"], new["stamp"])):
        if float(u["开始秒"]) >= t0 - 0.01:
            u.update({k: v[k] for k in ("目标音", "修不修")})
    both = go(("G", "major"), tt.read(tt.write(tmp / "抄过来.csv", rows)))
    check("转调：照报告教的办法做（按新调另出一张表，把目标音和修不修抄过来），修的和直接按新调一样", fixed(both) == fixed(new) and len(fixed(new)) > len(fixed(old)) >= 1, (fixed(both), fixed(new), fixed(old)))
    _, info = fx.pitch_correct(x, sr, {}, key="G", scale="major", method="note", strength=0.7, tolerance_cents=20.0, max_shift_cents=80.0, keep_slides=1.0, speed_ms=35.0)
    check("转调：不出表的那条路（VOC.tune.light、和声轨）也写一句", "转调" in str(info.get("note")), info)
    wild = [61, 63, 62, 66, 68, 67, 70, 61, 69, 63, 66, 62, 68, 70, 67, 61, 63, 69]  # 三个音里两个不在 C 大调里，可是换哪个调都装不下
    say = [tn.key_changes(_hand([(float(k), 0.3) for k in wild])[0], {0, 2, 4, 5, 7, 9, 11}, tn.config(**over)) for over in ({}, {"target__change_fit": 0.0})]
    check("转调：东一个西一个跑到隔壁半音的，换哪个调都解释不通，不算转调", say[0] == [] and len(say[1]) == 1, say)


def test_same_key(group: str) -> None:
    """没转调的不能误报。"""
    pls = [(c["name"], pl.get("key_changes", "没有这一项")) for c, pl, *_ in natural_of(group)] if group == "合成" or cases_real() else []
    if pls:
        check(f"转调·{group}：没有转调的 {len(pls)} 段，一处都没有误报", all(k == [] for _, k in pls), pls)


def test_table_files(tmp: Path) -> None:
    """欧洲的 Excel 存的表（分号、制表符分隔，小数写逗号）读得了；表被别的程序独占着，不崩。"""
    import csv
    import io

    pl, _ = plan_of(small_song())
    rows = tt.rows_of(pl, tt.stamp("natural", ("G", "major"), {"seconds": 16.0, "sha256": "0123456789abcdef"}))
    f = tt.write(tmp / "表.csv", rows)
    t = [list(tt.COLUMNS)] + [[str(q[k]) for k in tt.COLUMNS] for q in rows]
    want = [{k: v for k, v in q.items()} for q in tt.read(f)]
    for sep, name in ((";", "分号"), ("\t", "制表符")):
        b = io.StringIO()
        csv.writer(b, delimiter=sep).writerows([[v.replace(".", ",") if i and k in (2, 3, 7) else v for k, v in enumerate(q)] for i, q in enumerate(t)])
        (tmp / f"{name}.csv").write_bytes(b.getvalue().encode("utf-8-sig"))
        got: list = []
        said = refuse(lambda: got.extend(tt.read(tmp / f"{name}.csv")))
        check(f"逐音表：{name}分隔、小数写成逗号，读出来和原来一样", not said and got == want, said[:200])
    no = next(q["no"] for q in want if q["fix"])
    b = change_table(tmp / "表.csv", tmp / "逗号.csv", {no: {"修正音分": "12,5"}})
    check("逐音表：逗号分隔的表里，小数写成逗号还是报错，不猜", f"第 {next(q['row'] for q in want if q['no'] == no)} 行" in refuse(lambda: tt.read(b)))
    for hz in ("000", "999"):
        (tmp / "怪.csv").write_text(f.read_text(encoding="utf-8-sig").replace("natural G major ", f"natural G major A={hz} "), encoding="utf-8-sig")
        said = refuse(lambda: tt.read(tmp / "怪.csv"))
        check(f"逐音表：原值那一格里的标准音被改成 {hz} 赫兹，读表时就拦下来", "“原值（别改）”这一格被改过" in said, said[:200])
    import os

    if os.name != "nt":
        skip("逐音表：被别的程序独占（只有 Windows 这样）")
        return
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    h = k.CreateFileW(str(f), 0xC0000000, 0, None, 3, 0, None)  # 读写都占着，别人连读都不行
    try:
        got = []
        said = refuse(lambda: got.append(tt.write(f, rows[:9])))
        check("逐音表：原来那张被别的程序完全占着，新表另起名字，不崩", not said and got and got[0].name == "表-2.csv" and len(tt.read(got[0])) == 9, (said, got))
        said = refuse(lambda: tt.read(f))
        check("逐音表：要读的表被别的程序完全占着，说清楚，不崩", "崩了" not in said and "表.csv" in said and "关掉" in said, said)
    finally:
        k.CloseHandle(wintypes.HANDLE(h))


def test_long_stem(tmp: Path) -> None:
    """分轨比整曲长 1 秒以上：整曲的和弦识别照样认得。"""
    proj = mix_song(tmp, tail=1.5)
    common.write_json(proj / "01_analysis" / "chords.json", {"key": {"name": "G major"}, "duration_s": 16.0, "segments": [{"start": 0.0, "end": 16.0, "quality": "maj", "root_pc": 7, "confidence": 0.9}]})
    r, _ = mix_run(proj, tmp / "看", auto=False, want=[NOTE], plan_only=True)
    check("混音：鼓的分轨比整曲长 1.5 秒，整曲的 chords.json 照样用得上", any("长音参考 01_analysis/chords.json" in w for w in r["tune_notes"]["said"]), r["tune_notes"]["said"])


def test_in_place(tmp: Path) -> None:
    """就地改 sp.py vocal 出的那张表，再拿它跑：改过的留着、报告说清在哪；拿新出的表再跑一次，声音一样。"""
    import os

    c, w, out = small_song(), tmp / "主唱.wav", tmp / "出"
    common.write_wav(w, c["x"], c["sr"], "PCM_24")
    voice_of(w, out, "--tune", "natural", "--key", "G major")
    f, cells = out / "tune-notes.csv", None
    cells = three(f)
    cells[next(r["no"] for r in tt.read(f) if r["fix"] and r["no"] not in cells)] = {"修正音分": 60}
    mine = change_table(f, f, cells).read_bytes()
    _, said = voice_of(w, out, "--notes-table", f)
    old, a = out / "tune-notes.old1.csv", wav_of(out)
    check("人声链：就地改的表留成 old1，报告写明留在哪里、再改就改哪一张", old.is_file() and old.read_bytes() == mine and f.read_bytes() != mine and "你改过的那张留成" in said and str(old) in said and "再改就改这一张" in said, said[-400:])
    code, said = voice_of(w, tmp / "再", "--notes-table", f)
    check("人声链：拿新出的那张再跑一次，声音逐样本一样", code == 0 and np.array_equal(wav_of(tmp / "再"), a), said[-300:])
    if os.name == "nt":
        keep = f.read_bytes()
        with f.open("rb"):
            _, said = voice_of(w, out, "--tune", "natural", "--key", "G major", "--dry-run")
        check("人声链：表正开在 Excel 里，不动它，新表另起名字，报告说一声", f.read_bytes() == keep and (out / "tune-notes-2.csv").is_file() and "没有动它" in said and "tune-notes-2.csv" in said, said[-300:])


def test_session(tmp: Path) -> None:
    """--out 写相对路径：REAPER 工程计划里的文件都找得到（只看计划，不开 REAPER）。"""
    import os

    import mix_engine as me

    proj, here = mix_song(tmp), os.getcwd()
    os.chdir(tmp)
    try:
        code, said = cli_of(me.main, "歌", "--no-auto", "--want", NOTE, "--session", "--out", "相对")
        code2, said2 = cli_of(me.main, str(Path("歌") / "05_stems"), "--mode", "rebuild", "--no-auto", "--session", "--out", "相对2")
    finally:
        os.chdir(here)
    full = lambda q: all(f and Path(f).is_absolute() and Path(f).is_file() for f in q)  # noqa: E731
    d = common.read_json(tmp / "相对" / "session" / "session-plan.json", {}) or {}
    files = [t["file"] for t in d.get("tracks", [])] + [(d.get("reference") or {}).get("file")]
    check("混音：--session 时 --out 写相对路径，计划里的文件都是完整路径、都在，退出码 0", code == 0 and len(files) >= 6 and full(files), (code, files, said[-300:]))
    more = [t["file"] for t in (common.read_json(tmp / "相对2" / "session" / "session-plan.json", {}) or {}).get("tracks", [])]
    check("混音：直接给分轨文件夹、也写相对路径，一样", code2 == 0 and len(more) >= 5 and full(more), (code2, more, said2[-300:]))
    check("混音：工程里的主唱是修过的那份，不是项目里的分轨", any(Path(f).parent == tmp / "相对" / "session" for f in files) and str(proj) != "", files)


def test_clash(tmp: Path) -> None:
    """命令行、计划、逐音表说的不一样：动手之前就停下来说清楚，或者照命令行的做并写明；什么都不悄悄丢掉。"""
    import yaml

    c, proj = small_song(), mix_song(tmp)
    load, dump = lambda p: yaml.safe_load(p.read_text(encoding="utf-8")), lambda name, d: (tmp / name).write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8") and tmp / name  # noqa: E731
    r0, m0 = mix_run(proj, tmp / "基准", auto=False, want=[NOTE])
    rep, a, f, p = r0["_rep"], m0.out["lead_vocals"], tmp / "基准" / "tune-notes.csv", tmp / "基准" / "mix-plan.yaml"
    look = lambda out, **kw: mix_run(proj, tmp / out, rep=rep, plan_only=True, **kw)[0]  # noqa: E731
    rows = lambda plan, k="lead_vocals": {s["atom"]: s for s in next(t for t in plan["tracks"] if t["id"] == k)["steps"]}  # noqa: E731
    how = lambda plan: {k: rows(plan)[k]["status"] for k in (NOTE, HARD_, LIGHT_, WHOLE_) if k in rows(plan)}  # noqa: E731
    look("照表", auto=False, notes_table=f)
    pt = tmp / "照表" / "mix-plan.yaml"

    # 表是 natural 的，又点了硬修音（或轻修）
    for name, kw in (("计划里照着表", dict(plan_path=pt)), ("命令行给了表", dict(auto=False, notes_table=f))):
        for atom in (HARD_, LIGHT_):
            said = refuse(lambda: look("拦", want=[atom], **kw))
            check(f"打架：{name}（natural），又点 {atom}：动手之前停下来，说清两条出路，什么都不写", atom in said and f"去掉 --want {atom}" in said and ("notes_table 写成 null" in said or "plan_path" not in kw) and not (tmp / "拦").exists(), said)
    common.write_wav(tmp / "主唱.wav", c["x"], c["sr"], "PCM_24")
    code, said = voice_of(proj, tmp / "拦", "--notes-table", f, "--want", HARD_)
    check("打架：sp.py vocal 给了 natural 的表又点硬修音，也停下来", code == 2 and "--want VOC.tune.hard" in said and not (tmp / "拦").exists(), said[-300:])
    look("硬", auto=False, want=[HARD_])
    got: dict = {}
    said = refuse(lambda: got.update(look("硬2", auto=False, notes_table=tmp / "硬" / "tune-notes.csv", want=[HARD_])))
    check("打架：表本来就是硬修音出的，再点硬修音不算矛盾，照表修", not said and how(got["_plan"])[NOTE] == "run" and got["tune_notes"]["preset"] == "hard", said)

    look("照硬表", auto=False, notes_table=tmp / "硬" / "tune-notes.csv")
    for name, kw in (("计划里照着表", dict(plan_path=tmp / "照硬表" / "mix-plan.yaml")), ("命令行给了表", dict(auto=False, notes_table=tmp / "硬" / "tune-notes.csv"))):
        said = refuse(lambda: look("拦", skip=[HARD_], **kw))
        check(f"打架：{name}（hard），又 --skip {HARD_}：停下来说清楚，不悄悄照硬修音做", f"去掉 --skip {HARD_}" in said and ("notes_table 写成 null" in said or "plan_path" not in kw) and not (tmp / "拦").exists(), said)

    # 计划里照着表，这次说不修：表还在不在、改没改过都不用管
    for name, more in (("不在了", {"notes_table": str(tmp / "没有" / "tune-notes.csv")}), ("改过", {"sha256": "0" * 64})):
        d = load(pt)
        d["tune"].update(more)
        got = {}
        said = refuse(lambda: got.update(look("不修", plan_path=dump("不修.yaml", d), skip=[NOTE])))
        w = load(tmp / "不修" / "mix-plan.yaml") if not said else {"tune": {}, "want": []}
        check(f"计划重跑：计划里照的那张表{name}，这次 --skip {NOTE}：照常跑，不提表，也不说没修成；新写的计划里不再点名、不再记着表", not said and how(got["_plan"])[NOTE] == "skip" and not w["tune"].get("notes_table") and NOTE not in w["want"] and NOTE in w["skip"]
              and not any("逐音表" in n or "修音" in n for n in got["notes"]), (said, got.get("notes"), w["tune"], w["want"]))

    # 整条平移：表里记着平移过，命令行不让；反过来也一样
    moved = tmp / "平移过.csv"
    moved.write_text(f.read_text(encoding="utf-8-sig").replace(" +0.00|", " -25.00|"), encoding="utf-8-sig")
    said = refuse(lambda: look("拦", auto=False, notes_table=moved, skip=[WHOLE_]))
    code, said2 = voice_of(proj, tmp / "拦", "--notes-table", moved, skip_too=WHOLE_)
    check("打架：表里记着整条平移过，又 --skip 整条平移：mix、vocal 都停下来说清楚", all(WHOLE_ in w and "平移" in w and "25" in w for w in (said, said2)) and code == 2 and not (tmp / "拦").exists(), (said, said2[-300:]))
    said = refuse(lambda: look("拦", auto=False, notes_table=f, want=[WHOLE_]))
    code, said2 = voice_of(proj, tmp / "拦", "--notes-table", f, "--want", WHOLE_)
    check("打架：表是没有整条平移时出的，又点名整条平移：也停下来", all(WHOLE_ in w and "平移" in w for w in (said, said2)) and code == 2 and not (tmp / "拦").exists(), (said, said2[-300:]))

    # 不能修的轨
    many = sum(np.roll(c["x"], int(k * c["sr"]), 0) for k in (0, 1.3, 2.7, 4.1)) * 0.5
    common.write_wav(tmp / "叠唱.wav", many, c["sr"], "PCM_24")
    code, said = voice_of(tmp / "叠唱.wav", tmp / "叠", "--notes-table", f)
    check("打架：sp.py vocal 照表修，这条轨不能修：和 mix 一样停下来，退出码 2，不出文件", code == 2 and "没有照 tune-notes.csv 修" in said and "主唱" in said and not (tmp / "叠").exists(), said[-300:])
    code, said = voice_of(tmp / "叠唱.wav", tmp / "叠2", "--tune", "natural", "--key", "G major")
    check("打架：只写 --tune、没给表的，不能修时照旧退出码 0，写明原因", code == 0 and "修音只做单声部的主唱" in said, said[-300:])

    code, said = voice_of(tmp / "叠唱.wav", tmp / "叠3", "--role", "backing_vocals", "--tune", "natural", "--key", "G major")
    check("打架：和声轨不能修时只说原因，不叫人去拆主唱和声（拆不了）", code == 0 and "修音只做单声部的主唱" in said and "vocal-models split" not in said, said[-300:])

    # 给了表又写 --key
    got = {}
    refuse(lambda: got.update(look("另一个调", auto=False, notes_table=f, key=("A", "minor"))))
    t = tt.read(tmp / "另一个调" / "tune-notes.csv")
    check("打架：给了表又写别的 --key：目标音照表，报告和新表里的调还是表的，并写明", got["key"] == "G major" and t[0]["key"] == ("G", "major") and any("--key 没有改它们" in w and "A minor" in w for w in [*got["notes"], *got["tune_notes"]["said"]]), (got["key"], t[0]["key"], got["notes"]))
    code, said = voice_of(proj, tmp / "另一个调声", "--notes-table", f, "--key", "A minor", "--make-harmony", "3rd-above", "--sections", "all")
    js = common.read_json(tmp / "另一个调声" / "vocal-report.json")
    check("打架：sp.py vocal 也一样；合成和声不看表，还是按 --key 的调", code == 0 and js["key"] == "G major" and tt.read(tmp / "另一个调声" / "tune-notes.csv")[0]["key"] == ("G", "major") and "--key 没有改它们" in said and (js["harmony"]["key"], js["harmony"]["scale"]) == ("A", "minor"), (js["key"], js.get("harmony"), said[-300:]))
    got = {}
    refuse(lambda: got.update(look("同一个调", auto=False, notes_table=f, key=("G", "major"))))
    check("打架：--key 和表里的一样，不多说", got["key"] == "G major" and not any("没有改它们" in w for w in [*got["notes"], *got["tune_notes"]["said"]]), got["notes"])

    # 没用上的不记成用了
    mid = write_smf(tmp / "旋律.mid", c["midi"])
    r = look("没用上", auto=False, notes_table=f, melody=mid, tune_vote=True)
    d = load(tmp / "没用上" / "mix-plan.yaml")["tune"]
    check("打架：照表修时没用上的旋律 MIDI、第二个检测器，计划里不记成用了，报告说一声", d["melody"] is None and d["vote"] is False and any("都不用" in w for w in r["tune_notes"]["said"]), (d, r["tune_notes"]["said"]))

    # 拿计划重跑时又点名
    r = mix_run(proj, tmp / "没点", auto=False, rep=rep, plan_only=True)[0]
    p0 = tmp / "没点" / "mix-plan.yaml"
    for atom, track in (("VOC.comp.slow-level", "lead_vocals"), ("VOC.fx.formant", "lead_vocals"), ("VOC.level.lead", "lead_vocals"), (LIGHT_, "lead_vocals")):
        fresh = rows(look("新", auto=False, want=[atom])["_plan"], track).get(atom)
        got = rows(look("补", plan_path=p0, want=[atom])["_plan"], track).get(atom)
        check(f"计划重跑：又点名 {atom}：打开那一步，和重新出计划点名的一样", got is not None and got["status"] == fresh["status"] and got["status"] in ("run", "recheck") and got.get("params") == fresh.get("params") and got.get("named") == fresh.get("named"), (got, fresh))
    d = load(p0)
    d["skip"] = [NOTE, "VOC.comp.slow-level"]
    q = dump("写着不做.yaml", d)
    got = look("听命令行", plan_path=q, want=[NOTE, "VOC.comp.slow-level"])
    check("计划重跑：计划的 skip 里有、命令行又点名，听命令行的", how(got["_plan"])[NOTE] == "run" and rows(got["_plan"])["VOC.comp.slow-level"]["status"] == "run" and not {NOTE, "VOC.comp.slow-level"} & set(got["_plan"]["skip"]) and "tune_notes" in got, (how(got["_plan"]), got["_plan"]["skip"], got["notes"]))
    got = {}
    said = refuse(lambda: got.update(look("给表", plan_path=q, notes_table=f)))
    check("计划重跑：计划的 skip 里有修音、命令行给了表，也听命令行的", not said and how(got["_plan"])[NOTE] == "run", said)
    got = look("换轻", plan_path=p, want=[LIGHT_])
    check("计划重跑：计划里修着 VOC.tune.notes，命令行点 VOC.tune.light：换过去，并写明", how(got["_plan"])[LIGHT_] == "run" and how(got["_plan"])[NOTE] == "skip" and "tune_notes" not in got and any(LIGHT_ in w and NOTE in w and "换" in w for w in got["notes"]), (how(got["_plan"]), got["notes"]))
    for atom, say in (("BUS.pan.layout", "去掉 --plan"), ("MUS.eq.bow-harsh", "用不上")):  # 声像在出计划时才定；这首歌没有弦乐
        got = look("打不开", plan_path=p0, want=[atom])
        check(f"计划重跑：点名 {atom}，打不开的说一句，不悄悄丢掉", any(atom in w and say in w for w in got["notes"]), got["notes"])
    got = look("能开", plan_path=p0, want=["VOC.comp.slow-level", "BUS.vocal.glue"])
    check("计划重跑：打开了的、总线上到时会做的，不说打不开", not any("去掉 --plan" in w or "用不上" in w for w in got["notes"]), got["notes"])
    look("一样", auto=False, want=["VOC.eq.chest"])
    both = [rows(look("两样", want=["VOC.eq.mud", "VOC.eq.chest"], **kw)["_plan"]) for kw in (dict(plan_path=tmp / "一样" / "mix-plan.yaml"), dict(auto=False))]
    both = [{k: v[k]["status"] for k in ("VOC.eq.mud", "VOC.eq.chest")} for v in both]
    check("计划重跑：同时点两个互斥的，只留一个，和重新出计划一样", both[0] == both[1] and list(both[1].values()).count("run") == 1, both)
    look("甩", auto=False, want=["SPC.echo.throw"])
    wet = [mix_run(proj, tmp / "甩了", plan_path=tmp / "甩" / "mix-plan.yaml", rep=rep, **kw)[1].delay["vocal"] for kw in ({}, {"skip": ["SPC.echo.throw"]})]
    check("计划重跑：计划里点过句尾延迟，这次 --skip 它：真的不做", np.any(wet[0]) and not np.any(wet[1]))
    got = look("推子", plan_path=p0, want=["BUS.auto.width-lift"])
    check("计划重跑：点名段落推子，加进计划", any(w["atom"] == "BUS.auto.width-lift" for w in got["_plan"]["automation"]), got["_plan"]["automation"])
    r, m = mix_run(proj, tmp / "真跑", plan_path=q, want=[NOTE], rep=rep)
    check("计划重跑：真的跑一遍，修出来的和新计划点名的逐样本一样", np.array_equal(m.out["lead_vocals"], a) and r["tune_notes"]["fixed"] == r0["tune_notes"]["fixed"], r["notes"])

    # 调从哪来
    common.write_json(proj / "project.json", {**common.read_json(proj / "project.json"), "key": None})
    k, said = vc.project_key(proj, 16.0)
    check("调：project.json 和方案都没写、也没有 chords.json，只说这两处，并告诉怎么得到一个提示", k is None and "chords.json 都没写" not in said and "project.json 和方案都没写调" in said and "sp.py chords" in said and "--key" in said, said)
    check("调：sp.py vocal 开头的说明不再说调从 chords.json 来", "chords.json 来" not in vc.__doc__ and "project.json 或方案来" in vc.__doc__)


# ===================================================================================== 分成几份同时跑
# 一份接一份要十来分钟。每份一个子进程，同时跑三份，把结果写成文件；少了哪一份的结果就算没过，所以一条都不会悄悄丢。久的排前面
PARTS = {
    "真人": (lambda d: test_accept("真人"), lambda d: test_untouched("真人"), lambda d: test_same_key("真人")),
    "尺子": (lambda d: test_probe(), lambda d: test_centre(), lambda d: test_octave(), lambda d: test_targets(), lambda d: test_bend(), lambda d: test_gate(), test_table),
    "规矩": (test_mix_rules,),
    "标准音": (test_ref,),
    "打架": (test_clash, test_in_place, test_session),
    "认人": (test_mix_voice,),
    "合成": (lambda d: test_accept("合成"), lambda d: test_untouched("合成"), lambda d: test_redo(), lambda d: test_segment(), test_melody, test_vote, lambda d: test_same_key("合成")),
    "复核": (test_overlap, test_second, lambda d: test_short(), lambda d: test_sibilant(), test_key_change, test_table_files, test_long_stem),
    "混音": (test_mix,),
    "人声链": (test_chain, test_mix_hard),
    "后期": (test_mix_post,),
}


def run_part(name: str) -> None:
    for fn in PARTS[name]:
        with tempfile.TemporaryDirectory(prefix="selftest-tune-") as d:
            fn(Path(d))


def spawn(name: str, out: Path) -> str:
    """在子进程里跑一份，结果写进 out。返回出错时要给人看的话，正常是空的。一启动就退的再跑一次（本机别的程序改了可用的 CPU 核心时会这样）。"""
    import os
    import subprocess

    for _ in range(2):
        r = subprocess.run([sys.executable, "-B", __file__, "--part", name, "--results", str(out)], capture_output=True, encoding="utf-8", errors="replace", creationflags=0x08000000 if os.name == "nt" else 0)
        if out.is_file():
            return ""
    return f"退出码 {r.returncode}：{(r.stderr or r.stdout).strip()[-1500:]}"


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_tune.py", description="修音的回归测试")
    ap.add_argument("--bench", action="store_true", help="只打印指标表")
    ap.add_argument("--json", default="", help="指标表另存一份 JSON（--bench 时）")
    ap.add_argument("--only", default="", help="合成、真人（--bench 时）")
    ap.add_argument("--part", default="", help=f"只跑这几份，逗号分开：{'、'.join(PARTS)}")
    ap.add_argument("--results", default="", help="把结果另存成 JSON（分几份跑时用）")
    a = ap.parse_args(argv)
    if a.bench:
        bench(a.only, a.json)
        return 0
    t0, want = time.time(), [w for w in a.part.replace("，", ",").split(",") if w]
    if set(want) - set(PARTS):
        print(f"没有这几份: {'、'.join(sorted(set(want) - set(PARTS)))}")
        return 2
    for name in want:
        run_part(name)
    if not want:
        with tempfile.TemporaryDirectory(prefix="selftest-tune-") as d, ThreadPoolExecutor(3) as ex:
            files = {name: Path(d) / f"{i}.json" for i, name in enumerate(PARTS)}
            for name, why in zip(files, ex.map(lambda q: spawn(*q), files.items())):
                if why:
                    check(f"“{name}”这一份跑完了", False, why)
                    continue
                got = json.loads(files[name].read_text(encoding="utf-8"))
                for q in got["results"]:
                    check(*q)
                for q in got["skips"]:
                    skip(q)
                print(f"（{name}：{len(got['results'])} 项，{got['seconds']:.0f} 秒）")
    if a.results:
        Path(a.results).write_text(json.dumps({"results": RESULTS, "skips": SKIPS, "seconds": time.time() - t0}, ensure_ascii=False), encoding="utf-8")
    ok = sum(r[1] for r in RESULTS)
    print(f"用时 {time.time() - t0:.0f} 秒" + (f"，跳过 {len(SKIPS)} 项" if SKIPS else ""))
    print(f"修音自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
