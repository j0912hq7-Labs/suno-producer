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
    rc, log = call("chords", [wav, "--bpm", "96", "--out", out, "--harmony-plan", tmp / "plan.yaml"])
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


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    with_reaper = "--with-reaper" in argv
    tmp = Path(tempfile.mkdtemp(prefix="sp-studio-selftest-"))
    try:
        for fn in (test_tools, test_chords_cut, test_stretch, test_prep_midi, test_separate):
            try:
                fn(tmp)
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
