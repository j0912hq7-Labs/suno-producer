"""sp.py atoms draft <项目>：按选定的配方起草段落矩阵（2026-12-22）。

读 02_brief/atoms-recipe.yaml（sp.py compose --pick 写的）、compose-spec.yaml 和歌词的段落标签，把每个原子放进段落，
写成 02_brief/atoms-matrix.draft.yaml。它只是起点：放哪段是按规则排的，不懂这首的主轴。要你自己改的地方：
理由（reasons）、和声与旋律的设计句（design）、情绪句（mood）、回来的方式（returns_how），还有它替你补的唱法和音色。

排的时候守这几条（都是 compat.yaml 和 P7 盲听里已经有的规则，不是新的审美）：
- 曲风身份的鼓型从第一秒就在；主歌和副歌的唱法、律动至少差一项；
- 有主唱的段落最多一件伴奏占人声频带；一段一个低频主人；层数不过上限；
- 签名声音在前奏、副歌、尾奏回来；抬升类的放预副歌，开头结尾类的放开头结尾。
正式的 atoms-matrix.yaml 不动；加 --write 时，只有它还是模板或不存在才写进去。
"""
from __future__ import annotations

import argparse
import random
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atoms as A  # noqa: E402
import atoms_matrix as AM  # noqa: E402
import common  # noqa: E402
import compose  # noqa: E402

DRAFT_NAME = "atoms-matrix.draft.yaml"
SOUND = AM.LAYER_FULL + AM.LAYER_HALF
VOICE_BASE = ("V.timbre.", "V.part.", "V.fx.")                       # 整首都在的人声底子
VOICE_MANNER = ("V.flow.", "V.delivery.", "V.phonation.", "V.register.", "V.projection.", "V.breath.", "V.ornament.")
LIFT_SUBS = ("V.register.", "V.projection.", "V.delivery.", "V.breath.")   # 副歌换唱法时先从这几类里找
RISE_RE = re.compile(r"roll|riser|build|swell|crescendo|pullback|narrowing|climb|opening", re.I)
RAP_RE = re.compile(r"^V\.flow\.(rap|triplet|mumble|percussive|double-time|talk-rap|drill)|^F\.whole\.verse-hook-rap")
# 打击乐的点缀和一次性的声音哼不出来，不当签名
PERC_RE = re.compile(r"drum|cymbal|gong|djembe|cabasa|timpani|shaker|conga|bongo|tambourine|clap|triangle|woodblock|guiro|maraca|cowbell|"
                     r"castanet|taiko|tabla|darbuka|cajon|bodhran|rainstick|chime|guitar-feedback|noise|riser|impact|scratch", re.I)
# 视图标签里取不出英文流派词的，写在这里（进 Style 的 genre 那一格，草稿用；正式卡按这首换得更准）
GENRE_WORDS = {
    "ambient-newage": "ambient new age", "classical-film-score": "orchestral film score", "country": "modern country",
    "dance-pop-house": "dance-pop house", "dark-edm-cover-remix": "dark EDM", "electronic": "electronic", "folk-acoustic": "acoustic indie folk",
    "gospel-worship": "gospel worship", "hip-hop": "hip-hop", "jazz": "swing jazz", "k-pop": "K-pop dance track", "kids-jingle-ad": "upbeat jingle",
    "kpop-jpop": "K-pop", "kr-rap-jersey-club-dj-remix": "Korean rap Jersey club", "kr-rnb-trap-jersey-club": "Korean trap R&B with a Jersey club bounce",
    "latin-afrobeats": "Afrobeats reggaeton", "mandarin-deadpan-minimal-trap": "minimal trap", "mandopop-guofeng": "guofeng pop",
    "memphis-rap": "dark Memphis rap", "metal": "heavy metal", "norteno-banda": "norteño", "phonk": "drift phonk", "pop-mandopop": "contemporary pop",
    "pop-rap-edm-switch": "pop rap", "rai": "raï", "rnb-soul": "R&B soul", "tropicalia": "tropicália", "trot-edm-oneshot": "EDM trot",
    "trot-dj-multigenre-remix": "trot dance remix", "trap-classical-jersey-club-rap": "orchestral trap", "jazz-rnb-memphis-melodic-rap": "jazzy melodic rap",
    "dongbei-shaman-orchestral-trap": "orchestral trap with shaman drums",
}
CLUB_RE = re.compile(r"house|techno|trance|club|garage|amapiano|edm|rave|hardstyle|jersey|dubstep|drum-and-bass|electronic", re.I)
FORMS = {
    "pop": ["Intro", "Verse 1", "Pre-Chorus", "Chorus", "Verse 2", "Pre-Chorus", "Chorus", "Bridge", "Final Chorus", "Outro"],
    "rap": ["Intro", "Chorus", "Verse 1", "Chorus", "Verse 2", "Bridge", "Final Chorus", "Outro"],
    "club": ["Intro", "Verse 1", "Pre-Chorus", "Chorus", "Break", "Verse 2", "Pre-Chorus", "Final Chorus", "Outro"],
    "strophic": ["Intro", "Verse 1", "Verse 2", "Instrumental", "Verse 3", "Verse 4", "Outro"],
    "aaba": ["Intro", "Verse 1", "Verse 2", "Bridge", "Verse 3", "Outro"],
    "instrumental": ["Intro", "Verse 1", "Chorus", "Break", "Verse 2", "Final Chorus", "Outro"],
    "club-instrumental": ["Intro", "Verse 1", "Pre-Chorus", "Chorus", "Break", "Pre-Chorus", "Final Chorus", "Outro"],
}
ENERGY = {"intro": 3, "verse": 4, "pre": 5, "chorus": 7, "post": 7, "bridge": 3, "break": 3, "outro": 2, "other": 4}


class DraftError(ValueError):
    pass


def lyric_heads(text: str) -> list[str]:
    """歌词里的段落名，按出现顺序；说话人标签、演绎标签和 [End] 不算。"""
    import char_budget as CB  # noqa: PLC0415

    out = []
    for line in CB.COMMENT_RE.sub("", (text or "").replace("\r\n", "\n")).split("\n"):
        t = line.strip()
        if CB.TAG_RE.match(t) and not CB.SPEAKER_TAG_RE.match(t) and not CB.PERF_TAG_RE.match(t):
            h = CB._tag_parts(t)[0].strip()
            if AM.norm_name(h) not in ("", "end"):
                out.append(h)
    return out


def pick_form(ids: list[str], view_id: str | None, vocal: bool) -> str:
    club = bool(CLUB_RE.search(view_id or ""))
    if not vocal:
        return "club-instrumental" if club else "instrumental"
    if any(x.startswith("F.whole.") and "strophic" in x for x in ids):
        return "strophic"
    if any(x.startswith("F.whole.") and "aaba" in x for x in ids):
        return "aaba"
    if any(RAP_RE.search(x) for x in ids) and not club:
        return "rap"
    return "club" if club else "pop"


def signature_of(ids: list[str], anchors: list[str], atoms: dict) -> str | None:
    """签名声音：一件有音高、能哼出来的乐器或人声切片；锚点优先，占低频的、鼓、效果声不算。"""
    def score(x: str) -> tuple:
        cl = atoms[x].get("claims") or {}
        return (x in anchors, x.startswith(("T.inst.", "T.synth.")), cl.get("low_end") not in ("owner", "shares"),
                cl.get("register") != "low", int(atoms[x].get("tension") or 0))

    pool = [x for x in ids if x.startswith(("T.inst.", "T.synth.", "T.ensemble.", "T.proc.", "T.artic."))
            and (atoms[x].get("claims") or {}).get("low_end") != "owner" and not PERC_RE.search(x)]
    return max(pool, key=score) if pool else None


def _want(x: str, kinds: list[str], n_verse: int) -> str | None:
    """这个原子放哪类段落：global，或者 kind 的名字串（用 + 连）；None = 按声音来源另排。"""
    if x[0] in "HP" or x.startswith(("M.scale.", "M.harm.", "M.nct.", "M.interval.", "R.tempo.", "R.meter.", "R.micro.", "R.poly.",
                                     "F.whole.", "F.motif-layout.", "T.gear.", "E.contour.", "E.contrast.", "X.")):
        return "chorus+verse2" if x.startswith("X.answer.") else "global"
    if x[0] == "M":
        return "chorus" if x.startswith("M.hook.") else "global"
    if x[0] == "F":
        return {"F.open": "intro", "F.close": "outro", "F.build": "pre", "F.drop": "chorus", "F.break": "bridge",
                "F.transition": "pre"}.get(".".join(x.split(".")[:2])) or (
                    "bridge" if re.search(r"bridge|breakdown", x) else "verse2" if "verse2" in x else "chorus" if "chorus" in x else "global")
    if x[0] == "E":
        return "chorus" if x.startswith("E.release.") else "pre" if x.startswith("E.tension.") or RISE_RE.search(x) else "global"
    if x.startswith(VOICE_BASE):
        return "global"
    if x.startswith("V.stack.") or x == "V.role.chant-hook":
        return "chorus"
    if x.startswith("V.role."):
        return "chorus+verse2"
    if x.startswith(("R.accent.", "T.sfx.")) and RISE_RE.search(x):
        return "pre"
    return None


def _energies(kinds: list[str], ids: list[str]) -> list[int]:
    out, seen = [], {}
    soft_pre = any(re.search(r"gap-before|pullback|narrowing|kickless", x) for x in ids)   # 副歌前是留白，不是往上推
    last_chorus = max((n for n, k in enumerate(kinds) if k == "chorus"), default=None)
    for n, k in enumerate(kinds):
        seen[k] = seen.get(k, 0) + 1
        e = ENERGY[k]
        if k == "pre" and soft_pre:
            e = 3
        if k == "verse" and seen[k] == 2:
            e = 5
        if k == "chorus" and n == last_chorus and seen[k] > 1:
            e = 8
        out.append(e)
    return out


def _candidates(subs: tuple, view_id, view, atoms: dict, spec: dict, skip: set, rng: random.Random) -> list[str]:
    """这个流派里常见的、性别语言速度都合的原子：典型度前八条，打乱顺序（免得每首都拿同一条）。流派自己的不到三条时，
    按主流语境的典型度补（打七折），冷门流派才不会一条都没有。"""
    def score(a: dict) -> float:
        seen = a.get("seen_in") or {}
        own = max(float(seen.get(view_id) or 0), A.inherited_typical(a, view))
        return max(own, 0.7 * max([float(seen.get(c) or 0) for c in compose.MAINSTREAM] or [0]) if thin else own)

    no = set(spec.get("exclude_atoms") or [])
    pool0 = {x: a for x, a in atoms.items() if x.startswith(subs) and x not in skip and x not in no}
    thin = False
    thin = sum(score(a) >= 0.2 for a in pool0.values()) < 3
    typ = {x: score(a) for x, a in pool0.items()}
    langs = compose.song_langs(spec.get("language"))
    pool = [x for x in typ if compose.gender_ok(x, spec.get("vocal_gender")) and compose.tempo_ok(atoms[x], spec.get("tempo"))
            and (atoms[x].get("suno") or {}).get("control") in ("strong", "request") and compose.lang_ok(x, langs)]
    gender = spec.get("vocal_gender")
    if gender in ("male", "female"):
        other = re.compile(r"\b(female|wom[ae]n|girl|soprano|mezzo|alto)\b" if gender == "male"
                           else r"\b(male|m[ae]n|boy|tenor|baritone|bass voice)\b", re.I)
        pool = [x for x in pool if any(not other.search(t) for t in A._texts(atoms[x]))]
    top = sorted((x for x in pool if typ[x] >= 0.2), key=lambda x: (-typ[x], x))[:8]
    rng.shuffle(top)
    return top


def draft(recipe: dict, spec: dict, atoms: dict, compat: dict, view: dict | None, heads: list[str] | None = None,
          title: str = "") -> dict:
    """返回 {matrix, added, notes, checks, unplaced}。"""
    import compile_card as CC  # noqa: PLC0415 - salience and the kit test live there

    ids = [x for x in recipe.get("atoms") or [] if x in atoms]
    if not ids:
        raise DraftError("配方里没有认得的原子：先跑 sp.py compose <项目> --pick B")
    vocal = recipe.get("vocal") is not False
    view_id = recipe.get("view") or spec.get("view")
    anchors = [x for x in recipe.get("anchors") or [] if x in atoms]
    rng = random.Random(f"{title}|{recipe.get('seed')}|{recipe.get('candidate')}")
    form = "lyrics" if heads else pick_form(ids, view_id, vocal)
    names = list(heads or FORMS[form])
    if not heads and any(x.startswith("F.open.hook-first") for x in ids) and names[0] == "Intro":
        names = ["Chorus"] + names[1:]
    kinds = [AM.section_kind(n) for n in names]
    notes: list[str] = []
    energy = _energies(kinds, ids)
    where: dict[int, list[str]] = {n: [] for n in range(len(names))}
    glob: list[str] = []
    verses = [n for n, k in enumerate(kinds) if k == "verse"]
    choruses = [n for n, k in enumerate(kinds) if k == "chorus"]
    before_chorus = [n - 1 for n in choruses if n > 0 and kinds[n - 1] not in ("chorus", "intro")]

    def slots(tag: str) -> list[int]:
        if tag == "verse2":
            return verses[1:2] or verses[-1:]
        hit = [n for n, k in enumerate(kinds) if k == tag or (tag == "bridge" and k == "break")]
        if hit:
            return hit
        return {"pre": before_chorus[:], "bridge": before_chorus[-1:], "chorus": verses[-1:], "intro": [0],
                "outro": [len(names) - 1]}.get(tag) or []

    ident = [str(x) for need in (view or {}).get("identity") or [] if isinstance(need, dict)
             for x in ([need.get("id")] if need.get("id") else need.get("any_of") or [])]
    grooves = [x for x in ids if x.startswith(("R.kit.", "R.perc.", "R.bass.", "R.accent.")) and x not in AM.ABSENCE and not RISE_RE.search(x)]
    lead_groove = next((x for x in grooves if x in ident), None) or next((x for x in grooves if x.startswith("R.kit.")), None) \
        or (grooves[0] if grooves else None)
    sig = signature_of(ids, anchors, atoms) if any(x[0] == "T" for x in ids) else None
    todo: list[str] = []
    for x in ids:
        w = _want(x, kinds, len(verses))
        if x == lead_groove or w == "global":
            glob.append(x)
        elif w:
            for t in w.split("+"):
                for n in slots(t):
                    where[n].append(x)
        else:
            todo.append(x)

    # 声音来源：签名在前奏、副歌、桥段、尾奏；占低频的有人唱就在；其余一件从主歌起、一件副歌才来、一件第二段主歌来
    src = sorted((x for x in todo if x.startswith(SOUND) and x[0] == "T" and x != sig),
                 key=lambda x: (-CC.salience(x, atoms[x]), x))
    if sig:
        for n, k in enumerate(kinds):
            if k in ("intro", "chorus", "bridge", "outro", "break"):
                where[n].append(sig)
    late = 0
    for x in src:
        low = (atoms[x].get("claims") or {}).get("low_end") in ("owner", "shares")
        if low:
            spots = [n for n, k in enumerate(kinds) if k in ("verse", "pre", "chorus", "post")]
        elif late == 0:
            spots = [n for n, k in enumerate(kinds) if k in ("verse", "pre", "chorus")]
        elif late == 1:
            spots = choruses or verses[-1:]
        else:
            spots = verses[1:2] + choruses[-1:]
        late += not low
        for n in spots:
            where[n].append(x)
    # 律动：主鼓型全曲；说“不用鼓组”的只放前奏和桥段；别的副歌再加
    for x in (y for y in todo if y[0] == "R"):
        if x in AM.ABSENCE:
            if lead_groove and lead_groove.startswith("R.kit."):
                for n in slots("bridge")[:1]:
                    where[n].append(x)
            else:
                glob.append(x)
        else:
            for n in choruses or verses[-1:]:
                where[n].append(x)
    # 唱法：第一种给主歌，第二种给副歌，再多的给副歌和桥段
    manner = [x for x in todo if x.startswith(VOICE_MANNER)]
    manner.sort(key=lambda x: (0 if x.startswith(("V.flow.", "V.phonation.")) else 1))
    for n, x in enumerate(manner):
        for s in (verses if n == 0 else choruses if n == 1 else slots("bridge") or choruses):
            where[s].append(x)
    for x in todo:
        if x[0] == "V" and not x.startswith(VOICE_MANNER):
            glob.append(x)

    added: dict[str, str] = {}
    cmap = compose.conflict_map(atoms)

    def fits(c: str) -> bool:
        return not any(c in cmap.get(x, set()) or compose.no_kit_clash(c, x, compat) for x in ids + list(added))

    if not lead_groove and not any(x in AM.ABSENCE for x in ids):
        c = next((x for x in ident if x in atoms and x.startswith(("R.kit.", "R.perc.", "R.accent.", "R.bass.")) and fits(x)
                  and compose.tempo_ok(atoms[x], spec.get("tempo"))), None)
        if c:
            glob.append(c)
            lead_groove = c
            added[c] = "草稿补的：配方里没有鼓型，用曲风身份里的那条，开头五秒才听得出是什么曲风"

    def build() -> dict:
        return {"tempo": spec.get("tempo"), "global": list(dict.fromkeys(glob)),
                "sections": [{"name": nm, "atoms": list(dict.fromkeys(where[n])), "energy": energy[n]} for n, nm in enumerate(names)]}

    def checks() -> list[dict]:
        m, err, _ = AM.normalize(build(), recipe, atoms)
        if err:
            raise DraftError("；".join(err))
        return AM.section_checks(m, atoms, compat, vocal)

    if vocal and choruses and verses:
        vset, cset = ({x for x in where[n] if x[0] == "V"} for n in (verses[0], choruses[0]))
        if vset == cset or not cset:
            c = next((x for x in _candidates(LIFT_SUBS, view_id, view, atoms, spec, set(ids), rng) if fits(x)), None)
            if c:
                added[c] = "草稿补的：主歌和副歌的唱法一样，副歌换一种（P7 盲听里不换的卡输在这一题）；不合主轴就换掉"
                for n in choruses:
                    where[n].append(c)
    if vocal and not any(x.startswith(("V.timbre.",)) for x in ids):
        c = next((x for x in _candidates(("V.timbre.",), view_id, view, atoms, spec, set(ids), rng) if fits(x)), None)
        if c:
            glob.append(c)
            added[c] = "草稿补的：配方里没有音色，人声句写不出是谁在唱；按这首的人物换"
    if vocal and spec.get("vocal_gender") in ("male", "female") and not any(x.startswith("V.part.") for x in ids):
        c = next((x for x in _candidates(("V.part.",), view_id, view, atoms, spec, set(ids), rng) if fits(x)), None)
        if c:
            glob.append(c)
            added[c] = "草稿补的：配方里没有声部；按这首的人物和音域换"

    # 按检查结果往外退：一次退一件，退听感最轻的；鼓型、签名和低频主人留到最后
    for _ in range(60):
        rows = [r for r in checks() if r["code"] in ("C01", "C02", "C06", "C07", "C08", "C10", "C11")]
        if not rows:
            break
        moved = False
        for r in rows:
            sec = where[r["index"] - 1] if r["index"] - 1 in where else where.get(r["index"])
            named = [x for x in sec if x in r["message"]] or [x for x in sec if x[0] in "TR"]
            named.sort(key=lambda x: (x == sig, CC.salience(x, atoms[x])))
            if named:
                sec.remove(named[0])
                moved = True
                break
            g = [x for x in glob if x in r["message"] and x != lead_groove]
            if g:
                glob.remove(g[-1])
                notes.append(f"{g[-1]} 和别的全曲原子合不来（{r['code']}），没放：{r['message']}")
                moved = True
                break
        if not moved:
            break
    # 被退光的，找一段放得下的（先间奏、桥段、前奏，再副歌）
    unplaced = []
    for x in ids:
        if x in glob or any(x in v for v in where.values()):
            continue
        base = len(checks())
        for n in sorted(where, key=lambda k: ({"break": 0, "bridge": 1, "intro": 2, "outro": 3, "verse": 5}.get(kinds[k], 4), k)):
            where[n].append(x)
            if len(checks()) <= base:
                break
            where[n].remove(x)
        else:
            unplaced.append(x)
    m = build()
    m["returns"] = sig
    return {"matrix": m, "added": added, "notes": notes, "checks": checks(), "unplaced": unplaced, "form": form, "signature": sig,
            "lead_groove": lead_groove}


def _genre_words(view: dict | None, view_id: str | None) -> str:
    if view_id in GENRE_WORDS:
        return GENRE_WORDS[view_id]
    lab = str((view or {}).get("label") or "")
    m = re.search(r"[（(]\s*([A-Za-z][A-Za-z0-9 &'/+-]*)", lab)
    return (m.group(1).strip() if m else str(view_id or "").replace("-", " ")).strip()


def render(d: dict, recipe: dict, spec: dict, atoms: dict, view: dict | None) -> str:
    m, L = d["matrix"], []
    nm = lambda x: str(atoms[x].get("name") or x)   # noqa: E731
    all_ids = list(dict.fromkeys(m["global"] + [x for s in m["sections"] for x in s["atoms"]]))
    q = lambda s: yaml.safe_dump(s, allow_unicode=True, width=10 ** 6, default_flow_style=True).strip().removesuffix("...").strip()  # noqa: E731
    L += ["# 段落矩阵草稿（sp.py atoms draft 写的，2026-12-22 起有这个命令）。放哪段是按规则排的，不懂这首的主轴：改完再存成 atoms-matrix.yaml。",
          "# 必须自己写：reasons、design 两句、mood、returns_how；字段说明见 templates/atoms-matrix.yaml。",
          f"tempo: {q(spec.get('tempo'))}", "key: null", "mode: null", "key_in_style: false", "meter: 4/4",
          f"language: {q(recipe.get('language') or spec.get('language'))}", "language_in_style: true", "title: null",
          f"genre: {q(_genre_words(view, recipe.get('view')))}   # 换成更准的两三个词", "target_length: null", "model: v6.1", "max_mode: on",
          "weirdness: 50", "style_influence: 50", "midi: false", "", "design:"]
    for k in "HM":
        L.append(f'  {k}: ""   # 用到的：' + ("、".join(nm(x) for x in all_ids if x[0] == k) or "没有，写一句设计"))
    L += ["", "reasons:   # 每条写它打中主轴的哪个靶子；空着的 check-input 会列出来"]
    L += [f"  {x}: {q(d['added'].get(x, ''))}   # {nm(x)}" for x in all_ids]
    L += ["", f"returns: {m['returns'] or 'null'}" + (f"   # {nm(m['returns'])}" if m["returns"] else ""), 'returns_how: ""', "phrases: {}", "mood: null",
          "style: null", "exclude: null", "lyrics: null", "", f"global: [{', '.join(m['global'])}]", "", "sections:"]
    for s in m["sections"]:
        L += [f"  - name: {q(s['name'])}", f"    atoms: [{', '.join(s['atoms'])}]", f"    energy: {s['energy']}"]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    common.utf8_stdio()
    p = argparse.ArgumentParser(prog="sp.py atoms draft", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("project")
    p.add_argument("--write", action="store_true", help="正式的 atoms-matrix.yaml 还是模板（或不存在）时，直接写进去")
    p.add_argument("--root", type=Path, default=A.DEFAULT_ROOT)
    p.add_argument("--views", type=Path, default=A.VIEWS_DIR)
    a = p.parse_args(argv)
    proj = Path(a.project) if Path(a.project).is_dir() else common.PROJECTS_DIR / a.project
    brief = proj / "02_brief"
    recipe, err = AM.load_recipe(proj)
    if not recipe:
        print("；".join(err) or f"{brief} 里没有 atoms-recipe.yaml：先跑 sp.py compose <项目> --pick B")
        return 2
    sp = brief / "compose-spec.yaml"
    try:
        spec = compose.load_spec(sp) if sp.exists() else {}
        atoms = A.load_library(a.root.resolve())[1]
        view = A.load_views(a.views.resolve()).get(recipe.get("view")) if recipe.get("view") else None
        compat = yaml.safe_load((a.root.resolve() / "compat.yaml").read_text(encoding="utf-8-sig")) or {}
        ly = brief / "lyrics.md"
        heads = lyric_heads(ly.read_text(encoding="utf-8-sig")) if ly.exists() else []
        d = draft(recipe, spec, atoms, compat, view, heads, proj.name)
    except (DraftError, compose.SpecError) as e:
        print(str(e))
        return 2
    text = render(d, recipe, spec, atoms, view)
    target = brief / DRAFT_NAME
    if a.write:
        raw, mp, _ = AM.load_matrix(proj)
        if raw is None or raw.get("template") is True:
            target = mp or brief / AM.MATRIX_NAME
        else:
            print(f"{AM.MATRIX_NAME} 已经写过了，不覆盖；草稿写到 {DRAFT_NAME}")
    target.write_text(text, encoding="utf-8", newline="\n")
    print(f"草稿：{target}")
    print(f"段落来自{'歌词的标签' if d['form'] == 'lyrics' else '默认骨架 ' + d['form']}；签名声音 {d['signature'] or '没有合适的'}；全曲律动 {d['lead_groove'] or '没有'}")
    for s in d["matrix"]["sections"]:
        print(f"  {s['name']:<14} 能量 {s['energy']}  {' '.join(s['atoms'])}")
    print("  全曲           " + " ".join(d["matrix"]["global"]))
    for x, why in d["added"].items():
        print(f"补了 {x}（{atoms[x].get('name')}）：{why}")
    if not d["signature"]:
        cand = _candidates(("T.inst.", "T.synth."), recipe.get("view"), view, atoms, spec, set(recipe["atoms"]), random.Random(proj.name))
        cand = [x for x in cand if not PERC_RE.search(x) and (atoms[x].get("claims") or {}).get("low_end") not in ("owner", "shares")][:3]
        print("没有能当签名的声音（要有音高、哼得出来）。这个流派里可以加：" + ("、".join(f"{x}（{atoms[x].get('name')}）" for x in cand) or "用 sp.py atoms query --dim T 找"))
    for n in d["notes"]:
        print("提醒：" + n)
    if d["unplaced"]:
        print("没有一段放得下：" + "、".join(d["unplaced"]) + "（占人声频带、层数或网格冲突；自己取舍）")
    for r in d["checks"]:
        print(f"[{r['level']}] {r['code']} {r['message']}")
    print("下一步：写 reasons、design、mood，改完存成 atoms-matrix.yaml，再 sp.py compile")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
