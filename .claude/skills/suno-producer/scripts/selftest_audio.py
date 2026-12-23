"""form_audit / midi_sketch / transcribe（对齐逻辑）的自测，全部用合成音频和假数据，不需要 Suno、不需要 whisper 模型。

用法: sp.py selftest-audio [--keep]
"""
from __future__ import annotations

import argparse
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import write_json, write_wav  # noqa: E402

SR = 44100
BPM = 120.0
BEAT = 60.0 / BPM
BAR = 4 * BEAT
PCS = {"C": 0, "C#": 1, "D": 2, "Eb": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "Ab": 8, "A": 9, "Bb": 10, "B": 11}


# ------------------------------------------------------------------ 合成
def _tone(f, t, k=5):
    return sum(np.sin(2 * np.pi * f * j * t) / j for j in range(1, k + 1) if f * j < SR / 2)


def chord_audio(root: int, minor: bool, seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    iv = [0, 3 if minor else 4, 7]
    pad = sum(_tone(130.81 * 2 ** ((root + i) / 12), t) for i in iv) / 3
    bass = np.sin(2 * np.pi * 65.41 * 2 ** (root / 12) * t)
    return pad * 0.5, bass * 0.6


def drums(seconds: float, hat_16th: bool = False, jitter_ms: float = 0.0, seed: int = 0) -> np.ndarray:
    n = int(seconds * SR)
    out = np.zeros(n)
    rng = np.random.default_rng(seed)
    kick = np.sin(2 * np.pi * 60 * np.arange(int(0.15 * SR)) / SR) * np.exp(-np.arange(int(0.15 * SR)) / (0.04 * SR))
    hat = rng.standard_normal(int(0.03 * SR)) * np.exp(-np.arange(int(0.03 * SR)) / (0.006 * SR)) * 0.3
    step = BEAT / (4 if hat_16th else 2)
    t = 0.0
    k = 0
    while t < seconds:
        j = rng.normal(0, jitter_ms / 1000) if jitter_ms else 0.0
        i = int(max(0.0, t + j) * SR)
        src = kick if (k % (4 if hat_16th else 2)) == 0 else hat
        m = min(len(src), n - i)
        if m > 0:
            out[i : i + m] += src[:m]
        t += step
        k += 1
    return out


def song(parts, seed: int = 0) -> np.ndarray:
    """parts: [(chords [(root, minor)] 每小节一个, 各层增益 {pad, bass, drums, hats16})]。拼起来，单声道转双声道。"""
    segs = []
    for chords, g in parts:
        dur = len(chords) * BAR
        pad = np.concatenate([chord_audio(r, m, BAR)[0] for r, m in chords])
        bass = np.concatenate([chord_audio(r, m, BAR)[1] for r, m in chords])
        dr = drums(dur, hat_16th=g.get("hats16", False), seed=seed)
        mix = pad * g.get("pad", 1.0) + bass * g.get("bass", 1.0) + dr * g.get("drums", 1.0)
        segs.append(mix)
        seed += 1
    x = np.concatenate(segs)
    x = x / np.max(np.abs(x)) * 0.5
    return np.stack([x, x], axis=1).astype(np.float32)


C_LOOP = [(0, False), (5, False), (7, False), (0, False)]  # I IV V I in C


def make_project(root: Path, name: str, wav: np.ndarray, sections, lyrics: str, bpm=120, key="C major") -> Path:
    p = root / name
    (p / "04_takes").mkdir(parents=True)
    (p / "03_suno_inputs").mkdir(parents=True)
    write_wav(p / "04_takes" / "take.wav", wav, SR, "PCM_24")
    write_json(p / "project.json", {"name": name, "slug": name, "bpm": bpm, "key": key, "sections": sections, "selected_take": "take.wav"})
    (p / "03_suno_inputs" / "suno-input.md").write_text("## Style\nPop at 120 BPM.\n\n## Lyrics\n" + lyrics, encoding="utf-8")
    return p


LYRICS = ("[Intro]\n[Verse 1]\n一行歌词\n[Chorus]\n副歌一行\n[Verse 2]\n二段歌词\n[Chorus]\n副歌一行\n"
          "[Bridge - drums out, piano only]\n桥段一行\n[Chorus]\n副歌一行\n[Outro]\n[End]\n")


def sections_8bar():
    names = ["Intro", "Verse 1", "Chorus", "Verse 2", "Chorus", "Bridge", "Chorus", "Outro"]
    return [{"name": n, "start_s": i * 16.0} for i, n in enumerate(names)]  # 每段 2 遍 I-IV-V-I = 8 小节 = 16 s


# ------------------------------------------------------------------ 最小 MIDI 解析器（独立于 midi_sketch 的写法）
def parse_midi(data: bytes) -> dict:
    assert data[:4] == b"MThd", "缺 MThd"
    hlen, fmt, ntrk, div = struct.unpack(">IHHH", data[4:14])
    pos = 8 + hlen
    tracks = []
    while pos < len(data):
        cid, clen = data[pos : pos + 4], struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        body = data[pos + 8 : pos + 8 + clen]
        pos += 8 + clen
        if cid != b"MTrk":
            continue
        i, tick, status = 0, 0, None
        tr = {"note_on": 0, "note_off": 0, "meta": [], "end_tick": None, "programs": []}
        while i < len(body):
            d = 0
            while True:
                b = body[i]
                i += 1
                d = (d << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            tick += d
            b = body[i]
            if b == 0xFF:
                typ = body[i + 1]
                i += 2
                ln = 0
                while True:
                    c = body[i]
                    i += 1
                    ln = (ln << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                tr["meta"].append((tick, typ, body[i : i + ln]))
                i += ln
                if typ == 0x2F:
                    tr["end_tick"] = tick
                    break
                continue
            if b in (0xF0, 0xF7):
                i += 1
                ln = body[i]
                i += 1 + ln
                continue
            if b & 0x80:
                status = b
                i += 1
            hi = status & 0xF0
            n_data = 1 if hi in (0xC0, 0xD0) else 2
            args = body[i : i + n_data]
            i += n_data
            if hi == 0x90 and args[1] > 0:
                tr["note_on"] += 1
            elif hi == 0x80 or (hi == 0x90 and args[1] == 0):
                tr["note_off"] += 1
            elif hi == 0xC0:
                tr["programs"].append(args[0])
        tracks.append(tr)
    return {"format": fmt, "ntrks": ntrk, "division": div, "tracks": tracks}


# ------------------------------------------------------------------ 测试
def run(tmp: Path) -> list[tuple[str, bool, str]]:
    import form_audit as fa
    import midi_sketch as ms
    import transcribe as tc
    from analyze_audio import key_relation, parse_key

    res: list[tuple[str, bool, str]] = []

    def expect(name, cond, detail=""):
        res.append((name, bool(cond), str(detail)))

    # ---- 解析工具
    expect("调名解析: Am / F# minor / 降E大调 / G 小调 / Bb major", parse_key("Am") == (9, "minor") and parse_key("F# minor") == (6, "minor")
           and parse_key("降E大调") == (3, "major") and parse_key("G 小调") == (7, "minor") and parse_key("Bb major") == (10, "major"),
           [parse_key(s) for s in ("Am", "F# minor", "降E大调", "G 小调", "Bb major")])
    expect("调关系: C major vs A minor = relative，C major vs C minor = parallel", key_relation("C major", "A minor") == "relative"
           and key_relation("C major", "C minor") == "parallel" and key_relation("C major", "C major") == "same", "")

    # ---- 平直的合成曲：同一套和声循环、编制和能量全程不变
    flat = song([(C_LOOP * 2, {}) for _ in range(8)], seed=1)
    pf = make_project(tmp, "flat", flat, sections_8bar(), LYRICS)
    a = fa.audit(pf / "04_takes" / "take.wav", pf)
    expect("平直曲: 能量弧判为 flat", a["energy"]["shape"] == "flat", f"{a['energy']['shape']} 极差 {a['energy']['range_lu']}")
    expect("平直曲: 没有能量下降 → A2 旗标", not a["energy"]["drops"] and "A2" in a["flags"], a["energy"]["drops"])
    expect("平直曲: 编制不变 → A1 旗标（无分轨近似）", "A1" in a["flags"], a["arrangement"])
    expect("平直曲: 三遍副歌一样 → A4 旗标", "A4" in a["flags"] and a["chorus_similarity"]["n"] == 3, a["chorus_similarity"]["pairs"])
    expect("平直曲: 60 s 后和声循环 → H5 旗标", "H5" in a["flags"], a["repetition"])
    expect("平直曲: 桥段写了 drums out 但没变薄 → exit_cues_ok = False", a["compliance"]["exit_cues_ok"] is False, a["exit_cues"])
    expect("平直曲: 120 BPM 照做（bpm_ok）", a["compliance"]["bpm_ok"] is True, a["tempo"].get("bpm_refined"))
    expect("平直曲: 声明 C major 照做（key_ok）", a["compliance"]["key_ok"] is True, (a["key"]["global"] or {}).get("key"))
    expect("平直曲: 没有误报转调", not a["key"]["modulation_detected"], a["key"]["changes"])
    expect("平直曲: 每小节换一次和弦 → H2 旗标", "H2" in a["flags"], a["harmony"].get("changes_per_bar"))

    # ---- qc_gate 接入：旗标只作信息，不改变否决结果
    import qc_gate
    from analyze_audio import analyze_file
    from common import DEFAULT_QC

    an = analyze_file(pf / "04_takes" / "take.wav")
    base = qc_gate.evaluate(an, dict(DEFAULT_QC), None, {}, pre_master=True)
    with_au = qc_gate.evaluate(an, dict(DEFAULT_QC), None, {"audit": qc_gate.audit_summary(a, pf / "audit.json"), "declared_key": "D major"}, pre_master=True)
    st = {c["name"]: c for c in with_au}
    expect("QC: 审计旗标汇总成 WARN，声明 D major 与估计 C major 不符也 WARN", st.get("form_audit", {}).get("status") == "WARN"
           and st.get("key_vs_declared", {}).get("status") == "WARN", {k: st.get(k) for k in ("form_audit", "key_vs_declared")})
    expect("QC: 加了审计与声明调，否决项和通过判定都不变", [c["name"] for c in base if c["status"] == "FAIL"] == [c["name"] for c in with_au if c["status"] == "FAIL"]
           and not st["form_audit"]["veto"] and not st["key_vs_declared"]["veto"], "")
    expect("QC: 没有审计、没有声明调时不出现新行（原有输出不变）", not {"form_audit", "key_vs_declared"} & {c["name"] for c in base}, "")
    write_json(pf / "01_analysis" / "audit.json", a)
    qrep = qc_gate.run_gate(pf / "04_takes" / "take.wav", None, tmp / "qc-flat", pre_master=True)
    qst = {c["name"]: c for c in qrep["checks"]}
    expect("QC: run_gate 自动找到项目 01_analysis/audit.json，并读 project.json 的声明调（C major → PASS）", qrep.get("audit", {}).get("flags") == a["flags"]
           and qst.get("key_vs_declared", {}).get("status") == "PASS" and "生成后审计" in (tmp / "qc-flat" / "take_qc-report.md").read_text(encoding="utf-8"), qrep.get("audit"))
    qrep2 = qc_gate.run_gate(pf / "04_takes" / "take.wav", None, tmp / "qc-flat2", pre_master=True, audit_path=False)
    expect("QC: audit_path=False（伴奏版）时不汇总审计", "audit" not in qrep2 and "form_audit" not in {c["name"] for c in qrep2["checks"]}, "")

    # ---- 有起伏的合成曲：前奏薄、副歌满、桥段只剩铺底（明显下降）、60 s 后和声不循环
    rng = np.random.default_rng(5)
    diat = [(0, False), (2, True), (4, True), (5, False), (7, False), (9, True)]

    def rand_bars(n):
        return [diat[i] for i in rng.integers(0, len(diat), n)]

    quiet = {"drums": 0.0, "bass": 0.0, "pad": 0.4}
    verse = {"drums": 0.6, "bass": 0.7, "pad": 0.7}
    full = {"drums": 1.0, "bass": 1.0, "pad": 1.0, "hats16": True}
    dyn = song([(C_LOOP * 2, quiet), (rand_bars(8), verse), (rand_bars(8), full), (rand_bars(8), verse), (rand_bars(8), {**full, "pad": 1.4}),
                (rand_bars(8), {"drums": 0.0, "bass": 0.0, "pad": 0.25}), (rand_bars(8), {**full, "bass": 1.3}), (C_LOOP * 2, quiet)], seed=11)
    pd = make_project(tmp, "dyn", dyn, sections_8bar(), LYRICS)
    b = fa.audit(pd / "04_takes" / "take.wav", pd)
    expect("起伏曲: 测到能量下降（桥段 80–96 s 附近），没有 A2 旗标", b["energy"]["drops"] and "A2" not in b["flags"]
           and any(76 <= d["t_s"] <= 100 for d in b["energy"]["drops"]), b["energy"]["drops"])
    expect("起伏曲: 能量弧不是 flat / building", b["energy"]["shape"] not in ("flat", "building"), f"{b['energy']['shape']} {b['energy']['segments_lufs']}")
    expect("起伏曲: 编制有变化，没有 A1 旗标", "A1" not in b["flags"], b["arrangement"].get("changes"))
    expect("起伏曲: 副歌每遍不一样，没有 A4 旗标", "A4" not in b["flags"], b["chorus_similarity"]["pairs"])
    expect("起伏曲: 60 s 后和声不循环，没有 H5 旗标", "H5" not in b["flags"], b["repetition"])
    expect("起伏曲: 桥段退场提示兑现 → exit_cues_ok = True", b["compliance"]["exit_cues_ok"] is True, b["exit_cues"])
    expect("起伏曲: 段落 step_lu 里桥段明显下降（≤ −3 LU）", (b["sections"]["items"][5]["step_lu"] or 0) <= -3, [u["step_lu"] for u in b["sections"]["items"]])
    expect("旗标分得开: 平直曲的旗标比起伏曲多 3 个以上", a["flag_count"] - b["flag_count"] >= 3, f"{a['flags']} vs {b['flags']}")
    expect("照做率: 平直曲 < 起伏曲", (a["compliance"]["rate"] or 0) < (b["compliance"]["rate"] or 0), f"{a['compliance']['rate']} vs {b['compliance']['rate']}")

    # ---- 没有 sections：只报候选边界
    pn = make_project(tmp, "nosec", dyn, [], LYRICS)
    c = fa.audit(pn / "04_takes" / "take.wav", pn)
    expect("无 sections: A4 判不了（None），给出候选边界", c["ai_default_flags"][2]["flagged"] is None and len(c["sections"]["candidate_boundaries_s"]) >= 2,
           c["sections"]["candidate_boundaries_s"])

    # ---- 网格偏移：120 BPM 贴网格 vs 人手抖动
    t30 = 30.0
    on = drums(t30, hat_16th=True)
    on = np.stack([on, on], 1).astype(np.float32) * 0.5
    write_wav(tmp / "grid.wav", on, SR, "PCM_24")
    g1 = fa.audit(tmp / "grid.wav")
    jit = drums(t30, hat_16th=True, jitter_ms=20.0, seed=3)
    write_wav(tmp / "jitter.wav", np.stack([jit, jit], 1).astype(np.float32) * 0.5, SR, "PCM_24")
    g2 = fa.audit(tmp / "jitter.wav")
    expect("网格: 120 BPM 合成节拍偏移中位数 < 4 ms，判为 R4", (g1["grid"]["median_abs_ms"] or 99) < 4 and "R4" in g1["flags"], g1["grid"])
    expect("网格: ±20 ms 抖动的节拍偏移中位数 > 8 ms，不判 R4", (g2["grid"]["median_abs_ms"] or 0) > 8 and "R4" not in g2["flags"], g2["grid"])
    expect("速度: 120 BPM 合成节拍估计在 ±1% 内", abs((g1["tempo"]["bpm_refined"] or 0) - 120) < 1.2, g1["tempo"])

    sr2 = 22050

    def click_loop(bpm, seconds=40.0):
        tt = np.arange(int(sr2 * seconds)) / sr2
        y = np.zeros_like(tt)
        beat, t, k = 60.0 / bpm, 0.0, 0
        while t < seconds:
            i = int(t * sr2)
            seg = min(400, len(tt) - i)
            y[i : i + seg] += np.exp(-np.arange(seg) / 60) * (1.0 if k % 2 == 0 else 0.7)
            j = int((t + beat / 2) * sr2)
            seg2 = min(200, len(tt) - j)
            if seg2 > 0:
                y[j : j + seg2] += np.exp(-np.arange(seg2) / 30) * 0.3
            t, k = t + beat, k + 1
        return (y * np.sin(2 * np.pi * 1500 * tt) + 0.05 * np.sin(2 * np.pi * 220 * tt)).astype(np.float32)

    tb = {b: fa.tempo_block(click_loop(b), None)["bpm_refined"] for b in (90, 128, 174)}
    expect("速度: 90 / 128 / 174 BPM 节拍循环估计误差 < 1.5%", all(v and abs(v - b) / b < 0.015 for b, v in tb.items()), tb)
    slow = fa.tempo_block(click_loop(72), 72)
    expect("速度: 72 BPM 估成整速或倍速时，照做项记为 exact / half_or_double（倍速不判为没照做）", slow["bpm_match"] in ("exact", "half_or_double"), slow["bpm_refined"])
    off = fa.tempo_block(click_loop(100), 120)
    expect("速度: 声明 120、实际 100 BPM → bpm_match = miss", off["bpm_match"] == "miss", off["bpm_refined"])

    # ---- 转调：C 大调 40 s 再 D 大调 40 s
    d_loop = [((r + 2) % 12, m) for r, m in C_LOOP]
    mod = song([(C_LOOP * 5, verse), (d_loop * 5, verse)], seed=21)
    write_wav(tmp / "modulate.wav", mod, SR, "PCM_24")
    k = fa.audit(tmp / "modulate.wav")
    w = k["key"]["windows"]
    ch = [x for x in k["key"]["changes"] if x["from"] == "C major" and x["to"] == "D major"]
    expect("分窗调: 第一窗 C major，最后一窗 D major", w and w[0]["key"] == "C major" and w[-1]["key"] == "D major", [x["key"] for x in w])
    expect("分窗调: 测出 C → D 转调，时间在 30–50 s", k["key"]["modulation_detected"] and ch and 30 <= ch[0]["t_s"] <= 50, k["key"]["changes"])

    # ---- midi_sketch
    plan = {"title": "t", "bpm": 120, "meter": "4/4", "key": "C", "mode": "major", "sections": [
        {"name": "Verse", "bars": 4, "chords": ["I", "vi", "IV", "V"], "bass": "root", "melody": "E4:1 G4:1 r:1 A4:1 G4:4"},
        {"name": "Chorus", "bars": 4, "key": "D", "chords": ["I V", "vi IV"], "bass": "pulse"},
    ]}
    rep = ms.make(plan, tmp / "midi", "t")
    mid = parse_midi((tmp / "midi" / "t.mid").read_bytes())
    tr = mid["tracks"]
    exp_piano = 4 * 3 + 8 * 3
    exp_bass = 4 + 4 * 4
    expect("MIDI: Type 1，4 轨（指挥 + 钢琴 + 贝斯 + 旋律），480 PPQ", mid["format"] == 1 and mid["ntrks"] == 4 == len(tr) and mid["division"] == 480, (mid["format"], mid["ntrks"], len(tr)))
    expect(f"MIDI: 钢琴 {exp_piano} 个音、贝斯 {exp_bass} 个、旋律 4 个，开关成对", [t["note_on"] for t in tr[1:]] == [exp_piano, exp_bass, 4]
           and all(t["note_on"] == t["note_off"] for t in tr), [(t["note_on"], t["note_off"]) for t in tr])
    keysig = [m for m in tr[0]["meta"] if m[1] == 0x59]
    expect("MIDI: 调号事件 C 大调 → D 大调（sf 0 → 2）", [struct.unpack(">b", m[2][:1])[0] for m in keysig] == [0, 2], keysig)
    expect("MIDI: 所有轨在同一 tick 结束（8 小节 = 15360 tick）", {t["end_tick"] for t in tr} == {8 * 4 * 480}, [t["end_tick"] for t in tr])
    import soundfile as sf

    info = sf.info(str(tmp / "midi" / "t_preview.wav"))
    expect(f"预听 WAV: 时长 = 8 小节 × 2 s + 尾巴 {ms.RENDER_TAIL_S} s", abs(info.frames / info.samplerate - (16.0 + ms.RENDER_TAIL_S)) < 0.01, info.frames / info.samplerate)
    pv = fa.audit(tmp / "midi" / "t_preview.wav")
    expect("预听 WAV 回测: 渲染出来的音频能估出调（不报错）", (pv["key"]["global"] or {}).get("key") is not None, (pv["key"]["global"] or {}).get("key"))

    def names(sym, key="C", mode="major"):
        c = ms.resolve_chord(sym, ms.parse_pc(key), mode)
        return [ms.NAMES[(c["root"] + i) % 12] for i in c["intervals"]]

    expect("和弦: C 大调 V7 = G B D F", names("V7") == ["G", "B", "D", "F"], names("V7"))
    expect("和弦: D dorian 的 IV = G 大三", names("IV", "D", "dorian") == ["G", "B", "D"], names("IV", "D", "dorian"))
    expect("和弦: A 小调 i = A C E，bVII = G 大三", names("i", "A", "minor") == ["A", "C", "E"] and names("bVII", "A", "minor") == ["G", "B", "D"], "")
    expect("和弦: F#m7 / Bbmaj7 / V/V", names("F#m7") == ["F#", "A", "C#", "E"] and names("Bbmaj7") == ["Bb", "D", "F", "A"] and names("V/V") == ["D", "F#", "A"], "")
    bad = False
    try:
        ms.build({"bpm": 120, "sections": [{"name": "x", "bars": 1, "chords": ["Xyz"]}]})
    except ms.PlanError:
        bad = True
    expect("计划: 看不懂的和弦给出明确错误", bad, "")

    # ---- transcribe 对齐（假转写）
    for n, good, d in tc.self_check():
        expect("转写对齐: " + n, good, d)
    return res


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true", help="保留临时目录")
    args = ap.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="sp-audio-"))
    try:
        res = run(tmp)
    finally:
        if args.keep:
            print("保留目录:", tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    width = max(len(n) for n, _, _ in res)
    for n, ok, d in res:
        print(f"[{'PASS' if ok else 'FAIL'}] {n:<{width}}" + ("" if ok else f"  {d[:600]}"))
    bad = [n for n, ok, _ in res if not ok]
    print(f"\n音频自测: {len(res) - len(bad)}/{len(res)} 通过" + (f"；失败: {bad}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
