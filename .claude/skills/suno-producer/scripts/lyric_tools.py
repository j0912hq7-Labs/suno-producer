"""100% offline lyrics & prompt tools (sp.py lyrics): Cantonese Jyutping, Mandarin Pinyin, Polyphone/Homophone guard, and Card Normalize.

Strictly local and deterministic (zero external HTTP / telemetry):
  * `cantonese`: uses vendored pure-Python `ToJyutping` (BSD-2-Clause), preserving [Section] headers,
    HTML comments, blank lines, and optional tone numbers (`--keep-tones`) or inline (`--annotate`).
  * `mandarin`: uses bundled Grade-1/2 char table `scripts/data/zh_finals_tones.tsv` + context overrides
    and common disyllabic polyphone rules, formatting tones as marks, numbers, or toneless.
  * `homophone`: inspects Mandarin lyrics against `pronunciation-zh.md` traps (polyphones, line-end 3+3
    sandhi, chorus/section-end rising tone 3, sung parenthetical stage directions) and proposes safe
    single-reading Grade-1 homophones for the Suno singing box without altering display lyrics.
  * `normalize`: standardizes full-width section brackets (`【...】`/`［...］` -> `[...]`), formats technical
    ALL-CAPS initialisms ONLY inside `## Lyrics` (never mutating `## Style`/`## Settings`), flags stage
    parentheticals, checks Suno budgets, and optionally trims `## Style` (`--trim-style 970`) into output text.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

_HERE = str(Path(__file__).resolve().parent)
_VENDOR = str(Path(__file__).resolve().parent / "vendor")
for _p in (_HERE, _VENDOR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from char_budget import TAG_RE, parse_sections  # noqa: E402
from common import utf8_stdio  # noqa: E402
from lyric_lint import CJK_RE, PAREN_RE, STAGE_PAREN_RE, ZH_POLYPHONE, hanzi, line_lang, split_sections, zh_info  # noqa: E402

ZH_TABLE_PATH = Path(__file__).resolve().parent / "data" / "zh_finals_tones.tsv"

_FULLWIDTH_TAG_RE = re.compile(r"^\s*[【［]([^】］]+)[】］]\s*$")
_SECTION_HEADER_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$")
_ACRONYM_RE = re.compile(r"\b([A-Z]{2,5})\b")
_ACRONYM_SKIP = {
    "DJ", "MC", "EDM", "RNB", "BPM", "SSR", "OK", "TV", "VIP", "KTV",
    "LOVE", "NO", "OH", "AH", "YEAH", "HEY", "WOO", "GO", "UP", "ON", "IN",
    "MY", "ME", "WE", "US", "IT", "SO", "DO", "BE", "NOW", "ALL", "ONE", "NEW",
    "OUT", "RUN", "FLY", "CRY", "DIE", "LIE", "SKY", "SUN", "RED", "BAD", "MAD",
    "SAD", "GOD", "WAR", "END", "LOW", "HIGH", "FIRE", "TIME", "LIFE", "HOLD",
    "STAY", "HOME", "STOP", "WAIT", "DARK", "COLD", "DEEP",
}

_TONE_MARKS = {
    "a": "āáǎàa",
    "o": "ōóǒòo",
    "e": "ēéěèe",
    "i": "īíǐìi",
    "u": "ūúǔùu",
    "v": "ǖǘǚǜü",
}

MULTI_WORD_PINYIN: dict[str, list[str]] = {
    "第一": ["di4", "yi1"],
    "重逢": ["chong2", "feng2"],
    "重新": ["chong2", "xin1"],
    "重来": ["chong2", "lai2"],
    "重复": ["chong2", "fu4"],
    "重大": ["zhong4", "da4"],
    "重要": ["zhong4", "yao4"],
    "重量": ["zhong4", "liang4"],
    "沉重": ["chen2", "zhong4"],
    "长路": ["chang2", "lu4"],
    "长久": ["chang2", "jiu3"],
    "很长": ["hen3", "chang2"],
    "长大": ["zhang3", "da4"],
    "成长": ["cheng2", "zhang3"],
    "银行": ["yin2", "hang2"],
    "一行": ["yi4", "hang2"],
    "行走": ["xing2", "zou3"],
    "不行": ["bu4", "xing2"],
    "快乐": ["kuai4", "le4"],
    "音乐": ["yin1", "yue4"],
    "乐章": ["yue4", "zhang1"],
    "乐器": ["yue4", "qi4"],
    "还会": ["hai2", "hui4"],
    "还是": ["hai2", "shi4"],
    "还有": ["hai2", "you3"],
    "归还": ["gui1", "huan2"],
    "偿还": ["chang2", "huan2"],
    "朝阳": ["zhao1", "yang2"],
    "朝向": ["chao2", "xiang4"],
    "面向": ["mian4", "xiang4"],
    "调整": ["tiao2", "zheng3"],
    "步调": ["bu4", "diao4"],
    "曲调": ["qu3", "diao4"],
    "差别": ["cha1", "bie2"],
    "差不多": ["cha4", "bu4", "duo1"],
    "便利": ["bian4", "li4"],
    "便宜": ["pian2", "yi5"],
    "种子": ["zhong3", "zi5"],
    "种下": ["zhong4", "xia4"],
    "下降": ["xia4", "jiang4"],
    "投降": ["tou2", "xiang2"],
    "困难": ["kun4", "nan2"],
    "灾难": ["zai1", "nan4"],
    "中间": ["zhong1", "jian1"],
    "间隔": ["jian4", "ge2"],
    "将来": ["jiang1", "lai2"],
    "大将": ["da4", "jiang4"],
    "假如": ["jia3", "ru2"],
    "放假": ["fang4", "jia4"],
    "散落": ["san4", "luo4"],
    "散步": ["san4", "bu4"],
    "松散": ["song1", "san3"],
    "数字": ["shu4", "zi4"],
    "数不清": ["shu3", "bu4", "qing1"],
    "曾经": ["ceng2", "jing1"],
    "曾孙": ["zeng1", "sun1"],
    "传说": ["chuan2", "shuo1"],
    "自传": ["zi4", "zhuan4"],
    "转身": ["zhuan3", "shen1"],
    "旋转": ["xuan2", "zhuan3"],
    "角落": ["jiao3", "luo4"],
    "角色": ["jue2", "se4"],
    "感觉": ["gan3", "jue2"],
    "睡觉": ["shui4", "jiao4"],
    "薄荷": ["bo4", "he2"],
    "微薄": ["wei1", "bo2"],
    "露水": ["lu4", "shui3"],
    "露面": ["lou4", "mian4"],
    "仿佛": ["fang3", "fu2"],
    "似乎": ["si4", "hu1"],
    "好似": ["hao3", "si4"],
    "冲锋": ["chong1", "feng1"],
    "冲着": ["chong4", "zhe5"],
    "关系": ["guan1", "xi4"],
    "系鞋带": ["ji4", "xie2", "dai4"],
    "节省": ["jie2", "sheng3"],
    "反省": ["fan3", "xing3"],
    "躲藏": ["duo3", "cang2"],
    "宝藏": ["bao3", "zang4"],
    "星宿": ["xing1", "xiu4"],
    "宿舍": ["su4", "she4"],
    "一宿": ["yi4", "xiu3"],
    "厌恶": ["yan4", "wu4"],
    "邪恶": ["xie2", "e4"],
    "弹琴": ["tan2", "qin2"],
    "子弹": ["zi3", "dan4"],
    "测量": ["ce4", "liang2"],
    "力量": ["li4", "liang4"],
    "相处": ["xiang1", "chu3"],
    "到处": ["dao4", "chu4"],
    "背影": ["bei4", "ying3"],
    "背负": ["bei1", "fu4"],
    "黑夜": ["hei1", "ye4"],
    "夜晚": ["ye4", "wan3"],
    "漫长": ["man4", "chang2"],
    "不了": ["bu4", "liao3"],
    "睡着": ["shui4", "zhao2"],
    "看着": ["kan4", "zhe5"],
    "不是": ["bu2", "shi4"],
    "不会": ["bu2", "hui4"],
    "不要": ["bu2", "yao4"],
    "不能": ["bu4", "neng2"],
    "不再": ["bu2", "zai4"],
}

_HAND_HOMOPHONE_SAFE: dict[str, list[str]] = {
    "重": ["崇(chóng)", "虫(chóng)", "仲(zhòng)", "众(zhòng)"],
    "长": ["常(cháng)", "场(chǎng)", "掌(zhǎng)"],
    "还": ["孩(hái)", "环(huán)"],
    "背": ["悲(bēi)", "杯(bēi)", "倍(bèi)", "备(bèi)"],
    "行": ["形(xíng)", "星(xīng→近音)", "航(háng)"],
    "乐": ["月(yuè)", "热(rè→仅韵近)"],
    "调": ["条(tiáo)", "掉(diào)"],
    "降": ["将(jiàng)", "乡(xiāng→仅韵近)"],
    "间": ["肩(jiān)", "见(jiàn)", "建(jiàn)"],
    "将": ["江(jiāng)", "奖(jiǎng→近调)"],
    "角": ["绝(jué)", "脚(jiǎo)"],
    "觉": ["决(jué)", "叫(jiào)"],
    "转": ["撰(zhuàn)", "砖(zhuān→近调)"],
    "弹": ["淡(dàn)", "谈(tán)", "坛(tán)"],
    "藏": ["葬(zàng)", "舱(cāng→仅声近)"],
    "数": ["树(shù)", "束(shù)", "暑(shǔ)"],
    "散": ["伞(sǎn)"],
    "假": ["甲(jiǎ)", "架(jià)", "价(jià)"],
    "难": ["南(nán)", "男(nán)"],
}


_FULL_ZH_CACHE: dict[str, dict[str, Any]] | None = None


def _load_full_zh_table() -> dict[str, dict[str, Any]]:
    """Load full columns (pinyin_num, final, tone, zhe, alts, gb_level) from zh_finals_tones.tsv."""
    global _FULL_ZH_CACHE
    if _FULL_ZH_CACHE is not None:
        return _FULL_ZH_CACHE
    out: dict[str, dict[str, Any]] = {}
    if ZH_TABLE_PATH.is_file():
        for line in ZH_TABLE_PATH.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 5:
                continue
            ch, py_num, fin, tone_s, zhe = parts[:5]
            try:
                tone_val = int(tone_s)
            except ValueError:
                continue
            alts = parts[5].split() if len(parts) > 5 and parts[5] else []
            gb = int(parts[6]) if len(parts) > 6 and parts[6].isdigit() else 2
            out[ch] = {
                "py": py_num,
                "final": fin,
                "tone": tone_val,
                "zhe": zhe,
                "alts": alts,
                "gb": gb,
            }
    _FULL_ZH_CACHE = out
    return out


def number_pinyin_to_mark(py_num: str) -> str:
    """Convert numbered pinyin like 'chong2' / 'lv4' / 'gui1' to diacritic form."""
    s = py_num.strip().lower()
    if not s:
        return s
    tone = 5
    if s[-1].isdigit():
        tone = int(s[-1])
        base = s[:-1]
    else:
        base = s
    base = base.replace("u:", "v")
    if tone not in (1, 2, 3, 4):
        return base.replace("v", "ü")

    idx = -1
    for vowel in ("a", "o", "e"):
        if vowel in base:
            idx = base.index(vowel)
            break
    if idx < 0:
        if "iu" in base:
            idx = base.index("u")
        elif "ui" in base:
            idx = base.index("i")
        else:
            for k in range(len(base) - 1, -1, -1):
                if base[k] in ("i", "u", "v"):
                    idx = k
                    break
    if idx < 0:
        return base.replace("v", "ü")
    ch = base[idx]
    marked = _TONE_MARKS[ch][tone - 1]
    res = base[:idx] + marked + base[idx + 1 :]
    return res.replace("v", "ü")


def _format_pinyin(py_num: str, tone_style: str) -> str:
    if tone_style == "mark":
        return number_pinyin_to_mark(py_num)
    if tone_style == "none":
        return re.sub(r"[1-5]$", "", py_num.replace("v", "ü").replace("u:", "ü"))
    return py_num.replace("v", "ü").replace("u:", "ü")


def _is_tag_or_comment(line: str) -> bool:
    s = line.strip()
    return (not s) or s.startswith("<!--") or bool(TAG_RE.match(s))


def _iter_comment_aware(text: str):
    """Yield (lineno, raw_line, is_comment_or_blank) tracking multiline <!-- ... --> spans."""
    in_comment = False
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if in_comment:
            if "-->" in s:
                in_comment = False
            yield lineno, line, True
            continue
        if "<!--" in s and "-->" not in s:
            in_comment = True
            yield lineno, line, True
            continue
        yield lineno, line, (not s) or s.startswith("<!--")


def _append_romanized_pairs(
    pairs: list[tuple[str, str | None]],
    fmt_fn,
) -> str:
    """Format [(orig_char, romanization_or_none)] with spaces around ASCII words too."""
    buf: list[str] = []
    last_was_rom = False
    for ch, rom in pairs:
        if rom is not None:
            tok = fmt_fn(rom) if CJK_RE.match(ch) and rom != ch else rom
            if buf and (last_was_rom or buf[-1][-1].isalnum()):
                buf.append(" ")
            buf.append(tok)
            last_was_rom = True
        else:
            if last_was_rom and ch and ch.isascii() and ch.isalnum():
                buf.append(" ")
            buf.append(ch)
            last_was_rom = False
    return "".join(buf)


# ------------------------------------------------------------------ Modes
def convert_cantonese(text: str, *, keep_tones: bool = False, annotate: bool = False) -> str:
    """Offline Cantonese Jyutping conversion via vendored ToJyutping (BSD-2-Clause)."""
    import ToJyutping  # noqa: PLC0415

    out_lines: list[str] = []
    for _lineno, line, skipped in _iter_comment_aware(text):
        if skipped or TAG_RE.match(line.strip()):
            out_lines.append(line)
            continue

        pairs = ToJyutping.get_jyutping_list(line)
        if annotate:
            chunks = []
            for ch, jp in pairs:
                if jp:
                    tok = jp if keep_tones else re.sub(r"[1-6]$", "", jp)
                    chunks.append(f"{ch}({tok})")
                else:
                    chunks.append(ch)
            out_lines.append("".join(chunks))
            continue

        fmt = (lambda r: r) if keep_tones else (lambda r: re.sub(r"[1-6]$", "", r))
        out_lines.append(_append_romanized_pairs(pairs, fmt))
    return "\n".join(out_lines)


def _line_char_pinyins(line: str) -> list[tuple[str, str | None]]:
    """Map each char in a Mandarin line to numbered pinyin using multi-char context + overrides."""
    tab = _load_full_zh_table()
    n = len(line)
    assigned: list[str | None] = [None] * n
    for word, pys in sorted(MULTI_WORD_PINYIN.items(), key=lambda kv: -len(kv[0])):
        wlen = len(word)
        start = 0
        while True:
            pos = line.find(word, start)
            if pos < 0:
                break
            if all(assigned[pos + k] is None for k in range(wlen)):
                for k, py in enumerate(pys):
                    assigned[pos + k] = py
            start = pos + 1

    out: list[tuple[str, str | None]] = []
    for i, ch in enumerate(line):
        if not CJK_RE.match(ch):
            out.append((ch, None))
            continue
        if assigned[i] is not None:
            out.append((ch, assigned[i]))
            continue
        prev = line[i - 1] if i > 0 else ""
        nxt = line[i + 1] if i + 1 < n else ""
        if ch == "不" and nxt and (nxt in tab or assigned[i + 1]):
            nt_py = assigned[i + 1] or tab.get(nxt, {}).get("py", "")
            if nt_py.endswith("4"):
                out.append((ch, "bu2"))
                continue
        if ch == "一" and nxt and CJK_RE.match(nxt):
            if prev in ("第", "初"):
                out.append((ch, "yi1"))
                continue
            nt_py = assigned[i + 1] or tab.get(nxt, {}).get("py", "")
            if nt_py.endswith("4"):
                out.append((ch, "yi2"))
                continue
            if nt_py and nt_py[-1] in ("1", "2", "3"):
                out.append((ch, "yi4"))
                continue
        entry = tab.get(ch)
        if entry:
            info = zh_info(ch, prev=prev)
            base_py = entry["py"]
            if info and ch in ("了", "着") and prev:
                fin, tone, _z = info
                if ch == "了" and fin == "iao" and tone == 3:
                    out.append((ch, "liao3"))
                    continue
                if ch == "着" and fin == "ao" and tone == 2:
                    out.append((ch, "zhao2"))
                    continue
            if info and ch in ("的", "地", "得", "了", "着") and info[1] == 5:
                out.append((ch, re.sub(r"[1-5]$", "", base_py) + "5"))
                continue
            out.append((ch, base_py))
        else:
            out.append((ch, None))
    return out


def convert_mandarin(text: str, *, tone_style: str = "mark", annotate: bool = False) -> str:
    """Offline Mandarin Pinyin conversion via bundled zh_finals_tones.tsv + polyphone context."""
    out_lines: list[str] = []
    for _lineno, line, skipped in _iter_comment_aware(text):
        if skipped or TAG_RE.match(line.strip()):
            out_lines.append(line)
            continue

        pairs = _line_char_pinyins(line)
        if annotate:
            chunks = [f"{ch}({_format_pinyin(py, tone_style)})" if py else ch for ch, py in pairs]
            out_lines.append("".join(chunks))
            continue

        out_lines.append(_append_romanized_pairs(pairs, lambda r: _format_pinyin(r, tone_style)))
    return "\n".join(out_lines)


def _find_safe_homophones(ch: str, want_py: str, limit: int = 4) -> list[str]:
    """Find Grade-1 single-pronunciation homophones from zh_finals_tones.tsv matching target syllable."""
    tab = _load_full_zh_table()
    target_no_tone = re.sub(r"[1-5]$", "", want_py)
    exact: list[str] = []
    near: list[str] = []
    for k, meta in tab.items():
        if k == ch or k in ZH_POLYPHONE or meta["alts"] or meta["gb"] != 1:
            continue
        if meta["py"] == want_py:
            exact.append(f"{k}({number_pinyin_to_mark(meta['py'])})")
        elif re.sub(r"[1-5]$", "", meta["py"]) == target_no_tone:
            near.append(f"{k}({number_pinyin_to_mark(meta['py'])})")
    hand = _HAND_HOMOPHONE_SAFE.get(ch, [])
    mark_py = f"({number_pinyin_to_mark(want_py)})"
    hand_exact = [h for h in hand if mark_py in h]
    hand_other = [h for h in hand if mark_py not in h]
    merged = list(dict.fromkeys(exact + hand_exact + near + hand_other))
    return merged[:limit]


def inspect_homophones(text: str) -> dict[str, Any]:
    """Scan lyrics for polyphone & prosody traps (pronunciation-zh.md) and suggest safe substitutions."""
    poly_hits: list[dict[str, Any]] = []
    tone33_hits: list[dict[str, Any]] = []
    long_tone3_hits: list[dict[str, Any]] = []
    paren_hits: list[dict[str, Any]] = []
    tab = _load_full_zh_table()

    secs = split_sections(text)
    long_line_texts = set()
    for sec in secs:
        idxs = range(len(sec.lines)) if sec.kind in ("chorus", "post") else [len(sec.lines) - 1]
        for i in idxs:
            long_line_texts.add(sec.lines[i])

    for lineno, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or _is_tag_or_comment(s):
            continue
        for pm in PAREN_RE.finditer(s):
            inner = pm.group(0)[1:-1].strip().lower()
            if STAGE_PAREN_RE.search(pm.group(0)) or "声" in inner or "笑" in inner:
                paren_hits.append({"line": lineno, "text": pm.group(0), "note": "括号内像舞台指示：Suno 会把它当和声唱出，请移到段落标签 [...]"})

        if line_lang(s) != "zh":
            continue
        clean = hanzi(s)
        stripped_parens = PAREN_RE.sub("", s)
        pairs = [(ch, py) for ch, py in _line_char_pinyins(stripped_parens) if CJK_RE.match(ch)]
        search_from = 0
        for i, (ch, py) in enumerate(pairs):
            pos = stripped_parens.find(ch, search_from)
            if pos >= 0:
                search_from = pos + 1
            else:
                pos = 0
            if ch in ZH_POLYPHONE and py:
                tmeta = tab.get(ch, {})
                pos_ctx = stripped_parens[max(0, pos - 2) : min(len(stripped_parens), pos + 3)]
                cands = _find_safe_homophones(ch, py)
                if tmeta.get("alts"):
                    for alt in tmeta["alts"][:2]:
                        for c in _find_safe_homophones(ch, alt, limit=2):
                            if c not in cands:
                                cands.append(c)
                poly_hits.append({
                    "line": lineno,
                    "char": ch,
                    "context": pos_ctx,
                    "guessed_pinyin": number_pinyin_to_mark(py),
                    "safe_homophones": cands[:5],
                    "at_line_end": i == len(pairs) - 1,
                })

        if len(clean) >= 2:
            i1 = zh_info(clean[-1], prev=clean[-2])
            i2 = zh_info(clean[-2], prev=clean[-3] if len(clean) > 2 else "")
            if i1 and i2 and i1[1] == 3 and i2[1] == 3:
                tone33_hits.append({"line": lineno, "ending": clean[-2:], "note": "句尾连续两字上声(3+3)，前一字会变读阳平"})
            if s in long_line_texts and i1 and i1[1] == 3:
                long_tone3_hits.append({"line": lineno, "ending": clean[-2:], "note": "副歌/段落末行长音位落上声(第3声)，拖长易拐弯倒字"})

    return {
        "note": "仅建议在 Suno 演唱框必要时做同音常用字微调；展示与归档歌词请始终保留正字。",
        "polyphone_count": len(poly_hits),
        "polyphones": poly_hits,
        "tone33_endings": tone33_hits,
        "long_position_tone3": long_tone3_hits,
        "stage_parens": paren_hits,
    }


# ------------------------------------------------------------------ Normalize
def _format_acronym(m: re.Match[str]) -> str:
    tok = m.group(1)
    if tok in _ACRONYM_SKIP:
        return tok
    # 只给“像缩写”的词加点：没有元音（HTML、TWS）或 2–3 个字母；BABY、KISS、NASA 这类 4–5 字母的普通词不动
    if any(c in "AEIOUY" for c in tok) and len(tok) > 3:
        return tok
    return ".".join(tok) + "."


def _trim_at_boundary(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in (",", "，", "."):
        idx = cut.rfind(sep)
        if idx >= int(limit * 0.6):
            cut = cut[:idx]
            break
    return cut.strip(" ,，")


def normalize_card_text(text: str, *, trim_style: int = 0) -> dict[str, Any]:
    """Clean brackets/acronyms cleanly (scoped to Lyrics on full cards) and trim/check Suno budgets."""
    fixed_lines: list[str] = []
    warnings: list[str] = []
    changed = 0
    in_comment = False
    current_section = ""

    for lineno, line in enumerate(text.splitlines(), 1):
        new_line = line
        s = line.strip()
        if in_comment:
            if "-->" in s:
                in_comment = False
            fixed_lines.append(new_line)
            continue
        if "<!--" in s and "-->" not in s:
            in_comment = True
            fixed_lines.append(new_line)
            continue

        sec_m = _SECTION_HEADER_RE.match(s)
        if sec_m:
            current_section = sec_m.group(1).strip().lower()
            fixed_lines.append(new_line)
            continue

        # Only touch full-width tags & acronym dotting inside Lyrics (or standalone lyric snippets).
        if current_section in ("", "lyrics"):
            m = _FULLWIDTH_TAG_RE.match(new_line)
            if m:
                inner = m.group(1).strip()
                new_line = f"[{inner}]"
                warnings.append(f"L{lineno}: 全角标签已规范化为 [{inner}]")
                if CJK_RE.search(inner):
                    warnings.append(f"L{lineno}: 段落标签建议改用英文如 [Verse] / [Chorus]，中文标签可能被忽视")
            elif s and not s.startswith("<!--") and not s.startswith("# ") and not TAG_RE.match(s):
                candidate = _ACRONYM_RE.sub(_format_acronym, new_line)
                if candidate != new_line:
                    new_line = candidate
                    warnings.append(f"L{lineno}: 英文缩写已加点隔开以便拼读")

        if new_line != line:
            changed += 1
        fixed_lines.append(new_line)

    out_text = "\n".join(fixed_lines)
    secs = parse_sections(out_text)
    report: dict[str, Any] = {
        "changed_lines": changed,
        "warnings": warnings,
        "text": out_text,
        "budgets": {},
    }
    if secs:
        title = secs.get("title", "").strip()
        style = secs.get("style", "").strip()
        exclude = secs.get("exclude", "").strip()
        lyrics = secs.get("lyrics", "").strip()
        if trim_style > 0 and len(style) > trim_style:
            style = _trim_at_boundary(style, trim_style)
            report["trimmed_style"] = style
            out_text = re.sub(
                r"(^##[ \t]+style[ \t]*\r?\n)(.*?)(?=\r?\n##[ \t]+|\Z)",
                lambda m: m.group(1) + style + "\n",
                out_text,
                count=1,
                flags=re.I | re.S | re.M,
            )
            report["text"] = out_text
            warnings.append(f"Style 已按语义边界裁剪至 {len(style)} 字符 (目标 <= {trim_style})")
        report["budgets"] = {
            "title": {"chars": len(title), "max": 256, "ok": len(title) <= 256},
            "style": {"chars": len(style), "max": 1000, "ok": len(style) <= 1000},
            "exclude": {"chars": len(exclude), "max": 1000, "ok": len(exclude) <= 1000},
            "lyrics": {"chars": len(lyrics), "max": 5000, "ok": len(lyrics) <= 5000},
        }
    else:
        # 没有 `## ` 小节时分不清哪段是 Style，不裁剪，免得把歌词当 Style 截掉
        if trim_style > 0:
            warnings.append("--trim-style 只作用于 `## Style` 小节；这段文本没有 `## ` 小节，未裁剪")
        report["budgets"] = {"text": {"chars": len(report["text"].strip()), "max": 5000, "ok": len(report["text"].strip()) <= 5000}}
    return report


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py lyrics", description="100% 离线歌词辅助工具：粤拼 / 普通话拼音 / 多音字同音替字 / 格式整理")
    ap.add_argument("input", nargs="?", default="-", help="歌词/输入卡文件，或 '-' 从 stdin 读取")
    ap.add_argument("--mode", required=True, choices=["cantonese", "mandarin", "homophone", "normalize"], help="处理模式")
    ap.add_argument("--out", help="将转换结果写入目标文件（不填则打印）")
    ap.add_argument("--keep-tones", action="store_true", help="cantonese 模式保留声调数字 1-6")
    ap.add_argument("--tones", default="mark", choices=["mark", "number", "none"], help="mandarin 模式声调格式（默认 mark 调号）")
    ap.add_argument("--annotate", action="store_true", help="在原汉字旁用 汉字(pinyin) 注音标注")
    ap.add_argument("--trim-style", type=int, default=0, help="normalize 模式把 Style 裁到不超过指定字符（如 970）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    a = ap.parse_args(argv)

    if a.input == "-":
        text = sys.stdin.read()
    else:
        p = Path(a.input)
        if not p.is_file():
            print(f"⛔ 找不到输入文件: {p}")
            return 2
        text = p.read_text(encoding="utf-8-sig")

    if a.mode == "cantonese":
        res_text = convert_cantonese(text, keep_tones=a.keep_tones, annotate=a.annotate)
        payload: Any = {"mode": "cantonese", "keep_tones": a.keep_tones, "text": res_text}
    elif a.mode == "mandarin":
        res_text = convert_mandarin(text, tone_style=a.tones, annotate=a.annotate)
        payload = {"mode": "mandarin", "tones": a.tones, "text": res_text}
    elif a.mode == "homophone":
        payload = {"mode": "homophone", **inspect_homophones(text)}
        res_text = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        payload = {"mode": "normalize", **normalize_card_text(text, trim_style=a.trim_style)}
        res_text = payload["text"]

    if a.out:
        out_p = Path(a.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text((json.dumps(payload, ensure_ascii=False, indent=2) if a.json else res_text), encoding="utf-8")
        print(f"已写入: {out_p}")
        return 0

    if a.json or a.mode == "homophone":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(res_text)
        if isinstance(payload, dict) and payload.get("warnings"):
            for w in payload["warnings"]:
                print("⚠", w, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
