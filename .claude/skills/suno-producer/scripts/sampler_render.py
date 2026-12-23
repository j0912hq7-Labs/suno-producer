"""sampler_render.py — 用采样乐器把音符渲染成音频（后期层第 3 轮，2026-12-22）。给 instrument_upgrade.py 用，也能单独跑。

三条引擎，都在子进程里跑，主流程只看退出码和输出文件：
  dll          sfizz.dll 的 C 接口（ctypes，标准库），输出 32-bit float，能设标准音高，能列出不认识的 SFZ 指令。默认
  exe          sfizz_render.exe。只有 16-bit PCM：渲染前先把力度压低，渲染后量峰值，还顶到满刻度就再压一次重来
  fluidsynth   FluidSynth + SoundFont（.sf2 / .sf3），32-bit float；没有对应的 SFZ 乐器时用
dll 被系统拦住或崩了，auto 会退到 exe。工具不在就抛 ToolMissing（命令退出码 3），不下载、不安装。

用法
  python sampler_render.py render <输入.mid> --sfz <乐器.sfz> --out <输出.wav> [--sr 48000] [--engine auto|dll|exe] [--a4 440]
  python sampler_render.py probe <乐器.sfz> [--drums] [--json]      逐键试渲染：音域、八度、音准、起音延迟、不支持的指令
退出码  0 完成；1 渲染失败或结果不对；2 参数或输入有误；3 缺工具。

说明
  - 时间和音高都按音符自己的秒数和音高走，不量化。渲染是合成，不是重采样；采样率由调用方给（和原分轨一样）。
  - 接口照 sfizz 1.2.3 的 sfizz.h 写（BSD-2-Clause，SFZTools 项目）；FluidSynth 的选项照它的用户手册（LGPL-2.1，只当外部程序调用）。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import struct
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_TOOL = 0, 1, 2, 3
PPQ = 9600            # 120 BPM 下一个 tick 约 0.05 毫秒
HEADROOM_DB = -12.0   # dll 渲染时的整体音量：float 不会削波，留这点只是让数好看
EXE_VEL_SCALE = 0.7   # exe 只有 16-bit：力度先乘 0.7（r13 第 5.2 节：渲染前压低，渲染后只衰减不提升）
MAX_VOICES = 256      # sfizz 1.2.3 的上限


class RenderError(RuntimeError):
    """渲染失败，或渲染出来的东西不对。"""


class ToolMissing(RuntimeError):
    """缺外部工具、音色库。"""


# ============================================================ 子进程里跑的部分（只用标准库和 numpy）
def _worker(job_path: str) -> int:
    """读 job.json，用 sfizz.dll 渲染，写裸的 float32 交错数据和 info.json。"""
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    P, F, I = ctypes.c_void_p, ctypes.c_float, ctypes.c_int
    dll = ctypes.CDLL(job["dll"])

    def fn(name, res, *args):
        f = getattr(dll, name)
        f.restype, f.argtypes = res, list(args)
        return f

    create, free = fn("sfizz_create_synth", P), fn("sfizz_free", None, P)
    load = fn("sfizz_load_file", ctypes.c_bool, P, ctypes.c_char_p)
    s = create()
    if not s:
        print("sfizz_create_synth 返回空", file=sys.stderr)
        return 1
    fn("sfizz_set_sample_rate", None, P, F)(s, float(job["sr"]))
    block = int(job["block"])
    fn("sfizz_set_samples_per_block", None, P, I)(s, block)
    fn("sfizz_set_num_voices", None, P, I)(s, int(job["voices"]))
    fn("sfizz_enable_freewheeling", None, P)(s)
    fn("sfizz_set_sample_quality", None, P, I, I)(s, 1, int(job["quality"]))
    fn("sfizz_set_volume", None, P, F)(s, float(job["volume_db"]))
    sfz = Path(job["sfz"])
    os.chdir(sfz.parent)          # 相对路径只含文件名，绕开上级目录里的中文
    t0 = time.perf_counter()
    if not load(s, sfz.name.encode("mbcs" if os.name == "nt" else "utf-8", "replace")):
        print(f"sfizz 读不了这个 SFZ: {sfz}", file=sys.stderr)
        return 1
    load_s = time.perf_counter() - t0
    fn("sfizz_set_tuning_frequency", None, P, F)(s, float(job["a4"]))
    regions = int(fn("sfizz_get_num_regions", I, P)(s))
    samples = int(fn("sfizz_get_num_preloaded_samples", ctypes.c_size_t, P)(s))
    u = fn("sfizz_get_unknown_opcodes", P, P)(s)
    unknown = ctypes.string_at(u).decode("utf-8", "replace") if u else ""
    on = fn("sfizz_send_note_on", None, P, I, I, I)
    off = fn("sfizz_send_note_off", None, P, I, I, I)
    cc = fn("sfizz_send_cc", None, P, I, I, I)
    render = fn("sfizz_render_block", None, P, ctypes.POINTER(ctypes.POINTER(F)), I, I)
    ev = np.load(job["events"])   # 每行：样本位置、类型（0 cc，1 关，2 开）、a、b；已按时间排好
    n = int(job["frames"])
    buf = np.zeros((2, block), dtype=np.float32)
    ptr = (ctypes.POINTER(F) * 2)(*[buf[c].ctypes.data_as(ctypes.POINTER(F)) for c in range(2)])
    out = np.zeros((n, 2), dtype=np.float32)
    k, t1 = 0, time.perf_counter()
    for a in range(0, n, block):
        while k < len(ev) and ev[k, 0] < a + block:
            d = max(0, int(ev[k, 0]) - a)
            kind, p, v = int(ev[k, 1]), int(ev[k, 2]), int(ev[k, 3])
            (cc if kind == 0 else off if kind == 1 else on)(s, d, p, v)
            k += 1
        render(s, ptr, 2, block)
        m = min(block, n - a)
        out[a:a + m] = buf[:, :m].T
    free(s)
    out.tofile(job["out"])
    Path(job["info"]).write_text(json.dumps({
        "regions": regions, "samples": samples, "unknown_opcodes": [x for x in unknown.split(",") if x],
        "load_s": round(load_s, 2), "render_s": round(time.perf_counter() - t1, 2)}, ensure_ascii=False), encoding="utf-8")
    return 0


# ============================================================ 音符和 MIDI
def _clean_notes(notes) -> list[dict]:
    """整理成 {t0, t1, pitch, vel}：同一个音高上重叠的，前一个提前收掉；至少 5 毫秒长。"""
    rows = sorted(({"t0": max(0.0, float(n["t0"])), "t1": float(n["t1"]), "pitch": int(n["pitch"]), "vel": int(min(127, max(1, round(n.get("vel", 90)))))}
                   for n in notes), key=lambda n: (n["t0"], n["pitch"]))
    rows = [n for n in rows if 0 <= n["pitch"] <= 127]
    last: dict[int, dict] = {}
    for n in rows:
        n["t1"] = max(n["t1"], n["t0"] + 0.005)
        p = last.get(n["pitch"])
        if p is not None and p["t1"] > n["t0"] - 0.001:
            p["t1"] = max(p["t0"] + 0.001, n["t0"] - 0.001)
        last[n["pitch"]] = n
    return rows


def _vlq(v: int) -> bytes:
    out = [v & 0x7F]
    while v > 0x7F:
        v >>= 7
        out.append((v & 0x7F) | 0x80)
    return bytes(reversed(out))


def write_smf(notes, path, *, seconds: float | None = None, program: int | None = None, drum: bool = False, cc: dict | None = None,
              cents: float = 0.0) -> Path:
    """写一个标准 MIDI 文件（格式 0，120 BPM，9600 PPQ），时间误差不超过 0.03 毫秒。cents 用 RPN 1 写成通道精调（±100 音分）。"""
    ch = 9 if drum else 0
    tick = lambda t: int(round(t * 2 * PPQ))  # noqa: E731
    ev: list[tuple[int, int, bytes]] = [(0, 0, b"\xff\x51\x03" + (500000).to_bytes(3, "big"))]
    if program is not None and not drum:
        ev.append((0, 1, bytes([0xC0 | ch, program])))
    for k, v in (cc or {}).items():
        ev.append((0, 1, bytes([0xB0 | ch, int(k), int(v)])))
    if abs(cents) > 0.01:
        fine = int(round(8192 + 8192 * max(-100.0, min(99.99, cents)) / 100.0))
        for k, v in ((101, 0), (100, 1), (6, fine >> 7), (38, fine & 0x7F), (101, 127), (100, 127)):
            ev.append((0, 1, bytes([0xB0 | ch, k, v])))
    rows = _clean_notes(notes)
    for n in rows:
        ev.append((tick(n["t0"]), 3, bytes([0x90 | ch, n["pitch"], n["vel"]])))
        ev.append((max(tick(n["t0"]) + 1, tick(n["t1"])), 2, bytes([0x80 | ch, n["pitch"], 64])))
    ev.sort(key=lambda e: (e[0], e[1]))
    end = max([e[0] for e in ev] + [tick(seconds or 0.0)])
    data, prev = b"", 0
    for t, _, b in ev:
        data += _vlq(t - prev) + b
        prev = t
    data += _vlq(end - prev) + b"\xff\x2f\x00"
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, PPQ) + b"MTrk" + struct.pack(">I", len(data)) + data)
    return path


def load_notes(path) -> tuple[list[dict], dict]:
    """读标准 MIDI 文件，返回音符 {t0, t1, pitch, vel, ch, program}（秒）和摘要。格式错误抛 audio_to_midi.SMFError。"""
    _here()
    from audio_to_midi import parse_smf, smf_summary

    smf = parse_smf(path)
    return [{"t0": n["s0"], "t1": n["s1"], "pitch": n["pitch"], "vel": n["vel"], "ch": n["ch"], "program": n["program"]} for n in smf["notes"]], smf_summary(smf)


# ============================================================ 渲染
def _here() -> None:
    h = str(Path(__file__).resolve().parent)
    if h not in sys.path:
        sys.path.insert(0, h)


def _events(rows: list[dict], sr: int, cc: dict | None) -> np.ndarray:
    ev = [(0, 0, int(k), int(v)) for k, v in (cc or {}).items()]
    for n in rows:
        a = int(round(n["t0"] * sr))
        ev += [(a, 2, n["pitch"], n["vel"]), (max(a + 1, int(round(n["t1"] * sr))), 1, n["pitch"], 0)]
    ev.sort(key=lambda e: (e[0], e[1]))
    return np.array(ev, dtype=np.int64).reshape(-1, 4)


def _peak_db(y) -> float:
    return 20.0 * math.log10(max(float(np.max(np.abs(y))) if np.size(y) else 0.0, 1e-9))


def dll_path() -> Path | None:
    _here()
    import studio_tools

    exe = studio_tools.tool("sfizz")
    if exe is None:
        return None
    lib = exe.with_name("sfizz.dll" if os.name == "nt" else "libsfizz.so")
    return lib if lib.is_file() else None


def _run_dll(rows, sfz: Path, sr: int, frames: int, td: Path, *, a4, cc, volume_db, voices, quality, log) -> tuple[np.ndarray, dict]:
    import studio_tools

    lib = dll_path()
    if lib is None:
        raise ToolMissing("没有 sfizz.dll")
    np.save(td / "ev.npy", _events(rows, sr, cc))
    job = {"dll": str(lib), "sfz": str(sfz), "sr": sr, "frames": frames, "block": 1024, "voices": voices, "quality": quality, "volume_db": volume_db,
           "a4": a4, "events": str(td / "ev.npy"), "out": str(td / "out.f32"), "info": str(td / "info.json")}
    (td / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    studio_tools.run_external([sys.executable, "-I", str(Path(__file__).resolve()), "--worker", str(td / "job.json")], log, timeout=1800)
    y = np.fromfile(td / "out.f32", dtype=np.float32).reshape(-1, 2).astype(np.float64)
    return y, json.loads((td / "info.json").read_text(encoding="utf-8"))


def _run_exe(rows, sfz: Path, sr: int, frames: int, td: Path, *, cc, voices, log) -> tuple[np.ndarray, dict]:
    import common
    import studio_tools

    exe = studio_tools.tool("sfizz")
    if exe is None:
        raise ToolMissing("没有 sfizz_render（studio_tools 的键 sfizz）")
    scale, tries = EXE_VEL_SCALE, []
    for _ in range(4):
        mid = write_smf([{**n, "vel": max(1, round(n["vel"] * scale))} for n in rows], td / "in.mid", seconds=frames / sr, cc=cc)
        studio_tools.run_external([exe, "--sfz", sfz, "--midi", mid, "--wav", td / "out.wav", "-s", str(sr), "-q", "3", "-p", str(min(voices, MAX_VOICES)), "--use-eot"],
                                  log, timeout=1800, cwd=td)
        y, got = common.read_audio(td / "out.wav")
        if got != sr:
            raise RenderError(f"sfizz_render 输出采样率是 {got}，要的是 {sr}")
        pk = _peak_db(y)
        tries.append({"vel_scale": round(scale, 3), "peak_dbfs": round(pk, 2)})
        if pk < -0.1:
            break
        scale *= 0.6
    else:
        raise RenderError(f"力度压到 {scale:.2f} 倍还是顶到满刻度，16-bit 渲染会削波")
    return y.astype(np.float64), {"tries": tries, "vel_scale": round(scale, 3), "note": "16-bit PCM，力度压低过，音色可能落到更轻的那一层"}


def _run_fluid(rows, sf2: Path, sr: int, frames: int, td: Path, *, a4, cc, program, drum, log) -> tuple[np.ndarray, dict]:
    import common
    import studio_tools

    fs = studio_tools.tool("fluidsynth")
    if fs is None:
        raise ToolMissing("没有 FluidSynth（studio_tools 的键 fluidsynth）")
    mid = write_smf(rows, td / "in.mid", seconds=frames / sr, program=program, drum=drum, cc=cc, cents=1200.0 * math.log2(a4 / 440.0))
    gain = 0.4
    studio_tools.run_external([fs, "-ni", "-q", "-R", "0", "-C", "0", "-T", "wav", "-O", "float", "-r", str(sr), "-g", str(gain), "-F", td / "out.wav", sf2, mid], log, timeout=1800)
    y, got = common.read_audio(td / "out.wav")
    if got != sr:
        raise RenderError(f"FluidSynth 输出采样率是 {got}，要的是 {sr}")
    return y.astype(np.float64), {"soundfont": sf2.name, "program": program, "gain": gain}


def render(notes, sr: int, seconds: float, *, sfz=None, soundfont=None, engine: str = "auto", a4: float = 440.0, cc: dict | None = None,
           program: int = 0, drum: bool = False, volume_db: float = HEADROOM_DB, voices: int = MAX_VOICES, quality: int = 3, log=None) -> tuple[np.ndarray, dict]:
    """渲染一串音符，返回 (float64 (n, 2), info)。n = round(seconds × sr)，第 0 个样本就是第 0 秒。

    notes 是 [{t0, t1, pitch, vel}]（秒）。给了 sfz 用 sfizz，没给用 FluidSynth 和 SoundFont。a4 是标准音的频率。
    结果几乎没有声音、有非有限数、或 16-bit 顶到满刻度都算失败（RenderError）。"""
    _here()
    import studio_tools

    rows = _clean_notes(notes)
    if not rows:
        raise RenderError("没有音符可以渲染")
    sr, frames = int(sr), int(round(float(seconds) * sr))
    if frames <= 0:
        raise RenderError("渲染长度要大于 0")
    log = Path(log) if log else None
    order = {"auto": ["dll", "exe"], "dll": ["dll"], "exe": ["exe"], "fluidsynth": ["fluidsynth"]}[engine]
    if sfz is None:
        order = ["fluidsynth"]
        sf2 = Path(soundfont) if soundfont else studio_tools.soundfont()
        if sf2 is None or not sf2.is_file():
            raise ToolMissing("没有 SoundFont 音色库（studio_tools 的键 soundfonts）")
    else:
        sfz = Path(sfz).resolve()
        if not sfz.is_file():
            raise ToolMissing(f"找不到采样乐器: {sfz}")
    errs, t0 = [], time.perf_counter()
    for eng in order:
        with tempfile.TemporaryDirectory(prefix="sp-sampler-") as td:
            try:
                if eng == "dll":
                    y, info = _run_dll(rows, sfz, sr, frames, Path(td), a4=a4, cc=cc, volume_db=volume_db, voices=voices, quality=quality, log=log)
                elif eng == "exe":
                    y, info = _run_exe(rows, sfz, sr, frames, Path(td), cc=cc, voices=voices, log=log)
                    if abs(1200 * math.log2(a4 / 440.0)) > 1:
                        info["a4_ignored"] = True
                else:
                    y, info = _run_fluid(rows, sf2, sr, frames, Path(td), a4=a4, cc=cc, program=program, drum=drum, log=log)
            except ToolMissing as e:
                errs.append(e)
                continue
            except (RuntimeError, OSError, ValueError) as e:
                if isinstance(e, RenderError) and eng == order[-1]:
                    raise
                errs.append(RenderError(f"{eng}: {str(e)[-600:]}"))
                continue
        if y.shape[0] < frames:
            y = np.vstack([y, np.zeros((frames - y.shape[0], y.shape[1]))])
        y = np.repeat(y, 2, axis=1) if y.shape[1] == 1 else y[:, :2]
        y = y[:frames]
        if not np.all(np.isfinite(y)):
            raise RenderError(f"{eng} 渲染结果里有非有限数")
        pk = _peak_db(y)
        if pk < -90.0:
            raise RenderError(f"{eng} 渲染出来几乎没有声音（峰值 {pk:.1f} dBFS）：音符可能都在这件乐器的音域外")
        info.update(engine=eng, notes=len(rows), frames=frames, sample_rate=sr, a4_hz=round(a4, 3), peak_dbfs=round(pk, 2), seconds_used=round(time.perf_counter() - t0, 2))
        if errs:
            info["fallback_from"] = [str(e)[:300] for e in errs]
        return y, info
    if errs and all(isinstance(e, ToolMissing) for e in errs):
        raise ToolMissing("；".join(str(e) for e in errs))
    raise RenderError("；".join(str(e) for e in errs))


# ============================================================ 音色映射
CATALOG = Path(__file__).resolve().parent.parent / "references" / "post" / "upgrade" / "instruments.yaml"


def load_catalog(path=None) -> dict:
    """读音色映射。返回 {id: 条目}，外加 "_broken"（不能用的）。"""
    import yaml

    d = yaml.safe_load(Path(path or CATALOG).read_text(encoding="utf-8-sig")) or {}
    out = {e["id"]: e for e in d.get("instruments") or []}
    out["_broken"] = d.get("broken") or []
    return out


def library_damage(sfz, limit: int = 60) -> dict:
    """抽查这件乐器旁边的 WAV：文件长度和 RIFF 头对不上，多半是取库时被转了换行符，渲出来是噪声。返回 {checked, bad, example}。"""
    root = Path(sfz).resolve().parent
    root = root.parent if root.name.lower() == "programs" else root
    files = sorted(root.rglob("*.wav"))
    files = files[:: max(1, len(files) // limit)]
    bad = []
    for f in files:
        with open(f, "rb") as h:
            head = h.read(12)
        n = struct.unpack("<I", head[4:8])[0] + 8 if len(head) == 12 else 0
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE" or abs(n - f.stat().st_size) > 1:
            bad.append(f.name)
    return {"checked": len(files), "bad": len(bad), "example": bad[0] if bad else None}


def resolve_instrument(entry: dict) -> dict:
    """映射里的一条 → render 的参数（sfz 或 soundfont）。库不在抛 ToolMissing，库坏了抛 RenderError。"""
    _here()
    import studio_tools

    if entry.get("path_key") == "soundfonts":
        sf2 = studio_tools.soundfont()
        if sf2 is None:
            raise ToolMissing("没有 SoundFont 音色库（studio_tools 的键 soundfonts）")
        return {"soundfont": sf2, "program": int(entry.get("program", 0)), "drum": entry.get("role") == "drums"}
    root = studio_tools.tool(entry.get("path_key", "sfz_library"))
    p = Path(root) / entry["file"] if root else None
    if p is None or not p.is_file():
        raise ToolMissing(f"音色库里没有 {entry['file']}（studio_tools 的键 {entry.get('path_key', 'sfz_library')}）")
    dmg = library_damage(p)
    if dmg["bad"] > 0.05 * max(1, dmg["checked"]):
        raise RenderError(f"{entry['id']} 的采样文件坏了：抽查 {dmg['checked']} 个，{dmg['bad']} 个的长度和 RIFF 头对不上（例如 {dmg['example']}），渲出来会是噪声。要重新取一次这个库")
    return {"sfz": p, "cc": {int(k): int(v) for k, v in (entry.get("cc") or {}).items()} or None}


# ============================================================ 试渲染
def onset_index(y, frac: float = 0.1) -> int | None:
    """第一次超过峰值 frac 倍的样本位置。"""
    m = np.max(np.abs(np.atleast_2d(y.T).T), axis=1)
    pk = float(m.max()) if m.size else 0.0
    return int(np.argmax(m >= frac * pk)) if pk > 1e-6 else None


def probe(sfz, sr: int = 48000, *, keys=None, drums: bool = False, engine: str = "auto", cc: dict | None = None) -> dict:
    """逐键试渲染一件乐器。返回能响的键、八度偏移、音准（音分）、起音延迟、力度响应、不支持的指令。"""
    _here()
    from fx_space import track_f0

    keys = list(keys if keys is not None else (range(35, 60) if drums else range(21, 109)))
    step, hold = 1.6, 1.0
    notes = [{"t0": 0.05 + i * step, "t1": 0.05 + i * step + hold, "pitch": k, "vel": 100} for i, k in enumerate(keys)]
    y, info = render(notes, sr, len(keys) * step + 0.5, sfz=sfz, engine=engine, cc=cc)
    ok, octs, cents, lat, levels = [], [], [], [], {}
    for i, k in enumerate(keys):
        a = int((0.05 + i * step) * sr)
        seg = y[a:a + int(hold * sr)]
        pk = _peak_db(seg)
        if pk < -70:
            continue
        ok.append(k)
        levels[k] = round(pk, 1)
        on = onset_index(seg)
        lat.append(1000.0 * (on or 0) / sr)
        if drums:
            continue
        f = 440.0 * 2 ** ((k - 69) / 12)
        t, f0, conf = track_f0(seg[int(0.08 * sr):int(0.8 * sr)], sr, max(22.0, f / 2.4), min(5000.0, f * 2.4))
        good = np.isfinite(f0) & (conf > 0.8)
        if good.sum() >= 20:
            d = 12 * math.log2(float(np.median(f0[good])) / f)
            o = int(round(d / 12))
            octs.append(o)
            cents.append(100 * (d - 12 * o))
    mid = ok[len(ok) // 2] if ok else keys[len(keys) // 2]
    vels = [20, 45, 70, 95, 120]
    dyn = {}
    if ok:
        try:
            z, _ = render([{"t0": 0.05 + j * step, "t1": 0.05 + j * step + hold, "pitch": mid, "vel": v} for j, v in enumerate(vels)], sr, len(vels) * step + 0.5, sfz=sfz, engine=engine, cc=cc)
            dyn = {v: round(_peak_db(z[int((0.05 + j * step) * sr):int((0.05 + j * step + hold) * sr)]), 1) for j, v in enumerate(vels)}
        except RenderError as e:
            dyn = {"error": str(e)[:200]}
    r1 = lambda v: round(float(v), 1)  # noqa: E731
    return {"sfz": Path(sfz).name, "engine": info["engine"], "regions": info.get("regions"), "samples": info.get("samples"), "load_s": info.get("load_s"),
            "unknown_opcodes": info.get("unknown_opcodes"), "keys_ok": ok, "range": [min(ok), max(ok)] if ok else None, "holes": [k for k in range(min(ok), max(ok)) if k not in ok and k in keys] if ok else [],
            "octave": int(np.median(octs)) if octs else None, "octave_agree": r1(100 * np.mean(np.array(octs) == int(np.median(octs)))) if octs else None,
            "cents_median": r1(np.median(cents)) if cents else None, "cents_spread": r1(np.percentile(np.abs(np.array(cents) - np.median(cents)), 90)) if cents else None,
            "onset_ms_median": r1(np.median(lat)) if lat else None, "onset_ms_max": r1(np.max(lat)) if lat else None, "vel_peak_db": dyn, "peak_dbfs": info["peak_dbfs"], "levels": levels}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--worker"]:
        return _worker(argv[1])
    _here()
    import common

    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sampler_render.py", description="用采样乐器把 MIDI 渲染成音频；逐键试一件 SFZ 乐器")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("render", help="渲染一个 MIDI")
    r.add_argument("midi")
    r.add_argument("--sfz", help="SFZ 乐器；不写就用 FluidSynth 和 SoundFont")
    r.add_argument("--out", required=True)
    r.add_argument("--sr", type=int, default=48000)
    r.add_argument("--engine", choices=["auto", "dll", "exe", "fluidsynth"], default="auto")
    r.add_argument("--a4", type=float, default=440.0)
    r.add_argument("--program", type=int, default=0, help="FluidSynth 用的音色号 0–127")
    p = sub.add_parser("probe", help="逐键试渲染一件 SFZ 乐器")
    p.add_argument("sfz")
    p.add_argument("--drums", action="store_true")
    p.add_argument("--engine", choices=["auto", "dll", "exe"], default="auto")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd is None:
        ap.print_help()
        return EXIT_INPUT
    try:
        if a.cmd == "probe":
            res = probe(a.sfz, drums=a.drums, engine=a.engine)
            print(json.dumps(res, ensure_ascii=False, indent=None if a.json else 1))
            return EXIT_OK
        if not Path(a.midi).is_file():
            print(f"找不到 MIDI: {a.midi}")
            return EXIT_INPUT
        from audio_to_midi import SMFError

        try:
            notes, summ = load_notes(a.midi)
        except SMFError as e:
            print(f"不是合法的 MIDI 文件: {e}")
            return EXIT_INPUT
        if not notes:
            print("这个 MIDI 里没有音符")
            return EXIT_INPUT
        y, info = render(notes, a.sr, summ["duration_s"] + 2.0, sfz=a.sfz, engine=a.engine, a4=a.a4, program=a.program, drum=summ["drum_notes"] > len(notes) / 2)
        common.write_wav(Path(a.out), y.astype(np.float32), a.sr, "FLOAT")
        common.write_json(Path(a.out).with_suffix(".sampler.json"), {"tool": "sampler_render.py", "created": common.now_iso(), "input": {"path": a.midi, "sha256": common.sha256_file(Path(a.midi))},
                                                                    "sfz": a.sfz, "info": info})
        print(f"写出 {a.out}（{info['engine']}，{info['notes']} 个音符，峰值 {info['peak_dbfs']} dBFS，{info['seconds_used']} 秒）")
        return EXIT_OK
    except ToolMissing as e:
        print(f"缺工具或音色库: {e}")
        return EXIT_TOOL
    except RenderError as e:
        print(f"渲染失败: {e}")
        return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
