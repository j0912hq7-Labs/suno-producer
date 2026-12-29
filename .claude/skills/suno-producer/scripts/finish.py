"""One command for everything after the Suno download:
ingest -> analyse -> stems -> master (full mix + instrumental) -> QC -> pack -> delivery folder.

Re-run safety: derived folders from an earlier run (06_mix, 07_master, 08_delivery) are MOVED to _archive/<timestamp>/
before anything new is written. If the run then fails, they are moved back, so a failure never costs the previous
package. A take that is not clearly the one meant is never guessed: finish stops and asks for --take.

后期重混（可选，2026-12-22）：
  --post              做完上面这些以后再跑一遍 sp.py post，结果放 06_mix/post 和 07_master/post，主版本不变
                      （project.json 写 "post": {"enabled": true, "mode": "anchor"} 等于每次都加 --post；这次不要就加 --no-post。
                      要先做伴奏升级，加 --post-upgrade，或在 post 里写 "upgrade": true）
  --promote post      听完、选过以后，把重混版换成交付包里的主版本，原来那份留在 01_final_music/original_master/。
                      要用 --choice 写上用户的原话，会和时间一起记进 project.json。--promote original 换回来。
                      只换文件，不重新处理：换上去的就是听过的那一份。
project.json 的 qc_waivers 里用户豁免过的检查项照样报告，标成“用户已豁免”，不再让状态退回 MASTERED。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np

from analyze_audio import analyze_file
from common import AUDIO_EXTS, archive_dir, is_lossless_codec, load_genre, now_iso, read_audio, read_json, resolve_project, sha256_file, utf8_stdio, write_json, write_wav
import ingest_audio
import master as master_mod
import matchering_bridge
import pack_project
import qc_gate
import stems_build

LOG: list[str] = []
DERIVED = ("06_mix", "07_master", "08_delivery")


def log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    LOG.append(line)
    print(line)


def choose_take(project: Path, pj: dict, spec: dict, explicit: str | None) -> tuple[Path, bool]:
    """Return (path, persist). `selected_take` in project.json is always a USER choice; finish writes it only for --take.
    Anything that does not clearly identify the take is refused rather than guessed."""
    takes_dir = project / "04_takes"
    inbox_mixes = [r["take_name"] for r in spec["files"] if r["role"] == "mix" and r.get("take_name")]
    nonmix = {r["sha256"] for r in spec["files"] if r["role"] != "mix"}
    sel = pj.get("selected_take")
    cands = [p for p in sorted(takes_dir.iterdir()) if p.suffix.lower() in AUDIO_EXTS and sha256_file(p) not in nonmix]
    names = "\n  ".join(p.name for p in cands) or "(空)"
    if explicit:
        p = takes_dir / explicit
        if not p.exists():
            raise SystemExit(f"找不到指定整曲: {p}")
        if sha256_file(p) in nonmix:
            raise SystemExit(f"{explicit} 现在被判为分轨，不能当整曲；请用 --take 指定真正的整曲。候选:\n  {names}")
        return p, True
    if sel:
        if not (takes_dir / sel).exists():
            raise SystemExit(f"project.json 的 selected_take 指向的文件不存在: {sel}")
        if sha256_file(takes_dir / sel) in nonmix:
            raise SystemExit(f"selected_take（{sel}）现在被判为分轨，请用 --take 重新指定整曲。候选:\n  {names}")
        if inbox_mixes and (sel not in inbox_mixes or len(inbox_mixes) > 1):
            raise SystemExit(f"inbox 里的整曲是 {inbox_mixes}，selected_take 是 {sel}（之前的选择）。请用 --take 明确指定本次要处理哪一个。")
        if not inbox_mixes:
            raise SystemExit(f"inbox 里没有整曲，只有之前选定的 {sel}。如果分轨确实属于它，请用 --take {sel} 确认；否则把新整曲放进 inbox。")
        return takes_dir / sel, False
    if len(inbox_mixes) == 1:
        p = takes_dir / inbox_mixes[0]
        if not p.exists():
            raise SystemExit(f"整曲文件不存在: {p}")
        return p, False
    unk = [r.get("rel_path", r["file"]) for r in spec["files"] if r["role"] == "unknown"]
    hint = f"\n无法确定角色的文件: {unk}\n如果其中有整曲（歌名恰好像分轨），请用 --assign 文件=mix 指定。" if unk else ""
    raise SystemExit(f"需要你先选定整曲：用 --take 指定。候选:\n  {names}{hint}")


def copy_files(src: Path, dst: Path, patterns) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for pat in patterns:
        for f in sorted(src.glob(pat)):
            if f.is_file():
                shutil.copy2(f, dst / f.name)


def stems_codec(spec: dict) -> str | None:
    stems = [r for r in spec["files"] if r["role"] not in ("mix", "unknown", "exclude")]
    if not stems:
        return None
    bad = next((r for r in stems if r.get("lossless") is False), None)
    if bad:
        return bad.get("codec") or "lossy"
    return stems[0].get("codec") or None


# ---- 用户豁免（2026-12-22）：project.json 的 qc_waivers，一条 = {date, report, check, measured, decision, reason}
def waiver_for(pj: dict, label: str, check: str) -> dict | None:
    """同一类文件（报告名 <歌名>_main / <歌名>_instrumental）的同一检查项，用户豁免过就返回那一条。"""
    for w in pj.get("qc_waivers") or []:
        if isinstance(w, dict) and w.get("check") == check and w.get("decision") and Path(str(w.get("report") or "")).name.split(".")[0] == f"{label}_qc-report":
            return w
    return None


def split_fails(qc: dict | None, pj: dict) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """没过的检查项分成：真的没过的、用户豁免过的。"""
    fails = [c for c in (qc or {}).get("checks", []) if c["status"] == "FAIL"]
    pairs = [(c, waiver_for(pj, qc["label"], c["name"])) for c in fails]
    return [c for c, w in pairs if not w], [(c, w) for c, w in pairs if w]


def qc_ok(qc: dict | None, pj: dict) -> bool:
    if qc is None or qc["verdict"]["technical_pass"]:
        return True
    bad, waived = split_fails(qc, pj)
    return bool(waived) and not bad


def waiver_line(kind: str, c: dict, w: dict) -> str:
    was = f"，豁免时是 {w['measured']}" if w.get("measured") else ""
    return f"{kind}未通过、用户已豁免（{w.get('date') or '没写日期'}）：{c['name']} = {c['value']}（要求 {c['limit']}{was}）。{w['decision']}"


def _run(project: Path, pj: dict, spec: dict, src: Path, genre: dict, genre_id: str | None, name: str, reference: Path | None, ref_analysis: Path | None, results: dict, match_reference: Path | None = None) -> dict:
    D = project / "08_delivery"
    s = spec["summary"]
    problems: list[str] = results["problems"]  # these fail the run (status MASTERED)
    warnings: list[str] = results["warnings"]  # these only go into the README
    qc = genre["qc"]

    log("分析整曲 …")
    src_analysis = analyze_file(src)
    write_json(project / "01_analysis" / "source-analysis.json", src_analysis)
    L = src_analysis["loudness"]
    log(f"  源整曲 {L['integrated_lufs']} LUFS / TP {L['true_peak_dbtp']} dBTP / LRA {L['lra_lu']}")
    src_codec = ingest_audio.probe(src).get("codec")
    src_clip = src_analysis["clipping"]["samples_ge_0.999"]

    mix_dir = project / "06_mix"
    mix_dir.mkdir(exist_ok=True)
    has_stems = s["n_stems"] > 0
    stems_rep = None
    if has_stems:
        log("由分轨生成伴奏 / 人声 / 总线 …")
        try:
            stems_rep = stems_build.build(project, take=src.name)
            for n in stems_rep["notes"]:
                log("⚠ " + n)
                warnings.append(n)
            corr, chroma, resid = (stems_rep.get(k) for k in ("stems_sum_vs_mix_best_corr", "stems_sum_vs_mix_chroma_corr", "stems_sum_vs_mix_residual_db"))
            results["steps"]["stems"] = {"used": stems_rep["stems_used"], "instrumental_source": stems_rep["instrumental_source"], "residual_db": resid, "best_corr": corr, "chroma_corr": chroma}
            if stems_rep["stems_vs_mix_compared"]:
                log(f"  分轨 vs 整曲: 波形相关 {corr}，色度相关 {chroma}，残差 {resid} dB")
                if (corr is None or corr < qc["stems_corr_min"]) and (chroma is None or chroma < qc["stems_chroma_min"]):
                    problems.append(f"分轨与所选整曲 {src.name} 几乎不相关（波形 {corr}，色度 {chroma}，门限是待确认假设）：很可能不是同一个 take，请确认 --take 和分轨")
                elif stems_rep["instrumental_source"] == "stems" and resid is not None and resid > qc["stems_mix_residual_warn_db"]:
                    warnings.append(f"分轨相加与整曲相差较大（残差 {resid} dB）：伴奏只由已有分轨相加，可能不全，请对照整曲听一遍")
            else:
                warnings.append("未能比对分轨与整曲是否属于同一 take（见上一条提示）")
        except SystemExit as e:
            has_stems = False
            msg = f"分轨合成失败，本次只交付整曲母带：{e}"
            problems.append(msg)
            log("⛔ " + msg)
    else:
        log("没有分轨：跳过伴奏/人声/总线（只交付整曲母带）")

    lossy = [r.get("rel_path", r["file"]) for r in spec["files"] if r["role"] not in ("mix", "unknown", "exclude") and r.get("lossless") is False]
    if lossy:
        problems.append(f"有损分轨 {lossy}：请从 Suno 下载 WAV")
    unknown = [r.get("rel_path", r["file"]) for r in spec["files"] if r["role"] == "unknown"]
    if unknown:
        problems.append(f"有文件的角色还没确定，伴奏和工程可能缺声部: {unknown}。用 --assign 文件=角色 指定，或 =exclude 确认排除")

    m_dir = project / "07_master"
    qc_dir = m_dir / "qc"
    ref_a = ref_analysis
    refs = matchering_bridge.as_list(reference)
    if len(refs) == 1 and refs[0].suffix.lower() != matchering_bridge.PROFILE and not ref_a:
        ref_a = m_dir / "reference-analysis.json"
        write_json(ref_a, analyze_file(refs[0]))
        log(f"已分析参考曲目: {refs[0].name}")
    elif refs and not ref_a:
        log("参考曲不止一首，或者给的是对标档案：不自动做“和参考曲频谱对标”那一项验收，要做就加 --ref-analysis")

    audit_path = run_audit(project, src, has_stems, results, warnings)

    log("母带: 完整版 …")
    main_rep = master_mod.process(src, m_dir / "main", f"{name}", genre, reference=reference, match_reference=match_reference)
    log(f"  {main_rep['before']['integrated_lufs']} → {main_rep['after']['integrated_lufs']} LUFS, TP {main_rep['after']['true_peak_dbtp']} dBTP")
    for n in main_rep["notes"]:
        log("⚠ " + n)
        warnings.append("完整版母带：" + n)
    matched = main_rep["matchering_applied"]
    if reference and not matched:
        warnings.append(f"给了 --reference，但 Matchering 没有运行：{main_rep.get('matchering_skip_reason') or '原因见母带报告'}")
    extra = {"source_codec": src_codec, "pre_gain_db": main_rep["pre_gain_db"], "matchering_applied": matched, "converged": main_rep["converged"],
             "matchering_requested": bool(reference), "matchering_skip_reason": main_rep.get("matchering_skip_reason"),
             "max_gain_reduction_db": main_rep["limiter"]["max_gain_reduction_db"], "source_clipped_samples": src_clip}
    qc_main = qc_gate.run_gate(Path(main_rep["outputs"]["master_24bit"]), genre_id, qc_dir, ref_a, extra, label=f"{name}_main", audit_path=audit_path or False)
    log("  QC 完整版: " + qc_main["verdict"]["text"])
    waived = [waiver_line("完整版", c, w) for c, w in split_fails(qc_main, pj)[1]]

    inst_rep = qc_inst = None
    inst_src = mix_dir / "instrumental.wav"
    if has_stems and inst_src.exists():
        log("母带: 伴奏版 …")
        inst_rep = master_mod.process(inst_src, m_dir / "instrumental", f"{name}_instrumental", genre)
        for n in inst_rep["notes"]:
            log("⚠ " + n)
            warnings.append("伴奏母带：" + n)
        qc_inst = qc_gate.run_gate(Path(inst_rep["outputs"]["master_24bit"]), genre_id, qc_dir, None,
                                   {"source_codec": stems_codec(spec), "pre_gain_db": inst_rep["pre_gain_db"], "converged": inst_rep["converged"],
                                    "max_gain_reduction_db": inst_rep["limiter"]["max_gain_reduction_db"]}, label=f"{name}_instrumental", audit_path=False)
        log(f"  {inst_rep['before']['integrated_lufs']} → {inst_rep['after']['integrated_lufs']} LUFS; QC: {qc_inst['verdict']['text']}")
        waived += [waiver_line("伴奏版", c, w) for c, w in split_fails(qc_inst, pj)[1]]
        if matched:
            warnings.append("伴奏版没有做 Matchering 对标，音色可能与完整版不同")
        elif matchering_bridge.state(main_rep)[1]:
            warnings.append("伴奏版没有做匹配 EQ（--match-reference），音色可能与完整版不同")
    for t in waived:
        log("  " + t)
    if waived:
        results["qc_waived"] = waived

    log("打包工程 …")
    packed = None
    try:
        packed = pack_project.pack(project, take=src.name)
        for f in packed["flags"]:
            log("⚠ " + f)
            warnings.append("工程：" + f)
    except SystemExit as e:
        msg = f"工程打包失败: {e}"
        problems.append(msg)
        log("⛔ " + msg)

    log("整理交付目录 …")
    D.mkdir(parents=True, exist_ok=True)
    copy_files(m_dir / "main", D / "01_final_music", ("*_master_24bit.wav", "*_master_16bit_dither.wav", "*_preview_320k.mp3"))
    produced = ["01_final_music"]
    if inst_rep:
        copy_files(m_dir / "instrumental", D / "02_instrumental", ("*_master_24bit.wav", "*_master_16bit_dither.wav", "*_preview_320k.mp3"))
        produced.append("02_instrumental")
    if has_stems and stems_rep:
        used, silent, _unrec = stems_build.select_stems(project / "05_stems")
        voc = D / "03_vocals"
        voc.mkdir(parents=True, exist_ok=True)
        stems_out = D / "04_stems"
        stems_out.mkdir(parents=True, exist_ok=True)
        for u in used + silent:  # the delivered stems are the Suno files as downloaded, placeholders included
            shutil.copy2(u["path"], stems_out / Path(u["path"]).name)
        for u in used:
            if u["role"] in ("lead_vocals", "backing_vocals"):
                shutil.copy2(u["path"], voc / Path(u["path"]).name)
        if (mix_dir / "acapella.wav").exists():
            x, sr = read_audio(mix_dir / "acapella.wav")
            pk = float(np.max(np.abs(x))) or 1.0
            write_wav(voc / "acapella_sum_24bit.wav", x * min(1.0, 10 ** (-1.0 / 20) / pk), sr, "PCM_24")  # peak <= -1 dBFS, not loudness-mastered
        buses = stems_out / "buses"
        buses.mkdir(exist_ok=True)
        arrs = [(f, *read_audio(f)) for f in sorted(mix_dir.glob("bus_*.wav"))]
        if arrs:
            peak = max(float(np.max(np.abs(a))) for _, a, _ in arrs) or 1.0
            scale = min(1.0, 10 ** (-1.0 / 20) / peak)
            for f, a, sr in arrs:
                write_wav(buses / (f.stem + "_24bit.wav"), a * scale, sr, "PCM_24")
        produced += ["03_vocals", "04_stems"]
    if packed:
        produced.append("05_project")
    rep_dir = D / "06_reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    produced.append("06_reports")
    for f in (project / "01_analysis").glob("*.json"):
        shutil.copy2(f, rep_dir / f.name)
    if audit_path and (project / "01_analysis" / "audit.md").exists():
        shutil.copy2(project / "01_analysis" / "audit.md", rep_dir / "audit.md")
    copy_files(qc_dir, rep_dir, ("*.md", "*.json"))
    for f in ("takes.csv",):
        if (project / f).exists():
            shutil.copy2(project / f, rep_dir / f)
    for f in m_dir.glob("*/*_master-report.json"):
        shutil.copy2(f, rep_dir / f.name)
    if (mix_dir / "stems-report.json").exists():
        shutil.copy2(mix_dir / "stems-report.json", rep_dir / "stems-report.json")

    ok = qc_ok(qc_main, pj) and qc_ok(qc_inst, pj) and not problems
    pj = read_json(project / "project.json", {})
    if (pj.get("post_promoted") or {}).get("version") == "post":   # 重跑以后主版本又是原整曲母带，别让记录和文件对不上
        pj["post_promoted"] = {**pj["post_promoted"], "version": "original", "reset": f"{now_iso()} 重跑 finish，主版本回到原整曲母带"}
        warnings.append("以前选过重混版做主版本；这次重跑以后主版本又是原整曲母带，要换回重混版：听过以后再跑 --promote post")
    pj["status"] = "TECH_PASS" if ok else "MASTERED"  # TECH_PASS = technical checks passed (end state since 2026-11-24)
    write_json(project / "project.json", pj)
    shutil.copy2(project / "project.json", rep_dir / "project.json")
    if ok:   # 2026-11-17: write the design area and audit back into the ledger (ledger_writeback); never blocks the delivery
        try:
            import creative_switches
            if creative_switches.enabled("ledger_writeback", project):
                import ledger
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = ledger.main(["--projects", str(project.parent), "add", str(project)])  # the project's own projects folder, never the default
                if rc == 0:
                    results["ledger_writeback"] = "已写回账本"
                else:
                    warnings.append(f"账本写回没有成功（ledger add 返回 {rc}），不影响交付；可手动 sp.py ledger add")
        except (Exception, SystemExit) as e:  # noqa: BLE001  argparse exits with SystemExit; it must not end the delivery
            warnings.append(f"账本写回失败（不影响交付）：{e!r}")
    inst_desc = "伴奏母带"
    if stems_rep:
        inst_desc += "（直接用 Suno 的 instrumental 文件）" if stems_rep["instrumental_source"] == "instrumental_file" else "（由分轨相加重建，不是整曲减去人声）"
    dir_desc = {
        "01_final_music": "最终音乐（24-bit、16-bit 抖动、MP3 试听）", "02_instrumental": inst_desc, "03_vocals": "主唱/和声分轨 + 清唱合成",
        "04_stems": "Suno 分轨原文件 + 总线分轨", "05_project": "REAPER 工程 + 媒体", "06_reports": "QC / 分析 / 日志 / 权利记录",
    }
    if packed and not packed["stem_tracks"]:
        dir_desc["05_project"] = "仅含整曲的占位工程（没有分轨，不能用来混音）"
    elif packed and not has_stems:
        dir_desc["05_project"] = "REAPER 工程（含未合成的分轨，见下方问题）"
    results.update(
        finished=now_iso(),
        technical_pass=ok,
        outputs={k: str(D / k) for k in produced},
        reminders=[
            "盲听清单（taste-rubric.md）、人声检查还要你来听",
            "质检阈值是待确认假设（release-spec.md）",
            "速度/段落标记：确认 project.json 的 bpm 与 sections 后重新运行 pack",
        ],
    )
    write_json(rep_dir / "finish-summary.json", results)
    if reference and matched:
        ref_note = f"\n> 本次用了 `--reference`（{main_rep['matchering']['engine']}，向该参考曲目对标），所以“与参考曲目频谱对标”不是独立检验。\n"   # : 写明引擎
    elif reference:
        ref_note = f"\n> 给了 `--reference`，但 Matchering **没有运行**（{main_rep.get('matchering_skip_reason') or '原因见下方提示'}），母带没有向参考曲目对标；频谱对标照常独立检验。\n"
    else:
        ref_note = ""
    if match_reference:
        kept = matchering_bridge.state(main_rep)[1]
        ref_note += f"\n> 给了 `--match-reference`（{Path(match_reference).name}）：" + ("主版本用了匹配 EQ，音色向它靠近了一些。这只说明更像它，不等于更好听。\n" if kept else "匹配 EQ 和默认链比有倒退，主版本**没有用它**（原因见下方提示）。\n")
    vetoes = [f"完整版未通过：{c['name']} = {c['value']}（要求 {c['limit']}）" for c in split_fails(qc_main, pj)[0]]
    warns = [f"完整版警告：{c['name']} = {c['value']}（要求 {c['limit']}）" for c in qc_main["checks"] if c["status"] == "WARN"]
    if qc_inst:
        vetoes += [f"伴奏版未通过：{c['name']} = {c['value']}（要求 {c['limit']}）" for c in split_fails(qc_inst, pj)[0]]
        warns += [f"伴奏版警告：{c['name']} = {c['value']}（要求 {c['limit']}）" for c in qc_inst["checks"] if c["status"] == "WARN"]
    stop_items = problems + vetoes
    stop_note = ("\n## ⛔ 本次的问题\n" + "\n".join(f"- {p}" for p in stop_items) + "\n") if stop_items else ""
    hint_items = waived + warns + warnings + spec["flags"]
    hint_note = ("\n## ⚠ 提示\n" + "\n".join(f"- {p}" for p in dict.fromkeys(hint_items)) + "\n") if hint_items else ""
    missing = "" if has_stems and stems_rep else "\n> 没有可用分轨：未生成 02_instrumental / 03_vocals / 04_stems。\n"
    stems_line = "\n> 伴奏和分轨可能是 Suno 重新生成的，不保证与完整版逐音一致；发行前请把伴奏对照完整版通听一遍。\n" if has_stems and stems_rep else ""
    au_step = results["steps"].get("audit") or {}
    audit_line = (f"- 生成后审计（母带前的整曲，只作信息）: AI 默认旗标 {'、'.join(au_step.get('flags') or []) or '无'}，照做率 {au_step.get('compliance_rate')}，见 06_reports/audit.md\n"
                  if au_step.get("path") else "")
    (D / "README.md").write_text(
        f"# {pj.get('name', name)} — 交付包\n\n- 生成: {now_iso()}\n- 选定整曲: {src.name}\n- 技术验收: {('通过（TECH_PASS' + (f'，含 {len(waived)} 项用户已豁免' if waived else '') + '）') if ok else '未通过'}，明细见 06_reports/*qc-report.md\n{audit_line}\n"
        "| 目录 | 内容 |\n|---|---|\n" + "".join(f"| {d} | {dir_desc[d]} |\n" for d in produced) + missing + ref_note + stems_line + stop_note + hint_note +
        "\n> 盲听清单、人声检查要你来听。质检阈值是待确认假设。\n",
        encoding="utf-8",
    )
    log(("技术验收通过" if ok else "技术验收未通过") + f" → {D}")
    return results


def run_audit(project: Path, src: Path, has_stems: bool, results: dict, warnings: list[str]) -> Path | None:
    """母带前对选定整曲跑 form_audit（设计稿 6.8）。失败不阻断，只记录原因。上一轮的 audit.json 先删掉，免得失败时留下旧结果。"""
    out = project / "01_analysis"
    out.mkdir(exist_ok=True)
    for f in ("audit.json", "audit.md"):   # removed even when the audit is off, so an old result never ships (r3 review)
        (out / f).unlink(missing_ok=True)
    try:
        import creative_switches
        if not creative_switches.enabled("post_audit", project):
            log("生成后审计已关（switches.yaml 的 post_audit 是 off），跳过")
            return None
    except Exception:  # noqa: BLE001  a broken switches file must not silently drop the audit
        pass
    log("生成后审计（form_audit）…")
    try:
        import form_audit

        au = form_audit.audit(src, project, (project / "05_stems") if has_stems else None)
        write_json(out / "audit.json", au)
        (out / "audit.md").write_text(form_audit.render_md(au), encoding="utf-8")
        for line in form_audit.summary_lines(au):
            log("  " + line)
        results["steps"]["audit"] = {"path": str(out / "audit.json"), "flags": au["flags"], "strong_flags": au["strong_flags"],
                                     "compliance_rate": au["compliance"]["rate"]}
        return out / "audit.json"
    except Exception as e:  # noqa: BLE001  审计失败不影响后处理
        msg = f"生成后审计没有完成（不影响后处理）：{type(e).__name__}: {e}"
        log("⚠ " + msg)
        warnings.append(msg)
        results["steps"]["audit"] = {"error": f"{type(e).__name__}: {e}"}
        return None


# ---- 后期重混（2026-12-22）：都是可选的，不加参数、project.json 没写 post 时不会走到这里
def post_settings(pj: dict, flag: bool | None, mode: str | None, upgrade: bool | None = None) -> dict | None:
    """这次要不要跑后期重混。命令行写了听命令行，没写看 project.json 的 post。"""
    c = pj.get("post") if isinstance(pj.get("post"), dict) else {}
    if flag is False or (flag is None and mode is None and not upgrade and c.get("enabled") is not True):
        return None
    return {"mode": mode or c.get("mode") or "anchor", "family": c.get("family"), "upgrade": c.get("upgrade") is True if upgrade is None else upgrade}


def keep_upgrade(arc: Path, mix_dir: Path, warnings: list[str]) -> None:
    """归档会把 06_mix 整个搬走，里面有两样不是 finish 自己做的：做好的伴奏升级层、（可能改过的）混音计划。层拷一份回来接着用，计划说清楚在哪。"""
    if (arc / "upgrade" / "upgrade-layers.yaml").is_file():
        shutil.copytree(arc / "upgrade", mix_dir / "upgrade", dirs_exist_ok=True)   # 拷贝，不搬也不做硬链接：中途失败要能原样还原
        log("以前做好的伴奏升级（06_mix/upgrade）拷了一份回来，后期重混照样会用；分轨换过的话会自动不用")
    plan = arc / "post" / "mix-plan.yaml"
    if plan.is_file():
        warnings.append(f"上一轮后期重混的计划在 {plan}。改过它、要接着用，就跑 sp.py post <项目> --plan <那个文件>；finish --post 每次都重新算计划")


def run_post(project: Path, name: str, results: dict, cfg: dict, genre_id: str | None = None, reference: Path | None = None, match_reference: Path | None = None) -> None:
    """在做完的交付包旁边再出一版重混，母带的模板、参考曲和这次 finish 用的一样。失败只记一条提示，不影响已经做好的交付包。"""
    D, warn = project / "08_delivery", None
    log(f"后期重混（{cfg['mode']}）…")
    try:
        import post_run

        r = post_run.run(str(project), mode=cfg["mode"], family=cfg["family"], upgrade=cfg.get("upgrade", False), original_master=project / "07_master" / "main" / f"{name}_master_24bit.wav", genre_id=genre_id, reference=reference, match_reference=match_reference, log=lambda t: log("  " + str(t)))
        results["post"] = {"mode": r["mode"], "remix": r["remix"], "recommend": r["recommend"], "why": r["recommend_why"], "regressions": [b["what"] for b in r["regressions"]], "report": r["report"], "seconds": r["seconds"]}
        for f in ("post-report.md", "post-report.json"):
            shutil.copy2(project / "07_master" / "post" / f, D / "06_reports" / f)
        text = f"另外做了一版重混（{r['mode']}），在 07_master/post/remix/，没有换掉主版本。{'推荐原整曲版' if r['recommend'] == 'original' else '要听完再定'}：{r['recommend_why']}。报告和听题见 06_reports/post-report.md。" if r["remix"] else f"后期选了只做母带：没有重混版。技术验收：{r['qc']['text']}。"
        log("  " + text)
    except (Exception, SystemExit) as e:  # noqa: BLE001  the delivery is already done; a failed remix must not undo it
        warn = f"后期重混没有完成（不影响已有交付包）：{type(e).__name__}: {e}"
        log("⚠ " + warn)
        results["warnings"].append(warn)
        results["post"] = {"error": warn}
    write_json(D / "06_reports" / "finish-summary.json", results)
    readme = D / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "\n## 后期重混\n" + (warn or text) + "\n", encoding="utf-8")


def promote(project: Path, version: str, choice: str, by: str = "用户") -> dict:
    """把交付包的主版本换成重混版，或换回原整曲母带。换上去的就是 post 报告里那一份文件，哈希对不上就不换。"""
    pj = read_json(project / "project.json", {}) or {}
    name = pj.get("slug") or project.name
    m, D = project / "07_master", project / "08_delivery"
    dst, keep = D / "01_final_music", D / "01_final_music" / "original_master"
    pats = ("*_master_24bit.wav", "*_master_16bit_dither.wav", "*_preview_320k.mp3")
    if not choice.strip():
        raise SystemExit("--promote 要用 --choice 写上用户听完以后的原话，例如 --choice \"三题都选 X，用重混版\"")
    if not dst.is_dir():
        raise SystemExit(f"还没有交付包：{dst} 不存在，先跑 finish")
    rep = read_json(m / "post" / "post-report.json", {}) or {}
    if version == "post":
        src, label = m / "post" / "remix", f"{name}_post"
        wav = src / f"{name}_post_master_24bit.wav"
        if not rep.get("remix") or not wav.is_file():
            raise SystemExit("没有重混版：先跑 finish --post（或 sp.py post），听完再选")
        if rep.get("remix_sha256") != sha256_file(wav):
            raise SystemExit(f"{wav} 和 post 报告里登记的不是同一个文件，没有换。重跑 sp.py post 再听一遍")
        if (rep.get("take") or "") != (pj.get("selected_take") or pj.get("last_take")):
            raise SystemExit("重混版不是用现在选定的整曲做的，没有换。重跑 sp.py post")
        qc = read_json(m / "post" / f"{name}_post_qc-report.json", None)
    else:
        src, label = m / "main", f"{name}_main"
        wav = src / f"{name}_master_24bit.wav"
        if not wav.is_file():
            raise SystemExit(f"找不到原整曲母带: {wav}")
        qc = read_json(m / "qc" / f"{name}_main_qc-report.json", None)
    old = [f for pat in pats for f in sorted(dst.glob(pat))]
    copy_files(src, dst, pats)
    new = {f.name for pat in pats for f in src.glob(pat)}
    if version == "post":
        copy_files(m / "main", keep, pats)
    elif keep.is_dir():
        shutil.rmtree(keep)          # 里面只有 07_master/main 的拷贝，换回来以后主目录里就有
    for f in old:
        if f.name not in new:
            f.unlink()               # 07_master 里都有原件，这里删的是交付目录的拷贝
    pj["post_promoted"] = {"version": version, "by": by, "at": now_iso(), "choice": choice, "file": wav.name, "sha256": sha256_file(wav), "recommend_was": rep.get("recommend")}
    summary = read_json(D / "06_reports" / "finish-summary.json", {}) or {}
    qi = read_json(m / "qc" / f"{name}_instrumental_qc-report.json", None)
    ok = qc is not None and qc_ok({**qc, "label": label}, pj) and qc_ok({**qi, "label": f"{name}_instrumental"} if qi else None, pj) and not summary.get("problems")
    pj["status"] = "TECH_PASS" if ok else "MASTERED"
    write_json(project / "project.json", pj)
    shutil.copy2(project / "project.json", D / "06_reports" / "project.json")
    if version == "post":
        copy_files(m / "post", D / "06_reports", ("*_post_qc-report.*", "post-report.*"))
        shutil.copy2(src / f"{name}_post_master-report.json", D / "06_reports" / f"{name}_post_master-report.json")
    summary.update(technical_pass=ok, post_promoted=pj["post_promoted"])
    write_json(D / "06_reports" / "finish-summary.json", summary)
    readme = D / "README.md"
    line = f"- {pj['post_promoted']['at']}：主版本换成{'重混版' if version == 'post' else '原整曲母带'}（{wav.name}）。{by}选的，原话：{choice}。技术验收{'通过' if ok else '未通过'}" + ("；原来那份在 01_final_music/original_master/，伴奏版没有换" if version == "post" else "")
    old_text = readme.read_text(encoding="utf-8") if readme.is_file() else ""
    readme.write_text(old_text + ("" if "\n## 主版本更换记录\n" in old_text else "\n## 主版本更换记录\n") + line + "\n", encoding="utf-8")
    print(line[2:])
    return {"technical_pass": ok, "post_promoted": pj["post_promoted"]}


def finish(project: Path, genre_id: str | None, take: str | None, reference: Path | None, ref_analysis: Path | None,
           assign: dict[str, str] | None = None, stem_take: int | None = None, post: bool | None = None, post_mode: str | None = None,
           post_upgrade: bool | None = None, match_reference: Path | None = None) -> dict:
    LOG.clear()
    for label, p in (*(("--reference", r) for r in matchering_bridge.as_list(reference)), ("--ref-analysis", ref_analysis), ("--match-reference", match_reference)):
        if p and not Path(p).is_file():
            raise SystemExit(f"{label} 指向的文件不存在: {p}")
    pj = read_json(project / "project.json", {})
    genre_id = genre_id or pj.get("genre_template")
    genre = load_genre(genre_id)
    name = pj.get("slug") or project.name
    results: dict = {"project": name, "genre_template": genre["id"], "started": now_iso(), "steps": {}, "problems": [], "warnings": []}
    moved: list[tuple[Path, Path]] = []
    try:
        log(f"项目 {name} | 流派模板 {genre['id']}")
        spec = ingest_audio.ingest(project, assign=assign, stem_take=stem_take)
        s = spec["summary"]
        if s:
            log(f"导入: 整曲 {s['n_mix']}，分轨 {s['n_stems']}，未确定 {s.get('n_unknown', 0)}，实测采样率 {s['sample_rates_hz']}，位深 {s['bit_depths']}，编码 {s['codecs']}")
        for f in spec["flags"]:
            log("⚠ " + f)
        if spec["blocking"]:
            for b in spec["blocking"]:
                log("⛔ " + b)
            raise SystemExit("存在阻断项：已在任何处理之前停止，文件都没有改动。解决后重新运行 finish（--assign 会被记住）。\n  " + "\n  ".join(spec["blocking"]))
        results["steps"]["ingest"] = s

        pj = read_json(project / "project.json", {})  # ingest may have changed it; never write back a stale copy
        src, persist = choose_take(project, pj, spec, take)
        if persist:
            pj["selected_take"] = src.name
        pj["last_take"] = src.name  # what this run used; not a user choice
        write_json(project / "project.json", pj)
        log(f"选定整曲: {src.name}")

        for d in DERIVED:
            arc = archive_dir(project, d)
            if arc:
                moved.append((arc, project / d))
                log(f"上一轮的 {d} 已归档到 {arc}")
                if d == "06_mix":
                    keep_upgrade(arc, project / d, results["warnings"])
        res = _run(project, pj, spec, src, genre, genre_id, name, reference, ref_analysis, results, match_reference)
        cfg = post_settings(pj, post, post_mode, post_upgrade)
        if cfg:
            run_post(project, name, res, cfg, genre_id, reference, match_reference)
        return res
    except BaseException as e:
        if moved:
            log(f"⛔ 中途失败（{e!r}），恢复上一轮的输出")
            for d in DERIVED:
                shutil.rmtree(project / d, ignore_errors=True)
            for arc, orig in moved:
                try:
                    os.rename(arc, orig)
                except OSError as err:  # keep restoring the others; say which one is stuck (2026-11-17 review M7)
                    log(f"⚠ 没能把 {arc} 还原到 {orig}（{err}）；请手动搬回")
        for d in DERIVED:
            (project / d).mkdir(exist_ok=True)
        raise
    finally:
        log_text = "\n".join(LOG)
        (project / "01_analysis").mkdir(exist_ok=True)
        (project / "01_analysis" / "finish-log.txt").write_text(log_text, encoding="utf-8")
        rep_dir = project / "08_delivery" / "06_reports"
        if rep_dir.exists():
            (rep_dir / "finish-log.txt").write_text(log_text, encoding="utf-8")


def main(argv=None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--genre")
    ap.add_argument("--take", help="04_takes 里选定的整曲文件名（会记入 project.json 的 selected_take）")
    ap.add_argument("--assign", action="append", default=[], metavar="文件=角色", help="手动指定分轨角色并记住；可重复。有效值见 ingest --help")
    ap.add_argument("--stem-take", type=int, choices=[1, 2], help="双套 24 轨分轨只保留 Take 1 或 Take 2（与 ingest 相同并写入 project.json）")
    ap.add_argument("--reference", action="append", help="参考曲目音频（你合法持有），或存好的 .mgprofile；可以重复写几次给几首。Matchering 向它对标，按歌自己的采样率做；没装新引擎（.venv-mg）时只有 44.1 kHz 的歌能做。运行后频谱对标不再是独立检验")
    ap.add_argument("--match-reference", help="参考曲目音频：用本机的匹配 EQ 向它的频谱靠一半、单点不超过 2 dB，只对音色；有倒退就自动不用。伴奏版不做")
    ap.add_argument("--ref-analysis", help="analyze 对参考曲目生成的 JSON：只做独立的频谱对标验收，不改母带")
    ap.add_argument("--post", action=argparse.BooleanOptionalAction, default=None, help="做完以后再出一版重混（sp.py post），不替换主版本；--no-post 这次不做")
    ap.add_argument("--post-mode", choices=["anchor", "rebuild", "master-only"], help="重混的做法，写了就等于加 --post；默认 anchor")
    ap.add_argument("--post-upgrade", action=argparse.BooleanOptionalAction, default=None, help="重混之前先做伴奏升级（sp.py upgrade），写了就等于加 --post")
    ap.add_argument("--promote", choices=["post", "original"], help="听完选过以后换主版本：post = 重混版，original = 换回原整曲母带。只换文件，不重新处理")
    ap.add_argument("--choice", default="", help="配合 --promote：用户的原话")
    ap.add_argument("--by", default="用户", help="配合 --promote：谁选的")
    args = ap.parse_args(argv)
    if args.promote:
        return 0 if promote(resolve_project(args.project), args.promote, args.choice, args.by)["technical_pass"] else 1
    try:
        assign = dict(a.rsplit("=", 1) for a in args.assign)
    except ValueError:
        raise SystemExit("--assign 格式应为 文件=角色")
    res = finish(resolve_project(args.project), args.genre, args.take, [Path(r) for r in args.reference] if args.reference else None,
                 Path(args.ref_analysis) if args.ref_analysis else None, assign, stem_take=args.stem_take, post=args.post, post_mode=args.post_mode, post_upgrade=args.post_upgrade, match_reference=Path(args.match_reference) if args.match_reference else None)
    return 0 if res["technical_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
