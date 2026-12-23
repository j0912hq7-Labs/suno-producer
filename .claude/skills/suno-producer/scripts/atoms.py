"""Music atom library: validate, query, show, stats (atomic upgrade P1a, 2026-11-21).

Standard library plus PyYAML only (SKILL.md iron rule 15). The library lives in references/atoms/ (format in
schema.yaml, combination rules in compat.yaml). Plan: 设计稿, chapter 3.

    sp.py atoms --check [--strict] [--root DIR]      validate the whole library (exit 1 on errors)
    sp.py atoms stats [--root DIR]                   counts by dimension, sub-dimension, control, evidence
    sp.py atoms show <id> [--root DIR]               print one atom
    sp.py atoms query [filters] [--limit N]          a short slice to read while writing a card
    sp.py atoms render [--dim H] [--id X] [--out DIR] [--wav]   render midi_example to .mid (+ preview .wav)
    sp.py atoms views [--strict] [--views DIR]       validate genre views (identity, taboo, template reconstruction)
    sp.py atoms view <id>                            a view's identity, gravity and its centre per dimension
    sp.py atoms evidence sheet|add|show|apply ...     atom evidence write-back, plan 4.8 (atoms_evidence.py, P5)
        --dim R  --sub kit  --text swing  --context lofi  --max-typ 0.5  --min-typ 0.5
        --pulse swung-16  --tempo 84  --tonal minor  --control request  --status assumption

--strict turns unresolved cross-references and missing dimension files into errors (use it once all ten files exist).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = SKILL_DIR / "references" / "atoms"
ID_RE = re.compile(r"^([HMRTXFEVPL])\.([a-z0-9-]+)\.([a-z0-9][a-z0-9-]*)$")
OP_RE = re.compile(r"^OP\.[a-z][a-z0-9-]*$")
CARD_RE = re.compile(r"^K\d{2}$")
AI_DEFAULT_RE = re.compile(r"^[HRAMLVP]\d+$")
CONTROL_RANK = {"none": 0, "weak": 1, "request": 2, "strong": 3}
CLAIMS_NEEDED = {"R", "T", "X"}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warns: list[str] = []

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"[ERROR] {where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warns.append(f"[WARN ] {where}: {msg}")


def _load_yaml(path: Path, rep: Report | None = None):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 - report every parse problem the same way
        if rep is not None:
            rep.err(path.name, f"YAML 读不了：{e}")
        return None


def load_schema(root: Path) -> dict:
    data = _load_yaml(root / "schema.yaml")
    if not isinstance(data, dict):
        raise SystemExit(f"找不到或读不了 {root / 'schema.yaml'}")
    return data


def contexts_of(schema: dict) -> set[str]:
    out: set[str] = set()
    for group in (schema.get("contexts") or {}).values():
        out.update(str(x) for x in (group or []))
    return out


def load_library(root: Path = DEFAULT_ROOT, rep: Report | None = None) -> tuple[dict, dict[str, dict]]:
    """Return (schema, {id: atom}). Atoms keep a private '_file' key. Duplicates are reported, first one wins."""
    schema = load_schema(root)
    atoms: dict[str, dict] = {}
    for dim, spec in (schema.get("dims") or {}).items():
        path = root / spec["file"]
        if not path.exists():
            continue
        data = _load_yaml(path, rep)
        if data is None:
            continue
        if not isinstance(data, list):
            if rep:
                rep.err(spec["file"], "顶层应当是原子列表")
            continue
        for i, a in enumerate(data):
            if not isinstance(a, dict):
                if rep:
                    rep.err(f"{spec['file']}#{i + 1}", "每条原子应当是一个映射")
                continue
            aid = str(a.get("id", ""))
            if aid in atoms:
                if rep:
                    rep.err(aid, f"id 重复（{atoms[aid]['_file']} 和 {spec['file']}）")
                continue
            a = dict(a)
            a["_file"] = spec["file"]
            a["_dim"] = dim
            atoms[aid or f"<{spec['file']}#{i + 1}>"] = a
    return schema, atoms


def _texts(a: dict) -> list[str]:
    t = (a.get("suno") or {}).get("text")
    if t is None:
        return []
    return [t] if isinstance(t, str) else [str(x) for x in t]


def _artist_checker():
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import char_budget  # noqa: PLC0415 - optional, heavy-ish import

        entries = char_budget.load_blocklist()
        return lambda s: char_budget.find_artists(s, entries)[0]
    except Exception:  # noqa: BLE001
        return None


GRID_UNIT = {"quarter": 4, "8th": 8, "16th": 16, "32nd": 32, "8th-triplet": 12, "16th-triplet": 24}


def _check_grid(where: str, p: dict, rep: Report) -> None:
    """律动网格（grid、grid_*）的格数要和拍号、单位、小节数对得上；对不上，照着写 MIDI 时鼓会越走越偏。
    只看由字母和点组成的网格；“|”分开的每段各占一小节。单位不认识、拍号写成文字的不查。"""
    n = GRID_UNIT.get(p.get("unit"))
    m = re.fullmatch(r"(\d+)/(\d+)", str(p.get("meter", "4/4")))
    if not n or not m or int(m[1]) * n % int(m[2]):
        return
    per = int(m[1]) * n // int(m[2])
    bars = p.get("bars", 1)
    for k, v in p.items():
        if not (k == "grid" or k.startswith("grid_")) or not isinstance(v, str) or not re.fullmatch(r"[A-Za-z.\-_| ]+", v) or "." not in v:
            continue
        cells = [len(s.replace(" ", "")) for s in v.split("|")]
        if any(c != per for c in cells) and not (isinstance(bars, int) and sum(cells) == per * bars):
            rep.warn(where, f"{k} 是 {'+'.join(map(str, cells))} 格，按 {m[0]} 和 {p['unit']} 一小节应当是 {per} 格")


def _check_claims(where: str, claims, schema: dict, rep: Report) -> None:
    spec = schema.get("claims") or {}
    if not isinstance(claims, dict):
        rep.err(where, "claims 应当是映射")
        return
    for k, v in claims.items():
        if k not in spec:
            rep.err(where, f"claims 里没有 {k} 这一项（schema.yaml claims）")
            continue
        allowed = spec[k]
        if allowed == "range":
            ok = (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v)
                  and 30 <= v[0] <= v[1] <= 250)
            if not ok:
                rep.err(where, f"claims.{k} 应当是 [低, 高]，30–250 BPM：{v!r}")
        elif allowed == "int0-6":
            if not (isinstance(v, int) and 0 <= v <= 6):
                rep.err(where, f"claims.{k} 应当是 0–6 的整数：{v!r}")
        elif allowed == "int0-3":
            if not (isinstance(v, int) and 0 <= v <= 3):
                rep.err(where, f"claims.{k} 应当是 0–3 的整数：{v!r}")
        elif allowed == "bool":
            if not isinstance(v, bool):
                rep.err(where, f"claims.{k} 应当是 true / false：{v!r}")
        elif isinstance(allowed, list) and v not in allowed:
            rep.err(where, f"claims.{k} 的值 {v!r} 不在 schema 里")


def validate(root: Path = DEFAULT_ROOT, strict: bool = False) -> tuple[Report, dict[str, dict]]:
    rep = Report()
    schema, atoms = load_library(root, rep)
    dims = schema.get("dims") or {}
    for dim, spec in dims.items():
        if not (root / spec["file"]).exists():
            (rep.err if strict else rep.warn)(spec["file"], "这个维度的文件还没有")
    required = list(schema.get("required") or [])
    known = set(required) | set(schema.get("optional") or []) | {"_file", "_dim"}
    sfields = schema.get("suno_fields") or {}
    s_known = set(sfields.get("required") or []) | set(sfields.get("optional") or [])
    values = schema.get("values") or {}
    controls = set((values.get("control") or {}).keys())
    evidences = set(values.get("evidence") or [])
    statuses = set(values.get("status") or [])
    contexts = contexts_of(schema)
    banned = [(re.compile(b["pattern"], re.I), b["why"]) for b in (schema.get("banned_in_text") or [])]
    artist = _artist_checker()
    if artist is None:
        rep.warn("artist-blocklist", "没能加载艺人名检查，suno.text 的艺人名这次没查")

    for aid, a in atoms.items():
        w = aid
        m = ID_RE.match(aid)
        if not m:
            rep.err(w, "id 格式应当是 <维>.<子维>.<名字>（小写字母、数字、连字符）")
        else:
            dim, sub = m.group(1), m.group(2)
            if dim != a["_dim"]:
                rep.err(w, f"id 的维度 {dim} 和所在文件 {a['_file']} 不一致")
            if sub not in (dims.get(dim, {}).get("subs") or []):
                rep.err(w, f"子维度 {sub} 不在 schema.yaml 的 {dim} 里")
        for f in required:
            if f not in a or a[f] in (None, ""):
                rep.err(w, f"缺必填字段 {f}")
        for f in a:
            if f not in known:
                rep.warn(w, f"schema 里没有字段 {f}")
        for f in ("name", "what", "source"):
            if f in a and not isinstance(a[f], str):
                rep.err(w, f"{f} 应当是一段文字")
        seen = a.get("seen_in")
        if seen is not None:
            if not isinstance(seen, dict):
                rep.err(w, "seen_in 应当是 {语境: 典型度}")
            else:
                for k, v in seen.items():
                    if str(k) not in contexts:
                        rep.warn(w, f"seen_in 的语境 {k} 不在 schema.yaml contexts 里")
                    if not isinstance(v, (int, float)) or not 0 <= v <= 1:
                        rep.err(w, f"seen_in.{k} 应当是 0–1：{v!r}")
                if not seen and a["_dim"] != "L" and "乐理" not in str(a.get("source", "")):
                    rep.warn(w, "seen_in 是空的，source 里也没有乐理出处（AF11 地道性）")
        s = a.get("suno")
        if s is not None:
            if not isinstance(s, dict):
                rep.err(w, "suno 应当是映射")
            else:
                for f in sfields.get("required") or []:
                    if f not in s:
                        rep.err(w, f"suno 缺 {f}")
                for f in s:
                    if f not in s_known:
                        rep.warn(w, f"suno 里没有字段 {f}")
                if s.get("control") not in controls:
                    rep.err(w, f"suno.control 应当是 {sorted(controls)} 之一：{s.get('control')!r}")
                if "tag_control" in s and s["tag_control"] not in controls:
                    rep.err(w, f"suno.tag_control 应当是 {sorted(controls)} 之一：{s['tag_control']!r}")
                if s.get("evidence") not in evidences:
                    rep.err(w, f"suno.evidence 应当是 {sorted(evidences)} 之一：{s.get('evidence')!r}")
                txt = s.get("text")
                if txt is not None and not isinstance(txt, (str, list)):
                    rep.err(w, "suno.text 应当是一句或一个列表")
                texts = _texts(a)
                if not texts and s.get("control") != "none":
                    rep.err(w, "suno.text 是空的，但 control 不是 none")
                for t in texts:
                    for rx, why in banned:
                        if rx.search(t):
                            rep.err(w, f"suno.text 有{why}：{t!r}")
                    if artist is not None:
                        hits = artist(t)
                        if hits:
                            rep.err(w, f"suno.text 疑似艺人名 {hits}：{t!r}")
                if "midi" in s and not isinstance(s["midi"], bool):
                    rep.err(w, "suno.midi 应当是 true / false")
        if isinstance(a.get("params"), dict):
            _check_grid(w, a["params"], rep)
        if "claims" in a:
            _check_claims(w, a["claims"], schema, rep)
        elif a["_dim"] in CLAIMS_NEEDED:
            rep.warn(w, "R、T、X 维的原子最好写 claims（兼容检查要用）")
        if "tension" in a and a["tension"] not in (values.get("tension") or [0, 1, 2, 3]):
            rep.err(w, f"tension 应当是 0–3：{a['tension']!r}")
        if a.get("status") is not None and a.get("status") not in statuses:
            rep.err(w, f"status 应当是 {sorted(statuses)} 之一：{a.get('status')!r}")
        if "ai_default" in a and not AI_DEFAULT_RE.match(str(a["ai_default"])):
            rep.err(w, f"ai_default 应当是 ai-defaults.md 的编号（如 H1、A2）：{a['ai_default']!r}")
        for f in ("pairs_well", "conflicts", "requires", "see_also"):
            refs = a.get(f)
            if refs is None:
                continue
            if not isinstance(refs, list):
                rep.err(w, f"{f} 应当是 id 列表")
                continue
            for r in refs:
                if r == aid:
                    rep.err(w, f"{f} 指向自己")
                elif r not in atoms:
                    (rep.err if strict else rep.warn)(w, f"{f} 指向不存在的原子 {r}")
        both = set(a.get("pairs_well") or []) & set(a.get("conflicts") or [])
        if both:
            rep.err(w, f"同一个原子既在 pairs_well 又在 conflicts：{sorted(both)}")

    rp = root / "retired.yaml"
    if rp.exists():
        retired = _load_yaml(rp, rep) or {}
        if not isinstance(retired, dict):
            rep.err("retired.yaml", "应当是 {旧 id: 接替的 id 或 null}")
        else:
            for old, new in retired.items():
                if old in atoms:
                    rep.err(old, "这个 id 已经退役（retired.yaml），不能再用")
                if new is not None and new not in atoms:
                    (rep.err if strict else rep.warn)("retired.yaml", f"{old} 的接替 id {new} 不存在")
    _validate_midi_examples(atoms, rep)
    _validate_operators(root, atoms, rep, strict)
    _validate_lexicon(root, atoms, rep, strict)
    import atoms_mood  # noqa: PLC0415 - 2026-12-22

    atoms_mood.validate_map(root, atoms, rep, strict)
    _validate_compat(root, schema, rep)
    return rep, atoms


def _validate_operators(root: Path, atoms: dict, rep: Report, strict: bool) -> None:
    path = root / "operators.yaml"
    if not path.exists():
        (rep.err if strict else rep.warn)("operators.yaml", "还没有")
        return
    data = _load_yaml(path, rep)
    if not isinstance(data, dict) or not isinstance(data.get("operators"), list):
        rep.err("operators.yaml", "应当有 operators: 列表")
        return
    ids = set()
    for op in data["operators"]:
        oid = str((op or {}).get("id", ""))
        if not OP_RE.match(oid):
            rep.err("operators.yaml", f"算子 id 应当是 OP.<名字>：{oid!r}")
        if oid in ids:
            rep.err("operators.yaml", f"算子 id 重复：{oid}")
        ids.add(oid)
        for f in ("name", "what", "dims"):
            if not op.get(f):
                rep.err(oid, f"算子缺 {f}")
        for k in op.get("cards") or []:
            if not CARD_RE.match(str(k)):
                rep.err(oid, f"卡号应当是 K 加两位数字：{k!r}")
    for k, v in (data.get("card_map") or {}).items():
        if not CARD_RE.match(str(k)):
            rep.err("operators.yaml card_map", f"卡号格式不对：{k!r}")
            continue
        if not isinstance(v, dict):
            rep.err(f"card_map.{k}", "应当是映射")
            continue
        if v.get("operator") and v["operator"] not in ids:
            rep.err(f"card_map.{k}", f"算子 {v['operator']} 不存在")
        for r in v.get("atoms") or []:
            if r not in atoms:
                (rep.err if strict else rep.warn)(f"card_map.{k}", f"指向不存在的原子 {r}")


def _validate_lexicon(root: Path, atoms: dict, rep: Report, strict: bool) -> None:
    path = root / "lexicon-mood.yaml"
    if not path.exists():
        (rep.err if strict else rep.warn)("lexicon-mood.yaml", "还没有")
        return
    data = _load_yaml(path, rep)
    if not isinstance(data, list):
        rep.err("lexicon-mood.yaml", "顶层应当是词条列表")
        return
    seen = set()
    for i, e in enumerate(data):
        where = f"lexicon-mood.yaml#{i + 1}"
        if not isinstance(e, dict) or not e.get("word"):
            rep.err(where, "每条要有 word")
            continue
        wd = str(e["word"]).strip().lower()
        if wd in seen:
            rep.warn(where, f"情绪词重复：{wd}")
        seen.add(wd)
        for r in e.get("links") or []:
            if r not in atoms:
                (rep.err if strict else rep.warn)(where, f"links 指向不存在的原子 {r}")


def _validate_compat(root: Path, schema: dict, rep: Report) -> None:
    path = root / "compat.yaml"
    if not path.exists():
        rep.err("compat.yaml", "还没有")
        return
    data = _load_yaml(path, rep)
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        rep.err("compat.yaml", "应当有 rules: 列表")
        return
    grids = set((schema.get("claims") or {}).get("pulse_grid") or [])
    groups = (data.get("pulse_grid") or {}).get("groups") or {}
    for g, members in groups.items():
        for x in members:
            if x not in grids:
                rep.err("compat.yaml", f"pulse_grid 组 {g} 里的 {x} 不在 schema claims 里")
    tonal = set((schema.get("claims") or {}).get("tonal") or [])
    for pair in (data.get("tonal") or {}).get("compatible") or []:
        for x in pair:
            if x not in tonal:
                rep.err("compat.yaml", f"tonal 相容表里的 {x} 不在 schema claims 里")


MIDI_DIMS = {"H", "M"}
MAX_EXAMPLE_BARS = 16


def _midi_mod():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import midi_sketch  # noqa: PLC0415 - imports numpy; only needed when examples exist

    return midi_sketch


def _validate_midi_examples(atoms: dict, rep: Report) -> None:
    """Every H / M atom carries a small harmony-plan example that sp.py midi can actually lay out (plan P1b)."""
    ms = None
    for aid, a in atoms.items():
        ex = a.get("midi_example")
        if ex is None:
            if a["_dim"] in MIDI_DIMS and a.get("status") != "rejected":
                rep.warn(aid, "和声、旋律原子要附 midi_example（能用 sp.py midi 渲染的小例子）")
            continue
        if not isinstance(ex, dict) or not isinstance(ex.get("sections"), list) or not ex["sections"]:
            rep.err(aid, "midi_example 应当是带 sections 列表的和声计划")
            continue
        bars = sum(int(s.get("bars", 0) or 0) for s in ex["sections"] if isinstance(s, dict))
        if bars > MAX_EXAMPLE_BARS:
            rep.err(aid, f"midi_example 一共 {bars} 小节，超过 {MAX_EXAMPLE_BARS}")
        if ms is None:
            try:
                ms = _midi_mod()
            except Exception as e:  # noqa: BLE001
                rep.warn("midi_example", f"没能加载 midi_sketch，例子这次没排：{e}")
                return
        try:
            b = ms.build(dict(ex))
            for w in b.get("warnings") or []:
                rep.warn(aid, f"midi_example：{w}")
            if not b.get("notes"):
                rep.err(aid, "midi_example 排出来没有音符")
        except Exception as e:  # noqa: BLE001 - PlanError and anything the planner trips over
            rep.err(aid, f"midi_example 排不出来：{e}")


def render_examples(atoms: dict, out: Path, ids: list[str] | None, dim: str | None, wav: bool) -> int:
    ms = _midi_mod()
    out.mkdir(parents=True, exist_ok=True)
    done = bad = 0
    for aid, a in sorted(atoms.items()):
        if ids and aid not in ids:
            continue
        if dim and a["_dim"] != dim.upper():
            continue
        ex = a.get("midi_example")
        if not isinstance(ex, dict):
            continue
        plan = dict(ex)
        plan.setdefault("title", aid)
        try:
            ms.make(plan, out, aid, wav=wav)
            done += 1
        except Exception as e:  # noqa: BLE001
            bad += 1
            print(f"[ERROR] {aid}: {e}")
    print(f"渲染了 {done} 个例子，{bad} 个失败 → {out}")
    return 1 if bad else 0


# ----------------------------------------------------------------- genre views (atomic upgrade P2, 2026-11-21)
VIEWS_DIR = SKILL_DIR / "references" / "genre-views"
TEMPLATES_DIR = SKILL_DIR / "references" / "genre-templates"
VIEW_KINDS = {"template", "genre", "pool"}
VIEW_FIELDS = {"id", "label", "kind", "sources", "legacy_template", "identity", "gravity", "gravity_atoms",
               "taboo_in_exclude", "tempo_band", "meter_feel", "typical_extra", "inherits", "reconstruct", "evidence", "notes"}
_PHRASE_SPLIT = re.compile(r"(?<=[.;])\s+|,\s+|\s+and then\s+")


def _norm_phrase(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip().strip(".;").strip()).lower()


def template_phrases(tid: str, templates_dir: Path = TEMPLATES_DIR) -> list[str]:
    """Every English phrase a legacy template carries: style boxes, prompt fields, instrumentation, section cues."""
    p = templates_dir / f"{tid}.yaml"
    if not p.exists():
        return []
    t = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    texts: list[str] = []
    suno = t.get("suno") or {}
    for k, v in suno.items():
        if str(k).startswith("style_box") and isinstance(v, str) and v.strip():
            texts.append(v)
    for k in ("vocal", "genre", "feel", "instruments", "mood", "production"):
        v = (t.get("prompt") or {}).get(k)
        if isinstance(v, str) and v.strip():
            texts.append(v)
    texts += [str(x) for x in (t.get("instrumentation") or [])]
    cues = t.get("section_cues") or (t.get("prompt") or {}).get("section_cues") or {}
    if isinstance(cues, dict):
        texts += [str(v) for v in cues.values()]
    out: list[str] = []
    for tx in texts:
        for ph in _PHRASE_SPLIT.split(tx):
            n = _norm_phrase(ph)
            if n and n not in out:
                out.append(n)
    return out


def load_views(views_dir: Path = VIEWS_DIR, rep: Report | None = None) -> dict[str, dict]:
    views: dict[str, dict] = {}
    if not views_dir.exists():
        return views
    for p in sorted(views_dir.glob("*.yaml")):
        if p.name.startswith("_"):
            continue
        v = _load_yaml(p, rep)
        if not isinstance(v, dict):
            if rep:
                rep.err(p.name, "视图应当是一个映射")
            continue
        v["_file"] = p.name
        vid = str(v.get("id", p.stem))
        if vid in views and rep:
            rep.err(p.name, f"视图 id {vid} 和 {views[vid]['_file']} 重复")
        views.setdefault(vid, v)
    return views


def inherited_typical(a: dict, view: dict | None) -> float:
    """视图写了 inherits 时，这条原子从相近语境借来的典型度：相近语境的典型度 × weight，取最大。
    inherits: [{from: 语境 id, weight: 0–1, dims: [只借这几维], skip: [不借的原子 id]}]；滑坡原子一律不借。"""
    rows = (view or {}).get("inherits")
    if not isinstance(rows, list) or not isinstance(a.get("seen_in"), dict):
        return 0.0
    aid = a.get("id", "")
    if aid in ((view or {}).get("gravity_atoms") or []):
        return 0.0
    best = 0.0
    for r in rows:
        if not isinstance(r, dict) or aid in (r.get("skip") or []) or (r.get("dims") and aid[:1] not in r["dims"]):
            continue
        try:
            best = max(best, float(a["seen_in"].get(r.get("from"), 0.0) or 0.0) * float(r.get("weight", 0.6)))
        except (TypeError, ValueError):
            continue
    return round(best, 3)


def with_view(atoms: dict, view_id: str | None, view: dict | None) -> dict:
    """视图有 inherits 时，返回一份 seen_in 里补上这个视图的副本（借来的原子之间、和视图自己的原子之间不再算“罕见对”）。
    没有 inherits 时原样返回。"""
    if not view_id or not (view or {}).get("inherits"):
        return atoms
    out, extra = {}, (view or {}).get("typical_extra")
    extra = extra if isinstance(extra, dict) else {}
    for aid, a in atoms.items():
        v = max(inherited_typical(a, view), float(extra.get(aid, 0.0) or 0.0))
        if isinstance(a.get("seen_in"), dict) and v > float((a.get("seen_in") or {}).get(view_id, 0.0) or 0.0):
            a = {**a, "seen_in": {**a["seen_in"], view_id: v}}
        out[aid] = a
    return out


def view_typical(view_id: str, atoms: dict, view: dict | None = None) -> dict[str, float]:
    """Typicality comes from the atoms' own seen_in (single source of truth); typical_extra only adds."""
    out = {aid: float(a["seen_in"][view_id]) for aid, a in atoms.items()
           if isinstance(a.get("seen_in"), dict) and isinstance(a["seen_in"].get(view_id), (int, float))}
    extra = (view or {}).get("typical_extra")
    for aid, val in (extra.items() if isinstance(extra, dict) else []):
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            out[aid] = max(out.get(aid, 0.0), float(val))
    if (view or {}).get("inherits"):
        for aid, a in atoms.items():
            v = inherited_typical(a, view)
            if v >= 0.2 and v > out.get(aid, 0.0):
                out[aid] = v
    return out


def validate_views(root: Path = DEFAULT_ROOT, views_dir: Path = VIEWS_DIR, templates_dir: Path = TEMPLATES_DIR,
                   strict: bool = False) -> tuple[Report, dict, dict]:
    rep = Report()
    schema, atoms = load_library(root)
    contexts = contexts_of(schema)
    views = load_views(views_dir, rep)
    if not views:
        rep.err(str(views_dir), "没有视图")
    for vid, v in views.items():
        w = f"view {vid}"
        if v["_file"] != f"{vid}.yaml":
            rep.err(w, f"文件名应当是 {vid}.yaml（现在是 {v['_file']}）")
        if vid not in contexts:
            rep.err(w, "id 不在 atoms/schema.yaml 的 contexts 里（原子的 seen_in 要能指向它）")
        for f in v:
            if f not in VIEW_FIELDS and f != "_file":
                rep.warn(w, f"视图里没有字段 {f}")
        if v.get("kind") not in VIEW_KINDS:
            rep.err(w, f"kind 应当是 {sorted(VIEW_KINDS)} 之一")
        if not v.get("label"):
            rep.err(w, "缺 label")
        ident = v.get("identity") or []
        if not isinstance(ident, list) or not ident:
            (rep.err if v.get("kind") != "pool" else rep.warn)(w, "缺 identity（少了就不像的那几条）")
            ident = ident if isinstance(ident, list) else []
        for i, it in enumerate(ident):
            if not isinstance(it, dict) or not it.get("need") or not isinstance(it.get("any_of"), list) or not it["any_of"]:
                rep.err(w, f"identity 第 {i + 1} 条要有 need 和非空的 any_of")
                continue
            for r in it["any_of"]:
                if r not in atoms:
                    rep.err(w, f"identity 指向不存在的原子 {r}")
        for f in ("gravity_atoms",):
            for r in v.get(f) or []:
                if r not in atoms:
                    rep.err(w, f"{f} 指向不存在的原子 {r}")
        te = v.get("typical_extra")
        if te is not None and not isinstance(te, dict):
            rep.err(w, "typical_extra 应当是 {原子 id: 典型度}")
        for r, val in (te.items() if isinstance(te, dict) else []):
            if r not in atoms:
                rep.err(w, f"typical_extra 指向不存在的原子 {r}")
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not 0 <= val <= 1:
                rep.err(w, f"typical_extra.{r} 应当是 0–1：{val!r}")
        inh = v.get("inherits")
        if inh is not None and not isinstance(inh, list):
            rep.err(w, "inherits 应当是列表：[{from, weight, dims, skip}]")
        for r in inh if isinstance(inh, list) else []:
            if not isinstance(r, dict) or r.get("from") not in contexts or r.get("from") == vid:
                rep.err(w, f"inherits.from 应当是别的语境 id：{r!r}")
                continue
            if not isinstance(r.get("weight", 0.6), (int, float)) or not 0 < r.get("weight", 0.6) < 1:
                rep.err(w, f"inherits.weight 应当在 0 和 1 之间：{r!r}")
            if set(r) - {"from", "weight", "dims", "skip"} or (r.get("dims") and not set(r["dims"]) <= set("HMRTXFEVPL")):
                rep.err(w, f"inherits 的字段或维度写错了：{r!r}")
            for x in r.get("skip") or []:
                if x not in atoms:
                    rep.err(w, f"inherits.skip 指向不存在的原子 {x}")
        tb = v.get("tempo_band")
        ok_tb = (isinstance(tb, list) and len(tb) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in tb)
                 and 30 <= tb[0] <= tb[1] <= 250)
        if tb is not None and not ok_tb:
            rep.err(w, f"tempo_band 应当是 [低, 高]，30–250：{tb!r}")
        for f in ("taboo_in_exclude", "gravity", "sources"):
            if f in v and not (isinstance(v[f], list) and all(isinstance(x, str) for x in v[f])):
                rep.err(w, f"{f} 应当是文字列表")
        n_typ = len(view_typical(vid, atoms, v))
        if n_typ < 5:
            rep.warn(w, f"只有 {n_typ} 条原子的 seen_in 指向它（视图的中心太空）")
        if v.get("kind") == "template":
            tid = v.get("legacy_template") or vid
            want = template_phrases(tid, templates_dir)
            if not want:
                rep.err(w, f"找不到模板 {tid} 的短语")
                continue
            have = {}
            for it in v.get("reconstruct") or []:
                if isinstance(it, dict) and it.get("phrase"):
                    have[_norm_phrase(it["phrase"])] = it
                    for r in it.get("atoms") or []:
                        if r not in atoms:
                            rep.err(w, f"reconstruct 指向不存在的原子 {r}")
            missing = [p for p in want if p not in have]
            for p in missing:
                (rep.err if strict else rep.warn)(w, f"模板短语没进 reconstruct：{p!r}")
            uncovered = [p for p in want if p in have and not (have[p].get("atoms") or [])]
            for p in uncovered:
                if not have[p].get("uncovered_reason"):
                    rep.err(w, f"短语没有原子覆盖，也没写 uncovered_reason：{p!r}")
            covered = sum(1 for p in want if p in have and (have[p].get("atoms") or []))
            v["_coverage"] = (covered, len(want))
    return rep, views, atoms


def views_main(args, root: Path) -> int:
    vdir = (args.views or VIEWS_DIR).resolve()
    rep, views, atoms = validate_views(root, vdir, TEMPLATES_DIR, args.strict)
    if not args.quiet:
        for line in rep.warns:
            print(line)
    for line in rep.errors:
        print(line)
    cov = [(vid, v["_coverage"]) for vid, v in views.items() if v.get("_coverage")]
    for vid, (c, n) in cov:
        print(f"重建 {vid}: {c}/{n} 个模板短语由原子覆盖（{100 * c // max(n, 1)}%）")
    print(f"视图 {len(views)} 个；{len(rep.errors)} 个错误，{len(rep.warns)} 个提醒（{vdir}）")
    return 1 if rep.errors else 0


def view_show(vid: str, root: Path, vdir: Path, limit: int = 8) -> int:
    _, atoms = load_library(root)
    views = load_views(vdir)
    v = views.get(vid)
    if not v:
        print(f"没有这个视图：{vid}")
        return 1
    print(f"{vid} — {v.get('label')}（{v.get('kind')}）  速度带 {v.get('tempo_band')}  拍感 {v.get('meter_feel', '—')}")
    for it in v.get("identity") or []:
        print(f"  身份：{it.get('need')} ← {', '.join(it.get('any_of') or [])}")
    if v.get("gravity"):
        print(f"  滑坡：{'；'.join(v['gravity'])}")
    if v.get("taboo_in_exclude"):
        print(f"  Exclude 禁区：{', '.join(v['taboo_in_exclude'])}")
    typ = view_typical(vid, atoms, v)
    by_dim: dict[str, list[tuple[float, str]]] = {}
    for aid, val in typ.items():
        by_dim.setdefault(aid[0], []).append((val, aid))
    for d in "HMRTXFEVPL":
        items = sorted(by_dim.get(d, []), reverse=True)[:limit]
        if items:
            print(f"  {d} 中心：" + "，".join(f"{aid} {val:.1f}" for val, aid in items))
    return 0

# ----------------------------------------------------------------- query / show / stats
def _typ(a: dict, ctx: str | None) -> float | None:
    if not ctx:
        return None
    v = (a.get("seen_in") or {}).get(ctx)
    return float(v) if isinstance(v, (int, float)) else 0.0


def _tempo_ok(a: dict, bpm: float) -> bool:
    band = (a.get("claims") or {}).get("tempo_band")
    if not band:
        return True
    lo, hi = band
    return any(lo <= bpm * k <= hi for k in (0.5, 1, 2))


def query(atoms: dict, args) -> list[dict]:
    out = []
    for aid, a in atoms.items():
        if args.dim and a["_dim"] != args.dim.upper():
            continue
        if args.sub and aid.split(".")[1:2] != [args.sub]:
            continue
        cl = a.get("claims") or {}
        if args.pulse and cl.get("pulse_grid") not in (None, "any", args.pulse):
            continue
        if args.tonal and cl.get("tonal") not in (None, "any", args.tonal):
            continue
        if args.tempo and not _tempo_ok(a, args.tempo):
            continue
        sn = a.get("suno") or {}
        best = max(CONTROL_RANK.get(sn.get("control"), -1), CONTROL_RANK.get(sn.get("tag_control"), -1))
        if args.control and best < CONTROL_RANK[args.control]:
            continue
        if args.status and a.get("status") != args.status:
            continue
        t = _typ(a, args.context)
        if args.max_typ is not None and t is not None and t > args.max_typ:
            continue
        if args.min_typ is not None and t is not None and t < args.min_typ:
            continue
        if args.text:
            hay = " ".join([aid, str(a.get("name", "")), str(a.get("what", "")), str(a.get("sounds_like", ""))]
                           + _texts(a)).lower()
            if args.text.lower() not in hay:
                continue
        out.append(a)
    if args.context:
        out.sort(key=lambda a: (_typ(a, args.context) or 0.0, a["id"]))
    else:
        out.sort(key=lambda a: a["id"])
    return out[: args.limit]


def _line(a: dict, ctx: str | None) -> str:
    s = a.get("suno") or {}
    t = _typ(a, ctx)
    typ = f" typ={t:.2f}" if t is not None else ""
    text = (_texts(a) or ["—"])[0]
    tag = f" tag={s['tag_control']}" if s.get("tag_control") else ""
    return f"{a['id']:<34} {a.get('name', '')}  [{s.get('control', '?')}{tag}/{s.get('evidence', '?')}{typ}]  {text}"


def stats(atoms: dict) -> str:
    from collections import Counter

    by_dim = Counter(a["_dim"] for a in atoms.values())
    by_sub = Counter(".".join(k.split(".")[:2]) for k in atoms)
    ctrl = Counter((a.get("suno") or {}).get("control") for a in atoms.values())
    evid = Counter((a.get("suno") or {}).get("evidence") for a in atoms.values())
    status = Counter(a.get("status") for a in atoms.values())
    with_claims = sum(1 for a in atoms.values() if a.get("claims"))
    lines = [f"原子总数: {len(atoms)}（带 claims 的 {with_claims}）",
             "按维度: " + "，".join(f"{d} {n}" for d, n in sorted(by_dim.items())),
             "按子维度: " + "，".join(f"{s} {n}" for s, n in sorted(by_sub.items())),
             "control: " + "，".join(f"{k} {n}" for k, n in ctrl.most_common()),
             "evidence: " + "，".join(f"{k} {n}" for k, n in evid.most_common()),
             "status: " + "，".join(f"{k} {n}" for k, n in status.most_common())]
    return "\n".join(lines)


VALUE_OPTS = {"--root", "--dim", "--sub", "--text", "--context", "--max-typ", "--min-typ", "--pulse", "--tempo", "--tonal",
              "--control", "--status", "--limit", "--out", "--id"}


def _action_index(argv: list[str]) -> int | None:
    """Index of the first positional argument (the action), skipping options and the values they take."""
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            return i + 1 if i + 1 < len(argv) else None
        if a.startswith("-"):
            i += 2 if (a in VALUE_OPTS and "=" not in a) else 1
            continue
        return i
    return None


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    i = _action_index(argv)
    if i is not None and argv[i] == "evidence":  # also "sp.py atoms --root X evidence show" (P5 review #15)
        argv = ["evidence"] + argv[i + 1:] + argv[:i]  # atomic upgrade P5: own options and help, see atoms_evidence.py
        import atoms_evidence  # noqa: PLC0415 - only loaded for this subcommand

        return atoms_evidence.main(argv[1:])
    if i is not None and argv[i] == "mood":  # 2026-12-22：情绪 -> 原子的对照表，选项见 atoms_mood.py
        import atoms_mood  # noqa: PLC0415

        rest = argv[:i] + argv[i + 1:]
        root = DEFAULT_ROOT
        if "--root" in rest:
            k = rest.index("--root")
            root = Path(rest[k + 1])
            del rest[k:k + 2]
        return atoms_mood.main(rest, root.resolve(), load_library(root.resolve())[1])
    if i is not None and argv[i] == "draft":  # 2026-12-22：按选定的配方起草段落矩阵，选项见 atoms_draft.py
        import atoms_draft  # noqa: PLC0415

        return atoms_draft.main(argv[:i] + argv[i + 1:])
    p = argparse.ArgumentParser(prog="sp.py atoms", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", nargs="?", default="check", choices=["check", "stats", "show", "query", "render", "views", "view", "evidence", "mood", "draft"])
    p.add_argument("target", nargs="?")
    p.add_argument("--check", action="store_true", help="同 check")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    p.add_argument("--dim")
    p.add_argument("--sub")
    p.add_argument("--text")
    p.add_argument("--context")
    p.add_argument("--max-typ", type=float)
    p.add_argument("--min-typ", type=float)
    p.add_argument("--pulse")
    p.add_argument("--tempo", type=float)
    p.add_argument("--tonal")
    p.add_argument("--control", choices=list(CONTROL_RANK))
    p.add_argument("--status")
    p.add_argument("--limit", type=int, default=15)
    p.add_argument("--quiet", action="store_true", help="check 时只打印错误和计数")
    p.add_argument("--out", type=Path, help="render 的输出目录")
    p.add_argument("--id", action="append", help="render 只渲染这些原子（可重复）")
    p.add_argument("--wav", action="store_true", help="render 时同时出预听 WAV")
    p.add_argument("--views", type=Path, help="视图目录（默认 references/genre-views）")
    a = p.parse_args(argv)
    root = a.root.resolve()
    if a.check or a.action == "check":
        rep, atoms = validate(root, a.strict)
        if not a.quiet:
            for line in rep.warns:
                print(line)
        for line in rep.errors:
            print(line)
        print(f"原子 {len(atoms)} 条；{len(rep.errors)} 个错误，{len(rep.warns)} 个提醒（{root}）")
        return 1 if rep.errors else 0
    _, atoms = load_library(root)
    if a.action == "views":
        return views_main(a, root)
    if a.action == "view":
        return view_show(a.target or "", root, (a.views or VIEWS_DIR).resolve())
    if a.action == "render":
        out = (a.out or (SKILL_DIR.parents[2] / "projects" / "_atoms-render")).resolve()
        return render_examples(atoms, out, a.id, a.dim, a.wav)
    if a.action == "stats":
        print(stats(atoms))
        return 0
    if a.action == "show":
        at = atoms.get(a.target or "")
        if not at:
            print(f"没有这个原子：{a.target}")
            return 1
        clean = {k: v for k, v in at.items() if not k.startswith("_")}
        print(yaml.safe_dump(clean, allow_unicode=True, sort_keys=False).rstrip())
        return 0
    for at in query(atoms, a):
        print(_line(at, a.context))
    return 0


if __name__ == "__main__":
    sys.exit(main())
