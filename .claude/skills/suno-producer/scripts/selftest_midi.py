"""midi_arrange / midi_sketch 编配层的自测（2026-12-22）。全部用自己写的小计划，不需要音频。

  sp.py selftest-post --only midi
每项返回 (名字, 是否通过, 说明)。
"""
from __future__ import annotations

import struct
import sys
import tempfile
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import midi_arrange as ar  # noqa: E402
import midi_sketch as ms  # noqa: E402


def parse(data: bytes) -> list[dict]:
    """最小 MIDI 解析器，不用被测模块的代码。每轨 {name, on:[(tick, ch, pitch, vel)], off:[...], meta:[(tick, type, data)], prog:[...]}。"""
    n = struct.unpack(">H", data[10:12])[0]
    pos, out = 14, []
    for _ in range(n):
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        d, pos = data[pos + 8:pos + 8 + size], pos + 8 + size
        i = t = 0
        tr = {"name": "", "on": [], "off": [], "meta": [], "prog": []}

        def vlq(i):
            v = 0
            while True:
                v, c, i = (v << 7) | (d[i] & 0x7F), d[i], i + 1
                if not c & 0x80:
                    return v, i

        while i < len(d):
            dt, i = vlq(i)
            t += dt
            s = d[i]
            if s == 0xFF:
                k = d[i + 1]
                ln, i = vlq(i + 2)
                tr["meta"].append((t, k, d[i:i + ln]))
                if k == 3:
                    tr["name"] = d[i:i + ln].decode("utf-8")
                i += ln
            elif s & 0xF0 == 0xC0:
                tr["prog"].append((s & 15, d[i + 1]))
                i += 2
            else:
                (tr["on"] if s & 0xF0 == 0x90 else tr["off"]).append((t, s & 15, d[i + 1], d[i + 2]))
                i += 3
        out.append(tr)
    return out


def sec(**kw) -> dict:
    return {"bpm": 120, "key": "C", "mode": "major", "sections": [{"name": "A", "bars": 4, "chords": ["I", "vi", "IV", "V"], **kw}]}


def run() -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []

    def expect(name, ok, info=""):
        out.append((name, bool(ok), "" if ok else str(info)[:300]))

    def bad(plan) -> str:
        try:
            ms.build(plan)
        except ms.PlanError as e:
            return str(e)
        return ""

    hold = tempfile.TemporaryDirectory(prefix="selftest_midi_", ignore_cleanup_errors=True)      # gone when this function returns
    tmp = Path(hold.name)

    # 默认不变
    b = ms.build(sec())
    expect("不写编配字段：钢琴还是根音位置", b["sections"][0]["chords"][0]["notes"] == ["C", "E", "G"] and [n["pitch"] for n in b["notes"] if n["ch"] == 0][:3] == [48, 52, 55])
    expect("不写编配字段：报告里没有 voicing / comp / drums", not {"voicing", "comp", "drums"} & set(b["sections"][0]))

    # 排列
    def move(kind, **kw):
        s = ms.build(sec(voicing=kind, **kw))["sections"][0]
        return s["chords"], s.get("voice_leading")
    ch, st = move("close")
    expect("close：每个和弦的音都对", [sorted({p % 12 for p in c["midi"]}) for c in ch] == [[0, 4, 7], [0, 4, 9], [0, 5, 9], [2, 7, 11]], ch)
    expect("close：移动比根音位置少得多", st["avg_move_semitones"] <= 4 and st["parallel_fifths_octaves"] == 0, st)
    for k in ("open", "drop2", "drop3", "shell"):
        c4 = ms.build({**sec(voicing=k), "sections": [{"name": "A", "bars": 3, "chords": ["ii7", "V7", "Imaj7"], "voicing": k}]})["sections"][0]["chords"]
        expect(f"{k}：都在音区里，且含三音和七音", all(min(c["midi"]) >= 48 and max(c["midi"]) <= 79 for c in c4) and {5, 0} <= {p % 12 for p in c4[0]["midi"]}, c4)
    r = ms.build({"bpm": 100, "key": "C", "mode": "major", "sections": [{"name": "A", "bars": 3, "chords": ["Dm9", "G13", "Cmaj9"], "voicing": "rootless"}]})["sections"][0]["chords"]
    expect("rootless：不含根音", all(p % 12 != root for c, root in zip(r, (2, 7, 0)) for p in c["midi"]), r)
    w = ms.build(sec(voicing="rootless", bass="none"))
    expect("rootless 没有贝斯时退回 close 并提醒", w["sections"][0]["voicing"] == "close" and any("rootless" in x for x in w["warnings"]))
    w = ms.build(sec(voicing="block", melody="E5:4 E5:4 F5:4 D5:4"))
    p0 = sorted(n["pitch"] for n in w["notes"] if n["ch"] == 0 and n["t0"] == 0)
    expect("block：最低音是旋律低八度，全部在旋律之下", p0[0] == 64 and p0[-1] < 76, p0)
    expect("piano_range 太窄报错", "八度" in bad(sec(voicing="close", piano_range=["C4", "G4"])))

    # 级数后缀
    def iv(sym):
        c = ms.resolve_chord(sym, 0, "major")
        return c["intervals"]
    expect("级数后缀：Imaj9 / V13 / V7b9 / ii11 / I69", iv("Imaj9") == [0, 4, 7, 11, 14] and iv("V13") == ms.QUAL["13"] and iv("V7b9") == ms.QUAL["7b9"] and iv("ii11") == ms.QUAL["m11"] and iv("I69") == ms.QUAL["69"])
    expect("级数后缀：原来的写法不变", iv("vii°7") == [0, 3, 6, 9] and iv("V7") == [0, 4, 7, 10] and iv("iisus4") == [0, 5, 7])
    expect("级数后缀：写错照旧报错", all(bad({"bpm": 100, "sections": [{"name": "x", "bars": 1, "chords": [s]}]}) for s in ("Izz", "iim7", "V°13", "Xyz")))

    # 织体
    n = lambda **kw: [x for x in ms.build(sec(**kw))["notes"] if x["ch"] == 0]  # noqa: E731
    expect("comp quarter：每小节 4 下", len(n(comp="quarter")) == 4 * 4 * 3)
    expect("comp arp-up：每次一个音", len({x["t0"] for x in n(comp="arp-up")}) == len(n(comp="arp-up")) == 32)
    pu = n(comp="push")
    expect("comp push：第二个和弦提前半拍，开头不出现负时间", min(x["t0"] for x in pu) == 0 and any(x["t0"] == 4 * 480 - 240 for x in pu))
    expect("comp 写错报错", "comp" in bad(sec(comp="zzz")))

    # 贝斯
    ba = lambda **kw: [x for x in ms.build(sec(**kw))["notes"] if x["ch"] == 1]  # noqa: E731
    wk = ba(bass="walking")
    expect("walking：每拍一个音，音区 28–55", len(wk) == 16 and all(28 <= x["pitch"] <= 55 for x in wk))
    expect("approach auto：C→A 用半音靠近（G#）", wk[3]["pitch"] % 12 == 8, [x["pitch"] for x in wk])
    expect("pedal-tonic：整段踩主音", {x["pitch"] % 12 for x in ba(bass="pedal-tonic")} == {0})
    expect("tumbao：每小节第四拍提前踩下一个根音", [x["pitch"] % 12 for x in ba(bass="tumbao")][1] == 9)
    expect("approach_note：chromatic / step / dominant", (ar.approach_note(36, 41, "chromatic", []), ar.approach_note(36, 43, "step", [0, 2, 4, 5, 7, 9, 11]), ar.approach_note(36, 42, "dominant", [])) == (40, 41, 37))

    # 鼓
    expect("欧几里得：E(3,8) E(5,8) E(3,16)", (ar.euclid(3, 8), ar.euclid(5, 8), ar.euclid(3, 16)) == ("x..x..x.", "x.x.xx.x", "x.....x....x...."))
    d = ms.build(sec(drums="backbeat"))
    dr = [x for x in d["notes"] if x["ch"] == 9]
    expect("backbeat：军鼓在 2、4 拍", [x["t0"] for x in dr if x["pitch"] == 38][:2] == [480, 1440])
    expect("鼓：重音比普通响", [x["vel"] for x in dr if x["pitch"] == 38][0] > ar.DRUM_VEL["snare"])
    f = [x for x in ms.build(sec(drums="backbeat", fill="last-bar"))["notes"] if x["ch"] == 9]
    expect("fill last-bar：最后半小节有嗵鼓", any(x["pitch"] in (45, 47, 50) and x["t0"] >= 4 * 1920 - 960 for x in f))
    s = [x for x in ms.build(sec(drums="four-floor", fill="stop"))["notes"] if x["ch"] == 9]
    expect("fill stop：最后一拍没有鼓", max(x["t0"] for x in s) < 4 * 1920 - 480)
    r = ms.build(sec(drums={"rows": {"kick": "x...x...x...x...", "snare": {"hits": 3, "steps": 8}, "808": "x.......x......."}, "unit": "16th"}))
    expect("自定义网格：欧几里得行、808 走贝斯轨并关掉根音贝斯", r["sections"][0]["bass"] == "none" and {x["pitch"] % 12 for x in r["notes"] if x["ch"] == 1} == {0, 9, 5, 7}, r["sections"][0])
    expect("开镲响到下一个镲", [e[3] for e in ar.drum_events(ar.drum_spec({"rows": {"hat": "o.x.o..."}}), 1, 2.0) if e[1] == "ohat"] == [0.5, 1.0])
    expect("鼓型名写错报错", "鼓型" in bad(sec(drums="zzz")) and "单位" in " ".join(ms.build(sec(drums={"rows": {"kick": "x"}, "unit": "5th"}))["warnings"]))
    w34 = ms.build({"bpm": 90, "meter": "3/4", "key": "C", "sections": [{"name": "A", "bars": 2, "chords": ["I", "V"], "drums": "waltz"}]})
    expect("waltz：3/4 每小节一下底鼓", [x["t0"] for x in w34["notes"] if x["ch"] == 9 and x["pitch"] == 36] == [0, 1440])

    # 摇摆、偏移、人性化
    expect("摇摆：58% 时第二个十六分推后 0.04 拍，偶数格不动", abs(ar.swing_warp(0.25, 58, 0.25) - 0.29) < 1e-9 and ar.swing_warp(0.5, 58, 0.25) == 0.5 and abs(ar.swing_warp(-0.25, 58, 0.25) + 0.21) < 1e-9)
    sw = [x for x in ms.build(sec(drums={"rows": {"hat": "xxxx"}}, swing=66))["notes"] if x["ch"] == 9]
    expect("摇摆 66：十六分反拍落在三连音位置", [x["t0"] for x in sw][:4] == [0, 158, 240, 398], [x["t0"] for x in sw][:4])
    of = [x for x in ms.build(sec(drums={"rows": {"kick": "x...", "snare": "x..."}, "offset_ms": {"snare": [10, 14]}}))["notes"] if x["ch"] == 9]
    expect("分件偏移：军鼓晚 12 ms，底鼓不动", {x["t0"] for x in of if x["pitch"] == 36} == {i * 480 for i in range(16)} and [x["t0"] for x in of if x["pitch"] == 38][0] == round(0.012 * 960))
    h1, h2 = (ms.build({**sec(drums="backbeat"), "humanize": 0.4, "seed": 3})["notes"] for _ in range(2))
    expect("人性化：同一个种子每次一样，和不加的不一样", h1 == h2 and [x["vel"] for x in h1] != [x["vel"] for x in d["notes"]])
    expect("人性化：底鼓不挪时间、没有负时间", {x["t0"] for x in h1 if x.get("inst") == "kick"} <= {i * 120 for i in range(200)} and min(x["t0"] for x in h1) >= 0)
    expect("swing 超出范围报错", "swing" in bad(sec(swing=80)))

    # 拍号、渐慢、铺底、第二旋律、歌词、音色
    m = ms.build({"bpm": 100, "key": "C", "sections": [{"name": "A", "bars": 1, "chords": ["I"]}, {"name": "B", "bars": 2, "meter": "6/8", "chords": ["I"]}, {"name": "C", "bars": 1, "chords": ["I"]}]})
    expect("段内换拍号：小节长度和拍号事件都对", [s["start_tick"] for s in m["sections"]] == [0, 1920, 1920 + 2 * 1440] and [(t, d[3], 2 ** d[4]) for t, d in sorted(m["meta"], key=lambda x: x[0]) if d[1] == 0x58] == [(0, 4, 4), (1920, 6, 8), (4800, 4, 4)])
    rp = ms.build({"bpm": 120, "key": "C", "sections": [{"name": "A", "bars": 2, "chords": ["I"], "bpm_end": 60}, {"name": "B", "bars": 1, "chords": ["I"]}]})
    want = sum(60 / (120 - 60 * i / 7) for i in range(8))
    expect("渐慢：总时长等于逐拍相加，下一段回到原速", abs(rp["sections"][1]["start_s"] - want) < 2e-3 and rp["sections"][1]["bpm"] == 120 and abs(rp["end_s"] - want - 2.0) < 1e-6, (rp["sections"][1]["start_s"], want))
    full = {**sec(pad=True, counter="C4:4 D4:4", melody="E5:1 G5:1 A5:2", lyrics="末 _ 车", drums="backbeat", voicing="close"), "programs": {"piano": 4, "melody": 81}}
    rep = ms.make(full, tmp, "full")
    tr = parse((tmp / "full.mid").read_bytes())
    names = [t["name"] for t in tr]
    expect("写 MIDI：七条轨", names[1:] == ["Piano", "Bass", "Melody", "Pad", "Counter", "Drums"], names)
    expect("写 MIDI：音色号按 programs，鼓轨不发音色号", tr[1]["prog"] == [(0, 4)] and tr[3]["prog"] == [(2, 81)] and tr[6]["prog"] == [])
    expect("写 MIDI：歌词挂在旋律轨，_ 不写", [(t, d.decode("utf-8")) for t, k, d in tr[3]["meta"] if k == 5] == [(0, "末"), (960, "车")])
    expect("写 MIDI：每轨开关成对、同一音高不重叠", all(_paired(t) for t in tr))
    expect("预听 WAV 写出来了", Path(rep["preview_wav"]).stat().st_size > 100_000)
    expect("旋律统计：整拍上的和弦音比例", rep["sections"][0]["melody_vs_chords"]["on_beat"] == 3 and rep["sections"][0]["melody_vs_chords"]["chord_tone_ratio"] == 0.67, rep["sections"][0]["melody_vs_chords"])
    expect("programs 写错报错", "programs" in bad({**sec(), "programs": {"banjo": 1}}))

    # lead sheet
    p = ar.parse_sheet("title: T\nbpm: 90\nkey: F\n[Verse]\n|: F^7 | D-7 |1 Gh7 C7 :|2 F6 |\n[Bridge]\n| Bb^7 | % |\n")
    v = [c for s in p["sections"] for c in s["chords"]]
    expect("谱：反复、房子、%", v == ["Fmaj7", "Dm7", "Gm7b5 C7", "Fmaj7", "Dm7", "F6", "Bbmaj7", "Bbmaj7"], v)
    expect("谱：段名和头部", [s["name"] for s in p["sections"]] == ["Verse", "Verse (2)", "Bridge"] and p["bpm"] == 90 and p["key"] == "F" and bool(ms.build(p)), [s["name"] for s in p["sections"]])
    q = [c for s in ar.parse_sheet("| C | D (ToCoda) | E (DC) | F (Coda) | G |")["sections"] for c in s["chords"]]
    expect("谱：D.C. al Coda", q == ["C", "D", "E", "C", "D", "F", "G"], q)
    q = [c for s in ar.parse_sheet("| C | D (Fine) | E (DC.Fine) |")["sections"] for c in s["chords"]]
    expect("谱：D.C. al Fine", q == ["C", "D", "E", "C", "D"], q)
    q = [c for s in ar.parse_sheet("| A |: B | C :| D |: E :|")["sections"] for c in s["chords"]]
    expect("谱：两组反复互不影响", q == ["A", "B", "C", "B", "C", "D", "E", "E"], q)

    # 命令行
    (tmp / "s.txt").write_text("| C | F | G | C |", encoding="utf-8")
    expect("命令行：--from-sheet 出 MIDI 和计划", ms.main(["--from-sheet", str(tmp / "s.txt"), "--out", str(tmp / "o"), "--no-wav"]) == 0 and (tmp / "o" / "s_plan.yaml").is_file() and (tmp / "o" / "s.mid").is_file())
    expect("命令行：什么都不给返回 2，文件不存在返回 2", ms.main(["--out", str(tmp)]) == 2 and ms.main([str(tmp / "none.yaml"), "--out", str(tmp)]) == 2)

    # 原子库里有网格的节奏原子都能排
    lib = ms._library()
    grids = [i for i, a in lib.items() if i.startswith("R.") and any(str(k).startswith("grid") for k in a.get("params") or {})]
    fails, warns = [], []
    for i in grids:
        try:
            g = ms.build(ms.groove_plan(i, 2))
            if not g["notes"]:
                fails.append(f"{i}: 没有音")
            warns += [f"{i}: {x}" for x in g["warnings"]]
        except Exception as e:  # noqa: BLE001 - one bad atom must not hide the others
            fails.append(f"{i}: {e}")
    expect(f"原子库 {len(grids)} 条带网格的节奏原子都能排成 MIDI", grids and not fails, fails[:6])
    expect("节奏原子的行名和单位都认得（没有提醒）", not warns, warns[:6])
    return out


def _paired(t: dict) -> bool:
    ev = sorted([(x[0], 1, x[2]) for x in t["on"]] + [(x[0], 0, x[2]) for x in t["off"]])
    held: set[int] = set()
    for _tick, on, p in ev:
        if on:
            if p in held:
                return False
            held.add(p)
        elif p not in held:
            return False
        else:
            held.discard(p)
    return not held


def main(argv: list[str] | None = None) -> int:
    from common import utf8_stdio  # noqa: PLC0415

    utf8_stdio()
    rows = run()
    for name, ok, info in rows:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {info}"))
    good = sum(1 for r in rows if r[1])
    print(f"MIDI 编配自测: {good}/{len(rows)} 通过")
    return 0 if good == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
