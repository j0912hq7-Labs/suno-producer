"""Zero-zombie check (2026-11-17 upgrade): every file must have a role, and every role must point at real files.

The register is references/file-roles.yaml. Each entry is
    - {path: <relative path or folder ending in />, role: R|W|S|L|D|M|C, stage: ..., trigger: ..., note: ...}
Paths are relative to the root being checked. The most specific entry wins (exact file, then the longest folder).

Roles: R runs (sp.py or a hook); W read for every song; S read when its trigger holds; L reference library reached through
references/sources-boundary.md; D install files; M maintenance (upgrading the skill); C compliance (licences, notices).

    sp.py roles                 list files by role
    sp.py roles --check         exit 1 if a file has no role or an entry matches nothing (run before every release)
    sp.py roles --root DIR      check another root (default: this skill's folder; pass the repository root to check all of it)
    sp.py roles --privacy       also scan the text files for personal markers (device ids, computer names, user folders,
                                the author's workspace path, internal review folders) before shipping

"Every file has a role" is not the same as "every file is read": a folder entry covers whatever sits in it. The report
therefore prints how many files are covered only by a folder entry, and lists skill files that are covered by a folder
and are not named anywhere else in the skill (review 2026-11-17 R3). Those are listed, not failed.

Standard library plus PyYAML.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

SKILL_DIR = Path(__file__).resolve().parents[1]
REGISTER = SKILL_DIR / "references" / "file-roles.yaml"
ROLES = {"R": "运行时执行", "W": "每首必读", "S": "按条件读", "L": "参考库", "D": "部署件", "M": "维护件", "C": "合规件"}
SKIP_PARTS = {"__pycache__", ".git", ".venv", "venv", "node_modules"}
# made by the installer, the tools and the songs; git-ignored, never part of the repository
SKIP_AT_ROOT = {"tools", "projects", "_backup", "env-report.json", "studio-tools.json", "studio-tools.yaml"}
SKIP_PREFIX_AT_ROOT = (".venv-", ".models-")
SKIP_LOCAL = {(".claude", "settings.local.json"), (".claude", "privacy-patterns.txt")}
SKIP_SUFFIXES = (".pyc",)
TEXT_SUFFIXES = (".md", ".py", ".yaml", ".yml", ".json", ".txt", ".csv", ".tsv")
PRIVACY_SUFFIXES = TEXT_SUFFIXES + (".ps1", ".cmd", ".html", ".js", ".css")
# personal markers that must not ship. Add your own (names, e-mail addresses, song titles) as one regex per line in
# <workspace>/.claude/privacy-patterns.txt; that file is git-ignored, so the markers themselves are never published.
PRIVACY_PATTERNS = [r"(?i)device_?id\W{0,12}[0-9a-f]{8}\b", r"DESKTOP-[0-9A-Z]{5,}", r"C:\\Users\\(?!<)[A-Za-z0-9_.-]+\\", r"C:/Users/(?!<)[A-Za-z0-9_.-]+/",
                    r"C:\\Chrome\\",
                    r"\b[A-Za-z]:[\\/]{1,2}SUNO(?![\w-])",        # the author's own workspace folder on any drive
                    r"(?<![\w-])reviews[\\/]{1,2}\w"]             # internal review folders are not part of the repository


LOCAL_PATTERNS = SKILL_DIR.parents[1] / "privacy-patterns.txt"


def default_root() -> Path:
    """The skill folder: a workspace also holds the user's own files, which need no role."""
    return SKILL_DIR


def privacy_patterns() -> list[str]:
    try:
        extra = [s.strip() for s in LOCAL_PATTERNS.read_text(encoding="utf-8-sig").splitlines()]
    except OSError:
        extra = []
    return PRIVACY_PATTERNS + [s for s in extra if s and not s.startswith("#")]


def load_register(path: Path = REGISTER) -> list[dict]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("entries", []) if isinstance(data, dict) else data
    return [e for e in entries if isinstance(e, dict) and e.get("path")]


def _skipped(p: Path) -> bool:
    if p.parts[0] in SKIP_AT_ROOT or p.parts[0].startswith(SKIP_PREFIX_AT_ROOT) or p.parts in SKIP_LOCAL:
        return True
    return bool(SKIP_PARTS & set(p.parts)) or p.name.endswith(SKIP_SUFFIXES) or ".bak-" in p.name


def files_under(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and not _skipped(p.relative_to(root)))


def match(rel: str, entries: list[dict], prefix: str) -> dict | None:
    """Most specific entry for one file. `prefix` maps register paths (written relative to the repository) onto `root`."""
    best, best_len = None, -1
    for e in entries:
        p = e["path"]
        if prefix:
            if not p.startswith(prefix):
                continue
            p = p[len(prefix):]
        if p.endswith("/"):
            if rel.startswith(p) and len(p) > best_len:
                best, best_len = e, len(p)
        elif rel == p:
            return e
    return best


def audit(root: Path, entries: list[dict]) -> tuple[dict[str, dict], list[str], list[str], list[str]]:
    """(file -> entry, unregistered files, entries that match nothing, entries with a bad role)."""
    skill_rel = ""
    if root.resolve() == SKILL_DIR.resolve():
        skill_rel = ".claude/skills/suno-producer/"   # checking an installed skill: only the skill's own entries apply
    files = files_under(root)
    got, missing = {}, []
    for f in files:
        e = match(f, entries, skill_rel)
        if e is None:
            missing.append(f)
        else:
            got[f] = e
    used = {id(e) for e in got.values()}
    scoped = [e for e in entries if not skill_rel or e["path"].startswith(skill_rel)]
    dead = [e["path"] for e in scoped if id(e) not in used and not e.get("optional")]
    bad = [e["path"] for e in entries if e.get("role") not in ROLES]
    return got, missing, dead, bad


def folder_only(got: dict[str, dict]) -> list[str]:
    return sorted(f for f, e in got.items() if e["path"].endswith("/"))


def _texts(root: Path, suffixes: tuple[str, ...] = TEXT_SUFFIXES, register: bool = False) -> dict[Path, str]:
    out = {}
    for f in files_under(root):
        p = root / f
        if p.suffix in suffixes and (register or p != REGISTER):
            try:
                out[p] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
    return out


def unnamed_in_skill(root: Path, got: dict[str, dict]) -> list[str]:
    """Skill files covered only by a folder entry whose file name appears in no other skill text file."""
    texts = _texts(SKILL_DIR)
    out = []
    for f in folder_only(got):
        absf = (root / f).resolve()
        try:
            absf.relative_to(SKILL_DIR)
        except ValueError:
            continue
        if absf.name.lower() == "readme.md":
            continue
        if not any(absf.name in t for p, t in texts.items() if p.resolve() != absf):
            out.append(f)
    return out


def privacy_scan(root: Path = SKILL_DIR) -> list[str]:
    pats = [re.compile(p) for p in privacy_patterns()]
    hits = []
    for p, txt in _texts(root, PRIVACY_SUFFIXES, register=True).items():   # this file too: no pattern matches its own source
        for n, line in enumerate(txt.splitlines(), 1):
            if any(r.search(line) for r in pats):
                hits.append(f"{p.relative_to(root).as_posix()}:{n}: {line.strip()[:100]}")
    return hits


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="零僵尸检查：每个文件都有角色，每个角色都指向真实文件")
    ap.add_argument("--check", action="store_true", help="有未登记文件、空登记或（加 --privacy 时）个人信息时返回 1")
    ap.add_argument("--root", help="要检查的根目录（默认 skill 目录；核对整个仓库时写仓库根目录）")
    ap.add_argument("--register", help="登记表路径（默认 references/file-roles.yaml）")
    ap.add_argument("--privacy", action="store_true", help="另外扫描文本里的个人信息（deviceId、计算机名、用户目录、作者的工作区路径、内部审查目录，以及 .claude/privacy-patterns.txt 里自己加的）")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else default_root()
    entries = load_register(Path(args.register) if args.register else REGISTER)
    got, missing, dead, bad = audit(root, entries)
    counts = Counter(e.get("role") for e in got.values())
    print(f"根目录: {root}")
    print(f"文件: {len(got) + len(missing)} 个；已登记 {len(got)} 个；按角色: "
          + "、".join(f"{k} {ROLES.get(k, k)} {counts[k]}" for k in ROLES if counts[k]))
    covered = folder_only(got)
    print(f"其中 {len(got) - len(covered)} 个逐文件登记，{len(covered)} 个只是被文件夹登记覆盖（文件夹覆盖 ≠ 一定会被读到）")
    for f in missing[:50]:
        print(f"[未登记] {f}")
    if len(missing) > 50:
        print(f"[未登记] ……还有 {len(missing) - 50} 个")
    for p in dead:
        print(f"[空登记] {p}：登记表里有，但一个文件都对不上")
    for p in bad:
        print(f"[角色错] {p}：role 必须是 {'/'.join(ROLES)}")
    loose = unnamed_in_skill(root, got)
    if loose:
        print(f"[提示] skill 里有 {len(loose)} 个文件只靠文件夹登记，别的 skill 文件也没点到它的文件名（确认它确实有触发条件）：")
        for f in loose[:30]:
            print(f"    {f}")
    leaks = privacy_scan(root) if args.privacy else []
    for h in leaks[:30]:
        print(f"[个人信息] {h}")
    if args.privacy and not leaks:
        print("个人信息扫描: 没有发现 deviceId、计算机名、用户目录、工作区路径、内部审查目录")
    ok = not (missing or dead or bad or leaks)
    print("结果:", ("通过：每个文件都有角色" + (f"（其中 {len(covered)} 个靠文件夹登记）" if covered else "")) if ok else "不通过")
    return 0 if ok or not args.check else 1


if __name__ == "__main__":
    sys.exit(main())
