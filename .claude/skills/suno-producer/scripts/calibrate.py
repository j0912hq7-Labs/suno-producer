"""真实歌曲校准统计（r2 建议 2.4 第 3 条）：看 form_audit 的旗标和照做率能不能区分你留下的歌和淘汰的歌。

用法:
  sp.py calibrate [--projects 目录] [--json]

读（只读，不改任何阈值、不写任何文件）:
  每个项目最新的 audit.json（_archive 除外）：ai_default_flags、compliance、energy、thresholds、wav
  项目根目录的 takes.csv（new_project 放在这里；没有再找 02_brief\\takes.csv、08_delivery\\06_reports\\takes.csv）的 decision 列：
    KEEP / ITERATE / CUT，或中文 保留 / 重做（迭代）/ 淘汰。take_id 对得上 audit 的 wav 名时取那一行，否则取最后一个有结论的行。
输出:
  参与统计的歌数；每个旗标在 KEEP、CUT（以及 ITERATE）组出现的比例；照做率各组均值；能量弧分布；建议。
  少于 3 首时只打印“样本不足（n 首），先攒到 3–5 首”，不给建议。

建议只是提示，阈值改不改由人决定（常量在 form_audit.py 顶部）。判断用的比例界线（50%、20%、差 20 个百分点）本身也是假设。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import read_json  # noqa: E402

MIN_SONGS = 3
HIGH_IN_KEEP = 0.5       # KEEP 组出现比例 ≥ 它 = 可能过严
LOW_IN_KEEP = 0.2        # KEEP ≤ 它 且 CUT ≥ HIGH_IN_KEEP = 能区分
WEAK_DIFF = 0.2          # 两组比例差 < 它 = 区分力弱
DECISION_MAP = {
    "KEEP": "KEEP", "保留": "KEEP", "留": "KEEP", "选定": "KEEP",
    "ITERATE": "ITERATE", "重做": "ITERATE", "迭代": "ITERATE", "修": "ITERATE",
    "CUT": "CUT", "淘汰": "CUT", "删": "CUT",
}
FLAG_THRESHOLDS = {
    "A1": ["A1_STEM_CHANGE_DB", "A1_SHAPE_DB", "A1_ONSET_RATIO", "FLAT_RANGE_LU"],
    "A2": ["DROP_PROMINENCE_DB", "DROP_EDGE_S", "DROP_MIN_GAP_S"],
    "A4": ["A4_CHROMA_MIN", "A4_DELTA_LU", "A4_SHAPE_DB", "A4_ONSET_RATIO", "A4_STEM_DB"],
    "H5": ["H5_LOOP_SCORE", "H5_MIN_REGION_S"],
    "H2": ["H2_RATE", "H2_SPREAD"],
    "R4": ["R4_MEDIAN_MS", "R4_WITHIN_FRAC"],
}
GROUPS = ("KEEP", "ITERATE", "CUT")


def norm_decision(v: str | None) -> str | None:
    if not v:
        return None
    s = v.strip()
    if not s:
        return None
    up = s.upper()
    if up in DECISION_MAP:
        return DECISION_MAP[up]
    for k, g in DECISION_MAP.items():  # “保留（进后处理）”这类带说明的写法
        if s.startswith(k) or up.startswith(k):
            return g
    return None


def newest_audit(project: Path) -> tuple[dict | None, Path | None]:
    files = [p for p in project.rglob("audit.json") if "_archive" not in p.relative_to(project).parts]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files:
        try:
            d = read_json(f, None)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(d, dict) and d.get("tool") == "form_audit":
            return d, f
    return None, None


def takes_csv(project: Path) -> Path | None:
    for p in (project / "takes.csv", project / "02_brief" / "takes.csv", project / "08_delivery" / "06_reports" / "takes.csv"):
        if p.is_file():
            return p
    return None


def read_decision(path: Path, wav_name: str | None) -> tuple[str | None, str]:
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except Exception as e:  # noqa: BLE001
        return None, f"takes.csv 读不了: {e}"
    if not rows or "decision" not in (rows[0].keys() if rows else []):
        return None, "takes.csv 没有 decision 列或没有行"
    stem = Path(wav_name).stem.lower() if wav_name else ""
    if stem:
        for r in reversed(rows):
            ids = {Path(str(r.get(k) or "")).stem.lower() for k in ("take_id", "title")}
            d = norm_decision(r.get("decision"))
            if stem in ids and d:
                return d, f"take {r.get('take_id')}"
    for r in reversed(rows):
        d = norm_decision(r.get("decision"))
        if d:
            return d, f"最后一个有结论的行（take {r.get('take_id')}）"
    return None, "takes.csv 里没有 KEEP / ITERATE / CUT 结论"


def collect(projects_dir: Path) -> tuple[list[dict], list[dict]]:
    songs, skipped = [], []
    if not projects_dir.is_dir():
        return songs, [{"project": str(projects_dir), "why": "目录不存在"}]
    for proj in sorted(p for p in projects_dir.iterdir() if p.is_dir() and (p / "project.json").is_file()):
        au, au_path = newest_audit(proj)
        if not au:
            skipped.append({"project": proj.name, "why": "没有 audit.json"})
            continue
        tc = takes_csv(proj)
        if not tc:
            skipped.append({"project": proj.name, "why": "没有 takes.csv"})
            continue
        dec, how = read_decision(tc, au.get("wav"))
        if not dec:
            skipped.append({"project": proj.name, "why": how})
            continue
        comp = au.get("compliance") or {}
        en = au.get("energy") or {}
        songs.append({
            "project": proj.name, "decision": dec, "decision_from": how, "audit": str(au_path),
            "flags": {f.get("id"): f.get("flagged") for f in au.get("ai_default_flags") or [] if f.get("id")},
            "compliance_rate": comp.get("rate"), "compliance_enough": comp.get("enough"),
            "energy_shape": en.get("shape"), "energy_range_lu": en.get("range_lu"),
            "thresholds": au.get("thresholds") or {},
        })
    return songs, skipped


def _mean(v: list) -> float | None:
    v = [float(x) for x in v if x is not None]
    return round(sum(v) / len(v), 3) if v else None


def stats(songs: list[dict]) -> dict:
    by = {g: [s for s in songs if s["decision"] == g] for g in GROUPS}
    flag_ids = sorted({k for s in songs for k in s["flags"]}, key=lambda k: (list(FLAG_THRESHOLDS).index(k) if k in FLAG_THRESHOLDS else 99, k))
    flags = {}
    for fid in flag_ids:
        row = {}
        for g in GROUPS:
            judged = [s["flags"].get(fid) for s in by[g] if s["flags"].get(fid) is not None]
            row[g] = {"n_judged": len(judged), "n_flagged": sum(1 for x in judged if x), "ratio": round(sum(1 for x in judged if x) / len(judged), 3) if judged else None}
        flags[fid] = row
    comp = {g: {"mean_rate": _mean([s["compliance_rate"] for s in by[g]]), "n": sum(1 for s in by[g] if s["compliance_rate"] is not None),
                "n_enough": sum(1 for s in by[g] if s["compliance_enough"])} for g in GROUPS}
    energy = {g: {"shapes": {sh: sum(1 for s in by[g] if s["energy_shape"] == sh) for sh in sorted({s["energy_shape"] for s in by[g]}, key=str)},
                  "mean_range_lu": _mean([s["energy_range_lu"] for s in by[g]])} for g in GROUPS}
    # 阈值：取最新一首的值，并标出各首之间是否不一致（中途改过常量）
    th_now, th_diff = {}, []
    if songs:
        th_now = max(songs, key=lambda s: Path(s["audit"]).stat().st_mtime)["thresholds"]
        keys = {k for s in songs for k in s["thresholds"]}
        th_diff = sorted(k for k in keys if len({json.dumps(s["thresholds"].get(k)) for s in songs}) > 1)
    return {"n": len(songs), "groups": {g: len(by[g]) for g in GROUPS}, "flags": flags, "compliance": comp, "energy": energy,
            "thresholds": th_now, "thresholds_differ": th_diff}


def _th(st: dict, fid: str) -> str:
    th = st["thresholds"]
    parts = [f"{k}={th[k]}" for k in FLAG_THRESHOLDS.get(fid, []) if k in th]
    return "，".join(parts) if parts else "见 form_audit.py"


def suggestions(st: dict) -> list[str]:
    out = []
    nk, nc = st["groups"]["KEEP"], st["groups"]["CUT"]
    if not nk or not nc:
        out.append(f"没有{'KEEP' if not nk else 'CUT'}样本，比不出旗标能不能区分好坏；先给 takes.csv 记下两种结论")
    for fid, row in st["flags"].items():
        k, c = row["KEEP"]["ratio"], row["CUT"]["ratio"]
        if k is not None and k >= HIGH_IN_KEEP:
            out.append(f"{fid} 在 KEEP 组也有 {k:.0%} 出现（{row['KEEP']['n_flagged']}/{row['KEEP']['n_judged']}），阈值可能过严（{_th(st, fid)}）")
        elif k is not None and c is not None and k <= LOW_IN_KEEP and c >= HIGH_IN_KEEP:
            out.append(f"{fid} 能区分好坏：KEEP {k:.0%}，CUT {c:.0%}；阈值先不动")
        elif k is not None and c is not None and abs(k - c) < WEAK_DIFF and (row["KEEP"]["n_flagged"] + row["CUT"]["n_flagged"]) > 0:
            out.append(f"{fid} 两组比例接近（KEEP {k:.0%}，CUT {c:.0%}），区分力弱")
        if c is not None and c == 0 and row["CUT"]["n_judged"] >= 2:
            out.append(f"{fid} 在 CUT 组从未出现（0/{row['CUT']['n_judged']}）：可能过松，或这批歌淘汰的原因不在这一项")
        undecided = sum(row[g]["n_judged"] for g in GROUPS)
        total = sum(st["groups"].values())
        if total and undecided < total / 2:
            out.append(f"{fid} 只有 {undecided}/{total} 首判得出来（其余是“无法判”），先补 sections / 分轨再看")
    ck, cc = st["compliance"]["KEEP"]["mean_rate"], st["compliance"]["CUT"]["mean_rate"]
    if ck is not None and cc is not None:
        if ck > cc:
            out.append(f"照做率 KEEP 组均值 {ck:.0%} 高于 CUT 组 {cc:.0%}，方向对")
        else:
            out.append(f"照做率 KEEP 组均值 {ck:.0%} 不高于 CUT 组 {cc:.0%}：照做率这批歌区分不了好坏")
    if st["thresholds_differ"]:
        out.append(f"各首 audit 用的阈值不一致（{'、'.join(st['thresholds_differ'])}）：改过常量后要重跑 audit 再统计")
    return out


def render(st: dict, skipped: list[dict], songs: list[dict]) -> str:
    pct = lambda r: "—" if r is None else f"{r:.0%}"  # noqa: E731
    g = st["groups"]
    lines = [f"参与统计: {st['n']} 首（KEEP {g['KEEP']}，ITERATE {g['ITERATE']}，CUT {g['CUT']}）"]
    for s in songs:
        lines.append(f"  - {s['project']}: {s['decision']}（{s['decision_from']}）")
    if skipped:
        lines.append("没算进来: " + "；".join(f"{x['project']}（{x['why']}）" for x in skipped))
    lines += ["", "旗标出现比例（出现数/判得出来的数）:", "  旗标   KEEP          ITERATE       CUT"]
    for fid, row in st["flags"].items():
        cells = [f"{pct(row[gg]['ratio'])} ({row[gg]['n_flagged']}/{row[gg]['n_judged']})".ljust(13) for gg in GROUPS]
        lines.append(f"  {fid:<6} " + " ".join(cells))
    lines += ["", "照做率均值: " + "；".join(f"{gg} {pct(st['compliance'][gg]['mean_rate'])}（{st['compliance'][gg]['n']} 首有值，"
                                         f"{st['compliance'][gg]['n_enough']} 首样本够）" for gg in GROUPS)]
    lines.append("能量弧: " + "；".join(f"{gg} {st['energy'][gg]['shapes'] or '—'}，平均极差 {st['energy'][gg]['mean_range_lu']} LU" for gg in GROUPS))
    lines += ["", "建议（只是提示，阈值没有改动）:"] + [f"  - {x}" for x in suggestions(st)]
    return "\n".join(lines)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--projects", help="项目根目录（默认 SUNO_ROOT\\projects）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    if args.projects:
        pdir = Path(args.projects)
    else:
        from common import PROJECTS_DIR

        pdir = PROJECTS_DIR
    songs, skipped = collect(pdir)
    n = len(songs)
    if n < MIN_SONGS:
        msg = f"样本不足（{n} 首），先攒到 3–5 首"
        if args.json:
            print(json.dumps({"n": n, "enough": False, "message": msg}, ensure_ascii=False, indent=2))
        else:
            print(msg)
        return 0
    st = stats(songs)
    if args.json:
        print(json.dumps({**st, "enough": True, "songs": [{k: v for k, v in s.items() if k != "thresholds"} for s in songs],
                          "skipped": skipped, "suggestions": suggestions(st)}, ensure_ascii=False, indent=2))
    else:
        print(render(st, skipped, songs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
