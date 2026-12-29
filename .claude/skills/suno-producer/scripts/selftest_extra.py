"""selftest_extra.py — 第 5 期几个小功能的自测（2026-12-28）：fx_extra.py（闪光混响、哇音）、moves.py 新加的 flam 和 slowed、
versions.py（补尾巴、加速版、放慢加混响版、拼接）和它在 deliver.py 里的 --sped-up / --slowed，session_fx.py 的第二个 JSFX 目录。

用法: python selftest_extra.py（或 sp.py selftest-post --only extra）
全用合成信号和临时目录，不联网，不碰项目文件，不开 REAPER。每条断言都是可以量的数和容差；全过返回 0，否则返回 1。
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import sys
import tempfile
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np
from scipy import signal

import common
import fx_base
import fx_registry
import fx_space as fs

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
    return fx_base.run(fx_registry.get(name), x, sr, params, ctx)


def db(v) -> float:
    return 10.0 * math.log10(float(np.mean(np.asarray(v, dtype=np.float64) ** 2)) + 1e-30)


def peak(v) -> float:
    return float(np.max(np.abs(v))) if np.size(v) else 0.0


def times(n, sr=SR):
    return np.arange(n) / sr


def st(v, right=1.0):
    return np.stack([v, right * v], axis=1)


def tone(f, secs, level=0.3, total=None, sr=SR):
    """一声正弦（头尾各 10 毫秒淡变），后面补静音到 total 秒。立体声、居中。"""
    n = int(secs * sr)
    v = level * np.sin(2 * np.pi * f * times(n, sr)) * np.clip(np.minimum(np.arange(n), n - 1 - np.arange(n)) / (0.01 * sr), 0, 1)
    return st(np.concatenate([v, np.zeros(max(int((total or secs) * sr) - n, 0))]))


def line_db(y, f, a, b, sr=SR) -> float:
    """a 到 b 秒里，频率 f（±12%）那条谱线有多响。"""
    s = y[int(a * sr): int(b * sr)]
    w = signal.windows.blackmanharris(s.shape[0])[:, None]
    p, fr = np.sum(np.abs(np.fft.rfft(s * w, axis=0)) ** 2, axis=1), np.fft.rfftfreq(s.shape[0], 1 / sr)
    return 10 * math.log10(float(p[(fr > f / 1.12) & (fr < f * 1.12)].sum()) / (float(np.sum(w * w)) * s.shape[0]) + 1e-30)


def steps_db(y, hop_s=0.1, sr=SR):
    hop = int(hop_s * sr)
    m = y.shape[0] // hop
    return 10 * np.log10(np.mean(y[: m * hop].reshape(m, hop, -1) ** 2, axis=(1, 2)) + 1e-30)


# ------------------------------------------------------------------------------------- 1 闪光混响
def test_shimmer() -> None:
    spans, half = [(0.55, 0.85), (1.2, 1.9), (2.6, 4.1)], SR // 2
    low = tone(440, 0.5, total=4.2, sr=half)

    def lines(**params):
        """单个正弦在混响里本来就忽大忽小，所以换六个随机种子，各段能量平均以后再比。返回 (880 比 440, 1760 比 880) 高多少 dB，各三段。"""
        acc = np.zeros((3, len(spans)))
        for seed in range(6):
            w, _ = go("shimmer", low, half, seed=seed, **params)
            acc += [[10 ** (line_db(w, f, a, b, half) / 10) for a, b in spans] for f in (440, 880, 1760)]
        return 10 * np.log10(acc[1:] / acc[:-1])
    up, two = lines()
    check("闪光：进 440 Hz，尾巴里 880 Hz 随时间冒出来（三段，一段比一段多）", bool(np.all(np.diff(up) > 1.5)) and up[-1] > up[0] + 7.0, np.round(up, 1))
    flat = lines(feedback=0.0)[0]
    check("闪光：feedback 0 就是普通混响，没有高八度", flat.max() < -45.0, np.round(flat, 1))
    one = lines(octaves=1)[1]
    check("闪光：叠两层才有 1760，也是越往后越多；只叠一层到 880 为止", two[-1] > two[0] + 6.0 and two[-1] > -10.0 and one.max() < -35.0, (np.round(two, 1), np.round(one, 1)))

    rng = np.random.default_rng(3)
    noise = np.concatenate([rng.standard_normal((3 * SR, 2)) * 0.1, np.zeros((3 * SR, 2))])
    y, plain, tall = go("shimmer", noise)[0], go("shimmer", noise, feedback=0.0)[0], go("shimmer", noise, feedback=0.9, octaves=4)[0]
    lift = [round(db(v) - db(plain), 2) for v in (y, tall)]
    check("闪光：默认只出湿声，预延时之前是静音", peak(y[: int(0.029 * SR)]) == 0.0, peak(y[: int(0.029 * SR)]))
    check("闪光：叠两层、叠四层，总电平不比普通混响响，也轻不到 3 dB", all(-3.0 < v < 0.5 for v in lift), lift)
    burst = np.zeros((11 * SR, 2))
    burst[:SR] = rng.standard_normal((SR, 2)) * 0.2
    y, _ = go("shimmer", burst, decay_s=2.0, feedback=0.9, octaves=4)
    lv = steps_db(y, 0.5)[3:]                                                   # 输入停在第 1 秒，五层预延时一共 0.15 秒
    loud = lv[: max(int(np.argmax(lv < lv[0] - 110)), 2)]
    check("闪光：开到最大也不自激，输入停了以后只降不升，最后降掉 100 dB 以上", bool(np.all(np.diff(loud) < 0.5)) and lv[-1] < lv[0] - 100.0, [round(v, 1) for v in loud])

    ping = np.zeros((9 * SR, 2))
    ping[: int(0.05 * SR)] = rng.standard_normal((int(0.05 * SR), 2)) * 0.2
    got = {}
    for want in (2.0, 6.0):
        y, _ = go("shimmer", ping, decay_s=want, hf_damp=0.0, predelay_ms=0.0)
        lv = steps_db(signal.sosfilt(signal.butter(3, [500, 8000], "band", fs=SR, output="sos"), y, axis=0))
        k = int(np.argmax(lv))
        got[want] = 0.1 * float(np.argmax(lv[k:] < lv[k] - 60.0))
    check("闪光：湿声多长听 decay_s 的（掉 60 dB 的时间误差 15% 以内）", all(abs(v / k - 1) < 0.15 for k, v in got.items()), got)
    x = tone(440, 0.5, total=4.0)
    fold = {k: fs.mono_fold_db(go("shimmer", v)[0]) for k, v in {"居中": x[: 3 * SR], "只有左边": x[: 3 * SR] * [1, 0], "左右反相": x[: 3 * SR] * [1, -1]}.items()}
    check("闪光：折成单声道不塌（掉不到 4 dB）", min(fold.values()) > -4.0, {k: round(v, 2) for k, v in fold.items()})
    check("闪光：单声道输入照样能跑，mix 0 等于原样", go("shimmer", x[:SR, :1])[0].shape == (SR, 1) and np.array_equal(go("shimmer", x[:SR], mix=0.0)[0], x[:SR]))


# ------------------------------------------------------------------------------------- 2 哇音
def fit_peak(p, fr, q, lo=150.0, hi=6000.0) -> float:
    """白噪声过了窄峰以后的谱 p，拿理论曲线（带通，Q 已知）一个个频率去套，最合的那个就是峰在哪。"""
    use = (fr > lo) & (fr < hi)
    lp, f = np.log(p[use] + 1e-30), fr[use]
    grid = np.geomspace(250, 3000, 500)
    r = [np.var(lp + np.log(1.0 + (q * (f / g - g / f)) ** 2)) for g in grid]
    return float(grid[int(np.argmin(r))])


def sweep_of(y, period_s, q, start_s=0.0, bins=20):
    """按周期把谱叠起来，返回每个相位的峰在多少 Hz。"""
    nfft, hop = 2048, 240
    f, t, z = signal.stft(y, SR, "hann", nfft, nfft - hop, axis=0, boundary=None, padded=False)
    ph = ((t - start_s) / period_s) % 1.0
    p = np.mean(np.abs(z) ** 2, axis=1)
    return [fit_peak(p[:, np.abs((ph - k / bins + 0.5) % 1.0 - 0.5) < 0.5 / bins].mean(axis=1), f, q) for k in range(bins)]


def test_wah() -> None:
    rng = np.random.default_rng(4)
    x = rng.standard_normal((16 * SR, 2)) * 0.1
    y, info = go("wah", x, mode="beat", rate_hz=0.5, mix=1.0, match_level=False)
    hz = sweep_of(y, 2.0, 5.0)
    check("哇音：按拍扫，最低到 400 Hz、最高到 1800 Hz（误差 5% 以内）", abs(min(hz) / 400 - 1) < 0.05 and abs(max(hz) / 1800 - 1) < 0.05, [round(v) for v in hz])
    check("哇音：每个来回从最低处开始，走到一半在最高处", int(np.argmin(hz)) in (0, 1, 19) and int(np.argmax(hz)) in (9, 10, 11), (int(np.argmin(hz)), int(np.argmax(hz))))
    want = np.array([400 * 4.5 ** (0.5 - 0.5 * math.cos(2 * math.pi * k / 20)) for k in range(20)])
    check("哇音：一路上峰的位置和设定的曲线对得上（平均差 5% 以内）", np.mean(np.abs(np.array(hz) / want - 1)) < 0.05, round(float(np.mean(np.abs(np.array(hz) / want - 1))), 3))
    y, info = go("wah", x[: 12 * SR], ctx={"bpm": 96}, mode="beat", note="1/2", offset_s=0.4, mix=1.0, freq_lo_hz=300.0, freq_hi_hz=2400.0)
    f, _, z = signal.stft(go("wah", x[: 6 * SR], mode="beat", rate_hz=0.05, mix=1.0, match_level=False)[0][: SR], SR, "hann", 4096, 3072, axis=0, boundary=None, padded=False)
    p, use = np.mean(np.abs(z) ** 2, axis=(1, 2)), (f > 150) & (f < 6000)
    wide = [np.var(np.log(p[use]) + np.log(1.0 + (q * (f[use] / 402 - 402 / f[use])) ** 2)) for q in np.arange(1.0, 12.1, 0.25)]
    check("哇音：峰有多窄听 q 的（停在最低处附近时量，要 5，误差 20% 以内）", abs((1.0 + 0.25 * int(np.argmin(wide))) / 5.0 - 1) <= 0.2, 1.0 + 0.25 * int(np.argmin(wide)))
    e = steps_db(signal.sosfilt(signal.butter(4, 1500, "high", fs=SR, output="sos"), y, axis=0), 0.01)
    e = e - e.mean()
    ac = np.array([np.mean(e[: e.size - k] * e[k:]) for k in range(80, 180)])
    per = 0.01 * (80 + int(np.argmax(ac)))
    hz = sweep_of(y, 1.25, 5.0, 0.4)
    check("哇音：写音符长度就按 bpm 走（96 拍的二分音符 = 1.25 秒一个来回），误差 2% 以内", abs(per / 1.25 - 1) < 0.02 and abs(info["rate_hz"] - 0.8) < 1e-6, (per, info["rate_hz"]))
    check("哇音：offset_s 说第一拍在哪，就从哪开始数", int(np.argmin(hz)) in (0, 1, 19), int(np.argmin(hz)))
    import moves as mv

    y, r = mv.apply_moves(x[: 9 * SR], SR, {"bpm": 96, "offset_s": 0.3, "moves": [{"move": "fx", "from": "b2", "to": "b4", "chain": [{"fx": "wah", "params": {"mode": "beat", "note": "1/2", "mix": 1.0}}]}]})
    a, b = (int(r[0][k] * SR) for k in ("start_s", "end_s"))
    hz = sweep_of(y[a: b], 1.25, 5.0)
    check("哇音：在 moves 里只给两小节用，也从那一段的开头最低处开始扫，段外逐样本不变", int(np.argmin(hz)) in (0, 1, 19) and np.array_equal(y[: a - SR // 50], x[: a - SR // 50]) and np.array_equal(y[b + SR // 50:], x[b + SR // 50: 9 * SR]), int(np.argmin(hz)))
    check("哇音：写了音符长度却不知道 bpm，直接说", raises(lambda: go("wah", x[:SR], mode="beat", note="1/4"), "bpm"))

    v = np.zeros((6 * SR, 2))
    for k, g in enumerate((0.0, -9.0, -18.0, 0.0, -9.0, -18.0)):                 # 一下重、一下中、一下轻
        v[k * SR: k * SR + SR // 2] = x[k * SR: k * SR + SR // 2] * 10 ** (g / 20)
    y, _ = go("wah", v, mix=1.0, match_level=False)

    def top(a):
        f, _, z = signal.stft(y[int((a + 0.15) * SR): int((a + 0.45) * SR)], SR, "hann", 2048, 1536, axis=0, boundary=None, padded=False)
        return fit_peak(np.mean(np.abs(z) ** 2, axis=(1, 2)), f, 5.0)
    hard, mid, soft = (0.5 * (top(k) + top(k + 3)) for k in range(3))
    check("哇音：跟力度走，弹得重峰就高（重 1800、中 850、轻 400 附近）", hard > 1500 and 700 < mid < 1050 and soft < 480, [round(q) for q in (hard, mid, soft)])
    quiet = go("wah", 0.1 * v, mix=1.0, match_level=False)[0]
    check("哇音：录得小声也一样扫（整段小 20 dB，出来正好小 20 dB）", db(quiet - 0.1 * y) - db(quiet) < -80.0, round(db(quiet - 0.1 * y) - db(quiet), 1))

    s = tone(1000, 4.0)
    y, _ = go("wah", s, mode="beat", rate_hz=1.0, mix=1.0)
    p, fr = np.abs(np.fft.rfft(y[:, 0] * signal.windows.blackmanharris(y.shape[0]))) ** 2, np.fft.rfftfreq(y.shape[0], 1 / SR)
    dirt = 10 * math.log10(p[np.abs(fr - 1000) > 200].sum() / p.sum())
    check("哇音：扫的时候没有咔嗒声（1 kHz 正弦，200 Hz 以外低 50 dB 以上）", dirt < -50.0, round(dirt, 1))
    _, info = go("wah", tone(110, 2.0, 0.5), mode="beat")
    hit = tone(300, 2.0, 0.5)                                                   # 低的长音大半被滤掉，要补很多；峰走到最高处时来一声很短的 1.8 kHz，能过去，一补就冒尖
    for i in range(4):
        hit[int((0.248 + 0.5 * i) * SR):][: SR // 250] += tone(1800, 0.004, 0.4)
    y, i2 = go("wah", hit, mode="beat", rate_hz=2.0, mix=1.0)
    up = 20 * math.log10(peak(y) / peak(hit))
    check("哇音：补电平最多 20 dB，峰值最多高 3 dB", info["makeup_db"] == 20.0 and 2.0 < up <= 3.05, (info["makeup_db"], i2["makeup_db"], round(up, 2)))
    t = times(6 * SR)
    pluck = st(sum(np.sin(2 * np.pi * f * h * t) * h ** -1.5 for f in (110, 165, 220) for h in range(1, 12)) * np.exp(-5.0 * (t % 0.5)) * 0.05)   # 像拨弦：低音多，越往上越少
    ear = signal.zpk2sos(*signal.bilinear_zpk([0.0] * 4, [-2 * np.pi * f for f in (20.6, 20.6, 107.7, 737.9, 12194.0, 12194.0)], 1.0, SR))           # A 曲线，另一种写法
    heard = {m: db(signal.sosfilt(ear, go("wah", pluck, mode=m, mix=1.0)[0], axis=0)) - db(signal.sosfilt(ear, pluck, axis=0)) for m in ("auto", "beat")}
    need = {m: go("wah", pluck, mode=m, mix=1.0)[1]["makeup_db"] for m in heard}
    check("哇音：补完和原来听着差不多响（A 加权差 1 dB 以内），自动扫的要补 12 dB 以上", all(abs(q) < 1.0 for q in heard.values()) and 12.5 < need["auto"] < 20.0, ({m: round(q, 2) for m, q in heard.items()}, need))


# ------------------------------------------------------------------------------------- 3 装饰音
def drum_kit(sr=SR):
    """100 拍四小节：底鼓、军鼓、踩镲。返回 (信号, 军鼓真正的起点和轻重)。军鼓偏左，后两小节的轻一些，最后一小节多一下紧跟着的滚奏。"""
    from instrument_upgrade import synth_drum

    kick, snare, hat = (synth_drum(p, sr) for p in ("kick", "snare", "hat"))
    y, beats = np.zeros((int(10.2 * sr), 2)), []

    def put(t, z, g, pan=(1.0, 1.0)):
        a = int(round(t * sr))
        m = min(len(z), y.shape[0] - a)
        y[a: a + m] += g * z[:m, None] * np.array(pan)
    for k in range(16):
        t = 0.6 * k
        if k % 4 in (1, 3):
            g = 0.6 if k < 8 else 0.4
            put(t, snare, g, (1.0, 0.6))
            beats.append((t, g))
        else:
            put(t, kick, 0.7)
        put(t + 0.3, hat, 0.12)
    put(0.6 * 15 + 0.1, snare, 0.62, (1.0, 0.6))                              # 滚奏的第二下：最重，但前面 100 毫秒就有一下
    return y, beats


def test_flam() -> None:
    import moves as mv

    x, snares = drum_kit()

    def run(v=x, **m):
        return mv.apply_moves(v, SR, {"bpm": 100, "moves": [{"move": "flam", **m}]})

    def spots(z, v=x):
        """改动落在哪几处：每处的 (起点, 终点, 差值)。"""
        d = z - v
        on = np.flatnonzero(np.any(d != 0, axis=1))
        return [(g[0], g[-1] + 1, d[g[0]: g[-1] + 1]) for g in np.split(on, np.flatnonzero(np.diff(on) > SR // 20) + 1)] if on.size else []
    y, rec = run(at=["b1.2", "b2.4"])                                           # 第 1 小节第 2 拍 0.6 秒，第 2 小节第 4 拍 4.2 秒
    s = spots(y)
    true = [0.6, 4.2]
    check("装饰音：点了哪几拍，就只在那几拍前面多出一下", len(s) == 2 and len(rec[0]["hits"]) == 2 and all(b <= int(t * SR) and a > int((t - 0.022) * SR) for (a, b, _), t in zip(s, true)), [(a / SR, b / SR) for a, b, _ in s])
    lead = [1000 * (t - (a + int(np.argmax(np.max(np.abs(d), axis=1) > 0.1 * peak(d)))) / SR) for (a, _, d), t in zip(s, true)]
    check("装饰音：早 20 毫秒（误差 1 毫秒以内）", all(abs(v - 20) < 1.0 for v in lead), np.round(lead, 2))
    top = [peak(x[int(t * SR): int((t + 0.03) * SR)]) for t in true]
    gap = [20 * math.log10(peak(d) / p) for (_, _, d), p in zip(s, top)]
    check("装饰音：比重音低 8 dB（误差 0.5 dB 以内），左右位置和重音一样", all(abs(v + 8) < 0.5 for v in gap) and all(abs(math.sqrt(np.sum(d[:, 1] ** 2) / np.sum(d[:, 0] ** 2)) - 0.6) < 0.02 for _, _, d in s), np.round(gap, 2))
    m = np.ones(len(x), bool)
    for a, b, _ in s:
        m[a: b] = False
    check("装饰音：没点到的地方、重音本身，逐样本不变", np.array_equal(y[m], x[m]) and np.array_equal(y[int(0.6 * SR): int(4.15 * SR)], x[int(0.6 * SR): int(4.15 * SR)]))
    q = int(0.58 * SR)
    before, after = db(y[q - int(0.004 * SR): q - int(0.0015 * SR)]), db(y[q: q + int(0.006 * SR)])
    check("装饰音：听得出是一个起音（6 毫秒里电平跳起来 20 dB 以上，原来那里没有）", after - before > 20.0 and db(x[q: q + int(0.006 * SR)]) - before < 3.0, (round(after - before, 1), round(db(x[q: q + int(0.006 * SR)]) - before, 1)))
    y2, _ = run(at=0.633, ahead_ms=45, gain_db=-12)
    s2 = spots(y2)
    a, b, d = s2[0]
    lead = 1000 * (0.6 - (a + int(np.argmax(np.max(np.abs(d), axis=1) > 0.1 * peak(d)))) / SR)
    check("装饰音：位置写偏 33 毫秒也对得上那一下；早多少、轻多少听参数的", len(s2) == 1 and abs(lead - 45) < 1.0 and abs(20 * math.log10(peak(d) / top[0]) + 12) < 0.5, (round(lead, 2), round(20 * math.log10(peak(d) / top[0]), 2)))
    y3, rec = run(**{"from": "b1", "to": "b5", "count": 4})
    want = [t for t, g in snares if g > 0.5]                                    # 最重的四下在前两小节；滚奏的第二下更重，但要跳过
    check("装饰音：自动挑最重的几下军鼓，滚奏里紧跟着的那一下跳过", len(rec[0]["hits"]) == 4 and all(abs(h["hit_s"] - t) < 0.002 for h, t in zip(rec[0]["hits"], want)) and len(spots(y3)) == 4, rec[0]["hits"])
    y4, rec = run(at=1.05)
    check("装饰音：那里没有起音就不动，写明原因", np.array_equal(y4, x) and "没有起音" in rec[0].get("warning", ""), rec)
    check("装饰音：位置写错直接说（两种都写、都不写、空的）", all(raises(lambda k=k: run(**k), "flam") for k in ({"at": 1.0, "from": 0.0, "to": 2.0}, {}, {"at": []})))
    k5, rec = run(at=["b1.1", "b2.1"], piece="kick")
    s5 = spots(k5)
    check("装饰音：也能点底鼓；太靠近开头放不下的那一下跳过并说明", len(s5) == 1 and 0 < 2.4 - s5[0][0] / SR < 0.022 and "头尾" in rec[0].get("warning", ""), rec)


# ------------------------------------------------------------------------------------- 4 放慢降调的人声
def pitch_of(v, sr=SR) -> float:
    """单音的频率：加窗、补零、抛物线插值。"""
    w = signal.windows.blackmanharris(len(v))
    p = np.abs(np.fft.rfft(v * w, 4 * len(v)))
    i = int(np.argmax(p))
    a, b, c = np.log(p[i - 1: i + 2] + 1e-30)
    return (i + 0.5 * (a - c) / (a - 2 * b + c)) * sr / (4 * len(v))


def test_slowed_vocal() -> None:
    import moves as mv

    x = np.zeros((8 * SR, 2))
    x[2 * SR: 4 * SR] = tone(440, 2.0, 0.3)
    x[5 * SR: 6 * SR] = tone(660, 1.0, 0.3)

    def run(**m):
        return mv.apply_moves(x, SR, {"bpm": 120, "moves": [{"move": "slowed", **m}]})
    y, rec = run(**{"from": "b2", "to": "b3"})                                  # 2 到 4 秒
    d = y - x
    on = np.flatnonzero(np.max(np.abs(d), axis=1) > 1e-6)
    check("放慢人声：只加在这一句和它拖长的地方，别处逐样本不变", np.array_equal(y[: 2 * SR], x[: 2 * SR]) and np.array_equal(y[int(4.51 * SR):], x[int(4.51 * SR):]) and on[0] >= 2 * SR, (on[0] / SR, on[-1] / SR))
    long = (on[-1] - on[0]) / SR
    check("放慢人声：0.8 倍，2 秒变 2.5 秒", abs(long / 2.5 - 1) < 0.01, round(long, 3))
    f = pitch_of(d[int(2.3 * SR): int(4.2 * SR), 0])
    check("放慢人声：音高一起降到 0.8 倍（误差 0.1% 以内）", abs(f / 352 - 1) < 1e-3, round(f, 3))
    lv = db(d[int(2.3 * SR): int(4.2 * SR)]) - db(x[int(2.3 * SR): int(3.8 * SR)])
    check("放慢人声：比原句低 9 dB（误差 0.5 dB 以内）", abs(lv + 9) < 0.5, round(lv, 2))
    y, rec = run(**{"from": 2.0, "to": 4.0, "rate": 0.9, "delay_s": 0.5, "gain_db": -6, "lpf_hz": 0})
    d = y - x
    on = np.flatnonzero(np.max(np.abs(d), axis=1) > 1e-6)
    f = pitch_of(d[int(2.8 * SR): int(4.5 * SR), 0])
    check("放慢人声：倍率、晚多久、多大声都听参数的", abs(f / 396 - 1) < 1e-3 and abs(on[0] / SR - 2.5) < 0.002 and abs(db(d[int(2.8 * SR): int(4.5 * SR)]) - db(x[int(2.3 * SR): int(3.8 * SR)]) + 6) < 0.3, (round(f, 2), on[0] / SR))
    x[2 * SR: 4 * SR] = tone(8000, 2.0, 0.3)
    cut = [line_db(run(**{"from": 2.0, "to": 4.0, "lpf_hz": hz})[0] - x, 6400, 2.3, 4.2) for hz in (4000, 0)]
    check("放慢人声：垫的那份切掉高频（4 kHz 低通在 6.4 kHz 处低 8.8 dB）", abs(cut[0] - cut[1] + 8.8) < 1.0, round(cut[0] - cut[1], 2))
    x[7 * SR + SR // 2:] = tone(440, 0.5, 0.3)
    y, rec = run(**{"from": 7.5, "to": 8.0})
    check("放慢人声：文件末尾放不下就截掉淡出并说明，长度不变", y.shape == x.shape and "末尾" in rec[0].get("warning", "") and peak((y - x)[-8:]) < 1e-3, (rec, peak((y - x)[-8:])))


# ------------------------------------------------------------------------------------- 5 补尾巴
def cli(*argv) -> tuple[int, str]:
    import versions

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = versions.main([str(a) for a in argv])
    return code, buf.getvalue()


CHORD = (110.0, 220.0, 277.18, 329.63, 440.0, 659.26)


def chord(secs, level=0.12, sr=SR):
    t = times(int(secs * sr), sr)
    v = level * sum(np.sin(2 * np.pi * f * t + k) / (1 + 0.4 * k) for k, f in enumerate(CHORD))
    return st(v * np.minimum(t / 0.01, 1.0), 0.7)


def click_db(y, c, sr=SR) -> float:
    """位置 c 前后 2 毫秒里 6 kHz 以上的尖峰，相对整段响度多少 dB。硬切、有台阶时很大。"""
    h = signal.sosfiltfilt(signal.butter(4, 6000, "high", fs=sr, output="sos"), y, axis=0)
    w = int(0.002 * sr)
    return 20 * math.log10(peak(h[max(c - w, 0): c + w]) + 1e-12) - db(y[max(c - sr // 5, 0): c])


def test_tail() -> None:
    from versions import VersionError, rebuild_tail

    x = chord(3.0)
    k = x.shape[0] - SR // 100
    x = x[: k + int(np.argmax(np.abs(x[k:, 0]))) + 1]                           # 正好断在波峰上：硬切的台阶最大
    n = x.shape[0]
    y, info = rebuild_tail(x, SR)
    check("补尾巴：断点以前逐样本不变，后面接上了一段", info["applied"] and np.array_equal(y[:n], x) and y.shape[0] > n + SR, info)
    hard = np.concatenate([x, np.zeros((SR, 2))])
    d = np.max(np.abs(np.diff(y, axis=0)), axis=1)
    check("补尾巴：接缝没有台阶（那一步不比前 20 毫秒里最大的一步大）", d[n - 1] <= 1.05 * d[n - SR // 50: n - 1].max() and np.max(np.abs(np.diff(hard, axis=0)), axis=1)[n - 1] > 2.0 * d[n - SR // 50: n - 1].max(), round(float(d[n - 1] / d[n - SR // 50: n - 1].max()), 3))
    c = [click_db(v, n) for v in (y, hard)]
    check("补尾巴：听不到咔嗒（6 kHz 以上的尖峰比硬切低 30 dB 以上）", c[0] < c[1] - 30.0, np.round(c, 1))
    lv = np.array([db(y[n + int(a * SR): n + int((a + 0.02) * SR)]) for a in np.arange(0, 0.1, 0.02)]) - db(x[-SR // 10:])
    check("补尾巴：接上以后不突然变响、也没有空洞（前 100 毫秒每 20 毫秒都在 −8 到 +1 dB 之间，平均比断点前低 2 dB）", lv.min() > -8.0 and lv.max() < 1.0 and abs(lv.mean() + 2.0) < 0.8, np.round(lv, 1))
    s = steps_db(y[n:], 0.1)
    fall = np.polyfit(0.1 * np.arange(2, 14), s[2:14], 1)[0]
    check("补尾巴：按给的混响长度自然往下落（2.5 秒掉 60 dB，误差三成以内）", abs(-60.0 / fall / 2.5 - 1) < 0.3, round(-60.0 / fall, 2))
    p, fr = np.sum(np.abs(np.fft.rfft(y[n + SR // 10: n + SR] * np.hanning(SR - SR // 10)[:, None], axis=0)) ** 2, axis=1), np.fft.rfftfreq(SR - SR // 10, 1 / SR)
    other = p[np.min(np.abs(fr[:, None] - np.array(CHORD)), axis=1) > 20.0].sum() / p.sum()
    hiss = 10 * math.log10(p[fr > 4000].sum() / p.sum() + 1e-30)
    check("补尾巴：尾巴里还是原来那个和弦，没有多出一层“嚓”（和弦音 ±20 Hz 以外不到 2%，4 kHz 以上低 80 dB）", other < 0.02 and hiss < -80.0, (round(float(other), 4), round(hiss, 1)))
    check("补尾巴：最后 1 秒低于 −50 dBFS，最后一个样本是零", db(y[-SR:]) < -50.0 and peak(y[-1:]) < 1e-5, (round(db(y[-SR:]), 1), peak(y[-1:])))
    z, i2 = rebuild_tail(np.concatenate([x, np.zeros((2 * SR, 2))]), SR)
    check("补尾巴：断了以后跟着一段空白的，也找得到断点", i2["applied"] and np.array_equal(z[:n], x) and np.array_equal(z[n: n + SR], y[n: n + SR]), i2)
    long, i3 = rebuild_tail(x, SR, decay_s=5.0)
    check("补尾巴：混响调长，尾巴就长", i3["tail_s"] > 1.5 * info["tail_s"] and db(long[-SR:]) < -50.0, (info["tail_s"], i3["tail_s"]))
    e = np.minimum(1.0, 10 ** (-60 * (times(n) - 1.0) / 1.5 / 20))[:, None]
    soft, i4 = rebuild_tail(x * e, SR)
    check("补尾巴：自己已经收住的不动；没有声音的不动；太短的直接说", not i4["applied"] and np.array_equal(soft, x * e) and not rebuild_tail(np.zeros((SR, 2)), SR)[1]["applied"] and raises(lambda: rebuild_tail(x[-SR // 50:], SR), "30 毫秒"), i4)
    hot = np.clip(x / peak(x) * 0.98, -1, 1)
    check("补尾巴：很响的地方断的，尾巴的峰也不超过原来的峰；单声道照样能补", peak(rebuild_tail(hot, SR)[0][n:]) <= peak(hot) and rebuild_tail(x[:, :1], SR)[1]["applied"], peak(rebuild_tail(hot, SR)[0][n:]))
    with tempfile.TemporaryDirectory(prefix="extra-") as t:
        d = Path(t)
        common.write_wav(d / "断了 a.wav", x, SR)
        sha = common.sha256_file(d / "断了 a.wav")
        code, out = cli("tail", d / "断了 a.wav", "--out", d / "补好.wav")
        a, _ = common.read_audio(d / "断了 a.wav")
        b, sr = common.read_audio(d / "补好.wav")
        rep = json.loads((d / "补好.versions.json").read_text(encoding="utf-8"))
        check("补尾巴：命令写新文件和说明，断点以前和原文件逐样本一样，原文件不动", code == 0 and sr == SR and np.array_equal(a, b[: len(a)]) and common.sha256_file(d / "断了 a.wav") == sha and rep["sources"][0]["sha256"] == sha and rep["kind"] == "tail" and "断点以前一个样本都没变" in out, out)
        common.write_wav(d / "淡了 b.wav", cut_off(x, 8, "升余弦"), SR)
        code, out = cli("tail", d / "淡了 b.wav", "--out", d / "补好 b.wav")
        a, b = common.read_audio(d / "淡了 b.wav")[0], common.read_audio(d / "补好 b.wav")[0]
        i = json.loads((d / "补好 b.versions.json").read_text(encoding="utf-8"))["tail"]
        c = int(round(i["cut_at_s"] * SR))
        check("补尾巴：断口带淡出的，说明和报告里写清去掉了多少、从哪里开始改，那里以前逐样本一样", code == 0 and 8.0 <= i["fade_ms"] <= 20.0 and abs(c / SR + i["fade_ms"] / 1000 - n / SR) < 0.0005 and np.array_equal(a[:c], b[:c]) and f"{i['fade_ms']:.1f} 毫秒的淡出" in out and f"从 {i['cut_at_s']:.3f} 秒开始" in out, (out, i))
        check("补尾巴：不许覆盖输入、找不到文件，返回 2", cli("tail", d / "断了 a.wav", "--out", d / "断了 a.wav")[0] == 2 and cli("tail", d / "没有.wav", "--out", d / "x.wav")[0] == 2 and common.sha256_file(d / "断了 a.wav") == sha)
    assert issubclass(VersionError, ValueError)


CURVES = {"直线": lambda u: u, "升余弦": lambda u: 0.5 - 0.5 * np.cos(np.pi * u)}


def cut_off(x, ms, curve, sr=SR):
    """最后 ms 毫秒淡到零，再按 24 位取整：剪过的文件常见的样子。"""
    y, k = np.array(x, dtype=np.float64), int(ms * sr / 1000)
    if k:
        y[-k:] *= CURVES[curve]((k - 1 - np.arange(k)) / k)[:, None]
    return np.round(y * 2.0 ** 23) / 2.0 ** 23


def slide_db(v, sr, ms):
    """每 1 毫秒看一次、一次 ms 毫秒的响度。"""
    n = int(ms * sr / 1000)
    c = np.concatenate([[0.0], np.cumsum(np.mean(v ** 2, axis=1))])
    i = np.arange(0, v.shape[0] - n + 1, sr // 1000)
    return 10 * np.log10((c[i + n] - c[i]) / n + 1e-20)


def seam(x, y, c, sr):
    """接点 c 前后：样本峰、真峰比断点前 300 毫秒高多少 dB；接点前 20 到后 80 毫秒里，5 毫秒一格最轻的比断点前最轻的一格低多少，
    20 毫秒一格最轻的比断点前平均低多少（断点前自己就有起伏，和弦、低音 5 毫秒一格能差 9 dB，所以和同样量法比）。"""
    old, new, near = x[max(c - 3 * sr // 10, 0): c], np.round(y[c:] * 2.0 ** 23) / 2.0 ** 23, y[c - sr // 50: c + 2 * sr // 25]
    up = lambda v: signal.resample_poly(v, 4, 1, axis=0)
    tp = [peak(up(y[c - 64: c + sr])[256:]), max(peak(up(old)[:-64]), peak(old))]
    level = min(db(old[-sr // 10:]), db(old[-3 * sr // 100:]))
    return 20 * math.log10(peak(new) / peak(old)), 20 * math.log10(tp[0] / tp[1]), slide_db(near, sr, 5).min() - slide_db(old[-sr // 5:], sr, 5).min(), slide_db(near, sr, 20).min() - level


def test_tail_fades() -> None:
    """断口带着一小段淡出的、本来就很满的：不爆，也不先塌下去再冒出混响。24 kHz 跑，混响的冲激响应只算一次，快一大半。"""
    import functools

    real, fs.synth_ir = fs.synth_ir, functools.lru_cache(None)(fs.synth_ir)
    try:
        _tail_fades()
    finally:
        fs.synth_ir = real


def _tail_fades() -> None:
    from versions import rebuild_tail

    sr = 24000
    t, rng = times(2 * sr, sr), np.random.default_rng(3)
    sines = lambda fr, amp: amp * sum(np.sin(2 * np.pi * f * t + i) for i, f in enumerate(fr))
    square = 0.89 * np.sign(np.sin(2 * np.pi * 110 * t))
    src = {"纯音": st(sines([220.5], 0.97)), "和弦": st(sines([220, 277.2, 329.6], 0.2), 0.9), "低音": st(sines([55, 110], 0.3)), "噪声": 0.1 * rng.standard_normal((2 * sr, 2)),
           "假歌": song(3.3, sr)[-2 * sr:], "满幅方波": st(square)}
    got, wrong = {}, []
    for name, x in src.items():
        for ms in (0, 1, 2, 3, 5, 8, 12, 20, 40):
            for curve in list(CURVES)[: 2 if ms else 1]:
                z = cut_off(x, ms, curve, sr)
                y, i = rebuild_tail(z, sr)
                c = int(round(i["cut_at_s"] * sr))
                got[name, ms, curve] = seam(z, y, c, sr)
                gone = 1000 * (z.shape[0] - c) / sr
                if not i["applied"] or not np.array_equal(y[:c], z[:c]) or not (gone < 0.5 if not ms else 0.8 * ms * (ms > 1) <= gone <= 2.2 * ms + 6):
                    wrong.append((name, ms, curve, round(gone, 1), i.get("note")))
    for f in (110.0, 441.3, 997.0):
        z = cut_off(st(sines([f], 0.97)), 0, "直线", sr)
        got[f"纯音 {f}", 0, ""] = seam(z, rebuild_tail(z, sr)[0], z.shape[0], sr)
    v = np.array(list(got.values()))
    keys = list(got)
    say = lambda col, bad: [(keys[k], np.round(v[k], 1)) for k in np.flatnonzero(bad(v[:, col]))[:4]] or np.round((v[:, col].min(), v[:, col].max()), 2)
    check(f"补尾巴：断口带 0 到 40 毫秒淡出（直线、升余弦）的纯音、和弦、低音、噪声、假歌、满幅方波，共 {len(got)} 种，接点以后的样本峰都不超过断点前", np.all(v[:, 0] <= 0.0), say(0, lambda q: q > 0.0))
    check("补尾巴：同样这些，真峰也不超过断点前（0.03 dB 以内）", np.all(v[:, 1] <= 0.03), say(1, lambda q: q > 0.03))
    check("补尾巴：同样这些，接点附近 5 毫秒一格的响度不比断点前低 6 dB 以上", np.all(v[:, 2] >= -6.0), say(2, lambda q: q < -6.0))
    check("补尾巴：同样这些，20 毫秒一格的也不低 6 dB 以上，没有先断掉再冒出混响", np.all(v[:, 3] >= -6.0), say(3, lambda q: q < -6.0))
    check("补尾巴：同样这些，硬断的一个样本不去；带淡出的从淡出开始的地方接，再往前逐样本不变", not wrong, wrong[:4])
    long = {(n, ms, c): rebuild_tail(cut_off(src[n], ms, c, sr), sr)[1] for n in ("和弦", "噪声", "假歌") for ms in (300, 500, 1000) for c in CURVES}
    check("补尾巴：几百毫秒以上的淡出是音乐自己收尾，不动", not any(i["applied"] for i in long.values()), [k for k, i in long.items() if i["applied"]])
    got = {}
    for name in ("和弦", "噪声", "假歌"):
        for ms in (500, 1000, 2000):
            for last in (0, 5):                                                 # 正在淡出，还剩四分之一就被剪断了；一半的例子剪的时候又顺手淡了 5 毫秒
                z = cut_off(cut_off(src[name], ms, "直线", sr)[: -int(0.25 * ms * sr / 1000)], last, "升余弦", sr)
                y, i = rebuild_tail(z, sr)
                got[name, ms, last] = (i["applied"], i["fade_ms"], round(seam(z, y, int(round(i["cut_at_s"] * sr)), sr)[0], 1) if i["applied"] else i["note"])
    for name, ms, down in (("和弦", 150, 24), ("噪声", 100, 21)):                      # 音乐停了，只剩很轻的一点余音，响了一小会儿就被剪断
        z = src[name].copy()
        z[-ms * sr // 1000:] *= 10 ** (-down / 20)
        y, i = rebuild_tail(cut_off(z, 0, "直线", sr), sr)
        got[name, "余音", 0] = (i["applied"], i["fade_ms"], 0.0 if i["applied"] else i["note"])
    check("补尾巴：正在变轻、还没轻完就被剪断的不算自己收尾，照样补，也不爆", all(v[0] and (v[1] == 0.0 if not k[2] else 3.0 <= v[1] <= 12.0) and v[2] <= 0.0 for k, v in got.items()), got)


    from versions import _carry_on

    got = {}
    for name in ("纯音", "和弦", "低音", "噪声", "假歌"):
        for ms in (0, 1, 3, 8):
            past = cut_off(src[name], ms, "直线", sr)[-sr // 5:]
            got[name, ms] = round(20 * math.log10(peak(_carry_on(past, 3 * sr // 50, sr // 50)) / peak(past)), 2)
    check("补尾巴：往下续波形时，最后几个样本和前面对不上（没认出来的淡出）也不冲上去几十 dB（最多高 6 dB，剩下的由限峰收住）", all(v <= 6.0 for v in got.values()), {k: v for k, v in got.items() if v > 6.0} or max(got.values()))


# ------------------------------------------------------------------------------------- 6 变速、加速版、放慢加混响版
def song(secs=12.0, sr=SR, level=0.05, seed=6, pilot=440.0, bpm=120.0, shift=0.0):
    """一段假歌：底鼓、军鼓、和弦、噪声，另有一条 440 Hz 的长音好量音高。shift 让鼓整体晚一点。"""
    from instrument_upgrade import synth_drum

    rng, n = np.random.default_rng(seed), int(secs * sr)
    y, kick, snare = np.zeros((n, 2)), synth_drum("kick", sr), synth_drum("snare", sr)
    for k in range(int(secs * bpm / 60) + 1):
        a = int((k * 60 / bpm + shift) * sr)
        z = (kick if k % 2 == 0 else snare) * (4.0 if k % 2 == 0 else 2.5)
        if a < n:
            y[a: a + len(z)] += z[: n - a, None]
    t = times(n, sr)
    y += st(sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6)) for f in (110, 164.81, 277.18)) * 0.5)
    y += st(1.2 * np.sin(2 * np.pi * pilot * t))
    return level * (y + 0.1 * rng.standard_normal((n, 2)))


def pilot_hz(y, near, sr=SR) -> float:
    v = signal.sosfiltfilt(signal.butter(3, [near / 1.1, near * 1.1], "band", fs=sr, output="sos"), y[:, 0])
    return pitch_of(v[sr // 2: -sr // 2], sr)


def meter(path) -> tuple[float, float]:
    """ffmpeg 的 ebur128 量文件：积分响度、真峰值。和母带脚本里的量法不是同一份代码。"""
    from analyze_audio import ebur128

    m = ebur128(path)
    return m["integrated_lufs"], m["true_peak_dbtp"]


def test_versions() -> None:
    import versions as V

    x = st(0.4 * np.sin(2 * np.pi * 440 * times(8 * SR)), 0.5)
    bad = {}
    for rate in (1.25, 0.85, 1.1, 0.5):
        y = V.speed(x, SR, rate)
        bad[rate] = (abs(y.shape[0] * rate / x.shape[0] - 1), abs(pitch_of(y[SR // 2: -SR // 2, 0]) / (440 * rate) - 1))
    check("变速：时长和音高的比例误差都小于 0.1%", all(max(v) < 1e-3 for v in bad.values()), bad)
    p = np.zeros((6 * SR, 2))
    p[[SR, 3 * SR, 5 * SR]] = 1.0
    at = [np.argmax(np.abs(V.speed(p, SR, 1.25)[int(t * SR / 1.25) - 500: int(t * SR / 1.25) + 500, 0])) - 500 for t in (1, 3, 5)]
    check("变速：每个时刻都落在该在的地方（差不到 1 个样本），左右一起变", max(map(abs, at)) <= 1 and np.allclose(V.speed(x, SR, 1.25)[:, 1], 0.5 * V.speed(x, SR, 1.25)[:, 0], atol=1e-9), at)
    hi = {f: db(V.speed(st(0.4 * np.sin(2 * np.pi * f * times(4 * SR))), SR, 1.25)[SR: -SR]) - db(x[:, :1]) for f in (22000, 21000, 15000)}
    check("变速：加速后超出上限的高频滤掉，不折回来（22、21 kHz 剩不到 −90 dB，15 kHz 不受影响）", hi[22000] < -90 and hi[21000] < -90 and abs(hi[15000]) < 0.1, {k: round(v, 1) for k, v in hi.items()})

    with tempfile.TemporaryDirectory(prefix="extra-") as t:
        d = Path(t)
        src = d / "歌.wav"
        s = song()
        common.write_wav(src, s, SR)
        sha = common.sha256_file(src)
        code, out = cli("sped-up", src, "--out", d / "v")
        f = d / "v" / "歌_sped-up_x1.25_24bit.wav"
        y, sr = common.read_audio(f)
        rep = json.loads(f.with_suffix(".versions.json").read_text(encoding="utf-8"))
        lufs, tp = meter(f)
        import soundfile as sf

        check("加速版：文件名写着倍率，24 位，采样率不变，原文件不动", code == 0 and sr == SR and sf.info(str(f)).subtype == "PCM_24" and common.sha256_file(src) == sha, out)
        check("加速版：时长 ÷1.25、音高 ×1.25，误差小于 0.1%", abs(y.shape[0] * 1.25 / s.shape[0] - 1) < 1e-3 and abs(pilot_hz(y, 550) / 550 - 1) < 1e-3, (y.shape[0] / SR, pilot_hz(y, 550)))
        check("加速版：ffmpeg 复核 −14 ±0.5 LUFS，真峰值不超过 −1 dBTP", abs(lufs + 14) <= 0.5 and tp <= -1.0 + 0.05, (lufs, tp))
        check("加速版：说明里写清是派生版本、倍率、升几个半音、来源", rep["derived"] is True and rep["rate"] == 1.25 and abs(rep["semitones"] - 3.863) < 1e-3 and rep["source"]["sha256"] == sha and "1.25" in rep["note"], rep["note"])
        code, out = cli("slowed", src, "--out", d / "v")
        f = d / "v" / "歌_slowed-reverb_x0.85_24bit.wav"
        y, sr = common.read_audio(f)
        rep = json.loads(f.with_suffix(".versions.json").read_text(encoding="utf-8"))
        lufs, tp = meter(f)
        end = s.shape[0] / 0.85
        check("放慢版：文件名写着倍率，音高 ×0.85（误差小于 0.1%），变速后的时长误差小于 0.1%", code == 0 and abs(pilot_hz(y[: int(end)], 374) / 374 - 1) < 1e-3 and abs(rep["speed_only_duration_s"] * SR / end - 1) < 1e-3, (out, pilot_hz(y[: int(end)], 374)))
        check("放慢版：ffmpeg 复核 −14 ±0.5 LUFS，真峰值不超过 −1 dBTP", abs(lufs + 14) <= 0.5 and tp <= -1.0 + 0.05, (lufs, tp))
        tail = steps_db(y[int(end) + SR // 5:], 0.1)
        rt = -60.0 / np.polyfit(0.1 * np.arange(12), tail[:12], 1)[0]
        check("放慢版：歌停了以后真有一段混响，掉 60 dB 要 2.5 秒以上", tail[0] > -50.0 and 2.5 <= rt < 4.5, (round(tail[0], 1), round(rt, 2)))
        check("放慢版：尾巴收干净（最后 1 秒低于 −50 dBFS，最后一个样本是零）", db(y[-SR:]) < -50.0 and peak(y[-1:]) < 1e-4, (round(db(y[-SR:]), 1), peak(y[-1:])))
        loud, sharp = np.clip(6.0 * s / peak(s), -1, 1), 0.25 * s / peak(s)
        for i in range(12):                                                     # 每半秒一个很尖的点：拉到 −14 LUFS 就会冒过 −1 dBTP，要靠限幅
            sharp[int(i * 0.5 * SR) + 100:][: SR // 250] += tone(1500, 0.004, 0.9)
        got = {}
        for k, v in (("很响", loud), ("很尖", sharp)):
            common.write_wav(d / f"{k}.wav", v[: 6 * SR], SR)
            r = V.make_version("sped-up", d / f"{k}.wav", d / "w", k, 1.1)
            got[k] = (*meter(r["file"]), r["loudness"]["max_gain_reduction_db"], Path(r["file"]).name == f"{k}_sped-up_x1.1_24bit.wav" and not r["problems"])
        check("加速版：本来就压得很响的、尖峰很多的，都回到 −14 LUFS、−1 dBTP 以内", all(abs(v[0] + 14) <= 0.5 and v[1] <= -1.0 + 0.05 and v[3] for v in got.values()) and got["很尖"][2] > 1.0, got)
        check("版本：倍率、混响长度超出范围直接说", cli("sped-up", src, "--out", d, "--rate", 0.9)[0] == 2 and cli("slowed", src, "--out", d, "--rate", 1.2)[0] == 2 and cli("slowed", src, "--out", d, "--decay", 1.0)[0] == 2)
        real = common.find_tool
        try:
            common.find_tool = lambda name: None
            check("版本：没有 ffmpeg 就不做，返回 3", cli("sped-up", src, "--out", d / "x")[0] == 3 and not (d / "x").exists())
        finally:
            common.find_tool = real


# ------------------------------------------------------------------------------------- 7 拼接
def part(x, a, b, name="p"):
    return {"x": x, "a": int(round(a * SR)), "b": int(round(b * SR)), "name": name}


def test_splice() -> None:
    import versions as V

    s = song(16.0)
    c = 8 * SR

    def err(y, ref=s, span=SR // 4):
        return db(y[c - span: c + span] - ref[c - span: c + span]) - db(ref[c - span: c + span])
    y, r = V.splice([part(s, 0, 8), part(s, 8, 16)], SR, 0.5)
    check("拼接：同一首歌切开再接回去，接缝误差小于 −40 dB，长度不变", err(y) < -40.0 and y.shape == s.shape and r[0]["similarity"] > 0.999, (round(err(y), 1), r[0]))
    lags = {}
    for off in (0.067, -0.11, 0.24):                                            # 后一段的起点写偏了，半拍 = 0.25 秒以内
        y, r = V.splice([part(s, 0, 8), part(s, 8 + off, 16)], SR, 0.5)
        lags[off] = (r[0]["lag_ms"], round(err(y), 1))
    check("拼接：起点写偏半拍以内能自己找回来，误差照样小于 −40 dB", all(abs(v[0] + 1000 * k) < 0.05 and v[1] < -40.0 for k, v in lags.items()), lags)
    a, b = s[:c], s[c:]                                                         # 两个文件正好切在接点上，两边都没有余量
    y, r = V.splice([part(a, 0, 8), part(b, 0, 8)], SR, 0.5)
    check("拼接：两边都没有余量、正好接得上的，直接接（逐样本等于原样）", np.array_equal(y, s) and r[0]["fade"] == "直接接", r[0])

    o = song(16.0, seed=9, shift=0.045, level=0.05)                             # 另一个版本：鼓晚 45 毫秒，和弦相位、噪声都不一样
    t6 = times(6 * SR)
    pa, pb = (st(sum(0.1 * np.sin(2 * np.pi * f * t6 + q * k) for k, f in enumerate(CHORD)), 0.8) for q in (1.0, 2.7))   # 同一个和弦，相位不同
    y, r = V.splice([part(pa, 0, 3), part(pb, 3, 6)], SR, 0.5)
    j, w = 3 * SR, [0.045, 0.043, 0.033, 0.023, 0.013, 0.005, 0.003, 0.0]
    k = j + int(np.argmax(np.max(np.abs(pa[j: j + 480] - pb[j: j + 480]), axis=1)))
    clicks = [click_db(np.concatenate([pa[:k], pb[k:]]), k), max(click_db(y, j - int(v * SR)) for v in w)]
    check("拼接：不同的两版接起来没有咔嗒（从淡化开始到接点，6 kHz 以上的尖峰都比硬接低 40 dB 以上）", clicks[1] < clicks[0] - 40.0 and r[0]["similarity"] < 0.9, (np.round(clicks, 1), r[0]["similarity"]))
    hard = [np.concatenate([np.zeros((SR, 2)), pa[:j]]), np.concatenate([pb[k:], np.zeros((SR, 2))])]
    y, r = V.splice([part(hard[0], 1, 4), part(hard[1], 0, 1.5)], SR, 0.5)
    n = int(round(r[0]["at_s"] * SR))
    check("拼接：两边都没有余量、又接不上的，各收 5 毫秒，也没有咔嗒", r[0]["fade"].startswith("两边各收") and max(click_db(y, n - 240), click_db(y, n), click_db(y, n + 240)) < clicks[0] - 20.0, (r[0]["fade"], round(max(click_db(y, n - 240), click_db(y, n), click_db(y, n + 240)), 1)))
    y, r = V.splice([part(s, 0, 8), part(o, 8, 16)], SR, 0.5)
    from cut_audio import refine_onset

    m = signal.sosfilt(signal.butter(2, 150, "low", fs=SR, output="sos"), y.mean(axis=1))
    beats = [refine_onset(m, SR, t) / SR for t in (6.0, 7.0, 8.0, 9.0, 10.0)]   # 底鼓每 1 秒一下
    gaps = np.diff(beats)
    check("拼接：不同的两版也对到拍上（接点两边底鼓的间隔差不到 12 毫秒；不对的话是 45 毫秒）", np.max(np.abs(gaps - 1.0)) < 0.012 and not r[0]["how"].startswith("同一段"), (np.round(gaps, 4), r[0]["lag_ms"], r[0]["how"]))
    warn = {g: V.splice([part(s, 0, 8), part(o * 10 ** (g / 20), 8, 16)], SR, 0.5)[1][0] for g in (0.0, -1.0, -2.5, 4.0)}
    own = warn[0.0]["level_gap_db"]
    check("拼接：两边响度差多少量得对；超过 1.5 dB 才提醒", all(abs(v["level_gap_db"] - own + g) < 0.05 for g, v in warn.items()) and abs(own) < 0.5 and [bool(v["warnings"]) for v in warn.values()] == [False, False, True, True],
          {k: (v["level_gap_db"], v["warnings"]) for k, v in warn.items()})
    rng = np.random.default_rng(8)
    n1, n2 = 0.1 * rng.standard_normal((4 * SR, 2)), 0.1 * rng.standard_normal((4 * SR, 2))
    y, r = V.splice([part(n1, 0, 2), part(n2, 2, 4)], SR, 0.5, fade_ms=400.0)
    f = steps_db(y[int(1.55 * SR): int(2.05 * SR)], 0.05) - db(n1)
    check("拼接：两边毫不相干时是等功率淡化，中间不塌（每 50 毫秒都在 ±0.7 dB 内）", np.max(np.abs(f)) < 0.7 and r[0]["fade_ms"] == 400.0, np.round(f, 2))
    y, r = V.splice([part(s, 0, 4), part(s, 8, 12), part(s, 4, 8)], SR, 0.5)
    check("拼接：三段接成一首，两个接点，长度对得上", len(r) == 2 and abs(y.shape[0] / SR - 12.0) < 0.5 and np.array_equal(y[: 3 * SR], s[: 3 * SR]) and [round(q["at_s"]) for q in r] == [4, 8], [(q["at_s"], q["lag_ms"]) for q in r])
    check("拼接：只有一段、起止写反、段太短，直接说", raises(lambda: V.splice([part(s, 0, 8)], SR), "两段") and raises(lambda: V.splice([part(s, 0, 8), part(s, 9, 8)], SR), "起止") and raises(lambda: V.splice([part(s, 0, 0.1), part(s, 8, 9)], SR), "至少"))

    # 后一段从它的文件开头接：前面没有东西可用，也不能往前挪
    r8 = np.random.default_rng(4)
    hit = 0.3 * r8.standard_normal(SR // 8) * np.exp(-np.arange(SR // 8) / (0.02 * SR))
    loop = st(np.tile(hit, 160))                                                # 每 0.125 秒一模一样的一下，挪一整格也一样像
    y, r = V.splice([part(loop, 0, 10), part(loop[10 * SR:].copy(), 0, 8)], SR)
    check("拼接：循环的鼓点，后一段从文件开头接，原地就对得上，不挪、不丢", r[0]["lag_ms"] == 0.0 and y.shape[0] == 18 * SR and r[0]["similarity"] > 0.99, (r[0]["lag_ms"], y.shape[0] / SR, r[0]["similarity"]))
    got = []
    for k in range(12):                                                         # 后一段的鼓早了几十毫秒：想对齐得往文件开头以前挪
        b2 = song(8.0, seed=20 + k, shift=0.5 - 0.02 - 0.015 * k)[SR // 2:]
        try:
            y, r = V.splice([part(s, 0, 8), part(b2, 0, 7)], SR, 0.5)
            lag = 15 * SR - y.shape[0]
            got.append((lag == round(r[0]["lag_ms"] * SR / 1000) and 0 <= lag <= SR // 4 and np.array_equal(y[-6 * SR:], b2[SR: 7 * SR]), round(1000 * lag / SR, 1), any("起点往后写一拍" in w for w in r[0]["warnings"])))
        except Exception as e:  # noqa: BLE001
            got.append((False, repr(e)[:80]))
    check("拼接：后一段从文件开头接、鼓点又偏早的，12 次都接得上，丢掉的不超过半拍，后面逐样本不变；说明要把起点往后写一拍", all(g[0] for g in got) and sum(g[-1] is True for g in got) >= 6, got)
    t4 = times(4 * SR)
    q1, q2 = (st(0.9 * np.sign(np.sin(2 * np.pi * f * t4 + 0.3))) for f in (110.0, 147.0))
    got = {}
    for how, (p1, p2) in {"接点前": (part(q1, 0, 2), part(q2, 2, 4)), "接点后": (part(q1, 0, 2), part(q2[2 * SR:].copy(), 0, 2))}.items():
        y, r = V.splice([p1, p2], SR, 0.5)
        n, f = int(round(r[0]["at_s"] * SR)), int(round(r[0]["fade_ms"] * SR / 1000)) + int(0.003 * SR)
        keep = p2["x"][p2["b"] - (y.shape[0] - n - f): p2["b"]]
        got[how] = (r[0]["fade"], round(20 * math.log10(peak(y) / 0.9), 3), np.array_equal(y[: n - f], q1[: n - f]) and np.array_equal(y[n + f:], keep))
    check("拼接：两边都是满幅方波，接点的峰不超过两边原来的，淡化以外逐样本不变", all(v[0] == k and v[1] <= 0.0 and v[2] for k, v in got.items()), got)
    t2, got = times(4 * SR), {}
    tone = st(sum(0.05 * np.sin(2 * np.pi * f * t2 + k) for k, f in enumerate((110.0, 165.0, 220.0, 330.0))), 0.8)      # 4 秒里每个音都正好是整数个周期
    for name, one in {"铺底": tone, "铺底加鼓": tone + loop[: 4 * SR] * 0.3, "只有鼓": loop[: 4 * SR]}.items():
        y, r = V.splice([part(one, 0, 4), part(one, 0, 4)], SR, 0.5)
        got[name] = (np.array_equal(y, np.tile(one, (2, 1))), r[0]["lag_ms"], r[0]["fade"], [w[-30:] for w in r[0]["warnings"]])
    check("拼接：整个循环文件首尾相接，不挪、不切掉后一段的开头，逐样本就是连着的两遍", all(v[:3] == (True, 0.0, "直接接") for v in got.values()), got)
    y, r = V.splice([part(s[: 8 * SR], 0, 8), part(s[int(7.8 * SR):], 0, 8)], SR, 0.5)
    check("拼接：两个文件重叠了一截，按原位接，但说明后一段的起点该往后写多少", r[0]["lag_ms"] == 0.0 and y.shape[0] == 16 * SR and any("0.200 秒" in w for w in r[0]["warnings"]), (r[0]["lag_ms"], r[0]["warnings"]))
    gap = s[: 6 * SR].copy()
    gap[int(1.5 * SR): int(4.5 * SR)] = 0.0
    y, r = V.splice([part(gap, 0, 3), part(gap, 3, 6)], SR, 0.5)
    check("拼接：接点两边都没有声音，不挪", r[0]["lag_ms"] == 0.0 and np.array_equal(y, gap), (r[0]["lag_ms"], y.shape[0]))
    six = np.tile(s[:, :1], (1, 6))
    check("拼接：声道数不一样、又都不是单声道，说清楚", raises(lambda: V.splice([part(s, 0, 8), part(six, 8, 16)], SR), "声道数") and V.splice([part(s, 0, 8), part(s[:, :1], 8, 16)], SR, 0.5)[0].shape[1] == 2)

    with tempfile.TemporaryDirectory(prefix="extra-") as t:
        d = Path(t)
        lead = np.concatenate([np.zeros((SR // 4, 2)), s])                      # 第 1 小节从 0.25 秒开始，120 拍，一小节 2 秒
        common.write_wav(d / "a@live 1.wav", lead, SR)
        code, out = cli("splice", "--part", f"{d / 'a@live 1.wav'}@-b5", "--part", f"{d / 'a@live 1.wav'}@b5-", "--bpm", 120, "--offset", 0.25, "--out", d / "合.wav")
        y, _ = common.read_audio(d / "合.wav")
        x0, _ = common.read_audio(d / "a@live 1.wav")
        rep = json.loads((d / "合.versions.json").read_text(encoding="utf-8"))
        check("拼接：命令行按小节写起止，切开再接回去还是原样（误差小于 −40 dB）", code == 0 and y.shape == x0.shape and db(y - x0) - db(x0) < -40.0 and rep["parts"][1]["from_s"] == 8.25, (out, rep["joins"]))
        code, out = cli("splice", "--part", f"{d / 'a@live 1.wav'}@8-40", "--part", f"{d / 'a@live 1.wav'}@0-4", "--out", d / "过头.wav")
        rep = json.loads((d / "过头.versions.json").read_text(encoding="utf-8"))
        code2, out2 = cli("splice", "--part", f"{d / 'a@live 1.wav'}@8-", "--part", f"{d / 'a@live 1.wav'}@0-4", "--out", d / "没过头.wav")
        check("拼接：终点写得比文件长，接到文件结尾为止，屏幕和说明里都写；没写过头的不提", code == 0 and "写到 40.00 秒" in out and "只有 16.25 秒" in out and "40.00" in rep["parts"][0].get("note", "") and code2 == 0 and "只有" not in out2, (out[-200:], rep["parts"], out2[-160:]))
        common.write_wav(d / "44.wav", s[: 4 * SR], 44100)
        check("拼接：采样率不同、没有 bpm 却写小节、找不到文件，返回 2", cli("splice", "--part", f"{d / 'a@live 1.wav'}@0-8", "--part", d / "44.wav", "--out", d / "x.wav")[0] == 2
              and cli("splice", "--part", f"{d / 'a@live 1.wav'}@-b5", "--part", f"{d / 'a@live 1.wav'}@b5-", "--out", d / "x.wav")[0] == 2 and cli("splice", "--part", "没有.wav@0-1", "--part", d / "44.wav", "--out", d / "x.wav")[0] == 2)


# ------------------------------------------------------------------------------------- 派生版本、补尾巴、拼接写出来的文件
def test_outputs() -> None:
    import os

    import soundfile as sf

    import versions as V

    def run(*argv) -> tuple[int, str]:
        try:
            return cli(*argv)
        except Exception as e:  # noqa: BLE001  崩了记 -1，后面的照查
            return -1, repr(e)

    x = chord(2.0)
    with tempfile.TemporaryDirectory(prefix="extra-") as t:
        d = Path(t)
        src = d / "歌.wav"
        common.write_wav(src, x, SR)
        sha = common.sha256_file(src)
        kept = {}
        (d / "另一版").mkdir()
        common.write_wav(d / "另一版" / "歌.wav", x[:, ::-1] * 0.5, SR)            # 文件名一样、内容不同的另一份
        for name, first, second in (("tail", ("tail", src, "--out", d / "尾.wav"), ("tail", src, "--out", d / "尾.wav", "--decay", 4)),
                                    ("splice", ("splice", "--part", f"{src}@0-1", "--part", f"{src}@1-2", "--out", d / "拼.wav"), ("splice", "--part", f"{src}@0-1", "--part", f"{src}@1-1.8", "--out", d / "拼.wav")),
                                    ("sped-up", ("sped-up", src, "--out", d / "v"), ("sped-up", d / "另一版" / "歌.wav", "--out", d / "v")), ("slowed", ("slowed", src, "--out", d / "v"), ("slowed", src, "--out", d / "v", "--wet-db", -14))):
            out = {"tail": d / "尾.wav", "splice": d / "拼.wav", "sped-up": d / "v" / "歌_sped-up_x1.25_24bit.wav", "slowed": d / "v" / "歌_slowed-reverb_x0.85_24bit.wav"}[name]
            out.parent.mkdir(exist_ok=True)
            mine = out.read_bytes() if out.exists() else b"my own file"
            out.write_bytes(mine)                                               # 这个名字早就有别的文件
            a = run(*first)
            one = out.read_bytes()
            b = run(*second)
            old = [out.with_name(f"{out.stem}.old{k}.wav") for k in (1, 2, 3)]
            kept[name] = (a[0] in (0, 1) and b[0] in (0, 1), old[0].is_file() and old[0].read_bytes() == mine, old[1].is_file() and old[1].read_bytes() == one and old[1].with_suffix(".versions.json").is_file(), not old[2].exists(),
                          out.read_bytes() not in (mine, one), "old1" in a[1] and "old2" in b[1])
        check("写文件：同名的旧文件都改名 .old1、.old2 留着，内容一字节不差，说明跟着改名，也说了一声", all(all(v) for v in kept.values()), kept)
        n = len(list(d.rglob("*")))
        again = [run("tail", src, "--out", d / "尾.wav", "--decay", 4)]
        with open(d / "尾.wav", "rb"):                                          # 正用播放器听着，又跑了一次
            again.append(run("tail", src, "--out", d / "尾.wav", "--decay", 4))
        check("写文件：再跑一次结果一样的，不多留一份，正开着也不报错", all(a[0] == 0 for a in again) and len(list(d.rglob("*"))) == n, (n, len(list(d.rglob("*"))), again))

        same = d / "同名"
        same.mkdir()
        trap = {k: same / f"歌_{'sped-up_x1.25' if k == 'sped-up' else 'slowed-reverb_x0.85'}_24bit.wav" for k in ("sped-up", "slowed")}
        for f in trap.values():
            f.write_bytes(src.read_bytes())
        link = d / "同一个.wav"
        os.link(src, link)                                                      # 硬链接：路径不同，其实是同一个文件
        code = {"sped-up": run("sped-up", trap["sped-up"], "--out", same, "--name", "歌"), "slowed": run("slowed", trap["slowed"], "--out", same, "--name", "歌"),
                "tail": run("tail", src, "--out", Path(str(src).upper())), "tail 硬链接": run("tail", src, "--out", link), "splice": run("splice", "--part", f"{src}@0-1", "--part", f"{src}@1-2", "--out", link)}
        check("写文件：输出名正好等于输入的（大小写不同、硬链接也算）一律拒绝，返回 2，输入一字节不变", all(v[0] == 2 and "覆盖" in v[1] for v in code.values()) and all(common.sha256_file(f) == sha for f in (src, link, *trap.values())), code)
        code = {k: run(*v) for k, v in {"sped-up": ("sped-up", src, "--out", src), "slowed": ("slowed", src, "--out", d / "尾.wav"), "sped-up 下一层": ("sped-up", src, "--out", src / "子目录"), "tail": ("tail", src, "--out", d / "v"), "tail 下一层": ("tail", src, "--out", src / "x.wav")}.items()}
        check("写文件：--out 该写目录却写成文件、该写文件却写成目录，用一句话说明，返回 2", all(v[0] == 2 and "目录" in v[1] for v in code.values()) and common.sha256_file(src) == sha, code)

        jobs = {"tail": ("tail", src, "--out", d / "尾.wav", "--decay", 3), "splice": ("splice", "--part", f"{src}@0-1", "--part", f"{src}@1-2", "--out", d / "新.wav"), "sped-up": ("sped-up", src, "--out", d / "v", "--rate", 1.3), "slowed": ("slowed", src, "--out", d / "v")}
        before, real, got = {p: p.read_bytes() for p in d.rglob("*") if p.is_file()}, sf.write, {}

        def broken(error):
            def write(f, data, sr, **k):
                real(f, data[: len(data) // 2], sr, **k)                        # 写了一半
                raise error
            return write
        for what, error in (("磁盘满了", OSError("磁盘满了")), ("按了 Ctrl+C", KeyboardInterrupt())):
            sf.write = broken(error)
            try:
                for k, v in jobs.items():
                    try:
                        code = run(*v)[0]
                    except KeyboardInterrupt:
                        code = "中断"
                    got[k, what] = (code, sorted(p.name for p in d.rglob("*") if p.is_file() and before.get(p) != p.read_bytes()) + sorted(p.name for p in before if not p.exists()))
            finally:
                sf.write = real

        def stuck(nth):
            seen = []

            def go(a, b):
                seen.append(b)
                if len(seen) == nth:
                    raise PermissionError("换不了名字")
                swap(a, b)
            return go
        swap = V._swap_in
        for nth, what in ((1, "声音换名字"), (2, "说明换名字")):                    # 都做好了，最后换正式名字时失败：改名留着的旧文件要放回去，已经换上的新文件也要退掉
            for k, v in jobs.items():
                V._swap_in = stuck(nth)
                try:
                    got[k, "磁盘满了", what] = (run(*v)[0], sorted(p.name for p in d.rglob("*") if p.is_file() and before.get(p) != p.read_bytes()) + sorted(p.name for p in before if not p.exists()))
                finally:
                    V._swap_in = swap
        check("写文件：写到一半失败、被打断、最后换名字时失败（声音、说明都试），都不留下半个文件和临时文件，原来的旧文件还在原处", len(got) == 16 and all(v == (1 if k[1] == "磁盘满了" else "中断", []) for k, v in got.items()), {k: v for k, v in got.items() if v != (1 if k[1] == "磁盘满了" else "中断", [])})
        if os.name == "nt":
            mine = (d / "尾.wav").read_bytes()
            with open(d / "尾.wav", "rb"):                                      # 旧文件正被别的程序开着，Windows 不让改名
                a = run("tail", src, "--out", d / "尾.wav", "--decay", 3)
            check("写文件：旧文件正开着、改不了名，就不动它，新的写成 -2，也说一声", a[0] == 0 and (d / "尾.wav").read_bytes() == mine and (d / "尾-2.wav").is_file() and (d / "尾-2.versions.json").is_file() and "尾-2.wav" in a[1] and "正开着" in a[1] and "改名成" not in a[1], a)

        num = {"--bpm 500": ("splice", "--bpm", 500), "--bpm 0": ("splice", "--bpm", 0), "--bpm nan": ("splice", "--bpm", "nan"), "--beats 0": ("splice", "--beats", 0), "--fade-ms nan": ("splice", "--fade-ms", "nan"), "--fade-ms -5": ("splice", "--fade-ms", -5),
               "--offset inf": ("splice", "--offset", "inf"), "--decay nan": ("tail", "--decay", "nan"), "--decay -1": ("tail", "--decay", -1), "--match-db nan": ("tail", "--match-db", "nan"), "混响长度 nan": ("slowed", "--decay", "nan"), "混响的大小 inf": ("slowed", "--wet-db", "inf"), "倍率 nan": ("slowed", "--rate", "nan")}
        base = {"splice": jobs["splice"], "tail": ("tail", src, "--out", d / "数.wav"), "slowed": ("slowed", src, "--out", d / "数")}
        got = {k: run(*base[v[0]], f"{v[1]}={v[2]}") for k, v in num.items()}
        check("命令行：不合理的数（500 拍、0 拍、负的、不是数）都说清是哪一个，返回 2，什么都不写", all(c == 2 and k.split()[0].lstrip("-") in o for k, (c, o) in got.items()) and not (d / "新.wav").exists() and not (d / "数.wav").exists() and not (d / "数").exists(), {k: v for k, v in got.items() if v[0] != 2 or k.split()[0].lstrip("-") not in v[1]})

        ends = {}
        for g in (0.0, -30.0):                                                  # 同一首歌，一份录得很轻：响度最后都要拉到 −14，尾巴该一样长
            common.write_wav(d / f"轻{g:g}.wav", song(6.0) * 10 ** (g / 20), SR, "FLOAT")
            r = V.make_version("slowed", d / f"轻{g:g}.wav", d / "w")
            ends[g] = (r["duration_s"], r["loudness"]["integrated_lufs"], r["loudness"]["tail_rms_dbfs"])
        check("放慢版：输入轻 30 dB，尾巴照样留全（两份的长度差不到 0.1 秒），最后 1 秒还是低于 −50 dBFS", abs(ends[0.0][0] - ends[-30.0][0]) < 0.1 and all(abs(v[1] + 14.0) <= 0.5 and v[2] < -50.0 for v in ends.values()), ends)


# ------------------------------------------------------------------------------------- 点名以后混音里真的做
def test_mix():
    import mix_engine as me
    import post_atoms as pa
    import selftest_mix as M

    lib = pa.load_library()["atoms"]
    mine = {"SPC.shimmer.octave": "shimmer", "MUS.fx.wah": "wah", "DRM.fx.flam": "sp.py moves apply（flam）", "REP.tail.rebuild": "sp.py versions tail", "DLV.version.sped-up": "sp.py deliver <歌> --sped-up", "DLV.version.slowed": "sp.py deliver <歌> --slowed",
            "VOC.fx.slowed": "sp.py moves apply（slowed）", "MIX.check.versions": "sp.py versions splice", "DLV.version.radio-edit": "sp.py versions splice"}
    bad = {a: lib[a].get("tool") or lib[a]["adapter"] for a, w in mine.items() if (w != lib[a]["adapter"] if lib[a]["adapter"] != "none" else w not in lib[a]["tool"]) or "没有命令" in (lib[a].get("tool") or "")}
    check("原子库：这几条都指到真的效果器或命令，还是点名才做、还是待确认假设", not bad and all(lib[a]["status"] == "assumption" and lib[a]["when"] == "request" for a in mine if a not in ("REP.tail.rebuild", "MIX.check.versions")), bad)

    cfg, note = {"returns": {"shimmer": {"from": [["synth", "guitar"], ["keyboard"], ["lead_vocals"]], "level_db": [-10, -10, -18]}}}, []

    def sent(*ids, want=("SPC.shimmer.octave",), skip=(), mode="rebuild"):
        t = [{"id": i, "use": True, "sends": []} for i in ids]
        new = me.send_shimmer(t, set(want), set(skip), cfg, note, mode, {"skip_tracks": ["synth"]})
        got = [(q["id"], s["level_db"]) for q in t for s in q["sends"]]
        return got if [g[0] for g in got] == new else (got, new)
    check("闪光点名：先送合成器和吉他，没有才送键盘，再没有才送主唱（主唱少送 8 dB）；都没有就写明", sent("lead_vocals", "guitar", "synth", "keyboard") == [("guitar", -10), ("synth", -10)] and sent("lead_vocals", "keyboard", "drums") == [("keyboard", -10)] and sent("lead_vocals", "drums") == [("lead_vocals", -18)] and sent("drums") == [] and len(note) == 1 and sent("synth", want=()) == [] == sent("synth", skip=["SPC.shimmer.octave"]), note)
    check("闪光点名：以原整曲为底时不处理的轨不拿来送，往后找能用的", sent("synth", "guitar", mode="anchor") == [("guitar", -10)] and sent("synth", "lead_vocals", mode="anchor") == [("lead_vocals", -18)] and sent("synth", "lead_vocals") == [("synth", -10)])

    with tempfile.TemporaryDirectory(prefix="extra-") as t:
        d = Path(t)
        parts = {k: v[: 10 * M.SR] for k, v in M.song_parts().items()}
        pj = M.project(d, parts, sections=[{"name": "Verse", "start_s": 0.0, "end_s": 5.0}, {"name": "Chorus", "start_s": 5.0, "end_s": 10.0}])
        rep = me.measure_song(me.load_song(str(pj)), lambda s: None)

        def go(out, **kw):
            r, _, _ = M.go(pj, d / out, rep=rep, **kw)
            return r, me.load_plan(d / out / "mix-plan.yaml", me.load_song(str(pj)))

        def to(plan):
            return [(t["id"], s["level_db"]) for t in plan["tracks"] for s in t["sends"] if s["to"] == "shimmer" and s["use"]]
        _, p0 = go("plain", plan_only=True)
        check("混音：不点名，计划里没有闪光混响这条返回，也没有哇音", to(p0) == [] and "shimmer" not in p0["returns"] and not any(s["atom"] == "MUS.fx.wah" for t in p0["tracks"] for s in t["steps"]))
        r, p1 = go("want", want=["SPC.shimmer.octave", "MUS.fx.wah"])
        ret = [q for q in r["returns"] if q["return"] == "shimmer"]
        step = next((s for q in ret for s in q["steps"] if s["atom"] == "SPC.shimmer.octave"), {})
        wah = [s for s in r["steps"]["synth"] if s["atom"] == "MUS.fx.wah"]
        check("混音：点名以后合成器送 −10 dB 过去，计划里登记了这条返回，返回真的出声，高频占比升了 4 dB 以上", to(p1) == [("synth", -10)] and p1["returns"].get("shimmer", {}).get("from") == ["synth"] and len(ret) == 1 and ret[0]["used"] and step.get("passed") and step["delta"]["band_presence_db"] >= 4 and ret[0]["lufs"] > -60, (to(p1), ret))
        check("混音：点名以后哇音挂在合成器上，做了也过了验收", [(s["status"], s["passed"]) for s in wah] == [("run", True)], wah)
        _, p2 = go("again", plan_path=d / "plain" / "mix-plan.yaml", want=["SPC.shimmer.octave"], plan_only=True)
        song = me.load_song(str(pj))
        import vocal_chain as vc

        p0["local_post"] = [{"id": "P.space.shimmer", "post": ["SPC.shimmer.octave"], "use": True}]
        me.apply_local(p0, song, rep, vc.defaults())
        check("混音：在旧计划上再点名、把旁表那一行打开，都接得上这路发送", to(p2) == [("synth", -10)] == to(p0) and p2["returns"]["shimmer"]["from"] == ["synth"], (to(p2), to(p0)))


# ------------------------------------------------------------------------------------- 派生版本接进 sp.py deliver
def test_deliver():
    import deliver as dl
    import selftest_master2 as M

    if not (common.find_tool("ffmpeg") and common.find_tool("ffprobe")):
        print("[跳过] 没有 ffmpeg / ffprobe，派生版本接交付没测")
        return

    def run(*argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                code = dl.main([str(a) for a in argv])
            except SystemExit as e:
                code = e.code
        return code, buf.getvalue()

    with tempfile.TemporaryDirectory(prefix="extra-") as t, contextlib.redirect_stderr(io.StringIO()):
        d = Path(t)
        with contextlib.redirect_stdout(io.StringIO()):
            pj = M.make_project(d)
        before = M._snap(pj)
        code, out = run(pj, "--only", "versions", "--out", d / "a")
        plain = json.loads((d / "a" / "delivery-manifest.json").read_text(encoding="utf-8"))
        check("交付：不点名就没有派生版本，清单里也不多一项", code == 0 and "derived" not in plain and not list((d / "a").rglob("*x1.*")) and not list((d / "a").rglob("*x0.*")) and [v["id"] for v in plain["versions"]] == ["main", "instrumental", "tv", "acapella"], out[-300:])
        code, out = run(pj, "--only", "versions", "--sped-up", "--slowed", "0.8", "--out", d / "b")
        rep = json.loads((d / "b" / "delivery-manifest.json").read_text(encoding="utf-8"))
        rows = {Path(r["file"]).name: r for r in rep["files"]}
        up, slow = rows.get("test-song_sped-up_x1.25_24bit.wav"), rows.get("test-song_slowed-reverb_x0.8_24bit.wav")
        check("交付：点名才出，文件名和清单里都写着倍率", code == 0 and up and slow and "1.25 倍" in up["note"] and "0.8 倍" in slow["note"] and "派生版本" in up["note"] and [(q["id"], q["rate"]) for q in rep["derived"]] == [("sped-up", 1.25), ("slowed", 0.8)] and "1.25 倍" in out, out[-400:])
        check("交付：派生版本 −14 ±0.5 LUFS、真峰值 ≤ −1 dBTP（清单用 ffmpeg 重新量的）", up and slow and all(abs(r["lufs_i"] + 14.0) <= 0.5 and r["true_peak_dbtp"] <= -1.0 for r in (up, slow)), [(r["lufs_i"], r["true_peak_dbtp"]) for r in (up, slow) if r])
        check("交付：加速版 40 秒变 32 秒；采样率、位深和母带一样；ISRC 空着，说明要单独一个", up and abs(up["duration_s"] - 32.0) < 0.001 and (up["sample_rate"], up["bit_depth"]) == (M.SR, 24) and {v["id"]: (v["isrc"], v["isrc_needed"]) for v in rep["versions"]}["sped-up"] == (None, "单独发行时要单独一个"))
        same = {n: r["sha256"] for n, r in {Path(q["file"]).name: q for q in plain["files"]}.items() if n.endswith(".wav")}
        check("交付：点名以后别的文件一个样本不变，项目里原有的文件没动", same and all(rows[n]["sha256"] == h for n, h in same.items()) and M._snap(pj) == before, [n for n, h in same.items() if rows.get(n, {}).get("sha256") != h])
        bad = [run(pj, "--sped-up", "3", "--out", d / "c"), run(pj, "--only", "tags", "--slowed", "--out", d / "c"), run(pj, "--slowed", "1.1", "--out", d / "c")]
        check("交付：倍率超出范围、--only 里没有 versions，返回 2，什么都不写", [q[0] for q in bad] == [2, 2, 2] and "1.01 到 2" in bad[0][1] and "versions" in bad[1][1] and not (d / "c").exists(), bad)


# ------------------------------------------------------------------------------------- 第二个 JSFX 目录
GAIN_JSFX = """desc:自测用的增益
import db[1].jsfx-inc
filename:0,knob.png
slider1:0<-60,12,0.1>增益 dB

@slider
g = to_lin(slider1);

@sample
spl0 *= g;
spl1 *= g;
"""


def test_jsfx_dir():
    import argparse
    import os

    import session_fx as S
    import studio_tools as stt

    def put(p: Path, text: str) -> Path:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
        return p

    def js(path):
        return S.map_fx(S.normalize_step({"fx": "js", "path": path, "values": [-6.0]}), SR)

    old = S.reaper_exe, stt.SUNO_ROOT, os.environ.pop("SUNO_STUDIO_JSFX_DIR", None)
    with tempfile.TemporaryDirectory(prefix="extra-") as t:
        d = Path(t)
        exe = put(d / "REAPER" / "reaper.exe", "不是真的程序，只占个位置")
        put(d / "REAPER" / "Effects" / "loser" / "Saturation", "desc:自带的")
        put(d / "REAPER" / "Effects" / "mine" / "both.jsfx", "desc:自带的同名文件")
        put(d / "more" / "mine" / "gain.jsfx", GAIN_JSFX)
        put(d / "more" / "lib" / "db[1].jsfx-inc", "@init\nfunction to_lin(x) ( 10^(x/20) );\n")
        put(d / "more" / "mine" / "both.jsfx", "desc:第二个目录里的同名文件")
        put(d / "more" / "mine" / "broken.jsfx", "desc:缺东西的\nimport nowhere.jsfx-inc\n@sample\nspl0 *= 1;\n")
        put(d / "outside.jsfx", "desc:目录外面的")
        try:
            S.reaper_exe, stt.SUNO_ROOT = (lambda: exe), d
            plain = {p: js(p).skipped for p in ("mine/gain.jsfx", "loser/Saturation")}
            os.environ["SUNO_STUDIO_JSFX_DIR"] = str(d / "没有这个目录")
            gone = {p: js(p).skipped for p in plain}
            check("第二个 JSFX 目录：没写、写了但目录不在，都照旧：自带的能用，别的跳过并说明", plain == gone == {"mine/gain.jsfx": "REAPER 自带的 Effects 里没有 mine/gain.jsfx（工程换台电脑也会缺）", "loser/Saturation": None}, (plain, gone))
            rows = [r for r in stt.tool_status() if r["name"] == "第二个 JSFX 目录"]
            del os.environ["SUNO_STUDIO_JSFX_DIR"]
            none = [r for r in stt.tool_status() if r["name"] == "第二个 JSFX 目录"]
            put(d / "studio-tools.yaml", "jsfx_dir: more\n")
            yes = [r for r in stt.tool_status() if r["name"] == "第二个 JSFX 目录"]
            check("第二个 JSFX 目录：sp.py tools 只在写了以后列它，目录不在写 missing", not none and [r["ok"] for r in rows] == [False] and [r["ok"] for r in yes] == [True], (rows, none, yes))
            m = js("mine/gain.jsfx")
            check("第二个 JSFX 目录：studio-tools.yaml 写了就找得到，报告说明自己打开工程前要拷哪几个文件", not m.skipped and [(n.kind, n.path, n.values) for n in m.nodes] == [("js", "mine/gain.jsfx", [-6.0])] and all(w in "".join(m.notes) for w in ("mine/gain.jsfx", "lib/db[1].jsfx-inc", "Effects")), (m.skipped, m.notes))
            check("第二个 JSFX 目录：两边都有时用 REAPER 自带的，不多说", S.jsfx_extra("mine/both.jsfx") is None and js("mine/both.jsfx").notes == [] and not js("mine/both.jsfx").skipped)
            bad = {p: js(p).skipped for p in ("../outside.jsfx", str(d / "outside.jsfx").replace("\\", "/"), "mine/broken.jsfx")}
            check("第二个 JSFX 目录：目录外面的不认；要 import 的文件找不到就跳过，写明缺哪个", all(bad.values()) and "nowhere.jsfx-inc" in bad["mine/broken.jsfx"], bad)
            put(d / "REAPER" / "reaper.ini", "用户自己的配置")
            put(d / "secret.txt", "别的文件")
            out = {p: js(p) for p in ("../reaper.ini", "..\\reaper.ini", "../../secret.txt", "mine/../../reaper.ini", ".. /reaper.ini", "C:secret.txt", "/secret.txt", (d / "secret.txt").as_posix())}
            check("js 的 path：带 .. 的、完整路径的都算找不到，不写进工程，也说明原因", all(m.skipped and not m.nodes and "path" in m.skipped for m in out.values()), {p: (m.skipped, len(m.nodes)) for p, m in out.items()})
            tmp, tempfile.tempdir, got = tempfile.tempdir, str(d / "tmp"), {}
            (d / "tmp").mkdir()
            try:
                for p in ("../reaper.ini", "../../secret.txt"):
                    try:
                        with S.Reaper({p}) as r:
                            got[p] = (r.dir / "reaper.ini").read_text(encoding="utf-8")[:20]
                    except S.ReaperError as e:
                        got[p] = str(e)
            finally:
                tempfile.tempdir = tmp
            check("js 的 path：拷进私有配置之前再核一次，指到外面去的不拷，私有目录外面一个文件都不多", all("外面" in v for v in got.values()) and not list((d / "tmp").iterdir()), (got, [p.name for p in (d / "tmp").iterdir()]))
            with S.Reaper({"mine/gain.jsfx", "mine/both.jsfx", "loser/Saturation"}) as r:                  # 只建私有配置，不启动
                got = {p.relative_to(r.dir / "Effects").as_posix(): p.read_bytes() for p in (r.dir / "Effects").rglob("*") if p.is_file()}
                home = r.dir
            want = {"mine/gain.jsfx": d / "more/mine/gain.jsfx", "lib/db[1].jsfx-inc": d / "more/lib/db[1].jsfx-inc", "mine/both.jsfx": d / "REAPER/Effects/mine/both.jsfx", "loser/Saturation": d / "REAPER/Effects/loser/Saturation"}
            check("第二个 JSFX 目录：用到的和它 import 的都拷进私有配置，逐字节一样，用完删掉", got == {k: p.read_bytes() for k, p in want.items()} and not home.exists(), sorted(got))
            common.write_wav(d / "a.wav", tone(440, 1.0), SR)
            plan = {"schema": "suno-session-plan/1", "sample_rate": SR, "tracks": [{"id": "a", "file": str(d / "a.wav"), "fx": [{"fx": "js", "path": "mine/gain.jsfx", "values": [-6]}, {"fx": "js", "path": "mine/none.jsfx", "values": []}]}]}
            o = argparse.Namespace(render=False, groups=False, bypass_fx=False, bits=32, route="chunk", copy=False, no_readback=True, no_compare=True, timeout=5.0, workers=1)
            rep, code = S.run_session(plan, d / "out", o)
            text = (d / "out" / "session.rpp").read_text(encoding="utf-8")
            line = text.split("<JS mine/gain.jsfx")[1].splitlines()[1].split()[0] if "<JS mine/gain.jsfx" in text else ""
            check("第二个 JSFX 目录：工程里写着这个 JSFX 和它的参数，找不到的那个列进跳过", code == 0 and float(line or 0) == -6.0 and "none.jsfx" not in text and "mine/none.jsfx" in json.dumps(rep["skipped"], ensure_ascii=False), (line, rep["skipped"]))
        finally:
            S.reaper_exe, stt.SUNO_ROOT = old[:2]
            os.environ.pop("SUNO_STUDIO_JSFX_DIR", None)
            if old[2] is not None:
                os.environ["SUNO_STUDIO_JSFX_DIR"] = old[2]


def main(argv=None) -> int:
    common.utf8_stdio()
    for f in (test_shimmer, test_wah, test_flam, test_slowed_vocal, test_tail, test_tail_fades, test_versions, test_splice, test_outputs, test_mix, test_deliver, test_jsfx_dir):
        try:
            f()
        except Exception as e:  # noqa: BLE001  一组崩了记一条没过，后面的照跑
            check(f"{f.__name__} 这一组跑完没有报错", False, repr(e))
    ok = sum(r[1] for r in RESULTS)
    print(f"第 5 期小功能自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
