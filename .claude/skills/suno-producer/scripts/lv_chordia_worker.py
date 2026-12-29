"""和弦的小工人：在独立环境 .venv-post 里跑 lv-chordia，由 chords.py 用 studio_tools.run_external 调。

用法（不直接用；主环境没有 torch，跑不了）
  <post_python> -I lv_chordia_worker.py <job.json>

job.json
  audio   本机音频文件。不收网址：lv-chordia 遇到网址会自己下载，这里先挡掉
  out     结果写到哪（JSON）：{"segments": [[起, 止, "C:maj/3"], ...]}，秒从音频 0 秒算
  words   词表，默认 submission（25 种，含 9、11、13、转位）；extended 多 maj6、min6、maj/4
  device  auto（默认）或 cpu

lv-chordia 1.1.0，MIT（Music X Lab，ISMIR 2019《Large-Vocabulary Chord Transcription via Chord Structure Decomposition》）。
五个权重随包装在 <环境>/share/lv-chordia/cache_data。缺一个它也不报错，拿随机数当权重接着算，所以这里先点一遍，缺就停。
最后在标准输出打一行 JSON。退出码  0 完成；1 处理失败；2 job 有误；3 缺权重。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

WORDS = ("submission", "ismir2017", "full", "extended")


def lacking(prefix=None) -> list[str]:
    """缺哪几个权重。文件名和 lv_chordia.chord_recognition.MODEL_NAMES 一样。"""
    d = Path(prefix or sys.prefix) / "share/lv-chordia/cache_data"
    return [str(p) for p in (d / f"joint_chord_net_ismir_naive_v1.0_reweight(0.0,10.0)_s{i}.best.sdict" for i in range(5)) if not p.is_file()]


def run(job: dict) -> dict:
    if job.get("device", "auto") == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""  # 它按“看得到几块显卡”决定用不用显卡，没有别的开关
    import torch

    load = torch.load
    torch.load = lambda *a, **k: load(*a, **{**k, "weights_only": True})  # 权重是 pickle，只许读张量，不许执行别的
    from lv_chordia.chord_recognition import chord_recognition

    rows = chord_recognition(str(Path(job["audio"]).resolve()), job.get("words", WORDS[0]))
    seg = [[r["start_time"], r["end_time"], r["chord"]] for r in rows]
    Path(job["out"]).write_text(json.dumps({"segments": seg}, ensure_ascii=False), encoding="utf-8")
    return {"segments": len(seg), "device": "cuda" if torch.cuda.device_count() else "cpu"}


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
        if not Path(job["audio"]).is_file() or not job["out"] or job.get("words", WORDS[0]) not in WORDS:
            raise ValueError("audio 要是本机文件（不收网址），out 要写，words 要在 " + "、".join(WORDS) + " 里选")
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"job 读不了: {e}", file=sys.stderr)
        return 2
    lacks = lacking()
    if lacks:
        print("缺权重: " + "、".join(lacks), file=sys.stderr)
        return 3
    t0 = time.time()
    res = run(job)
    print(json.dumps({"seconds": round(time.time() - t0, 1), **res}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
