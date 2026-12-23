"""本地分离整曲成乐器分轨（sp.py separate）。

在独立环境 .venv-sep 里用子进程调用 audio-separator（铁律 15：主环境不加载 torch），模型只从本机模型目录读，
默认不联网下载。

用法:
    sp.py separate <音频> --out <目录> [--mode vocals|6stem|4stem|full]
                   [--keep-intermediate] [--allow-download] [--sep-rate model|source] [--timeout 秒]

模式:
    vocals   MelBand Roformer：vocals、instrumental 两轨（人声最干净）
    6stem    htdemucs_6s：vocals、drums、bass、guitar、piano、other
    4stem    htdemucs_ft：vocals、drums、bass、other
    full     默认。先 MelBand 拿人声和伴奏，再对伴奏跑 htdemucs_6s 拿 drums、bass、guitar、piano、other。
             Demucs 在伴奏上分出的残余人声不算乐器轨，写到 <out>/check/<原名>_residual_vocals.wav 供检查。

输出:
    <out>/<原文件名>_<轨名>.wav     PCM 24-bit；采样率见下
    <out>/separation.json          一致性检查：各轨相加与原曲的残差 dB、每轨 RMS / 峰值、是否几乎静音
    <out>/manifest.json            工具、参数、输入 sha256、时间、输出清单（不登记素材权利，本项目约定，2026-11-24）
    <out>/logs/*.log               audio-separator 的完整输出

采样率: 两个模型都按 44100 Hz 训练。默认（--sep-rate model）audio-separator 在内部把输入换到 44100 Hz 处理并输出
44100 Hz，本脚本不再重采样，manifest 如实写出源和输出的采样率。--sep-rate source 让 audio-separator 直接按源采样率
处理和输出（模型跑在非训练采样率上，质量没验证）。

退出码: 0 完成；1 分离失败或超时；2 参数或输入有误；3 缺模型（默认不下载）；4 缺 audio-separator 环境。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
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

MODE_MODELS = {"vocals": ["vocals"], "6stem": ["6stem"], "4stem": ["4stem"], "full": ["vocals", "6stem"]}
MODE_TRACKS = {
    "vocals": ["vocals", "instrumental"],
    "6stem": ["vocals", "drums", "bass", "guitar", "piano", "other"],
    "4stem": ["vocals", "drums", "bass", "other"],
    "full": ["vocals", "instrumental", "drums", "bass", "guitar", "piano", "other"],
}
MODEL_RATE = 44100
RESIDUAL_WARN_DB = -15.0
# 送进 audio-separator 前把输入峰值压到这里，分完再按同一增益还原。它的 --normalization 只能 ≤1.0，
# 任何一轨峰值超过 1.0 就被单独缩放、打乱相对电平；商业母带解码后常有 >0 dBFS 的峰（2026-11-21 真实歌曲实测，
# 没有预留余量时 MelBand 的 vocals + instrumental 残差是 -8.9 dB）。
PRE_PEAK = 0.25
CLI_CODE = "import sys; sys.argv[0] = 'audio-separator'; from audio_separator.utils.cli import main; main()"
# 本机实测（倍实时 = 处理耗时 / 音频时长）。没有实测的写 None。
SPEED = {
    "vocals": (3.0, 4.0, "2026-11-12 本机实测：215 秒音频 MelBand 11 分 02 秒"),
    "6stem": (1.5, 2.0, "2026-11-21 本机实测：30 秒片段 htdemucs_6s 44 秒，只有这一次样本"),
    "4stem": None,
}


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


def estimate_text(mode: str, dur: float) -> str:
    keys = MODE_MODELS[mode]
    parts, lo_sum, hi_sum, known = [], 0.0, 0.0, True
    for k in keys:
        sp = SPEED.get(k)
        label = "MelBand" if k == "vocals" else ("htdemucs_6s" if k == "6stem" else "htdemucs_ft")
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
def run_stage(label: str, model: str, inp: Path, stage_dir: Path, rate: int, names: dict[str, str], log: Path,
              timeout: float) -> tuple[float, str]:
    base = sep_base_cmd()
    models = st.studio_paths()["sep_models"]
    stage_dir.mkdir(parents=True, exist_ok=True)
    cmd = base + [str(inp), "-m", model, "--model_file_dir", str(models), "--output_dir", str(stage_dir),
                  "--output_format", "WAV", "--use_soundfile", "--normalization", "1.0",
                  "--sample_rate", str(rate), "--custom_output_names", json.dumps(names), "--log_level", "info"]
    t0 = time.time()
    print(f"[{label}] 开始 {time.strftime('%H:%M:%S')}  模型 {model}  日志 {log}", flush=True)
    try:
        st.run_external(cmd, log_path=log, timeout=timeout, cwd=stage_dir)
    except subprocess.TimeoutExpired as e:
        log.parent.mkdir(parents=True, exist_ok=True)
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        log.write_text(f"# {now_iso()} 超时 {timeout:.0f}s，进程已结束\n$ {' '.join(cmd)}\n\n{out}\n{err}\n", encoding="utf-8")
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


# --------------------------------------------------------------------------------------------- main flow
def separate(a) -> int:
    src = Path(a.audio)
    if not src.is_file():
        print(f"[ERROR] 找不到音频文件: {src}", file=sys.stderr)
        return 2
    out = Path(a.out).resolve()  # 分离子进程在阶段目录里跑，相对路径会找不到输入（2026-12-22 修）
    mode = a.mode
    own_manifest = out / "manifest.json"
    prev_outputs: list[Path] = []
    if own_manifest.is_file():
        try:
            prev = read_json(own_manifest) or {}
        except Exception:  # noqa: BLE001
            prev = {}
        if not (isinstance(prev, dict) and prev.get("tool") == "sp.py separate"):
            print(f"[ERROR] {out} 里已经有别的工具写的 manifest.json，换一个 --out 目录，免得覆盖上游记录。", file=sys.stderr)
            return 2
        # 上一次 separate 的输出：这次成功后删掉，免得换了模式后旧轨（比如 drums）还留在目录里被当成新结果
        prev_outputs = [Path(o["file"]) for o in prev.get("outputs", []) if isinstance(o, dict) and o.get("file")]
    base_cmd = sep_base_cmd()
    if not base_cmd:
        p = st.studio_paths()
        print("[ERROR] 缺 audio-separator 环境，没法分离：", file=sys.stderr)
        print(f"  应该在 {p['sep_python']}（或 {p['sep_cli']}）", file=sys.stderr)
        print("  装法见 references/local-studio.md 的“安装”一节，要先经用户同意再装。本脚本不自动安装。", file=sys.stderr)
        return 4

    lacks = {k: st.sep_model_ready(k) for k in MODE_MODELS[mode]}
    lacks = {k: v[1] for k, v in lacks.items() if not v[0]}
    if lacks:
        models_dir = st.studio_paths()["sep_models"]
        print(f"[缺模型] --mode {mode} 需要的模型不在模型目录 {models_dir}：", file=sys.stderr)
        for k, why in lacks.items():
            print(f"  {k}（{st.SEP_MODELS[k]['model']}）：{why}", file=sys.stderr)
        ready = [m for m, keys in MODE_MODELS.items() if all(st.sep_model_ready(k)[0] for k in keys)]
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
    rate = MODEL_RATE if a.sep_rate == "model" else info["sample_rate"]

    out.mkdir(parents=True, exist_ok=True)
    logs = out / "logs"
    work = out / "intermediate"
    if work.exists():
        shutil.rmtree(work)
    if logs.exists():  # 只放本命令的日志，上一次的清掉，免得 manifest 列出旧日志
        shutil.rmtree(logs, ignore_errors=True)
    work.mkdir(parents=True)
    started = now_iso()
    print(f"开始 {started}  模式 {mode}  音频 {src.name}（{dur:.1f} 秒，{info['sample_rate']} Hz，{info['channels']} 声道）")
    print(estimate_text(mode, dur))
    if rate != info["sample_rate"]:
        print(f"注意：模型按 {MODEL_RATE} Hz 处理，输出是 {MODEL_RATE} Hz，源是 {info['sample_rate']} Hz。"
              f"本脚本不再重采样；要源采样率输出加 --sep-rate source（质量没验证）。")
    elif a.sep_rate == "source" and info["sample_rate"] != MODEL_RATE:
        print(f"注意：--sep-rate source，模型直接跑在 {rate} Hz（训练用 {MODEL_RATE} Hz），质量没验证，只能当素材。")

    # 输入换成 ASCII 文件名的 32-bit float WAV：同采样率、同数据，不重采样；audio-separator 的 --use_soundfile 会照着
    # 输入写 FLOAT 输出，不会被截成 16-bit，也避开中文路径。
    x_src, sr_src = read_audio(src)
    inp = work / "input.wav"
    in_peak = float(np.max(np.abs(x_src))) if x_src.size else 0.0
    pre_gain = min(1.0, PRE_PEAK / in_peak) if in_peak > 0 else 1.0
    restore = 1.0 / pre_gain
    write_wav(inp, (x_src * pre_gain).astype(np.float32), sr_src, "FLOAT")

    timing: dict[str, float] = {}
    version = None
    stems: dict[str, Path] = {}
    residual_file: Path | None = None
    try:
        if mode in ("vocals", "full"):
            names = {"Vocals": "vocals", "Other": "instrumental", "Instrumental": "instrumental"}
            dt, text = run_stage("MelBand 人声/伴奏", st.SEP_MODELS["vocals"]["model"], inp, work / "melband", rate, names,
                                 logs / "melband.log", a.timeout or default_timeout("vocals", dur))
            timing["melband_s"] = round(dt, 1)
            version = version or sep_version(text)
            stems.update(collect(work / "melband", names))
        if mode in ("6stem", "4stem", "full"):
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
    except RuntimeError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        print(f"中间文件留在 {work}，日志在 {logs}", file=sys.stderr)
        return 1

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
                          "maybe_rescaled_by_separator": bool(abs(raw_peak - 1.0) < 1e-4)}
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
        r["what"] = label
        checks[key] = r
    del sums

    primary = checks.get("delivered", {}).get("residual_db")
    incomplete = primary is not None and primary > RESIDUAL_WARN_DB

    # ------------------------------------------------------------------ 第二遍：改名写成 PCM_24
    gain = 1.0
    if peak_all > 1.0:
        gain = 0.999 / peak_all
    mono_src = info["channels"] == 1
    base = safe_base(src.stem)
    for old in prev_outputs:
        try:
            if old.is_file() and old.resolve().parent in (out.resolve(), (out / "check").resolve()):
                old.unlink()
        except OSError as e:
            print(f"[WARN] 上一次的输出删不掉（可能被占用）: {old}（{e}）", file=sys.stderr)
    outputs = []
    for t, p in all_files:
        x, sr = read_audio(p)
        if mono_src and x.shape[1] >= 2:
            x = x[:, :2].mean(axis=1, keepdims=True)
        x = x * (restore * gain)
        dst = (out / "check" if t == "residual_vocals" else out) / f"{base}_{t}.wav"
        write_wav(dst, x.astype(np.float32), sr, "PCM_24")
        outputs.append({"track": t, "file": str(dst), "name": dst.name, "sample_rate": int(sr), "channels": int(x.shape[1]),
                        "frames": int(x.shape[0]), "subtype": "PCM_24", "sha256": sha256_file(dst),
                        "role": "检查用（Demucs 在伴奏里找到的残余人声，不是乐器轨）" if t == "residual_vocals" else "分轨"})
        del x

    # ------------------------------------------------------------------ 报告
    notes = ["残差只说明各轨加起来能不能还原原曲，不说明每轨分得干不干净；串音、拖尾、乐器分错轨要靠听。"]
    if mode in ("6stem", "full"):
        notes.append("guitar / piano / other 的分界是模型猜的：合成器、弦乐、管乐常被分进 other 或 piano，只能当提示。")
    elif mode == "4stem":
        notes.append("4stem 没有吉他、钢琴轨：除人声、鼓、贝斯以外的乐器都在 other 里。")
    if mode in ("vocals", "full"):
        notes.append("MelBand 的 instrumental 是用原曲减去人声得到的，所以 vocals + instrumental 的残差天然很小。")
    if ref_resampled:
        notes.append(f"残差计算时把原曲在内存里重采样到 {sr_out} Hz 只用于比较，没有写成文件；这一步本身会带来很小的误差。")
    if gain != 1.0:
        notes.append(f"有分轨峰值超过 0 dBFS（{db(peak_all):+.2f} dBFS），所有分轨统一降了 {db(gain):.2f} dB 再写 24-bit，"
                     f"相对电平不变；残差是降增益前算的。")
    if mono_src:
        notes.append("源是单声道：audio-separator 按双声道处理，输出已折回单声道（两声道取平均）。")
    if a.sep_rate == "source" and sr_src != MODEL_RATE:
        notes.append(f"--sep-rate source：模型跑在 {sr_src} Hz（训练采样率 {MODEL_RATE} Hz），质量没验证。")
    rescaled = [t for t, s in track_stats.items() if s["maybe_rescaled_by_separator"]]
    if rescaled:
        notes.append(f"{', '.join(rescaled)} 的峰值正好是 1.0：可能被 audio-separator 单独按峰值缩过电平"
                     f"（它的 --normalization 最大只能 1.0），这几轨和其他轨的相对电平可能偏低，残差会因此变大。")
    near_silent = [t for t, s in track_stats.items() if s["near_silent"] and t != "residual_vocals"]
    if near_silent:
        notes.append(f"几乎静音的轨: {', '.join(near_silent)}（这首歌里可能没有这件乐器）。")

    sample_rate = {"source": sr_src, "output": sr_out, "model_rate": MODEL_RATE, "sep_rate": a.sep_rate,
                   "resampled_by_audio_separator": sr_out != sr_src,
                   "note": (f"audio-separator 内部把 {sr_src} Hz 换成 {sr_out} Hz 处理并输出；本脚本没有再重采样。"
                            if sr_out != sr_src else "输出采样率等于源采样率。")}
    separation = {
        "generated": now_iso(), "input": str(src), "mode": mode, "sample_rate": sample_rate,
        "tracks": track_stats, "residuals": checks, "residual_warn_db": RESIDUAL_WARN_DB,
        "incomplete": incomplete, "output_gain_db": round(db(gain), 3),
        "pre_gain_db": round(db(pre_gain), 3), "notes": notes,
        "verdict": ("分离不完整，只能当素材" if incomplete else "各轨相加能还原原曲（分得干不干净要听）"),
    }
    write_json(out / "separation.json", separation)
    models_used = [st.SEP_MODELS[k]["model"] for k in (["vocals", "6stem"] if mode == "full" else MODE_MODELS[mode])]
    manifest = {
        "tool": "sp.py separate", "script": "separate.py", "created": now_iso(), "started": started,
        "params": {"mode": mode, "sep_rate": a.sep_rate, "keep_intermediate": a.keep_intermediate,
                   "allow_download": a.allow_download, "timeout": a.timeout, "out": str(out)},
        "engine": {"audio_separator": version, "models": models_used, "command": sep_base_cmd()[:1],
                   "flags": ["--use_soundfile", "--normalization 1.0", f"--sample_rate {rate}", "--output_format WAV"]},
        "inputs": [{"path": str(src), "sha256": sha256_file(src), **info}],
        "sample_rate": sample_rate, "timing_s": timing, "outputs": outputs,
        "reports": [str(out / "separation.json")], "logs": sorted(str(p) for p in logs.glob("*.log")),
    }
    write_json(out / "manifest.json", manifest)

    if not a.keep_intermediate:
        shutil.rmtree(work, ignore_errors=True)
    chk = out / "check"
    if chk.is_dir() and not any(chk.iterdir()):
        chk.rmdir()

    print("")
    print(f"{'轨':<16}{'RMS dB':>9}{'峰值 dB':>9}  备注")
    for t, s in track_stats.items():
        mark = "几乎静音" if s["near_silent"] else ""
        if t == "residual_vocals":
            mark = (mark + " 检查用").strip()
        print(f"{t:<16}{s['rms_db']:>9.1f}{s['peak_db']:>9.1f}  {mark}")
    for k, r in checks.items():
        v = r.get("residual_db")
        print(f"残差 {r['what']}: {'n/a' if v is None else f'{v:.1f} dB'}")
    if incomplete:
        print(f"分离不完整，只能当素材（残差 {primary:.1f} dB > {RESIDUAL_WARN_DB:.0f} dB）。")
    print(f"采样率: 源 {sr_src} Hz → 输出 {sr_out} Hz。{sample_rate['note']}")
    for n in notes:
        print(f"- {n}")
    print(f"耗时: {', '.join(f'{k} {v:.1f}s' for k, v in timing.items())}")
    print(f"输出: {out}  （separation.json、manifest.json、logs\\）")
    if a.keep_intermediate:
        print(f"中间文件: {work}")
    return 0


def main(argv=None) -> int:
    _reconfigure_streams()
    ap = argparse.ArgumentParser(prog="sp.py separate", description="本地把整曲分离成乐器分轨（audio-separator，独立环境子进程）")
    ap.add_argument("audio", help="整曲音频（wav / flac / mp3 …）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--mode", choices=list(MODE_MODELS), default="full",
                    help="vocals=人声/伴奏；6stem=htdemucs_6s 六轨；4stem=htdemucs_ft 四轨；full=MelBand + 对伴奏跑 6stem（默认）")
    ap.add_argument("--keep-intermediate", action="store_true", help="保留 <out>/intermediate 里的中间文件")
    ap.add_argument("--allow-download", action="store_true", help="模型缺失时允许 audio-separator 联网下载（默认不下载，退出码 3）")
    ap.add_argument("--sep-rate", choices=["model", "source"], default="model",
                    help="model=按模型训练采样率 44100 Hz 处理和输出（默认）；source=按源采样率（质量没验证）")
    ap.add_argument("--timeout", type=float, default=None, help="每一步的超时秒数（默认按音频时长估）")
    a = ap.parse_args(argv)
    try:
        return separate(a)
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
