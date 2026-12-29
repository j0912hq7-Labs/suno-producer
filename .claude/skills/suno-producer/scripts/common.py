"""Shared helpers for the suno-producer scripts.

Import-time dependencies: standard library only. numpy / scipy / soundfile / yaml are
imported lazily inside the functions that need them, so `sp.py env` can still run (and
report what is missing) on a half-installed machine.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
# <workspace>\.claude\skills\suno-producer -> parents[0]=skills, [1]=.claude, [2]=<workspace>
SUNO_ROOT = Path(os.environ.get("SUNO_ROOT") or SKILL_DIR.parents[2])
PROJECTS_DIR = SUNO_ROOT / "projects"
REFERENCES_DIR = SKILL_DIR / "references"
TEMPLATES_DIR = SKILL_DIR / "templates"
GENRE_DIR = REFERENCES_DIR / "genre-templates"

AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".aiff", ".aif"}
LOSSLESS_CODEC_PREFIXES = ("pcm_", "flac", "alac")
LOSSY_PCM_PREFIXES = ("pcm_mulaw", "pcm_alaw", "pcm_vidc")
SILENT_RMS_DB = -50.0   # a stem is an empty placeholder only if BOTH gates hold; whole-file RMS alone drops sparse real stems
SILENT_PEAK_DB = -40.0

# Fallback acceptance thresholds. Unless marked "source", every number is an UNCONFIRMED
# assumption nobody has confirmed yet (see references/release-spec.md).
DEFAULT_QC = {
    "lufs_target": -14.0,           # project default since 2026-11-05 (streaming master)
    "lufs_tol": 0.5,                # source: bitwize mastering-engineer (+-0.5 dB)
    "true_peak_max_dbtp": -1.0,     # source: bitwize mastering-engineer
    "lra_lu": [3.0, 10.0],
    "plr_db": [8.0, 13.5],          # PLR = TP - I; ~13 whenever peaks sit at the ceiling
    "clip_samples_max": 0,
    "corr_min": 0.3,
    "mono_loss_warn_db": 3.0,
    "mono_loss_fail_db": 6.0,       # source: bitwize mono_fold (>6 dB band drop hard-fails)
    "dc_offset_max": 0.001,
    "internal_silence_max_s": 1.0,
    "lead_silence_max_s": 1.5,
    "tail_rms_max_db": -50.0,
    "duration_s": [120.0, 360.0],
    "bpm": None,
    "spectral_tol_db": 3.0,
    "spectral_tol_low_db": 4.0,
    "max_pre_gain_db": 9.0,         # more than this before the limiter = over-limiting risk
    "max_gain_reduction_db": 6.0,   # peak gain reduction of the limiter above this = over-limiting warning (assumption)
    "hard_gain_reduction_db": 15.0, # above this the master counts as not converged (assumption, needs sign-off)
    "stems_corr_min": 0.05,         # stems vs chosen mix: below this AND below stems_chroma_min = probably another take (assumption)
    "stems_chroma_min": 0.3,        # chroma survives regenerated stems, where waveform correlation may not (assumption)
    "stems_split_residual_max_db": -20.0,  # split sum vs a ready-made instrumental: above this the split is incomplete (assumption)
    "stems_mix_residual_warn_db": -10.0,   # stems sum vs mix: above this the README says the instrumental may be incomplete (assumption)
}

DEFAULT_MASTER = {"hpf_hz": 20.0, "eq": [], "limiter_release_ms": 150.0}

# 模型名（2026-12-22）。v6.1 和 v6.1-wild 于 2026-12-14 上线，是现在最新的非 mini 旗舰和它的探索版。
# 换代时改这里和 references/model-routing.md；生成前仍要读模型选择器（或 MCP 的 allowed_models）记实际名称。
FLAGSHIP_MODEL = "v6.1"
WILD_MODEL = "v6.1-wild"
KNOWN_MODELS = ("v6.1", "v6.1-wild", "v6", "v6-wild", "v6-mini")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def utf8_stdio() -> None:
    """Configure stdout/stderr to UTF-8 with replacement on legacy Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def db(x: float, floor: float = 1e-12) -> float:
    return 20.0 * math.log10(max(float(x), floor))


def slugify(name: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "-", name.strip())
    return s.strip("-.") or "untitled"


def find_tool(name: str) -> str | None:
    """Locate an executable: the copy install.ps1 put in tools\\ffmpeg, then PATH, then winget's install folders."""
    bundled = SUNO_ROOT / "tools" / "ffmpeg" / "bin" / (f"{name}.exe" if os.name == "nt" else name)
    if bundled.is_file():
        return str(bundled)
    hit = shutil.which(name)
    if hit:
        return hit
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            for base in (
                Path(local) / "Microsoft" / "WinGet" / "Links",
                Path(local) / "Microsoft" / "WinGet" / "Packages",
            ):
                if base.exists():
                    found = next(base.rglob(f"{name}.exe"), None)
                    if found:
                        return str(found)
    return None


def run(cmd, timeout: float | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [str(c) for c in cmd],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(map(str, cmd))}\n{proc.stderr[-2000:]}")
    return proc


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _json_default(o):
    if hasattr(o, "item"):
        return o.item()
    if hasattr(o, "tolist"):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(f"not JSON serialisable: {type(o)}")


def read_json(path: Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8-sig") as f:  # -sig: Windows PowerShell 5.1 saves UTF-8 with a BOM
        return json.load(f)


def same_file(a: Path, b: Path) -> bool:
    """Do two paths name one file? Windows answers for upper and lower case, short names and hard links; a path that is not there yet is compared by name."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(Path(a).resolve()) == os.path.normcase(Path(b).resolve())


class NotAReport(OSError):
    """报告的路径给成了声音文件的名字，或者一个文件夹。sp.py 接住它，说一句就停。"""


def write_json(path: Path, obj) -> None:
    """In one move: a full disk or a killed process leaves the old file, never half a new one. A sound file's name is refused: that is somebody's recording."""
    path = Path(path)
    if path.suffix.lower() in AUDIO_EXTS | {".mid", ".midi"}:
        raise NotAReport(f"要写的是报告（JSON），却给了声音文件的名字，没写: {path}")
    if path.is_dir():
        raise NotAReport(f"报告要写成一个 .json 文件，给的是一个文件夹，没写: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2, default=_json_default)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            os.replace(tmp, path)
        except PermissionError:               # someone is reading it: Windows then refuses the move but not the write
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def is_lossless_codec(codec: str | None) -> bool:
    c = (codec or "").lower()
    return c.startswith(LOSSLESS_CODEC_PREFIXES) and not c.startswith(LOSSY_PCM_PREFIXES)


def is_placeholder(rms_db: float, peak_db: float) -> bool:
    """Near-silent stem returned for an absent category. Shared by ingest and stems_build so they can never disagree."""
    return rms_db < SILENT_RMS_DB and peak_db < SILENT_PEAK_DB


def require_unblocked(project: Path) -> None:
    """Single-step commands must not run on a project whose last ingest was blocked."""
    spec = read_json(Path(project) / "01_analysis" / "source-spec.json") or {}
    if spec.get("blocking"):
        raise SystemExit("上一次 ingest 被阻断，先解决再继续:\n  " + "\n  ".join(spec["blocking"]))


def archive_dir(project: Path, name: str) -> Path | None:
    """Move project/<name> into project/_archive/<timestamp>/<name>. Returns the new path.

    os.rename on purpose: _archive is on the same volume, and when a file is locked (a player, REAPER) rename fails
    with the folder intact, whereas shutil.move could fall back to copy + delete and leave it half moved.
    """
    import time

    src = Path(project) / name
    if not src.exists() or not any(src.iterdir()):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = Path(project) / "_archive" / stamp / name
    n = 1
    while dst.exists():
        n += 1
        dst = Path(project) / "_archive" / f"{stamp}-{n}" / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.rename(src, dst)
    return dst


def resolve_project(arg: str) -> Path:
    p = Path(arg)
    if p.is_dir() and (p / "project.json").exists():
        return p.resolve()
    cand = PROJECTS_DIR / slugify(arg)
    if cand.is_dir() and (cand / "project.json").exists():
        return cand
    raise SystemExit(f"项目不存在: {arg}（也没有 {cand}）。先运行: sp.py new <歌名>")


def tech_profile(name: str | None) -> tuple[str, dict] | None:
    """references/tech-profiles.yaml：按档案 id 或流派视图 id 找技术档案（qc、master、family），没有返回 None。"""
    path = REFERENCES_DIR / "tech-profiles.yaml"
    if not name or not path.exists():
        return None
    import yaml

    table = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("profiles") or {}
    if name in table:
        return name, table[name]
    return next(((k, v) for k, v in table.items() if name in (v.get("views") or [])), None)


def genre_ids() -> list[str]:
    """--genre 能写的 id：配方模板在前，技术档案在后（视图 id 也认，不列）。"""
    import yaml

    out = sorted(p.stem for p in GENRE_DIR.glob("*.yaml") if not p.stem.startswith("_"))
    path = REFERENCES_DIR / "tech-profiles.yaml"
    return out + (list(((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("profiles") or {})) if path.exists() else [])


def load_genre(name: str | None) -> dict:
    data = {"id": name or "default", "qc": dict(DEFAULT_QC), "master": dict(DEFAULT_MASTER)}
    if not name:
        return data
    path = GENRE_DIR / f"{name}.yaml"
    if not path.exists():
        found = tech_profile(name)
        if not found:
            raise SystemExit(f"找不到流派模板 {name}（可用: {', '.join(genre_ids())}；流派视图 id 也可以）")
        pid, prof = found
        data["qc"].update(prof.get("qc") or {})
        data["master"].update(prof.get("master") or {})
        return {**{k: v for k, v in prof.items() if k not in ("qc", "master", "views")}, **data, "tech_profile": pid, "status": "assumption"}
    import yaml

    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for k, v in loaded.items():
        if k in ("qc", "master") and isinstance(v, dict):
            data[k].update(v)
        else:
            data[k] = v
    return data


def read_audio(path: Path):
    """Return (float32 array shaped (n, ch), sample_rate). Falls back to ffmpeg for formats libsndfile lacks."""
    import soundfile as sf

    try:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return data, sr
    except Exception:
        ffmpeg = find_tool("ffmpeg")
        if not ffmpeg:
            raise
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / "x.wav"
            run([ffmpeg, "-v", "error", "-y", "-i", path, "-c:a", "pcm_f32le", tmp])
            data, sr = sf.read(str(tmp), dtype="float32", always_2d=True)
            return data, sr


def write_wav(path: Path, data, sr: int, subtype: str = "PCM_24") -> None:
    import soundfile as sf

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), data, sr, subtype=subtype)


def true_peak_db(x, oversample: int = 4, block: int = 1 << 20) -> float:
    """Approximate ITU-R BS.1770 true peak by 4x oversampling (block-wise to bound memory)."""
    import numpy as np
    from scipy.signal import resample_poly

    n = x.shape[0]
    if n == 0:
        return -120.0
    pad = 512
    peak = 0.0
    for s in range(0, n, block):
        a, b = max(0, s - pad), min(n, s + block + pad)
        up = resample_poly(x[a:b], oversample, 1, axis=0)
        lo = (s - a) * oversample
        hi = lo + min(block, n - s) * oversample
        peak = max(peak, float(np.max(np.abs(up[lo:hi]))))
    return db(peak)


def ensure_stereo(x):
    import numpy as np

    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x[:, :2]
