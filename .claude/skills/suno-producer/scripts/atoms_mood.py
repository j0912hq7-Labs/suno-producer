"""sp.py atoms mood：从一种情绪找到十个维度里能把它做出来的原子（2026-12-22）。

  sp.py atoms mood                     列出全部情绪族
  sp.py atoms mood 忧伤                 这一族的三栏：core（最直接）、twist（少见但说得通）、avoid（会冲掉它的）
  sp.py atoms mood "3am mood"          词表（lexicon-mood.yaml）里的词，先换成它所属的族
  sp.py atoms mood 夜 --context city-pop   再标出每条在这个流派里有多常见；--dim H 只看一维；--json 给脚本用

数据在 references/atoms/mood-map.yaml。它是找原子的入口，不是配方：挑两三条就够，其余交给段落矩阵。全部是待确认假设。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

GROUPS = {"core": "最直接", "twist": "少见但说得通", "avoid": "会冲掉它的（要用先想清楚）"}

STOP = {"the", "and", "with", "but", "mood", "feel", "feeling", "vibe", "very", "song", "energy"}


def load_map(root: Path) -> dict:
    p = root / "mood-map.yaml"
    if not p.exists():
        return {}
    d = yaml.safe_load(p.read_text(encoding="utf-8-sig")) or {}
    return d.get("families") or {} if isinstance(d, dict) else {}


def load_aliases(root: Path) -> dict:
    """口语说法 → 族（mood-map.yaml 的 aliases）。"""
    p = root / "mood-map.yaml"
    d = yaml.safe_load(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
    return {str(w).lower(): f for f, ws in ((d or {}).get("aliases") or {}).items() for w in ws or []}


def load_words(root: Path) -> list[dict]:
    p = root / "lexicon-mood.yaml"
    d = yaml.safe_load(p.read_text(encoding="utf-8-sig")) if p.exists() else []
    return [e for e in d or [] if isinstance(e, dict) and e.get("word")]


def resolve(name: str, fams: dict, words: list[dict], aliases: dict | None = None) -> tuple[str | None, dict | None]:
    """(族, 词条)。先认族名，再认词表里的英文词或中文名，最后按包含关系找。"""
    q = name.strip().lower()
    if q in fams:
        return q, None
    aliases = aliases or {}
    if aliases.get(q) in fams:
        return aliases[q], None
    for test in (lambda e: q in (str(e["word"]).lower(), str(e.get("zh", "")).lower()),
                 lambda e: bool(q) and (q in str(e["word"]).lower() or q in str(e.get("zh", "")).lower())):
        for e in words:
            if test(e) and e.get("family") in fams:
                return e["family"], e
    # 整句没对上：句子里含族名（“深夜开车”含“夜”），或含词表里的词（长的优先），或有一个词相同（“3am drive”和“3am mood”）
    for f in sorted(fams, key=len, reverse=True):
        if f in q:
            return f, None
    hit = [w for w, f in aliases.items() if f in fams and (re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", q) if w.isascii() else w in q)]
    if hit:
        return aliases[max(hit, key=len)], None
    toks = {w for w in re.findall(r"[a-z0-9']+", q) if len(w) > 2 and w not in STOP}
    best = None
    for e in words:
        if e.get("family") not in fams:
            continue
        w, zh = str(e["word"]).lower(), str(e.get("zh", ""))
        ws = set(re.findall(r"[a-z0-9']+", w))
        score = 100 + len(w) if ws and ws <= toks else 50 + len(zh) if len(zh) > 1 and zh in q else len(max(ws & toks, key=len)) if ws & toks else 0
        if score and (best is None or score > best[0]):
            best = (score, e)
    return (best[1]["family"], best[1]) if best else (None, None)


def validate_map(root: Path, atoms: dict, rep, strict: bool) -> None:
    """atoms check 调用。没有这张表不算错（只有正式库和它的副本才带）。"""
    if not (root / "mood-map.yaml").exists():
        return
    fams, words = load_map(root), load_words(root)
    if not fams:
        rep.err("mood-map.yaml", "应当有 families:")
        return
    for w, f in load_aliases(root).items():
        if f not in fams:
            rep.err("mood-map.yaml", f"aliases 指向不存在的族：{w} → {f}")
    for f in sorted({str(e.get("family")) for e in words} - set(fams)):
        rep.warn("mood-map.yaml", f"词表里的情绪族没有对应的一节：{f}")
    for f, d in fams.items():
        seen: set[str] = set()
        for g in GROUPS:
            items = (d or {}).get(g)
            if not isinstance(items, list) or not items:
                rep.err(f"mood-map.yaml {f}", f"缺 {g}")
                continue
            for r in items:
                if r not in atoms:
                    (rep.err if strict else rep.warn)(f"mood-map.yaml {f}", f"{g} 指向不存在的原子 {r}")
                if r in seen:
                    rep.err(f"mood-map.yaml {f}", f"同一条原子写了两次：{r}")
                seen.add(r)
        dims = {r[0] for g in ("core", "twist") for r in (d or {}).get(g) or []}
        if len(dims) < 4:
            rep.warn(f"mood-map.yaml {f}", f"只动了 {len(dims)} 个维度")


def main(argv: list[str], root: Path, atoms: dict) -> int:
    ap = argparse.ArgumentParser(prog="sp.py atoms mood", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="?")
    ap.add_argument("--context", help="流派语境 id：标出每条在这里的典型度")
    ap.add_argument("--dim", help="只看这一维（H M R T X F E V P L）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    fams, words = load_map(root), load_words(root)
    if not fams:
        print(f"没有情绪对照表：{root / 'mood-map.yaml'}", file=sys.stderr)
        return 1
    if not a.name:
        for f in fams:
            ex = [str(e["word"]) for e in words if e.get("family") == f][:4]
            print(f"  {f}  例：{'、'.join(ex) or '—'}")
        return 0
    fam, word = resolve(a.name, fams, words, load_aliases(root))
    if not fam:
        print(f"没找到这种情绪：{a.name}。可用的族：{'、'.join(fams)}", file=sys.stderr)
        return 1
    out = {"family": fam, "word": word and word["word"]}
    for g in GROUPS:
        rows = []
        for i in (fams[fam] or {}).get(g) or []:
            at = atoms.get(i)
            if not at or (a.dim and i[0] != a.dim.upper()):
                continue
            s = at.get("suno") or {}
            row = {"id": i, "name": at.get("name"), "text": (s.get("text") or [None])[0], "control": s.get("control"), "default_off": bool(at.get("default_off"))}
            if a.context:
                row["typ"] = float((at.get("seen_in") or {}).get(a.context) or 0)
            rows.append(row)
        out[g] = rows
    if word:
        out["links"] = [i for i in word.get("links") or [] if i in atoms]
        out["word_note"] = word.get("avoid")
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    print(f"{fam}" + (f"（{word['word']}，{word.get('zh', '')}）" if word else ""))
    if out.get("word_note"):
        print(f"  注意：{out['word_note']}")
    for g, zh in GROUPS.items():
        print(f"{g}：{zh}")
        for r in out[g]:
            extra = f" typ={r['typ']:.1f}" if "typ" in r else ""
            print(f"  {r['id']:<36} {r['name']}  [{r['control']}{extra}{'，默认不用' if r['default_off'] else ''}]  {r['text'] or '—'}")
    if out.get("links"):
        print("词表另外指向：" + "，".join(out["links"]))
    return 0
