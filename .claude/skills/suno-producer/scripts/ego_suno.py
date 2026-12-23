"""Suno's Create page in ego lite, the user's own logged-in browser (sp.py ego, 2026-12-22).

    sp.py ego doctor [--open]        is ego lite there and open, is Suno signed in, credits, model, what the form holds
    sp.py ego fill <song>            put 03_suno_inputs/suno-input.md into the form, read every field back, leave the page
                                     open for the user; never presses Create
    sp.py ego create <song>          fill, read back, press Create once, wait for the clips, write takes.csv
    sp.py ego collect <song>         after a create that ended early: find its clips and write takes.csv; never presses Create

Everything runs in a background task space (ego_bridge.py): the user's own tabs and focus are left alone. The form is read
by structure (field labels, radio values, slider values) in the English, Chinese and Korean interface. A captcha, a
sign-in page or a payment window stops the run and hands the page to the user. Create is pressed at most once per run and
never again on a timeout; what was on the page before the click is kept in 04_takes/ego-last-create.json. Protocol: references/ego-operator.md.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import ego_bridge as eb  # noqa: E402
from common import now_iso, read_json, resolve_project, utf8_stdio, write_json  # noqa: E402
from studio_export import (  # noqa: E402
    LOCAL_DIR, SUNO_BASE, BrowserError, ConfigError, NeedUser, StudioExportError, StudioPageDriver, UIError, load_selectors,
)

SPACE = "suno-producer create"
VARIETY = ("Off", "Normal", "High", "Extra", "Max")
CLIP_WAIT_S = 300.0           # assumption: the documented five minutes before "no new clip" is reported
TEXTS = ("title", "style", "exclude", "lyrics")
ATTACH_CN = {"audio": "音频", "voice": "Voice", "inspo": "灵感（Inspo）"}
FORM_MEMORY = LOCAL_DIR / "ego-form.json"        # hashes of texts this script put into the form, to tell them from a user's draft
LAST_CREATE = "ego-last-create.json"             # in 04_takes/: the page before the last click on Create, for `collect`
BROKEN = "broken"                                # last_create(): the file is there and cannot be read
UUID_RE = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)
FIELD_CN = {"title": "标题", "style": "Style", "exclude": "Exclude", "lyrics": "歌词", "model": "模型", "gender": "人声性别",
            "duration": "时长", "max_mode": "Max Mode", "weirdness": "Weirdness", "style_influence": "Style Influence",
            "variety": "Variety", "personalize": "Personalize（我的品味）"}

FORM_JS = r"""
(() => {
const C = __CONFIG__;
if (window.__ef && window.__ef.v === C.v) return true;
const norm = s => String(s == null ? '' : s).replace(/[\s\u00a0\u200b]+/g, ' ').trim();
const rx = name => new RegExp((C.labels[name] || ['(?!)']).join('|'), 'i');
const vis = e => { if (!e || !e.isConnected) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const lab = e => { const by = e.getAttribute('aria-labelledby'); return norm(e.getAttribute('aria-label') || (by ? by.split(/\s+/).map(i => document.getElementById(i)?.textContent || '').join(' ') : '') || e.getAttribute('placeholder') || ''); };
const field = name => { for (const s of C.fields[name]) { let l = []; try { l = [...document.querySelectorAll(s)]; } catch (e) {} const e = l.find(vis); if (e) return e; } return null; };
// The page holds more than one create form (Songs, Sounds...). Everything is looked up inside the one with the Styles box.
const root = () => { const a = field('style'), b = field('title'); if (!a) return null; if (!b) return document.body; let e = a; while (e && !e.contains(b)) e = e.parentElement; return e || document.body; };
const group = name => { const r = root(); if (!r) return null; return [...r.querySelectorAll('fieldset,[role=group],[role=radiogroup]')].find(g => rx(name).test(lab(g))) || null; };
const range = name => { const r = root(); return r ? [...r.querySelectorAll('input[type=range],[role=slider]')].find(e => rx(name).test(lab(e))) || null : null; };
const rangeVal = name => { const e = range(name); if (!e) return null; const v = e.value ?? e.getAttribute('aria-valuenow'); return v === null || v === '' ? null : Number(v); };
const radioOn = name => { const g = group(name); if (!g) return null; const e = [...g.querySelectorAll('input[type=radio]')].find(x => x.checked); return e ? e.value : null; };
const gender = () => { const g = group('vocalGender'); if (!g) return null; const on = [...g.querySelectorAll('button')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => norm(b.innerText)); if (!on.length) return ''; return rx('female').test(on[0]) ? 'female' : rx('male').test(on[0]) ? 'male' : '?'; };
const lyricLines = () => { const e = field('lyrics'); if (!e) return null; if (e.value !== undefined && e.tagName !== 'DIV') return e.value; const kids = [...e.children]; return (kids.length ? kids.map(k => k.textContent.replace(/[\u200b\ufeff]/g, '')) : [e.textContent]).join('\n'); };
const moreBtn = () => { const r = root(); return r ? [...r.querySelectorAll('[aria-expanded]')].find(e => rx('moreOptions').test(norm(e.innerText)) || rx('moreOptions').test(lab(e))) || null : null; };
const tab = name => [...document.querySelectorAll('[role=tab]')].filter(vis).find(e => rx(name).test(norm(e.innerText))) || null;
const VER = /^v\d+(\.\d+)?(-[a-z]+)?\b/i;
const modelBtn = () => [...document.querySelectorAll('button')].filter(vis).find(b => VER.test(norm(b.innerText)) && (b.getAttribute('aria-haspopup') || b.hasAttribute('aria-expanded'))) || null;
// One Create button or none: the exact "Create song" name first, never a navigation entry, never a pick between several.
const createBtn = () => { const l = [...document.querySelectorAll('button')].filter(b => vis(b) && !b.closest('nav,a,aside')); const a = l.filter(b => rx('createSong').test(lab(b))), b2 = l.filter(b => rx('create').test(lab(b)) || rx('create').test(norm(b.innerText))); return a.length === 1 ? a[0] : !a.length && b2.length === 1 ? b2[0] : null; };
// Audio, Voice and Inspo each have an "add" button above the lyrics while nothing is attached (2026-12-22). A missing one
// means something hangs there. null = none of the three found, so nothing can be said.
const attached = () => { const l = [...document.querySelectorAll('button:not([role=tab])')].filter(vis); const has = n => l.some(b => rx(n).test(lab(b)) || rx(n).test(norm(b.innerText))); const m = [['audio', 'addAudio'], ['voice', 'addVoice'], ['inspo', 'addInspo']].filter(([, n]) => !has(n)).map(([k]) => k); return m.length === 3 ? null : m; };
const count = () => { const e = field('lyrics'); let p = e; for (let i = 0; p && i < 8; i++, p = p.parentElement) { const m = norm(p.innerText).match(/(\d[\d,]*)\s*\/\s*5[,.]?000/); if (m) return Number(m[1].replace(/,/g, '')); const n = norm(p.innerText).match(/(\d[\d,]*) of 5[,.]?000/); if (n) return Number(n[1].replace(/,/g, '')); } return null; };
const spot = e => { if (!e) return null; e.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'}); const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + Math.min(r.height / 2, 24), h = document.elementFromPoint(x, y); return {x, y, label: (lab(e) || norm(e.innerText)).slice(0, 80), free: !!h && (h === e || e.contains(h) || h.contains(e)), disabled: !!e.disabled || e.getAttribute('aria-disabled') === 'true'}; };
const optionEl = (name, value) => {
  const g = group(name); if (!g) return null;
  if (name === 'vocalGender') return [...g.querySelectorAll('button')].find(b => rx(value).test(norm(b.innerText))) || null;
  const i = [...g.querySelectorAll('input[type=radio]')].find(x => x.value === value); if (!i) return null;
  return i.closest('label') || (i.id && document.querySelector(`label[for="${i.id}"]`)) || i.parentElement;
};
window.__ef = {
  v: C.v,
  state: () => ({
    form: !!root(), songs: tab('songs')?.getAttribute('aria-selected') ?? null, advanced: tab('advanced')?.getAttribute('aria-selected') ?? null, more: moreBtn()?.getAttribute('aria-expanded') ?? null,
    title: field('title')?.value ?? null, style: field('style')?.value ?? null, exclude: field('exclude')?.value ?? null,
    lyrics: lyricLines(), lyrics_count: count(), model: modelBtn() ? norm(modelBtn().innerText).match(VER)?.[0] ?? null : null,
    gender: gender(), duration: radioOn('duration'), max_mode: radioOn('maxMode'), personalize: radioOn('personalize'),
    weirdness: rangeVal('weirdness'), style_influence: rangeVal('styleInfluence'), variety: rangeVal('variety'),
    attached: attached(), create: createBtn() ? {disabled: !!createBtn().disabled} : null,
  }),
  at: (kind, name, value) => {
    if (kind === 'field') return spot(field(name));
    if (kind === 'tab') return spot(tab(name));
    if (kind === 'more') return spot(moreBtn());
    if (kind === 'model') return spot(modelBtn());
    if (kind === 'create') return spot(createBtn());
    if (kind === 'option') return spot(optionEl(name, value));
    if (kind === 'number') { const r = root(); return r ? spot([...r.querySelectorAll('input[type=text],input:not([type]),input[type=number]')].filter(vis).find(e => rx(name).test(lab(e)))) : null; }
    if (kind === 'modelItem') { const box = [...document.querySelectorAll('[role=dialog],[role=menu],[role=listbox]')].filter(vis).pop(); if (!box) return null; const want = String(value).toLowerCase(); const e = [...box.querySelectorAll('*')].filter(vis).find(x => ![...x.children].some(c => norm(c.innerText)) && norm(x.innerText).toLowerCase() === want); return spot(e); }
    if (kind === 'combo') { const r = root(); return r ? spot([...r.querySelectorAll('[role=combobox]')].filter(vis).find(e => rx(name).test(lab(e)))) : null; }
    if (kind === 'comboItem') { const l = [...document.querySelectorAll('[role=option]')].filter(vis); return l.length ? spot(l[Number(value)]) : null; }
    return null;
  },
  models: () => { const box = [...document.querySelectorAll('[role=dialog],[role=menu],[role=listbox]')].filter(vis).pop(); if (!box) return []; return [...new Set([...box.querySelectorAll('*')].filter(e => vis(e) && !e.children.length).map(e => norm(e.innerText)).filter(t => new RegExp(VER.source + '$', 'i').test(t)))]; },
  focused: () => { const e = document.activeElement; return e ? lab(e) || e.tagName : ''; },
  focusField: name => { const e = field(name); if (!e) return false; e.focus(); return document.activeElement === e || e.contains(document.activeElement); },
  rows: () => [...document.querySelectorAll('[data-testid=clip-row],[data-testid="clip-row"]')].map(r => { const a = r.querySelector('a[href*="/song/"]'); const m = a && (a.getAttribute('href') || '').match(/\/song\/([0-9a-f-]{36})/i); if (!m) return null; const title = norm(r.getAttribute('aria-label') || a.innerText); return {id: m[1].toLowerCase(), title, studio: /(^|\s)STUDIO(\s|$)/.test(norm(r.innerText).replace(title, ' '))}; }).filter(Boolean),
};
return true;
})()
"""


# ------------------------------------------------------------------ what the card asks for
def card_target(card: Path) -> dict[str, Any]:
    """The form values one suno-input.md asks for. Same reader and limits as the MCP route (mcp_io.build_mcp_payload)."""
    from char_budget import parse_sections, parse_settings  # noqa: PLC0415
    from mcp_io import _strip_paren_note, build_mcp_payload  # noqa: PLC0415

    p = build_mcp_payload(card)
    st = parse_settings(parse_sections(card.read_text(encoding="utf-8-sig", errors="replace")).get("settings", ""))
    said = {k: _strip_paren_note(re.sub(r"<!--.*?-->", "", st.get(k) or "")).strip() for k in ("voice", "audio influence", "duration")}
    manual = [f"{cn}：卡上写了 {said[k]}，脚本不会设，要在页面上手动设" for k, cn in (("voice", "Voice"), ("audio influence", "Audio Influence")) if said[k]]
    if said["duration"] and said["duration"].lower() not in ("auto", "自动"):
        manual.append(f"时长：卡上写了 {said['duration']}，脚本只会选自动，要在页面上手动设")
    a = p["mcp_args"]
    c = a.get("controls") or {}
    pct = lambda k: 50 if c.get(k) is None else int(round(float(c[k]) * 100))  # noqa: E731
    return {
        "title": a["title"], "style": a["style"], "exclude": a.get("negative_style", ""), "lyrics": a.get("lyrics", ""),
        "model": a["model"], "gender": a.get("vocal_gender", ""), "duration": "auto",
        "max_mode": "on" if a.get("max_mode") else "off", "weirdness": pct("weirdness"), "style_influence": pct("style_influence"),
        "variety": int(c.get("variety") or 0), "personalize": "off", "warnings": p["warnings"], "manual": manual,
    }


def _lines(s: str | None) -> list[str]:
    return [ln.strip() for ln in str(s or "").replace("\r\n", "\n").split("\n") if ln.strip()]


def utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def compare(want: dict[str, Any], st: dict[str, Any], fields: tuple[str, ...] | None = None) -> list[str]:
    """What the form does not have the way the card asks for it. An unreadable value counts as a difference."""
    bad: list[str] = []
    for k in fields or tuple(FIELD_CN):
        w, g = want[k], st.get(k)
        if k == "lyrics":
            a, b = _lines(w), _lines(g)
            if g is None:
                bad.append("歌词：读不到歌词框")
            elif a != b:
                i = next((i for i in range(max(len(a), len(b))) if i >= len(a) or i >= len(b) or a[i] != b[i]), 0)
                bad.append(f"歌词第 {i + 1} 行：卡「{a[i][:30] if i < len(a) else '（没有）'}」，页面「{b[i][:30] if i < len(b) else '（没有）'}」")
            elif st.get("lyrics_count") is not None and abs(int(st["lyrics_count"]) - utf16_len(w)) > w.count("\n") + 1:
                bad.append(f"歌词字数：卡 {utf16_len(w)}，页面 {st['lyrics_count']}")
        elif k in ("title", "style", "exclude"):
            if g is None:
                bad.append(f"{FIELD_CN[k]}：读不到输入框")
            elif str(g).strip() != str(w).strip():
                bad.append(f"{FIELD_CN[k]}：卡 {len(str(w))} 字，页面 {len(str(g))} 字，内容不一样")
        elif k == "model":
            if str(g or "").lower() != str(w).lower():
                bad.append(f"模型：卡 {w}，页面 {g or '读不到'}")
        elif k in ("weirdness", "style_influence", "variety"):
            if g is None or int(round(float(g))) != int(w):
                nm = (lambda v: VARIETY[int(v)] if k == "variety" and v is not None and 0 <= int(v) < 5 else v)
                bad.append(f"{FIELD_CN[k]}：卡 {nm(w)}，页面 {nm(g) if g is not None else '读不到'}")
        elif g is None or str(g) != str(w):
            bad.append(f"{FIELD_CN[k]}：卡 {w or '不选'}，页面 {'读不到' if g is None else (g or '不选')}")
    return bad


def draft_of(st: dict[str, Any]) -> dict[str, int]:
    """Text already in the form, as character counts (the text itself is the user's and is not printed)."""
    return {k: len(str(st.get(k) or "").strip()) for k in ("title", "style", "exclude", "lyrics") if str(st.get(k) or "").strip()}


def _mark(field: str, text: str | None) -> str:
    return hashlib.sha256((field + "\0" + "\n".join(_lines(text))).encode("utf-8")).hexdigest()


def _written() -> list[str]:
    try:
        return list((read_json(FORM_MEMORY, {}) or {}).get("texts") or [])
    except (OSError, ValueError, AttributeError):
        return []                                # worst case: our own old text is taken for a draft and left alone


def remember(want: dict[str, Any]) -> None:
    """Note, as hashes only, what is about to be written into the form."""
    old = _written()
    new = [m for k in TEXTS if str(want.get(k) or "").strip() and (m := _mark(k, want[k])) not in old]
    if new:
        with contextlib.suppress(OSError):
            write_json(FORM_MEMORY, {"texts": [*old, *new][-200:]})


def foreign(want: dict[str, Any], st: dict[str, Any]) -> dict[str, int]:
    """Text in the form that is neither this card's nor something this script wrote earlier: the user's own draft."""
    ours = set(_written())
    return {k: n for k, n in draft_of(st).items() if _lines(st[k]) != _lines(want[k]) and _mark(k, st[k]) not in ours}


# ------------------------------------------------------------------ the driver
class CreateDriver(StudioPageDriver):
    """The Create form. Clicks go only to the controls FORM_JS finds by structure; there is no free-form click here."""

    def __init__(self, session: Any, sel: dict[str, Any], base_url: str = SUNO_BASE):
        super().__init__(session, sel, base_url)
        cfg = {"v": sel["v"], "fields": sel["fields"], "labels": sel["labels"]}
        self.form_lib = FORM_JS.replace("__CONFIG__", json.dumps(cfg, ensure_ascii=False))
        self.pressed_create = False
        self.click_refused = False               # the user took the page over at the very moment of the click

    def f(self, fn: str, *args: Any) -> Any:
        assert self.p is not None
        code = (f"(window.__ef && window.__ef.v === {json.dumps(self.sel['v'])}) ? window.__ef.{fn}("
                f"{','.join(json.dumps(a, ensure_ascii=False) for a in args)}) : '__EF_MISSING__'")
        v = self.p.js(code)
        if v == "__EF_MISSING__":
            self.p.js(self.form_lib)
            v = self.p.js(code)
            if v == "__EF_MISSING__":
                raise BrowserError("页面脚本注入失败")
        return v

    def state(self) -> dict[str, Any]:
        return self.f("state")

    def locate(self, what: str, kind: str, name: str = "", value: Any = "") -> dict[str, Any]:
        spot = None
        for _ in range(10):                      # menus and folding panels need a moment to settle
            spot = self.f("at", kind, name, value)
            if spot and spot["free"]:
                break
            time.sleep(0.2)
        if not spot:
            raise UIError(f"找不到「{what}」")
        if not spot["free"]:
            raise UIError(f"「{what}」被别的东西挡住了")
        if spot["disabled"]:
            raise UIError(f"「{what}」是灰的，点不了")
        return spot

    def press_at(self, what: str, kind: str, name: str = "", value: Any = "") -> None:
        assert self.p is not None
        spot = self.locate(what, kind, name, value)
        self.p.mouse_click(spot["x"], spot["y"])

    def open_create(self) -> dict[str, Any]:
        if self.path() != "/create":
            self.navigate("/create")
        # In Simple mode the full form is not on the page yet, so the mode tabs count as "loaded" too.
        try:
            self.wait_for(lambda: self.f("state")["form"] or self.f("state")["advanced"] is not None or self.call("auth")["signIn"], 40, "创作表单")
        finally:
            self.handle_overlays()
        for tab, what in (("songs", "歌曲标签"), ("advanced", "高级标签")):
            if self.state()[tab] == "false":
                self.press_at(what, "tab", tab)
                self.wait_for(lambda: self.state()[tab] == "true", 6, f"切到{what}")
        self.wait_for(lambda: self.f("state")["form"], 10, "高级模式的表单")
        self.open_more()                         # Exclude and the settings sit in there; a draft in them counts too
        return self.settled()

    def settled(self, timeout: float = 15.0, quiet: float = 2.5) -> dict[str, Any]:
        """The form once it has not changed for `quiet` seconds. Suno fills in the plan-dependent controls (Max Mode) and an
        unfinished draft a moment after the page shows, so one early read can miss both (seen 2026-12-22). A control that
        never becomes readable is reported by the caller, not waited for any longer."""
        t0 = same = time.time()
        last = None
        while True:
            st, now = self.state(), time.time()
            if st != last:
                last, same = st, now
            elif now - same >= quiet and (all(st.get(k) is not None for k in FIELD_CN) or now - t0 > timeout):
                return st
            if now - t0 > timeout * 2:
                return st
            time.sleep(0.5)

    def open_more(self) -> None:
        if self.state()["more"] == "false":
            self.press_at("更多选项", "more")
            self.wait_for(lambda: self.state()["more"] == "true", 5, "展开更多选项")
            time.sleep(0.4)

    def set_field(self, name: str, text: str) -> None:
        assert self.p is not None
        if (self.state().get(name) or "").strip() == text.strip() and name != "lyrics":
            return
        self.press_at(FIELD_CN[name], "field", name)
        if not self.f("focusField", name):
            raise UIError(f"{FIELD_CN[name]}点进去了但没有获得焦点")
        self.p.select_all()
        self.p.press("Delete")
        if text:
            self.p.insert_text(text)
        time.sleep(0.15)

    def set_lyrics(self, text: str) -> None:
        assert self.p is not None
        for how in ("lines", "paste"):
            for _ in range(3):
                self.set_field("lyrics", "")
                if not _lines(self.state()["lyrics"]):
                    break
            else:
                raise UIError("歌词框清不空")
            if not text:
                return
            if how == "lines":
                for i, line in enumerate(text.split("\n")):
                    if i:
                        self.p.press("Enter")
                    if line:
                        self.p.insert_text(line)
            else:
                self.p.paste(text)               # ego restores the user's clipboard afterwards
            time.sleep(0.4)
            if _lines(self.state()["lyrics"]) == _lines(text):
                return
        raise UIError("歌词写进去以后和卡对不上")

    def set_model(self, want: str) -> list[str]:
        if str(self.state()["model"] or "").lower() == want.lower():
            return []
        self.press_at("模型按钮", "model")
        names = self.wait_for(lambda: self.f("models"), 6, "模型列表")
        if want.lower() not in [n.lower() for n in names]:
            self.escape()
            raise UIError(f"模型列表里没有 {want}，有的是 {'、'.join(names)}")
        self.press_at(want, "modelItem", "", want)
        self.wait_for(lambda: str(self.state()["model"] or "").lower() == want.lower(), 6, f"切到 {want}")
        return names

    def set_option(self, key: str, group: str, want: str) -> None:
        cur = self.state()[key]
        if cur == want:
            return
        if cur is None:
            raise UIError(f"读不到「{FIELD_CN[key]}」现在的值，不去点它")
        if key == "gender" and not want:
            self.press_at(f"{FIELD_CN[key]}：取消 {cur}", "option", group, cur)      # pressing the chosen one again clears it
        else:
            self.press_at(f"{FIELD_CN[key]}：{want}", "option", group, want)
        self.wait_for(lambda: self.state()[key] == want, 5, f"{FIELD_CN[key]} 变成 {want or '不选'}")

    def set_number(self, key: str, label: str, want: int) -> None:
        assert self.p is not None
        if self.state()[key] == want:
            return
        self.press_at(FIELD_CN[key], "number", label)
        self.p.select_all()
        self.p.insert_text(str(want))
        self.p.press("Enter")
        self.wait_for(lambda: self.state()[key] == want, 5, f"{FIELD_CN[key]} 变成 {want}")

    def set_variety(self, want: int) -> None:
        if self.state()["variety"] == want:
            return
        self.press_at("Variety 下拉", "combo", "variety")
        self.press_at(f"Variety：{VARIETY[want]}", "comboItem", "", want)
        self.wait_for(lambda: self.state()["variety"] == want, 5, f"Variety 变成 {VARIETY[want]}")

    def fill(self, want: dict[str, Any]) -> list[str]:
        """Put the card into the form, then read everything back. Returns the differences that are left."""
        self.open_more()
        blind = [FIELD_CN[k] for k in TEXTS if self.state().get(k) is None]
        if blind:
            raise UIError(f"读不到 {'、'.join(blind)}，不知道里面有没有东西，没有动表单")
        remember(want)
        self.set_model(want["model"])
        self.set_field("title", want["title"])
        self.set_field("style", want["style"])
        self.set_field("exclude", want["exclude"])
        self.set_lyrics(want["lyrics"])
        self.set_option("gender", "vocalGender", want["gender"])
        self.set_option("duration", "duration", want["duration"])
        self.set_option("max_mode", "maxMode", want["max_mode"])
        self.set_number("weirdness", "weirdness", want["weirdness"])
        self.set_number("style_influence", "styleInfluence", want["style_influence"])
        self.set_variety(want["variety"])
        self.set_option("personalize", "personalize", want["personalize"])
        time.sleep(0.3)
        return compare(want, self.state())

    def press_create(self, before_click: Any = lambda: None) -> None:
        """Once per run. A second call is a bug in the caller, not something to retry. From the moment the click is sent the
        run counts as pressed, even when no answer comes back. before_click runs when the button is found and free, so a
        record it writes always belongs to a click."""
        assert self.p is not None
        if self.pressed_create:
            raise UIError("这次已经点过一次创建，不再点第二次")
        spot = self.locate("创建", "create")
        before_click()
        self.pressed_create = True
        try:
            self.p.mouse_click(spot["x"], spot["y"])
        except eb.EgoUserControl:
            self.click_refused = True
            raise

    def rows(self, timeout: float = 12.0) -> list[dict[str, str]]:
        """The song list, newest first, once it has stopped loading. An empty list is only believed after the full wait."""
        t0 = same = time.time()
        last: list[dict[str, str]] | None = None
        while True:
            now, cur = time.time(), list({r["id"]: r for r in (self.f("rows") or [])}.values())
            if cur != last:
                last, same = cur, now
            if (cur and now - same >= 2.0) or now - t0 > timeout:
                return cur
            time.sleep(0.5)

    @staticmethod
    def new_rows(rows: list[dict[str, Any]], title: str, before: set[str], skip: set[str] = frozenset()) -> list[dict[str, Any]]:  # type: ignore[assignment]
        """Rows of this song that came after the click: same title, and above every row of `before`, the list as it was at
        the click. A row further down is an old one that loaded late; another title may come from another device; a Studio
        copy is not a take. None of `before` in sight = the list is not in order yet, nothing can be told from it.
        `skip` are clips already on record: left out of the answer, but no border, since the second clip can sit below the first."""
        squeeze = lambda t: re.sub(r"\s+", "", t or "")  # noqa: E731
        top = next((i for i, r in enumerate(rows) if r["id"] in before), None if before else len(rows))
        return list({r["id"]: r for r in rows[:top] if squeeze(r["title"]) == squeeze(title) and r["id"] not in skip and not r.get("studio")}.values()) if top is not None else []

    def wait_clips(self, title: str, before: set[str], skip: set[str] = frozenset(), timeout: float = CLIP_WAIT_S) -> list[dict[str, str]]:  # type: ignore[assignment]
        t0, first, mine = time.time(), 0.0, []
        while time.time() - t0 < timeout:
            time.sleep(1.0)
            self.handle_blockers()
            mine = self.new_rows(self.f("rows") or [], title, before, skip)
            if mine and not first:
                first = time.time()
            if len(mine) >= 2 or (mine and time.time() - first > 20):
                break
        return mine

    def credits_after(self, before: int, timeout: float = 20.0) -> int | None:
        """The balance once it has moved; the number can lag behind the song list. None = it never moved."""
        t0, last = time.time(), None
        while time.time() - t0 < timeout:
            n = self.credits(2.0)
            if n is not None and n != before and n == last:
                return n
            last = n
            time.sleep(0.8)
        return None

    def handle_blockers(self) -> None:
        """After Create: stop for a captcha, a payment or a sign-in window, and leave every other window alone."""
        b = self.call("blockers")
        if b["captcha"]:
            raise NeedUser("页面出现人机验证，要你在 ego 里完成")
        for d in b["dialogs"]:
            for k, what in (("paywall", "付费或升级窗口"), ("terms", "条款确认"), ("login", "登录窗口")):
                if self.cls[k].search(d):
                    raise NeedUser(f"页面弹出{what}，停下交给你：{d[:100]}")


# ------------------------------------------------------------------ commands
def open_session(name: str = SPACE) -> eb.EgoSession:
    st = eb.status()
    if not st["installed"]:
        raise ConfigError("这台电脑没装 ego lite。改用官方 Suno MCP、Claude in Chrome（chrome-operator.md）或手动操作卡")
    if not st["running"]:
        raise NeedUser(f"ego lite 没开（{st['why']}）。运行 sp.py ego doctor --open 用桌面快捷方式打开它，再重跑")
    return eb.EgoSession(name, errors=(BrowserError, UIError)).start()


def give_page(sess: Any) -> str:
    """Hand the page to the user and say what really happened to it."""
    return "页面留在 ego 里给你" if sess.hand_off() else f"没能把控制权交给你（ego 没回应），页面没关，在 ego 里找任务空间「{sess.bridge.space.get('space') or sess.bridge.name}」"


def last_create(project: Path) -> Any:
    """What the last click on Create left behind: a dict, None, or BROKEN when the file cannot be read."""
    try:
        v = read_json(project / "04_takes" / LAST_CREATE, None)
    except ValueError:
        return BROKEN
    return v if v is None or (isinstance(v, dict) and v.get("title")) else BROKEN


def put_aside(project: Path) -> None:
    f = project / "04_takes" / LAST_CREATE
    f.replace(f.with_name(f"ego-create-{time.strftime('%Y%m%d-%H%M%S')}.json"))


def tables_ready(project: Path) -> None:
    """takes.csv can be read and written: asked before credits are spent, not after."""
    from mcp_io import load_takes, takes_tables  # noqa: PLC0415

    try:
        for p in takes_tables(project):
            load_takes(p)
            if p.is_file():
                open(p, "r+b").close()
    except PermissionError as exc:
        raise ConfigError(f"{exc.filename} 被别的程序占着（多半是 Excel 开着），记不进去。没有打开页面，关掉它再跑") from exc
    except OSError as exc:
        raise ConfigError(f"{exc}。没有打开页面") from exc


def unsettled(last: Any) -> bool:
    """The last press of Create has no result yet: not in takes.csv, and not known to have made nothing. A song the user
    pressed Create for themselves (`collect --ids`) has no time of the click, only its clips."""
    return isinstance(last, dict) and bool(last.get("pressed_at") or last.get("clips")) and not last.get("recorded") and not last.get("nothing")


def find_card(project: Path, card: str | None) -> Path:
    p = Path(card) if card else project / "03_suno_inputs" / "suno-input.md"
    if not p.is_file():
        raise ConfigError(f"找不到输入卡：{p}")
    return p


def describe(st: dict[str, Any]) -> str:
    v = st.get("variety")
    return (f"模型 {st.get('model')}，人声性别 {st.get('gender') or '不选'}，时长 {st.get('duration')}，Max Mode {st.get('max_mode')}，"
            f"Weirdness {st.get('weirdness')}，Style Influence {st.get('style_influence')}，"
            f"Variety {VARIETY[int(v)] if v is not None and 0 <= int(v) < 5 else v}，Personalize {st.get('personalize')}")


def record_clips(project: Path, clips: list[dict[str, str]], want: dict[str, Any], form: dict[str, Any], cost: int | None) -> tuple[Path, int]:
    """Clips into takes.csv: (file, rows added). A cost nobody could read stays empty instead of 0."""
    from mcp_io import merge_clips_into_takes  # noqa: PLC0415

    rows = [{
        "id": c["id"], "title": c["title"], "model": form.get("model") or want["model"], "take_prefix": "web",
        "note": "via ego lite" + ("" if cost is not None else "；积分没读准"),
        "metadata": {"max_mode": want["max_mode"] == "on", "style": want["style"], "negative_style": want["exclude"],
                     "controls": {"variety": VARIETY[want["variety"]], "weirdness": want["weirdness"], "style_influence": want["style_influence"]}},
        "columns": {"vocal_gender": want["gender"], "personalize": str(form.get("personalize") or ""),
                    "credits_used": "" if cost is None else str(round(cost / max(len(clips), 1), 1))},
    } for c in clips]
    return merge_clips_into_takes(project, rows, channel="ego")


def recorded_ids(project: Path) -> set[str]:
    """Clip ids takes.csv already has."""
    f, ids = project / "04_takes" / "takes.csv", set()
    if f.is_file():
        with open(f, encoding="utf-8-sig", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh):
                ids.update(m.lower() for m in UUID_RE.findall(row.get("suno_clip_id_or_url") or ""))
    return ids


def book(project: Path, last: dict[str, Any], clips: list[dict[str, str]], cost: int | None) -> int:
    """Print the clips first, then write takes.csv, so a locked or broken table never hides what was generated."""
    for c in clips:
        print(f"  {c['title']}  https://suno.com/song/{c['id']}")
    if len(clips) == 1:
        print(f"  一次通常出两条，只看到一条。过一会儿跑 sp.py ego collect {project.name} 看第二条")
    last.update(clips=clips, credits_used=cost, recorded=False)
    f = project / "04_takes" / LAST_CREATE
    write_json(f, last)
    try:
        path, added = record_clips(project, clips, last["want"], last["form"], cost)
    except (OSError, UnicodeError, csv.Error) as exc:
        print(f"⛔ takes.csv 写不进去（{type(exc).__name__}: {exc}）。{'关掉打开它的程序' if isinstance(exc, PermissionError) else '处理好'}以后跑 sp.py ego collect {project.name}，不会再生成")
        return 1
    last["recorded"] = True
    write_json(f, last)
    print(f"已记进 {path}：新增 {added} 条" + ("" if added == len(clips) else f"，另外 {len(clips) - added} 条表里早就有"))
    return 0


def doctor(a: argparse.Namespace) -> int:
    st = eb.status()
    if a.open and st["installed"] and not st["running"]:
        print("ego lite 没开，用桌面快捷方式打开……")
        eb.open_ego()
        st = eb.status()
    rep: dict[str, Any] = {"ego": {k: st[k] for k in ("installed", "running", "version", "why")}}
    print(f"ego lite：{'已安装' if st['installed'] else '没装'}{'，版本 ' + st['version'] if st['version'] else ''}，{'开着' if st['running'] else '没开（' + st['why'] + '）'}")
    if not st["running"]:
        print("  打开它：sp.py ego doctor --open（用桌面快捷方式，不直接启动 ego.exe）")
        return 3
    sess = open_session("suno-producer doctor")
    missing: list[str] = []
    try:
        drv = CreateDriver(sess, load_selectors(a.selectors), a.base_url)
        form = drv.open_create()
        credits = drv.credits()
        missing = [FIELD_CN[k] for k in FIELD_CN if form.get(k) is None]
        rep.update(signed_in=True, credits=credits, form={k: form.get(k) for k in FIELD_CN if k not in ("title", "style", "exclude", "lyrics")},
                   draft=draft_of(form), attached=form.get("attached"), unreadable=missing)
        print(f"Suno：已登录，剩余积分 {credits if credits is not None else '读不到'}")
        print(f"表单现在：{describe(form)}")
        print("表单里" + ("是空的" if not rep["draft"] else "有没提交的内容：" + "，".join(f"{FIELD_CN[k]} {n} 字" for k, n in rep["draft"].items())))
        if form.get("attached"):
            print("⚠ 表单上可能挂着：" + "、".join(ATTACH_CN[k] for k in form["attached"]) + "（它的“添加”按钮不在）")
        if form.get("attached") is None:
            missing.append("音频 / Voice / 灵感附件")
        if missing:
            print("⚠ 读不到这些控件，Suno 可能改版了，先核对 studio_selectors.json：" + "、".join(missing))
    except (NeedUser, eb.EgoUserControl) as exc:
        raise NeedUser(f"{exc}。{give_page(sess)}") from exc          # what stopped it is on that page
    finally:
        sess.close()
    if a.json:
        write_json(Path(a.json), rep)
    return 1 if missing else 0


def fill_or_create(a: argparse.Namespace, press: bool) -> int:
    project = resolve_project(a.project)
    card = find_card(project, a.card)
    want = card_target(card)
    for w in want["warnings"]:
        print("提示：" + w)
    import char_budget  # noqa: PLC0415

    if char_budget.main([str(card)]) != 0 and press and not a.ignore_check:
        print("⛔ check-input 有 ERROR，没有打开页面。先改卡；确定要照这张卡生成，加 --ignore-check")
        return 1
    record = project / "04_takes" / LAST_CREATE
    old = last_create(project) if press else None
    if old == BROKEN and not a.again:
        print(f"⛔ {record} 坏了，不知道上次点过创建没有，没有打开页面。先看作品列表和积分：那次生成了就用 sp.py ego collect {project.name} --ids <编号,编号> 记；"
              "没有，或者确定要再花一次积分，加 --again")
        return 3
    if unsettled(old) and not a.again:
        print(f"⛔ {old['pressed_at'] or '你自己'}点过一次创建，结果还没记下来，没有打开页面。先跑 sp.py ego collect {project.name}；"
              "看过作品列表和积分，确定要再花一次积分，加 --again")
        return 3
    if press:
        tables_ready(project)
    rep: dict[str, Any] = {"card": str(card), "pressed_create": False}
    sess = open_session()
    drv = last = None
    try:
        drv = CreateDriver(sess, load_selectors(a.selectors), a.base_url)
        form = drv.open_create()
        draft = foreign(want, form)
        if draft and not a.overwrite:
            print("⛔ 表单里有没提交的内容，不是这个脚本填的，不覆盖：" + "，".join(f"{FIELD_CN[k]} {n} 字" for k, n in draft.items()))
            print("   那是你没用完的草稿就先处理它；确定不要了，加 --overwrite 重跑（原文会先存一份到项目里）")
            return 3
        if draft:
            keep = project / "03_suno_inputs" / "_archive" / f"ego-draft-{time.strftime('%Y%m%d-%H%M%S')}.json"
            write_json(keep, {"saved": now_iso(), **{k: form.get(k) for k in TEXTS}})
            print(f"原来的草稿存了一份：{keep}")
        left = drv.fill(want)
        form = drv.state()
        by_card = any(m.startswith("Voice") for m in want["manual"])
        left += [f"页面上挂着{ATTACH_CN[k]}，卡上没有，要在页面上去掉" for k in form.get("attached") or [] if not (k == "voice" and by_card)]
        if press:
            left += want["manual"]                  # never pressed with a setting the card asks for and nobody made
        if form.get("attached") is None:
            print("提示：读不到音频 / Voice / 灵感那三个按钮，没法确认表单上有没有挂附件")
        credits0 = drv.credits()
        rep.update(form=describe(form), differences=left, manual=want["manual"], credits_before=credits0)
        print(f"已填好并逐项回读：{describe(form)}")
        if left:
            print("⛔ 和卡对不上，没有点创建：")
            for x in left:
                print("   - " + x)
            sess.keep_page = True
            return 1
        if not press:
            sess.keep_page = True
            for m in want["manual"]:
                print("⚠ " + m)
            print(f"和卡一致，剩余积分 {credits0 if credits0 is not None else '读不到'}。没有点创建，页面留在 ego 里。")
            return 0
        if credits0 is None:
            print("⛔ 读不到积分余额，没有点创建")
            sess.keep_page = True
            return 1
        before, skip = {r["id"] for r in drv.rows()}, recorded_ids(project)
        if not before and not a.empty_list:
            print("⛔ 作品列表里一首歌都没读到，生成以后分不清哪首是新的，没有点创建。这个工作区本来就是空的，加 --empty-list")
            sess.keep_page = True
            return 1
        last = {"pressed_at": now_iso(), "title": want["title"], "known": sorted(before), "credits_before": credits0,
                "want": {k: v for k, v in want.items() if k not in ("lyrics", "warnings", "manual")},
                "form": {k: form.get(k) for k in FIELD_CN if k not in TEXTS}, "clips": [], "recorded": False}

        def note() -> None:
            if last_create(project) != old:                           # another run got here while this one filled the form
                raise UIError(f"填表的时候，别处刚给这首歌点过创建，这次没有点。先跑 sp.py ego collect {project.name}")
            if old == BROKEN or unsettled(old):                       # --again: the older one stays on file
                put_aside(project)
            write_json(record, last)

        drv.press_create(note)
        clips = drv.wait_clips(want["title"], before, skip, a.wait)
        credits1 = drv.credits_after(credits0)
        cost = credits0 - credits1 if credits1 is not None and credits1 < credits0 else None
        rep.update(clips=clips, credits_after=credits1, credits_used=cost)
        if not clips or len(clips) > 2:
            sess.keep_page = True
            what = "没看到标题对得上的新歌" if not clips else f"冒出 {len(clips)} 首同名新歌，分不清哪两首是这次的"
            print(f"⛔ 点了一次创建，{a.wait:.0f} 秒内{what}。积分原来 {credits0}，现在 {credits1 if credits1 is not None else '没看到变化'}。不会再点：先看作品列表，"
                  f"歌出来了就跑 sp.py ego collect {project.name} 补记" + (f"（加 --ids 写明是哪两首：{'、'.join(c['id'] for c in clips)}）" if clips else ""))
            return 1
        print(f"✓ 点了一次创建，新出 {len(clips)} 条，用了 {cost if cost is not None else '？'} 积分（原来 {credits0}）")
        return book(project, last, clips, cost)
    except (NeedUser, eb.EgoUserControl) as exc:
        rep["need_user"] = str(exc)
        where = give_page(sess)
        if drv is not None and drv.click_refused:
            print(f"⚠ 点创建的那一刻你接手了页面，多半没点上，也可能点上了。不要重跑 create：先看作品列表和积分，再跑 sp.py ego collect {project.name}")
        elif drv is not None and drv.pressed_create:
            print(f"⚠ 创建已经点过一次，不要重跑 create。处理完以后等歌出来，跑 sp.py ego collect {project.name} 补记")
            with contextlib.suppress(OSError):
                write_json(record, {**last, "stopped": str(exc)[:200]})       # that page can still go on and make the song
        raise NeedUser(f"{exc}。{where}") from exc
    except BaseException as exc:                                      # Ctrl+C included: the click cannot be taken back
        rep["error"] = f"{type(exc).__name__}: {exc}"
        if drv is not None and drv.pressed_create:
            sess.keep_page = True
            print(f"⚠ 创建已经点过，或者点击发出去没有回音。不要重跑 create：先看作品列表和积分，歌出来了跑 sp.py ego collect {project.name} 补记")
        raise
    finally:
        rep["pressed_create"] = bool(drv is not None and drv.pressed_create)
        sess.close()
        if a.json:
            write_json(Path(a.json), rep)


def collect(a: argparse.Namespace) -> int:
    """After a create that ended early: the clips it made, into takes.csv. Reads the song list and never presses Create."""
    project = resolve_project(a.project)
    last = last_create(project)
    if a.ids:
        ids = [m[0].lower() if (m := UUID_RE.findall(x)) else "" for x in re.split(r"[,，、;；\s]+", a.ids.strip()) if x]
        if not 1 <= len(ids) <= 2 or not all(ids):
            raise ConfigError("--ids 要写一两个完整的歌曲编号或链接，用逗号隔开")
        had = [] if last in (None, BROKEN) else [c["id"] for c in last.get("clips") or []]
        second = len(had) == len(ids) == 1                      # the second clip of a create that only saw one
        if last in (None, BROKEN) or not (unsettled(last) or second or set(ids) & set(had)):      # the user pressed Create after `fill`
            want = card_target(find_card(project, None))
            print("按现在的输入卡记（你自己点的创建），积分留空")
            if last is not None:
                put_aside(project)
            last = {"pressed_at": "", "title": want["title"], "want": {k: v for k, v in want.items() if k not in ("lyrics", "warnings", "manual")}, "form": {}}
        else:
            print(f"按 {last['pressed_at'] or '上次'} 那次创建的设置记")
            ids = [*(had if second else []), *ids]
        return book(project, last, [{"id": i, "title": last["title"]} for i in dict.fromkeys(ids)], last.get("credits_used"))
    if last is None or last == BROKEN:
        raise ConfigError(f"{project.name} 的 04_takes/{LAST_CREATE} " + ("坏了" if last else "不存在，sp.py ego create 没有点过")
                          + f"。歌是你自己点的，或者看准了是哪两首，用 sp.py ego collect {project.name} --ids <编号,编号> 记")
    have = list(last.get("clips") or [])
    if have and not last.get("recorded"):                       # found then, but the table could not be written
        print(f"补记 {last['pressed_at'] or '你自己点的'}那次创建的 {len(have)} 条：")
        return book(project, last, have, last.get("credits_used"))
    if "known" not in last:                                     # the user's own click: nobody saw the list before it
        print(f"上次是你自己点的创建，{len(have)} 条已经记过。还有没记的，用 --ids 写明")
        return 0
    sess = open_session("suno-producer collect")
    try:
        drv = CreateDriver(sess, load_selectors(a.selectors), a.base_url)
        drv.open_create()
        before, rows = set(last.get("known") or []), drv.rows()
        clips = drv.new_rows(rows, last["title"], before, {c["id"] for c in have})      # one that library-sync put on record already still settles this
        now = drv.credits()
    except (NeedUser, eb.EgoUserControl) as exc:
        raise NeedUser(f"{exc}。{give_page(sess)}") from exc
    finally:
        sess.close()
    credits0 = last.get("credits_before")
    print(f"积分：点创建前 {credits0}，现在 {now if now is not None else '读不到'}")
    lost = bool(before) and not any(r["id"] in before for r in rows)
    if lost or len(clips) + len(have) > 2:
        same = clips or [r for r in rows if re.sub(r"\s+", "", r["title"]) == re.sub(r"\s+", "", last["title"])]
        print("⛔ " + ("作品列表第一页里已经看不到点创建前的歌" if lost else f"有 {len(clips)} 首同名新歌") + "，分不清哪些是那次的，没有记。"
              f"看准了用 sp.py ego collect {project.name} --ids <编号,编号> 记。同名的有：")
        for c in same:
            print(f"  {c['title']}  https://suno.com/song/{c['id']}")
        return 1
    if not clips and have:
        print(f"那次的 {len(have)} 条已经记过，列表里没有别的新《{last['title']}》")
        return 0
    if not clips:
        wait = CLIP_WAIT_S - (datetime.now().astimezone() - datetime.fromisoformat(last["pressed_at"])).total_seconds()
        again = "作品列表里明明有就用 --ids 写明；看准了没生成，create 加 --again"
        if last.get("stopped"):
            print(f"没有看到新的《{last['title']}》。那次点完停在：{last['stopped']}。那一页可能还开着，做完它歌就会出来，出来了再跑 collect。{again}")
        elif now is None or credits0 is None or now < credits0:
            print(f"没有看到新的《{last['title']}》。积分少了就是还在生成，过一会儿再跑。{again}")
        elif now > credits0:
            print(f"没有看到新的《{last['title']}》，积分比那次之前还多，看不出那次花没花。{again}")
        elif wait > 0:
            print(f"没有看到新的《{last['title']}》，积分也没少，但离点创建还不到 {CLIP_WAIT_S / 60:.0f} 分钟，{wait:.0f} 秒以后再跑一次才算数")
        else:
            write_json(project / "04_takes" / LAST_CREATE, {**last, "nothing": now_iso()})
            print(f"没有新的《{last['title']}》，积分也没少：那次没有生成，可以重新 create")
            return 0
        return 1
    print(f"补记 {last['pressed_at']} 那次创建的 {len(clips)} 条：")
    return book(project, last, [*have, *clips], None)


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py ego", description="在 ego lite（你自己的已登录浏览器）里操作 Suno 创作页")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("doctor", help="ego 装没装、开没开，Suno 登没登录，积分、模型、表单现状（只读）")
    d.add_argument("--open", action="store_true", help="没开就用桌面快捷方式打开")
    for name, text in (("fill", "把输入卡填进表单并逐项回读，不点创建，页面留给你"), ("create", "填好、回读一致后点一次创建，等新歌出来，记 takes.csv（花积分）")):
        s = sub.add_parser(name, help=text)
        s.add_argument("project", help="项目名或目录")
        s.add_argument("--card", help="输入卡，默认 03_suno_inputs/suno-input.md")
        s.add_argument("--overwrite", action="store_true", help="表单里有别的草稿也覆盖")
        s.add_argument("--ignore-check", action="store_true", help="check-input 有 ERROR 也照样生成")
        s.add_argument("--again", action="store_true", help="上次点过创建、结果还没记下来，也再点一次（再花一次积分）")
        s.add_argument("--empty-list", action="store_true", help="这个工作区本来就没有歌，列表读出来是空的也照点")
        s.add_argument("--wait", type=float, default=CLIP_WAIT_S, help="点创建后最多等多少秒")
    c = sub.add_parser("collect", help="create 中途停了以后补记：找出那次生成的歌写进 takes.csv，不点创建")
    c.add_argument("project", help="项目名或目录")
    c.add_argument("--ids", help="分不清时自己写明是哪一两首：歌曲编号或链接，逗号隔开")
    for s in sub.choices.values():
        s.add_argument("--json", help="把结果写成 JSON")
        s.add_argument("--selectors", help="自定义 selectors.json")
        s.add_argument("--base-url", default=SUNO_BASE, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        return doctor(a) if a.cmd == "doctor" else collect(a) if a.cmd == "collect" else fill_or_create(a, a.cmd == "create")
    except StudioExportError as exc:
        print(f"⛔ {exc}")
        return exc.code
    except eb.EgoError as exc:
        print(f"⛔ {exc}")
        return 3 if isinstance(exc, (eb.EgoUserControl, eb.EgoNotRunning)) else 4
    except RuntimeError as exc:                # mcp_io.TransportError: the card itself is not usable
        print(f"⛔ {exc}")
        return 2
    except KeyboardInterrupt:
        print("⛔ 中断了")
        return 130


if __name__ == "__main__":
    sys.exit(main())
