"""fx_repair.py — 高频毛病的三个修复：补两侧的缺块、压会动的闪烁、去固定的哨音（后期层，2026-12-28）。都不会自己跑，点名才做。

  side_hf_fill     侧声道的高频一块一块没了的地方，照中间声道补回来。只加不减，左右相加以后和原来一样
  deshimmer        高频里零点几秒就没的孤立小尖峰，压到和旁边差不多高为止
  whistle_remove   一直停在同一频率的细线，按它自己的稳定电平扣掉；离音符太近的当音乐，不碰

顺序固定：先哨音，再闪烁，再补两侧，频宽（hf_extend）最后。反过来会把中间声道里的毛刺也复制到两侧。
三个都按 hf_defects.py 的检测定修哪里；没有这个毛病就原样返回。改完都过 fidelity_gate.py 的保真门：频段外 50 dB（整首和每一小块
各算一遍）、能量、真峰值、单声道、左右相关、毛病真的变轻，过不了就依次打到 75%、50%、25%，再不过就用原声。结果写在 info["gate"]。

原子在 references/post/atoms/repair.yaml（REP.ring.whistle、REP.shimmer.dynamic、REP.side.hf-fill），单独跑一个文件：
  sp.py fx apply <输入.wav> --out <输出.wav> --fx side_hf_fill

出处和许可
  side_hf_fill    sidespread 的 src/repair/dsp.rs（Apache-2.0，Copyright 2026 Sidespread contributors）：从中间声道取材、解二次方程只补不足的
                  那部分、原来的侧声道不动、按锚点带定宽度（what=narrow）。改动写在函数里。
  deshimmer       Deshimmer 的 core/stages/shimmer.py（MIT，Copyright (c) 2025-2026 TheApeMachine）：只压到“邻近中位数 + 阈值”、相位不动、护起音。
  whistle_remove  “12 kHz 以下离音符 15 音分以内的当音乐”来自 henricksmedia/shimmer 的教训（只借思路，没有用代码）；扣稳定电平的算法是自己写的。
阈值都是待确认假设。目的只是音质，不是为了抹掉生成特征，也不处理水印。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from scipy import ndimage

import fidelity_gate
import hf_defects as hd
from fx_base import Adapter, Param
from fx_space import _adapter, _db32, _f, _level_db, _Stft, _unchanged

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FILL_DELAY_MS = (2.0, 5.0)     # 补出来的侧声道比中间晚多少；随频率在这个范围里慢慢变，两侧听着不一样又不出前回声
FILL_NEAR_S = 1.5              # 前后各看这么久没缺的时候
FILL_OVER_DB = 3.0             # 最多比侧声道平时的电平高这么多
FILL_SLOPE_DB_OCT = 1.5        # what=narrow 时：5 kHz 以上每高一个八度，宽度少这么多
SHIM_FIND_DB = 7.0             # 修的时候找尖峰的线，比量的时候（8 dB）低 1 dB：换一套分帧再量，压线附近的也不会又冒出来
WHISTLE_GRID_HZ = (400.0, 1.5)  # 哨音都落在 400 Hz 的整数倍上（和 REP.ring.comb 同一个间隔；24 个 Suno 整曲里 6 个有，是 8000、9600、13600，最多差 0.5 Hz）；差多少以内算在上面
WHISTLE_STEADY_DB = 3.0        # 不在上面那些频率上的，电平从头到尾几乎不变（中位数比 10% 分位高不到这么多）才算哨音


def _finish(x, wet, sr, band_hz, limits, score, info: dict):
    """过保真门，把结果写进 info。没过就还原声。"""
    g = fidelity_gate.gate(x, wet, sr, band_hz=band_hz, limits=limits, score=score)
    info["gate"] = {k: g[k] for k in ("status", "mix", "why", "tried")}
    if g["status"] == "bypass":
        return _unchanged(x, f"保真门没过，用原声：{g['why']}", **info)
    return g["y"], {"applied": True, **info, "changed_level_db": _f(_level_db(g["y"] - x) - _level_db(x), 1)}


def _nodes(freqs: np.ndarray, centers: np.ndarray, lo: float, hi: float):
    """把每带一个的数铺到频点上：带中心之间直线过渡，两头到 lo、hi 归零。返回 (起点, 终点, 铺开函数)。"""
    a, z = int(np.searchsorted(freqs, lo)), int(np.searchsorted(freqs, hi, side="right"))
    at = np.concatenate([[lo], centers, [hi]])
    j = np.clip(np.searchsorted(at, freqs[a:z], side="right") - 1, 0, len(at) - 2)
    w = (freqs[a:z] - at[j]) / (at[j + 1] - at[j])

    def spread(v, hold: bool = False):                              # hold = 两头保持不变，不归零
        v = np.concatenate([v[:, :1] * hold, v, v[:, -1:] * hold], axis=1)
        return v[:, j] * (1 - w) + v[:, j + 1] * w

    return a, z, spread


@_adapter
def side_hf_fill(x, sr, ctx, amount=1.0, what="holes", lo_hz=5000.0, hi_hz=20000.0, min_share=0.02):
    """补两侧高频的缺块：y = [左 + f, 右 − f]，f 只从中间声道来，所以左右相加和原来分毫不差，原来的侧声道也一点没动。

    补到多宽：同一带前后 1.5 秒里没缺的时候，侧声道平均比中间低多少，就补到低多少；中间突然响了一下时，不超过侧声道平时的电平 3 dB。
    在 9 首真歌没有缺块的地方人为挖块再补，补回来的比原来低 2–6 dB（各首的中位数），总是偏少，不会补过头。
    只补不够的那部分：|原侧 + 补的|² = 目标²，按 500 Hz 一带解出系数，再在频率上平滑过渡，所以没有逐频点的抖动。
    往哪边补：看前后没缺的时候中、侧声道的相关 c。补的是两份相加：中间声道原样乘 c（高频本来偏在哪边，就补在哪边），加上晚 2–5 毫秒的
    乘 √(1−c²)（两边错开，听着宽）。平均下来和中间的相关正好是 c，又没有一份跑到起音前面。
    和 sidespread 不同的地方：它把“比锚点窄”的都补上，宽度取 3–4.5 kHz 的侧/中比、每高一个八度少 1.5 dB。这里默认只补突然没了的，
    宽度看自己的左邻右舍；what=narrow 才是它原来的做法（窄的混音会整首变宽）。它的相位一律偏向中间声道的正方向，侧声道是空的时候会把
    高频推到左边，这里按上面的相关来定。
    """
    if x.shape[1] != 2:
        return _unchanged(x, "单声道，没有两侧")
    if float(hi_hz) - float(lo_hz) < 1000 or sr / 2 < float(lo_hz) + 1500:
        return _unchanged(x, "处理频段太窄，或采样率太低")
    b = hd.side_bands(x, sr)
    h = hd.side_holes(x, sr, b)
    use = (h["lo"] >= lo_hz - 1) & (h["lo"] + hd.SIDE_BAND_HZ <= hi_hz + 1)
    lo, hi = float(h["lo"][use][0]), float(h["lo"][use][-1] + hd.SIDE_BAND_HZ)
    key = "hole" if what == "holes" else "narrow"
    share = hd.hole_share(h, lo, hi, key)
    if share is None or share < float(min_share):
        return _unchanged(x, "两侧的高频没有缺块" if share is not None else "这一段高频几乎没有声音", side_hole_share=_f(share or 0.0, 4))
    st, frame_s = b["stft"], b["stft"].frame_s
    centers = h["lo"][use] + hd.SIDE_BAND_HZ / 2
    Md, Sd, X = h["mid_db"][:, use], h["side_db"][:, use], h["cross"][:, use]
    M, S = 10 ** (Md / 10), 10 ** (Sd / 10)
    # 前后 1.5 秒里没缺的格子的平均；缺块自己和紧挨着的 2 帧不算
    ok = (1 - np.minimum(2 * ndimage.maximum_filter1d(h["hole"][:, use], 5, axis=0), 1)) * h["active"][:, use] + 1e-6
    size = max(3, int(round(2 * FILL_NEAR_S / frame_s)) | 1)
    mean = lambda v: ndimage.uniform_filter1d(v, size, axis=0, mode="nearest")  # noqa: E731
    den = mean(ok)
    around = lambda v: mean(v * ok) / den  # noqa: E731
    if what == "holes":
        goal = np.minimum(Md + around(Sd - Md), 10 * np.log10(np.maximum(around(S), 1e-30)) + FILL_OVER_DB)
    else:
        width = ndimage.median_filter(np.clip(10 * np.log10(h["anchor"]), -26.0, 6.0), size=max(3, int(round(1.0 / frame_s)) | 1), mode="nearest")
        goal = Md + width[:, None] - FILL_SLOPE_DB_OCT * np.log2(np.maximum(centers / 5000.0, 1.0))
    need = np.maximum(10 ** (goal / 10) - S, 0.0)
    H = np.minimum(2 * h[key][:, use], 1.0)
    coh = np.clip(around(X) / np.sqrt(np.maximum(around(M) * around(S), 1e-30)), -0.98, 0.98)
    a, z, spread = _nodes(st.freqs, centers, lo, hi)
    f = st.freqs[a:z]
    cut = np.searchsorted(f, h["lo"][use])
    cnt = np.diff(np.append(cut, z - a))
    tau = 0.001 * (np.mean(FILL_DELAY_MS) + 0.5 * (FILL_DELAY_MS[1] - FILL_DELAY_MS[0]) * np.sin(2 * np.pi * f / 2300.0))
    turn = np.exp(-2j * np.pi * np.cumsum(tau) * (st.freqs[1] - st.freqs[0]))
    mid = _Stft(st.x[:, :1], sr, hd.SIDE_MS)

    def fill(Z, k0):
        k1 = k0 + Z.shape[0]
        c = spread(coh[k0:k1], hold=True)
        u = Z[:, a:z] * (c + np.sqrt(1 - c * c) * turn)                 # 不要再除以括号里那个数的模：|c| 在 0.7 附近时它会过零，相位在几个频点里翻 180°，就成了前回声
        s = st._spec(k0, k1, 1)[:, a:z]
        p = np.add.reduceat(s.real * u.real + s.imag * u.imag, cut, axis=1) / cnt
        m = np.maximum(np.add.reduceat(u.real ** 2 + u.imag ** 2, cut, axis=1) / cnt, 1e-30)
        g = np.maximum(np.sqrt(p * p + m * need[k0:k1]) - p, 0.0) / m * (need[k0:k1] > 0)
        out = np.zeros_like(Z)
        out[:, a:z] = u * spread(np.minimum(g, 2.0) * H[k0:k1])
        return out

    add = float(amount) * mid.apply(extra=fill)[:, 0]
    side0 = _level_db(st.x[:, 1])
    info = {"side_hole_share": _f(share, 4), "added_vs_side_db": _f(_level_db(add) - side0, 1), "band_hz": [_f(lo, 0), _f(hi, 0)]}
    score = lambda y: share if y is x else hd.hole_share(hd.side_holes(y, sr), lo, hi, key)  # noqa: E731
    # 点名要补宽，频段里本来就会变宽，放宽到：折成单声道最多多损失 2 dB，左右相关不能低过 0（低过 0 就是两侧比中间还响，折单声道会塌）
    limits = fidelity_gate.ADD if what == "holes" else {**fidelity_gate.ADD, "band_fold_db": 2.0, "band_corr_drop": None, "band_corr_min": 0.0}
    y, info = _finish(x, x + np.stack([add, -add], axis=1), sr, (lo, hi), limits, score, info)
    if info["applied"]:
        info["side_hole_share_after"] = _f(info["gate"]["tried"][-1]["score"][1], 4)
    return y, info


@_adapter
def deshimmer(x, sr, ctx, amount=1.0, lo_hz=5000.0, hi_hz=16000.0, threshold_db=6.0, max_cut_db=18.0, min_per_s=2.5):
    """压会动的闪烁：只动检测认出来的孤立短尖峰，每个频点最多压到“左右 9 个频点的中位数 + threshold_db”，不往下挖。

    闪点左右一起找，压多少各看各的：只压自己这边比旁边高出来的，自己这边一直在响的（长过 0.15 秒，或前后 0.4 秒平均高出 5 dB 以上）
    不动。所以左边在闪的时候，右边同一频率上的长音基本不跟着低（0.3 秒以内的短音仍会低几 dB）。两边一样的闪点压得也一样，相位不动，
    声像不变。
    起音那几帧（4 帧，一个窗长）不动；长过 0.15 秒的当音乐，不动。
    修用的分帧和量用的错开 1/4 步：同一套分帧上修了再量，读数会虚好（实测量成 0.6 个/秒的，换一套分帧是 3 个以上）。
    """
    h = hd.shimmer(x, sr, lo_hz, hi_hz)                             # 和 hf_shimmer_per_s 同一口径：定要不要修，给保真门打分
    if h is None:
        return _unchanged(x, "信号太短，或处理频段太窄")
    rate = hd.shimmer_rate(h)
    if not rate or rate < float(min_per_s):
        return _unchanged(x, "没有几个闪点", shimmer_per_s=_f(rate or 0.0, 2))
    shift = h["stft"].hop // 4
    late, wet, cuts = np.concatenate([np.zeros((shift, x.shape[1])), x]), np.zeros_like(x), []
    h = hd.shimmer(late, sr, lo_hz, hi_hz, SHIM_FIND_DB)
    a, z, pad = h["b0"], h["b1"], hd.SHIM_BINS // 2
    # 检测是在 3 帧平滑过的功率上做的：往外放一帧、一个频点，才盖得住尖峰的边；起音门再乘一遍，免得放到鼓头上
    wide = lambda v: ndimage.maximum_filter(v, size=(3, 3))  # noqa: E731
    take = wide(np.where(h["over"], np.minimum(h["weight"] / np.float32(0.25), 1.0), 0.0)) * h["calm"].astype(np.float32)[:, None] * np.float32(amount)
    for c in range(x.shape[1]):
        own = h if x.shape[1] == 1 else hd.shimmer(late[:, [c]], sr, lo_hz, hi_hz, SHIM_FIND_DB)
        st = own["stft"]
        raw = _db32(hd.hf_power(st, a - pad, z + pad)[0])
        over = (raw - ndimage.median_filter(raw, size=(1, hd.SHIM_BINS), mode="nearest"))[:, pad:-pad] - np.float32(threshold_db)
        cuts.append(np.clip(over, 0.0, np.float32(max_cut_db)) * take * ~wide(own["held"]))
        gain = np.ones((st.frames, len(st.freqs)), dtype=np.float32)
        gain[:, a:z] = 10 ** (-cuts[-1] / 20)
        wet[:, c] = st.apply(gain)[shift:, 0]
    cut = np.stack(cuts)
    hit = cut > 0.5
    info = {"shimmer_per_s": _f(rate, 2), "max_gr_db": _f(cut.max(), 1), "touched_share": _f(hit.mean(), 5), "avg_gr_db": _f(cut[hit].mean() if hit.any() else 0.0, 1)}

    def score(y):
        v = rate if y is x else hd.shimmer_rate(hd.shimmer(y, sr, lo_hz, hi_hz))
        return None if v is None else v / rate                      # 修完整条都小到算静音：交给保真门当“量不出来”

    y, info = _finish(x, wet, sr, (float(lo_hz), min(float(hi_hz), sr / 2 - 500)), {**fidelity_gate.CLEAN, "score_gain": 0.1}, score, info)
    if info["applied"]:
        info["shimmer_per_s_after"] = _f(info["gate"]["tried"][-1]["score"][1] * rate, 2)
    return y, info


def _pitch_classes(path: str) -> tuple[list[int], str]:
    """要避开的音级（0–11）和来源：有 sp.py notes 的结果就取里面出现过的音，没有就十二个都算。"""
    if not path:
        return list(range(12)), "没有扒带结果，十二平均律的每个半音都当音符"
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"找不到扒带结果: {p}")
    d = json.loads(p.read_text(encoding="utf-8-sig"))
    got = sorted({int(n["pitch"]) % 12 for k, v in (d.get("tracks") or {}).items() if k not in ("drums", "percussion") for n in v if n.get("pitch") is not None})
    if not got:
        return list(range(12)), f"{p.name} 里没有音，十二平均律的每个半音都当音符"
    return got, f"{p.name}，出现过 {len(got)} 个音级"


def note_distance(hz: float, classes: list[int], partials=(1,), a4_hz: float = 440.0) -> tuple[float, str]:
    """离最近的音差多少音分，是哪个音。八度不分；partials 里的 3、5、7 是连第 3、5、7 次谐波（和它们的八度）一起比。"""
    best = (1e9, "")
    for pc in classes:
        for k in partials:
            c = 1200 * math.log2(hz / (k * a4_hz * 2 ** ((pc - 9) / 12)))
            c -= 1200 * round(c / 1200)
            if abs(c) < abs(best[0]):
                best = (c, NOTE_NAMES[pc] + (f" 的第 {k} 次谐波" if k > 1 else ""))
    return best


def held_note(hz: float, f: np.ndarray, med: np.ndarray, strict: bool = True) -> float | None:
    """这条细线是不是一个长音的高次谐波：低处有它的基频（前三次谐波里至少两次有），上面四个或下面四个谐波的位置上至少还有两条。是就给基频。

    不能要求紧挨着的邻居都在：方波只有奇次谐波，隔一个才有；占空比三分之一、四分之一的脉冲波每三个、四个缺一个。
    strict 是那些位置上要真有一条细线；不然只要比旁边高 3 dB 就算（颤音的谐波是一小片，不是一根线）。
    """
    e = med - ndimage.median_filter(med, size=hd.LINE_BINS, mode="nearest")
    e[med < np.interp(hz, f, med) - 40.0] = 0.0                             # 比它自己还低 40 dB 的不算：只有高频的轨，低处是数字静音，上面的“峰”是舍入误差
    p = np.array([q for q, _ in hd.tops(f, e, med, 3.0)]) if strict else f[e >= 3.0]
    has = lambda q: bool(np.any(np.abs(p - q) <= 5.0))  # noqa: E731
    for k in range(3, int(hz / 100) + 1):
        f0 = hz / k
        if sum(has(j * f0) for j in (1, 2, 3)) >= 2 and max(sum(has(hz + s * j * f0) for j in (1, 2, 3, 4)) for s in (-1, 1)) >= 2:
            return f0
    return None


@_adapter
def whistle_remove(x, sr, ctx, lo_hz=5000.0, hi_hz=19000.0, min_prominence_db=4.0, max_cut_db=24.0, note_cents=15.0, note_top_hz=12000.0, notes="", a4_hz=440.0):
    """去固定哨音：先在整条的中位数谱里找一直不动的细线，再逐帧扣掉它自己的稳定电平。

    稳定电平 = 平滑 0.5 秒以后，前后 2 秒里的 30% 分位；它比旁边高出来的那部分才扣，所以最多扣到和旁边一样高，不会留下坑。这个频率上
    刚好有响的声音经过时，该扣的那点相对很小，几乎不动。
    四种细线当音乐，只报告不碰（info 的 lines 里 cut 是 false，keep 写原因）：
      离音符近        note_top_hz 以下、离某个音符 note_cents 音分以内。没有扒带结果时，十二平均律的每个半音都算音符；有的话只算歌里
                      出现过的音，连同它们的第 3、5、7 次谐波
      是长音的谐波    低处有对应的基频，上面四个或下面四个谐波的位置上至少还有两条（方波、脉冲波缺着的那几个不要求）；自己在 400 Hz 的
                      整数倍上时（哨音常在的地方）看得严一点，那些位置上要真有细线
      像乐器的泛音    旁边 600 Hz 里还挤着两条以上不在 400 Hz 整数倍上的细线（自己在 400 Hz 整数倍上时，来路清楚的长音谐波不算）
      像镲片或铃      自己不在 400 Hz 的整数倍上，电平又跟着别的声音起伏
    和现有两样的分工：resonance_suppressor 拿谐波顶当基线，这种 4–6 dB 的细线它看不见；REP.ring.notch、REP.ring.comb 是一直压着的
    固定陷波，不看音符。点名了这一个，那两个就让路。
    """
    lines = hd.find_lines(x, sr, lo_hz, hi_hz, float(min_prominence_db))
    if not lines:
        return _unchanged(x, "没有固定的细线", lines=[])
    path = notes or ctx.get("notes") or ""
    classes, source = _pitch_classes(path)
    f, _, med = hd.line_spectrum(x, sr, 100.0, hi_hz)
    clear = set()                                                   # 前后邻居都是真细线的长音谐波，来路最清楚
    on_grid = lambda hz: abs(hz - WHISTLE_GRID_HZ[0] * round(hz / WHISTLE_GRID_HZ[0])) <= WHISTLE_GRID_HZ[1]  # noqa: E731
    for r in lines:
        if r["hz"] < float(note_top_hz):
            cents, name = note_distance(r["hz"], classes, (1, 3, 5, 7) if path else (1,), float(a4_hz))
            r.update(cents=_f(cents, 1), note=name)
            if abs(cents) <= float(note_cents) > 0:
                r["keep"] = "离音符近"
        f0 = held_note(r["hz"], f, med)
        if f0:
            clear.add(r["hz"])
        elif not on_grid(r["hz"]):
            f0 = held_note(r["hz"], f, med, strict=False)
        if f0:
            r["keep"] = f"{f0:.0f} Hz 长音的谐波"
    todo = [r for r in lines if "keep" not in r][:24]
    st = _Stft(x, sr, 170.7)
    df, b0, half_s = sr / st.n, 0, max(3, int(round(0.5 / st.frame_s)) | 1)
    if todo:
        lo, hi = min(r["hz"] for r in todo), max(r["hz"] for r in todo)
        b0 = max(0, int((lo - 60 * df) / df))
        P, full = hd.hf_power(st, b0, min(int((hi + 60 * df) / df) + 2, len(st.freqs)))
        P = P.astype(np.float64)
        live = full > np.percentile(full, 95) * 1e-4
    for r in todo:
        k = int(round(r["hz"] / df)) - b0
        lv = 10 * np.log10(np.maximum(ndimage.uniform_filter1d(P[:, k - 1 : k + 2].sum(axis=1), half_s, mode="nearest")[live], 1e-30))
        near = [q for q in lines if 0 < abs(q["hz"] - r["hz"]) < 600 and not on_grid(q["hz"])]
        if on_grid(r["hz"]):                                        # 哨音常在的频率上：旁边来路清楚的长音谐波不算数，不拿它们怀疑这一条
            near = [q for q in near if q["hz"] not in clear]
        if len(near) >= 2:
            r["keep"] = "旁边挤着别的细线，像乐器的泛音"
        elif not on_grid(r["hz"]) and np.percentile(lv, 50) - np.percentile(lv, 10) > WHISTLE_STEADY_DB:
            r["keep"] = "跟着别的声音起伏，像镲片或铃"
    for r in lines:
        r["cut"] = "keep" not in r and r in todo
    todo = [r for r in todo if r["cut"]]
    if not todo:
        return _unchanged(x, "找到的细线都像音乐，留着：" + "、".join(sorted({r["keep"] for r in lines if "keep" in r})[:4]), lines=lines[:24], notes_from=source)
    calm = lambda v: ndimage.percentile_filter(ndimage.uniform_filter1d(v, half_s, axis=0, mode="nearest"), 30,  # noqa: E731
                                               size=(max(3, int(round(4.0 / st.frame_s)) | 1), 1), mode="nearest")
    now = ndimage.uniform_filter1d(P, 3, axis=0, mode="nearest")
    gain = np.ones((st.frames, len(st.freqs)), dtype=np.float32)
    for r in todo:
        k = int(round(r["hz"] / df)) - b0
        near = np.median(P[:, np.r_[k - 34 : k - 6, k + 7 : k + 35]], axis=1, keepdims=True) * 1.44     # 随机起伏的功率，平均数是中位数的 1.44 倍
        line = calm(P[:, k - 4 : k + 5])                                                                # 左右各 4 个频点，盖住窗的裙边
        keep = np.clip(calm(near) / np.maximum(line, 1e-30), 10 ** (-float(max_cut_db) / 10), 1.0)      # 这个频点平时该留几成
        g2 = 1 - (1 - keep) * np.minimum(2 * line / np.maximum(now[:, k - 4 : k + 5], 1e-30), 1.0)      # 比平时高 3 dB 以内照扣，再响就越扣越少
        r["avg_gr_db"] = _f(float(np.mean(-10 * np.log10(g2[:, 4]))), 1)
        at = slice(b0 + k - 4, b0 + k + 5)
        gain[:, at] = np.minimum(gain[:, at], np.sqrt(g2).astype(np.float32))
    info = {"lines": sorted(lines, key=lambda r: not r["cut"])[:24], "notes_from": source, "max_gr_db": _f(max(r["avg_gr_db"] for r in todo), 1)}
    total = sum(r["prominence_db"] for r in todo)

    def left_over(y):
        if y is x:
            return 1.0
        sp = hd.line_spectrum(y, sr, lo_hz, hi_hz)
        if sp is None:                                              # 修完整条都小到算静音：交给保真门当“量不出来”
            return None
        return sum(max(float(sp[1][np.abs(sp[0] - r["hz"]) <= 9.0].max()), 0.0) for r in todo) / total

    # 处理频段就是每条线左右 50 Hz，再让出 100 Hz；线和线之间也算频段外，不许动。频段里几乎只有那条线，扣掉多少都正常，所以没有下限
    limits = {**fidelity_gate.CLEAN, "guard_hz": 100.0, "hf_ratio": (0.0, 1.05), "score_gain": 0.1}
    y, info = _finish(x, st.apply(gain), sr, [(r["hz"] - 50, r["hz"] + 50) for r in todo], limits, left_over, info)
    if info["applied"]:
        info["prominence_left"] = _f(info["gate"]["tried"][-1]["score"][1], 3)
    return y, info


ADAPTERS: dict[str, Adapter] = {a.name: a for a in [
    Adapter("side_hf_fill", side_hf_fill, {
        "amount": Param(1.0, 0.0, 1.0, "", doc="补几成"),
        "what": Param("holes", choices=("holes", "narrow"), doc="holes = 只补突然没了的块；narrow = 比 3–4.5 kHz 窄的都补，窄的混音会整首变宽"),
        "lo_hz": Param(5000.0, 5000.0, 16000.0, "Hz", doc="从哪里开始补，按 500 Hz 取整"), "hi_hz": Param(20000.0, 6000.0, 20000.0, "Hz", doc="补到哪里"),
        "min_share": Param(0.02, 0.0, 1.0, "", doc="缺块占比不到这么多就不动")},
        "stereo", "两侧高频一块一块没了的地方照中间声道补回来；只加不减，折成单声道和原来一样"),
    Adapter("deshimmer", deshimmer, {
        "amount": Param(1.0, 0.0, 1.0, "", doc="压几成"), "lo_hz": Param(5000.0, 2000.0, 12000.0, "Hz", doc="处理下限"), "hi_hz": Param(16000.0, 4000.0, 20000.0, "Hz", doc="处理上限"),
        "threshold_db": Param(6.0, 3.0, 12.0, "dB", doc="压到比邻近中位数高这么多为止；高出 7 dB 的才算尖峰"),
        "max_cut_db": Param(18.0, 1.0, 30.0, "dB", doc="一个频点最多压多少；再怎么压也不会低过 threshold_db 那条线"), "min_per_s": Param(2.5, 0.0, 100.0, "个/s", doc="每秒不到这么多个就不动")},
        "spectral", "压高频里零点几秒就没的孤立尖峰（水声、沙沙的亮点）；起音和长音不动"),
    Adapter("whistle_remove", whistle_remove, {
        "lo_hz": Param(5000.0, 1000.0, 18000.0, "Hz", doc="找细线的下限"), "hi_hz": Param(19000.0, 2000.0, 22000.0, "Hz", doc="上限"),
        "min_prominence_db": Param(4.0, 2.0, 24.0, "dB", doc="中位数谱里比旁边高多少才算细线；sp.py measure 的 hf_ring_* 用 6 dB"),
        "max_cut_db": Param(24.0, 1.0, 40.0, "dB", doc="一条线最多扣多少；再怎么扣也不会低过旁边"), "note_cents": Param(15.0, 0.0, 50.0, "cent", doc="离音符这么近就当音乐；0 = 不避"),
        "note_top_hz": Param(12000.0, 0.0, 22000.0, "Hz", doc="这个频率以上不看音符"), "notes": Param("", doc="notes.json 的路径（sp.py notes 的结果）；混音时自动带上"),
        "a4_hz": Param(440.0, 400.0, 480.0, "Hz", doc="标准音")},
        "spectral", "扣掉一直停在同一频率的细线（哨音），避开音符，不挖坑"),
]}
