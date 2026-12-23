"""selftest_notes.py — 扒带、扒谱的自测（sp.py notes、sp.py score）。

用法
  python selftest_notes.py            合成一首已知音符的短歌，从头到尾跑一遍，再查时值拆分、偏移、摇摆、读写一致
  python selftest_notes.py --fast     不碰独立环境、MuseScore、LilyPond

只用合成音频，写在系统临时目录，跑完删掉。独立环境或工具不在的项目打印 [SKIP]，不算失败。末行：扒带扒谱自测: N/M 通过。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import random
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import notes as nt  # noqa: E402
import score_build as sb  # noqa: E402
from audio_to_midi import parse_smf  # noqa: E402
from common import read_json, utf8_stdio, write_json, write_wav  # noqa: E402

SR = 44100
BPM, T0, OFFSET = 104.0, 0.5, 0.2137     # 速度；第 1 小节第 1 拍在音频里的时间；Suno MIDI 比音频早多少
BEAT = 60.0 / BPM
R: list[tuple[bool, str]] = []


def ok(name: str, cond, detail="") -> None:
    R.append((bool(cond), name))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  {detail}" if detail != "" else ""))


def skip(name: str, why: str) -> None:
    print(f"[SKIP] {name}  {why}")


# ------------------------------------------------------------------ 合成
def at(b: float) -> float:
    return T0 + b * BEAT


def tone(pitch: float, dur: float, harm, attack=0.012, decay=0.0, vib=0.0) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 440 * 2 ** ((pitch - 69 + vib * np.sin(2 * np.pi * 5.5 * t) * np.clip((t - 0.15) / 0.1, 0, 1)) / 12)
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = sum(a * np.sin(k * ph) for k, a in enumerate(harm, 1))
    env = np.minimum(1, t / attack) * np.minimum(1, (dur - t) / 0.02) * (np.exp(-t / decay) if decay else 1)
    return y * env


def song(rng) -> dict:
    """16 小节 4/4，A 小调：Am F C G。返回每轨的真值 [(拍, 拍长, 音高)] 和鼓 [(拍, 音高)]。"""
    chords = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]
    roots = [33, 29, 36, 31]
    motif = [(0, 1, 0), (1, 0.5, 1), (1.5, 0.5, 2), (2, 1.5, 1), (3.5, 0.5, 0)]
    motif2 = [(0, 0.5, 2), (0.5, 0.5, 1), (1, 0.75, 0), (1.75, 0.25, 1), (2, 2, 2)]
    lead, bass, keys, drums = [], [], [], []
    for bar in range(16):
        c = chords[bar % 4]
        for b, d, i in (motif, motif2)[bar % 2]:
            lead.append((bar * 4 + b, d, c[i] + 12))
        bass += [(bar * 4, 1.5, roots[bar % 4]), (bar * 4 + 2, 1, roots[bar % 4]), (bar * 4 + 3, 1, roots[bar % 4] + 7)]
        for b in (0, 2):
            keys += [(bar * 4 + b, 2, p) for p in c]
        for k in range(8):
            drums.append((bar * 4 + k / 2, 42))
        drums += [(bar * 4, 36), (bar * 4 + 2, 36), (bar * 4 + 2.5, 36), (bar * 4 + 1, 38), (bar * 4 + 3, 38)]
    return {"lead": lead, "bass": bass, "keys": keys, "drums": sorted(drums)}


def synth(rng, s: dict) -> dict[str, np.ndarray]:
    n = int((at(64) + 1.5) * SR)
    out = {k: np.zeros(n) for k in ("lead_vocals", "bass", "keyboard", "drums")}

    def add(k, t, y, g):
        i = int(round(t * SR))
        out[k][i:i + y.size] += g * y[:max(0, n - i)]

    for b, d, p in s["lead"]:
        add("lead_vocals", at(b), tone(p, d * BEAT - 0.03, (1, 0.5, 0.33, 0.2, 0.1), 0.015, 0, 0.25), 0.25)
    for b, d, p in s["bass"]:
        add("bass", at(b), tone(p, d * BEAT - 0.02, (1, 0.6, 0.3, 0.15), 0.006, 0.9), 0.35)
    for b, d, p in s["keys"]:
        add("keyboard", at(b), tone(p, d * BEAT - 0.02, (1, 0.4, 0.2, 0.1), 0.004, 1.2), 0.15)
    for b, p in s["drums"]:
        if p == 36:
            t = np.arange(int(0.18 * SR)) / SR
            y = np.sin(2 * np.pi * (52 * t + 90 * 0.02 * (1 - np.exp(-t / 0.02)))) * np.exp(-t / 0.06) + 0.05 * rng.standard_normal(t.size) * np.exp(-t / 0.003)
            g = 0.8
        elif p == 38:
            t = np.arange(int(0.2 * SR)) / SR
            nz = np.diff(rng.standard_normal(t.size + 1)) * 0.4 + 0.5 * rng.standard_normal(t.size)
            y = 0.6 * np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.05) + 0.5 * nz * np.exp(-t / 0.07)
            g = 0.5
        else:
            t = np.arange(int(0.08 * SR)) / SR
            nz = np.diff(np.diff(np.diff(rng.standard_normal(t.size + 3))))
            y, g = 0.3 * nz * np.exp(-t / 0.015), 0.10
        add("drums", at(b), y * np.minimum(1, (t[-1] - t) / 0.01), g)
    return out


def suno_mid(notes, drum: bool, shift: float) -> bytes:
    """和 Suno 分轨 MIDI 同样的写法：时间比音频早 shift 秒。"""
    k = nt.PPQ / BEAT
    ns = [{"t0": max(0, round((at(b) - shift) * k)), "t1": max(1, round((at(b + d) - shift) * k)), "pitch": p, "vel": 90} for b, d, p in notes]
    return nt.smf_bytes([{"name": "x", "program": 0, "ch": 9 if drum else 0, "notes": ns}], [(0, BEAT * 1e6)])


def run(fn, argv) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = fn([str(a) for a in argv])
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 2
    return code, buf.getvalue()


def note_hits(got: list[dict], truth, tol=0.05) -> float:
    """音高一样、起点差 tol 秒以内才算对；分母取两边多的那个，多出来的音也扣分。"""
    left = [(at(b), p) for b, _, p in truth]
    n = 0
    for g in got:
        k = next((i for i, (t, p) in enumerate(left) if p == g["pitch"] and abs(t - g["on"]) <= tol), None)
        if k is not None:
            left.pop(k)
            n += 1
    return n / max(len(truth), len(got), 1)


# ------------------------------------------------------------------ 一项一项
def t_offset(rng):
    worst = 0.0
    for k in range(6):
        off = [0.164, 0.2375, -0.31, 0.0, 0.871, 0.05][k]
        g = np.arange(0, 60, 0.31)
        m = np.sort(rng.choice(g, 90, replace=False)) + rng.normal(0, 0.002, 90)
        kept = m[rng.random(90) < 0.85]  # 漏掉一成半，另加 25 个不相干的起音
        a = np.sort(np.concatenate([kept + off + rng.normal(0, 0.003, kept.size), rng.uniform(0, 60, 25)]))
        a = a[a > 0]
        r = nt.estimate_offset([{"name": "鼓", "audio": a, "audio_w": np.ones(a.size), "midi": m, "midi_w": np.ones(m.size), "weight": 1.0}])
        worst = max(worst, abs(r["offset_s"] - off))
    ok("偏移：六种已知偏移，误差小于 5 毫秒", worst < 0.005, f"最大 {worst * 1000:.2f} 毫秒")


def t_grid():
    # 漂移的速度、漏拍、多拍
    b = np.arange(200)
    true = 0.7 + np.cumsum(np.concatenate([[0], 0.6 + 0.012 * np.sin(np.arange(199) / 25)]))
    seen = np.round(true / 0.02) * 0.02  # beat_this 的帧长 20 毫秒
    seen = np.delete(seen, [40, 41, 120])
    seen = np.sort(np.append(seen, [true[77] + 0.2]))
    idx, t = nt.regularize(seen)
    ok("规整拍子：补漏拍、丢多拍，序号对", np.array_equal(idx.astype(int), np.delete(b, [40, 41, 120])))
    down = true[2::4]
    perc = np.sort(np.concatenate([true, (true[:-1] + true[1:]) / 2]))
    grid, info = nt.build_grid({"beats": list(seen), "downbeats": list(down), "source": "beat_this"}, None, perc, float(true[-1] + 1))
    err = np.abs(grid.time(np.arange(0, 190)) - true[2:192])
    ok("速度漂移的歌：网格误差中位数小于 6 毫秒，第 1 小节对", np.median(err) < 0.006 and abs(float(grid.time(0)) - true[2]) < 0.02 and not info["steady"], f"中位数 {np.median(err) * 1000:.1f} 毫秒，最大 {err.max() * 1000:.1f} 毫秒")
    straight = np.arange(0, 40, 0.5)
    sw = np.where(np.arange(80) % 2, straight + 0.14, straight) + np.random.default_rng(3).normal(0, 0.008, 80)
    tri = np.arange(0, 30, 1 / 3)
    f1, f2, f3 = nt.decide_feel(straight), nt.decide_feel(sw), nt.decide_feel(tri)
    ok("律动：直八分、摇摆 0.64、三连音分得开", (f1["feel"], f2["feel"], f3["feel"]) == ("16", "swing8", "triplet") and abs(f2["swing8"]["ratio"] - 0.64) < 0.015, f"{f1['feel']} {f2['feel']} {f2['swing8']['ratio']} {f3['feel']}")
    g = nt.Grid([0, 1], [1.0, 1.5])
    q, _ = nt.quantize([nt.note(g.time(x), g.time(x + 0.4), 60) for x in sw], g, "swing8", 0.64, "mono", 1.0)
    ok("摇摆：谱上写成直的八分，daw 版放回摇摆的位置", all(n["q0"] % 240 == 0 for n in q) and all(abs((n["d0"] % 1) - (0.0 if n["q0"] % 480 == 0 else 0.64)) < 0.01 for n in q))


def t_values():
    rnd = random.Random(7)
    bad, lost, total = [], 0, 0
    for case in range(60):
        bpb = rnd.choice([2, 3, 4, 4, 5, 6])
        step = rnd.choice([120, 120, 160])
        ev, p = [], rnd.choice([0, -480, -360 if step == 120 else -320, -960])
        end = bpb * 480 * 8
        while p < end:
            p += step * rnd.choice([0, 0, 0, 1, 2, 5])
            d = step * rnd.choice([1, 1, 2, 2, 3, 4, 6, 7, 11, 16])
            ev.append({"t0": p, "t1": p + d, "notes": [{"pitch": rnd.randint(50, 75), "vel": 80} for _ in range(1)]})
            p += d
        bars = sb.make_bars(ev[0]["t0"], ev[-1]["t1"], bpb * 480)
        part = {"name": "x", "program": 0, "drums": False, "staves": [{"clef": ("G", 2, 0), "events": ev}]}
        xml = sb.musicxml("t", [part], bars, bpb, {"fifths": rnd.randint(-6, 6), "mode": "major"}, 100, [], [], None)
        c = sb.check_musicxml(xml)
        bad += c["problems"]
        root = ET.fromstring(xml)
        got = sum(int(n.find("duration").text) for n in root.iter("note") if n.find("pitch") is not None)
        lost += abs(got * sb.TICK - sum(e["t1"] - e["t0"] for e in ev))
        total += c["measures"]
    ok(f"时值拆分：60 组随机节奏（含弱起、三连音、2 到 6 拍）{total} 小节，每小节时值之和等于拍号，连音线成对", not bad, bad[:2] or "")
    ok("时值拆分：音符总时值一个 tick 都没丢", lost == 0, lost)
    xml = sb.musicxml("t", [part], bars, bpb, {"fifths": 0, "mode": "major"}, 100, [], [], None)
    broken = xml.replace(b"<duration>6</duration>", b"<duration>7</duration>", 1) if b"<duration>6</duration>" in xml else xml.replace(b"<duration>8</duration>", b"<duration>9</duration>", 1)
    ok("自检查得出错：故意改坏一个时值会报", bool(sb.check_musicxml(broken)["problems"]))
    ok("音名：降 A 大调的 61 写成 Db4，E 大调的 61 写成 C#4，A 小调的升七写成 G#", sb.spell(61, -4) == ("D", -1, 4) and sb.spell(61, 4) == ("C", 1, 4) and sb.spell(68, 0) == ("G", 1, 4))
    txt, _ = sb.jianpu("题", [{"t0": 480, "t1": 720, "notes": [{"pitch": 57}]}, {"t0": 720, "t1": 1680, "notes": [{"pitch": 71}]}, {"t0": 1680, "t1": 1920, "notes": [{"pitch": 68}]}], 4, {"fifths": 0, "mode": "minor", "tonic": "A"}, 90,
                       [{"t": 0, "root": "A", "quality": "min"}], [{"name": "主歌", "bar": 1}], 1920)
    body = [x for x in txt.splitlines() if x.startswith("0")]
    ok("简谱：小调写 6=A，升五级写 #5，八度点、跨拍连音线、时值都对", "6=A" in txt and "chords=a4*4:m" in txt and body and body[0].startswith('0 ^"主歌" q6, q7 ~') and "#5" in body[0] and not sb.check_jianpu(txt, 4), body[0] if body else txt)


def t_clean():
    n = nt.note
    raw = [n(1.0, 1.5, 60, 90), n(1.52, 2.0, 60, 80), n(1.0, 1.5, 72, 40), n(2.0, 2.03, 64, 90), n(3.0, 3.4, 20, 90), n(4.0, 4.5, 64, 90), n(4.0, 4.5, 67, 90), n(5, 5.5, 62, 88), n(6, 6.4, 65, 90)]
    c, st = nt.clean(raw, "keyboard", np.array([1.0, 4.0]))
    got = sorted((x["pitch"], round(x["on"], 2)) for x in c)
    ok("清理：碎片合并、八度鬼音、短音、越界移八度各管各的", got == [(32, 3.0), (60, 1.0), (62, 5.0), (64, 4.0), (65, 6.0), (67, 4.0)] and st.get("碎片合并") == 1 and st.get("八度和泛音鬼音") == 1 and st.get("短音删掉") == 1, st)
    m = nt.to_mono([n(0, 1, 60, 80), n(0.5, 1.5, 64, 100), n(1.2, 1.4, 67, 60)])
    ok("单音化：任何时刻只有一个音，力度高的留下", [(x["pitch"], x["on"], x["off"]) for x in m] == [(60, 0, 0.5), (64, 0.5, 1.5)], m)
    ok("英文音节：holding hol-ding，every ev-ery，light 不拆", sb.syllables("holding,") == ["hol", "ding,"] and sb.syllables("Every") == ["Ev", "ery"] and sb.syllables("light") == ["light"] and sb.syllables("爱") == ["爱"], sb.syllables("holding,"))


def t_flow(tmp: Path, fast: bool):
    rng = np.random.default_rng(11)
    s = song(rng)
    d = tmp / "stems"
    d.mkdir()
    y = synth(rng, s)
    for k, v in y.items():
        write_wav(d / f"{k}.wav", np.stack([v, v], 1).astype(np.float32), SR)
    mix = sum(y.values())
    write_wav(tmp / "mix.wav", (np.stack([mix, mix], 1) / max(1, np.abs(mix).max())).astype(np.float32), SR)
    (d / "Song (Keyboard).mid").write_bytes(suno_mid(s["keys"], False, OFFSET))
    (d / "Song (Drums).mid").write_bytes(suno_mid([(b, 0.1, p) for b, p in s["drums"]], True, OFFSET))
    chars = "天黑以前我把灯点亮等你从远方慢慢走回来"
    words = [{"word": chars[i % len(chars)], "start": at(b) + 0.03, "end": at(b + dd)} for i, (b, dd, _) in enumerate(s["lead"])]
    write_json(tmp / "words.json", {"segments": [{"start": words[i]["start"], "end": words[i + 9]["end"], "text": "".join(w["word"] for w in words[i:i + 10]), "words": words[i:i + 10]} for i in range(0, 80, 10)]})

    out = tmp / "out"
    code, txt = run(nt.main, [d, "--mix", tmp / "mix.wav", "--words", tmp / "words.json", "--out", out, "--no-model", "--first-downbeat", T0])
    ok("从头到尾：不用独立环境也跑得完，返回 0", code == 0, txt[-400:] if code else "")
    if code:
        return
    nj, bj, cj, rj = (read_json(out / f) for f in ("notes.json", "beats.json", "chords.json", "notes-report.json"))
    ok("网格：速度误差小于 0.1 BPM，第 1 小节误差小于 10 毫秒", abs(bj["bpm"] - BPM) < 0.1 and abs(bj["first_downbeat_s"] - T0) < 0.010, f"{bj['bpm']} BPM，{bj['first_downbeat_s']} 秒")
    ok("Suno MIDI 的偏移误差小于 5 毫秒", abs(bj["suno_midi_offset_s"] - OFFSET) < 0.005, f"求得 {bj['suno_midi_offset_s']}，真值 {OFFSET}")
    ok("beats.json 沿用 chords.json 的字段", {"bpm", "bpm_source", "meter", "beats_per_bar", "first_downbeat_index", "beats", "bar_starts", "duration_s"} <= set(bj) and {"segments", "key", "beat_chords", "bar_starts"} <= set(cj))
    acc = {k: note_hits(nj["tracks"][r], s[k]) for k, r in (("lead", "lead_vocals"), ("bass", "bass"), ("keys", "keyboard"))}
    ok("音符准确率：主唱、贝斯、键盘都不低于 95%", min(acc.values()) >= 0.95, " ".join(f"{k} {v:.1%}" for k, v in acc.items()) + f"（来源 {', '.join(rj['tracks'][r]['engine'] for r in ('lead_vocals', 'bass', 'keyboard'))}）")
    truth = {(round(b * 480), {"36": "kick", "38": "snare", "42": "hat"}[str(p)]) for b, p in s["drums"]}
    m, sr = nt.mono_of(d / "drums.wav")
    hits = nt.classify_hits(m, sr, nt.find_onsets(m, sr, "drums")[0])
    loc = {(round((n["on"] - T0) / BEAT * 4) * 120, nt.drum_family(n["pitch"])) for n in hits}
    p_, r_ = len(loc & truth) / len(loc), len(loc & truth) / len(truth)
    ok("鼓分类：底鼓、军鼓、镲的 F 值不低于 0.95", 2 * p_ * r_ / (p_ + r_) >= 0.95, f"查准 {p_:.3f} 查全 {r_:.3f}")
    q = {(n["q0"], n["pitch"]) for n in nj["tracks"]["lead_vocals"] if not n.get("score_skip")}
    t = {(round(b * 480), p) for b, _, p in s["lead"]}
    ok("量化：主唱记谱版的位置和真值一致的不低于 95%", len(q & t) / len(t) >= 0.95, f"{len(q & t)}/{len(t)}")
    ok("调：判成 A 小调或它的关系大调", cj["key"]["name"] in ("A minor", "C major"), cj["key"]["name"])
    real = [x["chord"] for x in cj["segments"] if x["chord"] != "N"]
    ok("和弦：Am F C G 循环", len(real) >= 14 and [c.replace("m7", "m").replace("maj7", "") for c in real[:4]] == ["Am", "F", "C", "G"], real[:6])
    # MIDI 写了再读
    back = parse_smf(out / "daw.mid")
    chans = {}
    for n in back["notes"]:
        chans.setdefault(n["ch"], []).append(n)
    ntot = sum(len(v) for v in nj["tracks"].values())
    ok("daw.mid 读回来：音符数一样，鼓在第 10 通道，没有警告", back["n_notes"] == ntot and 9 in chans and not back["warnings"], f"{back['n_notes']}/{ntot} {back['warnings'][:2]}")
    lead = sorted(n["s0"] for n in chans[0])
    want = sorted(at(b) for b, _, _ in s["lead"])
    ok("daw.mid 对着音频 0 秒：主唱起点误差中位数小于 10 毫秒", len(lead) == len(want) and np.median(np.abs(np.array(lead) - want)) < 0.010, f"{np.median(np.abs(np.array(lead[:len(want)]) - want[:len(lead)])) * 1000:.1f} 毫秒")
    sc = parse_smf(out / "score.mid")
    ok("score.mid 读回来：全在十六分格上，一个速度、一个拍号", all(n["t0"] % 120 == 0 for n in sc["notes"]) and len(sc["tempos"]) == 1 and len(sc["time_signatures"]) == 1, f"速度 {len(sc['tempos'])} 个")
    single = parse_smf(out / "score" / "lead_vocals.mid")
    ok("单轨 MIDI 和合并 MIDI 里的那一轨一样", [(n["t0"], n["t1"], n["pitch"]) for n in single["notes"]] == [(n["t0"], n["t1"], n["pitch"]) for n in sorted((x for x in sc["notes"] if x["ch"] == 0), key=lambda x: x["t0"])])
    ok("报告：每条轨有来源、吻合度、清理数，三道固定选择题", all({"engine", "fit", "cleaning", "candidates"} <= set(v) for v in rj["tracks"].values()) and [x["id"] for x in rj["questions"]][:3] == ["melody", "chords", "bar1"] and all(len(x["options"]) <= 3 for x in rj["questions"]))
    ok("三段试听写出来了", all((out / v["file"]).stat().st_size > 10000 for v in rj["listen"].values()) and len(rj["listen"]) == 3)

    # 谱
    tools = {} if fast else {k: __import__("studio_tools").tool(k) for k in ("musescore", "lilypond", "notes_python")}
    pdf = bool(tools.get("musescore") and tools.get("lilypond") and tools.get("notes_python"))
    code, txt = run(sb.main, [out, "--title", "自测", "--parts", "lead,bass,drums,keys,chords,jianpu,full", "--words", tmp / "words.json"] + (["--pdf"] if pdf else []))
    ok("扒谱：返回 0", code == 0, txt[-400:] if code else "")
    S = out / "score_sheets"
    sr_ = read_json(S / "score-report.json", {})
    ok("歌词对音：匹配率不低于 95%", sr_.get("lyrics", {}).get("match_rate", 0) >= 0.95, sr_.get("lyrics", {}).get("match_rate"))
    files = [S / f"{x}.musicxml" for x in ("lead", "bass", "drums", "keys", "full")]
    probs = {f.name: sb.check_musicxml(f.read_bytes())["problems"] for f in files if f.is_file()}
    ok("MusicXML：五份都能被标准库解析，每小节时值正确", len(probs) == 5 and not any(probs.values()), {k: v[:1] for k, v in probs.items() if v} or "")
    root = ET.parse(S / "lead.musicxml").getroot()
    ly = "".join(x.text for x in root.iter("text"))
    ok("主旋律谱：有调号、拍号、速度、和弦符号，歌词的字和顺序对", root.find(".//key/fifths").text == "0" and root.find(".//time/beats").text == "4" and root.find(".//per-minute") is not None and len(list(root.iter("harmony"))) >= 14 and ly[:12] == chars[:12], ly[:12])
    dr = ET.parse(S / "drums.musicxml").getroot()
    pos = {(n.find("unpitched/display-step").text + n.find("unpitched/display-octave").text, (n.findtext("notehead") or "normal")) for n in dr.iter("note") if n.find("unpitched") is not None}
    ok("鼓谱：底鼓 F4、军鼓 C5、闭镲 G5 叉头", {("F4", "normal"), ("C5", "normal"), ("G5", "x")} <= pos and dr.find(".//clef/sign").text == "percussion", pos)
    jp = (S / "jianpu.txt").read_text(encoding="utf-8")
    ok("简谱文本：每小节时值对，歌词行在", not sb.check_jianpu(jp, 4) and "\nL: " in jp, sb.check_jianpu(jp, 4)[:2] or "")
    chart = (S / "chord_chart.txt").read_text(encoding="utf-8")
    ok("和弦谱：四小节一行，有字母版和级数版", "  1 | Am" in chart and (S / "chord_chart_roman.txt").is_file())
    if pdf:
        need = [S / f"{x}.pdf" for x in ("lead", "bass", "drums", "keys", "full", "jianpu")]
        ok("PDF：六份都写出来了", all(f.is_file() and f.read_bytes()[:4] == b"%PDF" for f in need), [f.name for f in need if not f.is_file()] or "")
    else:
        skip("PDF 导出", "--fast" if fast else "缺 MuseScore、LilyPond 或 .venv-notes")
    old = sb.export
    try:  # 装作没有 MuseScore
        import studio_tools

        real_tool = studio_tools.tool
        studio_tools.tool = lambda k: None if k == "musescore" else real_tool(k)
        code, _ = run(sb.main, [out, "--parts", "bass", "--pdf", "--out", tmp / "nopdf"])
        ok("没有 MuseScore：返回 3，MusicXML 照出", code == 3 and (tmp / "nopdf" / "bass.musicxml").is_file(), code)
    finally:
        studio_tools.tool, sb.export = real_tool, old

    # 独立环境
    import studio_tools

    if fast:
        skip("独立环境（beat_this、PESTO、basic-pitch）", "--fast")
        return
    npy, bpy, ck = studio_tools.tool("notes_python"), studio_tools.tool("bp_python"), nt.beat_checkpoint()
    if not (npy and bpy and ck):
        skip("独立环境（beat_this、PESTO、basic-pitch）", "缺 " + "、".join(n for n, v in ((".venv-notes", npy), (".venv-bp", bpy), ("beat_this 权重", ck)) if not v))
        return
    for f in d.glob("*.mid"):
        f.unlink()
    out2 = tmp / "out2"
    code, txt = run(nt.main, [d, "--mix", tmp / "mix.wav", "--out", out2, "--no-preview"])
    ok("用独立环境、没有 Suno MIDI：返回 0，没有跑挂的引擎", code == 0 and "没跑通" not in txt, txt[-500:] if code or "没跑通" in txt else "")
    if code:
        return
    nj, bj, rj = (read_json(out2 / f) for f in ("notes.json", "beats.json", "notes-report.json"))
    ph = (bj["first_downbeat_s"] - T0) / BEAT
    ok("beat_this：速度误差小于 0.5 BPM，拍子落在真拍上 25 毫秒以内", abs(bj["bpm"] - BPM) < 0.5 and abs(ph - round(ph)) * BEAT < 0.025, f"{bj['bpm']} BPM，第 1 小节 {bj['first_downbeat_s']} 秒")
    acc = {k: note_hits(nj["tracks"][r], s[k]) for k, r in (("lead", "lead_vocals"), ("bass", "bass"), ("keys", "keyboard"))}
    ok("音符准确率（PESTO、YIN、basic-pitch）：主唱、贝斯不低于 90%，键盘不低于 75%", acc["lead"] >= 0.9 and acc["bass"] >= 0.9 and acc["keys"] >= 0.75, " ".join(f"{k} {v:.1%}（{rj['tracks'][r]['engine']}）" for (k, v), r in zip(acc.items(), ("lead_vocals", "bass", "keyboard"))))


def t_cli(tmp: Path):
    names = {"x_vocals.wav": "lead_vocals", "x_drums.wav": "drums", "x_bass.wav": "bass", "x_guitar.wav": "guitar", "x_piano.wav": "keyboard", "x_other.wav": "other", "x_instrumental.wav": "instrumental", "Song (Synth).wav": "synth", "bass.wav": "bass"}
    got = {k: nt.role_of(tmp / k, tmp) for k in names}
    ok("认分轨名字：sp.py separate、Suno 下载、05_stems 三种写法", got == names, {k: v for k, v in got.items() if v != names[k]} or "")
    (tmp / "empty").mkdir()
    pj = tmp / "pj"
    (pj / "inbox" / "x stems").mkdir(parents=True)
    (pj / "project.json").write_text("{}", encoding="utf-8")
    ok("项目 inbox 里的分轨，结果写到 10_transcription，不留在 inbox", nt.beside(pj / "inbox" / "x stems", "x stems_notes") == pj.resolve() / "10_transcription" / "x stems_notes" and nt.beside(tmp / "a", "a_notes") == tmp / "a_notes")
    ok("参数不对返回 2：空目录、坏的 --bpm、没跑过 notes 的目录、不认识的 --parts", [run(nt.main, [tmp / "empty"])[0], run(nt.main, [tmp / "empty", "--bpm", 5])[0], run(sb.main, [tmp / "empty"])[0], run(sb.main, [tmp / "out", "--parts", "xx"])[0]] == [2, 2, 2, 2])
    write_wav(tmp / "Song (Guitar).wav", np.zeros((SR * 6, 1), np.float32) + 0.1 * np.sin(np.arange(SR * 6) * 0.05)[:, None].astype(np.float32), SR)
    ok("只有吉他又不许用模型：返回 3", run(nt.main, [tmp / "Song (Guitar).wav", "--no-model", "--bpm", 120, "--no-preview"])[0] == 3)


def main(argv=None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_notes.py", description="扒带、扒谱自测", epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fast", action="store_true", help="不碰独立环境、MuseScore、LilyPond")
    a = ap.parse_args(argv)
    R.clear()
    rng = np.random.default_rng(5)
    with tempfile.TemporaryDirectory(prefix="sp-notes-test-") as td:
        for fn, args in ((t_offset, (rng,)), (t_grid, ()), (t_values, ()), (t_clean, ()), (t_flow, (Path(td), a.fast)), (t_cli, (Path(td),))):
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001
                import traceback

                ok(f"{fn.__name__} 没跑完", False, f"{type(e).__name__}: {e}\n{traceback.format_exc()[-900:]}")
    good = sum(x for x, _ in R)
    print(f"扒带扒谱自测: {good}/{len(R)} 通过")
    return 0 if good == len(R) else 1


if __name__ == "__main__":
    sys.exit(main())
