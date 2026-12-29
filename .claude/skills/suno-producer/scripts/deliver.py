"""在现有交付包之外补交付物：带标签的文件、歌词时间轴、TV 版、30/60 秒剪辑、全部文件的清单。

用法
  sp.py deliver <项目>                              # 全做，写进 08_delivery/07_release（已有就用 07_release_2，不覆盖）
  sp.py deliver <项目> --only tags,lyrics           # 只做几组：tags lyrics versions clips
  sp.py deliver <项目> --meta 发行信息.yaml --cover 封面.jpg
  sp.py deliver <项目> --align audio-lyrics-alignment-xxxx.json      # 用 Suno 的对齐结果做歌词时间
  sp.py deliver <项目> --cd                         # 另出 16-bit/44.1 kHz（由母带重采样得到，默认不做）
  sp.py deliver <项目> --sped-up --slowed           # 另出加速版（默认 1.25 倍）、放慢加混响版（默认 0.85 倍）；要别的倍率写在后面，如 --sped-up 1.2；默认不做

--meta 能写：title artist album year language genre bpm key isrc composer lyricist producer comment。没写的能从项目里读就读，
读不到就空着并列进“要你填”。ISRC、权利信息只抄你给的，不编造。
WAV 的 bext、iXML 只写描述和时间；写完读回核对，音频数据逐字节不变。24-bit WAV 不经过 ffmpeg。
歌词时间只来自转写（01_analysis/transcript.json）或 Suno 对齐结果；没有来源就说明缺什么，不编时间。
清单 delivery-manifest.json / .md 列出整个交付包每个文件的 sha256、规格、响度、真峰值和来源，也列出原始 Suno 下载件。

没做：DDP、Dolby Atmos、C2PA 签名、自动上传。
退出码：0 做完；1 有一组失败或核对没过；2 输入有误；3 缺 ffmpeg。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import struct
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import SKILL_DIR, db, find_tool, is_lossless_codec, load_genre, now_iso, read_audio, read_json, resolve_project, run, sha256_file, utf8_stdio, write_json, write_wav  # noqa: E402

DATA_DIR = SKILL_DIR / "references" / "post" / "master"
GROUPS = ("tags", "lyrics", "versions", "clips")
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".aif", ".aiff", ".ogg", ".opus"}
META_KEYS = ("title", "artist", "album", "year", "language", "genre", "bpm", "key", "isrc", "composer", "lyricist", "producer", "comment")
LANG3 = {"zh": "zho", "en": "eng", "ko": "kor", "ja": "jpn", "vi": "vie"}
ISRC_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")


class DeliverError(ValueError):
    """输入有误，或者写完核对没过。"""


def load_spec() -> dict:
    import yaml

    return yaml.safe_load((DATA_DIR / "delivery.yaml").read_text(encoding="utf-8-sig"))


# ============================================================ WAV 的 bext / iXML（标准库）
def riff_chunks(b: bytes) -> list[tuple[bytes, int, int]]:
    """[(块名, 数据起点, 长度)]。只认 RIFF/WAVE。"""
    if b[:4] != b"RIFF" or b[8:12] != b"WAVE":
        raise DeliverError("不是 RIFF/WAVE 文件")
    out, i = [], 12
    while i + 8 <= len(b):
        size = struct.unpack("<I", b[i + 4 : i + 8])[0]
        out.append((b[i : i + 4], i + 8, min(size, len(b) - i - 8)))
        i += 8 + size + (size & 1)
    return out


def _fixed(s: str, n: int) -> bytes:
    """bext 的定长字段只能放 ASCII：别的字符换成 ?，多的截掉。"""
    return s.encode("ascii", "replace")[:n].ljust(n, b"\0")


def bext_chunk(description: str, when: dt.datetime, history: str) -> bytes:
    """EBU Tech 3285 的 bext，版本 1（不带响度字段）。UMID 留空，时间参考是 0。"""
    b = _fixed(description, 256) + _fixed("suno-producer", 32) + _fixed("", 32) + _fixed(when.strftime("%Y-%m-%d"), 10) + _fixed(when.strftime("%H:%M:%S"), 8)
    b += struct.pack("<QH", 0, 1) + b"\0" * 64 + b"\0" * 190
    return b + history.encode("ascii", "replace")


def ixml_chunk(title: str, note: str, when: dt.datetime) -> bytes:
    x = ('<?xml version="1.0" encoding="UTF-8"?>\n<BWFXML>\n<IXML_VERSION>1.61</IXML_VERSION>\n'
         f"<PROJECT>{escape(title)}</PROJECT>\n<NOTE>{escape(note)}</NOTE>\n"
         f"<BEXT><BWF_DESCRIPTION>{escape(note)}</BWF_DESCRIPTION><BWF_ORIGINATION_DATE>{when:%Y-%m-%d}</BWF_ORIGINATION_DATE>"
         f"<BWF_ORIGINATION_TIME>{when:%H:%M:%S}</BWF_ORIGINATION_TIME></BEXT>\n</BWFXML>\n")
    return x.encode("utf-8")


def write_bwf(src: Path, dst: Path, title: str, note: str, note_ascii: str, when: dt.datetime | None = None) -> dict:
    """把 src 的 fmt、data 原样搬过去，另加 bext 和 iXML。写完读回：音频数据逐字节相同才算成。"""
    b = Path(src).read_bytes()
    ck = riff_chunks(b)
    when = when or dt.datetime.now()
    fmt = next((b[o : o + n] for k, o, n in ck if k == b"fmt "), None)
    data = next(((o, n) for k, o, n in ck if k == b"data"), None)
    if fmt is None or data is None:
        raise DeliverError(f"{Path(src).name} 缺 fmt 或 data 块")
    ch, sr, bits = struct.unpack("<H", fmt[2:4])[0], struct.unpack("<I", fmt[4:8])[0], struct.unpack("<H", fmt[14:16])[0]
    hist = f"A=PCM,F={sr},W={bits},M={'stereo' if ch == 2 else 'mono' if ch == 1 else 'multitrack'},T=suno-producer\r\n"
    parts = [(b"bext", bext_chunk(note_ascii, when, hist)), (b"iXML", ixml_chunk(title, note, when)), (b"fmt ", fmt)]
    parts += [(k, b[o : o + n]) for k, o, n in ck if k == b"fact"]
    parts.append((b"data", b[data[0] : data[0] + data[1]]))
    body = b"WAVE" + b"".join(k + struct.pack("<I", len(v)) + v + (b"\0" if len(v) & 1 else b"") for k, v in parts)
    if len(body) > 0xFFFFFFFF:
        raise DeliverError("文件超过 4 GB，RIFF 放不下")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    back = read_wav_tags(dst)
    c = dst.read_bytes()
    o, n = next((o, n) for k, o, n in riff_chunks(c) if k == b"data")
    same = c[o : o + n] == b[data[0] : data[0] + data[1]]
    ok = same and back["bext"] is not None and back["bext"]["description"] == note_ascii.encode("ascii", "replace")[:256].decode() and back["ixml"] is not None and escape(title) in back["ixml"]
    if not ok:
        raise DeliverError(f"{dst.name} 写完读回对不上（音频数据{'相同' if same else '不同'}）")
    return {"audio_bytes_identical": same, "bext": back["bext"], "ixml_bytes": len(back["ixml"].encode("utf-8"))}


def read_wav_tags(path: Path) -> dict:
    """读 WAV 里的 bext、iXML、LIST/INFO，列出有哪些块。"""
    b = Path(path).read_bytes()
    out: dict = {"chunks": [], "bext": None, "ixml": None, "info": {}, "c2pa": False}
    for k, o, n in riff_chunks(b):
        name = k.decode("latin-1").strip()
        out["chunks"].append({"id": name, "bytes": n})
        v = b[o : o + n]
        if k == b"bext" and n >= 602:
            z = [v[a : a + w].split(b"\0")[0].decode("ascii", "replace") for a, w in ((0, 256), (256, 32), (320, 10), (330, 8))]
            out["bext"] = {"description": z[0], "originator": z[1], "date": z[2], "time": z[3], "time_reference": struct.unpack("<Q", v[338:346])[0],
                           "version": struct.unpack("<H", v[346:348])[0], "coding_history": v[602:].split(b"\0")[0].decode("ascii", "replace").strip()}
        elif k == b"iXML":
            out["ixml"] = v.decode("utf-8", "replace")
        elif name.upper() == "C2PA":
            out["c2pa"] = True
        elif k == b"LIST" and v[:4] == b"INFO":
            i = 4
            while i + 8 <= len(v):
                m = struct.unpack("<I", v[i + 4 : i + 8])[0]
                out["info"][v[i : i + 4].decode("latin-1")] = v[i + 8 : i + 8 + m].split(b"\0")[0].decode("utf-8", "replace")
                i += 8 + m + (m & 1)
    return out


# ============================================================ MP3 的 ID3v2.3（标准库；ffmpeg 会把歌词写成 TXXX，播放器不认）
def _utf16(s: str) -> bytes:
    return b"\xff\xfe" + s.encode("utf-16-le")


def _frame(fid: str, data: bytes) -> bytes:
    return fid.encode("ascii") + struct.pack(">IH", len(data), 0) + data


def build_id3(tags: dict, lang: str, cover: tuple[str, bytes] | None) -> bytes:
    ids = {"title": "TIT2", "artist": "TPE1", "album": "TALB", "year": "TYER", "genre": "TCON", "bpm": "TBPM", "key": "TKEY", "isrc": "TSRC", "composer": "TCOM", "lyricist": "TEXT"}
    fr = b"".join(_frame(f, b"\x01" + _utf16(str(tags[k]))) for k, f in ids.items() if tags.get(k))
    fr += _frame("TLAN", b"\x01" + _utf16(lang)) if lang else b""
    l3 = (lang or "und").encode("ascii")[:3].ljust(3, b"\0")
    for fid, k in (("COMM", "comment"), ("USLT", "lyrics")):
        if tags.get(k):
            fr += _frame(fid, b"\x01" + l3 + _utf16("") + b"\0\0" + _utf16(str(tags[k])))
    if cover:
        fr += _frame("APIC", b"\0" + cover[0].encode("ascii") + b"\0\x03\0" + cover[1])
    n = len(fr) + 1024
    return b"ID3\x03\0\0" + bytes((n >> s) & 0x7F for s in (21, 14, 7, 0)) + fr + b"\0" * 1024


def read_id3(path: Path) -> dict:
    """读回 ID3v2.3：文字帧、COMM、USLT；APIC 只报类型和大小。"""
    b = Path(path).read_bytes()
    if b[:4] != b"ID3\x03":
        return {}
    size = sum(v << s for v, s in zip(b[6:10], (21, 14, 7, 0)))
    out, i, end = {}, 10, 10 + size
    while i + 10 <= end and b[i] != 0:
        fid, n = b[i : i + 4].decode("latin-1"), struct.unpack(">I", b[i + 4 : i + 8])[0]
        v = b[i + 10 : i + 10 + n]
        if fid.startswith("T"):
            out[fid] = v[1:].decode("utf-16")
        elif fid in ("COMM", "USLT"):
            rest = v[4:]
            k = next(j for j in range(0, len(rest), 2) if rest[j : j + 2] == b"\0\0")
            out[fid] = rest[k + 2 :].decode("utf-16")
            out[fid + ".lang"] = v[1:4].decode("latin-1")
        elif fid == "APIC":
            out[fid] = {"mime": v[1:].split(b"\0")[0].decode("latin-1"), "bytes": n}
        i += 10 + n
    return out


# ============================================================ 元数据
def key_tag(key: str | None) -> str | None:
    """'G minor' → 'Gm'，'C# major' → 'C#'。看不懂返回 None。"""
    m = re.match(r"^\s*([A-Ga-g])\s*([#b♯♭]?)\s*[- ]?\s*(major|maj|minor|min|m|大调|小调)?\s*$", str(key or ""))
    if not m:
        return None
    return m.group(1).upper() + m.group(2).replace("♯", "#").replace("♭", "b") + ("m" if (m.group(3) or "") in ("minor", "min", "m", "小调") else "")


def _take_row(project: Path, take: str | None) -> dict:
    import csv

    f = project / "takes.csv"
    if not (f.is_file() and take):
        return {}
    with open(f, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            cid = (row.get("suno_clip_id_or_url") or "").strip().rsplit("/", 1)[-1]
            if cid and cid in take:
                return row
    return {}


def collect_meta(project: Path, given: dict, lines: list[dict], spec: dict) -> dict:
    """发行信息：你给的 > 项目里读到的 > 空着。返回 {tags, sources, to_fill, lang3, comment_ascii, title}。"""
    from form_audit import declared_info
    from lyric_lint import line_lang

    pj = read_json(project / "project.json", {}) or {}
    take = pj.get("last_take") or pj.get("selected_take")
    row = _take_row(project, take)
    info = declared_info(project)
    v: dict = {k: given.get(k) for k in META_KEYS}
    src = {k: "你给的" for k in META_KEYS if v[k] not in (None, "")}

    def put(k, val, where):
        if v[k] in (None, "") and val not in (None, ""):
            v[k], src[k] = val, where

    put("title", pj.get("title"), "project.json title")
    put("title", row.get("title"), "takes.csv")
    put("title", pj.get("name") or project.name, "项目名")
    put("year", dt.date.today().year, "今年")
    langs = [line_lang(q["text"]) for q in lines]
    langs = [q for q in langs if q]
    put("language", max(set(langs), key=langs.count) if langs else None, "歌词的多数语言")
    put("bpm", info["bpm"], info["bpm_source"])
    put("key", info["key"], info["key_source"])
    model = row.get("model") or (pj.get("suno") or {}).get("model")
    cid = (row.get("suno_clip_id_or_url") or "").strip().rsplit("/", 1)[-1]
    made = f"AI-generated with Suno{' ' + model if model else ''}{f' (clip {cid})' if cid else ''}; processed and mastered locally with suno-producer"
    put("comment", made, "takes.csv 和 project.json")
    if v["isrc"]:
        v["isrc"] = str(v["isrc"]).replace("-", "").upper()
        if not ISRC_RE.match(v["isrc"]):
            raise DeliverError(f"ISRC 的格式不对（两位国家码、三位登记码、七位数字）: {given.get('isrc')}")
    fill = [k for k in ("artist", "album", "genre", "key", "language", "isrc", "composer", "lyricist") if v[k] in (None, "")]
    if v["artist"] in (None, ""):
        v["artist"] = spec["tags"]["artist_placeholder"]
        src["artist"] = "占位"
    if v["bpm"] is not None:
        v["bpm"] = int(round(float(v["bpm"])))
    lang = str(v["language"] or "").strip().lower()
    return {"title": str(v["title"]), "values": v, "sources": src, "to_fill": fill, "lang3": LANG3.get(lang, lang if len(lang) == 3 else ""), "key_tag": key_tag(v["key"]), "made": made}


def _cover_bytes(cover: Path | None, max_px: int, tmp: Path) -> tuple[str, bytes] | None:
    if not cover:
        return None
    small = tmp / "cover_small.jpg"
    r = run([find_tool("ffmpeg"), "-v", "error", "-y", "-i", cover, "-frames:v", "1", "-vf", f"scale='min({max_px},iw)':-2", "-q:v", "3", small], check=False)
    if r.returncode != 0 or not small.is_file():
        raise DeliverError(f"封面读不了: {cover.name}")
    return "image/jpeg", small.read_bytes()


def _ff_tags(path: Path) -> dict:
    r = run([find_tool("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", path], check=False)
    d = json.loads(r.stdout or "{}")
    tags = {k.lower(): v for k, v in ((d.get("format") or {}).get("tags") or {}).items()}
    return {"tags": tags, "duration_s": float((d.get("format") or {}).get("duration") or 0), "pictures": sum(1 for s in d.get("streams") or [] if (s.get("disposition") or {}).get("attached_pic"))}


def write_tagged(wav: Path, out: Path, stem: str, formats: list[str], meta: dict, suffix: str, lyrics: str | None, cover: Path | None, spec: dict, tmp: Path) -> list[dict]:
    """从母带 WAV 出带标签的文件。每个写完都读回核对；FLAC 另核对解码后和母带逐样本相同。"""
    import soundfile as sf

    v = meta["values"]
    title = meta["title"] + suffix
    base = {"title": title, "artist": v["artist"], "album": v["album"], "year": v["year"], "genre": v["genre"], "bpm": v["bpm"], "key": meta["key_tag"], "comment": v["comment"],
            "isrc": v["isrc"] if not suffix else None, "composer": v["composer"], "lyricist": v["lyricist"], "lyrics": lyrics}
    base = {k: str(x) for k, x in base.items() if x not in (None, "")}
    ff, rows = find_tool("ffmpeg"), []
    out.mkdir(parents=True, exist_ok=True)
    small = _cover_bytes(cover, int(spec["tags"]["cover_max_px"]), tmp) if {"mp3", "m4a"} & set(formats) else None
    dur = sf.info(str(wav)).duration

    def check(path, want: dict, got: dict, extra_ok=True, note=""):
        miss = [k for k, x in want.items() if got.get(k) != x]
        rows.append({"file": path, "format": path.suffix[1:], "from": wav, "tags": sorted(want), "readback_ok": not miss and bool(extra_ok), "readback_missing": miss, "note": note})

    for f in formats:
        dst = out / f"{stem}.{f}"
        if f == "wav":
            info = write_bwf(wav, dst, title, base["comment"], f"{title}. {base['comment']}" if title.isascii() else base["comment"])
            rows.append({"file": dst, "format": "wav", "from": wav, "tags": ["bext", "iXML"], "readback_ok": True, "readback_missing": [], "note": "音频数据和母带逐字节相同", "bext": info["bext"]})
        elif f == "flac":
            names = {"title": "TITLE", "artist": "ARTIST", "album": "ALBUM", "year": "DATE", "genre": "GENRE", "bpm": "BPM", "key": "INITIALKEY", "comment": "COMMENT", "isrc": "ISRC", "composer": "COMPOSER", "lyricist": "LYRICIST", "lyrics": "LYRICS"}
            t = {names[k]: x for k, x in base.items()}
            if meta["lang3"]:
                t["LANGUAGE"] = meta["lang3"]
            cmd = [ff, "-v", "error", "-y", "-i", wav, *(["-i", cover, "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"] if cover else ["-map", "0:a"]), "-c:a", "flac", "-map_metadata", "-1"]
            run([*cmd, *sum((["-metadata", f"{k}={x}"] for k, x in t.items()), []), dst])
            a, _ = sf.read(str(wav), dtype="int32")
            b, _ = sf.read(str(dst), dtype="int32")
            same, g = np.array_equal(a, b), _ff_tags(dst)
            check(dst, {k.lower(): x for k, x in t.items()}, g["tags"], same and (not cover or g["pictures"] == 1), "解码后和母带逐样本相同" if same else "解码后和母带不一样")
        elif f == "mp3":
            raw = tmp / f"{stem}.raw.mp3"
            run([ff, "-v", "error", "-y", "-i", wav, "-map", "0:a", "-map_metadata", "-1", "-c:a", "libmp3lame", "-b:a", spec["tags"]["mp3"]["bitrate"], "-id3v2_version", "0", "-write_id3v1", "0", raw])
            dst.write_bytes(build_id3(base, meta["lang3"], small) + raw.read_bytes())
            raw.unlink()
            g, probe = read_id3(dst), _ff_tags(dst)
            ids = {"title": "TIT2", "artist": "TPE1", "album": "TALB", "year": "TYER", "genre": "TCON", "bpm": "TBPM", "key": "TKEY", "comment": "COMM", "isrc": "TSRC", "composer": "TCOM", "lyricist": "TEXT", "lyrics": "USLT"}
            check(dst, base, {k: g.get(i) for k, i in ids.items()}, abs(probe["duration_s"] - dur) < 0.1 and probe["tags"].get("title") == title and (not small or probe["pictures"] == 1), "ffprobe 也能读到标题、时长一致")
        elif f == "m4a":
            names = {"title": "title", "artist": "artist", "album": "album", "year": "date", "genre": "genre", "comment": "comment", "composer": "composer", "lyrics": "lyrics"}
            t = {names[k]: x for k, x in base.items() if k in names}
            pic = tmp / "cover_small.jpg"
            cmd = [ff, "-v", "error", "-y", "-i", wav, *(["-i", pic, "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"] if small else ["-map", "0:a"]), "-map_metadata", "-1", "-c:a", "aac", "-b:a", spec["tags"]["m4a"]["bitrate"], "-movflags", "+faststart"]
            if base.get("bpm"):
                cmd += ["-metadata", f"tmpo={base['bpm']}"]
            if meta["lang3"]:
                cmd += ["-metadata:s:a:0", f"language={meta['lang3']}"]
            run([*cmd, *sum((["-metadata", f"{k}={x}"] for k, x in t.items()), []), dst])
            g = _ff_tags(dst)
            check(dst, t, g["tags"], abs(g["duration_s"] - dur) < 0.1 and (not small or g["pictures"] == 1), "M4A 没有标准的调号字段，所以没写调")
        else:
            raise DeliverError(f"delivery.yaml 里有不认识的格式: {f}")
    return rows


# ============================================================ 歌词时间轴
def lyric_lines(text: str) -> list[dict]:
    """歌词文本 → [{section, text}]。注释、段落标签不要。"""
    from transcribe import parse_lyrics

    return [{"section": s["name"], "text": ln} for s in parse_lyrics(re.sub(r"<!--.*?-->", "", text or "", flags=re.S)) for ln in s["lines"]]


def project_lyrics(project: Path) -> tuple[list[dict], Path | None]:
    """要显示的歌词：先用 02_brief/lyrics.md，没有就用输入卡的 Lyrics（卡里可能有为咬字换的同音字）。"""
    f = project / "02_brief" / "lyrics.md"
    if f.is_file():
        lines = lyric_lines(f.read_text(encoding="utf-8-sig"))
        if lines:
            return lines, f
    from transcribe import read_project_lyrics

    secs, card = read_project_lyrics(project)
    body = "\n".join("\n".join([f"[{s['tag']}]" if s["tag"] else "", *s["lines"]]) for s in secs)
    lines = lyric_lines(body)
    return lines, card if lines else None


def _words_in(obj) -> list[dict]:
    """在 Suno 对齐结果里找逐词列表（可能包在 alignment 里）。"""
    if isinstance(obj, list):
        if obj and isinstance(obj[0], dict) and "word" in obj[0] and ("start_s" in obj[0] or "start" in obj[0]):
            return obj
        for v in obj:
            hit = _words_in(v)
            if hit:
                return hit
    elif isinstance(obj, dict):
        for k in ("words", "alignment", *obj):
            if k in obj:
                hit = _words_in(obj[k])
                if hit:
                    return hit
    return []


def read_timing(path: Path) -> tuple[list[dict], str, str | None]:
    """读时间来源，返回 (转写那种 segments, 种类, 对齐结果自带的歌词文本)。"""
    d = read_json(path, None)
    if isinstance(d, dict) and isinstance(d.get("segments"), list):
        return d["segments"], "本机转写", "\n".join(str(s.get("text", "")).strip() for s in d["segments"])
    words = [w for w in _words_in(d) if w.get("success", True)]
    if not words:
        raise DeliverError(f"{path.name} 里没有逐词时间（要转写的 segments，或 Suno 对齐结果的 words）")
    depth, out = 0, []  # 方括号里的段落标签不参与对齐，标签可能被切在几个词里
    for w in words:
        s = ""
        for ch in str(w["word"]):
            depth += ch == "["
            s += "" if depth else ch
            depth -= ch == "]" and depth > 0
        out.append({"word": s, "start": float(w.get("start_s", w.get("start"))), "end": float(w.get("end_s", w.get("end")))})
    return [{"start": out[0]["start"], "end": out[-1]["end"], "text": "", "words": out}], "Suno 对齐", "".join(str(w["word"]) for w in words)


def _items(text: str) -> list[dict]:
    """把一行切成能单独给时间的块：拉丁词一个一块，汉字、假名、谚文一个字一块；标点跟着前一块。"""
    from transcribe import WORD_RE

    out: list[dict] = []
    for chunk in text.split():
        hits = list(WORD_RE.finditer(unicodedata.normalize("NFKC", chunk).lower()))
        if len(unicodedata.normalize("NFKC", chunk)) != len(chunk) or len(hits) <= 1:
            out.append({"text": chunk, "tokens": len(hits), "space": bool(out)})
            continue
        for i, h in enumerate(hits):
            a = 0 if i == 0 else h.start()
            b = hits[i + 1].start() if i + 1 < len(hits) else len(chunk)
            out.append({"text": chunk[a:b], "tokens": 1, "space": bool(out) and i == 0})
    return out


def time_lines(lines: list[dict], segments: list[dict], cfg: dict, duration: float) -> tuple[list[dict], list[dict]]:
    """把歌词行对到有时间的词上。返回 (有时间的行, 没时间的行和原因)。对不上的行不给时间。"""
    import difflib

    from transcribe import _transcript_tokens, tokenize

    items = [_items(q["text"]) for q in lines]
    flat = [(t, i) for i, q in enumerate(lines) for t in tokenize(q["text"])]
    tr = [t for t in _transcript_tokens(segments) if t[2] > t[1] >= 0]
    sm = difflib.SequenceMatcher(None, [a for a, _ in flat], [b[0] for b in tr], autojunk=False)
    hit: dict[int, int] = {b.a + k: b.b + k for b in sm.get_matching_blocks() for k in range(b.size)}
    durs = sorted(e - s for _, s, e in tr)
    tok_s = durs[len(durs) // 2] if durs else 0.3
    first: dict[int, int] = {}
    for n, (_, i) in enumerate(flat):
        first.setdefault(i, n)
    count = {i: sum(1 for _, j in flat if j == i) for i in first}
    done, missing = [], []
    for i, q in enumerate(lines):
        if i not in first:
            missing.append({**q, "reason": "这一行没有可以对的字"})
            continue
        idx = range(first[i], first[i] + count[i])
        got = [k for k in idx if k in hit]
        ratio = len(got) / count[i]
        if ratio < cfg["min_match"]:
            missing.append({**q, "reason": f"只对上 {ratio:.0%} 的字（线是 {cfg['min_match']:.0%}）"})
            continue
        t0, back = tr[hit[got[0]]][1], got[0] - first[i]
        start = max(0.0, t0 - back * tok_s) if 0 < back <= cfg["max_backdate_tokens"] else t0
        row = {**q, "start": start, "end": tr[hit[got[-1]]][2], "match": round(ratio, 2), "backdated": bool(0 < back <= cfg["max_backdate_tokens"]), "words": []}
        if sum(t["tokens"] for t in items[i]) == count[i]:
            k, words, pend = first[i], [], ""
            for it in items[i]:
                ts = [tr[hit[j]] for j in range(k, k + it["tokens"]) if j in hit]
                k += it["tokens"]
                txt = (" " if it["space"] else "") + it["text"]
                if ts:
                    words.append({"text": pend + txt, "start": ts[0][1], "end": ts[-1][2]})
                    pend = ""
                elif words:
                    words[-1]["text"] += txt  # 没对上的词并进前一个，不给它编时间
                else:
                    pend += txt
            row["words"] = words
        done.append(row)
    return tidy(done, missing, cfg, duration), missing


def tidy(rows: list[dict], missing: list[dict], cfg: dict, duration: float) -> list[dict]:
    """保证按时间往前走、不重叠、不超出时长；太短的行往后延一点，但不碰下一行。"""
    out: list[dict] = []
    gap = float(cfg["gap_s"])
    for r in rows:
        r = dict(r)
        r["start"], r["end"] = max(0.0, float(r["start"])), min(float(duration), float(r["end"]))
        if out and r["start"] <= out[-1]["start"] + gap:
            missing.append({"section": r["section"], "text": r["text"], "reason": "时间比上一行还早，信不过"})
            continue
        if r["end"] <= r["start"]:
            missing.append({"section": r["section"], "text": r["text"], "reason": "时间超出音频长度或长度为零"})
            continue
        if out and out[-1]["end"] > r["start"] - gap:
            out[-1]["end"] = r["start"] - gap
        out.append(r)
    for i, r in enumerate(out):
        lim = (out[i + 1]["start"] - gap) if i + 1 < len(out) else duration
        r["end"] = min(max(r["end"], r["start"] + float(cfg["min_show_s"])), lim)
        r["words"] = [{**w, "start": min(max(w["start"], r["start"]), r["end"]), "end": min(max(w["end"], r["start"]), r["end"])} for w in r["words"]]
        prev = r["start"]
        for w in r["words"]:
            w["start"] = max(w["start"], prev)
            w["end"] = max(w["end"], w["start"])
            prev = w["start"]
    return [r for r in out if r["end"] - r["start"] >= 0.05]


def refine_starts(rows: list[dict], vocal: Path, cfg: dict) -> dict:
    """转写常把一行的开头标得太早（把前面的空当算进第一个字）。对着主唱分轨看：标的开头是静的，就挪到人声真正响起来的地方。
    只往后挪，不超过第一个字的结尾；用的是量到的人声电平，不是估的。返回挪了几行、挪了多少。"""
    x, sr = read_audio(vocal)
    h = max(1, int(0.01 * sr))
    n = x.shape[0] // h
    e = 10 * np.log10(np.maximum(np.mean(np.square(x[: n * h], dtype=np.float64).reshape(n, -1), axis=1), 1e-12))
    on = e > np.percentile(e, 99) - float(cfg["vocal_onset_below_peak_db"])
    moved = []
    for r in rows:
        if not r["words"] or r["backdated"]:
            continue
        a, b = int(r["start"] / 0.01), min(n, int((r["words"][0]["end"] - 0.05) / 0.01))
        if a >= b or on[a : a + 3].any():
            continue
        k = np.flatnonzero(on[a:b])
        if k.size:
            t = round((a + int(k[0])) * 0.01, 2)
            moved.append(t - r["start"])
            r["start"] = r["words"][0]["start"] = t
    return {"moved_lines": len(moved), "median_shift_s": round(float(np.median(moved)), 2) if moved else 0.0, "max_shift_s": round(max(moved), 2) if moved else 0.0, "vocal": vocal.name}


def check_timing(rows: list[dict], duration: float) -> list[str]:
    """时间是不是合法：结束晚于开始、按顺序、不重叠、不超出时长。返回问题列表。"""
    bad = []
    for i, r in enumerate(rows):
        if not r["end"] > r["start"] >= 0:
            bad.append(f"第 {i + 1} 行结束不晚于开始")
        if r["end"] > duration + 0.01:
            bad.append(f"第 {i + 1} 行超出音频长度")
        if i and r["start"] < rows[i - 1]["end"]:
            bad.append(f"第 {i + 1} 行和上一行重叠")
    return bad


def _clock(t: float, sep: str, hours: bool = True, digits: int = 3) -> str:
    u = 10**digits
    n = int(round(t * u))
    h, m, s = n // (3600 * u), n // (60 * u) % 60, n // u % 60
    if not hours:
        return f"{h * 60 + m:02d}:{s:02d}{sep}{n % u:0{digits}d}"
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{n % u:0{digits}d}"


def to_lrc(rows: list[dict], meta: dict, duration: float, words: bool = False, blank_after_s: float = 5.0) -> str:
    head = [f"[ti:{meta['title']}]", f"[ar:{meta['values']['artist']}]"] + ([f"[al:{meta['values']['album']}]"] if meta["values"]["album"] else [])
    out = head + [f"[length:{_clock(duration, '.', False, 2)[:5]}]", "[re:suno-producer]"]
    for i, r in enumerate(rows):
        body = r["text"]
        if words and r["words"]:
            body = "".join((" " if w["text"].startswith(" ") else "") + f"<{_clock(w['start'], '.', False, 2)}>" + w["text"].lstrip() for w in r["words"]) + f" <{_clock(r['words'][-1]['end'], '.', False, 2)}>"
        out.append(f"[{_clock(r['start'], '.', False, 2)}]{body}")
        nxt = rows[i + 1]["start"] if i + 1 < len(rows) else duration
        if nxt - r["end"] > blank_after_s:
            out.append(f"[{_clock(r['end'], '.', False, 2)}]")  # 间奏里不留着上一句
    return "\n".join(out) + "\n"


def to_srt(rows: list[dict]) -> str:
    return "\n".join(f"{i}\n{_clock(r['start'], ',')} --> {_clock(r['end'], ',')}\n{r['text']}\n" for i, r in enumerate(rows, 1))


def to_vtt(rows: list[dict]) -> str:
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    return "WEBVTT\n\n" + "\n".join(f"{_clock(r['start'], '.')} --> {_clock(r['end'], '.')}\n{esc(r['text'])}\n" for r in rows)


def to_ass(rows: list[dict], title: str) -> str:
    """有逐词时间的行带卡拉OK的 \\k（百分之一秒）。字体只写通用名，画面尺寸 1920×1080。"""
    head = ("[Script Info]\n" f"Title: {title}\n" "ScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Arial,64,&H00FFFFFF,&H00A0A0A0,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,70,1\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")

    def esc(s):
        return s.replace("\\", "\\\\").replace("{", "(").replace("}", ")")

    def t(v):
        s = _clock(v, ".", True, 2)
        return s[1:] if s.startswith("0") else s

    out = []
    for r in rows:
        body = esc(r["text"])
        if r["words"]:
            cur, parts = int(round(r["start"] * 100)), []
            for w in r["words"]:
                a, b = int(round(w["start"] * 100)), int(round(w["end"] * 100))
                if a > cur:
                    parts.append(f"{{\\k{a - cur}}}")
                parts.append(f"{{\\k{max(0, b - max(a, cur))}}}{esc(w['text'])}")
                cur = max(cur, b)
            body = "".join(parts)
        out.append(f"Dialogue: 0,{t(r['start'])},{t(r['end'])},Default,,0,0,0,,{body}")
    return head + "\n".join(out) + "\n"


def find_timing(project: Path, given: Path | None, take: str | None) -> tuple[Path | None, str]:
    """时间来源：你给的 > 01_analysis/transcript.json > 01_analysis 里 id 对得上这个 take 的 Suno 对齐结果。返回 (文件, 说明)。"""
    if given:
        return given, "你给的"
    t = project / "01_analysis" / "transcript.json"
    if t.is_file():
        return t, "本机转写"
    alls = sorted((project / "01_analysis").rglob("*lyrics-alignment*.json"))
    ok = []
    for f in alls:
        d = read_json(f, {})
        cid = str(d.get("audio_id") or "") if isinstance(d, dict) else ""
        if take and cid and (cid in take or take.split(".")[0].endswith(cid[:8])):
            ok.append(f)
    if ok:
        return ok[0], "Suno 对齐（id 和选定的 take 一致）"
    if alls:
        return None, f"01_analysis 里有 {len(alls)} 份 Suno 对齐结果，但 id 都和选定的整曲对不上；确认是哪一份后用 --align 指定"
    return None, "没有时间来源：跑 sp.py transcribe <主唱分轨> --project <项目>，或用 --align 给 Suno 的逐词对齐结果"


def make_lyrics(project: Path, out: Path, stem: str, meta: dict, lines: list[dict], card: Path | None, duration: float, given: Path | None, take: str | None, spec: dict) -> dict:
    cfg = spec["lyrics"]
    res: dict = {"files": [], "timing_source": None, "lines": len(lines), "timed": 0, "missing": [], "problems": []}
    f, how = find_timing(project, given, take)
    text = None
    if f:
        segs, kind, text = read_timing(f)
        res["timing_source"] = f"{how}：{f.name}"
        if not lines:
            lines = lyric_lines(text)
            res["note"] = "项目里没有歌词文件，用的是" + ("转写出来的文字，没有校对" if kind == "本机转写" else "对齐结果自带的歌词")
            res["lines"] = len(lines)
    if not lines:
        res["problems"].append("没有歌词文本（02_brief/lyrics.md、输入卡都没有），也没有转写" if not f else "时间来源里没有歌词文字")
        return res
    out.mkdir(parents=True, exist_ok=True)
    plain, prev = [], None
    for q in lines:
        if prev is not None and q["section"] != prev:
            plain.append("")
        prev = q["section"]
        plain.append(q["text"])
    res["plain"] = "\n".join(plain)

    def save(name: str, body: str):
        p = out / name
        p.write_text(body, encoding="utf-8", newline="\n")
        res["files"].append(p)

    save(f"{stem}.txt", res["plain"] + "\n")
    res["text_source"] = card.name if card else res["timing_source"]
    if not f:
        res["problems"].append(how)
        return res
    rows, missing = time_lines(lines, segs, cfg, duration)
    voc = next(iter(sorted((project / "05_stems").glob("*lead_vocals*.wav"))), None)
    if voc and kind == "本机转写":
        res["start_refined"] = refine_starts(rows, voc, cfg)
    bad = check_timing(rows, duration)
    if bad:
        raise DeliverError("歌词时间不合法：" + "；".join(bad[:5]))
    res.update(timed=len(rows), missing=missing, coverage=round(len(rows) / len(lines), 3), backdated=sum(1 for r in rows if r["backdated"]), first_line_s=round(rows[0]["start"], 2) if rows else None)
    if not rows:
        res["problems"].append("一行都没对上：转写和歌词可能不是同一首、同一种语言")
        return res
    if res["coverage"] < cfg["coverage_warn"]:
        res["problems"].append(f"{len(lines)} 行里有 {len(missing)} 行没有时间（见 missing），LRC、字幕里缺这几行")
    save(f"{stem}.lrc", to_lrc(rows, meta, duration))
    if any(r["words"] for r in rows):
        save(f"{stem}.words.lrc", to_lrc(rows, meta, duration, words=True))
    save(f"{stem}.srt", to_srt(rows))
    save(f"{stem}.vtt", to_vtt(rows))
    save(f"{stem}.ass", to_ass(rows, meta["title"]))
    return res


# ============================================================ 剪辑
def beat_grid(x: np.ndarray, sr: int, bpm: float, project: Path) -> dict:
    """拍点：有 chords.json 就用实测拍点和第一个强拍；没有就按声明的 BPM 拟合相位（哪一拍是小节第一拍不知道）。"""
    from cut_audio import find_chords_json

    hit = next((p for d in ("04_takes", "01_analysis", "05_stems", "06_mix") for p in sorted((project / d).glob("*chords*/chords.json"))), None) or find_chords_json(project / "04_takes" / "x.wav", None)
    if hit:
        cj = read_json(hit, {}) or {}
        beats = [float(b) for b in cj.get("beats") or []]
        if len(beats) >= 8 and cj.get("bpm"):
            return {"bpm": float(cj["bpm"]), "beats": beats, "bpb": int(cj.get("beats_per_bar") or 4), "downbeat": int(cj.get("first_downbeat_index") or 0), "how": f"{hit.parent.name}/{hit.name} 的实测拍点"}
    from form_audit import grid_fit
    from sac_compat import onset_envelope, resample

    y = resample(np.asarray(x, dtype=np.float64).mean(axis=1), sr, 22050)
    env = np.asarray(onset_envelope(y, 22050, n_fft=2048, hop=256), dtype=np.float64)
    fps = 22050 / 256
    b, phase, _ = grid_fit(env, fps, float(bpm))
    p = 60.0 / b
    return {"bpm": round(b, 3), "beats": [phase / fps + k * p for k in range(int((x.shape[0] / sr - phase / fps) / p) + 1)], "bpb": 4, "downbeat": None, "how": f"按 {bpm:g} BPM 拟合的拍点（没有 chords.json，哪一拍是小节第一拍不知道）"}


def plan_clip(sections: list[dict], duration: float, target_s: float, grid: dict, max_over_s: float) -> dict:
    """选一段：长度是整小节；起点从段落开头里挑，副歌盖得最多的那个，再退到它前面最近的一拍。"""
    from master import _section_kind

    bar = 60.0 * grid["bpb"] / grid["bpm"]
    n = max(1, int(target_s / bar + 0.5))
    while n > 1 and (n * bar > target_s + max_over_s or n * bar > duration):
        n -= 1
    L = n * bar
    beats = np.asarray(grid["beats"])
    b = 60.0 / grid["bpm"]
    if grid["downbeat"] is not None:
        beats = beats[grid["downbeat"] % grid["bpb"] :: grid["bpb"]]

    def snap(t: float) -> float:
        k = beats[beats <= t + 0.15 * b]
        return float(k[-1]) if k.size else 0.0

    cand = []
    for s in sections:
        a = snap(float(s["start_s"]))
        if a + L > duration + 0.01:
            continue
        cover = sum(max(0.0, min(a + L, float(q["end_s"])) - max(a, float(q["start_s"]))) for q in sections if _section_kind(q["name"]) == "chorus")
        end_gap = min((abs(a + L - float(q["start_s"])) for q in sections), default=9.0)
        starts_chorus = _section_kind(s["name"]) == "chorus"
        cand.append((round(cover, 2) + (1.0 if starts_chorus else 0.0) + (0.5 if end_gap < bar else 0.0), -a, a, s["name"]))
    if cand:
        best = max(cand)
        return {"start_s": best[2], "length_s": L, "bars": n, "from_section": best[3], "why": "副歌占得最多的起点"}
    return {"start_s": snap(max(0.0, (duration - L) / 2)), "length_s": L, "bars": n, "from_section": None, "why": "没有段落标记，取了中间一段" if not sections else "没有一个段落开头后面够长，取了中间一段"}


def make_clips(project: Path, main_wav: Path, out: Path, stem: str, lengths: list[float], sections: list[dict], bpm: float | None, spec: dict) -> tuple[list[dict], list[str]]:
    from cut_audio import apply_fades, snap_zero
    from fx_core import true_peak_db

    cfg, rows, probs = spec["clips"], [], []
    if not bpm:
        return [], ["没有 BPM（project.json 的 bpm），剪辑没法按小节取，没做"]
    x, sr = read_audio(main_wav)
    dur = x.shape[0] / sr
    grid = beat_grid(x, sr, float(bpm), project)
    out.mkdir(parents=True, exist_ok=True)
    for t in lengths:
        if dur < t + 1.0:
            probs.append(f"整曲只有 {dur:.0f} 秒，不出 {t:g} 秒剪辑")
            continue
        p = plan_clip(sections, dur, float(t), grid, float(cfg["max_over_s"]))
        a = snap_zero(x.mean(axis=1), int(round(p["start_s"] * sr)), int(0.002 * sr))
        n = int(round(p["length_s"] * sr))
        y = apply_fades(x[a : a + n], sr, float(cfg["fade_in_ms"]), float(cfg["fade_out_ms"]))
        f = out / f"{stem}_clip{t:g}s_24bit.wav"
        write_wav(f, np.clip(y, -1.0, 0.9999999), sr, "PCM_24")
        rows.append({"file": f, "id": f"clip{t:g}", **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in p.items()}, "start_s": round(a / sr, 3), "true_peak_dbtp": round(true_peak_db(y, sr), 2),
                     "grid": grid["how"], "from": main_wav, "note": "从母带直接切，没有单独归一响度"})
        ff = find_tool("ffmpeg")
        m = f.with_name(f.name.replace("_24bit.wav", "_320k.mp3"))
        if ff and run([ff, "-v", "error", "-y", "-i", f, "-c:a", "libmp3lame", "-b:a", "320k", m], check=False).returncode == 0:
            rows.append({"file": m, "id": f"clip{t:g}", "from": f, "note": "试听"})
    return rows, probs


# ============================================================ 版本
def make_tv(project: Path, out: Path, name: str, genre: dict) -> tuple[dict | None, str | None]:
    """TV 版（带和声、没有主唱的伴奏）：用和主版本同一套母带设置做到同一响度。"""
    src = project / "06_mix" / "instrumental_with_bgv.wav"
    if not src.is_file():
        return None, "没有 06_mix/instrumental_with_bgv.wav（要有和声分轨，由 sp.py finish 或 stems 生成），TV 版没做"
    import master

    rep = master.process(src, out, f"{name}_tv", genre)
    return {"file": Path(rep["outputs"]["master_24bit"]), "id": "tv", "from": src, "integrated_lufs": rep["after"]["integrated_lufs"], "true_peak_dbtp": rep["after"]["true_peak_dbtp"], "converged": rep["converged"], "notes": rep["notes"]}, None


def make_cd(main_wav: Path, out: Path, stem: str, spec: dict) -> dict:
    """16-bit/44.1 kHz：重采样 → 真峰值再限一次 → 加抖动。只在用户点名时做，并写明是重采样得到的。"""
    from fx_core import limit_true_peak, quantize_dither
    from sac_compat import resample

    c = spec["cd"]
    x, sr = read_audio(main_wav)
    y = np.asarray(x, dtype=np.float64)
    if sr != c["sample_rate"]:
        y = resample(y, sr, int(c["sample_rate"]))
    y, lim = limit_true_peak(y, int(c["sample_rate"]), 0.0, float(c["ceiling_dbtp"]))
    y, _ = quantize_dither(y, int(c["bits"]))
    f = out / f"{stem}_cd_16bit_44k1.wav"
    write_wav(f, y, int(c["sample_rate"]), "PCM_16")
    return {"file": f, "id": "cd", "from": main_wav, "resampled_from_hz": sr if sr != c["sample_rate"] else None, "max_gain_reduction_db": lim["max_gr_db"],
            "note": f"由 {sr} Hz 母带重采样到 44.1 kHz 得到" if sr != c["sample_rate"] else "源就是 44.1 kHz，只降了位深"}


def make_derived(kind: str, main_wav: Path, out: Path, stem: str, rate: float | None, genre_id: str | None) -> dict:
    """由主版本母带变速得到，速度和音高一起变；变完重新过响度和真峰值。文件名和说明里都写倍率。"""
    import versions as ver

    try:
        r = ver.make_version(kind, main_wav, out, stem, rate, genre_id)
    except ver.VersionError as e:
        raise DeliverError(str(e)) from e
    q = r["loudness"]
    return {"file": Path(r["file"]), "id": kind, "from": main_wav, "note": r["note"], "problems": [f"{ver.LABEL[kind]}：{p}" for p in r["problems"]],
            "info": {"id": kind, "file": Path(r["file"]).name, "rate": r["rate"], "semitones": r["semitones"], "duration_s": r["duration_s"], "integrated_lufs": q["integrated_lufs"], "true_peak_dbtp": q["true_peak_dbtp"], "note": r["note"]}}


# ============================================================ 清单
def _audio_row(f: Path, cache: dict, sha: str) -> dict:
    from analyze_audio import ebur128
    from ingest_audio import probe

    if sha in cache:
        return cache[sha]
    p = probe(f)
    bits = p.get("bits_per_raw_sample") or p.get("bits_per_sample")
    lossless = is_lossless_codec(p.get("codec"))
    row = {"codec": p.get("codec"), "sample_rate": p.get("sample_rate"), "bit_depth": bits if lossless else None, "channels": p.get("channels"), "duration_s": round(p["duration_s"], 3) if p.get("duration_s") else None}
    e = ebur128(f) or {}
    i = e.get("integrated_lufs")
    row["lufs_i"] = i if i is not None and i > -69.9 else None
    tp = e.get("true_peak_dbtp")
    row["true_peak_dbtp"] = tp if tp is not None and np.isfinite(tp) else None
    if row["lufs_i"] is None:
        row["level_note"] = "静音或低于可测下限"
    cache[sha] = row
    return row


def originals(project: Path) -> list[dict]:
    """原始 Suno 下载件：inbox、04_takes、05_stems。只读，列 sha256、容器里的说明和 C2PA 块。"""
    rows, seen = [], {}
    for d in ("inbox", "04_takes", "05_stems"):
        for f in sorted((project / d).rglob("*")) if (project / d).is_dir() else []:
            if not f.is_file() or f.suffix.lower() not in AUDIO_EXTS:
                continue
            sha = sha256_file(f)
            row = {"file": f.relative_to(project).as_posix(), "sha256": sha, "bytes": f.stat().st_size}
            if sha in seen:
                row["same_as"] = seen[sha]
            else:
                seen[sha] = row["file"]
                if f.suffix.lower() == ".wav":
                    try:
                        t = read_wav_tags(f)
                        row.update(chunks=[c["id"] for c in t["chunks"]], c2pa=t["c2pa"], comment=t["info"].get("ICMT"))
                    except DeliverError as e:
                        row["container_note"] = str(e)
            rows.append(row)
    return rows


def _source_map(project: Path, D: Path) -> dict[str, str]:
    """现有交付包里每类文件是从哪来的（按 finish.py 的做法）。"""
    m = {}
    for sub, d in (("main", "01_final_music"), ("instrumental", "02_instrumental")):
        for f in (D / d).glob("*") if (D / d).is_dir() else []:
            rep = next(iter((project / "07_master" / sub).glob("*_master-report.json")), None)
            src = str((read_json(rep, {}) or {}).get("input") or "") if rep else ""
            name = src.replace("\\", "/").rsplit("/", 1)[-1]
            m[f.relative_to(D).as_posix()] = f"07_master/{sub}/{f.name}（母带前：{name or '不知道'}）"
    if (D / "03_vocals" / "acapella_sum_24bit.wav").is_file():
        m["03_vocals/acapella_sum_24bit.wav"] = "06_mix/acapella.wav（峰值降到 -1 dBFS 以内，没有做响度母带）"
    for f in (D / "04_stems" / "buses").glob("*_24bit.wav") if (D / "04_stems" / "buses").is_dir() else []:
        m[f.relative_to(D).as_posix()] = f"06_mix/{f.name.replace('_24bit.wav', '.wav')}"
    return m


def build_manifest(project: Path, D: Path, release: Path, made: list[dict], origs: list[dict]) -> list[dict]:
    """交付包和这次新写的每个文件一行。"""
    src = _source_map(project, D)
    mine = {Path(r["file"]).resolve(): r for r in made}
    by_sha = {}
    for r in origs:
        by_sha.setdefault(r["sha256"], r["file"])
    files = [f for f in sorted(D.rglob("*")) if f.is_file()] if D.is_dir() else []
    if D.resolve() not in release.resolve().parents:
        files += [f for f in sorted(release.rglob("*")) if f.is_file()]
    top = re.compile(re.escape(load_spec()["folder"]) + r"(_\d+)?$")  # 以前跑 deliver 留下的目录有自己的清单，不再列一遍
    files = [f for f in files if release.resolve() in f.resolve().parents or not top.match(f.relative_to(D).parts[0])]
    files = [f for f in files if not f.name.startswith("delivery-manifest.")]
    cache: dict = {}

    def one(f: Path) -> dict:
        rel = f.relative_to(D).as_posix() if D.resolve() in f.resolve().parents else f"{release.name}/{f.relative_to(release).as_posix()}"
        sha = sha256_file(f)
        row = {"file": rel, "sha256": sha, "bytes": f.stat().st_size}
        if f.suffix.lower() in AUDIO_EXTS:
            row.update(_audio_row(f, cache, sha))
        me = mine.get(f.resolve())
        if me:
            row["source"] = _rel(me.get("from"), project)
            if me.get("note"):
                row["note"] = me["note"]
        elif sha in by_sha:
            row["source"] = f"{by_sha[sha]}（逐字节相同）"
        else:
            row["source"] = src.get(rel, "由 sp.py finish 生成" if f.suffix.lower() in AUDIO_EXTS else None)
        return row

    with ThreadPoolExecutor(max_workers=6) as ex:
        return list(ex.map(one, files))


def _rel(p, project: Path) -> str | None:
    if p is None:
        return None
    p = Path(p)
    try:
        return p.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        return p.name


def render_md(rep: dict) -> str:
    def c(v, n=1):
        return "" if v is None else f"{v:.{n}f}" if isinstance(v, float) else str(v)

    L = [f"# 交付清单：{rep['title']}", "", f"- 生成：{rep['created']}", "- 成品（母带、伴奏、剪辑、带标签的文件）都在本机处理过；原始 Suno 下载件逐字节保留在 inbox、04_takes、05_stems，下面第二张表是它们的 sha256。",
         "- 响度和真峰值用 ffmpeg ebur128 量，和 QC 闸门同一把尺。", ""]
    if rep["to_fill"]:
        L += ["## 要你填的", "", *[f"- {k}" for k in rep["to_fill"]], "", "写成 YAML 用 --meta 传进来再跑一次。ISRC 向发行商拿，这里不编造。", ""]
    if rep["problems"]:
        L += ["## 没做成或要留意的", "", *[f"- {p}" for p in rep["problems"]], ""]
    L += ["## 文件", "", "| 文件 | 规格 | 时长 s | LUFS-I | 真峰值 dBTP | 来自 | sha256 |", "|---|---|---|---|---|---|---|"]
    for r in rep["files"]:
        fmt = f"{r['codec']} {r['sample_rate']} Hz{' ' + str(r['bit_depth']) + '-bit' if r.get('bit_depth') else ''} {r['channels']} 声道" if r.get("codec") else ""
        L.append(f"| {r['file']} | {fmt} | {c(r.get('duration_s'), 2)} | {c(r.get('lufs_i'))} | {c(r.get('true_peak_dbtp'))} | {r.get('source') or ''}{'；' + r['note'] if r.get('note') else ''} | {r['sha256']} |")
    L += ["", "## 原始下载件（没有改动）", "", "| 文件 | 字节 | 容器里的说明 | C2PA 块 | sha256 |", "|---|---|---|---|---|"]
    for r in rep["originals"]:
        L.append(f"| {r['file']}{'（和 ' + r['same_as'] + ' 相同）' if r.get('same_as') else ''} | {r['bytes']} | {(r.get('comment') or '').replace('|', '/')} | {'有' if r.get('c2pa') else ''} | {r['sha256']} |")
    L += ["", "## 各版本的 ISRC", "", "| 版本 | 要不要 | 编码 |", "|---|---|---|"] + [f"| {v['id']} | {v['isrc_needed']} | {v['isrc'] or '（空）'} |" for v in rep["versions"]]
    L += ["", "没做：DDP、Dolby Atmos、C2PA 签名、自动上传。", ""]
    return "\n".join(L)


# ============================================================ 主流程
def release_dir(D: Path, base: str) -> Path:
    """新建一个没有用过的目录：07_release、07_release_2……已有的不碰。"""
    n = 1
    while True:
        p = D / (base if n == 1 else f"{base}_{n}")
        if not p.exists():
            return p
        n += 1


def _find_cover(project: Path) -> Path | None:
    for d in (project, project / "00_input", project / "09_cover"):
        for n in ("cover", "封面"):
            for e in (".jpg", ".jpeg", ".png"):
                if (d / (n + e)).is_file():
                    return d / (n + e)
    return None


def deliver(project: Path, *, out: Path | None = None, groups=GROUPS, meta_given: dict | None = None, cover: Path | None = None, align: Path | None = None,
            clip_lengths: list[float] | None = None, cd: bool = False, derived: dict | None = None, log=print) -> dict:  # derived：{"sped-up": 倍率或 None, "slowed": …}
    """做交付物，返回清单报告（也写成 delivery-manifest.json / .md）。"""
    import tempfile

    from form_audit import declared_info, load_sections
    from post_gates import project_targets

    spec = load_spec()
    main_wav, inst_wav = project_targets(project)
    D = project / "08_delivery"
    pj = read_json(project / "project.json", {}) or {}
    take = pj.get("last_take") or pj.get("selected_take")
    name = main_wav.name.replace("_master_24bit.wav", "")
    import soundfile as sf

    dur = sf.info(str(main_wav)).duration
    lines, card = project_lyrics(project)
    meta = collect_meta(project, meta_given or {}, lines, spec)
    cover = cover or _find_cover(project)
    rel = Path(out) if out else release_dir(D, spec["folder"])
    if out and rel.exists() and any(rel.iterdir()):
        raise DeliverError(f"输出目录不是空的，不覆盖: {rel}")
    rel.mkdir(parents=True, exist_ok=True)
    made: list[dict] = []
    problems: list[str] = []
    failed: list[str] = []
    checks: list[dict] = []
    versions = {"main": main_wav, **({"instrumental": inst_wav} if inst_wav else {})}
    lyr: dict = {}

    def step(label, fn):
        try:
            return fn()
        except (DeliverError, OSError, RuntimeError, SystemExit) as e:
            failed.append(f"{label}没做成：{e}")
            log(f"⛔ {failed[-1]}")
            return None

    with tempfile.TemporaryDirectory(prefix="deliver-") as td:
        tmp = Path(td)
        if "lyrics" in groups:
            log("歌词 …")
            lyr = step("歌词", lambda: make_lyrics(project, rel / "lyrics", name, meta, lines, card, dur, align, take, spec)) or {}
            made += [{"file": f, "from": align or card or project / "01_analysis" / "transcript.json", "note": f"时间来自{lyr['timing_source']}" if lyr.get("timing_source") and f.suffix != ".txt" else None} for f in lyr.get("files", [])]
            problems += lyr.get("problems", [])
        if "versions" in groups:
            log("TV 版 …")
            got = step("TV 版", lambda: make_tv(project, rel / "versions" / "tv", name, load_genre(pj.get("genre_template"))))
            if got:
                tv, why = got
                if tv:
                    versions["tv"] = tv["file"]
                    for f in tv["file"].parent.glob("*"):
                        if f.suffix != ".json":
                            made.append({"file": f, "from": tv["from"], "note": "TV 版：没有主唱、带和声，母带设置同主版本"})
                    if not tv["converged"]:
                        problems.append("TV 版母带没有收敛：" + "；".join(tv["notes"]))
                else:
                    problems.append(why)
            if cd:
                r = step("CD 规格", lambda: make_cd(main_wav, rel / "versions", name, spec))
                if r:
                    made.append(r)
                    versions["cd"] = r["file"]
            for kind, rate in (derived or {}).items():
                from versions import LABEL

                log(f"{LABEL[kind]} …")
                r = step(LABEL[kind], lambda k=kind, v=rate: make_derived(k, main_wav, rel / "versions", name, v, pj.get("genre_template")))
                if r:
                    made.append(r)
                    versions[kind] = r["file"]
                    failed += r["problems"]
            if (project / "06_mix" / "acapella.wav").is_file():
                versions["acapella"] = project / "06_mix" / "acapella.wav"
        if "clips" in groups:
            log("剪辑 …")
            secs = load_sections(project, None, dur)[0]
            got = step("剪辑", lambda: make_clips(project, main_wav, rel / "clips", name, clip_lengths or spec["clips"]["lengths_s"], secs, declared_info(project)["bpm"], spec))
            if got:
                made += got[0]
                problems += got[1]
                versions.update({r["id"]: r["file"] for r in got[0] if str(r["file"]).endswith(".wav")})
        if "tags" in groups:
            log("带标签的文件 …")
            suffix = {"main": "", "instrumental": " (Instrumental)", "tv": " (TV Track)"}
            for vid in ("main", "instrumental", "tv"):
                if vid in versions:
                    text = lyr.get("plain") or ("\n".join(q["text"] for q in lines) or None)
                    rows = step(f"{vid} 的标签", lambda v=vid, t=text: write_tagged(versions[v], rel / "tagged", f"{name}{'' if v == 'main' else '_' + v}", spec["tags"]["formats"][v], meta, suffix[v], t if v == "main" else None, cover, spec, tmp))
                    for r in rows or []:
                        checks.append({"file": r["file"].name, "tags": r["tags"], "ok": r["readback_ok"], "missing": r["readback_missing"], "note": r["note"]})
                        made.append({"file": r["file"], "from": r["from"], "note": r["note"]})
                        if not r["readback_ok"]:
                            failed.append(f"{r['file'].name} 写完读回对不上：{r['readback_missing'] or r['note']}")
            if not cover:
                problems.append("没有封面图：用 --cover 给，或放成项目里的 cover.jpg")
    (rel / "metadata.json").write_text(json.dumps({
        "说明": "给发行商表单抄的。空着的要你填；ISRC、UPC、词曲作者、版权行都不编造", "title": meta["title"], **{k: meta["values"][k] for k in META_KEYS if k != "title"}, "language_639_2": meta["lang3"],
        "duration_s": round(dur, 3), "upc": None, "p_line": None, "c_line": None, "explicit": None, "ai_disclosure": meta["made"], "sources": meta["sources"], "to_fill": meta["to_fill"],
        "versions": [{"id": k, "isrc": meta["values"]["isrc"] if k in ("main", "cd") else None, "isrc_needed": spec["isrc"].get("clip" if k.startswith("clip") else k)} for k in versions]}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    log("清单（逐个文件算 sha256、量响度）…")
    origs = originals(project)
    from stem_origin import delivery_check

    stems, note = delivery_check(project, origs)
    problems += [note] if note else []
    files = build_manifest(project, D, rel, made, origs)
    rep = {"tool": "deliver", "created": now_iso(), "project": project.name, "title": meta["title"], "release_dir": _rel(rel, project), "groups": list(groups), "to_fill": meta["to_fill"], "problems": problems + failed, "failed": failed,
           "lyrics": {k: v for k, v in lyr.items() if k not in ("files", "plain")}, "tag_checks": checks, "statement": "成品经过本机处理；原始 Suno 下载件逐字节保留，没有改动",
           "versions": [{"id": k, "file": _rel(v, project), "isrc": meta["values"]["isrc"] if k in ("main", "cd") else None, "isrc_needed": spec["isrc"].get("clip" if k.startswith("clip") else k)} for k, v in versions.items()],
           "clips": [{k: v for k, v in r.items() if k not in ("file", "from")} | {"file": Path(r["file"]).name} for r in made if str(r.get("id", "")).startswith("clip") and "start_s" in r],
           "files": files, "originals": origs, "stem_origin": stems}
    if any("info" in r for r in made):  # 有派生版本才多这一项
        rep["derived"] = [r["info"] for r in made if "info" in r]
    write_json(rel / "delivery-manifest.json", rep)
    (rel / "delivery-manifest.md").write_text(render_md(rep), encoding="utf-8", newline="\n")
    return rep


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py deliver", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", help="项目目录或项目名（要先跑过 sp.py finish 或 master）")
    ap.add_argument("--out", help="输出目录（要是空的或不存在；默认 08_delivery/07_release）")
    ap.add_argument("--only", default=",".join(GROUPS), help=f"只做这几组，逗号分隔：{' '.join(GROUPS)}")
    ap.add_argument("--meta", help="发行信息 YAML")
    ap.add_argument("--cover", help="封面图（jpg / png）")
    ap.add_argument("--align", help="歌词时间来源：Suno 的逐词对齐 JSON，或别处的 transcript.json")
    ap.add_argument("--clips", help="剪辑长度（秒），逗号分隔，默认 30,60")
    ap.add_argument("--cd", action="store_true", help="另出 16-bit/44.1 kHz（重采样得到；只在你点名要 CD 规格时用）")
    import versions as ver

    for k in ver.RATE:
        ap.add_argument(f"--{k}", nargs="?", type=float, const=ver.RATE[k][0], metavar="倍率", help=f"另出{ver.LABEL[k]}，默认 {ver.RATE[k][0]:g} 倍：速度和音高一起变，是派生版本，只在你点名要时用")
    ap.add_argument("--json", action="store_true", help="把清单打印成 JSON")
    a = ap.parse_args(argv)
    try:
        project = resolve_project(a.project)
        groups = [g.strip() for g in a.only.split(",") if g.strip()]
        bad = [g for g in groups if g not in GROUPS]
        if bad or not groups:
            raise DeliverError(f"--only 只能是 {'、'.join(GROUPS)}: {a.only}")
        for p in (a.meta, a.cover, a.align):
            if p and not Path(p).is_file():
                raise DeliverError(f"找不到文件: {p}")
        given = {}
        if a.meta:
            import yaml

            given = yaml.safe_load(Path(a.meta).read_text(encoding="utf-8-sig")) or {}
            extra = sorted(set(given) - set(META_KEYS)) if isinstance(given, dict) else ["不是映射"]
            if extra:
                raise DeliverError(f"--meta 里有不认识的键: {', '.join(map(str, extra))}（能写: {' '.join(META_KEYS)}）")
        lengths = [float(v) for v in a.clips.split(",")] if a.clips else None
        if lengths and not all(5 <= v <= 180 for v in lengths):
            raise DeliverError("--clips 要在 5 到 180 秒之间")
        if a.cd and "versions" not in groups:
            raise DeliverError("--cd 属于 versions 这一组，--only 里要有 versions")
        derived = {k: ver.check_rate(k, v) for k in ver.RATE if (v := getattr(a, k.replace("-", "_"))) is not None}
        if derived and "versions" not in groups:
            raise DeliverError(f"--{next(iter(derived))} 属于 versions 这一组，--only 里要有 versions")
        if not (find_tool("ffmpeg") and find_tool("ffprobe")):
            print("⛔ 要 ffmpeg 和 ffprobe（编码、写标签、量响度都靠它）：先装 ffmpeg")
            return 3
        rep = deliver(project, out=Path(a.out) if a.out else None, groups=groups, meta_given=given, cover=Path(a.cover) if a.cover else None, align=Path(a.align) if a.align else None,
                      clip_lengths=lengths, cd=a.cd, derived=derived, log=(lambda *_: None) if a.json else print)
    except SystemExit as e:
        print(f"⛔ {e}")
        return 2
    except ValueError as e:
        print(f"⛔ {e}")
        return 2
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
        return 1 if rep["failed"] else 0
    n_new = sum(1 for r in rep["files"] if r["file"].startswith(Path(rep["release_dir"]).name + "/"))
    print(f"新写了 {n_new} 个文件 → {rep['release_dir']}；清单共 {len(rep['files'])} 个文件，原始下载件 {len(rep['originals'])} 个")
    if rep["lyrics"]:
        y = rep["lyrics"]
        print(f"  歌词：{y.get('lines', 0)} 行，{y.get('timed', 0)} 行有时间（{y.get('timing_source') or '没有时间来源'}）")
    for c in rep["clips"]:
        print(f"  剪辑：{c['file']}，从 {c['start_s']:g} 秒（{c['from_section'] or '无段落'}）取 {c['bars']} 小节 {c['length_s']:g} 秒，真峰值 {c['true_peak_dbtp']:g} dBTP")
    for d in rep.get("derived", []):
        print(f"  派生版本：{d['file']}，{d['rate']:g} 倍，音高 {d['semitones']:+.2f} 个半音，{d['duration_s']:g} 秒，{d['integrated_lufs']} LUFS，真峰值 {d['true_peak_dbtp']} dBTP")
    for p in rep["problems"]:
        print(f"  ⚠ {p}")
    if rep["to_fill"]:
        print(f"  要你填：{'、'.join(rep['to_fill'])}（写成 YAML 用 --meta 传）")
    return 1 if rep["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
