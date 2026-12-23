"""本地工作室工具定位（sp.py tools）。

suno-producer 调用的本地音乐软件不装在主环境 .venv 里：分离、换声、音频转 MIDI 这类要 torch 或
tensorflow 的工具各自装在独立环境里，由本 skill 用子进程调用（铁律 15：主环境的新脚本只用
numpy、scipy、soundfile、pyloudnorm、PyYAML、soxr；重依赖只能作为外部命令行工具调用）。

本文件只负责“工具在哪、能不能用”，不安装任何东西。缺的工具由用户确认后再装，装法写在
references/local-studio.md。

路径可以用工作区根目录下的 studio-tools.yaml 覆盖（键名同 KEYS），例如:
    sep_python: D:/envs/sep/Scripts/python.exe
也可以用环境变量 SUNO_STUDIO_<键名大写> 覆盖。

用法:
    sp.py tools            打印本地工具表，写 <工作区>/studio-tools.json
    sp.py tools --json     只打印 JSON
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import SUNO_ROOT, find_tool, now_iso, write_json  # noqa: E402

EXE = ".exe" if os.name == "nt" else ""
SCRIPTS = "Scripts" if os.name == "nt" else "bin"

# 键名 → (默认位置, 用途)。默认位置相对工作区根目录。
KEYS: dict[str, tuple[str, str]] = {
    "sep_python": (f".venv-sep/{SCRIPTS}/python{EXE}", "分离环境的 Python（audio-separator + torch CPU）"),
    "sep_cli": (f".venv-sep/{SCRIPTS}/audio-separator{EXE}", "audio-separator 命令行（MelBand Roformer / Demucs）"),
    "sep_models": (".models-sep", "分离模型目录"),
    "bp_python": (f".venv-bp/{SCRIPTS}/python{EXE}", "音频转 MIDI 环境的 Python（basic-pitch）"),
    "vc_python": (f".venv-vc/{SCRIPTS}/python{EXE}", "换声环境的 Python（Seed-VC）"),
    "vc_repo": ("tools/seed-vc", "Seed-VC 代码目录"),
    "tts_python": (f".venv-tts/{SCRIPTS}/python{EXE}", "声音克隆环境的 Python（GPT-SoVITS）"),
    "tts_repo": ("tools/GPT-SoVITS", "GPT-SoVITS 代码目录"),
    "whisper_models": ("tools/whisper-models", "whisper 模型目录（sp.py transcribe）"),
    "moss_python": (f".venv-moss/{SCRIPTS}/python{EXE}", "第二耳朵环境的 Python（MOSS-Music，torch cu128 + bitsandbytes）"),
    "moss_repo": ("tools/MOSS-Music", "MOSS-Music 代码目录"),
    "moss_model": (".models-moss/MOSS-Music-8B-Instruct", "MOSS-Music-8B-Instruct 权重（Apache-2.0，约 18 GB）"),
    "mf_python": (f".venv-mf/{SCRIPTS}/python{EXE}", "第三耳朵环境的 Python（Music Flamingo，transformers 5 + bitsandbytes）"),
    "mf_model": (".models-mf/music-flamingo-2601-hf", "Music Flamingo 2601 权重（NVIDIA 非商用许可，约 16.5 GB）"),
    "fluidsynth": (f"tools/fluidsynth/bin/fluidsynth{EXE}", "FluidSynth：用音色库把 MIDI 渲染成音频"),
    "soundfonts": ("tools/soundfonts", "SoundFont 音色库目录（.sf2 / .sf3）"),
    # post begin 2026-12-22（后期层）
    "sep_gpu_python": (f".venv-sep-gpu/{SCRIPTS}/python{EXE}", "GPU 分离环境的 Python（audio-separator + torch cu128）"),
    "notes_python": (f".venv-notes/{SCRIPTS}/python{EXE}", "扒带环境的 Python（beat_this 定拍、PESTO 基频、music21、jianpu-ly）"),
    "notes_models": (".models-notes", "扒带模型权重目录（beat_this-final0.ckpt）"),
    "musescore": (f"tools/MuseScore/bin/MuseScore4{EXE}", "MuseScore Studio 4：MIDI / MusicXML 转五线谱 PDF、分谱"),
    "lilypond": (f"tools/lilypond/bin/lilypond{EXE}", "LilyPond：配合 jianpu-ly 出简谱 PDF"),
    "sfizz": (f"tools/sfizz/bin/sfizz_render{EXE}", "sfizz：用 SFZ 采样乐器把 MIDI 渲染成音频"),
    "sfz_library": ("tools/sfz", "SFZ 采样乐器目录"),
    "vst3_dir": ("tools/vst3", "自管的 VST3 插件目录（给 REAPER 渲染用，可选）"),
    # post end 2026-12-22
}

# 分离模型：键 → (audio-separator 模型文件名, 需要在模型目录里存在的文件, 输出轨, 说明)
SEP_MODELS: dict[str, dict] = {
    "vocals": {
        "model": "vocals_mel_band_roformer.ckpt",
        "files": ["vocals_mel_band_roformer.ckpt", "vocals_mel_band_roformer.yaml"],
        "stems": ["vocals", "instrumental"],
        "note": "MelBand Roformer：人声 / 伴奏二分，人声最干净",
    },
    "6stem": {
        "model": "htdemucs_6s.yaml",
        "files": ["htdemucs_6s.yaml"],  # 另需 yaml 里列出的 .th 权重，separate.py 会逐个核对
        "stems": ["vocals", "drums", "bass", "guitar", "piano", "other"],
        "note": "Demucs v4 htdemucs_6s：人声、鼓、贝斯、吉他、钢琴、其他",
    },
    "4stem": {
        "model": "htdemucs_ft.yaml",
        "files": ["htdemucs_ft.yaml"],
        "stems": ["vocals", "drums", "bass", "other"],
        "note": "Demucs v4 htdemucs_ft：人声、鼓、贝斯、其他（四轨里最准，慢四倍）",
    },
}


def _overrides() -> dict:
    out: dict = {}
    cfg = SUNO_ROOT / "studio-tools.yaml"
    if cfg.is_file():
        try:
            import yaml  # lazy

            data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict):
                out.update({k: v for k, v in data.items() if k in KEYS and v})
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] studio-tools.yaml 读不了，用默认路径: {e}", file=sys.stderr)
    for k in KEYS:
        v = os.environ.get(f"SUNO_STUDIO_{k.upper()}")
        if v:
            out[k] = v
    return out


def studio_paths() -> dict[str, Path]:
    """每个键的候选路径（不保证存在）。"""
    ov = _overrides()
    paths = {k: Path(ov[k]) if k in ov else SUNO_ROOT / rel for k, (rel, _) in KEYS.items()}
    if not paths["fluidsynth"].exists():
        hit = shutil.which("fluidsynth")
        if hit:
            paths["fluidsynth"] = Path(hit)
    return paths


def tool(key: str) -> Path | None:
    """存在就返回路径，否则 None。"""
    p = studio_paths()[key]
    return p if p.exists() else None


def sep_python_best() -> Path | None:
    """分离用哪个 Python：GPU 环境在就用它，否则用 CPU 环境。

    studio-tools.yaml 或环境变量点名了 sep_python 时听它的；设 SUNO_STUDIO_SEP_DEVICE=cpu 可以强制走 CPU 环境。
    """
    ov = _overrides()
    p = studio_paths()
    if "sep_python" not in ov and os.environ.get("SUNO_STUDIO_SEP_DEVICE", "").lower() != "cpu" \
            and p["sep_gpu_python"].exists():
        return p["sep_gpu_python"]
    return p["sep_python"] if p["sep_python"].exists() else None


def reaper_path() -> Path | None:
    for c in (
        SUNO_ROOT / "tools" / "REAPER" / "reaper.exe",
        Path(r"C:\Program Files\REAPER (x64)\reaper.exe"),
        Path(r"C:\Program Files\REAPER\reaper.exe"),
        Path(r"C:\Program Files (x86)\REAPER\reaper.exe"),
    ):
        if c.is_file():
            return c
    hit = shutil.which("reaper")
    return Path(hit) if hit else None


def soundfont() -> Path | None:
    d = tool("soundfonts")
    if not d or not d.is_dir():
        return None
    found = sorted(list(d.glob("*.sf2")) + list(d.glob("*.sf3")))
    return found[0] if found else None


_FILTER_CACHE: dict[str, bool] = {}


def ffmpeg_has_filter(name: str) -> bool:
    if name in _FILTER_CACHE:
        return _FILTER_CACHE[name]
    ff = find_tool("ffmpeg")
    ok = False
    if ff:
        try:
            proc = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=30)
            ok = any(line.split()[1:2] == [name] for line in proc.stdout.splitlines() if line.strip())
        except Exception:  # noqa: BLE001
            ok = False
    _FILTER_CACHE[name] = ok
    return ok


def sep_model_ready(key: str) -> tuple[bool, str]:
    """分离模型文件是否已在模型目录里（不联网、不下载）。Demucs 的 yaml 还要核对它列出的权重文件。"""
    spec = SEP_MODELS[key]
    models = tool("sep_models")
    if not models:
        return False, "模型目录不存在"
    missing = [f for f in spec["files"] if not (models / f).is_file()]
    if missing:
        return False, "缺 " + ", ".join(missing)
    if spec["model"].endswith(".yaml") and key != "vocals":
        try:
            import yaml  # lazy

            data = yaml.safe_load((models / spec["model"]).read_text(encoding="utf-8")) or {}
            sigs = data.get("models") or []
            lacks = [s for s in sigs if not any(models.glob(f"{s}*.th"))]
            if lacks:
                return False, "缺权重 " + ", ".join(f"{s}.th" for s in lacks)
        except Exception as e:  # noqa: BLE001
            return False, f"yaml 读不了: {e}"
    return True, spec["note"]


def run_external(cmd, log_path: Path | None = None, timeout: float | None = None, cwd: Path | None = None,
                 env: dict | None = None) -> subprocess.CompletedProcess:
    """跑一个外部工具：输出写进日志文件（长任务不刷屏），失败时抛出并带上日志尾部。"""
    cmd = [str(c) for c in cmd]
    t0 = time.time()
    full_env = dict(os.environ)
    full_env.setdefault("PYTHONIOENCODING", "utf-8")
    ff = find_tool("ffmpeg")  # audio-separator 等工具要在 PATH 里找到 ffmpeg；工作区自带的那份不在系统 PATH 里
    if ff:
        full_env["PATH"] = str(Path(ff).parent) + os.pathsep + full_env.get("PATH", "")
    if env:
        full_env.update(env)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, cwd=str(cwd) if cwd else None, env=full_env)
    if log_path:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            f"# {now_iso()}  {time.time() - t0:.1f}s  rc={proc.returncode}\n$ {' '.join(cmd)}\n\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}\n",
            encoding="utf-8",
        )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2500:]
        raise RuntimeError(f"外部工具失败（{proc.returncode}）：{' '.join(cmd[:3])} …\n{tail}")
    return proc


def tool_status() -> list[dict]:
    p = studio_paths()
    rows: list[dict] = []

    def add(name: str, path, ok: bool, purpose: str, detail: str = "") -> None:
        rows.append({"name": name, "path": str(path) if path else None, "ok": bool(ok), "purpose": purpose,
                     "detail": detail})

    ff = find_tool("ffmpeg")
    add("ffmpeg", ff, bool(ff), "解码、格式转换、剪辑")
    add("rubberband (ffmpeg)", ff, ffmpeg_has_filter("rubberband"), "保音高变速、变调（sp.py stretch）")
    rp = reaper_path()
    add("REAPER", rp, bool(rp), "多轨工程、混音、命令行渲染（sp.py session）")
    # separate.py 用 sep_python -c 调 audio-separator；这样没有 .exe 启动器也能用
    add("audio-separator", p["sep_python"], p["sep_python"].exists(), KEYS["sep_cli"][1] + "（sp.py separate）")
    add("audio-separator GPU", p["sep_gpu_python"], p["sep_gpu_python"].exists(),
        KEYS["sep_gpu_python"][1] + "；在的话 sp.py separate 优先用它")
    for key in SEP_MODELS:
        ok, detail = sep_model_ready(key)
        add(f"分离模型 {key}", p["sep_models"] / SEP_MODELS[key]["model"], ok,
            "/".join(SEP_MODELS[key]["stems"]), detail)
    add("basic-pitch", p["bp_python"], p["bp_python"].exists(), "音频转 MIDI（sp.py audio2midi）")
    add("FluidSynth", p["fluidsynth"], p["fluidsynth"].exists(), KEYS["fluidsynth"][1] + "（sp.py render-midi）")
    sf = soundfont()
    add("SoundFont", sf, bool(sf), "FluidSynth 用的音色库")
    add("扒带环境", p["notes_python"], p["notes_python"].exists(), KEYS["notes_python"][1])
    add("MuseScore", p["musescore"], p["musescore"].exists(), KEYS["musescore"][1])
    add("LilyPond", p["lilypond"], p["lilypond"].exists(), KEYS["lilypond"][1])
    add("sfizz", p["sfizz"], p["sfizz"].exists(), KEYS["sfizz"][1])
    sfz = p["sfz_library"]
    add("SFZ 乐器", sfz, sfz.is_dir() and any(sfz.rglob("*.sfz")), KEYS["sfz_library"][1])
    vst = p["vst3_dir"]
    add("VST3（自管）", vst, vst.is_dir() and any(vst.glob("*.vst3")), KEYS["vst3_dir"][1])
    add("Seed-VC", p["vc_repo"], p["vc_python"].exists() and p["vc_repo"].exists(), "零样本换声")
    add("GPT-SoVITS", p["tts_repo"], p["tts_python"].exists() and p["tts_repo"].exists(), "声音克隆念白 / 说唱")
    wm = p["whisper_models"]
    add("whisper 模型", wm, wm.is_dir() and any(wm.iterdir()), "转写歌词、定位段落（sp.py transcribe）")
    mp, mr, mm = p["moss_python"], p["moss_repo"], p["moss_model"]
    add("MOSS-Music（第二耳朵）", mm, mp.exists() and (mr / "src").is_dir() and any(mm.glob("*.safetensors")),
        "本地音乐理解模型：逐项是否听到、口味打分、描述参考曲（sp.py ear2；要 NVIDIA 显卡）")
    fp, fm = p["mf_python"], p["mf_model"]
    add("Music Flamingo（第三耳朵）", fm, fp.exists() and any(fm.glob("*.safetensors")),
        "NVIDIA 音乐理解模型，非商用许可，只用来分析投票（sp.py ear2 --ear mf）")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sp.py tools", description="本地工作室工具表（只读，不安装）")
    ap.add_argument("--json", action="store_true", help="只打印 JSON")
    a = ap.parse_args(argv)
    rows = tool_status()
    report = {"generated": now_iso(), "suno_root": str(SUNO_ROOT), "tools": rows}
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    for r in rows:
        mark = "OK     " if r["ok"] else "missing"
        extra = f"  ({r['detail']})" if r["detail"] else ""
        print(f"[{mark}] {r['name']:<22} {r['purpose']}{extra}")
        if r["path"]:
            print(f"          {r['path']}")
    out = SUNO_ROOT / "studio-tools.json"
    write_json(out, report)
    missing = [r["name"] for r in rows if not r["ok"]]
    print(f"\n报告: {out}")
    if missing:
        print("缺的工具装法见 references/local-studio.md 的“安装”一节（要先经用户同意再装）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
