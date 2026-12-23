"""Pre-flight check for a Suno input file (03_suno_inputs/suno-input.md).

Rules come from the third-party community reference (bitwize-music 0.103.0, Suno v6 family) plus two independent
reviews; they are NOT official Suno documentation. Re-verify limits in the live Suno UI.
The artist-name check is best-effort: Claude must still read the prompt itself.

Prompt-quality checks (2026-11): every one is a WARN in the "quality" group, so `sp.py permit` is unaffected.
`--strict` makes them fail the run. Their word lists are small on purpose: a miss costs one warning, never a block.
Evidence for each rule: references/suno-prompting.md.
"""
from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path

from common import REFERENCES_DIR, load_genre, read_json, write_json

LIMITS = {"style": 1000, "lyrics": 5000, "exclude": 1000}
SECTION_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.M)
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
TAG_RE = re.compile(r"^\s*\[[^\]]+\]\s*$")
FULLWIDTH_TAG_RE = re.compile(r"^\s*[【［][^】］]+[】］]\s*$")
CUE_TAG_RE = re.compile(r"^\s*\[[^\]]+?\s[-–—]\s*[^\]\s][^\]]*\]\s*$")
# Who sings the next lines. Part of a section, not a section of its own.
SPEAKER_TAG_RE = re.compile(r"^\s*\[\s*(male|female|both|duet|男声?|女声?|合唱?)\s*\]\s*$", re.I)
VOCAL_TAG_RE = re.compile(r"^\s*\[\s*(verse|chorus|pre-?\s?chorus|post-?\s?chorus|bridge|hook|refrain|主歌|副歌|桥段)", re.I)
WHOLE_PAREN_RE = re.compile(r"^\s*[\(（][^\(\)（）]*[\)）]\s*$")  # exactly ONE balanced group spanning the line
INLINE_PAREN_RE = re.compile(r"[\(（][^\)）]*[\)）]")
VOCAL_WORDS = re.compile(r"vocal|voice|singer|sung|\brap\b|choir|instrumental|duet|人声|女声|男声|主唱|歌手|对唱|合唱|嗓音|声线", re.I)
GENDER_OK = {"", "male", "female", "duet", "none", "—", "-", "男", "女", "男声", "女声", "对唱", "不设"}
GENDER_NORM = {"male": "male", "男": "male", "男声": "male", "female": "female", "女": "female", "女声": "female", "duet": "duet", "对唱": "duet"}
SEP = r"[\s.\-‐‑–—_/·'’)]*"

# ---------- prompt-quality lexica ----------
QUALITY = "quality"
BPM_RE = re.compile(r"(?<![\d.])(\d{2,3})(?:\s*(?:-|–|/|to)\s*(\d{2,3}))?\s*bpm\b|\bbpm\s*[:：]?\s*(\d{2,3})\b", re.I)
PART_RE = re.compile(r"\b(?:part|pt\.?|section|act)\s*(?:[2-9]|ii+|iv|two|three|four)\b", re.I)
STYLE_NEG_RE = re.compile(r"\b(?:no|without|avoid|never|don'?t|do not)\s+(?!wave\b)(?!(?:lead\s+)?vocals?\s*(?:present\s*)?(?:[,.;，。]|$)|singing\b|lyrics\b)[a-z0-9]", re.I)
NEG_SPAN_RE = re.compile(r"\b(?:no|without|avoid|never|don'?t|do not)\s+[^,.;，。；\n]*", re.I)
_SEC = r"(?:intro|verse|pre-?chorus|chorus|hook|bridge|drop|outro)"
SEC_NAME_RE = re.compile(rf"^(?:the\s+)?{_SEC}s?(?:\s*\d)?$", re.I)
QUALITY_ONLY_RE = re.compile(r"\b(professional|masterpiece|high[- ]quality|best quality|amazing|beautiful|award[- ]winning|studio[- ]quality|radio[- ]ready)\b", re.I)
RANGE_RE = re.compile(r"\b(soprano|mezzo|alto|contralto|tenor|baritone|countertenor|falsetto|head voice|chest[- ]voice|bass(?=\s+(?:vocal|voice|singer))|"
                      r"(?:low|mid|high|lower|upper)[- ]register|low[- ]to[- ]mid register)\b", re.I)
TIMBRE_RE = re.compile(r"\b(breathy|smoky|gravelly|raspy|rasp|husky|airy|glassy|nasal|chesty|velvety|velvet|weathered|gritty|silky|throaty|resonant|"
                       r"warm|bright|dark|rounded|rich|deep|thin|smooth|rough|sultry|crystalline|ethereal)\b", re.I)
DELIVERY_RE = re.compile(r"\b(belt(?:ed|ing)?|croon(?:ing|ed)?|whisper(?:ed|y|ing)?|melisma(?:tic)?|legato|staccato|spoken|talk-rap|triplet flow|double-time|"
                         r"(?:clear|crisp) diction|conversational|restrained|chant(?:ed|ing)?|rapp?ed|rapping|scat(?:ting)?)\b", re.I)
# grand / dark / intimate / epic / calm only count as mood words when they do not describe an instrument, a room or a genre
MOOD_RE = re.compile(r"\b(?:melanchol(?:y|ic)|wistful|tender|euphoric|triumphant|brooding|hopeful|nostalgic|dreamy|playful|romantic|lonely|defiant|"
                     r"anxious|peaceful|eerie|ominous|bittersweet|uplifting|aggressive|sad|joyful|joyous|happy|yearning|longing|haunting|urgent|serene|"
                     r"vulnerable|cheeky|seductive|fierce|gentle|somber|sombre|heartfelt|heartbroken|mournful|menacing|tense|moody|hypnotic|cathartic|"
                     r"sentimental|majestic|mysterious|energetic|confident|introspective|reflective|dramatic|festive|heroic|solemn|opulent|passionate|"
                     r"mellow|anthemic|sincere|emotional|sorrowful|desperate|angry|furious|blissful|carefree|sensual|whimsical|bitter|proud|restless|"
                     r"soulful|rebellious|reverent|"
                     r"(?:grand|dark|intimate|epic|calm)(?!\s+(?:piano|room|bass|trap|strings|studio|hall|mix|pop|synths?|pads?|techno|ambient|production)))\b", re.I)
PRODUCTION_RE = re.compile(r"\b(production|mix|mixed|reverb|room|hall|analog(?:ue)?|tape|vinyl|cassette|saturation|compress(?:ed|ion)|stereo|dry|lo[- ]?fi|hi[- ]?fi|"
                           r"polished|raw|stripped|close-?mic(?:'?d|ked)?|close-?miked|studio|live|club-?ready|upfront|forward|in front of|double-tracked|"
                           r"spacious|wide|mono|plate|vintage|console)\b", re.I)
REPEAT_MARK_RE = re.compile(r"[\(（]\s*(?:[x×*]\s*\d|\d\s*[x×*]|repeat(?:\s*x?\s*\d)?|twice|\d\s*times|重复(?:\s*\d\s*[次遍])?)\s*[\)）]", re.I)
CHORUS_HEAD_RE = re.compile(r"^\s*\[\s*(chorus|hook|refrain|副歌)", re.I)
# A delivery tag on its own line belongs to the section above it; it does not start a new section.
PERF_TAG_RE = re.compile(r"^\s*\[\s*(whisper(?:ed)?|spoken(?: word)?|shout(?:ed)?|belt(?:ed)?|ad-?libs?)\s*\]\s*$", re.I)
SINGER_IN_TAG_RE = re.compile(r"(?<![a-z])(?:male|female|both|duet|all|group|choir)(?![a-z])|男|女|合唱|齐唱", re.I)
DIGITS_RE = re.compile(r"(?<![A-Za-z\d])\d+(?![A-Za-z\d])")
CJK_RE = re.compile(r"[一-鿿]")
HANGUL_RE = re.compile(r"[가-힣]")
KANA_RE = re.compile(r"[぀-ヿ]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
VOCABLE_RE = re.compile(r"\b(?:o+h+|a+h+|la+|na+|yeah+|woo+|hey|mm+|ooh+|uh+|ha+)\b", re.I)
EXCLUDE_ACK_RE = re.compile(r"<!--\s*exclude\s*[:：]\s*none\b", re.I)
EXCLUDE_NONE_WORDS = {"none", "(none)", "exclude: none", "exclude：none", "无", "n/a"}


def parse_sections(text: str) -> dict[str, str]:
    text = COMMENT_RE.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    out: dict[str, str] = {}
    ms = list(SECTION_RE.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        out[m.group(1).strip().lower()] = text[m.end() : end].strip("\n").strip()
    return out


def parse_settings(body: str) -> dict[str, str]:
    st: dict[str, str] = {}
    for line in body.splitlines():
        m = re.match(r"^\s*[-*]\s*([^:：]+)[:：]\s*(.*)$", line)
        if m:
            st[m.group(1).strip().lower()] = m.group(2).strip()
    return st


# ---------- artist names ----------
def fold(s: str) -> str:
    """NFKC (fullwidth, ideographic space), curly quotes -> ', drop accents, collapse whitespace."""
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("‘", "'").replace("’", "'").replace("ʼ", "'")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s)


def _blocklist_lines() -> list[str]:
    p = REFERENCES_DIR / "artist-blocklist.txt"
    if not p.exists():
        return []
    return [ln.strip() for ln in p.read_text(encoding="utf-8-sig").splitlines() if ln.strip() and not ln.startswith("#")]


def load_blocklist() -> list[tuple[list[str], bool]]:
    """-> [(aliases, ambiguous)]. 'name|alias'; leading '~' = ordinary word too (WARN only); '!' lines are masks, not names."""
    out = []
    for ln in _blocklist_lines():
        if ln.startswith("!"):
            continue
        amb = ln.startswith("~")
        out.append(([a.strip() for a in ln.lstrip("~").split("|") if a.strip()], amb))
    return out


def load_masks() -> list[str]:
    """Ordinary Chinese phrases that happen to contain an artist name (五月天气, 每周深夜): hidden before substring matching."""
    return sorted((fold(ln[1:].strip()) for ln in _blocklist_lines() if ln.startswith("!")), key=len, reverse=True)


def _alias_regex(alias: str) -> str | None:
    """Regex for an alias containing ASCII letters/digits, tolerant of common spelling variants (Jay Z, G.E.M, aMEI)."""
    toks = re.findall(r"[A-Za-z0-9]+", fold(alias))
    if not toks:
        return None
    if len(toks) > 1 and all(len(t) == 1 for t in toks):  # initials must stay separated, or S.H.E would match "she"
        body = r"[\s.]+".join(map(re.escape, toks)) + r"\.?"
    else:
        body = SEP.join(map(re.escape, toks))
    return r"(?<![A-Za-z0-9])(?:the\s+)?" + body + r"(?![A-Za-z0-9])"


def _matches(text_folded: str, cjk_text: str, alias: str) -> bool:
    rx = _alias_regex(alias)
    if rx:  # ASCII boundaries only: CJK neighbours must not hide a Latin name
        return re.search(rx, text_folded, re.I) is not None
    return fold(alias).lower() in cjk_text.lower()  # pure CJK / Hangul / kana: substring, after masking ordinary phrases


def find_artists(text: str, entries, masks: list[str] | None = None) -> tuple[list[str], list[str]]:
    """-> (strict hits, ambiguous hits). `entries` may also be a plain list of names (all strict)."""
    tf = fold(text)
    cjk = tf
    for w in (load_masks() if masks is None else masks):
        cjk = cjk.replace(w, "〇" * len(w))
    strict, ambiguous = [], []
    for e in entries:
        aliases, amb = e if isinstance(e, tuple) else ([e], False)
        hit = next((a for a in aliases if _matches(tf, cjk, a)), None)
        if hit:
            (ambiguous if amb else strict).append(aliases[0] if hit == aliases[0] else f"{aliases[0]}（写成 {hit}）")
    return strict, ambiguous


# ---------- misc parsing ----------
def _one_len(x: str) -> float | None:
    x = x.strip()
    m = re.fullmatch(r"(\d+):(\d{1,2})", x)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.fullmatch(r"(\d+)\s*分(?:钟)?(?:\s*(\d+)\s*秒?)?", x)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2) or 0)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:min|mins|minutes?)", x)
    if m:
        return float(m.group(1)) * 60
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?|秒)", x)
    if m:
        return float(m.group(1))
    return None


def parse_len(s: str) -> float | None:
    """Seconds from '3:30', '3：30', '3分30秒', '3.5 min', '210s' or a range of those (upper bound)."""
    s = unicodedata.normalize("NFKC", s or "").strip().lower()
    if not s:
        return None
    vals = [_one_len(p) for p in re.split(r"\s*[-–—~]\s*", s)]
    vals = [v for v in vals if v is not None]
    return max(vals) if vals else None


def _style_gender(first: str) -> str | None:
    f = first.lower()
    has_f = re.search(r"(?<![a-z])female(?![a-z])|女声", f) is not None
    has_m = re.search(r"(?<![a-z])male(?![a-z])|男声", f) is not None
    if re.search(r"\bduet\b|对唱", f) or (has_f and has_m):
        return "duet"
    return "female" if has_f else ("male" if has_m else None)


def _raw_section(text: str, name: str) -> str:
    """Body of one '## name' section with HTML comments kept (parse_sections drops them)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    ms = list(SECTION_RE.finditer(text))
    for i, m in enumerate(ms):
        if m.group(1).strip().lower() == name:
            return text[m.end() : ms[i + 1].start() if i + 1 < len(ms) else len(text)]
    return ""


def _bpms(text: str) -> list[int]:
    """Every tempo number in the text: '96 BPM', '105 to 140 BPM', 'BPM: 96'."""
    out: set[int] = set()
    for m in BPM_RE.finditer(text):
        out.update(int(g) for g in m.groups() if g)
    return sorted(out)


def _has_section_list(style: str) -> bool:
    """Three bare section names in a row ('intro, verse, chorus') or a 'structure:' label. 'Quiet verse, loud chorus' is not a list."""
    run = 0
    for tok in re.split(r"[,，;；/>→.。]|\s[-–—]\s|\bthen\b", style):
        run = run + 1 if SEC_NAME_RE.match(tok.strip()) else 0
        if run >= 3:
            return True
    return re.search(r"\bstructure\s*[:：]", style, re.I) is not None


def _tag_parts(tag_line: str) -> tuple[str, list[str]]:
    """'[Verse 1 - quiet, close]' -> ('Verse 1', ['quiet', 'close']). Dash, colon and pipe all introduce cues."""
    inner = tag_line.strip()[1:-1]
    m = re.search(r"\s[-–—]\s|:|\|", inner)
    if not m:
        return inner.strip(), []
    return inner[: m.start()].strip(), [c.strip() for c in re.split(r"[,，;；、|]|(?<!\d)/(?!\d)", inner[m.end() :]) if c.strip()]


def _issue(level, field, msg, group, rule=None, data=None) -> dict:
    """One finding. `rule` (CB-xx, plan appendix C) and `_data` (numbers the atom layer rewrites messages with) are
    internal: main() removes both when the atom layer is off, so the output stays what it was before P4."""
    i = {"level": level, "field": field, "message": msg, "group": group}
    if rule:
        i["rule"] = rule
    if data is not None:
        i["_data"] = data
    return i


def _style_quality(style: str, instrumental: bool, has_voice: bool, add) -> None:
    if not style.strip():
        return
    if "[" in style or "]" in style:
        add("WARN", "style", "Style 框里有方括号：那里不是标签位，去掉括号，用逗号和句号分隔", QUALITY, rule="CB-15")
    bpms = _bpms(style)
    if not bpms:
        add("WARN", "style", "没有写数字 BPM（如 96 BPM）：来源称 v6 在 Duration Auto 下偏慢偏稀；自由速度的氛围曲可忽略", QUALITY, rule="CB-07")
    if len(bpms) >= 2 or PART_RE.search(style):
        add("WARN", "style", f"Style 里有多个速度或 Part 分段（BPM: {bpms}）：一条提示词里换速换流派不可靠。优先全曲同速、用 Extend 在切换点换 Style，或分段生成后拼接；"
                             "坚持单次生成时按 suno-prompting.md 第 6 节第 4 条写，这条提醒属于预期", QUALITY, rule="CB-14", data={"bpms": bpms})
    if STYLE_NEG_RE.search(style):
        add("WARN", "style", "Style 框里有否定写法（no / without / avoid）：有来源称不被可靠执行，有时反而生成该元素；移到 Exclude 框写裸词", QUALITY, rule="CB-15")
    if _has_section_list(style):
        add("WARN", "style", "Style 框里列了段落名（intro, verse, chorus ...）：本 skill 把曲式放在歌词框的标签里（偏好，不是硬规则）", QUALITY, rule="CB-13")
    if not MOOD_RE.search(style):
        add("WARN", "style", "没认出情绪词（如 wistful、euphoric、brooding）：至少写两个，并加一句动态走向；已写了词表之外的情绪词可忽略", QUALITY, rule="CB-08")
    if not PRODUCTION_RE.search(QUALITY_ONLY_RE.sub(" ", style)):
        add("WARN", "style", "没认出制作或混音描述（空间、年代器材、人声位置、宽度）：如 intimate room、tape warmth、lead vocal in front of the band", QUALITY, rule="CB-09")
    if QUALITY_ONLY_RE.search(style):
        add("WARN", "style", f"评价词 {sorted(set(m.lower() for m in QUALITY_ONLY_RE.findall(style)))} 在来源测试里没有可听效果：换成位置、空间、质感词", QUALITY, rule="CB-15")
    sentences = [s for s in re.split(r"[.。\n]", style) if s.strip()]
    first = sentences[0] if sentences else ""
    if not instrumental and VOCAL_WORDS.search(first):
        if not has_voice and not (RANGE_RE.search(first) or TIMBRE_RE.search(first) or DELIVERY_RE.search(first)):
            add("WARN", "style", "人声句没认出音域、音色或唱法词：补音域（alto、baritone ...）、音色（smoky、gravelly、breathy ...）或唱法（talk-rap、belting ...）；"
                                 "性格词和情绪词不对应音色", QUALITY, rule="CB-10")
        if len(sentences) >= 2 and len(first.split()) > 19:
            add("WARN", "style", f"人声句有 {len(first.split())} 个词，流派被挤到前 20 个词之外：缩短人声句，把强弱起伏挪到情绪句", QUALITY, rule="CB-11", data={"words": len(first.split())})
    if len(style) < 120:
        add("WARN", "style", f"Style 只有 {len(style)} 字符：对照 suno-prompting.md 第 2 节看缺哪一句（人声、流派与律动、乐器、情绪、制作）", QUALITY, rule="CB-12", data={"chars": len(style)})


def _lyrics_quality(lyrics: str, style: str, gender: str, instrumental: bool, add) -> None:
    lines = lyrics.splitlines()
    tags = [(i, l.strip()) for i, l in enumerate(lines) if TAG_RE.match(l) and not SPEAKER_TAG_RE.match(l)]
    for _i, t in tags:
        head, cues = _tag_parts(t)
        if len(cues) > 3:
            add("WARN", "lyrics", f"{t}：段落提示有 {len(cues)} 项，超过 3 项会互相稀释", QUALITY, rule="CB-16")
        if len(t.strip("[]").split()) > 12:
            add("WARN", "lyrics", f"{t[:40]}...：标签像一句话，容易被唱出来或被忽略；写成短提示词", QUALITY, rule="CB-16")
        if re.fullmatch(r"solo", head, re.I):
            add("WARN", "lyrics", "[Solo] 容易变成乱弹：点名乐器，如 [Guitar Solo]", QUALITY, rule="CB-16")
    if REPEAT_MARK_RE.search(lyrics):
        add("WARN", "lyrics", "歌词里有 (x2) / (repeat) 这类记号：Suno 不稳定地执行，还可能唱出来；把重复的行完整写出", QUALITY, rule="CB-17")
    if any(SPEAKER_TAG_RE.match(l) for l in lines):
        add("WARN", "lyrics", "逐行的 [Male] / [Female] 有用户报告一两段后会乱：优先写进段落标签，如 [Verse 2 - male]、[Chorus - both]；副歌里的应答可保留", QUALITY, rule="CB-17")
    if instrumental:
        return

    def body(start: int) -> list[str]:
        out = []
        for l in lines[start + 1 :]:
            if PERF_TAG_RE.match(l) or SPEAKER_TAG_RE.match(l):
                continue
            if TAG_RE.match(l):
                break
            if l.strip():
                out.append(l.strip())
        return out

    choruses = {"\n".join(body(i)) for i, t in tags if CHORUS_HEAD_RE.match(t)}
    choruses.discard("")
    if len(choruses) > 1:
        add("WARN", "lyrics", f"[Chorus] / [Hook] 段有 {len(choruses)} 种不同的文字：改词会被当成新旋律，想锁住 hook 就逐字重复；有意变化的放进 [Final Chorus]", QUALITY, rule="CB-18", data={"choruses": len(choruses)})
    sung = [l for l in lines if l.strip() and not TAG_RE.match(l)]
    digits = sorted({d for l in sung for d in DIGITS_RE.findall(l)})
    if digits:
        add("WARN", "lyrics", f"歌词里有阿拉伯数字 {digits[:4]}：写成文字更稳（一九八六 / nineteen eighty-six）", QUALITY, rule="CB-17")
    long_cjk = [l.strip() for l in sung if len(CJK_RE.findall(l)) > 16]
    if long_cjk:
        add("WARN", "lyrics", f"{len(long_cjk)} 行中文超过 16 字，容易赶拍或吞字（来源建议超过 14 字就考虑拆行）：{long_cjk[:2]}", QUALITY, rule="CB-17")
    mixed = []
    for i, t in tags:
        text = "\n".join(body(i))
        ja = KANA_RE.search(text) is not None                   # kana + kanji is one language, not two scripts
        zh = CJK_RE.search(text) is not None and not ja
        ko = HANGUL_RE.search(text) is not None
        latin = {w.lower() for w in LATIN_WORD_RE.findall(VOCABLE_RE.sub(" ", text))}   # oh / la / yeah are not a second language
        if ja + zh + ko + (len(latin) >= 3) >= 2:
            mixed.append(t)
    if mixed:
        add("WARN", "lyrics", f"{len(mixed)} 个段落里混用多种文字，发音容易漂（来源建议一段一种语言）；有意为之可忽略：{mixed[:3]}", QUALITY, rule="CB-17")
    first = next((s for s in re.split(r"[.。\n]", style) if s.strip()), "")
    if GENDER_NORM.get(gender) == "duet" or re.search(r"\bduet\b|dual vocalists|two singers|对唱", style, re.I) or _style_gender(first) == "duet":
        if not re.search(r"\bduet\b", style, re.I):
            add("WARN", "style", "对唱歌曲：有来源称 Style 框里要出现 Duet 一词，并写明 Dual vocalists, <A> and <B>, trading verses", QUALITY, rule="CB-38")
        unassigned = []
        for i, t in tags:
            if VOCAL_TAG_RE.match(t) and not SINGER_IN_TAG_RE.search(t):
                nxt = next((x for x in lines[i + 1 :] if x.strip()), "")
                if not SPEAKER_TAG_RE.match(nxt):
                    unassigned.append(t)
        if unassigned:
            add("WARN", "lyrics", f"对唱歌曲的这些段落没写谁唱：{unassigned[:4]}", QUALITY, rule="CB-38")


def check(text: str, extra_names: list[str] | None = None) -> list[dict]:
    secs = parse_sections(text)
    settings = parse_settings(secs.get("settings", ""))
    style, exclude, lyrics, title = (secs.get(k, "") for k in ("style", "exclude", "lyrics", "title"))
    issues: list[dict] = []

    def add(level, field, msg, group="core", rule=None, data=None):
        issues.append(_issue(level, field, msg, group, rule, data))

    for field, limit in LIMITS.items():
        n = len(secs.get(field, ""))
        if n > limit:
            add("ERROR", field, f"{n} 字符，超过上限 {limit}", rule="CB-01")
    if not title.strip():
        add("ERROR", "title", "标题为空", rule="CB-02")
    instrumental = settings.get("instrumental", "off").lower() in ("on", "yes", "true", "开")
    if not style.strip():
        add("ERROR", "style", "Style 为空", rule="CB-02")
    sung = [l for l in lyrics.splitlines() if l.strip() and not TAG_RE.match(l)]
    # a Cover of uploaded audio takes its words and melody from the upload: the card may leave the Lyrics box empty
    is_cover = settings.get("cover", "").strip().lower() not in ("", "off", "no", "none", "false", "-", "—", "无", "不用")
    # the user pastes the words into Suno's lyrics box themself (e.g. lyrics the agent may not reproduce); the card holds the tag skeleton
    user_lyrics = settings.get("lyrics by", "").strip().lower() in ("user", "用户", "用户本人")
    if not instrumental and not sung and is_cover:
        add("WARN", "lyrics", "Cover：卡里没有歌词，歌词与旋律来自上传的音频（Settings 写了 Cover）。生成前在页面上核对 Suno 从音频带出的歌词框内容", rule="CB-02")
    elif not instrumental and not sung and user_lyrics:
        add("WARN", "lyrics", "歌词由用户本人贴进 Suno（Settings 写了 Lyrics by: user），卡里只有段落标签。生成前在页面上核对字数和段落位置", rule="CB-02")
    elif not instrumental and not sung:
        add("ERROR", "lyrics", "非器乐但没有要唱的词（只有结构标签或为空）", rule="CB-02")
    if instrumental and lyrics.strip():
        add("WARN", "lyrics", "Instrumental: On 但歌词框有内容：界面没有 Instrumental 开关（2026-11-12 核对），歌词框留空才是纯器乐；"
                              "只放标签会不会被唱、会不会出人声未验证。把 Lyrics 正文留空，段落走向写进 Style 的情绪句", rule="CB-33")

    # --- settings
    if settings.get("variety", "").lower() != "off" and "variety reason" not in settings:
        add("ERROR", "settings", "Variety 必须为 Off（否则 Suno 会改写 Style 框）；确需开启请加一行 `- Variety reason: ...`", rule="CB-03")
    raw_len = settings.get("target length", "")
    target = parse_len(raw_len)
    if raw_len.strip() and target is None:
        add("WARN", "settings", f"Target length “{raw_len}” 无法解析（可写 3:30、3：30、3分30秒、3.5 min、210s）", rule="CB-34")
    # Max Mode 默认开（本项目约定，2026-12-18）：不论时长，关着都提醒；确实要关就在卡里写保留理由
    if settings.get("max mode", "").strip().lower() not in ("on", "yes", "true", "开"):
        add("WARN", "settings", "Max Mode 默认打开（本项目约定，2026-12-18；积分翻倍，v6 实测一次 Create 20 积分）：这张卡没开；确实要关就写 <!-- keep: CB-34 理由 -->", rule="CB-34")
    gender = settings.get("vocal gender", "").lower()
    if gender not in GENDER_OK:
        add("WARN", "settings", f"Vocal Gender “{gender}” 不是已知取值（Male / Female / Duet / None，或留空）", rule="CB-35")

    # --- style
    descriptors = [d for d in re.split(r"[,.;，。；、\n]", style) if d.strip()]
    if len(descriptors) > 12:
        add("WARN", "style", f"约 {len(descriptors)} 个描述词，可能同义堆砌；删到每个词都提供新信息", rule="CB-05", data={"n": len(descriptors)})
    first = re.split(r"[.。\n]", style.strip(), maxsplit=1)[0] if style.strip() else ""
    if style.strip() and not VOCAL_WORDS.search(first):
        add("WARN", "style", "Style 第一句建议先写人声描述（vocals first）", rule="CB-06")
    want, have = GENDER_NORM.get(gender), _style_gender(first)
    if want and have and want != have:
        add("WARN", "settings", f"Vocal Gender 是 {want}，但 Style 第一句写的是 {have}：两者矛盾，生成结果的人声不确定", rule="CB-35")

    voice_val = next((settings[k] for k in ("voice", "voices", "custom model") if settings.get(k, "").strip()), "")
    has_voice = voice_val.strip().lower() not in ("", "none", "off", "no", "无", "-", "—", "n/a", "不用", "不设")
    _style_quality(style, instrumental, has_voice, add)

    # --- exclude
    items = [i.strip() for i in re.split(r"[,，;；、\n]", exclude) if i.strip()]
    none_words = [i for i in items if i.lower() in EXCLUDE_NONE_WORDS]
    items = [i for i in items if i.lower() not in EXCLUDE_NONE_WORDS]
    if none_words:
        add("WARN", "exclude", f"Exclude 正文里写了 {none_words}：正文会被原样粘进 Suno。留空，并用 HTML 注释 <!-- exclude: none --> 声明", QUALITY, rule="CB-36")
    bad = [i for i in items if re.match(r"^(no|without)\s", i, re.I)]
    if bad:
        add("ERROR", "exclude", f"Exclude 里写裸元素，不要写 no/without: {bad}", rule="CB-04")
    if len(items) > 4:
        add("WARN", "exclude", f"{len(items)} 项，建议 2–4 项", rule="CB-21")
    if not items and not none_words and not EXCLUDE_ACK_RE.search(_raw_section(text, "exclude")):
        add("WARN", "exclude", "Exclude 为空：对照 references/exclude-catalog.md 选 2–4 个裸词；确实不需要就在本节写 <!-- exclude: none -->", QUALITY, rule="CB-21")
    neg_free = NEG_SPAN_RE.sub(" ", style.lower())  # a negated mention in Style ("no vocals") is not a request
    clash = [i for i in items if re.search(r"(?<![a-z])" + re.escape(i.lower()) + r"(?![a-z])", neg_free)]
    if clash:
        add("WARN", "exclude", f"Exclude 里的 {clash} 在 Style 里也出现：不要排除 Style 要求或暗示的元素", QUALITY, rule="CB-36")
    wordy = [i for i in items if len(i.split()) > 5]
    if wordy:
        add("WARN", "exclude", f"Exclude 里写类别词，不写句子：{wordy[:2]}", QUALITY, rule="CB-36")

    # --- artist names (+ reference titles, WARN only)
    entries, masks = load_blocklist(), load_masks()
    for field, body, strict_level in (("style", style, "ERROR"), ("exclude", exclude, "ERROR"), ("title", title, "WARN"), ("lyrics", lyrics, "WARN")):
        strict, amb = find_artists(body, entries, masks)
        if strict:
            add(strict_level, field, f"出现艺人名/乐队名 {strict}：v6 会改写它们；请改成声音特征描述", rule="CB-04")
        if amb:
            add("WARN", field, f"可能是艺人名，也可能只是普通词 {amb}：如果指的是艺人，请改成声音特征描述", rule="CB-04")
    for field, body in (("style", style), ("exclude", exclude)):
        hits = [t for t in (extra_names or []) if t and fold(t).lower() in fold(body).lower()]
        if hits:
            add("WARN", field, f"出现参考曲目的歌名 {hits}：约定提示词里不放歌名", rule="CB-32")

    # --- lyrics
    if lyrics.strip():
        lines = lyrics.splitlines()
        tags = [l for l in lines if TAG_RE.match(l) and not SPEAKER_TAG_RE.match(l)]
        if not tags:
            add("ERROR", "lyrics", "没有任何结构标签（[Intro] [Verse] [Chorus] ...）", rule="CB-39")
        fw = [l.strip() for l in lines if FULLWIDTH_TAG_RE.match(l)]
        if fw:
            add("WARN", "lyrics", f"这些行用了全角括号 【】/［］，Suno 不会当成结构标签而会唱出来: {fw[:3]}；请改成半角 [ ]", rule="CB-40")
        whole = [l.strip() for l in lines if WHOLE_PAREN_RE.match(l)]
        if whole:
            add("ERROR", "lyrics", f"整行括号内容会被 Suno 唱出来: {whole[:3]}", rule="CB-04")
        inline = [m for l in lines if not WHOLE_PAREN_RE.match(l) for m in INLINE_PAREN_RE.findall(l)]
        if inline:
            add("WARN", "lyrics", f"行内括号 {len(inline)} 处会被当成歌词唱出（和声/应答可接受，舞台指示不行）", rule="CB-41")
        if tags and not any(re.search(r"\[(end|outro)", l, re.I) for l in tags):
            add("WARN", "lyrics", "缺少 [Outro]/[End]，歌曲可能提前截断或收不住", rule="CB-19")
        cued = [l for l in tags if CUE_TAG_RE.match(l)]
        if tags and len(cued) < len(tags) / 2:
            add("WARN", "lyrics", f"只有 {len(cued)}/{len(tags)} 个标签带表演提示（如 [Verse 1 - restrained]）", rule="CB-20")
        if not instrumental and sung:
            empty = []
            for i, l in enumerate(lines):
                if VOCAL_TAG_RE.match(l):
                    nxt = next((x for x in lines[i + 1 :] if x.strip() and not SPEAKER_TAG_RE.match(x)), "")
                    if not nxt or TAG_RE.match(nxt):
                        empty.append(l.strip())
            if empty:
                add("WARN", "lyrics", f"这些段落标签下没有歌词: {empty[:4]}", rule="CB-42")
        _lyrics_quality(lyrics, style, gender, instrumental, add)
    return issues


# --- 2026-11-17 upgrade: routing, Style/theory boundary, brief design area, arrangement cues, lyric lint ---------------
# (fixed 2026-11-17 after review: % detection, colon labels reported separately, word-boundary request matching,
#  A-B-A form letters, four-role table columns, [Build]/[Drop] outside electronic, unheard baseline slots, draw seed,
#  flow_layer switch actually gates lyric_lint)
MODE_WORD_RE = re.compile(r"\b(dorian|lydian|mixolydian|phrygian|locrian|key change|modulat\w*|church mode)\b", re.I)
_RN = r"[b#♭]?(?:VII|VI|IV|V|III|II|I|vii|vi|iv|v|iii|ii|i)(?:maj7|m7|7|9|°|dim|sus\d)?"
_CH = r"[A-G][#b]?m?(?:7|maj7)?"
CHORD_SEQ_RE = re.compile(rf"(?<![A-Za-z]){_RN}(?:\s*[-–—]\s*{_RN}){{2,}}(?![A-Za-z])|(?<![A-Za-z]){_CH}(?:\s*[-–—]\s*{_CH}){{2,}}(?![A-Za-z])")
FORM_LETTERS_RE = re.compile(r"^[A-D](?:\s*[-–—]\s*[A-D])+$")   # A-B-A, A-B-A-B: song-form letters, not chords
METER_RE = re.compile(r"(?<![\d/])\b(?:2|3|5|6|7|9|12)/(?:4|8)\b")
METER_FEEL_RE = re.compile(r"\b(waltz|sway\w*|lilting|shuffle|swing\w*|triplet|half-time|compound|feel|blues)\b", re.I)
MIX_PARAM_RE = re.compile(r"\b(sidechain\w*|lufs|panning|pan(?:ned)?\s+(?:left|right))\b|\breverb\s*\d|\b\d+\s*(?:%|(?:db|hz|khz|ms)\b)"
                          r"|\b(?:reverb|delay|decay|gain|eq|mix|wet|dry|compression|volume|energy)\s*:\s*\S", re.I)
COLON_LABEL_RE = re.compile(r"\b[A-Za-z][A-Za-z ]{0,20}\s*:\s*\S")
EXIT_CUE_RE = re.compile(r"\b(out|drops?|thin\w*|only|alone|stripped|sparse|solo|bare|drumless|stops?|silence|half)\b|退|只剩|撤", re.I)
FEATURE_RE = re.compile(r"\b(featured|solo)\b", re.I)
BIGGER_RE = re.compile(r"\b(biggest|bigger|layered harmonies|full orchestra|full band|lush strings|wall of sound)\b|最大|最满|全奏", re.I)
TONAL_EXCLUDE_RE = re.compile(r"^(tonal|tonality|key|melody|melodic|harmony)$", re.I)
BUILD_DROP_RE = re.compile(r"^\s*\[\s*(build|drop)\b", re.I)
ELECTRONIC_RE = re.compile(r"edm|house|techno|trance|dubstep|drum\s*(?:and|&|n)\s*bass|club|electro|rave|garage|hardstyle|dance", re.I)
MOTIF_LABEL = "承担动机的乐器（= 签名声音）"


def _project_of(path: Path):
    return next((p for p in Path(path).resolve().parents if (p / "project.json").exists()), None)


def _brief_creative(project) -> str:
    f = project / "02_brief" / "brief-creative.md" if project else None
    return f.read_text(encoding="utf-8-sig", errors="replace") if f and f.exists() else ""


def _user_requests(brief: str) -> str:
    m = re.search(r"^-\s*user_requests\s*[:：](.*)$", brief, re.M)
    return COMMENT_RE.sub("", m.group(1)).strip() if m else ""


def _asked_for(asked: str, words) -> bool:
    """True when the user's quoted request names one of `words` (ASCII words need a word boundary: "model" is not "mode")."""
    for w in words:
        # letters-only lookarounds instead of \b: "用mode" (Chinese glued to the word) still counts, "model" still does not
        pat = rf"(?<![a-z]){re.escape(w)}(?![a-z])" if re.fullmatch(r"[a-z -]+", w) else re.escape(w)
        if re.search(pat, asked, re.I):
            return True
    return False


_MODEL = re.compile(r"(?<![a-z])(?:(v\s?6(?:\.\d+)?[- ]?)?(wild)(?![a-z])|v\s?6(?:\.\d+)?(?![\d.]*[- ]?wild))")
_WILD_FILLER = re.compile(r"能不能|可不可以|要不要|是不是|要不(?!要)|why not|别忘了?|don't forget(?: to)?")       # a 不 or a not that denies nothing
# what stands before it: a denial that reaches it, or words that make it a title, a lyric or an adjective
_WILD_NO_BEFORE = re.compile(
    r"(?:讨厌|谁让|不(?:喜欢|考虑|建议|推荐|太想|想|要|用|走|选|能|许|准|是|需|打算|同意|让|该|应|会|可以)|(?<![特区级差个])别(?!的|人)|没有?(?:在|点|要|说|让|同意|提|选|用|想)|未(?:要|点|提)|勿|禁|无需|拒绝|用不着)(?:(?!v\s?6)[^,]){0,10}$"
    r"|(?:\b(?:not|no|never|without|avoid|skip|stop|cannot|anything but)|n't)\b(?:\W+(?!v\s?6)\w+){0,4}\W*$"
    r"|(?:从|把|除了|代替|取代|instead of|歌名|歌词|标题|名字|叫|title|called|named|lyrics?)[^,]{0,4}$")
_WILD_NO_AFTER = re.compile(
    r"^\s*(?:的\s*)?(?:模型|版本|那版|这版|那个|那首|model|version)?\s*(?:(?:这次|暂时|先|就|都|还是|也|可以|真的|有点|is|was)\s*)*"
    r"(?:(?:不|别|没|禁|not\b|no\b)\s*(?:要|用|想|能|需要|走|选|行)?\s*(?:要|用|走|选|allowed|needed|wanted)?\s*[了吧啊]?\s*$|不行|不好|没必要|算了|太.{0,5}(?:了|$)|말고|안\s|싫|쓰지|빼|별로|는\s*싫|는\s*별로)")
_WILD_ASIDE = re.compile(r"是什么|区别|哪个好|什么意思|what is|difference")                       # talking about it, not asking for it
_WILD_ADJ_BEFORE = re.compile(r"(?:很|更|再|够|太|有点|比较|超|多|得|那么|这么)\s*$|(?:副歌|主歌|桥段|尾奏|前奏|鼓|吉他|贝斯|人声|唱腔|编曲|情绪|能量)[^,]{0,4}$")
_WILD_ADJ_AFTER = re.compile(r"^\s*(?:一点|一些|点|些|感|风|味|劲|气质|起来|鼓|吉他|贝斯|人声|唱|编曲|节奏|能量|情绪|的(?!\s*(?:$|吧|呀|啊|效果|模型|版本|那|model)))")
_WILD_WORD_BEFORE = {"use", "using", "with", "on", "try", "want", "need", "model", "suno", "to", "like", "please", "pick", "choose", "select", "run", "ok", "okay", "yes", "do"}
_WILD_WORD_AFTER = {"model", "version", "mode", "one", "please", "for", "this", "on", "now", "here", "instead", "again", "and", "v", "thanks"}
_NOT_INSTEAD = re.compile(r"不行|不好|不满意|如果|要是|再(?!换回|改回|回)|其他|其它|别的|另外|对照|[a-z]\s*档|各出|\b(?:if|then|also|later|others?)\b")      # plain as a fallback or next to it
_BACK_TO_PLAIN = re.compile(r"(?:换回|改回|回到|退回|换成|换到|改成|改用|用|走|选|还是|\b(?:to|use|using))\s*(?:到|了)?\s*$")


def wild_asked(asked: str) -> bool:
    """The user's own words ask for a wild model (references/model-routing.md): v6.1-wild, v6-wild, or wild on its own.
    "wild guitar", "鼓要 wild 一点" and "不想用 wild" are not that, and the last word counts: "用 wild；太散了，换回 v6.1" is a no.
    check-input, mcp-payload and sp.py ego all use this one. A guard for the quote in the brief, not a parser: what it cannot
    place is a no, and the cost of that is one question, not a song on the wrong model."""
    s = unicodedata.normalize("NFKC", asked or "").replace("’", "'").replace("‘", "'").lower()
    s = re.sub(r"와일드(?!\s*(?:한|하|함|해))", "wild", s)
    s = re.sub(r"\((?:(?!wild)[^()])*\)", " ", s)                 # the writer's own notes behind a quote: date, round, model before
    s = _WILD_FILLER.sub(" ", re.sub(r"[“”\"「」『』《》()]", " ", s))
    s = re.sub(r"(?<=[\u4e00-\u9fff])(?<![不别要想用许准能是叫])\s+(?=[\u4e00-\u9fff])", ",", s)          # a space is how many people write a comma
    yes = False
    for clause in re.split(r"[,;!?。、\n]|\.(?!\d)|但是?|(?<!anything )\bbut\b", s):
        for m in _MODEL.finditer(clause):
            pre, post = clause[:m.start()], clause[m.end():]
            no = bool(_WILD_NO_BEFORE.search(pre) or _WILD_NO_AFTER.search(post))
            if not m.group(2):                              # the plain model
                yes = yes and (no or bool(_NOT_INSTEAD.search(pre)) or not _BACK_TO_PLAIN.search(pre))
                continue
            if no:
                yes = False
                continue
            if _WILD_ASIDE.search(clause):
                continue
            if not m.group(1) and not re.match(r"\s*v\s?6", post):
                w, n = re.search(r"([a-z']+)[\s-]*$", pre), re.match(r"[\s-]*([a-z']+)", post)
                nxt = n.group(1) if n else ""
                if _WILD_ADJ_BEFORE.search(pre) or _WILD_ADJ_AFTER.search(post) or (nxt and nxt not in _WILD_WORD_AFTER):
                    continue
                if w and w.group(1) not in _WILD_WORD_BEFORE and not (w.group(1) in ("the", "a", "that", "this") and nxt in ("model", "version", "mode", "one")):
                    continue
            yes = True
    return yes


def _switch(name: str, project) -> bool:
    try:
        import creative_switches
        return creative_switches.enabled(name, project)
    except Exception:  # noqa: BLE001  a broken switches file must not silently drop checks
        return True


def _template_id(project) -> str:
    if not project:
        return ""
    return str((read_json(Path(project) / "project.json", {}) or {}).get("genre_template") or "")


def _workflow(project) -> str:
    """"quick" for a sample/first-try project (sp.py new --quick), else "full"."""
    if not project:
        return "full"
    return str((read_json(Path(project) / "project.json", {}) or {}).get("workflow") or "full").lower()


def _ledger_has_songs(project) -> bool:
    """True when the projects folder this song lives in already has ledger records (so a comparison means something)."""
    if not project:
        return False
    led = Path(project).parent / "_ledger.jsonl"
    try:
        return led.exists() and any(line.strip() for line in led.read_text(encoding="utf-8-sig").splitlines())
    except OSError:
        return False


def _unheard_slots(template: str) -> list[str]:
    try:
        import yaml
        base = yaml.safe_load((Path(__file__).resolve().parents[1] / "references" / "creative" / "baselines.yaml").read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return []
    return list((base.get(template) or {}).get("unheard_risky") or [])


def upgrade_checks(text: str, project=None) -> list[dict]:
    """Checks added by the 2026-11-17 upgrade. Called from main(); check() is unchanged so older callers keep their results."""
    secs = parse_sections(text)
    settings = parse_settings(secs.get("settings", ""))
    style, exclude, lyrics = (secs.get(k, "") for k in ("style", "exclude", "lyrics"))
    brief = _brief_creative(project)
    asked = _user_requests(brief).lower()
    tier_a = settings.get("tier", "").strip().upper() == "A"
    out: list[dict] = []

    def add(level, field, msg, group=QUALITY, rule=None, data=None):
        out.append(_issue(level, field, msg, group, rule, data))

    model = settings.get("model", "").lower()
    if "wild" in model and not wild_asked(asked):
        add("ERROR", "settings", "Model 是 wild 模型，但 brief-creative 的 user_requests 里没有用户要求 wild 的原话，或者原话最后说的是不要、换回。"
                                 "默认走 v6.1；只有用户明确要求才走 wild（v6.1-wild，references/model-routing.md）", "core", rule="CB-22")
    if settings.get("personalize", "").lower() not in ("off", "关"):
        add("WARN", "settings", "Settings 没写 `- Personalize: Off`：生成前回读 My Taste / Personalize 必须是 Off，不点魔杖（ego-operator.md）", rule="CB-23")
    modes = sorted({m.group(1).lower() for m in MODE_WORD_RE.finditer(style)})
    if modes and not _asked_for(asked, modes + ["调式", "转调", "mode", "key change"]):
        add("WARN", "style", f"Style 里写了 {modes}：Style 默认不写调式和转调（本项目约定 D1，2026-11-17），用户要求时才写并把原话抄进 user_requests；"
                             "要做实走 MIDI（references/theory/harmony-midi.md）", rule="CB-24a", data={"modes": modes})
    chords = [m.group(0) for m in CHORD_SEQ_RE.finditer(style) if not FORM_LETTERS_RE.match(m.group(0).strip())]
    if chords:
        add("WARN", "style", f"Style 里有和弦序列或级数（{chords[0]}）：写了也听不到还占字符，级数只写在 brief（creative/theory-pocket.md）", rule="CB-24b")
    if METER_RE.search(style) and not METER_FEEL_RE.search(style):
        add("WARN", "style", "Style 只写了拍号数字：拍号不驱动生成，要配惯用感觉词（waltz、swaying 6/8 feel、12/8 slow blues、shuffle）", rule="CB-24c")
    mix_hits = list(MIX_PARAM_RE.finditer(style))
    if mix_hits:
        add("WARN", "style", f"Style 里有混音参数（{mix_hits[0].group(0)}）：Suno 不执行，删掉（ai-defaults P5）", rule="CB-24d")
    mix_starts = {m.start() for m in mix_hits}
    labels = [m.group(0) for m in COLON_LABEL_RE.finditer(style) if m.start() not in mix_starts]   # every colon label, not only the first
    if labels:
        add("WARN", "style", f"Style 里有冒号标签（{'、'.join(labels[:3])}）：Style 写成自然短语，例如 at 96 BPM in G minor，不写 Key: / BPM: 这类标签（PROMPT-SOP 铁律五）", rule="CB-24e")
    ex_items = [i.strip() for i in re.split(r"[,，;；、\n]", exclude) if i.strip()]
    if any(TONAL_EXCLUDE_RE.match(i) for i in ex_items):
        add("WARN", "exclude", "Exclude 里排除了 tonal / key / melody 这类词：实验里无调性写法让成品只有 0:19–0:48（exclude-catalog.md）", rule="CB-24f")
    template = _template_id(project)
    risky = [p for p in _unheard_slots(template) if p.lower() in style.lower()]
    if risky and not tier_a and not _asked_for(asked, [w for p in risky for w in re.findall(r"[a-z]{4,}", p.lower())[:1]]):
        add("WARN", "style", f"用了 baselines.yaml 里标成“未听过”的高风险槽：{risky[:1]}。B 档默认不抽，除非用户点名或这个模板的 evidence 里已有听过的 take", rule="CB-25")

    if lyrics.strip() and settings.get("instrumental", "off").lower() not in ("on", "yes", "true", "开"):
        tags = [l.strip() for l in lyrics.splitlines() if TAG_RE.match(l)]
        cues = [(_tag_parts(t)[0].lower(), [c.lower() for c in _tag_parts(t)[1]]) for t in tags]
        params = [t for t in tags if MIX_PARAM_RE.search(" ".join(_tag_parts(t)[1]))]
        if params:
            add("WARN", "lyrics", f"段落提示里有混音或参数词，Suno 不执行：{params[:2]}", rule="CB-24g")
        if len(tags) >= 5 and not any(EXIT_CUE_RE.search(" ".join(c)) for _, c in cues):
            add("WARN", "lyrics", "全曲没有一条退场类提示（out、drops、thins、only、stripped）：编制容易从头到尾不变（ai-defaults A1，creative/arrangement-roles.md）", rule="CB-26")
        chorus = [" ".join(c) for n, c in cues if n.startswith(("chorus", "副歌")) and c]
        if len(chorus) >= 2 and len(set(chorus)) == 1:
            add("WARN", "lyrics", "每遍副歌的段落提示完全一样：每遍编制差一项，歌词仍逐字相同（ai-defaults A4）", rule="CB-27")
        doubled = [t for t in tags if len(FEATURE_RE.findall(t)) >= 2]
        if doubled:
            add("WARN", "lyrics", f"同一段写了两个 featured / solo：每段只留一个前景 {doubled[:2]}", rule="CB-28a")
        bigger = [t for t in tags if BIGGER_RE.search(" ".join(_tag_parts(t)[1]))]
        if bigger:
            add("WARN", "lyrics", f"段落提示在写“更大更满”（{bigger[:2]}）：副歌靠抬副歌乐器、应答、音区拉开，标签只写进出（arrangement-roles.md，ai-defaults A3）", rule="CB-28b", data={"tags": bigger[:2]})
        electronic = bool(ELECTRONIC_RE.search(template) or ELECTRONIC_RE.search(style))
        bd = [t for t in tags if BUILD_DROP_RE.match(t)]
        if bd and not electronic:
            add("WARN", "lyrics", f"不是电子类却用了 {bd[:2]}：出了电子这两个标签容易被忽略（structure-tags.md），改写成普通段落名加进出提示", rule="CB-29")

    quick = _workflow(project) == "quick"
    if project and brief:
        m = re.search(r"^## 3 设计区.*", brief, re.M | re.S)
        area = m.group(0) if m else ""
        if not area:
            add("WARN", "brief", "brief-creative.md 没有“3 设计区”（2026-11-17 模板）：音步、四角色、题眼与动机、控制通道都写在那里", rule="CB-30")
        else:
            # quick (sample) mode only requires 3a meters, 3b roles and 3c title line / motif (r3 review 2.4.1)
            labels = ("题眼行", MOTIF_LABEL) if quick else ("控制通道", "曲风身份", "题眼行", MOTIF_LABEL)
            for label in labels:
                mm = re.search(rf"^-\s*{re.escape(label)}\s*[:：](.*)$", area, re.M)
                val = COMMENT_RE.sub("", mm.group(1)) if mm else ""
                val = val.replace("`references/creative/genre-identity/` 里的", "").replace(".md", "").strip(" _`")
                if not val:
                    add("WARN", "brief", f"brief 设计区的“{label}”没填", rule="CB-30")
            rows = [[c.strip() for c in line.strip().strip("|").split("|")]
                    for line in area.splitlines() if re.match(r"^\|\s*(铺底|律动|抬副歌|应答)\s*\|", line)]
            if not rows:
                add("WARN", "brief", "brief 设计区没有四角色表（铺底、律动、抬副歌、应答，各写乐器、哪段进、哪段退）", rule="CB-30")
            else:
                missing_roles = [r for r in ("铺底", "律动", "抬副歌", "应答") if r not in {row[0] for row in rows}]
                if missing_roles:
                    add("WARN", "brief", f"四角色表少了 {missing_roles} 这几行：四个角色各占一行（arrangement-roles.md）", rule="CB-30")
                if any(len(r) < 2 or not r[1] for r in rows):
                    add("WARN", "brief", "brief 设计区的四角色有空着的乐器（铺底、律动、抬副歌、应答各要一件）", rule="CB-30")
                if not any(len(r) >= 3 and r[2] for r in rows) or not any(len(r) >= 4 and r[3] for r in rows):
                    add("WARN", "brief", "四角色表的“哪段进 / 哪段退”没填：至少一件中途进、一件提前退（arrangement-roles.md）", rule="CB-30")
        if not tier_a and not quick and _switch("strategy_cards", project) and not re.search(r"策略卡[^\n]*种子", brief):
            add("WARN", "brief", "brief-creative 里没有策略卡那一行：先跑 sp.py draw，把种子和 K 号写进 2c（A 档、快速试样模式不需要）", rule="CB-31a")
        if not quick and _switch("ledger_compare", project) and _ledger_has_songs(project):
            mm = re.search(r"ledger compare[^\n]*[:：](.*)$", brief, re.M)
            if not mm or not COMMENT_RE.sub("", mm.group(1)).strip():
                add("WARN", "brief", "账本里已有歌，但 brief-creative 2a 没写 sp.py ledger compare 的结果：先跑比较，把相近的歌和相同的轴抄进 2a", rule="CB-31b")
    if not _switch("flow_layer", project):
        return out   # flow_layer off: the lyric lint is not run (2026-11-17 review R1)
    try:
        import lyric_lint
    except ImportError:
        lyric_lint = None
    if lyric_lint is not None and hasattr(lyric_lint, "lint"):
        try:
            out += lyric_lint.lint(text, project)
        except Exception as e:   # the lint is advisory; never let it break the preflight
            add("WARN", "lyrics", f"歌词检查（lyric_lint）出错，已跳过：{e}", rule="CB-48")
    return out

def _decode(raw: bytes) -> str | None:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def _reference_titles(path: Path, genre_arg: str | None) -> tuple[list[str], str]:
    """Song titles that must not reach the prompt: from the project's genre template and its brief section 4."""
    project = next((p for p in Path(path).resolve().parents if (p / "project.json").exists()), None)
    genre_id = genre_arg or ((read_json(project / "project.json", {}) or {}).get("genre_template") if project else None)
    titles: list[str] = []
    note = ""
    if genre_id:
        try:
            titles += [r.get("title", "") for r in (load_genre(genre_id).get("references") or [])]
        except SystemExit as e:
            if genre_arg:
                raise
            note = f"未能读取流派模板: {e}"
    brief = project / "02_brief" / "brief.md" if project else None
    if brief and brief.exists():
        txt = brief.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
        m = re.search(r"^##\s*4\..*?(?=^##\s|\Z)", txt, re.M | re.S)
        for line in (m.group(0).splitlines() if m else []):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if line.startswith("|") and cells and cells[0] not in ("歌名", "") and not set(cells[0]) <= set("-: "):
                titles.append(cells[0])
    titles = list(dict.fromkeys(t for t in titles if t))
    if not titles and not note:
        note = "未检查参考歌名：流派模板和 brief 里都没有写参考歌名"
    return titles, note


# --- 2026-11-21 atomic upgrade P4: the atom layer (scripts/atoms_checks.py) ---------------------------------------------
# Every issue carries an internal rule id (plan appendix C: CB-xx here, LL-xx in lyric_lint). With the switch `atoms` off
# (the default) main() strips the ids and prints exactly what it printed before P4. With it on, atoms_checks adds
# AF01-AF15 and the recipe / matrix checks, then rewrites the old checks by rule id (plan 5.3); INFO lines never count.
def _atoms_on(project) -> bool:
    """The atom layer (atomic upgrade P4) runs only when the switch `atoms` is on for this project (master on, atoms on).
    A broken switches file counts as off here, so a typo can never change the check-input of an ordinary project."""
    if not project:
        return False
    try:
        import creative_switches  # noqa: PLC0415
        return creative_switches.enabled("atoms", project)
    except Exception:  # noqa: BLE001
        return False


def _main_atoms(args, text: str, secs: dict, note: str, project, issues: list[dict]) -> int:
    """check-input with the atom layer on: old checks + atoms_checks.check, then the plan-5.3 downgrades (transform).
    ERROR and WARN lines print as before, INFO lines after them; INFO never counts and never fails, also not with --strict."""
    mod = ctx = None
    try:
        import atoms_checks as mod  # noqa: PLC0415
        ctx = mod.context(project)
        issues = mod.transform(issues + mod.check(text, project, ctx), text, project, ctx)
    except Exception as e:  # noqa: BLE001  the atom layer is advisory; never let it break the preflight
        issues.append(_issue("WARN", "atoms", f"原子层检查出错，已跳过（旧规则照常）：{type(e).__name__}: {e}", "atoms", "AM-99"))
    for i in issues:
        i.pop("_data", None)
    print("字符数:", {k: len(secs.get(k, "")) for k in LIMITS}, "| 上限:", LIMITS)
    if note:
        print("提示:", note)
    shown = [i for i in issues if i["level"] in ("ERROR", "WARN")]
    infos = [i for i in issues if i["level"] == "INFO"]
    for i in shown + infos:
        print(f"[{i['level']:<5}] {i['field']}: {i['message']}")
    errors = [i for i in issues if i["level"] == "ERROR"]
    warns = [i for i in issues if i["level"] == "WARN"]
    quality = [i for i in warns if i.get("group") == QUALITY]
    atomw = [i for i in warns if i.get("group") == "atoms"]
    failed = bool(errors) or (args.strict and bool(quality or atomw))
    print("结果:", "不通过" if failed else "通过", f"（{len(errors)} 错误, {len(warns)} 警告，其中提示词质量 {len(quality)} 条、原子层 {len(atomw)} 条；"
          f"信息 {len(infos)} 条，不计数" + ("，--strict 下算不通过" if args.strict and (quality or atomw) and not errors else "")
          + "）。艺人名检查只是尽力而为，仍需人工通读提示词。")
    loaded = mod is not None and ctx is not None
    files = mod.files_used(ctx) if loaded else {}
    print(mod.files_line(ctx) if loaded else "原子层：没有载入")
    if args.json:
        write_json(Path(args.json), {"issues": issues, "ok": not failed, "strict": bool(args.strict), "atoms": files})
    return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file", help="suno-input.md 路径")
    ap.add_argument("--genre", help="流派模板 id（默认读所在项目的 project.json）")
    ap.add_argument("--json", help="另存 JSON 结果")
    ap.add_argument("--strict", action="store_true", help="提示词质量类警告（quality 组）也算不通过")
    args = ap.parse_args(argv)
    if Path(args.file).is_dir():                      # 给了项目目录：查它的正式卡
        args.file = str(Path(args.file) / "03_suno_inputs" / "suno-input.md")
        if not Path(args.file).exists():
            print(f"这个目录里没有 {args.file}")
            return 2
    text = _decode(Path(args.file).read_bytes())
    if text is None:
        print("[ERROR] 文件不是 UTF-8 / UTF-16 编码（可能是 GBK/ANSI），请另存为 UTF-8")
        return 2
    extra, note = _reference_titles(Path(args.file), args.genre)
    secs = parse_sections(text)
    project = _project_of(Path(args.file))
    issues = check(text, extra) + upgrade_checks(text, project)
    if _atoms_on(project):
        return _main_atoms(args, text, secs, note, project, issues)
    for i in issues:   # internal keys: the output with the atom layer off is exactly what it was before P4
        i.pop("rule", None)
        i.pop("_data", None)
    print("字符数:", {k: len(secs.get(k, "")) for k in LIMITS}, "| 上限:", LIMITS)
    if note:
        print("提示:", note)
    for i in issues:
        print(f"[{i['level']:<5}] {i['field']}: {i['message']}")
    errors = [i for i in issues if i["level"] == "ERROR"]
    quality = [i for i in issues if i.get("group") == QUALITY]
    failed = bool(errors) or (args.strict and bool(quality))
    print("结果:", "不通过" if failed else "通过", f"（{len(errors)} 错误, {len(issues) - len(errors)} 警告，其中提示词质量 {len(quality)} 条"
          + ("，--strict 下算不通过" if args.strict and quality and not errors else "") + "）。艺人名检查只是尽力而为，仍需人工通读提示词。")
    if args.json:
        write_json(Path(args.json), {"issues": issues, "ok": not failed, "strict": bool(args.strict)})
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
