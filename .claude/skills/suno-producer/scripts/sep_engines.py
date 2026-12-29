"""separate.py 用的两样东西：四轨的新引擎 SubRoformer，和“只搬差值”（分轨换回源采样率，伴奏用原曲减出来）。

SubRoformer 原生 48 kHz、立体声、四轨一次出，代码和权重都是 MIT。它不走 audio-separator，在 .venv-post 里由
subroformer_worker.py 跑。只有四轨；要吉他、钢琴轨（full、6stem）仍用 Demucs。

只搬差值：MelBand 和 Demucs 都按 44.1 kHz 训练，直接喂 48 kHz 会分得差一点（数字见 references/local-studio.md）。
所以分的是一份 44.1 kHz 的副本，再把人声换回源采样率，伴奏 = 没动过的原曲 − 人声。原曲不重采样，两轨相加严格等于原曲。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import read_audio, write_wav  # noqa: E402
import studio_tools as st  # noqa: E402

SUB = "4stem-sub"      # studio_tools.SEP_MODELS 里的键
SUB_RATE = 48000
# 下面两个数是在 8 道有答案的题上定的（各轨平均 SDR，见 references/local-studio.md）
SUB_CHUNK = 192000     # 一块 4 秒。训练时是 2 秒；4 秒平均高 0.25 dB，最差的一道低 0.17，显卡上多花一两成时间。6 秒有的题比 4 秒低 1.6 dB
SUB_OVERLAP = 4        # 每 1 秒起一块。2 份快一倍，平均低 0.13 dB，最差的一道低 0.38
SUB_BATCH = 2          # 一次算两块，显存约 3.3 GB；不够时小工人自己减
SUB_PEAKS = (0.7, 1.2)  # 原曲峰值在这个范围里就按原电平喂（status: assumption）
SILENT_PEAK = 1e-6      # 峰值不到它就当静音（status: assumption）


def gpu_off(py: Path | None) -> str | None:
    """有显卡，但这个环境用不上它的原因；没有这回事就是 None。不启动那个环境：torch 是不是 CPU 版，看它自己的 version.py。"""
    if os.environ.get("CUDA_VISIBLE_DEVICES", "0").strip() in ("", "-1"):
        return "设了 CUDA_VISIBLE_DEVICES，显卡被藏起来了"
    root = Path(py).parent.parent if py else None
    for f in [*root.glob("Lib/site-packages/torch/version.py"), *root.glob("lib/python*/site-packages/torch/version.py")] if root else []:
        m = re.search(r"^cuda\b[^=\n]*=\s*(\S+)", f.read_text(encoding="utf-8", errors="replace"), re.M)
        return f"{root.name} 里装的 torch 是 CPU 版" if m and m[1] == "None" else None
    return None


def slow_here() -> str | None:
    """SubRoformer 在 CPU 上太慢（三分半的歌要一个多小时，数字见 separate.SPEED）。没有显卡可用就返回原因，有就是 None。"""
    if os.environ.get("SUNO_STUDIO_SEP_DEVICE", "").lower() == "cpu":
        why = "设了 SUNO_STUDIO_SEP_DEVICE=cpu"
    else:
        exe, why = shutil.which("nvidia-smi"), "没有找到能用的 NVIDIA 显卡"
        try:
            if exe and subprocess.run([exe, "-L"], capture_output=True, timeout=30).returncode == 0:
                why = gpu_off(st.tool("post_python"))
        except (OSError, subprocess.SubprocessError):
            pass
        if not why:
            return None
    return f"{why}，SubRoformer 在 CPU 上分一首三分半的歌要一个多小时"


def pick(engine: str, sep_env: bool | None = None) -> tuple[str, str | None]:
    """--mode 4stem 用哪个模型，返回 (SEP_MODELS 的键, 要告诉用户的话)。没点名时，SubRoformer 装齐了、又有显卡就用它；没有显卡、Demucs 也跑不了，还是用它。
    sep_env：audio-separator 的环境在不在，Demucs 要靠它；不给就自己看。"""
    if engine == "demucs":
        return "4stem", None
    ok, why = st.sep_model_ready(SUB)
    slow = slow_here() if ok else None
    demucs, lack = st.sep_model_ready("4stem")
    if not (bool(st.sep_python_best() or st.tool("sep_cli")) if sep_env is None else sep_env):
        demucs, lack = False, "缺 audio-separator 环境"
    if engine == "subroformer" or (ok and not (slow and demucs)):
        return SUB, f"{slow}。Demucs 也用不了（{lack}），只能用它，等得久一些" if slow and engine != "subroformer" else slow
    tail = "它的权重只供科研，分出来的轨不能进要发行的成品。"
    return "4stem", (f"{slow}，这次改用 Demucs htdemucs_ft。{tail}等得起就加 --engine subroformer。" if slow else
                     f"四轨默认用 SubRoformer，这台电脑上还用不了（{why}），这次改用 Demucs htdemucs_ft。{tail}")


def sub_gain(peak: float) -> float:
    """喂给 SubRoformer 之前乘多少。它按成品歌的电平训练：压到 0.25 倍，各轨平均 SDR 掉 2.0 dB（五题 0.9–2.7），0.5 倍掉 0.4 dB；太轻的歌放大到峰值 0.9。
    几乎是静音的（−120 dBFS 以下）不放大：里面没有歌，放大了只是一片噪声。"""
    return 1.0 if peak <= SILENT_PEAK or SUB_PEAKS[0] <= peak <= SUB_PEAKS[1] else 0.9 / peak


def sub_command(audio: Path, stage: Path) -> list[str]:
    """写好 job.json，返回要跑的命令。audio 要是 48 kHz 的 WAV。"""
    p, d = st.studio_paths(), st.sep_models_dir(SUB)
    checkpoint, config = st.SEP_MODELS[SUB]["files"]
    stage.mkdir(parents=True, exist_ok=True)
    job = stage / "job.json"
    job.write_text(json.dumps({
        "audio": str(audio), "out_dir": str(stage), "repo": str(p["subroformer_repo"]), "config": str(d / config), "checkpoint": str(d / checkpoint),
        "chunk": SUB_CHUNK, "overlap": SUB_OVERLAP, "batch": SUB_BATCH, "device": "cpu" if os.environ.get("SUNO_STUDIO_SEP_DEVICE", "").lower() == "cpu" else "auto"}, ensure_ascii=False), encoding="utf-8")
    return [str(p["post_python"]), "-I", "-B", "-X", "utf8", str(Path(_HERE) / "subroformer_worker.py"), str(job)]


def sub_seams(frames: int) -> list[int]:
    """SubRoformer 的块从哪些样本开始、到哪些样本结束（48 kHz，不含整首的头和尾）。"""
    return list(range(SUB_CHUNK // SUB_OVERLAP, frames, SUB_CHUNK // SUB_OVERLAP))


def two(x: np.ndarray) -> np.ndarray:
    return np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]


def carry_back(stems: dict[str, Path], residual: Path | None, x: np.ndarray, sr: int, out: Path) -> tuple[dict[str, Path], Path | None]:
    """分轨换回源采样率，差额归到伴奏和 other，写到 out。返回 (各轨, 残余人声)。

    x 是没动过的原曲 [帧, 2]，电平和 stems 一样（已经乘过输入余量）。每轨自己换算；伴奏 = 原曲 − 人声，
    other = 伴奏 − 其余乐器（− 残余人声，它单独留作检查）。所以相加严格等于原曲，各轨 22.05 kHz 以上没有的内容都在 other 里。"""
    from sac_compat import resample

    out.mkdir(parents=True, exist_ok=True)

    def back(p: Path) -> np.ndarray:
        y, r = read_audio(p)
        y = resample(two(y).astype(np.float64), r, sr)
        return y[:len(x)] if len(y) >= len(x) else np.pad(y, ((0, len(x) - len(y)), (0, 0)))

    def put(name: str, y: np.ndarray) -> Path:
        write_wav(out / f"{name}.wav", y.astype(np.float32), sr, "FLOAT")
        return out / f"{name}.wav"

    v = back(stems["vocals"])
    done, rest = {"vocals": put("vocals", v)}, x.astype(np.float64) - v
    if "instrumental" in stems:
        done["instrumental"] = put("instrumental", rest)
    if residual is not None:
        y = back(residual)
        residual, rest = put("residual_vocals", y), rest - y
    for t in stems:
        if t not in ("vocals", "instrumental", "other"):
            y = back(stems[t])
            done[t], rest = put(t, y), rest - y
    if "other" in stems:
        done["other"] = put("other", rest)
    return done, residual
