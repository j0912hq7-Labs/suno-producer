"""Atom combination generator (atomic upgrade P3, 2026-11-21). Standard library plus PyYAML (iron rule 15).

    sp.py compose <project> [--spec FILE] [--seed N] [--n 45] [--out DIR] [--pick A|B|C|<cand id>] [--json]

Reads 02_brief/compose-spec.yaml (template: templates/compose-spec.yaml) and writes 02_brief/atoms-candidates.md and
.json (or into --out). --pick writes 02_brief/atoms-recipe.yaml, which `sp.py ledger add` records.
Plan: 设计稿 chapter 4 (4.1 steps 2-6, 4.2 operators, 4.3 compatibility, 4.4 novelty, 4.6 tiers).

What it does, in order:
 1. checks the spec (types, locks, anchors); fills the anchor roles a song needs (pulse R, voice V or M, tonal centre H)
    from the view's identity and centre;
 2. pools: per dimension, the atoms that are idiomatic somewhere (AF11), not rejected, not default_off, not AI defaults,
    not excluded, not in conflict with a lock or anchor (both directions), tempo-, key- and vocal-gender-compatible;
 3. three sampling modes by seed (MishMasher's coherent / blend / chaos): weights favour typical, neutral or untypical
    atoms relative to the anchor view; every mode also weighs recent use (ledger), executability on Suno, relevance to
    the concept keywords, and (blend, chaos) keeps away from the view's gravity atoms;
 4. operators (operators.yaml), only in the dimensions each one declares: swap, exaggerate, subtract, transplant change
    the atom set through the same eligibility checks as sampling; the others become hints for the section matrix (P4).
    The coherent mode only takes hint operators, so the A tier stays close to the centre;
 5. compatibility (compat.yaml) at song level: hard failures drop the candidate; soft ones are flagged and cost a little
    in the ranking (layers and lead-voice band are hard only per section, in P4's matrix);
 6. scores: novelty N = 0.6 x pair rarity + 0.4 x (1 - share of the candidate one recent song already used),
    executability S, a keyword-coherence proxy C (Claude scores the real coherence in the brief);
 7. picks: A from coherent, B from blend, C from chaos, each inside its provisional novelty band with its minimum of rare
    pairs when possible, ranked by S x C minus soft flags, kept apart by Jaccard.
The numbers are design assumptions (plan 4.4); the bands are provisional, set from the P3 replays, until P7 calibrates.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import json
import random
import re
import shutil
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import atoms as A  # noqa: E402

DIM_ORDER = "HMRTXFEVPL"
AUDIBLE = {"T": 1.0, "R": 1.0, "V": 1.0, "X": 0.8, "F": 0.8, "P": 0.7, "H": 0.6, "M": 0.6, "E": 0.6, "L": 0.4}
CTRL = {"strong": 1.0, "request": 0.75, "weak": 0.45, "none": 0.2}
SINGLE_SUBS = {"R.kit", "R.meter", "R.tempo", "F.whole", "E.contour", "M.scale", "V.part", "H.mode", "P.era"}
MAINSTREAM = ["pop", "pop-mandopop", "rock", "hip-hop", "electronic", "rnb-soul", "mandopop-guofeng", "kpop-jpop"]
DEFAULT_PER_DIM = {"H": 1, "M": 1, "R": 2, "T": 3, "X": 1, "F": 1, "E": 1, "V": 2, "P": 1, "L": 1}
# provisional bands from the P3 replays (5 songs + one worked example). Plan 4.6 had 0.25-0.40 /
# 0.45-0.65 / 0.65-0.85, which no candidate reaches once the ledger distance of a new song is near 1.
# P7 calibration (2026-11-22, first blind test): the B picks at 0.80-0.84 needed atom swaps in every song and lost on
# "fits the genre in five seconds" in 2 of 3; the bands move down by about 0.08. Verified only by the second pilot round.
DEFAULT_BANDS = {"A": [0.50, 0.64], "B": [0.62, 0.76], "C": [0.76, 0.92]}
MIN_RARE_PAIRS = {"A": 1, "B": 3, "C": 5}          # plan 4.6
MODES = ("coherent", "blend", "chaos")
MODE_TIER = {"coherent": "A", "blend": "B", "chaos": "C"}
SET_OPS = {"OP.swap", "OP.exaggerate", "OP.subtract", "OP.transplant"}
SOFT_COST = 0.03
GENDER_PARTS = {"female": {"soprano", "mezzo", "alto"}, "male": {"tenor", "baritone", "bass", "countertenor"}}
STOP = {"a", "an", "the", "and", "with", "of", "in", "on", "at", "to", "into", "over", "under", "every", "each", "its",
        "that", "from", "by", "for", "like", "as", "one", "is", "are", "very", "slightly"}
_LANG_SUFFIX = re.compile(r"-(en|ja|ko|vi|zh)$")
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


class SpecError(ValueError):
    pass


# ------------------------------------------------------------------ inputs
def load_spec(path: Path) -> dict:
    spec = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    if not isinstance(spec, dict):
        raise SpecError(f"{path} 应当是一个映射")
    return spec


def check_spec(spec: dict) -> tuple[dict, list[str]]:
    """Type checks with plain messages (review L6); returns a normalised copy and warnings."""
    s = dict(spec)
    warns: list[str] = []
    for k in ("locks", "lock_dims", "anchors", "exclude_atoms", "dims"):
        v = s.get(k)
        if v is None:
            continue
        if isinstance(v, str):
            raise SpecError(f"spec 的 {k} 应当是列表（写成 [a, b]），现在是一段文字：{v!r}")
        if not isinstance(v, list):
            raise SpecError(f"spec 的 {k} 应当是列表：{v!r}")
        s[k] = [str(x) for x in v]
    c = s.get("concept")
    if c is not None and not isinstance(c, dict):
        raise SpecError("spec 的 concept 应当是 {spine, targets, keywords} 映射")
    kw = (c or {}).get("keywords") or []
    if isinstance(kw, str) or not isinstance(kw, list):
        raise SpecError("concept.keywords 应当是列表")
    for k in kw:
        k = str(k)
        if _CJK.search(k) and len(k.strip()) < 2:
            warns.append(f"关键词“{k}”是单个字，命中会太多；中文关键词用两个字以上的词")
    for k in ("tempo", "seed"):
        v = s.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise SpecError(f"spec 的 {k} 应当是数字，现在是 {v!r}")
    if s.get("tempo") is not None and not 30 <= float(s["tempo"]) <= 250:
        warns.append(f"tempo {s['tempo']} 超出 30–250，速度过滤会把几乎所有带速度带的原子排掉")
    pd = s.get("per_dim")
    if pd is not None and (not isinstance(pd, dict) or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                                              for v in pd.values())):
        raise SpecError("spec 的 per_dim 应当是 {维: 非负整数}")
    vg = s.get("vocal_gender")
    if vg is not None and vg not in ("female", "male", "duet"):
        raise SpecError("vocal_gender 只能是 female、male、duet 或不写")
    if s.get("vocal") is not None and not isinstance(s["vocal"], bool):
        raise SpecError("vocal 应当是 true 或 false")
    return s, warns


# P7 (2026-11-22): lyric atoms written for one language are named L.<sub>.<lang>-... (L.prosody.ja-no-n-tsu-peak).
# Only the L dimension is read this way: "H.prog.vi-iv-i-iii" is a Roman numeral, not Vietnamese (P6 doubt 3).
_ATOM_LANG = re.compile(r"^L\.[a-z]+\.(zh|ja|ko|en|vi|yue)-")
_LANG_SPLIT = re.compile(r"\s*(?:[+,/;&、，]|\band\b)\s*")


def song_langs(v) -> set[str] | None:
    """The song's languages from spec.language: 'ko', 'ko+en', ['ko', 'en'], 'Korean / English' -> {'ko', 'en'}.
    None when nothing is written or nothing is recognised: then no atom is filtered by language."""
    if v is None:
        return None
    items = v if isinstance(v, (list, tuple)) else _LANG_SPLIT.split(str(v))
    try:
        from compile_card import lang_code  # noqa: PLC0415  compile_card imports this module, so only a late import
    except Exception:  # noqa: BLE001
        def lang_code(s):
            s = str(s or "").strip().lower()
            return s.split("-")[0] if re.fullmatch(r"[a-z]{2,3}(-[a-z]{2,4})?", s) else None
    out = {c for c in (lang_code(x) for x in items if str(x).strip()) if c}
    if "yue" in out:
        out.add("zh")           # the Chinese meter and rhyme atoms are about written Chinese: Cantonese songs use them too
    return out or None


def lang_ok(aid: str, langs: set | None) -> bool:
    """A language-tagged lyric atom fits only a song in that language; every other atom always fits."""
    if not langs:
        return True
    m = _ATOM_LANG.match(aid)
    return not m or m.group(1) in langs


def load_compat(root: Path) -> dict:
    return yaml.safe_load((root / "compat.yaml").read_text(encoding="utf-8")) or {}


def no_kit_clash(a: str, b: str, compat: dict) -> bool:
    """C11: a "drumless" atom and a full kit pattern contradict each other inside one section."""
    t = compat.get("no_kit") or {}
    none, blocks, exc = t.get("atoms") or [], tuple(f"{x}." for x in t.get("blocks") or []), t.get("except") or []
    return bool(blocks) and any(x in none and y.startswith(blocks) and y not in exc for x, y in ((a, b), (b, a)))


def load_operators(root: Path) -> list[dict]:
    p = root / "operators.yaml"
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("operators", []) if p.exists() else []


def conflict_map(atoms: dict) -> dict[str, set]:
    """Conflicts in both directions (review L2: many pairs are written on one side only)."""
    m: dict[str, set] = {aid: set() for aid in atoms}
    for aid, a in atoms.items():
        for c in a.get("conflicts") or []:
            if c in atoms:
                m[aid].add(c)
                m[c].add(aid)
    return m


def _texts(a: dict) -> list[str]:
    return [t.lower() for t in A._texts(a)]


def _matchers(a: dict) -> list[tuple[list, int]]:
    """How to tell that a card's Style used this atom (approximate): per written form, a list of regexes and how many
    of them must hit. Short forms (up to 4 words) must appear whole; longer ones need two of their content bigrams."""
    out = []
    for t in _texts(a):
        words = re.findall(r"[a-z0-9'-]+", t)
        if not words:
            continue
        if len(words) <= 4:
            out.append(([re.compile(r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, words)) + r"(?![a-z0-9])")], 1))
        else:
            bis = [re.compile(r"(?<![a-z0-9])" + re.escape(x) + r"\s+" + re.escape(y) + r"(?![a-z0-9])")
                   for x, y in zip(words, words[1:]) if x not in STOP and y not in STOP]
            if bis:
                out.append((bis, min(2, len(bis))))
    return out


def _used(ms: list[tuple[list, int]], style: str) -> bool:
    return any(sum(1 for rx in rxs if rx.search(style)) >= need for rxs, need in ms)


def ledger_sets(atoms: dict, last: int, projects: Path | None = None) -> tuple[list[tuple[str, set]], dict[str, float], list[str]]:
    """Atom sets of the ledger's last N songs (recipe atoms when recorded, otherwise matched from the Style text,
    which is approximate), each atom's recent-use rate, and warnings. Language versions count as one song."""
    warns: list[str] = []
    try:
        import ledger  # noqa: PLC0415
        with contextlib.redirect_stdout(sys.stderr):      # ledger reports bad lines on stdout; keep --json clean (L8)
            recs = ledger.load(projects)
            reps_all = list(ledger.representatives(recs).values())
    except Exception as e:  # noqa: BLE001
        return [], {}, [f"账本读不了，当作没有以前的歌：{e}"]
    if not recs:
        warns.append("账本是空的：离账本距离按 1 算，新颖度会整体偏高")
    latest: dict[str, dict] = {}
    for r in sorted(reps_all, key=lambda r: (r.get("date") or "", r["id"])):
        latest[_LANG_SUFFIX.sub("", str(r.get("project") or r["id"]))] = r
    reps = sorted(latest.values(), key=lambda r: (r.get("date") or "", r["id"]))[-last:]
    match = {aid: _matchers(a) for aid, a in atoms.items()}
    songs = []
    for r in reps:
        if isinstance(r.get("atoms"), list) and r["atoms"]:
            s = {x for x in r["atoms"] if x in atoms}
        else:
            style = str(r.get("style") or "").lower()
            s = {aid for aid, ms in match.items() if ms and _used(ms, style)} if style else set()
        songs.append((r["id"], s))
    use: dict[str, float] = {}
    for _, s in songs:
        for aid in s:
            use[aid] = use.get(aid, 0) + 1
    if songs:
        use = {k: v / len(songs) for k, v in use.items()}
    return songs, use, warns


# ------------------------------------------------------------------ atom-level numbers
def idiomatic(a: dict) -> bool:
    si = a.get("seen_in") or {}
    return a["_dim"] == "L" or (si and max(si.values()) >= 0.5) or "乐理" in str(a.get("source", ""))


def typicality(a: dict, view_id: str | None, view: dict | None = None) -> float:
    si = a.get("seen_in") or {}
    if view_id:
        extra = (view or {}).get("typical_extra")
        extra = extra if isinstance(extra, dict) else {}
        try:
            ex = float(extra.get(a["id"], 0.0) or 0.0)
        except (TypeError, ValueError):
            ex = 0.0
        return float(max(si.get(view_id, 0.0), ex, A.inherited_typical(a, view)))
    vals = [float(si.get(c, 0.0)) for c in MAINSTREAM]
    return sum(vals) / len(vals)


def executability(a: dict) -> float:
    s = a.get("suno") or {}
    e = max(CTRL.get(s.get("control"), 0.2), CTRL.get(s.get("tag_control"), 0.0))
    if a.get("midi_example") and s.get("control") in ("none", "weak"):
        e = max(e, 0.5)                       # the MIDI channel can make it real (user uploads, plan Q4)
    if s.get("local_post"):
        e = max(e, 0.6)                       # local post-production can make it real (plan Q8)
    return e


def _kw_regex(k: str):
    k = k.strip().lower()
    if not k:
        return None
    if _CJK.search(k):
        return re.compile(re.escape(k))                                  # Chinese, Korean, Japanese: substring
    return re.compile(r"(?<![a-z0-9])" + re.escape(k) + r"(?![a-z0-9])")  # English: whole words (ice is not voice)


def relevance(a: dict, kw_rx: list) -> float:
    if not kw_rx:
        return 0.5
    hay = " ".join([str(a.get("name", "")), str(a.get("what", "")), str(a.get("sounds_like", ""))] + _texts(a)).lower()
    hits = sum(1 for rx in kw_rx if rx.search(hay))
    return min(1.0, hits / 2.0)


def tempo_ok(a: dict, bpm: float | None) -> bool:
    band = (a.get("claims") or {}).get("tempo_band")
    # 2026-12-22: a tempo atom names the tempo itself ("slow ballad"), so half or double time does not make it fit
    ks = (1,) if str(a.get("id") or "").startswith("R.tempo.") else (0.5, 1, 2)
    return not (bpm and band) or any(band[0] <= bpm * k <= band[1] for k in ks)


def tonal_ok(x: str | None, y: str | None, compat: dict) -> bool:
    if not x or not y or "any" in (x, y) or x == y:
        return True
    pairs = (compat.get("tonal") or {}).get("compatible") or []
    return [x, y] in pairs or [y, x] in pairs


def gender_ok(aid: str, gender: str | None) -> bool:
    if not gender or gender == "duet" or not aid.startswith("V.part."):
        return True
    return aid.split(".")[2] in GENDER_PARTS.get(gender, set())


# ------------------------------------------------------------------ compatibility (song level)
def _grid_group(g: str, compat: dict) -> str | None:
    for name, members in ((compat.get("pulse_grid") or {}).get("groups") or {}).items():
        if g in members:
            return name
    return None


def compat_check(ids: list[str], atoms: dict, compat: dict, vocal: bool = True,
                 conflicts: dict[str, set] | None = None) -> tuple[list[str], list[str]]:
    """compat.yaml at song level. C06 (layers) and C07 (lead-voice band) are per section: here they are soft and the
    section matrix (P4) enforces them hard."""
    hard, soft = [], []
    lim = compat.get("limits") or {}
    cl = {i: (atoms[i].get("claims") or {}) for i in ids}
    owners = [i for i in ids if cl[i].get("low_end") == "owner"]
    if len(owners) > 2:
        hard.append(f"C01 低频主人 {len(owners)} 个：{', '.join(owners)}")
    elif len(owners) == 2:
        soft.append(f"C01 两个低频主人（{', '.join(owners)}），段落矩阵要把它们分到不同段落")
    pg = compat.get("pulse_grid") or {}
    ok_pairs = {frozenset(p) for p in pg.get("compatible_pairs") or []}
    need_ov = {frozenset(p) for p in pg.get("needs_overlay") or []}
    grids = [(i, cl[i].get("pulse_grid")) for i in ids if cl[i].get("pulse_grid") not in (None, "any")]
    for n, (i, g) in enumerate(grids):
        for j, h in grids[n + 1:]:
            gi, gj = _grid_group(g, compat), _grid_group(h, compat)
            if gi == gj:
                continue
            pair = frozenset((gi, gj))
            overlay = cl[i].get("overlay") or cl[j].get("overlay")
            if pair in need_ov and not overlay:
                hard.append(f"C02 {i}（{g}）和 {j}（{h}）的网格要有一方标 overlay")
            elif pair not in ok_pairs and pair not in need_ov:
                hard.append(f"C02 {i}（{g}）和 {j}（{h}）的脉冲网格不相容")
    bands = [cl[i]["tempo_band"] for i in ids if cl[i].get("tempo_band")]
    # one song tempo x; every band holds x itself or, within one window, its half or its double (never both)
    if bands and not any(all(any(b[0] <= x * k <= b[1] for k in win) for b in bands)
                         for x in range(40, 221) for win in ((0.5, 1), (1, 2))):
        hard.append("C03 速度带没有交集：" + "、".join(f"{i} {cl[i]['tempo_band']}" for i in ids if cl[i].get("tempo_band")))
    crowd = lim.get("crowded") or {"harm_rate": "fast", "energy": 3}
    if any(cl[i].get("harm_rate") == crowd.get("harm_rate") for i in ids) and \
            any(cl[i].get("energy") == crowd.get("energy") for i in ids if i[0] == "R"):
        soft.append("C04 和声换得快又配密集律动，可能拥挤")
    tonals = [(i, cl[i].get("tonal")) for i in ids if cl[i].get("tonal") not in (None, "any")]
    bridge_subs = tuple((compat.get("tonal") or {}).get("bridge_subs") or [])
    for n, (i, x) in enumerate(tonals):
        for j, y in tonals[n + 1:]:
            if not tonal_ok(x, y, compat):
                bridged = bool(bridge_subs) and any(k.startswith(bridge_subs) and k not in (i, j) for k in ids)   # L1
                soft.append(f"C05 {i}（{x}）和 {j}（{y}）调性不相容" + ("，有桥接原子" if bridged else "，没有桥接原子"))
    max_layers = int(lim.get("max_layers", 6))
    layers = sum(int(cl[i].get("layers") or 0) for i in ids)
    if layers > max_layers:
        soft.append(f"C06 声明的层数合计 {layers}，段落矩阵里同一时刻要压到 {max_layers} 层以内")
    if vocal:
        occ = [i for i in ids if cl[i].get("mid_vocal") == "occupies" and i[0] != "V"]
        if len(occ) > int(lim.get("max_mid_vocal_occupies", 1)):
            soft.append(f"C07 {len(occ)} 个伴奏原子占人声频带（{', '.join(occ)}），段落矩阵里有主唱的段落只留 1 个")
    by_reg: dict[str, list[str]] = {}
    for i in ids:
        r = cl[i].get("register")
        if i[0] in "TX" and r in ("low", "mid", "high"):
            by_reg.setdefault(r, []).append(i)
    for r, lst in sorted(by_reg.items()):
        if len(lst) > int(lim.get("max_foreground_per_register", 2)):
            soft.append(f"C08 {r} 音区有 {len(lst)} 个原子（{', '.join(lst)}），前景最多两个")
    br = [cl[i].get("brightness") for i in ids if cl[i].get("brightness")]
    if len(br) >= 3 and len(set(br)) == 1 and br[0] in ("dark", "bright"):
        soft.append(f"C09 明暗全是 {br[0]}")
    cm = conflicts if conflicts is not None else conflict_map(atoms)
    for n, i in enumerate(ids):
        for j in ids[n + 1:]:
            if j in cm.get(i, set()):
                hard.append(f"C10 {i} 和 {j} 互相冲突")
            elif no_kit_clash(i, j, compat):
                soft.append(f"C11 {i} 和 {j} 不能同段出现，段落矩阵要把它们分到不同段落")
        for r in atoms[i].get("requires") or []:
            if r not in ids:
                hard.append(f"C10 {i} 需要 {r}")
    return sorted(set(hard)), sorted(set(soft))


# ------------------------------------------------------------------ candidate scores
def pair_rarity(a: dict, b: dict) -> float | None:
    sa, sb = a.get("seen_in") or {}, b.get("seen_in") or {}
    if not sa or not sb:
        return None                           # unknown: an atom with no context is not evidence of a rare pair
    co = max((min(sa[c], sb[c]) for c in set(sa) & set(sb)), default=0.0)
    return 1.0 - co


def jaccard(x: set, y: set) -> float:
    return len(x & y) / len(x | y) if x | y else 0.0


def score(ids: list[str], anchors: set, atoms: dict, songs: list, kw_rx: list) -> dict:
    free = [i for i in ids if i not in anchors]
    num = den = 0.0
    rare_pairs = 0
    for n, i in enumerate(ids):
        for j in ids[n + 1:]:
            if i in anchors and j in anchors:
                continue
            w = AUDIBLE.get(i[0], 0.5) * AUDIBLE.get(j[0], 0.5)
            r = pair_rarity(atoms[i], atoms[j])
            if r is None:
                r = 0.5
            elif r >= 0.8 and w >= 0.6:
                rare_pairs += 1
            num += w * r
            den += w
    rarity = num / den if den else 0.0
    s = set(ids)
    nearest = max(((len(s & ss) / len(s) if s else 0.0, sid) for sid, ss in songs), default=(0.0, None))
    dist = 1.0 - nearest[0]          # share of this candidate's atoms that one recent song already used
    novelty = 0.6 * rarity + 0.4 * dist
    wsum = sum(AUDIBLE.get(i[0], 0.5) for i in ids) or 1.0
    exec_s = sum(AUDIBLE.get(i[0], 0.5) * executability(atoms[i]) for i in ids) / wsum
    coh = (sum(relevance(atoms[i], kw_rx) for i in free) / len(free)) if free else 0.0
    cover: dict[str, int] = {}
    for i in ids:
        for c, v in (atoms[i].get("seen_in") or {}).items():
            if v >= 0.5:
                cover[c] = cover.get(c, 0) + 1
    top_view, top_n = max(cover.items(), key=lambda kv: (kv[1], kv[0]), default=(None, 0))
    tension = sum(int(atoms[i].get("tension", 1)) for i in free)
    share = top_n / len(ids) if ids else 1.0
    return {"novelty": round(novelty, 3), "pair_rarity": round(rarity, 3), "ledger_distance": round(dist, 3),
            "nearest_song": nearest[1], "exec": round(exec_s, 3), "coherence_proxy": round(coh, 3),
            "rare_pairs": rare_pairs, "tension": tension, "top_view": top_view, "top_view_share": round(share, 2),
            "outside_known": rare_pairs >= 3 and share <= 0.6}


# ------------------------------------------------------------------ sampling
def _weighted_pick(rng: random.Random, pool: list[tuple[str, float]]) -> str | None:
    total = sum(w for _, w in pool)
    if total <= 0:
        return None
    r = rng.random() * total
    acc = 0.0
    for aid, w in pool:
        acc += w
        if r <= acc:
            return aid
    return pool[-1][0]


def build_pools(atoms: dict, spec: dict, compat: dict, fixed: set, cmap: dict) -> dict[str, list[str]]:
    excl = set(spec.get("exclude_atoms") or [])
    bpm = spec.get("tempo")
    tonal = spec.get("tonal")
    gender = spec.get("vocal_gender")
    langs = song_langs(spec.get("language"))
    blocked = set()
    for x in fixed:
        blocked |= cmap.get(x, set())
    pools: dict[str, list[str]] = {d: [] for d in DIM_ORDER}
    for aid in sorted(atoms):
        a = atoms[aid]
        if aid in fixed or aid in excl or aid in blocked:
            continue
        if a.get("status") == "rejected" or a.get("default_off") or a.get("ai_default"):
            continue
        if not idiomatic(a) or not tempo_ok(a, bpm) or not gender_ok(aid, gender) or not lang_ok(aid, langs):
            continue
        if not tonal_ok((a.get("claims") or {}).get("tonal"), tonal, compat):
            continue
        pools[a["_dim"]].append(aid)
    return pools


REF_ATOMS = 1573              # 2026-12-22: the library size when P7 calibrated the two floors below
THIN_VIEW = 0.5               # a view that borrows its centre (inherits) has few atoms of its own: halve the floor again


def floor_scale(n_atoms: int, view: dict | None) -> float:
    """The floors let an untypical atom in; their total mass grows with the library. Scaling them by REF_ATOMS / n keeps
    the typical share of B where P7 left it (before: rnb-soul 0.58 -> 0.44, jazz 0.61 -> 0.49 after the 2517-atom library)."""
    k = min(1.0, REF_ATOMS / n_atoms) if n_atoms else 1.0
    return k * (THIN_VIEW if (view or {}).get("inherits") else 1.0)


def mode_weight(a: dict, mode: str, view_id: str | None, view: dict | None, use: dict, kw_rx: list, wts: dict,
                gravity: set, floor: float = 1.0) -> float:
    t = typicality(a, view_id, view)
    # a view has a few dozen typical atoms and hundreds of untypical ones: the bases are set so that coherent draws
    # almost only typical atoms, blend about half and half, chaos almost only untypical ones (plan 4.9, MishMasher)
    if mode == "coherent":
        base = (0.02 * floor ** 0.5 + t) ** (2.0 * wts.get("a", 1.0))
    elif mode == "chaos":
        base = (1.05 - t) ** (2.0 * wts.get("a", 1.0))
    else:
        base = (0.05 * floor + t) ** wts.get("a", 1.0)
    if mode != "coherent" and a["id"] in gravity:
        base *= 0.3                           # the view's gravity atoms are where it slides to: not where B and C go
    u = use.get(a["id"], 0.0)
    return (base * (1.0 - min(u, 0.95)) ** wts.get("b", 1.0) * executability(a) ** wts.get("c", 1.0)
            * (0.3 + 0.7 * relevance(a, kw_rx)) ** wts.get("d", 1.0))


def _sub(aid: str) -> str:
    return ".".join(aid.split(".")[:2])


def eligible(aid: str, chosen: list[str], ctx: dict, replacing: str | None = None) -> bool:
    """The same checks for sampling and for operator replacements (review L3)."""
    atoms = ctx["atoms"]
    rest = [x for x in chosen if x != replacing]
    if aid in rest:
        return False
    sub = _sub(aid)
    if sub in SINGLE_SUBS and any(_sub(x) == sub for x in rest):
        return False
    if any(x in ctx["cmap"].get(aid, set()) for x in rest):
        return False
    if any(no_kit_clash(aid, x, ctx.get("compat") or {}) for x in rest):
        return False
    if int(atoms[aid].get("tension", 1)) == 3 and any(int(atoms[x].get("tension", 1)) == 3 and x[0] == aid[0] for x in rest):
        return False
    return True


def sample_candidate(rng: random.Random, mode: str, ctx: dict) -> tuple[list[str], list[str]]:
    atoms, spec = ctx["atoms"], ctx["spec"]
    fixed = ctx["fixed"]
    chosen: list[str] = list(ctx["fixed_sorted"])
    hints: list[str] = []
    per_dim = {**DEFAULT_PER_DIM, **{k: int(v) for k, v in (spec.get("per_dim") or {}).items()}}
    for d in ctx["dims"]:
        need = max(0, per_dim.get(d, 1) - sum(1 for x in chosen if x[0] == d))   # per_dim counts locks and anchors
        for _ in range(need):
            pool = [(aid, ctx["weights"][mode][aid]) for aid in ctx["pools"][d] if eligible(aid, chosen, ctx)]
            pick = _weighted_pick(rng, pool)
            if not pick:
                break
            chosen.append(pick)
            for r in atoms[pick].get("requires") or []:
                if r in atoms and r not in chosen and r in ctx["pool_set"] and eligible(r, chosen, ctx):
                    chosen.append(r)
    ops = ctx["operators"] if mode != "coherent" else [o for o in ctx["operators"] if o.get("id") not in SET_OPS]
    n_ops = rng.randint(0, 1) if mode == "coherent" else rng.randint(1, 3)
    for op in (rng.sample(ops, min(n_ops, len(ops))) if ops else []):
        oid = op.get("id", "")
        op_dims = set(op.get("dims") or DIM_ORDER)
        fr = [x for x in chosen if x not in fixed and x[0] in op_dims]       # only where the operator applies (M3)
        if oid == "OP.swap" and fr:
            old = rng.choice(fr)
            alt = [(x, ctx["weights"]["chaos"][x]) for x in ctx["pools"][old[0]] if eligible(x, chosen, ctx, replacing=old)]
            new = _weighted_pick(rng, alt)
            if new:
                chosen[chosen.index(old)] = new
                hints.append(f"{oid}：{old} 换成 {new}")
        elif oid == "OP.exaggerate" and fr:
            old = rng.choice(fr)
            alt = sorted((x for x in ctx["pools"][old[0]] if _sub(x) == _sub(old) and eligible(x, chosen, ctx, replacing=old)),
                         key=lambda x: (-int(atoms[x].get("tension", 1)), x))
            if alt and int(atoms[alt[0]].get("tension", 1)) > int(atoms[old].get("tension", 1)):
                chosen[chosen.index(old)] = alt[0]
                hints.append(f"{oid}：{old} 推到更极端的 {alt[0]}")
        elif oid == "OP.subtract":
            what = rng.choice(["chords", "kit"])
            if what == "chords" and "H" in op_dims and any(x[0] == "H" for x in fr):
                chosen = [x for x in chosen if not (x[0] == "H" and x not in fixed)]
                hints.append(f"{oid}：不用和弦，只留持续音、齐奏或单线（和声维不再选原子）")
            elif what == "kit" and "R" in op_dims and "R.perc.drumless" in ctx["pool_set"] \
                    and not any(x.startswith("R.kit.") for x in fixed):                         # M4
                trial = [x for x in chosen if not (x.startswith("R.kit.") and x not in fixed)]
                if eligible("R.perc.drumless", trial, ctx):
                    chosen = trial + ["R.perc.drumless"]
                    hints.append(f"{oid}：不用鼓组，律动交给别的乐器（R.perc.drumless）")
        elif oid == "OP.transplant" and fr:
            old = rng.choice(fr)
            far = [x for x in ctx["pools"][old[0]] if typicality(atoms[x], ctx["view_id"], ctx["view"]) < 0.1
                   and max((atoms[x].get("seen_in") or {"": 0}).values()) >= 0.7 and eligible(x, chosen, ctx, replacing=old)]
            if far:
                new = rng.choice(sorted(far))
                chosen[chosen.index(old)] = new
                hints.append(f"{oid}：从远处语境移植 {new}，代替 {old}")
        elif oid not in SET_OPS:
            pool = [x for x in chosen if x[0] in op_dims] or chosen
            a1, a2 = rng.choice(pool), rng.choice(pool)
            hints.append(f"{oid}（{op.get('name', '')}）：{op.get('what', '')}　建议落在 {a1}" + (f" × {a2}" if a2 != a1 else ""))
    out = []
    for x in chosen:
        if x not in out:
            out.append(x)
    return out, hints


TONAL_SUBS = ("H.mode.", "H.pedal.", "H.static.")


def role_fits(key: str, aid: str, atoms: dict) -> bool:
    """The tonal-centre role (H) needs an atom that sets a centre: a mode, a pedal or a static chord, or any H atom that
    claims a tonality. P4 replays found H.rhythm.chorus-doubles (harmonic rhythm, tonal: any) filling that role."""
    if key != "H":
        return True
    tonal = (atoms[aid].get("claims") or {}).get("tonal")
    return aid.startswith(TONAL_SUBS) or tonal not in (None, "any")


def fill_anchors(spec: dict, view_id: str | None, view: dict | None, atoms: dict, rng: random.Random,
                 locks: list[str], pools_probe: dict, cmap: dict, vocal: bool) -> tuple[list[str], list[str]]:
    """Explicit anchors, else one per view identity line; then make sure the pulse (R), voice (V or M) and tonal centre
    (H) roles are covered, taking the view's most typical eligible atom for a missing role (review M5, M6)."""
    warns: list[str] = []
    langs = song_langs(spec.get("language"))
    anchors = [x for x in spec.get("anchors") or [] if x in atoms]
    if not anchors:
        for it in (view or {}).get("identity") or []:
            opts = [x for x in it.get("any_of") or [] if x in atoms and atoms[x].get("status") != "rejected"
                    and not atoms[x].get("ai_default") and not atoms[x].get("default_off")   # P6: the centre or a held-back atom is never an anchor
                    and lang_ok(x, langs)                                                     # P7: never another language's lyric atom
                    and tempo_ok(atoms[x], spec.get("tempo"))                                 # P7 calibration: fits the song's tempo
                    and (vocal or x[0] != "V") and not any(c in locks for c in cmap.get(x, set()))]
            if any(x in locks for x in it.get("any_of") or []):
                continue
            if not opts:
                held = [x for x in it.get("any_of") or [] if x in atoms and (atoms[x].get("ai_default") or atoms[x].get("default_off"))]
                other = [x for x in it.get("any_of") or [] if x in atoms and not lang_ok(x, langs)]
                if held:
                    warns.append("视图身份有一条只剩 AI 默认或默认关的原子（" + "、".join(held[:3])
                                 + "），不补成锚点；要它就写进 spec 的 locks")
                elif other:
                    warns.append("视图身份有一条只剩别的语言的歌词原子（" + "、".join(other[:3])
                                 + f"），这首的语言是 {'、'.join(sorted(langs or []))}，不补成锚点")
                elif any(x in atoms and not tempo_ok(atoms[x], spec.get("tempo")) for x in it.get("any_of") or []):
                    warns.append(f"视图身份有一条的原子速度带都不含 {spec.get('tempo')} BPM（"
                                 + "、".join(x for x in (it.get("any_of") or [])[:3] if x in atoms) + "），不补成锚点；要它就写进 spec 的 locks")
                continue
            anchors.append(rng.choice(sorted(opts)))
    roles = {"R": "脉冲锚（R）", "H": "调性中心（H）"}
    if vocal:
        roles["VM"] = "人声锚（V 或 M）"
    for key, label in roles.items():
        if any(x[0] in key and role_fits(key, x, atoms) for x in locks + anchors):
            continue
        cands = sorted(((typicality(atoms[x], view_id, view), x) for d in key for x in pools_probe.get(d, [])
                        if role_fits(key, x, atoms)
                        and not any(c in locks + anchors for c in cmap.get(x, set()))
                        and not (d == "V" and int(atoms[x].get("tension", 1)) > 1)), reverse=True)
        if view_id and cands and cands[0][0] >= 0.5:
            anchors.append(cands[0][1])
            warns.append(f"{label}缺，按视图中心补上 {cands[0][1]}")
        elif view_id:
            warns.append(f"缺{label}：视图 {view_id} 里没有典型度 ≥0.5 的可用原子。在 spec 的 locks 里写一个"
                         + ("，或者在段落矩阵写 key 和 mode" if key == "H" else "")
                         + "（写了 anchors，视图身份的锚就都不补了）")
        else:
            warns.append(f"缺{label}：spec 的 anchors 里补一个（没有视图时生成器不替你选）")
    return anchors, warns


def run(spec: dict, root: Path = A.DEFAULT_ROOT, views_dir: Path = A.VIEWS_DIR, n: int = 45, seed: int | None = None,
        projects: Path | None = None, ledger_last: int = 8, lib: tuple | None = None) -> dict:
    spec, warns = check_spec(spec)
    schema, atoms = lib if lib else A.load_library(root)
    views = A.load_views(views_dir)
    compat = load_compat(root)
    cmap = conflict_map(atoms)
    seed = int(seed if seed is not None else spec.get("seed", 20261121))
    rng = random.Random(seed)
    vocal = spec.get("vocal") is not False
    view_id = spec.get("view") or None
    view = views.get(view_id) if view_id else None
    if view_id and not view:
        warns.append(f"没有视图 {view_id}（看 references/genre-views/ 的文件名）：这次按主流语境的平均典型度算")
        view_id = None                                                                       # M1
    atoms = A.with_view(atoms, view_id, view)                 # 2026-12-22：视图写了 inherits 才有变化
    locks = [x for x in spec.get("locks") or [] if x in atoms]
    warns += [f"锁定的原子不存在：{x}" for x in spec.get("locks") or [] if x not in atoms]
    warns += [f"锚点原子不存在：{x}" for x in spec.get("anchors") or [] if x not in atoms]
    langs = song_langs(spec.get("language"))
    if spec.get("language") not in (None, "", []) and not langs:
        warns.append(f"语言 {spec.get('language')!r} 不认识（认得 zh、ko、ja、en、vi、yue，以及 Korean、ko-KR、ko+en 这类写法）："
                     "歌词原子不按语言过滤")
    warns += [f"锁定或锚点的原子 {x} 是别的语言的歌词写法（这首是 {'、'.join(sorted(langs))}）"
              for x in dict.fromkeys(list(spec.get("locks") or []) + list(spec.get("anchors") or []))
              if x in atoms and not lang_ok(x, langs)]
    for i, x in enumerate(locks):                                                             # L5
        if atoms[x].get("status") == "rejected":
            warns.append(f"锁定的原子 {x} 已淘汰（rejected）")
        if not tempo_ok(atoms[x], spec.get("tempo")):
            warns.append(f"锁定的原子 {x} 的速度带 {(atoms[x].get('claims') or {}).get('tempo_band')} 和 tempo {spec.get('tempo')} 不合")
        for y in locks[i + 1:]:
            if y in cmap.get(x, set()):
                warns.append(f"锁定的原子 {x} 和 {y} 互相冲突：候选都会过不了兼容硬规则")
        if not vocal and x[0] == "V":
            warns.append(f"vocal 是 false，但锁定了人声原子 {x}")
    gravity = {x for x in (view or {}).get("gravity_atoms") or [] if x in atoms}
    dims = [d for d in (spec.get("dims") or list("HMRTXFEVP")) if d in DIM_ORDER and d not in (spec.get("lock_dims") or [])]
    if not vocal:
        dims = [d for d in dims if d != "V"]
    kw = [str(k) for k in (spec.get("concept") or {}).get("keywords") or []]
    kw_rx = [r for r in (_kw_regex(k) for k in kw) if r]
    probe = build_pools(atoms, spec, compat, set(locks), cmap)
    anchors, aw = fill_anchors(spec, view_id, view, atoms, rng, locks, probe, cmap, vocal)
    warns += aw
    for x in anchors:
        if x[0] == "V" and int(atoms[x].get("tension", 1)) > 1:
            warns.append(f"AF15 人声锚 {x} 的 tension 大于 1，可能伤可唱性")
        if atoms[x].get("status") == "rejected":
            warns.append(f"锚点 {x} 已淘汰（rejected）")
    fixed_sorted = locks + [x for x in anchors if x not in locks]
    songs, use, lw = ledger_sets(atoms, ledger_last, projects)
    warns += lw
    pools = build_pools(atoms, spec, compat, set(fixed_sorted), cmap)
    pool_set = {x for d in pools for x in pools[d]}
    wts = {**{"a": 1.0, "b": 1.0, "c": 1.0, "d": 1.0}, **(spec.get("weights") or {})}
    fl = floor_scale(len(atoms), view)
    weights = {m: {aid: mode_weight(atoms[aid], m, view_id, view, use, kw_rx, wts, gravity, fl) for aid in sorted(pool_set)}
               for m in MODES}
    ctx = {"atoms": atoms, "spec": spec, "fixed": set(fixed_sorted), "fixed_sorted": fixed_sorted, "dims": dims,
           "pools": pools, "pool_set": pool_set, "weights": weights, "cmap": cmap, "compat": compat, "view_id": view_id, "view": view,
           "operators": sorted(load_operators(root), key=lambda o: o.get("id", ""))}
    cands = []
    per_mode = [n // 3 + (1 if k < n % 3 else 0) for k in range(3)]
    k = 0
    for mode, count in zip(MODES, per_mode):
        for _ in range(count):
            k += 1
            ids, hints = sample_candidate(rng, mode, ctx)
            ids = sorted(ids, key=lambda x: (DIM_ORDER.index(x[0]), x))
            hard, soft = compat_check(ids, atoms, compat, vocal, cmap)
            sc = score(ids, set(anchors), atoms, songs, kw_rx)
            cands.append({"id": f"c{k:02d}", "mode": mode, "atoms": ids, "hints": hints, "hard": hard, "soft": soft, **sc})
    bands = spec.get("tier_bands") if isinstance(spec.get("tier_bands"), dict) else DEFAULT_BANDS
    picks = choose(cands, bands)
    return {"tool": "compose", "seed": seed, "view": view_id, "locks": locks, "anchors": anchors, "dims": dims,
            "vocal": vocal, "vocal_gender": spec.get("vocal_gender"), "language": spec.get("language"),
            "keywords": kw, "ledger_songs": [s for s, _ in songs], "pool_sizes": {d: len(pools[d]) for d in DIM_ORDER},
            "warnings": warns, "candidates": cands, "picks": picks,
            "pass_rate": round(sum(1 for c in cands if not c["hard"]) / len(cands), 3) if cands else 0.0}


NEAR_BAND_TOL = 0.03          # P7: fallback keeps the candidates within this of the nearest distance to the band


def nearest_to_band(pool: list[dict], lo: float, hi: float) -> list[dict]:
    """P7 calibration: the candidates nearest to [lo, hi] (within NEAR_BAND_TOL of the nearest one), so a mode whose
    draws all fall outside the band still gives its closest candidates, not its most executable far one."""
    if not pool:
        return []
    dist = lambda c: max(lo - c["novelty"], c["novelty"] - hi, 0.0)  # noqa: E731
    best = min(dist(c) for c in pool)
    return sorted((c for c in pool if dist(c) <= best + NEAR_BAND_TOL), key=lambda c: (dist(c), c["id"]))


def choose(cands: list[dict], bands: dict) -> dict:
    picks: dict[str, dict] = {}
    chosen: list[tuple[str, set]] = []
    for mode in MODES:
        tier = MODE_TIER[mode]
        lo, hi = bands.get(tier, [0, 1])
        pool = [c for c in cands if c["mode"] == mode and not c["hard"]]
        inband = [c for c in pool if lo <= c["novelty"] <= hi and c["rare_pairs"] >= MIN_RARE_PAIRS[tier]]
        how = ("在新颖度区间内、罕见对够数" if inband
               else "区间内没有够格的候选，取这一模式里离区间最近的几张再挑（区间是 P7 第一次校准后的值，P7 三轮用过、第三轮过线）")
        use = inband or nearest_to_band(pool, lo, hi)
        ranked = sorted(use, key=lambda c: (-(c["exec"] * (0.5 + 0.5 * c["coherence_proxy"]) - SOFT_COST * len(c["soft"])), c["id"]))
        pick, note = None, ""
        for c in ranked:
            if all(jaccard(set(c["atoms"]), s) < 0.7 for _, s in chosen):
                pick = c
                break
        if not pick and ranked:
            pick = ranked[0]
            close = max(chosen, key=lambda ts: jaccard(set(pick["atoms"]), ts[1]))
            note = f"和 {close[0]} 档的原子重合较多（Jaccard {jaccard(set(pick['atoms']), close[1]):.2f}），这一模式里没有更不同的候选"   # L4
        if pick:
            chosen.append((tier, set(pick["atoms"])))
            picks[tier] = {"candidate": pick["id"], "how": how, "band": [lo, hi], **({"note": note} if note else {})}
    return picks


# ------------------------------------------------------------------ output
def _by_dim(ids: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for x in ids:
        out.setdefault(x[0], []).append(x)
    return out


def render_md(res: dict, atoms: dict) -> str:
    L = [f"# 原子组合候选（sp.py compose，种子 {res['seed']}）", "",
         "> 生成器给的是候选，不是答案：连贯度由 Claude 在 brief 里逐项打分；数值是设计稿 4.4 的设计假设，新颖度区间是 P7 第一次校准后的值（P7 三轮用过、第三轮过线，仍是待确认假设）。",
         f"> 视图：{res['view'] or '无（按主流语境算典型度）'}；锁定：{', '.join(res['locks']) or '无'}；锚点：{', '.join(res['anchors']) or '无'}",
         f"> 参与的维度：{''.join(res['dims'])}；人声：{'有' if res['vocal'] else '纯器乐'}"
         + (f"（{res['vocal_gender']}）" if res.get("vocal_gender") else "") + (f"；语言 {res['language']}" if res.get("language") else ""),
         f"> 概念关键词：{', '.join(res['keywords']) or '无'}；账本最近 {len(res['ledger_songs'])} 首（Style 文字匹配，近似）",
         f"> 候选 {len(res['candidates'])} 个，过兼容硬规则的 {res['pass_rate']:.0%}", ""]
    for w in res["warnings"]:
        L.append(f"- 提醒：{w}")
    if res["warnings"]:
        L.append("")
    L += ["## 三张候选", ""]
    by_id = {c["id"]: c for c in res["candidates"]}
    for tier in ("A", "B", "C"):
        p = res["picks"].get(tier)
        if not p:
            L += [f"### {tier} 档：没有过硬规则的候选", ""]
            continue
        c = by_id[p["candidate"]]
        L += [f"### {tier} 档 = {c['id']}（{c['mode']}；{p['how']}，区间 {p['band']}）",
              f"新颖度 {c['novelty']}（组合罕见度 {c['pair_rarity']}、离账本 {c['ledger_distance']}，最近的是 {c['nearest_song'] or '—'}）；"
              f"可执行度 {c['exec']}；连贯度粗分 {c['coherence_proxy']}；罕见对 {c['rare_pairs']}；tension 合计 {c['tension']}；"
              f"覆盖最多的语境 {c['top_view']}（{c['top_view_share']:.0%}）" + ("；**在本库已知的风格分布之外**" if c["outside_known"] else ""), ""]
        if p.get("note"):
            L.append(f"- 注意：{p['note']}")
        for d, ids in _by_dim(c["atoms"]).items():
            L.append(f"- {d}：" + "；".join(f"`{x}` {atoms[x].get('name', '')}" + ("（锚）" if x in res["anchors"] else "（锁）" if x in res["locks"] else "")
                                         for x in ids))
        for h in c["hints"]:
            L.append(f"- 算子：{h}")
        for s in c["soft"]:
            L.append(f"- 注意：{s}")
        L.append("")
    L += ["## 全部候选", "", "| id | 模式 | 新颖度 | 可执行 | 连贯粗分 | 罕见对 | 硬规则 | 软提醒 | 原子数 |", "|---|---|---|---|---|---|---|---|---|"]
    for c in res["candidates"]:
        L.append(f"| {c['id']} | {c['mode']} | {c['novelty']} | {c['exec']} | {c['coherence_proxy']} | {c['rare_pairs']} | "
                 f"{'过' if not c['hard'] else '不过：' + c['hard'][0][:40]} | {len(c['soft'])} | {len(c['atoms'])} |")
    L += ["", "## 下一步", "- 在 brief 里给三张候选的连贯度逐项打分（每个原子打中主轴哪个靶子、有没有桥、像一个世界还是拼盘），选定一张。",
          "- `sp.py compose <项目> --pick B`（或候选 id）把它写成 `02_brief/atoms-recipe.yaml`；P4 的编译器从它出输入卡。"]
    return "\n".join(L) + "\n"


def _recipe_doc(res: dict, which: str) -> tuple[str, dict]:
    by_id = {c["id"]: c for c in res["candidates"]}
    cid = res["picks"].get(which, {}).get("candidate") if which in ("A", "B", "C") else which
    c = by_id.get(cid or "")
    if not c:
        raise SpecError(f"没有这张候选：{which}")
    recipe = {"tool": "compose", "seed": res["seed"], "candidate": c["id"],
              "tier": next((t for t, p in res["picks"].items() if p["candidate"] == c["id"]), None),
              "view": res["view"], "vocal": res["vocal"], "vocal_gender": res.get("vocal_gender"), "language": res.get("language"),
              "locks": res["locks"], "anchors": res["anchors"], "atoms": c["atoms"],
              "by_dim": _by_dim(c["atoms"]), "hints": c["hints"], "soft": c["soft"],
              "scores": {k: c[k] for k in ("novelty", "pair_rarity", "ledger_distance", "exec", "coherence_proxy", "rare_pairs", "tension")},
              "matrix": None, "change_pattern": None}
    text = ("# 选定的原子配方（sp.py compose --pick）。matrix 由 P4 的段落矩阵填；ledger add 会记下 atoms。\n"
            + yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False, width=100000))
    return text, recipe


def write_recipe(res: dict, which: str, path: Path) -> dict:
    text, recipe = _recipe_doc(res, which)
    path.write_text(text, encoding="utf-8")
    return recipe


def archive_before_pick(res: dict, which: str, path: Path) -> list[Path]:
    """P6: --pick used to overwrite the project's only recipe. Before it does, keep the old recipe, and the section matrix
    unless it is still the template, in 02_brief/_archive/ with the old tier in the name (atoms-recipe.B.<time>.yaml), so an
    A card can be made and the B design put back. Nothing is copied when the new pick writes the same text."""
    if not path.exists():
        return []
    new_text, _ = _recipe_doc(res, which)
    try:
        old_text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        old_text = None                              # unreadable: keep a copy anyway, tier unknown (P6 review L3)
    if old_text == new_text:
        return []
    try:
        old = yaml.safe_load(old_text) if old_text is not None else None
    except yaml.YAMLError:
        old = None
    tier = re.sub(r"[^A-Za-z0-9]", "", str((old.get("tier") if isinstance(old, dict) else None) or "")) or "x"
    pairs = [(path, "atoms-recipe")]
    matrix = path.parent / "atoms-matrix.yaml"
    if matrix.exists():
        try:
            m = yaml.safe_load(matrix.read_text(encoding="utf-8-sig"))
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            m = None
        if not (isinstance(m, dict) and m.get("template") is True):
            pairs.append((matrix, "atoms-matrix"))
    arch = path.parent / "_archive"
    arch.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    saved = []
    for src, stem in pairs:
        dst, n = arch / f"{stem}.{tier}.{stamp}.yaml", 1
        while dst.exists():
            n += 1
            dst = arch / f"{stem}.{tier}.{stamp}-{n}.yaml"
        shutil.copy2(src, dst)
        saved.append(dst)
    return saved


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="sp.py compose", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("project", nargs="?", help="项目目录（读 02_brief/compose-spec.yaml，写 02_brief/atoms-candidates.*）")
    p.add_argument("--spec", type=Path)
    p.add_argument("--seed", type=int)
    p.add_argument("--n", type=int, default=45)
    p.add_argument("--out", type=Path, help="输出目录（默认项目的 02_brief）")
    p.add_argument("--pick", help="把 A / B / C 或某个候选 id 写成 atoms-recipe.yaml")
    p.add_argument("--root", type=Path, default=A.DEFAULT_ROOT)
    p.add_argument("--views", type=Path, default=A.VIEWS_DIR)
    p.add_argument("--projects", type=Path, help="账本所在的 projects 目录（默认工作区的 projects）")
    p.add_argument("--json", action="store_true", help="只把结果 JSON 打到屏幕，不写文件")
    a = p.parse_args(argv)
    proj = Path(a.project) if a.project else None
    if proj and not proj.is_dir():
        from common import PROJECTS_DIR  # noqa: PLC0415
        proj = PROJECTS_DIR / a.project
    spec_path = a.spec or (proj / "02_brief" / "compose-spec.yaml" if proj else None)
    if not spec_path or not spec_path.exists():
        print(f"找不到 compose-spec：{spec_path}（模板见 templates/compose-spec.yaml）")
        return 2
    root = a.root.resolve()
    lib = A.load_library(root)                                   # read once (review L10)
    try:
        res = run(load_spec(spec_path), root, a.views.resolve(), a.n, a.seed, a.projects, lib=lib)
    except SpecError as e:
        print(f"spec 写错了：{e}")
        return 2
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    out = (a.out or (proj / "02_brief" if proj else spec_path.parent)).resolve()
    out.mkdir(parents=True, exist_ok=True)
    standard = a.out is None or out.name == "02_brief"           # a project's own 02_brief keeps the names ledger reads (L11)
    stem = "atoms-candidates" if standard else f"{spec_path.stem}.candidates"
    (out / f"{stem}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / f"{stem}.md").write_text(render_md(res, lib[1]), encoding="utf-8")
    print(f"候选 {len(res['candidates'])} 个，过兼容硬规则 {res['pass_rate']:.0%}；三张：" +
          "，".join(f"{t}={p['candidate']}" for t, p in res["picks"].items()) + f" → {out / (stem + '.md')}")
    for w in res["warnings"]:
        print(f"提醒：{w}")
    if a.pick:
        rp = out / ("atoms-recipe.yaml" if standard else f"{spec_path.stem}.recipe.yaml")
        try:
            saved = archive_before_pick(res, a.pick, rp) if standard else []
            write_recipe(res, a.pick, rp)
        except SpecError as e:
            print(e)
            return 2
        for p in saved:
            print("旧的 " + p.name.split(".")[0] + " 先存进了 " + str(p))
        print(f"已写配方 {rp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
