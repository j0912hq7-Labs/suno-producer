"""Self-test for the music atom library and scripts/atoms.py (atomic upgrade P1a, 2026-11-21).

    sp.py selftest-atoms

Builds small throwaway libraries in a temp folder to check that the validator catches each kind of mistake, then
checks the real library in references/atoms/ (if it exists) for zero errors. It does not freeze any particular
atom, count or wording: the library is meant to grow and change.
"""
from __future__ import annotations

import re
import shutil
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import atoms  # noqa: E402

RESULTS: list[tuple[bool, str, str]] = []
SKIPS: list[str] = []


def expect(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


def skip(name: str) -> None:
    """A group that could not run here (no library installed): counted on its own, never as a PASS (P7f, review low 3)."""
    SKIPS.append(name)


GOOD = {
    "id": "R.micro.test-swing",
    "name": "测试摇摆",
    "what": "十六分音符前长后短",
    "seen_in": {"lofi": 0.8},
    "claims": {"pulse_grid": "swung-16", "tempo_band": [70, 98]},
    "suno": {"text": ["a lazy swung sixteenth groove"], "control": "request", "evidence": "社区无试听"},
    "tension": 1,
    "source": "selftest",
    "status": "assumption",
}


def _lib(tmp: Path, files: dict[str, list]) -> Path:
    root = tmp / "lib"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    real = atoms.DEFAULT_ROOT
    src_schema = real / "schema.yaml"
    src_compat = real / "compat.yaml"
    shutil.copy(src_schema, root / "schema.yaml")
    shutil.copy(src_compat, root / "compat.yaml")
    for name, data in files.items():
        (root / name).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return root


def _errs(root: Path, strict: bool = False) -> list[str]:
    rep, _ = atoms.validate(root, strict)
    return rep.errors


def _has(errs: list[str], needle: str) -> bool:
    return any(needle in e for e in errs)


def _first_artist() -> str | None:
    p = atoms.SKILL_DIR / "references" / "artist-blocklist.txt"
    if not p.exists():
        return None
    for line in p.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            return s.split("|")[0].split("\t")[0].strip()
    return None


def _p4_matrix(tmp: Path) -> None:
    """P4 (2026-11-21): section matrix core (atoms_matrix.py), af-rules.yaml, compose anchor roles, recipe write-back."""
    import atoms_matrix as M  # noqa: PLC0415
    import compose  # noqa: PLC0415
    import ledger as _ledger  # noqa: PLC0415

    real = atoms.DEFAULT_ROOT
    if not (real / "schema.yaml").exists():
        skip("P4 矩阵：真实原子库还没安装（跳过）")
        return
    _, al = atoms.load_library(real)
    cmp = compose.load_compat(real)
    for name, kind in (("Short Instrumental Intro", "intro"), ("Instrumental Break", "break"), ("Final Chorus", "chorus"),
                       ("Refrain", "chorus"), ("Pre-Chorus", "pre"), ("A2", "verse"), ("Guitar Solo", "break"), ("Outro", "outro")):
        expect(f"P4 段落类型：{name} → {kind}", M.section_kind(name) == kind, M.section_kind(name))
    raw = {"tempo": 92, "global": ["R.tempo.relaxed-80-100"],
           "sections": [{"name": "Intro", "atoms": ["T.inst.felt-piano"], "energy": 2},
                        {"name": "Verse 1", "add": ["T.inst.upright-bass"], "energy": 3},
                        {"name": "Pre-Chorus", "energy": 4},
                        {"name": "Chorus", "add": ["T.inst.melodica"], "drop": ["T.inst.felt-piano"], "energy": 6},
                        {"name": "Bridge", "atoms": ["T.inst.felt-piano"], "energy": 2},
                        {"name": "Chorus", "atoms": ["T.inst.melodica", "T.inst.upright-bass"], "energy": 7}]}
    m, errs, warns = M.normalize(raw, {"atoms": ["R.tempo.relaxed-80-100", "T.inst.felt-piano", "T.inst.cello"]}, al)
    s = m["sections"]
    expect("P4 矩阵：add / drop 按上一段增减", s[1]["own"] == ["T.inst.felt-piano", "T.inst.upright-bass"]
           and s[2]["own"] == s[1]["own"] and s[3]["own"] == ["T.inst.upright-bass", "T.inst.melodica"], str([x["own"] for x in s]))
    expect("P4 矩阵：global 每段都在", all("R.tempo.relaxed-80-100" in x["active"] for x in s))
    expect("P4 矩阵：配方外的原子、没放进去的原子都提醒", "T.inst.upright-bass" in m["extra"] and m["unplaced"] == ["T.inst.cello"]
           and any("没放进任何段落" in w for w in warns), str(warns))
    expect("P4 矩阵：换维模式记号", M.change_pattern(m)[0] == "intro>verse:T+" and M.change_pattern(m)[1] == "verse>pre:-+",
           str(M.change_pattern(m)))
    expect("P4 矩阵：公式弧（主歌静、预副歌升、副歌最大、桥段减）", M.formula_arc(m))
    flat = dict(raw, sections=[dict(x, energy=5) for x in raw["sections"]])
    expect("P4 矩阵：能量平的不算公式弧", not M.formula_arc(M.normalize(flat, None, al)[0]))
    expect("P4 矩阵：账本记录的段落提示也能认弧", M.cue_arc([["verse", ["quiet"]], ["chorus", ["biggest"]], ["bridge", ["subtract"]]])
           and not M.cue_arc([["chorus", ["biggest"]]]))
    expect("P4 矩阵：换维模式相似度", M.pattern_similarity(["a", "b"], ["a", "b"]) == 1.0 and M.pattern_similarity([], []) == 0.0)
    for bad_raw, needle in (({"sections": []}, "sections"), ({"sections": [{"name": "V", "energy": 11}]}, "energy"),
                            ({"sections": [{"name": "V", "atoms": ["X.nope.nope"]}]}, "原子库没有"),
                            ({"tempo": "96 BPM", "sections": [{"name": "V"}]}, "tempo"),
                            ({"sections": [{"name": "V", "atoms": "T.inst.erhu"}]}, "列表")):
        e2 = M.normalize(bad_raw, None, al)[1]
        expect(f"P4 矩阵：写错了报错（{needle}）", any(needle in x for x in e2), str(e2))
    over = {"sections": [{"name": "Chorus", "atoms": ["T.inst.felt-piano", "T.inst.upright-bass", "T.inst.cello", "T.inst.erhu",
                                                      "T.inst.melodica", "R.kit.trap-half-time"], "energy": 8}]}
    chk = M.section_checks(M.normalize(over, None, al)[0], al, cmp, True)
    expect("P4 按段：超过 6 层是 ERROR（C06）", any(x["code"] == "C06" and x["level"] == "ERROR" for x in chk), str(chk))
    expect("P4 按段：占人声频带的伴奏超过 1 件是 WARN（C07 在 compat 里是软规则）",
           any(x["code"] == "C07" and x["level"] == "WARN" for x in chk), str(chk))
    dl = {"sections": [{"name": "Verse", "atoms": ["R.perc.drumless", "T.inst.felt-piano", "T.inst.upright-bass", "T.inst.melodica",
                                                   "T.inst.woodblock", "V.stack.two-part"]}]}
    expect("P4 按段：不用鼓组不算层（R.perc.drumless）", not any(x["code"] == "C06" for x in M.section_checks(M.normalize(dl, None, al)[0], al, cmp)))
    pair = next(((x, c) for x in sorted(al) for c in al[x].get("conflicts") or [] if c in al and x[0] in "TR" and c[0] in "TR"), None)
    if pair:
        cc = M.section_checks(M.normalize({"sections": [{"name": "V", "atoms": list(pair)}]}, None, al)[0], al, cmp)
        expect("P4 按段：同段冲突是 ERROR（C10）", any(x["code"] == "C10" and x["level"] == "ERROR" for x in cc), str(pair))
    rep = {"sections": [{"name": "Chorus", "atoms": ["T.inst.erhu"]}, {"name": "Chorus", "atoms": list(over["sections"][0]["atoms"])}]}
    msgs = [x["message"] for x in M.section_checks(M.normalize(rep, None, al)[0], al, cmp)]
    expect("P4 按段：重名段落写明是第几段", any("第 2 段" in x for x in msgs), str(msgs))
    pairs, only_m, only_l = M.match_sections(s, ["Intro", "Verse 1", "Chorus", "Bridge", "Chorus", "Outro"])
    expect("P4 对齐：矩阵和歌词标签按顺序对齐", (1, 1) in pairs and 2 in only_m and 5 in only_l, str((pairs, only_m, only_l)))
    rules = M.load_af_rules()
    expect("P4 af-rules：集合里的 id 都在原子库里", not M.unknown_set_ids(rules, al), str(M.unknown_set_ids(rules, al)))
    expect("P4 af-rules：每个集合都不空", all(M.af_set(rules, n, al) for n in rules["sets"]),
           str([n for n in rules["sets"] if not M.af_set(rules, n, al)]))
    expect("P4 af-rules：AF01–AF09 的阈值都在", all(any(k.startswith(f"AF0{i}") for k in rules["thresholds"]) for i in range(1, 10)))
    expect("P4 生成器：和声节奏原子不能当调性中心", not compose.role_fits("H", "H.rhythm.chorus-doubles", al)
           and compose.role_fits("H", "H.mode.minor", al) and compose.role_fits("H", "H.pedal.tonic", al))
    proj = tmp / "p4proj"
    (proj / "02_brief").mkdir(parents=True)
    (proj / "project.json").write_text("{}", encoding="utf-8")
    (proj / "02_brief" / "atoms-recipe.yaml").write_text(chr(10).join([
        "# header", "tier: A", "scores: {novelty: 0.6}", "atoms: [R.tempo.relaxed-80-100, T.inst.felt-piano]", "matrix: null",
        "change_pattern: null", ""]), encoding="utf-8")
    M.write_back(proj, m)
    rec = _ledger.recipe_of(proj)
    expect("P4 回写：配方带上矩阵和换维模式，账本读得到", rec.get("change_pattern") == M.change_pattern(m)
           and len((rec.get("matrix") or {}).get("sections") or []) == 6, str(rec)[:200])
    # P6 review H1: the second write-back used to leave the old change_pattern items behind and break the YAML
    import copy as _copy  # noqa: PLC0415

    m2 = _copy.deepcopy(m)
    m2["sections"][0]["energy"] = (m2["sections"][0].get("energy") or 0) + 1
    M.write_back(proj, m2)
    M.write_back(proj, m)
    txt = (proj / "02_brief" / "atoms-recipe.yaml").read_text(encoding="utf-8")
    try:
        ok_yaml = isinstance(yaml.safe_load(txt), dict)
    except yaml.YAMLError:
        ok_yaml = False
    rec3 = _ledger.recipe_of(proj)
    expect("P6 审查 H1：连着回写三次，配方仍是合法 YAML，换维模式只留最后一份",
           ok_yaml and rec3.get("change_pattern") == M.change_pattern(m) and txt.count("change_pattern:") == 1, txt[-300:])
    expect("P4 回写：账本记下档位和新颖度（AF13 用）", rec.get("atoms_tier") == "A" and rec.get("atoms_novelty") == 0.6, str(rec)[:200])
    expect("P4 回写：保留配方开头的注释", (proj / "02_brief" / "atoms-recipe.yaml").read_text(encoding="utf-8").startswith("# header"))


def _p4_project(base: Path, name: str, recipe: dict, matrix: dict, lyrics: str | None, atoms_on: bool = True) -> Path:
    import json  # noqa: PLC0415

    proj = base / name
    (proj / "02_brief").mkdir(parents=True, exist_ok=True)
    (proj / "03_suno_inputs").mkdir(parents=True, exist_ok=True)
    pj = {"name": name, "genre_template": None, "workflow": "full"}
    # P7e: the matrix written below makes a project without the key a song of the atom flow, so "off" is said explicitly
    pj["creative"] = {"atoms": "on" if atoms_on else "off"}
    (proj / "project.json").write_text(json.dumps(pj, ensure_ascii=False), encoding="utf-8")
    (proj / "02_brief" / "atoms-recipe.yaml").write_text("# selftest\n" + yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False),
                                                       encoding="utf-8")
    (proj / "02_brief" / "atoms-matrix.yaml").write_text(yaml.safe_dump(matrix, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if lyrics is not None:
        (proj / "02_brief" / "lyrics.md").write_text(lyrics, encoding="utf-8")
    return proj


def _run_check(card: Path, *extra: str) -> tuple[int, str]:
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415

    import char_budget  # noqa: PLC0415

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = char_budget.main([str(card), *extra])
    return code, buf.getvalue()


def _p4_compile_and_checks(tmp: Path) -> None:
    """P4 (2026-11-21): sp.py compile (compile_card.py) and check-input's atom layer (atoms_checks.py)."""
    import json  # noqa: PLC0415

    import atoms_checks  # noqa: PLC0415
    import char_budget  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415
    import creative_switches  # noqa: PLC0415
    import midi_sketch  # noqa: PLC0415

    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P4 编译：真实原子库还没安装（跳过）")
        return
    base = tmp / "p4projects"
    base.mkdir()
    lyr = chr(10).join(["[Intro]", "", "[Verse 1]", "门口的饭盒还温着", "楼道里没有一个人", "", "[Chorus]", "谁在敲门", "谁在敲门",
                        "", "[Outro]", "饭盒还温着", ""])
    recipe = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "male", "language": "zh", "candidate": "c01",
              "locks": ["V.part.baritone"], "anchors": ["R.tempo.relaxed-80-100", "H.mode.minor", "M.hook.title-line"],
              "atoms": ["V.part.baritone", "V.timbre.airy", "V.timbre.warm", "R.tempo.relaxed-80-100", "H.mode.minor", "M.hook.title-line",
                        "R.perc.drumless", "R.micro.unquantized", "T.inst.felt-piano", "T.inst.upright-bass", "X.answer.gap-answer",
                        "P.space.wooden-room"], "scores": {"novelty": 0.78}}
    matrix = {"tempo": 92, "key": "A", "mode": "minor", "key_in_style": False, "language": "zh", "target_length": "3:20",
              "title": "饭盒", "mood": "tender and level",
              "global": ["V.part.baritone", "V.timbre.airy", "V.timbre.warm", "R.tempo.relaxed-80-100", "H.mode.minor", "M.hook.title-line",
                         "R.perc.drumless", "R.micro.unquantized", "P.space.wooden-room"],
              "sections": [{"name": "Intro", "atoms": ["T.inst.felt-piano"], "energy": 2},
                           {"name": "Verse 1", "add": ["T.inst.upright-bass"], "energy": 3},
                           {"name": "Chorus", "add": ["X.answer.gap-answer"], "energy": 5, "cue": "piano opens up"},
                           {"name": "Outro", "atoms": ["T.inst.felt-piano"], "energy": 2}]}
    proj = _p4_project(base, "fanhe", recipe, matrix, lyr)
    on = creative_switches.enabled("atoms", proj)
    res = CC.compile_project(proj)
    card = Path(res["card_path"])
    text = card.read_text(encoding="utf-8")
    secs = char_budget.parse_sections(text)
    style = secs.get("style", "")
    expect("P4 编译：输入卡五个小节都在", all(k in secs for k in ("settings", "title", "style", "exclude", "lyrics")), str(list(secs)))
    expect("P4 编译：基础检查没有 ERROR", not [i for i in char_budget.check(text) if i["level"] == "ERROR"],
           str([i["message"] for i in char_budget.check(text) if i["level"] == "ERROR"]))
    expect("P4 编译：标题用矩阵的 title", secs.get("title", "").strip() == "饭盒", secs.get("title", ""))
    expect("P4 编译：全曲只有一个 BPM，就是矩阵的 tempo", char_budget._bpms(style) == [92], str(char_budget._bpms(style)))
    expect("P4 编译：key_in_style 是 false 时 Style 不写调", not CC.KEY_RE.search(style), style)
    expect("P4 编译：人声句带语言词并合并音色（warm Mandarin male baritone vocal）",
           re.search(r"(?i)warm\b[^.]*\bmandarin male baritone vocal", style) is not None, style)
    expect("P4 编译：男声歌不用写着 female 的短语（V.timbre.airy）", not re.search(r"(?i)\bfemale\b", style), style)
    expect("P4 编译：不用鼓组的歌不写 drums（R.micro.unquantized）", not re.search(r"(?i)\bdrums?\b", style), style)
    expect("P4 编译：点名了这首没有的乐器的短语不进 Style（奚琴、小号）", not re.search(r"(?i)haegeum|trumpet", style), style)
    expect("P4 编译：没有合适短语的原子写进提醒", any("R.micro.unquantized" in w and "phrases" in w for w in res["warnings"]), str(res["warnings"]))
    expect("2212 编译：应答原子点名的乐器都不在这首里时，用不点名乐器的那句", "answering each vocal line" in style.lower()
           and not any("X.answer.gap-answer" in w for w in res["warnings"]), style)
    expect("P4 编译：情绪句放在制作句前面", style.find("Tender and level") < style.lower().find("wooden room"), style)
    tags = [l.strip() for l in secs.get("lyrics", "").splitlines() if l.strip().startswith("[")]
    expect("P4 编译：矩阵的 cue 原样进标签", "[Chorus - piano opens up]" in tags, str(tags))
    expect("P4 编译：按增减起草的提示（enters）", any(t.startswith("[Verse 1 - ") and "enters" in t for t in tags), str(tags))
    expect("P4 编译：标签都不超过 12 个词", all(len(t.strip("[]").split()) <= 12 for t in tags), str(tags))
    expect("P4 编译：结尾有 [End]", tags and tags[-1] == "[End]", str(tags[-3:]))
    expect("P4 编译：Settings 写了档位、Personalize Off、Variety Off、男声", all(s in secs["settings"] for s in
           ("- Tier: B", "- Personalize: Off", "- Variety: Off", "- Vocal Gender: Male")), secs["settings"])
    rec = yaml.safe_load((proj / "02_brief" / "atoms-recipe.yaml").read_text(encoding="utf-8"))
    expect("P4 编译：配方写回换维模式", isinstance(rec.get("change_pattern"), list) and rec["change_pattern"], str(rec.get("change_pattern")))
    expect("P4 编译：写了编译报告和本地后期单", (proj / "02_brief" / "compile-report.md").exists() and (proj / "02_brief" / "local-post.md").exists())
    res2 = CC.compile_project(proj)
    expect("P4 编译：已有输入卡不覆盖，写到 .compiled.md", Path(res2["card_path"]).name == "suno-input.compiled.md", res2["card_path"])
    CC.compile_project(proj, force=True)
    expect("P4 编译：--force 先把旧卡存进 _archive", any((proj / "03_suno_inputs" / "_archive").glob("suno-input.*.md")))
    bad = _p4_project(base, "bad", recipe, dict(matrix, sections=[{"name": "V", "energy": 99}]), lyr)
    try:
        CC.compile_project(bad)
        expect("P4 编译：矩阵有错就不编译、什么都不写", False)
    except CC.CompileError:
        expect("P4 编译：矩阵有错就不编译、什么都不写", not any((bad / "03_suno_inputs").iterdir()))
    inst = _p4_project(base, "inst", dict(recipe, vocal=False, vocal_gender=None), matrix, lyr)
    ri = CC.compile_project(inst)
    it = char_budget.parse_sections(Path(ri["card_path"]).read_text(encoding="utf-8"))
    expect("P4 编译：纯器乐 Style 以 Instrumental only. 开头", it["style"].startswith("Instrumental only."), it["style"][:60])
    expect("P4 编译：纯器乐歌词框留空、Exclude 先排 vocals", not it["lyrics"].strip() and it["exclude"].startswith("vocals"),
           repr(it["lyrics"][:40]) + " / " + it["exclude"])
    mid = _p4_project(base, "midi", recipe, dict(matrix, midi=True, sections=[dict(s, chords=["i", "VI", "III", "VII"]) for s in matrix["sections"]]), lyr)
    rm = CC.compile_project(mid)
    plan = yaml.safe_load(Path(rm["plan_path"]).read_text(encoding="utf-8")) if rm.get("plan_path") else None
    ok_plan = False
    try:
        ok_plan = bool(plan) and bool(midi_sketch.build(plan))
    except Exception:  # noqa: BLE001
        ok_plan = False
    expect("P4 编译：midi 为 true 时写和声计划，sp.py midi 排得出来", ok_plan, str(rm.get("plan_path")))
    pp = Path(rm["plan_path"])
    pp.write_text(pp.read_text(encoding="utf-8").replace("bars: 8", "bars: 4", 1), encoding="utf-8")   # a real edit (comments do not count)
    rm2 = CC.compile_project(mid)
    expect("P4 编译：改过的和声计划不被覆盖", Path(rm2["plan_path"]).name == "harmony-plan.compiled.yaml", str(rm2.get("plan_path")))
    expect("P4 编译：短名取名词中心（a soft woodblock like footsteps → soft woodblock）",
           CC.head_np("a soft woodblock like footsteps on the stairs") == "soft woodblock"
           and CC.head_np("a glassy music box melody") == "glassy music box", CC.head_np("a glassy music box melody"))
    # ---- check-input's atom layer
    if not on:
        skip("P4 预检：发散层总开关关着，原子层的用例跳过")
        return
    atoms_checks.reset()
    code, out = _run_check(card)
    expect("P4 预检：原子层打开时多一行配方和矩阵", "原子层（开关 atoms 打开）" in out, out[-300:])
    expect("P4 预检：原子层删掉 vocals-first（CB-06）和标签提示比例（CB-20）", "vocals first" not in out and "个标签带表演提示" not in out, out)
    jp = tmp / "p4.json"
    _run_check(card, "--json", str(jp))
    js = json.loads(jp.read_text(encoding="utf-8"))
    expect("P4 预检：原子层打开时 JSON 带规则编号", all(i.get("rule") for i in js["issues"]) and "atoms" in js, str(js["issues"][:2]))
    off = _p4_project(base, "off", recipe, matrix, lyr, atoms_on=False)
    (off / "03_suno_inputs" / "suno-input.md").write_text(text, encoding="utf-8")
    _run_check(off / "03_suno_inputs" / "suno-input.md", "--json", str(jp))
    js = json.loads(jp.read_text(encoding="utf-8"))
    expect("P4 预检：开关关着时 JSON 不多一个键（和 P4 之前一样）", all(set(i) == {"level", "field", "message", "group"} for i in js["issues"])
           and "atoms" not in js, str(js["issues"][:1]))
    code_off, out_off = _run_check(off / "03_suno_inputs" / "suno-input.md")
    expect("P4 预检：开关关着时没有原子层的行", "原子层" not in out_off and "AF0" not in out_off and "[INFO" not in out_off, out_off[-200:])
    over = _p4_project(base, "over", recipe, dict(matrix, sections=matrix["sections"][:3] + [{"name": "Outro", "atoms": [
        "T.inst.felt-piano", "T.inst.upright-bass", "T.inst.cello", "T.inst.erhu", "T.inst.melodica", "T.inst.woodblock"], "energy": 8}]), lyr)
    rov = CC.compile_project(over)
    atoms_checks.reset()
    code, out = _run_check(Path(rov["card_path"]))
    expect("P4 预检：段落超过 6 层是 ERROR（AF12 C06），预检不过", code == 1 and "AF12 C06" in out, out[-400:])
    expect("P4 编译：编译报告也列出 C06", any(c["code"] == "C06" and c["level"] == "ERROR" for c in rov["compat"]), str(rov["compat"]))
    norec = _p4_project(base, "norec", recipe, matrix, lyr)
    (norec / "02_brief" / "atoms-recipe.yaml").unlink()
    (norec / "03_suno_inputs" / "suno-input.md").write_text(text, encoding="utf-8")
    atoms_checks.reset()
    code, out = _run_check(norec / "03_suno_inputs" / "suno-input.md")
    expect("P4 预检：开关打开但没有配方，提醒先跑 compose", "没有原子配方" in out and "AF0" not in out, out[-300:])
    kept = text.replace("## Style", "<!-- keep: CB-17 这首有意中英混写 -->\n## Style", 1)
    probe = [i for i in atoms_checks.transform([{"level": "WARN", "field": "lyrics", "message": "x", "group": "quality", "rule": "CB-17"},
                                                {"level": "ERROR", "field": "style", "message": "y", "group": "core", "rule": "CB-01"},
                                                {"level": "WARN", "field": "style", "message": "z", "group": "quality", "rule": "CB-06"},
                                                {"level": "WARN", "field": "style", "message": "w", "group": "quality", "rule": "CB-05",
                                                 "_data": {"n": 14}}], kept, proj, atoms_checks.context(proj))]
    by = {i["rule"]: i for i in probe}
    expect("P4 预检：keep 注释把 WARN 变成信息，ERROR 不变", by["CB-17"]["level"] == "INFO" and "保留理由" in by["CB-17"]["message"]
           and by["CB-01"]["level"] == "ERROR", str(probe))
    expect("P4 预检：vocals first 删掉、描述词个数只给数字", "CB-06" not in by and by["CB-05"]["level"] == "INFO", str(probe))
    view = atoms_checks.lyric_view(atoms_checks.context(proj))
    expect("P4 歌词：没选规整句长原子时不报相邻两行字数差（LL-08）", view is not None and not view["uses"]["uniform_lines"])
    _p4_review_fixes(tmp, recipe, matrix, lyr)


def _p4_review_fixes(tmp: Path, recipe: dict, matrix: dict, lyr: str) -> None:
    """P4 independent review (p4-code-review.md): one check per fixed finding."""
    import json  # noqa: PLC0415

    import atoms_checks  # noqa: PLC0415
    import atoms_matrix as M  # noqa: PLC0415
    import char_budget  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415

    _, al = atoms.load_library(atoms.DEFAULT_ROOT)
    base = tmp / "p4review"
    base.mkdir()
    for raw_v, secs, want in ((False, "3:10", "Off"), (True, "1:40", "On")):          # review 2
        mm, _, _ = M.normalize(dict(matrix, max_mode=raw_v, target_length=secs), recipe, al)
        expect(f"审查 2：max_mode 写裸 {'on' if raw_v else 'off'} 照样认（{secs} → {want}）", mm["max_mode"] == ("on" if raw_v else "off"))
    tpl = yaml.safe_load((Path(atoms.__file__).resolve().parents[1] / "templates" / "atoms-matrix.yaml").read_text(encoding="utf-8"))
    tproj = _p4_project(base, "tpl", recipe, tpl, lyr)
    try:                                                                                     # review 3
        CC.compile_project(tproj)
        expect("审查 3：模板矩阵不编译", False)
    except CC.CompileError as e:
        expect("审查 3：模板矩阵不编译", "模板" in str(e), str(e))
    (tproj / "03_suno_inputs" / "suno-input.md").write_text("## Title\nx\n\n## Style\nwarm piano at 92 BPM.\n\n## Lyrics\n[Verse]\nla\n",
                                                           encoding="utf-8")
    atoms_checks.reset()
    _code, out = _run_check(tproj / "03_suno_inputs" / "suno-input.md")
    expect("审查 3：模板矩阵按“段落矩阵没填”报（AM-02）", "段落矩阵没填" in out and "还是模板" in out, out[-400:])
    split = dict(matrix, sections=[{"name": "Verse 1", "atoms": ["R.kit.trap-half-time", "T.inst.felt-piano"], "energy": 3},
                                   {"name": "Bridge", "atoms": ["R.kit.shuffle", "T.inst.felt-piano"], "energy": 2}])
    ms, errs, _ = M.normalize(split, recipe, al)
    hard, _soft = M.song_checks(ms, ms["used"], al, CC.C.load_compat(atoms.DEFAULT_ROOT), True)
    expect("审查 1：两种律动分在不同段，整首不报网格冲突（C02 是按段的规则）", not errs and not any(h.startswith("C02") for h in hard), str(hard))
    bass = {"sections": [{"name": "Verse", "atoms": ["R.kit.trap-half-time", "T.inst.rhodes", "T.inst.music-box", "T.inst.erhu",
                                                     "T.synth.pluck", "R.bass.walking"]}]}
    expect("审查 14：低音线（R.bass）算一层", any(c["code"] == "C06" for c in M.section_checks(M.normalize(bass, None, al)[0], al,
           CC.C.load_compat(atoms.DEFAULT_ROOT))))
    mk, _, _ = M.normalize(dict(matrix, key="F minor", mode=None), recipe, al)
    expect("审查 16：key 写 F minor 时拆成 F 和 minor", mk["key"] == "F" and mk["mode"] == "minor", f"{mk['key']} {mk['mode']}")
    expect("审查 10：Korean、ko-KR、韩语都认成 ko", CC.lang_code("Korean") == "ko" and CC.lang_code("ko-KR") == "ko"
           and CC.lang_code("韩语") == "ko" and CC.lang_code("xx") is None)
    # a female lead with a requested male choir, a drumless song, a cumulative chorus, Korean written out
    g = _p4_project(base, "gender", dict(recipe, vocal_gender="female", locks=["V.part.mezzo"],
                                         atoms=recipe["atoms"] + ["V.part.mezzo", "V.stack.male-chant-choir"]),
                    dict(matrix, language="Korean", key_in_style=True, key="F minor", mode=None,
                         **{"global": [x for x in matrix["global"] if x != "V.part.baritone"] + ["V.part.mezzo"]},
                         sections=matrix["sections"][:3] + [{"name": "Outro", "atoms": ["T.inst.felt-piano", "V.stack.male-chant-choir"],
                                                             "energy": 2}]), lyr)
    rg = CC.compile_project(g)
    gs = char_budget.parse_sections(Path(rg["card_path"]).read_text(encoding="utf-8"))
    expect("审查 7：女声歌里用户要的男声合唱保留 male，Exclude 不排 male vocals", re.search(r"(?i)\bmale choir", gs["style"])
           and "male vocals" not in gs["exclude"].lower(), gs["style"][:160] + " / " + gs["exclude"])
    expect("审查 21：不用鼓组的歌 Exclude 排 drums", "drums" in gs["exclude"].lower(), gs["exclude"])
    expect("审查 10：语言写成 Korean 也写进人声句", "Korean female" in gs["style"], gs["style"][:80])
    expect("审查 16：key_in_style 时写 in F minor，不重复 minor", "in F minor" in gs["style"] and "minor minor" not in gs["style"], gs["style"])
    expect("审查 15：只有一段主歌时写 in the verse，不写 verse 1", " in the verse 1" not in gs["style"].lower())
    expect("审查 19：卡头写明用的哪份矩阵", "段落矩阵文件：02_brief/atoms-matrix.yaml" in Path(rg["card_path"]).read_text(encoding="utf-8"))
    # tier A takes the lyrics of the B card; a re-run archives the .compiled.md it replaces; write-back only with the real card
    a = _p4_project(base, "tiera", dict(recipe, tier="A"), matrix, None)
    (a / "03_suno_inputs" / "suno-input.md").write_text("## Title\n饭盒\n\n## Style\nx\n\n## Lyrics\n" + lyr, encoding="utf-8")
    ra = CC.compile_project(a)
    al_lines = [x for x in char_budget.parse_sections(Path(ra["card_path"]).read_text(encoding="utf-8"))["lyrics"].splitlines()
                if x.strip() and not x.strip().startswith("[")]
    expect("审查 8：A 档卡从 B 卡读歌词", Path(ra["card_path"]).name == "suno-input-A.md" and len(al_lines) >= 4, str(len(al_lines)))
    r1 = CC.compile_project(a)                                     # target exists now: goes to .compiled.md
    rec_before = (a / "02_brief" / "atoms-recipe.yaml").read_text(encoding="utf-8")
    cp = Path(r1["card_path"])
    cp.write_text(cp.read_text(encoding="utf-8").replace("## Style", "## Style\nMY HAND EDIT.", 1), encoding="utf-8")
    CC.compile_project(a, matrix=None)
    expect("审查 9：重编前先把改过的 .compiled.md 存进 _archive", any("MY HAND EDIT" in f.read_text(encoding="utf-8")
           for f in (a / "03_suno_inputs" / "_archive").glob("suno-input-A.compiled.*.md")))
    expect("审查 11：新卡只到 .compiled.md 时不写回配方", (a / "02_brief" / "atoms-recipe.yaml").read_text(encoding="utf-8") == rec_before)
    rp = a / "02_brief" / "atoms-recipe.yaml"
    rp.write_text(rp.read_text(encoding="utf-8").replace("locks:", "locks:   # 用户要男中音", 1), encoding="utf-8")
    m2 = dict(matrix, sections=[dict(s, energy=(s.get("energy") or 0) + 1) for s in matrix["sections"]])   # a new matrix to write back
    (a / "02_brief" / "atoms-matrix.yaml").write_text(yaml.safe_dump(m2, allow_unicode=True, sort_keys=False), encoding="utf-8")
    CC.compile_project(a, force=True)
    expect("审查 11：写回配方保留行内注释，旧配方存进 02_brief/_archive", "# 用户要男中音" in rp.read_text(encoding="utf-8")
           and any((a / "02_brief" / "_archive").glob("atoms-recipe.*.yaml")))
    # harmony: a major letter-chord example in a minor section goes to the relative major
    h = _p4_project(base, "harm", recipe, dict(matrix, key="Eb", mode="minor", midi=True,
                                               **{"global": [x for x in matrix["global"] if x != "H.mode.minor"]
                                                  + ["H.color.major-seventh"]}), lyr)
    rh = CC.compile_project(h)
    plan = yaml.safe_load(Path(rh["plan_path"]).read_text(encoding="utf-8"))
    first = str((plan["sections"][0]["chords"] or [""])[0])
    expect("审查 6：大调字母和弦放进小调段落，按关系大调平移（Eb 小调 → Gb 大调）", first.startswith("Gb"), str(plan["sections"][0]["chords"]))
    # transform: lfo modulation is not a key change; a cumulative form may change chorus words
    ctx = atoms_checks.context(h)
    t_lfo = "## Style\nlfo modulation on the pads\n"
    got = atoms_checks.transform([{"level": "WARN", "field": "style", "message": "m", "group": "quality", "rule": "CB-24a",
                                   "_data": {"modes": ["modulation"]}}], t_lfo, h, ctx)
    expect("审查 17：lfo modulation 不当转调词报（CB-24a）", got == [], str(got))
    # AF06 at the second earlier use, AF09 counts a song once, AF13 needs the song right before
    lb = tmp / "p4ledger"
    lb.mkdir()
    recs = [{"id": "old1", "project": "old1", "date": "2026-10-01", "style": "a", "atoms": ["F.unit.stripped-bridge", "T.inst.cello"],
             "atoms_tier": "A"},
            {"id": "old2", "project": "old2", "date": "2026-10-05", "style": "b", "atoms": ["F.unit.stripped-bridge", "T.inst.harp"]}]
    recs += [{"id": f"x-{lg}", "project": f"x-{lg}", "date": "2026-10-10", "style": "soft bell tree, warm hum, low glow choir", "atoms": ["T.inst.harp"]}
             for lg in ("en", "ja", "ko", "vi", "zh")]
    (lb / "_ledger.jsonl").write_text(chr(10).join(json.dumps(r, ensure_ascii=False) for r in recs) + chr(10), encoding="utf-8")
    af = _p4_project(lb, "af", dict(recipe, tier="A", atoms=recipe["atoms"] + ["F.unit.stripped-bridge"]),
                     dict(matrix, sections=matrix["sections"][:3] + [{"name": "Outro", "atoms": ["F.unit.stripped-bridge", "T.inst.felt-piano"],
                                                                      "energy": 1}]), lyr)
    raf = CC.compile_project(af)
    card = Path(raf["card_path"])
    card.write_text(card.read_text(encoding="utf-8").replace("## Exclude", "soft bell tree, warm hum, low glow choir.\n\n## Exclude", 1),
                    encoding="utf-8")
    atoms_checks.reset()
    _code, out = _run_check(card)
    expect("审查 4：对策型原子以前用过 2 次、这首是第 3 次就提醒（AF06）", "AF06" in out and "这首是第 3 次" in out, out[-600:])
    expect("审查 5：一首歌的五个语言版只算一首（AF09 不报）", "AF09" not in out, out[-600:])
    expect("审查 13：上一首是旧流程的歌（没有档位），不报“连续两首回退到 A 档”", "连续两首" not in out, out[-600:])


def _p5_audit_and_evidence(tmp: Path) -> None:
    """P5 (2026-11-21): the audit's atom layer (atoms_audit), the switch-on QC and scorecard rules, evidence write-back."""
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415
    import os  # noqa: PLC0415

    import atoms_audit as AA  # noqa: PLC0415
    import atoms_evidence as EV  # noqa: PLC0415
    import creative_switches  # noqa: PLC0415
    import form_audit  # noqa: PLC0415
    import qc_gate  # noqa: PLC0415

    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P5：真实原子库还没安装（跳过）")
        return
    expect("P5 统计：Spearman 排序相关（同序 1、反序 −1、无差异 None）", AA.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
           and AA.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0 and AA.spearman([1, 1, 1], [1, 2, 3]) is None)
    expect("P5 时长：在目标区间内偏离 0，短 20% 是 0.2", AA.length_deviation(150, (140, 160)) == 0.0
           and abs(AA.length_deviation(108, (135, 135)) - 0.2) < 1e-9)
    base = tmp / "p5projects"
    base.mkdir()
    recipe = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "zh",
              "locks": ["V.part.alto"], "anchors": ["R.tempo.relaxed-80-100", "H.mode.minor"],
              "atoms": ["V.part.alto", "R.tempo.relaxed-80-100", "H.mode.minor", "R.perc.drumless", "T.inst.felt-piano",
                        "E.contour.bridge-dip-final-peak", "F.close.dead-stop"]}
    matrix = {"tempo": 92, "key": "A", "mode": "minor", "target_length": "2:30",
              "global": ["V.part.alto", "R.tempo.relaxed-80-100", "H.mode.minor", "R.perc.drumless", "E.contour.bridge-dip-final-peak",
                         "F.close.dead-stop"],
              "sections": [{"name": "Verse 1", "atoms": ["T.inst.felt-piano"], "energy": 3}, {"name": "Chorus", "energy": 6},
                           {"name": "Verse 2", "energy": 4}, {"name": "Bridge", "energy": 2}, {"name": "Chorus", "energy": 8}]}
    proj = _p4_project(base, "p5song", recipe, matrix, None)
    (proj / "03_suno_inputs" / "suno-input.md").write_text("## Settings\n- Target length: 2:30\n\n## Style\nFemale alto vocal. Warm felt piano "
                                                          "at 92 BPM.\n", encoding="utf-8")
    on = creative_switches.enabled("atoms", proj)
    if not on:
        skip("P5：发散层总开关关着，原子层的用例跳过")
        return
    names = ["Verse 1", "Chorus", "Verse 2", "Bridge", "Chorus"]
    lufs = [-16.0, -11.0, -14.0, -18.0, -9.0]                      # same ranking as the matrix energies 3 6 4 2 8
    stems = {"drums": {"rms_db": -90.0, "active": False}, "lead_vocals": {"rms_db": -20.0, "active": True}}
    audit = {"tempo": {"bpm_est": 92.4, "bpm_refined": 92.4, "bpm_match": "exact"},
             "key": {"global": {"key": "A minor"}},
             "sections": {"items": [{"name": n, "lufs": v, "stems": stems} for n, v in zip(names, lufs)]},
             "ai_default_flags": [{"id": f, "flagged": True, "basis": "x"} for f in ("A1", "A2", "A4")],
             "compliance": {"bpm_ok": True, "bpm_match": "exact", "key_ok": True, "key_relation": "same", "energy_drop_ok": None,
                            "exit_cues_ok": None}, "flags": ["A1", "A2", "A4"]}
    blk = AA.atom_checks(audit, proj)
    res = {i["atom"]: i["result"] for i in blk["items"]}
    expect("P5 原子审计：速度、调按声明值核对", res.get("R.tempo.relaxed-80-100") is True and res.get("H.mode.minor") is True, str(res))
    expect("P5 原子审计：矩阵能量和实测段落响度同序 → 能量轮廓实现", blk["energy_contour"]["realized"] is True, str(blk["energy_contour"]))
    expect("P5 原子审计：鼓分轨全程不在场 → 不用鼓组兑现", res.get("R.perc.drumless") is True, str(res))
    expect("P5 原子审计：带谷的能量轮廓要求 A2，没选减法和副歌变化就不要求 A1、A4",
           blk["asked"] == {"A1": True, "A2": True, "A4": False} or blk["asked"]["A4"] is False, str(blk["asked"]))
    form_audit.apply_atoms(audit, blk)
    a4 = next(f for f in audit["ai_default_flags"] if f["id"] == "A4")
    expect("P5 原子审计：配方没要求的 A4 记 None，只作信息", a4["flagged"] is None and "配方没要求" in a4["basis"]
           and "A4" not in audit["flags"], str(a4))
    expect("P5 原子审计：照做率用能量轮廓代替“至少下降一次”", audit["compliance"].get("mode") == "atoms"
           and audit["compliance"].get("energy_contour_ok") is True and "energy_drop_ok" not in audit["compliance"], str(audit["compliance"]))
    design = AA.design_targets(proj)
    qc = {"duration_s": [180, 275], "bpm": [88, 104]}
    ana = {"duration_s": 150.0, "silence": {"tail_rms_db": -70.0}, "short_term_lufs_3s": [-12.0] * 40}
    c = qc_gate._duration_atoms(ana, qc, design)
    expect("P5 QC：2:30 的歌不在模板区间只是警告，不否决（QC-01）", c["status"] == "WARN" and c.get("veto") in (True, None), str(c))
    cut = dict(ana, silence={"tail_rms_db": -13.0})
    c2 = qc_gate._duration_atoms(cut, qc, design)
    expect("P5 QC：设计成急停收尾的歌，满音量结束不算截断（F.close.dead-stop）", c2["status"] == "WARN" and "急停" in c2["note"], str(c2))
    c3 = qc_gate._duration_atoms(cut, qc, dict(design, abrupt_end=False))
    expect("P5 QC：没设计急停时，满音量结束按截断否决", c3["status"] == "FAIL", str(c3))
    c4 = qc_gate._duration_atoms(dict(ana, duration_s=20.0), qc, design)
    expect("P5 QC：短于 30 秒否决", c4["status"] == "FAIL", str(c4))
    # ---- evidence: a temp workspace and a copy of the library; the real library must not change
    real_hash = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(atoms.DEFAULT_ROOT.glob("*.yaml")))).hexdigest()
    lib = tmp / "libcopy"
    shutil.copytree(atoms.DEFAULT_ROOT, lib)
    ws = tmp / "ws" / "projects"
    ws.mkdir(parents=True)
    old_env = os.environ.get("SUNO_ROOT")
    os.environ["SUNO_ROOT"] = str(ws.parent)
    try:
        aid = "T.inst.felt-piano"
        before = atoms.load_library(lib)[1][aid]
        form = (before["suno"]["text"] or [""])[0]
        obs = [{"date": "2026-11-21", "project": p, "take": "t1", "atom": aid, "phrase": form, "channel": "style", "result": "heard",
                "source": "listen", "model": "v6"} for p in ("song-a", "song-a-en")]
        EV.record(obs, ws)
        r0 = EV.apply_changes(ws, root=lib)
        expect("P5 证据：同一首的语言版只算一首，不够 2 首不改", not r0["changes"], str([c["atom"] for c in r0["changes"]]))
        EV.record([dict(obs[0], project="song-b")], ws)
        r1 = EV.apply_changes(ws, root=lib)
        expect("P5 证据：两首歌都听到了 → 计划把照做程度升一级", any(c["atom"] == aid for c in r1["changes"]), str(r1["changes"])[:200])
        expect("P5 证据：没加 --write 时原子库不变", atoms.load_library(lib)[1][aid]["suno"] == before["suno"])
        txt0 = (lib / before["_file"]).read_text(encoding="utf-8")
        r2 = EV.apply_changes(ws, root=lib, write=True, stamp="20261121-000000")
        after = atoms.load_library(lib)[1][aid]
        want = EV.LEVELS[min(len(EV.LEVELS) - 1, EV.LEVELS.index(before["suno"]["control"]) + 1)]
        expect("P5 证据：--write 后升一级、status confirmed、evidence 本机实测", after["suno"]["control"] == want
               and after["status"] == "confirmed" and after["suno"]["evidence"] == EV.LOCAL_EVIDENCE, str(after["suno"]) + after["status"])
        diff = [(a, b) for a, b in zip(txt0.splitlines(), (lib / before["_file"]).read_text(encoding="utf-8").splitlines()) if a != b]
        expect("P5 证据：只改了这个原子的 suno 和 status 两行", len(diff) == 2 and len(txt0.splitlines()) ==
               len((lib / before["_file"]).read_text(encoding="utf-8").splitlines()), str(diff)[:200])
        rep, _ = atoms.validate(lib)
        expect("P5 证据：改完原子库仍然校验通过", not rep.errors, str(rep.errors[:3]))
        expect("P5 证据：改前备份了原子文件", any((ws / EV.BACKUP_NAME).glob("*.yaml")) and bool(r2.get("backups")))
        r3 = EV.apply_changes(ws, root=lib, write=True)
        expect("P5 证据：同样的证据再 apply 不会再升一次", not r3["changes"], str(r3["changes"])[:120])
    finally:
        if old_env is None:
            os.environ.pop("SUNO_ROOT", None)
        else:
            os.environ["SUNO_ROOT"] = old_env
    now_hash = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(atoms.DEFAULT_ROOT.glob("*.yaml")))).hexdigest()
    expect("P5 证据：自测没有改真实原子库", now_hash == real_hash)
    sheet, rows, _p = EV.build_sheet(EV.song_context(proj, atoms.load_library(atoms.DEFAULT_ROOT)[1]))
    expect("P5 听题单：只问写进了 Style 的原子，每题都是 A / B / C 选择题", rows and {r["atom"] for r in rows} <= {"V.part.alto", "T.inst.felt-piano",
           "R.tempo.relaxed-80-100"} and sheet.count(EV.ANSWER_CELL) >= len(rows), str([r["atom"] for r in rows]))


def _p5_review_fixes(tmp: Path) -> None:
    """Fixes from an independent review of the evidence step (2026-11-21): evidence vs compliance, the asked flags,
    whole-song free tempo, reading the key, tier-A and UTF-16 cards, Duration Auto, variants, the decision window, a
    reinstalled library, the longest written form, the sheet, the scorecard fallback."""
    import json  # noqa: PLC0415
    import os  # noqa: PLC0415

    import atoms_audit as AA  # noqa: PLC0415
    import atoms_evidence as EV  # noqa: PLC0415
    import atoms_matrix as AM  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415
    import creative_switches  # noqa: PLC0415
    import scorecard_fill as SF  # noqa: PLC0415

    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P5 审查：真实原子库还没安装（跳过）")
        return
    lib = atoms.load_library(atoms.DEFAULT_ROOT)[1]
    base = tmp / "p5review"
    base.mkdir()
    alto = (lib["V.part.alto"]["suno"]["text"] or ["female alto vocal"])[0]
    recipe = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "zh", "locks": [], "anchors": [],
              "atoms": ["V.part.alto", "H.mode.minor", "R.tempo.relaxed-80-100", "X.entry.pyramid", "E.contour.bridge-dip-final-peak"]}
    matrix = {"tempo": 92, "key": "A", "mode": "minor",
              "global": ["V.part.alto", "H.mode.minor", "R.tempo.relaxed-80-100", "X.entry.pyramid", "E.contour.bridge-dip-final-peak"],
              "sections": [{"name": "Verse 1", "energy": 3}, {"name": "Chorus", "energy": 6}, {"name": "Verse 2", "energy": 4},
                           {"name": "Bridge", "energy": 2}, {"name": "Chorus", "energy": 8}]}
    proj = _p4_project(base, "r1", recipe, matrix, None)
    card = proj / "03_suno_inputs" / "suno-input.md"
    card.write_text(f"## Settings\n- Duration: Auto\n- Target length: 2:30\n\n## Style\n{alto.capitalize()}. Warm felt piano at 92 BPM.\n",
                    encoding="utf-8")
    if not creative_switches.enabled("atoms", proj):
        skip("P5 审查：发散层总开关关着，原子层的用例跳过")
        return
    names = ["Verse 1", "Chorus", "Verse 2", "Bridge", "Chorus"]
    audit = {"analyzed": "2026-11-21T10:00:00", "tempo": {"bpm_est": 92.0, "bpm_refined": 92.0},
             "key": {"global": {"key": "A minor"}},
             "sections": {"items": [{"name": n, "lufs": v} for n, v in zip(names, [-16.0, -11.0, -14.0, -18.0, -9.0])]},
             "ai_default_flags": [{"id": f, "flagged": False, "basis": "x"} for f in ("A1", "A2", "A4")]}
    blk = AA.atom_checks(audit, proj)
    ev = {(i["atom"], i["check"]): i.get("evidence") for i in blk["items"]}
    whole = {AA.CHECK[k] for k in ("A1", "A2", "A4", "key")}
    expect("审查 1：A1/A2/A4 和调的核对只算照做率，不当原子证据（evidence false）",
           all(v is False for (a, c), v in ev.items() if c in whole) and any(c in whole for _a, c in ev), str(ev))
    expect("审查 1：速度和能量轮廓的核对可以当证据", ev.get(("R.tempo.relaxed-80-100", AA.CHECK["tempo"])) is True
           and ev.get(("E.contour.bridge-dip-final-peak", AA.CHECK["contour"])) is True, str(ev))
    checks = {i["check"] for i in blk["items"]}
    expect("审查 2：asked 和逐原子条目一致（要求了 A1/A2/A4 就各有一条）",
           all(blk["asked"][f] == (AA.CHECK[f] in checks) for f in ("A1", "A2", "A4")) and blk["asked"] == {"A1": True, "A2": True, "A4": True},
           str(blk["asked"]) + str(sorted(checks)))
    ctx = EV.song_context(proj, lib)
    ctx["audit"] = {"analyzed": "2026-11-21", "atoms": dict(blk, items=blk["items"] + [
        {"atom": "tempo", "check": AA.CHECK["tempo"], "result": True, "basis": "x", "source": "audit"},
        {"atom": "X.entry.pyramid", "check": AA.CHECK["A1"], "result": True, "basis": "旧版 audit，没有 evidence 字段", "source": "audit"}])}
    obs, probs = EV.audit_observations(ctx)
    got = {o["atom"]: o for o in obs}
    expect("审查 1：证据日志不收全曲旗标和调的估计（旧版 audit 按核对名认）", "X.entry.pyramid" not in got and "H.mode.minor" not in got
           and "R.tempo.relaxed-80-100" in got and "A2" not in got.get("E.contour.bridge-dip-final-peak", {}).get("note", ""), str(list(got)))
    expect("审查 9：audit 的占位 id（tempo、key、instrumental）不报错、不记", not probs and "tempo" not in got, str(probs))
    # 3: a lyric atom in the chorus-variation set is not judged by the audio flag A4
    r2 = dict(recipe, atoms=["V.part.alto", "L.function.chorus-recolored"])
    p2 = _p4_project(base, "r2", r2, {"tempo": 92, "global": ["V.part.alto", "L.function.chorus-recolored"],
                                      "sections": [{"name": "Verse 1"}, {"name": "Chorus"}]}, None)
    b2 = AA.atom_checks(audit, p2)
    expect("审查 3：歌词原子（副歌换色）不按音频旗标 A4 判", b2["asked"]["A4"] is False
           and not any(i["atom"] == "L.function.chorus-recolored" for i in b2["items"]), str(b2["asked"]) + str(b2["items"]))
    # 4: a free-time intro keeps the song's tempo check; free time throughout switches it off
    rules = AA._rules()
    part_free = sorted(AM.af_set(rules, "free_tempo", lib) - AA.WHOLE_SONG_FREE)
    if part_free:
        fx = part_free[0]
        raw = {"tempo": 92, "global": ["V.part.alto"],             # section atoms carry over until dropped
               "sections": [{"name": "Intro", "atoms": [fx]}, {"name": "Verse 1", "drop": [fx]}, {"name": "Chorus"}]}
        r4 = dict(recipe, atoms=["V.part.alto", fx])
        m4 = AM.normalize(raw, r4, lib)[0]
        d4 = AA.design_targets(proj, m4, r4)
        m5 = AM.normalize(dict(raw, sections=[{"name": "Intro"}, {"name": "Verse 1"}, {"name": "Chorus"}], **{"global": ["V.part.alto", fx]}),
                          r4, lib)[0]
        d5 = AA.design_targets(proj, m5, r4)
        expect(f"审查 4：只在前奏用的自由节拍（{fx}）不关掉全曲的速度核对；放进 global 才关", d4["free_tempo"] is False
               and d5["free_tempo"] == [fx], f"{d4['free_tempo']} / {d5['free_tempo']}")
    r6 = dict(recipe, atoms=["V.part.alto", "R.tempo.rubato-throughout"])
    m6 = AM.normalize({"global": ["V.part.alto"], "sections": [{"name": "Verse 1", "atoms": ["R.tempo.rubato-throughout"]}, {"name": "Chorus"}]},
                      r6, lib)[0]
    expect("审查 4：全曲自由速度的原子放在哪段都算全曲", AA.design_targets(proj, m6, r6)["free_tempo"] == ["R.tempo.rubato-throughout"])
    # 5: reading the key from the Style
    card.write_text("## Style\nQuiet reflective mood in a minor key.\n", encoding="utf-8")
    k1 = AA._declared_key(proj, {}, [], recipe)
    card.write_text("## Style\nWarm piano in D major.\n", encoding="utf-8")
    k2 = AA._declared_key(proj, {"mode": "minor"}, ["H.mode.minor"], recipe)
    card.write_text("## Style\nWarm piano in F# Minor.\n", encoding="utf-8")
    k3 = AA._declared_key(proj, {}, [], recipe)
    expect("审查 5：“in a minor key” 不是 A 小调；Style 的调式和矩阵不同时听矩阵；大写主音照常读",
           k1 == (None, None) and k2 == ("minor", "H.mode.minor") and k3 == ("F# Minor", "输入卡 Style"), f"{k1} {k2} {k3}")
    expect("审查 5：编译时情绪短语里的 “in a minor key” 不被当成调改写或删掉",
           CC.adapt_phrase("reflective atmosphere in a minor key", {"m": {"key": "F", "mode": "minor", "key_in_style": True}})
           == "reflective atmosphere in a minor key"
           and CC.adapt_phrase("warm keys in C major", {"m": {"key": "F", "mode": "minor", "key_in_style": True}}) == "warm keys in F minor")
    # 6: the tier picks the card; a UTF-16 card is read like check-input reads it
    (proj / "03_suno_inputs" / "suno-input-A.md").write_text("## Style\nAt 84 BPM.\n", encoding="utf-8")
    expect("审查 6：A 档配方读 suno-input-A.md，B 档读主卡", AA.card_path(proj, dict(recipe, tier="A")).name == "suno-input-A.md"
           and AA.card_path(proj, recipe).name == "suno-input.md")
    card.write_bytes("## Settings\n- Duration: 2:30\n- Target length: 2:30\n\n## Style\nWarm piano at 96 BPM.\n".encode("utf-16"))
    d6 = AA.design_targets(proj, None, dict(recipe, atoms=["V.part.alto"]))
    expect("审查 6：UTF-16 的输入卡也读得到速度、时长和 Duration", d6["tempo"] == 96.0 and d6["length"] == (150.0, 150.0)
           and d6["duration_setting"] == "2:30", str(d6))
    card.write_bytes(b"\xff\xfe\x00")                       # a broken UTF-16 file: no crash, nothing read
    expect("审查 6：坏掉的 UTF-16 输入卡不让审计和 QC 崩", AA.design_targets(proj, None, recipe)["tempo"] is None)
    # 7: Duration Auto = Suno was never told the length: information, not a score
    des = {"length": (135.0, 135.0), "length_source": "输入卡 Settings Target length", "duration_setting": "Auto"}
    c_auto = SF.fill_duration_atoms({"duration_s": 86.0}, None, None, des)
    c_set = SF.fill_duration_atoms({"duration_s": 86.0}, None, None, dict(des, duration_setting="2:15"))
    expect("审查 7：Duration 是 Auto 时长度只作信息、不计分；明写了 Duration 才按偏离打分",
           c_auto.startswith("信息（") and "不计分" in c_auto and c_set.startswith("0（"), c_auto + " / " + c_set)
    # 8: variants from project.json and the ledger count as one song
    vb = tmp / "p5variants"
    (vb / "song-x").mkdir(parents=True)
    (vb / "song-x" / "project.json").write_text(json.dumps({"name": "song-x", "variant_of": "song-main"}), encoding="utf-8")
    (vb / "_ledger.jsonl").write_text(json.dumps({"id": "song-cover", "variant_of": "song-main"}) + "\n", encoding="utf-8")
    vv = EV.load_variants(vb)
    expect("审查 8：project.json 和账本里的 variant_of 也算同一首", EV.song_key("song-x", vv) == "song-main"
           and EV.song_key("song-cover", vv) == "song-main" and EV.song_key("song-other", vv) == "song-other", str(vv))
    # 10: the sheet asks only what the card wrote
    card.write_text(f"## Style\n{alto.capitalize()}. Warm felt piano at 92 BPM.\n", encoding="utf-8")
    c10 = EV.song_context(proj, lib)
    c10["audit"] = {"atoms": {"listen": ["V.part.alto", "X.entry.pyramid"]}}
    rows, notes10, basis = EV.sheet_rows(c10)
    expect("审查 10：audit 的 listen 里没写进 Style / 标签的原子不出题，写明原因", basis == "audit"
           and [r["atom"] for r in rows] == ["V.part.alto"] and any("X.entry.pyramid" in n for n in notes10), f"{[r['atom'] for r in rows]} {notes10}")
    # 11: one result per song (its latest), only the most recent songs decide
    aid = "T.inst.felt-piano"
    form = (lib[aid]["suno"]["text"] or [""])[0]

    def ob(song, day, result):
        return {"date": f"2026-11-{day:02d}", "added": f"2026-11-{day:02d}T00:00:00", "project": song, "take": "t", "atom": aid,
                "phrase": form, "channel": "style", "result": result, "source": "listen", "model": "v6"}

    g = next(iter(EV.tally([ob("s1", 1, "heard"), ob("s2", 2, "heard")] + [ob(f"s{n}", n, "absent") for n in range(3, 7)]).values()))
    g2 = next(iter(EV.tally([ob("s1", 1, "heard"), ob("s1", 2, "absent")]).values()))
    expect("审查 11：只看最近 4 首；同一首两次回答以后一次为准", g["heard"] == set() and len(g["absent"]) == 4
           and g2["absent"] == {"s1"} and g2["heard"] == set(), f"{g['heard']} {g['absent']} / {g2['heard']} {g2['absent']}")
    # 12: a reinstalled library is changed again by the same evidence
    lcopy = tmp / "p5review-lib"
    shutil.copytree(atoms.DEFAULT_ROOT, lcopy)
    ws = tmp / "p5review-ws" / "projects"
    ws.mkdir(parents=True)
    old_env = os.environ.get("SUNO_ROOT")
    os.environ["SUNO_ROOT"] = str(ws.parent)
    try:
        EV.record([ob("song-p", 1, "heard"), ob("song-q", 2, "heard")], ws)
        EV.apply_changes(ws, root=lcopy, write=True, stamp="20261121-000001")
        again = EV.apply_changes(ws, root=lcopy)
        afile = lib[aid]["_file"]
        shutil.copy2(atoms.DEFAULT_ROOT / afile, lcopy / afile)          # "reinstall": the file goes back to the shipped one
        redo = EV.apply_changes(ws, root=lcopy)
        expect("审查 12：重装原子库后同样的证据会再改一次（已用记录存了改成什么）", not again["changes"]
               and any(c["atom"] == aid for c in redo["changes"]), f"{len(again['changes'])} / {[c['atom'] for c in redo['changes']]}")
    finally:
        if old_env is None:
            os.environ.pop("SUNO_ROOT", None)
        else:
            os.environ["SUNO_ROOT"] = old_env
    # 13: the longest written form wins
    fake = {"suno": {"text": ["close-mic", "close-mic'd intimate vocal"]}}
    sf = EV.style_form("V.fake", fake, {}, "A close-mic'd intimate vocal over piano.", None)
    expect("审查 13：Style 里写的是较长的那种写法时按长的记", sf is not None and sf[0] == "close-mic'd intimate vocal", str(sf))
    # 16 and the truncation suspicion
    bare = base / "r-norecipe"
    (bare / "02_brief").mkdir(parents=True)
    (bare / "project.json").write_text(json.dumps({"name": "r-norecipe", "creative": {"atoms": "on"}}), encoding="utf-8")
    expect("审查 16：开关打开但没有配方时评分卡用旧模板", SF._has_recipe(bare) is False and SF._has_recipe(proj) is True)
    expect("审查补充：设计成大收尾（F.close.big-finish）的满音量结束也不按截断否决", "F.close.big-finish" in AA.ABRUPT_END)


def _p6_fixes(tmp: Path) -> None:
    """P6 (2026-11-21): sp.py new --atoms, compose --pick keeps the old recipe, view anchors skip AI-default atoms."""
    import json  # noqa: PLC0415

    import compose  # noqa: PLC0415
    import creative_switches  # noqa: PLC0415
    import new_project  # noqa: PLC0415

    base = tmp / "p6-projects"
    base.mkdir(parents=True, exist_ok=True)
    p_on = new_project.create_project("p6 atoms on", "pop-mandopop", "B", base, atoms=True)
    pj = json.loads((p_on / "project.json").read_text(encoding="utf-8"))
    files = [p_on / "02_brief" / n for n in ("brief-atoms.md", "compose-spec.yaml", "atoms-matrix.yaml")]
    expect("P6 new --atoms：建好三份原子文件，project.json 写上 creative.atoms on",
           all(f.exists() for f in files) and pj.get("creative") == {"atoms": "on"}, str([f.name for f in files if not f.exists()]))
    expect("P6 new --atoms：模板 id 有同名视图时 compose-spec 的 view 自动填上",
           "view: pop-mandopop " in (p_on / "02_brief" / "compose-spec.yaml").read_text(encoding="utf-8"))
    expect("P6 new --atoms：这首的开关在各脚本里认得到（总开关 divergence 开着时）",
           creative_switches.enabled("atoms", p_on) or not creative_switches.enabled("divergence"))
    p_off = new_project.create_project("p6 atoms off", "pop-mandopop", "B", base)       # P7e: whatever the global switch says
    pj2 = json.loads((p_off / "project.json").read_text(encoding="utf-8"))
    expect("P6 new 不加 --atoms：和以前一样（不建原子文件，project.json 没有 creative；P7e 起不看全局开关）",
           not (p_off / "02_brief" / "brief-atoms.md").exists() and "creative" not in pj2)
    real = atoms.DEFAULT_ROOT
    if not (real / "schema.yaml").exists():
        return
    empty = tmp / "p6-empty"
    empty.mkdir(exist_ok=True)
    res = compose.run({"seed": 11, "view": "pop-mandopop"}, real, atoms.VIEWS_DIR, 15, None, empty)
    brief = p_on / "02_brief"
    rp = brief / "atoms-recipe.yaml"
    compose.write_recipe(res, "B", rp)
    expect("P6 --pick：同一张再写一次不存档", compose.archive_before_pick(res, "B", rp) == [])
    first = compose.archive_before_pick(res, "A", rp)
    expect("P6 --pick：矩阵还是模板时只存配方", [p.name.split(".")[0] for p in first] == ["atoms-recipe"], str(first))
    m = brief / "atoms-matrix.yaml"
    m.write_text(m.read_text(encoding="utf-8").replace("template: true", "template: false", 1), encoding="utf-8")
    saved = compose.archive_before_pick(res, "A", rp)
    expect("P6 --pick：换一张之前把旧配方和矩阵存进 _archive（文件名带旧档位）",
           sorted(p.name.split(".")[0] for p in saved) == ["atoms-matrix", "atoms-recipe"] and all(".B." in p.name for p in saved),
           str(saved))
    _, al = atoms.load_library(real)
    bad = []
    for view_id in ("kpop-jpop", "qawwali"):
        for s in range(1, 9):
            r = compose.run({"seed": s, "view": view_id}, real, atoms.VIEWS_DIR, 5, None, empty)
            bad += [x for x in r["anchors"] if (al.get(x) or {}).get("ai_default")]
    expect("P6 补锚点：视图身份里的 AI 默认原子不补成锚点（kpop-jpop、qawwali 各 8 个种子）", not bad, str(bad[:3]))
    # ---- P6 review fixes (p6-code-review.md)
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415

    import atoms_checks  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415
    import form_audit  # noqa: PLC0415
    import ledger as LGR  # noqa: PLC0415

    bad2 = []
    for s in range(1, 41):
        r = compose.run({"seed": s, "view": "folk-acoustic"}, real, atoms.VIEWS_DIR, 5, None, empty)
        bad2 += [x for x in r["anchors"] if (al.get(x) or {}).get("default_off")]
    expect("P6 审查 M5：视图身份里的默认关原子也不补成锚点（folk-acoustic 40 个种子）", not bad2, str(bad2[:3]))
    # L1: the CLI wiring
    with contextlib.redirect_stdout(io.StringIO()):
        new_project.main(["p6 cli", "--genre", "pop-mandopop", "--base", str(base), "--atoms"])
    pc = base / new_project.slugify("p6 cli")
    pjc = json.loads((pc / "project.json").read_text(encoding="utf-8"))
    expect("P6 审查 L1：sp.py new --atoms 走命令行也建好原子文件、写上开关",
           (pc / "02_brief" / "brief-atoms.md").exists() and pjc.get("creative") == {"atoms": "on"}, str(pjc.get("creative")))
    arch_dir = brief / "_archive"
    before_files = set(arch_dir.glob("atoms-recipe.*.yaml"))
    before_text = rp.read_text(encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        code = compose.main([str(p_on), "--pick", "A", "--projects", str(empty)])
    new_files = sorted(set(arch_dir.glob("atoms-recipe.*.yaml")) - before_files)
    expect("P6 审查 L1：compose.main --pick 先把覆盖前的配方存档，再写新配方",
           code == 0 and len(new_files) == 1 and new_files[0].read_text(encoding="utf-8") == before_text
           and rp.read_text(encoding="utf-8") != before_text, str((code, new_files)))
    # M2: an A-tier recipe reads the A card
    sdir = p_on / "03_suno_inputs"
    sdir.mkdir(exist_ok=True)
    (sdir / "suno-input.md").write_text("## Style" + chr(10) + "B card at 96 BPM" + chr(10), encoding="utf-8")
    (sdir / "suno-input-A.md").write_text("## Style" + chr(10) + "A card at 120 BPM" + chr(10), encoding="utf-8")
    on_a = creative_switches.enabled("atoms", p_on)
    expect("P6 审查 M2：配方是 A 档时账本和审计读 suno-input-A.md",
           not on_a or (LGR._card_of(p_on).name == "suno-input-A.md" and "A card" in form_audit._card_style(p_on)),
           str((LGR._card_of(p_on).name, form_audit._card_style(p_on))))
    compose.write_recipe(res, "B", rp)
    expect("P6 审查 M2：配方是 B 档时照旧读 suno-input.md",
           LGR._card_of(p_on).name == "suno-input.md" and "B card" in form_audit._card_style(p_on))
    # L3: archive robustness
    d3 = tmp / "p6-l3" / "02_brief"
    d3.mkdir(parents=True)
    rp3 = d3 / "atoms-recipe.yaml"
    compose.write_recipe(res, "B", rp3)
    rp3.write_bytes(b"\xef\xbb\xbf" + rp3.read_bytes())
    expect("P6 审查 L3：旧配方只差一个 BOM 时不存档", compose.archive_before_pick(res, "B", rp3) == [])
    rp3.write_bytes("# 旧配方\ntier: B\n".encode("gbk"))
    try:
        s3 = compose.archive_before_pick(res, "B", rp3)
        ok3 = len(s3) == 1 and ".x." in s3[0].name
    except Exception as e:  # noqa: BLE001
        ok3, s3 = False, [repr(e)]
    expect("P6 审查 L3：旧配方不是 UTF-8 时照样存档（档位记 x），不报错", ok3, str(s3))
    # M1 / AM-10: a chorus-exception atom needs the user's own words
    lyr = chr(10).join(["[Verse 1]", "门口的饭盒还温着", "楼道里没有一个人", "", "[Chorus]", "谁在敲门", "谁在敲门", "",
                        "[Verse 2]", "灯一盏一盏亮了", "我还站在原地", "", "[Chorus]", "谁在敲门", "谁在等我", "", "[Outro]", "饭盒还温着", ""])
    rec = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "male", "language": "zh", "candidate": "c01", "locks": [],
           "anchors": ["R.tempo.relaxed-80-100", "H.mode.minor"],
           "atoms": ["V.part.baritone", "R.tempo.relaxed-80-100", "H.mode.minor", "T.inst.felt-piano", "L.function.final-chorus-line-change"],
           "scores": {"novelty": 0.7}}
    mat = {"tempo": 92, "key": "A", "mode": "minor", "key_in_style": False, "language": "zh", "target_length": "3:00", "title": "饭盒",
           "global": ["V.part.baritone", "R.tempo.relaxed-80-100", "H.mode.minor", "L.function.final-chorus-line-change"],
           "sections": [{"name": "Verse 1", "atoms": ["T.inst.felt-piano"], "energy": 3}, {"name": "Chorus", "energy": 5},
                        {"name": "Verse 2", "energy": 3}, {"name": "Chorus", "energy": 6}, {"name": "Outro", "energy": 2}]}
    cp = _p4_project(base, "p6-chorus", rec, mat, lyr)
    card = Path(CC.compile_project(cp)["card_path"])

    def rules_for(user_words: str) -> dict:
        (cp / "02_brief" / "brief-creative.md").write_text("## 3 设计区" + chr(10) + "- user_requests：" + user_words + chr(10),
                                                         encoding="utf-8")
        atoms_checks.reset()
        jp = tmp / "p6-chorus.json"
        with contextlib.redirect_stdout(io.StringIO()):
            _run_check(card, "--json", str(jp))
        return {i.get("rule"): i for i in json.loads(jp.read_text(encoding="utf-8"))["issues"]}

    no = rules_for("无")
    yes = rules_for("用户 2026-11-21：最后一遍副歌改一行")
    expect("P6 审查 M1：配方有“末遍改一行”但用户没要时，副歌文字不同照报（CB-18）并报 AM-10",
           "CB-18" in no and "AM-10" in no, str(sorted(k for k in no if k)))
    expect("P6 审查 M1：user_requests 里有用户原话时，CB-18 和 AM-10 都不报",
           "CB-18" not in yes and "AM-10" not in yes, str(sorted(k for k in yes if k)))
    # L6: an instrumental card keeps the keep comments
    ip = _p4_project(base, "p6-inst", dict(rec, vocal=False, vocal_gender=None), mat, "<!-- keep: CB-21 测试理由 -->" + chr(10) + lyr)
    itext = Path(CC.compile_project(ip)["card_path"]).read_text(encoding="utf-8")
    expect("P6 审查 L6：纯器乐卡也把歌词来源里的 keep 注释带进来", "keep: CB-21 测试理由" in itext, itext[-300:])


def _p7_fixes(tmp: Path) -> None:
    """P7 (2026-11-22): lyric atoms follow the song's language (P6 doubt 3); CB-31a / CB-31b under the atom layer (doubt 4)."""
    import atoms_checks  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415
    import compose  # noqa: PLC0415

    expect("P7 语言：ko+en、Korean / English、列表都认成两种语言",
           compose.song_langs("ko+en") == {"ko", "en"} and compose.song_langs("Korean / English") == {"ko", "en"}
           and compose.song_langs(["ko-KR", "en"]) == {"ko", "en"}, str(compose.song_langs("ko+en")))
    expect("P7 语言：没写或不认识时不过滤",
           compose.song_langs(None) is None and compose.song_langs("klingon") is None
           and compose.lang_ok("L.prosody.ja-no-n-tsu-peak", None))
    expect("P7 语言：只看歌词维的语言标记（H.prog.vi-iv-i-iii 是级数，不是越南语）",
           compose.lang_ok("H.prog.vi-iv-i-iii", {"ko"}) and not compose.lang_ok("L.prosody.ja-no-n-tsu-peak", {"ko"})
           and compose.lang_ok("L.prosody.ko-open-syllable", {"ko"})
           and compose.lang_ok("L.prosody.lang-switch-by-section", {"ko"}))
    expect("P7 语言：编译器把 ko+en 认成主语言 ko",
           CC.lang_code("ko+en") == "ko" and CC.lang_code("Korean / English") == "ko" and CC.lang_code("Korean") == "ko",
           str((CC.lang_code("ko+en"), CC.lang_code("Korean / English"))))
    real = atoms.DEFAULT_ROOT
    if (real / "schema.yaml").exists():
        empty = tmp / "p7-empty"
        empty.mkdir(exist_ok=True)
        _, al = atoms.load_library(real)
        for lang, other in (("ko", "ja"), ("ja", "ko")):
            bad = []
            for s in range(1, 13):
                r = compose.run({"seed": s, "view": "kpop-jpop", "language": lang}, real, atoms.VIEWS_DIR, 5, None, empty)
                bad += [x for x in r["anchors"] if not compose.lang_ok(x, {lang})]
            expect(f"P7 补锚点：{lang} 的歌不补 {other} 的韵律原子（kpop-jpop 12 个种子）", not bad, str(bad[:3]))
        compat = compose.load_compat(real)
        cmap = compose.conflict_map(al)
        with_ko = compose.build_pools(al, {"language": "ko"}, compat, set(), cmap)["L"]
        no_lang = compose.build_pools(al, {}, compat, set(), cmap)["L"]
        expect("P7 抽样：写了 ko 时 L 维候选池没有别的语言的原子，韩语的还在",
               all(compose.lang_ok(x, {"ko"}) for x in with_ko) and any(x.startswith("L.prosody.ko-") for x in with_ko)
               and any(not compose.lang_ok(x, {"ko"}) for x in no_lang),
               str(sorted(x for x in with_ko if not compose.lang_ok(x, {"ko"}))[:3]))
        r = compose.run({"seed": 3, "view": "kpop-jpop", "language": "klingon"}, real, atoms.VIEWS_DIR, 5, None, empty)
        expect("P7 语言：不认识的语言给提醒，不过滤", any("不认识" in w for w in r["warnings"]), str(r["warnings"][:3]))
        r = compose.run({"seed": 3, "view": "kpop-jpop", "language": "ko", "anchors": ["L.prosody.ja-no-n-tsu-peak"]},
                        real, atoms.VIEWS_DIR, 5, None, empty)
        expect("P7 语言：自己写了别的语言的锚点时照用，但给提醒",
               "L.prosody.ja-no-n-tsu-peak" in r["anchors"] and any("别的语言" in w for w in r["warnings"]), str(r["warnings"][:3]))
    else:
        skip("P7 语言：真实原子库还没安装（跳过）")
    # P7 calibration (2026-11-22): identity anchors fit the tempo; AF04 counts free atoms only; AF12 takes the matrix key / mode
    if (real / "schema.yaml").exists():
        empty2 = tmp / "p7-empty2"
        empty2.mkdir(exist_ok=True)
        _, al2 = atoms.load_library(real)
        bad_t = []
        for s in range(1, 13):
            r = compose.run({"seed": s, "view": "kr-rap-jersey-club-dj-remix", "tempo": 140}, real, atoms.VIEWS_DIR, 5, None, empty2)
            bad_t += [x for x in r["anchors"] if not compose.tempo_ok(al2[x], 140)]
        expect("P7 校准：按视图身份补的锚点要合这首的速度（kr-rap 视图 140 BPM，12 个种子）", not bad_t, str(bad_t[:3]))
        fx = ["R.kit.four-on-the-floor", "M.hook.repeated-note"]
        miss1, note1 = atoms_checks.anchor_roles_missing(fx, al2, True, {"key": "A", "mode": "major"})
        miss2, note2 = atoms_checks.anchor_roles_missing(fx, al2, True, {})
        expect("P7 校准：AF12 认段落矩阵的 key / mode 是调性中心（矩阵没写时照报）",
               not miss1 and bool(note1) and any("调性中心" in x for x in miss2) and note2 is None, str((miss1, miss2)))
    fake = {f"T.x.a{i}": {"seen_in": {"view-x": 0.9}} for i in range(5)}
    fake.update({"T.x.f1": {"seen_in": {"ctx-y": 0.9}}, "T.x.f2": {"seen_in": {"ctx-z": 0.9}},
                 "T.x.f3": {"seen_in": {"ctx-w": 0.9}}, "T.x.f4": {"seen_in": {"view-x": 0.9}}})
    th = dict(atoms_checks.DEFAULT_TH)
    free = ["T.x.f1", "T.x.f2", "T.x.f3", "T.x.f4"]
    expect("P7 校准：AF04 只看锚点和锁定以外的原子（锚点全来自视图时不报）",
           bool(atoms_checks.af04_messages(sorted(fake), fake, th)) and not atoms_checks.af04_messages(free, fake, th),
           str((atoms_checks.af04_messages(sorted(fake), fake, th), atoms_checks.af04_messages(free, fake, th))))
    proj = tmp / "p7-cb31"
    (proj / "02_brief").mkdir(parents=True, exist_ok=True)
    issues = [{"level": "WARN", "group": "brief", "message": "brief-creative 里没有策略卡那一行", "rule": "CB-31a"},
              {"level": "WARN", "group": "brief", "message": "brief-creative 2a 没写 sp.py ledger compare 的结果", "rule": "CB-31b"}]
    for label, recipe in (("没有配方", None), ("有配方", {"tier": "B"})):
        out = atoms_checks.transform([dict(i) for i in issues], "", proj, {"recipe": recipe, "used": []})
        rules = {i.get("rule"): i for i in out}
        msg = (rules.get("CB-31b") or {}).get("message", "")
        expect(f"P7 CB-31（{label}）：不报策略卡，账本提示指向 brief-atoms 第 7 节和 ledger show --overused",
               "CB-31a" not in rules and "brief-atoms 第 7 节" in msg and "ledger show --overused" in msg,
               str({k: v.get("message") for k, v in rules.items()}))


def _p7_audit(tmp: Path) -> None:
    """P7 (2026-11-22): the audit's calibrating checks (brightness, width, vocal band; information only), the truncation
    diagnostics, and the energy contour without the quietest section. Synthetic signals and hand-made measures."""
    import json  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415
    import soundfile as sf  # noqa: PLC0415
    from scipy.signal import butter, sosfilt  # noqa: PLC0415

    import atoms_audit as AA  # noqa: PLC0415
    import atoms_matrix as AM  # noqa: PLC0415
    import creative_switches  # noqa: PLC0415
    import form_audit as FA  # noqa: PLC0415
    import qc_gate  # noqa: PLC0415

    # ---- the measuring functions on synthetic signals
    sr = 22050
    rng = np.random.default_rng(7)
    white = rng.standard_normal(sr * 4) * 0.1
    dark = sosfilt(butter(4, 800, "low", fs=sr, output="sos"), white)
    bw, bd = FA.brightness_of(white, sr), FA.brightness_of(dark, sr)
    expect("P7 测量：低通后的噪声比白噪声暗（高频占比低 20 dB 以上，频谱倾斜更负）",
           bw["hf_share_db"] - bd["hf_share_db"] > 20 and bw["tilt_db_oct"] > bd["tilt_db_oct"], f"{bw} / {bd}")
    mono2 = np.stack([white, white], axis=1)
    wide2 = np.stack([white, rng.standard_normal(sr * 4) * 0.1], axis=1)
    wm, ww = FA.stereo_width(mono2, sr), FA.stereo_width(wide2, sr)
    expect("P7 测量：左右相同 = 侧/中极低、相关 1；左右独立 = 侧/中约 0 dB、相关约 0",
           wm["side_mid_hp_db"] < -60 and wm["corr"] == 1.0 and abs(ww["side_mid_hp_db"]) < 1.0 and abs(ww["corr"]) < 0.1, f"{wm} / {ww}")
    expect("P7 测量：单声道文件没有宽度", FA.stereo_width(white[:, None], sr) is None)
    t = np.arange(sr * 2) / sr
    tone = FA.band_frames(np.sin(2 * np.pi * 1000 * t), sr, 0.1)
    low = FA.band_frames(np.sin(2 * np.pi * 80 * t), sr, 0.1)
    expect("P7 测量：1 kHz 正弦在人声频带里约 −3 dBFS，80 Hz 正弦几乎没有",
           abs(10 * np.log10(np.median(tone)) + 3.0) < 1.0 and 10 * np.log10(np.median(low) + 1e-30) < -40, f"{np.median(tone)} {np.median(low)}")
    on_off = np.tile(np.r_[np.ones(5), np.zeros(5)], 10)                       # 0.5 s sung, 0.5 s gap, ten times
    vocal = np.where(on_off > 0, 1e-2, 1e-9)
    acc = np.where(on_off > 0, 1e-4, 4e-4)                                     # the accompaniment is 6 dB fuller in the gaps
    g = FA.vocal_gaps(vocal, acc, 0.0, 10.0, 0.1)
    expect("P7 测量：伴奏只在人声停顿处更满 → gap_fill_db 约 +6 dB，在唱的帧占一半",
           abs(g["gap_fill_db"] - 6.02) < 0.1 and g["vocal_active_frac"] == 0.5 and g["vocal_share_singing"] > 0.98, str(g))
    expect("P7 测量：一直在唱时比不了停顿", FA.vocal_gaps(np.full(100, 1e-2), np.full(100, 1e-4), 0.0, 10.0, 0.1)["gap_fill_db"] is None)
    # ---- truncation diagnostics: same verdict as truncation(), plus the numbers
    ana = {"silence": {"tail_rms_db": -13.0, "tail_s": 0.0}, "short_term_lufs_3s": [-12.0] * 39 + [-11.0]}
    d = AA.truncation_detail(ana)
    expect("P7 截断诊断：判定和 truncation() 一样，另给差值、离阈值多远、最后一窗", d["cut"] is True and AA.truncation(ana)[0] is True
           and d["gap_db"] == 1.0 and d["margin_db"] == round(1.0 - AA.TRUNC_TAIL_GAP_DB, 2) and d["last_vs_median_lu"] == 1.0, str(d))
    ok = dict(ana, silence={"tail_rms_db": -70.0, "tail_s": 0.6})
    expect("P7 截断诊断：收住的结尾 cut 是 False，没有数据时全是 None", AA.truncation_detail(ok)["cut"] is False
           and AA.truncation_detail(ok)["tail_silence_s"] == 0.6 and AA.truncation_detail({})["gap_db"] is None)
    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P7 审计：真实原子库还没安装（跳过）")
        return
    lib = atoms.load_library(atoms.DEFAULT_ROOT)[1]
    qd = qc_gate._duration_atoms(dict(ana, duration_s=150.0), {"duration_s": [120, 240]}, {"abrupt_end": False})
    expect("P7 截断诊断：开关打开时 qc 的 duration 检查带着这些数，判定不变", qd["status"] == "FAIL" and qd["truncation"]["gap_db"] == 1.0
           and qd["truncated"] is True, str(qd.get("truncation")))
    # ---- the energy contour without the quietest section (the verdict is unchanged)
    names = ["Verse 1", "Chorus", "Verse 2", "Bridge", "Outro"]
    m = AM.normalize({"global": ["V.part.alto"], "sections": [{"name": n, "energy": e} for n, e in zip(names, [2, 3, 4, 5, 1])]},
                     None, lib)[0]
    au = {"sections": {"items": [{"name": n, "lufs": v} for n, v in zip(names, [-13.0, -11.0, -14.0, -12.0, -30.0])]}}
    c = AA._contour(au, m)
    expect("P7 能量轮廓：判定照旧（0.5 实现），去掉最安静的一段后 0，去掉设计能量最低的段后 0",
           c["realized"] is True and c["spearman"] == 0.5 and c["spearman_wo_quietest"] == 0.0 and c["quietest"] == ["Outro", 1, -30.0]
           and c["spearman_wo_min_energy"] == 0.0 and c["min_energy_dropped"] == 1, str(c))
    # ---- the calibrating checks on hand-made measures
    base = tmp / "p7audit"
    base.mkdir()
    sec = ["Verse 1", "Chorus", "Verse 2", "Bridge", "Chorus 2"]
    recipe = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "zh", "locks": [], "anchors": [],
              "atoms": ["V.part.alto", "P.tone.bright-top", "P.stereo.wide", "T.inst.808-bass", "T.inst.bell-melody",
                        "P.stereo.doubled-wide-chorus", "T.proc.horror-movie-samples", "X.register.mid-yield", "P.tone.rolled-off-highs"]}
    matrix = {"tempo": 92, "global": ["V.part.alto", "P.tone.bright-top", "P.stereo.wide"],
              "sections": [{"name": "Verse 1", "atoms": ["T.inst.808-bass", "T.inst.bell-melody"], "energy": 3},
                           {"name": "Chorus", "atoms": ["P.stereo.doubled-wide-chorus"], "energy": 6},
                           {"name": "Verse 2", "atoms": ["T.proc.horror-movie-samples", "X.register.mid-yield"], "energy": 4},
                           {"name": "Bridge", "atoms": ["P.tone.rolled-off-highs"], "energy": 2},
                           {"name": "Chorus 2", "atoms": ["P.stereo.doubled-wide-chorus"], "energy": 8}]}
    proj = _p4_project(base, "p7song", recipe, matrix, None)
    if not creative_switches.enabled("atoms", proj):
        skip("P7 审计：发散层总开关关着，原子层的用例跳过")
        return

    def rows(hf, sm, share, gap):
        return [{"name": n, "start_s": 20.0 * i, "end_s": 20.0 * (i + 1), "hf_share_db": a, "tilt_db_oct": -2.0, "side_mid_hp_db": b,
                 "stem_share": s, "gap_fill_db": gg, "vocal_active": True} for i, (n, a, b, s, gg) in enumerate(zip(sec, hf, sm, share, gap))]

    meas = {"units": "sections", "vocal_stem": "lead_vocals", "overall": {"hf_share_db": -12.5, "side_mid_hp_db": -5.0},
            "per_unit": rows([-12, -11, -12, -24, -11], [-12, -4, -12, -12, -4], [0.85, 0.6, 0.3, 0.5, 0.6], [5.0, 0.5, 1.0, None, 0.5]),
            "stems_width": {}}
    names5 = sec
    audit = {"tempo": {"bpm_refined": 92.0}, "key": {"global": None}, "atom_measures": meas,
             "sections": {"items": [{"name": n, "lufs": v} for n, v in zip(names5, [-16.0, -11.0, -14.0, -18.0, -9.0])]},
             "ai_default_flags": [{"id": f, "flagged": False, "basis": "x"} for f in ("A1", "A2", "A4")]}
    blk = AA.atom_checks(audit, proj)
    cal = {(i["atom"], i["check"]): i for i in blk["items"] if i["check"] in AA.INFO_ONLY}
    got = {k: v["result"] for k, v in cal.items()}
    B, W, V = AA.CHECK["bright"], AA.CHECK["width"], AA.CHECK["vocal_band"]
    expect("P7 明暗：只在桥段的卷掉高频比其余段暗 → 是；全曲的亮高频按全曲 → 是",
           got.get(("P.tone.rolled-off-highs", B)) is True and got.get(("P.tone.bright-top", B)) is True, str(got))
    expect("P7 明暗：乐器原子（808、铃）的 brightness 是它自己的音色，不按整曲核对",
           not any(k == ("T.inst.808-bass", B) or k == ("T.inst.bell-melody", B) for k in cal), str(sorted(cal)))
    expect("P7 宽度：全曲宽 → 是；副歌比其余段宽 8 dB → 副歌拉宽是", got.get(("P.stereo.wide", W)) is True
           and got.get(("P.stereo.doubled-wide-chorus", W)) is True, str(got))
    expect("P7 人声频带：yields 0.85 → 是；gaps-only 停顿处 +5 dB → 是；occupies 0.3 → 是",
           got.get(("T.inst.808-bass", V)) is True and got.get(("T.inst.bell-melody", V)) is True
           and got.get(("T.proc.horror-movie-samples", V)) is True, str(got))
    expect("P7 人声频带：同段只有占频带的原子时，让开的原子说不清", got.get(("X.register.mid-yield", V)) is None
           and "占人声频带的原子" in cal[("X.register.mid-yield", V)]["basis"], cal.get(("X.register.mid-yield", V), {}).get("basis", ""))
    expect("P7 只作信息：三项新核对 evidence 是 false，不进照做率", all(v["evidence"] is False for v in cal.values())
           and not (set(AA.compliance_items(blk)) & AA.INFO_ONLY), str(AA.compliance_items(blk)))
    expect("P7 只作信息：判出了是或否的原子照样出听题（P.tone.rolled-off-highs、T.inst.808-bass 还在 listen）",
           "P.tone.rolled-off-highs" in blk["listen"] and "T.inst.808-bass" in blk["listen"], str(blk["listen"]))
    expect("P7 终端摘要：校准中的几项单独计数，不混进自动核对", "校准中" in AA.summary_line(blk)
           and f"自动 {len([i for i in blk['items'] if i['check'] not in AA.INFO_ONLY])} 项" in AA.summary_line(blk), AA.summary_line(blk))
    flip = dict(audit, atom_measures=dict(meas, per_unit=rows([-12, -11, -12, -9, -11], [-12, -12, -12, -12, -12],
                                                              [0.85, 0.6, 0.3, 0.5, 0.6], [5.0, 0.5, 1.0, None, 0.5])))
    g2 = {(i["atom"], i["check"]): i["result"] for i in AA.atom_checks(flip, proj)["items"] if i["check"] in AA.INFO_ONLY}
    expect("P7 反例：桥段反而更亮 → 卷掉高频是否；副歌和主歌一样宽 → 副歌拉宽是否",
           g2.get(("P.tone.rolled-off-highs", B)) is False and g2.get(("P.stereo.doubled-wide-chorus", W)) is False, str(g2))
    bad = dict(audit, atom_measures=dict(meas, per_unit=rows([-12] * 5, [-12] * 5, [1.6, 1.6, 1.6, 1.6, 1.6], [5.0] * 5)))
    g3 = {(i["atom"], i["check"]): i for i in AA.atom_checks(bad, proj)["items"] if i["check"] == V}
    expect("P7 人声频带：人声分轨比整曲还响（分轨对不上，例如换过人声）时不判",
           all(v["result"] is None and "对不上" in v["basis"] for v in g3.values()) and g3, str({k: v["basis"][:30] for k, v in g3.items()}))
    seg = dict(audit, atom_measures=dict(meas, units="segments"))
    g4 = {(i["atom"], i["check"]): i for i in AA.atom_checks(seg, proj)["items"] if i["check"] in AA.INFO_ONLY}
    expect("P7 定位：审计没有段落时，只在部分段落的原子不判，每段都在的按全曲判",
           g4[("P.tone.rolled-off-highs", B)]["result"] is None and "没有段落" in g4[("P.tone.rolled-off-highs", B)]["basis"]
           and g4[("P.tone.bright-top", B)]["result"] is True, str({k: v["result"] for k, v in g4.items()}))
    old = {k: v for k, v in audit.items() if k != "atom_measures"}
    g5 = [i for i in AA.atom_checks(old, proj)["items"] if i["check"] in AA.INFO_ONLY]
    expect("P7 旧 audit：没有 atom_measures 时三项都是说不清，提示重跑 sp.py audit",
           g5 and all(i["result"] is None and "重跑" in i["basis"] for i in g5), str([i["basis"][:20] for i in g5]))
    # ---- end to end on synthetic audio: the switch decides whether anything is measured
    e2e = tmp / "p7e2e"
    (e2e / "stems").mkdir(parents=True)
    n = sr * 12
    a = rng.standard_normal((n, 2)) * 0.05                                    # 0-6 s: bright and wide
    b = sosfilt(butter(4, 700, "low", fs=sr, output="sos"), rng.standard_normal(n)) * 0.3
    mix = np.concatenate([a[: n // 2], np.stack([b[n // 2:], b[n // 2:]], axis=1)])  # 6-12 s: dark and mono
    sf.write(str(e2e / "take.wav"), mix.astype(np.float32), sr)
    voc = (np.sin(2 * np.pi * 700 * np.arange(n) / sr) * 0.2 * (np.arange(n) // (sr // 2) % 2)).astype(np.float32)
    sf.write(str(e2e / "stems" / "lead_vocals.wav"), np.stack([voc, voc], axis=1), sr)
    sf.write(str(e2e / "stems" / "drums.wav"), (rng.standard_normal((n, 2)) * 0.02).astype(np.float32), sr)
    r2 = dict(recipe, atoms=["V.part.alto", "P.stereo.wide", "P.tone.rolled-off-highs"])
    pe = _p4_project(e2e, "song", r2, {"global": ["V.part.alto", "P.stereo.wide"],
                                       "sections": [{"name": "Verse 1"}, {"name": "Bridge", "atoms": ["P.tone.rolled-off-highs"]}]}, None)
    pj = json.loads((pe / "project.json").read_text(encoding="utf-8"))
    pj["sections"] = [{"name": "Verse 1", "start_s": 0.0}, {"name": "Bridge", "start_s": 6.0}]
    (pe / "project.json").write_text(json.dumps(pj, ensure_ascii=False), encoding="utf-8")
    res = FA.audit(e2e / "take.wav", pe, e2e / "stems")
    am = res.get("atom_measures") or {}
    pu = am.get("per_unit") or [{}, {}]
    expect("P7 端到端：开关打开、有配方时 audit.json 有 atom_measures（两段，前段比后段亮、宽）",
           am.get("units") == "sections" and len(pu) == 2 and pu[0]["hf_share_db"] > pu[1]["hf_share_db"] + 10
           and pu[0]["side_mid_hp_db"] > pu[1]["side_mid_hp_db"] + 20 and "lead_vocals" == am.get("vocal_stem")
           and am.get("params", {}).get("BRIGHT_DARK_MAX") == AA.BRIGHT_DARK_MAX, str(pu)[:300])
    items = {(i["atom"], i["check"]): i["result"] for i in (res.get("atoms") or {}).get("items") or []}
    expect("P7 端到端：只在桥段的卷掉高频判成是，audit.md 有测量表",
           items.get(("P.tone.rolled-off-highs", B)) is True and "明暗、宽度、人声频带的测量" in FA.render_md(res), str(items))
    pj["creative"] = {"atoms": "off"}       # P7e: a song with a matrix is of the atom flow unless it says off
    (pe / "project.json").write_text(json.dumps(pj, ensure_ascii=False), encoding="utf-8")
    off = FA.audit(e2e / "take.wav", pe, e2e / "stems")
    expect("P7 端到端：开关关着时一项都不算（没有 atom_measures，也没有 atoms），没有新的阈值字段",
           "atom_measures" not in off and "atoms" not in off and not any(k.startswith(("BRIGHT_", "WIDTH_", "VB_")) for k in off["thresholds"]),
           str([k for k in off if k.startswith("atom")]))
    pj["creative"] = {"atoms": "on"}
    (pe / "project.json").write_text(json.dumps(pj, ensure_ascii=False), encoding="utf-8")
    (pe / "02_brief" / "atoms-recipe.yaml").unlink()
    expect("P7 端到端：开关打开但没有配方时也不测", "atom_measures" not in FA.audit(e2e / "take.wav", pe, e2e / "stems"))


def _p7_compile(tmp: Path) -> None:
    """P7 compile fixes (2026-11-22): the five pilot cards' compiler defects, on small songs shaped like the pilot ones
    (p7-bigarch-new, p7-original-new, p7-dessert-new) without the reviewer's hand-written phrases and cues."""
    import atoms_matrix as M  # noqa: PLC0415
    import char_budget  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415

    # ---- phrase rules that need no library
    expect("P7 声部：tenor sax、alto saxophone、baritone guitar 是乐器，不算声部",
           not CC.PART_RE.findall("a breathy tenor sax answering each vocal line") and not CC.PART_RE.findall("alto saxophone")
           and not CC.PART_RE.findall("baritone guitar riffs"), str(CC.PART_RE.findall("alto saxophone")))
    expect("P7 声部：bass 只在 bass vocal / voice / singer 时算声部（808 bass 是乐器）",
           not CC.PART_RE.findall("deep 808 bass") and [p.lower() for p in CC.PART_RE.findall("a deep bass singer")] == ["bass"]
           and [p.lower() for p in CC.PART_RE.findall("breathy soprano")] == ["soprano"])
    expect("P7 短名：动词、分词从句前截断（sheng chords、snare roll、fingerpicked gayageum）",
           CC.head_np("sheng chords sustain under the chorus") == "sheng chords"
           and CC.head_np("a snare roll building into the chorus") == "snare roll"
           and CC.head_np("fingerpicked gayageum carries the pulse") == "fingerpicked gayageum",
           str([CC.head_np(t) for t in ("sheng chords sustain under the chorus", "a snare roll building into the chorus")]))
    expect("P7 短名：名词用法不截（a slow rise into the chorus、palm-muted chugging、string swells）",
           CC.head_np("a slow rise into the chorus") == "slow rise" and CC.head_np("palm-muted chugging") == "palm-muted chugging"
           and CC.head_np("string swells") == "string swells" and CC.head_np("a glassy music box melody") == "glassy music box",
           str([CC.head_np(t) for t in ("a slow rise into the chorus", "palm-muted chugging")]))
    expect("P7 短名：并列短语不截成半截（male and female vocals），形容词后的动名词不截（rhythmic toasting）",
           CC.head_np("male and female vocals trading lines") == "" and CC.head_np("rhythmic toasting over the groove") == "rhythmic toasting"
           and CC.head_np("the 808 enters only in the second verse") == "808",
           str([CC.head_np(t) for t in ("male and female vocals trading lines", "rhythmic toasting over the groove")]))
    expect("P7 覆盖：复数当单数算（breathy close-mic vocals 合并进 ... rap vocal 也算写了）",
           M.words_in_one_sentence("breathy close-mic vocals", "Korean male vocal, breathy close-mic and rap vocal.")
           and not M.words_in_one_sentence("breathy close-mic vocals", "Breathy pads. Close-mic vocal."))
    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P7 编译修补：真实原子库还没安装（跳过）")
        return
    _, al = atoms.load_library(atoms.DEFAULT_ROOT)
    lex = CC.instrument_lexicon(al)
    expect("P7 乐器词表：从原子库建，认得 sheng、guqin、gayageum、juno 106；melody、cuban、106 不单独算乐器",
           all(k in lex for k in ("sheng", "guqin", "gayageum", "juno 106", "snare", "guitar"))
           and not any(k in lex for k in ("melody", "cuban", "106", "low", "live")), str(sorted(lex)[:8]))
    ctx = {"gender": "male", "parts": set(), "atoms": al, "drumless": False,
           "m": {"used": ["R.kit.four-on-the-floor", "T.inst.muted-trumpet", "X.role.chordal-bed", "R.accent.snare-roll-build"]}}
    s_bad = CC.phrase_problems("breathy soprano", "V.timbre.breathy", ctx)
    s_ok = CC.phrase_problems("breathy close-mic vocals", "V.timbre.breathy", ctx)
    expect("P7 声部：男声歌里 breathy soprano 和性别词一样扣到不用（-10）", s_bad[0] <= -10 and s_ok[0] == 0, f"{s_bad} / {s_ok}")
    fem = dict(ctx, gender="female", _song_words={})
    expect("P7 声部：女声歌里 warm baritone 不用", CC.phrase_problems("warm baritone", "V.timbre.warm", fem)[0] <= -10)
    expect("P7 乐器：笙、电钢都点名了这首没有的乐器", "sheng" in CC.foreign_instruments("sheng chords sustain under the chorus",
           "X.role.chordal-bed", ctx) and CC.foreign_instruments("warm electric piano holding long chords", "X.role.chordal-bed", ctx))
    expect("P7 乐器：有鼓组时 snare roll 不算外来乐器", not CC.foreign_instruments("a snare roll building into the chorus",
           "R.accent.snare-roll-build", ctx), str(CC.foreign_instruments("a snare roll building into the chorus", "R.accent.snare-roll-build", ctx)))
    with_sheng = dict(ctx, _song_words={}, m={"used": ctx["m"]["used"] + ["T.inst.sheng-cluster"]})
    expect("P7 乐器：这首有笙时笙的写法照用", not CC.foreign_instruments("sheng chords sustain under the chorus", "X.role.chordal-bed", with_sheng))
    expect("P7 混音参数：check-input 当参数的写法扣分（pumping sidechain）",
           CC.phrase_problems("pumping sidechain", "P.dyn.sidechain-pump", dict(ctx, _song_words={}))[0] < 0)
    base = tmp / "p7compile"
    base.mkdir()

    def lyrics(*secs):
        out = []
        for name, lines in secs:
            out += [f"[{name}]"] + list(lines) + [""]
        return chr(10).join(out)

    # ---- like p7-bigarch-new: female house song, a global kick and bass, a Break that falls from 8 to 2
    rb = {"tier": "B", "view": "dance-pop-house", "vocal": True, "vocal_gender": "female", "language": "ko+en", "candidate": "c1",
          "locks": [], "anchors": ["R.kit.four-on-the-floor", "P.dyn.sidechain-pump"],
          "atoms": ["R.kit.four-on-the-floor", "T.synth.analog-synth-bass", "P.dyn.sidechain-pump", "T.inst.nylon-guitar",
                    "T.inst.timpani", "V.delivery.belting", "V.stack.backing-choir"]}
    mb = {"tempo": 124, "key": "A", "mode": "major", "language": "ko+en", "title": "Arch", "target_length": "3:10",
          "global": ["R.kit.four-on-the-floor", "T.synth.analog-synth-bass", "P.dyn.sidechain-pump"],
          "sections": [{"name": "Verse 1", "atoms": ["T.inst.nylon-guitar"], "energy": 4},
                       {"name": "Chorus", "atoms": ["T.inst.timpani", "V.delivery.belting", "V.stack.backing-choir"], "energy": 8},
                       {"name": "Break", "atoms": ["T.inst.nylon-guitar"], "energy": 2},
                       {"name": "Chorus", "atoms": ["T.inst.timpani", "V.delivery.belting", "V.stack.backing-choir"], "energy": 8},
                       {"name": "Outro", "atoms": ["T.inst.nylon-guitar"], "energy": 3}]}
    lb = lyrics(("Verse 1", ["얼마나 큰지 보러 왔지", "불빛 아래 줄을 따라"]), ("Chorus", ["They call it Big Arch", "They call it Big Arch"]),
                ("Break", ["마지막 한입은 아껴 둘래"]), ("Chorus", ["They call it Big Arch", "They call it Big Arch"]),
                ("Outro", ["They call it Big Arch"]))
    res = CC.compile_project(_p4_project(base, "arch", rb, mb, lb), dry=True)
    st, tags = res["style"], res["tags"]
    expect("P7 人声句：配方是女声、没有声部原子时写 Korean female vocal", "Korean female vocal" in st, st[:80])
    expect("P7 侧链：编译器挑物理描述（ducks under every kick），check-input 不报混音参数（CB-24d）",
           "ducks under every kick" in st and "sidechain" not in st.lower()
           and not [i for i in char_budget.check(res["card_text"]) if "混音参数" in i["message"]], st)
    expect("P7 变薄：能量 8→2 的 Break 写成只剩这一段自己的声音，P7c 起 global 的鼓组留在画面里（kick, nylon-string guitar and voice only）",
           "[Break - four-on-the-floor kick, nylon-string guitar and voice only]" in tags, str(tags))
    # P7f (review low 9): the note names exactly what is taken as out: the global T bass, not the global kit (P7c keeps it)
    gone = [mt.group(1).split(", ") for n in res["notes"] if "能量 8→2" in n
            for mt in [re.search(r"global 里的 (.+?) 在这一段当作退出", n)] if mt]
    expect("P7 变薄：报告写明 global 里的 T 类贝斯（analog synth bass）在这一段当作退出，鼓组不算退出（P7c 起留在画面里）",
           gone == [["T.synth.analog-synth-bass"]], str(res["notes"]))
    expect("P7 变薄：能量只掉到 3 的 Outro 不套用（不写 only）", not any(t.startswith("[Outro") and "only" in t for t in tags), str(tags))
    # ---- like p7-dessert-new: male rap song, a breathy timbre, a chordal bed with no instrument of its own, a snare-roll build
    rd = {"tier": "B", "view": "kr-rap-jersey-club-dj-remix", "vocal": True, "vocal_gender": "male", "language": "ko+en",
          "candidate": "c2", "locks": [], "anchors": ["R.kit.four-on-the-floor", "R.accent.snare-roll-build"],
          "atoms": ["R.kit.four-on-the-floor", "V.flow.rap-vocal", "V.timbre.breathy", "T.inst.muted-trumpet", "T.artic.slap-bass",
                    "X.role.chordal-bed", "R.accent.snare-roll-build", "T.inst.gong"]}
    md = {"tempo": 140, "key": "F", "mode": "minor", "language": "ko+en", "title": "Dessert", "target_length": "3:20",
          "global": ["R.kit.four-on-the-floor", "V.flow.rap-vocal"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.muted-trumpet"], "energy": 3},
                       {"name": "Verse 1", "atoms": ["T.inst.muted-trumpet", "T.artic.slap-bass"], "energy": 5},
                       {"name": "Pre-Chorus", "atoms": ["X.role.chordal-bed", "R.accent.snare-roll-build"], "energy": 6},
                       {"name": "Chorus", "atoms": ["X.role.chordal-bed", "V.timbre.breathy"], "energy": 7},
                       {"name": "Build", "atoms": ["R.accent.snare-roll-build"], "energy": 7},
                       {"name": "Drop", "atoms": ["T.inst.gong", "T.artic.slap-bass"], "energy": 8},
                       {"name": "Outro", "atoms": ["T.inst.muted-trumpet"], "energy": 3}]}
    ld = lyrics(("Verse 1", ["얼마나 큰지 보러 왔지", "소문은 벌써 돌았지"]), ("Pre-Chorus", ["Crispy onions, white cheddar"]),
                ("Chorus", ["Still got room for dessert", "Still got room for dessert"]), ("Build", ["따로 있어"]))
    res = CC.compile_project(_p4_project(base, "dessert", rd, md, ld), dry=True)
    st, tags = res["style"], res["tags"]
    expect("P7 人声句：男声歌不写 soprano，人声句带 male", "soprano" not in st.lower()
           and re.search(r"\bKorean male\b", st.split(".")[0]) is not None, st[:90])
    expect("P7 乐器：不写这首没有的笙，铺底原子改用不点名乐器的那句（2212）", "sheng" not in st.lower() and "sheng" not in " ".join(tags).lower()
           and "long held chords" in st.lower(), st)
    expect("P7 乐器：有鼓组的歌 snare roll 写进 Style", "snare roll" in st.lower(), st)
    pre = next((t for t in tags if t.startswith("[Pre-Chorus")), "")
    expect("P7 提示：Pre-Chorus 不会说了 only 又说 enters", not ("only" in pre and "enters" in pre), pre)
    expect("P7 提示：用短名词，不搬长写法（没有 sustain、building）", not any(re.search(r"\b(sustains?|building)\b", t) for t in tags), str(tags))
    expect("P7 提示：只在 Drop 出现的锣进标签（gong enters）", any(t.startswith("[Drop") and "gong enters" in t for t in tags), str(tags))
    # ---- like p7-original-new: male talk-rap, live drums only in the last chorus, a two-layer atom with no fitting wording
    ro = {"tier": "B", "view": "mandarin-deadpan-minimal-trap", "vocal": True, "vocal_gender": "male", "language": "ko+en",
          "candidate": "c3", "locks": [], "anchors": ["T.inst.bell-melody", "V.phonation.speech-like"],
          "atoms": ["R.perc.finger-snaps", "V.phonation.speech-like", "V.flow.talk-rap", "X.density.two-layer", "T.inst.bell-melody",
                    "T.inst.gayageum", "T.inst.live-drums"]}
    mo = {"tempo": 140, "key": "G", "mode": "minor", "language": "ko+en", "title": "Original", "target_length": "2:45",
          "global": ["R.perc.finger-snaps", "V.phonation.speech-like", "V.flow.talk-rap", "X.density.two-layer"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.bell-melody"], "energy": 2},
                       {"name": "Verse 1", "atoms": ["T.inst.bell-melody"], "energy": 3},
                       {"name": "Chorus", "atoms": ["T.inst.gayageum"], "energy": 5},
                       {"name": "Bridge", "atoms": ["T.inst.bell-melody"], "energy": 2},
                       {"name": "Chorus", "atoms": ["T.inst.gayageum", "T.inst.live-drums"], "energy": 7},
                       {"name": "Outro", "atoms": ["T.inst.bell-melody"], "energy": 2}]}
    lo = lyrics(("Verse 1", ["얼마나 큰지 보러 왔지"]), ("Chorus", ["콜라는 제로 말고 오리지널"]), ("Bridge", ["One bite"]),
                ("Chorus", ["콜라는 제로 말고 오리지널"]), ("Outro", ["잘 먹었습니다"]))
    res = CC.compile_project(_p4_project(base, "original", ro, mo, lo), dry=True)
    st, tags = res["style"], res["tags"]
    expect("P7 人声句：同一个中心词只写一次（speech-like and talk-rap delivery），带 male",
           "Korean male vocal, speech-like and talk-rap delivery" in st and st.lower().count("delivery") == 1, st[:100])
    expect("P7 乐器：不写这首没有的古琴", "guqin" not in st.lower(), st)
    last = [t for t in tags if t.startswith("[Chorus")][-1:]
    expect("P7 提示：最后一遍副歌先写现场鼓进来（显著度：鼓组、只此一段）", bool(last) and last[0].startswith("[Chorus - live drums enter"),
           str(last))
    # ---- a duet keeps its duet line; no gender word is added to it
    rdu = dict(ro, vocal_gender="duet", candidate="c4")
    res = CC.compile_project(_p4_project(base, "duet", rdu, mo, lo), dry=True)
    expect("P7 人声句：对唱不加性别词（照旧写 male and female duet）",
           "male and female duet" in res["style"] and "male vocal," not in res["style"].lower(), res["style"][:90])


def _p7b(tmp: Path) -> None:
    """P7 round 2 (2026-11-22): lower tier bands, nearest-to-band fallback, truncation 12 dB, AM-11 / AM-12 / AM-13."""
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415
    import json  # noqa: PLC0415

    import atoms_audit as AA  # noqa: PLC0415
    import atoms_checks  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415
    import compose  # noqa: PLC0415

    mk = lambda i, n, e: {"id": f"c{i:02d}", "mode": "blend", "novelty": n, "rare_pairs": 9, "hard": [], "soft": [], "exec": e,  # noqa: E731
                          "coherence_proxy": 0.0, "atoms": [f"T.x.{i}"]}
    # P7f (review low 9): the band and the line as behaviour, not as constants
    edge = compose.choose([mk(1, 0.61, 0.99), mk(2, 0.63, 0.40), mk(3, 0.77, 0.95)], {"B": compose.DEFAULT_BANDS["B"]})
    cut = [AA.truncation({"silence": {"tail_rms_db": t}, "short_term_lufs_3s": [-14.5] * 5})[0] for t in (-24.0, -26.0, -27.0)]
    expect("P7 第二轮：B 档区间 0.62–0.76（0.63 进档，0.61、0.77 可执行度再高也不进），截断线 12 dB（结尾只低 9.5、11.5 dB 判截断，"
           "低 12.5 dB 不判；旧线 10 dB 时 11.5 不算截断）",
           compose.DEFAULT_BANDS["B"] == [0.62, 0.76] and edge.get("B", {}).get("candidate") == "c02" and cut == [True, True, False],
           str((edge, cut)))
    picks = compose.choose([mk(1, 0.95, 0.99), mk(2, 0.92, 0.95), mk(3, 0.81, 0.40)], {"B": [0.62, 0.76]})
    expect("P7 第二轮：区间内没有候选时取离区间最近的，不取可执行度最高的远处那张", picks.get("B", {}).get("candidate") == "c03", str(picks))
    lyr = chr(10).join(["[Verse 1]", "门口的饭盒还温着", "楼道里没有一个人", "", "[Chorus]", "谁在敲门", "谁在敲门", "",
                        "[Verse 2]", "灯一盏一盏亮了", "我还站在原地", "", "[Chorus]", "谁在敲门", "谁在敲门", "", "[Outro]", "饭盒还温着", ""])
    base = tmp / "p7b-projects"
    base.mkdir(parents=True, exist_ok=True)
    rec = {"tier": "B", "view": "pop-mandopop", "vocal": True, "vocal_gender": "male", "language": "zh", "candidate": "c01", "locks": [],
           "anchors": ["R.tempo.relaxed-80-100", "H.mode.minor"],
           "atoms": ["V.flow.talk-rap", "R.tempo.relaxed-80-100", "H.mode.minor", "T.inst.felt-piano"], "scores": {"novelty": 0.7}}
    mat = {"tempo": 92, "key": "A", "mode": "minor", "key_in_style": False, "language": "zh", "target_length": "3:00", "title": "饭盒",
           "global": ["V.flow.talk-rap", "R.tempo.relaxed-80-100", "H.mode.minor"],
           "sections": [{"name": "Verse 1", "atoms": ["T.inst.felt-piano"], "energy": 3}, {"name": "Chorus", "energy": 5},
                        {"name": "Verse 2", "energy": 3}, {"name": "Chorus", "energy": 6}, {"name": "Outro", "energy": 2}]}

    def rules(name, recipe, matrix) -> dict:
        p = _p4_project(base, name, recipe, matrix, lyr)
        card = Path(CC.compile_project(p)["card_path"])
        atoms_checks.reset()
        jp = tmp / f"{name}.json"
        with contextlib.redirect_stdout(io.StringIO()):
            _run_check(card, "--json", str(jp))
        return {i.get("rule"): i for i in json.loads(jp.read_text(encoding="utf-8"))["issues"]}

    bad = rules("p7b-bad", rec, mat)
    expect("P7 第二轮：没写 genre、没有音色和声部、主副歌唱法律动一样，AM-11 / AM-12 / AM-13 都报",
           all(r in bad and bad[r]["level"] == "WARN" for r in ("AM-11", "AM-12", "AM-13")), str(sorted(k for k in bad if k)))
    rec2 = dict(rec, atoms=rec["atoms"] + ["V.timbre.bright", "V.part.baritone", "V.delivery.belting"])
    mat2 = dict(mat, genre="mandopop ballad")
    mat2["global"] = mat["global"] + ["V.timbre.bright", "V.part.baritone"]
    mat2["sections"] = [{"name": "Verse 1", "atoms": ["T.inst.felt-piano"], "energy": 3},
                        {"name": "Chorus", "atoms": ["V.delivery.belting"], "energy": 5},
                        {"name": "Verse 2", "atoms": ["T.inst.felt-piano"], "energy": 3},
                        {"name": "Chorus", "atoms": ["V.delivery.belting"], "energy": 6}, {"name": "Outro", "energy": 2}]
    good = rules("p7b-good", rec2, mat2)
    expect("P7 第二轮：写了 genre、有音色和声部、副歌换了唱法，三条都不报",
           not any(r in good for r in ("AM-11", "AM-12", "AM-13")), str(sorted(k for k in good if k)))


def _p7b_compile(tmp: Path) -> None:
    """P7b compile (2026-11-22): the genre rides with the tempo right after the voice (C1), the signature sound leads its
    sentence and the intro names it (C2), singing and groove changes come first in the section tags (C3), the voice part
    and the timbre are both written (C4)."""
    import char_budget  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415

    w: list[str] = []
    expect("P7b 流派：列表读成 a and b，空的和不认的类型不用",
           CC.genre_of({"genre": ["vocal house", "dance-pop"]}, w) == "vocal house and dance-pop"
           and CC.genre_of({"genre": 5}, w) is None and CC.genre_of({}, w) is None and CC.genre_of({"genre": " . "}, w) is None)
    w2: list[str] = []
    CC.genre_of({"genre": "house at 124 BPM"}, w2)
    expect("P7b 流派：genre 里写了速度给提醒（速度只写 tempo）", any("速度" in x for x in w2), str(w2))
    expect("P7b 前奏短名：旋律乐器加 riff，已经说了旋律线的、打击乐、低音不加",
           CC._motif_name("T.inst.muted-trumpet", {}, "muted trumpet") == "muted trumpet riff"
           and CC._motif_name("T.inst.bell-melody", {}, "bell melody") == "bell melody"
           and CC._motif_name("T.inst.gong", {}, "gong") == "gong"
           and CC._motif_name("T.artic.slap-bass", {"claims": {"low_end": "owner"}}, "slap bass") == "slap bass")
    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P7b 编译：真实原子库还没安装（跳过）")
        return
    base = tmp / "p7bcompile"
    base.mkdir()

    def lyrics(*secs):
        out = []
        for name, lines in secs:
            out += [f"[{name}]"] + list(lines) + [""]
        return chr(10).join(out)

    def first_sentence(style: str) -> str:
        return style.split(".")[0].lower()

    # ---- C1, C2: like p7-original-new (the rhythm sentence used to come fourth), the bell melody is the signature
    ro = {"tier": "B", "view": "mandarin-deadpan-minimal-trap", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c1", "locks": [], "anchors": ["T.inst.bell-melody", "F.break.measured-silence"],
          "atoms": ["R.perc.finger-snaps", "V.phonation.speech-like", "V.flow.talk-rap", "F.break.measured-silence",
                    "T.inst.bell-melody", "T.inst.gayageum", "T.inst.live-drums"]}
    mo = {"tempo": 140, "key": "G", "mode": "minor", "language": "ko", "title": "Original", "target_length": "2:45",
          "genre": "minimal Korean trap rap", "returns": "T.inst.bell-melody",
          "global": ["R.perc.finger-snaps", "V.phonation.speech-like", "V.flow.talk-rap", "F.break.measured-silence"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.bell-melody"], "energy": 2},
                       {"name": "Verse 1", "atoms": ["T.inst.bell-melody"], "energy": 3},
                       {"name": "Chorus", "atoms": ["T.inst.gayageum"], "energy": 5},
                       {"name": "Chorus", "atoms": ["T.inst.gayageum", "T.inst.live-drums"], "energy": 7}]}
    lo = lyrics(("Intro", ["I heard about a burger"]), ("Verse 1", ["얼마나 큰지 보러 왔지"]), ("Chorus", ["콜라는 제로 말고 오리지널"]),
                ("Chorus", ["콜라는 제로 말고 오리지널"]))
    res = CC.compile_project(_p4_project(base, "orig", ro, mo, lo), dry=True)
    st = res["style"]
    sents = [x.strip() for x in st.split(".") if x.strip()]
    k = st.find("Minimal Korean trap rap")
    expect("P7b 流派：和速度写成一句，紧跟人声句（P7c：Minimal Korean trap rap at 140 BPM with finger snaps …）",
           len(sents) > 1 and sents[1].startswith("Minimal Korean trap rap at 140 BPM with finger snaps"), st[:170])
    expect("P7b 流派：落在 Style 前 20 个词里，全曲只有一个 BPM",
           k >= 0 and len(st[:k].split()) + 4 <= 20 and char_budget._bpms(st) == [140], st[:170])
    res2 = CC.compile_project(_p4_project(base, "orig-nogenre", ro, {x: v for x, v in mo.items() if x != "genre"}, lo), dry=True)
    expect("P7b 流派：没写 genre 时编译报告提醒", any("没写 genre" in x for x in res2["warnings"]), str(res2["warnings"][-2:]))
    res3 = CC.compile_project(_p4_project(base, "orig-style", ro, dict(mo, style="Warm bell melody at 140 BPM."), lo), dry=True)
    expect("P7b 流派：矩阵写了整段 style 时不动，只在说明里提一句",
           res3["style"] == "Warm bell melody at 140 BPM." and any("genre" in x for x in res3["notes"]), res3["style"])
    res4 = CC.compile_project(_p4_project(base, "orig-inst", dict(ro, vocal=False), mo, None), dry=True)
    expect("P7b 流派：纯器乐写在 Instrumental only. 后面",
           res4["style"].startswith("Instrumental only. Minimal Korean trap rap at 140 BPM"), res4["style"][:90])
    tags = res["tags"]
    expect("P7b 签名：前奏点签名声音的名字（bell melody）", tags[0].startswith("[Intro - bell melody"), str(tags[:2]))
    expect("P7b 律动：最后一遍副歌先写鼓组进来（live drums enter）", tags[-1].startswith("[Chorus - live drums enter"), str(tags[-1:]))
    # ---- C2: like p7-dessert-new: the gong (tension 1) used to lead the instrument sentence, the muted trumpet is the signature
    rd = {"tier": "B", "view": "kr-rap-jersey-club-dj-remix", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c2", "locks": [], "anchors": ["R.kit.four-on-the-floor", "R.accent.snare-roll-build"],
          "atoms": ["R.kit.four-on-the-floor", "V.flow.rap-vocal", "T.inst.muted-trumpet", "T.artic.slap-bass", "T.inst.gong",
                    "R.accent.snare-roll-build"]}
    md = {"tempo": 140, "language": "ko", "title": "Dessert", "target_length": "3:20", "genre": "Korean trap and Jersey club",
          "returns": "T.inst.muted-trumpet", "global": ["R.kit.four-on-the-floor", "V.flow.rap-vocal"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.muted-trumpet"], "energy": 3},
                       {"name": "Verse 1", "atoms": ["T.inst.muted-trumpet", "T.artic.slap-bass"], "energy": 5},
                       {"name": "Build", "atoms": ["R.accent.snare-roll-build"], "energy": 7},
                       {"name": "Drop", "atoms": ["T.inst.gong", "T.artic.slap-bass"], "energy": 8}]}
    ld = lyrics(("Verse 1", ["얼마나 큰지 보러 왔지"]), ("Build", ["따로 있어"]))
    res = CC.compile_project(_p4_project(base, "dessert", rd, md, ld), dry=True)
    gong = next((x.strip() for x in res["style"].split(".") if "gong" in x.lower()), "")
    expect("P7b 签名：签名声音在乐器句里排第一个（gong 的 tension 高，以前排在前面；P7c 带冠词和动词）",
           gong.startswith("A muted trumpet"), res["style"])
    expect("P7b 签名：前奏还有底鼓时写 muted trumpet riff（P7c：和 global 的鼓组写在一起）",
           res["tags"][0] == "[Intro - muted trumpet riff over a four-on-the-floor kick]", str(res["tags"][:1]))
    drop = next((t for t in res["tags"] if t.startswith("[Drop")), "")
    expect("P7b 律动：Drop 前的军鼓滚奏结束不抢在乐器进来前面（gong enters 在前）", drop.startswith("[Drop - gong enters"), drop)
    res5 = CC.compile_project(_p4_project(base, "dessert-bass", rd, dict(md, returns="T.artic.slap-bass"), ld), dry=True)
    expect("P7b 签名：签名是低音也排第一个，不当成 over 后面的底；P7f 起写成低音线（a slap bass line answering the rap，不是光秃的 Slap bass）",
           re.search(r"\. A slap bass line answering the rap\b", res5["style"]) is not None
           and "over slap bass" not in res5["style"], res5["style"])
    # P7c: the signature heads the first sound sentence with its verb; every other sound keeps its own place words, so a
    # placed one cannot lend its place to the signature (P4 replay of qingshen: "Temple bells, suona in the instrumental break")
    late = ["T.inst.rhodes", "T.inst.cello", "T.inst.harp"]
    rq = dict(rd, atoms=rd["atoms"] + late)
    mq = {**md, "global": md["global"] + late}
    st1 = CC.compile_project(_p4_project(base, "late-sig", rq, mq, ld), dry=True)["style"]
    s1 = [x.strip() for x in st1.split(".") if x.strip()]
    n1 = next((n for n, x in enumerate(s1) if "muted trumpet" in x.lower()), None)
    expect("P7b/P7c 签名：签名声音带动词排在第一句乐器句的最前，位置词只跟着自己的乐器（gong on the drop）",
           n1 is not None and s1[n1].startswith("A muted trumpet answering") and "gong on the drop" in st1
           and all(len(x.split()) >= 4 for x in s1), st1)
    # ---- C2: the signature alone in a quiet intro
    ra = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "ko", "candidate": "c3",
          "locks": [], "anchors": [], "atoms": ["V.timbre.warm", "T.inst.bell-melody", "T.inst.rhodes"]}
    ma = {"tempo": 90, "language": "ko", "title": "Alone", "target_length": "3:00", "genre": "dream pop", "returns": "T.inst.bell-melody",
          "global": ["V.timbre.warm"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.bell-melody"], "energy": 1},
                       {"name": "Verse 1", "atoms": ["T.inst.bell-melody", "T.inst.rhodes"], "energy": 3}]}
    res = CC.compile_project(_p4_project(base, "alone", ra, ma, lyrics(("Verse 1", ["가나다라"]))), dry=True)
    expect("P7b 签名：前奏只有它一件时写 bell melody alone", res["tags"][0] == "[Intro - bell melody alone]", str(res["tags"][:1]))
    # ---- C3: the verse is talk-rap, the chorus is belted and half-time with a new instrument
    rc = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "ko", "candidate": "c4",
          "locks": [], "anchors": [], "atoms": ["V.flow.talk-rap", "V.delivery.belting", "R.tempo.half-double-switch",
                                                "R.kit.four-on-the-floor", "T.inst.timpani", "T.inst.rhodes"]}
    mc = {"tempo": 140, "language": "ko", "title": "Switch", "target_length": "3:00", "genre": "dance-pop",
          "global": ["R.kit.four-on-the-floor"],
          "sections": [{"name": "Verse 1", "atoms": ["V.flow.talk-rap", "T.inst.rhodes"], "energy": 3},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "R.tempo.half-double-switch", "T.inst.timpani",
                                                    "T.inst.rhodes"], "energy": 6}]}
    res = CC.compile_project(_p4_project(base, "switch", rc, mc, lyrics(("Verse 1", ["가나다라"]), ("Chorus", ["마바사아"]))), dry=True)
    ch = next((t for t in res["tags"] if t.startswith("[Chorus")), "")
    expect("P7b 唱法和律动在前：[Chorus - belted, half-time]（timpani 进来排在后面，被两项上限挤掉）", ch == "[Chorus - belted, half-time]", ch)
    # ---- C4: the voice part and the timbre are both written
    for part, gender, timbre, want in (("alto", "female", "V.timbre.bright", "bright"), ("soprano", "female", "V.timbre.breathy", "breathy"),
                                       ("baritone", "male", "V.timbre.raspy", "raspy")):
        rv = {"tier": "B", "view": None, "vocal": True, "vocal_gender": gender, "language": "ko", "candidate": "c5",
              "locks": [], "anchors": [], "atoms": [f"V.part.{part}", timbre, "R.kit.four-on-the-floor", "T.inst.rhodes"]}
        mv = {"tempo": 120, "language": "ko", "title": "Voice", "target_length": "3:00", "genre": "pop",
              "global": [f"V.part.{part}", timbre, "R.kit.four-on-the-floor"],
              "sections": [{"name": "Verse 1", "atoms": ["T.inst.rhodes"], "energy": 3}]}
        res = CC.compile_project(_p4_project(base, f"voice-{part}", rv, mv, lyrics(("Verse 1", ["가나다라"]))), dry=True)
        fs = first_sentence(res["style"])
        expect(f"P7b 人声句：{part} 和 {timbre} 都写在人声句里，性别词只写一次",
               re.search(rf"\b{part}\b", fs) is not None and want in fs and fs.count(gender) == 1
               and re.search(rf"\b{part}\b.*\b{part}\b", fs) is None, fs)
    rdp = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "ko", "candidate": "c6",
           "locks": [], "anchors": [], "atoms": ["V.part.alto", "V.timbre.deep", "R.kit.four-on-the-floor"]}
    mdp = {"tempo": 100, "language": "ko", "title": "Deep", "target_length": "3:00", "genre": "soul",
           "global": ["V.part.alto", "V.timbre.deep", "R.kit.four-on-the-floor"], "sections": [{"name": "Verse 1", "atoms": [], "energy": 3}]}
    res = CC.compile_project(_p4_project(base, "deep", rdp, mdp, lyrics(("Verse 1", ["가나다라"]))), dry=True)
    expect("P7b 人声句：音色的写法都写着另一性别时换成这首的（女声歌的 V.timbre.deep 写成 deep，不丢）",
           "deep" in first_sentence(res["style"]) and "male vocals" not in res["style"].lower().replace("female", "")
           and any("V.timbre.deep" in x for x in res["notes"]), res["style"][:120])
    long_ph = {f"T.inst.{x}": f"a very long and ornate description of the {x} playing everywhere in this song all along " * 3
               for x in ("rhodes", "cello", "harp", "erhu", "kalimba")}
    rl = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "male", "language": "ko", "candidate": "c7", "locks": [],
          "anchors": [], "atoms": ["V.part.tenor", "V.timbre.reedy", "R.kit.four-on-the-floor"] + list(long_ph)}
    ml = {"tempo": 100, "language": "ko", "title": "Long", "target_length": "3:00", "genre": "folk pop", "phrases": long_ph,
          "global": ["V.part.tenor", "V.timbre.reedy", "R.kit.four-on-the-floor"] + list(long_ph),
          "sections": [{"name": "Verse 1", "atoms": [], "energy": 3}]}
    res = CC.compile_project(_p4_project(base, "long", rl, ml, lyrics(("Verse 1", ["가나다라"]))), dry=True)
    fs = first_sentence(res["style"])
    expect("P7b 人声句：超过 1000 字符删短语时不删声部和音色", len(res["style"]) <= 1000 and res["dropped"]
           and "tenor" in fs and "reedy" in fs
           and not any(i["aid"].startswith(("V.part.", "V.timbre.")) for i in res["dropped"]), fs)


def _p7c_compile(tmp: Path) -> None:
    """P7c compile (2026-11-22): the Style in whole sentences like round 2's hand-written ones (A1 places from the matrix,
    A2 no fragments, A3 the voice arc, A4 signature and answers first, A5 said once, A6 length) and the opening (B7 the
    global groove from the first bar, B8 a stopped beat names no drums, B9 check-input AM-14)."""
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415
    import json  # noqa: PLC0415

    import atoms_checks  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415

    # ---- A1: where an atom plays, from the matrix (a fake context: no library needed)
    def sec(i, name, kind, own, vocal=True):
        return {"index": i, "name": name, "kind": kind, "own": own, "active": own, "vocal": vocal}

    secs = [sec(1, "Intro", "intro", [], False), sec(2, "Verse 1", "verse", ["T.a", "T.v", "V.x"]),
            sec(3, "Pre-Chorus", "pre", ["T.p"]), sec(4, "Chorus", "chorus", ["T.c", "V.c"]),
            sec(5, "Verse 2", "verse", ["T.a", "T.v", "T.once"]), sec(6, "Drop", "break", ["T.p", "T.d"], False),
            sec(7, "Chorus", "chorus", ["T.c", "V.c"]), sec(8, "Bridge", "bridge", ["T.b", "T.p"]),
            sec(9, "Break", "break", ["T.bk"], False), sec(10, "Chorus", "chorus", ["T.c", "V.c", "T.last", "T.v"]),
            sec(11, "Outro", "outro", [], False)]
    fake = {"m": {"global": ["T.g"], "sections": secs}, "vocal_song": True, "lyric_sung": None, "returns": "T.r"}
    w = lambda x: CC.where_phrase(x, fake)  # noqa: E731
    expect("P7c 位置：只在主歌 in the verses，只在副歌 in the choruses，人声类 on the hook",
           w("T.a") == " in the verses" and w("T.c") == " in the choruses" and w("V.c") == " on the hook", str((w("T.a"), w("T.c"), w("V.c"))))
    expect("P7c 位置：只在 Drop on the drop，只在 Bridge in the bridge，只一次 in the second verse / in the last chorus / before the last chorus",
           w("T.d") == " on the drop" and w("T.b") == " in the bridge" and w("T.once") == " in the second verse"
           and w("T.last") == " in the last chorus" and w("T.bk") == " before the last chorus",
           str((w("T.d"), w("T.b"), w("T.once"), w("T.last"), w("T.bk"))))
    expect("P7c 位置：预副歌、Drop、Bridge 都有时预副歌让位（on the drop and in the bridge），主歌加末遍副歌写两处",
           w("T.p") == " on the drop and in the bridge" and w("T.v") == " in the verses and last chorus", str((w("T.p"), w("T.v"))))
    expect("P7c 位置：global、签名声音、四分之三唱段都在的不加", w("T.g") == "" and w("T.r") == "" and w("V.x") == " in the first verse"
           and CC.where_phrase("T.most", {**fake, "m": {"global": [], "sections": [dict(s, own=s["own"] + (["T.most"] if s["vocal"] and s["index"] != 2 else []))
                                                                                      for s in secs]}}) == "", w("V.x"))
    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P7c 编译：真实原子库还没安装（跳过）")
        return
    base = tmp / "p7ccompile"
    base.mkdir()

    def lyrics(*names):
        return chr(10).join(f"[{n}]{chr(10)}가나다라 마바사아{chr(10)}" for n in names)

    def sentences(style):
        return [x.strip() for x in style.split(".") if x.strip()]

    def check_rules(proj):
        """check-input on the compiled card: ({rule: [issues]}, ERROR issues)."""
        card = Path(CC.compile_project(proj, force=True)["card_path"])
        atoms_checks.reset()
        jp = tmp / f"{proj.name}.json"
        with contextlib.redirect_stdout(io.StringIO()):
            _run_check(card, "--json", str(jp))
        issues = json.loads(jp.read_text(encoding="utf-8"))["issues"]
        by: dict = {}
        for i in issues:
            by.setdefault(i.get("rule"), []).append(i)
        return by, [i for i in issues if i.get("level") == "ERROR"]

    # ---- like p7-dessert-new2: club view, rap verses into a half-sung hook, kora signature, slap bass on the drop
    rd = {"tier": "B", "view": "kr-rap-jersey-club-dj-remix", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c25", "locks": [], "anchors": ["R.kit.jersey-bounce", "R.accent.snare-roll-build"],
          "atoms": ["R.kit.jersey-bounce", "V.part.tenor", "V.timbre.bright", "V.flow.rap-vocal", "V.flow.half-sung", "T.inst.kora",
                    "T.inst.808-glide", "T.artic.slap-bass", "R.accent.snare-roll-build", "E.dynamics.crescendo", "P.tone.sub-heavy",
                    "X.answer.stab-punctuation", "V.fx.pitch-shifted", "F.break.measured-silence"], "scores": {"novelty": 0.7}}
    md = {"tempo": 140, "key": "F", "mode": "minor", "language": "ko", "language_in_style": True, "title": "Dessert",
          "target_length": "3:20", "genre": "Korean trap and Jersey club", "returns": "T.inst.kora",
          "phrases": {"X.answer.stab-punctuation": "kora stabs punctuating each rap line"},
          "mood": "greedy and playful, dense rapped verses that open into a half-sung hook",
          "global": ["R.kit.jersey-bounce", "V.part.tenor", "V.timbre.bright", "P.tone.sub-heavy", "E.dynamics.crescendo"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.kora"], "energy": 3},
                       {"name": "Verse 1", "atoms": ["V.flow.rap-vocal", "T.inst.808-glide", "T.inst.kora"], "energy": 5},
                       {"name": "Pre-Chorus", "atoms": ["V.flow.rap-vocal", "R.accent.snare-roll-build", "T.artic.slap-bass"], "energy": 6},
                       {"name": "Break", "atoms": ["V.flow.rap-vocal", "F.break.measured-silence"], "energy": 1},
                       {"name": "Chorus", "atoms": ["V.flow.half-sung", "T.inst.808-glide", "X.answer.stab-punctuation"], "energy": 7},
                       {"name": "Verse 2", "atoms": ["V.flow.rap-vocal", "T.inst.808-glide", "T.inst.kora", "V.fx.pitch-shifted"], "energy": 6},
                       {"name": "Build", "atoms": ["V.flow.rap-vocal", "R.accent.snare-roll-build"], "energy": 7},
                       {"name": "Drop", "atoms": ["T.artic.slap-bass"], "energy": 8},
                       {"name": "Chorus", "atoms": ["V.flow.half-sung", "T.inst.808-glide", "X.answer.stab-punctuation"], "energy": 7},
                       {"name": "Bridge", "atoms": ["V.flow.rap-vocal", "T.artic.slap-bass", "T.inst.kora"], "energy": 4},
                       {"name": "Chorus", "atoms": ["V.flow.half-sung", "T.inst.808-glide", "X.answer.stab-punctuation", "T.inst.kora"],
                        "energy": 8},
                       {"name": "Outro", "atoms": ["T.inst.kora"], "energy": 3}]}
    ld = lyrics("Verse 1", "Pre-Chorus", "Break", "Chorus", "Verse 2", "Build", "Chorus", "Bridge", "Chorus")
    pd = _p4_project(base, "dessert", rd, md, ld)
    res = CC.compile_project(pd, dry=True)
    st, tags = res["style"], res["tags"]
    s = sentences(st)
    expect("P7c 人声句（A3）：<音色> <语言> <性别> <声部> vocal, <主歌唱法> in the verses that breaks into <副歌唱法> on the hook",
           s[0] == "Bright Korean male tenor vocal, rap in the verses that breaks into half-sung melodic rap on the hook", st[:140])
    expect("P7c 流派句（A2）：R 原子并进流派句（with <R1> and <R2>），停拍事件接在后面",
           s[1].startswith("Korean trap and Jersey club at 140 BPM with bouncing Jersey club kicks and long builds with a snare roll")
           and "the beat cutting out before each chorus" in s[1], s[1])
    expect("P7c 签名和应答（A4、B）：签名声音名词 + 动词 + 对象放在句首（主歌说唱时 answering the rap），矩阵 phrases 的应答照原样跟在后面",
           s[2].startswith("A kora riff answering the rap, kora stabs punctuating each rap line"), s[2] if len(s) > 2 else st)
    expect("P7c 位置（A1 反例）：slap bass 只在预副歌、Drop、Bridge，808 只在主歌和副歌，变调人声只在主歌二",
           "slap bass on the drop and in the bridge" in st and "sliding 808 bass in the verses and choruses" in st
           and "pitch-shifted vocals in the second verse" in st, st)
    expect("P7c 去重（A5、C）：E 维的 crescendo 不删，改成指向能量最高的一段，放进 mood 句；mood 里和人声句重复的半句删掉",
           any(x.startswith("Greedy and playful") and x.endswith("a crescendo into the last chorus") for x in s) and "half-sung hook" not in st
           and "long builds with a snare roll into each drop" in st and "Style 去重" not in res["card_text"], st)
    expect("P7c 混音句（A2）：舞曲类视图写 Club mix with …，不出现少于 4 个词的句子",
           "Club mix with a deep sub" in st and all(len(x.split()) >= 4 for x in s), str([x for x in s if len(x.split()) < 4]))
    expect("P7c 长度（A6）：不超过 1000，和手写版的 380–560 差不多", 330 <= len(st) <= 620, str(len(st)))
    expect("P7c 开头（B7）：Intro 把 global 的鼓型和签名写在一起（kora riff over Jersey club kicks）",
           tags[0] == "[Intro - kora riff over Jersey club kicks]", str(tags[:2]))
    expect("P7c 开头（B7 反例）：global 的鼓组不在中途写成 enters，往上走的预副歌不写 only",
           not any("Jersey club kicks enter" in t for t in tags) and not any(t.startswith("[Pre-Chorus") and "only" in t for t in tags),
           str(tags))
    brk = next((t for t in tags if t.startswith("[Break")), "")
    expect("P7c 停拍（B8）：原子自带的 beat stops 旁边不再点鼓（不写 Jersey club kicks and voice only）", brk == "[Break - beat stops]", brk)
    rules, errs = check_rules(_p4_project(base, "dessert-card", rd, md, ld))
    expect("P7c check-input：没有 ERROR，crescendo 写着所以不报 AM-06；global 的身份鼓型不报 AM-14",
           not errs and "AM-06" not in rules and "AM-14" not in rules, str((errs, rules.get("AM-06"), sorted(k for k in rules if k))))
    # C: an E wording with no direction to change ("builds to powerful release in the final third") is still said once
    rs2 = dict(rd, atoms=rd["atoms"] + ["E.contour.slow-burn"])
    ms2 = {**md, "global": md["global"] + ["E.contour.slow-burn"]}
    res = CC.compile_project(_p4_project(base, "dessert-slow", rs2, ms2, ld), dry=True)
    expect("P7c 去重（C）：改不了方向的 E 写法照原规则去重，指得了方向的 crescendo 留着，卡头写明",
           "powerful release" not in res["style"] and "a crescendo into the last chorus" in res["style"]
           and "E.contour.slow-burn" in res["card_text"].split("## Settings")[0] and "Style 去重" in res["card_text"], res["style"])
    rules, errs = check_rules(_p4_project(base, "dessert-slow-card", rs2, ms2, ld))
    expect("P7c check-input：去重的原子不报 AM-06 缺，只给信息", not errs and [i["level"] for i in rules.get("AM-06", [])] == ["INFO"],
           str((errs, rules.get("AM-06"))))
    # ---- like p7-bigarch-new2: no verse side, a sung hook atom, vocal chops as the signature, bass merged into its answer
    rb = {"tier": "B", "view": "dance-pop-house", "vocal": True, "vocal_gender": "female", "language": "ko", "candidate": "c17",
          "locks": [], "anchors": ["R.kit.four-on-the-floor", "P.dyn.sidechain-pump", "M.hook.repeated-note"],
          "atoms": ["R.kit.four-on-the-floor", "P.dyn.sidechain-pump", "M.hook.repeated-note", "T.synth.analog-synth-bass",
                    "X.relation.bass-kick-answer", "V.timbre.airy", "V.part.soprano", "T.proc.pitched-vocal-chops",
                    "R.accent.ghost-notes", "V.delivery.belting"], "scores": {"novelty": 0.68}}
    mb = {"tempo": 124, "key": "A", "mode": "major", "language": "ko", "language_in_style": True, "title": "Arch",
          "target_length": "3:15", "genre": "vocal house and dance-pop", "returns": "T.proc.pitched-vocal-chops",
          "global": ["R.kit.four-on-the-floor", "P.dyn.sidechain-pump", "M.hook.repeated-note", "T.synth.analog-synth-bass",
                     "X.relation.bass-kick-answer", "V.timbre.airy", "V.part.soprano"],
          "sections": [{"name": "Intro", "atoms": ["T.proc.pitched-vocal-chops"], "energy": 3},
                       {"name": "Verse 1", "atoms": ["R.accent.ghost-notes"], "energy": 4},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "T.proc.pitched-vocal-chops"], "energy": 7},
                       {"name": "Verse 2", "atoms": ["R.accent.ghost-notes"], "energy": 4},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "T.proc.pitched-vocal-chops"], "energy": 8},
                       {"name": "Break", "atoms": [], "energy": 2},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "T.proc.pitched-vocal-chops"], "energy": 8},
                       {"name": "Outro", "atoms": ["T.proc.pitched-vocal-chops"], "energy": 3}]}
    lb = lyrics("Verse 1", "Chorus", "Verse 2", "Chorus", "Chorus")
    res = CC.compile_project(_p4_project(base, "arch", rb, mb, lb), dry=True)
    st, tags = res["style"], res["tags"]
    s = sentences(st)
    expect("P7c 人声句（A3）：没有主歌那一边时写 with a belted chorus，hook 原子并进人声句",
           s[0] == "Airy Korean female soprano vocal with a belted chorus and a one-note chanted hook", s[0])
    expect("P7c 流派句（A2 反例 Ghost-note snare. 碎句）：with a four-on-the-floor kick and a ghost-note snare in the verses",
           s[1] == "Vocal house and dance-pop at 124 BPM with a four-on-the-floor kick and a ghost-note snare in the verses", s[1])
    expect("P7c 签名（A4）：签名本身是人声切片时写 answering every line；贝斯并进它的应答写法",
           s[2].startswith("Pitched vocal chops answering every line") and "warm synth bass notes answering between the kicks" in st, st)
    expect("P7c 混音句：Club mix with a pumping bass that ducks under every kick（不写 sidechain）",
           s[-1] == "Club mix with a pumping bass that ducks under every kick" and "sidechain" not in st.lower(), s[-1])
    expect("P7c 开头（B7）：[Intro - vocal chops over a four-on-the-floor kick]", tags[0] == "[Intro - vocal chops over a four-on-the-floor kick]",
           str(tags[:1]))
    brk = next((t for t in tags if t.startswith("[Break")), "")
    expect("P7c only（B7）：能量 8→2 的变薄段，画面里留着 global 的鼓组", "four-on-the-floor kick" in brk and brk.endswith("only]"), brk)
    res2 = CC.compile_project(_p4_project(base, "arch-cue", rb, dict(mb, sections=[dict(mb["sections"][0], cue="pitched vocal chops alone")]
                                                                   + mb["sections"][1:]), lb), dry=True)
    expect("P7c 开头（B7）：矩阵显式写了无鼓前奏的 cue 时照写不改", res2["tags"][0] == "[Intro - pitched vocal chops alone]", res2["tags"][0])
    res3 = CC.compile_project(_p4_project(base, "arch-style", rb, dict(mb, style="Hand-written house at 124 BPM with a pumping bass."), lb),
                              dry=True)
    expect("P7c 范围：矩阵写了整段 style 时原样用", res3["style"] == "Hand-written house at 124 BPM with a pumping bass.", res3["style"])
    # ---- like p7-original-new2: deadpan verses into a belted chorus, a bell signature, gear with a code name, the beat stops
    ro = {"tier": "B", "view": "mandarin-deadpan-minimal-trap", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c17", "locks": [], "anchors": ["T.inst.bell-melody", "V.phonation.speech-like", "F.break.measured-silence",
                                                       "R.tempo.drive-130-150"],
          "atoms": ["R.tempo.drive-130-150", "R.kit.trap-half-time", "T.gear.sp-1200", "P.space.vocal-forward", "V.part.baritone",
                    "V.timbre.husky", "E.contour.slow-burn", "T.inst.bell-melody", "V.phonation.speech-like", "V.delivery.deadpan",
                    "F.break.measured-silence", "V.delivery.belting", "T.artic.gospel-piano"], "scores": {"novelty": 0.69}}
    mo = {"tempo": 140, "key": "G", "mode": "minor", "language": "ko", "language_in_style": True, "title": "Original",
          "target_length": "2:45", "genre": "minimal Korean trap rap", "returns": "T.inst.bell-melody",
          "global": ["R.tempo.drive-130-150", "R.kit.trap-half-time", "T.gear.sp-1200", "P.space.vocal-forward", "V.part.baritone",
                     "V.timbre.husky", "E.contour.slow-burn"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like"], "energy": 2},
                       {"name": "Verse 1", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like", "V.delivery.deadpan"], "energy": 3},
                       {"name": "Break", "atoms": ["F.break.measured-silence", "V.phonation.speech-like"], "energy": 1},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "T.artic.gospel-piano"], "energy": 5},
                       {"name": "Verse 2", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like", "V.delivery.deadpan"], "energy": 3},
                       {"name": "Break", "atoms": ["F.break.measured-silence", "V.phonation.speech-like"], "energy": 1},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "T.artic.gospel-piano", "T.inst.bell-melody"], "energy": 7},
                       {"name": "Outro", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like"], "energy": 2}]}
    lo = lyrics("Intro", "Verse 1", "Break", "Chorus", "Verse 2", "Break", "Chorus")
    po = _p4_project(base, "orig", ro, mo, lo)
    res = CC.compile_project(po, dry=True)
    st, tags = res["style"], res["tags"]
    s = sentences(st)
    expect("P7c 人声句（A3）：主歌两个唱法原子并成一边，in the verses that breaks into a belted chorus",
           s[0] == "Husky Korean male baritone vocal, deadpan and speech-like delivery in the verses that breaks into a belted chorus", s[0])
    expect("P7c 流派句：Minimal Korean trap rap at 140 BPM with a half-time 808 trap beat, the beat cutting out before each chorus",
           s[1] == "Minimal Korean trap rap at 140 BPM with a half-time 808 trap beat, the beat cutting out before each chorus", s[1])
    expect("P7c 签名（A4 反例 Bell melody. 碎句；B：主歌念白时 answering the rap）：A lone plucked bell melody answering the rap 放在句首",
           s[2].startswith("A lone plucked bell melody answering the rap") and "gospel piano in the choruses" in s[2], s[2])
    expect("P7c 混音句（A）：后备写法里点名这首没有的乐队的那一截跳过（Vocal-forward mix, close-miked and dry）",
           s[-1] == "Vocal-forward mix, close-miked and dry" and "band" not in st, s[-1])
    expect("P7c 碎句（A2 反例 SP-1200, … 和 Vocal-forward mix.）：设备代号带上原子的另一写法，混音句以 vocal-forward mix 开头且成句",
           "a dusty sampler tone from an SP-1200" in st and s[-1].startswith("Vocal-forward mix") and len(s[-1].split()) >= 4
           and all(len(x.split()) >= 4 for x in s), str(s))
    expect("P7c 停拍（B8 反例 half-time 808 trap and voice only, beat stops）：两段 Break 都只写 beat stops",
           [t for t in tags if t.startswith("[Break")] == ["[Break - beat stops]", "[Break - beat stops]"], str(tags))
    expect("P7c 开头（B7）：Intro 的签名和 global 鼓组写在一起", tags[0].startswith("[Intro - bell melody over half-time 808 trap"), tags[0])
    rules, errs = check_rules(_p4_project(base, "orig-card", ro, mo, lo))
    a14 = (rules.get("AM-14") or [{}])[0]
    expect("P7c AM-14（B9）：视图身份的鼓型（finger snaps）Intro、Verse 1 都没有，报 WARN", a14.get("level") == "WARN"
           and "开头五秒定曲风" in a14.get("message", "") and not errs, str((sorted(k for k in rules if k), errs)))
    mo2 = dict(mo, sections=[dict(mo["sections"][0], cue="bell melody alone")] + mo["sections"][1:])
    rules2, _ = check_rules(_p4_project(base, "orig-cue", ro, mo2, lo))
    expect("P7c AM-14：Intro 写了无鼓的 cue 时降成 INFO", [i["level"] for i in rules2.get("AM-14", [])] == ["INFO"],
           str(rules2.get("AM-14")))
    ro3 = dict(ro, atoms=ro["atoms"] + ["R.perc.finger-snaps"])
    mo3 = dict(mo, **{"global": mo["global"] + ["R.perc.finger-snaps"]})
    rules3, _ = check_rules(_p4_project(base, "orig-snaps", ro3, mo3, lo))
    expect("P7c AM-14：身份的鼓型是 global（第一小节就在）时不报", "AM-14" not in rules3, str(sorted(rules3)))
    # ---- A: the mix sentence's fallback wording names nothing the song lacks; a song that has a band keeps it
    ro4 = dict(ro, atoms=ro["atoms"] + ["X.relation.stop-time"])
    mo4 = dict(mo, **{"global": mo["global"] + ["X.relation.stop-time"]})
    st4 = CC.compile_project(_p4_project(base, "orig-band", ro4, mo4, lo), dry=True)["style"]
    expect("P7c 混音句（A）：这首有乐队类的原子（stop-time band hits）时，后备写法里的 band 照用",
           sentences(st4)[-1] == "Vocal-forward mix, lead vocal in front of the band, close-miked and dry", sentences(st4)[-1])
    ro5 = dict(ro, atoms=[x for x in ro["atoms"] if x != "P.space.vocal-forward"] + ["P.tone.mid-forward"],
               anchors=ro["anchors"] + ["P.tone.mid-forward"])      # a weak atom reaches the Style as an anchor
    mo5 = dict(mo, **{"global": [x for x in mo["global"] if x != "P.space.vocal-forward"] + ["P.tone.mid-forward"]})
    st5 = CC.compile_project(_p4_project(base, "orig-mid", ro5, mo5, lo), dry=True)["style"]
    expect("P7c 混音句（A）：没有能补的写法时按视图句头写（非舞曲视图：Mix with a mid-forward broadcast sound）",
           sentences(st5)[-1] == "Mix with a mid-forward broadcast sound", sentences(st5)[-1])
    # ---- B: a sung song keeps "answering the vocal"; an X.answer wording without a verb gets the same object
    rv = {"tier": "B", "view": None, "vocal": True, "vocal_gender": "female", "language": "ko", "candidate": "c9", "locks": [],
          "anchors": [], "atoms": ["V.timbre.warm", "V.part.alto", "T.inst.bell-melody", "T.inst.rhodes"], "scores": {"novelty": 0.6}}
    mv = {"tempo": 90, "language": "ko", "language_in_style": True, "title": "Sung", "target_length": "3:00", "genre": "dream pop",
          "returns": "T.inst.bell-melody", "global": ["V.timbre.warm", "V.part.alto", "T.inst.rhodes"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.bell-melody"], "energy": 2},
                       {"name": "Verse 1", "atoms": ["T.inst.bell-melody"], "energy": 3},
                       {"name": "Chorus", "atoms": [], "energy": 5}]}
    stv = CC.compile_project(_p4_project(base, "sung", rv, mv, lyrics("Verse 1", "Chorus")), dry=True)["style"]
    expect("P7c 签名（B）：纯唱的歌照旧写 answering the vocal", "A lone plucked bell melody answering the vocal" in stv, stv)
    fx = {"m": {"global": ["V.flow.rap-vocal"], "sections": []}, "returns": None, "vocal_song": True, "atoms": {}}
    xa = {"aid": "X.answer.fake", "raw": "a muted horn stab", "phrase": "a muted horn stab", "explicit": False, "n": 0,
          "score": 0.0, "placed": False}
    expect("P7c 应答（B）：X.answer 补动词时跟着主歌唱法走（answering the rap / the vocal）",
           CC._texture_sentences([xa], fx, lambda i: i["phrase"], "") == ["a muted horn stab answering the rap"]
           and CC.answer_object({**fx, "m": {"global": ["V.timbre.warm"], "sections": []}}) == "the vocal",
           str(CC._texture_sentences([xa], fx, lambda i: i["phrase"], "")))
    # ---- C: a short mood sentence never joins the mix sentence: this song's other E wording first, else the sentence before
    mb6 = dict(mb, mood="euphoric")
    st6 = CC.compile_project(_p4_project(base, "arch-mood", rb, mb6, lb), dry=True)["style"]
    s6 = sentences(st6)
    expect("P7c mood 句（C）：短于 4 个词、没有 E 原子时并进前一句（乐器句）的末尾，不并进混音句",
           s6[-1] == "Club mix with a pumping bass that ducks under every kick" and s6[-2].endswith(", euphoric"), str(s6[-2:]))
    rb7 = dict(rb, atoms=rb["atoms"] + ["E.contour.inverted"])
    mb7 = {**mb6, "global": mb6["global"] + ["E.contour.inverted"]}
    st7 = CC.compile_project(_p4_project(base, "arch-mood-e", rb7, mb7, lb), dry=True)["style"]
    expect("P7c mood 句（C）：短于 4 个词时先接上本首 E 维原子的写法，自成一句",
           "Euphoric, dense busy verses that settle into a slow, open half-time chorus." in st7
           and sentences(st7)[-1] == "Club mix with a pumping bass that ducks under every kick", st7)


def _p7d(tmp: Path) -> None:
    """P7d (2026-11-23): an atom's own example tag ("[Verse - voice and one guitar]") is checked like the Style's wordings:
    an item that names an instrument or an ensemble the song lacks takes the atom's other wording, or stays out."""
    import compile_card as CC  # noqa: PLC0415

    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P7d 编译：真实原子库还没安装（跳过）")
        return
    base = tmp / "p7d-projects"
    base.mkdir(parents=True, exist_ok=True)

    def lyrics(*names):
        return chr(10).join(f"[{n}]{chr(10)}가나다라 마바사아{chr(10)}" for n in names)

    # ---- like p7-original-new3 without its Verse 1 cue: X.density.two-layer brings "voice and one guitar", no guitar here
    ro = {"tier": "B", "view": "mandarin-deadpan-minimal-trap", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c17", "locks": [], "anchors": ["T.inst.bell-melody", "V.phonation.speech-like"],
          "atoms": ["R.kit.trap-half-time", "V.part.baritone", "V.timbre.husky", "T.inst.bell-melody", "V.phonation.speech-like",
                    "V.delivery.deadpan", "X.density.two-layer", "V.delivery.belting", "T.artic.gospel-piano"], "scores": {"novelty": 0.7}}
    mo = {"tempo": 140, "language": "ko", "title": "Original", "target_length": "2:45", "genre": "minimal Korean trap rap",
          "returns": "T.inst.bell-melody", "phrases": {"X.density.two-layer": "just two layers in the verses"},
          "global": ["R.kit.trap-half-time", "V.part.baritone", "V.timbre.husky"],
          "sections": [{"name": "Intro", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like"], "energy": 2},
                       {"name": "Verse 1", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like", "V.delivery.deadpan",
                                                     "X.density.two-layer"], "energy": 3},
                       {"name": "Chorus", "atoms": ["V.delivery.belting", "T.artic.gospel-piano"], "energy": 5},
                       {"name": "Verse 2", "atoms": ["T.inst.bell-melody", "V.phonation.speech-like", "V.delivery.deadpan",
                                                     "X.density.two-layer"], "energy": 3}]}
    lo = lyrics("Verse 1", "Chorus", "Verse 2")
    res = CC.compile_project(_p4_project(base, "orig", ro, mo, lo), dry=True)
    v1 = next((t for t in res["tags"] if t.startswith("[Verse 1")), "")
    expect("P7d 实例：举例标签点名了这首没有的吉他，换成这个原子的另一种写法（[Verse 1 - deadpan vocal, just two layers]）",
           v1 == "[Verse 1 - deadpan vocal, just two layers]" and not any("guitar" in t for t in res["tags"])
           and any("guitar" in n and "另一种写法" in n for n in res["notes"]), str((v1, res["notes"][-3:])))
    ro2 = dict(ro, atoms=ro["atoms"] + ["T.inst.nylon-guitar"])
    mo2 = {**mo, "global": mo["global"] + ["T.inst.nylon-guitar"]}
    v1b = next((t for t in CC.compile_project(_p4_project(base, "orig-guitar", ro2, mo2, lo), dry=True)["tags"]
                if t.startswith("[Verse 1")), "")
    expect("P7d 反例：这首有吉他时举例标签照用（voice and one guitar）", "voice and one guitar" in v1b, v1b)
    # ---- a foreign tag item with no other wording stays out; kit pieces and a bass family word are not foreign
    rh = {"tier": "B", "view": "kr-rap-jersey-club-dj-remix", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c3", "locks": [], "anchors": ["R.kit.jersey-bounce"],
          "atoms": ["R.kit.jersey-bounce", "V.flow.rap-vocal", "T.inst.808-glide", "T.inst.kora", "X.entry.mid-song-entry",
                    "R.accent.snare-roll-build", "F.open.hook-first"], "scores": {"novelty": 0.7}}
    mh = {"tempo": 140, "language": "ko", "title": "Hooks", "target_length": "3:00", "genre": "Korean trap and Jersey club",
          "global": ["R.kit.jersey-bounce", "V.flow.rap-vocal", "T.inst.808-glide"],
          "sections": [{"name": "Verse 1", "atoms": ["T.inst.kora"], "energy": 4},
                       {"name": "Pre-Chorus", "atoms": ["T.inst.kora", "X.entry.mid-song-entry"], "energy": 5},
                       {"name": "Build", "atoms": ["R.accent.snare-roll-build"], "energy": 6},
                       {"name": "Chorus", "atoms": ["T.inst.kora", "F.open.hook-first"], "energy": 7}]}
    res = CC.compile_project(_p4_project(base, "hooks", rh, mh, lyrics("Verse 1", "Pre-Chorus", "Build", "Chorus")), dry=True)
    tg = {t.split(" - ")[0].strip("["): t for t in res["tags"]}
    # P7f (review low 2): the 808 is global, so it never "enters"; the kit is global too, and the snare roll (no entry) stays
    expect("P7d/P7f：808 是 global 时举例标签的 bass enters 不用（贝斯一直在），报告写明；有鼓组时 snare roll 照用",
           "bass enters" not in tg.get("Pre-Chorus", "") and "snare roll" in tg.get("Build", "")
           and any("bass" in n and "上一段就在" in n for n in res["notes"]), str((res["tags"], res["notes"][-3:])))
    mh2 = {**mh, "global": ["R.kit.jersey-bounce", "V.flow.rap-vocal"],
           "sections": [dict(mh["sections"][0]), dict(mh["sections"][1]),
                        {"name": "Build", "atoms": ["R.accent.snare-roll-build", "T.inst.808-glide"], "energy": 6},
                        {"name": "Chorus", "atoms": ["T.inst.kora", "F.open.hook-first", "T.inst.808-glide"], "energy": 7}]}
    res2 = CC.compile_project(_p4_project(base, "hooks-late-808", rh, mh2, lyrics("Verse 1", "Pre-Chorus", "Build", "Chorus")), dry=True)
    tg2 = {t.split(" - ")[0].strip("["): t for t in res2["tags"]}
    expect("P7d 反例：808 上一段不在、也不是 global 时 bass enters 照用（家族词：808、synth、upright 都算 bass）",
           "bass enters" in tg2.get("Pre-Chorus", ""), str(res2["tags"]))
    expect("P7d：点名了这首没有的乐器、又没有别的写法的一项不进提示（F.open.hook-first 的 voice and piano），报告写明",
           "piano" not in tg.get("Chorus", "") and any("piano" in n and "不进提示" in n for n in res["notes"]),
           str((tg.get("Chorus"), res["notes"][-3:])))


def _p7e(tmp: Path) -> None:
    """P7e (2026-11-23): the atom layer on by default. Runs on temporary switches files, never the real one: the old-project
    rule, the callers without a project, create_project and its CLI under both global settings, and sp.py switches."""
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415
    import json  # noqa: PLC0415

    import atoms_audit  # noqa: PLC0415
    import atoms_checks  # noqa: PLC0415
    import atoms_evidence  # noqa: PLC0415
    import char_budget  # noqa: PLC0415
    import creative_switches as CS  # noqa: PLC0415
    import lyric_lint  # noqa: PLC0415
    import new_project  # noqa: PLC0415

    real = CS.SWITCHES
    base = tmp / "p7e"
    base.mkdir(parents=True, exist_ok=True)
    sw_on, sw_off = base / "switches-on.yaml", base / "switches-off.yaml"
    sw_on.write_text("divergence: on\ntiers: on\natoms: on\n", encoding="utf-8")
    sw_off.write_text("divergence: on\ntiers: on\natoms: off\n", encoding="utf-8")

    def proj(name, creative=None, matrix=False):
        p = base / name
        (p / "02_brief").mkdir(parents=True)
        pj = {"name": name, **({"creative": {"atoms": creative}} if creative is not None else {})}
        (p / "project.json").write_text(json.dumps(pj), encoding="utf-8")
        if matrix:
            (p / "02_brief" / "atoms-matrix.yaml").write_text("tempo: 90" + chr(10) + "sections: []" + chr(10), encoding="utf-8")
        return p

    songs = {"old": proj("old"), "off": proj("off", "off"), "on": proj("on", "on"), "matrix": proj("matrix", matrix=True),
             "off+matrix": proj("off-matrix", "off", matrix=True)}

    def no_project():
        return (CS.enabled("atoms"), CS.load()["atoms"], atoms_checks.active(None), atoms_audit.active(None),
                char_budget._atoms_on(None), atoms_evidence.atoms_on(None), lyric_lint._atom_view(None),
                lyric_lint._atom_transform([], "", None))

    try:
        CS.SWITCHES = sw_on
        got = {k: CS.enabled("atoms", p) for k, p in songs.items()}
        expect("P7e 老项目规则（全局 on）：没写 key 也没有矩阵是 off；写了 off 是 off（有矩阵也是）；写了 on 是 on；没写 key 但有矩阵是 on",
               got == {"old": False, "off": False, "on": True, "matrix": True, "off+matrix": False}, str(got))
        none_on = no_project()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            CS.main([])
        CS.SWITCHES = sw_off
        out_off = io.StringIO()
        with contextlib.redirect_stdout(out_off):
            CS.main([])
        # P7f (review low 9): the atoms line itself, under both files (it once only had to contain the sentence)
        line_on = next((x for x in out.getvalue().splitlines() if x.split()[:1] == ["atoms"]), "")
        line_off = next((x for x in out_off.getvalue().splitlines() if x.split()[:1] == ["atoms"]), "")
        expect("P7e sp.py switches：不带项目时 atoms 那一行写文件里的值（on 的文件写 on、off 的写 off），都说明只对原子流程的歌生效",
               line_on.split()[1:2] == ["on"] and line_off.split()[1:2] == ["off"]
               and "只对原子流程的歌生效" in line_on and "只对原子流程的歌生效" in line_off, f"{line_on} / {line_off}")
        got2 = {k: CS.enabled("atoms", p) for k, p in songs.items()}
        expect("P7e 全局 off 时和改之前一样：只有写了 on 的歌是 on（有矩阵、没写 key 的也是 off）",
               got2 == {"old": False, "off": False, "on": True, "matrix": False, "off+matrix": False}, str(got2))
        none_off = no_project()
        expect("P7e 不带项目的调用方（enabled、load、check-input、audit、evidence、lint）全局 on、off 都按 off，和改之前一样",
               none_on == none_off == (False, False, False, False, False, False, None, None), str((none_on, none_off)))
        made = {}
        for label, sw in (("on", sw_on), ("off", sw_off)):
            CS.SWITCHES = sw
            plain = new_project.create_project(f"p7e plain {label}", "pop-mandopop", "B", base)
            with_atoms = new_project.create_project(f"p7e atoms {label}", "pop-mandopop", "B", base, atoms=True)
            with contextlib.redirect_stdout(io.StringIO()):
                new_project.main([f"p7e cli {label}", "--genre", "pop-mandopop", "--base", str(base)])
                new_project.main([f"p7e cli atoms {label}", "--genre", "pop-mandopop", "--base", str(base), "--atoms"])
            for kind, d in (("plain", plain), ("atoms", with_atoms), ("cli", base / new_project.slugify(f"p7e cli {label}")),
                            ("cli --atoms", base / new_project.slugify(f"p7e cli atoms {label}"))):
                pj = json.loads((d / "project.json").read_text(encoding="utf-8"))
                files = [(d / "02_brief" / n).exists() for n in ("brief-atoms.md", "compose-spec.yaml", "atoms-matrix.yaml")]
                made[f"{label}/{kind}"] = ("files" if all(files) else "none" if not any(files) else "some", pj.get("creative"))
        plain_ok = all(made[f"{x}/{k}"] == ("none", None) for x in ("on", "off") for k in ("plain", "cli"))
        atoms_ok = all(made[f"{x}/{k}"] == ("files", {"atoms": "on"}) for x in ("on", "off") for k in ("atoms", "cli --atoms"))
        expect("P7e create_project 和 sp.py new：不带 --atoms 时全局 on、off 都不建原子文件、不写 creative（别的 skill 照旧）",
               plain_ok, str(made))
        expect("P7e create_project 和 sp.py new：带 --atoms 时全局 on、off 都建好三份原子文件、写 creative.atoms on", atoms_ok, str(made))
        CS.SWITCHES = sw_on
        expect("P7e 带 --atoms 开的项目按 on 算，不带的按 off 算（全局 on）",
               CS.enabled("atoms", base / new_project.slugify("p7e atoms on"))
               and not CS.enabled("atoms", base / new_project.slugify("p7e plain on")))
    finally:
        CS.SWITCHES = real


def _p7f(tmp: Path) -> None:
    """P7f (2026-11-23): the fixes of an independent review: M1 a drum absence in some
    sections only, M2 a key Suno never got, M3 an arc side of bare adjectives, M5 duets, and low 1, 2, 4, 5, 6, 11."""
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415
    import json  # noqa: PLC0415

    import atoms_audit as AA  # noqa: PLC0415
    import atoms_checks  # noqa: PLC0415
    import compile_card as CC  # noqa: PLC0415
    import form_audit  # noqa: PLC0415

    # ---- rules that need no library
    secs = [{"name": "Verse 1", "kind": "verse", "active": ["R.kit.x", "R.perc.drumless"]},
            {"name": "Bridge", "kind": "bridge", "active": ["R.kit.x"]}]
    m1 = {"used": ["R.kit.x", "R.perc.drumless"], "global": [], "sections": secs}
    every = dict(m1, sections=[dict(s, active=list(dict.fromkeys(s["active"] + ["R.perc.drumless"]))) for s in secs])
    expect("P7f 缺鼓（中1）：只在部分段落的缺鼓原子不算整首不用鼓；global 或每段都有才算",
           CC.song_absences(m1) == set() and CC.song_absences(dict(m1, **{"global": ["R.perc.drumless"]})) == {"R.perc.drumless"}
           and CC.song_absences(every) == {"R.perc.drumless"}, str(CC.song_absences(m1)))
    expect("P7f 缺鼓（中1）：缺鼓原子不是一层声音（不会写成 drumless enters / out）",
           not CC._groove_layer("R.perc.drumless") and not CC._groove_layer("R.perc.beatless") and CC._groove_layer("R.perc.shaker-sixteenths"))
    arc = lambda *pairs: CC._arc_text([{"aid": a, "raw": r, "n": n} for n, (a, r) in enumerate(pairs)])  # noqa: E731
    expect("P7f 人声弧线（中3）：剥掉 vocal 只剩形容词时保留名词（whispered vocals、hushed vocals、deadpan vocals），rap 照旧",
           arc(("V.phonation.whispered", "whispered vocals")) == "whispered vocals"
           and arc(("V.projection.soft-sung", "hushed vocals")) == "hushed vocals"
           and arc(("V.delivery.deadpan", "deadpan vocal")) == "deadpan vocals"
           and arc(("V.flow.rap-vocal", "rap vocal")) == "rap"
           and arc(("V.delivery.deadpan", "deadpan vocal"), ("V.phonation.speech-like", "speech-like delivery")) == "deadpan and speech-like delivery",
           str([arc(("V.phonation.whispered", "whispered vocals")), arc(("V.flow.rap-vocal", "rap vocal"))]))
    expect("P7f 措辞（低 11）：tone 带冠词（a low droning throat-sung tone）；贝斯签名写低音线，旋律乐器不变",
           CC._a("low droning throat-sung tone") == "a low droning throat-sung tone"
           and CC._bass_line("T.artic.slap-bass", {}, "slap bass") == "slap bass line"
           and CC._bass_line("T.inst.808-glide", {}, "sliding 808 bass") == "sliding 808 bass line"
           and CC._bass_line("T.inst.kora", {}, "kora riff") == "kora riff" and CC._bass_line("R.kit.trap-half-time", {}, "808 trap beat") == "808 trap beat",
           CC._bass_line("T.artic.slap-bass", {}, "slap bass"))
    ao = lambda verse: CC.answer_object({"m": {"global": [], "sections": [{"kind": "verse", "own": verse}]}})  # noqa: E731
    expect("P7f 应答对象（低 4）：只有冷面唱是 the vocal；说唱、念白、speech-like 是 the rap",
           ao(["V.delivery.deadpan"]) == "the vocal" and ao(["V.delivery.deadpan", "V.phonation.speech-like"]) == "the rap"
           and ao(["V.flow.talk-rap"]) == "the rap" and ao(["V.delivery.spoken-word"]) == "the rap", ao(["V.delivery.deadpan"]))
    if not (atoms.DEFAULT_ROOT / "schema.yaml").exists():
        skip("P7f 编译和审计：真实原子库还没安装（跳过）")
        return
    base = tmp / "p7f-projects"
    base.mkdir(parents=True, exist_ok=True)

    def lyrics(*names):
        return chr(10).join(f"[{n}]{chr(10)}가나다라 마바사아{chr(10)}" for n in names)

    def sentences(style):
        return [x.strip() for x in style.split(".") if x.strip()]

    def check_rules(proj):
        card = Path(CC.compile_project(proj, force=True)["card_path"])
        atoms_checks.reset()
        jp = tmp / f"{proj.name}.json"
        with contextlib.redirect_stdout(io.StringIO()):
            _run_check(card, "--json", str(jp))
        by: dict = {}
        for i in json.loads(jp.read_text(encoding="utf-8"))["issues"]:
            by.setdefault(i.get("rule"), []).append(i)
        return by

    # ---- M1: a club song whose Bridge alone has no drums (like p7-dessert-new3)
    rd = {"tier": "B", "view": "kr-rap-jersey-club-dj-remix", "vocal": True, "vocal_gender": "male", "language": "ko",
          "candidate": "c25", "locks": [], "anchors": ["R.kit.jersey-bounce", "R.accent.snare-roll-build"],
          "atoms": ["R.kit.jersey-bounce", "V.part.tenor", "V.timbre.bright", "V.flow.rap-vocal", "V.flow.half-sung", "T.inst.kora",
                    "T.inst.808-glide", "T.artic.slap-bass", "R.accent.snare-roll-build", "E.dynamics.crescendo", "P.tone.sub-heavy",
                    "R.perc.drumless", "T.inst.muted-trumpet"], "scores": {"novelty": 0.7}}
    names = ["Intro", "Verse 1", "Pre-Chorus", "Chorus", "Verse 2", "Build", "Drop", "Chorus", "Bridge", "Chorus", "Outro"]
    own = [["T.inst.kora"], ["V.flow.rap-vocal", "T.inst.808-glide", "T.inst.kora"],
           ["V.flow.rap-vocal", "R.accent.snare-roll-build", "T.artic.slap-bass"], ["V.flow.half-sung", "T.inst.808-glide"],
           ["V.flow.rap-vocal", "T.inst.808-glide", "T.inst.kora"], ["V.flow.rap-vocal", "R.accent.snare-roll-build"], ["T.artic.slap-bass"],
           ["V.flow.half-sung", "T.inst.808-glide"],
           ["V.flow.rap-vocal", "T.artic.slap-bass", "T.inst.kora", "T.inst.muted-trumpet", "R.perc.drumless"],
           ["V.flow.half-sung", "T.inst.808-glide", "T.inst.kora"], ["T.inst.kora"]]
    energy = [3, 5, 6, 7, 6, 7, 8, 7, 4, 8, 3]
    md = {"tempo": 140, "key": "F", "mode": "minor", "language": "ko", "title": "Dessert", "target_length": "3:20",
          "genre": "Korean trap and Jersey club", "returns": "T.inst.kora", "mood": "greedy and playful",
          "global": ["R.kit.jersey-bounce", "V.part.tenor", "V.timbre.bright", "P.tone.sub-heavy", "E.dynamics.crescendo"],
          "sections": [{"name": n, "atoms": a, "energy": e} for n, a, e in zip(names, own, energy)]}
    ld = lyrics(*[n for n in names if n not in ("Intro", "Drop", "Outro")])
    pd = _p4_project(base, "bridge-drumless", rd, md, ld)
    res = CC.compile_project(pd, dry=True)
    st, tags = res["style"], res["tags"]
    tg = dict(zip([f"{n}#{names[:k].count(n)}" for k, n in enumerate(names)], tags))
    expect("P7f 缺鼓（中1）：只有 Bridge 无鼓的舞曲，鼓组和 snare roll 照样写进 Style，流派句末尾写 drumless in the bridge",
           "bouncing Jersey club kicks" in st and "snare roll" in st and ", drumless in the bridge." in st and "with drumless" not in st, st)
    expect("P7f 缺鼓（中1）：Intro 照样带 global 鼓型；Bridge 写 drums out，下一段写 drums back，不写 drumless enters / out",
           tags[0] == "[Intro - kora riff over Jersey club kicks]" and "drums out" in tg["Bridge#0"] and "drums back" in tg["Chorus#2"]
           and not any("drumless" in t for t in tags), str(tags))
    expect("P7f 缺鼓（中1）：Exclude 不排 drums（Exclude 管整首），报告写明只在部分段落",
           "drums" not in [w.lower() for w in res["exclude"]] and any("只在部分段落" in w for w in res["exclude_why"]), str(res["exclude"]))
    rules = check_rules(_p4_project(base, "bridge-drumless-card", rd, md, ld))
    expect("P7f 缺鼓（中1）：check-input 不再报鼓型没写进 Style（AM-06），也没有 ERROR",
           "AM-06" not in rules and not any(i.get("level") == "ERROR" for v in rules.values() for i in v), str(sorted(k for k in rules if k)))
    af12 = [i["message"] for i in rules.get("AF12", []) if i.get("level") == "INFO"]
    expect("P7f 调（中2）：AF12 的 INFO 补“这个调不会传给 Suno”（key_in_style 关、没有 MIDI）",
           any("这个调不会传给 Suno" in x for x in af12), str(af12))
    whole = {**md, "global": md["global"] + ["R.perc.drumless"],
             "sections": [dict(s, atoms=[x for x in s["atoms"] if x != "R.perc.drumless"]) for s in md["sections"]]}
    rw = CC.compile_project(_p4_project(base, "song-drumless", rd, whole, ld), dry=True)
    expect("P7f 缺鼓（中1 反例）：整首无鼓（global）照旧：Exclude 排 drums，Intro 不加鼓型，Style 不写鼓组",
           "drums" in [w.lower() for w in rw["exclude"]] and "over Jersey club kicks" not in rw["tags"][0]
           and "Jersey club kicks" not in rw["style"], str((rw["exclude"], rw["tags"][0])))

    # ---- M1 audit and M2 key: the drum stem is checked in the Bridge only; the key Suno never got is information only
    def audit_for(bridge_drums: bool) -> dict:
        items = [{"name": n, "lufs": -20.0 + e, "stems": {"drums": {"rms_db": -20.0, "active": n != "Bridge" or bridge_drums},
                                                         "lead_vocals": {"rms_db": -20.0, "active": True}}}
                 for n, e in zip(names, energy)]
        return {"tempo": {"bpm_est": 140.0, "bpm_refined": 140.0, "bpm_match": "exact"}, "key": {"global": {"key": "G minor"}},
                "sections": {"items": items}, "ai_default_flags": [{"id": f, "flagged": False, "basis": "x"} for f in ("A1", "A2", "A4")],
                "compliance": {"bpm_ok": True, "bpm_match": "exact", "key_ok": False, "key_relation": "other", "energy_drop_ok": None,
                               "exit_cues_ok": None}, "flags": []}

    pa = _p4_project(base, "bridge-drumless-audit", rd, md, ld)
    CC.compile_project(pa, force=True)
    au = audit_for(False)
    blk = AA.atom_checks(au, pa)
    dl = next((i for i in blk["items"] if i["atom"] == "R.perc.drumless"), {}) if blk else {}
    blk2 = AA.atom_checks(audit_for(True), pa)
    dl2 = next((i for i in blk2["items"] if i["atom"] == "R.perc.drumless"), {}) if blk2 else {}
    expect("P7f 缺鼓审计（中1）：只看原子所在的段：别的段有鼓、Bridge 没有 → 兑现；Bridge 有鼓 → 没兑现",
           dl.get("result") is True and "Bridge" in str(dl.get("basis")) and dl2.get("result") is False, str((dl, dl2)))
    key = next((i for i in (blk or {}).get("items", []) if i["atom"] == "key"), {})
    form_audit.apply_atoms(au, blk)
    comp = au["compliance"]
    counted = [v for v in (comp.get("bpm_ok"), comp.get("energy_contour_ok"), comp.get("exit_cues_ok"),
                           *(comp.get("atom_items") or {}).values()) if v is not None]
    expect("P7f 调（中2）：key_in_style 关、没有 MIDI、Style 里没有调式词：调照样核对，只作信息，key_ok 记 None，不进照做率",
           key.get("check") == AA.CHECK["key_info"] and key.get("result") is False and blk["declared"].get("key_sent") is False
           and comp.get("key_ok") is None and AA.CHECK["key_info"] not in (comp.get("atom_items") or {})
           and comp.get("evaluated") == len(counted) and "没传给 Suno" in str(comp.get("note")), str((key, comp)))
    sent_key = AA.key_sent(None, {"key_in_style": True})[0]
    sent_midi = AA.key_sent(None, {"midi": True})[0]
    modecard = base / "mode-card"
    (modecard / "03_suno_inputs").mkdir(parents=True)
    (modecard / "03_suno_inputs" / "suno-input.md").write_text("## Style" + chr(10) + "Dark minor key ballad at 80 BPM." + chr(10),
                                                                encoding="utf-8")
    sent_mode = AA.key_sent(modecard, {})[0]
    (modecard / "03_suno_inputs" / "suno-input.md").write_text("## Style" + chr(10) + "A slow ballad in a minor key, in F minor." + chr(10),
                                                                encoding="utf-8")
    sent_tonic = AA.key_sent(modecard, {})[0]
    expect("P7f 调（中2 反例）：key_in_style 或 midi 开、Style 写了 in F minor 是 key；Style 只写 minor key 是 mode（只比大小调）",
           (sent_key, sent_midi, sent_mode, sent_tonic) == ("key", "key", "mode", "key"), str((sent_key, sent_midi, sent_mode, sent_tonic)))

    # ---- M3: the arc with adjective wordings, both sides; low 4 deadpan answers the vocal; low 5 no places on the head
    sw = lambda x: "V.phonation.whispered" if x == "V.flow.half-sung" else x  # noqa: E731
    rw2 = dict(rd, atoms=[sw(x) for x in rd["atoms"]])
    mw = {**md, "sections": [dict(s, atoms=[sw(x) for x in s["atoms"]]) for s in md["sections"]]}
    s0 = sentences(CC.compile_project(_p4_project(base, "arc-whisper", rw2, mw, ld), dry=True)["style"])[0]
    expect("P7f 人声弧线（中3）：副歌一边是形容词写法（whispered vocals）时保留名词：breaks into whispered vocals on the hook",
           s0 == "Bright Korean male tenor vocal, rap in the verses that breaks into whispered vocals on the hook", s0)
    dp = lambda x: "V.delivery.deadpan" if x == "V.flow.rap-vocal" else x  # noqa: E731
    rdp = dict(rd, atoms=[dp(x) for x in rd["atoms"]])
    mdp = {**md, "sections": [dict(s, atoms=[dp(x) for x in s["atoms"]]) for s in md["sections"]]}
    sdp = sentences(CC.compile_project(_p4_project(base, "arc-deadpan", rdp, mdp, ld), dry=True)["style"])
    expect("P7f 人声弧线（中3）：主歌一边是形容词写法时也保留名词，动词跟着复数（deadpan vocals in the verses that break into ...）",
           sdp[0] == "Bright Korean male tenor vocal, deadpan vocals in the verses that break into half-sung melodic rap on the hook", sdp[0])
    expect("P7f 应答对象（低 4）：主歌只有冷面唱时签名写 answering the vocal",
           any(x.startswith("A kora riff answering the vocal") for x in sdp), str(sdp[2:3]))
    mh = {**md, "global": [x for x in md["global"] if x != "V.timbre.bright"],
          "sections": [dict(s, atoms=s["atoms"] + (["V.timbre.bright"] if s["name"] in ("Verse 1", "Verse 2", "Chorus") else []))
                       for s in md["sections"]]}
    rh = CC.compile_project(_p4_project(base, "head-placed", rd, mh, ld), dry=True)
    s0h = sentences(rh["style"])[0]
    expect("P7f 人声句（低 5）：每段主歌和副歌都有的音色不加位置词，流派词在前 20 个词里",
           s0h.startswith("Bright Korean male tenor vocal") and "in the verses and choruses" not in s0h
           and not any("流派词" in w and "前 20 个词" in w for w in rh["warnings"]), s0h)

    # ---- low 1: an E atom dropped for length does not come back through the mood padding
    long = ("an extremely long and ornate description of this sound that keeps going and going " * 3).strip()
    ml = {**md, "phrases": {x: long for x in ("T.inst.808-glide", "T.artic.slap-bass", "P.tone.sub-heavy", "E.dynamics.crescendo")}}
    rl = CC.compile_project(_p4_project(base, "mood-dropped", rd, ml, ld), dry=True)
    dropped = [i["aid"] for i in rl["dropped"]]
    expect("P7f Style（低 1）：为了 1000 字符删掉的 E 原子不会从 mood 补句里回来",
           "E.dynamics.crescendo" in dropped and rl["style"].lower().count(long) == len([x for x in ("T.inst.808-glide", "T.artic.slap-bass",
                                                                                           "P.tone.sub-heavy") if x not in dropped])
           and len(rl["style"]) <= 1000, str((dropped, len(rl["style"]))))

    # ---- M5: a duet whose voice parts are placed by section; AM-12 asks a duet for a timbre only
    rdu = {"tier": "B", "view": "pop-mandopop", "vocal": True, "vocal_gender": "duet", "language": "zh", "candidate": "c11",
           "locks": [], "anchors": ["R.tempo.relaxed-80-100", "T.inst.grand-piano"],
           "atoms": ["R.tempo.relaxed-80-100", "T.inst.grand-piano", "V.timbre.warm", "V.part.tenor", "V.part.alto",
                     "V.projection.conversational", "V.delivery.belting"], "scores": {"novelty": 0.7}}
    mdu = {"tempo": 84, "key": "E", "mode": "major", "language": "zh", "title": "Duet", "target_length": "3:00", "genre": "Mandopop ballad",
           "global": ["R.tempo.relaxed-80-100", "T.inst.grand-piano", "V.timbre.warm", "V.projection.conversational"],
           "sections": [{"name": "Verse 1", "atoms": ["V.part.tenor"], "energy": 3},
                        {"name": "Verse 2", "atoms": ["V.part.alto"], "energy": 4},
                        {"name": "Chorus", "atoms": ["V.part.tenor", "V.part.alto", "V.delivery.belting"], "energy": 6}]}
    ldu = lyrics("Verse 1", "Verse 2", "Chorus")
    rdu_res = CC.compile_project(_p4_project(base, "duet", rdu, mdu, ldu), dry=True)
    s0d = sentences(rdu_res["style"])[0]
    dtag = {t.split(" - ")[0].strip("[]"): t for t in rdu_res["tags"]}
    expect("P7f 对唱（中5）：声部原子不并进人声句（没有 tenor、alto，不像一个男主唱），照旧写 male and female duet",
           "male and female duet" in s0d and not re.search(r"(?i)tenor|alto", rdu_res["style"]), s0d)
    expect("P7f 对唱（中5）：按段放的声部写成每段谁唱，排第一项（male、female、both）",
           dtag.get("Verse 1", "").startswith("[Verse 1 - male") and dtag.get("Verse 2", "").startswith("[Verse 2 - female")
           and dtag.get("Chorus", "").startswith("[Chorus - both"), str(rdu_res["tags"]))
    du_rules = check_rules(_p4_project(base, "duet-card", rdu, mdu, ldu))
    expect("P7f 对唱（中5）：有音色的对唱不报 AM-12，声部不算 Style 缺（AM-06）",
           "AM-12" not in du_rules and not any("V.part" in i["message"] for i in du_rules.get("AM-06", [])),
           str((du_rules.get("AM-12"), du_rules.get("AM-06"))))
    rdu2 = dict(rdu, atoms=[x for x in rdu["atoms"] if x != "V.timbre.warm"])
    mdu2 = {**mdu, "global": [x for x in mdu["global"] if x != "V.timbre.warm"]}
    du2 = check_rules(_p4_project(base, "duet-no-timbre", rdu2, mdu2, ldu))
    am12 = [i["message"] for i in du2.get("AM-12", [])]
    expect("P7f 对唱（中5）：没有音色的对唱照报 AM-12，只要求音色，不要求声部",
           len(am12) == 1 and "音色（V.timbre）" in am12[0] and "声部（V.part）原子" not in am12[0], str(am12))

    # ---- low 6: the compile report asks for genre words only when the recipe has a view (like AM-11)
    rnv = dict(rd, view=None)
    mnv = {k: v for k, v in md.items() if k != "genre"}
    rnov = CC.compile_project(_p4_project(base, "no-view", rnv, mnv, ld), dry=True)
    rview = CC.compile_project(_p4_project(base, "view-no-genre", rd, mnv, ld), dry=True)
    expect("P7f 编译报告（低 6）：没写 genre 的提醒和 AM-11 一样，只在有视图时报",
           not any("矩阵没写 genre" in w for w in rnov["warnings"]) and any("矩阵没写 genre" in w for w in rview["warnings"]),
           str([w[:30] for w in rnov["warnings"]]))


def _u2212_mood_and_subs(tmp: Path) -> None:
    """2026-12-22 扩库：六个新子维、情绪对照表、新流派视图。"""
    import atoms_mood  # noqa: PLC0415

    root = atoms.DEFAULT_ROOT
    schema, lib = atoms.load_library(root)
    subs = {f"{d}.{s}" for d, v in schema["dims"].items() for s in v["subs"]}
    want = {"F.build", "F.drop", "E.tension", "E.release", "P.depth", "P.medium"}
    expect("2212 新子维都登记了", want <= subs, str(want - subs))
    have = {".".join(i.split(".")[:2]) for i in lib}
    expect("2212 新子维里都有原子", want <= have, str(want - have))
    fams, words = atoms_mood.load_map(root), atoms_mood.load_words(root)
    expect("2212 情绪族都有对照", bool(fams) and {e["family"] for e in words} <= set(fams), str(len(fams)))
    expect("2212 情绪：族名、英文词、中文名都认得", all(atoms_mood.resolve(x, fams, words)[0] == "夜" for x in ("夜", "3am mood", "凌晨三点")))
    expect("2212 情绪：不认识的词返回空", atoms_mood.resolve("不存在的情绪", fams, words) == (None, None))
    al = atoms_mood.load_aliases(root)
    got = {q: atoms_mood.resolve(q, fams, words, al)[0] for q in ("3am drive", "深夜开车", "quiet rage", "想家", "bittersweet nostalgia")}
    expect("2212 情绪：整句和口语说法也认得", got == {"3am drive": "夜", "深夜开车": "夜", "quiet rage": "愤怒", "想家": "温暖", "bittersweet nostalgia": "怀旧"}, str(got))
    rg = atoms.Report()
    atoms._check_grid("好", {"grid": "x...x...x...x...", "grid_b": "x...|x...", "unit": "16th"}, rg)
    atoms._check_grid("两小节", {"grid": "x" + "." * 31, "unit": "16th", "bars": 2}, rg)
    atoms._check_grid("三拍", {"grid": "x..x..", "unit": "8th", "meter": "3/4"}, rg)
    msg = " ".join(str(e) for e in rg.warns)
    expect("2212 律动网格：格数和拍号对不上才提醒", len(rg.warns) == 1 and "grid_b" in msg, msg)
    bad = tmp / "mood-bad"
    bad.mkdir()
    (bad / "mood-map.yaml").write_text("families:\n  夜:\n    core: [T.inst.nope]\n    twist: [T.inst.nope]\n", encoding="utf-8")
    rep = atoms.Report()
    atoms_mood.validate_map(bad, lib, rep, True)
    txt = " ".join(str(e) for e in rep.errors)
    expect("2212 情绪对照表：死链、重复、缺栏都报错", all(x in txt for x in ("不存在的原子", "写了两次", "缺 avoid")), txt)
    views = atoms.load_views(atoms.VIEWS_DIR)
    new = {"amapiano", "afro-house", "phonk", "memphis-rap", "jersey-club", "baltimore-club", "k-pop", "hyperpop", "corridos-tumbados", "norteno-banda", "darkwave"}
    expect("2212 新流派视图都在", new <= set(views), str(new - set(views)))
    import compose  # noqa: PLC0415
    dw = views["darkwave"]
    typ = atoms.view_typical("darkwave", lib, dw)
    raw = [x for x, a in lib.items() if (a.get("seen_in") or {}).get("darkwave")]
    expect("2212 视图继承：借来的典型度补上了和声、旋律、曲式", all(sum(1 for x in typ if x[0] == d) >= 3 for d in "HMF") and len(typ) > 3 * len(raw),
           f"{len(typ)} / {len(raw)}")
    expect("2212 视图继承：滑坡原子不借；没写 inherits 的视图不变",
           all(atoms.inherited_typical(lib[x], dw) == 0 for x in dw["gravity_atoms"]) and atoms.with_view(lib, "pop", views["pop"]) is lib)
    expect("2212 抽样下限按库大小缩：小库不变，大库变小", compose.floor_scale(1000, None) == 1.0 and compose.floor_scale(3146, None) == 0.5
           and compose.floor_scale(3146, dw) == 0.25)
    comp = compose.load_compat(root)
    expect("2212 不用鼓组和整套鼓型互斥，波尔卡两拍例外", compose.no_kit_clash("R.perc.drumless", "R.kit.trap-half-time", comp)
           and compose.no_kit_clash("R.kit.boom-bap", "R.perc.beatless", comp)
           and not compose.no_kit_clash("R.perc.drumless", "R.kit.polka-two-beat", comp))
    import common  # noqa: PLC0415
    lone = [v for v in views if not (common.GENRE_DIR / f"{v}.yaml").exists() and not common.tech_profile(v)]
    g = common.load_genre("darkwave")
    expect("2212 技术档案：每个视图都有模板或技术档案；写视图 id 也能取到区间", not lone and g["tech_profile"] == "synth-dark"
           and g["qc"]["lufs_target"] == common.DEFAULT_QC["lufs_target"] and g["qc"]["lra_lu"] != common.DEFAULT_QC["lra_lu"], str(lone))
    spec = {"view": "corridos-tumbados", "concept": {"keywords": []}, "vocal": True}
    res = compose.run(spec, seed=7, n=30, ledger_last=0, lib=(schema, lib))
    both = [c["id"] for c in res["candidates"] if any(compose.no_kit_clash(x, y, comp) for x in c["atoms"] for y in c["atoms"])]
    expect("2212 候选里不会同时出现不用鼓组和整套鼓", not both, str(both))
    expect("2212 速度原子只认自己的区间（124 BPM 不会写成慢板），别的原子照旧认半速倍速",
           not compose.tempo_ok(lib["R.tempo.ballad-60-80"], 124) and compose.tempo_ok(lib["R.tempo.ballad-60-80"], 72)
           and compose.tempo_ok({"id": "R.kit.x", "claims": {"tempo_band": [60, 80]}}, 140))
    _u2212_draft(tmp, lib, views, comp)
    _u2212_wording(lib)


def _u2212_draft(tmp: Path, lib: dict, views: dict, comp: dict) -> None:
    """2026-12-22：sp.py atoms draft 起草的段落矩阵。"""
    import atoms_draft as D  # noqa: PLC0415
    import atoms_matrix as AM  # noqa: PLC0415
    import compose  # noqa: PLC0415

    bad, plain = [], []
    for vid in ("phonk", "tango", "k-pop", "darkwave", "pop", "rnb-soul", "metal", "jazz", "sea-shanties", "amapiano"):
        for seed in (3, 11):
            spec = {"view": vid, "vocal": True, "vocal_gender": "male" if seed == 3 else "female", "language": "en", "tempo": sum(
                views[vid].get("tempo_band") or [90, 110]) // 2, "concept": {"keywords": []}}
            res = compose.run(spec, seed=seed, n=24, ledger_last=0, lib=(atoms.load_schema(atoms.DEFAULT_ROOT), lib))
            pb = ((res.get("picks") or {}).get("B") or {}).get("candidate")
            c = next((x for x in res["candidates"] if x["id"] == pb), res["candidates"][0])
            rec = {"atoms": c["atoms"], "anchors": res.get("anchors") or [], "view": vid, "vocal": True, "seed": seed, "candidate": c["id"]}
            d = D.draft(rec, spec, lib, comp, views[vid], None, f"{vid}-{seed}")
            m, err, _ = AM.normalize(d["matrix"], rec, lib)
            used = set(d["matrix"]["global"]) | {x for s in d["matrix"]["sections"] for x in s["atoms"]}
            lost = [x for x in c["atoms"] if x not in used and x not in d["unplaced"] and not any(x in n for n in d["notes"])]
            if err or lost or [r for r in d["checks"] if r["code"] in ("C01", "C02", "C06", "C07", "C10", "C11")]:
                bad.append((vid, seed, err, lost, [r["message"] for r in d["checks"]][:2]))
            v = next(s for s in m["sections"] if s["kind"] == "verse")
            ch = next(s for s in m["sections"] if s["kind"] == "chorus")
            if {x for x in v["active"] if x[0] in "VR"} == {x for x in ch["active"] if x[0] in "VR"} or not any(x.startswith("V.timbre.") for x in used):
                plain.append((vid, seed))
    expect("2212 起草矩阵：十个流派各两张，硬规则和人声频带都过，没有丢原子", not bad, str(bad[:2]))
    expect("2212 起草矩阵：主歌和副歌的唱法或律动不同，都有音色", not plain, str(plain))
    a = D.draft(rec, spec, lib, comp, views[vid], None, "same")
    b = D.draft(rec, spec, lib, comp, views[vid], None, "same")
    expect("2212 起草矩阵：同一首歌重跑结果一样；段落名跟着歌词走",
           a["matrix"] == b["matrix"] and [s["name"] for s in D.draft(rec, spec, lib, comp, views[vid], ["Verse 1", "Hook", "Verse 2", "Hook"], "x")
                                           ["matrix"]["sections"]] == ["Verse 1", "Hook", "Verse 2", "Hook"])
    P = tmp / "draft-proj" / "02_brief"
    P.mkdir(parents=True)
    (P / "atoms-recipe.yaml").write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
    (P / "compose-spec.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    (P / "atoms-matrix.yaml").write_text("tempo: 99\nsections: [{name: Verse 1, atoms: []}]\n", encoding="utf-8")
    import contextlib  # noqa: PLC0415
    import io  # noqa: PLC0415

    with contextlib.redirect_stdout(io.StringIO()) as out:
        rc = D.main([str(P.parent), "--write"])
    raw = yaml.safe_load((P / "atoms-matrix.draft.yaml").read_text(encoding="utf-8"))
    expect("2212 起草矩阵：写好的矩阵不覆盖，草稿另存，读得回来", rc == 0 and "99" in (P / "atoms-matrix.yaml").read_text(encoding="utf-8")
           and raw["sections"] and raw["max_mode"] is True and "不覆盖" in out.getvalue(), out.getvalue()[-300:])
    ids = [x for v in views for x in [D._genre_words(views[v], v)] if not x or not re.match(r"^[A-Za-zÀ-ÿ&' -]+$", x)]
    expect("2212 起草矩阵：每个视图都给得出英文流派词", not ids, str(ids))


def _u2212_wording(lib: dict) -> None:
    """2026-12-22：编译器的几处拼句。"""
    import compile_card as CC  # noqa: PLC0415

    def it(aid, phrase, n=0):
        return {"aid": aid, "phrase": phrase, "raw": phrase, "n": n, "score": 1, "explicit": False}

    ctx = {"m": {"language_in_style": True, "tempo": 120, "global": [], "sections": []}, "language": "en", "gender": "female", "atoms": lib, "genre": "norteño"}
    txt = lambda i: i["phrase"]   # noqa: E731
    h = CC._voice_head([it("V.timbre.breathy", "breathy female vocals")], ctx, txt)
    expect("2212 人声句：音色短语并进去以后性别还在", h.lower() == "breathy english female vocal", h)
    h = CC._voice_head([it("V.timbre.raspy", "raspy lead voice"), it("V.part.mezzo", "female mezzo vocal", 1)], ctx, txt)
    expect("2212 人声句：lead voice 也并进声部", h.lower() == "raspy english female mezzo vocal", h)
    s, _ = CC._groove_sentence([it("R.meter.waltz-3-4", "in waltz time"), it("R.kit.x", "rolling hi-hats", 1)], [], ["at 120 BPM"], ctx, txt)
    expect("2212 律动句：拍号跟在速度后面，不写 with in waltz time", s == "norteño at 120 BPM in waltz time with rolling hi-hats", s)
    lex = CC.instrument_lexicon(lib)
    expect("2212 spring reverb、vocal stack 不当成乐器", not any(rx.search("heavy spring reverb") for rx in lex.values())
           and not any(rx.search("an a cappella vocal stack") for rx in lex.values()))
    named = [x for x in ("X.relation.interlocking", "P.era.late90s-eurodance", "F.motif-layout.bookends", "E.tension.kickless-pulse")
             if all(any(rx.search(t) for rx in lex.values()) for t in atoms._texts(lib[x]))]
    expect("2212 说整体关系的原子至少有一句不点名乐器", not named, str(named))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    import creative_switches as CS  # noqa: PLC0415

    tmp = Path(tempfile.mkdtemp(prefix="atoms-selftest-"))
    real_switches = CS.SWITCHES
    try:
        # P7f (review low 3): every case runs on a temporary switches file (the real file's switches, divergence and atoms
        # on), so the result does not depend on what references/creative/switches.yaml says today; _p7e writes its own
        values = CS._read_yaml(real_switches) if real_switches.exists() else {}
        values.update(divergence=True, atoms=True)
        CS.SWITCHES = tmp / "switches-selftest.yaml"
        CS.SWITCHES.write_text("".join(f"{k}: {'on' if v else 'off'}{chr(10)}" for k, v in values.items()), encoding="utf-8")
        # 1. schema shape
        root = _lib(tmp, {"R-rhythm.yaml": [GOOD]})
        schema = atoms.load_schema(root)
        dims = schema.get("dims") or {}
        expect("schema: 十个维度，各有文件名和子维度", len(dims) == 10 and all(d.get("file") and d.get("subs") for d in dims.values()))
        expect("schema: 有语境 id 表", len(atoms.contexts_of(schema)) > 50)

        # 2. a valid atom passes
        expect("合法原子 0 个错误", not _errs(root), str(_errs(root)))

        # 3. each kind of mistake is caught
        def bad(**over):
            a = dict(GOOD)
            a.update(over)
            return a

        cases = [
            ("id 格式", bad(id="R.Micro.Bad Id"), "id 格式"),
            ("维度和文件不一致", bad(id="T.inst.test-swing"), "不一致"),
            ("未知子维度", bad(id="R.wobble.test"), "子维度"),
            ("缺必填字段", {k: v for k, v in GOOD.items() if k != "what"}, "缺必填字段 what"),
            ("control 取值", bad(suno={"text": ["x groove"], "control": "maybe", "evidence": "未验证"}), "suno.control"),
            ("evidence 取值", bad(suno={"text": ["x groove"], "control": "weak", "evidence": "听说"}), "suno.evidence"),
            ("否定写法", bad(suno={"text": ["no drums at all"], "control": "weak", "evidence": "未验证"}), "否定"),
            ("方括号", bad(suno={"text": ["[Chorus] groove"], "control": "weak", "evidence": "未验证"}), "方括号"),
            ("冒号标签", bad(suno={"text": ["Key: G minor"], "control": "weak", "evidence": "未验证"}), "冒号"),
            ("评价词", bad(suno={"text": ["a beautiful groove"], "control": "weak", "evidence": "未验证"}), "评价词"),
            ("混音参数", bad(suno={"text": ["reverb at 30 %"], "control": "weak", "evidence": "未验证"}), "混音参数"),
            ("空写法但 control 不是 none", bad(suno={"text": [], "control": "request", "evidence": "未验证"}), "suno.text 是空的"),
            ("claims 未知值", bad(claims={"pulse_grid": "wobbly"}), "claims.pulse_grid"),
            ("tempo_band 越界", bad(claims={"tempo_band": [20, 400]}), "tempo_band"),
            ("seen_in 越界", bad(seen_in={"lofi": 1.5}), "seen_in.lofi"),
            ("tension 越界", bad(tension=5), "tension"),
            ("status 取值", bad(status="maybe"), "status"),
            ("ai_default 编号", bad(ai_default="X9"), "ai_default"),
            ("引用自己", bad(pairs_well=["R.micro.test-swing"]), "指向自己"),
            ("既相容又冲突", bad(pairs_well=["R.kit.other"], conflicts=["R.kit.other"]), "既在"),
        ]
        other = dict(GOOD, id="R.kit.other")
        for name, atom, needle in cases:
            r = _lib(tmp, {"R-rhythm.yaml": [atom, other]})
            e = _errs(r)
            expect(f"能抓到：{name}", _has(e, needle), str(e[:3]))
        artist = _first_artist()
        if artist:
            r = _lib(tmp, {"R-rhythm.yaml": [bad(suno={"text": [f"a groove like {artist}"], "control": "weak", "evidence": "未验证"})]})
            expect("能抓到：艺人名", _has(_errs(r), "艺人名"), artist)
        r = _lib(tmp, {"R-rhythm.yaml": [GOOD], "T-timbre.yaml": [dict(GOOD, id="R.micro.test-swing")]})
        expect("能抓到：跨文件重复 id", _has(_errs(r), "id 重复"))
        r = _lib(tmp, {"R-rhythm.yaml": [bad(pairs_well=["T.inst.nowhere"])]})
        expect("未解析引用：平时是提醒", not _has(_errs(r), "不存在的原子"))
        expect("未解析引用：--strict 是错误", _has(_errs(r, strict=True), "不存在的原子"))

        # 4. operators and lexicon
        ops = {"operators": [{"id": "OP.swap", "name": "置换", "what": "换一维", "dims": ["R"], "cards": ["K08"]},
                             {"id": "bad id", "name": "x", "what": "x", "dims": ["R"]}],
               "card_map": {"K08": {"operator": "OP.none", "atoms": []}, "K8": {"operator": "OP.swap"}}}
        r = _lib(tmp, {"R-rhythm.yaml": [GOOD], "operators.yaml": ops})
        e = _errs(r)
        expect("算子：id 格式", _has(e, "OP.<名字>"))
        expect("算子：卡号格式", _has(e, "卡号格式"))
        expect("算子：指向不存在的算子", _has(e, "OP.none"))
        lex = [{"word": "wistful", "links": ["R.micro.test-swing"]}, {"word": "Wistful"}, {"zh": "缺词"}]
        r = _lib(tmp, {"R-rhythm.yaml": [GOOD], "lexicon-mood.yaml": lex})
        rep, _ = atoms.validate(r)
        expect("情绪词表：缺 word 是错误", _has(rep.errors, "要有 word"))
        expect("情绪词表：重复是提醒", any("重复" in w for w in rep.warns))

        # 4b. midi_example (P1b): built for real by midi_sketch
        HG = {"id": "H.color.test-lydian", "name": "测试利底亚", "what": "大七升十一", "seen_in": {"film-score": 0.7},
              "claims": {"tonal": "modal:lydian", "harm_rate": "slow"},
              "suno": {"text": ["floating chords"], "control": "weak", "evidence": "未验证"}, "source": "乐理：测试", "status": "assumption"}
        ok_ex = {"bpm": 72, "meter": "4/4", "key": "C", "mode": "major",
                 "sections": [{"name": "demo", "bars": 4, "chords": ["Cmaj7#11", "Dq4", "V7/V", "D7 G7alt"], "melody": "F#5:2 E5:2 D5:4"}]}
        r = _lib(tmp, {"H-harmony.yaml": [dict(HG, midi_example=ok_ex)]})
        rep, _ = atoms.validate(r)
        expect("MIDI 例子：能排的例子 0 个错误", not rep.errors, str(rep.errors[:2]))
        r = _lib(tmp, {"H-harmony.yaml": [HG]})
        rep, _ = atoms.validate(r)
        expect("MIDI 例子：和声原子没有例子是提醒", any("midi_example" in w for w in rep.warns) and not rep.errors)
        bad_ex = dict(ok_ex, sections=[{"name": "demo", "bars": 2, "chords": ["Cmaj7#13"]}])
        r = _lib(tmp, {"H-harmony.yaml": [dict(HG, midi_example=bad_ex)]})
        expect("MIDI 例子：看不懂的和弦是错误", _has(_errs(r), "排不出来"))
        long_ex = dict(ok_ex, sections=[{"name": "demo", "bars": 20, "chords": ["I"]}])
        r = _lib(tmp, {"H-harmony.yaml": [dict(HG, midi_example=long_ex)]})
        expect("MIDI 例子：超过 16 小节是错误", _has(_errs(r), "超过"))
        r = _lib(tmp, {"H-harmony.yaml": [dict(HG, midi_example={"bpm": 72})]})
        expect("MIDI 例子：没有 sections 是错误", _has(_errs(r), "sections"))

        # 4c. genre views (P2)
        lib = _lib(tmp, {"R-rhythm.yaml": [GOOD, dict(GOOD, id="R.kit.other")]})
        tdir = tmp / "templates"
        tdir.mkdir(exist_ok=True)
        (tdir / "lofi.yaml").write_text(yaml.safe_dump({"id": "lofi", "suno": {"style_box": "A lazy swung groove, dusty keys."},
                                                         "instrumentation": ["vinyl crackle"]}, allow_unicode=True), encoding="utf-8")
        def _views(vs, strict=False):
            vdir = tmp / "views"
            if vdir.exists():
                shutil.rmtree(vdir)
            vdir.mkdir()
            for v in vs:
                (vdir / f"{v['id']}.yaml").write_text(yaml.safe_dump(v, allow_unicode=True, sort_keys=False), encoding="utf-8")
            rep, views, _ = atoms.validate_views(lib, vdir, tdir, strict)
            return rep, views
        base = {"id": "lofi", "label": "测试", "kind": "template", "legacy_template": "lofi",
                "identity": [{"need": "摇摆", "any_of": ["R.micro.test-swing"]}], "tempo_band": [70, 90],
                "reconstruct": [{"phrase": "a lazy swung groove", "atoms": ["R.micro.test-swing"]},
                                {"phrase": "dusty keys", "atoms": [], "uncovered_reason": "测试"},
                                {"phrase": "vinyl crackle", "atoms": ["R.kit.other"]}]}
        rep, vs = _views([base])
        expect("视图：合法的模板视图 0 个错误", not rep.errors, str(rep.errors[:2]))
        expect("视图：重建覆盖率按短语算", vs["lofi"].get("_coverage") == (2, 3), str(vs["lofi"].get("_coverage")))
        rep, _ = _views([dict(base, id="not-a-context")])
        expect("视图：id 不在语境表是错误", any("contexts" in e for e in rep.errors))
        rep, _ = _views([dict(base, identity=[{"need": "x", "any_of": ["T.inst.nowhere"]}])])
        expect("视图：身份指向不存在的原子是错误", any("不存在的原子" in e for e in rep.errors))
        short = dict(base, reconstruct=base["reconstruct"][:2])
        rep, _ = _views([short])
        expect("视图：漏了模板短语，平时是提醒", not rep.errors and any("没进 reconstruct" in w for w in rep.warns))
        rep, _ = _views([short], strict=True)
        expect("视图：漏了模板短语，--strict 是错误", any("没进 reconstruct" in e for e in rep.errors))
        nores = dict(base, reconstruct=[dict(base["reconstruct"][0]), {"phrase": "dusty keys", "atoms": []}, base["reconstruct"][2]])
        rep, _ = _views([nores])
        expect("视图：没覆盖又没写理由是错误", any("uncovered_reason" in e for e in rep.errors))
        rep, _ = _views([dict(base, tempo_band=[10, 400])])
        expect("视图：速度带越界是错误", any("tempo_band" in e for e in rep.errors))

        # 5. query
        lib = {"R-rhythm.yaml": [GOOD, dict(GOOD, id="R.kit.fast", seen_in={"lofi": 0.2}, claims={"tempo_band": [160, 180]})]}
        r = _lib(tmp, lib)
        _, al = atoms.load_library(r)
        q = Namespace(dim="R", sub=None, text=None, context="lofi", max_typ=None, min_typ=None, pulse=None,
                      tempo=None, tonal=None, control=None, status=None, limit=10)
        got = [a["id"] for a in atoms.query(al, q)]
        expect("查询：按语境典型度从低到高", got == ["R.kit.fast", "R.micro.test-swing"], str(got))
        q.tempo = 85.0
        got = [a["id"] for a in atoms.query(al, q)]
        expect("查询：速度按半速、倍速等价（85 ≈ 170）", set(got) == {"R.kit.fast", "R.micro.test-swing"}, str(got))
        q.tempo = 120.0
        got = [a["id"] for a in atoms.query(al, q)]
        expect("查询：速度不在带内的排除", got == [], str(got))

        # 6. the real library, if installed
        real = atoms.DEFAULT_ROOT
        if (real / "schema.yaml").exists():
            rep, al = atoms.validate(real)
            expect("真实原子库：0 个错误", not rep.errors, "；".join(rep.errors[:5]))
            present = [d for d, s in (atoms.load_schema(real).get("dims") or {}).items() if (real / s["file"]).exists()]
            expect("真实原子库：十个维度的文件都在", len(present) == 10, str(present))
            if atoms.VIEWS_DIR.exists():
                vrep, vs, _ = atoms.validate_views(real, atoms.VIEWS_DIR, atoms.TEMPLATES_DIR, True)
                expect("真实视图：--strict 0 个错误", not vrep.errors, "；".join(vrep.errors[:5]))
                low = [f"{k} {c}/{n}" for k, v in vs.items() if v.get("_coverage") for c, n in [v["_coverage"]] if c < 0.9 * n]
                expect("真实视图：每个模板的重建覆盖率 ≥90%", not low, str(low))
        else:
            skip("真实原子库：还没安装（跳过）")
        # 7. compose (P3): only with the real library installed
        real = atoms.DEFAULT_ROOT
        if (real / "R-rhythm.yaml").exists() and atoms.VIEWS_DIR.exists():
            import json as _json
            import compose
            import ledger as _ledger
            empty = tmp / "projects"
            empty.mkdir(exist_ok=True)
            spec = {"seed": 5, "view": "pop-mandopop", "locks": ["V.part.alto"], "lock_dims": ["L"], "tempo": 72,
                    "concept": {"keywords": ["radio", "distant", "tape", "远"]}, "per_dim": {"R": 2, "T": 3, "V": 2}}
            r1 = compose.run(spec, real, atoms.VIEWS_DIR, 30, None, empty)
            r2 = compose.run(spec, real, atoms.VIEWS_DIR, 30, None, empty)
            expect("生成器：同种子同输出", _json.dumps(r1, sort_keys=True) == _json.dumps(r2, sort_keys=True))
            r3 = compose.run(dict(spec, seed=6), real, atoms.VIEWS_DIR, 30, None, empty)
            expect("生成器：换种子出不同的候选", [c["atoms"] for c in r1["candidates"]] != [c["atoms"] for c in r3["candidates"]])
            expect("生成器：锁定的原子在每个候选里", all("V.part.alto" in c["atoms"] for c in r1["candidates"]))
            expect("生成器：锚点在每个候选里", r1["anchors"] and all(set(r1["anchors"]) <= set(c["atoms"]) for c in r1["candidates"]))
            _, al = atoms.load_library(real)
            bad = [x for c in r1["candidates"] for x in c["atoms"]
                   if x not in spec["locks"] and x not in r1["anchors"]
                   and (al[x].get("default_off") or al[x].get("ai_default") or al[x].get("status") == "rejected")]
            expect("生成器：不抽默认关闭、AI 默认、淘汰的原子", not bad, str(bad[:3]))
            expect("生成器：不抽歌词维（锁定）", not any(x[0] == "L" for c in r1["candidates"] for x in c["atoms"]))
            import statistics as _st
            med = {m: _st.median(c["novelty"] for c in r1["candidates"] if c["mode"] == m) for m in compose.MODES}
            expect("生成器：新颖度 贴近中心 < 中性 < 远离中心", med["coherent"] < med["blend"] < med["chaos"], str(med))
            expect("生成器：过兼容硬规则的候选 ≥ 50%", r1["pass_rate"] >= 0.5, str(r1["pass_rate"]))
            expect("生成器：挑出 A、B、C 三张", set(r1["picks"]) == {"A", "B", "C"}, str(r1["picks"]))
            cmp = compose.load_compat(real)
            h, _ = compose.compat_check(["R.kit.four-floor", "R.micro.swing-eighths"], al, cmp) if "R.kit.four-floor" in al else ([], [])
            some = [x for x in al if (al[x].get("claims") or {}).get("tempo_band")]
            slow = next((x for x in some if al[x]["claims"]["tempo_band"][1] <= 70), None)
            fast = next((x for x in some if al[x]["claims"]["tempo_band"][0] >= 160 and al[x]["claims"]["tempo_band"][0] > 2 * 70), None)
            if slow and fast:
                h, _ = compose.compat_check([slow, fast], al, cmp)
                expect("兼容：速度带没交集是硬规则", any(x.startswith("C03") for x in h), f"{slow} {fast} {h}")
            owners = [x for x in al if (al[x].get("claims") or {}).get("low_end") == "owner"][:3]
            h, _ = compose.compat_check(owners, al, cmp)
            expect("兼容：三个低频主人是硬规则", any(x.startswith("C01") for x in h), str(h))
            withc = next((x for x in al if al[x].get("conflicts")), None)
            if withc:
                h, _ = compose.compat_check([withc, al[withc]["conflicts"][0]], al, cmp)
                expect("兼容：原子声明的冲突是硬规则", any(x.startswith("C10") for x in h), str(h))
            proj = tmp / "proj"
            (proj / "02_brief").mkdir(parents=True, exist_ok=True)
            compose.write_recipe(r1, "B", proj / "02_brief" / "atoms-recipe.yaml")
            rec = _ledger.recipe_of(proj)
            expect("配方：账本读得到原子", rec.get("atoms") and set(rec["atoms"]) == set(next(c for c in r1["candidates"] if c["id"] == r1["picks"]["B"]["candidate"])["atoms"]))
            expect("配方：没有配方的项目账本不加字段", _ledger.recipe_of(tmp) == {})
            # review fixes (p3-code-review.md)
            rv = compose.run(dict(spec, view="popp"), real, atoms.VIEWS_DIR, 15, None, empty)
            expect("审查 M1：视图写错时提醒并退回主流语境", rv["view"] is None and any("没有视图 popp" in w for w in rv["warnings"]))
            rp = compose.run({"seed": 3, "view": "pop", "per_dim": {"T": 2}}, real, atoms.VIEWS_DIR, 15, None, empty)
            roles = {x[0] for x in rp["anchors"]}
            expect("审查 M5：锚点补齐脉冲、人声、调性三种角色", "R" in roles and "H" in roles and roles & {"V", "M"}, str(rp["anchors"]))
            ri = compose.run({"seed": 3, "view": "hip-hop", "vocal": False}, real, atoms.VIEWS_DIR, 15, None, empty)
            expect("审查 M6：纯器乐不带人声锚、不抽人声", not any(x[0] == "V" for c in ri["candidates"] for x in c["atoms"]), str(ri["anchors"]))
            rk = compose.run({"seed": 9, "view": "pop", "exclude_atoms": ["R.perc.drumless"]}, real, atoms.VIEWS_DIR, 45, None, empty)
            expect("审查 M4：排除了 drumless 就不会被算子加回来", not any("R.perc.drumless" in c["atoms"] for c in rk["candidates"]))
            kits = [x for x in al if x.startswith("R.kit.") and al[x].get("status") != "rejected"]
            rk2 = compose.run({"seed": 9, "view": "pop", "locks": kits[:1]}, real, atoms.VIEWS_DIR, 45, None, empty)
            expect("审查 M4：锁定了鼓组就不会再加“不用鼓组”", not any("R.perc.drumless" in c["atoms"] for c in rk2["candidates"]))
            ops = {o["id"]: set(o.get("dims") or []) for o in compose.load_operators(real)}
            import re as _re
            outside = [h for c in r1["candidates"] for h in c["hints"] for oid in ("OP.swap", "OP.exaggerate", "OP.transplant")
                       if h.startswith(oid + "：") and ops.get(oid)
                       and any(x[0] not in ops[oid] for x in _re.findall(r"[HMRTXFEVPL]\.[a-z0-9-]+\.[a-z0-9-]+", h))]
            expect("审查 M3：改原子的算子只动它声明的维度", not outside, str(outside[:2]))
            expect("审查：贴近中心模式不用改原子的算子", not any(h.split("：")[0] in compose.SET_OPS for c in r1["candidates"] if c["mode"] == "coherent" for h in c["hints"]))
            one_sided = next(((x, c) for x in sorted(al) for c in al[x].get("conflicts") or [] if c in al and x not in (al[c].get("conflicts") or [])), None)
            if one_sided:
                h, _ = compose.compat_check(sorted(one_sided), al, cmp, True, compose.conflict_map(al))
                expect("审查 L2：只写在一边的冲突也算冲突", any(x.startswith("C10") for x in h), str(one_sided))
            try:
                compose.run(dict(spec, tempo="96 BPM"), real, atoms.VIEWS_DIR, 3, None, empty)
                expect("审查 L6：tempo 写成文字给清楚的报错", False)
            except compose.SpecError:
                expect("审查 L6：tempo 写成文字给清楚的报错", True)
            try:
                compose.run(dict(spec, exclude_atoms="R.perc.drumless"), real, atoms.VIEWS_DIR, 3, None, empty)
                expect("审查 L6：列表写成文字给清楚的报错", False)
            except compose.SpecError:
                expect("审查 L6：列表写成文字给清楚的报错", True)
            rg = compose.run(dict(spec, locks=[], vocal_gender="male"), real, atoms.VIEWS_DIR, 30, None, empty)
            parts = {x for c in rg["candidates"] for x in c["atoms"] if x.startswith("V.part.")}
            expect("vocal_gender：男声只抽男声声部", parts <= {f"V.part.{p}" for p in compose.GENDER_PARTS["male"]}, str(parts))
            rx = compose._kw_regex("ice")
            expect("关键词：英文按整词匹配（ice 不命中 voice）", rx and not rx.search("a soft voice") and rx.search("thin ice"))
            (proj / "02_brief" / "atoms-recipe.yaml").write_text(chr(10).join(["- a", "- b", ""]), encoding="utf-8")
            expect("审查 L7：配方顶层是列表时账本不崩", _ledger.recipe_of(proj) == {})
            (proj / "02_brief" / "atoms-recipe.yaml").write_text(chr(10).join(["atoms: [R.kit.dembow]", "matrix: {date: 2026-11-21}", ""]), encoding="utf-8")
            rr = _ledger.recipe_of(proj)
            expect("审查 L7：matrix 里的日期能存进账本", rr.get("matrix") == {"date": "2026-11-21"}, str(rr))
        else:
            skip("生成器：真实原子库还没安装（跳过）")
        _p4_matrix(tmp)
        _p4_compile_and_checks(tmp)
        _p5_audit_and_evidence(tmp)
        _p5_review_fixes(tmp)
        _p6_fixes(tmp)
        _p7_fixes(tmp)
        _p7_compile(tmp)
        _p7b_compile(tmp)
        _p7c_compile(tmp)
        _p7d(tmp)
        _p7e(tmp)
        _p7_audit(tmp)
        _p7b(tmp)
        _p7f(tmp)
        _u2212_mood_and_subs(tmp)
    finally:
        CS.SWITCHES = real_switches
        shutil.rmtree(tmp, ignore_errors=True)

    width = max(len(n) for _, n, _ in RESULTS) + 2
    for ok, name, detail in RESULTS:
        print(f"[{'PASS' if ok else 'FAIL'}] {name:<{width}} {'' if ok else detail}")
    for name in SKIPS:
        print(f"[SKIP] {name}")
    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"原子库自测: {passed}/{len(RESULTS)} 通过" + (f"；跳过 {len(SKIPS)} 组（不算通过）" if SKIPS else ""))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
