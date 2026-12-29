"""selftest_repair.py — 高频毛病的检测和修复、公用保真门的自测（2026-12-28）：fidelity_gate.py、hf_defects.py、fx_repair.py。

用法: python selftest_repair.py（或 sp.py selftest-post --only repair）
全用合成信号和临时目录，不联网，不碰项目文件。每条断言都是可以量的数和容差；全过返回 0，否则返回 1。
"误伤"几条分别拿长音、颤音、镲片、鼓头、短铃、白噪声、居中的踩镲、宽的声音自己停下、一直偏窄的高频来试：没病的信号要逐样本不变。
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import sys
import tempfile
import time
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np
from scipy import ndimage, signal

import common
import fidelity_gate as fg
import fx_base
import fx_registry
import fx_repair as fr
import hf_defects as hd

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


def same(a, b) -> bool:
    return np.array_equal(a, b)


def db(v) -> float:
    return 10.0 * math.log10(float(np.mean(np.asarray(v) ** 2)) + 1e-30)


def st(v, right=1.0):
    return np.stack([v, right * v], axis=1)


def hp(v, f, sr=SR):
    return signal.sosfilt(signal.butter(4, f, "high", fs=sr, output="sos"), v, axis=0)


def hp0(v, f, sr=SR):
    return signal.sosfiltfilt(signal.butter(4, f, "high", fs=sr, output="sos"), v, axis=0)      # 不带相移


def bp(v, a, b, sr=SR):
    return signal.sosfiltfilt(signal.butter(6, [a, b], "band", fs=sr, output="sos"), v, axis=0)


def times(n, sr=SR):
    return np.arange(n) / sr


def pink(n, seed=1, level=0.02):
    v = np.random.default_rng(seed).standard_normal((n, 2))
    y = signal.lfilter([0.049922, -0.095993, 0.050612, -0.004408], [1, -2.494956, 2.017265, -0.522189], v, axis=0)
    return y / np.sqrt(np.mean(y ** 2)) * level


def hits(n, every_s, len_s, decay_s, sr=SR):
    e = np.zeros(n)
    for a in range(int(0.1 * sr), n, int(every_s * sr)):
        k = min(int(len_s * sr), n - a)
        e[a : a + k] = np.exp(-np.arange(k) / (decay_s * sr))
    return e


def wide(kind: str, secs: int = 20) -> np.ndarray:
    """宽的铺底（侧比中低 4.4 dB，音量每 2.5 秒起伏一次），kind 决定怎么改它。holes 是唯一有病的。"""
    n, rng = secs * SR, np.random.default_rng(5)
    g, t = rng.standard_normal, times(n)
    mod = 0.55 + 0.45 * np.sin(2 * np.pi * 0.4 * t)
    m, s = g(n) * 0.02 * mod, g(n) * 0.012 * mod
    if kind == "hat":                                   # 居中的踩镲，比铺底高 20 dB
        m = m + hp(g(n), 5000) * 0.2 * hits(n, 0.25, 0.06, 0.015)
    if kind == "stop":                                  # 宽的声音整个停两秒，只剩中间
        on = np.ones(n)
        for k in range(secs // 6):
            on[(3 + 6 * k) * SR : (5 + 6 * k) * SR] = 0.0
        on = ndimage.uniform_filter1d(on, 960)
        s, m = s * on, m * (0.5 + 0.5 * on) + g(n) * 0.01
    if kind == "narrow":                                # 5 kHz 以上一直窄 12 dB
        s = s - hp0(s, 5000) * 0.75
    if kind == "right":                                 # 5 kHz 以上偏在右边
        s = s * 0.4 - 0.5 * hp0(m, 5000)
    if kind in ("holes", "right-holes"):
        if kind == "right-holes":
            s = s * 0.4 - 0.5 * hp0(m, 5000)
        s = s - bp(s, 7000, 14000) * ndimage.uniform_filter1d(dug(n), 480)
    return signal.sosfilt(signal.butter(1, 1500, "low", fs=SR, output="sos"), np.stack([m + s, m - s], axis=1), axis=0) * 3   # 高频比低频少，像真的混音


def dug(n) -> np.ndarray:
    """每 0.6 秒挖 0.2 秒。"""
    t = times(n) % 0.6
    return ((t >= 0.2) & (t < 0.4)).astype(float)


def healthy(kind: str, secs: int = 12) -> np.ndarray:
    n, rng = secs * SR, np.random.default_rng(9)
    t, bed = times(n), pink(n)
    if kind == "白噪声":
        return rng.standard_normal((n, 2)) * 0.05
    if kind == "单声道白噪声":
        return st(rng.standard_normal(n) * 0.05)
    if kind == "长音":
        return bed * 0.05 + st(sum(np.sin(2 * np.pi * 440 * h * t) / h for h in range(1, 40)) * 0.05, 0.9)
    if kind == "颤音":
        ph = 2 * np.pi * np.cumsum(440 * 2 ** (0.4 / 12 * np.sin(2 * np.pi * 5.5 * t))) / SR
        return bed * 0.05 + st(sum(np.sin(h * ph) / h for h in range(1, 40)) * 0.05, 0.9)
    if kind == "镲片":                                   # 60 个固有频率加噪声，2 秒一下，慢慢衰减
        ring = sum(np.sin(2 * np.pi * f * t + p) for f, p in zip(rng.uniform(3000, 15000, 60), rng.uniform(0, 6, 60))) / 60
        return st((hp(rng.standard_normal(n), 4000) * 0.03 + ring * 0.2) * hits(n, 2.0, 2.0, 0.7), 0.8) + bed * 0.02
    if kind == "鼓头":
        return st(hp(rng.standard_normal(n), 2000) * hits(n, 0.25, 0.05, 0.008) * 0.4) + bed * 0.02
    if kind == "短铃":
        y = bed * 0.3
        for a in np.arange(0.1, secs - 0.6, 0.13):
            i, k = int(a * SR), int(0.4 * SR)
            f, u = rng.choice([1760, 2093, 2637, 3136]), times(k)
            y[i : i + k] += st(np.exp(-u / 0.09) * sum(np.sin(2 * np.pi * f * h * u) for h in (1, 2.76, 5.4)) * 0.02)
        return y
    raise KeyError(kind)


def blips(x: np.ndarray, per_s: float = 15.0, level: float = 0.006, right: float = 1.0) -> np.ndarray:
    """随机撒短尖峰：5.5–15 kHz，50–90 毫秒。"""
    y, rng = x.copy(), np.random.default_rng(3)
    secs = len(x) / SR
    for _ in range(int(per_s * secs)):
        k = int(rng.uniform(0.05, 0.09) * SR)
        a = int(rng.uniform(0.2, secs - 0.3) * SR)
        y[a : a + k] += st(np.hanning(k) * np.sin(2 * np.pi * rng.uniform(5500, 15000) * times(k)) * level, right)
    return y


HEALTHY = ("白噪声", "长音", "颤音", "镲片", "鼓头", "短铃")


# ------------------------------------------------------------------------------------- 保真门
def test_gate() -> None:
    n = 5 * SR
    x = pink(n, 2, 0.05)
    side = hp(np.random.default_rng(4).standard_normal(n), 7000)
    wet = x + np.stack([side, -side], axis=1) * 0.0008
    r = fg.gate(x, wet, SR, band_hz=(5000, None), limits=fg.ADD, score=lambda y: 1.0 if y is x else 0.5)
    check("门：好的改动全量通过，y 就是处理后的那个数组", r["status"] == "run" and r["mix"] == 1.0 and r["y"] is wet, r["why"])

    # 混成几成的能量是从一遍频谱里推出来的，拿直接算的对一下
    t = r["tried"][0]
    f = np.fft.rfftfreq(n, 1 / SR)
    P = lambda v: np.abs(np.fft.rfft(v, axis=0)) ** 2  # noqa: E731
    half = fg.gate(x, wet, SR, band_hz=(5000, None), limits={**fg.ADD, "band_fold_db": 1e-9}, steps=(0.5,))["tried"][0]
    y = x + 0.5 * (wet - x)
    lo, hi = f < 4500, f >= 5000
    want = (float(P(y)[hi].sum() / P(x)[hi].sum()), 10 * math.log10(P(x)[lo].sum() / P(y - x)[lo].sum()))
    check("门：半量的能量比和频段外信噪比，和直接算的一致（0.1% 和 1 dB 以内）",
          abs(half["band_ratio"] - want[0]) < 1e-3 and abs(half["outside_snr_db"] - want[1]) < 1.0, (half["band_ratio"], half["outside_snr_db"], want))
    c = lambda v: float(np.corrcoef(v[:, 0], v[:, 1])[0, 1])  # noqa: E731
    check("门：整条左右相关的变化和直接算的一致", abs(t["corr_whole_change"] - (c(wet) - c(x))) < 2e-4, (t["corr_whole_change"], c(wet) - c(x)))

    r = fg.gate(x, x * 1.06, SR)
    check("门：全量让真峰值高过上限时打折用", r["status"] == "reduced" and r["mix"] == 0.5 and same(r["y"], x + 0.5 * (x * 1.06 - x)) and [q["mix"] for q in r["tried"]] == [1.0, 0.75, 0.5], r["why"])

    asked = []

    def ask(y):
        asked.append(1)
        return 1.0

    m = hp0(x.mean(axis=1), 6000)
    bad = {
        "频段以外被动了": (x * 1.05, dict(band_hz=(5000, None), limits={**fg.ADD, "peak_rise_db": 9}), "频段外"),
        "频段能量加太多": (x + hp(x, 6000) * 4, dict(band_hz=(4500, None), limits={**fg.ADD, "peak_rise_db": 99}), "频段能量"),
        "频段能量掏空了": (x - hp(x, 3000) * 3.9, dict(band_hz=(2000, None), limits={**fg.CLEAN, "hf_ratio": (0.95, 1.05), "peak_drop_db": None}), "频段能量"),
        "真峰值高了": (x * 1.3, {}, "真峰值高"),
        "真峰值低了": (x * 0.7, dict(limits=fg.CLEAN), "真峰值低"),
        "中间被抵消": (x - st(m), dict(band_hz=(4000, None), limits={"hf_ratio": None, "peak_rise_db": 99, "snr_db": None, "fold_db": 0.001}), "单声道"),
        "补得太宽": (x + np.stack([side, -side], axis=1) * 0.2, dict(band_hz=(5000, None), limits={"hf_ratio": None, "peak_rise_db": 99, "snr_db": None, "fold_db": None, "band_fold_db": None}), "左右相关"),
        "毛病没变轻": (wet, dict(band_hz=(5000, None), limits=fg.ADD, score=lambda y: 1.0), "没有变轻"),
        "毛病量不出来": (wet, dict(band_hz=(5000, None), limits=fg.ADD, score=lambda y: None), "量不出来"),
    }
    for name, (w, kw, word) in bad.items():
        r = fg.gate(x, w, SR, **kw)
        check(f"门：{name}，四档都不过就旁路，还回来的就是原来那个数组", r["status"] == "bypass" and r["mix"] == 0.0 and r["y"] is x and len(r["tried"]) == 4 and word in r["why"], (r["status"], r["mix"], r["why"]))
    fg.gate(x, x * 1.3, SR, score=ask)
    check("门：别的项没过时不去问毛病指标（它最费时间）", not asked, len(asked))
    nan = wet.copy()
    nan[7, 0] = np.nan
    r = [fg.gate(x, w, SR) for w in (nan, wet[:-1], x.copy())]
    check("门：非有限数、形状不同、没有改动都旁路", all(q["status"] == "bypass" and q["y"] is x and not q["tried"] for q in r), [q["why"] for q in r])
    one = x[:, 0]
    r = fg.gate(one, one * 1.01, SR)
    check("门：单声道一维数组也能用，形状不变", r["status"] == "run" and r["y"].shape == one.shape and "corr_whole_change" not in r["tried"][0], r)
    check("门：不认识的限值报错", raises(lambda: fg.gate(x, wet, SR, limits={"loudness": 1}), "loudness"))


def test_gate_local() -> None:
    """局部的损坏：整首合起来看不出的，按块比要看得出；本来就该过的不能误退。"""
    n = 30 * SR
    x = pink(n, 2, 0.1)
    x[10 * SR : 20 * SR] *= 0.05                                  # 很轻的主歌，低 26 dB
    good, kw = x + 0.05 * bp(x, 8000, 16000), dict(band_hz=(5000, 20000), limits=fg.ADD)
    a, k = 15 * SR, int(0.2 * SR)
    r = {}
    for low in (9, 60):
        z = good.copy()
        z[a : a + k] += st(math.sqrt(2) * 10 ** ((db(x[a : a + k]) - low) / 20) * np.sin(2 * np.pi * 200 * times(k)))
        r[low] = fg.gate(x, z, SR, **kw)
    check("门：很轻的主歌里混进 0.2 秒的咔嗒，只比那一处低 9 dB：整首算有 50 dB 以上，按块比拦得住，还说得出在第几秒",
          r[9]["tried"][0]["outside_snr_db"] > 50 and r[9]["status"] == "bypass" and "15." in r[9]["why"] and "那一块" in r[9]["why"], r[9]["why"])
    check("门：同一处低 60 dB 的改动照样全量过", r[60]["mix"] == 1.0, r[60]["why"])
    one = fg.gate(x[:, 0], z[:, 0] + np.concatenate([np.zeros(a), 0.004 * np.sin(2 * np.pi * 200 * times(k)), np.zeros(n - a - k)]), SR, **kw)
    check("门：单声道也按块比", one["status"] == "bypass" and "那一块" in one["why"], one["why"])
    z = x.copy()
    z[: 2 * SR] *= np.linspace(0, 1, 2 * SR)[:, None]              # 渐入
    z[-2 * SR :] *= np.linspace(1, 0, 2 * SR)[:, None]
    got = {}
    for word, s in (("开头", slice(30, 80)), ("结尾", slice(n - 80, n - 30))):
        w = z + 0.05 * bp(z, 8000, 16000)
        w[s] += 0.1
        got[word] = fg.gate(z, w, SR, **kw)
    check("门：渐入的第一下、渐出的最后一下多出一声咔嗒，拦得住", all(q["status"] == "bypass" and w in q["why"] for w, q in got.items()), {w: q["why"] for w, q in got.items()})
    check("门：渐入渐出的歌，好的改动照样全量过", fg.gate(z, z + 0.05 * bp(z, 8000, 16000), SR, **kw)["mix"] == 1.0)
    # 拿掉的东西本身就是峰值：真峰值低了不算削掉起音
    m, rng = 8 * SR, np.random.default_rng(3)
    tone = lambda v: st(10 ** (v / 20) * np.sin(2 * np.pi * 8000 * times(m)))  # noqa: E731
    y, i = go("whistle_remove", rng.standard_normal((m, 2)) * 10 ** (-55 / 20) + tone(-35))
    t = i["gate"]["tried"][0]
    check("门：哨音比音乐还响，拿掉以后整首的真峰值低 1 dB 以上，也全量用", i["applied"] and i["gate"]["mix"] == 1.0 and t["true_peak_change_db"] < -1.0, (i["gate"]["why"], t))
    hf = signal.sosfiltfilt(signal.butter(20, 6500, "high", fs=SR, output="sos"), rng.standard_normal((m, 2)) * 0.03, axis=0)
    y, i = go("whistle_remove", hf + tone(-34))
    check("门：只有高频的轨上去哨音，不因为整条的左右相关变了就退回；从头响到尾、被文件切断的线也不误退", i["applied"] and i["gate"]["mix"] == 1.0, i.get("gate", i.get("lines")))
    y, i = go("side_hf_fill", hp0(wide("holes"), 6000))
    check("门：只有高频的轨上补两侧也能全量用", i["applied"] and i["gate"]["mix"] == 1.0, i.get("gate", i.get("note")))
    lim = {**fg.CLEAN, "guard_hz": 100.0, "hf_ratio": (0.0, 1.05), "score_gain": 0.1}
    r = fg.gate(x, x - 0.86 * bp(x, 7000, 16000), SR, band_hz=[(5250, 5350), (17950, 18050)], limits=lim)
    check("门：两条线隔得远，中间的高频少了 98%，拦得住", r["status"] == "bypass" and "几段之间" in r["why"], r["why"])


# ------------------------------------------------------------------------------------- 检测
def test_side_metric() -> None:
    got = {k: hd.measure(wide(k), SR, ("side",))[0] for k in ("plain", "hat", "stop", "narrow", "right", "holes")}
    for k, name in (("plain", "宽的铺底"), ("hat", "居中的踩镲打在宽铺底上"), ("stop", "宽的声音自己停下"), ("narrow", "高频一直偏窄"), ("right", "高频偏在一边")):
        check(f"缺块：没病的不报（{name}）", max(got[k].values()) <= 0.002, got[k])
    h = got["holes"]                       # 真值：三分之一的时间；5–10 kHz 里占 3/5，10–16 kHz 里占 4/6
    check("缺块：挖掉的认得出来，占比在真值（0.20、0.22）的一半以上、不超过", 0.10 <= h["side_hole_5_10k"] <= 0.21 and 0.11 <= h["side_hole_10_16k"] <= 0.23, h)
    check("缺块：没挖的 16–20 kHz 不报", h["side_hole_16_20k"] <= 0.002, h)
    x = wide("holes")
    y = hd.side_holes(x, SR)
    q = (y["lo"] >= 7500) & (y["lo"] < 13500)
    on = dug(len(x))[np.clip((y["stft"].times * SR).astype(int), 0, len(x) - 1)]
    inside, outside = ndimage.minimum_filter1d(on, 7) > 0, ndimage.maximum_filter1d(on, 7) < 1
    check("缺块：时间对得上，挖的中段 95% 以上报、没挖的时段 1% 以下", (y["hole"][inside][:, q] >= 0.5).mean() > 0.95 and (y["hole"][outside] >= 0.5).mean() < 0.01,
          ((y["hole"][inside][:, q] >= 0.5).mean(), (y["hole"][outside] >= 0.5).mean()))


def test_shimmer_metric() -> None:
    r = {k: hd.shimmer_rate(hd.shimmer(healthy(k), SR)) for k in HEALTHY + ("单声道白噪声",)}
    for k, v in r.items():
        check(f"闪烁：没病的每秒不到 2.5 个（{k}）", v < 2.5, round(v, 2))
    x = pink(12 * SR)
    a, b = (hd.shimmer_rate(hd.shimmer(v, SR)) for v in (x, blips(x)))
    check("闪烁：粉噪接近 0，撒了每秒 15 个以后读到 10–18 个", a < 0.5 and 10 <= b <= 18, (a, b))
    v = {lv: hd.shimmer_rate(hd.shimmer(blips(x, level=lv), SR)) for lv in (0.003, 0.012, 0.03)}
    check("闪烁：高出旁边 10 dB 的弱闪点认得出大半，22 dB、30 dB 的强闪点也不会漏掉", v[0.003] > 7.5 and v[0.012] > 10 and v[0.03] > 10, v)
    h = hd.shimmer(blips(x, level=0.012), SR)
    ids = np.arange(1, h["num"] + 1)
    lo_, hi_ = (f(h["weight"], h["label"], ids) for f in (ndimage.minimum, ndimage.maximum))
    check("闪烁：一块尖峰里的权重处处一样，不会只算边上", np.array_equal(lo_, hi_) and hi_.max() > 0.5, float(np.max(hi_ - lo_)))
    lo, hi = (hd.shimmer_rate(hd.shimmer(blips(x, v), SR)) for v in (5.0, 10.0))
    check("闪烁：撒得多读数就高", a < lo < hi < b, (a, lo, hi, b))


def test_incoherence_metric() -> None:
    n = 12 * SR
    rng = np.random.default_rng(6)
    env = 0.2 + 0.8 * hits(n, 0.4, 0.3, 0.08)
    follow = rng.standard_normal((n, 2)) * env[:, None] * 0.05
    own = signal.sosfilt(signal.butter(6, 4500, "low", fs=SR, output="sos"), follow, axis=0) + hp(rng.standard_normal((n, 2)), 5000) * 0.01
    v = {k: hd.measure(z, SR, ("incoherence",))[0]["hf_incoherence"] for k, z in (("跟着走", follow), ("自己响", own), ("鼓头", healthy("鼓头")), ("镲片", healthy("镲片")))}
    check("不跟音乐走：跟着起伏的低于 0.15，自己响的高于 0.7", v["跟着走"] < 0.15 and v["自己响"] > 0.7, v)
    check("不跟音乐走：单独的鼓头、镲片不误报（0.4 以下）", v["鼓头"] < 0.4 and v["镲片"] < 0.4, v)
    t = times(8 * SR)
    tone = 0.05 * sum(np.sin(2 * np.pi * f * t + i) for i, f in enumerate((1000, 3000, 6000, 9000, 12000)))
    sway = 1 + 0.5 * np.sin(2 * np.pi * 1.7 * t)
    r = {k: hd.measure(st(z), SR, ("incoherence",)) for k, z in (("恒幅", tone), ("恒幅加 -100 dB 噪声", tone + rng.standard_normal(len(t)) * 1e-5), ("一起起伏", tone * sway), ("前一半不动", tone * np.where(t < 4, 1, sway)))}
    check("不跟音乐走：电平一直不变的长音没有起伏可比，给 None 并写明原因，不是舍入误差算出来的数", all(r[k][0]["hf_incoherence"] is None and "没有起伏" in r[k][2]["hf_incoherence"] for k in ("恒幅", "恒幅加 -100 dB 噪声")), r)
    check("不跟音乐走：一起起伏的谐波接近 0；中间有几秒不动，那几秒不掺进来", all(r[k][0]["hf_incoherence"] is not None and r[k][0]["hf_incoherence"] < 0.05 for k in ("一起起伏", "前一半不动")), {k: q[0] for k, q in r.items()})


def test_lines_metric() -> None:
    import post_measure as pm

    n = 12 * SR
    t = times(n)
    x = pink(n) + st(0.002 * np.sin(2 * np.pi * 8000 * t) + 0.0012 * np.sin(2 * np.pi * 13600 * t))
    a, b = hd.find_lines(x, SR), pm._resonances(x - x.mean(axis=0), SR)["rings"]
    check("细线：和 hf_ring_* 同一口径（条数、突出量一样，频率差 4 Hz 以内）", len(a) == len(b) == 2 and all(abs(p["prominence_db"] - q["prominence_db"]) < 0.11 and abs(p["hz"] - q["hz"]) < 4 for p, q in zip(a, sorted(b, key=lambda r: -r["prominence_db"]))), (a, b))
    check("细线：频率准到 1 Hz", len(a) == 2 and sorted(round(r["hz"]) for r in a) == [8000, 13600], a)
    check("细线：粉噪里没有", hd.find_lines(pink(n), SR) == [])
    check("细线：频段外面紧挨着一个强音，它的裙边不算细线", hd.find_lines(pink(n) + st(0.2 * np.sin(2 * np.pi * 4985 * t)), SR, 5000, 19000, 4.0) == [])
    e, med = np.zeros(40), np.full(40, -60.0)
    e[19:22], med[18:23] = (5.0, 6.0, 5.0), (-52.0, -50.0, -49.6, -49.21, -49.3)
    check("细线：峰顶几乎是平的，插出来的频率最多挪半个频点", hd.tops(np.arange(40.0), e, med, 4.0) == [(20.5, 6.0)], hd.tops(np.arange(40.0), e, med, 4.0))


def test_metric_wiring() -> None:
    import post_measure as pm
    import vocal_chain as vc

    names = ["side_hole_ratio", "side_hole_5_10k", "side_hole_10_16k", "side_hole_16_20k", "hf_shimmer_per_s", "hf_incoherence"]
    x = blips(wide("holes", 12))
    want = hd.measure(x - x.mean(axis=0), SR)[0]
    r = pm.measure_track(x, SR, None)
    check("指标：六个都登记了，没说角色和整曲都量，和检测模块的数一样", set(names) == set(want) and all(r["metrics"].get(k) == want[k] is not None for k in names) and all(pm.applies(k, "mix") and pm.applies(k, "master") for k in names), {k: r["metrics"].get(k) for k in names})
    check("指标：分轨不量这一组（省时间），也不占一栏空的", not set(names) & set(pm.measure_track(pink(SR), SR, "drums")["metrics"]) and not any(pm.applies(k, "lead_vocals") for k in names))
    p = vc.Probe(x, SR, "mixbus")
    check("指标：链里按需量的（Probe）和 measure_track 一样", all(p.metric(k) == r["metrics"][k] for k in names), {k: p.metric(k) for k in names})
    q = pm.measure_track(x[:, :1], SR, None)
    check("指标：单声道文件写明为什么没有两侧那几项", all(q["metrics"][k] is None and q["skipped"].get(k) == "单声道文件" for k in names[:4]) and q["metrics"]["hf_shimmer_per_s"] is not None, q["skipped"])
    check("指标：说明里写了只量不判，没有给合格范围", all(pm.METRICS[k].normal is None and pm.METRICS[k].group == "高频毛病" for k in names))
    tried = {}
    for sr in (8000, 16000, 22050, 44100):
        v = np.random.default_rng(1).standard_normal((4 * sr, 2)) * 0.05
        m, _, why = hd.measure(v, sr)
        tried[sr] = all((m.get(k) is None) == (k in why) for k in names)
    check("指标：低采样率不出错，量不出来的都有原因", all(tried.values()), tried)
    v = [hd.measure(z, SR) for z in (np.zeros((SR * 4, 2)), pink(300), pink(SR))]
    check("指标：静音、极短的信号不出错，量不出来的都有原因", all((m.get(k) is None) == (k in why) for m, _, why in v for k in names if m.get(k) != 0), [m for m, _, _ in v])


# ------------------------------------------------------------------------------------- 补两侧
def test_side_fill() -> None:
    x, whole = wide("holes"), wide("plain")
    y, i = go("side_hf_fill", x)
    n = len(x)
    side = lambda v: bp(0.5 * (v[:, 0] - v[:, 1]), 7300, 13500)  # noqa: E731
    core = ndimage.minimum_filter1d(dug(n), int(0.06 * SR)) > 0
    intact = ndimage.maximum_filter1d(dug(n), int(0.14 * SR)) < 1
    s0, s1, s2 = (np.mean(side(v)[core] ** 2) for v in (whole, x, y))
    back = (s2 - s1) / (s0 - s1)
    check("补两侧：挖掉的能量补回大半（0.5 倍以上），也不补过头", i["applied"] and 0.5 <= back <= 1.1, round(back, 3))
    check("补两侧：缺块占比降到原来的十分之一以下", i["side_hole_share_after"] < 0.1 * i["side_hole_share"], (i["side_hole_share"], i["side_hole_share_after"]))
    check("补两侧：左右相加和原来一样（1e-12 以内），折成单声道的电平变化 0 dB", np.max(np.abs((y - x).sum(axis=1))) < 1e-12 and abs(db(y.sum(axis=1)) - db(x.sum(axis=1))) < 1e-6, np.max(np.abs((y - x).sum(axis=1))))
    check("补两侧：没缺的时段没动（改动比侧声道低 100 dB 以上）", db(side(x)[intact]) - db((y - x)[intact, 0]) > 100, db(side(x)[intact]) - db((y - x)[intact, 0]))
    d = bp(y, 7300, 13500)
    check("补两侧：两边不相干的，补完左右还是一样重（1 dB 以内）", abs(db(d[core, 0]) - db(d[core, 1])) < 1.0, db(d[core, 0]) - db(d[core, 1]))
    check("补两侧：5 kHz 以下的信噪比 50 dB 以上", i["gate"]["tried"][-1]["outside_snr_db"] >= 50 and db(signal.sosfiltfilt(signal.butter(8, 4500, "low", fs=SR, output="sos"), y - x, axis=0)) < db(x) - 50, i["gate"]["tried"][-1])
    for k, name in (("plain", "宽的铺底"), ("hat", "居中的踩镲"), ("stop", "宽的声音自己停下"), ("narrow", "高频一直偏窄"), ("right", "高频偏在一边")):
        z = wide(k)
        w, j = go("side_hf_fill", z)
        check(f"补两侧：没病就逐样本不变（{name}）", same(w, z) and j["applied"] is False, j)
    for k in HEALTHY:
        z = healthy(k)
        z = np.stack([z[:, 0], np.concatenate([np.zeros(587), z[:-587, 0]])], axis=1)      # 右边晚 12 毫秒：高频左右不相干，是宽的
        w, j = go("side_hf_fill", z)
        check(f"补两侧：没病就逐样本不变（{k}，宽的）", same(w, z) and j["applied"] is False, j)
    # 高频本来偏在右边：补出来也要在右边
    a, b = wide("right-holes"), wide("right")
    w, j = go("side_hf_fill", a)
    lr = [db(bp(v, 7300, 13500)[core, 1]) - db(bp(v, 7300, 13500)[core, 0]) for v in (b, a, w)]
    check("补两侧：高频原来偏右的，补完还偏右（找回一半以上的左右差）", j["applied"] and lr[0] > 5 and abs(lr[1]) < 1 and lr[2] > 0.5 * lr[0], [round(v, 1) for v in lr])
    w, j = go("side_hf_fill", x, amount=0.5)
    check("补两侧：amount 减半，补上的幅度也减半", j["applied"] and abs(db(w - x) - db(y - x) + 6.02) < 0.05, db(w - x) - db(y - x))
    z = wide("narrow")
    w, j = go("side_hf_fill", z, what="narrow")
    before, after = (db(hp(0.5 * (v[:, 0] - v[:, 1]), 6000)) for v in (z, w))
    check("补两侧：what=narrow 才会把一直偏窄的补宽（4 dB 以上），左右相加仍不变", j["applied"] and after - before > 4 and np.max(np.abs((w - z).sum(axis=1))) < 1e-12, (before, after, j["gate"]["why"]))
    # 不出前回声：缺块里的一下鼓头，补出来的不能跑到它前面
    m = np.zeros(6 * SR)
    m[3 * SR : 3 * SR + 960] = np.random.default_rng(2).standard_normal(960) * np.exp(-np.arange(960) / 200)
    bed = wide("plain", 6) * 0.05
    z = bed + st(hp(m, 3000) * 0.2)
    s = 0.5 * (z[:, 0] - z[:, 1])
    gap = np.zeros(len(z))
    gap[int(2.9 * SR) : int(3.15 * SR)] = 1.0
    z = z - np.stack([1, -1])[None] * (bp(s, 6000, 15000) * ndimage.uniform_filter1d(gap, 480))[:, None]
    w, j = go("side_hf_fill", z, min_share=0.0)
    f = (w - z)[:, 0]
    pre, post = db(f[int(2.95 * SR) : int(2.995 * SR)]), db(f[3 * SR : int(3.03 * SR)])
    check("补两侧：缺块里有一下鼓头，补出来的不跑到它前面（前面低 6 dB 以上，或根本没补这一块）", not j["applied"] or post - pre > 6, (j.get("side_hole_share"), pre, post))
    # what=narrow 的底线：锚点带里两侧和中间差不多响、甚至更响时，照它补高频会补过头。低频占了大半能量，只看整条的数看不出来
    v = np.random.default_rng(5).standard_normal((12 * SR, 2)) * 0.005
    low = st(signal.sosfilt(signal.butter(4, 800, "low", fs=SR, output="sos"), pink(12 * SR, 7, 0.1)[:, 0]))
    seen = {}
    for name, part, up in (("本来很窄", 0.1, 1.1), ("本来就宽", 0.7, 0.7)):
        m, s = v[:, 0], v[:, 1] * part + bp(v[:, 1], 2800, 4700) * up
        z = np.stack([m + s, m - s], axis=1) + low
        w, j = go("side_hf_fill", z, what="narrow")
        d = [bp(q, 6000, 19000) for q in (z, w)]
        seen[name] = [j["gate"]["mix"]] + [round(float(np.corrcoef(q[:, 0], q[:, 1])[0, 1]), 2) for q in d] + [round(db(q) - db(q.mean(axis=1)), 2) for q in d]
    check("补两侧：what=narrow 也有底线，补完左右相关不低过 0，折成单声道最多多损失 2 dB（过了就少补一点）",
          all(0 < q[0] < 1 and q[2] > -0.02 and q[4] - q[3] < 2.05 for q in seen.values()), seen)


def bursts(corr: float, secs: int = 8) -> tuple:
    """中间是一串陡起音的高频噪声，两侧和它的相关是 corr，每五下把两侧的 7–13 kHz 挖掉一次。返回 (中间, 没挖的两侧, 挖过的两侧, 挖掉的那几下的起点)。"""
    rng, n = np.random.default_rng(1), secs * SR
    v, hit = np.zeros((n, 2)), [int((0.3 + 0.25 * k) * SR) for k in range(4 * secs - 4)]
    k = int(0.12 * SR)
    for a in hit:
        q = hp0(rng.standard_normal((k, 2)), 3000) * np.exp(-np.arange(k) / (0.03 * SR))[:, None]
        v[a : a + k] += q @ np.array([[1.0, 0.5 * corr], [0.0, 0.5 * math.sqrt(1 - corr ** 2)]])
    v = 0.2 * v + hp0(rng.standard_normal((n, 2)), 3000) * 2e-4
    s = hd._Stft(v[:, [1]], SR, 40)
    g, dug_ = np.ones((s.frames, len(s.freqs)), np.float32), hit[3::5]
    for a in dug_:
        g[np.ix_((s.times > a / SR - 0.06) & (s.times < a / SR + 0.15), (s.freqs > 7000) & (s.freqs < 13000))] = 0.01
    return v[:, 0], v[:, 1], s.apply(g)[:, 0], dug_


def test_fill_corr() -> None:
    """照左右相关补：不管高频原来偏在哪边、偏多少，补进来的都不能跑到起音前面，相关也要对得上。"""
    pre, off = {}, {}
    for c in (-0.95, -0.85, -0.7, -0.5, 0.0, 0.5, 0.7, 0.85, 0.95):
        m, s, cut, at = bursts(c)
        x = np.stack([m + cut, m - cut], axis=1)
        y, i = go("side_hf_fill", x, min_share=0.0)
        add = hp0(0.5 * ((y - x)[:, 0] - (y - x)[:, 1]), 5000)
        lv = lambda a, b: np.mean([db(add[q + int(a * 48) : q + int(b * 48)]) for q in at])  # noqa: E731
        pre[c] = round(max(lv(-40, -20), lv(-20, -10), lv(-10, -5)) - lv(0, 20), 1) if i["applied"] else 0.0
        q = np.concatenate([np.arange(a, a + int(0.12 * SR)) for a in at])
        A, M, S = (bp(v, 7300, 12700)[q] for v in (add, m, s))
        off[c] = round(float(np.corrcoef(A, M)[0, 1] - np.corrcoef(S, M)[0, 1]), 3)
    check("补两侧：相关从 −0.95 到 0.95，补进来的在起音前 5 毫秒以前都比起音后低 35 dB 以上", max(pre.values()) < -35, pre)
    check("补两侧：补出来的和中间声道的相关，和没挖之前的差 0.06 以内", max(abs(v) for v in off.values()) < 0.06, off)


# ------------------------------------------------------------------------------------- 压闪烁
def test_deshimmer() -> None:
    x = pink(12 * SR)
    b = blips(x)
    y, i = go("deshimmer", b)
    check("压闪烁：闪点减少六成以上", i["applied"] and i["shimmer_per_s_after"] < 0.4 * i["shimmer_per_s"], (i.get("shimmer_per_s"), i.get("shimmer_per_s_after"), i.get("gate")))
    weak = blips(x, 40.0, 0.0025)                                # 贴着门槛的弱闪点：在修的那套分帧上刚好压到线下，换一套又冒出来
    w, j = go("deshimmer", weak)
    moved = [hd.shimmer_rate(hd.shimmer(w[k:], SR)) for k in (0, 128, 256, 384)]
    check("压闪烁：报的读数不虚好（换三套分帧来量，都不比报的多 0.5 个/秒以上），而且四套都减少八成以上", j["applied"] and max(moved[1:]) < moved[0] + 0.5 and max(moved) < 0.2 * j["shimmer_per_s"], (j.get("shimmer_per_s"), [round(v, 2) for v in moved]))
    before, after = db(hp(b - x, 5000)), db(hp(y - x, 5000))
    check("压闪烁：离没撒尖峰的原底更近了（差值小 3 dB 以上）", before - after > 3, (before, after))
    for k in HEALTHY:
        z = healthy(k)
        w, j = go("deshimmer", z)
        check(f"压闪烁：没病就逐样本不变（{k}）", same(w, z) and j["applied"] is False, j)
        w, j = go("deshimmer", z, min_per_s=0.0)
        d = db(hp(z, 5000)) - db(hp(w - z, 5000)) if j["applied"] else 999.0
        check(f"压闪烁：硬要跑也伤不到（{k}，5 kHz 以上的改动低 35 dB 以上）", d > 35, (round(d, 1), j.get("note")))
    # 不挖洞：压过的格子，剩下的能量不比没撒尖峰的原底少
    h = hd.shimmer(b, SR)
    P0, P1, Px = (hd.hf_power(hd._Stft(v, SR, hd.SHIM_MS), h["b0"], h["b1"])[0] for v in (b, y, x))
    deep = P0 > 2 * P1
    left = 10 * math.log10(P1[deep].sum() / Px[deep].sum())
    check("压闪烁：不挖洞（压过的格子里剩下的能量不低于原底，也不高过它 8 dB）", deep.sum() > 200 and -1.0 < left < 8.0, (int(deep.sum()), round(left, 2)))
    z = st(blips(x)[:, 0], 0.5)
    w, j = go("deshimmer", z)
    check("压闪烁：两边一样的闪点压得也一样，声像不动", j["applied"] and np.max(np.abs(w[:, 1] - 0.5 * w[:, 0])) < 1e-7, np.max(np.abs(w[:, 1] - 0.5 * w[:, 0])))
    # 左边在闪，右边同一频率上有别的声音：一直响着的，或者每次正好有个 0.2 秒的音
    at, k, t = [int((0.3 + 0.32 * q) * SR) for q in range(36)], int(0.06 * SR), times(len(x))
    fell = {}
    for name, f0, amp, long in (("一直响", 8000, 0.001, None), ("0.2 秒的音", 11000, 0.0025, int(0.2 * SR))):
        g = np.ones(len(x)) if long is None else np.zeros(len(x))
        for a in at if long else ():
            g[a + (k - long) // 2 : a + (k + long) // 2] = np.sqrt(np.hanning(long))
        z = x + np.stack([0 * t, amp * g * np.sin(2 * np.pi * f0 * t + 1)], axis=1)
        for a in at:
            z[a : a + k, 0] += np.hanning(k) * np.sin(2 * np.pi * f0 * times(k)) * 0.012
        w, j = go("deshimmer", z, min_per_s=0.5)
        d = [bp(v, f0 - 60, f0 + 60) for v in (z, w)]
        fell[name] = np.array([[db(d[1][a + k // 2 - 700 : a + k // 2 + 700, c]) - db(d[0][a + k // 2 - 700 : a + k // 2 + 700, c]) for c in (0, 1)] for a in at])
    check("压闪烁：左边在闪的时候，右边同一频率上一直响的音不跟着低（36 次里最多低 3 dB，左边压掉 6 dB 以上）", fell["一直响"][:, 1].min() > -3 and np.median(fell["一直响"][:, 0]) < -6, {k: (np.round(v.min(axis=0), 1), np.round(np.median(v, axis=0), 1)) for k, v in fell.items()})
    check("压闪烁：右边每次正好有个响的 0.2 秒的音，也不去压它（它自己也算进读数，压了左边读数降不下来，就整个不做）", fell["0.2 秒的音"][:, 1].min() > -3, np.round(fell["0.2 秒的音"].min(axis=0), 1))
    # 修完整条小到算静音，毛病量不出来了：不能报错，交给保真门
    rng, n = np.random.default_rng(3), 6 * SR
    z = bp(rng.standard_normal((n, 2)), 4000, 18000) * 10 ** (-118 / 20)
    for q in range(60):
        a, k = int((0.05 + 0.095 * q) * SR), int(0.05 * SR)
        z[a : a + k] += st(np.hanning(k) * np.sin(2 * np.pi * (6000 + 137 * (q * 7 % 60)) * times(k)) * 10 ** (-95 / 20))
    w, j = go("deshimmer", z, min_per_s=0.5)
    check("压闪烁：修完整条小到算静音时不报错，保真门写“量不出来”", "量不出来" in str(j.get("gate")), j)
    w, j = go("deshimmer", b, amount=0.5)
    check("压闪烁：amount 小，压得就少", db(w - b) < db(y - b) - 3, (db(w - b), db(y - b)))
    # 起音：鼓头和闪点同时开始，鼓头那 10 毫秒不变
    z, rng = x.copy(), np.random.default_rng(3)
    near = np.zeros(len(x), bool)
    for a in range(int(0.1 * SR), len(x) - SR, int(0.5 * SR)):
        k = int(0.07 * SR)
        z[a : a + 960] += st(rng.standard_normal(960) * np.exp(-np.arange(960) / 300) * 0.6)
        z[a : a + k] += st(np.exp(-np.arange(k) / (0.03 * SR)) * np.sin(2 * np.pi * rng.uniform(5500, 15000) * times(k)) * 0.03)
        near[a : a + 480] = True
    w, j = go("deshimmer", z, min_per_s=0.0)
    d = db(hp0(z, 5000)[near]) - db((w - z)[near])
    check("压闪烁：鼓头和闪点同时开始时，鼓头那 10 毫秒不变（改动低 60 dB 以上；不护的话只低 45 dB）", j["applied"] and d > 60, (round(d, 1), j.get("note")))


# ------------------------------------------------------------------------------------- 去哨音
def test_whistle(tmp: Path) -> None:
    n = 12 * SR
    t, bed = times(n), pink(n)
    tone = lambda f, a: st(a * np.sin(2 * np.pi * f * t))  # noqa: E731
    x = bed + tone(8000, 0.0025)
    y, i = go("whistle_remove", x)
    f, e0, _ = hd.line_spectrum(x, SR, 5000, 19000)
    e1 = hd.line_spectrum(y, SR, 5000, 19000)[1]
    w = np.abs(f - 8000) < 80
    check("去哨音：突出 12 dB 以上的线降到 4 dB 以下", i["applied"] and e0[w].max() > 12 and e1[w].max() < 4, (e0[w].max(), e1[w].max(), i.get("gate")))
    check("去哨音：不留坑（旁边 80 Hz 里最低的不低过 −2.5 dB）", e1[w].min() > -2.5, (e0[w].min(), e1[w].min()))
    fq, D = np.fft.rfftfreq(n, 1 / SR), np.abs(np.fft.rfft((y - x)[:, 0] * np.hanning(n))) ** 2
    away = np.abs(fq - 8000) > 300
    check("去哨音：别处没动（离线 300 Hz 以外的改动不到全部改动的百万分之一）", D[away].sum() < 1e-6 * D.sum(), D[away].sum() / D.sum())
    z = bed + tone(7040, 0.0025)
    w1, j = go("whistle_remove", z)
    check("去哨音：正好是 A8 的细线当音乐，逐样本不变", same(w1, z) and j["lines"][0]["cut"] is False and "音符" in j["lines"][0]["keep"], j)
    w1, j = go("whistle_remove", z, note_cents=0.0)
    check("去哨音：note_cents=0 就不避音符", j["applied"] and j["lines"][0]["cut"] is True, j)
    z = bed + tone(13600, 0.002)
    check("去哨音：12 kHz 以上不看音符", go("whistle_remove", z)[1]["applied"] is True)
    nj = tmp / "notes.json"
    nj.write_text(json.dumps({"tracks": {"lead_vocals": [{"pitch": 60, "on": 0, "off": 1}, {"pitch": 64, "on": 1, "off": 2}], "drums": [{"pitch": 45, "on": 0, "off": 1}]}}), encoding="utf-8")
    z = bed + tone(7040, 0.0025)
    r = [go("whistle_remove", z, notes=str(nj))[1], go("whistle_remove", z, ctx={"notes": str(nj)})[1], go("whistle_remove", bed + tone(8372.02, 0.0025), notes=str(nj))[1], go("whistle_remove", bed + tone(7902.13, 0.0025), notes=str(nj))[1]]
    check("去哨音：有扒带结果就只避歌里有的音（没有 A 就扣，有 C 就留，鼓轨不算）；从 ctx 给也一样", r[0]["applied"] and r[1]["applied"] and not r[2]["applied"] and "notes.json" in r[0]["notes_from"], [q.get("lines") for q in r[:3]])
    check("去哨音：歌里的音的第 3、5、7 次谐波也留着（E 的第 3 次谐波 B）", not r[3]["applied"] and "谐波" in r[3]["lines"][0]["note"], r[3].get("lines"))
    check("去哨音：扒带结果的路径不对就报错", raises(lambda: go("whistle_remove", z, notes=str(tmp / "nope.json")), "找不到"))
    e = np.zeros(n)
    for k in range(3):
        e[int((1 + 4 * k) * SR) : int((2.2 + 4 * k) * SR)] = 1.0
    e = ndimage.uniform_filter1d(e, 480)
    z = bed + tone(8000, 0.0025) + tone(8000, 0.03) * e[:, None]
    w1, j = go("whistle_remove", z)
    a, b = bp(z, 7900, 8100), bp(w1, 7900, 8100)
    check("去哨音：同一频率上响的音经过时几乎不动（0.3 dB 以内）", j["applied"] and abs(db(b[e > 0.99]) - db(a[e > 0.99])) < 0.3, db(b[e > 0.99]) - db(a[e > 0.99]))
    for k in ("长音", "颤音", "镲片", "鼓头", "短铃", "白噪声"):
        z = healthy(k)
        w1, j = go("whistle_remove", z)
        check(f"去哨音：没有哨音就逐样本不变（{k}）", same(w1, z), [r for r in j.get("lines", []) if r["cut"]][:5])
        check(f"去哨音：不避音符也伤不到（{k}）", same(go("whistle_remove", z, note_cents=0.0)[0], z), k)
    env = (0.03 + hits(n, 1.0, 1.0, 0.25))[:, None]
    w1, j = go("whistle_remove", bed * env + tone(8000, 0.0025) * env)
    w2, j2 = go("whistle_remove", bed * env + tone(8130, 0.0025) * env)
    w3, j3 = go("whistle_remove", bed + tone(15734, 0.0012))
    check("去哨音：在 400 Hz 整数倍上的，跟着音乐起伏也扣；别的频率上跟着起伏的当镲片、铃留着；一直不变的哪里都扣", j["applied"] and not j2["applied"] and "镲片" in j2["lines"][0]["keep"] and j3["applied"], (j["applied"], j2.get("lines"), j3.get("lines")))
    w1, j = go("whistle_remove", bed + sum(tone(f, 0.0015) for f in (7600, 8000, 8400, 8800)), note_cents=0.0)
    check("去哨音：一排间隔 400 Hz 的哨音互相不算“别的细线”，照扣", j["applied"] and sum(r["cut"] for r in j["lines"]) == 4, j.get("lines"))
    z = bed + tone(1046.5, 0.02) + sum(tone(1046.5 * h, 0.02 / h) for h in range(2, 16))
    w1, j = go("whistle_remove", z, note_cents=0.0)
    check("去哨音：基频高的长音，隔得很开的谐波也认得出是谐波", same(w1, z) and all("谐波" in r["keep"] for r in j["lines"]), j["lines"][:4])
    # 一直响着的长音：方波只有奇次谐波，脉冲波每三个、四个缺一个，都不能当哨音切
    floor = np.random.default_rng(1).standard_normal((n, 2)) * 3e-5
    wave = lambda f, ks: st(0.05 * sum(np.sin(2 * np.pi * f * k * t + k * k) / k for k in ks if f * k < 20000))  # noqa: E731
    forms = {"方波": range(1, 200, 2), "三分之一脉冲": [k for k in range(1, 200) if k % 3], "四分之一脉冲": [k for k in range(1, 200) if k % 4], "锯齿": range(1, 200)}
    hurt = {}
    for name, ks in forms.items():
        for f0 in (233.08, 440.0, 442.0):
            z = floor + wave(f0, ks)
            w1, j = go("whistle_remove", z)
            if not same(w1, z):
                hurt[name, f0] = [(r["hz"], r["avg_gr_db"]) for r in j["lines"] if r["cut"]]
    check("去哨音：方波、脉冲波、锯齿波的长音（233、440、442 Hz）一条谐波都不切", not hurt, {k: v[:4] for k, v in hurt.items()})
    real = sum(tone(f, 0.0025) for f in (8000, 9600, 13600))
    cut = {k: sorted(round(r["hz"]) for r in go("whistle_remove", z)[1]["lines"] if r["cut"]) for k, z in (("粉噪", bed + real), ("粉噪加 440 方波", bed + wave(440.0, forms["方波"]) + real), ("静底加 233 锯齿", floor + wave(233.08, forms["锯齿"]) + real))}
    check("去哨音：8000、9600、13600 Hz 的真哨音照样切，旁边有长音也只切这三条", all(v == [8000, 9600, 13600] for v in cut.values()), cut)
    z = healthy("颤音") + sum(tone(f, 0.0008) for f in (13568, 13628, 13867, 14000, 14473))
    w1, j = go("whistle_remove", z)
    check("去哨音：铃的泛音里有一条正好在 400 Hz 整数倍上，底下又有颤音长音，也留着（旁边那几条的来路不清楚，照样算“别的细线”）",
          same(w1, z) and any(abs(r["hz"] - 14000) < 2 and "泛音" in r.get("keep", "") for r in j["lines"]), [r for r in j["lines"] if abs(r["hz"] - 14000) < 600])
    nj.write_text(json.dumps({"tracks": {"lead_vocals": [{"on": 0, "off": 1}, {"pitch": None}, {"pitch": 60, "on": 0, "off": 1}]}}), encoding="utf-8")
    j = go("whistle_remove", bed + tone(8000, 0.0025), notes=str(nj))[1]
    check("去哨音：扒带结果里没有音高的音跳过，不报错", j["applied"] and "1 个音级" in j["notes_from"], j.get("notes_from"))
    j = go("whistle_remove", np.random.default_rng(3).standard_normal((n, 2)) * 10 ** (-75 / 20) + tone(8000, 10 ** (-55 / 20)))[1]
    check("去哨音：修完整条小到算静音时不报错，保真门写“量不出来”", j["applied"] is False and "量不出来" in j["gate"]["why"], j.get("gate"))
    d = {r["hz"]: r["d"] for r in ({"hz": f, "d": fr.note_distance(f, list(range(12)))} for f in (440.0, 8000.0, 3514.0))}
    check("去哨音：音分算得对（440 = A 差 0；8000 = B 高 21 音分；3514 = A 低 3 音分）", abs(d[440.0][0]) < 1e-6 and d[440.0][1] == "A" and abs(d[8000.0][0] - 21.3) < 0.2 and d[8000.0][1] == "B" and abs(d[3514.0][0] + 3.0) < 0.2, d)


# ------------------------------------------------------------------------------------- 三个一起、边界、原子
def test_together() -> None:
    n = 12 * SR
    x = blips(wide("holes", 12), level=0.001) + st(0.0025 * np.sin(2 * np.pi * 8000 * times(n)))
    chain = [{"fx": k} for k in ("whistle_remove", "deshimmer", "side_hf_fill")]
    y, steps = fx_registry.apply_chain(x, SR, chain)
    m = [hd.measure(v, SR, ("side", "shimmer"))[0] | {"line": max([r["prominence_db"] for r in hd.find_lines(v, SR, min_db=1.0)] or [0.0])} for v in (x, y)]
    check("三个按顺序一起：三样毛病都变轻，每一步都过了门", all(s["info"]["applied"] and s["info"]["gate"]["status"] != "bypass" for s in steps) and m[1]["side_hole_ratio"] < 0.3 * m[0]["side_hole_ratio"]
          and m[1]["hf_shimmer_per_s"] < 0.5 * m[0]["hf_shimmer_per_s"] and m[1]["line"] < m[0]["line"] - 4, m)
    b = lambda v: db(signal.sosfiltfilt(signal.butter(8, 4500, "low", fs=SR, output="sos"), v, axis=0))  # noqa: E731
    check("三个一起：4.5 kHz 以下的信噪比 50 dB 以上", b(x) - b(y - x) > 50, b(x) - b(y - x))


def test_edges() -> None:
    for name in fr.ADAPTERS:
        a = fx_registry.get(name)
        bad = []
        for sr in (22050, 44100, 48000):
            for label, z in (("空", np.zeros((0, 2))), ("1 个样本", np.ones((1, 2)) * 0.1), ("1000 个样本", pink(1000)), ("单声道 2 秒", pink(2 * sr)[:, :1]), ("静音", np.zeros((3 * sr, 2))), ("粉噪 4 秒", pink(4 * sr)), ("满刻度", np.sign(pink(3 * sr)))):
                keep = z.copy()
                try:
                    y, i = fx_base.run(a, z, sr)
                    if not (same(z, keep) and y.shape == z.shape and np.all(np.isfinite(y)) and isinstance(i.get("applied"), bool)):
                        bad.append((sr, label, i))
                except Exception as e:  # noqa: BLE001
                    bad.append((sr, label, repr(e)))
        check(f"边界：{name} 在空、极短、单声道、静音、满刻度和三种采样率上都不出错，不改输入", not bad, bad[:3])
    ends = []
    x = blips(wide("holes", 6)) + st(0.002 * np.sin(2 * np.pi * 8000 * times(6 * SR)))
    for name, a in fr.ADAPTERS.items():
        for k, p in a.params.items():
            for v in p.choices or (p.lo, p.hi):
                try:
                    fx_base.run(a, x, SR, {k: v} if not isinstance(p.default, str) or p.choices else {})
                except Exception as e:  # noqa: BLE001
                    ends.append((name, k, v, repr(e)))
    check("边界：每个参数取到上下限都能跑", not ends, ends[:3])
    a, b = (go("side_hf_fill", x)[0] for _ in range(2))
    check("边界：同样的输入，结果逐样本相同", same(a, b))
    # 门没过时真的还原声
    keep = dict(fg.ADD)
    try:
        fg.ADD["hf_ratio"] = (5.0, 6.0)
        y, i = go("side_hf_fill", x)
    finally:
        fg.ADD.update(keep)
    check("边界：保真门没过时还回原声，info 写明原因", same(y, x) and i["applied"] is False and i["gate"]["status"] == "bypass" and "保真门" in i["note"], i)


def test_cli(tmp: Path) -> None:
    """sp.py fx apply：屏幕上说清每一步做没做；输入文件不变，采样率不变。"""
    chain = tmp / "hf.yaml"
    chain.write_text("- fx: whistle_remove\n- fx: deshimmer\n- fx: side_hf_fill\n", encoding="utf-8")
    said = {}
    for name, x in (("有病", wide("holes", 8)), ("没病", wide("plain", 8))):
        src, dst = tmp / f"{name}.wav", tmp / f"{name}-out.wav"
        common.write_wav(src, x.astype(np.float32), 44100, "FLOAT")
        sha, out = common.sha256_file(src), io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fx_registry.main(["apply", str(src), "--out", str(dst), "--chain", str(chain)])
        y, sr = common.read_audio(dst)
        said[name] = (code, out.getvalue(), common.sha256_file(src) == sha and sr == 44100, np.array_equal(y, x.astype(np.float32)))
    (c1, t1, k1, s1), (c2, t2, k2, s2) = said["有病"], said["没病"]
    check("命令行：fx apply 说清每一步做没做、用了几成", c1 == c2 == 0 and "side_hf_fill：做了，用了 100%" in t1 and "whistle_remove：没动。没有固定的细线" in t1 and t2.count("没动。") == 3, (t1, t2))
    check("命令行：输入文件不变，采样率不变；没病的写出来逐样本相同", k1 and k2 and s2 and not s1, said)


def test_atoms() -> None:
    import post_atoms as pa

    lib = pa.load_library()
    ids = ["REP.ring.whistle", "REP.shimmer.dynamic", "REP.side.hf-fill"]
    A = [lib["atoms"][k] for k in ids]
    check("原子：三个都是点名才做，标着待确认假设，有验收、退路和三选一听题", all(a["when"] == "request" and a["status"] == "assumption" and a["verify"].get("metric") and a["fallback"] in ("halve", "bypass", "revert") and len(a["ear"]["options"]) == 3 for a in A))
    orders = [a["order"] for a in A] + [lib["atoms"]["REP.hf.extend"]["order"]]
    check("原子：顺序是哨音、闪烁、两侧、频宽", orders == sorted(orders) and len(set(orders)) == 4, orders)
    fams = [f for f in ("default", "pop", "rock", "edm", "ballad", "jazz_acoustic", "cinematic", "rap") if (Path(_HERE).parent / "references" / "post" / "targets" / f"{f}.yaml").is_file()]
    seen = {}
    for f in fams:
        s = [q["atom"] for q in pa.load_chain("mixbus", f)["steps"]]
        seen[f] = [s.index(k) if k in s else -1 for k in ids + ["REP.hf.extend"]]
    check("原子：每个流派族的整曲链里都有，而且按这个顺序", len(fams) >= 6 and all(-1 not in v and v == sorted(v) for v in seen.values()), seen)
    sick = {"hf_ring_count": 3, "hf_ring_max_db": 12.0, "side_hole_ratio": 0.4, "hf_shimmer_per_s": 40.0}
    ch = pa.load_chain("mixbus", "default")
    off = {r["atom"]: r["status"] for r in pa.resolve(ch, dict(sick), "default")}
    on = {r["atom"]: r["status"] for r in pa.resolve(ch, dict(sick), "default", want=set(ids))}
    check("原子：没点名时，毛病再重也不做；点名才做", all(off[k] != "run" for k in ids) and all(on[k] == "run" for k in ids), (off, on))
    old = ("REP.ring.comb", "REP.ring.notch")
    check("原子：点了去哨音，两个固定陷波就让路；没点时照旧会跑", "run" in [off[k] for k in old] and "run" not in [on[k] for k in old], ([off[k] for k in old], [on[k] for k in old]))
    x = blips(wide("holes", 12), level=0.001)
    import vocal_chain as vc

    steps = [r for r in pa.resolve(ch, dict(sick), "default", want=set(ids)) if r["atom"] in ids]
    r = vc.run_chain(x, SR, steps, role="mixbus", family="default", want=set(ids))
    st_ = {q["atom"]: q["status"] for q in r["steps"]}
    check("原子：在链里真跑一遍，闪烁和两侧留下并过了验收，没有哨音的那步算没做", st_["REP.shimmer.dynamic"] == st_["REP.side.hf-fill"] == "run" and st_["REP.ring.whistle"] == "noop", [(q["atom"], q["status"], q.get("verdict"), q.get("reason")) for q in r["steps"]])


def main(argv=None) -> int:
    common.utf8_stdio()
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="repair_") as d:
        for func in (test_gate, test_gate_local, test_side_metric, test_shimmer_metric, test_incoherence_metric, test_lines_metric, test_metric_wiring, test_side_fill, test_fill_corr, test_deshimmer,
                     lambda: test_whistle(Path(d)), test_together, test_edges, lambda: test_cli(Path(d)), test_atoms):
            func()
    ok = sum(r[1] for r in RESULTS)
    print(f"用时 {time.time() - t0:.0f} 秒")
    print(f"高频修复自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
