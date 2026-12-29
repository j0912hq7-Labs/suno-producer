"""matchering_runner.py — 在独立环境 .venv-mg 里跑 Matchering 2.1（参考母带，2026-12-28）。

不直接给人用，由 matchering_bridge.py 起子进程调用：
    <.venv-mg 的 python> -I matchering_runner.py <任务.json>
Matchering 是 GPL-3.0，只装在它自己的环境里。本文件只调用它公开的接口，不含它的代码；主环境不 import 它。

任务文件（UTF-8 的 JSON）
  target        要处理的歌（WAV）。采样率必须等于 settings.internal_sample_rate：主信号不重采样，不等就拒绝
  references    参考曲的列表，可以有几首，也可以是存好的 .mgprofile。只有参考曲会被换采样率
  out           输出 WAV：32 位浮点，不限幅、不归一化，峰值可以超过 0 dBFS，响度由后面的本地母带链定
  settings      传给 matchering.Config 的设置，例如 {"internal_sample_rate": 48000, "fft_size": "auto"}
  save_profile  可选：把这几首参考曲的分析另存成 .mgprofile，下一首歌直接拿它当参考曲。没存成不算失败，原因写在 profile_error

最后一行打印一行 JSON：版本、内部采样率、FFT、每个文件的采样率 / 声道 / 长度、EQ 动了多少、Matchering 自己的提醒。失败时是 {"error": 原因}。
退出码  0 完成；1 处理失败；2 任务文件有误；3 这个环境里没有 matchering。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

OCTAVES = (63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)


def _say(data: dict, code: int = 0) -> int:
    print(json.dumps(data, ensure_ascii=False), flush=True)
    return code


def _info(path: Path) -> dict:
    """采样率、声道、长度。soundfile 不认的格式（m4a 之类）由 matchering 自己用 ffmpeg 解，这里只记文件名。"""
    import soundfile as sf

    try:
        i = sf.info(str(path))
    except Exception:  # noqa: BLE001
        return {"file": path.name}
    return {"file": path.name, "sample_rate": i.samplerate, "channels": i.channels, "frames": i.frames, "subtype": i.subtype}


def _octaves(freqs, gain_db) -> dict:
    """EQ 曲线按倍频程取平均，再减去 100 Hz–10 kHz 的平均：只看形状，整体电平后面会重定。"""
    import numpy as np

    f, g = np.asarray(freqs, dtype=float), np.asarray(gain_db, dtype=float)
    ok = np.isfinite(g) & (f > 0)
    mid = ok & (f >= 100) & (f < 10000)
    if not mid.any():
        return {}
    ref = float(np.average(g[mid], weights=1.0 / f[mid]))
    out = {}
    for c in OCTAVES:
        s = ok & (f >= c / 2 ** 0.5) & (f < c * 2 ** 0.5)
        if s.any():
            out[str(c)] = round(float(np.average(g[s], weights=1.0 / f[s])) - ref, 2)
    return out


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):     # -I 不看 PYTHONIOENCODING，自己定成 UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    t0 = time.time()
    try:
        job = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
        target, out = Path(job["target"]), Path(job["out"])
        refs, settings = [str(r) for r in job["references"]], dict(job["settings"])
        rate, profile = int(settings["internal_sample_rate"]), job.get("save_profile")
        if not refs:
            raise ValueError("references 是空的")
    except (IndexError, OSError, KeyError, TypeError, ValueError) as e:
        return _say({"error": f"任务文件有误：{type(e).__name__}: {e}"}, 2)
    try:
        import matchering as mg
    except ImportError as e:
        return _say({"error": f"这个环境里没有 matchering：{e}"}, 3)
    was = _info(target)
    if was.get("sample_rate") != rate:
        return _say({"error": f"要处理的歌是 {was.get('sample_rate')} Hz，任务写的是 {rate} Hz：主信号不重采样，拒绝处理"}, 2)
    warned: list[str] = []
    mg.log(warning_handler=lambda m: warned.append(str(m)), show_codes=True)
    try:
        cfg = mg.Config(**settings, temp_folder=str(out.parent))
        # 不用它的限幅和归一化：后面的限幅器做全部限幅，报告里的数才是真的
        rep = mg.process(target=str(target), reference=refs if len(refs) > 1 else refs[0],
                         results=[mg.Result(str(out), "FLOAT", use_limiter=False, normalize=False)], config=cfg)
    except Exception as e:  # noqa: BLE001  原因交给主环境写进报告
        return _say({"error": f"{type(e).__name__}: {e}"}, 1)
    saved = failed = None
    if profile:             # 歌已经做好了，存档没存成不能连累它
        try:
            mg.analyze(refs, cfg).save(profile)
            saved = str(profile)
        except Exception as e:  # noqa: BLE001
            failed = f"{type(e).__name__}: {e}"
    return _say({"tool": "matchering_runner", "matchering_version": str(mg.__version__), "internal_sample_rate": cfg.internal_sample_rate, "fft_size": cfg.fft_size,
                 "target": was, "references": [_info(Path(r)) for r in refs], "output": _info(out),
                 "level_match_db": round(float(rep.levels.match_db), 2), "eq_octaves_db": {"mid": _octaves(rep.eq.frequencies_hz, rep.eq.mid_db), "side": _octaves(rep.eq.frequencies_hz, rep.eq.side_db)},
                 "warnings": warned, "profile": saved, "profile_error": failed, "seconds": round(time.time() - t0, 1)})


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
