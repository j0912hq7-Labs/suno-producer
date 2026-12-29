"""本地工作室新命令的自测（sp.py selftest-studio）。

用法:
  python -I selftest_studio.py             合成音频，不跑真实分离、不开 REAPER
  python -I selftest_studio.py --with-reaper   另外让 REAPER 命令行渲染一次

在临时目录里合成和弦进行、鼓点和 MIDI，直接调用各模块的 main(argv)。不碰 projects，不联网，不安装。
打印 [PASS] / [FAIL]，最后一行“本地工作室自测: N/M 通过”。全过返回 0，否则 1。
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

RESULTS: list[bool] = []
SR = 48000

# chords 的根音正确率门槛：2026-11-21 实现者在留出合成集上测得根音 0.992、完全正确 0.891；门槛各减 10 个百分点。
ROOT_ACC_MIN = 0.89
EXACT_ACC_MIN = 0.79

NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7,
        "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}


def expect(name: str, cond, detail="") -> None:
    ok = bool(cond)
    RESULTS.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}".rstrip())


def call(mod_name: str, argv: list[str], func: str = "main") -> tuple[int, str]:
    mod = __import__(mod_name)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            rc = getattr(mod, func)([str(a) for a in argv])
        except SystemExit as e:  # argparse
            rc = e.code if isinstance(e.code, int) else 2
    return int(rc or 0), buf.getvalue()


def tone(freqs, dur, sr=SR, amp=0.12):
    t = np.arange(int(dur * sr)) / sr
    y = np.zeros_like(t)
    for f in freqs:
        for h, a in ((1, 1.0), (2, 0.45), (3, 0.25), (4, 0.12)):
            y += a * np.sin(2 * np.pi * f * h * t)
    env = np.minimum(1.0, t / 0.01) * np.minimum(1.0, (dur - t) / 0.02)
    return amp * y * env / len(freqs)


def midi_hz(m: int) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


CHORD_NOTES = {"C": [60, 64, 67], "G": [55, 59, 62], "Am": [57, 60, 64], "F": [53, 57, 60]}


def synth_progression(path: Path, prog, bpm=96.0, bars_each=1, repeats=2) -> list[tuple[float, float, str]]:
    beat = 60.0 / bpm
    bar = 4 * beat
    parts, truth, t0 = [], [], 0.0
    rng = np.random.default_rng(7)
    for _ in range(repeats):
        for name in prog:
            dur = bar * bars_each
            notes = CHORD_NOTES[name]
            seg = tone([midi_hz(n) for n in notes] + [midi_hz(notes[0] - 24)], dur)
            # 每拍一个低频鼓点，给节拍跟踪用
            n = len(seg)
            for k in range(int(round(dur / beat))):
                i = int(k * beat * SR)
                L = min(int(0.08 * SR), n - i)
                tt = np.arange(L) / SR
                seg[i:i + L] += 0.25 * np.sin(2 * np.pi * 60 * tt) * np.exp(-tt * 40)
            parts.append(seg)
            truth.append((t0, t0 + dur, name))
            t0 += dur
    y = np.concatenate(parts)
    y = y + 0.003 * rng.standard_normal(len(y))
    sf.write(path, np.stack([y, y], 1), SR, subtype="PCM_24")
    return truth


def synth_drums(path: Path, bpm=120.0, bars=4) -> int:
    beat = 60.0 / bpm
    n = int(bars * 4 * beat * SR) + SR // 2
    y = np.zeros(n)
    rng = np.random.default_rng(3)
    hits = 0
    for k in range(bars * 4):
        i = int(k * beat * SR)
        L = int(0.15 * SR)
        tt = np.arange(L) / SR
        if k % 2 == 0:
            y[i:i + L] += 0.8 * np.sin(2 * np.pi * 55 * tt) * np.exp(-tt * 25)
        else:
            y[i:i + L] += 0.5 * rng.standard_normal(L) * np.exp(-tt * 35)
        hits += 1
    sf.write(path, y, SR, subtype="PCM_24")
    return hits


def write_min_midi(path: Path) -> None:
    """格式 0、一条轨、C 大三和弦 2 拍 + G 大三和弦 2 拍，120 BPM。"""
    def vlq(v: int) -> bytes:
        out = [v & 0x7F]
        v >>= 7
        while v:
            out.append((v & 0x7F) | 0x80)
            v >>= 7
        return bytes(reversed(out))

    ppq = 480
    ev = b"\x00\xff\x51\x03\x07\xa1\x20"
    for i, chord in enumerate(([60, 64, 67], [55, 59, 62])):
        for j, n in enumerate(chord):
            ev += vlq(0) + bytes([0x90, n, 96])
        for j, n in enumerate(chord):
            ev += vlq(2 * ppq if j == 0 else 0) + bytes([0x80, n, 0])
    ev += b"\x00\xff\x2f\x00"
    hdr = b"MThd" + (6).to_bytes(4, "big") + (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + ppq.to_bytes(2, "big")
    path.write_bytes(hdr + b"MTrk" + len(ev).to_bytes(4, "big") + ev)


def chord_at(segments, t):
    for s in segments:
        if s["start"] <= t < s["end"]:
            return s
    return None


def test_tools(tmp: Path) -> None:
    rc, out = call("studio_tools", ["--json"])
    ok = rc == 0
    try:
        names = [r["name"] for r in json.loads(out)["tools"]]
    except Exception:  # noqa: BLE001
        names, ok = [], False
    expect("tools: --json 能跑并列出 ffmpeg / REAPER / audio-separator", ok and {"ffmpeg", "REAPER", "audio-separator"} <= set(names))


def test_chords_cut(tmp: Path) -> None:
    wav = tmp / "进行 C G Am F.wav"
    truth = synth_progression(wav, ["C", "G", "Am", "F"], bpm=96.0, repeats=3)
    out = tmp / "chords"
    rc, log = call("chords", [wav, "--bpm", "96", "--engine", "own", "--out", out, "--harmony-plan", tmp / "plan.yaml"])  # 点名 own：上面的门槛是拿它量的，默认已经改成 both
    expect("chords: 合成进行 rc=0", rc == 0, f"rc={rc}")
    cj = out / "chords.json"
    if not cj.is_file():
        expect("chords: 写出 chords.json", False)
        return
    data = json.loads(cj.read_text(encoding="utf-8"))
    beat = 60.0 / 96
    root_ok = exact_ok = n = 0
    for (a, b, name) in truth:
        t = a + beat / 2
        while t < b:
            s = chord_at(data["segments"], t)
            n += 1
            if s and s.get("root") is not None:
                want_root = NOTE[name.rstrip("m")]
                if NOTE.get(s["root"], -1) == want_root:
                    root_ok += 1
                    want_q = "min" if name.endswith("m") else "maj"
                    if s.get("quality") == want_q:
                        exact_ok += 1
            t += beat
    ra, ea = root_ok / max(n, 1), exact_ok / max(n, 1)
    expect(f"chords: 逐拍根音正确率 ≥ {ROOT_ACC_MIN}", ra >= ROOT_ACC_MIN, f"{ra:.3f}")
    expect(f"chords: 逐拍完全正确率 ≥ {EXACT_ACC_MIN}", ea >= EXACT_ACC_MIN, f"{ea:.3f}")
    expect("chords: 出 chords.txt 且第一行写“只能当提示”", (out / "chords.txt").is_file()
           and "提示" in (out / "chords.txt").read_text(encoding="utf-8").splitlines()[0])
    expect("chords: 出 chords.mid", (out / "chords.mid").is_file() and (out / "chords.mid").read_bytes()[:4] == b"MThd")
    plan = tmp / "plan.yaml"
    expect("chords: 出和声计划草稿（2026-11-24 起不带版权提醒）", plan.is_file() and "第三方" not in plan.read_text(encoding="utf-8"))

    # cut 按秒
    o1 = tmp / "cut" / "a.wav"
    rc, _ = call("cut_audio", [wav, "--out", o1, "--start", "1.0", "--end", "0:03.5"])
    d = sf.info(str(o1)).duration if o1.is_file() else -1
    expect("cut: --start/--end 时长约 2.5 s", rc == 0 and abs(d - 2.5) < 0.005, f"rc={rc} {d:.4f}s")
    # cut 按和弦
    o2 = tmp / "cut" / "Am"
    rc, _ = call("cut_audio", [wav, "--out", o2, "--chord", "Am", "--chords", cj, "--all"])
    n_am = len(list(o2.glob("*.wav"))) if o2.is_dir() else 0
    expect("cut: --chord Am --all 导出 3 段", rc == 0 and n_am == 3, f"rc={rc} n={n_am}")
    # cut 循环
    o3 = tmp / "cut" / "loop.wav"
    rc, _ = call("cut_audio", [wav, "--out", o3, "--start", "0", "--end", "2.5", "--loop", "3"])
    d = sf.info(str(o3)).duration if o3.is_file() else -1
    expect("cut: --loop 3 长度是 3 倍", rc == 0 and abs(d - 7.5) < 0.01, f"rc={rc} {d:.4f}s")
    # cut 没有定位方式
    rc, _ = call("cut_audio", [wav, "--out", tmp / "cut" / "x.wav"])
    expect("cut: 不给定位方式时 rc=2", rc == 2, f"rc={rc}")

    # 起音切片；源目录里放一份带旧字段 source_rights 的上游 manifest，读取时应直接忽略
    tp = tmp / "切片 素材"
    tp.mkdir()
    src = tp / "song_drums.wav"
    hits = synth_drums(src)
    (tp / "separation.json").write_text(json.dumps({"tool": "sp.py separate", "source_rights": "third-party",
                                                    "outputs": [{"name": src.name, "file": str(src)}]}), encoding="utf-8")
    o4 = tmp / "slices"
    rc, _ = call("cut_audio", [src, "--out", o4, "--slices", "onset"])
    sj = o4 / "slices.json"
    info = json.loads(sj.read_text(encoding="utf-8")) if sj.is_file() else {}
    ns = len(info.get("slices", []))
    expect("cut: --slices 切出的单发数接近击打数", rc == 0 and abs(ns - hits) <= 1, f"rc={rc} {ns}/{hits}")


def test_stretch(tmp: Path) -> None:
    src = tmp / "tone.wav"
    sf.write(src, np.stack([tone([220.0], 4.0)] * 2, 1), SR, subtype="PCM_24")
    o = tmp / "st" / "r125.wav"
    rc, _ = call("stretch", [src, "--out", o, "--ratio", "1.25"])
    d = sf.info(str(o)).duration if o.is_file() else -1
    expect("stretch: --ratio 1.25 时长 3.2 s", rc == 0 and abs(d - 3.2) < 0.02, f"rc={rc} {d:.4f}s")
    o2 = tmp / "st" / "up3.wav"
    rc, _ = call("stretch", [src, "--out", o2, "--semitones", "3"])
    ok = False
    if rc == 0 and o2.is_file():
        y, sr = sf.read(str(o2))
        y = y.mean(1) if y.ndim > 1 else y
        spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
        f0 = np.fft.rfftfreq(len(y), 1 / sr)[np.argmax(spec[: int(400 * len(y) / sr)])]
        want = 220.0 * 2 ** (3 / 12)
        ok = abs(12 * np.log2(f0 / want)) < 0.15 and sr == SR
    expect("stretch: --semitones 3 音高对、采样率不变", ok)
    rc, _ = call("stretch", [src, "--out", tmp / "st" / "none.wav"])
    expect("stretch: 什么都不改时 rc=2", rc == 2, f"rc={rc}")


def test_session(tmp: Path, with_reaper: bool) -> None:
    d = tmp / "工程 素材"
    d.mkdir()
    sf.write(d / "song_drums.wav", 0.2 * np.random.default_rng(1).standard_normal((SR * 3, 2)), SR)
    sf.write(d / "song_bass.wav", np.stack([tone([55.0], 4.0)] * 2, 1), SR)
    sf.write(d / "song_vocals.wav", tone([330.0], 2.0, sr=44100), 44100)
    write_min_midi(d / "chords.mid")
    rpp = tmp / "proj" / "test.rpp"
    argv = ["--out", rpp, "--from", d, "--bpm", "120"] + (["--render"] if with_reaper else [])
    rc, log = call("session_build", argv)
    text = rpp.read_text(encoding="utf-8", errors="replace") if rpp.is_file() else ""
    expect("session: 生成 .rpp", rc == 0 and text.startswith("<REAPER_PROJECT"), f"rc={rc}")
    expect("session: 3 条音频轨 + 1 条 MIDI 轨", text.count("<TRACK") == 4, f"tracks={text.count('<TRACK')}")
    expect("session: 采样率不同的文件不重采样（44.1k 原样引用）", "song_vocals.wav" in text)
    sj = next(iter(rpp.parent.glob("*session.json")), None)
    expect("session: 写 session.json", sj is not None)
    if with_reaper:
        wav = next(iter(rpp.parent.glob("*_render.wav")), None)
        dur = sf.info(str(wav)).duration if wav else -1
        expect("session: REAPER 渲染出最长轨的时长", wav is not None and abs(dur - 4.0) < 0.1, f"{dur:.3f}s")


def test_prep_midi(tmp: Path) -> None:
    src = tmp / "prep_src.wav"
    sf.write(src, np.stack([tone([262.0], 3.0)] * 2, 1), SR, subtype="PCM_24")
    o = tmp / "prep out"
    rc, _ = call("suno_prep", [src, "--for", "cover", "--out", o])
    expect("suno-prep: 出上传文件和操作卡", rc == 0 and (o / "upload-card.md").is_file(), f"rc={rc}")
    rc, help_text = call("suno_prep", ["--help"])
    bad = [w for w in ("semitone", "--pitch", "noise", "tempo", "invert") if w in help_text.lower()]
    expect("suno-prep: 没有变调、加噪、变速、反相这类选项", not bad, str(bad))

    os.environ["SUNO_STUDIO_BP_PYTHON"] = str(tmp / "no-such-env" / "python.exe")
    try:
        rc, _ = call("audio_to_midi", [src, "--out", tmp / "a2m"])
    finally:
        os.environ.pop("SUNO_STUDIO_BP_PYTHON", None)
    expect("audio2midi: 缺 basic-pitch 环境时 rc=3", rc == 3, f"rc={rc}")

    mid = tmp / "c.mid"
    write_min_midi(mid)
    wav = tmp / "render.wav"
    rc, _ = call("audio_to_midi", [mid, "--out", wav, "--engine", "sketch"], func="render_main")
    ok = False
    if rc == 0 and wav.is_file():
        y, _ = sf.read(str(wav))
        ok = float(np.sqrt(np.mean(np.square(y)))) > 1e-3
    expect("render-midi: 示意音色渲染出非静音 WAV", ok, f"rc={rc}")


def test_separate(tmp: Path) -> None:
    src = tmp / "sep.wav"
    sf.write(src, np.stack([tone([262.0], 1.0)] * 2, 1), SR)
    empty = tmp / "no-models"
    empty.mkdir()
    os.environ["SUNO_STUDIO_SEP_MODELS"] = str(empty)
    try:
        rc, out = call("separate", [src, "--out", tmp / "sep-out", "--mode", "6stem"])
    finally:
        os.environ.pop("SUNO_STUDIO_SEP_MODELS", None)
    # 有分离环境时缺模型是 3；发版检查把 SUNO_ROOT 指向临时目录，连分离环境都没有，是 4。两种都不能自动下载。
    expect("separate: 缺模型（3）或缺分离环境（4）时停下、不自动下载", rc in (3, 4) and not (empty / "htdemucs_6s.yaml").exists(),
           f"rc={rc}")


def _music(n: int, sr: int, seed: int = 11) -> np.ndarray:
    """像音乐的底子：低频多、高频少的噪声，几个长音，每 0.47 秒一下鼓。高频的量照真的分轨配（三阶差分的中位数约 0.003）。"""
    rng = np.random.default_rng(seed)
    f = np.fft.rfftfreq(n, 1 / sr)
    x = np.stack([np.fft.irfft(np.fft.rfft(rng.standard_normal(n)) / np.maximum(f, 40.0) ** 1.5, n) for _ in range(2)], 1)
    x *= 0.05 / np.sqrt(np.mean(x ** 2))
    t = np.arange(n) / sr
    x += 0.05 * sum(np.sin(2 * np.pi * h * t) for h in (110.0, 220.5, 331.0))[:, None]
    k = int(0.05 * sr)
    hit = (rng.standard_normal(k) * np.exp(-np.arange(k) / (0.008 * sr)))[:, None] * 0.08
    for i in range(int(0.31 * sr), n - k, int(0.47 * sr)):
        x[i:i + k] += hit
    return x


def _chunked(x: np.ndarray, size: int, overlap: int, window: np.ndarray) -> np.ndarray:
    """照分离模型的做法拼：每块单独算（各有一点偏差），乘窗，相加，除以窗的和。"""
    rng, n = np.random.default_rng(5), x.shape[0]
    y, w = np.zeros_like(x), np.zeros((n, 1))
    starts = [i for i in range(0, n, size // overlap) if i + size <= n]
    for i in starts if starts[-1] + size == n else [*starts, n - size]:
        g, d = 1 + rng.uniform(-0.05, 0.05), rng.uniform(-0.02, 0.02)
        y[i:i + size] += (x[i:i + size] * g + d) * window[:, None]
        w[i:i + size] += window[:, None]
    return y / np.maximum(w, 1e-10)


def test_seams(tmp: Path) -> None:
    import separate as sp

    sr, size = 44100, sp.MELBAND_CHUNK
    n = 6 * size
    x, seams = _music(n, sr), sp.melband_seams(n)
    expect("接缝: 分块边界每 5.5 秒一处，11 秒一条的也在里面", size == 485100 and seams == [size // 2 * k for k in range(1, 12)] and sp.melband_seams(n + 1000)[-3:] == [n - size + 1000, n - size // 2, n] and sp.melband_seams(size) == [], str(seams[:3]))
    k = np.arange(size)
    hann, hamming = 0.5 - 0.5 * np.cos(2 * np.pi * k / size) + 1e-5, 0.54 - 0.46 * np.cos(2 * np.pi * k / (size - 1))
    hard = sp.seam_check(_chunked(x, size, 1, np.ones(size)), sr, seams, x)
    expect("接缝: 每 11 秒一条台阶，要报，位置也对", hard["seam"] is True and 3 <= hard["steps"] <= 5 and all(abs(v / 11 - round(v / 11)) < 0.01 for v in hard["at_s"]), str(hard))
    old = sp.seam_check(_chunked(x, size, 2, hamming), sr, seams, x)
    expect("接缝: 只加重叠、还用老窗，要报", old["seam"] is True, str(old))
    for name, y in (("重叠两份加新窗", _chunked(x, size, 2, hann)), ("没有分块的原声", x)):
        r = sp.seam_check(y, sr, seams, x)
        expect(f"接缝: {name}，不报", r["seam"] is False and r["steps"] == 0 and r["seams"] == 11, str(r))
    beat = x.copy()
    for i in seams:                                                  # 120 BPM：鼓点正好压在边界上，原曲里就有
        beat[i:i + 200] += 0.6 * np.exp(-np.arange(200) / 40)[:, None]
    expect("接缝: 鼓点正好落在边界上，原曲里也有，不报；不给原曲就分不出来", sp.seam_check(beat, sr, seams, beat)["seam"] is False and sp.seam_check(beat, sr, seams)["seam"] is True)
    still, sung = np.full((n, 2), 0.2), 0.05 * np.sin(2 * np.pi * 110 * np.arange(n) / sr)[:, None].repeat(2, axis=1)
    for j, i in enumerate(seams):                                    # 原曲在这些地方一动不动，台阶只能是分轨自己的
        sung[i:] += 0.01 * (-1) ** j
    expect("接缝: 原曲一动不动的地方有台阶，要报", all(sp.seam_check(sung, sr, seams, o)["seam"] is True for o in (still, still * 0)))
    expect("接缝: 边界太少或者没声音，不下结论", sp.seam_check(x[:size * 2], sr, sp.melband_seams(size * 2), x)["seam"] is None and sp.seam_check(np.zeros((n, 2)), sr, seams)["seam"] is None)


def test_speed(tmp: Path) -> None:
    """预计时间分显卡和 CPU；超时一律按 CPU 留足。"""
    import separate as sp
    import studio_tools as st

    keep, p = st.sep_python_best, st.studio_paths()
    say, limit = {}, {}
    try:
        for k in ("sep_gpu_python", "sep_python"):
            st.sep_python_best = lambda k=k: p[k]
            say[k], limit[k] = sp.estimate_text("full", 200.0), sp.default_timeout("vocals", 200.0)
    finally:
        st.sep_python_best = keep
    lo, hi = (sum(sp.SPEED_GPU[k][i] for k in ("vocals", "6stem")) * 200 / 60 for i in (0, 1))
    expect("separate: 有显卡环境时按显卡的实测报时间", say["sep_gpu_python"].startswith(f"预计 {lo:.1f}–{hi:.1f} 分钟") and "RTX 5080" in say["sep_gpu_python"] and "RTX" not in say["sep_python"] and say["sep_python"] != say["sep_gpu_python"], str(say))
    expect("separate: 超时不跟着显卡变短，至少是 CPU 慢的那头的 3 倍", limit["sep_gpu_python"] == limit["sep_python"] >= sp.SPEED["vocals"][1] * 200 * 3, str(limit))


def test_restart(tmp: Path) -> None:
    """分离进程刚启动就被 OpenMP 的错退掉时再起一次；别的错不重来；平时不关核心绑定（关了 CPU 上会慢）。"""
    import separate as sp
    import studio_tools as st

    keep, envs = (st.run_external, sp.sep_base_cmd), []

    def go(error: str | None) -> tuple:
        def fake(cmd, log_path=None, timeout=None, cwd=None, env=None):
            envs.append(env)
            if error and len(envs) == 1:  # 只有第一次出错
                raise RuntimeError(error)

        envs.clear()
        st.run_external = fake
        try:
            sp.run_stage("x", "m", tmp / "a.wav", tmp / "stage", SR, {}, tmp / "x.log", 10)
            said = "ok"
        except RuntimeError as e:
            said = str(e)
        return said, list(envs)

    sp.sep_base_cmd = lambda: ["fake"]
    try:
        got = [go(e) for e in (None, "外部工具失败（3）：python\nOMP: Error #135: Cannot set thread affinity mask.", "CUDA out of memory")]
        crash = [go(f"外部工具失败（{n}）：python") for n in (3221227274, -11, 1)]
    finally:
        st.run_external, sp.sep_base_cmd = keep
    expect("separate: 刚启动就被 OpenMP 退掉，关掉核心绑定再起一次；平时不关，别的错不重来",
           got == [("ok", [None]), ("ok", [None, {"KMP_AFFINITY": "disabled"}]), ("CUDA out of memory", [None])], str(got))
    expect("separate: 进程崩溃（0xC… 或者被信号杀掉）原样再起一次，普通报错不重来",
           crash == [("ok", [None, None]), ("ok", [None, None]), ("外部工具失败（1）：python", [None])], str(crash))


def _wav_with_comment(path: Path, x: np.ndarray, text: str) -> None:
    sf.write(path, x, SR, subtype="PCM_16")
    b = text.encode("ascii") + b"\0"
    b += b"\0" * (len(b) % 2)
    body = b"INFO" + b"ICMT" + len(b).to_bytes(4, "little") + b
    raw = path.read_bytes() + b"LIST" + len(body).to_bytes(4, "little") + body
    path.write_bytes(raw[:4] + (len(raw) - 8).to_bytes(4, "little") + raw[8:])


def test_stem_license(tmp: Path) -> None:
    """separate 写许可 → ingest 带来源 → deliver 提醒。分离用假的外部命令，不跑模型。"""
    import common
    import deliver as dl
    import selftest_master2 as m2
    import separate as sp
    import studio_tools as st

    # 版本
    says = {v: sp.old_window_note(v) for v in ("0.48", "0.49.1", "0.49.2", "0.50.0", "1.0", None)}
    expect("separate: 低于 0.49.2 提醒会留接缝，够新不提醒，认不出也说一声", all("台阶" in (says[v] or "") for v in ("0.48", "0.49.1", None)) and not any(says[v] for v in ("0.49.2", "0.50.0", "1.0")), str(says))

    # 登记
    need = {"yes", "no", "unknown"}
    expect("许可: 每个分离模型都写了代码许可、权重许可、能不能进成品、网址", all(m["release_ok"] in need and m["code_license"] and m["weights_license"] and all(u.startswith("https://") for u in m["license_urls"]) and m["sha256"] for m in st.SEP_MODELS.values()))
    expect("许可: MelBand、SubRoformer 能进成品，两个 Demucs 不能", {k: m["release_ok"] for k, m in st.SEP_MODELS.items()} == {"vocals": "yes", "6stem": "no", "4stem": "no", "4stem-sub": "yes"})

    models = tmp / "sep-models"
    models.mkdir()
    ckpt = models / "vocals_mel_band_roformer.ckpt"
    ckpt.write_bytes(b"weights")
    cmds = []

    def fake(cmd, log_path=None, timeout=None, cwd=None, env=None):
        cmds.append([str(c) for c in cmd])
        x, sr = sf.read(cmd[1], always_2d=True)
        names = json.loads(cmd[cmd.index("--custom_output_names") + 1])
        parts = sorted(set(names.values()))
        for i, t in enumerate(parts):
            sf.write(Path(cwd) / f"{t}.wav", x / len(parts) * (1 + 0.001 * i), sr, subtype="FLOAT")
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        Path(log_path).write_text("Separator version 0.49.2", encoding="utf-8")

    keep = (sp.sep_base_cmd, sp.installed_version, st.sep_model_ready, st.run_external, st.SEP_MODELS["vocals"]["sha256"])
    sp.sep_base_cmd, sp.installed_version = lambda: ["fake"], lambda: "0.49.2"
    st.sep_model_ready, st.run_external = lambda k: (True, ""), fake
    st.SEP_MODELS["vocals"]["sha256"] = {ckpt.name: common.sha256_file(ckpt)}
    os.environ["SUNO_STUDIO_SEP_MODELS"] = str(models)
    try:
        proj = m2.make_project(tmp / "deliver-demucs")
        take = proj / "inbox" / "take.wav"
        out = proj / "inbox" / "take stems"
        rc, log = call("separate", [take, "--out", out, "--mode", "full", "--sep-rate", "source"])
        rep, man = (json.loads((out / f).read_text(encoding="utf-8")) if (out / f).is_file() else {} for f in ("separation.json", "manifest.json"))
        mel, dem = cmds[:1], cmds[1:]
        flag = lambda c: c[c.index("--mdxc_overlap") + 1] if "--mdxc_overlap" in c else None  # noqa: E731
        expect("separate: MelBand 重叠 2 份，Demucs 不加这个参数", rc == 0 and [flag(c) for c in mel] == ["2"] and [flag(c) for c in dem] == [None], f"rc={rc} {[flag(c) for c in cmds]}")
        eng = rep.get("engine", {})
        expect("separation.json: 记了 audio-separator 版本和重叠份数，manifest 同一份", eng.get("audio_separator") == "0.49.2" and any("--mdxc_overlap 2" in f for f in eng.get("flags", [])) and man.get("engine") == eng, str(eng))
        ok = {t: v.get("release_ok") for t, v in rep.get("tracks", {}).items()}
        expect("separation.json: 人声、伴奏能进成品，Demucs 分的五件不能，写了依据", ok == {**dict.fromkeys(("vocals", "instrumental"), "yes"), **dict.fromkeys(("drums", "bass", "guitar", "piano", "other", "residual_vocals"), "no")}
               and "327" in str(rep["licenses"]["htdemucs_6s.yaml"]["license_urls"]) and any("不能进要发行的成品" in n for n in rep["notes"]), str(ok))
        expect("separation.json: 每条轨的 sha256 和文件一致", all(common.sha256_file(o["file"]) == o["sha256"] == rep["tracks"][o["track"]]["sha256"] for o in man["outputs"]))
        ckpt.write_bytes(b"another model")
        expect("许可: 权重不是登记时那份，就改成不知道", st.sep_license("vocals")["release_ok"] == "unknown" and st.sep_license("6stem")["release_ok"] == "no")
    finally:
        sp.sep_base_cmd, sp.installed_version, st.sep_model_ready, st.run_external, st.SEP_MODELS["vocals"]["sha256"] = keep
        os.environ.pop("SUNO_STUDIO_SEP_MODELS", None)

    # 导入：对上 sha256 才认；改过一个样本的、说不清来历的写不知道
    import ingest_audio as ing
    x, _ = common.read_audio(take)
    common.write_wav(out / "take_strings.wav", x * 0.1, SR, "PCM_24")          # 不是 separate 写的，混在同一个文件夹里
    y, _ = common.read_audio(out / "take_guitar.wav")
    y[1000] += 0.01
    common.write_wav(out / "take_guitar.wav", y, SR, "PCM_24")                  # 分完以后被改过
    _wav_with_comment(out / "take_synth.wav", x[:, :2] * 0.1, "made with suno; id=x")
    spec = ing.ingest(proj)
    src = {r["role"]: r.get("stem_origin") or {} for r in spec["files"]}
    expect("ingest: 本机分的轨记下模型和许可（按 sha256 对）", src["drums"].get("release_ok") == "no" and "htdemucs_6s.yaml" in src["drums"]["models"] and src["lead_vocals"].get("release_ok") == "yes" and src["drums"]["record"].endswith("take stems/manifest.json"), str(src.get("drums")))
    expect("ingest: 对不上的写不知道，不看文件名猜；Suno 官方下载认得出来；整曲不写", src["guitar"] == src["strings"] == {"from": "不知道"} and src["synth"] == {"from": "Suno 官方下载"} and src["mix"] == {}, str({k: src[k] for k in ("guitar", "strings", "synth", "mix")}))

    # 交付
    common.write_json(proj / "06_mix" / "stems-report.json", {"instrumental_source": "stems", "all_stems_sha256": {p.stem: common.sha256_file(p) for p in (proj / "05_stems").glob("*.wav")}})
    rep = m2.quiet(dl.deliver, proj, groups=("lyrics",), log=lambda *_: None)
    tip = [p for p in rep["problems"] if "不能进要发行的成品" in p]
    md = (proj / rep["release_dir"] / "delivery-manifest.md").read_text(encoding="utf-8")
    expect("deliver: Demucs 分的轨提醒一条，说清哪几条、为什么、怎么换，写进清单", len(tip) == 1 and all(w in tip[0] for w in ("鼓", "贝斯", "键盘", "Demucs", "科研", "issues/327", "官方分轨", "伴奏", "分轨包", "主版本是整曲做的")) and not any(w in tip[0] for w in ("主唱", "吉他", "弦乐", "合成器")) and tip[0] in md, str(tip))
    expect("deliver: 只提醒，不拦（没有失败项）", not rep["failed"] and {r["role"]: r.get("release_ok") for r in rep["stem_origin"]}["drums"] == "no")
    pj = common.read_json(proj / "project.json")
    common.write_json(proj / "project.json", {**pj, "post_promoted": {"version": "post"}})
    import stem_origin
    expect("deliver: 主版本换成重混版以后，提醒里写主版本也用到了", "主版本（选的是重混版）" in (stem_origin.delivery_check(proj, dl.originals(proj))[1] or ""))

    clean = m2.make_project(tmp / "deliver-suno")
    v, _ = common.read_audio(clean / "05_stems" / "lead_vocals.wav")
    for role in ("lead_vocals", "drums", "bass"):
        _wav_with_comment(clean / "05_stems" / f"{role}.wav", v, "made with suno; created=2026-12-28T00:00:00Z; id=x")
    common.write_wav(clean / "05_stems" / "keyboard.wav", v * 0.5, SR, "PCM_24")  # 来历不明的也不乱提醒
    (clean / "04_takes" / "audition").mkdir()
    shutil.copytree(out, clean / "04_takes" / "audition" / "sep-take")             # 试听时分过一遍，但没有用进来
    r2 = m2.quiet(dl.deliver, clean, groups=("lyrics",), log=lambda *_: None)
    expect("deliver: 用 Suno 官方分轨的项目没有这条提醒，来历不明的只记不知道", not [p for p in r2["problems"] if "不能进要发行" in p] and {r["role"]: r["from"] for r in r2["stem_origin"]} == {"lead_vocals": "Suno 官方下载", "drums": "Suno 官方下载", "bass": "Suno 官方下载", "keyboard": "不知道"}, str(r2["stem_origin"]))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    with_reaper = "--with-reaper" in argv
    tmp = Path(tempfile.mkdtemp(prefix="sp-studio-selftest-"))
    try:
        for fn in (test_tools, test_chords_cut, test_stretch, test_prep_midi, test_separate, test_seams, test_speed, test_restart, test_stem_license):  # 后四个
            try:
                fn(tmp)
            except Exception as e:  # noqa: BLE001
                expect(f"{fn.__name__} 没有抛异常", False, repr(e)[:300])
        import selftest_engines

        for fn in selftest_engines.TESTS:
            try:
                fn(tmp, expect, call, lambda name, why: print(f"[SKIP] {name}  {why}"))
            except Exception as e:  # noqa: BLE001
                expect(f"{fn.__name__} 没有抛异常", False, repr(e)[:300])
        try:
            test_session(tmp, with_reaper)
        except Exception as e:  # noqa: BLE001
            expect("test_session 没有抛异常", False, repr(e)[:300])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(RESULTS)
    print(f"\n本地工作室自测: {passed}/{len(RESULTS)} 通过")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
