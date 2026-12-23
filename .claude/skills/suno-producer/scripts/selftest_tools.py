"""scorecard_fill（sp.py scorecard）与 calibrate（sp.py calibrate）的自测。

用法:
  python -I selftest_tools.py

在临时目录里造 4 个假项目（合成的 audit.json、qc-report.json、takes.csv、project.json），SUNO_ROOT 指向临时目录，
不碰真实项目，不需要音频。打印 [PASS] / [FAIL]，最后一行“工具自测: N/M 通过”。全过返回 0，否则 1。
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

RESULTS: list[bool] = []


def expect(name: str, cond, detail="") -> None:
    ok = bool(cond)
    RESULTS.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"\n        {str(detail)[:600]}"))


# ============================================================== 合成数据
TAKES_HEADER = ("timestamp,take_id,suno_clip_id_or_url,model,variety,max_mode,vocal_gender,weirdness,style_influence,credits_used,downloaded_by,"
                "change_from_previous,auto_checks,score_style,score_arrangement,score_vocal,veto,decision,notes,round,batch,title,style_text,"
                "exclude_text,lyrics_sha256,parent_take,edit_tool,personalize,channel,motif,fault,var,audit_flags")
THRESHOLDS = {"A1_SHAPE_DB": 2.0, "A4_CHROMA_MIN": 0.9, "DROP_PROMINENCE_DB": 3.0, "H5_LOOP_SCORE": 0.92, "R4_MEDIAN_MS": 8.0, "FLAT_RANGE_LU": 3.0}


def make_audit(wav: str, flagged: dict, comp_rate=1.0, enough=True, sections=True, vocal_stem=True, first_chorus=40.0, bpm=124.0) -> dict:
    names = {"A1": "编制不变", "A2": "能量一路上升（没有下降）", "A4": "副歌每遍一样", "H5": "60 秒后循环", "H2": "一小节一个和弦到底", "R4": "全贴网格"}
    flags = [{"id": k, "name": names[k], "tier": "强规则" if k in ("A1", "A2", "A4") else "倾向", "flagged": flagged.get(k, False),
              "basis": "合成", "evidence": {"changes": 3} if k == "A1" else {}} for k in names]
    fl = [f["id"] for f in flags if f["flagged"]]
    items = []
    if sections:
        items = [{"name": "Verse 1", "start_s": 10.0, "end_s": first_chorus, "lufs": -16.0, "step_lu": None, "onset_density": 3.0},
                 {"name": "Chorus 1", "start_s": first_chorus, "end_s": first_chorus + 30, "lufs": -13.5, "step_lu": 2.5, "onset_density": 4.0},
                 {"name": "Verse 2", "start_s": first_chorus + 30, "end_s": first_chorus + 60, "lufs": -15.8, "step_lu": -2.3, "onset_density": 3.1},
                 {"name": "Chorus 2", "start_s": first_chorus + 60, "end_s": first_chorus + 90, "lufs": -13.2, "step_lu": 2.6, "onset_density": 4.2}]
    per_unit = [{"name": u["name"], "mix_ratio": 0.4, "stem_share": 0.6 if vocal_stem else None,
                 "vocal_to_mix_db": (-2.0 if vocal_stem else None)} for u in items]
    ev = 3 if enough else 2
    passed = round(comp_rate * ev)
    return {
        "tool": "form_audit", "version": 1, "analyzed": "2026-11-17T10:00:00+08:00", "wav": f"C:/fake/04_takes/{wav}", "project": None,
        "duration_s": 215.0, "sample_rate": 48000,
        "declared": {"bpm": 124, "key": "A minor"},
        "energy": {"segments_lufs": [-18, -16, -14, -15, -17, -14, -13, -16], "shape": "arch", "range_lu": 5.0, "drops": [{"t_s": 120.0}]},
        "sections": {"source": "project.json", "items": items, "chorus_minus_verse_lu": 2.5 if sections else None,
                     "first_chorus_s": first_chorus if sections else None, "candidate_boundaries_s": [] if sections else [30.0, 60.0]},
        "vocal_band": {"band_hz": [300, 3400], "stem": "lead_vocals" if vocal_stem else None, "per_unit": per_unit, "overall_mix_ratio": 0.42},
        "tempo": {"bpm_est": bpm, "bpm_refined": bpm, "candidates": [bpm / 2, bpm, bpm * 2], "declared_bpm": 124,
                  "bpm_match": "exact" if abs(bpm - 124) < 3 else "miss", "ambiguous": False},
        "compliance": {"bpm_ok": True, "bpm_match": "exact", "key_ok": True, "key_relation": "same", "energy_drop_ok": True if enough else None,
                       "exit_cues_ok": None, "evaluated": ev, "passed": passed, "rate": round(passed / ev, 3), "enough": enough},
        "ai_default_flags": flags, "flags": fl, "flag_count": len(fl), "strong_flags": [f for f in fl if f in ("A1", "A2", "A4")],
        "other_flag_count": len([f for f in fl if f not in ("A1", "A2", "A4")]), "thresholds": THRESHOLDS,
    }


def make_qc(label: str, audio: str, pre_master: bool, mono=("PASS", "-1.2 dB @ 125 Hz"), duration=215.0, dur_status="PASS",
            lufs=-14.0, tp=-1.2, genre="dance-pop-house") -> dict:
    def chk(name, status, value, limit, veto=False):
        return {"name": name, "status": status, "value": value, "limit": limit, "veto": veto, "note": ""}

    checks = [chk("integrated_loudness", "NA" if pre_master else "PASS", lufs, "-14.0 ± 0.5 LUFS"),
              chk("true_peak", "NA" if pre_master else ("PASS" if tp <= -1.0 else "FAIL"), tp, "≤ -1.0 dBTP"),
              chk("clipping", "NA" if pre_master else "PASS", 0, "≤ 0 samples"),
              chk("mono_fold_loss", mono[0], mono[1], "警告 > 3.0 dB，否决 > 6.0 dB", mono[0] == "FAIL"),
              chk("internal_silence", "PASS", "none", "每段 ≤ 1.0 s", True),
              chk("duration", dur_status, duration, "200.0–310.0 s", True),
              chk("tempo", "PASS", 124.0, "120–128 BPM")]
    return {"label": label, "genre_template": genre, "verdict": {"technical_pass": True, "text": "合成"}, "checks": checks,
            "analysis": {"path": f"C:/fake/{audio}", "sample_rate": 48000, "channels": 2, "duration_s": duration,
                         "stereo": {"correlation": 0.82, "worst_loss_db": -1.2, "worst_band_hz": 125},
                         "clipping": {"samples_ge_0.999": 3}, "musical": {"bpm_est": 124.0, "bpm_candidates": [62.0, 124.0, 248.0]}}}


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def make_project(root: Path, slug: str, genre="dance-pop-house", audit: dict | None = None, qc_pre: dict | None = None, qc_master: dict | None = None,
                 decisions: list[tuple[str, str]] | None = None, delivery=True, selected="take1.wav") -> Path:
    p = root / "projects" / slug
    for d in ("01_analysis", "02_brief", "04_takes", "07_master/qc"):
        (p / d).mkdir(parents=True, exist_ok=True)
    if delivery:
        (p / "08_delivery").mkdir(parents=True, exist_ok=True)
    write_json(p / "project.json", {"name": slug, "slug": slug, "genre_template": genre, "selected_take": selected, "status": "TECH_PASS"})
    if audit:
        write_json(p / "01_analysis" / "audit.json", audit)
    if qc_pre:
        write_json(p / "01_analysis" / "qc" / f"{qc_pre['label']}_qc-report.json", qc_pre)
    if qc_master:
        write_json(p / "07_master" / "qc" / f"{qc_master['label']}_qc-report.json", qc_master)
    lines = [TAKES_HEADER]
    for tid, dec in decisions or []:
        row = [""] * len(TAKES_HEADER.split(","))
        cols = TAKES_HEADER.split(",")
        row[cols.index("take_id")] = tid
        row[cols.index("decision")] = dec
        lines.append(",".join(row))
    (p / "takes.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(root.rglob("*")):
        if f.is_file():
            h.update(str(f.relative_to(root)).encode())
            h.update(f.read_bytes())
    return h.hexdigest()


def run_quiet(fn, argv) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(argv)
    return rc, buf.getvalue()


def row(text: str, key: str) -> str:
    """评分卡里以 key 开头的表格行的 take 列。"""
    for line in text.splitlines():
        if line.startswith("|") and line.strip("|").split("|")[0].strip().startswith(key):
            return line.strip().strip("|").split("|")[2].strip()
    return "<没找到行>"


def line_of(text: str, key: str) -> str:
    return next((l for l in text.splitlines() if key in l and l.lstrip().startswith("- [")), "<没找到>")


# ============================================================== 测试
def test_scorecard(root: Path) -> None:
    import scorecard_fill as sf

    # 项目 1：数据齐全
    p1 = make_project(root, "song-keep", audit=make_audit("take1.wav", {}),
                      qc_pre=make_qc("take1", "04_takes/take1.wav", True), qc_master=make_qc("song-keep_main", "07_master/main/x.wav", False),
                      decisions=[("take1", "KEEP")])
    rc, out = run_quiet(sf.main, [str(p1)])
    f1 = p1 / "08_delivery" / "scorecard-filled.md"
    t = f1.read_text(encoding="utf-8") if f1.exists() else ""
    expect("scorecard: 返回 0 并写到 08_delivery/scorecard-filled.md", rc == 0 and f1.exists(), out)
    expect("scorecard: 第一行是“自动项已预填，听的项由用户答”", t.splitlines()[0].startswith("> 自动项已预填，听的项由用户答") if t else False, t[:200])
    expect("scorecard: 表头 take 列换成 take 名", "| take1.wav |" in t.replace("  ", " "), [l for l in t.splitlines() if "维度" in l][:1])
    expect("scorecard: 速度在区间 = 2（124 BPM，区间 120–128）", row(t, "速度在模板区间").startswith("2（") and "124.0" in row(t, "速度在模板区间"), row(t, "速度在模板区间"))
    expect("scorecard: 时长 = 2（qc 实测 215 s）", row(t, "时长在目标区间").startswith("2（") and "215" in row(t, "时长在目标区间"), row(t, "时长在目标区间"))
    expect("scorecard: 单声道折叠 = 2（带 dB 数值）", row(t, "单声道折叠无大损失").startswith("2（") and "dB" in row(t, "单声道折叠无大损失"), row(t, "单声道折叠无大损失"))
    expect("scorecard: 段落对比写 step_lu 事实、分数待听", row(t, "段落对比来自").startswith("待听") and "+2.5" in row(t, "段落对比来自"), row(t, "段落对比来自"))
    expect("scorecard: 首个副歌 0:40 = 2", row(t, "首个副歌").startswith("2（") and "0:40" in row(t, "首个副歌"), row(t, "首个副歌"))
    expect("scorecard: A1 / A4 未出现 = 2", row(t, "段落有进有出").startswith("2（") and row(t, "每遍副歌编制差一项").startswith("2（"),
           (row(t, "段落有进有出"), row(t, "每遍副歌编制差一项")))
    expect("scorecard: AI 默认旗标无 = 2", row(t, "AI 默认旗标").startswith("2（无旗标"), row(t, "AI 默认旗标"))
    expect("scorecard: 照做率 3/3 = 2", row(t, "照做率").startswith("2（照做率 3/3"), row(t, "照做率"))
    vb = row(t, "人声与伴奏平衡")
    expect("scorecard: 人声与伴奏平衡按人声分轨换算（−2 dB 占比 → 约 +2.3）并给分", vb.startswith("2（") and "+2.3" in vb, vb)
    expect("scorecard: 听的项留空（流派辨识度、音准）", row(t, "流派辨识度") == "" and row(t, "音准") == "", (row(t, "流派辨识度"), row(t, "音准")))
    expect("scorecard: 五道听题与盲听清单原样保留", "1. 哪一条更能跟着哼题眼" in t and "12 项，允许最多 2 项“轻微”" in t)
    expect("scorecard: 一票否决行写了自动结论但没打勾", line_of(t, "单声道折叠任一频段").startswith("- [ ]") and "自动：未触发" in line_of(t, "单声道折叠任一频段"),
           line_of(t, "单声道折叠任一频段"))
    expect("scorecard: 母带后真峰值读母带 qc（-1.2 dBTP，未触发）", "-1.2" in line_of(t, "母带后真峰值") and "未触发" in line_of(t, "母带后真峰值"), line_of(t, "母带后真峰值"))
    expect("scorecard: 极致线技术一行满足并打勾", line_of(t, "技术：").startswith("- [x]") and "48000 Hz" in line_of(t, "技术："), line_of(t, "技术："))
    expect("scorecard: 削波在选曲阶段只写事实不打勾", line_of(t, "削波").startswith("- [ ]"), line_of(t, "削波"))

    # 项目 2：A2 出现、照做率样本不足、没有 qc、没有人声分轨、速度不在区间但倍速候选在
    p2 = make_project(root, "song-cut", audit=make_audit("take1.wav", {"A2": True}, enough=False, vocal_stem=False, bpm=62.0),
                      decisions=[("take1", "淘汰")])
    rc, _ = run_quiet(sf.main, [str(p2)])
    t2 = (p2 / "08_delivery" / "scorecard-filled.md").read_text(encoding="utf-8")
    expect("scorecard: A2 出现 → AI 默认旗标 = 0", row(t2, "AI 默认旗标").startswith("0（") and "A2" in row(t2, "AI 默认旗标"), row(t2, "AI 默认旗标"))
    expect("scorecard: enough=false → 照做率写“样本不足”", row(t2, "照做率").startswith("样本不足"), row(t2, "照做率"))
    expect("scorecard: 没有 qc 报告 → 单声道折叠写“无数据”", row(t2, "单声道折叠无大损失").startswith("无数据"), row(t2, "单声道折叠无大损失"))
    expect("scorecard: 没有人声分轨 → 人声平衡写“无数据”", row(t2, "人声与伴奏平衡").startswith("无数据"), row(t2, "人声与伴奏平衡"))
    expect("scorecard: 62 BPM 不在区间、倍速 124 在 → 1", row(t2, "速度在模板区间").startswith("1（"), row(t2, "速度在模板区间"))
    expect("scorecard: 没有 qc 时时长退到 audit 时长 + 模板区间", row(t2, "时长在目标区间").startswith("2（audit"), row(t2, "时长在目标区间"))
    expect("scorecard: 照做率极致线样本不足不打勾", line_of(t2, "照做率 ≥80%").startswith("- [ ]") and "样本不足" in line_of(t2, "照做率 ≥80%"), line_of(t2, "照做率 ≥80%"))

    # 项目 3：没有 08_delivery、没有 audit 也没有 qc，用歌名解析（SUNO_ROOT）
    p3 = make_project(root, "song-empty", audit=None, delivery=False, decisions=[("take1", "")])
    rc, out = run_quiet(sf.main, ["song-empty"])
    f3 = p3 / "01_analysis" / "scorecard-filled.md"
    t3 = f3.read_text(encoding="utf-8") if f3.exists() else ""
    expect("scorecard: 按歌名找到项目；没有 08_delivery 时写 01_analysis", rc == 0 and f3.exists(), out)
    auto_rows = ["速度在模板区间", "时长在目标区间", "单声道折叠无大损失", "AI 默认旗标", "照做率", "段落有进有出"]
    expect("scorecard: 没有数据的自动格一律“无数据”，不编", all(row(t3, k).startswith("无数据") for k in auto_rows), {k: row(t3, k) for k in auto_rows})

    # 项目 4：--take 选对 audit、mono FAIL 打勾否决、--out 自定义
    p4 = make_project(root, "song-takes", audit=make_audit("take2.wav", {"A1": True, "H5": True}, comp_rate=0.67),
                      qc_pre=make_qc("take2", "04_takes/take2.wav", True, mono=("FAIL", "-7.5 dB @ 80 Hz"), duration=150.0, dur_status="FAIL"),
                      decisions=[("take1", "CUT"), ("take2", "保留")], selected=None)
    old = p4 / "01_analysis" / "old" / "audit.json"
    write_json(old, make_audit("take1.wav", {}))
    os.utime(old, (1, 1))  # 旧文件：按 --take 仍要选中它
    outp = root / "out" / "sc.md"
    rc, _ = run_quiet(sf.main, [str(p4), "--take", "take1.wav", "--out", str(outp)])
    t4a = outp.read_text(encoding="utf-8") if outp.exists() else ""
    expect("scorecard: --out 写到指定文件；--take take1 选中 take1 的 audit（无旗标）", rc == 0 and row(t4a, "AI 默认旗标").startswith("2（"), row(t4a, "AI 默认旗标"))
    rc, _ = run_quiet(sf.main, [str(p4), "--take", "take2.wav"])
    t4 = (p4 / "08_delivery" / "scorecard-filled.md").read_text(encoding="utf-8")
    expect("scorecard: --take take2 → A1 出现 = 0，旗标 = 0", row(t4, "段落有进有出").startswith("0（") and row(t4, "AI 默认旗标").startswith("0（"),
           (row(t4, "段落有进有出"), row(t4, "AI 默认旗标")))
    expect("scorecard: 照做率 2/3 → 1", row(t4, "照做率").startswith("1（"), row(t4, "照做率"))
    expect("scorecard: 单声道 FAIL → 格子 0 分，否决行打勾", row(t4, "单声道折叠无大损失").startswith("0（") and line_of(t4, "单声道折叠任一频段").startswith("- [x]"),
           (row(t4, "单声道折叠无大损失"), line_of(t4, "单声道折叠任一频段")))
    expect("scorecard: 时长 FAIL → 0 分，时长否决打勾", row(t4, "时长在目标区间").startswith("0（") and line_of(t4, "段落被提前截断").startswith("- [x]"),
           (row(t4, "时长在目标区间"), line_of(t4, "段落被提前截断")))
    expect("scorecard: 没有母带 qc → 母带后真峰值待判", "无数据" in line_of(t4, "母带后真峰值") and line_of(t4, "母带后真峰值").startswith("- [ ]"), line_of(t4, "母带后真峰值"))


def test_calibrate(root: Path) -> None:
    import calibrate as cal

    proj = root / "projects"
    # 现在 projects 下：song-keep(KEEP)、song-cut(淘汰)、song-empty(无 audit)、song-takes(保留，take2 的 audit 较新)
    # 先只留 2 首有效 → 样本不足
    tmp2 = root / "few"
    for s in ("song-keep", "song-cut", "song-empty"):
        shutil.copytree(proj / s, tmp2 / s)
    rc, out = run_quiet(cal.main, ["--projects", str(tmp2)])
    expect("calibrate: 2 首有效 → 只打印“样本不足（2 首），先攒到 3–5 首”", rc == 0 and out.strip() == "样本不足（2 首），先攒到 3–5 首", out)

    # 补到 5 首：再加 1 首 KEEP（A2 出现）和 1 首 CUT（A1 出现）
    make_project(root, "song-keep2", audit=make_audit("take1.wav", {"A2": True}, comp_rate=1.0), decisions=[("take1", "KEEP")])
    make_project(root, "song-cut2", audit=make_audit("take1.wav", {"A1": True, "A2": True}, comp_rate=0.33), decisions=[("take1", "CUT")])
    before = tree_hash(proj)
    rc, out = run_quiet(cal.main, ["--projects", str(proj), "--json"])
    try:
        js = json.loads(out)
    except Exception:  # noqa: BLE001
        js = {}
    expect("calibrate: --json 可解析，n=5（song-empty 因为没有 audit 被跳过）", rc == 0 and js.get("n") == 5 and any(x["project"] == "song-empty" for x in js.get("skipped", [])), out[:400])
    g = js.get("groups", {})
    expect("calibrate: 中文结论归一（保留→KEEP，淘汰→CUT）", g == {"KEEP": 3, "ITERATE": 0, "CUT": 2}, g)
    a2 = js.get("flags", {}).get("A2", {})
    expect("calibrate: A2 在 KEEP 组 1/3、CUT 组 2/2", a2.get("KEEP", {}).get("n_flagged") == 1 and a2.get("KEEP", {}).get("n_judged") == 3
           and a2.get("CUT", {}).get("ratio") == 1.0, a2)
    a1 = js.get("flags", {}).get("A1", {})
    expect("calibrate: song-takes 取 take2 那行（保留）且读最新的 take2 audit（A1 出现）", a1.get("KEEP", {}).get("n_flagged") == 1, a1)
    cm = js.get("compliance", {})
    expect("calibrate: 照做率两组均值（KEEP 高于 CUT）", (cm.get("KEEP", {}).get("mean_rate") or 0) > (cm.get("CUT", {}).get("mean_rate") or 1), cm)
    sug = js.get("suggestions", [])
    expect("calibrate: 有建议，且照做率方向写对", any("照做率 KEEP 组均值" in s and "方向对" in s for s in sug), sug)
    expect("calibrate: 只读（项目树哈希不变）", tree_hash(proj) == before)

    # 让 A2 在 KEEP 组过半 → “阈值可能过严”
    make_project(root, "song-keep3", audit=make_audit("take1.wav", {"A2": True}), decisions=[("take1", "KEEP")])
    rc, out = run_quiet(cal.main, ["--projects", str(proj)])
    expect("calibrate: A2 在 KEEP 组 2/4 → 提示“阈值可能过严”并带当前阈值", rc == 0 and "A2 在 KEEP 组也有 50% 出现" in out and "阈值可能过严" in out
           and "DROP_PROMINENCE_DB=3.0" in out, out)
    expect("calibrate: 文本输出有歌数与旗标表", "参与统计: 6 首" in out and "旗标出现比例" in out, out[:300])
    rc, out = run_quiet(cal.main, ["--projects", str(root / "nope")])
    expect("calibrate: 目录不存在 → 样本不足（0 首），不报错", rc == 0 and "样本不足（0 首）" in out, out)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    RESULTS.clear()
    root = Path(tempfile.mkdtemp(prefix="sp-tools-selftest-"))
    old_env = os.environ.get("SUNO_ROOT")
    os.environ["SUNO_ROOT"] = str(root)
    try:
        import common

        common.SUNO_ROOT = root            # common 在 import 时就读了 SUNO_ROOT；已被别的模块先 import 时这里补上
        common.PROJECTS_DIR = root / "projects"
        for name, fn in (("scorecard", test_scorecard), ("calibrate", test_calibrate)):
            try:
                fn(root)
            except Exception as e:  # noqa: BLE001
                import traceback

                expect(f"{name}: 测试过程没有异常", False, traceback.format_exc())
                del e
    finally:
        if old_env is None:
            os.environ.pop("SUNO_ROOT", None)
        else:
            os.environ["SUNO_ROOT"] = old_env
        shutil.rmtree(root, ignore_errors=True)
    n, m = sum(RESULTS), len(RESULTS)
    print(f"工具自测: {n}/{m} 通过")
    return 0 if n == m and m > 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
