"""把本地素材整理成可以上传 Suno 的文件和一张操作卡（sp.py suno-prep）。

用法:
  sp.py suno-prep <音频或 .mid> --for cover|add-vocals|add-instrumental|extend|midi|studio --out <目录>
                  [--project <项目>]
                  [--start 1:05] [--end 2:30] [--fade-ms 10] [--format wav|mp3] [--bits auto|16|24]

不登记素材权利（本项目约定，2026-11-24）；Suno 自己会识别并拦截第三方录音。

文件处理:
  可截取区间（--start / --end，秒或 分:秒）和淡入淡出（--fade-ms，截取时默认 10 ms）；
  WAV 保持源采样率，位深 auto = 源是 16-bit 就 16、其余 24（--bits 可指定）；没截取、没淡化、格式相同时逐字节复制；
  MP3 = ffmpeg libmp3lame 320k，采样率不是 32 / 44.1 / 48 kHz 时拒绝（MP3 装不下，转就要重采样，铁律 11）。
  .mid 只做 SMF 格式校验，报告格式、音轨数、音符数、时长，原样复制（--for midi；--for studio 也收 .mid）。
  这里刻意没有变调、变速、加噪、反相之类的选项：那些只会被用来躲识别，属于规避内容保护（条款第 11 项）。

产出: <out>\\<名>_<用途>.wav|mp3|mid、<out>\\upload-card.md（操作卡）、<out>\\suno-prep.json（manifest）。
退出码: 0 产出成功；2 输入或参数有问题；3 缺工具（MP3 要 ffmpeg）。
"""
from __future__ import annotations

import argparse
import math
import shutil
import sys
import tempfile
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import AUDIO_EXTS, PROJECTS_DIR, find_tool, now_iso, read_json, sha256_file, slugify, write_json  # noqa: E402

TOOL_VERSION = "1.0.0 (2026-11-21)"
EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_TOOL = 0, 1, 2, 3
PURPOSES = ("cover", "add-vocals", "add-instrumental", "extend", "midi", "studio")
MIDI_EXTS = {".mid", ".midi"}
MP3_RATES = (32000, 44100, 48000)

# 上传时长上限（秒）。官方页面数字互相矛盾（定价页 8 分钟 / 帮助页 60 秒–8 分钟），待界面核对。
LIMIT_NOTE = "官方页面数字互相矛盾（定价页 8 分钟 / 帮助页 60 秒–8 分钟），待界面核对"
UPLOAD_MAX_S = {"cover": 480.0, "add-vocals": 480.0, "add-instrumental": 480.0, "extend": 480.0,
                "studio": None, "midi": None}
UPLOAD_SHORT_CAP_S = 60.0   # 帮助页出现过的 60 秒：超过时只提醒，界面拒收再截
UPLOAD_MIN_S = 1.0          # 短于 1 秒基本没有可用的音乐内容（假设值，文档没写下限）
DEFAULT_CUT_FADE_MS = 10.0


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass


def detect_project(src: Path, arg: str | None) -> Path | None:
    if arg:
        from common import resolve_project

        return resolve_project(arg)
    try:
        rel = src.resolve().relative_to(PROJECTS_DIR.resolve())
    except (ValueError, OSError):
        return None
    cand = PROJECTS_DIR / rel.parts[0] if rel.parts else None
    return cand if cand and (cand / "project.json").is_file() else None


# ============================================================================ 操作卡内容
ENTRY = {
    "cover": [
        "上传：Create 页 Advanced 表单顶部 `+ Audio` ▸ Upload（上传入口实测过；第三方录音会被识别拦下）。",
        "上传成功后在这条上传 clip 的 `…` ▸ Remix ▸ Cover 做 Cover（Remix ▸ Cover 的菜单 2026-11-05 核对过；"
        "**对上传 clip 做 Cover 的完整流程在 v6 上未核对**）。",
        "设置：Variety Off、Max Mode On（help 13924481；积分翻倍）；起步先别改歌词（blog/covers）；偏离原旋律时先查 Variety / Max Mode，再升 Audio Influence（failure-playbook.md）。",
    ],
    "add-vocals": [
        "上传：Create 页 Advanced 表单顶部 `+ Audio` ▸ Upload（上传入口实测过；第三方录音会被识别拦下）。",
        "加人声：Library 或 Workspaces 里这条上传曲的 (...) More Actions ▸ remix 下拉 ▸ Add Vocals，填歌词后 Create（help 6882817）。"
        "**v6 上的入口未核对**；advanced options 里的 Audio Strength 滑块决定多大程度贴住原器乐，位置未核对。",
        "只对上传的曲子或生成的器乐可用；Beta，仅 Pro / Premier。界面没有入口时：整曲一次生成，或 Cover + Audio Influence。",
    ],
    "add-instrumental": [
        "上传：Create 页 Advanced 表单顶部 `+ Audio` ▸ Upload（上传入口实测过；第三方录音会被识别拦下）。",
        "加伴奏：官方定价页列有 Add Instrumentals（Pro / Premier），入口应和 Add Vocals 一样在 (...) More Actions ▸ remix 下拉里；"
        "**帮助文章没写 Add Instrumentals 的步骤，v6 上的入口未核对**，第一次用前只读核对、不点。",
        "上传的应是干净的人声（例如 sp.py separate 分出来的人声）。",
    ],
    "extend": [
        "上传：Create 页 Advanced 表单顶部 `+ Audio` ▸ Upload。",
        "续写：clip 的 `…` ▸ Edit ▸ Extend（help 2409601；Edit ▸ Extend 2026-11-05 在生成的 clip 上核对过，**对上传 clip 续写未核对**）。"
        "续写起点按转写定位，不看波形；续写时可以换 Style 和歌词（suno-prompting.md 第 6 节第 2 条）。",
    ],
    "midi": [
        "MIDI 起歌：Create 页 **Simple 模式**，把 .mid 拖进去，或从 “+” 菜单选 MIDI（help 14594177，桌面网页，Pro / Premier）。",
        "提示里写“按文件里的音符与和弦进行原样演奏”或“发展这个动机”（suno-prompting.md 第 8 节）。",
        "**界面待核**：Simple 模式给哪些模型、能不能同时填歌词（官方 MCP 上 v6.1 可用，默认选 v6.1；“不能带歌词”是社区说法）；界面只给 wild 时按 model-routing.md 停下问用户。"
        "Simple 模式没有 Variety / Exclude / Max Mode。",
    ],
    "studio": [
        "Studio（Premier）：左侧栏 Studio 进入 suno.com/studio；右上 Library 有 Uploads 分页（2026-11-06 核对过）。"
        "**往 Studio 里上传或导入文件的步骤未核对**（.mid 能不能直接导入也没写，help 13670593 只说 Studio 有 MIDI 轨）。",
        "从歌曲进 Studio 时选 Single-track · Use the full mix，**不选 Multi-track · Separate stems（50 积分）**。",
        "Stem Cover / Recreate 保住一条分轨的旋律换乐器（help 9819905）；聊天栏生成内容会花积分，按项目预算。",
    ],
}

STYLE_HINT = {
    "cover": "Style 按 references/suno-prompting.md 第 2 节“五句必写”写新编曲的样子（人声 → 流派与律动 → 乐器 → 情绪 → 制作）；歌词框起步沿用原词。",
    "add-vocals": "Style 要描述“器乐加人声”之后的成品（help 6882817），人声句放最前；写法见 references/suno-prompting.md 第 2 节。",
    "add-instrumental": "Style 写你想要的伴奏：流派与律动、2–4 件带形容词的乐器、情绪、制作（references/suno-prompting.md 第 2 节）；人声句描述上传人声本身的音色。",
    "extend": "续写段的 Style 只写这一段要变成什么（换风格时一次只换一套流派和 BPM），见 references/suno-prompting.md 第 6 节。",
    "midi": "Simple 模式的提示：点名乐器，描述感觉而不只是流派（references/suno-prompting.md 第 8 节）；和弦级数、调式不写进提示。",
    "studio": "Studio 里的 Stem Cover / 聊天栏提示同样点名乐器和感觉；写法参考 references/suno-prompting.md 第 2 节。",
}

CREDITS = {
    "cover": "文档没有 Cover 的单价。作者按每点一次 Create 20 积分留预算"
             "（没有逐次核对扣数）；Max Mode 开时积分翻倍。点前后读余额，以实际扣数为准。",
    "add-vocals": "文档没有 Add Vocals 的积分数（Beta，仅 Pro / Premier）。点前后读余额。",
    "add-instrumental": "文档没有 Add Instrumentals 的积分数。点前后读余额。",
    "extend": "Extend 的积分消耗界面未写明（chrome-operator.md）。点前后读余额，记进 takes.csv。",
    "midi": "文档没有 MIDI 起歌的积分数（Get MIDI 导出 10 积分是另一件事）。点前后读余额。",
    "studio": "上传本身文档没写积分；Open in Studio 选 Multi-track · Separate stems 要 50 积分（不选）；聊天栏和 Stem Cover 生成会花积分，数目文档没写。",
}

WHO = ("**由你本人点。** 上传不在 Claude 代操作的允许清单里（ego-operator.md 第 4 节）；Cover 上传和 MIDI 起歌明确由你本人点（D2），"
       "包括上传后页面要求的权利确认。Claude 只准备文件和这张卡。")


# ============================================================================ 时间与音频
def parse_time(s: str | None) -> float | None:
    if s is None or str(s).strip() == "":
        return None
    t = str(s).strip()
    parts = t.split(":")
    try:
        if len(parts) > 3:
            raise ValueError
        vals = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"看不懂的时间 {s!r}：写秒数（95.5）或 分:秒（1:35.5）或 时:分:秒") from None
    sec = 0.0
    for v in vals:
        sec = sec * 60 + v
    if not math.isfinite(sec) or sec < 0 or any(v < 0 for v in vals):
        raise ValueError(f"时间不能是负数: {s!r}")
    return sec


def fmt_t(s: float) -> str:
    m, sec = divmod(s, 60)
    return f"{int(m)}:{sec:06.3f}"


def audio_info(path: Path) -> dict:
    import soundfile as sf

    try:
        i = sf.info(str(path))
        return {"sr": i.samplerate, "channels": i.channels, "frames": i.frames, "duration_s": i.frames / i.samplerate,
                "format": i.format, "subtype": i.subtype}
    except Exception:  # noqa: BLE001
        from common import read_audio

        data, sr = read_audio(path)
        return {"sr": sr, "channels": data.shape[1], "frames": data.shape[0], "duration_s": data.shape[0] / sr,
                "format": path.suffix.lstrip(".").upper(), "subtype": "unknown (ffmpeg 解码)"}


def duration_warnings(purpose: str, dur: float) -> list[str]:
    w = []
    mx = UPLOAD_MAX_S.get(purpose)
    if dur < UPLOAD_MIN_S:
        w.append(f"只有 {dur:.2f} 秒，太短，Suno 可能拒收或得不到可用结果")
    if mx and dur > mx:
        w.append(f"时长 {fmt_t(dur)} 超过 {purpose} 的上传上限 {mx / 60:.0f} 分钟（{LIMIT_NOTE}）。建议用 --start / --end 截取要用的那段")
    elif mx and dur > UPLOAD_SHORT_CAP_S:
        w.append(f"时长 {fmt_t(dur)} 超过 60 秒：帮助页出现过 60 秒的数字（{LIMIT_NOTE}）；界面拒收时再用 --start / --end 截取")
    return w


# ============================================================================ 主流程
def main(argv=None) -> int:
    _utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py suno-prep", description="把本地素材整理成 Suno 上传文件 + 操作卡",
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog="没有变调、变速、加噪这类选项，也不会有。")
    ap.add_argument("source", help="音频（WAV / FLAC / MP3 …）或 .mid")
    ap.add_argument("--for", dest="purpose", required=True, choices=PURPOSES, help="上传去做什么")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--project", help="项目名或目录（记进 manifest）；素材在 projects\\<歌>\\ 下时自动识别")
    ap.add_argument("--start", help="截取起点（秒或 分:秒）")
    ap.add_argument("--end", help="截取终点（秒或 分:秒）")
    ap.add_argument("--fade-ms", type=float, help=f"两端淡入淡出毫秒数（截取时默认 {DEFAULT_CUT_FADE_MS:g}，否则 0）")
    ap.add_argument("--format", choices=["wav", "mp3"], default="wav", help="上传格式（默认 wav）")
    ap.add_argument("--bits", choices=["auto", "16", "24"], default="auto", help="WAV 位深：auto = 源 16-bit 就 16，其余 24")
    a = ap.parse_args(argv)

    src = Path(a.source)
    if not src.is_file():
        print(f"[ERROR] 找不到文件: {src}")
        return EXIT_INPUT
    ext = src.suffix.lower()
    is_midi = ext in MIDI_EXTS
    if not is_midi and ext not in AUDIO_EXTS:
        print(f"[ERROR] 不认识的文件类型 {ext}（音频 {', '.join(sorted(AUDIO_EXTS))}，或 .mid / .midi）")
        return EXIT_INPUT
    if is_midi and a.purpose not in ("midi", "studio"):
        print(f"[ERROR] .mid 只能 --for midi（或 studio）。要当音频上传做 {a.purpose}，先用 sp.py render-midi 渲染成 WAV，"
              "再对 WAV 跑 suno-prep。")
        return EXIT_INPUT
    if not is_midi and a.purpose == "midi":
        print("[ERROR] MIDI 起歌要 .mid 文件。和声计划用 sp.py midi 生成；自己的单件乐器录音可以 sp.py audio2midi 转（只能当提示）。")
        return EXIT_INPUT
    if is_midi and (a.start or a.end or a.fade_ms or a.format != "wav" or a.bits != "auto"):
        print("[ERROR] .mid 原样复制，不接受 --start / --end / --fade-ms / --format / --bits。")
        return EXIT_INPUT
    if a.fade_ms is not None and (not math.isfinite(a.fade_ms) or a.fade_ms < 0):
        print(f"[ERROR] --fade-ms 不能是负数: {a.fade_ms}")
        return EXIT_INPUT

    try:
        project = detect_project(src, a.project)
    except SystemExit as e:
        print(f"[ERROR] {e}")
        return EXIT_INPUT

    out = Path(a.out)
    warnings: list[str] = []
    name_base = slugify(src.stem)
    record: dict = {"tool": "suno_prep", "version": TOOL_VERSION, "created": now_iso(), "purpose": a.purpose,
                    "params": {"start": a.start, "end": a.end, "fade_ms": a.fade_ms, "format": a.format, "bits": a.bits,
                               "project": str(project) if project else None},
                    "inputs": [{"path": str(src.resolve()), "name": src.name, "sha256": sha256_file(src)}]}

    if is_midi:
        from audio_to_midi import SMFError, parse_smf, smf_summary

        try:
            smf = parse_smf(src)
        except SMFError as e:
            print(f"[ERROR] 不是合法的 MIDI 文件（SMF）: {e}")
            return EXIT_INPUT
        if smf["truncated"] or smf["n_notes"] == 0:
            why = "文件被截断（" + "；".join(w for w in smf["warnings"] if "截断" in w) + "）" if smf["truncated"] else "里面没有任何音符"
            print(f"[ERROR] 这个 MIDI 不能拿去上传：{why}。重新导出一份完整的 .mid 再跑。")
            return EXIT_INPUT
        warnings += smf["warnings"]
        if smf["drum_notes"] and smf["drum_notes"] == smf["n_notes"]:
            warnings.append("只有鼓（第 10 通道）的音符，没有旋律与和弦")
        dst = out / f"{name_base}_{a.purpose}{ext}"
        if _same(dst, src):
            print("[ERROR] 输出文件就是输入文件，换一个 --out")
            return EXIT_INPUT
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        media = {"kind": "midi", **smf_summary(smf)}
        bpms = " / ".join(format(t["bpm"], "g") for t in smf["tempos"]) or "未写（默认 120）"
        prange = "–".join(smf["pitch_range"] or [])
        print(f"MIDI 校验通过：格式 {smf['format']}，{smf['n_tracks']} 轨，{smf['n_notes']} 个音符"
              f"（音域 {prange}），时长 {smf['duration_s']} s，速度 {bpms} BPM")
        for t in smf["tracks"]:
            print(f"  轨 {t['index']}: {t['name'] or '（无名）'}  音符 {t['notes']}  通道 {t['channels']}")
    else:
        try:
            info = audio_info(src)
        except Exception as e:  # noqa: BLE001
            print(f"[ERROR] 读不了这个音频: {e}")
            return EXIT_INPUT
        dur, sr = info["duration_s"], info["sr"]
        if info["frames"] == 0:
            print("[ERROR] 音频是空的（0 个采样）")
            return EXIT_INPUT
        try:
            start = parse_time(a.start) or 0.0
            end = parse_time(a.end)
        except ValueError as e:
            print(f"[ERROR] {e}")
            return EXIT_INPUT
        if end is None:
            end = dur
        if end > dur + 1e-6:
            warnings.append(f"--end {fmt_t(end)} 超过文件时长 {fmt_t(dur)}，按文件结尾截")
            end = dur
        if start >= end:
            print(f"[ERROR] 起点 {fmt_t(start)} 不在终点 {fmt_t(end)} 之前（文件时长 {fmt_t(dur)}）")
            return EXIT_INPUT
        cut = start > 0 or end < dur - 1e-6
        fade_ms = a.fade_ms if a.fade_ms is not None else (DEFAULT_CUT_FADE_MS if cut else 0.0)
        src_sub = str(info.get("subtype") or "")
        bits = {"16": 16, "24": 24}.get(a.bits) or (16 if src_sub == "PCM_16" else 24)
        subtype = f"PCM_{bits}"
        if a.bits == "auto" and src_sub not in ("PCM_16", "PCM_24"):
            note = f"源是 {src_sub or '未知'}，写成 24-bit"
            if src_sub.startswith(("FLOAT", "DOUBLE", "PCM_32")):
                note += "（浮点 / 32-bit 转 24-bit 只降位深，不改采样率）"
            warnings.append(note)
        if a.format == "mp3" and sr not in MP3_RATES:
            print(f"[ERROR] 源采样率 {sr} Hz，MP3 只支持 32 / 44.1 / 48 kHz；转 MP3 就得重采样（铁律 11 不做）。用 --format wav。")
            return EXIT_INPUT
        ffmpeg = find_tool("ffmpeg") if a.format == "mp3" else None
        if a.format == "mp3" and not ffmpeg:
            print("[ERROR] 转 MP3 要 ffmpeg，没找到（工作区 tools\\ffmpeg\\bin 或 PATH）。用 --format wav，或装好 ffmpeg 后再跑。")
            return EXIT_TOOL
        seg_dur = end - start
        warnings += duration_warnings(a.purpose, seg_dur)
        suffix = f"_{_tag(start)}-{_tag(end)}" if cut else ""
        dst = out / f"{name_base}_{a.purpose}{suffix}.{a.format}"
        if _same(dst, src):
            print("[ERROR] 输出文件就是输入文件，换一个 --out")
            return EXIT_INPUT
        out.mkdir(parents=True, exist_ok=True)
        copy_ok = (not cut and fade_ms == 0 and ((a.format == "wav" and ext == ".wav" and src_sub == subtype)
                                                 or (a.format == "mp3" and ext == ".mp3")))
        processing = []
        if copy_ok:
            shutil.copyfile(src, dst)
            processing.append("逐字节复制（没有截取、淡化或转换）")
            peak_db = None
        else:
            import numpy as np

            from common import read_audio, write_wav

            data, sr2 = read_audio(src)
            if sr2 != sr:
                warnings.append(f"解码后的采样率 {sr2} 和文件头 {sr} 不一致，按解码值 {sr2} 写")
                sr = sr2
            a0, a1 = int(round(start * sr)), min(data.shape[0], int(round(end * sr)))
            seg = np.array(data[a0:a1], dtype=np.float64)
            if cut:
                processing.append(f"截取 {fmt_t(start)} – {fmt_t(end)}（{a1 - a0} 个采样）")
            nf = int(round(fade_ms / 1000 * sr))
            if nf > 0:
                nf = min(nf, seg.shape[0] // 2)
                ramp = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, nf))
                seg[:nf] *= ramp[:, None]
                seg[-nf:] *= ramp[::-1][:, None]
                processing.append(f"两端余弦淡入淡出 {nf / sr * 1000:.1f} ms")
            peak = float(np.max(np.abs(seg))) if seg.size else 0.0
            peak_db = round(20 * math.log10(max(peak, 1e-12)), 2)
            if peak > 1.0:
                warnings.append(f"源里有超过 0 dBFS 的采样（{peak_db} dBFS，浮点源），写成整数 PCM 时会削波；本命令不改电平")
            if a.format == "wav":
                write_wav(dst, seg.astype(np.float32), sr, subtype)
                processing.append(f"写 WAV {sr} Hz / {bits}-bit")
            else:
                import studio_tools

                with tempfile.TemporaryDirectory(prefix="sp-prep-") as td:
                    tmp = Path(td) / "seg.wav"
                    write_wav(tmp, seg.astype(np.float32), sr, "PCM_24")
                    tmp_mp3 = Path(td) / "out.mp3"
                    try:
                        studio_tools.run_external([ffmpeg, "-hide_banner", "-v", "error", "-y", "-i", tmp, "-c:a", "libmp3lame",
                                                   "-b:a", "320k", "-ar", str(sr), tmp_mp3], out / "logs" / "ffmpeg-mp3.log",
                                                  timeout=600)
                    except Exception as e:  # noqa: BLE001
                        print(f"[ERROR] ffmpeg 转 MP3 失败: {e}")
                        return EXIT_FAIL
                    shutil.copyfile(tmp_mp3, dst)
                processing.append(f"ffmpeg libmp3lame 320k，{sr} Hz（没有重采样）")
            if peak_db is not None and peak_db < -60:
                warnings.append(f"这段几乎是静音（峰值 {peak_db} dBFS）")
        media = {"kind": "audio", "source": info, "segment": {"start_s": round(start, 3), "end_s": round(end, 3),
                                                              "duration_s": round(seg_dur, 3)},
                 "fade_ms": fade_ms, "format": a.format, "sample_rate": sr,
                 "subtype": subtype if a.format == "wav" else "mp3 320k", "peak_dbfs": peak_db, "processing": processing,
                 "limit_s": UPLOAD_MAX_S.get(a.purpose), "limit_note": LIMIT_NOTE}
        print(f"上传文件: {dst}")
        print(f"  源: {info['sr']} Hz / {info['subtype']} / {info['channels']} 声道 / {fmt_t(dur)}")
        print("  处理: " + "；".join(processing))

    record["media"] = media
    record["outputs"] = [{"path": str(dst.resolve()), "name": dst.name, "role": "upload", "bytes": dst.stat().st_size,
                          "sha256": sha256_file(dst)}]
    card = out / "upload-card.md"
    card.write_text(build_card(a.purpose, dst, src, media, warnings), encoding="utf-8")
    record["outputs"].append({"path": str(card.resolve()), "name": card.name, "role": "card", "bytes": card.stat().st_size,
                              "sha256": sha256_file(card)})
    record["warnings"] = warnings
    write_json(out / "suno-prep.json", record)
    for w in warnings:
        print("  ⚠ " + w)
    print(f"操作卡: {card}")
    print(f"manifest: {out / 'suno-prep.json'}")
    print("上传、Create 和页面上的权利确认由你本人点；Claude 只准备文件和卡片。")
    return EXIT_OK


def _tag(s: float) -> str:
    ms = int(round(s * 1000))
    m, rest = divmod(ms, 60000)
    sec, milli = divmod(rest, 1000)
    return f"{m}m{sec:02d}s" + (f"{milli:03d}" if milli else "")


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _is_suno_download(src: Path) -> bool:
    try:
        rel = src.resolve().relative_to(PROJECTS_DIR.resolve())
    except (ValueError, OSError):
        return False
    return len(rel.parts) >= 3 and rel.parts[1] in ("04_takes", "05_stems", "inbox")


def _is_midi_sketch(src: Path) -> bool:
    rep = src.with_name(f"{src.stem}_midi-report.json")
    try:
        return (read_json(rep) or {}).get("tool") == "midi_sketch"
    except Exception:  # noqa: BLE001
        return False


def build_card(purpose: str, dst: Path, src: Path, media: dict, warnings: list[str]) -> str:
    lines = [
        f"# Suno 上传操作卡：{purpose}",
        "",
        f"生成：{now_iso()}（sp.py suno-prep {TOOL_VERSION}）",
        "",
        "## 文件",
        f"- 上传文件：`{dst.resolve()}`",
        f"- 来源：`{src.resolve()}`",
    ]
    if media["kind"] == "audio":
        seg = media["segment"]
        lines += [f"- 片段：{fmt_t(seg['start_s'])} – {fmt_t(seg['end_s'])}（{seg['duration_s']} s），"
                  f"{media['sample_rate']} Hz，{media['subtype']}，淡入淡出 {media['fade_ms']:g} ms",
                  f"- 时长上限：{(str(int(media['limit_s'] // 60)) + ' 分钟') if media['limit_s'] else '文档没写'}（{LIMIT_NOTE}）"]
    else:
        lines += [f"- MIDI：格式 {media['format']}，{media['n_tracks']} 轨，{media['n_notes']} 个音符，{media['duration_s']} s"]
    lines += [
        "",
        "## 被识别拦截时",
        "- Suno 会识别并拦截第三方录音和已发行歌词。被拦时不做任何规避处理（变调、加噪、截短等）；"
        "页面上的确认由你本人点。",
        "",
        "## Suno 入口",
        *[f"- {x}" for x in ENTRY[purpose]],
        "",
        "## Style 怎么写",
        f"- {STYLE_HINT[purpose]}",
        "- Style 里不写艺人名、歌名、否定词、和弦级数；模型用最新非 mini 旗舰（v6），Personalize（My Taste）Off，不点魔杖。",
        "",
        "## 谁来点",
        f"- {WHO}",
        "",
        "## 预计积分",
        f"- {CREDITS[purpose]}",
        "",
        "## 提醒",
    ]
    lines += [f"- {w}" for w in warnings] or ["- 无"]
    lines += ["", "生成后记进 takes.csv（channel 列写 Cover / MIDI / Studio 等）；下载仍由你本人点。", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
