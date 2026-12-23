"""Card compiler (atomic upgrade P4, 2026-11-21). Standard library plus PyYAML (iron rule 15); midi_sketch (numpy) only when
the matrix asks for a harmony plan.

    sp.py compile <project> [--matrix FILE] [--out FILE] [--force] [--dry-run] [--json]

Reads 02_brief/atoms-recipe.yaml (sp.py compose --pick) and 02_brief/atoms-matrix.yaml (template: templates/atoms-matrix.yaml)
and writes
  03_suno_inputs/suno-input.md (tier A: suno-input-A.md). An existing card is never overwritten silently: without --force the
      new card goes to <stem>.compiled.md next to it; with --force the old card is copied to _archive/<stem>.<time>.md first;
  02_brief/compile-report.md  one row per atom: which channel carries it (Style, section tags, lyrics, MIDI, local post, brief);
      Style coverage, dropped phrases, Exclude reasoning, section compatibility, warnings;
  02_brief/local-post.md      atoms Suno can only be asked for, with a local REAPER step and a listening question (Q8);
  02_brief/harmony-plan.yaml  only when the matrix says midi: true (Q4: the user uploads the MIDI in Simple mode); a plan
      the user edited since the last compile (its compiled-sha1 header no longer matches) is kept, the new one goes to
      harmony-plan.compiled.yaml unless --force;
and writes the matrix and its change pattern back into the recipe (sp.py ledger add reads them).
--dry-run prints everything and writes nothing. --json prints one JSON summary instead of the text log (files are still
written unless --dry-run).

Plan: 设计稿 3.7 (channel routing), 4.6 (matrix), 4.7 (compile to Suno). What the compiler decides on its own
(all design assumptions, P7 calibrates):
  Style    no fixed sentence count: atoms ordered by listening weight (anchor or lock +2, then AUDIBLE x (1 + tension/3));
           the voice comes first in a sung song (check-input's vocals-first rule), production and space close the box;
           one sentence per run of the same family (V; R; T+X; H/M/F/E/L; P), at most 3 phrases; a T/X sentence with a low bed
           is written "<foreground> over <bed>" (community note: flat lists make the model pick one set). One BPM: the matrix
           tempo goes after the first R phrase; a phrase that carries its own BPM gets the matrix tempo instead.
           P7: lead-voice phrases next to each other that end in the same noun say it once ("speech-like and talk-rap
           delivery"); the lead's gender (recipe vocal_gender or V.part) goes into the voice phrase when no phrase says it.
           P7b: the matrix's optional `genre` rides with the tempo right after the voice sentence ("Vocal house and
           dance-pop at 124 BPM, four-on-the-floor kick."), inside the first 20 words; the matrix `returns` atom (the
           signature) is the first sound of its sentence; V.part and V.timbre are never dropped to fit 1000 characters,
           and a timbre whose every wording names the other gender gets this song's gender word instead.
           P7c (round 2 lost "fresher" to a hand-written Style from the same atoms): the box is written as whole
           sentences, the hand cards' shape (render_style, which replaces the ordering above): 1 the voice with its
           verse-to-chorus arc from the matrix ("Bright Korean male tenor vocal, rap in the verses that breaks into
           half-sung melodic rap on the hook"; a sung hook atom joins it); 2 "<genre> at <BPM> BPM with <R atoms>" plus a
           beat event ("the beat cutting out before each chorus"); 3 the signature and the answer atoms first as noun +
           verb + object ("A kora riff answering the vocal"), then the other sounds; 4 the mood without what the voice
           sentence already says, then the song's events; 5 one mix sentence ("Club mix with a deep sub", "Vocal-forward
           mix, ..."). A non-global atom gets where it plays from the matrix (where_phrase: "in the verses", "in the
           second verse", "on the drop", "before the last chorus"; none in MOST_SUNG of the sung sections); no sentence
           under MIN_WORDS words; two phrases that both build into something are said once (the card header lists it).
           P7c follow-up: the default object is "the rap" when the verse side raps or speaks (RAP_SUBS); a whole-song E
           build next to a section's R or F build points at the highest-energy section instead of being dropped ("a
           crescendo into the last chorus"); a lone "X mix" never takes a fallback wording that names an instrument or an
           ensemble the song lacks (else "Mix with a <X> sound"); a short mood sentence takes the song's other E wording
           or joins the sentence before it, never the mix sentence.
           P7f (independent review): an arc side left with bare adjectives keeps a noun ("breaks into whispered vocals
           on the hook"); the head voice atoms get no place words; deadpan alone answers "the vocal"; a bass signature
           is a line ("a slap bass line answering the rap"); a duet's voice parts stay out of the voice sentence; a
           placed one-word rhythm atom ends the groove sentence ("..., drumless in the bridge"); a drum absence counts
           for the whole song only when it is global or in every section (song_absences); an E atom dropped for length
           never comes back through the mood padding.
  Tags     "[<section> - <cue>]": the matrix cue verbatim, else at most 2 items drafted from what changed against the section
           before ("<x> enters", "<x> out", "<a>, <b> and voice only" / "<a> and <b> only" for a thinned section: one or two
           sound sources left, fewer than before, every one of them nameable); P7 adds the energy dip: energy <= 2 after a
           fall of >= 4 names the section's own sources and (P7c) the song's kit, percussion and R.bass patterns; the
           other global sources, a T bass among them, are taken as out (the report says so); no "only" while a bed the
           Style writes under everything ("over a low drone bed") keeps sounding.
           Entries and exits are ranked by salience: the drum kit, then the bass, then instruments and parts, then
           articulations and backing voices, then the rest, a sound found in one section only moving up; the side the
           energy moves with leads (a falling section: its biggest exit, otherwise its biggest entry) and the second item is
           the most salient of the rest. Only T, R, X, V, P atoms get these, F, E, H, M, L atoms only through their own
           suno.tag. The short form is a noun phrase of at most 3 words: the matrix phrase or the Style wording, else the
           texts, cut before a verb or participle clause ("sheng chords sustain under the chorus" -> "sheng chords"), one
           that names an instrument first; never a section name, "bigger / fuller" words or mix parameters unless the atom
           is a full-climax atom. P7b: what changed in how the voice sings (V atoms other than V.stack) and how the
           groove moves (R atoms, drum kits) comes before instruments coming and going ("[Chorus - belted, half-time]"; a
           voice or groove figure is written bare, a kit or percussion layer "enters" / "out"); an intro that has the
           `returns` atom names it first ("bell melody alone", "muted trumpet riff").
           P7c: the first section names the song's global groove with it ("[Intro - kora riff over Jersey club kicks]";
           round 2's drums came in at 27-42 s); a global atom never "enters"; an "only" picture keeps the global kit; no
           "only" for a section that climbs; next to a tag that says the beat stops no drum, groove or exit is named.
           P7d: an item of an atom's own example tag that names an instrument or an ensemble the song lacks (the Style's
           instrument_lexicon plus the band words; a family word such as bass counts when any kind of it plays; a sound
           atom may name itself) takes the atom's short form instead, or stays out ("[Verse - voice and one guitar]" in a
           song without a guitar); a short form of a non-sound atom that names a band the song lacks is not used either.
           P7f (independent review): an example item "<instrument> enters" is left out while that instrument or its
           family already plays (the section before, global, the section's "only" picture); a drum absence placed in
           some sections only (song_absences) gives "drums out" there and "drums back" after, and its sections sound no
           kit; a duet's section voice parts say who sings first ("male", "female", "both").
  Exclude  2-4 bare words from references/atoms/exclude-words.yaml for the view's gravity atoms the recipe did not pick,
           one word per slide in turn, minus words the Style, the view's identity (taboo_in_exclude and identity atoms) or a
           used atom already says (melisma also gives way to melismatic); an instrumental starts with "vocals, singing",
           a single-gender song with the other gender's vocals (official example).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import atoms as A  # noqa: E402
import atoms_matrix as AM  # noqa: E402
import char_budget as CB  # noqa: E402
import compose as C  # noqa: E402

EXCLUDE_WORDS = A.DEFAULT_ROOT / "exclude-words.yaml"
LANG_WORD = {"zh": "Mandarin", "ko": "Korean", "ja": "Japanese", "en": "English", "vi": "Vietnamese", "yue": "Cantonese",
             "es": "Spanish", "fr": "French", "pt": "Portuguese", "de": "German", "it": "Italian", "th": "Thai",
             "id": "Indonesian", "ms": "Malay", "ru": "Russian", "ar": "Arabic", "hi": "Hindi", "tr": "Turkish", "tl": "Tagalog",
             "he": "Hebrew", "el": "Greek", "pl": "Polish", "nl": "Dutch", "sv": "Swedish", "uk": "Ukrainian"}
LANG_ALIAS = {"mandarin": "zh", "chinese": "zh", "中文": "zh", "普通话": "zh", "cantonese": "yue", "粤语": "yue", "korean": "ko",
              "韩语": "ko", "한국어": "ko", "japanese": "ja", "日语": "ja", "english": "en", "英语": "en", "vietnamese": "vi",
              "越南语": "vi", "spanish": "es", "french": "fr", "portuguese": "pt", "german": "de", "italian": "it", "thai": "th",
              "indonesian": "id", "malay": "ms", "russian": "ru", "arabic": "ar", "hindi": "hi", "turkish": "tr", "tagalog": "tl",
              "filipino": "tl", "hebrew": "he", "greek": "el", "polish": "pl", "dutch": "nl", "swedish": "sv", "ukrainian": "uk"}


def lang_code(v) -> str | None:
    """'ko', 'ko-KR', 'Korean', '韩语' -> 'ko'; zh-yue / zh-HK -> 'yue'; None when it is not a language we know."""
    s = str(v or "").strip().lower()
    if not s:
        return None
    if s in LANG_ALIAS:
        return LANG_ALIAS[s]
    if s in ("zh-yue", "zh-hk", "yue-hk"):
        return "yue"
    if re.search(r"[+,/;&、，]|\band\b", s):          # P7: "ko+en", "Korean / English" -> the first one we know (the main language)
        return next((c for c in (lang_code(p) for p in re.split(r"\s*(?:[+,/;&、，]|\band\b)\s*", s) if p) if c), None)
    head = re.split(r"[-_]", s)[0]
    return head if head in LANG_WORD else LANG_ALIAS.get(head)
FAMILY = {"V": "V", "R": "R", "T": "TX", "X": "TX", "P": "P"}          # H, M, F, E, L -> "HMFE"
FAMILY_RANK = {"V": 0, "R": 1, "TX": 2, "HMFE": 3, "P": 4}
V_SUB_ORDER = ("part", "timbre", "register", "era", "phonation", "projection", "delivery", "flow", "timing", "vibrato",
               "breath", "ornament", "stack", "role", "fx")
CUE_DIMS = "TRXVP"
ARTICLE_RE = re.compile(r"^(?:a|an|the)\s+", re.I)
BAD_CUE_RE = re.compile(r"[,\[\]:|;()（）]|\s[-–—]\s")
CTRL_ZH = {"strong": "强（写了基本就有）", "request": "请求（不一定照做）", "weak": "弱", "none": "文字管不住"}
DESCRIPTOR_MAX = 12
MAX_CUE_ITEMS = 2
TAG_MAX_ITEMS = 3
TAG_MAX_WORDS = 11


class CompileError(ValueError):
    pass


# ------------------------------------------------------------------ phrase choice (lead, P4 replays)
# An atom's first suno.text is not always right for THIS song. Found while preparing the P4 replays:
#   gendered phrase in an ungendered atom (V.timbre.airy "airy female vocals" in a male song); a relation atom naming an
#   instrument the song does not have (X.answer.gap-answer "haegeum answers each vocal line"); drum words next to
#   R.perc.drumless (R.micro.unquantized "loose unquantized drums"); a key or tempo written into the phrase
#   (H.mode.minor "in G minor", R.tempo.drive-130-150 "at 140 BPM"); purpose atoms whose words are one example
#   (P.use.ceremony-cue "wedding"). pick_phrase() scores every written form against the song and takes the best one;
#   when none fits, the atom stays out of the Style (reported) until the matrix gives a phrase.
# P7 (2026-11-22), from the five pilot cards: a voice part of the other gender is as wrong as a gender word ("breathy
#   soprano" in a male rap song); the instrument check reads a vocabulary built from the library's own instrument atoms
#   (the ledger's ~50 words did not know sheng or guqin), and a drum kit in the song brings its kick, snare and hats; a
#   wording check-input reads as a mix parameter (CB-24d, ai-defaults P5: "pumping sidechain") loses to a physical one.
GENDER_F_RE = re.compile(r"(?<![a-z])(female|woman|women|girl|girls)(?![a-z])", re.I)
GENDER_M_RE = re.compile(r"(?<![a-z])(male|man|men|boy|boys)(?![a-z])", re.I)
DRUM_RE = re.compile(r"\bdrums?\b|drum kit|\bkit\b|\bsnare|hi-?hats?|\bkicks?\b|\bcymbals?\b", re.I)
KEY_RE = re.compile(r"\bin\s+[A-G](?:#|b|♭|♯)?\s+(?i:major|minor)\b")   # capital tonic: "in a minor key" is a mood phrase, not A minor
# a voice part, not the instrument of the same name: "tenor sax", "alto flute", "soprano saxophone", "baritone guitar" are
# instruments; "bass" counts only as "bass vocal / voice / singer" (a bass is also the instrument)
PART_RE = re.compile(r"(?<![a-z])(soprano|mezzo|alto|contralto|tenor|baritone|countertenor|bass(?=\s+(?:vocal|voice|singer)))(?![a-z])"
                     r"(?!\s*-?\s*(?:sax\w*|flute|clarinet|recorders?|horns?|trombone|banjo|guitars?|ukulele|uke|drums?|steel|pan|"
                     r"violin|viola|tuba|cornet|harmonica)\b)", re.I)
FEMALE_PARTS = frozenset({"soprano", "mezzo", "alto"})                  # contralto is read as alto
MALE_PARTS = frozenset({"tenor", "baritone", "bass", "countertenor"})
# instrument words derived from the library (instrument_lexicon): a word of an instrument atom's id that its own texts use
# and that at most LEX_MAX_DF atoms' texts use at all; these words also name places, adjectives or styles, so they never
# stand alone as an instrument (the whole name still counts: "steel pan", "music box", "temple bells", "cuban tres")
LEX_SUBS = ("T.inst.", "T.ensemble.", "T.synth.", "T.gear.")
LEX_MAX_DF = 4
LEX_STOP = frozenset("""acoustic electric analog digital big small low high soft warm dark bright clean live full solo lead muted
    bowed plucked detuned evolving icy reverse growl pluck house programmed prepared toy grand felt upright music musical
    glass metallic temple opera chinese korean japanese cuban french spanish tibetan irish indian african latin frame talking
    tin jaw pan steel saw pipe pump box section cluster melody tremolo twang glide honky tonk jangly resonator fretless
    fingerstyle down tuned pedal heavy hard sub mini talk wobble home prophet spring stack""".split())
# a drum kit in the song plays its pieces: a phrase that names them is not foreign (R.accent.snare-roll-build next to a
# four-on-the-floor kit)
KIT_WORDS = " drums drum kit kick kicks snare snares hi-hats hats cymbals cymbal toms rimshot "
EXTRA_INSTRUMENTS = {"guitar": r"\bguitars?\b", "kick": r"\bkicks?\b|\bkick drum"}   # family words the ledger table leaves out
ABSENT_DRUMS = {"R.perc.drumless", "R.perc.beatless"}
ABSENCE_EXCLUDE = {"R.perc.drumless": ["drums"], "R.perc.beatless": ["drums", "percussion"]}
SOURCE_SUBS = ("T.", "R.kit.", "R.perc.", "R.bass.", "V.")    # atoms that are the sound they name
SECTION_WORD_RE = re.compile(r"\b(intro|verses?|pre-?chorus(?:es)?|chorus(?:es)?|bridges?|outro|refrain|drop|break)\b", re.I)
PLACE_RE = re.compile(r"\b(first|second|third|last|final|each|every)\s+(verse|chorus|bridge|pre-?chorus)\b|\bin the (intro|outro)\b", re.I)


def _song_words(used: list[str], atoms: dict, skip: str, kit: bool = False) -> str:
    """Everything the song's other atoms say about themselves: an instrument named there is not foreign. A song with a
    drum kit also has its pieces (KIT_WORDS)."""
    bits = []
    for x in used:
        if x == skip or x not in atoms:
            continue
        a = atoms[x]
        bits += [x.replace(".", " ").replace("-", " "), str(a.get("name", ""))] + [str(t) for t in _suno(a).get("text") or []]
    return " ".join(bits).lower() + (KIT_WORDS if kit else "")


def _is_kit(aid: str) -> bool:
    """A whole drum kit: a kit pattern (R.kit.*) or a drums instrument (T.inst.live-drums, T.artic.brushed-drums)."""
    return aid.startswith("R.kit.") or (aid.startswith("T.") and re.search(r"(?:^|-)drums$", aid.rsplit(".", 1)[-1]) is not None)


def song_absences(m: dict) -> set[str]:
    """P7f (review M1): the drum absences (ABSENT_DRUMS) that hold for the whole song: global, or in every section. One in
    some sections only is those sections' subtraction (af-rules subtract): the song keeps its kit wordings, its groove in
    the Intro and drums out of the Exclude; the section's tag says "drums out", the next one "drums back"."""
    secs = m.get("sections") or []
    return {x for x in ABSENT_DRUMS if x in (m.get("used") or [])
            and (x in (m.get("global") or []) or (secs and all(x in s["active"] for s in secs)))}


def _sing(w: str) -> str:
    """vocals -> vocal, drums -> drum; bass, chorus and words of three letters stay."""
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w


def _word_pattern(words: str) -> str:
    """'singing bowls' -> a pattern for 'singing bowl', 'singing-bowls', 'singing bowls' (whole words, either number)."""
    ws = words.lower().split()
    body = r"[\s-]+".join(re.escape(w) for w in ws[:-1] + [_sing(ws[-1])])
    return r"(?<![a-z0-9])" + body + r"s?(?![a-z0-9])"


_LEX: dict[int, dict] = {}


def instrument_lexicon(atoms: dict) -> dict:
    """{name: compiled pattern}: the ledger's curated instrument table (ledger.INSTRUMENTS, not changed here), a few family
    words it leaves out, and words taken from the library's instrument atoms (LEX_SUBS): every word of an atom's id that the
    atom's own texts use and that at most LEX_MAX_DF atoms' texts use at all (sheng, guqin, gayageum ...), and the atom's
    whole id name when its texts use it ('steel pan', 'music box', 'juno 106'). Words in LEX_STOP and bare numbers (106,
    909: tempo numbers look the same) never stand alone. Built once per library."""
    key = id(atoms)
    if key in _LEX:
        return _LEX[key]
    import ledger as LG  # noqa: PLC0415  - its INSTRUMENTS table is the curated instrument vocabulary

    lex = {n: re.compile(p, re.I) for n, p in {**LG.INSTRUMENTS, **EXTRA_INSTRUMENTS}.items()}
    texts = {x: " ".join(A._texts(a)).lower().replace("-", " ") for x, a in atoms.items()}
    df: dict[str, int] = {}
    for t in texts.values():
        for w in {_sing(w) for w in re.findall(r"[a-z0-9]+", t)}:
            df[w] = df.get(w, 0) + 1
    for x in sorted(atoms):
        if not x.startswith(LEX_SUBS):
            continue
        slug = x.split(".", 2)[2].replace("-", " ").lower()
        if len(slug.split()) > 1 and re.search(_word_pattern(slug), texts[x]):
            lex.setdefault(slug, re.compile(_word_pattern(slug), re.I))
        for w in slug.split():
            if (len(w) < 3 or w.isdigit() or w in LEX_STOP or w in lex or df.get(_sing(w), 0) > LEX_MAX_DF
                    or not re.search(_word_pattern(w), texts[x])):
                continue
            lex[w] = re.compile(_word_pattern(w), re.I)
    _LEX[key] = lex
    return lex


def foreign_instruments(text: str, aid: str, ctx: dict) -> list[str]:
    """Instruments a written form names that no other atom of this song has (instrument_lexicon)."""
    hay = ctx.setdefault("_song_words", {}).get(aid)
    if hay is None:
        kit = any(_is_kit(x) for x in ctx["m"]["used"]) and not ctx.get("drumless")
        hay = ctx["_song_words"][aid] = _song_words(ctx["m"]["used"], ctx["atoms"], aid, kit)
    return [n for n, rx in instrument_lexicon(ctx["atoms"]).items() if rx.search(text) and not rx.search(hay)
            and not (n == "bass" and aid[0] in "HM")]     # a pedal-tone bass is a bass line, not a bass player


def phrase_problems(text: str, aid: str, ctx: dict) -> tuple[int, list[str]]:
    """(penalty, reasons) of one written form for this song."""
    score, notes = 0, []
    g = ctx.get("gender") if aid.startswith("V.") and not aid.startswith(("V.stack.", "V.role.")) else None
    lead = g is not None or (aid.startswith("V.") and not aid.startswith(("V.stack.", "V.role.")))
    hf, hm = bool(GENDER_F_RE.search(text)), bool(GENDER_M_RE.search(text))
    if (g == "male" and hf) or (g == "female" and hm):
        score -= 10
        notes.append("性别和这首相反")
    elif lead and g is None and (hf or hm):
        score -= 3
    named = {p.lower().replace("contralto", "alto") for p in PART_RE.findall(text)}
    wrong = named & (FEMALE_PARTS if g == "male" else MALE_PARTS if g == "female" else frozenset())
    if wrong and not named - wrong and not aid.startswith("V.part."):     # P7: "breathy soprano" in a male song
        score -= 10
        notes.append(f"写的声部 {sorted(wrong)} 和这首的性别相反")
    elif named and not aid.startswith("V.part.") and ctx.get("parts") and not named & ctx["parts"]:
        score -= 5
        notes.append(f"写的声部 {sorted(named)} 不是这首的声部")
    if not aid.startswith(SOURCE_SUBS):           # a sound source names itself (808 in a trap kit, choir in a choir stack)
        foreign = foreign_instruments(text, aid, ctx)
        if foreign:
            score -= 10
            notes.append(f"点名了这首没有的乐器 {foreign}")
    if ctx.get("drumless") and DRUM_RE.search(text) and aid not in ABSENT_DRUMS and not aid.startswith("T.inst."):
        score -= 10
        notes.append("这首不用鼓组")
    if CB.MIX_PARAM_RE.search(text):              # P7: check-input reads it as a mix parameter (CB-24d); a physical wording wins
        score -= 4
        notes.append("check-input 会当成混音参数（CB-24d，ai-defaults P5）")
    return score, notes


def adapt_phrase(text: str, ctx: dict) -> str:
    """The song's own tempo and key go into a phrase that names a tempo or key; without key_in_style the key comes out."""
    m = ctx["m"]
    if m.get("tempo"):
        text = CB.BPM_RE.sub(f"{m['tempo']} BPM", text)
    if KEY_RE.search(text):
        if m.get("key_in_style") and m.get("key") and str(m.get("mode") or "").lower() in ("major", "minor"):
            text = KEY_RE.sub(f"in {m['key']} {str(m['mode']).lower()}", text)
        else:
            text = re.sub(r"\s*,?\s*" + KEY_RE.pattern, "", text).strip(" ,")
    return text


def pick_phrase(aid: str, ctx: dict) -> tuple[str | None, str]:
    """(phrase or None, why nothing fits). The matrix phrase wins (adapted for tempo and key only)."""
    atoms = ctx["atoms"]
    if aid in ctx["phrases"]:
        return adapt_phrase(_clean(ctx["phrases"][aid]), ctx), ""
    if aid.startswith("P.use."):
        return None, "用途原子的默认词只是一个例子（如 wedding）：要写进 Style 就在矩阵 phrases 里给一句"
    if aid.startswith("H.mode.") and not ctx["m"].get("key_in_style"):
        return None, "key_in_style 是 false：调只写在 brief"
    best, best_score, why = None, -99, ""
    for t in A._texts(atoms[aid]):
        score, notes = phrase_problems(t, aid, ctx)
        if score > best_score:
            best, best_score, why = t, score, "；".join(notes)
    if best is None:
        return None, "没有文字短语"
    if best_score <= -10 and aid.startswith("V.timbre.") and ctx.get("gender") in ("male", "female"):
        for t in A._texts(atoms[aid]):          # P7b: a timbre is never left out only because its wordings say the other gender
            t2 = _regender(t, ctx["gender"])
            if t2 != t and phrase_problems(t2, aid, ctx)[0] > -10:
                ctx["notes"].append(f"{aid} 的写法都写着另一性别或另一性别的声部，按这首改成“{t2}”")
                return adapt_phrase(_clean(t2), ctx), ""
    if best_score <= -10:
        return None, f"默认短语都不合这首（{why}）：在矩阵 phrases 里按这首写一句"
    return adapt_phrase(_clean(best), ctx), ""


GENDER_SWAP = {"female": {"male": "female", "man": "woman", "men": "women", "boy": "girl", "boys": "girls"},
               "male": {"female": "male", "woman": "man", "women": "men", "girl": "boy", "girls": "boys"}}


def _regender(text: str, gender: str) -> str:
    """P7b: 'deep male vocals' -> 'deep female vocals', 'deep baritone vocal' -> 'deep vocal' for a female song (the other
    gender's words become this song's, the other gender's voice parts go)."""
    rx = GENDER_M_RE if gender == "female" else GENDER_F_RE
    t = rx.sub(lambda mt: GENDER_SWAP[gender].get(mt.group(1).lower(), mt.group(1)), text)
    wrong = MALE_PARTS if gender == "female" else FEMALE_PARTS
    removed = False
    for mt in reversed(list(PART_RE.finditer(t))):
        if mt.group(1).lower().replace("contralto", "alto") in wrong:
            t, removed = t[:mt.start()] + t[mt.end():], True
    t = _clean(t).strip(" ,")
    if removed and t and t.split()[-1].lower() not in ("vocal", "vocals", "voice", "voices", "singer", "tone", "lead"):
        t += " vocal"                         # "raspy baritone" -> "raspy vocal"
    return t


# ------------------------------------------------------------------ small helpers
def _family(aid: str) -> str:
    return FAMILY.get(aid[:1], "HMFE")


def _ifam(it: dict) -> str:
    """Family of one Style item: an H/M/F/E phrase that starts with "over" or "under" is a bed (H.pedal.tonic "over a
    pedal-tone bass") and joins the texture sentence instead of standing alone."""
    if it["aid"][0] in "HMFEL" and re.match(r"(?i)(over|under)\s", it["phrase"]):
        return "TX"
    return _family(it["aid"])


def _vsub(aid: str) -> int:
    parts = aid.split(".")
    sub = parts[1] if len(parts) > 1 else ""
    return V_SUB_ORDER.index(sub) if sub in V_SUB_ORDER else len(V_SUB_ORDER)


def _tension(atom: dict) -> int:
    try:
        return int(atom.get("tension") or 0)
    except (TypeError, ValueError):
        return 0


def audible(aid: str, atom: dict) -> float:
    return C.AUDIBLE.get(aid[:1], 0.4) * (1 + _tension(atom) / 3)


def _join(items: list[str]) -> str:
    items = [x for x in items if x]
    if len(items) <= 1:
        return "".join(items)
    if any(" and " in x for x in items):     # "chops in the choruses and instrumental break and a music box ..." reads badly
        return ", ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _join_placed(items: list[str]) -> str:
    """A sentence where one phrase carries its own 'in the bridge': commas only, so the place sticks to that phrase."""
    return ", ".join(x for x in items if x)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _clean(s) -> str:
    return " ".join(str(s or "").split())


def _word_rx(word: str, stem: bool = False):
    """Whole words; with stem=True the last word may carry a suffix (melisma -> melismatic, drum -> drums)."""
    words = word.lower().split()
    body = r"\s+".join(map(re.escape, words))
    return re.compile(r"(?<![a-z0-9])" + body + (r"[a-z]*" if stem else "") + r"(?![a-z0-9])")


def _has_word(text: str, word: str, stem: bool = False) -> bool:
    return bool(word.strip()) and bool(_word_rx(word, stem).search(text.lower()))


def _comment_safe(s) -> str:
    return str(s or "").replace("-->", "→").replace("<!--", "‹!--")


def _suno(atom: dict) -> dict:
    return atom.get("suno") or {}


def _today() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d")


def _stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def resolve_project(arg: str) -> Path | None:
    p = Path(arg)
    if p.exists():
        return AM.project_of(p)
    from common import PROJECTS_DIR  # noqa: PLC0415

    q = PROJECTS_DIR / arg
    return q.resolve() if (q / "project.json").exists() else None


def _read_text(path: Path) -> str:
    text = CB._decode(path.read_bytes())
    if text is None:
        raise CompileError(f"{path} 不是 UTF-8 / UTF-16 编码，另存为 UTF-8 后再编译")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _project_json(project: Path) -> dict:
    try:
        return json.loads((project / "project.json").read_text(encoding="utf-8-sig")) or {}
    except (OSError, ValueError):
        return {}


def load_exclude_words(path: Path = EXCLUDE_WORDS) -> tuple[dict, dict]:
    try:
        d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}, {}
    words = {str(k): [str(w).strip() for w in (v or []) if str(w).strip()] for k, v in (d.get("words") or {}).items()}
    return words, {str(k): str(v) for k, v in (d.get("why_none") or {}).items()}


# ------------------------------------------------------------------ inputs
def genre_of(raw: dict, warns: list[str]) -> str | None:
    """P7b: the matrix's optional `genre`, a short English genre phrase ("vocal house and dance-pop"); a list is read as
    "a and b". The tempo is not part of it: the compiler puts the matrix tempo right after it."""
    v = raw.get("genre") if isinstance(raw, dict) else None
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        v = " and ".join(str(x).strip() for x in v if str(x).strip())
    if not isinstance(v, str):
        warns.append(f"genre 要写成一段英文流派词（如 vocal house and dance-pop），现在是 {v!r}：没用")
        return None
    s = _clean(v).strip(" .,;")
    if not s:
        return None
    if CB.BPM_RE.search(s):
        warns.append(f"genre 里写了速度（{s}）：速度只写矩阵的 tempo，编译器会接在流派词后面（不然 Style 里有两个 BPM）")
    if re.search(r"[\[\]:]", s):
        warns.append(f"genre 里有方括号或冒号（{s}）：写成自然短语")
    if len(s.split()) > 8:
        warns.append(f"genre 有 {len(s.split())} 个词：流派词写 1–3 个就够（PROMPT-SOP 铁律五），太长会把后面的乐器挤出前 20 个词")
    return s


def load_context(project: Path, matrix_path: Path | None) -> dict:
    """Recipe, matrix, library. Raises CompileError for anything that makes the matrix unusable."""
    recipe, rprob = AM.load_recipe(project)
    if rprob:
        raise CompileError("；".join(rprob))
    raw, mpath, mprob = AM.load_matrix(project, matrix_path)
    if mprob:
        raise CompileError("；".join(mprob))
    if raw is None:
        raise CompileError(f"找不到段落矩阵 {mpath}：按 templates/atoms-matrix.yaml 写 02_brief/atoms-matrix.yaml（段落名和歌词标签对上）")
    _, atoms = A.load_library(A.DEFAULT_ROOT)
    try:
        m, errors, warns = AM.normalize(raw, recipe, atoms)
    except AM.MatrixError as e:
        raise CompileError(str(e)) from e
    if errors:
        raise CompileError("矩阵有错，什么都没写：\n  - " + "\n  - ".join(errors))
    views = A.load_views(A.VIEWS_DIR)
    r = recipe or {}
    view_id = r.get("view")
    rules = AM.load_af_rules()
    vocal_song = r.get("vocal") is not False
    ctx = {"project": project, "recipe": recipe, "matrix_path": mpath, "m": m, "atoms": atoms, "views": views,
           "view_id": view_id, "view": views.get(view_id) if view_id else None, "compat": C.load_compat(A.DEFAULT_ROOT),
           "rules": rules, "full": AM.af_set(rules, "full_climax", atoms), "free": AM.af_set(rules, "free_tempo", atoms),
           "absent": AM.af_set(rules, "subtract", atoms) | AM.af_set(rules, "free_tempo", atoms),
           "vocal_song": vocal_song, "anchors": set(r.get("anchors") or []) | set(r.get("locks") or []),
           "phrases": dict(m.get("phrases") or {}), "warnings": list(warns), "notes": []}
    ctx["gender"], ctx["gender_src"] = vocal_gender(ctx)
    ctx["genre"] = genre_of(raw, ctx["warnings"])                       # P7b
    ctx["returns"] = m.get("returns") if m.get("returns") in m["used"] else None
    ctx["language"] = m.get("language")
    if ctx["language"] and m.get("language_in_style") and not lang_code(ctx["language"]):
        ctx["warnings"].append(f"语言“{ctx['language']}”不认识（认得 zh、ko、ja、en、vi、yue、es、fr… 和 Korean、ko-KR 这类写法）："
                               "Style 没写语言词，要写就放进 V 原子的 phrases")
    used = m["used"]
    ctx["parts"] = {x.split(".")[2] for x in used if x.startswith("V.part.") and len(x.split(".")) > 2}
    ctx["song_absent"] = song_absences(m)                               # P7f: the whole song only, not one section
    ctx["drumless"] = bool(ctx["song_absent"])
    ctx["picked"], ctx["unpicked"] = {}, {}
    for x in list(used) + [p for p in ctx["phrases"] if p in atoms and p not in used]:
        ph, why = pick_phrase(x, ctx)
        if ph:
            ctx["picked"][x] = ph
        elif why and why != "没有文字短语":
            ctx["unpicked"][x] = why
    pj = _project_json(project)
    ctx["title"] = m.get("title") or str(pj.get("title") or "").strip() or None
    ctx["pj"] = pj
    unknown_ph = [x for x in ctx["phrases"] if x not in atoms]
    if unknown_ph:
        ctx["warnings"].append(f"phrases 里有原子库没有的 id：{unknown_ph[:6]}（不用）")
    extra_ph = [x for x in ctx["phrases"] if x in atoms and x not in m["used"]]
    if extra_ph:
        ctx["warnings"].append(f"phrases 里的 {extra_ph[:6]} 不在矩阵的任何段落里：照样写进 Style（你写了句子就当你要它）")
    return ctx


def vocal_gender(ctx: dict) -> tuple[str | None, str | None]:
    g = (ctx["recipe"] or {}).get("vocal_gender")
    if g in ("female", "male", "duet"):
        return g, "配方"
    parts = {x.split(".")[2] for x in ctx["m"]["used"] if x.startswith("V.part.") and len(x.split(".")) > 2}
    fem, mal = parts & C.GENDER_PARTS["female"], parts & C.GENDER_PARTS["male"]
    if fem and not mal:
        return "female", "V.part"
    if mal and not fem:
        return "male", "V.part"
    return None, None


# ------------------------------------------------------------------ section tags
HEAD_CUT_RE = re.compile(r"\s+(?:like|with|on|in|over|under|through|that|which|who|answering|playing|carrying|holding|"
                         r"walking|entering|doubling|shadowing|trading|alternating|before|after|behind|from|to|into|at|for|"
                         r"while|until|across)\b.*$|\s*,.*$", re.I)
GENERIC_TAIL = ("melody", "line", "lines", "chords", "part", "parts", "pattern", "groove", "beat", "sound", "hook",
                "phrase", "phrases", "loop", "riff", "figure")
# P7: a verb or a participle that opens a clause ends the noun phrase ("sheng chords sustain under the chorus",
# "a snare roll building into the chorus", "fingerpicked gayageum carries the pulse"). Only when a clause word follows,
# so "palm-muted chugging", "string swells" and "bouncing Jersey club kicks" stay whole; a bare verb only after a plural
# ("chords sustain"), a third-person verb only after a singular, so "a slow rise into the chorus" stays a noun.
VERBS_BARE = frozenset("""sustain carry answer hold lock walk keep enter thin play ring drive join return double echo trade follow
    rise fall fade open breathe stay duck pump swell come go drop""".split())
VERBS_3RD = frozenset("""sustains carries answers holds locks walks keeps enters thins plays rings drives joins returns doubles
    echoes trades follows rises falls fades opens cuts breathes stays ducks pumps comes goes drops""".split())
CLAUSE_NEXT = frozenset("""the a an each every its their his her this that all into in on under over with to at for from through
    across around behind before after between against along ahead away down up out off together left right while until like
    as when long hard slightly two three four only just again back first""".split())
ING_NOUNS = frozenset({"string", "swing", "spring", "ceiling", "opening", "phrasing", "recording", "backing", "evening"})
ADJ_ENDINGS = ("ic", "al", "ful", "ous", "less", "ive", "ish", "ary")   # "rhythmic toasting over the groove": a gerund noun


def _plural(w: str) -> bool:
    return len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is"))


def _clause_cut(words: list[str]) -> list[str]:
    low = [w.lower().strip(",") for w in words]
    for i in range(1, len(words) - 1):
        if low[i + 1] not in CLAUSE_NEXT:
            continue
        w = low[i]
        if ((w in VERBS_BARE and _plural(low[i - 1])) or (w in VERBS_3RD and not _plural(low[i - 1]))
                or (len(w) >= 5 and w.endswith("ing") and w not in ING_NOUNS and not low[i - 1].endswith(ADJ_ENDINGS))):
            return words[:i]
    return words


def head_np(text: str) -> str:
    """The noun phrase a cue can name: 'a soft woodblock like footsteps on the stairs' -> 'soft woodblock',
    'a glassy music box melody' -> 'glassy music box', 'sheng chords sustain under the chorus' -> 'sheng chords'.
    Empty when nothing short is left."""
    s = ARTICLE_RE.sub("", _clean(text)).strip(" .")
    s = " ".join(_clause_cut(s.split()))
    s = HEAD_CUT_RE.sub("", s).strip(" ,.")
    words = s.split()
    while len(words) > 3 and words[-1].lower() in GENERIC_TAIL:
        words = words[:-1]
    if len(words) > 3:                        # "bouncing Jersey club kicks" -> "Jersey club kicks": the head is at the end
        if any(w.lower() in ("and", "or") for w in words):
            return ""                         # P7: "male and female vocals" has no three-word tail ("and female vocals")
        words = words[-3:]
    return " ".join(words) if 1 <= len(words) <= 3 else ""


def short_form(aid: str, atom: dict, phrases: dict, full: set, reject=None, lex: dict | None = None) -> str | None:
    """Written form with at most 3 words (leading article dropped) for a section cue. Order: the phrase the Style uses (the
    matrix phrase or the one pick_phrase chose, so tag and Style name the sound the same way), then the atom's first text,
    then the shortest of the other texts. `reject(aid, text)` drops written forms that do not fit the song. P7: never a
    section name ("bridge"); with `lex` (instrument_lexicon) a form that names an instrument beats one that does not, as
    long as the Style wording contains it: R.accent.snare-roll-build written "long builds with a snare roll into each drop"
    is "snare roll", not "long builds"; T.inst.singing-bowls written "Tibetan singing bowl" stays that, not "crystal bowls"."""
    texts = [t for t in A._texts(atom) if not (reject and reject(aid, t))]
    style_words = _clean(phrases.get(aid)).lower()
    lead = [(0, phrases[aid]), (0, head_np(phrases[aid]))] if phrases.get(aid) else []
    cands = lead + [(1 if n == 0 else 2, t) for n, t in enumerate(texts)] + [(2, head_np(t)) for t in texts]
    best = []
    for n, (pri, t) in enumerate(cands):
        s = ARTICLE_RE.sub("", _clean(t)).strip(" .")
        if not s or len(s.split()) > 3 or BAD_CUE_RE.search(s) or SECTION_WORD_RE.search(s):
            continue
        if aid not in full and (CB.MIX_PARAM_RE.search(s) or CB.BIGGER_RE.search(s)):
            continue
        names = 0
        if lex is not None:
            named = any(rx.search(s) for rx in lex.values())
            names = 0 if named and (not style_words or s.lower() in style_words) else 1
        best.append((names, pri, len(s.split()) if pri == 2 else 0, len(s) if pri == 2 else 0, n, s))
    return min(best)[5] if best else None


def _enter(s: str) -> str:
    last = s.split()[-1].lower()
    return f"{s} enter" if last.endswith("s") and not last.endswith(("ss", "us", "is")) else f"{s} enters"


# P7 (2026-11-22): what counts as a sound in a section, and how loud an entry or exit is to a listener
SOUND_SUBS = AM.LAYER_FULL + AM.LAYER_HALF + ("V.stack.",)   # instruments, kits, articulations, processed sounds, backing voices
ROLE_SUBS = ("X.role.", "X.answer.")       # a part some instrument plays (a chordal bed, an answer): a sound unless a source carries it
DIP_MAX, DIP_DROP = 2, 4                   # energy dip (assumption, P7 calibrates): energy <= 2 after a fall of >= 4


def salience(aid: str, atom: dict, once: bool = False) -> float:
    """How much a listener notices this atom coming in or going out: the drum kit (5), the bass that owns the low end (4),
    instruments and parts (3), articulations, processed sounds and backing voices (2), the rest (1); a sound the matrix
    puts in only one section is that section's event (+1.5: the gong of the drop, the live drums of the last chorus);
    tension breaks ties."""
    cl = atom.get("claims") or {}
    if _is_kit(aid):
        base = 5.0
    elif aid.startswith(SOUND_SUBS + ROLE_SUBS) and cl.get("low_end") == "owner":
        base = 4.0
    elif aid.startswith(AM.LAYER_FULL + ROLE_SUBS):
        base = 3.0
    elif aid.startswith(SOUND_SUBS):
        base = 2.0
    else:
        base = 1.0
    return base + (1.5 if once and aid.startswith(SOUND_SUBS + ROLE_SUBS) else 0.0) + _tension(atom) / 10


# P7b: how an intro names the signature sound. A pitched lead gets "riff" ("muted trumpet riff"); a name that already says
# its line ("bell melody", "vocal chops"), a drum, a bass, a pad, a drone or a choir stays as it is.
MOTIF_TAIL = frozenset("""melody riff hook motif line lick theme figure ostinato arpeggio arpeggios stabs chops phrase loop chords
    call""".split())
NO_RIFF = frozenset("""drum drums kit percussion gong cymbal cymbals timpani taiko cowbell woodblock tambourine shaker claps snaps
    congas bongos djembe tabla darbuka bodhran bell bells chime chimes bowl bowls pad pads drone bed wash swell swells choir
    strings section orchestra kick snare hats bass 808 sub noise""".split())


def _motif_name(aid: str, atom: dict, s: str) -> str:
    words = [w.lower() for w in s.split()]
    cl = atom.get("claims") or {}
    if (words[-1] in MOTIF_TAIL or set(words) & NO_RIFF or not aid.startswith(("T.inst.", "T.synth.", "T.artic."))
            or _is_kit(aid) or cl.get("low_end") == "owner" or cl.get("register") == "low"):
        return s
    return f"{re.sub(r'(?i)leads$', 'lead', s)} riff"       # 2026-12-22: "a supersaw lead riff", not "a supersaw leads riff"


def _sources(ids: list[str], atoms: dict, absent: set | None = None) -> list[str]:
    """Atoms that make a sound of their own (instruments, kits, articulations, processed sounds, effects, backing voices, and
    P7: the part an X.role / X.answer atom plays), for the "<a> and <b> only" cue. Absences (R.perc.drumless, R.perc.beatless:
    the af-rules sets subtract and free_tempo) are not sources."""
    return [x for x in ids if x in atoms and x.startswith(SOUND_SUBS + ROLE_SUBS) and x not in (absent or set())]


def _carried(x: str, others: list[str], ctx: dict) -> bool:
    """A role atom whose wording names only instruments other sources of the section already are (a chordal bed written as
    'warm Rhodes chords' next to T.inst.rhodes) is the same sound, not one more."""
    lex = instrument_lexicon(ctx["atoms"])
    text = (ctx.get("picked") or {}).get(x) or ctx["phrases"].get(x) or ""
    mine = {n for n, rx in lex.items() if rx.search(text)}
    if not mine:
        return False
    hay = " ".join(y.replace(".", " ").replace("-", " ") + " " + " ".join(A._texts(ctx["atoms"][y])) for y in others).lower()
    return all(lex[n].search(hay) for n in mine)


def _groove_layer(x: str) -> bool:
    """A groove that is a sound of its own (a kit, percussion, a bass pattern): it is named, it enters and goes out. An
    absence (R.perc.drumless, R.perc.beatless) is not a sound: its section says "drums out" (P7f)."""
    return x not in AM.ABSENCE and (_is_kit(x) or x.startswith(("R.kit.", "R.perc.", "R.bass.")))


def view_identity_r(view: dict | None) -> set[str]:
    """The R atoms a genre view's identity lines ask for (their any_of lists)."""
    return {str(x) for need in (view or {}).get("identity") or [] if isinstance(need, dict)
            for x in need.get("any_of") or [] if str(x).startswith("R.")}


def global_grooves(ctx: dict) -> list[str]:
    """P7c (B7): the global R atoms that make the groove from the first bar: the view's identity first, then kits and
    percussion, then the rest (tempo atoms and absences such as R.perc.drumless aside)."""
    m, atoms = ctx["m"], ctx["atoms"]
    if ctx.get("drumless"):
        return []                                   # a drumless song keeps its quiet intro (P7f: the whole song, song_absences)
    ident = view_identity_r(ctx.get("view"))
    gl = [x for x in m["global"] if x in atoms and ((x.startswith("R.") and not x.startswith("R.tempo.") and x not in AM.ABSENCE)
                                                    or _is_kit(x))]
    return sorted(gl, key=lambda x: (x not in ident, not _groove_layer(x), gl.index(x)))


def draft_cue(idx: int, sec: dict, ctx: dict, prev_active: list[str] | None = None) -> tuple[list[str], list[list[str]], str | None]:
    """Cue items drafted from the matrix delta, the atom ids behind each item, and a note (nothing usable, or an energy dip).
    "<a> and <b> only" is used when the section dropped something, keeps one or two sound sources, fewer than the section
    before, and every one of them can be named (a thinned section); P7: also for an energy dip (energy <= DIP_MAX after a
    fall of >= DIP_DROP), naming only the section's own sources. Entries and exits go by salience (a falling section
    leads with its biggest exit, any other with its biggest entry). A cue that came from an X atom's own suno.tag is an
    example and gets a warning."""
    atoms, full = ctx["atoms"], ctx["full"]
    ph = {**ctx["phrases"], **ctx.get("picked", {})}         # the wording the Style uses (picked = matrix phrase, adapted)

    def reject(aid: str, text: str) -> bool:
        # wrong gender, wrong voice part, foreign instrument, drums; P7d: a band or an ensemble the song lacks
        return phrase_problems(text, aid, ctx)[0] <= -5 or bool(_foreign_cue(text, aid, ctx))

    picked: list[tuple[list[str], str]] = []
    examples: dict[str, str] = {}          # cue text -> warning, for cues taken from an X atom's example tag

    def ok(text: str, aid: str) -> bool:
        return aid in full or not (CB.MIX_PARAM_RE.search(text) or CB.BIGGER_RE.search(text))

    def push(ids: list[str], text: str) -> None:
        if text and text.lower() not in {t.lower() for _, t in picked}:
            picked.append((ids, text))

    def tag_items(ids: list[str]) -> list[tuple[list[str], str]]:
        """The atoms' own tags for this kind of section ("[Chorus - belted]"), in the order given; not pushed yet."""
        out = []
        for x in ids:
            tag = str(_suno(atoms[x]).get("tag") or "").strip()
            if not (tag.startswith("[") and tag.endswith("]")):
                continue
            head, parts = CB._tag_parts(tag)
            if AM.section_kind(head) != sec["kind"]:
                continue
            for p in parts:
                if not ok(p, x):
                    continue
                bad = _foreign_cue(p, x, ctx)         # P7d: "voice and one guitar" in a song without a guitar
                if bad:
                    alt = short(x)
                    if alt and alt.lower() != p.lower() and not _foreign_cue(alt, x, ctx):
                        out.append(([x], alt))
                        ctx["notes"].append(f"{sec['name']}：{x} 自带的举例标签 {tag} 里的“{p}”点名了这首没有的 {', '.join(bad)}，"
                                            f"换成它的另一种写法“{alt}”")
                    else:
                        ctx["notes"].append(f"{sec['name']}：{x} 自带的举例标签 {tag} 里的“{p}”点名了这首没有的 {', '.join(bad)}，"
                                            "这一项不进提示")
                    continue
                out.append(([x], p))
                if x[0] == "X":
                    examples[p.lower()] = (f"{sec['name']} 的提示“{p}”来自 {x} 自带的举例标签 {tag}：点名的乐器不一定在这首，"
                                           "不对就在矩阵这一段写 cue")
        return out

    def done(items, note):
        ctx["warnings"].extend(examples[t.lower()] for _, t in items if t.lower() in examples)
        return [t for _, t in items], [i for i, _ in items], note

    lex = instrument_lexicon(atoms)

    def short(x: str) -> str | None:
        # 2026-12-22: how layers enter, how thick and how high the texture sits is not a sound that "enters"
        # ("trades one instrument enters", "just an 808 enters"); a matrix phrase or the atom's own tag still speaks for it
        if x.startswith(("X.entry.", "X.density.", "X.register.")) and x not in ctx["phrases"] and x != "X.density.noise-wash":
            return None
        return short_form(x, atoms[x], ph, full, reject, lex) if x[0] in CUE_DIMS else None

    secs = ctx["m"]["sections"]
    once = {x for x in sec["active"] if x not in ctx["m"]["global"] and sum(x in s["active"] for s in secs) == 1}
    ret = ctx.get("returns")

    def sal(x: str, entering: bool = True) -> float:   # P7b: the signature (matrix returns) coming back is worth one step more
        return salience(x, atoms[x], x in once) + (1.0 if entering and x == ret else 0.0)

    by_sal = (lambda x: (-sal(x), -audible(x, atoms[x])))
    by_sal_out = (lambda x: (-sal(x, False), -audible(x, atoms[x])))
    absent = ctx["absent"]
    # P7f (review M5): a duet's voice parts say who sings (section_tags, _duet_who), never "tenor vocal enters"
    part_cue = ctx.get("gender") == "duet"

    def cued(x: str) -> bool:
        return x in atoms and not (part_cue and x.startswith("V.part."))

    def sound_set(ids: list[str]) -> list[str]:
        src = _sources(ids, atoms, absent)
        return [x for x in src if not (x.startswith(ROLE_SUBS) and _carried(x, [y for y in src if y != x], ctx))]

    sung_here = AM.sung(sec, ctx["vocal_song"], ctx.get("lyric_sung"))
    if idx == 0:
        own = sorted((x for x in sec["own"] if cued(x)), key=by_sal)
        if ret and sec["kind"] == "intro" and ret in sec["active"]:    # P7b: an intro that has the signature names it first
            s = short(ret)
            if s:
                alone = sound_set(sec["active"]) == [ret] and not sung_here
                push([ret], f"{s} alone" if alone else _motif_name(ret, atoms[ret], s))
            else:
                ctx["warnings"].append(f"签名声音 {ret}（矩阵 returns）在 {sec['name']}，但没有 3 个词以内的短名：在矩阵这一段写 cue，"
                                       "或者在 phrases 里给它写一句")
        tags0 = tag_items([x for x in own if x != ret])
        for ids, t in tags0:
            push(ids, t)
        tagged = {ids[0] for ids, _ in tags0}
        for x in own:
            if x in tagged or x == ret or x[0] not in CUE_DIMS:
                continue
            s = short(x)
            if s:
                push([x], s)
        # P7c (B7): the song's groove is there from the first bar ("[Intro - kora riff over Jersey club kicks]"); round 2's
        # intro named only the signature and Suno brought the drums in at 27-42 s. A matrix cue (a drumless intro) wins.
        said = " ".join(t for _, t in picked)
        if (not STOP_RE.search(said) and not DRUM_RE.search(said) and not re.search(r"\balone\b", said)
                and not set(sec["active"]) & AM.ABSENCE):                  # P7f: an intro without drums stays without
            gg = next(((x, s) for x in global_grooves(ctx) if (s := short(x))), None)
            if gg and gg[1].lower() not in said.lower():
                lead = picked[0] if picked else None
                if lead and lead[0][0][0] in "TX" and not _is_kit(lead[0][0]) and not lead[1].endswith(" alone"):
                    picked[0] = (lead[0] + [gg[0]], f"{lead[1]} over {_a(gg[1])}")
                else:
                    picked.insert(0, ([gg[0]], gg[1]))
        items = picked[:MAX_CUE_ITEMS]
        return done(items, None if items or not own else "第一段的原子都没有 3 个词以内的短写法，标签不带提示")
    added = sorted((x for x in sec["added"] if cued(x)), key=by_sal)
    dropped = sorted((x for x in sec["dropped"] if cued(x)), key=by_sal_out)
    if not added and not dropped:
        return [], [], None
    prev = secs[idx - 1] if 0 < idx <= len(secs) else {}
    e0, e1 = prev.get("energy"), sec.get("energy")
    sources = sound_set(sec["active"])
    glob = set(ctx["m"]["global"])
    tags = tag_items(added)
    tagged = {ids[0] for ids, _ in tags}
    # P7c (B8): a section whose own tag says the beat stops ("beat stops") names no drums, no groove and no exits next to it
    # (round 2 wrote "[Break - half-time 808 trap and voice only, beat stops]")
    stopped = any(STOP_RE.search(t) for _, t in tags)
    if stopped:
        sources = [x for x in sources if not _groove_layer(x)]
    # P7f (review M1): a section without drums (R.perc.drumless; R.perc.beatless: no percussion either) does not sound the
    # kit, global or not; its tag says "drums out" and the section after it "drums back", never "drumless enters / out"
    quiet = set(sec["active"]) & AM.ABSENCE
    if quiet:
        sources = [x for x in sources if not (_is_kit(x) or ("R.perc.beatless" in quiet and x.startswith("R.perc.")))]
    # a bed the Style writes under everything ("over a low drone bed", "over a pedal-tone bass") keeps sounding: an "only"
    # picture that leaves it out would contradict the Style (P7)
    beds = [x for x in sec["active"] if x not in sources and re.match(r"(?i)(over|under)\s", ph.get(x) or "")]

    def picture(ids: list[str]) -> str | None:
        """The whole sound of the section, or None when one of its sources has no short name (P7: "kick and voice only"
        next to a chordal bed that cannot be named would contradict itself)."""
        shorts = [short_form(x, atoms[x], ph, full, reject, lex) for x in ids]
        if not all(shorts):
            return None
        if not shorts:
            return "voice only" if sung_here else None
        return (", ".join(shorts) + " and voice only") if sung_here else (" and ".join(shorts) + " only")

    only, note = None, None
    rising = e0 is not None and e1 is not None and e1 > e0     # P7c: a section that climbs is not "thinned"
    if (not stopped and dropped and not beds and not rising and 1 <= len(sources) <= 2
            and len(sources) < len(sound_set(prev_active or []))):
        t = picture(sources)
        if t:
            only = (sources, t)
    if (only is None and not stopped and dropped and e0 is not None and e1 is not None and e1 <= DIP_MAX
            and e0 - e1 >= DIP_DROP and not [x for x in beds if x not in glob]):       # P7c (B8): the stop is the picture
        mine = [x for x in sources if x not in glob or _groove_layer(x)]   # P7c (B7): an "only" keeps the song's kit
        rest = [x for x in sources + beds if x not in mine]
        t = picture(mine) if len(mine) <= 2 else None
        if t:
            only = (mine, t)
            if rest:
                note = (f"能量 {e0}→{e1}，标签按这一段自己的声音写成“{t}”，global 里的 {', '.join(rest)} 在这一段当作退出；"
                        "要它们留着就在矩阵这一段写 cue，要它们真的退出就把它们从 global 挪进各段")
    if only:
        push(only[0], only[1])               # the whole picture of a thinned section goes first
    # P7f (review low 2): an example tag's "<instrument> enters" is not used when that instrument (or its family: a sliding
    # 808 for "bass") already plays: in the section before, in global, or in this section's "only" picture
    pool = [y for y in dict.fromkeys(list(prev_active or []) + list(glob) + (list(only[0]) if only else []))
            if y in atoms and y.startswith(SOUND_SUBS)]
    keep = []
    for ids, t in tags:
        hit = _already_sounding(t, ids[0], pool, ctx) if ENTRY_RE.search(t) else []
        if hit:
            ctx["notes"].append(f"{sec['name']}：{ids[0]} 自带的举例标签里的“{t}”说 {', '.join(hit)} 进来，可它上一段就在、"
                                "是 global 或已在 only 画面里，这一项不进提示")
        else:
            keep.append((ids, t))
    tags = keep

    def vlead(x: str) -> bool:               # how the lead voice sings (delivery, flow, phonation, projection, timbre ...)
        return x[0] == "V" and not x.startswith("V.stack.")

    def groove(x: str) -> bool:              # how the groove moves (kit, meter, accent, micro timing, a drum kit instrument)
        return x[0] == "R" or _is_kit(x)

    def layer(x: str) -> bool:               # a groove change that is a sound of its own: it "enters" and goes "out"
        return _groove_layer(x)              # P7f: an absence is not a layer (no "drumless enters")

    # P7b (C3): the blind test lost "verse and chorus phrase rhythm differ" on all three songs while the tags only said
    # which instruments came and went; what changed in the singing and in the groove now goes before them
    perf = ([t for t in tags if vlead(t[0][0])]
            + [([x], s) for x in added if vlead(x) and x not in tagged and (s := short(x))]
            + ([] if stopped else                      # P7c (B8): the stop says it; a global atom never "enters" (B7)
               [t for t in tags if groove(t[0][0])]
               + [([x], "drums out") for x in added if x in AM.ABSENCE and x not in glob]        # P7f (review M1)
               + [([x], "drums back") for x in dropped if x in AM.ABSENCE]
               + [([x], _enter(s) if layer(x) else s) for x in added
                  if groove(x) and x not in AM.ABSENCE and x not in glob and x not in tagged
                  and not (quiet and _is_kit(x)) and (s := short(x))]
               + [([x], f"{s} out") for x in dropped if layer(x) and not (quiet and _is_kit(x)) and (s := short(x))]))
    events = [t for t in tags if not vlead(t[0][0]) and not groove(t[0][0])]     # the section's own tags ("beat stops")
    if only:
        for ids, t in perf + events:         # a figure or a voice colour on top of the picture; never another sound
            if not layer(ids[0]) and ids[0] not in AM.ABSENCE:       # P7f: the picture already says the drums are out
                push(ids, t)
        for x in added:
            s = short(x)
            if (s and x not in sources and x not in tagged and not vlead(x) and not groove(x)
                    and not x.startswith(SOUND_SUBS + ROLE_SUBS)):
                push([x], _enter(s))
    else:
        for ids, t in perf + events:
            push(ids, t)
        here = {short_form(y, atoms[y], ph, full, reject, lex) for y in sec["active"] if y in atoms and y[0] == "T"}
        before = {short_form(y, atoms[y], ph, full, reject, lex) for y in (prev_active or []) if y in atoms and y[0] == "T"}

        def names_present(x: str, s: str, pool: set) -> bool:   # "music box enters" when the music box already plays
            return x[0] == "X" and any(p and (p.lower() in s.lower() or s.lower() in p.lower()) for p in pool)

        adds = [([x], _enter(s)) for x in added if x not in tagged and x not in glob and not vlead(x) and not groove(x)
                and (s := short(x)) and not names_present(x, s, before | here)]
        drops = [] if stopped else [([x], f"{s} out") for x in dropped if not vlead(x) and not groove(x)   # "rap out" reads as "no voice"
                                    and (s := short(x)) and not names_present(x, s, here)]
        # P7: the more salient of the biggest entry and the biggest exit leads (P7b: on a tie the side the energy moves with:
        # a falling section its exit, any other its entry), the second slot is the most salient of everything left, a tie
        # going to the other side so the tag says both
        falling = e0 is not None and e1 is not None and e1 < e0
        if adds and drops:
            sa, sd = sal(adds[0][0][0]), sal(drops[0][0][0], False)
            lead_drop = sd > sa or (sd == sa and falling)
        else:
            lead_drop = not adds
        lead_side, other = (drops, adds) if lead_drop else (adds, drops)

        def rank(it):
            return (-sal(it[0][0], it in adds), 0 if it in other else 1)

        order = lead_side[:1] + sorted(lead_side[1:] + other, key=rank)
        for ids, t in order + [([x], f"{s} out") for x in dropped if not stopped and groove(x) and not layer(x)
                               and x not in AM.ABSENCE and (s := short(x))]:
            push(ids, t)                     # a groove figure that ends (the snare roll before the drop) comes last
    items = picked[:MAX_CUE_ITEMS]
    return done(items, note if items else "这一段换了原子，但换的原子都没有 3 个词以内的短写法：标签不带提示，要提示就在矩阵写 cue")


def _duet_who(sec: dict, ctx: dict) -> tuple[str | None, list[str]]:
    """P7f (review M5): who sings this section of a duet, from its own voice-part atoms (global ones describe the duet, not
    a section): 'male', 'female' or 'both', as PROMPT-SOP 铁律三 writes it ([Verse 2 - male], [Chorus - both])."""
    glob = set(ctx["m"]["global"])
    ids = [x for x in sec["own"] if x.startswith("V.part.") and x not in glob and x.count(".") >= 2]
    sexes = {g for x in ids for g, names in C.GENDER_PARTS.items() if x.split(".")[2] in names}
    if not sexes:
        return None, []
    return ("both" if len(sexes) > 1 else sexes.pop()), ids


def section_tags(ctx: dict) -> list[dict]:
    out = []
    for i, s in enumerate(ctx["m"]["sections"]):
        if s.get("cue"):
            cue = s["cue"]
            if cue.startswith("[") and cue.endswith("]"):      # a YAML list reaches us as "['a', 'b']" (normalize stringifies it)
                cue = cue[1:-1]
            items = [c.strip().strip("'\"").strip() for c in re.split(r"[,，、]", cue) if c.strip().strip("'\"").strip()]
            if len(items) > TAG_MAX_ITEMS:
                ctx["warnings"].append(f"段落 {s['name']} 的 cue 有 {len(items)} 项：一段的提示和演绎标签合计不超过 3 项（PROMPT-SOP 铁律四）")
            if len(f"{s['name']} - {', '.join(items)}".split()) > 12:
                ctx["warnings"].append(f"段落 {s['name']} 的标签超过 12 个词，check-input 会当成一句话（容易被唱出来）：cue 写短一点")
            src, ids, note = "矩阵 cue", [], None
        else:
            items, ids, note = draft_cue(i, s, ctx, ctx["m"]["sections"][i - 1]["active"] if i else None)
            who, wids = _duet_who(s, ctx) if ctx.get("gender") == "duet" and ctx["vocal_song"] else (None, [])
            if who:                                    # P7f (review M5): a duet's section says who sings first
                rest = [(t, d) for t, d in zip(items, ids) if t.lower() != who][:MAX_CUE_ITEMS - 1]
                items, ids = [who] + [t for t, _ in rest], [wids] + [d for _, d in rest]
            src = "按增减起草" if items else "没有提示"
            # check-input reads a tag of more than 12 words as a sentence (CB-16): keep drafted tags well under that
            while len(items) > 1 and len(f"{s['name']} - {', '.join(items)}".split()) > TAG_MAX_WORDS:
                items, ids = items[:-1], ids[:-1]
        if note:
            ctx["notes"].append(f"{s['name']}：{note}")
        tag = f"[{s['name']} - {', '.join(items)}]" if items else f"[{s['name']}]"
        out.append({"name": s["name"], "tag": tag, "items": items, "ids": ids, "source": src})
    return out


# ------------------------------------------------------------------ lyrics
def lyrics_source(ctx: dict, target: Path) -> tuple[str | None, str | None]:
    project, m = ctx["project"], ctx["m"]
    if m.get("lyrics"):
        p = (project / m["lyrics"]).resolve()
        if not p.exists():
            raise CompileError(f"矩阵的 lyrics 指向 {p}，这个文件不存在")
        text = _read_text(p)
        body = CB._raw_section(text, "lyrics") if CB.SECTION_RE.search(text) else ""
        return (body or text), str(p)
    cards = [target] + [project / "03_suno_inputs" / n for n in ("suno-input.md", "suno-input-A.md")
                        if (project / "03_suno_inputs" / n).resolve() != target.resolve()]
    for c in cards:                                  # the target card first, then the other tier's card (an A card from B)
        if c.exists():
            body = CB._raw_section(_read_text(c), "lyrics")
            if _has_words(CB.COMMENT_RE.sub("", body).split("\n")):    # a card with only tags (an earlier skeleton) has no lyrics
                return body, str(c)
    p = project / "02_brief" / "lyrics.md"
    if p.exists():
        text = _read_text(p)
        sec = CB._raw_section(text, "lyrics") if CB.SECTION_RE.search(text) else ""
        return (sec or text), str(p)
    return None, None


def parse_lyrics(raw: str) -> tuple[list[str], list[dict], list[str]]:
    """HTML comments, sections (one per structure tag; speaker and performance tags stay in the body; [End] dropped),
    and any text before the first tag."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    comments = [c.group(0) for c in CB.COMMENT_RE.finditer(raw)]
    secs: list[dict] = []
    pre: list[str] = []
    for line in CB.COMMENT_RE.sub("", raw).split("\n"):
        s = line.rstrip()
        if CB.TAG_RE.match(s) and not CB.SPEAKER_TAG_RE.match(s) and not CB.PERF_TAG_RE.match(s):
            head, cues = CB._tag_parts(s.strip())
            if head.strip().lower() == "end":
                continue
            secs.append({"tag": s.strip(), "head": head, "cues": cues, "lines": []})
        elif secs:
            secs[-1]["lines"].append(s)
        elif s.strip():
            pre.append(s)
    for sec in secs:
        lines = sec["lines"]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
    return comments, secs, pre


def _has_words(lines: list[str]) -> bool:
    return any(x.strip() and not CB.TAG_RE.match(x) for x in lines)


def _merge_order(n: int, k: int, pairs: list[tuple[int, int]]) -> list[tuple[int | None, int | None]]:
    pi = dict(pairs)
    pj = {j: i for i, j in pairs}
    order, i, j = [], 0, 0
    while i < n or j < k:
        if i < n and i in pi and pi[i] == j:
            order.append((i, j))
            i += 1
            j += 1
        elif i < n and i not in pi:
            order.append((i, None))
            i += 1
        elif j < k and j not in pj:
            order.append((None, j))
            j += 1
        else:                                   # cannot happen with an LCS alignment; never loop forever
            order += [(x, None) for x in range(i, n)] + [(None, y) for y in range(j, k)]
            break
    return order


def build_lyrics(ctx: dict, tags: list[dict], raw: str | None) -> tuple[str, list[dict]]:
    """Lyrics section body (comments first) and one report row per output section."""
    m, warns = ctx["m"], ctx["warnings"]
    secs = m["sections"]
    if not ctx["vocal_song"]:
        skeleton = "\n".join("     " + t["tag"] for t in tags) + "\n     [End]"
        body = ("<!-- 纯器乐：歌词框留空（界面没有 Instrumental 开关，2026-11-12 核对）。下面的段落骨架只作参考，不粘贴；\n"
                "     只放标签会不会出人声未验证，结构不对时才把它当作单变量试一次（PROMPT-SOP 铁律三）。\n" + _comment_safe(skeleton) + " -->")
        keeps = [c for c in parse_lyrics(raw or "")[0] if re.match(r"<!--\s*keep\s*[:：]", c, re.I)]
        if keeps:                                    # P6 review L6: the keep lines of an instrumental card live here too
            body = "\n".join(keeps) + "\n" + body
        if raw and CB.COMMENT_RE.sub("", raw).strip():
            warns.append("配方是纯器乐，歌词来源里的词没有用（Lyrics 正文留空）")
        return body, [{"name": t["name"], "tag": t["tag"], "source": t["source"], "orig": "", "words": False} for t in tags]
    comments, lsecs, pre = parse_lyrics(raw or "")
    stale = [c for c in comments if re.match(r"<!--\s*设置说明", c)]
    if stale:
        comments = [c for c in comments if c not in stale]
        ctx["notes"].append(f"没搬原卡的 {len(stale)} 条“设置说明”注释：它们说的是旧卡的 Settings，新卡的 Settings 按矩阵写")
    rows = []
    blocks = []
    if lsecs and not any(_has_words(s["lines"]) for s in lsecs):
        warns.append("歌词来源里只有段落标签、没有词：check-input 会报缺歌词；把词写进 02_brief/lyrics.md 或矩阵 lyrics 指的文件")
    if not lsecs:
        warns.append("没有找到歌词（矩阵 lyrics、现有输入卡的 Lyrics、02_brief/lyrics.md 都没有）：只出了段落标签骨架，check-input 会报缺歌词，这是对的")
        for t in tags:
            blocks.append(t["tag"])
            rows.append({"name": t["name"], "tag": t["tag"], "source": t["source"], "orig": "", "words": False})
    else:
        if pre:
            warns.append(f"歌词第一个段落标签前面有 {len(pre)} 行文字：原样放在最前面，确认要不要")
            blocks.append("\n".join(pre))
        pairs, _, _ = AM.match_sections(secs, [s["head"] for s in lsecs])
        for i, j in _merge_order(len(secs), len(lsecs), pairs):
            if i is not None:
                t, s = tags[i], secs[i]
                lines = lsecs[j]["lines"] if j is not None else []
                sung = AM.sung(s, True)
                if j is None and sung:
                    warns.append(f"段落 {s['name']} 要唱，但歌词里没有这一段：只写了标签")
                if j is not None and s.get("vocal") is False and _has_words(lines):
                    warns.append(f"段落 {s['name']} 在矩阵里写了 vocal: false，歌词里却有词：词照样保留，确认一下")
                blocks.append("\n".join([t["tag"]] + lines))
                rows.append({"name": s["name"], "tag": t["tag"], "source": t["source"],
                             "orig": lsecs[j]["tag"] if j is not None else "", "words": _has_words(lines)})
            else:
                ls = lsecs[j]
                warns.append(f"歌词段落 {ls['tag']} 在矩阵里没有对应的段：按原标签保留；要编进矩阵就加一段 name: {ls['head']}")
                blocks.append("\n".join([ls["tag"]] + ls["lines"]))
                rows.append({"name": ls["head"], "tag": ls["tag"], "source": "原歌词标签（矩阵里没有）", "orig": ls["tag"],
                             "words": _has_words(ls["lines"])})
    text = "\n\n".join(b for b in blocks if b) + "\n[End]"
    if comments:
        text = "\n".join(comments) + "\n\n" + text
    return text, rows


# ------------------------------------------------------------------ Style
def style_items(ctx: dict) -> list[dict]:
    """Style-channel atoms: strong or request with text, or any atom with an explicit matrix phrase."""
    atoms, m, ph = ctx["atoms"], ctx["m"], ctx["phrases"]
    ids = list(m["used"]) + [x for x in ph if x in atoms and x not in m["used"]]
    out = []
    for n, x in enumerate(ids):
        a = atoms[x]
        s = _suno(a)
        texts = A._texts(a)
        if x in ph:
            phrase, explicit = ctx["picked"].get(x) or ph[x], True
        elif (s.get("control") in ("strong", "request") or (s.get("control") == "weak" and x in ctx["anchors"])) and texts:
            # weak atoms stay out unless the user asked for them (locks) or they hold the song up (anchors): suona, throat drone
            if x.startswith("H.mode.") and m.get("key_in_style"):
                continue                      # the key goes after the tempo once (render_style), not as a sentence of its own
            if x not in ctx["picked"]:
                if x in ctx["unpicked"]:
                    ctx["warnings"].append(f"{x} 没写进 Style：{ctx['unpicked'][x]}")
                continue
            phrase, explicit = ctx["picked"][x], False
        else:
            continue
        phrase = _clean(phrase).rstrip(".")
        raw = phrase
        # P7f (review low 5): the lead-voice atoms that open the voice sentence (global, or in every verse and chorus) get
        # no place words ("bright vocals in the verses and choruses" pushed the genre to word 26)
        head_voice = x[0] == "V" and not x.startswith(("V.stack.", "V.fx.", "V.role.")) and _voice_class(x, ctx) == "head"
        if not explicit and not SECTION_WORD_RE.search(phrase) and not head_voice:
            phrase += where_phrase(x, ctx)              # P7c (A1): where it plays, from the matrix
        out.append({"aid": x, "phrase": phrase, "raw": raw, "explicit": explicit, "n": n, "placed": phrase != raw,
                    "score": (2.0 if x in ctx["anchors"] else 0.0) + audible(x, a)})
    return out


def order_items(items: list[dict], vocal_song: bool) -> list[dict]:
    def key(it):
        return (-it["score"], FAMILY_RANK[_ifam(it)], _vsub(it["aid"]) if it["aid"][0] == "V" else 0, it["n"])

    # the voice reads part, timbre, ..., flow, ..., stack: the lead voice before the choir behind it, whatever the scores
    voice = sorted([i for i in items if i["aid"][0] == "V"], key=lambda it: (_vsub(it["aid"]), -it["score"], it["n"])) if vocal_song else []
    prod = sorted([i for i in items if i["aid"][0] == "P"], key=key)
    rest = sorted([i for i in items if i["aid"][0] not in "VP" or (i["aid"][0] == "V" and not vocal_song)], key=key)
    return voice + rest + prod


def _is_bed(aid: str, atom: dict, phrase: str) -> bool:
    cl = atom.get("claims") or {}
    return (aid.startswith("X.role.") or phrase.lower().startswith("over ")
            or (aid[0] == "T" and (cl.get("register") == "low" or cl.get("low_end") == "owner")))


def _group(items: list[dict]) -> list[list[dict]]:
    groups, cur = [], []
    for it in items:
        if cur and (_ifam(cur[-1]) != _ifam(it) or len(cur) == 3):
            groups.append(cur)
            cur = []
        cur.append(it)
    if cur:
        groups.append(cur)
    return groups


VOCAL_TAIL_RE = re.compile(r"^(?P<w>[a-z][a-z' -]*?)\s+(?:(?:fe)?male\s+)?vocals?$", re.I)


def merge_voice(items: list[dict]) -> list[dict]:
    """'warm vocal' + 'female alto vocal' + 'rap vocal' -> 'warm female alto rap vocal': timbre words go in front of the
    voice part, delivery and flow words just before 'vocal'. Merged items keep their place in coverage (merged_into)."""
    part = next((i for i in items if i["aid"].startswith("V.part.") and re.search(r"\bvocals?$", i["phrase"], re.I)), None)
    if part is None:
        return items
    pword = part["aid"].split(".")[2] if part["aid"].count(".") >= 2 else ""
    front, back, out = [], [], []
    for i in items:
        mt = VOCAL_TAIL_RE.match(i["phrase"]) if i is not part else None     # a matrix phrase like "rap vocal" merges too
        w = mt.group("w") if mt else None
        if w is None and i is not part and i["aid"].startswith("V.timbre."):      # 2026-12-22: "raspy lead voice" folds like "raspy vocal"
            mv = re.match(r"(?i)^(?P<w>[a-z][a-z' -]*?)\s+voice$", i["phrase"])
            w = mv.group("w") if mv else None
        if w and i["aid"].startswith("V.timbre."):
            w = re.sub(r"(?i)\s+lead$", "", w)
        ws = i["phrase"].split()
        if (w is None and i is not part and i["aid"].startswith("V.timbre.") and len(ws) >= 2
                and ws[-1].lower().replace("contralto", "alto") == pword):
            w = " ".join(ws[:-1])                # P7b: "breathy soprano" next to the soprano part -> "breathy female soprano vocal"
        if w is not None:                        # P7b: the part phrase already says the gender ("bright female lead vocal")
            w = _clean(GENDER_F_RE.sub("", GENDER_M_RE.sub("", w))) or None
        if w and i["aid"].startswith("V.timbre."):
            front.append(w)
            i["merged_into"] = part["aid"]
            continue
        if w and mt and i["aid"].startswith(("V.flow.", "V.delivery.")):
            back.append(w)
            i["merged_into"] = part["aid"]
            continue
        out.append(i)
    if front or back:
        merged = dict(part)
        ph = re.sub(r"(\s*)(vocals?)$", lambda g: (" " + " ".join(back) if back else "") + g.group(1) + g.group(2), part["phrase"], flags=re.I) \
            if back else part["phrase"]
        merged["phrase"] = " ".join(front + [ph]) if front else ph
        out = [merged if i is part else i for i in out]
    return out


def merge_heads(g: list[dict], phr: list[str]) -> list[str]:
    """P7: lead-voice phrases next to each other that end in the same noun say it once: 'speech-like delivery' + 'talk-rap
    delivery' -> 'speech-like and talk-rap delivery' (vocal and vocals count as one noun). Backing voices, roles and the
    voice part keep their own phrase. Merged items keep their place in coverage (merged_into)."""
    def lead(n: int) -> bool:
        return g[n]["aid"][0] == "V" and not g[n]["aid"].startswith(("V.stack.", "V.role.", "V.part."))

    def head(p: str) -> str | None:
        w = p.split()
        return _sing(w[-1].lower()) if len(w) >= 2 and re.fullmatch(r"[a-z][a-z'-]*", w[-1].lower()) else None

    out, k = [], 0
    while k < len(phr):
        h = head(phr[k]) if lead(k) else None
        j = k + 1
        while h and j < len(phr) and lead(j) and head(phr[j]) == h:
            j += 1
        if j - k < 2:
            out.append(phr[k])
            k += 1
            continue
        nouns = [p.split()[-1] for p in phr[k:j]]
        noun = next((w for w in nouns if _plural(w.lower())), nouns[-1])
        mods = [" ".join(p.split()[:-1]) for p in phr[k:j]]
        mods = mods[:1] + [ARTICLE_RE.sub("", x) for x in mods[1:]]
        out.append(f"{', '.join(mods[:-1])} and {mods[-1]} {noun}")
        for n in range(k + 1, j):
            g[n]["merged_into"] = g[k]["aid"]
        k = j
    return out


# ------------------------------------------------------------------ P7c: where an atom plays, and the Style in whole sentences
# P7 round 2 (2026-11-22): the compiled Style lost "fresher" where a hand-written Style from the same atoms and the same
# matrix won. The hand Styles read as five whole sentences: who sings and how the verses turn into the hook; the genre with
# its tempo and groove; the signature and its answers first, then the other sounds with where they play; the feeling and
# the song's events; one mix sentence. render_style writes that shape from the matrix.
MOST_SUNG = 0.75            # A1: an atom in at least this share of the sung sections plays throughout (no place words)
MIN_WORDS = 4               # A2: a shorter sentence joins its neighbour ("Instrumental only." is the one exception)
STYLE_TARGET = (380, 560)   # A6: the length of the hand-written Styles of round 2 (a note outside it, never a cut)
GENRE_START_MAX = 20        # P7b C1, P7c: the genre starts within the first 20 words (the arc voice sentence is 15-19 words)
LABEL_RX = (("drop", re.compile(r"^drop", re.I)), ("build", re.compile(r"^build", re.I)),
            ("breakdown", re.compile(r"^breakdown", re.I)), ("solo", re.compile(r"^solo|\ssolo$", re.I)))
KIND_LABEL = {"verse": "verse", "chorus": "chorus", "pre": "pre-chorus", "post": "post-chorus", "bridge": "bridge",
              "intro": "intro", "outro": "outro"}
MAIN_LABELS = ("verse", "chorus", "drop", "bridge")
EDGE_LABELS = ("intro", "outro")
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth")
COUNT_WORDS = {2: "two", 3: "three", 4: "four"}
STOP_RE = re.compile(r"\b(?:beat|drums?|kit|groove|rhythm)\s+(?:stops?|cuts?\s+out|drops?\s+out)\b|"
                     r"\b(?:drumless|beatless|a\s*cappella|acapella|tacet|no\s+drums)\b", re.I)
VERB_RE = re.compile(r"\b(?:answer(?:s|ing)?|echo(?:es|ing)?|respond(?:s|ing)?|repl(?:y|ies|ying)|call(?:s|ing)|"
                     r"punctuat(?:e|es|ing)|trad(?:e|es|ing)|doubl(?:e|es|ing)|shadow(?:s|ing)?|mark(?:s|ing)?|"
                     r"weav(?:e|es|ing)|fill(?:s|ing)|alternat(?:e|es|ing)|cut(?:s|ting)?\s+in|"
                     r"restat(?:e|es|ing)|repeating|landing|answered)\b", re.I)
# P7c round 2 follow-up (B): a verse side that raps or speaks makes the signature answer "the rap"; P7f (review low 4): a
# deadpan delivery is sung (post-punk, pop, rock), so deadpan on its own answers "the vocal"
RAP_SUBS = ("V.flow.rap", "V.flow.talk-rap", "V.phonation.speech-like", "V.delivery.spoken-word")
# P7c follow-up (A): ensembles the instrument lexicon has no word for; a mix wording that names one the song lacks is skipped
ENSEMBLE_RX = {"band": re.compile(r"\bband\b", re.I), "ensemble": re.compile(r"\bensemble\b", re.I),
               "quartet": re.compile(r"\bquartet\b", re.I), "rhythm section": re.compile(r"\brhythm\s+section\b", re.I)}
# P7c follow-up (C): where a whole-song build is headed ("crescendo into the chorus"), to point it at the song's peak
BUILD_TARGET_RE = re.compile(r"\b(into|to|toward|towards)\s+(?:the\s+|each\s+|every\s+)?(?:(?:last|final|first|second|third|next)\s+)?"
                             r"(?:chorus(?:es)?|drops?|bridge|hook|climax|peak|end)\b", re.I)
BUILD_RE = re.compile(r"\b(?:build(?:s|ing)?|crescendo(?:s|ing)?)\b|\b(?:swell(?:s|ing)?|ris(?:e|es|ing))\s+(?:into|to|toward)\b|"
                      r"\bramp(?:s|ing)?\s+up\b", re.I)
BEAT_WORD_RE = re.compile(r"\b(?:beat|drums?|kit|kicks?|snares?|hi-?hats?|808|trap|groove|percussion)\b", re.I)
CHORUS_WORD_RE = re.compile(r"\b(?:chorus(?:es)?|hooks?|refrains?)\b", re.I)
COUNT_HEADS = frozenset("""kick snare beat groove pulse shuffle feel swing backbeat pattern rhythm bounce stomp loop riff melody
    line hook drone arpeggio ostinato figure motif chorus vamp roll build break fill sub mix stab crescendo swell rise lift
    climb sound tone""".split())
DETERMINERS = frozenset("a an the one two three four each every its their his her this that these those some no".split())
CLUB_RE = re.compile(r"\b(?:club|house|edm|techno|trance|disco|dubstep|garage|electro|rave|jersey|dance|dj)\b", re.I)
CODE_RE = re.compile(r"^[A-Z][A-Z0-9]*-?\d+[A-Z0-9]*$")          # a bare model code: SP-1200, TB-303, MPC60
MIX_HEAD_RE = re.compile(r"\b(?:recording|production|sound|acoustics|ambience|atmosphere)$|"
                         r"\b(?:room|hall|church|cathedral|studio|booth|chamber|temple|stadium|arena|cave)\b", re.I)
MANNER_SUBS = ("V.phonation.", "V.projection.", "V.delivery.", "V.flow.", "V.timing.", "V.breath.", "V.ornament.")
PLACE_ORDER = ("intro", "verse", "pre-chorus", "build", "chorus", "post-chorus", "drop", "break", "instrumental break",
               "breakdown", "solo", "bridge", "outro")
MOOD_STOP = frozenset("""a an the and or of in on into to at with that then every each its their from by for as over under
    before after one two is are be last first final""".split())
MOOD_STRUCT = frozenset("verse verses chorus choruses hook hooks line lines song part bridge intro outro".split())
DEDUPE_LINE = "Style 去重（同一个意思只写一次）："      # the card header line check-input's AM-06 reads (P7c A5)


def _plural_label(lab: str) -> str:
    return lab + ("es" if lab.endswith(("s", "sh", "ch", "x")) else "s")


def _place_label(sec: dict, sung: bool) -> str | None:
    """What a listener calls a section: verse, chorus, pre-chorus, bridge, drop, build, break ('instrumental break' when
    nobody sings in it), intro, outro. None for a section the Style cannot point at (kind other)."""
    head = re.split(r"\s[-–—]\s*", str(sec.get("name") or "").strip(), maxsplit=1)[0].strip()
    for lab, rx in LABEL_RX:
        if rx.search(head):
            return lab
    if sec["kind"] == "break":
        return "break" if sung else "instrumental break"
    return KIND_LABEL.get(sec["kind"])


def _sung_map(ctx: dict) -> dict[int, bool]:
    return {s["index"]: AM.sung(s, ctx["vocal_song"], ctx.get("lyric_sung")) for s in ctx["m"].get("sections") or []}


def throughout(aid: str, ctx: dict) -> bool:
    """Global, in every section, or in at least MOST_SUNG of the sung sections (P7c A1: no place words for it)."""
    m = ctx["m"]
    secs = m.get("sections") or []
    if aid in m.get("global", []) or not secs:
        return True
    on = [s for s in secs if aid in s["own"]]
    if len(on) == len(secs):
        return True
    sung = _sung_map(ctx)
    n = sum(sung.values())
    return bool(n) and sum(1 for s in on if sung[s["index"]]) >= MOST_SUNG * n


def where_phrase(aid: str, ctx: dict) -> str:
    """P7c (A1): where a section atom plays, computed from the matrix, never from its wording: ' in the verses', ' in the
    second verse', ' on the drop', ' in the bridge', ' before the last chorus', ' on the hook' (a voice atom in every
    chorus), at most two places (pre-choruses and builds give way to the verses, choruses, drops and bridges, then the
    intro and outro). Nothing for the signature (matrix returns), for an atom that plays throughout (global, every
    section, MOST_SUNG of the sung sections) or for a place the words cannot say (two of four choruses, in the middle)."""
    m = ctx["m"]
    secs = m.get("sections") or []
    if not secs or aid == ctx.get("returns") or throughout(aid, ctx):
        return ""
    sung = _sung_map(ctx)
    lab = {s["index"]: _place_label(s, sung[s["index"]]) for s in secs}
    on = [s for s in secs if aid in s["own"]]
    if not on or any(lab[s["index"]] is None for s in on):
        return ""
    chorus_ix = [s["index"] for s in secs if s["kind"] == "chorus"]
    if len(on) == 1 and len(chorus_ix) > 1 and lab[on[0]["index"]] not in MAIN_LABELS:
        nxt = next((s for s in secs if s["index"] > on[0]["index"]), None)
        if nxt is not None and nxt["index"] == chorus_ix[-1]:
            return " before the last chorus"
    parts = []
    for name in dict.fromkeys(lab[s["index"]] for s in on):
        of = [s["index"] for s in secs if lab[s["index"]] == name]
        mine = [s["index"] for s in on if lab[s["index"]] == name]
        if mine == of:
            say = _plural_label(name) if len(of) > 1 else name
        elif len(mine) == 1:
            k = of.index(mine[0])
            if k == len(of) - 1 and (name in ("chorus", "drop") or len(of) > 2):   # "second verse", "last chorus"
                say = f"last {name}"
            elif k < len(ORDINALS):
                say = f"{ORDINALS[k]} {name}"
            else:
                return ""
        elif mine == of[:len(mine)] and len(mine) in COUNT_WORDS:
            say = f"first {COUNT_WORDS[len(mine)]} {_plural_label(name)}"
        elif mine == of[-len(mine):] and len(mine) in COUNT_WORDS:
            say = f"last {COUNT_WORDS[len(mine)]} {_plural_label(name)}"
        else:
            return ""                      # two of four choruses, in the middle: the section tags say which
        parts.append((name, say))
    for keep in (MAIN_LABELS + EDGE_LABELS, MAIN_LABELS):
        if len(parts) > 2:
            parts = [p for p in parts if p[0] in keep] or parts
    if not parts or len(parts) > 2:
        return ""
    parts.sort(key=lambda p: (p[1].startswith("last "),               # "verses and first three choruses", "bridge and last chorus"
                              PLACE_ORDER.index(p[0]) if p[0] in PLACE_ORDER else len(PLACE_ORDER)))
    if aid.startswith("V.") and parts == [("chorus", "choruses")]:
        return " on the hook"
    preps = ["on the" if name == "drop" else "in the" for name, _ in parts]
    if len(parts) == 2 and preps[0] == preps[1]:
        return f" {preps[0]} {parts[0][1]} and {parts[1][1]}"
    return " " + " and ".join(f"{p} {say}" for p, (_, say) in zip(preps, parts))


def _a(phrase: str) -> str:
    """'a four-on-the-floor kick', 'a belted chorus', 'a deep sub': an article for a singular countable head noun."""
    p = phrase.strip()
    if not p:
        return p
    first = p.split()[0]
    if first.lower() in DETERMINERS or first[:1].isdigit() or CODE_RE.match(first):
        return p
    head = HEAD_CUT_RE.sub("", " ".join(_clause_cut(p.split()))).strip(" ,") or p    # the noun before any clause
    last = re.sub(r"[^a-z-]", "", head.split()[-1].lower())
    if last not in COUNT_HEADS:
        return p
    an = re.match(r"(?i)(?:[aeio]|u(?!ni|se|su|ku))", first) and not re.match(r"(?i)one|once|eu", first)
    return ("an " if an else "a ") + p


def _a_code(code: str) -> str:
    return ("an " if code[:1].upper() in "AEFHILMNORSX" else "a ") + code


def _club_view(ctx: dict) -> bool:
    """A club or dance view by its id (dance-pop-house, kr-rap-jersey-club-dj-remix, trot-edm-oneshot ...). Not the label: a
    family view's label lists its sub-genres ("流行（含 synth-pop、indie pop、dance-pop）")."""
    v = ctx.get("view") or {}
    return bool(CLUB_RE.search(" ".join(str(x or "") for x in (ctx.get("view_id"), v.get("legacy_template")))))


def _stem(w: str) -> str:
    w = w.lower().strip("'-")
    for suf in ("ping", "ped", "ting", "ted", "ing", "ed", "es", "s", "er", "y"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]
            break
    if len(w) > 3 and w[-1] == w[-2]:
        w = w[:-1]
    return w


def _content(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z][a-z'-]*", (text or "").lower()) if w not in MOOD_STOP and w not in MOOD_STRUCT]


def _rich_name(aid: str, base: str, ctx: dict) -> str:
    """The signature's fullest name: the atom's longest own wording (5 words at most, no clause) that holds the wording the
    Style uses: 'a lone plucked bell melody' for 'bell melody', 'pitched vocal chops' for 'vocal chops'."""
    want, best = _clean(base).lower(), _clean(base)
    for t in A._texts(ctx["atoms"][aid]):
        t = adapt_phrase(_clean(t), ctx)
        if (len(t.split()) > 5 or want not in t.lower() or "," in t or HEAD_CUT_RE.search(t) or VERB_RE.search(t)
                or phrase_problems(t, aid, ctx)[0] <= -5):
            continue
        if len(t.split()) > len(best.split()):
            best = t
    return best


def _signature_text(it: dict, ctx: dict, txt) -> tuple[str, str | None]:
    """P7c (A4): the signature (matrix returns) as noun + verb + object at the head of its sentence: the matrix phrase as
    written; else a wording of the atom's own with a verb in it ('a talk-box lead answering the hooks'); else its fullest
    name, a riff for a pitched lead, answering the vocal ('a kora riff answering the vocal'; 'every line' when the name is
    itself a voice; no verb in an instrumental). Returns (text, the name alone when the verb is ours or missing)."""
    aid, atom = it["aid"], ctx["atoms"][it["aid"]]
    if it["explicit"] or VERB_RE.search(it["raw"]):
        t = txt(it)
        return t, (None if VERB_RE.search(t) else t)
    own = next((adapt_phrase(_clean(t), ctx) for t in A._texts(atom)
                if VERB_RE.search(t) and phrase_problems(t, aid, ctx)[0] > -5 and len(t.split()) <= 10), None)
    if own:
        return own, None
    name = ARTICLE_RE.sub("", _rich_name(aid, it["raw"], ctx))
    name = _a(_bass_line(aid, atom, _motif_name(aid, atom, name)))
    if not ctx["vocal_song"]:
        return name, name
    obj = "every line" if re.search(r"(?i)\bvo(?:cal|ice)", name) else answer_object(ctx)
    return f"{name} answering {obj}", name


def _bass_line(aid: str, atom: dict, s: str) -> str:
    """P7f (review low 11): a bass signature is a line, not a riff and not a bare name ("Slap bass answering the rap"):
    'slap bass' -> 'slap bass line' (then 'a slap bass line answering the rap'). A drum, a name that already says its line
    and a non-instrument atom stay."""
    words = [w.lower() for w in s.split()]
    if (not words or words[-1] in MOTIF_TAIL or _is_kit(aid) or not aid.startswith(("T.inst.", "T.synth.", "T.artic."))):
        return s
    if set(words) & {"bass", "808", "sub"} or (atom.get("claims") or {}).get("low_end") == "owner":
        return f"{s} line"
    return s


def answer_object(ctx: dict) -> str:
    """P7c follow-up (B): what an answer answers when its own wording does not say: 'the rap' when the verse side raps or
    speaks (RAP_SUBS in the verses, global atoms included; the whole song when it has no verse), else 'the vocal'."""
    m = ctx["m"]
    secs = m.get("sections") or []
    verses = [s for s in secs if s["kind"] == "verse"] or secs
    pool = set(m.get("global") or []) | {x for s in verses for x in s["own"]}
    said = [x for x in pool if x.startswith(RAP_SUBS)]
    # 2026-12-22: spoken-sounding singing in a tango or a ballad is not rap; writing "the rap" there would ask for one
    if said and not any(x.startswith("V.flow.") for x in said):
        where = f"{ctx.get('view_id') or ''} {ctx.get('genre') or ''}".strip()
        if where and not re.search(r"(?i)rap|trap|drill|hip-?hop|phonk|grime|boom", where):
            return "each spoken line"
    return "the rap" if said else "the vocal"


def _gear_text(it: dict, ctx: dict, text: str) -> str:
    """A bare model code ('SP-1200') is not a sound on its own: 'a dusty sampler tone from an SP-1200' (the atom's other
    wording), the code alone when there is none."""
    if not CODE_RE.match(text.strip()):
        return text
    alt = next((adapt_phrase(_clean(t), ctx) for t in A._texts(ctx["atoms"][it["aid"]])
                if text.strip().lower() not in t.lower() and len(t.split()) >= 2), None)
    return f"{alt} from {_a_code(text.strip())}" if alt else text


def _vocal_hook(it: dict, ctx: dict) -> bool:
    """An M.hook atom that is the sung hook ('a one-note chanted hook'), not an instrument's ('a fuzz guitar riff answers
    every chorus') or a drum's ('handclaps on every offbeat in the chorus')."""
    t = it["raw"]
    return (it["aid"].startswith("M.hook.") and CHORUS_WORD_RE.search(t) is not None and not BEAT_WORD_RE.search(t)
            and not any(rx.search(t) for rx in instrument_lexicon(ctx["atoms"]).values()))


def _voice_class(aid: str, ctx: dict) -> str:
    """head (global, or in every verse and every chorus), verse (every verse, no chorus), chorus (every chorus, no verse)
    or event (anything else) for a lead-voice atom (P7c A3)."""
    m = ctx["m"]
    if aid in m["global"]:
        return "head"
    secs = m["sections"]
    vs = [s for s in secs if s["kind"] == "verse"]
    cs = [s for s in secs if s["kind"] == "chorus"]
    inv, inc = sum(aid in s["own"] for s in vs), sum(aid in s["own"] for s in cs)
    if vs and cs:
        if inv == len(vs) and inc == len(cs):
            return "head"
        if inv == len(vs) and not inc:
            return "verse"
        if inc == len(cs) and not inv:
            return "chorus"
        return "event"
    return "head" if throughout(aid, ctx) else "event"


ARC_NOUNS = frozenset({"rap", "talk-rap", "scat", "chant", "falsetto", "beatbox", "yodel"})   # a manner word that is a noun


def _arc_text(items: list[dict]) -> str:
    """The verse side or the chorus side of the arc: 'rap vocal' gives 'rap', other wordings stay ('speech-like delivery');
    the bare words go first ('deadpan and speech-like delivery'). P7f (review M3): bare words with no noun left keep one
    ('whispered vocals', 'soft-sung vocals', never 'breaks into whispered on the hook'); 'rap' is a noun of its own."""
    items = sorted(items, key=lambda i: (_vsub(i["aid"]), i["n"]))
    words, nps, np_items = [], [], []
    for i in items:
        mt = VOCAL_TAIL_RE.match(i["raw"]) if i["aid"].startswith(MANNER_SUBS) else None   # a timbre keeps "vocals"
        if mt:
            words.append(mt.group("w"))
        else:
            nps.append(i["raw"])
            np_items.append(i)
    if len(nps) > 1:
        nps = merge_heads(np_items, nps)
    if words and not nps and any(w.split()[-1].lower() not in ARC_NOUNS for w in words):
        words[-1] += " vocals"
    return _join(words + nps)


def _voice_head(head: list[dict], ctx: dict, txt, said_elsewhere: bool = False) -> str:
    """Who sings: '<timbre> <language> <gender> <part> vocal' ('Bright Korean male tenor vocal'). Timbre and manner words
    of the form '<w> vocal' fold into the voice-part phrase (merge_voice) or, without one, into one head ('warm Korean
    female vocal', P7: no more 'Korean female vocal, warm vocal'); without either the language goes in front of the
    phrase that says the gender ('a low Korean male voice'). The gender is said once in the whole voice sentence."""
    m = ctx["m"]
    lang = LANG_WORD.get(lang_code(ctx.get("language")) or "") if m.get("language_in_style") else None
    gword = {"female": "female", "male": "male"}.get(ctx.get("gender") or "")
    duet = ctx.get("gender") == "duet" and not any("duet" in i["phrase"].lower() for i in head)
    merged = merge_voice(head)
    phr = [txt(i) for i in merged]
    if duet:
        lead = f"a {lang + ' ' if lang else ''}male and female duet"
        return _join([lead] + merge_heads(merged, phr)) if phr else lead
    gendered = [n for n, (t, i) in enumerate(zip(phr, merged))
                if (GENDER_F_RE.search(t) or GENDER_M_RE.search(t)) and not i["aid"].startswith(("V.stack.", "V.role."))]
    said = bool(gendered) or said_elsewhere
    part = next((n for n, i in enumerate(merged) if i["aid"].startswith("V.part.") and re.search(r"\bvocals?$", phr[n], re.I)), None)
    if part is None:
        fold = [(n, VOCAL_TAIL_RE.match(t)) for n, t in enumerate(phr)]
        fold = [(n, mt.group("w")) for n, mt in fold if mt and merged[n]["aid"].startswith(("V.timbre.", "V.flow.", "V.delivery.",
                                                                                             "V.phonation.", "V.register."))]
        if not fold and gendered and lang and not merged[gendered[0]]["explicit"]:   # a matrix phrase stays as written
            g = gendered[0]
            phr[g] = re.sub(r"(?<![a-z])((?:fe)?male|wom[ae]n|m[ae]n|girls?|boys?)(?![a-z])", lang + r" \1", phr[g], count=1,
                            flags=re.I)
            return _join(merge_heads(merged, phr))
        if not fold and phr and (lang or (gword and not said)):          # "Korean vocal, a male rap vocal up front"
            return _clean(f"{lang or ''} {gword if not said else ''} vocal") + ", " + _join(merge_heads(merged, phr))
        if fold or lang or gword:
            front = [w for n, w in fold if merged[n]["aid"].startswith("V.timbre.")]
            back = [w for n, w in fold if not merged[n]["aid"].startswith("V.timbre.")]
            # 2026-12-22: folding drops the gender word of the folded phrase ("breathy female vocals" -> "breathy"), so only
            # a gendered phrase that stays on its own counts as having said it; "smoky lead" + male -> "smoky male lead vocal"
            still = said_elsewhere or any(n not in {f for f, _ in fold} for n in gendered)
            keep_g = gword if gword and not still else ""
            lead_w = "lead" if any(w.lower().endswith(" lead") for w in front) else ""
            front = [re.sub(r"(?i)\s+lead$", "", w) for w in front]
            core = _clean(" ".join(front + [lang or "", keep_g] + back + [lead_w, "vocal" if fold else "vocals"]))
            for n, _ in fold:
                merged[n]["merged_into"] = "voice"
            gone = {n for n, _ in fold}
            rest = [(merged[n], t) for n, t in enumerate(phr) if n not in gone]
            return _with(core, merge_heads([i for i, _ in rest], [t for _, t in rest]))
        return _join(merge_heads(merged, phr))
    t = phr[part]
    if lang and re.search(r"(?<![a-z])(?:fe)?male(?![a-z])", t, re.I):
        t = re.sub(r"(?<![a-z])((?:fe)?male)(?![a-z])", lang + r" \1", t, count=1, flags=re.I)
    elif lang or (gword and not said):
        t = _clean(f"{lang or ''} {gword if not said else ''} {t}")
    rest = [(i, p) for n, (i, p) in enumerate(zip(merged, phr)) if n != part]
    return _with(t, merge_heads([i for i, _ in rest], [p for _, p in rest]))


def _with(core: str, extras: list[str]) -> str:
    """'Korean female mezzo vocal with melismatic runs': what else the whole-song voice does hangs on 'with'."""
    return f"{core} with {_join(extras)}" if extras else core


def _voice_sentence(V: list[dict], hooks: list[dict], ctx: dict, txt) -> tuple[str, list[str]]:
    """P7c (A3): the voice sentence with the verse-to-chorus arc built from the matrix's V atoms:
    '<head>, <verse side> in the verses that breaks into <chorus side> on the hook', '<head> with a belted chorus and a
    one-note chanted hook' (no verse side), '<head>, <verse side> in the verses' (no chorus side). A sung hook atom joins it;
    backing voices and effects that play throughout or in every verse or chorus close it; a voice atom of one section (or
    one the words cannot place) goes to the events sentence with its place. Returns (sentence, event texts)."""
    lead = [i for i in V if not i["aid"].startswith(("V.stack.", "V.fx.", "V.role."))]
    other = [i for i in V if i not in lead]
    cls = {id(i): _voice_class(i["aid"], ctx) for i in lead}
    head = [i for i in lead if cls[id(i)] == "head"]
    vv = [i for i in lead if cls[id(i)] == "verse"]
    vc = [i for i in lead if cls[id(i)] == "chorus"]
    events = [txt(i) for i in lead if cls[id(i)] == "event"]
    s = _voice_head(head, ctx, txt, any(GENDER_F_RE.search(i["raw"]) or GENDER_M_RE.search(i["raw"]) for i in vv + vc))
    vtext, ctext = _arc_text(vv), _arc_text(vc)
    for i in vv + vc:
        i["merged_into"] = "voice"
    hook = [txt(i) for i in hooks]
    for i in hooks:
        i["merged_into"] = "voice"
    if ctext:
        ctext = _a(ctext) + ("" if CHORUS_WORD_RE.search(ctext) else " in the choruses" if hook else " on the hook")
    if (vtext or ctext) and s.endswith(" vocals") and not head:
        s = s[:-1]                                 # "Korean male vocal, rap in the verses that breaks into ..."
    if vtext and ctext:
        verb = "break" if re.search(r"(?i)\bvocals$", vtext) else "breaks"      # P7f: "whispered vocals ... that break into"
        s = f"{s}, {vtext} in the verses that {verb} into {ctext}"
    elif ctext:
        s = f"{s} with {ctext}"
    elif vtext:
        s = f"{s}, {vtext} in the verses"
    if hook:
        s += (", " if " and " in s else " and ") + _join(hook)
    tail = []
    secs = ctx["m"]["sections"]
    for i in other:
        once = i["aid"] not in ctx["m"]["global"] and sum(i["aid"] in x["own"] for x in secs) == 1
        (events if once else tail).append(txt(i))
    if tail:
        s += ", " + _join_placed(tail)
    s = re.sub(r"(?i)\bhook on the hook\b", "hook in the choruses", s)       # 2026-12-22: "chant hook on the hook"
    return s, events


def _groove_sentence(R: list[dict], beat_f: list[dict], tempo: list[str], ctx: dict, txt) -> tuple[str | None, str]:
    """P7c (A2): '<genre> at <BPM> BPM with <R1> and <R2 with its place>[, <a beat event>]'; without a genre the first
    unplaced rhythm phrase leads ('A four-on-the-floor kick at 124 BPM with ...'). Returns (sentence, tempo words still to
    place) - without a genre and a rhythm atom the tempo rides on the next sentence."""
    tempo_s = " ".join(tempo)
    ret = ctx.get("returns")
    R = sorted(R, key=lambda i: 0 if i["aid"] == ret else 1)
    # "glacial", "drumless": one word describes the groove; P7f (review M1): judged by the wording without its place, and
    # one with a place is the beat's event ("..., drumless in the bridge"), not "with drumless in the bridge"
    one = [i for i in R if len(i["raw"].split()) == 1]
    mods = [txt(i) for i in one if not i.get("placed")]
    nps = [i for i in R if i not in one]
    rs = [txt(i) for i in nps]
    fs = [txt(i) for i in one if i.get("placed")] + [txt(i) for i in beat_f]
    lead = " and ".join(mods)
    # 2026-12-22: a meter wording is part of where the groove sits ("at 120 BPM in waltz time with ..."), never "with in waltz time"
    met = [n for n, (i, t) in enumerate(zip(nps, rs)) if t.lower().startswith("in ") and not i.get("placed")]
    if met and tempo_s:
        tempo_s = _clean(f"{tempo_s} {rs[met[0]]}")
        rs.pop(met[0])
        nps.pop(met[0])
    if ctx.get("genre"):
        s = _clean(f"{lead} {ctx['genre']} {tempo_s}")
    elif lead:
        s = _clean(f"{lead} {tempo_s}")
    elif rs and len(ARTICLE_RE.sub("", rs[0]).split()) <= 5 and not nps[0].get("placed") and not HEAD_CUT_RE.search(rs[0]) and tempo_s:
        s = _clean(f"{_a(rs.pop(0))} {tempo_s}")                    # "A four-on-the-floor kick at 124 BPM with ..."
    elif rs and tempo_s:
        s = f"{tempo_s}, {_join_placed([_a(t) for t in rs])}"       # "At 140 BPM in F minor, bouncing kicks in the ..."
        rs = []
    elif rs:
        s, rs = _join_placed([_a(t) for t in rs]), []
    else:
        return None, tempo_s
    if rs:
        s += (", " if " with " in s.lower() else " with ") + _join([_a(t) for t in rs])
    if fs:
        s += ", " + _join(fs)
    return s, ""


def _merge_into_x(order: list[dict], texts: dict, ctx: dict) -> set:
    """'bass notes answering between the kicks' + 'warm synth bass' -> 'warm synth bass notes answering between the kicks';
    'a muted trumpet answering each vocal line' already names the muted trumpet. The T atom then has no phrase of its own
    (same place only; never the signature)."""
    gone = set()
    xs = [i for i in order if i["aid"].startswith(("X.relation.", "X.answer.", "X.role."))]
    ts = [i for i in order if i["aid"][0] == "T" and i["aid"] != ctx.get("returns")]
    for x in xs:
        xt = texts[id(x)]
        words = ARTICLE_RE.sub("", xt).split()
        for t in ts:
            if id(t) in gone or where_phrase(t["aid"], ctx) != where_phrase(x["aid"], ctx):
                continue
            tt = ARTICLE_RE.sub("", texts[id(t)])
            if not tt:
                continue
            if _has_word(xt, tt):
                gone.add(id(t))
            elif len(words) > 1 and words[0].lower() == tt.split()[-1].lower():
                texts[id(x)] = f"{tt} {' '.join(words[1:])}"
                gone.add(id(t))
            else:
                continue
            t["merged_into"] = x["aid"]
            break
    return gone


def _texture_sentences(TX: list[dict], ctx: dict, txt, tempo_left: str) -> list[str]:
    """P7c (A2, A4): the sounds. The signature first as noun + verb + object, the answer atoms after it, then the rest with
    where they play, a bed last ('... over a low drone bed'); one sentence, two when there are more than four phrases."""
    if not TX:
        return []
    ret = ctx.get("returns")
    first = [i for i in TX if i["aid"] == ret]
    answers = [i for i in TX if i["aid"].startswith("X.answer.") and i["aid"] != ret]
    rest = [i for i in TX if i not in first and i not in answers]
    beds = [i for i in rest if i["aid"].startswith("X.role.") or re.match(r"(?i)(over|under)\s", i["raw"])]
    rest = [i for i in rest if i not in beds]
    texts = {}
    for i in first:
        sig, base = _signature_text(i, ctx, txt)
        texts[id(i)] = sig
        # an answer atom written about the signature itself ("a breathy melodica answering each vocal line in the gaps"):
        # its verb replaces the default one, and the signature is said once
        if base is None:
            continue
        name = set(ARTICLE_RE.sub("", base).lower().split()) | {"riff"}
        for x in [j for j in answers + rest if j["aid"][0] == "X"]:
            xt = txt(x)
            mt = VERB_RE.search(xt)
            np_words = ARTICLE_RE.sub("", xt[:mt.start()] if mt else "").lower().split()
            if mt and np_words and set(np_words) <= name:
                texts[id(i)] = f"{base} {xt[mt.start():]}"
                x["merged_into"] = i["aid"]
                answers = [j for j in answers if j is not x]
                rest = [j for j in rest if j is not x]
                break
    for i in answers:
        t = txt(i)
        # a long wording already says where it plays ("vocal asides hard-panned between the lead lines")
        texts[id(i)] = (t if VERB_RE.search(t) or not ctx["vocal_song"] or i["explicit"] or len(t.split()) > 6
                        else f"{t} answering {answer_object(ctx)}")
    for i in rest:
        texts[id(i)] = _gear_text(i, ctx, txt(i)) if i["aid"].startswith("T.gear.") else txt(i)
    gone = _merge_into_x(first + answers + rest, texts, ctx)
    parts = [texts[id(i)] for i in first + answers + rest if id(i) not in gone]
    bed = _join([re.sub(r"^(?:over|under)\s+", "", txt(i), flags=re.I) for i in beds])
    if tempo_left:
        if parts:
            parts[0] = f"{parts[0]} {tempo_left}"
        else:
            bed = f"{bed} {tempo_left}".strip()
    if not parts:
        return [bed] if bed else []
    groups = [parts[:3], parts[3:]] if len(parts) > 4 else [parts]
    out = []
    for g in groups:
        many = any(VERB_RE.search(p) or re.search(r"\b(?:in|on|before)\s+the\s", p) or " and " in p for p in g)
        out.append(_join_placed(g) if many else _join(g))
    if bed:
        out[-1] = f"{out[-1]} over {bed}"
    return out


def _mood_clauses(ctx: dict, voice: str) -> list[str]:
    """P7c (A5): the matrix mood without the half-sentences the voice sentence already says (two or more of a clause's
    content words, at least half of them, in the voice sentence; the first clause, the feeling words, always stays)."""
    mood = _clean(ctx["m"].get("mood")).rstrip(".")
    if not mood:
        return []
    vw = set(_content(voice))
    out, gone = [], []
    for n, c in enumerate(x.strip() for x in re.split(r",\s*", mood) if x.strip()):
        cw = _content(c)
        hit = [w for w in cw if w in vw]
        if n and len(hit) >= 2 and 2 * len(hit) >= len(cw):
            gone.append(c)
            continue
        out.append(c)
    if gone:
        ctx["notes"].append(f"矩阵 mood 里和人声句重复的半句没写进 Style：{'；'.join(gone)}")
    return out


def _foreign_any(text: str, aid: str, ctx: dict) -> list[str]:
    """Instruments (instrument_lexicon) and ensembles (band, ensemble, quartet, rhythm section) a wording names that no
    other atom of this song has."""
    out = foreign_instruments(text, aid, ctx)
    hay = ctx["_song_words"][aid]                    # filled by foreign_instruments
    return out + [n for n, rx in ENSEMBLE_RX.items() if rx.search(text) and not rx.search(hay)]


def _foreign_cue(text: str, aid: str, ctx: dict) -> list[str]:
    """P7d: the instruments and ensembles one item of a section cue names that this song does not have (_foreign_any: the
    Style's instrument_lexicon plus the band words), "voice and one guitar" in a song without a guitar. A sound atom (T,
    kits, R.perc, R.bass, V) may name itself: T.inst.live-drums' own tag "live drums enter" is not foreign."""
    bad = _foreign_any(text, aid, ctx)
    if not bad:
        return bad
    hay = ctx["_song_words"][aid] + (" " + _song_words([aid], ctx["atoms"], "") if aid.startswith(SOURCE_SUBS) else "")
    # a family word is there when any kind of it is: "bass enters" next to a sliding 808 bass (the lexicon's own "bass"
    # leaves out 808, synth and upright bass)
    return [n for n in bad if not re.search(r"(?<![a-z])" + re.escape(n) + r"s?(?![a-z])", hay)]


ENTRY_RE = re.compile(r"\b(?:enters?|comes?\s+in|joins?|kicks?\s+in|returns?)\b", re.I)


def _already_sounding(text: str, aid: str, pool: list[str], ctx: dict) -> list[str]:
    """P7f (review low 2): the instruments and ensembles an entry wording ("bass enters") names that already play in `pool`
    (sound atoms), by the lexicon's pattern or by the family word ("bass" for a sliding 808 bass); a kit brings its pieces."""
    lex = instrument_lexicon(ctx["atoms"])
    names = {n: rx for n, rx in lex.items() if rx.search(text)} | {n: rx for n, rx in ENSEMBLE_RX.items() if rx.search(text)}
    if not names:
        return []
    others = [y for y in pool if y != aid]
    hay = _song_words(others, ctx["atoms"], "", any(_is_kit(y) for y in others))
    return [n for n, rx in names.items() if rx.search(hay) or re.search(r"(?<![a-z])" + re.escape(n) + r"s?(?![a-z])", hay)]


def _mix_alt(lead: dict, head: str, ctx: dict) -> str | None:
    """P7c follow-up (A): the atom's other wording that completes a lone 'X mix': no part (between commas) that names an
    instrument, a band or an ensemble this song does not have, not the head said again ('lead vocal forward' after
    'vocal-forward mix'), 2-10 words; the longest. 'lead vocal in front of the band, close-miked and dry' gives
    'close-miked and dry' in a song without a band."""
    head_words = set(re.findall(r"[a-z]+", head.lower()))
    best = None
    for t in A._texts(ctx["atoms"][lead["aid"]]):
        t = adapt_phrase(_clean(t), ctx)
        if re.search(r"(?i)\bmix\b", t):
            continue
        cand = ", ".join(p.strip() for p in t.split(",") if p.strip() and not _foreign_any(p, lead["aid"], ctx))
        words = [w for w in re.findall(r"[a-z]+", cand.lower()) if w not in MOOD_STOP]
        if not 2 <= len(cand.split()) <= 10 or not words or 3 * sum(w in head_words for w in words) >= 2 * len(words):
            continue
        if best is None or len(cand.split()) > len(best.split()):
            best = cand
    return best


def _mix_sentence(P: list[dict], ctx: dict, txt) -> str | None:
    """P7c (A2): one mix sentence. A wording that ends in 'mix' leads ('vocal-forward mix with ...'); else the view says
    it ('club mix with a deep sub' for a club or dance view, 'mix with ...' for the rest). A lone 'X mix' takes the atom's
    other wording so the sentence is whole (_mix_alt: 'vocal-forward mix, close-miked and dry'); with none left, the
    view's head says it ('mix with a vocal-forward sound')."""
    if not P:
        return None
    ps = [txt(i) for i in P]
    k = next((n for n, t in enumerate(ps) if re.search(r"(?i)\bmix$", t)), None)
    if k is None:                                   # a whole production or space ("small wooden room ... recording")
        k = next((n for n, t in enumerate(ps) if MIX_HEAD_RE.search(t)), None)
    lead = P[k] if k is not None else None
    view_head = "club mix" if _club_view(ctx) else "mix"
    head = ps.pop(k) if k is not None else view_head
    joiner = ", " if " with " in head else " with "
    s = f"{head}{joiner}{_join([_a(t) for t in ps])}" if ps else head
    if len(s.split()) < MIN_WORDS and lead is not None and not lead["explicit"]:
        alt = _mix_alt(lead, head, ctx)
        sound = _a(re.sub(r"(?i)\s*\bmix$", "", head) + " sound")
        s = f"{head}, {alt}" if alt else f"{view_head} with {sound}"
    return s


def _peak_place(ctx: dict) -> str | None:
    """The section with the highest energy (the last of a tie) as the Style names it: 'last chorus', 'drop', 'second
    chorus'. None without energies or for a section the words cannot point at."""
    secs = [s for s in ctx["m"].get("sections") or [] if s.get("energy") is not None]
    if not secs:
        return None
    top = max(secs, key=lambda s: (s["energy"], s["index"]))
    sung = _sung_map(ctx)
    lab = _place_label(top, sung[top["index"]])
    if lab is None:
        return None
    same = [s["index"] for s in ctx["m"]["sections"] if _place_label(s, sung[s["index"]]) == lab]
    k = same.index(top["index"])
    if len(same) == 1:
        return lab
    if k == len(same) - 1:
        return f"last {lab}"
    return f"{ORDINALS[k]} {lab}" if k < len(ORDINALS) else None


def _dedupe_builds(items: list[dict], ctx: dict) -> list[dict]:
    """P7c (A5): two phrases that both build into something ('crescendo into the chorus', 'long builds with a snare roll
    into each drop') say one thing: the one with the higher score (anchors first) stays. P7c follow-up (C): when one is
    an E atom (the whole song's energy arc) and the other an R or F atom (a build inside a section), the E one stays and
    points at the matrix's highest-energy section instead ('a crescendo into the last chorus'): two things, both said.
    Only an E wording with no direction to change ('builds to powerful release in the final third') is deduplicated."""
    b = [i for i in items if i["aid"][0] not in "VP" and BUILD_RE.search(i["raw"])]
    if len(b) < 2:
        return items
    kept_e = []
    if any(i["aid"][0] in "RF" for i in b):
        place = _peak_place(ctx)
        for i in b:
            if i["aid"].startswith("E.") and place and not i["explicit"] and BUILD_TARGET_RE.search(i["raw"]):
                i["phrase"] = _a(BUILD_TARGET_RE.sub(lambda mt: f"{mt.group(1)} the {place}", i["raw"], count=1))
                kept_e.append(i)
                ctx["notes"].append(f"{i['aid']} 指向能量最高的一段（{i['phrase']}），和段落里的 build 说的是两件事，两条都写")
    rest = [i for i in b if i not in kept_e]
    if len(rest) < 2:
        return items
    keep = max(rest, key=lambda i: (i["score"], -i["n"]))
    for i in rest:
        if i is not keep:
            i["deduped"] = keep["aid"]
            ctx["deduped"][i["aid"]] = keep["aid"]
    ctx["notes"].append("Style 里两条都在说往上推：" + "、".join(i["aid"] for i in rest if i is not keep) + f" 没写，留 {keep['aid']}")
    return [i for i in items if i not in rest or i is keep]


def _finish(sentences: list[str]) -> str:
    """Whole sentences: one under MIN_WORDS words joins the next one (the last joins the one before); then capitals and
    full stops. 'Instrumental only.' stays as it is."""
    out = [_clean(s).strip(" .,") for s in sentences if s and _clean(s).strip(" .,")]
    fixed = lambda s: s.lower() == "instrumental only"   # noqa: E731
    i = 0
    while i < len(out):
        if fixed(out[i]) or len(out[i].split()) >= MIN_WORDS:
            i += 1
        elif i + 1 < len(out) and not fixed(out[i + 1]):
            out[i + 1] = f"{out[i]}, {out[i + 1]}"
            del out[i]
        elif i > 0 and not fixed(out[i - 1]):
            out[i - 1] = f"{out[i - 1]}, {out[i]}"
            del out[i]
        else:
            i += 1
    return _clean(" ".join(_cap(s) + "." for s in out))


def render_style(items: list[dict], ctx: dict) -> str:
    """P7c: one Style in whole sentences from ordered items (rebuilt from scratch every time a phrase is dropped):
    1 the voice and its verse-to-chorus arc (A3), 2 the genre with tempo and groove (A2), 3 the signature and the answers
    first (A4), then the other sounds with where they play (A1), 4 the feeling and the song's events (A5), 5 one mix
    sentence (A2); no sentence under MIN_WORDS words."""
    m = ctx["m"]
    vocal_song = ctx["vocal_song"]
    ctx["deduped"] = {}
    for i in items:
        i.pop("deduped", None)

    def txt(i: dict) -> str:
        return CB.BPM_RE.sub(f"{m['tempo']} BPM", i["phrase"]) if m.get("tempo") else i["phrase"]

    items = _dedupe_builds(list(items), ctx)
    own_bpm = next((i for i in items if CB.BPM_RE.search(txt(i))), None)   # an atom that already says its tempo
    tempo = []
    if own_bpm is not None and own_bpm["aid"].startswith("R.tempo.") and txt(own_bpm).lower().startswith("at "):
        tempo.append(txt(own_bpm))                # "at 92 BPM with a laid-back groove" rides with the genre
        items = [i for i in items if i is not own_bpm]
        own_bpm = None
    if m.get("tempo") and own_bpm is None and not tempo:
        tempo.append(f"at {m['tempo']} BPM")
    if m.get("key_in_style") and m.get("key") and m.get("mode") and not any(KEY_RE.search(txt(i)) for i in items):
        tempo.append(_clean(f"in {m['key']} {m['mode']}"))
    ret = ctx.get("returns")
    V = [i for i in items if i["aid"][0] == "V"] if vocal_song else []
    R = [i for i in items if i["aid"][0] == "R"]
    P = [i for i in items if i["aid"][0] == "P"]
    TX = [i for i in items if i["aid"][0] not in "VRP" and (_ifam(i) == "TX" or i["aid"] == ret)]
    HM = [i for i in items if i["aid"][0] not in "VRP" and i not in TX]
    hooks = [i for i in HM if _vocal_hook(i, ctx)] if vocal_song else []
    beat_f = [i for i in HM if i["aid"].startswith("F.") and BEAT_WORD_RE.search(txt(i))]
    groove, tempo_left = _groove_sentence(R, beat_f, tempo, ctx, txt)
    r_events = []
    if groove is None:
        beat_f = []
        # P7f: a placed one-word rhythm atom ("drumless in the bridge") has no groove sentence to ride on
        r_events = [txt(i) for i in R if len(i["raw"].split()) == 1 and i.get("placed")]
    events = [i for i in HM if i not in hooks and i not in beat_f]
    sentences, ev_texts, voice = [], [], ""
    if not vocal_song:
        sentences.append("Instrumental only")
    else:
        voice, ev_texts = _voice_sentence(V, hooks, ctx, txt)
        sentences.append(voice)
    sentences.append(groove)
    tex = _texture_sentences(TX, ctx, txt, tempo_left)
    sentences += tex
    tail = _mood_clauses(ctx, voice) + ev_texts + r_events + [txt(i) for i in events]
    if tempo_left and not tex:
        tail.append(tempo_left)                    # no genre, no rhythm atom, no sound: the tempo still goes in once
    mood_s = ", ".join(tail)
    if mood_s and len(mood_s.split()) < MIN_WORDS:
        # P7c follow-up (C): a short mood sentence never joins the mix sentence ("Greedy and playful, club mix with a deep
        # sub"): first the song's other E wordings, then the end of the sentence before it
        shown = {i["aid"] for i in items}
        more = [ctx["picked"][x] for x in m["used"] if x.startswith("E.") and x not in shown and x in ctx.get("picked", {})
                and x not in ctx["deduped"] and x not in ctx.get("style_dropped", ())      # P7f: not one cut for length
                and ctx["picked"][x].lower() not in mood_s.lower()]
        mood_s = ", ".join([mood_s] + more)
        last = next((n for n in range(len(sentences) - 1, -1, -1) if sentences[n] and sentences[n] != "Instrumental only"), None)
        if len(mood_s.split()) < MIN_WORDS and last is not None:
            sentences[last] = f"{sentences[last]}, {mood_s}"
            mood_s = ""
    sentences.append(mood_s)
    sentences.append(_mix_sentence(P, ctx, txt))
    return _finish([s for s in sentences if s])


def _duet_parts_out(items: list[dict], ctx: dict) -> list[dict]:
    """P7f (review M5): a duet's voice parts never go into the voice sentence ("a male and female duet, warm male tenor
    vocal" read as one singer): a part placed in sections says who sings there (_duet_who), a global one is not written."""
    if ctx.get("gender") != "duet":
        return items
    parts = [i for i in items if i["aid"].startswith("V.part.")]
    if parts:
        ctx["notes"].append(f"对唱：声部原子不写进人声句（{', '.join(i['aid'] for i in parts)}）；按段放的写成那一段谁唱"
                            "（male / female / both），放在 global 的不写")
    return [i for i in items if i not in parts]


def draft_style(ctx: dict) -> tuple[str, list[dict], list[dict]]:
    """Drafted Style, the items it was built from, and the items dropped to fit 1000 characters."""
    items = _duet_parts_out(order_items(style_items(ctx), ctx["vocal_song"]), ctx)
    if not ctx["vocal_song"]:
        voiced = [i for i in items if i["aid"][0] == "V"]
        if voiced:
            ctx["notes"].append(f"纯器乐：人声原子不写进 Style（{', '.join(i['aid'] for i in voiced)}）")
        items = [i for i in items if i["aid"][0] != "V"]
    dropped = []
    ctx["style_dropped"] = set()                 # P7f (review low 1): the mood padding never brings these back
    style = render_style(items, ctx)
    while len(style) > CB.LIMITS["style"]:
        # P7b: the voice part and timbre say who sings ("更像具体的人"); they stay like anchors and locks
        cand = [i for i in items if i["aid"] not in ctx["anchors"] and not i["aid"].startswith(("V.part.", "V.timbre."))]
        if not cand:
            ctx["warnings"].append(f"Style {len(style)} 字符，超过 {CB.LIMITS['style']}，剩下的全是锚点、锁定、声部和音色原子："
                                   "在矩阵 phrases 里给它们换短句")
            break
        worst = min(reversed(cand), key=lambda i: i["score"])
        items = [i for i in items if i is not worst]
        dropped.append(worst)
        ctx["style_dropped"].add(worst["aid"])
        style = render_style(items, ctx)
    genre = ctx.get("genre")
    k = style.lower().find(genre.lower()) if genre else -1
    if k >= 0 and len(style[:k].split()) >= GENRE_START_MAX:      # P7c: starts within the first 20 words (was: ends)
        ctx["warnings"].append(f"流派词“{genre}”从 Style 第 {len(style[:k].split()) + 1} 个词才开始，出了前 {GENRE_START_MAX} 个词："
                               "人声句太长，在矩阵 phrases 里把人声原子的句子写短")
    if not (STYLE_TARGET[0] <= len(style) <= STYLE_TARGET[1]):       # P7c (A6): a reference, never a cut
        ctx["notes"].append(f"Style {len(style)} 字符；第二轮手写版是 {STYLE_TARGET[0]}–{STYLE_TARGET[1]}（只作参照，硬上限还是 "
                            f"{CB.LIMITS['style']}）")
    for it in items:                          # an example phrase that pins a section ("enters in the second verse")
        if not it["explicit"] and PLACE_RE.search(it.get("raw") or it["phrase"]):
            ctx["warnings"].append(f"{it['aid']} 用的是原子自带的举例写法“{it['phrase']}”，里面写死了段落位置：和矩阵对一下，"
                                   "不一样就在矩阵 phrases 里按这首改写")
    return style, items, dropped


def coverage(style: str, items: list[dict], atoms: dict, tempo: int | None = None) -> list[str]:
    low = style.lower()
    miss = []
    for it in items:
        ph = it["phrase"].lower()
        if it.get("merged_into") or it.get("deduped") or ph in low or (tempo and CB.BPM_RE.sub(f"{tempo} bpm", ph) in low):
            continue
        if not it["explicit"] and C._used(C._matchers(atoms[it["aid"]]), low):
            continue
        if AM.words_in_one_sentence(ph, style):
            continue
        miss.append(it["aid"])
    return miss


def style_hygiene(style: str, ctx: dict) -> None:
    w = ctx["warnings"]
    n = len(style)
    if n > CB.LIMITS["style"]:
        w.append(f"Style {n} 字符，超过上限 {CB.LIMITS['style']}")
    desc = [d for d in re.split(r"[,.;，。；、\n]", style) if d.strip()]
    if len(desc) > DESCRIPTOR_MAX:                # P7c: whole sentences count every comma; the atom layer gives the number only
        ctx["notes"].append(f"Style 约 {len(desc)} 个短语（按逗号和句号数，超过 {DESCRIPTOR_MAX}；原子层 check-input 只给数字）")
    if "[" in style or "]" in style:
        w.append("Style 里有方括号：方括号只用在歌词标签里")
    labels = [x.group(0) for x in CB.COLON_LABEL_RE.finditer(style)]
    if labels:
        w.append(f"Style 里有冒号标签（{'、'.join(labels[:3])}）：写成自然短语（PROMPT-SOP 铁律五），check-input 会提醒")
    if CB.STYLE_NEG_RE.search(style):
        w.append("Style 里有否定写法（no、without）：否定只进 Exclude")
    bpms = CB._bpms(style)
    if len(bpms) > 1:
        w.append(f"Style 里有多个速度 {bpms}：全曲一个 BPM")
    m = ctx["m"]
    if m.get("key_in_style") and m.get("key") and not m.get("mode"):
        w.append("key_in_style 是 true，但矩阵没写 mode（major、minor …）：Style 没写调")
    if m.get("key_in_style") and CB.MODE_WORD_RE.search(style):
        w.append("Style 里写了调式词：用户要求才写（D1），原话抄进 brief-creative 的 user_requests，否则 check-input 会提醒")
    if not bpms and not (set(m["used"]) & ctx["free"]):
        w.append("Style 里没有 BPM，矩阵也没写 tempo，又没有自由速度的原子（R.tempo.rubato-throughout、R.perc.beatless 等）：在矩阵写 tempo")


# ------------------------------------------------------------------ Exclude
def draft_exclude(ctx: dict, style: str) -> tuple[list[str], list[str]]:
    """Exclude words and the reasoning lines for the report."""
    m, atoms, view = ctx["m"], ctx["atoms"], ctx["view"] or {}
    why = []
    used = set(m["used"])
    for x in sorted(used | set((ctx["recipe"] or {}).get("atoms") or [])):
        hint = _suno(atoms.get(x) or {}).get("exclude_hint")
        if hint:
            why.append(f"提示（不是词）：{x} 的 exclude_hint：{_clean(hint)}")
    if m.get("exclude") is not None:
        words = list(dict.fromkeys(w for w in m["exclude"] if w))
        why.insert(0, "用的是矩阵 exclude（原样）")
        bad = [w for w in words if re.match(r"^(no|without)\s", w, re.I)]
        if bad:
            ctx["warnings"].append(f"Exclude 写裸词，不写 no / without：{bad}")
        clash = [w for w in words if _has_word(style, w)]
        if clash:
            ctx["warnings"].append(f"Exclude 里的 {clash} 在 Style 里也出现：不要排除 Style 要求的东西")
        if len(words) > 4:
            ctx["warnings"].append(f"Exclude {len(words)} 项，建议 2–4 项")
        return words, why
    table, why_none = load_exclude_words()
    if not table:
        ctx["warnings"].append(f"读不到 {EXCLUDE_WORDS.name}：Exclude 只按人声起草")
    taboo = [str(t) for t in view.get("taboo_in_exclude") or []]       # identity words of the view never go into Exclude
    ident = [i for need in view.get("identity") or [] if isinstance(need, dict) for i in need.get("any_of") or []]
    texts = [t.lower() for x in used | set(ident) if x in atoms for t in A._texts(atoms[x])] + [p.lower() for p in ctx["phrases"].values()]
    words: list[str] = []
    if not ctx["vocal_song"]:
        why.append("纯器乐：vocals, singing 放在最前（exclude-catalog.md）")
        for w in ("vocals", "singing"):
            if _has_word(style, w):
                why.append(f"纯器乐：{w} 在 Style 里出现（比如 singing bowl），不排除，免得连乐器一起压低")
            else:
                words.append(w)
    elif ctx.get("gender") in ("female", "male"):
        other = "male vocals" if ctx["gender"] == "female" else "female vocals"
        other_rx = GENDER_M_RE if ctx["gender"] == "female" else GENDER_F_RE
        backing = [x for x in used if x.startswith(("V.stack.", "V.role.")) and other_rx.search(ctx["picked"].get(x, ""))]
        if backing:
            why.append(f"{other}：这首用了另一性别的和声或角色（{', '.join(backing)}），不排除")
        elif any(_has_word(t, other, stem=True) for t in taboo):
            why.append(f"{other}：是视图 {ctx['view_id']} 的身份词（taboo_in_exclude），不排除")
        elif not _has_word(style, other, stem=True):
            words.append(other)
            why.append(f"{other}：人声是{'女' if ctx['gender'] == 'female' else '男'}声（{ctx['gender_src']}），排除另一性别（官方示例）")
    for x, ws in ABSENCE_EXCLUDE.items():           # a drumless song excludes drums (the atom's own exclude_hint says so)
        if x in used and x not in ctx.get("song_absent", used):     # P7f (review M1): Exclude is for the whole song
            why.append(f"{x}：只在部分段落（{where_used(x, m)}），Exclude 管整首，不排除 {', '.join(ws)}")
        elif x in used:
            for w in ws:
                if _has_word(style, w, stem=True) or any(_has_word(t, w, stem=True) for t in taboo):
                    why.append(f"{x} → {w}：Style 或视图身份里写了它，不排除")
                elif w.lower() not in {y.lower() for y in words}:
                    words.append(w)
                    why.append(f"{x} → {w}：这首不用它（{x}）")
    rec = set((ctx["recipe"] or {}).get("atoms") or [])
    gravity = list(view.get("gravity_atoms") or [])
    if not ctx["view"]:
        why.append("配方没有视图：没有滑坡原子可推")
    elif not gravity:
        why.append(f"视图 {ctx['view_id']} 没写 gravity_atoms：没有滑坡原子可推")
    queue: list[tuple[str, list[str]]] = []
    for g in gravity:
        if g in rec or g in used:
            why.append(f"{g}：配方选了它，不排除")
            continue
        cands = table.get(g, [])
        if not cands:
            why.append(f"{g}：Exclude 管不住（{why_none.get(g, 'exclude-words.yaml 里没有词')}）")
            continue
        ok_words = []
        for w in cands:
            if _has_word(style, w, stem=True):
                why.append(f"{g} → {w}：Style 里写了，不排除")
            elif any(_has_word(t, w, stem=True) or _has_word(w, t, stem=True) for t in taboo):
                why.append(f"{g} → {w}：碰到视图身份词（taboo_in_exclude），不排除")
            elif any(_has_word(t, w, stem=True) for t in texts):
                why.append(f"{g} → {w}：本首用到的原子或身份原子的写法里有它，不排除")
            else:
                ok_words.append(w)
        if ok_words:
            queue.append((g, ok_words))
    # round robin: every slide gets its first word before any gets a second (one atom's three words do not fill the box)
    for rnd in range(max((len(w) for _, w in queue), default=0)):
        for g, ws in queue:
            if rnd < len(ws) and ws[rnd].lower() not in {x.lower() for x in words}:
                words.append(ws[rnd])
                why.append(f"{g} → {ws[rnd]}：视图 {ctx['view_id']} 的滑坡方向")
    if len(words) > 4:
        why.append(f"超过 4 个，没放：{', '.join(words[4:])}")
        words = words[:4]
    if not words:
        why.append("没有要排除的词：正文留空，写 <!-- exclude: none -->")
    if not ctx["view"] and len(words) < 2:
        ctx["warnings"].append(f"配方没有视图，Exclude 只推出 {len(words)} 项：按 references/exclude-catalog.md 要防的失控补到 2–4 项，写进矩阵的 exclude")
    return words, why


# ------------------------------------------------------------------ Settings
def settings_lines(ctx: dict) -> list[str]:
    m = ctx["m"]
    tl = m.get("target_length")
    secs = CB.parse_len(tl) if tl else None
    if tl and secs is None:
        ctx["warnings"].append(f"target_length “{tl}” 读不出来（可写 3:30、3分30秒、210s）")
    # Max Mode 默认开（本项目约定，2026-12-18）：auto 和 on 都写 On，只有矩阵写 max_mode: off 才写 Off
    mx = "Off" if m["max_mode"] == "off" else "On"
    gender = {"female": "Female", "male": "Male"}.get(ctx.get("gender") or "", "")
    model = m.get("model") or "v6.1"
    model_note = "   <!-- wild 模型（v6.1-wild / v6-wild）只在用户原话要求时用（brief-creative 的 user_requests，check-input 会查） -->" if "wild" in model.lower() else ""
    tier = str(m.get("tier") or "B")
    return [f"- Model: {model}{model_note}",
            "- Variety: Off",
            f"- Max Mode: {mx}",
            f"- Instrumental: {'Off' if ctx['vocal_song'] else 'On'}"
            + ("" if ctx["vocal_song"] else "   <!-- 界面没有这个开关：歌词框留空就是纯器乐 -->"),
            f"- Vocal Gender: {gender}" + ("   <!-- 对唱不选 -->" if ctx.get("gender") == "duet" else ""),
            "- Voice:",
            f"- Weirdness: {m['weirdness']}",
            f"- Style Influence: {m['style_influence']}",
            "- Duration: Auto",
            f"- Target length: {tl or ''}",
            "- Mode: Advanced",
            "- Personalize: Off",
            f"- Tier: {tier}"]


# ------------------------------------------------------------------ harmony plan (Q4)
_LETTER_RE = re.compile(r"^([A-G])([#b♯♭]?)(.*)$")
_BASS_RE = re.compile(r"^([A-G])([#b♯♭]?)$")


SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]


def _names_for(key: str, mode: str, MS) -> list[str]:
    """Note spelling: the key's own accidental first (Eb minor spells with flats), else the key signature of key + mode."""
    k = str(key or "").strip()
    if k[1:2] in ("b", "♭"):
        return FLAT_NAMES
    if k[1:2] in ("#", "♯"):
        return SHARP_NAMES
    try:
        major = (MS.parse_pc(key) - MS.MODE_TO_MAJOR.get(mode, 0)) % 12
    except Exception:  # noqa: BLE001
        return MS.NAMES
    sf = MS.SF_OF_MAJOR.get(major, 0)
    return FLAT_NAMES if sf < 0 else SHARP_NAMES if sf > 0 else MS.NAMES


def _transpose_symbol(sym: str, shift: int, MS, names: list[str] | None = None) -> str:
    if shift % 12 == 0:
        return sym
    main, slash = (sym.split("/", 1) + [None])[:2]
    names = names or MS.NAMES

    def note(letter, acc):
        return names[(MS.NOTE_PC[letter] + MS.acc_value(acc) + shift) % 12]

    mm = _LETTER_RE.match(main)
    if mm:
        main = note(mm.group(1), mm.group(2)) + mm.group(3)
    if slash is not None:
        bm = _BASS_RE.match(slash)
        if bm:                                          # a letter after the slash is a bass note; V/V stays relative
            slash = note(bm.group(1), bm.group(2))
        return f"{main}/{slash}"
    return main


def _transpose(entry, shift: int, MS, names: list[str] | None = None):
    if isinstance(entry, list):
        return [_transpose(e, shift, MS, names) for e in entry]
    return " ".join(_transpose_symbol(t, shift, MS, names) for t in str(entry).split())


def harmony_plan(ctx: dict) -> tuple[dict | None, list[str], list[str], set]:
    """(plan, warnings, per-section chord sources plus midi_sketch's own warnings, H atoms whose example fed the plan).
    The plan is None when midi_sketch cannot build it."""
    import midi_sketch as MS  # noqa: PLC0415  - pulls numpy; only needed when the matrix asks for MIDI

    m, atoms = ctx["m"], ctx["atoms"]
    warns: list[str] = []
    bpm = m.get("tempo")
    if not bpm:
        bpm = 90
        warns.append("矩阵没写 tempo：和声计划按 90 BPM 写")
    meter = m.get("meter") or next((str((atoms[x].get("params") or {}).get("meter")) for x in m["used"]
                                    if x.startswith("R.meter.") and (atoms[x].get("params") or {}).get("meter")), None) or "4/4"
    key = m.get("key")
    mode = (m.get("mode") or "").lower() or None
    if not mode:
        rec = list((ctx["recipe"] or {}).get("atoms") or []) + list(m["used"])
        mode = next((str((atoms[x].get("claims") or {}).get("tonal")) for x in rec if x in atoms
                     and (atoms[x].get("claims") or {}).get("tonal") in ("major", "minor")), None)
        if mode:
            warns.append(f"矩阵没写 mode：按原子的 claims.tonal 用 {mode}")
    if not key:
        key = "C"
        warns.append("矩阵没写 key：和声计划先按 C 写，定调后改")
    if not mode:
        mode = "major"
        warns.append("矩阵没写 mode，原子里也没有大小调：按 major 写")
    plan = {"title": ctx.get("title") or ctx["project"].name, "bpm": bpm, "meter": meter, "key": key, "mode": mode, "sections": []}
    prev, cur_key, cur_mode = None, key, mode
    sources = []
    fed: set = set()
    for s in m["sections"]:
        if s.get("key_change"):
            cur_key = s["key_change"]
        if s.get("mode_change"):
            cur_mode = s["mode_change"].lower()
        e: dict = {"name": s["name"], "bars": s.get("bars") or 8}
        bass = None
        if s.get("chords"):
            chords, src = s["chords"], "矩阵 chords"
        else:
            hx = next((x for x in s["active"] if x[0] == "H"
                       and ((((atoms[x].get("midi_example") or {}).get("sections") or [{}])[0] or {}).get("chords"))), None)
            if hx:
                ex = atoms[hx]["midi_example"]
                es = ex["sections"][0]
                ex_mode = str(ex.get("mode") or "major").lower()
                flip = (ex_mode in MS.MINORISH) != (cur_mode in MS.MINORISH)
                letters = any(_LETTER_RE.match(tok) for c in (es.get("chords") or []) for tok in
                              (c if isinstance(c, list) else str(c).split()))
                # letter chords of a major example in a minor section go to the relative major (+3), and a minor example in a
                # major section to the relative minor (+9): the chords stay inside this section's notes
                rel = (3 if cur_mode in MS.MINORISH else 9) if (flip and letters) else 0
                try:
                    shift = (MS.parse_pc(cur_key) + rel - MS.parse_pc(ex.get("key") or cur_key)) % 12
                except Exception:  # noqa: BLE001  - a bad key is reported by build() below
                    shift = 0
                chords = _transpose(list(es.get("chords") or []), shift, MS, _names_for(cur_key, cur_mode, MS))
                bass = es.get("bass")
                src = f"{hx} 的 midi_example"
                fed.add(hx)
                if flip and letters:
                    warns.append(f"{s['name']}：{hx} 的 MIDI 例子是 {ex.get('key')} {ex_mode} 的字母和弦，这一段是 {cur_key} {cur_mode}："
                                 f"按关系{'大' if cur_mode in MS.MINORISH else '小'}调平移，和弦都在这一段的音里，但重心会偏向关系调，渲染出来听一下")
                elif flip:
                    warns.append(f"{s['name']}：{hx} 的 MIDI 例子是 {ex.get('key')} {ex_mode}，这一段是 {cur_key} {cur_mode}："
                                 "级数按这一段的调式取音，三、六、七级会和例子不同，渲染出来听一下")
            elif prev:
                chords, src = prev, "沿用上一段"
            else:
                chords, src = ["i" if cur_mode in MS.MINORISH else "I"], "主和弦（没有和声原子的例子）"
        e["chords"] = chords
        e["bass"] = bass or "root"
        if s.get("melody"):
            e["melody"] = s["melody"]
        if s.get("key_change"):
            e["key"] = s["key_change"]
        if s.get("mode_change"):
            e["mode"] = s["mode_change"]
        prev = chords
        plan["sections"].append(e)
        sources.append(f"{s['name']}：{src}")
    try:
        res = MS.build(plan)
    except Exception as e:  # noqa: BLE001  - PlanError or anything else: report and do not write
        return None, warns + [f"和声计划编不出来（midi_sketch 报错）：{e}"], sources, set()
    return plan, warns, sources + [f"midi_sketch：{w}" for w in res.get("warnings") or []], fed


def midi_capable(aid: str, atom: dict) -> bool:
    return aid[0] in "HM" and bool(atom.get("midi_example") or _suno(atom).get("midi"))


# ------------------------------------------------------------------ routing, local post
def where_used(aid: str, m: dict) -> str:
    if aid in m["global"]:
        return "全曲"
    names = [s["name"] for s in m["sections"] if aid in s["own"]]
    return "、".join(dict.fromkeys(names)) or "—"


def _post_table(ids: list[str]) -> dict[str, str]:
    """2026-12-22：后期层的旁表（atoms/local-post.yaml）里这些原子怎么补，一条一句；没有后期层或读不了就给空表。"""
    try:
        import post_atoms  # noqa: PLC0415

        lib = post_atoms._lib(None)
        return {r["id"]: post_atoms.how_text(r, lib) for r in post_atoms.for_atoms(ids, lib) if r["found"] or r.get("why_none")}
    except Exception:  # noqa: BLE001 - the card must compile without the post layer
        return {}


def local_post_rows(ctx: dict) -> list[dict]:
    atoms, m = ctx["atoms"], ctx["m"]
    rows = []
    table = _post_table(m["used"])
    for x in m["used"]:
        a = atoms[x]
        s = _suno(a)
        lp = table.get(x) if s.get("control") != "strong" and table.get(x) else _clean(s.get("local_post"))
        if not lp and not (x[0] == "P" and s.get("control") != "strong"):
            continue
        how = lp or (f"用 sp.py session 建 REAPER 工程，在相关分轨上做出“{a.get('name', x)}”，渲染成新文件，和原始下载对比")
        ear = _clean(a.get("sounds_like")) or _clean(a.get("what"))[:40]
        rows.append({"aid": x, "name": a.get("name", ""), "what": _clean(a.get("what"))[:70], "where": where_used(x, m),
                     "ctrl": CTRL_ZH.get(s.get("control"), "未标"), "how": how,
                     "ask": f"{a.get('name', x)}（{ear}）：A 听到了 / B 弱 / C 没有"})
    return rows


def routing(ctx: dict, items_in_style: list[dict], dropped: list[dict], missing: list[str], tags: list[dict],
            plan_fed: set, lp_rows: list[dict]) -> list[dict]:
    atoms, m = ctx["atoms"], ctx["m"]
    in_style = {i["aid"] for i in items_in_style} - set(missing)
    dropped_ids = {i["aid"] for i in dropped}
    tagged: dict[str, list[str]] = {}
    for t in tags:
        for ids in t["ids"]:
            for x in ids:
                tagged.setdefault(x, []).append(t["name"])
    lp = {r["aid"] for r in lp_rows}
    ids = list(m["used"]) + [i["aid"] for i in items_in_style if i["aid"] not in m["used"]]
    out = []
    for x in ids:
        a = atoms[x]
        s = _suno(a)
        dd = (ctx.get("deduped") or {}).get(x)       # P7c (A5): said by another phrase
        st = f"去重（{dd} 说了）" if dd else "✓" if x in in_style else ("删（超长）" if x in dropped_ids else "")
        tg = "、".join(dict.fromkeys(tagged.get(x, [])))
        ly = "✓" if x[0] == "L" else ""
        if s.get("lyric"):
            ly = f"要兑现：{_clean(s['lyric'])}"
        if x in plan_fed:
            md = "✓ 和声计划"
        elif midi_capable(x, a) and m.get("midi"):
            md = "计划里没用上（在矩阵写 chords / melody）"
        elif midi_capable(x, a) and s.get("control") in ("weak", "none", None):
            md = "可做（midi: true）"
        else:
            md = ""
        lo = "✓" if x in lp else ""
        brief = "✓" if not (st == "✓" or dd or tg or ly or md.startswith("✓") or lo) else ""
        out.append({"aid": x, "dim": x[0], "style": st, "tags": tg, "lyrics": ly, "midi": md, "local": lo, "brief": brief,
                    "ctrl": s.get("control")})
    return out


# ------------------------------------------------------------------ rendering
def render_card(ctx: dict, settings: list[str], style: str, exclude: list[str], lyrics: str, route: list[dict]) -> str:
    m, r = ctx["m"], ctx["recipe"] or {}
    sc = r.get("scores") or {}

    def ids(f):
        return ", ".join(x["aid"] for x in route if f(x)) or "无"

    notes = [f"{x}：{_clean(_suno(ctx['atoms'][x]).get('lyric'))}" for x in m["used"] if _suno(ctx["atoms"][x]).get("lyric")]
    pattern = AM.change_pattern(m)
    body = [
        f"由 sp.py compile 在 {_today()} 从原子配方和段落矩阵编出（原子化升级 P4）。这一块不粘进 Suno。",
        f"配方：候选 {r.get('candidate') or '—'}，{r.get('tier') or '—'} 档，新颖度 {sc.get('novelty', '—')}，视图 {r.get('view') or '—'}；"
        f"锚点 {', '.join(r.get('anchors') or []) or '无'}；锁定 {', '.join(r.get('locks') or []) or '无'}",
        "原子按通道（明细见 02_brief/compile-report.md）：",
        f"  Style：{ids(lambda x: x['style'] == '✓')}",
    ] + ([f"  {DEDUPE_LINE}" + ", ".join(f"{x}（和 {y} 一个意思）" for x, y in ctx["deduped"].items())]
         if ctx.get("deduped") else []) + [
        f"  段落标签：{ids(lambda x: x['tags'])}",
        f"  歌词：{ids(lambda x: x['lyrics'])}",
        f"  MIDI：{ids(lambda x: x['midi'].startswith('✓'))}",
        f"  本地后期：{ids(lambda x: x['local'])}",
        f"  只写在 brief：{ids(lambda x: x['brief'])}",
        f"回来的原子：{m.get('returns') or '没写'}" + (f"（{m['returns_how']}）" if m.get("returns_how") else ""),
        f"换维模式：{' '.join(pattern) or '—'}",
        "写歌词时要兑现：" + ("；".join(notes) if notes else "无"),
        f"段落矩阵文件：{_rel_path(ctx['matrix_path'], ctx['project'])}",
        "改矩阵后重编：sp.py compile <项目> --force；预检：sp.py check-input <本文件>",
    ]
    lines = ["     " + _comment_safe(x) for x in body]          # indented: no line inside the comment starts with "##"
    lines[0] = "<!-- " + lines[0].lstrip()
    lines[-1] += " -->"
    ex_body = ", ".join(exclude) if exclude else "<!-- exclude: none -->"
    return "\n".join([f"# {ctx['title']} — Suno 输入", ""] + lines + ["", "## Settings"] + settings
                     + ["", "## Title", ctx["title"], "", "## Style", style, "", "## Exclude", ex_body, "", "## Lyrics", lyrics, ""])


def _rel_path(p, project: Path) -> str:
    try:
        return Path(p).resolve().relative_to(project.resolve()).as_posix()
    except (ValueError, TypeError, OSError):
        return str(p)


def _md_cell(s) -> str:
    return _clean(s).replace("|", "／")


def render_report(ctx: dict, res: dict) -> str:
    m = ctx["m"]
    L = [f"# 编译报告（sp.py compile，{_today()}）", "",
         f"> 配方：{(ctx['recipe'] or {}).get('candidate') or '没有配方'}（{m.get('tier') or '—'} 档，视图 {ctx['view_id'] or '—'}）；"
         f"矩阵：{ctx['matrix_path']}；输入卡：{res['card_path']}",
         f"> 人声：{'有' if ctx['vocal_song'] else '纯器乐'}" + (f"，{ctx['gender']}（来自{ctx['gender_src']}）" if ctx.get("gender") else "")
         + (f"，语言 {ctx['language']}" if ctx.get("language") else "") + f"；模型 {m.get('model')}；MIDI {'要' if m.get('midi') else '不做'}",
         "> 数值和排序规则都是设计稿 4.7 的设计假设，P7 对照后校准。", "",
         "## 通道路由", "",
         "| 原子 | 维 | 文字 Style | 段落标签 | 歌词 | MIDI | 本地后期 | 只写在 brief |", "|---|---|---|---|---|---|---|---|"]
    for x in res["route"]:
        L.append(f"| `{x['aid']}` {_md_cell(ctx['atoms'][x['aid']].get('name', ''))} | {x['dim']} | {x['style'] or '—'} | "
                 f"{_md_cell(x['tags']) or '—'} | {_md_cell(x['lyrics']) or '—'} | {x['midi'] or '—'} | {x['local'] or '—'} | {x['brief'] or '—'} |")
    L += ["", "## Style", "",
          f"- 来源：{res['style_source']}；{len(res['style'])} / {CB.LIMITS['style']} 字符，约 "
          f"{len([d for d in re.split(r'[,.;，。；、]', res['style']) if d.strip()])} 个短语",
          "- 文字通道的原子都在 Style 里" if not res["missing"] else f"- **没写进 Style 的文字通道原子**：{', '.join(res['missing'])}"]
    if res["dropped"]:
        L.append("- 超过 1000 字符删掉的（只留在 brief）：" + "；".join(f"{i['aid']}“{i['phrase']}”" for i in res["dropped"]))
    L += ["", "```text", res["style"], "```", "", "## 段落标签", "", "| 段落 | 标签 | 提示来源 | 原歌词标签 |", "|---|---|---|---|"]
    for row in res["lyric_rows"]:
        L.append(f"| {_md_cell(row['name'])} | `{row['tag']}` | {row['source']} | {('`' + row['orig'] + '`') if row['orig'] else '—'} |")
    L += ["", "## Exclude", "", f"- 正文：{', '.join(res['exclude']) or '（留空，exclude: none）'}"] + [f"- {w}" for w in res["exclude_why"]]
    L += ["", "## 和声计划（MIDI，Q4）", ""]
    if m.get("midi"):
        L.append(f"- {'已写 ' + res['plan_path'] if res.get('plan_path') else '没写（见提醒）'}")
        L += [f"- {x}" for x in res["plan_info"]]
        name = Path(res["plan_path"]).name if res.get("plan_path") else "harmony-plan.yaml"
        L.append(f"- 出 MIDI：`sp.py midi 02_brief/{name} --out 03_suno_inputs/midi`；MIDI 起歌由你本人在 Simple 模式上传")
    else:
        weak = [x for x in m["used"] if midi_capable(x, ctx["atoms"][x]) and _suno(ctx["atoms"][x]).get("control") in ("weak", "none", None)]
        if weak:
            L.append(f"- 文字管不住，只写在 brief；要做实把矩阵的 midi 改成 true（Q4，要你本人在 Simple 模式上传）：{', '.join(weak)}")
        else:
            L.append("- 矩阵 midi 是 false，这首也没有只能靠 MIDI 做实的和声、旋律原子")
    L += ["", "## 段落兼容（compat.yaml，check-input 的原子层也会报）", ""]
    L += [f"- [{c['level']}] {c['code']} {c['message']}" for c in res["compat"]] or ["- 没有问题"]
    L += ["", "## 提醒", ""] + ([f"- {w}" for w in ctx["warnings"]] or ["- 无"])
    if ctx["notes"]:
        L += [f"- 说明：{n}" for n in ctx["notes"]]
    if res.get("check_errors"):
        L += ["", "## 输入卡基础检查的 ERROR", ""] + [f"- {e}" for e in res["check_errors"]]
    L += ["", "## 下一步", "", f"- `sp.py check-input {res['card_path']}`（每条 WARN 处理或写明理由）",
          "- 本地后期单：`02_brief/local-post.md`（只在 Suno 没做出来时才用）"]
    return "\n".join(L) + "\n"


def render_local_post(ctx: dict, rows: list[dict]) -> str:
    L = [f"# 本地后期单（sp.py compile，{_today()}）", "",
         "> 只在 Suno 没做出来时才在本地补（Q8）；本地处理出的是新文件，原始下载逐字节保留（铁律 8）。", "",
         "命令（参数以 `sp.py <命令> --help` 为准，用途见 references/local-studio.md 第 2 节）：",
         "1. 分轨不全时先拆：`sp.py separate <整曲.wav> --out <分轨目录>`（默认 full：先分人声和伴奏，再拆乐器）",
         "2. 建工程：`sp.py session --out <工程.rpp> --from <分轨目录> [--render]`",
         "3. 只在某几拍、某一句上做的（静音、甩延迟、收窄、倒放）：`sp.py moves apply`（references/post/local-moves.md）；某条原子的完整做法：`sp.py post-atoms for-atoms <原子 id>`",
         "4. 要变速、截段时：`sp.py stretch <音频> --out <新文件.wav> --from-bpm <原速> --to-bpm <目标速>`、`sp.py cut <音频> --out <目录> --bars ...`",
         ""]
    if not rows:
        return "\n".join(L + ["这首没有只能请求、要本地兜底的原子。", ""])
    L += ["| 原子 | 做什么 | 在哪几段 | Suno 照做程度 | 本地怎么补 | 听题（A 听到了 / B 弱 / C 没有） |", "|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| `{r['aid']}` {_md_cell(r['name'])} | {_md_cell(r['what'])} | {_md_cell(r['where'])} | {r['ctrl']} | "
                 f"{_md_cell(r['how'])} | {_md_cell(r['ask'])} |")
    return "\n".join(L) + "\n"


PLAN_SHA = "# compiled-sha1:"


def render_plan(plan: dict, name: str = "harmony-plan.yaml") -> str:
    body = yaml.safe_dump(plan, allow_unicode=True, sort_keys=False, width=100000)
    sha = hashlib.sha1(body.encode("utf-8")).hexdigest()
    return ("# 和声计划（sp.py compile 在 " + _today() + " 从段落矩阵编出；可以随便改，改过的计划重编时不会被覆盖）。\n"
            f"# 出 MIDI：sp.py midi 02_brief/{name} --out 03_suno_inputs/midi\n"
            "# MIDI 起歌要你本人在 Suno 的 Simple 模式上传（Q4）；级数和调式只写在这里和 brief，不进 Style（D1）。\n"
            f"{PLAN_SHA} {sha}\n" + body)


def _plan_untouched(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    m = re.search(rf"^{re.escape(PLAN_SHA)}\s*([0-9a-f]{{40}})\s*$", text, re.M)
    if not m:
        return False
    body = "".join(line + "\n" for line in text.splitlines() if not line.startswith("#"))
    return hashlib.sha1(body.encode("utf-8")).hexdigest() == m.group(1)


# ------------------------------------------------------------------ output paths
def _archive_if_changed(path: Path, new_text: str, log: list[str]) -> None:
    """Keep a file that is about to be overwritten with different content (hand edits, listening answers)."""
    try:
        if not path.exists() or path.read_text(encoding="utf-8") == new_text:
            return
    except OSError:
        return
    arch = path.parent / "_archive" / f"{path.stem}.{_stamp()}{path.suffix}"
    arch.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, arch)
    log.append(f"{path.name} 和这次不一样，旧的先存到 {arch}")


def card_target(project: Path, tier, out: str | None) -> Path:
    if out:
        return Path(out).resolve()
    return project / "03_suno_inputs" / ("suno-input-A.md" if str(tier or "").upper() == "A" else "suno-input.md")


def write_path(target: Path, force: bool, log: list[str], dry: bool) -> Path:
    if not target.exists():
        return target
    if not force:
        alt = target.with_name(target.stem + ".compiled" + target.suffix)
        log.append(f"{target.name} 已存在，没有覆盖：新卡写到 {alt.name}（确认后用 --force 覆盖，旧卡会先存进 _archive）")
        return alt
    arch = target.parent / "_archive" / f"{target.stem}.{_stamp()}{target.suffix}"
    if not dry:
        arch.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, arch)
    log.append(f"旧的 {target.name} 已存到 {arch}" if not dry else f"（--force：会先把旧的 {target.name} 存到 {arch.parent}）")
    return target


# ------------------------------------------------------------------ main
def compile_project(project: Path, matrix: Path | None = None, out: str | None = None, force: bool = False,
                    dry: bool = False) -> dict:
    log: list[str] = []
    ctx = load_context(project, matrix)
    m = ctx["m"]
    target0 = card_target(project, m.get("tier"), out)
    if not ctx["title"] and target0.exists():          # the song's real title, not the folder name
        try:
            ctx["title"] = _clean(CB.parse_sections(_read_text(target0)).get("title")) or None
        except (OSError, CompileError):
            ctx["title"] = None
    if not ctx["title"]:
        ctx["title"] = ctx["pj"].get("name") or project.name
        log.append(f"标题用了项目名“{ctx['title']}”：真正的歌名写进矩阵的 title")
    try:
        import creative_switches as cs  # noqa: PLC0415

        if not cs.enabled("atoms", project):
            log.append("说明：原子开关 atoms 在这个项目没打开，check-input 不跑原子层（AF 规则）；要打开就在 project.json 写 "
                       "\"creative\": {\"atoms\": \"on\"}（总开关 divergence 也要开着）")
    except Exception:  # noqa: BLE001
        pass
    target = card_target(project, m.get("tier"), out)
    raw_lyrics, lyr_from = lyrics_source(ctx, target)
    if lyr_from:
        log.append(f"歌词来自 {lyr_from}")
    ctx["lyric_sung"] = AM.sung_from_lyrics(m, raw_lyrics or "") if ctx["vocal_song"] else {}
    tags = section_tags(ctx)
    lyrics, lyric_rows = build_lyrics(ctx, tags, raw_lyrics)
    replaced = [row for row in lyric_rows if row["orig"] and row["source"] in ("按增减起草", "没有提示")
                and CB._tag_parts(row["orig"])[1] and row["orig"] != row["tag"]]
    if replaced:
        ctx["warnings"].append(f"{len(replaced)} 段原歌词标签里的提示换成了按矩阵起草的（对照见 compile-report.md 的“段落标签”）："
                               "要保留原来的提示，就把它写进矩阵这一段的 cue")
    if m.get("style"):
        style = _clean(m["style"])
        items = _duet_parts_out(style_items(ctx), ctx)
        if not ctx["vocal_song"]:
            items = [i for i in items if i["aid"][0] != "V"]
        dropped, src = [], "矩阵 style（原样，只合并空白）"
    else:
        style, items, dropped = draft_style(ctx)
        src = "按五句整句起草（P7c）"
    if not m.get("style") and not ctx.get("genre") and ctx.get("view"):   # P7b; P7f: like AM-11, only with a view
        ctx["warnings"].append("矩阵没写 genre（流派词）：P7 盲听里没写它的卡在“五秒像目标曲风”上更吃亏，Style 前 20 个词里要有流派词；在矩阵写一段"
                               "英文流派词（如 vocal house and dance-pop），编译器把它接在人声句后面、和速度写成一句")
    elif m.get("style") and ctx.get("genre") and ctx["genre"].lower() not in style.lower():
        ctx["notes"].append(f"矩阵写了整段 style，genre（{ctx['genre']}）没有加进去：要它就写进 style")
    missing = coverage(style, items, ctx["atoms"], m.get("tempo"))
    if missing:
        ctx["warnings"].append(f"文字通道的原子没写进 Style：{', '.join(missing)}（写了它们的意思但没用到可识别的写法也会算缺；在 phrases 里写你用的句子）")
    if dropped:
        ctx["warnings"].append("Style 超过 1000 字符，删掉的短语只留在 brief：" + "；".join(i["aid"] for i in dropped))
    style_hygiene(style, ctx)
    exclude, ex_why = draft_exclude(ctx, style)
    settings = settings_lines(ctx)
    if target.exists():                              # say when the new card's settings differ from the card it replaces
        try:
            old = CB.parse_settings(CB.parse_sections(_read_text(target)).get("settings", ""))
            new = CB.parse_settings("\n".join(settings))
            diff = [f"{k} {old[k]} → {new.get(k, '')}" for k in ("model", "style influence", "weirdness", "vocal gender", "max mode")
                    if k in old and old[k].strip().lower() != new.get(k, "").strip().lower()]
            if diff:
                ctx["warnings"].append("新卡的设置和原卡不一样（矩阵里没写的按默认）：" + "；".join(diff)
                                       + "。原卡是用户原话要的设置就写进矩阵（model、style_influence …）")
        except (OSError, CompileError):
            pass
    plan, plan_info, plan_path, plan_fed = None, [], None, set()
    if m.get("midi"):
        plan, pw, plan_info, plan_fed = harmony_plan(ctx)
        ctx["warnings"] += pw
    lp_rows = local_post_rows(ctx)
    route = routing(ctx, items, dropped, missing, tags, plan_fed if plan is not None else set(), lp_rows)
    card_text = render_card(ctx, settings, style, exclude, lyrics, route)
    wpath = write_path(target, force, log, dry)
    brief = project / "02_brief"
    if plan is not None:
        pp = brief / "harmony-plan.yaml"
        if pp.exists() and not force and not _plan_untouched(pp):
            pp = brief / "harmony-plan.compiled.yaml"
            log.append("02_brief/harmony-plan.yaml 改过了，没有覆盖：新计划写到 harmony-plan.compiled.yaml（--force 覆盖，旧的先存进 _archive）")
        elif pp.exists() and force and not dry:
            arch = brief / "_archive" / f"harmony-plan.{_stamp()}.yaml"
            arch.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pp, arch)
        plan_path = str(pp)
    compat_issues = AM.section_checks(m, ctx["atoms"], ctx["compat"], ctx["vocal_song"], AM.sung_from_lyrics(m, lyrics))
    s_hard, s_soft = AM.song_checks(m, m["used"], ctx["atoms"], ctx["compat"], ctx["vocal_song"])   # the same split as check-input
    compat_issues = ([{"level": "ERROR", "code": h[:3], "section": None, "index": None, "message": f"全曲：{h}"} for h in s_hard]
                     + [{"level": "INFO", "code": x[:3], "section": None, "index": None, "message": f"全曲：{x}"} for x in s_soft]
                     + compat_issues)
    check = [i for i in CB.check(card_text) if i["level"] == "ERROR"]
    res = {"project": str(project), "card_path": str(wpath), "target": str(target), "style": style, "style_source": src,
           "missing": missing, "dropped": dropped, "exclude": exclude, "exclude_why": ex_why, "lyric_rows": lyric_rows,
           "route": route, "plan": plan, "plan_info": plan_info, "plan_path": plan_path, "compat": compat_issues,
           "check_errors": [f"{i['field']}: {i['message']}" for i in check], "tags": [t["tag"] for t in tags],
           "settings": settings, "log": log}
    ctx["warnings"][:] = list(dict.fromkeys(ctx["warnings"]))     # two sections with the same name give the same message
    ctx["notes"][:] = list(dict.fromkeys(ctx["notes"]))
    report = render_report(ctx, res)
    local = render_local_post(ctx, lp_rows)
    res.update({"card_text": card_text, "report_text": report, "local_text": local,
                "plan_text": render_plan(plan, Path(plan_path).name) if plan is not None and plan_path else None,
                "warnings": ctx["warnings"], "notes": ctx["notes"]})
    if dry:
        return res
    wpath.parent.mkdir(parents=True, exist_ok=True)
    if wpath != target:
        _archive_if_changed(wpath, card_text, log)   # a .compiled.md you were reviewing (and maybe editing) is kept
    wpath.write_text(card_text, encoding="utf-8", newline="\n")
    brief.mkdir(parents=True, exist_ok=True)
    (brief / "compile-report.md").write_text(report, encoding="utf-8", newline="\n")    # a report: regenerated every time
    _archive_if_changed(brief / "local-post.md", local, log)                            # it has the listening answers
    (brief / "local-post.md").write_text(local, encoding="utf-8", newline="\n")
    written = [str(wpath), str(brief / "compile-report.md"), str(brief / "local-post.md")]
    if plan is not None and plan_path:
        if Path(plan_path).name != "harmony-plan.yaml":
            _archive_if_changed(Path(plan_path), res["plan_text"], log)
        Path(plan_path).write_text(res["plan_text"], encoding="utf-8", newline="\n")
        written.append(plan_path)
    if wpath == target:                              # the ledger reads the real card: write the matrix back only with it
        wb = AM.write_back(project, m)
        if wb:
            written.append(f"{wb}（写回 matrix 和 change_pattern，旧配方先存进 02_brief/_archive）")
    else:
        log.append("配方没有写回 matrix：新卡还在 .compiled.md；确认后 --force 写成正式卡时才写回（账本读的是正式卡）")
    res["written"] = written
    return res


def _summary(res: dict) -> dict:
    keep = ("project", "card_path", "target", "style", "style_source", "missing", "exclude", "tags", "settings", "plan_path",
            "check_errors", "warnings", "notes", "log")
    out = {"ok": True, **{k: res.get(k) for k in keep}}
    out["style_chars"] = len(res.get("style") or "")
    out["dropped"] = [i["aid"] for i in res.get("dropped") or []]
    out["compat"] = [f"[{c['level']}] {c['code']} {c['message']}" for c in res.get("compat") or []]
    out["written"] = res.get("written", [])
    return out


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="sp.py compile", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("project", help="项目目录，或 <工作区>\\projects 下的项目名")
    p.add_argument("--matrix", type=Path, help="段落矩阵（默认 02_brief/atoms-matrix.yaml）")
    p.add_argument("--out", help="输入卡路径，相对路径按当前目录算（默认按档：A 档 03_suno_inputs/suno-input-A.md，其余 suno-input.md）")
    p.add_argument("--force", action="store_true", help="覆盖已有的输入卡（旧卡先存进 _archive）")
    p.add_argument("--dry-run", action="store_true", help="全部打到屏幕，什么都不写")
    p.add_argument("--json", action="store_true", help="只打一段 JSON 摘要（不加 --dry-run 时照样写文件）")
    a = p.parse_args(argv)
    project = resolve_project(a.project)
    if not project:
        msg = f"找不到项目：{a.project}（要有 project.json）"
        print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False) if a.json else msg)
        return 2
    try:
        res = compile_project(project, a.matrix, a.out, a.force, a.dry_run)
    except CompileError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False) if a.json else f"没有编译：{e}")
        return 2
    if a.json:
        print(json.dumps(_summary(res), ensure_ascii=False, indent=1))
        return 0
    for line in res["log"]:
        print(line)
    for w in res["warnings"]:
        print(f"提醒：{w}")
    for n in res["notes"]:
        print(f"说明：{n}")
    if a.dry_run:
        print("\n===== 输入卡（--dry-run，没有写）=====\n" + res["card_text"])
        print("===== 编译报告 =====\n" + res["report_text"])
        print("===== 本地后期单 =====\n" + res["local_text"])
        if res.get("plan_text"):
            print("===== 和声计划 =====\n" + res["plan_text"])
    else:
        for w in res.get("written") or []:
            print(f"已写 {w}")
    print(f"Style {len(res['style'])} 字符；Exclude：{', '.join(res['exclude']) or '（留空）'}；段落 {len(res['tags'])} 个")
    if res["missing"]:
        print(f"Style 缺的文字通道原子：{', '.join(res['missing'])}")
    n_err = sum(1 for c in res["compat"] if c["level"] == "ERROR")
    if res["compat"]:
        print(f"段落兼容（compat.yaml）：ERROR {n_err} 条，WARN {len(res['compat']) - n_err} 条，明细在 compile-report.md")
    for e in res["check_errors"]:
        print(f"[ERROR] {e}")
    print(f"下一步：sp.py check-input {res['card_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
