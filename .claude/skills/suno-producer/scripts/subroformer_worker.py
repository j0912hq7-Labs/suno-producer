"""四轨分离的小工人：在独立环境 .venv-post 里跑 SubRoformer，由 separate.py 用 studio_tools.run_external 调。

用法（不直接用；主环境没有 torch，跑不了）
  <post_python> -I subroformer_worker.py <job.json>

job.json
  audio       48 kHz 的 WAV。别的采样率不收：怎么换算由 separate.py 定，这里不悄悄重采样。单声道当双声道处理
  out_dir     每轨写一个 32 位浮点 WAV：vocals、drums、bass、other，长度和输入一样
  repo        SubRoformer 源码目录（不是 pip 包，运行时加进 sys.path）
  config、checkpoint   本机文件。不在就退出码 3，不联网取
  chunk       一块多少个样本，默认用配置里的 96000（2 秒，训练时的长度）
  overlap     重叠份数，默认 4：一块 4 秒就是每 1 秒起一块
  batch       一次算几块，默认 4。显存不够自动减半，减到 1 还不够就停下说明白，不悄悄换 CPU：那样一首歌要一个多小时
  device      auto（默认）或 cpu
  window      hann（默认）或 hamming（上游原来的窗，只给对比用）

和上游自带的拼法有两处不同（2026-12-28 实测见 references/local-studio.md）：
  - 窗两端归零。上游用 Hamming 窗，两端是 0.08，不是 0，块的边界上可能留一个小台阶。
  - 头尾各垫不到一块的静音，开头和结尾的样本也有同样多的块盖到。

模型代码 MIT，权重 MIT（archimickey/SubRoformer）。最后在标准输出打一行 JSON。
退出码  0 完成；1 处理失败；2 job 有误；3 缺源码、配置或权重。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"  # 只用本机文件


def chunk_starts(frames: int, size: int, hop: int) -> list[int]:
    """每块从哪个样本开始（负数是垫在开头的静音）。[0, frames) 里每个样本都正好被 size / hop 块盖到。"""
    return list(range(hop - size, frames, hop))


def window_of(kind: str, size: int):
    """拼接用的窗。hann 两端归零，hamming 两端是 0.08。"""
    import numpy as np

    a = 0.5 if kind == "hann" else 0.54
    return (a - (1 - a) * np.cos(2 * np.pi * np.arange(size) / size)).astype(np.float32)


def overlap_add(fn, x, size: int, overlap: int, batch: int, kind: str = "hann"):
    """x：[声道, 样本]。fn 吃 [块, 声道, size]，吐 [块, 轨, 声道, size]。返回 [轨, 声道, 样本]。"""
    import numpy as np

    hop, frames = size // overlap, x.shape[-1]
    starts, w = chunk_starts(frames, size, hop), window_of(kind, size)
    total = np.zeros(frames, np.float32)
    out = None
    for i in range(0, len(starts), batch):
        group = starts[i:i + batch]
        block = np.zeros((len(group), x.shape[0], size), np.float32)
        for j, s in enumerate(group):
            a, b = max(s, 0), min(s + size, frames)
            block[j, :, a - s:b - s] = x[:, a:b]
        y = fn(block)
        if not np.isfinite(y).all():
            raise RuntimeError("模型输出里有非数值")
        if out is None:
            out = np.zeros((*y.shape[1:-1], frames), np.float32)
        for j, s in enumerate(group):
            a, b = max(s, 0), min(s + size, frames)
            out[..., a:b] += y[j][..., a - s:b - s] * w[a - s:b - s]
            total[a:b] += w[a - s:b - s]
    return out / np.maximum(total, 1e-8)


def load(repo: Path, config: Path, checkpoint: Path):
    """直接用源码里的建模和读权重两个函数；不走 inference.engine，那里面缺文件会去联网取。"""
    sys.path.insert(0, str(repo))
    from subroformer.checkpoint_utils import load_model_checkpoint
    from subroformer.model_utils import build_model, load_config

    cfg = load_config(str(config))
    cfg.model.setdefault("dsp_backend", "dsp3")  # 和上游推理时的默认一样
    model = build_model(cfg)
    load_model_checkpoint(model, checkpoint)
    return model.eval(), cfg


def separate(job: dict) -> dict:
    import numpy as np
    import soundfile as sf
    import torch

    x, sr = sf.read(job["audio"], dtype="float32", always_2d=True)
    model, cfg = load(Path(job["repo"]), Path(job["config"]), Path(job["checkpoint"]))
    rate, size, names = int(cfg.audio.sample_rate), int(job.get("chunk") or cfg.audio.chunk_size), [str(s) for s in cfg.training.instruments]
    if sr != rate:
        raise SystemExit(f"输入是 {sr} Hz，这个模型只收 {rate} Hz")
    x = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]
    overlap, batch = int(job.get("overlap", 4)), int(job.get("batch", 4))
    use_gpu = job.get("device", "auto") != "cpu" and torch.cuda.is_available()

    def go(dev: str, batch: int):
        model.to(dev)
        amp = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16) if dev == "cuda" and job.get("precision") != "fp32" else None

        def fn(block):
            with torch.inference_mode(), torch.autocast(dev, dtype=amp or torch.bfloat16, enabled=amp is not None):
                y = model(torch.from_numpy(block).to(dev))
            return y.float().cpu().numpy()

        return overlap_add(fn, x.T, size, overlap, batch, job.get("window", "hann"))

    tries = [("cuda", b) for b in dict.fromkeys((batch, max(1, batch // 2), 1))] if use_gpu else [("cpu", 1)]
    y = peak = None
    for dev, b in tries:
        try:
            if dev == "cuda":
                torch.cuda.reset_peak_memory_stats()
            t0 = time.time()
            y = go(dev, b)
            secs = time.time() - t0
            peak = round(torch.cuda.max_memory_allocated() / 1e9, 2) if dev == "cuda" else None
            break
        except torch.cuda.OutOfMemoryError:
            model.to("cpu")
        torch.cuda.empty_cache()  # 出了 except 才放得掉：异常还在时，它牵着那几块显存
    if y is None:
        raise SystemExit("显存不够，一次只算一块也放不下（要约 2 GB）。关掉别的用显卡的程序再跑，或者改用 --engine demucs")
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    for name, stem in zip(names, y):
        sf.write(out / f"{name}.wav", stem.T, rate, subtype="FLOAT")
    return {"stems": names, "sample_rate": rate, "frames": int(x.shape[0]), "device": dev, "batch": b, "overlap": overlap, "chunk": size,
            "infer_s": round(secs, 1), "vram_peak_gb": peak, "torch": torch.__version__}


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    try:
        job = json.loads(Path(argv[0]).read_text(encoding="utf-8-sig"))
        need = {k: Path(job[k]) for k in ("audio", "repo", "config", "checkpoint")}
        job["out_dir"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"job 读不了: {e}", file=sys.stderr)
        return 2
    lacks = [str(p) for k, p in need.items() if k != "audio" and not p.exists()]
    if lacks:
        print("缺 " + "、".join(lacks), file=sys.stderr)
        return 3
    t0 = time.time()
    res = separate(job)
    print(json.dumps({"seconds": round(time.time() - t0, 1), **res}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
