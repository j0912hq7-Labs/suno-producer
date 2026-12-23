"""评分卡预填（r2 建议 2.4 第 2 条）：把 audit.json 与 qc-report 里能找到依据的“自动”项填进 templates/scorecard.md。

用法:
  sp.py scorecard <项目目录或歌名> [--take 名] [--out 文件]

读:
  项目里最新的 audit.json（form_audit 写的，01_analysis\\ 或 08_delivery\\06_reports\\ 等处，_archive 除外；
    给了 --take 时优先 wav 名对得上的那份）
  项目里的 *_qc-report.json（qc_gate 写的）：选曲用的那份（--pre-master，响度项为 NA）给速度、时长、单声道折叠、
    削波、静音；母带那份（finish 的 <歌名>_main）给母带后真峰值与极致线的技术一行
  project.json（流派模板 id、selected_take）；流派模板的 qc.bpm / qc.duration_s 作区间
写:
  默认 <项目>\\08_delivery\\scorecard-filled.md（没有 08_delivery 就写 <项目>\\01_analysis\\scorecard-filled.md）

每格写“分数（依据数值）”。找不到依据的格写“无数据（原因）”，不编；标“听”的项、五道听题、盲听清单一律留空给用户答。
只读项目数据，只写这一个输出文件。分数规则（如“只有半速 / 倍速候选落在区间记 1”）是待确认假设，和评分卡其他阈值一样。

开关 atoms 打开时（原子化升级 P5）用 templates/scorecard-atoms.md（评分卡 v2）：速度比本首声明的 BPM（段落矩阵 tempo，
没有就用卡里唯一的 BPM）±3% = 2、半速 / 倍速 = 1；时长比卡里的 Target length（±15% = 2、±30% = 1，模板区间只作信息）；
首个副歌、人声与伴奏平衡只作信息；段落对比看 audit 原子层的能量轮廓；A1、A4 和旗标一行只在配方要求时计分；
时长否决只看截断和短于 30 秒。audit.json 是开关打开前跑的时，原子层按它的数据在这里补算。
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import DEFAULT_QC, TEMPLATES_DIR, load_genre, now_iso, read_json, resolve_project  # noqa: E402

HEADER_NOTE = "> 自动项已预填，听的项由用户答。"
STRONG = ("A1", "A2", "A4")
CHORUS_RE = re.compile(r"chorus|副歌|후렴|サビ|hook", re.I)
NOT_CHORUS_RE = re.compile(r"pre[-\s]?chorus|post[-\s]?chorus|预副歌|預副歌|프리", re.I)
VOCAL_BAL_LU = (-1.0, 3.0)      # 评分卡原文：副歌人声与伴奏 −1 到 +3 LU
FIRST_CHORUS_MAX_S = 50.0       # 评分卡原文：首个副歌 ≤ 0:50（流行）


# ============================================================== 找文件
def _not_archived(p: Path, project: Path) -> bool:
    return "_archive" not in p.relative_to(project).parts


def _take_stem(name: str | None) -> str:
    return Path(name).stem.lower() if name else ""


def find_audit(project: Path, take: str | None) -> tuple[dict | None, Path | None]:
    files = [p for p in project.rglob("audit.json") if _not_archived(p, project)]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    docs = []
    for f in files:
        try:
            d = read_json(f, None)
        except Exception:  # noqa: BLE001  坏文件跳过
            continue
        if isinstance(d, dict) and d.get("tool") == "form_audit":
            docs.append((d, f))
    if not docs:
        return None, None
    if take:
        t = _take_stem(take)
        hit = [x for x in docs if _take_stem(Path(x[0].get("wav") or "").name) == t]
        if hit:
            return hit[0]
    return docs[0]


def _is_premaster(rep: dict) -> bool:
    return any(c.get("name") == "integrated_loudness" and c.get("status") == "NA" for c in rep.get("checks") or [])


def find_qc(project: Path, take: str | None) -> tuple[tuple[dict, Path] | None, tuple[dict, Path] | None]:
    """返回 (选曲 / 整曲用的报告, 母带报告)。伴奏版报告不用。"""
    files = [p for p in project.rglob("*_qc-report.json") if _not_archived(p, project)]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    reps = []
    for f in files:
        try:
            r = read_json(f, None)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(r, dict) or "checks" not in r:
            continue
        if str(r.get("label", "")).endswith("_instrumental"):
            continue
        reps.append((r, f))
    if not reps:
        return None, None
    t = _take_stem(take)

    def matches(r):
        if not t:
            return False
        return _take_stem(Path(str((r.get("analysis") or {}).get("path") or "")).name) == t or str(r.get("label", "")).lower() == t

    pre = [x for x in reps if _is_premaster(x[0])]
    mst = [x for x in reps if not _is_premaster(x[0])]
    take_rep = next((x for x in pre if matches(x[0])), None) or (pre[0] if pre else None) or (mst[0] if mst else None)
    master_rep = mst[0] if mst else None
    return take_rep, master_rep


def _checks(rep: dict | None) -> dict:
    return {c["name"]: c for c in (rep or {}).get("checks") or [] if isinstance(c, dict) and "name" in c}


def _genre(project_json: dict, qc_rep: dict | None) -> dict | None:
    gid = project_json.get("genre_template") or (qc_rep or {}).get("genre_template")
    if not gid or gid == "default":
        return None
    try:
        return load_genre(gid)
    except SystemExit:
        return None
    except Exception:  # noqa: BLE001  PyYAML 缺失等
        return None


# ============================================================== 小工具
def _fmt(v, n=1):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{n}f}"
    return str(v)


def _signed(v, n=1):
    return "—" if v is None else f"{v:+.{n}f}"


def _mmss(s) -> str:
    s = float(s)
    return f"{int(s // 60)}:{int(round(s % 60)):02d}"


def cell(score, basis: str) -> str:
    return f"{score}（{basis}）".replace("|", "/")


def nodata(why: str) -> str:
    return f"无数据（{why}）".replace("|", "/")


def _flag(audit: dict, fid: str) -> dict | None:
    return next((f for f in audit.get("ai_default_flags") or [] if f.get("id") == fid), None)


# ============================================================== 各格
def fill_tempo(audit, qc_take, genre) -> str:
    rng = None
    if genre:
        rng = (genre.get("qc") or {}).get("bpm") or genre.get("bpm_range")
    t = (audit or {}).get("tempo") or {}
    bpm = t.get("bpm_refined") or t.get("bpm_est")
    cands = [c for c in (t.get("candidates") or []) if c]
    src = "audit"
    if bpm is None and qc_take:
        m = (qc_take.get("analysis") or {}).get("musical") or {}
        bpm, cands, src = m.get("bpm_est"), [c for c in (m.get("bpm_candidates") or []) if c], "qc"
    if bpm is None:
        return nodata("audit / qc 里都没有速度估计")
    if not rng or len(rng) != 2:
        return nodata(f"估计 {_fmt(bpm)} BPM，但流派模板没设 BPM 区间")
    lo, hi = float(rng[0]), float(rng[1])
    extra = ""
    if t.get("declared_bpm"):
        extra = f"；声明 {t.get('declared_bpm')} → {t.get('bpm_match')}"
    if t.get("ambiguous"):
        extra += "；半速/倍速有歧义"
    if lo <= float(bpm) <= hi:
        return cell(2, f"{src} 估计 {_fmt(bpm)} BPM，区间 {lo:g}–{hi:g}{extra}")
    if any(lo <= float(c) <= hi for c in cands):
        return cell(1, f"{src} 估计 {_fmt(bpm)} BPM 不在 {lo:g}–{hi:g}，半速/倍速候选 {cands} 在区间内，听一下拍感{extra}")
    return cell(0, f"{src} 估计 {_fmt(bpm)} BPM，候选 {cands} 都不在 {lo:g}–{hi:g}；估计不可靠，听后可改{extra}")


def fill_duration(audit, qc_take, genre) -> str:
    c = _checks(qc_take).get("duration")
    if c and c.get("status") in ("PASS", "FAIL"):
        return cell(2 if c["status"] == "PASS" else 0, f"qc 实测 {_fmt(c.get('value'))} s（{_mmss(c['value'])}），要求 {c.get('limit')}")
    d = (audit or {}).get("duration_s")
    if d is None:
        return nodata("没有 qc 报告，audit 也没有时长")
    lo, hi = ((genre or {}).get("qc") or {}).get("duration_s") or DEFAULT_QC["duration_s"]
    ok = float(lo) <= float(d) <= float(hi)
    return cell(2 if ok else 0, f"audit 时长 {_fmt(d)} s（{_mmss(d)}），区间 {lo:g}–{hi:g} s{'' if genre else '（通用默认区间）'}")


def fill_section_contrast(audit) -> str:
    if not audit:
        return nodata("没有 audit.json")
    sec = audit.get("sections") or {}
    items = sec.get("items") or []
    en = audit.get("energy") or {}
    arc = f"能量弧 {en.get('shape')}，8 段极差 {_fmt(en.get('range_lu'))} LU"
    if not items:
        return f"待听（事实：没有 sections，先 transcribe；{arc}）"
    steps = "、".join(f"{u.get('name')} {_signed(u.get('step_lu'))}" for u in items[:10])
    if len(items) > 10:
        steps += "…"
    cmv = sec.get("chorus_minus_verse_lu")
    return f"待听（事实：step_lu {steps}；副歌−主歌 {_signed(cmv)} LU；{arc}）".replace("|", "/")


def fill_first_chorus(audit, genre) -> str:
    if not audit:
        return nodata("没有 audit.json")
    sec = audit.get("sections") or {}
    fc = sec.get("first_chorus_s")
    if not sec.get("items"):
        return nodata("没有 sections，先 transcribe 或手填 project.json 的 sections")
    if fc is None:
        return nodata("sections 里没有副歌")
    gid = str((genre or {}).get("id") or "")
    pop = gid.startswith("pop") or "pop" in gid
    if float(fc) <= FIRST_CHORUS_MAX_S:
        return cell(2, f"首个副歌 {_mmss(fc)}（{_fmt(fc)} s）≤ 0:50")
    if pop:
        return cell(0, f"首个副歌 {_mmss(fc)}（{_fmt(fc)} s）> 0:50")
    return f"待判（首个副歌 {_mmss(fc)}，> 0:50；{gid or '这首'} 不是流行，按曲风身份文件判）"


def fill_strong_flag(audit, fid: str) -> str:
    if not audit:
        return nodata("没有 audit.json")
    f = _flag(audit, fid)
    if not f or f.get("flagged") is None:
        return nodata(f"{fid} 没判出来：{(f or {}).get('basis') or '无旗标记录'}")
    ev = f.get("evidence") or {}
    ev_txt = "，".join(f"{k}={v}" for k, v in ev.items()) if ev else ""
    basis = f"{fid} {'出现' if f['flagged'] else '未出现'}；{f.get('basis')}{('；' + ev_txt) if ev_txt else ''}"
    return cell(0 if f["flagged"] else 2, basis + "；另听")


def fill_mono(qc_take) -> str:
    c = _checks(qc_take).get("mono_fold_loss")
    if not c:
        return nodata("没有 qc 报告（先跑 sp.py qc --pre-master）")
    score = {"PASS": 2, "WARN": 1, "FAIL": 0}.get(c.get("status"))
    if score is None:
        return nodata(f"qc 状态 {c.get('status')}")
    corr = ((qc_take.get("analysis") or {}).get("stereo") or {}).get("correlation")
    return cell(score, f"最差频段损失 {c.get('value')}，{c.get('limit')}；相关度 {_fmt(corr, 2)}")


def _chorus_vocal(audit) -> tuple[list, str | None]:
    """([(chorus name, vocal minus backing dB)], reason when there is no data)."""
    if not audit:
        return [], "没有 audit.json"
    vb = audit.get("vocal_band") or {}
    if not vb.get("stem"):
        return [], f"没有人声分轨；整曲人声频带占比 {_fmt(vb.get('overall_mix_ratio'), 2)} 只作参考"
    vals = []
    for u in vb.get("per_unit") or []:
        name = u.get("name") or ""
        v = u.get("vocal_to_mix_db")
        if v is None or not CHORUS_RE.search(name) or NOT_CHORUS_RE.search(name):
            continue
        r = 10 ** (float(v) / 10)
        if 0 < r < 1:
            vals.append((name, 10 * math.log10(r / (1 - r))))
    if not vals:
        return [], "有人声分轨，但没有按段落的副歌数据（先 transcribe 写 sections）"
    return vals, None


def fill_vocal_balance(audit) -> str:
    vals, why = _chorus_vocal(audit)
    if why:
        return nodata(why)
    mean = sum(v for _, v in vals) / len(vals)
    lo, hi = VOCAL_BAL_LU
    detail = "、".join(f"{n} {_signed(v)}" for n, v in vals)
    if lo <= mean <= hi:
        return cell(2, f"副歌人声−伴奏约 {_signed(mean)} dB（{detail}；按 RMS 近似，不是 LU）；要求 {lo:+g} 到 {hi:+g}；另听")
    off = (lo - mean) if mean < lo else (mean - hi)
    return cell(1, f"副歌人声−伴奏约 {_signed(mean)} dB，超出 {lo:+g} 到 {hi:+g} 约 {off:.1f} dB（{detail}；按 RMS 近似），听后可改 0")


def fill_flags(audit) -> str:
    if not audit:
        return nodata("没有 audit.json")
    fl = audit.get("flags")
    if fl is None:
        return nodata("audit 里没有旗标")
    judged = [f.get("id") for f in audit.get("ai_default_flags") or [] if f.get("flagged") is not None]
    unjudged = [f.get("id") for f in audit.get("ai_default_flags") or [] if f.get("flagged") is None]
    tail = f"；已判 {'/'.join(judged) or '无'}" + (f"，未判 {'/'.join(unjudged)}" if unjudged else "")
    strong = [f for f in fl if f in STRONG]
    if strong:
        return cell(0, f"强规则旗标 {'、'.join(strong)} 出现；全部旗标 {'、'.join(fl)}{tail}")
    if not fl:
        return cell(2, f"无旗标{tail}")
    if len(fl) <= 2:
        return cell(1, f"旗标 {'、'.join(fl)}（{len(fl)} 条）{tail}")
    return cell(0, f"旗标 {len(fl)} 条（{'、'.join(fl)}），超过评分卡“1–2 条”的范围{tail}")


def fill_compliance(audit) -> str:
    if not audit:
        return nodata("没有 audit.json")
    c = audit.get("compliance") or {}
    if not c:
        return nodata("audit 里没有照做率")
    items = "，".join(f"{k}={c.get(k)}" for k in ("bpm_ok", "key_ok", "energy_drop_ok", "exit_cues_ok") if k in c)
    if c.get("enough") is False or c.get("rate") is None:
        return f"样本不足（可评估 {c.get('evaluated')} 项，通过 {c.get('passed')}；{items}；不计分）"
    rate = float(c["rate"])
    score = 2 if rate >= 0.8 else (1 if rate >= 0.6 else 0)
    return cell(score, f"照做率 {c.get('passed')}/{c.get('evaluated')} = {rate:.0%}；{items}")


# ============================================================== 原子层（开关 atoms 打开时，评分卡 v2；设计稿 SF-01–SF-06）
def atoms_audit_view(audit: dict | None, project: Path) -> tuple[dict | None, dict | None, str]:
    """(audit as the atom layer sees it, the atom block, note). An audit made before the switch was on gets its atom
    layer computed here from the same numbers (stem checks use the project's 05_stems)."""
    import atoms_audit as AA  # noqa: PLC0415

    if not audit:
        return audit, None, ""
    if audit.get("atoms"):
        return audit, audit["atoms"], ""
    stems = project / "05_stems"
    blk = AA.atom_checks(audit, project, stems if stems.is_dir() else None)
    if blk is None:
        return audit, None, "项目没有原子配方（02_brief/atoms-recipe.yaml），原子层的格按旧数据填"
    import copy  # noqa: PLC0415

    import form_audit  # noqa: PLC0415

    eff = copy.deepcopy(audit)
    form_audit.apply_atoms(eff, blk)
    return eff, blk, "audit.json 是开关打开前跑的：原子层在评分卡里按它的数据补算，重跑 sp.py audit 会写进 audit.json"


def _measured_bpm(audit, qc_take):
    t = (audit or {}).get("tempo") or {}
    bpm = t.get("bpm_refined") or t.get("bpm_est")
    if bpm is None and qc_take:
        return ((qc_take.get("analysis") or {}).get("musical") or {}).get("bpm_est"), "qc"
    return bpm, "audit"


def fill_tempo_atoms(audit, qc_take, design, blk) -> str:
    import atoms_audit as AA  # noqa: PLC0415

    bpm, src = _measured_bpm(audit, qc_take)
    used = (blk or {}).get("used") or []
    match, basis = AA.tempo_verdict(bpm, design, used, AA._library() if used else None)
    if match == "free":
        return f"不评（{basis}）"
    if match is None:
        return nodata(basis if bpm is not None else f"{basis}；audit / qc 里也没有速度估计")
    t = (audit or {}).get("tempo") or {}
    extra = "；半速/倍速有歧义" if t.get("ambiguous") else ""
    score = {"exact": 2, "half_or_double": 1, "miss": 0}[match]
    return cell(score, f"{src} {basis}{extra}" + ("；估计不可靠，听后可改" if score == 0 else ""))


def fill_duration_atoms(audit, qc_take, genre, design) -> str:
    import atoms_audit as AA  # noqa: PLC0415

    c = _checks(qc_take).get("duration")
    d, src = (c.get("value"), "qc 实测") if c and c.get("value") is not None else ((audit or {}).get("duration_s"), "audit 时长")
    if d is None:
        return nodata("没有 qc 报告，audit 也没有时长")
    lo, hi = ((genre or {}).get("qc") or {}).get("duration_s") or DEFAULT_QC["duration_s"]
    info = f"模板区间 {lo:g}–{hi:g} s{'' if genre else '（通用默认）'} 只作信息"
    tgt = design.get("length")
    if not tgt:
        why = f"卡里 Target length “{design['length_raw']}” 读不出来" if design.get("length_raw") else "卡里没写 Target length，矩阵也没写 target_length"
        return nodata(f"{why}；{src} {_fmt(d)} s（{_mmss(d)}），{info}")
    dev = AA.length_deviation(d, tgt)
    lo_t, hi_t = AA.LEN_TOL
    dur = str(design.get("duration_setting") or "").strip().lower()
    if dur in ("", "auto"):                     # Suno was never told the target: a number, not a score (review #7)
        side = "" if dev == 0 else ("短" if float(d) < tgt[0] else "长")
        return (f"信息（{src} {_fmt(d)} s（{_mmss(d)}），目标 {AA.fmt_len(tgt)}（{design.get('length_source')}）"
                f"{'，在目标内' if dev == 0 else f'，{side} {dev:.0%}'}；卡里 Duration 是 Auto，Suno 没被告知目标时长，不计分；{info}）").replace("|", "/")
    score = 2 if dev <= lo_t else (1 if dev <= hi_t else 0)
    side = "" if dev == 0 else ("短" if float(d) < tgt[0] else "长")
    return cell(score, f"{src} {_fmt(d)} s（{_mmss(d)}），目标 {AA.fmt_len(tgt)}（{design.get('length_source')}）"
                       f"{'，在目标内' if dev == 0 else f'，{side} {dev:.0%}'}（±{lo_t:.0%} 内 2 分，±{hi_t:.0%} 内 1 分）；{info}")


def fill_first_chorus_atoms(audit) -> str:
    if not audit:
        return nodata("没有 audit.json")
    sec = audit.get("sections") or {}
    if not sec.get("items"):
        return "信息（没有 sections，先 transcribe 或手填 project.json 的 sections；不计分）"
    fc = sec.get("first_chorus_s")
    if fc is None:
        return "信息（sections 里没有副歌；分节歌、AABA 没有副歌是曲式的选择，不计分）"
    return f"信息（首个副歌 {_mmss(fc)}（{_fmt(fc)} s）；位置由曲式原子决定，不计分）"


def fill_contrast_atoms(audit, blk) -> str:
    if not audit:
        return nodata("没有 audit.json")
    if not blk:
        return nodata("audit 没有原子层（项目没有原子配方）")
    ec = blk.get("energy_contour") or {}
    if ec.get("realized") is None:
        return nodata(ec.get("basis") or "能量轮廓没判出来") + "；另听"
    return cell(2 if ec["realized"] else 0, f"{ec.get('basis')}；另听")


def fill_strong_flag_atoms(audit, blk, fid: str) -> str:
    if not audit:
        return nodata("没有 audit.json")
    f = _flag(audit, fid)
    if blk and not (blk.get("asked") or {}).get(fid):
        m = (f or {}).get("measured") or {}
        meas = f"{fid} {'出现' if m.get('flagged') else ('未出现' if m.get('flagged') is False else '没判出来')}（{m.get('basis')}）" if m else ""
        return f"不评（配方没要求 {fid}，只作信息{('；测量：' + meas) if meas else ''}）".replace("|", "/")
    if not f or f.get("flagged") is None:
        return nodata(f"{fid} 没判出来：{(f or {}).get('basis') or '无旗标记录'}")
    who = [i["atom"] for i in (blk or {}).get("items") or [] if i.get("check", "").endswith(f"（{fid}）")]
    basis = f"{fid} {'出现' if f['flagged'] else '未出现'}；{f.get('basis')}" + (f"；要求它的原子 {'、'.join(who)}" if who else "")
    return cell(0 if f["flagged"] else 2, basis + "；另听")


def fill_vocal_atoms(audit) -> str:
    vals, why = _chorus_vocal(audit)
    if why:
        return nodata(why)
    mean = sum(v for _, v in vals) / len(vals)
    detail = "、".join(f"{n} {_signed(v)}" for n, v in vals)
    return f"信息（副歌人声−伴奏约 {_signed(mean)} dB（{detail}；按 RMS 近似）；人声位置是设计，不计分；另听）".replace("|", "/")


def fill_flags_atoms(audit, blk) -> str:
    if not audit:
        return nodata("没有 audit.json")
    fl = audit.get("flags")
    if fl is None:
        return nodata("audit 里没有旗标")
    flags = audit.get("ai_default_flags") or []
    judged = [f.get("id") for f in flags if f.get("flagged") is not None]
    info = [f.get("id") for f in flags if f.get("id") in STRONG and f.get("flagged") is None and f.get("measured")]
    tail = f"；已判 {'/'.join(judged) or '无'}" + (f"，配方没要求、只作信息 {'/'.join(info)}" if info else "")
    strong = [f for f in fl if f in STRONG]
    if strong:
        return cell(0, f"配方要求的 {'、'.join(strong)} 出现；全部旗标 {'、'.join(fl)}{tail}")
    if not fl:
        return cell(2, f"无旗标{tail}")
    if len(fl) <= 2:
        return cell(1, f"旗标 {'、'.join(fl)}（{len(fl)} 条）{tail}")
    return cell(0, f"旗标 {len(fl)} 条（{'、'.join(fl)}），超过评分卡“1–2 条”的范围{tail}")


def fill_compliance_atoms(audit) -> str:
    if not audit:
        return nodata("没有 audit.json")
    c = audit.get("compliance") or {}
    if c.get("mode") != "atoms":
        return fill_compliance(audit)
    keys = [f"{k}={c.get(k)}" for k in ("bpm_ok", "key_ok", "energy_contour_ok", "exit_cues_ok")]
    keys += [f"{k}={v}" for k, v in (c.get("atom_items") or {}).items()]
    items = "，".join(keys)
    if c.get("enough") is False or c.get("rate") is None:
        return f"样本不足（可评估 {c.get('evaluated')} 项，通过 {c.get('passed')}；{items}；不计分）"
    rate = float(c["rate"])
    score = 2 if rate >= 0.8 else (1 if rate >= 0.6 else 0)
    return cell(score, f"照做率 {c.get('passed')}/{c.get('evaluated')} = {rate:.0%}；{items}")


def atoms_items_lines(blk: dict | None) -> list[str]:
    """Rows for the template's atoms-items line: the automatic items and the atoms to listen for."""
    if not blk:
        return ["（audit 没有原子层：项目没有原子配方，或开关打开前跑的审计又补算不了）"]
    import atoms_audit as AA  # noqa: PLC0415

    yn = {True: "是", False: "否", None: "—"}
    lib = AA._library()
    out = ["| 原子 | 核对（自动） | 结果 | 依据 |", "|---|---|---|---|"]
    out += [f"| {i['atom']} | {i['check']} | {yn[i['result']]} | {str(i['basis']).replace('|', '/')} |" for i in blk.get("items") or []]
    if not blk.get("items"):
        out = ["自动项：无（配方里没有能自动核对的原子）"]
    listen = blk.get("listen") or []
    out += ["", f"要听的原子（{len(listen)} 个；每个答 A 听到了 / B 弱 / C 没有，听题单 `sp.py atoms evidence sheet`）:"]
    out += [f"- [ ] {x}（{(lib.get(x) or {}).get('name') or ''}）：A / B / C" for x in listen] or ["- 无"]
    return out


def veto_duration_atoms(qc_take, qc_master, audit) -> tuple[bool | None, str]:
    import atoms_audit as AA  # noqa: PLC0415

    for rep in (qc_take, qc_master):
        c = _checks(rep).get("duration")
        if not c:
            continue
        if c.get("mode") == "atoms":
            if c.get("status") == "FAIL":
                return True, f"FAIL，时长 {c.get('value')} s：{c.get('note')}"
            if c.get("truncated") is None:
                return None, f"{c.get('status')}，时长 {c.get('value')} s；{c.get('note')}"
            return False,f"{c.get('status')}，时长 {c.get('value')} s，没被截断、不短于 {AA.MIN_SONG_S:g} s；{c.get('note')}"
        d = c.get("value")
        cut, why = AA.truncation(rep.get("analysis"))
        if d is not None and float(d) < AA.MIN_SONG_S:
            return True, f"时长 {d} s，短于 {AA.MIN_SONG_S:g} s"
        return cut, f"时长 {d} s；{why}（qc 报告是旧口径，按它的分析数据重判）"
    d = (audit or {}).get("duration_s")
    if d is not None and float(d) < AA.MIN_SONG_S:
        return True, f"audit 时长 {d} s，短于 {AA.MIN_SONG_S:g} s"
    return None, "无数据（没有 qc 报告；截断要听）"


def ultimate_ai_atoms(audit, blk) -> tuple[bool | None, str]:
    if not audit:
        return None, "无数据"
    fl = audit.get("flags") or []
    asked = [k for k, v in ((blk or {}).get("asked") or {}).items() if v]
    strong = [f for f in fl if f in STRONG]
    other = [f for f in fl if f not in STRONG]
    return None, (f"audit 部分：配方要求 {'、'.join(asked) or '无'}，其中出现 {'、'.join(strong) or '无'}"
                  f"（没要求的只作信息）；其余旗标 {len(other)} 条{'（' + '、'.join(other) + '）' if other else ''}；L2、L4 待 lint-lyrics 与人工核对")


# ============================================================== 勾选行
def veto_note(key: str, audit, qc_take, qc_master) -> tuple[bool | None, str]:
    """返回 (是否触发, 说明)。None = 没法自动判。"""
    tk, ms = _checks(qc_take), _checks(qc_master)
    if key == "clip":
        c = ms.get("clipping")
        if c and c.get("status") in ("PASS", "FAIL"):
            return c["status"] == "FAIL", f"母带 qc 削波样本 {c.get('value')}（要求 {c.get('limit')}）"
        n = ((qc_take or {}).get("analysis") or {}).get("clipping", {}).get("samples_ge_0.999") if qc_take else None
        if n is not None:
            return None, f"原始 take 有 {n} 个样本 ≥0.999；选曲阶段 qc 只作警告，母带后再判"
        return None, "无数据"
    if key == "mono":
        c = tk.get("mono_fold_loss") or ms.get("mono_fold_loss")
        if c:
            return c.get("status") == "FAIL", f"{c.get('status')}，{c.get('value')}"
        return None, "无数据"
    if key == "silence":
        c = tk.get("internal_silence") or ms.get("internal_silence")
        if c:
            return c.get("status") == "FAIL", f"{c.get('status')}，{c.get('value')}（{c.get('limit')}）；爆音 / 咔嗒声仍要听"
        return None, "无数据"
    if key == "duration":
        c = tk.get("duration") or ms.get("duration")
        if c:
            return c.get("status") == "FAIL", f"{c.get('status')}，时长 {c.get('value')} s（{c.get('limit')}）；提前截断仍要听"
        return None, "无数据"
    if key == "tp":
        c = ms.get("true_peak")
        if c and c.get("status") in ("PASS", "FAIL"):
            return c["status"] == "FAIL", f"母带真峰值 {c.get('value')} dBTP（{c.get('limit')}）"
        return None, "无数据（没有母带 qc 报告）"
    return None, "无数据"


def ultimate_note(key: str, audit, qc_master) -> tuple[bool | None, str]:
    """极致线自动部分：(是否满足, 说明)。"""
    if key == "tech":
        ms = _checks(qc_master)
        i, tp = ms.get("integrated_loudness"), ms.get("true_peak")
        if not (i and tp) or i.get("status") not in ("PASS", "FAIL") or tp.get("status") not in ("PASS", "FAIL"):
            return None, "无数据（没有母带 qc 报告）"
        a = qc_master.get("analysis") or {}
        ok = i["status"] == "PASS" and tp["status"] == "PASS"
        return ok, f"{i.get('value')} LUFS，真峰值 {tp.get('value')} dBTP，实测 {a.get('sample_rate')} Hz / {a.get('channels')} ch"
    if key == "comp":
        c = (audit or {}).get("compliance") or {}
        if not c:
            return None, "无数据"
        if c.get("enough") is False or c.get("rate") is None:
            return None, f"样本不足（可评估 {c.get('evaluated')} 项），不作否决"
        return float(c["rate"]) >= 0.8, f"照做率 {c.get('passed')}/{c.get('evaluated')} = {float(c['rate']):.0%}"
    if key == "ai":
        if not audit:
            return None, "无数据"
        fl = audit.get("flags") or []
        strong = [f for f in fl if f in STRONG]
        other = [f for f in fl if f not in STRONG]
        return None, (f"audit 部分：A1/A2/A4 出现 {'、'.join(strong) or '无'}，其余旗标 {len(other)} 条"
                      f"{'（' + '、'.join(other) + '）' if other else ''}；L2、L4 待 lint-lyrics 与人工核对")
    return None, "无数据"


# ============================================================== 组装
ROW_RULES = [  # (行首关键词, 函数名)
    ("速度在模板区间", "tempo"),
    ("段落对比来自", "contrast"),
    ("首个副歌", "first_chorus"),
    ("时长在目标区间", "duration"),
    ("段落有进有出", "A1"),
    ("每遍副歌编制差一项", "A4"),
    ("单声道折叠无大损失", "mono"),
    ("人声与伴奏平衡", "vocal"),
    ("AI 默认旗标", "flags"),
    ("照做率", "compliance"),
]
VETO_RULES = [("削波", "clip"), ("单声道折叠任一频段", "mono"), ("内部静音空洞", "silence"), ("段落被提前截断", "duration"),
              ("母带后真峰值", "tp")]
ULT_RULES = [("技术：", "tech"), ("照做率 ≥80%", "comp"), ("AI 默认：", "ai")]
ATOM_ROW_RULES = [  # templates/scorecard-atoms.md (scorecard v2)
    ("速度在本首设计区间", "tempo"),
    ("段落对比按本首设计实现", "contrast"),
    ("首个副歌位置", "first_chorus"),
    ("时长在本首目标", "duration"),
    ("配方要的进出兑现了", "A1"),
    ("配方要的副歌变化兑现了", "A4"),
    ("单声道折叠无大损失", "mono"),
    ("人声与伴奏平衡", "vocal"),
    ("AI 默认旗标", "flags"),
    ("照做率", "compliance"),
]
ATOM_ITEMS_RE = re.compile(r"^\s*<!--\s*atoms-items")


def _has_recipe(project: Path) -> bool:
    try:
        import atoms_matrix  # noqa: PLC0415

        return atoms_matrix.load_recipe(project)[0] is not None
    except Exception:  # noqa: BLE001
        return False


def _atoms_on(project: Path) -> bool:
    try:
        import atoms_audit  # noqa: PLC0415

        return atoms_audit.active(project)
    except Exception:  # noqa: BLE001  a broken switch file means the old scorecard
        return False


def build(project: Path, take: str | None, template_text: str | None = None) -> tuple[str, dict]:
    pj = read_json(project / "project.json", {}) or {}
    take = take or pj.get("selected_take") or pj.get("last_take")
    audit, audit_path = find_audit(project, take)
    take_qc, master_qc = find_qc(project, take or ((Path(audit["wav"]).name) if audit and audit.get("wav") else None))
    qc_take = take_qc[0] if take_qc else None
    qc_master = master_qc[0] if master_qc else None
    genre = _genre(pj, qc_take or qc_master)
    take_label = take or (Path(audit["wav"]).name if audit and audit.get("wav") else "take1")
    atoms_mode = _atoms_on(project) and _has_recipe(project)     # no recipe: the old scorecard (review #16)
    row_rules, atoms_note, blk = ROW_RULES, "", None

    fillers = {
        "tempo": lambda: fill_tempo(audit, qc_take, genre),
        "contrast": lambda: fill_section_contrast(audit),
        "first_chorus": lambda: fill_first_chorus(audit, genre),
        "duration": lambda: fill_duration(audit, qc_take, genre),
        "A1": lambda: fill_strong_flag(audit, "A1"),
        "A4": lambda: fill_strong_flag(audit, "A4"),
        "mono": lambda: fill_mono(qc_take),
        "vocal": lambda: fill_vocal_balance(audit),
        "flags": lambda: fill_flags(audit),
        "compliance": lambda: fill_compliance(audit),
    }
    if atoms_mode:  # scorecard v2: tempo, length and contrast against this song's own design (plan SF-01–SF-06)
        import atoms_audit as AA  # noqa: PLC0415

        audit, blk, atoms_note = atoms_audit_view(audit, project)
        design = (blk or {}).get("declared") or AA.design_targets(project)
        row_rules = ATOM_ROW_RULES
        fillers.update({
            "tempo": lambda: fill_tempo_atoms(audit, qc_take, design, blk),
            "contrast": lambda: fill_contrast_atoms(audit, blk),
            "first_chorus": lambda: fill_first_chorus_atoms(audit),
            "duration": lambda: fill_duration_atoms(audit, qc_take, genre, design),
            "A1": lambda: fill_strong_flag_atoms(audit, blk, "A1"),
            "A4": lambda: fill_strong_flag_atoms(audit, blk, "A4"),
            "vocal": lambda: fill_vocal_atoms(audit),
            "flags": lambda: fill_flags_atoms(audit, blk),
            "compliance": lambda: fill_compliance_atoms(audit),
        })
    if template_text is not None:
        text = template_text
    else:
        text = (TEMPLATES_DIR / ("scorecard-atoms.md" if atoms_mode else "scorecard.md")).read_text(encoding="utf-8")
    out, filled = [], {}
    for line in text.splitlines():
        s = line.strip()
        if atoms_mode and ATOM_ITEMS_RE.match(line):
            out += atoms_items_lines(blk)
            continue
        if s.startswith("|") and s.endswith("|"):
            cells = s.strip("|").split("|")
            if len(cells) >= 3 and cells[0].strip() == "维度":
                cells[2] = f" {take_label} "
                out.append("|" + "|".join(cells) + "|")
                continue
            dim = cells[0].strip()
            rule = next((k for kw, k in row_rules if dim.startswith(kw)), None)
            if rule and len(cells) >= 3:
                val = fillers[rule]()
                filled[rule] = val
                cells[2] = f" {val} "
                out.append("|" + "|".join(cells) + "|")
                continue
            out.append(line)
            continue
        m = re.match(r"^(\s*- \[) \] (.*)$", line)
        if m:
            body = m.group(2)
            rule = next((k for kw, k in VETO_RULES if body.startswith(kw)), None)
            if rule:
                if atoms_mode and rule == "duration":  # SF-08: only truncation / under 30 s vetoes
                    hit, note = veto_duration_atoms(qc_take, qc_master, audit)
                else:
                    hit, note = veto_note(rule, audit, qc_take, qc_master)
                filled["veto_" + rule] = (hit, note)
                state = "触发" if hit else ("未触发" if hit is False else "待判")
                out.append(f"{m.group(1)}{'x' if hit else ' '}] {body} —— 自动：{state}（{note}）")
                continue
            rule = next((k for kw, k in ULT_RULES if body.startswith(kw)), None)
            if rule:
                ok, note = ultimate_ai_atoms(audit, blk) if (atoms_mode and rule == "ai") else ultimate_note(rule, audit, qc_master)
                filled["ult_" + rule] = (ok, note)
                state = "满足" if ok else ("不满足" if ok is False else "待定")
                out.append(f"{m.group(1)}{'x' if ok else ' '}] {body} —— 自动：{state}（{note}）")
                continue
        out.append(line)

    rel = lambda p: str(p.relative_to(project)) if p else "无"  # noqa: E731
    head = [
        HEADER_NOTE,
        f"> 项目 {pj.get('name') or project.name}，take：{take_label}；预填时间 {now_iso()}；"
        f"依据 audit：{rel(audit_path)}，选曲 qc：{rel(take_qc[1] if take_qc else None)}，母带 qc：{rel(master_qc[1] if master_qc else None)}，"
        f"流派模板：{(genre or {}).get('id') or '无'}。",
        "> 格式“分数（依据数值）”；“无数据”= 找不到依据，没有编；分数换算规则是待确认假设，你听后可以改。",
        "",
    ]
    if atoms_mode:
        d = (blk or {}).get("declared") or design
        tempo = f"{d['tempo']:g} BPM（{d.get('tempo_source')}）" if d.get("tempo") else ("自由速度" if d.get("free_tempo") else "没写")
        length = f"{d['length_raw']}（{d.get('length_source')}）" if d.get("length_raw") else "没写"
        head.insert(3, f"> 原子层（开关 atoms 打开）：用评分卡 v2；本首声明的速度 {tempo}，目标时长 {length}；"
                       f"A1/A2/A4 只在配方要求时评。{atoms_note}")
    info = {"take": take_label, "audit": str(audit_path) if audit_path else None,
            "qc_take": str(take_qc[1]) if take_qc else None, "qc_master": str(master_qc[1]) if master_qc else None,
            "genre": (genre or {}).get("id"), "filled": filled}
    if atoms_mode:
        info["atoms"] = True
    return "\n".join(head + out) + "\n", info


def default_out(project: Path) -> Path:
    d = project / "08_delivery"
    return (d if d.is_dir() else project / "01_analysis") / "scorecard-filled.md"


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", help="项目目录或歌名")
    ap.add_argument("--take", help="take 文件名（默认 project.json 的 selected_take，再退到最新 audit 的 wav）")
    ap.add_argument("--out", help="输出文件（默认 项目\\08_delivery\\scorecard-filled.md）")
    args = ap.parse_args(argv)
    project = resolve_project(args.project)
    text, info = build(project, args.take)
    out = Path(args.out) if args.out else default_out(project)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"评分卡已预填: {out}")
    print(f"  take: {info['take']}；audit: {info['audit'] or '无'}；选曲 qc: {info['qc_take'] or '无'}；母带 qc: {info['qc_master'] or '无'}")
    n_nodata = sum(1 for v in info["filled"].values() if isinstance(v, str) and v.startswith("无数据"))
    print(f"  自动格 {sum(1 for v in info['filled'].values() if isinstance(v, str))} 个，其中无数据 {n_nodata} 个；听的项留空给用户答")
    return 0


if __name__ == "__main__":
    sys.exit(main())
