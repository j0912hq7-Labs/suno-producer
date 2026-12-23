"""Build the delivery project: REAPER .rpp (+ media), markers.csv, manifest, README.

The .rpp is generated as plain text following REAPER's project-file format (ReaTeam "State Chunk Definitions").
Verified with real REAPER 7.84 command-line renders at 44.1 kHz and 48 kHz: output sample rate, length, stem content, muted
tracks left out of the render, non-ASCII marker names and file names. NOT verified: how the GUI shows colours and markers.

Re-running pack is safe: everything is built in media.new and swapped in only at the end, the old project.rpp is backed up,
and any failure leaves the existing project untouched.
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import re
import shutil
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from common import AUDIO_EXTS, now_iso, read_audio, read_json, require_unblocked, resolve_project, sha256_file, write_json, write_wav
from stems_build import select_stems

ROLE_ORDER = ["lead_vocals", "backing_vocals", "drums", "percussion", "bass", "guitar", "keyboard", "strings", "brass", "woodwinds", "synth", "fx", "instrumental"]
ROLE_LABEL = {
    "lead_vocals": "Lead Vocals", "backing_vocals": "Backing Vocals", "drums": "Drums", "percussion": "Percussion", "bass": "Bass",
    "guitar": "Guitar", "keyboard": "Keyboard", "strings": "Strings", "brass": "Brass", "woodwinds": "Woodwinds", "synth": "Synth",
    "fx": "FX", "instrumental": "Instrumental",
}
ROLE_RGB = {
    "lead_vocals": (235, 87, 87), "backing_vocals": (242, 153, 74), "drums": (47, 128, 237), "percussion": (86, 204, 242), "bass": (39, 174, 96),
    "guitar": (187, 107, 217), "keyboard": (242, 201, 76), "strings": (155, 81, 224), "brass": (255, 159, 67), "woodwinds": (111, 207, 151),
    "synth": (45, 156, 219), "fx": (130, 130, 130), "instrumental": (90, 90, 90),
}


def guid() -> str:
    return "{" + str(uuid.uuid4()).upper() + "}"


def rgb(r: int, g: int, b: int) -> int:
    return 0x01000000 | (b << 16) | (g << 8) | r  # REAPER native colour on Windows


def esc(s: str) -> str:
    return re.sub(r"[\r\n\t]+", " ", s).replace('"', "'")


def parse_time(x) -> float | None:
    """Accept seconds (number or '83.5'), 'mm:ss(.ms)' or 'h:mm:ss'. None if unparsable."""
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) and x >= 0 else None
    s = str(x).strip().replace("：", ":")
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{1,2}(?:\.\d+)?)", s)
    if m:
        h, mi, se = int(m.group(1) or 0), int(m.group(2)), float(m.group(3))
        if se >= 60 or (m.group(1) and mi >= 60):
            return None
        return h * 3600 + mi * 60 + se
    return None


def parse_sections(sections) -> tuple[list[dict], list[str]]:
    if sections is None or sections == "":
        return [], []
    if not isinstance(sections, list):
        return [], [f"project.json 的 sections 不是列表，已忽略: {sections!r}"]
    markers, flags = [], []
    for i, sec in enumerate(sections, 1):
        try:
            name = str(sec["name"]).strip()
            t = parse_time(sec["start_s"])
        except (KeyError, TypeError):
            name, t = "", None
        if not name or t is None:
            flags.append(f"段落 {i} 无法解析（需要 name 与 start_s，时间可写秒数或 mm:ss），已跳过: {sec!r}")
            continue
        markers.append({"name": name, "start_s": t})
    return markers, flags


def media_copy(src: Path, media_dir: Path, name: str, flags: list[str]) -> tuple[Path, str]:
    """Copy into media/. Project media is only ever written as WAV (the only verified source type): other formats are decoded."""
    import soundfile as sf

    if src.suffix.lower() == ".wav":
        dst = media_dir / name
        shutil.copy2(src, dst)
    else:
        dst = media_dir / (Path(name).stem + ".wav")
        x, sr = read_audio(src)
        try:
            sub = sf.info(str(src)).subtype
        except Exception:  # noqa: BLE001
            sub = ""
        write_wav(dst, x, sr, sub if sub in ("PCM_16", "PCM_24") else "PCM_24")
        flags.append(f"{src.name} 不是 WAV，已解码成 {dst.name} 放入工程")
    return dst, sf.info(str(dst)).subtype


def track_block(name: str, media_rel: str, length: float, color: int, muted: bool = False) -> str:
    return f"""  <TRACK {guid()}
    NAME "{esc(name)}"
    PEAKCOL {color}
    BEAT -1
    AUTOMODE 0
    VOLPAN 1 0 -1 -1 1
    MUTESOLO {1 if muted else 0} 0 0
    IPHASE 0
    ISBUS 0 0
    BUSCOMP 0 0 0 0 0
    SHOWINMIX 1 0.6667 0.5 1 0.5 0 -1 0
    FREEMODE 0
    SEL 0
    REC 0 0 1 0 0 0 0 0
    VU 2
    TRACKHEIGHT 0 0 0 0 0 0
    NCHAN 2
    FX 1
    TRACKID {guid()}
    PERF 0
    MAINSEND 1 0
    <ITEM
      POSITION 0
      SNAPOFFS 0
      LENGTH {length:.6f}
      LOOP 0
      ALLTAKES 0
      MUTE 0 0
      SEL 0
      IGUID {guid()}
      IID 1
      NAME "{esc(Path(media_rel).name)}"
      VOLPAN 1 0 1 -1
      SOFFS 0
      PLAYRATE 1 1 0 -1 0 0.0025
      CHANMODE 0
      GUID {guid()}
      <SOURCE WAVE
        FILE "{esc(media_rel)}"
      >
    >
  >
"""


def build_rpp(tracks: list[dict], tempo: float, sr: int, markers: list[dict]) -> str:
    head = f"""<REAPER_PROJECT 0.1 "7.0/win64" 1730000000
  RIPPLE 0
  GROUPOVERRIDE 0 0 0
  AUTOXFADE 129
  ENVATTACH 3
  PEAKGAIN 1
  FEEDBACK 0
  PANLAW 1
  PROJOFFS 0 0 0
  MAXPROJLEN 0 600
  GRID 3199 8 1 8 1 0 0 0
  TIMEMODE 1 5 -1 30 0 0 -1
  PANMODE 3
  CURSOR 0
  ZOOM 100 0 0
  SAMPLERATE {sr} 1 0
  LOOP 0
  TEMPO {tempo:.4f} 4 4
  PLAYRATE 1 0 0.25 4
  SELECTION 0 0
  MASTER_VOLUME 1 0 -1 -1 1
  MASTER_NCH 2 2
"""
    mk = ""
    for i, m in enumerate(markers, 1):
        mk += f'  MARKER {i} {float(m["start_s"]):.6f} "{esc(m["name"])}" 0 0 1 R {guid()} 0\n'
    body = "".join(track_block(t["name"], t["media"], t["length"], t["color"], t.get("muted", False)) for t in tracks)
    return head + mk + body + ">\n"


def pack(project: Path, bpm: float | None = None, take: str | None = None) -> dict:
    import soundfile as sf

    require_unblocked(project)
    pj = read_json(project / "project.json", {})
    delivery = project / "08_delivery" / "05_project"
    media_dir, new_dir, old_dir = delivery / "media", delivery / "media.new", delivery / "media.old"
    flags: list[str] = []

    raw_sections = pj.get("sections") or []
    markers, mflags = parse_sections(raw_sections)
    flags += mflags
    if not raw_sections:
        flags.append("没有段落标记：Suno 不提供，需要在 project.json 的 sections 里手填 [{\"name\": \"Verse 1\", \"start_s\": 12.5}] 后重新 pack")

    tempo = bpm or pj.get("bpm")
    try:
        tempo = float(tempo) if tempo else None
        if tempo is not None and not (math.isfinite(tempo) and tempo > 0):
            raise ValueError
    except (TypeError, ValueError):
        flags.append(f"project.json 的 bpm 无效（{pj.get('bpm')!r}），已改用自动估计")
        tempo = None
    if not tempo:
        a = read_json(project / "01_analysis" / "source-analysis.json", {})
        est = a.get("musical", {}).get("bpm_est")
        tempo = est
        flags.append(f"速度 {est} BPM 来自自动估计，可能是半速/倍速，请在 project.json 填入确认值后重新 pack" if est else "没有速度信息，工程使用 120 BPM 占位")
    tempo = float(tempo or 120.0)

    used, silent, unrecognized = select_stems(project / "05_stems")
    order = {r: i for i, r in enumerate(ROLE_ORDER)}
    used.sort(key=lambda u: order[u["role"]])
    roles = {u["role"] for u in used}
    others = roles - {"instrumental", "lead_vocals", "backing_vocals"}
    report = read_json(project / "06_mix" / "stems-report.json", {}) or {}
    inst_source = report.get("instrumental_source") if sorted(report.get("stems_used") or []) == sorted(roles) else None
    mute_inst = "instrumental" in roles and bool(others) and inst_source == "stems"
    mute_others = "instrumental" in roles and bool(others) and inst_source != "stems"  # exactly one audible accompaniment

    if new_dir.exists():
        shutil.rmtree(new_dir)
    new_dir.mkdir(parents=True, exist_ok=True)
    try:
        tracks, manifest, seen_sha, rates = [], [], {}, []
        for u in used:
            p = Path(u["path"])
            sha = sha256_file(p)
            if sha in seen_sha:
                flags.append(f"{p.name} 与 {seen_sha[sha]} 内容完全相同，已跳过")
                continue
            seen_sha[sha] = p.name
            dst, subtype = media_copy(p, new_dir, p.name, flags)
            muted = (u["role"] == "instrumental" and mute_inst) or (u["role"] in others and mute_others)
            if muted and u["role"] == "instrumental":
                flags.append("instrumental 轨已静音：单独分轨能还原伴奏，避免整段伴奏叠在分轨上")
            elif muted:
                flags.append(f"{ROLE_LABEL[u['role']]} 轨已静音：单独分轨不完整，工程用完整的 instrumental 发声；要重混请自行取消静音")
            info = sf.info(str(dst))
            rates.append(info.samplerate)
            tracks.append({"name": ROLE_LABEL[u["role"]], "media": f"media/{dst.name}", "length": info.duration, "color": rgb(*ROLE_RGB[u["role"]]), "muted": muted})
            manifest.append({"file": f"media/{dst.name}", "sha256": sha256_file(dst), "sample_rate": info.samplerate, "subtype": subtype})
        for s in silent:
            flags.append(f"静音占位轨 {s['name']} 未放入工程（峰值 {s['peak_db']} dBFS，RMS {s['rms_db']} dBFS）")
        for n in unrecognized:
            flags.append(f"未放入工程（文件名不是已知角色）: {n}")
        for f in sorted((project / "05_stems" / "_unassigned").glob("*")):
            flags.append(f"未放入工程（分轨角色未指定或已排除）: {f.name}")

        take = take or pj.get("selected_take") or pj.get("last_take")
        takes = [p for p in (project / "04_takes").glob("*") if p.suffix.lower() in AUDIO_EXTS]
        ref = None
        if take:
            cand = project / "04_takes" / take
            if cand.exists():
                ref = cand
            else:
                flags.append(f"指定的整曲不存在: {take}")
        elif len(takes) == 1:
            ref = takes[0]
        else:
            flags.append(f"没有 REF 轨：04_takes 有 {len(takes)} 个整曲但未选定，用 --take 指定或设置 selected_take")
        ref_muted = False
        ref_ok = False
        if ref is not None:
            dst, subtype = media_copy(ref, new_dir, "REF_" + ref.name, flags)
            info = sf.info(str(dst))
            ref_muted = any(not t["muted"] for t in tracks)  # a project must always have something audible
            tracks.append({"name": "REF Suno full mix (muted)" if ref_muted else "Suno full mix", "media": f"media/{dst.name}", "length": info.duration, "color": rgb(60, 60, 60), "muted": ref_muted})
            manifest.append({"file": f"media/{dst.name}", "sha256": sha256_file(dst), "sample_rate": info.samplerate, "subtype": subtype})
            ref_ok = True
            rates.append(info.samplerate)
        if not tracks:
            raise SystemExit("原工程未改动：没有可放进工程的音频。" + "；".join(flags))
    except BaseException:
        shutil.rmtree(new_dir, ignore_errors=True)
        raise

    stem_rates = [m["sample_rate"] for m in manifest if not m["file"].startswith("media/REF_")]
    project_sr = Counter(stem_rates).most_common(1)[0][0] if stem_rates else rates[0]
    if len(set(rates)) > 1:
        flags.append(f"媒体采样率不一致 {sorted(set(rates))}：工程按 {project_sr} Hz 设置，其余媒体会被 REAPER 实时重采样")

    shutil.rmtree(old_dir, ignore_errors=True)
    try:
        if media_dir.exists():
            os.rename(media_dir, old_dir)
        os.rename(new_dir, media_dir)
    except OSError as e:
        if old_dir.exists() and not media_dir.exists():
            os.rename(old_dir, media_dir)
        shutil.rmtree(new_dir, ignore_errors=True)
        raise SystemExit(f"media 文件被占用，请关闭 REAPER 或播放器后重试；原工程未改动（{e}）")
    shutil.rmtree(old_dir, ignore_errors=True)

    rpp_path = delivery / "project.rpp"
    if rpp_path.exists():  # keep edits made in REAPER
        shutil.copy2(rpp_path, delivery / f"project.rpp.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    rpp_path.write_text(build_rpp(tracks, tempo, project_sr, markers), encoding="utf-8", newline="\n")
    with open(delivery / "markers.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "start_s"])
        for m in markers:
            w.writerow([m["name"], m["start_s"]])
    write_json(delivery / "project.manifest.json", {"generated": now_iso(), "tempo_bpm": tempo, "project_sample_rate": project_sr, "tracks": [t["name"] for t in tracks], "media": manifest, "flags": flags})
    readme = [
        f"# {pj.get('name', project.name)} — 工程包\n",
        f"- 打开 `project.rpp`（REAPER 7）。速度 {tempo} BPM；工程采样率 {project_sr} Hz（取自分轨实测值）。",
        "- 工程里写了采样率并要求使用它；如果 REAPER 仍按声卡采样率运行，请在 Preferences → Audio 里打开“允许项目覆盖设备采样率”。",
        "- 轨道未加任何插件。混音/母带模板链见 references/software-stack.md。",
    ]
    if ref_ok and ref_muted:
        readme.append("- `REF Suno full mix` 轨已静音，仅作对照。")
    elif ref_ok:
        readme.append("- 工程里只有整曲这一条可听的轨，不能用来混音。")
    if markers:
        readme.append(f"- 已写入 {len(markers)} 个段落标记（格式符合公开规范；未在 REAPER 界面中逐个验证）。")
    if flags:
        readme.append("\n## ⚠ 注意\n" + "\n".join(f"- {x}" for x in flags))
    (delivery / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    return {"rpp": str(rpp_path), "tracks": len(tracks), "stem_tracks": len(tracks) - int(ref_ok), "tempo": tempo, "sample_rate": project_sr, "flags": flags}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project")
    ap.add_argument("--bpm", type=float, help="确认后的速度（覆盖自动估计）")
    ap.add_argument("--take", help="放进工程作对照的整曲文件名（默认 selected_take 或上次 finish 用的）")
    args = ap.parse_args(argv)
    res = pack(resolve_project(args.project), args.bpm, args.take)
    print(f"已生成 {res['rpp']}（{res['tracks']} 轨，{res['tempo']} BPM，{res['sample_rate']} Hz）")
    for f in res["flags"]:
        print("⚠", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
