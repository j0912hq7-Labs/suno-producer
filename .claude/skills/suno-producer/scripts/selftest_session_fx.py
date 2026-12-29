"""session_fx.py（sp.py session-mix）的自测：换算往返、状态块、映射、计划检查、工程文本、默认计划、命令行；有 REAPER 时再真的打开、读回、渲染。

用法
  python selftest_session_fx.py [--only 关键字] [--numbers] [--no-reaper]
    --only       只跑名字里带这个关键字的分组（quiet convert chunk map plan rpp default cli reaper）
    --numbers    通过的条目也打印量到的数
    --no-reaper  不跑要 REAPER 的分组
退出码  0 全部通过；1 有失败。末行“REAPER 混音工程自测: N/M 通过”。
全部用合成信号，写在系统临时目录里，跑完删掉；没有 REAPER 时那一组写 [SKIP]，不算失败。
"""
from __future__ import annotations

import argparse
import ast
import base64
import contextlib
import copy
import io
import json
import math
import struct
import sys
import tempfile
import time
import warnings
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import fx_core as fc  # noqa: E402
import fx_registry  # noqa: E402
import session_fx as S  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
SKIPS: list[str] = []
SR = 48000
TMP: Path = Path(".")


def expect(name: str, ok, detail="") -> None:
    RESULTS.append((name, bool(ok), str(detail)))


def near(name: str, got: float, want: float, tol: float, unit: str = "") -> None:
    expect(name, math.isfinite(got) and abs(got - want) <= tol, f"量到 {got:.4f}{unit}，应为 {want:.4f} ±{tol:g}{unit}")


def raises(name: str, fn, exc=S.SessionError, has: str = "") -> None:
    try:
        fn()
    except exc as e:
        expect(name, has in str(e), str(e))
    except Exception as e:  # noqa: BLE001
        expect(name, False, f"抛的是 {type(e).__name__}: {e}")
    else:
        expect(name, False, "没有报错")


def wav(name: str, x: np.ndarray, folder: Path | None = None, subtype: str = "PCM_24") -> str:
    import soundfile as sf

    f = (folder or TMP) / name
    f.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(f), np.stack([x, x], 1) if x.ndim == 1 else x, SR, subtype=subtype)
    return str(f)


def read(f) -> np.ndarray:
    import soundfile as sf

    return sf.read(str(f), dtype="float64", always_2d=True)[0]


def sine(hz: float, sec: float, amp: float) -> np.ndarray:
    return amp * np.sin(2 * np.pi * hz * np.arange(int(sec * SR)) / SR)


# ============================================================ 换算
def t_convert() -> None:
    f = np.geomspace(20, 24000, 50)
    err = max(abs(S.eq_freq_hz(S.eq_freq_raw(x)) / x - 1) for x in f)
    expect("ReaEQ 频率旋钮往返", err < 1e-9, f"最大相对误差 {err:.1e}")
    near("频率旋钮两端", S.eq_freq_raw(20.0), 0.0, 1e-12)
    near("频率旋钮上端", S.eq_freq_raw(24000.0), 1.0, 1e-12)
    err = max(abs(S.bw_to_q(S.q_to_bw(q, h, SR), h, SR) / q - 1) for q in (0.3, 0.7071, 1.4, 6, 20) for h in (60, 1000, 9000, 18000))
    expect("Q 和倍频程带宽往返", err < 1e-9, f"最大相对误差 {err:.1e}")
    near("低频处 Q=1 的带宽是 2·asinh(0.5)/ln2", S.q_to_bw(1.0, 20.0, SR), 2 * math.asinh(0.5) / math.log(2), 1e-4, " 倍频程")
    near("Q=0.7071 的搁架对应带宽 1", S.shelf_q_to_bw(0.70710678, 6.0), 1.0, 1e-6)
    err = max(abs(S.shelf_bw_to_q(S.shelf_q_to_bw(q, g), g) / q - 1) for q in (0.4, 0.6, 0.7071) for g in (-9, -2, 1.5, 6))
    expect("搁架 q 往返", err < 1e-9, f"最大相对误差 {err:.1e}")
    near("dB 和线性往返", S.lin2db(S.db2lin(-17.3)), -17.3, 1e-9, " dB")
    expect("−150 dB 以下当作关掉", S.db2lin(-150) == 0.0 and S.lin2db(0.0) == -150.0)
    near("JSFX 的 dB 是 2^(dB/6)", 2 ** (S.js_db(-13.0) / 6), 10 ** (-13.0 / 20), 1e-9)
    near("120 BPM 附点八分音符", S.note_ms("1/8d", 120), 375.0, 1e-9, " ms")
    near("120 BPM 四分三连音", S.note_ms("1/4t", 120), 1000 / 3, 1e-9, " ms")
    raises("不认识的音符长度报错", lambda: S.note_ms("1/5", 120))
    rooms = [S.verb_room(d) for d in (0.4, 0.8, 1.6, 3.0)]
    expect("混响时间换算递增", all(a[0] < b[0] for a, b in zip(rooms, rooms[1:])), rooms)
    expect("混响时间查表误差小于 1%", all(abs(r[1] / d - 1) < 0.01 for r, d in zip(rooms, (0.4, 0.8, 1.6, 3.0))), rooms)
    near("够不着的混响时间给表里的边界", S.verb_room(60.0)[1], 10.5, 1e-6, " s")
    for ratio, knee, rng in ((4, 6, 3), (3, 6, 1.5), (4, 6, 6)):
        fit = S.fit_ducker(ratio, knee, rng)
        expect(f"闪避的静态曲线拟合（最多 {rng} dB）：上限不超过 1.1 倍，均方根误差小于上限的 25%", fit["rms_err_db"] < 0.25 * rng and rng <= fit["cap_db"] <= 1.1001 * rng, fit)


# ============================================================ 状态块
def unpack(lines: list[str]) -> tuple[bytes, bytes, bytes]:
    """<VST> 块 → (头, 状态, 尾)。"""
    body = [base64.b64decode(s) for s in lines[1:-1]]
    return body[0], b"".join(body[1:-1]), body[-1]


def t_chunk() -> None:
    expect("插件 id 的十六进制和 REAPER 自己写的一致", S.vst_hex(1919247729, "reaeq.dll") == "56535472656571726561657100000000")
    n = S.eq_node([{"kind": "peak", "freq": 1000, "gain_db": -3, "bw": 1.2}, {"kind": "hp", "freq": 80, "bw": 2.0}], SR, 1.5)
    lines = S.vst_lines("ReaEQ", n.state)
    head, state, tail = unpack(lines)
    expect("头里的状态长度等于实际长度", struct.unpack_from("<i", head, len(head) - 12)[0] == len(state) == len(n.state), len(state))
    expect("base64 每行不超过 280 个字符", max(map(len, lines[1:])) <= 280)
    expect("块尾是固定的 6 个字节", len(tail) == 6)
    ver, k = struct.unpack_from("<ii", state)
    b0, b1 = struct.unpack_from("<iiddd", state, 8), struct.unpack_from("<iiddd", state, 8 + 33)
    expect("ReaEQ 段数、类型、频率", (ver, k, b0[0], b1[0], b0[2], b1[2]) == (33, 2, 8, 4, 1000.0, 80.0), (b0, b1))
    near("ReaEQ 段增益", S.lin2db(b0[3]), -3.0, 1e-9, " dB")
    near("ReaEQ 总增益", S.lin2db(struct.unpack_from("<d", state, 8 + 66 + 8)[0]), 1.5, 1e-9, " dB")
    v = struct.unpack("<21f", S.comp_node(thr_db=-20, ratio=3, attack_ms=8, release_ms=120, knee_db=6, rms_ms=5, key="sidechain", out_db=2).state[8:])
    for nm, got, want in (("阈值", S.lin2db(v[0]), -20), ("压缩比", v[1] * 99 + 1, 3), ("起音", v[2] * 500, 8), ("释放", v[3] * 5000, 120), ("输出", S.lin2db(v[11]), 2), ("RMS 窗", v[13] * 100, 5), ("拐点", v[14] * 24, 6),
                          ("检波选 3/4 声道", v[8] * 1084, 2)):
        near(f"ReaComp {nm}往返", got, want, 1e-3)
    st = S.limit_node(thr_db=-6, ceil_db=-1, release_db_s=15).state
    t = struct.unpack("<iiddiidd", st)
    expect("ReaLimit 状态 48 字节，阈值和天花板直接是 dB", len(st) == 48 and t[2:4] == (-6.0, -1.0) and t[1] == 1, t)
    st = S.delay_node([{"ms": 250, "feedback": 0.3, "pan": -1}, {"ms": 262, "feedback": 0.3, "pan": 1}]).state
    a = struct.unpack_from("<i10f", st, 32)
    expect("ReaDelay 两个抽头，长度对", struct.unpack_from("<i", st, 8)[0] == 2 and len(st) == 32 + 2 * 44 and abs(a[2] * 10000 - 250) < 1e-3 and a[10] == 0.0, a)
    st = S.xcomp_node([{"top_hz": 6000, "thr_db": 0, "ratio": 1, "knee_db": 0, "attack_ms": 15, "release_ms": 150, "rms_ms": 5}, {"top_hz": 24000, "thr_db": -30, "ratio": 4, "knee_db": 3, "attack_ms": 1, "release_ms": 50, "rms_ms": 5}]).state
    b = struct.unpack_from("<dddddiiii", st, 8 + 56)
    expect("ReaXcomp 第二段", struct.unpack_from("<ii", st) == (56, 2) and b[0] == 24000 and abs(S.lin2db(b[2]) + 30) < 1e-9 and b[3:5] == (4.0, 3.0) and b[5:] == (1, 50, 5, 16), b)
    expect("JSFX 一行 64 个字段，没用到的写短横", len(S.js_lines("loser/Saturation", [20])[1].split()) == 64 and S.js_lines("a b/c", [])[0] == '<JS "a b/c" ""')
    expect("Lua 字面量转义", S.lua_value({"a": 'x"\\\n', "b": [1, True, None]}) == '{["a"] = "x\\"\\\\\\n", ["b"] = {1, true, nil}}', S.lua_value({"a": 'x"\\\n'}))


# ============================================================ 映射
def rbj_pass(t: int, f: float, q: float) -> np.ndarray:
    """RBJ 的二阶低通（t=3）或高通（t=4）。"""
    w = 2 * math.pi * f / SR
    al, c = math.sin(w) / (2 * q), math.cos(w)
    b = [(1 - c) / 2, 1 - c, (1 - c) / 2] if t == 3 else [(1 + c) / 2, -(1 + c), (1 + c) / 2]
    return np.array([[v / (1 + al) for v in b] + [1.0, -2 * c / (1 + al), (1 - al) / (1 + al)]])


def reaeq_response(n: S.Node, freqs: np.ndarray) -> np.ndarray:
    """按 ReaEQ 的状态块算它的幅频（dB）：段类型和带宽换回 RBJ 双二阶。实测和 REAPER 渲染出来的一致。"""
    k = struct.unpack_from("<i", n.state, 4)[0]
    h = np.zeros(len(freqs))
    for i in range(k):
        t, _, f, g, bw = struct.unpack_from("<iiddd", n.state, 8 + 33 * i)
        g = S.lin2db(g)
        if t in (0, 1):
            sos = fc.biquad_sos("low_shelf" if t == 0 else "high_shelf", f, SR, g, S.shelf_bw_to_q(bw, g))
        elif t == 8:
            sos = fc.biquad_sos("peak", f, SR, g, S.bw_to_q(bw, f, SR))
        else:
            sos = rbj_pass(t, f, S.bw_to_q(bw, f, SR)) if t in (3, 4) else fc.biquad_sos("notch", f, SR, 0.0, S.bw_to_q(bw, f, SR))
        h += 20 * np.log10(np.maximum(fc.sos_mag(sos, freqs, SR), 1e-9))
    return h + S.lin2db(struct.unpack_from("<d", n.state, 16 + 33 * k)[0])


def mapped(step: dict, bpm=120) -> S.Mapped:
    return S.map_fx(S.normalize_step(step), SR, bpm)


SAMPLE = {"eq": {"bands": [{"type": "peak", "freq": 1000, "gain_db": 2}]}, "linear_phase_eq": {"bands": [{"type": "peak", "freq": 1000, "gain_db": 2}]}, "peak": {"gain_db": 2}, "low_shelf": {"gain_db": 2},
          "high_shelf": {"gain_db": 2}, "tilt": {"gain_db": 1}, "gain": {"gain_db": -2}, "deesser": {"threshold_mode": "absolute", "threshold_db": -20}, "time_shift": {"shift_samples": 40}, "ms_width": {"width": 1.2},
          "transient_shaper": {"attack_db": 3}, "js": {"path": "loser/Saturation", "values": [10]}, "vst3": {"name": "VST3: X", "params": {"Mix": 20}}}


def t_map() -> None:
    fs = np.geomspace(25, 19000, 300)
    rows = [{"type": "hpf", "freq": 90, "slope": 24}, {"type": "peak", "freq": 350, "gain_db": -3, "q": 1.4}, {"type": "high_shelf", "freq": 9000, "gain_db": 2.5}, {"type": "low_shelf", "freq": 150, "gain_db": -2, "q": 0.6},
            {"type": "lpf", "freq": 16000, "slope": 12}, {"type": "notch", "freq": 3000, "q": 8}]
    want = 20 * np.log10(np.maximum(fc.sos_mag(fc.eq_sos(fc.normalize_bands(rows), SR), fs, SR), 1e-9))
    got = reaeq_response(mapped({"fx": "eq", "bands": rows}).nodes[0], fs)
    ok = want > -40
    expect("eq 换到 ReaEQ 后曲线不变（最大差 0.02 dB 以内）", np.max(np.abs(got - want)[ok]) < 0.02, f"最大差 {np.max(np.abs(got - want)[ok]):.4f} dB")
    m = mapped({"fx": "tilt", "pivot_hz": 800, "gain_db": 3})
    d = np.max(np.abs(reaeq_response(m.nodes[0], fs) - 20 * np.log10(fc.sos_mag(fc.tilt_sos(800, 3, SR), fs, SR))))
    expect("tilt 拟合的偏差写在说明里而且小于 0.3 dB", d < 0.3 and "最大偏差" in "".join(m.notes), f"{d:.3f} dB；{m.notes}")
    expect("48 dB/oct 的高通是四段", struct.unpack_from("<i", mapped({"fx": "hpf", "freq_hz": 100, "slope_db_oct": 48}).nodes[0].state, 4)[0] == 4)
    n = mapped({"fx": "gain", "gain_db": -4.5}).nodes[0]
    expect("gain 是 0 段的 ReaEQ，只有总增益", struct.unpack_from("<i", n.state, 4)[0] == 0 and abs(reaeq_response(n, fs)[0] + 4.5) < 1e-9)
    bad = []
    for name in S.FX_MAP:
        m = mapped({"fx": name, **SAMPLE.get(name, {})}) if name not in ("phaser",) else mapped({"fx": name, "mix": 0.4})
        if m.skipped or not m.nodes:
            bad.append((name, m.skipped))
    expect(f"映射表里的 {len(S.FX_MAP)} 个效果都真的能映射", not bad, bad)
    left = [n for n in fx_registry.adapters() if n not in S.FX_MAP] if isinstance(fx_registry.adapters(), dict) else [a["name"] for a in fx_registry.adapters() if a["name"] not in S.FX_MAP]
    silent = [n for n in left if not S.map_fx({"fx": n, "params": {}, "explicit": {}, "clamped": [], "wet": 1.0, "bypass": False}, SR, 120).skipped]
    expect(f"没有映射的 {len(left)} 个效果都写明跳过原因", left and not silent, silent)
    expect("跳过的说明里给了替代做法", "fx apply" in mapped({"fx": "match_eq"}).skipped)
    expect("别名认得", all(S.normalize_step({"fx": a})["fx"] == b for a, b in S.ALIASES.items()))
    expect("平铺和 params 两种写法结果一样", S.normalize_step({"fx": "comp", "ratio": 3})["params"] == S.normalize_step({"fx": "compressor", "params": {"ratio": 3}})["params"])
    raises("同一个参数写两次报错", lambda: S.normalize_step({"fx": "comp", "ratio": 3, "params": {"ratio": 2}}), has="各写了一次")
    raises("没有的效果报错", lambda: S.normalize_step({"fx": "魔法"}), has="没有这个效果")
    raises("没有的参数报错", lambda: S.normalize_step({"fx": "comp", "速度": 3}))
    raises("wet 超出 0–1 报错", lambda: S.normalize_step({"fx": "comp", "wet": 1.5}), has="wet")
    m = mapped({"fx": "comp", "range_db": 5, "ratio": 2})
    expect("没有对应的参数逐条写明", any("range_db=5" in n and "没用上" in n for n in m.notes), m.notes)
    expect("超出范围的参数写明被夹回", any("下限" in n for n in mapped({"fx": "comp", "ratio": 0.5}).notes), mapped({"fx": "comp", "ratio": 0.5}).notes)
    near("按 dBFS 的去齿音阈值可以低于登记的下限", mapped({"fx": "deesser", "threshold_mode": "absolute", "threshold_db": -38}).nodes[0].expect[9 + 2].phys, -38.0, 1e-9, " dB")
    expect("相对阈值的去齿音跳过并写原因", "relative" in mapped({"fx": "deesser"}).skipped)
    expect("mix 和 wet 相乘后写到效果器的干湿", abs(mapped({"fx": "comp", "mix": 0.5, "wet": 0.6}).nodes[0].wet - 0.3) < 1e-12)
    expect("不是纯湿的来回延时跳过并写原因", "返回轨" in mapped({"fx": "delay", "ping_pong": True, "mix": 0.3}).skipped)
    near("延时的音符长度按速度换", mapped({"fx": "delay", "note": "1/4", "mix": 1}, 100).nodes[0].expect[2 + 0].phys, 600.0, 1e-6, " ms")
    raises("写了音符长度但没有速度就报错", lambda: mapped({"fx": "delay", "note": "1/4"}, None), has="速度")
    expect("闪避映射成外部侧链的 ReaComp", mapped({"fx": "duck", "range_db": 3}).nodes[0].expect[7].raw == S.SIGN_IN_AUX)
    expect("旁通传到节点", mapped({"fx": "gain", "gain_db": 1, "bypass": True}).nodes[0].bypass)


# ============================================================ 计划检查
def base_plan() -> dict:
    x = sine(300, 2, 0.2)
    a, b, c = wav("a.wav", x), wav("b.wav", sine(70, 2, 0.3)), wav("c.wav", sine(1000, 2, 0.1))
    return {"schema": S.PLAN_SCHEMA, "title": "自测", "sample_rate": SR, "tempo": {"bpm": 120}, "tail_s": 1.0,
            "buses": [{"id": "voc", "name": '人声 "引号"'}, {"id": "inner", "parent": "voc", "gain_db": -1}, {"id": "bass", "fx": [{"fx": "ducker", "threshold_db": -30, "range_db": 6}]}, {"id": "space"}],
            "tracks": [{"id": "lead", "file": a, "bus": "inner", "gain_db": -3, "pan": 0.2, "fx": [{"fx": "hpf", "freq_hz": 90}]}, {"id": "kick", "file": b, "bus": "mix"}, {"id": "sub", "file": c, "bus": "bass", "polarity": "-", "trim_db": -2}],
            "returns": [{"id": "verb", "name": "混响", "bus": "space", "fx": [{"fx": "reverb", "mix": 1}]}],
            "sends": [{"id": "s1", "from": "lead", "to": "verb", "db": -12}, {"id": "sc", "from": "kick", "to": "bass", "mode": "pre-fader", "dest": "sidechain"}],
            "envelopes": [{"target": "lead", "param": "volume_prefx", "points": [{"t": 0, "db": 0}, {"t": 1, "db": 2}]}, {"param": "send:s1", "points": [{"t": 0, "db": -150}, {"t": 1.5, "db": 0}, {"t": 1.8, "db": 0}]}],
            "markers": [{"name": "Verse", "start_s": 0, "end_s": 1}, {"name": "Chorus", "start_s": "0:01", "end_s": 2}, {"name": "点", "start_s": 0.5}], "reference": {"file": a}}


def t_plan() -> None:
    good, errs, warns = S.check_plan(base_plan())
    expect("正例没有错误", not errs, errs)
    expect("补齐默认值", good["tracks"][1]["gain_db"] == 0.0 and good["buses"][0]["parent"] == "mix" and good["sends"][0]["mode"] == "post-fader")
    expect("时间写成 0:01 也认", good["markers"][1]["start_s"] == 1.0)

    def bad(name: str, has: str, edit) -> None:
        p = copy.deepcopy(base_plan())
        edit(p)
        e = S.check_plan(p)[1]
        expect(f"反例：{name}", any(has in x for x in e), e)

    bad("schema 不对", "schema", lambda p: p.update(schema="x"))
    bad("不认识的顶层键", "不认识的键", lambda p: p.update(foo=1))
    bad("不认识的轨字段", "不认识的键: volume", lambda p: p["tracks"][0].update(volume=1))
    bad("没有轨", "tracks 是空的", lambda p: p.update(tracks=[]))
    bad("音频不存在", "文件不存在", lambda p: p["tracks"][0].update(file=str(TMP / "没有.wav")))
    bad("id 重复", "id 重复", lambda p: p["tracks"][1].update(id="lead"))
    bad("id 有空格", "id 要用", lambda p: p["tracks"][1].update(id="a b"))
    bad("总线不存在", "不是总线", lambda p: p["tracks"][0].update(bus="nope"))
    bad("总线绕圈", "绕成了圈", lambda p: p["buses"][0].update(parent="inner"))
    bad("发送绕圈", "绕成了圈", lambda p: p["sends"].append({"id": "s9", "from": "verb", "to": "lead"}))
    bad("发送的目标不存在", "找不到", lambda p: p["sends"][0].update(to="nope"))
    bad("发送模式写错", "mode 只能", lambda p: p["sends"][0].update(mode="post"))
    bad("推子超范围", "gain_db 要是", lambda p: p["tracks"][0].update(gain_db=60))
    bad("推子不是数", "gain_db 要是", lambda p: p["tracks"][0].update(gain_db="大"))
    bad("声像超范围", "pan 要是", lambda p: p["tracks"][0].update(pan=2))
    bad("效果名写错", "没有这个效果", lambda p: p["tracks"][0].update(fx=[{"fx": "reeverb"}]))
    bad("用了侧链但没接", "没有 dest=sidechain", lambda p: p["sends"].pop(1))
    bad("父子两级都收侧链", "漏进上级", lambda p: (p["tracks"][2]["fx"].append({"fx": "ducker", "threshold_db": -30}) if p["tracks"][2].get("fx") else p["tracks"][2].update(fx=[{"fx": "ducker", "threshold_db": -30}]),
                                                    p["sends"].append({"id": "sc2", "from": "kick", "to": "sub", "dest": "sidechain"})))
    bad("包络参数不支持", "效果器参数的包络还不支持", lambda p: p["envelopes"][0].update(param="fx:1:gain"))
    bad("包络点没按时间排", "没按时间排", lambda p: p["envelopes"][0].update(points=[{"t": 1, "db": 0}, {"t": 0, "db": 0}]))
    bad("包络点写错", "写错的点", lambda p: p["envelopes"][0].update(points=[{"t": 0}]))
    bad("包络指向不存在的发送", "找不到这个发送", lambda p: p["envelopes"][1].update(param="send:zz"))
    bad("同一参数两条包络", "已经有一条包络", lambda p: p["envelopes"].append(dict(p["envelopes"][0])))
    bad("段落的结束早于开始", "end_s", lambda p: p["markers"][0].update(end_s=-1))
    p = base_plan()
    p["returns"][0]["fx"] = [{"fx": "reverb", "mix": 0.3}]
    expect("返回轨 mix 不是 1 给提醒", any("要写 1" in w for w in S.check_plan(p)[2]))
    p = base_plan()
    p.pop("tempo")
    expect("没有速度给提醒", any("没有速度" in w for w in S.check_plan(p)[2]))
    p = base_plan()
    p["tracks"][0]["file"] = "a.wav"
    expect("相对路径按计划文件所在目录找", not S.check_plan(p, TMP)[1])


# ============================================================ 工程文本
def t_rpp() -> None:
    plan, errs, _ = S.check_plan(base_plan())
    entries = S.layout(plan)
    S.map_plan(plan, entries)
    text = S.build_rpp(plan, entries)
    st = S.rpp_stats(text)
    ids = [e.id for e in entries]
    expect("括号配平", st["balanced"])
    expect("轨数 = 对照 + 混音总线 + 总线 + 分轨 + 返回", len(st["tracks"]) == 1 + 1 + 4 + 3 + 1, len(st["tracks"]))
    expect("文件夹开合归零", st["end_folder_depth"] == 0, st["end_folder_depth"])
    expect("文件夹层数和计划一致", [t["folder_depth"] for t in st["tracks"]] == [e.depth for e in entries], [(e.id, e.depth) for e in entries])
    expect("主唱在 混音总线/人声/内层 下面", entries[ids.index("lead")].depth == 3)
    expect("对照轨在最前、静音、不在混音总线里", ids[0] == "reference" and st["tracks"][0]["mute"] and entries[0].depth == 0 and sum(t["mute"] for t in st["tracks"]) == 1)
    r = st["tracks"][ids.index("verb")]["recv"][0]
    expect("混响发送：来源、推子后、−12 dB、进 1/2 声道", r["src"] == ids.index("lead") and r["mode"] == 0 and abs(S.lin2db(r["vol"]) + 12) < 1e-4 and r["dst"] == 0, r)
    b = st["tracks"][ids.index("bass")]
    expect("侧链发送：推子前、进 3/4 声道、接收轨 4 声道", b["recv"][0]["src"] == ids.index("kick") and b["recv"][0]["mode"] == 3 and b["recv"][0]["dst"] == 2 and b["nchan"] == 4, b)
    expect("包络点数", st["tracks"][ids.index("lead")]["env"] == {"VOLENV": 2} and st["tracks"][ids.index("verb")]["env"] == {"AUXVOLENV": 3}, [t["env"] for t in st["tracks"]])
    expect("轨名里的引号换掉了，不会截断", st["tracks"][ids.index("voc")]["name"].count('"') == 0 and "引号" in st["tracks"][ids.index("voc")]["name"])
    rows = [s.strip() for s in text.splitlines()]
    expect("段落写成两行一组的区域，点写成标记", sum(s.startswith("MARKER ") for s in rows) == 5)
    expect("速度和采样率", "TEMPO 120 4 4" in rows and f"SAMPLERATE {SR} 1 0" in rows)
    expect("工程自带的渲染设置：32-bit float、不加抖动", S.RENDER_CFG_32F in rows and "RENDER_DITHER 0" in rows)
    k = ids.index("sub")
    seg = text.split("<TRACK")[k + 1]
    expect("反相和裁剪增益", "IPHASE 1" in seg and f"VOLPAN 1 0 {S.db2lin(-2):.9g} -1" in seg)
    expect("同一份计划两次写出来一样", text == S.build_rpp(plan, entries))
    neu = S.build_rpp(plan, entries, neutral=True)
    ln = [s.strip() for s in neu.splitlines()]
    vols = [s for s in ln if s.startswith("VOLPAN") and s.endswith("-1 -1 1")]
    expect("中性版：效果全旁通、推子 0 dB、包络停用、发送静音", all(s == "BYPASS 1 0 0" for s in ln if s.startswith("BYPASS")) and all(s == "VOLPAN 1 0 -1 -1 1" for s in vols) and not any(s.startswith("ACT 1") for s in ln)
           and all(t["mute"] == 1 for q in S.rpp_stats(neu)["tracks"] for t in q["recv"]), len(vols))
    ren = S.with_render(text, TMP / "出", "$track", 0.5, [1, 3])
    sel = [s.strip() for s in ren.splitlines() if s.strip().startswith("SEL ")]
    tr = ren.split("<TRACK")[1:]
    expect("渲染设置换得对，只选中要的轨", 'RENDER_PATTERN "$track"' in ren and "RENDER_STEMS 3" in ren and "RENDER_RANGE 1 0 0 2 500" in ren and [i for i, t in enumerate(tr) if "SEL 1" in t.split("<ITEM")[0]] == [1, 3], sel)
    raises("缺渲染设置就报错，不静默", lambda: S.with_render(text.replace("RENDER_PATTERN", "XX"), TMP, "a", 0), has="RENDER_PATTERN")
    expect("改轨名只改指定的轨", 'NAME "grp1"' in S.rename_tracks(text, {1: "grp1"}) and S.rename_tracks(text, {}) == text)
    bad = text.rstrip()[:-1]
    expect("少一个括号能查出来", not S.rpp_stats(bad)["balanced"])
    expect("取状态块：每条轨的效果器数对得上", [len(b) for b in S.fx_blocks(text)] == [len(e.nodes) for e in entries], [len(b) for b in S.fx_blocks(text)])
    n = S.Node("ReaEQ", "vst", expect=[S.Expect(0, "频率", 0.5, 1000.0, "Hz")])
    g3 = {"nparams": 3, "enabled": True, "p": {0: ("Bypass", "", 0.0), 1: ("Wet", "", 1.0), 2: ("Delta", "", 0.0)}}
    expect("没加载的插件认得出来", "没有加载" in S.compare_node(n, g3)[1][0])
    g = {"nparams": 4, "enabled": True, "p": {0: ("Freq", "1000.0", 0.5), 1: ("Bypass", "normal", 0.0), 2: ("Wet", "100", 1.0), 3: ("Delta", "0", 0.0)}}
    expect("读到的值对上就通过", S.compare_node(n, g)[1] == [])
    g["p"][0] = ("Freq", "1300.0", 0.5)
    expect("原始值对但显示的物理量不对也算不对", len(S.compare_node(n, g)[1]) == 1)


# ============================================================ 默认计划
def make_project(name: str, *, bpm=120, sections=True, roles=("lead_vocals", "drums", "bass", "synth", "fx")) -> Path:
    p = TMP / name
    sec, rng = 12.0, np.random.default_rng(7)
    t = np.arange(int(sec * SR)) / SR
    gate = ((t % 3.0) < 1.8).astype(float)
    env = np.convolve(gate, np.ones(480) / 480, "same") * np.where(t < 6, 1.0, 0.35)
    sig = {"lead_vocals": 0.35 * env * (np.sin(2 * np.pi * 330 * t) + 0.4 * np.sin(2 * np.pi * 2300 * t)), "drums": 0.6 * np.exp(-(t % 0.5) * 25) * np.sin(2 * np.pi * 60 * t) + 0.02 * rng.standard_normal(len(t)),
           "bass": 0.25 * np.sin(2 * np.pi * 55 * t), "synth": 0.12 * np.sin(2 * np.pi * 440 * t) * np.where(t < 6, 0.9, 1.0), "fx": 0.3 * np.sin(2 * np.pi * 35 * t) * (t > 5) * (t < 7), "guitar": np.zeros(len(t))}
    for r in roles:
        wav(f"{r}.wav", sig[r], p / "05_stems", "PCM_16")
    wav("take1.wav", sum(sig[r] for r in roles) * 0.7, p / "04_takes", "PCM_16")
    common.write_json(p / "project.json", {"name": name, "genre_template": "pop-mandopop", "bpm": bpm, "selected_take": "take1.wav",
                                           "sections": [{"name": "Verse 1", "start_s": 0}, {"name": "Chorus", "start_s": 6.0}] if sections else []})
    return p


def t_default() -> None:
    p = make_project("歌一")
    plan, out, meas = S.default_plan(str(p))
    norm, errs, warns = S.check_plan(plan)
    expect("默认计划能通过检查", not errs, errs)
    expect("默认计划没有多余的提醒", not warns, warns)
    expect("默认输出目录在 06_mix/session", out == p.resolve() / "06_mix" / "session", out)
    expect("族按 genre_template 选", plan["family"] == "pop", plan["family"])
    expect("每条分轨都进了工程，对照整曲找到了", len(norm["tracks"]) == 5 and norm["reference"]["file"].endswith("take1.wav"))
    expect("段落变成首尾相接的区域", [(m["start_s"], m["end_s"]) for m in norm["markers"]] == [(0.0, 6.0), (6.0, 12.0)], norm["markers"])
    by = {t["id"]: t for t in plan["tracks"]}
    total = sum(read(t["file"]) for t in plan["tracks"])
    trim = min(0.0, round(-6.0 - S.peak_db(total), 1))
    expect("余量按直接相加的峰值算，每条轨同样降", all(abs(t["gain_db"] - trim) <= 3.0 for t in plan["tracks"]) and trim < 0, (trim, [t["gain_db"] for t in plan["tracks"]]))
    comp = next(s for s in by["bass"]["fx"] if s["fx"] == "compressor")
    expect("压缩阈值按这条轨的电平算出来，补偿写成数", -60 < comp["threshold_db"] < 0 and "makeup_db" in comp and "target_gr_db" not in comp, comp)
    expect("低频是主要内容的轨不硬切", not any(s["fx"] == "hpf" and s["freq_hz"] > 35 for s in by["fx"]["fx"]) and any(n.startswith("fx: ") for n in plan["notes"]), by["fx"]["fx"])
    keys = {s["id"]: s for s in plan["sends"]}
    expect("两条侧链都接了：鼓→贝斯、主唱→音乐", keys["kick_bass"]["dest"] == keys["vox_music"]["dest"] == "sidechain" and keys["kick_bass"]["to"] == "bass_bus", list(keys))
    thr = [e for e in plan["envelopes"] if e["param"] == "send:lead_delay"]
    ends = [e["t"] for e in thr[0]["points"][3::4]] if thr else []
    expect("延迟只在句尾打开（合成人声每 3 秒一句，唱 1.8 秒）", ends and all(abs((t % 3.0) - 1.8) < 0.06 for t in ends), ends)
    expect("句尾之外发送是关的", thr and thr[0]["points"][0]["db"] == -150.0 and thr[0]["points"][-1]["db"] == -150.0)
    ride = [e for e in plan["envelopes"] if e["param"] == "volume_prefx"]
    expect("主唱前后差 9 dB，画了骑行，幅度在范围内", ride and max(q["db"] for q in ride[0]["points"]) <= 2.51 and min(q["db"] for q in ride[0]["points"]) >= -3.01, (meas["lead_rules"], len(ride)))
    lift = [e for e in plan["envelopes"] if e["target" if "target" in e else "param"] == "music_bus"]
    expect("副歌没比主歌响够，音乐总线抬 0.7 dB", lift and lift[0]["points"][-1]["db"] == 0.7, (meas["music_chorus_minus_verse_lu"], lift))
    fams = json.loads(json.dumps(__import__("yaml").safe_load((S.DATA / "default-plan.yaml").read_text(encoding="utf-8"))["families"]))
    bad = []
    for f in fams:
        try:
            S.load_defaults(f)
        except S.SessionError as e:
            bad.append(str(e))
    import post_measure as pm

    expect(f"{len(fams)} 个族的覆盖都写对了，和 post_measure 的族同名", not bad and set(fams) == set(pm.families()), bad or sorted(set(fams) ^ set(pm.families())))
    expect("族的覆盖真的生效", next(s for s in S.load_defaults("rap")["returns"]["delay"]["fx"])["note"] == "1/8" and S.load_defaults("pop")["returns"]["delay"]["fx"][0]["note"] == "1/4")
    raises("没有的族报错", lambda: S.load_defaults("polka"), has="没有这个族")
    raises("覆盖的键写错报错", lambda: S._override({"a": {"b": 1}}, "a.c.d", 2), has="找不到")
    q = make_project("歌二", bpm=None, sections=False, roles=("drums", "synth", "guitar"))
    plan2, _, _ = S.default_plan(str(q))
    e2 = S.check_plan(plan2)[1]
    expect("没有主唱、没有贝斯、没有速度、没有段落也能出计划", not e2 and not plan2["returns"] and not plan2["sends"], (e2, plan2["sends"]))
    expect("静音的分轨不进工程并写明", len(plan2["tracks"]) == 2 and any("静音" in n for n in plan2["notes"]), plan2["notes"])
    plan3, out3, _ = S.default_plan(str(p / "05_stems"))
    expect("只给分轨目录也行，输出放在旁边", not S.check_plan(plan3)[1] and out3 == p.resolve() / "session_mix", out3)
    raises("目录里没有分轨报错", lambda: S.default_plan(str(TMP / "空的")))


# ============================================================ 命令行
def cli(*args) -> tuple[int, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        try:
            rc = S.main([str(a) for a in args])
        except SystemExit as x:
            rc = int(x.code or 0)
    return rc, o.getvalue() + e.getvalue()


def t_cli() -> None:
    rc, o = cli("--list-fx", "--json")
    expect("--list-fx 列出映射和没映射的", rc == 0 and "compressor" in json.loads(o)["mapped"] and "match_eq" in json.loads(o)["not_mapped"])
    f = TMP / "plan.json"
    f.write_text(json.dumps(base_plan(), ensure_ascii=False), encoding="utf-8")
    rc, o = cli("--check-plan", f)
    expect("--check-plan 正例返回 0", rc == 0 and "可以用" in o, o[-200:])
    p = base_plan()
    p["tracks"][0]["fx"].append({"fx": "match_eq"})
    p["tracks"][0]["bus"] = "nope"
    g = TMP / "bad.json"
    g.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    rc, o = cli("--check-plan", g)
    expect("--check-plan 反例返回 2", rc == 2 and "nope" in o, (rc, o[-200:]))
    expect("什么都不给返回 2", cli()[0] == 2)
    expect("项目不存在返回 2", cli(TMP / "没有这个项目")[0] == 2)
    expect("--from-plan 又给 --family 返回 2", cli("--from-plan", f, "--family", "pop")[0] == 2)
    (TMP / "坏.json").write_text("{", encoding="utf-8")
    expect("计划不是 JSON 返回 2", cli("--from-plan", TMP / "坏.json")[0] == 2)
    old = S.reaper_exe
    try:
        S.reaper_exe = lambda: None
        rc, o = cli("--from-plan", f, "--out", TMP / "无reaper")
        rep = common.read_json(TMP / "无reaper" / "session-report.json")
        expect("没有 REAPER 也能写工程，写明没读回，返回 0", rc == 0 and rep["readback"]["ok"] is None and "没有 REAPER" in rep["readback"]["why"] and S.rpp_stats((TMP / "无reaper/session.rpp").read_text(encoding="utf-8"))["balanced"], (rc, o[-300:]))
        rc, o = cli("--from-plan", f, "--out", TMP / "无reaper2", "--render")
        expect("没有 REAPER 又要渲染返回 3", rc == 3 and "找不到 REAPER" in o, (rc, o))
    finally:
        S.reaper_exe = old


# ============================================================ 真的 REAPER
def opts(**k):
    return argparse.Namespace(**{**dict(render=True, groups=False, bypass_fx=False, bits=32, route="chunk", copy=False, no_readback=False, no_compare=True, timeout=120.0, workers=2), **k})


def level(y: np.ndarray, a: float, b: float) -> float:
    return S.rms_db(y[int(a * SR):int(b * SR)])


def t_reaper() -> None:
    if not S.reaper_exe():
        SKIPS.append("没有 REAPER，没跑打开、读回、渲染这一组")
        return
    d = TMP / "真"
    snap = lambda: sorted((str(q.relative_to(TMP)), q.stat().st_size) for q in TMP.rglob("*") if q.is_file() and d not in q.parents)  # noqa: E731
    plan = base_plan()
    f_all = wav("all.wav", np.random.default_rng(1).standard_normal(2 * SR) * 0.08)
    fx = [{"fx": n, **SAMPLE.get(n, {})} for n in S.FX_MAP if n not in ("vst3", "ducker", "phaser", "js")] + [{"fx": "phaser", "mix": 0.4}, {"fx": "js", "path": "loser/Saturation", "values": [12]}]
    plan["tracks"].append({"id": "all", "file": f_all, "bus": "mix", "gain_db": -20, "fx": fx})
    before = snap()
    t0 = time.perf_counter()
    rep, code = S.run_session(plan, d / "全", opts(groups=True, bypass_fx=True, copy=False))
    rb = rep["readback"]
    expect(f"{rep['counts']['fx']} 个效果器写进工程后参数全部读回对上", code == 0 and rb["ok"] and rb["params_ok"] == rb["params"] > 150, (rep["problems"][:5], rb["params_ok"], rb["params"]))
    expect("直接写状态块就够，没有改走 ReaScript", not rb["retried"], rb["retried"])
    expect("读回了 9 条以上的轨，标记、发送、包络都对", rb["tracks"] == 11 and not rb["problems"], rb["tracks"])
    runs = rb["runs"] + (rep["render"].get("runs") or [])
    expect("REAPER 每次都开在看不见的桌面上", len(runs) >= 2 and all(r.get("hidden") for r in runs), runs)
    m, b = rep["render"]["mix"], rep["render"]["bypass"]
    expect("渲染是 32-bit float、源采样率、带 1 秒尾巴", m["subtype"] == "FLOAT" and m["sample_rate"] == SR and abs(m["seconds"] - 3.0) < 0.02, m)
    expect("加了效果和直接相加不一样", m["change_vs_sum_db"] > -40, m["change_vs_sum_db"])
    expect("全旁通和分轨直接相加的残差不超过 −120 dBFS", b["ok"] and b["residual_peak_dbfs"] <= -120, b)
    expect("分轨和计划的目录里没有多出文件（峰值缓存也没有）", snap() == before, set(snap()) ^ set(before))
    expect("顶层总线齐，每条都有响度", set(rep["render"]["groups"]["files"]) == {"voc", "inner", "bass", "space", "verb"}, list(rep["render"]["groups"]["files"]))
    expect("读回对照表写了文件", "| all |" in (d / "全/fx-readback.md").read_text(encoding="utf-8"))
    rep2, code2 = S.run_session(plan, d / "全api", opts(route="api"))
    null = S.peak_db(read(m["file"]) - read(rep2["render"]["mix"]["file"]))
    expect("两条路线写出来的工程渲染相减不超过 −120 dBFS", code2 == 0 and null <= -120, f"{null:.1f} dBFS；{rep2['problems'][:3]}")
    expect("ReaScript 够不着的写明了", any("ReaXcomp" in s for s in rep2["readback"]["api_unreachable"]), rep2["readback"]["api_unreachable"])

    tone = wav("tone.wav", sine(500, 4, 0.5), subtype="FLOAT")
    key = np.concatenate([np.zeros(2 * SR), sine(60, 2, 0.7)])
    P = {"schema": S.PLAN_SCHEMA, "title": "电平", "sample_rate": SR, "tempo": {"bpm": 120}, "tail_s": 0.0}
    q = {**P, "buses": [{"id": "b", "gain_db": -2}], "tracks": [{"id": "a", "file": tone, "bus": "b", "gain_db": -4, "trim_db": -1.5, "polarity": "-", "fx": [{"fx": "gain", "gain_db": 1}]}],
         "envelopes": [{"target": "a", "param": "volume", "points": [{"t": 0, "db": 0, "shape": "hold"}, {"t": 1, "db": -6, "shape": "hold"}, {"t": 2, "db": 0, "shape": "hold"}]}, {"target": "b", "param": "mute", "points": [{"t": 0, "v": 0}, {"t": 3, "v": 1}]}]}
    rep, code = S.run_session(q, d / "电平", opts())
    y, x = read(rep["render"]["mix"]["file"]), read(tone)
    near("增益相加：推子 −4、总线 −2、裁剪 −1.5、效果 +1", level(y, 0.2, 0.8) - level(x, 0.2, 0.8), -6.5, 0.02, " dB")
    near("音量包络和推子相乘", level(y, 1.2, 1.8) - level(x, 1.2, 1.8), -12.5, 0.02, " dB")
    expect("极性反过来了", float(np.sum(y[: SR // 2] * x[: SR // 2])) < 0)
    expect("静音包络真的静音", level(y, 3.2, 3.8) <= -120, level(y, 3.2, 3.8))
    q = {**P, "tracks": [{"id": "a", "file": tone, "gain_db": -150}], "returns": [{"id": "r", "fx": [{"fx": "gain", "gain_db": 0.5}]}], "sends": [{"id": "s", "from": "a", "to": "r", "db": -12, "mode": "pre-fader"}],
         "envelopes": [{"param": "send:s", "points": [{"t": 0, "db": 0, "shape": "hold"}, {"t": 2, "db": -6, "shape": "hold"}]}]}
    rep, code = S.run_session(q, d / "发送", opts())
    y = read(rep["render"]["mix"]["file"])
    near("推子前发送：原轨推子关掉也有，发送量 −12 dB", level(y, 0.5, 1.5) - level(x, 0.5, 1.5), -11.5, 0.02, " dB")
    near("发送包络和发送推子相乘", level(y, 2.5, 3.5) - level(x, 2.5, 3.5), -17.5, 0.02, " dB")
    kf = wav("key.wav", key, subtype="FLOAT")
    q = {**P, "buses": [{"id": "b", "fx": [{"fx": "ducker", "threshold_db": -40, "range_db": 6, "attack_ms": 5, "release_ms": 100}]}], "tracks": [{"id": "a", "file": tone, "bus": "b"}, {"id": "k", "file": kf, "gain_db": -150}],
         "sends": [{"id": "sc", "from": "k", "to": "b", "mode": "pre-fader", "dest": "sidechain"}]}
    rep, code = S.run_session(q, d / "侧链", opts())
    y = read(rep["render"]["mix"]["file"])
    near("侧链没来时不动", level(y, 0.5, 1.5) - level(x, 0.5, 1.5), 0.0, 0.05, " dB")
    near("侧链来了压约 6 dB（上限）", level(y, 2.5, 3.5) - level(x, 2.5, 3.5), -6.0, 0.7, " dB")
    expect("键控信号没有漏进输出", code == 0 and abs(np.abs(np.fft.rfft(y[int(2.5 * SR):int(3.5 * SR), 0]))[60]) / (SR / 2) < 1e-4, code)
    q = {**P, "tracks": [{"id": "a", "file": tone, "fx": [{"fx": "js", "path": "loser/Saturation", "values": [10]}]}]}
    norm, _, _ = S.check_plan(q)
    ent = S.layout(norm)
    S.map_plan(norm, ent)
    ent[1].nodes[0].path = "loser/没有这个"
    text, info = S.realize(norm, ent, S.build_rpp(norm, ent), None, d / "缺.rpp", timeout=120)
    expect("工程里的 JSFX 找不到时读回能发现", not info["ok"] and any("没有加载" in s for s in info["problems"]), info["problems"])
    (d / "二十四").mkdir(parents=True, exist_ok=True)
    rep, code = S.run_session({**P, "tracks": [{"id": "a", "file": tone, "gain_db": -3}]}, d / "二十四", opts(bits=24, copy=True))
    mm = rep["render"]["mix"]
    expect("24-bit 由本脚本转，和 32-bit float 差在 −130 dBFS 以下", mm.get("bits24") and mm["bits24_residual_dbfs"] <= -130, mm.get("bits24_residual_dbfs"))
    expect("--copy 把分轨放进 media/，工程写相对路径", (d / "二十四/media/tone.wav").is_file() and 'FILE "media/tone.wav"' in (d / "二十四/session.rpp").read_text(encoding="utf-8"))
    import os

    import soundfile as sf

    mono = np.random.default_rng(2).normal(0, 0.05, 2 * 44100)
    for nm, z in (("m44.wav", mono), ("s44.wav", np.stack([mono, 0.5 * mono], 1))):
        sf.write(str(d / nm), z, 44100, subtype="PCM_24")
    chain = [{"fx": "hpf", "freq_hz": 90}, {"fx": "peak", "freq_hz": 3000, "gain_db": 3}, {"fx": "comp", "threshold_db": -30, "ratio": 3}]
    q = {**P, "sample_rate": 44100, "tracks": [{"id": "m", "file": str(d / "m44.wav"), "fx": chain}, {"id": "s", "file": str(d / "s44.wav"), "fx": chain}],
         "returns": [{"id": "v", "fx": [{"fx": "reverb", "mix": 1}]}], "sends": [{"id": "e", "from": "m", "to": "v", "db": -12}]}
    cwd = os.getcwd()
    try:
        os.chdir(d)
        rep, code = S.run_session(q, Path("相对"), opts(bypass_fx=True))
    finally:
        os.chdir(cwd)
    mm, bb = rep["render"]["mix"], rep["render"]["bypass"]
    expect("44.1 kHz、有单声道分轨、输出写相对路径：读回对、采样率不变、旁通残差不超过 −120 dBFS", code == 0 and rep["readback"]["ok"] and mm["sample_rate"] == 44100 and bb["residual_peak_dbfs"] <= -120, (code, rep["problems"], mm["sample_rate"], bb))
    left = lambda: {q.name for q in Path(tempfile.gettempdir()).glob("suno-session-reaper-*")}  # noqa: E731
    had = left()
    raises("超时会结束自己启动的 REAPER 并说明", lambda: S.run_session({**P, "tracks": [{"id": "a", "file": tone}]}, d / "超时", opts(timeout=0.05)), S.ReaperError, "已经结束自己启动的进程")
    expect("私有配置目录用完就删", left() <= had, left() - had)
    print(f"-- REAPER 这一组 {time.perf_counter() - t0:.0f} 秒")
    vst3 = __import__("studio_tools").tool("vst3_dir")
    if not vst3 or not list(Path(str(vst3)).rglob("DragonflyPlateReverb.vst3")):
        SKIPS.append("没有 Dragonfly VST3，没试可选的 VST3 路线")
        return
    rep, code = S.run_session({**P, "tail_s": 1.0, "tracks": [{"id": "a", "file": tone, "fx": [{"fx": "vst3", "name": "VST3: Dragonfly Plate Reverb", "params": {"Wet Level": 30}}]}]}, d / "vst3", opts())
    y = read(rep["render"]["mix"]["file"])
    expect("可选的 VST3 能加进来，渲染有混响尾巴", code == 0 and level(y, 4.05, 4.3) > -70, (code, level(y, 4.05, 4.3), rep["problems"]))
    rep, code = S.run_session({**P, "tracks": [{"id": "a", "file": tone, "fx": [{"fx": "vst3", "name": "VST3: Dragonfly Plate Reverb", "params": {"Decay": 99}}]}]}, d / "vst3b", opts(render=False))
    expect("VST3 的参数超出插件范围会报出来，返回 1", code == 1 and any("只能到" in s for s in rep["problems"]), (code, rep["problems"]))


def t_module() -> None:
    std = set(sys.stdlib_module_names)
    local = {p.stem for p in Path(_HERE).glob("*.py")}
    bad = []
    for f in ("session_fx.py",):
        for n in ast.walk(ast.parse(Path(_HERE, f).read_text(encoding="utf-8"))):
            for m in ([a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []):
                top = m.split(".")[0]
                if top not in std | local | {"numpy", "scipy", "soundfile", "yaml", "pyloudnorm", "soxr", "__future__"}:
                    bad.append(top)
    expect("只用主环境里有的库", not bad, bad)
    cal = S.calibration()
    expect("标定数据齐，表是递增的", all(np.all(np.diff(cal["reaverbate"][k]) > 0) for k in ("room", "rt60_1k", "pink_room", "hp_hz", "lp_hz")) and {"reacomp", "realimit", "readelay"} <= set(cal))


def t_quiet() -> None:
    """拿一个消息框当替身：窗口要开在看不见的桌面上，用户的桌面上一次都不能出现。"""
    if sys.platform != "win32":
        SKIPS.append("不是 Windows，没跑看不见的桌面这一组")
        return
    import os
    import threading

    import quiet_desktop as q

    name, seen, looks, stop = f"suno-quiet-selftest-{os.getpid()}", [], [], threading.Event()

    def watch() -> None:
        while not stop.is_set():
            t = q.titles()
            looks.append(len(t))
            seen.extend(x for x in t if name in x)
            stop.wait(0.02)

    w = threading.Thread(target=watch)
    w.start()
    p = q.run([sys.executable, "-I", "-c", f"import ctypes; ctypes.windll.user32.MessageBoxW(0, 'x', '{name}', 0)"], 5.0)
    stop.set()
    w.join()
    expect("窗口开在看不见的桌面上，超时能说出标题", p["hidden"] and p["timed_out"] and name in p["windows"], p)
    expect("用户的桌面上一次都没出现", not seen and len(looks) > 20 and max(looks) > 0, (len(seen), len(looks), max(looks, default=0)))
    left = __import__("subprocess").run(["tasklist", "/FI", f"PID eq {p['pid']}", "/NH"], capture_output=True).stdout
    expect("超时后自己启动的进程真的结束了", str(p["pid"]).encode() not in left, left[:200])
    p = q.run([sys.executable, "-I", "-c", "import os, sys; sys.exit(7 if os.path.basename(os.getcwd()) == '有 空格' else 1)"], 60, cwd=_mkdir(TMP / "有 空格"))
    expect("返回码和工作目录原样带过去", p["returncode"] == 7 and not p["timed_out"] and p["hidden"], p)


def _mkdir(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    return d


GROUPS = {"quiet": t_quiet, "module": t_module, "convert": t_convert, "chunk": t_chunk, "map": t_map, "plan": t_plan, "rpp": t_rpp, "default": t_default, "cli": t_cli, "reaper": t_reaper}


def main(argv=None) -> int:
    global TMP
    common.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="只跑名字带这个关键字的分组")
    ap.add_argument("--numbers", action="store_true", help="通过的条目也打印量到的数")
    ap.add_argument("--no-reaper", action="store_true", help="不跑要 REAPER 的分组")
    args = ap.parse_args(argv)
    RESULTS.clear()
    SKIPS.clear()
    warnings.filterwarnings("ignore")
    with tempfile.TemporaryDirectory(prefix="suno-selftest-session-", ignore_cleanup_errors=True) as tmp:
        TMP = Path(tmp)
        for name, fn in GROUPS.items():
            if args.only and args.only not in name:
                continue
            if name == "reaper" and args.no_reaper:
                SKIPS.append("用了 --no-reaper，没跑打开、读回、渲染这一组")
                continue
            t0 = time.perf_counter()
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                import traceback

                expect(f"{name}: 分组没有跑完", False, f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
            if args.numbers:
                print(f"-- {name} {time.perf_counter() - t0:.1f} 秒")
    for n, ok, d in RESULTS:
        print(f"[{'PASS' if ok else 'FAIL'}] {n}" + (f"  {d[:1500]}" if d and (not ok or args.numbers) else ""))
    for s in SKIPS:
        print(f"[SKIP] {s}")
    good = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nREAPER 混音工程自测: {good}/{len(RESULTS)} 通过")
    return 0 if RESULTS and good == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
