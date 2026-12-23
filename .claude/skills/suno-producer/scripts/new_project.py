"""Create a song project folder from templates."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from common import SKILL_DIR, GENRE_DIR, PROJECTS_DIR, TEMPLATES_DIR, genre_ids, now_iso, slugify, tech_profile, write_json

SUBDIRS = [
    "inbox",          # drop Suno downloads here (WAV + stems)
    "00_input",       # user material: lyrics, vocals, instrumentals, reference notes
    "01_analysis",
    "02_brief",
    "03_suno_inputs",
    "04_takes",
    "05_stems",
    "06_mix",
    "07_master",
    "08_delivery",
]


def create_project(name: str, genre: str | None = None, mode: str = "B", base: Path | None = None, workflow: str = "full",
                   atoms: bool = False) -> Path:
    env_root = os.environ.get("SUNO_ROOT")   # read at call time so a test pointing SUNO_ROOT elsewhere never touches real projects
    base = Path(base) if base else (Path(env_root) / "projects" if env_root else PROJECTS_DIR)
    slug = slugify(name)
    proj = base / slug
    if proj.exists():
        raise SystemExit(f"项目已存在: {proj}")
    if genre and not (GENRE_DIR / f"{genre}.yaml").exists() and not tech_profile(genre):
        avail = ", ".join(genre_ids()) + "；流派视图 id 也可以"
        raise SystemExit(f"找不到流派模板 {genre}（可用: {avail}）")
    for d in SUBDIRS:
        (proj / d).mkdir(parents=True, exist_ok=True)

    copies = {
        "brief.md": proj / "02_brief" / "brief.md",
        "suno-input.md": proj / "03_suno_inputs" / "suno-input.md",
        "scorecard.md": proj / "04_takes" / "scorecard.md",
        "takes.csv": proj / "takes.csv",
    }
    for src, dst in copies.items():
        text = (TEMPLATES_DIR / src).read_text(encoding="utf-8").replace("{{SONG}}", name).replace("{{DATE}}", now_iso()[:10])
        dst.write_text(text, encoding="utf-8", newline="\n")
    # creative begin C10
    try:  # divergence layer: brief-creative.md only when the master switch and `tiers` are on (off = exactly V6.1)
        from creative_switches import enabled

        if enabled("tiers"):
            text = (TEMPLATES_DIR / "brief-creative.md").read_text(encoding="utf-8").replace("{{SONG}}", name).replace("{{DATE}}", now_iso()[:10])
            (proj / "02_brief" / "brief-creative.md").write_text(text, encoding="utf-8", newline="\n")
    except Exception:  # noqa: BLE001  - the divergence layer must never break project creation
        pass
    # creative end C10
    # atoms begin 2026-11-21 (atomic upgrade P3; P6 adds --atoms)
    # P7e (2026-11-23): only an explicit atoms=True (sp.py new --atoms) builds the atom files and writes creative.atoms on; the
    # global switch no longer decides it, so other skills that call `sp.py new` and the older self-tests get what they got before
    try:  # atom recipe brief + compose spec + section matrix for a song of the atom flow
        if atoms:
            text = (TEMPLATES_DIR / "brief-atoms.md").read_text(encoding="utf-8").replace("{{SONG}}", name).replace("{{DATE}}", now_iso()[:10])
            (proj / "02_brief" / "brief-atoms.md").write_text(text, encoding="utf-8", newline="\n")
            spec = (TEMPLATES_DIR / "compose-spec.yaml").read_text(encoding="utf-8")
            if (SKILL_DIR / "references" / "genre-views" / f"{genre}.yaml").exists():
                spec = spec.replace("view: null ", f"view: {genre} ", 1)
            (proj / "02_brief" / "compose-spec.yaml").write_text(spec, encoding="utf-8", newline="\n")
            matrix = TEMPLATES_DIR / "atoms-matrix.yaml"          # P4: the section matrix that sp.py compile reads
            if matrix.exists():
                (proj / "02_brief" / "atoms-matrix.yaml").write_text(matrix.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    except Exception as e:  # noqa: BLE001  - the atom layer must never break project creation
        if atoms:
            print(f"提醒：原子层的文件没有建好（{e}）：从 templates/ 手动复制 brief-atoms.md、compose-spec.yaml、atoms-matrix.yaml 进 02_brief/")
    # atoms end 2026-11-21

    write_json(
        proj / "project.json",
        {
            "name": name,
            "slug": slug,
            "created": now_iso(),
            "mode": mode,  # A = with material, B = zero-input
            "genre_template": genre,
            "workflow": workflow,  # full = 冲发行（设计区、2e、抽卡、flow 表都要）；quick = 快速试样（只要 3a 音步、3b 四角色、3c 题眼与动机）
            "target_tier": 2,  # the tier we aim for; Tier 2 (sp.py post) is on demand (see references/workflow.md)
            "status": "INIT",  # finish writes MASTERED or TECH_PASS (technical checks only). no release-clearance step since 2026-11-24
            "role_overrides": {},  # persisted --assign choices: {"file name": "role"}
            "selected_take": None,
            "bpm": None,
            "key": None,
            "sections": [],  # [{"name": "Verse 1", "start_s": 12.5}] filled by the user / from listening
            "suno": {"model": None, "credits_budget": 120},
            **({"creative": {"atoms": "on"}} if atoms else {}),  # P6: sp.py new --atoms opens the atom layer for this song only
        },
    )
    return proj


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name", help="歌名（用作目录名）")
    ap.add_argument("--genre", help="流派模板 id（references/genre-templates/*.yaml）、技术档案 id（references/tech-profiles.yaml）或流派视图 id")
    ap.add_argument("--mode", choices=["A", "B"], default="B", help="A=有素材投喂, B=零投喂")
    ap.add_argument("--base", help="项目根目录（默认 <工作区>\\projects）")
    ap.add_argument("--quick", action="store_true",
                    help="快速试样模式：设计区只要求 3a 音步、3b 四角色、3c 题眼与动机；进冲发行轮次时把 project.json 的 workflow 改成 full")
    ap.add_argument("--atoms", action="store_true",
                    help="开原子流程（开关 atoms）：建 brief-atoms.md、compose-spec.yaml、atoms-matrix.yaml，并在 project.json "
                         "写 creative.atoms=on。2026-11-23 起 suno-producer 写新歌默认加；别的 skill 调用、"
                         "用户说这首用旧流程、用 Voice 或翻唱的歌不加（references/atoms-flow.md）")
    args = ap.parse_args(argv)
    proj = create_project(args.name, args.genre, args.mode, args.base, "quick" if args.quick else "full", atoms=args.atoms)
    print(f"已创建: {proj}" + ("（快速试样模式）" if args.quick else ""))
    if args.atoms:
        if all((proj / "02_brief" / n).exists() for n in ("brief-atoms.md", "compose-spec.yaml", "atoms-matrix.yaml")):
            print("这首打开了原子层：02_brief/ 里有 brief-atoms.md、compose-spec.yaml、atoms-matrix.yaml（流程见 references/atoms-flow.md）")
        try:
            from creative_switches import enabled, load

            if not enabled("atoms", proj):
                if "atoms" not in load():
                    print("提醒：switches.yaml 里没有 atoms 这一项（旧版本的部署），project.json 的覆盖不生效；"
                          "先在 references/creative/switches.yaml 末尾加一行 atoms: on")
                else:
                    print('提醒：总开关 divergence 关着，这首的原子层不会生效。在 project.json 的 creative 里加 "divergence": "on" 可以打开，'
                          "但这首的整个发散层（分档、账本比较、策略卡等）也会一起打开")
        except Exception:  # noqa: BLE001
            pass
    print(f"把 Suno 下载的文件放进: {proj / 'inbox'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
