"""Self-test for the 2026-11-17 upgrade (sp.py selftest-upgrade).

Runs the area self-tests (selftest_flow.py, selftest_audio.py), then checks the integration done in char_budget.py
(upgrade_checks), sop_gate.py (preflight), chrome_device_guard.py (sp.py device), ledger.py (design area, devices),
sp.py (every command imports and has a main) and file_roles.py (zero-zombie register).
Standard library plus the skill's own dependencies. Uses a temporary SUNO_ROOT; never touches real projects.
"""
from __future__ import annotations

import importlib
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

RESULTS: list[tuple[bool, str, str]] = []


def expect(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name:<70} {detail}")


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


CARD = """## Settings
- Model: {model}
- Variety: Off
- Max Mode: On
- Personalize: Off

## Title
测试

## Style
Warm and slightly breathy Mandarin female mezzo vocal, close-mic in the verses. Mandopop ballad at 92 BPM with a laid-back groove{extra}. Fingerpicked nylon guitar answering each vocal line, soft felt piano bed. Wistful and tender, first chorus sparse and the final chorus full. Warm analog production in a small room with the vocal forward.

## Exclude
gang vocals, autotune

## Lyrics
[Intro - nylon guitar alone]

[Verse 1 - bed and voice]
窗台上那盆旧绿萝
又被你忘在雨里了

[Chorus - lift enters]
回来吧
回来吧

[Verse 2 - drums out]
窗台上那盆旧绿萝
又长出一片新叶子

[Chorus - answer joins]
回来吧
回来吧

[Outro - guitar alone]
[End]
"""


def card(model="v6", extra=""):
    return CARD.format(model=model, extra=extra)


def integration(tmp: Path) -> None:
    import char_budget as cb

    proj = tmp / "projects" / "demo"
    (proj / "02_brief").mkdir(parents=True)
    (proj / "03_suno_inputs").mkdir()
    (proj / "project.json").write_text(json.dumps({"name": "demo", "genre_template": "pop-mandopop"}), encoding="utf-8")
    brief_tpl = (HERE.parent / "templates" / "brief-creative.md").read_text(encoding="utf-8")
    (proj / "02_brief" / "brief-creative.md").write_text(brief_tpl, encoding="utf-8")

    issues = cb.upgrade_checks(card("v6-wild"), proj)
    expect("路由: 没有用户原话却写 v6-wild → ERROR", any(i["level"] == "ERROR" and "wild" in i["message"] for i in issues))
    filled = brief_tpl.replace("- user_requests：", "- user_requests：用户 2026-11-17 原话“这首走 wild”")
    (proj / "02_brief" / "brief-creative.md").write_text(filled, encoding="utf-8")
    issues = cb.upgrade_checks(card("v6-wild"), proj)
    expect("路由: user_requests 有原话时 v6-wild 不报 ERROR", not any(i["level"] == "ERROR" for i in issues))
    issues = cb.upgrade_checks(card("v6", " in D dorian"), proj)
    expect("D1: Style 写 dorian 而用户没要求 → WARN", any("dorian" in i["message"] for i in issues))
    (proj / "02_brief" / "brief-creative.md").write_text(filled.replace("这首走 wild", "Style 里写 dorian"), encoding="utf-8")
    issues = cb.upgrade_checks(card("v6", " in D dorian"), proj)
    expect("D1: 用户要求过 dorian 时不报", not any("dorian" in i["message"] for i in issues))
    issues = cb.upgrade_checks(card("v6", ", I–V–vi–IV"), proj)
    expect("乐理边界: Style 里的级数序列 → WARN", any("级数" in i["message"] for i in issues))
    issues = cb.upgrade_checks(card("v6"), proj)
    expect("设计区: 空模板报“没填”", any(i["field"] == "brief" and "没填" in i["message"] for i in issues))
    expect("编曲: 有退场提示、副歌提示各不相同时不报", not any("退场" in i["message"] or "完全一样" in i["message"] for i in issues))
    same = card("v6").replace("[Chorus - answer joins]", "[Chorus - lift enters]").replace("[Verse 2 - drums out]", "[Verse 2 - close]") \
        .replace("[Intro - nylon guitar alone]", "[Intro - warm]").replace("[Outro - guitar alone]", "[Outro - fade]")
    issues = cb.upgrade_checks(same, proj)
    expect("编曲: 副歌提示三遍一样 → WARN（A4）", any("完全一样" in i["message"] for i in issues))
    expect("编曲: 全曲没有退场提示 → WARN（A1）", any("退场" in i["message"] for i in issues))
    issues = cb.upgrade_checks(card("v6").replace("- Personalize: Off\n", ""), proj)
    expect("Personalize: 没写 Off → WARN", any("Personalize" in i["message"] for i in issues))
    issues = cb.upgrade_checks(card("v6"), proj)
    expect("lint-lyrics 已接进 check-input（不报“出错已跳过”）", not any("出错，已跳过" in i["message"] for i in issues))
    card_path = proj / "03_suno_inputs" / "suno-input.md"
    card_path.write_text(card("v6"), encoding="utf-8")
    rc, out = quiet(cb.main, [str(card_path)])
    expect("check-input 整体能跑（新检查挂在 main）", rc in (0, 1) and "结果:" in out, f"rc={rc}")

    import sop_gate as sg
    sg.PROJECTS = tmp / "projects"
    (proj / "rights.md").write_text("## G0 x\n| 素材 | 类型 | 来源 | 权利状态 | 允许用途 |\n|---|---|---|---|---|\n| 歌词 | 文 | 我 | 自有 | 上传 |\n", encoding="utf-8")
    rc, out = quiet(sg.preflight, "demo", None)
    expect("生成前核对: 只报告、不写许可文件", rc in (0, 1) and not list(tmp.rglob("*permit*.json")), f"rc={rc}")
    rc, out = quiet(sg.permit_alias, ["demo"])
    expect("sp.py permit: 说明已停用并照常核对", "已停用" in out, "")

    import chrome_device_guard as g
    data = tmp / "browsers.json"
    data.write_text(json.dumps([{"deviceId": "a", "name": "Browser 1", "isLocal": True, "onThisComputer": True, "inUse": True},
                                {"deviceId": "b", "name": "Browser 2", "isLocal": True}]), encoding="utf-8")
    os.environ["CHROME_GUARD_STATE"] = str(tmp / "guard.json")
    g.STATE = tmp / "guard.json"
    rc, out = quiet(g.main, ["--browsers", str(data)])
    expect("sp.py device: 本机浏览器判为是，只报告", rc == 0 and "是本机浏览器" in out, "")
    data.write_text(json.dumps([{"deviceId": "a", "name": "Browser 1", "onThisComputer": True},
                                {"deviceId": "b", "name": "Browser 2", "onThisComputer": False, "inUse": True}]), encoding="utf-8")
    rc, out = quiet(g.main, ["--browsers", str(data)])
    expect("sp.py device: 别的电脑的浏览器判为否（退出码 1，不拦截）", rc == 1, "")

    import ledger
    (proj / "02_brief" / "brief-creative.md").write_text(
        filled.replace("- 主歌音步：", "- 主歌音步：8–9 字，重音落 2、4").replace("- 承担动机的乐器（= 签名声音）：", "- 承担动机的乐器（= 签名声音）：nylon guitar"),
        encoding="utf-8")
    d = ledger.design_of(proj)
    expect("账本: 读得到设计区（签名、主歌音步）", d.get("signature") == "nylon guitar" and d.get("verse_meter", "").startswith("8"), str(d))
    a = {"features": None}
    rec_a = {**ledger.features(card("v6")), "id": "x", "date": "2026-11-01", "design": d, "labels": {}}
    res = ledger.compare_records({**ledger.features(card("v6")), "design": d, "labels": {}}, [rec_a])
    expect("账本: 签名相同报“装置撞车”", res and any("装置撞车" in r for r in res[0]["reasons"]), str(res[0]["reasons"] if res else a))
    o = ledger.overused([rec_a, {**rec_a, "id": "y"}, {**rec_a, "id": "z"}])
    expect("账本: --overused 统计签名声音", any(k == "nylon guitar" for k, _ in o.get("signatures", [])), str(o.get("signatures")))

    # --- 2026-11-17 review fixes -------------------------------------------------------------------------------
    pj = json.loads((proj / "project.json").read_text(encoding="utf-8"))
    on_issues = cb.upgrade_checks(card("v6"), proj)
    (proj / "project.json").write_text(json.dumps({**pj, "creative": {"flow_layer": "off"}}), encoding="utf-8")
    off_issues = cb.upgrade_checks(card("v6"), proj)
    import lyric_lint
    lint_n = len(lyric_lint.lint(card("v6"), proj))
    expect("开关 flow_layer: on 时跑歌词检查、off 时不跑", lint_n > 0 and len(on_issues) - len(off_issues) == lint_n,
           f"on {len(on_issues)} / off {len(off_issues)} / lint {lint_n}")
    import finish
    import numpy as np
    import soundfile as sf
    wav = tmp / "tone.wav"
    sr = 22050
    sf.write(str(wav), (0.1 * np.sin(2 * np.pi * 220 * np.arange(sr * 30) / sr)).astype("float32"), sr)
    (proj / "project.json").write_text(json.dumps({**pj, "creative": {"post_audit": "off"}}), encoding="utf-8")
    off = finish.run_audit(proj, wav, False, {"steps": {}}, [])
    expect("开关 post_audit: off 时 finish 不跑审计、不写 audit.json", off is None and not (proj / "01_analysis" / "audit.json").exists())
    (proj / "project.json").write_text(json.dumps(pj), encoding="utf-8")
    on = finish.run_audit(proj, wav, False, {"steps": {}}, [])
    expect("开关 post_audit: on 时 finish 跑审计", on is not None and Path(on).exists(), str(on))

    led = tmp / "ledger-bom"
    led.mkdir()
    (led / "_ledger.jsonl").write_bytes(b"\xef\xbb\xbf" + json.dumps({"id": "first", "date": "2026-01-01"}).encode("utf-8") + b"\n")
    expect("账本: 带 BOM 的首行不丢", [r.get("id") for r in ledger.load(led)] == ["first"])

    import midi_sketch as ms
    plan = {"bpm": 96, "key": "C", "mode": "major", "sections": [{"name": "A", "bars": 1, "chords": ["I"], "melody": "C4:-1"}]}
    try:
        ms.build(plan)
        neg = False
    except ms.PlanError:
        neg = True
    expect("MIDI: 负时值报错，不会卡死", neg)
    expect("MIDI: 负数增量写成 0，不死循环", ms._vlq(-5) == b"\x00")

    expect("Style: 50% wet 能检出混音参数", bool(cb.MIX_PARAM_RE.search("reverb 50% wet")))
    i_bpm = cb.upgrade_checks(card("v6", ", BPM: 92"), proj)
    expect("Style: BPM: 92 报冒号标签，不报混音参数", any("冒号标签" in i["message"] for i in i_bpm) and not any("混音参数" in i["message"] for i in i_bpm))
    expect("Style: A-B-A 曲式字母不当和弦", not any("和弦序列" in i["message"] for i in cb.upgrade_checks(card("v6", ", A-B-A form"), proj)))
    expect("user_requests: “model” 不算要求了 “mode”", not cb._asked_for("model v6", ["mode"]))
    g = "## G0 x\n| 素材 | 类型 | 来源 | 权利状态 | 允许用途 |\n|---|---|---|---|---|\n| 歌词 | 文 | 我 | {} | 上传 |\n"
    expect("G0: “自有（待确认）”“已授权（仅非商用）”要上传时拦下", bool(sg.rights_problems(g.format("自有（待确认）"))) and bool(sg.rights_problems(g.format("已授权（仅非商用）")))
           and not sg.rights_problems(g.format("自有")))

    # --- 2026-11-17 r3 review fixes -----------------------------------------------------------------------------
    os.environ["SUNO_ROOT"] = str(tmp)
    expect("账本: 默认路径跟着运行时的 SUNO_ROOT 走（自测不碰真实账本）", ledger._paths(None)[1] == tmp / "projects" / "_ledger.jsonl", str(ledger._paths(None)[1]))
    import new_project
    qp = new_project.create_project("quick-song", None, "B", None, "quick")
    expect("快速试样: sp.py new --quick 写 workflow=quick，建在 SUNO_ROOT 下", json.loads((qp / "project.json").read_text(encoding="utf-8"))["workflow"] == "quick"
           and qp.parent == tmp / "projects")
    (qp / "02_brief" / "brief-creative.md").write_text(brief_tpl, encoding="utf-8")
    q_issues = cb.upgrade_checks(card("v6"), qp)
    expect("快速试样: 不要求策略卡、控制通道、曲风身份", not any(("策略卡" in i["message"] or "控制通道" in i["message"] or "曲风身份" in i["message"]) for i in q_issues)
           and any("题眼行" in i["message"] for i in q_issues))
    big = card("v6").replace("[Chorus - answer joins]", "[Chorus - biggest, layered harmonies]")
    expect("编曲: 标签写 biggest / layered harmonies 报“更大更满”", any("更大更满" in i["message"] for i in cb.upgrade_checks(big, proj)))
    two = cb.upgrade_checks(card("v6", ", reverb: hall, Vocals: female, Key: C"), proj)
    expect("Style: 同一行多个冒号标签都列出来", any("冒号标签" in i["message"] and "Key" in i["message"] and "Vocals" in i["message"] for i in two))
    expect("user_requests: 中文紧挨英文（“用mode”）也认", cb._asked_for("这首用mode写", ["mode"]))
    (proj / "02_brief" / "brief-creative.md").write_text(brief_tpl.replace("| 应答 | | | |\n", ""), encoding="utf-8")
    expect("四角色: 少一行时提醒", any("少了" in i["message"] for i in cb.upgrade_checks(card("v6"), proj)))
    (proj.parent / "_ledger.jsonl").write_text(json.dumps({"id": "old", "date": "2026-01-01"}) + "\n", encoding="utf-8")
    (proj / "02_brief" / "brief-creative.md").write_text(brief_tpl, encoding="utf-8")
    expect("账本比较: 账本里有歌而 2a 没写比较结果时提醒", any("ledger compare" in i["message"] for i in cb.upgrade_checks(card("v6"), proj)))
    import transcribe
    expect("转写: 越南语字母不被拆碎", transcribe.WORD_RE.findall("người yêu ơi") == ["người", "yêu", "ơi"])
    for bad_plan, label in (({"bpm": 96, "sections": [{"name": "A", "bars": 1, "bpm": 0, "chords": ["I"]}]}, "段内 bpm: 0"),
                            ({"bpm": 96, "sections": [{"name": "A", "bars": 1, "chords": ["I"], "melody": "C4:nan"}]}, "时值 nan")):
        try:
            ms.build(bad_plan)
            raised = False
        except ms.PlanError:
            raised = True
        expect(f"MIDI: {label} 报错", raised)
    expect("G0: “仅非商业”“非商业用途”“未获授权”要上传时拦下",
           all(sg.rights_problems(g.format(x)) for x in ("自有（仅非商业）", "已授权（非商业用途）", "未获授权")))
    expect("日文: 中黑点不算假名，中文歌词不被判成日语", lyric_lint.line_lang("中文・歌词") == "zh")
    sg_root = tmp / "sgroot"
    (sg_root / ".claude" / "hooks").mkdir(parents=True)
    old_file = sg.REMINDER_FILE
    sg.REMINDER_FILE = sg_root / ".claude" / "hooks" / "sop_reminder.txt"
    default = sg.reminder_text()
    sg.REMINDER_FILE.write_text("自定义提醒 SOP.md", encoding="utf-8")
    custom = sg.reminder_text()
    sg.REMINDER_FILE = old_file
    expect("sop_gate: 提醒措辞可由 sop_reminder.txt 覆盖，没有文件时用默认", custom == "自定义提醒 SOP.md" and "SOP.md" in default)

    import sp
    bad = []
    for name, spec in sp.COMMANDS.items():
        try:
            mod = importlib.import_module(spec[0])
            if not callable(getattr(mod, spec[2] if len(spec) > 2 else "main", None)):
                bad.append(name)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{name}: {e}")
    expect("sp.py: 每个命令的模块都能导入、入口函数存在", not bad, str(bad))


def area_tests() -> None:
    import subprocess
    for mod_name in ("selftest_flow", "selftest_audio", "selftest_tools"):
        script = HERE / f"{mod_name}.py"
        if not script.exists():
            expect(f"{mod_name}: 存在", False, str(script))
            continue
        p = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, env=dict(os.environ), timeout=900)
        out = p.stdout.decode("utf-8", errors="replace")
        tail = [l for l in out.splitlines() if "通过" in l][-1:] or [p.stderr.decode("utf-8", errors="replace")[-200:]]
        expect(f"{mod_name}: 全部通过", p.returncode == 0, tail[0].strip())


def roles() -> None:
    import file_roles as fr
    if not fr.REGISTER.exists():
        expect("零僵尸: 登记表存在", False, str(fr.REGISTER))
        return
    root = fr.default_root()
    got, missing, dead, bad = fr.audit(root, fr.load_register())
    expect("零僵尸: 每个文件都登记了角色", not missing, f"{len(missing)} 个未登记，例如 {missing[:3]}")
    expect("零僵尸: 登记表没有空登记", not dead, str(dead[:3]))
    expect("零僵尸: 角色代号都合法", not bad, str(bad[:3]))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory(prefix="sp-upgrade-") as t:
        tmp = Path(t)
        old = os.environ.get("SUNO_ROOT")
        os.environ["SUNO_ROOT"] = str(tmp)
        try:
            area_tests()
            integration(tmp)
            roles()
        finally:
            if old is None:
                os.environ.pop("SUNO_ROOT", None)
            else:
                os.environ["SUNO_ROOT"] = old
    n_ok = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n升级自测: {n_ok}/{len(RESULTS)} 通过")
    return 0 if n_ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
