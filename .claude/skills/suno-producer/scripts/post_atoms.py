"""post_atoms.py — 后期原子库：读、核对、按测量结果展开成要跑的链，跑完判过没过。

后期原子写在 references/post/atoms/*.yaml，链预设写在 references/post/chains/*.yaml，格式见 references/post/schema.yaml。
音乐原子到后期原子的对照写在 references/atoms/local-post.yaml。这里只读数据、只做判断，不处理音频；真正跑的是 fx_registry。

用法
  sp.py post-atoms check [--strict]                             核对全库；--strict 时提醒也算没过
  sp.py post-atoms stats                                        各阶段、各适配器有多少条
  sp.py post-atoms query [--stage 阶段] [--role 角色] [--family 族] [--metric 指标] [--adapter 名] [--text 字] [--json]
  sp.py post-atoms show <id> [--json]
  sp.py post-atoms chain <角色|总线|返回> [--family 族] [--json]          展开继承以后的有序步骤
  sp.py post-atoms resolve <测量结果.json> --role 角色 [--family 族] [--want id,id] [--bpm 98] [--key C --scale major]
                           [--track 轨名] [--source 轨名] [--out 链.yaml] [--yaml | --json]
      测量结果是 sp.py measure 写的 post-measure.json，或单条轨的结果。列出哪些触发、哪些跳过和原因；
      --out（或 --yaml）给出能直接交给 sp.py fx apply --chain 的文件。
  sp.py post-atoms for-atoms <音乐原子 id…> [--json]                       查旁表：Suno 没做到时本地怎么补

退出码  0 正常；1 核对没过，或查的 id 没有；2 参数或数据文件不对。

给别的脚本用
  lib = load_library()                         {schema, atoms, chains, routing, local}
  chain = load_chain("lead_vocals", "pop")     继承展开后的 {role, family, steps, sends, …}
  steps = resolve(chain, metrics)              每步写着 status（run / skip / manual / recheck）、reason、最终参数
  fx = to_fx_chain(steps)                      交给 fx_registry.apply_chain 的列表
  verify(step, before, after, compare)         {passed: True / False / None, checks, why}

metrics 可以是整份 post-measure.json、measure_track 的结果，或一个平铺的 {指标: 数}；前两种用 metrics_for(report, role) 摊平。
所有阈值都是待确认假设；这里只说“越没越线、跑没跑”，不判好坏。
"""
from __future__ import annotations

import argparse
import copy
import fnmatch
import functools
import json
import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402

VERSION = "2026-12-22"
SKILL = Path(__file__).resolve().parent.parent
ROOT = SKILL / "references" / "post"
LOCAL = SKILL / "references" / "atoms" / "local-post.yaml"

# 绝对电平类的指标：工作电平那一步会整体抬或压，参数绑定要跟着移。
LEVEL_METRICS = {"lufs_i", "lufs_s_max", "lufs_m_max", "true_peak_dbtp", "sample_peak_dbfs", "rms_dbfs", "active_rms_dbfs", "noise_floor_dbfs", "tail_rms_dbfs"}
# 这几个在 compare_versions 的 delta 里已经被等响抵消，判“变响还是变轻”时要用没等响的原始差。
RAW_DELTA = {"lufs_i", "rms_dbfs", "active_rms_dbfs"}
STATUS_ZH = {"run": "跑", "skip": "跳过", "manual": "要别的命令", "recheck": "到这一步重新量再定"}


class PostAtomError(ValueError):
    """数据文件或参数不对。"""


# ====================================================================== 读
def _yaml(path: Path):
    import yaml
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise PostAtomError(f"没有这个文件: {path}") from None
    except yaml.YAMLError as e:
        raise PostAtomError(f"{Path(path).name} 不是合法的 YAML: {e}") from None


def load_schema(root: Path | None = None) -> dict:
    s = _yaml(Path(root or ROOT) / "schema.yaml")
    if not isinstance(s, dict) or not s.get("stages") or not s.get("roles"):
        raise PostAtomError("schema.yaml 缺 stages 或 roles")
    return s


def load_library(root: Path | None = None, local: Path | None = None) -> dict:
    """读全库。同一个 id 出现两次时留第一条，另一条记进 dup。每条原子多一个 _file。"""
    root = Path(root or ROOT)
    if local is None:
        local = LOCAL if root == ROOT else root / "local-post.yaml"
    return copy.deepcopy(_load_library(str(root), str(local)))


@functools.lru_cache(maxsize=8)
def _load_library(root_s: str, local_s: str) -> dict:
    root, local = Path(root_s), Path(local_s)
    schema = load_schema(root)
    atoms: dict[str, dict] = {}
    dup, bad = [], []
    for stage in schema["stages"]:
        p = root / "atoms" / f"{stage}.yaml"
        if not p.is_file():
            continue
        rows = _yaml(p) or []
        if not isinstance(rows, list):
            bad.append((p.name, "顶层要是列表"))
            continue
        for i, a in enumerate(rows, 1):
            if not isinstance(a, dict) or not a.get("id"):
                bad.append((f"{p.name}#{i}", "每条要是映射，而且有 id"))
                continue
            if a["id"] in atoms:
                dup.append((a["id"], atoms[a["id"]]["_file"], p.name))
                continue
            atoms[a["id"]] = {**a, "_file": p.name}
    chains, routing = {}, {}
    for p in sorted((root / "chains").glob("*.yaml")):
        d = _yaml(p) or {}
        if p.stem == "routing":
            routing = d
        else:
            chains[d.get("role") or p.stem] = {**d, "_file": p.name}
    loc = _yaml(local) if local.is_file() else {}
    return {"schema": schema, "atoms": atoms, "chains": chains, "routing": routing, "local": loc or {}, "dup": dup, "bad": bad, "root": root_s}


def _lib(lib=None) -> dict:
    return lib if lib is not None else _load_library(str(ROOT), str(LOCAL))


def roles_of(schema: dict, roles) -> set[str]:
    """把 any、stems、music 这几个组展开成角色名。"""
    out: set[str] = set()
    for r in roles or []:
        out |= set(schema["role_groups"].get(r, [r]))
    return out


# ====================================================================== 链预设
def _chain_doc(lib: dict, name: str) -> tuple[dict, str]:
    if name in lib["chains"]:
        return lib["chains"][name], "role"
    rt = lib["routing"]
    for kind in ("buses", "returns"):
        if name in (rt.get(kind) or {}):
            return rt[kind][name], kind[:-1] if kind == "returns" else "bus"
    known = sorted(lib["chains"]) + sorted(rt.get("buses") or {}) + sorted(rt.get("returns") or {})
    raise PostAtomError(f"没有这条链: {name}（可用: {', '.join(known)}）")


def _step(s) -> dict:
    return {"atom": s} if isinstance(s, str) else dict(s)


def _expand(doc: dict, fam: str, seen: tuple = ()) -> tuple[list[dict], list[dict], list[str]]:
    fams = doc.get("families") or {}
    if fam in seen:
        raise PostAtomError(f"继承绕圈: {' → '.join((*seen, fam))}")
    if fam not in fams:
        raise PostAtomError(f"没有这个流派族的写法: {fam}")
    f = fams[fam] or {}
    base = f.get("extends")
    if base:
        steps, sends, path = _expand(doc, base, (*seen, fam))
    else:
        steps, sends, path = [], [], []
    if "steps" in f:
        steps = [_step(s) for s in f["steps"] or []]
    if "sends" in f:
        sends = [dict(s) for s in f["sends"] or []]
    drop = set(f.get("remove") or [])
    gone = drop - {s["atom"] for s in steps}
    if gone:
        raise PostAtomError(f"{fam}: remove 里的 {', '.join(sorted(gone))} 不在上一级的链里")
    steps = [s for s in steps if s["atom"] not in drop]
    for aid, over in (f.get("set") or {}).items():
        hit = [s for s in steps if s["atom"] == aid]
        if not hit:
            raise PostAtomError(f"{fam}: set 里的 {aid} 不在上一级的链里")
        for s in hit:
            over = dict(over or {})
            if "preset" in over and "params" not in over:
                s.pop("params", None)          # 换预设时，上一级写死的参数不再留着
            if "params" in over:
                over["params"] = {**(s.get("params") or {}), **(over["params"] or {})}
            s.update(over)
    for a in f.get("add") or []:
        a = dict(a)
        after, before = a.pop("after", None), a.pop("before", None)
        ids = [s["atom"] for s in steps]
        ref = after or before
        if ref and ref not in ids:
            raise PostAtomError(f"{fam}: add 的位置 {ref} 不在链里")
        k = len(steps) if not ref else ids.index(ref) + (1 if after else 0)
        steps.insert(k, a)
    for to, over in (f.get("set_sends") or {}).items():
        hit = [s for s in sends if s["to"] == to]
        if over is None:
            if not hit:
                raise PostAtomError(f"{fam}: set_sends 要去掉的 {to} 本来就没有")
            sends = [s for s in sends if s["to"] != to]
        elif hit:
            hit[0].update(over)
        else:
            sends.append({"to": to, **over})
    return steps, sends, [*path, fam]


def load_chain(role: str, family: str | None = None, lib: dict | None = None) -> dict:
    """某个角色（或总线、返回）在某个流派族下的链，继承已经展开。

    没写这个族的，用 default。返回 {role, kind, family, extends_path, name, steps:[{atom, params, preset, when, …}], sends:[…], bus}。"""
    lib = _lib(lib)
    fam = family or "default"
    if fam not in lib["schema"]["families"]:
        raise PostAtomError(f"没有这个流派族: {fam}（可用: {', '.join(lib['schema']['families'])}）")
    doc, kind = _chain_doc(lib, role)
    use = fam if fam in (doc.get("families") or {}) else "default"
    steps, sends, path = _expand(copy.deepcopy(doc), use)
    for s in steps:
        if s["atom"] not in lib["atoms"]:
            raise PostAtomError(f"{role}: 链里的 {s['atom']} 不在原子库里")
    return {"role": role, "kind": kind, "family": fam, "extends_path": path, "name": doc.get("name", role), "bus": doc.get("bus"),
            "members": doc.get("members"), "to": doc.get("to"), "return_db": doc.get("return_db"), "steps": steps, "sends": sends}


# ====================================================================== 测量结果摊平
def metrics_for(report: dict, role: str, track: str | None = None, source: str | None = None, lib: dict | None = None) -> dict:
    """把测量结果摊成 resolve 用的样子：{m: 这条轨的数, mix, source, sections, detail, context, track}。

    report 可以是 sp.py measure 的整份报告、measure_track 的结果，或平铺的 {指标: 数}（已经摊平的原样返回）。
    角色名和测量的轨名不同时按 schema 的 measure_as 对应；winds 有铜管和木管两条时取响的那条，也可以用 track 点名。"""
    schema = _lib(lib)["schema"]
    if not isinstance(report, dict):
        raise PostAtomError("测量结果要是映射")
    if report.get("_flat"):
        return report
    out = {"_flat": True, "role": role, "track": track, "m": {}, "mix": {}, "source": {}, "sections": [], "detail": {}, "context": {}, "silent": False}
    num = lambda d: {k: v for k, v in (d or {}).items() if v is None or isinstance(v, (int, float))}  # noqa: E731
    if "tracks" in report or "relations" in report:
        tracks, rel = report.get("tracks") or {}, report.get("relations") or {}
        kind = schema["roles"].get(role, {}).get("kind")
        cand = [track] if track else schema["roles"].get(role, {}).get("measure_as", [role])
        out["mix"] = {**num((report.get("mix") or {}).get("metrics")), **num(rel.get("metrics"))}
        if kind == "whole" and not track:
            src = report.get("mix")
            name = "mix"
        else:
            have = [c for c in cand if c in tracks]
            have.sort(key=lambda c: -((tracks[c].get("metrics") or {}).get("lufs_i") or -200))
            name = have[0] if have else None
            src = tracks.get(name) if name else None
        if src is None:
            raise PostAtomError(f"测量结果里没有 {role} 对应的轨（要 {' 或 '.join(cand)}；有的是 {', '.join(sorted(tracks)) or '无'}）")
        per = (rel.get("per_stem") or {}).get(name) or {}
        out.update(track=name, m={**num(rel.get("metrics")), **num(src.get("metrics")), **num(per)}, detail=src.get("detail") or {},
                   sections=rel.get("sections") or [], silent=bool((src.get("detail") or {}).get("silent")))
        out["detail"] = {**out["detail"], "bleed_from": per.get("bleed_from"), "shared_with": per.get("shared_with")}
        pairs = [p for p in (rel.get("detail") or {}).get("low_pairs") or [] if p.get("sum_gain_db") is not None]
        if pairs:
            w = min(pairs, key=lambda p: p["sum_gain_db"])
            lvl = lambda n: ((rel.get("per_stem") or {}).get(n) or {}).get("stem_rel_lu") or -200  # noqa: E731
            if name == min((w["a"], w["b"]), key=lvl):
                out["context"]["low_pair_pick"] = w["b"] if name == w["a"] else w["a"]
        if source:
            if source not in tracks:
                raise PostAtomError(f"测量结果里没有 {source} 这条轨")
            sp = (rel.get("per_stem") or {}).get(source) or {}
            out["source"] = {**num(tracks[source].get("metrics")), **num(sp)}
    elif isinstance(report.get("metrics"), dict):
        out["m"], out["detail"] = num(report["metrics"]), report.get("detail") or {}
        out["sections"] = report.get("sections") or []
        out["silent"] = bool(out["detail"].get("silent"))
        if schema["roles"].get(role, {}).get("kind") == "whole":
            out["mix"] = dict(out["m"])
    else:
        out["m"] = num(report)
        if schema["roles"].get(role, {}).get("kind") == "whole":
            out["mix"] = dict(out["m"])
    return out


# ====================================================================== 判条件
_OPS = {
    ">": lambda v, t: v > t, ">=": lambda v, t: v >= t, "<": lambda v, t: v < t, "<=": lambda v, t: v <= t,
    "abs>": lambda v, t: abs(v) > t, "abs<=": lambda v, t: abs(v) <= t,
    "outside": lambda v, t: v < t[0] or v > t[1], "inside": lambda v, t: t[0] <= v <= t[1],
}
_NEGATE = {">": "<=", ">=": "<", "<": ">=", "<=": ">", "abs>": "abs<=", "abs<=": "abs>", "outside": "inside", "inside": "outside"}


@functools.lru_cache(maxsize=32)
def _rules(family: str) -> dict:
    """这个族的阈值：{规则号: {metric, op, value}}，频带写成 band.<名字>。"""
    import post_measure as pm
    t = pm.load_targets(family)
    out = {r["id"]: {"metric": r["metric"], "op": r["op"], "value": r["value"]} for r in t.get("rules") or []}
    for k, b in ((t.get("band_target") or {}).get("bands") or {}).items():
        out[f"band.{k}"] = {"metric": f"band_{k}_dev_db", "op": "outside", "value": list(b["tol"])}
    return out


def _with_rule(cond: dict, family: str) -> dict | None:
    """条件带 rule 时换成这一族的数；这一族没有这条规则就返回 None。"""
    if not cond.get("rule"):
        return cond
    r = _rules(family).get(cond["rule"])
    return None if r is None else {**cond, **r}


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _fmt(v) -> str:
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt(x) for x in v) + "]"
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def _test(cond: dict, ms: dict, family: str) -> tuple[bool | None, str, dict]:
    """一个条件成不成立。返回 (真 / 假 / None=缺数, 说明, 证据)。"""
    c = _with_rule(cond, family)
    if c is None:
        return False, f"{family} 这一族不用规则 {cond['rule']}", {"rule": cond["rule"], "off": True}
    name, op, lim = c["metric"], c["op"], c["value"]
    where = c.get("of")
    if c.get("scope") == "section":
        rows = [(s.get("name", "?"), s.get(name)) for s in ms.get("sections") or [] if s.get(name) is not None]
        if not rows:
            return None, f"缺指标 {name}（要分段测量）", {"metric": name}
        hit = [(n, v) for n, v in rows if _OPS[op](v, lim)]
        ev = {"metric": name, "op": op, "limit": lim, "sections": [n for n, _ in hit], "value": hit[0][1] if hit else None, "rule": c.get("rule")}
        if hit:
            return True, f"{name} 在 {'、'.join(f'{n}（{_fmt(v)}）' for n, v in hit[:4])}{'等' + str(len(hit)) + ' 段' if len(hit) > 4 else ''} {op} {_fmt(lim)}", ev
        return False, f"{name} 每一段都没越过 {op} {_fmt(lim)}", ev
    pool = ms["mix"] if where == "mix" else ms["source"] if where == "source" else ms["m"]
    v = pool.get(name)
    tag = {"mix": "整曲的 ", "source": "送进来的那条轨的 "}.get(where, "")
    if v is None:
        return None, f"缺指标 {tag}{name}", {"metric": name}
    ok = bool(_OPS[op](v, lim))
    return ok, f"{tag}{name}={_fmt(v)} {'' if ok else '不'}满足 {op} {_fmt(lim)}", {"metric": name, "value": v, "op": op, "limit": lim, "rule": c.get("rule")}


def _when(when, ms: dict, family: str) -> tuple[bool | None, str, dict]:
    if when == "always":
        return True, "恒做", {}
    if when == "request":
        return False, "要点名才做（--want，或旁表点到）", {"request": True}
    why, ev0 = [], {}
    for i, c in enumerate([when, *(when.get("also") or [])]):
        ok, txt, ev = _test(c, ms, family)
        ev0 = ev0 or ev
        if not ok:
            return ok, txt, ev
        why.append(txt)
    return True, "；".join(why), ev0


# ====================================================================== 参数
def _detail(d: dict, path: str):
    cur = d
    for k in path.split("."):
        try:
            cur = cur[int(k)] if isinstance(cur, list) else cur[k]
        except (KeyError, IndexError, ValueError, TypeError):
            return None
    return cur if isinstance(cur, (int, float)) else None


def _bind_lines(name: str, spec: dict, ms: dict) -> tuple[list, str]:
    """多段 EQ 按量到的细线生成：每条细线一段陷波。只取落在 grid_hz 整数倍 ± tol_hz 里的，频率对齐到那个倍数；其余的多半是音的谐波，不挖。"""
    b = spec["from"]
    cur = ms["detail"].get(b["detail"])
    if not isinstance(cur, list):
        return copy.deepcopy(spec["value"]), f"{name}: 没量到 detail.{b['detail']}，用默认值"
    hz = [float(r["hz"]) for r in cur if isinstance(r, dict) and _is_num(r.get("hz"))]
    g = float(b["grid_hz"])
    on = sorted({round(h / g) * g for h in hz if abs(h - round(h / g) * g) <= float(b["tol_hz"])})
    rest = len(hz) - len(on)
    note = f"{name}: 细线 {len(hz)} 条，挖落在 {g:g} Hz 倍数上的 {len(on)} 条" + (f"（{'、'.join(f'{h:g}' for h in on)} Hz）" if on else "") + (f"，另外 {rest} 条不动" if rest else "")
    return [{"type": "notch", "freq": h, "q": float(b["q"])} for h in on], note


def _bind(name: str, spec: dict, ms: dict, ev: dict, offset_db: float) -> tuple[float | list, str | None]:
    """算一个绑定到测量值的参数。缺数时用写死的默认值。"""
    b = spec["from"]
    if b.get("grid_hz"):
        return _bind_lines(name, spec, ms)
    if b.get("metric"):
        v = ms["m"].get(b["metric"])
        if v is None:
            v = ms["mix"].get(b["metric"])
        label = b["metric"]
        if v is not None and b["metric"] in LEVEL_METRICS and not b.get("raw"):
            v += offset_db
    else:
        v, label = _detail(ms["detail"], b["detail"]), f"detail.{b['detail']}"
    if v is None:
        return spec["value"], f"{name}: 没量到 {label}，用默认值 {_fmt(spec['value'])}"
    off = b.get("offset", 0.0)
    if off == "edge":
        lim = ev.get("limit")
        if not isinstance(lim, (list, tuple)):
            return spec["value"], f"{name}: 没有区间可拉，用默认值 {_fmt(spec['value'])}"
        w = lim[1] - lim[0]
        off = lim[0] + 0.2 * w if v < lim[0] else lim[1] - 0.2 * w if v > lim[1] else v * -float(b.get("scale", 1.0))
    y = v * float(b.get("scale", 1.0)) + float(off)
    lo, hi = spec["range"]
    z = min(max(y, lo), hi)
    z = float(f"{z:.4g}")
    return z, f"{name}={_fmt(z)}（{label}={_fmt(round(v, 3))}{'，夹到推荐范围' if abs(z - y) > 1e-3 * max(1.0, abs(y)) else ''}）"


def params_of(atom: dict, preset: str | None = None, over: dict | None = None, ms: dict | None = None, ev: dict | None = None,
              offset_db: float = 0.0) -> tuple[dict, list[str]]:
    """一条原子最后用的参数：默认值 → 按测量绑定 → 预设 → 链里写死的。返回 (参数, 说明)。"""
    out, notes = {}, []
    pre = {}
    if preset:
        if preset not in (atom.get("presets") or {}):
            raise PostAtomError(f"{atom['id']} 没有预设 {preset}（可用: {', '.join(atom.get('presets') or {}) or '无'}）")
        pre = atom["presets"][preset] or {}
    fixed = {**pre, **(over or {})}
    for k, spec in (atom.get("params") or {}).items():
        out[k] = copy.deepcopy(spec["value"])
        if "from" in spec and k not in fixed and ms is not None:
            out[k], note = _bind(k, spec, ms, ev or {}, offset_db)
            if note:
                notes.append(note)
    bad = [k for k in fixed if k not in out]
    if bad:
        raise PostAtomError(f"{atom['id']} 没有这些参数: {', '.join(bad)}")
    out.update(copy.deepcopy(fixed))
    return out, notes


def halve(step: dict, lib: dict | None = None) -> dict:
    """fallback 是 halve 时用：把 amount 里的参数减半，返回新的一步。电平类减 6 dB，width 朝 1 走一半，频率类朝 0 走半个倍频程，其余乘 0.5。"""
    lib = _lib(lib)
    atom = lib["atoms"][step["atom"]]
    new = copy.deepcopy(step)
    for k in atom.get("amount") or []:
        v = new["params"].get(k)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        if k in lib["schema"]["level_params"]:
            v = v - 6.0
        elif k == "width" and atom["adapter"] == "ms_width":
            v = 1.0 + (v - 1.0) / 2
        elif k.endswith("freq_hz") or k == "freq_hz":
            # 高通往下退、低通往上退：动得少一点
            v = v / 2 ** 0.5 if atom["adapter"] == "hpf" else v * 2 ** 0.5
        elif k == "q":
            v = v * 1.5                                                 # 陷波：更窄就是动得更少
        else:
            v = v * 0.5
        import fx_registry
        spec = fx_registry.get(atom["adapter"]).params.get(k)
        if spec is not None:
            v = v if spec.lo is None else max(v, spec.lo)
            v = v if spec.hi is None else min(v, spec.hi)
        new["params"][k] = float(f"{v:.4g}")
    new["halved"] = int(step.get("halved") or 0) + 1
    return new


# ====================================================================== 展开
def resolve(chain: dict | list, metrics: dict, family: str | None = None, want=(), context: dict | None = None,
            skip_ids=(), lib: dict | None = None) -> list[dict]:
    """按量到的数决定链里哪些步骤要跑。

    chain   load_chain 的结果，或步骤列表（原子 id 或 {atom, params, preset, when, …}）
    metrics metrics_for 的结果，或它认得的任何一种
    want    点名要做的原子 id（request 类；也能让没触发的强行做）
    context bpm、key、scale、reference、ir_path 之类；原子写了 needs 而这里没有的就跳过
    返回步骤列表：{atom, name, stage, status, reason, fx, params, notes, evidence, key_from, needs, tool, verify, fallback, ear, …}。
    status: run 要跑 / skip 跳过 / manual 要用别的命令或手工 / recheck 前面的步骤会改变这个数，跑到这里重新量再定。"""
    lib = _lib(lib)
    atoms = lib["atoms"]
    if isinstance(chain, list):
        chain = {"role": "any", "family": family or "default", "steps": [_step(s) for s in chain]}
    fam = family or chain.get("family") or "default"
    ms = metrics_for(metrics, chain["role"], lib=lib)
    ctx = {**ms.get("context", {}), **{k: v for k, v in (context or {}).items() if v not in (None, "")}}
    want, skip_ids = set(want or ()), set(skip_ids or ())
    unknown = (want | skip_ids) - set(atoms)
    if unknown:
        raise PostAtomError(f"没有这些原子: {', '.join(sorted(unknown))}")
    steps = [dict(s) for s in chain["steps"]]
    have = {s["atom"] for s in steps}
    order = lib["schema"]["stages"]
    for aid in sorted(want - have, key=lambda i: (order[atoms[i]["stage"]]["order"], atoms[i]["order"])):
        # 点名的不在链里：插到同阶段里 order 比它小的最后一条后面；还原电平永远在最后
        a = atoms[aid]
        key = (order[a["stage"]]["order"], a["order"])
        k = 0
        for i, s in enumerate(steps):
            b = atoms[s["atom"]]
            if b["id"] != "PRE.gain.restore-level" and (order[b["stage"]]["order"], b["order"]) <= key:
                k = i + 1
        steps.insert(k, {"atom": aid})
    out, done, offset = [], {}, 0.0
    for s in steps:
        a = atoms[s["atom"]]
        st = {"atom": a["id"], "name": a["name"], "stage": a["stage"], "what": a["what"], "fx": None if a["adapter"] == "none" else a["adapter"],
              "tool": a.get("tool"), "key_from": s.get("key") or a.get("key_from"), "verify": a["verify"], "fallback": a["fallback"], "ear": a.get("ear"),
              "status": "skip", "reason": "", "params": {}, "notes": [], "evidence": {}, "family": fam}
        out.append(st)
        named = a["id"] in want
        if a["id"] in skip_ids:
            st["reason"] = "这次不做（点名跳过）"
            continue
        if ms.get("silent"):
            st["reason"] = "这条轨是静音占位"
            continue
        if a.get("family") and fam != "default" and fam not in a["family"] and not named:
            st["reason"] = f"只用在 {'、'.join(a['family'])}"
            continue
        if a.get("family") and fam == "default" and not named and s.get("any_family") is not True:
            st["reason"] = f"只用在 {'、'.join(a['family'])}，现在是 default"
            continue
        when = s.get("when", a["when"])
        ok, why, ev = _when(when, ms, fam)
        changed = [i for i in a.get("recheck") or [] if i in done]
        if changed and not named:
            st["evidence"], st["preset"] = ev, s.get("preset")
            st["status"], st["reason"] = "recheck", f"{changed[0]} 会改变这个数（现在 {why}）"
            st["params"], st["notes"] = params_of(a, s.get("preset"), s.get("params"), ms, ev, offset)
            continue
        if named and not ok:
            ok, why = True, f"点名要做（{why}）" if when != "request" else "点名要做"
        st["evidence"] = ev
        if not ok:
            st["reason"] = why
            continue
        if not named:
            stop = None
            for c in [*(a.get("skip_if") or []), *(s.get("skip_if") or [])]:
                hit, txt, _ = _test(c, ms, fam)
                if hit:
                    stop = txt
                    break
            if stop:
                st["reason"] = f"虽然触发，但{stop}，不适合做"
                continue
        lack = [k for k in a.get("needs") or [] if k not in ctx]
        if lack:
            zh = lib["schema"]["context_keys"]
            st["reason"] = f"触发了，但缺 {'、'.join(lack)}（{'；'.join(zh.get(k, k) for k in lack)}）"
            continue
        clash = [c for c in done if c in (a.get("conflicts") or []) or a["id"] in (atoms[c].get("conflicts") or [])]
        if clash:
            st["reason"] = f"和前面的 {clash[0]} 冲突，只留前面那条"
            continue
        st["reason"] = why
        if a["adapter"] == "none":
            st["status"] = "manual"
            done[a["id"]] = True
            continue
        st["params"], st["notes"] = params_of(a, s.get("preset"), s.get("params"), ms, ev, offset)
        gone = [k for k, p in a["params"].items() if isinstance(p.get("from"), dict) and p["from"].get("grid_hz") and not st["params"][k]]
        if gone:
            st["reason"] = f"虽然触发，但量到的细线没有一条落在 {a['params'][gone[0]]['from']['grid_hz']:g} Hz 的倍数上，多半是音的谐波，不挖"
            st["params"], st["notes"] = {}, []
            continue
        for k in ("key", "scale"):
            if k in (a.get("needs") or []) and k in st["params"] and k in ctx:
                st["params"][k] = ctx[k]
        if "ir_path" in (a.get("needs") or []):
            st["params"]["path"] = ctx["ir_path"]
        st["preset"] = s.get("preset")
        if st["params"].get("note") and "bpm" not in ctx:
            st["reason"] = f"触发了，但用的是音符长度 {st['params']['note']}，缺 bpm"
            continue
        st["status"] = "run"
        done[a["id"]] = True
        lu = ms["m"].get("lufs_i")
        if a["adapter"] == "lufs_gain" and lu is not None:
            offset = min(max(st["params"]["target_lufs"] - lu, -st["params"].get("max_cut_db", 24)), st["params"].get("max_boost_db", 12))
        elif a["adapter"] == "gain":
            offset += st["params"]["gain_db"]
    # 工作电平和还原是一对：中间什么都没跑，就两步都省掉
    ids = [x["atom"] for x in out if x["status"] == "run"]
    if ids and set(ids) <= {"PRE.gain.work-level", "PRE.gain.restore-level"}:
        for x in out:
            if x["status"] == "run":
                x["status"], x["reason"] = "skip", "中间没有别的步骤要跑，不用调工作电平"
    return out


def id_list(text: str, lib: dict | None = None) -> list[str]:
    """逗号分开的原子号。带星号的换成库里对得上的全部，例如 SPC.* 是全部空间原子；对不上或写错的原样留着，由后面报“没有这些原子”。"""
    ids = (lib or load_library())["atoms"]
    out: list[str] = []
    for w in (w.strip() for w in re.split(r"[,，]", text)):
        if w:
            out += [i for i in ids if fnmatch.fnmatchcase(i, w)] or [w] if "*" in w else [w]
    return out


def space_atoms(chain: dict, lib: dict | None = None) -> list[str]:
    """一条返回里真正出混响、延迟的那几步。按 fx_registry 的 stage: space 认（reverb、delay、slapback、tape_echo、ir_reverb），以后加的自动算进来。"""
    import fx_registry

    lib = _lib(lib)
    return [s["atom"] for s in chain["steps"] if (a := lib["atoms"][s["atom"]]["adapter"]) != "none" and fx_registry.get(a).stage == "space"]


def return_skipped(name: str, family: str | None, skip_ids, lib: dict | None = None) -> str | None:
    """这条返回的混响、延迟是不是全被点名跳过了。是就给原因，不是给 None；只跳过返回里别的步骤（比如发送前去齿音）不算。"""
    space = space_atoms(load_chain(name, family, lib), lib)
    return f"点名跳过了 {'、'.join(space)}，这条返回不做，也不往里送" if space and set(space) <= set(skip_ids or ()) else None


def resolve_sends(chain: dict, metrics: dict, context: dict | None = None, lib: dict | None = None, skip_ids=()) -> list[dict]:
    """这条轨往哪几个返回送、送多少。返回 {to, level_db, run, reason}。level_db 是相对这条轨推子之后的电平。
    skip_ids 只放点名跳过的原子（2026-12-28）。"""
    lib = _lib(lib)
    ms = metrics_for(metrics, chain["role"], lib=lib)
    out = []
    for s in chain.get("sends") or []:
        row = {"to": s["to"], "level_db": s["level_db"], "run": True, "reason": "照预设送"}
        if s.get("when") is not None:
            ok, why, _ = _when(s["when"], ms, chain["family"])
            row.update(run=bool(ok), reason=why)
        for c in s.get("skip_if") or []:
            hit, txt, _ = _test(c, ms, chain["family"])
            if hit and row["run"]:
                row.update(run=False, reason=f"{txt}，不送")
        ret = load_chain(s["to"], chain["family"], lib)
        lack = sorted({k for t in ret["steps"] for k in lib["atoms"][t["atom"]].get("needs") or []} - set(context or {}) - {k for k in ("key", "scale")})
        if lack and row["run"]:
            row.update(run=False, reason=f"这个返回要 {'、'.join(lack)}")
        why = return_skipped(s["to"], chain["family"], skip_ids, lib)
        if why:
            row.update(run=False, reason=why)
        out.append(row)
    return out


def to_fx_chain(steps: list[dict]) -> list[dict]:
    """要跑的那几步，写成 fx_registry.apply_chain / sp.py fx apply --chain 认的样子。"""
    out = []
    for s in steps:
        if s["status"] != "run":
            continue
        note = s["name"] + (f"；键控用 {s['key_from']}" if s.get("key_from") else "")
        out.append({"fx": s["fx"], "params": s["params"], "atom": s["atom"], "note": note})
    return out


def chain_yaml(steps: list[dict], head: list[str] = ()) -> str:
    """把 to_fx_chain 的结果写成一份 YAML 文本，开头带说明。"""
    fx = to_fx_chain(steps)
    keys = list(dict.fromkeys(s["key_from"] for s in steps if s["status"] == "run" and s.get("key_from")))
    lines = [f"# {h}" for h in head]
    lines.append("# 用法：sp.py fx apply <输入.wav> --chain <这个文件> --out <输出.wav>" + (f" --sidechain <{keys[0]} 那条轨>" if keys else ""))
    if len(keys) > 1:
        lines.append(f"# 注意：这条链要 {'、'.join(keys)} 几条不同的键控轨，fx apply 一次只收一条：按 note 里写的拆成几段跑，或交给混音引擎")
    lines.append("chain:" + (" []" if not fx else ""))
    for s in fx:
        body = json.dumps({"fx": s["fx"], "params": s["params"], "atom": s["atom"], "note": s["note"]}, ensure_ascii=False)
        lines.append(f"  - {body}")
    return "\n".join(lines) + "\n"


def recheck(step: dict, metrics: dict, context: dict | None = None, lib: dict | None = None) -> dict:
    """status 是 recheck 的步骤，跑到它时用新量的数再判一次。返回新的一步（run 或 skip）。"""
    lib = _lib(lib)
    return resolve([{"atom": step["atom"], **({"preset": step["preset"]} if step.get("preset") else {})}], metrics, step.get("family"), context=context, lib=lib)[0]


# ====================================================================== 验收
def _flat(d) -> dict:
    if not d:
        return {}
    return d["m"] if d.get("_flat") else {k: v for k, v in (d["metrics"] if isinstance(d.get("metrics"), dict) else d).items()}


def _short(basis: str, name: str, op: str, lim, v: float) -> bool:
    """没过是因为“动得不够”还是“动过头”。动得不够时，减半只会更不够。变化量看方向：要求往某一边走却没走到，就是不够；只是限制别走太远的，是过头。"""
    if basis == "delta" and _is_num(lim):
        return op in (">", ">=") and lim >= 0 or op in ("<", "<=") and lim <= 0
    if name == "phrase_spread_change_lu" and _is_num(lim):
        return op in ("<", "<=") and lim <= 0
    return name == "null_residual_db" and (v < lim[0] if isinstance(lim, (list, tuple)) else op in (">", ">="))


def _check_one(c: dict, b: dict, a: dict, cmp_m: dict, delta: dict, family: str) -> dict:
    basis = c.get("basis", "after")
    op, lim, name = c.get("op"), c.get("value"), c["metric"]
    if c.get("rule"):
        r = _rules(family).get(c["rule"])
        if r and basis == "toward":
            lim = sum(r["value"]) / 2 if isinstance(r["value"], list) else r["value"]      # 区间的中点
        elif r:
            op, lim = _NEGATE[r["op"]], r["value"]
    row = {"metric": name, "basis": basis, "op": op, "limit": lim, "passed": None}
    if basis == "toward":
        v0, v1 = b.get(name), a.get(name)
        if v0 is None or v1 is None:
            return {**row, "op": "toward", "why": f"缺 {name}"}
        near = abs(v0 - lim) - abs(v1 - lim)
        by = float(c.get("by", 0.0))
        return {**row, "op": "toward", "value": v1, "before": v0, "passed": near >= by, "why": f"{name} {_fmt(v0)} → {_fmt(v1)}，离 {_fmt(lim)} {'近' if near >= 0 else '远'}了 {abs(near):.2f}（要至少近 {_fmt(by)}）"}
    if basis == "delta":
        if name in RAW_DELTA or name not in delta:
            v0, v1 = b.get(name), a.get(name)
            v = None if v0 is None or v1 is None else v1 - v0
        else:
            v = delta.get(name)
        what = f"{name} 变化"
    elif basis == "chain":
        v, what = cmp_m.get(name), f"整条链前后的 {name}"
    else:
        v = cmp_m.get(name)
        if v is None:
            v = a.get(name)
        what = name
    if v is None:
        return {**row, "why": f"缺 {what}"}
    ok = bool(_OPS[op](v, lim))
    return {**row, "value": round(float(v), 4), "passed": ok, "short": not ok and _short(basis, name, op, lim, v), "why": f"{what} {v:+.2f} {'满足' if ok else '没满足'} {op} {_fmt(lim)}" if basis == "delta" else f"{what}={_fmt(round(float(v), 3))} {'满足' if ok else '没满足'} {op} {_fmt(lim)}"}


def verify(step: dict | str, before_metrics: dict | None, after_metrics: dict | None, compare_metrics: dict | None = None,
           info: dict | None = None, family: str | None = None, lib: dict | None = None, chain_compare: dict | None = None) -> dict:
    """这一步做完有没有达到目的。

    step            resolve 出来的一步，或原子 id
    before / after  measure_track 的结果、metrics_for 的结果，或平铺的 {指标: 数}；轨间指标要把整曲一起重量再传进来
    compare_metrics post_measure.compare_versions 的整份结果（带 delta），或只有它的 metrics
    info            适配器返回的 info；写着 applied=False 时说明它自己判断不用动
    chain_compare   整条链的输入和到这一步为止的输出比（compare_versions 的结果）。basis: chain 的只认它，没给就是判不了
    返回 {passed, checks, why, action}。passed=None 表示判不了（缺数，或只能问用户）；action 是没过时该做什么；
    revert_to="chain" 表示要退回的是整条链的输入，不只是这一步。"""
    lib = _lib(lib)
    aid = step if isinstance(step, str) else step["atom"]
    atom = lib["atoms"].get(aid)
    if atom is None:
        raise PostAtomError(f"没有这条原子: {aid}")
    fam = family or (step.get("family") if isinstance(step, dict) else None) or "default"
    v = atom["verify"]
    res = {"atom": aid, "passed": None, "checks": [], "why": "", "action": None, "ear": atom.get("ear")}
    if info is not None and info.get("applied") is False:
        return {**res, "passed": True, "why": "处理器没找到要修的东西，没有动", "noop": True}
    if v.get("check"):
        return {**res, "why": f"人工核对：{v['check']}"}
    if v.get("ear"):
        return {**res, "why": "量不出来，用听题问用户"}
    c = compare_metrics or {}
    cm = c.get("metrics") if isinstance(c.get("metrics"), dict) else c
    delta = c.get("delta") or {}
    b, a = _flat(before_metrics), _flat(after_metrics)
    cc = chain_compare or {}
    cc = cc["metrics"] if isinstance(cc.get("metrics"), dict) else cc
    conds = [v, *(v.get("also") or [])]
    rows = [_check_one(x, b, a, cc if x.get("basis") == "chain" else cm or {}, delta, fam) for x in conds]
    res["checks"] = rows
    bad = [r for r in rows if r["passed"] is False]
    miss = [r for r in rows if r["passed"] is None]
    if bad:
        zh = {"bypass": "旁路这一步", "halve": "减半再试一次，还不过就旁路", "revert": "退回这一步之前的文件"}
        halved = isinstance(step, dict) and step.get("halved")
        short = any(r.get("short") for r in bad)
        res.update(passed=False, why="；".join(r["why"] for r in bad), action="bypass" if atom["fallback"] == "halve" and (halved or short) else atom["fallback"])
        res["action_zh"] = zh[res["action"]] + ("：没动到要求的量，减半只会更少" if atom["fallback"] == "halve" and short and not halved else "")
        if any(r["passed"] is False and x.get("basis") == "chain" for r, x in zip(rows, conds)):
            # 只撤这一步，前面“工作电平”加的增益就留在轨上了
            res.update(revert_to="chain", action_zh="整条链都退回，用链的输入文件；只撤这一步会留下没还原的电平")
    elif rows[0]["passed"] is None:
        res.update(passed=None, why="；".join(r["why"] for r in miss))
    else:
        res.update(passed=True, why="；".join(r["why"] for r in rows))
    return res


# ====================================================================== 旁表
_OWN: dict[str, str] | None = None


def for_atoms(ids, lib: dict | None = None) -> list[dict]:
    """音乐原子对应的本地做法。返回每个 id 一行：{id, found, how, post, sends, stems, ear, why_none}。"""
    lib = _lib(lib)
    loc = lib["local"]
    m, none = loc.get("map") or {}, loc.get("why_none") or {}
    out = []
    for i in ids:
        if i in m:
            out.append({"id": i, "found": True, **m[i]})
        elif i in none:
            out.append({"id": i, "found": False, "why_none": none[i]})
        else:
            row = {"id": i, "found": False, "why_none": None}
            txt = _own_local_post(i)
            if txt:                                   # 旁表没有，但原子自己写了时间轴手法（配方 L1–L20）：把那句和手法名给出来
                row.update(own=txt, recipes=list(dict.fromkeys(re.findall(r"配方 (L\d+)", txt))))
            out.append(row)
    return out


def _own_local_post(aid: str) -> str | None:
    """音乐原子自己的 suno.local_post（整库只读一次）。"""
    global _OWN
    if _OWN is None:
        import atoms as A  # noqa: PLC0415

        _, music = A.load_library(A.DEFAULT_ROOT)
        _OWN = {k: str((a.get("suno") or {}).get("local_post") or "").strip() for k, a in music.items()}
    return _OWN.get(aid) or None


def how_text(row: dict, lib: dict | None = None) -> str:
    """for_atoms 的一行写成一句话（本地后期单用）。"""
    if row.get("why_none"):
        return f"本地做不了：{row['why_none']}"
    if not row.get("found"):
        own, rec = row.get("own") or "", row.get("recipes") or []
        return own + (f"（{'、'.join(rec)} 见 references/post/local-moves.md，用 sp.py moves）" if rec else "")
    lib = _lib(lib)
    bits = [lib["atoms"][_step(q)["atom"]]["name"] + f" `{_step(q)['atom']}`" for q in row.get("post") or []]
    bits += [f"送返回 {s['to']} {s['level_db']:+g} dB" for s in row.get("sends") or []]
    return row["how"] + (f"（{'；'.join(bits)}）" if bits else "")


# ====================================================================== 核对
class Report:
    def __init__(self) -> None:
        self.errors: list[tuple[str, str]] = []
        self.warns: list[tuple[str, str]] = []

    def err(self, where, msg) -> None:
        self.errors.append((str(where), msg))

    def warn(self, where, msg) -> None:
        self.warns.append((str(where), msg))


_num = _is_num


def _check_value(where: str, k: str, v, spec, R: Report) -> None:
    """值合不合适配器登记的样子。"""
    if spec.choices:
        if v not in spec.choices:
            R.err(where, f"{k}={v!r} 不在适配器的选项里: {list(spec.choices)}")
    elif isinstance(spec.default, bool):
        if not isinstance(v, bool):
            R.err(where, f"{k} 要写 true 或 false")
    elif isinstance(spec.default, str):
        if not isinstance(v, str):
            R.err(where, f"{k} 要写文字")
    elif isinstance(spec.default, (list, tuple)) or spec.default is None and not _num(v):
        if not isinstance(v, (list, type(None), dict, str)):
            R.err(where, f"{k} 要写列表")
    elif not _num(v):
        R.err(where, f"{k} 要写数")
    elif (spec.lo is not None and v < spec.lo) or (spec.hi is not None and v > spec.hi):
        R.err(where, f"{k}={_fmt(v)} 超出适配器范围 [{_fmt(spec.lo)}, {_fmt(spec.hi)}]")


def _check_cond(where: str, c, schema: dict, R: Report, atom_family=None, ops=None, allow_scope=True) -> None:
    import post_measure as pm
    ops = ops or schema["when_ops"]
    if not isinstance(c, dict):
        R.err(where, "条件要写 {metric, op, value}")
        return
    extra = set(c) - {"metric", "op", "value", "rule", "of", "scope", "also", "basis", "by"}
    if extra:
        R.err(where, f"条件里有不认识的键: {', '.join(sorted(extra))}")
    m = c.get("metric")
    d = pm.METRICS.get(m)
    if d is None:
        R.err(where, f"没有这个指标: {m}")
        return
    if c.get("op") not in ops:
        R.err(where, f"op 只能是 {', '.join(ops)}，现在是 {c.get('op')!r}")
        return
    pair = c["op"] in ("outside", "inside")
    val = c.get("value")
    if pair and not (isinstance(val, list) and len(val) == 2 and all(_num(x) for x in val) and val[0] < val[1]):
        R.err(where, f"{m}: {c['op']} 要配 [下, 上]")
    if not pair and not _num(val):
        R.err(where, f"{m}: value 要是数")
    if c.get("of") not in (None, "mix", "source"):
        R.err(where, "of 只能写 mix 或 source")
    if c.get("scope") not in (None, "section"):
        R.err(where, "scope 只能写 section")
    if c.get("scope") == "section" and not allow_scope:
        R.err(where, "这里不能用 scope: section")
    if c.get("rule"):
        fams = ["default"] if c["rule"] in _rules("default") else list(atom_family or [])
        found = [(_rules(f).get(c["rule"]), f) for f in fams if _rules(f).get(c["rule"])]
        if not found:
            R.err(where, f"targets 里没有规则 {c['rule']}")
        else:
            r, f = found[0]
            same = r["metric"] == m and ((r["op"] == c["op"] and r["value"] == val) or (_NEGATE[r["op"]] == c["op"] and r["value"] == val))
            if not same:
                R.err(where, f"和 targets/{f}.yaml 的规则 {c['rule']} 对不上：那里是 {r['metric']} {r['op']} {_fmt(r['value'])}")


def _check_when(where: str, w, schema: dict, R: Report, fam=None) -> None:
    import post_measure as pm
    if isinstance(w, str):
        if w not in schema["when_words"]:
            R.err(where, f"when 只能写 {'、'.join(schema['when_words'])}，或条件")
        return
    if not isinstance(w, dict):
        R.err(where, "when 要写 always、request 或条件")
        return
    for c in [w, *(w.get("also") or [])]:
        _check_cond(f"{where}.when", c, schema, R, fam)
        d = pm.METRICS.get(c.get("metric")) if isinstance(c, dict) else None
        if d is not None and d.scope == "compare":
            R.err(where, f"when 不能用处理前后对比的指标 {c['metric']}")


def _check_verify(where: str, a: dict, schema: dict, R: Report) -> None:
    v = a.get("verify")
    none = a.get("adapter") == "none"
    if not isinstance(v, dict):
        R.err(where, "verify 要写映射")
        return
    if "check" in v:
        if not none:
            R.err(where, "verify.check 只给 adapter: none 的交付件用")
        if set(v) != {"check"} or not str(v["check"]).strip():
            R.err(where, "verify.check 要单独写一句话")
        return
    if "ear" in v:
        if not a.get("ear"):
            R.err(where, "verify 写了 ear，却没有 ear 题")
        if not (none or a.get("when") == "request"):
            R.err(where, "有适配器又是测量触发的，不能只靠听来验收")
        return
    for c in [v, *(v.get("also") or [])]:
        if not isinstance(c, dict):
            R.err(where, "verify.also 里每条要是映射")
            continue
        basis = c.get("basis", "after")
        if basis not in schema["verify_basis"]:
            R.err(where, f"verify.basis 只能是 {', '.join(schema['verify_basis'])}")
        if basis == "toward":
            if not _num(c.get("value")) or not _num(c.get("by")):
                R.err(where, "toward 要写 value（目标）和 by（至少靠近多少）")
            _check_cond(f"{where}.verify", {"metric": c.get("metric"), "op": ">", "value": 0}, schema, R)
            if c.get("rule") and _rules("default").get(c["rule"], {}).get("metric") != c.get("metric"):
                R.err(where, f"toward 的规则 {c['rule']} 不在 targets/default.yaml 里，或指标不同")
            continue
        _check_cond(f"{where}.verify", c, schema, R, a.get("family"), schema["verify_ops"], allow_scope=False)
        import post_measure as pm
        d = pm.METRICS.get(c.get("metric"))
        if d is not None and basis == "delta" and d.scope == "compare":
            R.err(where, f"{c['metric']} 本身就是前后对比，basis 不用写 delta")


def _check_ear(where: str, q, R: Report) -> None:
    if not isinstance(q, dict) or not q.get("question") or not isinstance(q.get("options"), list):
        R.err(where, "ear 要写 {question, options}")
        return
    if not 2 <= len(q["options"]) <= 3:
        R.err(where, f"ear 要 2 到 3 个选项，现在 {len(q['options'])} 个")


def _check_atom(a: dict, lib: dict, adapters: dict, R: Report) -> None:
    schema, aid = lib["schema"], a["id"]
    f = schema["fields"]
    keys = {k for k in a if not k.startswith("_")}
    for k in f["required"]:
        if k not in a or a[k] is None or (a[k] in ("", []) and k not in ("conflicts",)) or (k == "params" and not isinstance(a[k], dict)):
            if not (k == "params" and a.get(k) == {}):
                R.err(aid, f"缺字段 {k}")
    extra = keys - set(f["required"]) - set(f["optional"])
    if extra:
        R.err(aid, f"不认识的字段: {', '.join(sorted(extra))}")
    if keys & {"name", "what"} != {"name", "what"} or not {"stage", "roles", "adapter", "when", "verify"} <= keys:
        return
    st = schema["stages"].get(a["stage"])
    if st is None:
        R.err(aid, f"没有这个阶段: {a['stage']}")
    else:
        if not re.fullmatch(rf"{st['prefix']}\.[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)+", aid):
            R.err(aid, f"id 要写成 {st['prefix']}.类.名（小写、连字符）")
        if a["_file"] != f"{a['stage']}.yaml":
            R.err(aid, f"阶段是 {a['stage']}，却写在 {a['_file']} 里")
    known = set(schema["roles"]) | set(schema["role_groups"])
    for r in a["roles"] if isinstance(a["roles"], list) else [a["roles"]]:
        if r not in known:
            R.err(aid, f"没有这个角色: {r}")
    if a.get("status") not in schema["statuses"]:
        R.err(aid, f"status 只能是 {', '.join(schema['statuses'])}")
    if not str(a.get("source") or "").strip():
        R.err(aid, "source 不能空")
    if a.get("fallback") not in schema["fallbacks"]:
        R.err(aid, f"fallback 只能是 {', '.join(schema['fallbacks'])}")
    if not _num(a.get("order")):
        R.err(aid, "order 要是数")
    for fam in a.get("family") or []:
        if fam not in schema["families"] or fam == "default":
            R.err(aid, f"family 里没有 {fam}（default 不用写）")
    for c in a.get("conflicts") or []:
        if c not in lib["atoms"]:
            R.err(aid, f"conflicts 里的 {c} 不存在")
        elif c == aid:
            R.err(aid, "conflicts 写了自己")
    for c in a.get("recheck") or []:
        if c not in lib["atoms"]:
            R.err(aid, f"recheck 里的 {c} 不存在")
    for k in a.get("needs") or []:
        if k not in schema["context_keys"]:
            R.err(aid, f"needs 里没有登记 {k}")
    if a.get("key_from") and a["key_from"] not in schema["key_sources"]:
        R.err(aid, f"key_from 只能是 {', '.join(schema['key_sources'])}")
    if a.get("ear") is not None:
        _check_ear(aid, a["ear"], R)
    _check_when(aid, a["when"], schema, R, a.get("family"))
    for c in a.get("skip_if") or []:
        _check_cond(f"{aid}.skip_if", c, schema, R, a.get("family"))
    _check_verify(aid, a, schema, R)
    # 适配器和参数
    if a["adapter"] == "none":
        t = str(a.get("tool") or "")
        if not t.startswith(tuple(schema["tool_prefixes"])):
            R.err(aid, f"adapter 是 none，要写 tool，开头是 {'、'.join(schema['tool_prefixes'])}")
        import sp
        for cmd in re.findall(r"sp\.py ([a-z0-9-]+)", t):
            if cmd not in sp.COMMANDS and cmd not in schema["planned_commands"]:
                R.err(aid, f"tool 里的 sp.py {cmd} 没有这个命令；还没做成命令的写“没有命令：手工怎么做”")
        if a.get("params"):
            R.err(aid, "adapter 是 none 的不写 params")
        return
    if a.get("tool"):
        R.err(aid, "有适配器的不写 tool")
    ad = adapters.get(a["adapter"])
    if ad is None:
        R.err(aid, f"没有这个适配器: {a['adapter']}")
        return
    for k, p in (a.get("params") or {}).items():
        spec = ad.params.get(k)
        if spec is None:
            R.err(aid, f"适配器 {ad.name} 没有参数 {k}")
            continue
        if not isinstance(p, dict) or "value" not in p:
            R.err(aid, f"参数 {k} 要写 {{value, …}}")
            continue
        bad = set(p) - {"value", "unit", "range", "choices", "from"}
        if bad:
            R.err(aid, f"参数 {k} 有不认识的键: {', '.join(sorted(bad))}")
        _check_value(aid, k, p["value"], spec, R)
        if isinstance(p["value"], list) and "from" in p:
            b = p["from"]
            if not isinstance(b, dict) or set(b) != {"detail", "grid_hz", "tol_hz", "q"} or not all(_num(b[x]) and b[x] > 0 for x in ("grid_hz", "tol_hz", "q")):
                R.err(aid, f"参数 {k} 是列表，from 要写 {{detail, grid_hz, tol_hz, q}}")
        if spec.choices or isinstance(p["value"], (bool, str, list, dict)) or p["value"] is None:
            continue
        unit = (spec.unit or "").strip() or "无"
        if p.get("unit") != unit:
            R.err(aid, f"参数 {k} 的单位要写 {unit}，现在是 {p.get('unit')}")
        if p.get("unit") not in schema["units"]:
            R.err(aid, f"单位 {p.get('unit')} 不在 schema 的清单里")
        rg = p.get("range")
        if not (isinstance(rg, list) and len(rg) == 2 and all(_num(x) for x in rg) and rg[0] <= rg[1]):
            R.err(aid, f"参数 {k} 要写 range: [下, 上]")
            continue
        for x in rg:
            _check_value(aid, f"{k} 的推荐范围 {_fmt(x)}", x, spec, R)
        if not rg[0] <= p["value"] <= rg[1]:
            R.err(aid, f"参数 {k}={_fmt(p['value'])} 不在自己写的范围 {_fmt(rg)} 里")
        if "from" in p:
            b = p["from"]
            import post_measure as pm
            if not isinstance(b, dict) or bool(b.get("metric")) == bool(b.get("detail")):
                R.err(aid, f"参数 {k} 的 from 要写 metric 或 detail 其中一个")
            elif b.get("metric") and b["metric"] not in pm.METRICS:
                R.err(aid, f"参数 {k} 的 from 用了不存在的指标 {b['metric']}")
    for name, pre in (a.get("presets") or {}).items():
        for k, v in (pre or {}).items():
            _check_over(f"{aid}.presets.{name}", a, k, v, ad, R)
    for k in a.get("amount") or []:
        if k not in (a.get("params") or {}):
            R.err(aid, f"amount 里的 {k} 不是它的参数")
    if a.get("fallback") == "halve" and not a.get("amount"):
        R.err(aid, "fallback 是 halve，要写 amount")
    if a.get("use") not in (None, *schema["uses"]):
        R.err(aid, f"use 只能是 {', '.join(schema['uses'])}")
    if a.get("use") == "return" and "mix" in ad.params and ad.stage == "space" and (a["params"].get("mix") or {}).get("value") != 1:
        R.err(aid, "当返回用的混响和延迟要写 mix = 1")
    if "sidechain" in ad.needs and not a.get("key_from"):
        R.err(aid, f"{ad.name} 要侧链，写 key_from")
    if (a["params"].get("key") or {}).get("value") == "sidechain" and not a.get("key_from"):
        R.err(aid, "key 是 sidechain，要写 key_from")
    note = (a["params"].get("note") or {}).get("value")
    if note and "bpm" not in (a.get("needs") or []):
        R.err(aid, "note 是音符长度，要写 needs: [bpm]")


def _check_over(where: str, a: dict, k: str, v, ad, R: Report) -> None:
    """预设和链里写死的参数：要在适配器范围里，也要在这条原子的推荐范围里。"""
    p = (a.get("params") or {}).get(k)
    if p is None:
        R.err(where, f"{a['id']} 没有参数 {k}")
        return
    _check_value(where, k, v, ad.params[k], R)
    if _num(v) and isinstance(p.get("range"), list) and not p["range"][0] <= v <= p["range"][1]:
        R.warn(where, f"{k}={_fmt(v)} 不在 {a['id']} 的推荐范围 {_fmt(p['range'])} 里")


def _check_chain(name: str, doc: dict, kind: str, lib: dict, adapters: dict, R: Report) -> None:
    schema, atoms = lib["schema"], lib["atoms"]
    where0 = f"chains/{doc.get('_file', 'routing.yaml')}:{name}"
    fams = doc.get("families") or {}
    if "default" not in fams:
        R.err(where0, "要有 default")
        return
    extra = set(doc) - {"role", "name", "bus", "families", "_file", "members", "to", "return_db", "why", "version"}
    if extra:
        R.err(where0, f"不认识的键: {', '.join(sorted(extra))}")
    if not doc.get("name"):
        R.err(where0, "缺 name")
    role = "returns" if kind == "return" else name
    for fam, f in fams.items():
        where = f"{where0}:{fam}"
        if fam not in schema["families"]:
            R.err(where, "没有这个流派族")
            continue
        if fam != "default" and not (f or {}).get("extends"):
            R.err(where, "除 default 以外都要写 extends")
        bad = set(f or {}) - {"extends", "steps", "sends", "set", "add", "remove", "set_sends", "why"}
        if bad:
            R.err(where, f"不认识的键: {', '.join(sorted(bad))}")
        try:
            steps, sends, _ = _expand(copy.deepcopy(doc), fam)
        except PostAtomError as e:
            R.err(where, str(e))
            continue
        seen, last = set(), None
        for s in steps:
            aid = s.get("atom")
            a = atoms.get(aid)
            if a is None:
                R.err(where, f"链里的 {aid} 不存在")
                continue
            bad = set(s) - {"atom", "params", "preset", "when", "skip_if", "key", "why", "any_family", "reorder"}
            if bad:
                R.err(where, f"{aid} 有不认识的键: {', '.join(sorted(bad))}")
            if aid in seen:
                R.err(where, f"{aid} 在链里出现两次")
            seen.add(aid)
            if role not in roles_of(schema, a["roles"]):
                R.err(where, f"{aid} 不适用于 {role}")
            if s.get("preset") and s["preset"] not in (a.get("presets") or {}):
                R.err(where, f"{aid} 没有预设 {s['preset']}")
            if a["adapter"] in adapters:
                for k, v in (s.get("params") or {}).items():
                    _check_over(f"{where}:{aid}", a, k, v, adapters[a["adapter"]], R)
            if s.get("when") is not None:
                _check_when(f"{where}:{aid}", s["when"], schema, R, a.get("family"))
            for c in s.get("skip_if") or []:
                _check_cond(f"{where}:{aid}.skip_if", c, schema, R)
            if s.get("key") and s["key"] not in schema["key_sources"]:
                R.err(where, f"{aid} 的 key 只能是 {', '.join(schema['key_sources'])}")
            if last and last["stage"] == a["stage"] and last["order"] > a["order"] and not s.get("reorder"):
                R.err(where, f"{aid}（order {a['order']}）排在同阶段的 {last['id']}（order {last['order']}）后面；是有意的就写 reorder: 理由")
            last = a
        if kind == "role" and schema["roles"].get(name, {}).get("kind") == "track":
            ids = [s["atom"] for s in steps]
            if ("PRE.gain.work-level" in ids) != ("PRE.gain.restore-level" in ids):
                R.err(where, "工作电平和还原电平要成对")
        to_seen = set()
        for s in sends:
            bad = set(s) - {"to", "level_db", "when", "skip_if", "why"}
            if bad:
                R.err(where, f"发送有不认识的键: {', '.join(sorted(bad))}")
            if s.get("to") not in (lib["routing"].get("returns") or {}):
                R.err(where, f"发送的去处 {s.get('to')} 不在 routing.yaml 的 returns 里")
            if s.get("to") in to_seen:
                R.err(where, f"发送 {s.get('to')} 写了两次")
            to_seen.add(s.get("to"))
            if not _num(s.get("level_db")) or not -60 <= s["level_db"] <= 6:
                R.err(where, f"发送 {s.get('to')} 的 level_db 要在 -60 到 6 之间")
            if s.get("when") is not None:
                _check_when(f"{where}:发送 {s.get('to')}", s["when"], schema, R)
            for c in s.get("skip_if") or []:
                _check_cond(f"{where}:发送 {s.get('to')}.skip_if", c, schema, R)


def _check_local(lib: dict, adapters: dict, R: Report, music_ids: set[str] | None) -> None:
    loc, atoms, schema = lib["local"], lib["atoms"], lib["schema"]
    where = "local-post.yaml"
    if not loc:
        R.err(where, "没有这个文件，或是空的")
        return
    m, none = loc.get("map") or {}, loc.get("why_none") or {}
    both = set(m) & set(none)
    if both:
        R.err(where, f"同时写在 map 和 why_none 里: {', '.join(sorted(both))}")
    returns = lib["routing"].get("returns") or {}
    for i, row in {**m, **{k: None for k in none}}.items():
        if music_ids is not None and i not in music_ids:
            R.err(f"{where}:{i}", "音乐原子库里没有这个 id")
        if row is None:
            if not str(none.get(i) or "").strip():
                R.err(f"{where}:{i}", "why_none 要写原因")
            continue
        w = f"{where}:{i}"
        bad = set(row) - {"how", "stems", "post", "sends", "ear", "status"}
        if bad:
            R.err(w, f"不认识的键: {', '.join(sorted(bad))}")
        if not str(row.get("how") or "").strip():
            R.err(w, "缺 how（Suno 没做到时本地怎么补）")
        if not row.get("post") and not row.get("sends"):
            R.err(w, "post 和 sends 至少写一个；做不了的写进 why_none")
        for r in row.get("stems") or []:
            if r not in schema["roles"]:
                R.err(w, f"stems 里没有 {r} 这个角色")
        for p in row.get("post") or []:
            aid = p.get("atom") if isinstance(p, dict) else p
            a = atoms.get(aid)
            if a is None:
                R.err(w, f"后期原子 {aid} 不存在")
                continue
            if isinstance(p, dict):
                bad = set(p) - {"atom", "roles", "params", "preset", "where"}
                if bad:
                    R.err(w, f"{aid} 有不认识的键: {', '.join(sorted(bad))}")
                ok = roles_of(schema, a["roles"])
                for r in p.get("roles") or []:
                    if r not in ok:
                        R.err(w, f"{aid} 不适用于 {r}")
                if p.get("preset") and p["preset"] not in (a.get("presets") or {}):
                    R.err(w, f"{aid} 没有预设 {p['preset']}")
                for k, v in (p.get("params") or {}).items():
                    if a["adapter"] == "none":
                        R.err(w, f"{aid} 没有适配器，不能写参数")
                        break
                    _check_over(f"{w}:{aid}", a, k, v, adapters[a["adapter"]], R)
        for s in row.get("sends") or []:
            if s.get("to") not in returns:
                R.err(w, f"发送的去处 {s.get('to')} 不在 returns 里")
            if not _num(s.get("level_db")):
                R.err(w, "发送要写 level_db")
            for r in s.get("from") or []:
                if r not in schema["roles"]:
                    R.err(w, f"发送的 from 里没有 {r}")
        if row.get("ear") is not None:
            _check_ear(w, row["ear"], R)


def _texts(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from _texts(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from _texts(v)


def _check_banned(lib: dict, R: Report) -> None:
    """只为音质和制作意图服务：出现去水印、躲检测一类用途就报错。写“不做这件事”的说明不算，所以只查 name、what、how、notes。"""
    words = [w.lower() for w in lib["schema"].get("banned") or []]
    items = [(i, [a.get(k) for k in ("id", "name", "what", "notes", "tool")]) for i, a in lib["atoms"].items()]
    items += [(f"chains:{k}", [{x: y for x, y in d.items() if x != "_file"}]) for k, d in lib["chains"].items()]
    items += [("chains:routing", [lib["routing"]])]
    items += [(f"local-post.yaml:{i}", [row]) for i, row in ((lib["local"].get("map") or {}).items())]
    for where, objs in items:
        t = " ".join(_texts(objs)).lower()
        for w in words:
            if w in t:
                R.err(where, f"出现禁用的用途: {w}")


def check(lib: dict | None = None, music: bool = True) -> Report:
    """核对全库，返回 Report（errors、warns）。"""
    import fx_registry
    lib = lib or load_library()
    R = Report()
    adapters = fx_registry.adapters()
    for w, m in lib["bad"]:
        R.err(w, m)
    for i, f1, f2 in lib["dup"]:
        R.err(i, f"id 重复（{f1} 和 {f2}）")
    schema = lib["schema"]
    n = len(lib["atoms"])
    for st in schema["stages"]:
        if not any(a.get("stage") == st for a in lib["atoms"].values()):
            R.err(st, "这个阶段一条原子都没有")
    for a in lib["atoms"].values():
        _check_atom(a, lib, adapters, R)
    names: dict[str, str] = {}
    for a in lib["atoms"].values():
        k = str(a.get("name"))
        if k in names:
            R.warn(a["id"], f"和 {names[k]} 同名：{k}")
        names.setdefault(k, a["id"])
    want = [r for r, d in schema["roles"].items() if d["kind"] in ("track", "whole")]
    for r in want:
        if r not in lib["chains"]:
            R.err(f"chains/{r}.yaml", "这个角色没有链预设")
    for name, doc in lib["chains"].items():
        if name not in schema["roles"]:
            R.err(f"chains/{doc['_file']}", f"没有这个角色: {name}")
            continue
        _check_chain(name, doc, "role", lib, adapters, R)
    for kind in ("buses", "returns"):
        for name, doc in (lib["routing"].get(kind) or {}).items():
            _check_chain(name, doc, "return" if kind == "returns" else "bus", lib, adapters, R)
    for b, doc in (lib["routing"].get("buses") or {}).items():
        if b not in schema["roles"]:
            R.err(f"routing.yaml:{b}", "没有这个总线角色")
        for r in doc.get("members") or []:
            if r not in schema["roles"]:
                R.err(f"routing.yaml:{b}", f"成员 {r} 不是登记过的角色")
    used = {s["atom"] for name in [*lib["chains"], *(lib["routing"].get("buses") or {}), *(lib["routing"].get("returns") or {})]
            for fam in (_chain_doc(lib, name)[0].get("families") or {}) for s in _try_steps(lib, name, fam)}
    local_used = {(p["atom"] if isinstance(p, dict) else p) for row in (lib["local"].get("map") or {}).values() for p in row.get("post") or []}
    for a in lib["atoms"].values():
        if a.get("adapter") != "none" and a.get("when") not in ("request",) and a["id"] not in used and a["id"] not in local_used and a.get("stage") != "upgrade":
            R.warn(a["id"], "没有任何链或旁表用到它")
    ids = None
    if music:
        import atoms as music_atoms
        ids = set(music_atoms.load_library()[1])
    _check_local(lib, adapters, R, ids)
    _check_banned(lib, R)
    R.counts = {"atoms": n, "chains": len(lib["chains"]), "buses": len(lib["routing"].get("buses") or {}), "returns": len(lib["routing"].get("returns") or {}),
                "local": len(lib["local"].get("map") or {}), "why_none": len(lib["local"].get("why_none") or {})}
    return R


def _try_steps(lib: dict, name: str, fam: str) -> list[dict]:
    try:
        return _expand(copy.deepcopy(_chain_doc(lib, name)[0]), fam)[0]
    except PostAtomError:
        return []


# ====================================================================== 命令
def _cond_text(w) -> str:
    if isinstance(w, str):
        return {"always": "恒做", "request": "点名才做"}[w]
    out = []
    for c in [w, *(w.get("also") or [])]:
        pre = {"mix": "整曲 ", "source": "来源轨 "}.get(c.get("of"), "") + ("某一段 " if c.get("scope") == "section" else "")
        out.append(f"{pre}{c['metric']} {c['op']} {_fmt(c['value'])}" + (f"（规则 {c['rule']}，按族换数）" if c.get("rule") else ""))
    return " 且 ".join(out)


def _verify_text(v: dict) -> str:
    if "check" in v:
        return "人工核对：" + v["check"]
    if "ear" in v:
        return "用听题问用户"
    out = []
    for c in [v, *(v.get("also") or [])]:
        b = c.get("basis", "after")
        if b == "toward":
            out.append(f"{c['metric']} 离 {_fmt(c['value'])} 至少近 {_fmt(c['by'])}" + (f"（目标按规则 {c['rule']} 的区间中点换）" if c.get("rule") else ""))
        else:
            out.append({"delta": "变化 ", "chain": "整条链前后 "}.get(b, "") + f"{c['metric']} {c['op']} {_fmt(c['value'])}" + (f"（规则 {c['rule']}）" if c.get("rule") else ""))
    return " 且 ".join(out)


def _show(a: dict) -> str:
    L = [f"{a['id']}  {a['name']}", f"  {a['what']}", f"  阶段 {a['stage']}  角色 {' '.join(a['roles'])}" + (f"  流派族 {' '.join(a['family'])}" if a.get("family") else "")]
    L.append(f"  适配器 {a['adapter']}" + (f"  工具：{a['tool']}" if a.get("tool") else "") + (f"  键控 {a['key_from']}" if a.get("key_from") else ""))
    for k, p in a["params"].items():
        t = f"    {k} = {_fmt(p['value'])}"
        if p.get("range"):
            t += f" {p['unit'] if p['unit'] != '无' else ''}  推荐 {_fmt(p['range'])}"
        if p.get("from"):
            b = p["from"]
            t += f"  取自 detail.{b['detail']}：{b['grid_hz']:g} Hz 倍数 ±{b['tol_hz']:g} Hz 的每条一段陷波，q {b['q']:g}" if b.get("grid_hz") else f"  取自 {b.get('metric') or 'detail.' + b['detail']}" + (f" × {b['scale']:g}" if b.get("scale") else "") + (f" + {b['offset']}" if b.get("offset") is not None else "")
        L.append(t)
    for n, p in (a.get("presets") or {}).items():
        L.append(f"    预设 {n}: " + " ".join(f"{k}={_fmt(v) if not isinstance(v, list) else json.dumps(v, ensure_ascii=False)}" for k, v in p.items()))
    L.append(f"  触发 {_cond_text(a['when'])}")
    for c in a.get("skip_if") or []:
        L.append(f"  不做 {_cond_text(c)}")
    L.append(f"  验收 {_verify_text(a['verify'])}")
    L.append(f"  没过 {a['fallback']}" + (f"（减半 {' '.join(a['amount'])}）" if a.get("amount") else "") + f"  顺序 {a['order']}" + (f"  冲突 {' '.join(a['conflicts'])}" if a.get("conflicts") else ""))
    if a.get("needs"):
        L.append(f"  要给 {' '.join(a['needs'])}")
    if a.get("ear"):
        L.append(f"  听题 {a['ear']['question']}  " + " / ".join(f"{'ABC'[i]} {o}" for i, o in enumerate(a["ear"]["options"])))
    if a.get("notes"):
        L.append(f"  备注 {a['notes']}")
    L.append(f"  出处 {a['source']}（{a['status']}）")
    return "\n".join(L)


def _stats(lib: dict) -> str:
    A = list(lib["atoms"].values())
    L = [f"后期原子 {len(A)} 条，能直接跑的 {sum(a['adapter'] != 'none' for a in A)} 条，要别的命令或手工做的 {sum(a['adapter'] == 'none' for a in A)} 条"]
    for st, d in lib["schema"]["stages"].items():
        R = [a for a in A if a["stage"] == st]
        L.append(f"  {st:8} {d['name']}  {len(R)} 条（能跑 {sum(a['adapter'] != 'none' for a in R)}，测量触发 {sum(isinstance(a['when'], dict) for a in R)}，点名 {sum(a['when'] == 'request' for a in R)}，恒做 {sum(a['when'] == 'always' for a in R)}）")
    use: dict[str, int] = {}
    for a in A:
        use[a["adapter"]] = use.get(a["adapter"], 0) + 1
    L.append("  适配器 " + "、".join(f"{k} {n}" for k, n in sorted(use.items(), key=lambda t: -t[1]) if k != "none"))
    fams = {n: [f for f in (d.get("families") or {}) if f != "default"] for n, d in lib["chains"].items()}
    L.append(f"链预设 {len(lib['chains'])} 个角色、{sum(1 + len(v) for v in fams.values())} 份写法；总线 {len(lib['routing'].get('buses') or {})}，返回 {len(lib['routing'].get('returns') or {})}")
    L.append(f"旁表 {len(lib['local'].get('map') or {})} 条音乐原子接上了本地做法，{len(lib['local'].get('why_none') or {})} 条写明做不了")
    L.append("所有数值都是待确认假设（status: assumption），没有盲听过。")
    return "\n".join(L)


def _uses_metric(a: dict, m: str) -> bool:
    def conds(w):
        return [w, *(w.get("also") or [])] if isinstance(w, dict) else []
    return any(c.get("metric") == m for c in [*conds(a["when"]), *(a.get("skip_if") or []), *conds(a["verify"])]) or any((p.get("from") or {}).get("metric") == m for p in a["params"].values())


def _query(lib: dict, args) -> list[dict]:
    out = []
    for a in lib["atoms"].values():
        if args.stage and a["stage"] != args.stage:
            continue
        if args.role and args.role not in roles_of(lib["schema"], a["roles"]):
            continue
        if args.family and args.family != "default" and a.get("family") and args.family not in a["family"]:
            continue
        if args.metric and not _uses_metric(a, args.metric):
            continue
        if args.adapter and a["adapter"] != args.adapter:
            continue
        if args.text and args.text.lower() not in " ".join(str(a.get(k) or "") for k in ("id", "name", "what", "notes", "tool", "source")).lower():
            continue
        out.append(a)
    return out


def _clean(a: dict) -> dict:
    return {k: v for k, v in a.items() if not k.startswith("_")}


def _chain_text(ch: dict, lib: dict) -> str:
    L = [f"{ch['role']}  {ch['name']}  流派族 {ch['family']}（继承 {' → '.join(ch['extends_path'])}）" + (f"  送到 {ch['bus'] or ch['to']}" if ch.get("bus") or ch.get("to") else "")]
    if ch.get("members"):
        L.append(f"  成员 {' '.join(ch['members'])}")
    for i, s in enumerate(ch["steps"], 1):
        a = lib["atoms"][s["atom"]]
        ex = (f"  预设 {s['preset']}" if s.get("preset") else "") + (f"  {json.dumps(s['params'], ensure_ascii=False)}" if s.get("params") else "")
        L.append(f"  {i:2} {a['id']:32} {a['name']}  [{a['adapter']}]  {_cond_text(s.get('when', a['when']))}{ex}")
    for s in ch["sends"]:
        L.append(f"  送 {s['to']} {s['level_db']:+g} dB" + (f"  {_cond_text(s['when'])}" if s.get("when") else "") + (f"  不送：{'；'.join(_cond_text(c) for c in s['skip_if'])}" if s.get("skip_if") else ""))
    return "\n".join(L)


def steps_text(steps: list[dict], sends: list[dict] = ()) -> str:
    """展开结果的文字表：触发、要别的命令、待重新量、跳过各一段。"""
    L = []
    for st in ("run", "recheck", "manual", "skip"):
        R = [s for s in steps if s["status"] == st]
        if not R:
            continue
        L.append(f"{STATUS_ZH[st]}（{len(R)}）")
        for s in R:
            L.append(f"  {s['atom']:32} {s['name']}：{s['reason']}")
            if st in ("run", "recheck"):
                for n in s["notes"]:
                    L.append(f"  {'':32}   {n}")
                if s.get("key_from"):
                    L.append(f"  {'':32}   键控用 {s['key_from']}")
            if st == "manual":
                L.append(f"  {'':32}   {s['tool']}")
    for r in sends:
        L.append(f"发送 {r['to']} {r['level_db']:+g} dB：{'送' if r['run'] else '不送'}，{r['reason']}")
    return "\n".join(L)


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py post-atoms", description="后期原子库：核对、查询、按测量结果展开成要跑的链")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="核对全库")
    p.add_argument("--strict", action="store_true", help="提醒也算没过")
    sub.add_parser("stats", help="各阶段有多少条")
    p = sub.add_parser("query", help="查原子")
    for k in ("stage", "role", "family", "metric", "adapter", "text"):
        p.add_argument(f"--{k}")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="看一条")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("chain", help="看一条链展开以后的步骤")
    p.add_argument("role")
    p.add_argument("--family", default="default")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("resolve", help="按测量结果决定哪些要跑")
    p.add_argument("json_file", help="post-measure.json 或单条轨的测量结果")
    p.add_argument("--role", required=True)
    p.add_argument("--family", help="不写就用测量结果里记的族，再没有就用 default")
    p.add_argument("--want", default="", help="点名要做的原子，逗号分开")
    p.add_argument("--track", help="测量结果里的轨名（一个角色有几条轨时）")
    p.add_argument("--source", help="返回轨用：哪条轨送进来")
    p.add_argument("--bpm", type=float)
    p.add_argument("--key")
    p.add_argument("--scale")
    p.add_argument("--reference")
    p.add_argument("--ir-path")
    p.add_argument("--out", help="把要跑的链写成 YAML")
    p.add_argument("--yaml", action="store_true", help="只打印链的 YAML")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("for-atoms", help="音乐原子在本地怎么补")
    p.add_argument("ids", nargs="+")
    p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        return _run(args)
    except PostAtomError as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2


def _run(args) -> int:
    lib = load_library()
    if args.cmd == "check":
        R = check(lib)
        for w, m in R.errors:
            print(f"[错误] {w}: {m}")
        for w, m in R.warns:
            print(f"[提醒] {w}: {m}")
        c = R.counts
        print(f"后期原子 {c['atoms']} 条，链 {c['chains']} 个角色，总线 {c['buses']}，返回 {c['returns']}，旁表 {c['local']} 条加做不了的 {c['why_none']} 条：{len(R.errors)} 错 {len(R.warns)} 提醒")
        return 1 if R.errors or (args.strict and R.warns) else 0
    if args.cmd == "stats":
        print(_stats(lib))
        return 0
    if args.cmd == "query":
        rows = _query(lib, args)
        if args.json:
            print(json.dumps([_clean(a) for a in rows], ensure_ascii=False, indent=1))
        else:
            for a in rows:
                print(f"{a['id']:32} {a['name']}  [{a['adapter']}]  {_cond_text(a['when'])}")
            print(f"共 {len(rows)} 条")
        return 0 if rows else 1
    if args.cmd == "show":
        a = lib["atoms"].get(args.id)
        if a is None:
            near = [i for i in lib["atoms"] if args.id.lower() in i.lower()][:8]
            print(f"没有 {args.id}" + (f"；相近的：{'、'.join(near)}" if near else ""), file=sys.stderr)
            return 1
        print(json.dumps(_clean(a), ensure_ascii=False, indent=1) if args.json else _show(a))
        return 0
    if args.cmd == "chain":
        ch = load_chain(args.role, args.family, lib)
        print(json.dumps(ch, ensure_ascii=False, indent=1) if args.json else _chain_text(ch, lib))
        return 0
    if args.cmd == "resolve":
        p = Path(args.json_file)
        try:
            rep = json.loads(p.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            raise PostAtomError(f"没有这个文件: {p}") from None
        except json.JSONDecodeError as e:
            raise PostAtomError(f"{p.name} 不是合法的 JSON: {e}") from None
        fam = args.family or rep.get("family") or "default"
        ch = load_chain(args.role, fam, lib)
        ms = metrics_for(rep, "returns" if ch["kind"] == "return" else args.role, args.track, args.source, lib) if ch["kind"] != "return" or args.track else \
            {**metrics_for({}, "returns", lib=lib), **_return_metrics(rep, args.source, lib)}
        ctx = {k: v for k, v in {"bpm": args.bpm, "key": args.key, "scale": args.scale, "reference": args.reference, "ir_path": args.ir_path}.items() if v is not None}
        want = [x for x in args.want.replace("，", ",").split(",") if x.strip()]
        steps = resolve(ch, ms, fam, [w.strip() for w in want], ctx, lib=lib)
        sends = resolve_sends(ch, ms, ctx, lib) if ch["sends"] else []
        head = [f"{args.role}（{ms.get('track') or '无轨名'}），流派族 {fam}，由 sp.py post-atoms resolve 生成；数值都是待确认假设"]
        y = chain_yaml(steps, head)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(y, encoding="utf-8", newline="\n")
        if args.yaml:
            print(y, end="")
        elif args.json:
            print(json.dumps({"role": args.role, "track": ms.get("track"), "family": fam, "steps": steps, "sends": sends, "chain": to_fx_chain(steps)}, ensure_ascii=False, indent=1))
        else:
            print(steps_text(steps, sends))
            print(f"\n链已写到 {args.out}" if args.out else "\n" + y, end="\n" if args.out else "")
        return 0
    rows = for_atoms(args.ids, lib)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0 if all(r["found"] or r["why_none"] or r.get("own") for r in rows) else 1
    for r in rows:
        if not r["found"]:
            print(f"{r['id']}\n  " + (how_text(r, lib) or "旁表里没有这一条，原子自己也没写本地做法"))
            continue
        print(f"{r['id']}\n  {r['how']}")
        for q in r.get("post") or []:
            q = _step(q)
            ex = (f"  预设 {q['preset']}" if q.get("preset") else "") + (f"  {json.dumps(q['params'], ensure_ascii=False)}" if q.get("params") else "")
            print(f"    {q['atom']}（{lib['atoms'][q['atom']]['name']}）" + (f"  给 {'、'.join(q['roles'])}" if q.get("roles") else "") + ex + (f"  {q['where']}" if q.get("where") else ""))
        for s in r.get("sends") or []:
            print(f"    送 {s['to']} {s['level_db']:+g} dB" + (f"  从 {'、'.join(s['from'])}" if s.get("from") else ""))
        if r.get("ear"):
            print(f"    听题 {r['ear']['question']}  " + " / ".join(f"{'ABC'[i]} {o}" for i, o in enumerate(r["ear"]["options"])))
    return 0 if all(r["found"] or r["why_none"] or r.get("own") for r in rows) else 1


def _return_metrics(rep: dict, source: str | None, lib: dict) -> dict:
    """返回轨自己通常还没量过：整曲的数和送进来那条轨的数够用了。"""
    if not ("tracks" in rep or "relations" in rep):
        return {"source": {k: v for k, v in (rep.get("metrics") or rep).items() if isinstance(v, (int, float))}}
    src = source or "lead_vocals"
    if src not in (rep.get("tracks") or {}):
        raise PostAtomError(f"测量结果里没有 {src} 这条轨（用 --source 写送进来的那条）")
    x = metrics_for(rep, "fx", track=src, source=src, lib=lib)
    return {"mix": x["mix"], "source": x["source"], "track": src}


if __name__ == "__main__":
    raise SystemExit(main())
