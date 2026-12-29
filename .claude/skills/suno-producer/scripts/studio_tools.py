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
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import SUNO_ROOT, find_tool, now_iso, sha256_file, write_json  # noqa: E402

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
    "mg_python": (f".venv-mg/{SCRIPTS}/python{EXE}", "参考母带环境的 Python（Matchering 2.1，GPL-3.0，只在自己的环境里跑）"),
    "post_python": (f".venv-post/{SCRIPTS}/python{EXE}", "后期模型环境的 Python（SubRoformer 四轨分离、dettato 扒带、lv-chordia 和弦；听感距离和音高投票也用它，都是可选）"),
    "post_models": (".models-post", "后期模型权重目录（subroformer、dettato；lv-chordia 的权重在 .venv-post 里）"),
    "subroformer_repo": ("tools/SubRoformer", "SubRoformer 代码目录"),
}

EXTRA_DIRS: dict[str, tuple[str, str]] = {
    "jsfx_dir": ("第二个 JSFX 目录", "REAPER 自带的 Effects 里没有的 JSFX 到这里找（sp.py session-mix）"),
}

# 依据是 license_urls 里的几页，license_read 那天读的。sha256 是当时本机那份权重：文件换过，结论就不能照搬（见 sep_license）。
LICENSE_KEYS = ("code_license", "weights_license", "release_ok", "license_note", "license_urls", "license_read")
_DEMUCS_LICENSE = {
    "code_license": "MIT", "weights_license": "不在 MIT 范围内，只供科研", "release_ok": "no", "license_read": "2026-12-28",
    "license_note": "代码是 MIT，但作者 2022-05-23 在 327 号 issue 里说权重不在 MIT 范围内、只供科研",
    "license_urls": ["https://github.com/facebookresearch/demucs/issues/327", "https://raw.githubusercontent.com/adefossez/demucs/main/README.md"],
}
# 分离模型：键 → (audio-separator 模型文件名, 需要在模型目录里存在的文件, 输出轨, 说明)
SEP_MODELS: dict[str, dict] = {
    "vocals": {
        "model": "vocals_mel_band_roformer.ckpt",
        "files": ["vocals_mel_band_roformer.ckpt", "vocals_mel_band_roformer.yaml"],
        "stems": ["vocals", "instrumental"],
        "note": "MelBand Roformer：人声 / 伴奏二分，人声最干净",
        # 许可
        "code_license": "MIT", "weights_license": "MIT", "release_ok": "yes", "license_read": "2026-12-28",
        "license_note": "模型作者 Kim（KimberleyJSN）的模型页写的是 MIT；以前写过 gpl-3.0，2026-04-22 改成 MIT",
        "license_urls": ["https://huggingface.co/KimberleyJSN/melbandroformer", "https://github.com/nomadkaraoke/python-audio-separator"],
        "sha256": {"vocals_mel_band_roformer.ckpt": "87201f4d31afb5bc79993230fc49446918425574db48c01c405e44f365c7559e"},
    },
    "6stem": {
        "model": "htdemucs_6s.yaml",
        "files": ["htdemucs_6s.yaml"],  # 另需 yaml 里列出的 .th 权重，separate.py 会逐个核对
        "stems": ["vocals", "drums", "bass", "guitar", "piano", "other"],
        "note": "Demucs v4 htdemucs_6s：人声、鼓、贝斯、吉他、钢琴、其他",
        # 许可
        **_DEMUCS_LICENSE, "sha256": {"5c90dfd2-34c22ccb.th": "34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd"},
    },
    "4stem": {
        "model": "htdemucs_ft.yaml",
        "files": ["htdemucs_ft.yaml"],
        "stems": ["vocals", "drums", "bass", "other"],
        "note": "Demucs v4 htdemucs_ft：人声、鼓、贝斯、其他（SubRoformer 用不了时的退路，慢四倍）",
        # 许可
        **_DEMUCS_LICENSE, "sha256": {"f7e0c4bc-ba3fe64a.th": "ba3fe64ae8ef66ac9a4857222ce48efbdc5eb3ad375cb79dd13debee5aaa4066",
                                      "d12395a8-e57c48e6.th": "e57c48e6b0e38af4f7118d7bd08c49f0a0c0edf7d09143bdd902ea0d237303e6",
                                      "92cfc3b6-ef3bcb9c.th": "ef3bcb9c8b40d14ae5d51b6db2587339cc12c6b77c0be151ce6d69002e087bf2",
                                      "04573f0d-f3cf25b2.th": "f3cf25b222c4eed7cd49dd8b2c9597d50c18bd154090f7b919cfa5f93cf22c49"},
    },
    "4stem-sub": {
        "model": "subroformer_base_4stem_1400000_ema_fp16.safetensors", "dir": "subroformer",
        "files": ["checkpoints/subroformer_base_4stem_1400000_ema_fp16.safetensors", "configs/sbroformer_base_4stem.yaml"],
        "stems": ["vocals", "drums", "bass", "other"],
        "note": "SubRoformer base：人声、鼓、贝斯、其他（四轨，原生 48 kHz）",
        "code_license": "MIT", "weights_license": "MIT", "release_ok": "yes", "license_read": "2026-12-28",
        "license_note": "作者的模型页写的是 MIT、可以商用；训练数据里有 MUSDB18-HQ，那套数据本身只许非商业使用，作者提醒使用的人自己核对",
        "license_urls": ["https://huggingface.co/archimickey/SubRoformer", "https://github.com/ArchiMickey/SubRoformer"],
        "sha256": {"checkpoints/subroformer_base_4stem_1400000_ema_fp16.safetensors": "1cdcafa9fd84a0a78df71b159c8896040a57d1ab5d6c783154c078952521ad0b"},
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
                out.update({k: v for k, v in data.items() if (k in KEYS or k in EXTRA_DIRS) and v})
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] studio-tools.yaml 读不了，用默认路径: {e}", file=sys.stderr)
    for k in [*KEYS, *EXTRA_DIRS]:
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


def extra_dir(key: str) -> Path | None:
    """EXTRA_DIRS 里的一个目录。没写，或者写的目录不在，都返回 None。"""
    v = _overrides().get(key)
    p = SUNO_ROOT / str(v) if v else None
    return p if p and p.is_dir() else None


def env_version(py: Path, dist: str) -> str | None:
    """独立环境里装的某个包是什么版本：读安装目录的名字，不启动那个环境。没装返回 None。dist 写横线还是下划线都行。"""
    root, dist = Path(py).parent.parent, dist.replace("-", "_")  # 安装目录的名字一律是下划线
    for d in sorted([*root.glob(f"Lib/site-packages/{dist}-*.dist-info"), *root.glob(f"lib/python*/site-packages/{dist}-*.dist-info")], reverse=True):
        return d.name[len(dist) + 1: -len(".dist-info")]
    return None


def last_json(text: str) -> dict | None:
    """独立环境里的工人脚本把结果写成最后一行 JSON，这里把它取出来。没有就返回 None。"""
    for ln in reversed((text or "").splitlines()):
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except ValueError:
                return None
    return None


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


def sep_models_dir(key: str) -> Path | None:
    """这个分离模型的权重放在哪个目录；目录不存在就是 None。"""
    sub = SEP_MODELS[key].get("dir")
    d = tool("post_models") if sub else tool("sep_models")
    return (d / sub if (d / sub).is_dir() else None) if d and sub else d


def sep_model_ready(key: str) -> tuple[bool, str]:
    """分离模型文件是否已在模型目录里（不联网、不下载）。Demucs 的 yaml 还要核对它列出的权重文件。"""
    spec = SEP_MODELS[key]
    models = sep_models_dir(key)
    if spec.get("dir"):
        lacks = [f"{k}（{studio_paths()[k]}）" for k in ("post_python", "subroformer_repo") if not tool(k)]
        if lacks:
            return False, "缺 " + "、".join(lacks)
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


def sep_license(key: str) -> dict:
    """一个分离模型的许可。登记为能进成品的，先核对权重还是不是读许可时那份（约 2 秒）；对不上就改成不知道。"""
    spec, models = SEP_MODELS[key], sep_models_dir(key)
    out = {k: spec[k] for k in LICENSE_KEYS}
    if out["release_ok"] == "yes":
        for name, want in spec["sha256"].items():
            if not models or not (models / name).is_file() or sha256_file(models / name) != want:
                out.update(release_ok="unknown", license_note=f"本机的 {name} 不是登记许可时那份权重，许可要重新查")
    return out


# 在分离环境（.venv-sep-gpu 或 .venv-sep）里跑。权重和它们的代码都放在用户自己的模型目录里，不随 skill 走。
# channels 2 = 立体声一起送；1 = 每个声道各算各的。chunk 是一块多少个样本，overlap 是每个样本被几块盖住。sha256 同上面，config、code 也核对。
KEYS.setdefault("post_models", (".models-post", "后期模型权重目录（anvuew-karaoke、anvuew-dereverb、smule-renaissance-small）"))
_ANVUEW = {
    "engine": "bs-roformer", "channels": 2, "rate": 44100, "batch": 2, "precision": "fp32",
    "code_license": "MIT（BS-Roformer 的网络，audio-separator 自带）", "weights_license": "GPL-3.0", "release_ok": "yes", "license_read": "2026-12-28",
    "license_note": "模型页写的是 gpl-3.0：可以商用，但再分发权重要守 GPL，所以权重不随 skill 走，要用户自己装",
}
POST_MODELS: dict[str, dict] = {
    "split": {
        **_ANVUEW, "name": "主唱与和声拆分", "note": "一条人声拆成主唱、和声两条，相加等于原轨", "dir": "anvuew-karaoke",
        "model": "karaoke_bs_roformer_anvuew.ckpt", "config": "karaoke_bs_roformer_anvuew.yaml", "chunk": 640000, "overlap": 4,
        "repo": "https://huggingface.co/anvuew/karaoke_bs_roformer", "commit": "0d4423d42e12cf2ba39ae09171028507b8a2a7be",
        "license_urls": ["https://huggingface.co/anvuew/karaoke_bs_roformer"],
        "sha256": {"karaoke_bs_roformer_anvuew.ckpt": "206d04757cb5f75ca3b55f8a0a48f5c26aa2351d4ff3c7adbfc9affa30ea3ae4",
                   "karaoke_bs_roformer_anvuew.yaml": "5cb3f127ecbc6a8e37f31ea7e05f60f360a44da43e857bde805b7b68558f6338"},
    },
    "dereverb": {
        **_ANVUEW, "name": "去混响", "note": "把人声里的混响拿掉，可以只拿一部分", "dir": "anvuew-dereverb",
        "model": "dereverb_bs_roformer_anvuew_sdr_22.5050.ckpt", "config": "config.yaml", "chunk": 448000, "overlap": 2,
        "repo": "https://huggingface.co/anvuew/dereverb_bs_roformer", "commit": "bd5c6b55a429b4b74ce85fe5dcb690cfe36d91ec",
        "license_urls": ["https://huggingface.co/anvuew/dereverb_bs_roformer"],
        "sha256": {"dereverb_bs_roformer_anvuew_sdr_22.5050.ckpt": "b4dfa4c4aa251c0afc303e5d512d904a1c2255e51d8d0dbfbddb18d740563d42",
                   "config.yaml": "5022524393c946974ec160df81b82299cd0055fb1f1b51058cb251098d9a01b7"},
    },
    "restore": {
        "name": "人声修复", "note": "Smule Renaissance Small：补糊掉的字头和高频，只混进去一部分", "dir": "smule-renaissance-small", "engine": "srs", "channels": 1, "rate": 48000,
        "batch": 1, "precision": "fp32", "normalize": True, "model": "smule-renaissance-small.pt", "code": "model.py", "chunk": 1441792, "overlap": 2,
        "repo": "https://huggingface.co/smulelabs/Smule-Renaissance-Small", "commit": "12024e3250ace99e566662a2963e6158d104e69c",
        "code_license": "MIT", "weights_license": "MIT", "release_ok": "yes", "license_read": "2026-12-28", "license_note": "模型页和 LICENSE 都是 MIT，Copyright (c) 2025 smulelabs",
        "license_urls": ["https://huggingface.co/smulelabs/Smule-Renaissance-Small", "https://github.com/smulelabs/smule-renaissance"],
        "sha256": {"smule-renaissance-small.pt": "dd73b487ed058fdea66a25915f9f5a50b3d2dd97c03480f268a1d50a00fe2b06",
                   "model.py": "fa7e05ddbbae180de96142fe70f7815ee0b322a2c03fdc0d73fc60e91884ffa2"},
    },
}


def post_model_dir(key: str) -> Path:
    return studio_paths()["post_models"] / POST_MODELS[key]["dir"]


def post_model_ready(key: str) -> tuple[bool, str]:
    """这个人声模型能不能跑（不联网、不下载）。code 是模型作者的程序，会被执行，所以必须和登记时读过的那份一样。"""
    spec, d = POST_MODELS[key], post_model_dir(key)
    missing = [spec[k] for k in ("model", "config", "code") if spec.get(k) and not (d / spec[k]).is_file()]
    if missing:
        return False, f"{d} 里缺 {'、'.join(missing)}"
    if spec.get("code") and sha256_file(d / spec["code"]) != spec["sha256"][spec["code"]]:
        return False, f"{d / spec['code']} 和登记时读过的那份不一样，不运行它"
    if not sep_python_best():
        return False, "缺分离环境（.venv-sep-gpu 或 .venv-sep）"
    return True, spec["note"]


def post_model_license(key: str) -> dict:
    """同 sep_license：权重和读许可时那份对不上，就改成不知道。"""
    spec, d = POST_MODELS[key], post_model_dir(key)
    out = {k: spec[k] for k in LICENSE_KEYS}
    for name, want in spec["sha256"].items():
        if not (d / name).is_file() or sha256_file(d / name) != want:
            out.update(release_ok="unknown", license_note=f"本机的 {name} 不是登记许可时那份，许可要重新查")
    return out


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
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, cwd=str(cwd) if cwd else None, env=full_env)
    except subprocess.TimeoutExpired as e:
        if log_path:
            got = [x.decode("utf-8", "replace") if isinstance(x, bytes) else x or "" for x in (e.stdout, e.stderr)]
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(f"# {now_iso()} 超时 {timeout:.0f}s，进程已结束\n$ {' '.join(cmd)}\n\n--- stdout ---\n{got[0]}\n--- stderr ---\n{got[1]}\n", encoding="utf-8")
        raise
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


# 有的电脑上有别的程序会在新进程刚启动时改它能用的 CPU 核心，正好撞上 OpenMP 初始化就整个退出，一两秒的事，还没开始算。
# 出这个错才关掉核心绑定再起一次（2026-12-28 实测：启动时故意来回改，不关 16 次死 5 次，关了 24 次都正常）。
# 不能一直关：关了以后线程数不跟着能用的核心走，CPU 上慢 25% 以上（同一天实测）。
OMP_CRASH = "OMP: Error #135"
OMP_RETRY_ENV = {"KMP_AFFINITY": "disabled"}
# 别的进程崩溃（Windows 的退出码 0xC… 或者被信号杀掉）也再起一次。同一天电脑满载时 80 多次里碰到两次 0xC000070A，
# Demucs 和 SubRoformer 各一次，都死在装载模型的时候，原样重跑就好。
# 用户按 Ctrl+C（0xC000013A、−2）、被人结束的（−9、−15）不算崩溃，不再起。
CRASHED = re.compile(r"外部工具失败（(?!(?:3221225786|-2|-9|-15)）)(322[1-9]\d{6}|-\d+)）")


def run_restart(cmd, log_path: Path | None = None, timeout: float | None = None, cwd: Path | None = None, label: str = "") -> subprocess.CompletedProcess:
    """run_external，进程崩溃时再起一次。普通报错不重来，照样抛出。"""
    try:
        return run_external(cmd, log_path=log_path, timeout=timeout, cwd=cwd)
    except RuntimeError as e:
        omp = OMP_CRASH in str(e)
        if not omp and not CRASHED.search(str(e)):
            raise
        print(f"[{label or Path(str(cmd[0])).name}] {'进程刚启动就退出了（别的程序在改它能用的 CPU 核心）' if omp else '进程崩溃了（不是报错，多半是系统或显卡一时忙）'}，再起一次", flush=True)
        return run_external(cmd, log_path=log_path, timeout=timeout, cwd=cwd, env=OMP_RETRY_ENV if omp else None)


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
        add(f"分离模型 {key}", (sep_models_dir(key) or p["post_models" if SEP_MODELS[key].get("dir") else "sep_models"]) / SEP_MODELS[key]["files"][0], ok,
            "/".join(SEP_MODELS[key]["stems"]), detail + ("；分出来的轨不能进要发行的成品" if SEP_MODELS[key]["release_ok"] == "no" else ""))
    pp, dw = p["post_python"], p["post_models"] / "dettato"
    site = list(pp.parent.parent.glob("Lib/site-packages")) or list(pp.parent.parent.glob("lib/python*/site-packages"))
    add("dettato（扒带）", dw, pp.exists() and any((s / "dettato").is_dir() for s in site) and all((dw / d / "model.safetensors").is_file() for d in ("dettato", "dettato-evidence", "dettato-drums")), "单轨音频转音符和鼓点（sp.py notes）")
    add("lv-chordia（和弦）", pp, pp.exists() and any((s / "lv_chordia").is_dir() for s in site), "和弦识别的第二来源（sp.py chords 装了就默认一起听）")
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
    for k, (name, what) in EXTRA_DIRS.items():  # 写了才列
        if v := _overrides().get(k):
            add(name, SUNO_ROOT / str(v), bool(extra_dir(k)), what)
    for key, dist, name, what in (("mg_python", "matchering", "Matchering 2.1（参考母带）", "sp.py master / finish / post 的 --reference 用它，48 kHz 也能做；没装时 44.1 kHz 走主环境的 2.0.6，48 kHz 跳过"),
                                  ("post_python", "zimtohrli", "Zimtohrli（听感距离，可选）", "sp.py post 报告里多一个数：两版听起来差多少；没装就不写"),
                                  ("post_python", "swift-f0", "SwiftF0（第二个音高检测器，可选）", "sp.py vocal --tune-vote 用；没装就跳过投票")):
        v = env_version(p[key], dist) if p[key].exists() else None
        add(name, p[key], bool(v), what, v or ("环境在，但里面没有这个包" if p[key].exists() else ""))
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
    for key, spec in POST_MODELS.items():
        ok, detail = post_model_ready(key)
        add(f"人声模型 {key}", post_model_dir(key) / spec["model"], ok, f"{spec['name']}（sp.py vocal-models {key}，点名才跑）", detail)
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
