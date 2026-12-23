"""Technical acceptance gate. Produces qc-report.json / qc-report.md.

PASS here means "the checks that were evaluated passed". It does NOT mean "release-grade": blind listening, vocal
checks and the rights checklist are not automated (listed in `not_automated`), and any veto check that could not be
evaluated is named in the verdict.

--pre-master is the G2 check set for a raw take: loudness, true peak and clipping are decided by mastering, so they are
marked NA instead of failing a file that has not been mastered yet.

With the switch atoms on for the audio's project (atomic upgrade P5, plan QC-01 / QC-02): the duration check vetoes
only a truncated end or a song under 30 s, the template range is a WARN and the card's Target length (±30%) is reported
in the note; the tempo check compares with the declared BPM (matrix tempo, else the card's single BPM) instead of the
template range. With the switch off every check is exactly as before. P7 (2026-11-22): the switch-on duration check also
keeps the numbers behind the truncation verdict ("truncation": gap, margin to the threshold, last window) for calibration.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from common import is_lossless_codec, load_genre, now_iso, read_json, resolve_project, write_json
from analyze_audio import analyze_file, key_relation

NOT_AUTOMATED = [
    "盲听清单（与参考曲目响度匹配后 A/B，12 项，见 references/taste-rubric.md）",
    "人声音准 / 咬字可懂度（需要分离的人声轨 + 转写工具；本版未接入）",
    "歌词发音错误（尤其中文多音字）",
    "原创性 / 撞车检查",
    "评分卡里标“自动”但尚未实现的项：副歌比主歌响 ≥1.5 LU、首个副歌时间点、人声与伴奏响度差（需要分轨）",
    "分轨串扰 / 人声是否漏进伴奏（需要听或后续的相位/互相关检查）",
    "伴奏对照主版本通听：结构、演奏、编曲是否一致，有无人声残留（分轨可能是重新生成的）",
    "与参考曲目的频谱对标（B 项）只有提供了参考音频才会评估，见 references/release-spec.md",
]
MASTER_ONLY = {"integrated_loudness", "true_peak", "clipping", "loudness_range", "plr", "limiter_converged", "limiter_gain_reduction", "limiter_pre_gain"}
VETO_IF_EVALUATED = {"spectral_vs_reference": "与参考曲目频谱对标", "source_lossless": "无损源", "limiter_converged": "母带收敛"}


def _chk(name, status, value, limit, veto=False, note=""):
    return {"name": name, "status": status, "value": value, "limit": limit, "veto": veto, "note": note}


def _normalized_bands(a: dict) -> dict[float, float]:
    bands = {float(k): v for k, v in a["third_octave_db"].items()}
    core = [v for k, v in bands.items() if 100 <= k <= 10000]
    mean = sum(core) / len(core) if core else 0.0
    return {k: v - mean for k, v in bands.items()}


def _duration_atoms(a: dict, qc: dict, design: dict) -> dict:
    """Atom layer (plan QC-01): only truncation or a song under 30 s vetoes; the template range is a WARN and the card's
    Target length (±30%) is reported in the note."""
    import atoms_audit as AA  # noqa: PLC0415

    lo, hi = qc["duration_s"]
    d = a["duration_s"]
    cut, why = AA.truncation(a)
    notes = []
    if d < AA.MIN_SONG_S:
        st = "FAIL"
        notes.append(f"短于 {AA.MIN_SONG_S:g} s")
    elif cut and design.get("abrupt_end"):
        st = "WARN"                          # F.close.dead-stop: stopping at full level is the design, listen to where it stops
        notes.append(f"{why}；这首设计的就是急停收尾（{'、'.join(design['abrupt_end'])}），不算截断，听一下停的位置对不对")
    elif cut:
        st = "FAIL"
        notes.append(why)
    else:
        st = "PASS" if lo <= d <= hi else "WARN"
        if st == "WARN":
            notes.append(f"不在模板区间 {lo}–{hi} s（只作提醒，时长由这首的设计决定）")
        if cut is None:
            notes.append(f"截断没判出来（{why}），要听")
    tgt = design.get("length")
    if tgt:
        dev = AA.length_deviation(d, tgt)
        tol = AA.LEN_TOL[1]
        side = "短" if d < tgt[0] else "长"
        notes.append(f"卡里目标 {AA.fmt_len(tgt)}（{design.get('length_source')}）："
                     + ("在目标内" if dev == 0 else f"实测{side} {dev:.0%}，{'超出' if dev > tol else '在'} ±{tol:.0%}{'' if dev > tol else ' 内'}"))
    elif design.get("length_raw"):
        notes.append(f"卡里 Target length “{design['length_raw']}” 读不出来")
    else:
        notes.append("卡里没写 Target length")
    c = _chk("duration", st, d, f"不被截断、不短于 {AA.MIN_SONG_S:g} s（否决）；模板 {lo}–{hi} s 只作提醒", True, "；".join(notes))
    c["mode"] = "atoms"
    c["truncated"] = cut
    c["truncation"] = AA.truncation_detail(a)    # P7: the numbers behind the verdict, for calibrating the threshold
    return c


def _tempo_atoms(a: dict, qc: dict, design: dict) -> dict:
    """Atom layer (plan QC-02): the declared BPM (matrix tempo, else the card's single BPM) instead of the template range."""
    import atoms_audit as AA  # noqa: PLC0415

    m = a.get("musical", {})
    rng = qc.get("bpm")
    info = f"；模板区间 {rng[0]}–{rng[1]} 只作参考" if rng else ""
    if design.get("free_tempo"):
        c = _chk("tempo", "SKIP", m.get("bpm_est"), "自由速度", False, f"自由速度（{'、'.join(design['free_tempo'])}），不核对 BPM")
    elif not design.get("tempo"):
        c = _chk("tempo", "SKIP", m.get("bpm_est"), "卡和矩阵都没写 BPM", False, "没有声明 BPM，不核对" + info)
    elif "bpm_est" not in m:
        c = _chk("tempo", "SKIP", None, f"{design['tempo']:g} BPM", False, "未分析")
    else:
        dd = float(design["tempo"])
        cands = m["bpm_candidates"]
        near = [x for x in cands if abs(float(x) - dd) / dd <= AA.BPM_TOL]
        exact = abs(float(m["bpm_est"]) - dd) / dd <= AA.BPM_TOL
        note = ("估计与声明一致" if exact else ("只有半速/倍速候选对上，听一下拍感" if near else "和声明差太多")) + "；估计不可靠，仅警告" + info
        c = _chk("tempo", "PASS" if near else "WARN", m["bpm_est"], f"声明 {dd:g} BPM ±{AA.BPM_TOL:.0%}（{design.get('tempo_source')}；含半速/倍速候选 {cands}）",
                 False, note)
    c["mode"] = "atoms"
    return c


def evaluate(a: dict, qc: dict, ref: dict | None = None, extra: dict | None = None, pre_master: bool = False,
             design: dict | None = None) -> list[dict]:
    """design: the song's declared tempo / target length (atoms_audit.design_targets) when the switch atoms is on."""
    extra = extra or {}
    L, S, SIL = a["loudness"], a["stereo"], a["silence"]
    out: list[dict] = []

    I = L["integrated_lufs"]
    if I is None:
        out.append(_chk("integrated_loudness", "FAIL", None, qc["lufs_target"], True, "无法测量"))
    else:
        ok = abs(I - qc["lufs_target"]) <= qc["lufs_tol"]
        out.append(_chk("integrated_loudness", "PASS" if ok else "FAIL", I, f"{qc['lufs_target']} ± {qc['lufs_tol']} LUFS", True))
    tp = L["true_peak_dbtp"]
    out.append(_chk("true_peak", "PASS" if (tp is not None and tp <= qc["true_peak_max_dbtp"]) else "FAIL", tp, f"≤ {qc['true_peak_max_dbtp']} dBTP", True))
    n_clip = a["clipping"]["samples_ge_0.999"]
    out.append(_chk("clipping", "PASS" if n_clip <= qc["clip_samples_max"] else "FAIL", n_clip, f"≤ {qc['clip_samples_max']} samples", True))

    lo, hi = qc["lra_lu"]
    lra = L["lra_lu"]
    out.append(_chk("loudness_range", "SKIP" if lra is None else ("PASS" if lo <= lra <= hi else "WARN"), lra, f"{lo}–{hi} LU", False, "LRA 需要 ffmpeg"))
    lo, hi = qc["plr_db"]
    plr = L["plr_db"]
    out.append(_chk("plr", "SKIP" if plr is None else ("PASS" if lo <= plr <= hi else "WARN"), plr, f"{lo}–{hi} dB", False, "峰值贴天花板时 PLR≈13，只有偏小才说明过度压缩"))

    corr = S["correlation"]
    out.append(_chk("stereo_correlation", "PASS" if corr >= qc["corr_min"] else "WARN", corr, f"≥ {qc['corr_min']}"))
    w = S["worst_loss_db"]
    if w <= -qc["mono_loss_fail_db"]:
        st = "FAIL"
    elif w <= -qc["mono_loss_warn_db"]:
        st = "WARN"
    else:
        st = "PASS"
    out.append(_chk("mono_fold_loss", st, f"{w} dB @ {S['worst_band_hz']} Hz", f"警告 > {qc['mono_loss_warn_db']} dB，否决 > {qc['mono_loss_fail_db']} dB", st == "FAIL"))
    out.append(_chk("dc_offset", "PASS" if a["dc_offset"] <= qc["dc_offset_max"] else "WARN", a["dc_offset"], f"≤ {qc['dc_offset_max']}"))

    gaps = [g for g in SIL["internal_gaps"] if g["len_s"] > qc["internal_silence_max_s"]]
    out.append(_chk("internal_silence", "PASS" if not gaps else "FAIL", gaps or "none", f"每段 ≤ {qc['internal_silence_max_s']} s", True))
    out.append(_chk("lead_silence", "PASS" if SIL["lead_s"] <= qc["lead_silence_max_s"] else "WARN", SIL["lead_s"], f"≤ {qc['lead_silence_max_s']} s"))
    tr = SIL["tail_rms_db"]
    out.append(_chk("tail_noise", "SKIP" if tr is None else ("PASS" if tr <= qc["tail_rms_max_db"] else "WARN"), tr, f"≤ {qc['tail_rms_max_db']} dBFS"))

    lo, hi = qc["duration_s"]
    d = a["duration_s"]
    if design is not None:
        out.append(_duration_atoms(a, qc, design))
    else:
        out.append(_chk("duration", "PASS" if lo <= d <= hi else "FAIL", d, f"{lo}–{hi} s", True))

    bpm_rng = qc.get("bpm")
    m = a.get("musical", {})
    if design is not None:
        out.append(_tempo_atoms(a, qc, design))
    elif bpm_rng and "bpm_est" in m:
        cands = m["bpm_candidates"]
        ok = any(bpm_rng[0] <= c <= bpm_rng[1] for c in cands)
        out.append(_chk("tempo", "PASS" if ok else "WARN", m["bpm_est"], f"{bpm_rng[0]}–{bpm_rng[1]} BPM（含半速/倍速候选 {cands}）", False, "估计不可靠，仅警告"))
    else:
        out.append(_chk("tempo", "SKIP", m.get("bpm_est"), qc.get("bpm"), False, "模板未设 BPM 区间或未分析"))

    if extra.get("matchering_requested") and not extra.get("matchering_applied"):
        out.append(_chk("matchering", "WARN", "没有运行", "给了 --reference 就应运行", False,
                        f"母带没有向参考曲目对标：{extra.get('matchering_skip_reason') or '原因见母带报告'}"))
    if ref is None:
        out.append(_chk("spectral_vs_reference", "SKIP", None, f"±{qc['spectral_tol_db']} dB", False, "未提供参考曲目分析（--ref-analysis）"))
    elif extra.get("matchering_applied"):
        out.append(_chk("spectral_vs_reference", "SKIP", None, f"±{qc['spectral_tol_db']} dB", False,
                        "母带已用 Matchering 向该参考曲目对标，频谱对标不是独立检验；要独立验收请用 --ref-analysis，不要用 --reference"))
    else:
        mine, theirs = _normalized_bands(a), _normalized_bands(ref)
        worst, bad = (None, 0.0), []
        for fc in sorted(set(mine) & set(theirs)):
            diff = mine[fc] - theirs[fc]
            tol = qc["spectral_tol_low_db"] if fc < 100 else qc["spectral_tol_db"]
            if fc > 10000:
                continue
            if abs(diff) > abs(worst[1]):
                worst = (fc, diff)
            if abs(diff) > tol:
                bad.append({"hz": fc, "diff_db": round(diff, 1)})
        out.append(_chk("spectral_vs_reference", "PASS" if not bad else "FAIL", f"最大偏差 {worst[1]:.1f} dB @ {worst[0]} Hz", f"100Hz–10kHz ±{qc['spectral_tol_db']} dB，<100Hz ±{qc['spectral_tol_low_db']} dB", True, f"超限频段: {bad}" if bad else ""))

    codec = extra.get("source_codec")
    if codec:
        lossless = is_lossless_codec(codec)
        out.append(_chk("source_lossless", "PASS" if lossless else "FAIL", codec, "无损（WAV/FLAC）", True, "有损源不进母带（技术决定，不是条款要求）"))
    else:  # never silently omit: an unknown source must be visible in the report
        out.append(_chk("source_lossless", "SKIP", None, "无损（WAV/FLAC）", False, "未评估：没有传入源编码（单独运行 qc 时请加 --source-codec；finish 会自动传）"))
    if "source_clipped_samples" in extra:
        n = extra["source_clipped_samples"]
        out.append(_chk("source_clipping", "PASS" if n == 0 else "WARN", n, "0 个样本 ≥0.999", False, "源文件自带削波：母带修不好，优先换 take"))
    if extra.get("converged") is not None:  # None = not measured -> SKIP below, never FAIL
        out.append(_chk("limiter_converged", "PASS" if extra["converged"] else "FAIL", extra["converged"], "母带响度与真峰值同时达标，且增益衰减不过量", True, "未收敛的母带不可交付"))
    else:
        out.append(_chk("limiter_converged", "SKIP", None, "母带响度与真峰值同时达标，且增益衰减不过量", False, "未评估：用 --master-report 传入，或走 finish"))
    if extra.get("max_gain_reduction_db") is not None:
        gr = extra["max_gain_reduction_db"]
        out.append(_chk("limiter_gain_reduction", "PASS" if gr <= qc["max_gain_reduction_db"] else "WARN", gr, f"≤ {qc['max_gain_reduction_db']} dB", False, "限幅最大增益衰减偏大 = 过度限幅风险（阈值是假设）"))
    else:
        out.append(_chk("limiter_gain_reduction", "SKIP", None, f"≤ {qc['max_gain_reduction_db']} dB", False, "未评估"))
    if extra.get("pre_gain_db") is not None:
        out.append(_chk("limiter_pre_gain", "PASS" if extra["pre_gain_db"] <= qc["max_pre_gain_db"] else "WARN", extra["pre_gain_db"], f"≤ {qc['max_pre_gain_db']} dB", False, "限幅前增益过大 = 过度限幅风险"))
    else:
        out.append(_chk("limiter_pre_gain", "SKIP", None, f"≤ {qc['max_pre_gain_db']} dB", False, "未评估：只有 finish / master 的流程才知道限幅前增益"))
    # 2026-11-17 追加（只在有数据时出现，只作信息与 WARN，不影响通过判定）
    dk = extra.get("declared_key")
    if dk:
        est = ((m.get("key_est") or {}).get("key")) if isinstance(m, dict) else None
        rel = key_relation(dk, est) if est else None
        if rel is None:
            out.append(_chk("key_vs_declared", "SKIP", est, f"声明 {dk}", False, "没有调估计，或声明调读不懂"))
        elif rel in ("same", "mode_only_match"):
            out.append(_chk("key_vs_declared", "PASS", est, f"声明 {dk}", False, "估计调与声明一致（估计只是参考）"))
        else:
            why = {"relative": "关系大小调（同一组音）：可能是估计误差，听一下主音落在哪", "parallel": "同主音、大小调相反", "other": "调不一致"}[rel]
            out.append(_chk("key_vs_declared", "WARN", est, f"声明 {dk}", False, f"{why}；调估计不可靠，以听为准"))
    au = extra.get("audit")
    if au:
        fl = au.get("flags") or []
        comp = au.get("compliance") or {}
        names = au.get("flag_names") or {}
        val = "、".join(f"{f}{names.get(f, '')}" for f in fl) or "无"
        out.append(_chk("form_audit", "WARN" if fl else "PASS", val, "AI 默认旗标（设计稿 8.1）", False,
                        f"照做率 {comp.get('passed')}/{comp.get('evaluated')}；审计对象 {au.get('wav_name')}；只作信息，详见 audit.json"))
    if pre_master:
        for c in out:
            if c["name"] in MASTER_ONLY:
                c.update(status="NA", veto=False, note="母带才决定，选曲时不适用")
    return out


def render_md(title: str, checks: list[dict], verdict: dict, a: dict, audit: dict | None = None) -> str:
    icon = {"PASS": "✅", "FAIL": "❌", "WARN": "⚠️", "SKIP": "➖", "NA": "·"}
    lines = [f"# 技术验收报告 — {title}", "", f"- 时间: {now_iso()}", f"- 文件: `{a['path']}`", f"- 实测格式: {a['sample_rate']} Hz / {a['channels']} ch / {a['duration_s']} s", "",
             f"**结论: {verdict['text']}**", "", "| 检查项 | 结果 | 实测 | 要求 | 否决项 | 备注 |", "|---|---|---|---|---|---|"]
    for c in checks:
        lines.append(f"| {c['name']} | {icon[c['status']]} {c['status']} | {c['value']} | {c['limit']} | {'是' if c['veto'] else ''} | {c['note']} |")
    if audit:
        comp = audit.get("compliance") or {}
        lines += ["", "## 生成后审计（form_audit，只作信息）", f"- 审计对象: `{audit.get('wav_name')}`",
                  f"- AI 默认旗标: {'、'.join(audit.get('flags') or []) or '无'}（强规则: {'、'.join(audit.get('strong_flags') or []) or '无'}）",
                  (f"- 照做率（原子层）: {comp.get('passed')}/{comp.get('evaluated')}（bpm_ok={comp.get('bpm_ok')}，key_ok={comp.get('key_ok')}，"
                   f"energy_contour_ok={comp.get('energy_contour_ok')}，exit_cues_ok={comp.get('exit_cues_ok')}"
                   + "".join(f"，{k}={v}" for k, v in (comp.get("atom_items") or {}).items()) + "）"
                   if comp.get("mode") == "atoms" else
                   f"- 照做率: {comp.get('passed')}/{comp.get('evaluated')}（bpm_ok={comp.get('bpm_ok')}，key_ok={comp.get('key_ok')}，"
                   f"energy_drop_ok={comp.get('energy_drop_ok')}，exit_cues_ok={comp.get('exit_cues_ok')}）")]
    lines += ["", "> 所有数值阈值都是待确认假设（references/release-spec.md），",
              "", "## 本脚本未覆盖", *[f"- {x}" for x in NOT_AUTOMATED]]
    return "\n".join(lines) + "\n"


def _project_of(p: Path) -> Path | None:
    for d in [p] + list(p.parents):
        if (d / "project.json").is_file():
            return d
    return None


def find_audit(audio: Path, out_dir: Path, audit_path=None) -> tuple[dict | None, Path | None]:
    """audit.json：显式给的路径 > 输出目录 > 音频旁边 > 项目 01_analysis。audit_path=False 表示不用审计（例如伴奏版）。"""
    if audit_path is False:
        return None, None
    if audit_path and not Path(audit_path).is_file():
        raise SystemExit(f"--audit 指向的文件不存在: {audit_path}")
    cands = [Path(audit_path)] if audit_path else []
    cands += [Path(out_dir) / "audit.json", Path(audio).parent / "audit.json"]
    proj = _project_of(Path(audio).resolve().parent)
    if proj:
        cands.append(proj / "01_analysis" / "audit.json")
    for c in cands:
        if c.is_file():
            data = read_json(c, None)
            if isinstance(data, dict) and data.get("tool") == "form_audit":
                return data, c
    return None, None


def audit_summary(au: dict, path: Path) -> dict:
    return {"path": str(path), "wav_name": Path(au.get("wav", "")).name, "flags": au.get("flags") or [], "strong_flags": au.get("strong_flags") or [],
            "flag_names": {f["id"]: f["name"] for f in au.get("ai_default_flags") or []}, "compliance": au.get("compliance") or {},
            "declared_key": (au.get("declared") or {}).get("key")}


def _atoms_design(proj: Path | None) -> dict | None:
    """The song's declared tempo / target length when the switch atoms is on for its project, else None."""
    if not proj:
        return None
    try:
        import atoms_audit  # noqa: PLC0415

        on = atoms_audit.active(proj)
    except Exception:  # noqa: BLE001  a broken switch file means the old checks
        return None
    if not on:
        return None
    try:
        return atoms_audit.design_targets(proj)
    except Exception as e:  # noqa: BLE001  an unreadable card or matrix must not stop QC (and with it finish)
        return {"tempo": None, "tempo_source": None, "free_tempo": False, "length": None, "length_raw": None,
                "length_source": None, "abrupt_end": False, "error": f"{type(e).__name__}: {e}"}


def run_gate(audio: Path, genre_id: str | None, out_dir: Path, ref_analysis: Path | None = None, extra: dict | None = None, label: str | None = None, pre_master: bool = False, audit_path=None,
             project: Path | None = None) -> dict:
    """project: the song's project folder (default: the first parent of the audio with project.json)."""
    genre = load_genre(genre_id)
    a = analyze_file(audio)
    extra = dict(extra or {})
    au, au_path = find_audit(audio, out_dir, audit_path)
    au_sum = audit_summary(au, au_path) if au else None
    if au_sum:
        extra.setdefault("audit", au_sum)
    proj_of_audio = Path(project) if project else _project_of(Path(audio).resolve().parent)
    design = _atoms_design(proj_of_audio)
    if "declared_key" not in extra:
        proj = proj_of_audio
        dk = (read_json(proj / "project.json", {}) or {}).get("key") if proj else None
        dk = dk or (au_sum or {}).get("declared_key")
        if dk:
            extra["declared_key"] = dk
    if ref_analysis and not Path(ref_analysis).is_file():
        raise SystemExit(f"--ref-analysis 指向的文件不存在: {ref_analysis}")
    ref = read_json(ref_analysis) if ref_analysis else None
    checks = evaluate(a, genre["qc"], ref, extra, pre_master, design)
    fails = [c for c in checks if c["status"] == "FAIL"]
    warns = [c for c in checks if c["status"] == "WARN"]
    skipped = [VETO_IF_EVALUATED[c["name"]] for c in checks if c["status"] == "SKIP" and c["name"] in VETO_IF_EVALUATED]
    head = "选曲检查集" if pre_master else "技术项"
    text = (f"{head}未通过（{len(fails)} 项否决）" if fails else f"已评估的{head}通过")
    if warns:
        text += f"，{len(warns)} 项警告"
    if skipped:
        text += f"，{len(skipped)} 项否决类未评估（{'、'.join(skipped)}）"
    verdict = {"technical_pass": not fails, "skipped_veto_checks": skipped, "text": text}
    name = label or audio.stem
    report = {"label": name, "genre_template": genre["id"], "verdict": verdict, "checks": checks, "analysis": a, "not_automated": NOT_AUTOMATED}
    if au_sum:
        report["audit"] = au_sum
    if design is not None:
        report["atoms_design"] = design
    out_dir = Path(out_dir)
    write_json(out_dir / f"{name}_qc-report.json", report)
    (out_dir / f"{name}_qc-report.md").write_text(render_md(name, checks, verdict, a, au_sum), encoding="utf-8")
    return report


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # non-UTF-8 consoles must not crash the report
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("audio")
    ap.add_argument("--genre")
    ap.add_argument("--out", required=True)
    ap.add_argument("--ref-analysis", help="analyze 对参考曲目生成的 JSON")
    ap.add_argument("--source-codec", help="素材的编码（如 pcm_s24le / mp3），用于无损源否决项；不给则该项显示 SKIP")
    ap.add_argument("--master-report", help="master 生成的 *_master-report.json：传入收敛状态、限幅数据")
    ap.add_argument("--pre-master", action="store_true", help="选曲（G2）检查集：响度、真峰值等母带才决定的项标为 NA")
    ap.add_argument("--audit", help="form_audit 写的 audit.json（不给就在输出目录、音频旁边、项目 01_analysis 里找）：旗标汇总进报告，只作信息")
    ap.add_argument("--declared-key", help="声明调（如 A minor）；不给就读项目 project.json 的 key")
    ap.add_argument("--project", help="项目目录（默认按音频所在位置找）：开关 atoms 打开时，时长和速度比这个项目卡里、矩阵里的声明值")
    args = ap.parse_args(argv)
    if args.project:
        args.project = str(resolve_project(args.project))
    extra: dict = {}
    if args.source_codec:
        extra["source_codec"] = args.source_codec
    if args.master_report:
        mr = read_json(Path(args.master_report), {}) or {}
        extra.update(converged=mr.get("converged"), pre_gain_db=mr.get("pre_gain_db"), matchering_applied=mr.get("matchering_applied"),
                     matchering_requested=mr.get("matchering_requested"), matchering_skip_reason=mr.get("matchering_skip_reason"),
                     max_gain_reduction_db=(mr.get("limiter") or {}).get("max_gain_reduction_db"))
    if args.declared_key:
        extra["declared_key"] = args.declared_key
    rep = run_gate(Path(args.audio), args.genre, Path(args.out), Path(args.ref_analysis) if args.ref_analysis else None, extra, pre_master=args.pre_master,
                   audit_path=Path(args.audit) if args.audit else None, project=Path(args.project) if args.project else None)
    for c in rep["checks"]:
        print(f"[{c['status']:<4}] {c['name']}: {c['value']}  (要求 {c['limit']})")
    print(rep["verdict"]["text"])
    return 0 if rep["verdict"]["technical_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
