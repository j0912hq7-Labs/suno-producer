"""人声链、混音引擎、后期总流程和 finish 接入的自测。合成信号、临时目录，不联网，不碰真实项目。

用法
  python scripts/selftest_mix.py            # 全部
  python scripts/selftest_mix.py --only vocal,mix

退出码：0 全过；1 有没过的；2 参数有误。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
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
import finish  # noqa: E402
import fx_base  # noqa: E402
import fx_registry  # noqa: E402
import mix_engine as me  # noqa: E402
import post_atoms as pa  # noqa: E402
import post_measure as pm  # noqa: E402
import post_run  # noqa: E402
import selftest_measure as sm  # noqa: E402
import stems_build  # noqa: E402
import vocal_chain as vc  # noqa: E402

SR = 44100
RES: list[tuple[str, bool, str]] = []


def check(name: str, ok, detail="") -> None:
    RES.append((name, bool(ok), str(detail)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {detail}"))


def rms(x) -> float:
    return float(np.sqrt(np.mean(np.square(np.asarray(x, dtype=np.float64)))))


def rdb(a, b) -> float:
    """a 比 b 低多少 dB。"""
    return 20 * np.log10(max(rms(a), 1e-12) / max(rms(b), 1e-12))


def quiet(fn, *a, **k):
    """跑一个命令，收下它的输出，返回 (结果, 文字)。"""
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        r = fn(*a, **k)
    return r, o.getvalue() + e.getvalue()


def raises(fn, text="") -> bool:
    try:
        quiet(fn)
    except (me.MixError, vc.VocalError, SystemExit) as e:
        return text in str(e)
    return False


# ====================================================================== 素材
NOTES = [261.63, 293.66, 329.63, 392.0, 349.23, 329.63, 293.66, 261.63, 329.63, 392.0, 440.0, 392.0]     # C 大调
SECTIONS = [{"name": "Verse 1", "start_s": 0.0, "end_s": 6.8}, {"name": "Chorus", "start_s": 6.8, "end_s": 13.6}, {"name": "Verse 2", "start_s": 13.6, "end_s": 20.8}]


def voice(off=(0,), sib_db=-14.0, vib=(5.5, 25.0), seed=5):
    v, _ = sm.vocal(SR, [{"hz": h * sm.cents(off[i % len(off)])} for i, h in enumerate(NOTES)], seed=seed, sib_db=sib_db, breath_db=-26.0, vib=vib)
    return v


def song_parts() -> dict[str, np.ndarray]:
    v = voice()
    n, t = v.size, np.arange(v.size) / SR
    beats = np.arange(0.2, n / SR - 0.4, 0.5)
    kick = np.zeros(n)
    for b in beats:
        i, k = int(b * SR), int(0.18 * SR)
        q = np.arange(k) / SR
        kick[i: i + k] += 0.6 * np.sin(2 * np.pi * (55 * q + 40 * 0.03 * (1 - np.exp(-q / 0.03)))) * np.exp(-q / 0.07) * np.minimum(1, q / 0.002)
    kick += sm.drum_hits(n, SR, beats[1::2], 0.05, 3, 0.25, 1500, 9000)
    bass = sm.tone(n, SR, 65.4, 0.12) * (0.8 + 0.2 * np.sin(2 * np.pi * 0.25 * t))
    pad = np.column_stack([sum(sm.tone(n, SR, f, 0.02) for f in (196.0, 261.6, 329.6)), sum(sm.tone(n, SR, f * 1.002, 0.02) for f in (196.0, 261.6, 329.6))])
    f32 = lambda x: np.repeat(np.asarray(x).reshape(n, -1), 3 - np.asarray(x).ndim, axis=1).astype(np.float32)  # noqa: E731
    return {"lead_vocals": f32(v * 1.2), "drums": f32(kick), "bass": f32(bass), "synth": f32(pad)}


def project(root: Path, parts: dict, mix=None, **pj) -> Path:
    d = root / "tune"
    for s in ("inbox", "01_analysis", "02_brief", "04_takes", "05_stems", "06_mix", "07_master", "08_delivery"):
        (d / s).mkdir(parents=True, exist_ok=True)
    m = sum(np.asarray(x, dtype=np.float64) for x in parts.values()) if mix is None else mix
    common.write_wav(d / "04_takes" / "take.wav", m, SR, "FLOAT")
    for k, x in parts.items():
        common.write_wav(d / "05_stems" / f"{k}.wav", x, SR, "FLOAT")
    common.write_json(d / "project.json", {"name": "tune", "slug": "tune", "genre_template": "pop-mandopop", "bpm": 120, "selected_take": "take.wav", "sections": SECTIONS, **pj})
    return d


def go(proj: Path, out: Path, rep=None, **kw):
    song = me.load_song(str(proj))
    r, _ = quiet(me.build, song, out=out, rep=rep, **kw)
    return r, r.get("_mixer"), song


# ====================================================================== 人声链
def t_vocal(tmp: Path) -> None:
    x = voice()
    fr = vc.Frames(x, SR)
    check("句子切分：12 个音分成 12 句", len(fr.phrases) == 12, len(fr.phrases))
    p, full = vc.Probe(x, SR, "lead_vocals", fr), pm.measure_track(x, SR, "lead_vocals")["metrics"]
    names = [n for n in vc.Probe.WHERE if full.get(n) is not None]
    diff = {n: (p.metric(n), full[n]) for n in names if p.metric(n) is None or abs(p.metric(n) - full[n]) > (1.0 if n == "tuning_offset_cents" else 0.011)}
    check(f"分步量的 {len(names)} 项和整条量的一致", len(names) > 15 and not diff, diff)

    def run(v, role="lead_vocals", **kw):
        inp = {"x": v[:, None] if v.ndim == 1 else v, "sr": SR, "track": role, "stems": {}, "mix": None, "sections": [], "bpm": None, "notes": []}
        return vc.process(inp, role, family="pop", **kw)

    lim = 1.5
    for sib, want in ((-14.0, False), (4.0, True)):
        r = run(voice(sib_db=sib))
        s = [q for q in r["report"]["steps"] if q["fx"] == "deesser" and q["status"] in ("run", "halved")]
        if want:
            b, a = r["report"]["before"]["sibilance_ratio_db"], r["report"]["after"]["sibilance_ratio_db"]
            check("齿音过多：触发去齿音，齿音占比下降", s and a < b - 0.5, (b, a, [q["name"] for q in s]))
            check("齿音过多：每一步去齿音的辅音损失都在验收线里", s and all((q["compare"].get("consonant_loss_db") or 0) <= lim * 2 and q["passed"] is not False for q in s), [q.get("compare") for q in s])
            check("处理后长度不变、没有坏值", r["dry"].shape[0] == x.size and np.isfinite(r["dry"]).all())
        else:
            check("齿音正常：不去齿音", not s, [q["name"] for q in s])
            check("修音默认关", not any(q["fx"] == "pitch_correct" and q["status"] != "skip" for q in r["report"]["steps"]))
            env = r["envelope"]
            check("包络的点按时间排好，条目能放进工程计划", all(a["t"] < b["t"] for a, b in zip(env["points"], env["points"][1:])) and vc.envelopes_doc("lead_vocals", env)["phrases"] == env["phrases"])

    # 退回：故意给一个压得过头的参数
    lib = pa.load_library()
    ch = pa.load_chain("lead_vocals", "pop")
    aid = "VOC.comp.fast-peak"
    step = {**next(s for s in pa.resolve(ch, vc.flat_metrics("lead_vocals", vc.Probe(x[:, None], SR, "lead_vocals", fr)), "pop", want={aid}) if s["atom"] == aid)}
    step.update(status="run", params={**step["params"], "threshold_db": -45, "ratio": 20, "attack_ms": 0.1})
    r = vc.run_chain(x[:, None], SR, [step], role="lead_vocals", family="pop", frames=fr)
    s = r["steps"][0]
    check("压过头：验收没过，按 fallback 处理", s["passed"] is False or s["status"] in ("halved", "bypassed", "reverted"), (s["status"], s.get("verdict")))
    if s["status"] in ("bypassed", "reverted"):
        check("退回以后声音逐样本等于处理前", r["y"] is not None and np.array_equal(r["y"], x[:, None]) and not r["changed"])
    else:
        check("减半以后动得比原来少", rms(r["y"] - x[:, None]) > 0 and s.get("first_try"), s.get("status"))
    r = vc.run_chain(x[:, None], SR, [{**step, "params": {**step["params"], "threshold_db": 20}}], role="lead_vocals", family="pop", frames=fr)
    check("fallback 写的是退回类的动作", lib["atoms"][aid]["fallback"], lib["atoms"][aid].get("fallback"))

    # 修音
    y = voice(off=(35, -38, 42, -30), vib=(5.5, 40.0))
    r0 = run(y, tune="natural")
    check("点了修音但没有调：不修，并写明", any("没有修音" in n for n in r0["report"]["notes"]) and not any(q["fx"] == "pitch_correct" and q["status"] != "skip" for q in r0["report"]["steps"]))
    only = {a for a in lib["atoms"] if not a.startswith("VOC.tune")}
    med, glob = {}, {}
    for mode in ("natural", "polished", "hard"):
        r = run(y, tune=mode, key=("C", "major"), key_from="自测", skip=only)
        b, a = r["report"]["pitch_before"], r["report"]["pitch_after"]
        med[mode], glob[mode] = a["median_cents"], next(q["status"] for q in r["report"]["steps"] if q["atom"] == "VOC.tune.global-offset")
        check(f"修音 {mode}：偏差中位数下降，超过 30 音分的占比不升", a["median_cents"] < b["median_cents"] - 5 and a["over_limit_share"] <= b["over_limit_share"], (b, a))
        check(f"修音 {mode}：时长不变", r["dry"].shape[0] == y.size)
        if mode == "natural":
            check("natural 保留颤音（幅度变化不到一半）", b["vibrato_depth_cents"] and a["vibrato_depth_cents"] > 0.5 * b["vibrato_depth_cents"], (b["vibrato_depth_cents"], a["vibrato_depth_cents"]))
    check("越往后修得越紧", med["natural"] >= med["polished"] - 1 and med["polished"] >= med["hard"] - 1, med)
    r = run(voice(off=(33,), vib=(5.5, 40.0)), tune="natural", key=("C", "major"), key_from="自测", skip=only)
    g = next(q for q in r["report"]["steps"] if q["atom"] == "VOC.tune.global-offset")
    check("整条都偏高 33 音分：整条平移；一高一低的不平移，只逐音修", g["status"] in ("run", "halved") and r["report"]["pitch_after"]["median_cents"] < 12 and glob["natural"] == "skip" and glob["hard"] == "skip", (g["status"], r["report"]["pitch_before"], r["report"]["pitch_after"], glob))
    r = run(voice(off=(3, -4)), tune="natural", key=("C", "major"), key_from="自测", skip=only)
    check("本来就准：修音几乎不动", abs(r["report"]["pitch_after"]["median_cents"] - r["report"]["pitch_before"]["median_cents"]) < 3, (r["report"]["pitch_before"], r["report"]["pitch_after"]))

    # 和声
    h, info = vc.make_harmony(x[:, None], SR, "3rd-above", "C", "major", [(6.8, 13.6)])
    out = np.concatenate([h[: int(6.6 * SR)], h[int(13.9 * SR):]])
    check("和声只在指定的段落里，左右不一样，长度不变", h.shape == (x.size, 2) and rms(out) < 1e-3 * rms(h) and rdb(h[:, 0] - h[:, 1], h) > -20, (h.shape, rms(out)))
    i0 = int(6.8 * SR)
    f, _ = pm.track_f0(h[i0: i0 + int(1.7 * SR)].mean(axis=1), SR)
    f = np.asarray(f, dtype=float)
    f = f[np.isfinite(f) & (f > 60)]
    want = 440.0                                      # 第 5 个音是 F，调内往上三度是 A
    check("三度和声按调内音级走（F 上面是 A）", f.size and abs(1200 * np.log2(np.median(f) / want)) < 60, np.median(f) if f.size else None)
    check("和声比主唱低", rdb(h[i0: int(13.6 * SR)].mean(axis=1), x[i0: int(13.6 * SR)]) < -3 and info)

    # 命令行
    w = tmp / "v.wav"
    common.write_wav(w, x, SR, "PCM_24")
    code, _ = quiet(vc.main, [str(w), "--out", str(tmp / "v"), "--dry-run"])
    check("vocal --dry-run 不写声音", code == 0 and not list((tmp / "v").glob("*.wav")) and (tmp / "v" / "vocal-report.json").is_file())
    code, _ = quiet(vc.main, [str(w), "--out", str(tmp / "v")])
    rep = common.read_json(tmp / "v" / "vocal-report.json")
    check("vocal 写出干声和报告，采样率不变", code == 0 and pm._load_mix(Path(rep["outputs"]["dry"]["file"]))[0][1] == SR and (tmp / "v" / "envelopes.json").is_file())
    check("参数写错返回 2", quiet(vc.main, [str(w), "--key", "H"])[0] == 2 and quiet(vc.main, [str(tmp / "no.wav")])[0] == 2 and quiet(vc.main, [str(w), "--want", "NO.SUCH"])[0] == 2)


# ====================================================================== 混音
def t_mix(tmp: Path) -> None:
    parts = song_parts()
    proj = project(tmp, parts)
    out = tmp / "m"
    r, mx, song = go(proj, out, auto=False)
    rep = r["_rep"]
    got, _ = common.read_audio(out / "mix_premaster.wav")
    src, _ = common.read_audio(proj / "04_takes" / "take.wav")
    check("anchor 全旁通：写出的文件逐样本等于原整曲", np.array_equal(got.astype(np.float32), src.astype(np.float32)), rdb(got - src, src))

    plan_file = out / "mix-plan.yaml"
    plan = yaml.safe_load(plan_file.read_text(encoding="utf-8"))
    next(t for t in plan["tracks"] if t["id"] == "bass")["gain_db"] = 3
    p3 = tmp / "plus3.yaml"
    p3.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    _, m3, _ = go(proj, tmp / "m3", rep=rep, plan_path=p3)
    d = np.asarray(m3.premaster) - src
    check("贝斯 +3 dB：和原整曲的差正好是贝斯的 0.4125 倍", rdb(d - parts["bass"] * (10 ** (3 / 20) - 1), parts["bass"]) < -90, rdb(d - parts["bass"] * (10 ** (3 / 20) - 1), parts["bass"]))
    check("贝斯 +3 dB：别的轨和总线逐样本不变", all(np.array_equal(m3.out[k], parts[k]) for k in parts if k != "bass") and all(np.array_equal(m3.bus[b], mx.bus[b]) for b in ("vocal_bus", "drum_bus", "music_bus")))
    plan["mode"] = "rebuild"
    p3.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    _, mr, _ = go(proj, tmp / "m3r", rep=rep, plan_path=p3)
    want = sum(np.asarray(parts[k], dtype=np.float64) * (10 ** (3 / 20) if k == "bass" else 1) for k in parts)
    check("rebuild 同一份计划：等于各轨相加（只有贝斯大了）", rdb(mr.premaster - want, want) < -90, rdb(mr.premaster - want, want))

    # 手法
    plan["mode"] = "anchor"
    next(t for t in plan["tracks"] if t["id"] == "bass")["gain_db"] = 0
    plan["moves"] = [{"target": "synth", "use": True, "moves": [{"move": "gain", "from": 7.0, "to": 13.0, "start_db": -60}]}]
    p3.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    try:
        _, mv, _ = go(proj, tmp / "mv", rep=rep, plan_path=p3)
        a, b = int(8 * SR), int(12 * SR)
        check("计划里的手法：那一段的合成器没了，别处不变", rdb(mv.out["synth"][a:b], parts["synth"][a:b]) < -50 and np.array_equal(mv.premaster[: 6 * SR], src[: 6 * SR]) and mv.moves, rdb(mv.out["synth"][a:b], parts["synth"][a:b]))
    except me.MixError as e:
        check("计划里的手法：那一段的合成器没了，别处不变", False, e)

    # 段落的强弱差：压平了要还回去，自己写的段落推子不能被抵消
    x = np.asarray(src, dtype=np.float64)
    n1, n2 = int(6.8 * SR), int(13.6 * SR)
    loud = np.ones((x.shape[0], 1))
    loud[n1:n2] = 2.0                                                # 原整曲的副歌比主歌高 6 dB
    mx.song["mix"], mx.sum, mx.plan["auto"], mx.skip = x * loud, x * 1.0, True, set()
    z = np.asarray(mx._arc(x * np.where(loud > 1, 1.41, 1.0)))       # 混完只剩 3 dB
    k = lambda v: rdb(v[n1 + SR: n2 - SR], v[SR: n1 - SR]) - rdb(x[n1 + SR: n2 - SR], x[SR: n1 - SR])  # noqa: E731
    check("段落强弱差被压小：照原整曲还回去，只往下拉", 5.2 < k(z) < 6.2 and np.abs(z).max() <= np.abs(x * np.where(loud > 1, 1.41, 1.0)).max() + 1e-9 and mx.arc is not None, k(z))
    mx.plan["moves"] = [{"target": "synth", "use": True, "moves": [{"move": "gain", "from": 1, "to": 2, "start_db": -6}]}]
    z = np.asarray(mx._arc(x))
    check("计划里手写了整段加减音量：不再自动还", z is not None and np.array_equal(z, x) and mx.arc is None)

    # 侧链
    r, md, _ = go(proj, tmp / "duck", rep=rep, auto=False, want=["BAS.duck.kick"])
    s = next((q for q in r["steps"]["bass"] if q["atom"] == "BAS.duck.kick"), {})
    x, y = parts["bass"].mean(axis=1), np.asarray(md.out["bass"]).mean(axis=1)
    hits = np.arange(0.2, x.size / SR - 0.6, 0.5)
    seg = lambda v, t0, t1: np.concatenate([v[int((h + t0) * SR): int((h + t1) * SR)] for h in hits])  # noqa: E731
    on, off = rdb(seg(y, 0.02, 0.06), seg(x, 0.02, 0.06)), rdb(seg(y, 0.40, 0.48), seg(x, 0.40, 0.48))
    lim = (s.get("params") or {}).get("range_db", 0)
    check("底鼓闪避：底鼓响的时候贝斯让，深度不超过计划，松开后回来", s.get("status") in ("run", "halved") and -lim - 0.3 <= on - off < -0.8 and abs(off) < 0.5, (s.get("status"), on, off, lim, s.get("reason_back")))
    again = [k for k in ("bass_bus", "mixbus") for q in r["steps"].get(k) or [] if q["atom"] == "BAS.duck.kick" and q["status"] in ("run", "halved")]
    check("底鼓闪避：人声和鼓逐样本不变，总线上不重复做", all(np.array_equal(md.out[k], parts[k]) for k in ("lead_vocals", "drums")) and not again, again)

    # 自动跑一遍，并核对工程计划
    r, ma, _ = go(proj, tmp / "auto", rep=rep, session=True)
    ran = [s["name"] for v in r["steps"].values() for s in v if s["status"] in ("run", "halved")]
    check("自动跑：有步骤触发，没有出错", ran and not me.errors_in(r), me.errors_in(r))
    ok_files = all((tmp / "auto" / f"{k}.wav").is_file() for k in ("mix_premaster", "instrumental", "acapella", "buses/vocal_bus", "buses/drum_bus", "buses/bass_bus", "buses/music_bus"))
    check("自动跑：混音、伴奏、清唱、各总线都写了", ok_files, sorted(p.name for p in (tmp / "auto").rglob("*.wav")))
    check("母带前混音没有过载，梳状和音色的数都量了", np.abs(ma.premaster).max() < 1 and r["after"]["comb"]["ok"] is not None and r["after"]["tonal_shift_max_db"] is not None)
    kept = [(k, s) for k, v in r["steps"].items() for s in v if s["status"] in ("run", "halved") and s.get("passed") is False]
    check("留下来的步骤没有一条是验收没过的", not [1 for _, s in kept if s["status"] == "run"], [(k, s["name"]) for k, s in kept])
    sp = common.read_json(Path(r["session"]["plan"]))
    check("工程计划核对没有错误", not r["session"]["errors"], r["session"]["errors"])
    check("工程里各轨按计划重放，相加等于混音总线之前的声音", (e := rdb(session_sum(sp, ma) - ma.sum[: song["mix_len"]], ma.sum)) < -45, e)
    r, ma, _ = go(proj, tmp / "autor", rep=rep, mode="rebuild", session=True)
    sp = common.read_json(Path(r["session"]["plan"]))
    check("rebuild 的工程也一样", not me.errors_in(r) and (e := rdb(session_sum(sp, ma) - ma.sum[: song["mix_len"]], ma.sum)) < -45, e)

    # 计划写错
    good = yaml.safe_load(plan_file.read_text(encoding="utf-8"))

    def bad(**kw):
        q = json.loads(json.dumps(good, default=str))
        for k, v in kw.items():
            if k == "track":
                q["tracks"][0].update(v)
            else:
                q[k] = v
        p3.write_text(yaml.safe_dump(q, allow_unicode=True), encoding="utf-8")
        return raises(lambda: me.load_plan(p3, song))

    check("计划写错会指出来：版本、多余的键、做法、轨名、推子范围、总线、原子、手法目标",
          bad(schema="x") and bad(foo=1) and bad(mode="up") and bad(track={"id": "kazoo"}) and bad(track={"gain_db": 40}) and bad(track={"bus": "nope"}) and bad(track={"steps": [{"atom": "NO", "status": "run"}]})
          and bad(moves=[{"target": "kazoo", "moves": []}]) and bad(auto="maybe"))
    check("计划原样读回来不报错", not bad())

    # 声音重复的和声轨、错位、反相、不是同一首
    back = {**parts, "backing_vocals": (parts["lead_vocals"] * 0.5).astype(np.float32)}
    p2 = project(tmp / "dup", back, mix=src)
    r, mb, sg = go(p2, tmp / "dupo", plan_only=True)
    pl = yaml.safe_load((tmp / "dupo" / "mix-plan.yaml").read_text(encoding="utf-8"))
    row = next(t for t in pl["tracks"] if t["id"] == "backing_vocals")
    check("和主唱重复的和声轨：认出来，默认不用，并写明", row["use"] is False and "backing_vocals" in sg["unused"], row)
    check("--write-plan-only 不写声音", not list((tmp / "dupo").rglob("*.wav")))
    row["use"], pl["mode"] = True, "rebuild"
    p3.write_text(yaml.safe_dump(pl, allow_unicode=True), encoding="utf-8")
    r, mb, _ = go(p2, tmp / "dupu", plan_path=p3)
    check("把 use 改成 true 重跑：用上它，步骤现算", "backing_vocals" in mb.out and next(t for t in mb.tracks if t["id"] == "backing_vocals")["steps"] and not me.errors_in(r), me.errors_in(r))
    sh = {k: np.roll(v, 441, axis=0) * (-1 if k == "bass" else 1) for k, v in parts.items()}
    p4 = project(tmp / "shift", sh, mix=src)
    r, m4, _ = go(p4, tmp / "shifto", auto=False)
    check("分轨整体晚 10 毫秒、贝斯反相：先对齐再混，结果还是等于原整曲", r["alignment"].get("shifted") and "bass" in (r["alignment"].get("flipped") or []) and np.array_equal(m4.premaster, src.astype(np.float32)), {k: v for k, v in r["alignment"].items() if k in ("shifted", "flipped")})
    other = np.repeat(sm.pink(src.shape[0], SR, 9, 0.1)[:, None], 2, axis=1)
    p5 = project(tmp / "other", parts, mix=other)
    r, _, _ = go(p5, tmp / "othero", plan_only=True)
    check("分轨和整曲不是同一首：anchor 判为不能用，并建议别的做法", not r["anchor"]["usable"] and r["anchor"]["recommend"] != "anchor" and r["anchor"]["why"], r["anchor"].get("recommend"))

    # 命令行
    code, _ = quiet(me.main, [str(p5), "--mode", "anchor", "--plan", str(p3)])
    check("--plan 和 --mode 一起写返回 2；没有的项目返回 2", code == 2 and quiet(me.main, [str(tmp / "none")])[0] == 2 and quiet(me.main, [str(proj), "--want", "NO.SUCH"])[0] == 2)


def session_sum(sp: dict, mx) -> np.ndarray:
    """按工程计划重放：每条轨读文件、过效果器、乘包络，进总线，总线过效果器，全部相加（不过混音总线）。"""
    n, buses, total = mx.song["mix_len"], {b["id"]: b for b in sp["buses"]}, 0.0
    acc = {b: np.zeros((n, 2)) for b in buses}
    run = lambda x, s: fx_base.run(fx_registry.get(s["fx"]), x, mx.sr, s["params"], {"bpm": mx.song["bpm"], "sections": mx.song["sections"]})[0]  # noqa: E731
    for t in sp["tracks"]:
        x, _ = common.read_audio(Path(t["file"]))
        x = vc._pad(common.ensure_stereo(np.asarray(x, dtype=np.float64)), n)[:n]
        for s in t["fx"]:
            x = run(x, s)
        for e in sp["envelopes"]:
            if e["target"] == t["id"]:
                x = x * me.db2lin_a(np.interp(np.arange(n) / mx.sr, [p["t"] for p in e["points"]], [p["db"] for p in e["points"]]))[:, None]
        if t["bus"] in acc:
            acc[t["bus"]] += x
        else:
            total = total + x
    for b, x in acc.items():
        for s in buses[b]["fx"]:
            x = run(x, s)
        total = total + x
    return total


# ====================================================================== 总流程
def t_layers(tmp: Path) -> None:
    """伴奏升级的层接进混音：清单 → 换轨、加层 → 总线 → 整曲 → 工程。"""
    parts = song_parts()
    proj = project(tmp, parts)
    src, _ = common.read_audio(proj / "04_takes" / "take.wav")
    up = proj / "06_mix" / "upgrade"
    up.mkdir(parents=True)
    n, t = src.shape[0], np.arange(src.shape[0]) / SR
    lay = np.repeat((0.05 * np.sin(2 * np.pi * 130.8 * t))[:, None], 2, axis=1).astype(np.float32)
    fix = (parts["synth"] * 0.8).astype(np.float32)
    common.write_wav(up / "bass.layer-harmonics.wav", lay, SR, "FLOAT")
    common.write_wav(up / "bass.layer-di.wav", lay * 2, SR, "FLOAT")
    common.write_wav(up / "synth.fix-repair.wav", fix, SR, "FLOAT")
    sha = {k: common.sha256_file(proj / "05_stems" / f"{k}.wav") for k in ("bass", "synth")}
    man = {"version": 1, "tool": "sp.py upgrade", "base_sha256": sha,
           "layers": [{"file": "bass.layer-harmonics.wav", "bus": "bass_bus", "role": "bass", "gain_db": -6.0, "align_checked": True, "id": "bass-harmonics", "skip_atoms": ["BAS.sat.small-speaker"]},
                      {"file": "bass.layer-di.wav", "bus": "bass_bus", "role": "bass", "gain_db": 0.0, "align_checked": False, "id": "bass-di"}],
           "replacements": [{"file": "synth.fix-repair.wav", "bus": "music_bus", "role": "synth", "gain_db": 0.0, "source": "synth.wav"}]}
    f = up / "upgrade-layers.yaml"
    f.write_text(yaml.safe_dump(man, allow_unicode=True), encoding="utf-8")
    want = src + lay * 10 ** (-6 / 20) + (np.asarray(fix, dtype=np.float64) - parts["synth"])

    r, m, _ = go(proj, tmp / "off", auto=False)
    rep = r["_rep"]
    check("--no-auto：有清单也不用，逐样本等于原整曲", np.array_equal(np.asarray(m.premaster, dtype=np.float32), src.astype(np.float32)) and not r["layers"]["use"])
    r, m, _ = go(proj, tmp / "on", auto=False, layers=str(f))
    it = {i["id"]: i["use"] for i in r["layers"]["items"]}
    check("层和修过的轨都进了整曲，多出来的正好是它们", rdb(m.premaster - want, want) < -90, rdb(m.premaster - want, want))
    check("起音没对过的层默认不用，并写明", it == {"synth-repair": True, "bass-harmonics": True, "bass-di": False} and any("bass-di" in x for x in r["notes"]), it)
    ins, _ = common.read_audio(tmp / "on" / "instrumental.wav")
    w2 = parts["drums"] + parts["bass"] + lay * 10 ** (-6 / 20) + fix
    check("伴奏文件里也有层和修过的轨", rdb(ins - w2, w2) < -90, rdb(ins - w2, w2))
    p3 = tmp / "p.yaml"
    pl = yaml.safe_load((tmp / "on" / "mix-plan.yaml").read_text(encoding="utf-8"))
    bus = pl["buses"]["bass_bus"].get("skip_by_layers")
    row = next(s for q in pl["tracks"] if q["id"] == "bass" for s in q["steps"] if s["atom"] == "BAS.sat.small-speaker") if any(s["atom"] == "BAS.sat.small-speaker" for q in pl["tracks"] if q["id"] == "bass" for s in q["steps"]) else {"status": "skip"}
    check("已经做在层里的处理，轨和总线都不再做", bus == ["BAS.sat.small-speaker"] and row["status"] == "skip" and not pl["buses"]["bass_bus"]["skip"], (bus, row))
    for i in pl["layers"]["items"]:
        i["use"] = i["id"] == "bass-di"
    p3.write_text(yaml.safe_dump(pl, allow_unicode=True), encoding="utf-8")
    r, m, _ = go(proj, tmp / "re", plan_path=p3, auto=False)
    w3 = src + lay * 2.0
    check("改计划里的 use 再跑：只加点名的那一层", rdb(m.premaster - w3, w3) < -90, rdb(m.premaster - w3, w3))
    now = next(s for q in m.plan["tracks"] if q["id"] == "bass" for s in q["steps"] if s["atom"] == "BAS.sat.small-speaker")
    check("关掉那一层：它替代过的处理恢复成现算的", "已经做在" not in str(now.get("why")) and not m.plan["buses"]["bass_bus"].get("skip_by_layers"), now)
    for i in pl["layers"]["items"]:
        i["use"] = True
    pl["layers"]["use"] = False
    p3.write_text(yaml.safe_dump(pl, allow_unicode=True), encoding="utf-8")
    r, m, _ = go(proj, tmp / "alloff", plan_path=p3, auto=False)
    check("计划顶上写 use: false：所有层都不加，报告里也不写加过", np.array_equal(np.asarray(m.premaster, dtype=np.float32), src.astype(np.float32)) and not any(s["atom"].startswith("PLAN.") for v in r["steps"].values() for s in v))
    pl["layers"]["items"][0]["use"] = "maybe"
    p3.write_text(yaml.safe_dump(pl, allow_unicode=True), encoding="utf-8")
    check("层的 use 写错会指出来", raises(lambda: go(proj, tmp / "badlay", plan_path=p3, auto=False), "layers"))
    good = (up / "bass.layer-di.wav").read_bytes()
    common.write_wav(up / "bass.layer-di.wav", lay[: SR * 2], SR // 2, "FLOAT")
    man["layers"][1]["align_checked"] = True
    f.write_text(yaml.safe_dump(man, allow_unicode=True), encoding="utf-8")
    song = me.load_song(str(proj))
    was = dict(song["stems"])
    got = me.attach_layers(song, None, {})
    check("清单里有一层读不了：一层都不加，分轨原样，写提醒", not got["use"] and all(song["stems"][k] is was[k] for k in was) and any("对不上" in x for x in song["notes"]), song["notes"])
    (up / "bass.layer-di.wav").write_bytes(good)
    man["layers"][1]["align_checked"] = False
    f.write_text(yaml.safe_dump(man, allow_unicode=True), encoding="utf-8")
    r, m, sg = go(proj, tmp / "auto", session=True, layers="auto")
    sp = common.read_json(Path(r["session"]["plan"]))
    check("自动混音带着层跑：没有出错，工程各轨相加等于混音", not me.errors_in(r) and not r["session"]["errors"] and (e := rdb(session_sum(sp, m) - m.sum[: sg["mix_len"]], m.sum)) < -45, (me.errors_in(r), r["session"]["errors"]))

    had = man["layers"][0].get("sha256")
    man["layers"][0]["sha256"] = "0" * 64
    f.write_text(yaml.safe_dump(man, allow_unicode=True), encoding="utf-8")
    s1, s2 = me.load_song(str(proj)), me.load_song(str(proj))
    g1 = me.attach_layers(s1, None, {})
    g2 = me.attach_layers(s2, str(f), {}, {man["layers"][0]["id"]: {"use": True}})
    use = {x["id"]: (x["use"], x["why"]) for x in g1["items"]}
    bad = use.pop(man["layers"][0]["id"])
    check("层的文件做完以后被改过：这一条自动接入时不用并写明原因，别的照常用，计划里点名才用", not bad[0] and "被改过" in bad[1] and any(u for u, _ in use.values()) and g2["use"], (g1["items"], s2["notes"]))
    man["layers"][0]["sha256"] = had
    if had is None:
        man["layers"][0].pop("sha256")

    man["base_sha256"]["bass"] = "0" * 64
    f.write_text(yaml.safe_dump(man, allow_unicode=True), encoding="utf-8")
    r, m, _ = go(proj, tmp / "old", rep=rep, plan_only=True)
    check("分轨换过以后，旧的层自动用时不用并提醒，点名时报错", not r["_plan"]["layers"]["use"] and any("不是同一个文件" in x for x in r["_plan"]["notes"]) and raises(lambda: go(proj, tmp / "old2", rep=rep, plan_only=True, layers=str(f))), r["_plan"]["notes"])


def t_review(tmp: Path) -> None:
    """四家交叉审查找出来的问题，每条留一个能复现的检查。"""
    from form_audit import section_kind

    want = {"Chorus": "chorus", "副歌": "chorus", "후렴": "chorus", "Drop 1": "chorus", "Pre-Chorus": "", "预副歌": "", "프리코러스": "", "Post-Chorus": "", "Verse 2": "verse", "主歌": "verse", "Bridge": ""}
    check("段名：预副歌、后副歌不算副歌", {k: section_kind(k) for k in want} == want, {k: section_kind(k) for k in want if section_kind(k) != want[k]})
    secs = [{"name": "预副歌", "start_s": 0, "end_s": 20}, {"name": "副歌", "start_s": 20, "end_s": 30}]
    check("听题去副歌，不去更长的预副歌", post_run.pick_spots(secs, 40, 8, "Chorus")[2] == "副歌", post_run.pick_spots(secs, 40, 8, "Chorus"))

    parts = song_parts()
    src = sum(np.asarray(x, dtype=np.float64) for x in parts.values())

    # 错开两个样本：低频重，整条互相关几乎看不出来
    p = project(tmp / "two", {k: np.roll(v, 2, axis=0) for k, v in parts.items()}, mix=src)
    r, m, song = go(p, tmp / "two-o", auto=False)
    check("分轨整体晚 2 个样本也认得出来，挪齐以后高频能抵消", abs(r["alignment"]["shifted"]) == 2 and rdb(song["stems"]["drums"][SR: -SR] - parts["drums"][SR: -SR], parts["drums"]) < -90, r["alignment"])

    # 整曲里的贝斯只有分轨的 0.6 倍
    p = project(tmp / "gain", parts, mix=src - 0.4 * parts["bass"])
    r, _, _ = go(p, tmp / "gain-o", auto=False, plan_only=True)
    plan = r["_plan"]
    next(t for t in plan["tracks"] if t["id"] == "bass")["gain_db"] = 3
    f = tmp / "gain.yaml"
    f.write_text(me.dump_plan(plan), encoding="utf-8")
    r, m, _ = go(p, tmp / "gain-o2", plan_path=f, auto=False)
    d, w = np.asarray(m.premaster) - (src - 0.4 * parts["bass"]), 0.6 * parts["bass"] * (10 ** (3 / 20) - 1)
    check("整曲里那条轨比分轨小：叠上去的差值按实际增益折算", rdb(d - w, w) < -25 and "bass" in r["anchor"]["scaled_tracks"], (rdb(d - w, w), r["anchor"]["scaled_tracks"]))

    # 计划里的做法说了算
    bare = tmp / "bare"
    bare.mkdir()
    for k, v in parts.items():
        common.write_wav(bare / f"{k}.wav", v, SR, "FLOAT")
    r, _, _ = go(bare, tmp / "bare-o", mode="rebuild", plan_only=True)
    r, m, _ = go(bare, tmp / "bare-o2", plan_path=tmp / "bare-o" / "mix-plan.yaml")
    check("没有整曲、计划写的是 rebuild：照计划跑，不要求整曲", r["mode"] == "rebuild" and np.isfinite(m.premaster).all())
    check("没有整曲又要 anchor：说清楚缺什么", raises(lambda: go(bare, tmp / "bare-o3"), "原整曲"))

    # 同时有伴奏整轨和单轨
    both = tmp / "both"
    both.mkdir()
    inst = sum(np.asarray(v, dtype=np.float64) for k, v in parts.items() if k != "lead_vocals")
    for k, v in {**parts, "instrumental": inst}.items():
        common.write_wav(both / f"{k}.wav", v, SR, "FLOAT")
    got, ins, notes = pm.load_parts(both)
    tot = sum(np.asarray(v, dtype=np.float64) for v, _ in got.values())
    check("伴奏整轨和单轨同时在：只算一份，并写明", rdb(tot - src, src) < -60 and len(ins) == len(got) and notes, (sorted(got), notes))

    # 没有人声的歌
    p = project(tmp / "inst", {k: v for k, v in parts.items() if k != "lead_vocals"}, sections=[{"name": "Verse 1", "start_s": 0.0, "end_s": 6.8}, {"name": "Chorus", "start_s": 6.8, "end_s": 13.6}, {"name": "Verse 2", "start_s": 13.6, "end_s": 20.4}])
    r, _, _ = go(p, tmp / "inst-o", plan_only=True, want=["BUS.auto.chorus-lift"])
    check("没有主唱的歌也有段落自动化", any(a["atom"] == "BUS.auto.chorus-lift" and [s["name"] for s in a["spans"]] == ["Chorus"] for a in r["_plan"]["automation"]), r["_plan"]["automation"])

    # 有意抬过的段落要算进“原来的强弱差”
    p = project(tmp / "arc", parts)
    r, m, _ = go(p, tmp / "arc-o", auto=False)
    m.out["synth"], m.auto = m.sum, [{"atom": "X", "status": "run", "kind": "gain", "target": "synth", "auto": False, "spans": [{"name": "Chorus", "start_s": 6.8, "end_s": 13.6, "value": 3.0}]}]
    got = m._meant(SECTIONS)
    check("计划里抬了 3 dB 的副歌：段落推子把它算进目标", abs(got[1] - 3) < 0.1 and abs(got[0]) < 1e-6 and abs(got[2]) < 1e-6, got)

    # 跟着伴奏走的那一步
    k = m._keys([{"atom": next(a for a, d in m.lib["atoms"].items() if d.get("key_from") == "music_bus")}], dict(parts))
    check("键控“跟着伴奏走”：给的是人声以外的全部相加", rdb(np.asarray(k["music_bus"]).reshape(-1) - np.asarray(sum(parts[q] for q in ("drums", "bass", "synth"))).reshape(-1), src) < -90 and "music_bus" not in m._keys([], dict(parts)))

    # 骑行的验收指标
    t = np.arange(20 * SR) / SR
    lev = np.where((t % 4) < 2, 0.1, 0.05) * np.where(t < 10, 1.0, 2.0)
    flat = np.full(t.size, 0.08) * np.where(t < 10, 1.0, 2.0)
    s, two = np.sin(2 * np.pi * 440 * t), [{"name": "a", "start_s": 0, "end_s": 10}, {"name": "b", "start_s": 10, "end_s": 20}]
    kb, ka = (pm.k_power((s * q)[:, None], SR) for q in (lev, flat))
    check("骑行只看段内起伏：段内骑平是负数，段和段之间的差不算", pm.phrase_spread_change(kb, ka, two) < -3 and abs(pm.phrase_spread_change(kb, kb, two)) < 1e-9, pm.phrase_spread_change(kb, ka, two))


def t_reuse(tmp: Path) -> None:
    """哪份已有的母带能直接拿来比，参数和输入差一点都不行。"""
    import copy
    import master as mm

    proj = project(tmp, song_parts())
    take, genre = proj / "04_takes" / "take.wav", common.load_genre("pop-mandopop")
    r0, _ = quiet(mm.process, take, proj / "07_master" / "main", "tune", genre)
    use = lambda g=genre, s=take: post_run.reuse_master(proj, "tune", s, g)[0]  # noqa: E731
    check("同一个整曲、同一套设置：直接用已有的母带", use() == Path(r0["outputs"]["master_24bit"]), use())
    other = {}
    for name, (sec, k, v) in {"目标响度": ("qc", "lufs_target", -12.0), "天花板": ("qc", "true_peak_max_dbtp", -2.0), "限幅": ("master", "limiter_mode", "legacy"), "高通": ("master", "hpf_hz", 35.0)}.items():
        g = copy.deepcopy(genre)
        g[sec][k] = v
        other[name] = use(g)
    check("设置有一项不一样：重做，不拿来比", not any(other.values()), other)
    x, _ = common.read_audio(take)
    d = tmp / "other"
    d.mkdir()
    common.write_wav(d / "take.wav", -x, SR, "FLOAT")
    check("文件名和响度都一样、内容不一样：不当成同一个", use(s=d / "take.wav") is None)

    for f in (proj / "05_stems").glob("*.wav"):
        f.unlink()
    r, _ = quiet(post_run.run, str(proj), mode="master-only", out=tmp / "mo")
    check("只做母带：没有分轨也能跑，验收照实报", r["remix"] is None and r["status_ok"] == r["qc"]["technical_pass"] and r["qc"]["text"] in (tmp / "mo" / "master" / "post-report.md").read_text(encoding="utf-8"), r["qc"])
    old = post_run.common.load_genre
    try:
        post_run.common.load_genre = lambda i: {**old(i), "qc": {**old(i)["qc"], "lufs_target": -9.0}}
        r, _ = quiet(post_run.run, str(proj), mode="master-only", out=tmp / "mo2")
    finally:
        post_run.common.load_genre = old
    check("只做母带但没过验收：不报成功", not r["status_ok"] and r["qc"]["fail"], r["qc"])


def t_post(tmp: Path) -> None:
    cfg = vc.defaults()
    ok = {r["metric"]: 0.0 for r in cfg["regressions"]} | {"true_peak_dbtp": -1.3}
    check("没有变差：不列倒退，让人听完再定", post_run.regressions(ok, cfg) == [] and post_run.recommend([], cfg)[0] == "listen")
    bad = post_run.regressions({**ok, "true_peak_dbtp": -0.2}, cfg)
    check("真峰值越线：算重的倒退，推荐原整曲版", [b["id"] for b in bad] and bad[0]["weight"] == "hard" and post_run.recommend(bad, cfg)[0] == "original")
    soft = [r for r in cfg["regressions"] if r["weight"] == "soft"][:2]
    one = post_run.regressions({**ok, soft[0]["metric"]: soft[0]["value"] * 3}, cfg)
    check("一项轻的倒退：标出来，不推荐退回", len(one) == 1 and post_run.recommend(one, cfg)[0] == "listen", one)
    check("缺数的不判", post_run.regressions({}, cfg) == [])

    proj = project(tmp, song_parts())
    before = {p: common.sha256_file(p) for p in proj.rglob("*.wav")}
    r, _ = quiet(post_run.run, str(proj))
    m = proj / "07_master" / "post"
    a, b = common.read_audio(Path(r["original"]))[0], common.read_audio(Path(r["remix"]))[0]
    check("两版母带都在，长度一样，报告写了", a.shape == b.shape and (m / "post-report.md").is_file() and r["recommend"] in ("listen", "original"))
    check("原来的文件一个没动", all(common.sha256_file(p) == h for p, h in before.items()) and not list((proj / "08_delivery").rglob("*.wav")))
    key = common.read_json(m / "listen" / "ab-key.json")["key"]
    lv = [[pm.lufs_i(common.read_audio(m / "listen" / f)[0], SR) for f in q["files"]] for q in r["listen"]]
    check("听题：每题两段等响（差不到 0.3 LU），最多 3 个选项，答案单独放", len(r["listen"]) >= 2 and all(abs(x - y) < 0.3 for x, y in lv) and all(len(q["options"]) <= 3 for q in r["listen"]) and set(key) == {str(q["n"]) for q in r["listen"]}, lv)
    md = (m / "post-report.md").read_text(encoding="utf-8")
    check("报告里有前后表、听题和怎么退回", all(w in md for w in ("两版母带的数", "听题", "怎么退回")) and not re.search(r"\bnan\b", md.lower()), [ln for ln in md.splitlines() if "nan" in ln.lower()][:3] or [w for w in ("两版母带的数", "听题", "怎么退回") if w not in md])
    r, _ = quiet(post_run.run, str(proj), mode="master-only", out=tmp / "mo")
    check("master-only：只有原整曲版", r["remix"] is None and Path(r["original"]).is_file() and not (tmp / "mo" / "mix").exists())
    code, _ = quiet(post_run.main, [str(proj), "--dry-run", "--out", str(tmp / "dry")])
    check("--dry-run 只写计划", code == 0 and (tmp / "dry" / "mix" / "mix-plan.yaml").is_file() and not list((tmp / "dry").rglob("*.wav")))
    check("没有的项目返回 2", quiet(post_run.main, [str(tmp / "none")])[0] == 2)


# ====================================================================== finish
def t_finish(tmp: Path) -> None:
    n = SR
    x = np.full((n, 2), 0.2, dtype=np.float32)
    y, info = stems_build.fade_tail(x, SR)
    k = info["samples"]
    check("结尾不在零附近：淡到零，前面逐样本不变，长度 5 到 10 毫秒", y[-1].max() == 0 and np.array_equal(y[:-k], x[:-k]) and 5 <= info["fade_ms"] <= 10 and y.dtype == x.dtype, info)
    z = x.copy()
    z[-10:] = 0
    q, info = stems_build.fade_tail(z, SR)
    check("结尾本来就归零：原样返回", q is z and info is None)

    pj = {"qc_waivers": [{"date": "2026-01-02", "report": "tune_instrumental_qc-report", "check": "internal_silence", "decision": "保留", "measured": "1.7 s"}]}
    qc = lambda label, *f: {"label": label, "verdict": {"technical_pass": not f}, "checks": [{"name": c, "status": "FAIL", "value": 1, "limit": 0} for c in f]}  # noqa: E731
    check("豁免过的检查项不再算没过", finish.qc_ok(qc("tune_instrumental", "internal_silence"), pj) and len(finish.split_fails(qc("tune_instrumental", "internal_silence"), pj)[1]) == 1)
    check("别的文件、别的检查项、没写豁免的照旧不过", not finish.qc_ok(qc("tune_main", "internal_silence"), pj) and not finish.qc_ok(qc("tune_instrumental", "internal_silence", "true_peak"), pj) and not finish.qc_ok(qc("tune_instrumental", "internal_silence"), {}))
    check("要不要跑重混：默认不跑；项目里写了就跑；命令行说不要就不要", finish.post_settings({}, None, None) is None and finish.post_settings({"post": {"enabled": True, "mode": "rebuild"}}, None, None)["mode"] == "rebuild"
          and finish.post_settings({"post": {"enabled": True}}, False, None) is None and finish.post_settings({}, True, None)["mode"] == "anchor"
          and finish.post_settings({"post": {"enabled": True, "upgrade": True}}, None, None)["upgrade"] and finish.post_settings({}, None, None, True)["upgrade"] and not finish.post_settings({}, True, None)["upgrade"])

    parts = song_parts()
    proj = project(tmp, parts)
    for f in (proj / "05_stems").glob("*.wav"):
        f.unlink()
    (proj / "04_takes" / "take.wav").unlink()
    pj = common.read_json(proj / "project.json")
    del pj["selected_take"]
    common.write_json(proj / "project.json", pj)
    (proj / "inbox" / "stems").mkdir()
    zh = {"lead_vocals": "Lead Vocals", "drums": "Drums", "bass": "Bass", "synth": "Synth"}
    common.write_wav(proj / "inbox" / "tune.wav", sum(parts.values()) * 0.7, SR, "PCM_24")
    for i, (r, v) in enumerate(parts.items(), 1):
        common.write_wav(proj / "inbox" / "stems" / f"{i} {zh[r]}.wav", v * 0.7, SR, "PCM_24")
    r0, _ = quiet(finish.finish, proj, None, None, None, None)
    files = {p.relative_to(proj).as_posix() for d in ("06_mix", "07_master", "08_delivery") for p in (proj / d).rglob("*") if p.is_file()}
    main = common.sha256_file(proj / "07_master" / "main" / "tune_master_24bit.wav")
    check("finish 不加参数：没有重混的文件和字段", not any("/post" in f or "post-report" in f for f in files) and "post" not in r0 and "post_promoted" not in common.read_json(proj / "project.json"))
    up = proj / "06_mix" / "upgrade"
    up.mkdir()
    (up / "upgrade-layers.yaml").write_text(yaml.safe_dump({"version": 1, "tool": "sp.py upgrade", "base_sha256": {}, "layers": [], "replacements": []}), encoding="utf-8")
    (proj / "06_mix" / "post").mkdir()
    (proj / "06_mix" / "post" / "mix-plan.yaml").write_text("mode: anchor\n", encoding="utf-8")
    r1, _ = quiet(finish.finish, proj, None, None, None, None, post=True)
    kept = list((proj / "_archive").rglob("upgrade-layers.yaml"))
    check("重跑 finish：做好的伴奏升级还在，归档里也有；改过的混音计划告诉你在哪", (up / "upgrade-layers.yaml").is_file() and kept and any("mix-plan.yaml" in w and "_archive" in w for w in r1["warnings"]), r1["warnings"])
    fin = proj / "08_delivery" / "01_final_music"
    f2 = {p.relative_to(proj).as_posix() for d in ("06_mix", "07_master", "08_delivery") for p in (proj / d).rglob("*") if p.is_file()}
    extra = {f for f in f2 - files if not f.startswith(("06_mix/post/", "06_mix/upgrade/", "07_master/post/"))}
    check("finish --post：主版本逐字节不变，只多出 post 目录和两份报告", common.sha256_file(fin / "tune_master_24bit.wav") == main and "error" not in r1["post"] and extra == {"08_delivery/06_reports/post-report.md", "08_delivery/06_reports/post-report.json"} and files <= f2, (r1["post"].get("error"), extra, files - f2))
    check("不写原话不给换主版本", raises(lambda: finish.promote(proj, "post", ""), "--choice"))
    quiet(finish.promote, proj, "post", "三题都选 X")
    rec = common.read_json(proj / "project.json")["post_promoted"]
    check("--promote post：换上听过的那一份，原来的留着，记下谁和什么时候", [p.name for p in sorted(fin.glob("*24bit.wav"))] == ["tune_post_master_24bit.wav"] and common.sha256_file(fin / "tune_post_master_24bit.wav") == rec["sha256"]
          and common.sha256_file(fin / "original_master" / "tune_master_24bit.wav") == main and rec["choice"] == "三题都选 X" and rec["by"] == "用户" and rec["at"])
    quiet(finish.promote, proj, "original", "换回来")
    check("--promote original：回到原整曲母带", [p.name for p in sorted(fin.glob("*24bit.wav"))] == ["tune_master_24bit.wav"] and common.sha256_file(fin / "tune_master_24bit.wav") == main and not (fin / "original_master").exists())
    w = proj / "07_master" / "post" / "remix" / "tune_post_master_24bit.wav"
    w.write_bytes(w.read_bytes()[:-6] + b"\0\0\0\0\0\1")
    check("重混文件和报告里登记的不一样：不换", raises(lambda: finish.promote(proj, "post", "选 X"), "不是同一个文件"))
    code, _ = quiet(finish.main, [str(proj), "--promote", "original", "--choice", "再确认"])
    seen, old = {}, post_run.run
    try:
        post_run.run = lambda *a, **k: seen.update(k) or (_ for _ in ()).throw(RuntimeError("到这里就够了"))
        quiet(finish.run_post, proj, "tune", {"warnings": []}, {"mode": "anchor", "family": None}, "rock", Path("ref.wav"))
    finally:
        post_run.run = old
    check("finish 的模板和参考曲也给重混版的母带", seen.get("genre_id") == "rock" and seen.get("reference") == Path("ref.wav"), seen)
    check("命令行 --promote 能用", code in (0, 1) and common.read_json(proj / "project.json")["post_promoted"]["version"] == "original")


def t_skip(tmp: Path) -> None:
    lib = pa.load_library()
    space = sorted(a for a in lib["atoms"] if a.startswith("SPC."))
    parts = song_parts()
    proj = project(tmp, parts)
    sends = lambda d: [s for t in yaml.safe_load((d / "mix-plan.yaml").read_text(encoding="utf-8"))["tracks"] for s in t["sends"]]  # noqa: E731
    r0, m0, _ = go(proj, tmp / "s0", mode="rebuild")
    rep = r0["_rep"]
    check("跳过：对照这一遍有混响和延迟的返回", any(q["used"] for q in r0["returns"]) and m0.wet_on, [(q["return"], q["why"]) for q in r0["returns"]])
    r1, m1, _ = go(proj, tmp / "s1", rep=rep, mode="rebuild", skip=space)
    ss = sends(tmp / "s1")
    check("跳过全部空间原子：返回列表是空的，不送，计划和报告都写了原因", r1["returns"] == [] and ss and not any(s["use"] for s in ss) and all("点名跳过" in s["why"] for s in ss)
          and any("点名跳过" in n for n in r1["notes"]), (r1["returns"], ss, r1["notes"]))
    check("跳过全部空间原子：声音和不跳过时不同，没有湿声文件", not m1.wet_on and not np.array_equal(m0.premaster, m1.premaster) and not any((tmp / "s1" / "buses" / f"{k}.wav").exists() for k in ("reverb", "delay")))
    six, one = vc.defaults()["engine"]["light_comp"], "VOC.eq.warm-tilt"
    did = lambda r: {s["atom"] for v in r["steps"].values() for s in v if s["atom"] in six and s["status"] in ("run", "halved")}  # noqa: E731
    on = lambda r, k: [s["atom"] for s in r["steps"][k] if s["status"] in ("run", "halved")]  # noqa: E731
    saved = lambda d: yaml.safe_load((d / "mix-plan.yaml").read_text(encoding="utf-8"))  # noqa: E731
    r2, m2, _ = go(proj, tmp / "s2", rep=rep, plan_path=tmp / "s0" / "mix-plan.yaml", skip=[*space, one], light=True)
    check("拿以前写好的计划再跳过：一样没有返回", r2["returns"] == [] and not m2.wet_on and not any(s["use"] for s in sends(tmp / "s2")), r2["returns"])
    check("拿以前写好的计划再跳过一步：轨上写成 run 的那一步也不做了；少压缩对旧计划一样管用", one in on(r0, "lead_vocals") and one not in on(r2, "lead_vocals") and did(r0) and not did(r2), (on(r2, "lead_vocals"), did(r2)))
    ran = lambda r, a: [(q["return"], s["status"]) for q in r["returns"] for s in q["steps"] if s["atom"] == a and s["status"] in ("run", "halved")]  # noqa: E731
    one = "SPC.send.deess"
    r3, m3, _ = go(proj, tmp / "s3", rep=rep, mode="rebuild", skip=[one], light=True, want=["MIX.comp.glue"])
    same = [q["return"] for q in r3["returns"] if q["used"]] == [q["return"] for q in r0["returns"] if q["used"]]
    check("只跳过返回里的一步（发送前去齿音）：返回都还在，这一步不做", ran(r0, one) and not ran(r3, one) and same and m3.wet_on, (ran(r0, one), ran(r3, one), same))

    # --no-auto：手写的发送照样送；没写的说明是“不自动处理”，不是“点名跳过”
    _, _, _ = go(proj, tmp / "s4", rep=rep, mode="rebuild", auto=False, plan_only=True)
    plan = yaml.safe_load((tmp / "s4" / "mix-plan.yaml").read_text(encoding="utf-8"))
    row = next(s for t in plan["tracks"] if t["id"] == "lead_vocals" for s in t["sends"] if s["to"] == "plate")
    auto_why = all("--no-auto" in s["why"] for t in plan["tracks"] for s in t["sends"])
    row["use"] = True
    (tmp / "p4.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    r4, m4, _ = go(proj, tmp / "s5", rep=rep, plan_path=tmp / "p4.yaml")
    check("--no-auto：计划里手写的发送照样有返回", auto_why and [q["return"] for q in r4["returns"] if q["used"]] == ["plate"] and m4.wet_on, (auto_why, [(q["return"], q["used"], q["why"]) for q in r4["returns"]]))

    # 少压缩（--light-comp）
    check("少压缩：默认没开，两处总线压缩照做；那六个原子都在库里", did(r0) >= {"BUS.drum.glue", "MIX.comp.glue"} and not saved(tmp / "s0")["skip"] and len(six) == 6 and set(six) <= set(lib["atoms"]), (did(r0), saved(tmp / "s0")["skip"]))
    check("少压缩：打开以后鼓总线不压，点名要的混音总线照压，各轨别的处理不变，计划和报告都写明", did(r3) == {"MIX.comp.glue"} and all(on(r3, k) == on(r0, k) for k in parts) and set(saved(tmp / "s3")["skip"]) == {*six, one} - {"MIX.comp.glue"}
          and any("--light-comp" in n and "BUS.drum.glue" in n for n in r3["notes"]), (did(r3), saved(tmp / "s3")["skip"], r3["notes"]))
    code, _ = quiet(post_run.main, [str(proj), "--dry-run", "--light-comp", "--out", str(tmp / "p")])
    c2, _ = quiet(me.main, [str(proj), "--write-plan-only", "--light-comp", "--out", str(tmp / "q")])
    check("命令行 post 和 mix 都认 --light-comp", code == 0 and c2 == 0 and set(saved(tmp / "p" / "mix")["skip"]) == set(saved(tmp / "q")["skip"]) == set(six))

    # 单条人声
    inp = {"x": parts["lead_vocals"], "sr": SR, "track": "lead_vocals", "stems": {}, "mix": None, "sections": [], "bpm": 120, "notes": []}
    v0, v1 = vc.process(inp, "lead_vocals", family="pop"), vc.process(inp, "lead_vocals", family="pop", skip=space)
    back = v1["report"]["returns"]
    check("vocal --skip：没有混响和延迟，每条返回写了原因；不跳过时有", (np.any(v0["reverb"]) or np.any(v0["delay"])) and not np.any(v1["reverb"]) and not np.any(v1["delay"]) and back and all(not s["run"] and "点名跳过" in s["reason"] for s in back), back)
    v2 = vc.process(inp, "lead_vocals", family="pop", skip=space, dry_run=True)["report"]["sends"]
    check("vocal --dry-run --skip：计划里也写不送", v2 and all(not s["run"] and "点名跳过" in s["reason"] for s in v2), v2)
    w = tmp / "v.wav"
    common.write_wav(w, parts["lead_vocals"], SR, "PCM_24")
    code, _ = quiet(vc.main, [str(w), "--out", str(tmp / "vc"), "--skip", "SPC.*"])
    check("名单里认 SPC.*：是全部空间原子；对不上的不悄悄放过", pa.id_list("SPC.*，BUS.music.glue") == [*(a for a in lib["atoms"] if a.startswith("SPC.")), "BUS.music.glue"] and len(space) > 10
          and quiet(vc.main, [str(w), "--skip", "SPX.*"])[0] == 2 and quiet(me.main, [str(proj), "--skip", "SPX.*"])[0] == 2 and quiet(post_run.main, [str(proj), "--dry-run", "--out", str(tmp / "z"), "--skip", "SPX.*"])[0] == 2)
    check("命令行 vocal --skip 'SPC.*'：不写湿声", code == 0 and not [p.name for p in (tmp / "vc").glob("*.wav") if "reverb" in p.name or "delay" in p.name], sorted(p.name for p in (tmp / "vc").glob("*")))


SUITES = {"vocal": t_vocal, "mix": t_mix, "layers": t_layers, "review": t_review, "reuse": t_reuse, "post": t_post, "finish": t_finish, "skip": t_skip}


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_mix", description="人声链、混音引擎、后期总流程和 finish 接入的自测")
    ap.add_argument("--only", help="只跑哪几组：" + ",".join(SUITES))
    a = ap.parse_args(argv)
    names = [w for w in (a.only or ",".join(SUITES)).split(",") if w]
    if any(n not in SUITES for n in names):
        print(f"没有这一组: {a.only}", file=sys.stderr)
        return 2
    RES.clear()
    for n in names:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="suno-mix-") as d:
            try:
                SUITES[n](Path(d))
            except Exception as e:  # noqa: BLE001  一组崩了接着跑下一组
                check(f"{n} 这一组跑完", False, f"{type(e).__name__}: {e} | " + " | ".join(ln.strip() for ln in traceback.format_exc().splitlines()[-7:-1]))
        print(f"  {n}: {time.perf_counter() - t0:.1f} 秒")
    ok = sum(r[1] for r in RES)
    for name, _, d in [r for r in RES if not r[1]]:
        print(f"没过：{name}  {d}")
    print(f"人声与混音自测: {ok}/{len(RES)} 通过")
    return 0 if ok == len(RES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
