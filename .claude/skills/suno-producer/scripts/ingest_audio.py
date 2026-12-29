"""Import Suno downloads from <project>\\inbox, measure the REAL format (never assumed), sort into takes/stems.

Design rules:
  * A stem is recognised from an exact role phrase (numbered prefix, bracketed suffix, " - suffix", a folder named
    *stem*, or a bare role word), after removing browser re-download suffixes such as " (1)" or " - Copy".
  * A name that merely ENDS like a role ("Song_vocals", "歌名_人声") becomes `unknown`, never a silent full-mix take.
    Anything else is a full-mix take, so song titles such as "Other Side" or "Bass Line Blues" stay takes.
  * Two different files for one role are never kept side by side: ingest stops until the user resolves it with --assign.
  * A blocked ingest changes NOTHING on disk except the report, so a good earlier state survives.
  * 05_stems is always re-derived from the current inbox; the previous content is archived if it differs.
  * --assign is validated, matched by relative path or file name, and persisted in project.json (role_overrides).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import stem_origin
from common import (
    AUDIO_EXTS,
    archive_dir,
    db,
    find_tool,
    is_lossless_codec,
    is_placeholder,
    now_iso,
    read_json,
    resolve_project,
    run,
    sha256_file,
    write_json,
)

VALID_ROLES = [
    "lead_vocals", "backing_vocals", "drums", "percussion", "bass", "guitar",
    "keyboard", "strings", "brass", "woodwinds", "synth", "fx", "instrumental",
]
# mix = this is a full mix; exclude = deliberately leave it out; auto = forget my earlier override
VALID_ASSIGN = VALID_ROLES + ["mix", "exclude", "auto"]

# Full-phrase patterns (matched with re.fullmatch against the candidate text, case-insensitive).
ROLE_PHRASES = {
    "backing_vocals": r"(?:backing|background)[ _-]*(?:vocals?|vox)|bgv|harmon(?:y|ies)|和声|伴唱",
    "lead_vocals": r"(?:(?:lead|main)[ _-]*)?(?:vocals?|vox)|singer|人声|主唱",
    "instrumental": r"instrumental|no[ _-]*vocals?|karaoke|伴奏",
    "drums": r"drums?|drum[ _-]*kit|鼓|鼓组",
    "percussion": r"percussion|perc|打击乐",
    "bass": r"bass(?:[ _-]*guitar)?|贝斯|低音",
    "guitar": r"(?:(?:lead|rhythm|acoustic|electric)[ _-]*)?guitars?|吉他",
    "keyboard": r"keyboards?|keys|piano|键盘|钢琴",
    "strings": r"strings?|弦乐",
    "brass": r"brass|铜管",
    "woodwinds": r"woodwinds?|木管",
    "synth": r"(?:(?:lead|pad)[ _-]*)?synths?|synthesi[sz]ers?|合成器",
    "fx": r"fx|effects?|others?|音效|其他(?:声音)?",
}
NUMBER_RE = re.compile(r"^\d+[\s_.\-]+")
BRACKET_RE = re.compile(r"[\(\[（【]([^\)\]）】]+)[\)\]）】]\s*$")
DUP_RE = re.compile(r"(?:\s*\(\d+\)|\s*[-_ ]\s*copy(?:\s*\(\d+\))?)+$", re.I)  # browser / Explorer re-download suffixes
TAKE_TAG_RE = re.compile(r"(?:[\(\[（【]\s*take[\s_\-]*([12])\s*[\)\]）】]|(?:^|[\s_\-])take[\s_\-]*([12])(?=$|[\s_\-]))", re.I)
TAKE_FOLDER_RE = re.compile(r"^take[\s_\-]*([12])$", re.I)
WORD_SPLIT_RE = re.compile(r"[\s_\-–—]+")


def extract_stem_take(stem_name: str, rel_parts: tuple[str, ...] = ()) -> tuple[str, int | None]:
    """Strip Suno dual-take suffix/marker such as '(Take 1)' / '_take2' / 'take_1/Vocals' and return (clean_stem, take_num)."""
    cleaned = DUP_RE.sub("", stem_name).strip() or stem_name
    m = TAKE_TAG_RE.search(cleaned)
    if m:
        take_num = int(next(g for g in m.groups() if g))
        stripped = re.sub(r"\s+", " ", (cleaned[:m.start()] + " " + cleaned[m.end():]).strip(" _-–—\t")).strip()
        return (stripped or cleaned), take_num
    for part in rel_parts:
        fm = TAKE_FOLDER_RE.fullmatch(part.strip())
        if fm:
            return cleaned, int(fm.group(1))
    return cleaned, None


def _match_role(candidate: str) -> str | None:
    c = re.sub(r"[\s_\-]*stems?$", "", candidate.strip(), flags=re.I).strip()
    for role, pat in ROLE_PHRASES.items():
        if re.fullmatch(pat, c, re.I):
            return role
    return None


def _rel(p: Path, inbox: Path) -> str:
    try:
        return p.relative_to(inbox).as_posix()
    except ValueError:
        return p.name


def _override(p: Path, inbox: Path, overrides: dict[str, str]) -> str | None:
    return overrides.get(_rel(p, inbox)) or overrides.get(p.name)


def classify_name(p: Path, inbox: Path, overrides: dict[str, str]) -> tuple[str | None, bool, bool, bool]:
    """Return (role or None, has_number_prefix, in_stem_folder, ends_like_a_role). An override wins."""
    ov = _override(p, inbox, overrides)
    if ov:
        return ov, False, False, False
    try:
        rel_dirs = p.relative_to(inbox).parts[:-1]  # only folders INSIDE the inbox count
    except ValueError:
        rel_dirs = ()
    name, _take = extract_stem_take(p.stem, rel_dirs)
    in_stem_folder = any("stem" in d.lower() for d in rel_dirs)
    m = NUMBER_RE.match(name)
    cands: list[str] = []
    if m:
        cands.append(name[m.end():])
    b = BRACKET_RE.search(name)
    if b:
        cands.append(b.group(1))
    if " - " in name:
        cands.append(name.rsplit(" - ", 1)[1])
    bare = re.sub(r"[_\s]\d+$", "", name)
    if in_stem_folder:
        cands.append(name)
        parts = bare.split("_")                # sp.py separate writes <song>_<track>.wav
        cands += [" ".join(parts[-n:]) for n in (2, 1) if len(parts) > n]
    cands += [name, bare]  # bare role word, e.g. "Drums.wav" or "vocals_01.wav"
    for c in cands:
        r = _match_role(c)
        if r:
            return r, bool(m), in_stem_folder, False
    words = [w for w in WORD_SPLIT_RE.split(bare) if w]
    tail = any(len(words) > n and _match_role(" ".join(words[-n:])) for n in (2, 1))
    return None, bool(m), in_stem_folder, tail


def probe(path: Path) -> dict:
    ffprobe = find_tool("ffprobe")
    info: dict = {"ffprobe": bool(ffprobe)}
    if ffprobe:
        r = run([ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path], check=False)
        try:
            data = json.loads(r.stdout)
            st = next(s for s in data["streams"] if s.get("codec_type") == "audio")
            info.update(
                codec=st.get("codec_name"),
                sample_rate=int(st["sample_rate"]) if st.get("sample_rate") else None,
                channels=st.get("channels"),
                sample_fmt=st.get("sample_fmt"),
                bits_per_sample=int(st.get("bits_per_sample") or 0) or None,
                bits_per_raw_sample=int(st.get("bits_per_raw_sample") or 0) or None,
                duration_s=float(st.get("duration") or data.get("format", {}).get("duration") or 0) or None,
                bit_rate=int(st.get("bit_rate") or data.get("format", {}).get("bit_rate") or 0) or None,
                format_tags={**(data.get("format", {}).get("tags") or {}), **(st.get("tags") or {})},
            )
        except Exception as e:  # noqa: BLE001
            info["probe_error"] = str(e)
    try:
        import soundfile as sf

        sfi = sf.info(str(path))
        info.setdefault("sample_rate", sfi.samplerate)
        info.setdefault("channels", sfi.channels)
        info["subtype"] = sfi.subtype
        info.setdefault("duration_s", sfi.duration)
    except Exception as e:  # noqa: BLE001
        info["soundfile_error"] = str(e)
    return info


def levels(path: Path) -> dict:
    try:
        import numpy as np
        from common import read_audio

        x, _ = read_audio(path)
        peak = float(np.max(np.abs(x))) if x.size else 0.0
        rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if x.size else 0.0
        return {"peak_dbfs": round(db(peak), 2), "rms_dbfs": round(db(rms), 2), "_peak_db": db(peak), "_rms_db": db(rms)}
    except Exception as e:  # noqa: BLE001
        return {"level_error": str(e)}


def _audio_files(d: Path) -> list[Path]:
    if not d.exists():
        return []
    return [f for f in sorted(d.iterdir()) if f.is_file() and f.suffix.lower() in AUDIO_EXTS]


def _apply_assign(assign: dict[str, str], files: list[Path], inbox: Path, overrides: dict[str, str]) -> dict[str, str]:
    """Validate --assign against the files really in the inbox BEFORE anything is persisted."""
    bad = {k: v for k, v in assign.items() if v not in VALID_ASSIGN}
    if bad:
        raise SystemExit(f"--assign 的角色无效: {bad}\n有效值: {', '.join(VALID_ASSIGN)}（mix=整曲，exclude=有意排除，auto=取消之前的指定）")
    out = dict(overrides)
    rels = {_rel(p, inbox): p for p in files}
    for key, role in assign.items():
        k = key.replace("\\", "/")
        if k in rels:
            target = k
        else:
            hits = [r for r, p in rels.items() if p.name == key]
            if len(hits) > 1:
                raise SystemExit(f"--assign {key}: 有多个同名文件，请改用相对路径: {hits}")
            if not hits:
                if role == "auto" and (key in out or k in out):
                    out.pop(key, None)
                    out.pop(k, None)
                    continue
                raise SystemExit(f"--assign {key}: inbox 里没有这个文件。现有文件: {sorted(rels)}")
            target = hits[0]
        out.pop(rels[target].name, None)
        out.pop(target, None)
        if role != "auto":
            out[target] = role
    return out


def _write_spec(project: Path, spec: dict, status: str | None, overrides: dict[str, str] | None,
                stem_take: int | None = None) -> None:
    write_json(project / "01_analysis" / "source-spec.json", spec)
    pj = read_json(project / "project.json", {})  # re-read: never write back a stale copy
    if overrides is not None:
        pj["role_overrides"] = overrides
    if stem_take in (1, 2):
        pj["stem_take"] = stem_take
    elif stem_take == 0:
        pj.pop("stem_take", None)
    if status:
        pj["status"] = status
    write_json(project / "project.json", pj)


def ingest(project: Path, inbox: Path | None = None, assign: dict[str, str] | None = None,
           stem_take: int | None = None) -> dict:
    inbox = Path(inbox) if inbox else project / "inbox"
    pj = read_json(project / "project.json", {})
    eff_stem_take = pj.get("stem_take") if stem_take is None else stem_take
    if eff_stem_take not in (1, 2):
        eff_stem_take = None
    everything = [p for p in sorted(inbox.rglob("*")) if p.is_file()]
    # <out>/check/ of sp.py separate holds what the model left over, for a look, not a track of the song
    files = [p for p in everything if p.suffix.lower() in AUDIO_EXTS and not (p.parent.name == "check" and (p.parent.parent / "separation.json").is_file())]

    zips = [_rel(p, inbox) for p in everything if p.suffix.lower() == ".zip"]
    if zips:
        spec = {"generated": now_iso(), "inbox": str(inbox), "summary": {}, "flags": [], "files": [],
                "blocking": [f"inbox 里有压缩包 {zips}：请解压到 inbox 的子文件夹（文件夹名带 stems），再把 .zip 移出 inbox"]}
        _write_spec(project, spec, "BLOCKED", None)
        return spec

    if not files:
        if assign:
            raise SystemExit("inbox 里没有音频文件，--assign 无法生效；请把文件放回 inbox")
        others = [_rel(p, inbox) for p in everything]
        prev = read_json(project / "01_analysis" / "source-spec.json")
        if prev and prev.get("files") and not prev.get("blocking"):
            note = f"inbox 里没有可识别的音频文件（有: {others}）" if others else "inbox 为空"
            prev["flags"] = [note + "：沿用上次导入的结果（05_stems / 04_takes 未改动）"] + [f for f in prev.get("flags", []) if "沿用上次导入" not in f]
            prev.setdefault("blocking", [])
            return prev

    overrides = _apply_assign(assign or {}, files, inbox, pj.get("role_overrides", {}))
    pre = {p: classify_name(p, inbox, overrides) for p in files}
    numbered_context = sum(1 for p, c in pre.items() if c[0] and c[1] and not _override(p, inbox, overrides)) >= 2

    records, seen, flags, blocking = [], {}, [], []
    known = stem_origin.separated(project, inbox)  # 本机分出来的轨：sha256 → 模型和许可
    if not files:
        flags.append(f"inbox 里没有可识别的音频文件（有: {[_rel(p, inbox) for p in everything]}）" if everything else "inbox 为空")
    for p in files:
        digest = sha256_file(p)
        if digest in seen:
            flags.append(f"重复文件已跳过: {_rel(p, inbox)} == {seen[digest]}")
            continue
        seen[digest] = _rel(p, inbox)
        role, numbered, in_stem_folder, tail = pre[p]
        try:
            rel_dirs = p.relative_to(inbox).parts[:-1]
        except ValueError:
            rel_dirs = ()
        _clean_stem, file_take = extract_stem_take(p.stem, rel_dirs)
        is_stem_candidate = (role is not None) or in_stem_folder or (numbered and numbered_context) or tail
        reason = "assign" if _override(p, inbox, overrides) else "name"
        if eff_stem_take in (1, 2) and is_stem_candidate and not _override(p, inbox, overrides) and file_take in (1, 2) and file_take != eff_stem_take:
            role, reason = "exclude", f"stem-take={eff_stem_take} 自动排除 Take {file_take}"
        elif role is None:
            if in_stem_folder or (numbered and numbered_context) or tail:
                role, reason = "unknown", "像分轨但角色无法确定"
            else:
                role, reason = "mix", "未匹配任何分轨角色，按整曲处理"
        rec = {"file": p.name, "rel_path": _rel(p, inbox), "source_path": str(p), "sha256": digest, "size_bytes": p.stat().st_size, "role": role, "role_reason": reason}
        rec.update(probe(p))
        lv = levels(p)
        rms, peak = lv.pop("_rms_db", None), lv.pop("_peak_db", None)
        rec.update(lv)
        if rec.get("level_error"):
            blocking.append(f"{rec['rel_path']} 无法解码（损坏或不是音频），请重新下载")
        if role not in ("mix", "exclude"):
            rec["stem_origin"] = stem_origin.origin(digest, stem_origin.comment_of(rec.get("format_tags")), known)
        rec["silent_placeholder"] = bool(role not in ("mix", "unknown", "exclude") and rms is not None and is_placeholder(rms, peak))
        if rec["silent_placeholder"]:
            flags.append(f"静音占位分轨 {rec['rel_path']}（峰值 {rec['peak_dbfs']} dBFS，RMS {rec['rms_dbfs']} dBFS）：不参与合成，原样留在交付的分轨里")
        codec = rec.get("codec") or ""
        rec["lossless"] = is_lossless_codec(codec) if codec else None
        if rec["lossless"] is False:
            flags.append(f"有损格式 {rec['rel_path']} ({codec}): 只能试听，不能作为母带输入；请从 Suno 下载 WAV")
        records.append(rec)

    # --- role collisions: never keep two different files for one role
    by_role: dict[str, list[dict]] = {}
    for r in records:
        if r["role"] not in ("mix", "unknown", "exclude"):
            by_role.setdefault(r["role"], []).append(r)
    for role, group in by_role.items():
        if len(group) > 1:
            names = [g["rel_path"] for g in group]
            blocking.append(
                f"角色冲突 {role}: {names}。若是 Suno 双套分轨请加 --stem-take 1（或 2）；"
                "或用 --assign 文件=角色 指定每个文件的角色（=mix 表示整曲，=exclude 表示不要）"
            )

    stems = [r for r in records if r["role"] not in ("mix", "unknown", "exclude")]
    n_unknown = sum(r["role"] == "unknown" for r in records)
    sr_stems = sorted({r.get("sample_rate") for r in stems if r.get("sample_rate")})
    if len(sr_stems) > 1:
        flags.append(f"分轨采样率不一致: {sr_stems}（stems 步骤会拒绝合成，需要先确认来源）")
    durs = [r["duration_s"] for r in stems if r.get("duration_s")]
    if durs and max(durs) - min(durs) > 0.05:
        flags.append(f"分轨时长相差 {max(durs) - min(durs):.3f}s（>50ms），对齐需人工确认")
    if n_unknown:
        flags.append(f"{n_unknown} 个文件像分轨但角色无法确定，已放入 05_stems\\_unassigned（不参与合成与工程）；用 --assign 文件=角色 指定，有效值: {', '.join(VALID_ASSIGN)}")
    summary = {
        "sample_rates_hz": sorted({r.get("sample_rate") for r in records if r.get("sample_rate")}),
        "bit_depths": sorted({str(r.get("bits_per_raw_sample") or r.get("bits_per_sample") or r.get("subtype")) for r in records}),
        "codecs": sorted({r.get("codec") for r in records if r.get("codec")}),
        "n_mix": sum(r["role"] == "mix" for r in records),
        "n_stems": len(stems),
        "n_unknown": n_unknown,
        "n_excluded": sum(r["role"] == "exclude" for r in records),
        "n_silent_placeholders": sum(bool(r.get("silent_placeholder")) for r in records),
        "all_lossless": all(r.get("lossless") for r in records) if records else None,
    }
    spec = {"generated": now_iso(), "inbox": str(inbox), "summary": summary, "flags": flags, "blocking": blocking, "files": records}

    if blocking:  # a blocked ingest must not touch 04_takes / 05_stems: the last good state stays usable
        _write_spec(project, spec, "BLOCKED", overrides if assign else None, stem_take=stem_take)
        return spec

    # --- copy: 05_stems is re-derived from the inbox; archive the old one if it differs
    takes_dir, stems_dir = project / "04_takes", project / "05_stems"
    takes_dir.mkdir(exist_ok=True)
    stems_dir.mkdir(exist_ok=True)
    new_stems = {r["role"] + Path(r["source_path"]).suffix.lower(): r for r in stems}
    # Auto-excluded duplicate takes (--stem-take) are skipped from _unassigned so they don't double disk use.
    held_back = [
        r for r in records
        if r["role"] == "unknown" or (r["role"] == "exclude" and not str(r.get("role_reason", "")).startswith("stem-take="))
    ]
    old = {f.name: sha256_file(f) for f in _audio_files(stems_dir)}
    unassigned = stems_dir / "_unassigned"
    old_un = {f.name: sha256_file(f) for f in _audio_files(unassigned)}
    new_un = {Path(r["source_path"]).name: r["sha256"] for r in held_back}
    if old != {n: r["sha256"] for n, r in new_stems.items()} or old_un != new_un:
        arc = archive_dir(project, "05_stems")
        if arc:
            flags.append(f"05_stems 的内容与本次 inbox 不同，旧内容已归档到 {arc}")
        stems_dir.mkdir(exist_ok=True)
        for name, r in new_stems.items():
            shutil.copy2(r["source_path"], stems_dir / name)
        for r in held_back:
            unassigned.mkdir(exist_ok=True)
            shutil.copy2(r["source_path"], unassigned / Path(r["source_path"]).name)
    for name, r in new_stems.items():
        r["copied_to"] = str(stems_dir / name)
    for r in held_back:
        r["copied_to"] = str(unassigned / Path(r["source_path"]).name)
    for r in records:
        if r["role"] != "mix":
            continue
        src = Path(r["source_path"])
        dst = takes_dir / src.name
        if dst.exists() and sha256_file(dst) != r["sha256"]:
            dst = takes_dir / f"{src.stem}_{r['sha256'][:8]}{src.suffix.lower()}"
            flags.append(f"同名整曲内容不同，已改名保存: {src.name} -> {dst.name}")
        if not dst.exists():
            shutil.copy2(src, dst)
        r["copied_to"] = str(dst)
        r["take_name"] = dst.name

    _write_spec(project, spec, "STEMS_IN" if stems else ("TAKES" if records else None), overrides if assign else None, stem_take=stem_take)
    return spec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project", help="项目名或路径")
    ap.add_argument("--assign", action="append", default=[], metavar="文件=角色", help=f"手动指定角色并记住；可重复。文件可写文件名或 inbox 内相对路径。有效值: {', '.join(VALID_ASSIGN)}")
    ap.add_argument("--stem-take", type=int, choices=[1, 2], help="当 24 轨分轨包含两套 Take 时，只保留 Take 1 或 Take 2（另一套自动 exclude）")
    args = ap.parse_args(argv)
    try:
        assign = dict(a.rsplit("=", 1) for a in args.assign)
    except ValueError:
        raise SystemExit("--assign 格式应为 文件=角色")
    proj = resolve_project(args.project)
    spec = ingest(proj, assign=assign, stem_take=args.stem_take)
    s = spec["summary"]
    print("分类结果:")
    for r in spec["files"]:
        print(f"  {r['role']:<15} {r.get('rel_path', r['file'])}   ({r['role_reason']})")
    if s:
        print(f"导入 {len(spec['files'])} 个文件: 整曲 {s['n_mix']}，分轨 {s['n_stems']}，未确定 {s.get('n_unknown', 0)}，已排除 {s.get('n_excluded', 0)}，静音占位 {s['n_silent_placeholders']}")
        print(f"实测采样率 {s['sample_rates_hz']} Hz | 位深 {s['bit_depths']} | 编码 {s['codecs']}")
    no = [r["role"] for r in spec["files"] if (r.get("stem_origin") or {}).get("release_ok") == "no"]
    if no:
        print(f"分轨来源: {'、'.join(no)} 是本机用 Demucs 分的，权重只供科研，不能进要发行的成品（自己听、扒谱可以）")
    for f in spec["flags"]:
        print("⚠", f)
    for b in spec["blocking"]:
        print("⛔", b)
    print("报告:", proj / "01_analysis" / "source-spec.json")
    return 1 if spec["blocking"] else 0


if __name__ == "__main__":
    sys.exit(main())
