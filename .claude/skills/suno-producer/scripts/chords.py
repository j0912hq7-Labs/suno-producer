"""和弦识别（sp.py chords）：整曲的和弦进行和时间轴。结果是自动识别，只能当提示。

用法:
  sp.py chords <音频> [--stems <分离输出目录>] [--bpm N] [--out <目录>] [--harmony-plan <输出 yaml>]
                [--min-beats 2] [--engine both|lv|own]

做法（只用 numpy / scipy / sac_compat，不用 librosa 等被拦截的库，铁律 15）:
  节拍    form_audit.tempo_block（sac_compat 的起音包络 + 自相关，恒定速度网格）；--bpm 强制速度，只对相位。
          小节线（强拍）按“和弦多在第 1 拍换”+ 低频起音推断，只能当提示。
  色度    按拍取色度（拍同步）：高音区 120–2500 Hz 的对数压缩色度认和弦音，低音区 30–220 Hz 的色度认根音。
          有 --stems 时高音区用 bass+piano+guitar+keyboard+synth+strings+brass+woodwinds+other 的和（不含人声、鼓、
          打击乐、fx），根音用 bass 轨，比直接用混音准。
  模板    12 个根音 × maj、min、7、maj7、m7、sus2、sus4、dim、aug（含泛音衰减的模板），外加 N（无和弦 / 静音）。
          得分 = 高音色度与模板的余弦 + 根音权重 × 低音色度在根音上的值 + 复杂和弦的小先验惩罚。
  平滑    Viterbi（换和弦罚分、自转移不罚），合并成段；短于 --min-beats 拍的段并入相邻段里得分更高的那个。
  调性    analyze_audio.estimate_key（Krumhansl 调性轮廓），每个和弦标罗马级数（大写 = 大三，小写 = 小三）。

第二来源（--engine；不写时，装了 lv-chordia 就是 both，没装就是 own，屏幕上说一句）:
  both    两家合成一份；两家不一样的小节，把两家的候选都列在 chords.txt 末尾和 chords.json 的 disagree 里
  lv      和弦听 lv-chordia（.venv-post，装了才有）：认 7sus4、9、11、13、dim7、m7b5 和转位；拍子、小节、调仍是自己的
  own     只用上面这套，不认转位
          点名 both、lv 而没装，返回 3；它没跑通，点名的返回 1、什么都不写，没点名的退回 own。规则在 chords_lv.py

输出（--out，默认 <音频所在目录>/<音频名>_chords/）:
  chords.json   key、bpm、beats、bar_starts、segments（start、end、bar、beat_in_bar、chord、root、quality、roman，
                confidence 是什么看 confidence_note，两种来源不一样；both、lv 另有 bass、agree，带转位的有 symbol），以及 manifest 字段（工具、参数、输入 sha256、时间、输出）
  chords.txt    人读时间轴：mm:ss.s  小节  和弦  级数（第一行写明“自动识别，只能当提示”）
  chords.mid    每段一个块和弦（钢琴轨 + 贝斯轨），时间与音频 0 秒对齐，可拖进 REAPER，或交给你本人做 Suno MIDI 起歌
  --harmony-plan 另写 midi_sketch 能读的和声计划 YAML（按小节网格、每 8 小节一段、罗马级数；不写 melody）

不登记素材权利（本项目约定，2026-11-24）；旧 manifest 里的 source_rights 字段一律忽略。
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import AUDIO_EXTS, now_iso, read_audio, same_file, sha256_file, write_json  # noqa: E402

TOOL = "chords"
VERSION = "1.0"
ANALYSIS_SR = 22050
HINT = "自动识别，只能当提示"

# ------------------------------------------------------------------ 参数（全部是待确认假设，只在合成信号上校准过）
# 高音区分两段：低于 400 Hz 用长窗（频率分辨率 2.7 Hz，半音只有 7–24 Hz 宽，短窗会把 C3 漏进 B2），高于 400 Hz 用短窗（时间准）
TREBLE_BANDS = ((8192, 1024, 120.0, 400.0, 1.0), (4096, 512, 400.0, 2500.0, 0.4))   # (n_fft, hop, 下限 Hz, 上限 Hz, 权重)
BASS_NFFT, BASS_HOP = 8192, 1024
BASS_HZ = (30.0, 220.0)      # 35 → 30：C1、Db1 的基频是 32.7、34.6 Hz，35 起步听不到，会把它们的五音当根音（B0 再低一点，频率分不开，还是听不准）
LOG_GAMMA = 5.0              # 对数压缩 log(1 + γ·|X|/参考)
HARMONICS = 6                # 模板里每个和弦音算几个泛音
HARMONIC_DECAY = 0.4         # 第 h 个泛音的权重 = decay^(h-1)
BASS_WEIGHT = 0.30           # 根音权重
SWITCH_PENALTY = 0.25        # Viterbi 换和弦罚分（得分单位）
N_SCORE = 0.40               # N（无和弦）的基础得分：所有模板都低于它时判 N
SILENT_REL_DB = -40.0        # 拍能量比最响的拍低这么多 = 静音拍，判 N
SILENT_ABS_DB = -70.0
CONF_TEMP = 20.0             # 置信度：softmax(得分 × 它) 里选中和弦的概率，在段内平均
BEATS_PER_BAR = 4
MIN_AUTO_TEMPO_S = 6.0       # 短于它不自动估速度（要 --bpm）
AUTO_BPM_RANGE = (40.0, 240.0)  # 自动估出的速度在这个范围外 = 不可信，要 --bpm
SLOW_DOUBLE_BPM = 72.0       # 估出的速度低于它、且自相关在倍速上也有峰时按倍速算（慢歌请用 --bpm）

QUALITIES = {  # 名称: (音程, 和弦名后缀, 先验)
    "maj": ((0, 4, 7), "", 0.0),
    "min": ((0, 3, 7), "m", 0.0),
    "7": ((0, 4, 7, 10), "7", 0.0),
    "maj7": ((0, 4, 7, 11), "maj7", 0.0),
    "m7": ((0, 3, 7, 10), "m7", 0.0),
    "sus2": ((0, 2, 7), "sus2", -0.02),
    "sus4": ((0, 5, 7), "sus4", -0.02),
    "dim": ((0, 3, 6), "dim", -0.02),
    "aug": ((0, 4, 8), "aug", -0.02),
}
QNAMES = list(QUALITIES)
SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
FLAT_MAJOR_TONICS = {5, 10, 3, 8, 1}      # F Bb Eb Ab Db 大调用降号
FLAT_MINOR_TONICS = {2, 7, 0, 5, 10, 3}   # D G C F Bb Eb 小调用降号
SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
NUMERALS = ("I", "II", "III", "IV", "V", "VI", "VII")
ROMAN_CASE = {  # 质量: (大写?, 罗马后缀)
    "maj": (True, ""), "min": (False, ""), "7": (True, "7"), "maj7": (True, "maj7"), "m7": (False, "7"),
    "sus2": (True, "sus2"), "sus4": (True, "sus4"), "dim": (False, "°"), "aug": (True, "+"),
}
NONE_SAY = 0.1               # 写成没有和弦的拍超过这么多就提醒一句（status: assumption）
MORE_QUALITIES = {
    "7sus4": ((0, 5, 7, 10), "7sus4"), "9": ((0, 4, 7, 10, 14), "9"), "maj9": ((0, 4, 7, 11, 14), "maj9"), "m9": ((0, 3, 7, 10, 14), "m9"),
    "11": ((0, 7, 10, 14, 17), "11"), "13": ((0, 4, 7, 10, 14, 21), "13"), "dim7": ((0, 3, 6, 9), "dim7"), "m7b5": ((0, 3, 6, 10), "m7b5"),
}
SHAPES = {**QUALITIES, **MORE_QUALITIES}
ROMAN_CASE.update({"7sus4": (True, "7sus4"), "9": (True, "9"), "maj9": (True, "maj9"), "m9": (False, "9"), "11": (True, "11"), "13": (True, "13"),
                   "dim7": (False, "°7"), "m7b5": (False, "ø")})

# 分轨角色（文件名里含这些词）。Suno 的分轨叫 lead_vocals、backing_vocals、keyboard、synth、strings、brass、woodwinds、
# percussion、fx；Demucs 6 轨叫 vocals、drums、bass、guitar、piano、other。
EXCLUDE_WORDS = ("vocal", "voice", "vox", "人声", "drum", "perc", "鼓", "fx", "click")
BASS_WORDS = ("bass", "贝斯")
HARMONIC_WORDS = ("guitar", "piano", "keyboard", "keys", "synth", "string", "brass", "woodwind", "other", "organ", "pad",
                  "吉他", "钢琴", "键盘", "合成器", "弦乐", "铜管", "木管", "其他")
INSTRUMENTAL_WORDS = ("instrumental", "accompaniment", "伴奏", "no_vocals", "novocals")

# ------------------------------------------------------------------ 小工具
def _r(v, n=3):
    return None if v is None or (isinstance(v, float) and not math.isfinite(v)) else round(float(v), n)


def mmss(t: float) -> str:
    t = max(0.0, float(t))
    m = int(t // 60)
    return f"{m:02d}:{t - 60 * m:04.1f}"


def spelling(tonic: int | None, mode: str | None) -> list[str]:
    if tonic is None:
        return SHARP
    if (mode == "major" and tonic in FLAT_MAJOR_TONICS) or (mode == "minor" and tonic in FLAT_MINOR_TONICS):
        return FLAT
    return SHARP


def _respell_key(text: str) -> str:
    """analyze_audio 用升号写调名（'G# major'）；按这个调自己的调号重写（'Ab major'）。"""
    try:
        t, m = str(text).split()
        pc = SHARP.index(t)
    except ValueError:
        return text
    return f"{spelling(pc, m)[pc]} {m}"


def chord_name(root: int, quality: str, names=SHARP) -> str:
    return names[root % 12] + SHAPES[quality][1]


def roman_conventional(root: int, quality: str, tonic: int, mode: str) -> str:
    """相对调的罗马级数：在本调式音阶里的用原级数，不在的按本调式音阶加 b / #（#IV 优先于 bV）。"""
    iv = (root - tonic) % 12
    scale = SCALES.get(mode, SCALES["major"])
    upper, suf = ROMAN_CASE[quality]
    if iv in scale:
        acc, d = "", scale.index(iv)
    else:
        flat_d = next((d for d, s in enumerate(scale) if (s - 1) % 12 == iv), None)
        sharp_d = next((d for d, s in enumerate(scale) if (s + 1) % 12 == iv), None)
        if sharp_d is not None and (flat_d is None or (iv == 6 and mode == "major")):
            acc, d = "#", sharp_d
        else:
            acc, d = "b", flat_d
    num = NUMERALS[d] if upper else NUMERALS[d].lower()
    return acc + num + suf


def plan_token(root: int, quality: str, tonic: int, mode: str, names) -> str:
    """midi_sketch 能读、读回来根音与和弦音都对的写法：先试罗马级数（不带、带 b、带 #），都不行用和弦名。"""
    from midi_sketch import PlanError, resolve_chord  # noqa: PLC0415

    want = sorted({i % 12 for i in SHAPES[quality][0]})
    upper, suf = ROMAN_CASE[quality]
    conv = roman_conventional(root, quality, tonic, mode)
    cands = [conv]
    for acc in ("", "b", "#"):
        for d in range(7):
            num = NUMERALS[d] if upper else NUMERALS[d].lower()
            cands.append(acc + num + suf)
    for tok in cands:
        try:
            ch = resolve_chord(tok, tonic, mode)
        except PlanError:
            continue
        if ch and ch["root"] == root % 12 and sorted({i % 12 for i in ch["intervals"]}) == want:
            return tok
    return chord_name(root, quality, names)


# ------------------------------------------------------------------ 色度
WHITEN_SEMITONES = 13       # 半音谱上减去 ±6 个半音的滑动中位数（去掉噪声、鼓这类宽带成分，只留音高峰）


def _pitch_weights(freqs: np.ndarray, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
    """(bins, 半音数) 每个频点归到最近的半音，权重 cos²(π·偏差)：正好在半音上 = 1，在四分之一音处 = 0。
    返回权重矩阵和每列的 MIDI 音高。"""
    sel = (freqs >= lo) & (freqs <= hi)
    midi = 12.0 * np.log2(np.maximum(freqs[sel], 1e-6) / 440.0) + 69.0
    near = np.round(midi).astype(int)
    if near.size == 0:
        return np.zeros((freqs.size, 0), dtype=np.float32), np.zeros(0, dtype=int)
    pitches = np.arange(near.min(), near.max() + 1)
    W = np.zeros((freqs.size, pitches.size), dtype=np.float32)
    W[np.where(sel)[0], near - pitches[0]] = (np.cos(np.pi * (midi - near)) ** 2).astype(np.float32)
    return W, pitches


def chroma_frames(y: np.ndarray, sr: int, n_fft: int, hop: int, band) -> tuple[np.ndarray, np.ndarray, float]:
    """(帧, 12) 色度、每帧带内能量（线性）和帧率。STFT 用 sac_compat 的同一套分帧。
    步骤：|STFT| -> 对数压缩 -> 半音谱 -> 减滑动中位数（白化）-> 折叠成 12 个音级。"""
    from scipy.ndimage import median_filter  # noqa: PLC0415

    from sac_compat import _frames_mag  # noqa: PLC0415

    mag = _frames_mag(y, n_fft, hop)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    W, pitches = _pitch_weights(freqs, *band)
    used = W.sum(axis=1) > 0
    m = mag[:, used]
    energy = (m.astype(np.float64) ** 2).sum(axis=1)
    if pitches.size == 0:
        return np.zeros((mag.shape[0], 12)), energy, sr / hop
    ref = float(np.percentile(m, 99.9)) if m.size else 0.0
    if ref <= 0:
        ref = 1.0
    # 每个半音取（加权的）最大对数幅度：高频一个半音跨很多频点，取平均会把正弦峰摊薄
    Wu = W[used]
    col = np.argmax(Wu > 0, axis=1)                      # 每个频点属于哪个半音（频点按频率递增，半音号也递增）
    wv = Wu[np.arange(Wu.shape[0]), col]
    starts = np.flatnonzero(np.r_[True, np.diff(col) != 0])
    P = np.zeros((m.shape[0], pitches.size))
    P[:, col[starts]] = np.maximum.reduceat(np.log1p(LOG_GAMMA * m / ref) * wv[None, :], starts, axis=1)
    if pitches.size >= 3:
        P = np.maximum(0.0, P - median_filter(P, size=(1, min(WHITEN_SEMITONES, pitches.size)), mode="mirror"))
    fold = np.zeros((pitches.size, 12), dtype=np.float32)
    fold[np.arange(pitches.size), pitches % 12] = 1.0
    return P @ fold, energy, sr / hop


def beat_sync(frames: np.ndarray, fps: float, edges: np.ndarray, reduce: str = "mean") -> np.ndarray:
    """按拍边界 edges（秒，长度 = 拍数 + 1）把帧特征平均。帧中心时间 = 帧号 / fps（sac_compat 的分帧是居中的）。"""
    n = edges.size - 1
    out = np.zeros((n,) + frames.shape[1:], dtype=np.float64)
    if frames.shape[0] == 0:
        return out
    idx = np.clip(np.round(edges * fps).astype(int), 0, frames.shape[0])
    for i in range(n):
        a, b = idx[i], max(idx[i] + 1, idx[i + 1])
        seg = frames[a:min(b, frames.shape[0])]
        if seg.shape[0]:
            out[i] = seg.mean(axis=0) if reduce == "mean" else seg.max(axis=0)
    return out


def templates() -> tuple[np.ndarray, list[tuple[int, str]]]:
    """(108, 12) 归一化的和弦模板（带泛音衰减）与对应的 (根音, 质量)。"""
    harm_pc = [int(round(12 * math.log2(h))) % 12 for h in range(1, HARMONICS + 1)]
    rows, labels = [], []
    for q in QNAMES:
        for r in range(12):
            t = np.zeros(12)
            for iv in QUALITIES[q][0]:
                for h, hp in enumerate(harm_pc):
                    t[(r + iv + hp) % 12] += HARMONIC_DECAY ** h
            rows.append(t / np.linalg.norm(t))
            labels.append((r, q))
    return np.array(rows), labels


def emission_scores(treble: np.ndarray, bass: np.ndarray, beat_db: np.ndarray, bass_weight: float) -> tuple[np.ndarray, list]:
    """(拍, 109) 得分；最后一列是 N。"""
    T, labels = templates()
    tr = treble - treble.min(axis=1, keepdims=True)            # 去掉平直的底（噪声、鼓）
    nrm = np.linalg.norm(tr, axis=1, keepdims=True)
    tr = np.divide(tr, nrm, out=np.zeros_like(tr), where=nrm > 1e-9)
    cos = tr @ T.T                                              # (拍, 108)
    bmax = bass.max(axis=1, keepdims=True)
    bn = np.divide(bass, bmax, out=np.zeros_like(bass), where=bmax > 1e-9)
    bn = bn - bn.mean(axis=1, keepdims=True)                    # 只有突出的低音音级才加分
    roots = np.array([r for r, _ in labels])
    prior = np.array([QUALITIES[q][2] for _, q in labels])
    s = cos + bass_weight * bn[:, roots] + prior[None, :]
    silent = (beat_db < np.max(beat_db) + SILENT_REL_DB) | (beat_db < SILENT_ABS_DB) | (nrm[:, 0] <= 1e-9)
    n_col = np.full((s.shape[0], 1), N_SCORE)
    n_col[silent, 0] = 5.0
    return np.concatenate([s, n_col], axis=1), labels


def viterbi(S: np.ndarray, penalty: float) -> np.ndarray:
    """换状态罚 penalty、留在原状态不罚的 Viterbi。S: (拍, 状态) 得分。"""
    n, k = S.shape
    if n == 0:
        return np.zeros(0, dtype=int)
    delta = S[0].copy()
    back = np.zeros((n, k), dtype=np.int32)
    ar = np.arange(k)
    for t in range(1, n):
        j = int(np.argmax(delta))
        switch = delta[j] - penalty
        stay = delta
        use_stay = stay >= switch
        back[t] = np.where(use_stay, ar, j)
        delta = np.where(use_stay, stay, switch) + S[t]
    path = np.zeros(n, dtype=int)
    path[-1] = int(np.argmax(delta))
    for t in range(n - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return path


def merge_short(path: np.ndarray, S: np.ndarray, min_beats: int) -> np.ndarray:
    """短于 min_beats 的段并入左右相邻段里（按这几拍的得分和）更高的那个，反复做到没有短段。"""
    path = path.copy()
    if min_beats <= 1 or path.size == 0:
        return path
    for _ in range(path.size):
        runs = _runs(path)
        if len(runs) <= 1:
            break
        short = [(e - s, i) for i, (s, e, _) in enumerate(runs) if e - s < min_beats]
        if not short:
            break
        _, i = min(short)
        s, e, _lab = runs[i]
        cands = [runs[j][2] for j in (i - 1, i + 1) if 0 <= j < len(runs)]
        best = max(cands, key=lambda c: S[s:e, c].sum())
        path[s:e] = best
    return path


def _runs(path) -> list[tuple[int, int, int]]:
    out = []
    s = 0
    for i in range(1, len(path) + 1):
        if i == len(path) or path[i] != path[s]:
            out.append((s, i, int(path[s])))
            s = i
    return out


# ------------------------------------------------------------------ 节拍
def fixed_bpm_beats(env: np.ndarray, fps: float, bpm: float) -> np.ndarray:
    """速度固定为 bpm，只找相位（拍点上起音强度均值最大）。返回拍点（帧）。"""
    p = 60.0 * fps / bpm
    idx = np.arange(env.size, dtype=np.float64)
    nb = int((env.size - 1) / p)
    if nb < 1:
        return np.array([0.0])
    phases = np.arange(0.0, p, 0.25)
    pos = phases[:, None] + p * np.arange(nb)[None, :]
    vals = np.interp(pos, idx, env)
    valid = pos <= env.size - 1
    score = (vals * valid).sum(axis=1) / np.maximum(valid.sum(axis=1), 1)
    ph = float(phases[int(np.argmax(score))])
    n = int((env.size - 1 - ph) / p) + 1
    return ph + p * np.arange(max(n, 1))


def beat_grid(y22: np.ndarray, bpm_force: float | None) -> dict:
    from sac_compat import onset_envelope  # noqa: PLC0415

    fps = ANALYSIS_SR / 256
    if bpm_force:
        env = onset_envelope(y22, ANALYSIS_SR, n_fft=2048, hop=256).astype(np.float64)
        frames = fixed_bpm_beats(env, fps, float(bpm_force))
        return {"bpm": float(bpm_force), "beats": [float(f) / fps for f in frames], "source": "--bpm 强制（只对相位）",
                "ambiguous": None}
    from form_audit import tempo_block  # noqa: PLC0415

    tb = tempo_block(y22, None)
    if not tb.get("bpm_refined"):
        return {"bpm": None, "beats": [], "source": tb.get("note", "节拍估计失败"), "ambiguous": None}
    bpm = float(tb["bpm_refined"])
    src = "form_audit.tempo_block（sac_compat 起音包络 + 自相关，恒定速度网格）"
    seeds = [float(s) for s in tb.get("seed_candidates") or [] if s]
    if bpm < SLOW_DOUBLE_BPM and any(abs(s / (2 * bpm) - 1) <= 0.02 for s in seeds):
        # 底鼓 1、3 拍 + 军鼓 2、4 拍的律动常被估成半速；和弦按拍切分，半速网格会把一拍一换的和弦糊掉
        env = onset_envelope(y22, ANALYSIS_SR, n_fft=2048, hop=256).astype(np.float64)
        frames = fixed_bpm_beats(env, fps, 2 * bpm)
        return {"bpm": 2 * bpm, "beats": [float(f) / fps for f in frames], "ambiguous": True,
                "source": src + f"；估计 {bpm:.1f} BPM 低于 {SLOW_DOUBLE_BPM}，自相关在倍速上也有峰，按倍速 {2 * bpm:.1f} 算",
                "candidates": [bpm, 2 * bpm]}
    return {"bpm": bpm, "beats": list(tb["beat_times_s"]), "source": src,
            "ambiguous": bool(tb.get("ambiguous")), "candidates": tb.get("candidates")}


def pick_downbeat(path: np.ndarray, n_state: int, low_flux: np.ndarray, bpb: int) -> tuple[int, dict]:
    """强拍相位 o（0..bpb-1）：和弦在 (i - o) % bpb == 0 的拍上换的比例 + 0.25 × 低频起音在这些拍上的占比。"""
    changes = np.zeros(len(path), dtype=bool)
    changes[1:] = path[1:] != path[:-1]
    changes &= path != n_state  # 换进 N 不算
    tot_c = max(int(changes.sum()), 1)
    tot_f = float(low_flux.sum()) or 1.0
    scores = {}
    for o in range(bpb):
        m = (np.arange(len(path)) - o) % bpb == 0
        scores[o] = float(changes[m].sum()) / tot_c + 0.25 * float(low_flux[m].sum()) / tot_f
    best = max(scores, key=scores.get)
    return best, {str(k): round(v, 3) for k, v in scores.items()}


# ------------------------------------------------------------------ 分轨
def classify_stem(path: Path) -> str:
    n = path.stem.lower()
    if any(w in n for w in INSTRUMENTAL_WORDS):
        return "instrumental"
    if any(w in n for w in EXCLUDE_WORDS):
        return "excluded"
    if any(w in n for w in BASS_WORDS) and "bassoon" not in n:
        return "bass"
    if any(w in n for w in HARMONIC_WORDS):
        return "harmonic"
    return "unknown"


def load_stems(stems_dir: Path) -> dict:
    files = sorted(p for p in Path(stems_dir).iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS)
    groups: dict[str, list[Path]] = {"bass": [], "harmonic": [], "instrumental": [], "excluded": [], "unknown": []}
    for f in files:
        groups[classify_stem(f)].append(f)
    return groups


def mono22(path: Path) -> np.ndarray:
    from sac_compat import resample  # noqa: PLC0415

    x, sr = read_audio(path)
    m = x.mean(axis=1).astype(np.float32)
    return np.asarray(resample(m, sr, ANALYSIS_SR), dtype=np.float32) if sr != ANALYSIS_SR else m


def _sum(sigs: list[np.ndarray]) -> np.ndarray | None:
    if not sigs:
        return None
    n = max(s.size for s in sigs)
    out = np.zeros(n, dtype=np.float32)
    for s in sigs:
        out[: s.size] += s
    return out


# ------------------------------------------------------------------ 主流程
def analyze(audio: Path, stems_dir: Path | None = None, bpm: float | None = None, min_beats: int = 2,
            bass_weight: float = BASS_WEIGHT, switch_penalty: float = SWITCH_PENALTY) -> dict:
    from analyze_audio import estimate_key  # noqa: PLC0415
    from sac_compat import chroma as chroma_of  # noqa: PLC0415

    notes: list[str] = []
    mix = mono22(audio)
    duration = mix.size / ANALYSIS_SR
    harm, bass_sig, stems_used = mix, mix, {}
    if stems_dir:
        g = load_stems(stems_dir)
        stems_used = {k: [p.name for p in v] for k, v in g.items() if v}
        hs = g["bass"] + g["harmonic"]
        if hs:
            harm = _sum([mono22(p) for p in hs])
        elif g["instrumental"]:
            harm = _sum([mono22(p) for p in g["instrumental"]])
            notes.append("分轨目录里只有伴奏（instrumental），和弦用伴奏算（含鼓），根音用伴奏的低频")
        else:
            notes.append("分轨目录里没有可用的和声分轨，退回用混音")
        if g["bass"]:
            bass_sig = _sum([mono22(p) for p in g["bass"]])
        elif hs:
            bass_sig = harm
            notes.append("没有 bass 分轨，根音用和声分轨之和的低频")
        if g["unknown"]:
            notes.append("认不出角色、没有计入的分轨: " + ", ".join(p.name for p in g["unknown"]))
    if harm is not mix and harm.size < mix.size:
        harm = np.pad(harm, (0, mix.size - harm.size))
    if bass_sig is not mix and bass_sig.size < mix.size:
        bass_sig = np.pad(bass_sig, (0, mix.size - bass_sig.size))

    if not bpm and duration < MIN_AUTO_TEMPO_S:
        raise ValueError(f"文件只有 {duration:.2f} s，太短，估不了速度（至少 {MIN_AUTO_TEMPO_S:.0f} s）。用 --bpm 指定速度")
    grid = beat_grid(mix, bpm)
    if grid["bpm"] is not None and not bpm and not AUTO_BPM_RANGE[0] <= grid["bpm"] <= AUTO_BPM_RANGE[1]:
        raise ValueError(f"估出的速度 {grid['bpm']:.1f} BPM 不在 {AUTO_BPM_RANGE[0]:.0f}–{AUTO_BPM_RANGE[1]:.0f} 之间，不可信。用 --bpm 指定速度")
    beats = [b for b in grid["beats"] if b < duration]
    if grid["bpm"] and beats:  # 起音包络第 0 帧恒为 0，网格常从第二拍开始：往前补到 0 秒
        p0 = 60.0 / grid["bpm"]
        while beats[0] - p0 > -0.15 * p0:
            beats.insert(0, max(0.0, beats[0] - p0))
    if grid["bpm"] is None or len(beats) < 1:
        raise ValueError(f"节拍估计失败（{grid['source']}；时长 {duration:.2f} s）。文件太短或没有起音时用 --bpm 指定速度")
    period = 60.0 / grid["bpm"]
    edges = np.array(beats + [min(beats[-1] + period, duration)], dtype=np.float64)
    if edges[-1] <= edges[-2]:
        edges = edges[:-1]
        beats = beats[:-1]
    if len(beats) < 1:
        raise ValueError("可用的拍少于 1 拍，文件太短")

    treble = np.zeros((edges.size - 1, 12))
    beat_e = np.zeros(edges.size - 1)
    for n_fft, hop, lo, hi, w in TREBLE_BANDS:
        tr_f, tr_e, tr_fps = chroma_frames(harm, ANALYSIS_SR, n_fft, hop, (lo, hi))
        treble += w * beat_sync(tr_f, tr_fps, edges)
        # Parseval（Hann 窗、单边谱）：带内均方 ≈ 16·Σ|X|² / (3·N²)，换成约 dBFS
        beat_e += beat_sync(tr_e[:, None], tr_fps, edges)[:, 0] * 16.0 / (3.0 * n_fft ** 2)
    bs_f, bs_e, bs_fps = chroma_frames(bass_sig, ANALYSIS_SR, BASS_NFFT, BASS_HOP, BASS_HZ)
    bass = beat_sync(bs_f, bs_fps, edges)
    beat_db = 10 * np.log10(np.maximum(beat_e, 1e-20))
    S, labels = emission_scores(treble, bass, beat_db, bass_weight)
    N_STATE = S.shape[1] - 1
    path = viterbi(S, switch_penalty)
    path = merge_short(path, S, min_beats)

    # 低频起音（强拍推断用）：低音区能量的正向差分，按拍取最大
    lf_log = np.log1p(bs_e / (np.percentile(bs_e, 99) + 1e-20) * 100)
    lf = np.concatenate([[0.0], np.maximum(0.0, np.diff(lf_log))])
    low_flux = beat_sync(lf[:, None], bs_fps, edges, reduce="max")[:, 0]
    o, db_scores = pick_downbeat(path, N_STATE, low_flux, BEATS_PER_BAR)

    # 调性：与 analyze_audio 相同的估计（sac_compat 色度均值 + Krumhansl 轮廓），用和声信号
    kc = chroma_of(harm, ANALYSIS_SR, n_fft=8192, hop=4096)
    voiced = kc.sum(axis=0) > 0
    key = estimate_key(kc[:, voiced].mean(axis=1)) if voiced.any() and np.std(kc[:, voiced].mean(axis=1)) > 1e-6 else None
    tonic = mode = None
    if key:
        tname, mode = key["key"].split()
        tonic = SHARP.index(tname)
    names = spelling(tonic, mode)

    # 置信度：softmax 概率
    Z = S * CONF_TEMP
    Z = Z - Z.max(axis=1, keepdims=True)
    P = np.exp(Z)
    P /= P.sum(axis=1, keepdims=True)

    segs = []
    for s, e, lab in _runs(path):
        i0 = s
        bar = (i0 - o) // BEATS_PER_BAR + 1
        bib = (i0 - o) % BEATS_PER_BAR + 1
        seg = {"start": _r(edges[s], 3), "end": _r(edges[e], 3), "beats": int(e - s), "bar": int(bar), "beat_in_bar": int(bib),
               "confidence": _r(float(P[np.arange(s, e), lab].mean()), 3)}
        if lab == N_STATE:
            seg.update({"chord": "N", "root": None, "quality": "N", "roman": None})
        else:
            r, q = labels[lab]
            seg.update({"chord": chord_name(r, q, names), "root": names[r], "root_pc": int(r), "quality": q,
                        "roman": roman_conventional(r, q, tonic, mode) if tonic is not None else None})
        segs.append(seg)

    bar_starts = [{"bar": (i - o) // BEATS_PER_BAR + 1, "time": _r(edges[i], 3)} for i in range(o, len(beats), BEATS_PER_BAR)]
    if grid.get("ambiguous"):
        notes.append(f"速度可能是半速 / 倍速（候选 {grid.get('candidates')}）；不对时用 --bpm 指定")
    notes.append("小节线（强拍）是按和弦换的位置和低频起音推断的，只能当提示；有弱起时第 0 小节是弱起拍")
    beat_labels = [None if p == N_STATE else chord_name(*labels[p], names) for p in path]
    return {
        "hint": HINT,
        "duration_s": _r(duration, 3),
        "bpm": _r(grid["bpm"], 2), "bpm_source": grid["source"],
        "meter": f"{BEATS_PER_BAR}/4", "beats_per_bar": BEATS_PER_BAR,
        "key": ({"name": f"{names[tonic]} {mode}", "tonic": names[tonic], "tonic_pc": tonic, "mode": mode,
                 "corr": key["corr"], "runner_up": _respell_key(key["runner_up"]), "margin": key["margin_to_runner_up"],
                 "method": "analyze_audio.estimate_key（Krumhansl 轮廓，和声信号的色度均值）"} if key else None),
        "confidence_note": "confidence = 选中和弦在 109 个候选（12 根音 × 9 种 + N）里的 softmax 概率的段内平均；"
                           "相近的和弦（如 C / Cmaj7 / Am7）会分走概率，所以数值普遍不高，只能用来比较段与段",
        "first_downbeat_index": int(o), "downbeat_scores": db_scores,
        "beats": [_r(b, 3) for b in beats], "beat_chords": beat_labels,
        "bar_starts": bar_starts,
        "segments": segs,
        "stems_used": stems_used,
        "notes": notes,
        "_path": path, "_labels": labels, "_n_state": N_STATE, "_names": names, "_tonic": tonic, "_mode": mode,
        "_edges": edges, "_bass": bass_sig if stems_used.get("bass") else None, "_harm": None if harm is mix else harm,
    }


# ------------------------------------------------------------------ 输出
def write_txt(res: dict, path: Path) -> None:
    lines = [f"# {HINT}（sp.py chords，{now_iso()}）",
             f"# 调: {res['key']['name'] if res['key'] else '未知'}   速度: {res['bpm']} BPM   拍号: {res['meter']}",
             "# 时间      小节  和弦      级数      置信度"]
    two = "disagree" in res
    if two:
        lines[-1] = "# 时间      小节  和弦      级数      两家一致的拍"
    for s in res["segments"]:
        bar = f"{s['bar']}.{s['beat_in_bar']}"
        lines.append(f"{mmss(s['start'])}  {bar:>6}  {s.get('symbol', s['chord']):<8}  {(s['roman'] or '-'):<8}  {s['agree' if two else 'confidence']:.2f}")
    if two:
        lines += ["", f"# 两家不一样的小节（{len(res['disagree'])} 个）：时间  小节  自己的 | lv-chordia | 用了"]
        lines += [f"{mmss(d['start'])}  {d['bar']:>4}  {d['own']} | {d['lv']} | {d['used']}" for d in res["disagree"]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_mid(res: dict, path: Path) -> dict:
    import struct

    from midi_sketch import MODE_TO_MAJOR, PPQ, SF_OF_MAJOR, _vlq, write_midi  # noqa: PLC0415

    bpm = float(res["bpm"])
    spq = 60.0 / bpm
    us = int(round(60_000_000 / bpm))
    meta = [(0, b"\xff\x51\x03" + us.to_bytes(3, "big")), (0, b"\xff\x58\x04" + bytes([4, 2, 24, 8]))]
    if res["_tonic"] is not None:
        sf = SF_OF_MAJOR[(res["_tonic"] - MODE_TO_MAJOR[res["_mode"]]) % 12]
        meta.append((0, b"\xff\x59\x02" + struct.pack(">bB", sf, 1 if res["_mode"] == "minor" else 0)))
    notes = []
    end_tick = 0
    for s in res["segments"]:
        t0 = int(round(s["start"] / spq * PPQ))
        t1 = max(t0 + 1, int(round(s["end"] / spq * PPQ)))
        end_tick = max(end_tick, t1)
        if s["chord"] == "N":
            continue
        txt = s.get("symbol", s["chord"]).encode("utf-8")
        meta.append((t0, b"\xff\x01" + _vlq(len(txt)) + txt))
        r = s["root_pc"]
        for p in [48 + r + iv for iv in SHAPES[s["quality"]][0]]:
            notes.append({"ch": 0, "pitch": p, "vel": 72, "t0": t0, "t1": t1})
        notes.append({"ch": 1, "pitch": 36 + s.get("bass_pc", r), "vel": 90, "t0": t0, "t1": t1})
    info = write_midi({"title": "chords (auto, hint only)", "meta": meta, "end_tick": end_tick, "notes": notes}, path)
    return {"tracks": info["tracks"], "notes": info["notes"], "tempo_bpm": bpm, "time_origin": "音频 0 秒"}


def harmony_plan_text(res: dict, title: str) -> tuple[str, dict]:
    """按小节网格写 midi_sketch 的和声计划。一小节 4 拍：4 拍同一和弦写一个，2+2 写两个，其他写 4 个（每拍一个）。"""
    tonic, mode, names = res["_tonic"], res["_mode"], res["_names"]
    if tonic is None:
        tonic, mode = 0, "major"
    path, labels, NS = res["_path"], res["_labels"], res["_n_state"]
    o = res["first_downbeat_index"]
    bpb = BEATS_PER_BAR
    bars = []
    letter_fallback = set()
    for i in range(o, len(path) - bpb + 1, bpb):
        toks = []
        for p in path[i:i + bpb]:
            if p == NS:
                toks.append("-")
            else:
                r, q, *low = labels[p]
                t = plan_token(r, q, tonic, mode, names)
                if t == chord_name(r, q, names):
                    letter_fallback.add(t)
                toks.append(t + (f"/{names[low[0]]}" if low and low[0] != r else ""))
        if all(t == toks[0] for t in toks):
            bars.append(toks[0])
        elif toks[0] == toks[1] and toks[2] == toks[3]:
            bars.append(f"{toks[0]} {toks[2]}")
        else:
            bars.append(" ".join(toks))
    t0 = res["beats"][o] if o < len(res["beats"]) else 0.0
    lines = [
        "# 由音频自动识别，只能当草稿",
        f"# 来源: sp.py chords，{now_iso()}；第 1 小节从音频 {t0:.3f} s 开始（弱起拍没有写进来），用 sp.py midi 生成的 MIDI 要对齐到这个时间",
        f"# 调性是估计值（{res['key']['name'] if res['key'] else '未知，按 C major 写'}），级数相对它；不写 melody。",
    ]
    tail = (len(path) - o) % bpb if len(path) > o else 0
    if tail:
        lines.append(f"# 结尾不满一小节的 {tail} 拍没有写进来；拍号按 4/4 假设")
    if letter_fallback:
        lines.append("# 这几个和弦用 midi_sketch 的罗马级数写不出来，直接写了和弦名: " + ", ".join(sorted(letter_fallback)))
    lines += [
        "",
        f"title: {_yq(title)}",
        f"bpm: {res['bpm']}",
        "meter: 4/4",
        f"key: {names[tonic]}",
        f"mode: {mode}",
        "",
        "sections:",
    ]
    if not bars:
        bars = ["-"]
        lines.insert(3, "# 不足一个完整小节，只写了一个休止小节")
    for k in range(0, len(bars), 8):
        chunk = bars[k:k + 8]
        lines.append(f"  - name: {_yq(f'Part {k // 8 + 1} (bars {k + 1}-{k + len(chunk)})')}")
        lines.append(f"    bars: {len(chunk)}")
        lines.append("    chords: [" + ", ".join(_yq(c) for c in chunk) + "]")
        lines.append("    bass: root")
        lines.append("")
    return "\n".join(lines), {"bars": len(bars), "sections": (len(bars) + 7) // 8, "letter_fallback": sorted(letter_fallback)}


def _yq(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="sp.py chords", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", help="整曲音频（WAV / FLAC / MP3 ...）")
    ap.add_argument("--stems", help="分离输出目录（sp.py separate 的输出，或 Suno 分轨 05_stems）")
    ap.add_argument("--bpm", type=float, help="强制速度（只对相位），不给就自动估计")
    ap.add_argument("--out", help="输出目录（默认 <音频目录>/<音频名>_chords）")
    ap.add_argument("--harmony-plan", help="另写一份 midi_sketch 和声计划 YAML 到这个路径")
    ap.add_argument("--min-beats", type=int, default=2, help="短于这么多拍的段并入相邻段（默认 2）")
    ap.add_argument("--bass-weight", type=float, default=BASS_WEIGHT, help=f"根音权重（默认 {BASS_WEIGHT}）")
    ap.add_argument("--switch-penalty", type=float, default=SWITCH_PENALTY, help=f"Viterbi 换和弦罚分（默认 {SWITCH_PENALTY}）")
    ap.add_argument("--engine", choices=["own", "lv", "both"], help="和弦听谁的：both 两家合成并列出不一样的小节（默认），lv 用 lv-chordia，own 只用自己的模板（没装 lv-chordia 时的默认）")
    a = ap.parse_args(argv)

    audio = Path(a.audio)
    if not audio.is_file():
        print(f"⛔ 找不到音频: {audio}")
        return 2
    stems = Path(a.stems) if a.stems else None
    if stems and not stems.is_dir():
        print(f"⛔ --stems 不是目录: {stems}")
        return 2
    if a.bpm is not None and not 20 <= a.bpm <= 300:
        print("⛔ --bpm 应在 20–300 之间")
        return 2
    if a.min_beats < 1:
        print("⛔ --min-beats 至少是 1")
        return 2
    if a.harmony_plan and any(same_file(Path(a.harmony_plan), f) for f in (audio, *(stems.iterdir() if stems else []))):
        print(f"⛔ --harmony-plan 不能和原曲、分轨是同一个文件: {a.harmony_plan}。换一个 .yaml 的名字")
        return 2
    out = Path(a.out) if a.out else audio.parent / f"{audio.stem}_chords"
    asked, spare = a.engine, None  # 没点名时缺了、没跑通就退回 own，不当错误
    if a.engine != "own":
        import chords_lv  # noqa: PLC0415

        why = chords_lv.ready()[1]
        if why and not asked:
            spare = f"没装 lv-chordia（{why}），只用了自己的模板：不认转位、9、11、13。装法见 references/local-studio.md"
        elif why:
            print(f"⛔ --engine {a.engine} 要用 lv-chordia：{why}。装法见 references/local-studio.md（要先经用户同意）；不装就用 --engine own")
            return 3
    try:
        res = analyze(audio, stems, a.bpm, a.min_beats, a.bass_weight, a.switch_penalty)
    except ValueError as e:
        print(f"⛔ {e}")
        return 1
    a.engine = asked or ("own" if spare else "both")
    if a.engine != "own":
        try:
            rows, ran = chords_lv.recognise(audio, out / "logs", res["_harm"])
            merged = chords_lv.apply(res, rows, a.engine)  # 它换了版本、吐出不认识的标签，也算没跑通
        except Exception as e:  # noqa: BLE001
            why = f"lv-chordia 没跑通（日志 {out / 'logs' / 'lv-chordia.log'}）: {str(e)[-300:]}"
            if asked:
                print(f"⛔ {why}")
                return 1
            a.engine, spare = "own", why + "。只用了自己的模板"
    if spare:
        res["notes"].append(spare)
    if a.engine != "own":
        res = merged
        res["notes"].append(f"和弦来源 --engine {a.engine}（lv-chordia，{ran.get('device')}，{ran.get('seconds')} 秒）；拍子、小节、调是自己的；和贝斯轨对过转位" if res["stems_used"].get("bass")
                            else f"和弦来源 --engine {a.engine}（lv-chordia，{ran.get('device')}，{ran.get('seconds')} 秒）；拍子、小节、调是自己的；没有贝斯轨，转位听 lv-chordia 的")
        none = sum(s["beats"] for s in res["segments"] if s["chord"] == "N")
        if none > NONE_SAY * len(res["beats"]):
            res["notes"].append(f"有 {none} 拍（全曲的 {100 * none / len(res['beats']):.0f}%）写成没有和弦（N）：lv-chordia 听着只有鼓、说唱或静音。不对就看“不一样的小节”里自己的候选，或者用 --engine own 再跑一遍")

    out.mkdir(parents=True, exist_ok=True)
    jpath, tpath, mpath = out / "chords.json", out / "chords.txt", out / "chords.mid"
    write_txt(res, tpath)
    mid_info = write_mid(res, mpath)
    outputs = [str(jpath), str(tpath), str(mpath)]
    plan_info = None
    if a.harmony_plan:
        hp = Path(a.harmony_plan)
        text, plan_info = harmony_plan_text(res, audio.stem)
        hp.parent.mkdir(parents=True, exist_ok=True)
        hp.write_text(text, encoding="utf-8")
        outputs.append(str(hp))
        try:  # 用 midi_sketch 自己读一遍，确认能用
            import yaml  # noqa: PLC0415

            from midi_sketch import build  # noqa: PLC0415

            build(yaml.safe_load(text))
            plan_info["midi_sketch_parse"] = "ok"
        except Exception as e:  # noqa: BLE001
            plan_info["midi_sketch_parse"] = f"失败: {e}"

    inputs = [{"path": str(audio.resolve()), "sha256": sha256_file(audio)}]
    if stems:
        for p in sorted(stems.iterdir()):
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                inputs.append({"path": str(p.resolve()), "sha256": sha256_file(p)})
    public = {k: v for k, v in res.items() if not k.startswith("_")}
    manifest = {
        "tool": TOOL, "version": VERSION, "created": now_iso(), "hint": HINT,
        "params": {"stems": str(stems) if stems else None, "bpm": a.bpm, "min_beats": a.min_beats, "bass_weight": a.bass_weight,
                   "switch_penalty": a.switch_penalty, "harmony_plan": a.harmony_plan, **({"engine": a.engine} if a.engine != "own" else {})},
        "inputs": inputs,
        **public,
        "midi": mid_info, "harmony_plan": plan_info,
        "outputs": outputs,
    }
    write_json(jpath, manifest)

    k = res["key"]["name"] if res["key"] else "未知"
    print(f"{HINT}")
    print(f"调: {k}（相关 {res['key']['corr'] if res['key'] else '-'}，次选 {res['key']['runner_up'] if res['key'] else '-'}）   "
          f"速度: {res['bpm']} BPM（{res['bpm_source']}）")
    segs = res["segments"]
    real = [s for s in segs if s["chord"] != "N"]
    print(f"拍数 {len(res['beats'])}，和弦段 {len(real)}（另有 N 段 {len(segs) - len(real)}），第一个强拍是第 {res['first_downbeat_index'] + 1} 拍")
    for s in segs[:16]:
        print(f"  {mmss(s['start'])}  {s['bar']:>3}.{s['beat_in_bar']}  {s.get('symbol', s['chord']):<8} {(s['roman'] or '-'):<8} {s['confidence' if a.engine == 'own' else 'agree']:.2f}")
    if len(segs) > 16:
        print(f"  …… 共 {len(segs)} 段，全部见 chords.txt")
    if a.engine != "own":
        print(f"  两家不一样的小节 {len(res['disagree'])} 个，候选列在 chords.txt 末尾")
    for n in res["notes"]:
        print("  · " + n)
    if plan_info:
        print(f"和声计划: {a.harmony_plan}（{plan_info['bars']} 小节，{plan_info['sections']} 段，midi_sketch 读取 {plan_info['midi_sketch_parse']}）")
    print(f"输出: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
