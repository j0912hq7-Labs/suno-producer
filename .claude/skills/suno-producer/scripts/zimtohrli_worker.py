"""zimtohrli_worker.py — 在独立环境 .venv-post 里算两段音频的听感距离（2026-12-28）。

不直接给人用，由 spectral_distance.zimtohrli() 起子进程调用：
    <.venv-post 的 python> -I zimtohrli_worker.py <任务.json>
任务文件  {"before": 48 kHz 立体声 WAV, "after": 同样长的 WAV, "block_s": 10}。两段要已经对齐、等响。
Zimtohrli（Apache-2.0，Google）只收单声道，所以左、右、和、差各算一遍；按 10 秒一块算，比整首一次算快得多，也能看出差在哪。
它的底层代码遇到不足约 0.1 秒的输入或 nan 会直接崩掉，这里先挡住：最后不足 1 秒的一块并进前一块。

最后一行打印一行 JSON：distance（四路里最大的那一路的平均）、channels、windows（每块取四路里最大的）。失败时是 {"error": 原因}。
退出码  0 完成；1 计算失败；2 任务文件或音频有误；3 这个环境里没有 zimtohrli。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RATE = 48000


def _say(data: dict, code: int = 0) -> int:
    print(json.dumps(data, ensure_ascii=False), flush=True)
    return code


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        import numpy as np
        import soundfile as sf
        import zimtohrli
    except ImportError as e:
        return _say({"error": f"这个环境里缺包：{e}"}, 3)
    try:
        job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
        (a, ra), (b, rb) = (sf.read(job[k], dtype="float32", always_2d=True) for k in ("before", "after"))
        size = int(float(job.get("block_s", 10)) * RATE)
        if (ra, rb) != (RATE, RATE) or a.shape != b.shape or a.shape[1] != 2:
            raise ValueError(f"要 48 kHz、一样长的立体声，收到 {ra} Hz {a.shape} 和 {rb} Hz {b.shape}")
        if len(a) < RATE or size < RATE or not (np.isfinite(a).all() and np.isfinite(b).all()):
            return _say({"error": "短于 1 秒，或音频里有 nan / inf"}, 2)
    except Exception as e:  # noqa: BLE001
        return _say({"error": f"任务或音频有误：{type(e).__name__}: {e}"}, 2)
    try:
        cuts = list(range(0, len(a), size))
        if len(a) - cuts[-1] < RATE and len(cuts) > 1:
            cuts.pop()
        cuts.append(len(a))
        z, rows = zimtohrli.Pyohrli(), {}
        for name, mix in (("left", (1.0, 0.0)), ("right", (0.0, 1.0)), ("mid", (0.5, 0.5)), ("side", (0.5, -0.5))):
            u, v = (x @ np.array(mix, dtype=np.float32) for x in (a, b))
            if max(float(np.abs(u).max()), float(np.abs(v).max())) < 1e-4:
                continue                # 两版这一路都是静音（单声道的歌没有差声道）
            rows[name] = [float(z.distance(u[s:e], v[s:e])) for s, e in zip(cuts, cuts[1:])]
        if not rows:
            return _say({"error": "两版都是静音"}, 2)
        w = np.diff(cuts) / len(a)
        each = {k: float(np.dot(v, w)) for k, v in rows.items()}
        win = [{"start_s": round(s / RATE, 2), "end_s": round(e / RATE, 2), "distance": round(max(v[i] for v in rows.values()), 5)} for i, (s, e) in enumerate(zip(cuts, cuts[1:]))]
    except Exception as e:  # noqa: BLE001
        return _say({"error": f"{type(e).__name__}: {e}"}, 1)
    return _say({"tool": "zimtohrli_worker", "distance": round(max(each.values()), 5), "channels": {k: round(v, 5) for k, v in each.items()}, "windows": win, "top": sorted(win, key=lambda q: -q["distance"])[:3]})


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
