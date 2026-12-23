"""Lyric flow and prosody lint for a Suno input card (upgrade U3–U5, plan 6.2 “歌词自动检查”).

Every finding is a WARN in the "quality" group: the lint never blocks. Rules and their evidence: references/flow/flow-design.md,
references/flow/rhyme-*.md, references/flow/rap-flow.md. Standard library + PyYAML only (no pypinyin): the Chinese
character table is scripts/data/zh_finals_tones.tsv; a character that is not in the table is skipped, not reported.

    python -I lyric_lint.py <suno-input.md> [--project <project dir>]

API (check-input calls this):
    lint(text, project_dir=None) -> list[{"level": "WARN", "field": "lyrics"|"style"|"brief", "message": str, "group": "quality",
                                          "rule": "LL-xx"}]
The "rule" key (plan appendix C 1.2 numbering) is internal; check-input drops it unless the atom layer is on.

Atom mode (atomic upgrade P4, only when the switch `atoms` is on for the project): section kinds and loose sections come
from the section matrix and the recipe (atoms_checks.py), not from the rap / jazz / pop families; LL-08 is reported only
when a uniform-lines atom is used; LL-03, LL-06, LL-12, LL-13c are skipped when the recipe uses the atoms that make them a
design choice; the three meter rows in the brief (LL-19) are not checked. Off: exactly the old behaviour.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from char_budget import BPM_RE, PERF_TAG_RE, SPEAKER_TAG_RE, TAG_RE, parse_sections, parse_settings  # noqa: E402

SKILL_DIR = HERE.parent
CREATIVE_DIR = SKILL_DIR / "references" / "creative"
ZH_TABLE = HERE / "data" / "zh_finals_tones.tsv"
QUALITY = "quality"

CJK_RE = re.compile(r"[一-鿿]")
HANGUL_RE = re.compile(r"[가-힣]")
KANA_RE = re.compile(r"[ぁ-ゖゝ-ゟァ-ヺー-ヿ]")   # kana without the middle dot U+30FB (r3 review)
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’]*")
PAREN_RE = re.compile(r"[\(（][^\)）]*[\)）]")
SEG_SPLIT_RE = re.compile(r"[\s　,，。.、!！?？;；:：…~～·]+")
RAW_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)

WIDE_ZHE = {"江阳", "中东", "言前", "人辰"}
# context words whose reading the table's first reading gets wrong at a line end (bq1998 verify_zh.py OVERRIDE, MIT; extended)
ZH_OVERRIDE = {"的": ("e", 5), "了": ("e", 5), "着": ("e", 5), "们": ("en", 5), "得": ("e", 5), "么": ("e", 5),
               "吗": ("a", 5), "呢": ("e", 5), "吧": ("a", 5), "啊": ("a", 5), "呀": ("a", 5), "啦": ("a", 5),
               "不": ("u", 4), "还": ("ai", 2), "曾": ("eng", 2), "为": ("ei", 2), "舍": ("e", 3), "说": ("uo", 1),
               "那": ("a", 4), "这": ("e", 4), "血": ("ve", 4), "差": ("a", 4), "过": ("uo", 4)}
ZH_FUNCTION_END = set("了的呢吗啊啦吧着得嘛呀么哦哟呗喽")
ZH_POLYPHONE = set("长重还背圈朝行乐调差便种降难间将假散数曾传转角觉薄露塞似冲系省藏宿恶弹量处")
ZH_EMOTION = ("孤独", "寂寞", "难过", "伤心", "悲伤", "忧伤", "心痛", "心碎", "痛苦", "快乐", "幸福", "温柔", "迷茫",
              "绝望", "失落", "委屈", "无助", "空虚", "落寞", "惆怅", "哀伤", "甜蜜", "美好", "开心")
ZH_FILLER_RE = re.compile(r"(啦啦|哦哦|啊啊|嘿嘿|呜呜|哒哒|嗯嗯|喔喔|噢噢)|^[啊哦啦嘿喔呀诶噢呜嗯哎，,。！!\s　]+$")
STAGE_PAREN_RE = re.compile(r"[\(（]\s*(气声|小声|轻声|哭腔|耳语|叹气|笑|低语|大声|喊|whisper(?:ed|ing)?|spoken|softly|breathy|laughs?|laughing|sighs?|shout(?:ed|ing)?)\s*[\)）]", re.I)
DASH_SLASH_RE = re.compile(r"—|–|/|／")
HYPHEN_STRETCH_RE = re.compile(r"[一-鿿가-힣ぁ-ヿ]-+[一-鿿가-힣ぁ-ヿ]|([aeiouy])-+\1", re.I)
STYLE_HYPE_RE = re.compile(r"\b(catchy|anthemic|sing-?along|soaring)\b", re.I)

# Korean
KO_DOUBLE = {3, 5, 6, 9, 10, 11, 12, 13, 14, 15, 18}          # 겹받침 jongseong indices
KO_REP = {1: "ㄱ", 2: "ㄱ", 3: "ㄱ", 9: "ㄱ", 24: "ㄱ", 4: "ㄴ", 5: "ㄴ", 6: "ㄴ", 7: "ㄷ", 19: "ㄷ", 20: "ㄷ", 22: "ㄷ",
          23: "ㄷ", 25: "ㄷ", 27: "ㄷ", 8: "ㄹ", 11: "ㄹ", 12: "ㄹ", 13: "ㄹ", 15: "ㄹ", 10: "ㅁ", 16: "ㅁ", 14: "ㅂ",
          17: "ㅂ", 18: "ㅂ", 26: "ㅂ", 21: "ㅇ"}
KO_STOP = {"ㄱ", "ㄷ", "ㅂ"}
KO_ENDINGS = set("요다어아지네야해까고게서죠래데은는을를이가에도만와과의로니나")
# Japanese
JA_SMALL = set("ぁぃぅぇぉゃゅょゎァィゥェォャュョヮ")
JA_KANA_LINE_RE = re.compile(r"^[ぁ-ヿ\s　、。！？!?,.・ー…]+$")
# English: high-frequency Suno/AI lyric words are read from cliche-en.txt (clusters named suno-*)

SECTION_KINDS = (("pre", re.compile(r"^pre-?\s?chorus", re.I)), ("post", re.compile(r"^post-?\s?chorus", re.I)),
                 ("chorus", re.compile(r"^(final\s+|last\s+)?(chorus|hook|refrain|副歌)", re.I)),
                 ("verse", re.compile(r"^(rap\s+)?(verse|主歌)", re.I)), ("bridge", re.compile(r"^(bridge|桥段)", re.I)),
                 ("outro", re.compile(r"^outro", re.I)), ("intro", re.compile(r"^intro", re.I)))
LOOSE_TAG_RE = re.compile(r"\brap\b|spoken|talk|说唱|念白", re.I)
RAP_GENRE_RE = re.compile(r"\brap\b|-rap\b|rap-|hip[- ]?hop|\btrap\b|-trap\b|trap-|\bdrill\b|boom[- ]?bap", re.I)
JAZZ_GENRE_RE = re.compile(r"jazz|swing|scat|bossa", re.I)

_ZH_CACHE: dict[str, tuple[str, int, str]] | None = None


def zh_table() -> dict[str, tuple[str, int, str]]:
    """char -> (final, tone, 辙) from the TSV. Empty when the file is missing."""
    global _ZH_CACHE
    if _ZH_CACHE is None:
        _ZH_CACHE = {}
        if ZH_TABLE.exists():
            for line in ZH_TABLE.read_text(encoding="utf-8").splitlines():
                if not line or line.startswith("#"):
                    continue
                p = line.split("\t")
                if len(p) >= 5:
                    _ZH_CACHE[p[0]] = (p[2], int(p[3]), p[4])
    return _ZH_CACHE


def zh_info(ch: str, prev: str = "") -> tuple[str, int, str] | None:
    """(final, tone, 辙) of one character in a line-end context, or None when unknown."""
    tab = zh_table()
    if ch == "了" and prev and prev in "不得":
        return ("iao", 3, "遥条")
    if ch == "着" and prev and prev in "不睡找":
        return ("ao", 2, "遥条")
    if ch in ZH_OVERRIDE:
        fin, tone = ZH_OVERRIDE[ch]
        base = tab.get(ch)
        return (fin, tone, base[2] if base and base[0] == fin else _zhe_of(fin))
    return tab.get(ch)


def _zhe_of(fin: str) -> str:
    for c, (f, _t, z) in zh_table().items():
        if f == fin:
            return z
    return ""


# ---------- parsing ----------
class Section:
    def __init__(self, tag: str):
        self.tag = tag
        inner = tag.strip()[1:-1].strip()
        self.head = re.split(r"\s[-–—]\s*", inner, maxsplit=1)[0].strip()
        self.key = re.sub(r"\s+", "", self.head)
        self.kind = next((k for k, rx in SECTION_KINDS if rx.match(self.head)), "other")
        self.loose_tag = bool(LOOSE_TAG_RE.search(inner))
        self.loose = False          # set in lint(): uneven line lengths are the design here
        self.lines: list[str] = []

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def split_sections(lyrics: str) -> list[Section]:
    secs: list[Section] = []
    cur: Section | None = None
    for raw in lyrics.splitlines():
        s = raw.strip()
        if not s:
            continue
        if TAG_RE.match(s):
            if SPEAKER_TAG_RE.match(s) or PERF_TAG_RE.match(s):
                continue
            cur = Section(s)
            secs.append(cur)
            continue
        if cur is None:
            cur = Section("[Verse]")
            secs.append(cur)
        cur.lines.append(s)
    return [x for x in secs if x.lines]


VI_RE = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)


def line_lang(line: str) -> str | None:
    t = PAREN_RE.sub(" ", line)
    if VI_RE.search(t):
        return "vi"   # no Vietnamese rules yet (references/flow/rhyme-vi.md): detected so it is not linted as English
    if HANGUL_RE.search(t):
        return "ko"
    if KANA_RE.search(t):
        return "ja"
    if CJK_RE.search(t):
        return "zh"
    if LATIN_WORD_RE.search(t):
        return "en"
    return None


def hanzi(line: str) -> str:
    return "".join(CJK_RE.findall(PAREN_RE.sub(" ", line)))


def _style_bpm(style: str, project_dir: Path | None) -> int | None:
    m = BPM_RE.search(style or "")
    if m:
        return int(next(g for g in m.groups() if g))
    pj = _project_json(project_dir)
    try:
        return int(pj.get("bpm")) if pj.get("bpm") else None
    except (TypeError, ValueError):
        return None


def _project_json(project_dir: Path | None) -> dict:
    if not project_dir:
        return {}
    p = Path(project_dir) / "project.json"
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def genre_family(style: str, project_dir: Path | None) -> str:
    """rap / jazz / pop (pop also covers folk and ballads; unknown -> pop)."""
    g = str(_project_json(project_dir).get("genre_template") or "")
    src = g if g else ""
    if RAP_GENRE_RE.search(src) or (not src and RAP_GENRE_RE.search(style or "")):
        return "rap"
    if JAZZ_GENRE_RE.search(src) or (not src and JAZZ_GENRE_RE.search(style or "")):
        return "jazz"
    if src and RAP_GENRE_RE.search(style or ""):
        return "rap"
    return "pop"


def _loose(sec: Section, family: str) -> bool:
    """Sections where uneven line lengths are the design (rap, spoken, jazz verses)."""
    if sec.loose_tag:
        return True
    return family in ("rap", "jazz") and sec.kind in ("verse", "bridge", "other")


def _long_positions(secs: list[Section]) -> list[tuple[Section, str]]:
    """Line ends that are usually held: every chorus line and the last line of each section (repeated text once)."""
    out, seen = [], set()
    for s in secs:
        idx = range(len(s.lines)) if s.kind in ("chorus", "post") else [len(s.lines) - 1]
        for i in idx:
            ln = s.lines[i]
            if ln not in seen:
                seen.add(ln)
                out.append((s, ln))
    return out


def _unique_sections(secs: list[Section]) -> list[Section]:
    out, seen = [], set()
    for s in secs:
        if s.text not in seen:
            seen.add(s.text)
            out.append(s)
    return out


def _fmt(items, n=3) -> str:
    items = list(items)
    more = f" 等 {len(items)} 处" if len(items) > n else ""
    return "、".join(items[:n]) + more


# ---------- Chinese ----------
def _zh_end(line: str) -> tuple[str, str] | None:
    hz = hanzi(line)
    if not hz:
        return None
    t = PAREN_RE.sub(" ", line).rstrip(" \t　,，。.、!！?？;；:：…~～\"'“”’")
    if not t or not CJK_RE.match(t[-1]):
        return None
    return hz[-1], (hz[-2] if len(hz) > 1 else "")


def _uses(am, name: str) -> bool:
    """Atom mode: does the recipe use an atom of this af-rules.yaml set?"""
    return bool(am) and bool((am.get("uses") or {}).get(name))


def _lint_zh(secs, family, raw, tier_a, creative, add, am=None):
    uniq = _unique_sections(secs)
    uniq_lines = list(dict.fromkeys(l for s in secs for l in s.lines if line_lang(l) == "zh"))
    # 1. 辙 per section, wide-only fingerprint
    dom = []
    for s in uniq:
        zs = []
        for l in s.lines:
            e = _zh_end(l)
            info = zh_info(*e) if e else None
            if info and info[1] != 5:
                zs.append(info[2])
        if len(zs) >= 2:
            z, n = Counter(zs).most_common(1)[0]
            if n >= 2:
                dom.append((s.key, z))
    if creative and not tier_a:
        if len(dom) >= 2 and all(z in WIDE_ZHE for _, z in dom) and "一韵到底=有意" not in raw and not _uses(am, "monorhyme"):
            add(f"全曲每段的主辙都在四个最宽的辙里（{_fmt(f'{k}={z}' for k, z in dom)}）：这是模型的指纹。至少一段换到较窄的辙，或写明 一韵到底=有意（rhyme-zh.md 第 2 节）", rule="LL-03")
        if not re.search(r"<!--\s*辙\s*[:：]", raw):
            add("中文卡没有 <!-- 辙: ... --> 标注：按 lyric-craft.md 第 6.5 节逐段写出用的辙", rule="LL-04")
    # 2. function word at line end
    fn = [l for l in uniq_lines if (e := _zh_end(l)) and e[0] in ZH_FUNCTION_END
          and not (e[0] == "了" and e[1] and e[1] in "不得") and not (e[0] == "着" and e[1] and e[1] in "不睡找")]
    if fn:
        add(f"{len(fn)} 行的韵脚是虚词（了、的、呢、吗、啊、吧……），唱出来没有落点：{_fmt(fn)}（行尾落在实词上）", rule="LL-05")
    # 3. same rhyme character 3+ times (identical lines folded; a chorus counts each of its rhyme chars once: the title may repeat there)
    ends: Counter = Counter()
    for s in uniq:
        es = [e[0] for l in s.lines if line_lang(l) == "zh" and (e := _zh_end(l))]
        ends.update(set(es) if s.kind in ("chorus", "post") else es)
    rep = [f"{c}×{n}" for c, n in ends.items() if n >= 3]
    if rep and not _uses(am, "repetition"):
        add(f"同一个韵字押了三次以上（重复的行只算一次）：{_fmt(rep)}。换字，标题字除外的话写明理由", rule="LL-06")
    # 4. 3+3 at line end, 5. tone 3 on held line ends
    t33 = []
    for l in uniq_lines:
        hz = hanzi(l)
        if len(hz) >= 2 and _zh_end(l):
            a, b = zh_info(hz[-2], hz[-3] if len(hz) > 2 else ""), zh_info(hz[-1], hz[-2])
            if a and b and a[1] == 3 and b[1] == 3:
                t33.append(l)
    if t33:
        add(f"{len(t33)} 行行尾连着两个上声（3+3，前一个会变成阳平，行尾听着拐）：{_fmt(t33)}", rule="LL-07")
    held = []
    for s, l in _long_positions(secs):
        e = _zh_end(l) if line_lang(l) == "zh" else None
        info = zh_info(*e) if e else None
        if info and info[1] == 3:
            held.append(f"{l}（{e[0]}）")
    if held:
        add(f"上声字落在句尾长音位（副歌各行、各段末行）：{_fmt(held)}。上声拖长会唱成降升的拐弯或被唱成别的调，换成平声字", rule="LL-07")
    # polyphone at line end
    poly = [f"{l}（{e[0]}）" for l in uniq_lines if (e := _zh_end(l)) and e[0] in ZH_POLYPHONE]
    if poly:
        add(f"韵脚上有多音字，可能唱错也可能押错：{_fmt(poly)}。先改词绕开（pronunciation-zh.md）", rule="LL-07")
    # 6. adjacent lines differ by more than 2 (pop / folk sections)
    adj = []
    for s in uniq:
        if s.loose:
            continue
        ns = [len(hanzi(l)) for l in s.lines if line_lang(l) == "zh"]
        for i in range(len(ns) - 1):
            if abs(ns[i] - ns[i + 1]) > 2:
                adj.append(f"{s.key} 第{i + 1}–{i + 2}行 {ns[i]}/{ns[i + 1]} 字")
    if adj and (am is None or _uses(am, "uniform_lines")):
        add(f"相邻两行字数差超过 2（流行、民谣的段内要规整）：{_fmt(adj)}。有意的垛句在 flow 表里标出来", rule="LL-08")
    # 7. verse / chorus length band identical
    vl = [len(hanzi(l)) for s in uniq if s.kind == "verse" for l in s.lines if line_lang(l) == "zh"]
    cl = [len(hanzi(l)) for s in uniq if s.kind == "chorus" for l in s.lines if line_lang(l) == "zh"]
    if vl and cl and (min(vl), max(vl)) == (min(cl), max(cl)):
        if am is not None:
            add(f"主歌和副歌的行长带一样（都是 {min(vl)}–{max(vl)} 字）：两种段落是同一种节奏，是有意的吗？不是就让副歌换一种句长或重音密度", rule="LL-09")
        else:
            add(f"主歌和副歌的行长带完全一样（都是 {min(vl)}–{max(vl)} 字）：主副歌是同一种音步。副歌写短，或把重音写密（flow-design.md 第 1 节）", rule="LL-09")
    # 8. whole-song segment range
    segs = [len(hanzi(p)) for l in uniq_lines for p in SEG_SPLIT_RE.split(PAREN_RE.sub(" ", l)) if hanzi(p)]
    if am is not None:
        if len(uniq_lines) >= 6 and segs:     # numbers only (the atom layer makes this an INFO line)
            add(f"全曲句段长度 {min(segs)}–{max(segs)} 字，极差 {max(segs) - min(segs)}", rule="LL-10")
    elif family != "rap" and len(uniq_lines) >= 6 and segs and max(segs) - min(segs) < 8:
        add(f"全曲句段长度极差只有 {max(segs) - min(segs)}（{min(segs)}–{max(segs)} 字，按标点和空格切）：句长太匀。让短句和长句同在一首里（极差 ≥8）", rule="LL-10")
    # 9. 的 density, emotion adjectives
    body = "".join(hanzi(l) for l in uniq_lines)
    if len(body) >= 50:
        de = body.count("的") * 100 / len(body)
        if de > 8:
            add(f"每百字有 {de:.1f} 个“的”（上限 8）：定语链太长，拆掉几层", rule="LL-11")
        emo = sum(body.count(w) for w in ZH_EMOTION)
        if emo * 100 / len(body) > 2:
            add(f"情绪形容词每百字 {emo * 100 / len(body):.1f} 个（上限 2）：划掉它们句子还站得住吗？换成动作或物件", rule="LL-11")
    # 10. repeated rhyme pairs across sections
    pairs: dict[frozenset, set] = {}
    for s in uniq:
        es = [(_zh_end(l), l) for l in s.lines]
        # adjacent lines (AABB) and every other line (ABCB / ABAB, the most common Mandarin pattern)
        for (a, _), (b, _) in list(zip(es, es[1:])) + list(zip(es, es[2:])):
            if a and b and a[0] != b[0]:
                ia, ib = zh_info(*a), zh_info(*b)
                if ia and ib and ia[1] != 5 and ib[1] != 5 and ia[2] == ib[2]:
                    pairs.setdefault(frozenset((a[0], b[0])), set()).add(s.key)
    dup = ["/".join(sorted(p)) for p, ks in pairs.items() if len(ks) >= 2]
    if dup and not _uses(am, "repetition"):
        add(f"同一对韵脚在两段以上重复出现：{_fmt(dup)}。把韵脚竖着抄一列，重复的对换掉一组", rule="LL-12")


# ---------- Korean ----------
def _jong(ch: str) -> int:
    return (ord(ch) - 0xAC00) % 28 if HANGUL_RE.match(ch) else -1


def _lint_ko(secs, family, bpm, add, am=None):
    uniq = _unique_sections(secs)
    ko_lines = lambda s: [l for l in s.lines if line_lang(l) == "ko"]  # noqa: E731
    blocks = lambda l: HANGUL_RE.findall(PAREN_RE.sub(" ", l))  # noqa: E731
    long_l = [f"{l}（{len(blocks(l))}）" for s in uniq for l in ko_lines(s) if len(blocks(l)) > 16]
    if long_l:
        add(f"{len(long_l)} 行韩文超过 16 个字块，容易赶拍：{_fmt(long_l)}（括号里是字块数）", rule="LL-13")
    stop = []
    for s, l in _long_positions(secs):
        b = blocks(l)
        if b and line_lang(l) == "ko":
            j = _jong(b[-1])
            if j in KO_DOUBLE or KO_REP.get(j) in KO_STOP:
                stop.append(f"{l}（{b[-1]}）")
    if stop:
        add(f"长音位的行尾字块收在塞音或겹받침上（ㄱ ㄷ ㅂ 拖不住）：{_fmt(stop)}。换开音节，或 ㄴ ㅁ ㅇ ㄹ 收尾", rule="LL-13")
    cheap = []
    for s in uniq:
        ends = [blocks(l)[-1] for l in ko_lines(s) if blocks(l)]
        if len(ends) >= 3:
            e, n = Counter(ends).most_common(1)[0]
            if e in KO_ENDINGS and n * 2 > len(ends):
                cheap.append(f"{s.key}：{n}/{len(ends)} 行收在「{e}」")
    if cheap and not _uses(am, "trot"):
        add(f"同一个语尾或助词收了一段里一半以上的行，是只押语法的廉价韵：{_fmt(cheap)}。把韵挪到词干上（rhyme-ko.md）", rule="LL-13c")
    fast = (bpm or 0) >= 120
    dbl = []
    for s in uniq:
        if fast or s.loose_tag or family == "rap" or (am is not None and s.loose):
            for l in ko_lines(s):
                hit = [c for c in blocks(l) if _jong(c) in KO_DOUBLE]
                if hit:
                    dbl.append(f"{l}（{''.join(hit)}）")
    if dbl:
        add(f"快段里有겹받침字块，咬字容易糊：{_fmt(dbl)}", rule="LL-13")


# ---------- Japanese ----------
def morae(line: str) -> int:
    # ー っ ん are kana here and count one each; the middle dot ・ and (semi-)voicing marks are not morae
    return sum(1 for c in line if KANA_RE.match(c) and c not in JA_SMALL and c not in "・゛゜゙゚")


def _lint_ja(secs, add):
    uniq = _unique_sections(secs)
    kanji_lines = 0
    chains, held = [], []
    for s in uniq:
        counts = []
        for l in s.lines:
            if line_lang(l) != "ja":
                continue
            t = PAREN_RE.sub(" ", l).strip()
            if JA_KANA_LINE_RE.match(t):
                phrases = [morae(p) for p in re.split(r"[\s　、。]+", t) if p]
                counts.extend(phrases if len(phrases) > 1 else [morae(t)])
            else:
                kanji_lines += 1
                counts.append(None)
        seq = ",".join("x" if c is None else str(c) for c in counts)
        if re.search(r"(^|,)7,5,7,5(,|$)|(^|,)5,7,5(,|$)", seq):
            chains.append(f"{s.key}（{seq}）")
    for s, l in _long_positions(secs):
        t = PAREN_RE.sub(" ", l).rstrip(" 　、。！？!?…")
        if line_lang(l) == "ja" and t and t[-1] in "んンっッ":
            held.append(l)
    if chains:
        add(f"音拍数排成了七五调或 5-7-5：{_fmt(chains)}。是有意的写进 flow 表，不是就改一行的拍数（rhyme-ja.md）", rule="LL-14")
    if held:
        add(f"长音位的行尾落在 ん 或 っ 上，拖不住：{_fmt(held)}", rule="LL-14")
    if kanji_lines:
        add(f"{kanji_lines} 行含汉字，音拍没数（读音要人判）：写卡时按假名读音自己数一遍", rule="LL-14")


# ---------- English ----------
def en_syllables(line: str) -> int:
    """Rough count, ported from Heisreason/rhymewright services/sunoFormat.ts countSyllables (MIT, (c) 2026 Heisreason)."""
    words = [w for w in re.split(r"[\s-]+", re.sub(r"[^a-z'\s-]", " ", line.lower())) if w]
    total = 0
    for raw in words:
        w = raw.replace("'", "")
        if not w:
            continue
        if len(w) <= 3:
            total += 1
            continue
        groups = len(re.findall(r"[aeiouy]+", w))
        if re.search(r"[^aeiou]e$", w) and not re.search(r"[^aeiou]le$", w):
            groups -= 1
        elif re.search(r"[^aeiou](?:es|ed)$", w) and not re.search(r"(?:ted|ded|ses|zes|ces|ges|shes|ches|xes|[^aeiou]les|[^aeiou]led)$", w):
            groups -= 1
        total += max(1, groups)
    return total


def _lint_en(secs, add):
    uniq = _unique_sections(secs)
    pairs = []
    for s in uniq:
        ls = [PAREN_RE.sub(" ", l) for l in s.lines if line_lang(l) == "en"]
        for i in range(0, len(ls) - 1, 2):
            a, b = en_syllables(ls[i]), en_syllables(ls[i + 1])
            if abs(a - b) >= 4:
                pairs.append(f"{s.key} 第{i + 1}–{i + 2}行 {a}/{b}")
    if pairs:
        add(f"配对的两行音节数差 ≥4（估计值），唱不进同一条旋律：{_fmt(pairs)}。数重音再核一遍", rule="LL-15")
    caps = [l for s in uniq for l in s.lines if line_lang(l) == "en" and len(re.sub(r"[^A-Za-z]", "", l)) >= 4 and l.upper() == l]
    if len(caps) > 1:
        add(f"{len(caps)} 行全大写：全大写偏向喊，只留一行", rule="LL-15")


# ---------- clichés (C14 freshness) ----------
def load_cliches(lang: str) -> list[tuple[str, list[str]]]:
    p = CREATIVE_DIR / f"cliche-{lang}.txt"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "\t" not in line:
            continue
        name, words = line.split("\t", 1)
        out.append((name.strip(), [w.strip() for w in words.split("|") if w.strip()]))
    return out


def _norm_cjk(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"[\W_]+", "", s)


def _cliche_hits(lines: list[str], lang: str) -> tuple[set[str], set[str], list[str]]:
    """(content clusters hit, suno-* clusters hit, whole lines that equal an entry)."""
    clusters = load_cliches(lang)
    hit, suno, whole = set(), set(), []
    for l in lines:
        body = PAREN_RE.sub(" ", l)
        for name, words in clusters:
            for w in words:
                if lang == "en":
                    rx = r"(?<![a-z'])" + r"\s+".join(re.escape(x) for x in w.lower().replace("’", "'").split()) + r"(?![a-z'])"
                    ok = re.search(rx, body.lower().replace("’", "'")) is not None
                    same = ok and re.sub(r"[^a-z' ]", "", body.lower().replace("’", "'")).split() == w.lower().replace("’", "'").split()
                else:
                    nb, nw = _norm_cjk(body), _norm_cjk(w)
                    ok = bool(nw) and nw in nb
                    same = ok and nb == nw
                if ok:
                    (suno if name.startswith("suno-") else hit).add(name)
                    if same:
                        whole.append(l)
                    break
    return hit, suno, whole


# ---------- brief and flow table ----------
BRIEF_ROWS = ("主歌音步", "副歌音步", "桥段打破")


def _lint_brief(project_dir: Path, add_b, check_draw: bool = True) -> None:
    p = Path(project_dir) / "02_brief" / "brief-creative.md"
    if not p.exists():
        return
    text = p.read_text(encoding="utf-8-sig")
    vals = {}
    for k in BRIEF_ROWS:
        m = re.search(rf"^\s*[-*]\s*{k}\s*[：:](.*)$", text, re.M)
        v = (m.group(1).strip() if m else "")
        v = re.sub(r"<!--.*?-->", "", v).strip()
        vals[k] = v if v and not re.fullmatch(r"[_＿\-—…\s]*", v) else ""
    empty = [k for k, v in vals.items() if not v]
    if empty:
        add_b(f"brief 设计区的音步没填：{'、'.join(empty)}（brief-creative.md「3a 音步」，写法见 flow/flow-design.md 第 2 节）", rule="LL-19a")
    elif len({re.sub(r'\s+', '', v) for v in vals.values()}) < 3:
        add_b("brief 设计区的三个音步有两个写得一样：主歌、副歌、桥段要三个不同的音步，一样就不生成", rule="LL-19b")
    m = re.search(r"策略卡[^\n]*?种子\s*([^\s→]*)\s*→\s*(K\s*\d+)?", text)
    if check_draw and m and (not re.search(r"\d", m.group(1) or "") or not m.group(2)):
        add_b("brief-creative 里没写策略卡的种子和卡号：先跑 sp.py draw，把种子和 K 号写进 2c", rule="LL-19c")


def _lint_flow_table(raw: str, secs: list[Section], add) -> None:
    rows = re.findall(r"<!--\s*flow\s*[:：]\s*([^|\n]+?)\s*\|", raw)
    keys = {re.sub(r"\s+", "", r) for r in rows}   # same normalisation as Section.key: "Verse 1" == "Verse1"
    if "段" in keys:
        keys.discard("段")
    sung = list(dict.fromkeys(s.key for s in secs))
    if not keys:
        add("卡里没有 flow 设计表：在 ## Lyrics 开头按 flow/flow-design.md 第 2 节每段写一行 <!-- flow: 段 | 行数 | ... -->", rule="LL-20")
        return
    miss = [k for k in sung if k not in keys]
    if miss:
        add(f"flow 设计表缺这些段：{_fmt(miss, 5)}", rule="LL-20")


# ---------- entry ----------
def lint(text: str, project_dir: Path | None = None) -> list[dict]:
    issues: list[dict] = []

    def add(msg, field="lyrics", rule=None):
        i = {"level": "WARN", "field": field, "message": msg, "group": QUALITY}
        if rule:
            i["rule"] = rule
        issues.append(i)

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    secs_md = parse_sections(text)
    settings = parse_settings(secs_md.get("settings", ""))
    style, lyrics = secs_md.get("style", ""), secs_md.get("lyrics", "")
    raw_lyrics = ""
    m = re.search(r"^##[ \t]+lyrics[ \t]*$(.*?)(?=^##[ \t]+|\Z)", text, re.M | re.S | re.I)
    if m:
        raw_lyrics = m.group(1)
    tier_a = settings.get("tier", "").strip().upper().startswith("A")
    try:
        import creative_switches as cs  # noqa: PLC0415

        creative = cs.master_on(project_dir)
        fresh = cs.enabled("freshness_warnings", project_dir)
        cards = cs.enabled("strategy_cards", project_dir)
    except Exception:  # noqa: BLE001
        creative = fresh = cards = False
    am = _atom_view(project_dir)   # None unless the atom layer is on for this project (P4)
    quick = False   # sp.py new --quick: sample mode, no draw seed and no flow table required (r3 review 2.4.1)
    if project_dir:
        try:
            quick = str((json.loads((Path(project_dir) / "project.json").read_text(encoding="utf-8-sig")) or {}).get("workflow") or "").lower() == "quick"
        except (OSError, ValueError):
            quick = False
    if STYLE_HYPE_RE.search(style):
        add(f"Style 里有 {', '.join(sorted({x.lower() for x in STYLE_HYPE_RE.findall(style)}))}：这些词换不来能哼的旋律，只会触发默认唱法；可唱性写在歌词上（lyric-craft.md 第 3.6 节）", "style", "LL-16")
    if project_dir and creative and not tier_a and am is None:   # atom mode: the matrix replaces the meter rows (LL-19)
        _lint_brief(Path(project_dir), lambda msg, rule=None: add(msg, "brief", rule), cards and not quick)
    instrumental = settings.get("instrumental", "off").lower() in ("on", "yes", "true", "开")
    secs = split_sections(lyrics)
    if instrumental or not secs:
        return issues
    if am is not None:
        _atom_sections(secs, am)                      # LL-01 / LL-02 from the matrix and the recipe
        family = "atoms"                              # no rap / jazz / pop loosening in atom mode
    else:
        family = genre_family(style, project_dir)
        for s in secs:
            s.loose = _loose(s, family)
    bpm = _style_bpm(style, project_dir)
    all_lines = [l for s in secs for l in s.lines]
    langs = Counter(x for x in (line_lang(l) for l in all_lines) if x)
    lang = langs.most_common(1)[0][0] if langs else None

    # general singability (U4)
    stage = [l for l in dict.fromkeys(all_lines) if STAGE_PAREN_RE.search(l)]
    if stage:
        add(f"括号里写了舞台指示，会被唱出来：{_fmt(stage)}。唱法写进段落标签", rule="LL-17")
    filler = [l for l in dict.fromkeys(all_lines) if ZH_FILLER_RE.search(PAREN_RE.sub(" ", l))]
    if filler:
        add(f"用啦、哦、啊、嘿填拍：{_fmt(filler)}。曲风固有的衬词写明理由，否则换成实词", rule="LL-17")
    ds = [l for l in dict.fromkeys(all_lines) if DASH_SLASH_RE.search(l)]
    if ds:
        add(f"歌词里有破折号或斜杠：{_fmt(ds)}。断句用换行、逗号、句号", rule="LL-17")
    stretch = sum(len(HYPHEN_STRETCH_RE.findall(l)) for l in dict.fromkeys(all_lines))
    if stretch > 3:
        add(f"连字符拉长用了 {stretch} 处（每首 1–3 处，每次结果不同）", rule="LL-17")
    if bpm and bpm < 80:
        cap = 8 if family == "rap" else 4
        over = [f"{s.key}（{len(s.lines)} 行）" for s in _unique_sections(secs)
                if s.kind == "verse" and len(s.lines) > (8 if (family == "rap" or s.loose_tag or (am is not None and s.loose)) else cap)]
        if over and am is not None:
            add(f"{bpm} BPM 低于 80，主歌行数超过社区说的上限（规整段 4 行、错落段 8 行）：{_fmt(over)}", rule="LL-18")
        elif over:
            add(f"{bpm} BPM 低于 80，主歌行数超过上限（流行 4 行、说唱 8 行，社区说法）：{_fmt(over)}。慢歌主歌长了会被抢拍或丢行", rule="LL-18")

    if lang == "zh":
        _lint_zh(secs, family, raw_lyrics, tier_a, creative, add, am)
    elif lang == "ko":
        _lint_ko(secs, family, bpm, add, am)
    elif lang == "ja":
        _lint_ja(secs, add)
    elif lang == "en":
        _lint_en(secs, add)

    if lang in ("zh", "ko", "en"):
        uniq_lines = list(dict.fromkeys(all_lines))
        hit, suno, whole = _cliche_hits(uniq_lines, lang)
        if lang == "en" and len(suno) >= 3:
            add(f"歌词里有 {len(suno)} 簇 Suno/AI 高频词（{_fmt(sorted(x[5:] for x in suno), 5)}）：换成这首歌场景里真有的东西", rule="LL-21")
        if fresh and not tier_a:
            if whole:
                add(f"{len(whole)} 行整行就是陈词：{_fmt(whole)}（cliche-{lang}.txt）", rule="LL-21")
            dens = len(hit) / max(1, len(uniq_lines))
            if len(hit) >= 3 or dens > 0.1:
                add(f"新鲜度：命中 {len(hit)} 簇陈词（{_fmt(sorted(hit), 5)}），簇数/去重行数 = {dens:.2f}（cliche-{lang}.txt，阈值是待校准的假设）", rule="LL-21")
    if creative and not tier_a and not quick:
        _lint_flow_table(raw_lyrics, secs, add)
    return issues


# ---------- atom mode (P4) ----------
def _atom_view(project_dir):
    """What the atom layer says about this song's sections, or None when the switch `atoms` is off for the project.
    A broken atom layer falls back to the old behaviour here; check-input reports the problem itself."""
    if not project_dir:
        return None
    try:
        import creative_switches as cs  # noqa: PLC0415

        if not cs.enabled("atoms", project_dir):
            return None
        import atoms_checks  # noqa: PLC0415

        return atoms_checks.lyric_view(atoms_checks.context(project_dir))
    except Exception:  # noqa: BLE001
        return None


def _atom_sections(secs: list[Section], am: dict) -> None:
    """LL-01 / LL-02 in atom mode: each section's kind and looseness from the matrix row it lines up with."""
    import atoms_checks  # noqa: PLC0415

    for s, (kind, loose) in zip(secs, atoms_checks.section_roles(am, [s.head for s in secs])):
        s.kind = kind
        s.loose = s.loose_tag or loose


def _atom_transform(issues: list[dict], text: str, project_dir):
    """Atom mode for `sp.py lint-lyrics`: the same downgrades as check-input. None when the layer is off."""
    if not project_dir:
        return None
    try:
        import creative_switches as cs  # noqa: PLC0415

        if not cs.enabled("atoms", project_dir):
            return None
        import atoms_checks  # noqa: PLC0415

        return atoms_checks.transform(issues, text, project_dir, atoms_checks.context(project_dir))
    except Exception:  # noqa: BLE001
        return None


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="歌词 flow / 韵 / 可唱性检查（只出 WARN）")
    ap.add_argument("card", help="03_suno_inputs/suno-input.md")
    ap.add_argument("--project", default=None, help="项目目录（读 project.json 和 02_brief/brief-creative.md）")
    a = ap.parse_args(argv)
    p = Path(a.card)
    if not p.exists():
        print(f"找不到文件：{p}")
        return 2
    proj = Path(a.project) if a.project else (p.parent.parent if (p.parent.parent / "project.json").exists() else None)
    text = p.read_text(encoding="utf-8-sig")
    issues = lint(text, proj)
    atom = _atom_transform(issues, text, proj)
    if atom is not None:
        warns = [i for i in atom if i["level"] == "WARN"]
        infos = [i for i in atom if i["level"] == "INFO"]
        for i in warns + infos:
            print(f"[{i['level']}] {i['field']}: {i['message']}")
        print(f"\n歌词检查：{len(warns)} 条 WARN、{len(infos)} 条信息（原子层打开；只提醒，不拦截）")
        return 0
    for i in issues:
        print(f"[{i['level']}] {i['field']}: {i['message']}")
    print(f"\n歌词检查：{len(issues)} 条 WARN（只提醒，不拦截）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
