"""截取片段、切采样（sp.py cut）。输出保持源采样率（不重采样，铁律 11），默认 24-bit PCM。

用法:
  sp.py cut <音频> --out <文件或目录> 以下任选一种定位:
    --start 12.5 --end 20.0                 按秒截（也接受 mm:ss.s、h:mm:ss）；不写 --end 截到结尾
    --bars 5-8 [--bpm N --offset 秒 | --chords chords.json]
                                            按小节截（含首尾小节）。chords.json 有 beats 时用实测拍点和强拍；
                                            没有就按 --bpm 和 --offset（第 1 小节起点，秒）算，--beats-per-bar 默认 4
    --chord Am [--chords chords.json] [--nth 2 | --all] [--max N]
                                            把 chords.json 里和弦名等于 Am 的段截出来（等音写法算同一个：A#m = Bbm）；
                                            写 C/E 只找低音是 E 的，只写 C 时 C/E 也算；C9、Bm7b5（Bø）、Bdim7（B°7）、G7sus4 都认；
                                            默认第 1 个，--all 每个出现都导出（文件名带序号和时间）
    --section Chorus --project <项目> [--nth 2 | --all]
                                            按 project.json 的 sections 截（名字完全相同优先，否则按包含匹配）
    --slices onset [--min-gap 0.08] [--max-len 1.5] [--onset-k 4] [--max N]
                                            按起音把一条分轨（典型是鼓轨）切成单发采样，导出成采样包目录，附 slices.json
                                            （时间、峰值、粗分类：低频重的标 kick 候选，高频噪声重的标 hat / snare 候选；
                                            粗分类只能当提示）
    --smart-segments [--target-len 30] [--max-seg-len 35] [--search-win 2] [--overlap-ms 80]
                                            按 50 ms RMS 低能量点把长音频无损均匀分段（--target-len >= 1.0 s，带重叠元信息）
  通用选项:
    --fade-ms 5        首尾淡入淡出（半余弦），并把切点吸附到 ±2 ms 内的过零点（--no-snap 关掉吸附）
                       切采样时淡入固定不超过 0.5 ms，免得削掉鼓的起音
    --loop N           把片段首尾无缝拼 N 遍：接缝用等功率交叉淡化（--xfade-ms，默认 10 ms），
                       交叉淡化用片段之后（或之前）的原始素材，循环总长 = N × 片段长，不会把小节拍长吃掉
    --normalize -1     峰值归一到 -1 dBFS（可选，采样峰值，不是真峰值）
    --subtype PCM_24   输出位深（PCM_16 / PCM_24 / FLOAT），默认 PCM_24

每次输出在输出目录写 / 更新 cut.json（manifest：源、sha256、区间、操作、时间、输出清单）。
不登记素材权利（本项目约定，2026-11-24）；旧 manifest 里的 source_rights 字段一律忽略。
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import now_iso, read_audio, read_json, same_file, sha256_file, slugify, write_json, write_wav  # noqa: E402same_file

TOOL = "cut"
VERSION = "1.0"
SNAP_MS = 2.0
SLICE_FADE_IN_MAX_MS = 0.5
SLICE_PREROLL_MS = 1.0
SLICE_MIN_MS = 15.0
SLICE_TAIL_DB = -60.0        # 切片尾部低于切片峰值这么多的部分剪掉
ONSET_REL_FLOOR = 0.08       # 起音阈值下限 = 包络最大值 × 它（待确认假设）
ONSET_RISE_DB = 3.0          # 起音前后 20 ms 的 RMS 至少涨这么多 dB（待确认假设）
CLASS_HINT = "粗分类只能当提示"
AUDIO_OUT_EXTS = {".wav", ".flac"}


class CutValidationError(ValueError):
    """低能量智能切分点校验失败时抛出的明确异常。"""


def _compute_rms_envelope(mono: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """Compute 50 ms RMS / 10 ms hop envelope block-wise to avoid giant float64 cumsum arrays."""
    win = max(1, int(round(0.050 * sr)))
    hop = max(1, int(round(0.010 * sr)))
    total_starts = max(1, mono.size - win + 1)
    block_hops = max(1, (60 * sr) // hop) * hop
    rms_parts: list[np.ndarray] = []
    time_parts: list[np.ndarray] = []
    for base in range(0, total_starts, block_hops):
        slice_end = min(mono.size, base + block_hops + win)
        seg = mono[base:slice_end].astype(np.float64)
        sq = np.concatenate(([0.0], np.cumsum(seg ** 2)))
        local_starts = np.arange(0, max(1, seg.size - win + 1), hop, dtype=np.int64)
        local_starts = local_starts[base + local_starts < total_starts]
        if base + block_hops < total_starts:
            local_starts = local_starts[local_starts < block_hops]
        if local_starts.size == 0:
            continue
        local_ends = np.minimum(seg.size, local_starts + win)
        widths = np.maximum(1, local_ends - local_starts)
        rms_parts.append(np.sqrt(np.maximum(0.0, (sq[local_ends] - sq[local_starts]) / widths)))
        time_parts.append((base + local_starts + widths * 0.5) / float(sr))
    return np.concatenate(rms_parts), np.concatenate(time_parts)


def plan_low_energy_cuts(
    mono: np.ndarray,
    sr: int,
    target_s: float = 30.0,
    max_s: float = 35.0,
    search_s: float = 2.0,
) -> list[float]:
    """Plan split boundaries (seconds) in quietest RMS valleys within each target window."""
    if sr <= 0 or mono.size == 0:
        raise CutValidationError("空音频无法切片")
    if target_s < 1.0:
        raise CutValidationError("--target-len 必须 >= 1.0 秒")
    if max_s < target_s:
        raise CutValidationError("--max-seg-len 不能小于 --target-len")
    if search_s < 0:
        raise CutValidationError("--search-win 不能为负数")

    dur = mono.size / float(sr)
    if dur < 1.0:
        raise CutValidationError(f"音频总长不足 1.0 秒 ({dur:.3f} s)，不进行智能分段")
    if dur <= max_s + 1e-6:
        return [0.0, float(dur)]

    rms, times = _compute_rms_envelope(mono, sr)
    cuts: list[float] = [0.0]
    prev = 0.0
    min_seg = max(1.0, min(target_s * 0.5, 2.0))
    while dur - prev > max_s + 1e-6:
        rem = dur - prev
        if rem < 2.0:
            raise CutValidationError(f"剩余时长 {rem:.3f}s 无法同时满足每段 >= 1.0s 且 <= {max_s:.3f}s")
        # If cutting near target_s would leave a <min_seg tail, rebalance the penultimate split near midpoint.
        if rem <= max_s + min_seg - 1e-6:
            ideal = prev + rem * 0.5
            lo = max(prev + min_seg, ideal - search_s, dur - max_s)
            hi = min(prev + max_s, ideal + search_s, dur - min_seg)
        else:
            ideal = prev + target_s
            lo = max(prev + min_seg, ideal - search_s)
            hi = min(prev + max_s, ideal + search_s, dur - min_seg)
        if hi < lo:
            lo = max(prev + 1.0, dur - max_s)
            hi = min(prev + max_s, dur - 1.0)
            if hi < lo - 1e-6:
                raise CutValidationError(f"无可行切分窗口 (prev={prev:.3f}s, dur={dur:.3f}s, max={max_s:.3f}s)")
            ideal = (lo + hi) * 0.5
        mask = (times >= lo) & (times <= hi)
        if np.any(mask):
            idx_pool = np.flatnonzero(mask)
            win_rms = rms[idx_pool]
            min_r = float(np.min(win_rms))
            tol = max(min_r * 1.12, min_r + 1e-6)
            quiet = idx_pool[win_rms <= tol]
            if quiet.size:
                chosen_idx = int(quiet[int(np.argmin(np.abs(times[quiet] - ideal)))])
            else:
                chosen_idx = int(idx_pool[int(np.argmin(win_rms))])
            chosen = float(times[chosen_idx])
        else:
            chosen = min(max(ideal, lo), hi)
        if chosen - prev < 1.0 - 1e-6 or dur - chosen < 1.0 - 1e-6 or chosen - prev > max_s + 0.05:
            chosen = min(max(ideal, prev + 1.0), min(prev + max_s, dur - 1.0))
        cuts.append(round(chosen, 6))
        prev = cuts[-1]
    cuts.append(float(dur))
    _validate_smart_cuts(cuts, dur, max_s)
    return cuts


def _validate_smart_cuts(cuts: list[float], dur: float, max_s: float) -> None:
    if len(cuts) < 2:
        raise CutValidationError(f"切点过少: {cuts}")
    if cuts[0] != 0.0:
        raise CutValidationError(f"首个切点必须为 0.0，实际 {cuts[0]}")
    if abs(cuts[-1] - dur) > 0.05:
        raise CutValidationError(f"末个切点 {cuts[-1]:.3f}s 与总时长 {dur:.3f}s 不符")
    for i in range(1, len(cuts)):
        seg_len = cuts[i] - cuts[i - 1]
        if seg_len <= 0:
            raise CutValidationError(f"切点未严格递增 ({i}): {cuts[i - 1]} >= {cuts[i]}")
        if dur >= 1.0 and seg_len < 1.0 - 1e-3:
            raise CutValidationError(f"第 {i} 段短于 1.0s 下限 ({seg_len:.3f}s < 1.0s)")
        if seg_len > max_s + 0.1:
            raise CutValidationError(f"第 {i} 段超长 ({seg_len:.3f}s > {max_s:.3f}s)")


def update_manifest(out_dir: Path, name: str, items: list[dict], run: dict) -> Path:
    """在输出目录写 / 更新 name（cut.json、stretch.json）：按输出文件名覆盖条目。"""
    path = out_dir / name
    old = read_json(path, {}) if path.is_file() else {}
    if not isinstance(old, dict):
        old = {}
    keep = [it for it in old.get("items") or [] if isinstance(it, dict) and it.get("file") not in {i["file"] for i in items}]
    all_items = keep + items
    data = {
        "tool": run["tool"], "version": run.get("version"), "updated": now_iso(),
        "items": all_items,
        "runs": (old.get("runs") or [])[-49:] + [run],
    }
    write_json(path, data)
    return path


# ------------------------------------------------------------------ 时间与小节
def parse_time(s) -> float:
    """'12.5' / '1:02.5' / '01:02:03.5' -> 秒。"""
    s = str(s).strip()
    if not s:
        raise ValueError("空的时间")
    parts = s.split(":")
    if len(parts) > 3:
        raise ValueError(f"看不懂的时间: {s!r}")
    try:
        vals = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"看不懂的时间: {s!r}（写成秒数或 mm:ss.s）") from None
    t = 0.0
    for v in vals:
        t = t * 60.0 + v
    if not math.isfinite(t) or t < 0:
        raise ValueError(f"时间不能是负数: {s!r}")
    return t


def parse_bars(s: str) -> tuple[int, int]:
    m = re.match(r"^\s*(\d+)\s*(?:[-–~～]\s*(\d+))?\s*$", str(s))
    if not m:
        raise ValueError(f"--bars 写成 5-8 或 5: {s!r}")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    if b < a:
        raise ValueError(f"--bars 结束小节小于起始小节: {s!r}")
    return a, b


def bar_times_from_chords(cj: dict, a: int, b: int) -> tuple[float, float, str]:
    beats = [float(x) for x in cj.get("beats") or []]
    bpm = float(cj.get("bpm") or 0)
    if not beats or bpm <= 0:
        raise ValueError("chords.json 里没有 beats / bpm")
    bpb = int(cj.get("beats_per_bar") or 4)
    o = int(cj.get("first_downbeat_index") or 0)
    p = 60.0 / bpm

    def beat_t(i: int) -> float:
        if i < 0:
            return max(0.0, beats[0] + i * p)
        if i < len(beats):
            return beats[i]
        return beats[-1] + (i - len(beats) + 1) * p

    s = beat_t(o + (a - 1) * bpb)
    e = beat_t(o + b * bpb)
    return s, e, f"chords.json 实测拍点（第一个强拍 = 第 {o + 1} 拍，每小节 {bpb} 拍）"


def bar_times_from_bpm(bpm: float, offset: float, bpb: int, a: int, b: int) -> tuple[float, float, str]:
    bar = bpb * 60.0 / bpm
    return offset + (a - 1) * bar, offset + b * bar, f"--bpm {bpm:g}，第 1 小节从 {offset:g} s 开始，每小节 {bpb} 拍"


# ------------------------------------------------------------------ 和弦名
_NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_QUAL_ALIAS = {"": "maj", "maj": "maj", "M": "maj", "m": "min", "min": "min", "-": "min", "7": "7", "dom7": "7",
               "maj7": "maj7", "M7": "maj7", "Δ": "maj7", "Δ7": "maj7", "m7": "m7", "min7": "m7", "-7": "m7",
               "sus2": "sus2", "sus4": "sus4", "sus": "sus4", "dim": "dim", "°": "dim", "o": "dim", "aug": "aug", "+": "aug", "N": "N"}
_QUAL_ALIAS.update({k: q for q, ks in {
    "9": "9 dom9", "maj9": "maj9 M9 Δ9", "m9": "m9 min9 -9", "11": "11 dom11", "13": "13 dom13", "7sus4": "7sus4 7sus", "dim7": "dim7 °7 o7",
    "m7b5": "m7b5 min7b5 -7b5 m7-5 min7-5 ø ø7 hdim7 hdim"}.items() for k in ks.split()})


def split_bass(name: str) -> tuple[str, int | None] | None:
    """'C/E' → ('C', 4)；没写低音是 ('C', None)；斜杠后面不是音名就 None。"""
    head, slash, low = str(name).strip().partition("/")
    m = re.match(r"^([A-Ga-g])([#b♯♭]?)$", low.strip())
    if slash and not m:
        return None
    return head, (_NOTE[m[1].upper()] + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m[2], 0)) % 12 if m else None


def norm_chord(name: str) -> tuple[int | None, str] | None:
    s = str(name).strip()
    if s.upper() in ("N", "N.C.", "NC"):
        return (None, "N")
    m = re.match(r"^([A-Ga-g])([#b♯♭]?)(.*)$", s)
    if not m:
        return None
    pc = (_NOTE[m.group(1).upper()] + {"#": 1, "♯": 1, "b": -1, "♭": -1}.get(m.group(2), 0)) % 12
    # Maj7、m7(♭5)、CØ、Cº7 也认；M7 和 m7 大小写不同，不能一起变小写
    q = re.sub(r"(?i)maj|min|dim|aug|sus|dom", lambda w: w[0].lower(), re.sub(r"[\s()]", "", m.group(3))).replace("♭", "b").replace("♯", "#").replace("Ø", "ø").replace("º", "°")
    q = _QUAL_ALIAS.get(q)
    return (pc, q) if q else None


def find_chords_json(audio: Path, given: str | None) -> Path | None:
    if given:
        p = Path(given)
        if p.is_dir():
            p = p / "chords.json"
        return p if p.is_file() else None
    for c in (audio.parent / "chords.json", audio.parent / f"{audio.stem}_chords" / "chords.json"):
        if c.is_file():
            return c
    return None


# ------------------------------------------------------------------ 处理
def snap_zero(mono: np.ndarray, idx: int, radius: int, direction: int = 0) -> int:
    """idx 附近 ±radius 内最近的过零点（相邻两点异号或为 0 时取绝对值小的那个）。direction=-1 只往前找。"""
    n = mono.size
    if n < 2 or radius <= 0:
        return int(np.clip(idx, 0, n))
    lo = max(0, idx - radius)
    hi = min(n - 1, idx + (0 if direction < 0 else radius))
    if hi <= lo:
        return int(np.clip(idx, 0, n))
    seg = mono[lo:hi + 1]
    sgn = np.signbit(seg)
    cross = np.flatnonzero((sgn[1:] != sgn[:-1]) | (seg[1:] == 0))
    if cross.size == 0:
        return int(np.clip(idx, 0, n))
    cand = lo + cross + (np.abs(seg[cross + 1]) < np.abs(seg[cross])).astype(int)
    return int(cand[np.argmin(np.abs(cand - idx))])


def half_cos(n: int, rising: bool) -> np.ndarray:
    if n <= 0:
        return np.ones(0)
    t = (np.arange(n) + 0.5) / n
    w = 0.5 - 0.5 * np.cos(np.pi * t)
    return w if rising else w[::-1]


def apply_fades(y: np.ndarray, sr: int, fin_ms: float, fout_ms: float) -> np.ndarray:
    y = y.astype(np.float64).copy()
    n = y.shape[0]
    a = min(int(round(fin_ms * sr / 1000)), n // 2)
    b = min(int(round(fout_ms * sr / 1000)), n // 2)
    if a > 0:
        y[:a] *= half_cos(a, True)[:, None]
    if b > 0:
        y[n - b:] *= half_cos(b, False)[:, None]
    return y


def make_loop(x: np.ndarray, s: int, e: int, reps: int, xf: int) -> tuple[np.ndarray, str]:
    """片段 x[s:e] 重复 reps 遍，总长 = reps × (e - s)。接缝处的交叉淡化（等功率，sin / cos）:
    片段之后还有素材时：下一遍开头 X 个样本 = 片段开头 × 淡入 + 片段之后的原始素材 × 淡出（原素材自然延续进下一遍）;
    否则片段之前有素材时：每遍最后 X 个样本 = 片段结尾 × 淡出 + 片段之前的素材 × 淡入（自然引向片段开头）;
    都没有（片段就是整个文件）时：片段结尾 × 淡出 + 片段开头 × 淡入，叠在结尾 X 个样本上。"""
    L = e - s
    body = x[s:e].astype(np.float64)
    if reps <= 1 or L <= 0:
        return body.copy(), "不循环"
    xf = int(min(xf, L // 2))
    out = np.tile(body, (reps, 1))
    if xf <= 0:
        return out, "接缝不做交叉淡化"
    t = (np.arange(xf) + 0.5) / xf
    fin = np.sin(0.5 * np.pi * t)[:, None]
    fout = np.cos(0.5 * np.pi * t)[:, None]
    n = x.shape[0]
    if e + xf <= n:
        head = body[:xf] * fin + x[e:e + xf].astype(np.float64) * fout
        for k in range(1, reps):
            out[k * L:k * L + xf] = head
        how = f"接缝 {xf} 样本等功率交叉淡化：片段之后的原始素材淡出、片段开头淡入"
    elif s - xf >= 0:
        tail = body[L - xf:] * fout + x[s - xf:s].astype(np.float64) * fin
        for k in range(reps - 1):
            out[k * L + L - xf:(k + 1) * L] = tail
        how = f"接缝 {xf} 样本等功率交叉淡化：片段结尾淡出、片段之前的原始素材淡入"
    else:
        tail = body[L - xf:] * fout + body[:xf] * fin
        for k in range(reps - 1):
            out[k * L + L - xf:(k + 1) * L] = tail
        how = f"接缝 {xf} 样本等功率交叉淡化：片段结尾淡出、片段开头淡入（片段就是整个文件，没有前后素材可用）"
    return out, how


def peak_normalize(y: np.ndarray, dbfs: float) -> tuple[np.ndarray, float]:
    pk = float(np.max(np.abs(y))) if y.size else 0.0
    if pk <= 0:
        return y, 0.0
    g = 10 ** (dbfs / 20.0) / pk
    return y * g, 20 * math.log10(g)


def peak_db(y: np.ndarray) -> float | None:
    pk = float(np.max(np.abs(y))) if y.size else 0.0
    return round(20 * math.log10(pk), 2) if pk > 0 else None


# ------------------------------------------------------------------ 切采样
def detect_onsets(mono: np.ndarray, sr: int, min_gap: float, k: float) -> np.ndarray:
    """起音时间（秒）：sac_compat.onset_envelope（对数幅度谱通量）的峰，阈值 = 中位数 + k × MAD。"""
    from scipy.signal import find_peaks  # noqa: PLC0415

    from sac_compat import onset_envelope  # noqa: PLC0415

    scale = max(1, int(round(sr / 48000)))
    n_fft, hop = 1024 * scale, 128 * scale
    env = onset_envelope(mono.astype(np.float32), sr, n_fft=n_fft, hop=hop).astype(np.float64)
    fps = sr / hop
    if env.size < 3 or not np.any(env > 0):
        return np.zeros(0)
    med = float(np.median(env))
    mad = float(np.median(np.abs(env - med))) * 1.4826
    # 鼓轨大半是静音时中位数和 MAD 都接近 0，再加一个相对最大值的下限，免得衰减尾巴里的起伏被当成起音
    thr = max(med + k * max(mad, 1e-9), ONSET_REL_FLOOR * float(env.max()))
    pk, _ = find_peaks(env, height=thr, distance=max(1, int(min_gap * fps)))
    # 起音后 20 ms 的 RMS 要比起音前 20 ms 高至少 ONSET_RISE_DB，衰减过程中的假峰不算
    w = int(0.02 * sr)
    keep = []
    for i in pk:
        c = int(i * hop)
        pre = mono[max(0, c - w - hop):max(0, c - hop)]
        post = mono[c:c + w]
        r_pre = float(np.sqrt(np.mean(pre ** 2))) if pre.size else 0.0
        r_post = float(np.sqrt(np.mean(post ** 2))) if post.size else 0.0
        if r_post > 0 and (r_pre <= 0 or 20 * math.log10(r_post / r_pre) >= ONSET_RISE_DB):
            keep.append(i)
    t = np.asarray(keep, dtype=np.float64) / fps
    # 包络第 0 帧恒为 0：文件一开头就有起音时补一个
    first = np.abs(mono[: int(0.02 * sr)])
    if first.size and float(first.max()) > 0.05 * float(np.max(np.abs(mono)) or 1) and (t.size == 0 or t[0] > min_gap):
        t = np.concatenate([[0.0], t])
    return t


def refine_onset(mono: np.ndarray, sr: int, t: float) -> int:
    """在 [t-30 ms, t+20 ms] 里找幅度峰，从峰往前退到幅度低于峰值 15% 的地方，再提前 1 ms。"""
    a = max(0, int((t - 0.030) * sr))
    b = min(mono.size, int((t + 0.020) * sr))
    if b - a < 4:
        return int(t * sr)
    w = max(1, int(0.0005 * sr))
    env = np.convolve(np.abs(mono[a:b]), np.ones(w) / w, mode="same")
    p = int(np.argmax(env))
    thr = 0.15 * env[p]
    i = p
    while i > 0 and env[i] > thr:
        i -= 1
    return max(0, a + i - int(SLICE_PREROLL_MS * sr / 1000))


def classify_slice(y: np.ndarray, sr: int) -> dict:
    """前 150 ms 的频带占比、谱平坦度、重心。低频（< 150 Hz）占一半以上 = kick 候选；高频（> 5 kHz）占 45% 以上且中频
    （150 Hz–5 kHz）不到 15% = hat 候选；其余谱平坦（噪声多）= snare 候选。粗分类只能当提示。"""
    seg = y[: int(0.15 * sr)]
    if seg.size < 64:
        return {"class": "其他", "low": None, "mid": None, "high": None, "flatness": None, "centroid_hz": None}
    nfft = 1 << int(math.ceil(math.log2(max(seg.size, 2048))))
    X = np.abs(np.fft.rfft(seg * np.hanning(seg.size), nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / sr)
    tot = float(X.sum()) or 1e-20
    low = float(X[f < 150].sum()) / tot
    high = float(X[f > 5000].sum()) / tot
    mid = 1.0 - low - high
    band = X[(f > 50) & (f < min(16000, sr / 2))]
    flat = float(np.exp(np.mean(np.log(band + 1e-20))) / (np.mean(band) + 1e-20)) if band.size else 0.0
    cen = float((f * X).sum() / tot)
    if low >= 0.5:
        c = "kick 候选"
    elif high >= 0.45 and mid < 0.15:
        c = "hat 候选"
    elif flat >= 0.05:
        c = "snare 候选"
    else:
        c = "其他"
    return {"class": c, "low": round(low, 3), "mid": round(mid, 3), "high": round(high, 3), "flatness": round(flat, 4),
            "centroid_hz": round(cen, 1)}


# ------------------------------------------------------------------ 主流程
def out_paths(out: Path, many: bool) -> tuple[Path, Path | None]:
    """(输出目录, 单文件路径或 None)。"""
    if out.suffix.lower() in AUDIO_OUT_EXTS:
        if many:
            raise ValueError(f"这次会导出多个文件，--out 要给目录，不是文件: {out}")
        return out.parent, out
    return out, None


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="sp.py cut", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", help="源音频")
    ap.add_argument("--out", required=True, help="输出文件（.wav / .flac）或目录")
    g = ap.add_argument_group("定位（选一种）")
    g.add_argument("--start", help="起点（秒或 mm:ss.s）")
    g.add_argument("--end", help="终点（秒或 mm:ss.s，默认到结尾）")
    g.add_argument("--bars", help="小节范围，例如 5-8（含首尾）")
    g.add_argument("--chord", help="按和弦名截，例如 Am")
    g.add_argument("--section", help="按 project.json 的段落名截，例如 Chorus")
    g.add_argument("--slices", choices=["onset"], help="按起音切成单发采样")
    g.add_argument("--smart-segments", action="store_true", help="按 50ms RMS 低能量点把整曲无损分段")
    ap.add_argument("--chords", help="chords.json（sp.py chords 的输出；默认找源文件旁边的 chords.json 或 <名>_chords/chords.json）")
    ap.add_argument("--bpm", type=float, help="--bars 没有 chords.json 时用的速度")
    ap.add_argument("--offset", default="0", help="--bars 按 --bpm 算时第 1 小节的起点（秒，默认 0）")
    ap.add_argument("--beats-per-bar", type=int, default=4, help="--bars 按 --bpm 算时每小节几拍（默认 4）")
    ap.add_argument("--project", help="--section 用的项目（目录或歌名）")
    ap.add_argument("--nth", type=int, help="--chord / --section 取第几个（从 1 数，默认 1）")
    ap.add_argument("--all", action="store_true", help="--chord / --section 每个出现都导出")
    ap.add_argument("--max", type=int, help="--all / --slices 最多导出几个")
    ap.add_argument("--min-gap", type=float, default=0.08, help="--slices 两个起音至少隔多少秒（默认 0.08）")
    ap.add_argument("--max-len", type=float, default=1.5, help="--slices 单个采样最长秒数（默认 1.5）")
    ap.add_argument("--onset-k", type=float, default=4.0, help="--slices 起音阈值 = 中位数 + k × MAD（默认 4，越小切得越多）")
    ap.add_argument("--target-len", type=float, default=30.0, help="--smart-segments 目标段长秒数（默认 30，须 >= 1.0）")
    ap.add_argument("--max-seg-len", type=float, default=0.0, help="--smart-segments 单段上限秒数（默认 target * 1.15）")
    ap.add_argument("--search-win", type=float, default=2.0, help="--smart-segments 低能量搜索窗口 ± 秒数（默认 2.0）")
    ap.add_argument("--overlap-ms", type=float, default=80.0, help="--smart-segments 每段对称重叠毫秒（默认 80）")
    ap.add_argument("--fade-ms", type=float, default=None, help="首尾淡入淡出毫秒（smart 模式默认 0，其余默认 5）")
    ap.add_argument("--no-snap", action="store_true", help="不把切点吸附到过零点")
    ap.add_argument("--loop", type=int, default=1, help="首尾无缝拼 N 遍（默认 1 = 不循环）")
    ap.add_argument("--xfade-ms", type=float, default=10.0, help="--loop 接缝交叉淡化毫秒（默认 10）")
    ap.add_argument("--normalize", type=float, help="峰值归一到这个 dBFS（例如 -1）")
    ap.add_argument("--subtype", default=None, choices=["PCM_16", "PCM_24", "FLOAT"], help="输出位深（smart 默认保持源位深，其余默认 PCM_24）")
    a = ap.parse_args(argv)

    audio = Path(a.audio)
    if not audio.is_file():
        print(f"⛔ 找不到音频: {audio}")
        return 2
    modes = [m for m, v in (("time", a.start is not None or a.end is not None), ("bars", a.bars), ("chord", a.chord),
                            ("section", a.section), ("slices", a.slices), ("smart", a.smart_segments)) if v]
    if len(modes) != 1:
        print("⛔ 定位方式要选且只能选一种：--start/--end、--bars、--chord、--section、--slices、--smart-segments" +
              (f"（这次给了 {', '.join(modes)}）" if modes else ""))
        return 2
    mode = modes[0]
    if a.fade_ms is None:
        a.fade_ms = 0.0 if mode == "smart" else 5.0
    if a.subtype is None:
        if mode == "smart":
            try:
                import soundfile as sf  # noqa: PLC0415

                src_sub = sf.info(str(audio)).subtype
                a.subtype = src_sub if src_sub in ("PCM_16", "PCM_24", "FLOAT") else "PCM_24"
            except Exception:  # noqa: BLE001
                a.subtype = "PCM_24"
        else:
            a.subtype = "PCM_24"
    for name, v, lo in (("--fade-ms", a.fade_ms, 0), ("--xfade-ms", a.xfade_ms, 0), ("--min-gap", a.min_gap, 0.005), ("--max-len", a.max_len, 0.01),
                        ("--search-win", a.search_win, 0), ("--overlap-ms", a.overlap_ms, 0), ("--max-seg-len", a.max_seg_len, 0)):
        if not math.isfinite(v) or v < lo:
            print(f"⛔ {name} 不能小于 {lo}")
            return 2
    if mode == "smart":
        if not math.isfinite(a.target_len) or a.target_len < 1.0:
            print("⛔ --target-len 至少 1.0 秒（不提供躲风控微碎片切分）")
            return 2
        max_seg_len = a.max_seg_len if a.max_seg_len > 0 else round(a.target_len * 1.15, 3)
        if max_seg_len < a.target_len:
            print("⛔ --max-seg-len 不能小于 --target-len")
            return 2
    else:
        max_seg_len = 0.0
    if a.loop < 1 or a.beats_per_bar < 1 or (a.max is not None and a.max < 1) or (a.nth is not None and a.nth < 1):
        print("⛔ --loop、--beats-per-bar、--max、--nth 都要 ≥ 1")
        return 2
    if a.normalize is not None and not -60 <= a.normalize <= 0:
        print("⛔ --normalize 应在 -60 到 0 dBFS 之间")
        return 2

    x, sr = read_audio(audio)
    n, ch = x.shape
    dur = n / sr
    mono = x.mean(axis=1).astype(np.float64)
    notes: list[str] = []
    chords_path = find_chords_json(audio, a.chords) if mode in ("bars", "chord") else (Path(a.chords) if a.chords else None)
    if a.chords and mode in ("bars", "chord") and not chords_path:
        print(f"⛔ 找不到 chords.json: {a.chords}")
        return 2

    if chords_path and chords_path.is_file():
        cin = [i.get("path") for i in (read_json(chords_path, {}) or {}).get("inputs") or [] if isinstance(i, dict)]
        if cin and Path(cin[0]).name != audio.name:
            notes.append(f"chords.json 是对 {Path(cin[0]).name} 做的识别，现在截的是 {audio.name}：同一首歌的分轨时间轴一致才对得上")

    # ---------- 定位 -> 区间列表 [(start_s, end_s, label)]
    regions: list[tuple[float, float, str]] = []
    try:
        if mode == "time":
            s = parse_time(a.start) if a.start is not None else 0.0
            e = parse_time(a.end) if a.end is not None else dur
            regions.append((s, e, "time"))
            locate = f"--start {s:g} --end {e:g}"
        elif mode == "bars":
            b0, b1 = parse_bars(a.bars)
            if a.bpm:
                if not 20 <= a.bpm <= 300:
                    raise ValueError("--bpm 应在 20–300 之间")
                s, e, how = bar_times_from_bpm(a.bpm, parse_time(a.offset), a.beats_per_bar, b0, b1)
            elif chords_path:
                s, e, how = bar_times_from_chords(read_json(chords_path, {}) or {}, b0, b1)
            else:
                raise ValueError("--bars 需要 --bpm（和 --offset），或 chords.json（sp.py chords 的输出，用 --chords 指定）")
            regions.append((s, e, f"bars{b0}-{b1}"))
            locate = f"--bars {b0}-{b1}（{how}）"
        elif mode == "chord":
            if not chords_path:
                raise ValueError("--chord 需要 chords.json：先跑 sp.py chords，或用 --chords 指定")
            head, low = split_bass(a.chord) or ("", None)
            want = norm_chord(head)
            if not want:
                raise ValueError(f"看不懂的和弦名: {a.chord!r}（例如 C、Am、F#m7、Bbmaj7、Gsus4、Bdim、Caug、C9、Bm7b5、C/E、N）")
            cj = read_json(chords_path, {}) or {}
            hits = [sg for sg in cj.get("segments") or [] if norm_chord(sg.get("chord", "")) == want and (low is None or sg.get("bass_pc", sg.get("root_pc")) == low)]
            if not hits:
                found = sorted({sg.get("symbol", sg.get("chord")) for sg in cj.get("segments") or []})
                raise ValueError(f"chords.json 里没有 {a.chord}。有的和弦: {', '.join(found[:40])}" + ("。这份是 --engine own 做的，不认转位；用 sp.py chords --engine both 重做一份" if low is not None and not any("bass_pc" in sg for sg in cj.get("segments") or []) else ""))
            sel = _select(hits, a.nth, a.all, a.max)
            if sel is None:
                raise ValueError(f"{a.chord} 只出现了 {len(hits)} 次，没有第 {a.nth} 个")
            for k, sg in sel:
                regions.append((float(sg["start"]), float(sg["end"]), f"{slugify(a.chord)}_{k:02d}_t{float(sg['start']):07.2f}s"))
            locate = f"--chord {a.chord}（{chords_path}，共出现 {len(hits)} 次，导出 {len(sel)} 个）"
            notes.append("和弦段的起止来自自动识别，只能当提示；截出来先听一遍")
        elif mode == "section":
            if not a.project:
                raise ValueError("--section 需要 --project <项目目录或歌名>")
            from common import resolve_project  # noqa: PLC0415
            from form_audit import load_sections  # noqa: PLC0415

            proj = resolve_project(a.project)
            secs, src, flags = load_sections(proj, None, dur)
            notes += flags
            if not secs:
                raise ValueError(f"{proj / 'project.json'} 里没有可用的 sections（先跑 sp.py transcribe --write-sections 或手填）")
            key = a.section.strip().lower()
            hits = [sc for sc in secs if sc["name"].strip().lower() == key] or [sc for sc in secs if key in sc["name"].lower()]
            if not hits:
                raise ValueError(f"没有叫 {a.section} 的段落。有: {', '.join(sc['name'] for sc in secs)}")
            sel = _select(hits, a.nth, a.all, a.max)
            if sel is None:
                raise ValueError(f"{a.section} 只匹配到 {len(hits)} 段，没有第 {a.nth} 段")
            for k, sc in sel:
                regions.append((sc["start_s"], sc["end_s"], f"{slugify(sc['name'])}_{k:02d}_t{sc['start_s']:07.2f}s"))
            locate = f"--section {a.section}（{src}，匹配 {len(hits)} 段：{', '.join(sc['name'] for sc in hits)}）"
        elif mode == "smart":
            cuts = plan_low_energy_cuts(mono, sr, a.target_len, max_seg_len, a.search_win)
            ov_s = a.overlap_ms / 1000.0
            smart_meta: list[dict[str, Any]] = []
            for idx in range(len(cuts) - 1):
                ns, ne = cuts[idx], cuts[idx + 1]
                ps = max(0.0, ns - (ov_s if idx > 0 else 0.0))
                pe = min(dur, ne + (ov_s if idx < len(cuts) - 2 else 0.0))
                regions.append((ps, pe, f"seg_{idx + 1:03d}_t{ns:07.2f}s"))
                smart_meta.append({"index": idx + 1, "nominal_start_s": round(ns, 6), "nominal_end_s": round(ne, 6),
                                   "overlap_ms": a.overlap_ms})
            locate = f"--smart-segments target={a.target_len:g}s max={max_seg_len:g}s overlap={a.overlap_ms:g}ms（共 {len(regions)} 段）"
        else:
            locate = "--slices onset"
    except CutValidationError as e:
        print(f"⛔ 智能分段校验失败: {e}")
        return 1
    except ValueError as e:
        print(f"⛔ {e}")
        return 2

    many = mode in ("slices", "smart") or len(regions) > 1 or a.all
    try:
        out_dir, single = out_paths(Path(a.out), many)
    except ValueError as e:
        print(f"⛔ {e}")
        return 2
    paths = [single or out_dir / f"{slugify(audio.stem)}_{label}.wav" for *_, label in regions]
    if any(same_file(p, audio) for p in paths):
        print(f"⛔ --out 不能和源文件是同一个文件: {audio}")
        return 2
    held: list[tuple[Path, np.ndarray]] = []  # 切采样的名字要切完才知道：先留着，查过重名再写
    out_dir.mkdir(parents=True, exist_ok=True)

    src_sha = sha256_file(audio)
    snap_r = 0 if (a.no_snap or mode == "smart") else int(round(SNAP_MS * sr / 1000))
    items: list[dict] = []
    created = now_iso()
    ext = single.suffix.lower() if single else ".wav"

    def emit(y: np.ndarray, path: Path, s_samp: int, e_samp: int, ops: list[str], extra: dict | None = None) -> dict:
        gain = None
        if a.normalize is not None:
            y, gain = peak_normalize(y, a.normalize)
            ops.append(f"峰值归一到 {a.normalize:g} dBFS（增益 {gain:+.2f} dB）")
        if float(np.max(np.abs(y))) > 1.0 and a.subtype != "FLOAT":
            notes.append(f"{path.name}: 峰值超过 0 dBFS，写 PCM 会削波；加 --normalize -1 或用 --subtype FLOAT")
        if mode == "slices":
            held.append((path, y.astype(np.float32)))
        else:
            write_wav(path, y.astype(np.float32), sr, a.subtype)
        it = {"file": path.name, "path": str(path.resolve()), "source": str(audio.resolve()), "source_sha256": src_sha,
              "start_s": round(s_samp / sr, 6), "end_s": round(e_samp / sr, 6), "start_sample": int(s_samp), "end_sample": int(e_samp),
              "duration_s": round(y.shape[0] / sr, 6), "sample_rate": sr, "channels": ch, "subtype": a.subtype,
              "peak_dbfs": peak_db(y), "ops": ops, "created": created}
        if extra:
            it.update(extra)
        items.append(it)
        return it

    if mode != "slices":
        for seg_idx, (s, e, label) in enumerate(regions):
            if s >= dur:
                print(f"⛔ 起点 {s:.3f} s 超出文件长度 {dur:.3f} s")
                return 2
            if e <= s:
                print(f"⛔ 区间无效：起点 {s:.3f} s 不在终点 {e:.3f} s 之前")
                return 2
            if e > dur + 1e-6:
                notes.append(f"{label}: 终点 {e:.3f} s 超出文件长度，截到结尾 {dur:.3f} s")
                e = dur
            s_i, e_i = int(round(s * sr)), int(round(e * sr))
            ops = []
            if snap_r:
                s2 = snap_zero(mono, s_i, snap_r)
                if a.loop > 1:
                    e2 = min(n, s2 + (e_i - s_i))   # 循环要保住片段长度（小节拍长），只吸附起点
                    ops.append(f"起点吸附到过零点（{(s2 - s_i) / sr * 1000:+.2f} ms），循环保持片段长度不变，终点跟着平移")
                else:
                    e2 = snap_zero(mono, e_i, snap_r)
                    ops.append(f"切点吸附到过零点（起 {(s2 - s_i) / sr * 1000:+.2f} ms，止 {(e2 - e_i) / sr * 1000:+.2f} ms，范围 ±{SNAP_MS:g} ms）")
                s_i, e_i = s2, e2
            if e_i - s_i < 2:
                print(f"⛔ {label}: 片段太短（{(e_i - s_i) / sr * 1000:.2f} ms）")
                return 2
            extra = {}
            if a.loop > 1:
                y, how = make_loop(x, s_i, e_i, a.loop, int(round(a.xfade_ms * sr / 1000)))
                ops.append(f"循环 {a.loop} 遍：{how}")
                extra["loop"] = {"reps": a.loop, "segment_samples": e_i - s_i, "seam_samples": [(e_i - s_i) * k for k in range(1, a.loop)]}
            else:
                y = x[s_i:e_i].astype(np.float64)
            y = apply_fades(y, sr, a.fade_ms, a.fade_ms)
            if a.fade_ms > 0:
                ops.append(f"首尾半余弦淡入淡出 {a.fade_ms:g} ms")
            path = paths[seg_idx]
            if mode == "smart":
                extra.update(smart_meta[seg_idx])
                extra["timeline_start_s"] = extra["nominal_start_s"]
                extra["timeline_end_s"] = extra["nominal_end_s"]
            emit(y, path, s_i, e_i, ops, extra)
    else:
        if a.loop > 1:
            notes.append("--slices 不做循环，--loop 忽略")
        on = detect_onsets(mono, sr, a.min_gap, a.onset_k)
        if on.size == 0:
            print("⛔ 没检测到起音（文件静音，或者把 --onset-k 调小）")
            return 1
        starts = [refine_onset(mono, sr, float(t)) for t in on]
        if snap_r:
            starts = [snap_zero(mono, s, snap_r, direction=-1) for s in starts]
        starts = sorted(set(starts))
        rows = []
        fin = min(a.fade_ms, SLICE_FADE_IN_MAX_MS)
        k = 0
        for i, s_i in enumerate(starts):
            nxt = starts[i + 1] if i + 1 < len(starts) else n
            e_i = min(nxt, s_i + int(a.max_len * sr), n)
            seg = x[s_i:e_i].astype(np.float64)
            if seg.shape[0] < int(SLICE_MIN_MS * sr / 1000):
                continue
            am = np.abs(seg).max(axis=1)
            pk = float(am.max())
            if pk <= 0:
                continue
            above = np.flatnonzero(am > pk * 10 ** (SLICE_TAIL_DB / 20))
            cut_end = min(seg.shape[0], int(above[-1]) + int(0.01 * sr)) if above.size else seg.shape[0]
            if cut_end < seg.shape[0]:
                e_i = s_i + cut_end
                seg = seg[:cut_end]
            if snap_r and e_i < n:
                e2 = snap_zero(mono, e_i, snap_r)
                if e2 > s_i + 2:
                    e_i = e2
                    seg = x[s_i:e_i].astype(np.float64)
            cls = classify_slice(seg.mean(axis=1), sr)
            y = apply_fades(seg, sr, fin, a.fade_ms)
            k += 1
            tag = {"kick 候选": "kick", "hat 候选": "hat", "snare 候选": "snare"}.get(cls["class"], "other")
            path = out_dir / f"slice_{k:03d}_{tag}_t{s_i / sr:08.3f}s{ext}"
            it = emit(y, path, s_i, e_i, [f"起音切片（淡入 {fin:g} ms，淡出 {a.fade_ms:g} ms，尾部低于峰值 {-SLICE_TAIL_DB:g} dB 剪掉）"],
                      {"class": cls["class"], "class_features": cls})
            rows.append({"index": k, "file": path.name, "start_s": it["start_s"], "end_s": it["end_s"], "duration_s": it["duration_s"],
                         "peak_dbfs": it["peak_dbfs"], "class": cls["class"], "features": cls})
            if a.max and k >= a.max:
                break
        if not rows:
            print("⛔ 起音之间都太短，没有切出采样")
            return 1
        if any(same_file(p, audio) for p, _ in held):
            print(f"⛔ --out 不能和源文件是同一个文件: 切出来的正好也叫 {audio.name}。换一个目录")
            return 2
        for p, y in held:
            write_wav(p, y, sr, a.subtype)
        write_json(out_dir / "slices.json", {
            "tool": TOOL, "created": created, "hint": CLASS_HINT, "source": str(audio.resolve()), "source_sha256": src_sha,
            "sample_rate": sr, "params": {"min_gap": a.min_gap, "max_len": a.max_len, "onset_k": a.onset_k, "fade_ms": a.fade_ms},
            "onsets_detected": int(on.size), "slices": rows,
            "class_rule": "前 150 ms：< 150 Hz 能量占比 ≥ 0.5 = kick 候选；> 5 kHz 占比 ≥ 0.45 且 150 Hz–5 kHz 占比 < 0.15 = hat 候选；"
                          "其余谱平坦度 ≥ 0.05（噪声多）= snare 候选；其余 = 其他",
        })
        locate += f"（检测到 {on.size} 个起音，导出 {len(rows)} 个采样）"

    run = {"tool": TOOL, "version": VERSION, "created": created, "mode": mode, "locate": locate,
           "params": {k2: v for k2, v in vars(a).items() if k2 not in ("audio", "out")},
           "inputs": [{"path": str(audio.resolve()), "sha256": src_sha}] +
                     ([{"path": str(chords_path.resolve()), "sha256": sha256_file(chords_path)}] if chords_path else []),
           "outputs": [it["path"] for it in items] + ([str((out_dir / "slices.json").resolve())] if mode == "slices" else []),
           "notes": notes}
    mpath = update_manifest(out_dir, "cut.json", items, run)

    print(f"源: {audio.name}（{sr} Hz，{ch} 声道，{dur:.3f} s）  定位: {locate}")
    for it in items[:20]:
        extra = f"  {it['class']}" if "class" in it else ""
        print(f"  {it['file']:<44} {it['start_s']:>9.3f}–{it['end_s']:<9.3f} s  {it['duration_s']:.3f} s  峰值 {it['peak_dbfs']} dBFS{extra}")
    if len(items) > 20:
        print(f"  …… 共 {len(items)} 个文件")
    if mode == "slices":
        print(f"  slices.json: {out_dir / 'slices.json'}（{CLASS_HINT}）")
    for t in notes:
        print("  · " + t)
    print(f"manifest: {mpath}")
    return 0


def _select(hits: list, nth: int | None, all_: bool, mx: int | None):
    if all_:
        sel = list(enumerate(hits, 1))
        return sel[:mx] if mx else sel
    k = nth or 1
    if k > len(hits):
        return None
    return [(k, hits[k - 1])]


if __name__ == "__main__":
    sys.exit(main())
