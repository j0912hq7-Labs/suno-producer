"""post_models_worker.py — 人声模型的推理部分，在独立环境里跑（后期层，2026-12-28）。

vocal_models.py 用子进程启动它：<.venv-sep-gpu 或 .venv-post 的 python> -I -B post_models_worker.py <任务.json>
只做一件事：把一个已经是模型采样率的 WAV 切块送进模型，重叠加窗拼回来，写一个同采样率、同长度的 32 位浮点 WAV。
升降采样、搬差值、验收都在 vocal_models.py；这里不读也不写用户的原件。

任务.json
  engine      bs-roformer（主唱与和声拆分、去混响）| srs（人声修复）| none（模型原样还回输入，不要 torch，用来证明切块和拼接不改声音）
  input / output / weights / config（bs-roformer 的 yaml）/ code（srs 的 model.py）
  chunk 一块多少个样本；overlap 每个样本被几块盖住（至少 2）；batch 一次送几块
  precision fp16 | fp32；device auto | cuda | cpu；vram_gb 显存上限；need_gb 显卡至少要空着多少才开始

结果是标准输出的最后一行 JSON。退出码 0 完成，1 出错。

安全：权重是 pickle，只用 torch.load(weights_only=True) 读，读不了就停；yaml 用 SafeLoader，只多认 !!python/tuple 这一个标签。
来源：BS-Roformer 的网络是 audio-separator 自带的实现（MIT），SRS 的网络是模型目录里作者的 model.py（MIT，Copyright (c) 2025 smulelabs），
都在用户自己装的环境和目录里，没有抄进来。切块和加窗是自写。
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np

SRS_FFT, SRS_HOP = 4096, 2048


def overlap_add(x: np.ndarray, run, chunk: int, overlap: int, batch: int = 1) -> tuple[np.ndarray, list[int]]:
    """x 是 (声道, 样本)。返回 (同样形状的结果, 每一块的边界落在哪些样本上)。

    两头各补 chunk − hop 个样本（镜像），所以曲子里每个样本都正好被 overlap 块盖住；每块乘周期汉宁窗，两端是 0，拼起来没有台阶，
    最后除以窗的总和。run 收 (块数, 声道, chunk)，要还回同样形状。"""
    if overlap < 2:
        raise ValueError("overlap 至少 2：只盖一层就是硬拼，块和块之间会有台阶")
    n, hop = x.shape[1], chunk // overlap
    pad = chunk - hop
    count = -(-(pad + n) // hop)
    total = (count - 1) * hop + chunk
    padded = np.pad(x, ((0, 0), (pad, total - pad - n)), mode="reflect")
    win = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(chunk) / chunk)
    out, weight = np.zeros(padded.shape), np.zeros(total)
    starts = [i * hop for i in range(count)]
    for i in range(0, count, batch):
        part = starts[i: i + batch]
        y = np.asarray(run(np.stack([padded[:, s: s + chunk] for s in part])))
        if y.shape != (len(part), x.shape[0], chunk):
            raise RuntimeError(f"模型还回来的形状是 {y.shape}，应该是 {(len(part), x.shape[0], chunk)}")
        for s, v in zip(part, y):
            out[:, s: s + chunk] += v * win
            weight[s: s + chunk] += win
    keep = slice(pad, pad + n)
    edges = sorted({e - pad for s in starts for e in (s, s + chunk) if 0 < e - pad < n})
    return out[:, keep] / weight[keep], edges


# ------------------------------------------------------------------------------------------------ 模型
def _weights(torch, path: str) -> dict:
    ck = torch.load(path, map_location="cpu", weights_only=True)
    return ck.get("state_dict", ck)


def load_bs_roformer(torch, job: dict):
    import inspect

    import yaml
    from audio_separator.separator.uvr_lib_v5.roformer.bs_roformer import BSRoformer

    class Loader(yaml.SafeLoader):
        pass

    Loader.add_constructor("tag:yaml.org,2002:python/tuple", lambda ld, node: tuple(ld.construct_sequence(node)))
    with open(job["config"], encoding="utf-8") as f:
        conf = yaml.load(f, Loader=Loader)["model"]
    odd = sorted(set(conf) - set(inspect.signature(BSRoformer.__init__).parameters))
    if odd:
        raise RuntimeError(f"模型配置里有这份网络实现不认识的参数: {'、'.join(odd)}")
    net = BSRoformer(**conf)
    net.load_state_dict(_weights(torch, job["weights"]), strict=True)
    return net, lambda x: net(x)


def load_srs(torch, job: dict):
    import importlib.util

    spec = importlib.util.spec_from_file_location("srs_model", job["code"])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    net = mod.Renaissance()
    net.load_state_dict(_weights(torch, job["weights"]), strict=True)
    windows: dict = {}

    def run(x):
        b, c, n = x.shape
        w = windows.setdefault(x.device, torch.hann_window(SRS_FFT, device=x.device))
        s = torch.stft(x.reshape(b * c, n), SRS_FFT, SRS_HOP, SRS_FFT, window=w, center=True, pad_mode="reflect", return_complex=True)
        y = net(torch.view_as_real(s))  # 每个声道各算各的
        y = torch.view_as_complex(y.float().contiguous())
        return torch.istft(y, SRS_FFT, SRS_HOP, SRS_FFT, window=w, center=True, length=n).reshape(b, c, n)

    return net, run


LOADERS = {"bs-roformer": load_bs_roformer, "srs": load_srs}


def pick_device(torch, job: dict):
    """返回 (设备, 说明)。显卡被别的程序占着时不硬挤：空出来的不够就报错，由用户决定等一会儿还是用 CPU。"""
    want = job.get("device", "auto")
    if want == "cpu" or (want == "auto" and not torch.cuda.is_available()):
        return torch.device("cpu"), "CPU"
    if not torch.cuda.is_available():
        raise RuntimeError("点名用显卡，但这个环境里 torch 看不到 NVIDIA 显卡")
    free, total = (v / 1024 ** 3 for v in torch.cuda.mem_get_info())
    if free < job["need_gb"]:
        raise RuntimeError(f"显卡只空着 {free:.1f} GB，要 {job['need_gb']:g} GB 才开始：别的程序在用，等它跑完再试，或者加 --device cpu（慢很多）")
    torch.cuda.set_per_process_memory_fraction(min(1.0, job["vram_gb"] / total))
    return torch.device("cuda"), torch.cuda.get_device_name(0)


def infer(job: dict, x: np.ndarray) -> tuple[np.ndarray, list[int], dict]:
    if job["engine"] == "none":
        t0 = time.perf_counter()
        y, edges = overlap_add(x, lambda part: part, job["chunk"], job["overlap"], job["batch"])
        return y, edges, {"device": "没有用模型", "run_s": round(time.perf_counter() - t0, 2)}
    import torch

    t0 = time.perf_counter()
    dev, name = pick_device(torch, job)
    net, run = LOADERS[job["engine"]](torch, job)
    net = net.to(dev).eval()
    half = job["precision"] == "fp16" and dev.type == "cuda"
    # 模型按峰值 1 训练的（SRS）先整首除以同一个数，出来再乘回去；两个声道用同一个数，左右比例不变
    gain = float(np.max(np.abs(x))) if job.get("normalize") else 1.0
    gain = gain if gain > 0 else 1.0
    t1 = time.perf_counter()
    batch = job["batch"]

    def step(part: np.ndarray) -> np.ndarray:
        with torch.inference_mode(), torch.autocast(dev.type, dtype=torch.float16, enabled=half):
            return run(torch.from_numpy((part / gain).astype(np.float32)).to(dev)).float().cpu().numpy() * gain

    while True:
        try:
            y, edges = overlap_add(x, step, job["chunk"], job["overlap"], batch)
            break
        except torch.cuda.OutOfMemoryError:
            if batch == 1:
                raise RuntimeError(f"显存不够：一次只送一块也超过了 {job['vram_gb']:g} GB 的上限") from None
            batch = 1
            torch.cuda.empty_cache()
    info = {"device": name, "precision": "fp16" if half else "fp32", "batch": batch, "load_s": round(t1 - t0, 2), "run_s": round(time.perf_counter() - t1, 2), "torch": torch.__version__}
    if dev.type == "cuda":
        info["vram_gb"] = round(torch.cuda.max_memory_reserved() / 1024 ** 3, 2)
    return y, edges, info


def main(argv: list[str]) -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    import soundfile as sf

    with open(argv[0], encoding="utf-8") as f:
        job = json.load(f)
    x, sr = sf.read(job["input"], dtype="float32", always_2d=True)
    y, edges, info = infer(job, x.T)
    if not np.all(np.isfinite(y)):
        raise RuntimeError("模型的输出里有非有限数")
    sf.write(job["output"], y.T.astype(np.float32), sr, subtype="FLOAT")
    print(json.dumps({**info, "chunk": job["chunk"], "overlap": job["overlap"], "edges": edges}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
