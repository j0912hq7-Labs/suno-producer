"""音频转 MIDI（sp.py audio2midi）与 MIDI 渲染成音频（sp.py render-midi）。

audio2midi 调用独立环境里的 basic-pitch（Spotify 的音频转 MIDI 模型，要 tensorflow）。主环境不装它（铁律 15），
本脚本只把参数写进 <--out>\\logs 下的临时小脚本，用 studio_tools.run_external 在 bp_python 里跑。
结果是复音转写，错音、漏音、把泛音当成音符都常见，只能当提示，用之前要人耳或钢琴卷帘核对。
单件乐器最准：先用 sp.py separate 拿到人声、贝斯或钢琴分轨，再对分轨转。

render-midi 优先用 FluidSynth + SoundFont 音色库渲染；两样缺一样就退回本 skill 自带的 numpy 加法合成
（复用 midi_sketch.py 的音色函数，鼓用噪声），输出里会写明“用的是示意音色”，只能预听，不是成品音色。

用法:
  sp.py audio2midi <音频> --out <目录> [--onset-threshold 0.5] [--frame-threshold 0.3] [--min-note-ms 127.7]
                   [--melodia-trick | --no-melodia-trick] [--min-freq Hz] [--max-freq Hz] [--midi-tempo 120]
      产出 <目录>\\<名>.mid、<目录>\\notes.csv、<目录>\\audio2midi.json（manifest）、<目录>\\logs\\。
      环境不在时退出码 3，并打印装法要点（只打印，不执行）。
  sp.py render-midi <文件.mid> --out <wav 路径或目录> [--soundfont <sf2>] [--sr 48000] [--gain 0]
                   [--engine auto|fluidsynth|sketch]
      产出 WAV（PCM 24-bit）和同名的 <名>.render-midi.json（manifest）。
  直接运行本文件:  python -I audio_to_midi.py <音频> ...           等于 audio2midi
                   python -I audio_to_midi.py render-midi <.mid> ... 等于 render-midi

不登记素材权利（本项目约定，2026-11-24）；旧 manifest 里的 source_rights 字段一律忽略。

本文件还提供 parse_smf()：标准库写的 SMF 解析器，suno_prep.py 用它校验 .mid。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import struct
import sys
import tempfile
from bisect import bisect_right
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import AUDIO_EXTS, find_tool, now_iso, sha256_file, slugify, write_json  # noqa: E402

TOOL_VERSION = "1.0.0 (2026-11-21)"
HINT_ONLY = "只能当提示"
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MIDI_EXTS = {".mid", ".midi"}
EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_TOOL = 0, 1, 2, 3
SKETCH_NOTE = "用的是示意音色（numpy 加法合成，复用 midi_sketch.py 的音色；鼓是噪声），只能预听，不是成品音色"


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def note_name(p: int) -> str:
    return f"{NAMES[p % 12]}{p // 12 - 1}"


# ============================================================================ SMF 解析（标准库）
class SMFError(ValueError):
    pass


def _read_vlq(buf: bytes, i: int) -> tuple[int, int]:
    v = 0
    for _ in range(4):
        if i >= len(buf):
            raise SMFError("变长数在音轨中途截断")
        b = buf[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i
    raise SMFError("变长数超过 4 字节（文件损坏）")


def _parse_track(buf: bytes, idx: int, warnings: list[str]) -> dict:
    tr = {"index": idx, "name": "", "notes": [], "programs": [], "tempos": [], "timesigs": [], "keysigs": [],
          "channels": set(), "end_tick": 0, "ended": False}
    i, tick, status = 0, 0, None
    pending: dict[tuple[int, int], list[tuple[int, int]]] = {}
    while i < len(buf):
        delta, i = _read_vlq(buf, i)
        tick += delta
        if i >= len(buf):
            warnings.append(f"音轨 {idx + 1}: 末尾只有时间差没有事件（截断）")
            break
        b = buf[i]
        if b == 0xFF:  # meta
            if i + 1 >= len(buf):
                warnings.append(f"音轨 {idx + 1}: meta 事件截断")
                break
            mtype = buf[i + 1]
            ln, j = _read_vlq(buf, i + 2)
            payload = buf[j:j + ln]
            i = j + ln
            status = None
            if len(payload) < ln:
                warnings.append(f"音轨 {idx + 1}: meta 事件数据截断")
                break
            if mtype == 0x2F:
                tr["ended"] = True
                break
            if mtype == 0x51 and ln == 3:
                tr["tempos"].append((tick, int.from_bytes(payload, "big")))
            elif mtype == 0x58 and ln >= 2:
                tr["timesigs"].append((tick, payload[0], 2 ** payload[1]))
            elif mtype == 0x59 and ln == 2:
                tr["keysigs"].append((tick, struct.unpack(">b", payload[:1])[0], payload[1]))
            elif mtype == 0x03 and not tr["name"]:
                tr["name"] = payload.decode("utf-8", errors="replace")
            continue
        if b in (0xF0, 0xF7):  # sysex
            ln, j = _read_vlq(buf, i + 1)
            i = j + ln
            status = None
            continue
        if b & 0x80:
            status = b
            i += 1
        elif status is None:
            raise SMFError(f"音轨 {idx + 1} 在 tick {tick} 处缺状态字节（文件损坏）")
        hi, ch = status & 0xF0, status & 0x0F
        if hi == 0xF0:
            raise SMFError(f"音轨 {idx + 1} 在 tick {tick} 处有 SMF 里不允许的系统消息 0x{status:02X}")
        nbytes = 1 if hi in (0xC0, 0xD0) else 2
        if i + nbytes > len(buf):
            warnings.append(f"音轨 {idx + 1}: 通道消息截断")
            break
        d = buf[i:i + nbytes]
        i += nbytes
        if any(x & 0x80 for x in d):
            raise SMFError(f"音轨 {idx + 1} 在 tick {tick} 处数据字节越界（文件损坏）")
        tr["channels"].add(ch)
        if hi == 0x90 and d[1] > 0:
            pending.setdefault((ch, d[0]), []).append((tick, d[1]))
        elif hi == 0x80 or hi == 0x90:
            lst = pending.get((ch, d[0]))
            if lst:
                t0, vel = lst.pop(0)
                tr["notes"].append({"track": idx, "ch": ch, "pitch": d[0], "vel": vel, "t0": t0, "t1": max(tick, t0)})
        elif hi == 0xC0:
            tr["programs"].append((tick, ch, d[0]))
    hanging = sum(len(v) for v in pending.values())
    if hanging:
        warnings.append(f"音轨 {idx + 1}: {hanging} 个音符没有 Note Off，按音轨结尾收掉")
        for (ch, p), lst in pending.items():
            for t0, vel in lst:
                tr["notes"].append({"track": idx, "ch": ch, "pitch": p, "vel": vel, "t0": t0, "t1": max(tick, t0)})
    if not tr["ended"]:
        warnings.append(f"音轨 {idx + 1}: 缺 End of Track 事件")
    tr["end_tick"] = tick
    return tr


def parse_smf(path) -> dict:
    """解析标准 MIDI 文件。结构错误抛 SMFError；能读但不规范的地方记进 warnings。"""
    data = Path(path).read_bytes()
    if len(data) < 14 or data[:4] != b"MThd":
        raise SMFError("文件头不是 MThd：不是标准 MIDI 文件（SMF）")
    hlen = struct.unpack(">I", data[4:8])[0]
    if hlen < 6 or 8 + hlen > len(data):
        raise SMFError(f"MThd 头长度不对: {hlen}")
    fmt, ntrks, division = struct.unpack(">HHH", data[8:14])
    if fmt not in (0, 1, 2):
        raise SMFError(f"SMF 格式号只能是 0、1、2，这里是 {fmt}")
    if division == 0:
        raise SMFError("division 是 0（每四分音符 tick 数不能为 0）")
    warnings: list[str] = []
    tracks: list[dict] = []
    pos = 8 + hlen
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        clen = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        start, end = pos + 8, pos + 8 + clen
        if end > len(data):
            warnings.append(f"块 {cid!r} 声明 {clen} 字节，文件只剩 {len(data) - start} 字节（截断）")
            end = len(data)
        if cid == b"MTrk":
            tracks.append(_parse_track(data[start:end], len(tracks), warnings))
        else:
            warnings.append(f"跳过非标准块 {cid!r}")
        pos = end
    if 0 < len(data) - pos < 8:
        warnings.append(f"文件末尾多出 {len(data) - pos} 字节")
    if not tracks:
        raise SMFError("没有 MTrk 音轨块")
    if len(tracks) != ntrks:
        warnings.append(f"文件头写 {ntrks} 轨，实际读到 {len(tracks)} 轨")
    if fmt == 0 and len(tracks) != 1:
        warnings.append("格式 0 应该只有 1 轨")
    if fmt == 2:
        warnings.append("格式 2（每轨各自独立的序列）很少见，Suno 与多数软件未必按预期读取；建议导出成格式 1")

    tempos = sorted({(t, us) for tr in tracks for t, us in tr["tempos"]})
    if fmt == 1 and any(tr["tempos"] for tr in tracks[1:]):
        warnings.append("速度事件不在第一轨（格式 1 惯例是放在指挥轨），已按全局速度处理")
    smpte = bool(division & 0x8000)
    if smpte:
        fps = -struct.unpack(">b", bytes([division >> 8]))[0]
        tpf = division & 0xFF
        rate = (29.97 if fps == 29 else fps) * tpf
        if rate <= 0:
            raise SMFError("SMPTE division 无效")

        def to_sec(t: int) -> float:
            return t / rate
    else:
        ppq = division
        seg_ticks, seg_secs, seg_us = [0], [0.0], [500000]
        for t, us in tempos:
            if us <= 0:
                continue
            if t == seg_ticks[-1]:
                seg_us[-1] = us
                continue
            seg_secs.append(seg_secs[-1] + (t - seg_ticks[-1]) * seg_us[-1] / 1e6 / ppq)
            seg_ticks.append(t)
            seg_us.append(us)

        def to_sec(t: int) -> float:
            k = bisect_right(seg_ticks, t) - 1
            return seg_secs[k] + (t - seg_ticks[k]) * seg_us[k] / 1e6 / ppq

    programs = sorted((t, ch, p) for tr in tracks for t, ch, p in tr["programs"])
    prog_by_ch: dict[int, list[tuple[int, int]]] = {}
    for t, ch, p in programs:
        prog_by_ch.setdefault(ch, []).append((t, p))

    def program_at(ch: int, t: int) -> int:
        lst = prog_by_ch.get(ch) or []
        k = bisect_right([x[0] for x in lst], t) - 1
        return lst[k][1] if k >= 0 else 0

    notes = []
    for tr in tracks:
        for n in tr["notes"]:
            n = dict(n)
            n["s0"], n["s1"] = to_sec(n["t0"]), to_sec(n["t1"])
            n["program"] = program_at(n["ch"], n["t0"])
            notes.append(n)
    notes.sort(key=lambda n: (n["t0"], n["track"], n["pitch"]))
    end_tick = max([tr["end_tick"] for tr in tracks] + [n["t1"] for n in notes] + [0])
    summaries = [{"index": tr["index"] + 1, "name": tr["name"], "notes": len(tr["notes"]),
                  "channels": sorted(c + 1 for c in tr["channels"]),
                  "programs": sorted({p for _t, _c, p in tr["programs"]})} for tr in tracks]
    pitches = [n["pitch"] for n in notes]
    return {
        "format": fmt, "ntrks_header": ntrks, "n_tracks": len(tracks), "division": division,
        "ppq": None if smpte else division, "smpte": smpte,
        "tempos": [{"tick": t, "bpm": round(6e7 / us, 3)} for t, us in tempos if us > 0],
        "time_signatures": [{"tick": t, "meter": f"{n}/{d}"} for tr in tracks for t, n, d in tr["timesigs"]],
        "tracks": summaries, "notes": notes, "n_notes": len(notes),
        "pitch_range": [note_name(min(pitches)), note_name(max(pitches))] if pitches else None,
        "drum_notes": sum(1 for n in notes if n["ch"] == 9),
        "end_tick": end_tick, "duration_s": round(to_sec(end_tick), 3), "warnings": warnings,
        "truncated": any("截断" in w for w in warnings),
    }


def smf_summary(smf: dict) -> dict:
    return {k: v for k, v in smf.items() if k != "notes"}


# ============================================================================ manifest
def output_entry(path: Path, role: str) -> dict:
    path = Path(path)
    return {"path": str(path.resolve()), "name": path.name, "role": role, "bytes": path.stat().st_size,
            "sha256": sha256_file(path)}


# ============================================================================ audio2midi
BP_SCRIPT = r'''# 由 audio_to_midi.py 生成，在 basic-pitch 独立环境里运行；参数在同目录的 JSON 里。
import csv, json, sys
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
with open(sys.argv[1], encoding="utf-8") as f:
    a = json.load(f)
# 2026-12-22：环境里没有 setuptools 时，resampy 会因为缺 pkg_resources 导入失败；在进程里补一个只有 resource_filename 的替身
try:
    import pkg_resources  # noqa: F401
except ImportError:
    import importlib.util, os, types
    _m = types.ModuleType("pkg_resources")
    _m.resource_filename = lambda pkg, name: os.path.join(os.path.dirname(importlib.util.find_spec(pkg).origin), name)
    sys.modules["pkg_resources"] = _m
from basic_pitch import ICASSP_2022_MODEL_PATH
from basic_pitch.inference import predict
kw = dict(onset_threshold=a["onset_threshold"], frame_threshold=a["frame_threshold"],
          minimum_note_length=a["min_note_ms"], minimum_frequency=a["min_freq"], maximum_frequency=a["max_freq"],
          melodia_trick=a["melodia_trick"], midi_tempo=a["midi_tempo"])
try:
    _out, midi, events = predict(a["audio"], ICASSP_2022_MODEL_PATH, **kw)
except TypeError:  # 旧版 basic-pitch 没有 midi_tempo
    kw.pop("midi_tempo")
    _out, midi, events = predict(a["audio"], ICASSP_2022_MODEL_PATH, **kw)
midi.write(a["mid"])
rows = sorted(events, key=lambda e: (float(e[0]), int(e[2])))
with open(a["csv"], "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["start_s", "end_s", "dur_s", "pitch_midi", "note", "amplitude", "velocity"])
    for e in rows:
        s, t, p, amp = float(e[0]), float(e[1]), int(e[2]), float(e[3])
        w.writerow([f"{s:.4f}", f"{t:.4f}", f"{t - s:.4f}", p, f"{NAMES[p % 12]}{p // 12 - 1}", f"{amp:.4f}",
                    max(1, min(127, int(round(127 * amp))))])
print(json.dumps({"notes": len(rows), "basic_pitch_kwargs": sorted(kw)}))
'''

INSTALL_HINT = """没找到 basic-pitch 的独立环境：{path} 不存在。
装法要点（这里只列出，不会自动执行；装之前要经使用者同意，详见 references/local-studio.md）：
  1. 要 Python 3.10。basic-pitch 依赖 tensorflow，在 Python 3.12 上装不上（tensorflow 没有对应的轮子），
     所以不能装进主环境 <工作区>\\.venv（主环境是 3.12，而且铁律 15 不允许主环境装 tensorflow / torch）。
  2. 建独立环境:  py -3.10 -m venv <工作区>\\.venv-bp
  3. 装 basic-pitch:  <工作区>\\.venv-bp\\Scripts\\python.exe -m pip install basic-pitch
  4. 装在别处时，在工作区根目录的 studio-tools.yaml 写一行  bp_python: <那个 python.exe 的路径>
     （或设环境变量 SUNO_STUDIO_BP_PYTHON）。装好后 sp.py tools 会显示 basic-pitch 为 OK。"""


def _ffmpeg_env() -> dict:
    ff = find_tool("ffmpeg")
    if not ff:
        return {}
    return {"PATH": str(Path(ff).parent) + os.pathsep + os.environ.get("PATH", "")}


def main(argv=None) -> int:
    """sp.py audio2midi"""
    _utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py audio2midi",
                                 description="音频转 MIDI（独立环境里的 basic-pitch）。结果只能当提示；单件乐器分轨最准。")
    ap.add_argument("audio", help="输入音频（WAV / FLAC / MP3 …）；最好是 sp.py separate 分出来的单件乐器")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--name", help="输出 .mid 的文件名（默认取音频文件名）")
    ap.add_argument("--onset-threshold", type=float, default=0.5, help="起音阈值 0–1，越高音符越少（basic-pitch 默认 0.5）")
    ap.add_argument("--frame-threshold", type=float, default=0.3, help="帧阈值 0–1，越高音符越短越少（默认 0.3）")
    ap.add_argument("--min-note-ms", type=float, default=127.7, help="最短音符毫秒数（默认 127.7）")
    ap.add_argument("--melodia-trick", action=argparse.BooleanOptionalAction, default=True,
                    help="melodia 后处理（默认开；--no-melodia-trick 关掉，复音材料有时更准）")
    ap.add_argument("--min-freq", type=float, help="只保留高于这个频率的音（Hz），例如人声 80")
    ap.add_argument("--max-freq", type=float, help="只保留低于这个频率的音（Hz），例如贝斯 400")
    ap.add_argument("--midi-tempo", type=float, default=120.0, help="写进 .mid 的速度（只影响网格，不影响音符的秒数）")
    ap.add_argument("--timeout", type=float, default=3600.0, help="外部进程超时秒数")
    a = ap.parse_args(argv)

    src = Path(a.audio)
    if not src.is_file():
        print(f"[ERROR] 找不到音频: {src}")
        return EXIT_INPUT
    if src.suffix.lower() not in AUDIO_EXTS:
        print(f"[ERROR] 不认识的音频格式 {src.suffix}（支持 {', '.join(sorted(AUDIO_EXTS))}）")
        return EXIT_INPUT
    for nm, v, lo, hi in (("--onset-threshold", a.onset_threshold, 0.0, 1.0), ("--frame-threshold", a.frame_threshold, 0.0, 1.0)):
        if not lo <= v <= hi:
            print(f"[ERROR] {nm} 要在 {lo}–{hi} 之间: {v}")
            return EXIT_INPUT
    if a.min_note_ms <= 0 or a.midi_tempo <= 0:
        print("[ERROR] --min-note-ms 和 --midi-tempo 必须大于 0")
        return EXIT_INPUT
    if a.min_freq and a.max_freq and a.min_freq >= a.max_freq:
        print("[ERROR] --min-freq 要小于 --max-freq")
        return EXIT_INPUT

    import studio_tools

    bp = studio_tools.tool("bp_python")
    if not bp:
        print(INSTALL_HINT.format(path=studio_tools.studio_paths()["bp_python"]))
        print("\n提示：装好后先用 sp.py separate 拿到单件乐器（人声 / 贝斯 / 钢琴）再转，单音源最准；整首混音转出来错音很多。")
        return EXIT_TOOL

    out = Path(a.out)
    logs = out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    name = slugify(a.name or src.stem)
    mid, notes_csv = out / f"{name}.mid", out / "notes.csv"
    # 中文路径和空格：参数走 JSON 文件，不拼进命令行；音频复制一份到纯 ASCII 的临时名，避开 audioread 的编码问题
    with tempfile.TemporaryDirectory(prefix="sp-a2m-") as td:
        tmp_audio = Path(td) / f"input{src.suffix.lower()}"
        shutil.copyfile(src, tmp_audio)
        tmp_mid, tmp_csv = Path(td) / "out.mid", Path(td) / "notes.csv"
        args_json = logs / "basic_pitch_args.json"
        script = logs / "run_basic_pitch.py"
        script.write_text(BP_SCRIPT, encoding="utf-8")
        write_json(args_json, {"audio": str(tmp_audio), "mid": str(tmp_mid), "csv": str(tmp_csv),
                               "onset_threshold": a.onset_threshold, "frame_threshold": a.frame_threshold,
                               "min_note_ms": a.min_note_ms, "min_freq": a.min_freq, "max_freq": a.max_freq,
                               "melodia_trick": bool(a.melodia_trick), "midi_tempo": a.midi_tempo})
        print(f"basic-pitch 转写中（{bp}）… 日志: {logs / 'basic_pitch.log'}")
        try:
            proc = studio_tools.run_external([bp, "-I", script, args_json], logs / "basic_pitch.log", timeout=a.timeout,
                                             env=_ffmpeg_env())
        except Exception as e:  # noqa: BLE001
            print(f"[ERROR] basic-pitch 没跑通: {e}")
            return EXIT_FAIL
        if not tmp_mid.is_file() or not tmp_csv.is_file():
            print("[ERROR] basic-pitch 退出正常，但没写出 .mid / notes.csv，看日志。")
            return EXIT_FAIL
        shutil.copyfile(tmp_mid, mid)
        shutil.copyfile(tmp_csv, notes_csv)
    try:
        smf = parse_smf(mid)
    except SMFError as e:
        print(f"[ERROR] 转出来的 .mid 读不了: {e}")
        return EXIT_FAIL
    try:
        bp_info = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        bp_info = {}

    manifest = {
        "tool": "audio_to_midi.audio2midi", "version": TOOL_VERSION, "engine": "basic-pitch（独立环境）",
        "engine_python": str(bp), "created": now_iso(),
        "params": {"onset_threshold": a.onset_threshold, "frame_threshold": a.frame_threshold, "min_note_ms": a.min_note_ms,
                   "melodia_trick": bool(a.melodia_trick), "min_freq": a.min_freq, "max_freq": a.max_freq,
                   "midi_tempo": a.midi_tempo},
        "inputs": [{"path": str(src.resolve()), "name": src.name, "sha256": sha256_file(src)}],
        "outputs": [output_entry(mid, "midi"), output_entry(notes_csv, "notes-csv")],
        "result": {"notes": smf["n_notes"], "pitch_range": smf["pitch_range"], "duration_s": smf["duration_s"],
                   "basic_pitch": bp_info},
        "accuracy": f"{HINT_ONLY}：复音转写会有错音、漏音和泛音误判；整首混音比单件乐器差得多",
    }
    write_json(out / "audio2midi.json", manifest)
    print(f"MIDI: {mid}（{smf['n_notes']} 个音符，音域 {smf['pitch_range']}，{smf['duration_s']} s）")
    print(f"音符表: {notes_csv}")
    print(f"manifest: {out / 'audio2midi.json'}")
    print(f"注意：转写结果{HINT_ONLY}，用之前在钢琴卷帘里核对；单件乐器分轨（sp.py separate）最准。")
    return EXIT_OK


# ============================================================================ render-midi
def _sketch_voice(n: dict) -> int | None:
    """MIDI 音符 -> midi_sketch 的三种音色（钢琴 / 贝斯 / 旋律）；鼓通道返回 None。"""
    from midi_sketch import CH_BASS, CH_MELODY, CH_PIANO

    if n["ch"] == 9:
        return None
    prog = n.get("program", 0)
    if 32 <= prog <= 39 or (n["pitch"] < 48 and prog not in range(0, 8)):
        return CH_BASS
    if 40 <= prog <= 47 or 52 <= prog <= 55 or 56 <= prog <= 87 or 104 <= prog <= 111:
        return CH_MELODY  # 弦乐、人声合唱、铜管、木管、合成主音、民族乐器 -> 持续音色
    return CH_PIANO


def _drum_hit(pitch: int, vel: int, sr: int, rng) -> "np.ndarray":
    import numpy as np

    if pitch in (35, 36):  # kick
        n = int(0.35 * sr)
        t = np.arange(n) / sr
        f = 50 + 70 * np.exp(-t * 30)
        w = np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t * 9)
    elif pitch in (37, 38, 39, 40):  # snare / clap
        n = int(0.22 * sr)
        t = np.arange(n) / sr
        w = 0.7 * rng.standard_normal(n) * np.exp(-t * 18) + 0.4 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)
    elif pitch in (42, 44, 46, 51, 53, 59):  # hats / ride
        n = int((0.25 if pitch in (46, 51, 59) else 0.06) * sr)
        t = np.arange(n) / sr
        w = np.diff(rng.standard_normal(n + 1)) * 0.5 * np.exp(-t * (12 if pitch in (46, 51, 59) else 60))
    elif pitch in (49, 52, 55, 57):  # crash
        n = int(1.2 * sr)
        t = np.arange(n) / sr
        w = np.diff(rng.standard_normal(n + 1)) * 0.4 * np.exp(-t * 3)
    else:  # toms 和其他打击乐
        n = int(0.3 * sr)
        t = np.arange(n) / sr
        f0 = 80 + 4 * max(0, pitch - 40)
        w = np.sin(2 * np.pi * f0 * t) * np.exp(-t * 12) + 0.2 * rng.standard_normal(n) * np.exp(-t * 30)
    return w * (vel / 127.0)


def render_sketch(smf: dict, sr: int):
    """numpy 示意渲染：返回 (float32 (n, 2), 统计)。"""
    import numpy as np
    from midi_sketch import CH_BASS, CH_MELODY, CH_PIANO, _voice

    total = float(smf["duration_s"]) + 1.0
    n_out = max(1, int(round(total * sr)))
    out = np.zeros((n_out, 2))
    gain = {CH_PIANO: 0.22, CH_BASS: 0.5, CH_MELODY: 0.3, None: 0.5}
    rel = int(0.08 * sr)
    max_body = int(12.0 * sr)  # 单个音最多合成 12 秒（钢琴音色早就衰减完了），防止病态长音拖慢
    rng = np.random.default_rng(0)
    stats = {"tonal": 0, "drums": 0, "skipped": 0}
    for n in smf["notes"]:
        a = int(round(n["s0"] * sr))
        if a >= n_out:
            stats["skipped"] += 1
            continue
        pan_l = 0.5 + 0.18 * math.sin(n["ch"] * 1.7)  # 按通道散开一点声像
        v = _sketch_voice(n)
        if v is None:
            w = _drum_hit(n["pitch"], n["vel"], sr, rng) * gain[None]
            stats["drums"] += 1
        else:
            body = min(max_body, max(1, int(round((n["s1"] - n["s0"]) * sr))))
            L = min(body + rel, n_out - a)
            f = 440.0 * 2 ** ((n["pitch"] - 69) / 12)
            if f >= sr / 2:
                stats["skipped"] += 1
                continue
            w = _voice(v, f, L, sr, n["vel"]) * gain[v]
            if L > body:
                w[body:] *= np.linspace(1.0, 0.0, L - body)
            stats["tonal"] += 1
        L = min(len(w), n_out - a)
        out[a:a + L, 0] += w[:L] * pan_l
        out[a:a + L, 1] += w[:L] * (1.0 - pan_l)
    pk = float(np.max(np.abs(out)))
    if pk > 0:
        out *= 10 ** (-3.0 / 20) / pk  # 峰值归一到 -3 dBFS，之后再加 --gain
    return out.astype(np.float32), stats


def render_main(argv=None) -> int:
    """sp.py render-midi"""
    _utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py render-midi",
                                 description="把 .mid 渲染成 WAV：FluidSynth + SoundFont；缺一样就退回示意音色（numpy）")
    ap.add_argument("midi", help="输入 .mid / .midi")
    ap.add_argument("--out", required=True, help="输出 WAV 路径；给目录时写成 <目录>\\<名>.wav")
    ap.add_argument("--soundfont", help="SoundFont（.sf2 / .sf3）；默认用 studio_tools.soundfont() 找到的第一个")
    ap.add_argument("--sr", type=int, default=48000, help="渲染采样率（合成用，不是重采样；默认 48000）")
    ap.add_argument("--gain", type=float, default=0.0, help="渲染后再加的增益 dB（默认 0；超过 0 dBFS 会自动压回 -1 dBFS）")
    ap.add_argument("--engine", choices=["auto", "fluidsynth", "sketch"], default="auto",
                    help="auto（默认）：有 FluidSynth 和音色库就用，否则示意音色；fluidsynth：缺了就报错退出码 3；sketch：只用示意音色")
    a = ap.parse_args(argv)

    import numpy as np

    from common import read_audio, write_wav

    src = Path(a.midi)
    if not src.is_file():
        print(f"[ERROR] 找不到 MIDI: {src}")
        return EXIT_INPUT
    if not 8000 <= a.sr <= 192000:
        print(f"[ERROR] --sr 要在 8000–192000 之间: {a.sr}")
        return EXIT_INPUT
    if not math.isfinite(a.gain) or abs(a.gain) > 48:
        print(f"[ERROR] --gain 要在 -48–48 dB 之间: {a.gain}")
        return EXIT_INPUT
    try:
        smf = parse_smf(src)
    except SMFError as e:
        print(f"[ERROR] 不是合法的 MIDI 文件: {e}")
        return EXIT_INPUT
    if smf["n_notes"] == 0:
        print("[ERROR] 这个 MIDI 里没有任何音符，渲染出来是静音，不渲染。")
        return EXIT_INPUT

    out = Path(a.out)
    if out.is_dir() or not out.suffix:
        out = out / f"{slugify(src.stem)}.wav"
    if out.suffix.lower() != ".wav":
        print(f"[ERROR] --out 要是 .wav（或目录）: {out}")
        return EXIT_INPUT
    out.parent.mkdir(parents=True, exist_ok=True)

    import studio_tools

    fs = studio_tools.tool("fluidsynth")
    sf2 = Path(a.soundfont) if a.soundfont else studio_tools.soundfont()
    if a.soundfont and not sf2.is_file():
        print(f"[ERROR] 找不到音色库: {sf2}")
        return EXIT_INPUT
    warnings: list[str] = list(smf["warnings"])
    engine = "sketch"
    if a.engine in ("auto", "fluidsynth") and fs and sf2:
        engine = "fluidsynth"
    elif a.engine == "fluidsynth":
        print(f"[ERROR] 指定了 --engine fluidsynth，但缺 {'FluidSynth' if not fs else 'SoundFont 音色库'}"
              f"（FluidSynth 默认位置 {studio_tools.studio_paths()['fluidsynth']}，音色库目录 {studio_tools.studio_paths()['soundfonts']}）。"
              "装法见 references/local-studio.md，要先经使用者同意。")
        return EXIT_TOOL
    elif a.engine == "auto":
        lack = "FluidSynth" if not fs else "SoundFont 音色库"
        warnings.append(f"没有 {lack}，退回示意音色")

    log_dir = out.parent / "logs"
    stats: dict = {}
    if engine == "fluidsynth":
        with tempfile.TemporaryDirectory(prefix="sp-render-") as td:
            tmp = Path(td) / "render.wav"
            tmp_mid = Path(td) / "in.mid"
            shutil.copyfile(src, tmp_mid)  # 纯 ASCII 路径，避开 FluidSynth 在 Windows 上的中文路径问题
            cmd = [fs, "-ni", "-T", "wav", "-O", "s24", "-r", str(a.sr), "-g", "0.5", "-F", tmp, sf2, tmp_mid]
            try:
                studio_tools.run_external(cmd, log_dir / f"{out.stem}.fluidsynth.log", timeout=1800)
                data, got_sr = read_audio(tmp)
                if got_sr != a.sr:
                    warnings.append(f"FluidSynth 输出采样率是 {got_sr}，不是要求的 {a.sr}；按实际值写出，不重采样")
                sr = got_sr
            except Exception as e:  # noqa: BLE001
                warnings.append(f"FluidSynth 渲染失败，退回示意音色: {str(e)[:300]}")
                engine = "sketch"
    if engine == "sketch":
        data, stats = render_sketch(smf, a.sr)
        sr = a.sr
    data = np.asarray(data, dtype=np.float64)
    if a.gain:
        data *= 10 ** (a.gain / 20)
    pk = float(np.max(np.abs(data))) if data.size else 0.0
    if pk > 1.0:
        data *= 10 ** (-1.0 / 20) / pk
        warnings.append(f"加了 {a.gain:+.1f} dB 后峰值超过 0 dBFS，已整体压回 -1 dBFS（没有削波）")
        pk = 10 ** (-1.0 / 20)
    if pk < 10 ** (-60 / 20):
        warnings.append("渲染结果几乎是静音（峰值低于 -60 dBFS），检查 MIDI 的力度和音色")
    write_wav(out, data.astype(np.float32), sr, "PCM_24")

    man_path = out.with_name(f"{out.stem}.render-midi.json")
    manifest = {
        "tool": "audio_to_midi.render_midi", "version": TOOL_VERSION, "created": now_iso(),
        "engine": "fluidsynth" if engine == "fluidsynth" else "sketch（示意音色）",
        "engine_note": None if engine == "fluidsynth" else SKETCH_NOTE,
        "params": {"sr": sr, "gain_db": a.gain, "engine_requested": a.engine, "subtype": "PCM_24"},
        "inputs": [{"path": str(src.resolve()), "name": src.name, "sha256": sha256_file(src)}]
        + ([{"path": str(Path(sf2).resolve()), "name": Path(sf2).name, "sha256": sha256_file(Path(sf2)), "role": "soundfont"}]
           if engine == "fluidsynth" else []),
        "midi": smf_summary(smf),
        "outputs": [output_entry(out, "rendered-wav")],
        "result": {"duration_s": round(data.shape[0] / sr, 3), "sample_rate": sr, "peak_dbfs": round(20 * math.log10(max(pk, 1e-12)), 2),
                   "sketch_stats": stats or None},
        "warnings": warnings,
    }
    write_json(man_path, manifest)
    print(f"WAV: {out}（{manifest['result']['duration_s']} s，{sr} Hz，24-bit，峰值 {manifest['result']['peak_dbfs']} dBFS）")
    print(f"引擎: {'FluidSynth + ' + Path(sf2).name if engine == 'fluidsynth' else SKETCH_NOTE}")
    print(f"MIDI: {smf['n_tracks']} 轨，{smf['n_notes']} 个音符（鼓 {smf['drum_notes']}），{smf['duration_s']} s")
    for w in warnings:
        print("  ⚠ " + w)
    print(f"manifest: {man_path}")
    return EXIT_OK


if __name__ == "__main__":
    if sys.argv[1:2] == ["render-midi"]:
        sys.exit(render_main(sys.argv[2:]))
    sys.exit(main())
