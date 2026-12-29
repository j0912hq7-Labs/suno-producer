#!/usr/bin/env python3
"""带完整效果链的 REAPER 混音工程：分轨 → 总线文件夹 → 发送返回 → 混音总线，效果器用 REAPER 自带的，写完读回来核对。

用法:
  sp.py session-mix <项目名|分轨目录> [--family 族] [--out 目录]      按默认计划写工程（装了 REAPER 就自动读回核对）
  sp.py session-mix <项目名|分轨目录> --render [--groups]             再无界面渲染混音；--groups 另出每条总线一个 WAV
  sp.py session-mix <项目名|分轨目录> --bypass-fx                     核对接线：全旁通渲染，和分轨直接相加比残差
  sp.py session-mix --from-plan session-plan.json [--render]          按现成的计划写（混音引擎或手改过的）
  sp.py session-mix --check-plan session-plan.json                    只检查计划，不写工程
  sp.py session-mix --list-fx                                         计划里能写哪些效果、各落到哪个插件

输出（默认在 <项目>/06_mix/session/，给分轨目录时在它旁边的 session_mix/）:
  session.rpp           双击就能在 REAPER 里打开；分轨只引用，不复制、不改（--copy 时复制一份到 media/）
  session-plan.json     这次用的计划，改完用 --from-plan 重写工程
  session-report.json   输入哈希、映射和跳过的效果、参数读回对照、渲染测量
  fx-readback.md        每个参数想要的值和 REAPER 里读到的值
  render/               mix_32f.wav（--bits 24 时另有 mix_24.wav）、groups/、bypass_32f.wav

退出码: 0 完成；1 读回对不上或渲染核对不过；2 参数、计划或输入有误；3 没有 REAPER、超时或被弹窗卡住

效果器怎么写进工程（2026-12-22 在 REAPER 7.84 上实测后定的）:
  默认直接写状态块，没有 REAPER 也能生成工程；写完用 ReaScript 读回来核对。状态块对不上的效果器自动改走 ReaScript
  设参数再另存。两条路都读回；还对不上的列进报告，退出码 1。
  -ignoreerrors 会让缺插件、缺 JSFX 静默变直通，渲染返回码 0 不说明效果生效，所以一定要读回。
出处: RPP 写法见 ReaTeam 的 State Chunk Definitions 和本机实测；双二阶公式是 R. Bristow-Johnson 的 Audio EQ Cookbook；
  起点和阈值见 data/reaper/default-plan.yaml，全部是待确认假设。字段和映射说明见 references/post/session.md。
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

import common
import pack_project as pp
from form_audit import section_kind

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "reaper"
PLAN_SCHEMA = "suno-session-plan/1"
REPORT_SCHEMA = "suno-session-report/1"
NEG_INF_DB = -150.0
RENDER_CFG_32F = "ZXZhdyAAAQ=="  # 32-bit float WAV；24-bit 不让 REAPER 出（7.83–7.85 的抖动有缺陷），由本脚本转


class SessionError(Exception):
    """输入、计划或参数有误，退出码 2。"""


class ReaperError(Exception):
    """没有 REAPER、超时、被弹窗卡住，退出码 3。"""


# ============================================================ 单位换算
def db2lin(db: float) -> float:
    return 0.0 if db <= NEG_INF_DB else 10.0 ** (float(db) / 20.0)


def lin2db(v: float) -> float:
    return NEG_INF_DB if v <= 0 else max(NEG_INF_DB, 20.0 * math.log10(v))


def eq_freq_raw(hz: float) -> float:
    """ReaEQ、ReaXcomp 的频率旋钮：20–24000 Hz 的对数刻度。"""
    return math.log(1.0 + 400.0 * (min(max(hz, 20.0), 24000.0) - 20.0) / 23980.0) / math.log(401.0)


def eq_freq_hz(raw: float) -> float:
    return 20.0 + 23980.0 * (401.0 ** raw - 1.0) / 400.0


def q_to_bw(q: float, freq: float, sr: int) -> float:
    """峰、陷波、高低通：RBJ 的 Q → ReaEQ 的带宽（倍频程），含双线性变换的频率修正。实测和 fx_core 的曲线差 0.000 dB。"""
    w = 2.0 * math.pi * freq / sr
    return 2.0 / math.log(2.0) * math.asinh(1.0 / (2.0 * q)) * math.sin(w) / w


def bw_to_q(bw: float, freq: float, sr: int) -> float:
    w = 2.0 * math.pi * freq / sr
    return 1.0 / (2.0 * math.sinh(math.log(2.0) / 2.0 * bw * w / math.sin(w)))


def shelf_q_to_bw(q: float, gain_db: float) -> float:
    """搁架：ReaEQ 的带宽 = 1/√S，S 是 RBJ 的斜率参数；ReaEQ 把 S 限制在 1.2 以内。"""
    a = 10.0 ** (gain_db / 40.0)
    s = 1.0 / ((1.0 / (q * q) - 2.0) / (a + 1.0 / a) + 1.0)
    return 1.0 / math.sqrt(1.2 if s <= 0 else min(max(s, 1.0 / 16.0), 1.2))


def shelf_bw_to_q(bw: float, gain_db: float) -> float:
    a = 10.0 ** (gain_db / 40.0)
    s = min(1.0 / (bw * bw), 1.2)
    return 1.0 / math.sqrt((a + 1.0 / a) * (1.0 / s - 1.0) + 2.0)


BUTTER_Q = {12: (0.70710678,), 24: (0.54119610, 1.30656296), 48: (0.50979558, 0.60134489, 0.89997622, 2.56291545)}
_CAL: dict = {}


def calibration() -> dict:
    if not _CAL:
        import yaml

        _CAL.update(yaml.safe_load((DATA / "calibration.yaml").read_text(encoding="utf-8")))
    return _CAL


def verb_room(decay_s: float) -> tuple[float, float]:
    """想要的 RT60（1 kHz）→ ReaVerbate 的 room 原始值，和它实际给的 RT60。"""
    c = calibration()["reaverbate"]
    r = float(np.interp(math.log(max(decay_s, 1e-3)), np.log(c["rt60_1k"]), c["room"]))
    return r, float(np.exp(np.interp(r, c["room"], np.log(c["rt60_1k"]))))


def verb_level_db(room: float, hp_hz: float, lp_hz: float) -> float:
    """ReaVerbate 湿声相对输入的电平（粉噪声），补回它就和 fx 的 reverb 一个口径。"""
    c = calibration()["reaverbate"]
    return float(np.interp(room, c["pink_room"], c["pink_db"]) + np.interp(hp_hz, c["hp_hz"], c["hp_db"]) + np.interp(lp_hz, c["lp_hz"], c["lp_db"]))


NOTE_BEATS = {"1/1": 4.0, "1/2": 2.0, "1/4": 1.0, "1/8": 0.5, "1/16": 0.25, "1/32": 0.125, "1/64": 0.0625}


def note_ms(note: str, bpm: float) -> float:
    n = str(note)
    mul = 1.5 if n.endswith("d") else 2.0 / 3.0 if n.endswith("t") else 1.0
    base = n[:-1] if n[-1:] in ("d", "t") else n
    if base not in NOTE_BEATS:
        raise SessionError(f"不认识的音符长度: {note}")
    return NOTE_BEATS[base] * mul * 60000.0 / float(bpm)


# ============================================================ 效果器的状态块
@dataclass
class Expect:
    """读回来要对的一个参数。idx 是 ReaScript 的参数序号，raw 是 TrackFX_GetParam 的值，phys 是显示文字里的物理量。"""

    idx: int
    label: str
    raw: float | None
    phys: float | None = None
    unit: str = ""
    tol: float = 0.06
    rtol: float = 2e-3  # 原始值允许的相对误差


@dataclass
class Node:
    """工程里的一个效果器。"""

    plug: str
    kind: str  # vst / js / vst3
    fx: str = ""
    path: str = ""
    values: list = field(default_factory=list)
    state: bytes = b""
    expect: list = field(default_factory=list)
    api_expect: list | None = None  # 走 ReaScript 时的参数表（序号可能不同）；None = 和 expect 一样
    api_cfg: list = field(default_factory=list)
    api_ok: bool = True
    api_why: str = ""
    wet: float = 1.0
    bypass: bool = False
    route: str = "chunk"
    params3: list = field(default_factory=list)
    raw: list | None = None  # REAPER 自己存出来的状态块（走 ReaScript 设完参数后取回来的）


VST = {  # 插件名: (dll, 数字 id, 输入声道数, 是不是参数表式状态)
    "ReaEQ": ("reaeq.dll", 1919247729, 2, False), "ReaXcomp": ("reaxcomp.dll", 1919252579, 2, False),
    "ReaLimit": ("realimit.dll", 1919708532, 2, False), "ReaDelay": ("readelay.dll", 1919247468, 2, False),
    "ReaComp": ("reacomp.dll", 1919247213, 4, True), "ReaGate": ("reagate.dll", 1919248244, 4, True),
    "ReaVerbate": ("reaverbate.dll", 1920361016, 2, True),
}
EQ_KIND = {"low_shelf": 0, "high_shelf": 1, "lp": 3, "hp": 4, "notch": 6, "peak": 8}
EQ_LABEL = {0: "低搁架", 1: "高搁架", 3: "低通", 4: "高通", 6: "陷波", 8: "峰"}
SIGN_IN_AUX = 2.0 / 1084.0  # ReaComp、ReaGate 的检波输入选 3/4 声道
OFF_LIN = 3.16227766e-8  # 插件里表示 -inf 的干声电平


def vst_hex(uid: int, dll: str) -> str:
    b = b"VST" + struct.pack(">I", uid) + dll.rsplit(".", 1)[0].encode()[:9]
    return (b + b"\0" * 16)[:16].hex().upper()


def vst_lines(plug: str, state: bytes) -> list[str]:
    """<VST …> 块。状态留空就是插件的默认值（走 ReaScript 时用）。"""
    dll, uid, nin, table = VST[plug]
    head = struct.pack("<II", uid, 0xFEED5EEF if table else 0xFEED5EEE) + struct.pack("<i", nin)
    head += b"".join(struct.pack("<q", 1 << i) for i in range(nin)) + struct.pack("<i", 2) + struct.pack("<qq", 1, 2)
    head += struct.pack("<iii", len(state), 0 if table else 1, 0x100000)
    return ([f'<VST "VST: {plug} (Cockos)" {dll} 0 "" {uid}<{vst_hex(uid, dll)}> ""', base64.b64encode(head).decode()]
            + [base64.b64encode(state[i:i + 210]).decode() for i in range(0, len(state), 210)] + ["AAAQAAAA", ">"])


def js_lines(path: str, values) -> list[str]:
    row = ["-" if v is None else "%.10g" % float(v) for v in values] + ["-"] * (64 - len(values))
    return ["<JS " + (f'"{path}"' if " " in path else path) + ' ""', " ".join(row), ">"]


def param_table(vals) -> bytes:
    return bytes.fromhex("EFBEADDE0DF0ADDE") + struct.pack(f"<{len(vals)}f", *vals)


def eq_node(bands: list[dict], sr: int, total_db: float = 0.0, fx: str = "eq") -> Node:
    """bands: [{kind, freq, gain_db, bw}]，kind 见 EQ_KIND，bw 是倍频程。0 段时只有总增益。"""
    st = struct.pack("<ii", 33, len(bands))
    ex = []
    for i, b in enumerate(bands):
        t = EQ_KIND[b["kind"]]
        f, g, bw = float(b["freq"]), float(b.get("gain_db", 0.0)), float(b["bw"])
        st += struct.pack("<iiddd", t, 1, f, db2lin(g), bw) + b"\x01"
        nm = f"段 {i + 1} {EQ_LABEL[t]}"
        ex += [Expect(3 * i, nm + "频率", eq_freq_raw(f), f, "Hz", max(0.06, f * 1e-3)), Expect(3 * i + 1, nm + "增益", db2lin(g) / 4.0, g, "dB"),
               Expect(3 * i + 2, nm + "带宽", bw / 4.0, bw, "oct", 0.006)]
    st += struct.pack("<iid", 1, 1, db2lin(total_db)) + b"\0" * 12 + bytes([2, 0, 1, 0])
    total = lambda k: Expect(k, "总增益", db2lin(total_db), total_db, "dB")  # noqa: E731
    n = Node("ReaEQ", "vst", fx, state=st, expect=ex + [total(3 * len(bands))], api_expect=ex + [total(15)])
    if len(bands) > 5:
        n.api_ok, n.api_why = False, f"ReaEQ 默认只有 5 段，用 ReaScript 加不了段（这里要 {len(bands)} 段）"
    for i in range(5):
        if i < len(bands):
            n.api_cfg += [[f"BANDTYPE{i}", str(EQ_KIND[bands[i]["kind"]])], [f"BANDENABLED{i}", "1"]]
        else:
            n.api_cfg += [[f"BANDENABLED{i}", "0"]]
    return n


def comp_node(*, thr_db, ratio, attack_ms, release_ms, knee_db=0.0, rms_ms=0.0, precomp_ms=0.0, hp_hz=0.0, lp_hz=20000.0, key="self", out_db=0.0,
              fx="compressor") -> Node:
    ratio, attack_ms, release_ms, lp_hz = min(max(ratio, 1.0), 100.0), min(attack_ms, 500.0), min(release_ms, 5000.0), min(lp_hz, 20000.0)
    v = [db2lin(thr_db), (ratio - 1.0) / 99.0, attack_ms / 500.0, release_ms / 5000.0, precomp_ms / 250.0, 0.0, lp_hz / 20000.0, hp_hz / 20000.0,
         SIGN_IN_AUX if key == "sidechain" else 0.0, 0.0, OFF_LIN, db2lin(out_db), 0.0, rms_ms / 100.0, knee_db / 24.0, 0.0, 0.0, 0.25, 0.0, 0.0, 0.0]
    ex = [Expect(0, "阈值", v[0], thr_db, "dB"), Expect(1, "压缩比", v[1], ratio, ":1", 0.06), Expect(2, "起音", v[2], attack_ms, "ms", 0.06),
          Expect(3, "释放", v[3], release_ms, "ms", 1.0), Expect(4, "前视", v[4], precomp_ms, "ms", 0.06), Expect(6, "检波低通", v[6], lp_hz, "Hz", 1.0),
          Expect(7, "检波高通", v[7], hp_hz, "Hz", 1.0), Expect(8, "检波输入（3/4 声道 = 侧链）", v[8]), Expect(11, "输出", v[11], out_db, "dB"),
          Expect(13, "RMS 窗", v[13], rms_ms, "ms", 0.06), Expect(14, "拐点", v[14], knee_db, "dB"), Expect(15, "自动补偿（要关）", 0.0)]
    return Node("ReaComp", "vst", fx, state=param_table(v), expect=ex)


def gate_node(*, thr_db, attack_ms, hold_ms, release_ms, preopen_ms=0.0, hp_hz=0.0, key="self", fx="gate_expander") -> Node:
    v = [db2lin(thr_db), attack_ms / 500.0, release_ms / 5000.0, preopen_ms / 250.0, hold_ms / 1000.0, 1.0, hp_hz / 20000.0,
         SIGN_IN_AUX if key == "sidechain" else 0.0, 0.0, OFF_LIN, 1.0, OFF_LIN, 1.0, 0.0, 0.0, 0.0, 0.543307, 0.0, 0.0, 0.0, 0.0]
    ex = [Expect(0, "阈值", v[0], thr_db, "dB"), Expect(1, "起音", v[1], attack_ms, "ms", 0.06), Expect(2, "释放", v[2], release_ms, "ms", 1.0),
          Expect(3, "预开", v[3], preopen_ms, "ms", 0.06), Expect(4, "保持", v[4], hold_ms, "ms", 0.6), Expect(6, "检波高通", v[6], hp_hz, "Hz", 1.0),
          Expect(7, "检波输入（3/4 声道 = 侧链）", v[7])]
    return Node("ReaGate", "vst", fx, state=param_table(v), expect=ex)


def verb_node(*, wet_db, room, damp, width, delay_ms, lp_hz, hp_hz, fx="reverb") -> Node:
    lp_hz = min(lp_hz, 20000.0)
    v = [db2lin(wet_db), 0.0, room, damp, min(max(width, 0.0), 1.0) / 2.0 + 0.5, min(delay_ms, 500.0) / 500.0, lp_hz / 20000.0, hp_hz / 20000.0]
    ex = [Expect(0, "湿声", v[0], wet_db, "dB"), Expect(1, "干声（要关）", 0.0), Expect(2, "房间大小", v[2]), Expect(3, "阻尼", v[3]), Expect(4, "宽度", v[4]),
          Expect(5, "预延时", v[5], delay_ms, "ms", 1.0), Expect(6, "低通", v[6], lp_hz, "Hz", 1.0), Expect(7, "高通", v[7], hp_hz, "Hz", 1.0)]
    return Node("ReaVerbate", "vst", fx, state=param_table(v), expect=ex)


def limit_node(*, thr_db, ceil_db, release_db_s, true_peak=True, fx="limiter_tp") -> Node:
    st = struct.pack("<iiddiidd", 3, int(true_peak), thr_db, ceil_db, 2, 512, 0.0, 10.0 ** (-release_db_s / 20.0))
    ex = [Expect(0, "阈值", (thr_db + 60.0) / 72.0, thr_db, "dB"), Expect(1, "天花板", (ceil_db + 24.0) / 24.0, ceil_db, "dB"),
          Expect(2, "释放", 2.0 * 10.0 ** (-release_db_s / 20.0), release_db_s, "dB/s", 0.11, 0.01)]  # 插件里有取整
    return Node("ReaLimit", "vst", fx, state=st, expect=ex)


def xcomp_node(bands: list[dict], fx="multiband_comp") -> Node:
    """bands: [{top_hz, gain_db, thr_db, ratio, knee_db, attack_ms, release_ms, rms_ms}]，时间都取整毫秒（插件只存整数）。"""
    st, ex = struct.pack("<ii", 56, len(bands)), []
    for i, b in enumerate(bands):
        at, rel, rm = int(round(b["attack_ms"])), int(round(b["release_ms"])), int(round(b["rms_ms"]))
        g = float(b.get("gain_db", 0.0))
        st += struct.pack("<dddddiiii", b["top_hz"], db2lin(g), db2lin(b["thr_db"]), b["ratio"], b["knee_db"], at, rel, rm, 16)
        nm, k = f"段 {i + 1} ", 12 * i
        ex += [Expect(k, nm + "上限频率", eq_freq_raw(b["top_hz"]), b["top_hz"], "Hz", max(0.06, b["top_hz"] * 1e-3)),
               Expect(k + 1, nm + "增益", db2lin(g) / 4.0, g, "dB"), Expect(k + 2, nm + "阈值", db2lin(b["thr_db"]) / 4.0, b["thr_db"], "dB"),
               Expect(k + 3, nm + "压缩比", math.sqrt((b["ratio"] - 1.0) / 99.0), b["ratio"], ":1", 0.006),
               Expect(k + 4, nm + "拐点", b["knee_db"] / 24.0, b["knee_db"], "dB"), Expect(k + 5, nm + "起音", at / 250.0, at, "ms", 0.6),
               Expect(k + 6, nm + "释放", None, rel, "ms", 1.0), Expect(k + 7, nm + "RMS 窗", rm / 250.0, rm, "ms", 0.6), Expect(k + 8, nm + "自动补偿（要关）", 0.0)]
    st += struct.pack("<iiddiii", 1, 1, 1.0, 0.0, 0, 0, 2)
    n = Node("ReaXcomp", "vst", fx, state=st, expect=ex)
    n.api_ok, n.api_why = False, "ReaXcomp 的段数用 ReaScript 改不了，只能直接写状态块"
    return n


def delay_node(taps: list[dict], wet_db=0.0, fx="delay") -> Node:
    """taps: [{ms, feedback, lp_hz, hp_hz, vol_db, pan}]，pan -1..1。干声关掉，干湿比用效果器外面的 Wet 旋钮。"""
    st = struct.pack("<6i", 0, 0, len(taps), 44, 2, 0) + struct.pack("<2f", db2lin(wet_db), 0.0)
    ex = [Expect(0, "湿声", db2lin(wet_db), wet_db, "dB"), Expect(1, "干声（要关）", 0.0)]
    for i, t in enumerate(taps):
        ms, fb = float(t["ms"]), float(t.get("feedback", 0.0))
        lp, hp = min(float(t.get("lp_hz") or 20000.0), 20000.0), float(t.get("hp_hz") or 0.0)
        vol, pan = float(t.get("vol_db", 0.0)), float(t.get("pan", 0.0))
        vals = [1.0, ms / 10000.0, 0.0, fb, lp / 20000.0, hp / 20000.0, 1.0, 1.0, db2lin(vol), pan / 2.0 + 0.5]
        st += struct.pack("<i10f", 0, *vals)
        nm, k = f"抽头 {i + 1} ", 2 + 10 * i
        ex += [Expect(k + 1, nm + "时间", vals[1], ms, "ms", 0.06), Expect(k + 2, nm + "音符长度（要为 0）", 0.0, 0.0, "", 0.006),
               Expect(k + 3, nm + "反馈", fb, lin2db(fb) if fb > 0 else None, "dB"), Expect(k + 4, nm + "低通", vals[4], lp, "Hz", 1.0),
               Expect(k + 5, nm + "高通", vals[5], hp, "Hz", 1.0), Expect(k + 8, nm + "音量", vals[8], vol, "dB"), Expect(k + 9, nm + "声像", vals[9], pan, "", 0.006)]
    n = Node("ReaDelay", "vst", fx, state=st, expect=ex)
    if len(taps) != 1:
        n.api_ok, n.api_why = False, "ReaDelay 默认 1 个抽头，用 ReaScript 加不了抽头"
    return n


JSFX_LABELS = {
    "loser/Saturation": ["量 %"], "loser/Exciter": ["频率 Hz", "推入 dB", "谐波 %", "混入 dB"], "loser/TransientController": ["起音 %", "尾音 %", "输出 dB"],
    "loser/stereoEnhancer": ["低段宽度 %", "分频 Hz", "高段宽度 %"], "delay/time_adjustment": ["延时 ms", "湿声 dB", "干声 dB", "延时 样本"],
    "IX/StereoPhaseInvert": ["翻哪边"], "sstillwell/delay_pong": ["延时 ms", "反馈 dB", "混入 dB", "湿声 dB", "干声 dB", "来回宽度 %", "跟速度"],
    "sstillwell/chorus_stereo": ["长度 ms", "声部", "速度 Hz", "深度", "湿声 dB", "干声 dB", "左右速度差 Hz", "跟速度"],
    "guitar/flanger": ["长度 ms", "反馈 dB", "湿声 dB", "干声 dB", "速度 Hz"], "guitar/phaser": ["速度 Hz", "下限 Hz", "上限 Hz", "反馈 dB", "湿声 dB"],
    "guitar/tremolo": ["速度 Hz", "量 dB", "左右错开"],
}


def js_node(path: str, values: list, fx: str = "js") -> Node:
    lab = JSFX_LABELS.get(path, [])
    ex = [Expect(i, lab[i] if i < len(lab) else f"滑块 {i + 1}", float(v)) for i, v in enumerate(values) if v is not None]
    return Node("JS " + path, "js", fx, path=path, values=[None if v is None else float(v) for v in values], expect=ex)


def js_db(db: float) -> float:
    """这批 JSFX 的 dB 是 2^(dB/6)，不是 10^(dB/20)；换成滑块上要写的数。"""
    return max(-120.0, 6.0 * math.log2(max(db2lin(db), 1e-9)))


# ============================================================ 通用名 → 插件
ALIASES = {"comp": "compressor", "gate": "gate_expander", "limiter": "limiter_tp", "multiband": "multiband_comp", "deess": "deesser", "width": "ms_width",
           "sat": "saturate", "opto": "opto_leveler", "duck": "ducker", "verb": "reverb", "echo": "delay", "transient": "transient_shaper"}
STEP_KEYS = {"fx", "params", "wet", "bypass", "note_text", "atom", "id"}
FX_MAP = {  # 名字: (落到哪, 换算说明)
    "eq": ("ReaEQ", "每段按 RBJ 公式换算，和 fx 的 eq 曲线一致；tilt 段用搁架拟合"), "linear_phase_eq": ("ReaEQ", "频响一致，相位变成最小相位"),
    "hpf": ("ReaEQ", "12/24/48 dB 每倍频程是 1/2/4 段；零相位变成最小相位"), "lpf": ("ReaEQ", "同 hpf"), "peak": ("ReaEQ", ""), "low_shelf": ("ReaEQ", ""),
    "high_shelf": ("ReaEQ", ""), "notch": ("ReaEQ", "带谐波时一个谐波一段"), "tilt": ("ReaEQ", "高搁架加总增益拟合，偏差写在说明里"),
    "gain": ("ReaEQ", "0 段，只用总增益"),
    "compressor": ("ReaComp", "rms 检波阈值补 +1.2 dB；peak 检波换成 5 ms RMS、阈值低 4.5 dB（真实分轨上平均差 0.2 dB 以内，单条最多 1.7）；range_db、hold_ms、auto_makeup 没有对应"),
    "opto_leveler": ("ReaComp", "两段释放换成一个折中的释放时间；range_db、memory_ms 没有对应"),
    "ducker": ("ReaComp", "外部侧链；range_db 用干湿比做上限，静态曲线拟合，误差写在说明里；freq_lo/hi 没有对应"),
    "gate_expander": ("ReaGate", "range_db 用干湿比实现；ratio、knee_db 没有对应（它是门，不是扩展器）"),
    "multiband_comp": ("ReaXcomp", "range_db、auto_makeup 没有对应；时间取整毫秒；分频点附近比 fx 多压（单频实测最多 5 dB）"),
    "deesser": ("ReaXcomp", "两段，只压 freq_lo 以上；只收 threshold_mode=absolute；max_reduction_db 没有对应"),
    "limiter_tp": ("ReaLimit", "阈值 = 天花板 − 增益；释放从时间常数折成每秒多少 dB；前视用插件自己的"),
    "reverb": ("ReaVerbate", "按实测的 RT60 和湿声电平换算；几种类型都用同一个算法；没有弹簧"),
    "delay": ("ReaDelay", "左右分开时两个抽头；ping_pong 用 JS delay_pong；duck_db 没有对应"), "slapback": ("ReaDelay", ""), "tape_echo": ("ReaDelay", "没有抖晃和饱和"),
    "saturate": ("JS loser/Saturation", "正弦曲线，按三次谐波量对齐；不过采样；几种音色都用它"), "exciter": ("JS loser/Exciter", "只对频率和混合量，谐波量是近似"),
    "transient_shaper": ("JS loser/TransientController", "百分比是近似换算，没有标定"), "ms_width": ("JS loser/stereoEnhancer", "侧声道倍数一致"),
    "mono_below": ("JS loser/stereoEnhancer", "一阶分频，比 fx 的 24 dB 缓"), "time_shift": ("JS delay/time_adjustment", "取整样本"),
    "dc_remove": ("JS filters/dc_remove", ""), "polarity": ("JS IX/StereoPhaseInvert", ""), "chorus": ("JS sstillwell/chorus_stereo", "近似，没有标定"),
    "flanger": ("JS guitar/flanger", "近似，没有标定"), "phaser": ("JS guitar/phaser", "固定 4 级"), "tremolo": ("JS guitar/tremolo", "只有正弦"),
    "js": ("JSFX 直写", "{fx: js, path: …, values: […]}，REAPER 自带的，或 studio-tools.yaml 里 jsfx_dir 那个目录里的"),
    "vst3": ("VST3 可选", "{fx: vst3, name: 'VST3: …', params: {显示名: 显示值}}，要有 REAPER，走 ReaScript；默认计划不用"),
}
OFFLINE_HINT = "先用 sp.py fx apply 在分轨上做好，再把结果当分轨放进计划"
NO_MAP = {
    "match_eq": "REAPER 没有自带的匹配均衡", "dynamic_eq": "自带插件里没有动态均衡", "clipper": "自带的削波不过采样",
    "dither": "REAPER 7.83–7.85 的抖动有缺陷，24-bit 由本脚本转", "auto_pan": "没有单独的自动声像", "ir_reverb": "ReaVerb 的冲激响应写法没有验证",
    "vocal_rider": "骑行请写成音量包络（envelopes 里 param=volume_prefx）", "fade": "淡入淡出请写成音量包络", "lufs_gain": "请在计划里直接写 gain_db",
}


@dataclass
class Mapped:
    nodes: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    skipped: str | None = None


def normalize_step(step: dict, where: str = "") -> dict:
    """整理一步效果：收平铺参数和 params 两种写法；名字和范围用 fx_registry 的登记核对。"""
    import fx_base
    import fx_registry

    if not isinstance(step, dict) or not step.get("fx"):
        raise SessionError(f"{where}缺 fx")
    name = ALIASES.get(str(step["fx"]), str(step["fx"]))
    wet = step.get("wet", 1.0)
    if isinstance(wet, bool) or not isinstance(wet, (int, float)) or not 0.0 <= wet <= 1.0:
        raise SessionError(f"{where}{name} 的 wet 要在 0 到 1 之间")
    out = {"fx": name, "wet": float(wet), "bypass": bool(step.get("bypass", False)), "explicit": {}, "params": {}, "clamped": []}
    if name == "js":
        vals = step.get("values", [])
        if not isinstance(step.get("path"), str) or not isinstance(vals, list) or len(vals) > 64 or not all(v is None or isinstance(v, (int, float)) for v in vals):
            raise SessionError(f"{where}js 要写 path 和 values（最多 64 个数）")
        return {**out, "path": step["path"].replace("\\", "/"), "values": vals}
    if name == "vst3":
        par = step.get("params") or {}
        if not isinstance(step.get("name"), str) or not isinstance(par, dict) or not all(isinstance(v, (int, float)) for v in par.values()):
            raise SessionError(f"{where}vst3 要写 name 和 params（显示名: 显示的数字）")
        return {**out, "name": step["name"], "params": dict(par)}
    try:
        adapter = fx_registry.get(name)
    except KeyError:
        raise SessionError(f"{where}没有这个效果: {name}（--list-fx 看能写哪些）") from None
    params = dict(step.get("params") or {})
    flat = {k: v for k, v in step.items() if k not in STEP_KEYS}
    if isinstance(flat.get("note"), str) and "note" not in adapter.params:
        flat.pop("note")  # 链里的 note 是备注；延时和调制类的 note 是音符长度
    both = sorted(set(params) & set(flat))
    if both:
        raise SessionError(f"{where}{name} 的 {', '.join(both)} 在 params 里外各写了一次")
    params.update(flat)
    try:
        out["params"], out["clamped"] = fx_base.clean_params(adapter, params)
    except (ValueError, TypeError, KeyError) as e:
        raise SessionError(f"{where}{name}: {e}") from None
    thr = params.get("threshold_db")
    if name == "deesser" and out["params"]["threshold_mode"] == "absolute" and isinstance(thr, (int, float)) and thr < out["params"]["threshold_db"]:
        out["params"]["threshold_db"] = max(-60.0, float(thr))  # 登记的下限是按 relative 定的；按 dBFS 算时齿音常在它下面，不能夹掉
        out["clamped"] = [n for n in out["clamped"] if "threshold_db" not in n]
    out["explicit"] = params
    return out


def _pass_bands(kind: str, freq: float, slope: int, sr: int) -> list[dict]:
    if freq <= 0 or freq >= 0.49 * sr:
        return []
    return [{"kind": kind, "freq": freq, "gain_db": 0.0, "bw": min(q_to_bw(q, freq, sr), 4.0)} for q in BUTTER_Q[int(slope)]]


def _fit_tilt(pivot: float, gain_db: float, sr: int) -> tuple[list[dict], float, float]:
    """一阶倾斜没有对应的段型：高搁架加总增益，带宽在 1–4 里找最接近的。返回 (段, 总增益, 最大偏差 dB)。"""
    import fx_core as fc

    f = np.geomspace(20.0, min(20000.0, 0.45 * sr), 200)
    want = 20.0 * np.log10(fc.sos_mag(fc.tilt_sos(pivot, gain_db, sr), f, sr))
    best = (1.0, 1e9)
    for bw in np.arange(1.0, 4.001, 0.05):
        got = 20.0 * np.log10(fc.sos_mag(fc.biquad_sos("high_shelf", pivot, sr, gain_db, shelf_bw_to_q(bw, gain_db)), f, sr)) - gain_db / 2.0
        err = float(np.max(np.abs(got - want)))
        if err < best[1]:
            best = (float(bw), err)
    return [{"kind": "high_shelf", "freq": pivot, "gain_db": gain_db, "bw": best[0]}], -gain_db / 2.0, best[1]


def _eq_bands(rows: list[dict], sr: int) -> tuple[list[dict], float, list[str]]:
    import fx_core as fc

    bands, total, notes = [], 0.0, []
    for b in fc.normalize_bands(rows):
        f, g, q = b["freq"], b["gain_db"], b["q"]
        if f >= 0.49 * sr:
            notes.append(f"{b['type']} {f:g} Hz 高过奈奎斯特频率，略过")
        elif b["type"] in ("hpf", "lpf"):
            bands += _pass_bands("hp" if b["type"] == "hpf" else "lp", f, b["slope"], sr)
        elif b["type"] == "tilt":
            if g:
                more, t, err = _fit_tilt(f, g, sr)
                bands += more
                total += t
                notes.append(f"tilt {f:g} Hz {g:+g} dB 用搁架拟合，最大偏差 {err:.2f} dB")
        elif b["type"] in ("low_shelf", "high_shelf"):
            if g:
                bw = shelf_q_to_bw(q, g)
                bands.append({"kind": b["type"], "freq": f, "gain_db": g, "bw": bw})
                if abs(shelf_bw_to_q(bw, g) - q) > 0.01 * q:
                    notes.append(f"{b['type']} {f:g} Hz 的 q={q:g} 超出 ReaEQ 搁架的范围，用了 {shelf_bw_to_q(bw, g):.2f}")
        elif b["type"] == "notch" or g:
            bw = q_to_bw(q, f, sr)
            if not 0.01 <= bw <= 4.0:
                notes.append(f"{b['type']} {f:g} Hz 的 q={q:g} 超出 ReaEQ 的带宽范围，已收到边上")
            bands.append({"kind": "notch" if b["type"] == "notch" else "peak", "freq": f, "gain_db": 0.0 if b["type"] == "notch" else g, "bw": min(max(bw, 0.01), 4.0)})
    if any(b["freq"] < 20.0 for b in bands):
        notes.append("低于 20 Hz 的段放到 20 Hz：ReaEQ 只能到 20 Hz")
        for b in bands:
            b["freq"] = max(b["freq"], 20.0)
    return bands, total, notes


def fit_ducker(ratio: float, knee_db: float, range_db: float) -> dict:
    """ReaComp 没有“最多压多少”。用干湿比做上限（输出 = 湿·压过的 + 干·原声，最多降到干声），再调阈值、拐点和上限让静态曲线贴近想要的。
    上限只许到想要的 1.1 倍：键控信号很响时会一直压在上限上，不能让得比说好的多太多。"""
    from fx_core import gain_reduction_curve

    over = np.linspace(-6.0, 20.0, 105)
    want = np.minimum(gain_reduction_curve(over, 0.0, ratio, knee_db), range_db)
    best = None
    grid = [(c, k, d) for c in range_db * np.arange(1.0, 1.101, 0.025) for k in sorted({0.0, float(knee_db)}) for d in np.arange(-10.0, 0.51, 0.5)]
    for cap, knee, dt in grid:
        dry = 10.0 ** (-cap / 20.0)
        gi = gain_reduction_curve(over - dt, 0.0, 100.0, knee)
        got = -20.0 * np.log10(dry + (1.0 - dry) * 10.0 ** (-gi / 20.0))
        err = float(np.sqrt(np.mean((got - want) ** 2)))
        if best is None or err < best["rms_err_db"]:
            best = {"thr_offset_db": float(dt), "wet": float(1.0 - dry), "cap_db": float(cap), "knee_db": knee, "ratio": 100.0, "rms_err_db": err,
                    "max_err_db": float(np.max(np.abs(got - want)))}
    return best


def map_fx(step: dict, sr: int, bpm: float | None = None) -> Mapped:
    """一步效果 → 若干个插件。映射不了就写 skipped，不静默。step 是 normalize_step 的结果。"""
    name, p, m = step["fx"], step["params"], Mapped()
    used: set[str] = set()

    def g(*keys):
        used.update(keys)
        return p[keys[0]] if len(keys) == 1 else [p[k] for k in keys]

    wet = step["wet"]
    if name == "js":
        if _js_outside(step["path"]):
            m.skipped = f"js 的 path 要写 Effects 文件夹里面的相对路径，不能带 ..，也不能写完整路径：{step['path']} 当作没有"
            return m
        root = reaper_dir()
        more = jsfx_extra(step["path"])  # 第二个 JSFX 目录
        if root and not more and not (root / "Effects" / step["path"]).is_file():
            m.skipped = f"REAPER 自带的 Effects 里没有 {step['path']}（工程换台电脑也会缺）"
            return m
        if more and more["missing"]:
            m.skipped = f"第二个 JSFX 目录里有 {step['path']}，但它要用的 {'、'.join(more['missing'])} 没找到，写进工程也不会有声音变化"
            return m
        if more:
            m.notes.append(f"来自第二个 JSFX 目录。读回和渲染时会自动拷进私有配置；你自己打开工程之前，要把 {'、'.join(more['files'])} 拷进你的 REAPER 的 Effects 文件夹，不然这一步没有声音变化")
        m.nodes.append(js_node(step["path"], step["values"]))
    elif name == "vst3":
        m.nodes.append(Node(step["name"], "vst3", "vst3", route="api", api_ok=False, params3=[[k, float(v)] for k, v in p.items()]))
        m.notes.append("VST3 只能走 ReaScript；打开工程的电脑也要装它，并在 REAPER 的 VST 路径里")
    elif name in ("eq", "linear_phase_eq", "hpf", "lpf", "peak", "low_shelf", "high_shelf", "notch", "tilt"):
        try:
            bands, total, notes = _eq_bands(_eq_rows(name, p, g), sr)
        except ValueError as e:
            raise SessionError(f"{name}: {e}") from None
        m.notes += notes
        if not bands and not total:
            m.skipped = "没有起作用的段（增益是 0，或频率超出范围）"
            return m
        m.nodes.append(eq_node(bands, sr, total, name))
        if name in ("hpf", "lpf") and p.get("phase") not in (None, "min", "minimum", "causal"):
            used.add("phase")
            m.notes.append("零相位做不到，用的是最小相位")
    elif name == "gain":
        m.nodes.append(eq_node([], sr, g("gain_db"), name))
    elif name in ("compressor", "opto_leveler"):
        _map_comp(name, p, g, used, m)
        wet *= g("mix")
    elif name == "ducker":
        rng = g("range_db")
        if rng <= 0:
            m.skipped = "range_db 是 0，不用让"
            return m
        fit = fit_ducker(g("ratio"), g("knee_db"), rng)
        c = calibration()["reacomp"]
        thr = g("threshold_db") + fit["thr_offset_db"] + float(c["ducker_threshold_offset_db"])
        used.add("hold_ms")
        m.nodes.append(comp_node(thr_db=max(thr, -60.0), ratio=fit["ratio"], attack_ms=g("attack_ms"), release_ms=g("release_ms"), knee_db=fit["knee_db"],
                                 rms_ms=float(c["peak_as_rms_ms"]), precomp_ms=g("lookahead_ms"), hp_hz=g("key_lo_hz"), lp_hz=g("key_hi_hz") or 20000.0, key="sidechain", fx=name))
        wet *= fit["wet"]
        m.notes.append(f"最多让 {rng:g} dB 用干湿比做：上限 {fit['cap_db']:.1f} dB，静态曲线均方根误差 {fit['rms_err_db']:.2f} dB")
        if wet < fit["wet"] - 1e-9:
            m.notes.append("又乘了自己写的 wet，实际让得更少")
    elif name == "gate_expander":
        rng = g("range_db")
        m.nodes.append(gate_node(thr_db=g("threshold_db"), attack_ms=g("attack_ms"), hold_ms=g("hold_ms"), release_ms=g("release_ms"), preopen_ms=g("lookahead_ms"),
                                 hp_hz=g("sc_hpf_hz"), key=g("key"), fx=name))
        wet *= 1.0 - 10.0 ** (-rng / 20.0)
        m.notes.append("ReaGate 是门：低于阈值就压到 range_db，中间没有按比例的过渡")
    elif name == "multiband_comp":
        xs = [float(v) for v in g("crossovers_hz")]
        base = {k: g(k) for k in ("threshold_db", "ratio", "knee_db", "attack_ms", "release_ms")}
        rms, per = g("rms_ms"), g("bands") or []
        rows = []
        for i, top in enumerate(xs + [24000.0]):
            b = {**base, **(per[i] if i < len(per) and isinstance(per[i], dict) else {})}
            rows.append({"top_hz": top, "gain_db": float(b.get("gain_db", b.get("makeup_db", 0.0))), "thr_db": b["threshold_db"], "ratio": b["ratio"], "knee_db": b["knee_db"],
                         "attack_ms": b["attack_ms"], "release_ms": b["release_ms"], "rms_ms": rms})
        m.nodes.append(xcomp_node(rows, name))
        wet *= g("mix")
    elif name == "deesser":
        if g("threshold_mode") != "absolute":
            m.skipped = "relative 阈值（和 1–4 kHz 比）没有对应插件：换成 threshold_mode=absolute 的 dBFS，或" + OFFLINE_HINT
            return m
        used.update(("freq_hi", "mode", "threshold_db"))
        flat = {"thr_db": 0.0, "ratio": 1.0, "knee_db": 0.0, "attack_ms": 15.0, "release_ms": 150.0, "rms_ms": 5.0}
        m.nodes.append(xcomp_node([{"top_hz": g("freq_lo"), **flat}, {"top_hz": 24000.0, "thr_db": min(p["threshold_db"], 0.0), "ratio": g("ratio"), "knee_db": g("knee_db"),
                                                                       "attack_ms": max(g("attack_ms"), 1.0), "release_ms": g("release_ms"), "rms_ms": 5.0}], name))
        if p["mode"] == "wide":
            m.notes.append("mode=wide 没有对应，按 split 做")
    elif name == "limiter_tp":
        rate = float(calibration()["realimit"]["reference_gr_db"]) * 0.632 / (g("release_ms") / 1000.0)
        ceil = g("ceiling_db")
        m.nodes.append(limit_node(thr_db=ceil - g("gain_db"), ceil_db=ceil, release_db_s=rate, fx=name))
        m.notes.append(f"释放 {p['release_ms']:g} ms 折成 {rate:.1f} dB/s")
    elif name == "reverb":
        wet *= _map_verb(p, g, used, m)
    elif name in ("delay", "slapback", "tape_echo"):
        wet *= g("mix")
        _map_delay(name, p, g, used, m, bpm, sr, wet)
        if m.skipped:
            return m
    elif name == "saturate":
        k2 = 10.0 ** (g("drive_db") / 10.0)
        foo = min(math.sqrt(2.0 * k2), math.pi / 2.0)
        w = min(1.0, g("mix") * wet * 2.0 * k2 / (foo * foo))
        small = lin2db(1.0 + w * (foo / math.sin(foo) - 1.0))
        m.nodes += [js_node("loser/Saturation", [round(foo * 200.0 / math.pi, 3)], name), eq_node([], sr, g("output_db") - small, name)]
        m.nodes[0].wet, wet = w, 1.0
        used.update(("kind", "auto_gain", "oversample"))
        m.notes.append(f"三次谐波量对齐到 {p['drive_db']:g} dB 驱动；小信号增益 {small:+.2f} dB 已补回；不过采样，会有混叠")
    elif name == "exciter":
        m.nodes.append(js_node("loser/Exciter", [g("freq_hz"), min(6.0, g("drive_db") / 2.0), 50, max(-120.0, js_db(g("amount_db")))], name))
        used.update(("bias", "oversample"))
        m.notes.append("谐波量是近似，要按测量再调 Mix Back")
    elif name == "transient_shaper":
        pc = lambda v: max(-100.0, min(100.0, v / 12.0 * 100.0))  # noqa: E731
        m.nodes.append(js_node("loser/TransientController", [pc(g("attack_db")), pc(g("sustain_db")), 0], name))
        m.notes.append("起音、尾音的百分比没有标定，按 12 dB = 100% 折算")
    elif name == "ms_width":
        w100 = g("width") * 100.0
        m.nodes.append(js_node("loser/stereoEnhancer", [w100, 1000, w100], name))
    elif name == "mono_below":
        m.nodes.append(js_node("loser/stereoEnhancer", [0, g("freq_hz"), 100], name))
        used.add("slope")
        m.notes.append("一阶分频（6 dB 每倍频程），分频点以上一点的侧声道也会少一些")
    elif name == "time_shift":
        m.nodes.append(js_node("delay/time_adjustment", [0, 0, -120, int(round(g("shift_samples") + g("shift_ms") * sr / 1000.0))], name))
    elif name == "dc_remove":
        used.update(("mode", "freq_hz"))
        m.nodes.append(js_node("filters/dc_remove", [], name))
    elif name == "polarity":
        m.nodes.append(js_node("IX/StereoPhaseInvert", [{"left": 1, "right": 2, "both": 3}[g("channel")]], name))
    elif name == "tremolo":
        rate, dep = _lfo_hz(p, g, bpm), g("depth")
        if dep <= 0:
            m.skipped = "depth 是 0"
            return m
        m.nodes.append(js_node("guitar/tremolo", [rate, max(-60.0, 6.0 * math.log2(dep)), g("stereo_phase_deg") / 180.0], name))
        if g("shape") != "sine":
            m.notes.append("只有正弦波形")
    elif name == "chorus":
        dly, dep, v = g("delay_ms", "depth_ms", "voices")
        rate = _lfo_hz(p, g, bpm)
        m.nodes.append(js_node("sstillwell/chorus_stereo", [dly, min(int(v), 8), rate, min(1.0, 2.0 * dep / max(dly / max(v, 1), 1e-6)), round(js_db(10.0 * math.log10(max(v, 1))), 3), -100, rate * 0.1 * g("width"), 0.25], name))
        wet *= g("mix")
        m.notes.append("合唱的深度和左右错开是近似")
    elif name == "flanger":
        rate = _lfo_hz(p, g, bpm)
        m.nodes.append(js_node("guitar/flanger", [g("delay_ms") + g("depth_ms"), js_db(lin2db(abs(g("feedback")))), 0, -120, rate], name))
        wet *= g("mix")
        if p["feedback"] < 0:
            m.notes.append("负反馈做不到，按正的做")
    elif name == "phaser":
        mix = g("mix") * wet
        if mix >= 0.95:
            m.skipped = "移相要有干声才有陷波，mix 不能到 1"
            return m
        rate = _lfo_hz(p, g, bpm)
        m.nodes += [js_node("guitar/phaser", [rate, *g("freq_lo_hz", "freq_hi_hz"), min(-1.0, js_db(lin2db(max(abs(g("feedback")), 1e-6)))), js_db(lin2db(mix / (1.0 - mix)))], name),
                    eq_node([], sr, lin2db(1.0 - mix), name)]
        used.add("stages")
        wet = 1.0
    else:
        m.skipped = NO_MAP.get(name, "REAPER 自带插件里没有对应的做法") + "；" + OFFLINE_HINT
        return m
    m.notes += step["clamped"]
    ignored = [f"{k}={v}" for k, v in step["explicit"].items() if k not in used]
    if ignored:
        m.notes.append("这些参数没有对应，没用上: " + "、".join(ignored))
    if wet < 1.0:
        if len(m.nodes) > 1:
            return Mapped(notes=m.notes, skipped="由两个插件拼成，不能再单独设 wet 或 mix")
        m.nodes[0].wet = wet
    for n in m.nodes:
        n.bypass = step["bypass"]
    return m


def _map_comp(name: str, p: dict, g, used: set, m: Mapped) -> None:
    c = calibration()["reacomp"]
    thr = g("threshold_db")
    if name == "compressor":
        rel, look, hp = g("release_ms"), g("lookahead_ms"), g("sc_hpf_hz")
        if g("detector") == "rms":
            rms, thr = min(g("rms_ms"), 100.0), min(0.0, thr + float(c["rms_threshold_offset_db"]))
        else:
            used.add("rms_ms")
            rms, thr = float(c["peak_as_rms_ms"]), max(-60.0, thr + float(c["peak_threshold_offset_db"]))
    else:
        fast, slow = g("release_fast_ms", "release_slow_ms")
        rel, look, hp, rms = math.sqrt(fast * slow), 0.0, 0.0, min(g("rms_ms"), 100.0)
        thr = min(0.0, thr + float(c["rms_threshold_offset_db"]))
        m.notes.append(f"两段释放 {fast:g}/{slow:g} ms 换成一个 {rel:.0f} ms")
    m.nodes.append(comp_node(thr_db=thr, ratio=g("ratio"), attack_ms=g("attack_ms"), release_ms=rel, knee_db=g("knee_db"), rms_ms=rms, precomp_ms=look, hp_hz=hp, key=g("key"),
                             out_db=g("makeup_db"), fx=name))


def _map_verb(p: dict, g, used: set, m: Mapped) -> float:
    c = calibration()["reaverbate"]
    room, rt = verb_room(g("decay_s"))
    hp, lp, pre = g("lf_cut_hz"), g("hf_cut_hz") or 20000.0, g("predelay_ms")
    own = float(c["inherent_predelay_ms"])
    level = verb_level_db(room, hp, lp)
    m.nodes.append(verb_node(wet_db=-level, room=room, damp=min(1.0, g("hf_damp") * float(c["damp_per_hf_damp"])), width=g("width"), delay_ms=max(0.0, pre - own), lp_hz=lp, hp_hz=hp))
    used.update(("kind", "seed"))
    m.notes.append(f"RT60 约 {rt:.2f} s（标定表插值），湿声补 {-level:+.1f} dB")
    if pre < own - 0.05:
        m.notes.append(f"预延时 {pre:g} ms 做不到：ReaVerbate 自己就有 {own:g} ms")
    if p["kind"] == "spring":
        m.notes.append("没有弹簧混响，用的是普通混响")
    elif p["kind"] != "plate":
        m.notes.append(f"{p['kind']} 和 plate 用的是同一个算法，只有时长、滤波不同")
    return g("mix")


def _map_delay(name: str, p: dict, g, used: set, m: Mapped, bpm, sr: int, wet: float) -> None:
    if p.get("note"):
        if not bpm:
            raise SessionError("延时写了音符长度，但计划里没有速度（tempo.bpm）")
        used.update(("note", "time_ms"))
        ms = note_ms(p["note"], bpm)
    else:
        used.add("note")
        ms = g("time_ms")
    fb = g("feedback") if "feedback" in p else 0.0
    hp, lp = g("lf_cut_hz"), g("hf_cut_hz") or 20000.0
    spread = g("spread_ms") if "spread_ms" in p else 0.0
    used.add("seed")
    if p.get("ping_pong"):
        used.add("ping_pong")
        if wet < 1.0:
            m.skipped = "ping_pong 只能放在返回轨上（mix 和 wet 都要是 1）"
            return
        pre = _pass_bands("hp", hp, 12, sr) + (_pass_bands("lp", lp, 12, sr) if lp < 20000.0 else [])
        if pre:
            m.nodes.append(eq_node(pre, sr, fx=name))
        m.nodes.append(js_node("sstillwell/delay_pong", [ms, js_db(lin2db(fb)), 0, 0, -120, 100, 0.25], name))
        m.notes.append("来回跳用 JS delay_pong：高低切只过一遍，不在反馈里")
    else:
        k = float(calibration()["readelay"]["cutoff_scale"])
        tap = {"feedback": fb, "lp_hz": lp / k if lp < 20000.0 else lp, "hp_hz": hp * k}
        m.notes.append(f"ReaDelay 的高低切在截止点不衰减，频率各往里收 {k:g} 倍：高切 {tap['lp_hz']:.0f} Hz、低切 {tap['hp_hz']:.0f} Hz")
        m.nodes.append(delay_node([{**tap, "ms": ms}] if not spread else [{**tap, "ms": ms + max(0.0, -spread), "pan": -1.0}, {**tap, "ms": ms + max(0.0, spread), "pan": 1.0}], fx=name))
    if name == "tape_echo":
        used.update(("drive_db", "wow_cents", "flutter_cents"))
        m.notes.append("没有磁带的抖晃和饱和，只有延时、反馈和滤波")


def _eq_rows(name: str, p: dict, g) -> list[dict]:
    if name in ("eq", "linear_phase_eq"):
        return list(g("bands") or [])
    if name in ("hpf", "lpf"):
        return [{"type": name, "freq": g("freq_hz"), "slope": int(g("slope_db_oct"))}]
    if name == "tilt":
        return [{"type": "tilt", "freq": g("pivot_hz"), "gain_db": g("gain_db")}]
    if name == "notch":
        return [{"type": "notch", "freq": g("freq_hz") * k, "q": g("q")} for k in range(1, max(1, int(g("harmonics"))) + 1)]
    return [{"type": name, "freq": g("freq_hz"), "gain_db": g("gain_db"), "q": g("q")}]


def _lfo_hz(p: dict, g, bpm) -> float:
    g("rate_hz", "note")
    if p.get("note"):
        if not bpm:
            raise SessionError("调制写了音符长度，但计划里没有速度（tempo.bpm）")
        return 1000.0 / note_ms(p["note"], bpm)
    return p["rate_hz"]


# ============================================================ 计划：检查和整理
MODES = {"post-fader": 0, "pre-fx": 1, "pre-fader": 3}
ENV_TAG = {"volume": "VOLENV2", "volume_prefx": "VOLENV", "mute": "MUTEENV"}
SHAPES = {"linear": 0, "hold": 1, "smooth": 2}
TOP_KEYS = {"schema", "title", "family", "sample_rate", "tempo", "tail_s", "tracks", "buses", "mixbus", "returns", "sends", "envelopes", "markers", "reference", "notes", "source"}
ROW_KEYS = {
    "tracks": {"id", "role", "name", "file", "bus", "gain_db", "pan", "mute", "polarity", "offset_s", "trim_db", "fx"},
    "buses": {"id", "name", "parent", "gain_db", "pan", "mute", "fx"}, "returns": {"id", "name", "bus", "gain_db", "pan", "mute", "fx"},
    "sends": {"id", "from", "to", "db", "mode", "pan", "polarity", "dest", "mute"}, "envelopes": {"target", "param", "points", "active", "note"},
}
KIND = {"tracks": "track", "buses": "bus", "returns": "return", "sends": "send"}


class _Checker:
    """逐块检查计划，把错误攒齐一次报完。"""

    def __init__(self, plan: dict, base: Path | None):
        self.plan, self.base = plan, base
        self.errs: list[str] = []
        self.warns: list[str] = []
        self.ids: dict[str, str] = {"mix": "bus"}

    def num(self, d: dict, key: str, default: float, lo: float, hi: float, where: str) -> float:
        v = d.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
            self.errs.append(f"{where} 的 {key} 要是 {lo:g} 到 {hi:g} 之间的数，现在是 {v!r}")
            return default
        return float(v)

    def rows(self, key: str) -> list[dict]:
        v = self.plan.get(key) or []
        if not isinstance(v, list):
            self.errs.append(f"{key} 要是一个列表")
            return []
        keep = []
        for i, r in enumerate(v, 1):
            if not isinstance(r, dict):
                self.errs.append(f"{key} 第 {i} 项要是映射")
                continue
            for k in sorted(set(r) - ROW_KEYS[key]):
                self.errs.append(f"{key} 第 {i} 项有不认识的键: {k}")
            if key in KIND:
                rid = r.get("id")
                if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", rid):
                    self.errs.append(f"{key} 第 {i} 项的 id 要用字母、数字、下划线或短横，现在是 {rid!r}")
                    continue
                if rid in self.ids:
                    self.errs.append(f"id 重复: {rid}")
                    continue
                self.ids[rid] = KIND[key]
            keep.append(r)
        return keep

    def chain(self, r: dict, where: str) -> list[dict]:
        v = r.get("fx") or []
        if not isinstance(v, list):
            self.errs.append(f"{where} 的 fx 要是列表")
            return []
        steps = []
        for i, s in enumerate(v, 1):
            try:
                steps.append(normalize_step(s, f"{where} 第 {i} 个效果: "))
            except SessionError as e:
                self.errs.append(str(e))
        return steps

    def strip(self, r: dict, w: str) -> dict:
        return {"gain_db": self.num(r, "gain_db", 0.0, NEG_INF_DB, 24, w), "pan": self.num(r, "pan", 0.0, -1, 1, w), "mute": bool(r.get("mute", False)), "fx": self.chain(r, w)}

    def path(self, f, w: str) -> str | None:
        if not isinstance(f, str) or not f:
            self.errs.append(f"{w} 缺 file")
            return None
        p = Path(f)
        if not p.is_absolute():
            p = ((self.base or Path.cwd()) / f).resolve()
        if not p.is_file():
            self.errs.append(f"{w} 的文件不存在: {p}")
        return str(p)


def check_plan(plan: dict, base: Path | None = None) -> tuple[dict, list[str], list[str]]:
    """检查并补齐计划。返回 (整理好的计划, 错误, 提醒)。错误不为空就不能写工程。"""
    if not isinstance(plan, dict):
        return {}, ["计划要是一个映射（JSON 对象）"], []
    c = _Checker(plan, base)
    errs, warns, ids, num = c.errs, c.warns, c.ids, c.num
    if plan.get("schema") != PLAN_SCHEMA:
        errs.append(f"schema 要是 {PLAN_SCHEMA!r}，现在是 {plan.get('schema')!r}")
    errs += [f"计划里有不认识的键: {k}" for k in sorted(set(plan) - TOP_KEYS)]
    out: dict = {"schema": PLAN_SCHEMA, "title": str(plan.get("title") or "session"), "family": plan.get("family"), "notes": [str(n) for n in plan.get("notes") or []]}
    out["sample_rate"] = int(num(plan, "sample_rate", 48000, 8000, 384000, "计划"))
    tempo = plan.get("tempo") or {}
    if not isinstance(tempo, dict):
        errs.append("tempo 要写成 {bpm, time_sig}")
        tempo = {}
    ts = tempo.get("time_sig", [4, 4])
    if not (isinstance(ts, (list, tuple)) and len(ts) == 2 and all(isinstance(v, int) and v > 0 for v in ts)):
        errs.append(f"tempo.time_sig 要写成 [4, 4] 这样，现在是 {ts!r}")
        ts = [4, 4]
    out["tempo"] = {"bpm": num(tempo, "bpm", 120.0, 20, 400, "tempo") if tempo.get("bpm") is not None else None, "time_sig": list(ts)}
    if out["tempo"]["bpm"] is None:
        warns.append("计划里没有速度，工程按 120 BPM 写，网格不能用")
    out["tail_s"] = num(plan, "tail_s", 2.0, 0, 60, "计划")
    buses, tracks, returns, sends = c.rows("buses"), c.rows("tracks"), c.rows("returns"), c.rows("sends")
    mb = plan.get("mixbus") or {}
    if not isinstance(mb, dict) or set(mb) - {"name", "gain_db", "pan", "mute", "fx"}:
        errs.append("mixbus 只能写 name、gain_db、pan、mute、fx")
        mb = {}
    out["mixbus"] = {"id": "mix", "name": str(mb.get("name") or "混音总线 MIX BUS"), **c.strip(mb, "mixbus")}
    is_bus = lambda v: isinstance(v, str) and ids.get(v) == "bus"  # noqa: E731
    out["buses"] = []
    for r in buses:
        w, parent = f"总线 {r['id']}", r.get("parent", "mix")
        if not is_bus(parent):
            errs.append(f"{w} 的 parent 不是总线: {parent!r}")
            parent = "mix"
        out["buses"].append({"id": r["id"], "name": str(r.get("name") or r["id"]), "parent": parent, **c.strip(r, w)})
    if not tracks:
        errs.append("tracks 是空的")
    out["tracks"] = []
    for r in tracks:
        w, bus, pol = f"轨 {r['id']}", r.get("bus", "mix"), r.get("polarity", "+")
        if not is_bus(bus):
            errs.append(f"{w} 的 bus 不是总线: {bus!r}")
            bus = "mix"
        if pol not in ("+", "-", 1, -1):
            errs.append(f"{w} 的 polarity 只能是 + 或 -")
        out["tracks"].append({"id": r["id"], "role": r.get("role"), "name": str(r.get("name") or r["id"]), "file": c.path(r.get("file"), w), "bus": bus, **c.strip(r, w),
                              "polarity": "-" if pol in ("-", -1) else "+", "offset_s": num(r, "offset_s", 0.0, 0, 3600, w), "trim_db": num(r, "trim_db", 0.0, -60, 24, w)})
    out["returns"] = []
    for r in returns:
        w, bus = f"返回轨 {r['id']}", r.get("bus", "mix")
        if not is_bus(bus):
            errs.append(f"{w} 的 bus 不是总线: {bus!r}")
            bus = "mix"
        row = {"id": r["id"], "name": str(r.get("name") or r["id"]), "bus": bus, **c.strip(r, w)}
        warns += [f"{w} 的 {s['fx']} mix={s['params']['mix']:g}：返回轨上要写 1，否则干声会再加一遍" for s in row["fx"]
                  if s["fx"] in ("reverb", "delay", "slapback", "tape_echo") and s["params"]["mix"] * s["wet"] < 1.0]
        if not any(s.get("to") == r["id"] for s in sends):
            warns.append(f"{w} 没有任何发送接过来")
        out["returns"].append(row)
    nodes = {k for k, v in ids.items() if v in ("bus", "track", "return")}
    out["sends"] = []
    for r in sends:
        w, mode, dest = f"发送 {r['id']}", r.get("mode", "post-fader"), r.get("dest", "main")
        bad = [k for k in ("from", "to") if not isinstance(r.get(k), str) or r[k] not in nodes]
        errs += [f"{w} 的 {k} 找不到: {r.get(k)!r}" for k in bad]
        if mode not in MODES:
            errs.append(f"{w} 的 mode 只能是 {list(MODES)}")
            mode = "post-fader"
        if dest not in ("main", "sidechain"):
            errs.append(f"{w} 的 dest 只能是 main 或 sidechain")
        if not bad:
            out["sends"].append({"id": r["id"], "from": r["from"], "to": r["to"], "db": num(r, "db", 0.0, NEG_INF_DB, 24, w), "mode": mode, "pan": num(r, "pan", 0.0, -1, 1, w),
                                 "polarity": "-" if r.get("polarity", "+") in ("-", -1) else "+", "dest": dest, "mute": bool(r.get("mute", False))})
    _check_routing(out, nodes, errs, warns)
    out["envelopes"] = _check_envelopes(c, out, nodes)
    out["markers"] = []
    for i, r in enumerate(plan.get("markers") or [], 1):
        s = pp.parse_time(r.get("start_s")) if isinstance(r, dict) else None
        e = pp.parse_time(r.get("end_s")) if isinstance(r, dict) and r.get("end_s") is not None else None
        if s is None or not str(r.get("name") or "").strip():
            errs.append(f"标记 {i} 要有 name 和 start_s: {r!r}")
            continue
        if r.get("end_s") is not None and (e is None or e <= s):
            errs.append(f"标记 {r['name']} 的 end_s 要是 start_s 后面的时间，现在是 {r['end_s']!r}")
            continue
        out["markers"].append({"name": str(r["name"]).strip(), "start_s": s, "end_s": e})
    ref = plan.get("reference")
    out["reference"] = None
    if ref:
        f = c.path(ref.get("file") if isinstance(ref, dict) else ref, "对照的整曲")
        if f:
            out["reference"] = {"id": "reference", "file": f, "gain_db": num(ref, "gain_db", 0.0, NEG_INF_DB, 24, "对照的整曲") if isinstance(ref, dict) else 0.0}
    return out, errs, warns


def _check_routing(out: dict, nodes: set, errs: list, warns: list) -> None:
    """信号绕圈、侧链漏键、用了侧链却没接。"""
    up = {b["id"]: b["parent"] for b in out["buses"]} | {t["id"]: t["bus"] for t in out["tracks"] + out["returns"]}
    edges: dict[str, set] = {n: {up[n]} if n in up else set() for n in nodes}
    for s in out["sends"]:
        edges[s["from"]].add(s["to"])
    state: dict[str, int] = {}

    def loops(n: str) -> bool:
        state[n] = 1
        for k in sorted(edges.get(n, ())):
            if state.get(k) == 1 or (k not in state and loops(k)):
                return True
        state[n] = 2
        return False

    for n in sorted(edges):
        if n not in state and loops(n):
            errs.append(f"信号绕成了圈（从 {n} 出发能回到自己），REAPER 会把它断开")
            return
    side = {s["to"] for s in out["sends"] if s["dest"] == "sidechain"}
    for n in sorted(side):  # 实测：4 声道的子轨会把 3/4 声道的键控信号带进同样是 4 声道的父轨
        k = up.get(n)
        while k:
            if k in side:
                errs.append(f"{n} 和它的上级 {k} 都收侧链：3/4 声道会从子轨漏进上级的检波，两个只能留一个")
                break
            k = up.get(k)
    keyed = {r["id"] for r in out["tracks"] + out["buses"] + out["returns"] + [out["mixbus"]] for s in r["fx"] if s["fx"] == "ducker" or s["params"].get("key") == "sidechain"}
    errs += [f"{n} 上有用外部侧链的效果，但没有 dest=sidechain 的发送接过来" for n in sorted(keyed - side)]
    warns += [f"{n} 收了侧链信号，但没有效果在用它" for n in sorted(side - keyed)]


def _check_envelopes(c: _Checker, out: dict, nodes: set) -> list[dict]:
    rows, taken = [], set()
    to = {s["id"]: s["to"] for s in out["sends"]}
    for i, r in enumerate(c.rows("envelopes"), 1):
        w, tgt, par, pts = f"包络 {i}", r.get("target"), r.get("param", "volume"), r.get("points")
        if isinstance(par, str) and par.startswith("send:"):
            if par[5:] not in to:
                c.errs.append(f"{w} 的 {par} 找不到这个发送")
                continue
            tgt = to[par[5:]]
        elif par not in ENV_TAG:
            c.errs.append(f"{w} 的 param 只能是 volume、volume_prefx、mute 或 send:<发送 id>，现在是 {par!r}（效果器参数的包络还不支持）")
            continue
        elif tgt not in nodes:
            c.errs.append(f"{w} 的 target 找不到: {tgt!r}")
            continue
        if (tgt, par) in taken:
            c.errs.append(f"{w}: {tgt} 的 {par} 已经有一条包络了")
            continue
        taken.add((tgt, par))
        if not isinstance(pts, list) or not pts:
            c.errs.append(f"{w} 没有点")
            continue
        clean, last = [], -1.0
        for q in pts:
            q = q if isinstance(q, dict) else dict(zip(("t", "v", "shape"), q)) if isinstance(q, (list, tuple)) and len(q) >= 2 else {}
            t, v, sh = q.get("t"), q.get("v", q.get("db")), q.get("shape", "hold" if par == "mute" else "linear")
            if not all(isinstance(z, (int, float)) and not isinstance(z, bool) and math.isfinite(z) for z in (t, v)) or t < 0 or sh not in SHAPES:
                c.errs.append(f"{w} 有写错的点: {q!r}（要 {{t, db}}；静音包络写 {{t, v}}，v=1 是静音）")
                break
            if t < last:
                c.errs.append(f"{w} 的点没按时间排")
                break
            if par != "mute" and not NEG_INF_DB <= v <= 12:
                c.errs.append(f"{w} 的点 {v:g} dB 超出 {NEG_INF_DB:g} 到 12")
                break
            last = t
            clean.append({"t": float(t), "v": float(v), "shape": sh})
        else:
            rows.append({"target": tgt, "param": par, "points": clean, "active": bool(r.get("active", True))})
    return rows


# ============================================================ 工程文本
@dataclass
class Entry:
    """工程里的一条轨，按出现顺序。"""

    id: str
    kind: str  # reference / bus / track / return
    row: dict
    depth: int
    nodes: list = field(default_factory=list)
    isbus: str = "0 0"


def layout(plan: dict) -> list[Entry]:
    """把总线树排成轨道顺序，算出文件夹开合。"""
    kids: dict[str, list] = {}
    for t in plan["tracks"]:
        kids.setdefault(t["bus"], []).append(("track", t))
    for r in plan["returns"]:
        kids.setdefault(r["bus"], []).append(("return", r))
    for b in plan["buses"]:
        kids.setdefault(b["parent"], []).append(("bus", b))
    out: list[Entry] = []
    if plan["reference"]:
        out.append(Entry("reference", "reference", plan["reference"], 0))

    def walk(kind: str, row: dict, depth: int) -> None:
        out.append(Entry(row["id"], kind, row, depth))
        if kind == "bus":
            for k, r in kids.get(row["id"], []):
                walk(k, r, depth + 1)

    walk("bus", plan["mixbus"], 0)
    for i, e in enumerate(out):
        d = (out[i + 1].depth if i + 1 < len(out) else 0) - e.depth
        e.isbus = "1 1" if d > 0 else "0 0" if d == 0 else f"2 {d}"
    return out


def map_plan(plan: dict, entries: list[Entry]) -> tuple[list[dict], list[dict]]:
    """给每条轨配上插件。返回 (映射记录, 跳过的)。"""
    rec, skipped = [], []
    for e in entries:
        e.nodes = []
        for i, s in enumerate(e.row.get("fx") or [], 1):
            m = map_fx(s, plan["sample_rate"], plan["tempo"]["bpm"])
            if m.skipped:
                skipped.append({"track": e.id, "step": i, "fx": s["fx"], "why": m.skipped})
                continue
            rec.append({"track": e.id, "step": i, "fx": s["fx"], "plugins": [n.plug for n in m.nodes], "wet": [round(n.wet, 4) for n in m.nodes], "notes": m.notes})
            e.nodes += m.nodes
    return rec, skipped


def _gid(*parts) -> str:
    return "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "suno-session/" + "/".join(map(str, parts)))).upper() + "}"


def _env_lines(tag: str, env: dict, off: bool) -> list[str]:
    out = [f"<{tag}", f"ACT {int(env['active'] and not off)} -1", "VIS 1 1 1", "LANEHEIGHT 0 0", "ARM 1", "DEFSHAPE 0 -1 -1"]
    for p in env["points"]:
        v = (0.0 if p["v"] >= 0.5 else 1.0) if env["param"] == "mute" else db2lin(p["v"])  # REAPER 的静音包络：1 = 出声，0 = 静音
        out.append(f"PT {p['t']:.6f} {v:.9g} {SHAPES[p['shape']]}")
    return out + [">"]


def _fx_lines(e: Entry, bypass_all: bool, title: str) -> list[str]:
    out = []
    for i, n in enumerate(e.nodes):
        if n.kind == "vst3" and not n.raw:  # 还没加进来，等 ReaScript 加
            continue
        out.append(f"BYPASS {int(n.bypass or bypass_all)} 0 0")
        out += n.raw or (js_lines(n.path, n.values) if n.kind == "js" else vst_lines(n.plug, b"" if n.route == "api" else n.state))
        out.append("FLOATPOS 0 0 0 0")
        if n.wet < 1.0:
            out.append(f"WET {n.wet:.9g} 0")
        out += [f"FXID {_gid(title, e.id, 'fx', i)}", "WAK 0 0"]
    return ["<FXCHAIN", "SHOW 0", "LASTSEL 0", "DOCKED 0", *out, ">"] if out else []


def audio_len(path) -> tuple[int, int, int]:
    import soundfile as sf

    i = sf.info(str(path))
    return i.frames, i.samplerate, i.channels


BUS_COLOR = {"lead_bus": "lead_vocals", "bgv_bus": "backing_vocals", "drum_bus": "drums", "bass_bus": "bass", "music_bus": "keyboard", "fx_bus": "fx", "mix": "instrumental", "reference": "instrumental"}


def build_rpp(plan: dict, entries: list[Entry], *, neutral: bool = False, media: dict | None = None) -> str:
    """写工程文本。neutral=True 是核对接线用的中性版：效果全旁通、推子 0 dB、返回和发送静音、包络停用、不裁增益。"""
    sr, title, ts = plan["sample_rate"], plan["title"], plan["tempo"]["time_sig"]
    pos = {e.id: i for i, e in enumerate(entries)}
    side = {s["to"] for s in plan["sends"] if s["dest"] == "sidechain"}
    song = max(t["offset_s"] + audio_len(t["file"])[0] / audio_len(t["file"])[1] for t in plan["tracks"])
    L = ['<REAPER_PROJECT 0.1 "7.0/win64" 1730000000', "RIPPLE 0", "GROUPOVERRIDE 0 0 0", "AUTOXFADE 129", "PANLAW 1", "PANMODE 3", "CURSOR 0", f"SAMPLERATE {sr} 1 0",
         f"TEMPO {(plan['tempo']['bpm'] or 120.0):.8g} {ts[0]} {ts[1]}", "MASTER_VOLUME 1 0 -1 -1 1", "MASTER_NCH 2 2", 'RENDER_FILE "render"', 'RENDER_PATTERN "mix_reaper"',
         "RENDER_FMT 0 2 0", "RENDER_1X 0", f"RENDER_RANGE 1 0 0 2 {int(round(plan['tail_s'] * 1000))}", "RENDER_RESAMPLE 3 0 1", "RENDER_ADDTOPROJ 0", "RENDER_STEMS 0", "RENDER_DITHER 0",
         "<RENDER_CFG", RENDER_CFG_32F, ">"]
    for i, m in enumerate(plan["markers"], 1):
        nm = pp.esc(m["name"])
        if m["end_s"] is None:
            L.append(f'MARKER {i} {m["start_s"]:.6f} "{nm}" 0 0 1 B {_gid(title, "mark", i)} 0')
        else:
            L += [f'MARKER {i} {m["start_s"]:.6f} "{nm}" 1 0 1 B {_gid(title, "mark", i)} 0', f'MARKER {i} {m["end_s"]:.6f} "" 1']
    for e in entries:
        r, ref = e.row, e.kind == "reference"
        flat = neutral and not ref
        color = pp.rgb(*pp.ROLE_RGB.get((r.get("role") if e.kind == "track" else BUS_COLOR.get(e.id)) or "", (110, 110, 110)))
        name = "原整曲（对照，默认静音）" if ref else r["name"]
        mute = ref or (neutral and e.kind == "return") or (not neutral and r.get("mute"))
        L += [f"<TRACK {_gid(title, e.id)}", f'NAME "{pp.esc(name)}"', f"PEAKCOL {color}", "BEAT -1", "AUTOMODE 0",
              f"VOLPAN {1.0 if flat else db2lin(r.get('gain_db', 0.0)):.9g} {0.0 if flat else r.get('pan', 0.0):.6g} -1 -1 1", f"MUTESOLO {int(bool(mute))} 0 0",
              f"IPHASE {int(r.get('polarity') == '-' and not neutral)}", f"ISBUS {e.isbus}", "BUSCOMP 0 0 0 0 0", "SHOWINMIX 1 0.6667 0.5 1 0.5 0 -1 0", "FREEMODE 0", "SEL 0", "REC 0 0 1 0 0 0 0 0",
              "VU 2", "TRACKHEIGHT 0 0 0 0 0 0", f"NCHAN {4 if e.id in side else 2}", "FX 1", f"TRACKID {_gid(title, e.id)}", "PERF 0"]
        for s in plan["sends"]:
            if s["to"] == e.id:
                L.append(f"AUXRECV {pos[s['from']]} {MODES[s['mode']]} {db2lin(s['db']):.9g} {s['pan']:.6g} {int(s['mute'] or neutral)} 0 {int(s['polarity'] == '-')} 0 "
                         f"{2 if s['dest'] == 'sidechain' else 0} -1 0 -1")
                for v in plan["envelopes"]:
                    if v["param"] == "send:" + s["id"]:
                        L += _env_lines("AUXVOLENV", v, neutral)
        L.append("MAINSEND 1 0")
        for v in plan["envelopes"]:
            if v["target"] == e.id and v["param"] in ENV_TAG:
                L += _env_lines(ENV_TAG[v["param"]], v, neutral)
        L += _fx_lines(e, neutral, title)
        if e.kind in ("track", "reference"):
            n, fsr, _ = audio_len(r["file"])
            length = min(n / fsr, song) if ref else n / fsr
            L += ["<ITEM", f"POSITION {r.get('offset_s', 0.0):.9f}", "SNAPOFFS 0", f"LENGTH {length:.9f}", "LOOP 0", "ALLTAKES 0", "FADEIN 0 0 0 0 0 0 0", "FADEOUT 0 0 0 0 0 0 0", "MUTE 0 0",
                  "SEL 0", f"IGUID {_gid(title, e.id, 'item')}", "IID 1", f'NAME "{pp.esc(Path(r["file"]).name)}"', f"VOLPAN 1 0 {1.0 if flat else db2lin(r.get('trim_db', 0.0)):.9g} -1",
                  "SOFFS 0", "PLAYRATE 1 1 0 -1 0 0.0025", "CHANMODE 0", f"GUID {_gid(title, e.id, 'take')}", "<SOURCE WAVE", f'FILE "{(media or {}).get(r["file"], r["file"])}"', ">", ">"]
        L.append(">")
    L.append(">")
    return indent(L)


def indent(lines: list[str]) -> str:
    out, d = [], 0
    for s in lines:
        d -= s == ">"
        out.append("  " * d + s)
        d += s.startswith("<")
    return "\n".join(out) + "\n"


def with_render(text: str, out_dir: Path, pattern: str, tail_s: float, stems: list[int] | None = None) -> str:
    """换掉工程文本里的渲染设置。stems 给轨号时只出这些轨（文件名用 pattern，里面可以有 $track）。"""
    sub = {"RENDER_FILE": f'"{out_dir}"', "RENDER_PATTERN": f'"{pattern}"', "RENDER_RANGE": f"1 0 0 2 {int(round(tail_s * 1000))}", "RENDER_STEMS": "3" if stems else "0", "RENDER_DITHER": "0",
           "RENDER_FMT": "0 2 0"}
    rows, n, seen, i = text.split("\n"), -1, set(), 0
    sel_done = True
    out: list[str] = []
    while i < len(rows):
        s = rows[i]
        t = s.strip()
        pad = s[: len(s) - len(s.lstrip())]
        key = t.split(" ", 1)[0]
        if key in sub and key not in seen and n < 0:
            seen.add(key)
            out.append(f"{pad}{key} {sub[key]}")
        elif t == "<RENDER_CFG" and "cfg" not in seen:
            seen.add("cfg")
            out += [s, f"{pad}  {RENDER_CFG_32F}", f"{pad}>"]
            while rows[i].strip() != ">":
                i += 1
        else:
            if t.startswith("<TRACK"):
                n += 1
                sel_done = False
            elif key == "SEL" and not sel_done:
                sel_done = True
                s = f"{pad}SEL {int(bool(stems) and n in stems)}"
            out.append(s)
        i += 1
    miss = [k for k in list(sub) + ["cfg"] if k not in seen]
    if miss:
        raise SessionError(f"工程里没有这些渲染设置，换不了: {', '.join(miss)}")
    return "\n".join(out)


def rpp_stats(text: str) -> dict:
    """工程文本的结构：括号配平、轨数、文件夹开合、发送指向、包络点数。自测和报告用。"""
    depth = low = fold = 0
    tracks: list[dict] = []
    cur, env = None, None
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("<"):
            depth += 1
            tag = s[1:].split()[0]
            if tag == "TRACK":
                cur, env = {"name": None, "folder_depth": fold, "recv": [], "nchan": 2, "fx": [], "env": {}, "items": 0, "files": [], "mute": False}, None
                tracks.append(cur)
            elif cur is not None and tag in ("VST", "JS"):
                cur["fx"].append(s.split('"')[1] if tag == "VST" else "JS: " + s[4:].rsplit(' ""', 1)[0].strip('"'))
            elif cur is not None and tag in ("VOLENV2", "VOLENV", "MUTEENV", "AUXVOLENV"):
                env = tag
                cur["env"][tag] = 0
            elif cur is not None and tag == "ITEM":
                cur["items"] += 1
        elif s == ">":
            depth -= 1
            low = min(low, depth)
        elif cur is not None:
            k, _, v = s.partition(" ")
            a = v.split()
            if k == "NAME" and cur["name"] is None:
                cur["name"] = v.strip('"')
            elif k == "ISBUS":
                fold += int(a[1])
            elif k == "MUTESOLO":
                cur["mute"] = a[0] == "1"
            elif k == "AUXRECV":
                cur["recv"].append({"src": int(a[0]), "mode": int(a[1]), "vol": float(a[2]), "mute": int(a[4]), "phase": int(a[6]), "dst": int(a[8])})
            elif k == "NCHAN":
                cur["nchan"] = int(v)
            elif k == "PT" and env:
                cur["env"][env] += 1
            elif k == "FILE":
                cur["files"].append(v.strip('"'))
    return {"balanced": depth == 0 and low >= 0, "tracks": tracks, "end_folder_depth": fold}


# ============================================================ REAPER：私有配置、运行、读回
def reaper_exe() -> Path | None:
    import studio_tools as st

    return st.reaper_path()


def reaper_dir() -> Path | None:
    r = reaper_exe()
    return r.parent if r else None


_JSFX_NEEDS = re.compile(r"^[ \t]*(import[ \t]|filename:[ \t]*\d+[ \t]*,)[ \t]*(.+?)[ \t]*$", re.M | re.I)


def _js_outside(path: str) -> bool:
    """js 的 path 是不是指到 Effects 文件夹外面去了：带 .. 的、带盘符的、从根开始的都算。Windows 会把“.. ”这类尾巴上的空格和点去掉，所以只有点和空格的一层也算。"""
    p = str(path).replace("\\", "/")
    return p.startswith("/") or ":" in p or any(c not in ("", ".") and not c.strip(" .") for c in p.split("/"))


def jsfx_extra(path: str) -> dict | None:
    """REAPER 自带的里没有、第二个目录里有的 JSFX：{files: {相对路径: 文件}, missing: [要用但没找到的]}。别的情况返回 None。

    files 包括它 import 的文件（一层层找下去）和同目录的 png。import 先找它自己旁边，再找目录顶上，再在整个目录里找。
    filename 点名的别的数据文件，REAPER 从自己的 Data 文件夹读，这里拷不了，算没找到。只认目录里面的路径，.. 出去的不认。
    """
    import studio_tools as st

    r, root = reaper_dir(), st.extra_dir("jsfx_dir")
    if not root or _js_outside(path) or (r and (r / "Effects" / path).is_file()):
        return None
    root = root.resolve()

    def inside(p: Path) -> Path | None:
        p = p.resolve()
        return p if p.is_file() and root in p.parents else None

    first = inside(root / path)
    if not first:
        return None
    files, missing, todo = {}, [], [first]
    while todo:
        f = todo.pop()
        rel = f.relative_to(root).as_posix()
        if rel in files:
            continue
        files[rel] = f
        if f.suffix.lower() == ".png":
            continue
        for kind, name in _JSFX_NEEDS.findall(f.read_text(encoding="utf-8", errors="replace")):
            name = name.replace("\\", "/")
            if kind.lower().startswith("import"):
                hit = inside(f.parent / name) or inside(root / name) or next((h for q in sorted(root.rglob("*")) if q.as_posix().lower().endswith("/" + name.lower()) and (h := inside(q))), None)
            else:
                hit = inside(f.parent / name) if name.lower().endswith(".png") else None
                if name.lower().endswith(".png") and not hit:
                    continue                                                 # 只是界面图，缺了不影响声音
            if hit:
                todo.append(hit)
            elif name not in missing:
                missing.append(name)
    return {"files": files, "missing": missing}


def running_reapers() -> list[int]:
    """现在开着的 reaper.exe 的进程号（不动它们，只写进报告）。"""
    if sys.platform != "win32":
        return []
    p = subprocess.run(["tasklist", "/FI", "IMAGENAME eq reaper.exe", "/FO", "CSV", "/NH"], capture_output=True)
    return [int(x) for x in re.findall(rb'"reaper\.exe","(\d+)"', p.stdout, re.I)]


# 开窗口、数窗口、超时结束进程，都搬到 quiet_desktop.py
def lua_value(v) -> str:
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(v, dict):
        return "{" + ", ".join(f"[{lua_value(str(k))}] = {lua_value(x)}" for k, x in v.items() if x is not None) + "}"
    return "{" + ", ".join(lua_value(x) for x in v) + "}"


class Reaper:
    """一次性的私有 REAPER：自己的配置目录，用完就删；不读、不改用户的配置，不碰已经开着的 REAPER。"""

    def __init__(self, jsfx=(), vst_path: str | None = None, timeout: float = 300.0):
        self.exe = reaper_exe()
        if not self.exe:
            raise ReaperError("找不到 REAPER（reaper.exe）。装法见 references/local-studio.md，要先经用户同意再装；没有它也能写工程，只是不能读回和渲染。")
        self.timeout = timeout
        self.others = running_reapers()
        self.dir = Path(tempfile.mkdtemp(prefix="suno-session-reaper-"))
        extra = f"vstpath64={vst_path}\n" if vst_path else ""
        (self.dir / "peaks").mkdir()  # 波形缓存写进私有目录；默认会在分轨旁边建 peaks 文件夹
        extra += f"altpeaks=1\naltpeakspath={self.dir / 'peaks'}\nverchk=0\n"  # verchk=0：启动时不联网查新版本
        (self.dir / "reaper.ini").write_text(f"[reaper]\nrenderclosewhendone=4\n{extra}[audioconfig]\nmode=0\ndummy_srate=48000\ndummy_blocksize=512\n", encoding="utf-8")
        for p in sorted(jsfx):  # 私有配置里没有 Effects，用到的 JSFX 要拷进去，不然会静默变直通
            src = self.exe.parent / "Effects" / p
            if src.is_file():
                self._put_effect(src, p)
            for rel, f in ((jsfx_extra(p) or {}).get("files") or {}).items():
                if common.sha256_file(self._put_effect(f, rel)) != common.sha256_file(f):
                    raise ReaperError(f"JSFX 拷进私有配置以后对不上: {rel}")
        self.log: list[dict] = []

    def _put_effect(self, f: Path, rel: str) -> Path:
        """把一个 JSFX 拷进私有配置的 Effects。拷之前再核一次：目标不在 Effects 里面的不拷，私有目录也收掉。"""
        base = (self.dir / "Effects").resolve()
        dst = (base / rel).resolve()
        if _js_outside(rel) or base not in dst.parents:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise ReaperError(f"JSFX 的路径指到私有配置外面去了，没有拷: {rel}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dst)
        return dst

    def __enter__(self):
        return self

    def __exit__(self, *a):
        for _ in range(5):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not self.dir.exists():
                break
            time.sleep(0.3)

    def run(self, args: list, what: str) -> None:
        cmd = [str(self.exe), "-cfgfile", str(self.dir / "reaper.ini"), "-nosplash", "-newinst", "-ignoreerrors", *map(str, args)]
        t0 = time.monotonic()
        import quiet_desktop

        p = quiet_desktop.run(cmd, self.timeout, cwd=self.dir)
        took = {"what": what, "seconds": round(time.monotonic() - t0, 2), "hidden": p["hidden"]}
        if p["timed_out"]:
            self.log.append({**took, "timeout": True, "windows": p["windows"]})
            stuck = "停在窗口: " + "；".join(p["windows"][:4]) if p["windows"] else "没有看到弹窗"
            raise ReaperError(f"REAPER {what}超过 {self.timeout:g} 秒没结束，{stuck}。已经结束自己启动的进程 {p['pid']}。"
                              "常见原因：评估期或许可提示、缺插件的提问、工程太长（加大 --timeout）。")
        self.log.append({**took, "returncode": p["returncode"]})
        if p["returncode"] != 0:
            raise ReaperError(f"REAPER {what}返回 {p['returncode']}")

    def lua(self, job: dict, what: str) -> str:
        out, mark, scr = self.dir / "job.tsv", self.dir / "job.marker", self.dir / "job.lua"
        for f in (out, mark):
            f.unlink(missing_ok=True)
        head = "local JOB = " + lua_value({**job, "out": out.as_posix(), "marker": mark.as_posix()}) + "\n"
        scr.write_text(head + (DATA / "session_job.lua").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        self.run(["-new", scr], what)
        state = mark.read_text(encoding="utf-8", errors="replace") if mark.is_file() else ""
        if state != "OK":
            raise ReaperError(f"REAPER 脚本没跑完（{what}）: {state[:400] or '没有留下标记文件'}")
        return out.read_text(encoding="utf-8", errors="replace")

    def render(self, text: str, target: Path, what: str) -> None:
        f = self.dir / "render.rpp"
        f.write_text(text, encoding="utf-8", newline="\n")
        self.run(["-renderproject", f], what)
        if target and not target.is_file():
            raise ReaperError(f"REAPER 说{what}完了，但没有 {target.name}")


def parse_dump(text: str) -> dict:
    """session_job.lua 写的 TSV → 字典。"""
    d: dict = {"tracks": [], "marks": [], "vst3": []}
    for ln in text.splitlines():
        a = ln.split("\t")
        k, t = a[0], d["tracks"]
        if k == "APP":
            d["version"] = a[1]
        elif k == "PROJ":
            d.update(bpm=float(a[1]), length=float(a[2]), srate=float(a[3]))
        elif k == "MARK":
            d["marks"].append({"region": a[1] == "R", "start_s": float(a[2]), "end_s": float(a[3]), "name": a[4]})
        elif k == "TRACK":
            t.append({"name": a[2], "depth": int(float(a[3])), "nchan": int(float(a[4])), "vol": float(a[5]), "pan": float(a[6]), "mute": float(a[7]) > 0.5, "phase": float(a[8]) > 0.5,
                      "items": [], "recv": [], "env": [], "fx": []})
        elif k == "ITEM":
            t[int(a[1])]["items"].append({"pos": float(a[2]), "len": float(a[3]), "vol": float(a[4]), "source_len": float(a[5])})
        elif k == "RECV":
            t[int(a[1])]["recv"].append({"src": int(float(a[2])), "vol": float(a[3]), "mode": int(float(a[4])), "dst": int(float(a[5])), "phase": float(a[6]) > 0.5, "mute": float(a[7]) > 0.5})
        elif k == "ENV":
            pts = [(float(x), float(y), int(z)) for x, y, z in (q.split(":") for q in a[7].split())]
            t[int(a[1])]["env"].append({"kind": a[2], "name": a[3], "n": int(a[4]), "active": a[5] == "1", "scaling": int(float(a[6])), "points": pts})
        elif k == "FX":
            t[int(a[1])]["fx"].append({"name": a[3], "nparams": int(a[4]), "enabled": a[5] == "1", "p": {}})
        elif k == "P":
            t[int(a[1])]["fx"][int(a[2])]["p"][int(a[3])] = (a[4], a[5], float(a[6]))
        elif k in ("VST3", "VST3P"):
            d["vst3"].append(a)
    return d


def shown_number(text: str) -> float | None:
    t = text.replace("+", "").strip().lower()
    if t.startswith("-inf"):
        return NEG_INF_DB
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group(0)) if m else None


def compare_node(n: Node, got: dict) -> tuple[list[dict], list[str]]:
    """一个效果器：想要的参数和读到的比，原始值和显示文字都要对上。返回 (每个参数一行, 问题)。"""
    np_ = got["nparams"]
    wet = got["p"].get(np_ - 2, ("", "", 0.0))
    if np_ < 3 or wet[1] == "":  # 插件没加载时 REAPER 只给三个外层参数，显示文字是空的
        return [], [f"{n.plug} 没有加载，渲染时会变成直通"]
    rows, bad = [], []
    for x in n.api_expect if n.route == "api" and n.api_expect is not None else n.expect:
        v = got["p"].get(x.idx)
        if v is None or x.idx >= np_ - 3:
            bad.append(f"{n.plug} 没有第 {x.idx} 号参数（{x.label}）")
            continue
        name, text, raw = v
        num = shown_number(text) if x.phys is not None else None
        ok = x.raw is None or abs(raw - x.raw) <= max(2e-4, x.rtol * abs(x.raw))
        if x.phys is not None and num is not None and not (x.phys <= -100 and num <= -100):
            ok = ok and abs(num - x.phys) <= x.tol + (5e-3 * abs(x.phys) if x.unit in ("Hz", "ms") else 0.0)
        rows.append({"param": x.label, "reaper_name": name, "want": None if x.phys is None else round(x.phys, 4), "unit": x.unit, "shown": text,
                     "error": None if x.phys is None or num is None or x.phys <= -100 else round(num - x.phys, 4), "want_raw": None if x.raw is None else round(x.raw, 7), "raw": raw, "ok": ok})
        if not ok:
            bad.append(f"{n.plug} 的 {x.label}: 想要 {f'{x.phys:g} {x.unit}' if x.phys is not None else f'原始值 {x.raw:g}'}，读到 {text}（原始值 {raw:g}）")
    ok = abs(wet[2] - n.wet) <= 2e-3
    rows.append({"param": "效果器干湿", "reaper_name": "Wet", "want": round(n.wet * 100, 1), "unit": "%", "shown": wet[1], "want_raw": round(n.wet, 6), "raw": wet[2], "ok": ok})
    if not ok:
        bad.append(f"{n.plug} 的干湿比: 想要 {n.wet:.3f}，读到 {wet[2]:g}")
    if got["enabled"] == n.bypass:
        bad.append(f"{n.plug} 的旁通状态不对")
    return rows, bad


def compare_dump(plan: dict, entries: list[Entry], d: dict) -> tuple[list[dict], list[str], set]:
    """整个工程：轨、文件夹、发送、包络、标记、效果器参数。返回 (参数表, 问题, 参数不对的效果器)。"""
    rows, bad, broken = [], [], set()
    if len(d["tracks"]) != len(entries):
        return rows, [f"REAPER 里有 {len(d['tracks'])} 条轨，计划是 {len(entries)} 条"], broken
    pos = {e.id: i for i, e in enumerate(entries)}
    if plan["tempo"]["bpm"] and abs(d["bpm"] - plan["tempo"]["bpm"]) > 0.01:
        bad.append(f"速度读到 {d['bpm']:g}，计划 {plan['tempo']['bpm']:g}")
    by_t = lambda m: m["start_s"]  # noqa: E731
    if len(d["marks"]) != len(plan["markers"]) or any(m["name"] != pp.esc(g["name"]) or abs(m["start_s"] - g["start_s"]) > 1e-3 or m["region"] != (g["end_s"] is not None)
                                                      for m, g in zip(sorted(d["marks"], key=by_t), sorted(plan["markers"], key=by_t))):
        bad.append(f"段落标记对不上：读到 {len(d['marks'])} 个，计划 {len(plan['markers'])} 个")
    for i, (e, g) in enumerate(zip(entries, d["tracks"])):
        vol = db2lin(e.row.get("gain_db", 0.0))
        if g["depth"] != e.depth:
            bad.append(f"{e.id} 的文件夹层数读到 {g['depth']}，应为 {e.depth}")
        if abs(g["vol"] - vol) > 1e-4 * max(1.0, vol):
            bad.append(f"{e.id} 的推子读到 {lin2db(g['vol']):.2f} dB，应为 {lin2db(vol):.2f} dB")
        if e.kind in ("track", "reference") and (not g["items"] or g["items"][0]["source_len"] <= 0):
            bad.append(f"{e.id} 的音频在 REAPER 里打不开")
        want = [(pos[s["from"]], round(db2lin(s["db"]), 4), MODES[s["mode"]], 2 if s["dest"] == "sidechain" else 0, s["polarity"] == "-", s["mute"]) for s in plan["sends"] if s["to"] == e.id]
        seen = [(q["src"], round(q["vol"], 4), q["mode"], q["dst"], q["phase"], q["mute"]) for q in g["recv"]]
        if len(want) != len(seen) or any(a[0] != b[0] or abs(a[1] - b[1]) > 2e-4 or a[2:] != b[2:] for a, b in zip(want, seen)):
            bad.append(f"{e.id} 收到的发送对不上：计划 {want}，读到 {seen}")
        for v in (v for v in plan["envelopes"] if v["target"] == e.id):
            pts = [(q["t"], (1.0 - (q["v"] >= 0.5)) if v["param"] == "mute" else db2lin(q["v"])) for q in v["points"]]
            hit = any(w["n"] == len(pts) and all(abs(a[0] - b[0]) < 1e-3 and abs(b[1] - a[1]) < 2e-3 * max(1.0, a[1]) for a, b in zip(pts, w["points"])) for w in g["env"])
            if not hit:
                bad.append(f"{e.id} 的包络 {v['param']} 对不上：计划 {len(pts)} 个点，读到 {[(w['name'], w['n'], w['points'][:2]) for w in g['env'] if w['n']]}")
        if len(g["fx"]) != len(e.nodes):
            bad.append(f"{e.id} 有 {len(g['fx'])} 个效果器，应为 {len(e.nodes)} 个")
            continue
        for k, (n, q) in enumerate(zip(e.nodes, g["fx"])):
            rr, bb = compare_node(n, q)
            rows += [{"track": e.id, "fx": k + 1, "plugin": n.plug, "from": n.fx, "route": n.route, **x} for x in rr]
            if bb:
                broken.add((i, k))
                bad += [f"{e.id} 第 {k + 1} 个效果: {b}" for b in bb]
    bad += [f"{a[3]} 加不进来（没扫描到这个 VST3）" for a in d["vst3"] if a[0] == "VST3" and float(a[4]) < 0]
    bad += [f"VST3 的参数 {a[3]} 设不了: {a[6]}" for a in d["vst3"] if a[0] == "VST3P" and a[5] == "0"]
    for a in (a for a in d["vst3"] if a[0] == "VST3P" and a[5] == "1" and a[7]):  # 超出插件的范围时只能停在最近的值上，要说出来
        want, got = float(a[4]), float(a[7])
        if abs(got - want) > max(0.05 * abs(want), 0.05):
            bad.append(f"VST3 的参数 {a[3]} 想要 {want:g}，插件最接近只能到 {a[6].strip()}")
    return rows, bad, broken


def api_job(entries: list[Entry]) -> dict:
    """走 ReaScript 的效果器要设的参数。"""
    sets, v3 = [], []
    for i, e in enumerate(entries):
        for k, n in enumerate(e.nodes):
            if n.kind == "vst3":
                v3.append({"t": i, "pos": k, "name": n.plug, "params": n.params3})
            elif n.route == "api":
                sets.append({"t": i, "f": k, "cfg": n.api_cfg, "p": [[x.idx, x.raw] for x in (n.api_expect if n.api_expect is not None else n.expect) if x.raw is not None]})
    return {"set": sets, "vst3": v3}


def jsfx_used(entries: list[Entry]) -> set[str]:
    return {n.path for e in entries for n in e.nodes if n.kind == "js"}


def vst3_folder(entries: list[Entry]) -> str | None:
    if not any(n.kind == "vst3" for e in entries for n in e.nodes):
        return None
    import studio_tools as st

    t = st.tool("vst3_dir")
    return str(t) if t and Path(str(t)).is_dir() else None


def fx_blocks(text: str) -> list[list[list[str]]]:
    """REAPER 存的工程里，每条轨每个效果器的状态块（从 <VST / <JS 那行到收尾的 >）。"""
    out: list[list[list[str]]] = []
    cur, depth = None, 0
    for raw in text.splitlines():
        s = raw.strip()
        if cur is not None:
            cur.append(s)
            depth += s.startswith("<") - (s == ">")
            if depth == 0:
                out[-1].append(cur)
                cur = None
        elif s.startswith("<TRACK"):
            out.append([])
        elif out and s.startswith(("<VST ", "<JS ")):
            cur, depth = [s], 1
    return out


def realize(plan: dict, entries: list[Entry], text: str, media: dict | None, rpp: Path, *, route: str = "chunk", timeout: float = 300.0) -> tuple[str, dict]:
    """在私有 REAPER 里打开、读回；状态块不对的改走 ReaScript 再读一次。返回 (最终的工程文本, 读回结果)。"""
    info: dict = {"route": route, "retried": [], "api_unreachable": []}
    if route == "api":
        for e in entries:
            for n in e.nodes:
                if n.kind == "vst" and n.api_ok:
                    n.route = "api"
                elif n.kind == "vst":
                    info["api_unreachable"].append(f"{e.id} 的 {n.plug}: {n.api_why}")
        text = build_rpp(plan, entries, media=media)
    tmp, saved = rpp.with_name(f"_{rpp.stem}_job.rpp"), rpp.with_name(f"_{rpp.stem}_saved.rpp")  # 放在工程旁边，相对路径才对得上
    with Reaper(jsfx_used(entries), vst3_folder(entries), timeout) as r:
        info["other_reapers_running"] = r.others
        try:
            for attempt in (1, 2):
                tmp.write_text(text, encoding="utf-8", newline="\n")
                job = api_job(entries)
                need = bool(job["set"] or job["vst3"])
                saved.unlink(missing_ok=True)
                d = parse_dump(r.lua({"project": tmp.as_posix(), **job, "save": saved.as_posix() if need else None}, "打开工程并读回参数"))
                if need:
                    if not saved.is_file():
                        raise ReaperError("REAPER 没有把设好参数的工程存下来")
                    # 只取那几个效果器的状态块，工程的其他部分仍用自己写的：REAPER 存的会改音频路径和渲染设置的写法
                    blocks = fx_blocks(saved.read_text(encoding="utf-8", errors="replace"))
                    for i, e in enumerate(entries):
                        for k, n in enumerate(e.nodes):
                            if n.route == "api" and i < len(blocks) and k < len(blocks[i]):
                                n.raw = blocks[i][k]
                    added, text = d["vst3"], build_rpp(plan, entries, media=media)
                    tmp.write_text(text, encoding="utf-8", newline="\n")
                    d = parse_dump(r.lua({"project": tmp.as_posix()}, "再打开取回状态块的工程核对"))
                    d["vst3"] = added
                rows, bad, broken = compare_dump(plan, entries, d)
                fix = [(i, k) for i, k in sorted(broken) if entries[i].nodes[k].route == "chunk" and entries[i].nodes[k].api_ok and entries[i].nodes[k].kind == "vst"]
                if attempt == 2 or not fix:
                    break
                info["chunk_problems"] = bad
                for i, k in fix:
                    entries[i].nodes[k].route = "api"
                    info["retried"].append(f"{entries[i].id} 第 {k + 1} 个 {entries[i].nodes[k].plug}")
                text = build_rpp(plan, entries, media=media)
        finally:
            for f in rpp.parent.glob(f"_{rpp.stem}_*.rpp*"):
                f.unlink(missing_ok=True)
        rel = [abs(x["raw"] - x["want_raw"]) / abs(x["want_raw"]) for x in rows if x["want_raw"]]
        info.update(ok=not bad, problems=bad, max_raw_error_pct=round(100.0 * max(rel, default=0.0), 4), params=len(rows), params_ok=sum(x["ok"] for x in rows), reaper_version=d.get("version"), rows=rows, runs=r.log, tracks=len(d["tracks"]),
                    fx=sum(len(t["fx"]) for t in d["tracks"]))
    return text, info


# ============================================================ 渲染和核对
def render_jobs(plan: dict, entries: list[Entry], text: str, neutral: str | None, out: Path, *, mix: bool, groups: bool, timeout: float) -> dict:
    """无界面渲染。返回 {mix, groups, bypass, runs}，都是 32-bit float。"""
    res: dict = {}
    out.mkdir(parents=True, exist_ok=True)
    with Reaper(jsfx_used(entries), vst3_folder(entries), timeout) as r:
        for key, txt, fname, what in (("mix", text if mix else None, "mix_32f.wav", "渲染混音"), ("bypass", neutral, "bypass_32f.wav", "渲染全旁通核对")):
            if txt is not None:
                f = out / fname
                f.unlink(missing_ok=True)
                r.render(with_render(txt, out, f.stem, plan["tail_s"]), f, what)
                res[key] = f
        if groups:
            order = [i for i, e in enumerate(entries) if e.kind == "return" or (e.kind == "bus" and e.id != "mix")]
            tmp, g = r.dir / "groups", out / "groups"
            tmp.mkdir()
            g.mkdir(exist_ok=True)
            names = {i: f"grp{i:03d}" for i in order}  # 轨名里的字符会被 $track 改掉，先换成编号
            r.render(with_render(rename_tracks(text, names), tmp, "$track", plan["tail_s"], order), tmp / (names[order[0]] + ".wav"), "渲染各总线")
            res["groups"] = {}
            for i in order:
                src = tmp / (names[i] + ".wav")
                if not src.is_file():
                    raise ReaperError(f"没有渲染出总线 {entries[i].id}")
                shutil.move(src, g / f"{entries[i].id}_32f.wav")
                res["groups"][entries[i].id] = g / f"{entries[i].id}_32f.wav"
        res["runs"] = r.log
    return res


def rename_tracks(text: str, names: dict[int, str]) -> str:
    rows, n, want = text.split("\n"), -1, False
    for i, s in enumerate(rows):
        t = s.strip()
        if t.startswith("<TRACK"):
            n, want = n + 1, True
        elif want and t.startswith("NAME "):
            want = False
            if n in names:
                rows[i] = s[: len(s) - len(s.lstrip())] + f'NAME "{names[n]}"'
    return "\n".join(rows)


def straight_sum(plan: dict, *, gains: bool = False) -> np.ndarray:
    """分轨直接相加（float64，双声道）。gains=True 时带上推子和裁剪增益。"""
    import soundfile as sf

    sr = plan["sample_rate"]
    y = np.zeros((max(int(round(t["offset_s"] * sr)) + audio_len(t["file"])[0] for t in plan["tracks"]), 2))
    for t in plan["tracks"]:
        x, _ = sf.read(t["file"], dtype="float64", always_2d=True)
        x = np.repeat(x, 2, 1) if x.shape[1] == 1 else x[:, :2]
        o = int(round(t["offset_s"] * sr))
        y[o:o + len(x)] += x * (db2lin(t["gain_db"] + t["trim_db"]) if gains else 1.0)
    return y


def peak_db(x: np.ndarray) -> float:
    return lin2db(float(np.max(np.abs(x)))) if x.size else NEG_INF_DB


def rms_db(x: np.ndarray) -> float:
    return lin2db(float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))) if x.size else NEG_INF_DB


def _r2(v: float | None) -> float | None:
    return None if v is None else round(v, 2)


def check_bypass(plan: dict, f: Path) -> dict:
    """全旁通的渲染和分轨直接相加的差。目标 −80 dBFS 以下。"""
    import soundfile as sf

    ref = straight_sum(plan)
    y, sr = sf.read(str(f), dtype="float64", always_2d=True)
    n = min(len(ref), len(y))
    d = y[:n] - ref[:n]
    out = {"file": str(f), "sample_rate": sr, "frames": len(y), "sum_frames": len(ref), "residual_peak_dbfs": round(peak_db(d), 1), "residual_rms_dbfs": round(rms_db(d), 1),
           "sum_peak_dbfs": round(peak_db(ref), 2), "tail_peak_dbfs": round(peak_db(y[n:]), 1), "target_db": -80.0}
    out["ok"] = bool(sr == plan["sample_rate"] and len(y) >= len(ref) and out["residual_peak_dbfs"] <= -80.0 and out["tail_peak_dbfs"] <= -80.0)
    return out


def check_mix(plan: dict, entries: list[Entry], f: Path) -> dict:
    """渲染结果的核对：采样率、时长、有没有声音、峰值、和不加效果的相加比有没有变化。"""
    import fx_core
    import soundfile as sf
    from post_measure import lufs_i

    y, sr = sf.read(str(f), dtype="float64", always_2d=True)
    base = straight_sum(plan, gains=True)
    want = len(base)
    n = min(want, len(y))
    diff = rms_db(y[:n] - base[:n]) - rms_db(base[:n])
    out = {"file": str(f), "subtype": sf.info(str(f)).subtype, "sample_rate": sr, "seconds": round(len(y) / sr, 3), "song_seconds": round(want / sr, 3), "peak_dbfs": round(peak_db(y), 2),
           "true_peak_dbtp": round(float(fx_core.true_peak_db(y, sr)), 2), "lufs_i": _r2(lufs_i(y, sr)), "sum_lufs_i": _r2(lufs_i(base, sr)), "change_vs_sum_db": round(diff, 1)}
    prob = []
    if sr != plan["sample_rate"]:
        prob.append(f"采样率 {sr}，应为 {plan['sample_rate']}")
    if not want <= len(y) <= want + int((plan["tail_s"] + 0.2) * sr):
        prob.append(f"时长 {len(y) / sr:.3f} s，应在 {want / sr:.3f} 到 {want / sr + plan['tail_s'] + 0.2:.3f} s 之间")
    if out["peak_dbfs"] < -60:
        prob.append("渲染结果没有声音")
    if diff < -60 and (any(not q.bypass for e in entries for q in e.nodes) or plan["returns"]):
        prob.append("和不加效果的相加几乎一样，效果器多半没有起作用")
    if out["peak_dbfs"] > 0:
        out["note"] = "采样峰值超过 0 dBFS：32-bit float 里没有丢，转 24-bit 前要先降增益"
    out.update(ok=not prob, problems=prob)
    return out


def check_groups(plan: dict, files: dict, mix: Path | None) -> dict:
    """每条总线的峰值和响度；顶层总线相加应当等于混音（混音总线没有效果、推子 0 dB 时）。"""
    import soundfile as sf
    from post_measure import lufs_i

    out: dict = {"files": {}}
    direct = {b["id"]: [t for t in plan["tracks"] if t["bus"] == b["id"]] for b in plan["buses"] if not any(q["bus"] == b["id"] for q in plan["returns"])}
    top = {b["id"] for b in plan["buses"] if b["parent"] == "mix"} | {r["id"] for r in plan["returns"] if r["bus"] == "mix"}
    total = None
    for k, f in files.items():
        y, sr = sf.read(str(f), dtype="float64", always_2d=True)
        row = out["files"][k] = {"file": str(f), "peak_dbfs": round(peak_db(y), 2), "lufs_i": _r2(lufs_i(y, sr))}
        if direct.get(k):  # 这条总线上的原始分轨按同样的余量相加，看处理让它响了还是轻了
            before = lufs_i(straight_sum({**plan, "tracks": direct[k]}), sr)
            row["raw_lufs_i"] = _r2(before)
        if k in top:
            total = y if total is None else total + y
    moved = {k: v["lufs_i"] - v["raw_lufs_i"] for k, v in out["files"].items() if v.get("raw_lufs_i") is not None and v["lufs_i"] is not None}
    if moved:
        mid = float(np.median(list(moved.values())))
        for k, v in moved.items():
            out["files"][k]["balance_change_lu"] = _r2(v - mid)
        out["balance_reference_db"] = _r2(mid)
    mb = plan["mixbus"]
    if mix and total is not None and not mb["fx"] and not mb["mute"] and mb["gain_db"] == 0 == mb["pan"] and not any(t["bus"] == "mix" for t in plan["tracks"]) \
            and not any(e["target"] == "mix" for e in plan["envelopes"]):
        y, _ = sf.read(str(mix), dtype="float64", always_2d=True)
        out["sum_vs_mix_residual_dbfs"] = round(peak_db(y[: len(total)] - total[: len(y)]), 1)
    return out


COMPARE_KEYS = ("lufs_i", "lra_lu", "true_peak_dbtp", "plr_db", "crest_db", "spectral_tilt_db_oct", "band_sub_db", "band_bass_db", "band_low_mid_db", "band_mid_db", "band_upper_mid_db", "band_presence_db",
                "band_high_db", "band_air_db", "width_db", "stereo_corr", "mono_fold_loss_db", "transient_index_db")


def compare_original(ref: Path, mix: Path, workers: int = 2) -> dict:
    """和原整曲并排测：响度、峰值、频段、立体声。只给数，不评好坏；重混永远和原整曲并排，不替换它。"""
    from concurrent.futures import ThreadPoolExecutor

    import post_measure as pm

    x, sr = common.read_audio(ref)
    y, sr2 = common.read_audio(mix)
    if sr != sr2:
        return {"skipped": f"原整曲 {sr} Hz，渲染 {sr2} Hz，采样率不同，没有比"}
    with ThreadPoolExecutor(max(1, min(workers, 2))) as ex:
        a, b = ex.map(lambda z: pm.measure_track(z, sr, role=None)["metrics"], (x, y))
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    return {"original": str(ref), "session": str(mix),
            "metrics": {k: {"original": a.get(k), "session": b.get(k), "change": round(b[k] - a[k], 2) if num(a.get(k)) and num(b.get(k)) else None} for k in COMPARE_KEYS}}


def to_24(f: Path) -> dict:
    """32-bit float → 24-bit PCM，用本机的抖动（REAPER 7.83–7.85 自己的抖动有缺陷）。峰值到 0 dBFS 就不转。"""
    import fx_core
    import soundfile as sf

    y, sr = sf.read(str(f), dtype="float64", always_2d=True)
    if peak_db(y) >= -0.01:
        return {"bits24": None, "bits24_why": f"峰值 {peak_db(y):.2f} dBFS，转 24-bit 会削波：先把混音总线降下来"}
    q = fx_core.quantize_dither(y, 24)
    q = q[0] if isinstance(q, tuple) else q
    dst = f.with_name("mix_24.wav")
    sf.write(str(dst), q, sr, subtype="PCM_24")
    z, _ = sf.read(str(dst), dtype="float64", always_2d=True)
    return {"bits24": str(dst), "bits24_residual_dbfs": round(peak_db(z - y), 1)}


# ============================================================ 默认计划
def load_defaults(family: str | None) -> dict:
    import yaml

    raw = yaml.safe_load((DATA / "default-plan.yaml").read_text(encoding="utf-8"))
    fam, fams = family or "default", raw.pop("families")
    if fam not in fams:
        raise SessionError(f"没有这个族: {fam}（能用 {', '.join(sorted(fams))}）")
    for key, val in (fams[fam] or {}).items():
        _override(raw, key, val)
    raw["family"] = fam
    return raw


def _override(raw: dict, key: str, val) -> None:
    """“部分.名字.参数” 或 “部分.名字.效果.参数” 的写法；找不到就报错，免得写错名字没人发现。"""
    parts, cur = key.split("."), raw
    for i, p in enumerate(parts[:-1]):
        nxt = cur.get(p) if isinstance(cur, dict) else None
        pool = cur if isinstance(cur, list) else cur.get("fx") if isinstance(cur, dict) else None
        if nxt is None and isinstance(pool, list):
            nxt = next((s for s in pool if s.get("id") == p or s.get("fx") == p), None)
        if nxt is None:
            raise SessionError(f"default-plan.yaml 的族设置写错了: {key}（在 {'.'.join(parts[:i + 1])} 处找不到）")
        cur = nxt
    if not isinstance(cur, dict) or parts[-1] not in cur:
        raise SessionError(f"default-plan.yaml 的族设置写错了: {key} 没有这一项")
    cur[parts[-1]] = val


def active_level(x: np.ndarray, sr: int, rms_ms: float, pct: float) -> float | None:
    """有声部分的 RMS 电平百分位（dBFS），给压缩阈值用。"""
    from fx_core import _level_db

    lv = np.asarray(_level_db(x, sr, "rms", rms_ms))[:: max(1, sr // 1000)]
    top = float(np.percentile(lv, 99))
    return None if top < -70 else float(np.percentile(lv[lv > top - 30.0], pct))


def _band(x: np.ndarray, sr: int, lo: float = 0.0, hi: float = 0.0) -> np.ndarray:
    from fx_core import pass_sos
    from scipy.signal import sosfilt

    if lo > 0:
        x = sosfilt(pass_sos("hpf", lo, 12, sr), x, axis=0)
    if 0 < hi < 0.49 * sr:
        x = sosfilt(pass_sos("lpf", hi, 12, sr), x, axis=0)
    return x


class Planner:
    """按测量把 default-plan.yaml 变成一份 session-plan。"""

    def __init__(self, src: dict, cfg: dict, log=lambda s: None):
        self.src, self.cfg, self.log = src, cfg, log
        self.sr = src["sample_rate"]
        self.audio: dict[str, np.ndarray] = {}
        self.notes: list[str] = list(src.get("notes") or [])
        self.rules: set[str] = set()
        self.measured: dict = {}

    def when(self, w: dict | None, m: dict) -> bool:
        if not w:
            return True
        if "rule" in w:
            return w["rule"] in self.rules
        if "not_rule" in w:
            return w["not_rule"] not in self.rules
        v = m.get(w["metric"])
        return v is not None and (v > w["value"] if w["op"] == ">" else v < w["value"])

    def chain(self, steps: list, x: np.ndarray, m: dict, where: str) -> tuple[list[dict], np.ndarray]:
        """逐步决定：条件不满足的跳过；阈值按电平算；补偿按本机效果器试跑的响度差算。返回 (效果, 处理后的信号)。"""
        import fx_base
        import fx_registry
        from post_measure import lufs_i

        out = []
        for s in steps:
            s = dict(s)
            w = s.pop("when", None)
            if not self.when(w, m):
                self.notes.append(f"{where}: 没加 {s['fx']}，测量没到触发条件（{w.get('metric') or w.get('rule') or w.get('not_rule')}）")
                continue
            gr, make = s.pop("target_gr_db", None), s.pop("makeup", None)
            if gr is not None:
                if gr <= 0:
                    continue
                ess = s["fx"] == "deesser"
                lv = active_level(_band(x, self.sr, s["freq_lo"]) if ess else x, self.sr, s.get("rms_ms", 5.0), 97 if ess else self.cfg["level_percentile"])
                if lv is None:
                    self.notes.append(f"{where}: 电平太低，没加 {s['fx']}")
                    continue
                s["threshold_db"] = round(max(-60.0, min(0.0, lv - gr / (1.0 - 1.0 / s["ratio"]))), 1)
            if s["fx"] == "hpf":
                s = self.gentle_hpf(s, x, where)
                if s is None:
                    continue
            y, _ = fx_base.run(fx_registry.get(s["fx"]), x, self.sr, {k: v for k, v in s.items() if k != "fx"}, {"bpm": self.src["bpm"]})
            if make == "match":
                a, b = lufs_i(x, self.sr), lufs_i(y, self.sr)
                if a is not None and b is not None:
                    s["makeup_db"] = round(max(0.0, min(6.0, a - b)), 1)
                    y = y * db2lin(s["makeup_db"])
            x = y
            out.append(s)
        return out, x

    def gentle_hpf(self, s: dict, x: np.ndarray, where: str) -> dict | None:
        """高通只该切掉没用的低频：切完响度掉得超过 hpf_max_loss_lu，就说明切到了真东西，往下降频率。"""
        from post_measure import lufs_i

        a, f0 = lufs_i(x, self.sr), s["freq_hz"]
        for k in (1.0, 0.75, 0.5, 0.35):
            f = f0 * k
            b = lufs_i(_band(x, self.sr, f), self.sr) if a is not None and f >= 20 else a
            if f < 20:
                break
            if a is None or (b is not None and a - b <= self.cfg["hpf_max_loss_lu"]):
                if k < 1.0:
                    self.notes.append(f"{where}: 高通从 {f0:g} Hz 降到 {f:g} Hz，原来的频率会切掉超过 {self.cfg['hpf_max_loss_lu']} LU 的响度")
                return {**s, "freq_hz": round(f, 1)}
        self.notes.append(f"{where}: 没加高通，这条轨的低频是主要内容")
        return None

    def build(self) -> dict:
        import post_measure as pm

        c, sr, rows = self.cfg, self.sr, self.src["stems"]
        for t in rows:
            x, fsr = common.read_audio(Path(t["file"]))
            if fsr != sr:
                raise SessionError(f"{Path(t['file']).name} 是 {fsr} Hz，别的分轨是 {sr} Hz：先统一采样率")
            self.audio[t["id"]] = (np.repeat(x, 2, 1) if x.shape[1] == 1 else x[:, :2]).astype(np.float64)
        n = max(len(x) for x in self.audio.values())
        total = np.zeros((n, 2))
        for x in self.audio.values():
            total[: len(x)] += x
        pk = peak_db(total)
        trim = round(min(0.0, c["headroom_dbfs"] - pk), 1)
        self.notes.append(f"分轨直接相加的采样峰值 {pk:.1f} dBFS" + (f"，每条轨的推子都降 {-trim:.1f} dB" if trim else "，不用降"))
        self.measured["sum_peak_dbfs"] = round(pk, 2)
        lead = next((t["id"] for t in rows if t["role"] == "lead_vocals"), None)
        lead_m: dict = {}
        if lead:
            self.log("测量主唱…")
            res = pm.measure_track(self.audio[lead], sr, role="lead_vocals")
            lead_m = res["metrics"]
            self.rules = {f["id"] for f in pm.evaluate(res, pm.load_targets(c["family"])) if f.get("id")}
            self.measured["lead"] = {k: lead_m.get(k) for k in ("lufs_i", "lra_lu", "momentary_spread_lu", "crest_db", "reverb_tail_s", "reverb_level_db", "ess_to_vowel_db", "band_low_mid_db",
                                                                "spectral_tilt_db_oct")}
            self.measured["lead_rules"] = sorted(self.rules)
        plan: dict = {"schema": PLAN_SCHEMA, "title": self.src["title"], "family": c["family"], "source": self.src["source"], "sample_rate": sr,
                      "tempo": {"bpm": self.src["bpm"], "time_sig": [4, 4]}, "tail_s": c["tail_s"], "tracks": [], "buses": [], "mixbus": {"fx": c["bus_fx"].get("mix", [])}, "returns": [], "sends": [],
                      "envelopes": [], "markers": self.src["markers"]}
        if self.src.get("reference"):
            plan["reference"] = {"file": self.src["reference"]}
        role_bus = {r: b["id"] for b in c["buses"] for r in b["roles"]}
        sums: dict[str, np.ndarray] = {}
        for t in rows:
            self.log(f"算 {t['id']} 的效果链…")
            x, bus = self.audio[t["id"]], role_bus.get(t["role"], self.cfg["sections"]["bus"])
            if t["id"] == lead:
                x = self.ride(plan, t["id"], x)
            fx, y = self.chain(c["tracks"].get(t["role"], []), x, lead_m if t["id"] == lead else {}, t["id"])
            a, b = pm.lufs_i(self.audio[t["id"]], sr), pm.lufs_i(y, sr)
            back = 0.0 if a is None or b is None else round(max(-3.0, min(3.0, a - b)), 1)  # 处理前后一样响，不悄悄改轨之间的比例
            if abs(back) >= 0.3:
                self.notes.append(f"{t['id']}: 处理后响度变了 {-back:+.1f} LU，推子补 {back:+.1f} dB")
            plan["tracks"].append({"id": t["id"], "role": t["role"], "name": t["name"], "file": t["file"], "bus": bus, "gain_db": round(trim + back, 1), "fx": fx})
            z = sums.setdefault(bus, np.zeros((n, 2)))
            z[: len(y)] += y * db2lin(trim + back)
        used = set(sums)
        rets = {k: v for k, v in c["returns"].items() if any(s["to"] == k and s["from"] in used for s in c["sends"])}
        for b in c["buses"]:
            if b["id"] in used:
                fx, sums[b["id"]] = self.chain(c["bus_fx"].get(b["id"], []), sums[b["id"]], {}, "总线 " + b["id"])
            elif not any(r["bus"] == b["id"] for r in rets.values()):
                continue
            else:
                fx = []
            plan["buses"].append({"id": b["id"], "name": b["name"], "parent": b["parent"], "gain_db": 0.0, "fx": fx})
        self.sidechains(plan, sums)
        self.returns(plan, rets, lead_m, used)
        self.section_moves(plan, sums)
        plan["notes"] = self.notes
        return plan

    def ride(self, plan: dict, tid: str, x: np.ndarray) -> np.ndarray:
        r = self.cfg["rides"]
        if not any(self.when(w, {}) for w in r["when_any"]):
            self.notes.append("主唱句间响度差没到触发条件，没画骑行")
            return x
        from fx_core import vocal_ride_curve

        t, g, st = vocal_ride_curve(x, self.sr, **{k: r[k] for k in ("range_up_db", "range_down_db", "speed_db_s", "window_ms")})
        pts = [(round(a, 4), round(b, 2)) for a, b in thin(t, g, r["tolerance_db"])]
        plan["envelopes"].append({"target": tid, "param": "volume_prefx", "points": [{"t": a, "db": b} for a, b in pts]})
        self.notes.append(f"主唱骑行 {len(pts)} 个点，最多 +{st['max_up_db']} / -{st['max_down_db']} dB，句间响度散布 {st.get('spread_before_db')} → {st.get('spread_after_db')} dB")
        self.measured["ride"] = st
        ga = np.interp(np.arange(len(x)) / self.sr, [p[0] for p in pts], [p[1] for p in pts])
        return x * (10.0 ** (ga / 20.0))[:, None]

    def sidechains(self, plan: dict, sums: dict) -> None:
        for s in self.cfg["sidechains"]:
            if s["depth_db"] <= 0 or s["from"] not in sums or s["to"] not in sums:
                continue
            lv = active_level(_band(sums[s["from"]], self.sr, s.get("key_lo_hz", 0), s.get("key_hi_hz", 0)), self.sr, 5.0, self.cfg["level_percentile"])
            if lv is None:
                self.notes.append(f"{s['id']}: 键控信号太小，没接侧链")
                continue
            thr = lv + 3.0 - s["target_gr_db"] / (1.0 - 1.0 / s["ratio"])  # ducker 的阈值按峰值算，正弦的峰值比 RMS 高 3 dB
            step = {"fx": "ducker", "threshold_db": round(max(-60.0, min(0.0, thr)), 1), "ratio": s["ratio"], "range_db": s["depth_db"], "attack_ms": s["attack_ms"], "release_ms": s["release_ms"],
                    "lookahead_ms": 0, **{k: s[k] for k in ("key_lo_hz", "key_hi_hz") if s.get(k)}}
            next(b for b in plan["buses"] if b["id"] == s["to"])["fx"].append(step)
            plan["sends"].append({"id": s["id"], "from": s["from"], "to": s["to"], "db": 0.0, "mode": "pre-fader", "dest": "sidechain"})

    def returns(self, plan: dict, rets: dict, lead_m: dict, used: set) -> None:
        shift: dict[str, float] = {}
        for rid, r in rets.items():
            fx, alt = [dict(s) for s in r["fx"]], r.get("dry_alt")
            for s in fx:
                if s["fx"] == "reverb" and alt and self.when(alt["when"], lead_m) and s["decay_s"] > alt["decay_s"]:
                    self.notes.append(f"主唱分轨自带的尾巴 {lead_m.get('reverb_tail_s')} s，混响从 {s['decay_s']} s 换成 {alt['decay_s']} s，发送再降 {-alt['send_offset_db']} dB")
                    s.update(decay_s=alt["decay_s"], kind="room")
                    shift[rid] = alt["send_offset_db"]
                if s["fx"] == "delay" and s.get("note") and not self.src["bpm"]:
                    self.notes.append(f"{rid}: 项目没有速度，延时用固定的 350 ms")
                    s.pop("note")
                    s["time_ms"] = 350.0
            plan["returns"].append({"id": rid, "name": r["name"], "bus": r["bus"], "gain_db": 0.0, "fx": fx})
        for s in self.cfg["sends"]:
            if s["from"] not in used or s["to"] not in rets:
                continue
            if s.get("throw"):
                c, ends = self.cfg["throws"], self.phrase_ends()
                if not ends:
                    self.notes.append(f"{s['id']}: 没找到后面有空当的句尾，不接延时")
                    continue
                w, rp, pts = c["window_ms"] / 1000.0, c["ramp_ms"] / 1000.0, [{"t": 0.0, "db": NEG_INF_DB}]
                for e in ends:
                    a = max(e - w, pts[-1]["t"] + 0.001)
                    pts += [{"t": round(a, 4), "db": NEG_INF_DB}, {"t": round(a + rp, 4), "db": 0.0}, {"t": round(max(e, a + rp + 0.001), 4), "db": 0.0},
                            {"t": round(max(e, a + rp + 0.001) + rp, 4), "db": NEG_INF_DB}]
                plan["envelopes"].append({"param": "send:" + s["id"], "points": pts})
                self.notes.append(f"延时只甩 {len(ends)} 处句尾: " + "、".join(f"{e:.1f}s" for e in ends))
            plan["sends"].append({"id": s["id"], "from": s["from"], "to": s["to"], "db": s["db"] + shift.get(s["to"], 0.0), "mode": "post-fader"})
        fed = {s["to"] for s in plan["sends"]}
        plan["returns"] = [r for r in plan["returns"] if r["id"] in fed]

    def phrase_ends(self) -> list[float]:
        """句尾：有逐字时间就用它，没有就看主唱能量掉下去的地方。只留后面空得够久的。"""
        c = self.cfg["throws"]
        words = self.src.get("words") or []
        cand = [(a[1], b[0] - a[1]) for a, b in zip(words, words[1:] + [(1e9, 1e9)])]
        lead = next((t["id"] for t in self.src["stems"] if t["role"] == "lead_vocals"), None)
        if not cand and lead:
            k, x = self.sr // 100, self.audio[lead]
            e = np.sqrt(np.mean(np.square(x[: len(x) // k * k]).reshape(-1, k * x.shape[1]), axis=1))
            lv = 20.0 * np.log10(np.maximum(e, 1e-9))
            on = np.concatenate([[False], lv > np.percentile(lv, 95) - 24.0, [False]])
            ups, downs = np.flatnonzero(~on[:-1] & on[1:]), np.flatnonzero(on[:-1] & ~on[1:])
            cand = [(d / 100.0, (ups[ups > d][0] - d) / 100.0 if np.any(ups > d) else 1e9) for d in downs]
        good = sorted((v for v in cand if v[1] >= c["min_gap_s"] and v[0] > 1.0), key=lambda v: -v[1])[: int(c["max_count"])]
        return sorted(float(t) for t, _ in good)

    def section_moves(self, plan: dict, sums: dict) -> None:
        from post_measure import lufs_i

        c, x = self.cfg["sections"], sums.get(self.cfg["sections"]["bus"])
        if x is None or c["chorus_db"] <= 0 or not plan["markers"]:
            return
        end = len(x) / self.sr
        segs = [(section_kind(m["name"]), m["start_s"], m.get("end_s") or end) for m in plan["markers"]]
        lev = {k: [v for v in (lufs_i(x[int(a * self.sr):int(b * self.sr)], self.sr) for q, a, b in segs if q == k and b - a > 1.0) if v is not None] for k in ("chorus", "verse")}
        if not lev["chorus"] or not lev["verse"]:
            self.notes.append("段落名里认不出主歌和副歌，没动段落推子")
            return
        diff = float(np.mean(lev["chorus"]) - np.mean(lev["verse"]))
        self.measured["music_chorus_minus_verse_lu"] = round(diff, 2)
        if diff >= c["min_contrast_lu"]:
            self.notes.append(f"音乐总线副歌已经比主歌响 {diff:.1f} LU，没动段落推子")
            return
        pts, r = [{"t": 0.0, "db": 0.0}], c["ramp_s"]
        for q, a, _ in segs:
            v = c["chorus_db"] if q == "chorus" else 0.0
            if v != pts[-1]["db"]:
                a = max(a, pts[-1]["t"] + r + 0.001)
                pts += [{"t": round(a - r, 4), "db": pts[-1]["db"]}, {"t": round(a, 4), "db": v}]
        plan["envelopes"].append({"target": c["bus"], "param": "volume", "points": pts})
        self.notes.append(f"音乐总线副歌只比主歌响 {diff:.1f} LU，副歌推子 +{c['chorus_db']} dB")


def thin(t: np.ndarray, v: np.ndarray, tol: float) -> list[tuple[float, float]]:
    """把密集的曲线减到偏差不超过 tol 的折线（Ramer–Douglas–Peucker，按竖直距离）。"""
    keep, stack = {0, len(t) - 1}, [(0, len(t) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        d = np.abs(v[a:b + 1] - np.interp(t[a:b + 1], [t[a], t[b]], [v[a], v[b]]))
        i = int(np.argmax(d)) + a
        if d[i - a] > tol:
            keep.add(i)
            stack += [(a, i), (i, b)]
    return [(float(t[i]), float(v[i])) for i in sorted(keep)]


def open_source(target: str) -> tuple[dict, Path]:
    """项目或分轨目录 → {stems, sample_rate, bpm, markers, reference, words, title, …} 和默认输出目录。"""
    from stems_build import select_stems

    p, proj, info = Path(target), None, {}
    if p.is_dir() and not (p / "project.json").is_file():
        stems_dir = p.resolve()
        title, out = f"{stems_dir.parent.name}-{stems_dir.name}", stems_dir.parent / "session_mix"
    else:
        try:
            proj = Path(common.resolve_project(target))
        except (SystemExit, OSError, ValueError) as e:
            raise SessionError(f"找不到项目或分轨目录: {target}（{e}）") from None
        info = common.read_json(proj / "project.json") or {} if (proj / "project.json").is_file() else {}
        stems_dir, title, out = proj / "05_stems", proj.name, proj / "06_mix" / "session"
    if not stems_dir.is_dir():
        raise SessionError(f"没有分轨目录: {stems_dir}")
    picked, silent, unknown = select_stems(stems_dir)
    if not picked:
        raise SessionError(f"{stems_dir} 里没有能认出角色的分轨")
    label = lambda s: str(s.get("name") or s.get("path") if isinstance(s, dict) else s)  # noqa: E731
    notes = [f"静音的分轨没放进工程: {', '.join(map(label, silent))}"] if silent else []
    notes += [f"认不出角色的文件没放进工程: {', '.join(map(label, unknown))}"] if unknown else []
    seen: dict[str, int] = {}
    stems = []
    for s in sorted(picked, key=lambda s: pp.ROLE_ORDER.index(s["role"]) if s["role"] in pp.ROLE_ORDER else 99):
        k = seen[s["role"]] = seen.get(s["role"], 0) + 1
        stems.append({"id": s["role"] + (f"_{k}" if k > 1 else ""), "role": s["role"], "name": pp.ROLE_LABEL.get(s["role"], s["role"]) + (f" {k}" if k > 1 else ""),
                      "file": str(Path(s["path"]).resolve())})
    song = max(audio_len(s["file"])[0] / audio_len(s["file"])[1] for s in stems)
    marks, flags = pp.parse_sections(info.get("sections"))
    marks = sorted((m for m in marks if m["start_s"] < song), key=lambda m: m["start_s"])
    marks = [{**a, "end_s": round(b["start_s"], 3) if b else round(song, 3)} for a, b in zip(marks, marks[1:] + [None])]
    ref, words = None, []
    if proj:
        take, folder = info.get("selected_take") or info.get("last_take"), proj / "04_takes"
        cands = [folder / str(take), folder / f"{take}.wav", proj / str(take)] if take else []
        wavs = sorted(folder.glob("*.wav")) if folder.is_dir() else []
        ref = next((str(q.resolve()) for q in cands + (wavs if len(wavs) == 1 else []) if q.is_file()), None)
        if not ref:
            notes.append("没找到选定的整曲，工程里没有对照轨")
        tj = proj / "01_analysis" / "transcript.json"
        if tj.is_file():
            try:
                words = sorted((float(w["start"]), float(w["end"])) for sg in (common.read_json(tj) or {}).get("segments", []) for w in sg.get("words") or [] if w.get("end") is not None)
            except (KeyError, TypeError, ValueError):
                notes.append("transcript.json 里的逐字时间读不懂，句尾改看主唱能量")
    bpm = info.get("bpm")
    bpm = float(bpm) if isinstance(bpm, (int, float)) and not isinstance(bpm, bool) and 20 <= bpm <= 400 else None
    return {"title": title, "source": str(stems_dir), "stems": stems, "sample_rate": audio_len(stems[0]["file"])[1], "bpm": bpm, "markers": [m for m in marks if m["end_s"] > m["start_s"]],
            "reference": ref, "words": words, "genre": info.get("genre_template"), "notes": notes + flags}, out


def default_plan(target: str, family: str | None = None, log=lambda s: None) -> tuple[dict, Path, dict]:
    """返回 (计划, 默认输出目录, 测量)。"""
    src, out = open_source(target)
    if not family:
        from post_measure import family_for

        family = family_for(src["genre"]) if src["genre"] else "default"
    pl = Planner(src, load_defaults(family), log)
    return pl.build(), out, pl.measured


# ============================================================ 主流程
LISTEN = [
    {"q": "原整曲和这个工程的渲染，音量调到一样响，主唱哪个更清楚？", "options": ["A 原整曲", "B 工程渲染", "C 分不出"]},
    {"q": "副歌进来的时候，哪个推得更开？", "options": ["A 原整曲", "B 工程渲染", "C 分不出"]},
    {"q": "工程渲染里有没有多出来的怪声（抽动、发闷、回声太多）？", "options": ["A 没有", "B 有一点，能接受", "C 有，要改（写在第几秒）"]},
]


def copy_media(plan: dict, out: Path) -> dict:
    """--copy：分轨和整曲复制到 media/，返回 {原路径: 工程里写的相对路径}。"""
    media: dict = {}
    (out / "media").mkdir(exist_ok=True)
    for f in [t["file"] for t in plan["tracks"]] + ([plan["reference"]["file"]] if plan["reference"] else []):
        h = common.sha256_file(Path(f))
        dst = out / "media" / Path(f).name
        if dst.exists() and common.sha256_file(dst) != h:
            dst = dst.with_name(f"{dst.stem}-{h[:6]}{dst.suffix}")
        if not dst.exists():
            shutil.copy2(f, dst)
        media[f] = f"media/{dst.name}"
    return media


def run_session(plan: dict, out: Path, a, base: Path | None = None, log=lambda s: None) -> tuple[dict, int]:
    """检查计划、写工程、读回、渲染、写报告。a 要有 render groups bypass_fx bits route copy no_readback no_compare timeout workers。"""
    t0 = time.monotonic()
    out = Path(out).resolve()  # REAPER 的当前目录是私有配置目录，相对路径会写到那里去
    norm, errs, warns = check_plan(plan, base)
    if errs:
        raise SessionError("计划有问题:\n  " + "\n  ".join(errs))
    rates = {audio_len(t["file"])[1] for t in norm["tracks"]}
    if rates != {norm["sample_rate"]}:
        raise SessionError(f"分轨的采样率 {sorted(rates)} 和计划的 {norm['sample_rate']} 不一致：工程不重采样，先统一")
    entries = layout(norm)
    mapped, skipped = map_plan(norm, entries)
    want_render = a.render or a.groups or a.bypass_fx
    exe, need_script = reaper_exe(), a.route == "api" or any(n.kind == "vst3" for e in entries for n in e.nodes)
    if not exe and (want_render or need_script):
        raise ReaperError("找不到 REAPER，" + ("不能渲染" if want_render else "这份计划要用 ReaScript 设参数") + "。装法见 references/local-studio.md，要先经用户同意再装。")
    out.mkdir(parents=True, exist_ok=True)
    rpp = out / "session.rpp"
    rep: dict = {"schema": REPORT_SCHEMA, "tool": "session-mix", "script": Path(__file__).name, "created": common.now_iso(), "status": "ok", "problems": [], "family": norm["family"],
                 "project": str(rpp), "plan": str(out / "session-plan.json"), "sample_rate": norm["sample_rate"], "tempo": norm["tempo"], "warnings": warns, "plan_notes": norm["notes"],
                 "counts": {**{k: len(norm[k]) for k in ("tracks", "buses", "returns", "sends", "envelopes", "markers")}, "fx": sum(len(e.nodes) for e in entries)},
                 "mapping": mapped, "skipped": skipped, "inputs": [{"id": t["id"], "file": t["file"], "sha256": common.sha256_file(Path(t["file"]))} for t in norm["tracks"]],
                 "args": {k: getattr(a, k) for k in ("render", "groups", "bypass_fx", "bits", "route", "copy")}}
    media = copy_media(norm, out) if a.copy else None
    text, code = build_rpp(norm, entries, media=media), 0

    def fail(status: str, problems: list[str]) -> None:
        nonlocal code
        code, rep["status"] = 1, status
        rep["problems"] += problems

    if exe and (need_script or not a.no_readback):
        log("用私有配置的 REAPER 打开工程，读回参数…")
        text, info = realize(norm, entries, text, media, rpp, route=a.route, timeout=a.timeout)
        rep["readback"] = info
        (out / "fx-readback.md").write_text(readback_md(norm, info, mapped, skipped), encoding="utf-8", newline="\n")
        if not info["ok"]:
            fail("readback_mismatch", info["problems"])
    else:
        rep["readback"] = {"ok": None, "why": "没有 REAPER，工程写好了但没有读回核对" if not exe else "用了 --no-readback，没有读回核对"}
    rpp.write_text(text, encoding="utf-8", newline="\n")
    common.write_json(out / "session-plan.json", {k: v for k, v in plan.items() if v is not None})
    st = rpp_stats(text)
    rep["structure"] = {"balanced": st["balanced"], "tracks": len(st["tracks"]), "end_folder_depth": st["end_folder_depth"]}
    if want_render:
        log("无界面渲染…")
        neutral = build_rpp(norm, entries, neutral=True, media=media) if a.bypass_fx else None
        full = lambda s: re.sub(r'(?m)^(\s*FILE ")media[/\\]', lambda m: m.group(1) + str(out / "media") + "\\", s) if s and media else s  # noqa: E731
        r = render_jobs(norm, entries, full(text), full(neutral), out / "render", mix=a.render, groups=a.groups, timeout=a.timeout)  # 渲染用的工程在私有目录里，路径要绝对的
        rep["render"] = {"runs": r["runs"]}
        if a.render:
            m = rep["render"]["mix"] = check_mix(norm, entries, r["mix"])
            if not m["ok"]:
                fail("render_check_failed", m["problems"])
            if a.bits == 24:
                m.update(to_24(r["mix"]))
        if a.groups:
            rep["render"]["groups"] = check_groups(norm, r["groups"], r.get("mix"))
        if a.bypass_fx:
            b = rep["render"]["bypass"] = check_bypass(norm, r["bypass"])
            if not b["ok"]:
                fail("bypass_mismatch", [f"全旁通和分轨相加差 {b['residual_peak_dbfs']} dBFS，超过 −80"])
        if a.render and norm["reference"] and not a.no_compare:
            log("和原整曲对比…")
            rep["compare_original"] = compare_original(Path(norm["reference"]["file"]), r["mix"], a.workers)
            rep["listen_questions"] = LISTEN
    rep["seconds"] = round(time.monotonic() - t0, 1)
    common.write_json(out / "session-report.json", rep)
    return rep, code


def readback_md(plan: dict, info: dict, mapped: list[dict], skipped: list[dict]) -> str:
    L = [f"# 效果器参数读回: {plan['title']}", "", f"REAPER {info.get('reaper_version')}；{info['params_ok']} / {info['params']} 个参数对上，原始值最大相对误差 {info['max_raw_error_pct']:g}%。误差一列是 REAPER 显示的数减去想要的数，显示有取整。" + ("" if info["ok"] else "对不上的标了“不对”。"), ""]
    if skipped:
        L += ["## 没有映射、已跳过", ""] + [f"- {s['track']} 第 {s['step']} 个 {s['fx']}：{s['why']}" for s in skipped] + [""]
    if info["problems"]:
        L += ["## 问题", ""] + [f"- {p}" for p in info["problems"]] + [""]
    notes = [f"- {m['track']} {m['fx']}：{n}" for m in mapped for n in m["notes"]]
    if notes:
        L += ["## 换算说明", "", *notes, ""]
    L += ["## 参数", "", "| 轨 | 效果 | 插件 | 参数 | 想要 | REAPER 显示 | 误差 | 对上 |", "|---|---|---|---|---|---|---|---|"]
    for r in info["rows"]:
        want = f"{r['want']:g} {r['unit']}".strip() if r["want"] is not None else f"原始值 {r['want_raw']:g}"
        L.append(f"| {r['track']} | {r['from']} | {r['plugin']} | {r['param']} | {want} | {r['shown'] or r['raw']} | {'' if r.get('error') is None else format(r['error'], '+g') if r['error'] else '0'} | {'是' if r['ok'] else '不对'} |")
    return "\n".join(L) + "\n"


def load_plan(path: Path) -> dict:
    if not path.is_file():
        raise SessionError(f"没有这个文件: {path}")
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() in (".yaml", ".yml"):
            import yaml

            return yaml.safe_load(text)
        return json.loads(text)
    except Exception as e:  # noqa: BLE001
        raise SessionError(f"读不懂计划 {path.name}: {e}") from None


def print_report(rep: dict, out: Path) -> None:
    c = rep["counts"]
    print(f"工程: {rep['project']}")
    print(f"  {c['tracks']} 条分轨，{c['buses']} 条总线加混音总线，{c['returns']} 条返回，{c['sends']} 个发送，{c['fx']} 个效果器，{c['envelopes']} 条包络，{c['markers']} 个段落")
    for n in rep["plan_notes"]:
        print("  - " + n)
    for w in rep["warnings"]:
        print("  提醒: " + w)
    for s in rep["skipped"]:
        print(f"  跳过 {s['track']} 第 {s['step']} 个 {s['fx']}: {s['why']}")
    r = rep["readback"]
    if r.get("ok") is None:
        print("读回: " + r["why"])
    else:
        print(f"读回: {r['params_ok']}/{r['params']} 个参数对上，原始值最大相对误差 {r['max_raw_error_pct']:g}%（REAPER {r['reaper_version']}）" + (f"；改走 ReaScript 的: {'、'.join(r['retried'])}" if r["retried"] else ""))
    ren = rep.get("render", {})
    if "mix" in ren:
        m = ren["mix"]
        print(f"混音: {m['file']}\n  {m['seconds']} s，{m['sample_rate']} Hz，峰值 {m['peak_dbfs']} dBFS，真峰值 {m['true_peak_dbtp']} dBTP，{m['lufs_i']} LUFS（不加效果的相加 {m['sum_lufs_i']}）")
        for k in ("note", "bits24_why"):
            if m.get(k):
                print("  " + m[k])
    if "groups" in ren:
        g = ren["groups"]
        print("总线: " + "，".join(f"{k} {v['lufs_i']} LUFS" + (f"（平衡 {v['balance_change_lu']:+.1f}）" if "balance_change_lu" in v else "") for k, v in g["files"].items()) + (f"；相加和混音差 {g['sum_vs_mix_residual_dbfs']} dBFS" if "sum_vs_mix_residual_dbfs" in g else ""))
    if "bypass" in ren:
        b = ren["bypass"]
        print(f"全旁通核对: 残差峰值 {b['residual_peak_dbfs']} dBFS（目标 −80 以下），{'通过' if b['ok'] else '不通过'}")
    k = rep.get("compare_original", {}).get("metrics")
    if k:
        print("原整曲 → 工程: " + "，".join(f"{n} {k[q]['original']} → {k[q]['session']}" for n, q in (("LUFS", "lufs_i"), ("真峰值", "true_peak_dbtp"), ("PLR", "plr_db"), ("宽度 dB", "width_db"))))
        print("  重混只和原整曲并排放，不替换它；好不好听请用户听（选择题在报告的 listen_questions）")
    for p in rep["problems"]:
        print("问题: " + p)
    print(f"报告: {out / 'session-report.json'}（{rep['seconds']} s）")


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py session-mix", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", nargs="?", help="项目名、项目目录或分轨目录；用 --from-plan 时不写")
    ap.add_argument("--family", help="流派族：default pop rap rnb rock edm ballad jazz_acoustic cinematic；不写就按项目的 genre_template 选")
    ap.add_argument("--out", type=Path, help="输出目录")
    ap.add_argument("--from-plan", type=Path, help="用现成的 session-plan（JSON 或 YAML）")
    ap.add_argument("--check-plan", type=Path, help="只检查计划和映射，不写工程")
    ap.add_argument("--render", action="store_true", help="无界面渲染混音（源采样率，32-bit float）")
    ap.add_argument("--groups", action="store_true", help="另渲染每条总线和返回轨")
    ap.add_argument("--bypass-fx", action="store_true", help="渲染一次全旁通，和分轨直接相加比残差")
    ap.add_argument("--bits", type=int, choices=(32, 24), default=32, help="24 = 另转一份 24-bit（抖动由本脚本做，不用 REAPER 的）；默认只有 32-bit float")
    ap.add_argument("--route", choices=("chunk", "api"), default="chunk", help="效果器先走哪条路：chunk = 直接写状态块（默认）；api = 用 ReaScript 设参数再另存")
    ap.add_argument("--copy", action="store_true", help="把分轨复制到输出目录的 media/，工程用相对路径，方便拷走")
    ap.add_argument("--no-readback", action="store_true", help="写完不读回核对")
    ap.add_argument("--no-compare", action="store_true", help="渲染后不和原整曲对比（省时间）")
    ap.add_argument("--timeout", type=float, default=300.0, help="每次调用 REAPER 最多等多少秒，默认 300")
    ap.add_argument("--workers", type=int, default=2, help="对比测量用几个线程，默认 2")
    ap.add_argument("--list-fx", action="store_true", help="列出计划里能写的效果和映射")
    ap.add_argument("--json", action="store_true", help="把报告打印成 JSON")
    a = ap.parse_args(argv)
    log = (lambda s: None) if a.json else (lambda s: print(s, flush=True))
    dump = lambda v: print(json.dumps(v, ensure_ascii=False, indent=2))  # noqa: E731
    try:
        if a.list_fx:
            if a.json:
                dump({"mapped": {k: {"to": v[0], "note": v[1]} for k, v in FX_MAP.items()}, "not_mapped": NO_MAP, "aliases": ALIASES})
            else:
                for k, v in FX_MAP.items():
                    print(f"{k:18s}→ {v[0]}  {v[1]}")
                import fx_registry

                print("\n没有映射、会列进报告并跳过的：")
                for k, v in NO_MAP.items():
                    print(f"{k:18s}{v}")
                print("其余（先用 sp.py fx apply 离线做好）: " + " ".join(q["name"] if isinstance(q, dict) else q for q in fx_registry.adapters() if (q["name"] if isinstance(q, dict) else q) not in FX_MAP | NO_MAP))
            return 0
        if a.check_plan:
            norm, errs, warns = check_plan(load_plan(a.check_plan), a.check_plan.resolve().parent)
            mapped, skipped = map_plan(norm, layout(norm)) if not errs else ([], [])
            if a.json:
                dump({"ok": not errs, "errors": errs, "warnings": warns, "mapping": mapped, "skipped": skipped})
            else:
                for e in errs:
                    print("错误: " + e)
                for w in warns + [f"会跳过 {s['track']} 的 {s['fx']}: {s['why']}" for s in skipped]:
                    print("提醒: " + w)
                print("计划可以用" if not errs else f"{len(errs)} 处错误")
            return 2 if errs else 0
        base, measured = None, {}
        if a.from_plan:
            if a.target or a.family:
                raise SessionError("--from-plan 已经写明了分轨和参数，不要再给项目名或 --family")
            plan, base = load_plan(a.from_plan), a.from_plan.resolve().parent
            out = a.out or base
        elif a.target:
            plan, dflt, measured = default_plan(a.target, a.family, log)
            out = a.out or dflt
        else:
            raise SessionError("要写项目名或分轨目录，或者用 --from-plan")
        out = out.resolve()
        rep, code = run_session(plan, out, a, base, log)
        if measured:
            rep["measured"] = measured
            common.write_json(out / "session-report.json", rep)
        dump(rep) if a.json else print_report(rep, out)
        return code
    except SessionError as e:
        print(f"错误: {e}", file=sys.stderr)
        return 2
    except ReaperError as e:
        print(f"停下: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
