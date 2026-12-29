"""notes.py — 扒带：把分轨变成干净的 MIDI（sp.py notes）。谱子由 score_build.py（sp.py score）接着出。

用法
  sp.py notes <项目|分轨目录|音频> [--stems 目录] [--midi-dir 目录] [--mix 整曲] [--out 目录]
              [--bpm N] [--beats-per-bar N] [--first-downbeat 秒] [--key "A minor"] [--roles lead_vocals,bass,drums]
              [--role 角色] [--engine 轨=来源,…] [--words 时间文件] [--grid auto|16|triplet|swing8|swing16] [--strength 0.6]
              [--no-dettato] [--no-model] [--no-preview] [--json]
  项目      分轨取 05_stems，整曲取 04_takes 里选定的那条，Suno 的 .mid 取 inbox；写进 <项目>/10_transcription
  分轨目录  分轨按文件名认角色（和 ingest 一套规则），.mid 默认也在这个目录找；写进 <目录>_notes
  音频      单条分轨（加 --role，或文件名认得出）；认不出就当整曲：只定拍、认和弦，音符只作粗提示

做什么
  1 网格    beat_this（.venv-notes）定拍和强拍，和 Suno MIDI 的速度图、自相关估计、project.json 的 bpm 对照；没有
            beat_this 就退回 chords.py 的办法。拍子稳就写一个速度，不稳写每小节一个速度的速度图。
  2 来源    每轨把能用的来源都转一遍：Suno 自带 MIDI（先求它对音频的偏移）、基频切音符（PESTO；没有就用 fx_space 的
            YIN）、basic-pitch（.venv-bp）、鼓的起音加频段分类。渲染回声音和原分轨比，吻合度高的那个留下。
            装了 dettato（.venv-post）就多一个来源，别的来源要比它高出 0.3 才换；不想用它加 --no-dettato。
  3 清理    碎片合并、短音、弱音、八度鬼音、越界移八度、单音化、重叠、力度按音频重算；调外长音只标记不删。
  4 量化    score（全吸附，给谱用）和 daw（只吸附一部分，对齐音频 0 秒，给工程用）两份。
  5 核对    渲染 daw 版和原分轨比色度相关（鼓比三个频带的起音曲线）、起音 F 值，低于线的标“只能当提示”；出固定的选择题和试听片段。

输出（<out>）
  beats.json  chords.json  chords.txt  notes.json  notes-report.json  notes-report.md
  raw/<轨>.<来源>.mid|json   clean/<轨>.mid（秒对齐音频，未量化）   score.mid  daw.mid   score/<轨>.mid  daw/<轨>.mid
  listen/*.wav（给用户听的三段；--no-preview 不写）   logs/

退出码  0 完成；1 处理失败；2 参数或输入有误；3 一条轨都转不了，因为缺工具（不自动下载、安装）。
结果是自动转写，只能当草稿。所有阈值都是待确认假设，写在本文件开头的常量里，出处见 references/post/transcription.md。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import chords as ch  # noqa: E402
from audio_to_midi import SMFError, parse_smf  # noqa: E402
from common import AUDIO_EXTS, SUNO_ROOT, now_iso, read_audio, read_json, resolve_project, sha256_file, slugify, utf8_stdio, write_json, write_wav  # noqa: E402
from midi_sketch import MODE_TO_MAJOR, PPQ, SF_OF_MAJOR, _no_overlap, _track, _vlq  # noqa: E402

VERSION = "1.0 (2026-12-22)"
HINT = "只能当提示"
SR22 = 22050

# ------------------------------------------------------------------ 每个角色怎么转
# kind: mono 单声部 / poly 复音 / drums 鼓。program 是 GM 音色号（0 起）；check 是核对渲染时用的音色（要能持续、起音快）。
# range 是记谱和清理用的音域（MIDI）：贝斯、吉他照 r11 第 4.1 节；键盘比它的 21–108 收窄（两头多半是误判）；人声放宽到男女都装得下。
ROLES: dict[str, dict] = {
    "lead_vocals": {"kind": "mono", "label": "主唱", "en": "Lead Vocal", "program": 73, "check": 16, "range": (43, 84), "poly": 1},
    "backing_vocals": {"kind": "poly", "label": "和声", "en": "Backing Vocals", "program": 52, "check": 16, "range": (43, 84), "poly": 4},
    "guitar": {"kind": "poly", "label": "吉他", "en": "Guitar", "program": 25, "check": 25, "range": (40, 88), "poly": 6},
    "keyboard": {"kind": "poly", "label": "键盘", "en": "Keyboard", "program": 4, "check": 0, "range": (28, 103), "poly": 8},
    "synth": {"kind": "poly", "label": "合成器", "en": "Synth", "program": 50, "check": 16, "range": (24, 103), "poly": 8},
    "strings": {"kind": "poly", "label": "弦乐", "en": "Strings", "program": 48, "check": 16, "range": (28, 100), "poly": 6},
    "brass": {"kind": "poly", "label": "铜管", "en": "Brass", "program": 61, "check": 16, "range": (34, 89), "poly": 4},
    "woodwinds": {"kind": "poly", "label": "木管", "en": "Woodwinds", "program": 71, "check": 16, "range": (40, 98), "poly": 3},
    "other": {"kind": "poly", "label": "其他乐器", "en": "Other", "program": 0, "check": 16, "range": (24, 103), "poly": 8},
    "bass": {"kind": "mono", "label": "贝斯", "en": "Bass", "program": 33, "check": 33, "range": (23, 67), "poly": 1},
    "drums": {"kind": "drums", "label": "鼓", "en": "Drums", "program": 0, "check": 0, "range": (0, 127), "poly": 6},
    "percussion": {"kind": "drums", "label": "打击乐", "en": "Percussion", "program": 0, "check": 0, "range": (0, 127), "poly": 6},
}
ORDER = list(ROLES)
SKIP_ROLES = {"fx": "音效轨不转", "instrumental": "伴奏合轨不转，要先拆成单件乐器"}
MIX_ROLE = "mix"
DRUM_NAMES = {35: "底鼓", 36: "底鼓", 37: "鼓边", 38: "军鼓", 39: "拍手", 40: "军鼓", 42: "闭镲", 44: "踩镲", 46: "开镲",
              49: "吊镲", 51: "叮叮镲", 45: "低嗵", 47: "中嗵", 48: "中嗵", 50: "高嗵", 41: "落地嗵", 43: "落地嗵",
              54: "铃鼓", 63: "康加（高）", 64: "康加（低）", 70: "沙锤"}

# ------------------------------------------------------------------ 阈值（待确认假设）
# 起音曲线：对数压缩系数、差分跨几帧（2.5 毫秒一帧）、峰要高出局部中位数多少、窗长（秒）、每个频带按自己的响度归一时的下限（1 = 全用最响的那个频带）
ONSET = {
    "drums": (30.0, 4, 0.20, 0.0213, 0.01),   # 每个频带各自归一，轻的镲不会被底鼓盖掉
    "bass": (20.0, 8, 0.10, 0.0427, 1.0),     # 窗长一倍：窗短了，低音两个泛音的拍频会被当成起音
    "tonal": (20.0, 8, 0.10, 0.0213, 1.0),
}  # 三组在一首实际的歌和合成的短歌上调的
ONSET_GAP_S = 0.03
ONSET_GATE_DB = -35.0            # 起音后 40 毫秒的能量比全轨 99 分位低这么多就不算
OFFSET_RANGE_S = 2.0             # Suno MIDI 对音频的偏移在 ±2 秒里找；实测两首是 0.164、0.2375 秒
BEAT_AGREE_S = 0.04              # 两路拍点差多少以内算一致（r11 第 4.2 节）
STEADY_RESID = 0.05              # 对直线的残差标准差不超过拍长的 5% 才算恒速（MuScriptor 的做法，r11 第 3.6 节）
SMOOTH_BEATS = 8                 # 速度图的平滑窗：前后各 8 拍
MIN_GRID_ONSETS = 40             # 不同起音时刻少于它就不修系统偏移（r11 第 4.3 节）
WEAK_DOWNBEAT = 0.6              # 强拍投票的得票率低于它就提醒拍子可能跟丢了
MIN_CONC = 0.5                   # 集中度低于它就不信
MAX_SYS_OFFSET_S = 0.04
SUBDIVS = (1, 2, 3, 4, 6, 8, 12)
TRIPLET_MARGIN = 0.10            # 三分和四分的集中度差不到这么多 = 判断不了，问用户
SWING_RANGE = (0.56, 0.72)       # 反拍八分的平均位置在这里算摇摆（r11 第 4.4 节）
DAW_STRENGTH = 0.6               # r11 第 4.4 节给 0.5–0.7
FILL_GAP_BEATS = 0.25            # 记谱版：一个音结束到下一个起音的空隙不超过它就补上
ORNAMENT_STEPS = 0.65             # 记谱版：短于这么多格、紧接着滑到三个半音以内的下一个音，当过渡音，不写进谱
MIN_NOTE_S = {"mono": 0.08, "poly": 0.09}
WEAK_NOTE_S = 0.12               # 力度在最低 10% 且短于它的删
MERGE_GAP_S = 0.04               # 同音高两段间隔小于它就合并
REPEAT_ONSET = 0.7               # 起音强度到中位数的多少，才算同音高重新弹了一下（不然当碎片合并）
GHOST = ((12, 19, 24), 0.03, 0.7)  # 泛音鬼音：高几个半音、起音差多少秒以内、力度比
MIN_TRACK_NOTES = 8              # 少于这么多音的轨不出谱（r11 第 4.1 节）
DUP_HIT_S = 0.03
VOICED_CONF = 0.5                # PESTO 作者建议的起点
VOICED_REL_DB = -38.0            # 比全轨 95 分位响度低这么多的帧算没在唱
F0_GAPS = {"lead_vocals": (0.06, 0.04), "bass": (0.20, 0.15)}
# F0_GAPS: 断开多久才算换了一个音；音头往前找起音找多远。低音要攒够两三个周期才读得出音高，实测基频比起音晚 50–130 毫秒。
SEG_PENALTY = 7.0                # 切音符时换音高的代价，约等于一个半音要站稳 70 毫秒
REATTACK_DIP_DB = 4.0
FIT = {"mono": (0.7, 0.45, 0.35), "poly": (0.7, 0.40, 0.25), "drums": (1.0, 0.50, 0.60)}
# FIT: 种类 → (综合分里第一项占多少, 第一项的线, 起音 F 值的线)。第一项：有音高的轨是色度相关，鼓是三个频带起音曲线的相关。
# 鼓不拿起音 F 选来源：自己找的起音和自己比永远是满分。低于任一条线标“只能当提示”。只用一首歌看过分布。
PERC_MAP = {36: 64, 45: 64, 47: 64, 50: 63, 38: 39, 37: 39, 42: 70, 46: 54, 49: 54}  # 打击乐轨分不出是哪件，只按低、中、高记成康加鼓、拍手、沙锤
HAT_UNDER = (-8.0, -3.0)         # 底鼓、军鼓上面还有没有闭镲：高频电平不低于“单独一下闭镲”的中位数多少 dB
ONSET_TOL_S = 0.05
PREVIEW_S = 40.0


class NotesError(ValueError):
    """输入有误。"""


# ================================================================== 小工具
def _r(v, n=3):
    return None if v is None or not math.isfinite(float(v)) else round(float(v), n)


def mono_of(path: Path) -> tuple[np.ndarray, int]:
    x, sr = read_audio(path)
    return np.asarray(x.mean(axis=1), dtype=np.float32), int(sr)


def to22(m: np.ndarray, sr: int) -> np.ndarray:
    from sac_compat import resample

    return m if sr == SR22 else np.asarray(resample(m, sr, SR22), dtype=np.float32)


def median_or(v, default=0.0) -> float:
    return float(np.median(v)) if len(v) else default


def match_sorted(a, b, tol: float) -> list[tuple[int, int]]:
    """两组升序时间一对一配对（贪心，从左到右）。返回下标对。"""
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        d = a[i] - b[j]
        if abs(d) <= tol:
            # 后一个更近就让给后一个
            if j + 1 < len(b) and abs(a[i] - b[j + 1]) < abs(d):
                j += 1
                continue
            out.append((i, j))
            i += 1
            j += 1
        elif d < 0:
            i += 1
        else:
            j += 1
    return out


# ================================================================== 起音
def onset_curve(m: np.ndarray, sr: int, comp: float, lag: int, win_s: float, floor: float) -> tuple[np.ndarray, float]:
    """24 个对数频带的能量，对数压缩后取正向差分的平均。返回 (曲线, 每帧几秒)。"""
    hop = max(1, int(round(0.0025 * sr)))
    n = 1 << int(round(math.log2(win_s * sr)))
    y = np.concatenate([np.zeros(n // 2), m, np.zeros(n)]).astype(np.float32)
    frames = (y.size - n) // hop + 1
    f = np.fft.rfftfreq(n, 1.0 / sr)
    b = np.searchsorted(f, np.geomspace(40.0, min(16000.0, sr * 0.475), 25))
    b = np.minimum(np.maximum.accumulate(np.maximum(b, np.arange(25) + 1)), f.size)
    width = np.maximum(b[1:] - b[:-1], 1)
    w = np.hanning(n).astype(np.float32)
    view = np.lib.stride_tricks.sliding_window_view(y, n)[::hop][:frames]
    E = np.zeros((frames, 24), dtype=np.float32)
    for s in range(0, frames, 4096):
        X = np.abs(np.fft.rfft(view[s:s + 4096] * w, axis=1)) ** 2
        c = np.concatenate([np.zeros((X.shape[0], 1)), np.cumsum(X, axis=1)], axis=1)
        E[s:s + 4096] = np.sqrt((c[:, b[1:]] - c[:, b[:-1]]) / width)
    ref = float(np.percentile(E, 99.5, axis=0).max()) if frames else 0.0
    if ref <= 0:
        return np.zeros(frames), hop / sr
    L = np.log1p(comp * E / np.maximum(np.percentile(E, 99.5, axis=0), ref * floor))
    flux = np.zeros(frames)
    if frames > lag:
        flux[lag:] = np.maximum(0.0, L[lag:] - L[:-lag]).mean(axis=1)
    return flux, hop / sr


def find_onsets(m: np.ndarray, sr: int, sort: str = "tonal") -> tuple[np.ndarray, np.ndarray]:
    """起音时刻（秒）和强度。先在频谱通量上找峰，再在波形上精修到“后 4 毫秒比前 4 毫秒响得最多”的那一点。"""
    from scipy.ndimage import maximum_filter1d, median_filter

    comp, lag, delta, win_s, floor = ONSET[sort]
    if m.size < int(0.05 * sr) or not np.any(m):
        return np.zeros(0), np.zeros(0)
    env, h = onset_curve(m, sr, comp, lag, win_s, floor)
    g = max(1, int(ONSET_GAP_S / h))
    peak = np.flatnonzero((env == maximum_filter1d(env, 2 * g + 1)) & (env > median_filter(env, int(0.4 / h) | 1) + delta))
    keep: list[int] = []
    for i in peak:
        if not keep or i - keep[-1] >= g:
            keep.append(int(i))
    if not keep:
        return np.zeros(0), np.zeros(0)
    pk = np.array(keep)
    y = np.concatenate([[0.0], np.diff(m.astype(np.float64))])
    cs = np.concatenate([[0.0], np.cumsum(y ** 2)])
    w = int(0.004 * sr)
    off = np.arange(-int(0.02 * sr), int(0.02 * sr) + 1, max(1, int(0.0005 * sr)))
    c = np.clip((pk * h * sr).astype(np.int64)[:, None] + off[None], w, max(w, m.size - w))
    a, b = cs[np.minimum(c + w, m.size)] - cs[c], cs[c] - cs[c - w]
    eps = 1e-3 * a.max(axis=1, keepdims=True) + 1e-16
    j = np.log((a + eps) / (b + eps)).argmax(axis=1)
    s = c[np.arange(pk.size), j]
    e = np.concatenate([[0.0], np.cumsum(m.astype(np.float64) ** 2)])
    w2 = int(0.04 * sr)
    ref = np.percentile(e[w2::w2] - e[:-w2:w2], 99) if m.size > 2 * w2 else e[-1]
    ok = (e[np.minimum(s + w2, m.size)] - e[s]) > ref * 10 ** (ONSET_GATE_DB / 10)
    t, k = s[ok] / sr, env[pk][ok]
    o = np.argsort(t)
    return t[o], k[o]


# ================================================================== Suno MIDI 的偏移
def _train(t, w, n: int, dt: float) -> np.ndarray:
    z = np.zeros(n)
    if len(t):
        np.add.at(z, np.clip(np.round(np.asarray(t) / dt).astype(int), 0, n - 1), np.asarray(w, dtype=float))
    r = np.arange(-20, 21)
    return np.convolve(z, np.exp(-0.5 * (r * dt / 0.010) ** 2), mode="same")


def estimate_offset(pairs: list[dict], max_s: float = OFFSET_RANGE_S) -> dict:
    """音频时间 = MIDI 时间 + 偏移。pairs: [{name, audio, audio_w, midi, midi_w, weight}]。

    先把每对起音做成带权重的脉冲列求互相关再加起来（单看鼓会错一个八分，几条轨和拍点一起看就不会），取最高峰；
    再在峰附近 ±20 毫秒里取残差中位数。返回偏移、残差、对上的比例、次高峰。"""
    dt = 0.002
    pairs = [p for p in pairs if len(p["audio"]) >= 4 and len(p["midi"]) >= 4]
    if not pairs:
        return {"offset_s": None, "note": "没有起音够多的轨，求不出偏移"}
    n = int((max(max(np.max(p["audio"]), np.max(p["midi"])) for p in pairs) + 2 * max_s + 1) / dt)
    size = 1 << int(math.ceil(math.log2(2 * n)))
    total = np.zeros(size)
    for p in pairs:
        a, b = _train(p["audio"], p["audio_w"], n, dt), _train(p["midi"], p["midi_w"], n, dt)
        a, b = a - a.mean(), b - b.mean()
        cc = np.fft.irfft(np.fft.rfft(a, size) * np.conj(np.fft.rfft(b, size)), size)
        total += p["weight"] * cc / (math.sqrt(float((a ** 2).sum() * (b ** 2).sum())) or 1.0)
    k = int(max_s / dt)
    lags = np.arange(-k, k + 1)
    v = total[lags]
    i = int(np.argmax(v))
    off = lags[i] * dt
    far = v[np.abs(lags * dt - off) > 0.06]
    main = max(pairs, key=lambda p: p["weight"] * min(len(p["midi"]), 400))
    res = []
    au = np.sort(main["audio"])
    for _ in range(3):
        mi = np.sort(np.asarray(main["midi"]) + off)
        res = [au[x] - mi[y] for x, y in match_sorted(au, mi, 0.02)]
        if len(res) < 4:
            break
        off += float(np.median(res))
    res = np.asarray(res)
    return {"offset_s": round(float(off), 5), "from": main["name"], "matched": round(len(res) / max(len(main["midi"]), 1), 3),
            "residual_mad_ms": _r(np.median(np.abs(res - np.median(res))) * 1000, 2) if len(res) else None,
            "peak": _r(v[i] / sum(p["weight"] for p in pairs)), "second_peak": _r(far.max() / sum(p["weight"] for p in pairs)) if far.size else None,
            "used": [p["name"] for p in pairs]}


# ================================================================== 拍子网格
class Grid:
    """第 0 拍 = 第 1 小节第 1 拍。锚点之间线性，两头按边上的速度外推。"""

    def __init__(self, beats, times):
        self.b = np.asarray(beats, dtype=float)
        self.t = np.asarray(times, dtype=float)
        if self.b.size < 2 or np.any(np.diff(self.t) <= 0) or np.any(np.diff(self.b) <= 0):
            raise NotesError("网格的锚点要至少两个而且递增")

    @staticmethod
    def _map(v, x, y):
        v = np.asarray(v, dtype=float)
        out = np.interp(v, x, y)
        lo, hi = v < x[0], v > x[-1]
        out = np.where(lo, y[0] + (v - x[0]) * (y[1] - y[0]) / (x[1] - x[0]), out)
        return np.where(hi, y[-1] + (v - x[-1]) * (y[-1] - y[-2]) / (x[-1] - x[-2]), out)

    def beat(self, t):
        return self._map(t, self.t, self.b)

    def time(self, b):
        return self._map(b, self.b, self.t)

    def shifted(self, dt: float) -> "Grid":
        return Grid(self.b, self.t + dt)


def regularize(beats) -> tuple[np.ndarray, np.ndarray]:
    """补漏拍、丢多拍（MuScriptor 的规整办法）。返回 (拍序号, 时间)，漏掉的拍只空出序号，不编时间。"""
    b = np.asarray(beats, dtype=float)
    if b.size < 3:
        return np.arange(b.size, dtype=float), b
    period = float(np.median(np.diff(b)))
    idx, t = [0], [float(b[0])]
    for x in b[1:]:
        d = (x - t[-1]) / period
        if d < 0.7:
            continue
        idx.append(idx[-1] + max(1, int(round(d))))
        t.append(float(x))
    return np.asarray(idx, dtype=float), np.asarray(t)


def smooth_times(idx: np.ndarray, t: np.ndarray, at: np.ndarray, half: float = SMOOTH_BEATS) -> np.ndarray:
    """在 at 这些拍上做局部加权直线回归：beat_this 的帧长是 20 毫秒，单拍时间不能直接当速度。"""
    out = np.zeros(at.size)
    for i, c in enumerate(at):
        h = half
        while True:
            w = np.clip(1 - (np.abs(idx - c) / h) ** 3, 0, None) ** 3
            if (w > 0).sum() >= min(5, idx.size) or h > 4 * half + idx.size:
                break
            h *= 1.5
        sw = np.sqrt(w)
        A = np.stack([np.ones_like(idx), idx - c], axis=1) * sw[:, None]
        out[i] = np.linalg.lstsq(A, t * sw, rcond=None)[0][0]
    return out


def concentration(pos, s: int) -> tuple[float, float]:
    """拍位置 pos 在 s 等分网格上的集中度（0–1）和平均偏移（拍）。做法见 r11 第 4.3 节（MuScriptor 的圆周平均）。"""
    if len(pos) == 0:
        return 0.0, 0.0
    m = np.mean(np.exp(2j * np.pi * np.mod(np.asarray(pos) * s, 1.0)))
    return float(abs(m)), float(np.angle(m) / (2 * np.pi * s))


def swing_ratio(pos, unit: float = 1.0) -> dict:
    """反拍（unit 的一半）实际落在哪：0.5 是直的，0.67 是三连音摇摆。只看落在 0.42–0.80 之间的起音。"""
    f = np.mod(np.asarray(pos, dtype=float) / unit, 1.0)
    late = f[(f > 0.42) & (f < 0.80)]
    third = int(((f > 0.27) & (f < 0.40)).sum())
    on = int(((f < 0.08) | (f > 0.92)).sum())
    if late.size < 12:
        return {"ratio": None, "n": int(late.size), "third": third, "on": on}
    m = float(np.median(late))
    core = late[np.abs(late - m) < 0.09]
    return {"ratio": round(float(core.mean()), 3), "n": int(late.size), "spread": round(float(core.std()), 3), "tight": round(core.size / late.size, 2),
            "third": third, "on": on}


def decide_feel(pos, force: str = "auto") -> dict:
    """定记谱用的细分：16 = 直的十六分，triplet = 每拍三等分，swing8 / swing16 = 谱上写直的、加 Swing 字样。"""
    c = {s: round(concentration(pos, s)[0], 3) for s in SUBDIVS}
    s8, s16 = swing_ratio(pos, 1.0), swing_ratio(pos, 0.5)
    out = {"concentration": c, "swing8": s8, "swing16": s16, "n_onsets": int(len(pos)), "ask": None}
    if force != "auto":
        return {**out, "feel": force, "how": "--grid 指定"}
    if len(pos) < 12:
        return {**out, "feel": "16", "how": "起音太少，按直的十六分"}

    def swings(s, sixteenth_ok):
        return s["ratio"] is not None and SWING_RANGE[0] <= s["ratio"] <= SWING_RANGE[1] and s["tight"] >= 0.7 \
            and s["third"] <= 0.15 * s["n"] and sixteenth_ok

    if swings(s8, c[2] < 0.9):
        return {**out, "feel": "swing8", "how": f"反拍八分平均落在 {s8['ratio']}（0.5 是直的，0.67 是三连音摇摆）"}
    if c[3] >= MIN_CONC and c[3] > c[4] + TRIPLET_MARGIN:
        return {**out, "feel": "triplet", "how": f"三等分集中度 {c[3]} 高于四等分 {c[4]}"}
    if swings(s16, c[4] < 0.85):
        return {**out, "feel": "swing16", "how": f"反拍十六分平均落在 {s16['ratio']}"}
    if max(c[3], c[6]) >= MIN_CONC and abs(c[3] - c[4]) <= TRIPLET_MARGIN and c[2] < 0.8:
        out["ask"] = "triplet"
    return {**out, "feel": "16", "how": f"四等分集中度 {c[4]}，三等分 {c[3]}"}


def tempo_from_audio(mix22: np.ndarray, bpm: float | None) -> dict:
    """没有 beat_this 时：chords.py 的恒定速度网格。"""
    g = ch.beat_grid(mix22, bpm)
    return {"beats": list(g["beats"]), "bpm": g["bpm"], "source": g["source"], "ambiguous": g.get("ambiguous")}


def build_grid(raw: dict, suno_beats: np.ndarray | None, perc: np.ndarray, duration: float, bpm: float | None = None,
               bpb: int | None = None, first_downbeat: float | None = None) -> tuple[Grid, dict]:
    """候选网格（beat_this、Suno 速度图、恒速）里挑鼓点最贴的一个；定拍号、第 1 小节、系统偏移。

    raw: {beats, downbeats, source}；suno_beats: 已经加过偏移的 Suno 拍点；perc: 鼓和贝斯的起音（秒）。"""
    notes: list[str] = []
    idx, t = regularize(raw["beats"])
    if idx.size < 2:
        raise NotesError("拍子太少，定不了网格；用 --bpm 指定速度")
    slope, icpt = np.polyfit(idx, t, 1)
    measured = 60.0 / slope
    if bpm:
        f = bpm / measured
        if abs(f - 1) <= 0.03:
            notes.append(f"--bpm {bpm:g} 和量到的 {measured:.2f} 差不到 3%，用量到的网格")
        elif abs(f - 2) <= 0.06:
            idx = idx * 2
            notes.append(f"按 --bpm 翻倍：{measured:.2f} → {2 * measured:.2f}")
        elif abs(f - 0.5) <= 0.015:
            ph = 0
            if raw.get("downbeats"):
                near = [int(idx[np.argmin(np.abs(t - d))]) % 2 for d in raw["downbeats"]]
                ph = int(np.median(near)) if near else 0
            keep = (idx.astype(int) % 2) == ph
            idx, t = (idx[keep] - ph) / 2, t[keep]
            notes.append(f"按 --bpm 减半：{measured:.2f} → {measured / 2:.2f}")
        else:
            p = 60.0 / bpm
            ph = float(np.angle(np.mean(np.exp(2j * np.pi * t / p))) / (2 * np.pi) * p) % p
            idx = np.arange(int((duration - ph) / p) + 1, dtype=float)
            t = ph + idx * p
            notes.append(f"--bpm {bpm:g} 和量到的 {measured:.2f} 对不上，按 {bpm:g} 恒速重画网格，只对了相位")
        slope, icpt = np.polyfit(idx, t, 1)
    n0, n1 = math.floor((0 - icpt) / slope) - 1, math.ceil((duration - icpt) / slope) + 1
    at = np.arange(n0, n1 + 1, dtype=float)
    resid = float(np.std(t - (icpt + slope * idx)))
    cands = {"恒速": icpt + slope * at, raw.get("source", "beat_this"): _filled(idx, t, at)}
    agree = None
    if suno_beats is not None and len(suno_beats) > 8:
        sb = np.asarray(suno_beats)
        near = np.abs(sb[None, :] - t[:, None]).min(axis=1)
        agree = {"within_40ms": round(float((near <= BEAT_AGREE_S).mean()), 3), "median_ms": _r(np.median(near) * 1000, 1)}
        k0 = int(round((sb[0] - icpt) / slope))
        si = np.arange(sb.size, dtype=float) + k0
        if agree["within_40ms"] >= 0.7:
            cands["Suno 速度图"] = _filled(si, sb, at)
        else:
            notes.append(f"Suno MIDI 的拍和音频的拍只有 {agree['within_40ms']:.0%} 对得上，没用它")
    score = {}
    for k, tt in cands.items():
        if np.any(np.diff(tt) <= 0):
            continue
        pos = Grid(at, tt).beat(perc) if perc.size else np.zeros(0)
        score[k] = max(concentration(pos, 4)[0], concentration(pos, 3)[0]) if perc.size >= MIN_GRID_ONSETS else None
    steady = resid <= STEADY_RESID * slope
    best = "恒速" if steady else raw.get("source", "beat_this")
    if all(v is not None for v in score.values()) and score:
        top = max(score, key=lambda k: score[k])
        best = "恒速" if steady and score.get("恒速", 0) >= score[top] - 0.03 else top
    tt = cands[best]
    # 拍号和强拍
    down = np.asarray(raw.get("downbeats") or [], dtype=float)
    g0 = Grid(at, tt)
    di = np.round(g0.beat(down)).astype(int) if down.size else np.zeros(0, dtype=int)
    gaps = np.diff(di)
    gaps = gaps[gaps > 0]
    meter_share = None
    if bpb is None:
        bpb = 4
        if gaps.size >= 4:
            v, c = np.unique(gaps, return_counts=True)
            m = int(v[np.argmax(c)])
            meter_share = round(float(c.max() / gaps.size), 3)
            if m in (2, 3, 4, 5, 6, 7) and meter_share >= 0.6:
                bpb = 4 if m == 2 else m
            if meter_share < 0.9:
                notes.append(f"只有 {meter_share:.0%} 的小节是 {m} 拍，拍号信不太过")
    votes = {str(k): int((di % bpb == k).sum()) for k in range(bpb)} if di.size else {}
    if first_downbeat is not None:
        j = int(np.argmin(np.abs(tt - first_downbeat)))
        d0 = int(at[j])
        notes.append(f"第 1 小节按 --first-downbeat {first_downbeat:g} 秒定")
    elif votes:
        ph = max(votes, key=votes.get)
        ok = [int(a) for a, x in zip(at, tt) if int(a) % bpb == int(ph) and x >= -0.25 * slope]
        d0 = ok[0]
    else:
        d0 = next(int(a) for a, x in zip(at, tt) if x >= -0.25 * slope)
        notes.append("没有强拍信息，第 1 小节先从第一拍算，之后按换和弦的位置再定")
    share = round(votes[str(d0 % bpb)] / max(sum(votes.values()), 1), 3) if votes else None
    if share is not None and share < WEAK_DOWNBEAT:
        notes.append(f"只有 {share:.0%} 的强拍落在同一拍上，拍子多半跟丢了：先听 3-bars，不对就用 --bpm 加 --first-downbeat 重跑")
    # 每小节一个锚点（小节里线性）
    rel = at - d0
    if best == "恒速":
        grid = Grid(rel, tt)
    else:
        a0 = [r for r in range(int(rel[0]), int(rel[-1]) + 1) if r % bpb == 0]
        grid = Grid(a0, np.interp(a0, rel, tt))
    sys_off = {"concentration": None, "shift_ms": 0.0, "applied": False}
    if perc.size >= MIN_GRID_ONSETS:
        pos = grid.beat(perc)
        cs = {s: concentration(pos, s) for s in SUBDIVS if 60.0 / (60.0 / slope) / (2 * s) >= MAX_SYS_OFFSET_S}
        if cs:
            s = max(cs, key=lambda k: cs[k][0])
            sh = cs[s][1] * slope
            sys_off = {"subdivision": s, "concentration": round(cs[s][0], 3), "shift_ms": round(sh * 1000, 1), "applied": False}
            if cs[s][0] >= MIN_CONC and abs(sh) <= MAX_SYS_OFFSET_S:
                grid = grid.shifted(sh)
                sys_off["applied"] = True
    bpm_out = 60.0 / slope
    info = {"bpm": round(bpm_out, 2), "bpm_source": best, "steady": bool(steady), "residual_ms": round(resid * 1000, 1),
            "beats_per_bar": int(bpb), "meter": f"{bpb}/4", "meter_share": meter_share, "downbeat_scores": votes, "downbeat_share": share,
            "grid_scores": {k: _r(v) for k, v in score.items()}, "suno_agreement": agree, "system_offset": sys_off, "notes": notes,
            "ambiguous": bool(bpm_out < 70 or bpm_out > 170)}
    if info["ambiguous"]:
        notes.append(f"{bpm_out:.1f} BPM 可能是半速或倍速；不对就用 --bpm {bpm_out * 2 if bpm_out < 70 else bpm_out / 2:.0f}")
    return grid, info


def _filled(idx, t, at) -> np.ndarray:
    """平滑后的拍点；量到的范围以外按那一头的速度外推。"""
    lo, hi = idx[0], idx[-1]
    core = at[(at >= lo) & (at <= hi)]
    if core.size < 2:
        return np.interp(at, idx, t)
    return Grid(core, smooth_times(idx, t, core)).time(at)


# ================================================================== 和弦（在同一张网格上）
def chords_on_grid(grid: Grid, bpb: int, duration: float, harm: np.ndarray, bass: np.ndarray, min_beats: int = 2) -> dict:
    """用 chords.py 的色度、模板、Viterbi，拍点换成我们的网格。返回的字段和 chords.json 一样。"""
    from analyze_audio import estimate_key
    from sac_compat import chroma as chroma_of

    b0 = math.ceil(float(grid.beat(0.0)) - 0.15)
    b1 = max(b0 + 1, math.floor(float(grid.beat(duration)) + 1e-6))
    bi = np.arange(b0, b1 + 1)
    edges = np.clip(grid.time(bi), 0.0, duration)
    n = bi.size - 1
    treble, energy = np.zeros((n, 12)), np.zeros(n)
    for n_fft, hop, lo, hi, w in ch.TREBLE_BANDS:
        f, e, fps = ch.chroma_frames(harm, SR22, n_fft, hop, (lo, hi))
        treble += w * ch.beat_sync(f, fps, edges)
        energy += ch.beat_sync(e[:, None], fps, edges)[:, 0] * 16.0 / (3.0 * n_fft ** 2)
    bf, be, bfps = ch.chroma_frames(bass, SR22, ch.BASS_NFFT, ch.BASS_HOP, ch.BASS_HZ)
    S, labels = ch.emission_scores(treble, ch.beat_sync(bf, bfps, edges), 10 * np.log10(np.maximum(energy, 1e-20)), ch.BASS_WEIGHT)
    N = S.shape[1] - 1
    path = ch.merge_short(ch.viterbi(S, ch.SWITCH_PENALTY), S, min_beats)
    kc = chroma_of(harm, SR22, n_fft=8192, hop=4096)
    voiced = kc.sum(axis=0) > 0
    key = estimate_key(kc[:, voiced].mean(axis=1)) if voiced.any() and np.std(kc[:, voiced].mean(axis=1)) > 1e-6 else None
    lf = np.log1p(be / (np.percentile(be, 99) + 1e-20) * 100)
    lf = np.concatenate([[0.0], np.maximum(0.0, np.diff(lf))])
    ph, ph_scores = ch.pick_downbeat(path, N, ch.beat_sync(lf[:, None], bfps, edges, reduce="max")[:, 0], bpb)
    Z = S * ch.CONF_TEMP
    P = np.exp(Z - Z.max(axis=1, keepdims=True))
    P /= P.sum(axis=1, keepdims=True)
    segs = []
    for s, e, lab in ch._runs(path):
        segs.append({"b0": int(bi[s]), "b1": int(bi[e]), "start": _r(edges[s]), "end": _r(edges[e]), "beats": int(e - s),
                     "root_pc": None if lab == N else int(labels[lab][0]), "quality": "N" if lab == N else labels[lab][1],
                     "confidence": _r(float(P[np.arange(s, e), lab].mean()))})
    return {"segments": segs, "key_audio": key, "chord_phase": int((bi[0] + ph) % bpb), "chord_phase_scores": {str((bi[0] + int(k)) % bpb): v for k, v in ph_scores.items()},
            "beat_index": bi.tolist(), "edges": edges, "path": path, "labels": labels, "n_state": N}


def parse_key(text: str) -> tuple[int, str]:
    m = re.fullmatch(r"\s*([A-Ga-g])([#b♯♭]?)\s*(major|minor|maj|min|m|大调|小调)?\s*", str(text))
    if not m:
        raise NotesError(f"调写成 “A minor”“Eb major” 这样: {text}")
    pc = ({"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(1).upper()] + {"": 0, "#": 1, "♯": 1, "b": -1, "♭": -1}[m.group(2)]) % 12
    return pc, "minor" if (m.group(3) or "major") in ("minor", "min", "m", "小调") else "major"


def key_votes(audio_key: dict | None, segs: list[dict], hist: np.ndarray, given: str | None) -> dict:
    """调：音频色度、音符时值直方图、和弦三路。两路以上一致就用，否则用音频那一路并写明。"""
    from analyze_audio import estimate_key

    votes = {}
    if audio_key:
        a, m = audio_key["key"].split()
        votes["音频色度"] = (ch.SHARP.index(a), m)
    if hist.sum() > 0 and np.std(hist) > 0:
        a, m = estimate_key(hist)["key"].split()
        votes["音符直方图"] = (ch.SHARP.index(a), m)
    real = [s for s in segs if s["root_pc"] is not None]
    if real:
        best = None
        for pc in range(12):
            for mode, scale in ch.SCALES.items():
                sc = {(pc + x) % 12 for x in scale}
                v = 0.0
                for s in real:
                    tones = {(s["root_pc"] + i) % 12 for i in ch.QUALITIES[s["quality"]][0]}
                    v += s["beats"] * (len(tones & sc) / len(tones) - 1)
                    if s["root_pc"] == pc and (s["quality"] in ("min", "m7")) == (mode == "minor"):
                        v += 0.3 * s["beats"]
                last = real[-1]
                v += 2.0 * (last["root_pc"] == pc and (last["quality"] in ("min", "m7")) == (mode == "minor"))
                if best is None or v > best[0]:
                    best = (v, pc, mode)
        votes["和弦"] = (best[1], best[2])
    if given:
        pick, how = parse_key(given), "--key 指定"
    elif votes:
        vals = list(votes.values())
        top = max(vals, key=vals.count)
        pick, how = (top, f"{vals.count(top)}/{len(vals)} 路一致") if vals.count(top) > 1 else (votes.get("音频色度", vals[0]), "三路不一致，用音频色度那一路")
    else:
        return {"name": None, "tonic": None, "tonic_pc": None, "mode": None, "how": "判断不了", "votes": {}}
    names = ch.spelling(*pick)
    return {"name": f"{names[pick[0]]} {pick[1]}", "tonic": names[pick[0]], "tonic_pc": int(pick[0]), "mode": pick[1], "how": how,
            "votes": {k: f"{ch.spelling(*v)[v[0]]} {v[1]}" for k, v in votes.items()}, "fifths": SF_OF_MAJOR[(pick[0] - MODE_TO_MAJOR[pick[1]]) % 12]}


def finish_chords(c: dict, key: dict, grid: Grid, bpb: int, info: dict, duration: float) -> dict:
    """补上和弦名、级数、小节位置，拼成 chords.json 的样子。"""
    names = ch.spelling(key["tonic_pc"], key["mode"])
    segs = []
    for s in c["segments"]:
        d = {"start": s["start"], "end": s["end"], "beats": s["beats"], "bar": s["b0"] // bpb + 1, "beat_in_bar": s["b0"] % bpb + 1,
             "confidence": s["confidence"]}
        if s["root_pc"] is None:
            d.update(chord="N", root=None, quality="N", roman=None)
        else:
            d.update(chord=ch.chord_name(s["root_pc"], s["quality"], names), root=names[s["root_pc"]], root_pc=s["root_pc"], quality=s["quality"],
                     roman=ch.roman_conventional(s["root_pc"], s["quality"], key["tonic_pc"], key["mode"]) if key["tonic_pc"] is not None else None)
        segs.append(d)
    bi = c["beat_index"]
    lab = [None if p == c["n_state"] else ch.chord_name(*c["labels"][p], names) for p in c["path"]]
    return {"tool": "sp.py notes", "version": VERSION, "created": now_iso(), "hint": ch.HINT, "duration_s": _r(duration), "bpm": info["bpm"],
            "bpm_source": info["bpm_source"], "meter": info["meter"], "beats_per_bar": bpb, "key": key,
            "first_downbeat_index": next((i for i, b in enumerate(bi) if b % bpb == 0), 0), "downbeat_scores": info["downbeat_scores"],
            "beats": [_r(x) for x in c["edges"][:-1]], "beat_chords": lab,
            "bar_starts": [{"bar": b // bpb + 1, "time": _r(max(0.0, float(grid.time(b))))} for b in bi[:-1] if b % bpb == 0],
            "segments": segs, "notes": ["和弦边界在 sp.py notes 的网格上；拍号、强拍也用那张网格"]}


# ================================================================== 音符：来源
def note(on, off, pitch, vel=80, conf=1.0, **kw) -> dict:
    return {"on": float(on), "off": float(off), "pitch": int(pitch), "vel": int(min(127, max(1, round(vel)))), "conf": round(float(conf), 3), **kw}


def suno_notes(smf: dict, offset: float) -> list[dict]:
    drum_only = smf["drum_notes"] >= 0.5 * max(smf["n_notes"], 1)
    return [note(n["s0"] + offset, max(n["s1"], n["s0"] + 0.02) + offset, n["pitch"], n["vel"]) for n in smf["notes"] if (n["ch"] == 9) == drum_only]


def to_mono(notes: list[dict], min_s: float = 0.05) -> list[dict]:
    """任何时刻只留一个音：留力度最高的，同力度留高的。"""
    if not notes:
        return []
    edge = np.unique([x for n in notes for x in (n["on"], n["off"])])
    prio = sorted(range(len(notes)), key=lambda i: (notes[i]["vel"], notes[i]["pitch"]))
    own = np.full(edge.size - 1, -1)
    for i in prio:  # 后画的盖前画的，优先级高的最后画
        a, b = np.searchsorted(edge, (notes[i]["on"], notes[i]["off"]))
        own[a:b] = i
    out, s = [], 0
    for k in range(1, own.size + 1):
        if k == own.size or own[k] != own[s]:
            if own[s] >= 0 and edge[k] - edge[s] >= min_s:
                out.append({**notes[own[s]], "on": float(edge[s]), "off": float(edge[k])})
            s = k
    return out


def frame_db(m: np.ndarray, sr: int, step_s: float, n: int, win_s: float = 0.02) -> np.ndarray:
    cs = np.concatenate([[0.0], np.cumsum(m.astype(np.float64) ** 2)])
    c = (np.arange(n) * step_s * sr).astype(np.int64)
    h = max(1, int(win_s * sr / 2))
    a, b = np.clip(c - h, 0, m.size), np.clip(c + h, 0, m.size)
    return 10 * np.log10(np.maximum((cs[b] - cs[a]) / np.maximum(b - a, 1), 1e-12))


def segment_f0(t: np.ndarray, midi: np.ndarray, conf: np.ndarray, m: np.ndarray, sr: int, lo: int, hi: int, words: list[float] | None = None,
               gaps: tuple[float, float] = (0.06, 0.04)) -> tuple[list[dict], dict]:
    """基频 → 音符（r11 第 3.5 节的步骤；切音高用 Viterbi，颤音不会切碎）。返回 (音符, 事实)。"""
    from scipy.ndimage import median_filter

    if t.size < 5:
        return [], {"frames": int(t.size)}
    step = float(t[1] - t[0])
    lv = frame_db(m, sr, step, t.size)
    ref = float(np.percentile(lv, 95))
    x = np.where(np.isfinite(midi), midi, 0.0)
    voiced = (conf >= VOICED_CONF) & (lv > max(ref + VOICED_REL_DB, -65.0)) & (x > lo - 1.5) & (x < hi + 1.5)
    if voiced.sum() < 5:
        return [], {"voiced": 0}
    z = np.mean(np.exp(2j * np.pi * x[voiced]))
    tune = float(np.angle(z) / (2 * np.pi)) if abs(z) > 0.15 else 0.0
    x = x - tune
    gap = int(round(gaps[0] / step))
    idx = np.flatnonzero(voiced)
    regions = [r for r in np.split(idx, np.flatnonzero(np.diff(idx) > gap) + 1) if r.size]
    ons, k_on = find_onsets(m, sr, "bass" if hi < 72 else "tonal")
    states = np.arange(lo, hi + 1)
    out = []
    for r in regions:
        a, b = int(r[0]), int(r[-1]) + 1
        v = voiced[a:b]
        y = np.interp(np.arange(a, b), r, x[r])
        y = median_filter(y, size=max(1, int(round(0.07 / step)) | 1), mode="nearest")
        S = -np.minimum(np.abs(y[:, None] - states[None]), 2.0) * np.where(v, 1.0, 0.2)[:, None]
        path = ch.viterbi(S, SEG_PENALTY)
        for s, e, lab in ch._runs(path):
            out.append({"a": a + s, "b": a + e, "p": int(states[lab]), "head": s == 0})
    # 同一个音里重新起音，或者新的字开始，就断开
    cut: list[dict] = []
    wd = np.asarray(sorted(words or []))
    for n in out:
        a, b = n["a"], n["b"]
        marks = []
        for o, k in zip(ons, k_on):
            i = int(round(o / step))
            if a + 0.07 / step < i < b - 0.07 / step:
                pre, post = lv[max(a, i - int(0.06 / step)):i + 1].min(), lv[i:i + int(0.08 / step)].max()
                if post - pre >= REATTACK_DIP_DB:
                    marks.append(i)
        for w in wd[(wd > a * step + 0.08) & (wd < b * step - 0.08)] if wd.size else ():
            i0, i1 = int((w - 0.08) / step), int((w + 0.08) / step)
            near = ons[(ons >= w - 0.08) & (ons <= w + 0.08)]
            i = int(round(near[np.argmin(np.abs(near - w))] / step)) if near.size else i0 + int(np.argmin(lv[i0:i1 + 1]))
            if a + 0.05 / step < i < b - 0.05 / step and all(abs(i - q) * step > 0.08 for q in marks):
                marks.append(i)
        pts = [a, *sorted(marks), b]
        cut += [{**n, "a": p, "b": q, "head": n["head"] and p == a} for p, q in zip(pts[:-1], pts[1:])]
    # 太短的并进挨着的（倚音留着，标出来）
    res: list[dict] = []
    for i, n in enumerate(cut):
        d = (n["b"] - n["a"]) * step
        nxt = cut[i + 1] if i + 1 < len(cut) and cut[i + 1]["a"] - n["b"] <= 2 else None
        prv = res[-1] if res and n["a"] - res[-1]["b"] <= 2 else None
        if d < MIN_NOTE_S["mono"]:
            if nxt and abs(nxt["p"] - n["p"]) in (1, 2) and (nxt["b"] - nxt["a"]) * step > 0.15 and prv is None and d >= 0.05:
                res.append({**n, "grace": True})
            elif nxt and (prv is None or abs(nxt["p"] - n["p"]) <= abs(prv["p"] - n["p"])):
                nxt["a"], nxt["head"] = n["a"], n["head"]
            elif prv:
                prv["b"] = n["b"]
            continue
        res.append(dict(n))
    notes = []
    p95 = float(np.percentile(lv[voiced], 95))
    for n in res:
        a, b = n["a"], n["b"]
        q = max(1, (b - a) // 5)
        core = np.arange(a + q, max(a + q + 1, b - q))
        core = core[voiced[core]] if voiced[core].any() else core
        val = float(np.median(x[core]))
        if abs(val - n["p"]) > 0.75:
            n["p"] = int(round(val))
        on = a * step
        near = (ons >= on - (gaps[1] if n["head"] else 0.04)) & (ons <= on + 0.04)  # 有起音就用起音的时刻，比 10 毫秒一帧准
        if near.any():
            on = float(ons[near][np.argmax(k_on[near])])
        vel = 100 + 1.6 * (float(np.median(lv[core])) - p95)
        notes.append(note(on, max(b * step, on + 0.05), min(127, max(0, n["p"])), max(20, min(120, vel)), float(np.median(conf[core])),
                          cents=round(100 * (val - n["p"]), 0), **({"grace": True} if n.get("grace") else {})))
    notes = [n for n in notes if lo <= n["pitch"] <= hi]
    for i in range(1, len(notes)):
        notes[i - 1]["off"] = min(notes[i - 1]["off"], max(notes[i]["on"], notes[i - 1]["on"] + 0.02))
    moved = 0
    if hi < 72:  # 贝斯：一下弹下去只有一个音高，音高变了却没有新的起音，前面那一小截是起音瞬间读错的
        for i in range(len(notes) - 1, 0, -1):
            n, nx = notes[i - 1], notes[i]
            if n["off"] - n["on"] < 0.25 and nx["on"] - n["off"] < 0.03 and nx["off"] - nx["on"] > n["off"] - n["on"] and not (ons.size and np.min(np.abs(ons - nx["on"])) < 0.04):
                nx["on"] = n["on"]
                notes.pop(i - 1)
                moved += 1
        for n in notes:  # 低八度那个音的能量不比它小（差 3 dB 以内）：认高了一个八度
            y = m[int(n["on"] * sr):int(min(n["off"], n["on"] + 0.8) * sr)]
            if y.size < 0.08 * sr:
                continue
            X, f = np.abs(np.fft.rfft(y * np.hanning(y.size), 1 << 17)), np.fft.rfftfreq(1 << 17, 1 / sr)
            amp = lambda q: X[(f > 440 * 2 ** ((q - 69.5) / 12)) & (f < 440 * 2 ** ((q - 68.5) / 12))].max()  # noqa: B023, E731
            while n["pitch"] - 12 >= lo and amp(n["pitch"] - 12) > 0.7 * amp(n["pitch"]):
                n["pitch"] -= 12
                moved += 1
        # 整条轨按时长加权的中位音高：比它高一个半八度以上的，是认成了泛音；又短又轻（比响的音轻 15 dB 以上）还高 10 个半音的，是弦噪或串进来的声音
        med = float(np.median(np.repeat([n["pitch"] for n in notes], [max(1, int((n["off"] - n["on"]) * 20)) for n in notes]))) if notes else 40.0
        notes = [n for n in notes if not (n["off"] - n["on"] < 0.2 and n["vel"] < 76 and n["pitch"] >= med + 10)]
        for n in notes:
            while n["pitch"] - med >= 19:
                n["pitch"] -= 12
                moved += 1
    # 单个短音跳八度：移回来
    for i in range(1, len(notes) - 1):
        p, q, r = notes[i - 1]["pitch"], notes[i]["pitch"], notes[i + 1]["pitch"]
        if notes[i]["off"] - notes[i]["on"] < 0.3 and (min(q - p, q - r) >= 10 or min(p - q, r - q) >= 10):
            notes[i]["pitch"] += -12 if q > p else 12
            moved += 1
        elif min(q - p, q - r) >= 19 or min(p - q, r - q) >= 19:  # 比前后都差一个半八度以上：基频认成了泛音
            while abs(notes[i]["pitch"] - p) > 6:
                notes[i]["pitch"] += -12 if notes[i]["pitch"] > p else 12
            moved += 1
    return notes, {"tuning_cents": round(100 * tune, 1), "voiced_share": round(float(voiced.mean()), 3), "octave_fixed": moved, "word_marks": int(wd.size)}


def yin_f0(m: np.ndarray, sr: int, lo: int, hi: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """没有 PESTO 时的基频：fx_space.track_f0（YIN + 动态规划）。"""
    from fx_space import track_f0

    hz = lambda p: 440.0 * 2 ** ((p - 69) / 12)  # noqa: E731
    t, f, c = track_f0(m, sr, fmin=hz(lo - 1), fmax=hz(hi + 1), hop_ms=10.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        midi = 69 + 12 * np.log2(f / 440.0)
    c = np.where(np.isfinite(midi), np.maximum(c, VOICED_CONF), 0.0)  # track_f0 已经把没把握的帧写成 NaN
    return t, np.where(np.isfinite(midi), midi, 0.0), c


# ================================================================== 鼓
BANDS = {"low": (30, 110), "lowmid": (110, 300), "mid": (300, 2500), "himid": (2500, 6000), "high": (6000, 16000)}


def hit_features(m: np.ndarray, sr: int, times: np.ndarray) -> dict[str, np.ndarray]:
    """每个起音后 60 毫秒、起音前 30 毫秒的频带能量（dB），加高频衰减时间、中低频的音高和有没有音高。"""
    n = times.size
    s = (times * sr).astype(np.int64)
    w1, w0 = int(0.06 * sr), int(0.03 * sr)
    pad = np.concatenate([np.zeros(w0 + 8), m.astype(np.float64), np.zeros(int(0.7 * sr))])
    s = s + w0 + 8
    nf = 1 << int(math.ceil(math.log2(w1)))
    f = np.fft.rfftfreq(nf, 1 / sr)
    fade = np.ones(w1)
    k3 = max(1, w1 // 3)
    fade[-k3:] = np.hanning(2 * k3)[k3:]
    post = np.abs(np.fft.rfft(np.stack([pad[i:i + w1] for i in s]) * fade, nf, axis=1)) ** 2 if n else np.zeros((0, f.size))
    pre = np.abs(np.fft.rfft(np.stack([pad[i - w0 - 4:i - 4] for i in s]) * np.hanning(w0), nf, axis=1)) ** 2 if n else np.zeros((0, f.size))
    out = {}
    for k, (a, b) in BANDS.items():
        z = (f >= a) & (f < min(b, sr / 2))
        out[k] = 10 * np.log10(post[:, z].sum(axis=1) / w1 + 1e-12)
        out[k + "_rise"] = out[k] - 10 * np.log10(pre[:, z].sum(axis=1) / w0 * 2.7 + 1e-12)
    # 高频衰减：高通后每 10 毫秒的能量，从峰掉 20 dB 要多久；下一个起音之前没掉完就记下能看到的长度
    from scipy.signal import butter, sosfilt

    hp = sosfilt(butter(4, min(6000, sr * 0.4), "high", fs=sr, output="sos"), pad)
    cs = np.concatenate([[0.0], np.cumsum(hp ** 2)])
    q = int(0.01 * sr)
    dec, seen = np.zeros(n), np.zeros(n)
    for i in range(n):
        lim = 0.6 if i + 1 >= n else min(0.6, times[i + 1] - times[i] - 0.005)
        k = max(1, int(lim / 0.01))
        e = np.diff(cs[np.minimum(s[i] + q * np.arange(k + 1), hp.size)])
        p = int(np.argmax(e[:3]))
        low = np.flatnonzero(e[p:] < e[p] * 0.01)
        dec[i], seen[i] = ((low[0] if low.size else k - p) * 0.01), k * 0.01
    z = (f >= 60) & (f < 400)
    seg = post[:, z]
    pk = seg.argmax(axis=1) if n else np.zeros(0, int)
    out["tone_hz"] = f[z][pk] if n else np.zeros(0)
    out["tone"] = np.array([seg[i, max(0, p - 2):p + 3].sum() / max(seg[i].sum(), 1e-20) for i, p in enumerate(pk)]) if n else np.zeros(0)
    out["decay_s"], out["seen_s"] = dec, seen
    return out


def classify_hits(m: np.ndarray, sr: int, times: np.ndarray, percussion: bool = False) -> list[dict]:
    """规则分类（r11 第 3.4 节）：一个起音可以同时是底鼓和镲。返回音符，力度按频带电平算。"""
    if times.size == 0:
        return []
    F = hit_features(m, sr, times)
    lin = {k: 10 ** (F[k] / 10) for k in BANDS}
    tot = sum(lin.values())
    ref = {k: float(np.percentile(F[k], 95)) for k in BANDS}
    body = 10 * np.log10(lin["lowmid"] + lin["mid"] + lin["himid"] + 1e-12)
    ref_body = float(np.percentile(body, 95))
    found: list[list[tuple[int, float]]] = []

    def vel(level, top):
        return max(12, min(127, 115 + 2.6 * (level - top)))

    for i, t in enumerate(times):
        fr = {k: lin[k][i] / tot[i] for k in BANDS}
        hits = []
        kick = F["low"][i] > ref["low"] - 14 and F["low_rise"][i] >= 6 and fr["low"] >= 0.3
        # 嗵鼓：能量在 75–320 Hz、几乎没有中高频噪声（军鼓的响弦在 2.5 kHz 以上和鼓身差不到 12 dB，嗵鼓差 25 dB 上下）
        tom = not kick and fr["low"] + fr["lowmid"] >= 0.7 and F["tone"][i] >= 0.3 and 75 <= F["tone_hz"][i] <= 320 \
            and lin["himid"][i] + lin["high"][i] < 0.03 * (lin["low"][i] + lin["lowmid"][i] + lin["mid"][i]) \
            and max(F["lowmid"][i] - ref["lowmid"], F["low"][i] - ref["low"]) > -20
        snare = not tom and body[i] > ref_body - 14 and max(F["mid_rise"][i], F["himid_rise"][i]) >= 6 \
            and (fr["lowmid"] + fr["mid"] + fr["himid"] * 0.5 >= 0.25 if not kick else lin["mid"][i] + lin["himid"][i] > 0.10 * tot[i]) \
            and lin["mid"][i] + lin["lowmid"][i] > 0.25 * lin["high"][i]
        if kick:
            hits.append((36, vel(F["low"][i], ref["low"])))
        if tom:
            hz = F["tone_hz"][i]
            hits.append((45 if hz < 120 else 47 if hz < 170 else 50, vel(F["lowmid"][i], max(ref["lowmid"], ref["low"]))))
        if snare:
            short = F["decay_s"][i] <= 0.03 and F["seen_s"][i] > 0.06
            hits.append((37 if short else 38, vel(body[i], ref_body)))
        hat = F["high"][i] > ref["high"] - 26 and F["high_rise"][i] >= 5
        if hat and not snare and (not hits or lin["high"][i] > 0.004 * tot[i]):
            d = F["decay_s"][i]
            hits.append((49 if d >= 0.45 else 46 if d >= 0.2 else 42, vel(F["high"][i], ref["high"])))
        if not hits:
            k = max(BANDS, key=lambda b: F[b][i] - ref[b])
            p = {"low": 36, "lowmid": 45 if F["tone"][i] > 0.6 else 38, "mid": 38, "himid": 42, "high": 42}[k]
            hits.append((p, vel(F[k][i], ref[k]) * 0.7))
        found.append(hits)
    # 第二遍：和底鼓、军鼓同时响的闭镲。底鼓几乎没有高频，看电平就够；军鼓自己高频就多，还要前后都有闭镲、间隔一样才算
    alone = [i for i, h in enumerate(found) if h and all(p in (42, 46) for p, _ in h)]
    if not percussion and len(alone) >= 8:
        level = float(np.median(F["high"][alone]))
        beat = float(np.median(np.diff(times[alone]))) if len(alone) > 1 else 0.0
        has = np.array([any(p in (42, 46) or (p == 36 and F["high"][i] >= level + HAT_UNDER[0]) for p, _ in h) for i, h in enumerate(found)])
        ht = times[has]
        for i, h in enumerate(found):
            ps = {p for p, _ in h}
            if ps & {42, 46, 49} or F["high_rise"][i] < 5:
                continue
            ok = 36 in ps and not ps & {37, 38} and F["high"][i] >= level + HAT_UNDER[0]
            if not ok and ps & {37, 38} and F["high"][i] >= level + HAT_UNDER[1] and beat > 0:
                near = [np.min(np.abs(ht - (times[i] + s * beat))) if ht.size else 9.0 for s in (-1, 1)]
                ok = max(near) < 0.25 * beat
            if ok:
                crash = 36 in ps and F["decay_s"][i] >= 0.3
                h.append((49 if crash else 42, vel(F["high"][i] if crash else min(F["high"][i], level + 3), ref["high"])))
    if percussion:
        found = [[(PERC_MAP.get(p, p), v) for p, v in h] for h in found]
    return [note(t, t + 0.05, p, v) for t, h in zip(times, found) for p, v in h]


def drum_family(p: int) -> str:
    return "kick" if p in (35, 36) else "snare" if p in (37, 38, 39, 40) else "hat" if p in (42, 44, 46, 54, 69, 70, 82) else "cymbal" if p in (49, 51, 52, 55, 57, 59) else "tom"


def dedupe_hits(notes: list[dict]) -> tuple[list[dict], int]:
    out: list[dict] = []
    last: dict[str, dict] = {}
    for n in sorted(notes, key=lambda x: (x["on"], x["pitch"])):
        k = drum_family(n["pitch"]) + (str(n["pitch"]) if drum_family(n["pitch"]) == "tom" else "")
        p = last.get(k)
        if p is not None and n["on"] - p["on"] < DUP_HIT_S:
            p["vel"] = max(p["vel"], n["vel"])
            continue
        n = dict(n)
        last[k] = n
        out.append(n)
    return out, len(notes) - len(out)


def drum_velocity(notes: list[dict], m: np.ndarray, sr: int) -> list[dict]:
    """力度按音频重算：每类用自己的频带，95 分位对到 115（Suno 的打击乐轨力度全是同一个数）。"""
    if not notes:
        return notes
    F = hit_features(m, sr, np.array([n["on"] for n in notes]))
    band = {"kick": "low", "snare": "mid", "hat": "high", "cymbal": "high", "tom": "lowmid"}
    fam = [drum_family(n["pitch"]) for n in notes]
    out = []
    ref = {k: float(np.percentile([F[band[k]][i] for i, f in enumerate(fam) if f == k], 95)) for k in set(fam)}
    for i, n in enumerate(notes):
        out.append({**n, "vel": int(max(12, min(127, round(115 + 2.6 * (F[band[fam[i]]][i] - ref[fam[i]])))))})
    return out


# ================================================================== 清理
def clean(notes: list[dict], role: str, onsets: np.ndarray | None = None, split: bool = False) -> tuple[list[dict], dict]:
    """量化之前在秒上做。返回 (音符, {规则: 动了几个})。规则和起步值照 r11 第 4.1 节。

    split: 来源自己就分得清同音反复（Suno 的 MIDI），挨着的同音高不合并。"""
    spec = ROLES.get(role, ROLES["other"])
    st: dict[str, int] = {}

    def add(k, n):
        if n:
            st[k] = st.get(k, 0) + int(n)

    ns = [dict(n) for n in sorted(notes, key=lambda x: (x["on"], x["pitch"])) if n["off"] > n["on"]]
    if spec["kind"] == "drums":
        ns, k = dedupe_hits(ns)
        add("同类 30 毫秒内重复", k)
        return ns, st
    lo, hi = spec["range"]
    kept = []
    for n in ns:
        p = n["pitch"]
        q = p
        while q < lo:
            q += 12
        while q > hi:
            q -= 12
        if not lo <= q <= hi:
            add("越界删掉", 1)
            continue
        add("越界移八度", q != p)
        kept.append({**n, "pitch": q})
    ns = kept
    # 碎片合并、同音高重叠
    last: dict[int, dict] = {}
    kept = []
    for n in ns:
        p = last.get(n["pitch"])
        if p is not None and n["on"] - p["off"] < MERGE_GAP_S:
            again = n["on"] - p["on"] > 0.12 and (split or (onsets is not None and onsets.size > 0 and np.min(np.abs(onsets - n["on"])) <= 0.03))
            if not again:  # 音频里没有新的起音：是同一个音被切碎了
                p["off"] = max(p["off"], n["off"])
                p["vel"] = max(p["vel"], n["vel"])
                add("碎片合并", 1)
                continue
            if p["off"] > n["on"]:
                p["off"] = n["on"]
                add("同音高重叠截断", 1)
        last[n["pitch"]] = n
        kept.append(n)
    ns = kept
    k0 = len(ns)
    ns = [n for n in ns if n["off"] - n["on"] >= (0.05 if n.get("grace") else MIN_NOTE_S[spec["kind"]])]
    add("短音删掉", k0 - len(ns))
    if ns:
        v10 = np.percentile([n["vel"] for n in ns], 10)
        k0 = len(ns)
        ns = [n for n in ns if not (n["vel"] < v10 and n["off"] - n["on"] < WEAK_NOTE_S)]
        add("又弱又短删掉", k0 - len(ns))
    if spec["kind"] == "poly":
        steps, tol, ratio = GHOST
        ons = np.array([n["on"] for n in ns])
        drop = set()
        for i, n in enumerate(ns):
            a, b = np.searchsorted(ons, (n["on"] - tol, n["on"] + tol))
            for j in range(a, b):
                if ns[j]["pitch"] + 0 in [n["pitch"] - s for s in steps] and j not in drop and n["vel"] < ratio * ns[j]["vel"]:
                    drop.add(i)
                    break
        add("八度和泛音鬼音", len(drop))
        ns = [n for i, n in enumerate(ns) if i not in drop]
        # 同时太多个音：去掉最弱的
        cap, live, bad = spec["poly"], [], set()
        for i, n in enumerate(ns):
            live = [j for j in live if ns[j]["off"] > n["on"] + 0.02 and j not in bad] + [i]
            while len(live) > cap:
                j = min(live, key=lambda q: (ns[q]["vel"], ns[q]["off"] - ns[q]["on"]))
                live.remove(j)
                bad.add(j)
        add(f"同时超过 {cap} 个音，去最弱的", len(bad))
        ns = [n for i, n in enumerate(ns) if i not in bad]
    else:
        k0 = len(ns)
        ns = to_mono(ns)
        ns = [n for n in ns if n["off"] - n["on"] >= 0.05]
        add("单音化去掉", max(0, k0 - len(ns)))
    return ns, st


def settle_key(notes: list[dict], key: dict, other: list[dict] | None) -> dict:
    """单声部的调外音：唱得偏低偏高、正好落在两个半音中间的，靠到调内那个音上。两种情况才动：Suno 的 MIDI 在同一时刻写的就是那个音；
    或者音不长（0.5 秒以内）而且实际音高离调内音不到 0.7 个半音。剩下的短调外音记成过渡音（记谱版可以不写）。"""
    if key.get("tonic_pc") is None:
        return {}
    sc = {(key["tonic_pc"] + x) % 12 for x in ch.SCALES[key["mode"]]}
    if key["mode"] == "minor":
        sc |= {(key["tonic_pc"] + 11) % 12}
    moved = left = 0
    for n in notes:
        if n["pitch"] % 12 in sc:
            continue
        val = n["pitch"] + n.get("cents", 0) / 100
        near = min((q for q in (n["pitch"] - 1, n["pitch"] + 1) if q % 12 in sc), key=lambda q: abs(q - val), default=None)
        o = max(other or [], key=lambda x: min(x["off"], n["off"]) - max(x["on"], n["on"]), default=None)
        said = o["pitch"] if o and min(o["off"], n["off"]) - max(o["on"], n["on"]) > 0.4 * (n["off"] - n["on"]) else None
        if near is not None and (said == near or (said is None or said != n["pitch"]) and n["off"] - n["on"] < 0.5 and abs(val - near) <= 0.7):
            n["pitch"], n["cents"] = near, round(100 * (val - near), 0)
            moved += 1
        elif said != n["pitch"]:
            n["passing"] = True
            left += 1
    return {"to_key": moved, "passing": left}


def same_pitch(a: list[dict], b: list[dict], step: float = 0.01) -> dict:
    """两个来源在时间上的对照：都有音的时刻里，音高一样的占多少、只差八度的占多少。"""
    if not a or not b:
        return {"both_s": 0.0, "same": None, "same_or_octave": None}
    n = int(max(x["off"] for x in a + b) / step) + 1
    g = np.full((2, n), -1)
    for k, ns in enumerate((a, b)):
        for x in ns:
            g[k, int(x["on"] / step):int(x["off"] / step)] = x["pitch"]
    z = (g[0] >= 0) & (g[1] >= 0)
    d = g[0][z] - g[1][z]
    return {"both_s": round(float(z.sum() * step), 1), "same": round(float((d == 0).mean()), 3) if d.size else None, "same_or_octave": round(float((d % 12 == 0).mean()), 3) if d.size else None}


def flag_out_of_key(notes: list[dict], key: dict, grid: Grid) -> dict:
    """调外长音（超过 1 拍）和同时响的小二度只标记，不删。"""
    if key.get("tonic_pc") is None:
        return {}
    sc = {(key["tonic_pc"] + x) % 12 for x in ch.SCALES[key["mode"]]}
    if key["mode"] == "minor":
        sc |= {(key["tonic_pc"] + 11) % 12, (key["tonic_pc"] + 9) % 12}  # 和声、旋律小调的升六、升七不算调外
    n_out = n_clash = 0
    for i, n in enumerate(notes):
        fl = []
        if n["pitch"] % 12 not in sc and float(grid.beat(n["off"]) - grid.beat(n["on"])) > 1.0:
            fl.append("调外长音")
            n_out += 1
        for o in notes[max(0, i - 8):i]:
            if abs(o["pitch"] - n["pitch"]) == 1 and min(o["off"], n["off"]) - max(o["on"], n["on"]) > 0.25:
                fl.append("小二度撞在一起")
                n_clash += 1
                break
        if fl:
            n["flags"] = fl
    return {"out_of_key_long": n_out, "semitone_clash": n_clash}


# ================================================================== 渲染、核对
def smf_bytes(tracks: list[dict], tempos: list[tuple[int, float]], meta: list[tuple[int, bytes]] | None = None, title: str = "notes") -> bytes:
    """tracks: [{name, program, ch, notes: [{t0, t1, pitch, vel}], lyrics: [(tick, 文本)]}]；tempos: [(tick, 每拍微秒)]。"""
    nm = title.encode("utf-8")
    end = max([n["t1"] for tr in tracks for n in tr["notes"]] + [t for t, _ in tempos] + [t for t, _ in meta or []] + [1])
    ev = [(0, 0, b"\xff\x03" + _vlq(len(nm)) + nm)] + [(int(t), 1, b"\xff\x51\x03" + int(min(16777215, max(1, round(us)))).to_bytes(3, "big")) for t, us in tempos]
    ev += [(int(t), 2, d) for t, d in meta or []]
    out = [_track(ev, end)]
    for tr in tracks:
        nm = tr["name"].encode("utf-8")
        c = tr["ch"]
        ev = [(0, 0, b"\xff\x03" + _vlq(len(nm)) + nm)]
        if c != 9:
            ev.append((0, 1, bytes([0xC0 | c, tr["program"]])))
        for t, txt in tr.get("lyrics") or []:
            b = txt.encode("utf-8")
            ev.append((t, 2.5, b"\xff\x05" + _vlq(len(b)) + b))
        for n in _no_overlap(tr["notes"]):
            t1 = max(n["t1"], n["t0"] + 1)
            ev += [(n["t0"], 3, bytes([0x90 | c, n["pitch"], n["vel"]])), (t1, 2, bytes([0x80 | c, n["pitch"], 64]))]
        out.append(_track(ev, end))
    return b"MThd" + struct.pack(">IHHH", 6, 1, len(out), PPQ) + b"".join(out)


def render(notes: list[dict], role: str, dur: float, sr: int = SR22, program: int | None = None) -> np.ndarray:
    """把秒上的音符渲染成单声道：有 FluidSynth 和音色库用它，没有用 audio_to_midi 的示意音色。"""
    import studio_tools
    from audio_to_midi import render_sketch

    drums = ROLES.get(role, ROLES["other"])["kind"] == "drums"
    prog = program if program is not None else ROLES.get(role, ROLES["other"])["check"]
    k = PPQ * 2.0  # 120 BPM
    tr = {"name": role, "program": prog, "ch": 9 if drums else 0,
          "notes": [{"t0": int(round(max(0.0, n["on"]) * k)), "t1": int(round(max(0.001, n["off"]) * k)), "pitch": n["pitch"], "vel": n["vel"]} for n in notes]}
    data = smf_bytes([tr], [(0, 500000)])
    fs, sf = studio_tools.tool("fluidsynth"), studio_tools.soundfont()
    n = int(dur * sr)
    with tempfile.TemporaryDirectory(prefix="sp-notes-") as td:
        mid, wav = Path(td) / "a.mid", Path(td) / "a.wav"
        mid.write_bytes(data)
        y = None
        if fs and sf:
            try:
                studio_tools.run_external([fs, "-ni", "-q", "-R", "0", "-C", "0", "-g", "0.6", "-r", sr, "-T", "wav", "-O", "s16", "-F", wav, sf, mid], timeout=300)
                y = mono_of(wav)[0]
            except Exception:  # noqa: BLE001
                y = None
        if y is None:
            y = render_sketch(parse_smf(mid), sr)[0].mean(axis=1)
    out = np.zeros(n, dtype=np.float32)
    out[:min(n, y.size)] = y[:n]
    return out


def chroma_match(a22: np.ndarray, b22: np.ndarray, bass: bool = False) -> float:
    """两段声音的色度逐帧相关（−1 到 1）。只有一边有声的帧算 0，所以漏音、多音都会扣分。"""
    band = (55.0, 420.0) if bass else (120.0, 2500.0)
    fa, ea, _ = ch.chroma_frames(a22, SR22, 8192, 2048, band)
    fb, eb, _ = ch.chroma_frames(b22, SR22, 8192, 2048, band)
    n = min(len(fa), len(fb))
    if n == 0:
        return 0.0
    fa, fb, ea, eb = fa[:n], fb[:n], ea[:n], eb[:n]
    aa, bb = ea > np.percentile(ea, 99) * 1e-4, eb > np.percentile(eb, 99) * 1e-4
    aa, bb = aa & (ea > 0), bb & (eb > 0)
    if not (aa | bb).any():
        return 0.0
    x, y = fa - fa.mean(axis=1, keepdims=True), fb - fb.mean(axis=1, keepdims=True)
    c = (x * y).sum(axis=1) / np.maximum(np.linalg.norm(x, axis=1) * np.linalg.norm(y, axis=1), 1e-9)
    return float(np.where(aa & bb, c, 0.0)[aa | bb].mean())


def onset_f(notes_on, audio_on: np.ndarray, strength: np.ndarray, tol: float = ONSET_TOL_S) -> dict:
    """音符起音对音频起音。查全按起音强度加权：漏一个重音比漏一个轻的扣得多。"""
    a = np.unique(np.round(np.asarray(sorted(notes_on)), 3))
    if a.size and audio_on.size:
        a = a[np.concatenate([[True], np.diff(a) > 0.02])]
        pr = match_sorted(a, audio_on, tol)
        p = len(pr) / a.size
        r = float(strength[[j for _, j in pr]].sum() / max(strength.sum(), 1e-12)) if pr else 0.0
    else:
        p = r = 0.0
    return {"f": round(2 * p * r / (p + r), 3) if p + r else 0.0, "precision": round(p, 3), "recall": round(r, 3)}


def band_match(a22: np.ndarray, b22: np.ndarray) -> float:
    """鼓：低、中、高三个频带各算一条起音曲线，逐帧求相关再平均。分错类（底鼓写成镲）会掉分。"""
    def flux(y):
        n, h = 1024, 220
        z = np.concatenate([np.zeros(n // 2, np.float32), y.astype(np.float32), np.zeros(n, np.float32)])
        X = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(z, n)[::h] * np.hanning(n).astype(np.float32), axis=1)) ** 2
        f = np.fft.rfftfreq(n, 1 / SR22)
        out = []
        for lo, hi in ((30, 120), (200, 3000), (5000, 10800)):
            e = X[:, (f >= lo) & (f < hi)].sum(axis=1)
            L = np.log1p(300 * e / (np.percentile(e, 99) + 1e-20))
            d = np.concatenate([[0.0, 0.0], np.maximum(0.0, L[2:] - L[:-2])])
            k = np.hanning(7)
            out.append(np.convolve(d, k / k.sum(), "same"))
        return np.array(out)

    a, b = flux(a22), flux(b22)
    k = min(a.shape[1], b.shape[1])
    r = [np.corrcoef(a[i, :k], b[i, :k])[0, 1] if a[i, :k].std() > 0 and b[i, :k].std() > 0 else 0.0 for i in range(3)]
    return float(np.mean(r))


def fit(notes: list[dict], role: str, stem: dict) -> dict:
    """吻合度：渲染回声音，和原分轨比色度（鼓比频带），再比起音 F 值。stem: {m22, onsets, strength, duration}。"""
    kind = ROLES.get(role, ROLES["other"])["kind"]
    w, _, _ = FIT[kind]
    o = onset_f([n["on"] for n in notes], stem["onsets"], stem["strength"])
    y = render(notes, role, stem["duration"]) if notes else None
    c = None if kind == "drums" else 0.0 if y is None else round(chroma_match(stem["m22"], y, role == "bass"), 3)
    b = None if kind != "drums" else 0.0 if y is None else round(band_match(stem["m22"], y), 3)
    return {"chroma": c, "bands": b, "onset": o, "score": round(w * (b if c is None else c) + (1 - w) * o["f"], 3)}


def hint_only(f: dict, kind: str) -> str | None:
    _, lc, lo = FIT[kind]
    bad = []
    if f["chroma"] is not None and f["chroma"] < lc:
        bad.append(f"色度相关 {f['chroma']} 低于 {lc}")
    if f["bands"] is not None and f["bands"] < lc:
        bad.append(f"频带相关 {f['bands']} 低于 {lc}")
    if f["onset"]["f"] < lo:
        bad.append(f"起音 F {f['onset']['f']} 低于 {lo}")
    return "；".join(bad) or None


# ================================================================== 量化
def warp(pos, feel: str, ratio: float | None, inverse: bool = False):
    """摇摆：把反拍的实际位置映到 0.5（inverse 反过来）。swing8 以拍为单位，swing16 以半拍为单位。"""
    if feel not in ("swing8", "swing16"):
        return np.asarray(pos, dtype=float)
    u = 1.0 if feel == "swing8" else 0.5
    r = ratio or 0.62
    p = np.asarray(pos, dtype=float) / u
    k, f = np.floor(p), np.mod(p, 1.0)
    a, b = (0.5, r) if inverse else (r, 0.5)
    return (k + np.where(f < a, f * b / a, b + (f - a) * (1 - b) / (1 - a))) * u


def quantize(notes: list[dict], grid: Grid, feel: str, ratio: float | None, kind: str, strength: float = DAW_STRENGTH) -> tuple[list[dict], dict]:
    """给每个音加 q0、q1（记谱版，相对第 1 小节的 tick）和 d0、d1（daw 版，拍）。返回 (音符, 事实)。"""
    div = 3 if feel == "triplet" else 4
    step = PPQ // div
    if not notes:
        return [], {"moved_ms_median": None}
    on = grid.beat([n["on"] for n in notes])
    off = grid.beat([n["off"] for n in notes])
    w0, w1 = warp(on, feel, ratio), warp(off, feel, ratio)
    q0 = np.round(w0 * div).astype(np.int64)
    q1 = np.maximum(np.round(w1 * div).astype(np.int64), q0 + 1)
    tgt0, tgt1 = warp(q0 / div, feel, ratio, True), warp(q1 / div, feel, ratio, True)
    out = []
    for i, n in enumerate(notes):
        d0 = on[i] + strength * (tgt0[i] - on[i])
        d1 = off[i] + strength * (tgt1[i] - off[i])
        if kind == "drums":
            d1, q1[i] = d0 + 1.0 / div, q0[i] + 1
        out.append({**n, "q0": int(q0[i]) * step, "q1": int(q1[i]) * step, "d0": float(d0), "d1": float(max(d1, d0 + 0.03))})
    facts = {"moved_ms_median": _r(np.median(np.abs(grid.time(tgt0) - grid.time(on))) * 1000, 1), "score_dropped": 0, "gaps_filled": 0}
    # 记谱版：滑进来的过渡音不写；挤到同一格的单声部留长的；同音高不重叠；小空隙补上
    if kind == "mono":
        for i in range(len(out) - 1):
            n, m = out[i], out[i + 1]
            if off[i] - on[i] < (1.0 if n.get("passing") else ORNAMENT_STEPS) / div and on[i + 1] - off[i] < 0.08 and 0 < abs(n["pitch"] - m["pitch"]) <= 3 and m["off"] - m["on"] > n["off"] - n["on"]:
                n["score_skip"] = True
                m["q0"] = min(m["q0"], n["q0"])
                facts["ornaments"] = facts.get("ornaments", 0) + 1
        best: dict[int, int] = {}
        for i, n in enumerate(out):
            if n.get("score_skip"):
                continue
            j = best.get(n["q0"])
            if j is None:
                best[n["q0"]] = i
                continue
            a, b = (i, j) if (n["off"] - n["on"]) > (out[j]["off"] - out[j]["on"]) else (j, i)
            out[a]["q1"] = max(out[a]["q1"], out[b]["q1"])
            out[b]["score_skip"] = True
            best[n["q0"]] = a
            facts["score_dropped"] += 1
    keep = sorted((n for n in out if not n.get("score_skip")), key=lambda n: (n["q0"], n["pitch"]))
    if kind == "drums":
        seen = set()
        for n in keep:
            if (n["q0"], n["pitch"]) in seen:
                n["score_skip"] = True
                facts["score_dropped"] += 1
            seen.add((n["q0"], n["pitch"]))
        return out, facts
    last: dict[int, dict] = {}
    for n in keep:
        p = last.get(n["pitch"])
        if p is not None and p["q1"] > n["q0"]:
            if p["q0"] == n["q0"]:
                p["q1"] = max(p["q1"], n["q1"])
                n["score_skip"] = True
                facts["score_dropped"] += 1
                continue
            p["q1"] = n["q0"]
        last[n["pitch"]] = n
    keep = [n for n in keep if not n.get("score_skip")]
    starts = np.unique([n["q0"] for n in keep])
    for n in keep:
        j = int(np.searchsorted(starts, n["q1"] if kind == "poly" else n["q0"] + 1))
        if j >= starts.size:
            continue
        nx = int(starts[j])
        if kind == "mono" and n["q1"] > nx:
            n["q1"] = nx
        elif 0 < nx - n["q1"] <= FILL_GAP_BEATS * PPQ:
            n["q1"] = nx
            facts["gaps_filled"] += 1
    return out, facts


# ================================================================== MIDI 输出
def daw_lead(grid: Grid, bpb: int) -> dict:
    """daw 版从音频 0 秒开始：前面垫 k 拍，让某个小节线正好落在它的真实时刻。返回 {beats, anchor_beat, bpm, bar}。"""
    beat = float(grid.time(1) - grid.time(0))
    for bar in range(0, 4):
        t = float(grid.time(bar * bpb))
        k = int(round(t / beat))
        if t > 0 and k >= 1 and 0.6 <= (k * beat) / t <= 1.6:
            return {"beats": k, "anchor_beat": bar * bpb, "bpm": 60.0 * k / t, "time": t}
    raise NotesError("第 1 小节离音频开头太远或在开头之前，垫不出前导拍")


def daw_tick(grid: Grid, lead: dict, beats) -> np.ndarray:
    b = np.asarray(beats, dtype=float)
    t = grid.time(b)
    k = lead["beats"] * PPQ
    return np.maximum(0, np.round(np.where(b >= lead["anchor_beat"], k + (b - lead["anchor_beat"]) * PPQ, t / lead["time"] * k))).astype(np.int64)


def tempo_events(grid: Grid, start_beat: float, tick0: int, end_beat: float, bpb: int, steady: bool) -> list[tuple[int, float]]:
    if steady:
        return [(tick0, float(grid.time(start_beat + 1) - grid.time(start_beat)) * 1e6)]
    out = []
    b = start_beat
    while b < end_beat:
        nb = (math.floor(b / bpb) + 1) * bpb
        us = float(grid.time(nb) - grid.time(b)) / (nb - b) * 1e6
        if not out or abs(us - out[-1][1]) > 1.0:
            out.append((tick0 + int(round((b - start_beat) * PPQ)), us))
        b = nb
    return out


def timesig(n: int, d: int = 4) -> bytes:
    return b"\xff\x58\x04" + bytes([n, int(round(math.log2(d))), 24, 8])


def keysig(key: dict) -> bytes | None:
    return None if key.get("fifths") is None else b"\xff\x59\x02" + struct.pack(">bB", key["fifths"], 1 if key["mode"] == "minor" else 0)


def _marker(text: str) -> bytes:
    b = text.encode("utf-8")
    return b"\xff\x06" + _vlq(len(b)) + b


def write_midis(out: Path, tracks: dict[str, list[dict]], grid: Grid, info: dict, key: dict, sections: list[dict]) -> dict:
    """写 clean、score、daw 三组单轨和两份合并 MIDI。"""
    bpb, steady = info["beats_per_bar"], info["bpm_source"] == "恒速"
    lead = daw_lead(grid, bpb)
    last = max([n["d1"] for v in tracks.values() for n in v] + [n["q1"] / PPQ for v in tracks.values() for n in v] + [bpb])
    first = min([n["q0"] / PPQ for v in tracks.values() for n in v] + [0.0])
    start = math.floor(first / bpb) * bpb  # 有弱起就从前一小节开始
    ks = keysig(key)
    chans = {r: c for r, c in zip([r for r in tracks if ROLES[r]["kind"] != "drums"], [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15])}
    # daw：前导拍
    k = lead["beats"]
    dm = [(0, timesig(k if k < bpb else (k % bpb or bpb)))]
    if k % bpb and k > bpb:
        dm.append(((k % bpb) * PPQ, timesig(bpb)))
    if k % bpb:
        dm.append((k * PPQ, timesig(bpb)))
    dt = [(0, 60e6 / lead["bpm"])] + tempo_events(grid, lead["anchor_beat"], k * PPQ, last + bpb, bpb, steady)
    sm = [(0, timesig(bpb))]
    st = tempo_events(grid, start, 0, last + bpb, bpb, steady)
    if ks:
        dm.append((0, ks))
        sm.append((0, ks))
    for s in sections:
        b = (s["bar"] - 1) * bpb
        dm.append((int(daw_tick(grid, lead, [b])[0]), _marker(s["name"])))
        sm.append((int((b - start) * PPQ), _marker(s["name"])))

    def tr(role, notes):
        return {"name": ROLES[role]["en"], "program": ROLES[role]["program"], "ch": chans.get(role, 9), "notes": notes}

    clean_t, score_t, daw_t = {}, {}, {}
    for role, ns in tracks.items():
        t0, t1 = daw_tick(grid, lead, grid.beat([n["on"] for n in ns])), daw_tick(grid, lead, grid.beat([n["off"] for n in ns]))
        clean_t[role] = tr(role, [{"t0": int(a), "t1": int(max(b, a + 1)), "pitch": n["pitch"], "vel": n["vel"]} for a, b, n in zip(t0, t1, ns)])
        score_t[role] = tr(role, [{"t0": int(n["q0"] - start * PPQ), "t1": int(n["q1"] - start * PPQ), "pitch": n["pitch"], "vel": n["vel"]} for n in ns if not n.get("score_skip")])
        d0, d1 = daw_tick(grid, lead, [n["d0"] for n in ns]), daw_tick(grid, lead, [n["d1"] for n in ns])
        daw_t[role] = tr(role, [{"t0": int(a), "t1": int(max(b, a + 1)), "pitch": n["pitch"], "vel": n["vel"]} for a, b, n in zip(d0, d1, ns)])
    files = []
    for sub, group, tempos, meta in (("clean", clean_t, dt, dm), ("daw", daw_t, dt, dm), ("score", score_t, st, sm)):
        (out / sub).mkdir(parents=True, exist_ok=True)
        for role, t in group.items():
            (out / sub / f"{role}.mid").write_bytes(smf_bytes([t], tempos, meta, title=sub))
            files.append(out / sub / f"{role}.mid")
        if sub != "clean":
            f = out / f"{sub}.mid"
            f.write_bytes(smf_bytes(list(group.values()), tempos, meta, title=sub))
            files.append(f)
    return {"files": files, "daw_lead_in": {"beats": k, "bpm": round(lead["bpm"], 3), "note": f"daw.mid 和 clean 从音频 0 秒开始，前面垫 {k} 拍；第 {lead['anchor_beat'] // bpb + 1} 小节的小节线在 {lead['time']:.3f} 秒"},
            "score_start_bar": start // bpb + 1, "score_start_s": round(float(grid.time(start)), 4), "tempo_events": len(st)}


# ================================================================== 输入
def role_of(p: Path, root: Path) -> str | None:
    from ingest_audio import classify_name

    if re.fullmatch(r"(?:.*[\s_\-(])?(?:other|其他)\)?", p.stem.strip(), re.I):
        return "other"
    r = classify_name(p, root, {})[0]
    if r is None and "_" in p.stem:  # sp.py separate 写的是 <原名>_bass.wav
        r = classify_name(root / (p.stem.rsplit("_", 1)[1] + p.suffix), root, {})[0]
    return r


def beside(p: Path, name: str) -> Path:
    """Where the notes go when nobody says: next to the source, but never into a project's inbox, where the next ingest
    would take the listening clips for stems."""
    box = next((d for d in p.resolve().parents if d.name == "inbox" and (d.parent / "project.json").is_file()), None)
    return box.parent / "10_transcription" / name if box else p.parent / name


ENGINES = ("suno", "pesto", "yin", "basic-pitch", "onset", "dettato")


def parse_engines(text: str | None) -> dict[str, str]:
    out = {}
    for part in (text or "").split(","):
        if not part.strip():
            continue
        r, _, e = (x.strip() for x in part.partition("="))
        if r not in ROLES or e not in ENGINES:
            raise NotesError(f"--engine 写成 轨=来源，如 keyboard=suno（来源可用: {', '.join(ENGINES)}）: {part.strip()}")
        out[r] = e
    return out


def collect(src: str, a) -> dict:
    """认输入，返回 {kind, project, mix, stems, midi, out, bpm_project, sections, words, key}。"""
    p = Path(src)
    got = {"engines": parse_engines(a.engine), "project": None, "mix": None, "stems": {}, "midi": {}, "bpm_project": None, "sections": [], "words": None, "key": None, "notes": []}
    if p.is_file():
        if p.suffix.lower() not in AUDIO_EXTS:
            raise NotesError(f"不认识的音频格式: {p.name}")
        role = a.role or role_of(p, p.parent)
        if role in SKIP_ROLES:
            raise NotesError(f"{p.name}: {SKIP_ROLES[role]}")
        got["out"] = beside(p, f"{p.stem}_notes")
        if role:
            got["stems"][role] = p
        else:
            got["mix"] = p
            got["stems"][MIX_ROLE] = p
            got["notes"].append("没认出是哪件乐器，当整曲处理：音符只作粗提示。先用 sp.py separate 拆开更准")
        mdir = Path(a.midi_dir) if a.midi_dir else None
    else:
        proj = None
        if not p.is_dir() or (p / "project.json").is_file():
            try:
                proj = resolve_project(src)
            except SystemExit as e:
                raise NotesError(str(e)) from e
        if proj:
            spec = read_json(proj / "project.json", {}) or {}
            got.update(project=proj, bpm_project=spec.get("bpm"), sections=spec.get("sections") or [], key=spec.get("key"), out=proj / "10_transcription")
            takes = proj / "04_takes"
            t = takes / str(spec.get("selected_take") or "")
            if spec.get("selected_take") and t.is_file():
                got["mix"] = t
            else:
                w = sorted(f for f in takes.glob("*") if f.suffix.lower() in AUDIO_EXTS) if takes.is_dir() else []
                if len(w) == 1:
                    got["mix"] = w[0]
                elif w and not a.mix:
                    raise NotesError("04_takes 里有多个整曲，project.json 没写 selected_take；用 --mix 指定")
            sdir = Path(a.stems) if a.stems else proj / "05_stems"
            mdir = Path(a.midi_dir) if a.midi_dir else proj / "inbox"
            f = proj / "01_analysis" / "transcript.json"
            got["words"] = f if f.is_file() else None
        else:
            sdir, mdir = Path(a.stems) if a.stems else p, Path(a.midi_dir) if a.midi_dir else p
            got["out"] = beside(p, f"{p.name}_notes")
        if not sdir.is_dir():
            raise NotesError(f"没有分轨目录: {sdir}")
        for f in sorted(sdir.iterdir()):
            if f.suffix.lower() not in AUDIO_EXTS or not f.is_file():
                continue
            r = role_of(f, sdir)
            if r in SKIP_ROLES:
                got["notes"].append(f"{f.name}：{SKIP_ROLES[r]}")
            elif r is None:
                got["notes"].append(f"{f.name}：认不出是哪件乐器，跳过（改名成 bass、guitar 这类再来）")
            elif r in got["stems"]:
                got["notes"].append(f"{f.name}：和 {got['stems'][r].name} 是同一个角色，跳过")
            else:
                got["stems"][r] = f
    if a.mix:
        got["mix"] = Path(a.mix)
        if not got["mix"].is_file():
            raise NotesError(f"找不到整曲: {a.mix}")
    if mdir and not mdir.is_dir():
        raise NotesError(f"没有 MIDI 目录: {mdir}")
    for f in sorted(mdir.glob("*.mid")) if mdir else []:
        r = role_of(f, mdir)
        if r in got["stems"] and r not in got["midi"]:
            got["midi"][r] = f
    if a.words:
        got["words"] = Path(a.words)
        if not got["words"].is_file():
            raise NotesError(f"找不到时间文件: {a.words}")
    if a.roles:
        want = [r.strip() for r in a.roles.split(",") if r.strip()]
        bad = [r for r in want if r not in ROLES]
        if bad:
            raise NotesError(f"不认识的角色 {', '.join(bad)}（可用: {', '.join(ROLES)}）")
        got["stems"] = {r: f for r, f in got["stems"].items() if r in want}
    if not got["stems"]:
        raise NotesError("没有能转的分轨")
    if a.out:
        got["out"] = Path(a.out)
    return got


def beat_checkpoint() -> Path | None:
    """beat_this 权重：studio_tools 的 notes_models 目录（默认 <工作区>/.models-notes），或 torch 缓存里那一份。只找，不下载。"""
    import studio_tools

    d = studio_tools.tool("notes_models") or SUNO_ROOT / ".models-notes"
    for c in (Path(d) / "beat_this-final0.ckpt", Path.home() / ".cache" / "torch" / "hub" / "checkpoints" / "beat_this-final0.ckpt"):
        if c.is_file():
            return c
    return None


def run_worker(py: Path, script: str, job: dict, logs: Path, name: str, timeout: float = 1800) -> dict:
    import studio_tools

    f = logs / f"{name}.job.json"
    write_json(f, job)
    try:
        r = studio_tools.run_restart([py, "-I", Path(_HERE) / script, f], logs / f"{name}.log", timeout=timeout, label=name)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{timeout:.0f} 秒还没跑完，已经停掉（日志 {logs / f'{name}.log'}）") from None
    line = [x for x in (r.stdout or "").strip().splitlines() if x.startswith("{")]
    return json.loads(line[-1]) if line else {}


# ================================================================== 主流程
def transcribe(got: dict, a, say=print) -> dict:
    import studio_tools

    out: Path = got["out"]
    out.mkdir(parents=True, exist_ok=True)
    logs = out / "logs"
    logs.mkdir(exist_ok=True)
    (out / "raw").mkdir(exist_ok=True)
    timing: dict[str, float] = {}
    clock = time.time()

    def lap(name):
        nonlocal clock
        timing[name] = round(time.time() - clock, 1)
        clock = time.time()

    warn: list[str] = list(got["notes"])
    # 音频
    stems: dict[str, dict] = {}

    def load(item):
        r, f = item
        m, sr = mono_of(f)
        on, st = find_onsets(m, sr, "drums" if ROLES.get(r, ROLES["other"])["kind"] == "drums" else "bass" if r == "bass" else "tonal")
        return r, {"path": f, "m": m, "sr": sr, "m22": to22(m, sr), "onsets": on, "strength": st, "duration": m.size / sr}

    with ThreadPoolExecutor(4) as ex:
        stems = dict(ex.map(load, got["stems"].items()))
    order = [r for r in ORDER if r in stems] + [r for r in stems if r not in ORDER]
    silent = [r for r in order if float(np.sqrt(np.mean(stems[r]["m"] ** 2))) < 1e-4]
    for r in silent:
        warn.append(f"{ROLES[r]['label'] if r in ROLES else r}：几乎是静音，跳过")
        order.remove(r)
    if not order:
        raise NotesError("分轨全是静音")
    if got["mix"]:
        mm, msr = mono_of(got["mix"])
        mix22, dur = to22(mm, msr), mm.size / msr
        mix_path = got["mix"]
    else:
        dur = max(stems[r]["duration"] for r in order)
        mix22 = ch._sum([stems[r]["m22"] for r in order])
        mix_path = out / "logs" / "stems-sum.wav"
        write_wav(mix_path, mix22 / max(1.0, float(np.max(np.abs(mix22)))), SR22, "PCM_16")
        warn.append("没给整曲，用分轨之和定拍")
    lap("读音频和找起音")

    npy = None if a.no_model else studio_tools.tool("notes_python")
    bpy = None if a.no_model else studio_tools.tool("bp_python")
    engines: dict[str, str] = {}
    # 拍子
    raw = None
    ck = beat_checkpoint()
    if npy and ck:
        try:
            r = run_worker(npy, "notes_worker.py", {"task": "beats", "audio": str(mix_path), "checkpoint": str(ck), "out": str(out / "raw" / "beats.beat_this.json")}, logs, "beat_this")
            d = read_json(out / "raw" / "beats.beat_this.json", {})
            if len(d.get("beats") or []) >= 8:
                raw = {"beats": d["beats"], "downbeats": d["downbeats"], "source": "beat_this"}
                engines["beat_this"] = f"{r.get('device')}，{r.get('seconds')} 秒"
            else:
                warn.append(f"beat_this 只找到 {len(d.get('beats') or [])} 拍，改用自相关")
        except Exception as e:  # noqa: BLE001
            warn.append(f"beat_this 没跑通，改用自相关: {str(e)[-300:]}")
    elif not a.no_model:
        warn.append("没有 beat_this（.venv-notes 或 .models-notes 不在），用自相关定拍")
    try:
        auto = tempo_from_audio(mix22, None if raw else a.bpm) if dur >= ch.MIN_AUTO_TEMPO_S or a.bpm else {"beats": [], "bpm": None, "source": "太短"}
    except Exception as e:  # noqa: BLE001
        auto = {"beats": [], "bpm": None, "source": f"失败: {e}"}
    if raw is None:
        if len(auto["beats"]) < 4:
            raise NotesError("定不了拍；用 --bpm 指定速度")
        raw = {"beats": auto["beats"], "downbeats": [], "source": "自相关恒速网格"}
    lap("定拍")

    # Suno MIDI 和偏移
    smf: dict[str, dict] = {}
    for r, f in got["midi"].items():
        if r not in order:
            continue
        try:
            smf[r] = parse_smf(f)
            shutil.copyfile(f, out / "raw" / f"{r}.suno.mid")
        except (SMFError, OSError) as e:
            warn.append(f"{f.name} 读不了: {e}")
    offset: dict = {"offset_s": None}
    suno_beats = None
    if smf:
        pairs = []
        for r, s in smf.items():
            by = {}
            for n in s["notes"]:
                by[round(n["s0"], 3)] = max(by.get(round(n["s0"], 3), 0), n["vel"])
            pairs.append({"name": ROLES[r]["label"], "audio": stems[r]["onsets"], "audio_w": stems[r]["strength"], "midi": np.array(sorted(by)),
                          "midi_w": np.array([by[k] / 127 for k in sorted(by)]), "weight": 2.0 if ROLES[r]["kind"] == "drums" else 1.0})
        any_smf = next(iter(smf.values()))
        tick = [t["tick"] for t in any_smf["tempos"]] or [0]
        bps = [t["bpm"] for t in any_smf["tempos"]] or [120.0]
        nb = int(any_smf["end_tick"] / any_smf["ppq"]) + 1
        sec = np.concatenate([[0.0], np.cumsum(np.diff(tick) / any_smf["ppq"] * 60.0 / np.array(bps[:-1]))]) if len(tick) > 1 else np.array([0.0])
        bt = np.arange(nb) * any_smf["ppq"]
        k = np.clip(np.searchsorted(tick, bt, side="right") - 1, 0, None)
        sb = sec[k] + (bt - np.array(tick)[k]) / any_smf["ppq"] * 60.0 / np.array(bps)[k]
        if raw["source"] == "beat_this" and len(tick) > 8:
            pairs.append({"name": "拍点", "audio": np.array(raw["beats"]), "audio_w": np.ones(len(raw["beats"])), "midi": sb, "midi_w": np.ones(sb.size), "weight": 1.0})
        offset = estimate_offset(pairs)
        if offset["offset_s"] is None:
            warn.append("求不出 Suno MIDI 对音频的偏移，这次不用它的 MIDI")
            smf = {}
        elif len(tick) > 8:
            suno_beats = sb + offset["offset_s"]
    lap("Suno MIDI 偏移")

    perc = [stems[r]["onsets"] for r in ("drums", "percussion", "bass") if r in order]
    if not perc or sum(map(len, perc)) < MIN_GRID_ONSETS:
        perc = [stems[r]["onsets"] for r in order if r != "lead_vocals"] or [stems[order[0]]["onsets"]]
    perc_on = np.unique(np.round(np.concatenate(perc), 3))
    grid, info = build_grid(raw, suno_beats, perc_on, dur, a.bpm, a.beats_per_bar, a.first_downbeat)
    bpb = info["beats_per_bar"]
    # 和弦：先算一遍（没有强拍信息时用它定第 1 小节）
    harm = [stems[r]["m22"] for r in order if r not in ("lead_vocals", "backing_vocals", "drums", "percussion", MIX_ROLE)]
    harm22 = ch._sum(harm) if harm else mix22
    bass22 = stems["bass"]["m22"] if "bass" in order else harm22

    def fitlen(y):
        n = int(dur * SR22)
        return y[:n] if y.size >= n else np.pad(y, (0, n - y.size))

    harm22, bass22 = fitlen(harm22), fitlen(bass22)
    cg = chords_on_grid(grid, bpb, dur, harm22, bass22)
    if not info["downbeat_scores"] and a.first_downbeat is None:
        ph = cg["chord_phase"]
        if ph:
            grid = Grid(grid.b - ph, grid.t)
            cg = chords_on_grid(grid, bpb, dur, harm22, bass22)
        info["downbeat_scores"], info["bar_from"] = cg["chord_phase_scores"], "换和弦的位置和低频起音（没有 beat_this）"
        info["chord_phase"] = 0
    else:
        info["bar_from"] = "--first-downbeat" if a.first_downbeat is not None else "beat_this 的强拍投票"
        info["chord_phase"] = cg["chord_phase"]
        if cg["chord_phase"] != 0:
            info["notes"].append(f"换和弦的位置更像是第 {cg['chord_phase'] + 1} 拍起小节，和强拍投票不一致")
    pos = grid.beat(perc_on)
    feel = decide_feel(pos, {"16": "16"}.get(a.grid, a.grid))
    ratio = (feel["swing8"] if feel["feel"] == "swing8" else feel["swing16"])["ratio"] if feel["feel"].startswith("swing") else None
    lap("网格和和弦")

    # 逐字时间：主唱切音符时当断点
    words = []
    if got["words"] and "lead_vocals" in order:
        try:
            from deliver import read_timing
            from transcribe import _transcript_tokens

            words = [t[1] for t in _transcript_tokens(read_timing(got["words"])[0])]
        except Exception as e:  # noqa: BLE001
            warn.append(f"逐字时间读不了，切音符时没用: {e}")

    # 各来源
    cand: dict[str, dict[str, list[dict]]] = {r: {} for r in order}
    facts: dict[str, dict] = {r: {} for r in order}
    for r, s in smf.items():
        ns = suno_notes(s, offset["offset_s"])
        if ROLES[r]["kind"] == "drums":
            ns = drum_velocity(ns, stems[r]["m"], stems[r]["sr"])
        cand[r]["suno"] = ns
    monos = [r for r in order if ROLES.get(r, {}).get("kind") == "mono"]
    if monos and npy:
        try:
            res = run_worker(npy, "notes_worker.py", {"task": "f0", "out_dir": str(out / "raw"), "step_ms": 10, "files": [{"name": f"{r}.pesto", "audio": str(stems[r]["path"])} for r in monos]}, logs, "pesto")
            engines["pesto"] = f"{res.get('seconds')} 秒"
            for r in monos:
                with np.load(out / "raw" / f"{r}.pesto.npz") as h:
                    z = {k: h[k] for k in h.files}
                lo, hi = ROLES[r]["range"]
                cand[r]["pesto"], facts[r]["pesto"] = segment_f0(z["t"], z["midi"], z["conf"], stems[r]["m"], stems[r]["sr"], lo, hi, words if r == "lead_vocals" else None, F0_GAPS[r])
                (out / "raw" / f"{r}.pesto.npz").unlink()
        except Exception as e:  # noqa: BLE001
            warn.append(f"PESTO 没跑通: {str(e)[-300:]}")
    for r in monos:
        if r == "bass" or "pesto" not in cand[r]:  # PESTO 在最低的一个八度读数会偏高，贝斯两种都转
            lo, hi = ROLES[r]["range"]
            t, md, c = yin_f0(stems[r]["m"], stems[r]["sr"], lo, hi)
            cand[r]["yin"], facts[r]["yin"] = segment_f0(t, md, c, stems[r]["m"], stems[r]["sr"], lo, hi, words if r == "lead_vocals" else None, F0_GAPS[r])
    lap("基频切音符")
    polys = [r for r in order if ROLES.get(r, ROLES["other"])["kind"] == "poly"]
    if polys and bpy:
        hz = lambda p: 440.0 * 2 ** ((p - 69) / 12)  # noqa: E731
        jobs = [{"name": r, "audio": str(stems[r]["path"]), "out": str(out / "raw" / f"{r}.basic-pitch.json"), "min_freq": round(hz(ROLES.get(r, ROLES["other"])["range"][0] - 0.5), 2),
                 "max_freq": round(hz(ROLES.get(r, ROLES["other"])["range"][1] + 0.5), 2)} for r in polys]
        groups = [g for g in (jobs[0::2], jobs[1::2]) if g]

        def bp(i_g):
            return run_worker(bpy, "notes_bp_worker.py", {"files": i_g[1]}, logs, f"basic-pitch-{i_g[0]}")

        try:
            with ThreadPoolExecutor(2) as ex:
                res = list(ex.map(bp, enumerate(groups)))
            engines["basic-pitch"] = f"{max(x.get('seconds', 0) for x in res)} 秒"
            for r in polys:
                cand[r]["basic-pitch"] = [note(n[0], n[1], n[2], 20 + 107 * n[3], n[3]) for n in read_json(out / "raw" / f"{r}.basic-pitch.json")["notes"]]
        except Exception as e:  # noqa: BLE001
            warn.append(f"basic-pitch 没跑通: {str(e)[-300:]}")
    elif polys and not a.no_model:
        warn.append("没有 basic-pitch（.venv-bp 不在），复音轨只能用 Suno 自带的 MIDI")
    lap("basic-pitch")
    asked = "dettato" in got["engines"].values()
    if not a.no_model and (asked or not a.no_dettato):
        import notes_dettato as nd

        dpy, weights, why = nd.ready()
        single = [r for r in order if r not in (MIX_ROLE, "percussion")]  # 整曲和打击乐没验证过，不用它
        if dpy and single:
            try:
                files = [{"name": r, "audio": str(stems[r]["path"]), "kind": ROLES[r]["kind"], "out": str(logs / f"{r}.dettato.json")} for r in single]
                for f in files:
                    Path(f["out"]).unlink(missing_ok=True)  # 上次的结果不能当成这次的
                res = run_worker(dpy, "dettato_worker.py", {"weights": str(weights), "files": files}, logs, "dettato")
                done = {}
                for r in single:
                    d = read_json(logs / f"{r}.dettato.json")
                    done[r] = (*nd.polish(d["notes"], r, ROLES[r]["kind"], stems[r], ROLES[r]["range"][0]), d.get("skipped"))
                engines["dettato"] = f"{res.get('device')}，{res.get('seconds')} 秒"
                for r, (ns, log, skipped) in done.items():  # 每条都好了才一起用：有一条出错，就都不用
                    if ns:
                        cand[r]["dettato"] = ns
                    if log or skipped:
                        facts[r]["dettato"] = log or {"没转": skipped}
                if any("dettato" in cand[r] for r in polys):
                    warn[:] = [w for w in warn if not w.startswith("没有 basic-pitch")]
            except Exception as e:  # noqa: BLE001
                warn.append(f"dettato 没跑通，用别的来源: {str(e)[-300:]}")
            lap("dettato")
        elif asked:
            warn.append(f"--engine 点了 dettato，但{why or '这几条轨不用它'}，按分数从别的来源里选")
    for r in order:
        if ROLES.get(r, ROLES["other"])["kind"] == "drums":
            cand[r]["onset"] = classify_hits(stems[r]["m"], stems[r]["sr"], stems[r]["onsets"], r == "percussion")
            if "suno" in cand[r]:
                a_, b_ = sorted(cand[r]["suno"], key=lambda n: n["on"]), sorted(cand[r]["onset"], key=lambda n: n["on"])
                mt = [(i, [n for n in b_ if abs(n["on"] - a_[i]["on"]) < 0.03]) for i in range(len(a_))]
                mt = [(i, q) for i, q in mt if q]
                same = sum(any(drum_family(n["pitch"]) == drum_family(a_[i]["pitch"]) for n in q) for i, q in mt)
                facts[r]["class_agreement"] = {"compared": len(mt), "same_family": round(same / max(len(mt), 1), 3)}
    lap("鼓分类")

    # 清理、核对、挑来源
    jobs2 = []
    for r in order:
        for e, ns in cand[r].items():
            strong = stems[r]["strength"] >= REPEAT_ONSET * median_or(stems[r]["strength"])
            c, st = nd.tidy(ns, r, stems[r]["onsets"]) if e == "dettato" else clean(ns, r, stems[r]["onsets"][strong], e == "suno")
            jobs2.append((r, e, ns, c, st))
    with ThreadPoolExecutor(4) as ex:
        fits = list(ex.map(lambda j: fit(j[3], j[0], stems[j[0]]), jobs2))
    rows: dict[str, dict] = {}
    tracks: dict[str, list[dict]] = {}
    missing = []
    for r in order:
        rs = [(j, f) for j, f in zip(jobs2, fits) if j[0] == r]
        if not rs:
            missing.append(r)
            rows[r] = {"label": ROLES.get(r, ROLES["other"])["label"], "status": "没转", "reason": "没有能用的来源（缺 basic-pitch，也没有 Suno MIDI）"}
            continue
        for (_, e, ns, c, _), _f in rs:
            if e != "suno":
                write_json(out / "raw" / f"{r}.{e}.json", {"role": r, "engine": e, "time": "秒，从音频 0 秒算", "notes": ns})
        want = got["engines"].get(r)
        if want and want not in cand[r]:
            warn.append(f"{ROLES[r]['label']}：没有 {want} 这个来源，按分数选")
        enough = [x for x in rs if len(x[0][3]) >= MIN_TRACK_NOTES] or rs
        (_, e, ns, c, st), f = next((x for x in rs if x[0][1] == want), None) or max(enough, key=lambda x: nd.rank(x[0][1], x[1]["score"]) if "dettato" in cand[r] else x[1]["score"])
        top = f["score"] >= max(x[1]["score"] for x in enough)
        rows[r] = {"label": ROLES.get(r, ROLES["other"])["label"], "status": "ok", "engine": e, "raw_notes": len(ns), "clean_notes": len(c),
                   "removed_share": round(1 - len(c) / max(len(ns), 1), 3), "cleaning": st,
                   "candidates": {j[1]: {"score": q["score"], "chroma": q["chroma"], "bands": q["bands"], "onset_f": q["onset"]["f"], "raw": len(j[2]), "clean": len(j[3])} for j, q in rs}, "picked": "--engine 指定" if e == want else "分数最高" if top else "dettato 优先", "facts": facts[r]}
        if ROLES.get(r, ROLES["other"])["kind"] == "mono" and len(rs) > 1:
            rows[r]["agreement"] = {j[1]: same_pitch(c, j[3]) for j, _ in rs if j[1] != e}
        if len(c) < MIN_TRACK_NOTES:
            rows[r].update(status="太少", reason=f"只有 {len(c)} 个音，不出谱")
            continue
        tracks[r] = c
    if not tracks:
        if missing:
            raise MissingTool("没有一条轨转得了：" + "；".join(f"{rows[r]['label']}（{rows[r]['reason']}）" for r in missing))
        raise NotesError("所有分轨转出来的音都太少")
    if MIX_ROLE in tracks:
        tracks["other"] = tracks.pop(MIX_ROLE)
        rows["other"] = rows.pop(MIX_ROLE)
        stems["other"] = stems[MIX_ROLE]
    lap("清理和挑来源")

    hist = np.zeros(12)
    for r, ns in tracks.items():
        if ROLES[r]["kind"] != "drums":
            for n in ns:
                hist[n["pitch"] % 12] += min(4.0, n["off"] - n["on"])
    key = key_votes(cg["key_audio"], cg["segments"], hist, a.key or got["key"])
    chords = finish_chords(cg, key, grid, bpb, info, dur)
    for r, ns in tracks.items():
        kind = ROLES[r]["kind"]
        if r == "lead_vocals" and rows[r]["engine"] != "suno":
            rows[r]["settled"] = settle_key(ns, key, cand[r].get("suno"))
        if kind != "drums":
            rows[r]["flags"] = flag_out_of_key(ns, key, grid)
        fl, ra = feel["feel"], ratio
        if a.grid == "auto" and r in ("lead_vocals",) and fl == "16":
            own = decide_feel(grid.beat([n["on"] for n in ns]))
            rows[r]["feel_own"] = {"feel": own["feel"], "how": own["how"]}
            if own["feel"] == "triplet" and own["concentration"][3] >= 0.6:
                fl = "triplet"
        rows[r]["feel"] = fl
        tracks[r], qf = quantize(ns, grid, fl, ra, kind, a.strength)
        rows[r]["quantize"] = qf
        rows[r]["grid_concentration"] = round(concentration(grid.beat([n["on"] for n in ns]), 3 if fl == "triplet" else 4)[0], 3)
        if kind == "mono" and r == "bass":
            segs = [s for s in cg["segments"] if s["root_pc"] is not None]
            hit = tot = 0
            for n in tracks[r]:
                b = n["q0"] / PPQ
                if b % bpb == 0:
                    s = next((s for s in segs if s["b0"] <= b < s["b1"]), None)
                    if s:
                        tot += 1
                        hit += (n["pitch"] - s["root_pc"]) % 12 in ch.QUALITIES[s["quality"]][0]
            rows[r]["chord_tone_on_downbeat"] = {"checked": tot, "share": round(hit / tot, 3) if tot else None}
    # 段落
    sections = []
    for s in got["sections"]:
        if isinstance(s, dict) and s.get("start_s") is not None:
            bar = int(round(float(grid.beat(float(s["start_s"]))) / bpb)) + 1
            if not sections or bar > sections[-1]["bar"]:
                sections.append({"name": str(s["name"]), "start_s": s["start_s"], "bar": max(1, bar)})
    tracks = {r: tracks[r] for r in ORDER if r in tracks}
    mid = write_midis(out, tracks, grid, info, key, sections)
    lap("量化和写 MIDI")

    # 核对 daw 和 score 两版
    def check(r):
        ns = tracks[r]
        d = [{**n, "on": float(grid.time(n["d0"])), "off": float(grid.time(n["d1"]))} for n in ns]
        fd = fit(d, r, stems[r])
        back = warp([n["q0"] / PPQ for n in ns], rows[r]["feel"], ratio, True), warp([n["q1"] / PPQ for n in ns], rows[r]["feel"], ratio, True)
        s = [{**n, "on": float(x), "off": float(y)} for n, x, y in zip(ns, grid.time(back[0]), grid.time(back[1])) if not n.get("score_skip")]
        return r, fd, fit(s, r, stems[r])

    with ThreadPoolExecutor(4) as ex:
        for r, fd, fs in ex.map(check, list(tracks)):
            rows[r]["fit"] = {"daw": fd, "score": fs}
            why = hint_only(fd, ROLES[r]["kind"])
            rows[r]["hint_only"] = bool(why)
            if why:
                rows[r]["hint_reason"] = why
    lap("渲染核对")

    beats_n = range(cg["beat_index"][0], cg["beat_index"][-1] + 1)
    xc = {"beat_this": round(60.0 / np.polyfit(*regularize(raw["beats"]), 1)[0], 2) if raw["source"] == "beat_this" else None, "自相关": _r(auto["bpm"], 2),
          "Suno 速度图": round(60.0 / np.polyfit(np.arange(suno_beats.size), suno_beats, 1)[0], 2) if suno_beats is not None and suno_beats.size > 2 else None,
          "project.json": got["bpm_project"]}
    old = next((f for f in ([got["project"] / "01_analysis" / "chords.json"] if got["project"] else []) if f.is_file()), None)
    if old:
        xc["已有 chords.json"] = (read_json(old, {}) or {}).get("bpm")
    diff = [f"{k} 是 {v:g}，网格是 {info['bpm']:g}" for k, v in xc.items() if isinstance(v, (int, float)) and abs(v / info["bpm"] - 1) > 0.02]
    beats = {"tool": "sp.py notes", "version": VERSION, "created": now_iso(), "duration_s": _r(dur), **{k: v for k, v in info.items() if k != "notes"},
             "first_downbeat_index": -beats_n[0], "first_downbeat_s": round(float(grid.time(0)), 4), "beats": [_r(max(0.0, x), 4) for x in grid.time(list(beats_n))],
             "bar_starts": [{"bar": b // bpb + 1, "time": _r(max(0.0, float(grid.time(b))), 4)} for b in beats_n if b % bpb == 0],
             "grid_anchors": {"beats": grid.b.tolist(), "times": [round(float(x), 5) for x in grid.t], "note": "第 0 拍 = 第 1 小节第 1 拍；锚点之间线性"},
             "suno_midi_offset_s": offset.get("offset_s"), "suno_midi_offset": offset, "cross_check_bpm": xc, "cross_check_diff": diff,
             "feel": feel, "swing_ratio": ratio, "notes": info["notes"]}
    write_json(out / "beats.json", beats)
    write_json(out / "chords.json", chords)
    ch.write_txt(chords, out / "chords.txt")
    write_json(out / "notes.json", {"tool": "sp.py notes", "version": VERSION, "created": now_iso(), "ppq": PPQ, "time": "on/off 是秒；q0/q1 是记谱版 tick，0 = 第 1 小节第 1 拍；d0/d1 是 daw 版的拍",
                                    "beats_per_bar": bpb, "bpm": info["bpm"], "feel": {r: rows[r]["feel"] for r in tracks}, "swing_ratio": ratio, "key": key, "sections": sections,
                                    "project": str(got["project"]) if got["project"] else None, "words_file": str(got["words"]) if got["words"] else None,
                                    "tracks": {r: [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in n.items()} for n in ns] for r, ns in tracks.items()}})
    listen = {}
    if not a.no_preview:
        try:
            listen = previews(out, tracks, stems, grid, bpb, chords, got["mix"], mix22, dur)
        except Exception as e:  # noqa: BLE001
            warn.append(f"试听片段没写成: {type(e).__name__}: {e}")
        lap("试听片段")
    asks = questions(tracks, rows, info, feel, key, listen, grid)
    inputs = [{"path": str(f), "role": r, "sha256": sha256_file(f)} for r, f in got["stems"].items()] + [{"path": str(f), "role": f"{r}（Suno MIDI）", "sha256": sha256_file(f)} for r, f in got["midi"].items()]
    if got["mix"]:
        inputs.append({"path": str(got["mix"]), "role": "整曲", "sha256": sha256_file(got["mix"])})
    report = {"tool": "sp.py notes", "version": VERSION, "created": now_iso(), "hint": "自动转写，只能当草稿",
              "params": {k: v for k, v in vars(a).items()}, "inputs": inputs, "engines": engines, "timing_s": timing, "seconds": round(sum(timing.values()), 1),
              "grid": {k: beats[k] for k in ("bpm", "bpm_source", "steady", "residual_ms", "meter", "first_downbeat_s", "downbeat_share", "system_offset", "suno_midi_offset", "suno_agreement", "grid_scores", "cross_check_bpm", "cross_check_diff", "feel", "bar_from")},
              "key": key, "chords": {"segments": len(chords["segments"]), "first": [s["chord"] for s in chords["segments"][:12]]}, "tracks": rows,
              "midi": {k: v for k, v in mid.items() if k != "files"}, "questions": asks, "listen": listen, "warnings": warn + info["notes"] + diff,
              "outputs": sorted(str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file() and "logs" not in p.parts) + ["notes-report.json", "notes-report.md"]}
    write_json(out / "notes-report.json", report)
    (out / "notes-report.md").write_text(report_md(report), encoding="utf-8", newline="\n")
    return report


class MissingTool(RuntimeError):
    """缺工具，一条都转不了。"""


# ================================================================== 给用户听的和问的
def previews(out: Path, tracks: dict, stems: dict, grid: Grid, bpb: int, chords: dict, mix: Path | None, mix22: np.ndarray, dur: float) -> dict:
    """三段试听：左声道原来的声音，右声道转写的。采样率用源文件的。"""
    d = out / "listen"
    d.mkdir(exist_ok=True)
    res = {}
    src, sr = mono_of(mix) if mix else (mix22, SR22)

    def norm(y, peak=0.5):
        p = float(np.max(np.abs(y))) if y.size else 0.0
        return y * (peak / p) if p > 0 else y

    def cut(y, t0, n):
        s = int(t0 * sr)
        z = np.zeros(n)
        z[:max(0, min(n, y.size - s))] = y[s:s + n]
        return z

    span = min(PREVIEW_S, dur)
    n = int(span * sr)

    def window(on):
        on = np.sort(np.asarray(on))
        if not on.size or dur <= span:
            return 0.0
        k = np.searchsorted(on, on + span) - np.arange(on.size)
        return float(max(0.0, min(on[int(np.argmax(k))] - 0.5, dur - span)))

    if "lead_vocals" in tracks:
        ns = tracks["lead_vocals"]
        t0 = window([x["on"] for x in ns])
        part = [{**x, "on": x["on"] - t0, "off": x["off"] - t0} for x in ns if t0 <= x["on"] < t0 + span]
        y = render(part, "lead_vocals", span, sr, program=0)
        f = d / "1-melody.wav"
        write_wav(f, np.stack([norm(cut(stems["lead_vocals"]["m"], t0, n)), norm(y[:n], 0.4)], axis=1).astype(np.float32), sr)
        res["melody"] = {"file": f"listen/{f.name}", "from_s": round(t0, 2), "what": "左耳主唱分轨，右耳转写的旋律（钢琴音色）"}
    segs = [s for s in chords["segments"] if s["chord"] != "N"]
    if segs:
        t0 = window([s["start"] for s in segs])
        blk = [note(max(0.0, s["start"] - t0), s["end"] - t0, 48 + s["root_pc"] % 12 + i, 76) for s in segs if s["end"] > t0 and s["start"] < t0 + span for i in ch.QUALITIES[s["quality"]][0]]
        y = render(blk, "keyboard", span, sr, program=4)
        f = d / "2-chords.wav"
        write_wav(f, np.stack([norm(cut(src, t0, n)), norm(y[:n], 0.4)], axis=1).astype(np.float32), sr)
        res["chords"] = {"file": f"listen/{f.name}", "from_s": round(t0, 2), "what": "左耳整曲，右耳识别出来的和弦（电钢音色）"}
    y = norm(cut(src, 0.0, n), 0.5)
    b = math.ceil(float(grid.beat(0.0)))
    while float(grid.time(b)) < span - 0.1:
        s = int(float(grid.time(b)) * sr)
        k = int(0.03 * sr)
        hz = 1800.0 if b % bpb == 0 else 900.0
        if s >= 0:
            y[s:s + k] += (0.45 if b % bpb == 0 else 0.22) * np.sin(2 * np.pi * hz * np.arange(k) / sr)[:max(0, y.size - s)] * np.exp(-np.arange(k) / (0.006 * sr))[:max(0, y.size - s)]
        b += 1
    f = d / "3-bars.wav"
    write_wav(f, np.clip(y, -1, 1)[:, None].astype(np.float32), sr)
    res["bars"] = {"file": f"listen/{f.name}", "from_s": 0.0, "what": "整曲加节拍器，高音那一下是每小节第 1 拍"}
    return res


def questions(tracks: dict, rows: dict, info: dict, feel: dict, key: dict, listen: dict, grid: Grid) -> list[dict]:
    """固定三道，判断不了三连音时加一道。每道最多三个选项。"""
    q = []

    def add(qid, text, options, rec, why, clip=None):
        q.append({"id": qid, "question": text, "options": options, "recommended": rec, "why": why, "listen": (listen.get(clip) or {}).get("file")})

    if "lead_vocals" in tracks:
        f = rows["lead_vocals"].get("fit", {}).get("daw", {})
        add("melody", "听 1-melody：右耳的旋律和左耳唱的是同一条吗？", ["A 基本一样，个别音不对", "B 大半一样，有几句明显不对", "C 不像"], "A" if not rows["lead_vocals"].get("hint_only") else "B",
            f"色度相关 {f.get('chroma')}，起音 F {(f.get('onset') or {}).get('f')}；这两个数查不出个别错音", "melody")
    add("chords", "听 2-chords：右耳的和弦和左耳合得上吗？", ["A 合得上", "B 有几处听着打架", "C 大部分不对"], "A", f"调判成 {key.get('name')}（{key.get('how')}）；和弦是模板匹配，转位和延伸音认不出来", "chords")
    b = float(grid.time(1) - grid.time(0))
    add("bar1", "听 3-bars：高音的那一下是不是都落在每小节的第 1 拍？", ["A 是", "B 晚了或早了半小节（高音落在第 3 拍）", "C 差一拍"], "A",
        f"依据：{info['bar_from']}，{(info.get('downbeat_share') or 0):.0%} 的强拍支持这个位置。选 B 用 --first-downbeat {float(grid.time(0)) + 2 * b:.3f} 重跑，选 C 用 {float(grid.time(0)) + b:.3f} 或 {float(grid.time(0)) + 3 * b:.3f}", "bars")
    if feel.get("ask") == "triplet":
        c = feel["concentration"]
        add("triplet", "这首的律动更像哪种？", ["A 直的（每拍分成 2 或 4 份）", "B 三连音（每拍分成 3 份）", "C 听不出来"], "A", f"四等分集中度 {c[4]}，三等分 {c[3]}，差不到 {TRIPLET_MARGIN}。选 B 用 --grid triplet 重跑", "bars")
    return q


def report_md(r: dict) -> str:
    g = r["grid"]
    L = [f"# 扒带报告（{r['created']}）", "", f"{r['hint']}。用时 {r['seconds']} 秒。", "", "## 网格", "",
         f"- 速度 {g['bpm']} BPM（{'恒速' if g['steady'] else g['bpm_source']}{'' if g['steady'] else f'，对直线的残差 {g_ms(g)}，写的是速度图'}），拍号 {g['meter']}，第 1 小节在 {g['first_downbeat_s']} 秒（{g['bar_from']}）",
         f"- 各路速度：{'；'.join(f'{k} {v}' for k, v in g['cross_check_bpm'].items() if v)}"]
    o = g["suno_midi_offset"]
    if o.get("offset_s") is not None:
        L.append(f"- Suno MIDI 比音频早 {o['offset_s']:.4f} 秒（用{o['from']}求的，{o['matched']:.0%} 对得上，绝对中位差 {o['residual_mad_ms']} 毫秒）")
    L += [f"- 律动：{g['feel']['feel']}（{g['feel']['how']}）", f"- 调：{r['key'].get('name')}（{r['key'].get('how')}；{'，'.join(f'{k} {v}' for k, v in r['key'].get('votes', {}).items())}）", "",
          "## 每条轨", "", "| 轨 | 来源 | 音符（清理前 → 后） | 色度相关（鼓：频带相关） | 起音 F | 结论 |", "|---|---|---|---|---|---|"]
    for t in r["tracks"].values():
        if "fit" not in t:
            L.append(f"| {t['label']} | {t.get('engine', '—')} | {t.get('raw_notes', '—')} → {t.get('clean_notes', '—')} | — | — | {t['status']}：{t.get('reason', '')} |")
            continue
        f = t["fit"]["daw"]
        did = {**t["facts"].get("dettato", {}), **t["cleaning"]} if t["engine"] == "dettato" else {}  # 改了什么，表里就写什么
        L.append(f"| {t['label']} | {t['engine']} | {t['raw_notes']} → {t['clean_notes']}{'（' + '，'.join(f'{k} {v}' for k, v in did.items()) + '）' if did else ''} | {f['chroma'] if f['chroma'] is not None else f['bands']} | {f['onset']['f']} | {HINT + '（' + t['hint_reason'] + '）' if t['hint_only'] else '可以当草稿'} |")
    L += ["", "来源怎么选的（分数 = 色度相关和起音 F 的加权；鼓只看频带相关，因为起音 F 对自己找的起音没有意义）：", ""]
    if any("dettato" in (t.get("candidates") or {}) for t in r["tracks"].values()):
        import notes_dettato as nd

        L += [f"dettato 先用，别的来源要比它高出 {nd.LEAD} 才换：{nd.WHY}", ""]
    for t in r["tracks"].values():
        if t.get("candidates"):
            L.append(f"- {t['label']}：" + "；".join(f"{k} {v['score']}（" + (f"色度 {v['chroma']}" if v["bands"] is None else f"频带 {v['bands']}") + f"，起音 {v['onset_f']}，{v['clean']} 个音）" for k, v in t["candidates"].items()) + (f"。清理：{'，'.join(f'{k} {v}' for k, v in t['cleaning'].items())}" if t.get("cleaning") else "")
                     + (f"。唱偏的短音靠到调内 {t['settled']['to_key']} 个，另有 {t['settled']['passing']} 个调外短音当过渡音" if t.get("settled") else ""))
    L += ["", "## 要你听的", ""]
    for q in r["questions"]:
        L += [f"**{q['question']}**" + (f"（{q['listen']}）" if q["listen"] else ""), "", *[f"- {x}" for x in q["options"]], "", f"推荐 {q['recommended']}。{q['why']}", ""]
    if r["warnings"]:
        L += ["## 提醒", "", *[f"- {w}" for w in r["warnings"]], ""]
    L += ["谱子是对你自己这首歌的转写；别人的歌转出来的谱，词曲版权在原作者。", ""]
    return "\n".join(L)


def g_ms(g: dict) -> str:
    return f"{g['residual_ms']} 毫秒"


def main(argv=None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py notes", description="扒带：分轨转成干净的 MIDI（自动转写，只能当草稿）", epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="项目名或目录、分轨目录、单个音频")
    ap.add_argument("--stems", help="分轨目录（项目默认 05_stems）")
    ap.add_argument("--midi-dir", help="Suno 分轨自带的 .mid 在哪（项目默认 inbox）")
    ap.add_argument("--mix", help="整曲（定拍用；项目默认选定的 take）")
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--bpm", type=float, help="速度；和量到的差不到 3%% 时仍用量到的，差一倍时翻倍或减半")
    ap.add_argument("--beats-per-bar", type=int, help="每小节几拍（四分音符为一拍）")
    ap.add_argument("--first-downbeat", type=float, help="第 1 小节第 1 拍在第几秒")
    ap.add_argument("--key", help='调，如 "A minor"；不给就三路投票')
    ap.add_argument("--roles", help="只转这几条，逗号分隔")
    ap.add_argument("--role", choices=list(ROLES), help="输入是单条音频时，它是哪件乐器")
    ap.add_argument("--engine", help="指定某条轨用哪个来源，如 keyboard=suno,drums=onset；默认挑分数最高的")
    ap.add_argument("--words", help="逐字时间：转写的 transcript.json，或 Suno 对齐结果；主唱换字的地方会断开")
    ap.add_argument("--grid", choices=["auto", "16", "triplet", "swing8", "swing16"], default="auto", help="记谱的细分，默认自动判断")
    ap.add_argument("--strength", type=float, default=DAW_STRENGTH, help=f"daw 版吸附多少，0–1（默认 {DAW_STRENGTH}）")
    ap.add_argument("--no-dettato", action="store_true", help="不用 dettato 这个来源（装了就默认参加评选）")
    ap.add_argument("--no-model", action="store_true", help="不用独立环境里的模型（beat_this、PESTO、basic-pitch、dettato）")
    ap.add_argument("--no-preview", action="store_true", help="不写试听片段")
    ap.add_argument("--json", action="store_true", help="只打印 JSON 报告")
    a = ap.parse_args(argv)
    bad = None
    if a.bpm is not None and not 20 <= a.bpm <= 300:
        bad = "--bpm 要在 20 到 300 之间"
    if a.beats_per_bar is not None and not 2 <= a.beats_per_bar <= 12:
        bad = "--beats-per-bar 要在 2 到 12 之间"
    if not 0 <= a.strength <= 1:
        bad = "--strength 要在 0 到 1 之间"
    if bad:
        print(f"⛔ {bad}")
        return 2
    say = (lambda *_: None) if a.json else print
    try:
        got = collect(a.source, a)
        if a.key:
            parse_key(a.key)
        say(f"分轨 {len(got['stems'])} 条，Suno MIDI {len(got['midi'])} 个，输出 {got['out']}")
        r = transcribe(got, a, say)
    except MissingTool as e:
        print(f"⛔ {e}\n装法见 references/local-studio.md（要先经用户同意）。")
        return 3
    except NotesError as e:
        print(f"⛔ {e}")
        return 2
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))
        return 0
    print("\n".join(report_md(r).splitlines()[4:]))
    print(f"输出: {got['out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
