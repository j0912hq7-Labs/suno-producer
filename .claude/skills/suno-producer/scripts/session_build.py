"""把一组分轨、采样、MIDI 组装成 REAPER 多轨工程（sp.py session），可选用 REAPER 命令行渲染。

分轨可以是本地分离出来的（sp.py separate）、Suno 下载的、切出来的采样，也可以是 chords.mid 这类 MIDI。
不重采样：采样率不同的文件直接放进同一个工程，由 REAPER 实时处理；工程采样率取多数文件的采样率。

用法:
    sp.py session --out <工程.rpp> [--from <目录>]... [--track 文件[=轨名][@偏移秒][:音量dB]]...
                  [--midi 文件.mid[=轨名]]... [--bpm N] [--title 名]
                  [--copy-media] [--no-reasynth] [--render [--render-out <wav>] [--render-timeout 秒]
                  [--reaper-config private|user]]

    --from 目录    目录里的音频（和 .mid）按文件名认轨：后缀 _vocals、_drums、_bass、_guitar、_piano、_other、
                   _instrumental，Suno 分轨的 “(Drums)” 括号名，或 05_stems 的 lead_vocals.wav 这类角色名。
                   按固定顺序和颜色排轨；instrumental（或整曲 mix）和分乐器轨同时存在时默认静音，避免重复。
    --track        单独加一条：文件=轨名@偏移秒:音量dB，三项都可省。偏移可写秒数或 mm:ss；负偏移表示从文件里
                   跳过这么多秒再从 0 开始放。例：--track "D:/x/拍手.wav=Clap@12.5:-6"
    --midi         MIDI 轨（SOURCE MIDI 指向 .mid 文件）。默认挂 REAPER 自带的 ReaSynth；--no-reasynth 不挂，
                   这时 MIDI 轨没有声音，要在 REAPER 里手动挂乐器。
    --bpm          工程速度。不写时取第一个 MIDI 文件里的速度，没有 MIDI 时 120。
    --copy-media   把音频和 MIDI 复制进 <工程目录>/media/（工程可以整个搬走）；默认原地引用（绝对路径）。
                   不是 WAV 的音频一律解码成同采样率 WAV 放进 media/（只有 WAV 源经过 REAPER 实测）。
    --render       写完工程后用 reaper.exe -nosplash -renderproject 渲染一次（WAV 24-bit，工程采样率），
                   核对文件存在、时长等于最长轨、不是静音。默认用渲染专用的 REAPER 配置（-cfgfile，放在
                   %TEMP% 下的 suno-reaper-render-cfg 目录），避开“还没选音频设备”对话框，不改你自己的 REAPER 设置。

输出: 工程 .rpp；同目录的 session.json（轨清单、偏移、采样率、渲染结果；同目录已有别的工程的
session.json 时改写成 <工程名>.session.json）。
退出码: 0 完成；1 渲染失败或渲染结果不对；2 参数或输入有误；4 要渲染但找不到 REAPER。
"""
from __future__ import annotations

import argparse
import math
import re
import shutil
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np  # noqa: E402

from common import AUDIO_EXTS, db, now_iso, read_audio, read_json, same_file, sha256_file, write_json, write_wav  # noqa: E402same_file
from pack_project import build_rpp, esc, guid, parse_time, rgb  # noqa: E402
from separate import _reconfigure_streams  # noqa: E402
import studio_tools as st  # noqa: E402

MIDI_DEFAULT_DB = -12.0  # --midi 加进来的轨的默认推子

MIDI_EXTS = {".mid", ".midi"}
# (角色, 轨名, 颜色, 文件名里的写法)。顺序就是工程里的排轨顺序。
ROLES: list[tuple[str, str, tuple[int, int, int], str]] = [
    ("vocals", "Vocals", (235, 87, 87), r"(?:(?:lead|main)[ _-]*)?(?:vocals?|vox)|singer|人声|主唱"),
    ("backing_vocals", "Backing Vocals", (242, 153, 74), r"(?:backing|background)[ _-]*(?:vocals?|vox)|bgv|harmon(?:y|ies)|和声|伴唱"),
    ("drums", "Drums", (47, 128, 237), r"drums?|drum[ _-]*kit|鼓|鼓组"),
    ("percussion", "Percussion", (86, 204, 242), r"percussion|perc|打击乐"),
    ("bass", "Bass", (39, 174, 96), r"bass(?:[ _-]*guitar)?|贝斯|低音"),
    ("guitar", "Guitar", (187, 107, 217), r"(?:(?:lead|rhythm|acoustic|electric)[ _-]*)?guitars?|吉他"),
    ("piano", "Piano / Keys", (242, 201, 76), r"piano|keyboards?|keys|钢琴|键盘"),
    ("strings", "Strings", (155, 81, 224), r"strings?|弦乐"),
    ("brass", "Brass", (255, 159, 67), r"brass|铜管"),
    ("woodwinds", "Woodwinds", (111, 207, 151), r"woodwinds?|木管"),
    ("synth", "Synth", (45, 156, 219), r"(?:(?:lead|pad)[ _-]*)?synths?|synthesi[sz]ers?|合成器"),
    ("fx", "FX", (160, 160, 160), r"fx|effects?|sfx|音效"),
    ("other", "Other", (130, 130, 130), r"others?|其他"),
    ("sample", "Sample", (200, 160, 120), r"samples?|chops?|loops?|采样|切片"),
    ("midi", "MIDI", (100, 200, 180), r"chords?|midi|melody|和弦|旋律"),
    ("instrumental", "Instrumental", (90, 90, 90), r"instrumental|inst|no[ _-]*vocals?|karaoke|accompaniment|伴奏"),
    ("residual_vocals", "Residual Vocals (check)", (150, 90, 90), r"residual[ _-]*vocals?"),
    ("mix", "Mix (reference)", (110, 110, 110), r"(?:full[ _-]*)?mix|original|master|整曲|原曲"),
]
ROLE_INDEX = {r[0]: i for i, r in enumerate(ROLES)}
ROLE_LABEL = {r[0]: r[1] for r in ROLES}
ROLE_RGB = {r[0]: r[2] for r in ROLES}
ROLE_RE = [(r[0], re.compile(r[3], re.I)) for r in ROLES]
PARTS = {"drums", "percussion", "bass", "guitar", "piano", "strings", "brass", "woodwinds", "synth", "fx", "other"}
BRACKET_RE = re.compile(r"[\(\[（【]([^\)\]）】]+)[\)\]）】]\s*$")

# REAPER 渲染设置：WAV 24-bit（RENDER_CFG 是 REAPER 的 WAV 输出配置 base64：'evaw' + 位深 24），工程采样率，整个工程，无尾巴。
# 2026-11-21 本机 REAPER 7.84 实测，见 session.json 的 render 段。
RENDER_CFG_WAV24 = "ZXZhdxgAAQ=="
REASYNTH_NAME = "VSTi: ReaSynth (Cockos)"
REASYNTH_DLL = "reasynth.dll"
REASYNTH_ID = 1919251321  # 'resy'，来自 REAPER 的 reaper-vstplugins64.ini
REASYNTH_VST3ID = "56535472657379726561737974680000"  # "VSTresyreasynth"，REAPER 给 VST2 插件的 16 字节标识
SILENT_PEAK_DB = -60.0


# --------------------------------------------------------------------------------------------- classify
def classify(stem: str, audio: bool = True) -> str | None:
    """按文件名认角色。音频文件不会被认成 midi（chords.wav 是音频，不是 MIDI）。"""
    cands = []
    m = BRACKET_RE.search(stem)
    if m:
        cands.append(m.group(1))
    cands.append(stem)
    toks = [t for t in re.split(r"[\s_\-–—]+", stem) if t]
    if len(toks) >= 2:
        cands.append("_".join(toks[-2:]))
    if toks:
        cands.append(toks[-1])
    for c in cands:
        c = re.sub(r"[\s_\-]*stems?$", "", c.strip(), flags=re.I).strip()
        if not c:
            continue
        for role, rx in ROLE_RE:
            if audio and role == "midi":
                continue
            if rx.fullmatch(c):
                return role
    return None


# --------------------------------------------------------------------------------------------- MIDI
def _varlen(b: bytes, i: int) -> tuple[int, int]:
    v = 0
    for _ in range(4):
        c = b[i]
        i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            return v, i
    raise ValueError("变长数超过 4 字节")


def midi_info(path: Path) -> dict:
    """标准库解析 SMF：格式、轨数、PPQ、最后一个事件的 tick、速度事件、音符数。"""
    data = Path(path).read_bytes()
    if data[:4] != b"MThd" or len(data) < 14:
        raise ValueError("不是标准 MIDI 文件（没有 MThd 头）")
    hlen = struct.unpack(">I", data[4:8])[0]
    fmt, ntrk, div = struct.unpack(">HHH", data[8:14])
    if div & 0x8000:
        raise ValueError("SMPTE 时间码格式的 MIDI 不支持")
    pos = 8 + hlen
    end_tick, notes, note_tracks, tempos, tracks = 0, 0, 0, [], 0
    try:
        while pos + 8 <= len(data):
            cid, clen = data[pos:pos + 4], struct.unpack(">I", data[pos + 4:pos + 8])[0]
            body = data[pos + 8:pos + 8 + clen]
            pos += 8 + clen
            if cid != b"MTrk":
                continue
            tracks += 1
            i = tick = status = tn = 0
            while i < len(body):
                d, i = _varlen(body, i)
                tick += d
                b = body[i]
                if b == 0xFF:
                    typ = body[i + 1]
                    ln, i = _varlen(body, i + 2)
                    payload = body[i:i + ln]
                    i += ln
                    if typ == 0x51 and ln == 3:
                        tempos.append((tick, 60_000_000 / int.from_bytes(payload, "big")))
                    if typ == 0x2F:
                        break
                elif b in (0xF0, 0xF7):
                    ln, i = _varlen(body, i + 1)
                    i += ln
                else:
                    if b & 0x80:
                        status = b
                        i += 1
                    hi = status & 0xF0
                    n = 1 if hi in (0xC0, 0xD0) else 2
                    ev = body[i:i + n]
                    i += n
                    if hi == 0x90 and len(ev) == 2 and ev[1] > 0:
                        tn += 1
            end_tick = max(end_tick, tick)
            notes += tn
            note_tracks += 1 if tn else 0
    except IndexError as e:
        raise ValueError("MIDI 文件被截断或格式不对") from e
    return {"format": fmt, "tracks": tracks, "ppq": div, "end_tick": end_tick, "tempos": tempos, "notes": notes,
            "note_tracks": note_tracks}


# --------------------------------------------------------------------------------------------- spec parsing
_SPEC_RE = re.compile(r"^(?P<file>.+?)(?:=(?P<name>[^=@]*?))?(?:@(?P<off>-?[\d:.：]+))?(?::(?P<vol>[-+]?\d+(?:\.\d+)?))?$")


def parse_track_spec(spec: str) -> dict:
    """文件[=轨名][@偏移秒][:音量dB]。整串就是一个存在的文件时不拆（文件名里有 = 或 @ 也不会误拆）。"""
    if Path(spec).is_file():
        return {"file": Path(spec), "name": None, "offset": 0.0, "vol_db": 0.0}
    m = _SPEC_RE.match(spec)
    if not m or not Path(m.group("file")).is_file():
        raise ValueError(f"找不到文件，或写法不对（文件[=轨名][@偏移秒][:音量dB]）: {spec}")
    off = 0.0
    if m.group("off"):
        raw = m.group("off")
        neg = raw.startswith("-")
        t = parse_time(raw.lstrip("-"))
        if t is None:
            raise ValueError(f"偏移看不懂: {raw}（写秒数或 mm:ss）")
        off = -t if neg else t
    vol = float(m.group("vol")) if m.group("vol") else 0.0
    if not math.isfinite(vol) or vol > 24 or vol < -96:
        raise ValueError(f"音量 {vol} dB 超出 -96…+24")
    return {"file": Path(m.group("file")), "name": (m.group("name") or None), "offset": off, "vol_db": vol}


def parse_midi_spec(spec: str) -> dict:
    if Path(spec).is_file():
        return {"file": Path(spec), "name": None}
    if "=" in spec:
        f, name = spec.rsplit("=", 1)
        if Path(f).is_file():
            return {"file": Path(f), "name": name or None}
    raise ValueError(f"找不到 MIDI 文件: {spec}")


# --------------------------------------------------------------------------------------------- rpp
def item_block(it: dict, iid: int) -> str:
    src_type = "MIDI" if it["kind"] == "midi" else "WAVE"
    return (f'    <ITEM\n      POSITION {it["position"]:.6f}\n      SNAPOFFS 0\n      LENGTH {it["length"]:.6f}\n      LOOP 0\n'
            f'      ALLTAKES 0\n      MUTE 0 0\n      SEL 0\n      IGUID {guid()}\n      IID {iid}\n'
            f'      NAME "{esc(it["item_name"])}"\n      VOLPAN 1 0 1 -1\n      SOFFS {it["soffs"]:.6f}\n'
            f'      PLAYRATE 1 1 0 -1 0 0.0025\n      CHANMODE 0\n      GUID {guid()}\n'
            f'      <SOURCE {src_type}\n        FILE "{esc(it["rpp_file"])}"\n      >\n    >\n')


def _vst2_state_lines(unique_id: int) -> list[str]:
    """REAPER 的 VST2 状态块：插件 ID、魔数 0xFEED5EEF、0 个输入、2 个输出（声道掩码 1、2）、插件自身数据长度 0
    （用插件默认参数），最后一行是预设名。2026-11-21 实测：没有这两行时 REAPER 不实例化 ReaSynth，MIDI 轨渲染是静音；
    有这两行时 ReaSynth 用默认音色出声。"""
    import base64

    hdr = struct.pack("<II", unique_id, 0xFEED5EEF) + struct.pack("<i", 0) + struct.pack("<i", 2) + struct.pack("<qq", 1, 2) \
        + struct.pack("<iii", 0, 1, 0x100000)
    return [base64.b64encode(hdr).decode("ascii"), base64.b64encode(b"\x00Program 1\x00\x10\x00\x00\x00").decode("ascii")]


def reasynth_chain() -> str:
    state = "".join(f"        {line}\n" for line in _vst2_state_lines(REASYNTH_ID))
    return (f'    <FXCHAIN\n      SHOW 0\n      LASTSEL 0\n      DOCKED 0\n      BYPASS 0 0 0\n'
            f'      <VST "{REASYNTH_NAME}" {REASYNTH_DLL} 0 "" {REASYNTH_ID}<{REASYNTH_VST3ID}> ""\n{state}      >\n'
            f'      FLOATPOS 0 0 0 0\n      FXID {guid()}\n      WAK 0 0\n    >\n')


def track_block(t: dict, iid0: int) -> tuple[str, int]:
    vol = 10 ** (t["vol_db"] / 20.0)
    s = (f'  <TRACK {guid()}\n    NAME "{esc(t["name"])}"\n    PEAKCOL {t["color"]}\n    BEAT -1\n    AUTOMODE 0\n'
         f'    VOLPAN {vol:.6f} 0 -1 -1 1\n    MUTESOLO {1 if t["muted"] else 0} 0 0\n    IPHASE 0\n    ISBUS 0 0\n'
         f'    BUSCOMP 0 0 0 0 0\n    SHOWINMIX 1 0.6667 0.5 1 0.5 0 -1 0\n    FREEMODE 0\n    SEL 0\n'
         f'    REC 0 0 1 0 0 0 0 0\n    VU 2\n    TRACKHEIGHT 0 0 0 0 0 0\n    NCHAN 2\n    FX 1\n'
         f'    TRACKID {guid()}\n    PERF 0\n    MAINSEND 1 0\n')
    if t.get("reasynth"):
        s += reasynth_chain()
    for it in t["items"]:
        iid0 += 1
        s += item_block(it, iid0)
    return s + "  >\n", iid0


def render_lines(render_out: Path) -> str:
    return (f'  RENDER_FILE "{esc(str(render_out.parent))}"\n  RENDER_PATTERN "{esc(render_out.stem)}"\n'
            f'  RENDER_FMT 0 2 0\n  RENDER_1X 0\n  RENDER_RANGE 1 0 0 0 1000\n  RENDER_RESAMPLE 3 0 1\n'
            f'  RENDER_ADDTOPROJ 0\n  RENDER_STEMS 0\n  RENDER_DITHER 0\n  <RENDER_CFG\n    {RENDER_CFG_WAV24}\n  >\n')


def build_session_rpp(tracks: list[dict], tempo: float, sr: int, render_out: Path) -> str:
    head = build_rpp([], tempo, sr, []).rstrip()
    assert head.endswith(">")
    body, iid = "", 0
    for t in tracks:
        blk, iid = track_block(t, iid)
        body += blk
    return head[:-1] + render_lines(render_out) + body + ">\n"


# --------------------------------------------------------------------------------------------- render
def reaper_running() -> bool:
    try:
        p = subprocess.run(["tasklist", "/FI", "IMAGENAME eq reaper.exe", "/NH"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20)
        return "reaper.exe" in p.stdout.lower()
    except Exception:  # noqa: BLE001
        return False


def private_reaper_cfg() -> Path:
    """渲染专用的 REAPER 配置（-cfgfile），不改用户自己的 REAPER.ini。

    2026-11-21 实测：用户配置里没选过音频设备时，-renderproject 会被“You have not yet selected an audio device”
    对话框一直挡住；配置里有 [audioconfig] mode=… 就不再问，命令行渲染时 REAPER 也不打开声卡（菜单显示 audio device
    closed）。这个目录第一次用时 REAPER 会自己补齐资源文件（插件扫描等）。
    """
    import tempfile

    d = Path(tempfile.gettempdir()) / "suno-reaper-render-cfg"
    d.mkdir(parents=True, exist_ok=True)
    ini = d / "reaper.ini"
    text = ini.read_text(encoding="utf-8", errors="replace") if ini.is_file() else ""
    if "[audioconfig]" not in text or "renderclosewhendone" not in text:
        ini.write_text("[reaper]\nrenderclosewhendone=4\n[audioconfig]\nmode=0\ndummy_srate=48000\ndummy_blocksize=512\n",
                       encoding="utf-8")
    return ini


def _report(path: Path) -> dict:
    """读一份以前写的报告；没有、坏了都当空的。"""
    try:
        r = read_json(path)
    except (OSError, ValueError):
        r = None
    return r if isinstance(r, dict) else {}


def render(rpp: Path, render_out: Path, expected_s: float, timeout: float, cfg_mode: str = "private") -> dict:
    rp = st.reaper_path()
    res: dict = {"requested": True, "reaper": str(rp) if rp else None, "file": str(render_out)}
    if not rp:
        res.update(ok=False, error="找不到 REAPER（reaper.exe）。装法见 references/local-studio.md，要先经用户同意再装。")
        return res
    if render_out.exists():
        try:
            render_out.unlink()
        except OSError as e:
            res.update(ok=False, error=f"旧的渲染文件删不掉（可能被播放器或 REAPER 占用）: {e}")
            return res
    if reaper_running():
        res["warning"] = "REAPER 已经开着：命令行渲染可能交给已开的窗口处理，或被它的对话框挡住。最好先关掉 REAPER。"
        print(f"[WARN] {res['warning']}")
    cmd = [str(rp)]
    if cfg_mode == "private":
        cfg = private_reaper_cfg()
        cmd += ["-cfgfile", str(cfg)]
        res["reaper_config"] = str(cfg)
    else:
        res["reaper_config"] = "用户自己的 REAPER 配置"
    cmd += ["-nosplash", "-ignoreerrors", "-renderproject", str(rpp)]
    res["command"] = cmd
    t0 = time.time()
    print(f"渲染开始 {time.strftime('%H:%M:%S')}（超时 {timeout:.0f} 秒）: {' '.join(cmd)}", flush=True)
    if cfg_mode == "private":
        import quiet_desktop

        p = quiet_desktop.run(cmd, timeout)
        res["returncode"], res["hidden"] = p["returncode"], p["hidden"]
        if p["timed_out"]:
            stuck = "停在窗口: " + "；".join(p["windows"][:4]) if p["windows"] else "没有看到弹窗"
            res.update(ok=False, timed_out=True, seconds=round(time.time() - t0, 1), windows=p["windows"],
                       error=f"REAPER {timeout:.0f} 秒没退出，{stuck}。已结束自己启动的进程。常见原因：插件或媒体加载出错、工程太长。仍然卡住时手动打开一次 REAPER 看是什么对话框。")
            return res
    try:
        if cfg_mode != "private":
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            res["returncode"] = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        # 只结束这次启动的 REAPER（按 PID），不碰用户自己开着的 REAPER
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        res.update(ok=False, timed_out=True, seconds=round(time.time() - t0, 1),
                   error=f"REAPER {timeout:.0f} 秒没退出，已结束进程。常见原因：弹出了对话框（用户配置时多半是"
                         "“还没选音频设备”；也可能是插件或媒体加载出错）。默认的 --reaper-config private 已经避开音频设备对话框；"
                         "仍然卡住时手动打开一次 REAPER 看是什么对话框。")
        return res
    res["seconds"] = round(time.time() - t0, 1)
    if not render_out.is_file():
        near = sorted(p.name for p in render_out.parent.glob("*.wav") if p.stat().st_mtime >= t0 - 1)
        res.update(ok=False, error="REAPER 退出了，但没有在预定位置生成渲染文件" + (f"（目录里新出现: {', '.join(near)}）" if near else ""))
        return res
    import soundfile as sf

    info = sf.info(str(render_out))
    x, sr = read_audio(render_out)
    dur = x.shape[0] / sr
    peak = db(float(np.max(np.abs(x)))) if x.size else -120.0
    rms = db(float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))) if x.size else -120.0
    tol = max(0.1, expected_s * 0.002)
    res.update(sample_rate=int(sr), channels=int(x.shape[1]), subtype=info.subtype, duration_s=round(dur, 3),
               expected_s=round(expected_s, 3), duration_ok=abs(dur - expected_s) <= tol, peak_db=round(peak, 2),
               rms_db=round(rms, 2), silent=peak < SILENT_PEAK_DB)
    res["ok"] = bool(res["duration_ok"] and not res["silent"])
    if peak > -0.1:
        res["clip_warning"] = f"渲染峰值 {peak:.1f} dBFS，各轨相加可能削波：在 REAPER 里把推子拉低，或给 --track 加 :-6 这类音量。"
    if not res["ok"]:
        why = []
        if not res["duration_ok"]:
            why.append(f"时长 {dur:.2f} 秒，应为 {expected_s:.2f} 秒")
        if res["silent"]:
            why.append(f"几乎静音（峰值 {peak:.1f} dBFS）")
        res["error"] = "；".join(why)
    return res


# --------------------------------------------------------------------------------------------- main flow
def audio_meta(path: Path) -> dict:
    import soundfile as sf

    try:
        i = sf.info(str(path))
        return {"sample_rate": int(i.samplerate), "channels": int(i.channels), "frames": int(i.frames),
                "duration_s": i.frames / i.samplerate, "subtype": i.subtype, "format": i.format}
    except Exception:  # noqa: BLE001
        x, sr = read_audio(path)
        return {"sample_rate": int(sr), "channels": int(x.shape[1]), "frames": int(x.shape[0]),
                "duration_s": x.shape[0] / sr, "subtype": None, "format": path.suffix.lstrip(".").upper()}


def build(a) -> int:
    rpp = Path(a.out)
    if rpp.suffix.lower() != ".rpp":
        print(f"[ERROR] --out 要写成 .rpp 文件路径: {rpp}", file=sys.stderr)
        return 2
    rpp_dir = rpp.parent if str(rpp.parent) else Path(".")
    rpp_dir = rpp_dir.resolve()
    rpp = rpp_dir / rpp.name
    media_dir = rpp_dir / "media"
    flags: list[str] = []

    old_render = [f for x in ("session.json", f"{rpp.stem}.session.json") for r in [_report(rpp_dir / x)] for f in (*(r.get("outputs") or [])[1:], (r.get("render") or {}).get("file")) if f]
    entries: list[dict] = []  # 每条: file, name, role, offset, vol_db, kind, origin
    for d in a.from_dirs or []:
        dp = Path(d)
        if not dp.is_dir():
            print(f"[ERROR] --from 目录不存在: {dp}", file=sys.stderr)
            return 2
        files = sorted(p for p in dp.iterdir() if p.is_file() and (p.suffix.lower() in AUDIO_EXTS or p.suffix.lower() in MIDI_EXTS))
        if not files:
            flags.append(f"--from {dp} 里没有音频或 MIDI 文件")
        for p in files:
            if any(same_file(p, f) for f in old_render):
                flags.append(f"{p.name} 是上次渲染出来的，没有当成分轨")
                continue
            kind = "midi" if p.suffix.lower() in MIDI_EXTS else "audio"
            role = "midi" if kind == "midi" else classify(p.stem)
            entries.append({"file": p, "name": None, "role": role, "offset": 0.0, "vol_db": 0.0, "kind": kind, "origin": "from"})
    try:
        for spec in a.track or []:
            s = parse_track_spec(spec)
            kind = "midi" if s["file"].suffix.lower() in MIDI_EXTS else "audio"
            role = classify(s["name"]) if s["name"] else None
            role = role or ("midi" if kind == "midi" else classify(s["file"].stem))
            entries.append({**s, "role": role, "kind": kind, "origin": "track"})
        for spec in a.midi or []:
            s = parse_midi_spec(spec)
            # 块和弦 MIDI 用 ReaSynth 叠在整套分轨上会把总线推到 0 dBFS（2026-11-21 真实歌曲实测），默认 -12 dB，要更响在 REAPER 里推
            entries.append({**s, "role": "midi", "offset": 0.0, "vol_db": MIDI_DEFAULT_DB, "kind": "midi", "origin": "midi"})
    except ValueError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 2
    if not entries:
        print("[ERROR] 没有任何轨：用 --from、--track 或 --midi 给文件", file=sys.stderr)
        return 2
    for e in entries:
        if e["kind"] == "audio" and e["file"].suffix.lower() not in AUDIO_EXTS:
            print(f"[ERROR] 不认识的音频格式: {e['file']}", file=sys.stderr)
            return 2

    # MIDI 先读，决定速度
    for e in entries:
        if e["kind"] == "midi":
            try:
                e["midi"] = midi_info(e["file"])
            except (OSError, ValueError) as err:
                print(f"[ERROR] {e['file']}: {err}", file=sys.stderr)
                return 2
    midi_tempos = [t for e in entries if e["kind"] == "midi" for t in e["midi"]["tempos"]]
    if a.bpm:
        tempo, tempo_src = float(a.bpm), "--bpm"
    elif midi_tempos:
        tempo, tempo_src = round(float(midi_tempos[0][1]), 4), "第一个 MIDI 文件的速度"
    else:
        tempo, tempo_src = 120.0, "默认"
    if not (20.0 <= tempo <= 960.0):
        print(f"[ERROR] 速度 {tempo} 超出 20–960 BPM", file=sys.stderr)
        return 2

    # 音频元数据
    for e in entries:
        if e["kind"] == "audio":
            try:
                e["meta"] = audio_meta(e["file"])
            except Exception as err:  # noqa: BLE001
                print(f"[ERROR] 读不了音频 {e['file']}: {err}", file=sys.stderr)
                return 2
            if e["meta"]["frames"] == 0:
                print(f"[ERROR] 音频是空的（0 帧）: {e['file']}", file=sys.stderr)
                return 2

    # 自动静音（只对 --from 认出来的轨）
    from_roles = {e["role"] for e in entries if e["origin"] == "from"}
    has_parts = bool(from_roles & PARTS)
    has_stems = has_parts or bool(from_roles & {"vocals", "backing_vocals", "instrumental"})
    for e in entries:
        e["muted"] = False
        if e["role"] == "residual_vocals":
            e["muted"] = True
            e["mute_reason"] = "检查用的残余人声轨"
        elif e["origin"] == "from" and e["role"] == "instrumental" and has_parts:
            e["muted"] = True
            e["mute_reason"] = "已有分乐器轨，instrumental 静音避免重复"
        elif e["origin"] == "from" and e["role"] == "mix" and has_stems:
            e["muted"] = True
            e["mute_reason"] = "已有分轨，整曲参考静音避免重复"

    # 采样率
    rates = [e["meta"]["sample_rate"] for e in entries if e["kind"] == "audio"]
    if rates:
        cnt = Counter(rates)
        top = max(cnt.values())
        project_sr = max(r for r, c in cnt.items() if c == top)
    else:
        project_sr = 48000
    mismatched = [str(e["file"]) for e in entries if e["kind"] == "audio" and e["meta"]["sample_rate"] != project_sr]
    if mismatched:
        flags.append(f"采样率不一致：工程按 {project_sr} Hz，{len(mismatched)} 个文件由 REAPER 实时重采样播放（文件本身没动）")

    render_out = Path(a.render_out).resolve() if a.render_out else rpp_dir / f"{rpp.stem}_render.wav"
    if render_out.suffix.lower() != ".wav":
        print(f"[ERROR] --render-out 要是 .wav: {render_out}", file=sys.stderr)
        return 2
    songs = [_report(Path(d) / "separation.json").get("input") for d in a.from_dirs or []]
    hit = next((f for f in [*(e["file"] for e in entries), *filter(None, songs)] if same_file(render_out, f)), None)
    if (a.render or a.render_out) and (hit or render_out.parent == media_dir):
        print(f"[ERROR] {'--render-out' if a.render_out else '默认的渲染文件名'} 不能和分轨、原来的整曲是同一个文件: {hit or render_out}。" + ("换一个名字。" if a.render_out else "用 --render-out 另起一个名字。"), file=sys.stderr)
        return 2
    if a.render and render_out.exists() and not any(same_file(render_out, f) for f in old_render):
        print(f"[ERROR] {render_out} 已经有了，又不是这个工程上次渲染出来的，怕盖掉你的文件，没渲染。用 --render-out 换一个名字，或者先把它移走。", file=sys.stderr)
        return 2

    # 媒体：原地引用，或复制 / 解码进 media/
    used_names: set[str] = set()

    def media_name(stem: str, ext: str) -> Path:
        base = re.sub(r'[\\/:*?"<>|]+', "_", stem) or "media"
        cand, n = f"{base}{ext}", 1
        while cand.lower() in used_names:
            n += 1
            cand = f"{base}_{n}{ext}"
        used_names.add(cand.lower())
        return media_dir / cand

    for e in entries:
        src = e["file"]
        ext = src.suffix.lower()
        if e["kind"] == "audio" and ext != ".wav":
            dst = media_name(src.stem, ".wav")
            x, sr = read_audio(src)
            sub = e["meta"].get("subtype")
            write_wav(dst, x, sr, sub if sub in ("PCM_16", "PCM_24") else "PCM_24")
            e["rpp_path"] = dst
            e["converted"] = f"{src.name} 不是 WAV，已按原采样率解码成 {dst.name}"
            flags.append(e["converted"])
        elif a.copy_media:
            dst = media_name(src.stem, ext)
            media_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            e["rpp_path"] = dst
        else:
            e["rpp_path"] = src.resolve()
        rp = e["rpp_path"]
        try:
            e["rpp_file"] = rp.relative_to(rpp_dir).as_posix() if rp.parent == media_dir else str(rp)
        except ValueError:
            e["rpp_file"] = str(rp)

    # 长度、偏移
    for e in entries:
        if e["kind"] == "audio":
            full = e["meta"]["duration_s"]
        else:
            mi = e["midi"]
            full = mi["end_tick"] / mi["ppq"] * 60.0 / tempo if mi["ppq"] else 0.0
            if full <= 0:
                full = 60.0 / tempo * 4
                e.setdefault("warnings", []).append("MIDI 里没有事件，按一小节长度放")
        off = float(e["offset"])
        soffs = max(0.0, -off)
        e["position"] = max(0.0, off)
        e["soffs"] = soffs
        e["length"] = full - soffs
        e["full_length"] = full
        if e["length"] <= 0:
            print(f"[ERROR] {e['file'].name} 只有 {full:.2f} 秒，负偏移 {off:.2f} 秒把它全跳过了", file=sys.stderr)
            return 2

    # MIDI 速度提示
    use_reasynth = not a.no_reasynth
    reasynth_dll = st.reaper_path().parent / "Plugins" / "FX" / REASYNTH_DLL if st.reaper_path() else None
    for e in entries:
        if e["kind"] != "midi":
            continue
        mi = e["midi"]
        bpms = sorted({round(t[1], 3) for t in mi["tempos"]})
        if len(bpms) > 1:
            e.setdefault("warnings", []).append(f"MIDI 里有 {len(bpms)} 个速度 {bpms}：工程只用一个速度 {tempo:g}，变速部分会走样")
        elif bpms and abs(bpms[0] - tempo) > 0.01:
            e.setdefault("warnings", []).append(f"MIDI 文件速度 {bpms[0]:g}，工程速度 {tempo:g}：REAPER 按工程速度放 MIDI（2026-11-21 实测），快慢会变")
        if mi["note_tracks"] > 1:
            e.setdefault("warnings", []).append(f"这个 MIDI 有 {mi['note_tracks']} 条带音符的轨，REAPER 把它们合在同一条轨上、用同一个音色放（实测各轨都会响）；要分开音色就用 sp.py midi 分别导出或在 REAPER 里拆轨")
        if mi["notes"] == 0:
            e.setdefault("warnings", []).append("MIDI 里没有音符")
        e["reasynth"] = bool(use_reasynth)
        if not use_reasynth:
            e["instrument"] = "无"
            e.setdefault("warnings", []).append("这条 MIDI 轨没有音源，REAPER 里要手动挂 ReaSynth 或其他乐器才有声音")
        else:
            e["instrument"] = REASYNTH_NAME
            if reasynth_dll is None or not reasynth_dll.is_file():
                e.setdefault("warnings", []).append(f"挂了 {REASYNTH_NAME}，但没找到 {REASYNTH_DLL}（REAPER 没装或装在别处），可能没有声音")

    # 排轨
    for i, e in enumerate(entries):
        e["order"] = i

    def sort_key(e):
        # --from 认出来的轨按固定角色顺序；--track / --midi 按命令行里写的先后
        if e["origin"] == "from":
            return (0, ROLE_INDEX.get(e["role"], len(ROLES)), e["file"].name.lower())
        return (1, e["order"], "")

    entries.sort(key=sort_key)
    tracks = []
    for e in entries:
        label = e["name"] or (ROLE_LABEL.get(e["role"]) if e["origin"] == "from" else None) or e["file"].stem
        if e["origin"] == "from" and e["role"] is None:
            label = e["file"].stem
        e["track_name"] = label
        col = rgb(*ROLE_RGB.get(e["role"], (180, 180, 180)))
        tracks.append({"name": label, "color": col, "muted": e["muted"], "vol_db": e["vol_db"], "reasynth": e.get("reasynth", False),
                       "items": [{"kind": e["kind"], "position": e["position"], "length": e["length"], "soffs": e["soffs"],
                                  "rpp_file": e["rpp_file"], "item_name": e["file"].name}]})
    names = Counter(t["name"] for t in tracks)
    dup = [n for n, c in names.items() if c > 1]
    if dup:
        flags.append(f"有重名轨: {', '.join(dup)}（不影响播放，REAPER 里看文件名区分）")

    expected = max(e["position"] + e["length"] for e in entries)

    rpp_dir.mkdir(parents=True, exist_ok=True)
    if rpp.exists():
        bak = rpp.with_name(f"{rpp.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(rpp, bak)
        flags.append(f"旧工程已备份为 {bak.name}")
    rpp.write_text(build_session_rpp(tracks, tempo, project_sr, render_out), encoding="utf-8", newline="\n")

    render_res: dict = {"requested": False}
    rc = 0
    if a.render:
        if not st.reaper_path():
            print("[ERROR] 要渲染，但找不到 REAPER（reaper.exe）。工程已写好，可以以后再渲染。装法见 references/local-studio.md，"
                  "要先经用户同意再装。", file=sys.stderr)
            render_res = {"requested": True, "ok": False, "error": "找不到 REAPER"}
            rc = 4
        else:
            render_res = render(rpp, render_out, expected, a.render_timeout, a.reaper_config)
            rc = 0 if render_res.get("ok") else 1

    # session.json
    sj = rpp_dir / "session.json"
    prev = None
    try:
        prev = read_json(sj)
    except Exception:  # noqa: BLE001
        prev = {"rpp": None}
    if isinstance(prev, dict) and prev.get("rpp") not in (None, str(rpp)):
        sj = rpp_dir / f"{rpp.stem}.session.json"
    track_rows = []
    for e in entries:
        row = {"track": e["track_name"], "role": e["role"], "kind": e["kind"], "origin": e["origin"], "file": str(e["file"]),
               "rpp_file": e["rpp_file"], "sha256": sha256_file(e["file"]), "position_s": round(e["position"], 6),
               "trim_start_s": round(e["soffs"], 6), "length_s": round(e["length"], 6), "volume_db": e["vol_db"],
               "muted": e["muted"], "mute_reason": e.get("mute_reason"), "warnings": e.get("warnings", [])}
        if e["kind"] == "audio":
            row.update(sample_rate=e["meta"]["sample_rate"], channels=e["meta"]["channels"], subtype=e["meta"]["subtype"],
                       duration_s=round(e["meta"]["duration_s"], 6), converted=e.get("converted"))
        else:
            mi = e["midi"]
            row.update(midi={"format": mi["format"], "tracks": mi["tracks"], "ppq": mi["ppq"], "notes": mi["notes"],
                             "tempos_bpm": [round(t[1], 3) for t in mi["tempos"]]}, instrument=e["instrument"])
        track_rows.append(row)
    report = {
        "tool": "sp.py session", "script": "session_build.py", "created": now_iso(), "rpp": str(rpp), "title": a.title,
        "params": {"from": a.from_dirs, "track": a.track, "midi": a.midi, "bpm": a.bpm, "copy_media": a.copy_media,
                   "reasynth": use_reasynth, "render": a.render, "render_out": str(render_out)},
        "tempo_bpm": tempo, "tempo_source": tempo_src, "project_sample_rate": project_sr,
        "sample_rate_mismatched_files": mismatched, "length_s": round(expected, 6),
        "tracks": track_rows, "flags": flags,
        "render_settings": {"format": "WAV", "bits": 24, "sample_rate": "工程采样率", "range": "整个工程", "file": str(render_out)},
        "render": render_res,
        "outputs": [str(rpp)] + ([str(render_out)] if render_res.get("ok") else []),
    }
    write_json(sj, report)

    # 打印
    print(f"工程: {rpp}")
    print(f"速度 {tempo:g} BPM（{tempo_src}）；工程采样率 {project_sr} Hz；长度 {expected:.2f} 秒；{len(tracks)} 条轨")
    for r in track_rows:
        extra = []
        if r["kind"] == "audio":
            extra.append(f"{r['sample_rate']} Hz")
        else:
            extra.append(f"MIDI {r['midi']['notes']} 个音符，音源 {r['instrument']}")
        if r["position_s"]:
            extra.append(f"偏移 {r['position_s']:g}s")
        if r["trim_start_s"]:
            extra.append(f"跳过开头 {r['trim_start_s']:g}s")
        if r["volume_db"]:
            extra.append(f"{r['volume_db']:+g} dB")
        if r["muted"]:
            extra.append(f"静音（{r['mute_reason']}）")
        print(f"  {r['track']:<26} {Path(r['file']).name}  [{'，'.join(extra)}]")
        for w in r["warnings"]:
            print(f"      ! {w}")
    for f in flags:
        print(f"- {f}")
    if render_res.get("requested"):
        if render_res.get("ok"):
            print(f"渲染成功: {render_out}  {render_res['duration_s']:.2f} 秒（应为 {render_res['expected_s']:.2f}），"
                  f"{render_res['sample_rate']} Hz {render_res['subtype']}，峰值 {render_res['peak_db']:.1f} dBFS，"
                  f"用时 {render_res['seconds']:.1f} 秒")
            if render_res.get("clip_warning"):
                print(f"[WARN] {render_res['clip_warning']}")
        else:
            print(f"[ERROR] 渲染没成功: {render_res.get('error')}", file=sys.stderr)
    print(f"记录: {sj}")
    return rc


def main(argv=None) -> int:
    _reconfigure_streams()
    ap = argparse.ArgumentParser(prog="sp.py session", description="把分轨、采样、MIDI 组装成 REAPER 多轨工程，可选命令行渲染")
    ap.add_argument("--out", required=True, help="工程文件路径（.rpp）")
    ap.add_argument("--from", dest="from_dirs", action="append", metavar="目录", help="按文件名认轨的目录，可写多次")
    ap.add_argument("--track", action="append", metavar="文件[=轨名][@偏移秒][:音量dB]", help="单独加一条音频轨，可写多次")
    ap.add_argument("--midi", action="append", metavar="文件.mid[=轨名]", help="加一条 MIDI 轨，可写多次")
    ap.add_argument("--bpm", type=float, default=None, help="工程速度（默认取 MIDI 里的速度，没有就 120）")
    ap.add_argument("--title", default=None, help="工程标题（写进 session.json）")
    ap.add_argument("--copy-media", action="store_true", help="把媒体复制进 <工程目录>/media/（默认原地引用）")
    ap.add_argument("--no-reasynth", action="store_true", help="MIDI 轨不挂 ReaSynth（没有声音，要在 REAPER 里手动挂乐器）")
    ap.add_argument("--render", action="store_true", help="用 REAPER 命令行渲染一次并核对结果")
    ap.add_argument("--render-out", default=None, help="渲染文件路径（默认 <工程名>_render.wav，和工程同目录）")
    ap.add_argument("--render-timeout", type=float, default=600.0, help="渲染超时秒数（默认 600）")
    ap.add_argument("--reaper-config", choices=["private", "user"], default="private",
                    help="private=用渲染专用配置（%%TEMP%%\\suno-reaper-render-cfg，避开“没选音频设备”对话框，默认）；"
                         "user=用你自己的 REAPER 配置")
    a = ap.parse_args(argv)
    if a.render_out and not a.render:
        print("[WARN] 写了 --render-out 但没写 --render：只把渲染路径写进工程，不渲染。")
    return build(a)


if __name__ == "__main__":
    sys.exit(main())
