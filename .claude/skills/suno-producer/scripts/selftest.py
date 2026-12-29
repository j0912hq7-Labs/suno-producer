"""End-to-end self-test with SYNTHETIC audio (no Suno involved). Proves the local pipeline runs and the numbers are right."""
from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

from common import read_json, write_wav

SR = 44100
BPM = 120.0


def tone(f, t, phase=0.0):
    return np.sin(2 * np.pi * f * t + phase)


def make_stems(seconds: float = 125.0) -> dict[str, np.ndarray]:
    n = int(SR * seconds)
    t = np.arange(n) / SR
    beat = 60.0 / BPM
    phase_in_beat = (t % beat) / beat
    # drums: kick on every beat, hat on offbeats (noise bursts)
    kick_env = np.exp(-phase_in_beat * beat * 28)
    kick = tone(55 + 60 * np.exp(-phase_in_beat * beat * 40), t) * kick_env
    rng = np.random.default_rng(1)
    hat_env = np.exp(-(((t + beat / 2) % beat) / beat) * beat * 90)
    hat = rng.standard_normal(n) * hat_env * 0.15
    drums = np.stack([kick * 0.9 + hat, kick * 0.9 + hat * 0.8], axis=1)
    bass = tone(55, t) * (0.6 + 0.4 * np.cos(2 * np.pi * t / beat))
    bass = np.stack([bass, bass], axis=1) * 0.5
    bar = beat * 4
    chord_env = 0.5 + 0.5 * np.sin(np.pi * ((t % bar) / bar))
    chord = (tone(261.6, t) + tone(329.6, t) + tone(392.0, t)) / 3 * chord_env
    keys = np.stack([chord * 0.5, np.roll(chord, 6) * 0.5], axis=1)  # mild L/R offset; 60 samples is near anti-phase at 330-390 Hz and (correctly) trips the mono-fold veto
    phrase = ((t % (bar * 2)) < bar * 1.5).astype(float)
    vib = 1 + 0.01 * tone(5.5, t)
    vocal = (tone(440 * vib, t) + 0.3 * tone(880 * vib, t)) / 1.3 * phrase * 0.4
    lead = np.stack([vocal, vocal], axis=1)
    back = np.stack([tone(550, t) * phrase * 0.15, tone(660, t) * phrase * 0.15], axis=1)
    strings = np.stack([tone(196, t) * 0.1, tone(246.9, t) * 0.1], axis=1)
    fx = np.zeros((n, 2))
    return {
        "0 Lead Vocals": lead, "1 Backing Vocals": back, "2 Drums": drums, "3 Bass": bass,
        "5 Keyboard": keys, "6 Strings": strings, "11 FX": fx,
    }


def wav(path: Path, hz: float, seconds: float = 2.0, amp: float = 0.2, sr: int = SR) -> None:
    t = np.arange(int(sr * seconds)) / sr
    x = (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)
    write_wav(path, np.stack([x, x], axis=1), sr, "PCM_24")


def tone_share(path: Path, hz: float, bw: float = 15.0) -> float:
    from common import read_audio

    x, sr = read_audio(path)
    m = x.mean(axis=1)
    spec = np.abs(np.fft.rfft(m)) ** 2
    f = np.fft.rfftfreq(len(m), 1 / sr)
    return float(spec[(f > hz - bw) & (f < hz + bw)].sum() / max(spec.sum(), 1e-12))


@contextlib.contextmanager
def old_matchering_only():
    keep = os.environ.get("SUNO_STUDIO_MG_PYTHON")
    os.environ["SUNO_STUDIO_MG_PYTHON"] = str(Path(tempfile.gettempdir()) / "suno-no-such-env" / "python.exe")
    try:
        yield
    finally:
        os.environ.pop("SUNO_STUDIO_MG_PYTHON", None) if keep is None else os.environ.__setitem__("SUNO_STUDIO_MG_PYTHON", keep)


def clear_dir(d: Path) -> None:
    for f in d.rglob("*"):
        if f.is_file():
            f.unlink()


def regression(expect, tmp: Path) -> None:
    """One check per confirmed finding of the 2026-11-05 adversarial review (see references/workflow.md)."""
    import char_budget
    import finish
    import ingest_audio
    import new_project
    import pack_project
    import qc_gate
    import stems_build
    from common import DEFAULT_QC, read_audio, read_json, write_json
    from ingest_audio import classify_name

    # --- classification (pure function)
    inbox = Path("X:/proj/inbox")
    table = {
        "0 Lead Vocals.wav": "lead_vocals", "1 Backing Vocals.wav": "backing_vocals", "2 Drums.wav": "drums", "3 Bass.wav": "bass",
        "4 Guitar.wav": "guitar", "5 Keyboard.wav": "keyboard", "6 Strings.wav": "strings", "7 Brass.wav": "brass",
        "8 Woodwinds.wav": "woodwinds", "9 Percussion.wav": "percussion", "10 Synth.wav": "synth", "11 FX.wav": "fx",
        "Song (Vocals).wav": "lead_vocals", "Song (Instrumental).wav": "instrumental", "Song - Drums.wav": "drums",
        "夜航 (人声).wav": "lead_vocals", "夜航（伴奏）.wav": "instrumental", "3 Lead Guitar.wav": "guitar", "5 Lead Synth.wav": "synth",
    }
    wrong = {n: classify_name(inbox / n, inbox, {})[0] for n, r in table.items() if classify_name(inbox / n, inbox, {})[0] != r}
    expect("分类: 常见命名全部识别正确（含中文、全角括号、Lead Guitar/Synth）", not wrong, str(wrong))
    sinbox = Path("X:/Solar System stems/inbox")
    bad_titles = [n for n in ("Solar System.wav", "Song (Piano Version).wav", "Bass Line Blues.wav", "Other Side.wav", "Lead Me Home.wav")
                  if classify_name(sinbox / n, sinbox, {})[0] is not None]
    expect("分类: 歌名/项目文件夹里的词不会变成分轨", not bad_titles, str(bad_titles))
    sep = {"老歌_vocals": "lead_vocals", "老歌_drums": "drums", "My_Song_bass": "bass", "老歌_instrumental": "instrumental", "老歌_backing_vocals": "backing_vocals", "老歌_guitar": "guitar", "老歌_piano": "keyboard"}
    got = {n: classify_name(inbox / "老歌 stems" / f"{n}.wav", inbox, {})[0] for n in sep}
    expect("分类: sp.py separate 的 <歌名>_<轨> 放进 stems 文件夹就认得", got == sep, str({n: r for n, r in got.items() if r != sep[n]}))

    # --- role collision blocks, --assign resolves and is remembered, vocals never leak into the instrumental
    p1 = new_project.create_project("reg-collide", None, "B", tmp)
    ib = p1 / "inbox"
    for name, hz in (("0 Lead Vocals.wav", 440), ("Song (Vocals).wav", 660), ("3 Bass.wav", 110), ("2 Drums.wav", 200), ("Song.wav", 300)):
        wav(ib / name, hz)
    spec = ingest_audio.ingest(p1)
    expect("撞车: 同角色两个文件被阻断", bool(spec["blocking"]), str(spec["blocking"]))
    expect("撞车: 05_stems 里没有 lead_vocals_N 残留", not list((p1 / "05_stems").glob("lead_vocals*")), "")
    spec = ingest_audio.ingest(p1, assign={"Song (Vocals).wav": "backing_vocals"})
    expect("撞车: --assign 后解除阻断", not spec["blocking"], str(spec["blocking"]))
    stems_build.build(p1)
    inst, aca = p1 / "06_mix" / "instrumental.wav", p1 / "06_mix" / "acapella.wav"
    leak = max(tone_share(inst, 440), tone_share(inst, 660))
    expect("撞车: 人声不会漏进伴奏", leak < 0.01, f"{leak:.4f}")
    expect("撞车: 清唱同时含主唱与和声", tone_share(aca, 440) > 0.2 and tone_share(aca, 660) > 0.2, f"{tone_share(aca, 440):.2f}/{tone_share(aca, 660):.2f}")
    arc_before = len(list((p1 / "_archive").glob("*"))) if (p1 / "_archive").exists() else 0
    spec = ingest_audio.ingest(p1)  # no --assign this time: the override must be remembered
    arc_after = len(list((p1 / "_archive").glob("*"))) if (p1 / "_archive").exists() else 0
    expect("撞车: 覆盖设置被记住（再次 ingest 不再阻断）", not spec["blocking"] and read_json(p1 / "project.json")["role_overrides"] == {"Song (Vocals).wav": "backing_vocals"}, "")
    expect("重跑: 内容相同的重复 ingest 幂等（不产生归档）", arc_after == arc_before, f"{arc_before}->{arc_after}")
    try:
        ingest_audio.ingest(p1, assign={"Song.wav": "choir"})
        ok = False
    except SystemExit:
        ok = True
    expect("--assign: 无效角色被拒绝", ok, "")

    # --- same-name full mixes from different folders must both survive
    p5 = new_project.create_project("reg-dup", None, "B", tmp)
    wav(p5 / "inbox" / "take1" / "月光.wav", 220)
    wav(p5 / "inbox" / "take2" / "月光.wav", 330)
    spec = ingest_audio.ingest(p5)
    names = sorted(f.name for f in (p5 / "04_takes").glob("*.wav"))
    expect("同名整曲: 两个都保留（后者改名并提示）", len(names) == 2 and any("同名整曲" in f for f in spec["flags"]), str(names))

    # --- re-running finish on the same project with the next song must not inherit anything
    p3 = new_project.create_project("reg-rerun", None, "B", tmp)
    ib = p3 / "inbox"
    for name, hz in (("Song A.wav", 300), ("0 Lead Vocals.wav", 440), ("1 Backing Vocals.wav", 550), ("3 Bass.wav", 110), ("2 Drums.wav", 200)):
        wav(ib / name, hz, 6.0)
    finish.finish(p3, None, None, None, None)
    clear_dir(ib)
    for name, hz in (("Song B.wav", 500), ("0 Lead Vocals.wav", 660), ("3 Bass.wav", 130), ("2 Drums.wav", 240)):
        wav(ib / name, hz, 6.0)
    finish.finish(p3, None, None, None, None)
    D = p3 / "08_delivery"
    expect("重跑: 上一轮的备份声部不会留在 05_stems", not (p3 / "05_stems" / "backing_vocals.wav").exists(), "")
    expect("重跑: 上一轮的输出被归档而不是覆盖", (p3 / "_archive").exists(), "")
    expect("重跑: 交付的 04_stems 里没有上一轮的和声", not (D / "04_stems" / "backing_vocals.wav").exists(), "")
    di = D / "02_instrumental" / "reg-rerun_instrumental_master_24bit.wav"
    da = D / "03_vocals" / "acapella_sum_24bit.wav"
    expect("重跑: 伴奏来自新一轮（130/240 Hz 有，110/200 Hz 无）", di.exists() and tone_share(di, 130) > 0.05 and tone_share(di, 110) < 0.01 and tone_share(di, 200) < 0.01, "")
    expect("重跑: 清唱来自新一轮（660 Hz 有，440/550 Hz 无）", da.exists() and tone_share(da, 660) > 0.2 and tone_share(da, 440) < 0.01 and tone_share(da, 550) < 0.01, "")
    pj = read_json(p3 / "project.json")
    expect("重跑: finish 不再自动写 selected_take", pj.get("selected_take") is None, str(pj.get("selected_take")))
    pj["selected_take"] = "Song A.wav"
    write_json(p3 / "project.json", pj)
    spec = ingest_audio.ingest(p3)
    try:
        finish.choose_take(p3, pj, spec, None)
        ok = False
    except SystemExit:
        ok = True
    expect("重跑: selected_take 与 inbox 里的整曲矛盾时拒绝猜测", ok, "")

    # --- pack: muted instrumental, silent placeholder, unassigned file, bad sections, samplerate flag, no markers flag
    p6 = new_project.create_project("reg-pack", None, "B", tmp)
    ib = p6 / "inbox"
    for name, hz, amp in (("0 Lead Vocals.wav", 440, 0.2), ("2 Drums.wav", 200, 0.2), ("4 Percussion.wav", 300, 1e-6), ("Song (Instrumental).wav", 150, 0.2), ("7 Choir.wav", 500, 0.2), ("Song.wav", 250, 0.2)):
        wav(ib / name, hz, 3.0, amp)
    ingest_audio.ingest(p6)
    pj = read_json(p6 / "project.json")
    pj["sections"] = [{"name": "Verse 1", "start_s": "0:10"}, {"name": "bad"}]
    write_json(p6 / "project.json", pj)
    res = pack_project.pack(p6)
    rpp = (p6 / "08_delivery" / "05_project" / "project.rpp").read_text(encoding="utf-8")
    import re as _re

    m = _re.search(r'NAME "Instrumental"\n.*?MUTESOLO (\d)', rpp, _re.S)
    d = _re.search(r'NAME "Drums"\n.*?MUTESOLO (\d)', rpp, _re.S)
    expect("工程: 部分分轨时用完整的 Instrumental 发声，不完整的分轨静音", bool(m) and m.group(1) == "0" and bool(d) and d.group(1) == "1", "")
    expect("工程: 静音占位轨不进工程", 'NAME "Percussion"' not in rpp, "")
    expect("工程: 采样率写入并启用 (SAMPLERATE 44100 1 0)", "SAMPLERATE 44100 1 0" in rpp, "")
    expect("工程: 坏的段落被跳过并提示，好的写入 1 个标记", rpp.count("  MARKER ") == 1 and any("段落 2 无法解析" in f for f in res["flags"]), str(res["flags"]))
    expect("工程: 未指定角色的文件被提示", any("Choir" in f for f in res["flags"]), "")
    expect("工程: 静音占位轨被提示", any("静音占位" in f for f in res["flags"]), "")
    stray = p6 / "08_delivery" / "05_project" / "media" / "stale.wav"
    stray.write_bytes(b"not audio")
    pack_project.pack(p6)
    expect("工程: 重复 pack 会清掉 media 里的旧文件", not stray.exists(), "")
    expect("工程: 解析 mm:ss 与秒数", pack_project.parse_time("1:23") == 83 and pack_project.parse_time(12.5) == 12.5 and pack_project.parse_time("x") is None, "")

    # --- mastering: dynamic material (PLR ~ 15 dB) diverged with the old pedalboard limiter and shipped a clipped file
    import master
    from analyze_audio import ebur128

    def dyn(seconds: float, sr: int) -> np.ndarray:
        t = np.arange(int(sr * seconds)) / sr
        x = 0.1 * np.sin(2 * np.pi * 220 * t) + 0.05 * np.sin(2 * np.pi * 330 * t) + ((t % 1.0) < 0.02) * 0.8 * np.sin(2 * np.pi * 1000 * t)  # quiet bed + loud bursts: PLR ~ 18 dB
        return np.stack([x, x], axis=1).astype(np.float32)

    write_wav(tmp / "dyn44.wav", dyn(12, SR), SR, "PCM_24")
    rep = master.process(tmp / "dyn44.wav", tmp / "m1", "dyn")
    f24 = Path(rep["outputs"]["master_24bit"])
    ff = ebur128(f24)
    n_clip = int(np.sum(np.abs(read_audio(f24)[0]) >= 0.999))
    src_a = __import__("analyze_audio").analyze_file(tmp / "dyn44.wav", musical=False)["loudness"]
    expect("母带: 测试素材确实是高动态（PLR > 14 dB），限幅器会介入", src_a["plr_db"] > 14 and rep["limiter"]["max_gain_reduction_db"] > 1.0,
           f"源 PLR {src_a['plr_db']} dB，增益衰减 {rep['limiter']['max_gain_reduction_db']} dB")
    expect("母带: 动态素材收敛，不再发散", rep["converged"], f"迭代 {rep['iterations']}，增益衰减 {rep['limiter']['max_gain_reduction_db']} dB")
    expect("母带: 响度 ±0.2、真峰值 ≤ -1.0（ffmpeg 终检）、无削波样本", abs(rep["after"]["integrated_lufs"] + 14) <= 0.2 and ff["true_peak_dbtp"] <= -1.0 and n_clip == 0,
           f"{rep['after']['integrated_lufs']} LUFS / {ff['true_peak_dbtp']} dBTP / 削波 {n_clip}")
    write_wav(tmp / "silent.wav", np.zeros((SR * 2, 2), dtype=np.float32), SR, "PCM_24")
    write_wav(tmp / "short.wav", dyn(0.2, SR), SR, "PCM_24")
    for nm, label in (("silent.wav", "静音"), ("short.wav", "短于 0.4 s")):
        try:
            master.process(tmp / nm, tmp / "m2", "x")
            ok = False
        except SystemExit:
            ok = True
        expect(f"母带: {label}的输入被拒绝", ok, "")
    write_wav(tmp / "dyn48.wav", dyn(8, 48000), 48000, "PCM_24")
    with old_matchering_only():
        rep48 = master.process(tmp / "dyn48.wav", tmp / "m3", "dyn48", reference=tmp / "dyn48.wav")
    expect("母带: 48 kHz 源 + --reference、只有老引擎时不会被静默重采样到 44.1 kHz", rep48["sample_rate"] == 48000 and any("Matchering" in n and "跳过" in n for n in rep48["notes"]), str(rep48["notes"]))

    # --- Suno input checker
    def doc(style="Mandarin female vocal, warm. Pop, piano, 96 BPM", exclude="", lyrics="[Verse 1 - soft]\nhello\n[Outro - fade]\nbye", extra=""):
        return f"## Settings\n- Variety: Off\n- Max Mode: On\n{extra}\n## Title\nT\n## Style\n{style}\n## Exclude\n{exclude}\n## Lyrics\n{lyrics}\n"

    def errors(t):
        return [i for i in char_budget.check(t) if i["level"] == "ERROR"]

    expect("预检: 中文里紧挨着的拉丁艺人名被拦下", bool(errors(doc("Mandarin female vocal. 像Taylor Swift那样的中国风, piano"))), "")
    expect("预检: 中文艺人名被拦下", bool(errors(doc("Mandarin female vocal. 周杰伦风格的抒情, piano"))), "")
    expect("预检: 普通词 crush 只警告不阻断", not errors(doc("Mandarin female vocal, secret crush theme, pop")), "")
    expect("预检: AC/DC 与带重音的名字被拦下", bool(errors(doc("Female vocal. AC/DC riffs"))) and bool(errors(doc("Female vocal. Beyoncé style"))), "")
    inline = char_budget.check(doc(lyrics="[Verse 1 - soft]\n(oh) hello (yeah)\n[Outro - fade]\nbye"))
    expect("预检: 两端都有和声括号的整句只警告，不当成舞台指示", not [i for i in inline if i["level"] == "ERROR"] and any("行内括号" in i["message"] for i in inline), "")
    expect("预检: 全角冒号/中文写法的时长能解析", char_budget.parse_len("3：30") == 210 and char_budget.parse_len("3分30秒") == 210 and char_budget.parse_len("3.5 min") == 210, "")
    expect("预检: 带 BOM 的 UTF-8 文件能读且首行 ## 不失效", char_budget._decode(b"\xef\xbb\xbf## Settings\n- Variety: Off\n").startswith("## Settings"), "")
    expect("预检: 中文顿号分隔的 Exclude 里的 no 被抓到", bool(errors(doc(exclude="autotune、no drums"))), "")

    # --- QC rows must never silently disappear
    a = {"loudness": {"integrated_lufs": -14.0, "lra_lu": 6, "true_peak_dbtp": -1.5, "plr_db": 12.5}, "clipping": {"samples_ge_0.999": 0},
         "stereo": {"correlation": 0.9, "worst_loss_db": -1.0, "worst_band_hz": 500}, "silence": {"internal_gaps": [], "lead_s": 0.1, "tail_s": 0, "tail_rms_db": -70},
         "dc_offset": 0.0, "duration_s": 200, "third_octave_db": {"1000": 0.0}, "path": "x", "sample_rate": 44100, "channels": 2}
    st = {c["name"]: c["status"] for c in qc_gate.evaluate(a, dict(DEFAULT_QC), None, {})}
    expect("QC: 没传源编码时无损源检查显示 SKIP（不再静默消失）", st.get("source_lossless") == "SKIP" and st.get("limiter_pre_gain") == "SKIP", str(st))
    st = {c["name"]: c["status"] for c in qc_gate.evaluate(a, dict(DEFAULT_QC), None, {"source_codec": "mp3"})}
    expect("QC: 有损源 mp3 → 否决", st.get("source_lossless") == "FAIL", "")
    st = {c["name"]: c["status"] for c in qc_gate.evaluate(a, dict(DEFAULT_QC), a, {"matchering_applied": True})}
    expect("QC: 用了 Matchering 对标时频谱对标标为非独立检验(SKIP)", st.get("spectral_vs_reference") == "SKIP", "")


def regression2(expect, tmp: Path) -> None:
    """One check per confirmed finding of the second code review (2026-11-05)."""
    import re as _re
    import subprocess

    import char_budget
    import finish
    import ingest_audio
    import master
    import new_project
    import pack_project
    import qc_gate
    import stems_build
    from common import DEFAULT_QC, find_tool, read_audio, read_json, write_json
    from ingest_audio import classify_name

    def proj(name, files=(), seconds=6.0, genre=None):
        p = new_project.create_project(name, genre, "B", tmp)
        for fname, hz in files:
            wav(p / "inbox" / fname, hz, seconds)
        return p

    def mute_of(rpp_text, name):
        m = _re.search(r'NAME "' + _re.escape(name) + r'"\n.*?MUTESOLO (\d)', rpp_text, _re.S)
        return m.group(1) if m else None

    def raises(fn, *a, **k):
        try:
            fn(*a, **k)
            return False
        except SystemExit:
            return True

    def tones(path, freqs, sr=SR, seconds=6.0, amp=0.15):
        t = np.arange(int(sr * seconds)) / sr
        x = sum(amp * np.sin(2 * np.pi * f * t) for f in freqs).astype(np.float32)
        write_wav(path, np.stack([x, x], axis=1), sr, "PCM_24")

    # --- high: stem-like names must not silently become the master
    inbox = Path("X:/p/inbox")
    table = {"Song (Vocals) (1).wav": "lead_vocals", "Drums (2).wav": "drums", "3 Bass - Copy.wav": "bass", "01_vocals.wav": "lead_vocals", "vocals_01.wav": "lead_vocals",
             "Stem 1 - Vocals.wav": "lead_vocals", "Lead Vocals.wav": "lead_vocals", "Other.wav": "fx", "Keyboards.wav": "keyboard"}
    wrong = {n: classify_name(inbox / n, inbox, {})[0] for n, r in table.items() if classify_name(inbox / n, inbox, {})[0] != r}
    expect("分类: 重复下载后缀与常见写法都能识别", not wrong, str(wrong))
    tails = [n for n in ("Song_vocals.wav", "歌名_人声.wav", "Song drums.wav") if not classify_name(inbox / n, inbox, {})[3]]
    expect("分类: 末尾像分轨的名字被标出来，不再静默当整曲", not tails, str(tails))
    keep = [n for n in ("Song (1).wav", "Song Title.wav", "夜航.wav", "Bass Line Blues.wav", "Other Side.wav", "Lead Me Home.wav") if classify_name(inbox / n, inbox, {})[3] or classify_name(inbox / n, inbox, {})[0]]
    expect("分类: 普通歌名不受影响", not keep, str(keep))
    p = proj("h-dup", (("Song (Vocals).wav", 440), ("Song (Instrumental).wav", 200), ("Song.wav", 300)))
    ingest_audio.ingest(p)
    wav(p / "inbox" / "Song (Vocals) (1).wav", 550, 6.0)
    spec = ingest_audio.ingest(p)
    expect("高危: 重新下载的 (1) 分轨走冲突阻断，不再绕过", bool(spec["blocking"]), str(spec["blocking"]))
    expect("阻断时不改动磁盘: 原来的分轨还在", (p / "05_stems" / "lead_vocals.wav").exists(), "")
    expect("阻断后单步命令也被拦下（stems / pack）", raises(stems_build.build, p) and raises(pack_project.pack, p), "")
    expect("阻断状态写进 project.json", read_json(p / "project.json")["status"] == "BLOCKED", "")
    p = proj("h-tail", (("Song_vocals.wav", 440), ("Song.wav", 300)))
    res = finish.finish(p, None, None, None, None)
    expect("未确定角色的文件让本次不通过，并写明原因", any("角色还没确定" in x for x in res["problems"]) and not res["technical_pass"], "")
    res = finish.finish(p, None, None, None, None, {"Song_vocals.wav": "exclude"})
    expect("--assign =exclude 明确排除后不再算问题", not any("角色还没确定" in x for x in res["problems"]), str(res["problems"]))

    # --- high: partial stems must not become "the instrumental"
    p = new_project.create_project("h-partial", None, "B", tmp)
    tones(p / "inbox" / "Song (Vocals).wav", [440])
    tones(p / "inbox" / "Song (Instrumental).wav", [110, 200, 261.6])
    tones(p / "inbox" / "Song (Drums).wav", [200])
    tones(p / "inbox" / "Song.wav", [440, 110, 200, 261.6])
    rep = None
    ingest_audio.ingest(p)
    rep = stems_build.build(p, "Song.wav")
    inst = read_audio(p / "06_mix" / "instrumental.wav")[0]
    orig = read_audio(p / "05_stems" / "instrumental.wav")[0]
    expect("高危: 分轨不全时伴奏用完整的 instrumental", rep["instrumental_source"] == "instrumental_file" and float(np.max(np.abs(inst - orig))) < 1e-5, str(rep["instrumental_source"]))
    pk = pack_project.pack(p, take="Song.wav")
    rpp = Path(pk["rpp"]).read_text(encoding="utf-8")
    expect("工程: 分轨不全时 Instrumental 发声、Drums 静音、整曲静音", (mute_of(rpp, "Instrumental"), mute_of(rpp, "Drums"), mute_of(rpp, "REF Suno full mix (muted)")) == ("0", "1", "1"), "")
    p = new_project.create_project("h-full", None, "B", tmp)
    tones(p / "inbox" / "Song (Vocals).wav", [440])
    tones(p / "inbox" / "Song (Instrumental).wav", [110, 200])
    tones(p / "inbox" / "Song (Drums).wav", [200])
    tones(p / "inbox" / "Song (Bass).wav", [110])
    tones(p / "inbox" / "Song.wav", [440, 110, 200])
    ingest_audio.ingest(p)
    rep = stems_build.build(p, "Song.wav")
    rpp = Path(pack_project.pack(p, take="Song.wav")["rpp"]).read_text(encoding="utf-8")
    expect("对照: 分轨齐全时用分轨，Instrumental 静音", rep["instrumental_source"] == "stems" and mute_of(rpp, "Instrumental") == "1" and mute_of(rpp, "Drums") == "0", str(rep["split_vs_instrumental_residual_db"]))
    p = new_project.create_project("h-nofile", None, "B", tmp)
    tones(p / "inbox" / "Song (Vocals).wav", [440])
    tones(p / "inbox" / "Song (Drums).wav", [200])
    tones(p / "inbox" / "Song.wav", [440, 110, 200, 261.6])
    res = finish.finish(p, None, None, None, None)
    readme = (p / "08_delivery" / "README.md").read_text(encoding="utf-8")
    expect("没有 instrumental 文件且分轨不全时 README 提示可能不全", "可能不全" in readme, "")
    expect("README 说明伴奏是重建的、要对照通听", "重建" in readme and "通听" in readme, "")

    # --- high: two songs must not end up in one package
    p = new_project.create_project("h-two", None, "B", tmp)
    tones(p / "inbox" / "Song A.wav", [440, 110, 277.2])
    tones(p / "inbox" / "0 Lead Vocals.wav", [440])
    tones(p / "inbox" / "3 Bass.wav", [110])
    tones(p / "inbox" / "5 Keyboard.wav", [277.2])
    finish.finish(p, None, None, None, None)
    clear_dir(p / "inbox")
    tones(p / "inbox" / "0 Lead Vocals.wav", [392])
    tones(p / "inbox" / "3 Bass.wav", [98])
    tones(p / "inbox" / "5 Keyboard.wav", [311.1])
    expect("高危: inbox 只有新分轨时不再静默沿用旧整曲", raises(finish.finish, p, None, None, None, None), "")
    res = finish.finish(p, None, "Song A.wav", None, None)
    expect("高危: 硬选旧整曲时判为不是同一 take，状态不是 TECH_PASS", any("同一个 take" in x for x in res["problems"]) and read_json(p / "project.json")["status"] == "MASTERED", str(res["problems"]))
    expect("交付包里的 project.json 是最终状态", read_json(p / "08_delivery" / "06_reports" / "project.json")["status"] == "MASTERED", "")
    delivered = sorted(x.name for x in (p / "08_delivery").rglob("*"))
    expect("--ref-analysis 路径不存在时立刻报错，不动上一轮交付", raises(finish.finish, p, None, "Song A.wav", None, tmp / "没有这个文件.json") and sorted(x.name for x in (p / "08_delivery").rglob("*")) == delivered, "")
    bom = tmp / "bom.json"
    bom.write_bytes(b"\xef\xbb\xbf" + '{"status": "INIT"}'.encode("utf-8"))
    expect("带 BOM 的 project.json 能读（PowerShell 5.1 保存的）", read_json(bom) == {"status": "INIT"}, "")
    p = new_project.create_project("h-same", None, "B", tmp)
    tones(p / "inbox" / "Song A.wav", [440, 110, 277.2])
    ingest_audio.ingest(p)
    clear_dir(p / "inbox")
    tones(p / "inbox" / "0 Lead Vocals.wav", [440])
    tones(p / "inbox" / "3 Bass.wav", [110])
    tones(p / "inbox" / "5 Keyboard.wav", [277.2])
    res = finish.finish(p, None, "Song A.wav", None, None)
    expect("对照: 同一首歌的分轨后到，--take 后不算混包", not any("同一个 take" in x for x in res["problems"]), str(res["problems"]))

    # --- take selection, rollback, re-pack
    p = proj("m-take", (("Song.wav", 300), ("Song (Vocals).wav", 440)))
    finish.finish(p, None, "Song.wav", None, None)
    clear_dir(p / "inbox")
    wav(p / "inbox" / "New A.wav", 310, 6.0)
    wav(p / "inbox" / "New B.wav", 320, 6.0)
    expect("inbox 有多个整曲时 selected_take 不再生效，必须 --take", raises(finish.choose_take, p, read_json(p / "project.json"), ingest_audio.ingest(p), None), "")
    p = proj("m-roll", (("Song.wav", 300), ("0 Lead Vocals.wav", 440), ("2 Drums.wav", 200)))
    finish.finish(p, None, None, None, None)
    good = (p / "08_delivery" / "README.md").read_text(encoding="utf-8")
    real = finish.master_mod.process
    try:
        finish.master_mod.process = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        failed = False
        try:
            finish.finish(p, None, None, None, None)
        except RuntimeError:
            failed = True
    finally:
        finish.master_mod.process = real
    expect("中途失败时恢复上一轮交付包", failed and (p / "08_delivery" / "README.md").read_text(encoding="utf-8") == good, "")
    expect("失败时日志仍然写下来", "boom" in (p / "01_analysis" / "finish-log.txt").read_text(encoding="utf-8"), "")
    p = proj("m-bad", (("Song.wav", 300),))
    (p / "inbox" / "broken.wav").write_bytes(b"RIFFnot really audio")
    expect("损坏的音频在任何处理之前被阻断", any("无法解码" in b for b in ingest_audio.ingest(p)["blocking"]), "")
    p = proj("m-zip", (("Song.wav", 300),))
    (p / "inbox" / "stems.zip").write_bytes(b"PK")
    expect("inbox 里有压缩包时阻断并提示解压", any("压缩包" in b for b in ingest_audio.ingest(p)["blocking"]), "")
    p = proj("m-assign", (("Song.wav", 300), ("a/Song (Drums).wav", 200), ("b/Song (Drums).wav", 210)))
    expect("--assign 打错文件名时报错且不保存", raises(ingest_audio.ingest, p, assign={"nope.wav": "bass"}) and not read_json(p / "project.json").get("role_overrides"), "")
    expect("--assign 同名文件要求用相对路径", raises(ingest_audio.ingest, p, assign={"Song (Drums).wav": "bass"}), "")
    spec = ingest_audio.ingest(p, assign={"b/Song (Drums).wav": "bass"})
    expect("--assign 用相对路径解决同名冲突", not spec["blocking"], str(spec["blocking"]))
    spec = ingest_audio.ingest(p, assign={"b/Song (Drums).wav": "auto"})
    expect("--assign =auto 取消之前的指定", bool(spec["blocking"]) and not read_json(p / "project.json").get("role_overrides"), "")
    p = proj("m-empty")
    expect("空 inbox 加 --assign 明确报错", raises(ingest_audio.ingest, p, assign={"x.wav": "bass"}), "")

    p = new_project.create_project("m-repack", None, "B", tmp)
    wav(p / "inbox" / "Take One.wav", 300, 6.0)
    finish.finish(p, None, None, None, None)
    clear_dir(p / "inbox")
    wav(p / "inbox" / "Take Two.wav", 310, 6.0)
    finish.finish(p, None, None, None, None)
    media = p / "08_delivery" / "05_project" / "media"
    before = sorted(f.name for f in media.glob("*"))
    pj = read_json(p / "project.json")
    pj["bpm"] = "abc"
    write_json(p / "project.json", pj)
    pk = pack_project.pack(p)
    expect("重新 pack 保留整曲轨，不清空工程", sorted(f.name for f in media.glob("*")) == before and pk["tracks"] == 1, str(before))
    expect("整曲是工程里唯一的轨时不静音", mute_of(Path(pk["rpp"]).read_text(encoding="utf-8"), "Suno full mix") == "0", "")
    expect("坏的 bpm 被提示而不是崩溃", any("bpm 无效" in f for f in pk["flags"]), "")
    expect("重新 pack 备份旧工程文件", bool(list((p / "08_delivery" / "05_project").glob("project.rpp.bak-*"))), "")
    pj["last_take"] = None
    write_json(p / "project.json", pj)
    expect("没有可放进工程的音频时报错且原工程不动", raises(pack_project.pack, p, None, "nope.wav") and sorted(f.name for f in media.glob("*")) == before, "")
    expect("段落时间校验: 1:60 与负数被拒绝", pack_project.parse_time("1:60") is None and pack_project.parse_time(-1) is None and pack_project.parse_time("1:02:03") == 3723, "")

    # --- 2-stem split and non-WAV input
    p = proj("m-2stem", (("Song (Vocals).wav", 440), ("Song (Instrumental).wav", 200), ("Song.wav", 300)))
    ingest_audio.ingest(p)
    rpp = Path(pack_project.pack(p, take="Song.wav")["rpp"]).read_text(encoding="utf-8")
    expect("2 轨工程: 人声和伴奏都发声，只有整曲静音", (mute_of(rpp, "Lead Vocals"), mute_of(rpp, "Instrumental"), mute_of(rpp, "REF Suno full mix (muted)")) == ("0", "0", "1"), "")
    import soundfile as sf

    p = new_project.create_project("m-flac", None, "B", tmp)
    t = np.arange(SR * 6) / SR
    x = np.stack([0.2 * np.sin(2 * np.pi * 300 * t)] * 2, axis=1)
    sf.write(str(p / "inbox" / "Lossless.flac"), x, SR, subtype="PCM_24")
    sf.write(str(p / "inbox" / "2 Drums.flac"), x * 0.7, SR, subtype="PCM_24")
    sf.write(str(p / "inbox" / "0 Lead Vocals.flac"), x * 0.5, SR, subtype="PCM_24")
    res = finish.finish(p, None, None, None, None)
    media = p / "08_delivery" / "05_project" / "media"
    expect("全 FLAC 项目走完并生成工程（媒体解码成 WAV）", "05_project" in res["outputs"] and sorted(f.suffix for f in media.glob("*")) == [".wav"] * 3, str(res["problems"]))
    ffmpeg = find_tool("ffmpeg")
    p = new_project.create_project("m-mp3", None, "B", tmp)
    wav(tmp / "src.wav", 300, 6.0)
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(tmp / "src.wav"), "-b:a", "192k", str(p / "inbox" / "Only.mp3")], check=True)
    res = finish.finish(p, None, None, None, None)
    qc = read_json(p / "07_master" / "qc" / "m-mp3_main_qc-report.json")
    readme = (p / "08_delivery" / "README.md").read_text(encoding="utf-8")
    expect("只有 MP3 时走完并否决，README 写明", {c["name"]: c["status"] for c in qc["checks"]}["source_lossless"] == "FAIL" and "source_lossless" in readme and not res["technical_pass"], "")

    # --- sparse stems are real stems
    p = new_project.create_project("m-sparse", None, "B", tmp)
    n = SR * 10
    tt = np.arange(n) / SR
    y = np.zeros(n)
    y[SR : SR + 441] = 0.1 * np.sin(2 * np.pi * 1000 * tt[:441])
    write_wav(p / "inbox" / "11 FX.wav", np.stack([y, y], axis=1).astype(np.float32), SR, "PCM_24")
    wav(p / "inbox" / "0 Lead Vocals.wav", 440, 10.0)
    wav(p / "inbox" / "2 Drums.wav", 200, 10.0)
    wav(p / "inbox" / "Song.wav", 300, 10.0)
    spec = ingest_audio.ingest(p)
    rep = stems_build.build(p, "Song.wav")
    expect("稀疏分轨（几乎全静音但有响的片段）不再被当占位轨丢弃", "fx" in rep["stems_used"] and spec["summary"]["n_silent_placeholders"] == 0, str(rep["stems_used"]))

    # --- limiter / matchering
    def dyn(seconds, sr, bed=0.1, burst=0.8):
        t = np.arange(int(sr * seconds)) / sr
        x = bed * np.sin(2 * np.pi * 220 * t) + bed / 2 * np.sin(2 * np.pi * 330 * t) + ((t % 1.0) < 0.02) * burst * np.sin(2 * np.pi * 1000 * t)
        return np.stack([x, x], axis=1).astype(np.float32)

    p = new_project.create_project("l-48", None, "B", tmp)
    write_wav(p / "inbox" / "Song.wav", dyn(8, 48000), 48000, "PCM_24")
    write_wav(tmp / "ref48.wav", dyn(8, 48000, 0.3, 0.2), 48000, "PCM_24")
    with old_matchering_only():
        finish.finish(p, None, None, tmp / "ref48.wav", None)
    rep = read_json(p / "07_master" / "main" / "l-48_master-report.json")
    qc = read_json(p / "07_master" / "qc" / "l-48_main_qc-report.json")
    readme = (p / "08_delivery" / "README.md").read_text(encoding="utf-8")
    st = {c["name"]: c["status"] for c in qc["checks"]}
    expect("48 kHz + --reference、只有老引擎: 如实记录 Matchering 没运行，频谱对标照常检验", rep["matchering_applied"] is False and st["spectral_vs_reference"] != "SKIP" and "没有运行" in readme, st["spectral_vs_reference"])
    write_wav(tmp / "t44.wav", dyn(12, SR), SR, "PCM_24")
    write_wav(tmp / "r44.wav", dyn(12, SR, 0.3, 0.2), SR, "PCM_24")
    with old_matchering_only():
        rep = master.process(tmp / "t44.wav", tmp / "m44", "t44", reference=tmp / "r44.wav")
    expect("44.1 kHz 的老 Matchering 路径真实跑通，且限幅由内置限幅器完成", rep["matchering_applied"] is True and rep["matchering"]["route"] == "legacy" and rep["converged"] and not list((tmp / "m44").glob("*matchering_tmp*")), f"增益衰减 {rep['limiter']['max_gain_reduction_db']} dB")
    expect("母带报告写明 4 阶高通", rep["chain"]["hpf_order"] == 4, "")
    calls = iter([-1.0, 0.2, 0.25])  # g=0, g=1, then a lower gain that measured louder: the BS.1770 gate jump
    g, e, ok = master.solve_gain(lambda g: next(calls), 0.0)
    expect("增益搜索遇到响度下跌时停在目标附近，不越过跳变", ok and e == 0.2 and g == 1.0, f"g={g} e={e}")
    tt = np.arange(SR * 10) / SR
    spx = 0.002 * np.sin(2 * np.pi * 220 * tt) + ((tt % 1.0) < 0.004) * 0.95 * np.sin(2 * np.pi * 1000 * tt)  # 4 ms bursts over a near-silent bed
    write_wav(tmp / "sparse.wav", np.stack([spx, spx], axis=1).astype(np.float32), SR, "PCM_24")
    rep = master.process(tmp / "sparse.wav", tmp / "m5", "sparse")
    expect("限幅量过大时判为未收敛", rep["limiter"]["max_gain_reduction_db"] > 15 and rep["converged"] is False, f"{rep['limiter']['max_gain_reduction_db']} dB")

    # --- input checker
    def doc(style="Mandarin female vocal, warm. Pop, piano, 96 BPM", exclude="", lyrics="[Verse 1 - soft]\nhello\n[Outro - fade]\nbye", extra=""):
        return f"## Settings\n- Variety: Off\n- Max Mode: On\n{extra}\n## Title\nT\n## Style\n{style}\n## Exclude\n{exclude}\n## Lyrics\n{lyrics}\n"

    def errs(t):
        return [i for i in char_budget.check(t) if i["level"] == "ERROR"]

    def warns(t):
        return [i for i in char_budget.check(t) if i["level"] == "WARN"]

    entries, masks = char_budget.load_blocklist(), char_budget.load_masks()
    pos = ["G.E.M", "G.E.M 风格", "aMEI", "Jay Z", "Jay‑Z", "B.B. King", "Blink 182", "New Jeans", "JayChou", "(G)-IDLE", "五月天风格", "周深", "每周深夜听周深", "The Prodigy", "the prodigy"]
    miss = [x for x in pos if not char_budget.find_artists(x, entries, masks)[0]]
    expect("艺人名: 常见写法变体都能查到", not miss, str(miss))
    neg = ["she", "hidden gem", "gem-like", "五月天气很好", "五月天空", "每周深夜", "四周深蓝", "羽毛不易", "那英雄", "piano prodigy feel"]
    fp = [x for x in neg if char_budget.find_artists(x, entries, masks)[0]]
    expect("艺人名: 普通词不会误报成艺人（不阻断）", not fp, str(fp))
    t_blank = doc(lyrics="[Intro]\n\n[Verse 1 - restrained]\n\n[Chorus - open, lifted]\n\n[Outro - fade]\n[End]")
    expect("预检: 只有标签没有歌词时不通过", any("没有要唱的词" in i["message"] for i in errs(t_blank)), "")
    expect("预检: 某段没填词时警告", any("Chorus" in i["message"] for i in warns(doc(lyrics="[Verse 1 - soft]\nhello\n[Chorus - big]\n\n[Outro - fade]\nbye"))), "")
    expect("预检: 器乐段不算漏词", not any("段落标签下没有歌词" in i["message"] for i in warns(doc(lyrics="[Verse 1 - soft]\nhello\n[Guitar Solo]\n\n[Outro - fade]\nbye"))), "")
    expect("预检: Vocal Gender 与 Style 矛盾时警告", any("矛盾" in i["message"] for i in warns(doc(extra="- Vocal Gender: Male"))), "")
    expect("预检: male 不会误判 female", not any("矛盾" in i["message"] for i in warns(doc(extra="- Vocal Gender: Female"))), "")
    lf = doc()
    crlf = lf.replace("\n", "\r\n")
    expect("预检: CRLF 不让字符数虚高", len(char_budget.parse_sections(lf)["lyrics"]) == len(char_budget.parse_sections(crlf)["lyrics"]), "")
    p = new_project.create_project("i-title", "pop-mandopop", "B", tmp)
    titles, _ = char_budget._reference_titles(p / "03_suno_inputs" / "suno-input.md", None)
    expect("预检: 不传 --genre 也会查参考歌名", "光年之外" in titles, str(titles))
    expect("预检: 歌名出现在 Style 时警告", any("歌名" in i["message"] for i in char_budget.check(doc("Mandarin female vocal. 像光年之外那样"), ["光年之外"]) if i["level"] == "WARN"), "")
    bad_styles = [k for k in ("style_box_female", "style_box_male", "style_box_duet") if errs(doc(style=__import__("common").load_genre("pop-mandopop")["suno"][k]))]
    expect("预检: 模板的三种 Style 框都通过", not bad_styles, str(bad_styles))
    expect("预检: 对唱段落标签通过", not errs(doc(style="Mandarin male and female duet. Pop", lyrics="[Verse 1 - male]\n你好\n[Verse 2 - female]\n你好\n[Outro - fade]\n再见")), "")
    speaker = [i["message"] for i in char_budget.check(doc(style="Mandarin male and female duet. Pop", lyrics="[Chorus - lifted]\n[Male]\n你好\n[Female]\n你好\n[Outro - fade]\n再见"), []) if "没有歌词" in i["message"] or "表演提示" in i["message"]]
    expect("预检: [Male]/[Female] 不算空段落，也不拉低表演提示比例", not speaker, str(speaker))
    empty_chorus = [i["message"] for i in char_budget.check(doc(style="Mandarin male and female duet. Pop", lyrics="[Chorus - lifted]\n[Male]\n[Outro - fade]\n再见"), []) if "没有歌词" in i["message"]]
    expect("预检: 只有 [Male] 没有词的副歌仍算空段落", bool(empty_chorus), "")

    # --- prompt-quality checks (2026-11): all WARN, group "quality"
    def q(t):
        return [i["message"] for i in char_budget.check(t) if i.get("group") == "quality"]

    full = ("Smoky and warm Mandarin female mezzo vocal, restrained and close-mic in the verses. Mandopop ballad at 96 BPM with a laid-back half-time groove. "
            "Felt piano and nylon-string guitar, soft brushed drums. Wistful and tender with a quiet opening that opens up in the final chorus. "
            "Modern polished production in an intimate room with a wide stereo chorus.")
    good_lyrics = "[Verse 1 - quiet, close]\n你好\n[Chorus - open, lifted]\n再见\n[Verse 2 - new stakes]\n你好吗\n[Chorus - open, lifted]\n再见\n[Outro - fade]\n晚安\n[End]"
    clean = q(doc(style=full, exclude="autotune, EDM drop", lyrics=good_lyrics))
    expect("质量: 五句齐全的样例没有质量警告", not clean, str(clean))
    box = __import__("common").load_genre("pop-mandopop")["suno"]["style_box_female"]
    boxed = [i["message"] for i in char_budget.check(doc(style=box, exclude="rap, autotune", lyrics=good_lyrics)) if i["level"] == "WARN"]
    expect("质量: 模板的 Style 框没有任何警告（含旧的描述词计数）", not boxed, str(boxed))
    expect("质量: 都是 WARN，不产生 ERROR，不影响 permit", not errs(doc(style="Pop", exclude="", lyrics=good_lyrics)), "")
    expect("质量: Style 里多个 BPM 或 Part 分段被提示", any("多个速度" in m for m in q(doc(style=full + " Part 2: dark trap, 140 BPM."))), "")
    expect("质量: 单一 BPM 不误报换速", not any("多个速度" in m for m in q(doc(style=full))), "")
    expect("质量: Style 里的 no X 被提示", any("否定写法" in m for m in q(doc(style=full + " No drums."))), "")
    expect("质量: 器乐的 no vocals 不算否定写法", not any("否定写法" in m for m in q(doc(style=full + " Instrumental, no vocals."))), "")
    # 2026-11-12: the Create form has no Instrumental toggle; an instrumental card must leave the Lyrics box empty
    inst_note = "歌词框留空才是纯器乐"
    inst_tags = [i["message"] for i in char_budget.check(doc(style="Instrumental only. " + full, exclude="vocals, singing", lyrics="[Intro - sparse]\n\n[Outro]\n[End]", extra="- Instrumental: On")) if i["level"] == "WARN"]
    expect("预检: 器乐卡的歌词框有内容会提示留空（界面已无 Instrumental 开关）", any(inst_note in m for m in inst_tags), str(inst_tags))
    inst_empty_doc = doc(style="Instrumental only. " + full, exclude="vocals, singing", lyrics="", extra="- Instrumental: On")
    expect("预检: 器乐卡歌词框留空时不提示、不报错", not any(inst_note in i["message"] for i in char_budget.check(inst_empty_doc)) and not errs(inst_empty_doc), "")
    # 2026-11-12: a Cover of uploaded audio gets its words from the upload; an empty Lyrics box is a WARN, not an ERROR
    cover_doc = doc(style=full, exclude="autotune", lyrics="", extra="- Cover: uploaded original")
    expect("预检: Cover 卡歌词框留空不报错，只提示核对带出的歌词", not errs(cover_doc) and any("Cover" in i["message"] for i in char_budget.check(cover_doc)), "")
    expect("预检: 不是 Cover 时歌词为空仍然报错", bool(errs(doc(style=full, exclude="autotune", lyrics="", extra="- Cover: off"))), "")
    user_doc = doc(style=full, exclude="autotune", lyrics="[Verse 1 - soft]\n\n[Chorus - open]\n\n[Outro]\n[End]", extra="- Lyrics by: user")
    expect("预检: 歌词由用户贴时只有标签不报错，只提示核对", not errs(user_doc) and any("用户本人贴" in i["message"] for i in char_budget.check(user_doc)), "")
    expect("质量: Style 里的方括号被提示", any("方括号" in m for m in q(doc(style="[pop], [uplifting], [105 BPM]"))), "")
    expect("质量: Style 里的段落列表被提示", any("段落名" in m for m in q(doc(style=full + " Intro, verse, pre-chorus, chorus, bridge."))), "")
    expect("质量: 安静主歌到响副歌这种动态描述不误报成段落列表", not any("段落名" in m for m in q(doc(style=full + " Quiet verse, loud chorus."))), "")
    bare = q(doc(style="Mandarin female vocal, elegant. Pop, piano."))
    expect("质量: 缺 BPM、情绪、制作、音色时各有提示", all(any(k in m for m in bare) for k in ("没有写数字 BPM", "没认出情绪词", "没认出制作或混音", "人声句没认出")), str(bare))
    expect("质量: 只有评价词不算制作描述", any("制作或混音" in m for m in q(doc(style="Mandarin female alto, smoky. Pop ballad, 96 BPM, piano, wistful, professional, radio-ready."))), "")
    expect("质量: Exclude 为空且没有声明时提示", any("Exclude 为空" in m for m in q(doc(style=full, lyrics=good_lyrics))), "")
    ack = doc(style=full, lyrics=good_lyrics).replace("## Exclude\n", "## Exclude\n<!-- exclude: none -->\n")
    expect("质量: 写了 exclude: none 注释就不再提示", not any("Exclude 为空" in m for m in q(ack)), "")
    expect("质量: 排除了 Style 里要的元素被提示", any("也出现" in m for m in q(doc(style=full, exclude="piano, autotune", lyrics=good_lyrics))), "")
    expect("质量: 各遍副歌文字不同被提示", any("不同的文字" in m for m in q(doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("再见\n[Outro", "再见吧\n[Outro")))), "")
    expect("质量: (x2) 记号被提示", any("(x2)" in m for m in q(doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("晚安", "晚安 (x2)")))), "")
    expect("质量: 歌词里的数字被提示而 V12 不算", any("阿拉伯数字" in m for m in q(doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("晚安", "1986 年"))))
           and not any("阿拉伯数字" in m for m in q(doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("晚安", "V12 的声音")))), "")
    expect("质量: 段落提示超过 3 项被提示", any("超过 3 项" in m for m in q(doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("[Verse 1 - quiet, close]", "[Verse 1 - quiet, close, dry, slow, sad]")))), "")
    expect("质量: 冒号和竖线写法的提示也会计数", char_budget._tag_parts("[Chorus: big, layered]") == ("Chorus", ["big", "layered"]) and char_budget._tag_parts("[Bridge | Female | Whispered]")[1] == ["Female", "Whispered"], "")
    duet = doc(style="Mandarin male baritone and female mezzo, warm. Duet, dual vocalists trading verses. Mandopop, 96 BPM, piano, wistful, intimate room.",
               exclude="autotune", lyrics="[Verse 1 - female]\n你好\n[Verse 2]\n你好吗\n[Chorus - both]\n再见\n[Outro - fade]\n晚安")
    expect("质量: 对唱里没写谁唱的段落被点名", any("没写谁唱" in m and "Verse 2" in m for m in q(duet)), "")
    expect("质量: 混用中英的段落被提示", any("混用多种文字" in m for m in q(doc(style=full, exclude="autotune", lyrics="[Verse 1 - quiet]\n我们 keep on running through the night\n[Outro - fade]\n晚安"))), "")
    # --- 2026-11-10 review: one case per check that had no test, plus the false positives and misses the review found
    long_vocal = ("Warm and slightly breathy Mandarin female mezzo vocal, restrained and close-mic in the verses and opening to a full chest-voice chorus every single time. "
                  "Mandopop ballad at 96 BPM with a laid-back groove, felt piano, wistful, intimate room.")
    duet_ly = "[Verse 1 - female]\n你好\n[Verse 2 - ballad feel]\n你好吗\n[Chorus - both]\n再见\n[Outro - fade]\n晚安"
    ex = dict(exclude="autotune", lyrics=good_lyrics)
    cases = [
        ("没有情绪词时提示", doc(style="Smoky Mandarin female alto vocal. Pop ballad at 96 BPM with felt piano in a wide mix.", **ex), "没认出情绪词", True),
        ("grand piano 和 intimate room 不算情绪词", doc(style="Smoky Mandarin female alto vocal. Pop ballad at 96 BPM with warm grand piano in an intimate studio room.", **ex), "没认出情绪词", True),
        ("BPM: 96 的写法被认出", doc(style=full.replace("at 96 BPM", "BPM: 96"), **ex), "数字 BPM", False),
        ("105 to 140 BPM 算两个速度", doc(style=full.replace("at 96 BPM", "at 105 to 140 BPM"), **ex), "多个速度", True),
        ("No 808s 算否定", doc(style=full + " No 808s.", **ex), "否定写法", True),
        ("no vocal chops 算否定", doc(style=full + " No vocal chops.", **ex), "否定写法", True),
        ("no wave 是流派名不算否定", doc(style=full + " No wave energy.", **ex), "否定写法", False),
        ("三项编曲描述不算段落名清单", doc(style=full + " Quiet verse, loud chorus, stripped bridge.", **ex), "段落名", False),
        ("人声句过长被提示", doc(style=long_vocal, **ex), "流派被挤到", True),
        ("只有性格词的人声句被提示", doc(style="Charismatic and elegant Mandarin female vocal. Pop ballad at 96 BPM, felt piano, wistful, intimate room.", **ex), "人声句没认出", True),
        ("写了 Voice 就不要求音域", doc(style="Charismatic Mandarin vocal. Pop ballad at 96 BPM, felt piano, wistful, intimate room.", extra="- Voice: my-voice", **ex), "人声句没认出", False),
        ("唱法词也算人声描述", doc(style="Mandarin female rap vocal with fast talk-rap and crisp diction. Trap at 140 BPM, 808 bass, defiant, dry mix.", **ex), "人声句没认出", False),
        ("评价词被提示", doc(style=full + " Professional sound.", **ex), "评价词", True),
        ("Style 太短被提示", doc(style="Pop, piano.", **ex), "字符：对照", True),
        ("[Solo] 被提示", doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("[Outro - fade]", "[Solo]\n\n[Outro - fade]")), "[Solo]", True),
        ("逐行 [Male] 被提示", doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("你好吗", "[Male]\n你好吗")), "[Male] / [Female]", True),
        ("超长中文行被提示", doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("晚安", "这一行歌词写得实在太长了已经超过十六个字")), "超过 16 字", True),
        ("标签像一句话被提示", doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("[Verse 1 - quiet, close]", "[Verse 1 - the singer walks in slowly and starts to sing very quietly now]")), "标签像一句话", True),
        ("4/4 不被拆成两个提示", doc(style=full, exclude="autotune", lyrics=good_lyrics.replace("[Verse 1 - quiet, close]", "[Verse 1 - 4/4, quiet, close]")), "超过 3 项", False),
        ("Exclude 条目像句子被提示", doc(style=full, exclude="drums that are far too loud in the mix", lyrics=good_lyrics), "不写句子", True),
        ("Exclude 正文写 none 被提示", doc(style=full, exclude="none", lyrics=good_lyrics), "正文里写了", True),
        ("器乐写 no vocals 再排除 vocals 不算冲突", doc(style=full + " Instrumental, no vocals.", exclude="vocals, singing", lyrics=good_lyrics, extra="- Instrumental: On"), "也出现", False),
        ("日文段落不算混用", doc(style=full, exclude="autotune", lyrics="[Verse 1 - quiet]\n君の名前を呼ぶ夜\n[Outro - fade]\nさよなら"), "混用多种文字", False),
        ("中文加 oh oh oh 不算混用", doc(style=full, exclude="autotune", lyrics="[Verse 1 - quiet]\n再见 oh oh oh la la la\n[Outro - fade]\n晚安"), "混用多种文字", False),
        ("Vocal Gender 写对唱也触发对唱检查", doc(style=full, exclude="autotune", lyrics=duet_ly, extra="- Vocal Gender: 对唱"), "Duet 一词", True),
        ("ballad 里的 all 不算写了谁唱", doc(style=full.replace("vocal,", "duet,"), exclude="autotune", lyrics=duet_ly), "没写谁唱", True),
    ]
    for name, t, needle, want in cases:
        msgs = q(t)
        expect("质量: " + name, any(needle in m for m in msgs) == want, str(msgs))
    every = doc(style="[pop] Mandarin female vocal, elegant. Part 2 at 105 to 140 BPM. No drums. Intro, verse, chorus. Professional.",
                exclude="piano that is far too loud for this song, none",
                lyrics="[Verse 1 - a, b, c, d]\n我们 keep on running through the night 1986 (x2)\n[Male]\n你好\n[Solo]\n\n[Chorus]\n再见\n[Chorus]\n再见吧\n[Outro - fade]\n晚安")
    expect("质量: 每一条质量检查都只是 WARN", all(i["level"] == "WARN" for i in char_budget.check(every) if i.get("group") == "quality") and len(q(every)) >= 10, str(len(q(every))))
    vocab_dir = Path(char_budget.__file__).resolve().parents[1] / "references" / "style-vocab"
    named = [p.name for p in sorted(vocab_dir.glob("*.md")) if char_budget.find_artists(p.read_text(encoding="utf-8"), char_budget.load_blocklist())[0]]
    expect("词库: style-vocab 里没有黑名单上的艺人名", not named, str(named))
    import io
    import contextlib
    strict_file = tmp / "strict-input.md"
    strict_file.write_text(doc(style="Mandarin female vocal. Pop, piano.", lyrics=good_lyrics), encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        rc_plain, rc_strict = char_budget.main([str(strict_file)]), char_budget.main([str(strict_file), "--strict"])
    expect("质量: 默认只警告，--strict 才算不通过", rc_plain == 0 and rc_strict == 1, f"{rc_plain}/{rc_strict}")

    # --- qc
    a = {"loudness": {"integrated_lufs": -9.0, "lra_lu": 6, "true_peak_dbtp": 0.2, "plr_db": 9.2}, "clipping": {"samples_ge_0.999": 20},
         "stereo": {"correlation": 0.9, "worst_loss_db": -1.0, "worst_band_hz": 500}, "silence": {"internal_gaps": [], "lead_s": 0.1, "tail_s": 0, "tail_rms_db": -70},
         "dc_offset": 0.0, "duration_s": 200, "third_octave_db": {"1000": 0.0}, "path": "x", "sample_rate": 44100, "channels": 2}
    st = {c["name"]: c["status"] for c in qc_gate.evaluate(a, dict(DEFAULT_QC), None, {"source_codec": "pcm_s24le"}, pre_master=True)}
    expect("QC --pre-master: 未母带的 take 不因响度被否决", st["integrated_loudness"] == "NA" and st["true_peak"] == "NA" and st["duration"] == "PASS" and st["source_lossless"] == "PASS", str(st))
    st = {c["name"]: c["status"] for c in qc_gate.evaluate(a, dict(DEFAULT_QC), None, {"source_codec": "pcm_mulaw", "converged": False, "source_clipped_samples": 5})}
    expect("QC: pcm_mulaw 算有损；未收敛否决；源削波警告", st["source_lossless"] == "FAIL" and st["limiter_converged"] == "FAIL" and st["source_clipping"] == "WARN", str(st))


def guard_regression(expect, tmp: Path) -> None:
    """Claude in Chrome must stay on this computer. The list below is the real 2026-11-05 tool result."""
    import json
    import os
    import subprocess

    import chrome_device_guard as g

    st = tmp / "guard.json"
    other = '[{"deviceId":"a","name":"Browser 1","isLocal":true,"onThisComputer":true},{"deviceId":"b","name":"Browser 2","isLocal":true,"inUse":true}]'
    here = '[{"deviceId":"a","name":"Browser 1","isLocal":true,"onThisComputer":true,"inUse":true},{"deviceId":"b","name":"Browser 2","isLocal":true}]'
    tail = "2 browsers are connected."
    nav = {"tool_name": g.PREFIX + "navigate", "session_id": "s1"}
    listed = lambda body: {"tool_name": g.PREFIX + g.LIST, "session_id": "s1", "tool_response": [{"type": "text", "text": body}, {"type": "text", "text": tail}]}

    expect("设备守卫: 没确认过就拦截", g.pre(nav, st, 100.0) is not None, "")
    expect("设备守卫: 列设备和切换本身不拦", g.pre({"tool_name": g.PREFIX + g.LIST}, st, 100.0) is None and g.pre({"tool_name": g.PREFIX + "select_browser"}, st, 100.0) is None, "")
    expect("设备守卫: 其他工具不受影响", g.pre({"tool_name": "Bash"}, st, 100.0) is None, "")
    note = g.post(listed(other), st, 100.0)
    expect("设备守卫: 事故当天的设备列表被拦下", g.pre(nav, st, 100.0) is not None and "不在这台电脑上" in (note or ""), str(note))
    expect("设备守卫: isLocal 不算数", "Browser 2" in g.pre(nav, st, 100.0), "")
    g.post(listed(here), st, 100.0)
    expect("设备守卫: 浏览器在本机时放行", g.pre(nav, st, 100.0) is None, str(g.read_state(st)))
    expect("设备守卫: 换会话要重查", g.pre({**nav, "session_id": "s2"}, st, 100.0) is not None, "")
    expect("设备守卫: 确认超时失效", g.pre(nav, st, 100.0 + g.TTL_S + 1) is not None, "")
    g.post({"tool_name": g.PREFIX + "select_browser", "session_id": "s1"}, st, 200.0)
    expect("设备守卫: 切换浏览器后要重查", g.pre(nav, st, 201.0) is not None, "")
    for name, resp in (("裸列表", json.loads(here)), ("content 包装", {"content": [{"type": "text", "text": here + "\n" + tail}]}), ("纯文本", here + "\n" + tail)):
        g.post({"tool_name": g.PREFIX + g.LIST, "session_id": "s1", "tool_response": resp}, st, 300.0)
        expect(f"设备守卫: 读得懂{name}", g.pre(nav, st, 301.0) is None, "")
    g.post({"tool_name": g.PREFIX + g.LIST, "session_id": "s1", "tool_response": "extension not connected"}, st, 400.0)
    expect("设备守卫: 读不到列表时拦截", g.pre(nav, st, 401.0) is not None, "")
    script = str(Path(__file__).with_name("chrome_device_guard.py"))
    env = {**os.environ, "CHROME_GUARD_STATE": str(tmp / "guard-proc.json")}
    run = lambda mode, data: subprocess.run([sys.executable, "-I", script, mode], input=data, capture_output=True, env=env)
    retired = run("pre", json.dumps(nav).encode("utf-8"))
    expect("设备守卫已停用: hook 进程不拦截（退出码 0）并说明已停用", retired.returncode == 0 and "已停用" in retired.stderr.decode("utf-8"), str(retired.returncode))
    expect("设备守卫已停用: 输入读不懂也不拦", run("pre", b"not json").returncode == 0, "")

    # 2026-11-12: with only one browser connected Claude leaves onThisComputer out entirely.
    single = lambda dev_id, extra="": '[{"deviceId":"%s","name":"Browser 1","isLocal":true%s,"inUse":true}]' % (dev_id, extra)
    lone = lambda body: {"tool_name": g.PREFIX + g.LIST, "session_id": "s1", "tool_response": [{"type": "text", "text": body}]}
    cfg = tmp / "desktop.json"
    saved = {k: os.environ.get(k) for k in ("CHROME_GUARD_DESKTOP_CONFIG", "CHROME_GUARD_COMPUTERNAME")}
    os.environ["CHROME_GUARD_DESKTOP_CONFIG"] = str(cfg)
    os.environ["CHROME_GUARD_COMPUTERNAME"] = "PC-HERE"
    try:
        st2 = tmp / "guard-single.json"
        cfg.write_text(json.dumps({"preferences": {"chromeExtension": {"pairedDeviceId": "p", "pairedDeviceName": "PC-HERE"}}}), encoding="utf-8")
        g.post(lone(single("p")), st2, 500.0)
        expect("设备守卫: 只连一个浏览器且是本机配对的（配对记录在 preferences 下），放行", g.pre(nav, st2, 501.0) is None, str(g.read_state(st2)))
        cfg.write_text(json.dumps({"chromeExtension": {"pairedDeviceId": "p", "pairedDeviceName": "PC-HERE"}}), encoding="utf-8")
        g.post(lone(single("p")), st2, 505.0)
        expect("设备守卫: 配对记录在最外层也认得", g.pre(nav, st2, 506.0) is None, str(g.read_state(st2)))
        note = g.post(lone(single("x")), st2, 510.0)
        expect("设备守卫: 只连一个浏览器但不是本机配对的，拦截", g.pre(nav, st2, 511.0) is not None and "不能确定" in (note or ""), str(note))
        cfg.write_text(json.dumps({"chromeExtension": {"pairedDeviceId": "p", "pairedDeviceName": "OTHER-PC"}}), encoding="utf-8")
        g.post(lone(single("p")), st2, 520.0)
        expect("设备守卫: 配对名不是本机计算机名，拦截", g.pre(nav, st2, 521.0) is not None, "")
        cfg.write_text(json.dumps({"chromeExtension": {"pairedDeviceId": "p", "pairedDeviceName": "PC-HERE"}}), encoding="utf-8")
        g.post(lone(single("p", ',"onThisComputer":false')), st2, 530.0)
        expect("设备守卫: 明确标为不在本机的，拦截", g.pre(nav, st2, 531.0) is not None, "")
        cfg.write_text(json.dumps({"chromeExtension": {"pairedDeviceId": "b", "pairedDeviceName": "PC-HERE"}}), encoding="utf-8")
        g.post(listed(other), st2, 540.0)
        expect("设备守卫: 多个浏览器时配对记录不算数，仍要 onThisComputer", g.pre(nav, st2, 541.0) is not None, "")
        cfg.write_text("{}", encoding="utf-8")
        g.post(listed(here), st2, 550.0)
        g.post(lone(single("a")), st2, 560.0)
        expect("设备守卫: 以前被确认在本机的设备号，单浏览器时放行", g.pre(nav, st2, 561.0) is None, str(g.read_state(st2)))
        g.post(lone(single("b")), st2, 570.0)
        expect("设备守卫: 没被确认过的设备号，单浏览器时拦截", g.pre(nav, st2, 571.0) is not None, "")
        dup = {"tool_name": g.PREFIX + g.LIST, "session_id": "s1",
               "tool_response": {"content": [{"type": "text", "text": single("a")}], "structuredContent": json.loads(single("a"))}}
        g.post(dup, st2, 580.0)
        expect("设备守卫: 同一设备出现两次仍按一个浏览器算", g.pre(nav, st2, 581.0) is None, str(g.read_state(st2)))
        cfg.write_text("not json", encoding="utf-8")
        g.post(lone(single("p")), st2, 590.0)
        expect("设备守卫: 配对文件坏了不放行陌生设备", g.pre(nav, st2, 591.0) is not None, "")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def sop_regression(expect, tmp: Path) -> None:
    """The SOP gate: reading is free, changing a page needs a permit bound to the real files."""
    import json
    import os
    import subprocess

    import sop_gate as s

    good = "## G0 x\n| 素材 | 类型 | 来源 | 权利状态（自有 / 已授权 / 第三方） | 允许用途 |\n|---|---|---|---|---|\n| 歌词 | 文 | 我 | 自有 | 上传 |\n| 参考曲 | 音 | 网 | 第三方 | 只做本地分析，不上传 |\n\n## 人声\n| x | x | x | 第三方 | 上传 |\n"
    expect("SOP 闸门: 自有和只分析的第三方素材通过", s.rights_problems(good) == [], "")
    expect("SOP 闸门: 第三方素材要上传被拦下", len(s.rights_problems(good.replace("只做本地分析，不上传", "上传 Suno"))) == 1, "")
    expect("SOP 闸门: 权利状态没写清被拦下", len(s.rights_problems(good.replace("| 自有 |", "| 不知道 |"))) == 1, "")
    expect("SOP 闸门: G0 表为空被拦下", s.rights_problems("## G0 x\n| 素材 | 类型 | 来源 | 权利状态 | 允许用途 |\n|---|---|---|---|---|\n\n## 人声\n") != [], "")
    expect("SOP 闸门: 写明无第三方的通过", s.rights_problems(good.replace("| 自有 |", "| 无第三方录音 |")) == [], "")
    expect("SOP 闸门: 非自有不算自有", len(s.rights_problems(good.replace("| 自有 |", "| 非自有 |"))) == 1, "")

    script = str(Path(__file__).with_name("sop_gate.py"))
    env = dict(os.environ)
    run = lambda mode, data=b"{}": subprocess.run([sys.executable, "-I", script, mode], input=data, capture_output=True, env=env)
    click = {"tool_name": "mcp__claude-in-chrome__computer", "tool_input": {"action": "left_click"}}
    retired = run("pre", json.dumps(click).encode("utf-8"))
    expect("SOP 闸门已停用: pre 放行（退出码 0）并说明已停用", retired.returncode == 0 and "已停用" in retired.stderr.decode("utf-8"), "")
    expect("SOP 闸门已停用: 输入读不懂也不拦", run("pre", b"not json").returncode == 0, "")
    proj = tmp / "projects" / "pf"
    (proj / "03_suno_inputs").mkdir(parents=True, exist_ok=True)
    (proj / "rights.md").write_text(good, encoding="utf-8")
    s.PROJECTS = tmp / "projects"
    (proj / "03_suno_inputs" / "suno-input.md").write_text("## Title\nx\n", encoding="utf-8")
    expect("生成前核对: check-input 不过时报告不通过（不写任何许可文件）", s.preflight("pf", None) == 1 and not list(tmp.glob("*permit*")), "")
    expect("生成前核对: 没有这个项目时报错", s.preflight("nope", None) == 2, "")
    injected = json.loads(run("session").stdout.decode("utf-8"))["hookSpecificOutput"]
    expect("SOP 注入: 会话开始带上 SOP 全文", injected["hookEventName"] == "SessionStart" and "唱片公司级别" in injected["additionalContext"], "")
    expect("SOP 注入: 每条消息带提醒", "SOP.md" in json.loads(run("prompt").stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"], "")


def sac_regression(expect, tmp: Path) -> None:
    """Fix list 2026-11-12, items 1 and 12: the replacements for numba / pedalboard / librosa, and Matchering warnings."""
    import sac_compat as s
    import qc_gate
    from analyze_audio import analyze_file
    from common import DEFAULT_QC

    rng = np.random.default_rng(3)
    g = np.clip(1 - np.abs(rng.standard_normal(60000)) * (rng.random(60000) < 0.02), 0, 1)
    for c in (0.99986, 0.95):
        d = float(np.max(np.abs(s.release_pass(g, c, block=4096) - s.release_pass_loop(g, c))))
        expect(f"兼容: 限幅释放的向量化解法与逐点循环一致 (c={c})", d < 1e-9, f"最大差 {d:.1e}")
    from scipy.signal import sosfreqz

    _, h = sosfreqz(s.peaking_sos(3500, -1.0, 1.0, SR), worN=[3500.0, 20.0], fs=SR)
    gains = 20 * np.log10(np.abs(h))
    expect("兼容: 母带 EQ 峰值滤波器在中心频率 = 设定增益，远处 ≈ 0 dB", abs(gains[0] + 1.0) < 1e-6 and abs(gains[1]) < 0.01, f"{gains.round(4).tolist()}")
    for bpm in (90.0, 128.0, 174.0):
        sr2 = 22050
        tt = np.arange(int(sr2 * 30)) / sr2
        clicks = np.zeros_like(tt)
        for k in range(int(30 / (60 / bpm))):
            i = int(k * 60 / bpm * sr2)
            seg = min(400, len(tt) - i)
            clicks[i : i + seg] += np.exp(-np.arange(seg) / 60) * (1.0 if k % 4 == 0 else 0.6)
        est = s.tempo(clicks * np.sin(2 * np.pi * 1500 * tt) + 0.05 * np.sin(2 * np.pi * 220 * tt), sr2)
        expect(f"兼容: 自写节拍估计 {bpm:.0f} BPM 误差 < 1.5%", abs(est - bpm) / bpm < 0.015, f"{est:.1f}")
    tt = np.arange(22050 * 8) / 22050
    ch = s.chroma(sum(np.sin(2 * np.pi * f * tt) for f in (261.63, 329.63, 392.0)), 22050, n_fft=8192, hop=4096).mean(axis=1)
    expect("兼容: 自写色度认出 C 大三和弦（C/E/G 为前三）", set(np.argsort(ch)[::-1][:3].tolist()) == {0, 4, 7}, str(np.round(ch, 2).tolist()))

    # 12: Matchering asked for but not run -> QC warns, with the reason
    import master

    t44 = tmp / "sac-t44.wav"
    write_wav(t44, (0.2 * np.sin(2 * np.pi * 330 * np.arange(SR * 8) / SR)[:, None].repeat(2, 1)).astype(np.float32), SR, "PCM_24")
    bad_ref = tmp / "sac-badref.wav"
    write_wav(bad_ref, np.zeros((SR // 4, 2), dtype=np.float32), SR, "PCM_24")
    rep = master.process(t44, tmp / "sac-m", "sac", reference=bad_ref)
    a = analyze_file(Path(rep["outputs"]["master_24bit"]), musical=False)
    extra = {"matchering_requested": rep["matchering_requested"], "matchering_applied": rep["matchering_applied"], "matchering_skip_reason": rep["matchering_skip_reason"]}
    st = {c["name"]: c for c in qc_gate.evaluate(a, dict(DEFAULT_QC), None, extra)}
    expect("QC: 给了 --reference 而 Matchering 没跑成时出现 WARN 并写明原因", rep["matchering_applied"] is False and st.get("matchering", {}).get("status") == "WARN"
           and bool(rep["matchering_skip_reason"]) and rep["matchering_skip_reason"] in st["matchering"]["note"], str(rep["matchering_skip_reason"]))
    st2 = {c["name"] for c in qc_gate.evaluate(a, dict(DEFAULT_QC), None, {})}
    expect("QC: 没给 --reference 时不出现 Matchering 警告", "matchering" not in st2, "")


def import_regression(expect, tmp: Path) -> None:
    """Fix list item 8: record every module the post-production path TRIES to import (a failed import leaves nothing in
    sys.modules, so sys.modules cannot prove anything). Runs in a fresh process; a positive control proves the tracker."""
    import json
    import subprocess

    import sac_compat

    t = tmp / "imp-t44.wav"
    r = tmp / "imp-r44.wav"
    n = SR * 12
    tt = np.arange(n) / SR
    write_wav(t, np.stack([0.15 * np.sin(2 * np.pi * 220 * tt) + 0.05 * np.sin(2 * np.pi * 2000 * tt)] * 2, axis=1).astype(np.float32), SR, "PCM_24")
    write_wav(r, np.stack([0.15 * np.sin(2 * np.pi * 330 * tt) + 0.08 * np.sin(2 * np.pi * 4000 * tt)] * 2, axis=1).astype(np.float32), SR, "PCM_24")
    code = r"""
import json, sys
seen = set()
class Tracker:
    def find_spec(self, name, path=None, target=None):
        seen.add(name.split(".")[0])
        return None
sys.meta_path.insert(0, Tracker())
sys.path.insert(0, %(scripts)r)
from pathlib import Path
import master, analyze_audio, stems_build
from common import read_audio
tmp = Path(%(tmp)r)
rep = master.process(tmp / "imp-t44.wav", tmp / "imp-out", "imp", reference=tmp / "imp-r44.wav")
a = analyze_audio.analyze_file(tmp / "imp-t44.wav", musical=True)
x = read_audio(tmp / "imp-t44.wav")[0].mean(axis=1)
stems_build.chroma_corr(x, x, %(sr)d)
%(extra)s
print(json.dumps({"seen": sorted(seen), "matchering_applied": rep["matchering_applied"], "musical": a.get("musical", {})}))
"""
    def run(extra: str) -> dict:
        src = code % {"scripts": str(Path(__file__).resolve().parent), "tmp": str(tmp), "sr": SR, "extra": extra}
        p = subprocess.run([sys.executable, "-I", "-c", src], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            return {"error": p.stderr[-400:]}
        return json.loads(p.stdout.strip().splitlines()[-1])

    with old_matchering_only():   # : 要测的是主环境里导入的那个老引擎
        res = run("")
    bad = sorted(set(res.get("seen", [])) & set(sac_compat.AVOID))
    expect("导入记录: 母带(含 Matchering)、分析、分轨比对都不去加载 numba/pandas/librosa/pedalboard/resampy", "error" not in res and not bad
           and res.get("matchering_applied") is True and "error" not in res.get("musical", {}), res.get("error") or (f"尝试导入了 {bad}" if bad else "无"))
    ctl = run("try:\n    import numba\nexcept Exception:\n    pass")
    expect("导入记录: 阳性对照，代码里多一句 import numba 会被记录下来", "numba" in ctl.get("seen", []), ctl.get("error", ""))


def env_regression(expect, tmp: Path) -> None:
    """Fix list items 1 and 7: every package is really imported; blocked ones are named, and only required ones count."""
    import json
    import os
    import subprocess

    import probe_env

    expect("环境: 智能应用控制的报错能认出来", probe_env.classify(1, probe_env._BLOCK_TEXT) == "blocked"
           and probe_env.classify(1, "ModuleNotFoundError: No module named 'x'") == "broken" and probe_env.classify(0, "") == "ok", "")
    for d, m in probe_env.REQUIRED.items():
        s = probe_env.import_status(d, m)
        expect(f"环境: 必需包 {d} 真的能导入", s["status"] == "ok",
               "被 Windows 智能应用控制拦截" if s["status"] == "blocked" else (s["error"] or s["label"]))
    out = tmp / "env-sim.json"
    env = {**os.environ, "SUNO_SIMULATE_BLOCK": "numba,pandas,librosa,pedalboard"}  # simulated: nothing avoided is really imported
    p = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("sp.py")), "env", "--out", str(out)], capture_output=True, env=env)
    rep = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    imp = rep.get("imports", {})
    numba = imp.get("not_used", {}).get("numba", {})
    req_ok = bool(imp.get("required")) and all(v["status"] == "ok" for v in imp["required"].values())
    expect("环境: numba 被拦时报告写“已安装但被拦截”，且不影响必需项判定", numba.get("label") == "已安装但被拦截" and req_ok,
           f"numba={numba.get('label')} 必需项全可用={req_ok} 退出码={p.returncode}")


def hook_regression(expect, tmp: Path) -> None:
    """Fix list item 5: start every suno hook exactly as .claude/settings.json writes it. A hook that cannot start
    (wrong Python path, Python blocked) fails silently in Claude Code, and then the SOP is never injected."""
    import json
    import os
    import shlex
    import subprocess

    here = Path(__file__).resolve()
    root, settings = here.parents[4], here.parents[3] / "settings.json"
    if not settings.exists():
        print("跳过 hook 检查：skill 不在 <工作区>/.claude/skills 下，找不到 settings.json")
        return
    cfg = json.loads(settings.read_text(encoding="utf-8-sig"))
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "SOP_PERMIT_STATE": str(tmp / "hook-permit.json"),
           "CHROME_GUARD_STATE": str(tmp / "hook-guard.json")}
    inputs = {
        "SessionStart": {"hook_event_name": "SessionStart", "source": "startup", "session_id": "selftest"},
        "UserPromptSubmit": {"hook_event_name": "UserPromptSubmit", "prompt": "selftest", "session_id": "selftest"},
        "PreToolUse": {"hook_event_name": "PreToolUse", "tool_name": "mcp__claude-in-chrome__computer", "tool_input": {"action": "left_click"}, "session_id": "selftest"},
        "PostToolUse": {"hook_event_name": "PostToolUse", "tool_name": "mcp__claude-in-chrome__list_connected_browsers", "tool_response": "[]", "session_id": "selftest"},
    }
    count = 0
    for event, rows in (cfg.get("hooks") or {}).items():
        for row in rows:
            for h in row.get("hooks", []):
                def fill(s: str) -> str:
                    return str(s).replace("${CLAUDE_PROJECT_DIR}", root.as_posix()).replace("$CLAUDE_PROJECT_DIR", root.as_posix())

                # both forms Claude Code accepts: one command string, or command (the program) + an args list
                if isinstance(h.get("args"), list):
                    argv = [fill(h.get("command", ""))] + [fill(a) for a in h["args"]]
                else:
                    argv = [t.strip('"') for t in shlex.split(fill(h.get("command", "")), posix=False)]
                script = next((a.replace("\\", "/").rsplit("/", 1)[-1] for a in argv if a.endswith(".py")), "")
                if script not in ("sop_gate.py", "chrome_device_guard.py", "prompt_sop.py"):
                    continue
                count += 1
                label = f"hook: {event} {script} {argv[-1]}"
                try:
                    r = subprocess.run(argv, input=json.dumps(inputs.get(event, {})).encode("utf-8"), capture_output=True, env=env,
                                       timeout=float(h.get("timeout", 10)) + 20)
                except FileNotFoundError:
                    expect(label, False, f"启动不了：找不到 {argv[0]}。settings.json 里的 Python 路径不对，这个 hook 在 Claude Code 里会静默失败；重新运行 install.cmd")
                    continue
                except subprocess.TimeoutExpired:
                    expect(label, False, "超时没有结束")
                    continue
                want = 0  # 2026-11-12 起没有拦截类 hook；退役脚本的 pre 也返回 0
                ok = r.returncode == want
                detail = f"退出码 {r.returncode}" + ("" if ok else f"（应为 {want}）：{r.stderr.decode('utf-8', 'replace').strip()[-200:]}")
                if ok and event in ("SessionStart", "UserPromptSubmit"):
                    try:
                        o = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]
                        ok = o["hookEventName"] == event and bool(o["additionalContext"].strip()) and "读不到" not in o["additionalContext"]
                        detail += "" if ok else "：输出里没有 SOP 内容"
                    except Exception as e:  # noqa: BLE001
                        ok, detail = False, f"输出不是合法的 hook JSON（{e}）"
                expect(label, ok, detail)
    expect("hook: settings.json 里登记了 suno 的 hook", count > 0, f"{count} 个")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true", help="保留临时目录供查看")
    ap.add_argument("--seconds", type=float, default=125.0)
    args = ap.parse_args(argv)

    import char_budget
    import finish
    import new_project

    results: list[tuple[str, bool, str]] = []

    def expect(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    tmp = Path(tempfile.mkdtemp(prefix="suno-selftest-"))
    # isolate the workspace: nothing a self-test does may reach the real projects folder or ledger (r3 review 1.1)
    old_root = os.environ.get("SUNO_ROOT")
    os.environ["SUNO_ROOT"] = str(tmp)
    try:
        proj = new_project.create_project("selftest-song", None, "B", tmp)
        stems = make_stems(args.seconds)
        mix = sum(stems.values())
        mix = mix / np.max(np.abs(mix)) * 0.12  # deliberately quiet source (~ -24 LUFS) so mastering must add gain
        for name, arr in stems.items():
            write_wav(proj / "inbox" / f"{name}.wav", (arr / max(np.max(np.abs(sum(stems.values()))), 1e-9) * 0.12).astype(np.float32), SR, "PCM_24")
        write_wav(proj / "inbox" / "selftest song.wav", mix.astype(np.float32), SR, "PCM_24")

        res = finish.finish(proj, None, None, None, None)
        spec = read_json(proj / "01_analysis" / "source-spec.json")
        expect("ingest: 实测采样率=44100", spec["summary"]["sample_rates_hz"] == [SR], str(spec["summary"]["sample_rates_hz"]))
        expect("ingest: 识别 6 个有效分轨 + 1 整曲", spec["summary"]["n_stems"] == 7 and spec["summary"]["n_mix"] == 1, str(spec["summary"]))
        expect("ingest: 静音 FX 被标为占位", spec["summary"]["n_silent_placeholders"] == 1, "")
        expect("ingest: 歌名不会被误判为分轨", all(f["role"] == "mix" for f in spec["files"] if f["file"] == "selftest song.wav"), "")

        rep = read_json(proj / "07_master" / "main" / "selftest-song_master-report.json")
        after = rep["after"]
        expect("母带: 响度在 -14 ±0.2 LUFS", abs(after["integrated_lufs"] + 14.0) <= 0.2, f"{after['integrated_lufs']}")
        expect("母带: 真峰值 ≤ -1.0 dBTP", after["true_peak_dbtp"] <= -1.0, f"{after['true_peak_dbtp']}")
        qc = read_json(proj / "07_master" / "qc" / "selftest-song_main_qc-report.json")
        a = qc["analysis"]["loudness"]
        expect("QC: ffmpeg 与母带自测响度一致(±0.3)", abs(a["integrated_lufs"] - after["integrated_lufs"]) <= 0.3, f"ffmpeg {a['integrated_lufs']} vs pyloudnorm {after['integrated_lufs']}")
        status = {c["name"]: c["status"] for c in qc["checks"]}
        expect("QC: 响度/真峰值/削波/时长 全部 PASS", all(status[k] == "PASS" for k in ("integrated_loudness", "true_peak", "clipping", "duration")), str(status))
        bpm = qc["analysis"].get("musical", {}).get("bpm_est")
        expect("分析: BPM 估计落在 120 的半速/整速/倍速候选内", bool(bpm) and any(abs(c - 120) < 4 for c in qc["analysis"]["musical"]["bpm_candidates"]), f"{bpm}")

        D = proj / "08_delivery"
        for rel in ("01_final_music/selftest-song_master_24bit.wav", "01_final_music/selftest-song_master_16bit_dither.wav", "02_instrumental/selftest-song_instrumental_master_24bit.wav",
                    "03_vocals/lead_vocals.wav", "03_vocals/acapella_sum_24bit.wav", "04_stems/buses/bus_drums_24bit.wav", "05_project/project.rpp", "05_project/markers.csv", "06_reports/finish-summary.json", "README.md"):
            expect(f"交付: {rel}", (D / rel).exists(), "")
        rpp = (D / "05_project" / "project.rpp").read_text(encoding="utf-8")
        expect("工程: .rpp 含 TEMPO 与轨道", rpp.startswith("<REAPER_PROJECT") and "<TRACK" in rpp and "TEMPO " in rpp, "")

        good = "## Settings\n- Variety: Off\n- Max Mode: On\n## Title\nT\n## Style\nFemale vocal, warm. Pop, piano, 96 BPM\n## Exclude\ndrums\n## Lyrics\n[Verse 1 - soft]\nhello\n[Outro - fade]\nbye\n"
        bad = good.replace("Variety: Off", "Variety: Normal").replace("drums", "no drums").replace("[Verse 1 - soft]\nhello", "(guitar solo)")
        expect("预检: 合格样例通过", not [i for i in char_budget.check(good) if i["level"] == "ERROR"], "")
        expect("预检: 不合格样例被拦下(Variety/no drums/整行括号)", len([i for i in char_budget.check(bad) if i["level"] == "ERROR"]) >= 3, "")
        expect("预检: 艺人名被拦下", any(i["field"] == "style" and "艺人" in i["message"] for i in char_budget.check(good.replace("warm. Pop", "warm. Pop like Daft Punk"))), "")

        # clean material must pass every veto check; the detector must also fire on a known-bad signal (positive control)
        expect("QC: 干净素材的母带无否决项", qc["verdict"]["technical_pass"], str([c["name"] for c in qc["checks"] if c["status"] == "FAIL"]))
        expect("总流程: finish 返回技术通过", res["technical_pass"], "")
        from analyze_audio import stereo_info

        noise = np.random.default_rng(7).standard_normal((SR * 5, 1)).astype(np.float32) * 0.1
        anti = np.concatenate([noise, -noise], axis=1)
        worst = stereo_info(anti, SR)["worst_loss_db"]
        expect("阳性对照: 反相信号被判为严重单声道损失(≤ -20 dB)", worst <= -20, f"{worst}")

        regression(expect, tmp)
        regression2(expect, tmp)
        guard_regression(expect, tmp)
        sop_regression(expect, tmp)
        sac_regression(expect, tmp)
        import_regression(expect, tmp)
        env_regression(expect, tmp)
        hook_regression(expect, tmp)
    finally:
        if old_root is None:
            os.environ.pop("SUNO_ROOT", None)
        else:
            os.environ["SUNO_ROOT"] = old_root
        if args.keep:
            print("保留目录:", tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    width = max(len(n) for n, _, _ in results)
    for n, ok, d in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {n:<{width}}  {d}")
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n自测: {len(results) - len(failed)}/{len(results)} 通过" + (f"；失败: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
