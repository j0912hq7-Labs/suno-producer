"""basic-pitch 批量小工人：在独立环境 .venv-bp 里跑，由 notes.py 用 studio_tools.run_external 调。

用法  <bp_python> -I notes_bp_worker.py <job.json>
  job.json: {"files": [{"name", "audio", "out", "onset_threshold", "frame_threshold", "min_note_ms", "min_freq",
             "max_freq", "melodia_trick"}]}
  每个 out 写一份 JSON：{"notes": [[起, 止, 音高, 强度 0–1], ...], "params": {...}}，秒从音频 0 秒算。

和 sp.py audio2midi 用同一个模型（basic-pitch 0.4，Apache-2.0，ONNX 权重在那个 Python 包里）。分开写有两个原因：一次加载、跑多条轨；
以及这个环境没装 setuptools，resampy 会因为缺 pkg_resources 导入失败，这里在进程里补一个只有 resource_filename 的替身
（不改环境、不装包）。
退出码  0 完成；1 处理失败；2 job 有误。
"""
from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path


def _shim_pkg_resources() -> bool:
    try:
        import pkg_resources  # noqa: F401
        return False
    except ImportError:
        pass
    import importlib.util

    def resource_filename(pkg: str, name: str) -> str:
        spec = importlib.util.find_spec(pkg)
        return str(Path(spec.origin).parent / name)

    mod = types.ModuleType("pkg_resources")
    mod.resource_filename = resource_filename
    sys.modules["pkg_resources"] = mod
    return True


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        job = json.loads(Path(argv[0]).read_text(encoding="utf-8-sig"))
        files = job["files"]
    except (OSError, ValueError, KeyError) as e:
        print(f"job 读不了: {e}", file=sys.stderr)
        return 2
    t0 = time.time()
    shimmed = _shim_pkg_resources()
    import basic_pitch
    from basic_pitch.inference import Model, predict

    onnx = Path(basic_pitch.__file__).parent / "saved_models" / "icassp_2022" / "nmp.onnx"
    model = Model(onnx)
    done = {}
    for f in files:
        kw = dict(onset_threshold=float(f.get("onset_threshold", 0.5)), frame_threshold=float(f.get("frame_threshold", 0.3)),
                  minimum_note_length=float(f.get("min_note_ms", 127.7)), minimum_frequency=f.get("min_freq"),
                  maximum_frequency=f.get("max_freq"), melodia_trick=bool(f.get("melodia_trick", True)))
        t = time.time()
        _out, _midi, events = predict(f["audio"], model, **kw)
        rows = sorted([round(float(e[0]), 4), round(float(e[1]), 4), int(e[2]), round(float(e[3]), 4)] for e in events)
        Path(f["out"]).write_text(json.dumps({"notes": rows, "params": kw}), encoding="utf-8")
        done[f["name"]] = {"notes": len(rows), "seconds": round(time.time() - t, 1)}
    print(json.dumps({"seconds": round(time.time() - t0, 1), "files": done, "pkg_resources_shim": shimmed, "model": onnx.name},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
