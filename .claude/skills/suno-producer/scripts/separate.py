"""本地分离整曲成乐器分轨（sp.py separate）。

在独立环境 .venv-sep 里用子进程调用 audio-separator（铁律 15：主环境不加载 torch），模型只从本机模型目录读，
默认不联网下载。

用法:
    sp.py separate <音频> --out <目录> [--mode vocals|6stem|4stem|full]
                   [--engine auto|demucs|subroformer] [--strict-sum]
                   [--keep-intermediate] [--allow-download] [--sep-rate auto|model|source|diff] [--timeout 秒]

模式:
    vocals   MelBand Roformer：vocals、instrumental 两轨（人声最干净）
    6stem    htdemucs_6s：vocals、drums、bass、guitar、piano、other
    4stem    SubRoformer（原生 48 kHz，权重 MIT）：vocals、drums、bass、other；没装齐或没有显卡时退回 Demucs htdemucs_ft
    full     默认。先 MelBand 拿人声和伴奏，再对伴奏跑 htdemucs_6s 拿 drums、bass、guitar、piano、other。
             Demucs 在伴奏上分出的残余人声不算乐器轨，写到 <out>/check/<原名>_residual_vocals.wav 供检查。

输出:
    <out>/<原文件名>_<轨名>.wav     PCM 24-bit；采样率见下
    <out>/separation.json          一致性检查：各轨相加与原曲的残差 dB、每轨 RMS / 峰值、是否几乎静音；
                                   2026-12-28 起还有分块接缝检查、每轨用的模型和许可、audio-separator 的版本和参数
    <out>/manifest.json            工具、参数、输入 sha256、时间、输出清单（不登记素材权利，本项目约定，2026-11-24）
    <out>/logs/*.log               audio-separator 的完整输出
    同一首歌再分一次，旧的一套等新的全写好、核对过才换下来，断在半路旧的还在（sep_files.py）。目录里别人的文件一个不碰：
    重名就停（退出码 2，什么都不写）；已经有不是自己建的 logs、intermediate，就另起名字。

采样率: MelBand 和 Demucs 都按 44100 Hz 训练，SubRoformer 按 48000 Hz。--sep-rate 有四个值：
    auto    默认。源是 44100 Hz 时等于 model；别的采样率等于 diff
    model   audio-separator 在内部把输入换到 44100 Hz 处理，输出 44100 Hz
    diff    只搬差值：同样按 44100 Hz 分，再把各轨换回源采样率；伴奏 = 没动过的原曲 − 人声，other 收下其余的差额，
            所以相加严格等于原曲。人声和各乐器在 22.05 kHz 以上没有内容，那部分留在伴奏和 other 里。
            补过差额以后相加永远对得上，看不出模型漏了什么，所以模型刚吐出来的那一套另外查一遍（model_check）
    source  让模型直接跑在源采样率上。48 kHz 的歌这样分，每一道有答案的题都比 diff 差一点（数字见 references/local-studio.md），只在要重做旧结果时用
    SubRoformer 遇到 48 kHz 的歌直接分；别的采样率先换成 48000 Hz 的副本，分完按 diff 换回来。

退出码: 0 完成；1 分离失败或超时；2 参数或输入有误；3 缺模型（默认不下载）；4 缺 audio-separator 环境。
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np  # noqa: E402

from common import db, is_placeholder, now_iso, read_audio, read_json, sha256_file, write_json, write_wav  # noqa: E402
import studio_tools as st  # noqa: E402
import sep_engines as se  # noqa: E402
import sep_files  # noqa: E402
from stem_origin import track_license  # noqa: E402

MODE_MODELS = {"vocals": ["vocals"], "6stem": ["6stem"], "4stem": ["4stem"], "full": ["vocals", "6stem"]}
MODE_TRACKS = {
    "vocals": ["vocals", "instrumental"],
    "6stem": ["vocals", "drums", "bass", "guitar", "piano", "other"],
    "4stem": ["vocals", "drums", "bass", "other"],
    "full": ["vocals", "instrumental", "drums", "bass", "guitar", "piano", "other"],
}
MODEL_RATE = 44100
RESIDUAL_WARN_DB = -15.0
LENGTH_WARN_S = 0.1  # 模型交回来的一轨比原曲长或短这么多秒，就算没分完整（status: assumption）
# 送进 audio-separator 前把输入峰值压到这里，分完再按同一增益还原。它的 --normalization 只能 ≤1.0，
# 任何一轨峰值超过 1.0 就被单独缩放、打乱相对电平；商业母带解码后常有 >0 dBFS 的峰（2026-11-21 真实歌曲实测，
# 没有预留余量时 MelBand 的 vocals + instrumental 残差是 -8.9 dB）。
PRE_PEAK = 0.25
CLI_CODE = "import sys; sys.argv[0] = 'audio-separator'; from audio_separator.utils.cli import main; main()"
# MelBand 一次只看 11 秒（441 × 1100 = 485100 个样本）。模型自带的配置重叠份数是 1，块和块硬拼，每 11 秒留一个台阶。
# 有的很大：一首歌的伴奏在 209 秒处一个样本跳了 −22.9 dBFS，那里的音乐只有 −33.8 dBFS，是周围最大突变的 30 倍。
# 重叠 2 份，再加 audio-separator 0.49.2 起两端归零的窗，台阶才没有；只做一样不够（2026-12-28 实测）。
# 只给 MelBand 加：Demucs 自己按 25% 重叠、三角窗交叉淡化，没有这种台阶，也不读这个开关（2026-12-28 实测：带不带这个开关，
# 六条轨逐样本相同；五件乐器在它自己的 75 处分块边界上都没有台阶）。
MELBAND_OVERLAP = 2
MELBAND_CHUNK = 485100
MELBAND_FLAGS = ["--mdxc_overlap", str(MELBAND_OVERLAP)]
SEAM_FIXED_IN = (0, 49, 2)
SEAM_CHANCE = 0.01  # 碰巧的概率小于它才说有台阶（status: assumption）
# 本机实测（倍实时 = 处理耗时 / 音频时长）。没有实测的写 None。
SPEED = {
    # 重叠 2 份以后重测；以前是 3.0–4.0（重叠 1 份，215 秒音频 11 分 02 秒）
    "vocals": (2.5, 9.0, "2026-12-28 本机 CPU 实测：Core Ultra 7 270K Plus，重叠 2 份，60 秒片段 152 秒；别的活占满 CPU 时 536 秒"),
    "6stem": (1.5, 2.0, "2026-11-21 本机实测：30 秒片段 htdemucs_6s 44 秒，只有这一次样本"),
    "4stem": None,
    se.SUB: (20.0, 30.0, "2026-12-28 本机 CPU 实测：Core Ultra 7 270K Plus，每 1 秒的歌要算一块，一块 20–28 秒，当时别的活占满 CPU"),
}
SPEED_GPU = {
    "vocals": (0.1, 0.25, "2026-12-28 本机实测：RTX 5080，重叠 2 份，177–227 秒的歌 17–30 秒；别的活占满 CPU 时 56 秒"),
    "6stem": (0.05, 0.22, "2026-12-28 本机实测：同一台、同几首歌 9–25 秒；别的活占满 CPU 时 48 秒"),
    "4stem": (0.25, 1.0, "2026-12-28 本机实测：同一台，212–227 秒的歌 56–211 秒，当时别的活占满 CPU"),
    se.SUB: (0.2, 0.6, "2026-12-28 本机实测：同一台，177–227 秒的歌 61–82 秒，当时别的活占满 CPU；短片段的时间主要花在装载模型上"),
}


def on_gpu() -> bool:
    """分离会不会走显卡环境（.venv-sep-gpu）。"""
    py = st.sep_python_best()
    return py is not None and py == st.studio_paths()["sep_gpu_python"] and not se.gpu_off(py)


# --------------------------------------------------------------------------------------------- helpers
def _reconfigure_streams() -> None:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def probe_input(path: Path) -> dict:
    import soundfile as sf

    try:
        i = sf.info(str(path))
        return {"sample_rate": int(i.samplerate), "channels": int(i.channels), "frames": int(i.frames),
                "duration_s": round(i.frames / i.samplerate, 3), "subtype": i.subtype, "format": i.format}
    except Exception:  # noqa: BLE001  (libsndfile 读不了的格式走 ffmpeg 解码)
        x, sr = read_audio(path)
        return {"sample_rate": int(sr), "channels": int(x.shape[1]), "frames": int(x.shape[0]),
                "duration_s": round(x.shape[0] / sr, 3), "subtype": None, "format": path.suffix.lstrip(".").upper()}


def estimate_text(mode: str, dur: float, keys: list[str] | None = None) -> str:
    keys = keys or MODE_MODELS[mode]
    parts, lo_sum, hi_sum, known = [], 0.0, 0.0, True
    for k in keys:
        sp = (SPEED_GPU if (se.slow_here() is None if k == se.SUB else on_gpu()) else SPEED).get(k)  # SubRoformer 看自己的环境有没有显卡
        label = {"vocals": "MelBand", "6stem": "htdemucs_6s", se.SUB: "SubRoformer"}.get(k, "htdemucs_ft")
        if sp:
            lo_sum += sp[0] * dur
            hi_sum += sp[1] * dur
            parts.append(f"{label} 约 {sp[0]:g}–{sp[1]:g} 倍实时（{sp[2]}）")
        else:
            known = False
            parts.append(f"{label} 未实测")
    head = f"预计 {lo_sum / 60:.1f}–{hi_sum / 60:.1f} 分钟" if lo_sum else "预计耗时未知"
    if lo_sum and not known:
        head += " + 未实测部分"
    return f"{head}；{'；'.join(parts)}。只能当提示。"


def default_timeout(key: str, dur: float) -> float:
    sp = SPEED.get(key)
    factor = sp[1] * 3 if sp else 20.0
    return max(900.0, dur * factor + 300.0)


def sep_base_cmd() -> list[str] | None:
    py = st.sep_python_best()
    if py:
        return [str(py), "-I", "-X", "utf8", "-c", CLI_CODE]
    cli = st.tool("sep_cli")
    return [str(cli)] if cli else None


def sep_version(log_text: str) -> str | None:
    m = re.search(r"Separator version (\S+)", log_text)
    return m.group(1) if m else None


def installed_version() -> str | None:
    """开跑前先问分离环境里装的是哪版；问不到给 None，跑完再看日志。"""
    py = st.sep_python_best()
    if not py:
        return None
    try:
        r = subprocess.run([str(py), "-I", "-c", "import importlib.metadata as m; print(m.version('audio-separator'))"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def old_window_note(version: str | None) -> str | None:
    """版本低于 0.49.2 时要说的话；够新就是 None。"""
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", version or "")
    if m and tuple(int(g or 0) for g in m.groups()) >= SEAM_FIXED_IN:
        return None
    if not m:
        return "没认出 audio-separator 的版本。低于 0.49.2 的话，人声和伴奏每 5.5 秒可能有一个台阶（咔嗒声）。"
    return (f"audio-separator 是 {version}，低于 0.49.2：老版本拼接用的窗两端不归零，人声和伴奏每 5.5 秒会留一个台阶"
            f"（咔嗒声），重叠两份也去不掉。升到 0.49.2 再分一次就没有了；升级要先经用户同意。")


def melband_seams(frames: int, overlap: int = MELBAND_OVERLAP) -> list[int]:
    """MelBand 的块从哪些样本开始、到哪些样本结束（不含整首的头和尾）。最后一块从尾巴往前取整块，所以单独多一处。"""
    if frames <= MELBAND_CHUNK:
        return []
    grid = set(range(MELBAND_CHUNK // overlap, frames, MELBAND_CHUNK // overlap))
    return sorted(n for n in grid | {frames - MELBAND_CHUNK} if 0 < n < frames)


def seam_check(x: np.ndarray, sr: int, seams: list[int], original: np.ndarray | None = None) -> dict:
    """分块的边界上有没有台阶。

    台阶是样本值突然跳一下，三阶差分会在那里冒尖。边界前后 50 毫秒里最大的那一下正好落在边界上（6 个样本以内），记一处台阶。没有台阶时
    碰上的概率只有 6 除以窗长，约 0.14%（2026-12-28 四首歌随便挑 11 万多个位置，实测 0.03%–0.15%）。原曲（同采样率）同一位置也正好
    冒尖的不算：原曲没有分块，那是鼓点，120 BPM 时每 5.5 秒正好 11 拍，边界会一直落在拍子上。
    seam 为 True：碰巧的概率（二项分布）小于 SEAM_CHANCE，40 条边界里要有 2 处。边界不到 5 处，或者边界处几乎没声音，不下结论，给 None。"""
    w = int(0.05 * sr)

    def third(v: np.ndarray) -> np.ndarray:
        return np.abs(np.diff(v if v.ndim == 2 else v[:, None], 3, axis=0)).max(axis=1)

    def top(d: np.ndarray, n: int) -> bool:
        return n < d.size - w and bool(d[n - 2:n + 4].max() >= d[n - w:n + w].max())

    d = third(x)
    at = [n for n in seams if w <= n < d.size - w and np.sqrt(np.mean(np.square(x[n - w:n + w], dtype=np.float64))) > 1e-4]
    if len(at) < 5:
        return {"seams": len(at), "steps": None, "at_s": [], "chance": None, "seam": None}
    hit = [n for n in at if top(d, n)]
    if hit and original is not None:
        o = third(original)
        # 原曲在那里也要真有动静（至少是分轨那一下的一成）；原曲一动不动时 0 也“最大”，那不算
        hit = [n for n in hit if not (top(o, n) and o[n - 2:n + 4].max() >= 0.1 * d[n - 2:n + 4].max())]
    p = 6 / (2 * w)
    chance = 1.0 - sum(math.comb(len(at), i) * p ** i * (1 - p) ** (len(at) - i) for i in range(len(hit)))
    return {"seams": len(at), "steps": len(hit), "at_s": [round(n / sr, 2) for n in hit], "chance": float(f"{max(chance, 0.0):.2g}"), "seam": bool(chance < SEAM_CHANCE)}


def safe_base(name: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" .")
    return s or "audio"


def _rms_peak(x: np.ndarray) -> tuple[float, float]:
    if x.size == 0:
        return -120.0, -120.0
    return round(db(float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))), 2), round(db(float(np.max(np.abs(x)))), 2)


def residual_db(total: np.ndarray, ref: np.ndarray) -> dict:
    n = min(total.shape[0], ref.shape[0])
    if n == 0:
        return {"residual_db": None, "frames_compared": 0}
    err = total[:n].astype(np.float64) - ref[:n].astype(np.float64)
    ref_rms = float(np.sqrt(np.mean(np.square(ref[:n], dtype=np.float64))))
    err_rms = float(np.sqrt(np.mean(np.square(err))))
    if ref_rms <= 1e-9:
        return {"residual_db": None, "frames_compared": n, "note": "参照几乎静音，没法算残差"}
    return {"residual_db": round(20 * math.log10(max(err_rms, 1e-12) / ref_rms), 2), "frames_compared": n,
            "length_diff_frames": int(total.shape[0] - ref.shape[0])}


def _to2(x: np.ndarray) -> np.ndarray:
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x[:, :2]


# --------------------------------------------------------------------------------------------- stages
# 多一个 extra：只给这一步加的参数
def run_stage(label: str, model: str, inp: Path, stage_dir: Path, rate: int, names: dict[str, str], log: Path,
              timeout: float, extra: list[str] | None = None, cmd: list[str] | None = None) -> tuple[float, str]:
    models = st.studio_paths()["sep_models"]
    stage_dir.mkdir(parents=True, exist_ok=True)
    cmd = cmd or sep_base_cmd() + [  # cmd：不走 audio-separator 的引擎自己给整条命令
        str(inp), "-m", model, "--model_file_dir", str(models), "--output_dir", str(stage_dir),
        "--output_format", "WAV", "--use_soundfile", "--normalization", "1.0",
        "--sample_rate", str(rate), "--custom_output_names", json.dumps(names), "--log_level", "info", *(extra or [])]
    t0 = time.time()
    print(f"[{label}] 开始 {time.strftime('%H:%M:%S')}  模型 {model}  日志 {log}", flush=True)
    try:
        st.run_restart(cmd, log_path=log, timeout=timeout, cwd=stage_dir, label=label)  # 刚启动就崩溃的再起一次
    except subprocess.TimeoutExpired as e:  # 日志由 run_external 写
        raise RuntimeError(f"{label} 超过 {timeout:.0f} 秒没跑完，已结束进程。可以加 --timeout 放宽。日志: {log}") from e
    dt = time.time() - t0
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    print(f"[{label}] 完成，用时 {dt:.1f} 秒", flush=True)
    return dt, text


def collect(stage_dir: Path, names: dict[str, str]) -> dict[str, Path]:
    """custom_output_names 生效时文件名就是轨名；不生效时按 audio-separator 自带长文件名里的 (Stem) 认。"""
    wanted = sorted(set(names.values()))
    found: dict[str, Path] = {}
    for w in wanted:
        p = stage_dir / f"{w}.wav"
        if p.is_file():
            found[w] = p
    lower = {k.lower(): v for k, v in names.items()}
    for p in sorted(stage_dir.glob("*.wav")):
        if p in found.values():
            continue
        m = re.search(r"_\(([^)]+)\)", p.name)
        if m and m.group(1).lower() in lower and lower[m.group(1).lower()] not in found:
            found[lower[m.group(1).lower()]] = p
    missing = [w for w in wanted if w not in found]
    if missing:
        have = ", ".join(p.name for p in stage_dir.glob("*.wav")) or "没有任何 wav"
        raise RuntimeError(f"audio-separator 没有产出 {', '.join(missing)}（目录里: {have}）")
    return found


def model_check(files: list[tuple[str, Path]], heard: np.ndarray) -> tuple[dict, list[str], set[str]]:
    """模型刚吐出来、还没换采样率也没补差额的那一套，对着它听到的那份（heard，同采样率、同电平）查一遍。

    返回 (相加差多少, 哪里没分完整, 哪几轨可能被分离器单独缩过电平)。空的、有坏值的没法用，直接抛 RuntimeError。
    伴奏本来就是原曲减人声，和人声相加差多少不算数，只记下来；它够不够长、是不是整条零，照样看。"""
    bad, sums, scaled, want = [], {}, set(), {}
    melband = "instrumental" in dict(files)
    for t, p in files:
        y, sr = read_audio(p)
        y = _to2(y)
        if not y.size or not np.isfinite(y).all():
            raise RuntimeError(f"分离器交回来的 {t} {'是空的' if not y.size else '里有坏值（NaN 或无穷大）'}，这次没分成，旧的分轨没动。再跑一次；还是这样就换一个模式或引擎。文件: {p}")
        gap = (len(y) - len(heard)) / sr
        if abs(gap) > LENGTH_WARN_S:
            bad.append(f"{t} 比原曲{'短' if gap < 0 else '长'} {abs(gap):.1f} 秒")
        if abs(float(np.max(np.abs(y))) - 1.0) < 1e-4:
            scaled.add(t)
        k = "delivered" if not melband else "stage1" if t in ("vocals", "instrumental") else "stage2"
        if t == "instrumental":
            want["stage2"] = y
        if not y.any() and want.get(k, heard).any() and t != "residual_vocals":  # 残余人声一点没有是好事；伴奏本来就是零，乐器轨也只能是零
            bad.append(f"{t} 整条是零")
        n = min(len(y), len(heard))
        sums.setdefault(k, np.zeros((len(heard), 2)))[:n] += y[:n]
    res = {k: residual_db(s, want.get(k, heard)) for k, s in sums.items()}
    for k, r in res.items():
        r["what"] = {"stage1": "MelBand 自己的 vocals + instrumental 对原曲（伴奏是减出来的，天然很小，不算数）", "stage2": "Demucs 自己的五件乐器 + 残余人声 对 MelBand 伴奏",
                     "delivered": "模型自己的各轨相加对原曲"}[k]
        if k != "stage1" and r["residual_db"] is not None and r["residual_db"] > RESIDUAL_WARN_DB:
            bad.append(f"{r['what']}差 {r['residual_db']:.1f} dB（线是 {RESIDUAL_WARN_DB:.0f}）")
    return res, bad, scaled


# --------------------------------------------------------------------------------------------- main flow
def separate(a) -> int:
    out = Path(a.out).resolve()  # 分离子进程在阶段目录里跑，相对路径会找不到输入（2026-12-22 修）
    if out.is_file():
        print(f"[ERROR] --out 要给目录，这是一个文件: {out}", file=sys.stderr)
        return 2
    again, beside = sep_files.recover(out)
    if again:
        print("上次换分轨换到一半断了，旧的一套已经放回原处。" + (f"有的位置上已经有别的文件，没盖掉，旧的放在旁边：{'、'.join(beside)}。" if beside else ""), flush=True)
    src = Path(a.audio).absolute()  # 清单里要写全：写相对路径，换个目录再跑会认成别的歌
    if not src.is_file():
        print(f"[ERROR] 找不到音频文件: {src}", file=sys.stderr)
        return 2
    mode = a.mode
    own_manifest = out / "manifest.json"
    prev: dict = {}
    if own_manifest.is_file():
        try:
            prev = read_json(own_manifest) or {}
        except Exception:  # noqa: BLE001
            prev = {}
        if not (isinstance(prev, dict) and prev.get("tool") == "sp.py separate"):
            print(f"[ERROR] {out} 里已经有别的工具写的 manifest.json，换一个 --out 目录，免得覆盖上游记录。", file=sys.stderr)
            return 2
    if a.engine == "subroformer" and mode != "4stem":
        print(f"[ERROR] SubRoformer 只有四轨，配 --mode 4stem。{mode} 用 MelBand 和 Demucs，去掉 --engine 就行。", file=sys.stderr)
        return 2
    key, engine_note = se.pick(a.engine, bool(sep_base_cmd())) if mode == "4stem" else (mode, None)
    keys = [key] if mode == "4stem" else MODE_MODELS[mode]
    sub = key == se.SUB
    base_cmd = sep_base_cmd()
    if not base_cmd and not sub:  # SubRoformer 不用 audio-separator
        p = st.studio_paths()
        print("[ERROR] 缺 audio-separator 环境，没法分离：", file=sys.stderr)
        print(f"  应该在 {p['sep_python']}（或 {p['sep_cli']}）", file=sys.stderr)
        print("  装法见 references/local-studio.md 的“安装”一节，要先经用户同意再装。本脚本不自动安装。", file=sys.stderr)
        return 4

    lacks = {k: st.sep_model_ready(k) for k in keys}
    lacks = {k: v[1] for k, v in lacks.items() if not v[0]}
    if lacks and sub:
        print(f"[缺模型] --engine subroformer 还用不了：{lacks[se.SUB]}。", file=sys.stderr)
        print("  要装哪几样见 references/local-studio.md 的“安装”一节，先经用户同意；本脚本不下载。现在能用 --engine demucs，它分出来的轨不能进要发行的成品。", file=sys.stderr)
        return 3
    if engine_note:
        print(f"注意：{engine_note}", flush=True)
    if lacks:
        models_dir = st.studio_paths()["sep_models"]
        print(f"[缺模型] --mode {mode} 需要的模型不在模型目录 {models_dir}：", file=sys.stderr)
        for k, why in lacks.items():
            print(f"  {k}（{st.SEP_MODELS[k]['model']}）：{why}", file=sys.stderr)
        ready = [m for m, ks in MODE_MODELS.items() if all(st.sep_model_ready(k)[0] for k in ks) or (m == "4stem" and st.sep_model_ready(se.SUB)[0])]
        if ready:
            print(f"  现在就能用的模式: {', '.join(ready)}", file=sys.stderr)
        else:
            print("  现在没有能用的模式。", file=sys.stderr)
        if not a.allow_download:
            print("  默认不下载。确认要联网下载时加 --allow-download（由 audio-separator 自己下载到模型目录）。",
                  file=sys.stderr)
            return 3
        print("  已加 --allow-download：audio-separator 会联网下载缺的模型文件。", file=sys.stderr)

    info = probe_input(src)
    dur = info["duration_s"]
    if info["frames"] == 0:
        print("[ERROR] 音频是空的（0 帧）", file=sys.stderr)
        return 2
    x_src, sr_src = read_audio(src)
    broken = ~np.isfinite(x_src).all(axis=1)
    if broken.any():
        print(f"[ERROR] {src.name} 里有坏值（NaN 或无穷大），第一处在 {int(np.argmax(broken)) / sr_src:.3f} 秒，一共 {int(broken.sum())} 个采样点。带着它分，出来的都是坏的：先重新导出或修好这个文件。", file=sys.stderr)
        return 2
    base = safe_base(src.stem)
    src_sha = sha256_file(src)
    names_out = [f"{base}_{t}.wav" for t in MODE_TRACKS[mode]] + ([f"check/{base}_residual_vocals.wav"] if mode == "full" else [])
    stale, kept, clash = sep_files.plan(out, prev, src, src_sha, [*names_out, sep_files.REPORT])
    if clash:
        print(f"[ERROR] {out} 里已经有 {'、'.join(clash)}。不是这个目录的清单登记过的，或者登记以后改过，或者是别的歌分出来的，怕盖掉你的文件，这次什么都没写。换一个 --out，或者先把它们移走。", file=sys.stderr)
        return 2
    model_rate = se.SUB_RATE if sub else MODEL_RATE
    sep_rate = a.sep_rate if a.sep_rate != "auto" else ("model" if info["sample_rate"] == model_rate else "diff")
    if sub:  # 它只收 48 kHz，没有别的走法
        sep_rate = "model" if info["sample_rate"] == model_rate else "diff"
        if a.sep_rate in ("model", "source") and sep_rate == "diff":
            print(f"注意：SubRoformer 只收 {model_rate} Hz，--sep-rate {a.sep_rate} 对它不起作用，按默认的走法分。", flush=True)
        if a.sep_rate == "diff":
            sep_rate = "diff"  # 采样率一样，但点了名：照样把差额归到 other
    if a.strict_sum and sep_rate == "model" and info["sample_rate"] != model_rate:
        print("注意：--strict-sum 要和原曲同采样率才能严格相等，--sep-rate model 不起作用，按 diff 分，输出是源采样率。", flush=True)
        sep_rate = "diff"
    rate = info["sample_rate"] if sep_rate == "source" else model_rate
    carry = a.strict_sum or sep_rate == "diff"

    out.mkdir(parents=True, exist_ok=True)
    logs = sep_files.own_folder(out, "logs", src, any(Path(str(f)).parent.name == "logs" for f in prev.get("logs") or []))
    work = sep_files.own_folder(out, "intermediate", src, bool((prev.get("params") or {}).get("keep_intermediate")))
    sep_files.clear(work, sep_files.WORK)
    used_logs = [logs / f"{n}.log" for n, on in (("demucs", not sub and mode != "vocals"), ("melband", mode in ("vocals", "full")), ("subroformer", sub)) if on]
    started = now_iso()
    print(f"开始 {started}  模式 {mode}  音频 {src.name}（{dur:.1f} 秒，{info['sample_rate']} Hz，{info['channels']} 声道）")
    print(estimate_text(mode, dur, keys))
    if rate != info["sample_rate"] and carry:
        print(f"注意：源是 {info['sample_rate']} Hz，模型按 {rate} Hz 分一份副本，分完各轨换回 {info['sample_rate']} Hz；原曲不重采样，差额归到伴奏和 other。")
    elif rate != info["sample_rate"]:
        print(f"注意：模型按 {rate} Hz 处理，输出是 {rate} Hz，源是 {info['sample_rate']} Hz。要源采样率输出，去掉 --sep-rate model。")
    elif rate != model_rate:
        print(f"注意：--sep-rate source，模型直接跑在 {rate} Hz（训练用 {model_rate} Hz），比默认做法分得差一点，只在要重做旧结果时用。")
    version = None if sub else installed_version()
    if "vocals" in keys and version and old_window_note(version):
        print(f"注意：{old_window_note(version)}", flush=True)

    # 输入换成 ASCII 文件名的 32-bit float WAV：同采样率、同数据，不重采样；audio-separator 的 --use_soundfile 会照着
    # 输入写 FLOAT 输出，不会被截成 16-bit，也避开中文路径。
    x_src = x_src[:, :2]  # 多于两个声道的只用前两个，报告里说一句
    inp = work / "input.wav"
    in_peak = float(np.max(np.abs(x_src))) if x_src.size else 0.0
    pre_gain = min(1.0, PRE_PEAK / in_peak) if in_peak > 0 else 1.0
    if sub and in_peak > 0:  # SubRoformer 压小了会分得更差，它也不会自己缩电平，不用留这个余量
        pre_gain = se.sub_gain(in_peak)
    restore = 1.0 / pre_gain
    if sub and sr_src != se.SUB_RATE:
        from sac_compat import resample

        write_wav(inp, resample(x_src * pre_gain, sr_src, se.SUB_RATE).astype(np.float32), se.SUB_RATE, "FLOAT")
    else:
        write_wav(inp, (x_src * pre_gain).astype(np.float32), sr_src, "FLOAT")
    sub_info: dict = {}

    # 模型听到的那份：和它吐出来的同采样率、同电平，查残差和接缝都拿它比
    heard = _to2(x_src) * pre_gain
    if rate != sr_src:
        from sac_compat import resample

        heard = resample(heard, sr_src, rate).astype(np.float32)

    timing: dict[str, float] = {}
    stems: dict[str, Path] = {}
    residual_file: Path | None = None
    try:
        if mode in ("vocals", "full"):
            names = {"Vocals": "vocals", "Other": "instrumental", "Instrumental": "instrumental"}
            # MELBAND_FLAGS：重叠 2 份，去掉每 11 秒一条的硬接缝
            dt, text = run_stage("MelBand 人声/伴奏", st.SEP_MODELS["vocals"]["model"], inp, work / "melband", rate, names,
                                 logs / "melband.log", a.timeout or default_timeout("vocals", dur), MELBAND_FLAGS)
            timing["melband_s"] = round(dt, 1)
            version = version or sep_version(text)
            stems.update(collect(work / "melband", names))
        if sub:
            names = {t: t for t in st.SEP_MODELS[key]["stems"]}
            dt, text = run_stage("SubRoformer 四轨", st.SEP_MODELS[key]["model"], inp, work / "subroformer", se.SUB_RATE, names, logs / "subroformer.log",
                                 a.timeout or default_timeout(key, dur), cmd=se.sub_command(inp, work / "subroformer"))
            timing["subroformer_s"] = round(dt, 1)
            sub_info = st.last_json(text.split("--- stderr ---")[0]) or {}
            stems.update(collect(work / "subroformer", names))
        elif mode in ("6stem", "4stem", "full"):
            key = "4stem" if mode == "4stem" else "6stem"
            demucs_in = stems["instrumental"] if mode == "full" else inp
            tracks = st.SEP_MODELS[key]["stems"]
            names = {t.capitalize(): t for t in tracks}
            if mode == "full":
                names["Vocals"] = "residual_vocals"
            dt, text = run_stage(f"Demucs {st.SEP_MODELS[key]['model']}", st.SEP_MODELS[key]["model"], demucs_in,
                                 work / "demucs", rate, names, logs / "demucs.log",
                                 a.timeout or default_timeout(key, dur))
            timing["demucs_s"] = round(dt, 1)
            version = version or sep_version(text)
            got = collect(work / "demucs", names)
            if mode == "full":
                residual_file = got.pop("residual_vocals")
            stems.update(got)
        own_res, lacking, scaled = model_check([*stems.items(), *([("residual_vocals", residual_file)] if residual_file else [])], heard)
    except RuntimeError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        print(f"中间文件留在 {work}，日志在 {logs}", file=sys.stderr)
        return 1

    seams: dict[str, dict] = {}
    for t in stems if sub else ("vocals", "instrumental") if mode in ("vocals", "full") else ():
        y, sr = read_audio(stems[t])
        seams[t] = seam_check(y * restore, sr, se.sub_seams(len(y)) if sub else melband_seams(len(y)), heard * restore)
    del heard
    if carry:
        t0 = time.time()
        stems, residual_file = se.carry_back(stems, residual_file, _to2(x_src) * pre_gain, sr_src, work / "carried")
        timing["carry_s"] = round(time.time() - t0, 1)

    # ------------------------------------------------------------------ 一致性检查（第一遍：统计 + 累加，不写文件）
    order = MODE_TRACKS[mode]
    sr_out = None
    peak_all = 0.0
    track_stats: dict[str, dict] = {}
    sums: dict[str, np.ndarray | None] = {"delivered": None, "stage1": None, "stage2": None}

    def acc(key: str, x: np.ndarray) -> None:
        cur = sums[key]
        if cur is None:
            sums[key] = x.astype(np.float64).copy()
            return
        n = max(cur.shape[0], x.shape[0])
        if cur.shape[0] < n:
            cur = np.pad(cur, ((0, n - cur.shape[0]), (0, 0)))
        cur[: x.shape[0]] += x
        sums[key] = cur

    all_files = [(t, stems[t]) for t in order] + ([("residual_vocals", residual_file)] if residual_file else [])
    for t, p in all_files:
        x, sr = read_audio(p)
        x = _to2(x)
        if sr_out is None:
            sr_out = sr
        elif sr != sr_out:
            print(f"[WARN] {t} 的采样率 {sr} 和其他轨 {sr_out} 不一样", file=sys.stderr)
        raw_peak = float(np.max(np.abs(x))) if x.size else 0.0  # audio-separator 写出的原始峰值（缩放检查用）
        x = x * restore
        lin_peak = raw_peak * restore
        peak_all = max(peak_all, lin_peak)
        rms, pk = _rms_peak(x)
        track_stats[t] = {"rms_db": rms, "peak_db": pk, "near_silent": bool(is_placeholder(rms, pk)),
                          "frames": int(x.shape[0]), "sample_rate": int(sr),
                          # audio-separator 的 --normalization 只能 ≤1：超过 1.0 的轨会被它单独缩到正好 1.0
                          "maybe_rescaled_by_separator": bool(not sub and t in scaled)}
        if mode == "vocals":
            acc("delivered", x)
        elif mode in ("6stem", "4stem"):
            acc("delivered", x)
        else:
            if t in ("vocals", "instrumental"):
                acc("stage1", x)
            if t not in ("vocals", "instrumental"):
                acc("stage2", x)
            if t != "instrumental" and t != "residual_vocals":
                acc("delivered", x)
        del x

    ref = _to2(x_src)
    ref_resampled = False
    if sr_out != sr_src:
        from sac_compat import resample

        ref = resample(ref, sr_src, sr_out).astype(np.float32)
        ref_resampled = True
    checks: dict[str, dict] = {}
    labels = {
        "vocals": {"delivered": "vocals + instrumental 对原曲"},
        "6stem": {"delivered": "六轨相加对原曲"},
        "4stem": {"delivered": "四轨相加对原曲"},
        "full": {"delivered": "交付的 vocals + drums + bass + guitar + piano + other 对原曲",
                 "stage1": "MelBand：vocals + instrumental 对原曲",
                 "stage2": "Demucs：五件乐器 + 残余人声 对 MelBand 伴奏"},
    }[mode]
    for key, label in labels.items():
        if sums[key] is None:
            continue
        if key == "stage2":
            inst, _ = read_audio(stems["instrumental"])
            r = residual_db(sums[key], _to2(inst) * restore)
        else:
            r = residual_db(sums[key], ref)
        r["what"] = label + ("（补过差额，天然很小）" if carry and not (key == "delivered" and mode == "full") else "")
        checks[key] = r
    del sums

    primary = checks.get("delivered", {}).get("residual_db")
    if primary is not None and primary > RESIDUAL_WARN_DB and not lacking:
        lacking.append(f"{checks['delivered']['what']}差 {primary:.1f} dB（线是 {RESIDUAL_WARN_DB:.0f}）")
    incomplete = bool(lacking)

    # ------------------------------------------------------------------ 第二遍：改名写成 PCM_24，先写到 work/new
    gain = 1.0
    if peak_all > 1.0:
        gain = 0.999 / peak_all
    mono_src = info["channels"] == 1
    outputs = []
    for t, p in all_files:
        x, sr = read_audio(p)
        if mono_src and x.shape[1] >= 2:
            x = x[:, :2].mean(axis=1, keepdims=True)
        x = (x * (restore * gain)).astype(np.float32)
        dst = (out / "check" if t == "residual_vocals" else out) / f"{base}_{t}.wav"
        tmp = work / "new" / dst.relative_to(out)
        write_wav(tmp, x, sr, "PCM_24")
        y, r = read_audio(tmp)
        if r != sr or y.shape != x.shape or (x.size and float(np.max(np.abs(y - np.clip(x, -1.0, 1.0)))) > 2.0 ** -22):
            raise OSError(f"{tmp.name} 写出来和算出来的不一样，磁盘可能有问题")
        outputs.append({"track": t, "file": str(dst), "name": dst.name, "sample_rate": int(sr), "channels": int(x.shape[1]),
                        "frames": int(x.shape[0]), "subtype": "PCM_24", "sha256": sha256_file(tmp),
                        "role": "检查用（Demucs 在伴奏里找到的残余人声，不是乐器轨）" if t == "residual_vocals" else "分轨"})
        del x, y

    # ------------------------------------------------------------------ 报告
    notes = ["残差只说明各轨加起来能不能还原原曲，不说明每轨分得干不干净；串音、拖尾、乐器分错轨要靠听。"]
    if lacking:
        notes.insert(0, f"分离不完整：{'；'.join(lacking)}。这几条只能当素材，换个模式或引擎再分一次。")
    if info["channels"] > 2:
        notes.append(f"源有 {info['channels']} 个声道，只用了前两个，别的声道不在任何一轨里。")
    if kept:
        notes.append(f"目录里以前分的 {len(kept)} 条是别的文件分出来的，没有动：{'、'.join(Path(o['file']).name for o in kept)}。来源和许可记在 manifest.json 的 earlier_outputs。")
    if mode in ("6stem", "full"):
        notes.append("guitar / piano / other 的分界是模型猜的：合成器、弦乐、管乐常被分进 other 或 piano，只能当提示。")
    elif mode == "4stem":
        notes.append("4stem 没有吉他、钢琴轨：除人声、鼓、贝斯以外的乐器都在 other 里。")
    if engine_note:
        notes.append(engine_note)
    if sub:
        notes.append("四轨用的是 SubRoformer（原生 48 kHz，代码和权重都是 MIT）。要单独的吉他、钢琴轨用 full 或 6stem，那两种仍然是 Demucs。")
        notes.append(f"SubRoformer 的许可：{st.SEP_MODELS[se.SUB]['license_note']}。")
        if not carry:
            notes.append("SubRoformer 四轨各算各的，相加不严格等于原曲，差多少看残差。要严格相等就加 --strict-sum，差额归到 other。")
    if carry:
        cut = f"，{min(rate, sr_src) / 2000:g} kHz 以上没有内容，那部分留在" if rate < sr_src else "；差额归到"
        equal = "严格等于原曲" if gain == 1.0 else f"等于原曲整体低 {-db(gain):.2f} 分贝，别的一样"  # 峰值超了，全部轨统一降过电平
        whole = f"人声 + 伴奏{equal}；人声加五件乐器还要加上 check 里的残余人声才等于{'原曲' if gain == 1.0 else '它'}" if mode == "full" else f"相加{equal}"
        notes.append(f"各轨是按 {rate} Hz 分好再换回 {sr_src} Hz 的{cut}{'伴奏' if mode == 'vocals' else '伴奏和 other ' if mode == 'full' else ' other '}里。原曲没有重采样，所以{whole}。" if rate != sr_src
                     else f"加了 {'--strict-sum' if a.strict_sum else '--sep-rate diff'}：{'伴奏' if mode == 'vocals' else '伴奏 = 原曲 − 人声，other' if mode == 'full' else 'other'} = {'伴奏' if mode == 'full' else '原曲'} − 其余各轨，{whole}，模型没分清的差额也在里面。")
    if mode in ("vocals", "full"):
        notes.append("MelBand 的 instrumental 是用原曲减去人声得到的，所以 vocals + instrumental 的残差天然很小。")
    if ref_resampled:
        notes.append(f"残差计算时把原曲在内存里重采样到 {sr_out} Hz 只用于比较，没有写成文件；这一步本身会带来很小的误差。")
    if gain != 1.0:
        notes.append(f"有分轨峰值超过 0 dBFS（{db(peak_all):+.2f} dBFS），所有分轨统一降了 {db(gain):.2f} dB 再写 24-bit，"
                     f"相对电平不变；残差是降增益前算的。")
    if mono_src:
        notes.append("源是单声道：audio-separator 按双声道处理，输出已折回单声道（两声道取平均）。")
    if rate != model_rate:
        notes.append(f"--sep-rate source：模型跑在 {sr_src} Hz（训练采样率 {model_rate} Hz），比默认做法分得差一点。")
    rescaled = [t for t, s in track_stats.items() if s["maybe_rescaled_by_separator"]]
    if rescaled:
        notes.append(f"{', '.join(rescaled)} 的峰值正好是 1.0：可能被 audio-separator 单独按峰值缩过电平"
                     f"（它的 --normalization 最大只能 1.0），这几轨和其他轨的相对电平可能偏低，残差会因此变大。")
    for t, s in seams.items():
        if s["seam"]:
            notes.append(f"{ {'vocals': '人声', 'instrumental': '伴奏', 'drums': '鼓', 'bass': '贝斯'}.get(t, t) }的 {s['seams']} 处分块边界里有 {s['steps']} 处台阶，可能听得到咔嗒声：{'、'.join(f'{v:g}' for v in s['at_s'][:8])} 秒。")
    if "vocals" in keys and old_window_note(version):
        notes.append(old_window_note(version))
    licenses = {k: st.sep_license(k) for k in keys}
    for o in outputs:
        o.update(track_license(keys[0] if mode == "4stem" else mode, o["track"], licenses))
        track_stats[o["track"]].update({k: o[k] for k in ("sha256", "models", "release_ok")})
    no = [o["track"] for o in outputs if o["release_ok"] == "no" and o["track"] != "residual_vocals"]
    if no:
        notes.append(f"{'、'.join(no)} 不能进要发行的成品：Demucs 的权重只供科研（依据在 separation.json 的 licenses）。自己听、扒谱、做分析可以；要发行就用 Suno 官方分轨。")
    near_silent = [t for t, s in track_stats.items() if s["near_silent"] and t != "residual_vocals"]
    if near_silent:
        notes.append(f"几乎静音的轨: {', '.join(near_silent)}（这首歌里可能没有这件乐器）。")

    sample_rate = {"source": sr_src, "output": sr_out, "model_rate": model_rate, "sep_rate": sep_rate,
                   "resampled_by_audio_separator": rate != sr_src and not sub,
                   "note": (f"audio-separator 内部把 {sr_src} Hz 换成 {sr_out} Hz 处理并输出；本脚本没有再重采样。"
                            if sr_out != sr_src else f"模型按 {rate} Hz 分，各轨再换回源采样率。" if rate != sr_src else "输出采样率等于源采样率。")}
    models_used = [st.SEP_MODELS[k]["model"] for k in keys]
    engine = {"audio_separator": version, "models": models_used, "command": [str(st.tool("post_python"))] if sub else sep_base_cmd()[:1],
              "flags": [f"一块 {se.SUB_CHUNK / se.SUB_RATE:g} 秒，重叠 {se.SUB_OVERLAP} 份，Hann 窗"] if sub else ["--use_soundfile", "--normalization 1.0", f"--sample_rate {rate}", "--output_format WAV",
                        *([f"{' '.join(MELBAND_FLAGS)} (MelBand)"] if "vocals" in keys else [])],
              **({"subroformer": sub_info} if sub else {})}
    separation = {
        "generated": now_iso(), "input": str(src), "mode": mode, "sample_rate": sample_rate, "engine": engine,
        "licenses": {st.SEP_MODELS[k]["model"]: v for k, v in licenses.items()}, "seams": seams,
        # model_residuals：模型刚吐出来那一套自己的；residuals：交付的这一套（补过差额的话天然很小）
        "tracks": track_stats, "model_residuals": own_res, "residuals": checks, "residual_warn_db": RESIDUAL_WARN_DB,
        "incomplete": incomplete, "problems": lacking, "output_gain_db": round(db(gain), 3),
        "pre_gain_db": round(db(pre_gain), 3), "notes": notes,
        "verdict": ("分离不完整，只能当素材" if incomplete else "各轨相加能还原原曲（分得干不干净要听）"),
    }
    write_json(work / "new" / "separation.json", separation)  # 先写到 work/new
    manifest = {
        "tool": "sp.py separate", "script": "separate.py", "created": now_iso(), "started": started,
        "params": {"mode": mode, "engine": a.engine, "strict_sum": a.strict_sum, "sep_rate": a.sep_rate, "keep_intermediate": a.keep_intermediate,
                   "allow_download": a.allow_download, "timeout": a.timeout, "out": str(out)},
        "engine": engine,  # 和 separation.json 同一份
        "inputs": [{"path": str(src), "sha256": src_sha, **info}],
        "sample_rate": sample_rate, "timing_s": timing, "outputs": outputs,
        "reports": [str(out / "separation.json")], "logs": [str(p) for p in used_logs],
        **({"earlier_outputs": [{**track_license((prev.get("params") or {}).get("mode"), o.get("track")), **o} for o in kept]} if kept else {}),
    }
    write_json(work / "new" / "manifest.json", manifest)
    try:
        sep_files.swap_in(work, out, stale)
    except OSError as e:
        print(f"[ERROR] 新分轨写好了，换不上去：{e}。多半是旧分轨正被播放器或编曲软件占用，关掉再跑一次。旧的一套没动，新的在 {work / 'new'}", file=sys.stderr)
        return 1
    # 新的已经换好了：收尾清不掉的（被占用）留给下次，不算失败
    for p in (logs / n for n in sep_files.LOGS):  # 上一次的日志，这次没写到的
        if p not in used_logs:
            with contextlib.suppress(OSError):
                p.unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        sep_files.clear(work, ("new", "old") if a.keep_intermediate else sep_files.WORK, done=not a.keep_intermediate)
    if any(r.startswith("check/") for r in stale) and mode != "full":  # 这个文件夹是上次 full 建的，现在空了；别人的空文件夹不碰
        with contextlib.suppress(OSError):
            (out / "check").rmdir()

    print("")
    print(f"{'轨':<16}{'RMS dB':>9}{'峰值 dB':>9}  备注")
    for t, s in track_stats.items():
        mark = "几乎静音" if s["near_silent"] else ""
        if t == "residual_vocals":
            mark = (mark + " 检查用").strip()
        print(f"{t:<16}{s['rms_db']:>9.1f}{s['peak_db']:>9.1f}  {mark}")
    for k, r in [*(own_res.items() if carry else ()), *checks.items()]:  # 补过差额的两套都报
        v = r.get("residual_db")
        print(f"残差 {r['what']}: {'n/a' if v is None else f'{v:.1f} dB'}")
    if incomplete:
        print(f"分离不完整，只能当素材：{'；'.join(lacking)}。")
    for t, s in seams.items():
        print(f"接缝 {t}：" + ("太短或太安静，没法判断" if s["seam"] is None else f"{s['seams']} 处分块边界，{s['steps']} 处有台阶"))
    print(f"采样率: 源 {sr_src} Hz → 输出 {sr_out} Hz。{sample_rate['note']}")
    for n in notes:
        print(f"- {n}")
    print(f"耗时: {', '.join(f'{k} {v:.1f}s' for k, v in timing.items())}")
    print(f"输出: {out}  （separation.json、manifest.json、{logs.name}\\）")
    if a.keep_intermediate:
        print(f"中间文件: {work}")
    return 0


def main(argv=None) -> int:
    _reconfigure_streams()
    ap = argparse.ArgumentParser(prog="sp.py separate", description="本地把整曲分离成乐器分轨（audio-separator，独立环境子进程）")
    ap.add_argument("audio", help="整曲音频（wav / flac / mp3 …）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--mode", choices=list(MODE_MODELS), default="full",
                    help="vocals=人声/伴奏；6stem=htdemucs_6s 六轨；4stem=SubRoformer 四轨；full=MelBand + 对伴奏跑 6stem（默认）")
    ap.add_argument("--engine", choices=["auto", "demucs", "subroformer"], default="auto",
                    help="4stem 用哪个引擎：auto=SubRoformer，没装齐或没有显卡就退回 Demucs（默认）；demucs=htdemucs_ft。别的模式不受影响")
    ap.add_argument("--strict-sum", action="store_true", help="相加严格等于原曲：模型没分清的差额归到 other（vocals 模式归到伴奏）")
    ap.add_argument("--keep-intermediate", action="store_true", help="保留 <out>/intermediate 里的中间文件")
    ap.add_argument("--allow-download", action="store_true", help="模型缺失时允许 audio-separator 联网下载（默认不下载，退出码 3）")
    ap.add_argument("--sep-rate", choices=["auto", "model", "source", "diff"], default="auto",
                    help="auto=源是 44100 Hz 用 model，别的用 diff（默认）；model=按 44100 Hz 处理和输出；diff=按 44100 Hz 分，换回源采样率，伴奏用原曲减出来；source=模型直接跑源采样率（分得差一点）")
    ap.add_argument("--timeout", type=float, default=None, help="每一步的超时秒数（默认按音频时长估）")
    a = ap.parse_args(argv)
    import soundfile as sf

    try:
        return separate(a)
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 1
    except (OSError, sf.SoundFileError) as e:
        print(f"[ERROR] 读写文件出错：{e}。以前分好的没动。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
