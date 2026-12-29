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


def t_dettato():
    """补法一样一样来，都不要模型。"""
    import notes_dettato as nd

    n, sr = nt.note, SR
    # 低音弦：E1 的二次谐波比基频响，会被听成 E2；真的 E2 不动
    low = tone(28, 0.8, (0.35, 1.0, 0.45, 0.3, 0.2, 0.1), 0.006, 0.5)
    high = tone(40, 0.8, (1.0, 0.6, 0.3, 0.15, 0.1, 0.05), 0.006, 0.5)
    hum = high + 0.25 * tone(28, 0.8, (1.0,), 0.006, 0.5)  # 真的 E2，低八度漏进来一点别的声音（轻 12 分贝），也不能动
    m = np.concatenate([0.3 * low, np.zeros(sr // 5), 0.3 * high, np.zeros(sr // 5), 0.3 * hum])
    got, moved = nd.fix_octave([n(0.0, 0.8, 40, 80), n(1.0, 1.8, 40, 80), n(2.0, 2.8, 40, 80)], m, sr, 23)
    ok("dettato 贝斯：高八度的移下来，本来就对的不动", [x["pitch"] for x in got] == [28, 40, 40] and moved == 1 and type(moved) is int, f"{[x['pitch'] for x in got]} 移 {moved!r}")
    # 力度：同一个音轻 12 分贝，力度该是一半
    y = np.concatenate([g * tone(p, 0.5, (1, 0.5, 0.3, 0.2, 0.1, 0.05), 0.005, 0.3) for g, p in ((0.4, 60), (0.1, 60), (0.4, 64), (0.1, 64))])
    v = [x["vel"] for x in nd.velocity([n(i * 0.5, i * 0.5 + 0.45, p, 80) for i, p in enumerate((60, 60, 64, 64))], y, sr)]
    ok("dettato 力度：轻 12 分贝的音，力度是响的一半上下", all(0.4 < a / b < 0.6 for a, b in ((v[1], v[0]), (v[3], v[2]))) and max(v) > 100, v)
    s = nd.snap_hits([n(1.02, 1.1, 36, 90), n(2.05, 2.1, 38, 90)], np.array([1.0, 2.0]))
    ok("dettato 鼓：离起音 20 毫秒的贴过去，50 毫秒的不动", [round(x["on"], 3) for x in s] == [1.0, 2.05], [x["on"] for x in s])
    c, k = nd.one_cymbal([n(1.0, 1.1, 51, 90), n(1.01, 1.1, 42, 60), n(2.0, 2.1, 42, 90), n(1.0, 1.1, 36, 90)])
    ok("dettato 鼓：叮叮镲带出来的踩镲去掉，单独的踩镲留着", sorted((x["pitch"], x["on"]) for x in c) == [(36, 1.0), (42, 2.0), (51, 1.0)] and k == 1)
    # 低八度的音按住不放，上面弹八度（八度跳的贝斯）：奇次谐波是低音的，八度不能移下来
    for name, long in (("拖 50 毫秒", 0.3), ("拖 200 毫秒", 0.45), ("一直按着", 0.5)):
        y, ns = np.zeros(8 * sr), []
        for i in range(16):
            for p, on, dur, g in ((28, i * 0.5, long, 0.3), (40, i * 0.5 + 0.25, 0.24, 0.2)):
                z = g * tone(p, dur, (1.0, 0.6, 0.5, 0.3, 0.3, 0.15), 0.006)
                y[int(on * sr):int(on * sr) + z.size] += z[:y.size - int(on * sr)]
                ns.append(n(on, on + dur, p, 80))
        got, moved = nd.fix_octave(ns, y, sr, 23)
        ok(f"dettato 贝斯：低音{name}，上面 16 个八度一个都不移", moved == 0 and [x["pitch"] for x in got] == [28, 40] * 16, f"移了 {moved} 个")
    ns = [n(0, 2, 33, 100), n(0.5, 1.0, 45, 70, 0.6), n(1.0, 1.5, 52, 90, 0.6), n(2.0, 2.4, 33, 30), n(2.42, 2.9, 33, 95)]
    c, st = nd.tidy(ns, "bass")
    ok("dettato 贝斯：泛音去掉，留最低的；轻音不删，挨着的同音不合并，力度还是原来的", [(x["on"], x["pitch"], x["vel"]) for x in c] == [(0, 33, 100), (2.0, 33, 30), (2.42, 33, 95)], [(x["on"], x["pitch"], x["vel"]) for x in c])
    c, st = nd.tidy([n(i, i + 0.8, 33, 80, 0.9) for i in range(10)] + [n(i - 0.1, i + 0.95, 45, 60, 0.5) for i in range(1, 10)], "bass")
    ok("dettato 贝斯：泛音早 100 毫秒、晚停 150 毫秒，露出来的头尾不当新音，报告写去掉几个", [x["pitch"] for x in c] == [33] * 10 and 9 in st.values(), f"{[x['pitch'] for x in c]} {st}")
    c, _ = nd.tidy([n(i, i + 0.1, 60 + i, 20 if i == 3 else 90) for i in range(12)], "keyboard")
    ok("dettato 键盘：又轻又短的真音也留着（旧的清理会删）", len(c) == 12 and len(nt.clean([n(i, i + 0.1, 60 + i, 20 if i == 3 else 90) for i in range(12)], "keyboard")[0]) == 11, len(c))
    ok("dettato 优先：别的来源高出 LEAD 才换", nd.rank("dettato", 0.5) > nd.rank("pesto", 0.5 + nd.LEAD - 0.01) and nd.rank("dettato", 0.5) < nd.rank("pesto", 0.5 + nd.LEAD + 0.01))
    # 低音还在响时来了个高的：真弹的（音频里有新起音，或者模型很有把握）留住，低的停在那里、不再接回来；都没有就是泛音
    two = lambda onsets, conf=0.6: [(x["on"], x["off"], x["pitch"]) for x in nd.one_voice([n(0, 2.0, 33, 100, 0.9), n(1.0, 1.5, 45, 90, conf)], onsets)[0]]  # noqa: E731
    got = [two([0.0, 1.01]), two([0.0], 0.99), two([0.0])]
    ok("dettato 贝斯：低音还在响时真弹的高八度留住，低的就停在那里；没有起音、把握也不高的是泛音", got == [[(0, 1.0, 33), (1.0, 1.5, 45)]] * 2 + [[(0, 2.0, 33)]], got)
    fast = nd.one_voice([n(0, 0.2, 33, 100, 0.6), n(0.1, 0.3, 38, 90, 0.6)], [0.0, 0.1])[0]
    ok("dettato 贝斯：100 毫秒一个的快音，前一个拖着没停，也不当泛音", [x["pitch"] for x in fast] == [33, 38], [x["pitch"] for x in fast])
    last = (3.0, 4.0, 38, 0.9)
    for name, rows, onsets, want in (
            ("底鼓漏进来的 40 毫秒低音，不带走同时弹的真音，也不留下", [(1.0, 1.04, 31, 0.6), (1.0, 2.0, 40, 0.99)], [1.0], [(1.0, 2.0, 40)]),
            ("碎片正好低一个八度也一样", [(1.0, 1.04, 36, 0.6), (1.0, 2.0, 48, 0.99)], [1.0], [(1.0, 2.0, 48)]),
            ("长音里冒出来的碎片，不截断长音", [(1.0, 2.0, 40, 0.9), (1.5, 1.54, 31, 0.6)], [1.0, 1.5], [(1.0, 2.0, 40)]),
            ("同音高、晚 10 毫秒的碎片，长音还在", [(1.0, 2.0, 36, 0.9), (1.01, 1.05, 36, 0.5)], [1.0], [(1.0, 2.0, 36)]),
            ("同音高、落在长音中间、没有新起音的碎片，后半截还在", [(1.0, 2.0, 36, 0.9), (1.4, 1.5, 36, 0.5)], [1.0], [(1.0, 2.0, 36)]),
            ("同音高又弹了一下，是两个音，后一个响到原来停的地方", [(1.0, 2.0, 36, 0.9), (1.5, 1.7, 36, 0.9)], [1.0, 1.5], [(1.0, 1.5, 36), (1.5, 2.0, 36)]),
            ("同音高接着弹、前一个的尾巴多报了一点，没有新起音也还是两个音", [(1.0, 1.6, 36, 0.9), (1.55, 2.2, 36, 0.9)], [1.0], [(1.0, 1.55, 36), (1.55, 2.2, 36)])):
        got = [(x["on"], x["off"], x["pitch"]) for x in nd.tidy([n(a, b, p, 80, v) for a, b, p, v in (*rows, last)], "bass", np.array([*onsets, 3.0]))[0]]
        ok(f"dettato 贝斯：{name}", got == [*want, last[:3]], got)


@contextlib.contextmanager
def _worker(notes: dict, say=lambda: None):
    """dettato 换成假的小工人（notes: {轨: [[起, 止, 音高, 把握], …]}，值写成字符串就原样写进文件），别的独立环境当作没装。"""
    import notes_dettato as nd
    import studio_tools

    keep = (nd.ready, nt.run_worker, studio_tools.tool)

    def fake(py, script, job, logs, name, timeout=0):
        for f in job["files"]:
            x = notes[f["name"]]
            Path(f["out"]).write_text(x if isinstance(x, str) else json.dumps({"notes": x}), encoding="utf-8")
        say()
        return {"device": "fake", "seconds": 0}

    studio_tools.tool = lambda k: None if k in ("notes_python", "bp_python") else keep[2](k)
    nt.run_worker, nd.ready = fake, lambda: (Path("x"), Path("w"), None)
    try:
        yield
    finally:
        nd.ready, nt.run_worker, studio_tools.tool = keep


def _bass(tmp: Path, name: str, notes: list) -> Path:
    """写一条贝斯轨，notes: [(起秒, 时长, 音高)]。返回分轨目录。"""
    y = np.zeros(int((max(a + d for a, d, _ in notes) + 1) * SR))
    for a, d, p in notes:
        z = 0.3 * tone(p, d, (1.0, 0.6, 0.5, 0.3, 0.3, 0.15), 0.006, 1.5)
        y[int(a * SR):int(a * SR) + z.size] += z
    (tmp / name).mkdir()
    write_wav(tmp / name / "bass.wav", np.stack([y, y], 1).astype(np.float32), SR)
    return tmp / name


def t_dettato_bass(tmp: Path):
    """整条命令走贝斯：八度跳留得住，泛音去得掉，改了几个写在表里；音太少的来源不参加评选；一条轨坏了就都不用。"""
    def go(d, out, *args):
        code, txt = run(nt.main, [d, "--mix", d / "bass.wav", "--out", tmp / out, "--bpm", BPM, "--first-downbeat", T0, "--no-preview", *args])
        md = tmp / out / "notes-report.md"
        return code, txt, read_json(tmp / out / "notes.json", {}), read_json(tmp / out / "notes-report.json", {}), md.read_text(encoding="utf-8") if md.is_file() else ""

    lands = lambda nj, want: sum(any(x["pitch"] == p and abs(x["on"] - a) < 0.04 for x in nj.get("tracks", {}).get("bass", [])) for a, _, p in want)  # noqa: E731
    roots = [28, 33, 31, 29]
    octs = [(at(b + h), d * BEAT, roots[b // 4 % 4] + u) for b in range(32) for h, d, u in ((0, 0.9, 0), (0.5, 0.4, 12))]
    long = [(at(32 + 2 * i), 1.8 * BEAT, roots[i % 4]) for i in range(16)]
    true = octs + long
    fake = [(a - 0.1, d + 0.25, p + 12) for a, d, p in long[1:]] + [(a + 0.35, 0.4, p + 19) for a, d, p in long]
    d = _bass(tmp, "oct-stems", true)
    with _worker({"bass": [[a, a + x, p, 0.99] for a, x, p in true] + [[a, a + x, p, 0.5] for a, x, p in fake]}):
        code, txt, nj, rj, md = go(d, "oct-out")
    got = nj.get("tracks", {}).get("bass", [])
    ok("dettato 贝斯：八度跳的 64 个音都留住，高的没被移下来", code == 0 and lands(nj, octs) == 64, txt[-300:] if code else f"{lands(nj, octs)}/64")
    ok("dettato 贝斯：和低音一起起来的泛音、低音响着时冒出来的泛音都去掉，不多出音", len(got) == len(true) and lands(nj, long) == 16, f"{len(got)} 个音，该是 {len(true)}")
    ok("报告的表里写出改了什么", f"贝斯的泛音去掉 {len(fake)}" in "".join(x for x in md.splitlines() if x.startswith("| 贝斯")), "".join(x for x in md.splitlines() if x.startswith("| 贝斯")))

    few = [(at(4 * i), 3.6 * BEAT, roots[i % 4]) for i in range(10)]
    d = _bass(tmp, "few-stems", few)
    with _worker({"bass": [[a, a + x, p, 0.9] for a, x, p in few[:7]]}):
        code, txt, nj, rj, md = go(d, "few-out")
        t = rj.get("tracks", {}).get("bass", {})
        ok("dettato 只转出 7 个音、别家转出 10 个：用别家的，照样出谱", code == 0 and t.get("status") == "ok" and t.get("engine") != "dettato" and lands(nj, few) == 10, f"{t.get('status')} {t.get('engine')} {t.get('reason', '')}{txt[-200:] if code else ''}")
        code, txt, *_ = go(d, "few-none", "--engine", "bass=dettato")
        ok("点了名的来源音太少：听点名的，说清楚太少", code not in (0, None) and "太少" in txt, f"{code} {txt[-200:]}")

    y = np.zeros(int(44 * BEAT * SR))
    for a, x, p in few:
        z = 0.2 * sum(tone(p + k, x, (1, 0.4, 0.2, 0.1), 0.004, 1.2) for k in (24, 28, 31))
        y[int(a * SR):int(a * SR) + z.size] += z
    write_wav(d / "keyboard.wav", np.stack([y, y], 1).astype(np.float32), SR)
    with _worker({"bass": [[a, a + x, p, 0.9] for a, x, p in few], "keyboard": '{"notes": [[0.5, 1.0'}):
        code, txt, nj, rj, md = go(d, "half-out")
    t = rj.get("tracks", {}).get("bass", {})
    ok("dettato 中途坏了一条：都不用它，提醒和结果对得上", code == 0 and "dettato 没跑通，用别的来源" in txt and t.get("engine") not in (None, "dettato") and "dettato" not in t["candidates"] and not (tmp / "half-out/raw/bass.dettato.json").exists(), f"{t.get('engine')} {list(t.get('candidates', {}))} {txt[-300:] if code else ''}")


def t_ready(tmp: Path):
    """装没装好，主程序和小工人点的是同一批文件；小工人超时，说人话。"""
    import subprocess

    import chords_lv
    import dettato_worker
    import lv_chordia_worker
    import notes_dettato as nd
    import studio_tools

    env, w = tmp / "env", tmp / "models" / "dettato"
    for x in ("Lib/site-packages/dettato", "Lib/site-packages/lv_chordia", "Scripts"):
        (env / x).mkdir(parents=True)
    py = env / "Scripts/python.exe"
    py.write_bytes(b"")
    for k in ("dettato", "dettato-evidence", "dettato-drums"):
        (w / k).mkdir(parents=True)
        for f in ("config.json", "model.safetensors"):
            (w / k / f).write_bytes(b"x")
    data = env / "share/lv-chordia/cache_data"
    data.mkdir(parents=True)
    names = [f"joint_chord_net_ismir_naive_v1.0_reweight(0.0,10.0)_s{i}.best.sdict" for i in range(5)]
    for x in names:
        (data / x).write_bytes(b"x")
    keep, slow = studio_tools.tool, studio_tools.run_restart
    studio_tools.tool = lambda k: {"post_python": py, "post_models": tmp / "models"}.get(k) or keep(k)
    try:
        ok("文件都在：两个都说能用", nd.ready()[2] is None and chords_lv.ready()[1] is None, f"{nd.ready()[2]} {chords_lv.ready()[1]}")
        (w / "dettato/config.json").unlink()
        (data / names[4]).rename(data / "别的名字.best.sdict")
        ok("dettato 缺 config.json：不等小工人报错，先说缺哪个", "config.json" in (nd.ready()[2] or ""), nd.ready()[2])
        ok("lv-chordia 权重有五个、名字不对：先说缺哪个", names[4] in (chords_lv.ready()[1] or ""), chords_lv.ready()[1])
        ok("主程序和小工人点的是同一批", bool(nd.ready()[2]) == bool(dettato_worker.lacking(w, ("drums", "tonal"))) and bool(chords_lv.ready()[1]) == bool(lv_chordia_worker.lacking(env)))

        def late(*_a, **_k):
            raise subprocess.TimeoutExpired(["x"], 7)

        studio_tools.run_restart = late
        try:
            nt.run_worker(py, "x.py", {}, tmp, "慢", timeout=7)
            said = "没报错"
        except Exception as e:  # noqa: BLE001
            said = str(e)
        ok("小工人超时：说几秒没跑完、日志在哪", "7 秒还没跑完" in said and "慢.log" in said, said)
    finally:
        studio_tools.tool, studio_tools.run_restart = keep, slow


def t_dettato_flow(tmp: Path):
    """整条命令：dettato 用假的小工人，别的独立环境当作没装。分轨用 t_flow 写好的那几条。"""
    import notes_dettato as nd
    import studio_tools

    s, d, jobs, wrong = song(np.random.default_rng(11)), tmp / "stems", [], []  # wrong 里的轨，假的小工人整条转错六个半音
    truth = {"bass": s["bass"], "keyboard": s["keys"], "drums": [(b, 0.1, p) for b, p in s["drums"]]}
    keep = (nd.ready, nt.run_worker, studio_tools.tool)

    def fake(py, script, job, logs, name, timeout=0):
        jobs.append((script, job))
        for f in job["files"]:
            Path(f["out"]).write_text(json.dumps({"notes": [[at(b), at(b + dd) - 0.02, p + 6 * (f["name"] in wrong), 0.9] for b, dd, p in truth[f["name"]]]}), encoding="utf-8")
        return {"device": "fake", "seconds": 0}

    def go(tag, *args):
        code, txt = run(nt.main, [d, "--mix", tmp / "mix.wav", "--out", tmp / tag, "--roles", "bass,keyboard,drums", "--first-downbeat", T0, "--no-preview", *args])
        return code, txt, read_json(tmp / tag / "notes-report.json", {})

    def same(a, b):  # notes.json 里有生成时间，去掉再比
        x, y = ({k: v for k, v in read_json(tmp / q / "notes.json").items() if k != "created"} for q in (a, b))
        return x == y and all((tmp / a / f).read_bytes() == (tmp / b / f).read_bytes() for f in ("daw.mid", "score.mid"))

    try:
        studio_tools.tool = lambda k: None if k in ("notes_python", "bp_python") else keep[2](k)
        nt.run_worker, nd.ready = fake, lambda: (None, None, "假装没装")
        a, b = go("det-none"), go("det-off", "--no-dettato")
        ok("dettato 没装：一字不提，MIDI 和加了 --no-dettato 逐字节相同", a[0] == b[0] == 0 and not jobs and "dettato" not in a[1] and same("det-none", "det-off"), a[1][-300:] if a[0] else "")
        c = go("det-ask", "--engine", "bass=dettato")
        ok("dettato 没装而点了名：照样出结果，说清楚为什么没用", c[0] == 0 and "假装没装" in c[1] and c[2]["tracks"]["bass"]["engine"] != "dettato")
        nd.ready = lambda: (Path("x"), Path("w"), None)
        e = go("det-on", "--engine", "drums=onset")
        kinds = {f["name"]: f["kind"] for f in jobs[0][1]["files"]} if jobs else {}
        ok("dettato 装了：三条轨都转，先用它，点了名的听点名的，报告写了为什么先用它", e[0] == 0 and kinds == {"bass": "mono", "keyboard": "poly", "drums": "drums"} and {k: t["engine"] for k, t in e[2]["tracks"].items()} == {"bass": "dettato", "keyboard": "dettato", "drums": "onset"} and nd.WHY in (tmp / "det-on/notes-report.md").read_text(encoding="utf-8"), f"{kinds} { {k: (t['engine'], t['picked']) for k, t in e[2].get('tracks', {}).items()} }{e[1][-300:] if e[0] else ''}")
        wrong.append("bass")
        g = go("det-bad", "--roles", "bass")
        t = g[2].get("tracks", {}).get("bass", {})
        ok("dettato 整条转错时：别的来源高出 LEAD，换别的", g[0] == 0 and t.get("engine") not in (None, "dettato") and "dettato" in t["candidates"], {k: v["score"] for k, v in t.get("candidates", {}).items()} or g[1][-300:])

        def broken(*_a, **_k):
            raise RuntimeError("显存不够")

        nt.run_worker = broken
        f = go("det-broken")
        ok("dettato 跑挂了：用别的来源，提醒一条，MIDI 和没装时一样", f[0] == 0 and "dettato 没跑通" in f[1] and same("det-none", "det-broken"), f[1][-300:] if f[0] else "")
    finally:
        nd.ready, nt.run_worker, studio_tools.tool = keep
    why = nd.ready()[2]
    ok("dettato 的状态说得清：能用，或者说出缺什么", why is None or len(why) > 4, why or "能用")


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
    code, txt = run(nt.main, [d, "--mix", tmp / "mix.wav", "--out", out2, "--no-preview", "--no-dettato"])  # dettato 另测，见下面
    ok("用独立环境、没有 Suno MIDI：返回 0，没有跑挂的引擎", code == 0 and "没跑通" not in txt, txt[-500:] if code or "没跑通" in txt else "")
    if code:
        return
    nj, bj, rj = (read_json(out2 / f) for f in ("notes.json", "beats.json", "notes-report.json"))
    ph = (bj["first_downbeat_s"] - T0) / BEAT
    ok("beat_this：速度误差小于 0.5 BPM，拍子落在真拍上 25 毫秒以内", abs(bj["bpm"] - BPM) < 0.5 and abs(ph - round(ph)) * BEAT < 0.025, f"{bj['bpm']} BPM，第 1 小节 {bj['first_downbeat_s']} 秒")
    acc = {k: note_hits(nj["tracks"][r], s[k]) for k, r in (("lead", "lead_vocals"), ("bass", "bass"), ("keys", "keyboard"))}
    ok("音符准确率（PESTO、YIN、basic-pitch）：主唱、贝斯不低于 90%，键盘不低于 75%", acc["lead"] >= 0.9 and acc["bass"] >= 0.9 and acc["keys"] >= 0.75, " ".join(f"{k} {v:.1%}（{rj['tracks'][r]['engine']}）" for (k, v), r in zip(acc.items(), ("lead_vocals", "bass", "keyboard"))))
    import notes_dettato

    why = notes_dettato.ready()[2]
    if why:
        skip("来源 dettato 真跑一次", why)
        return
    code, txt = run(nt.main, [d, "--mix", tmp / "mix.wav", "--out", tmp / "out3", "--no-preview"])
    nj, rj = (read_json(tmp / "out3" / f, {}) for f in ("notes.json", "notes-report.json"))
    acc = {k: note_hits(nj["tracks"][r], s[k]) for k, r in (("lead", "lead_vocals"), ("bass", "bass"), ("keys", "keyboard"))} if code == 0 else {}
    ok("来源 dettato 真跑一次：没跑挂，主唱、贝斯、键盘都不低于 90%", code == 0 and "没跑通" not in txt and min(acc.values()) >= 0.9, " ".join(f"{k} {v:.1%}（{rj['tracks'][r]['engine']}）" for (k, v), r in zip(acc.items(), ("lead_vocals", "bass", "keyboard"))) if acc else txt[-500:])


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
        for fn, args in ((t_offset, (rng,)), (t_grid, ()), (t_values, ()), (t_clean, ()), (t_dettato, ()), (t_dettato_bass, (Path(td),)), (t_ready, (Path(td),)), (t_flow, (Path(td), a.fast)), (t_dettato_flow, (Path(td),)), (t_cli, (Path(td),))):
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
