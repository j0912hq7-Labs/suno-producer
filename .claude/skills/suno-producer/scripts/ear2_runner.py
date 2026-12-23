"""Runs INSIDE the separate MOSS-Music environment (.venv-moss), never in the main .venv (Iron Rule 15).

Called by ear2.py through studio_tools.run_external:
  <.venv-moss python> ear2_runner.py --repo <MOSS-Music repo> --model <weights dir> --jobs <jobs.json> --out <answers.json>

jobs.json: [{"id": "...", "audio": "<wav/flac/ogg path>", "prompt": "...", "max_new_tokens": 1024}, ...]
The model is loaded once (language model 8-bit or 4-bit via bitsandbytes, audio encoder kept in bf16) and every
job is answered in turn. Audio is read with soundfile and resampled with scipy (no torchcodec / FFmpeg DLLs).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def load_audio(path: str, sr: int):
    import numpy as np
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly

    x, osr = sf.read(path, dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if osr != sr:
        g = gcd(int(osr), int(sr))
        x = resample_poly(x, sr // g, int(osr) // g).astype(np.float32)
    return x


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--quant", choices=["8bit", "4bit", "none"], default="8bit")
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    sys.path.insert(0, a.repo)
    import torch
    from transformers import BitsAndBytesConfig
    from src.modeling_moss_music import MossMusicModel
    from src.processing_moss_music import MossMusicProcessor

    t0 = time.time()
    skip = ["audio_encoder", "audio_adapter", "deepstack_audio_merger_list", "lm_head"]
    kw = {}
    if a.quant == "8bit":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True, llm_int8_skip_modules=skip)
    elif a.quant == "4bit":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                       bnb_4bit_compute_dtype=torch.bfloat16,
                                                       llm_int8_skip_modules=skip)
    model = MossMusicModel.from_pretrained(a.model, trust_remote_code=True, torch_dtype=torch.bfloat16,
                                           device_map="cuda:0", **kw)
    model.eval()
    procs = {tm: MossMusicProcessor.from_pretrained(a.model, trust_remote_code=True, enable_time_marker=tm)
             for tm in (True, False)}
    proc = procs[True]
    load_s = time.time() - t0
    cache: dict = {}

    jobs = json.loads(Path(a.jobs).read_text(encoding="utf-8"))
    results = []
    for job in jobs:
        t1 = time.time()
        try:
            torch.manual_seed(a.seed)
            pr = procs[bool(job.get("time_marker", True))]
            if job["audio"] not in cache:
                cache.clear()
                cache[job["audio"]] = load_audio(job["audio"], pr.config.mel_sr)
            audio = cache[job["audio"]]
            temp = float(job.get("temperature", a.temperature))
            inputs = pr(text=job["prompt"], audios=[audio], return_tensors="pt").to(model.device)
            if inputs.get("audio_data") is not None:
                inputs["audio_data"] = inputs["audio_data"].to(torch.bfloat16)
            inputs["audio_input_mask"] = inputs["input_ids"] == pr.audio_token_id
            with torch.no_grad():
                gen = model.generate(**inputs, max_new_tokens=int(job.get("max_new_tokens", 1024)),
                                     do_sample=temp > 0, temperature=max(temp, 1e-5),
                                     top_p=0.8, top_k=50, num_beams=1, use_cache=True)
            text = pr.decode(gen[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True)
            results.append({"id": job["id"], "ok": True, "answer": text, "seconds": round(time.time() - t1, 1),
                            "audio_seconds": round(len(audio) / proc.config.mel_sr, 1)})
        except Exception as e:  # keep going: one bad file should not lose the others
            results.append({"id": job["id"], "ok": False, "error": f"{type(e).__name__}: {e}"})
        torch.cuda.empty_cache()
    doc = {"model": Path(a.model).name, "quant": a.quant, "load_seconds": round(load_s, 1),
           "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2), "results": results}
    Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in doc.items() if k != "results"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
