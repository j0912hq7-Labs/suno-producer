"""新引擎的自测：四轨 SubRoformer、只搬差值、和弦第二来源 lv-chordia。由 selftest_studio.py 调（sp.py selftest-studio）。

大部分用假的外部命令，不需要模型。模型和环境都在时，另外各真跑一小段；不在就打印 [SKIP]，不算失败。
dettato 的自测在 selftest_notes.py。
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

SONG_S = 6.0


def _song(sr: int, secs: float = SONG_S) -> np.ndarray:
    """中频几个音（当人声）、低频一个音、噪声鼓点，再加一点 22.05 kHz 以上的声音（48 kHz 时才有）。"""
    t = np.arange(int(secs * sr)) / sr
    rng = np.random.default_rng(3)
    x = 0.12 * sum(np.sin(2 * np.pi * f * t) for f in (440.0, 660.0)) + 0.2 * np.sin(2 * np.pi * 55.0 * t)
    x += 0.15 * rng.standard_normal(t.size) * np.exp(-(t % 0.5) / 0.03)
    if sr > 46000:
        x += 0.02 * np.sin(2 * np.pi * 23000.0 * t)
    return np.stack([x, 0.8 * x], 1)


def _above(x: np.ndarray, sr: int, hz: float) -> float:
    """hz 以上的有效值，分贝。去掉头尾各 0.2 秒：文件边上的截断不算。"""
    y = x[int(0.2 * sr):-int(0.2 * sr), 0]
    p = np.abs(np.fft.rfft(y * np.hanning(y.size))) ** 2
    return float(10 * np.log10(p[np.fft.rfftfreq(y.size, 1 / sr) > hz].sum() / (p.sum() + 1e-30) + 1e-30))


class _Fake:
    """代替 run_external：认得 audio-separator 和 SubRoformer 小工人两种命令，按频率把输入切成几份写出去，记下收到什么。"""

    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, cmd, log_path=None, timeout=None, cwd=None, env=None):
        import subprocess

        from sac_compat import resample

        cmd = [str(c) for c in cmd]
        sub = any(c.endswith("subroformer_worker.py") for c in cmd)
        if sub:
            job = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
            src, out, parts, rate = job["audio"], Path(job["out_dir"]), ["vocals", "drums", "bass", "other"], 48000
        else:
            src, out, rate = cmd[1], Path(cwd), int(cmd[cmd.index("--sample_rate") + 1])
            parts = sorted(set(json.loads(cmd[cmd.index("--custom_output_names") + 1]).values()))
        x, sr = sf.read(src, always_2d=True)
        self.calls.append({"sub": sub, "input_rate": sr, "rate": rate, "peak": float(np.abs(x).max()), "parts": parts, "job": job if sub else None})
        y = resample(x, sr, rate) if sr != rate else x
        # 人声拿 300 Hz 以上，低音拿 300 Hz 以下，别的平分剩下的；各轨都少给一点，好让“相加不等于原曲”看得出来
        F, f = np.fft.rfft(y, axis=0), np.fft.rfftfreq(y.shape[0], 1 / rate)
        hi = np.fft.irfft(F * ((f > 300) & (f < 1000))[:, None], y.shape[0], axis=0)
        lo = np.fft.irfft(F * (f <= 300)[:, None], y.shape[0], axis=0)
        rest = [p for p in parts if p not in ("vocals", "residual_vocals", "bass", "instrumental")]
        for p in parts:
            s = hi if p == "vocals" else y - hi if p == "instrumental" else lo if p == "bass" else 0.001 * hi if p == "residual_vocals" else 0.97 * (y - hi - lo) / max(1, len(rest))
            sf.write(out / f"{p}.wav", s, rate, subtype="FLOAT")
        text = '{"device": "fake", "infer_s": 0.1}' if sub else "Separator version 0.49.2"
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        Path(log_path).write_text(f"--- stdout ---\n{text}\n--- stderr ---\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, text, "")


def test_sub_worker(tmp: Path, expect, call, skip) -> None:
    """拼接（不要 torch）和小工人认 job。"""
    import separate as sp
    import subroformer_worker as w

    size, n = 4800, 48000
    cover = np.zeros(n, int)
    for s in w.chunk_starts(n, size, size // 4):
        cover[max(0, s):s + size] += 1
    expect("SubRoformer 拼接: 每个样本正好被 4 块盖到，头和尾也一样", set(cover) == {4}, f"{cover.min()}–{cover.max()}")
    x = np.random.default_rng(1).standard_normal((2, n)).astype(np.float32) * 0.1
    same = w.overlap_add(lambda b: b[:, None], x, size, 4, 3)
    expect("SubRoformer 拼接: 模型原样吐回来时，拼出来和输入一样", same.shape == (1, 2, n) and np.abs(same[0] - x).max() < 1e-6, f"{np.abs(same[0] - x).max():.1e}")
    try:
        w.overlap_add(lambda b: b[:, None] * np.nan, x, size, 4, 3)
        said = "没报错"
    except RuntimeError as e:
        said = str(e)
    expect("SubRoformer 拼接: 输出里有非数值就停", "非数值" in said, said)

    # 每块的增益和直流都有一点偏差（真模型就是这样）：Hann 接得平，上游的 Hamming 会留台阶
    from selftest_studio import _music
    big, secs = 96000, 24
    y = _music(48000 * secs, 48000).T.astype(np.float32)
    got = {}
    for kind in ("hann", "hamming"):
        rng = np.random.default_rng(5)
        z = w.overlap_add(lambda b: (b * (1 + rng.uniform(-0.05, 0.05, (len(b), 1, 1))) + rng.uniform(-0.02, 0.02, (len(b), 1, 1)))[:, None], y, big, 4, 1, kind)[0]
        got[kind] = sp.seam_check(z.T.astype(np.float64), 48000, list(range(big // 4, y.shape[1], big // 4)), y.T)
    expect("SubRoformer 拼接: Hann 窗不留台阶，上游的 Hamming 窗会留", got["hann"]["steps"] == 0 and got["hann"]["seam"] is False and got["hamming"]["seam"] is True, str({k: (v["steps"], v["seams"]) for k, v in got.items()}))

    job = tmp / "sub-job.json"
    job.write_text(json.dumps({"audio": "a.wav", "out_dir": str(tmp), "repo": str(tmp / "没有"), "config": str(tmp / "没有"), "checkpoint": str(tmp / "没有")}), encoding="utf-8")
    broken = tmp / "sub-broken.json"
    broken.write_text("{}", encoding="utf-8")
    expect("SubRoformer 小工人: 缺文件返回 3，job 不对返回 2，都不联网", (call("subroformer_worker", [job])[0], call("subroformer_worker", [broken])[0]) == (3, 2) and os.environ.get("HF_HUB_OFFLINE") == "1")


def test_sep_engines(tmp: Path, expect, call, skip) -> None:
    """separate 的选引擎、换采样率、严格相加。分离用假的外部命令。"""
    import separate as sp
    import sep_engines as se
    import studio_tools as st

    keep, fake, have = (sp.sep_base_cmd, sp.installed_version, st.sep_model_ready, st.run_external, se.slow_here, st.sep_models_dir), _Fake(), {"sub": True}
    # 模型装没装都照样测：权重换成一个小文件，登记的 sha256 也换成它的
    spec, weights = st.SEP_MODELS[se.SUB], tmp / "fake-weights"
    name, sums = spec["files"][0], spec["sha256"]
    (weights / name).parent.mkdir(parents=True, exist_ok=True)
    (weights / name).write_bytes(b"fake")
    st.sep_models_dir, spec["sha256"] = (lambda k: weights), {name: st.sha256_file(weights / name)}
    se.slow_here = lambda: None  # 自测不看这台电脑有没有显卡
    sp.sep_base_cmd, sp.installed_version = lambda: ["fake"], lambda: "0.49.2"
    st.sep_model_ready = lambda k: (k != se.SUB or have["sub"], "假装没装")
    st.run_external = fake
    src = {sr: tmp / f"song{sr}.wav" for sr in (44100, 48000)}
    for sr, p in src.items():
        sf.write(p, _song(sr), sr, subtype="PCM_24")
    n_run = [0]

    def go(p: Path, *args) -> tuple[int, dict, dict, str]:
        n_run[0] += 1
        fake.calls.clear()
        out = tmp / f"eng{n_run[0]}"
        rc, log = call("separate", [p, "--out", out, *args])
        if rc:
            return rc, {}, {}, log
        rep = json.loads((out / "separation.json").read_text(encoding="utf-8"))
        return rc, rep, {o["track"]: sf.read(o["file"], always_2d=True) for o in json.loads((out / "manifest.json").read_text(encoding="utf-8"))["outputs"]}, log

    def gap(tr: dict, p: Path, names) -> float:
        """这几轨相加和原曲最大差多少（线性）。24 位写盘，每轨误差不超过半个最小刻度。"""
        x, _ = sf.read(p, always_2d=True)
        return float(np.abs(sum(tr[t][0] for t in names) - x).max())

    lsb = 2.0 ** -23
    four = ("vocals", "drums", "bass", "other")
    try:
        # 48 kHz 的歌，默认：模型在 44.1 kHz 上跑，输出还是 48 kHz，相加等于原曲
        rc, rep, tr, log = go(src[48000], "--mode", "vocals")
        r = rep.get("sample_rate", {})
        expect("separate: 48 kHz 的歌默认按 44.1 kHz 分，输出换回 48 kHz", rc == 0 and [c["rate"] for c in fake.calls] == [44100] and {v[1] for v in tr.values()} == {48000} and r.get("sep_rate") == "diff", f"rc={rc} {r}" if rc == 0 else log[-300:])
        expect("separate: 人声 + 伴奏逐样本等于原曲（误差在 24 位的两格以内）", gap(tr, src[48000], ("vocals", "instrumental")) <= 2 * lsb, f"{gap(tr, src[48000], ('vocals', 'instrumental')) / lsb:.1f} 格")
        hi = {t: _above(tr[t][0], 48000, 22300) for t in ("vocals", "instrumental")}
        expect("separate: 22.05 kHz 以上的声音留在伴奏里，人声里没有", hi["instrumental"] > -45 and hi["vocals"] < -90, str({k: round(v) for k, v in hi.items()}))
        expect("separate: 报告里说明换过采样率、差额在哪", any("换回 48000 Hz" in s and "伴奏" in s for s in rep["notes"]))
        rc, rep, tr, _ = go(src[48000], "--mode", "vocals", "--sep-rate", "source")
        a = [c["rate"] for c in fake.calls]
        rc2, rep2, tr2, _ = go(src[48000], "--mode", "vocals", "--sep-rate", "model")
        expect("separate: --sep-rate source、model 还能选，走法和以前一样", (rc, rc2) == (0, 0) and a == [48000] and [c["rate"] for c in fake.calls] == [44100] and {v[1] for v in tr.values()} == {48000} and {v[1] for v in tr2.values()} == {44100})
        rc, rep, tr, _ = go(src[44100], "--mode", "vocals")
        expect("separate: 44.1 kHz 的歌默认不换采样率，也不改模型给的伴奏", rc == 0 and rep["sample_rate"]["sep_rate"] == "model" and {v[1] for v in tr.values()} == {44100} and not any("换回" in x for x in rep["notes"]))
        rc, rep, tr, _ = go(src[48000], "--mode", "full")
        names = [t for t in tr if t not in ("instrumental", "residual_vocals")]
        expect("separate: full 也换回 48 kHz，六件加上残余人声等于原曲，报告里也这么写", rc == 0 and [c["rate"] for c in fake.calls] == [44100, 44100] and any("残余人声才等于原曲" in s for s in rep["notes"]) and gap(tr, src[48000], (*names, "residual_vocals")) <= 8 * lsb, f"{names} {gap(tr, src[48000], (*names, 'residual_vocals')) / lsb:.1f} 格")

        # 四轨
        rc, rep, tr, log = go(src[48000], "--mode", "4stem")
        c = fake.calls[0] if fake.calls else {}
        expect("separate: 4stem 默认用 SubRoformer，48 kHz 直接进，不压电平", rc == 0 and c.get("sub") and c["input_rate"] == 48000 and abs(c["peak"] - np.abs(_song(48000)).max()) < 1e-3 and (c["job"]["chunk"], c["job"]["overlap"]) == (192000, 4), f"rc={rc} {c}" if rc == 0 else log[-300:])
        expect("separate: SubRoformer 的轨能进成品，报告写了差多少、相加不严格", {t: v["release_ok"] for t, v in rep["tracks"].items()} == dict.fromkeys(four, "yes") and any("--strict-sum" in s for s in rep["notes"]) and gap(tr, src[48000], four) > 1e-3, f"{ {t: v['release_ok'] for t, v in rep['tracks'].items()} } 差 {gap(tr, src[48000], four):.4f}")
        (weights / name).write_bytes(b"other")
        expect("separate: SubRoformer 的权重换过，许可改成不知道", st.sep_license(se.SUB)["release_ok"] == "unknown")
        (weights / name).write_bytes(b"fake")
        rc, rep, tr, _ = go(src[48000], "--mode", "4stem", "--strict-sum")
        expect("separate: --strict-sum 时四轨相加等于原曲，说明差额在 other", rc == 0 and gap(tr, src[48000], four) <= 4 * lsb and any("other = 原曲" in s for s in rep["notes"]), f"{gap(tr, src[48000], four) / lsb:.1f} 格")
        rc, rep, tr, _ = go(src[44100], "--mode", "4stem")
        expect("separate: 44.1 kHz 的歌给 SubRoformer 一份 48 kHz 的副本，分完换回来，相加等于原曲", rc == 0 and fake.calls[0]["input_rate"] == 48000 and {v[1] for v in tr.values()} == {44100} and gap(tr, src[44100], four) <= 4 * lsb, f"{gap(tr, src[44100], four) / lsb:.1f} 格" if rc == 0 else "")
        rc, rep, _, log = go(src[44100], "--mode", "4stem", "--sep-rate", "source")
        expect("separate: SubRoformer 用不上 --sep-rate 时说一声，照默认的分；报告写了一块多长", rc == 0 and "不起作用" in log and fake.calls[0]["input_rate"] == 48000 and "一块 4 秒" in rep["engine"]["flags"][0], log[-200:])
        quiet = tmp / "quiet.wav"
        sf.write(quiet, 0.02 * _song(48000), 48000, subtype="FLOAT")
        rc, rep, tr, _ = go(quiet, "--mode", "4stem", "--strict-sum")
        x, _ = sf.read(quiet, always_2d=True)
        expect("separate: 很轻的歌放大了再喂给 SubRoformer，写出来还是原来的电平", rc == 0 and abs(fake.calls[0]["peak"] - 0.9) < 0.01 and np.abs(sum(tr[t][0] for t in four) - x).max() <= 4 * lsb, str(fake.calls[0]["peak"]) if rc == 0 else "")

        # 没装
        have["sub"] = False
        rc, rep, tr, log = go(src[48000], "--mode", "4stem")
        expect("separate: SubRoformer 没装齐时退回 Demucs，说清为什么、不能进成品", rc == 0 and not fake.calls[0]["sub"] and "假装没装" in log and any("改用 Demucs" in s and "发行" in s for s in rep["notes"]) and {v["release_ok"] for v in rep["tracks"].values()} == {"no"}, f"rc={rc} { {t: v.get('release_ok') for t, v in rep.get('tracks', {}).items()} } {log[-300:] if rc else ''}")
        rc, _, _, log = go(src[48000], "--mode", "4stem", "--engine", "subroformer")
        rc2, _, _, log2 = go(src[48000], "--mode", "full", "--engine", "subroformer")
        expect("separate: 点名要 SubRoformer 而没装，返回 3；配别的模式，返回 2；都不悄悄换", (rc, rc2) == (3, 2) and "假装没装" in log and "4stem" in log2 and not fake.calls, f"{rc} {rc2}")
        have["sub"] = True
        rc, rep, _, _ = go(src[48000], "--mode", "4stem", "--engine", "demucs")
        expect("separate: --engine demucs 一定用 Demucs", rc == 0 and not fake.calls[0]["sub"] and rep["engine"]["models"] == ["htdemucs_ft.yaml"], str(rep.get("engine", {}).get("models")))

        # 没有显卡：SubRoformer 在 CPU 上要一两个小时，默认退回 Demucs；点名要它就照跑，超时放宽
        se.slow_here = lambda: "假装没有显卡"
        rc, rep, _, log = go(src[48000], "--mode", "4stem")
        first = [c["sub"] for c in fake.calls]
        rc2, _, _, log2 = go(src[48000], "--mode", "4stem", "--engine", "subroformer")
        expect("separate: 没有显卡时 4stem 默认退回 Demucs，点名要 SubRoformer 就照跑，都说清楚", (rc, rc2) == (0, 0) and first == [False] and [c["sub"] for c in fake.calls] == [True] and "假装没有显卡" in log and "--engine subroformer" in log and "假装没有显卡" in log2, f"{rc} {rc2} {first}")
        expect("separate: 没有显卡时，超时比实测的 CPU 时间长", sp.default_timeout(se.SUB, 210) > 60 * 210, str(sp.default_timeout(se.SUB, 210)))
    finally:
        sp.sep_base_cmd, sp.installed_version, st.sep_model_ready, st.run_external, se.slow_here, st.sep_models_dir = keep
        spec["sha256"] = sums

    ok, why = st.sep_model_ready(se.SUB)
    if not ok or se.slow_here():
        skip("separate: 真的跑一次 SubRoformer", se.slow_here() if ok else why)
        return
    rc, log = call("separate", [src[48000], "--out", tmp / "real4", "--mode", "4stem"])
    rep = json.loads((tmp / "real4" / "separation.json").read_text(encoding="utf-8")) if rc == 0 else {}
    db = rep["residuals"]["delivered"]["residual_db"] if rc == 0 else None
    used = rep["engine"]["subroformer"] if rc == 0 else {}
    expect("separate: 真的跑一次 SubRoformer，四轨都在，一块 4 秒，相加和原曲差在 -15 dB 以下", rc == 0 and set(rep["tracks"]) == set(four) and (used["chunk"], used["overlap"]) == (192000, 4) and db < -15,
           f"rc={rc} 残差 {db} dB {used}" if rc == 0 else log[-400:])


@contextlib.contextmanager
def _fakes():
    """分离全用假的外部命令：模型都当作装好了，也有显卡。给出那个假的分离器，bad 是要它交回来的第一轨出什么毛病。"""
    import separate as sp
    import sep_engines as se
    import studio_tools as st

    keep, fake = (sp.sep_base_cmd, sp.installed_version, st.sep_model_ready, st.run_external, se.slow_here, st.sep_license, st.sep_models_dir), _Fake()

    def run(cmd, log_path=None, timeout=None, cwd=None, env=None):
        r = fake(cmd, log_path, timeout, cwd, env)
        d = Path(json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))["out_dir"]) if fake.calls[-1]["sub"] else Path(cwd)
        first = d / f"{'vocals' if 'vocals' in fake.calls[-1]['parts'] else 'residual_vocals'}.wav"
        y, sr = sf.read(first, always_2d=True)
        if fake.bad == "短一半":
            y = y[:len(y) // 2]
        elif fake.bad == "有坏值":
            y[100:200] = np.nan
        elif fake.bad:
            y = y[:0] if fake.bad == "空的" else y * 0
        sf.write(first, y, sr, subtype="FLOAT")
        return r

    fake.bad = None
    st.run_external, se.slow_here = run, lambda: None
    sp.sep_base_cmd, sp.installed_version = lambda: ["fake"], lambda: "0.49.2"
    st.sep_model_ready = lambda k: (True, "假装齐了")
    st.sep_models_dir = lambda k: Path("假的模型目录")  # 一个模型都没装的电脑上真的那个是 None
    st.sep_license = lambda k: {n: st.SEP_MODELS[k][n] for n in st.LICENSE_KEYS}
    try:
        yield fake
    finally:
        sp.sep_base_cmd, sp.installed_version, st.sep_model_ready, st.run_external, se.slow_here, st.sep_license, st.sep_models_dir = keep


def _try(call, *a) -> tuple[int | str, str]:
    """call，崩溃也收住：返回码换成报错的名字。"""
    try:
        return call(*a)
    except BaseException as e:  # noqa: BLE001
        return type(e).__name__, repr(e)


def _tree(d: Path) -> dict[str, str]:
    """目录里每个文件的 sha256。"""
    from common import sha256_file

    return {p.relative_to(d).as_posix(): sha256_file(p) for p in sorted(d.rglob("*")) if p.is_file()}


def _sound(out: Path) -> bool:
    """清单对得上：登记的每条分轨都在，内容和登记的一样。"""
    from common import sha256_file

    f = out / "manifest.json"
    m = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    rows = [*m.get("outputs", []), *m.get("earlier_outputs", [])]
    return bool(rows) and all(Path(o["file"]).is_file() and sha256_file(Path(o["file"])) == o["sha256"] for o in rows)


def test_sep_files(tmp: Path, expect, call, skip) -> None:
    """separate 不删、不盖别人的文件；新分轨要么整套换上，要么一条不换。"""
    import separate as sp

    d = tmp / "keep"
    d.mkdir()
    song, other = d / "歌.wav", d / "别的歌.wav"
    sf.write(song, _song(48000, 3.0), 48000, subtype="PCM_24")
    sf.write(other, 0.5 * _song(48000, 2.0), 48000, subtype="PCM_24")
    go = lambda src, out, *args: _try(call, "separate", [src, "--out", out, *args])  # noqa: E731
    with _fakes():
        # 拿上次分出来的伴奏再分，写到同一个目录
        o = d / "同目录"
        go(song, o, "--mode", "vocals")
        before = _tree(o)
        rc, log = go(o / "歌_instrumental.wav", o, "--mode", "4stem")
        now = _tree(o)
        kept = [n for n in ("歌_vocals.wav", "歌_instrumental.wav") if now.get(n) == before[n]]
        made = [f"歌_instrumental_{t}.wav" for t in ("vocals", "drums", "bass", "other")]
        expect("separate: 拿上次的伴奏再分、写到同一个目录，伴奏和人声都还在，新的四条也在", rc == 0 and len(kept) == 2 and all(n in now for n in made), f"rc={rc} 还在 {kept} {log[-160:] if rc else ''}")
        import stem_origin

        known = stem_origin.separated(o)
        expect("separate: 留下来的旧分轨，模型和许可还查得到", _sound(o) and all(known.get(now.get(n), {}).get("release_ok") == "yes" for n in ("歌_vocals.wav", *made)), str({n: known.get(now.get(n), {}).get("release_ok") for n in ("歌_vocals.wav", *made)}))
        rc, _ = go(song, o, "--mode", "6stem")
        now = _tree(o)
        expect("separate: 同一首歌换个模式再分，上次那一套换下来，别的文件分的不动", rc == 0 and "歌_instrumental.wav" not in now and "歌_guitar.wav" in now and all(n in now for n in made) and _sound(o), f"rc={rc} {[n for n in now if n.endswith('.wav')]}")

        # 用户自己的 logs、intermediate
        o = d / "有东西"
        mine = {"logs/我的.txt": b"a", "logs/demucs.log": b"b", "intermediate/我的.wav": b"c", "intermediate/new/x.wav": b"d"}
        for n, b in mine.items():
            (o / n).parent.mkdir(parents=True, exist_ok=True)
            (o / n).write_bytes(b)
        rcs = [go(song, o, "--mode", m)[0] for m in ("full", "vocals")]
        left = [n for n, b in mine.items() if (o / n).is_file() and (o / n).read_bytes() == b]
        logs = json.loads((o / "manifest.json").read_text(encoding="utf-8"))["logs"]
        expect("separate: 目录里别人的 logs、intermediate 一个字节都不动，自己的另起名字，再跑还用同一个", rcs == [0, 0] and len(left) == 4 and [Path(x).is_file() for x in logs] == [True] and sorted(p.name for p in o.iterdir() if p.is_dir()) == ["intermediate", "logs", "logs-separate"],
               f"rc={rcs} 还在 {left} {sorted(p.name for p in o.iterdir() if p.is_dir())}")

        # 拿自己留下的中间文件再分
        o = d / "中间"
        go(song, o, "--mode", "vocals", "--keep-intermediate")
        inner = next((o / "intermediate").rglob("vocals.wav"))
        h = inner.read_bytes()
        rc, log = go(inner, o, "--mode", "vocals")
        expect("separate: 拿留下来的中间文件再分，它不会先被清掉", rc == 0 and inner.is_file() and inner.read_bytes() == h, f"rc={rc} {log[-120:] if rc else ''}")

        # 重名
        o = d / "重名"
        o.mkdir()
        (o / "歌_vocals.wav").write_bytes(b"mine")
        rc, log = go(song, o, "--mode", "vocals")
        expect("separate: 有同名而不是自己分出来的文件，返回 2，什么都不写", rc == 2 and _tree(o) == {"歌_vocals.wav": _tree(o)["歌_vocals.wav"]} and (o / "歌_vocals.wav").read_bytes() == b"mine" and "歌_vocals.wav" in log, f"rc={rc} {sorted(_tree(o))}")
        o = d / "改过"
        go(song, o, "--mode", "vocals")
        with open(o / "歌_vocals.wav", "ab") as f:
            f.write(b"edited")
        before = _tree(o)
        rc, _ = go(song, o, "--mode", "vocals")
        expect("separate: 分出来以后自己改过的分轨不盖掉，返回 2", rc == 2 and _tree(o) == before, f"rc={rc}")
        rc, _ = go(other, o, "--mode", "vocals")
        expect("separate: 改过的那条不碍事时照样分别的歌", rc == 0 and _tree(o).get("歌_vocals.wav") == before["歌_vocals.wav"], f"rc={rc}")
        o, moved = d / "同一首", d / "搬走" / "歌.wav"
        moved.parent.mkdir()
        shutil.copy2(song, moved)
        rcs = [go(song, o, "--mode", "vocals")[0], go(moved, o, "--mode", "vocals")[0]]
        sf.write(moved, 0.9 * _song(48000, 3.0), 48000, subtype="PCM_24")
        rcs.append(go(moved, o, "--mode", "vocals")[0])
        expect("separate: 同一首歌搬了地方、或者在原处重新导出过，照样换掉上次那一套，不当成重名", rcs == [0, 0, 0] and _sound(o) and not json.loads((o / "manifest.json").read_text(encoding="utf-8")).get("earlier_outputs"), str(rcs))

        # 写到一半断了
        real = sp.write_wav
        for what, err in (("磁盘满了", OSError("No space left on device")), ("按了 Ctrl+C", KeyboardInterrupt())):
            o = d / what
            go(song, o, "--mode", "full")
            before, n = {k: v for k, v in _tree(o).items() if k.endswith((".wav", ".json"))}, [0]

            def full(path, *a, **k):
                n[0] += a[2:3] == ("PCM_24",)
                if n[0] == 2:
                    raise err
                return real(path, *a, **k)

            sp.write_wav = full
            try:
                rc, log = go(song, o, "--mode", "vocals")
            finally:
                sp.write_wav = real
            now = {k: v for k, v in _tree(o).items() if k.endswith((".wav", ".json")) and not k.startswith("intermediate/")}
            expect(f"separate: 写第二条时{what}，旧的一套一条不少，清单对得上，返回 1", rc == 1 and now == before and _sound(o), f"rc={rc} 少了 {sorted(set(before) - set(now))}")
            rc, _ = go(song, o, "--mode", "vocals")
            expect(f"separate: {what}以后再跑一次就好，旧的一套这时才换下来", rc == 0 and _sound(o) and [k for k in _tree(o) if k.endswith(".wav")] == ["歌_instrumental.wav", "歌_vocals.wav"] and not (o / "intermediate").exists(), f"rc={rc} {sorted(_tree(o))}")

        # 换到一半：每一步都断一次
        try:
            import sep_files
        except ImportError:
            expect("separate: 换新分轨时断在哪一步，旧的一套都还在", False, "没有 sep_files")
            return
        move, bad = sep_files._move, []
        steps = 9 + 3 + 1  # full 有 8 条分轨和 separation.json 要挪走；新的 2 条、separation.json、manifest.json。反过来也是 13 步
        for first, then in (("full", "vocals"), ("vocals", "full")):
            o = d / f"换-{first}"
            go(song, o, "--mode", first)
            before = _tree(o)
            for hard, stop in ((h, s) for h in (False, True) for s in range(1, steps + 1)):  # hard：当成断电，来不及挪回去，下次开跑时再挪
                n = [0]

                def cut(a, b):
                    n[0] += 1
                    if n[0] == stop:
                        raise PermissionError("正被占用")
                    move(a, b)

                back = sep_files.put_back
                sep_files._move = cut
                if hard:
                    sep_files.put_back = lambda *a: None
                try:
                    rc, log = go(song, o, "--mode", then)
                finally:
                    sep_files._move, sep_files.put_back = move, back
                said = rc == 1 and "正被占用" in log
                if hard:
                    rc, log = go(d / "没有这个文件.wav", o)
                    said = said and rc == 2 and "放回原处" in log
                left = {k: v for k, v in _tree(o).items() if not k.startswith(("intermediate/", "logs/"))}
                if not said or left != {k: v for k, v in before.items() if not k.startswith("logs/")} or not _sound(o):
                    bad.append((then, hard, stop, rc, sorted(set(before) ^ set(left))))
        expect(f"separate: 换新分轨的 {steps} 步，断在哪一步旧的一套都还在、清单对得上；断电的下次开跑先放回去", not bad, str(bad[:3]))


def test_sep_others(tmp: Path, expect, call, skip) -> None:
    """separate：输出目录里别人的文件哪怕名字一样也不碰；新的一套换好以后，收尾出错不算失败。"""
    import sep_files

    d = tmp / "others"
    d.mkdir()

    def song(p: Path, g: float = 1.0) -> Path:
        p.parent.mkdir(parents=True, exist_ok=True)
        sf.write(p, g * _song(48000, 2.0), 48000, subtype="PCM_24")
        return p

    def go(src, out, *args, cwd=None) -> tuple[int | str, str]:
        was = os.getcwd()
        os.chdir(cwd or was)
        try:
            return _try(call, "separate", [src, "--out", out, *args])
        finally:
            os.chdir(was)

    wavs = lambda o: {k: v for k, v in _tree(o).items() if k.endswith(".wav")}  # noqa: E731
    with _fakes():
        o = d / "两个文件夹" / "out"
        song(d / "两个文件夹/A/歌.wav")
        song(d / "两个文件夹/B/歌.wav", 0.5)
        go("歌.wav", o, "--mode", "6stem", cwd=d / "两个文件夹/A")
        before = wavs(o)
        rc, _ = go("歌.wav", o, "--mode", "vocals", cwd=d / "两个文件夹/B")
        expect("separate: 写相对路径、换个文件夹分另一首同名的歌，不当成同一首，前一首的分轨一条不少", rc == 2 and len(before) == 6 and wavs(o) == before, f"rc={rc} 少了 {sorted(set(before) - set(wavs(o)))}")

        o, a = d / "断过" / "out", song(d / "断过/歌.wav")
        go(a, o, "--mode", "vocals")
        w = o / "intermediate"  # 换到一半断电：旧的人声挪走了，新的还没挪过来；这时用户放进来一个同名的
        (w / "new").mkdir(parents=True)
        (w / "old").mkdir()
        (w / sep_files.MARK).write_text("x", encoding="utf-8")
        old = (o / "歌_vocals.wav").read_bytes()
        os.replace(o / "歌_vocals.wav", w / "old/歌_vocals.wav")
        shutil.copy2(o / "manifest.json", w / "new/manifest.json")
        (w / sep_files.SWAP).write_text(json.dumps({"old": ["歌_vocals.wav"], "new": {"manifest.json": "x"}}), encoding="utf-8")
        (o / "歌_vocals.wav").write_bytes(b"mine")
        rc, log = go(a, o, "--mode", "vocals")
        beside = o / "歌_vocals.old1.wav"
        expect("separate: 上次断在半路，原来的位置上已经有别的文件：不盖，旧的那条放在旁边，说清楚", rc == 2 and (o / "歌_vocals.wav").read_bytes() == b"mine" and beside.is_file() and beside.read_bytes() == old and beside.name in log, f"rc={rc} {sorted(wavs(o))}")

        o, a = d / "报告" / "out", song(d / "报告/歌.wav")
        go(a, o, "--mode", "vocals")
        (o / "separation.json").write_text('{"我的": 1}', encoding="utf-8")
        before = _tree(o)
        rc, _ = go(a, o, "--mode", "vocals")
        expect("separate: separation.json 换成了别的内容，不盖，返回 2", rc == 2 and _tree(o) == before, f"rc={rc}")

        o, a = d / "大小写" / "out", song(d / "大小写/song.wav")
        go(a, o, "--mode", "vocals")
        if os.name == "nt":
            rc, log = go(a.with_name("Song.wav"), o, "--mode", "vocals")
            expect("separate: 文件名只差大小写的同一首歌，照样换掉上次那一套", rc == 0 and _sound(o) and len(wavs(o)) == 2, f"rc={rc} {log[-160:]}")

        o = d / "收尾" / "out"
        a = song(d / "收尾/歌.wav")
        go(a, o, "--mode", "full")
        real = Path.unlink, Path.rmdir

        def stuck(i, busy):
            def f(self, *x, **k):
                if self.name in busy and self.exists():
                    raise PermissionError(13, "正被占用", str(self))
                return real[i](self, *x, **k)
            return f

        Path.unlink, Path.rmdir = stuck(0, (sep_files.SWAP, "demucs.log")), stuck(1, ("check",))
        try:
            rc, log = go(a, o, "--mode", "vocals")
        finally:
            Path.unlink, Path.rmdir = real
        again, _ = go(a, o, "--mode", "4stem")
        expect("separate: 新的一套已经换好，记录文件、旧日志、空的 check 删不掉（被占用），不报失败；下次照样能分", (rc, again) == (0, 0) and _sound(o), f"rc={rc} 再跑 {again} {log[-160:]}")

        o, a = d / "空文件夹" / "out", song(d / "空文件夹/歌.wav")
        (o / "check").mkdir(parents=True)
        rc, _ = go(a, o, "--mode", "vocals")
        shutil.rmtree(o / "logs")
        (o / "logs").write_bytes(b"mine")
        two, log = go(a, o, "--mode", "vocals")
        expect("separate: 别人的空文件夹 check 不删；logs 是个文件时另起名字", (rc, two) == (0, 0) and (o / "check").is_dir() and (o / "logs").read_bytes() == b"mine", f"rc={rc} {two} {log[-160:]}")
        for n in range(100):
            (d / "占满" / ("intermediate" if n == 0 else f"intermediate-separate{n if n > 1 else ''}") / "melband").mkdir(parents=True)
        before = sorted(p.relative_to(d / "占满").as_posix() for p in (d / "占满").rglob("melband"))
        rc, log = go(a, d / "占满", "--mode", "vocals")
        expect("separate: 能用的文件夹名字都是别人的，停下，一个不删", rc == 1 and sorted(p.relative_to(d / "占满").as_posix() for p in (d / "占满").rglob("melband")) == before and "换一个 --out" in log, f"rc={rc} {log[-160:]}")


def test_sep_checks(tmp: Path, expect, call, skip) -> None:
    """separate：模型交回来的那一套、原曲里的坏值、报告说的和做的一样。"""
    d = tmp / "checks"
    d.mkdir()
    song, n_run = d / "song.wav", [0]
    sf.write(song, _song(48000), 48000, subtype="PCM_24")

    def go(src: Path, *args) -> tuple[int | str, dict, str]:
        n_run[0] += 1
        out = d / f"o{n_run[0]}"
        rc, log = _try(call, "separate", [src, "--out", out, *args])
        f = out / "separation.json"
        rep = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
        rep["_tracks"] = {o["track"]: sf.read(o["file"], always_2d=True)[0] for o in json.loads((out / "manifest.json").read_text(encoding="utf-8"))["outputs"]} if (out / "manifest.json").is_file() else {}
        rep["_empty"] = not out.exists()
        return rc, rep, log

    with _fakes() as fake:
        for mode in ("vocals", "4stem", "full"):
            got = {}
            for bad in ("短一半", "整条是零", "有坏值", "空的"):
                fake.bad = bad
                rc, rep, log = go(song, "--mode", mode)
                got[bad] = (rc, rep.get("incomplete"), bad in log or {"短一半": "短 3.0 秒"}.get(bad, "—") in log)
            fake.bad = None
            expect(f"separate {mode}: 模型交回来的一轨短一半、全是零，标“分离不完整”；有坏值、是空的，返回 1；都说清是哪一种", got == {"短一半": (0, True, True), "整条是零": (0, True, True), "有坏值": (1, None, True), "空的": (1, None, True)}, str(got))
        rc, rep, log = go(song, "--mode", "full")
        own, given = (rep.get(k, {}) for k in ("model_residuals", "residuals"))
        expect("separate: 补过差额的，模型自己的残差和交付的残差都写，说清哪个是哪个", rc == 0 and own.get("stage2", {}).get("residual_db", -999) > -60 and given["stage2"]["residual_db"] < -120 and "自己的" in own["stage2"]["what"] and "补过差额" in given["stage2"]["what"] and "Demucs 自己的" in log and rep["incomplete"] is False,
               str({k: v.get("residual_db") for k, v in {**{f"自己 {k}": v for k, v in own.items()}, **given}.items()}))

        import separate as sp

        x = _song(48000, 1.0)
        sf.write(d / "a.wav", x, 48000, subtype="FLOAT")
        sf.write(d / "b.wav", x * 0, 48000, subtype="FLOAT")
        said = {name: [b for b in sp.model_check([(t, d / f) for t, f in files], x)[1] if "整条是零" in b] for name, files in {
            "残余人声是零": [("vocals", "a.wav"), ("instrumental", "a.wav"), ("residual_vocals", "b.wav"), ("drums", "a.wav")],
            "伴奏是零": [("vocals", "a.wav"), ("instrumental", "b.wav"), ("residual_vocals", "b.wav"), ("drums", "b.wav")],
            "鼓是零": [("vocals", "a.wav"), ("instrumental", "a.wav"), ("residual_vocals", "a.wav"), ("drums", "b.wav")]}.items()}
        expect("separate: 残余人声一点没有不算没分完整；伴奏是零时，它底下的乐器轨是零也不另算", said == {"残余人声是零": [], "伴奏是零": ["instrumental 整条是零"], "鼓是零": ["drums 整条是零"]}, str(said))

        # 原曲里有坏值
        for name, v in (("NaN", np.nan), ("无穷大", np.inf)):
            x = _song(48000)
            x[96000:96010, 1] = v
            sf.write(d / f"bad-{name}.wav", x, 48000, subtype="FLOAT")
            got = [go(d / f"bad-{name}.wav", "--mode", m) for m in ("vocals", "4stem")]
            expect(f"separate: 原曲里有{name}，返回 2，说在第几秒，什么都不写", all(rc == 2 and "2.000 秒" in log and rep["_empty"] for rc, rep, log in got), str([(rc, log[-120:]) for rc, _, log in got]))

        # 点名了就做，做了什么就说什么
        lsb, x = 2.0 ** -23, sf.read(song, always_2d=True)[0]
        rc, rep, _ = go(song, "--mode", "4stem", "--sep-rate", "diff")
        gap = float(np.abs(sum(rep["_tracks"].values()) - x).max()) if rc == 0 else 9
        expect("separate: 采样率和模型一样时点名 --sep-rate diff，也把差额归到 other，相加等于原曲，报告里说了", gap <= 4 * lsb and any("--sep-rate diff" in n and "严格等于原曲" in n for n in rep["notes"]), f"rc={rc} {gap / lsb:.0f} 格")
        rc, rep, log = go(song, "--mode", "vocals", "--strict-sum", "--sep-rate", "model")
        gap = float(np.abs(sum(rep["_tracks"].values()) - x).max()) if rc == 0 else 9
        expect("separate: --strict-sum 配 --sep-rate model，按 diff 做，也说一声，报告里写的是 diff", gap <= 2 * lsb and rep["sample_rate"]["sep_rate"] == "diff" and "--sep-rate model 不起作用" in log, f"rc={rc} {gap / lsb:.0f} 格 {rep.get('sample_rate', {}).get('sep_rate')}")
        loud = d / "loud.wav"
        sf.write(loud, 5.0 * _song(48000), 48000, subtype="FLOAT")
        rc, rep, _ = go(loud, "--mode", "vocals")
        g = -rep.get("output_gain_db", 0)
        gap = float(np.abs(sum(rep["_tracks"].values()) * 10 ** (g / 20) - 5.0 * _song(48000)).max()) if rc == 0 else 9
        says = " ".join(rep.get("notes", []))
        expect("separate: 峰值超了、全部轨统一降过的，不写“严格等于原曲”，写整体低了多少分贝", g > 1 and gap < 1e-4 and "严格等于原曲" not in says and f"整体低 {g:.2f} 分贝" in says, f"降了 {g:.2f} dB，补回来差 {gap:.1e} {[n for n in rep.get('notes', []) if '等于' in n]}")
        six = d / "six.wav"
        sf.write(six, np.concatenate([_song(48000), 0.3 * _song(48000), 0 * _song(48000)], 1), 48000, subtype="PCM_24")
        rc, rep, _ = go(six, "--mode", "vocals")
        ch = sf.info(str(d / f"o{n_run[0]}" / "six_vocals.wav")).channels if rc == 0 else 0
        expect("separate: 多于两个声道的只用前两个，报告里说一句", rc == 0 and ch == 2 and any("6 个声道" in n and "前两个" in n for n in rep["notes"]), f"rc={rc} {ch}")
        rc, rep, _ = go(song, "--mode", "4stem")
        expect("separate: SubRoformer 的报告写了训练数据那一句", any("MUSDB18" in n for n in rep.get("notes", [])))


def test_sep_pick(tmp: Path, expect, call, skip) -> None:
    """选引擎：显卡用不上时不悄悄拿 CPU 算；崩溃和被人停掉的分得开；超时也有日志。"""
    import subprocess

    import separate as sp
    import sep_engines as se
    import studio_tools as st

    env = tmp / "post-env"
    py, ver = env / st.SCRIPTS / f"python{st.EXE}", env / ("Lib" if os.name == "nt" else "lib/python3.12") / "site-packages/torch/version.py"
    for f in (py, ver):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"")
    keep, had = (shutil.which, subprocess.run), {k: os.environ.pop(k, None) for k in ("CUDA_VISIBLE_DEVICES", "SUNO_STUDIO_POST_PYTHON", "SUNO_STUDIO_SEP_DEVICE")}
    os.environ["SUNO_STUDIO_POST_PYTHON"] = str(py)
    shutil.which = lambda n, *a, **k: "nvidia-smi" if n == "nvidia-smi" else keep[0](n, *a, **k)
    subprocess.run = lambda c, *a, **k: subprocess.CompletedProcess(c, 0) if c[0] == "nvidia-smi" else keep[1](c, *a, **k)
    got = {}
    try:
        for name, cuda, seen in (("显卡版", "'12.8'", None), ("CPU 版", "None", None), ("藏起来", "'12.8'", ""), ("藏起来 -1", "'12.8'", "-1"), ("只留第一块", "'12.8'", "0")):
            ver.write_text(f"from typing import Optional\n__version__ = '2.9.1'\ndebug = False\ncuda: Optional[str] = {cuda}\ngit_version = 'x'\n", encoding="utf-8")
            os.environ.pop("CUDA_VISIBLE_DEVICES", None)
            if seen is not None:
                os.environ["CUDA_VISIBLE_DEVICES"] = seen
            got[name] = se.slow_here()
    finally:
        shutil.which, subprocess.run = keep
        for k, v in had.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
    expect("separate: 有显卡但 torch 是 CPU 版、或者 CUDA_VISIBLE_DEVICES 设成空的，当成没有显卡，说清是哪一样", got["显卡版"] is None and got["只留第一块"] is None and "CPU 版" in (got["CPU 版"] or "") and all("CUDA_VISIBLE_DEVICES" in (got[k] or "") for k in ("藏起来", "藏起来 -1")), str(got))

    song, quiet = tmp / "pick.wav", tmp / "hush.wav"
    sf.write(song, _song(48000, 2.0), 48000, subtype="PCM_24")
    sf.write(quiet, 1e-6 * _song(48000, 2.0), 48000, subtype="FLOAT")
    with _fakes() as fake:
        se.slow_here, sp.sep_base_cmd = lambda: "假装没有显卡", lambda: None
        rc, log = _try(call, "separate", [song, "--out", tmp / "pick1", "--mode", "4stem"])
        expect("separate: 没有显卡、也没有 audio-separator 环境，四轨用 SubRoformer，照样提醒很慢", rc == 0 and [c["sub"] for c in fake.calls] == [True] and "假装没有显卡" in log and "audio-separator" in log, f"rc={rc} {log[-200:]}")
        fake.calls.clear()
        se.slow_here = lambda: None
        rc, _ = _try(call, "separate", [quiet, "--out", tmp / "pick2", "--mode", "4stem"])
        expect("separate: 几乎是静音的不放大", rc == 0 and fake.calls[0]["peak"] < 1e-6 and se.sub_gain(1e-40) == 1.0 and se.sub_gain(0.01) == 90, f"rc={rc} {fake.calls[0]['peak'] if fake.calls else None} {se.sub_gain(1e-40)}")

    says = {c: bool(st.CRASHED.search(f"外部工具失败（{c}）：x")) for c in (3221225786, -2, -9, -15, 3221225477, 3221225794, -11, -6, 1)}
    expect("外部工具: 按 Ctrl+C、被人结束的不算崩溃，不再起一次；真崩溃的才算", says == {3221225786: False, -2: False, -9: False, -15: False, 3221225477: True, 3221225794: True, -11: True, -6: True, 1: False}, str(says))
    log = tmp / "late" / "x.log"
    try:
        st.run_external([sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"], log_path=log, timeout=3)
        what = "没超时"
    except subprocess.TimeoutExpired:
        what = "超时"
    text = log.read_text(encoding="utf-8") if log.is_file() else ""
    expect("外部工具: 超时也写日志，已经打出来的话在里面", what == "超时" and "超时 3s" in text and "started" in text, f"{what} {text[-120:]!r}")


def test_same_file(tmp: Path, expect, call, skip) -> None:
    """输出写到输入自己头上：cut、session 都要停下，什么都不写。不会真的开 REAPER。"""
    import session_build as sb
    from selftest_studio import write_min_midi

    d = tmp / "same"
    d.mkdir()
    song = d / "song.wav"
    sf.write(song, _song(48000), 48000, subtype="PCM_24")
    before = _tree(d)
    got = {}
    for name, out in (("同一个名字", song), ("相对写法", d / "x" / ".." / "song.wav"), *([("大小写不同", d / "SONG.WAV")] if os.name == "nt" else [])):
        rc, log = _try(call, "cut_audio", [song, "--out", out, "--start", 1, "--end", 3])
        got[name] = (rc, _tree(d) == before, "不能和源文件是同一个文件" in log)
        sf.write(song, _song(48000), 48000, subtype="PCM_24")
        for p in d.glob("cut.json"):
            p.unlink()
    expect("cut: --out 写成源文件自己，返回 2，原文件一个字节不变，什么都不写", set(got.values()) == {(2, True, True)}, str(got))
    before = _tree(d)
    rc, log = _try(call, "analyze_audio", [song, "--out", song])
    expect("analyze: 报告的路径写成原曲自己，不写，原曲一个字节不变", rc != 0 and _tree(d) == before and "声音文件" in log, f"rc={rc} {log[-120:]}")
    import subprocess

    p = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("sp.py")), "analyze", str(song), "--out", str(song)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    expect("analyze: 从 sp.py 这么写，说一句就停，返回 2，不吐一屏报错", p.returncode == 2 and "Traceback" not in p.stderr and "声音文件" in p.stderr and _tree(d) == before, f"rc={p.returncode} {p.stderr[-160:]}")
    # 单发采样再切一次、写回同一个目录：第一个新文件正好叫它自己的名字
    pack = d / "pack"
    pack.mkdir()
    one = pack / "one.wav"
    y = np.zeros((48000, 2))
    y[2400:7200] = 0.8 * (np.sin(2 * np.pi * 60 * np.arange(4800) / 48000) * np.exp(-np.arange(4800) / 900))[:, None]
    sf.write(one, y, 48000, subtype="PCM_24")
    _try(call, "cut_audio", [one, "--out", pack, "--slices", "onset"])
    first = next(pack.glob("slice_*.wav"), None)
    if first is None:
        expect("cut: 切出一个单发（下一条要用）", False)
        return
    want = pack / first.name
    sf.write(want, y, 48000, subtype="PCM_24")
    before = _tree(pack)
    rc, log = _try(call, "cut_audio", [want, "--out", pack, "--slices", "onset"])
    expect("cut: 切采样时新文件正好叫源文件的名字，也停下", rc == 2 and _tree(pack) == before, f"rc={rc} 变了 {[k for k, v in _tree(pack).items() if before.get(k) != v]}")

    stems = d / "stems"
    stems.mkdir()
    sf.write(stems / "song_bass.wav", _song(48000), 48000, subtype="PCM_24")
    sf.write(stems / "proj_render.wav", _song(48000), 48000, subtype="PCM_24")
    write_min_midi(stems / "c.mid")
    before, keep, ran = _tree(stems), (sb.render, sb.st.reaper_path), []
    sb.render = lambda *a, **k: ran.append(1) or {"requested": True, "ok": True, "duration_s": 0, "expected_s": 0, "peak_db": 0, "rms_db": 0, "sample_rate": 48000, "channels": 2, "subtype": "PCM_24", "seconds": 0}  # 假装渲染，不开 REAPER
    sb.st.reaper_path = lambda: Path("假的/reaper.exe")  # 没装 REAPER 的电脑上也照样测
    try:
        got = {}
        spelled = {"点名": stems / "song_bass.wav", "相对写法": stems / ".." / "stems" / "song_bass.wav", **({"大小写不同": stems / "SONG_BASS.WAV"} if os.name == "nt" else {})}
        with contextlib.suppress(OSError):  # 有的磁盘没有硬链接
            os.link(stems / "song_bass.wav", d / "another-name.wav")
            spelled["硬链接"] = d / "another-name.wav"
        for name, args in (*((k, ["--out", d / "proj" / "a.rpp", "--render-out", p]) for k, p in spelled.items()), ("默认名字", ["--out", stems / "proj.rpp"])):
            rc, log = _try(call, "session_build", ["--from", stems, *args, "--render"])
            got[name] = (rc, len(ran), _tree(stems) == before, (d / "proj").exists(), "同一个文件" in log)
            ran.clear()
            for p in [*stems.glob("*.rpp*"), *stems.glob("*session.json")]:
                p.unlink()
        expect("session: 渲染要写到某条分轨自己头上（点名的、换个写法的、默认名字撞上的），返回 2，不渲染，什么都不写", set(got.values()) == {(2, 0, True, False, True)}, str(got))
        (stems / "separation.json").write_text(json.dumps({"input": str(song)}), encoding="utf-8")
        (d / "proj").mkdir()
        (d / "proj/session.json").write_text("{坏的", encoding="utf-8")  # 以前的报告坏了也不能崩
        (stems / "proj_render.wav").unlink()
        before, got = {**_tree(stems), **_tree(d)}, {}
        for name, args in (("原来的整曲", ["--render-out", song, "--render"]), ("只写工程、不渲染", ["--render-out", stems / "song_bass.wav"])):
            rc, log = _try(call, "session_build", ["--from", stems, "--out", d / "proj" / "a.rpp", *args])
            got[name] = (rc, len(ran), {**_tree(stems), **_tree(d)} == before, "同一个文件" in log)
            ran.clear()
        expect("session: 渲染文件写成分出这些轨的那首歌、或者只写进工程不渲染，也停下", set(got.values()) == {(2, 0, True, True)}, str(got))
        # 渲染文件就在分轨文件夹里：再跑一次同一条命令，上次渲染的那个不当分轨，也不报错
        out = ["--from", stems, "--out", stems / "proj.rpp", "--render"]
        a, _ = _try(call, "session_build", out)
        sf.write(stems / "proj_render.wav", _song(48000), 48000, subtype="PCM_24")
        b, log = _try(call, "session_build", out)
        rows = [Path(t["file"]).name for t in json.loads((stems / "session.json").read_text(encoding="utf-8"))["tracks"]]
        expect("session: 同一条命令再跑一次，上次渲染出来的不当分轨", (a, b, len(ran)) == (0, 0, 2) and "proj_render.wav" not in rows and "song_bass.wav" in rows and "上次渲染" in log, f"{a} {b} {rows}")
        ran.clear()
        rc, _ = _try(call, "session_build", ["--from", stems, "--out", d / "proj2" / "a.rpp", "--render"])
        expect("session: 不撞上时照常渲染", rc == 0 and ran == [1], f"rc={rc}")
        # 已经有的文件只盖自己上次渲染的，没渲染完的半截也算自己的
        ran.clear()
        mix, one = d / "别的混音.wav", stems / "song_bass.wav"
        sf.write(mix, _song(48000), 48000, subtype="PCM_24")
        before, got = _tree(d), {}
        for name, args in (("随便一个已有的文件", ["--from", stems, "--render-out", mix]), ("只用 --track 时的整曲", ["--track", one, "--render-out", song])):
            rc, log = _try(call, "session_build", [*args, "--out", d / "proj3" / "a.rpp", "--render"])
            got[name] = (rc, len(ran), _tree(d) == before, "已经有了" in log)
            ran.clear()
        expect("session: 渲染要写到一个已有的、不是自己渲染的文件上，返回 2，不渲染，什么都不写", set(got.values()) == {(2, 0, True, True)}, str(got))
        sb.render = lambda rpp, out, *a, **k: ran.append(1) or sf.write(out, _song(48000)[:4800], 48000, subtype="PCM_24") or {"requested": True, "ok": False, "file": str(out), "error": "没渲染完"}
        half = [_try(call, "session_build", ["--from", stems, "--out", d / "proj4" / "a.rpp", "--render"])[0] for _ in range(2)]
        expect("session: 上次渲染到一半没成，再跑一次照样渲染，不当成别人的文件", half == [1, 1] and len(ran) == 2, f"{half} {ran}")
    finally:
        sb.render, sb.st.reaper_path = keep


def test_cut_names(tmp: Path, expect, call, skip) -> None:
    """cut --chord 认得 chords 写得出来的每一种和弦名，和常见的别的写法；C/E 按低音找。"""
    import chords as ch

    d = tmp / "names"
    d.mkdir()
    rows = [(ch.chord_name(0, q, ch.SHARP), 0, q, 0) for q in (*ch.QUALITIES, "7sus4", "9", "maj9", "m9", "11", "13", "dim7", "m7b5")]
    rows += [("C", 0, "maj", 4), ("C", 0, "maj", 7), ("Am", 9, "min", 7), ("Bb7", 10, "7", 10), ("Bb7", 10, "7", 2)]
    at = {(r, q, b): i for i, (_, r, q, b) in enumerate(rows)}
    sr = 8000
    sf.write(d / "song.wav", np.repeat((np.arange(len(rows)) + 1) / 40, sr) * np.sin(2 * np.pi * 500 * np.arange(len(rows) * sr) / sr), sr, subtype="PCM_24")
    segs = [{"start": i, "end": i + 1, "bar": i + 1, "beat_in_bar": 1, "chord": n, "root_pc": r, "quality": q, "bass_pc": b, **({"symbol": f"{n}/{ch.SHARP[b]}"} if b != r else {})} for i, (n, r, q, b) in enumerate(rows)]
    (d / "chords.json").write_text(json.dumps({"segments": segs}), encoding="utf-8")
    (d / "own.json").write_text(json.dumps({"segments": [{k: v for k, v in s.items() if k not in ("bass_pc", "symbol")} for s in segs]}), encoding="utf-8")

    def find(name: str, js: str = "chords.json") -> int | str:
        out = d / "out.wav"
        out.unlink(missing_ok=True)
        rc, log = _try(call, "cut_audio", [d / "song.wav", "--chord", name, "--chords", d / js, "--out", out, "--no-snap"])
        return round(float(np.abs(sf.read(out)[0]).max()) * 40) - 1 if rc == 0 and out.is_file() else f"rc={rc} {log.strip()[:600]}"

    want = {n: at[r, q, b] for n, r, q, b in rows if b == r}
    got = {n: find(n) for n in want}
    expect("cut: chords 写得出来的 17 种和弦名都认", got == want, str({n: v for n, v in got.items() if v != want[n]}))
    want = {n: at[0, q, 0] for q, ns in {"m7b5": "Cø CØ7 Cm7-5 Cm7(b5) Cm7♭5 Cmin7b5", "dim7": "C°7 Cº7 Co7", "maj9": "CM9 CMaj9", "9": "Cdom9", "7sus4": "C7sus", "maj7": "CM7 CMaj7", "m7": "Cm7 Cmin7 C-7", "dim": "C°"}.items() for n in ns.split()}
    got = {n: find(n) for n in want}
    expect("cut: 常见的别的写法也认，M7 和 m7 不混", got == want, str({n: v for n, v in got.items() if v != want[n]}))
    want = {"C/E": at[0, "maj", 4], "c/g": at[0, "maj", 7], "Am/G": at[9, "min", 7], "A#7/D": at[10, "7", 2], "Bb7/A#": at[10, "7", 10]}
    got = {n: find(n) for n in want}
    expect("cut: C/E 只找低音是 E 的那段，等音写法算同一个", got == want, str(got))
    rc, _ = _try(call, "cut_audio", [d / "song.wav", "--chord", "C", "--all", "--chords", d / "chords.json", "--out", d / "all"])
    none, odd, own = find("C/B"), find("C/9"), find("C/E", "own.json")
    expect("cut: 只写 C 时 C/E、C/G 也算；没有的、写错的返回 2；没有转位的 chords.json 说清要怎么办", rc == 0 and len(list((d / "all").glob("*.wav"))) == 3 and "没有 C/B" in str(none) and "看不懂" in str(odd) and "rc=2" in str(own) and "--engine both" in str(own), f"{rc} {none} | {odd} | {own}")


def _progression(path: Path, bars, bpm: float = 100.0, sr: int = 44100) -> None:
    """bars：[(低音 MIDI, [和弦音 MIDI…])]，每个一小节，每拍重弹。写 mix.wav、stems/bass.wav、stems/piano.wav。"""
    beat, k = 60 / bpm, int(60 / bpm * sr)
    t = np.arange(k) / sr
    note = lambda m, a: a * np.exp(-t / 0.35) * np.minimum(1, t / 0.005) * sum(np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * h * t) / h ** 1.5 for h in range(1, 7))  # noqa: E731
    low, up = [], []
    for b, ps in bars:
        for _ in range(4):
            low.append(note(b, 0.25))
            up.append(sum(note(p, 0.1) for p in ps))
    (path / "stems").mkdir(parents=True)
    a, b = np.concatenate(low), np.concatenate(up)
    for name, y in (("mix.wav", a + b), ("stems/bass.wav", a), ("stems/piano.wav", b)):
        sf.write(path / name, np.stack([y, y], 1), sr, subtype="PCM_16")


def test_chords_merge(tmp: Path, expect, call, skip) -> None:
    """两家合成的规则，逐拍写出来对：自己认的、lv-chordia 认的、贝斯轨弹的（. 是没弹，C+G 是一拍里两个音）→ 写成哪几段。"""
    import chords as ch
    import chords_lv as lv

    each = lambda s: [t for x in s.split() for t, _, n in [x.partition("*")] for _ in range(int(n or 1))]  # noqa: E731
    keep = lv.low_notes

    def said(own: str, two: str, bass: str | None = None, how: str = "both") -> tuple[str, list[dict]]:
        mine, rows = [lv.parse(x) for x in each(own)], [[i, i + 1, x] for i, x in enumerate(each(two))]
        labels = sorted({x[:2] for x in mine if x})
        low = np.zeros((len(mine), 12))
        for i, x in enumerate(each(bass or "")):
            for n in x.strip(".").split("+") if x != "." else ():
                low[i, ch.SHARP.index(n)] = 50
        res = {"_names": ch.SHARP, "_tonic": 0, "_mode": "major", "first_downbeat_index": 0, "_edges": np.arange(len(mine) + 1.0), "_n_state": len(labels), "_labels": labels,
               "_path": [labels.index(x[:2]) if x else len(labels) for x in mine], "_bass": np.zeros(9) if bass else None, "confidence_note": "x"}
        lv.low_notes = lambda *_a: low
        try:
            out = lv.apply(res, rows, how)
        except Exception as e:  # noqa: BLE001
            return f"{type(e).__name__}: {e}", []
        finally:
            lv.low_notes = keep
        return " ".join(f"{s.get('symbol', s['chord'])}*{s['beats']}" for s in out["segments"]), out["disagree"]

    def check(name: str, rows: list[tuple]) -> None:
        bad = [f"{r[:-1]} → {g}，该是 {r[-1]}" for r in rows for g in [said(*r[:-1])[0]] if g != r[-1]]
        expect(name, not bad, "；".join(bad)[:700])

    check("和弦合成: 同一个和弦换低音，停够两拍就切开（C、C/E；Am、Am/G），有没有贝斯轨都一样", [
        ("C:maj*8 F:maj*4 G:maj*4", "C:maj*4 C:maj/3*4 F:maj*4 G:maj*4", "C*4 E*4 F*4 G*4", "C*4 C/E*4 F*4 G*4"),
        ("C:maj*8", "C:maj*8", "C*4 E*4", "C*4 C/E*4"),
        ("C:maj*4 A:min*4", "C:maj*4 A:min*4", "C*2 E*2 A*2 G*2", "C*2 C/E*2 Am*2 Am/G*2"),
        ("C:maj*8", "C:maj*4 C:maj/3*4", None, "C*4 C/E*4"),
        ("C:maj*8", "C:maj*8", "C*4 G*4", "C*4 C/G*4"),
        ("C:maj*8", "C:maj*8", "E*4 C . C .", "C/E*4 C*4")])
    check("和弦合成: 走音型、一五度、分解、经过音、只弹半拍的贝斯不切碎，也不写成转位", [
        ("C:maj*8", "C:maj*8", "C E G E C E G E", "C*8"),
        ("A:min*16", "A:min*16", "A C E C A C E C A C E C A C E C", "Am*16"),
        ("C:maj*8", "C:maj*8", "C*2 G*2 C*2 G*2", "C*8"),
        ("A:min*8", "A:min*8", "A+E A+E A+E A+E A+E A+E A+E A+E", "Am*8"),
        ("E:min*8", "E:min*8", "E+G*8", "Em*8"),
        ("C:maj*4 F:maj*4", "C:maj*4 F:maj*4", "C*3 E F*3 F#", "C*4 F*4"),
        ("A:min*8", "A:min A:min/b3*7", "A C E C A C E C", "Am*8")])
    check("和弦合成: 停够两拍要连着停；中间弹了别的音从头数。开头从根音往上走、后面停在三音，走的那几拍是原位", [
        ("C:maj*4", "C:maj*4", "E F E D", "C*4"),
        ("C:maj*8", "C:maj*8", "E F D A E F D A", "C*8"),
        ("C:maj*7", "C:maj*7", "C C E F E C C", "C*7"),
        ("C:maj*8", "C:maj*8", "C C E E F E C C", "C*2 C/E*4 C*2"),
        ("C:maj*8", "C:maj*8", "C D D# E E E E E", "C*3 C/E*5"),
        ("C:maj*8", "C:maj*8", "D F D E E E E E", "C/E*8"),
        ("C:maj*4", "C:maj*4", "C E E E", "C/E*4"),
        ("C:maj*2 F:maj*2", "C:maj*2 F:maj*2", "G G F F", "C/G*2 F*2")])
    check("和弦合成: 贝斯没在弹的地方，低音听 lv-chordia 的", [("C:maj*12", "C:maj*4 C:maj/3*8", "C*4 . . . . . . . .", "C*4 C/E*8"), ("C:maj*4", "C:maj/3*4", ". . . .", "C/E*4")])
    check("和弦合成: 弹一拍歇一拍的贝斯，歇着的那拍还算刚才的音", [("C:maj*8", "C:maj*8", "E . E . E . E .", "C/E*8"), ("C:maj*8", "C:maj*8", "C . C . E . E .", "C*4 C/E*4")])
    check("和弦合成: 低音不是和弦里的音就不写转位（自己听出 Csus4、它给的低音是 E）", [
        ("C:sus4*4", "C:maj/3*4", None, "Csus4*4"), ("C:sus4*4", "C:maj/3*4", "D*4", "Csus4*4"), ("C:sus4*4", "C:maj/5*4", None, "Csus4/G*4"), ("C:maj*4", "C:maj*4", "D*4", "C*4"), ("C:maj*4", "C:maj/2*4", None, "C*4")])
    check("和弦合成: 它说没有和弦就是没有；挂留那一种例外照旧", [
        ("C:maj*4 G:maj*4", "C:maj*4 N*4", None, "C*4 N*4"), ("C:sus2*4", "C:maj*4", None, "Csus2*4"), ("N*4 C:maj*4", "C:maj*8", None, "C*8")])
    _, dis = said("C:maj*8 F:maj*4 G:maj*4", "C:maj*8 F:maj*4 A:min*4", "C*4 E*4 F*4 G*4")
    expect("和弦合成: 只差转位的小节也列进“不一样的小节”", [(x["bar"], x["own"], x["lv"], x["used"]) for x in dis] == [(2, "C/E", "C", "C/E"), (4, "G", "Am", "Am/G")], str(dis))
    _, dis = said("C:maj*8", "C:maj*4 C:maj/3*4", "C*4 E*4")
    expect("和弦合成: 它也听出转位、和贝斯轨对得上的，不列", dis == [], str(dis))


def test_chords_lv(tmp: Path, expect, call, skip) -> None:
    import chords as ch
    import chords_lv as lv
    import studio_tools as st

    got = [lv.parse(s) for s in ("C:maj/3", "Bb:min7/b3", "F#:sus4(b7)", "N", "Eb:maj", "B:hdim7", "Cb:maj", "A:min/b7")]
    expect("lv-chordia: 和弦名认得对（降号、转位、七挂四）", got == [(0, "maj", 4), (10, "m7", 1), (6, "7sus4", 6), None, (3, "maj", 3), (11, "m7b5", 11), (11, "maj", 11), (9, "min", 7)], str(got))
    names = (Path(st.studio_paths()["post_python"]).parent.parent / "Lib/site-packages/lv_chordia/data/submission_chord_list.txt")
    if names.is_file():
        bad = []
        for s in names.read_text(encoding="utf-8").split():
            try:
                x = lv.parse(s)
                assert x is None or x[1] in ch.SHAPES
            except Exception:  # noqa: BLE001
                bad.append(s)
        expect("lv-chordia: 它词表里的每一种和弦都认得", not bad, str(bad))
    edges = np.array([0.0, 1.0, 2.0, 3.0])
    expect("lv-chordia: 一拍里换和弦，取占得久的那个", lv.on_beats([[0, 1.3, "C:maj"], [1.3, 3, "G:maj"]], edges) == [(0, "maj", 0), (7, "maj", 7), (7, "maj", 7)])
    own = [(2, "sus4"), (2, "min"), (0, "maj"), None, (5, "maj"), (0, "sus4")]
    two = [(2, "maj", 2), (2, "7", 2), (9, "min", 9), (4, "min", 4), None, (0, "maj", 4)]
    expect("两家合成: 平时听 lv-chordia；根音一样、它说三和弦而自己听出挂留，用自己的；它说没有和弦就是没有",
           lv.merge(own, two, "both") == [(2, "sus4", 2), (2, "7", 2), (9, "min", 9), (4, "min", 4), None, (0, "sus4", 0)] and lv.merge(own, two, "lv") == two, str(lv.merge(own, two, "both")))

    # 贝斯轨量基频：很低的 Db1 三次谐波（Ab2）比基频响，要认成 Db；没在弹、只剩一点漏进来的声音时不下结论
    sr = ch.ANALYSIS_SR
    t = np.arange(2 * sr) / sr
    deep = 0.1 * np.sin(2 * np.pi * 34.65 * t) + 0.3 * np.sin(2 * np.pi * 103.94 * t) + 0.05 * np.sin(2 * np.pi * 69.3 * t)
    faint = 4e-3 * np.sin(2 * np.pi * 155.56 * t)  # 比弹奏轻 38 分贝，真歌的贝斯轨空着的地方就是这个量级
    y, edges = np.concatenate([deep, faint, deep]).astype(np.float32), np.arange(7.0)
    low = lv.low_notes(y, sr, edges)
    expect("lv-chordia: 贝斯弹 Db1 不会认成它的五音 Ab；没在弹时不拿漏进来的声音定转位", [lv.bass_of(low, a, a + 2) for a in (0, 2, 4)] == [1, None, 1], str([lv.bass_of(low, a, a + 2) for a in (0, 2, 4)]))
    two_notes = np.zeros((1, 12))
    two_notes[0, [4, 7]] = 50, 54
    expect("lv-chordia: 一拍里两个音弹得差不多久，不下结论；差得多才算", lv.bass_of(two_notes, 0, 1) is None and lv.bass_of(two_notes ** 4, 0, 1) == 7)
    old = ch.beat_sync(ch.chroma_frames(y, sr, ch.BASS_NFFT, ch.BASS_HOP, (35.0, 220.0))[0], sr / ch.BASS_HOP, edges)
    expect("lv-chordia: 上面这一题色度图确实会认错（不然这条测不出东西）", lv.bass_of(old, 0, 2) == 8, str(lv.bass_of(old, 0, 2)))

    top = []
    for f in (32.7, 34.65):
        x = (0.15 * np.sin(2 * np.pi * f * t) + 0.12 * np.sin(2 * np.pi * 3 * f * t)).astype(np.float32)
        top.append(ch.SHARP[int(np.argmax(ch.chroma_frames(x, sr, ch.BASS_NFFT, ch.BASS_HOP, ch.BASS_HZ)[0].sum(axis=0)))])
    expect("chords: 自己的模板也听得到 C1、Db1 的基频，根音不会认成它们的五音", top == ["C", "C#"], str(top))

    # C | G/B | Am | F：转位看贝斯轨。这里 lv-chordia 故意不报转位
    d = tmp / "prog"
    _progression(d, [(48, (64, 67, 72)), (47, (62, 67, 71)), (45, (60, 64, 69)), (41, (60, 65, 69))] * 2)
    rows = [[i * 2.4, (i + 1) * 2.4, c] for i, c in enumerate(["C:maj", "G:maj", "A:min", "F:maj"] * 2)]
    keep = (lv.recognise, lv.ready)
    try:
        lv.ready = lambda: (Path("x"), None)
        lv.recognise = lambda audio, work, harm=None: (rows, {"seconds": 0, "device": "fake", "harm": harm is not None})
        rc, log = call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--engine", "both", "--out", d / "both", "--harmony-plan", d / "plan.yaml"])
        cj = json.loads((d / "both/chords.json").read_text(encoding="utf-8")) if rc == 0 else {}
        sym = [s.get("symbol", s["chord"]) for s in cj.get("segments", []) if s["chord"] != "N"]
        expect("chords --engine both: 贝斯在 B 上的 G 写成 G/B，别的不加", rc == 0 and sym == ["C", "G/B", "Am", "F"] * 2, f"{sym}" if rc == 0 else log[-300:])
        import yaml

        from midi_sketch import build
        plan = (d / "plan.yaml").read_text(encoding="utf-8")
        ok = True
        try:
            build(yaml.safe_load(plan))
        except Exception:  # noqa: BLE001
            ok = False
        expect("chords --engine both: 和声计划里写了转位，midi_sketch 读得懂", ok and "/B" in plan)
        txt = (d / "both/chords.txt").read_text(encoding="utf-8")
        rows[1][2] = rows[5][2] = "E:min"
        rc, _ = call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--engine", "both", "--out", d / "both2"])
        dis = json.loads((d / "both2/chords.json").read_text(encoding="utf-8"))["disagree"]
        expect("chords --engine both: 两家不一样的小节都列出来，两边的候选都在", rc == 0 and [x["bar"] for x in dis if x["lv"] == "Em"] == [2, 6] and all(x["own"] != "Em" for x in dis if x["lv"] == "Em") and "两家不一样的小节" in txt, str(dis))

        before = (d / "mix.wav").read_bytes()
        got = [call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--out", d / "same", "--harmony-plan", p])[0] for p in (d / "mix.wav", next((d / "stems").glob("*.wav")))]
        expect("chords: --harmony-plan 给成原曲或分轨，返回 2，文件不动，什么都不写", got == [2, 2] and (d / "mix.wav").read_bytes() == before and not (d / "same").exists(), str(got))
        good, rows[3][2] = rows[3][2], "C:听不懂/11"
        got = [call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--out", d / "odd", *x]) for x in ([], ["--engine", "both"])]
        rows[3][2] = good
        expect("chords: lv-chordia 吐出不认识的标签，没点名就退回自己的，点名了返回 1，都不崩", [rc for rc, _ in got] == [0, 1] and "lv-chordia 没跑通" in got[0][1], str([(rc, log[-120:]) for rc, log in got]))

        def boom(*_a, **_k):
            raise AssertionError("own 不该碰第二来源")

        rows[2][2] = "N"
        rc, log = call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--engine", "both", "--out", d / "both3"])
        expect("chords --engine both: 写成没有和弦的拍多了，说一句多少拍、去哪看", rc == 0 and "写成没有和弦（N）" in log and "写成没有和弦（N）" not in (d / "both/chords.json").read_text(encoding="utf-8"), log[-400:])

        def go(name, *args):
            rc, log = call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--out", d / name, *args])
            f = d / name / "chords.json"
            return rc, log, json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}

        real, ready = lv.recognise, lv.ready
        lv.recognise, lv.ready = boom, boom
        rc, log, own = go("own", "--engine", "own")
        expect("chords --engine own: 不碰 lv-chordia，输出里没有新字段", rc == 0 and "disagree" not in own and "engine" not in own["params"] and "confidence_note" in own and all("confidence" in s and "bass" not in s for s in own["segments"]), log[-300:] if rc else "")
        lv.recognise, lv.ready = real, ready
        rc, log, cj = go("plain")
        expect("chords: 装了 lv-chordia，不写 --engine 就是两家合成", rc == 0 and cj["params"].get("engine") == "both" and "disagree" in cj and "两家不一样的小节" in log, f"{rc} {cj.get('params')}")
        expect("chords: 两家合成的写明 agree 是什么；confidence 照样每段都有（别的脚本要读），说明换成它自己的", "agree" in cj.get("agree_note", "") and cj.get("confidence_note") not in (None, own["confidence_note"]) and all(0.5 < s.get("confidence", 0) <= 1 for s in cj["segments"]), str({k: v for k, v in cj.items() if k.endswith("note")}))
        a, b = cj["segments"][:2]
        expect("chords: 两家认得一样的段 agree 是 1、把握高；不一样的段 agree 是 0、把握低", (a.get("agree"), b.get("agree")) == (1, 0) and a["confidence"] > b["confidence"], str([(s["chord"], s.get("agree"), s.get("confidence")) for s in cj["segments"]]))
        lv.recognise, lv.ready = boom, lambda: (None, "假装没装")
        rc, log, cj = go("plain")
        expect("chords: 没装 lv-chordia，不写 --engine 就用自己的，屏幕上和结果里都说一句", rc == 0 and cj["segments"] == own["segments"] and "engine" not in cj["params"] and "假装没装" in log and any("假装没装" in x for x in cj["notes"]), f"rc={rc} {log[-200:]}")
        got = [go("none", "--engine", e)[:2] for e in ("lv", "both")]
        expect("chords: 点名要 lv-chordia 而没装，返回 3，不悄悄换成自己的", all(rc == 3 and "假装没装" in log for rc, log in got) and not (d / "none").exists(), str([rc for rc, _ in got]))

        # 没跑通：一段都没还回来、超时
        lv.recognise, lv.ready = keep[0], lambda: (Path("x"), None)
        run = st.run_restart

        def empty(cmd, *_a, **_k):
            Path(json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))["out"]).write_text('{"segments": []}', encoding="utf-8")
            return st.subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true}\n', stderr="")

        def late(cmd, *_a, **_k):
            raise st.subprocess.TimeoutExpired(cmd, 1800)

        try:
            for what, fake, word in (("一段都没还回来", empty, "一段都没还回来"), ("超时", late, "1800 秒还没跑完")):
                st.run_restart = fake
                before = (d / "both/chords.json").read_bytes()
                got = [go("both", "--engine", e)[:2] for e in ("lv", "both")]
                expect(f"chords: 点名的 lv-chordia {what}，返回 1，上次的结果不动", all(rc == 1 and word in log and "lv-chordia.log" in log for rc, log in got) and (d / "both/chords.json").read_bytes() == before, str([(rc, log[-160:]) for rc, log in got]))
                rc, log, cj = go("plain")
                expect(f"chords: 没点名时 lv-chordia {what}，退回自己的，说清为什么", rc == 0 and cj["segments"] == own["segments"] and word in log and any(word in x for x in cj["notes"]), f"rc={rc} {log[-200:]}")
        finally:
            st.run_restart = run
    finally:
        lv.recognise, lv.ready = keep
    job = tmp / "lv-job.json"
    job.write_text(json.dumps({"audio": "https://example.com/a.mp3", "out": str(tmp / "x.json")}), encoding="utf-8")
    expect("lv-chordia 小工人: 给网址不收，返回 2", call("lv_chordia_worker", [job])[0] == 2)
    why = lv.ready()[1]
    if why:
        skip("chords: 真的跑一次 lv-chordia", why)
        return
    rc, log = call("chords", [d / "mix.wav", "--stems", d / "stems", "--bpm", 100, "--engine", "both", "--out", d / "real"])
    cj = json.loads((d / "real/chords.json").read_text(encoding="utf-8")) if rc == 0 else {}
    roots = [s.get("root") for s in cj.get("segments", []) if s["chord"] != "N"]
    expect("chords: 真的跑一次 lv-chordia，根音是 C G A F", rc == 0 and [r for i, r in enumerate(roots) if not i or r != roots[i - 1]][:4] == ["C", "G", "A", "F"], str(roots) if rc == 0 else log[-400:])


TESTS = (test_sub_worker, test_sep_engines, test_sep_files, test_sep_others, test_sep_checks, test_sep_pick, test_same_file, test_cut_names, test_chords_merge, test_chords_lv)
