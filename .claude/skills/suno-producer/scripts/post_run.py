"""post_run.py — 后期总流程：量 → 人声和各轨处理 → 混音 → 母带 → 闸门 → 和“原整曲直接母带版”等响对比（后期层，2026-12-22）。

用法
  sp.py post <项目> [--genre 模板] [--family 族] [--reference 参考曲] [--mode anchor|rebuild|master-only] [--plan mix-plan.yaml] [--want 原子,…] [--skip 原子,…]
             [--light-comp] [--upgrade] [--layers auto|none|清单] [--session] [--out 目录] [--dry-run] [--json]
             [--notes-table 逐音表.csv] [--melody 旋律.mid] [--tune-vote] [--key "G major"]

出两版，都留着
  原整曲版  Suno 原整曲直接做母带（和 finish 现在的主版本同一套默认设置；07_master/main 里已经有对得上的就直接用）
  重混版    分轨处理以后混好再做母带（人声链在混音里跑，见 mix_engine.py、vocal_chain.py）
加 --upgrade 时先跑 sp.py upgrade（低频加固、补高频、修音质，只做量出问题的），做好的层接进混音。没加时，以前做好的
06_mix/upgrade/upgrade-layers.yaml 照样会用，--layers none 不用。
两版调到等响再量。单声道折叠、真峰值、主唱清晰度、辅音、齿音、低频相关、底噪、PSR、削波这些有倒退就标出来；倒退到
references/post/mix-defaults.yaml 里 recommend 写的条数，就推荐原整曲版。没有倒退也只是“数字上没变差”，用哪版要你听了定。
不替换任何已有的交付件；要把重混版设成主版本，听完以后跑 sp.py finish <项目> --promote post --choice "用户的原话"。

输出（默认）
  <项目>/06_mix/post/      混音文件、mix-plan.yaml、mix-report（见 sp.py mix）；点名修音时还有主唱的逐音表 tune-notes.csv
  <项目>/07_master/post/   original/、remix/ 两版母带，listen/ 等响片段（X、Y 不写是哪版，答案在 ab-key.json）
                           post-report.json、post-report.md、闸门和验收报告
  --out 目录 时改成写 <目录>/mix 和 <目录>/master

退出码  0 完成；1 有步骤失败或母带没过验收；2 参数或输入有误。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import master as master_mod  # noqa: E402
import matchering_bridge  # noqa: E402
import mix_engine as me  # noqa: E402
import mix_tune  # noqa: E402
import post_atoms as pa  # noqa: E402
import post_gates  # noqa: E402
import post_measure as pm  # noqa: E402
import spectral_distance  # noqa: E402
import vocal_chain as vc  # noqa: E402
from form_audit import is_pre, section_kind  # noqa: E402
from fx_base import db2lin  # noqa: E402

VERSION = 1
MODES = ("anchor", "rebuild", "master-only")
OPS = {">": lambda v, t: v > t, ">=": lambda v, t: v >= t, "<": lambda v, t: v < t, "<=": lambda v, t: v <= t, "abs>": lambda v, t: abs(v) > t}
TABLE = ("lufs_i", "true_peak_dbtp", "lra_lu", "psr_db", "plr_db", "crest_db", "width_db", "mono_fold_loss_db", "mono_fold_worst_db", "low_corr", "noise_floor_dbfs", "hf_cutoff_hz", "band_low_mid_db", "band_presence_db",
         "band_air_db", "sibilance_ratio_db", "resonance_max_db", "clip_runs", "click_count")


# ====================================================================== 倒退
def regressions(vals: dict, cfg: dict) -> list[dict]:
    """按数据文件里的 regressions 逐条判。缺数的不判，写进 not_measured。"""
    return [{"id": r["id"], "what": r["what"], "metric": r["metric"], "value": vals[r["metric"]], "op": r["op"], "limit": r["value"], "unit": r["unit"], "weight": r["weight"], "status": r["status"], "source": r["source"], "fix": r.get("fix", "")}
            for r in cfg["regressions"] if vals.get(r["metric"]) is not None and OPS[r["op"]](vals[r["metric"]], r["value"])]


def recommend(bad: list[dict], cfg: dict) -> tuple[str, str]:
    h, s = sum(b["weight"] == "hard" for b in bad), sum(b["weight"] == "soft" for b in bad)
    lim = cfg["recommend"]
    if h >= lim["hard"] or s >= lim["soft"]:
        return "original", f"重混版有 {h + s} 项倒退（重的 {h} 项），到了推荐原整曲版的线（重的 {lim['hard']} 项，或轻的 {lim['soft']} 项）"
    return "listen", ("没有越线的倒退" if not bad else f"有 {len(bad)} 项轻的倒退，没到线") + "。数字上没变差不等于更好听：听完下面几题再定，没答之前主版本仍是原整曲版"


def vocal_values(before: np.ndarray, after: np.ndarray, vocal: np.ndarray | None, sr: int) -> dict:
    """两版母带里，主唱辅音那些帧和齿音那些帧各变了多少。帧的位置由主唱分轨定；两版先调到等响。"""
    if vocal is None:
        return {}
    fr = vc.Frames(vocal, sr)
    lb, la = pm.lufs_i(before, sr), pm.lufs_i(after, sr)
    if not fr.ok or lb is None or la is None:
        return {}
    g = lb - la
    b, a = vc._levels(before, sr), vc._levels(after, sr)
    n = min(fr.cons.size, b["con"].size, a["con"].size)
    cons, sib, out = fr.cons[:n], fr.sib[:n], {}
    if cons.sum() >= 5:
        out["vocal_consonant_loss_db"] = pm._r(float(np.median(b["con"][:n][cons] - a["con"][:n][cons])) - g)
    if sib.sum() >= 5:
        out["vocal_sibilance_change_db"] = pm._r(float(np.median((a["sib"][:n] - a["all"][:n])[sib]) - np.median((b["sib"][:n] - b["all"][:n])[sib])))
    return out


# ====================================================================== 等响片段
def pick_spots(sections: list[dict], dur: float, clip: float, where: str) -> tuple[float, float, str]:
    """去哪一段听：按段名找，挑最长的那个；没有段落就取三分之二处。"""
    c = [s for s in sections if section_kind(s["name"]) == where.lower() or where.lower() in s["name"].lower() and (is_pre(where) or not is_pre(s["name"]))]
    if c:
        s = max(c, key=lambda q: q["end_s"] - q["start_s"])
        a = s["start_s"]
        return a, min(a + clip, dur), s["name"]
    a = max(0.0, dur * (2 / 3 if where == "Chorus" else 1 / 3) - clip / 2)
    return a, min(a + clip, dur), "没有段落标记，取的是中间一段"


def make_clips(original: Path, remix: Path, sections: list[dict], out: Path, cfg: dict, seed: str) -> list[dict]:
    """每题两个等响片段。X、Y 哪个是重混版由歌名和题号的散列决定，写进 ab-key.json，报告正文不写。"""
    c, rows, key = cfg["listen"], [], {}
    x, sr = common.read_audio(original)
    y, sr2 = common.read_audio(remix)
    if sr2 != sr:
        raise me.MixError(f"两版母带采样率不一样（{sr} 和 {sr2} Hz），不能对着听")
    dur = min(len(x), len(y)) / sr
    out.mkdir(parents=True, exist_ok=True)
    for i, q in enumerate(c["questions"], 1):
        a, b, name = pick_spots(sections, dur, c["clip_s"], q["where"])
        s = slice(int(a * sr), int(b * sr))
        u, v = x[s].astype(np.float64), y[s].astype(np.float64)
        lu, lv = pm.lufs_i(u, sr), pm.lufs_i(v, sr)
        if lu is None or lv is None:
            continue
        u, v = u * db2lin(min(0.0, lv - lu)), v * db2lin(min(0.0, lu - lv))      # 响的那版往下调，不往上推
        k = min(int(0.02 * sr), len(u) // 4)
        w = np.ones(len(u))
        w[:k], w[-k:] = np.linspace(0, 1, k), np.linspace(1, 0, k)
        flip = hashlib.sha256(f"{seed}|{q['id']}".encode()).digest()[0] & 1
        for n, z in (("X", v if flip else u), ("Y", u if flip else v)):
            common.write_wav(out / f"{i}_{q['id']}_{n}.wav", z * w[:, None], sr, "PCM_24")
        key[str(i)] = {"X": "重混版" if flip else "原整曲版", "Y": "原整曲版" if flip else "重混版"}
        rows.append({"n": i, "question": q["question"], "options": q["options"], "section": name, "start_s": round(a, 2), "end_s": round(b, 2), "files": [f"{i}_{q['id']}_X.wav", f"{i}_{q['id']}_Y.wav"]})
    common.write_json(out / "ab-key.json", {"note": "先听、先答，再看这里", "key": key})
    return rows


def write_delta(a: np.ndarray, b: np.ndarray, sr: int, lag: int, gain_db: float, out: Path) -> dict:
    """listen/delta.wav = 原整曲版减重混版，先对齐、调到等响，没有放大。拿走的和加进去的都在里面，耳朵分不出是哪一种。"""
    y, info = spectral_distance.delta(a, b, lag, gain_db)
    out.mkdir(parents=True, exist_ok=True)
    common.write_wav(out / "delta.wav", y, sr, "PCM_24" if info["peak_dbfs"] < 0 else "FLOAT")
    return {"file": "delta.wav", **info}


# ====================================================================== 一趟
def reuse_master(project: Path, name: str, src: Path, genre: dict, reference: Path | None = None, match_reference: Path | None = None) -> tuple[Path | None, dict | None]:
    """07_master/main 里的母带能不能直接当“原整曲版”：同一个输入文件（sha256），而且目标响度、天花板、EQ、限幅、参考曲都和重混版要用的一样。
    差一项，两版比的就不只是混音了。参考曲还要是同一个引擎、同一套设置做的；要用匹配 EQ 时总是重做。"""
    d, mc, qc = project / "07_master" / "main", genre["master"], genre["qc"]
    f, r = d / f"{name}_master_24bit.wav", common.read_json(d / f"{name}_master-report.json", {}) or {}
    if not f.is_file() or r.get("input_sha256") != common.sha256_file(src):
        return None, None
    lim, was, ch = master_mod.limiter_params(mc, master_mod.settings()), r.get("limiter") or {}, r.get("chain") or {}
    refs = [[q.get("sha256"), q.get("used_by")] for q in r.get("references") or []]
    sr, mg = r.get("sample_rate") or 0, r.get("matchering") or {}
    refs_ok = not match_reference and refs == matchering_bridge.expected(sr, reference) and (mg.get("route") != "new" or mg.get("settings") == matchering_bridge.settings(sr))
    same = (r.get("target_lufs") == qc["lufs_target"] and r.get("true_peak_ceiling_dbtp") == qc["true_peak_max_dbtp"] and ch.get("hpf_hz") == mc.get("hpf_hz", 20.0) and ch.get("eq") == mc.get("eq", [])
            and all(was.get(k) == lim[k] for k in (("mode", "release_ms") if lim["mode"] == "legacy" else ("mode", "release_ms", "lookahead_ms", "hold_ms", "slow_mix")))
            and not mc.get("chain") and not r.get("post_chain") and refs_ok)
    return (f, r) if same else (None, None)


def master_only(project: Path, pj: dict, name: str, src: Path, d_mas: Path, genre: dict, genre_id: str | None, reference: Path | None, original_master: Path | None, head: dict, t0: float, say, match_reference: Path | None = None) -> dict:
    """只做母带：不读分轨，没有分轨也能跑。验收没过就照实报没过。"""
    import qc_gate

    d_mas.mkdir(parents=True, exist_ok=True)
    notes, t1 = ["只做母带：没有动分轨，也没有重混版"], time.perf_counter()
    f = r = None
    if original_master:
        f, r = Path(original_master), common.read_json(Path(str(original_master).replace("_24bit.wav", "-report.json")), {}) or {}
        notes.append("原整曲版用的是这次 finish 刚做的母带")
    else:
        f, r = reuse_master(project, name, src, genre, reference, match_reference)
        if f:
            notes.append("原整曲版直接用了 07_master/main 里已有的母带")
    if not f:
        say("做母带 …")
        r = master_mod.process(src, d_mas / "original", f"{name}_original", genre, reference=reference, match_reference=match_reference)
        f = Path(r["outputs"]["master_24bit"])
        notes += ["母带：" + n for n in r["notes"]]
    timing = {"master": round(time.perf_counter() - t1, 1)}
    spec, plats = post_gates.load_spec()
    g = post_gates.gate_file(f, spec, plats, premaster=src, label="原整曲版")
    qc = qc_gate.run_gate(f, genre_id, d_mas, None, _qc_extra(r), f"{name}_original", False, False, project)
    res = {**head, "notes": notes, "take": src.name, "original": str(f), "remix": None, "gates": {"summary": post_gates.summarize([g]), "files": [g]}, "recommend": "original", "recommend_why": "只做母带模式", "regressions": [],
           "qc": {"technical_pass": qc["verdict"]["technical_pass"], "text": qc["verdict"]["text"], "fail": [c["name"] for c in qc["checks"] if c["status"] == "FAIL"]},
           "timing_s": timing, "seconds": round(time.perf_counter() - t0, 1), "status_ok": bool(qc["verdict"]["technical_pass"])}
    return _write(res, d_mas)


def _qc_extra(r: dict) -> dict:
    """母带报告里验收要用的几个数。"""
    return {"pre_gain_db": r.get("pre_gain_db"), "converged": r.get("converged"), "max_gain_reduction_db": (r.get("limiter") or {}).get("max_gain_reduction_db"),
            "matchering_applied": bool(r.get("matchering_applied")), "matchering_requested": bool(r.get("matchering_requested")), "matchering_skip_reason": r.get("matchering_skip_reason")}


def run(target: str, *, mode: str = "anchor", family: str | None = None, plan: Path | None = None, out: Path | None = None, want=(), skip=(), session: bool = False, dry_run: bool = False, upgrade: bool = False, layers: str | None = None,
        original_master: Path | None = None, mix: str | None = None, genre_id: str | None = None, reference: Path | None = None, log=None, match_reference: Path | None = None, light: bool = False,  # match_reference、light，和下面这四个
        notes_table: Path | None = None, melody: Path | None = None, tune_vote: bool = False, key: tuple[str, str] | None = None) -> dict:
    """整条后期流程。返回 post-report 的内容。genre_id、reference、match_reference 两版母带都用：设置不一样就比不出混音的差别。"""
    say, t0, cfg, timing = log or (lambda s: None), time.perf_counter(), vc.defaults(), {}
    if genre_id and not family:
        family = pm.family_for(genre_id)
    tune = {"notes_table": notes_table, "melody": melody, "tune_vote": tune_vote, "key": key}
    if mode == "master-only":
        if any(tune.values()):
            raise me.MixError("master-only 只做母带，不动人声：修音的几个参数（--notes-table、--melody、--tune-vote、--key）用不上")
        if dry_run:
            raise me.MixError("master-only 只做母带，没有混音计划可写，去掉 --dry-run")
        from stems_build import _resolve_ref_take

        project = common.resolve_project(target)
        pj = common.read_json(project / "project.json", {}) or {}
        src = Path(mix) if mix else _resolve_ref_take(project, pj.get("selected_take") or pj.get("last_take"))
        if src is None or not Path(src).is_file():
            raise me.MixError(f"找不到整曲: {src}" if mix else "没有选定的整曲：先跑 finish，或在 project.json 写 selected_take")
        genre_id = genre_id or pj.get("genre_template")
        name = pj.get("slug") or project.name
        x, sr = common.read_audio(Path(src))
        head = {"tool": "sp.py post", "script": "post_run.py", "version": VERSION, "created": common.now_iso(), "name": name, "family": family or pm.family_for(genre_id), "mode": mode, "sample_rate": sr,
                "inputs": [{"path": str(src), "role": "mix", "sha256": common.sha256_file(Path(src))}]}
        return master_only(project, pj, name, Path(src), Path(out) / "master" if out else project / "07_master" / "post", common.load_genre(genre_id), genre_id, reference, original_master, head, t0, say, match_reference)
    song = me.load_song(target, mix, family)
    project = song["project"]
    if project is None:
        raise me.MixError("sp.py post 要一个项目；只有分轨目录时用 sp.py mix")
    if song["mix"] is None:
        raise me.MixError("没有选定的整曲：先跑 finish，或在 project.json 写 selected_take")
    pj = common.read_json(project / "project.json", {}) or {}
    name = pj.get("slug") or project.name
    d_mix, d_mas = (Path(out) / "mix", Path(out) / "master") if out else (project / "06_mix" / "post", project / "07_master" / "post")
    genre_id = genre_id or pj.get("genre_template")
    genre = common.load_genre(genre_id)
    timing["read"] = round(time.perf_counter() - t0, 1)
    head = {"tool": "sp.py post", "script": "post_run.py", "version": VERSION, "created": common.now_iso(), "name": name, "family": song["family"], "mode": mode, "sample_rate": song["sr"], "inputs": song["inputs"]}
    mix_tune.ask(song, me.load_plan(plan, song) if plan else None, plan, notes_table, melody, tune_vote, want, skip)
    up = None
    if upgrade and not dry_run:
        t1 = time.perf_counter()
        up = run_upgrade(project, song["family"], (Path(out) / "upgrade") if out else project / "06_mix" / "upgrade", say)
        layers = up["manifest"]
        timing["upgrade"] = round(time.perf_counter() - t1, 1)
    if dry_run:
        r = me.build(song, mode=mode, plan_path=plan, plan_only=True, out=d_mix, want=want, skip=skip, layers=layers, log=say, light=light, **tune)
        return {**head, "dry_run": True, "anchor": r["anchor"], "plan": r["plan"], "_plan": r["_plan"], "seconds": round(time.perf_counter() - t0, 1), **{k: r[k] for k in ("notes", "tune_notes") if k in r}}

    mix_path = Path(song["mix_path"])
    if mix_path.resolve() == (d_mas / "listen" / "delta.wav").resolve():
        raise me.MixError(f"要处理的歌就是这次要写的差值文件（{mix_path}），会被盖掉：换一个 --out，或者把它挪走")
    d_mas.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    mx = None
    with ThreadPoolExecutor(4) as ex:
        def original():
            if original_master:
                return Path(original_master), "原整曲版用的是这次 finish 刚做的母带", None
            f, r = reuse_master(project, name, mix_path, genre, reference, match_reference)
            return (f, "原整曲版直接用了 07_master/main 里已有的母带", r) if f else remake()

        def remake(engine: str = "auto", eq: Path | None = match_reference):
            r = master_mod.process(mix_path, d_mas / "original", f"{name}_original", genre, reference=reference, match_reference=eq, match_engine=engine)
            return Path(r["outputs"]["master_24bit"]), "", r

        def remix_master(engine: str = "auto", eq: Path | None = match_reference):
            return master_mod.process(pre, d_mas / "remix", f"{name}_post", genre, reference=reference, match_reference=eq, match_engine=engine)

        fo = ex.submit(original)
        t1 = time.perf_counter()
        mx = me.build(song, mode=mode, plan_path=plan, out=d_mix, want=want, skip=skip, session=session, layers=layers, log=say, light=light, **tune)
        timing["mix"] = round(time.perf_counter() - t1, 1)
        timing["mix_parts"] = mx["timing_s"]
        orig, why, orep = fo.result()
        if why:
            notes.append(why)

        say("重混版做母带 …")
        t1 = time.perf_counter()
        pre = Path(mx["outputs"]["mix_premaster"]["file"])
        rrep = remix_master()
        orep = orep or common.read_json(Path(str(orig).replace("_24bit.wav", "-report.json")), {}) or {}
        if not orep and (reference or match_reference):
            notes.append("原整曲版母带旁边没有报告，看不出它靠没靠过参考曲：重做了一份来比")
            orig, _, orep = remake()
        for _ in range(3):
            fix = matchering_bridge.settle(orep, rrep) if reference or match_reference else None
            if not fix:
                break
            engine, eq = fix[0], match_reference if fix[1] else None
            notes.append(f"两版母带的参考设置对不上（{fix[2]}）：都改用两版都做得到的那一套重做，这样比的才只是混音")
            say(notes[-1])
            want = matchering_bridge.ROUTES if engine == "auto" else (engine,)
            if matchering_bridge.state(orep)[0] not in want or matchering_bridge.state(orep)[1] and not eq:
                orig, _, orep = remake(engine, eq)
            if matchering_bridge.state(rrep)[0] not in want or matchering_bridge.state(rrep)[1] and not eq:
                rrep = remix_master(engine, eq)
        remix = Path(rrep["outputs"]["master_24bit"])
        notes += ["重混版母带：" + n for n in rrep["notes"]]
        timing["master"] = round(time.perf_counter() - t1, 1)

        say("等响对比和闸门 …")
        t1 = time.perf_counter()
        a, sr = common.read_audio(orig)
        b, sr2 = common.read_audio(remix)
        if sr != sr2:
            notes.append(f"已有的原整曲母带是 {sr} Hz，重混版是 {sr2} Hz：重做了一份原整曲版来比")
            orig = remake()[0]
            a, sr = common.read_audio(orig)
        if sr != sr2 or a.shape != b.shape:
            raise me.MixError(f"两版母带对不上（{sr} Hz {a.shape}、{sr2} Hz {b.shape}），没法比")
        lead = song["stems"].get("lead_vocals")
        spec, plats = post_gates.load_spec()
        import qc_gate
        fc = ex.submit(pm.compare_versions, a, b, sr, "mix")
        def heard():
            la, lb = pm.lufs_i(a, sr), pm.lufs_i(b, sr)
            if la is None or lb is None:
                return {"distance": None, "why": "太短或太小声，量不到响度，两版调不到一样响，听感距离没有算"}
            return spectral_distance.zimtohrli(a, b * db2lin(la - lb), sr, d_mas)

        fz = ex.submit(heard)
        fv = ex.submit(vocal_values, a, b, lead, sr)
        fg = ex.submit(post_gates.gate_file, remix, spec, plats, premaster=pre, label="重混版")
        fq = ex.submit(qc_gate.run_gate, remix, genre_id, d_mas, None, _qc_extra(rrep), f"{name}_post", False, False, project)
        cmp_, vv, gate, qc = fc.result(), fv.result(), fg.result(), fq.result()
        lag, g, z = cmp_["metrics"]["align_lag_samples"], cmp_["detail"]["gain_db"], fz.result()
        if lag and z["distance"] is not None:
            z = spectral_distance.zimtohrli(*spectral_distance.align(a, b, lag, g)[:2], sr, d_mas)
        change = {**cmp_["detail"].get("spectral", {}), "zimtohrli": z, "delta": write_delta(a, b, sr, lag, g, d_mas / "listen")}
        timing["compare"] = round(time.perf_counter() - t1, 1)

    rel = mx["after"]["relations"].get("vocal_masked_ratio") or {}
    vals = {**{f"delta.{k}": v for k, v in cmp_["delta"].items()}, **{f"cmp.{k}": v for k, v in cmp_["metrics"].items()}, **vv,
            "true_peak_dbtp": rrep["after"]["true_peak_dbtp"], "comb_max_db": (mx["after"].get("comb") or {}).get("max_db"), "tonal_shift_max_db": mx["after"].get("tonal_shift_max_db"),
            "vocal_masked_change": pm._r(rel["after"] - rel["before"], 3) if rel.get("after") is not None and rel.get("before") is not None else None}
    bad = regressions(vals, cfg)
    if not mx["anchor"]["usable"] and mode == "anchor":
        bad.append({"id": "anchor_unusable", "what": "；".join(mx["anchor"]["why"]), "metric": "anchor", "value": None, "op": "", "limit": None, "unit": "", "weight": "hard", "status": "assumption", "source": "mix-defaults.yaml 的 anchor"})
    pick, pick_why = recommend(bad, cfg)
    clips = make_clips(orig, remix, song["sections"], d_mas / "listen", cfg, name)
    common.write_json(d_mas / "gates-report.json", gate)
    errs = me.errors_in(mx)
    res = {**head, "notes": notes, "take": mix_path.name, "original": str(orig), "remix": str(remix), "remix_sha256": common.sha256_file(remix), "premaster": str(pre), "mix_report": str(d_mix / "mix-report.md"), "plan": mx["plan"], "anchor": mx["anchor"],
           "before": cmp_["before"]["metrics"], "after": cmp_["after"]["metrics"], "compare": cmp_["metrics"], "change": change, "values": {r["metric"]: vals.get(r["metric"]) for r in cfg["regressions"]},
           "not_measured": sorted({r["metric"] for r in cfg["regressions"] if vals.get(r["metric"]) is None}), "regressions": bad, "recommend": pick, "recommend_why": pick_why,
           "gates": {"summary": post_gates.summarize([gate]), "warn": [c for c in gate["checks"] if c["status"] == "WARN"]}, "qc": {"technical_pass": qc["verdict"]["technical_pass"], "text": qc["verdict"]["text"],
           "fail": [c["name"] for c in qc["checks"] if c["status"] == "FAIL"]}, "steps": {k: [{q: s.get(q) for q in ("atom", "name", "status", "verdict", "reason_back")} for s in v if s["status"] != "skip"] for k, v in mx["steps"].items()},
           "automation": mx["automation"], "relations": mx["after"]["relations"], "listen": clips, "errors": errs, "timing_s": timing, "mix_notes": mx["notes"], "session": mx.get("session"), "layers": mx["layers"], "upgrade": up, **{k: mx[k] for k in ("tune_notes",) if k in mx},  # tune_notes：点名修音才有
           "status_ok": not errs and qc["verdict"]["technical_pass"], "seconds": round(time.perf_counter() - t0, 1)}
    return _write(res, d_mas)


def run_upgrade(project: Path, family: str, out: Path, say) -> dict:
    """先跑伴奏升级。缺工具、某一层失败都不拦：做成了哪些就用哪些，原因留在它自己的报告里。"""
    import instrument_upgrade as iu

    say("伴奏升级 …")
    args = [str(project), "--out", str(out), "--no-preview"] + (["--family", family] if family else [])
    rc = iu.main(args, log=say)
    f = out / "upgrade-layers.yaml"
    if rc not in (0, 1, 3) or not f.is_file():
        raise me.MixError(f"伴奏升级没有做成（退出码 {rc}），看上面的输出；不要它就去掉 --upgrade")
    rep = common.read_json(out / "upgrade-report.json", {}) or {}
    return {"manifest": str(f), "report": str(out / "upgrade-report.md"), "exit_code": rc, "steps": [{k: s.get(k) for k in ("id", "status", "why", "reason")} for s in rep.get("steps") or [] if s.get("status") not in ("not_triggered", "disabled")]}


def _write(res: dict, d: Path) -> dict:
    common.write_json(d / "post-report.json", res)
    (d / "post-report.md").write_text(render_md(res), encoding="utf-8", newline="\n")
    return {**res, "report": str(d / "post-report.md")}


def change_md(r: dict) -> list[str]:
    """“改了多少、改在哪”一节。只写大小和位置，不写哪版好。"""
    q, c = r.get("change") or {}, r["compare"]
    if not q:
        return []
    on, z, d = q.get("onset") or {}, q.get("zimtohrli") or {}, q.get("delta") or {}
    at = lambda s: f"{int(s // 60)}:{int(s % 60):02d}"  # noqa: E731
    spots = lambda rows: "、".join(f"{at(w['start_s'])}–{at(w['end_s'])}" for w in rows)  # noqa: E731
    L = ["", "## 改了多少、改在哪", "", "这几个数只说重混版和原整曲版差多少，不说哪版好听。", ""]
    if q.get("distance") is not None:
        L.append(f"- 频谱距离 {q['distance']:g}（0 = 一样；和声道、差声道：{'、'.join(f'{v:g}' for v in q['channels'].values())}）。平均每个听觉频带差 {q['log_db']:g} dB。差得最多的三段：{spots(q['top'])}。对照：1 kHz 提 1 dB 约 0.06，转成 320k MP3 约 0.11，转成 128k 约 0.5。")
    if on.get("corr") is not None:
        # ±0.3 只决定用哪句话说，不判好坏（status: assumption）
        say = "鼓头被带走了一些，听一下鼓还有没有劲" if on["corr"] > 0.3 else "起音反而被抬了，或者拿走的主要是起音以外的部分" if on["corr"] < -0.3 else "改动和鼓头没有明显关系"
        more = on.get("extra_loss_db")
        L.append(f"- 起音相关 {on['corr']:+g}：{say}。" + ("" if more is None else f"起音那些时刻比别处{'多出' if more < 0 else '多掉'} {abs(more):g} dB。"))
    if z.get("distance") is not None:
        L.append(f"- 听感距离（Zimtohrli {z['version']}）{z['distance']:g}（0 = 听不出差别；左、右、和、差四路里最大的一路）。差得最多的三段：{spots(z['top'])}。")
    elif z.get("why"):
        L.append(f"- 听感距离：{z['why']}。")
    if d:
        L.append(f"- 想听动了什么：`listen/{d['file']}`，是两版对齐、等响以后相减剩下的，比原曲低 {-(d['below_original_db'] or 0):g} dB，没有放大。拿走的和加进去的都在里面。（等响后的残差 {c.get('null_residual_db')} dB）")
    return L


def render_md(r: dict) -> str:
    c = lambda v: "—" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v)  # noqa: E731
    L = [f"# 后期报告：{r['name']}", "", f"- 生成 {r['created']}；流派族 {r['family']}；做法 {r['mode']}；用时 {r['seconds']} 秒", f"- 原整曲版：`{r['original']}`"]
    if not r["remix"]:
        return "\n".join(L + [f"- 技术验收：{r['qc']['text']}"] + [f"- {n}" for n in r["notes"]] + ["", f"闸门：{r['gates']['summary']}"]) + "\n"
    L += [f"- 重混版：`{r['remix']}`", f"- **推荐：{'原整曲版' if r['recommend'] == 'original' else '听完再定'}**。{r['recommend_why']}", f"- 重混版技术验收：{r['qc']['text']}"]
    L += [f"- {n}" for n in [*r["notes"], *r["mix_notes"]]]
    L += ["", "## 倒退（等响以后，重混版减原整曲版）", ""]
    L += [f"- {'重' if b['weight'] == 'hard' else '轻'}：{b['what']}" + (f"（{b['metric']} {b['value']:g} {b['unit']}，线是 {b['op']} {b['limit']:g}；{b['source']}）" if b["value"] is not None else "") + (f"。可以试：{b['fix']}" if b.get("fix") else "") for b in r["regressions"]] or ["没有越线的。"]
    if r["not_measured"]:
        L.append(f"- 没量到、没判的：{'、'.join(r['not_measured'])}")
    L += ["", "## 两版母带的数", "", "两版先调到等响，所以响度一行只说明原来差多少。", "", "| 指标 | 原整曲版 | 重混版 | 单位 |", "|---|---|---|---|"]
    for k in TABLE:
        d = pm.METRICS.get(k)
        if d and (r["before"].get(k) is not None or r["after"].get(k) is not None):
            L.append(f"| {d.meaning}（{k}） | {c(r['before'].get(k))} | {c(r['after'].get(k))} | {d.unit} |")
    L += change_md(r)
    L += ["", "## 混音里的关系", "", "| 指标 | 处理前 | 处理后 |", "|---|---|---|"]
    L += [f"| {me.rel_name(k)}（{k}） | {c(v['before'])} | {c(v['after'])} |" for k, v in r["relations"].items() if v["before"] is not None]
    L += ["", "## 每条轨做了什么", ""]
    for k, rows in r["steps"].items():
        ran = [s["name"] for s in rows if s["status"] in ("run", "halved")]
        back = [f"{s['name']}（{s['reason_back']}）" for s in rows if s["status"] in ("bypassed", "reverted", "chain-reverted")]
        if ran or back:
            L.append(f"- {me.BUS_ZH.get(k, {'mixbus': '混音总线', 'returns': '返回'}.get(k, k))}：{'、'.join(ran) or '没有留下的'}" + (f"。退回：{'；'.join(back)}" if back else ""))
    L += [f"- 段落推子 {a['atom']}：{a['target']}，{'、'.join(s['name'] + ' ' + format(s['value'], '+g') for s in a['spans'])}（{vc.ZH.get(a.get('status'), a.get('status'))}，{a.get('result', '')}）" for a in r["automation"]]
    if r.get("tune_notes"):
        L += mix_tune.lines(r["tune_notes"], r["plan"], "sp.py post")
    L += [f"\n参数和每一步的前后数在 `{r['mix_report']}`。", "", "## 听题", "", "片段在 `listen/`，已经调到等响。先听先答，再看 `ab-key.json`。", ""]
    for q in r["listen"]:
        m = lambda t: f"{int(t // 60)}:{t % 60:04.1f}"  # noqa: E731
        L += [f"{q['n']}. {q['question']}：听 `{q['files'][0]}` 和 `{q['files'][1]}`（原曲 {m(q['start_s'])}–{m(q['end_s'])}，{q['section']}）"] + [f"   - {'ABC'[i]}. {o}" for i, o in enumerate(q["options"])]
    L += ["", "## 怎么用、怎么退回", "", "- 现在什么都没换：交付包里的主版本还是原来那份，两版母带都在。",
          f"- 听完想用重混版：`sp.py finish {r['name']} --promote post --choice \"你的原话\"`。换上去的就是听过的这一份，会记下是谁、什么时候选的，原来那份留在 01_final_music/original_master/。",
          f"- 想退回：`sp.py finish {r['name']} --promote original --choice \"你的原话\"`；或者重跑 `sp.py finish {r['name']}`，主版本就是原整曲版。",
          f"- 想改混音：改 `{r['plan']}`，再跑 `sp.py post {r['name']} --plan <改过的文件>`。先把它拷到别处，重跑会覆盖。", "", "阈值都是待确认假设，写在 references/post/。"]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py post", description="后期总流程：分轨处理、混音、母带、闸门，再和原整曲直接母带版等响对比；两版都留，不替换已有交付件")
    ap.add_argument("project")
    ap.add_argument("--family", help="流派族；不写就按项目的流派模板")
    ap.add_argument("--genre", help="流派模板 id，定母带和验收的数；不写就用项目的")
    ap.add_argument("--reference", action="append", help="参考曲目音频，或存好的 .mgprofile，可以重复写几次给几首：两版母带都向它对标（Matchering，按歌自己的采样率做；没装新引擎 .venv-mg 时只有 44.1 kHz 的歌能做）")
    ap.add_argument("--match-reference", help="参考曲目音频：两版母带都用本机的匹配 EQ 向它的频谱靠一半、单点不超过 2 dB，只对音色")
    ap.add_argument("--mode", choices=MODES, help="anchor = 原整曲加差值（默认）；rebuild = 全部从分轨重混；master-only = 只做母带")
    ap.add_argument("--plan", help="改过的 mix-plan.yaml（做法写在里面的 mode）")
    ap.add_argument("--mix", help="指定整曲文件；不写就用选定的 take")
    ap.add_argument("--want", default="", help="点名要做的后期原子，逗号分开")
    ap.add_argument("--skip", default="", help="点名不做的后期原子，逗号分开；'SPC.*' 是全部空间原子（混响和延迟都不要）")
    ap.add_argument("--light-comp", action="store_true", help="少压缩：六个层层叠加的压缩（乐器、总线、混音总线）不自动做，底噪抬得少、限幅压得少；--want 点名的照做")
    ap.add_argument("--upgrade", action="store_true", help="先跑伴奏升级（sp.py upgrade），做好的层接进混音；3 分钟的歌多花约 4 分钟")
    ap.add_argument("--layers", help="伴奏升级的层：auto（默认，有就用）、none（不用），或清单的路径")
    mix_tune.options(ap)  # --notes-table、--melody、--tune-vote、--key
    ap.add_argument("--session", action="store_true", help="另外写一份 REAPER 工程的计划")
    ap.add_argument("--out", help="输出目录；不写就写进项目的 06_mix/post 和 07_master/post")
    ap.add_argument("--dry-run", action="store_true", help="只量、只写混音计划")
    ap.add_argument("--json", action="store_true", help="把报告打印成 JSON")
    a = ap.parse_args(argv)
    say = (lambda s: print(s, file=sys.stderr)) if a.json else print
    ids = pa.id_list  # 认 SPC.* 这种写法
    try:
        mode = a.mode or "anchor"
        if a.plan:
            if a.mode:
                raise me.MixError("用 --plan 时做法写在计划的 mode 里，不要再写 --mode")
            import yaml
            mode = (yaml.safe_load(Path(a.plan).read_text(encoding="utf-8-sig")) or {}).get("mode") or "anchor"
        for p in [*(a.reference or []), *([a.match_reference] if a.match_reference else [])]:
            if not Path(p).is_file():
                raise me.MixError(f"找不到参考曲: {p}")
        if a.upgrade and a.layers:
            raise me.MixError("--upgrade 会用它自己做的清单，不要再写 --layers")
        if a.upgrade and a.plan:
            raise me.MixError("改过的计划里写着用哪些层，不能和 --upgrade 一起用")
        r = run(a.project, upgrade=a.upgrade, layers=a.layers, mode=mode, family=a.family, plan=Path(a.plan) if a.plan else None, out=Path(a.out) if a.out else None, want=ids(a.want), skip=ids(a.skip), session=a.session, dry_run=a.dry_run, mix=a.mix, genre_id=a.genre, reference=[Path(p) for p in a.reference] if a.reference else None, log=say, match_reference=Path(a.match_reference) if a.match_reference else None, light=a.light_comp, **mix_tune.given(a))
    except (me.MixError, vc.VocalError, pa.PostAtomError, FileNotFoundError, mix_tune.TuneError) as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    except SystemExit as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({k: v for k, v in r.items() if not k.startswith("_")}, ensure_ascii=False, indent=1, default=float))
        return 0 if r.get("dry_run") or r["status_ok"] else 1
    if r.get("dry_run"):
        say(f"计划写到 {r['plan']}；做法建议 {r['anchor']['recommend']}（{r['seconds']} 秒，没有处理）")
        for n in [*r.get("notes", []), *([f"主唱逐音修音：{mix_tune.brief(r['tune_notes'])}"] if r.get("tune_notes") else [])]:
            say("  注意：" + n)
        return 0
    say(f"推荐：{'原整曲版' if r['recommend'] == 'original' else '听完再定'}。{r['recommend_why']}")
    for b in r["regressions"]:
        say(f"  倒退：{b['what']}" + (f"（{b['value']:g} {b['unit']}）" if b["value"] is not None else "") + (f"。可以试：{b['fix']}" if b.get("fix") else ""))
    for e in r.get("errors") or []:
        print("出错：" + e, file=sys.stderr)
    say(f"报告：{r['report']}（{r['seconds']} 秒）")
    return 0 if r["status_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
