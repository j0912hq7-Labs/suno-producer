"""Hardened two-phase workspace temporary file cleanup (sp.py cleanup).

Safeguards:
  * Strictly fail-closed: in `--execute`, EVERY planned entry is re-validated BEFORE unlinking any file;
    if even one entry is tampered/protected/out-of-scope, zero files are deleted.
  * Case-insensitive Windows guards on all protected filenames, system directories, and deliverable folders.
  * Never touches `07_master`, `08_delivery`, `00_input`-`04_takes`, or `project.json` (even inside `_archive`).
  * Only cleans `_archive/<stamp>/{05_stems,06_mix}/...` inside verified projects (with `project.json`) or
    unfinished `*.partial` / `_tmp_*` scratch files.
  * Refuses symlinks and Windows junctions/reparse points at every path segment.
"""
from __future__ import annotations

import argparse
import os
import stat
import sys
import time
from pathlib import Path
from typing import Any

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
from common import now_iso, read_json, resolve_project, utf8_stdio, write_json  # noqa: E402

PROTECTED_TOP_DIRS_LOWER = {
    ".claude",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    ".models-sep",
    ".venv-sep",
    ".venv-vc",
    ".venv-tts",
    ".venv-bp",
    "tools",
    ".models-sep",
    ".models-notes",
    ".git",
    "docs",
    "assets",
}
NEVER_CLEAN_PROJECT_DIRS_LOWER = {
    "00_input",
    "01_analysis",
    "02_brief",
    "03_suno_inputs",
    "04_takes",
    "05_stems",
    "06_mix",
    "07_master",
    "08_delivery",
}
ARCHIVE_ALLOWED_SUBDIRS_LOWER = {"05_stems", "06_mix"}
PROTECTED_FILENAMES_LOWER = {
    "project.json",
    "ledger.jsonl",
    "_ledger.jsonl",
    "claude.md",
    "sop.md",
    "prompt-sop.md",
    "manifest.sha256",
    "version",
}


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _inside_no_symlink(path: Path, root: Path) -> Path | None:
    """Resolve containment while refusing '..' segments and symlinks/junctions anywhere on the chain."""
    try:
        raw_path = Path(path)
        if ".." in raw_path.parts:
            return None
        raw_root = root.resolve()
        abs_raw = Path(os.path.abspath(raw_path))
        rel = abs_raw.relative_to(Path(os.path.abspath(raw_root)))
    except Exception:  # noqa: BLE001
        return None
    if _is_reparse_or_symlink(raw_root):
        return None
    cur = raw_root
    for part in rel.parts:
        cur = cur / part
        if _is_reparse_or_symlink(cur):
            return None
    try:
        resolved = cur.resolve()
        resolved.relative_to(raw_root)
    except Exception:  # noqa: BLE001
        return None
    return resolved


# 没给 --min-age-hours 时的默认最短存放时间：归档的旧 run 放满 24 小时，`.partial` / `_tmp_*` 放满 1 小时
DEFAULT_MIN_AGE_SEC = {"archived_run": 24 * 3600.0, "scratch_partial": 3600.0}


def _older_than_min_age(resolved: Path, min_age_sec: float | None, now_ts: float | None, category: str = "") -> bool:
    if min_age_sec is None:
        min_age_sec = DEFAULT_MIN_AGE_SEC.get(category, 0.0)
    if min_age_sec <= 0:
        return True
    ref_now = time.time() if now_ts is None else now_ts
    return (ref_now - resolved.stat().st_mtime) >= min_age_sec


def _validate_disposable(
    path: Path,
    root: Path,
    *,
    min_age_sec: float | None = None,
    now_ts: float | None = None,
) -> tuple[bool, str, Path | None]:
    """Strict allowlist predicate returning (allowed, reason_or_category, validated_resolved_path)."""
    resolved = _inside_no_symlink(path, root)
    if resolved is None:
        return False, "outside root or reparse/symlink", None
    if not resolved.exists() or not resolved.is_file():
        return False, "not an existing regular file", None
    if resolved.name.lower() in PROTECTED_FILENAMES_LOWER:
        return False, "protected workspace/project file", None

    raw_root = root.resolve()
    rel_parts = resolved.relative_to(raw_root).parts
    if not rel_parts:
        return False, "root itself", None
    if rel_parts[0].lower() in PROTECTED_TOP_DIRS_LOWER:
        return False, f"protected system folder ({rel_parts[0]})", None

    # Determine whether this target resides under a verified project root (having project.json).
    proj_rel: tuple[str, ...] | None = None
    if (raw_root / "project.json").is_file():
        proj_rel = rel_parts
    elif (
        len(rel_parts) >= 3
        and rel_parts[0].lower() == "projects"
        and (raw_root / rel_parts[0] / rel_parts[1] / "project.json").is_file()
    ):
        proj_rel = rel_parts[2:]

    name_lower = resolved.name.lower()
    if proj_rel is not None and len(proj_rel) >= 2:
        dir_parts_lower = [p.lower() for p in proj_rel[:-1]]
        if dir_parts_lower[0] == "_archive":
            # Require strict `<proj>/_archive/<timestamp>/<05_stems|06_mix>/...`; NEVER touch archived 07_master / 08_delivery.
            if (
                len(dir_parts_lower) >= 3
                and dir_parts_lower[2] in ARCHIVE_ALLOWED_SUBDIRS_LOWER
                and not any(p in {"07_master", "08_delivery"} for p in dir_parts_lower)
            ):
                if not _older_than_min_age(resolved, min_age_sec, now_ts, "archived_run"):
                    return False, "archived run newer than min_age", None
                return True, "archived_run", resolved
            return False, "protected or non-intermediate archive folder", None

        if any(p in NEVER_CLEAN_PROJECT_DIRS_LOWER for p in dir_parts_lower):
            # Inside active project folders: NEVER remove assets; only allow stale `.partial` inside `inbox/`.
            if dir_parts_lower[0] == "inbox" and len(dir_parts_lower) <= 3:
                if (name_lower.startswith("_tmp_") or name_lower.startswith(".")) and name_lower.endswith(".partial"):
                    if not _older_than_min_age(resolved, min_age_sec, now_ts, "scratch_partial"):
                        return False, "temp file newer than min_age", None
                    return True, "scratch_partial", resolved
            return False, "protected project asset folder", None

    # Outside structured project folders (or directly under project root): only explicit `.partial` / `_tmp_*` scratch.
    if name_lower.endswith(".partial") or name_lower.startswith("_tmp_"):
        if "_archive" in [p.lower() for p in rel_parts[:-1]]:
            return False, "non-project _archive protected", None
        if not _older_than_min_age(resolved, min_age_sec, now_ts, "scratch_partial"):
            return False, "temp file newer than min_age", None
        return True, "scratch_partial", resolved

    return False, "not on disposable allowlist", None


def is_disposable_path(
    path: Path,
    root: Path,
    *,
    min_age_sec: float | None = None,
    now_ts: float | None = None,
) -> tuple[bool, str]:
    ok, msg, _res = _validate_disposable(path, root, min_age_sec=min_age_sec, now_ts=now_ts)
    return ok, msg


def _walk_safe(root: Path):
    """Directory walk that skips symlinks / junctions / protected top-level directories."""
    raw_root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(raw_root, followlinks=False):
        dp = Path(dirpath)
        keep_dirs = []
        rel_depth = len(dp.relative_to(raw_root).parts)
        for d in sorted(dirnames):
            cand = dp / d
            if _is_reparse_or_symlink(cand):
                continue
            if rel_depth == 0 and d.lower() in PROTECTED_TOP_DIRS_LOWER:
                continue
            keep_dirs.append(d)
        dirnames[:] = keep_dirs
        for f in sorted(filenames):
            yield dp / f


def _min_age_sec(min_age_hours: float | None) -> float | None:
    """None = 按类别默认（归档 24 h、临时文件 1 h）；给了数值就两类都用它。"""
    return None if min_age_hours is None else max(0.0, float(min_age_hours) * 3600.0)


def scan(root: Path | str, *, min_age_hours: float | None = None, now_ts: float | None = None) -> dict[str, Any]:
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        return {"ok": True, "root": str(root_path), "root_name": root_path.name, "count": 0, "bytes": 0, "items": []}
    min_age_sec = _min_age_sec(min_age_hours)
    ref_now = time.time() if now_ts is None else float(now_ts)
    items: list[dict[str, Any]] = []
    for path in _walk_safe(root_path):
        ok, category, resolved = _validate_disposable(path, root_path, min_age_sec=min_age_sec, now_ts=ref_now)
        if ok and resolved is not None:
            rel_posix = resolved.relative_to(root_path).as_posix()
            items.append({
                "path": rel_posix,
                "rel": rel_posix,
                "category": category,
                "size": int(resolved.stat().st_size),
            })
    return {
        "ok": True,
        "generated": now_iso(),
        "root": root_path.name,
        "min_age_hours": min_age_hours,
        "count": len(items),
        "bytes": sum(it["size"] for it in items),
        "items": items,
    }


def execute(root: Path | str, plan: dict[str, Any], *, min_age_hours: float | None = None, now_ts: float | None = None) -> dict[str, Any]:
    """Fail-closed cleanup: validate ALL planned items before unlinking ANY file."""
    root_path = Path(root).resolve()
    plan_root = plan.get("root")
    if isinstance(plan_root, str) and plan_root.strip():
        pr_str = plan_root.strip()
        if Path(pr_str).is_absolute():
            if Path(pr_str).resolve() != root_path:
                return {
                    "ok": False, "aborted_on_rejected": True, "root": root_path.name,
                    "deleted": 0, "bytes_freed": 0,
                    "rejected": [{"path": "<plan>", "reason": "plan root mismatch"}], "failed": [],
                }
        elif pr_str != root_path.name:
            return {
                "ok": False, "aborted_on_rejected": True, "root": root_path.name,
                "deleted": 0, "bytes_freed": 0,
                "rejected": [{"path": "<plan>", "reason": "plan root_name mismatch"}], "failed": [],
            }

    given = [float(x) for x in (min_age_hours, plan.get("min_age_hours")) if x is not None]
    min_age_sec = _min_age_sec(max(given) if given else None)
    ref_now = time.time() if now_ts is None else float(now_ts)

    approved: list[tuple[Path, str]] = []
    rejected: list[dict[str, str]] = []
    for item in plan.get("items") or []:
        raw_item = str((item.get("rel") or item.get("path") or "")) if isinstance(item, dict) else str(item)
        if not raw_item:
            continue
        p = Path(raw_item)
        if not p.is_absolute():
            p = root_path / p
        ok, reason, validated = _validate_disposable(p, root_path, min_age_sec=min_age_sec, now_ts=ref_now)
        if not ok or validated is None:
            if reason == "not an existing regular file" and not p.exists():
                continue
            rejected.append({"path": raw_item, "reason": reason})
            continue
        approved.append((validated, raw_item))

    # Fail closed: if ANY planned item was invalid/protected/tampered, unlink nothing.
    if rejected:
        return {
            "ok": False,
            "aborted_on_rejected": True,
            "root": root_path.name,
            "deleted": 0,
            "bytes_freed": 0,
            "rejected": rejected,
            "failed": [],
        }

    deleted = 0
    bytes_freed = 0
    failed: list[dict[str, str]] = []
    for target, raw_item in approved:
        try:
            size = int(target.stat().st_size)
            target.unlink()
            deleted += 1
            bytes_freed += size
        except OSError as exc:
            failed.append({"path": raw_item, "reason": str(exc)})

    return {
        "ok": not failed,
        "aborted_on_rejected": False,
        "root": root_path.name,
        "deleted": deleted,
        "bytes_freed": bytes_freed,
        "rejected": [],
        "failed": failed,
    }


def _resolve_target(target: str | None, explicit_root: str | None) -> Path:
    if explicit_root:
        p = Path(explicit_root)
        return p.resolve() if p.exists() else resolve_project(explicit_root)
    if target:
        p = Path(target)
        return p.resolve() if p.is_dir() else resolve_project(target)
    return common.SUNO_ROOT.resolve()


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(
        prog="sp.py cleanup",
        description="两阶段白名单临时文件清理（仅清理 _archive/<时间戳>/{05_stems,06_mix} 与未完成 .partial 临时文件；先扫描审阅，再 --execute 执行）",
    )
    ap.add_argument("target", nargs="?", help="项目名或目录路径（不填则扫描 SUNO_ROOT）")
    ap.add_argument("--root", help="显式指定根目录或项目目录")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--scan", action="store_true", help="仅扫描待清理文件（默认）")
    mode.add_argument("--execute", nargs="?", const="__AUTO__", metavar="PLAN_JSON",
                      help="执行两阶段计划并全量校验（对项目目标不填 PLAN_JSON 时读取 01_analysis/cleanup-plan.json）")
    ap.add_argument("--out", help="将扫描或执行报告写入 JSON")
    ap.add_argument("--min-age-hours", type=float, default=None,
                    help="只清理早于 N 小时的文件（不填：归档旧 run 24 小时、.partial/_tmp_* 1 小时；填了两类都按 N）")
    a = ap.parse_args(argv)

    root_path = _resolve_target(a.target, a.root)
    is_proj = (root_path / "project.json").is_file()
    default_plan_path = (root_path / "01_analysis" / "cleanup-plan.json") if is_proj else None

    if a.execute is not None:
        plan_file = default_plan_path if a.execute == "__AUTO__" else Path(a.execute)
        if plan_file is None or not plan_file.is_file():
            print("⛔ 未找到清理计划文件：请先运行扫描生成 cleanup-plan.json 或通过 --execute <plan.json> 指定")
            return 2
        plan = read_json(plan_file, None)
        if not isinstance(plan, dict):
            print(f"⛔ 清理计划 JSON 无效: {plan_file}")
            return 2
        res = execute(root_path, plan, min_age_hours=a.min_age_hours)
        if a.out:
            write_json(Path(a.out), res)
        if res.get("aborted_on_rejected"):
            print(f"⛔ 安全拒绝：计划中有 {len(res['rejected'])} 个受保护/越权项，已中止执行（0 个文件被删除）")
            for r in res["rejected"][:10]:
                print(f"  ⛔ 拒绝: {r['path']} ({r['reason']})")
            return 1
        print(f"清理执行: 删除 {res['deleted']} 个文件，释放 {res['bytes_freed']} 字节")
        return 0 if res["ok"] else 1

    plan = scan(root_path, min_age_hours=a.min_age_hours)
    out_plan = Path(a.out) if a.out else default_plan_path
    if out_plan is not None:
        write_json(out_plan, plan)
        print(f"清理计划已写入: {out_plan}（共 {plan['count']} 项，{plan['bytes']} 字节；核对后加 --execute 执行）")
    else:
        print(f"待清理扫描 ({root_path}): 共 {plan['count']} 个文件，合计 {plan['bytes']} 字节")
    for it in plan["items"][:20]:
        print(f"  [{it['category']}] {it['rel']} ({it['size']} B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
