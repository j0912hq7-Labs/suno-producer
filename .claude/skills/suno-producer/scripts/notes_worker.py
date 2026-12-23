"""扒带用的模型小工人：在独立环境 .venv-notes 里跑，由 notes.py、score_build.py 用 studio_tools.run_external 调。

用法（不直接用；主环境没有 torch，跑不了）
  <notes_python> -I notes_worker.py <job.json>

job.json 的 task
  beats    beat_this（MIT，代码和权重）对整曲定拍。读 audio、checkpoint、device；写 out（JSON：beats、downbeats，秒）。
           checkpoint 只收本机文件，不在就退出码 3：beat_this 自己会联网下载，这里先挡住。
  f0       PESTO（LGPL-3，权重在那个 Python 包里）测单声部基频。读 files（[{name, audio}]）、step_ms；每个写 <out_dir>/<name>.npz：
           t（秒）、midi（浮点音高，不取整）、conf（0–1）、vol。
  jianpu   jianpu-ly（Apache-2.0）把简谱文本变成 LilyPond 源码。读 text、out。
  packages 只报各包版本。

每个任务最后在标准输出打一行 JSON。退出码  0 完成；1 处理失败；2 job 有误；3 缺模型文件。
显卡不在或显存不够时退回 CPU，结果里写明用的是哪个。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")


def _mono(path: str):
    import numpy as np
    import soundfile as sf

    x, sr = sf.read(path, dtype="float32", always_2d=True)
    return np.asarray(x.mean(axis=1), dtype=np.float32), int(sr)


def _devices(want: str) -> list[str]:
    import torch

    if want == "cpu" or not torch.cuda.is_available():
        return ["cpu"]
    return ["cuda", "cpu"]


def _on_device(want: str, fn):
    """先在显卡上跑，显存不够就换 CPU。返回 (结果, 用的设备)。"""
    import torch

    devs = _devices(want)
    for i, dev in enumerate(devs):
        try:
            return fn(dev), dev
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if i == len(devs) - 1:
                raise
    raise RuntimeError("没有可用的设备")


def task_beats(job: dict) -> dict:
    ck = Path(job["checkpoint"])
    if not ck.is_file():
        print(f"没有 beat_this 权重: {ck}", file=sys.stderr)
        raise SystemExit(3)
    from beat_this.inference import Audio2Beats

    x, sr = _mono(job["audio"])

    def go(dev):
        return Audio2Beats(checkpoint_path=str(ck), device=dev, dbn=False)(x.astype("float64"), sr)

    (beats, downbeats), dev = _on_device(job.get("device", "auto"), go)
    out = {"beats": [round(float(b), 4) for b in beats], "downbeats": [round(float(b), 4) for b in downbeats], "device": dev,
           "checkpoint": ck.name, "duration_s": round(len(x) / sr, 3)}
    Path(job["out"]).write_text(json.dumps(out), encoding="utf-8")
    return {"beats": len(out["beats"]), "downbeats": len(out["downbeats"]), "device": dev}


def task_f0(job: dict) -> dict:
    import numpy as np
    import torch
    from pesto import load_model

    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    step = float(job.get("step_ms", 10.0))
    done = {}
    for f in job["files"]:
        x, sr = _mono(f["audio"])

        def go(dev, x=x, sr=sr):
            model = load_model("mir-1k_g7", step_size=step, sampling_rate=sr).to(dev)
            with torch.inference_mode():
                midi, conf, vol = [], [], []
                block = int(30 * sr)  # 每 30 秒一块，前后各多取 1 秒再裁掉，省显存、块边不断
                hop = int(round(step * sr / 1000))
                block -= block % hop
                pad = hop * int(round(1000 / step))
                for a in range(0, len(x), block):
                    lo = max(0, a - pad)
                    seg = torch.from_numpy(x[lo:min(len(x), a + block + pad)]).to(dev)
                    p, c, v = model(seg, sr=sr, convert_to_freq=False, return_activations=False)
                    i0 = (a - lo) // hop
                    n = min(block, len(x) - a)
                    i1 = i0 + (n // hop if a + block < len(x) else 10**9)
                    midi.append(p.reshape(-1)[i0:i1].float().cpu().numpy())
                    conf.append(c.reshape(-1)[i0:i1].float().cpu().numpy())
                    vol.append(v.reshape(-1)[i0:i1].float().cpu().numpy())
            return np.concatenate(midi), np.concatenate(conf), np.concatenate(vol)

        (midi, conf, vol), dev = _on_device(job.get("device", "auto"), go)
        t = np.arange(midi.size) * step / 1000.0
        np.savez(out_dir / f"{f['name']}.npz", t=t, midi=midi, conf=conf, vol=vol)
        done[f["name"]] = {"frames": int(midi.size), "device": dev}
    return {"files": done, "model": "mir-1k_g7"}


def task_jianpu(job: dict) -> dict:
    import jianpu_ly

    text = Path(job["text"]).read_text(encoding="utf-8")
    # 1.891 版有歌词时把短休止写成隐形音符，“八分休止接两个十六分”会多出一个符杠起点，符杠跨过小节线，整首不换行。
    # 关掉这个开关（库自己的模块变量），休止按休止写。
    jianpu_ly.use_rest_hack = False
    try:
        ly = jianpu_ly.process_input(text)
    except SystemExit as e:  # jianpu-ly 出错时直接退出，原因在标准错误里
        raise RuntimeError(f"jianpu-ly 没通过: {e}") from e
    Path(job["out"]).write_text(ly, encoding="utf-8", newline="\n")
    return {"chars": len(ly)}


def task_packages(_job: dict) -> dict:
    from importlib.metadata import version

    out = {}
    for p in ("beat-this", "pesto-pitch", "torch", "jianpu-ly", "music21"):
        try:
            out[p] = version(p)
        except Exception:  # noqa: BLE001
            out[p] = None
    return out


TASKS = {"beats": task_beats, "f0": task_f0, "jianpu": task_jianpu, "packages": task_packages}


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
        fn = TASKS[job["task"]]
    except (OSError, ValueError, KeyError) as e:
        print(f"job 读不了: {e}", file=sys.stderr)
        return 2
    t0 = time.time()
    res = fn(job)
    print(json.dumps({"task": job["task"], "seconds": round(time.time() - t0, 1), **res}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
