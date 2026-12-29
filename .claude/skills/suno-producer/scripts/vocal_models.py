"""vocal_models.py — 人声模型：主唱与和声拆分、去混响、人声修复（后期层，2026-12-28）。

用法
  sp.py vocal-models status                                     三个模型装没装、许可
  sp.py vocal-models split    <人声.wav | 项目>                   拆成主唱、和声两条
  sp.py vocal-models dereverb <人声.wav | 项目> [--mix 1] [--force]   去混响
  sp.py vocal-models restore  <人声.wav | 项目> [--mix 0.3]        人声修复
  共用：[--track lead_vocals|backing_vocals] [--out 目录] [--save-diff] [--overlap N] [--device auto|cuda|cpu] [--timeout 秒] [--json]

三样都默认关：sp.py vocal、mix、post 不会自己跑它们，点名才做。原文件不动，采样率、长度、声道数不变，写 32 位浮点的新文件。

只搬差值
  模型只认 44.1 或 48 kHz。把原轨的一份拷贝换成模型的采样率（soxr 最高档）送进去，算出模型改动了什么，只把这个差换回源采样率，加回没动过的原轨。
  所以主信号从头到尾没有重采样，模型管不到的频率（44.1 kHz 的模型管不到 22.05 kHz 以上）保持原样；模型什么都不改时，输出和原轨逐样本相同。

各自的规矩
  split     主唱 = 原轨 + 差；和声 = 原轨 − 主唱，所以两条相加就是原轨。两条的能量加起来比原轨多 3 dB 以上，说明是互相抵消出来的，不用。
  dereverb  收声后的混响电平没超线（targets 规则 vocal_wet）就不做，--force 才硬做；--mix 0.5 只去一半。去完响度掉超过 10 dB，或者反而响了，整条不用。
  restore   左右声道各跑各的，按输入响度还原，核对没有错位，再按 --mix 混进原声（默认 30%）；只改中间，两侧不动。
            1–4 kHz 变了 1 dB 以上，或者立体声变窄，先减半再试，还超就不用。

输出（默认 <项目>/06_mix/vocal-models/<哪一样>/，单个文件是 <所在目录>/vocal-models-<文件名>/<哪一样>/）
  split     lead_vocals.wav、backing_vocals.wav
  其余      <轨名>.wav；另写 upgrade-layers.yaml，sp.py mix、post 加 --layers <这个目录> 就用处理过的这条。
            先做主唱、再加 --track backing_vocals 做和声：两条放在同一个目录里，清单里都有；和声的报告叫 vocal-models-backing_vocals
  --save-diff 另写 <轨名>_diff.wav（改动的那部分；退回时也写，原轨加上它就是没用上的那一版；拆分的是被拿走的和声，原轨减去它就是主唱）
  vocal-models.json / vocal-models.md   模型、提交号、许可、干湿比、退没退回、量到的数、速度和显存
  separation.json                       来源记录：ingest、deliver 靠它知道这条轨经过哪些模型、能不能进成品

退出码  0 完成（没超线、退回也算完成，看报告）；1 出错；2 参数或输入有误；3 模型或环境没装（不自动下载，装法见 references/local-studio.md）
阈值在 references/post/vocal-models.yaml，都是待确认假设。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import post_measure as pm  # noqa: E402
import sac_compat  # noqa: E402
import stem_origin  # noqa: E402
import studio_tools as st  # noqa: E402
from fx_base import db2lin  # noqa: E402
from separate import residual_db, seam_check  # noqa: E402

VERSION = 1
LIMITS = common.REFERENCES_DIR / "post" / "vocal-models.yaml"
WORKER = Path(_HERE) / "post_models_worker.py"
OPS = ("split", "dereverb", "restore")
TRACKS = ("lead_vocals", "backing_vocals")
MINE = (*(f"{t}{s}.wav" for t in TRACKS for s in ("", "_diff")), "separation.json", "upgrade-layers.yaml")      # 本命令会写的文件，报告除外
OMP_CRASH, OMP_RETRY_ENV = "OMP: Error #135", {"KMP_AFFINITY": "disabled"}     # 见 separate.py：刚启动就被退掉，关掉核心绑定再起一次
VRAM_GB, NEED_GB = 7.0, 4.0     # 显存最多用这么多；显卡空着的不到 NEED_GB 就先不跑，不和别的程序抢
ZH = {"run": "做了", "halved": "减半后做了", "bypassed": "退回，没有用", "skip": "没有做"}


class VocalModelError(ValueError):
    """参数或输入有误（退出码 2）。"""


def limits(path: Path = LIMITS) -> dict:
    import yaml

    d = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {op: {k: v["value"] if isinstance(v, dict) else v for k, v in d[op].items()} for op in (*OPS, "hint")}


# ====================================================================== 只搬差值
def to_rate(x: np.ndarray, sr: int, rate: int, n: int | None = None) -> np.ndarray:
    """换采样率：soxr 最高档，线性相位，不移位。n 是要多少个样本，差的一两个补零或截掉。"""
    if sr != rate:
        x = sac_compat.resample(np.asarray(x, dtype=np.float64), sr, rate)      # soxr VHQ；它被系统拦下时退到 scipy
    if n is None or len(x) == n:
        return x
    return x[:n] if len(x) > n else np.pad(x, ((0, n - len(x)), (0, 0)))


def carry(x: np.ndarray, sr: int, rate: int, model) -> np.ndarray:
    """模型对 x 改动了什么，换回 x 的采样率。x [样本, 声道] 本身不重采样；model 收、还的都是 rate 的 [样本, 声道]。"""
    low = to_rate(x, sr, rate).astype(np.float32)
    y = np.asarray(model(low))
    if y.shape != low.shape:
        raise RuntimeError(f"模型还回来的长度或声道不对：{y.shape}，应该是 {low.shape}")
    if not np.all(np.isfinite(y)):
        raise RuntimeError("模型算出了非有限数，没有用；重跑一次，或者加 --device cpu 试")
    return to_rate(y.astype(np.float64) - low, rate, sr, len(x))


class Runner:
    """在独立环境里跑一个模型。跑完以后 info 是速度和显存，seams 是接缝检查（输出、差值各查一遍）。"""

    def __init__(self, op: str, device: str = "auto", overlap: int | None = None, log: Path | None = None, timeout: float | None = None, say=None, engine: str | None = None, python: Path | None = None):
        self.op, self.spec, self.device, self.log, self.timeout, self.say = op, st.POST_MODELS[op], device, log, timeout, say or (lambda s: None)
        self.overlap = overlap or self.spec["overlap"]
        self.engine, self.python = engine or self.spec["engine"], python     # 自测用：engine none 不要模型，拿主环境的 Python 就能跑
        self.info, self.seams = {}, {}

    def job(self, folder: Path) -> dict:
        s, d = self.spec, st.post_model_dir(self.op)
        return {"engine": self.engine, "input": str(folder / "in.wav"), "output": str(folder / "out.wav"),
                **({} if self.engine == "none" else {"weights": str(d / s["model"]), **{k: str(d / s[k]) for k in ("config", "code") if s.get(k)}}),
                "chunk": s["chunk"], "overlap": self.overlap, "batch": s["batch"], "precision": s["precision"], "normalize": s.get("normalize", False),
                "device": self.device, "vram_gb": VRAM_GB, "need_gb": NEED_GB}

    def __call__(self, low: np.ndarray) -> np.ndarray:
        # 立体声的模型遇到单声道，复制一份送进去，出来取平均；左右一模一样、又是逐声道跑的模型，只跑一遍
        same = low.shape[1] == 2 and self.spec["channels"] == 1 and np.array_equal(low[:, 0], low[:, 1])
        send = low[:, :1] if same else np.repeat(low, 2, axis=1) if low.shape[1] == 1 and self.spec["channels"] == 2 else low
        with tempfile.TemporaryDirectory(prefix="vocal-models-") as td:
            td = Path(td)
            common.write_wav(td / "in.wav", send, self.spec["rate"], "FLOAT")
            (td / "job.json").write_text(json.dumps(self.job(td), ensure_ascii=False), encoding="utf-8")
            self.info = self._start([self.python or st.sep_python_best(), "-I", "-B", WORKER, td / "job.json"], len(low) / self.spec["rate"])
            y, _ = common.read_audio(td / "out.wav")
        y = np.repeat(y, 2, axis=1) if same else y.mean(axis=1, keepdims=True) if send.shape[1] > low.shape[1] else y
        if y.shape == low.shape:
            edges = self.info.pop("edges")
            self.seams = {"输出": seam_check(y, self.spec["rate"], edges, low), "差值": seam_check(low - y, self.spec["rate"], edges, low)}
        return y

    def _start(self, cmd: list, dur: float) -> dict:
        limit = self.timeout or max(900.0, dur * (90 if self.device == "cpu" else 12))
        t0 = time.time()
        try:
            try:
                p = st.run_external(cmd, log_path=self.log, timeout=limit)
            except RuntimeError as e:
                if OMP_CRASH not in str(e):
                    raise
                self.say("模型进程刚启动就退出了（别的程序在改它能用的 CPU 核心），再起一次")
                p = st.run_external(cmd, log_path=self.log, timeout=limit, env=OMP_RETRY_ENV)
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"{limit:.0f} 秒没跑完，已经结束。可以加 --timeout 放宽") from e
        info = json.loads(p.stdout.strip().splitlines()[-1])
        return {**info, "wall_s": round(time.time() - t0, 1), "audio_s": round(dur, 1), "x_realtime": round((time.time() - t0) / dur, 3)}


# ====================================================================== 量
def _probe(x: np.ndarray, sr: int):
    from vocal_chain import Probe  # vocal_chain 也用这个文件，用到时再读

    return Probe(x, sr, "lead_vocals")


def band_db(x: np.ndarray, sr: int, lo: float, hi: float) -> float:
    f, p = pm._psd(pm.as2d(x), sr)
    return float(pm._pdb(p[(f >= lo) & (f < hi)].sum()))


def _level(x: np.ndarray, sr: int) -> float:
    """响度（LUFS）；太短或太轻量不出来时用 RMS。"""
    v = pm.lufs_i(x, sr)
    return float(v) if v is not None else common.db(float(np.sqrt(np.mean(np.square(x)))))


def crowd(lead: np.ndarray, back: np.ndarray, sr: int, lim: dict) -> list[list[float]]:
    """几乎整段都归到和声的地方 [[从几秒, 到几秒], …]：一群人一起唱、没有单独的主唱时，模型会这样分。2 秒一格，隔一格以内的连起来。"""
    a, b = (pm._pdb(pm._frame_power(v.astype(np.float64), 2 * sr), 1e-14) for v in (lead, back))
    hit = np.flatnonzero(pm._active(np.maximum(a, b)) & (b - a > lim["crowd_db"]))
    out: list[list[float]] = []
    for i in hit:
        if out and 2 * i - out[-1][1] <= 2:
            out[-1][1] = float(2 * i + 2)
        else:
            out.append([float(2 * i), float(2 * i + 2)])
    return [r for r in out if r[1] - r[0] >= lim["crowd_s"]]


def split_numbers(x: np.ndarray, lead: np.ndarray, back: np.ndarray, sr: int, lim: dict) -> dict:
    """主唱和和声谁响多少。0.4 秒一格，只看主唱在唱的格子。"""
    n = int(0.4 * sr)
    a, b = (pm._pdb(pm._frame_power(v.astype(np.float64), n), 1e-14) for v in (lead, back))
    on = pm._active(a)
    rel = b[on] - a[on]
    whole = _level(back, sr) - _level(lead, sr)
    return {"backing_to_lead_db": pm._r(whole, 1), "backing_present_share": pm._r(float(np.mean(rel > lim["present_db"])) if rel.size else 0.0, 3),
            "backing_rel_p10_db": pm._r(np.percentile(rel, 10), 1) if rel.size else None, "backing_rel_p90_db": pm._r(np.percentile(rel, 90), 1) if rel.size else None,
            "crowd_s": crowd(lead, back, sr, lim), **{k: v for k, v in residual_db(lead.astype(np.float64) + back, x).items() if k == "residual_db"}}


def change_numbers(x: np.ndarray, y: np.ndarray, sr: int, lim: dict) -> dict:
    """去混响前后逐块比：唱着的时候变了多少，停下来以后降了多少，哪几处整块没了（可能是和声、尾音被当成混响拿走）。
    唱着没唱着看处理后的：混响重的时候，原轨停下来以后也很响。"""
    a, b = (pm._frame_power(v, int(0.05 * sr)) for v in (x, y))
    on = pm._active(pm._pdb(b, 1e-14))
    gap = ~on & (pm._pdb(a, 1e-14) > -90.0)
    db_ = lambda m: pm._r(10 * math.log10(max(b[m].sum(), 1e-20) / max(a[m].sum(), 1e-20)), 1) if m.sum() >= 10 else None  # noqa: E731
    k = 8 * (a.size // 8)       # 0.4 秒一块；原轨这一块比前一块低 3 dB 以上的是正在衰减的尾巴，不算
    A, B, busy = a[:k].reshape(-1, 8).sum(axis=1), b[:k].reshape(-1, 8).sum(axis=1), pm._active(pm._pdb(a[:k].reshape(-1, 8).mean(axis=1), 1e-14))
    held = np.r_[False, A[1:] > 0.5 * A[:-1]]
    gone = np.flatnonzero(busy & held & (10 * np.log10(np.maximum(B, 1e-20) / np.maximum(A, 1e-20)) < -lim["lost_db"]))
    return {"sung_change_db": db_(on), "gap_change_db": db_(gap), "lost_s": pm._r(0.4 * gone.size, 1), "lost_at_s": [round(0.4 * int(i), 1) for i in gone[np.r_[True, np.diff(gone) > 2]]][:12] if gone.size else []}


# ====================================================================== 三样处理。model 是 Runner，自测里换成已知行为的函数
def split(x: np.ndarray, sr: int, model, lim: dict, rate: int = 44100) -> dict:
    lead = (x + carry(x, sr, rate, model)).astype(np.float32)
    back = (x.astype(np.float64) - lead).astype(np.float32)
    q = split_numbers(x, lead, back, sr, lim)
    if q["residual_db"] is not None and q["residual_db"] > lim["sum_residual_db"]:
        raise RuntimeError(f"主唱加和声和原轨差 {q['residual_db']} dB，超过 {lim['sum_residual_db']:g} dB，没有写文件")
    # 加起来等于原轨是减出来的，模型给什么都成立，说明不了拆得对。真拆开的两条，能量加起来不会比原轨多多少
    e = [float(np.sum(np.square(v.astype(np.float64)))) for v in (lead, back, x)]
    q["energy_over_db"] = pm._r(10 * math.log10(max(e[0] + e[1], 1e-20) / max(e[2], 1e-20)), 1)
    if q["energy_over_db"] > lim["energy_over_db"]:
        return {"status": "bypassed", "reason": f"两条的能量加起来比原轨多 {q['energy_over_db']:g} dB（线是 {lim['energy_over_db']:g}）：是互相抵消出来的，没有真的拆开，不用", "mix": 1.0, "numbers": q, "notes": [], "audio": {}, "diff": back}
    notes = []
    if q["backing_to_lead_db"] < lim["none_db"]:
        notes.append(f"和声那条比主唱低 {-q['backing_to_lead_db']:g} dB：这条轨里几乎没有和声，不用拆")
    if q["crowd_s"]:
        notes.append(f"这几段几乎整个归到了和声那条：{'、'.join(f'{a:g}–{b:g} 秒' for a, b in q['crowd_s'])}。一群人一起唱、分不出谁是主唱时会这样；只修主唱那条，这几段就没修到")
    return {"status": "run", "reason": "点名要拆", "mix": 1.0, "numbers": q, "notes": notes, "audio": {"lead_vocals": lead, "backing_vocals": back}, "diff": back}


def wet_line(family: str = "default") -> float:
    return float(next(r["value"] for r in pm.load_targets(family)["rules"] if r["id"] == "vocal_wet"))


def dereverb(x: np.ndarray, sr: int, model, lim: dict, mix: float | None = None, force: bool = False, line: float = -6.0, rate: int = 44100) -> dict:
    mix = lim["mix"] if mix is None else mix
    p = _probe(x, sr)
    wet = p.metric("reverb_level_db")
    q = {"reverb_level_db": wet, "reverb_tail_s": p.metric("reverb_tail_s"), "line_db": line}
    out = {"mix": mix, "numbers": q, "notes": [], "audio": {}, "diff": None}
    if not force and (wet is None or wet <= line):
        return {**out, "status": "skip", "reason": (f"收声后的混响电平 {wet:g} dB，没超过 {line:g} dB 的线" if wet is not None else "找不到 3 处以上的收声，量不出混响多不多") + "；要硬做加 --force"}
    diff = mix * carry(x, sr, rate, model)
    y = x + diff
    d = _probe(y, sr)
    q.update(reverb_level_after_db=d.metric("reverb_level_db"), reverb_tail_after_s=d.metric("reverb_tail_s"), level_drop_db=pm._r(_level(x, sr) - _level(y, sr), 1), **change_numbers(x, y, sr, lim))
    if q["lost_at_s"]:
        out["notes"].append(f"有 {q['lost_s']:g} 秒整块低了 {lim['lost_db']:g} dB 以上（{'、'.join(f'{t:g}' for t in q['lost_at_s'])} 秒起）：多半是很长的混响尾巴，也可能是和声或尾音被当成混响拿走了，先听这几处")
    why = "点名 --force" if force and (wet is None or wet <= line) else f"收声后的混响电平 {wet:g} dB，超过 {line:g} dB 的线"
    if q["level_drop_db"] < -lim["max_rise_db"]:
        return {**out, "status": "bypassed", "diff": diff, "reason": f"{why}；去完反而响了 {-q['level_drop_db']:g} dB，去混响只会变轻：模型的结果不对，不用，继续用原轨"}
    q["changed_db"] = pm._r(common.db(float(np.sqrt(np.mean(np.square(diff))))) - common.db(float(np.sqrt(np.mean(np.square(x))))), 1)
    if q["changed_db"] < lim["same_db"]:
        out["notes"].append(f"改动的那部分比原轨低 {-q['changed_db']:g} dB：这条轨本来就没什么混响，换不换都听不出来")
    if q["level_drop_db"] > lim["max_drop_db"]:
        return {**out, "status": "bypassed", "diff": diff, "reason": f"{why}；去完响度掉了 {q['level_drop_db']:g} dB，超过 {lim['max_drop_db']:g} dB，多半把人声也拿走了：不用，继续用原轨"}
    return {**out, "status": "run", "reason": why, "audio": {"out": y.astype(np.float32)}, "diff": diff}


def turn_back(low: np.ndarray, y: np.ndarray, rate: int, n: int = 8192) -> tuple[np.ndarray, dict]:
    """把修复声的相位转回来。返回 (转好的, {频率: 原来偏了几度})。

    整条的互相关说没有错位，但每个频段的相位都偏了一个固定的角度（2026-12-28 三段人声都一样：150 Hz 落后 60° 上下，10 kHz 超前 41°），
    直接混 30% 会互相抵消，150 Hz 薄 1 dB 多。这里按整条的平均相位差（1/3 倍频程平滑）做一个只转相位的滤波器；左右用同一个，声像不动。"""
    from scipy import signal

    f, p = signal.csd(low, y, rate, nperseg=n, axis=0)
    c = np.conj(p.sum(axis=1))
    g = np.array([c[max(min(int(i / 2 ** (1 / 6)), i - 1), 0): max(math.ceil(i * 2 ** (1 / 6)) + 1, i + 2)].sum() for i in range(len(f))])   # 逐段加，不用累加相减：高频很轻时会被舍入误差淹掉
    g = np.where(np.abs(g) > 0, g / np.maximum(np.abs(g), 1e-300), 1.0)
    g[[0, -1]] = 1.0
    h = np.roll(np.fft.irfft(g, n), n // 2) * np.hanning(n + 1)[:n]
    turned = signal.oaconvolve(y, h[:, None], axes=0)[n // 2: n // 2 + len(y)]
    return turned, {str(q): int(round(-np.degrees(np.angle(g[np.argmin(np.abs(f - q))])))) for q in (150, 1000, 10000)}


def lag_of(b: np.ndarray, a: np.ndarray, rate: int, max_ms: float) -> float | None:
    """b 比 a 晚几个样本，带小数。b、a 是一维的，已经滤到要看的频段。

    post_measure._xcorr 在零位相关有峰值 98% 时直接报 0（周期信号有好几个差不多高的峰），错开一个样本也报 0，不能拿来确认零偏移。
    这里也用那条规则选从哪个峰找起，但要爬到最近的峰顶再插值。"""
    from scipy import fft

    n, m = len(a), int(max_ms * rate / 1000)
    size = fft.next_fast_len(n + m + 1, real=True)
    norm = math.sqrt(float(np.dot(a, a)) * float(np.dot(b, b)))
    if norm < 1e-12:
        return None
    c = fft.irfft(fft.rfft(b, size) * np.conj(fft.rfft(a, size)), size)
    s = np.concatenate([c[size - m:], c[: m + 1]]) / norm
    k = int(np.argmax(s))
    k = m if s[m] >= 0.98 * s[k] else k
    while 0 < k < 2 * m and max(s[k - 1], s[k + 1]) > s[k]:
        k += 1 if s[k + 1] > s[k - 1] else -1
    if not 0 < k < 2 * m:
        return float(k - m)
    y0, y1, y2 = s[k - 1: k + 2]
    return float(k - m + 0.5 * (y0 - y2) / min(y0 - 2 * y1 + y2, -1e-30))


def restore(x: np.ndarray, sr: int, model, lim: dict, mix: float | None = None, rate: int = 48000) -> dict:
    mix = lim["mix"] if mix is None else mix
    q: dict = {}

    def centre(low):
        """左右各跑各的，只拿两边的平均去改中间；两侧原样不动，立体声不会变窄（左右各加各的，六段真人声有五段变窄）。"""
        from scipy import signal

        y = np.asarray(model(low), dtype=np.float64)
        if y.shape != low.shape:
            return y            # carry 会报错
        low = low.astype(np.float64)
        a, b = (v.mean(axis=1, keepdims=True) for v in (low, y))
        sos = signal.butter(4, lim["mid_band_hz"], "bandpass", fs=rate, output="sos")   # 低频的相位本来就偏，拿它对时间会对歪
        late = lambda v: pm._r(lag_of(*(signal.sosfiltfilt(sos, w[:, 0]) for w in (v, a)), rate, lim["lag_ms"]), 2)  # noqa: E731
        q.update(lag_raw_samples=late(b), model_gain_db=pm._r(_level(b, rate) - _level(a, rate)))
        b, q["phase_deg"] = turn_back(a, b, rate)
        q["lag_samples"] = late(b)          # 转相位连几个样本的错位也转回来了；真正混进去的是这一份，再量一次才算数
        q["wet_dry_corr"] = pm._r(float(np.sum(a * b) / max(np.sqrt(np.sum(a * a) * np.sum(b * b)), 1e-20)), 3)
        return low + (b * db2lin(_level(a, rate) - _level(b, rate)) - a)

    diff = carry(x, sr, rate, centre)
    out = {"mix": mix, "numbers": q, "notes": [], "audio": {}, "diff": mix * diff}
    if q["lag_samples"] is None or abs(q["lag_raw_samples"]) > lim["lag_raw_samples"] or abs(q["lag_samples"]) > lim["lag_samples"]:
        return {**out, "status": "bypassed", "reason": f"修复声和原声错开 {q['lag_raw_samples']} 个样本，转完相位还差 {q['lag_samples']} 个，混在一起会发空：不用，继续用原轨"}
    lo, hi = lim["mid_band_hz"]
    mid, wide = band_db(x, sr, lo, hi), _probe(x, sr).metric("width_db") if x.shape[1] == 2 else None
    q["width_db"] = wide
    tries = []
    for status, m in (("run", mix), ("halved", mix / 2)):
        y = x + m * diff
        t = {"mix": m, "mid_change_db": pm._r(band_db(y, sr, lo, hi) - mid)}
        bad = [f"1–4 kHz 变了 {t['mid_change_db']:+g} dB"] if abs(t["mid_change_db"]) > lim["mid_change_db"] else []
        if wide is not None:
            t["width_change_db"] = pm._r(_probe(y, sr).metric("width_db") - wide)
            bad += [f"立体声窄了 {-t['width_change_db']:g} dB"] if t["width_change_db"] < -lim["width_loss_db"] else []
        tries.append({**t, "bad": bad})
        if not bad:
            q.update({k: v for k, v in t.items() if k != "mix"}, tries=tries)
            return {**out, "mix": m, "status": status, "reason": "点名要修" if status == "run" else f"混 {mix:.0%} 时{'、'.join(tries[0]['bad'])}，减半", "audio": {"out": y.astype(np.float32)}, "diff": m * diff}
    q["tries"] = tries
    return {**out, "status": "bypassed", "mix": 0.0, "diff": mix * diff, "reason": f"混 {mix:.0%} 时{'、'.join(tries[0]['bad'])}；减半后{'、'.join(tries[1]['bad'])}：不用，继续用原轨"}


# ====================================================================== 修音前看一眼：是不是叠着别的声部
def layered_share(x: np.ndarray, sr: int, lim: dict) -> tuple[float, list[float]]:
    """2 秒一格，有几成的格子像是几个声部叠着。返回 (占比, 前几处在第几秒)。只量，不跑模型。

    单独一个人唱：能量几乎都落在他那个音的各次谐波上。叠着别的声部时，要么谐波之外剩下很多，要么根本认不出一个音高。
    2026-12-28 拿拆分模型的结果对过：四首歌的整条人声 0.59–0.84 的格子中；拆出来的主唱 0.06、0.25、0.43、0.36
    （最后一首没参与定线），0.43 那首混响重、气声多，谐波之间本来就填满了。认不出来的：两遍唱同一个旋律、音又很准的叠唱。"""
    from fx_space import track_f0

    x = pm.as2d(x)
    t, f0, _ = track_f0(x, sr)
    n = 2 * int(0.0465 * sr)
    f, w = np.fft.rfftfreq(n, 1 / sr), np.hanning(n + 1)[:n, None]
    band = (f >= 150) & (f <= 3500)
    at = np.arange(0, len(x) - n, n // 2)
    e = np.array([pm._pdb(np.mean(np.square(x[a: a + n])), 1e-14) for a in at])
    on = pm._active(e)
    rows = []
    for a in at[on]:
        g = f0[np.searchsorted(t, a / sr): np.searchsorted(t, (a + n) / sr)]
        sung, rest = g.size > 0 and np.isnan(g).mean() <= 0.1, np.nan
        g = g[~np.isnan(g)]
        if sung and 1200 * np.log2(g.max() / g.min()) <= 80:      # 滑音、快颤音里谐波会糊开，不拿来判
            c = float(np.median(g))
            p = np.square(np.abs(np.fft.rfft(x[a: a + n] * w, axis=0))).sum(axis=1)
            own = band & (np.abs(f / c - np.round(f / c)) * c < np.maximum(2.2 * sr / n, 0.012 * f))
            o = p[own].sum() + 1e-20
            # 两个声部正好成四五度时，认出来的是它们共同的低音：那个音的第一、二次谐波是空的
            rest = 0.0 if p[own & (f < 2.5 * c)].sum() < o * 10 ** (lim["low_db"] / 10) else 10 * np.log10((p[band & ~own].sum() + 1e-20) / o)
        rows.append((a / sr, sung, rest))
    r = np.array(rows, dtype=float).reshape(-1, 3)
    cells = [(k, r[r[:, 0] // 2 == k]) for k in np.unique(r[:, 0] // 2)]
    cells = [(2.0 * k, q[:, 1].mean() < lim["voiced_min"] or (np.isfinite(q[:, 2]).any() and np.nanpercentile(q[:, 2], 75) > lim["rest_db"])) for k, q in cells if len(q) >= 8]
    hit = [float(t0) for t0, h in cells if h]
    return (len(hit) / len(cells) if len(cells) >= 4 else 0.0), hit[:4]


def harmony_hint(inp: dict) -> list[str]:
    """sp.py vocal 点了修音时用：像是叠着别的声部，就提示先拆再修。只提示，不自动拆。
    和声已经是单独一条的（项目里有，或者就在旁边）不提示：没有可拆的了。inp 是 vocal_chain.load_vocal 给的。"""
    p = inp.get("path")
    if "backing_vocals" in (inp.get("stems") or {}) or (p and (Path(p).parent / "backing_vocals.wav").is_file()):
        return []
    lim = limits()["hint"]
    share, at = layered_share(inp["x"], inp["sr"], lim)
    if share < lim["share"]:
        return []
    ok, why = st.post_model_ready("split")
    return [f"这条人声有 {share:.0%} 的时间像是几个声部叠着唱，或者混响很重（比如 {'、'.join(f'{t:g}' for t in at)} 秒起）。修音是按单独一个声部做的，叠着的地方会修坏。"
            + "只修主唱那条：能从 Suno 下到官方分轨的，用官方的主唱；没有就先拆开，"
            + ("sp.py vocal-models split <这条轨>" if ok else f"sp.py vocal-models split，现在用不了：{why}")]


# ====================================================================== 读、写
def load_input(target: str, track: str) -> dict:
    p = Path(target)
    project = None
    if not p.is_file():
        project = common.resolve_project(target)
        p = project / "05_stems" / f"{track}.wav"
        if not p.is_file():
            have = "、".join(sorted(f.stem for f in p.parent.glob("*.wav"))) or "空的"
            raise VocalModelError(f"05_stems 里没有 {track}.wav（现有：{have}）")
    try:
        x, sr = common.read_audio(p)
    except (RuntimeError, OSError, ValueError) as e:
        raise VocalModelError(f"读不了 {p}：不是声音文件，或者坏了（{str(e).splitlines()[-1][:200]}）") from e
    if x.shape[1] > 2:
        raise VocalModelError(f"只收单声道和立体声，这个文件是 {x.shape[1]} 声道")
    if not np.all(np.isfinite(x)):
        raise VocalModelError("文件里有非有限数")
    if len(x) < sr or not np.any(np.abs(x) > 1e-5):
        raise VocalModelError("这条人声不到 1 秒，或者是静音")
    base = project / "06_mix" / "vocal-models" if project else p.resolve().parent / f"vocal-models-{p.stem}"
    return {"path": p, "project": project, "x": x.astype(np.float64), "sr": sr, "out": base, "sha256": common.sha256_file(p)}


def source_of(inp: dict) -> dict:
    """输入这条轨以前经过哪些模型、能不能进成品。认不出来源就是“不知道”。"""
    known = stem_origin.separated(inp["path"].resolve().parent)
    comment = None
    if inp["project"]:
        spec = common.read_json(inp["project"] / "01_analysis" / "source-spec.json", {}) or {}
        known = {f["sha256"]: f["stem_origin"] for f in spec.get("files") or [] if f.get("sha256") and isinstance(f.get("stem_origin"), dict)} | known
    if inp["sha256"] not in known and (probe := common.find_tool("ffprobe")):
        r = common.run([probe, "-v", "error", "-show_entries", "format_tags=comment", "-of", "default=nw=1:nk=1", inp["path"]], check=False)
        comment = r.stdout
    o = stem_origin.origin(inp["sha256"], comment, known)
    return {**o, "models": o.get("models") or [], "release_ok": o.get("release_ok") or ("yes" if o["from"] == stem_origin.SUNO else "unknown")}


def names(op: str, track: str) -> dict:
    """这一次会写哪些文件。去混响、修复按轨分开：先做主唱再做和声，两条都留着，清单里也都有，混音一次都能用上。"""
    tail = "" if op == "split" or track == "lead_vocals" else f"-{track}"
    own = TRACKS if op == "split" else (track,)
    return {"audio": [f"{t}{s}.wav" for t in own for s in ("", "_diff")], "json": f"vocal-models{tail}.json", "md": f"vocal-models{tail}.md"}


def _ours(f: Path) -> dict:
    """同一个目录里以前写的 upgrade-layers.yaml、separation.json。不是本命令写的、读不了的，当没有。"""
    import yaml

    try:
        d = yaml.safe_load(f.read_text(encoding="utf-8")) if f.is_file() else None      # JSON 也是合法的 YAML
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        d = None
    return d if isinstance(d, dict) and d.get("tool") == "sp.py vocal-models" else {}


def check_out(inp: dict, out: Path) -> None:
    """不盖掉别的东西：人声自己的文件夹不能当输出；里面有同名的声音或报告、又不是本命令写的，也不行。"""
    if out.resolve() == inp["path"].resolve().parent:
        raise VocalModelError("输出目录不能就是人声所在的文件夹，会盖掉原来的文件；换一个 --out")
    reports = [names("restore", t) for t in TRACKS]
    have = [n for n in (*MINE, *(r["md"] for r in reports)) if (out / n).exists()]
    if have and not any((out / r["json"]).is_file() for r in reports):
        raise VocalModelError(f"{out} 里已经有 {'、'.join(have)}，不是这个命令写的，不覆盖；换一个 --out")


def write(op: str, inp: dict, res: dict, model, out: Path, track: str, save_diff: bool, license_: dict) -> dict:
    import yaml

    spec, sr, n = st.POST_MODELS[op], inp["sr"], names(op, track)
    src = source_of(inp)
    ok = max((src["release_ok"], license_["release_ok"]), key=stem_origin.STRICT.get)
    files = {(track if k == "out" else k): v for k, v in res["audio"].items()}
    head = {"tool": "sp.py vocal-models", "script": "vocal_models.py", "version": VERSION, "created": common.now_iso(), "op": op}
    same_model = license_["license_note"] == spec["license_note"]        # post_model_license 对过校验值，对不上会改这一句
    model_row = {k: spec[k] for k in ("name", "model", "repo", "commit", "rate", "chunk", "precision")} | license_ | ({} if same_model else {"commit": None})
    # 同一个目录里另一条轨以前的结果：文件还在、没被改过的，清单里接着留着
    before = {f: _ours(out / f) for f in ("separation.json", "upgrade-layers.yaml")}
    keep = lambda r: op != "split" and (out / str(r.get("file"))).is_file() and common.sha256_file(out / str(r["file"])) == r.get("sha256")  # noqa: E731
    others = {k: r for k, r in (before["separation.json"].get("tracks") or {}).items() if k != track and before["separation.json"].get("op") == op and keep(r)}
    layers = [r for r in before["upgrade-layers.yaml"].get("replacements") or [] if r.get("role") in others and keep(r)]
    drop = ["upgrade-layers.yaml", "separation.json", *n["audio"]]
    if before["separation.json"].get("op") not in (None, op):       # 这个目录上次做的是另一样：整个换掉，不留没有来源记录的旧声音
        drop += [f for f in MINE if f not in drop] + [r[k] for r in (names("restore", t) for t in TRACKS) for k in ("json", "md")]
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".writing-", dir=out) as td:
        new, rows = Path(td), {}
        for name, y in files.items():
            common.write_wav(new / f"{name}.wav", y, sr, "FLOAT")
            rows[name] = {"file": f"{name}.wav", "sha256": common.sha256_file(new / f"{name}.wav"), "sample_rate": sr, "frames": len(y), "models": [*src["models"], spec["model"]], "release_ok": ok}
        if save_diff and res["diff"] is not None:
            common.write_wav(new / f"{track}_diff.wav", np.asarray(res["diff"], dtype=np.float32), sr, "FLOAT")
        rep = {**head, "input": {"path": str(inp["path"]), "sha256": inp["sha256"], "sample_rate": sr, "channels": inp["x"].shape[1], "frames": len(inp["x"]), "origin": src},
               "status": res["status"], "reason": res["reason"], "mix": res["mix"], "numbers": res["numbers"],
               "model": model_row, "speed": getattr(model, "info", {}), "seams": getattr(model, "seams", {}),
               "outputs": rows, "notes": list(res["notes"]), "status_of_limits": "assumption"}
        rep["notes"] += [f"{k}在分块的接缝处有 {v['steps']} 处台阶（{v['at_s']} 秒），先听这几处" for k, v in rep["seams"].items() if v["seam"]]
        if rows and ok != "yes":
            why = license_["license_note"] if license_["release_ok"] != "yes" else f"送进来的这条轨{'来源不明' if ok == 'unknown' else '本身就不能进成品（' + '、'.join(src['models']) + '）'}"
            rep["notes"].append(f"做出来的轨{'能不能' if ok == 'unknown' else '不能'}进要发行的成品{'还不确定' if ok == 'unknown' else ''}：{why}")
        if others:
            rep["notes"].append(f"这个目录里还留着以前做的{'、'.join(others)}，--layers 指到这里会一起用上")
        if rows or others:
            common.write_json(new / "separation.json", {**head, "mode": op, "input": str(inp["path"]), "tracks": {**others, **rows}})
        if op != "split" and (rows or layers):
            base = {r["role"]: before["upgrade-layers.yaml"]["base_sha256"][r["role"]] for r in layers}
            if rows:
                # 接着上一步做的（先去混响再修复）：对的还是最早那条分轨，不然混音会说不是同一个文件
                prev = _ours(inp["path"].parent / "upgrade-layers.yaml")
                chained = any(r.get("sha256") == inp["sha256"] and r.get("role") == track for r in prev.get("replacements") or [])
                base[track] = prev["base_sha256"][track] if chained else inp["sha256"]
                layers = [*layers, {"file": f"{track}.wav", "bus": "vocal_bus", "role": track, "gain_db": 0.0, "source": inp["path"].name, "sha256": rows[track]["sha256"]}]
            doc = {"version": 1, "tool": "sp.py vocal-models", "how": "sp.py mix 或 post 加 --layers <这个目录>，就用处理过的这条代替原分轨", "base_sha256": base, "layers": [], "replacements": layers}
            (new / "upgrade-layers.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
        common.write_json(new / n["json"], rep)
        (new / n["md"]).write_text(render_md(rep), encoding="utf-8", newline="\n")
        # 到这里都写好了。先撤旧清单再换声音，最后放新清单：任何一刻停下来，清单都不会指着对不上的文件
        for f in (out / f for f in (*drop, n["json"], n["md"])):
            if f.is_file():
                with open(f, "r+b"):        # 正在被播放器占着的，在这里就报错，旧的一样都还没动
                    pass
        for f in drop:
            (out / f).unlink(missing_ok=True)
        for f in sorted(new.iterdir(), key=lambda f: (f.name == "upgrade-layers.yaml", f.suffix != ".wav", f.name)):
            os.replace(f, out / f.name)
    return rep


NUMBERS = {"backing_to_lead_db": "和声比主唱响多少 dB", "backing_present_share": "主唱在唱的时间里，和声也在响的占比", "backing_rel_p10_db": "和声比主唱，最轻的一成时间 dB（没有和声的地方，它就是漏过去的主唱）",
           "backing_rel_p90_db": "和声比主唱，最响的一成时间 dB", "residual_db": "两条相加对原轨的误差 dB", "reverb_level_db": "收声后的混响电平 dB，处理前", "reverb_level_after_db": "收声后的混响电平 dB，处理后（找到的收声点和处理前不是同一批，两个数别相减，看“停下来以后”那行）",
           "reverb_tail_s": "尾巴 60 dB 衰减要几秒，处理前", "reverb_tail_after_s": "尾巴 60 dB 衰减要几秒，处理后", "line_db": "超过它才做 dB", "level_drop_db": "响度掉了 dB", "changed_db": "改动的那部分比原轨 dB", "energy_over_db": "两条的能量加起来比原轨多 dB（拆开的在 0 上下）",
           "sung_change_db": "唱着的时候变了 dB", "gap_change_db": "停下来以后（尾巴和空隙）变了 dB", "lost_s": "整块没了的时间 秒", "lag_raw_samples": "修复声比原声晚几个样本（看 1–4 kHz，转相位之前）", "lag_samples": "转完相位以后还差几个样本",
           "phase_deg": "修复声在 150、1000、10000 赫兹的相位偏了几度（已转回）", "wet_dry_corr": "转回以后修复声和原声的波形相关", "model_gain_db": "模型自己把响度改了 dB（已还原）", "mid_change_db": "1–4 kHz 变了 dB", "width_db": "原轨的立体声宽度 dB（侧声道比中间）", "width_change_db": "立体声宽度变了 dB"}


def render_md(rep: dict) -> str:
    m, s = rep["model"], rep["speed"]
    L = [f"# {m['name']}：{Path(rep['input']['path']).name}", "", f"- 结果：{ZH[rep['status']]}。{rep['reason']}", f"- 干湿比：{rep['mix']:.0%}",
         f"- 模型：{m['model']}，{m['repo']}，{'提交 ' + m['commit'][:12] if m['commit'] else '本机这份和登记的不一样，不知道是哪个提交'}", f"- 许可：代码 {m['code_license']}；权重 {m['weights_license']}。{m['license_note']}",
         f"- 输入：{rep['input']['sample_rate']} Hz，{rep['input']['channels']} 声道，{rep['input']['frames'] / rep['input']['sample_rate']:.1f} 秒；来源：{rep['input']['origin']['from']}"]
    if s:
        L.append(f"- 用时 {s['wall_s']} 秒（{s['x_realtime']} 倍实时），{s['device']}" + (f"，显存峰值 {s['vram_gb']} GB" if s.get("vram_gb") else ""))
    L += [f"- {n}" for n in rep["notes"]]
    show = lambda v: "、".join(str(x) for x in v.values()) if isinstance(v, dict) else v + 0.0 if isinstance(v, float) else v  # noqa: E731 加 0.0：不写 -0.0
    L += ["", "| 量到的 | 数 |", "|---|---|"] + [f"| {t} | {show(rep['numbers'][k])} |" for k, t in NUMBERS.items() if rep["numbers"].get(k) not in (None, [])]
    if rep["seams"]:
        L += ["", "接缝检查：" + "；".join(f"{k} {v['seams']} 处边界，{'太少，不判' if v['steps'] is None else str(v['steps']) + ' 处台阶'}" for k, v in rep["seams"].items()) + "。"]
    if rep["outputs"]:
        L += ["", "写出：" + "、".join(r["file"] for r in rep["outputs"].values()) + "。"]
        L.append("用到混音里：把两条放进 inbox 代替原来那条人声，重跑 sp.py ingest。" if rep["op"] == "split" else "用到混音里：sp.py mix 或 post 加 --layers <这个目录>。")
    L += ["", "线都是待确认假设；这里只写量到的数，好不好听要你听。"]
    return "\n".join(L) + "\n"


# ====================================================================== 命令
def show_status() -> int:
    for op in OPS:
        s, (ok, why) = st.POST_MODELS[op], st.post_model_ready(op)
        print(f"[{'装好了' if ok else '没装  '}] {op:<9} {s['name']}：{s['note']}{'' if ok else '（' + why + '）'}")
        print(f"           {s['repo']}  提交 {s['commit'][:12]}  代码 {s['code_license']}，权重 {s['weights_license']}")
    print("三样都默认不跑，点名才做。没装的装法见 references/local-studio.md 第 5 节，要先问过用户。")
    return 0


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py vocal-models", description="人声模型（点名才做）：主唱与和声拆分、去混响、人声修复。原文件不动，不重采样")
    ap.add_argument("op", choices=["status", *OPS])
    ap.add_argument("target", nargs="?", help="人声 WAV，或项目名 / 项目目录")
    ap.add_argument("--track", default="lead_vocals", choices=TRACKS, help="项目里用哪条分轨")
    ap.add_argument("--mix", type=float, help="0 到 1。dereverb：拿掉多少混响，默认 1；restore：修复声占多少，默认 0.3")
    ap.add_argument("--force", action="store_true", help="dereverb：没超线也做")
    ap.add_argument("--overlap", type=int, help="每个样本被几块盖住，至少 2；越大越慢。拆分试过 2、4、8，结果差不多")
    ap.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    ap.add_argument("--timeout", type=float, help="最多跑多少秒")
    ap.add_argument("--save-diff", action="store_true", help="另写一条模型改动的那部分，方便听它拿走了什么")
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--json", action="store_true", help="把报告打印成 JSON")
    a = ap.parse_args(argv)
    if a.op == "status":
        return show_status()
    say = (lambda s: print(s, file=sys.stderr)) if a.json else print
    try:
        if not a.target:
            raise VocalModelError("要写人声文件或项目名")
        if a.mix is not None and (a.op == "split" or not 0 < a.mix <= 1):
            raise VocalModelError("--mix 要大于 0、不超过 1，只给 dereverb 和 restore 用")
        if a.overlap is not None and not 2 <= a.overlap <= 16:
            raise VocalModelError("--overlap 是 2 到 16：只盖一层，块和块之间会有台阶；再多只是更慢")
        inp = load_input(a.target, a.track)
        out = Path(a.out) if a.out else inp["out"] / a.op
        check_out(inp, out)
    except (VocalModelError, SystemExit) as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    ok, why = st.post_model_ready(a.op)
    if not ok:
        print(f"用不了：{why}。不自动下载；装法见 references/local-studio.md 第 5 节", file=sys.stderr)
        return 3
    lim, spec = limits()[a.op], st.POST_MODELS[a.op]
    out.mkdir(parents=True, exist_ok=True)
    model = Runner(a.op, a.device, a.overlap, out / "logs" / f"{a.op}.log", a.timeout, say)
    say(f"{spec['name']}：{inp['path'].name}，{len(inp['x']) / inp['sr']:.0f} 秒，{inp['sr']} Hz …")
    try:
        if a.op == "split":
            res = split(inp["x"], inp["sr"], model, lim, spec["rate"])
        elif a.op == "dereverb":
            res = dereverb(inp["x"], inp["sr"], model, lim, a.mix, a.force, wet_line(), spec["rate"])
        else:
            res = restore(inp["x"], inp["sr"], model, lim, a.mix, spec["rate"])
        rep = write(a.op, inp, res, model, out, a.track, a.save_diff, st.post_model_license(a.op))
    except (RuntimeError, OSError) as e:
        print(f"没做成：{e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print((out / names(a.op, a.track)["md"]).read_text(encoding="utf-8"))
        print(f"写到 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
