"""修音用的第二个音高检测器：在独立环境 .venv-post 里跑，由 tune_notes.py 用 studio_tools.run_external 调（2026-12-28）。

用法（不直接用；主环境没有 swift_f0，跑不了）
  <post_python> -I tune_worker.py <job.json>

job.json 的 task
  f0        SwiftF0（MIT，权重随包）测单声部基频。读 audio；写 out（npz）：t 秒、hz、conf 0–1。只量音高，不碰音频。
  packages  只报版本。

最后在标准输出打一行 JSON。退出码  0 完成；1 处理失败；2 job 有误；3 这个环境里没有 swift_f0。只用 CPU。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def task_f0(job: dict) -> dict:
    import numpy as np
    import soundfile as sf
    from swift_f0 import SwiftF0

    x, sr = sf.read(job["audio"], dtype="float32", always_2d=True)
    r = SwiftF0(threads=int(job.get("threads", 2))).detect(np.asarray(x.mean(axis=1), dtype=np.float32), int(sr))
    np.savez(job["out"], t=np.asarray(r.timestamps, dtype=np.float64), hz=np.asarray(r.pitch_hz, dtype=np.float64), conf=np.asarray(r.confidence, dtype=np.float64))
    return {"frames": int(len(r.timestamps))}


def task_packages(job: dict) -> dict:
    from importlib.metadata import version

    import swift_f0  # noqa: F401  装坏了在这里就会报

    return {"swift-f0": version("swift-f0")}


TASKS = {"f0": task_f0, "packages": task_packages}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    try:
        job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
        fn = TASKS[job["task"]]
    except (IndexError, KeyError, OSError, ValueError) as e:
        print(f"job 有误: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    try:
        print(json.dumps(fn(job), ensure_ascii=False))
    except ImportError as e:
        print(f"这个环境里没有 SwiftF0: {e}", file=sys.stderr)
        return 3
    except Exception as e:  # noqa: BLE001
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
