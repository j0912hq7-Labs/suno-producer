"""mix_tune.py — 混音里的修音：照哪张逐音表修、修完出表、报告怎么写（2026-12-28）。

给 mix_engine.py（sp.py mix）和 post_run.py（sp.py post）用，没有自己的命令。切音、定目标、怎么修在 tune_notes.py；读表、写表在 tune_table.py。

点名修音（--want VOC.tune.notes）时，先给主唱出一份逐音计划，混的时候照它修，混完把逐音表写进输出目录。
改过的表用 --notes-table 给回来就照表修，等于点名，不用再写 --want；意思和 sp.py vocal 的一样。
照哪张表、听哪条旋律、要不要第二个检测器，都记在混音计划的 tune 里，拿计划重跑（--plan）时照样用；表不在了就停下来说清楚，不改成自动。
表只管主唱。和声轨照平时的规矩自己判断：几个声部叠在一起的不修。
对着哪个标准音修：先听表里记的，再听计划里写的，都没有就量伴奏（tune_ref.py）。伴奏就在 440 附近的歌，用的正好是 440。
"""
from __future__ import annotations

import os
from pathlib import Path

import tune_ref
import tune_table as tt
from tune_table import HARD, LIGHT, NOTES, WHOLE, TuneError

ATOMS = (NOTES, HARD)  # 这两种先出逐音计划、出表；VOC.tune.light 每次自己现算，不出表
TUNES = {*ATOMS, LIGHT, WHOLE}
PRESET = {"note": "natural", "track": "polished", "snap": "hard"}  # 混音里没有档名，照做法认
LEAD = "lead_vocals"
TABLE = "tune-notes.csv"
HOW = "修音照什么做。notes_table 写逐音表的路径就照表修，写 null 是自动定；melody 是旋律 MIDI；vote 是要不要第二个检测器"
REST = "这次以原整曲为底（anchor），只把修音前后的差叠上去：修过的音下面还留着一层很轻的原声，是整曲里有、分轨里没有的那部分。伴奏很稀的地方可能听得出来，在意就改用 --mode rebuild。两种做法的实测数在 references/post/tuning.md"


def check(d) -> None:
    """核对计划里的 tune。"""
    a4 = d.get("a4_hz") if isinstance(d, dict) else None
    if not isinstance(d, dict) or set(d) - {"notes_table", "sha256", "melody", "vote", "a4_hz", "note"} or any(d.get(k) is not None and not isinstance(d[k], str) for k in ("notes_table", "sha256", "melody")) or not isinstance(d.get("vote", False), bool) \
            or a4 is not None and (isinstance(a4, bool) or not isinstance(a4, (int, float)) or not 400 <= a4 <= 480):
        raise TuneError("计划里的 tune 写错了：notes_table、melody 写路径或 null，vote 写 true 或 false，a4_hz（对着哪个标准音修）写 400 到 480 的数，不写就量伴奏")


def _source(song: dict, late: int = 0) -> dict:
    """主唱是哪个文件、多长、往前挪过多少秒。"""
    return {"seconds": song["lens"][LEAD] / song["sr"], "sha256": next((i["sha256"] for i in song["inputs"] if i["role"] == LEAD), None), "late_s": late / song["sr"]}


def ask(song: dict, plan: dict | None, plan_path: Path | None, table: Path | None, melody: Path | None, vote: bool, want=(), skip=()) -> dict | None:
    """这次修音照什么做。最先跑：什么都还没量、没写，文件不在、表写错了、不是这条人声的，就在这里停。返回 tune_table.request 的结果。"""
    saved = (plan or {}).get("tune")
    if saved and saved.get("notes_table") and NOTES in skip and not table:  # 计划里照着表，这次说不修：表不看了，还在不在、改没改过都不管，新写的计划里也不留
        saved.update(notes_table=None, sha256=None)
    q = tt.request(saved, table, melody, vote, Path(plan_path).resolve().parent if plan_path else None)
    if q is None:
        return None
    if q["rows"]:
        tt.clash(q["rows"], want, skip, q["table"].name, saved=not table)
    elif q["asked"] and not plan and not set(ATOMS) & set(want):
        raise TuneError(f"{'、'.join(q['asked'])} 是修音时用的：要一起写 --want {NOTES}")
    if q["rows"] and LEAD in song["stems"]:
        tt.same_voice(q["rows"], _source(song), q["table"].name)
    return q


def _steps(plan: dict, atoms=frozenset(TUNES)) -> list[tuple[str, dict]]:
    """计划里要做的（或者跑到那里再定的）修音步骤：[(哪条轨, 那一步)]。"""
    return [(t["id"], s) for t in plan["tracks"] if t["use"] for s in t["steps"] if s["atom"] in atoms and s["status"] in ("run", "recheck")]


def _later(plan: dict) -> set:
    """local_post 里打开了的修音：混的时候才插进各轨。"""
    return TUNES & {a for r in plan["local_post"] if r.get("use") for a in r.get("post") or []}


def base(song: dict, plan: dict | None, q: dict | None, want=()) -> None:
    """这次对着哪个标准音修，记进 song["a4_hz"]，量伴奏的结果记进 song["a4_ref"]。在算每条轨做什么之前跑。没点修音、也不合成和声的不量，是 440。"""
    song["a4_hz"], song["a4_ref"], rows = tune_ref.A440, None, (q or {}).get("rows")
    if not (rows or TUNES & {*want, *((plan or {}).get("want") or ())} or plan and (_steps(plan) or _later(plan) or plan["harmony"].get("use"))):
        return
    song["a4_ref"] = tune_ref.reference(song.get("orig") or song["stems"], song["sr"], song["mix"])
    said = ((plan or {}).get("tune") or {}).get("a4_hz")
    song["a4_hz"] = rows[0]["a4_hz"] if rows else float(said) if said is not None else song["a4_ref"]["a4_hz"]


def remarks(song: dict, plan: dict, rep: dict, q: dict | None, fresh: bool) -> list[str]:
    """对着哪个标准音修的，要写进报告的话。在 lead 之后跑：真要修才说，伴奏就在 440 附近的歌一句都没有。"""
    live = _steps(plan)
    if not song["a4_ref"] or not live and not _later(plan):
        return []
    a4, off = song["a4_hz"], {k: (r["metrics"] or {}).get("tuning_offset_cents") for k, r in rep["tracks"].items()}  # 量的时候都是对着 440
    old = []
    for k, s in live if a4 != tune_ref.A440 and not fresh else []:  # 以前写的计划，整条平移是往 440 拉的
        if s["atom"] == WHOLE and s["status"] == "run" and off.get(k) is not None and not (k == LEAD and q and q["rows"]):
            plans, gap = 100.0 * float(s["params"]["semitones"]), tune_ref.relative(off[k], a4)
            if abs(gap) > 40.0:  # 差将近半个音时量不出是高还是低：计划往哪边挪，就当是那一边
                gap = min((gap, gap - 100.0 if gap > 0 else gap + 100.0), key=lambda v: abs(v + plans))
            if abs(gap + plans) >= tune_ref.config()["reference"]["min_offset_cents"]:
                old.append(f"计划里 {k} 的整条平移写的是 {plans:+.0f} 音分，不是对着这首歌的标准音（{a4:g} Hz）算的：平移以后人声和伴奏会差 {abs(gap + plans):.0f} 音分，验收过不了就退回、不平移。要对着伴奏，就去掉 --plan 重新出计划，或者把那一步的 semitones 改成 {-gap / 100:.2f}")
    if len(old) == len(live) and not _later(plan):  # 要做的只有这一样，就别再说“对着伴奏修”了
        return old
    return tune_ref.words(song["a4_ref"], a4, off.get(LEAD), table=q["table"].name if q and q["rows"] else None) + [f"例外：{v}" for v in old]


def lead(song: dict, plan: dict, rep: dict, cfg: dict, q: dict | None, *, fresh: bool, named=(), key: tuple | None = None, say=None) -> dict | None:
    """给主唱出逐音计划（给了表就照表），把照什么做记进 plan["tune"]。返回 tune_table.start 的结果，交给 Mixer；不修就是 None。

    在写任何文件之前跑：表和唱的对不上，这里就停。fresh = 计划是这次现算的；named 是 --want 点名的原子；key 是命令行给的调。"""
    import mix_engine as me
    import post_atoms as pa
    from fx_space import track_f0

    rows, asked, notes = (q or {}).get("rows"), (q or {}).get("asked") or [], song["notes"]
    on = lambda a: next((s for s in t["steps"] if s["atom"] == a and s["status"] == "run"), None) if t else None  # noqa: E731
    t = next((t for t in plan["tracks"] if t["id"] == LEAD and t["use"] and LEAD in song["stems"]), None)
    turn = None if fresh else NOTES if NOTES in named or rows and (asked or on(HARD)) else next((a for a in (HARD, LIGHT) if a in named), None)
    if turn:  # 表只管主唱：光给表、没点名的时候，不去开和声的
        swap, left = me.open_named(plan, song, rep, cfg, {turn}, None if turn in named else LEAD)
        notes += swap + (left if turn == LIGHT else [])  # 另外两种没做成的原因，下面会说
    if turn == LIGHT and not asked:  # 它不照表、不听旋律、不投票：计划里不留着这几样，免得看着像用了
        q, a4 = None, (plan.pop("tune", None) or {}).get("a4_hz")
        if a4 is not None:
            plan["tune"] = {"a4_hz": a4, "note": HOW}
    if len(more := [a for a in (NOTES, HARD, LIGHT) if a in named]) > 1:
        did = next((a for a in more if on(a)), None)
        notes.append(f"同时点了 {'、'.join(more)}：一个音只能修一遍，{f'主唱做的是 {did}' if did else '主唱哪一种都没做'}")
    if on(LIGHT):
        notes.append(f"{LIGHT} 每次自己现算，不出逐音表；要看每个音、要改单个音，点名 {NOTES}")
    row, why = on(NOTES) or on(HARD), None
    if t is None:
        why = "这次没有用到主唱轨"
    elif plan["mode"] == "anchor" and LEAD in plan["anchor"]["skip_tracks"]:
        why = "主唱太小声，或者在整曲里的样子和分轨对不上，anchor 时不处理；改用 --mode rebuild 才修得到"
    elif row is None and turn == LIGHT:
        why = f"这次做的是 {LIGHT}，它每次自己现算，不照表、不听旋律、不投票"
    elif row is None and not fresh and not turn:
        why = f"这次不做 {NOTES}（点名跳过）" if NOTES in plan["skip"] else f"计划里主唱的 {NOTES} 写的不是 run"
    elif row is None and song["key"] is None:
        why = f"没有调（{song['key_from']}）"
    elif row is None:
        why = next((s["why"] for s in t["steps"] if s["atom"] in ATOMS and s["atom"] in plan["want"]), "主唱的链里没有这一步")
    if why:
        if asked:
            raise TuneError(f"{'、'.join(asked)} 用不上：{why}")
        if q or set(ATOMS) & set(plan["want"]):
            notes.append(f"点了修音，主唱没有修：{why}")
        return None

    prm = row["params"]
    preset = rows[0]["preset"] if rows else PRESET.get(prm["method"], "natural")
    if rows:
        if preset not in cfg["tune"]:
            raise TuneError(f"{q['table'].name} 里写的档名不认识: {preset}")
        std = cfg["tune"][preset]["params"]
        if fresh or prm["method"] != std["method"]:  # 旧计划里你自己改过的力度、容差留着
            prm.update(std)
    if key or rows:
        prm.update(zip(("key", "scale"), rows[0]["key"] if rows else key))
    whole, moved = next((s for s in t["steps"] if s["atom"] == WHOLE), None), rows[0]["shift_cents"] if rows else None
    if moved:
        a = pa.load_library()["atoms"][WHOLE]
        new = {"atom": WHOLE, "name": a["name"], "status": "run", "params": {**{k: v["value"] for k, v in a["params"].items()}, "semitones": moved / 100.0}, "why": f"照表：出表时整条平移了 {moved:+g} 音分", "source": a.get("source")}
        if whole is None:
            t["steps"].insert(t["steps"].index(row), new)
        else:
            whole.clear()
            whole.update(new)
        whole = new
    elif moved == 0 and whole and whole["status"] == "run":
        whole.pop("params", None)
        whole.update(status="skip", why="逐音表是没有整条平移时出的，照它就不平移")
    offset = -100.0 * float(whole["params"]["semitones"]) if whole and whole["status"] == "run" else 0.0

    x, sr, said = song["stems"][LEAD], song["sr"], []
    if say:
        say("主唱切音、定目标音 …")
    f0, src = track_f0(x, sr), _source(song, plan["alignment"].get("shifted") or 0)
    prep = tt.start(lambda cents: tt.prepare(x, sr, preset, prm, (prm["key"], prm["scale"]), f0=f0, project=song["project"], offset_cents=cents, table=rows, table_name=q["table"].name if rows else "表",
                                             melody=(q or {}).get("melody"), vote=bool((q or {}).get("vote")), source=src, log=say, a4_hz=song["a4_hz"], seconds=song["mix_len"] / sr), offset, said)
    if prep["plan"] is None:
        why = "这条轨不能修音：" + prep["fit"]["why"]
        if rows:
            raise TuneError(f"没有照 {q['table'].name} 修。{why}")
        row.pop("params", None)
        row.update(status="skip", why=why)
        notes.append(f"点了修音，主唱没有修。{why}")
        return None
    free = q if q and not rows else {"melody": None, "vote": False}  # 照表修的时候，旋律和第二个检测器没用上，不记成用了
    tone = {"a4_hz": song["a4_hz"]} if song["a4_hz"] != tune_ref.A440 or (plan.get("tune") or {}).get("a4_hz") is not None else {}
    plan["tune"] = {"notes_table": str(q["table"]) if rows else None, "sha256": q["sha256"] if rows else None, "melody": str(free["melody"]) if free["melody"] else None, "vote": bool(free["vote"]), **tone, "note": HOW}
    prep.update(atom=row["atom"], said=said)
    return prep


def _target(song: dict) -> str:
    """再跑一遍时命令里写哪首歌，要能照抄：在 projects 里的写项目名，别处的写完整路径；只给了分轨目录的写省略号。"""
    from common import PROJECTS_DIR

    p = song["project"] and Path(song["project"]).resolve()
    return "…" if not p else p.name if p.parent == Path(PROJECTS_DIR).resolve() else f'"{p}"'


def close(prep: dict, plan: dict, song: dict, out: Path, steps: dict | None = None) -> dict:
    """出逐音表，返回写进报告的内容。steps 是混音每条轨的步骤记录；None = 只写计划，还没修。

    照着改的就是输出目录里那张时，它会改名留着，原处换成修完重新出的那张，效果一样；plan["tune"] 里的校验值跟着换，调用的人要把计划重写一遍。"""
    step = None if steps is None else next(s for s in steps[LEAD] if s["atom"] == prep["atom"])
    done, kept, rec = tt.settle(prep, step, song["sections"]), [], plan["tune"]
    f, given = tt.write(Path(os.path.abspath(out)) / TABLE, done["rows"], kept), rec["notes_table"] and Path(rec["notes_table"])
    said = [*prep["said"], *tt.where(f, TABLE, kept, given)]
    if kept and given and given.is_file() and os.path.samefile(given, f):
        from common import sha256_file

        rec["sha256"] = sha256_file(f)
    for k, v in (steps or {}).items():
        s = next((s for s in v if s["atom"] in ATOMS and s["status"] != "skip"), None) if k != LEAD else None
        if s is None:
            continue
        info = s.get("info") or {}
        said.append(f"{k}：表只管主唱。这条按平时的规矩自动修了 {info.get('notes_fixed', 0):g} 个音；不要就在计划里把它的 {s['atom']} 改成 skip" if s["status"] in ("run", "halved")
                    else f"{k}：没有修。{info.get('note') or s.get('reason_back') or s.get('verdict') or s['reason']}")
    if plan["mode"] == "anchor" and done["report"]["fixed"]:
        said.append(REST)
    return {**done["report"], "said": said, "file": str(f), "atom": prep["atom"], "notes_table": rec["notes_table"], "planned": steps is None, "target": _target(song)}


def lines(q: dict, plan: str, cmd: str) -> list[str]:
    """报告里“逐音修音”那一节。"""
    plan = os.path.abspath(plan)
    return ["", "## 逐音修音（主唱）" + ("（只是计划，没有真的修）" if q["planned"] else ""), "", *tt.summary(q, q["planned"]), "",
            f"- 逐音表：`{q['file']}`。想改哪个音，改它的“修不修”“目标音”“修正音分”中的一格，存回 CSV，再跑 `{cmd} {q['target']} --plan \"{plan}\" --notes-table \"改过的表.csv\"`，别的都照这次的计划。",
            *(f"- {s}" for s in q["said"])]


def brief(q: dict) -> str:
    """一行话：给屏幕输出和报告开头用。"""
    return f"切出 {q['notes']} 个音，{'要修' if q['planned'] else '修了'} {q['fixed']} 个。逐音表 {q['file']}，想改哪个音就改它，再加 --notes-table 跑一遍"


# ===================================================================================== sp.py mix、sp.py post 共用的参数
def options(ap) -> None:
    ap.add_argument("--notes-table", help=f"照改过的逐音表（{TABLE}）修主唱；给了就等于点名修音，不用再写 --want {NOTES}")
    ap.add_argument("--melody", help="旋律 MIDI：修音的目标音听它的，不猜")
    ap.add_argument("--tune-vote", action="store_true", help="修音时再用第二个音高检测器核对（SwiftF0，要 .venv-post），对不上的音不修")
    ap.add_argument("--key", help="修音用的调，如 'G major'；不写就用 project.json 或方案里的")


def given(a) -> dict:
    """命令行里这几样，写成 mix_engine.build、post_run.run 的参数。"""
    from vocal_chain import parse_key

    key = parse_key(a.key) if a.key else None
    if a.key and key is None:
        raise TuneError(f"认不出这个调: {a.key}（写成 'G major'、'A minor'）")
    return {"notes_table": Path(a.notes_table) if a.notes_table else None, "melody": Path(a.melody) if a.melody else None, "tune_vote": a.tune_vote, "key": key}
