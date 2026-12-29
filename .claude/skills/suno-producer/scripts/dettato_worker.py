"""扒带的小工人：在独立环境 .venv-post 里跑 dettato，由 notes.py 用 studio_tools.run_external 调。

用法（不直接用；主环境没有 torch，跑不了）
  <post_python> -I dettato_worker.py <job.json>

job.json
  weights   权重目录，里面有 dettato、dettato-evidence、dettato-drums 三个文件夹。缺文件就退出码 3，不联网取
  device    auto（默认）或 cpu。显存不够时退回 CPU
  files     [{name, audio, kind, out}]。kind 是 drums 就跑鼓模型，别的跑音高模型。每条是一件乐器的单轨

每个 out 写一份 JSON：{"notes": [[起, 止, 音高, 强度 0–1], ...], ...}，秒从音频 0 秒算。
  音高模型的“强度”是模型的把握，不是力度（出力度的那一级是分组器，本机没有它的权重）；力度由 notes.py 按音频量。
  鼓模型的“强度”就是它给的力度；它要读 7.8–20 kHz，低于 40 kHz 采样率的音频不转，写明原因。

三级里只跑前两级（音符识别、按证据修正），不跑第三级分组器：输入本来就是单轨，不需要它分乐器。
dettato 2.0.1，代码和权重都是 Apache-2.0（KobiMusic）。最后在标准输出打一行 JSON。
退出码  0 完成；1 处理失败；2 job 有误；3 缺权重。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

NEED = {"dettato": "音符", "dettato-evidence": "修正", "dettato-drums": "鼓"}
MIN_END_S = 0.03          # 音符至少 30 毫秒，和 dettato.pipeline 一样
HOST_BUF_AFTER_S = 250.0  # 比这长的歌，中间结果放内存，不占显存（dettato.pipeline 的做法）


def lacking(weights: Path, kinds) -> list[str]:
    """这批活要用、但不在的权重。"""
    dirs = ({"dettato-drums"} if "drums" in kinds else set()) | ({"dettato", "dettato-evidence"} if set(kinds) - {"drums"} else set())
    return [f"{d}/{f}（{NEED[d]}）" for d in sorted(dirs) for f in ("config.json", "model.safetensors") if not (weights / d / f).is_file()]


def pitched(models: dict, x16, dev: str) -> tuple[list, dict]:
    """音符识别 → 按证据修正。离标准音太远的先调准再认，时间换算回来。"""
    import numpy as np
    from dettato.evidence import EvidenceRepairer
    from dettato.grouper import retune
    from dettato.transcriber import Transcriber

    if "pitched" not in models:
        models["pitched"] = Transcriber.from_pretrained(dev), EvidenceRepairer.from_pretrained(dev)
    tr, rep = models["pitched"]
    cents, _, shift, r = retune.ratio(x16)
    y = retune.resample(x16, r) if shift else x16
    host = dev == "cuda" and len(y) > HOST_BUF_AFTER_S * 16000
    maps, bufs = tr.run(y, hop_frac=0.25, batch=2, taps=("hidden",), buf_device="cpu" if host else None)
    n, _, info = rep.from_run(tr, maps, bufs.pop("hidden"))
    off = np.maximum(n["offset"], n["onset"] + MIN_END_S)
    rows = [[round(float(a * r), 4), round(float(b * r), 4), int(p), round(float(s), 4)] for a, b, p, s in zip(n["onset"], off, n["pitch"], n["score"])]
    return rows, {"tuning_cents": round(float(cents), 1), "retuned": bool(shift), "dropped": int(info["dropped"]), "inserted": int(info["inserted"])}


def drums(models: dict, a, dev: str) -> tuple[list, dict]:
    from dettato.drums import MIN_SOURCE_RATE, DrumTranscriber

    if a.rate < MIN_SOURCE_RATE:
        return [], {"skipped": f"采样率 {a.rate} Hz，鼓模型要 {MIN_SOURCE_RATE} Hz 以上"}
    if "drums" not in models:
        models["drums"] = DrumTranscriber.from_pretrained(dev)
    d = models["drums"]
    hits = d.transcribe(a.at(44100))
    return [[h["onset"], h["offset"], h["pitch"], h["velocity"]] for h in hits], dict(d.last_info)


def run(job: dict) -> dict:
    import torch
    from dettato.audio import load

    done, dev = {}, "cuda" if job.get("device", "auto") != "cpu" and torch.cuda.is_available() else "cpu"
    models: dict = {}
    for f in job["files"]:
        a, t = load(f["audio"]), time.time()
        while True:
            try:
                with torch.inference_mode():
                    rows, info = drums(models, a, dev) if f["kind"] == "drums" else pitched(models, a.at(16000), dev)
                break
            except torch.cuda.OutOfMemoryError:
                models.clear()
                torch.cuda.empty_cache()
                dev = "cpu"
        Path(f["out"]).write_text(json.dumps({"notes": rows, **info}, ensure_ascii=False), encoding="utf-8")
        done[f["name"]] = {"notes": len(rows), "seconds": round(time.time() - t, 1), **info}
    return {"files": done, "device": dev, "vram_peak_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2) if torch.cuda.is_available() else None}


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
        weights, kinds = Path(job["weights"]), [f["kind"] for f in job["files"] if f["name"] and f["audio"] and f["out"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"job 读不了: {e}", file=sys.stderr)
        return 2
    lacks = lacking(weights, kinds)
    if lacks:
        print(f"{weights} 里缺 {'、'.join(lacks)}", file=sys.stderr)
        return 3
    os.environ["DETTATO_WEIGHTS"] = str(weights)  # 设了它，dettato 只读本机文件，不联网
    os.environ["HF_HUB_OFFLINE"] = "1"
    t0 = time.time()
    res = run(job)
    print(json.dumps({"seconds": round(time.time() - t0, 1), **res}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
