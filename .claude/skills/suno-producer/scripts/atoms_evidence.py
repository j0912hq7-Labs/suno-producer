"""Atom evidence write-back (atomic upgrade P5, plan 4.8, 2026-11-21). Standard library plus PyYAML (iron rule 15).

After a take is generated, every atom the card asked for gets a result. The ones `sp.py audit` can measure come from
audit.json["atoms"]; the others become multiple-choice listening questions (A heard / B weak / C absent; never an open
aesthetic question). Results go into one workspace log, and `apply` turns repeated local results into suno.control,
suno.tag_control, suno.evidence and status changes in the atom library.

    sp.py atoms evidence sheet <project> [--take X] [--card FILE]     write 02_brief/atoms-listening.md
    sp.py atoms evidence add <project> [--take X] [--answers "T.inst.erhu=A,X.answer.gap-answer=C"] [--no-audit]
    sp.py atoms evidence show [<atom id>] [--json]
    sp.py atoms evidence apply [--write]
    common options: --projects DIR (default <SUNO_ROOT>/projects, SUNO_ROOT read at call time), --root DIR (atom library)

Files (all in the workspace, never in the skill):
    <projects>/_atoms-evidence.jsonl         one observation per line:
        {"date", "project", "take", "atom", "phrase", "channel": style|tag|lyric|midi|local|audit,
         "result": heard|weak|absent, "source": listen|audit, "model", "added"}
        audit lines also carry "via" (the channel the phrase was written in) and "note" (the checks). The same
        project + take + atom + source replaces the older line.
    <projects>/_atoms-evidence-applied.json  per atom library: the songs each applied change already used (a song never
                                             moves the same written form twice)
    <projects>/_atoms-evidence-backup/<file stem>.<YYYYMMDD-HHMMSS>.yaml   atom files before `apply --write` changed them

audit.json["atoms"] (written by scripts/atoms_audit.py; not imported here):
    {"items": [{"atom", "check", "result": true|false|null, "basis", "source": "audit"}], "energy_contour": {...},
     "listen": [atom ids], "asked": {...}}
    Several checks of one atom become one observation: all true = heard, all false = absent, mixed = weak (my choice).

Written form: the atom's phrase found in the card's Style (matrix phrase first, then every suno.text form, with the
song's BPM and key put in; exact words first, then atoms_matrix.words_in_one_sentence), else the section-tag cue that
names it (the atom's own suno.tag, or a short form of its phrase or texts). Counting is per atom and written form,
over distinct songs: projects whose names differ only by -en / -ja / -ko / -vi / -zh (or that _variants.json links)
are one song.

apply rules (plan 4.8; the numbers are the constants below, design assumptions until P7 calibrates them):
    heard in >= 2 songs  -> control (Style form) or tag_control (tag form) up one level, evidence 本机实测, status confirmed
    absent in >= 2 songs -> that control down one level, evidence 本机实测, the form moves to the end of suno.text
    heard >= 2 and absent >= 2 -> 结果矛盾: nothing changes.  Weak answers count for neither.  status rejected: untouched.
    A missing tag_control starts from control. --write backs up each touched file, edits only the atom's "suno:" and
    "status:" lines (one-line flow mapping, key order kept), validates the library and restores the backups on failure.

Everything only acts on projects whose atoms switch is on (creative_switches.enabled("atoms", project)).
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import json
import os
import re
import shutil
import sys
import tempfile
import unicodedata
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import atoms as A  # noqa: E402
import atoms_matrix as AM  # noqa: E402
import char_budget as CB  # noqa: E402

# ---- plan 4.8 design assumptions (not calibrated; P7 revisits them)
SONGS_NEEDED = 2              # "同一写法本机两次以上": distinct songs with the same result before the library changes
LEVEL_STEP = 1                # one level per change
EVIDENCE_ON_DOWNGRADE = True  # a downgrade is also measured on this machine, so evidence becomes 本机实测 as well
LEVELS = ("none", "weak", "request", "strong")
LOCAL_EVIDENCE = "本机实测"

LOG_NAME = "_atoms-evidence.jsonl"
NOT_EVIDENCE_CHECKS = {"进出兑现（A1）", "能量谷兑现（A2）", "副歌每遍不同（A4）", "副歌每遍一样（A4）", "调对上设计", "全曲没有人声"}
PSEUDO_IDS = {"tempo", "key", "instrumental"}
WINDOW_SONGS = 4             # decisions look at the latest result of the 4 most recent songs per written form (review #11)
APPLIED_NAME = "_atoms-evidence-applied.json"
BACKUP_NAME = "_atoms-evidence-backup"
SHEET_NAME = "atoms-listening.md"
SHEET_META = "atoms-evidence-sheet"
ANSWER_CELL = "（A 听到了 / B 弱 / C 没有）"
CHANNELS = ("style", "tag", "lyric", "midi", "local", "audit")
RESULTS = ("heard", "weak", "absent")
SOURCES = ("listen", "audit")
RESULT_ZH = {"heard": "听到了", "weak": "弱", "absent": "没有"}
CHANNEL_ZH = {"style": "Style", "tag": "段落标签", "lyric": "歌词", "midi": "MIDI", "local": "本地后期", "audit": "自动核对"}
LANG_SUFFIX_RE = re.compile(r"-(en|ja|ko|vi|zh)$", re.I)
KEY_RE = re.compile(r"\bin\s+[A-G](?:#|b|♭|♯)?\s+(?i:major|minor)\b")   # capital tonic: "in a minor key" is a mood phrase, not A minor  (the same pattern compile_card uses)
ARTICLE_RE = re.compile(r"^(?:a|an|the)\s+", re.I)
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".aiff", ".aif"}


class EvidenceError(RuntimeError):
    pass


# ------------------------------------------------------------------ paths and small helpers
def projects_dir(projects=None) -> Path:
    """The workspace projects folder. SUNO_ROOT is read at call time (self-tests point it at a temp folder)."""
    if projects:
        return Path(projects)
    env = os.environ.get("SUNO_ROOT")
    if env:
        return Path(env) / "projects"
    from common import PROJECTS_DIR  # noqa: PLC0415

    return PROJECTS_DIR


def log_path(projects=None) -> Path:
    return projects_dir(projects) / LOG_NAME


def applied_path(projects=None) -> Path:
    return projects_dir(projects) / APPLIED_NAME


def backup_dir(projects=None) -> Path:
    return projects_dir(projects) / BACKUP_NAME


def _today() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d")


def _stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def _now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _clean(s) -> str:
    return " ".join(str(s or "").split())


def _norm(s) -> str:
    return _clean(s).lower()


def _cell(s) -> str:
    return _clean(s).replace("|", "\\|")


def resolve_project(arg: str, projects=None) -> Path | None:
    p = Path(arg)
    if (p / "project.json").exists():
        return p.resolve()
    q = projects_dir(projects) / arg
    return q.resolve() if (q / "project.json").exists() else None


def atoms_on(project) -> bool:
    try:
        import creative_switches as CS  # noqa: PLC0415

        return CS.enabled("atoms", project)
    except Exception:  # noqa: BLE001 - a broken switches file means the layer is off
        return False


def _project_json(project: Path) -> dict:
    try:
        return json.loads((project / "project.json").read_text(encoding="utf-8-sig")) or {}
    except (OSError, ValueError):
        return {}


def take_id(s) -> str:
    """'夜航船.wav' -> '夜航船'; 't1b' stays 't1b'."""
    s = str(s or "").strip()
    p = Path(s)
    return p.stem if p.suffix.lower() in AUDIO_EXTS else (p.name or s)


def load_variants(projects=None) -> dict:
    """child -> parent, the same relations the ledger uses (review #8): _variants.json, each project's project.json
    variant_of, and the ledger's own variant_of (covers, copies, identical Styles found by ledger backfill)."""
    base = projects_dir(projects)
    v: dict = {}
    try:
        led = json.loads((base / "_variants.json").read_text(encoding="utf-8-sig")) if (base / "_variants.json").exists() else {}
        if isinstance(led, dict):
            v.update({str(k): str(x) for k, x in led.items() if x})
    except (OSError, ValueError):
        pass
    try:
        for pj in base.glob("*/project.json"):
            try:
                d = json.loads(pj.read_text(encoding="utf-8-sig")) or {}
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and d.get("variant_of"):
                v.setdefault(pj.parent.name, str(d["variant_of"]))
    except OSError:
        pass
    lp = base / "_ledger.jsonl"
    if lp.exists():
        try:
            for line in lp.read_text(encoding="utf-8-sig").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("id") and r.get("variant_of"):
                    v.setdefault(str(r["id"]), str(r["variant_of"]))
        except OSError:
            pass
    return v


def song_key(name, variants: dict | None = None) -> str:
    """Language versions and linked copies are one song: follow _variants.json, then drop -en/-ja/-ko/-vi/-zh."""
    n, seen = str(name or ""), set()
    while variants and variants.get(n) and n not in seen:
        seen.add(n)
        n = str(variants[n])
    return LANG_SUFFIX_RE.sub("", n)


# ------------------------------------------------------------------ the log
def _read_raw_log(projects=None) -> list[str]:
    p = log_path(projects)
    if not p.exists():
        return []
    return [ln for ln in p.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]


def _parse_line(line: str) -> dict | None:
    try:
        o = json.loads(line)
    except ValueError:
        return None
    if not isinstance(o, dict) or not o.get("atom") or o.get("result") not in RESULTS or o.get("source") not in SOURCES:
        return None
    return o


def read_log(projects=None) -> tuple[list[dict], list[str]]:
    """(observations, problems). Lines that are not observations are reported, never dropped from the file."""
    out, bad = [], []
    for n, line in enumerate(_read_raw_log(projects), 1):
        o = _parse_line(line)
        if o is None:
            bad.append(f"{LOG_NAME} 第 {n} 行不是一条观察记录，没算进去")
        else:
            out.append(o)
    return out, bad


def _obs_key(o: dict) -> tuple:
    return (str(o.get("project")), str(o.get("take")), str(o.get("atom")), str(o.get("source")))


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".evidence-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def record(new: list[dict], projects=None) -> tuple[int, int]:
    """Append observations; the same project + take + atom + source replaces the old line in place. (added, replaced)."""
    incoming = {}
    for o in new:
        incoming[_obs_key(o)] = o
    out, replaced = [], 0
    for line in _read_raw_log(projects):
        o = _parse_line(line)
        if o is not None and _obs_key(o) in incoming:
            out.append(json.dumps(incoming.pop(_obs_key(o)), ensure_ascii=False))
            replaced += 1
        else:
            out.append(line)
    added = len(incoming)
    out += [json.dumps(o, ensure_ascii=False) for o in incoming.values()]
    _write_atomic(log_path(projects), "\n".join(out) + "\n")
    return added, replaced


def read_applied(projects=None) -> dict:
    p = applied_path(projects)
    try:
        d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    d.setdefault("version", 1)
    d.setdefault("roots", {})
    return d


# ------------------------------------------------------------------ the card and the song
def read_card(path: Path) -> dict:
    text = CB._decode(path.read_bytes())
    if text is None:
        raise EvidenceError(f"{path} 不是 UTF-8 / UTF-16 编码")
    secs = CB.parse_sections(text)
    return {"path": path, "style": secs.get("style", ""), "lyrics": secs.get("lyrics", ""),
            "settings": CB.parse_settings(secs.get("settings", ""))}


def card_tags(lyrics: str) -> list[dict]:
    out = []
    for line in (lyrics or "").splitlines():
        s = line.strip()
        if CB.TAG_RE.match(s) and not CB.SPEAKER_TAG_RE.match(s) and not CB.PERF_TAG_RE.match(s):
            head, cues = CB._tag_parts(s)
            if head.strip().lower() == "end":
                continue
            out.append({"tag": s, "head": head.strip(), "kind": AM.section_kind(head), "cues": cues})
    return out


def _adapt(text: str, m: dict | None) -> str:
    """The song's own tempo and key, the way sp.py compile writes them into a phrase."""
    if m and m.get("tempo"):
        text = CB.BPM_RE.sub(f"{m['tempo']} BPM", text)
    if m and m.get("key") and str(m.get("mode") or "").lower() in ("major", "minor"):
        text = KEY_RE.sub(f"in {m['key']} {str(m['mode']).lower()}", text)
    return text


def _word_find(needle: str, hay: str) -> tuple[int, int] | None:
    if not needle:
        return None
    rx = re.compile(r"(?<![a-z0-9])" + re.escape(needle.lower()) + r"(?![a-z0-9])")
    mm = rx.search(hay.lower())
    return (mm.start(), mm.end()) if mm else None


def style_form(aid: str, atom: dict, phrases: dict, style: str, m: dict | None) -> tuple[str, str] | None:
    """(canonical form, as written in the Style) or None. Canonical = the matrix phrase or the suno.text entry itself."""
    if not style.strip():
        return None
    cands = ([phrases[aid]] if phrases.get(aid) else []) + A._texts(atom)
    found = []
    for t in cands:
        for v in dict.fromkeys([_clean(t), _clean(_adapt(t, m))]):
            hit = _word_find(v, style)
            if hit:
                found.append((hit[1] - hit[0], _clean(t), style[hit[0]:hit[1]]))
    if found:                           # "close-mic'd" also contains "close-mic": the longest match is what was written
        _n, canon, shown = max(found, key=lambda f: f[0])
        return canon, shown
    for t in cands:
        v = _clean(_adapt(t, m))
        if AM.words_in_one_sentence(v, style):
            return _clean(t), v
    return None


def _cue_cores(item: str) -> list[str]:
    """'glassy music box and voice only' -> ['glassy music box and voice', 'glassy music box'];
    'half-time 808 trap enters' -> ['half-time 808 trap']."""
    s = _clean(item)
    s = re.sub(r"\s+and\s+voice\s+only$", "", s, flags=re.I)
    s = re.sub(r"\s+only$", "", s, flags=re.I)
    s = re.sub(r"\s+(?:enters?|out)$", "", s, flags=re.I)
    parts = [s] + [p for p in re.split(r"\s+and\s+", s) if p.strip()]
    return list(dict.fromkeys(ARTICLE_RE.sub("", p).strip(" .").lower() for p in parts if p.strip()))


def short_forms(aid: str, atom: dict, phrases: dict) -> list[tuple[str, str]]:
    """(lowercase form, form) with at most 3 words: the matrix phrase, the texts, and their head noun phrases."""
    import compile_card as CC  # noqa: PLC0415 - head_np is compile's own rule for the words a cue names

    out = []
    for t in ([phrases[aid]] if phrases.get(aid) else []) + A._texts(atom):
        for s in (ARTICLE_RE.sub("", _clean(t)).strip(" ."), CC.head_np(t)):
            if s and len(s.split()) <= 3 and s.lower() not in {x[0] for x in out}:
                out.append((s.lower(), s))
    return out


def tag_form(aid: str, atom: dict, phrases: dict, tags: list[dict]) -> dict | None:
    own = _clean((atom.get("suno") or {}).get("tag"))
    if own.startswith("[") and own.endswith("]"):
        head, parts = CB._tag_parts(own)
        kind, want = AM.section_kind(head), {p.lower() for p in parts}
        hits = [t for t in tags if t["kind"] == kind and want & {c.lower() for c in t["cues"]}]
        if hits:
            return {"phrase": own, "shown": "、".join(dict.fromkeys(t["tag"] for t in hits)), "sections": [t["head"] for t in hits]}
    for low, s in short_forms(aid, atom, phrases):
        hits = [(t, c) for t in tags for c in t["cues"] if low in _cue_cores(c)]
        if hits:
            shown = "、".join(dict.fromkeys(f"{c}（{t['head']}）" for t, c in hits))
            return {"phrase": s, "shown": shown, "sections": [t["head"] for t, _ in hits]}
    return None


def written_form(aid: str, ctx: dict) -> dict:
    """{"phrase", "shown", "channel"}: how the card carries this atom. An empty phrase means it was not written."""
    atom = ctx["atoms"][aid]
    m = ctx.get("matrix")
    phrases = (m or {}).get("phrases") or {}
    rm = (ctx.get("recipe") or {}).get("matrix")     # without a matrix file, the recipe's compact copy still has tempo and key
    sf = style_form(aid, atom, phrases, ctx.get("style") or "", m or (rm if isinstance(rm, dict) else None))
    if sf:
        return {"phrase": sf[0], "shown": f"Style：“{sf[1]}”", "channel": "style"}
    tf = tag_form(aid, atom, phrases, ctx.get("tags") or [])
    if tf:
        return {"phrase": tf["phrase"], "shown": f"段落标签：{tf['shown']}", "channel": "tag"}
    s = atom.get("suno") or {}
    if s.get("lyric"):
        return {"phrase": _clean(s["lyric"]), "shown": f"歌词：{_clean(s['lyric'])}", "channel": "lyric"}
    if s.get("midi") and (m or {}).get("midi"):
        return {"phrase": "", "shown": "MIDI（和声计划）", "channel": "midi"}
    if s.get("local_post"):
        return {"phrase": "", "shown": f"本地后期：{_clean(s['local_post'])}", "channel": "local"}
    return {"phrase": "", "shown": "卡里没写到", "channel": "style"}


def find_audit(project: Path, take: str | None) -> tuple[Path | None, dict | None]:
    """Newest audit.json in the project (like ledger.audit_of); with a take, the newest one made from that take."""
    files = sorted((p for p in project.rglob("audit.json") if "_archive" not in p.parts),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files:
        try:
            a = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(a, dict):
            continue
        if take is None or take_id(a.get("wav")) == take or Path(str(a.get("wav") or "")).name == take:
            return f, a
    return None, None


def model_of(project: Path, take: str, card: dict | None, pj: dict) -> str:
    p = project / "takes.csv"
    if p.exists() and take:
        try:
            with p.open(encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    if take in (str(row.get("take_id") or "").strip(), take_id(row.get("take_id"))) and row.get("model"):
                        return str(row["model"]).strip()
        except (OSError, csv.Error):
            pass
    st = (card or {}).get("settings") or {}
    if st.get("model"):
        return st["model"]
    return str(((pj.get("suno") or {}).get("model")) or ((pj.get("plan") or {}).get("model")) or "")


def song_context(project: Path, atoms: dict, take: str | None = None, card: str | Path | None = None) -> dict:
    project = Path(project).resolve()
    pj = _project_json(project)
    warns: list[str] = []
    recipe, rprob = AM.load_recipe(project)
    warns += rprob
    raw, mpath, mprob = AM.load_matrix(project)
    warns += mprob
    m = None
    if raw is not None:
        try:
            m, errs, _w = AM.normalize(raw, recipe, atoms)
            warns += [f"段落矩阵：{e}" for e in errs]
        except AM.MatrixError as e:
            warns.append(f"段落矩阵读不了：{e}")
    if m:
        used = list(m.get("used") or [])
    else:
        used = [x for x in (recipe or {}).get("atoms") or [] if x in atoms]
    if card:
        cpath = Path(card)
        cpath = cpath if cpath.is_absolute() else (project / cpath)
    else:
        a_card = project / "03_suno_inputs" / "suno-input-A.md"
        tier = str((recipe or {}).get("tier") or (pj.get("plan") or {}).get("tier") or "").upper()
        cpath = a_card if tier == "A" and a_card.exists() else project / "03_suno_inputs" / "suno-input.md"
    cd = None
    if cpath.exists():
        try:
            cd = read_card(cpath)
        except EvidenceError as e:
            warns.append(str(e))
    else:
        warns.append(f"没有输入卡 {cpath}")
    tk = take_id(take) if take else None
    explicit = tk is not None
    if tk is None and pj.get("selected_take"):
        tk = take_id(pj["selected_take"])
    apath, audit = find_audit(project, tk)
    if audit is None and tk is not None:
        other_path, other = find_audit(project, None)
        if other is not None:
            warns.append(f"最新的 audit.json（{other_path.relative_to(project).as_posix()}）是 {take_id(other.get('wav'))} 的，"
                         f"不是{'指定' if explicit else '选定'}的 take {tk}：自动核对这次不用")
    if tk is None and audit is not None:          # no take named anywhere: the newest audit says which take it measured
        tk = take_id(audit.get("wav")) or None
    if tk is None and pj.get("last_take"):
        tk = take_id(pj["last_take"])
    if tk is None:
        tk = "unknown"
        warns.append("不知道是哪个 take：用 --take 指定（project.json 也没有 selected_take）")
    ctx = {"project": project, "name": project.name, "pj": pj, "title": pj.get("title") or project.name, "take": tk,
           "atoms": atoms, "recipe": recipe, "matrix": m, "matrix_path": mpath if raw is not None else None,
           "used": used, "card_path": cpath, "card": cd, "style": (cd or {}).get("style", ""),
           "tags": card_tags((cd or {}).get("lyrics", "")), "audit_path": apath, "audit": audit, "warnings": warns}
    ctx["model"] = model_of(project, tk, cd, pj)
    return ctx


def where(aid: str, m: dict | None) -> str:
    if not m:
        return "（没有段落矩阵）"
    if aid in (m.get("global") or []):
        return "全曲"
    secs = m.get("sections") or []
    total: dict[str, int] = {}
    for s in secs:
        total[s["name"]] = total.get(s["name"], 0) + 1
    seen: dict[str, int] = {}
    occ: dict[str, list[int]] = {}
    for s in secs:
        seen[s["name"]] = seen.get(s["name"], 0) + 1
        if aid in s["active"]:
            occ.setdefault(s["name"], []).append(seen[s["name"]])
    parts = []
    for name, ns in occ.items():
        n = total[name]
        if n == 1:
            parts.append(name)
        elif len(ns) == n:
            parts.append(f"{name}（{n} 遍都有）")
        else:
            parts.append(f"{name}（第 {'、'.join(map(str, ns))} 遍）")
    return "、".join(parts) or "矩阵里没放"


def _audit_atoms(ctx: dict) -> dict | None:
    a = (ctx.get("audit") or {}).get("atoms")
    return a if isinstance(a, dict) else None


# ------------------------------------------------------------------ listening sheet
def sheet_rows(ctx: dict) -> tuple[list[dict], list[str], str]:
    """(rows to ask, notes, basis). Basis 'audit' = audit.json listed them; 'card' = everything the card wrote."""
    atoms, notes = ctx["atoms"], []
    aa = _audit_atoms(ctx)
    if aa is not None and isinstance(aa.get("listen"), list):
        ask, unwritten = [], []
        for x in aa["listen"]:
            if str(x) not in atoms:
                notes.append(f"audit.json 的 listen 里有原子库没有的 id：{x}（没问）")
                continue
            wf = written_form(str(x), ctx)
            (ask if wf["channel"] in ("style", "tag") and wf["phrase"] else unwritten).append(str(x))
        if unwritten:
            notes.append("这些原子没写进 Style 或段落标签，不问（回答了也改不了原子库）：" + "、".join(unwritten))
        basis = "audit"
    else:
        if aa is not None:
            notes.append("audit.json 的原子层没有 listen 列表：按输入卡问 Style 和段落标签写到的每个原子")
        elif ctx.get("audit") is not None:
            notes.append("audit.json 还没有原子层（atoms）：按输入卡问 Style 和段落标签写到的每个原子")
        ask, unwritten = [], []
        for x in ctx["used"]:
            wf = written_form(x, ctx)
            (ask if wf["channel"] in ("style", "tag") and wf["phrase"] else unwritten).append(x)
        if unwritten:
            notes.append("这些原子没写进 Style 或段落标签，不问：" + "、".join(unwritten))
        basis = "card"
    rows = []
    for x in dict.fromkeys(ask):
        a, wf = atoms[x], written_form(x, ctx)
        rows.append({"atom": x, "name": _clean(a.get("name")), "sounds_like": _clean(a.get("sounds_like") or a.get("what")),
                     "where": where(x, ctx.get("matrix")), "phrase": wf["phrase"], "shown": wf["shown"],
                     "channel": wf["channel"]})
    return rows, notes, basis


def _rel(p, base: Path) -> str:
    if not p:
        return "—"
    try:
        return Path(p).resolve().relative_to(base).as_posix()
    except ValueError:
        return str(p)


def build_sheet(ctx: dict) -> tuple[str, list[dict], list[str]]:
    rows, notes, basis = sheet_rows(ctx)
    proj = ctx["project"]
    aa = _audit_atoms(ctx)
    audit_line = "还没有 sp.py audit 的结果"
    if ctx.get("audit") is not None:
        audit_line = f"{_rel(ctx['audit_path'], proj)}（{str(ctx['audit'].get('analyzed') or '')[:16]}）"
        if aa is None:
            audit_line += "；里面还没有原子层"
    lines = [f"# 原子听题单 — {ctx['title']}", "",
             f"- 项目：{ctx['name']}（{proj}）",
             f"- take：{ctx['take']}　模型：{ctx.get('model') or '—'}",
             f"- 输入卡：{_rel(ctx['card_path'], proj)}",
             f"- 配方：{'02_brief/atoms-recipe.yaml' if ctx.get('recipe') else '没有'}；段落矩阵："
             f"{_rel(ctx['matrix_path'], proj) if ctx.get('matrix_path') else '没有'}",
             f"- 自动核对：{audit_line}",
             f"- 日期：{_today()}",
             f"- 题目来源：{'audit.json 列出的、脚本测不了的原子' if basis == 'audit' else '输入卡的 Style 和段落标签写到的原子'}",
             "", "## 怎么回答", "",
             "听这个 take。每行只听“在哪几段”写的那几段，判断“卡里的写法”那样东西有没有出来，把最后一格换成一个字母：", "",
             "- A 听到了：一听就有，和写的一样",
             "- B 弱：好像有，但很淡，或者只出来一下",
             "- C 没有：听不出来，或者出来的是别的东西", "",
             "拿不准就留着原样，不会记。填好后运行 `sp.py atoms evidence add <项目>`；"
             "也可以不填表，直接 `sp.py atoms evidence add <项目> --answers \"原子=A,原子=C\"`。", ""]
    lines += [f"## 听题（{len(rows)} 题）", ""]
    if rows:
        lines += ["| # | 原子 | 名称 | 听起来像 | 在哪几段 | 卡里的写法 | 回答 |", "|---|---|---|---|---|---|---|"]
        for n, r in enumerate(rows, 1):
            lines.append(f"| {n} | `{r['atom']}` | {_cell(r['name'])} | {_cell(r['sounds_like']) or '—'} | {_cell(r['where'])} | "
                         f"{_cell(r['shown'])} | {ANSWER_CELL} |")
    else:
        lines.append("这一次没有要听的题。")
    if notes:
        lines += [""] + [f"> {x}" for x in notes]
    lines += ["", "## 自动核对（只读：来自 audit.json，add 时一起记下，不用填）", ""]
    items = [i for i in (aa or {}).get("items") or [] if isinstance(i, dict)]
    if items:
        mark = {True: "✓ 有", False: "✗ 没有", None: "— 判不了"}
        lines += ["| 原子 | 名称 | 核对 | 结果 | 依据 |", "|---|---|---|---|---|"]
        for i in items:
            aid = str(i.get("atom") or "")
            name = _clean((ctx["atoms"].get(aid) or {}).get("name")) or "（原子库没有）"
            lines.append(f"| `{aid}` | {_cell(name)} | {_cell(i.get('check'))} | {mark.get(i.get('result'), '— 判不了')} | "
                         f"{_cell(i.get('basis')) or '—'} |")
        ec = (aa or {}).get("energy_contour")
        if isinstance(ec, dict) and ec:
            bits = [f"{k} {v}" for k, v in ec.items() if not isinstance(v, (list, dict))]
            if bits:
                lines += ["", "能量轮廓：" + "；".join(bits)]
    else:
        lines.append("没有自动核对的结果（还没跑 sp.py audit，或者 audit.json 还没有原子层）。")
    meta = {"project": ctx["name"], "take": ctx["take"], "model": ctx.get("model") or "", "date": _today(),
            "card": _rel(ctx["card_path"], proj), "audit": _rel(ctx.get("audit_path"), proj) if ctx.get("audit_path") else None,
            "rows": [{"atom": r["atom"], "phrase": r["phrase"], "channel": r["channel"]} for r in rows]}
    blob = json.dumps(meta, ensure_ascii=False).replace("-->", "--\\u003e")
    lines += ["", f"<!-- {SHEET_META} {blob} -->", ""]
    return "\n".join(lines), rows, notes


def parse_sheet(text: str) -> tuple[dict | None, dict[str, str]]:
    """(machine block, {atom id: answer cell}) of a filled listening sheet."""
    meta = None
    mm = re.search(r"<!--\s*" + re.escape(SHEET_META) + r"\s+(\{.*?\})\s*-->", text, re.S)
    if mm:
        try:
            meta = json.loads(mm.group(1))
        except ValueError:
            meta = None
    answers: dict[str, str] = {}
    in_table = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_table = line.startswith("## 听题")
            continue
        if not in_table or not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        mid = re.search(r"`([^`]+)`", cells[1])
        answers[mid.group(1) if mid else cells[1]] = cells[-1].replace("\\|", "|")
    return meta, answers


def parse_answer(cell) -> tuple[str | None, bool]:
    """(result or '?', answered). A/B/C, 听到了/弱/没有 (heard/weak/absent) all work; letters and words must agree."""
    s = unicodedata.normalize("NFKC", str(cell or "")).strip()
    tmpl = unicodedata.normalize("NFKC", ANSWER_CELL)
    if not s or s == tmpl:
        return None, False
    s = s.replace(tmpl, " ")
    found = set()
    for ch in re.findall(r"(?<![A-Za-z])([ABCabc])(?![A-Za-z])", s):
        found.add({"a": "heard", "b": "weak", "c": "absent"}[ch.lower()])
    if "没有" in s or re.search(r"\babsent\b", s, re.I):
        found.add("absent")
    if "听到" in s or re.search(r"\bheard\b", s, re.I):
        found.add("heard")
    if "弱" in s or re.search(r"\bweak\b", s, re.I):
        found.add("weak")
    return (next(iter(found)) if len(found) == 1 else "?"), True


def parse_answers_arg(s: str) -> tuple[list[tuple[str, str]], list[str]]:
    pairs, probs = [], []
    for item in re.split(r"[,，;；\s]+", unicodedata.normalize("NFKC", s or "")):
        if not item:
            continue
        if "=" not in item:
            probs.append(f"--answers 里的 {item!r} 没有写成 原子=答案")
            continue
        k, v = item.split("=", 1)
        pairs.append((k.strip(), v.strip()))
    return pairs, probs


# ------------------------------------------------------------------ observations
def _obs(ctx: dict, aid: str, phrase: str, channel: str, result: str, source: str, date: str | None = None, **extra) -> dict:
    o = {"date": date or _today(), "project": ctx["name"], "take": ctx["take"], "atom": aid, "phrase": phrase or "",
         "channel": channel, "result": result, "source": source, "model": ctx.get("model") or "", "added": _now_iso()}
    o.update({k: v for k, v in extra.items() if v not in (None, "")})
    return o


def audit_observations(ctx: dict) -> tuple[list[dict], list[str]]:
    aa = _audit_atoms(ctx)
    if aa is None:
        return [], []
    by: dict[str, list[dict]] = {}
    probs = []
    for it in aa.get("items") or []:
        if not isinstance(it, dict) or it.get("result") not in (True, False):
            continue
        if it.get("evidence") is False or _clean(it.get("check")) in NOT_EVIDENCE_CHECKS:
            continue                    # a whole-song flag or an estimate: compliance, not evidence for one atom (review #1)
        if str(it.get("atom") or "") in PSEUDO_IDS:
            continue                    # the audit's own placeholders when no atom asked (review #9)
        by.setdefault(str(it.get("atom") or ""), []).append(it)
    date = str((ctx.get("audit") or {}).get("analyzed") or "")[:10] or None
    out = []
    for aid, its in by.items():
        if aid not in ctx["atoms"]:
            probs.append(f"audit.json 里有原子库没有的 id：{aid!r}（没记）")
            continue
        vals = {bool(i["result"]) for i in its}
        result = "heard" if vals == {True} else "absent" if vals == {False} else "weak"
        wf = written_form(aid, ctx)
        note = "；".join(f"{_clean(i.get('check'))}={'是' if i['result'] else '否'}" + (f"（{_clean(i.get('basis'))}）" if i.get("basis") else "")
                        for i in its)
        out.append(_obs(ctx, aid, wf["phrase"], "audit", result, "audit", date, via=wf["channel"], note=note))
    return out, probs


# ------------------------------------------------------------------ tallies and the plan
def _lever(o: dict) -> tuple[str | None, str]:
    """(control field this observation can move, channel the phrase was written in)."""
    ch = str(o.get("channel") or "")
    if ch == "audit":
        ch = str(o.get("via") or "style")
    if not str(o.get("phrase") or "").strip():
        return None, ch
    return {"style": "control", "tag": "tag_control"}.get(ch), ch


def tally(obs: list[dict], variants: dict | None = None) -> dict[tuple, dict]:
    """{(atom, written channel, form): group} with heard / weak / absent as sets of distinct songs."""
    groups: dict[tuple, dict] = {}
    latest: dict[tuple, dict] = {}
    for o in obs:
        lever, ch = _lever(o)
        form = _clean(o.get("phrase"))
        k = (str(o["atom"]), ch, form.lower())
        g = groups.setdefault(k, {"atom": str(o["atom"]), "channel": ch, "lever": lever, "form": form,
                                  "heard": set(), "weak": set(), "absent": set(), "projects": set(), "n": 0,
                                  "sources": set(), "older": set()})
        song = song_key(o.get("project"), variants)
        when = (str(o.get("date") or ""), str(o.get("added") or ""))
        prev = latest.setdefault(k, {}).get(song)
        if prev is None or when >= prev[0]:
            latest[k][song] = (when, o["result"])          # two takes of one song: the latest answer counts
        g["projects"].add(str(o.get("project")))
        g["sources"].add(str(o.get("source")))
        g["n"] += 1
    for k, per_song in latest.items():
        g = groups[k]
        recent = sorted(per_song.items(), key=lambda kv: kv[1][0])[-WINDOW_SONGS:]
        g["older"] = {s for s in per_song if s not in dict(recent)}
        for song, (_w, result) in recent:
            g[result].add(song)
    return groups


def _gkey(g: dict) -> str:
    return f"{g['atom']}|{g['lever']}|{g['form'].lower()}"


def _step(level: str, d: int) -> str:
    i = LEVELS.index(level) if level in LEVELS else 0
    return LEVELS[max(0, min(len(LEVELS) - 1, i + d * LEVEL_STEP))]


def _text_matches(form: str, text: str, lever: str) -> bool:
    if _norm(text) == form.lower():
        return True
    if lever != "tag_control":
        return False
    import compile_card as CC  # noqa: PLC0415

    return form.lower() in (ARTICLE_RE.sub("", _clean(text)).strip(" .").lower(), CC.head_np(text).lower())


def plan_changes(obs: list[dict], atoms: dict, applied: dict | None = None, variants: dict | None = None) -> dict:
    """The plan 4.8 rules. Every group gets an "action"; changes are per atom, with the new suno mapping and status."""
    applied = applied or {}
    groups = tally(obs, variants)
    conflicts, skipped, notes = [], [], []
    per_atom: dict[str, list[dict]] = {}
    for g in groups.values():
        g["action"], g["songs"] = None, []
        aid = g["atom"]
        if g["lever"] is None:
            g["action"] = "record"
            continue
        if aid not in atoms:
            g["action"] = "unknown"
            notes.append(f"{aid}：原子库没有这个 id，记录留着，不改")
            continue
        if atoms[aid].get("status") == "rejected":
            g["action"] = "rejected"
            skipped.append(g)
            continue
        h, ab = g["heard"], g["absent"]
        if len(h) >= SONGS_NEEDED and len(ab) >= SONGS_NEEDED:
            g["action"] = "conflict"
            conflicts.append(g)
            continue
        used = applied.get(_gkey(g)) or {}
        after = used.get("after") or {}
        suno_now = atoms[aid].get("suno") or {}
        now = {"value": suno_now.get(g["lever"]) or suno_now.get("control"), "status": atoms[aid].get("status"),
               "evidence": suno_now.get("evidence")}
        if after and now["value"] == after.get("before") and any(after.get(k) is not None and now[k] != after[k]
                                                                 for k in ("value", "status", "evidence")):
            notes.append(f"{aid}：原子库现在是 {now['value']} / {now['status']}，不是以前改成的 {after.get('value')} / "
                         f"{after.get('status')}（重装过？）：按这些证据重新改")
            used = {}
        new_h, new_a = h - set(used.get("up") or []), ab - set(used.get("down") or [])
        if len(new_h) >= SONGS_NEEDED:
            g["action"], g["songs"] = "up", sorted(new_h)
        elif len(new_a) >= SONGS_NEEDED:
            g["action"], g["songs"] = "down", sorted(new_a)
        elif (used.get("up") and len(h) >= SONGS_NEEDED) or (used.get("down") and len(ab) >= SONGS_NEEDED):
            g["action"] = "done"
        else:
            g["action"] = "wait"
        if g["action"] in ("up", "down"):
            per_atom.setdefault(aid, []).append(g)
    changes = []
    for aid in sorted(per_atom):
        gs, atom = per_atom[aid], atoms[aid]
        old = dict(atom.get("suno") or {})
        new = dict(old)
        reasons, moved, used_groups, mixed = [], [], [], []
        any_up = False
        for lever in ("control", "tag_control"):
            ups = [g for g in gs if g["lever"] == lever and g["action"] == "up"]
            downs = [g for g in gs if g["lever"] == lever and g["action"] == "down"]
            if not ups and not downs:
                continue
            base = old.get(lever) if old.get(lever) in LEVELS else old.get("control")
            if ups and downs:
                mixed.append(lever)
                reasons.append(f"{lever}：写法 {', '.join(repr(g['form']) for g in ups)} 听到了，"
                               f"{', '.join(repr(g['form']) for g in downs)} 没有：等级不动")
                moved += downs
                continue
            target = _step(base, 1 if ups else -1)
            if lever == "control" or "tag_control" in old or target != old.get("control"):
                new[lever] = target
            for g in ups + downs:
                verb = "听到了" if g["action"] == "up" else "没有"
                reasons.append(f"{lever}：{CHANNEL_ZH.get(g['channel'], g['channel'])} 写法“{g['form']}”在 {len(g['songs'])} 首歌{verb}"
                               f"（{'、'.join(g['songs'])}）")
            any_up = any_up or bool(ups)
            moved += downs
            used_groups += ups + downs
        went: list[str] = []
        if moved:
            texts = old.get("text")
            if isinstance(texts, list):
                go = [t for t in texts if any(_text_matches(g["form"], t, g["lever"]) for g in moved)]
                keep = [t for t in texts if t not in go]
                if go and keep + go != texts:
                    new["text"], went = keep + go, go
                for g in moved:
                    if not any(_text_matches(g["form"], t, g["lever"]) for t in texts):
                        reasons.append(f"写法“{g['form']}”不在 suno.text 里（来自段落矩阵 phrases 或 suno.tag），不挪")
        if any_up or (moved and EVIDENCE_ON_DOWNGRADE):
            new["evidence"] = LOCAL_EVIDENCE
        new_status = "confirmed" if any_up else atom.get("status")
        ch = {"atom": aid, "file": atom.get("_file"), "old": old, "new": new, "old_status": atom.get("status"),
              "new_status": new_status, "reasons": reasons, "moved": went, "groups": [_gkey(g) for g in used_groups],
              "songs": {_gkey(g): {"action": g["action"], "songs": g["songs"]} for g in used_groups}, "mixed": mixed}
        if new == old and new_status == atom.get("status"):
            for g in used_groups:
                g["action"] = "noop"
            continue
        changes.append(ch)
    return {"groups": groups, "changes": changes, "conflicts": conflicts, "skipped": skipped, "notes": notes}


def describe_change(ch: dict) -> str:
    old, new, bits = ch["old"], ch["new"], []
    for k in ("control", "tag_control", "evidence"):
        if old.get(k) != new.get(k):
            bits.append(f"{k} {old.get(k) if k in old else '（没有）'} → {new.get(k)}")
    if old.get("text") != new.get("text"):
        moved = "、".join(f"“{t}”" for t in ch.get("moved") or [])
        bits.append(f"suno.text 把 {moved} 挪到最后 → " + json.dumps(new["text"], ensure_ascii=False))
    if ch["old_status"] != ch["new_status"]:
        bits.append(f"status {ch['old_status']} → {ch['new_status']}")
    return f"{ch['atom']}（{ch['file']}）：" + "；".join(bits)


# ------------------------------------------------------------------ editing the library
def _scan(s: str, start: int = 0):
    """Yield (index, char, depth before the char) for every character outside quotes. A quote opens a quoted scalar
    only where a value can start (after ':', '[', '{', ',' or at the start), so "it's" inside a plain scalar is plain."""
    depth, q, i = 0, None, start
    while i < len(s):
        c = s[i]
        if q == "'":
            if c == "'":
                if i + 1 < len(s) and s[i + 1] == "'":
                    i += 1
                else:
                    q = None
        elif q == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                q = None
        else:
            j = i - 1
            while j >= start and s[j] == " ":
                j -= 1
            if c in "'\"" and (j < start or s[j] in ":[{,"):
                q = c
            else:
                yield i, c, depth
                if c in "[{":
                    depth += 1
                elif c in "]}":
                    depth -= 1
        i += 1


def _split_top(s: str) -> list[str]:
    """Split a flow collection body at top-level commas (quotes and nested brackets respected)."""
    cuts = [i for i, c, d in _scan(s) if c == "," and d == 0]
    out, prev = [], 0
    for i in cuts:
        out.append(s[prev:i])
        prev = i + 1
    if s[prev:].strip():
        out.append(s[prev:])
    return out


def _flow_span(line: str, start: int) -> int:
    """Index just past the '}' that closes the '{' at `start`."""
    for i, c, d in _scan(line, start):
        if c in "]}" and d == 1:
            return i + 1
    raise EvidenceError("suno 这一行的花括号没有闭合")


def parse_suno_line(line: str) -> tuple[str, list[tuple[str, str]], str]:
    """'  suno: {text: [a, b], control: strong}' -> ('  suno: {', [('text', '[a, b]'), ...], '}')."""
    mm = re.match(r"^(\s*suno:\s*)\{", line)
    if not mm:
        raise EvidenceError("suno 不是一行的花括号映射")
    start = mm.end() - 1
    end = _flow_span(line, start)
    entries = []
    for piece in _split_top(line[start + 1:end - 1]):
        k, sep, v = piece.partition(":")
        if not sep:
            raise EvidenceError(f"suno 映射里有一项不是 键: 值：{piece!r}")
        entries.append((k.strip(), v.strip()))
    return line[:start + 1], entries, line[end - 1:]


def build_suno_line(prefix: str, entries: list[tuple[str, str]], suffix: str) -> str:
    return prefix + ", ".join(f"{k}: {v}" for k, v in entries) + suffix


def rewrite_suno_line(line: str, old: dict, new: dict) -> str:
    """Change only what differs between old and new: scalar levels, evidence, the order of text; append new keys."""
    prefix, entries, suffix = parse_suno_line(line)
    keys = [k for k, _ in entries]
    out = []
    for k, raw in entries:
        if k == "text" and new.get("text") != old.get("text"):
            if not (raw.startswith("[") and raw.endswith("]")):
                raise EvidenceError("suno.text 不是一行的列表，不能改顺序")
            items = [x.strip() for x in _split_top(raw[1:-1])]
            vals = [yaml.safe_load(x) for x in items]
            raw_of = {str(v): x for v, x in zip(vals, items)}
            if sorted(map(str, vals)) != sorted(map(str, new["text"])):
                raise EvidenceError("新的 suno.text 和原来的条目不一样")
            raw = "[" + ", ".join(raw_of[str(v)] for v in new["text"]) + "]"
        elif k in ("control", "tag_control", "evidence") and new.get(k) != old.get(k):
            raw = str(new[k])
        out.append((k, raw))
    for k in ("control", "tag_control", "evidence"):
        if k in new and k not in keys:
            out.append((k, str(new[k])))
    result = build_suno_line(prefix, out, suffix)
    body = result[len(prefix) - 1: len(result) - len(suffix) + 1]
    got = yaml.safe_load(body)
    if got != new or list(got.keys()) != keys + [k for k in ("control", "tag_control", "evidence") if k in new and k not in keys]:
        raise EvidenceError(f"改写后的 suno 读回来不对：{got!r}")
    return result


def edit_atom_file(path: Path, changes: list[dict]) -> None:
    """Edit only the 'suno:' and 'status:' lines of the given atoms; every other byte stays."""
    data = path.read_bytes().decode("utf-8")
    lines = data.split("\n")
    starts = {}
    for i, ln in enumerate(lines):
        mm = re.match(r"^- id:\s*(\S+)\s*$", ln.rstrip("\r"))
        if mm:
            starts[mm.group(1).strip("'\"")] = i
    order = sorted(starts.values())
    for ch in changes:
        aid = ch["atom"]
        if aid not in starts:
            raise EvidenceError(f"{path.name} 里找不到 - id: {aid}")
        i0 = starts[aid]
        i1 = next((j for j in order if j > i0), len(lines))
        for j in range(i0 + 1, i1):
            if lines[j] and not lines[j][0].isspace() and not lines[j].startswith("#"):
                i1 = j
                break
        s_idx = [j for j in range(i0, i1) if re.match(r"^  suno:", lines[j])]
        t_idx = [j for j in range(i0, i1) if re.match(r"^  status:", lines[j])]
        if len(s_idx) != 1:
            raise EvidenceError(f"{aid} 的 suno: 行不是正好一行")
        j = s_idx[0]
        cr = "\r" if lines[j].endswith("\r") else ""
        if ch["new"] != ch["old"]:
            lines[j] = rewrite_suno_line(lines[j][: len(lines[j]) - len(cr)], ch["old"], ch["new"]) + cr
        if ch["new_status"] != ch["old_status"]:
            if len(t_idx) != 1:
                raise EvidenceError(f"{aid} 的 status: 行不是正好一行")
            j = t_idx[0]
            cr = "\r" if lines[j].endswith("\r") else ""
            body = lines[j][: len(lines[j]) - len(cr)]
            mm = re.match(r"^(  status:\s*)(\S+)(.*)$", body)
            if not mm or mm.group(2) != str(ch["old_status"]):
                raise EvidenceError(f"{aid} 的 status 行和读到的不一样：{body!r}")
            lines[j] = mm.group(1) + str(ch["new_status"]) + mm.group(3) + cr
    path.write_bytes("\n".join(lines).encode("utf-8"))


def _strip_private(a: dict) -> dict:
    return {k: v for k, v in a.items() if not str(k).startswith("_")}


def apply_changes(projects=None, root: Path = A.DEFAULT_ROOT, write: bool = False, stamp: str | None = None) -> dict:
    """Plan (and with write=True, apply) the plan 4.8 rules to the atom library at `root`. Returns a report dict:
    root, changes, conflicts, skipped, notes, log_problems, written, backups, errors, restored, validation."""
    root = Path(root).resolve()
    obs, bad = read_log(projects)
    _, atoms = A.load_library(root)
    applied_all = read_applied(projects)
    applied = applied_all["roots"].get(str(root), {})
    plan = plan_changes(obs, atoms, applied, load_variants(projects))
    res = {"root": str(root), "changes": plan["changes"], "conflicts": plan["conflicts"], "skipped": plan["skipped"],
           "notes": plan["notes"], "groups": plan["groups"], "log_problems": bad, "written": False, "backups": [],
           "errors": [], "restored": False, "validation": None}
    if not write or not plan["changes"]:
        return res
    pre_rep, _ = A.validate(root)
    pre_err = set(pre_rep.errors)
    by_file: dict[str, list[dict]] = {}
    for ch in plan["changes"]:
        by_file.setdefault(ch["file"], []).append(ch)
    bdir = backup_dir(projects)
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or _stamp()
    pairs = []
    for f in by_file:
        src = root / f
        dst = bdir / f"{Path(f).stem}.{stamp}.yaml"
        n = 2
        while dst.exists():
            dst = bdir / f"{Path(f).stem}.{stamp}-{n}.yaml"
            n += 1
        shutil.copy2(src, dst)
        pairs.append((src, dst))
    res["backups"] = [str(d) for _, d in pairs]

    def restore() -> None:
        for src, dst in pairs:
            shutil.copy2(dst, src)
        res["restored"] = True

    try:
        for f, chs in by_file.items():
            edit_atom_file(root / f, chs)
    except Exception as e:  # noqa: BLE001 - any failure while editing puts the files back
        restore()
        res["errors"].append(f"改文件时出错，已经还原：{e}")
        return res
    post_rep, post_atoms = A.validate(root)
    errs = [e for e in post_rep.errors if e not in pre_err]
    want = {ch["atom"]: ch for ch in plan["changes"]}
    for aid, a in atoms.items():
        b = post_atoms.get(aid)
        if b is None:
            errs.append(f"{aid} 改完以后读不到了")
            continue
        if aid in want:
            exp = dict(a)
            exp["suno"], exp["status"] = want[aid]["new"], want[aid]["new_status"]
            if _strip_private(b) != _strip_private(exp):
                errs.append(f"{aid} 改完读回来和计划不一样")
        elif _strip_private(b) != _strip_private(a):
            errs.append(f"{aid} 不该变，却变了")
    if len(post_atoms) != len(atoms):
        errs.append(f"原子条数从 {len(atoms)} 变成了 {len(post_atoms)}")
    if errs:
        restore()
        res["errors"] += errs
        return res
    res["written"] = True
    res["validation"] = f"原子 {len(post_atoms)} 条；{len(post_rep.errors)} 个错误，{len(post_rep.warns)} 个提醒"
    book = applied_all["roots"].setdefault(str(root), {})
    for ch in plan["changes"]:
        for gk, info in ch["songs"].items():
            e = book.setdefault(gk, {"up": [], "down": [], "applied": []})
            e[info["action"]] = sorted(set(e.get(info["action"]) or []) | set(info["songs"]))
            e.setdefault("applied", []).append(stamp)
            lever = gk.split("|")[1]
            e["after"] = {"lever": lever, "before": ch["old"].get(lever) or ch["old"].get("control"),
                          "value": ch["new"].get(lever) or ch["new"].get("control"), "status": ch["new_status"],
                          "evidence": ch["new"].get("evidence")}
    _write_atomic(applied_path(projects), json.dumps(applied_all, ensure_ascii=False, indent=1) + "\n")
    return res


# ------------------------------------------------------------------ commands
def _load_atoms(root: Path) -> dict:
    _, atoms = A.load_library(root)
    return atoms


def _switch_off_msg(project: Path) -> str:
    return (f"{project.name} 没打开原子开关（project.json 的 \"creative\": {{\"atoms\": \"on\"}}，发散层总开关也要开）："
            "原子证据只记开关打开的歌，这次什么都没写")


def cmd_sheet(a) -> int:
    project = resolve_project(a.project, a.projects)
    if project is None:
        print(f"项目不存在：{a.project}")
        return 1
    if not atoms_on(project):
        print(_switch_off_msg(project))
        return 0
    ctx = song_context(project, _load_atoms(a.root), a.take, a.card)
    text, rows, _notes = build_sheet(ctx)
    out = project / "02_brief" / SHEET_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        old = out.read_text(encoding="utf-8-sig")
        if re.sub(r"日期：\S+|\"date\": \"[^\"]*\"", "", old) == re.sub(r"日期：\S+|\"date\": \"[^\"]*\"", "", text):
            print(f"听题单没有变化：{out}")
            return 0
        arch = project / "02_brief" / "_archive" / f"atoms-listening.{_stamp()}.md"
        arch.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, arch)
        print(f"旧的听题单留在 {arch}")
    out.write_text(text, encoding="utf-8", newline="\n")
    for w in ctx["warnings"]:
        print(f"[提醒] {w}")
    n_auto = len([i for i in ((_audit_atoms(ctx) or {}).get("items") or []) if isinstance(i, dict)])
    print(f"已写入 {out}：{len(rows)} 道听题，{n_auto} 条自动核对（take {ctx['take']}）")
    return 0


def cmd_add(a) -> int:
    project = resolve_project(a.project, a.projects)
    if project is None:
        print(f"项目不存在：{a.project}")
        return 1
    if not atoms_on(project):
        print(_switch_off_msg(project))
        return 0
    if not a.projects and project.parent.resolve() != projects_dir().resolve():
        a.projects = str(project.parent)   # a song outside the workspace keeps its log next to its own folder (like _ledger.jsonl)
    atoms = _load_atoms(a.root)
    sheet_path = project / "02_brief" / SHEET_NAME
    meta, cells, probs = None, {}, []
    take = a.take
    if not a.answers and sheet_path.exists():
        meta, cells = parse_sheet(sheet_path.read_text(encoding="utf-8-sig"))
        if meta and meta.get("project") not in (None, project.name):
            print(f"听题单是 {meta.get('project')} 的，不是 {project.name} 的：没记")
            return 1
        if meta and take and take_id(take) != meta.get("take"):
            probs.append(f"听题单问的是 take {meta.get('take')}，你指定的是 {take_id(take)}：按 {take_id(take)} 记")
        take = take or (meta or {}).get("take")
    ctx = song_context(project, atoms, take, a.card)
    rows_meta = {r["atom"]: r for r in (meta or {}).get("rows") or [] if isinstance(r, dict) and r.get("atom")}
    if a.answers:
        pairs, p2 = parse_answers_arg(a.answers)
        probs += p2
    else:
        pairs = list(cells.items())
        if not sheet_path.exists():
            print(f"没有听题单 {sheet_path}，也没有 --answers：只记自动核对的结果")
    new, unanswered = [], 0
    used = set(ctx["used"])
    for aid, raw in pairs:
        if aid not in atoms:
            probs.append(f"原子库没有 {aid!r}：没记")
            continue
        if aid not in used and aid not in rows_meta:
            probs.append(f"{aid} 不在这首的配方或段落矩阵里：没记")
            continue
        res, answered = parse_answer(raw)
        if not answered:
            unanswered += 1
            continue
        if res == "?":
            probs.append(f"{aid} 的回答 {raw!r} 看不懂（写 A、B、C，或 听到了、弱、没有）：没记")
            continue
        wf = rows_meta.get(aid) or written_form(aid, ctx)
        ch = wf.get("channel") if wf.get("channel") in CHANNELS else "style"
        new.append(_obs(ctx, aid, wf.get("phrase") or "", ch, res, "listen"))
    auto, p3 = ([], []) if a.no_audit else audit_observations(ctx)
    probs += p3
    new += auto
    for w in ctx["warnings"]:
        print(f"[提醒] {w}")
    if not new:
        print("没有可记的结果" + (f"（{unanswered} 道题还没填）" if unanswered else ""))
        for p in probs:
            print(f"[问题] {p}")
        return 1 if probs else 0
    added, replaced = record(new, a.projects)
    for o in new:
        how = f"{CHANNEL_ZH.get(o['channel'], o['channel'])}" + (f"·{CHANNEL_ZH.get(o.get('via'), o.get('via'))}" if o.get("via") else "")
        form = f"“{o['phrase']}”" if o["phrase"] else "（卡里没写到）"
        print(f"记下 {o['atom']}：{RESULT_ZH[o['result']]}　{how} {form}　{'听题' if o['source'] == 'listen' else '自动核对'}")
    print(f"共 {len(new)} 条（新增 {added}，替换 {replaced}）→ {log_path(a.projects)}；项目 {project.name}，take {ctx['take']}"
          + (f"；{unanswered} 道题没填，没记" if unanswered else ""))
    if a.projects and Path(a.projects).resolve() != projects_dir().resolve():
        print(f"看统计、回写时加 --projects {a.projects}（这个日志不在默认的 {projects_dir()}）")
    for p in probs:
        print(f"[问题] {p}")
    return 1 if probs else 0


ACTION_ZH = {"up": "够数：升一级", "down": "够数：降一级，写法挪到最后", "conflict": "结果矛盾：不改", "wait": "还不够数",
             "done": "已经按这些歌改过", "noop": "已经是这样，不用改", "record": "只记录（这个通道不改 control）",
             "rejected": "status 是 rejected：不改", "unknown": "原子库没有：不改"}


def _group_json(g: dict) -> dict:
    return {"atom": g["atom"], "channel": g["channel"], "lever": g["lever"], "form": g["form"],
            "heard": sorted(g["heard"]), "weak": sorted(g["weak"]), "absent": sorted(g["absent"]),
            "projects": sorted(g["projects"]), "observations": g["n"], "sources": sorted(g["sources"]), "action": g["action"]}


def _change_json(ch: dict) -> dict:
    return {k: ch[k] for k in ("atom", "file", "old", "new", "old_status", "new_status", "reasons", "mixed")}


def cmd_show(a) -> int:
    res = apply_changes(a.projects, a.root, write=False)
    groups = [g for g in res["groups"].values() if not a.atom or g["atom"] == a.atom]
    changes = [c for c in res["changes"] if not a.atom or c["atom"] == a.atom]
    if a.json:
        print(json.dumps({"log": str(log_path(a.projects)), "songs_needed": SONGS_NEEDED,
                          "groups": [_group_json(g) for g in sorted(groups, key=lambda g: (g["atom"], g["channel"], g["form"]))],
                          "changes": [_change_json(c) for c in changes],
                          "log_problems": res["log_problems"]}, ensure_ascii=False, indent=1))
        return 0
    for p in res["log_problems"]:
        print(f"[问题] {p}")
    if not groups:
        print(f"{log_path(a.projects)} 里没有" + (f" {a.atom} 的" if a.atom else "") + "记录")
        return 0
    _, atoms = A.load_library(Path(a.root).resolve())
    songs = {s for g in groups for k in RESULTS for s in g[k]}
    print(f"原子证据（{log_path(a.projects)}）：{len(songs)} 首歌，{sum(g['n'] for g in groups)} 条记录；"
          f"按不同的歌计数，够 {SONGS_NEEDED} 首才改原子库")
    cur = None
    for g in sorted(groups, key=lambda g: (g["atom"], g["channel"], g["form"])):
        if g["atom"] != cur:
            cur = g["atom"]
            at = atoms.get(cur) or {}
            s = at.get("suno") or {}
            tc = f"，tag_control {s['tag_control']}" if s.get("tag_control") else ""
            print(f"\n{cur} {at.get('name', '（原子库没有）')}　control {s.get('control', '—')}{tc}，evidence {s.get('evidence', '—')}，"
                  f"status {at.get('status', '—')}")
        form = f"“{g['form']}”" if g["form"] else "（卡里没写到）"
        cnt = "　".join(f"{RESULT_ZH[k]} {len(g[k])} 首" + (f"（{'、'.join(sorted(g[k]))}）" if g[k] else "") for k in RESULTS)
        print(f"  {CHANNEL_ZH.get(g['channel'], g['channel'])} {form}：{cnt}　→ {ACTION_ZH.get(g['action'], g['action'])}")
    if changes:
        print("\napply 会做：")
        for c in changes:
            print("  " + describe_change(c))
    for g in res["conflicts"]:
        if not a.atom or g["atom"] == a.atom:
            print(f"结果矛盾：{g['atom']} “{g['form']}” 听到了 {len(g['heard'])} 首、没有 {len(g['absent'])} 首，不改")
    return 0


def cmd_apply(a) -> int:
    res = apply_changes(a.projects, a.root, write=a.write)
    for p in res["log_problems"] + res["notes"]:
        print(f"[问题] {p}")
    for g in res["conflicts"]:
        print(f"结果矛盾：{g['atom']} 写法“{g['form']}”听到了 {len(g['heard'])} 首（{'、'.join(sorted(g['heard']))}）、"
              f"没有 {len(g['absent'])} 首（{'、'.join(sorted(g['absent']))}）：不改")
    for g in res["skipped"]:
        print(f"跳过：{g['atom']} 的 status 是 rejected")
    if not res["changes"]:
        print(f"原子库不用改（{res['root']}）")
        return 0
    print(("要改" if not a.write else "改动") + f" {len(res['changes'])} 条原子（{res['root']}）：")
    for c in res["changes"]:
        print("  " + describe_change(c))
        for r in c["reasons"]:
            print(f"      {r}")
    if not a.write:
        print("这只是计划。确认后加 --write：先备份要改的原子文件，只改这些原子的 suno 行和 status 行，改完校验原子库")
        return 0
    for b in res["backups"]:
        print(f"备份：{b}")
    if res["errors"]:
        for e in res["errors"]:
            print(f"[ERROR] {e}")
        print("已经用备份还原，原子库没有变" if res["restored"] else "")
        return 1
    print(f"已写入；校验：{res['validation']}；用过的歌记在 {applied_path(a.projects)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="sp.py atoms evidence", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp) -> None:
        sp.add_argument("--projects", type=Path, help="项目总目录（默认 <SUNO_ROOT>/projects）")
        sp.add_argument("--root", type=Path, default=A.DEFAULT_ROOT, help="原子库目录（默认 references/atoms）")

    s = sub.add_parser("sheet", help="写 02_brief/atoms-listening.md 听题单")
    s.add_argument("project")
    s.add_argument("--take")
    s.add_argument("--card", help="输入卡（默认 03_suno_inputs/suno-input.md；A 档 suno-input-A.md）")
    common(s)
    s = sub.add_parser("add", help="记下听题回答和 audit.json 的自动核对")
    s.add_argument("project")
    s.add_argument("--take")
    s.add_argument("--card")
    s.add_argument("--answers", help='"原子=A,原子=C"；不写就读填好的听题单')
    s.add_argument("--no-audit", action="store_true", help="不记 audit.json 的自动核对")
    common(s)
    s = sub.add_parser("show", help="按原子和写法统计")
    s.add_argument("atom", nargs="?")
    s.add_argument("--json", action="store_true")
    common(s)
    s = sub.add_parser("apply", help="按设计稿 4.8 回写原子库（不加 --write 只打印计划）")
    s.add_argument("--write", action="store_true")
    common(s)
    a = p.parse_args(argv)
    a.root = Path(a.root).resolve()
    try:
        return {"sheet": cmd_sheet, "add": cmd_add, "show": cmd_show, "apply": cmd_apply}[a.cmd](a)
    except EvidenceError as e:
        print(f"[ERROR] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
