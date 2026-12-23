"""sp.py listen: let Suno's own listening agent (MCP audio-listen) check a take against its card.

Claude cannot hear audio. The official Suno MCP has `audio-listen` (0 credits, 200 questions a day):
Suno's music agent listens to a clip and answers in text, ending with a JSON block when asked.
This module does the local half, stdlib + PyYAML only (Iron Rule 15):

  sp.py listen ask <song> [--take r1-1 ...]
      Build one question per take from 02_brief/atoms-matrix.yaml (what the card asked for, where)
      plus the user's taste fields. Writes 01_analysis/listen/questions.json and prints it.
      Claude then calls MCP audio-listen(id=clip_id, question=...) and audio-listen-wait.

  sp.py listen add <song> --take r1-1 --answer-file <file>   (file = audio-listen-wait JSON or plain answer text)
      Parse the answer's JSON block, compare it with the card and data/listen-taste.yaml,
      write 01_analysis/listen/<take>.json and refresh 01_analysis/listen-report.md.

  sp.py listen report <song>
      Rewrite listen-report.md from the saved takes and print it.

The agent's answer is an AI judgement, not a measurement: tempo and key still come from `sp.py audit`
on the official WAV, and "does it sound good" is still the user's question (Iron Rule 4). What this
removes is the checklist work: a take that dropped the signature sound or ignored a section cue is
caught before the user spends a listen on it.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import yaml  # noqa: E402

from common import now_iso, read_json, resolve_project, utf8_stdio, write_json  # noqa: E402

TASTE_FILE = Path(__file__).resolve().parent / "data" / "listen-taste.yaml"
# Dimensions the agent can hear. Harmony (H) and lyric craft (L) are not asked: the agent's chord/lyric
# judgement is unreliable and those atoms are checked elsewhere (chords, lint-lyrics).
ASK_DIMS = ("F", "T", "R", "V", "P", "E", "M", "X")
SKIP_IDS = {"V.part.tenor", "V.part.baritone",       # asked through vocal_register instead
            "R.tempo.relaxed-80-100"}                # tempo comes from the bpm field and sp.py audit
Q_LIMIT = 2000                                         # audio-listen question cap
MAX_ITEMS = 16
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)

# Decoys: plausible items the card did NOT ask for. The agent is never told what the card wants (a leading
# question made it "hear" a guitar it had just said was a piano, 2026-12-08); a decoy answered "heard"
# measures yes-bias. Picked so they never overlap the card's own atoms (see DECOY_CLASH).
DECOYS = [
    ("decoy.piano", "acoustic or electric piano / Rhodes as a main instrument"),
    ("decoy.acoustic-guitar", "strummed acoustic guitar"),
    ("decoy.strings", "orchestral string section"),
    ("decoy.live-drums", "live acoustic drum kit"),
    ("decoy.sax", "saxophone or brass"),
    ("decoy.female-vox", "female lead or female backing vocal"),
    ("decoy.synth-lead", "bright synth lead melody"),
]
DECOY_CLASH = {"decoy.piano": ("T.inst.piano", "T.inst.rhodes", "T.inst.electric-piano"),
               "decoy.acoustic-guitar": ("T.inst.acoustic-guitar",), "decoy.strings": ("T.inst.string-section", "T.inst.strings"),
               "decoy.live-drums": ("T.kit.live", "R.kit.live-drums"), "decoy.sax": ("T.inst.sax", "T.inst.brass"),
               "decoy.female-vox": ("V.part.female", "V.part.duet"), "decoy.synth-lead": ("T.inst.synth-lead",)}
N_DECOYS = 3
NEUTRAL = {   # neutral wording: describe the thing, never "the card expects"
    "F.open.hook-first": "the very first sound is the sung chorus/hook (instrumental intro under 2 seconds)",
    "E.contour.late-bloom": "the arrangement stays restrained and only fully opens up in the last chorus",
    "M.range.tessitura-climb": "the lead melody sits higher in each later chorus than in the previous one",
    "M.hook.title-line": "the chorus ends its lines on one short repeated title phrase",
    "V.flow.rhyme-count-ramp": "a rapped verse that gets denser toward its end with chained end rhymes",
}

DELIVERY_OF = {"V.flow.half-sung": "melodic rap", "V.flow.rap-vocal": "rap", "V.flow.talk-rap": "rap"}


# ----------------------------------------------------------------------------- card side

def load_taste() -> dict:
    try:
        return yaml.safe_load(TASTE_FILE.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def section_labels(sections: list[dict]) -> list[str]:
    names = [str(s.get("name") or f"Section {i + 1}") for i, s in enumerate(sections)]
    count: dict[str, int] = {}
    total = {n: names.count(n) for n in names}
    labels = []
    for i, n in enumerate(names):
        count[n] = count.get(n, 0) + 1
        lab = f"{n} {count[n]}" if total[n] > 1 else n
        if i == 0:
            lab += " (opening)"
        elif n.lower().startswith("chorus") and count[n] == total[n] and total[n] > 1:
            lab += " (final)"
        labels.append(lab)
    return labels


def compress(nums: list[int]) -> str:
    """[2,3,4,5,7,9] -> '2-5,7,9'"""
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ",".join(out)


def load_card(project: Path) -> dict:
    """Resolve the matrix into: checklist items, expected delivery per section, tempo, signature."""
    import atoms as atoms_mod
    import atoms_matrix as am

    raw, mpath, errs = am.load_matrix(project)
    if raw is None:
        raise SystemExit(f"⛔ 没有可用的段落矩阵（{mpath}）{'；'.join(errs)}。listen 目前只支持原子流程的歌。")
    _, atoms = atoms_mod.load_library()
    recipe, _ = am.load_recipe(project)
    m, errors, _ = am.normalize(raw, recipe, atoms)
    if errors:
        raise SystemExit("⛔ 段落矩阵有错误，先修好再问：\n  " + "\n  ".join(errors))
    sections = m.get("sections") or []
    labels = section_labels(sections)
    phrases = raw.get("phrases") or {}
    glob = set(m.get("global") or [])
    signature = m.get("returns")

    where: dict[str, list[int]] = {}
    for n, s in enumerate(sections, 1):
        for aid in s.get("active") or []:
            where.setdefault(aid, []).append(n)

    items = []
    order = list(dict.fromkeys(list(m.get("global") or []) + [a for s in sections for a in (s.get("active") or [])]))
    for aid in order:
        if aid in SKIP_IDS or aid.split(".")[0] not in ASK_DIMS or aid in DELIVERY_OF:
            continue
        a = atoms.get(aid) or {}
        text = NEUTRAL.get(aid) or phrases.get(aid)
        if not text:
            st = ((a.get("suno") or {}).get("text") or [])
            text = st[0] if st else None
        if not text:
            continue
        if aid not in NEUTRAL:
            text = re.sub(r"\s+(in|on|during) the (first|second|third|final|last) (verse|chorus|bridge)\b", "", text)
        secs = where.get(aid) or []
        whole = aid in glob or len(secs) == len(sections)
        items.append({
            "key": aid, "name": a.get("name") or aid, "listen_for": text,
            "expected_where": "all" if whole else compress(secs),
            "signature": aid == signature,
        })
    # keep the signature and section-scoped items first when trimming
    items.sort(key=lambda x: (not x["signature"], x["expected_where"] == "all"))
    items = items[:MAX_ITEMS]

    delivery = {}
    for n, s in enumerate(sections, 1):
        flows = [DELIVERY_OF[a] for a in (s.get("active") or []) if a in DELIVERY_OF]
        delivery[str(n)] = flows[-1] if flows else "sung"

    used = set(order)
    decoys = [{"key": k, "listen_for": t} for k, t in DECOYS
              if not any(c in used for c in DECOY_CLASH.get(k, ()))][:N_DECOYS]

    return {
        "decoys": decoys,
        "matrix": str(mpath), "tempo": m.get("tempo"), "key": m.get("key"), "mode": m.get("mode"),
        "signature": signature, "items": items, "sections": labels, "delivery": delivery,
        "voice": "male tenor" if "V.part.tenor" in glob else ("male baritone" if "V.part.baritone" in glob else None),
    }


def build_question(card: dict) -> str:
    """Blind question under the 2000-character cap: card items and decoys mixed in a fixed shuffled order,
    nothing says which are expected. Trims 'all' card items from the end if too long."""
    import random
    items = list(card["items"])
    while True:
        pool = [(i["key"], i["listen_for"]) for i in items] + [(d["key"], d["listen_for"]) for d in card["decoys"]]
        random.Random(len(pool)).shuffle(pool)               # deterministic: ask and add rebuild the same order
        lines = [
            "Describe what you actually hear in this song. Do not assume; say no when unsure.",
            "Sections: " + "; ".join(f"{i} {lab}" for i, lab in enumerate(card["sections"], 1)) + ".",
            "A) For each item: clearly present or not, and in which section numbers:",
        ]
        lines += [f"[{k}] {t}" for k, t in pool]
        lines += [
            "B) Lead vocal delivery in each section: sung, melodic rap, rap or spoken.",
            "C) List every instrument you hear. Rate 0-10: rasp, breathiness, twang, AI vocal artifacts, "
            "chorus hummability; final chorus lifts?; production flaws; bpm; key.",
            "End with one fenced json block:",
            '{"checklist":{"<key>":{"heard":true,"where":[1]}},"delivery":{"1":"sung"},"vocal_register":"",'
            '"vocal_timbre":"","rasp":0,"breathiness":0,"twang_brightness":0,"ai_vocal_artifacts":0,'
            '"chorus_hook_strength":0,"final_chorus_lift":true,"instruments":[],"flaws":[],"bpm":0,"key":""}',
        ]
        q = "\n".join(lines)
        if len(q) <= Q_LIMIT or len(items) <= 3:
            card["asked"] = [it["key"] for it in items]
            return q
        drop = next((i for i in range(len(items) - 1, -1, -1) if items[i]["expected_where"] == "all"
                     and not items[i]["signature"]), len(items) - 1)
        items.pop(drop)


def read_takes(project: Path) -> list[dict]:
    for p in (project / "04_takes" / "takes.csv", project / "takes.csv"):
        if p.exists():
            with p.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            out = []
            for r in rows:
                mm = UUID_RE.search(r.get("suno_clip_id_or_url") or "")
                if r.get("take_id") and mm:
                    out.append({"take_id": r["take_id"], "clip_id": mm.group(0).lower()})
            return out
    return []


# ----------------------------------------------------------------------------- answer side

def extract_json(text: str) -> dict | None:
    """The JSON block the agent appends; the closing fence is sometimes missing."""
    starts = [m.end() for m in re.finditer(r"```json", text)]
    cands = [text.find("{", s) for s in starts] or []
    cands += [i for i in (text.rfind('{"'),) if i >= 0]
    for start in [c for c in cands if c >= 0]:
        depth, in_str, esc = 0, False, False
        for j in range(start, len(text)):
            ch = text[j]
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:j + 1])
                    except json.JSONDecodeError:
                        break
        else:                                        # ran off the end: braces left open (seen 2026-12-08)
            body = re.sub(r"[`\s,]*$", "", text[start:].split("```")[0])
            for extra in range(1, 4):
                try:
                    return json.loads(body + "}" * extra)
                except json.JSONDecodeError:
                    continue
    return None


def lift_misplaced(ans: dict) -> dict:
    """The agent sometimes leaves the checklist object open, so top-level fields end up inside it."""
    cl = ans.get("checklist")
    if isinstance(cl, dict):
        for k in [k for k in cl if not re.match(r"^[A-Z]\.|^decoy\.", k)]:
            ans.setdefault(k, cl.pop(k))
    return ans


def read_answer(path: str) -> tuple[str, dict]:
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8-sig")
    meta: dict = {}
    try:
        doc = json.loads(raw)
        if isinstance(doc, dict) and "answer" in doc:
            meta = {k: doc.get(k) for k in ("id", "audio_id", "status", "created_at", "source")}
            return str(doc.get("answer") or ""), meta
    except json.JSONDecodeError:
        pass
    return raw, meta


def merge_answers(answers: list[dict]) -> tuple[dict, list[str]]:
    """Majority vote over repeated asks (the agent's answers vary run to run). Ties become unknown."""
    if len(answers) == 1:
        return answers[0], []
    import statistics
    merged: dict = {"checklist": {}, "delivery": {}}
    split: list[str] = []
    keys = {k for a in answers for k in (a.get("checklist") or {})}
    for k in sorted(keys):
        votes = []
        for a in answers:
            g = (a.get("checklist") or {}).get(k)
            h = g.get("heard") if isinstance(g, dict) else g
            if isinstance(h, bool):
                votes.append(h)
        yes, no = votes.count(True), votes.count(False)
        heard = True if yes > no else (False if no > yes else None)
        if yes and no:
            split.append(k)
        where = sorted({w for a in answers for w in (((a.get("checklist") or {}).get(k) or {}).get("where") or [])
                        if isinstance(((a.get("checklist") or {}).get(k)), dict)}, key=str)
        merged["checklist"][k] = {"heard": heard, "where": where, "votes": f"{yes}/{len(votes)}"}
    secs = {k for a in answers for k in (a.get("delivery") or {})}
    for k in secs:
        vals = [norm_delivery((a.get("delivery") or {}).get(k)) for a in answers if (a.get("delivery") or {}).get(k)]
        top = max(set(vals), key=vals.count) if vals else None
        merged["delivery"][k] = top if vals.count(top) * 2 > len(vals) else "/".join(sorted(set(vals)))
    for f in ("rasp", "breathiness", "twang_brightness", "ai_vocal_artifacts", "chorus_hook_strength", "bpm"):
        nums = [x for x in (_num(a.get(f)) for a in answers) if x is not None]
        if nums:
            merged[f] = statistics.median(nums)
    lifts = [a.get("final_chorus_lift") for a in answers if isinstance(a.get("final_chorus_lift"), bool)]
    if lifts:
        merged["final_chorus_lift"] = None if lifts.count(True) * 2 == len(lifts) else lifts.count(True) * 2 > len(lifts)
    for f in ("instruments", "flaws"):
        merged[f] = list(dict.fromkeys(x for a in answers for x in (a.get(f) or [])))
    merged["key"] = " / ".join(dict.fromkeys(str(a.get("key")) for a in answers if a.get("key")))
    return merged, split


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def norm_delivery(s) -> str:
    s = str(s or "").lower()
    if ("spoken" in s or "talk" in s) and ("sung" in s or "sing" in s):
        return "melodic rap"
    if "melodic" in s or "sing-rap" in s or "half" in s or "sing rap" in s:
        return "melodic rap"
    if "spoken" in s or "talk" in s:
        return "spoken"
    if "rap" in s:
        return "rap"
    return "sung" if "sung" in s or "sing" in s else s


def compare(card: dict, ans: dict, taste: dict) -> dict:
    checks, fails, warns = [], [], []
    cl = ans.get("checklist") or {}
    missing: list[str] = []
    asked = set(card.get("asked") or [i["key"] for i in card["items"]])
    labels = card["sections"]
    for it in [i for i in card["items"] if i["key"] in asked]:
        got = cl.get(it["key"])
        heard = got.get("heard") if isinstance(got, dict) else (got if isinstance(got, bool) else None)
        where = got.get("where") if isinstance(got, dict) else None
        votes = got.get("votes") if isinstance(got, dict) else None
        checks.append({"key": it["key"], "name": it["name"], "expected_where": it["expected_where"],
                       "heard": heard, "where": where, "signature": it["signature"], "votes": votes})
        if heard is False:
            vt = f"，{votes} 次说有" if votes else ""
            msg = f"没听到：{it['name']}（{it['key']}，卡里要段 {it['expected_where']}{vt}）"
            (fails if it["signature"] else warns).append(("签名声音丢了：" if it["signature"] else "") + msg)
        elif heard is None:
            missing.append(it["key"])

    if missing:
        warns.append(f"agent 没回答 {len(missing)} 项：{', '.join(missing)}")

    # delivery per section, keyed by section number ("1", "2", ...); labels are accepted too
    deliv: dict[str, str] = {}
    for k, v in (ans.get("delivery") or {}).items():
        kk = str(k).strip()
        if not kk.isdigit():
            kk = next((str(i) for i, lab in enumerate(labels, 1) if norm_key(lab).startswith(norm_key(kk))), kk)
        deliv[kk] = norm_delivery(v)
    dchecks = []
    for num, want in card["delivery"].items():
        lab = labels[int(num) - 1]
        got = deliv.get(num)
        ok = None if got is None else (got == want or (want == "sung" and got in ("sung", "melodic rap")))
        dchecks.append({"section": f"{num} {lab}", "expected": want, "heard": got, "ok": ok})
        if ok is False and want != "sung":
            warns.append(f"{num} {lab} 应是 {want}，听到的是 {got}")
        if ok is False and want == "sung" and got in ("spoken", "rap"):
            warns.append(f"{num} {lab} 应该唱，听到的是 {got}")

    decoy_hits = []
    for d in card.get("decoys") or []:
        got = cl.get(d["key"])
        if (got.get("heard") if isinstance(got, dict) else got) is True:
            decoy_hits.append(d["listen_for"])
    if decoy_hits:
        warns.append("卡里没有、却听到了：" + "；".join(decoy_hits) +
                     ("（2 项以上：回答偏向说有，照做率不可信）" if len(decoy_hits) >= 2
                      else "（多半是 Suno 自己加的；也可能是 agent 说错，多问一次看投票）"))

    heard_n = sum(1 for c in checks if c["heard"] is True)
    asked_n = sum(1 for c in checks if c["heard"] is not None)
    d_ok = sum(1 for d in dchecks if d["ok"] is True)
    d_n = sum(1 for d in dchecks if d["ok"] is not None)
    total_ok, total_n = heard_n + d_ok, asked_n + d_n
    compliance = round(total_ok / total_n, 3) if total_n else None

    taste_hits = []
    for field, lim, kind, label in (("rasp", taste.get("rasp_max"), "max", "沙哑"),
                                    ("breathiness", taste.get("breathiness_max"), "max", "气声"),
                                    ("ai_vocal_artifacts", taste.get("ai_vocal_artifacts_max"), "max", "人声 AI 味"),
                                    ("chorus_hook_strength", taste.get("chorus_hook_min"), "min", "副歌可哼度")):
        v = _num(ans.get(field))
        if v is None or lim is None:
            continue
        if (kind == "max" and v > lim) or (kind == "min" and v < lim):
            taste_hits.append(f"{label} {v:g}（口味线 {'≤' if kind == 'max' else '≥'}{lim}）")
    if ans.get("final_chorus_lift") is False and any(i["key"] == "E.contour.late-bloom" for i in card["items"]):
        taste_hits.append("最后一遍副歌没有抬起来")
    warns += taste_hits

    tempo_note = None
    bpm, want = _num(ans.get("bpm")), card.get("tempo")
    if bpm and want:
        tol = float(taste.get("tempo_tolerance_bpm", 4))
        if min(abs(bpm - want), abs(bpm * 2 - want), abs(bpm / 2 - want)) > tol:
            tempo_note = f"agent 测到 {bpm:g} BPM，卡写 {want}"
            warns.append(tempo_note + "（以 sp.py audit 实测为准）")

    cmin = float(taste.get("compliance_min", 0.8))
    if len(decoy_hits) >= 2:
        verdict = "UNRELIABLE"
    elif fails:
        verdict = "CUT"
    elif compliance is not None and compliance < cmin:
        verdict = "CHECK"
    elif taste_hits:
        verdict = "CHECK"
    else:
        verdict = "PASS"
    hook = _num(ans.get("chorus_hook_strength")) or 0
    rank = round((compliance or 0) * 100 + hook * 3 - 25 * len(fails) - 8 * len(taste_hits), 1)
    return {"verdict": verdict, "rank_score": rank, "compliance": compliance,
            "compliance_detail": f"{total_ok}/{total_n}", "decoy_hits": decoy_hits, "fails": fails, "warns": warns,
            "checks": checks, "delivery": dchecks, "taste": taste_hits,
            "flaws": ans.get("flaws") or [], "instruments": ans.get("instruments") or [],
            "agent_bpm": ans.get("bpm"), "agent_key": ans.get("key")}


def norm_key(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


# ----------------------------------------------------------------------------- report

def write_report(project: Path) -> Path:
    d = project / "01_analysis" / "listen"
    rows = []
    for p in sorted(d.glob("*.json")):
        if p.name == "questions.json":
            continue
        doc = read_json(p, {}) or {}
        if "result" in doc:
            rows.append(doc)
    rows.sort(key=lambda r: -(r["result"].get("rank_score") or 0))
    out = ["# 听歌检查（Suno MCP audio-listen）", "",
           f"更新：{now_iso()}。agent 的回答是 AI 主观判断，不是测量；速度和调以 `sp.py audit` 为准，好不好听仍问用户。", "",
           "| take | 结论 | 照做率 | 排序分 | 主要问题 |", "|---|---|---|---|---|"]
    for r in rows:
        res = r["result"]
        issue = "；".join((res["fails"] + res["warns"])[:3]) or "—"
        comp = "—" if res["compliance"] is None else f"{res['compliance']:.0%}（{res['compliance_detail']}，{res.get('n_answers', 1)} 次投票）"
        out.append(f"| {r['take_id']} | {res['verdict']} | {comp} | {res['rank_score']} | {issue} |")
    for r in rows:
        res = r["result"]
        out += ["", f"## {r['take_id']}（{r.get('clip_id', '')}）", ""]
        if r.get("sections"):
            out.append("段落编号：" + "；".join(f"{i} {lab}" for i, lab in enumerate(r["sections"], 1)))
            out.append("")
        for c in res["checks"]:
            mark = {True: "✅", False: "❌", None: "？"}[c["heard"]]
            sig = "（签名）" if c["signature"] else ""
            heard_at = ", ".join(str(x) for x in (c["where"] or [])) or "—"
            vt = f"（{c['votes']} 次说有）" if c.get("votes") else ""
            out.append(f"- {mark} {c['name']}{sig}：卡要段 {c['expected_where']}；听到段 {heard_at}{vt}")
        for dd in res["delivery"]:
            mark = {True: "✅", False: "❌", None: "？"}[dd["ok"]]
            out.append(f"- {mark} {dd['section']}：要 {dd['expected']}，听到 {dd['heard'] or '—'}")
        if res["taste"]:
            out.append("- 口味：" + "；".join(res["taste"]))
        if res["flaws"]:
            out.append("- 瑕疵：" + "；".join(map(str, res["flaws"])))
        out.append(f"- agent 估计：{res.get('agent_bpm')} BPM，{res.get('agent_key')}")
    path = project / "01_analysis" / "listen-report.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


# ----------------------------------------------------------------------------- commands

def cmd_ask(a) -> int:
    proj = resolve_project(a.song)
    card = load_card(proj)
    takes = read_takes(proj)
    if a.take:
        takes = [t for t in takes if t["take_id"] in a.take]
    if a.clip:
        takes += [{"take_id": f"clip-{c[:8]}", "clip_id": c} for c in a.clip]
    if not takes:
        print("⛔ takes.csv 里没有带 clip id 的 take（或 --take 没对上）；也可以用 --clip <id>")
        return 2
    q = build_question(card)
    doc = {"generated": now_iso(), "project": proj.name, "card": card,
           "calls": [{"take_id": t["take_id"], "clip_id": t["clip_id"], "question": q} for t in takes],
           "how": "对每一条调 MCP audio-listen(id=clip_id, question=question)，再 audio-listen-wait(id)；"
                  "把返回的 JSON 存成文件，跑 sp.py listen add <歌> --take <take_id> --answer-file <文件>"}
    out = proj / "01_analysis" / "listen" / "questions.json"
    write_json(out, doc)
    dropped = [i["key"] for i in card["items"] if i["key"] not in card.get("asked", [])]
    if dropped:
        print(f"[INFO] 为守 2000 字符上限，这几项没问：{', '.join(dropped)}", file=sys.stderr)
    print(json.dumps({"out": str(out), "question_chars": len(q), "calls": doc["calls"]}, ensure_ascii=False, indent=2))
    return 0


def cmd_add(a) -> int:
    proj = resolve_project(a.song)
    card = load_card(proj)
    build_question(card)                       # sets card["asked"] the same way ask did
    text, meta = read_answer(a.answer_file)
    ans = extract_json(text)
    if ans:
        ans = lift_misplaced(ans)
    out = proj / "01_analysis" / "listen" / f"{a.take}.json"
    old = read_json(out, {}) or {}
    answers = [] if a.reset else list(old.get("answers") or [])
    if not ans:
        print("⛔ 回答里没找到 JSON 块；没记入。重新问一次，要求结尾附 JSON")
        return 2
    if meta.get("id") and any((x.get("listen") or {}).get("id") == meta["id"] for x in answers):
        print(f"这条回答（{meta['id']}）已经记过了，跳过")
        return 0
    answers.append({"listen": meta, "added": now_iso(), "answer_text": text, "answer_json": ans})
    merged, split = merge_answers([x["answer_json"] for x in answers])
    res = compare(card, merged, load_taste())
    res["n_answers"] = len(answers)
    res["split_votes"] = split
    if split:
        res["warns"].append(f"{len(answers)} 次回答意见不一：{', '.join(split)}")
    clip = (meta.get("audio_id") or old.get("clip_id")
            or next((t["clip_id"] for t in read_takes(proj) if t["take_id"] == a.take), None))
    doc = {"take_id": a.take, "clip_id": clip, "sections": card["sections"], "updated": now_iso(),
           "answers": answers, "merged": merged, "result": res}
    write_json(out, doc)
    rep = write_report(proj)
    print(f"{a.take}: {res['verdict']}  照做率 {res['compliance_detail']}  排序分 {res['rank_score']}  （{len(answers)} 次回答投票）")
    for f in res["fails"]:
        print(f"  [FAIL] {f}")
    for w in res["warns"]:
        print(f"  [WARN] {w}")
    if len(answers) < 2:
        print("  建议再问一次（同一个问题）：agent 每次回答会有出入，2–3 次投票更稳")
    print(f"✓ {out}\n✓ {rep}")
    return 0


def cmd_report(a) -> int:
    proj = resolve_project(a.song)
    rep = write_report(proj)
    print(rep.read_text(encoding="utf-8"))
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py listen", description="用 Suno MCP audio-listen 按卡逐条检查 take（0 积分）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ask", help="从段落矩阵出题，写 01_analysis/listen/questions.json")
    p.add_argument("song")
    p.add_argument("--take", nargs="*", help="只问这几条 take_id（默认 takes.csv 里全部）")
    p.add_argument("--clip", nargs="*", help="额外问的 clip id（不在 takes.csv 里的）")
    p = sub.add_parser("add", help="录入 audio-listen-wait 的回答并比对")
    p.add_argument("song")
    p.add_argument("--take", required=True)
    p.add_argument("--answer-file", required=True, help="audio-listen-wait 的 JSON，或纯文本回答；- 读标准输入")
    p.add_argument("--reset", action="store_true", help="清掉这条 take 以前记的回答（问题改过之后用）")
    p = sub.add_parser("report", help="重写并打印 listen-report.md")
    p.add_argument("song")
    a = ap.parse_args(argv)
    return {"ask": cmd_ask, "add": cmd_add, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
