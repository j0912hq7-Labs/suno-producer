"""Song ledger for the divergence layer (creativity upgrade, plan C9): what earlier songs used, so a new plan can
deliberately differ. Standard library; `fingerprint` also uses numpy through the existing analyze_audio / sac_compat.

    sp.py ledger backfill [--docx-dir DIR ...] [--series NAME] [--dry-run]
    sp.py ledger add <project> [--series NAME] [--variant-of ID]
    sp.py ledger show [--last N] [--overused] [--json]
    sp.py ledger compare <suno-input.md> [--last N] [--series NAME] [--json]
    sp.py ledger fingerprint (<project> | --all | --id ID --wav FILE) [--force]
    sp.py ledger label <id> key=value ...           # Claude's manual labels: core_image, pov, hook_carrier, ...

Data lives in the workspace, never in the skill:
- <workspace>/projects/_ledger.jsonl   one JSON object per song version
- <workspace>/projects/_variants.json  optional {"child id": "parent id"}: language versions, covers, copies
Records are grouped by variant_of; songs in the same group never count as "similar" to each other.
A record whose source (project folder or Word file) is gone is shown as deleted and skipped, never reported as an error.
The master switch only governs automatic use in the writing workflow (SKILL.md); these commands can always be run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from common import PROJECTS_DIR, now_iso  # noqa: E402

LEDGER_NAME = "_ledger.jsonl"
VARIANTS_NAME = "_variants.json"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
LANGS = {"한국어 원문": "ko", "중국어판": "zh", "일본어판": "ja", "영어판": "en", "베트남어판": "vi"}
SECTION_HDR = re.compile(r"^(?P<title>\S.*?)\s·\s(?P<lang>한국어 원문|중국어판|일본어판|영어판|베트남어판)$")

GENRES = {
    "trap": r"\btrap\b", "drill": r"\bdrill\b", "boom bap": r"boom[- ]?bap", "rap": r"\brap\b|hip[- ]?hop",
    "r&b": r"\br&b\b|\brnb\b", "soul": r"\bsoul\b", "jazz": r"\bjazz", "funk": r"\bfunk", "folk": r"\bfolk\b",
    "ballad": r"\bballad", "pop": r"\bpop\b", "mandopop": r"mandopop", "k-pop": r"\bk-?pop\b", "trot": r"\btrot\b|트로트",
    "edm": r"\bedm\b", "house": r"\bhouse\b", "techno": r"\btechno\b", "trance": r"\btrance\b", "dubstep": r"dubstep",
    "jersey club": r"jersey club", "rock": r"\brock\b", "metal": r"\bmetal\b", "punk": r"\bpunk\b",
    "orchestral": r"orchestral|orchestra|symphonic|classical|baroque", "cinematic": r"cinematic", "lo-fi": r"\blo-?fi\b",
    "reggaeton": r"reggaeton", "afrobeats": r"afrobeat", "bossa nova": r"bossa", "country": r"\bcountry\b",
    "gospel": r"gospel", "memphis": r"memphis", "phonk": r"phonk", "ambient": r"\bambient\b", "emo": r"\bemo\b",
    "ritual chant": r"shaman|chant", "guofeng": r"guofeng|gufeng|chinese traditional", "city pop": r"city pop",
}
INSTRUMENTS = {
    "808": r"\b808", "piano": r"\bpiano", "rhodes": r"rhodes|electric piano", "organ": r"\borgan\b",
    "harpsichord": r"harpsichord", "strings": r"\bstrings?\b|string section|string pads?", "violin": r"violin",
    "cello": r"\bcello", "erhu": r"\berhu", "suona": r"suona", "guzheng": r"guzheng", "pipa": r"\bpipa\b", "dizi": r"\bdizi\b",
    "acoustic guitar": r"acoustic guitar|fingerpicked guitar|nylon[- ]string guitar|strummed (acoustic )?guitar",
    "electric guitar": r"electric guitar|distorted guitars?|guitar riffs?",
    "bass": r"(?<!808 )(?<!upright )(?<!double )(?<!synth )\bbass\b(?! drum)",  # 808 / upright / synth bass are their own entries
    "upright bass": r"upright bass|double bass", "synth": r"\bsynth", "supersaw": r"supersaw", "pad": r"\bpads?\b",
    "brass": r"\bbrass\b|\bhorns?\b|trumpet|trombone", "choir": r"choir|choral", "flute": r"\bflute",
    "saxophone": r"\bsax", "drums": r"\bdrums?\b|drum kit|brushed percussion", "hi-hat": r"hi-?hats?", "snare": r"\bsnare",
    "claps": r"\bclaps?\b|handclaps?", "finger snaps": r"finger[- ]snaps?", "vocal chops": r"vocal (?:chops?|stabs?)",
    "timpani": r"timpani", "bells": r"\bbells?\b|chimes", "kalimba": r"kalimba", "accordion": r"accordion",
    "harmonica": r"harmonica", "banjo": r"banjo", "mandolin": r"mandolin", "ukulele": r"ukulele", "marimba": r"marimba",
    "tabla": r"\btabla", "sitar": r"\bsitar", "koto": r"\bkoto\b", "shakuhachi": r"shakuhachi",
    "gayageum": r"gayageum|kayagum", "haegeum": r"haegeum", "janggu": r"janggu", "percussion": r"percussion",
    "throat singing": r"throat[- ]sing|overtone", "harp": r"\bharp\b",
}
CUE_CLASSES = {
    "subtract": r"drums? out|no drums|drumless|stripped|piano only|sparse|minimal|\bbare\b|exposed|breakdown|\bonly\b|drops? out|a cappella",
    "biggest": r"biggest|fullest|largest|\bhuge\b|full band|everything|all in|massive",
    "rising": r"rising|\bbuilds?\b|riser|\blift(?:ed)?\b|swell",
    "quiet": r"quiet|\bsoft\b|hushed|\bclose\b|intimate|whisper",
    "open": r"\bopen\b|\bwide\b|anthemic",
    "stop": r"beat stops|\bstops?\b|silence|\bpause",
    "half-time": r"half-?time", "double-time": r"double-?time", "fade": r"\bfade",
}
SECTION_MAP = [
    (r"^(final|last)\s+(chorus|hook)$", "chorus"), (r"^hook$", "chorus"), (r"^pre[- ]?chorus$|^pre[- ]?hook$", "pre-chorus"),
    (r"^post[- ]?chorus$", "post-chorus"), (r"^(instrumental\s+)?break$", "break"), (r"^build(?:[- ]?up)?$", "build"),
    (r"solo$", "solo"), (r"^spoken(\s+word)?$", "spoken"),
]
CORE_AXES = ("tempo", "mode", "meter", "genre", "instruments")
# Performance tags that mark who sings or how, not a section: [Male], [Female], [Both], [Spoken] ...
PERFORMANCE_TAGS = {"male", "female", "both", "duet", "man", "woman", "harmony", "harmonies", "whisper", "whispered",
                    "whispering", "spoken", "ad-lib", "ad-libs", "adlib", "adlibs", "scream", "screaming", "falsetto",
                    "humming", "hum", "sung", "belt", "belted"}


# ------------------------------------------------------------------ helpers
def _h(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]


def _paths(projects: Path | None) -> tuple[Path, Path, Path]:
    # SUNO_ROOT is read at call time, not import time: a self-test that points it at a temp folder must not touch the
    # real ledger (2026-11-17 r3 review 1.1)
    env_root = os.environ.get("SUNO_ROOT")
    p = Path(projects) if projects else (Path(env_root) / "projects" if env_root else PROJECTS_DIR)
    return p, p / LEDGER_NAME, p / VARIANTS_NAME


def _note_switch(project=None) -> None:
    try:
        from creative_switches import master_on  # noqa: PLC0415

        if not master_on(project):  # stderr, so --json output stays valid JSON
            print("（发散层总开关是 off：账本可以手动维护，写卡流程不会自动用它）", file=sys.stderr)
    except Exception:  # noqa: BLE001  - the ledger must work even without the switches file
        pass


def norm_section(name: str) -> str:
    n = re.sub(r"\s*\d+\s*$", "", name.strip().lower())
    n = re.sub(r"\s+", " ", n)
    for pat, rep in SECTION_MAP:
        if re.search(pat, n):
            return rep
    return n


def _note(s: str) -> str:
    """'E-flat' / 'Eb' / 'E♭' -> 'E♭'; 'F-sharp' / 'F#' / 'F♯' -> 'F#'."""
    s = s[0].upper() + s[1:]
    s = s.replace("-flat", "♭").replace("-sharp", "#").replace("♯", "#")
    return s[0] + "♭" if s[1:] == "b" else s


def cue_classes(cues: list[str]) -> list[str]:
    text = ", ".join(cues).lower()
    return sorted(k for k, pat in CUE_CLASSES.items() if re.search(pat, text))


def _lang(text: str) -> str | None:
    han = len(re.findall(r"[一-鿿]", text))
    hangul = len(re.findall(r"[가-힣]", text))
    kana = len(re.findall(r"[぀-ヿ]", text))
    latin = len(re.findall(r"[A-Za-z]{2,}", text))
    best = max((han, "zh"), (hangul, "ko"), (kana, "ja"), (latin, "en"))
    return best[1] if best[0] else None


def _lyric_lines(lyrics: str) -> list[str]:
    return [l.strip() for l in lyrics.splitlines() if l.strip() and not re.match(r"^\[.*\]$", l.strip())]


def jaccard(a, b) -> float:
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def edit_distance(a: list, b: list) -> float:
    if not a and not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1] / max(len(a), len(b))


# ------------------------------------------------------------------ features
def features(text: str) -> dict:
    """Everything a script can read reliably from a Suno input card (the suno-input.md format)."""
    from char_budget import _bpms, _tag_parts, parse_sections, parse_settings  # noqa: PLC0415

    sec = parse_sections(text)
    style = " ".join(sec.get("style", "").split())
    lyrics = sec.get("lyrics", "")
    settings = parse_settings(sec.get("settings", ""))
    low = style.lower()
    words = re.findall(r"[a-z0-9'&-]+", low)
    grams = sorted({_h(" ".join(words[i:i + 3])) for i in range(len(words) - 2)})
    # capital note letter only: "a minor-key piano" is not A minor
    keys = sorted({f"{_note(m.group(1))} {m.group(2).lower()}"
                   for m in re.finditer(r"\b([A-G](?:#|♯|b|♭|-flat|-sharp)?)\s+([Mm]ajor|[Mm]inor)\b", style)})
    modes = {k.split()[-1] for k in keys} | {m.lower() for m in re.findall(r"\b(dorian|phrygian|lydian|mixolydian|aeolian)\b", low)}
    mode = None if not modes else ("mixed" if {"major", "minor"} <= modes else sorted(modes)[0])
    meter = next((m.group(1) for m in re.finditer(r"\b(2/4|3/4|4/4|5/4|6/8|7/8|9/8|12/8)\b", style)), None)
    if meter is None and re.search(r"\bwaltz\b", low):
        meter = "3/4"
    skeleton, cues = [], []
    for line in lyrics.splitlines():
        t = line.strip()
        if re.match(r"^\[.*\]$", t):
            name, cue = _tag_parts(t)
            n = norm_section(name)
            if n in ("end", "") or n in PERFORMANCE_TAGS:
                continue
            skeleton.append(n)
            cl = cue_classes(cue)
            if cl:
                cues.append([n, cl])
    lines = _lyric_lines(lyrics)
    body = "\n".join(lines)
    lang = _lang(body) or _lang(style)
    if lang in ("zh", "ko", "ja"):
        chars = [re.sub(r"[^一-鿿가-힣぀-ヿ]", "", l) for l in lines]
        bigrams = sorted({_h(c[i:i + 2]) for c in chars for i in range(len(c) - 1)})
        line_end = [c[-2:] for c in chars if c]
    else:
        toks = [re.findall(r"[a-z']+", l.lower()) for l in lines]
        bigrams = sorted({_h(" ".join(t[i:i + 2])) for t in toks for i in range(len(t) - 1)})
        line_end = [t[-1] for t in toks if t]
    hook = None
    tag_lines = lyrics.splitlines()
    for i, line in enumerate(tag_lines):
        t = line.strip()
        if re.match(r"^\[.*\]$", t) and norm_section(_tag_parts(t)[0]) == "chorus":
            nxt = next((x.strip() for x in tag_lines[i + 1:] if x.strip() and not x.strip().startswith("[")), None)
            hook = nxt
            break
    return {
        "title": " ".join(sec.get("title", "").split()) or None,
        "empty": not style,
        "style": style,
        "style_3g": grams,
        "bpm": _bpms(style),
        "keys": keys,
        "mode": mode,
        "meter": meter,
        "genres": sorted(k for k, pat in GENRES.items() if re.search(pat, low)),
        "instruments": sorted(k for k, pat in INSTRUMENTS.items() if re.search(pat, low)),
        "vocal": re.split(r"(?<=[.;])\s", style)[0][:200] if style else "",
        "exclude": [x.strip() for x in re.split(r"[,，;；\n]", sec.get("exclude", "")) if x.strip()],
        "settings": {k: settings[k] for k in ("model", "weirdness", "style influence", "variety", "max mode", "vocal gender") if k in settings},
        "skeleton": skeleton,
        "cues": cues,
        "lang": lang,
        "lyric_bigrams": bigrams,
        "line_end": line_end,
        "hook": hook,
    }


# ------------------------------------------------------------------ storage
def load(projects: Path | None = None) -> list[dict]:
    _, path, _ = _paths(projects)
    if not path.exists():
        return []
    recs = []
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):  # utf-8-sig: a BOM from Notepad must not cost the first record
        if line.strip():
            try:
                recs.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"（账本第 {n} 行不是合法 JSON，跳过）")
    for r in recs:  # a song you deleted is shown as deleted and skipped, never reported as an error
        src = r.get("source_path")
        r["deleted"] = bool(src) and not Path(src).exists()
    return recs


def save(recs: list[dict], projects: Path | None = None) -> Path:
    base, path, _ = _paths(projects)
    base.mkdir(parents=True, exist_ok=True)
    keep = sorted(recs, key=lambda r: (r.get("date") or "", r["id"]))
    text = "".join(json.dumps({k: v for k, v in r.items() if k != "deleted"}, ensure_ascii=False, sort_keys=True) + "\n" for r in keep)
    fd, tmp = tempfile.mkstemp(dir=base, prefix=".ledger-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


def upsert(recs: list[dict], rec: dict) -> str:
    for i, r in enumerate(recs):
        if r["id"] == rec["id"]:
            for k in ("labels", "audio", "series", "variant_of"):  # never lose manual labels or a fingerprint
                if r.get(k) and not rec.get(k):
                    rec[k] = r[k]
            recs[i] = rec
            return "更新"
    recs.append(rec)
    return "新增"


def variants(projects: Path | None = None) -> dict:
    _, _, path = _paths(projects)
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def group_of(rid: str, by_id: dict) -> str:
    seen = set()
    while rid in by_id and by_id[rid].get("variant_of") and rid not in seen:
        seen.add(rid)
        rid = by_id[rid]["variant_of"]
    return rid


# ------------------------------------------------------------------ sources
def _card_of(proj: Path) -> Path:
    """The song's card: suno-input.md, or suno-input-A.md when the atom layer is on and the recipe is A-tier (P6 review M2:
    an A take was recorded with the B card's Style)."""
    d = proj / "03_suno_inputs"
    try:
        from creative_switches import enabled  # noqa: PLC0415

        if enabled("atoms", proj) and recipe_of(proj).get("atoms_tier") == "A" and (d / "suno-input-A.md").is_file():
            return d / "suno-input-A.md"
    except Exception:  # noqa: BLE001 - a switch or recipe problem never breaks the ledger
        pass
    return d / "suno-input.md"


def project_record(proj: Path, var: dict) -> dict | None:
    card = _card_of(proj)
    if not card.exists():
        return None
    pj = {}
    if (proj / "project.json").exists():
        try:
            pj = json.loads((proj / "project.json").read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            pj = {}
    f = features(card.read_text(encoding="utf-8-sig", errors="replace"))
    created = str(pj.get("created") or datetime.fromtimestamp(card.stat().st_mtime).isoformat())[:10]
    rec = {"id": proj.name, "source": "project", "source_path": str(proj), "project": proj.name, "date": created,
           "template": pj.get("genre_template"), "series": pj.get("series"),
           "variant_of": var.get(proj.name) or pj.get("variant_of"), "confirmed_bpm": pj.get("bpm"),
           "added": now_iso(), "labels": {}, "audio": {}, **f}
    rec["title"] = rec["title"] or pj.get("name") or proj.name
    rec["design"] = design_of(proj)
    rec["audit"] = audit_of(proj)
    rec.update(recipe_of(proj))   # atoms / matrix / change_pattern only when a recipe exists (P3)
    return rec


def recipe_of(proj: Path) -> dict:
    """Atomic upgrade P3 (2026-11-21): the chosen atom recipe, if `sp.py compose --pick` wrote one. Old projects have none."""
    p = proj / "02_brief" / "atoms-recipe.yaml"
    if not p.exists():
        return {}
    try:
        import yaml  # noqa: PLC0415
        r = yaml.safe_load(p.read_text(encoding="utf-8-sig")) or {}
    except Exception:  # noqa: BLE001 - a broken recipe never blocks the ledger
        return {}
    if not isinstance(r, dict) or not isinstance(r.get("atoms"), list):
        return {}                                  # a list at the top, or atoms written as text: not a recipe
    out = {"atoms": [str(x) for x in r["atoms"] if isinstance(x, str)]}
    for k in ("matrix", "change_pattern"):
        if r.get(k) is not None:
            out[k] = json.loads(json.dumps(r[k], ensure_ascii=False, default=str))   # dates and the like become text
    # P4: the tier and novelty of the chosen card (AF13 looks for two A-tier fallbacks in a row)
    if isinstance(r.get("tier"), str) and r["tier"] in ("A", "B", "C"):
        out["atoms_tier"] = r["tier"]
    nov = (r.get("scores") or {}).get("novelty") if isinstance(r.get("scores"), dict) else None
    if isinstance(nov, (int, float)) and not isinstance(nov, bool):
        out["atoms_novelty"] = float(nov)
    return out if out["atoms"] else {}


# 2026-11-17 upgrade: the brief design area and the audit result travel with the ledger record (U12, ledger_writeback)
_DESIGN_FIELDS = {"主歌音步": "verse_meter", "副歌音步": "chorus_meter", "桥段打破": "bridge_break", "控制通道": "channel",
                  "模型路由": "model_route", "承担动机的乐器（= 签名声音）": "signature", "题眼行": "title_line"}


def design_of(proj: Path) -> dict:
    f = proj / "02_brief" / "brief-creative.md"
    if not f.exists():
        return {}
    txt = f.read_text(encoding="utf-8-sig", errors="replace")
    out = {}
    for label, key in _DESIGN_FIELDS.items():
        m = re.search(rf"^-\s*{re.escape(label)}\s*[:：](.*)$", txt, re.M)
        val = re.sub(r"<!--.*?-->", "", m.group(1)).strip() if m else ""
        if val:
            out[key] = val
    return out


def audit_of(proj: Path) -> dict:
    """The newest audit.json in the project (sp.py audit), reduced to what later songs are compared on."""
    files = sorted(proj.rglob("audit.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {}
    try:
        a = json.loads(files[0].read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    out = {"file": files[0].relative_to(proj).as_posix(),
           "energy_shape": (a.get("energy") or {}).get("shape"),
           "flags": a.get("flags"), "flag_count": a.get("flag_count"), "strong_flags": a.get("strong_flags"),
           "compliance_rate": (a.get("compliance") or {}).get("rate"),
           "repetition_ratio": (a.get("repetition") or {}).get("repetition_ratio"),
           "harmony_changes_per_bar": (a.get("harmony") or {}).get("changes_per_bar"),
           "key_global": (a.get("key") or {}).get("global")}
    return {k: v for k, v in out.items() if v is not None}


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def docx_paragraphs(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return [t for t in ("".join(x.text or "" for x in p.iter(W + "t")).strip() for p in root.iter(W + "p")) if t]


def docx_sections(paragraphs: list[str]) -> list[dict]:
    """Split a 다국어 최종본 into its language sections. Only a whole paragraph '<title> · 중국어판' starts a section;
    paragraph 2 ('한국어 원문 1편 · 중국어판·영어판…') also contains those words and must not split anything."""
    heads = [(i, m) for i, p in enumerate(paragraphs) if (m := SECTION_HDR.match(p))]
    out = []
    for n, (i, m) in enumerate(heads):
        end = heads[n + 1][0] if n + 1 < len(heads) else len(paragraphs)
        body = paragraphs[i + 1:end]

        def after(label):
            return body[body.index(label) + 1] if label in body and body.index(label) + 1 < len(body) else ""

        lyr_s = body.index("가사") + 1 if "가사" in body else len(body)
        lyr_e = body.index("기타 설정") if "기타 설정" in body else len(body)
        other = body[lyr_e + 1:] if lyr_e < len(body) else []
        out.append({"song": m.group("title"), "lang": LANGS[m.group("lang")], "title": after("제목"), "style": after("스타일"),
                    "exclude": next((body[j + 1] for j, t in enumerate(body) if t.startswith("제외") and j + 1 < len(body)), ""),
                    "lyrics": "\n".join(body[lyr_s:lyr_e]), "other": other, "paragraphs": len(body)})
    return out


def docx_records(path: Path, series: str | None) -> list[dict]:
    recs = []
    secs = docx_sections(docx_paragraphs(path))
    root_id = None
    for s in secs:
        card = f"## Title\n{s['title']}\n\n## Style\n{s['style']}\n\n## Exclude\n{s['exclude']}\n\n## Lyrics\n{s['lyrics']}\n"
        f = features(card)
        bpm_note = next((o for o in s["other"] if o.upper().startswith("BPM")), "")
        if not f["bpm"]:
            f["bpm"] = sorted({int(x) for x in re.findall(r"(\d{2,3})\s*BPM", bpm_note)})
        rid = f"docx:{s['song']}:{s['lang']}"
        if s["lang"] == "ko":
            root_id = rid
        recs.append({"id": rid, "source": "docx", "source_path": str(path), "docx_file": path.name,
                     "date": datetime.fromtimestamp(path.stat().st_mtime).date().isoformat(), "series": series,
                     "variant_of": None if s["lang"] == "ko" else root_id, "bpm_note": bpm_note or None,
                     "added": now_iso(), "labels": {}, "audio": {}, **f, "lang": s["lang"], "title": s["title"] or s["song"]})
    return recs


# ------------------------------------------------------------------ compare
def representatives(recs: list[dict]) -> dict[str, dict]:
    """One record per song: {group id: record}. The group's own root when it has a Style, otherwise its earliest
    non-empty version (a root can be an empty card, e.g. a song first assembled from segments)."""
    by_id = {r["id"]: r for r in recs}
    groups: dict[str, dict] = {}
    for r in sorted(recs, key=lambda r: (r.get("date") or "", r["id"])):
        if r.get("deleted") or r.get("empty"):
            continue
        g = group_of(r["id"], by_id)
        if g not in groups or r["id"] == g:
            groups[g] = r
    return groups


def compare_records(card: dict, recs: list[dict], last: int = 8, series: str | None = None, group: str | None = None) -> list[dict]:
    reps = representatives(recs)  # one entry per song; language versions, covers and copies are the same song
    roots = [r for g, r in reps.items() if g != group]
    roots.sort(key=lambda r: r.get("date") or "", reverse=True)
    chosen = roots[:last] + [r for r in roots[last:] if series and r.get("series") == series]
    out = []
    for r in chosen:
        axes, known = {}, []

        def axis(name, a_ok, same, value=None):
            if a_ok:
                known.append(name)
                axes[name] = {"same": bool(same), "value": value}

        ta, tb = card.get("bpm") or [], r.get("bpm") or []
        axis("tempo", ta and tb, any(abs(a - b) <= 3 or abs(a - 2 * b) <= 3 or abs(2 * a - b) <= 3 for a in ta for b in tb), f"{ta} / {tb}")
        axis("mode", card.get("mode") and r.get("mode"), card.get("mode") == r.get("mode"), f"{card.get('mode')} / {r.get('mode')}")
        axis("meter", card.get("meter") and r.get("meter"), card.get("meter") == r.get("meter"), f"{card.get('meter')} / {r.get('meter')}")
        g = jaccard(card.get("genres", []), r.get("genres", []))
        axis("genre", card.get("genres") and r.get("genres"), g >= 0.5, round(g, 2))
        ins = jaccard(card.get("instruments", []), r.get("instruments", []))
        axis("instruments", card.get("instruments") and r.get("instruments"), ins >= 0.4, round(ins, 2))
        sk = edit_distance(card.get("skeleton", []), r.get("skeleton", []))
        axis("skeleton", len(card.get("skeleton", [])) >= 3 and len(r.get("skeleton", [])) >= 3, sk <= 0.2, round(sk, 2))
        cue_a = {f"{s}:{c}" for s, cl in card.get("cues", []) for c in cl}
        cue_b = {f"{s}:{c}" for s, cl in r.get("cues", []) for c in cl}
        cj = jaccard(cue_a, cue_b)
        axis("cue_arc", cue_a and cue_b, cj >= 0.5, round(cj, 2))
        # 2026-11-17 (U12): devices and meters from the brief design area and manual labels
        da, db = card.get("design") or {}, r.get("design") or {}
        la, lb = card.get("labels") or {}, r.get("labels") or {}
        for name, a_val, b_val in (("signature", da.get("signature") or la.get("signature"), db.get("signature") or lb.get("signature")),
                                   ("verse_meter", da.get("verse_meter"), db.get("verse_meter")),
                                   ("chorus_meter", da.get("chorus_meter"), db.get("chorus_meter")),
                                   ("bridge_break", da.get("bridge_break"), db.get("bridge_break")),
                                   ("core_image", la.get("core_image"), lb.get("core_image")),
                                   ("pov", la.get("pov"), lb.get("pov")),
                                   ("hook_carrier", la.get("hook_carrier"), lb.get("hook_carrier"))):
            axis(name, a_val and b_val, _norm(a_val) == _norm(b_val), f"{a_val} / {b_val}")
        st = jaccard(card.get("style_3g", []), r.get("style_3g", []))
        ly = jaccard(card.get("lyric_bigrams", []), r.get("lyric_bigrams", []))
        same = [k for k in known if axes[k]["same"]]
        core_same = [k for k in same if k in CORE_AXES]
        reasons = []
        if len(core_same) >= 3:
            reasons.append(f"核心轴 {len(core_same)} 个相同（{', '.join(core_same)}）")
        if "skeleton" in axes and axes["skeleton"]["value"] == 0:
            reasons.append("段落骨架完全相同")
        if st >= 0.35:
            reasons.append(f"Style 几乎照抄（3-gram {st:.2f}）")
        if ly >= 0.5:
            reasons.append(f"歌词高度重合（{ly:.2f}）")
        aa, ab = set(card.get("atoms") or []), set(r.get("atoms") or [])
        atom_overlap = round(len(aa & ab) / min(len(aa), len(ab)), 2) if aa and ab else None
        if atom_overlap is not None and atom_overlap >= 0.5:
            reasons.append(f"原子配方重合 {atom_overlap:.0%}（AF01）")
        devices = [k for k in ("signature", "core_image", "hook_carrier") if k in same]
        if devices:
            reasons.append(f"装置撞车（{', '.join(devices)}）：换设计，不靠再抽一张更怪的卡")
        out.append({"id": r["id"], "title": r.get("title"), "date": r.get("date"), "same": same, "known": known, "axes": axes,
                    "style_3g": round(st, 3), "lyrics": round(ly, 3), "distance": round(1 - len(same) / len(known), 2) if known else None,
                    "flag": bool(reasons), "reasons": reasons, **({"atoms_overlap": atom_overlap} if atom_overlap is not None else {})})
    out.sort(key=lambda x: (-len(x["same"]), -x["style_3g"]))
    return out


def overused(recs: list[dict], last: int = 10, min_count: int = 3) -> dict:
    roots = list(representatives(recs).values())
    roots.sort(key=lambda r: r.get("date") or "", reverse=True)
    roots = roots[:last]
    phrases, inst, cues, sigs, breaks, shapes = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    for r in roots:
        phrases.update({p.strip().lower() for p in re.split(r"[,.;，。；]", r.get("style", "")) if len(p.strip()) > 3})
        inst.update(set(r.get("instruments", [])))
        cues.update({f"{s}:{c}" for s, cl in r.get("cues", []) for c in cl})
        d = r.get("design") or {}
        sig = d.get("signature") or (r.get("labels") or {}).get("signature")
        if sig:
            sigs[_norm(sig)] += 1
        if d.get("bridge_break"):
            breaks[_norm(d["bridge_break"])] += 1
        shape = (r.get("audit") or {}).get("energy_shape")
        if isinstance(shape, str):
            shapes[shape] += 1
    pick = lambda c: [(k, v) for k, v in c.most_common() if v >= min_count]  # noqa: E731
    # 2026-11-17 (U12): the anti-template devices themselves can become a template, so they are counted too
    return {"songs": len(roots), "phrases": pick(phrases), "instruments": pick(inst), "cues": pick(cues),
            "signatures": pick(sigs), "bridge_breaks": pick(breaks), "energy_shapes": pick(shapes)}


# ------------------------------------------------------------------ audio
def find_take(proj: Path) -> Path | None:
    pj = json.loads((proj / "project.json").read_text(encoding="utf-8-sig")) if (proj / "project.json").exists() else {}
    sel = pj.get("selected_take")
    inbox = proj / "inbox"
    if sel and (inbox / sel).is_file():
        return inbox / sel
    # the Suno download first; for projects assembled locally (no full take in inbox) the delivered master
    for pattern in ("inbox/*.wav", "08_delivery/01_final_music/*24bit*.wav", "07_master/mix/*24bit*.wav", "08_delivery/01_final_music/*.wav"):
        wavs = sorted((p for p in proj.glob(pattern) if p.is_file()), key=lambda p: p.stat().st_size, reverse=True)
        if wavs:
            return wavs[0]
    return None


def fingerprint_file(path: Path) -> dict:
    import numpy as np  # noqa: PLC0415

    from analyze_audio import ebur128, musical_features  # noqa: PLC0415
    from common import read_audio  # noqa: PLC0415
    from sac_compat import chroma, resample  # noqa: PLC0415

    x, sr = read_audio(path)
    mono = x.mean(axis=1)
    mf = musical_features(mono, sr)
    y = np.asarray(resample(mono.astype(np.float32), sr, 22050), dtype=np.float32) if sr != 22050 else mono.astype(np.float32)
    max_n = 150 * 22050
    if len(y) > max_n:
        s = (len(y) - max_n) // 2
        y = y[s:s + max_n]
    cm = chroma(y, 22050, n_fft=8192, hop=4096).mean(axis=1)
    n_fft = 4096
    frames = [y[i:i + n_fft] * np.hanning(n_fft) for i in range(0, len(y) - n_fft, n_fft)]
    freqs = np.fft.rfftfreq(n_fft, 1 / 22050)
    cents = [float((freqs * m).sum() / m.sum()) for m in (np.abs(np.fft.rfft(f)) for f in frames) if m.sum() > 0]
    ff = ebur128(path) or {}
    key = mf["key_est"]["key"]
    return {"file": path.name, "computed": now_iso(), "duration_s": round(len(mono) / sr, 1), "bpm_est": mf["bpm_est"],
            "key_est": key, "mode_est": key.split()[-1], "chroma_mean": [round(float(v), 3) for v in cm],
            "centroid_hz": round(float(np.median(cents)), 1) if cents else None, "lra_lu": ff.get("lra_lu")}


# ------------------------------------------------------------------ commands
def cmd_backfill(args) -> int:
    base, _, _ = _paths(args.projects)
    var = variants(args.projects)
    recs = [] if args.fresh else load(args.projects)
    counts = Counter()
    new = []
    for proj in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))) if base.exists() else []:
        rec = project_record(proj, var)
        if rec is None:
            counts["没有输入卡，跳过"] += 1
            continue
        new.append(rec)
    # identical Style = a copy of the earlier project. An explicit relation (_variants.json / project.json) always wins,
    # and a record that is already somebody's variant is never used as a parent (no cycles).
    first_by_style = {}
    for rec in sorted(new, key=lambda r: (r["date"], r["id"])):
        key = _h(rec["style"]) if rec["style"] else None
        if not key or rec.get("variant_of"):
            continue
        if key in first_by_style:
            rec["variant_of"] = first_by_style[key]
            counts["Style 完全相同，自动记为副本"] += 1
        else:
            first_by_style[key] = rec["id"]
    for d in args.docx_dir or []:
        for f in sorted(Path(d).glob("*.docx")):
            if f.name.startswith("~$"):
                continue
            try:
                found = docx_records(f, args.series)
            except Exception as e:  # noqa: BLE001  one broken .docx must not stop the whole backfill
                print(f"跳过读不了的文件 {f.name}：{e}")
                counts["读不了的 docx，跳过"] += 1
                continue
            for rec in found:
                new.append(rec)
                counts["Word 终稿的语言版"] += 1
    for rec in new:
        counts[upsert(recs, rec)] += 1
    if args.dry_run:
        print(json.dumps([{k: r.get(k) for k in ("id", "date", "variant_of", "bpm", "mode", "genres", "skeleton")} for r in new], ensure_ascii=False, indent=1))
    else:
        print(f"已写入: {save(recs, args.projects)}")
    print("；".join(f"{k} {v}" for k, v in counts.items()) or "没有可回填的内容")
    return 0


def cmd_add(args) -> int:
    proj = Path(args.project)
    if not proj.is_dir():
        proj = _paths(args.projects)[0] / args.project
    rec = project_record(proj, variants(args.projects))
    if rec is None:
        print(f"找不到输入卡: {proj / '03_suno_inputs' / 'suno-input.md'}")
        return 2
    if args.series:
        rec["series"] = args.series
    if args.variant_of:
        rec["variant_of"] = args.variant_of
    recs = load(args.projects)
    how = upsert(recs, rec)
    save(recs, args.projects)
    print(f"{how}: {rec['id']}")
    return 0


def cmd_show(args) -> int:
    recs = load(args.projects)
    if args.overused:
        o = overused(recs, last=args.last or 10)
        if args.json:
            print(json.dumps(o, ensure_ascii=False, indent=1))
            return 0
        print(f"最近 {o['songs']} 首里用了 3 次以上的写法：")
        for title, items in (("Style 短语", o["phrases"]), ("乐器", o["instruments"]), ("段落起伏（段落:类别）", o["cues"]),
                             ("签名声音", o.get("signatures", [])), ("桥段打破方式", o.get("bridge_breaks", [])),
                             ("能量弧形状（audit）", o.get("energy_shapes", []))):
            print(f"- {title}：" + ("；".join(f"{k} ×{v}" for k, v in items) if items else "没有"))
        return 0
    rows = sorted(recs, key=lambda r: r.get("date") or "", reverse=True)[: args.last or None]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    for r in rows:
        flag = "【已删除】" if r.get("deleted") else ("（空卡）" if r.get("empty") else "")
        var = f" ← {r['variant_of']}" if r.get("variant_of") else ""
        print(f"{r.get('date')}  {r['id']}{var}{flag}  BPM {r.get('bpm')}  {r.get('mode')}  {', '.join(r.get('genres', []))}  骨架 {len(r.get('skeleton', []))} 段")
    print(f"共 {len(recs)} 条（{sum(1 for r in recs if r.get('deleted'))} 条已删除）")
    return 0


def cmd_compare(args) -> int:
    card_path = Path(args.card)
    f = features(card_path.read_text(encoding="utf-8-sig", errors="replace"))
    recs = load(args.projects)
    by_id = {r["id"]: r for r in recs}
    proj = card_path.resolve().parents[1].name if card_path.resolve().parent.name == "03_suno_inputs" else None
    group = group_of(proj, by_id) if proj in by_id else (variants(args.projects).get(proj) or proj)
    if card_path.resolve().parent.name == "03_suno_inputs":
        f["design"] = design_of(card_path.resolve().parents[1])   # 2026-11-17: compare the design area too
        f.update(recipe_of(card_path.resolve().parents[1]))       # 2026-11-21 P3: and the atom recipe, when there is one
        f["labels"] = (by_id.get(proj) or {}).get("labels", {})
    res = compare_records(f, recs, last=args.last, series=args.series, group=group)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    print(f"和账本里最近 {args.last} 首（同一首歌的语言版、Cover、副本不算）比：")
    for x in res:
        mark = "【相近】" if x["flag"] else ""
        print(f"- {mark}{x['id']}（{x['date']}）：相同 {len(x['same'])}/{len(x['known'])} 轴 {x['same']}；Style 3-gram {x['style_3g']}；歌词 {x['lyrics']}"
              + (f"；原子重合 {x['atoms_overlap']:.0%}" if x.get("atoms_overlap") is not None else "")
              + (f"；原因：{'；'.join(x['reasons'])}" if x["reasons"] else ""))
    print(f"相近的 {sum(1 for x in res if x['flag'])} 首。只是报告，不拦截。")
    return 0


def cmd_fingerprint(args) -> int:
    recs = load(args.projects)
    by_id = {r["id"]: r for r in recs}
    todo = []
    if args.id and args.wav:
        if args.id not in by_id:
            print(f"账本里没有 {args.id}")
            return 2
        todo = [(by_id[args.id], Path(args.wav))]
    else:
        ids = [r["id"] for r in recs if r.get("source") == "project"] if args.all else [Path(args.project).name] if args.project else []
        for rid in ids:
            r = by_id.get(rid)
            if not r or r.get("deleted"):
                continue
            if r.get("audio") and not args.force:
                continue
            wav = find_take(Path(r["source_path"]))
            if wav:
                todo.append((r, wav))
    for r, wav in todo:
        try:
            r["audio"] = fingerprint_file(wav)
            print(f"{r['id']}: {wav.name} → BPM {r['audio']['bpm_est']}，{r['audio']['key_est']}，质心 {r['audio']['centroid_hz']} Hz，LRA {r['audio']['lra_lu']}")
        except Exception as e:  # noqa: BLE001
            print(f"{r['id']}: 算不出来（{e}）")
    if todo:
        save(recs, args.projects)
    print(f"处理 {len(todo)} 首。")
    return 0


def cmd_label(args) -> int:
    recs = load(args.projects)
    for r in recs:
        if r["id"] == args.id:
            for kv in args.pairs:
                k, _, v = kv.partition("=")
                r.setdefault("labels", {})[k.strip()] = v.strip()
            save(recs, args.projects)
            print(f"已标注 {args.id}: {r['labels']}")
            return 0
    print(f"账本里没有 {args.id}")
    return 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sp.py ledger", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--projects", help="projects 目录（默认 <工作区>\\projects）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backfill", help="回填本机项目和多语言歌词 Word 终稿（只读源文件）")
    b.add_argument("--docx-dir", action="append", help="多语言歌词 Word 终稿（文件名里有“다국어 최종본”）所在文件夹，可重复")
    b.add_argument("--series", help="这些终稿属于哪个系列")
    b.add_argument("--fresh", action="store_true", help="不保留账本里已有的条目（标注和指纹也会丢）")
    b.add_argument("--dry-run", action="store_true")
    a = sub.add_parser("add", help="记录（或更新）一个项目")
    a.add_argument("project")
    a.add_argument("--series")
    a.add_argument("--variant-of")
    s = sub.add_parser("show", help="列出账本，或列出用得太多的写法")
    s.add_argument("--last", type=int)
    s.add_argument("--overused", action="store_true")
    s.add_argument("--json", action="store_true")
    c = sub.add_parser("compare", help="一张输入卡和最近几首逐轴比较（只报告）")
    c.add_argument("card")
    c.add_argument("--last", type=int, default=8)
    c.add_argument("--series")
    c.add_argument("--json", action="store_true")
    f = sub.add_parser("fingerprint", help="给已下载的 WAV 算音频指纹（只给复盘和以后的比较用）")
    f.add_argument("project", nargs="?")
    f.add_argument("--all", action="store_true")
    f.add_argument("--id")
    f.add_argument("--wav")
    f.add_argument("--force", action="store_true")
    l = sub.add_parser("label", help="写人工标注：core_image、pov、hook_carrier 等")
    l.add_argument("id")
    l.add_argument("pairs", nargs="+")
    args = ap.parse_args(argv)
    _note_switch()
    return {"backfill": cmd_backfill, "add": cmd_add, "show": cmd_show, "compare": cmd_compare,
            "fingerprint": cmd_fingerprint, "label": cmd_label}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
