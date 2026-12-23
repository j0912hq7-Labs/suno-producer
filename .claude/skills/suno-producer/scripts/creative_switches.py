"""Divergence-layer switches (creativity upgrade, plan C2). Standard library plus PyYAML (already a skill dependency).

The master switch `divergence` in references/creative/switches.yaml is on by default (since 2026-11-14);
set it to off and every divergence rule is off and the skill behaves exactly like V6.1. One song can override any switch in its project.json:
    "creative": {"divergence": "on", "tiers": "off"}
A feature is active only when the master switch AND its own switch are on. The atom layer (`atoms`, on since 2026-11-23)
also needs the song to be of the atom flow: its creative.atoms, else a section matrix (see load()).

    python -I creative_switches.py [<project dir>]      # print the switches that apply
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SWITCHES = SKILL_DIR / "references" / "creative" / "switches.yaml"
MATRIX_NAME = "atoms-matrix.yaml"          # a project's 02_brief/atoms-matrix.yaml marks a song of the atom flow (P7e)
TRUE = {"on", "true", "yes", "1"}
FALSE = {"off", "false", "no", "0", ""}


def _as_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in TRUE:
        return True
    if s in FALSE:
        return False
    raise ValueError(f"开关的值只能是 on 或 off：{v!r}")


def _read_yaml(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # noqa: PLC0415

        data = yaml.safe_load(text) or {}
    except ImportError:  # flat "key: value" fallback
        data = {}
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" in line:
                k, v = line.split(":", 1)
                data[k.strip()] = v.strip()
    return {str(k): _as_bool(v) for k, v in data.items()}


def load(project: Path | str | None = None) -> dict[str, bool]:
    """Switches from switches.yaml, then the project's "creative" overrides. Missing file = everything off.

    P7e (2026-11-23, atom layer on by default): the switch `atoms` in the file says what new songs of the atom flow get; a
    song's own creative.atoms (on or off) always wins. Without that key the layer is on only for a project that has a
    section matrix (02_brief/atoms-matrix.yaml) while the file says on: an old project (no key, no matrix) stays off, and
    a call without a project (lyric_lint on its own, check-input of a loose card, sp.py switches) gets off, exactly what
    it got before the default changed."""
    sw = _read_yaml(SWITCHES) if SWITCHES.exists() else {}
    sw.setdefault("divergence", False)
    over: dict = {}
    if project:
        pj = Path(project) / "project.json"
        if pj.exists():
            over = (json.loads(pj.read_text(encoding="utf-8-sig")) or {}).get("creative") or {}
            for k, v in over.items():
                if k in sw or k == "divergence":
                    sw[k] = _as_bool(v)
    if "atoms" in sw and "atoms" not in over:
        sw["atoms"] = bool(sw["atoms"]) and bool(project) and (Path(project) / "02_brief" / MATRIX_NAME).exists()
    return sw


def file_value(name: str) -> bool | None:
    """The switch as switches.yaml writes it (no project rule); None when the file has no such switch."""
    sw = _read_yaml(SWITCHES) if SWITCHES.exists() else {}
    return sw.get(name)


def master_on(project=None) -> bool:
    return load(project).get("divergence", False)


def enabled(name: str, project=None) -> bool:
    sw = load(project)
    return bool(sw.get("divergence")) and bool(sw.get(name))


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):       # a redirected stdout (StringIO) has none
        sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    proj = argv[0] if argv else None
    sw = load(proj)
    print(f"总开关 divergence: {'on' if sw['divergence'] else 'off'}" + (f"（含 {proj} 的 project.json 覆盖）" if proj else ""))
    for k, v in sw.items():
        if k == "divergence":
            continue
        if k == "atoms" and not proj:            # P7e: without a project the file's value, and who it applies to
            fv = bool(file_value("atoms"))
            print(f"  {k:<24} {'on ' if fv else 'off'}  → 只对原子流程的歌生效（project.json 写了 creative.atoms: on，"
                  "或者有 02_brief/atoms-matrix.yaml）；老项目和不带项目时按 off")
            continue
        print(f"  {k:<24} {'on ' if v else 'off'}  → {'生效' if sw['divergence'] and v else '不生效'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
