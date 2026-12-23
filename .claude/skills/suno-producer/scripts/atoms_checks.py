"""check-input's atom layer (atomic upgrade P4, 2026-11-21). Standard library plus PyYAML (iron rule 15).

Runs only when the switch `atoms` is on for the project (references/creative/switches.yaml, or project.json
"creative": {"atoms": "on"}). With the switch off char_budget.main() never imports this file and check-input prints
exactly what it printed before P4. Plan: 设计稿 5.2 (AF01-AF15) and 5.3 (what happens to old checks).

    active(project) -> bool
    context(project) -> dict                 library, recipe, matrix, af-rules, views, compat, ledger (cached per process)
    check(text, project, ctx) -> [issue]     AF01-AF15 and the recipe / matrix checks (group "atoms")
    transform(issues, text, project, ctx) -> [issue]   plan 5.3 by rule id, then the card's <!-- keep: RULE reason --> lines
    lyric_view(ctx), section_roles(view, heads)        what lyric_lint's atom mode reads
    files_used(ctx), files_line(ctx)                   the recipe and matrix this run used
    reset()                                            forget the caches (self-tests that rewrite files in one process)

An issue is {"level": ERROR|WARN|INFO, "field", "message", "group", "rule"}; AF messages start with their AF id.
Rule ids of this file besides AF01-AF15: AM-01 recipe missing or unreadable, AM-02 no matrix file, AM-03 matrix unusable,
AM-04 matrix warnings, AM-05 matrix and lyric tags do not line up, AM-06 Style-channel atoms missing from the Style,
AM-07 first use of assumption atoms (INFO, replaces CB-25), AM-08 ledger unreadable, AM-98 context failed;
P7 round 2: AM-11 no genre words planned (matrix genre / style), AM-12 a sung song without V.timbre or V.part,
AM-13 the first verse and chorus share every V and R atom.
P7 round 3: AM-14 neither the Intro nor Verse 1 has an R atom of the view's identity (INFO with a drumless Intro cue).
P7f (independent review): AM-12 asks a duet for V.timbre only (its voice parts go into the sections); AM-06 does not ask
for a duet's V.part in the Style; the AF12 INFO says when the matrix key never reaches Suno.
(char_budget adds AM-99 when this file itself crashes).
Thresholds and named atom sets come from references/atoms/af-rules.yaml (atoms_matrix.load_af_rules / af_set).
"Recent songs" are the ledger's songs other than this one, one record per song: language versions, covers and copies of
this song never count (ledger groups, plus the -en/-ja/-ko/-vi/-zh suffixes as in compose.ledger_sets). An old record
without recipe atoms gets the atoms matched from its Style text (compose._matchers / _used), which is approximate.
"""
from __future__ import annotations

import contextlib
import hashlib
import itertools
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import atoms_matrix as AM  # noqa: E402
import char_budget as CB  # noqa: E402

GROUP = "atoms"
DIMS = AM.DIMS
DIM_NAMES = {"H": "和声", "M": "旋律", "R": "节奏", "T": "音色", "X": "织体", "F": "曲式", "E": "能量", "V": "人声", "P": "制作", "L": "歌词"}
NO_RECIPE = ("开关 atoms 打开，但这首没有原子配方（02_brief/atoms-recipe.yaml）：先跑 sp.py compose --pick，写段落矩阵，再 sp.py compile；"
             "没有配方时原子层只做旧规则的降级，不做 AF 检查")
NO_MATRIX = "段落矩阵没填（02_brief/atoms-matrix.yaml，模板 templates/atoms-matrix.yaml）"
APPROX = "（没有配方的旧歌按 Style 文字匹配原子，是近似值）"
# same values as af-rules.yaml; used only when a key is missing there
DEFAULT_TH = {"AF01_last": 8, "AF01_jaccard": 0.35, "AF02_last": 8, "AF02_top": 6, "AF02_max_songs": 1, "AF03_min_dims": 4,
              "AF03_typical": 0.5, "AF04_min_contexts": 3, "AF04_max_share": 0.6, "AF05_min_dims": 8, "AF06_last": 10,
              "AF06_max_uses": 2, "AF07_last": 5, "AF07_same": 0.8, "AF07_arc_last": 10, "AF07_arc_max": 2, "AF08_last": 8,
              "AF08_3gram": 0.25, "AF09_last": 10, "AF09_max_overlap": 2, "AF09_min_count": 3}
# lyric_lint's section kinds (LL-01); the matrix's "break" and "other" are "other" there
LL_KINDS = {"intro": "intro", "verse": "verse", "pre": "pre", "chorus": "chorus", "post": "post", "bridge": "bridge", "outro": "outro"}
# plan 5.3: old checks by rule id
# P7: the strategy-card line (CB-31a) is replaced by sp.py compose even before the recipe exists (AM-01 says what to run)
DROP_ALWAYS = {"CB-06", "CB-20", "CB-25", "CB-30", "CB-31a"}
DROP_WITH_RECIPE = {"CB-08", "CB-09", "CB-10"}
TO_INFO = {"CB-13", "CB-21", "LL-04", "LL-10", "LL-18", "LL-20"}
FX_MOD_RE = re.compile(r"\b(?:lfo|filter|pitch|ring|chorus|phaser|flanger|tremolo|amplitude)\s+modulat", re.I)
KEEP_RE = re.compile(r"<!--\s*keep\s*[:：]\s*([A-Za-z]{2}-?\d{2}[A-Za-z]?)(?![A-Za-z0-9])\s*[:：]?(.*?)-->", re.S | re.I)
_LANG_SUFFIX = re.compile(r"-(en|ja|ko|vi|zh)$")
SIG_FILES = ("project.json", "02_brief/atoms-recipe.yaml", "02_brief/atoms-matrix.yaml", "02_brief/brief-atoms.md",
             "02_brief/compose-spec.yaml")

_LIB = None          # (schema, atoms), loaded once per process
_VIEWS = None
_COMPAT = None
_MATCH = None        # {atom id: compose._matchers(atom)}
_STYLE_ATOMS: dict[str, set] = {}
_CTX: dict[str, dict] = {}


# ------------------------------------------------------------------ switch and caches
def active(project) -> bool:
    if not project:
        return False
    try:
        import creative_switches  # noqa: PLC0415
        return creative_switches.enabled("atoms", project)
    except Exception:  # noqa: BLE001  a broken switches file means the old behaviour
        return False


def reset() -> None:
    global _LIB, _VIEWS, _COMPAT, _MATCH
    _LIB = _VIEWS = _COMPAT = _MATCH = None
    _STYLE_ATOMS.clear()
    _CTX.clear()


def _library():
    global _LIB
    if _LIB is None:
        import atoms as A  # noqa: PLC0415
        _LIB = A.load_library(A.DEFAULT_ROOT)
    return _LIB


def _views() -> dict:
    global _VIEWS
    if _VIEWS is None:
        import atoms as A  # noqa: PLC0415
        _VIEWS = A.load_views(A.VIEWS_DIR)
    return _VIEWS


def _compat() -> dict:
    global _COMPAT
    if _COMPAT is None:
        import atoms as A  # noqa: PLC0415
        import compose  # noqa: PLC0415
        _COMPAT = compose.load_compat(A.DEFAULT_ROOT)
    return _COMPAT


def _matchers() -> dict:
    global _MATCH
    if _MATCH is None:
        import compose  # noqa: PLC0415
        _MATCH = {aid: compose._matchers(a) for aid, a in _library()[1].items()}
    return _MATCH


def _style_atoms(style: str) -> set:
    """Atoms whose written forms appear in a Style text (approximate, compose._used)."""
    key = style.lower()
    if key not in _STYLE_ATOMS:
        import compose  # noqa: PLC0415
        _STYLE_ATOMS[key] = {aid for aid, ms in _matchers().items() if ms and compose._used(ms, key)} if key.strip() else set()
    return _STYLE_ATOMS[key]


def _strip(s) -> str:
    return _LANG_SUFFIX.sub("", str(s or ""))


def _strs(v) -> list[str]:
    return [str(x) for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8-sig", errors="replace") if p.exists() else ""
    except OSError:
        return ""


def _signature(project: Path) -> tuple:
    """What a cached context depends on: the brief files by content, the ledger files by size and time."""
    sig = []
    for rel in SIG_FILES:
        p = project / rel
        try:
            sig.append((rel, hashlib.sha1(p.read_bytes()).hexdigest() if p.exists() else None))
        except OSError:
            sig.append((rel, None))
    for name in ("_ledger.jsonl", "_variants.json"):
        p = project.parent / name
        try:
            st = p.stat()
            sig.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((name, None))
    return tuple(sig)


# ------------------------------------------------------------------ context
def context(project) -> dict:
    project = Path(project).resolve()
    sig = _signature(project)
    hit = _CTX.get(str(project))
    if hit is not None and hit.get("_sig") == sig:
        return hit
    try:
        ctx = _build(project)
    except Exception as e:  # noqa: BLE001  reported by check(); transform still works with an empty recipe
        ctx = {"project": project, "fatal": f"{type(e).__name__}: {e}", "recipe": None, "used": [], "sets": {},
               "recipe_path": project / "02_brief" / AM.RECIPE_NAME, "matrix": None, "matrix_path": None, "matrix_exists": False}
    ctx["_sig"] = sig
    _CTX[str(project)] = ctx
    return ctx


def _build(project: Path) -> dict:
    _schema, atoms = _library()
    rules = AM.load_af_rules()
    th = dict(DEFAULT_TH)
    th.update({k: v for k, v in (rules.get("thresholds") or {}).items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
    ctx = {"project": project, "atoms": atoms, "views": _views(), "compat": _compat(), "rules": rules, "th": th, "sets": {},
           "recipe": None, "recipe_path": project / "02_brief" / AM.RECIPE_NAME, "recipe_problems": [], "recipe_unknown": [],
           "matrix": None, "matrix_path": project / "02_brief" / AM.MATRIX_NAME, "matrix_exists": False,
           "matrix_problems": [], "matrix_warnings": [], "used": [], "anchors": [], "locks": [], "view_id": None, "view": None,
           "ledger": {"others": [], "recent": [], "error": None}}
    recipe, problems = AM.load_recipe(project)
    ctx["recipe_problems"] = list(problems)
    if recipe is None:
        return ctx                                    # no recipe: only the old-rule downgrades run (check() says so)
    ctx["recipe"] = recipe
    ctx["recipe_unknown"] = [x for x in recipe["atoms"] if x not in atoms]
    raw, mpath, mprobs = AM.load_matrix(project)
    ctx["matrix_path"] = mpath
    ctx["matrix_exists"] = bool(mpath and mpath.exists())
    ctx["matrix_problems"] = list(mprobs)
    m = None
    if raw is not None:
        try:
            m, errs, warns = AM.normalize(raw, recipe, atoms)
        except AM.MatrixError as e:
            m, errs, warns = None, [str(e)], []
        ctx["matrix_problems"] += errs
        ctx["matrix_warnings"] = list(warns)
        ctx["matrix"] = None if errs else m           # errors make the matrix unusable (atoms_matrix.normalize)
    m = ctx["matrix"]
    rec = [x for x in recipe["atoms"] if x in atoms]
    # the matrix is the final design: recipe atoms Claude left out of it (brief-atoms 5, "换掉或补上的原子") are not this
    # song's atoms any more; without a usable matrix the recipe is all there is
    ctx["used"] = list(m["used"]) if m else rec
    ctx["dropped"] = [x for x in rec if m and x not in m["used"]]
    ctx["anchors"] = _strs(recipe.get("anchors"))
    ctx["locks"] = _strs(recipe.get("locks"))
    vid = recipe.get("view")
    if isinstance(vid, str) and vid in ctx["views"]:
        ctx["view_id"], ctx["view"] = vid, ctx["views"][vid]
    ctx["ledger"] = _ledger(project)
    return ctx


def _ledger(project: Path) -> dict:
    """The ledger's songs other than this one: all records (`others`) and one record per song, oldest first (`recent`)."""
    out = {"others": [], "recent": [], "error": None, "group": None}
    try:
        import ledger as LG  # noqa: PLC0415
        projects = project.parent
        with contextlib.redirect_stdout(sys.stderr):      # ledger reports bad lines on stdout: keep check-input's output clean
            recs = LG.load(projects)
            try:
                var = LG.variants(projects)
            except Exception:  # noqa: BLE001
                var = {}
        by_id = {r["id"]: r for r in recs if isinstance(r, dict) and isinstance(r.get("id"), str)}
        name = project.name
        group = LG.group_of(name, by_id) if name in by_id else str((var if isinstance(var, dict) else {}).get(name) or name)
        mine_names = {_strip(name), _strip(group)}

        def mine(r: dict) -> bool:
            g = LG.group_of(r["id"], by_id)
            return g in (group, name) or r["id"] == name or _strip(r.get("project") or r["id"]) in mine_names or _strip(g) in mine_names

        others = [r for r in by_id.values() if not r.get("deleted") and not mine(r)]
        latest: dict[str, dict] = {}
        for r in sorted(LG.representatives(others).values(), key=lambda r: (r.get("date") or "", r["id"])):
            latest[_strip(r.get("project") or r["id"])] = r
        out.update(others=others, group=group, recent=sorted(latest.values(), key=lambda r: (r.get("date") or "", r["id"])))
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def _set(ctx: dict, name: str) -> set:
    if name not in ctx["sets"]:
        ctx["sets"][name] = AM.af_set(ctx.get("rules") or {}, name, ctx.get("atoms") or {}) if ctx.get("atoms") else set()
    return ctx["sets"][name]


def _song_set(ctx: dict, r: dict) -> tuple[set, bool]:
    """(atoms of a ledger song, approximate?)"""
    cache = ctx.setdefault("_song_sets", {})
    if r["id"] not in cache:
        if isinstance(r.get("atoms"), list) and r["atoms"]:
            cache[r["id"]] = ({x for x in r["atoms"] if x in ctx["atoms"]}, False)
        else:
            cache[r["id"]] = (_style_atoms(str(r.get("style") or "")), True)
    return cache[r["id"]]


def _song_has(ctx: dict, r: dict, aid: str) -> bool:
    if isinstance(r.get("atoms"), list) and r["atoms"]:
        return aid in r["atoms"]
    return aid in _style_atoms(str(r.get("style") or ""))


def _tension(a: dict) -> int:
    try:
        return int(a.get("tension", 1))
    except (TypeError, ValueError):
        return 1


def _md_section(text: str, num: str) -> str | None:
    m = re.search(rf"^##\s*{re.escape(num)}(?![\d.])[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return m.group(1) if m else None


def _filled(v: str) -> bool:
    return bool(re.sub(r"[_＿\s`—\-…]", "", CB.COMMENT_RE.sub("", v or "")))


def _ids(xs, n: int = 8) -> str:
    xs = list(xs)
    return "、".join(xs[:n]) + (f" 等 {len(xs)} 个" if len(xs) > n else "")


# ------------------------------------------------------------------ lyric_lint's atom mode
def lyric_view(ctx: dict) -> dict | None:
    """Plain data for lyric_lint: the matrix sections, the recipe atoms and which af-rules sets the recipe uses.
    Without a recipe every conditional set counts as empty (the matrix is not read then either)."""
    if ctx.get("fatal"):
        return None
    has = ctx.get("recipe") is not None
    m = ctx.get("matrix")
    used = set(ctx.get("used") or [])
    names = ("uniform_lines", "repetition", "monorhyme", "trot")
    return {"sections": [{"key": s["key"], "kind": s["kind"], "active": set(s["active"])} for s in m["sections"]] if m else None,
            "recipe": used if has else set(),
            "loose_set": _set(ctx, "loose_lines") if has else set(),
            "uses": {n: bool(has and used & _set(ctx, n)) for n in names}}


def section_roles(view: dict, heads: list[str]) -> list[tuple[str, bool]]:
    """(lyric_lint kind, loose?) per lyric section head. A head takes the matrix row it lines up with (in order, by
    name), else the first row of the same name; heads without a row get atoms_matrix.section_kind and the recipe atoms."""
    secs = view.get("sections") or []
    assigned: list[dict | None] = [None] * len(heads)
    by_key: dict[str, dict] = {}
    if secs:
        pairs, _om, _ol = AM.match_sections(secs, heads)
        for mi, hi in pairs:
            assigned[hi] = secs[mi]
        for s in secs:
            by_key.setdefault(s["key"], s)
    out = []
    for h, s in zip(heads, assigned):
        s = s or by_key.get(AM.norm_name(h))
        kind = s["kind"] if s else AM.section_kind(h)
        act = s["active"] if s else view.get("recipe") or set()
        out.append((LL_KINDS.get(kind, "other"), bool(set(act) & (view.get("loose_set") or set()))))
    return out


# ------------------------------------------------------------------ files
def _rel(ctx: dict, p) -> str:
    try:
        return Path(p).resolve().relative_to(ctx["project"]).as_posix()
    except (ValueError, TypeError, OSError):
        return str(p)


def files_used(ctx: dict) -> dict:
    r = ctx.get("recipe") or {}
    scores = r.get("scores") if isinstance(r.get("scores"), dict) else {}
    return {"recipe": str(ctx["recipe_path"]) if ctx.get("recipe") is not None else None,
            "matrix": str(ctx["matrix_path"]) if ctx.get("matrix") else None,
            "matrix_unusable": bool(ctx.get("matrix_exists") and not ctx.get("matrix")),
            "tier": r.get("tier"), "novelty": scores.get("novelty"), "atoms": list(ctx.get("used") or [])}


def files_line(ctx: dict) -> str:
    r = ctx.get("recipe")
    if ctx.get("fatal"):
        return f"原子层（开关 atoms 打开）：没准备好（{ctx['fatal']}）"
    if r is None:
        rp = "没有" + ("（文件读不了）" if ctx.get("recipe_problems") else "")
    else:
        f = files_used(ctx)
        rp = f"{_rel(ctx, ctx['recipe_path'])}（{f['tier'] or '未标'} 档，新颖度 {f['novelty'] if f['novelty'] is not None else '未记'}，{len(f['atoms'])} 个原子）"
    if ctx.get("matrix"):
        mp = _rel(ctx, ctx["matrix_path"])
    elif r is not None and ctx.get("matrix_exists"):
        mp = f"{_rel(ctx, ctx['matrix_path'])}（有错，没用上）"
    else:
        mp = "没有" if r is not None else "没读（没有配方）"
    return f"原子层（开关 atoms 打开）：配方 {rp}；段落矩阵 {mp}"


# ------------------------------------------------------------------ check
def check(text: str, project, ctx: dict) -> list[dict]:
    out: list[dict] = []

    def add(level, field, msg, rule):
        out.append({"level": level, "field": field, "message": msg, "group": GROUP, "rule": rule})

    if ctx.get("fatal"):
        add("WARN", "atoms", f"原子层准备失败，只做旧规则的降级：{ctx['fatal']}", "AM-98")
        return out
    for p in ctx.get("recipe_problems") or []:
        add("WARN", "atoms", f"配方读不了：{p}", "AM-01")
    recipe = ctx.get("recipe")
    if recipe is None:
        add("WARN", "atoms", NO_RECIPE, "AM-01")
        return out
    if ctx.get("recipe_unknown"):
        add("WARN", "atoms", f"配方里有原子库没有的 id（不参与检查）：{_ids(ctx['recipe_unknown'])}", "AM-01")

    secs = CB.parse_sections(text)
    settings = CB.parse_settings(secs.get("settings", ""))
    lyrics = secs.get("lyrics", "")
    instrumental = settings.get("instrumental", "off").lower() in ("on", "yes", "true", "开")
    sung = not instrumental and any(l.strip() and not CB.TAG_RE.match(l) for l in lyrics.splitlines())
    import ledger as LG  # noqa: PLC0415
    feats = LG.features(text)
    m = ctx.get("matrix")
    ctx["_lyrics"] = lyrics                    # per call (the context is cached per project, the card text is not)
    dd = re.search(r"Style 去重（[^）]*）：([^\n]*)", text or "")       # P7c (A5): sp.py compile wrote one meaning once
    ctx["_deduped"] = {seg.split("（")[0].strip() for seg in re.split(r",\s*", dd.group(1)) if seg.strip()} if dd else set()

    problems = list(ctx.get("matrix_problems") or [])
    if not ctx.get("matrix_exists"):
        add("WARN", "matrix", NO_MATRIX, "AM-02")
    elif AM.TEMPLATE_MSG in problems:
        add("WARN", "matrix", NO_MATRIX + "：文件还是模板（template: true）", "AM-02")
        problems = [x for x in problems if x != AM.TEMPLATE_MSG]
    for p in problems:
        add("WARN", "matrix", f"段落矩阵：{p}（原子层的检查没有全做）", "AM-03")
    for w in ctx.get("matrix_warnings") or []:
        # leaving a recipe atom out, or adding one by hand, is a design decision (AF11 judges the additions): numbers only
        info = w.startswith(("矩阵里有配方之外的原子", "配方里的原子没放进任何段落"))
        add("INFO" if info else "WARN", "matrix", f"段落矩阵：{w}", "AM-04")
    if m:
        _alignment(m, lyrics, add)
    hdr = re.search(r"段落矩阵文件：(\S+)", text or "")
    if hdr and ctx.get("matrix_path") and Path(hdr.group(1)).name != Path(ctx["matrix_path"]).name:
        add("WARN", "matrix", f"这张卡是用 {hdr.group(1)} 编的（sp.py compile --matrix），原子层按默认的 {_rel(ctx, ctx['matrix_path'])} 检查："
            "两份不一样时，结果对不上", "AM-09")
    led = ctx.get("ledger") or {}
    if led.get("error"):
        add("WARN", "atoms", f"账本读不了，和以前的歌比较的几条（AF01、AF02、AF06–AF09、AF13）没做：{led['error']}", "AM-08")

    _af_ledger(ctx, feats, m, add)            # AF01, AF02, AF06, AF07, AF08, AF09
    _af_recipe(ctx, m, sung, add)             # AF03, AF04, AF05, AF10, AF11, AF12, AF15
    _af_brief(ctx, Path(project) if project else ctx["project"], add)   # AF13, AF14
    _style_channel(ctx, feats["style"], m, add)
    _first_use(ctx, add)
    _default_off(ctx, Path(project) if project else ctx["project"], add)   # P6 review M1: AM-10
    _p7b_rules(ctx, m, sung, add)             # P7 round 2: AM-11, AM-12, AM-13
    _p7c_rules(ctx, m, add)                   # P7 round 3: AM-14
    out.sort(key=_order)                      # stable: recipe and matrix first, then AF01-AF15 in order, then the rest
    return out


def _raw_matrix(ctx: dict) -> dict:
    """The matrix file as written (the loaded matrix keeps only the keys sp.py compile knows)."""
    p = ctx.get("matrix_path")
    try:
        raw = yaml.safe_load(_read(Path(p)) or "") if p and Path(p).exists() else None
    except yaml.YAMLError:
        raw = None
    return raw if isinstance(raw, dict) else {}


def verse_chorus_vr(m: dict | None) -> tuple[set, set, str | None] | None:
    """V and R atoms (tempo atoms aside) of the first verse and the first chorus, and the chorus cue; None without both."""
    secs = (m or {}).get("sections") or []
    v = next((s for s in secs if s.get("kind") == "verse"), None)
    c = next((s for s in secs if s.get("kind") == "chorus"), None)
    if not v or not c:
        return None
    vr = lambda s: {x for x in s.get("active") or [] if x[:1] in "VR" and not x.startswith("R.tempo.")}  # noqa: E731
    return vr(v), vr(c), c.get("cue")


def _p7b_rules(ctx: dict, m: dict | None, sung: bool, add) -> None:
    """P7 round 2 (2026-11-22): what the first blind test lost on, as reminders (WARN; keep lines turn them into INFO)."""
    raw = _raw_matrix(ctx)
    if ctx.get("view_id") and m and not (str(raw.get("genre") or "").strip() or str(raw.get("style") or "").strip()):
        add("WARN", "matrix", "AM-11 段落矩阵没写 genre（一段英文流派词，编进 Style 的前 20 个词）：P7 盲听里没写流派词的卡，"
            "在“五秒像目标曲风”这一题上更吃亏", "AM-11")
    used = ctx.get("used") or []
    if sung:
        # P7f (review M5): a duet needs a timbre only; its voice parts go into the sections to say who sings there
        duet = (ctx.get("recipe") or {}).get("vocal_gender") == "duet"
        need = (("音色（V.timbre）", "V.timbre."),) + ((("声部（V.part）", "V.part."),) if not duet else ())
        miss = [w for w, p in need if not any(x.startswith(p) for x in used)]
        if miss:
            add("WARN", "atoms", f"AM-12 唱的歌没有{'、'.join(miss)}原子：在矩阵 global 加上（reasons 写理由），人声句才写得出是谁在唱；"
                + ("对唱不要求声部，声部按段放，编译器写成每段谁唱；" if duet else "")
                + "P7 盲听里缺这一项的卡，在“更像一个具体的人”这一题上更吃亏", "AM-12")
        vc = verse_chorus_vr(m)
        if vc and vc[0] == vc[1]:
            msg = ("AM-13 第一段主歌和第一段副歌的唱法（V）、律动（R）原子完全一样：副歌至少换一项（例如换唱法、换鼓型、半速）；"
                   "P7 盲听里不换的卡，在“主歌和副歌不是同一种句子节奏”这一题上输")
            add("INFO" if vc[2] else "WARN", "matrix", msg + ("（副歌写了 cue，按 cue 算，只给信息）" if vc[2] else ""), "AM-13")


NO_DRUMS_CUE_RE = re.compile(r"\b(?:drumless|beatless|no\s+drums|without\s+drums|a\s*cappella|acapella|beat\s+stops|"
                             r"drums?\s+(?:out|later))\b", re.I)
DRUM_CUE_RE = re.compile(r"\b(?:drums?|kicks?|snares?|hi-?hats?|hats|beat|808|kit|percussion|claps?|snaps?)\b", re.I)


def _drumless_cue(cue) -> bool:
    """A matrix cue that keeps the drums out ("drumless", "piano alone", "pads only" with no drum named)."""
    c = str(cue or "")
    return bool(c) and (NO_DRUMS_CUE_RE.search(c) is not None
                        or (re.search(r"\b(?:only|alone)\b", c, re.I) is not None and not DRUM_CUE_RE.search(c)))


def _p7c_rules(ctx: dict, m: dict | None, add) -> None:
    """P7 round 3 (2026-11-22), AM-14: the view's groove from the first seconds. WARN when neither the Intro nor Verse 1
    (the first section when there is neither) has one of the R atoms the view's identity asks for, global ones included;
    INFO when the Intro's matrix cue keeps the drums out on purpose."""
    view = ctx.get("view") or {}
    ident = sorted({str(x) for need in view.get("identity") or [] if isinstance(need, dict)
                    for x in need.get("any_of") or [] if str(x).startswith("R.")})
    secs = (m or {}).get("sections") or []
    if not ident or not secs:
        return
    intro = next((s for s in secs if s.get("kind") == "intro"), None)
    verse = next((s for s in secs if s.get("kind") == "verse"), None)
    look = [s for s in (intro, verse) if s] or secs[:1]
    if any(set(ident) & set(s.get("active") or []) for s in look):
        return
    drumless = intro is not None and _drumless_cue(intro.get("cue"))
    msg = (f"AM-14 开头五秒定曲风：曲风身份的鼓型或律动要在 Intro 或 Verse 1 就进（视图 {ctx.get('view_id')} 身份里的 R 维原子 "
           f"{_ids(ident)}，{'、'.join(str(s.get('name')) for s in look)} 都没有，global 里也没有）；P7 盲听里鼓拖到半分钟左右才进的卡，"
           "在“五秒像目标曲风”这一题上输")
    add("INFO" if drumless else "WARN", "matrix", msg + ("（Intro 的 cue 写明了无鼓，只给信息）" if drumless else ""), "AM-14")


def _order(i: dict) -> tuple:
    r = i["rule"]
    if r.startswith("AF"):
        return (1, r)
    return (0, "") if r in ("AM-01", "AM-02", "AM-03", "AM-04", "AM-05", "AM-08", "AM-98") else (2, r)


def _alignment(m: dict, lyrics: str, add) -> None:
    heads = []
    for line in lyrics.splitlines():
        t = line.strip()
        if CB.TAG_RE.match(t) and not CB.SPEAKER_TAG_RE.match(t) and not CB.PERF_TAG_RE.match(t):
            h = CB._tag_parts(t)[0]
            if AM.norm_name(h) not in ("", "end"):
                heads.append(h)
    if not heads:
        return                                    # instrumental or untagged: nothing to line up
    _pairs, om, ol = AM.match_sections(m["sections"], heads)
    parts = []
    if om:
        parts.append("矩阵里有、歌词里没有：" + _ids((m["sections"][i]["name"] for i in om), 5))
    if ol:
        parts.append("歌词里有、矩阵里没有：" + _ids((heads[i] for i in ol), 5))
    if parts:
        add("WARN", "lyrics", "段落矩阵和歌词的段落标签对不上（按顺序和段落名对齐，空格、大小写不算）：" + "；".join(parts)
            + "。改成同名，编译和检查才知道哪段用哪些原子", "AM-05")


def _af_ledger(ctx: dict, feats: dict, m: dict | None, add) -> None:
    import compose  # noqa: PLC0415
    import ledger as LG  # noqa: PLC0415

    atoms, th = ctx["atoms"], ctx["th"]
    used = ctx["used"]
    U = set(used)
    recent = (ctx.get("ledger") or {}).get("recent") or []
    if not recent:
        return
    # AF01 whole-set overlap
    last = recent[-int(th["AF01_last"]):]
    sims = []
    for r in last:
        s, approx = _song_set(ctx, r)
        sims.append((compose.jaccard(U, s), r["id"], approx))
    near = sorted((x for x in sims if x[0] >= th["AF01_jaccard"]), key=lambda x: (-x[0], x[1]))
    if near:
        add("WARN", "atoms", f"AF01 原子组合和最近 {len(last)} 首里的 {len(near)} 首太像（Jaccard ≥ {th['AF01_jaccard']}）："
            + "、".join(f"{rid} {j:.2f}" for j, rid, _ in near[:3]) + (APPROX if any(a for _, _, a in near[:3]) else "")
            + "：换掉几个听感最重的原子", "AF01")
    # AF02 triples among the most audible atoms
    top = sorted(U, key=lambda x: (-compose.AUDIBLE.get(x[0], 0.5), -compose.executability(atoms[x]), x))[:int(th["AF02_top"])]
    last = recent[-int(th["AF02_last"]):]
    sets = [_song_set(ctx, r) for r in last]
    bad = []
    for t in itertools.combinations(sorted(top), 3):
        hits = [a for s, a in sets if set(t) <= s]
        if len(hits) > th["AF02_max_songs"]:
            bad.append((len(hits), t, any(hits)))
    if bad:
        bad.sort(key=lambda x: (-x[0], x[1]))
        add("WARN", "atoms", f"AF02 听感最重的 {len(top)} 个原子里，有 {len(bad)} 组三个一起的组合在最近 {len(last)} 首里出现超过 "
            f"{th['AF02_max_songs']} 首：" + "；".join(f"{'+'.join(t)}（{n} 首）" for n, t, _ in bad[:3])
            + (APPROX if any(a for _, _, a in bad[:3]) else "") + "：拆开其中一个", "AF02")
    # AF06 countermeasure atoms used too often
    cm = _set(ctx, "countermeasures")
    last = recent[-int(th["AF06_last"]):]
    sets = [_song_set(ctx, r) for r in last]
    over = []
    for x in used:
        if x in cm:
            hits = [a for s, a in sets if x in s]
            if len(hits) >= th["AF06_max_uses"]:
                over.append((x, len(hits), any(hits)))
    if over:
        add("WARN", "atoms", "AF06 对策型原子用得太勤（反套路手法本身也会变成套路）：" + "、".join(f"{x}（最近 {len(last)} 首里用过 {n} 首，这首是第 {n + 1} 次）" for x, n, _ in over)
            + (APPROX if any(a for _, _, a in over) else "") + "：换一种对策，或这首不用", "AF06")
    # AF07 section change pattern and the formula arc
    if m:
        cp = AM.change_pattern(m)
        last = recent[-int(th["AF07_last"]):]
        same = sorted(((AM.pattern_similarity(cp, r["change_pattern"]), r["id"]) for r in last
                       if isinstance(r.get("change_pattern"), list) and r["change_pattern"]), reverse=True)
        same = [x for x in same if x[0] >= th["AF07_same"]]
        if same:
            add("WARN", "matrix", f"AF07 段落之间换维的方式和最近的 {'、'.join(f'{rid}（{s:.2f}）' for s, rid in same[:3])} 几乎一样"
                f"（相似度 ≥ {th['AF07_same']}）：换一两处段落之间变化的维度", "AF07")
    arc = AM.formula_arc(m) if m else AM.cue_arc(feats.get("cues"))
    if arc:
        last = recent[-int(th["AF07_arc_last"]):]
        n = sum(1 for r in last if _record_arc(r))
        if n >= th["AF07_arc_max"]:
            add("WARN", "matrix", f"AF07 这首是“主歌静、预副歌升、副歌最大、桥段减”的弧，最近 {len(last)} 首里已经有 {n} 首是这条弧"
                f"（最多 {th['AF07_arc_max']} 次）" + ("" if m else "（没有段落矩阵，按段落提示近似判断）") + "：换一种能量走向", "AF07")
    # AF08 Style text shape and word 3-grams
    last = recent[-int(th["AF08_last"]):]
    shape = _style_shape(feats["style"])
    same = [r["id"] for r in last if r.get("style") and _style_shape(r["style"]) == shape]
    if same and any(d != "?" for d in shape[1]):              # an all-"?" shape says nothing
        add("WARN", "style", f"AF08 Style 的文字形状（{shape[0]} 句，各句开头的维度 {'-'.join(shape[1])}）和最近的 {'、'.join(same[:3])} 一样"
            "（按原子的写法近似认）：换句数，或换几句开头的原子", "AF08")
    grams = sorted(((LG.jaccard(feats.get("style_3g") or [], r.get("style_3g") or []), r["id"]) for r in last), reverse=True)
    hi = [g for g in grams if g[0] >= th["AF08_3gram"]]
    if hi:
        add("WARN", "style", f"AF08 Style 的词三元组和最近的 {'、'.join(f'{rid}（{j:.0%}）' for j, rid in hi[:3])} 重合太多"
            f"（上限 {th['AF08_3gram']:.0%}）：换掉照搬的整句", "AF08")
    # AF09 high-frequency phrases of the recent songs
    with contextlib.redirect_stdout(sys.stderr):   # `recent`: one record per song (language versions, covers, copies once)
        ov = LG.overused(list(recent), last=int(th["AF09_last"]), min_count=int(th["AF09_min_count"]))
    hot = {k for k, _ in ov.get("phrases") or []}
    mine = {p.strip().lower() for p in re.split(r"[,.;，。；]", feats["style"]) if len(p.strip()) > 3}
    common = sorted(mine & hot)
    if len(common) > th["AF09_max_overlap"]:
        add("WARN", "style", f"AF09 Style 里有 {len(common)} 个短语是最近 {ov.get('songs', 0)} 首的高频短语（上限 {th['AF09_max_overlap']} 个）："
            + "、".join(common[:6]) + "：换成这首自己的说法", "AF09")


def _record_arc(r: dict) -> bool:
    mm = r.get("matrix")
    if isinstance(mm, dict) and isinstance(mm.get("sections"), list) and mm["sections"] \
            and all(isinstance(s, dict) and "kind" in s for s in mm["sections"]):
        try:
            return AM.formula_arc(mm)
        except Exception:  # noqa: BLE001  an odd recorded matrix is not this song's problem
            return False
    return AM.cue_arc(r.get("cues"))


def _first_pos(ms, s: str):
    best = None
    for rxs, need in ms:
        hits = [mt.start() for rx in rxs if (mt := rx.search(s))]
        if len(hits) >= need:
            p = min(hits)
            best = p if best is None else min(best, p)
    return best


def _style_shape(style: str) -> tuple[int, tuple]:
    """(number of sentences, dimension of the atom each sentence opens with or '?') - AF08."""
    import compose  # noqa: PLC0415

    sents = [s.lower() for s in re.split(r"[.。\n]", style or "") if s.strip()]
    cand = _style_atoms(style or "")
    ms = _matchers()
    dims = []
    for s in sents:
        best = None
        for aid in cand:
            p = _first_pos(ms[aid], s)
            if p is not None:
                k = (p, -compose.AUDIBLE.get(aid[0], 0.5), aid)
                best = k if best is None or k < best else best
        dims.append(best[2][0] if best else "?")
    return len(sents), tuple(dims)


def af04_messages(ids: list[str], atoms: dict, th: dict) -> list[str]:
    """AF04 on the given atoms (P7: the free ones): at least AF04_min_contexts main contexts, no context over AF04_max_share."""
    mains = {}
    cover: Counter = Counter()
    for x in ids:
        si = {c: float(v or 0) for c, v in (atoms[x].get("seen_in") or {}).items()}
        if si:
            mains[x] = sorted(si.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        cover.update(c for c, v in si.items() if v >= 0.5)
    msgs = []
    distinct = sorted(set(mains.values()))
    if ids and len(distinct) < th["AF04_min_contexts"]:
        msgs.append(f"原子的主语境只有 {len(distinct)} 个（{'、'.join(distinct) or '无'}），至少要 {th['AF04_min_contexts']} 个")
    if cover and ids:
        top_c, top_n = max(cover.items(), key=lambda kv: (kv[1], kv[0]))
        if top_n / len(ids) > th["AF04_max_share"]:
            msgs.append(f"语境 {top_c} 覆盖了 {top_n / len(ids):.0%} 的原子（上限 {th['AF04_max_share']:.0%}）")
    return msgs


def anchor_roles_missing(fx: list[str], atoms: dict, vocal: bool, m: dict | None) -> tuple[list[str], str | None]:
    """AF12 anchor roles still missing among anchors + locks, and an INFO note when the matrix key / mode set the tonal
    centre instead (P7 calibration: the views without a typical tonal atom cannot fill that role)."""
    import compose  # noqa: PLC0415

    roles = [("R", "脉冲锚（R）"), ("H", "调性中心（H：调式、持续音或静止和弦）")] + ([("VM", "人声锚（V 或 M）")] if vocal else [])
    missing = [(key, label) for key, label in roles if not any(x[:1] in key and compose.role_fits(key, x, atoms) for x in fx)]
    note = None
    if any(k == "H" for k, _ in missing) and m and m.get("key") and m.get("mode"):
        missing = [(k, lb) for k, lb in missing if k != "H"]
        note = f"AF12 调性中心不在锚点里，由段落矩阵的 key / mode 定（{m.get('key')} {m.get('mode')}）"
        if not m.get("key_in_style") and not m.get("midi"):      # P7f (review M2)
            note += "；key_in_style 关、也没有 MIDI，这个调不会传给 Suno（生成后审计里调的核对只作信息，不算照做率）"
    return [lb for _, lb in missing], note


def _af_recipe(ctx: dict, m: dict | None, sung: bool, add) -> None:
    import compose  # noqa: PLC0415

    atoms, th, recipe = ctx["atoms"], ctx["th"], ctx["recipe"]
    used = ctx["used"]
    anchors, locks = ctx["anchors"], ctx["locks"]
    fixed = set(anchors) | set(locks)
    vocal = recipe.get("vocal") is not False
    vid, view = ctx.get("view_id"), ctx.get("view")
    # AF03 away from the centre
    free = [x for x in used if x not in fixed]
    untyp = sorted({x[0] for x in free if compose.typicality(atoms[x], vid, view) < th["AF03_typical"]}, key=DIMS.index)
    if len(untyp) < th["AF03_min_dims"]:
        add("WARN", "atoms", f"AF03 锚点以外只有 {len(untyp)} 个维度选了不典型的原子（{''.join(untyp) or '无'}；典型度按"
            f"{'视图 ' + vid if vid else '主流语境的平均'}算，低于 {th['AF03_typical']} 才算不典型），至少要 {th['AF03_min_dims']} 个", "AF03")
    # AF04 sources (P7 calibration: anchors and locks come from the view by design; only the free atoms count)
    msgs = af04_messages(free, atoms, th)
    if msgs:
        add("WARN", "atoms", "AF04 来源不够多样（锚点和锁定以外的原子）：" + "；".join(msgs), "AF04")
    # AF05 dimensions chosen explicitly
    design = {d: t for d, t in ((m or {}).get("design") or {}).items() if d in DIMS and t}
    with_atoms = {x[0] for x in used}
    dims = with_atoms | set(design) | ({"L"} if sung else set())
    if len(dims) < th["AF05_min_dims"]:
        miss = [d for d in DIMS if d not in dims]
        add("WARN", "atoms", f"AF05 10 维里只显式选了 {len(dims)} 维，至少要 {th['AF05_min_dims']} 维；缺 "
            + "、".join(f"{d}（{DIM_NAMES[d]}）" for d in miss) + "（文字管不住的维度在矩阵的 design 里写一句设计也算）", "AF05")
    hm = [d for d in "HM" if d not in with_atoms and d not in design]
    if hm:
        add("WARN", "atoms", f"AF05 {'、'.join(f'{d}（{DIM_NAMES[d]}）' for d in hm)} 既没有原子，矩阵的 design 里也没写设计："
            "文字管不住也要在 brief 里设计", "AF05")
    # AF10 every atom has a reason (self-check aid)
    if m:
        no_reason = [x for x in used if x not in fixed and x not in m.get("reasons", {})]
        if no_reason:
            add("WARN", "matrix", f"AF10 这些原子在矩阵的 reasons 里没写理由（打中主轴哪个靶子，或者是锚）：{_ids(no_reason)}", "AF10")
    # AF11 idiomatic
    odd = [x for x in used if not compose.idiomatic(atoms[x])]
    if odd:
        add("WARN", "atoms", f"AF11 这些原子在哪个语境里都不够典型（seen_in 都低于 0.5），也没有乐理出处：{_ids(odd)}；手动加的原子要在 brief 里写出处", "AF11")
    # AF12 compatibility, per song and per section; anchor roles
    hard, soft = AM.song_checks(m, used, atoms, ctx["compat"], vocal)
    for h in hard:
        add("ERROR", "atoms", f"AF12 兼容硬规则不过：{h}", "AF12")
    for s in soft:
        add("INFO", "atoms", f"AF12 兼容提醒：{s}", "AF12")
    if m:
        lyr = AM.sung_from_lyrics(m, ctx.get("_lyrics") or "")      # a section with sung words is sung (an Outro line too)
        for c in AM.section_checks(m, atoms, ctx["compat"], vocal_song=vocal, lyric_sung=lyr):
            add(c["level"], "matrix", f"AF12 {c['code']} {c['message']}", "AF12")
    fx = [x for x in anchors + locks if x in atoms]
    missing, note = anchor_roles_missing(fx, atoms, vocal, m)
    if note:
        add("INFO", "atoms", note, "AF12")
    if missing:
        add("WARN", "atoms", f"AF12 锚点不齐：配方的 anchors 和 locks 里没有{'、'.join(missing)}", "AF12")
    # AF15 not new for its own sake
    t3: dict[str, list[str]] = {}
    for x in used:
        if _tension(atoms[x]) >= 3:
            t3.setdefault(x[0], []).append(x)
    for d, lst in sorted(t3.items(), key=lambda kv: DIMS.index(kv[0])):
        if len(lst) >= 2:
            add("WARN", "atoms", f"AF15 {d}（{DIM_NAMES[d]}）维有 {len(lst)} 个 tension 3 的原子（{'、'.join(lst)}）：同一维度只留一个最“怪”的", "AF15")
    for x in anchors:
        if x in atoms and x[0] in "VM" and _tension(atoms[x]) > 1:
            add("WARN", "atoms", f"AF15 人声锚 {x} 的 tension 是 {_tension(atoms[x])}（上限 1），可能伤可唱性", "AF15")


def _af_brief(ctx: dict, project: Path, add) -> None:
    import compose  # noqa: PLC0415

    recipe = ctx["recipe"]
    brief = _read(project / "02_brief" / "brief-atoms.md")
    # AF13 no silent fallback
    floor = compose.DEFAULT_BANDS["B"][0]
    spec_p = project / "02_brief" / "compose-spec.yaml"
    try:
        spec = yaml.safe_load(_read(spec_p)) if spec_p.exists() else None
        tb = (spec or {}).get("tier_bands") if isinstance(spec, dict) else None
        if isinstance(tb, dict) and isinstance(tb.get("B"), list) and tb["B"]:
            floor = float(tb["B"][0])
    except (yaml.YAMLError, TypeError, ValueError):
        pass
    nov = (recipe.get("scores") or {}).get("novelty") if isinstance(recipe.get("scores"), dict) else None
    sec5 = _md_section(brief, "5") or ""
    why = re.search(r"^\s*[-*]\s*理由\s*[:：](.*)$", sec5, re.M)
    if isinstance(nov, (int, float)) and not isinstance(nov, bool) and nov < floor and not (why and _filled(why.group(1))):
        add("WARN", "brief", f"AF13 主卡的新颖度 {nov} 低于 B 档下限 {floor}，brief-atoms.md 第 5 节没写理由：写明为什么回退（“- 理由：”那一行）", "AF13")
    tier = recipe.get("tier")
    if tier == "A":
        recent = (ctx.get("ledger") or {}).get("recent") or []
        prev = recent[-1] if recent else None          # the song right before this one, whatever workflow made it
        if prev and prev.get("atoms_tier") == "A":
            add("WARN", "brief", f"AF13 连续两首都回退到 A 档（上一首是 {prev['id']}）：这首的理由写进 brief-atoms.md 第 5 节，下一首回到 B 档", "AF13")
    # AF14 coherence scores of the chosen candidate (self-check aid)
    if not brief:
        add("WARN", "brief", "AF14 没有 02_brief/brief-atoms.md：连贯度还没打分（模板 templates/brief-atoms.md 第 4 节）", "AF14")
        return
    sec4 = _md_section(brief, "4")
    keys = [k for k in (tier, recipe.get("candidate")) if isinstance(k, str) and k]
    row = None
    for line in (sec4 or "").splitlines():
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if cells and cells[0] in keys:
                row = cells
                break
    label = tier or recipe.get("candidate") or "选定"
    scores = [CB.COMMENT_RE.sub("", c).strip() for c in (row or [])[1:5]]
    if row is None or not any(scores):
        add("WARN", "brief", f"AF14 连贯度还没打分（brief-atoms.md 第 4 节 {label} 那一行）", "AF14")
    elif any(re.fullmatch(r"0(\s*分)?|0\s*/\s*2", c) for c in scores):
        add("WARN", "brief", f"AF14 {label} 档的连贯度有 0 分：连贯度有 0 分的候选不进主卡", "AF14")
    elif not all(scores) or len(scores) < 4:
        add("WARN", "brief", f"AF14 连贯度还没打完（brief-atoms.md 第 4 节 {label} 那一行，4 项里空着 {4 - sum(1 for c in scores if c)} 项）", "AF14")


def _style_channel(ctx: dict, style: str, m: dict | None, add) -> None:
    import compose  # noqa: PLC0415

    atoms = ctx["atoms"]
    phr = (m or {}).get("phrases") or {}
    key_in_style = bool((m or {}).get("key_in_style"))
    low = " ".join((style or "").lower().split())
    # same channel rule as sp.py compile: purpose atoms only with a matrix phrase, the key only with key_in_style; P7f: a
    # duet's voice parts go into the section tags (who sings), not the Style
    duet = (ctx.get("recipe") or {}).get("vocal_gender") == "duet"
    chan = [x for x in ctx["used"] if not (duet and x.startswith("V.part."))
            and (x in phr or ((atoms[x].get("suno") or {}).get("control") in ("strong", "request")
                              and (atoms[x].get("suno") or {}).get("text")
                              and not x.startswith("P.use.")
                              and not (x.startswith("H.mode.") and not key_in_style)))]
    ms = _matchers()
    key_rx = re.compile(r"\bin\s+[a-g](?:#|b|♭|♯)?\s+(?:major|minor)\b")
    bpm_rx = re.compile(r"\b\d{2,3}\s*bpm\b")

    def present(x: str) -> bool:
        if x in phr and " ".join(phr[x].lower().split()) in low:
            return True
        if ms.get(x) and compose._used(ms[x], low):
            return True
        texts = [t.lower() for t in (atoms[x].get("suno") or {}).get("text") or []]
        if any(AM.words_in_one_sentence(t, style) for t in texts + ([phr[x]] if x in phr else [])):
            return True                                                            # merged wording (sp.py compile)
        if x.startswith("H.mode.") and any(key_rx.search(t) for t in texts):      # compile writes the song's own key
            # the Style's own key needs a capital tonic: "in a minor key" is a mood phrase, not A minor (P5 review)
            return bool(re.search(r"\bin\s+[A-G](?:#|b|♭|♯)?\s+(?i:major|minor)\b", style or ""))
        for t in texts:                                                            # and the song's own tempo
            if bpm_rx.search(t) and bpm_rx.search(low):
                rest = " ".join(re.sub(r"\bat\b", " ", bpm_rx.sub(" ", t)).split()).strip(" ,")
                if not rest or rest in low:
                    return True
        return False

    dd = ctx.get("_deduped") or set()
    miss = [x for x in chan if not present(x) and x not in dd]
    if miss:
        add("WARN", "style", f"配方里文字通道的原子在 Style 里找不到：{_ids(miss)}（按原子的 suno.text 近似匹配；换了说法的，"
            "把你用的那句话写进矩阵的 phrases）", "AM-06")
    gone = [x for x in chan if x in dd and not present(x)]
    if gone:
        add("INFO", "style", f"Style 里同一个意思只写了一次（sp.py compile 去重，卡头注释里写着）：{_ids(gone)} 没单独写", "AM-06")


def _first_use(ctx: dict, add) -> None:
    led = ctx.get("ledger") or {}
    if led.get("error"):
        return
    atoms = ctx["atoms"]
    recent = led.get("recent") or []
    first = [x for x in ctx["used"] if atoms[x].get("status") == "assumption" and not any(_song_has(ctx, r, x) for r in recent)]
    approx = any(not (isinstance(r.get("atoms"), list) and r["atoms"]) for r in recent)
    if first:
        add("INFO", "atoms", f"首次使用的 assumption 原子 {len(first)} 个（账本里没认出有哪首用过）：{_ids(first)}"
            + (APPROX if approx else ""), "AM-07")


# ------------------------------------------------------------------ transform (plan 5.3)
def _default_off(ctx: dict, project, add) -> None:
    """P6 review M1 (AM-10): a default_off atom is held back by one of the user's rules; using it needs the user's words.
    A reminder only (WARN); <!-- keep: AM-10 用户原话 --> in the card turns it into INFO."""
    atoms = ctx["atoms"]
    chorus = set(_set(ctx, "final_chorus_change")) | set(_set(ctx, "chorus_text_grows"))
    asked = _asked_chorus_change(project)
    held = [x for x in ctx.get("used") or [] if x in atoms and atoms[x].get("default_off") and not (asked and x in chorus)]
    if held:
        why = "；".join(f"{x}：{str(atoms[x]['default_off'])[:60]}" for x in held[:3])
        add("WARN", "atoms", f"用了默认关的原子（{why}）：用户点名要了才用，要了就在歌词里写 <!-- keep: AM-10 用户原话 -->；"
            "没要就从矩阵和 compose-spec 的 locks 里拿掉", "AM-10")


def _norm_rule(s: str) -> str | None:
    m = re.fullmatch(r"([A-Za-z]{2})-?(\d{2})([A-Za-z]?)", s.strip())
    if not m:
        return None
    p, n, x = m.group(1).upper(), m.group(2), m.group(3).lower()
    return f"AF{n}" if p == "AF" else f"{p}-{n}{x}"


def _keeps(text: str) -> list[tuple[str, str]]:
    """<!-- keep: CB-11 理由 --> lines anywhere in the card. A keep without a reason is ignored."""
    out = []
    for mt in KEEP_RE.finditer(text or ""):
        rule, why = _norm_rule(mt.group(1)), " ".join(mt.group(2).split())
        if rule and why:
            out.append((rule, why))
    return out


def _rule_match(keep: str, rule: str) -> bool:
    """CB-24 also keeps CB-24a ... CB-24g; LL-13 also keeps LL-13c."""
    return rule == keep or (len(rule) == len(keep) + 1 and rule.startswith(keep) and rule[-1].isalpha())


def _af01_filled(project) -> bool:
    """CB-31b: brief-atoms.md section 7 has a filled ledger-compare result on its AF01 line."""
    if not project:
        return False
    sec = _md_section(_read(Path(project) / "02_brief" / "brief-atoms.md"), "7")
    mt = re.search(r"^\s*[-*]\s*AF01[^\n]*$", sec or "", re.M)
    if not mt:
        return False
    line = CB.COMMENT_RE.sub("", mt.group(0))
    parts = re.split(r"[:：]", line, maxsplit=1)
    after = parts[1] if len(parts) > 1 else ""
    if "原子重合" in after:
        seg = re.split(r"[；;\n]", after.split("原子重合", 1)[1], maxsplit=1)[0]
    else:
        seg = after.replace("sp.py ledger compare", "")
    return _filled(seg)


# P6 review M1: the chorus exceptions (rule four; Q4 2026-11-14, Q9 2026-11-21) need the user's own words
CHORUS_CHANGE_WORDS = ("末遍", "最后一遍", "改一行", "改一句", "累积", "越唱越长", "cumulative", "last chorus", "final chorus")


def _user_words(project) -> str:
    """The user's quoted requests: brief-creative's design-area line (check-input's usual source) and brief-atoms section 0."""
    if not project:
        return ""
    p = Path(project)
    words = CB._user_requests(CB._brief_creative(p))
    m = re.search(r"^-\s*user_requests\s*[:：](.*)$", _read(p / "02_brief" / "brief-atoms.md") or "", re.M)
    if m:
        words += " " + CB.COMMENT_RE.sub("", m.group(1))
    return words.strip().lower()


def _asked_chorus_change(project) -> bool:
    return CB._asked_for(_user_words(project), CHORUS_CHANGE_WORDS)


def transform(issues: list[dict], text: str, project, ctx: dict) -> list[dict]:
    """Old checks under the atom layer (plan 5.3), by rule id; then the card's keep lines turn matching WARNs into INFO."""
    has = ctx.get("recipe") is not None
    used = set(ctx.get("used") or [])

    def uses(name: str) -> list[str]:
        return sorted(used & _set(ctx, name)) if has else []

    af01 = _af01_filled(project)
    style = CB.parse_sections(text or "").get("style", "")
    out = []
    for i0 in issues:
        i = dict(i0)
        r = i.get("rule")
        d = i.get("_data") if isinstance(i.get("_data"), dict) else {}
        if r in DROP_ALWAYS or (has and r in DROP_WITH_RECIPE) or (r == "CB-31b" and af01):
            continue
        if r == "CB-39" and i["level"] == "ERROR":
            i["level"] = "WARN"
            i["message"] += "（原子层：一气呵成的曲式可以只写一两个标签；一个都没有时 Suno 把整块当主歌）"
        elif r == "CB-07":
            if uses("free_tempo"):
                continue
            i["level"] = "INFO"
        elif r == "CB-05":
            i["level"] = "INFO"
            if "n" in d:
                i["message"] = f"约 {d['n']} 个描述词（只给数字：原子层只管 1000 字符上限）"
        elif r == "CB-11":
            i["level"] = "INFO"
            if "words" in d:
                i["message"] = f"人声句有 {d['words']} 个词：流派原子离开头越远越可能被忽略（不要求人声在前）"
        elif r == "CB-12" and "chars" in d:
            i["message"] = f"Style 只有 {d['chars']} 字符：太短可能信息不够（核对配方里文字通道的原子是不是都写进去了）"
        elif r == "CB-14" and "bpms" in d:
            i["message"] = (f"Style 里有多个速度或 Part 分段（BPM: {d['bpms']}）：这是一个换速原子，按 suno-prompting.md 第 6 节选执行方式"
                            "（全曲同速倍速切换 / Extend 换 Style / 分段生成再拼接 / 单次生成赌一把）")
        elif r == "CB-18":
            exc = (uses("final_chorus_change") if int(d.get("choruses", 99)) <= 2 else []) + uses("chorus_text_grows")
            if exc and _asked_chorus_change(project):
                continue                   # the user asked for a last-chorus change (Q9) or a cumulative form
            if exc:                        # P6 review M1: the atom alone no longer silences the rule
                i["message"] += ("（配方用了 " + "、".join(exc[:2]) + "，但 user_requests 里没有用户要这种副歌的原话："
                                 "副歌每遍逐字相同是 PROMPT-SOP 铁律四，只在用户点名要时例外）")
        elif r == "CB-24a" and "modes" in d:
            modes = [x for x in d["modes"] if not (x.startswith("modulat") and FX_MOD_RE.search(style))]
            if not modes:
                continue                   # "lfo modulation" is an effect, not a key change (atom P.texture.modulation-fx)
            i["message"] = (f"Style 里写了 {'、'.join(modes)}：调式词在文字通道的效果未验证；默认不写（本项目约定 D1，2026-11-17），"
                            "建议走 MIDI 或只写在 brief；用户要求时把原话抄进 user_requests")
        elif r == "CB-26":
            s = uses("subtract")
            if not s:
                continue
            i["message"] = f"配方选了减法类原子（{'、'.join(s[:3])}），但段落提示里没有退场提示：写进它退出的那一段"
        elif r == "CB-27":
            s = uses("chorus_variation")
            if not s:
                continue
            i["message"] = f"配方选了副歌变化类原子（{'、'.join(s[:3])}），但每遍副歌的段落提示完全一样"
        elif r == "CB-28b":
            if uses("full_climax"):
                continue
            if "tags" in d:
                i["message"] = f"段落提示写了 {'、'.join(d['tags'])}：Suno 会把 biggest、full band 读成加满，是否想要？"
        elif r == "CB-31b":                # P7: before and after the recipe the ledger result goes to brief-atoms section 7
            i["message"] = ("账本里已有歌：定主轴前看 sp.py ledger show --overused；--pick 以后跑 sp.py ledger compare <卡>，"
                            "把原子重合写进 brief-atoms 第 7 节 AF01 那一行（原子层不用填 brief-creative 2a）")
        elif r == "CB-29":
            i["level"] = "INFO"
            i["message"] += "（这条只有一篇来源）"
        elif r in TO_INFO:
            i["level"] = "INFO"
        out.append(i)
    keeps = _keeps(text)
    if keeps:
        for i in out:
            if i["level"] != "WARN" or not i.get("rule"):
                continue
            why = next((w for k, w in keeps if _rule_match(k, i["rule"])), None)
            if why:
                i["level"] = "INFO"
                i["message"] += f"（卡里写了保留理由：{why}）"
    return out
