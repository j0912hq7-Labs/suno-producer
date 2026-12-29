"""mix_engine.py — 用 Suno 分轨做混音：标准化、写计划、逐步处理、出母带前混音（后期层，2026-12-22）。

用法
  sp.py mix <项目 | 分轨目录> [--mix 整曲.wav] [--family 族] [--mode anchor|rebuild] [--plan mix-plan.yaml] [--write-plan-only]
            [--want 原子,…] [--skip 原子,…] [--no-auto] [--layers auto|none|清单] [--out 目录] [--session] [--json]
            [--notes-table 逐音表.csv] [--melody 旋律.mid] [--tune-vote] [--key "G major"]

两种做法
  anchor（默认）  以 Suno 原整曲为底，只把“处理后的分轨 − 原来的分轨”叠上去。什么都没做时逐样本等于原整曲。
                  分轨相加不等于整曲的那部分（整曲里有、分轨里没有的声音）留在原处。前提是分轨和整曲对得齐，报告会量。
  rebuild         全部从分轨重新混。能改得更多，但分轨相加本来就和整曲不完全一样，差多少写在报告里。

步骤
  1 读分轨和整曲，量时间差和极性，差了先挪（只挪整数样本）
  2 量每条轨、轨和轨、轨和整曲，写 mix-plan.yaml：每条轨要做哪些、依据哪个数、阈值和出处。可以改了再用 --plan 跑
  3 每条轨的链（references/post/chains）→ 加上伴奏升级的层（sp.py upgrade 写的 06_mix/upgrade/upgrade-layers.yaml，有就用，--layers none 不用）→ 时间轴手法（计划里的 moves）→ 电平、闪避、声像 → 段落推子 → 总线 → 混响和延迟返回
    → 混音总线 → 预留电平。每一步都验收，没过就退回（引擎在 vocal_chain.py）
  4 写文件和报告

输出（默认 <项目>/06_mix/post/ 或 <分轨目录>/mix-out/；32-bit float，采样率不变，原件不动）
  mix_premaster.wav            母带前混音，给 sp.py master 用
  instrumental.wav、instrumental_with_bgv.wav、acapella.wav   由处理后的分轨和返回相加（两种做法都一样）
  buses/<总线>.wav、buses/reverb.wav、buses/delay.wav
  mix-plan.yaml、mix-report.json、mix-report.md；加 --session 时还有 session/（session-plan.json 和要放进工程的音频）
  tune-notes.csv               点名修音（--want VOC.tune.notes）时才有：主唱每个音修不修、修多少。改完用 --notes-table 再跑（见 mix_tune.py）

退出码  0 完成；1 有步骤出错或输出不对；2 参数、计划或输入有误。
阈值在 references/post/（targets、atoms、mix-defaults.yaml），都是待确认假设。

参考  叠差值的做法即“null test 加回去”，自写；最小二乘合成增益用互谱正规方程，教科书公式；其余见 post_measure、post_atoms、fx_*。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.signal import butter, sosfilt

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import fx_base  # noqa: E402
import fx_registry  # noqa: E402
import mix_tune  # noqa: E402
import post_atoms as pa  # noqa: E402
import post_measure as pm  # noqa: E402
import tune_ref  # noqa: E402
import tune_table as tt  # noqa: E402
import vocal_chain as vc  # noqa: E402
from form_audit import section_kind  # noqa: E402
from fx_base import db2lin  # noqa: E402


def db2lin_a(db) -> np.ndarray:
    """整条曲线的 dB 转倍数（fx_base.db2lin 只收一个数）。"""
    return 10.0 ** (np.asarray(db, dtype=np.float64) / 20.0)


VERSION = 1
PLAN_SCHEMA = "suno-mix-plan/1"
MODES = ("anchor", "rebuild")
BUSES = ("vocal_bus", "drum_bus", "bass_bus", "music_bus")
BUS_ZH = {"vocal_bus": "人声总线", "drum_bus": "鼓总线", "bass_bus": "低频总线", "music_bus": "乐器总线"}
VOCAL_TRACKS = ("lead_vocals", "backing_vocals", "harmony")
# 这些原子没有适配器，由这个引擎自己做
ENGINE_ATOMS = {"PRE.group.shared": "编组", "MIX.auto.section-arc": "段落推子", "VOC.level.section": "段落推子", "BUS.auto.vocal-section-yield": "段落推子", "BUS.auto.chorus-lift": "段落推子", "BUS.auto.width-lift": "段落宽度",
                "BUS.auto.effects-ride": "返回的段落电平", "BUS.auto.solo-lift": "段落推子", "BUS.pan.layout": "声像", "VOC.pan.stack": "展宽", "PRE.balance.center": "左右增益",
                "MIX.strategy.delta": "--mode anchor", "MIX.strategy.side-by-side": "sp.py post 会写一份原整曲母带", "SPC.echo.throw": "自动找句尾"}
TOP = {"schema", "name", "created", "family", "mode", "notes", "inputs", "alignment", "anchor", "groups", "tracks", "buses", "automation", "moves", "returns", "harmony", "mixbus", "local_post", "want", "skip", "auto", "layers", "tune"}
WORKERS = 7


def skip_ids(want, skip, auto: bool, lib: dict) -> set:
    """不做的原子。auto 关着的时候，除了点名的全都不自动做，只剩计划里手写的推子、声像、手法。"""
    return set(skip) if auto else (set(lib["atoms"]) - set(want)) | set(skip)


class MixError(ValueError):
    """参数、计划或输入有误（退出码 2）。"""


# ====================================================================== 读
def load_song(target: str, mix: str | None = None, family: str | None = None) -> dict:
    """读分轨、整曲和项目信息。分轨都补到一样长；采样率不一致直接报错，不重采样。"""
    p = Path(target)
    project = None
    if p.is_dir() and not (p / "project.json").is_file() and not (p / "05_stems").is_dir():
        stems_dir, name = p, p.resolve().name
    else:
        project = common.resolve_project(target)
        stems_dir, name = project / "05_stems", project.name
    if not stems_dir.is_dir():
        raise MixError(f"没有分轨目录: {stems_dir}")
    pj = (common.read_json(project / "project.json", {}) or {}) if project else {}
    if mix:
        mp = Path(mix)
    elif project:
        from stems_build import _resolve_ref_take
        mp = _resolve_ref_take(project, pj.get("selected_take") or pj.get("last_take"))
    else:
        mp = None
    if mp is not None and not Path(mp).is_file():
        raise MixError(f"找不到整曲: {mp}")
    with ThreadPoolExecutor(2) as ex:
        a, b = ex.submit(pm.load_parts, stems_dir), ex.submit(pm._load_mix, Path(mp)) if mp else None
        (tracks, inputs, notes), got = a.result(), b.result() if b else None
    if not tracks:
        raise MixError(f"{stems_dir} 里没有认得出角色的分轨")
    rates = {r for _, r in tracks.values()} | ({got[0][1]} if got else set())
    if len(rates) != 1:
        raise MixError(f"采样率不一致 {sorted(rates)}：不重采样，先确认来源。分轨是 sp.py separate 出的，重分一次就行（2026-12-28 起默认输出源采样率）")
    sr = rates.pop()
    n = max(max(x.shape[0] for x, _ in tracks.values()), got[0][0].shape[0] if got else 0)
    f32 = lambda x: vc._pad(common.ensure_stereo(np.asarray(x)).astype(np.float32), n)  # noqa: E731
    song = {"name": name, "project": project, "sr": sr, "stems": {k: f32(x) for k, (x, _) in tracks.items()}, "mix": None, "mix_len": n, "mix_path": None, "inputs": inputs, "notes": notes,
            "sections": [], "bpm": None, "key": None, "key_from": "没给调", "family": family or (pm.family_for(pj.get("genre_template")) if project else "default"), "genre": pj.get("genre_template"),
            "local_md": None, "lens": {k: x.shape[0] for k, (x, _) in tracks.items()}}  # lens：分轨文件各自多长，逐音表认人声用
    if got:
        song.update(mix=f32(got[0][0]), mix_len=got[0][0].shape[0], mix_path=Path(mp))
        inputs.append(got[1])
    if project:
        from form_audit import declared_info, load_sections
        song["sections"], _, flags = load_sections(project, None, song["mix_len"] / sr)
        song["bpm"] = declared_info(project)["bpm"]
        song["key"], song["key_from"] = vc.project_key(project, song["mix_len"] / sr)  # 秒数
        notes += flags
        lp = project / "02_brief" / "local-post.md"
        song["local_md"] = lp if lp.is_file() else None
    if song["family"] not in pm.families():
        raise MixError(f"没有这个流派族: {song['family']}（可用: {'、'.join(pm.families())}）")
    return song


def chain_role(track: str, family: str) -> str | None:
    """ingest 的轨名对应哪条链。伴奏整轨没有链。"""
    if track == "lead_vocals":
        return "rap_vocal" if family == "rap" else track
    for r, d in pa.load_library()["schema"]["roles"].items():
        if r != "rap_vocal" and d.get("kind") in (None, "stem", "track", "role") and track in (d.get("measure_as") or []) and r not in ("returns", "mixbus", "master"):
            return r
    return None


def standardize(song: dict, cfg: dict) -> dict:
    """时间和极性：整体平移、单轨翻转。只在和整曲的相关够高、量得准的时候动。改的是内存里的声音，原件不动。"""
    info = {"stems_lag_samples": None, "stems_corr": None, "shifted": 0, "flipped": []}
    if song["mix"] is None:
        return info
    sr, lim = song["sr"], vc.val(cfg, "engine", "align_ms")
    mono = {k: v.mean(axis=1, dtype=np.float64) for k, v in song["stems"].items()}
    m = song["mix"].mean(axis=1, dtype=np.float64)
    xc = pm._xcorr(sum(mono.values()), m, sr, 60.0)
    if xc is None:
        return info
    lag, pk = xc[0], xc[1]
    # 低频重的歌，错开 1–3 个样本时整条互相关几乎不掉，会被当成零延时；叠差值时高频却已经对不上。只看 2 kHz 以上再核一次
    hp = lambda v: sosfilt(butter(4, 2000, "highpass", fs=sr, output="sos"), v)  # noqa: E731
    d0 = int(round(lag))
    fine = pm._xcorr(hp(pm._shift(sum(mono.values())[:, None], d0)[:, 0]), hp(m), sr, 0.25)
    if fine is not None and abs(fine[1]) >= 0.3:
        lag = d0 + fine[0]
    info.update(stems_lag_samples=lag, stems_corr=pm._r(pk, 3), stems_lag_ms=pm._r(lag / sr * 1000, 3))
    d, need = int(round(lag)), vc.val(cfg, "anchor", "min_corr")
    # 有一条轨反相时，相加的相关会被它拉低。所以先假设差的就是这么多，逐轨看正反，再用翻好的那些轨核对相关
    at = {k: pm._shift(v[:, None], d)[:, 0] for k, v in mono.items()} if d else mono
    flip = []
    for k, v in at.items():
        x2 = pm._xcorr(v, m, sr, 1.0)
        if x2 is not None and x2[1] < -0.1 and abs(x2[0]) <= 2:
            flip.append(k)
    fixed = pm._xcorr(sum(-v if k in flip else v for k, v in at.items()), m, sr, 5.0)
    pk2 = fixed[2] if fixed is not None else 0.0
    good = pk2 >= need
    # 相关够高时量出来的整数样本差是真的，差一个样本也挪：叠差值时差半毫秒就会梳状；相关低时量到的位置不可信，只报告
    if d and good:
        song["stems"] = {k: pm._shift(v, d) for k, v in song["stems"].items()}
        info["shifted"] = d
        song["notes"].append(f"分轨比整曲{'早' if d < 0 else '晚'} {abs(d)} 个样本（{abs(d) / sr * 1000:.2f} ms），已经整体挪齐")
    elif abs(lag) / sr * 1000 > lim:
        song["notes"].append(f"分轨和整曲看着差 {lag / sr * 1000:.1f} ms，但相关只有 {pk:.2f}，量不准，没有挪")
    for k in flip if good else []:
        song["stems"][k] = -song["stems"][k]
        info["flipped"].append(k)
        song["notes"].append(f"{k} 和整曲极性相反，已经翻过来")
    if good:
        info["stems_corr"] = pm._r(pk2, 3)
    return info


# ====================================================================== 量
def measure_song(song: dict, log=None) -> dict:
    """和 sp.py measure 同一份报告，只是把“分轨之间”和单轨一起并行跑。"""
    say = log or (lambda s: None)
    t0, sr, fam = time.perf_counter(), song["sr"], song["family"]
    targets = pm.load_targets(fam)
    rep: dict = {"tool": "sp.py measure", "script": "post_measure.py", "version": pm.VERSION, "created": common.now_iso(), "name": song["name"], "family": fam, "inputs": song["inputs"],
                 "tracks": {}, "mix": None, "relations": None, "timing_s": {}, "notes": list(song["notes"])}
    tracks = {k: (v, sr) for k, v in song["stems"].items()}
    # 整曲放第一个：它最慢
    jobs = ([("mix", song["mix"][: song["mix_len"]])] if song["mix"] is not None else []) + [(k, v) for k, v in song["stems"].items()]
    with ThreadPoolExecutor(WORKERS + 1) as ex:
        rel = ex.submit(pm.measure_mix, tracks, (song["mix"], sr) if song["mix"] is not None else None, None, song["sections"]) if len(tracks) >= 2 or song["mix"] is not None else None
        for (k, _), r in zip(jobs, ex.map(lambda j: pm.measure_track(j[1], sr, j[0], song["sections"], targets), jobs)):
            if k == "mix":
                rep["mix"] = r
            else:
                rep["tracks"][k] = r
        rep["relations"] = rel.result() if rel else None
    if rep["relations"]:
        rep["notes"] += rep["relations"]["notes"]
    rep["triggers"] = pm.evaluate(rep, targets)
    rep["timing_s"]["total"] = round(time.perf_counter() - t0, 2)
    say(f"测量 {rep['timing_s']['total']} 秒")
    return rep


def mix_fit(song: dict, cfg: dict) -> dict:
    """每条分轨在原整曲里的实际增益：整曲 ≈ Σ g·分轨，用互谱解最小二乘。

    g 接近 1 = 原样在整曲里；接近 0 = 整曲里没有它，或者它的声音已经在别的分轨里了（Suno 的“和声”轨常常是主唱轨里已有的声音又给了一份）。
    后一种照单全加就会叠两遍。去掉以后分轨相加离整曲更近的，记进 duplicate。"""
    out: dict = {"mix_gain": {}, "duplicate": [], "sum_error_db": {}, "explained": None}
    if song["mix"] is None or len(song["stems"]) < 2:
        return out
    a, names, sr = cfg["anchor"], list(song["stems"]), song["sr"]
    f, C, _, _ = pm._cross_spectra([song["stems"][k].mean(axis=1) for k in names] + [song["mix"].mean(axis=1)], sr)
    N, u = len(names), (f >= 40) & (f < min(16000, sr / 2))
    A, b, T = C[u][:, :N, :N].real.sum(0), C[u][:, :N, N].real.sum(0), float(C[u][:, N, N].real.sum())
    E = np.diag(A)
    if T <= 0 or E.max() <= 0:
        return out
    err = lambda v: 10 * np.log10(max((T - 2 * v @ b + v @ A @ v) / T, 1e-12))  # noqa: E731

    def solve(on):
        i = np.flatnonzero(on)
        g = np.zeros(N)
        g[i] = np.linalg.solve(A[np.ix_(i, i)] + np.eye(i.size) * 1e-6 * E.max(), b[i])
        return g

    on = np.ones(N)
    out["sum_error_db"]["all"] = pm._r(err(on), 1)
    while on.sum() > 1:
        g = solve(on)
        cand = [i for i in np.flatnonzero(on) if g[i] < vc.val(a, "gain_low")]
        gain = {}
        for i in cand:
            q = on.copy()
            q[i] = 0
            gain[i] = err(on) - err(q)
        best = max(gain, key=gain.get, default=None)
        if best is None or gain[best] < vc.val(a, "duplicate_gain_db"):
            break
        on[best] = 0
        out["duplicate"].append({"track": names[best], "mix_gain": pm._r(g[best], 3), "error_drop_db": pm._r(gain[best], 1)})
    g = solve(on)
    out["sum_error_db"]["used"], out["sum_error_db"]["fitted"] = pm._r(err(on), 1), pm._r(err(g), 1)
    out["explained"] = pm._r(1 - 10 ** (err(g) / 10), 3)
    # 能量不到最响那条 −45 dB 的轨，解出来的增益不可信，不写
    out["mix_gain"] = {k: pm._r(v, 3) if e > E.max() * 10 ** -4.5 and w else None for k, v, e, w in zip(names, g, E, on)}
    return out


def low_gain(fit: dict, cfg: dict) -> list[str]:
    """整曲里几乎没有、或者对不上的轨：anchor 时不处理。"""
    return [k for k, v in fit["mix_gain"].items() if v is None or v < vc.val(cfg["anchor"], "gain_low")]


def drop_unused(song: dict, names) -> None:
    """不用的分轨挪到一边：后面量关系、相加都不算它。"""
    song.setdefault("unused", {})
    for k in names:
        if k in song["stems"]:
            song["unused"][k] = song["stems"].pop(k)


def attach_layers(song: dict, arg: str | None, align: dict, picks: dict | None = None, excluded=()) -> dict:
    """把 sp.py upgrade 写的清单接进来：replacements 代替读到的分轨，layers 直接加进这条轨，后面的测量和处理看到的都是加好的声音。
    层是对着原分轨做的（低音层的相位尤其是），等本轨翻过极性、切过低频再加就会抵消，所以在最前面加。

    arg      None 或 auto = 项目里有 06_mix/upgrade/upgrade-layers.yaml 就用；none = 不用；别的当清单的路径
    picks    {层的 id: 计划里的那一行}，来自改过的计划。没给时只用起音对过的层，没对过的要听过以后在计划里打开
    excluded anchor 时不处理的轨：层也不加，混音、伴奏才是同一种声音
    自动用时清单过期、读不了只写提醒；点名的清单有问题就报错。全部读完、核对完才动分轨，中途出错等于没接。
    原来的分轨留在 song["orig"]，anchor 叠差值时要减的是它。"""
    import yaml

    auto, none = arg in (None, "", "auto"), {"file": None, "use": False, "items": []}
    song["orig"], song["layer_skip"] = dict(song["stems"]), {}
    if arg == "none":
        return none
    if auto:
        f = song["project"] / "06_mix" / "upgrade" / "upgrade-layers.yaml" if song["project"] else None
        if f is None or not f.is_file():
            return none
    else:
        f = Path(arg)
        f = f / "upgrade-layers.yaml" if f.is_dir() else f

    def no(text: str) -> dict:
        if not auto:
            raise MixError(f"伴奏升级的清单：{text}")
        song["notes"].append(f"有伴奏升级的清单，没有用：{text}")
        return none

    try:
        man = yaml.safe_load(f.read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as e:
        return no(f"读不了 {f}：{e}")
    if not isinstance(man, dict) or not isinstance(man.get("layers"), list) or not isinstance(man.get("replacements"), list):
        return no(f"{f} 不是 sp.py upgrade 写的格式")
    rows = [{**r, "id": f"{r.get('role')}-repair", "kind": "replace"} for r in man["replacements"]] + [{**r, "kind": "layer"} for r in man["layers"]]
    now, was = {i["role"]: i["sha256"] for i in song["inputs"]}, man.get("base_sha256") or {}
    old = sorted({str(r.get("role")) for r in rows if was.get(r.get("role")) and was[r["role"]] != now.get(r["role"])})
    if old:
        return no(f"{'、'.join(old)} 的分轨和做这些层时不是同一个文件，重跑 sp.py upgrade")
    if rows and not was:
        song["notes"].append("伴奏升级的清单里没有写原分轨的 sha256，没法核对是不是同一套分轨")
    items, sr, n = [], song["sr"], next(iter(song["stems"].values())).shape[0]
    new, add, done = {}, {}, {}
    for r in rows:
        k, it = str(r.get("role")), {"id": r.get("id"), "kind": r["kind"], "role": r.get("role"), "file": r.get("file"), "gain_db": r.get("gain_db") or 0.0, "use": True, "why": ""}
        if r.get("skip_atoms"):
            it["skip_atoms"] = list(r["skip_atoms"])
        items.append(it)
        if picks is not None:
            mine = picks.get(it["id"]) or {}
            it.update(use=bool(mine.get("use")), why="计划里写的" if mine else "计划里没有这一项", gain_db=mine.get("gain_db", it["gain_db"]))
        elif r["kind"] == "layer" and not r.get("align_checked", False):
            it.update(use=False, why="起音没有对过，要先听 06_mix/upgrade/preview；确认能用就在计划的 layers 里把它的 use 改成 true")
        if k not in song["stems"]:
            it.update(use=False, why="这条轨没有用" if k in song.get("unused", {}) else "没有这条分轨")
        elif k in excluded:
            it.update(use=False, why="这条轨在整曲里太小声，或者和分轨对不上，anchor 时不处理，层也不加；要用就把计划的 mode 改成 rebuild，再把这里的 use 改成 true")
        if not it["use"]:
            continue
        p = f.parent / str(r.get("file"))
        if not p.is_file():
            return no(f"找不到 {p}")
        if r.get("sha256") and common.sha256_file(p) != r["sha256"]:
            if picks is None:
                it.update(use=False, why="做完以后文件被改过，没有用；重跑 sp.py upgrade，或者确认要用改过的，把这里的 use 改成 true")
                continue
            song["notes"].append(f"{p.name} 和清单里记的不是同一份（做完以后被改过），计划里点名要用，照现在的用")
        y, rate = common.read_audio(p)
        y = common.ensure_stereo(np.asarray(y)).astype(np.float32)
        if rate != sr or y.shape[0] > n:
            return no(f"{p.name} 是 {rate} Hz、{y.shape[0]} 个样本，和分轨（{sr} Hz、{n} 个样本）对不上")
        y = vc._pad(y, n)
        if align.get("shifted"):
            y = pm._shift(y, align["shifted"])
        y = (y * (db2lin(it["gain_db"]) * (-1.0 if k in (align.get("flipped") or []) else 1.0))).astype(np.float32)
        if r["kind"] == "replace":
            new[k] = y
        else:
            add[k] = add[k] + y if k in add else y
            done.setdefault(k, set()).update(r.get("skip_atoms") or [])
    for k in {**new, **add}:
        x = new.get(k, song["stems"][k])
        song["stems"][k] = (x + add[k]).astype(np.float32) if k in add else x
    song["layer_skip"] = done
    used = [i["id"] for i in items if i["use"]]
    if used:
        song["notes"].append(f"用了伴奏升级的 {len(used)} 项：{'、'.join(used)}（清单 {f}；--layers none 不用）")
    left = [i["id"] for i in items if not i["use"]]
    if left:
        song["notes"].append(f"伴奏升级里没有用的：{'、'.join(left)}，原因见计划的 layers")
    return {"file": str(f), "use": True, "items": items}


def anchor_check(song: dict, rep: dict | None, align: dict, fit: dict, cfg: dict) -> dict:
    """这首歌能不能用“原整曲加差值”的做法。"""
    out: dict = {"usable": False, "why": [], "recommend": "rebuild", **fit, "skip_tracks": [], "scaled_tracks": {}}
    if song["mix"] is None:
        out["why"].append("没有整曲")
        return out
    a, corr, lag = cfg["anchor"], align.get("stems_corr"), align.get("stems_lag_samples")
    rest = abs((lag or 0.0) - align.get("shifted", 0)) / song["sr"] * 1000
    ch = ((rep or {}).get("relations") or {}).get("metrics", {}).get("stems_chroma_corr")
    out.update(corr=corr, rest_lag_ms=pm._r(rest, 3), chroma=ch)
    if corr is None or corr < vc.val(a, "min_corr"):
        out["why"].append(f"分轨相加和整曲的波形相关 {corr}，低于 {vc.val(a, 'min_corr'):g}")
    if rest > vc.val(a, "max_lag_ms"):
        out["why"].append(f"挪齐以后还差 {rest:.2f} ms，叠差值会梳状")
    out["skip_tracks"] = low_gain(fit, cfg)
    # 离 1 很近的当 1（原样在整曲里），其余按实测增益叠差值：按 1 叠，减掉的那一份就和整曲里的不一样大，会剩一层原来的声音
    out["scaled_tracks"] = {k: min(v, vc.val(a, "gain_max")) for k, v in out["mix_gain"].items() if k not in out["skip_tracks"] and abs(v - 1) > vc.val(a, "gain_snap")}
    out["usable"] = not out["why"]
    out["recommend"] = "anchor" if out["usable"] else "master-only" if ch is not None and ch < 0.3 else "rebuild"
    return out


# ====================================================================== 计划
def _is_late(aid: str, cfg: dict) -> bool:
    return any(re.search(p, aid) for p in cfg["engine"]["late_atoms"]) and not aid.startswith(("PRE.", "MIX."))


def _step_row(st: dict, lib: dict, late: bool, named: bool = False) -> dict:
    a = lib["atoms"][st["atom"]]
    row = {"atom": st["atom"], "name": st["name"], "status": st["status"]}
    if late and st["status"] == "run":
        row["status"] = "recheck"       # 电平和闪避等前面都做完了再按当时的数决定
    if named and row["status"] == "recheck":
        row["named"] = True             # 点名的：重新量的时候不看触发条件
    if st.get("preset"):
        row["preset"] = st["preset"]
    if row["status"] == "run":
        row["params"] = st["params"]
        if st.get("notes"):
            row["notes"] = st["notes"]
    row["why"] = st["reason"]
    if st["status"] in ("run", "recheck", "manual"):
        row["source"] = a.get("source")
        if st["atom"] in ENGINE_ATOMS:
            row["status"], row["how"] = "engine", ENGINE_ATOMS[st["atom"]]
        elif st["status"] == "manual":
            row["how"] = a.get("tool")
    return row


def _with_want(ch: dict, want: set, lib: dict) -> dict:
    """点名要的、链里没有但适合这个角色的原子，插到还原电平之前。"""
    have = {s["atom"] for s in ch["steps"]}
    add = [{"atom": w} for w in sorted(want) if w not in have and lib["atoms"][w]["adapter"] != "none" and ch["role"] in pa.roles_of(lib["schema"], lib["atoms"][w]["roles"])]
    if add:
        i = next((i for i, s in enumerate(ch["steps"]) if s["atom"] == "PRE.gain.restore-level"), len(ch["steps"]))
        ch["steps"][i:i] = add
    return ch


def track_flat(rep: dict, role: str, track: str) -> dict:
    return pa.metrics_for(rep, role, track=track)


# 多一个 named：点名跳过的原子，给发送用。skip 在 --no-auto 时是“没点名的全部”，不能拿来关手写的发送
def plan_track(track: str, song: dict, rep: dict, cfg: dict, want: set, skip: set, group: str | None, named=()) -> dict:
    lib, fam = pa.load_library(), song["family"]
    role = chain_role(track, fam)
    if role is None:
        return {"id": track, "role": None, "use": True, "bus": "vocal_bus" if track in ("vocals", "acapella") else "music_bus", "gain_db": 0, "pan": 0, "width": 1, "steps": [], "sends": []}
    ch = _with_want(pa.load_chain(role, fam), want, lib)
    fl, ctx = track_flat(rep, role, track), _ctx(song)
    if (a4 := song.get("a4_hz") or tune_ref.A440) != tune_ref.A440:  # 整条偏多少是对着 440 量的，换成对着这首歌的标准音（mix_tune.base）
        fl["m"]["tuning_offset_cents"] = tune_ref.shifted(fl["m"].get("tuning_offset_cents"), a4)
    no = (skip | set(cfg["engine"]["never_auto"]) | {"VOC.tune.light", "VOC.tune.notes", "VOC.tune.global-offset", "VOC.tune.hard"} - want) & set(lib["atoms"])  # 加了 VOC.tune.notes
    steps = pa.resolve(ch, fl, fam, want=want & {s["atom"] for s in ch["steps"]}, context=ctx, skip_ids=no)
    rows = []
    for s in steps:
        r = _step_row(s, lib, _is_late(s["atom"], cfg), s["atom"] in want)
        if group and _is_late(s["atom"], cfg) and r["status"] in ("run", "recheck", "engine"):
            r.update(status="skip", why=f"和别的轨是同一个声音拆开的（{group}），不单独推；改在总线上一起推")
        rows.append(r)
    wet, aw = fl["m"].get("reverb_level_db"), cfg["returns"]["already_wet"]
    sends = []
    for s in pa.resolve_sends(ch, fl, ctx, skip_ids=named):
        row = {"to": s["to"], "level_db": s["level_db"], "use": s["run"], "why": s["reason"]}
        if s["run"] and s["to"] not in cfg["returns"]["delays"] and wet is not None and wet > aw["reverb_level_db"]:
            row["level_db"] += aw["extra_db"]
            row["why"] += f"；这条轨自带混响 {wet:g} dB，再减 {-aw['extra_db']:g} dB"
        sends.append(row)
    return {"id": track, "role": role, "use": True, "bus": ch["bus"] or "music_bus", "gain_db": 0, "pan": 0, "width": 1, "steps": rows, "sends": sends}


def _ctx(song: dict) -> dict:
    c = {"bpm": song["bpm"], "key": song["key"][0] if song["key"] else None, "scale": song["key"][1] if song["key"] else None}
    nj = song["project"] / "10_transcription" / "notes.json" if song.get("project") else None
    c["notes"] = str(nj) if nj is not None and nj.is_file() else None
    return {k: v for k, v in c.items() if v is not None}


def _groups(rep: dict) -> list[dict]:
    """shared_db 高的几条轨是同一个声音拆开的：编成一组。只编人声和人声、乐器和乐器。"""
    per = (rep.get("relations") or {}).get("per_stem") or {}
    out, seen = [], set()
    for k, v in per.items():
        o, s = v.get("shared_with"), v.get("shared_db")
        if o in per and s is not None and s > -10 and k not in seen and o not in seen and (k in VOCAL_TRACKS) == (o in VOCAL_TRACKS):
            out.append({"tracks": sorted([k, o]), "shared_db": s, "why": f"shared_db {s:g} > -10：两条轨里有一部分是同一个声音，只推一条会改变这个声音的音色和位置"})
            seen |= {k, o}
    return out


def local_post(song: dict) -> tuple[list[dict], list[dict]]:
    """02_brief/local-post.md 里的原子 → 后期原子；文件里有 ```yaml 的 moves 就一起带进来。都先不用（use: false）：那张单子说“Suno 没做出来时才补”。"""
    if not song["local_md"]:
        return [], []
    import yaml

    text = song["local_md"].read_text(encoding="utf-8-sig")
    rows = []
    for ln in text.splitlines():
        m = re.match(r"\s*\|\s*`([A-Z]\.[\w.\-]+)`\s*\|(.*)", ln)
        if not m:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        look = pa.for_atoms([m.group(1)])[0]
        post = [q["atom"] if isinstance(q, dict) else q for q in look.get("post") or []]
        rows.append({"id": m.group(1), "sections": cells[1] if len(cells) > 1 else "", "post": post, "stems": look.get("stems"), "how": look.get("how") or look.get("why_none") or "", "use": False})
    moves = []
    for blk in re.findall(r"```ya?ml\s*\n(.*?)```", text, re.S):
        try:
            d = yaml.safe_load(blk)
        except yaml.YAMLError:
            continue
        if isinstance(d, dict) and d.get("moves"):
            moves.append({"target": d.get("target") or "mix", "use": False, "bpm": d.get("bpm") or song["bpm"], "offset_s": d.get("offset_s", 0.0), "beats_per_bar": d.get("beats_per_bar", 4), "moves": d["moves"]})
    return rows, moves


def rule(family: str, rid: str) -> dict:
    return next((r for r in pm.load_targets(family)["rules"] if r["id"] == rid), {})


def plan_automation(sections: list[dict], mix_lra, song: dict, cfg: dict, grouped: bool, want: set, skip: set, tracks) -> list[dict]:
    """段落推子。sections 是 Scene.by_section 的结果。每一行：对谁、哪几段、几 dB、依据哪个数。"""
    c, fam, out = cfg["automation"], song["family"], []
    key = "vocals_to_inst_db" if grouped else "vocal_to_inst_db"
    chor = lambda s: section_kind(s["name"]) == "chorus"  # noqa: E731
    def add(atom, target, kind, spans, why, src):
        if spans and atom not in skip:
            out.append({"atom": atom, "target": target, "kind": kind, "auto": True, "spans": spans, "why": why, "source": src})
    r = rule(fam, "vocal_level_section")
    if r and any(s.get(key) is not None for s in sections):
        sp = [{"name": s["name"], "start_s": s["start_s"], "end_s": s["end_s"], "value": pm._r(min(c["vocal_section"]["max_db"], r["value"] + c["vocal_section"]["margin_db"] - s[key]), 1), "measured": s[key]}
              for s in sections if s.get(key) is not None and s[key] < r["value"]]
        add("VOC.level.section", "vocal_bus" if grouped else "lead_vocals", "gain", sp, f"{key} 低于 {r['value']:g} 的段落，抬到线上 {c['vocal_section']['margin_db']:g} dB，最多 {c['vocal_section']['max_db']:g} dB",
            f"{r.get('source')}；{c['vocal_section']['source']}")
    r = rule(fam, "masking_section")
    if r:
        sp = [{"name": s["name"], "start_s": s["start_s"], "end_s": s["end_s"], "value": c["music_yield"]["db"], "measured": s["vocal_masked_ratio"]} for s in sections if (s.get("vocal_masked_ratio") or 0) > r["value"]]
        add("BUS.auto.vocal-section-yield", "music_bus", "gain", sp, f"主唱被盖住的时间占比超过 {r['value']:g} 的段落，乐器让 {-c['music_yield']['db']:g} dB", f"{r.get('source')}；{c['music_yield']['source']}")
    r = rule(fam, "lra_low")
    if r and mix_lra is not None and mix_lra < r["value"]:
        add("BUS.auto.chorus-lift", "music_bus", "gain", [{"name": s["name"], "start_s": s["start_s"], "end_s": s["end_s"], "value": c["chorus_lift"]["db"]} for s in sections if chor(s)],
            f"整曲响度范围 {mix_lra:g} LU，低于 {r['value']:g}：副歌的乐器抬 {c['chorus_lift']['db']:g} dB", f"{r.get('source')}；{c['chorus_lift']['source']}")
    if "BUS.auto.width-lift" in want:
        add("BUS.auto.width-lift", "music_bus", "width", [{"name": s["name"], "start_s": s["start_s"], "end_s": s["end_s"], "value": c["verse_width"]["width"]} for s in sections if not chor(s)], "点名：非副歌段收窄，副歌就显得宽", c["verse_width"]["source"])
    if "BUS.auto.effects-ride" in want:
        add("BUS.auto.effects-ride", "returns", "gain", [{"name": s["name"], "start_s": s["start_s"], "end_s": s["end_s"], "value": c["effects_ride"]["db"]} for s in sections if not chor(s)], "点名：非副歌段的返回低一些", c["effects_ride"]["source"])
    if "BUS.auto.solo-lift" in want:
        solo = [s for s in sections if re.search(r"solo|instrumental|间奏|独奏", s["name"], re.I)]
        named = [(s, next((t for t in tracks if t.split("_")[0] in s["name"].lower()), None)) for s in solo]
        for t in dict.fromkeys(t for _, t in named if t):
            add("BUS.auto.solo-lift", t, "gain", [{"name": s["name"], "start_s": s["start_s"], "end_s": s["end_s"], "value": c["solo_lift"]["db"]} for s, q in named if q == t], "点名：独奏段这条乐器抬起来（按段名里写的乐器认）", c["solo_lift"]["source"])
    return out


def send_shimmer(tracks: list[dict], want, skip, cfg: dict, notes: list[str], mode: str = "rebuild", anchor: dict | None = None) -> list[str]:
    """点名 SPC.shimmer.octave：给配置里写的那组轨各开一路到 shimmer 返回。计划里已经有这一路的不再加。返回新开的是哪几条轨。

    anchor 时有的轨不处理（skip_tracks），送了也没有声音，找的时候当没有。
    """
    c = cfg["returns"]["shimmer"]
    if "SPC.shimmer.octave" not in want or "SPC.shimmer.octave" in skip or any(s["to"] == "shimmer" for t in tracks for s in t["sends"]):
        return []
    gone = (anchor or {}).get("skip_tracks") or [] if mode == "anchor" else []
    use, level = next(((q, v) for names, v in zip(c["from"], c["level_db"]) if (q := [t for t in tracks if t["use"] and t["id"] in names and t["id"] not in gone])), ([], None))
    for t in use:
        t["sends"].append({"to": "shimmer", "level_db": level, "use": True, "why": "点名 SPC.shimmer.octave"})
    if not use:
        notes.append(f"点名了 SPC.shimmer.octave，但 {'、'.join(k for names in c['from'] for k in names)} 这几条轨都没有，或者这次不处理，所以没有做")
    return [t["id"] for t in use]


def make_plan(song: dict, rep: dict, cfg: dict, align: dict, anchor: dict, mode: str, want: set, skip: set, auto: bool = True) -> dict:
    asked, skip = skip, skip_ids(want, skip, auto, pa.load_library())
    groups = _groups(rep) if "PRE.group.shared" not in skip else []
    in_group = {t: "、".join(g["tracks"]) for g in groups for t in g["tracks"]}
    done = song.get("layer_skip") or {}         # 已经做在伴奏升级的层里的处理，这条轨和它的总线都不再做一次（见 sync_layers）
    tracks = [plan_track(t, song, rep, cfg, want, skip | done.get(t, set()), in_group.get(t), asked) for t in song["stems"]]
    for d in anchor.get("duplicate") or []:
        if d["track"] in song.get("unused", {}):
            r = chain_role(d["track"], song["family"])
            tracks.append({"id": d["track"], "role": r, "use": False, "bus": pa.load_chain(r, song["family"])["bus"] if r else "music_bus", "gain_db": 0, "pan": 0, "width": 1, "steps": [], "sends": [],
                           "why": f"这条轨在原整曲里的增益只有 {d['mix_gain']:g}：它的声音已经在别的分轨里了。不加它，分轨相加离整曲近 {d['error_drop_db']:g} dB；照加就叠了两遍。要用就改成 use: true（steps 空着，重跑时按规则现算）"})
    if "BUS.pan.layout" in want:
        for t in tracks:
            if not t["use"]:
                continue
            w = (rep["tracks"][t["id"]]["metrics"] or {}).get("width_db")
            if t["id"] in cfg["pan"]["layout"] and w is not None and w < vc.val(cfg, "pan", "max_width_to_pan_db"):
                t["pan"] = cfg["pan"]["layout"][t["id"]]
                t["pan_why"] = f"点名 BUS.pan.layout；这条轨的宽度 {w:g} dB，够窄，可以平移（{cfg['pan']['max_width_to_pan_db']['source']}）"
    lp, moves = local_post(song)
    secs = (rep.get("relations") or {}).get("sections") or [vc.blank_section(s) for s in pm._norm_sections(song["sections"], song["mix_len"] / song["sr"])]
    lra = ((rep.get("mix") or {}).get("metrics") or {}).get("lra_lu")
    vgroup = "lead_vocals" in in_group
    if vgroup:        # 分组以后要看“主唱加和声”，测量报告里没有分段的这个数
        secs = vc.Scene(song["stems"], song["sr"], None, song["sections"]).by_section()
    rets = {}
    for t in tracks:
        for s in t["sends"]:
            if not auto and s["use"]:
                s.update(use=False, why="不自动处理（--no-auto）")
            if s["use"]:
                rets.setdefault(s["to"], []).append(t["id"])
    for k in send_shimmer(tracks, want, asked, cfg, song["notes"], mode, anchor):  # 放在 --no-auto 后面：点名的照做
        rets.setdefault("shimmer", []).append(k)
    return {"schema": PLAN_SCHEMA, "name": song["name"], "created": common.now_iso(), "family": song["family"], "mode": mode,
            "notes": ["每一行 steps：status 写 run 就照 params 做；recheck 是跑到那里再量再决定；skip 不做；engine 由混音引擎做；manual 要手工。改完用 sp.py mix … --plan 这个文件 再跑。",
                      "automation 里 auto: true 表示跑到那里按当时的数重算；改成 false 就照这里写的做。local_post 和 moves 要用时把 use 改成 true。", *song["notes"]],
            "inputs": [{"role": i["role"], "file": Path(i["path"]).name, "sha256": i["sha256"]} for i in song["inputs"]], "alignment": align, "anchor": anchor, "groups": groups, "tracks": tracks,
            "buses": {b: {"gain_db": 0, "want": [], "skip": [], "note": "总线要等成员都处理完才量，会做哪几步看 mix-report"} for b in BUSES if any(t["bus"] == b for t in tracks)},
            "automation": plan_automation(secs, lra, song, cfg, vgroup, want, skip, list(song["stems"])), "moves": moves, "returns": {k: {"from": v, "gain_db": 0} for k, v in rets.items()},
            "harmony": {"use": False, "kind": "3rd-above", "sections": "chorus", "note": "用主唱合成一条和声；要知道调。默认不做"},
            "mixbus": {"want": [], "skip": []}, "local_post": lp, "auto": auto, "want": sorted(want), "skip": sorted(asked)}


def _refresh(t: dict, fresh: dict, atoms) -> None:
    """把一条轨里点到的几步换成现算的。前面算的时候中间没有步骤，工作电平也省掉了；现在有了就一起补回来。"""
    for s in t["steps"]:
        a = s["atom"]
        if a in fresh and s["status"] == "skip" and (a in atoms or a in ("PRE.gain.work-level", "PRE.gain.restore-level") and fresh[a]["status"] == "run"):
            s.clear()
            s.update(fresh[a])


def open_named(plan: dict, song: dict, rep: dict, cfg: dict, atoms, only: str | None = None) -> tuple[list[str], list[str]]:
    """拿写好的计划重跑、命令行又点了名的：那一步计划里写的是没做，或者根本没有，就打开，位置和参数照现在算的，和重新出计划时点名一样。
    和它不能一起做的那几步关掉；计划里已经开着的不动（参数可能是你改过的）；别的步骤也不动。
    atoms 是这次点名的；only 是只动哪一条轨。返回两组要写进报告的话：换掉了哪几步、哪些没打开和为什么。"""
    lib, atoms = pa.load_library(), set(atoms)
    foes = {a: {b for b, d in lib["atoms"].items() if a in (d.get("conflicts") or []) or b in (lib["atoms"][a].get("conflicts") or [])} for a in atoms}
    want = (set(plan["want"]) | atoms) - ({b for v in foes.values() for b in v} - atoms)  # 点名的几样自己互斥，就和重新出计划一样留前面那条
    if only is None:
        plan["want"] = sorted(want)
    skip, swap, stay, live = skip_ids(want, plan["skip"], plan["auto"], lib), {}, {}, set()
    for t in plan["tracks"]:
        if not t["use"] or not t.get("role") or only not in (None, t["id"]):
            continue
        layer = set(t.get("layer_skip") or [])
        group = next(("、".join(g["tracks"]) for g in plan["groups"] if t["id"] in g["tracks"]), None)
        new = {s["atom"]: s for s in plan_track(t["id"], song, rep, cfg, want, skip | layer, group, plan["skip"])["steps"]}
        for a in [a for a in new if a in atoms]:
            old = next((s for s in t["steps"] if s["atom"] == a), None)
            if old is not None and old["status"] in ("run", "engine", "manual"):
                live.add(a)
                continue
            if new[a]["status"] == "skip":
                stay.setdefault(a, []).append(f"{t['id']} {'已经做在伴奏升级的层里，不再做一遍' if a in layer else new[a]['why']}")
                continue
            live.add(a)
            for s in t["steps"]:
                if s["atom"] in foes[a] and s["status"] in ("run", "recheck", "engine"):
                    s.update(status="skip", why=f"这次换成 {a}")
                    swap.setdefault((s["atom"], a), []).append(t["id"])
            if old is None:
                before = set(list(new)[: list(new).index(a)])
                t["steps"].insert(1 + max((i for i, s in enumerate(t["steps"]) if s["atom"] in before), default=-1), {"atom": a, "status": "skip"})
            else:
                old["status"] = "skip"  # 写着“跑到那里再定”的：点了名就不看触发条件了
            _refresh(t, new, {a})
    said = []
    for a in sorted(atoms - live):
        d, roles = lib["atoms"][a], set(pa.roles_of(lib["schema"], lib["atoms"][a]["roles"]))
        if a in cfg["engine"]["never_auto"]:
            said.append(f"点名了 {a}：分轨和整曲的时间、极性在最前面统一对过了，链里不再做一次")
        elif a in stay:
            said.append(f"点名了 {a}，没有打开：{'；'.join(stay[a])}")
        elif a in ("BUS.pan.layout", "PRE.group.shared"):
            said.append(f"点名了 {a}，计划里没有这一步：它是出计划的时候定的，去掉 --plan 重新出计划")
        elif a in ENGINE_ATOMS:
            continue  # 段落推子、句尾延迟这些，跑到那里自己会看点名
        elif d["adapter"] == "none":
            said.append(f"点名了 {a}：这一步要手工做，{d['tool']}")
        elif roles & {*plan["buses"], "mixbus"}:
            continue  # 总线、混音总线也一样
        elif "returns" in roles:
            said.append(f"点名了 {a}：它在混响、延迟的返回里，返回里做哪几步不看点名；要开、要关一个返回，改计划里 sends 的 use")
        elif roles <= {"master"}:
            said.append(f"点名了 {a}：它是母带的步骤，混音里不做")
        else:
            said.append(f"点名了 {a}，用不上：它管的是 {'、'.join(sorted(roles))}，这次没有用到这样的轨")
    return [f"{'、'.join(k)}：计划里开着的 {b} 和这次要做的 {a} 不能一起做，换成 {a}" for (b, a), k in swap.items()], said


def sync_layers(plan: dict, song: dict, rep: dict, cfg: dict) -> None:
    """已经做在伴奏升级的层里的那几步，本轨和总线不再做一次。

    哪几步记在轨的 layer_skip、总线的 skip_by_layers 里，和人写的 skip 分开；改过的计划里关掉了某一层，那几步就恢复成现算的，新开的层照样跳过。"""
    lib, done = pa.load_library(), song.get("layer_skip") or {}
    skip = skip_ids(plan["want"], plan["skip"], plan["auto"], lib)
    for t in plan["tracks"]:
        was, now = set(t.pop("layer_skip", None) or []), set(done.get(t["id"], ())) & set(lib["atoms"]) if t["use"] else set()
        for s in t["steps"]:
            if s["atom"] in now - was:
                s.update(status="skip", why="已经做在伴奏升级的层里")
        if was - now and t["use"] and t.get("role"):
            g = next(("、".join(g["tracks"]) for g in plan["groups"] if t["id"] in g["tracks"]), None)
            _refresh(t, {s["atom"]: s for s in plan_track(t["id"], song, rep, cfg, set(plan["want"]), skip | now, g)["steps"]}, was - now)
        if now:
            t["layer_skip"] = sorted(now)
    for b, c in plan["buses"].items():
        c.pop("skip_by_layers", None)
        by = sorted({a for t in plan["tracks"] if t["bus"] == b for a in t.get("layer_skip") or []})
        if by:
            c["skip_by_layers"] = by


def dump_plan(plan: dict) -> str:
    """写成一步一行的 YAML（每一步是 JSON 写法，YAML 也认），方便人看和改。"""
    j = lambda o: json.dumps(o, ensure_ascii=False, default=float)  # noqa: E731
    L = ["# 混音计划。可以改，改完用 sp.py mix <项目> --plan <这个文件> 再跑。数值都是待确认假设。"]
    for k, v in plan.items():
        if k == "tracks":
            L.append("tracks:")
            for t in v:
                L.append(f"  - id: {j(t['id'])}")
                L += [f"    {q}: {j(w)}" for q, w in t.items() if q not in ("steps", "sends", "id")]
                live, idle = [s for s in t["steps"] if s["status"] != "skip"], [s for s in t["steps"] if s["status"] == "skip"]
                L.append("    steps:" + ("" if t["steps"] else " []"))
                L += [f"      - {j(s)}" for s in live]
                if idle:
                    L.append("      # 下面这些没有触发")
                    L += [f"      - {j(s)}" for s in idle]
                L.append("    sends:" + ("" if t["sends"] else " []"))
                L += [f"      - {j(s)}" for s in t["sends"]]
        elif isinstance(v, list) and v:
            L.append(f"{k}:")
            L += [f"  - {j(i)}" for i in v]
        elif isinstance(v, dict) and v:
            L.append(f"{k}:")
            L += [f"  {q}: {j(w)}" for q, w in v.items()]
        else:
            L.append(f"{k}: {j(v)}")
    return "\n".join(L) + "\n"


def load_plan(path: Path, song: dict) -> dict:
    """读改过的计划，逐项核对。"""
    import yaml

    try:
        p = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except (OSError, yaml.YAMLError) as e:
        raise MixError(f"计划读不了: {e}") from None
    if not isinstance(p, dict) or p.get("schema") != PLAN_SCHEMA:
        raise MixError(f"计划的 schema 要是 {PLAN_SCHEMA}")
    bad = sorted(set(p) - TOP)
    if bad:
        raise MixError(f"计划里有不认识的键: {'、'.join(bad)}")
    lib = pa.load_library()
    if p.get("mode") not in MODES:
        raise MixError(f"mode 只能是 {' 或 '.join(MODES)}")
    ids = [t.get("id") for t in p.get("tracks") or []]
    if sorted(map(str, ids)) != sorted([*song["stems"], *song.get("unused", {})]):
        raise MixError(f"计划里的轨（{'、'.join(map(str, ids))}）和现在的分轨（{'、'.join(song['stems'])}）不一样")
    for t in p["tracks"]:
        if not isinstance(t.setdefault("use", True), bool):
            raise MixError(f"{t['id']} 的 use 只能写 true 或 false")
        for k, lo, hi in (("gain_db", -60, 12), ("pan", -1, 1), ("width", 0, 2)):
            v = t.setdefault(k, {"width": 1}.get(k, 0))
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise MixError(f"{t['id']} 的 {k} 要在 {lo} 到 {hi} 之间，现在是 {v!r}")
        if t.get("bus") not in BUSES:
            raise MixError(f"{t['id']} 的 bus 只能是 {'、'.join(BUSES)}")
        for s in t.setdefault("steps", []) or []:
            a = lib["atoms"].get(s.get("atom"))
            if a is None:
                raise MixError(f"{t['id']}: 没有这条后期原子 {s.get('atom')!r}")
            if s.get("status") not in ("run", "recheck", "skip", "manual", "engine"):
                raise MixError(f"{t['id']} 的 {s['atom']}: status 写错了 {s.get('status')!r}")
            if s["status"] == "run":
                if a["adapter"] == "none":
                    raise MixError(f"{t['id']} 的 {s['atom']} 没有对应的处理器，不能写 run")
                try:
                    s["params"], _ = fx_base.clean_params(fx_registry.get(a["adapter"]), {**{k: v.get("value") for k, v in a["params"].items() if v.get("value") is not None}, **(s.get("params") or {})})
                except ValueError as e:
                    raise MixError(f"{t['id']} 的 {s['atom']}: {e}") from None
        for s in t.setdefault("sends", []) or []:
            if not isinstance(s.get("level_db"), (int, float)) or not -80 <= s["level_db"] <= 6:
                raise MixError(f"{t['id']} 送 {s.get('to')} 的 level_db 要在 −80 到 6 之间")
            try:
                pa.load_chain(str(s.get("to")), song["family"])
            except pa.PostAtomError as e:
                raise MixError(f"{t['id']} 的发送: {e}") from None
    for m in p.get("moves") or []:
        if m.get("target") not in {"mix", *BUSES, *song["stems"]}:
            raise MixError(f"moves 的 target 找不到: {m.get('target')!r}")
        import moves as mv
        try:
            mv.normalize(_moves_plan(m, song))
        except ValueError as e:
            raise MixError(f"moves: {e}") from None
    for r in p.get("automation") or []:
        if r.get("kind") not in ("gain", "width") or r.get("target") not in {*BUSES, *song["stems"], "returns"}:
            raise MixError(f"automation 写错了: {r!r}")
    if not isinstance(p.setdefault("auto", True), bool):
        raise MixError("auto 只能写 true 或 false")
    for k in ("want", "skip"):
        no = [i for i in p.get(k) or [] if i not in lib["atoms"]]
        if no:
            raise MixError(f"{k} 里没有这些原子: {'、'.join(no)}")
    if p.get("tune") is not None:
        try:
            mix_tune.check(p["tune"])
        except mix_tune.TuneError as e:
            raise MixError(str(e)) from None
    p["family"] = song["family"]
    lay = p.setdefault("layers", {"file": None, "use": False, "items": []})
    if not isinstance(lay, dict) or not isinstance(lay.get("items", []), list) or lay.get("use") and not lay.get("file"):
        raise MixError("layers 写错了：要有 file、use、items（见 sp.py mix 自己写的计划）")
    for i in lay.setdefault("items", []):
        v = i.get("gain_db", 0) if isinstance(i, dict) else None
        if not isinstance(i, dict) or not i.get("id") or not isinstance(i.get("use"), bool) or isinstance(v, bool) or not isinstance(v, (int, float)) or not -60 <= v <= 12:
            raise MixError(f"layers 的 items 写错了：{i!r}（要有 id，use 写 true 或 false，gain_db 在 −60 到 12 之间）")
    for k, dv in (("buses", {}), ("mixbus", {}), ("returns", {}), ("harmony", {}), ("groups", []), ("automation", []), ("moves", []), ("local_post", []), ("want", []), ("skip", [])):
        p[k] = p.get(k) or dv
    had = {i["role"]: i.get("sha256") for i in p.get("inputs") or []}
    now = {i["role"]: i["sha256"] for i in song["inputs"]}
    if had and had != now:
        p["notes"] = [*(p.get("notes") or []), "输入文件和写计划时不一样了，计划里的数可能过时"]
    return p


def _moves_plan(m: dict, song: dict) -> dict:
    d = {"moves": m["moves"], "offset_s": m.get("offset_s", 0.0), "beats_per_bar": m.get("beats_per_bar", 4)}
    b = m.get("bpm") or song["bpm"]
    return {**d, "bpm": b} if b else d


def apply_local(plan: dict, song: dict, rep: dict, cfg: dict) -> None:
    """local_post 里 use: true 的那几行：把对应的后期原子点进各轨和混音总线。只改点到的那一步，别的行不动。"""
    lib = pa.load_library()
    want = {a for r in plan["local_post"] if r.get("use") for a in r.get("post") or [] if a in lib["atoms"]}
    if not want:
        return
    if new := send_shimmer(plan["tracks"], want, plan["skip"], cfg, song["notes"], plan["mode"], plan["anchor"]):  # 闪光混响光点原子没有声音，要有轨送过去
        plan["returns"]["shimmer"] = {"from": new, "gain_db": 0}
    for t in plan["tracks"]:
        if not t.get("role") or not t["use"]:
            continue
        fresh = {s["atom"]: s for s in plan_track(t["id"], song, rep, cfg, want, set(plan["skip"]), None)["steps"]}
        for a in want & set(fresh):
            row = next((s for s in t["steps"] if s["atom"] == a), None)
            if row is None:
                i = next((i for i, s in enumerate(t["steps"]) if s["atom"] == "PRE.gain.restore-level"), len(t["steps"]))
                t["steps"].insert(i, fresh[a])
        _refresh(t, fresh, want)
    plan["mixbus"]["want"] = sorted(set(plan["mixbus"].get("want") or []) | {a for a in want if "mixbus" in pa.roles_of(lib["schema"], lib["atoms"][a]["roles"])})


# ====================================================================== 执行
def section_curve(n: int, sr: int, spans: list[dict], ramp_s: float, rest: float = 0.0) -> np.ndarray:
    """按段落写的值 → 逐样本的曲线，段落边界上用 ramp_s 走过去（以边界为中心）。"""
    grid = np.full(int(np.ceil(n / sr * 1000)) + 1, float(rest))
    for s in spans:
        grid[int(s["start_s"] * 1000): int(s["end_s"] * 1000)] = float(s["value"])
    k = int(ramp_s * 1000) | 1
    grid = ndimage.uniform_filter1d(ndimage.uniform_filter1d(grid, k, mode="nearest"), max(3, k // 3) | 1, mode="nearest")
    return np.interp(np.arange(n) * 1000.0 / sr, np.arange(grid.size), grid)


def pan_width(x: np.ndarray, pan: float, width: float) -> np.ndarray:
    """窄的轨平移：恒功率，中间时两边都是 1；宽度乘侧声道。"""
    y = np.asarray(x, dtype=np.float64)
    if width != 1:
        m, s = y.mean(axis=1), (y[:, 0] - y[:, 1]) / 2 * width
        y = np.column_stack([m + s, m - s])
    if pan:
        th = (pan + 1) * np.pi / 4
        y = y * np.array([np.cos(th), np.sin(th)]) * np.sqrt(2)
    return y


def third_octave(x: np.ndarray, sr: int, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
    f, p = pm._psd(np.asarray(x, dtype=np.float64) - np.mean(x, axis=0), sr)
    c = lo * 2 ** (np.arange(int(np.log2(hi / lo) * 3) + 1) / 3)
    return c, np.array([p[(f >= v / 2 ** (1 / 6)) & (f < v * 2 ** (1 / 6))].sum() for v in c])


class Mixer:
    """一次混音。run() 之后结果都在属性里。"""

    def __init__(self, song: dict, rep: dict, plan: dict, cfg: dict, log=None, tune: dict | None = None):
        self.song, self.rep, self.plan, self.cfg = song, rep, plan, cfg
        self.tune = tune  # 主唱的逐音计划（mix_tune.lead）
        self.say, self.sr, self.fam = log or (lambda s: None), song["sr"], song["family"]
        self.lib, self.ctx, self.mode = pa.load_library(), _ctx(song), plan["mode"]
        self.orig = song.get("orig") or song["stems"]      # 没有换过、没有加层的分轨：anchor 减掉的是它
        self.steps: dict[str, list] = {}
        self.auto: list[dict] = []
        self.moves: list[dict] = []
        self.notes: list[str] = []
        self.time: dict[str, float] = {}
        self.post: dict[str, dict] = {}       # 会话计划要用：每条轨最后的增益、曲线
        self.frames: dict[str, vc.Frames] = {}
        self.out: dict[str, np.ndarray] = {}
        self.relmix = {**{k: v for k, v in ((rep.get("mix") or {}).get("metrics") or {}).items()}, **{k: v for k, v in ((rep.get("relations") or {}).get("metrics") or {}).items() if v is None or isinstance(v, (int, float))}}
        self.skip = skip_ids(plan["want"], plan["skip"], plan.get("auto", True), self.lib)
        self.tracks = [t for t in plan["tracks"] if t["id"] in song["stems"]]
        anc = plan.get("anchor") or {}
        self.excluded = set(anc.get("skip_tracks") or []) & set(song["stems"]) if self.mode == "anchor" else set()
        # anchor 时一条轨在总线里占多少：它在整曲里的实测增益（离 1 很近的当 1）；对不上的 0，整曲里保持原样
        scaled = anc.get("scaled_tracks") or {}
        self.weight = {k: 0.0 if k in self.excluded else float(scaled.get(k, 1.0)) if self.mode == "anchor" else 1.0 for k in song["stems"]}

    def _clock(self, name, t0):
        self.time[name] = round(self.time.get(name, 0.0) + time.perf_counter() - t0, 1)

    # -- 一条轨：本轨的处理
    def _early(self, t: dict) -> np.ndarray:
        x = self.song["stems"][t["id"]]
        rows = [s for s in t["steps"] if s["status"] in ("run", "recheck") and not _is_late(s["atom"], self.cfg)]
        if t["id"] in self.excluded:
            self.steps[t["id"]] = [{"atom": s["atom"], "name": s.get("name", s["atom"]), "status": "skip", "reason": "这条轨在整曲里的样子和分轨对不上，anchor 时不处理"} for s in rows]
            return x
        if not rows:
            self.steps[t["id"]] = []
            return x
        flat = track_flat(self.rep, t["role"], t["id"])
        mr = self.rep["tracks"][t["id"]]
        fr = vc.Frames(x, self.sr) if t["role"] in vc.ROLES else None
        if fr is not None:
            self.frames[t["id"]] = fr
        p = vc.Probe(x, self.sr, "lead_vocals" if t["role"] == "rap_vocal" else t["id"], fr, seed=mr["metrics"], detail=mr["detail"], a4=self.song.get("a4_hz") or tune_ref.A440)
        fl = vc.flat_metrics(t["role"], p, mix=flat["mix"], source=flat["source"], sections=flat["sections"], extra={k: v for k, v in flat["m"].items() if k not in vc.Probe.WHERE}, detail=flat["detail"], context=flat["context"])
        ctx = {**self.ctx, **self.tune["ctx"]} if self.tune and t["id"] == mix_tune.LEAD else self.ctx
        r = vc.run_chain(x, self.sr, rows, role=t["role"], family=self.fam, flat=fl, keys=self.song["stems"], context=ctx, frames=fr, raw=self._raw(t["role"]), sections=self.song["sections"],
                         relation=lambda names, y, _t=t["id"]: self.scene0.metrics(names, {_t: y}, _t), log=self.say)
        self.steps[t["id"]] = r["steps"]
        return r["y"].astype(np.float32) if r["changed"] else x

    def _raw(self, role: str) -> dict:
        return {s["atom"]: s for s in pa.load_chain(role, self.fam)["steps"]}

    # -- 伴奏升级的层在 attach_layers 里已经加进分轨了，这里只把它写进步骤表的最前面
    def _layers(self) -> None:
        rows, lay = {}, self.plan.get("layers") or {}
        for it in (lay.get("items") or []) if lay.get("use") else []:
            k = it.get("role")
            if not it.get("use") or k not in self.out:
                continue
            rep_ = it["kind"] == "replace"
            row = {"atom": "PLAN.replace" if rep_ else "PLAN.layer", "name": "换成修过的分轨" if rep_ else f"加上 {it['id']}", "fx": None, "status": "run", "reason": "sp.py upgrade 做的，验收见 06_mix/upgrade 的报告",
                   "params": {"file": it["file"], "gain_db": it["gain_db"]}, "checks": []}
            rows.setdefault(k, []).insert(0 if rep_ else len(rows.get(k, [])), row)
        for k, r in rows.items():
            self.steps[k] = r + (self.steps.get(k) or [])

    def _keys(self, rows, have: dict) -> dict:
        """侧链键控。跟着伴奏走的那一步要的是“人声以外全部相加”，用到时才加出来。"""
        if not any(self.lib["atoms"][s["atom"]].get("key_from") == "music_bus" for s in rows):
            return have
        return {**have, "music_bus": vc.music_key(have)}

    # -- 引擎自己做的一步：照样验收、照样退
    def _own(self, where: str, atom: str, fn, x: np.ndarray, params: dict, why: str, relation=None, frames=None, role="mix"):
        a = self.lib["atoms"][atom]
        need = vc._names(a)
        b = vc.Probe(x, self.sr, role, frames)
        y = fn(x)
        q = vc.Probe(y, self.sr, role, frames)
        rs = [n for n in need if n in vc.RELATION]
        before = {**{n: b.metric(n) for n in need if n in vc.Probe.WHERE}, **(relation(rs, x) if rs and relation else {})}
        after = {**{n: q.metric(n) for n in need if n in vc.Probe.WHERE}, **(relation(rs, y) if rs and relation else {})}
        c = vc.compare(b, q, [n for n in need if n not in vc.RELATION])
        res = pa.verify(atom, before, after, c, None, self.fam)
        ok = res["passed"] is not False
        self.steps.setdefault(where, []).append({"atom": atom, "name": a["name"], "fx": None, "status": "run" if ok else "bypassed", "reason": why, "params": params, "before": before, "after": after,
                                                 "checks": [v["why"] for v in res["checks"]], "verdict": res["why"], "passed": res["passed"], "engine": ENGINE_ATOMS.get(atom), **({} if ok else {"reason_back": res["why"]})})
        return y if ok else x

    def _late(self, t: dict) -> None:
        """电平、按别的轨闪避、声像：前面的轨都处理完了，用当时的关系再判一次。"""
        k, x = t["id"], self.out[t["id"]]
        rows = [s for s in t["steps"] if s["status"] in ("run", "recheck") and _is_late(s["atom"], self.cfg)]
        y = x
        if rows and k not in self.excluded:
            fr = self.frames.get(k)
            p = vc.Probe(y, self.sr, "lead_vocals" if t["role"] == "rap_vocal" else k, fr)
            rel = lambda names, v: self.scene.metrics(names, {k: v}, k)  # noqa: E731
            old = track_flat(self.rep, t["role"], k)
            fl = vc.flat_metrics(t["role"], p, mix=old["mix"], source=old["source"], sections=old["sections"], extra={n: v for n, v in old["m"].items() if n not in vc.Probe.WHERE and n not in vc.RELATION},
                                 relation=lambda names, _y=y: rel(names, _y), context=old["context"])
            r = vc.run_chain(y, self.sr, rows, role=t["role"], family=self.fam, flat=fl, keys=self._keys(rows, self.out), context=self.ctx, relation=rel, frames=fr, raw=self._raw(t["role"]), sections=self.song["sections"], log=self.say)
            self.steps[k] += [s for s in r["steps"] if s["status"] != "skip"]
            y = r["y"]
        eng = {s["atom"]: s for s in t["steps"] if s["status"] == "engine"}
        if "VOC.pan.stack" in eng and k not in self.excluded:
            pr = {"width": self.cfg["pan"]["backing_stack"]["width"]}
            y = self._own(k, "VOC.pan.stack", lambda v: fx_base.run(fx_registry.get("stereoize"), v, self.sr, pr, {})[0], np.asarray(y, dtype=np.float64), pr, eng["VOC.pan.stack"]["why"], role=k)
        if t["pan"] or t["width"] != 1:
            y = self._own(k, "BUS.pan.layout", lambda v: pan_width(v, t["pan"], t["width"]), np.asarray(y, dtype=np.float64), {"pan": t["pan"], "width": t["width"]}, t.get("pan_why") or "计划里写的声像", role=k)
        if t["gain_db"]:
            y = np.asarray(y, dtype=np.float64) * db2lin(t["gain_db"])
            self.steps[k].append({"atom": "PLAN.gain", "name": "计划里写的推子", "fx": "gain", "status": "run", "reason": "计划里写的 gain_db", "params": {"gain_db": t["gain_db"]}, "checks": []})
        if y is not x:
            self.out[k] = np.asarray(y, dtype=np.float32)
            self.scene.update(k, self.out[k])

    # -- 段落推子
    def _automation(self) -> None:
        rows = [r for r in self.plan["automation"]]
        grouped = any("lead_vocals" in g["tracks"] for g in self.plan["groups"])
        auto_ids = {r["atom"] for r in rows if r.get("auto")} | {"VOC.level.section", "BUS.auto.vocal-section-yield"} - {r["atom"] for r in rows if not r.get("auto")}
        now = plan_automation(self.scene.by_section(), self.relmix.get("lra_lu"), self.song, self.cfg, grouped, set(self.plan["want"]), self.skip, list(self.out))
        self.auto = [dict(r) for r in rows if not r.get("auto")] + [r for r in now if r["atom"] in auto_ids]
        for r in rows:
            if r.get("auto") and not any(q["atom"] == r["atom"] and q["target"] == r["target"] for q in self.auto):
                self.auto.append({**r, "status": "skip", "result": "处理完再量，已经不越线了"})
        for a, need in (("BUS.auto.width-lift", "非副歌的段落"), ("BUS.auto.effects-ride", "非副歌的段落"), ("BUS.auto.solo-lift", "段名里写着 solo、instrumental、间奏、独奏和乐器名的段落")):
            if a in self.plan["want"] and a not in self.skip and not any(r["atom"] == a for r in self.auto):
                self.notes.append(f"点名了 {a}，但{'没有段落标记' if not self.song['sections'] else '没有找到' + need}，没有做")
        ramp = vc.val(self.cfg, "automation", "ramp_s")
        for r in self.auto:
            if r.get("status") == "skip" or r["target"] in BUSES or r["target"] == "returns":
                continue            # 总线和返回上的，等到那一步再做
            k = r["target"]
            if k in self.excluded:
                r.update(status="skip", result="这条轨 anchor 时不处理")
                continue
            before = self.scene.by_section()
            y = self._ride(self.out[k], r, ramp)
            after = self.scene.by_section({k: y})
            self._judge(r, before, after, lambda y=y, k=k: self._keep(k, y))
            if r["status"] == "run":
                self.post.setdefault(k, {}).setdefault("curves", []).append(r)

    def _ride(self, x, r, ramp):
        if r["kind"] == "gain":
            return np.asarray(x, dtype=np.float64) * db2lin_a(section_curve(x.shape[0], self.sr, r["spans"], ramp))[:, None]
        w = section_curve(x.shape[0], self.sr, r["spans"], ramp, 1.0)
        m, s = x.mean(axis=1), (x[:, 0] - x[:, 1]) / 2 * w
        return np.column_stack([m + s, m - s])

    def _keep(self, k, y):
        self.out[k] = np.asarray(y, dtype=np.float32)
        self.scene.update(k, self.out[k])

    def _judge(self, r: dict, before: list, after: list, keep) -> None:
        """段落推子的验收：点到的那几段，那个数要往对的方向走。"""
        key = {"VOC.level.section": ("vocals_to_inst_db" if r["target"] == "vocal_bus" else "vocal_to_inst_db", 1, 0.2), "BUS.auto.vocal-section-yield": ("vocal_masked_ratio", -1, 0.02)}.get(r["atom"])
        r["status"] = "run"
        if key:
            names = {(s["name"], s["start_s"]) for s in r["spans"]}
            d = [(b[key[0]], a[key[0]]) for b, a in zip(before, after) if (b["name"], b["start_s"]) in names and b[key[0]] is not None and a[key[0]] is not None]
            if d:
                mv = float(np.mean([a - b for b, a in d]))
                r["before"], r["after"] = [b for b, _ in d], [a for _, a in d]
                r["result"] = f"{key[0]} 平均变化 {mv:+.2f}"
                if mv * key[1] < key[2]:
                    r["status"] = "bypassed"
        if r["status"] == "run":
            keep()

    # -- 总线
    def _bus(self, b: str) -> None:
        mem = [t["id"] for t in self.tracks if t["bus"] == b and self.weight[t["id"]]] + (["harmony"] if b == "vocal_bus" and "harmony" in self.out else [])
        cfgb = self.plan["buses"].get(b) or {}
        changed = any(self.out[t] is not self.orig.get(t) for t in mem)
        x = np.zeros((self.scene.n, 2))
        for t in mem:
            x += self.out[t] * self.weight.get(t, 1.0)
        want = set(cfgb.get("want") or []) | (set(self.plan["want"]) - self._done(mem))
        ch = _with_want(pa.load_chain(b, self.fam), want, self.lib)
        L = "lead_vocals"
        members = {t: self.out[t] for t in mem}

        def rel(names, y):
            """把这条总线换成 y 以后，主唱（或全部人声）和别的声音的关系。"""
            names = set(names)
            out = {}
            sc = self.scene
            if L not in sc.base or sc.on.sum() < 4:
                return out
            on, y = sc.on, np.asarray(y)
            rest = sc.total - sum(members[t] for t in mem if t in sc.base) if mem else sc.total
            if b == "vocal_bus":
                if "vocals_to_inst_db" in names:
                    out["vocals_to_inst_db"] = pm._r(float(pm._pdb(sc._kp(y)[on].mean()) - pm._pdb(sc._once("kp_rest_voc", lambda: sc._kp(rest))[on].mean())))
                return out
            lead = sc.stem(L)
            acc = rest - lead + y
            if "vocal_to_inst_db" in names:
                out["vocal_to_inst_db"] = pm._r(float(pm._pdb(sc.kp_of(L)[on].mean()) - pm._pdb(sc._kp(acc)[on].mean())))
            if names & {"vocal_masked_ratio", "vocal_presence_margin_db"}:
                va, ia = sc._once("band_lead", lambda: sc._band(lead)), sc._band(acc)
                q = min(on.size, va.size, ia.size)
                d, o = pm._pdb(va[:q], 1e-12) - pm._pdb(ia[:q], 1e-12), on[:q]
                out.update(vocal_masked_ratio=pm._r(float((d[o] < pm.MASK_MARGIN_DB).mean()), 3), vocal_presence_margin_db=pm._r(np.median(d[o]), 1))
            return {k: v for k, v in out.items() if k in names}

        role_m = {"vocal_bus": "lead_vocals", "drum_bus": "drums", "bass_bus": "bass", "music_bus": "instrumental"}[b]
        p = vc.Probe(x, self.sr, role_m)
        fl = vc.flat_metrics(b, p, mix=self.relmix, relation=lambda names: rel(names, x), extra={k: v for k, v in self.relmix.items() if k not in vc.Probe.WHERE and k not in vc.RELATION})
        no = (self.skip | set(cfgb.get("skip") or []) | set(cfgb.get("skip_by_layers") or []) | set(ENGINE_ATOMS)) & set(self.lib["atoms"])
        steps = pa.resolve(ch, fl, self.fam, want=want & {s["atom"] for s in ch["steps"]}, context=self.ctx, skip_ids=no)
        r = vc.run_chain(x, self.sr, steps, role=b, family=self.fam, want=want, flat=fl, keys=self.out, context=self.ctx, relation=rel, raw={s["atom"]: s for s in ch["steps"]}, sections=self.song["sections"], log=self.say)
        self.steps[b] = [s for s in r["steps"] if s["atom"] not in ENGINE_ATOMS or s["status"] != "skip"]
        y, changed = r["y"], changed or r["changed"]
        if cfgb.get("gain_db"):
            y, changed = y * db2lin(cfgb["gain_db"]), True
        ramp = vc.val(self.cfg, "automation", "ramp_s")
        for a in self.auto:
            if a["target"] != b or a.get("status") == "skip":
                continue
            z = self._ride(y, a, ramp)
            if a["atom"] in ("VOC.level.section", "BUS.auto.vocal-section-yield"):
                bf, af = self._sections_with(b, mem, y, y), self._sections_with(b, mem, y, z)
                box = {}
                self._judge(a, bf, af, lambda z=z: box.update(z=z))
                y = box.get("z", y)
            else:
                rng = {"width": "width_db", "gain": "lra_lu"}[a["kind"]]
                v0, v1 = vc.Probe(y, self.sr).metric(rng), vc.Probe(z, self.sr).metric(rng)
                fold = vc.Probe(z, self.sr).metric("mono_fold_loss_db")
                a.update(status="run", result=f"{rng} {v0} → {v1}")
                if a["atom"] == "BUS.auto.chorus-lift" and v0 is not None and v1 is not None and v1 < v0:
                    a["status"] = "bypassed"
                elif a["kind"] == "width" and (fold or 0) > 1.5:
                    a["status"] = "bypassed"
                else:
                    y = z
            changed = changed or a["status"] == "run"
        for m in self.plan["moves"]:
            if m.get("target") == b and m.get("use", True):
                y, changed = self._move(y, m), True
        self.bus[b] = y
        self.bus_changed[b] = changed

    def _done(self, where) -> set:
        """这些地方已经做过的原子：点名的在轨上做了，总线上就不再做一遍。"""
        return {s["atom"] for k in list(where) for s in self.steps.get(k) or [] if s["status"] in ("run", "halved")}

    def _sections_with(self, b, mem, now, new):
        """把一条总线整体的增益变化折算到成员上，再按段落量。"""
        g = np.ones((now.shape[0], 1))
        if new is not now:
            a, c = np.abs(now).max(axis=1), np.abs(new).max(axis=1)
            g = np.where(a > 1e-7, c / np.maximum(a, 1e-7), np.nan)
            ok = np.isfinite(g)
            g = np.interp(np.arange(g.size), np.flatnonzero(ok), g[ok])[:, None] if ok.any() else np.ones((g.size, 1))
        return self.scene.by_section({t: self.out[t] * g for t in mem if t in self.scene.base})

    def _move(self, x, m):
        import moves as mv
        y, rec = mv.apply_moves(np.asarray(x, dtype=np.float64), self.sr, _moves_plan(m, self.song), self.song["project"])
        self.moves.append({"target": m.get("target"), "moves": rec})
        return y

    # -- 返回
    def _returns(self) -> None:
        self.reverb = {"vocal": np.zeros((self.scene.n, 2)), "music": np.zeros((self.scene.n, 2))}
        self.delay = {"vocal": np.zeros((self.scene.n, 2)), "music": np.zeros((self.scene.n, 2))}
        self.ret_rows: list[dict] = []
        jobs: dict[tuple, list] = {}
        for t in self.tracks:
            for s in t["sends"]:
                if s.get("use") and t["id"] not in self.excluded:
                    jobs.setdefault((s["to"], "vocal" if t["bus"] == "vocal_bus" else "music"), []).append((t["id"], s["level_db"]))
        lead = self.out.get("lead_vocals")
        off = {s["to"]: why for t in self.tracks for s in t["sends"] if (why := pa.return_skipped(s["to"], self.fam, self.plan["skip"], self.lib))}
        self.notes += [f"返回 {k}：{why}" for k, why in sorted(off.items())]

        def one(job):
            (to, grp), src = job
            send = np.zeros((self.scene.n, 2))
            for t, lv in src:
                send += self.out[t] * db2lin(lv)
            top = max(src, key=lambda q: q[1] + (self.rep["tracks"][q[0]]["metrics"].get("lufs_i") or -70))[0]
            sm = {**self.rep["tracks"][top]["metrics"], **{k: v for k, v in ((self.rep.get("relations") or {}).get("per_stem") or {}).get(top, {}).items() if v is None or isinstance(v, (int, float))}}
            q = vc.run_return(to, send, self.sr, family=self.fam, source=sm, mix=self.relmix, key_lead=lead, context=self.ctx, skip_ids=self.plan["skip"])
            return to, grp, src, q

        with ThreadPoolExecutor(min(4, WORKERS)) as ex:
            res = list(ex.map(one, jobs.items()))
        for to, grp, src, q in res:
            row = {"return": to, "group": grp, "from": [{"track": t, "level_db": lv} for t, lv in src], "used": q["y"] is not None, "why": q["why"], "steps": q["steps"]}
            self.ret_rows.append(row)
            if q["y"] is None:
                continue
            y = q["y"] * db2lin((self.plan["returns"].get(to) or {}).get("gain_db") or 0)
            row["lufs"] = pm.lufs_i(y, self.sr)
            (self.delay if to in self.cfg["returns"]["delays"] else self.reverb)[grp] += y

    def _throw(self) -> None:
        """点名 SPC.echo.throw：每个副歌（没有副歌就每段）最后一句的句尾，把最后 0.4 秒甩进延迟。放进延迟返回。"""
        fr, x = self.frames.get("lead_vocals"), self.out.get("lead_vocals")
        named = "SPC.echo.throw" in self.plan["want"] and "SPC.echo.throw" not in self.skip  # 点名跳过的不做
        if not named or x is None or not self.song["bpm"]:
            if named:
                self.notes.append("点名了 SPC.echo.throw，但没有主唱或没有速度，没有做")
            return
        fr = fr or vc.Frames(x, self.sr)
        ends = [b * fr.hop for _, b in fr.phrases]
        spots = []
        for s in self.song["sections"]:
            e = [v for v in ends if s["start_s"] < v <= s["end_s"] + 0.2]
            if e and section_kind(s["name"]) == "chorus":
                spots.append(e[-1])
        if not spots:
            self.notes.append("点名了 SPC.echo.throw，但没有找到副歌的句尾，没有做")
            return
        m = {"bpm": self.song["bpm"], "moves": [{"move": "throw", "from": round(max(0.0, v - 0.4), 3), "to": round(v, 3), "gain_db": -8} for v in spots]}
        import moves as mv
        x64 = np.asarray(x, dtype=np.float64)
        y = self._own("returns", "SPC.echo.throw", lambda v: mv.apply_moves(v, self.sr, m)[0], x64, {"at_s": [round(v, 2) for v in spots]}, "点名：副歌最后一句的句尾甩延迟", role="lead_vocals", frames=fr)
        if y is not x64:
            self.delay["vocal"] += y - x64

    # -- 全部
    def run(self) -> "Mixer":
        song, plan = self.song, self.plan
        t0 = time.perf_counter()
        self.scene0 = vc.Scene(song["stems"], self.sr, song["mix"], song["sections"])
        if self.scene0.lead:
            self.scene0.on  # noqa: B018  先算好，几条线程一起等它不划算
        order = sorted(self.tracks, key=lambda t: -sum(s["status"] in ("run", "recheck") for s in t["steps"]))
        with ThreadPoolExecutor(WORKERS) as ex:
            for t, y in zip(order, ex.map(self._early, order)):
                self.out[t["id"]] = y
        self._layers()
        self._clock("tracks", t0)
        t0 = time.perf_counter()
        for m in plan["moves"]:
            if m.get("target") in self.out and m.get("use", True):
                self.out[m["target"]] = self._move(self.out[m["target"]], m).astype(np.float32)
        self.scene = vc.Scene(self.out, self.sr, song["mix"], song["sections"])
        if self.scene0.lead:
            self.scene._c["on"] = self.scene0.on
        h = plan["harmony"]
        if h.get("use"):
            if not song["key"] or "lead_vocals" not in self.out:
                self.notes.append(f"要合成和声，但{'没有主唱轨' if song['key'] else '不知道调（' + song['key_from'] + '）'}，没有做")
            else:
                dur = self.scene.n / self.sr
                sp = [(max(0.0, a), min(b, dur)) for a, b in vc.pick_sections(song["sections"], h.get("sections") or "chorus")]
                y, info = vc.make_harmony(self.out["lead_vocals"], self.sr, h.get("kind") or "3rd-above", *(song.get("harmony_key") or song["key"]), sp, self.cfg, a4_hz=song.get("a4_hz") or tune_ref.A440)
                self.out["harmony"] = y.astype(np.float32)
                self.scene.update("harmony", self.out["harmony"])
                self.harmony = info
                self.notes.append("加了一条用主唱移调合成的和声，不是另外唱的")
        first = {"drums": 0, "percussion": 1, "bass": 2, "backing_vocals": 8, "lead_vocals": 9}
        for t in sorted(self.tracks, key=lambda t: first.get(t["id"], 5)):
            self._late(t)
        self._automation()
        self._clock("balance", t0)
        t0 = time.perf_counter()
        self.bus, self.bus_changed = {}, {}
        used = [b for b in BUSES if any(t["bus"] == b and self.weight[t["id"]] for t in self.tracks) or b == "vocal_bus" and "harmony" in self.out]
        if "vocal_bus" in used and self.scene.lead:
            self.scene.kp_of(self.scene.lead)
        with ThreadPoolExecutor(6) as ex:
            f = [ex.submit(self._bus, b) for b in used]
            fr = ex.submit(self._returns)
            for q in [*f, fr]:
                q.result()
        self._throw()
        self._cap_returns()
        self._clock("buses", t0)
        t0 = time.perf_counter()
        self._sum()
        self._mixbus()
        self._clock("mixbus", t0)
        return self

    def _cap_returns(self) -> None:
        sr = self.sr
        for a in self.auto:
            if a["target"] == "returns" and a.get("status") != "skip":
                for d in (self.reverb, self.delay):
                    for k in d:
                        d[k] = self._ride(d[k], a, vc.val(self.cfg, "automation", "ramp_s"))
                a.update(status="run", result="返回按段落走")
        wet = sum(self.reverb.values()) + sum(self.delay.values())
        a, b = pm.lufs_i(wet, sr), pm.lufs_i(self.song["mix"] if self.mode == "anchor" else sum(self.bus.values()), sr)
        voc, vb = pm.lufs_i(self.reverb["vocal"] + self.delay["vocal"], sr), pm.lufs_i(self.bus["vocal_bus"], sr) if "vocal_bus" in self.bus else None
        cap, vcap = vc.val(self.cfg, "returns", "total_rel_lu"), vc.val(self.cfg, "returns", "vocal_wet_rel_db")
        g = min(0.0, cap - (a - b)) if a is not None and b is not None else 0.0
        gv = min(g, vcap - (voc - vb)) if voc is not None and vb is not None else g
        for d in (self.reverb, self.delay):
            d["music"] = d["music"] * db2lin(g)
            d["vocal"] = d["vocal"] * db2lin(gv)
        self.ret_info = {"wet_minus_mix_lu": pm._r(a - b) if a is not None and b is not None else None, "vocal_wet_minus_vocal_db": pm._r(voc - vb) if voc is not None and vb is not None else None, "trim_db": pm._r(g), "vocal_trim_db": pm._r(gv)}
        if g < 0 or gv < 0:
            self.notes.append(f"返回太多，压到上限：全部 {g:.1f} dB，人声的 {gv:.1f} dB")

    def _sum(self) -> None:
        song = self.song
        wet = sum(self.reverb.values()) + sum(self.delay.values())
        self.wet_on = bool(np.any(wet))
        if self.mode == "rebuild":
            self.sum = sum(self.bus.values()) + wet
            return
        if not any(self.bus_changed.values()) and not self.wet_on:
            self.sum = song["mix"]           # 什么都没做：逐样本就是原整曲
            return
        y = song["mix"].astype(np.float64)
        for b, z in self.bus.items():
            if self.bus_changed[b]:
                y += z
                for t in self.tracks:
                    if t["bus"] == b and self.weight[t["id"]]:
                        y -= self.orig[t["id"]].astype(np.float64) * self.weight[t["id"]]
        self.sum = y + wet

    def _mixbus(self) -> None:
        x = self.sum
        same = x is self.song["mix"]
        mr = self.rep.get("mix") or {}
        p = vc.Probe(x, self.sr, "mix", seed=mr.get("metrics") if same else None, detail=mr.get("detail") if same else None)
        if not same:
            p.warm()
        want = set(self.plan["mixbus"].get("want") or []) | (set(self.plan["want"]) - self._done(self.steps))
        ch = _with_want(pa.load_chain("mixbus", self.fam), want, self.lib)
        extra = {k: v for k, v in self.relmix.items() if k not in vc.Probe.WHERE}
        # 判断整曲本身的那几条（选错歌、有损来源、削波）要看原来的整曲，不看混好的
        fl = vc.flat_metrics("mixbus", p, extra=extra, sections=(self.rep.get("relations") or {}).get("sections"))
        fl["mix"] = fl["m"]
        no = (self.skip | set(self.plan["mixbus"].get("skip") or []) | (set(ENGINE_ATOMS) - {"PRE.balance.center"})) & set(self.lib["atoms"])
        steps = pa.resolve(ch, fl, self.fam, want=want & {s["atom"] for s in ch["steps"]}, context=self.ctx, skip_ids=no)
        bal = next((s for s in steps if s["atom"] == "PRE.balance.center" and s["status"] == "manual"), None)
        self.steps["mixbus"] = []
        if bal is not None:
            b = p.metric("balance_db")
            g = np.array([-b / 2, b / 2]) if b is not None else np.zeros(2)
            for sign in (1, -1):              # balance_db 的正方向以测量为准，方向反了就换过来
                y = np.asarray(x, dtype=np.float64) * db2lin_a(sign * g)
                v = vc.Probe(y, self.sr, "mix").metric("balance_db")
                if v is not None and abs(v) < abs(b):
                    x = self._own("mixbus", "PRE.balance.center", lambda q, _s=sign: np.asarray(q, dtype=np.float64) * db2lin_a(_s * g), np.asarray(x, dtype=np.float64), {"left_db": pm._r(sign * g[0]), "right_db": pm._r(sign * g[1])}, bal["reason"])
                    break
            p = vc.Probe(x, self.sr, "mix").warm()
            fl["m"] = fl["mix"] = vc.LazyMetrics(p, extra)
        rest = [s for s in steps if s["atom"] != "PRE.balance.center"]
        r = vc.run_chain(x, self.sr, rest, role="mixbus", family=self.fam, want=want, flat=fl, keys=self.out, context=self.ctx, raw={s["atom"]: s for s in ch["steps"]}, sections=self.song["sections"], log=self.say)
        self.steps["mixbus"] += [s for s in r["steps"] if s["atom"] not in ENGINE_ATOMS]
        y = self._arc(r["y"])
        for m in self.plan["moves"]:
            if m.get("target") == "mix" and m.get("use", True):
                y = self._move(y, m)
        self.premaster = y
        # 纯电平的步骤也作用到伴奏、清唱上，几个文件的相对大小才一致
        self.level_db = float(sum(s["params"].get("gain_db", 0.0) for s in self.steps["mixbus"] if s.get("fx") == "gain" and s["status"] in ("run", "halved")))

    def _arc(self, y: np.ndarray) -> np.ndarray:
        """各轨、各总线都压过以后，主歌和副歌会越来越一样响。按原整曲（没有就按原分轨相加）的段落强弱差，用一条慢推子还回去。
        只往下拉，不往上推，峰值不会变高。有意抬过的副歌、独奏和计划里手写的段落推子算进目标，不会被抵消；计划里有整段加减音量的手法时不做。"""
        c, atom = self.cfg["automation"]["section_arc"], "MIX.auto.section-arc"
        self.arc, n = None, y.shape[0]
        secs = pm._norm_sections(self.song["sections"], self.song["mix_len"] / self.sr)
        if atom in self.skip or not self.plan["auto"] or self.sum is self.song["mix"] or len(secs) < 3:
            return y
        if any(m.get("use", True) and any(q.get("move") == "gain" for q in m.get("moves") or []) for m in self.plan["moves"]):
            return y
        ref = self.song["mix"] if self.song["mix"] is not None else sum(self.orig[k] for k in self.song["stems"])
        kr, ky = pm.k_power(np.asarray(ref, dtype=np.float64), self.sr), pm.k_power(np.asarray(y, dtype=np.float64), self.sr)
        rows = []
        for s in secs:
            a, b = int(s["start_s"] * 10), int(s["end_s"] * 10)
            r, q = kr[a:b], ky[a:b]
            m = r > max(1e-7, (r.max() if r.size else 0) * 1e-2)      # 段里的停顿不算
            if m.sum() >= 20:
                rows.append((s, float(pm._pdb(r[m].mean())), float(pm._pdb(q[:m.size][m[:q.size]].mean())), int(m.sum())))
        if len(rows) < 3:
            return y
        meant = self._meant([r[0] for r in rows])
        w = np.array([r[3] for r in rows], dtype=float)
        lr, ly = np.array([r[1] for r in rows]) + meant, np.array([r[2] for r in rows])
        lr, ly = lr - np.average(lr, weights=w), ly - np.average(ly, weights=w)
        lost = float(np.sqrt(np.average(lr ** 2, weights=w)) - np.sqrt(np.average(ly ** 2, weights=w)))
        if lost < c["min_lost_db"]:
            return y
        g = c["keep"] * (lr - ly)
        g = np.maximum(g - g.max(), -c["max_db"])
        spans = [{"name": r[0]["name"], "start_s": r[0]["start_s"], "end_s": r[0]["end_s"], "value": pm._r(v, 1)} for r, v in zip(rows, g)]
        # 量不出来的段（太短、静音）和没标记的空档沿用前一段的值，开头沿用第一段的：回到 0 就会突然冒出来
        edge = [0.0, *(s["start_s"] for s in spans[1:]), n / self.sr + 1.0]
        fill = [{**s, "start_s": a, "end_s": b} for s, a, b in zip(spans, edge, edge[1:])]
        curve = db2lin_a(section_curve(n, self.sr, fill, vc.val(self.cfg, "automation", "ramp_s"), 0.0))[:, None]
        z = self._own("mixbus", atom, lambda q: np.asarray(q, dtype=np.float64) * curve, np.asarray(y, dtype=np.float64), {f"{i + 1} {s['name']}": f"{s['value']:g} dB" for i, s in enumerate(spans) if s["value"]},
                      f"段落之间的强弱差比原来小了 {lost:.1f} dB（均方根），按原来的样子还回去")
        if self.steps["mixbus"][-1]["status"] == "run":
            self.arc = curve
            return z
        return y

    def _meant(self, secs: list[dict]) -> np.ndarray:
        """有意做的段落推子（副歌抬、独奏抬、计划里手写的）让每一段的整曲变响或变轻多少 dB：按那条总线、那条轨在这一段里占多少能量折算。"""
        out, tot = np.zeros(len(secs)), None
        for a in self.auto:
            if a.get("status") != "run" or a["kind"] != "gain" or a["target"] == "returns" or a.get("auto", True) and a["atom"] not in ("BUS.auto.chorus-lift", "BUS.auto.solo-lift"):
                continue
            x = self.bus.get(a["target"]) if a["target"] in BUSES else self.out.get(a["target"])
            if x is None:
                continue
            tot = pm.k_power(np.asarray(self.sum, dtype=np.float64), self.sr) if tot is None else tot
            k = pm.k_power(np.asarray(x, dtype=np.float64), self.sr)
            for i, s in enumerate(secs):
                w = slice(int(s["start_s"] * 10), int(s["end_s"] * 10))
                q = min(1.0, float(k[w].sum() / max(tot[w].sum(), 1e-20)))          # 推过以后占多少
                for p in a["spans"]:
                    cover = max(0.0, min(s["end_s"], p["end_s"]) - max(s["start_s"], p["start_s"])) / max(s["end_s"] - s["start_s"], 1e-6)
                    out[i] -= cover * 10 * np.log10(max(1 - q * (1 - 10 ** (-p["value"] / 10)), 1e-3))
        return out

    # -- 给人用的几个版本
    def full_bus(self, b: str) -> np.ndarray:
        """总线加上 anchor 时没放进去的那部分轨（折算掉的和对不上的），用来做伴奏、清唱。"""
        y = np.array(self.bus[b]) if b in self.bus else np.zeros((self.scene.n, 2))
        for t in self.tracks:
            if t["bus"] == b and self.weight[t["id"]] != 1:
                y += self.out[t["id"]] * (1.0 - self.weight[t["id"]])
        return y

    def versions(self) -> dict[str, np.ndarray]:
        g, n = db2lin(self.level_db), self.song["mix_len"]
        wet = lambda k: self.reverb[k] + self.delay[k]  # noqa: E731
        have = {t["bus"] for t in self.tracks}
        out = {}
        inst = None
        if have - {"vocal_bus"}:
            inst = sum((self.full_bus(b) for b in BUSES if b != "vocal_bus" and b in have), np.zeros((self.scene.n, 2))) + wet("music")
            out["instrumental"] = inst * g
        if "vocal_bus" in have:
            out["acapella"] = (self.full_bus("vocal_bus") + wet("vocal")) * g
        # 和声轨就算因为和主唱轨重复而没进混音，这里也要它：带和声伴奏里没有主唱轨，不会叠两遍
        back = self.out.get("backing_vocals", self.song.get("unused", {}).get("backing_vocals"))
        if back is not None and inst is not None:
            vg = float((self.plan["buses"].get("vocal_bus") or {}).get("gain_db") or 0) + sum(s["params"].get("gain_db", 0.0) for s in self.steps.get("vocal_bus", []) if s["atom"] == "VOC.level.vocal-bus" and s["status"] in ("run", "halved"))
            out["instrumental_with_bgv"] = (inst + (back + self.out.get("harmony", 0.0)) * db2lin(vg)) * g
        arc = 1.0 if getattr(self, "arc", None) is None else self.arc
        return {k: (v * arc)[:n] for k, v in out.items()}


# ====================================================================== 混完以后再量
def after_check(mx: Mixer) -> dict:
    """混完以后：整曲的数、轨间关系、叠差值有没有梳状、和原整曲的音色差多少。"""
    song, sr, cfg, n = mx.song, mx.sr, mx.cfg, mx.song["mix_len"]
    y = mx.premaster[:n]
    out: dict = {}
    names = [k for k in vc.RELATION if k not in ("mix_corr", "mix_lag_ms", "stem_rel_lu", "low_pair_sum_gain_db")]
    # 总线上的处理折不回单条轨：量关系时用“人声总线、鼓、贝斯、其余乐器”
    grp = {b: [t["id"] for t in mx.tracks if t["bus"] == b] for b in BUSES}
    parts = {k: mx.full_bus(b) for k, b in (("lead_vocals", "vocal_bus"), ("drums", "drum_bus"), ("bass", "bass_bus"), ("synth", "music_bus")) if grp[b]}
    raw = {k: sum(mx.orig[t] for t in grp[b]) for k, b in (("lead_vocals", "vocal_bus"), ("drums", "drum_bus"), ("bass", "bass_bus"), ("synth", "music_bus")) if grp[b]}

    def rels(p):
        s = vc.Scene(p, sr, None, song["sections"], lead="lead_vocals" if "lead_vocals" in p else None)
        if "lead_vocals" in raw:
            s._c["on"] = mx.scene0.on if mx.scene0.lead else vc.Scene(raw, sr).on
        m = {k: v for k, v in s.metrics(names, {}, None).items()}
        for k in p:
            v = s.metrics(["stem_rel_lu"], {}, k)
            m[f"{ {'lead_vocals': 'vocal_bus', 'drums': 'drum_bus', 'bass': 'bass_bus', 'synth': 'music_bus'}[k]}_rel_lu"] = v.get("stem_rel_lu")
        return m, s.by_section() if s.lead else []

    with ThreadPoolExecutor(4) as ex:
        fm = ex.submit(pm.measure_track, y, sr, "mix", None, None)
        fa, fb = ex.submit(rels, parts), ex.submit(rels, raw)
        out["mix"] = fm.result()["metrics"]
        (ra, sa), (rb, sb) = fa.result(), fb.result()
    out["relations"] = {k: {"before": rb.get(k), "after": ra.get(k)} for k in sorted(set(ra) | set(rb))}
    out["sections"] = [{**{k: s[k] for k in ("name", "start_s", "end_s")}, "vocals_to_inst_before": b["vocal_to_inst_db"], "vocals_to_inst_after": s["vocal_to_inst_db"],
                        "masked_before": b["vocal_masked_ratio"], "masked_after": s["vocal_masked_ratio"]} for b, s in zip(sb, sa)]
    if song["mix"] is not None:
        lo, hi = cfg["anchor"]["comb_hz"]
        c, p0 = third_octave(song["mix"], sr, lo, hi)
        _, p1 = third_octave(mx.sum, sr, lo, hi)
        d = pm._pdb(p1, 1e-20) - pm._pdb(p0, 1e-20)
        l0, l1 = pm.lufs_i(song["mix"], sr), pm.lufs_i(mx.sum, sr)
        off = (l1 - l0) if l0 is not None and l1 is not None else 0.0
        out["tonal_shift_db"] = {f"{v:.0f}": pm._r(q - off, 1) for v, q in zip(c, d)}
        out["tonal_shift_max_db"] = pm._r(float(np.max(np.abs(d - off))), 2)
        if mx.mode == "anchor":
            g = (mx.plan.get("anchor") or {}).get("mix_gain") or {}
            st = sum(mx.orig[k].astype(np.float64) * (mx.weight[k] or max(0.0, g.get(k) or 0.0)) for k in song["stems"])
            _, q0 = third_octave(st, sr, lo, hi)
            _, q1 = third_octave(st + (mx.sum - song["mix"]), sr, lo, hi)
            want = pm._pdb(q1, 1e-20) - pm._pdb(q0, 1e-20)
            k = int(np.argmax(np.abs(d - want)))
            out["comb"] = {"max_db": pm._r(float(abs(d[k] - want[k])), 2), "at_hz": pm._r(c[k], 0), "limit_db": vc.val(cfg, "anchor", "comb_db"),
                           "what": "同一份差值，叠在原整曲上和加在分轨相加上，各三分之一倍频程的变化差多少；差得大说明差值和整曲里的那一份没对上"}
            out["comb"]["ok"] = out["comb"]["max_db"] <= out["comb"]["limit_db"]
    return out


# ====================================================================== REAPER 工程的计划
def session_plan(mx: Mixer, out: Path) -> dict:
    """写一份 session_fx 认的计划。每条轨从后往前数，能在 REAPER 里照做的步骤写成效果器，前面不能照做的先处理好存成文件；
    总线上照做不了的，把差值单独放一条轨；anchor 时原整曲比分轨多出来的部分也单独放一条。工程里各轨相加等于混好的那份。"""
    import session_fx as sf

    sr, bpm, d = mx.sr, mx.song["bpm"], Path(os.path.abspath(out)) / "session"  # 计划里的相对路径是从 session/ 算起的，--out 写相对路径就叠错了
    d.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []

    def as_fx(s):
        if s["fx"] == "lufs_gain":
            return {"fx": "gain", "params": {"gain_db": round(float(s["info"]["gain_db"]), 4)}, "atom": s["atom"], "note": s["name"]}
        return {"fx": s["fx"], "params": s["params"], "atom": s["atom"], "note": s["name"]}

    def ok(s) -> bool:
        if not s.get("fx") or s.get("engine") or s["fx"] in ("ducker",) or (s.get("params") or {}).get("key") == "sidechain" or s.get("key_from"):
            return False
        try:
            sf.map_fx(sf.normalize_step(as_fx(s)), sr, bpm)
            return True
        except (sf.SessionError, ValueError, KeyError):
            return False

    def save(name, x):
        f = d / f"{name}.wav"
        common.write_wav(f, x, sr, "FLOAT")
        return str(f)

    def split(rows):
        rows = [s for s in rows if s["status"] in ("run", "halved")]
        i = len(rows)
        while i and ok(rows[i - 1]):
            i -= 1
        return rows[:i], rows[i:]

    P: dict = {"schema": sf.PLAN_SCHEMA, "title": f"{mx.song['name']} 混音", "family": mx.fam, "sample_rate": sr, "tempo": {"bpm": bpm, "time_sig": [4, 4]}, "tail_s": 0.0, "tracks": [], "buses": [], "returns": [],
               "sends": [], "envelopes": [], "markers": [{"name": s["name"], "start_s": s["start_s"]} for s in mx.song["sections"]], "notes": notes, "mixbus": {"fx": []}}
    n = mx.song["mix_len"]
    for b in dict.fromkeys(t["bus"] for t in mx.tracks):
        P["buses"].append({"id": b, "name": BUS_ZH[b], "parent": "mix", "fx": []})
    ramp = vc.val(mx.cfg, "automation", "ramp_s")
    for t in mx.tracks:
        k, x = t["id"], np.asarray(mx.song["stems"][t["id"]], dtype=np.float64)
        moved = any(m["target"] == k for m in mx.moves)
        rows = mx.steps.get(k) or []
        plus = [s for s in rows if s["atom"] in ("PLAN.layer", "PLAN.replace") and s["status"] == "run"]      # x 里已经有了
        head, tail = split([s for s in rows if s["atom"] not in ("PLAN.layer", "PLAN.replace")])
        if moved:
            head, tail = head + tail, []
        curves = mx.post.get(k, {}).get("curves") or []
        if head or moved:
            if tail and all(s.get("fx") for s in head):       # 后半段在工程里做：重新跑前半段，得到中间的声音
                y = _replay(x, sr, head, mx, k)  # mx、k：主唱要照同一份逐音计划修
            else:                                             # 段落推子画成包络，先从存的声音里除掉
                y, tail = np.asarray(mx.out[k], dtype=np.float64), []
                for c in curves:
                    y = y / db2lin_a(section_curve(y.shape[0], sr, c["spans"], ramp))[:, None]
            f = save(k, y[:n])
        else:
            f = os.path.abspath(next(i["path"] for i in mx.song["inputs"] if i["role"] == k))  # abspath，下面整曲也一样
            if plus or mx.plan["alignment"].get("shifted") or k in (mx.plan["alignment"].get("flipped") or []):
                f = save(k, x[:n])
        P["tracks"].append({"id": k, "role": k, "name": k, "file": f, "bus": t["bus"], "fx": [as_fx(s) for s in tail]})
        if plus:
            notes.append(f"{k}: 文件里已经带着伴奏升级的 {len(plus)} 项（{'、'.join(s['name'] for s in plus)}）")
        if head:
            notes.append(f"{k}: 前面 {len(head)} 步先处理好存进文件（{'、'.join(s['name'] for s in head)}）")
        for c in curves:
            g = np.arange(0, n / sr, 0.02)
            v = section_curve(n, sr, c["spans"], ramp)[(g * sr).astype(int)]
            P["envelopes"].append({"target": k, "param": "volume", "points": [{"t": round(a, 3), "db": round(q, 2), "shape": "linear"} for a, q in sf.thin(g, v, 0.05)], "note": c["atom"]})
    if "harmony" in mx.out:
        P["tracks"].append({"id": "harmony", "role": "backing_vocals", "name": "合成和声", "file": save("harmony", mx.out["harmony"][:n]), "bus": "vocal_bus", "fx": []})
    acc = np.zeros((mx.scene.n, 2))                            # 工程里已经放进去的声音，用来算最后的剩余
    for b in BUSES:
        mem = [t["id"] for t in mx.tracks if t["bus"] == b] + (["harmony"] if b == "vocal_bus" and "harmony" in mx.out else [])
        if not mem:
            continue
        if b not in mx.bus:
            acc += sum(mx.out[t] for t in mem)
            continue
        rows, y = [s for s in mx.steps.get(b) or [] if s["status"] in ("run", "halved")], mx.bus[b]
        x = sum(np.asarray(mx.out[t], dtype=np.float64) * mx.weight.get(t, 1.0) for t in mem)
        extra = [a["atom"] for a in mx.auto if a["target"] == b and a.get("status") == "run"] or any(m["target"] == b for m in mx.moves) or (mx.plan["buses"].get(b) or {}).get("gain_db")
        if rows and all(ok(s) for s in rows) and not extra and all(mx.weight.get(t, 1.0) == 1 for t in mem):
            next(q for q in P["buses"] if q["id"] == b)["fx"] = [as_fx(s) for s in rows]
            acc += y
            continue
        acc += sum(mx.out[t] for t in mem)
        if rows or extra:
            P["tracks"].append({"id": f"{b}_diff", "role": None, "name": f"{BUS_ZH[b]}处理的差值", "file": save(f"{b}_diff", (y - x)[:n]), "bus": "mix", "fx": []})
            acc += y - x
            notes.append(f"{BUS_ZH[b]}上的处理有 REAPER 里照做不了的，做好以后把差值放在 {b}_diff 轨；静音它就等于总线不处理")
    for k, v in (("reverb", sum(mx.reverb.values())), ("delay", sum(mx.delay.values()))):
        if np.any(v):
            P["tracks"].append({"id": f"{k}_print", "role": None, "name": {"reverb": "混响返回", "delay": "延迟返回"}[k], "file": save(f"{k}_print", v[:n]), "bus": "mix", "fx": []})
            acc += v
    if mx.mode == "anchor":
        P["tracks"].append({"id": "anchor_rest", "role": None, "name": "原整曲减分轨的剩余", "file": save("anchor_rest", (mx.sum - acc)[:n]), "bus": "mix", "fx": []})
        notes.append("anchor_rest 是原整曲里有、分轨里没有的那部分（分轨比整曲多出来的也在里面抵掉）；留着它，各轨相加才等于以原整曲为底的混音")
    mb = [s for s in mx.steps.get("mixbus") or [] if s["status"] in ("run", "halved")]
    P["mixbus"]["fx"] = [as_fx(s) for s in mb if ok(s)]
    lost = [s["name"] for s in mb if not ok(s) and s["atom"] != "MIX.auto.section-arc"]
    if lost:
        notes.append(f"混音总线上这几步 REAPER 里没有对应的，工程里没有: {'、'.join(lost)}")
    if mx.arc is not None:                                    # 段落推子是混音总线的推子包络，在效果器之后，和这里的顺序一样
        g = np.arange(0, n / sr, 0.02)
        v = 20 * np.log10(np.maximum(mx.arc[(g * sr).astype(int), 0], 1e-6))
        P["envelopes"].append({"target": "mix", "param": "volume", "points": [{"t": round(a, 3), "db": round(q, 2), "shape": "linear"} for a, q in sf.thin(g, v, 0.05)], "note": "MIX.auto.section-arc"})
    if any(m["target"] == "mix" for m in mx.moves):
        notes.append("整曲上的时间轴手法没有放进工程，工程渲染出来的没有它们")
    if mx.song["mix_path"]:
        P["reference"] = {"file": os.path.abspath(mx.song["mix_path"]), "gain_db": 0.0}  # 绝对路径
    clean, errs, warns = sf.check_plan(P, d)
    common.write_json(d / "session-plan.json", P)
    return {"plan": str(d / "session-plan.json"), "errors": errs, "warnings": warns, "notes": notes, "how": f"sp.py session-mix {d / 'session-plan.json'} --out <目录>"}


def _replay(x, sr, rows, mx, track=None):
    """按报告里记下的参数把前几步重跑一遍（参数和键控都一样，结果和混音时相同）。"""
    for s in rows:
        if not s.get("fx"):
            continue
        key = mx.lib["atoms"].get(s["atom"], {}).get("key_from")
        ctx = {"bpm": mx.song["bpm"], "sections": mx.song["sections"]}
        if key:
            late = _is_late(s["atom"], mx.cfg)
            have = mx.out if late else mx.song["stems"]
            ctx["sidechain"] = x if key == "dry" else mx._keys([s], have).get(key)
        if mx.tune and track == mix_tune.LEAD and s["atom"] == mx.tune["atom"]:  # 混音时照哪份逐音计划，这里还照它
            ctx["tune_plan"] = mx.tune["plan"]
        x, _ = fx_base.run(fx_registry.get(s["fx"]), x, sr, s["params"], {k: v for k, v in ctx.items() if v is not None})
    return x


# ====================================================================== 报告
def _short_steps(rows: list[dict]) -> list[dict]:
    return [s for s in rows if s["status"] != "skip"]


def rel_name(k: str) -> str:
    """报告里的指标中文名。"""
    return pm.METRICS[k].meaning if k in pm.METRICS else f"{BUS_ZH.get(k[: -len('_rel_lu')], k)}比全部低多少" if k.endswith("_rel_lu") else k


def report_md(rep: dict) -> str:
    L = [f"# 混音报告：{rep['name']}", "", f"- 生成 {rep['created']}；流派族 {rep['family']}；做法 {rep['mode']}；用时 {rep['seconds']} 秒"]
    a = rep["anchor"]
    if a.get("corr") is not None:
        L.append(f"- 分轨直接相加和整曲的误差 {a['sum_error_db'].get('all')} dB，去掉重复的轨以后 {a['sum_error_db'].get('used')} dB，按每条轨的实测增益相加 {a['sum_error_db'].get('fitted')} dB")
        L.append(f"- 分轨相加和整曲：波形相关 {a['corr']}，挪齐后还差 {a['rest_lag_ms']} ms，分轨能解释整曲能量的 {format(a['explained'], '.0%') if a['explained'] is not None else '（分轨太少，没有算）'}；建议做法 {a['recommend']}" + ("（" + "；".join(a["why"]) + "）" if a["why"] else ""))
        L.append("- 各轨在整曲里的实际增益（1 = 原样）：" + "，".join(f"{k} {v}" for k, v in a["mix_gain"].items() if v is not None))
    L += [f"- {n}" for n in rep["notes"]]
    if rep.get("tune_notes"):
        L += mix_tune.lines(rep["tune_notes"], rep["plan"], "sp.py mix")
    for title, rows in rep["steps"].items():
        rows = _short_steps(rows)
        if rows:
            L += ["", f"## {BUS_ZH.get(title, title)}", "", "| 结果 | 步骤 | 为什么 | 前后的数 | 参数 |", "|---|---|---|---|---|"] + vc.step_rows(rows)
    if rep["automation"]:
        L += ["", "## 段落推子", "", "| 结果 | 对谁 | 哪几段、多少 | 为什么 | 前后 |", "|---|---|---|---|---|"]
        for r in rep["automation"]:
            L.append(f"| {vc.ZH.get(r.get('status'), r.get('status'))} | {r['target']} | {'、'.join(s['name'] + ' ' + format(s['value'], '+g') for s in r['spans'])} | {r['why']} | {r.get('result', '')} |")
    if rep["returns"]:
        L += ["", "## 混响和延迟返回", ""] + [f"- {r['return']}（{r['group']}）：来自 " + "、".join(f"{s['track']} {s['level_db']:+g} dB" for s in r["from"]) + (f"；{r['lufs']:.1f} LUFS" if r["used"] and r.get("lufs") is not None else f"；没用：{r['why']}" if not r["used"] else "") for r in rep["returns"]]
        L.append(f"- 全部返回比整曲低 {-(rep['return_level'].get('wet_minus_mix_lu') or 0):g} LU（压之前），又压了 {-(rep['return_level'].get('trim_db') or 0):g} dB")
    af = rep["after"]
    L += ["", "## 处理前后", "", "| 指标 | 前 | 后 |", "|---|---|---|"]
    for k, v in af["relations"].items():
        if v["before"] is not None or v["after"] is not None:
            L.append(f"| {rel_name(k)}（{k}，按总线量） | {v['before']} | {v['after']} |")
    for k in ("lufs_i", "true_peak_dbtp", "sample_peak_dbfs", "lra_lu", "psr_db", "crest_db", "width_db", "mono_fold_loss_db", "mono_fold_worst_db", "low_corr", "noise_floor_dbfs", "band_presence_db"):
        L.append(f"| 整曲 {pm.METRICS[k].meaning}（{k}） | {(rep['before_mix'] or {}).get(k)} | {af['mix'].get(k)} |")
    if af.get("comb"):
        L.append(f"\n叠差值的梳状检查：最大差 {af['comb']['max_db']} dB（{af['comb']['at_hz']:g} Hz），线是 {af['comb']['limit_db']} dB：{'没越线' if af['comb']['ok'] else '越线，建议 rebuild 或只做母带'}。")
    L += ["", "## 文件", ""] + [f"- {k}: {v['file']}" for k, v in rep["outputs"].items()]
    L += ["", "数值都是待确认假设。这里只有量到的数，听起来怎么样要你判断：先听 sp.py post 出的等响对比。"]
    return "\n".join(L) + "\n"


# ====================================================================== 一趟
def build(song: dict, *, mode: str = "anchor", plan_path: Path | None = None, plan_only: bool = False, out: Path, want=(), skip=(), auto: bool = True, session: bool = False, log=None, rep: dict | None = None,
          layers: str | None = None, light: bool = False,  # light，和下面这四个
          notes_table: Path | None = None, melody: Path | None = None, tune_vote: bool = False, key: tuple[str, str] | None = None) -> dict:
    """标准化 → 量 → 计划 → 混 → 写文件。返回 mix-report 的内容，另加 _mixer（内存里的结果）。"""
    say, cfg, t0 = log or (lambda s: None), vc.defaults(), time.perf_counter()
    lib = pa.load_library()
    bad = [i for i in [*want, *skip] if i not in lib["atoms"]]
    if bad:
        raise MixError(f"没有这些原子: {'、'.join(bad)}")
    timing = {}
    plan = load_plan(plan_path, song) if plan_path else None
    q = mix_tune.ask(song, plan, plan_path, notes_table, melody, tune_vote, want, skip)
    named = tuple(want)
    if q:
        want = [*want, *([mix_tune.NOTES] if notes_table else [])]
        song["notes"] += q["say"]
    if q and q["rows"]:  # 目标音照表里的，调就还是出表时的；--key 只有合成和声还用得上
        song["key"], song["key_from"] = q["rows"][0]["key"], "逐音表"
        if key:
            song["harmony_key"] = key
            song["notes"] += tt.other_key(q["rows"], key, q["table"].name)
    elif key:
        song["key"], song["key_from"] = key, "命令行"
    if light:
        off = [i for i in cfg["engine"]["light_comp"] if i not in {*want, *(plan["want"] if plan else ())}]
        skip = [*skip, *off]
        song["notes"].append(f"少压缩（--light-comp）：这几个压缩没有自动做：{'、'.join(off)}")
    fresh = plan is None
    mode = plan["mode"] if plan else mode
    if mode == "anchor" and song["mix"] is None:
        raise MixError("anchor 要有原整曲：用 --mix 指定，或改用 --mode rebuild" + ("（计划里的 mode 是 anchor）" if plan else ""))
    align, fit = standardize(song, cfg), mix_fit(song, cfg)
    drop_unused(song, [t["id"] for t in plan["tracks"] if not t["use"]] if plan else [d["track"] for d in fit["duplicate"]])
    for d in fit["duplicate"]:
        if d["track"] in song["unused"]:
            song["notes"].append(f"{d['track']} 在原整曲里的增益只有 {d['mix_gain']:g}，它的声音已经在别的分轨里了：默认不用它，分轨相加和整曲的误差从 {fit['sum_error_db']['all']:g} 降到 {fit['sum_error_db']['used']:g} dB。要用就在计划里把 use 改成 true")
    if "lead_vocals" in song["stems"] and {"VOC.tune.light", "VOC.tune.hard", "VOC.tune.notes"} & {*want, *(plan["want"] if plan else ())}:
        from vocal_models import harmony_hint
        song["notes"] += harmony_hint({"x": song["stems"]["lead_vocals"], "sr": song["sr"], "stems": song["stems"]})
    far = low_gain(fit, cfg) if mode == "anchor" else []
    if plan and layers is None:                     # 改过的计划说了算：顶上的 use: false 是全关，开着就看每一项自己的 use；写计划时没有清单，重跑也不找
        pl = plan["layers"]
        lay = attach_layers(song, pl["file"] if pl.get("use") else "none", align, {i["id"]: i for i in pl["items"]}, far)
        lay = lay if pl.get("use") else {**pl, "use": False}
    else:                                           # --no-auto 的意思是什么都不自动加，点名清单才用
        lay = attach_layers(song, "none" if layers is None and not auto else layers, align, None, far)
    say(f"{song['name']}: 用 {len(song['stems'])} 条分轨，整曲 {'有' if song['mix'] is not None else '没有'}，流派族 {song['family']}；量 …")
    rep = rep or measure_song(song, say)
    timing["measure"] = rep["timing_s"]["total"]
    anc = anchor_check(song, rep, align, fit, cfg)
    mix_tune.base(song, plan, q, want)  # 对着哪个标准音修；没点修音就是 440
    if plan:
        plan["alignment"], plan["anchor"] = align, anc
        plan["want"], plan["skip"] = sorted(set(plan["want"]) - set(skip) | set(want)), sorted(set(plan["skip"]) - set(want) | set(skip))
        for c in filter(None, (*plan["buses"].values(), plan["mixbus"])):
            if set(c.get("skip") or []) & set(want):
                c["skip"] = [i for i in c["skip"] if i not in want]
        plan["auto"] = plan["auto"] and auto
        for t in plan["tracks"]:
            if t["use"] and not t["steps"] and t.get("role") and plan["auto"]:      # 刚从 use: false 改过来的
                new = plan_track(t["id"], song, rep, cfg, set(plan["want"]), set(plan["skip"]), None, plan["skip"])
                t.update(steps=new["steps"], sends=t["sends"] or new["sends"])
            for s in t["steps"]:
                if s["atom"] in skip and s["status"] in ("run", "recheck", "engine"):
                    s.update(status="skip", why="这次不做（点名跳过）")
            for s in t["sends"]:
                why = s.get("use") and pa.return_skipped(s["to"], song["family"], plan["skip"], lib)
                if why:
                    s.update(use=False, why=why)
        if new := send_shimmer(plan["tracks"], plan["want"], plan["skip"], cfg, song["notes"], mode, anc):  # 旧计划上再点名也接得上
            plan["returns"]["shimmer"] = {"from": new, "gain_db": 0}
    else:
        plan = make_plan(song, rep, cfg, align, anc, mode, set(want), set(skip), auto)
    plan["layers"] = lay
    sync_layers(plan, song, rep, cfg)
    more = set() if fresh else set(named) - {*mix_tune.ATOMS, mix_tune.LIGHT}
    if more:
        for v in open_named(plan, song, rep, cfg, more):
            song["notes"] += v
        ride = {a for a in more if a.startswith("BUS.auto.")} - {r["atom"] for r in plan["automation"]}
        if ride:
            plan["automation"] += [r for r in make_plan(song, rep, cfg, align, anc, mode, set(plan["want"]), set(plan["skip"]), plan["auto"])["automation"] if r["atom"] in ride]
    prep = mix_tune.lead(song, plan, rep, cfg, q, fresh=fresh, named=named, key=key, say=say)
    song["notes"] += mix_tune.remarks(song, plan, rep, q, fresh)
    tone = {"tune_reference": {"a4_hz": song["a4_hz"], "measured": song["a4_ref"]}} if song["a4_ref"] else {}
    doc = copy.deepcopy(plan) if prep else plan  # 混完要把表的来源补进计划文件；下面 apply_local 会改 plan，所以先留一份
    out.mkdir(parents=True, exist_ok=True)
    (out / "mix-plan.yaml").write_text(dump_plan(plan), encoding="utf-8", newline="\n")
    head = {"tool": "sp.py mix", "script": "mix_engine.py", "version": VERSION, "created": common.now_iso(), "name": song["name"], "family": song["family"], "mode": plan["mode"], "sample_rate": song["sr"],
            "bpm": song["bpm"], "key": " ".join(song["key"]) if song["key"] else None, "inputs": song["inputs"], "alignment": align, "anchor": anc, "plan": str(out / "mix-plan.yaml")}
    def tuned(steps=None) -> dict:
        if not prep:
            return {}
        r = mix_tune.close(prep, doc, song, out, steps)
        (out / "mix-plan.yaml").write_text(dump_plan(doc), encoding="utf-8", newline="\n")
        return {"tune_notes": r}

    if plan_only:
        common.write_json(out / "mix-measure.json", rep)
        return {**head, "plan_only": True, "seconds": round(time.perf_counter() - t0, 1), "_rep": rep, "_plan": plan, "notes": song["notes"], **tuned(), **tone}
    apply_local(plan, song, rep, cfg)
    say("处理 …")
    mx = Mixer(song, rep, plan, cfg, say, tune=prep).run()
    t1 = time.perf_counter()
    n, sr = song["mix_len"], song["sr"]
    files: dict[str, np.ndarray] = {"mix_premaster": mx.premaster[:n], **mx.versions()}
    for b, v in mx.bus.items():
        files[f"buses/{b}"] = v[:n]
    for k, v in (("reverb", sum(mx.reverb.values())), ("delay", sum(mx.delay.values()))):
        if np.any(v):
            files[f"buses/{k}"] = v[:n]
    (out / "buses").mkdir(exist_ok=True)

    def wr(item):
        k, v = item
        p = out / f"{k}.wav"
        common.write_wav(p, v, sr, "FLOAT")
        return k, {"file": str(p), "sha256": common.sha256_file(p), "peak_dbfs": pm._r(common.db(float(np.max(np.abs(v))) if v.size else 0.0))}

    with ThreadPoolExecutor(6) as ex:
        fw = [ex.submit(wr, i) for i in files.items()]
        fa = ex.submit(after_check, mx)
        outputs = dict(f.result() for f in fw)
        after = fa.result()
    mx.time["write_and_check"] = round(time.perf_counter() - t1, 1)
    notes = [*song["notes"], *mx.notes]
    if plan["mode"] == "anchor" and not anc["usable"]:
        notes.append(f"这首不适合 anchor（{'；'.join(anc['why'])}）：建议 {anc['recommend']}" + ("，也就是不用重混，只做母带" if anc["recommend"] == "master-only" else ""))
    if plan["mode"] == "anchor" and mx.excluded:
        notes.append(f"{'、'.join(sorted(mx.excluded))} 太小声，或者在整曲里的样子和分轨对不上（增益不到 {vc.val(cfg['anchor'], 'gain_low'):g}）：anchor 时不处理，整曲里保持原样")
    if plan["mode"] == "anchor" and anc["scaled_tracks"]:
        notes.append("、".join(f"{k} {v:g}" for k, v in anc["scaled_tracks"].items()) + "：整曲里的实测增益不是 1，差值按这个比例叠")
    if after.get("comb") and not after["comb"]["ok"]:
        notes.append(f"叠差值以后 {after['comb']['at_hz']:g} Hz 附近差了 {after['comb']['max_db']} dB，像梳状：建议 --mode rebuild 或只做母带")
    v = mx.versions()
    if "instrumental" in v and "acapella" in v:
        d = files["mix_premaster"] - v["instrumental"] - v["acapella"]
        notes.append(f"伴奏加清唱和母带前混音差 {common.db(float(np.sqrt(np.mean(d ** 2)))) - common.db(float(np.sqrt(np.mean(files['mix_premaster'] ** 2)))):.1f} dB（" + ("anchor 以原整曲为底，伴奏和清唱来自分轨，本来就不完全相等" if plan["mode"] == "anchor" else "差在混音总线的处理") + "）")
    res = {**head, "notes": notes, "steps": mx.steps, "automation": mx.auto, "moves": mx.moves, "returns": mx.ret_rows, "return_level": mx.ret_info, "harmony": getattr(mx, "harmony", None),
           "before_mix": (rep.get("mix") or {}).get("metrics"), "after": after, "level_db": pm._r(mx.level_db), "timing_s": {**timing, **mx.time}, "outputs": outputs, "groups": plan["groups"], "layers": lay}
    res.update({**tuned(mx.steps), **tone})
    notes += tt.aside(mx.steps)
    if prep:
        outputs["tune_notes"] = {"file": res["tune_notes"]["file"]}
        notes.append(f"主唱逐音修音：{mix_tune.brief(res['tune_notes'])}")
    if session:
        t1 = time.perf_counter()
        res["session"] = session_plan(mx, out)
        res["timing_s"]["session"] = round(time.perf_counter() - t1, 1)
    res["seconds"] = round(time.perf_counter() - t0, 1)
    common.write_json(out / "mix-report.json", res)
    (out / "mix-report.md").write_text(report_md(res), encoding="utf-8", newline="\n")
    return {**res, "_mixer": mx, "_rep": rep}


def errors_in(res: dict) -> list[str]:
    rows = [(k, s) for k, v in (res.get("steps") or {}).items() for s in v] + [(r["return"], s) for r in res.get("returns") or [] for s in r["steps"]]
    return [f"{k}: {s['name']} {s['reason']}" for k, s in rows if s["status"] == "error"] + list((res.get("session") or {}).get("errors") or [])


def print_summary(res: dict, say) -> None:
    if res.get("plan_only"):
        for t in res["_plan"]["tracks"]:
            say(f"  {t['id']}: " + ("、".join(f"{s['name']}{'（到时再量）' if s['status'] == 'recheck' else ''}" for s in t["steps"] if s["status"] in ("run", "recheck", "engine")) or "不动"))
        say(f"  做法建议：{res['anchor']['recommend']}")
        for n in [*res.get("notes", []), *([f"主唱逐音修音：{mix_tune.brief(res['tune_notes'])}"] if res.get("tune_notes") else [])]:  # 只写计划时也说一声
            say("  注意：" + n)
        return
    for k, rows in res["steps"].items():
        live = _short_steps(rows)
        if live:
            say(f"  {BUS_ZH.get(k, k)}: " + "；".join(f"{s['name']}（{vc.ZH.get(s['status'], s['status'])}）" for s in live))
    for n in res["notes"]:
        say("  注意：" + n)


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py mix", description="用分轨做混音：先量再写计划，逐步处理逐步验收；默认以原整曲为底叠差值，也可以全部从分轨重混")
    ap.add_argument("target", help="项目名、项目目录，或分轨目录（文件名是角色名，和 05_stems 一样）")
    ap.add_argument("--mix", help="原整曲；项目里默认用选定的那个 take")
    ap.add_argument("--family", help="流派族；不写就按项目的流派模板")
    ap.add_argument("--mode", choices=MODES, help="anchor = 原整曲加差值（默认）；rebuild = 全部从分轨重混")
    ap.add_argument("--plan", help="改过的 mix-plan.yaml")
    ap.add_argument("--write-plan-only", action="store_true", help="只量、只写计划，不处理")
    ap.add_argument("--want", default="", help="点名要做的后期原子，逗号分开")
    ap.add_argument("--skip", default="", help="点名不做的后期原子，逗号分开；'SPC.*' 是全部空间原子（混响和延迟都不要）")
    ap.add_argument("--light-comp", action="store_true", help="少压缩：六个层层叠加的压缩（乐器、总线、混音总线）不自动做，底噪抬得少、限幅压得少；--want 点名的照做")
    ap.add_argument("--no-auto", action="store_true", help="不自动处理：只做点名的原子和计划里手写的推子、声像、手法。anchor 时什么都没写就逐样本等于原整曲")
    ap.add_argument("--layers", help="伴奏升级的层：auto（默认，项目里有 06_mix/upgrade/upgrade-layers.yaml 就用）、none（不用），或清单的路径")
    mix_tune.options(ap)  # --notes-table、--melody、--tune-vote、--key
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--session", action="store_true", help="另外写一份 REAPER 工程的计划和要用的音频（sp.py session-mix 用）")
    ap.add_argument("--json", action="store_true", help="把报告打印成 JSON")
    a = ap.parse_args(argv)
    say = (lambda s: print(s, file=sys.stderr)) if a.json else print
    ids = pa.id_list  # 认 SPC.* 这种写法
    try:
        if a.plan and a.mode:
            raise MixError("用 --plan 时做法写在计划的 mode 里，不要再写 --mode")
        tune = mix_tune.given(a)
        song = load_song(a.target, a.mix, a.family)
        out = Path(a.out) if a.out else (song["project"] / "06_mix" / "post" if song["project"] else Path(a.target) / "mix-out")
        res = build(song, mode=a.mode or "anchor", plan_path=Path(a.plan) if a.plan else None, plan_only=a.write_plan_only, out=out, want=ids(a.want), skip=ids(a.skip), auto=not a.no_auto, session=a.session, layers=a.layers, log=say, light=a.light_comp, **tune)
    except (MixError, vc.VocalError, pa.PostAtomError, FileNotFoundError, mix_tune.TuneError) as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    except SystemExit as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({k: v for k, v in res.items() if not k.startswith("_")}, ensure_ascii=False, indent=1, default=float))
    else:
        print_summary(res, say)
        say(f"写到 {out}（{res['seconds']} 秒）")
    bad = errors_in(res)
    for b in bad:
        print("出错：" + b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
