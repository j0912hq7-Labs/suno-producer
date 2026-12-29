"""moves.py — 时间轴手法：只在某几拍、某一句上做的事（后期层，2026-12-22）。

效果器（sp.py fx）作用在整条轨上；这里管“第 9 小节第 3 拍停半拍”“副歌前倒放涌入”“最后一个字甩延迟”这类
有明确位置的动作。原子库里写着“配方 L1–L20”的本地做法，对应关系见 references/post/local-moves.md。

用法
  sp.py moves list [--json]                               列出手法和字段
  sp.py moves apply <输入.wav> --plan <plan.yaml> --out <输出.wav> [--bpm 96] [--offset 0.42] [--beats 4]

计划文件
  bpm: 96              # 用小节写位置时要有
  offset_s: 0.42       # 第 1 小节第 1 拍在第几秒
  beats_per_bar: 4
  moves:
    - {move: mute, from: b9.3, to: b10}                  # b小节.拍（拍可以是小数）；也可以写秒数或 1:23.5
    - {move: filter, from: b1, to: b5, hpf_hz: 300, lpf_hz: 3400}
    - {move: throw, from: b16.4, to: b17, gain_db: -6, chain: [{fx: delay, params: {note: 1/8d, feedback: 0.4, mix: 1}}]}
    - {move: flam, at: [b9.2, b13.4]}                    # 装饰音：点几个位置，或写 from + to 自动挑最重的几下

位置  数字 = 秒；"1:23.5" = 分:秒；"b9.3" = 第 9 小节第 3 拍，"b9.3.5" = 第 3.5 拍。长度可以写 length_s 或 length_beats。
输出  新的 WAV（32-bit float，采样率、长度和输入相同；原文件不动）和同名 .moves.json（每个动作解析后的秒数、输入 sha256、
      前后峰值）。
退出码  0 完成；1 处理失败；2 计划或输入有误。

范围  这些动作是编曲上的效果，用在有名字的几个位置。口吃、切片不用来大面积改写整首歌，也不用来绕过平台检测。
参考  做法来自 r15 调研（各条出处写在 local-moves.md）；代码自写，变速读取用 fx_space 的 Farrow 插值。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import fx_base  # noqa: E402

SEED = 20261222

# 手法 -> (说明, {字段: (默认, 下限, 上限, 单位或可选值, 说明)}, 位置写法)；位置写法 window = from/to，point = at + 长度，end = 落点 at
_EDGE = (10.0, 0.0, 500.0, "ms", "窗口两头的淡变")
MOVES: dict[str, tuple[str, dict, str]] = {
    "mute": ("时间窗静音、留空", {"depth_db": (-120.0, -120.0, 0.0, "dB", "压多少；-120 当静音"), "edge_ms": _EDGE}, "window"),
    "gain": ("段落电平台阶或渐变", {"start_db": (0.0, -60.0, 12.0, "dB", "开头的增益"), "end_db": (None, -60.0, 12.0, "dB", "结尾的增益，不写就和开头一样"),
                                "edge_ms": (30.0, 0.0, 2000.0, "ms", "进出这一段的淡变")}, "window"),
    "filter": ("时间窗滤波（电话、收音机、远处）", {"hpf_hz": (0.0, 0.0, 8000.0, "Hz", "高通，0 = 不做"), "lpf_hz": (0.0, 0.0, 22000.0, "Hz", "低通，0 = 不做"),
                                          "edge_ms": _EDGE}, "window"),
    "sweep": ("滤波截止频率随时间扫", {"kind": ("lpf", None, None, ("lpf", "hpf"), "扫低通还是高通"), "start_hz": (300.0, 20.0, 22000.0, "Hz", "起点"),
                                   "end_hz": (18000.0, 20.0, 22000.0, "Hz", "终点"), "edge_ms": _EDGE}, "window"),
    "width": ("宽度按时间变", {"start": (1.0, 0.0, 2.0, "倍", "开头的侧声道倍数，0 = 单声道"), "end": (None, 0.0, 2.0, "倍", "结尾的倍数，不写就和开头一样"),
                          "edge_ms": _EDGE}, "window"),
    "fx": ("只在这一段跑一条效果链", {"chain": (None, None, None, "链", "写法同 sp.py fx apply 的链文件"), "wet": (1.0, 0.0, 1.0, "", "干湿"), "edge_ms": _EDGE}, "window"),
    "throw": ("把一个字或一击单独送进延迟或混响", {"chain": (None, None, None, "链", "要全湿（mix: 1）；不写就用附点八分延迟"), "gain_db": (-6.0, -40.0, 12.0, "dB", "甩出去的声音多大"),
                                       "tail_s": (4.0, 0.1, 15.0, "s", "尾巴最长留多久"), "edge_ms": (8.0, 0.0, 200.0, "ms", "截出来的那一段两头的淡变")}, "window"),
    "gate": ("节奏门", {"pattern": ("x.", None, None, "型", "x 开 . 关，按步循环"), "steps_per_beat": (4.0, 0.25, 12.0, "步/拍", "4 = 十六分"),
                    "depth_db": (-24.0, -120.0, 0.0, "dB", "关的时候压多少"), "edge_ms": (4.0, 0.5, 60.0, "ms", "开关的淡变")}, "window"),
    "wobble": ("走带抖动", {"wow_hz": (0.6, 0.05, 4.0, "Hz", "慢抖的速度"), "wow_cents": (12.0, 0.0, 100.0, "音分", "慢抖的深度"),
                         "flutter_hz": (7.0, 2.0, 20.0, "Hz", "快抖的速度"), "flutter_cents": (3.0, 0.0, 50.0, "音分", "快抖的深度"),
                         "edge_ms": (60.0, 1.0, 500.0, "ms", "进出的淡变")}, "window"),
    "tape_stop": ("磁带停转：越放越慢直到停", {"length_s": (0.8, 0.05, 8.0, "s", "多久停下"), "curve": (1.0, 0.5, 3.0, "", "1 = 匀速减到零，越大前面掉得越快")}, "point"),
    "stutter": ("口吃、重复", {"slice_beats": (0.25, 0.0625, 2.0, "拍", "重复的那一小块多长"), "repeats": (4, 2, 32, "次", "一共响几次（含第一次）"),
                          "decay_db": (0.0, -12.0, 6.0, "dB/次", "每次重复变多少"), "edge_ms": (4.0, 1.0, 20.0, "ms", "每一块两头的淡变")}, "point"),
    "reverse_swell": ("倒放涌入：结尾正好落在音头上", {"source_s": (0.5, 0.05, 4.0, "s", "取落点后面多长的声音来倒放"), "length_s": (1.5, 0.1, 10.0, "s", "涌入多长"),
                                          "gain_db": (-6.0, -40.0, 12.0, "dB", "涌到头时比那个音低多少"), "reverb": (True, None, None, (True, False), "false = 直接倒放，不加混响"),
                                          "kind": ("hall", None, None, ("plate", "room", "hall", "chamber"), "混响类型")}, "end"),
    "sfx": ("自制过渡音效", {"kind": ("riser", None, None, ("sub_drop", "riser", "downlifter", "zap", "impact"), "哪一种"), "length_s": (2.0, 0.05, 20.0, "s", "多长"),
                        "peak_db": (-12.0, -60.0, 0.0, "dBFS", "音效自己的峰值"), "start_hz": (None, 20.0, 20000.0, "Hz", "起始频率，不写按种类取"),
                        "end_hz": (None, 20.0, 20000.0, "Hz", "结束频率，不写按种类取"), "seed": (SEED, 0, 2**31 - 1, "", "噪声种子")}, "point"),
    "place": ("把一个音频文件放到某个位置", {"file": ("", None, None, "路径", "一次性音效或采样"), "gain_db": (0.0, -60.0, 12.0, "dB", "增益"), "pan": (0.0, -1.0, 1.0, "", "−1 左 … 1 右"),
                                  "resample": (False, None, None, (True, False), "采样率不同时允许转成本轨的采样率")}, "point"),
    "flam": ("装饰音：重音前补一下轻的", {"ahead_ms": (20.0, 10.0, 60.0, "ms", "轻的那一下早多少；30 以上听得出是两下"), "gain_db": (-8.0, -30.0, 0.0, "dB", "轻的那一下的峰值比重音低多少"),
                              "piece": ("snare", None, None, ("snare", "kick", "any"), "补在哪一件上；any = 不分件"),
                              "count": (8, 1, 200, "下", "自动挑的时候最多几下，从最重的挑起")}, "hits"),
    "slowed": ("截一句放慢、音高一起降，垫在原句后面", {"rate": (0.8, 0.5, 0.98, "倍", "放慢到几倍，音高跟着降"), "gain_db": (-9.0, -40.0, 6.0, "dB", "垫的那份比原句低多少"),
                                     "delay_s": (0.0, 0.0, 10.0, "s", "晚多久进来"), "lpf_hz": (4000.0, 0.0, 22000.0, "Hz", "垫的那份只留多少 Hz 以下，0 = 不切"),
                                     "edge_ms": (15.0, 0.0, 500.0, "ms", "截出来的那一句两头的淡变")}, "window"),
}
COMMON_KEYS = {"move", "from", "to", "at", "end_at", "length_beats", "note", "atom"}
THROW_CHAIN = [{"fx": "delay", "params": {"note": "1/8d", "feedback": 0.4, "mix": 1.0}}]


class PlanError(ValueError):
    """计划写错了。"""


# ------------------------------------------------------------------ 位置
class Clock:
    """把“b9.3”“1:23.5”、秒数换成秒。"""

    def __init__(self, bpm=None, offset_s: float = 0.0, beats_per_bar: float = 4.0):
        self.bpm = float(bpm) if bpm else None
        if self.bpm is not None and not 20.0 <= self.bpm <= 400.0:
            raise PlanError(f"bpm 要在 20 到 400 之间: {bpm}")
        self.offset = float(offset_s or 0.0)
        self.bpb = float(beats_per_bar or 4.0)
        if self.bpb <= 0:
            raise PlanError("beats_per_bar 要大于 0")

    @property
    def beat(self) -> float:
        if not self.bpm:
            raise PlanError("用小节或拍写位置，要先给 bpm")
        return 60.0 / self.bpm

    def seconds(self, v, what: str = "位置") -> float:
        if isinstance(v, bool) or v is None:
            raise PlanError(f"{what}没写")
        if isinstance(v, (int, float)):
            t = float(v)
        else:
            s = str(v).strip()
            m = re.fullmatch(r"[bB](\d+)(?:\.(\d+(?:\.\d+)?))?", s)
            if m:
                bar, beat = int(m.group(1)), float(m.group(2) or 1)
                if bar < 1 or not 1.0 <= beat < self.bpb + 1:
                    raise PlanError(f"{what}看不懂: {s}（小节从 1 数，拍在 1 到 {self.bpb:g} 之间）")
                t = self.offset + ((bar - 1) * self.bpb + beat - 1.0) * self.beat
            else:
                from cut_audio import parse_time

                try:
                    t = parse_time(s)
                except ValueError as e:
                    raise PlanError(f"{what}看不懂: {s}（写秒数、1:23.5 或 b小节.拍）") from e
        if not math.isfinite(t) or t < 0:
            raise PlanError(f"{what}不能是负数: {v}")
        return t


def normalize(plan) -> tuple[Clock, list[dict]]:
    """核对计划，补默认值，把位置换成秒。返回 (时钟, 动作列表)。"""
    if isinstance(plan, list):
        plan = {"moves": plan}
    if not isinstance(plan, dict) or not isinstance(plan.get("moves"), list) or not plan["moves"]:
        raise PlanError("计划要有 moves 列表，而且不能是空的")
    extra = sorted(set(plan) - {"bpm", "offset_s", "beats_per_bar", "moves", "note"})
    if extra:
        raise PlanError(f"计划顶层有不认识的键: {', '.join(extra)}")
    clock = Clock(plan.get("bpm"), plan.get("offset_s") or 0.0, plan.get("beats_per_bar") or 4)
    out = []
    for i, mv in enumerate(plan["moves"], 1):
        if not isinstance(mv, dict) or mv.get("move") not in MOVES:
            raise PlanError(f"第 {i} 个动作: move 要是 {'、'.join(MOVES)} 之一")
        name = mv["move"]
        _, spec, where = MOVES[name]
        bad = sorted(set(mv) - set(spec) - COMMON_KEYS)
        if bad:
            raise PlanError(f"第 {i} 个动作（{name}）有不认识的键: {', '.join(bad)}")
        p = {}
        for k, (dflt, lo, hi, unit, _doc) in spec.items():
            v = mv.get(k, dflt)
            if isinstance(unit, tuple):
                if v not in unit:
                    raise PlanError(f"第 {i} 个动作（{name}）的 {k} 要是 {unit} 之一: {v}")
            elif lo is not None and v is not None:
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                    raise PlanError(f"第 {i} 个动作（{name}）的 {k} 要在 {lo:g} 到 {hi:g} {unit} 之间: {v}")
                v = int(v) if isinstance(dflt, int) and not isinstance(dflt, bool) else float(v)
            p[k] = v
        if "length_beats" in mv and "length_s" in spec:
            p["length_s"] = float(mv["length_beats"]) * clock.beat
            lo, hi = spec["length_s"][1], spec["length_s"][2]
            if not lo <= p["length_s"] <= hi:
                raise PlanError(f"第 {i} 个动作（{name}）的长度换算成 {p['length_s']:.3f} 秒，要在 {lo:g} 到 {hi:g} 秒之间")
        if where == "hits":
            if ("at" in mv) == ("from" in mv) or "end_at" in mv:
                raise PlanError(f"第 {i} 个动作（{name}）要写 at（一个或几个位置），或者 from + to（在这一段里从最重的挑起），二选一")
            where = "window"
            if "at" in mv:
                ats = mv["at"] if isinstance(mv["at"], list) else [mv["at"]]
                if not ats:
                    raise PlanError(f"第 {i} 个动作（{name}）的 at 是空的")
                p["at_s"] = [clock.seconds(v, f"第 {i} 个动作的 at ") for v in ats]
                p["t0"], where = min(p["at_s"]), ""
        if where == "window":
            a = clock.seconds(mv.get("from"), f"第 {i} 个动作的 from ")
            if "to" in mv:
                b = clock.seconds(mv["to"], f"第 {i} 个动作的 to ")
            elif "length_beats" in mv:
                b = a + float(mv["length_beats"]) * clock.beat
            else:
                raise PlanError(f"第 {i} 个动作（{name}）要写 to 或 length_beats")
            if b <= a:
                raise PlanError(f"第 {i} 个动作（{name}）的结束不晚于开始")
            p["t0"], p["t1"] = a, b
        elif where:  # 空的 = 上面已经定好位置了
            if ("at" in mv) == ("end_at" in mv):
                raise PlanError(f"第 {i} 个动作（{name}）要写 at（end_at 是“在这里结束”，二选一）")
            if "end_at" in mv:
                if "length_s" not in p or where == "end":
                    raise PlanError(f"第 {i} 个动作（{name}）不能用 end_at")
                p["t0"] = clock.seconds(mv["end_at"], f"第 {i} 个动作的 end_at ") - p["length_s"]
                if p["t0"] < 0:
                    raise PlanError(f"第 {i} 个动作（{name}）会从 0 秒之前开始")
            else:
                p["t0"] = clock.seconds(mv["at"], f"第 {i} 个动作的 at ")
        if name == "stutter":
            p["slice_s"] = p["slice_beats"] * clock.beat
        if name == "gate":
            if not re.fullmatch(r"[xX.\-]+", str(p["pattern"])) or not re.search(r"[xX]", str(p["pattern"])):
                raise PlanError(f"第 {i} 个动作的 pattern 只能用 x 和 .，至少一个 x")
            p["step_s"] = clock.beat / p["steps_per_beat"]
        if name in ("fx", "throw"):
            import fx_registry

            chain = p["chain"] if p["chain"] is not None else (THROW_CHAIN if name == "throw" else None)
            if chain is None:
                raise PlanError(f"第 {i} 个动作（fx）要写 chain")
            try:
                p["chain"] = fx_registry.normalize_chain(chain)
            except (KeyError, ValueError) as e:
                raise PlanError(f"第 {i} 个动作（{name}）的链: {e.args[0] if e.args else e}") from e
        if name == "filter" and not p["hpf_hz"] and not p["lpf_hz"]:
            raise PlanError(f"第 {i} 个动作（filter）的 hpf_hz、lpf_hz 至少写一个")
        if name == "place" and not p["file"]:
            raise PlanError(f"第 {i} 个动作（place）要写 file")
        p["move"], p["atom"], p["memo"] = name, mv.get("atom"), mv.get("note")
        out.append(p)
    return clock, out


# ------------------------------------------------------------------ 小工具
def _cos_ramp(n: int) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n) if n > 0 else np.zeros(0)


def _window(n: int, a: int, b: int, edge: int, inside: bool = False) -> tuple[int, int, np.ndarray]:
    """窗口 [a, b) 的混合系数，返回 (起, 止, 系数)。

    默认两头的淡变都在边界之前做完：进去时 a 点已经到位（压得住正好踩在 a 上的那一击），出来时 b 点已经完全还原
    （不削掉踩在 b 上的下一个强拍）。inside=True 时淡变都在窗口里面，用来截片段。
    """
    if inside:
        s, e = max(a, 0), min(b, n)
        m = e - s
        w = np.ones(max(m, 0))
        k = min(edge, m // 2)
        if k > 0:
            w[:k], w[m - k:] = _cos_ramp(k), _cos_ramp(k)[::-1]
        return s, max(e, s), w
    s, e = max(a - edge, 0), min(b, n)
    w = np.ones(max(e - s, 0))
    if a - s > 0:
        w[:a - s] = _cos_ramp(edge)[edge - (a - s):]
    k = min(edge, (e - a) // 2)
    if k > 0 and e < n:
        w[len(w) - k:] = _cos_ramp(k)[::-1]
    return s, max(e, s), w


def _mix_in(y: np.ndarray, z: np.ndarray, s: int, w: np.ndarray) -> None:
    e = s + len(w)
    y[s:e] = y[s:e] * (1.0 - w[:, None]) + z * w[:, None]


def _peak(x) -> float:
    return float(np.max(np.abs(x))) if np.size(x) else 0.0


def sweep_filter(x: np.ndarray, sr: int, kind: str, f0: float, f1: float, order: int = 4, span: tuple[int, int] | None = None) -> np.ndarray:
    """截止频率按对数从 f0 走到 f1 的零相位滤波（STFT，巴特沃斯幅频）。span 是开始扫、扫完的样本号，外面停在两端的值。"""
    nfft = 2048 if sr <= 50000 else 4096
    hop = nfft // 8
    n = x.shape[0]
    win = np.sqrt(np.hanning(nfft + 1)[:-1])
    pad = nfft
    xx = np.pad(x, ((pad, pad + nfft), (0, 0)))
    starts = np.arange(0, xx.shape[0] - nfft + 1, hop)
    i0, i1 = span or (0, n)
    pos = np.clip((starts + nfft / 2 - pad - i0) / max(i1 - i0, 1), 0.0, 1.0)
    fc = f0 * (f1 / f0) ** pos
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    out = np.zeros_like(xx)
    norm = np.zeros(xx.shape[0])
    for i in range(0, len(starts), 256):
        st = starts[i:i + 256]
        r = f[None, :] / fc[i:i + 256, None]
        if kind == "lpf":
            h = 1.0 / np.sqrt(1.0 + r ** (2 * order))
        else:
            rr = r ** order
            h = rr / np.sqrt(1.0 + rr * rr)
        for c in range(xx.shape[1]):
            fr = np.stack([xx[a:a + nfft, c] for a in st]) * win
            fr = np.fft.irfft(np.fft.rfft(fr, axis=1) * h, nfft, axis=1) * win
            for k, a in enumerate(st):
                out[a:a + nfft, c] += fr[k]
        for a in st:
            norm[a:a + nfft] += win * win
    return (out / np.maximum(norm, 1e-9)[:, None])[pad:pad + n]


def make_sfx(kind: str, sr: int, length_s: float, peak_db: float, start_hz=None, end_hz=None, seed: int = SEED) -> np.ndarray:
    """自制过渡音效，单声道。频率都不超过奈奎斯特的 0.9 倍，扫频用相位积分，不会折叠。"""
    n = max(int(round(length_s * sr)), 8)
    t = np.arange(n) / sr
    u = np.arange(n) / n
    top = 0.45 * sr
    rng = np.random.default_rng(seed)

    def exp_sweep(a: float, b: float) -> np.ndarray:
        a, b = min(a, top), min(b, top)
        fr = a * (b / a) ** u
        return np.sin(2 * np.pi * np.cumsum(fr) / sr)

    def noise_sweep(a: float, b: float) -> np.ndarray:
        a, b = min(a, top), min(b, top)
        z = rng.standard_normal((n, 1))
        return sweep_filter(z, sr, "hpf", a, b, order=2)[:, 0]

    if kind == "sub_drop":
        y = exp_sweep(start_hz or 110.0, end_hz or 30.0) * np.cos(0.5 * np.pi * np.clip((u - 0.6) / 0.4, 0, 1)) ** 2
    elif kind == "zap":
        y = exp_sweep(start_hz or 4000.0, end_hz or 400.0) * np.exp(-3.0 * u)
    elif kind == "riser":
        y = noise_sweep(start_hz or 200.0, end_hz or 6000.0) * 10 ** (-40.0 * (1 - u) / 20)
    elif kind == "downlifter":
        y = noise_sweep(start_hz or 6000.0, end_hz or 200.0) * 10 ** (-40.0 * u / 20)
    elif kind == "impact":
        boom = exp_sweep(start_hz or 90.0, end_hz or 35.0) * np.exp(-t / max(length_s / 5, 0.05))
        hiss = sweep_filter(rng.standard_normal((n, 1)), sr, "lpf", 9000.0, 400.0, order=2)[:, 0] * np.exp(-t / max(length_s / 12, 0.02))
        y = boom + 0.35 * hiss / max(_peak(hiss), 1e-9)
    else:
        raise PlanError(f"没有这种音效: {kind}")
    k = min(int(0.003 * sr), n // 4)
    y[:k] *= _cos_ramp(k)
    y[n - k:] *= _cos_ramp(k)[::-1]
    return y * (fx_base.db2lin(peak_db) / max(_peak(y), 1e-12))


def _read_file(path: str, sr: int, ch: int, resample: bool, base: Path | None) -> tuple[np.ndarray, dict]:
    import common

    p = Path(path)
    if not p.is_absolute() and base is not None:
        p = base / p
    if not p.is_file():
        raise PlanError(f"找不到要放的文件: {p}")
    z, zr = common.read_audio(p)
    z = fx_base.as2d(z)
    info = {"file": p.name, "sha256": common.sha256_file(p), "sample_rate": zr}
    if zr != sr:
        if not resample:
            raise PlanError(f"{p.name} 的采样率是 {zr}，本轨是 {sr}；确认要转换就写 resample: true")
        from scipy.signal import resample_poly

        g = math.gcd(int(zr), int(sr))
        z = resample_poly(z, sr // g, zr // g, axis=0)
        info["resampled_to"] = sr
    if z.shape[1] == 1 and ch == 2:
        z = np.repeat(z, 2, axis=1)
    elif z.shape[1] != ch:
        z = np.repeat(z.mean(axis=1, keepdims=True), ch, axis=1)
    return z, info


# ------------------------------------------------------------------ 变速
def _tape_stop(y: np.ndarray, sr: int, a: int, length: int, curve: float) -> int:
    import fx_space

    b = min(a + length, y.shape[0])
    m = b - a
    if m <= 8:
        return b
    u = np.arange(m) / length
    # 速度 (1−u)^curve，位置是它的积分；速度不超过 1，不会折叠
    pos = a + length * (1.0 - (1.0 - u) ** (curve + 1.0)) / (curve + 1.0)
    fade = np.ones(m)
    k = min(max(int(0.12 * length), 1), m)
    fade[m - k:] = _cos_ramp(k)[::-1]
    for c in range(y.shape[1]):
        rd = fx_space._Reader(y[:, c].copy())
        rd.prepare(a, int(math.ceil(pos[-1])) + 2)
        y[a:b, c] = rd.read(pos) * fade
    return b


def _wobble(x: np.ndarray, sr: int, p: dict) -> np.ndarray:
    import fx_space

    amps = [(p["wow_hz"], p["wow_cents"]), (p["flutter_hz"], p["flutter_cents"])]
    parts = [((2 ** (c / 1200.0) - 1.0) * sr / (2 * math.pi * f), 2 * math.pi * f / sr) for f, c in amps if c > 0]
    if not parts:
        return x.copy()
    shift = int(math.ceil(sum(d for d, _ in parts))) + 2  # 读取只能往回看：先整体推迟 shift 个样本，读完再挪回来，平均位置不变

    def lag(t):
        return shift + sum(d * np.sin(w * (t - shift)) for d, w in parts)

    xx = np.pad(x, ((0, shift), (0, 0)))
    return np.stack([fx_space._mod_read(xx[:, c], [lag], 2 * shift)[0] for c in range(x.shape[1])], axis=1)[shift:]


def _hits_near(y: np.ndarray, sr: int, p: dict, a: int, b: int) -> tuple[list[dict], list[int]]:
    """[a, b) 里这一件的击打（位置精确到样本、峰值），和这里所有起音的位置。"""
    from cut_audio import detect_onsets, refine_onset
    from instrument_upgrade import detect_hits

    s = max(a - int(0.5 * sr), 0)
    seg = y[s:min(b + int(0.5 * sr), y.shape[0])]
    mono = seg.mean(axis=1)
    every = sorted({refine_onset(mono, sr, float(t)) for t in detect_onsets(mono, sr, 0.05, 3.0)})
    if p["piece"] == "any":
        hits = [{"i": i, "peak": _peak(mono[i:i + int(0.03 * sr)])} for i in every]
    else:
        hits = detect_hits(seg, sr, (p["piece"],))[p["piece"]]
    return [{"i": h["i"] + s, "peak": h["peak"]} for h in hits], [i + s for i in every]


def _flam(y: np.ndarray, sr: int, p: dict, b: int | None) -> dict:
    """把重音开头的一小段复制到它前面 ahead_ms 处，压低 gain_db，在重音响起来之前收掉。

    只往重音前面那几十毫秒里加东西：重音本身、别的地方，一个样本都不改。写了 at 就在那一点前后 80 毫秒里找最近的一击；
    写了 from + to 就把这一段里这一件的击打按轻重排，取最重的 count 下，前面 ahead_ms + 100 毫秒内还有同一件的（滚奏）跳过。
    """
    x, n, ahead = y.copy(), y.shape[0], int(round(p["ahead_ms"] * sr / 1000))
    pre, near, skipped = int(0.001 * sr), int(0.08 * sr), []
    if "at_s" in p:
        pts = [int(round(t * sr)) for t in p["at_s"]]
        hits, every = _hits_near(x, sr, p, min(pts), min(max(pts), n))
        take = []
        for t, c in zip(p["at_s"], pts):
            i = min((h["i"] for h in hits), key=lambda v: abs(v - c), default=None)
            if i is None or abs(i - c) > near:
                i = min(every, key=lambda v: abs(v - c), default=None)      # 这一件没有，就用最近的起音
            if i is None or abs(i - c) > near:
                skipped.append(f"{t:.3f} 秒附近没有起音")
            else:
                take.append(i)
    else:
        a = int(round(p["t0"] * sr))
        hits, _ = _hits_near(x, sr, p, a, b)
        at = [h["i"] for h in hits]
        ok = [h for h in hits if a <= h["i"] < b and not any(0 < h["i"] - v < ahead + int(0.1 * sr) for v in at)]
        take = [h["i"] for h in sorted(ok, key=lambda h: -h["peak"])[: p["count"]]]
        if not ok:
            skipped.append("这一段里没有找到能补的击打")
    done = []
    for i in sorted(set(take)):
        s = i - pre                                                          # 重音从这里开始算，这以后不动
        if s - ahead < 0 or s + ahead > n:
            skipped.append(f"{i / sr:.3f} 秒太靠近文件头尾")
            continue
        z = x[s:s + ahead].copy()
        z[:pre] *= _cos_ramp(pre)[:, None]
        k = int(0.4 * ahead)
        z[ahead - k:] *= _cos_ramp(k)[::-1][:, None]
        top, own = _peak(x[s:min(s + int(0.03 * sr), n)]), _peak(z)
        if own <= 1e-9:
            skipped.append(f"{i / sr:.3f} 秒没有声音")
            continue
        y[s - ahead:s] += z * min(fx_base.db2lin(p["gain_db"]) * top / own, 2.0)
        done.append({"hit_s": round(i / sr, 4), "grace_s": round((i - ahead) / sr, 4)})
    return {"hits": done, "skipped": skipped, "end_s": round(max([d["hit_s"] for d in done], default=p["t0"]), 4),
            **({"warning": "；".join(skipped[:4]) + (f" 等 {len(skipped)} 处" if len(skipped) > 4 else "")} if skipped else {})}


def _slowed(y: np.ndarray, sr: int, p: dict, a: int, b: int, edge: int) -> dict:
    """截出 [a, b) 这一句，用 versions.speed 放慢（音高一起降），低 gain_db 垫回去。原句不动，放慢的那份会比原句晚收。"""
    from scipy import signal

    from versions import semitones, speed

    n = y.shape[0]
    s, e, w = _window(n, a, b, edge, inside=True)
    z = speed(y[s:e] * w[:, None], sr, p["rate"])
    if 0 < p["lpf_hz"] < 0.45 * sr:
        z = signal.sosfilt(signal.butter(2, p["lpf_hz"], fs=sr, output="sos"), z, axis=0)
    c = s + int(round(p["delay_s"] * sr))
    m = min(len(z), n - c)
    rec = {"rate": p["rate"], "semitones": round(semitones(p["rate"]), 2), "added_from_s": round(c / sr, 4), "added_to_s": round((c + max(m, 0)) / sr, 4)}
    if m < int(0.1 * sr):
        return {**rec, "warning": "放慢的那份放不下（太靠近文件末尾），跳过"}
    if m < len(z):
        k = min(int(0.1 * sr), m)
        z[m - k:m] *= _cos_ramp(k)[::-1][:, None]
        rec["warning"] = "放慢的那份超出文件末尾，截掉并淡出"
    y[c:c + m] += z[:m] * fx_base.db2lin(p["gain_db"])
    return rec




# ------------------------------------------------------------------ 执行
def apply_moves(x, sr: int, plan, base: Path | None = None) -> tuple[np.ndarray, list[dict]]:
    """按顺序做完计划里的动作。返回 (新信号, 每个动作的记录)。长度、声道、采样率不变。"""
    import fx_registry

    clock, todo = normalize(plan)
    y = fx_base.as2d(x).astype(np.float64).copy()
    n, ch = y.shape
    dur = n / sr
    ctx = {"bpm": clock.bpm} if clock.bpm else {}
    recs = []
    for i, p in enumerate(todo, 1):
        name = p["move"]
        a = int(round(p["t0"] * sr))
        if a >= n:
            raise PlanError(f"第 {i} 个动作（{name}）从 {p['t0']:.3f} 秒开始，文件只有 {dur:.3f} 秒")
        rec = {"move": name, "start_s": round(p["t0"], 4), "atom": p["atom"], "note": p["memo"]}
        edge = int(round(p.get("edge_ms", 0.0) * sr / 1000.0))
        if MOVES[name][2] == "window":
            b = min(int(round(p["t1"] * sr)), n)
            rec["end_s"] = round(b / sr, 4)
        before = y.copy() if name in ("throw", "place", "sfx", "reverse_swell") else None

        if name == "mute":
            s, e, w = _window(n, a, b, edge)
            g = 0.0 if p["depth_db"] <= -120.0 else fx_base.db2lin(p["depth_db"])
            y[s:e] *= (1.0 - w * (1.0 - g))[:, None]
        elif name == "gain":
            s, e, w = _window(n, a, b, edge)
            g1 = p["start_db"] if p["end_db"] is None else p["end_db"]
            pos = np.clip((np.arange(s, e) - a) / max(b - a, 1), 0.0, 1.0)
            y[s:e] *= (10.0 ** (w * (p["start_db"] + (g1 - p["start_db"]) * pos) / 20.0))[:, None]
        elif name in ("filter", "sweep", "width", "fx", "wobble"):
            s, e, w = _window(n, a, b, edge)
            guard = int(0.25 * sr)
            gs, ge = max(s - guard, 0), min(e + guard, n)
            seg = y[gs:ge]
            if name == "filter":
                z = seg
                if p["hpf_hz"]:
                    z = sweep_filter(z, sr, "hpf", p["hpf_hz"], p["hpf_hz"])
                if p["lpf_hz"] and p["lpf_hz"] < 0.49 * sr:
                    z = sweep_filter(z, sr, "lpf", p["lpf_hz"], p["lpf_hz"])
                z = z[s - gs:e - gs]
            elif name == "sweep":
                z = sweep_filter(seg, sr, p["kind"], p["start_hz"], min(p["end_hz"], 0.49 * sr), span=(a - gs, b - gs))[s - gs:e - gs]
            elif name == "width":
                if ch != 2:
                    raise PlanError(f"第 {i} 个动作（width）只能用在立体声上")
                w1 = p["start"] if p["end"] is None else p["end"]
                pos = np.clip((np.arange(s, e) - a) / max(b - a, 1), 0.0, 1.0)
                k = p["start"] + (w1 - p["start"]) * pos
                mid, side = (y[s:e, 0] + y[s:e, 1]) / 2, (y[s:e, 0] - y[s:e, 1]) / 2 * k
                z = np.stack([mid + side, mid - side], axis=1)
            elif name == "wobble":
                z = _wobble(seg, sr, p)[s - gs:e - gs]
            else:
                z, steps = fx_registry.apply_chain(seg, sr, p["chain"], {**ctx, "beat_offset_s": (a - gs) / sr})  # 前面有一段预热，按拍扫的哇音要知道窗口从哪开始
                z = z[s - gs:e - gs]
                rec["chain"] = [{"fx": st["fx"], "info": st.get("info")} for st in steps]
                w = w * p["wet"]
            _mix_in(y, z, s, w)
        elif name == "gate":
            t = np.arange(b - a) / sr
            pat = np.array([c in "xX" for c in str(p["pattern"])], dtype=float)
            on = pat[(np.floor(t / p["step_s"] + 1e-9).astype(np.int64)) % len(pat)]
            k = max(edge, 1)
            ker = np.hanning(k + 2)[1:-1]
            env = np.convolve(np.pad(on, (k, k), mode="edge"), ker / ker.sum(), mode="same")[k:-k]
            y[a:b] *= (10.0 ** (p["depth_db"] * (1.0 - env) / 20.0))[:, None]
        elif name == "throw":
            s, e, w = _window(n, a, b, edge, inside=True)
            tail = int(p["tail_s"] * sr)
            seg = np.zeros((e - s + tail, ch))
            seg[:e - s] = y[s:e] * w[:, None]
            z, steps = fx_registry.apply_chain(seg, sr, p["chain"], ctx)
            k = min(int(0.05 * sr), len(z) // 4)
            z[len(z) - k:] *= _cos_ramp(k)[::-1][:, None]
            m = min(len(z), n - s)
            if m < len(z):
                k = min(int(0.02 * sr), m)
                z[m - k:m] *= _cos_ramp(k)[::-1][:, None]
                rec["warning"] = "尾巴超出文件末尾，截掉并淡出"
            y[s:s + m] += z[:m] * fx_base.db2lin(p["gain_db"])
            rec["chain"] = [{"fx": st["fx"]} for st in steps]
        elif name == "tape_stop":
            rec["end_s"] = round(_tape_stop(y, sr, a, int(round(p["length_s"] * sr)), p["curve"]) / sr, 4)
        elif name == "stutter":
            m = int(round(p["slice_s"] * sr))
            if m < 16 or a + m > n:
                raise PlanError(f"第 {i} 个动作（stutter）的片段超出文件或太短")
            piece = y[a:a + m].copy()
            k = min(max(edge, 1), m // 4)
            shape = np.ones(m)
            shape[:k], shape[m - k:] = _cos_ramp(k), _cos_ramp(k)[::-1]
            end = min(a + m * p["repeats"], n)
            tail_edge = y[max(end - k, 0):end].copy()
            for r in range(1, p["repeats"]):
                s = a + r * m
                e = min(s + m, n)
                if e <= s:
                    break
                y[s:e] = (piece * shape[:, None])[:e - s] * 10 ** (p["decay_db"] * r / 20.0)
            y[a + m - k:a + m] *= _cos_ramp(k)[::-1][:, None]
            y[end - k:end] += tail_edge * _cos_ramp(k)[:, None]  # 和后面的原声接上
            rec["end_s"] = round(end / sr, 4)
        elif name == "reverse_swell":
            src_n = min(int(p["source_s"] * sr), n - a)
            length = min(int(p["length_s"] * sr), a)
            if length < int(0.02 * sr) or src_n < 16:
                raise PlanError(f"第 {i} 个动作（reverse_swell）的落点前面不够长")
            src = y[a:a + src_n] * np.concatenate([np.ones(src_n - src_n // 2), _cos_ramp(src_n // 2)[::-1]])[:, None]
            if p["reverb"]:
                # 倒过来 → 加混响 → 再倒回去：混响尾巴跑到音头前面，越来越大
                pad = np.zeros((length + src_n, ch))
                pad[:src_n] = src[::-1]
                z, _ = fx_registry.apply_chain(pad, sr, [{"fx": "reverb", "params": {
                    "kind": p["kind"], "decay_s": float(np.clip(p["length_s"] * 1.2, 0.3, 8.0)), "predelay_ms": 0.0, "mix": 1.0}}], ctx)
                z = z[src_n:src_n + length][::-1].copy()
            else:
                z = np.zeros((length, ch))
                r = src[::-1][-length:]
                z[length - len(r):] = r
            z *= np.linspace(0.0, 1.0, length)[:, None] ** 1.5
            k = min(int(0.004 * sr), length // 4)
            z[length - k:] *= _cos_ramp(k)[::-1][:, None]
            m = min(int(0.1 * sr), length)
            ref = math.sqrt(float(np.mean(y[a:a + min(int(0.1 * sr), src_n)] ** 2)))
            got = math.sqrt(float(np.mean(z[length - m:] ** 2)))
            if got <= 1e-9 or ref <= 1e-9:
                rec["warning"] = "落点后面没有声音，没有东西可以倒放，跳过"
            else:
                y[a - length:a] += z * (ref * fx_base.db2lin(p["gain_db"]) / got)
            rec["start_s"], rec["end_s"] = round((a - length) / sr, 4), round(a / sr, 4)
        elif name == "sfx":
            z = make_sfx(p["kind"], sr, p["length_s"], p["peak_db"], p["start_hz"], p["end_hz"], p["seed"])
            m = min(len(z), n - a)
            y[a:a + m] += z[:m, None]
            rec["kind"], rec["end_s"] = p["kind"], round((a + m) / sr, 4)
        elif name == "place":
            z, info = _read_file(p["file"], sr, ch, p["resample"], base)
            if ch == 2 and p["pan"]:
                th = (p["pan"] + 1.0) * math.pi / 4.0
                z = z * (np.array([math.cos(th), math.sin(th)]) * math.sqrt(2.0))
            m = min(len(z), n - a)
            y[a:a + m] += z[:m] * fx_base.db2lin(p["gain_db"])
            rec.update(info)
            rec["end_s"] = round((a + m) / sr, 4)
        elif name == "flam":
            rec.update(_flam(y, sr, p, min(int(round(p["t1"] * sr)), n) if "t1" in p else None))
        elif name == "slowed":
            rec.update(_slowed(y, sr, p, a, b, edge))
        if before is not None:
            rec["added_peak_db"] = round(float(fx_base.lin2db(_peak(y - before))), 2)
        recs.append(rec)
    if not np.isfinite(y).all():
        raise RuntimeError("结果里有无穷或非数")
    cuts = sum(r["move"] == "stutter" for r in recs)
    if cuts > 12:
        recs.append({"warning": f"口吃用了 {cuts} 处：这是点缀，不是改写整首的办法"})
    return y, recs


# ------------------------------------------------------------------ 命令行
def _table() -> list[dict]:
    where = {"window": "from + to（或 length_beats）", "point": "at（带长度的也可写 end_at）", "end": "at = 落点",
             "hits": "at（一个或几个位置），或 from + to（在里面自动挑）"}
    return [{"move": k, "doc": d, "position": where[w], "params": {q: {"default": v[0], "lo": v[1], "hi": v[2], "unit": v[3], "doc": v[4]} for q, v in s.items()}}
            for k, (d, s, w) in MOVES.items()]


def main(argv=None) -> int:
    import common

    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py moves", description="时间轴手法：只在某几拍、某一句上做的事（写新文件）")
    sub = ap.add_subparsers(dest="cmd")
    pl = sub.add_parser("list", help="列出手法和字段")
    pl.add_argument("--json", action="store_true")
    pa = sub.add_parser("apply", help="按计划处理一个文件，写出新文件")
    pa.add_argument("input")
    pa.add_argument("--plan", required=True)
    pa.add_argument("--out", required=True)
    pa.add_argument("--bpm", type=float, help="覆盖计划里的 bpm")
    pa.add_argument("--offset", type=float, help="覆盖计划里的 offset_s（第 1 小节从第几秒开始）")
    pa.add_argument("--beats", type=float, help="覆盖计划里的 beats_per_bar")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        rows = _table()
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
            return 0
        for r in rows:
            print(f"{r['move']:<14} {r['doc']}　位置：{r['position']}")
            for k, v in r["params"].items():
                rng = "" if v["lo"] is None else f"，{v['lo']:g}–{v['hi']:g}"
                unit = "/".join(map(str, v["unit"])) if isinstance(v["unit"], (tuple, list)) else v["unit"]
                print(f"    {k:<15} 默认 {v['default']}{rng} {unit}　{v['doc']}")
        return 0
    if a.cmd != "apply":
        ap.print_help()
        return 2
    import yaml

    src, dst, planp = Path(a.input), Path(a.out), Path(a.plan)
    for p, what in ((src, "输入文件"), (planp, "计划文件")):
        if not p.is_file():
            print(f"找不到{what}: {p}")
            return 2
    if dst.resolve() == src.resolve():
        print("输出不能覆盖输入：处理结果一律写成新文件")
        return 2
    try:
        plan = yaml.safe_load(planp.read_text(encoding="utf-8-sig"))
        if isinstance(plan, list):
            plan = {"moves": plan}
        if isinstance(plan, dict):
            for k, v in (("bpm", a.bpm), ("offset_s", a.offset), ("beats_per_bar", a.beats)):
                if v is not None:
                    plan[k] = v
        x, sr = common.read_audio(src)
        y, recs = apply_moves(x, sr, plan, planp.parent)
    except (PlanError, yaml.YAMLError) as e:
        print(f"计划有误: {e}")
        return 2
    dst.parent.mkdir(parents=True, exist_ok=True)
    common.write_wav(dst, y, sr, subtype="FLOAT")
    rep = dst.with_suffix(".moves.json")
    common.write_json(rep, {"tool": "moves", "created": common.now_iso(), "input": src.name,
                            "input_sha256": common.sha256_file(src), "output": dst.name, "sample_rate": sr, "samples": int(y.shape[0]),
                            "plan": plan, "moves": recs, "peak_before_db": round(float(fx_base.lin2db(_peak(x))), 2),
                            "peak_after_db": round(float(fx_base.lin2db(_peak(y))), 2)})
    for r in recs:
        if "move" in r:
            print(f"  {r['move']:<14} {r['start_s']:.3f}–{r.get('end_s', r['start_s']):.3f} s" + (f"　提醒：{r['warning']}" if r.get("warning") else ""))
        else:
            print("  提醒：" + r["warning"])
    print(f"写出: {dst}（{sum('move' in r for r in recs)} 个动作，峰值 {fx_base.lin2db(_peak(y)):.2f} dBFS）")
    if _peak(y) > 1.0:
        print("提醒：峰值超过 0 dBFS。32-bit float 不会削波，混音时压下来就行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
