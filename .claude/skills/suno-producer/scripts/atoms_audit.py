"""原子层的生成后审计（原子化升级 P5，2026-11-21）：配方里能自动核对的原子逐个核对，A1、A2、A4 只在配方要求时判。

只在开关 atoms 打开时生效（creative_switches.enabled("atoms", project)）；关着时 atom_checks 返回 None，sp.py audit、
评分卡、QC 的输出和以前逐字相同。方案：设计稿 4.8、5.3.1，附录 C 1.3–1.5（FA、SF、QC）。
只用标准库和 PyYAML（铁律 15）；音频指标都来自 form_audit 已经算好的 audit.json，这里不重新读音频。

    atom_checks(audit, project, stems_dir=None) -> dict | None     # form_audit 调用；结果放在 audit.json 的 "atoms"
    design_targets(project) -> dict                                 # 卡和矩阵里声明的速度、目标时长（评分卡、QC 共用）
    length_deviation(duration_s, target) -> float | None            # 实测时长偏离目标的比例（在区间内 = 0）
    truncation(analysis) -> (bool | None, 说明)                      # qc 的 analyze 结果：结尾是不是被截断
    truncation_detail(analysis) -> dict                             # P7：同一判定背后的数（差值、离阈值多远），qc 记进 duration 检查
    wants_measures(project) -> bool                                 # P7：form_audit 要不要算 atom_measures（开关打开且有配方）
    render_lines(block) / summary_line(block)                       # audit.md 与终端摘要里的“原子兑现”
    render_measures(measures)                                       # P7：audit.md 里的明暗、宽度、人声频带逐段数

"atoms" 的格式（Builder B 的 sp.py atoms evidence 读它，字段不改）:
    {"recipe": 路径, "matrix": 路径或 null,
     "items": [{"atom", "check", "result": true/false/null, "basis", "source": "audit"}],
     "energy_contour": {"realized": true/false/null, "spearman", "pairs": [[段落名, 矩阵能量, 实测 LUFS]], "basis"},
     "listen": [要出听题的原子 id], "asked": {"A1": bool, "A2": bool, "A4": bool}}
    每个 item 另有 "evidence": 这条能不能当作这个原子写法的照做证据（A1/A2/A4 是全曲一个测量、调是估计，都不算；P5 审查 #1）
另加只供阅读的 "used"（本首用到的原子）、"declared"（核对用的声明值）、"notes"。

P7（2026-11-22）加了三项“校准中”的核对（INFO_ONLY：明暗、宽度、人声频带；数来自 form_audit 的 audit.json "atom_measures"）：
    明暗      af-rules.yaml audit_brightness 集合里 claims.brightness 是 dark / bright 的原子（管整首混音音色的 P 维原子；乐器原子的
              brightness 是它自己的音色，整曲上测不出来）：按它所在的段（没有矩阵、或每段都在 = 全曲）比高频占比
    宽度      audit_width_* 集合里的 P.stereo 原子：宽、偏单声道比侧/中能量比；副歌拉宽、由窄到宽比段与段的差；打击乐铺开看打击乐分轨
    人声频带  audit_mid_vocal 集合里 claims.mid_vocal 的伴奏原子，只看有人声在唱的段：yields / occupies 比人声分轨在人声频带里的
              占比（stem_share），gaps-only 比人声停顿处和在唱时伴奏的带内能量差
    这三项只作信息：不算照做率、不当原子证据（evidence false）、不顶替听题（这些原子照样进 listen）。
另加 "energy_contour" 的 "spearman_wo_quietest"（去掉实测最安静的一段再算）、"quietest"、"spearman_wo_min_energy"
（去掉设计能量最低的那几段再算），判定照旧只看 "spearman"；truncation_detail() 给 qc 的截断判定加诊断数（判定不变）。

P7f（独立审查）：调只在传给了 Suno 时算照做率（key_sent：矩阵 key_in_style、midi，或卡的 Style 里写了调；只写了大小调、调式词时
只比大小调）；没传的调照样核对，check 记成“调对上设计（没传给 Suno，只作信息）”，declared.key_sent 是 false，form_audit 的 key_ok
记 None。缺鼓原子（R.perc.drumless、R.perc.beatless）只看它所在的段的分轨（global 或每段都有时按全曲）。

阈值都是待确认假设（P7 校准）。
"""
from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# ============================================================== thresholds (assumptions, P7 calibrates)
BPM_TOL = 0.03                 # 速度：和声明值差 ±3% 内算对上（和 form_audit 的照做率一致）
SPEARMAN_OK = 0.5              # 矩阵能量和实测段落响度的排序相关 ≥ 它 = 能量轮廓实现了
SPEARMAN_BAD = 0.0             # ≤ 它 = 没实现；中间 = 说不清，要听
MIN_CONTOUR_PAIRS = 4          # 对得上的段落少于这个数就不判
FLAT_LU = 3.0                  # 矩阵能量全一样（平直设计）时：实测段落响度极差小于它算实现（同 form_audit FLAT_RANGE_LU）
LEN_TOL = (0.15, 0.30)         # 时长偏离目标 ±15% 内 = 2 分，±30% 内 = 1 分（评分卡）；QC 的提醒线是 ±30%
MIN_SONG_S = 30.0              # 短于它算截断（平台最短）
TRUNC_TAIL_GAP_DB = 12.0       # 最后 1 秒的 RMS 比全曲 3 秒短时响度的中位数低不到这么多 dB = 结尾在满音量上被切断
#   P7 校准（2026-11-22）：10 → 12。DJ 块的硬切实测 5.2–10.2 dB，设计好的急停（short, dead stop）15.0–15.1 dB，正常收尾 19–62 dB
DIP_CONTOURS = {"E.contour.bridge-dip-final-peak", "E.contour.one-dip", "E.contour.dip-before-peak", "E.contour.breathing",
                "E.contour.sawtooth", "E.contour.inverted"}
ABSENCE = {"R.perc.drumless", "R.perc.beatless"}   # they say what is NOT there: their own stem check, no A1 item
ABRUPT_END = {"F.close.dead-stop", "F.close.big-finish"}                  # the song is designed to stop at full level: the truncation test is a WARN

# ---- P7（2026-11-22）：明暗、宽度、人声频带三项核对和截断诊断。下面的数全部是 P7 暂定，待试点校准（P7 试点拿盲听答案对这些数再定）。
# 测量在 form_audit.atom_measures()（开关打开、有配方才算）；哪些原子核对看 references/atoms/af-rules.yaml 的 audit_* 集合。
# 2026-11-22 量过 18 条 Suno 生成的整曲：
# 高频占比 −21.5 到 −10.7 dB（中位 −16.9），侧/中 −12.8 到 −5.4 dB（中位 −8.1），副歌天然比主歌宽约 4 dB；
# 分轨对得上的两首，有人声的段里人声分轨占人声频带 0.42–0.67。下面的线按这个分布暂定，没有一条有盲听答案对照。
BRIGHT_HF_HZ = 4000.0            # 明暗的判定量：高频占比 = 4 kHz 以上能量 / 20 Hz 以上全部能量（dB）
TILT_BAND_HZ = (100.0, 10000.0)  # 频谱倾斜（只记录，不判）：这段里 1/3 倍频程带电平对倍频程数的直线斜率（dB/oct）
BRIGHT_DARK_MAX = -21.0          # 高频占比 ≤ 它 dB = 暗（约 18 条里最暗的一成；P7 暂定，待试点校准）
BRIGHT_BRIGHT_MIN = -13.0        # ≥ 它 dB = 亮（约最亮的四分之一）；两者之间说不清（P7 暂定，待试点校准）
BRIGHT_REL_DB = 3.0              # 只在部分段落的原子：这几段比其余段暗（亮）这么多 dB 也算实现（段间自然起伏约 ±1.5 dB；P7 暂定）
WIDTH_HP_HZ = 150.0              # 宽度的判定量：侧/中能量比只算这个频率以上（低频几乎都放中间）
WIDTH_NARROW_MAX = -15.0         # 侧/中 ≤ 它 dB = 窄、偏单声道（18 条整曲没有一条到这里；P7 暂定，待试点校准）
WIDTH_WIDE_MIN = -6.0            # ≥ 它 dB = 宽（18 条里只有一条）；两者之间说不清（P7 暂定，待试点校准）
WIDTH_REL_DB = 5.0               # 副歌拉宽、由窄到宽、只在部分段落的宽窄：比其余段（前半首）宽这么多 dB（副歌天然宽约 4 dB；P7 暂定）
VB_FRAME_S = 0.1                 # 人声停顿：逐帧算人声频带（analyze_audio.VOCAL_BAND_HZ）能量的帧长（秒）
VB_ACTIVE_REL_DB = 10.0          # 人声分轨某帧的带内能量离本段最响 10% 的帧不到这么多 dB = 在唱（20 dB 时混响尾巴也算在唱；P7 暂定）
VB_SILENT_DB = -60.0             # 带内能量低于它 dBFS 的帧不算在唱（P7 暂定）
VB_MAX_ACTIVE_FRAC = 0.9         # 九成以上的帧都在唱 = 没有停顿可比，不判 gaps-only（P7 暂定）
VB_YIELD_MIN = 0.7               # 人声分轨占整曲人声频带能量（stem_share）≥ 它 = 伴奏让出了人声频带（P7 暂定，待试点校准）
VB_OCCUPY_MAX = 0.4              # ≤ 它 = 伴奏占着人声频带；两者之间说不清（P7 暂定，待试点校准）
VB_GAP_FILL_DB = 3.0             # 人声停顿处伴奏的带内能量比人声在唱时高这么多 dB = 只在空隙里（P7 暂定，待试点校准）
VB_SHARE_VALID_MAX = 1.1         # stem_share 超过它 = 人声分轨比整曲的人声频带还响：分轨和这条整曲对不上（换过人声、分轨漂移），不判
P7_PARAMS = ("BRIGHT_HF_HZ", "TILT_BAND_HZ", "BRIGHT_DARK_MAX", "BRIGHT_BRIGHT_MIN", "BRIGHT_REL_DB", "WIDTH_HP_HZ",
             "WIDTH_NARROW_MAX", "WIDTH_WIDE_MIN", "WIDTH_REL_DB", "VB_FRAME_S", "VB_ACTIVE_REL_DB", "VB_SILENT_DB",
             "VB_MAX_ACTIVE_FRAC", "VB_YIELD_MIN", "VB_OCCUPY_MAX", "VB_GAP_FILL_DB", "VB_SHARE_VALID_MAX")

CHECK = {"tempo": "速度对上设计", "key": "调对上设计", "contour": "能量轮廓实现", "drumless": "没有鼓", "beatless": "没有节拍",
         "instrumental": "全曲没有人声", "key_info": "调对上设计（没传给 Suno，只作信息）", "A1": "进出兑现（A1）", "A2": "能量谷兑现（A2）", "A4": "副歌每遍不同（A4）",
         "A4same": "副歌每遍一样（A4）",
         "bright": "明暗对上设计（校准中）", "width": "宽度对上设计（校准中）", "vocal_band": "人声频带对上设计（校准中）"}
# checks that compliance already counts under its own key (bpm_ok, key_ok, energy_contour_ok)
COMPLIANCE_OWN = {CHECK["tempo"]: "bpm_ok", CHECK["key"]: "key_ok", CHECK["contour"]: "energy_contour_ok"}
# P7: the three calibrating checks are information only until the pilot has calibrated them: not in compliance, not
# evidence for the atom library, and an atom they decided is still asked in the listening sheet (its answer calibrates them)
INFO_ONLY = {CHECK["bright"], CHECK["width"], CHECK["vocal_band"]}
# A1 / A2 / A4 are one whole-song measurement shared by every atom that asked for them, and the key is an estimate that QC
# itself calls unreliable: they count for compliance, but they are not evidence that one atom's wording works (review #1)
NOT_EVIDENCE = {CHECK["A1"], CHECK["A2"], CHECK["A4"], CHECK["A4same"], CHECK["key"], CHECK["key_info"], CHECK["instrumental"]} | INFO_ONLY
# P7f (review M2): a key Suno was never given (key_in_style off, no MIDI, no key or mode word in the Style) is checked for
# information only: it stays out of compliance (key_ok None), the way the pilot's "照做率" should have read it
KEY_STYLE_RE = re.compile(r"\bin\s+[A-G][#b♯♭]?\s*(?i:major|minor)\b(?!\s+key)")    # a capital tonic: "in a minor key" is a mood
MODE_STYLE_RE = re.compile(r"(?i)\b(?:major|minor)[\s-]+key\b|\b(?:dorian|lydian|mixolydian|phrygian|aeolian|locrian|ionian)\b")
KEY_NOT_SENT = "没传给 Suno（矩阵 key_in_style 关、没有 MIDI，Style 里也没有调和调式的词），只作信息，不算照做率"
WHOLE_SONG_FREE = {"R.tempo.rubato-throughout", "R.perc.beatless"}   # free pulse for the whole song, wherever it is placed
NOT_ASKED_BASIS = "配方没要求（原子层），只作信息"

_LIB = None
_RULES = None


# ============================================================== switch, library
def active(project) -> bool:
    if not project:
        return False
    try:
        import creative_switches  # noqa: PLC0415
        return creative_switches.enabled("atoms", project)
    except Exception:  # noqa: BLE001  a broken switches file means the old behaviour
        return False


def wants_measures(project) -> bool:
    """P7: form_audit measures brightness / width / vocal band only for a song whose atom layer will run (switch on, recipe)."""
    if not active(project):
        return False
    import atoms_matrix as AM  # noqa: PLC0415

    return AM.load_recipe(project)[0] is not None


def measure_params() -> dict:
    """The P7 measuring parameters and thresholds; audit.json keeps them next to the numbers (calibration needs both)."""
    g = globals()
    return {k: (list(g[k]) if isinstance(g[k], tuple) else g[k]) for k in P7_PARAMS}


def _library() -> dict:
    global _LIB
    if _LIB is None:
        import atoms as A  # noqa: PLC0415
        _LIB = A.load_library(A.DEFAULT_ROOT)[1]
    return _LIB


def _rules() -> dict:
    global _RULES
    if _RULES is None:
        import atoms_matrix as AM  # noqa: PLC0415
        _RULES = AM.load_af_rules()
    return _RULES


def _r(v, n=2):
    return None if v is None else round(float(v), n)


# ============================================================== declared values (card + matrix)
def card_path(project: Path, recipe: dict | None = None) -> Path:
    """The card this song was compiled to: suno-input-A.md for an A-tier recipe when it exists, else suno-input.md."""
    d = Path(project) / "03_suno_inputs"
    if str((recipe or {}).get("tier") or "").upper() == "A" and (d / "suno-input-A.md").is_file():
        return d / "suno-input-A.md"
    return d / "suno-input.md"


def _card(project: Path, recipe: dict | None = None) -> tuple[str, dict]:
    """(Style text, Settings dict) of the song's card; empty when there is none or it cannot be read.
    UTF-8 and UTF-16 with a BOM are read the way check-input reads them (char_budget._decode)."""
    card = card_path(project, recipe)
    if not card.is_file():
        return "", {}
    from char_budget import _decode, parse_sections, parse_settings  # noqa: PLC0415

    try:
        text = _decode(card.read_bytes())
    except (OSError, UnicodeDecodeError):      # a broken UTF-16 file raises from _decode
        return "", {}
    if text is None:
        return "", {}
    sec = parse_sections(text)
    return sec.get("style", ""), parse_settings(sec.get("settings", ""))


def parse_length(text) -> tuple[float, float] | None:
    """'2:15' -> (135, 135); '3:00-3:30' -> (180, 210); same spellings as check-input (char_budget)."""
    from char_budget import _one_len  # noqa: PLC0415

    s = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    if not s:
        return None
    vals = [v for v in (_one_len(p) for p in re.split(r"\s*[-–—~]\s*", s)) if v]
    return (float(min(vals)), float(max(vals))) if vals else None


def _matrix(project, recipe=None) -> tuple[dict | None, Path | None, list[str]]:
    """Normalized matrix or None, its path, problems. A matrix with errors (template: true included) is not used."""
    import atoms_matrix as AM  # noqa: PLC0415

    raw, path, probs = AM.load_matrix(project)
    if raw is None:
        return None, path if (path and path.exists()) else None, probs
    try:
        m, errs, _warns = AM.normalize(raw, recipe, _library())
    except AM.MatrixError as e:
        return None, path, [str(e)]
    if errs:
        return None, path, ["段落矩阵有错误，没用它：" + "；".join(errs[:3])]
    return m, path, probs


_UNSET = object()


def design_targets(project, matrix=_UNSET, recipe=None) -> dict:
    """The tempo and target length this song declared: tempo from the matrix, else the card's single Style BPM;
    target length from the card's Settings, else the matrix. Free-tempo atoms make the tempo 'free'.
    matrix: a normalized matrix, None (= there is none), or left out (= read it from the project)."""
    out = {"tempo": None, "tempo_source": None, "free_tempo": False, "length": None, "length_raw": None, "length_source": None}
    if not project:
        return out
    import atoms_matrix as AM  # noqa: PLC0415

    project = Path(project)
    if recipe is None:
        recipe = AM.load_recipe(project)[0]
    if matrix is _UNSET:
        matrix = _matrix(project, recipe)[0]
    style, settings = _card(project, recipe)
    if matrix and matrix.get("tempo"):
        out["tempo"], out["tempo_source"] = float(matrix["tempo"]), "段落矩阵 tempo"
    if out["tempo"] is None and style:
        bpms = {float(x) for x in re.findall(r"(\d{2,3}(?:\.\d+)?)\s*BPM", style, re.I)}
        if len(bpms) == 1:
            out["tempo"], out["tempo_source"] = bpms.pop(), "输入卡 Style"
    used = set((matrix or {}).get("used") or []) or set((recipe or {}).get("atoms") or [])
    free = used & AM.af_set(_rules(), "free_tempo", _library())
    secs = (matrix or {}).get("sections") or []
    everywhere = set((matrix or {}).get("global") or []) | ({x for x in used if secs and all(x in s["active"] for s in secs)})
    free = {x for x in free if x in WHOLE_SONG_FREE or x in everywhere}   # a free-time intro or a drone bed keeps the beat
    if free:
        out["free_tempo"] = sorted(free)
    abrupt = sorted(used & ABRUPT_END)
    out["abrupt_end"] = abrupt or False         # a designed full-level stop is not a truncation (qc_gate)
    dur = str(settings.get("duration", "")).strip()
    out["duration_setting"] = dur or None       # "Auto" = Suno was never told the target length (scorecard: info only)
    raw = settings.get("target length", "").strip()
    src = "输入卡 Settings Target length"
    if not raw and matrix and matrix.get("target_length"):
        raw, src = str(matrix["target_length"]), "段落矩阵 target_length"
    if raw:
        out["length_raw"], out["length"] = raw, parse_length(raw)
        out["length_source"] = src
    return out


def length_deviation(duration_s, target) -> float | None:
    """How far a duration is outside the target (0 inside a range), as a fraction of the nearer bound."""
    if duration_s is None or not target:
        return None
    lo, hi = target
    d = float(duration_s)
    if d < lo:
        return (lo - d) / lo
    if d > hi:
        return (d - hi) / hi
    return 0.0


def fmt_len(target) -> str:
    def mmss(s):
        return f"{int(s // 60)}:{int(round(s % 60)):02d}"
    lo, hi = target
    return mmss(lo) if lo == hi else f"{mmss(lo)}–{mmss(hi)}"


def truncation(analysis: dict | None) -> tuple[bool | None, str]:
    """Is the end cut off at full level? Uses analyze_audio's silence (last 1 s RMS) and 3 s short-term loudness."""
    a = analysis or {}
    tail = (a.get("silence") or {}).get("tail_rms_db")
    st = sorted(v for v in a.get("short_term_lufs_3s") or [] if v is not None)
    if tail is None or not st:
        return None, "没有结尾响度数据"
    med = st[len(st) // 2] if len(st) % 2 else (st[len(st) // 2 - 1] + st[len(st) // 2]) / 2
    gap = med - float(tail)
    cut = gap < TRUNC_TAIL_GAP_DB
    return cut, (f"最后 1 秒 {tail:.1f} dBFS，比全曲中位响度 {med:.1f} 只低 {gap:.1f} dB（< {TRUNC_TAIL_GAP_DB:g}），结尾像被切断" if cut
                 else f"最后 1 秒 {tail:.1f} dBFS，比全曲中位响度 {med:.1f} 低 {gap:.1f} dB，结尾收住了")


def truncation_detail(analysis: dict | None) -> dict:
    """P7 (2026-11-22): the numbers behind truncation(), for calibrating TRUNC_TAIL_GAP_DB. The verdict is not changed:
    "cut" is exactly truncation()'s. gap_db = median 3 s loudness minus the last 1 s RMS; margin_db = gap minus the threshold
    (negative = judged cut); last_vs_median_lu = the last whole 3 s window against the median; tail_silence_s = trailing
    time under -60 dBFS (analyze_audio.silence_info)."""
    a = analysis or {}
    sil = a.get("silence") or {}
    tail = sil.get("tail_rms_db")
    st_all = list(a.get("short_term_lufs_3s") or [])
    st = sorted(v for v in st_all if v is not None)
    out = {"cut": None, "tail_rms_db": tail, "median_st_lufs": None, "gap_db": None, "threshold_db": TRUNC_TAIL_GAP_DB,
           "margin_db": None, "last_st_lufs": None, "last_vs_median_lu": None, "tail_silence_s": sil.get("tail_s"),
           "n_windows": len(st)}
    if tail is None or not st:
        return out
    med = st[len(st) // 2] if len(st) % 2 else (st[len(st) // 2 - 1] + st[len(st) // 2]) / 2
    gap = med - float(tail)
    last = next((v for v in reversed(st_all) if v is not None), None)
    out.update(cut=gap < TRUNC_TAIL_GAP_DB, median_st_lufs=_r(med, 2), gap_db=_r(gap, 2), margin_db=_r(gap - TRUNC_TAIL_GAP_DB, 2),
               last_st_lufs=last, last_vs_median_lu=_r(last - med, 2) if last is not None else None)
    return out


# ============================================================== statistics
def _ranks(v: list[float]) -> list[float]:
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(x: list[float], y: list[float]) -> float | None:
    """Spearman rank correlation with average ranks for ties; None when either side has no spread."""
    if len(x) != len(y) or len(x) < 2:
        return None
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / (sxx * syy) ** 0.5


# ============================================================== the checks
def _flag(audit: dict, fid: str) -> dict:
    return next((f for f in audit.get("ai_default_flags") or [] if f.get("id") == fid), {}) or {}


def _units_with_stems(audit: dict) -> tuple[list[dict], str]:
    items = [u for u in (audit.get("sections") or {}).get("items") or [] if u.get("stems")]
    if items:
        return items, "段落"
    segs = [u for u in audit.get("segments") or [] if u.get("stems")]
    return segs, "8 等分段"


def _stem_presence(audit: dict, match, stems_dir=None, placeholder_ok: bool = False,
                   only: set | None = None) -> tuple[bool | None, str]:
    """(True = the matching stems are silent in every unit, False = active somewhere, None = no such stem). `only`: the
    indexes of the units to look at (P7f: an absence atom in some sections only, _absence_units)."""
    units, kind = _units_with_stems(audit)
    if only is not None:
        units = [u for j, u in enumerate(units) if j in only]
    roles = sorted({r for u in units for r in (u.get("stems") or {}) if match(r)})
    if not roles:
        if placeholder_ok and stems_dir and Path(stems_dir).is_dir():
            files = [p.name for p in Path(stems_dir).iterdir() if p.is_file() and match(p.stem.lower())]
            if files:
                return True, f"分轨 {'、'.join(files)} 几乎无声（审计按占位跳过了）"
        return None, "没有对应的分轨"
    hits = [(u.get("name"), r) for u in units for r in roles if (u.get("stems") or {}).get(r, {}).get("active")]
    if hits:
        where = "、".join(f"{n}（{r}）" for n, r in hits[:6]) + ("…" if len(hits) > 6 else "")
        return False, f"{'、'.join(roles)} 在 {len(hits)} 个{kind}里在场：{where}"
    return True, f"{'、'.join(roles)} 在{'这' if only is not None else '全部 '}{len(units)} 个{kind}里都不在场"


def _absence_units(aid: str, audit: dict, matrix: dict | None) -> tuple[set | None, str]:
    """P7f (review M1): the audit units an absence atom covers. (None, '全曲') with no matrix, or when the atom is global or
    in every section; (indexes of the matched audit sections, '在 …') when it is in some sections only; (empty set, why)
    when those sections cannot be lined up with audit sections that have stems."""
    secs = list((matrix or {}).get("sections") or [])
    if not secs or aid in ((matrix or {}).get("global") or []) or all(aid in s["active"] for s in secs):
        return None, "全曲"
    units, kind = _units_with_stems(audit)
    if kind != "段落":
        return set(), "这个原子只在部分段落，审计却没有带分轨的段落（project.json 没有 sections，或者没有分轨），对不上"
    import atoms_matrix as AM  # noqa: PLC0415

    pairs = dict(AM.match_sections(secs, [str(u.get("name") or "") for u in units])[0])
    idx = {pairs[i] for i, s in enumerate(secs) if aid in s["active"] and i in pairs}
    if not idx:
        return set(), "矩阵里这几段和审计段落的名字对不上"
    names = [str(units[j].get("name")) for j in sorted(idx)]
    return idx, "只看原子所在的段：" + "、".join(names[:4]) + ("…" if len(names) > 4 else "")


def tempo_verdict(est, decl: dict, used=(), atoms: dict | None = None) -> tuple[str | None, str]:
    """(match, basis): match is exact / half_or_double / miss, 'free' for free-tempo songs, or None (nothing to compare).
    The target is the declared BPM (matrix, else card); without one, the band of an R.tempo atom in the song."""
    if decl.get("free_tempo"):
        return "free", f"自由速度（{'、'.join(decl['free_tempo'])}），不核对 BPM"
    target, src = decl.get("tempo"), decl.get("tempo_source")
    band = None
    if target is None:
        for x in used:
            b = (((atoms or {}).get(x) or {}).get("claims") or {}).get("tempo_band")
            if x.startswith("R.tempo.") and isinstance(b, list) and len(b) == 2:
                band, src = (float(b[0]), float(b[1])), f"{x} 的速度带"
                break
    if target is None and band is None:
        return None, "矩阵和卡里都没有声明 BPM"
    if est is None:
        return None, "没有速度估计"
    est = float(est)
    if target is not None:
        d = float(target)
        if abs(est - d) / d <= BPM_TOL:
            return "exact", f"实测 {est:.1f} BPM，声明 {d:g}（{src}），差 {abs(est - d) / d:.1%}"
        if abs(est - 2 * d) / (2 * d) <= BPM_TOL or abs(est - d / 2) / (d / 2) <= BPM_TOL:
            return "half_or_double", f"实测 {est:.1f} BPM 是声明 {d:g}（{src}）的半速或倍速，听一下拍感"
        return "miss", f"实测 {est:.1f} BPM，声明 {d:g}（{src}），差 {abs(est - d) / d:.1%}，超过 ±{BPM_TOL:.0%}"
    lo, hi = band
    if lo * (1 - BPM_TOL) <= est <= hi * (1 + BPM_TOL):
        return "exact", f"实测 {est:.1f} BPM，在 {src} {lo:g}–{hi:g} 内"
    if any(lo * (1 - BPM_TOL) <= est * f <= hi * (1 + BPM_TOL) for f in (0.5, 2.0)):
        return "half_or_double", f"实测 {est:.1f} BPM，半速或倍速才落进 {src} {lo:g}–{hi:g}，听一下拍感"
    return "miss", f"实测 {est:.1f} BPM，不在 {src} {lo:g}–{hi:g}"


def _tempo_item(audit: dict, decl: dict, used: list[str], atoms: dict) -> tuple[bool | None, str, dict]:
    t = audit.get("tempo") or {}
    match, basis = tempo_verdict(t.get("bpm_refined") or t.get("bpm_est"), decl, used, atoms)
    res = {"exact": True, "miss": False}.get(match)
    return res, basis, ({"match": match} if match in ("exact", "half_or_double", "miss") else {})


def _declared_key(project: Path, matrix: dict | None, used: list[str], recipe: dict | None = None) -> tuple[str | None, str | None]:
    atom_mode = "major" if "H.mode.major" in used else ("minor" if "H.mode.minor" in used else None)
    mode = (matrix or {}).get("mode")
    mode = mode.lower() if isinstance(mode, str) and mode.lower() in ("major", "minor") else atom_mode
    tonic = (matrix or {}).get("key")
    if tonic and mode:
        return f"{tonic} {mode}", "段落矩阵 key / mode"
    style, _ = _card(project, recipe)
    # the tonic letter must be a capital: "in a minor key" (a mood phrase of the library) is not A minor
    m = re.search(r"\bin\s+([A-G][#b♯♭]?\s*(?i:major|minor))\b(?!\s+key)", style or "")
    if m and (not mode or m.group(1).lower().endswith(mode)):
        return m.group(1), "输入卡 Style"
    if mode:
        return mode, ("H.mode." + mode) if atom_mode == mode else "段落矩阵 mode"
    return None, None


def key_sent(project, matrix: dict | None, recipe: dict | None = None) -> tuple[str | None, str]:
    """P7f (review M2): what of the key Suno was given. 'key': the matrix key_in_style, a MIDI start (matrix midi), or
    'in G minor' in the card's Style; 'mode': only a mode word in the Style ('minor key', 'dorian'); None: nothing, and
    the key check is information only."""
    m = matrix or {}
    if m.get("key_in_style"):
        return "key", "矩阵 key_in_style 开"
    if m.get("midi"):
        return "key", "矩阵 midi 开（MIDI 起歌）"
    style, _ = _card(project, recipe) if project else ("", {})
    if KEY_STYLE_RE.search(style or ""):
        return "key", "输入卡 Style 写了调"
    if MODE_STYLE_RE.search(style or ""):
        return "mode", "输入卡 Style 只写了大小调或调式，只比大小调"
    return None, KEY_NOT_SENT


def _key_item(audit: dict, declared: str | None, src: str | None) -> tuple[bool | None, str, dict]:
    from analyze_audio import key_relation  # noqa: PLC0415

    est = ((audit.get("key") or {}).get("global") or {}).get("key")
    if not declared:
        return None, "矩阵和卡里都没有声明调", {}
    if not est:
        return None, "审计没有调估计", {}
    rel = key_relation(declared, est)
    if rel is None:
        return None, f"声明 {declared} 读不懂", {}
    tonic_known = declared.strip().lower() not in ("major", "minor")
    if rel in ("same", "mode_only_match"):
        return True, f"实测 {est}，声明 {declared}（{src}）", {"relation": rel}
    if rel == "relative" or (not tonic_known and rel == "other"):
        why = "关系大小调（同一组音），估计常混" if rel == "relative" else "只声明了大小调，没有主音，可能是关系大小调混淆"
        return None, f"实测 {est}，声明 {declared}（{src}）：{why}，听主音落在哪", {"relation": rel}
    why = {"parallel": "同主音、大小调相反", "other": "调不一致"}.get(rel, rel)
    return False, f"实测 {est}，声明 {declared}（{src}）：{why}", {"relation": rel}


def _without_lowest(rows: list) -> dict:
    """P7 (2026-11-22): the contour correlation again without the quietest measured section, and without every section of
    the lowest designed energy (P5 suspected the stop-time sections carried it). Information only: the verdict stays rho."""
    out = {"spearman_wo_quietest": None, "quietest": None, "spearman_wo_min_energy": None, "min_energy_dropped": 0}
    if len(rows) < 2:
        return out
    q = min(range(len(rows)), key=lambda i: (float(rows[i][2]), i))
    rest = [r for i, r in enumerate(rows) if i != q]
    out["quietest"] = rows[q]
    if len(rest) >= 3:
        out["spearman_wo_quietest"] = _r(spearman([float(r[1]) for r in rest], [float(r[2]) for r in rest]), 3)
    lo = min(float(r[1]) for r in rows)
    keep = [r for r in rows if float(r[1]) > lo]
    out["min_energy_dropped"] = len(rows) - len(keep)
    if len(keep) >= 3:
        out["spearman_wo_min_energy"] = _r(spearman([float(r[1]) for r in keep], [float(r[2]) for r in keep]), 3)
    return out


def _contour(audit: dict, matrix: dict | None) -> dict:
    out = {"realized": None, "spearman": None, "pairs": [], "basis": "", "spearman_wo_quietest": None, "quietest": None,
           "spearman_wo_min_energy": None, "min_energy_dropped": 0}
    if not matrix:
        out["basis"] = "没有可用的段落矩阵，没有逐段的设计能量"
        return out
    msecs = list(matrix.get("sections") or [])
    if not any(s.get("energy") is not None for s in msecs):
        out["basis"] = "段落矩阵没写 energy"
        return out
    items = (audit.get("sections") or {}).get("items") or []
    if not items:
        out["basis"] = "审计没有段落（project.json 没有 sections：先 transcribe 或手填），没法逐段对"
        return out
    import atoms_matrix as AM  # noqa: PLC0415

    pairs, only_m, only_a = AM.match_sections(msecs, [u.get("name") or "" for u in items])
    rows = [[msecs[i]["name"], msecs[i]["energy"], items[j]["lufs"]] for i, j in pairs
            if msecs[i].get("energy") is not None and items[j].get("lufs") is not None]
    out["pairs"] = rows
    tail = []
    if only_m:
        tail.append(f"矩阵里 {len(only_m)} 段对不上审计段落")
    if only_a:
        tail.append(f"审计里 {len(only_a)} 段对不上矩阵")
    tail = ("；" + "，".join(tail)) if tail else ""
    if len(rows) < MIN_CONTOUR_PAIRS:
        out["basis"] = f"只有 {len(rows)} 段对得上（矩阵和 project.json 的段落名要一样），少于 {MIN_CONTOUR_PAIRS} 段不判{tail}"
        return out
    e = [float(r[1]) for r in rows]
    lu = [float(r[2]) for r in rows]
    if max(e) == min(e):
        rng = max(lu) - min(lu)
        out["realized"] = rng < FLAT_LU
        out["basis"] = (f"矩阵能量全是 {e[0]:g}（平直设计），实测 {len(rows)} 段响度极差 {rng:.1f} LU"
                        f"{'，算平直' if out['realized'] else f'，超过 {FLAT_LU:g} LU，不平直'}{tail}")
        return out
    rho = spearman(e, lu)
    out["spearman"] = _r(rho, 3)
    out.update(_without_lowest(rows))
    if rho is None:
        out["basis"] = f"实测段落响度全一样，没法排序{tail}"
        return out
    out["realized"] = True if rho >= SPEARMAN_OK else (False if rho <= SPEARMAN_BAD else None)
    verdict = {True: "实现了", False: "没实现", None: "说不清，要听"}[out["realized"]]
    out["basis"] = (f"{len(rows)} 段矩阵能量和实测 LUFS 的排序相关 {rho:.2f}（≥{SPEARMAN_OK:g} 实现，≤{SPEARMAN_BAD:g} 没实现）：{verdict}{tail}")
    return out


def _flag_evidence(audit: dict, fid: str) -> str:
    if fid == "A1":
        ar = audit.get("arrangement") or {}
        unit = "段落" if ar.get("units") == "sections" else "等分段"
        return f"相邻{unit}的编制变了 {ar.get('changes')} 次" if ar.get("changes") is not None else ""
    if fid == "A2":
        return f"能量包络有 {len((audit.get('energy') or {}).get('drops') or [])} 处 ≥3 dB 的谷"
    if fid == "A4":
        return f"副歌 {(audit.get('chorus_similarity') or {}).get('n')} 遍"
    return ""


def _flag_item(audit: dict, fid: str, invert: bool = False) -> tuple[bool | None, str]:
    """A1 / A2 / A4 as an atom check: the flag not raised = honoured (invert: the flag raised = honoured)."""
    f = _flag(audit, fid)
    v = f.get("flagged")
    ev = _flag_evidence(audit, fid)
    basis = f"{fid} {'出现' if v else ('未出现' if v is False else '没判出来')}（{f.get('basis') or '无记录'}{('，' + ev) if ev else ''}）"
    if v is None:
        return None, basis
    return (bool(v) if invert else not v), basis


def _has_channel(atom: dict, locked: bool) -> bool:
    s = atom.get("suno") or {}
    c = str(s.get("control") or "none").lower()
    return c in ("strong", "request") or (c == "weak" and locked) or bool(s.get("tag"))


# ============================================================== P7: brightness, width, vocal band (calibrating, INFO_ONLY)
def _wmean(rows: list, key: str) -> float | None:
    """Duration-weighted mean of one measure over measured rows (None when no row has it)."""
    vals = [(float(r[key]), max(float(r["end_s"]) - float(r["start_s"]), 0.0)) for r in rows if r.get(key) is not None]
    tot = sum(w for _, w in vals)
    return sum(v * w for v, w in vals) / tot if vals and tot > 0 else None


def _placement(aid: str, matrix: dict | None, meas: dict) -> tuple[str, list, list, str]:
    """Where an atom sounds, as (matrix section or None, measured row) pairs: ('song', all rows, [], why) when there is no
    matrix or the atom is in every section; ('sections', rows in, rows out, where) for matched audit sections; ('none', ...)
    when the atom cannot be placed on the measured units (no sections in project.json, or names that do not line up)."""
    rows = list(meas.get("per_unit") or [])
    secs = list((matrix or {}).get("sections") or [])
    import atoms_matrix as AM  # noqa: PLC0415

    m2a = dict(AM.match_sections(secs, [str(r.get("name") or "") for r in rows])[0]) if secs and meas.get("units") == "sections" else {}
    a2m = {j: secs[i] for i, j in m2a.items()}
    if not secs:
        return "song", [(None, r) for r in rows], [], "没有段落矩阵，按全曲"
    on = [i for i, s in enumerate(secs) if aid in s["active"]]
    if len(on) == len(secs):
        return "song", [(a2m.get(j), r) for j, r in enumerate(rows)], [], "每段都在，按全曲"
    if meas.get("units") != "sections":
        return "none", [], [], "这个原子只在部分段落，审计却没有段落（project.json 没有 sections），对不上"
    rin = [(secs[i], rows[m2a[i]]) for i in on if i in m2a]
    rout = [(secs[i], rows[m2a[i]]) for i in range(len(secs)) if i not in on and i in m2a]
    if not rin:
        return "none", [], [], "矩阵里这几段和审计段落的名字对不上"
    names = [str(r.get("name")) for _s, r in rin]
    return "sections", rin, rout, "在 " + "、".join(names[:4]) + ("…" if len(names) > 4 else "")


def _abs_verdict(v: float | None, lo: float, hi: float, want_high: bool) -> bool | None:
    """want_high: the atom expects ≥ hi (bright, wide); else ≤ lo (dark, narrow). Between the two = None."""
    if v is None:
        return None
    if want_high:
        return True if v >= hi else (False if v <= lo else None)
    return True if v <= lo else (False if v >= hi else None)


def _rel_verdict(d: float | None, rel: float, want_high: bool) -> bool | None:
    """d = the atom's sections minus the rest of the song: at least rel the right way = True, the wrong way or level = False."""
    if d is None:
        return None
    s = d if want_high else -d
    return True if s >= rel else (False if s <= 0 else None)


def _combine(absolute: bool | None, relative: bool | None) -> bool | None:
    """A section-only atom: clearly set apart from the rest counts; not set apart counts against it unless its sections
    already have the quality outright (then it is unclear); with no relative verdict the absolute one decides."""
    if relative is True:
        return True
    if relative is False:
        return None if absolute is True else False
    return absolute


def _level_item(rows_in: list, rows_out: list, scope: str, overall: dict, key: str, lo: float, hi: float, rel: float,
                want_high: bool, unit: str, words: tuple[str, str]) -> tuple[bool | None, str]:
    """Brightness or width for one atom: absolute against lo / hi, and for a section-only atom also against the other sections."""
    v = overall.get(key) if scope == "song" else _wmean([r for _s, r in rows_in], key)
    if v is None:
        return None, f"没有这项测量（{key}：单声道文件或段落太短）"
    low_w, high_w = words
    absolute = _abs_verdict(v, lo, hi, want_high)
    basis = f"{'全曲' if scope != 'sections' else '这几段'} {v:.1f}{unit}（≤{lo:g} {low_w}、≥{hi:g} {high_w}，中间说不清）"
    if scope != "sections":
        return absolute, basis
    vo = _wmean([r for _s, r in rows_out], key)
    if vo is None:
        return absolute, basis
    d = v - vo
    relative = _rel_verdict(d, rel, want_high)
    return _combine(absolute, relative), basis + f"；比其余段{'高' if d >= 0 else '低'} {abs(d):.1f}{unit}（{'高' if want_high else '低'} ≥{rel:g} 算拉开）"


def _chorus_rows(pairs: list) -> tuple[list, list]:
    import atoms_matrix as AM  # noqa: PLC0415

    def is_ch(s, r):
        return (s["kind"] if s else AM.section_kind(r.get("name"))) == "chorus"
    return [p for p in pairs if is_ch(*p)], [p for p in pairs if not is_ch(*p)]


def _width_item(aid: str, kind: str, meas: dict, placement: tuple) -> tuple[bool | None, str]:
    scope, rin, rout, where = placement
    overall = meas.get("overall") or {}
    key = "side_mid_hp_db"
    if not any(r.get(key) is not None for r in meas.get("per_unit") or []) and overall.get(key) is None:
        return None, "没有立体声测量（单声道文件，或段落太短）"
    if kind in ("wide", "narrow"):
        res, basis = _level_item(rin, rout, scope, overall, key, WIDTH_NARROW_MAX, WIDTH_WIDE_MIN, WIDTH_REL_DB,
                                 kind == "wide", " dB", ("窄", "宽"))
        return res, f"侧/中能量比（{WIDTH_HP_HZ:g} Hz 以上）：{basis}；{where}"
    if kind == "chorus_wider":
        pool = rin if scope == "sections" else rin + rout
        ch, other = _chorus_rows(pool)
        if scope == "sections":
            other += rout
        a, b = _wmean([r for _s, r in ch], key), _wmean([r for _s, r in other], key)
        if not ch or not other or a is None or b is None:
            return None, f"找不到有宽度测量的副歌和别的段来比（{where}）"
        d = a - b
        return _rel_verdict(d, WIDTH_REL_DB, True), (f"副歌 {len(ch)} 段的侧/中 {a:.1f} dB，比其余 {len(other)} 段{'宽' if d >= 0 else '窄'} "
                                                     f"{abs(d):.1f} dB（宽 ≥{WIDTH_REL_DB:g} 算拉开；Suno 的副歌本来就宽约 4 dB）")
    if kind == "widening":
        rows = sorted((r for r in meas.get("per_unit") or [] if r.get(key) is not None), key=lambda r: float(r["start_s"]))
        if len(rows) < 2:
            return None, "有宽度测量的单元少于两个"
        half = len(rows) // 2
        early, late = rows[:half], rows[len(rows) - half:]
        a, b = _wmean(late, key), _wmean(early, key)
        if a is None or b is None:
            return None, "前半或后半没有宽度测量"
        d = a - b
        return _rel_verdict(d, WIDTH_REL_DB, True), (f"后半 {len(late)} 个单元的侧/中 {a:.1f} dB，比前半 {len(early)} 个 {b:.1f} dB "
                                                     f"{'宽' if d >= 0 else '窄'} {abs(d):.1f} dB（宽 ≥{WIDTH_REL_DB:g} 算由窄到宽）")
    perc = {r: w for r, w in (meas.get("stems_width") or {}).items() if "perc" in r and w}
    if not perc:
        return None, "没有打击乐分轨（或它几乎无声），测不了打击乐铺没铺开"
    role, w = next(iter(sorted(perc.items())))
    v = w.get(key)
    return _abs_verdict(v, WIDTH_NARROW_MAX, WIDTH_WIDE_MIN, True), (
        f"{role} 分轨的侧/中能量比（{WIDTH_HP_HZ:g} Hz 以上）{v:.1f} dB（≥{WIDTH_WIDE_MIN:g} 宽、≤{WIDTH_NARROW_MAX:g} 窄）" if v is not None
        else f"{role} 分轨没有宽度测量")


def _vocal_band_item(aid: str, claim: str, meas: dict, placement: tuple, atoms: dict, used: list, vocal_song: bool) -> tuple[bool | None, str]:
    import atoms_matrix as AM  # noqa: PLC0415

    scope, rin, _rout, where = placement
    if not meas.get("vocal_stem"):
        return None, "没有人声分轨，测不了人声频带让没让（审计按人声分轨算）"
    sung = [(s, r) for s, r in rin if r.get("vocal_active") and (s is None or AM.sung(s, vocal_song))]
    if not sung:
        return None, f"这几段没有人声在唱（{where}）"
    bad = [r for _s, r in sung if r.get("stem_share") is not None and float(r["stem_share"]) > VB_SHARE_VALID_MAX]
    if bad:
        return None, (f"人声分轨在 {len(bad)} 段里比整曲的人声频带还响（最高 {max(float(r['stem_share']) for r in bad):.2f}），"
                      "分轨和这条整曲对不上（换过人声或分轨漂移），不判")
    occ = {x for x in used if x != aid and ((atoms.get(x) or {}).get("claims") or {}).get("mid_vocal") == "occupies"}
    dropped = 0
    if claim != "occupies":                   # a section where another atom occupies the band says nothing about this one
        keep = [(s, r) for s, r in sung if not (occ & set((s or {}).get("active") or (used if s is None else [])))]
        dropped = len(sung) - len(keep)
        if not keep:
            clash = sorted({x for s, _r in sung for x in ((s or {}).get("active") or (used if s is None else [])) if x in occ})
            return None, f"有人声的段里都还有占人声频带的原子（{'、'.join(clash[:3])}），看不出它自己让没让"
        sung = keep
    rows = [r for _s, r in sung]
    tail = f"有人声的 {len(rows)} 段" + (f"（去掉了同段有占频带原子的 {dropped} 段）" if dropped else "") + f"，{where}"
    if claim == "gaps-only":
        v = _wmean(rows, "gap_fill_db")
        if v is None:
            return None, f"人声几乎没停，或段落太短，比不了停顿处；{tail}"
        return (True if v >= VB_GAP_FILL_DB else (False if v <= 0 else None)), (
            f"人声停顿处伴奏的带内能量比在唱时{'高' if v >= 0 else '低'} {abs(v):.1f} dB（≥{VB_GAP_FILL_DB:g} 算只在空隙里，≤0 算没有）；{tail}")
    v = _wmean(rows, "stem_share")
    if v is None:
        return None, f"人声分轨和整曲的采样率不同，没有人声频带占比；{tail}"
    res = _abs_verdict(v, VB_OCCUPY_MAX, VB_YIELD_MIN, claim == "yields")
    return res, f"人声分轨占人声频带能量 {v:.2f}（≥{VB_YIELD_MIN:g} 伴奏让开、≤{VB_OCCUPY_MAX:g} 伴奏占着，中间说不清）；{tail}"


def calibrating_checks(audit: dict, matrix: dict | None, used: list, atoms: dict, rules: dict, vocal_song: bool) -> list[tuple]:
    """P7 (2026-11-22): [(atom, check kind, result, basis)] for brightness, width and vocal band. Information only (INFO_ONLY)."""
    import atoms_matrix as AM  # noqa: PLC0415

    meas = audit.get("atom_measures")
    out: list[tuple] = []
    bright = AM.af_set(rules, "audit_brightness", atoms)
    widths = {k: AM.af_set(rules, f"audit_width_{k}", atoms) for k in ("wide", "narrow", "chorus_wider", "widening", "percussion")}
    vband = AM.af_set(rules, "audit_mid_vocal", atoms)
    for x in used:
        cl = (atoms.get(x) or {}).get("claims") or {}
        kinds = []
        if x in bright and cl.get("brightness") in ("dark", "bright"):
            kinds.append(("bright", cl["brightness"]))
        kinds += [("width", k) for k, ids in widths.items() if x in ids]
        if x in vband and vocal_song and cl.get("mid_vocal") in ("occupies", "yields", "gaps-only"):
            kinds.append(("vocal_band", cl["mid_vocal"]))
        for check, how in kinds:
            if not isinstance(meas, dict):
                out.append((x, check, None, "audit.json 里没有 atom_measures（开关打开前跑的审计，或测量没跑成）：重跑 sp.py audit"))
                continue
            place = _placement(x, matrix, meas)
            if place[0] == "none":
                out.append((x, check, None, place[3]))
            elif check == "bright":
                res, basis = _level_item(place[1], place[2], place[0], meas.get("overall") or {}, "hf_share_db", BRIGHT_DARK_MAX,
                                         BRIGHT_BRIGHT_MIN, BRIGHT_REL_DB, how == "bright", " dB", ("暗", "亮"))
                out.append((x, check, res, f"设计 {how}；高频占比（{BRIGHT_HF_HZ:g} Hz 以上）：{basis}；{place[3]}"))
            elif check == "width":
                out.append((x, check, *_width_item(x, how, meas, place)))
            else:
                res, basis = _vocal_band_item(x, how, meas, place, atoms, used, vocal_song)
                out.append((x, check, res, f"设计 {how}；{basis}"))
    return out


def atom_checks(audit: dict, project, stems_dir=None) -> dict | None:
    """The atom layer of one audit. None when the switch is off for the project or there is no recipe."""
    if not project or not active(project):
        return None
    import atoms_matrix as AM  # noqa: PLC0415

    project = Path(project)
    recipe, rprobs = AM.load_recipe(project)
    if recipe is None:
        return None
    atoms = _library()
    notes = list(rprobs)
    matrix, mpath, mprobs = _matrix(project, recipe)
    notes += mprobs
    if matrix:
        used = list(matrix.get("used") or [])
        if matrix.get("unplaced"):
            notes.append(f"配方里有 {len(matrix['unplaced'])} 个原子没放进矩阵，按矩阵算：{matrix['unplaced'][:6]}")
    else:
        used = [x for x in recipe.get("atoms") or [] if x in atoms]
        notes.append("没有可用的段落矩阵：只按配方的原子核对（能量轮廓不判）")
    rules = _rules()
    subtract = AM.af_set(rules, "subtract", atoms)
    chorus_var = {x for x in AM.af_set(rules, "chorus_variation", atoms) if x[0] != "L"}   # a lyric atom is not an audio flag
    locked = set(recipe.get("locks") or []) | set(recipe.get("anchors") or [])
    decl = design_targets(project, matrix, recipe)
    items: list[dict] = []

    def add(aid, kind, result, basis):
        items.append({"atom": aid, "check": CHECK[kind], "result": result, "basis": basis, "source": "audit",
                      "evidence": CHECK[kind] not in NOT_EVIDENCE and aid in atoms})

    # tempo: the matrix (or card) declares one, or an R.tempo atom asks for a band
    tempo_atoms = [x for x in used if x.startswith("R.tempo.")]
    if tempo_atoms or decl.get("tempo") is not None or decl.get("free_tempo"):
        res, basis, extra = _tempo_item(audit, decl, used, atoms)
        decl["tempo_match"] = extra.get("match")
        for x in tempo_atoms or ["tempo"]:
            add(x, "tempo", res, basis)
    # key / mode
    key_atoms = [x for x in used if x in ("H.mode.major", "H.mode.minor")]
    mmode = str((matrix or {}).get("mode") or "").lower()
    if key_atoms or mmode in ("major", "minor"):
        dk, dsrc = _declared_key(project, matrix, used, recipe)
        sent, how = key_sent(project, matrix, recipe)              # P7f (review M2): only what Suno was given counts
        if sent == "mode" and dk and dk.split()[-1].lower() in ("major", "minor"):
            dk, dsrc = dk.split()[-1].lower(), f"{dsrc}；{how}"
        res, basis, extra = _key_item(audit, dk, dsrc)
        decl["key"], decl["key_source"], decl["key_relation"] = dk, dsrc, extra.get("relation")
        decl["key_sent"] = sent is not None
        for x in key_atoms or ["key"]:
            add(x, "key" if sent else "key_info", res, basis if sent else f"{basis}；{how}")
    # energy contour (matrix energies vs measured section loudness)
    contour = _contour(audit, matrix)
    for x in [x for x in used if x.startswith("E.contour.")]:
        add(x, "contour", contour["realized"], contour["basis"])
    # absence atoms: stems (P7f, review M1: only the sections the atom is in, the whole song when it is global)
    for aid, kind, match in (("R.perc.drumless", "drumless", lambda r: "drum" in r),
                             ("R.perc.beatless", "beatless", lambda r: "drum" in r or "perc" in r)):
        if aid not in used:
            continue
        scope, where = _absence_units(aid, audit, matrix)
        if scope is not None and not scope:
            add(aid, kind, None, where)
            continue
        res, basis = _stem_presence(audit, match, stems_dir, only=scope)
        add(aid, kind, res, basis if scope is None else f"{where}；{basis}")
    if recipe.get("vocal") is False:
        res, basis = _stem_presence(audit, lambda r: "vocal" in r, stems_dir, placeholder_ok=True)
        add("instrumental", "instrumental", res, basis)
    # subtract, entry and chorus-variation atoms: the existing A1 / A2 / A4 measurements
    def wants(x: str) -> str | None:
        """Which flag an atom asks for: A2 for a contour with a dip, A1 for subtracting or entering, else None."""
        if x in ABSENCE or x == "X.entry.identical-choruses":
            return None
        if x in DIP_CONTOURS or (x in subtract and x.startswith("E.contour.")):
            return "A2"
        if x in subtract or x.startswith("X.entry."):
            return "A1"
        return None

    for x in used:
        if x == "X.entry.identical-choruses":                  # designed to repeat: A4 raised is what it asked for
            res, basis = _flag_item(audit, "A4", invert=True)
            add(x, "A4same", res, basis)
        elif wants(x):
            fid = wants(x)
            res, basis = _flag_item(audit, fid)
            add(x, fid, res, basis)
        if x in chorus_var:
            res, basis = _flag_item(audit, "A4")
            add(x, "A4", res, basis)
    # P7 (2026-11-22): brightness, width, vocal band from audit.json "atom_measures"; calibrating, information only
    for x, kind, res, basis in calibrating_checks(audit, matrix, used, atoms, rules, recipe.get("vocal") is not False):
        add(x, kind, res, basis)

    # an INFO_ONLY result does not take the atom out of the listening sheet: the answer is what calibrates it (P7)
    decided = {i["atom"] for i in items if i["result"] is not None and i["check"] not in INFO_ONLY}
    listen = [x for x in used if x not in decided and x in atoms and _has_channel(atoms[x], x in locked)]
    asked = {                                                  # the same atoms that got an item above (review #2)
        "A1": any(wants(x) == "A1" for x in used),
        "A2": any(wants(x) == "A2" for x in used),
        "A4": any(x in chorus_var for x in used),
    }
    return {"recipe": str(project / "02_brief" / AM.RECIPE_NAME), "matrix": str(mpath) if (matrix and mpath) else None,
            "items": items, "energy_contour": contour, "listen": listen, "asked": asked,
            "used": used, "declared": decl, "notes": notes}


# ============================================================== compliance helpers (form_audit, scorecard)
def compliance_items(block: dict) -> dict[str, bool | None]:
    """One result per distinct check that compliance does not already count under bpm_ok / key_ok / energy_contour_ok,
    leaving out the calibrating INFO_ONLY checks (P7)."""
    seen: dict[str, list] = {}
    for it in block.get("items") or []:
        if it["check"] not in COMPLIANCE_OWN and it["check"] not in INFO_ONLY and it["check"] != CHECK["key_info"]:
            # P7: calibrating checks are not counted; P7f: neither is a key Suno was never given
            seen.setdefault(it["check"], []).append(it["result"])
    # several atoms behind one check share one measurement: False if any is False, True if any is True, else None
    return {c: (False if False in rs else (True if True in rs else None)) for c, rs in seen.items()}


def own_result(block: dict, check_kind: str):
    """The result of the tempo / key check (first item), or the string 'absent' when the check did not run."""
    name = CHECK[check_kind]
    hit = [i for i in block.get("items") or [] if i["check"] == name]
    return hit[0]["result"] if hit else "absent"


# ============================================================== rendering
def render_lines(block: dict) -> list[str]:
    yn = {True: "是", False: "否", None: "—"}
    ec = block.get("energy_contour") or {}
    lines = ["", "## 原子兑现（开关 atoms 打开时）", f"- 配方: `{block.get('recipe')}`；段落矩阵: `{block.get('matrix') or '没有可用的'}`",
             f"- 能量轮廓: {yn[ec.get('realized')]}（{ec.get('basis')}）",
             f"- 配方要求: A1 {yn[block['asked'].get('A1')]}，A2 {yn[block['asked'].get('A2')]}，A4 {yn[block['asked'].get('A4')]}"
             f"（没要求的旗标只作信息，不进极致线）"]
    if ec.get("spearman") is not None:
        q = ec.get("quietest") or [None, None, None]
        lines.append(f"- 能量轮廓（P7 校准用，只作信息）: 去掉最安静的一段（{q[0]}，{q[2]} LUFS）后排序相关 "
                     f"{ec.get('spearman_wo_quietest') if ec.get('spearman_wo_quietest') is not None else '—'}；"
                     f"去掉设计能量最低的 {ec.get('min_energy_dropped')} 段后 "
                     f"{ec.get('spearman_wo_min_energy') if ec.get('spearman_wo_min_energy') is not None else '—'}")
    if block.get("items"):
        lines += ["", "| 原子 | 核对 | 结果 | 依据 |", "|---|---|---|---|"]
        lines += [f"| {i['atom']} | {i['check']} | {yn[i['result']]} | {str(i['basis']).replace('|', '/')} |" for i in block["items"]]
        if any(i["check"] in INFO_ONLY for i in block["items"]):
            lines += ["", "标“校准中”的几项（明暗、宽度、人声频带）只作信息：不算照做率、不当原子证据，这些原子照样出听题；"
                          "阈值是 P7 暂定，试点拿听题答案校准。"]
    lines += ["", f"要听的原子（{len(block.get('listen') or [])} 个，用 sp.py atoms evidence sheet 出听题，A 听到了 / B 弱 / C 没有）: "
              + ("、".join(block.get("listen") or []) or "无")]
    for n in block.get("notes") or []:
        lines.append(f"- 注: {n}")
    return lines


def render_measures(meas: dict) -> list[str]:
    """P7: the per-unit numbers behind the calibrating checks (audit.md; switch on only)."""
    def f(v, n=1):
        return "—" if v is None else f"{float(v):.{n}f}"

    ov = meas.get("overall") or {}
    unit = "段落" if meas.get("units") == "sections" else "8 等分段"
    lines = ["", f"## 明暗、宽度、人声频带的测量（P7 校准中，按{unit}）",
             f"- 全曲：高频占比 {f(ov.get('hf_share_db'))} dB，频谱倾斜 {f(ov.get('tilt_db_oct'), 2)} dB/oct，谱质心 {f(ov.get('centroid_hz'), 0)} Hz；"
             f"侧/中 {f(ov.get('side_mid_hp_db'))} dB（{WIDTH_HP_HZ:g} Hz 以上；全频带 {f(ov.get('side_mid_db'))}），左右相关 {f(ov.get('corr'), 3)}",
             "", f"| {unit} | 起点 s | 高频占比 dB | 倾斜 dB/oct | 侧/中 dB | 左右相关 | 人声占人声频带 | 停顿处伴奏 dB |",
             "|---|---|---|---|---|---|---|---|"]
    for r in meas.get("per_unit") or []:
        lines.append(f"| {r.get('name')} | {r.get('start_s')} | {f(r.get('hf_share_db'))} | {f(r.get('tilt_db_oct'), 2)} | "
                     f"{f(r.get('side_mid_hp_db'))} | {f(r.get('corr'), 3)} | {f(r.get('stem_share'), 2)} | {f(r.get('gap_fill_db'))} |")
    sw = meas.get("stems_width") or {}
    if sw:
        lines.append("")
        lines.append("分轨宽度（侧/中 dB）：" + "，".join(f"{k} {f(v.get('side_mid_hp_db'))}" for k, v in sorted(sw.items())))
    return lines


def summary_line(block: dict) -> str:
    main = [i for i in block.get("items") or [] if i["check"] not in INFO_ONLY]
    cal = [i["result"] for i in block.get("items") or [] if i["check"] in INFO_ONLY]
    rs = [i["result"] for i in main]
    ec = (block.get("energy_contour") or {}).get("realized")
    asked = [k for k, v in (block.get("asked") or {}).items() if v]
    return (f"原子兑现: 自动 {len(rs)} 项（是 {rs.count(True)}、否 {rs.count(False)}、待听 {rs.count(None)}），"
            f"能量轮廓 {'实现' if ec else ('没实现' if ec is False else '说不清')}，要听的原子 {len(block.get('listen') or [])} 个；"
            f"配方要求的旗标 {'、'.join(asked) or '无'}"
            + (f"；校准中 {len(cal)} 项只作信息（是 {cal.count(True)}、否 {cal.count(False)}、说不清 {cal.count(None)}）" if cal else ""))
