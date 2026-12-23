"""人声转写 + 歌词对齐：找出每段（主歌、副歌、桥段……）从第几秒开唱，可写回 project.json 的 sections（升级设计稿 F10、D6）。

用法:
  sp.py transcribe <take.wav> [--project 项目目录] [--model 模型目录或名字] [--language zh] [--write-sections]
  sp.py transcribe --self-check          不需要模型：用假转写数据测试对齐逻辑

- 转写用 faster-whisper，只在本机运行，不上传音频。它在函数里惰性导入：没装、被 Windows 智能应用控制拦截、
  没有模型时，打印原因并以返回码 2 退出，不影响其他命令。本脚本从不下载模型或包（模型由用户同意后另行下载，见 D6）。
- 模型默认在 <SUNO_ROOT>\\tools\\whisper-models\\ 下（一个子目录一个 CTranslate2 模型，含 model.bin 与 config.json）。
- 有人声分轨（项目 05_stems\\lead_vocals.wav）时优先转写分轨，伴奏干扰小得多。
- 对齐：歌词取项目 03_suno_inputs\\suno-input.md 的 Lyrics 小节，按段落标签分段；歌词与转写都切成记号（汉字、假名、
  谚文一个字一个记号，拉丁文一个词一个记号），用标准库 difflib 做最长匹配。每段的起点 = 该段第一处连续命中
  （≥ ANCHOR_MIN_RUN 个记号）的转写时间；那一处不是该段第一个字时，按平均每字时长往前推。
  所以 start_s 是“这一段开唱的时间”，不是乐器进入的时间；纯器乐段按上一段最后一个命中字的时间估计。
- 转写和歌词对不上的行（命中率 < LINE_MATCH_MIN）列为“咬字问题候选”，要你听一下，不自动判错。
- 写回的 sections 格式与 pack_project / form_audit 一致：[{"name": "Verse 1", "start_s": 12.5}, ...]。
"""
from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
import unicodedata
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import SUNO_ROOT, now_iso, read_json, resolve_project, write_json  # noqa: E402

# ---- 阈值（全部是待确认假设，攒到真实歌曲的证据后再调） ----
ANCHOR_MIN_RUN = 2       # 段起点要求至少连续命中几个记号（单字命中太容易撞上“的”“我”这类常用字）
LINE_MATCH_MIN = 0.6     # 一行歌词的记号命中率低于它，就列为咬字问题候选
MIN_LINE_TOKENS = 2      # 少于这么多记号的行不判咬字（太短，命中率没意义）
DEFAULT_TOKEN_S = 0.35   # 转写里拿不到时长时，每个记号的假定时长（秒）
MODEL_PREFERENCE = ("large-v3", "large-v3-turbo", "turbo", "large-v2", "medium", "small", "base", "tiny")
MODELS_DIR = SUNO_ROOT / "tools" / "whisper-models"

TAG_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
NON_SECTION_TAGS = {"end", "fade out", "fade-out", "the end"}
# instrument-only tags: they mark a stretch with no words, so they cannot be anchored by the transcript (2026-11-17 review)
NO_VOCAL_TAGS = {"drop", "build", "build-up", "riser", "instrumental", "instrumental break", "solo", "guitar solo", "beat switch"}
CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")
WORD_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]|[a-z0-9À-ɏ\u1ea0-\u1ef9']+")   # Ạ-ỹ = Vietnamese letters with stacked marks


# ------------------------------------------------------------------ 歌词
def split_tag(inner: str) -> tuple[str, list[str]]:
    """'Verse 1 - quiet, close' -> ('Verse 1', ['quiet', 'close'])；'Pre-Chorus - rising' 里名字自带的连字符保留。"""
    parts = re.split(r"\s+[-–—]\s+|\s*[:：]\s*", inner.strip(), maxsplit=1)
    name = parts[0].strip()
    hints = [h.strip() for h in re.split(r"[,，、]", parts[1])] if len(parts) > 1 else []
    return name, [h for h in hints if h]


def section_key(name: str) -> str:
    """段名比对用的规范形式：小写、去多余空格。"""
    return re.sub(r"\s+", " ", str(name).strip().lower())


def parse_lyrics(text: str) -> list[dict]:
    """把歌词按段落标签切开：[{name, hints, tag, lines}]。[End] 不算段；标签前没有标签的歌词归入 '(untagged)'。"""
    sections: list[dict] = []
    cur = None
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = TAG_RE.match(line)
        if m:
            name, hints = split_tag(m.group(1))
            if section_key(name) in NON_SECTION_TAGS:
                cur = None
                continue
            cur = {"name": name, "hints": hints, "tag": m.group(1).strip(), "lines": []}
            sections.append(cur)
            continue
        if cur is None:
            cur = {"name": "(untagged)", "hints": [], "tag": "", "lines": []}
            sections.append(cur)
        cur["lines"].append(line)
    return sections


def read_project_lyrics(project: Path) -> tuple[list[dict], Path | None]:
    """项目 03_suno_inputs/suno-input.md 的 Lyrics 小节，按段切好。读不到给 ([], None)。"""
    card = Path(project) / "03_suno_inputs" / "suno-input.md"
    if not card.is_file():
        return [], None
    from char_budget import parse_sections  # noqa: PLC0415  (只用标准库)

    body = parse_sections(card.read_text(encoding="utf-8-sig")).get("lyrics", "")
    return parse_lyrics(body), card


def tokenize(text: str) -> list[str]:
    """汉字 / 假名 / 谚文一个字一个记号，拉丁文与数字一个词一个记号；去标点、括号，NFKC 归一并小写。"""
    s = unicodedata.normalize("NFKC", text or "").lower()
    s = re.sub(r"[()（）\[\]【】]", " ", s)
    return WORD_RE.findall(s)


# ------------------------------------------------------------------ 对齐
def _transcript_tokens(segments) -> list[tuple[str, float, float]]:
    """转写片段 -> [(记号, 起, 止)]。有逐词时间就用逐词时间，否则把片段时长平均分给记号。"""
    out = []
    for seg in segments or []:
        words = seg.get("words") or []
        if words:
            for w in words:
                toks = tokenize(w.get("word", ""))
                if not toks:
                    continue
                a, b = float(w["start"]), float(w["end"])
                step = (b - a) / len(toks)
                out += [(t, a + i * step, a + (i + 1) * step) for i, t in enumerate(toks)]
        else:
            toks = tokenize(seg.get("text", ""))
            if not toks:
                continue
            a, b = float(seg["start"]), float(seg["end"])
            step = (b - a) / len(toks)
            out += [(t, a + i * step, a + (i + 1) * step) for i, t in enumerate(toks)]
    return out


def _joined(tokens: list[str]) -> str:
    s = ""
    for t in tokens:
        if s and not (CJK_RE.match(t) and CJK_RE.match(s[-1])):
            s += " "
        s += t
    return s


def align(segments, sections: list[dict]) -> dict:
    """歌词各段 vs 转写。返回 {sections: [{name, start_s, method}], mismatches: [...], coverage, ...}。

    method: anchor = 本段有连续命中；anchor_backdated = 命中处不是段首，按每字时长往前推；
    after_previous = 本段没有命中（或纯器乐），用上一段最后一个命中字的结束时间；first = 第一段且无唱词，记 0 秒。
    """
    lyr: list[tuple[str, int, int]] = []
    for si, sec in enumerate(sections):
        for li, line in enumerate(sec["lines"]):
            lyr += [(t, si, li) for t in tokenize(line)]
    tr = _transcript_tokens(segments)
    sm = difflib.SequenceMatcher(None, [a[0] for a in lyr], [b[0] for b in tr], autojunk=False)
    match_of: dict[int, int] = {}
    anchored: set[int] = set()
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            match_of[blk.a + k] = blk.b + k
            if blk.size >= ANCHOR_MIN_RUN:
                anchored.add(blk.a + k)
    durs = sorted(e - s for _, s, e in tr if e > s)
    tok_s = durs[len(durs) // 2] if durs else DEFAULT_TOKEN_S

    out_secs: list[dict] = []
    last_end = None  # 上一段最后一个命中记号的结束时间
    prev_start = -1.0
    for si, sec in enumerate(sections):
        idx = [i for i, a in enumerate(lyr) if a[1] == si]
        first_anchor = next((i for i in idx if i in anchored), None)
        start, method = None, None
        if first_anchor is not None:
            t0 = tr[match_of[first_anchor]][1]
            offset = first_anchor - idx[0]
            start = t0 - offset * tok_s if offset else t0
            if last_end is not None:
                start = max(start, last_end)
            method = "anchor_backdated" if offset else "anchor"
        elif si == 0 and not idx:
            start, method = 0.0, "first"
        elif last_end is not None:
            start, method = last_end, "after_previous"
        hit = [i for i in idx if i in match_of]
        if hit:
            last_end = max(last_end or 0.0, tr[match_of[hit[-1]]][2])
        if start is not None and start + 1e-6 >= prev_start:
            out_secs.append({"name": sec["name"], "start_s": round(float(start), 2), "method": method, "lyric_tokens": len(idx), "matched_tokens": len(hit)})
            prev_start = start
        else:
            out_secs.append({"name": sec["name"], "start_s": None, "method": "unplaced", "lyric_tokens": len(idx), "matched_tokens": len(hit)})

    mismatches = []
    for si, sec in enumerate(sections):
        for li, line in enumerate(sec["lines"]):
            idx = [i for i, a in enumerate(lyr) if a[1] == si and a[2] == li]
            if len(idx) < MIN_LINE_TOKENS:
                continue
            m = sum(1 for i in idx if i in match_of)
            ratio = m / len(idx)
            if ratio >= LINE_MATCH_MIN:
                continue
            before = [match_of[i] for i in range(idx[0] - 1, -1, -1) if i in match_of][:1]
            after = [match_of[i] for i in range(idx[-1] + 1, len(lyr)) if i in match_of][:1]
            lo = before[0] + 1 if before else 0
            hi = after[0] if after else len(tr)
            heard = [t for t, _, _ in tr[lo:hi]] if hi - lo <= 4 * len(idx) else []
            t_at = tr[lo][1] if lo < len(tr) else None
            mismatches.append({"section": sec["name"], "line_no": li + 1, "expected": line, "heard": _joined(heard),
                               "match_ratio": round(ratio, 2), "approx_time_s": round(t_at, 2) if t_at is not None else None})
    n_l = len(lyr)
    return {
        "sections": out_secs,
        "mismatches": mismatches,
        "lyric_tokens": n_l,
        "transcript_tokens": len(tr),
        "coverage": round(len(match_of) / n_l, 3) if n_l else None,
        "token_s": round(tok_s, 3),
    }


# ------------------------------------------------------------------ whisper
def find_model(arg: str | None, models_dir: Path = MODELS_DIR) -> Path | None:
    """--model 可以是目录路径，或 models_dir 下的子目录名；不给就按 MODEL_PREFERENCE 选一个已下载的。"""
    def ok(p: Path) -> bool:
        return p.is_dir() and (p / "model.bin").is_file()

    if arg:
        p = Path(arg)
        if ok(p):
            return p
        for cand in (models_dir / arg, models_dir / f"faster-whisper-{arg}"):
            if ok(cand):
                return cand
        return None
    if not models_dir.is_dir():
        return None
    found = sorted(p for p in models_dir.iterdir() if ok(p))
    for pref in MODEL_PREFERENCE:
        for p in found:
            if p.name.lower().endswith(pref):
                return p
    return found[0] if found else None


def load_whisper():
    """惰性导入 faster_whisper。失败时返回 (None, 原因)。"""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # 绝不联网下载
    try:
        from faster_whisper import WhisperModel  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001  (ImportError、DLL 被拦截的 OSError 等)
        from sac_compat import is_blocked_message

        msg = f"{type(e).__name__}: {e}"
        if is_blocked_message(msg):
            return None, f"faster-whisper 被 Windows 智能应用控制拦截（{msg[:200]}）。降级：在 project.json 的 sections 里手填段落时间。不要关掉智能应用控制。"
        return None, f"faster-whisper 无法导入（{msg[:200]}）。降级：在 project.json 的 sections 里手填段落时间。"
    return WhisperModel, None


def run_whisper(WhisperModel, audio: Path, model_dir: Path, language: str | None = None) -> list[dict]:
    model = WhisperModel(str(model_dir), device="cpu", compute_type="int8", local_files_only=True)
    # Decode ourselves (soundfile + sac_compat resample to 16 kHz mono float32) instead of letting faster-whisper call
    # PyAV: newer PyAV releases dropped av.open(metadata_errors=...), which faster-whisper 1.2.1 still passes (2026-11-17).
    import numpy as np  # noqa: PLC0415

    from common import read_audio  # noqa: PLC0415
    from sac_compat import resample  # noqa: PLC0415

    x, sr = read_audio(audio)
    mono = np.asarray(x, dtype=np.float32)
    if mono.ndim > 1:
        mono = mono.mean(axis=1)
    if sr != 16000:
        mono = np.asarray(resample(mono, sr, 16000), dtype=np.float32)
    segs, _info = model.transcribe(mono, language=language, word_timestamps=True, vad_filter=False,
                                   condition_on_previous_text=False, beam_size=5)
    out = []
    for s in segs:
        words = [{"word": w.word, "start": float(w.start), "end": float(w.end)} for w in (s.words or [])]
        out.append({"start": float(s.start), "end": float(s.end), "text": s.text, "words": words})
    return out


def find_project(p: Path) -> Path | None:
    for d in [p] + list(p.parents):
        if (d / "project.json").is_file():
            return d
    return None


def write_sections(project: Path, placed: list[dict]) -> list[dict]:
    # instrument-only sections that the transcript could not anchor are guesses: leave them out rather than write a wrong time
    secs = [{"name": s["name"], "start_s": s["start_s"]} for s in placed if s.get("start_s") is not None
            and not (section_key(s["name"]) in NO_VOCAL_TAGS and not str(s.get("method", "")).startswith("anchor"))]
    pj = read_json(project / "project.json", {}) or {}
    pj["sections"] = secs
    pj["sections_source"] = f"transcribe {now_iso()}"
    write_json(project / "project.json", pj)
    return secs


# ------------------------------------------------------------------ 自检（不需要模型）
def self_check() -> list[tuple[str, bool, str]]:
    res: list[tuple[str, bool, str]] = []

    def ok(name, cond, detail=""):
        res.append((name, bool(cond), str(detail)))

    lyr_text = ("[Intro]\n[Verse 1 - quiet, close]\n风吹过空空的站台\n我数着末班车的灯\n[Pre-Chorus - rising]\n"
                "再等一分钟\n[Chorus - open]\n把名字写在雨里\n让夜晚替我记住你\n[Guitar Solo]\n[Verse 2]\n"
                "旧外套还挂在门后\n钥匙在口袋里发烫\n[Chorus - open]\n把名字写在雨里\n让夜晚替我记住你\n[Outro - fade]\nhold on to the light\n[End]")
    secs = parse_lyrics(lyr_text)
    ok("歌词切段: 段数 8（[End] 不算段）", len(secs) == 8, [s["name"] for s in secs])
    ok("歌词切段: 'Pre-Chorus - rising' 名字保留连字符", secs[2]["name"] == "Pre-Chorus" and secs[2]["hints"] == ["rising"], secs[2])
    ok("歌词切段: 器乐段 [Guitar Solo] 没有歌词行", secs[4]["name"] == "Guitar Solo" and not secs[4]["lines"], secs[4])
    ok("记号: 中英混排切分", tokenize("Hold on 到天亮!") == ["hold", "on", "到", "天", "亮"], tokenize("Hold on 到天亮!"))

    def fake(lines_times, wobble=None):
        segs = []
        for text, a in lines_times:
            toks = tokenize(text)
            if wobble and text in wobble:
                toks = tokenize(wobble[text])
            step = 0.3
            words = [{"word": t, "start": a + i * step, "end": a + (i + 1) * step} for i, t in enumerate(toks)]
            segs.append({"start": a, "end": a + len(toks) * step, "text": "".join(toks), "words": words})
        return segs

    timeline = [("风吹过空空的站台", 12.0), ("我数着末班车的灯", 16.0), ("再等一分钟", 21.0), ("把名字写在雨里", 25.0),
                ("让夜晚替我记住你", 29.0), ("旧外套还挂在门后", 50.0), ("钥匙在口袋里发烫", 54.0), ("把名字写在雨里", 59.0),
                ("让夜晚替我记住你", 63.0), ("hold on to the light", 70.0)]
    r = align(fake(timeline), secs)
    starts = {(s["name"], i): s["start_s"] for i, s in enumerate(r["sections"])}
    ok("对齐: 完整转写时各段起点准确（主歌 12 s、预副歌 21 s、副歌 25 s、主歌二 50 s、副歌二 59 s、尾声 70 s）",
       starts[("Verse 1", 1)] == 12.0 and starts[("Pre-Chorus", 2)] == 21.0 and starts[("Chorus", 3)] == 25.0
       and starts[("Verse 2", 5)] == 50.0 and starts[("Chorus", 6)] == 59.0 and starts[("Outro", 7)] == 70.0, r["sections"])
    ok("对齐: 第一段无唱词的前奏记 0 秒", r["sections"][0]["start_s"] == 0.0 and r["sections"][0]["method"] == "first", r["sections"][0])
    solo = r["sections"][4]
    ok("对齐: 器乐段按上一段最后一个字的结束时间估计（31.4 s 左右）", solo["method"] == "after_previous" and solo["start_s"] is not None and 31.0 <= solo["start_s"] <= 32.0, solo)
    ok("对齐: 完整转写时没有咬字问题候选", not r["mismatches"], r["mismatches"])

    r2 = align(fake(timeline, wobble={"钥匙在口袋里发烫": "要是再口代理发糖"}), secs)
    mm = [m for m in r2["mismatches"] if m["section"] == "Verse 2"]
    ok("对齐: 唱糊的一行被列为咬字问题候选，并给出听到的字", len(mm) == 1 and mm[0]["line_no"] == 2 and "糖" in mm[0]["heard"], r2["mismatches"])
    ok("对齐: 一行唱糊不影响该段起点", next(s for s in r2["sections"] if s["name"] == "Verse 2")["start_s"] == 50.0, r2["sections"])

    r3 = align(fake([t for t in timeline if t[0] != "风吹过空空的站台"]), secs)
    v1 = r3["sections"][1]
    ok("对齐: 段首一句漏转写时按每字时长往前推（约 16 − 8×0.3 = 13.6 s）", v1["method"] == "anchor_backdated" and abs(v1["start_s"] - 13.6) < 0.05, v1)
    seq = [s["start_s"] for s in r3["sections"] if s["start_s"] is not None]
    ok("对齐: 起点单调不减", all(b >= a for a, b in zip(seq, seq[1:])), seq)

    r4 = align([], secs)
    ok("对齐: 空转写不报错，除前奏外都不定位", all(s["start_s"] is None for s in r4["sections"][1:]) and r4["coverage"] == 0, r4["coverage"])
    return res


# ------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("take", nargs="?", help="整曲或人声分轨 WAV")
    ap.add_argument("--project", help="项目目录（默认从 take 的上级目录里找 project.json）")
    ap.add_argument("--model", help=f"模型目录，或 {MODELS_DIR} 下的子目录名")
    ap.add_argument("--language", help="语言代码（zh / en / ko / ja ...），不给则自动识别")
    ap.add_argument("--write-sections", action="store_true", help="把定位到的段落起点写回 project.json 的 sections")
    ap.add_argument("--out", help="转写结果 JSON 的路径或文件夹（给文件夹时写到里面的 transcript.json；默认 项目/01_analysis/transcript.json，无项目时放在 take 旁边）")
    ap.add_argument("--self-check", action="store_true", help="不需要模型：用假转写数据测试对齐逻辑")
    args = ap.parse_args(argv)

    if args.self_check:
        res = self_check()
        for n, good, d in res:
            print(f"[{'PASS' if good else 'FAIL'}] {n}" + ("" if good else f"  {d}"))
        bad = [n for n, g, _ in res if not g]
        print(f"\n对齐自检: {len(res) - len(bad)}/{len(res)} 通过")
        return 1 if bad else 0
    if not args.take:
        ap.error("需要 take.wav（或用 --self-check）")
    take = Path(args.take)
    if not take.is_file():
        raise SystemExit(f"文件不存在: {take}")
    project = resolve_project(args.project) if args.project else find_project(take.resolve().parent)
    if args.write_sections and not project:
        raise SystemExit("--write-sections 需要项目目录（--project），找不到 project.json")

    WhisperModel, why = load_whisper()
    if WhisperModel is None:
        print("⛔ " + why)
        return 2
    model_dir = find_model(args.model)
    if model_dir is None:
        print(f"⛔ 模型未下载：先告诉用户模型的名字、大小和来源（仓库根目录的 INSTALL.md），用户同意后再下载到 {MODELS_DIR}。"
              "本脚本不会自行下载。降级：在 project.json 的 sections 里手填段落时间。")
        return 2

    audio = take
    stem = project / "05_stems" / "lead_vocals.wav" if project else None
    if stem and stem.is_file() and take.resolve() != stem.resolve():
        audio = stem
        print(f"有人声分轨，转写 {stem.name}（伴奏干扰小）")
    print(f"转写 {audio.name}，模型 {model_dir.name} …")
    try:
        segments = run_whisper(WhisperModel, audio, model_dir, args.language)
    except Exception as e:  # noqa: BLE001
        print(f"⛔ 转写失败: {type(e).__name__}: {e}"[:600])
        return 2

    sections, card = read_project_lyrics(project) if project else ([], None)
    result = {"tool": "transcribe", "created": now_iso(), "audio": str(audio), "model": str(model_dir), "segments": segments,
              "lyrics_card": str(card) if card else None, "thresholds": {"ANCHOR_MIN_RUN": ANCHOR_MIN_RUN, "LINE_MATCH_MIN": LINE_MATCH_MIN}}
    print(f"转写完成：{len(segments)} 个片段")
    if sections:
        al = align(segments, sections)
        result["alignment"] = al
        print(f"歌词覆盖率 {al['coverage']}（{al['lyric_tokens']} 个歌词记号）")
        for s in al["sections"]:
            t = "未定位" if s["start_s"] is None else f"{s['start_s']:.2f} s"
            print(f"  {s['name']:<16} {t:>10}  ({s['method']})")
        if al["mismatches"]:
            print("咬字问题候选（转写和歌词对不上，要听一下，不一定是错）：")
            for m in al["mismatches"]:
                print(f"  [{m['section']} 第 {m['line_no']} 行 ≈{m['approx_time_s']} s] 歌词「{m['expected']}」 听到「{m['heard']}」 命中 {m['match_ratio']}")
        if args.write_sections and not al["lyric_tokens"]:
            print("⚠ 输入卡的 Lyrics 里只有段落标签、没有歌词，对不上，sections 未写回。先把歌词写进去再跑，或者手填 project.json 的 sections")
        elif args.write_sections:
            secs = write_sections(project, al["sections"])
            print(f"已写回 {project / 'project.json'} 的 sections（{len(secs)} 段）")
    else:
        print("没有找到项目歌词卡（03_suno_inputs/suno-input.md 的 Lyrics），只保存转写文本，不定位段落")
        if args.write_sections:
            print("⚠ 没有歌词，sections 未写回")
    out = Path(args.out) if args.out else ((project / "01_analysis" / "transcript.json") if project else take.with_suffix(".transcript.json"))
    if out.is_dir() or (args.out and not out.suffix):   # a folder was given: write transcript.json inside it
        out = out / "transcript.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, result)
    print(f"已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
