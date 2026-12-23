"""Export a whole song from Suno Studio (single track, WAV + MP3) in the background (sp.py studio-export).

For listening, choosing and internal work. Suno's terms do not say whether a Studio export counts as a compliant
download (references/rights-and-tos.md), so a song that will be released is downloaded on suno.com instead.

Design goals (compliance with Iron Rules 7, 8, 11, 15 and Official Suno TOS):
  * 100% Python stdlib runtime (no pip dependencies, no third-party or private APIs,
    no playback-stream capture, no Cookie or token access, no resampling, no metadata stripping).
  * Runs after a song was made through the MCP (`audio-create`) or standalone
    for any existing Suno clip URL/UUID: executes `More options ▸ Edit ▸ Open in Studio ▸ Single-track ▸ Export ▸ Full Song`
    and downloads genuine lossless WAV + native MP3 in one pass from the `STUDIO` copy (`forbid_unlock=True`:
    refuses `Unlock & Download`, and compares the credit balance before and after).
  * Pure-background execution with zero focus theft or window popup:
    - `ego` mode (2026-12-22, first choice of `auto`): the user's own logged-in ego lite, in a background task space
      (ego_bridge.py). Formats are fetched one per click, because a second download from the same click makes the
      browser ask for permission.
    - `attach` mode (a Chromium browser you started with a debugging port): opens a silent background tab (`Target.createTarget` with `background=True`
      and NO `newWindow=True`), keeps focus emulation & active web lifecycle enabled, then closes the tab.
    - `dedicated` mode: runs Chrome/Edge with `--headless=new` whenever the profile has already signed in.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
from common import now_iso, resolve_project, sha256_file, utf8_stdio, write_json  # noqa: E402

VERSION = "1.0.0"
SUNO_BASE = "https://suno.com"
HERE = Path(__file__).resolve().parent
_LAD = os.environ.get("LOCALAPPDATA")
LOCAL_DIR = Path(_LAD) / "suno-runner" if _LAD else Path.home() / ".suno-runner"
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

CLIP_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
STUDIO_WORD = r"studio|스튜디오"
TRASH_WORD = r"trash|回收站|휴지통"
STUDIO_PURPOSES = {"menu_edit", "open_studio", "studio_single", "studio_export", "studio_full_song"}
PURPOSE_LABEL = {
    "clip_menu": "clipMenu",
    "menu_download": "menuDownload",
    "download_confirm": "downloadConfirm",
    "close": "close",
    "menu_edit": "menuEdit",
    "open_studio": "openInStudio",
    "studio_single": "studioSingle",
    "studio_export": "studioExportMenu",
    "studio_full_song": "studioFullSong",
    "trash_copy": "menuTrash",
}
MENU_CSS = "[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option],button,[role=button],a"
READY_BACKOFF_S = (2.0, 3.5, 5.0, 8.0, 12.0)

KEYS = {
    "Delete": ("Delete", "Delete", 46, None),
    "Enter": ("Enter", "Enter", 13, "\r"),
    "Escape": ("Escape", "Escape", 27, None),
}

JS_LIB = r"""
(() => {
const C = __CONFIG__;
if (window.__se && window.__se.v === C.v) return true;
const norm = s => String(s == null ? '' : s).replace(/[\s\u00a0\u200b]+/g, ' ').trim();
const RX = {};
const rx = name => { if (!RX[name]) { const l = C.labels[name]; RX[name] = new RegExp(l && l.length ? l.join('|') : '(?!)', 'i'); } return RX[name]; };
const vis = el => {
  if (!el || el.nodeType !== 1 || !el.isConnected) return false;
  const r = el.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return false;
  if (el.checkVisibility) return el.checkVisibility({opacityProperty: true, visibilityProperty: true});
  const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0';
};
const own = el => norm([...el.childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue).join(' '));
const txt = el => norm(el.innerText || el.textContent || '');
const editable = el => el.matches('input,textarea,[contenteditable=""],[contenteditable="true"]');
const lab = el => norm([el.getAttribute('aria-label'), el.getAttribute('title'), el.getAttribute('placeholder'),
  editable(el) ? '' : txt(el).slice(0, 80)].filter(Boolean).join(' | '));
const CLICK = 'button,[role=button],[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=switch],[role=radio],[role=checkbox],[role=option],a[href],input[type=checkbox],input[type=radio]';
const DLG = '[role=dialog],[role=alertdialog]';
const MENU = '[role=menu],[role=listbox],[data-radix-popper-content-wrapper],[data-radix-menu-content]';
const disabled = el => !!(el.disabled || el.getAttribute('aria-disabled') === 'true' || el.hasAttribute('data-disabled'));
function isOn(el) {
  if (!el) return null;
  for (const a of ['aria-pressed', 'aria-checked', 'aria-selected']) {
    const v = el.getAttribute(a); if (v === 'true' || v === 'mixed') return true; if (v === 'false') return false;
  }
  const ds = el.getAttribute('data-state');
  if (ds) { if (/^(on|checked|active|selected)$/i.test(ds)) return true; if (/^(off|unchecked|inactive|unselected)$/i.test(ds)) return false; }
  const inp = el.matches('input[type=checkbox],input[type=radio]') ? el : el.querySelector('input[type=checkbox],input[type=radio]');
  if (inp) return !!inp.checked;
  const cls = typeof el.className === 'string' ? el.className : (el.getAttribute('class') || '');
  if (C.selectedClass && new RegExp(C.selectedClass).test(cls)) return true;
  if (C.unselectedClass && new RegExp(C.unselectedClass).test(cls)) return false;
  return null;
}
const REG = new Map(); let SEQ = 0;
const put = el => { const k = 'e' + (++SEQ); REG.set(k, new WeakRef(el)); if (REG.size > 2000) REG.delete(REG.keys().next().value); return k; };
const get = k => { const r = REG.get(k); const el = r && r.deref(); return el && el.isConnected ? el : null; };
const info = (el, key) => {
  const r = el.getBoundingClientRect();
  return {key: key || put(el), x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height,
    label: lab(el).slice(0, 200), text: (editable(el) ? '' : txt(el)).slice(0, 160), on: isOn(el), disabled: disabled(el),
    role: el.getAttribute('role') || '', inMenu: !!el.closest(MENU)};
};
function scopeRoot(scope) {
  if (!scope || scope === 'page') return document;
  if (scope === 'dialog') {
    const toast = el => el.closest('[aria-live],[data-sonner-toaster],[data-sonner-toast],[role=region],[role=status]') || /按 F6|Press F6/i.test(el.innerText || '');
    const a = [...document.querySelectorAll(DLG)].filter(vis).filter(el => !toast(el));
    return a.length ? a[a.length - 1] : null;
  }
  if (scope === 'menu') {
    const ms = [...document.querySelectorAll(MENU)].filter(vis);
    const withItems = ms.filter(m => m.querySelector('[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=option]'));
    const a = withItems.length ? withItems : ms;
    return a.length ? a[a.length - 1] : null;
  }
  return document;
}
function find(spec) {
  const r = scopeRoot(spec.scope); if (!r) return null;
  let c = [];
  for (const s of [].concat(spec.css || CLICK)) { try { c.push(...r.querySelectorAll(s)); } catch (e) {} }
  c = [...new Set(c)].filter(vis);
  if (spec.notInMenu) c = c.filter(el => !el.closest(MENU));
  if (spec.notInDialog) c = c.filter(el => !el.closest(DLG));
  const test = (re, el) => re.test(editable(el) ? '' : txt(el)) || re.test(norm(el.getAttribute('aria-label'))) || re.test(norm(el.getAttribute('title')));
  if (spec.labels) {
    if (spec.ordered) {
      let hit = [];
      for (const p of (C.labels[spec.labels] || [])) { const re = new RegExp(p, 'i'); hit = c.filter(el => test(re, el)); if (hit.length) break; }
      c = hit;
    } else { const re = rx(spec.labels); c = c.filter(el => test(re, el)); }
  }
  const strip = s => {
    if (spec.ignore) {
      const ig = String(spec.ignore).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      if (ig) s = s.replace(new RegExp(ig, 'gi'), ' ');
    }
    if (spec.allowWord) s = s.replace(new RegExp(spec.allowWord, 'gi'), ' ');
    return s;
  };
  if (spec.deny !== false) { const dn = rx('deny'); c = c.filter(el => !dn.test(strip(lab(el)))); }
  c = c.filter(el => !c.some(o => o !== el && el.contains(o)));
  if (spec.prefer) { const p = norm(spec.prefer).toLowerCase(); c.sort((a, b) => (lab(b).toLowerCase().includes(p) ? 1 : 0) - (lab(a).toLowerCase().includes(p) ? 1 : 0)); }
  const el = c[spec.nth || 0];
  return el ? info(el) : null;
}
function credits() {
  const re = rx('credits');
  for (const el of document.querySelectorAll('[aria-label]')) {
    const l = norm(el.getAttribute('aria-label')); if (!l || !re.test(l)) continue;
    const m = l.replace(/[,，]/g, '').match(/(\d+(?:\.\d+)?)\s*([kKmM])?/);
    if (m) { let n = parseFloat(m[1]); if (m[2]) n *= /k/i.test(m[2]) ? 1e3 : 1e6; return Math.round(n); }
  }
  return null;
}
const SONG = /\/song\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/i;
let markIsState = false;
window.__se = {
  v: C.v, find, credits,
  auth: () => ({credits: credits(), signIn: !!find({labels: 'signIn', css: 'button,a,[role=button]', deny: false}), url: location.href}),
  blockers: () => {
    const frames = [...document.querySelectorAll('iframe')].filter(vis).map(f => { const r = f.getBoundingClientRect(); return {w: Math.round(r.width), h: Math.round(r.height), src: String(f.src || '')}; }).filter(f => /captcha|turnstile|challenge|arkose/i.test(f.src));
    const dialogs = [...document.querySelectorAll(DLG)].filter(vis).map(d => txt(d).slice(0, 400));
    return {captcha: frames.some(f => f.w >= 150 && f.h >= 150), dialogs};
  },
  menuItems: () => {
    const IT = '[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option]';
    let items = [];
    for (const m of [...document.querySelectorAll(MENU)].filter(vis)) items.push(...m.querySelectorAll(IT));
    if (!items.length) items = [...document.querySelectorAll(IT)];
    return [...new Set(items)].filter(vis).map(el => info(el));
  },
  formats: () => {
    const d = scopeRoot('dialog'); if (!d) return null;
    const best = {};
    for (const el of d.querySelectorAll('*')) {
      const t = own(el) || (el.children.length ? '' : txt(el));
      if (!t || t.length > 40 || !vis(el)) continue;
      const m = t.match(/^(WAV|MP3|M4A|MP4)\b/i); if (!m) continue;
      const f = m[1].toUpperCase(), c = el.closest(CLICK) || el;
      if (!d.contains(c)) continue;
      const on = isOn(c);
      const prev = best[f];
      if (!prev || (prev.on === null && on !== null)) best[f] = {el: c, on};
    }
    // 2026-12-22: the format rows are plain buttons with no state attribute; the chosen ones carry a check mark (svg).
    // The mark settles it once some rows have one and some do not; after that, all or none can be read too.
    const rows = Object.values(best), mark = rows.map(v => !!v.el.querySelector('svg'));
    if (mark.includes(true) && mark.includes(false)) markIsState = true;
    if (rows.some(v => v.on === null) && markIsState) rows.forEach((v, i) => { v.on = mark[i]; });
    return Object.entries(best).map(([f, v]) => Object.assign(info(v.el), {fmt: f, on: v.on}));
  },
  songLink: (name, skip) => {
    const re = rx(name), old = new Set(skip || []);
    for (const a of document.querySelectorAll('a[href*="/song/"]')) {
      if (!vis(a)) continue;
      if (!(re.test(txt(a)) || re.test(norm(a.getAttribute('aria-label'))))) continue;
      const m = (a.getAttribute('href') || '').match(SONG); if (m && !old.has(m[1].toLowerCase())) return m[1].toLowerCase();
    }
    return null;
  },
  songIds: () => [...new Set([...document.querySelectorAll('a[href*="/song/"]')].map(a => (a.getAttribute('href') || '').match(SONG)).filter(Boolean).map(m => m[1].toLowerCase()))],
  dialogText: () => { const d = scopeRoot('dialog'); return d ? txt(d).slice(0, 1500) : null; },
  songPage: () => {
    const au = document.querySelector('audio');
    const dur = au && Number.isFinite(au.duration) && au.duration > 0 ? au.duration : null;
    return {url: location.href, h1: document.querySelector('h1') ? txt(document.querySelector('h1')).slice(0, 120) : '', audioDuration: dur};
  },
  scrollTo: k => { const el = get(k); if (!el) return false; el.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'}); return true; },
  measure: k => { const el = get(k); return el && vis(el) ? info(el, k) : null; },
  hit: (k, x, y) => { const el = get(k); if (!el) return false; const h = document.elementFromPoint(x, y); return !!h && (h === el || el.contains(h)); },
  focusKey: k => { const el = get(k); if (!el) return false; el.focus(); return document.activeElement === el; },
};
return true;
})()
"""


# ------------------------------------------------------------------ Exceptions
class StudioExportError(Exception):
    code = 1


class ConfigError(StudioExportError):
    code = 2


class NeedUser(StudioExportError):
    code = 3


class BrowserError(StudioExportError):
    code = 4


class UIError(StudioExportError):
    code = 5


class GuardError(StudioExportError):
    code = 6


class CopyTrashed(StudioExportError):
    pass


class DownloadNotReady(StudioExportError):
    pass


# ------------------------------------------------------------------ Helpers
def extract_clip_id(s: str) -> str:
    m = CLIP_UUID_RE.search(str(s or ""))
    return m.group(0).lower() if m else ""


def safe_filename(name: str) -> str:
    trans = str.maketrans({"\\": "_", "/": "_", ":": "_", "*": "_", "?": "_", '"': "_", "<": "_", ">": "_", "|": "_"})
    cleaned = unicodedata.normalize("NFC", "".join(ch for ch in str(name or "") if ch >= " ")).translate(trans).strip(" .")
    return (cleaned or "song")[:120]


def sniff_audio(path: Path, suggested_name: str = "") -> str:
    with open(path, "rb") as fh:
        h = fh.read(16)
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return "wav"
    if h[:3] == b"ID3" or (len(h) > 1 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0):
        return "mp3"
    if h[4:8] == b"ftyp":
        return "m4a"
    return Path(suggested_name).suffix.lower().lstrip(".") or "unknown"


_EXT_PCM_GUID = b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
_EXT_FLT_GUID = b"\x03\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"


def wav_info(path: Path) -> dict[str, Any]:
    with open(path, "rb") as fh:
        head = fh.read(12)
        if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            raise StudioExportError(f"不是合法 WAV 文件: {path.name}")
        fmt_tuple = None
        ext_subtag: int | None = None
        data_size = None
        while True:
            chunk = fh.read(8)
            if len(chunk) < 8:
                break
            cid, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
            if cid == b"fmt ":
                body = fh.read(size)
                if len(body) < 16:
                    raise StudioExportError(f"WAV fmt 块过短 ({len(body)}B): {path.name}")
                try:
                    fmt_tuple = struct.unpack("<HHIIHH", body[:16])
                except struct.error as exc:
                    raise StudioExportError(f"WAV fmt 块损坏: {path.name}") from exc
                if fmt_tuple[0] == 0xFFFE:
                    if len(body) < 40:
                        raise StudioExportError(f"WAV EXTENSIBLE 块不完整: {path.name}")
                    guid = body[24:40]
                    if guid == _EXT_PCM_GUID:
                        ext_subtag = 1
                    elif guid == _EXT_FLT_GUID:
                        ext_subtag = 3
                    else:
                        raise StudioExportError(f"不支持的 WAV EXTENSIBLE 子格式: {path.name}")
                if size % 2:
                    fh.read(1)
            elif cid == b"data":
                remaining = path.stat().st_size - fh.tell()
                if size in (0, 0xFFFFFFFF):
                    data_size = remaining
                else:
                    # 声明的 data 大小比文件实际剩余字节多出一个以上采样帧 = 下载被截断
                    slack = max(int(fmt_tuple[4]) if fmt_tuple else 0, 1)
                    if size - remaining > slack:
                        raise StudioExportError(
                            f"WAV 数据块被截断（声明 {size}B，实际仅 {remaining}B）: {path.name}")
                    data_size = min(size, remaining)
                break
            else:
                fh.seek(size + (size % 2), 1)
    if not fmt_tuple or data_size is None or data_size <= 0:
        raise StudioExportError(f"WAV 头不完整或音频帧为空: {path.name}")
    tag, channels, rate, byte_rate, _align, bits = fmt_tuple
    eff_tag = ext_subtag if tag == 0xFFFE and ext_subtag is not None else tag
    if eff_tag not in (1, 3) or channels < 1 or rate < 8000 or byte_rate <= 0:
        raise StudioExportError(f"WAV 格式参数异常 (tag={tag}, sr={rate}): {path.name}")
    return {"channels": channels, "sample_rate": rate, "bits": bits, "seconds": data_size / byte_rate}


def find_ffprobe() -> str | None:
    return common.find_tool("ffprobe")


def ffprobe_details(path: Path) -> dict[str, Any] | None:
    ff = find_ffprobe()
    if not ff:
        return None
    try:
        res = subprocess.run(
            [ff, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        if res.returncode != 0:
            return None
        info = json.loads(res.stdout or "{}")
        fmt = info.get("format") or {}
        audio = next((s for s in info.get("streams") or [] if s.get("codec_type") == "audio"), {})
        dur = float(fmt.get("duration") or audio.get("duration") or 0.0)
        return {
            "format_names": [x.strip().lower() for x in (fmt.get("format_name") or "").split(",") if x.strip()],
            "codec": str(audio.get("codec_name") or "").lower(),
            "sample_rate": int(audio.get("sample_rate") or 0),
            "channels": int(audio.get("channels") or 0),
            "bits": audio.get("bits_per_raw_sample") or audio.get("bits_per_sample"),
            "seconds": dur,
        }
    except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError):
        return None


def place_file_preserve(src: Path, out_dir: Path, stem: str, fmt: str) -> tuple[Path, str, str]:
    """Place downloaded audio without overwriting or altering bytes (same hash -> dedup, diff hash -> _N)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = sha256_file(src)
    ext = f".{fmt.lower()}"
    cand = out_dir / f"{stem}{ext}"
    idx = 2
    while cand.exists():
        if sha256_file(cand) == digest:
            src.unlink(missing_ok=True)
            return cand, digest, "dedup_existing"
        cand = out_dir / f"{stem}_{idx}{ext}"
        idx += 1
    try:
        os.rename(src, cand)
    except OSError:
        with open(src, "rb") as fi, open(cand, "xb") as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
        src.unlink(missing_ok=True)
    return cand, digest, "placed"


def load_selectors(path: str | None = None) -> dict[str, Any]:
    bundled = HERE / "studio_selectors.json"
    if not bundled.is_file():
        raise ConfigError(f"找不到 studio_selectors.json: {bundled}")
    try:
        sel = json.loads(bundled.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"解析 studio_selectors.json 失败: {exc}") from exc
    if not isinstance(sel, dict):
        raise ConfigError("studio_selectors.json 格式无效")
    sel["_path"] = str(bundled)

    override_raw = path or os.environ.get("SUNO_RUNNER_SELECTORS") or ""
    if override_raw:
        ov_p = Path(override_raw)
        if not ov_p.is_file():
            raise ConfigError(f"找不到指定的 selectors 文件: {ov_p}")
        try:
            ov = json.loads(ov_p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"解析自定义 selectors 文件失败: {exc}") from exc
        if not isinstance(ov, dict):
            raise ConfigError("自定义 selectors 文件须为 JSON 对象")
        for k, v in ov.items():
            if k in ("labels", "classify", "fields", "limits") and isinstance(v, dict) and isinstance(sel.get(k), dict):
                sel[k] = {**sel[k], **v}
            else:
                sel[k] = v
        sel["_path"] = f"{bundled} + {ov_p}"

    labels = sel.get("labels")
    classify = sel.get("classify")
    if not isinstance(labels, dict) or not isinstance(classify, dict):
        raise ConfigError("selectors 缺少 labels 或 classify 段")
    req_labels = {"deny", "restore", "unlock", "goToSong", "signIn", "credits", *PURPOSE_LABEL.values()}
    miss_l = sorted(k for k in req_labels if not isinstance(labels.get(k), list) or not labels.get(k))
    req_cls = {"paywall", "terms", "login"}
    miss_c = sorted(k for k in req_cls if not isinstance(classify.get(k), list) or not classify.get(k))
    if miss_l or miss_c:
        raise ConfigError(f"selectors 缺少必填键: labels={miss_l} classify={miss_c}")
    for sec_name, table in (("labels", labels), ("classify", classify)):
        for k, pats in table.items():
            if k.startswith("_"):
                continue
            if not isinstance(pats, list):
                raise ConfigError(f"selectors.{sec_name}.{k} 须为列表")
            try:
                re.compile("|".join(str(p) for p in pats) if pats else "(?!)", re.I)
            except re.error as exc:
                raise ConfigError(f"selectors.{sec_name}.{k} 正则无效: {exc}") from exc
    return sel


def find_browser_optional(exe: str = "") -> str | None:
    local = os.environ.get("LOCALAPPDATA", "")
    for cand in (
        exe,
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(local, r"Google\Chrome\Application\chrome.exe") if local else "",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if cand and Path(cand).is_file():
            return cand
    return None


def find_browser(exe: str = "") -> str:
    hit = find_browser_optional(exe)
    if hit:
        return hit
    raise BrowserError("找不到 Chrome 或 Edge；打开 ego lite 用 --mode ego，或确认系统已安装 Edge")


# ------------------------------------------------------------------ WebSocket / CDP
class WebSocket:
    def __init__(self, url: str, timeout: float = 10.0):
        u = urllib.parse.urlparse(url)
        if u.scheme != "ws":
            raise BrowserError(f"只支持 ws:// 调试地址: {url}")
        host, port = u.hostname or "127.0.0.1", u.port or 80
        try:
            self.sock = socket.create_connection((host, port), timeout=timeout)
        except OSError as exc:
            raise BrowserError(f"连接调试端口失败 ({host}:{port}): {exc}") from exc
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            key = base64.b64encode(os.urandom(16)).decode()
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            req = (
                f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            self.sock.sendall(req)
            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = self.sock.recv(4096)
                if not chunk:
                    raise BrowserError("CDP 握手失败")
                buf += chunk
            head, _, rest = bytes(buf).partition(b"\r\n\r\n")
            if b" 101" not in head.split(b"\r\n", 1)[0]:
                raise BrowserError("CDP 握手非 101")
            self.buf = bytearray(rest)
            self.sock.settimeout(None)
            self.wlock = threading.Lock()
        except Exception:
            with contextlib.suppress(Exception):
                self.sock.close()
            raise

    def _frame(self, opcode: int, payload: bytes) -> None:
        n = len(payload)
        hdr = bytearray([0x80 | opcode])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack(">Q", n)
        mask = os.urandom(4)
        hdr += mask
        if n:
            m = (mask * (n // 4 + 1))[:n]
            payload = (int.from_bytes(payload, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")
        with self.wlock:
            self.sock.sendall(bytes(hdr) + payload)

    def send_text(self, s: str) -> None:
        self._frame(0x1, s.encode("utf-8"))

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 20)
            if not chunk:
                raise BrowserError("CDP 连接断开")
            self.buf += chunk
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def recv_text(self) -> str:
        parts = []
        while True:
            b1, b2 = self._read(2)
            op, fin = b1 & 0x0F, b1 & 0x80
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n) if n else b""
            if mask and n:
                m = (mask * (n // 4 + 1))[:n]
                data = (int.from_bytes(data, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")
            if op == 0x8:
                raise BrowserError("浏览器关闭调试连接")
            if op == 0x9:
                self._frame(0xA, data)
                continue
            if op == 0xA:
                continue
            parts.append(data)
            if fin:
                return b"".join(parts).decode("utf-8", errors="replace")

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._frame(0x8, b"")
        with contextlib.suppress(Exception):
            self.sock.close()


class CDP:
    def __init__(self, ws_url: str, timeout: float = 10.0):
        self.ws = WebSocket(ws_url, timeout)
        self._id = 0
        self._lock = threading.Lock()
        self._waiting: dict[int, queue.Queue] = {}
        self._handlers: list[Any] = []
        self.closed: Exception | None = None
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self) -> None:
        try:
            while True:
                msg = json.loads(self.ws.recv_text())
                mid = msg.get("id")
                if mid is not None:
                    q = self._waiting.pop(mid, None)
                    if q is not None:
                        q.put(msg)
                    continue
                for h in list(self._handlers):
                    with contextlib.suppress(Exception):
                        h(msg)
        except Exception as exc:  # noqa: BLE001
            self.closed = exc
            for q in list(self._waiting.values()):
                q.put({"error": {"message": f"CDP 断开: {exc}"}})
            self._waiting.clear()

    def call(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30.0) -> dict:
        if self.closed:
            raise BrowserError(f"CDP 已断开: {self.closed}")
        with self._lock:
            self._id += 1
            mid = self._id
        q: queue.Queue = queue.Queue(maxsize=1)
        self._waiting[mid] = q
        msg: dict[str, Any] = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        try:
            self.ws.send_text(json.dumps(msg, ensure_ascii=False))
        except (OSError, TimeoutError, BrowserError) as exc:
            self._waiting.pop(mid, None)
            raise BrowserError(f"{method} 发送失败: {exc}") from exc
        try:
            r = q.get(timeout=timeout)
        except queue.Empty as exc:
            self._waiting.pop(mid, None)
            raise BrowserError(f"{method} 超时 ({timeout}s)") from exc
        if "error" in r:
            raise BrowserError(f"{method}: {r['error'].get('message')}")
        return r.get("result", {})

    def on(self, fn: Any) -> Any:
        self._handlers.append(fn)
        return fn

    def off(self, fn: Any) -> None:
        with contextlib.suppress(ValueError):
            self._handlers.remove(fn)

    def close(self) -> None:
        self.ws.close()


class Page:
    def __init__(self, cdp: CDP, target_id: str):
        self.cdp, self.tid = cdp, target_id
        self.sid = cdp.call("Target.attachToTarget", {"targetId": target_id, "flatten": True})["sessionId"]
        self.call("Page.enable")
        with contextlib.suppress(BrowserError):
            self.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        with contextlib.suppress(BrowserError):
            self.call("Page.setWebLifecycleState", {"state": "active"})
        self._handler = self._on_event
        cdp.on(self._handler)

    def detach(self) -> None:
        self.cdp.off(self._handler)

    def main_frame_id(self) -> str | None:
        with contextlib.suppress(BrowserError):
            ft = self.call("Page.getFrameTree") or {}
            return ((ft.get("frameTree") or {}).get("frame") or {}).get("id")
        return None

    def _on_event(self, m: dict) -> None:
        if m.get("sessionId") != self.sid or m.get("method") != "Page.javascriptDialogOpening":
            return
        typ = (m.get("params") or {}).get("type")
        accept = typ in ("beforeunload", "alert")
        threading.Thread(
            target=lambda: self._safe_dialog(accept), daemon=True
        ).start()

    def _safe_dialog(self, accept: bool) -> None:
        with contextlib.suppress(Exception):
            self.call("Page.handleJavaScriptDialog", {"accept": accept})

    def call(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        return self.cdp.call(method, params, self.sid, timeout)

    def js(self, expr: str, timeout: float = 30.0) -> Any:
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
        ex = r.get("exceptionDetails")
        if ex:
            desc = (ex.get("exception") or {}).get("description") or ex.get("text") or "JS 出错"
            raise UIError(desc.splitlines()[0][:240])
        return (r.get("result") or {}).get("value")

    def mouse_click(self, x: float, y: float) -> None:
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
        self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1})
        self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0, "clickCount": 1})

    def mouse_move(self, x: float, y: float) -> None:
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})

    def press(self, name: str) -> None:
        key, code, vk, text = KEYS[name]
        down = {"type": "keyDown" if text else "rawKeyDown", "key": key, "code": code,
                "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        if text:
            down.update(text=text, unmodifiedText=text)
        self.call("Input.dispatchKeyEvent", down)
        self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code,
                                             "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})

    def select_all(self) -> None:
        base = {"key": "a", "code": "KeyA", "windowsVirtualKeyCode": 65, "nativeVirtualKeyCode": 65, "modifiers": 2}
        self.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "commands": ["selectAll"], **base})
        self.call("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    def insert_text(self, text: str) -> None:
        self.call("Input.insertText", {"text": text})


def _evacuate_foreign_download(src: Path, suggested_name: str) -> Path | None:
    """In attach/shared browser mode, never delete foreign downloads triggered by user tabs — move them to ~/Downloads."""
    if not src.is_file():
        return None
    dl_home = Path.home() / "Downloads"
    dl_home.mkdir(parents=True, exist_ok=True)
    raw = suggested_name or src.name
    base_name = safe_filename(Path(raw).stem)
    ext = Path(raw).suffix[:16]
    cand = dl_home / f"{base_name}{ext}"
    idx = 2
    while cand.exists():
        cand = dl_home / f"{base_name}_{idx}{ext}"
        idx += 1
    try:
        shutil.move(str(src), str(cand))
        return cand
    except OSError:
        return None


class Downloads:
    def __init__(self, cdp: CDP):
        self.cdp = cdp
        self.items: dict[str, dict[str, Any]] = {}
        self.owner_frame_id: str | None = None
        self.cv = threading.Condition()
        self._handler = self._ev
        cdp.on(self._handler)

    def detach(self) -> None:
        self.cdp.off(self._handler)

    def _ev(self, m: dict) -> None:
        meth = m.get("method")
        if meth not in ("Browser.downloadWillBegin", "Browser.downloadProgress"):
            return
        p = m.get("params") or {}
        with self.cv:
            it = self.items.setdefault(str(p.get("guid") or ""), {"state": "begin"})
            if meth == "Browser.downloadWillBegin":
                frame_id = p.get("frameId")
                foreign = bool(self.owner_frame_id and frame_id and frame_id != self.owner_frame_id)
                it.update(url=p.get("url", ""), name=p.get("suggestedFilename", ""), frameId=frame_id, foreign=foreign)
            else:
                it.update(state=p.get("state"), received=p.get("receivedBytes"), total=p.get("totalBytes"))
            self.cv.notify_all()

    @contextlib.contextmanager
    def capture(self, folder: Path, restore: bool, owner_frame_id: str | None = None):
        folder.mkdir(parents=True, exist_ok=True)
        with self.cv:
            self.items = {}
            self.owner_frame_id = owner_frame_id
        self.cdp.call("Browser.setDownloadBehavior", {"behavior": "allowAndName", "downloadPath": str(folder), "eventsEnabled": True})
        try:
            yield self
        finally:
            if restore:
                with contextlib.suppress(Exception):
                    self.cdp.call("Browser.setDownloadBehavior", {"behavior": "default"})
            with self.cv:
                self.owner_frame_id = None

    def wait(self, expect: int, timeout: float, folder: Path, start_timeout: float = 45.0,
             next_start_timeout: float = 120.0) -> list[dict[str, Any]]:
        t0 = time.time()
        deadline = t0 + timeout
        start_deadline = t0 + min(timeout, start_timeout)
        last_counts = (0, 0)
        last_change = t0
        with self.cv:
            while True:
                snapshot = {g: dict(it) for g, it in self.items.items()}
                own = {g: it for g, it in snapshot.items() if not it.get("foreign")}
                own_finished = [g for g, it in own.items() if it.get("state") in ("completed", "canceled")]
                if own and len(own_finished) >= expect and len(own_finished) == len(own):
                    break
                now = time.time()
                counts = (len(own), len(own_finished))
                if counts != last_counts:
                    last_counts, last_change = counts, now
                # 已有本页下载全部结束、但开始的数量不足 expect：最后一次完成后 next_start_timeout 秒内没有新下载开始，就返回已有的
                if own and len(own_finished) == len(own) and len(own) < expect and now - last_change >= next_start_timeout:
                    break
                if not own and now >= start_deadline:
                    raise DownloadNotReady(f"点击下载后 {min(timeout, start_timeout):.0f}s 内未收到本页下载事件，可能仍在准备")
                left = deadline - now
                if left <= 0:
                    break
                self.cv.wait(min(left, 0.8))
        return [{"guid": g, "path": str(folder / g), **it} for g, it in snapshot.items()]


def _ws_from_profile(profile: Path) -> str | None:
    try:
        parts = (profile / "DevToolsActivePort").read_text(encoding="utf-8", errors="replace").split()
        if len(parts) >= 2 and parts[0].isdigit() and parts[0] != "0":
            return f"ws://127.0.0.1:{parts[0]}{parts[1]}"
    except OSError:
        pass
    return None


def _ws_from_port(port: int) -> str | None:
    try:
        with NO_PROXY.open(f"http://127.0.0.1:{port}/json/version", timeout=1.5) as r:
            return json.load(r).get("webSocketDebuggerUrl")
    except Exception:  # noqa: BLE001
        return None


def _is_cdp_headless(cdp: CDP) -> bool:
    with contextlib.suppress(Exception):
        ver = cdp.call("Browser.getVersion", timeout=5)
        ua = f"{ver.get('product', '')} {ver.get('userAgent', '')}".lower()
        return "headless" in ua
    return False


class Session:
    def __init__(self, *, mode: str = "auto", attach_port: int = 9222, profile_dir: Path = LOCAL_DIR / "browser-profile",
                 headless: Any = "auto", force_visible: bool = False, exe: str = ""):
        self.mode = mode
        self.attach_port = attach_port
        self.profile_dir = Path(profile_dir)
        self.headless = headless
        self.force_visible = force_visible
        self.exe = exe
        self.running_headless = False
        self.reused_browser = False
        self.proc: subprocess.Popen[bytes] | None = None
        self.cdp: CDP | None = None
        self.page: Page | None = None
        self.own_tab = False
        self.downloads: Downloads | None = None
        self.actual_mode = mode

    @staticmethod
    def _try(ws: str | None, timeout: float = 8.0) -> CDP | None:
        if not ws:
            return None
        try:
            return CDP(ws, timeout)
        except (OSError, BrowserError):
            return None

    def start(self, start_url: str) -> "Session":
        chosen = self.mode
        if chosen == "auto":
            chosen = "attach" if (not self.force_visible and _ws_from_port(self.attach_port)) else "dedicated"
        self.actual_mode = chosen

        if chosen == "attach":
            cdp = self._try(_ws_from_port(self.attach_port), timeout=15.0)
            if cdp is None:
                raise BrowserError(f"连不上 {self.attach_port} 端口；请确认开着调试端口的浏览器在运行，或改用 --mode ego")
            self.cdp = cdp
            self.reused_browser = True
            self.running_headless = _is_cdp_headless(cdp)
            try:
                tid = cdp.call("Target.createTarget", {"url": "about:blank", "background": True})["targetId"]
            except BrowserError:
                tid = cdp.call("Target.createTarget", {"url": "about:blank"})["targetId"]
            self.page = Page(cdp, tid)
            self.own_tab = True
        else:
            prof = self.profile_dir
            prof.mkdir(parents=True, exist_ok=True)
            cdp = self._try(_ws_from_profile(prof))
            if cdp is not None:
                is_hl = _is_cdp_headless(cdp)
                if self.force_visible and is_hl:
                    with contextlib.suppress(Exception):
                        cdp.call("Browser.close", timeout=5)
                    with contextlib.suppress(Exception):
                        cdp.close()
                    for _ in range(15):
                        time.sleep(0.25)
                        if self._try(_ws_from_profile(prof), timeout=1.0) is None:
                            break
                    cdp = None
                else:
                    self.reused_browser = True
                    self.running_headless = is_hl
            use_headless = False if self.force_visible else (
                True if self.headless is True else (str(self.headless).lower() == "auto" and (prof / "Local State").is_file())
            )
            if not self.force_visible and str(self.headless).lower() == "auto" and cdp is None and not (prof / "Local State").is_file():
                raise NeedUser("专用浏览器尚未登录：请先打开 ego lite（`sp.py ego doctor --open`），或运行 `sp.py studio-export --login` 登录一次 Suno。")
            if cdp is None:
                exe = find_browser(self.exe)
                with contextlib.suppress(OSError):
                    (prof / "DevToolsActivePort").unlink()
                args = [
                    exe, "--remote-debugging-port=0", f"--user-data-dir={prof}",
                    "--no-first-run", "--no-default-browser-check", "--disable-backgrounding-occluded-windows",
                    "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
                    "--lang=en-US", "--window-size=1440,1000",
                ]
                if use_headless:
                    args.extend(["--headless=new", "--mute-audio", "--hide-scrollbars"])
                args.append(start_url)
                flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0
                self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, creationflags=flags)
                deadline = time.time() + 35
                while cdp is None and time.time() < deadline:
                    time.sleep(0.35)
                    cdp = self._try(_ws_from_profile(prof))
                if cdp is None:
                    with contextlib.suppress(Exception):
                        if self.proc.poll() is None:
                            self.proc.terminate()
                            self.proc.wait(timeout=3)
                    raise BrowserError("专用浏览器未能开启调试端口，请关闭同配置目录的残余窗口后重试")
                self.running_headless = use_headless
            self.cdp = cdp
            if self.reused_browser:
                tid = cdp.call("Target.createTarget", {"url": start_url, "background": bool(self.running_headless or not self.force_visible)})["targetId"]
                self.own_tab = True
            else:
                infos = cdp.call("Target.getTargets")["targetInfos"]
                pages = [t for t in infos if t.get("type") == "page" and not t.get("url", "").startswith(("devtools://", "chrome-extension://"))]
                tid = pages[0]["targetId"] if pages else cdp.call("Target.createTarget", {"url": "about:blank"})["targetId"]
            self.page = Page(cdp, tid)
        self.downloads = Downloads(self.cdp)
        return self

    def close(self, quit_browser: bool = False) -> None:
        if self.downloads is not None and self.cdp is not None:
            # 浏览器留着不退（attach / 复用 / 可见专用窗口）时一律恢复默认下载行为，免得用户之后手动下载落进已删除的暂存目录
            if not quit_browser:
                with contextlib.suppress(Exception):
                    self.cdp.call("Browser.setDownloadBehavior", {"behavior": "default"}, timeout=5)
            with contextlib.suppress(Exception):
                self.downloads.detach()
        if self.page is not None:
            with contextlib.suppress(Exception):
                self.page.detach()
        with contextlib.suppress(Exception):
            if self.own_tab and self.page and self.cdp:
                self.cdp.call("Target.closeTarget", {"targetId": self.page.tid}, timeout=5)
        with contextlib.suppress(Exception):
            if quit_browser and not self.reused_browser and self.cdp:
                self.cdp.call("Browser.close", timeout=5)
        with contextlib.suppress(Exception):
            if self.cdp:
                self.cdp.close()
        proc = getattr(self, "proc", None)
        if quit_browser and proc is not None:
            with contextlib.suppress(Exception):
                proc.wait(timeout=8)
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    proc.terminate()
                    proc.wait(timeout=3)
            with contextlib.suppress(OSError):
                prof = Path(os.path.expandvars(str(self.profile_dir))).expanduser()
                (prof / "DevToolsActivePort").unlink()


def open_session(mode: str = "auto", *, attach_port: int = 9222, profile_dir: Path = LOCAL_DIR / "browser-profile",
                 headless: Any = "auto", force_visible: bool = False) -> Any:
    """The session for one run, not started yet. auto = ego lite on a computer that has it, elsewhere a browser on
    attach_port, then the dedicated profile. No silent change of browser: when ego lite is installed but not open, the run
    stops and says so, and an explicit mode never falls through to another one."""
    if mode == "ego" or (mode == "auto" and not force_visible):
        import ego_bridge as eb  # noqa: PLC0415

        st = eb.status()
        if st["running"]:
            return eb.EgoSession("suno-producer studio export", errors=(BrowserError, UIError), not_ready=DownloadNotReady)
        if mode == "ego" or st["installed"]:
            raise NeedUser(f"ego lite 用不了（{st['why']}）。先运行 sp.py ego doctor --open；要换别的浏览器就写明 --mode attach 或 --mode dedicated")
    return Session(mode=mode, attach_port=attach_port, profile_dir=profile_dir,
                   headless=headless, force_visible=force_visible)


# ------------------------------------------------------------------ Page Driver
class StudioPageDriver:
    def __init__(self, session: Session, sel: dict[str, Any], base_url: str, timeout_s: float = 900.0):
        self.s = session
        self.p = session.page
        self.sel = sel
        self.base = base_url.rstrip("/")
        self.timeout_s = timeout_s
        cfg = {k: sel[k] for k in ("v", "fields", "labels", "limits", "selectedClass", "unselectedClass") if k in sel}
        self.lib = JS_LIB.replace("__CONFIG__", json.dumps(cfg, ensure_ascii=False))
        self.re = {k: re.compile("|".join(v) if v else "(?!)", re.I) for k, v in sel["labels"].items() if not k.startswith("_")}
        self.cls = {k: re.compile("|".join(v), re.I) for k, v in sel.get("classify", {}).items() if not k.startswith("_")}

    def js(self, expr: str, timeout: float = 30.0) -> Any:
        assert self.p is not None
        code = f"(window.__se && window.__se.v === {json.dumps(self.sel['v'])}) ? window.__se.{expr} : '__SE_MISSING__'"
        v = self.p.js(code, timeout)
        if v == "__SE_MISSING__":
            self.p.js(self.lib, timeout)
            v = self.p.js(code, timeout)
            if v == "__SE_MISSING__":
                raise BrowserError("页面脚本注入失败")
        return v

    def call(self, fn: str, *args: Any) -> Any:
        return self.js(f"{fn}({','.join(json.dumps(a, ensure_ascii=False) for a in args)})")

    def credits(self, timeout: float = 6.0) -> int | None:
        """The balance shown on the page. It is filled in a moment after the page opens, so None is only final after a wait."""
        t0 = time.time()
        while True:
            n = self.call("credits")
            if n is not None or time.time() - t0 > timeout:
                return n
            time.sleep(0.4)

    def path(self) -> str:
        assert self.p is not None
        with contextlib.suppress(UIError, BrowserError):
            return self.p.js("location.pathname") or ""
        return ""

    def wait_for(self, fn: Any, timeout: float, what: str, interval: float = 0.35) -> Any:
        deadline = time.time() + timeout
        last = None
        while True:
            try:
                v = fn()
                if v:
                    return v
            except (UIError, BrowserError) as exc:
                last = exc
            if time.time() > deadline:
                raise UIError(f"等待「{what}」超时 ({timeout:.0f}s)" + (f": {last}" if last else ""))
            time.sleep(interval)

    def navigate(self, rel_path: str) -> None:
        assert self.p is not None
        url = self.base + rel_path
        with contextlib.suppress(UIError, BrowserError):
            self.p.js("window.__nav_mark = 1")
        r = self.p.call("Page.navigate", {"url": url}, timeout=60)
        if r.get("errorText"):
            raise BrowserError(f"打不开 {url}: {r['errorText']}")
        self.wait_for(lambda: self.p.js("!window.__nav_mark && document.readyState !== 'loading'"), 60, f"打开 {rel_path}")

    def escape(self) -> None:
        assert self.p is not None
        self.p.press("Escape")
        time.sleep(0.18)

    def click(self, el: dict, purpose: str, ignore: str | None = None) -> None:
        assert self.p is not None
        label = el.get("label", "") or ""
        chk = re.sub(re.escape(ignore), " ", label, flags=re.I) if ignore else label
        if purpose in STUDIO_PURPOSES:
            chk = re.sub(STUDIO_WORD, " ", chk, flags=re.I)
        if purpose == "trash_copy":
            chk = re.sub(TRASH_WORD, " ", chk, flags=re.I)
        if self.re["deny"].search(chk):
            raise GuardError(f"安全护栏拦截了点击: 「{label[:80]}」（用途 {purpose}）")
        pieces = [el.get("text", "")] + label.split(" | ")
        if purpose in PURPOSE_LABEL:
            rx = self.re[PURPOSE_LABEL[purpose]]
            if not any(rx.search(p.strip()) for p in pieces if p):
                raise GuardError(f"控件「{label[:80]}」与用途 {purpose} 不符")
        elif purpose == "format":
            if not any(re.match(r"^(WAV|MP3|M4A|MP4)\b", p.strip(), re.I) for p in pieces if p):
                raise GuardError(f"控件「{label[:80]}」不是格式选项")
        if el.get("disabled"):
            raise UIError(f"「{label[:60]}」当前不可点")
        key = el["key"]
        self.call("scrollTo", key)
        time.sleep(0.08)
        m = self.call("measure", key)
        if not m or not self.call("hit", key, m["x"], m["y"]):
            time.sleep(0.3)
            m = self.call("measure", key)
            if not m or not self.call("hit", key, m["x"], m["y"]):
                raise UIError(f"「{label[:60]}」在点击前被遮挡或消失")
        self.p.mouse_click(m["x"], m["y"])

    def _ensure_signed_in(self) -> None:
        au = None
        with contextlib.suppress(UIError, BrowserError):
            au = self.call("auth")
        if isinstance(au, dict) and au.get("signIn"):
            raise NeedUser("Suno 未登录：" + self._where("在 ego lite 里登录 Suno 后重跑", "先运行 `--login` 或 `--visible` 登录一次，或改用 ego lite"))

    def _where(self, ego: str, other: str) -> str:
        """What the user has to do, said for the browser this run is in."""
        return ego if self.s.actual_mode == "ego" else other

    def handle_overlays(self) -> None:
        b = self.call("blockers")
        if b["captcha"]:
            raise NeedUser("页面出现人机验证（验证码）：" + self._where("在 ego lite 里完成后重跑", "请在可见窗口（--visible）手动完成后重跑"))
        for d in b["dialogs"]:
            if self.cls["paywall"].search(d):
                raise NeedUser(f"页面弹出付费/升级提示，已停止: {d[:120]}")
            if self.cls["terms"].search(d):
                raise NeedUser(f"页面弹出条款确认，请手动处理: {d[:80]}")
            if self.cls["login"].search(d):
                raise NeedUser("Suno 登录已失效：" + self._where("在 ego lite 里重新登录后重跑", "请运行 `--login` 重新登录"))
            self.escape()
        self._ensure_signed_in()

    def open_song(self, clip_id: str, reload: bool = False) -> tuple[str, float | None]:
        if reload or self.path() != f"/song/{clip_id}":
            self.navigate(f"/song/{clip_id}")
        try:
            self.wait_for(
                lambda: self.call("find", {"labels": "clipMenu", "css": "button,[role=button]",
                                           "notInMenu": True, "notInDialog": True, "deny": False}),
                30, "歌曲页",
            )
        except UIError:
            self._ensure_signed_in()
            raise
        self.handle_overlays()
        page_info = self.call("songPage") or {}
        dur = page_info.get("audioDuration")
        return str(page_info.get("h1") or "").strip(), (float(dur) if isinstance(dur, (int, float)) and dur > 0 else None)

    def open_clip_menu(self, title: str) -> list[dict]:
        assert self.p is not None
        b = self.call("find", {"labels": "clipMenu", "css": "button,[role=button]", "prefer": title, "ignore": title,
                               "notInMenu": True, "notInDialog": True})
        if not b:
            raise UIError("找不到 More options (…)")
        self.click(b, "clip_menu", ignore=title)
        try:
            return self.wait_for(lambda: self.call("menuItems"), 5, "打开菜单")
        except UIError:
            self.escape()
            with contextlib.suppress(Exception):
                self.call("focusKey", b["key"])
            self.p.press("Enter")
            return self.wait_for(lambda: self.call("menuItems"), 5, "打开菜单(Enter)")

    def menu_item(self, label: str, title: str, allow_word: str | None = None) -> dict | None:
        for scope in ("menu", "page"):
            spec: dict[str, Any] = {"scope": scope, "labels": label, "css": MENU_CSS, "ignore": title, "ordered": True}
            if allow_word:
                spec["allowWord"] = allow_word
            it = self.call("find", spec)
            if it and (scope == "menu" or it.get("inMenu") or str(it.get("role", "")).startswith("menuitem")):
                return it
        return None

    def close_dialog(self) -> None:
        for _ in range(3):
            if not self.call("dialogText"):
                return
            b = self.call("find", {"scope": "dialog", "labels": "close", "css": "button,[role=button]"})
            if b:
                with contextlib.suppress(GuardError, UIError):
                    self.click(b, "close")
            else:
                self.escape()
            time.sleep(0.25)

    made_copy: tuple[str, str] | None = None     # (clip, its STUDIO copy) still in the library; "" = may exist, id not seen

    def studio_export(self, clip_id: str) -> tuple[str, str, bool]:
        assert self.p is not None
        title, _dur = self.open_song(clip_id)
        c0 = self.credits()
        self.open_clip_menu(title)
        ed = self.menu_item("menuEdit", title)
        if not ed:
            self.escape()
            raise UIError("歌曲菜单找不到 Edit")
        m_ed = self.call("measure", ed["key"]) or ed
        self.p.mouse_move(m_ed["x"], m_ed["y"])
        time.sleep(0.4)
        ois = self.menu_item("openInStudio", title, allow_word=STUDIO_WORD)
        if not ois:
            with contextlib.suppress(StudioExportError):
                self.click(ed, "menu_edit", ignore=title)
            time.sleep(0.5)
            ois = self.menu_item("openInStudio", title, allow_word=STUDIO_WORD)
        if not ois:
            self.escape()
            raise UIError("Edit 子菜单找不到 Open in Studio")
        self.click(ois, "open_studio", ignore=title)
        self.wait_for(lambda: self.call("dialogText"), 12, "Open in Studio 对话框")
        single = self.call("find", {"scope": "dialog", "labels": "studioSingle",
                                    "css": "button,[role=button],[role=radio],[role=option]", "allowWord": STUDIO_WORD})
        if not single:
            raise UIError("对话框找不到 Single-track")
        self.click(single, "studio_single")
        exp = self.wait_for(lambda: self.call("find", {"labels": "studioExportMenu", "css": "button,[role=button]",
                                                       "notInDialog": True, "allowWord": STUDIO_WORD}), 120, "Studio 打开")
        self.handle_overlays()
        full = None
        deadline = time.time() + 120
        while time.time() < deadline:
            exp = self.call("find", {"labels": "studioExportMenu", "css": "button,[role=button]",
                                     "notInDialog": True, "allowWord": STUDIO_WORD}) or exp
            with contextlib.suppress(StudioExportError):
                self.click(exp, "studio_export")
            time.sleep(0.5)
            full = (self.call("find", {"scope": "menu", "labels": "studioFullSong", "css": MENU_CSS})
                    or self.call("find", {"labels": "studioFullSong", "css": MENU_CSS}))
            if full and not full.get("disabled"):
                break
            full = None
            self.escape()
            time.sleep(1.2)
        if not full:
            raise UIError("Export 菜单内未出现 Full Song（工程加载超时）")
        before = [*(self.call("songIds") or []), clip_id]          # an older notice, or another song, is not this export
        self.made_copy = (clip_id, "")                             # from here on a copy may exist, whatever happens next
        self.click(full, "studio_full_song")
        copy_id = self.wait_for(lambda: self.call("songLink", "goToSong", before), 180, "新出现的 Go to Song 链接")
        self.made_copy = (clip_id, copy_id)
        c1 = self.credits()
        if c0 is not None and c1 is not None and c1 != c0:
            raise GuardError(f"Studio 导出前后积分发生变化 ({c0} -> {c1})，已立即停止。新副本 {copy_id} 还在曲库里")
        if copy_id == clip_id:
            raise GuardError(f"安全护栏拒绝：Export 返回链接仍指向原始 clip {clip_id[:8]}")
        credits_verified = c0 is not None and c1 is not None
        if not credits_verified:
            print(f"[WARN] {clip_id[:8]} Studio 导出阶段未能读取前后积分 (c0={c0}, c1={c1})", file=sys.stderr)
        return copy_id, title, credits_verified

    def set_formats(self, want: set[str]) -> None:
        """Exactly `want` chosen in the download box. The wanted ones go on first, so the box is never left with nothing
        chosen. A state that cannot be read stops the run: guessing could fetch the wrong file."""
        fm = []
        for _ in range(20):
            fm = self.call("formats") or []
            if want <= {f["fmt"] for f in fm}:
                break
            time.sleep(0.25)
        by = {f["fmt"]: f for f in fm}
        missing = want - set(by)
        if missing:
            raise UIError(f"下载框缺少 {'/'.join(sorted(missing))}")
        if any(f.get("on") is None for f in fm):
            raise UIError(f"读不到下载框里 {'/'.join(k for k, f in by.items() if f.get('on') is None)} 勾没勾，不猜")
        for k in sorted(by, key=lambda x: x not in want):
            cur = next((f for f in (self.call("formats") or []) if f["fmt"] == k), by[k])
            if cur.get("on") != (k in want):
                self.click(cur, "format")
                time.sleep(0.18)
        chosen: set[str] | None = None
        for _ in range(8):
            after = self.call("formats") or []
            chosen = {f["fmt"] for f in after if f.get("on")} if after and all(f.get("on") is not None for f in after) else None
            if chosen == want:
                return
            time.sleep(0.15)
        raise UIError(f"下载格式勾选回读：要 {'/'.join(sorted(want))}，页面是 {'读不到' if chosen is None else '/'.join(sorted(chosen)) or '一个都没勾'}")

    def download_from_copy(self, copy_id: str, title: str, want_fmts: list[str], staging: Path,
                           *, reload_page: bool = True) -> tuple[dict[str, dict[str, Any]], float | None, bool]:
        assert self.s.downloads is not None
        assert self.p is not None
        actual_title, copy_audio_dur = self.open_song(copy_id, reload=reload_page)
        chk_title = actual_title or title
        items = self.open_clip_menu(chk_title)
        if any(self.re["restore"].search(i.get("text", "") or "") for i in items):
            self.escape()
            raise CopyTrashed("STUDIO 副本已在回收站")
        it = self.menu_item("menuDownload", chk_title)
        if not it:
            self.escape()
            raise UIError("菜单找不到 Download")
        if it.get("disabled"):
            self.escape()
            raise DownloadNotReady("Download 灰掉（副本还在渲染）")
        self.click(it, "menu_download", ignore=chk_title)
        self.wait_for(lambda: self.call("dialogText"), 8, "下载对话框")
        try:
            self.set_formats({f.upper() for f in want_fmts})
        except StudioExportError:
            with contextlib.suppress(StudioExportError):
                self.close_dialog()          # an open box would get in the way of the next song
            raise
        btn = self.call("find", {"scope": "dialog", "labels": "downloadConfirm", "css": "button,[role=button]", "ordered": True})
        if not btn:
            raise UIError("下载对话框找不到下载按钮")
        if btn.get("disabled"):
            self.close_dialog()
            raise DownloadNotReady("下载按钮尚不可点")
        if self.re["unlock"].search(btn.get("label", "")):
            self.close_dialog()
            raise GuardError(f"STUDIO 副本出现「{btn.get('label')}」（会消耗下载额度），已硬性拒点")
        c0 = self.credits()
        restore_dl = self.s.actual_mode == "attach" or self.s.reused_browser
        frame_id = self.p.main_frame_id() if restore_dl else None
        one = {"expect": len(want_fmts)} if getattr(self.s.downloads, "ONE_PER_CLICK", False) else {}
        with self.s.downloads.capture(staging, restore=restore_dl, owner_frame_id=frame_id, **one):
            self.click(btn, "download_confirm")
            dl_items = self.s.downloads.wait(len(want_fmts), self.timeout_s, staging)
        self.close_dialog()
        c1 = self.credits()
        if c0 is not None and c1 is not None and c1 != c0:
            raise GuardError(f"下载前后积分发生变化 ({c0} -> {c1})，已立即停止")
        dl_credits_ok = c0 is not None and c1 is not None
        got: dict[str, dict[str, Any]] = {}
        for d in dl_items:
            if d.get("state") != "completed":
                continue
            p = Path(d["path"])
            if d.get("foreign"):
                moved = _evacuate_foreign_download(p, d.get("name") or "")
                print(f"[WARN] 已把其他标签页触发的下载移回下载目录: {moved or p.name}", file=sys.stderr)
                continue
            if not p.is_file():
                continue
            kind = sniff_audio(p, d.get("name") or "")
            if kind in want_fmts and kind not in got:
                got[kind] = {"path": p, "suggested": d.get("name") or p.name}
            else:
                p.unlink(missing_ok=True)
        if not got:
            raise DownloadNotReady("下载对话框未返回目标音频文件")
        return got, copy_audio_dur, dl_credits_ok

    def trash_copy(self, copy_id: str, title: str, orig_id: str | None = None) -> str:
        assert self.p is not None
        if orig_id and copy_id == orig_id:
            raise GuardError(f"拒绝删除原 clip {orig_id[:8]}")
        actual_title, _dur = self.open_song(copy_id)
        copy_title = actual_title or title
        body = self.p.js("document.body.innerText") or ""
        if not re.search(r"\bSTUDIO\b", body):
            raise UIError("副本页无 STUDIO 标记，拒绝删除")
        a, b = (re.sub(r"\W+", "", x or "").casefold() for x in (actual_title, title))
        if a and b and a not in b and b not in a:
            raise UIError(f"副本页的标题是「{actual_title}」，和「{title}」对不上，没有删")
        items = self.open_clip_menu(copy_title)
        if any(self.re["restore"].search(i.get("text", "") or "") for i in items):
            self.escape()
            return "already"
        it = self.menu_item("menuTrash", copy_title, allow_word=TRASH_WORD)
        if not it:
            self.escape()
            raise UIError("找不到 Move to Trash")
        self.click(it, "trash_copy", ignore=copy_title)
        time.sleep(0.8)
        if self.call("dialogText"):
            self.close_dialog()
            raise UIError("Move to Trash 后出现未知确认框，已中止")
        items = self.open_clip_menu(copy_title)
        ok = any(self.re["restore"].search(i.get("text", "") or "") for i in items)
        self.escape()
        if not ok:
            raise UIError("未确认副本进入回收站")
        return "trashed"


def _coerce_seconds(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if float(raw) > 0 else None
    s = str(raw).strip()
    if not s:
        return None
    if ":" in s:
        parts = s.split(":")
        try:
            if len(parts) == 2:
                return int(parts[0]) * 60 + float(parts[1])
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        except ValueError:
            return None
    try:
        v = float(s)
        return v if v > 0 else None
    except ValueError:
        return None


def _verify_downloaded_file(path: Path, fmt: str, expect_s: float | None) -> dict[str, Any]:
    if fmt == "wav":
        wi = wav_info(path)
        sec = wi["seconds"]
        probe = ffprobe_details(path)
        if probe and ("wav" not in probe["format_names"] or not probe["codec"].startswith(("pcm_s", "pcm_u", "pcm_f"))):
            raise StudioExportError(f"非真实 PCM WAV ({probe['codec']}): {path.name}")
        meta = {"seconds": round(sec, 2), "sample_rate": wi["sample_rate"], "bits": wi["bits"], "channels": wi["channels"]}
    else:
        probe = ffprobe_details(path)
        if probe is not None:
            if "mp3" not in probe["format_names"] or probe["codec"] != "mp3" or probe["seconds"] <= 0:
                raise StudioExportError(f"非合法 MP3 ({probe['codec']}): {path.name}")
            meta = {"seconds": round(probe["seconds"], 2), "sample_rate": probe["sample_rate"], "channels": probe["channels"]}
        else:
            if sniff_audio(path, path.name) != "mp3":
                raise StudioExportError(f"非 MP3 文件头: {path.name}")
            meta = {"seconds": None}
    if expect_s is not None and meta.get("seconds") is not None:
        diff = meta["seconds"] - expect_s
        if not (-2.5 <= diff <= 3.5):
            raise StudioExportError(f"{fmt.upper()} 时长异常 ({meta['seconds']}s vs {expect_s:.1f}s)")
        if diff < -1.0:
            # SOP 步骤 5：Studio 导出可能比原 clip 短 1–2 s，不判失败，列为听题
            meta["short_by_s"] = round(-diff, 2)
            print(f"[WARN] {path.name} 比原 clip 短 {-diff:.2f}s（{meta['seconds']}s vs {expect_s:.1f}s）："
                  f"请量结尾音量，结尾不是静音的列为听题（人耳核对结尾）", file=sys.stderr)
    return meta


def _write_studio_takes_csv(csv_path: Path, entries: list[dict[str, Any]]) -> None:
    from mcp_io import edit_takes  # noqa: PLC0415

    def change(fields: list[str], existing: list[dict[str, str]]) -> None:
        seen: set[str] = set()
        for row in existing:
            u = (row.get("suno_clip_id_or_url") or "").strip()
            if u:
                seen.update(x for x in (u, extract_clip_id(u)) if x)
        for ent in entries:
            cid = ent["clip_id"]
            url = f"https://suno.com/song/{cid}"
            file_notes = "; ".join(f"{fmt} sha256={info['sha256']}" for fmt, info in ent["files"].items())
            trash_note = f"Studio 导出副本 {ent['studio_copy']}（{'已移到回收站' if ent['trashed'] else '未删'}）" if ent.get("studio_copy") else ""
            note_str = "; ".join(x for x in (file_notes, trash_note, "Studio 导出，内部用；发行前换官方下载") if x)
            if cid in seen or url in seen:
                for row in existing:
                    if extract_clip_id(row.get("suno_clip_id_or_url", "")) == cid:
                        row["downloaded_by"] = "agent (studio-export)"
                        row["edit_tool"] = "Studio Single-track"
                        if ent["trashed"]:                         # the row was first written before the copy was moved
                            row["notes"] = (row.get("notes") or "").replace(f"Studio 导出副本 {ent['studio_copy']}（未删）", f"Studio 导出副本 {ent['studio_copy']}（已移到回收站）")
                        if note_str and note_str not in (row.get("notes") or ""):
                            row["notes"] = "; ".join(x for x in (row.get("notes") or "", note_str) if x)
                continue
            row = {f: "" for f in fields}
            row.update({
                "timestamp": now_iso(),
                "take_id": f"st-{cid[:8]}",
                "suno_clip_id_or_url": url,
                "title": ent.get("title") or "",
                "downloaded_by": "agent (studio-export)",
                "edit_tool": "Studio Single-track",
                "channel": "studio-export",
                "decision": "downloaded",
                "notes": note_str,
            })
            existing.append({f: row.get(f, "") for f in fields})
            seen.update((cid, url))

    edit_takes(csv_path, change)


def record_studio_takes(proj: Path, entries: list[dict[str, Any]]) -> bool:
    """Exports into takes.csv. When the table cannot be written (open in Excel), they wait in studio-export-pending.json
    and go in with the next export of this project. The files themselves are already in place either way."""
    from mcp_io import takes_tables  # noqa: PLC0415

    pending = proj / "04_takes" / "studio-export-pending.json"
    try:
        wait = common.read_json(pending, None) or []
        if not (isinstance(wait, list) and all(isinstance(e, dict) and e.get("clip_id") and isinstance(e.get("files"), dict) for e in wait)):
            raise ValueError("内容不对")
    except (OSError, ValueError) as exc:
        bad = pending.with_name(f"studio-export-pending.bad-{time.strftime('%Y%m%d-%H%M%S')}.json")
        with contextlib.suppress(OSError):
            pending.replace(bad)
        print(f"[WARN] {pending} 读不了（{type(exc).__name__}: {exc}），改名成 {bad.name} 留着，里面没补记的要你核对", file=sys.stderr)
        wait = []
    todo = list({(e["clip_id"], e.get("studio_copy")): e for e in [*wait, *entries]}.values())      # the last word on each copy
    try:
        for p in takes_tables(proj):
            _write_studio_takes_csv(p, todo)
    except (OSError, UnicodeError) as exc:
        write_json(pending, todo)
        print(f"[WARN] takes.csv 写不进去（{type(exc).__name__}: {exc}），先记在 {pending.name}，下次导出这个项目时补进去", file=sys.stderr)
        return False
    pending.unlink(missing_ok=True)
    return True


def run_export(
    clips: list[dict[str, Any]],
    *,
    out_dir: Path,
    formats: list[str],
    project: Path | None = None,
    mode: str = "auto",
    attach_port: int = 9222,
    profile_dir: Path = LOCAL_DIR / "browser-profile",
    force_visible: bool = False,
    headless: Any = "auto",
    base_url: str = SUNO_BASE,
    trash_copy: bool = True,
    keep_staging: bool = False,
    selectors_path: str | None = None,
    timeout_s: float = 900.0,
) -> list[dict[str, Any]]:
    sel = load_selectors(selectors_path)
    sess = open_session(mode, attach_port=attach_port, profile_dir=profile_dir, headless=headless, force_visible=force_visible)
    one_per_click = sess.actual_mode == "ego"
    staging: Path | None = None
    results: list[dict[str, Any]] = []
    drv: StudioPageDriver | None = None
    placed: dict[str, dict[str, Any]] = {}
    try:
        staging = Path(tempfile.mkdtemp(prefix="sp-studio-staging-"))
        sess.start(base_url.rstrip("/") + "/create")
        drv = StudioPageDriver(sess, sel, base_url, timeout_s=timeout_s)
        for idx, spec in enumerate(clips, 1):
            cid = spec["clip_id"]
            copy_id: str | None = None
            song_title = spec.get("title") or cid[:8]
            placed = {}
            try:
                drv.made_copy = None
                copy_id, page_title, st_credits_ok = drv.studio_export(cid)
                song_title = spec.get("title") or page_title or cid[:8]
                expect_s = _coerce_seconds(spec.get("seconds"))
                want = list(formats)
                first_open = True
                dl_credits_ok = True               # stays true only when every download could be checked
                for attempt in range(1, 6 + (len(want) - 1 if one_per_click else 0)):
                    remaining = [f for f in want if f not in placed]
                    if not remaining:
                        break
                    if one_per_click:
                        remaining = remaining[:1]
                    try:
                        got, dom_dur, this_dl_ok = drv.download_from_copy(
                            copy_id, song_title, remaining, staging / f"{idx}_{cid[:8]}",
                            reload_page=first_open,
                        )
                        first_open = False
                        dl_credits_ok &= this_dl_ok
                        if expect_s is None and dom_dur is not None:
                            expect_s = dom_dur
                    except CopyTrashed:
                        copy_id = drv.made_copy = None         # that one is in the trash; what follows is about the next
                        copy_id, _, st2_ok = drv.studio_export(cid)
                        st_credits_ok &= st2_ok
                        first_open = True
                        continue
                    except DownloadNotReady:
                        first_open = True
                        time.sleep(READY_BACKOFF_S[min(attempt - 1, len(READY_BACKOFF_S) - 1)])
                        continue
                    for fmt, finfo in got.items():
                        meta = _verify_downloaded_file(finfo["path"], fmt, expect_s)
                        stem = f"{safe_filename(song_title)}_{cid[:8]}"
                        dst, digest, how = place_file_preserve(finfo["path"], out_dir, stem, fmt)
                        placed[fmt] = {"path": str(dst), "file": dst.name, "sha256": digest, "how": how, **meta}
                missing = [f for f in want if f not in placed]
                if missing:
                    raise StudioExportError(f"{cid} 未能下齐 {', '.join(missing)}")
            except (GuardError, NeedUser, BrowserError, ConfigError):
                raise
            except StudioExportError as exc:
                # 单首失败（含 UIError / DownloadNotReady）不拖垮整批：报告副本；这首一个文件都没落盘时把副本移到回收站；接着做下一首
                print(f"[WARN] {cid} 导出失败: {exc}（STUDIO 副本: {copy_id or ('可能已生成，编号没读到，请在曲库里看一眼' if drv.made_copy else '未创建')}）", file=sys.stderr)
                trashed = False
                if not placed and trash_copy and copy_id and copy_id != cid:
                    try:
                        drv.trash_copy(copy_id, song_title, orig_id=cid)
                        trashed = True
                    except (GuardError, NeedUser, BrowserError):
                        raise
                    except StudioExportError as texc:
                        print(f"[WARN] STUDIO 副本 {copy_id} 未移入回收站: {texc}", file=sys.stderr)
                results.append({
                    "clip_id": cid, "title": song_title, "studio_copy": copy_id,
                    "trashed": trashed, "files": placed, "via": "studio-export",
                    "copy_unknown": bool(not copy_id and drv.made_copy), "error": str(exc),
                })
                if placed and project is not None:               # some formats did arrive: they are on record like the rest
                    results[-1]["recorded"] = record_studio_takes(project, [results[-1]])
                continue
            # The files are in place: on record first, then the copy is moved away. A captcha or a lost page in between
            # must not lose them.
            verified = bool(st_credits_ok and dl_credits_ok)
            entry = {
                "clip_id": cid, "title": song_title, "studio_copy": copy_id,
                "trashed": False, "files": placed, "via": "studio-export",
                "credits_used": 0 if verified else None, "credits_verified": verified,
                "quota_used": 0, "quota_basis": "下载按钮没有写解锁；页面不显示额度，没有实测",
            }
            results.append(entry)
            if project is not None:
                entry["recorded"] = record_studio_takes(project, [entry])
            if trash_copy:
                try:
                    drv.trash_copy(copy_id, song_title, orig_id=cid)
                    entry["trashed"] = True
                    drv.made_copy = None
                    if project is not None:
                        entry["recorded"] = record_studio_takes(project, [entry])
                except (GuardError, NeedUser):
                    raise
                except StudioExportError as exc:
                    print(f"[WARN] STUDIO 副本 {copy_id[:8]} 未移入回收站: {exc}", file=sys.stderr)
            else:
                drv.made_copy = None
    except BaseException as exc:                     # Ctrl+C included: files and copies that exist are named
        left = drv.made_copy if drv is not None else None
        if left:
            print(f"[WARN] 停在 {left[0][:8]}：它的 STUDIO 副本{f' {left[1]} 还在曲库里，没有移走' if left[1] else '可能已生成，编号没读到，请在曲库里看一眼'}。重跑会再生成一份副本", file=sys.stderr)
            if placed and all(r["clip_id"] != left[0] for r in results):
                print(f"[已落盘，没记进 takes.csv] {left[0][:8]}: {'、'.join(f['file'] for f in placed.values())}", file=sys.stderr)
        for r in results:
            if r["files"]:
                print(f"[已落盘{'，没记进 takes.csv' if r.get('recorded') is False else ''}] {r['clip_id'][:8]}: {'、'.join(f['file'] for f in r['files'].values())}", file=sys.stderr)
        if sess.actual_mode == "ego":
            import ego_bridge as eb  # noqa: PLC0415

            if isinstance(exc, (NeedUser, eb.EgoUserControl)):
                sess.hand_off()                  # captcha, sign-in, or already in the user's hands: the page stays open
            if isinstance(exc, (eb.EgoUserControl, eb.EgoNotRunning)):
                raise NeedUser(str(exc)) from exc
            if isinstance(exc, eb.EgoError):
                raise BrowserError(str(exc)) from exc
        raise
    finally:
        with contextlib.suppress(Exception):
            sess.close(quit_browser=sess.running_headless and not sess.reused_browser and sess.actual_mode not in ("attach", "ego"))
        if staging is not None and not keep_staging:
            shutil.rmtree(staging, ignore_errors=True)
    return results


def _start_mock_server(clip_id: str, title: str, seconds: float):
    """Minimal self-contained local Suno Studio mock server for `sp.py studio-export --selftest --browser`."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: PLC0415

    copy_id = "99999999-8888-7777-6666-555555555555"
    state: dict[str, Any] = {
        "credits": 500,
        "unlocked": [],
        "studio_exports": [],
        "trashed": [],
        "clicks": [],
        "clips": {
            clip_id: {"id": clip_id, "title": title, "seconds": seconds, "ready_at": time.time() - 1, "studio": False},
        },
    }

    def _wav_bytes(sec: float, rate: int = 8000) -> bytes:
        n = int(round(sec * rate))
        data = b"\x00\x00" * n
        return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt "
                + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data" + struct.pack("<I", len(data)) + data)

    def _mp3_bytes(sec: float) -> bytes:
        n_frames = max(1, int(round(sec / 0.036)))
        return (b"\xff\xfb\x98\x64" + b"\x00" * (576 - 4)) * n_frames

    html = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Mock Suno</title></head>
<body><div id="app"></div><script>
(() => {
const app = document.getElementById('app');
const post = (p, b) => fetch(p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b || {})}).then(r => r.json());
const getState = () => fetch('/api/state').then(r => r.json());
const CHECK = '<svg width="10" height="10"><path d="M1 5l3 3 5-7" stroke="black" fill="none"/></svg>';   // the 2026-12 page marks a chosen format only with this
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
document.addEventListener('click', e => {
  const b = e.target.closest('button,[role=menuitem],[role=checkbox],a');
  if (b && !b.hasAttribute('download')) post('/api/log', {click: ((b.getAttribute('aria-label')||'')+' | '+(b.textContent||'')).trim()});
}, true);
if (location.pathname.startsWith('/song/')) songPage(location.pathname.split('/')[2]);
else if (location.pathname.startsWith('/studio/')) studioPage(location.pathname.split('/')[2]);
else app.innerHTML = '<header><button aria-label="Credits remaining: 500">500</button></header>';

async function studioPage(id) {
  const st = await getState(); const c = st.clips[id];
  app.innerHTML = `<header><button aria-label="Credits remaining: ${st.credits}">${st.credits}</button>
    <button id="exp">Export</button></header><div role="status">Saved <a href="/song/77777777-7777-4777-8777-777777777777">Go to Song</a></div>`;   // an older notice
  document.getElementById('exp').onclick = () => {
    const m = document.createElement('div'); m.setAttribute('role', 'menu');
    m.innerHTML = '<div role="menuitem" id="fs">Full Song</div>';
    m.querySelector('#fs').onclick = async () => {
      m.remove();
      const r = await post('/api/studio_export', {id});
      const t = document.createElement('div'); t.setAttribute('role', 'status');
      t.innerHTML = `Saved <a href="/song/${r.id}">Go to Song</a>`;
      t.querySelector('a').onclick = ev => ev.preventDefault();
      document.body.appendChild(t);
    };
    document.body.appendChild(m);
  };
}
async function songPage(id) {
  const st = await getState(); const c = st.clips[id];
  app.innerHTML = `<header><button aria-label="Credits remaining: ${st.credits}">${st.credits}</button></header>
    <h1>${esc(c.title)}</h1>${c.studio ? '<span>STUDIO</span>' : ''}
    <button id="mo" aria-label="More options for ${esc(c.title)}">…</button><button>Share</button>`;
  document.getElementById('mo').onclick = async e => {
    e.stopPropagation(); document.querySelectorAll('[role=menu]').forEach(x => x.remove());
    const s2 = await getState(); const cur = s2.clips[id];
    const m = document.createElement('div'); m.setAttribute('role', 'menu');
    const items = s2.trashed.includes(id) ? ['Restore to library', 'Delete permanently']
      : ['Edit', 'Share', 'Download', 'Move to Trash'];
    m.innerHTML = items.map(t => `<div role="menuitem" ${t==='Download' && !cur.ready ? 'aria-disabled="true"' : ''}>${t}</div>`).join('');
    m.querySelectorAll('[role=menuitem]').forEach(it => {
      const t = it.textContent;
      if (t === 'Edit') {
        const sub = () => {
          if (document.getElementById('sub')) return;
          const sm = document.createElement('div'); sm.id = 'sub'; sm.setAttribute('role', 'menu');
          sm.innerHTML = '<div role="menuitem">Open in Studio</div>';
          sm.querySelector('[role=menuitem]').onclick = () => {
            document.querySelectorAll('[role=menu]').forEach(x => x.remove());
            const d = document.createElement('div'); d.setAttribute('role', 'dialog');
            d.innerHTML = '<button id="one">Single-track</button><button id="mul">Multi-track</button>';
            d.querySelector('#one').onclick = () => { location.href = '/studio/' + id; };
            document.body.appendChild(d);
          };
          document.body.appendChild(sm);
        };
        it.addEventListener('mouseenter', sub); it.onclick = sub; return;
      }
      it.onclick = async () => {
        if (it.getAttribute('aria-disabled') === 'true') return;
        document.querySelectorAll('[role=menu]').forEach(x => x.remove());
        if (t === 'Move to Trash') await post('/api/trash', {id});
        if (t === 'Download') {
          const d = document.createElement('div'); d.setAttribute('role', 'dialog');
          const un = cur.studio;
          d.innerHTML = `<div>${un ? "You've unlocked this song" : 'Unlock'}</div>
            <div>${['M4A','MP3','WAV','MP4'].map(f => `<button class="fmt" type="submit" data-f="${f.toLowerCase()}">${f}${f==='MP3' ? CHECK : ''}</button>`).join('')}</div>
            <button id="dl">${un ? 'Download' : 'Unlock & Download'}</button><button id="cl">Close</button>`;
          d.querySelectorAll('.fmt').forEach(x => x.onclick = () => { const s = x.querySelector('svg'); if (s) { if (d.querySelectorAll('.fmt svg').length > 1) s.remove(); } else x.insertAdjacentHTML('beforeend', CHECK); });
          d.querySelector('#cl').onclick = () => d.remove();
          d.querySelector('#dl').onclick = async () => {
            const fs = [...d.querySelectorAll('.fmt')].filter(x => x.querySelector('svg')).map(x => x.dataset.f);
            for (const f of fs) { const a = document.createElement('a'); a.href = `/files/${id}.${f}`; a.download = ''; document.body.appendChild(a); a.click(); a.remove(); await new Promise(r => setTimeout(r, 200)); }
            d.remove();
          };
          document.body.appendChild(d);
        }
      };
    });
    document.body.appendChild(m);
  };
}
})();
</script></body></html>"""

    class _H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: Any, ctype: str = "application/json; charset=utf-8") -> None:
            data = body if isinstance(body, bytes) else (body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8"))
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            p = urllib.parse.urlparse(self.path).path
            if p in ("/", "/create") or p.startswith(("/song/", "/studio/")):
                return self._send(200, html, "text/html; charset=utf-8")
            if p == "/api/state":
                now_t = time.time()
                clips_view = {k: {**v, "ready": now_t >= v["ready_at"]} for k, v in state["clips"].items()}
                return self._send(200, {**state, "clips": clips_view})
            if p.startswith("/files/"):
                cid_f, _, ext = p[len("/files/"):].rpartition(".")
                c = state["clips"].get(cid_f)
                if not c or not c.get("studio"):
                    return self._send(403, {"error": "locked"})
                data = _wav_bytes(c["seconds"]) if ext == "wav" else _mp3_bytes(c["seconds"])
                return self._send(200, data, "audio/wav" if ext == "wav" else "audio/mpeg")
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            p = urllib.parse.urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if p == "/api/log":
                state["clicks"].append(body)
            elif p == "/api/studio_export":
                orig = state["clips"][body["id"]]
                state["clips"][copy_id] = {"id": copy_id, "title": orig["title"], "seconds": orig["seconds"] + 1.2,
                                           "ready_at": time.time() + 1.5, "studio": True}
                state["studio_exports"].append((body["id"], copy_id))
                return self._send(200, {"id": copy_id})
            elif p == "/api/trash":
                state["trashed"].append(body["id"])
            return self._send(200, {"ok": True})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1], state


# ------------------------------------------------------------------ Self-test
def _run_selftest(with_browser: bool = False, browser_mode: str = "dedicated") -> int:
    fails: list[str] = []
    if extract_clip_id("https://suno.com/song/11112222-3333-4444-5555-666677778888") != "11112222-3333-4444-5555-666677778888":
        fails.append("extract_clip_id")
    Session(headless=True).close(quit_browser=True)
    tmp = Path(tempfile.mkdtemp(prefix="se-unit-"))
    try:
        bad_wav = tmp / "fake.wav"
        bad_wav.write_bytes(b"ID3" + b"\x00" * 32)
        try:
            wav_info(bad_wav)
            fails.append("wav_info accepted non-RIFF")
        except StudioExportError:
            pass
        short_fmt = tmp / "short_fmt.wav"
        short_fmt.write_bytes(b"RIFF" + struct.pack("<I", 20) + b"WAVE" + b"fmt " + struct.pack("<I", 4) + b"\x01\x00\x01\x00")
        try:
            wav_info(short_fmt)
            fails.append("wav_info accepted short fmt chunk")
        except StudioExportError:
            pass
        ext_wav = tmp / "extensible.wav"
        ext_body = struct.pack("<HHIIHHHHI", 0xFFFE, 1, 8000, 16000, 2, 16, 22, 16, 1) + _EXT_PCM_GUID
        ext_data = b"\x00\x00" * 400
        ext_wav.write_bytes(b"RIFF" + struct.pack("<I", 12 + len(ext_body) + 8 + len(ext_data)) + b"WAVE"
                            + b"fmt " + struct.pack("<I", len(ext_body)) + ext_body
                            + b"data" + struct.pack("<I", len(ext_data)) + ext_data)
        try:
            ew = wav_info(ext_wav)
            if abs(ew["seconds"] - 0.05) > 0.01:
                fails.append(f"extensible wav seconds mismatch: {ew['seconds']}")
        except StudioExportError as exc:
            fails.append(f"wav_info rejected 0xFFFE PCM: {exc}")
        pcm_fmt = struct.pack("<HHIIHH", 1, 1, 8000, 16000, 2, 16)

        def _mk_wav(path: Path, n_bytes: int, declared: int | None = None) -> None:
            data = b"\x00" * n_bytes
            dsz = len(data) if declared is None else declared
            path.write_bytes(b"RIFF" + struct.pack("<I", 4 + 8 + len(pcm_fmt) + 8 + dsz) + b"WAVE"
                             + b"fmt " + struct.pack("<I", len(pcm_fmt)) + pcm_fmt
                             + b"data" + struct.pack("<I", dsz) + data)

        trunc = tmp / "trunc.wav"
        _mk_wav(trunc, 8000, declared=16000)
        try:
            wav_info(trunc)
            fails.append("wav_info accepted truncated data chunk")
        except StudioExportError as exc:
            if "截断" not in str(exc):
                fails.append(f"truncated wav wrong error: {exc}")
        odd = tmp / "odd_tail.wav"
        _mk_wav(odd, 7999, declared=8000)  # 少一个字节（不到一个采样帧）照常接受
        try:
            wav_info(odd)
        except StudioExportError as exc:
            fails.append(f"wav_info rejected 1-byte short tail: {exc}")
        short_wav = tmp / "short.wav"
        _mk_wav(short_wav, 16000 * 10)  # 10.0 s
        try:
            m_short = _verify_downloaded_file(short_wav, "wav", 12.0)
            if m_short.get("short_by_s") != 2.0:
                fails.append(f"short_by_s missing/wrong: {m_short}")
            m_ok = _verify_downloaded_file(short_wav, "wav", 10.5)
            if "short_by_s" in m_ok:
                fails.append(f"short_by_s set for 0.5s diff: {m_ok}")
        except StudioExportError as exc:
            fails.append(f"_verify_downloaded_file rejected 2s-short wav: {exc}")
        try:
            _verify_downloaded_file(short_wav, "wav", 13.0)
            fails.append("_verify_downloaded_file accepted 3s-short wav")
        except StudioExportError:
            pass
        p1 = tmp / "a.tmp"
        p1.write_bytes(b"hello")
        dst1, _h1, how1 = place_file_preserve(p1, tmp / "out", "Song", "wav")
        p2 = tmp / "b.tmp"
        p2.write_bytes(b"hello")
        dst2, _, how2 = place_file_preserve(p2, tmp / "out", "Song", "wav")
        p3 = tmp / "c.tmp"
        p3.write_bytes(b"world")
        dst3, _, how3 = place_file_preserve(p3, tmp / "out", "Song", "wav")
        if not (how1 == "placed" and how2 == "dedup_existing" and dst2 == dst1 and how3 == "placed" and dst3.name == "Song_2.wav"):
            fails.append(f"place_file_preserve mismatch: {how1} {how2} {dst3.name}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if with_browser:
        cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        srv, port, m_state = _start_mock_server(cid, "Hybrid Studio Song", 15.0)
        btmp = Path(tempfile.mkdtemp(prefix="se-browser-"))
        try:
            proj = btmp / "proj"
            (proj / "inbox").mkdir(parents=True)
            res = run_export(
                [{"clip_id": cid, "title": "Hybrid Studio Song", "seconds": 15.0}],
                out_dir=proj / "inbox",
                formats=["wav", "mp3"],
                project=proj,
                mode=browser_mode,
                profile_dir=btmp / "profile",
                headless=True,
                base_url=f"http://127.0.0.1:{port}",
            )
            r0 = res[0]
            if not (r0["trashed"] and r0.get("credits_verified") and m_state["credits"] == 500
                    and len(m_state["unlocked"]) == 0 and len(m_state["studio_exports"]) == 1
                    and Path(r0["files"]["wav"]["path"]).is_file() and Path(r0["files"]["mp3"]["path"]).is_file()
                    and (proj / "04_takes" / "takes.csv").is_file()):
                fails.append(f"browser mock unexpected: credits={m_state['credits']} res={r0}")
            # stopped after the files are in place, before the copy is moved away: nothing that exists goes unrecorded
            proj2, real = btmp / "proj2", StudioPageDriver.trash_copy
            (proj2 / "inbox").mkdir(parents=True)
            m_state["trashed"].clear()

            def stopped(*_: Any, **__: Any) -> str:
                raise NeedUser("测试：这时出现人机验证")

            StudioPageDriver.trash_copy = stopped  # type: ignore[method-assign]
            said = io.StringIO()
            try:
                with contextlib.redirect_stderr(said):
                    run_export([{"clip_id": cid, "title": "Hybrid Studio Song", "seconds": 15.0}], out_dir=proj2 / "inbox", formats=["wav"], project=proj2,
                               mode=browser_mode, profile_dir=btmp / "profile", headless=True, base_url=f"http://127.0.0.1:{port}")
                fails.append("an interruption before the copy is moved was swallowed")
            except NeedUser:
                table = proj2 / "04_takes" / "takes.csv"
                row = table.read_text(encoding="utf-8-sig") if table.is_file() else ""
                if "未删" not in row or not list((proj2 / "inbox").glob("*.wav")) or "还在曲库里" not in said.getvalue() or "已落盘" not in said.getvalue():
                    fails.append(f"interruption lost something: row={row[-300:]!r} said={said.getvalue()!r}")
            finally:
                StudioPageDriver.trash_copy = real  # type: ignore[method-assign]
            # the table is open somewhere else: the run goes on, says so, and the next export brings the row in
            proj3, write = btmp / "proj3", globals()["_write_studio_takes_csv"]
            (proj3 / "inbox").mkdir(parents=True)
            m_state["trashed"].clear()

            def locked(*_: Any) -> None:
                raise PermissionError(13, "Permission denied", "takes.csv")

            globals()["_write_studio_takes_csv"] = locked
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    r3 = run_export([{"clip_id": cid, "title": "Hybrid Studio Song", "seconds": 15.0}], out_dir=proj3 / "inbox", formats=["wav"], project=proj3,
                                    mode=browser_mode, profile_dir=btmp / "profile", headless=True, base_url=f"http://127.0.0.1:{port}")[0]
            finally:
                globals()["_write_studio_takes_csv"] = write
            pend = proj3 / "04_takes" / "studio-export-pending.json"
            if not (r3["trashed"] and r3.get("recorded") is False and pend.is_file()):
                fails.append(f"locked takes.csv: {r3}")
            if len(common.read_json(pend, [])) != 1:
                fails.append("pending keeps more than the last word on a copy")
            record_studio_takes(proj3, [])
            row = (proj3 / "04_takes" / "takes.csv").read_text(encoding="utf-8-sig")
            pend.write_text('[{"clip_id"', encoding="utf-8")                 # half a file: set aside, said, and the export goes on
            with contextlib.redirect_stderr(io.StringIO()) as said:
                ok = record_studio_takes(proj3, [])
            if not ok or "改名成" not in said.getvalue() or not list(pend.parent.glob("*.bad-*.json")):
                fails.append(f"broken pending file: {said.getvalue()!r}")
            if pend.exists() or row.count(f"/song/{cid}") != 1 or "已移到回收站" not in row or "未删" in row:
                fails.append(f"pending rows not brought in: {row[-300:]!r}")
        finally:
            srv.shutdown()
            for _ in range(25):
                shutil.rmtree(btmp, ignore_errors=True)
                if not btmp.exists():
                    break
                time.sleep(0.3)

    if fails:
        for f in fails:
            print(f"[FAIL] {f}")
        return 1
    print("studio-export 自测: 通过")
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py studio-export", description="从 Studio 导出整曲 WAV + MP3，供试听和内部处理；要发行的歌用 suno.com 官方下载")
    ap.add_argument("clips", nargs="*", help="clip ID 或 https://suno.com/song/<id> 链接")
    ap.add_argument("--mcp-json", help="直接传入 Suno MCP audio-retrieve / library-search JSON")
    ap.add_argument("--project", help="项目名或目录（写入 inbox/ 并更新 takes.csv）")
    ap.add_argument("--out-dir", help="导出音频保存目录（未指定 --project 时必填）")
    ap.add_argument("--formats", nargs="+", default=["wav", "mp3"], choices=["wav", "mp3"], help="导出格式（默认同时 wav mp3）")
    ap.add_argument("--mode", default="auto", choices=["auto", "ego", "attach", "dedicated"],
                    help="浏览器：auto（装了 ego lite 就只用它，没开会停下提醒；没装才用调试端口或专用配置）、ego、attach、dedicated")
    ap.add_argument("--attach-port", type=int, default=9222, help="attach 用的调试端口（默认 9222）")
    ap.add_argument("--profile-dir", help="专用浏览器配置目录（默认 %%LOCALAPPDATA%%\\suno-runner\\browser-profile）")
    ap.add_argument("--visible", action="store_true", help="打开专用浏览器的可见窗口（首次登录或人工处理验证码；--mode ego 时不起作用，页面本来就在 ego 里）")
    ap.add_argument("--login", action="store_true", help="启动可见专用浏览器供初次登录 Suno 后关闭")
    ap.add_argument("--keep-studio-copy", action="store_true", help="保留导出的 STUDIO 副本（默认核对后移至回收站）")
    ap.add_argument("--ingest", action="store_true", help="导出完成后自动运行 sp.py ingest")
    ap.add_argument("--selectors", help="自定义 selectors.json 路径")
    ap.add_argument("--timeout", type=float, default=900.0, help="整个下载框所有格式合计等待秒数")
    ap.add_argument("--json", help="将导出结果报告写入 JSON")
    ap.add_argument("--selftest", action="store_true", help="运行离线/仿真自测")
    ap.add_argument("--browser", action="store_true", help="配合 --selftest 跑无头浏览器全流程测试")
    ap.add_argument("--ego", action="store_true", help="配合 --selftest 在 ego lite 里用本地假页面跑全流程测试")
    a = ap.parse_args(argv)

    if a.selftest:
        return _run_selftest(with_browser=a.browser or a.ego, browser_mode="ego" if a.ego else "dedicated")

    prof = Path(os.path.expandvars(a.profile_dir)) if a.profile_dir else (LOCAL_DIR / "browser-profile")
    if a.login:
        sess = Session(mode="dedicated", profile_dir=prof, headless=False, force_visible=True)
        sess.start(SUNO_BASE + "/create")
        print(f"已打开专用浏览器（配置目录: {prof}）。请在窗口内登录 Suno 后关闭本会话即可。")
        sess.close()
        return 0

    clip_specs: list[dict[str, Any]] = []
    for raw in a.clips:
        cid = extract_clip_id(raw)
        if not cid:
            print(f"⛔ 无效 clip ID/链接: {raw}")
            return 2
        clip_specs.append({"clip_id": cid})
    if a.mcp_json:
        from mcp_io import extract_mcp_clips  # noqa: PLC0415

        payload = common.read_json(Path(a.mcp_json), None)
        if payload is None:
            print(f"⛔ 无法读取 --mcp-json: {a.mcp_json}")
            return 2
        mcp_clips, _ = extract_mcp_clips(payload)
        for mc in mcp_clips:
            cid = extract_clip_id(str(mc.get("id") or mc.get("audio_id") or mc.get("song_url") or ""))
            if cid and all(x["clip_id"] != cid for x in clip_specs):
                meta = mc.get("metadata") if isinstance(mc.get("metadata"), dict) else {}
                clip_specs.append({"clip_id": cid, "title": mc.get("title"), "seconds": meta.get("duration")})

    if not clip_specs:
        print("⛔ 需要提供 clip ID/链接 或 --mcp-json")
        return 2

    proj = resolve_project(a.project) if a.project else None
    out_dir = Path(a.out_dir) if a.out_dir else (proj / "inbox" if proj else None)
    if out_dir is None:
        print("⛔ 需要指定 --project <歌名> 或 --out-dir <目录>")
        return 2

    try:
        res = run_export(
            clip_specs,
            out_dir=out_dir,
            formats=list(dict.fromkeys(a.formats)),
            project=proj,
            mode=a.mode,
            attach_port=a.attach_port,
            profile_dir=prof,
            force_visible=a.visible,
            trash_copy=not a.keep_studio_copy,
            selectors_path=a.selectors,
            timeout_s=a.timeout,
        )
    except StudioExportError as exc:
        print(f"⛔ {exc}")
        return exc.code

    failed = [item for item in res if item.get("error")]
    for item in res:
        fl = ", ".join(f"{k.upper()}:{v['file']}" for k, v in item["files"].items())
        if item.get("error"):
            print(f"⛔ {item['clip_id'][:8]} 失败: {item['error']}（STUDIO 副本 {item.get('studio_copy') or ('可能已生成，编号没读到' if item.get('copy_unknown') else '未创建')}"
                  f"{'，已移入回收站' if item['trashed'] else '，未删，请手动处理' if item.get('studio_copy') or item.get('copy_unknown') else ''}；已落盘: {fl or '无'}）")
            continue
        short = [f"{k.upper()} 短 {v['short_by_s']}s" for k, v in item["files"].items() if v.get("short_by_s")]
        cost = "0 积分" if item.get("credits_verified") else "积分前后没读全，去页面看一眼余额"
        print(f"✓ {item['clip_id'][:8]} -> {fl}（{cost}；按钮没有要求解锁；内部用，要发行的歌请官方下载；副本已{'移入回收站' if item['trashed'] else '保留'}）"
              + (f"  [听题] {'、'.join(short)}，核对结尾" if short else ""))
    if a.json:
        write_json(Path(a.json), {"generated": now_iso(), "count": len(res), "failed": len(failed), "items": res})
    if failed:
        print(f"⛔ {len(failed)}/{len(res)} 首导出失败，未运行 ingest")
        return 1
    if a.ingest and proj is not None:
        from ingest_audio import ingest  # noqa: PLC0415

        spec = ingest(proj)
        if spec.get("blocking"):
            for b in spec["blocking"]:
                print("⛔", b)
            return 1
        print(f"ingest 完成: 整曲 {spec['summary'].get('n_mix', 0)}，分轨 {spec['summary'].get('n_stems', 0)}")
        if spec["summary"].get("n_mix", 0) > 1:
            print(f"提示: 检测到 {spec['summary']['n_mix']} 个整曲文件（如同时导出了 WAV 与 MP3），运行 sp.py finish {a.project} 时请加 --take <文件名>.wav。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
