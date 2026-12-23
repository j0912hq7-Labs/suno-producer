"""Runs INSIDE the separate Music Flamingo environment (.venv-mf), never in the main .venv (Iron Rule 15).

Same job / output format as ear2_runner.py, so ear2.py can drive either ear:
  <.venv-mf python> ear3_runner.py --model <weights dir> --jobs <jobs.json> --out <answers.json> [--quant 4bit]

Music Flamingo (NVIDIA, nvidia/music-flamingo-2601-hf) is licensed for non-commercial research only; the
user chose to use it as an analysis vote (2026-12-08). It never produces audio or lyrics for release.
Audio: 16 kHz mono, 30 s windows, up to 20 minutes. Read with soundfile + scipy (no torchcodec / librosa).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

SR = 16000


def load_audio(path: str):
    import numpy as np
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly

    x, osr = sf.read(path, dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if osr != SR:
        g = gcd(int(osr), SR)
        x = resample_poly(x, SR // g, int(osr) // g).astype(np.float32)
    return x


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--quant", choices=["8bit", "4bit", "none"], default="4bit")
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--repo", default="")          # accepted for symmetry with ear2_runner.py; unused
    a = ap.parse_args()

    import os
    os.environ["USE_HUB_KERNELS"] = "0"   # transformers 5 fetches kernel code from the Hub by default; needs triton (not on Windows)
    import torch
    from transformers import AutoProcessor, BitsAndBytesConfig, MusicFlamingoForConditionalGeneration

    t0 = time.time()
    skip = ["audio_tower", "multi_modal_projector", "lm_head"]
    kw = {}
    if a.quant == "8bit":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True, llm_int8_skip_modules=skip)
    elif a.quant == "4bit":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                       bnb_4bit_compute_dtype=torch.bfloat16,
                                                       llm_int8_skip_modules=skip)
    model = MusicFlamingoForConditionalGeneration.from_pretrained(a.model, dtype=torch.bfloat16,
                                                                  device_map="cuda:0", use_kernels=False, **kw)
    model.eval()
    proc = AutoProcessor.from_pretrained(a.model)
    load_s = time.time() - t0

    jobs = json.loads(Path(a.jobs).read_text(encoding="utf-8"))
    cache: dict = {}
    results = []
    for job in jobs:
        t1 = time.time()
        try:
            torch.manual_seed(a.seed)
            if job["audio"] not in cache:
                cache.clear()
                cache[job["audio"]] = load_audio(job["audio"])
            audio = cache[job["audio"]]
            temp = float(job.get("temperature", a.temperature))
            conv = [{"role": "user", "content": [{"type": "text", "text": job["prompt"]},
                                                 {"type": "audio", "audio": audio}]}]
            inputs = proc.apply_chat_template(conv, tokenize=True, add_generation_prompt=True,
                                              return_dict=True).to(model.device)
            if "input_features" in inputs:
                inputs["input_features"] = inputs["input_features"].to(torch.bfloat16)
            with torch.no_grad():
                gen = model.generate(**inputs, max_new_tokens=int(job.get("max_new_tokens", 700)),
                                     do_sample=temp > 0, temperature=max(temp, 1e-5) if temp > 0 else None,
                                     top_p=0.9 if temp > 0 else None)
            text = proc.batch_decode(gen[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
            results.append({"id": job["id"], "ok": True, "answer": text.strip(), "seconds": round(time.time() - t1, 1),
                            "audio_seconds": round(len(audio) / SR, 1)})
        except Exception as e:
            results.append({"id": job["id"], "ok": False, "error": f"{type(e).__name__}: {e}"})
        torch.cuda.empty_cache()
    doc = {"model": Path(a.model).name, "quant": a.quant, "load_seconds": round(load_s, 1),
           "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2), "results": results}
    Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in doc.items() if k != "results"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
