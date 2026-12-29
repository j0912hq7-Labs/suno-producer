"""人声模型（主唱与和声拆分、去混响、人声修复）的自测。合成信号、临时目录，不联网，不碰真实项目。

用法
  python scripts/selftest_vocal_models.py            # 全部；模型装好了就多跑一组真的，没装写明跳过
  python scripts/selftest_vocal_models.py --only carry,split
  python scripts/selftest_vocal_models.py --no-real  # 不跑真模型

退出码：0 全过；1 有没过的；2 参数有误。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pickle
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np
import yaml

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import mix_engine as me  # noqa: E402
import post_measure as pm  # noqa: E402
import post_models_worker as pw  # noqa: E402
import selftest_measure as sm  # noqa: E402
import stem_origin  # noqa: E402
import studio_tools as st  # noqa: E402
import vocal_models as vm  # noqa: E402
from separate import residual_db, seam_check  # noqa: E402

RES: list[tuple[str, bool, str]] = []
LIM = vm.limits()
SR = 48000
NOTES = [261.63, 293.66, 329.63, 392.0, 349.23, 329.63]


def check(name: str, ok, detail="") -> None:
    RES.append((name, bool(ok), str(detail)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {detail}"))


def rdb(a, b) -> float:
    """a 比 b 低多少 dB。"""
    r = lambda v: float(np.sqrt(np.mean(np.square(np.asarray(v, dtype=np.float64)))))  # noqa: E731
    return 20 * np.log10(max(r(a), 1e-15) / max(r(b), 1e-15))


def quiet(fn, *a, **k):
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        r = fn(*a, **k)
    return r, o.getvalue() + e.getvalue()


def raises(fn, text: str) -> bool:
    try:
        fn()
    except RuntimeError as e:
        return text in str(e)
    return False


def noise(sr: int, n: int, ch: int, lo=None, hi=None, seed: int = 3) -> np.ndarray:
    x = np.column_stack([sm.brick(sm.rng(seed + c).standard_normal(n) * 0.1, sr, lo, hi) if lo or hi else sm.rng(seed + c).standard_normal(n) * 0.1 for c in range(ch)])
    f = int(0.05 * sr)
    x[:f] *= np.linspace(0, 1, f)[:, None]
    x[-f:] *= np.linspace(1, 0, f)[:, None]
    return x.astype(np.float32).astype(np.float64)


def voice(seed: int = 5, up: float = 1.0) -> np.ndarray:
    """假人声：有气口、齿音、停顿。"""
    v, _ = sm.vocal(SR, [{"hz": h * up} for h in NOTES], seed=seed, sib_db=-14.0, breath_db=-26.0, vib=(5.5, 25.0))
    return v


def f32(x) -> np.ndarray:
    return np.asarray(x, dtype=np.float32).astype(np.float64)


def low_of(y: np.ndarray, rate: int):
    """假模型：不管送进来什么，都还回已知答案 y（换成模型的采样率）。"""
    return lambda low: vm.to_rate(y, SR, rate, len(low)).astype(np.float32)


# ====================================================================== 只搬差值
def t_carry(tmp: Path) -> None:
    n = 100003
    for sr, ch, rate in ((48000, 2, 44100), (44100, 1, 44100), (96000, 2, 44100), (44100, 2, 48000), (88200, 1, 48000)):
        x = noise(sr, n, ch)
        d = vm.carry(x, sr, rate, lambda v: v)
        check(f"模型什么都不做：{sr} Hz {ch} 声道、模型 {rate} Hz，输出和原轨逐样本相同", d.shape == x.shape and np.array_equal(x + d, x), rdb(d, x))
        x = noise(sr, n, ch, 200, 9000)
        y = x + vm.carry(x, sr, rate, lambda v: v * 0.5)
        check(f"差值搬回来对得齐：{sr} Hz、模型 {rate} Hz，减半的模型正好减半，误差低于 −100 dB", rdb(y - 0.5 * x, x) < -100, rdb(y - 0.5 * x, x))
    hi, lo = noise(96000, n, 2, 26000, 40000), noise(96000, n, 2, 200, 15000, seed=9)
    y = hi + lo + vm.carry(hi + lo, 96000, 44100, lambda v: v * 0)
    check("96 kHz 的原轨，模型全拿掉：22.05 kHz 以上原样留着，以下拿干净", rdb(y - hi, hi) < -80, rdb(y - hi, hi))
    x = noise(48000, n, 2)
    check("模型还回来的长度不对会报错，不会悄悄错位", raises(lambda: vm.carry(x, 48000, 44100, lambda v: v[1:]), "长度"))
    check("模型算出非有限数会报错，不会写进文件", raises(lambda: vm.carry(x, 48000, 44100, lambda v: v * np.nan), "非有限数"))


# ====================================================================== 分块推理的进程
def t_worker(tmp: Path) -> None:
    sr = st.POST_MODELS["dereverb"]["rate"]
    x = noise(sr, 34 * sr + 77, 2).astype(np.float32)
    r = vm.Runner("dereverb", engine="none", python=Path(sys.executable), log=tmp / "w.log")
    y = r(x)
    check("另起进程、分块重叠加窗，什么都不做时误差低于 −120 dB", y.shape == x.shape and rdb(y - x, x) < -120, rdb(y - x, x))
    check("跑完就查接缝，输出和差值两条都查，没有台阶", r.seams["输出"]["seam"] is False and r.seams["输出"]["seams"] >= 5 and set(r.seams) == {"输出", "差值"}, r.seams)
    check("记下用时和倍数，日志留着", r.info["wall_s"] > 0 and r.info["x_realtime"] > 0 and (tmp / "w.log").is_file(), r.info)
    m = vm.Runner("split", engine="none", python=Path(sys.executable))
    check("立体声的模型遇到单声道：还回来还是单声道，内容不变", (q := m(x[: 3 * sr, :1])).shape == (3 * sr, 1) and rdb(q - x[: 3 * sr, :1], x) < -120, q.shape)

    # 模型每三块有一块小声：重叠加窗没有台阶，硬切有。不能一块大一块小地交替（两层一平均就看不出来了），频率也不能让切口正好过零
    chunk, k = 4 * sr, [0]

    def uneven(b):
        k[0] += b.shape[0]
        return b * (1.0 if k[0] % 3 else 0.6)

    tone = np.column_stack([sm.tone(34 * sr, sr, 220.3), sm.tone(34 * sr, sr, 220.3)])
    y, edges = pw.overlap_add(tone.T, uneven, chunk, 2, 1)
    good = seam_check(y.T, sr, edges, tone)
    jump = np.abs(np.diff(y)).max() / np.abs(np.diff(tone, axis=0)).max()      # 不只看边界：整条里任何一处跳变都会让相邻样本差变大
    hard = np.concatenate([tone[a: a + chunk // 2] * (1.0 if i % 3 else 0.6) for i, a in enumerate(range(0, len(tone), chunk // 2))])
    bad = seam_check(hard, sr, list(range(chunk // 2, len(tone), chunk // 2)), tone)
    check("各块音量不一样时，重叠加窗没有台阶，边界以外也没有；硬切的同一个模型会被查出来", good["seam"] is False and jump < 1.05 and bad["seam"] is True, (good, jump, bad))


# ====================================================================== 主唱与和声
def t_split(tmp: Path) -> None:
    a, b = voice(5), voice(8, 1.26)
    lead = f32(np.column_stack([a, a]))
    back = f32(np.column_stack([b * 0.6, b * 0.3]))
    x = f32(lead + back)
    r = vm.split(x, SR, low_of(lead, 44100), LIM["split"])
    L, B, q = r["audio"]["lead_vocals"], r["audio"]["backing_vocals"], r["numbers"]
    check("认出主唱的模型：主唱、和声各自和答案的误差低于 −60 dB", rdb(L - lead, lead) < -60 and rdb(B - back, back) < -60, (rdb(L - lead, lead), rdb(B - back, back)))
    check("主唱加和声等于原轨，误差低于 −120 dB；都是 32 位浮点，长度不变", residual_db(L.astype(np.float64) + B, x)["residual_db"] < -120 and L.dtype == B.dtype == np.float32 and L.shape == B.shape == x.shape, residual_db(L.astype(np.float64) + B, x))
    check("报告的和声比主唱响多少，和真的一样（1 dB 以内）", abs(q["backing_to_lead_db"] - (vm._level(back, SR) - vm._level(lead, SR))) < 1 and q["backing_present_share"] > 0.5 and not r["notes"], q)
    r = vm.split(lead, SR, lambda v: v, LIM["split"])
    check("只有主唱的轨：和声那条是静音，写明不用拆", not np.any(r["audio"]["backing_vocals"]) and any("几乎没有和声" in n for n in r["notes"]), r["notes"])
    check("主唱加和声对不上原轨时不写文件，报错", raises(lambda: vm.split(x, SR, low_of(lead, 44100), {**LIM["split"], "sum_residual_db": -400}), "没有写文件"))


# ====================================================================== 去混响
def wet_voice(level: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    from scipy import signal

    v, n = voice(), int(1.6 * SR)
    t, r = np.arange(n) / SR, sm.rng(11)
    dry = np.column_stack([v, v])
    rev = np.column_stack([signal.fftconvolve(v, r.standard_normal(n) * 10 ** (-3 * t / 1.6))[: v.size] for _ in range(2)])
    return f32(dry), f32(rev * level * np.sqrt(np.mean(dry ** 2) / np.mean(rev ** 2)))


def t_dereverb(tmp: Path) -> None:
    lim, line = LIM["dereverb"], -9.0      # 混响和干声一样响时，这个指标是 -7.6
    dry, rev = wet_voice()
    x, calls = f32(dry + rev), []

    def answer(low):
        calls.append(1)
        return low_of(dry, 44100)(low)

    r = vm.dereverb(dry, SR, answer, lim, line=line)
    check("混响没超线：不做，不启动模型，不写音频，说明要硬做加 --force", r["status"] == "skip" and not calls and not r["audio"] and "--force" in r["reason"], r["reason"])
    r = vm.dereverb(x, SR, answer, lim, line=line)
    q = r["numbers"]
    check("混响超线：做，和干声的误差低于 −60 dB", r["status"] == "run" and q["reverb_level_db"] > line and rdb(r["audio"]["out"] - dry, dry) < -60, (r["reason"], rdb(r["audio"].get("out", x) - dry, dry)))
    check("报告的数对得上：尾巴降了 10 dB 以上，唱着的时候变化不到 3.5 dB", q["reverb_level_after_db"] < q["reverb_level_db"] - 10 and q["gap_change_db"] < -10 and abs(q["sung_change_db"]) < 3.5, q)
    h = vm.dereverb(x, SR, answer, lim, mix=0.5, line=line)["audio"]["out"]
    check("--mix 0.5：正好留下一半混响", rdb(h - (dry + 0.5 * rev), rev) < -60, rdb(h - (dry + 0.5 * rev), rev))
    check("--force：没超线也做", vm.dereverb(dry, SR, answer, lim, force=True, line=line)["status"] == "run")
    r = vm.dereverb(x, SR, lambda v: v * 0.05, lim, line=line)
    check("响度掉了 10 dB 以上：整条不用，不写音频，写明继续用原轨", r["status"] == "bypassed" and not r["audio"] and "继续用原轨" in r["reason"] and r["numbers"]["level_drop_db"] > 10, r["reason"])
    hole = dry.copy()
    a = int(2.5 * SR)
    hole[a: a + int(1.2 * SR)] = 0
    r = vm.dereverb(x, SR, low_of(hole, 44100), lim, line=line)
    check("有一段被整个拿走：写出在第几秒，提醒先听", any(2.0 <= t <= 3.8 for t in r["numbers"]["lost_at_s"]) and any("先听这几处" in n for n in r["notes"]), r["numbers"])


# ====================================================================== 人声修复
def t_same(tmp: Path) -> None:
    """模型什么都不做时，三样的输出都要和原轨一样，44.1 kHz 模型管不到的 23.5 kHz 也要在：主信号没有跟着重采样。"""
    dry, _ = wet_voice()
    x = f32(dry + 0.02 * np.sin(2 * np.pi * 23500 * np.arange(len(dry)) / SR)[:, None])
    a = {"split": vm.split(x, SR, lambda low: low, LIM["split"])["audio"]["lead_vocals"], "dereverb": vm.dereverb(x, SR, lambda low: low, LIM["dereverb"], force=True)["audio"]["out"]}
    for k, y in a.items():
        check(f"模型什么都不做：{k} 的输出和原轨逐样本相同，23.5 kHz 的声音也在", np.array_equal(y, x.astype(np.float32)), rdb(y - x, x))


def t_restore(tmp: Path) -> None:
    lim = LIM["restore"]
    v, w = voice(), voice(9)
    x = f32(np.column_stack([v + 0.3 * w, v - 0.3 * w]))
    go = lambda fn, **k: vm.restore(x, SR, fn, lim, **k)  # noqa: E731
    r = go(lambda low: low * 0.4)
    check("模型把音量改小了：按输入还原，混进去以后和原声一样（误差低于 −80 dB）", r["status"] == "run" and rdb(r["audio"]["out"] - x, x) < -80 and abs(r["numbers"]["model_gain_db"] + 8) < 0.2 and r["mix"] == 0.3, (r["reason"], r["numbers"]))
    r = go(lambda low: low)
    check("模型什么都不做：输出和原声的误差低于 −200 dB", r["status"] == "run" and rdb(r["audio"]["out"] - x, x) < -200, rdb(r["audio"].get("out", 0 * x) - x, x))

    def twist(low):
        """每个频段转一个角度：低频落后 60°，高频超前 45°，幅度不变。真模型就是这样的。"""
        f = np.fft.rfftfreq(len(low), 1 / SR)
        a = np.interp(np.log10(np.maximum(f, 1)), np.log10([60, 1500, 12000]), np.radians([-60.0, 0.0, 45.0]))
        return np.fft.irfft(np.fft.rfft(low, axis=0) * np.exp(1j * a)[:, None], len(low), axis=0)

    r = go(twist)
    raw = x + 0.3 * (twist(x) - x)
    check("修复声每个频段相位偏一个角度：先转回来再混，和原声的误差低于 −40 dB；不转的话只有 −20 dB 上下", r["status"] == "run" and rdb(r["audio"]["out"] - x, x) < -40 < -25 < rdb(raw - x, x) and r["numbers"]["phase_deg"]["10000"] > 30, (rdb(r["audio"].get("out", 0 * x) - x, x), rdb(raw - x, x), r["numbers"]))
    q = r["numbers"]
    check("转完相位再量一次，混进去的那份没有错开（0.1 个样本以内）", abs(q.get("lag_samples", 9)) < 0.1 and "lag_raw_samples" in q, q)

    from scipy import signal
    low_mid = signal.sosfiltfilt(signal.butter(4, [1000, 1400], "bandpass", fs=SR, output="sos"), noise(SR, 6 * SR, 1)[:, 0])
    late = np.roll(low_mid, 1)
    check("只错开 1 个样本也量得出来（post_measure 的互相关会报 0，不能拿来查这个）", abs(vm.lag_of(late, low_mid, SR, 20) - 1) < 0.05 and pm._xcorr(late, low_mid, SR, 20)[0] == 0, (vm.lag_of(late, low_mid, SR, 20), pm._xcorr(late, low_mid, SR, 20)))
    r = go(lambda low: np.roll(low, 3, axis=0))
    q = r["numbers"]
    check("修复声晚了 3 个样本：写明晚了 3 个，转回来再混，和原声的误差低于 −40 dB", r["status"] == "run" and abs(q["lag_raw_samples"] - 3) < 0.1 and abs(q["lag_samples"]) < 0.1 and rdb(r["audio"]["out"] - x, x) < -40, (r["reason"], q))
    r = go(lambda low: np.roll(low, 40, axis=0))
    check("修复声晚了 40 个样本：转不回来，不用", r["status"] == "bypassed" and abs(r["numbers"]["lag_raw_samples"] - 40) < 0.5 and "40" in r["reason"] and not r["audio"], (r["reason"], r["numbers"]))
    with swap(vm, turn_back=lambda low, y, rate, n=8192: (y, {})):
        r = go(lambda low: np.roll(low, 3, axis=0))
    check("转相位那一步要是没起作用：第二次量会拦下来，不用", r["status"] == "bypassed" and abs(r["numbers"]["lag_samples"] - 3) < 0.1 and not r["audio"], (r["reason"], r["numbers"]))

    mono = lambda low: np.repeat(low.mean(axis=1, keepdims=True), 2, axis=1)  # noqa: E731
    r = go(mono)
    o = r["audio"].get("out", 0 * x).astype(np.float64)
    check("模型把立体声弄没了：两侧原样留着，只改中间，宽度不变窄", r["status"] == "run" and rdb((o - x)[:, 0] - (o - x)[:, 1], x[:, 0] - x[:, 1]) < -100 and abs(r["numbers"]["width_change_db"]) < 0.02, (r["reason"], r["numbers"]))
    deep = np.sin(2 * np.pi * 25 * np.arange(len(x)) / SR)[:, None] * np.sqrt(2 * np.mean(x.mean(axis=1) ** 2))     # 25 Hz：响度几乎不算它，中间声道的能量却多了
    r = go(lambda low: low + 0.9 * deep)
    check("立体声窄了一点：减半后过线，按减半的用，理由写明", r["status"] == "halved" and r["mix"] == 0.15 and "立体声窄了" in r["reason"] and r["numbers"]["width_change_db"] >= -lim["width_loss_db"], (r["reason"], r["numbers"]))
    r = go(lambda low: low + 4 * deep)
    check("立体声窄了很多：减半也不过，退回，不写音频；差值照点名的 30% 给，方便听没用上的那一版", r["status"] == "bypassed" and not r["audio"] and len(r["numbers"]["tries"]) == 2 and rdb(r["diff"], x) > -30, (r["reason"], rdb(r["diff"], x)))
    lo, hi = lim["mid_band_hz"]

    def bright(low):
        f = np.fft.rfftfreq(len(low), 1 / SR)
        s = np.fft.rfft(low, axis=0)
        s[(f >= lo) & (f < hi)] *= 6.0
        return np.fft.irfft(s, len(low), axis=0)

    r = go(bright)
    check("1–4 kHz 变了 1 dB 以上：不用，理由里写变了多少", r["status"] == "bypassed" and "1–4 kHz 变了" in r["reason"], (r["reason"], r["numbers"]))
    m = vm.restore(x[:, :1], SR, lambda low: low, lim)
    check("单声道也能修，不查宽度", m["status"] == "run" and m["audio"]["out"].shape == x[:, :1].shape and "width_change_db" not in m["numbers"], m["numbers"])


# ====================================================================== 命令：读项目、写文件、来源记录、接进混音
class FakeRunner:
    """代替 vm.Runner：不启动进程，把 answer 里记的答案还回去。"""

    answer = staticmethod(lambda low: low)

    def __init__(self, op, *a, **k):
        self.op, self.info, self.seams = op, {"wall_s": 1.0, "x_realtime": 0.1, "device": "假的", "vram_gb": 0}, {}

    def __call__(self, low):
        return type(self).answer(low)


@contextlib.contextmanager
def swap(obj, **kw):
    old = {k: getattr(obj, k) for k in kw}
    for k, v in kw.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


def t_cli(tmp: Path) -> None:
    dry, rev = wet_voice()
    pad = f32(np.column_stack([sm.tone(len(dry), SR, 130.8, 0.03)] * 2))
    x = f32(dry + rev)
    d = tmp / "tune"
    for s in ("01_analysis", "04_takes", "05_stems", "inbox"):
        (d / s).mkdir(parents=True)
    for k, y in (("lead_vocals", x), ("synth", pad)):
        common.write_wav(d / "05_stems" / f"{k}.wav", y, SR, "FLOAT")
    common.write_wav(d / "04_takes" / "take.wav", x + pad, SR, "FLOAT")
    common.write_json(d / "project.json", {"name": "tune", "slug": "tune", "genre_template": "pop-mandopop", "bpm": 120, "selected_take": "take.wav", "sections": []})
    f = d / "05_stems" / "lead_vocals.wav"
    sha = common.sha256_file(f)
    FakeRunner.answer = staticmethod(low_of(dry, 44100))
    lic = {k: st.POST_MODELS["split"][k] for k in st.LICENSE_KEYS}
    with swap(vm, Runner=FakeRunner), swap(st, post_model_ready=lambda k: (True, ""), post_model_license=lambda k: dict(lic)):
        code, text = quiet(vm.main, ["split", str(d), "--save-diff"])
        out = d / "06_mix" / "vocal-models" / "split"
        rep = json.loads((out / "vocal-models.json").read_text(encoding="utf-8")) if code == 0 else {}
        L, B = (common.read_audio(out / f"{k}.wav") for k in ("lead_vocals", "backing_vocals")) if code == 0 else ((x, 0), (x, 0))
        import soundfile as sf

        check("split 项目：写到 06_mix/vocal-models/split，32 位浮点，采样率不变，相加等于原轨", code == 0 and L[1] == B[1] == SR and sf.info(str(out / "lead_vocals.wav")).subtype == "FLOAT" and rdb(L[0].astype(np.float64) + B[0] - x, x) < -120, text[-300:])
        check("原文件逐字节不变", common.sha256_file(f) == sha)
        m = rep.get("model", {})
        check("报告写了模型、提交号、许可、干湿比、退没退回", m.get("commit") == st.POST_MODELS["split"]["commit"] and m.get("weights_license") == "GPL-3.0" and rep.get("mix") == 1.0 and rep.get("status") == "run"
              and all(w in (out / "vocal-models.md").read_text(encoding="utf-8") for w in ("GPL-3.0", m.get("commit", "?")[:12], "干湿比：100%", "结果：做了")), m)
        got = stem_origin.separated(d)
        mine = [got.get(common.sha256_file(out / f"{k}.wav")) for k in ("lead_vocals", "backing_vocals")] if code == 0 else [None]
        check("来源记录认得这两条，写了经过哪个模型；输入来源不明，就是不确定，不会写成能用", all(o and o["models"] == [st.POST_MODELS["split"]["model"]] and o["release_ok"] == "unknown" for o in mine) and any("不确定" in n for n in rep.get("notes", [])), (mine, rep.get("notes")))
        common.write_json(d / "01_analysis" / "source-spec.json", {"files": [{"sha256": sha, "stem_origin": {"from": stem_origin.SUNO}}]})
        with swap(vm, wet_line=lambda: -9.0):
            code, text = quiet(vm.main, ["dereverb", str(d), "--json"])
        rep, out = json.JSONDecoder().raw_decode(text[text.index("{"):])[0], d / "06_mix" / "vocal-models" / "dereverb"
        check("Suno 官方下载的轨、能用的模型：能进成品；--json 打印的就是报告", code == 0 and rep["outputs"]["lead_vocals"]["release_ok"] == "yes" and rep["op"] == "dereverb" and not rep["notes"], (rep.get("outputs"), rep.get("notes")))
        song = me.load_song(str(d))
        lay = me.attach_layers(song, str(out), {})
        y, _ = common.read_audio(out / "lead_vocals.wav")
        check("sp.py mix、post 的 --layers 指到这个目录，就用处理过的人声", lay["use"] and [i["use"] for i in lay["items"]] == [True] and np.array_equal(song["stems"]["lead_vocals"], y.astype(np.float32)), lay)
        FakeRunner.answer = staticmethod(lambda low: low)
        code, text = quiet(vm.main, ["restore", str(out / "lead_vocals.wav"), "--out", str(tmp / "both")])
        try:
            use = [i["use"] for i in me.attach_layers(me.load_song(str(d)), str(tmp / "both"), {})["items"]]
        except me.MixError as e:
            use = str(e)
        check("去完混响接着修复：清单对的还是原来那条分轨，混音照样认", code == 0 and use == [True], (use, text[-300:]))
        man = yaml.safe_load((out / "upgrade-layers.yaml").read_text(encoding="utf-8"))
        FakeRunner.answer = staticmethod(lambda low: 0.1 * low)      # 去混响去得只剩十分之一：退回
        shutil.copytree(out, tmp / "again")
        code, text = quiet(vm.main, ["dereverb", str(d), "--force", "--save-diff", "--out", str(tmp / "again")])
        left = sorted(p.name for p in (tmp / "again").iterdir() if p.is_file())
        check("同一个目录再跑一次、这次退回：上一次的声音和清单不留下，混音不会拿到旧的", code == 0 and "退回" in text and left == ["lead_vocals_diff.wav", "vocal-models.json", "vocal-models.md"], (left, text[-200:]))
        FakeRunner.answer = staticmethod(low_of(dry, 44100))
        other = tmp / "别人的"
        other.mkdir()
        (other / "lead_vocals.wav").write_bytes(b"mine")
        codes = [quiet(vm.main, ["split", str(f), "--out", str(o)])[0] for o in (f.parent, other)]
        check("--out 指到人声自己的文件夹、或者放着别的 lead_vocals.wav 的地方：退出码 2，一个字节都不动", codes == [2, 2] and common.sha256_file(f) == sha and (other / "lead_vocals.wav").read_bytes() == b"mine" and not (f.parent / "backing_vocals.wav").exists(), codes)
        common.write_wav(f, x * 0.9, SR, "FLOAT")
        check("人声换过以后，旧的清单对不上，混音会拦下", me_refuses(d, out) and man["base_sha256"] == {"lead_vocals": sha})
        common.write_wav(f, dry, SR, "FLOAT")
        FakeRunner.answer = staticmethod(lambda low: 1 / 0)
        code, text = quiet(vm.main, ["dereverb", str(d), "--out", str(tmp / "o1")])
        check("没超线：退出码 0，不启动模型，不写音频，报告写没有做", code == 0 and not list((tmp / "o1").glob("*.wav")) and "没有做" in text and not (tmp / "o1" / "upgrade-layers.yaml").exists(), text[-200:])
        for a, why in ((["split"], "没给文件"), (["split", str(tmp / "nope")], "找不到"), (["dereverb", str(f), "--mix", "0"], "--mix 0"), (["restore", str(f), "--mix", "1.5"], "--mix 1.5"), (["split", str(f), "--mix", "0.5"], "拆分不收 --mix"),
                       (["split", str(f), "--overlap", "1"], "--overlap 1"), (["split", str(d), "--track", "backing_vocals"], "没有这条分轨")):
            check(f"参数有误（{why}）：退出码 2", quiet(vm.main, a)[0] == 2)

        def broken(low):
            raise RuntimeError("命令失败（退出码 1）")

        FakeRunner.answer = staticmethod(broken)
        code, text = quiet(vm.main, ["split", str(f), "--out", str(tmp / "o2")])
        check("模型跑失败：退出码 1，写明原因，不留半截音频", code == 1 and "没做成" in text and not list((tmp / "o2").glob("*.wav")), text[-200:])


def me_refuses(d: Path, out: Path) -> bool:
    try:
        me.attach_layers(me.load_song(str(d)), str(out), {})
    except me.MixError as e:
        return "不是同一个文件" in str(e)
    return False


# ====================================================================== 复核以后补的：明显算坏的不放行，一个目录放两条，失败不留半截
def tried(fn, *a, **k):
    """崩了也当一个结果还回去，后面的检查接着跑。"""
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001
        return f"崩了：{type(e).__name__}: {e}"


def t_sane(tmp: Path) -> None:
    v = voice(5)
    x = f32(np.column_stack([v, v]))
    r = vm.split(x, SR, lambda low: low * 10, LIM["split"])
    check("拆出来的两条是互相抵消的（主唱 10 倍、和声 −9 倍）：退回，不写音频，说明原因", r["status"] == "bypassed" and not r["audio"] and "抵消" in r["reason"], (r["status"], r["reason"]))
    r = vm.split(x, SR, lambda low: sm.rng(4).standard_normal(low.shape) * 2 * np.sqrt(np.mean(np.square(low))), LIM["split"])
    check("模型给的是噪声：退回", r["status"] == "bypassed" and not r["audio"], (r["status"], r["numbers"]))
    dry, rev = wet_voice()
    w = f32(dry + rev)
    r = vm.dereverb(w, SR, lambda low: low * 1.5, LIM["dereverb"], force=True)
    check("去混响反而响了 3.5 dB：退回，继续用原轨", r["status"] == "bypassed" and not r["audio"] and "反而响了" in r["reason"], (r["status"], r["reason"]))
    r = vm.dereverb(w, SR, lambda low: low, LIM["dereverb"], force=True)
    check("模型原样还回来：报告说清楚，换不换都听不出来", r["status"] == "run" and any("听不出来" in n for n in r["notes"]), r["notes"])
    r = vm.dereverb(w, SR, low_of(dry, 44100), LIM["dereverb"], force=True)
    check("真的去掉了混响的，不受影响", r["status"] == "run" and not r["notes"], (r["status"], r["notes"]))
    import scipy.signal as sg

    old = sys.modules.get("soxr")
    sys.modules["soxr"] = None      # 等于被系统拦下：import 时报错
    try:
        y = tried(lambda: vm.to_rate(vm.to_rate(x, SR, 44100), 44100, SR, len(x)))
    finally:
        sys.modules.pop("soxr")
        if old is not None:
            sys.modules["soxr"] = old
    at = None if isinstance(y, str) else int(np.argmax(sg.correlate(y[:SR, 0], x[:SR, 0], method="fft"))) - (SR - 1)
    check("soxr 被系统拦下时有退路，来回一趟不错位", at == 0 and rdb(y - x, x) < -40, y if isinstance(y, str) else (at, rdb(y - x, x)))


def t_both(tmp: Path) -> None:
    dry, rev = wet_voice()
    lead, back = f32(dry + rev), f32(0.5 * (np.roll(dry, SR // 3, axis=0) + rev))
    pad = f32(np.column_stack([sm.tone(len(dry), SR, 130.8, 0.03)] * 2))
    d = tmp / "both"
    for s in ("01_analysis", "04_takes", "05_stems", "inbox"):
        (d / s).mkdir(parents=True)
    for k, y in (("lead_vocals", lead), ("backing_vocals", back), ("synth", pad)):
        common.write_wav(d / "05_stems" / f"{k}.wav", y, SR, "FLOAT")
    common.write_wav(d / "04_takes" / "take.wav", lead + back + pad, SR, "FLOAT")
    common.write_json(d / "project.json", {"name": "both", "slug": "both", "genre_template": "pop-mandopop", "bpm": 120, "selected_take": "take.wav", "sections": []})
    out = d / "06_mix" / "vocal-models" / "dereverb"
    have = lambda: {p.name: p.read_bytes() for p in out.iterdir() if p.is_file()} if out.is_dir() else {}  # noqa: E731
    lic = {k: st.POST_MODELS["dereverb"][k] for k in st.LICENSE_KEYS}
    run = lambda *a: tried(quiet, vm.main, ["dereverb", str(d), "--force", *a])  # noqa: E731
    with swap(vm, Runner=FakeRunner), swap(st, post_model_ready=lambda k: (True, ""), post_model_license=lambda k: dict(lic)):
        FakeRunner.answer = staticmethod(lambda low: low * 0.7)
        run()
        one = have()
        run("--track", "backing_vocals")
        two = have()
        man = yaml.safe_load(two.get("upgrade-layers.yaml", b"{}")) or {}
        sep = json.loads(two.get("separation.json", b"{}"))
        check("先做主唱再做和声：主唱那条和它的报告一个字节都不动，和声另有报告", one.get("lead_vocals.wav") == two.get("lead_vocals.wav") is not None and one["vocal-models.json"] == two.get("vocal-models.json") and "backing_vocals.wav" in two
              and "vocal-models-backing_vocals.md" in two, sorted(two))
        check("清单和来源记录里两条都有，各自对着自己的原分轨", {r["role"] for r in man.get("replacements", [])} == {"lead_vocals", "backing_vocals"} == set(sep.get("tracks", {})) == set(man.get("base_sha256", {}))
              and all(man["base_sha256"][k] == common.sha256_file(d / "05_stems" / f"{k}.wav") for k in man["base_sha256"]), man)
        song = me.load_song(str(d))
        lay = tried(me.attach_layers, song, str(out), {})
        check("混音 --layers 指到这个目录，两条一起用上", isinstance(lay, dict) and sorted(i["role"] for i in lay["items"] if i["use"]) == ["backing_vocals", "lead_vocals"], lay)
        FakeRunner.answer = staticmethod(lambda low: low * 0.05)
        run()       # 主唱这次退回
        three = have()
        man = yaml.safe_load(three.get("upgrade-layers.yaml", b"{}")) or {}
        check("主唱重做、这次退回：主唱的旧声音撤掉，和声照旧能用", "lead_vocals.wav" not in three and three.get("backing_vocals.wav") == two.get("backing_vocals.wav") and [r["role"] for r in man.get("replacements", [])] == ["backing_vocals"], (sorted(three), man))
        FakeRunner.answer = staticmethod(lambda low: low * 0.7)
        run()
        before, real, n = have(), common.write_wav, []

        def full(path, *a, **k):        # 写到一半磁盘满
            Path(path).write_bytes(b"half")
            n.append(path)
            raise OSError("磁盘满了")

        with swap(common, write_wav=full):
            r = run("--mix", "0.5")
        check("写到一半失败：退出码 1，上一次的结果逐字节还在，不留半截文件", isinstance(r, tuple) and r[0] == 1 and n and have() == before and not [p for p in out.iterdir() if p.name.startswith(".")], (r, [k for k in before if have().get(k) != before[k]]))
        assert common.write_wav is real
        tried(quiet, vm.main, ["split", str(d), "--out", str(out)])
        left = have()
        check("同一个目录换一样来做：上一样的清单、和声报告都撤掉", "upgrade-layers.yaml" not in left and "vocal-models-backing_vocals.json" not in left and set(json.loads(left["separation.json"])["tracks"]) == {"lead_vocals", "backing_vocals"}, sorted(left))
        f = d / "05_stems" / "lead_vocals.wav"
        bad, mine, y = tmp / "bad.wav", tmp / "mine", tmp / "odd"
        bad.write_bytes(b"not a sound " * 40)
        mine.mkdir()
        (mine / "vocal-models.md").write_text("我的笔记", encoding="utf-8")
        y.mkdir()
        shutil.copy2(f, y / "v.wav")
        (y / "upgrade-layers.yaml").write_text("a: [1, 2\nb: }", encoding="utf-8")
        check("不是声音的文件：退出码 2，说读不了", (lambda r: isinstance(r, tuple) and r[0] == 2 and "读不了" in r[1])(tried(quiet, vm.main, ["split", str(bad)])))
        r = tried(quiet, vm.main, ["dereverb", str(f), "--force", "--out", str(mine)])
        check("--out 里有用户自己写的同名报告：退出码 2，不动它", isinstance(r, tuple) and r[0] == 2 and (mine / "vocal-models.md").read_text(encoding="utf-8") == "我的笔记", r)
        r = tried(quiet, vm.main, ["dereverb", str(y / "v.wav"), "--force", "--out", str(y / "o")])
        check("人声旁边的清单是坏的：照样做完", isinstance(r, tuple) and r[0] == 0 and (y / "o" / "vocal-models.json").is_file(), r)
        check("--overlap 17：退出码 2", tried(quiet, vm.main, ["split", str(f), "--overlap", "17"])[0] == 2)
    odd = {**lic, "release_ok": "unknown", "license_note": "本机的 x 不是登记许可时那份，许可要重新查"}
    with swap(vm, Runner=FakeRunner), swap(st, post_model_ready=lambda k: (True, ""), post_model_license=lambda k: dict(odd)):
        tried(quiet, vm.main, ["dereverb", str(f), "--force", "--out", str(tmp / "o9")])
        rep = json.loads((tmp / "o9" / "vocal-models.json").read_text(encoding="utf-8"))
        check("权重不是登记的那份：报告不写登记的提交号", rep["model"]["commit"] is None and "不知道是哪个提交" in (tmp / "o9" / "vocal-models.md").read_text(encoding="utf-8"), rep["model"]["commit"])


# ====================================================================== 修音前的提示
def t_hint(tmp: Path) -> None:
    import vocal_chain as vc

    one = np.column_stack([voice()] * 2)
    two = f32(one + 0.4 * np.column_stack([voice(8, 1.335)] * 2))     # 高四度，低 8 dB
    s = [vm.layered_share(x, SR, LIM["hint"])[0] for x in (one, two)]
    check("一个人唱的格子一个都不中，叠着高四度和声的大半都中", s[0] < 0.1 and s[1] > 0.6, s)
    go = lambda x, **k: vc.process({"x": x, "sr": SR, "track": "lead_vocals", "stems": {}, "mix": None, "sections": [], "bpm": 120, "notes": []}, k.pop("role", "lead_vocals"), family="pop", dry_run=True, **k)["report"]["notes"]  # noqa: E731
    has = lambda n: any("vocal-models split" in t for t in n)  # noqa: E731
    key = {"tune": "natural", "key": ("C", "major")}
    check("sp.py vocal 点了修音：叠着和声的轨提示先拆，一个人唱的不提示", has(go(two, **key)) and not has(go(one, **key)), (go(two, **key), go(one, **key)))
    asked = []      # 量了几次
    with swap(vm, layered_share=lambda *a: asked.append(1) or (1.0, [])):
        n = [go(two), go(two, role="backing_vocals", **key)]
    check("没点修音、或者本来就是和声轨：不量也不提示", not asked and not any(map(has, n)), (asked, n))
    f = tmp / "拆过" / "lead_vocals.wav"
    f.parent.mkdir()
    base = {"x": two, "sr": SR, "stems": None, "path": f}
    before = vm.harmony_hint(base)
    (f.parent / "backing_vocals.wav").write_bytes(b"")
    check("和声已经是单独一条（项目里有，或者就在旁边）：不再提示去拆", len(before) == 1 and not vm.harmony_hint(base) and not vm.harmony_hint({**base, "path": None, "stems": {"backing_vocals": one}}), before)
    d = tmp / "mix"
    (d / "05_stems").mkdir(parents=True)
    (d / "04_takes").mkdir()
    pad = f32(np.column_stack([sm.tone(len(two), SR, 130.8, 0.03)] * 2))
    for k, y in (("lead_vocals", two), ("synth", pad)):
        common.write_wav(d / "05_stems" / f"{k}.wav", y, SR, "FLOAT")
    common.write_wav(d / "04_takes" / "take.wav", two + pad, SR, "FLOAT")
    common.write_json(d / "project.json", {"name": "mix", "slug": "mix", "genre_template": "pop-mandopop", "bpm": 120, "selected_take": "take.wav", "key": "C major", "sections": []})
    plan = lambda *w: me.build(me.load_song(str(d)), plan_only=True, out=tmp / "plan", want=w)["_rep"]["notes"]  # noqa: E731
    n = [plan("VOC.tune.light")]
    with swap(vm, layered_share=lambda *a: asked.append(1) or (1.0, [])):
        n.append(plan())
    check("sp.py mix 点名修音：一样提示先拆；没点名就不量也不提示", has(n[0]) and not has(n[1]) and not asked, (asked, n))
    with swap(st, post_model_ready=lambda k: (False, "没装")):
        n = go(two, **key)
        check("拆分模型没装：照样提示，写明现在用不了", any("现在用不了" in t for t in n), n)


# ====================================================================== 登记、没装的时候
def t_registry(tmp: Path) -> None:
    for k in vm.OPS:
        s = st.POST_MODELS[k]
        check(f"登记 {k}：模型页、提交号、许可、校验值、块长都写了", set(st.LICENSE_KEYS) <= set(s) and len(s["commit"]) == 40 and s["license_urls"] and set(s["sha256"]) == {s[x] for x in ("model", "config", "code") if s.get(x)} and s["overlap"] >= 2 and s["chunk"] > 10 * s["rate"], s)
    v = tmp / "v.wav"
    common.write_wav(v, np.column_stack([voice()] * 2), SR, "FLOAT")
    empty = tmp / "models"
    with swap(st, post_model_dir=lambda k: empty / k):
        code, text = quiet(vm.main, ["split", str(v)])
        check("模型没装：退出码 3，说缺什么、不自动下载，不写任何东西", code == 3 and "不自动下载" in text and st.POST_MODELS["split"]["model"] in text and not (tmp / "vocal-models-v").exists(), text)
        code, text = quiet(vm.main, ["status"])
        check("status：三个模型一行一个，没装写没装", code == 0 and text.count("没装") >= 3 and all(st.POST_MODELS[k]["name"] in text for k in vm.OPS), text)
        rows = {r["name"]: r for r in st.tool_status()}
        check("总的状态表（sp.py env）里也有这三个模型", all(f"人声模型 {k}" in rows and not rows[f"人声模型 {k}"]["ok"] for k in vm.OPS), sorted(rows))
        (empty / "restore").mkdir(parents=True)
        for n in ("smule-renaissance-small.pt", "model.py"):
            (empty / "restore" / n).write_text("raise SystemExit", encoding="utf-8")
        ok, why = st.post_model_ready("restore")
        check("模型作者的程序和登记时读过的不一样：不运行它", not ok and "不运行" in why, why)
        s = st.post_model_license("restore")
        check("权重和读许可时的不一样：能不能进成品改成不知道", s["release_ok"] == "unknown", s)


# ====================================================================== 读权重、读配置：藏着可执行内容的文件必须读不进来，更不能执行
def t_load(tmp: Path) -> None:
    ok, why = st.post_model_ready("dereverb")
    if not ok:
        print(f"  读权重：跳过，{why}")
        return
    ran = tmp / "执行了"

    class Boom:
        def __reduce__(self):
            return os.mkdir, (str(ran),)

    (tmp / "bad.ckpt").write_bytes(pickle.dumps({"state_dict": Boom()}, protocol=2))
    (tmp / "bad.yaml").write_text("model: !!python/object/apply:os.mkdir ['" + ran.as_posix() + "']\n", encoding="utf-8")
    x = noise(44100, 44100, 2).astype(np.float32)
    for k, f, word in (("weights", "bad.ckpt", "Weights only load failed"), ("config", "bad.yaml", "ConstructorError")):
        class R(vm.Runner):
            def job(self, folder):
                return {**super().job(folder), k: str(tmp / f)}  # noqa: B023

        try:
            R("dereverb", device="cpu", log=tmp / "l.log")(x)
            got = "读进去了"
        except RuntimeError as e:
            got = str(e)
        text = got + ((tmp / "l.log").read_text(encoding="utf-8", errors="replace") if (tmp / "l.log").is_file() else "")
        check(f"{'权重' if k == 'weights' else '配置'}里藏着可执行内容：拒绝读，没有执行", word in text and not ran.exists(), text[-400:])
        if ran.exists():
            ran.rmdir()


# ====================================================================== 真模型
def t_real(tmp: Path) -> None:
    ready = {k: st.post_model_ready(k) for k in vm.OPS}
    if not all(ok for ok, _ in ready.values()):
        print("  真模型：跳过，" + "；".join(f"{k} {why}" for k, (ok, why) in ready.items() if not ok))
        return
    dry, rev = wet_voice()
    v = tmp / "v.wav"
    common.write_wav(v, dry + rev, SR, "FLOAT")
    for op, extra in (("split", []), ("dereverb", ["--force"]), ("restore", [])):
        code, text = quiet(vm.main, [op, str(v), "--out", str(tmp / op), *extra])
        if "显存" in text and code == 1:
            print(f"  真模型 {op}：跳过，{text.strip().splitlines()[-1]}")
            continue
        rep = common.read_json(tmp / op / "vocal-models.json", {}) or {}
        q = rep.get("numbers") or {}
        y = next((common.read_audio(tmp / op / r["file"])[0] for r in (rep.get("outputs") or {}).values()), None)
        if op == "split":
            ok = q.get("residual_db", 0) < -120 and y is not None and y.shape == dry.shape
        elif op == "dereverb":
            ok = rep.get("status") == "run" and q["gap_change_db"] < -3 and y.shape == dry.shape
        else:
            ok = rep.get("status") in ("run", "halved", "bypassed") and abs(q["lag_samples"]) < 0.5
        check(f"真模型 {op}：跑得通，长度声道不变，显存不超过 {vm.VRAM_GB:g} GB", code == 0 and ok and rep["speed"].get("vram_gb", 0) <= vm.VRAM_GB, (code, rep.get("status"), q, text[-300:]))


SUITES = {"carry": t_carry, "worker": t_worker, "split": t_split, "dereverb": t_dereverb, "same": t_same, "restore": t_restore, "cli": t_cli, "sane": t_sane, "both": t_both, "hint": t_hint, "registry": t_registry, "load": t_load, "real": t_real}


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_vocal_models", description="人声模型的自测")
    ap.add_argument("--only", help="只跑哪几组：" + ",".join(SUITES))
    ap.add_argument("--no-real", action="store_true", help="不跑真模型")
    a = ap.parse_args(argv)
    names = [w for w in (a.only or ",".join(SUITES)).split(",") if w and not (a.no_real and w in ("load", "real"))]
    if any(n not in SUITES for n in names):
        print(f"没有这一组: {a.only}", file=sys.stderr)
        return 2
    RES.clear()
    for n in names:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="suno-vm-") as d:
            try:
                SUITES[n](Path(d))
            except Exception as e:  # noqa: BLE001  一组崩了接着跑下一组
                check(f"{n} 这一组跑完", False, f"{type(e).__name__}: {e} | " + " | ".join(ln.strip() for ln in traceback.format_exc().splitlines()[-7:-1]))
        print(f"  {n}: {time.perf_counter() - t0:.1f} 秒")
    ok = sum(r[1] for r in RES)
    for name, _, d in [r for r in RES if not r[1]]:
        print(f"没过：{name}  {d}")
    print(f"人声模型自测: {ok}/{len(RES)} 通过")
    return 0 if ok == len(RES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
