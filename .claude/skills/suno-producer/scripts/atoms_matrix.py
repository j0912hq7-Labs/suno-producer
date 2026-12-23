"""Section x dimension matrix for an atom recipe (atomic upgrade P4, 2026-11-21). Standard library plus PyYAML (iron rule 15).

The matrix says which atoms sound in which section. It lives in <project>/02_brief/atoms-matrix.yaml (template:
templates/atoms-matrix.yaml) and is read by `sp.py compile` (compile_card.py) and by check-input's atom layer
(atoms_checks.py). Plan: 设计稿 4.6 (matrix, change pattern), 4.3 and compat.yaml (per-section rules).

Shared API (both readers use these, so the two never disagree about what a matrix means):
    project_of(path) -> Path | None
    load_recipe(project) -> (recipe | None, problems)
    load_matrix(project=None, path=None) -> (raw | None, path | None, problems)
    normalize(raw, recipe, atoms) -> (matrix, errors, warnings)
    change_pattern(matrix) -> ["verse>chorus:TX+", ...]          pattern_similarity(a, b) -> 0..1
    formula_arc(matrix) -> bool        cue_arc(ledger_cues) -> bool
    section_checks(matrix, atoms, compat, vocal_song=True, lyric_sung=None) -> [{"level", "code", "section", "index", "message"}]
        (levels from compat.yaml; lyric_sung = sung_from_lyrics(matrix, lyrics) says which sections have sung words)
    match_sections(matrix_sections, lyric_heads) -> (pairs, only_in_matrix, only_in_lyrics)
    load_af_rules() -> dict            af_set(rules, name, atoms) -> set of atom ids
    write_back(project, matrix) -> Path   (matrix + change_pattern into atoms-recipe.yaml, for the ledger; the old recipe
                                           goes to 02_brief/_archive first and every other line of it is kept)
    song_checks(matrix, used, atoms, compat, vocal_song) -> (hard, soft)   (the whole-song part of compat.yaml)

Section semantics: `global` atoms sound in every section. Each section either lists its own atoms (`atoms:`), or changes
the previous section's own atoms with `add:` / `drop:`; a section with neither keeps the previous section's atoms.
active = global + own. Energy is 0-10. `vocal` says whether the lead voice sings in that section; when it is left out,
intro, outro and instrumental breaks count as not sung, everything else as sung (compile passes the lyrics instead).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

SKILL_DIR = HERE.parent
ATOMS_DIR = SKILL_DIR / "references" / "atoms"
AF_RULES = ATOMS_DIR / "af-rules.yaml"
MATRIX_NAME = "atoms-matrix.yaml"
TEMPLATE_MSG = ("段落矩阵还是模板（文件开头有 template: true）：按这首写好 sections、global、tempo 这些，再删掉 template: true 那一行；"
                "编译不用模板里的示例值")
RECIPE_NAME = "atoms-recipe.yaml"
DIMS = "HMRTXFEVPL"
KINDS = ("intro", "verse", "pre", "chorus", "post", "bridge", "break", "outro", "other")
_KIND_RX = (
    ("pre", re.compile(r"^pre-?\s?(chorus|hook)", re.I)),
    ("post", re.compile(r"^post-?\s?chorus", re.I)),
    ("chorus", re.compile(r"^(final\s+|last\s+|double\s+)?(chorus|hook|refrain|副歌|叠句)", re.I)),
    ("verse", re.compile(r"^(rap\s+)?(verse|strophe|stanza|主歌)|^[A]\s*\d*$", re.I)),
    ("bridge", re.compile(r"^(bridge|middle\s*8|桥段)|^[B]\s*\d*$", re.I)),
    ("intro", re.compile(r"^intro|\bintro$|^前奏", re.I)),                       # "Short Instrumental Intro" is an intro
    ("outro", re.compile(r"^(outro|coda|tag|end|尾奏)|\boutro$", re.I)),
    ("break", re.compile(r"^(short\s+)?(instrumental|interlude|break|breakdown|drop|solo|vamp|dance\s+break|间奏)|\bsolo$", re.I)),
)
NOT_SUNG = {"intro", "outro", "break"}
LAYER_FULL = ("T.inst.", "T.synth.", "T.ensemble.", "R.kit.", "R.perc.", "R.bass.")
LAYER_HALF = ("T.artic.", "T.proc.", "T.sfx.")
ABSENCE = {"R.perc.drumless", "R.perc.beatless"}   # they say what is NOT there; their claims.layers is a density, not a layer
MAX_LAYERS_DEFAULT = 6


class MatrixError(ValueError):
    pass


# ------------------------------------------------------------------ files
def project_of(path) -> Path | None:
    """The project folder a card or brief file belongs to (first parent with project.json), or the folder itself."""
    p = Path(path).resolve()
    if (p / "project.json").exists():
        return p
    return next((q for q in p.parents if (q / "project.json").exists()), None)


def _brief(project) -> Path:
    return Path(project) / "02_brief"


def load_recipe(project) -> tuple[dict | None, list[str]]:
    """The recipe `sp.py compose --pick` wrote. (None, []) when there is none; (None, [problem]) when it is broken."""
    if not project:
        return None, []
    p = _brief(project) / RECIPE_NAME
    if not p.exists():
        return None, []
    try:
        r = yaml.safe_load(p.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as e:
        return None, [f"{p.name} 不是合法的 YAML：{e}"]
    if not isinstance(r, dict) or not isinstance(r.get("atoms"), list):
        return None, [f"{p.name} 不是配方（顶层要是映射，atoms 要是列表）"]
    r["atoms"] = [str(x) for x in r["atoms"] if isinstance(x, str)]
    return r, []


def load_matrix(project=None, path=None) -> tuple[dict | None, Path | None, list[str]]:
    p = Path(path) if path else (_brief(project) / MATRIX_NAME if project else None)
    if not p or not p.exists():
        return None, p, []
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as e:
        return None, p, [f"{p.name} 不是合法的 YAML：{e}"]
    if not isinstance(raw, dict):
        return None, p, [f"{p.name} 的顶层要是映射"]
    return raw, p, []


def load_af_rules(path: Path = AF_RULES) -> dict:
    try:
        r = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        r = {}
    r.setdefault("thresholds", {})
    r.setdefault("sets", {})
    return r


def af_set(rules: dict, name: str, atoms: dict) -> set[str]:
    """Resolve one named set of af-rules.yaml into atom ids (unknown ids are dropped; selftest-atoms reports them)."""
    spec = (rules.get("sets") or {}).get(name) or {}
    out = {x for x in spec.get("ids") or [] if x in atoms}
    for pre in spec.get("prefixes") or []:
        out |= {x for x in atoms if x.startswith(pre)}
    if spec.get("legacy_codes"):
        out |= {x for x, a in atoms.items() if re.search(r"(?<![A-Za-z])[KF]\d{2}", str(a.get("legacy") or ""))}
    if spec.get("contexts"):
        lo = float(spec.get("min", 0.5))
        out |= {x for x, a in atoms.items() if any(float((a.get("seen_in") or {}).get(c, 0) or 0) >= lo for c in spec["contexts"])}
    if spec.get("pulse_grid"):
        out |= {x for x, a in atoms.items() if (a.get("claims") or {}).get("pulse_grid") == spec["pulse_grid"]}
    return out


def unknown_set_ids(rules: dict, atoms: dict) -> list[str]:
    return sorted({f"{n}:{x}" for n, s in (rules.get("sets") or {}).items() for x in (s or {}).get("ids") or [] if x not in atoms})


# ------------------------------------------------------------------ sections
def norm_name(name) -> str:
    return re.sub(r"\s+", "", str(name or "")).lower()


def section_kind(name, explicit=None) -> str:
    if explicit:
        k = str(explicit).strip().lower()
        return k if k in KINDS else "other"
    head = re.split(r"\s[-–—]\s*", str(name or "").strip(), maxsplit=1)[0].strip()
    return next((k for k, rx in _KIND_RX if rx.search(head)), "other")   # every alternative is anchored with ^ or $


def _ids(v, where: str, errors: list[str]) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        errors.append(f"{where} 要写成列表（[a, b]），现在是一段文字：{v!r}")
        return []
    if not isinstance(v, list):
        errors.append(f"{where} 要写成列表")
        return []
    return [str(x).strip() for x in v if str(x).strip()]


def normalize(raw: dict, recipe: dict | None, atoms: dict) -> tuple[dict, list[str], list[str]]:
    """Check a raw matrix and resolve every section's active atoms. Errors make the matrix unusable; warnings do not."""
    errors: list[str] = []
    warns: list[str] = []
    if not isinstance(raw, dict):
        raise MatrixError("矩阵的顶层要是映射")
    m: dict = {}
    if raw.get("template") is True:
        errors.append(TEMPLATE_MSG)
    t = raw.get("tempo")
    if t is not None and (isinstance(t, bool) or not isinstance(t, (int, float)) or not 30 <= float(t) <= 250):
        errors.append(f"tempo 要是 30–250 的一个数字（全曲一个速度），现在是 {t!r}")
        t = None
    m["tempo"] = int(round(float(t))) if t is not None else None
    for k in ("key", "mode", "meter", "language", "title", "target_length", "model", "returns", "returns_how", "style", "lyrics",
              "mood"):
        v = raw.get(k)
        m[k] = str(v).strip() if v is not None and str(v).strip() else None
    m["model"] = m["model"] or "v6.1"  # 最新非 mini 旗舰（common.FLAGSHIP_MODEL）
    if m["key"]:
        km = re.fullmatch(r"([A-Ga-g](?:#|b|♭|♯)?)\s+(major|minor|maj|min)", m["key"], re.I)
        if km:                                       # "F minor" -> key F, mode minor
            kmode = {"maj": "major", "min": "minor"}.get(km.group(2).lower(), km.group(2).lower())
            if m["mode"] and m["mode"].lower() != kmode:
                warns.append(f"key 写了 {m['key']}，mode 写了 {m['mode']}：按 key 里的 {kmode} 算")
            m["key"], m["mode"] = km.group(1)[0].upper() + km.group(1)[1:], kmode
    for k, default in (("weirdness", 50), ("style_influence", 50)):
        v = raw.get(k, default)
        m[k] = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 else default
        if v != m[k]:
            warns.append(f"{k} 要是 0–100 的数字，按 {default} 算")
    mm = raw.get("max_mode", "auto")
    mm = {True: "on", False: "off"}.get(mm, mm) if isinstance(mm, bool) else str(mm if mm is not None else "auto").strip().lower()
    if mm not in ("auto", "on", "off"):                   # YAML reads a bare on / off as true / false; both are handled above
        warns.append(f"max_mode 只能写 auto、on、off，现在是 {raw.get('max_mode')!r}：按 auto 算（auto 和 on 一样是开，2026-12-18 起默认开）")
        mm = "auto"
    m["max_mode"] = mm
    for k in ("midi", "key_in_style"):
        v = raw.get(k, False)
        if not isinstance(v, bool):
            errors.append(f"{k} 要是 true 或 false")
            v = False
        m[k] = v
    m["language_in_style"] = raw.get("language_in_style", True) is not False
    for k in ("design", "reasons", "phrases"):
        v = raw.get(k) or {}
        if not isinstance(v, dict):
            errors.append(f"{k} 要是映射（{{键: 文字}}）")
            v = {}
        m[k] = {str(a): str(b).strip() for a, b in v.items() if b is not None and str(b).strip()}
    bad = [d for d in m["design"] if d not in DIMS]
    if bad:
        warns.append(f"design 的键要是维度字母（{DIMS}）：{bad}")
    ex = raw.get("exclude")
    m["exclude"] = None if ex is None else _ids(ex, "exclude", errors)
    m["global"] = _ids(raw.get("global"), "global", errors)
    secs_raw = raw.get("sections")
    if not isinstance(secs_raw, list) or not secs_raw:
        errors.append("sections 要是非空列表（每段一项：name、atoms 或 add / drop、energy）")
        secs_raw = []
    sections, own = [], []
    for n, s in enumerate(secs_raw, 1):
        if not isinstance(s, dict) or not str(s.get("name") or "").strip():
            errors.append(f"第 {n} 段要是映射，并写 name")
            continue
        name = str(s["name"]).strip()
        where = f"段落 {name}"
        if "atoms" in s:
            own = _ids(s.get("atoms"), f"{where} 的 atoms", errors)
            if "add" in s or "drop" in s:
                warns.append(f"{where} 同时写了 atoms 和 add / drop：按 atoms 算")
        else:
            add = _ids(s.get("add"), f"{where} 的 add", errors)
            drop = _ids(s.get("drop"), f"{where} 的 drop", errors)
            miss = [x for x in drop if x not in own and x not in m["global"]]
            if miss:
                warns.append(f"{where} drop 了上一段没有的原子：{miss}")
            gdrop = [x for x in drop if x in m["global"]]
            if gdrop:
                warns.append(f"{where} drop 了全曲原子 {gdrop}：global 里的原子每段都在；要分段进出就把它移出 global")
            both = [x for x in add if x in drop]
            if both:
                warns.append(f"{where} 同一个原子既在 add 又在 drop：{both}，按 add 算（这一段有它）")
            kept = [x for x in own if x not in drop or x in both]
            own = kept + [x for x in add if x not in kept]
        e = s.get("energy")
        if e is not None and (isinstance(e, bool) or not isinstance(e, (int, float)) or not 0 <= e <= 10):
            errors.append(f"{where} 的 energy 要是 0–10，现在是 {e!r}")
            e = None
        v = s.get("vocal")
        if v is not None and not isinstance(v, bool):
            errors.append(f"{where} 的 vocal 要是 true 或 false")
            v = None
        bars = s.get("bars")
        if bars is not None and (isinstance(bars, bool) or not isinstance(bars, int) or not 1 <= bars <= 64):
            errors.append(f"{where} 的 bars 要是 1–64 的整数")
            bars = None
        chords = s.get("chords")
        if chords is not None and not isinstance(chords, list):
            errors.append(f"{where} 的 chords 要是列表（每项一小节，和 templates/harmony-plan.yaml 一样）")
            chords = None
        cue = s.get("cue")
        if isinstance(cue, list):                     # cue: [a, b] is the same as cue: "a, b"
            cue = ", ".join(str(c).strip() for c in cue if str(c).strip())
        elif cue is not None and not isinstance(cue, (str, int, float)):
            errors.append(f"{where} 的 cue 要是一段文字或文字列表")
            cue = None
        if s.get("melody") is not None and not isinstance(s.get("melody"), str):
            errors.append(f"{where} 的 melody 要是一段文字（如 \"E4:1 D4:1 C4:2\"）")
        active = list(dict.fromkeys(m["global"] + [x for x in own if x not in m["global"]]))
        sections.append({"index": len(sections) + 1, "name": name, "key": norm_name(name), "kind": section_kind(name, s.get("kind")), "own": list(own),
                         "active": active, "energy": None if e is None else int(round(float(e))), "vocal": v,
                         "cue": (str(cue).strip() or None) if cue is not None else None,
                         "chords": chords, "bars": bars,
                         "melody": (s["melody"].strip() or None) if isinstance(s.get("melody"), str) else None,
                         "key_change": str(s["key"]).strip() if s.get("key") else None,
                         "mode_change": str(s["mode"]).strip() if s.get("mode") else None})
    prev: set = set()
    for s in sections:
        cur = set(s["active"])
        s["added"] = sorted(cur - prev)
        s["dropped"] = sorted(prev - cur)
        prev = cur
    m["sections"] = sections
    used = list(dict.fromkeys(m["global"] + [x for s in sections for x in s["own"]]))
    if sections and not used:
        errors.append("段落矩阵里一个原子都没有（global 和每段的 atoms / add 都是空的）：按配方把原子放进段落")
    unknown = [x for x in used if x not in atoms]
    if unknown:
        errors.append(f"矩阵里有原子库没有的 id：{unknown[:8]}")
    rec = list((recipe or {}).get("atoms") or [])
    m["recipe_atoms"] = rec
    m["used"] = [x for x in used if x in atoms]
    m["extra"] = [x for x in m["used"] if rec and x not in rec]
    m["unplaced"] = [x for x in rec if x not in used]
    if recipe is None:
        warns.append(f"没有 02_brief/{RECIPE_NAME}：先跑 sp.py compose --pick；没有配方时只按矩阵本身检查")
    if m["extra"]:
        warns.append(f"矩阵里有配方之外的原子（手动加的，AF11 要在 brief 里写出处）：{m['extra'][:8]}")
    if m["unplaced"]:
        warns.append(f"配方里的原子没放进任何段落，也不在 global：{m['unplaced'][:8]}（编译不会用到它们）")
    bad_r = [x for x in m["reasons"] if x not in atoms]
    if bad_r:
        warns.append(f"reasons 里有原子库没有的 id：{bad_r[:5]}")
    if m["returns"] and m["returns"] not in m["used"]:
        warns.append(f"returns 写的 {m['returns']} 不在矩阵里")
    if m["midi"] and not any(s["chords"] for s in sections) and not any(
            atoms.get(x, {}).get("midi_example") for x in m["used"] if x[0] in "HM"):
        warns.append("midi 是 true，但没有一段写 chords，也没有带 midi_example 的和声、旋律原子：和声计划会是空的")
    m["tier"] = (recipe or {}).get("tier")
    m["language"] = m["language"] or (recipe or {}).get("language")
    return m, errors, warns


# ------------------------------------------------------------------ change pattern and arcs
def change_pattern(m: dict) -> list[str]:
    """One token per section boundary: '<kind before>><kind after>:<dims that changed><energy sign>'."""
    out = []
    secs = m.get("sections") or []
    for a, b in zip(secs, secs[1:]):
        diff = set(a["active"]) ^ set(b["active"])
        dims = "".join(d for d in DIMS if any(x[0] == d for x in diff)) or "-"
        ea, eb = a.get("energy"), b.get("energy")
        sign = "" if ea is None or eb is None else ("+" if eb > ea else "-" if eb < ea else "=")
        out.append(f"{a['kind']}>{b['kind']}:{dims}{sign}")
    return out


def pattern_similarity(a, b) -> float:
    x, y = set(a or []), set(b or [])
    return len(x & y) / len(x | y) if x | y else 0.0


def _first(m: dict, kind: str):
    return next((s.get("energy") for s in m.get("sections") or [] if s["kind"] == kind and s.get("energy") is not None), None)


def formula_arc(m: dict) -> bool:
    """'Quiet verse, rising pre-chorus, biggest chorus, bridge drops' (AF07) read from the matrix energies."""
    es = [s["energy"] for s in m.get("sections") or [] if s.get("energy") is not None]
    if not es:
        return False
    v, p, b = _first(m, "verse"), _first(m, "pre"), _first(m, "bridge")
    ch = [s["energy"] for s in m["sections"] if s["kind"] == "chorus" and s.get("energy") is not None]
    if v is None or p is None or b is None or not ch:
        return False
    c = max(ch)
    return v < p < c and c == max(es) and b < c


def cue_arc(cues) -> bool:
    """The same arc read approximately from a ledger record's cue classes (cards without a matrix)."""
    got: dict[str, set] = {}
    for item in cues or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            got.setdefault(str(item[0]), set()).update(item[1] or [])
    chorus = bool(got.get("chorus", set()) & {"biggest", "open", "rising"})
    bridge = bool(got.get("bridge", set()) & {"subtract", "quiet", "stop"})
    lead_in = bool(got.get("verse", set()) & {"quiet", "subtract"}) or "rising" in got.get("pre-chorus", set())
    return chorus and bridge and lead_in


# ------------------------------------------------------------------ per-section compatibility (compat.yaml, section level)
def layer_weight(aid: str, atom: dict) -> float:
    """How many layers an atom adds to a section. Explicit claims.layers wins for sound sources; X atoms describe how
    other atoms relate (or a target density) and add nothing; the lead voice is counted separately."""
    lay = (atom.get("claims") or {}).get("layers")
    if aid in ABSENCE:
        return 0.0
    if aid.startswith(LAYER_FULL):
        return float(lay) if isinstance(lay, int) and not isinstance(lay, bool) and lay > 0 else 1.0
    if aid.startswith(LAYER_HALF):
        return 0.5
    return 0.0


def sung(section: dict, vocal_song: bool, lyric_sung: dict | None = None) -> bool:
    """Is the lead voice singing in this section? The matrix's `vocal` wins; then the lyrics (a section with words is sung,
    an Outro with a sung line included); then the kind (intro, outro, instrumental breaks are not sung)."""
    if not vocal_song:
        return False
    if section.get("vocal") is not None:
        return bool(section["vocal"])
    if lyric_sung and section.get("index") in lyric_sung:
        return bool(lyric_sung[section["index"]])
    return section["kind"] not in NOT_SUNG


def sung_from_lyrics(m: dict, lyrics: str) -> dict[int, bool]:
    """{section index: has sung words} for the matrix sections that line up with a lyric tag (match_sections)."""
    import char_budget as CB  # noqa: PLC0415  - tag regexes only; char_budget never imports this module at load time

    heads, words, cur = [], [], None
    for line in CB.COMMENT_RE.sub("", (lyrics or "").replace("\r\n", "\n")).split("\n"):
        t = line.strip()
        if CB.TAG_RE.match(t) and not CB.SPEAKER_TAG_RE.match(t) and not CB.PERF_TAG_RE.match(t):
            h = CB._tag_parts(t)[0]
            if norm_name(h) in ("", "end"):
                cur = None
                continue
            heads.append(h)
            words.append(False)
            cur = len(heads) - 1
        elif t and cur is not None and not t.startswith("<!--") and not CB.TAG_RE.match(t):
            words[cur] = True
    secs = m.get("sections") or []
    pairs, _om, _ol = match_sections(secs, heads)
    return {secs[i]["index"]: words[j] for i, j in pairs}


def section_checks(m: dict, atoms: dict, compat: dict, vocal_song: bool = True, lyric_sung: dict | None = None) -> list[dict]:
    """compat.yaml rules that only make sense per section: C01, C02, C06, C07, C08, C10. The level of each is the
    rule's own level in compat.yaml (today C01, C02, C06, C10 hard = ERROR; C07, C08 soft = WARN)."""
    import compose  # noqa: PLC0415  - shares the grid table and the two-way conflict map with the generator

    lim = compat.get("limits") or {}
    max_layers = float(lim.get("max_layers", MAX_LAYERS_DEFAULT))
    max_occ = int(lim.get("max_mid_vocal_occupies", 1))
    max_fg = int(lim.get("max_foreground_per_register", 2))
    pg = compat.get("pulse_grid") or {}
    ok_pairs = {frozenset(p) for p in pg.get("compatible_pairs") or []}
    need_ov = {frozenset(p) for p in pg.get("needs_overlay") or []}
    cmap = compose.conflict_map(atoms)
    out: list[dict] = []
    # levels come from compat.yaml (hard = ERROR, soft = WARN), so the rule table stays the single source
    levels = {r.get("id"): ("ERROR" if r.get("level") == "hard" else "WARN") for r in compat.get("rules") or [] if isinstance(r, dict)}

    names = [s["key"] for s in m.get("sections") or []]

    def add(_default, code, s, msg):
        label = s["name"] + (f"（第 {s['index']} 段）" if names.count(s["key"]) > 1 else "")   # repeated names: say which one
        out.append({"level": levels.get(code, _default), "code": code, "section": s["name"], "index": s["index"],
                    "message": f"{label}：{msg}"})

    for s in m.get("sections") or []:
        ids = [x for x in s["active"] if x in atoms]
        cl = {i: (atoms[i].get("claims") or {}) for i in ids}
        owners = [i for i in ids if cl[i].get("low_end") == "owner"]
        if len(owners) > int(lim.get("max_low_end_owner", 1)):
            add("ERROR", "C01", s, f"低频主人 {len(owners)} 个（{', '.join(owners)}），一段只能有一个")
        grids = [(i, cl[i].get("pulse_grid")) for i in ids if cl[i].get("pulse_grid") not in (None, "any")]
        for n, (i, g) in enumerate(grids):
            for j, h in grids[n + 1:]:
                gi, gj = compose._grid_group(g, compat), compose._grid_group(h, compat)
                if gi == gj:
                    continue
                pair = frozenset((gi, gj))
                if pair in need_ov and not (cl[i].get("overlay") or cl[j].get("overlay")):
                    add("ERROR", "C02", s, f"{i}（{g}）和 {j}（{h}）的网格要有一方标 overlay")
                elif pair not in ok_pairs and pair not in need_ov:
                    add("ERROR", "C02", s, f"{i}（{g}）和 {j}（{h}）的脉冲网格不相容")
        is_sung = sung(s, vocal_song, lyric_sung)
        low_inst = any(i[0] == "T" and (cl[i].get("register") == "low" or cl[i].get("low_end") in ("owner", "shares")) for i in ids)
        layers = sum(layer_weight(i, atoms[i]) for i in ids if not (i.startswith("R.bass.") and low_inst)) \
            + (1.0 if is_sung else 0.0) + (1.0 if any(i.startswith("V.stack.") for i in ids) else 0.0)
        if layers > max_layers:
            add("ERROR", "C06", s, f"同时约 {layers:g} 层（乐器、律动、主唱、和声），超过 {max_layers:g}：这一段退掉一两件")
        if is_sung:
            occ = [i for i in ids if cl[i].get("mid_vocal") == "occupies" and i[0] in "TR"]
            if len(occ) > max_occ:
                add("ERROR", "C07", s, f"有主唱，但 {len(occ)} 个伴奏原子占人声频带（{', '.join(occ)}），最多 {max_occ} 个")
        by_reg: dict[str, list[str]] = {}
        for i in ids:
            r = cl[i].get("register")
            if i[0] == "T" and r in ("low", "mid", "high"):
                by_reg.setdefault(r, []).append(i)
        for r, lst in sorted(by_reg.items()):
            if len(lst) > max_fg:
                add("WARN", "C08", s, f"{r} 音区有 {len(lst)} 件（{', '.join(lst)}），前景最多 {max_fg} 件")
        for n, i in enumerate(ids):
            for j in ids[n + 1:]:
                if j in cmap.get(i, set()):
                    add("ERROR", "C10", s, f"{i} 和 {j} 互相冲突，不能同段")
                elif compose.no_kit_clash(i, j, compat):
                    add("WARN", "C11", s, f"{i} 说不用鼓组，{j} 又是整套鼓型：这一段只留一个")
    return out


def song_checks(m: dict | None, used: list[str], atoms: dict, compat: dict, vocal_song: bool = True) -> tuple[list[str], list[str]]:
    """compat.yaml at song level. With a usable matrix only the rules that really are whole-song stay here: C03 (one tempo
    for all tempo bands), C10 requires, and the soft C04 / C05 / C09; C01, C02, C06, C07, C08 and C10 conflicts are
    section rules and come from section_checks. Without a matrix everything stays song level (the P3 candidate view)."""
    import compose  # noqa: PLC0415

    hard, soft = compose.compat_check(list(used), atoms, compat, vocal_song)
    if not m:
        return hard, soft
    hard = [h for h in hard if h.startswith("C03") or (h.startswith("C10") and " 需要 " in h)]
    soft = [s for s in soft if s.startswith(("C04", "C05", "C09"))]
    return hard, soft


# ------------------------------------------------------------------ Style wording
_STOP = {"a", "an", "the", "and", "with", "of", "in", "on", "at", "to", "into", "over", "under", "every", "each", "its",
         "that", "from", "by", "for", "like", "as", "one", "is", "are", "very", "slightly"}


def words_in_one_sentence(phrase: str, style: str) -> bool:
    """A short phrase (up to 4 content words) whose words all sit in one Style sentence counts as written: sp.py compile
    merges 'warm vocal' and 'rap vocal' into 'Warm Korean female alto rap vocal'. compile's coverage and check-input's
    atom layer (AM-06) use the same rule, so the two never disagree. P7: a plural counts as its singular ('breathy close-mic
    vocals' is written when compile merges it into 'breathy close-mic and rap vocal')."""
    def sing(w: str) -> str:
        return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w

    words = [sing(w) for w in re.findall(r"[a-z0-9'-]+", (phrase or "").lower()) if w not in _STOP]
    if not words or len(words) > 4:
        return False
    for sent in re.split(r"[.。\n]", (style or "").lower()):
        toks = {sing(w) for w in re.findall(r"[a-z0-9'-]+", sent)}
        if all(w in toks for w in words):
            return True
    return False


# ------------------------------------------------------------------ lyrics alignment
def match_sections(m_sections: list[dict], heads: list[str]) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Align matrix sections with the lyric tags in order (longest common subsequence on normalised names).
    Returns (matrix index, lyrics index) pairs, matrix indexes without lyrics, lyric indexes without a matrix row."""
    a = [s["key"] for s in m_sections]
    b = [norm_name(h) for h in heads]
    n, k = len(a), len(b)
    dp = [[0] * (k + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(k - 1, -1, -1):
            dp[i][j] = dp[i + 1][j + 1] + 1 if a[i] == b[j] else max(dp[i + 1][j], dp[i][j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < k:
        if a[i] == b[j]:
            pairs.append((i, j))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    pi, pj = {p[0] for p in pairs}, {p[1] for p in pairs}
    return pairs, [x for x in range(n) if x not in pi], [x for x in range(k) if x not in pj]


# ------------------------------------------------------------------ write-back for the ledger
def compact(m: dict) -> dict:
    return {"tempo": m.get("tempo"), "key": m.get("key"), "mode": m.get("mode"), "global": m.get("global") or [],
            "sections": [{"name": s["name"], "kind": s["kind"], "atoms": s["own"], "energy": s.get("energy")}
                         for s in m.get("sections") or []]}


def write_back(project, m: dict) -> Path | None:
    """Put the compact matrix and its change pattern into 02_brief/atoms-recipe.yaml (ledger add reads them)."""
    p = _brief(project) / RECIPE_NAME
    if not p.exists():
        return None
    text = p.read_text(encoding="utf-8-sig")
    r = yaml.safe_load(text) or {}
    if not isinstance(r, dict):
        return None
    new = {"matrix": compact(m), "change_pattern": change_pattern(m)}
    if r.get("matrix") == new["matrix"] and r.get("change_pattern") == new["change_pattern"]:
        return p                                     # nothing changed: leave the file (and its comments) alone
    import datetime as _dt  # noqa: PLC0415
    import shutil  # noqa: PLC0415

    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    arch, n = _brief(project) / "_archive" / f"atoms-recipe.{stamp}.yaml", 1
    while arch.exists():                             # P6 review: two write-backs in one second kept only the second copy
        n += 1
        arch = _brief(project) / "_archive" / f"atoms-recipe.{stamp}-{n}.yaml"
    arch.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, arch)
    # drop the old top-level matrix / change_pattern blocks line by line, keep everything else (comments included)
    out, skip = [], False
    for line in text.splitlines():
        # a column-0 comment also ends the block before it; a column-0 "- " item is a block sequence that belongs to the
        # key above it (yaml.safe_dump writes change_pattern that way: P6 review H1, the second write-back broke the file)
        top = bool(line) and not line[0].isspace() and not line.startswith("- ")
        if top:
            skip = not line.startswith("#") and re.match(r"(matrix|change_pattern)\s*:", line) is not None
        if not skip:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    body = "\n".join(out) + "\n" + yaml.safe_dump(new, allow_unicode=True, sort_keys=False, width=100000)
    p.write_text(body, encoding="utf-8", newline="\n")
    return p
