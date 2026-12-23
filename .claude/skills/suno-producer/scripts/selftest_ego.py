"""sp.py selftest-ego: the ego lite bridge and the Suno Create form, against a local copy of the page (2026-12-22).

Default: units, plus the whole form flow in a headless Chrome or Edge when one is installed. Nothing touches Suno or the
user's ego lite. --ego runs the same form flow and the Studio export flow in ego lite itself, still on local pages.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import ego_bridge as eb  # noqa: E402
import ego_suno as es  # noqa: E402
import studio_export as se  # noqa: E402
from common import utf8_stdio  # noqa: E402

N, BAD = 0, 0


def check(name: str, ok: Any, detail: Any = "") -> None:
    global N, BAD
    N += 1
    if not ok:
        BAD += 1
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {str(detail)[:300]}" if detail and not ok else ""))


CARD = """## Title
彼岸 Test

## Style
Warm Mandarin male tenor, close and dry. Acoustic folk-pop at 90 BPM.

## Exclude
drum machine, autotune

## Lyrics
[Verse 1 - guitar only]
远处的灯 亮了又灭
我把船 推进夜色

[Chorus - open, lifted]
去往彼岸
한국어 한 줄
[End]

## Settings
- Model: v6.1
- Variety: Off
- Max Mode: On
- Weirdness: 45
- Style Influence: 60
- Vocal Gender: Male
- Personalize: Off
- Duration: Auto
"""

# The Create page as ego lite read it on 2026-12-22 (Chinese interface): field labels, radios, sliders, combobox, rows.
PAGE = r"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>创建 | Suno</title><style>
.sr{position:absolute;width:1px;height:1px;overflow:hidden} fieldset{display:flex} #more{overflow:hidden} .ed{min-height:60px;border:1px solid} .ed p{margin:0;min-height:18px}
[role=dialog],[role=listbox]{position:fixed;left:420px;top:40px;background:#fff;border:1px solid;padding:8px;z-index:9} [role=option],.mi{padding:4px;cursor:pointer}</style></head><body>
<nav><button aria-label="创建" id="navgo">创建</button></nav><button aria-label="剩余积分：500" id="cr">500</button>
<div role="tablist"><button role="tab" aria-selected="true">歌曲</button><button role="tab" aria-selected="false">语音</button></div>
<div role="tablist"><button role="tab" id="tS" aria-selected="true">简单</button><button role="tab" id="tA" aria-selected="false">高级</button></div>
<button id="mb" aria-haspopup="dialog" aria-expanded="false" aria-label="v6 模型">v6</button>
<div id="other" style="height:0;overflow:hidden"><input type="range" aria-label="多样" min="0" max="4" value="1"></div>
<div id="form" hidden>
 <div id="att"><button aria-label="添加音频 - 浏览、上传或录制音频" aria-haspopup="menu">音频</button><button aria-label="添加 Voice" id="av">Voice</button><button aria-label="灵感 — 从播放列表添加灵感">灵感</button></div>
 <div><div role="button" aria-expanded="true">歌词</div><button aria-label="清除歌词">x</button><div><div class="ed" contenteditable="true" role="textbox" aria-label="歌词编辑器"><p><br></p></div><p>已使用 <span id="n">0</span>/5000 个字符。</p></div></div>
 <div><textarea aria-label="风格" placeholder="kick drum, jazz soul" rows="3" cols="50"></textarea></div>
 <div role="button" id="mo" aria-expanded="false" style="padding:6px">更多选项</div>
 <div id="more" style="height:0"><input type="text" placeholder="排除风格">
  <span id="l1">人声性别</span><fieldset aria-labelledby="l1"><button type="button" class="g" aria-pressed="false">男声</button><button type="button" class="g" aria-pressed="false">女声</button></fieldset>
  <span id="l2">时长</span><fieldset aria-labelledby="l2"><label>自定义<input class="sr" type="radio" name="d" value="custom" checked></label><label>自动<input class="sr" type="radio" name="d" value="auto"></label></fieldset>
  <span id="l3">最大模式</span><fieldset aria-labelledby="l3"><label>关<input class="sr" type="radio" name="m" value="off" checked></label><label>开<input class="sr" type="radio" name="m" value="on"></label></fieldset><!-- shown late, as on the real page -->
  <div><input type="range" aria-label="古怪" value="50"><input type="text" class="num" aria-label="古怪" value="50"></div>
  <div><input type="range" aria-label="风格影响" value="50"><input type="text" class="num" aria-label="风格影响" value="50"></div>
  <div><input type="range" aria-label="多样" min="0" max="4" value="1"><button role="combobox" id="vb" aria-label="多样">标准</button></div>
  <span id="l4">个性化</span><button>我的品味</button><fieldset aria-labelledby="l4"><label>关<input class="sr" type="radio" name="p" value="off"></label><label>开<input class="sr" type="radio" name="p" value="on" checked></label></fieldset>
 </div>
 <input type="text" placeholder="歌曲标题（可选）">
 <button aria-label="清除所有表单输入">x</button><button aria-label="创建歌曲" id="go">创建</button>
</div>
<div id="rows"><div role="group" data-testid="clip-row" aria-label="旧歌"><a href="/song/00000000-0000-4000-8000-000000000001">旧歌</a></div></div>
<script>
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const q = new URLSearchParams(location.search); const ed = $('.ed'); document.execCommand('defaultParagraphSeparator', false, 'p');
window.creates = 0; window.touched = []; $('#navgo').onclick = () => { window.creates += 100; };
const row = (id, t, how) => $('#rows').insertAdjacentHTML(how || 'afterbegin', `<div role="group" data-testid="clip-row" aria-label="${t}"><a href="/song/${id}">${t}</a></div>`);
const MADE = [['11111111-1111-4111-8111-111111111111'], ['22222222-2222-4222-8222-222222222222'], ['33333333-3333-4333-8333-333333333333', '别处的歌']], TITLE = '彼岸 Test';
// an older song with the same title, further down, that shows up late
if (q.get('old')) { $('#rows').innerHTML = ''; setTimeout(() => { row('00000000-0000-4000-8000-000000000001', '旧歌'); row('44444444-4444-4444-8444-444444444444', TITLE, 'beforeend'); }, 1200); }
if (q.get('none')) $('#rows').innerHTML = '';
if (q.get('cr')) { $('#cr').textContent = q.get('cr'); $('#cr').setAttribute('aria-label', '剩余积分：' + q.get('cr')); }
if (q.get('made')) MADE.forEach(([i, x]) => row(i, x || TITLE));
if (q.get('attach')) $('#av').remove();
const text = () => [...ed.children].map(p => p.textContent).join('\n');
const sync = () => { $('#n').textContent = text().replace(/^\n+$/, '').length; }; ed.addEventListener('input', () => { if (!ed.children.length) { ed.innerHTML = '<p><br></p>'; } sync(); });
$('#tA').onclick = () => { $('#tA').setAttribute('aria-selected', 'true'); $('#tS').setAttribute('aria-selected', 'false'); $('#form').hidden = false; };
$('#mo').onclick = () => { const o = $('#mo').getAttribute('aria-expanded') !== 'true'; $('#mo').setAttribute('aria-expanded', o); $('#more').style.height = o ? 'auto' : '0'; };
$$('.g').forEach(b => b.onclick = () => { const on = b.getAttribute('aria-pressed') === 'true'; $$('.g').forEach(x => x.setAttribute('aria-pressed', 'false')); b.setAttribute('aria-pressed', String(!on)); });
$$('.num').forEach(i => { const go = () => { i.previousElementSibling.value = i.value; }; i.addEventListener('keydown', e => { if (e.key === 'Enter') go(); }); i.addEventListener('blur', go); });
const V = ['关', '标准', '高', '超高', '最大'];
$('#vb').onclick = () => { const l = document.createElement('div'); l.setAttribute('role', 'listbox'); l.innerHTML = V.map(v => `<div role="option">${v}</div>`).join(''); [...l.children].forEach((o, i) => o.onclick = () => { $$('#more input[type=range]')[2].value = i; $('#vb').textContent = V[i]; l.remove(); }); document.body.appendChild(l); };
$('#mb').onclick = () => { const d = document.createElement('div'); d.setAttribute('role', 'dialog'); d.innerHTML = '<div>模型</div><div>创建自定义模型</div>' + ['v6.1', 'v6.1-wild', 'v6', 'v6-wild', 'v6-mini'].map(m => `<div class="mi"><span>${m}</span> <i>Pro</i></div>`).join(''); d.querySelectorAll('.mi').forEach(x => x.onclick = () => { const m = x.querySelector('span').textContent; $('#mb').textContent = m; $('#mb').setAttribute('aria-label', m + ' 模型'); d.remove(); }); document.body.appendChild(d); };
document.addEventListener('keydown', e => { if (e.key === 'Escape') $$('[role=dialog],[role=listbox]').forEach(x => x.remove()); });
$$('button[aria-label^="清除"]').forEach(b => b.onclick = () => window.touched.push(b.getAttribute('aria-label')));
$('#go').onclick = () => { window.creates++; const t = $('input[placeholder="歌曲标题（可选）"]').value;
  if (q.get('mode') === 'captcha') { const f = document.createElement('iframe'); f.src = '/hcaptcha-challenge'; f.width = 300; f.height = 300; f.style.position = 'fixed'; f.style.top = '0'; document.body.appendChild(f); return; }
  if (q.get('mode') === 'silent') return;
  setTimeout(() => { row(MADE[0][0], t); row(MADE[2][0], MADE[2][1]); }, 900); setTimeout(() => row(MADE[1][0], t), 3500);   // one after the other, the balance last
  setTimeout(() => { $('#cr').textContent = 480; $('#cr').setAttribute('aria-label', '剩余积分：480'); }, 6500); };
$('#l3').nextElementSibling.style.display = 'none'; const late = $('#l3').nextElementSibling, spot = document.createComment('m'); late.replaceWith(spot); setTimeout(() => { late.style.display = ''; spot.replaceWith(late); }, 1500);
if (q.get('draft')) { $('#tA').click(); $(q.get('draft') === 'folded' ? '#more input[type=text]' : 'textarea').value = 'someone else draft'; }
</script></body></html>"""


def serve() -> tuple[Any, str]:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: PLC0415

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def do_GET(self) -> None:
            d = (b"<title>challenge</title>" if self.path.startswith("/hcaptcha") else PAGE.encode("utf-8"))
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(d)))
            self.end_headers()
            self.wfile.write(d)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ------------------------------------------------------------------ units
def t_units(tmp: Path) -> None:
    card = tmp / "card.md"
    card.write_text(CARD, encoding="utf-8")
    w = es.card_target(card)
    check("卡：读成表单目标值", (w["model"], w["gender"], w["max_mode"], w["weirdness"], w["style_influence"], w["variety"], w["personalize"], w["duration"])
          == ("v6.1", "male", "on", 45, 60, 0, "off", "auto"), w)
    st = {k: w[k] for k in es.FIELD_CN}
    check("对比：一样就没有差别", es.compare(w, st) == [], es.compare(w, st))
    check("对比：歌词差一行说得出是哪行", any("第 3 行" in x for x in es.compare(w, {**st, "lyrics": w["lyrics"].replace("推进", "推入")})), es.compare(w, {**st, "lyrics": w["lyrics"].replace("推进", "推入")}))
    check("对比：空行多少不算差别", es.compare(w, {**st, "lyrics": w["lyrics"].replace("\n\n", "\n")}) == [])
    check("对比：读不到的控件算不一致，不算过", len(es.compare(w, {**st, "personalize": None, "max_mode": None})) == 2)
    check("对比：Variety 写成名字", any("Normal" in x for x in es.compare(w, {**st, "variety": 1})))
    check("草稿：只报字数，不带内容", es.draft_of({"style": "secret words", "lyrics": "", "title": None}) == {"style": 12})
    off = tmp / "off.md"
    off.write_text(CARD.replace("Max Mode: On", "Max Mode: Off").replace("- Vocal Gender: Male\n", ""), encoding="utf-8")
    o = es.card_target(off)
    check("卡：Max Mode 写 Off 才关，没写性别就不选", o["max_mode"] == "off" and o["gender"] == "")
    # rows go to takes.csv with their own channel
    proj = tmp / "p1"
    (proj / "04_takes").mkdir(parents=True)
    (proj / "04_takes" / "takes.csv").write_bytes((Path(common.__file__).resolve().parent.parent / "templates" / "takes.csv").read_bytes())
    f, _ = es.record_clips(proj, [{"id": "11111111-1111-4111-8111-111111111111", "title": "彼岸 Test"}], w, {**st}, 20)
    t = f.read_text(encoding="utf-8-sig")
    check("takes.csv：渠道 ego、编号 web-、积分和 Personalize 都记上", all(x in t for x in ("web-11111111", ",ego", "via ego lite", "20")) and "off" in t, t[-400:])
    again = es.record_clips(proj, [{"id": "11111111-1111-4111-8111-111111111111", "title": "彼岸 Test"}], w, {**st}, 20)[1]
    check("takes.csv：第二次记同一条，新增 0", again == 0)
    check("takes.csv：读得出已经记过的编号", es.recorded_ids(proj) == {"11111111-1111-4111-8111-111111111111"}, es.recorded_ids(proj))
    voc = tmp / "voice.md"
    voc.write_text(CARD.replace("- Duration: Auto", "- Voice: My Voice   <!-- x -->\n- Audio Influence: 70\n- Duration: 180 (soft)"), encoding="utf-8")
    m = es.card_target(voc)["manual"]
    check("卡：Voice、Audio Influence、指定时长都列成要手动设的", len(m) == 3 and not w["manual"] and all(k in "".join(m) for k in ("My Voice", "70", "180")), m)
    r = lambda i, t="彼岸 Test": {"id": i, "title": t}  # noqa: E731
    nr = es.CreateDriver.new_rows
    check("认歌：第一首记过了、第二首排在它下面，照样认得出", [x["id"] for x in nr([r("a"), r("b"), r("k", "旧歌")], "彼岸 Test", {"k"}, {"a"})] == ["b"])
    check("认歌：点创建前的歌一首都看不到时不下结论；Studio 副本不算", nr([r("a"), r("b")], "彼岸 Test", {"k"}) == [] and nr([{**r("a"), "studio": True}, r("k", "旧歌")], "彼岸 Test", {"k"}) == [])
    check("认歌：只认排在已知歌前面的同名新歌，后面晚加载的旧歌不认", [x["id"] for x in nr([r("n1"), r("x", "别的"), r("n2"), r("k", "旧歌"), r("old")], "彼岸Test", {"k"})] == ["n1", "n2"])
    old_f = proj / "04_takes" / "takes.csv"
    old_f.write_text("timestamp,take_id,suno_clip_id_or_url,my_note\n2026-01-01,web-0,https://suno.com/song/99999999-9999-4999-8999-999999999999,留着\n", encoding="utf-8-sig")
    _, added = es.record_clips(proj, [{"id": "11111111-1111-4111-8111-111111111111", "title": "彼岸 Test"}], w, {**st}, None)
    t = old_f.read_text(encoding="utf-8-sig")
    check("takes.csv：老表头少的列补上，原来的列和行都在；积分没读准就留空并写明", added == 1 and all(x in t for x in ("my_note", "留着", "personalize", "credits_used", "积分没读准")), t)
    from mcp_io import edit_takes  # noqa: PLC0415

    odd = tmp / "odd.csv"
    odd.write_text("take_id,notes,,notes,\na,1,没名字的列,2,,多出来的\nb,3\n", encoding="utf-8-sig")
    edit_takes(odd, lambda f, rows: None)
    t = odd.read_text(encoding="utf-8-sig")
    check("takes.csv：没名字的列、重名列、多出来的格子，写回以后都还在", all(x in t for x in ("没名字的列", "多出来的", "notes (2)", "a,1,", ",2,", "b,3")), t)
    edit_takes(odd, lambda f, rows: None)
    check("takes.csv：再写一次不变样", odd.read_text(encoding="utf-8-sig") == t, odd.read_text(encoding="utf-8-sig"))

    for what, raw in (("GBK", "take_id,notes\na,副歌好\n".encode("gbk")), ("分号分隔", "timestamp;take_id;notes\n1;a;副歌好, 尾奏长\n".encode("utf-8-sig"))):
        odd.write_bytes(raw)
        try:
            edit_takes(odd, lambda f, rows: rows.append({"take_id": "x"}))
            said = ""
        except OSError as e:
            said = str(e)
        check(f"takes.csv：存成{what}的表认得出来，不写，说明怎么改", "CSV UTF-8" in said and odd.read_bytes() == raw, said)
    lone = tmp / "lone"
    lone.mkdir()
    (lone / "takes.csv").write_text("take_id,suno_clip_id_or_url\nold-1,https://suno.com/song/99999999-9999-4999-8999-999999999999\n", encoding="utf-8-sig")
    f1, _ = es.record_clips(lone, [{"id": "11111111-1111-4111-8111-111111111111", "title": "彼岸 Test"}], w, {**st}, 20)
    check("takes.csv：只有根目录一份的项目，新建的 04_takes 那份带着以前的 take", all("old-1" in p.read_text(encoding="utf-8-sig") and "web-11111111" in p.read_text(encoding="utf-8-sig") for p in (f1, lone / "takes.csv")) and f1.parent.name == "04_takes")
    es.FORM_MEMORY, mem = tmp / "half.json", es.FORM_MEMORY
    es.FORM_MEMORY.write_text('{"texts": ["a', encoding="utf-8")
    check("草稿记忆：文件坏了当空的，不崩", es.foreign({**w, "style": "x"}, {**st, "style": "mine"}) == {"style": 4} and es.remember(w) is None and len(es._written()) == 4)
    es.FORM_MEMORY = mem

    tries: list[int] = []

    def change(fields: list[str], rows: list[dict[str, str]]) -> None:
        tries.append(len(rows))
        if len(tries) == 1:                         # another program saves a row between our read and our write
            old_f.write_text(old_f.read_text(encoding="utf-8-sig") + "2026-01-02,web-9,别的程序写的\n", encoding="utf-8-sig")
        rows.append({"take_id": "mine"})

    edit_takes(old_f, change)
    t = old_f.read_text(encoding="utf-8-sig")
    check("takes.csv：写之前别的程序刚存过，重读再写，两边的行都在", len(tries) == 2 and "别的程序写的" in t and t.count("mine") == 1, (tries, t))
    check("takes.csv：同一条不重复记", f.read_text(encoding="utf-8-sig").count("web-11111111") == 1)


def t_bridge() -> None:
    """The socket side, with a stand-in for the program inside ego lite."""
    b = eb.EgoBridge("x", exe="unused")
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    srv.settimeout(0.5)
    port = srv.getsockname()[1]

    class P:
        def poll(self) -> None:
            return None

        def wait(self, timeout: float = 0) -> int:
            return 0

    b.proc = P()                                    # type: ignore[assignment]

    def fake() -> None:
        bad = socket.create_connection(("127.0.0.1", port))
        bad.sendall(b'{"token":"wrong"}\n')
        time.sleep(0.1)
        s = socket.create_connection(("127.0.0.1", port))
        s.sendall(b'{"token":"tok"}\n')
        r = s.makefile("r", encoding="utf-8")
        for line in r:
            m = json.loads(line)
            if m["op"] == "echo":
                ans = {"ok": True, "value": m["text"]}
            elif m["op"] == "taken":
                ans = {"ok": False, "error": {"name": "Error", "message": "A browser permission prompt has appeared.\nThe user now controls this task space."}}
            elif m["op"] == "click":
                continue                                # never answers
            elif m["op"] == "drop":
                s.close()
                return
            else:
                ans = {"ok": False, "error": {"name": "E", "message": "nope"}}
            s.sendall((json.dumps({"id": m["id"], **ans}) + "\n").encode())

    threading.Thread(target=fake, daemon=True).start()
    b.sock, rest = b._accept(srv, "tok")
    threading.Thread(target=b._loop, args=(rest,), daemon=True).start()
    check("桥：口令不对的连接被丢掉，对的才接上", b.call("echo", text="中文 한국어\n二") == "中文 한국어\n二")

    def kind(op: str) -> str:
        try:
            b.call(op, timeout=3)
        except eb.EgoError as e:
            return type(e).__name__ + str(e)
        return ""

    took = kind("taken")
    check("桥：你接手了页面就停，不当成普通错误", took.startswith("EgoUserControl") and "权限提示" in took, took)
    check("桥：接手以后一条命令都不再发", "不再动它" in kind("other") and "不再动它" in kind("echo"))
    b.user_control = False
    check("桥：普通错误照原样报", "nope" in kind("other"))
    try:
        b.call("click", timeout=0.3)
    except eb.EgoError:
        pass
    check("桥：点击没有回音以后，后面的动作都不再发", "没有回音" in kind("echo"))
    b.stuck = ""
    check("桥：断线说断线，不会一直等", "断" in kind("drop") and "断" in kind("echo2"))
    srv.close()
    check("桥：脚本里没有读 Cookie、令牌、存储或网络流量", not any(w in eb.BRIDGE_JS + es.FORM_JS for w in ("cookie", "localStorage", "sessionStorage", "Network.", "Authorization")))
    s = eb.status()
    check("状态：报告装没装、开没开，不改任何东西", set(s) >= {"installed", "running", "version", "why"} and (s["running"] or s["why"]), s)


def t_start() -> None:
    """The helper connects, then opening the page fails: nothing may keep running."""
    b, log = eb.EgoBridge("x", exe="unused"), []

    class P:
        class stdin:                                    # noqa: N801
            write = staticmethod(lambda _: None)
            close = staticmethod(lambda: None)
        stdout: list[bytes] = []

    def call(op: str, **_: Any) -> Any:
        log.append(op)
        raise eb.EgoError("打不开")

    popen, eb.subprocess.Popen = eb.subprocess.Popen, lambda *_, **__: P()     # type: ignore[assignment,misc]
    b._accept = lambda *_: (socket.socket(), b"")        # type: ignore[assignment,method-assign]
    b._loop = lambda *_: None                            # type: ignore[assignment,method-assign]
    b.call = call                                        # type: ignore[assignment,method-assign]
    b.close = lambda: log.append("closed")               # type: ignore[assignment,method-assign]
    try:
        b.start()
        ok = False
    except eb.EgoError:
        ok = log == ["open", "finish", "closed"]
    finally:
        eb.subprocess.Popen = popen                      # type: ignore[misc]
    check("桥：接上以后打不开页面，任务空间和辅助进程都收掉", ok, log)


def t_modes() -> None:
    old = eb.status
    try:
        eb.status = lambda: {"installed": True, "running": True, "why": "", "version": "x"}
        a = se.open_session("auto")
        d = se.open_session("dedicated")
        eb.status = lambda: {"installed": True, "running": False, "why": "ego lite 没开", "version": ""}
        miss = []
        for md in ("auto", "ego"):
            try:
                se.open_session(md)
            except se.NeedUser as e:
                miss.append(str(e))
        other = se.open_session("dedicated")
        eb.status = lambda: {"installed": False, "running": False, "why": "没装 ego lite", "version": ""}
        f = se.open_session("auto")
    finally:
        eb.status = old
    check("studio-export：auto 优先用开着的 ego lite", getattr(a, "actual_mode", "") == "ego")
    check("studio-export：点名别的浏览器就用别的", isinstance(d, se.Session) and d.mode == "dedicated")
    check("studio-export：装了 ego 但没开，auto 和 ego 都停下提醒，不悄悄换浏览器", len(miss) == 2 and all("doctor --open" in x for x in miss) and isinstance(other, se.Session), miss)
    check("studio-export：没装 ego 的电脑，auto 才用别的浏览器", isinstance(f, se.Session))


# ------------------------------------------------------------------ the form flow on a local page
class Local:
    """A headless browser session with the shape of EgoSession."""

    def __init__(self, tmp: Path):
        self.s = se.Session(mode="dedicated", profile_dir=tmp / "profile", headless=True)
        self.keep_page = self.handed_off = False
        self.actual_mode = "ego"

    def start(self) -> "Local":
        self.s.start("about:blank")
        self.page = self.s.page
        self.page.paste = self.page.insert_text      # type: ignore[union-attr]
        return self

    def hand_off(self) -> bool:
        self.handed_off = True
        return True

    def close(self, quit_browser: bool = False) -> None:
        pass


class LocalEgo(eb.EgoSession):
    """ego lite, but a test never leaves a page behind or hands one over: both would stay on the user's screen."""

    def hand_off(self) -> bool:
        self.handed_off = True
        return True

    def close(self, quit_browser: bool = False) -> None:
        with contextlib.suppress(eb.EgoError):
            self.bridge.call("finish", timeout=15, keep=False)
        self.bridge.close()


def t_form(make: Any, tmp: Path, where: str) -> None:
    srv, base = serve()
    proj = tmp / ("proj-" + where)
    (proj / "03_suno_inputs").mkdir(parents=True)
    (proj / "04_takes").mkdir()
    (proj / "project.json").write_text("{}", encoding="utf-8")
    card = proj / "03_suno_inputs" / "suno-input.md"
    card.write_text(CARD, encoding="utf-8")
    old, path0 = es.open_session, es.CreateDriver.navigate
    mem0, es.FORM_MEMORY = es.FORM_MEMORY, tmp / f"form-{where}.json"
    log = tmp / f"log-{where}.txt"
    table = proj / "04_takes" / "takes.csv"
    sess: list[Any] = []

    def opened(name: str = "") -> Any:
        sess.append(make())
        return sess[-1]

    def run(cmd: str, query: str = "", *extra: str) -> tuple[int, dict[str, Any], Any]:
        es.CreateDriver.navigate = lambda self, rel: path0(self, rel + query)
        rep = tmp / f"rep-{where}.json"
        rep.unlink(missing_ok=True)
        with contextlib.redirect_stdout(open(tmp / f"log-{where}.txt", "a", encoding="utf-8")):
            rc = es.main([cmd, str(proj), "--base-url", base, "--json", str(rep), *(["--ignore-check"] if cmd != "collect" else []), *extra])
        return rc, json.loads(rep.read_text(encoding="utf-8")) if rep.is_file() else {}, sess[-1]

    try:
        es.open_session = opened
        rc, rep, s = run("fill", "?a=1")
        check(f"{where}：fill 把卡填进去，逐项回读一致", rc == 0 and rep.get("differences") == [], rep or (tmp / f"log-{where}.txt").read_text(encoding="utf-8")[-600:])
        check(f"{where}：fill 不点创建，页面留给你", rep.get("pressed_create") is False and s.keep_page is True)
        check(f"{where}：切到卡上写的模型，Personalize 关掉，Max Mode 打开", all(x in rep.get("form", "") for x in ("模型 v6.1", "Personalize off", "Max Mode on", "Variety Off", "Weirdness 45", "Style Influence 60")), rep.get("form"))
        rc, rep, s = run("fill", "?draft=1")
        check(f"{where}：表单里有别的草稿就不动", rc == 3 and not rep.get("form"), (rc, rep))
        rc, rep, s = run("fill", "?draft=folded")
        check(f"{where}：收起来的“更多选项”里有草稿也看得见", rc == 3 and not rep.get("form"), (rc, rep))
        rc, rep, s = run("fill", "?draft=1", "--overwrite")
        kept = list((proj / "03_suno_inputs" / "_archive").glob("ego-draft-*.json"))
        check(f"{where}：说了覆盖才覆盖，原文先存一份", rc == 0 and rep.get("differences") == [] and kept and "someone else draft" in kept[0].read_text(encoding="utf-8"), (rc, rep))
        es.remember({"style": "someone else draft"})
        rc, rep, s = run("fill", "?draft=1")
        check(f"{where}：脚本自己以前填的字不当成草稿", rc == 0 and rep.get("differences") == [], (rc, rep))
        rc, rep, s = run("create", "?attach=1", "--wait", "4")
        check(f"{where}：表单上挂着 Voice 而卡上没写，不点创建", rc == 1 and rep.get("pressed_create") is False and any("Voice" in x for x in rep.get("differences") or []), (rc, rep))
        card.write_text(CARD.replace("- Duration: Auto", "- Voice: My Voice\n- Duration: Auto"), encoding="utf-8")
        rc, rep, s = run("create", "?c=1", "--wait", "4")
        rc2, rep2, _ = run("fill", "?c=2")
        check(f"{where}：卡上写了 Voice，create 填好后停下不点，fill 只提醒", rc == 1 and rep.get("pressed_create") is False and s.keep_page and rc2 == 0 and rep2.get("manual"), (rc, rep, rc2, rep2))
        card.write_text(CARD, encoding="utf-8")
        rc, rep, s = run("create", "?old=1", "--wait", "40")
        ids = [c["id"][:8] for c in rep.get("clips") or []]
        check(f"{where}：create 点一次，认出先后出来的两条；晚加载的同名旧歌、别处的歌都不认", rc == 0 and sorted(ids) == ["11111111", "22222222"], (rc, rep))
        check(f"{where}：积分比歌晚更新也读得准，记进 takes.csv", rep.get("credits_used") == 20 and table.read_text(encoding="utf-8-sig").count("via ego lite") == 2, rep)
        table.unlink()
        rc, rep, s = run("create", "?mode=silent", "--wait", "4")
        check(f"{where}：等不到新歌就停，不点第二次", rc == 1 and rep.get("pressed_create") and rep.get("clips") == [], (rc, rep))
        # stopped after the click: always said, never lost, and `collect` picks it up without another click
        n = len(sess)
        rc, _, _ = run("create", "?d=1", "--wait", "3")
        check(f"{where}：上次的结果没记下来，再跑 create 不开页面、不再点", rc == 3 and len(sess) == n and "ego collect" in log.read_text(encoding="utf-8")[-300:], log.read_text(encoding="utf-8")[-300:])
        rc, rep, s = run("collect", "?made=1")
        check(f"{where}：collect 补记那次的两条，不点创建", rc == 0 and table.is_file() and table.read_text(encoding="utf-8-sig").count("via ego lite") == 2 and "33333333" not in table.read_text(encoding="utf-8-sig"), log.read_text(encoding="utf-8")[-500:])
        rec = proj / "04_takes" / es.LAST_CREATE
        full = json.loads(rec.read_text(encoding="utf-8"))
        one = [c for c in full["clips"] if c["id"].startswith("11111111")]
        rec.write_text(json.dumps({**full, "clips": one}), encoding="utf-8")
        table.write_text("\n".join(x for x in table.read_text(encoding="utf-8-sig").splitlines() if "22222222" not in x) + "\n", encoding="utf-8-sig")
        rc, rep, s = run("collect", "?made=1&e=2")
        check(f"{where}：当时只看到一条，collect 能补上第二条", rc == 0 and table.read_text(encoding="utf-8-sig").count("via ego lite") == 2, log.read_text(encoding="utf-8")[-500:])
        rc, rep, s = run("collect", "?made=1&e=1")
        check(f"{where}：collect 再跑一次不重复记", rc == 0 and table.read_text(encoding="utf-8-sig").count("via ego lite") == 2, log.read_text(encoding="utf-8")[-500:])
        table.unlink()
        tail = lambda n=400: log.read_text(encoding="utf-8")[-n:]  # noqa: E731
        load = lambda: json.loads(rec.read_text(encoding="utf-8"))  # noqa: E731
        run("create", "?mode=silent&h=1", "--wait", "3")
        rc, _, _ = run("collect", "?h=2")
        check(f"{where}：刚点完几秒，没有新歌也不下“没生成”的结论", rc == 1 and "才算数" in tail() and es.unsettled(load()), tail())
        rec.write_text(json.dumps({**load(), "pressed_at": "2026-01-01T00:00:00+09:00"}), encoding="utf-8")
        rc, _, _ = run("collect", "?h=3&cr=2500")
        check(f"{where}：积分比点之前还多，看不出花没花，不下结论", rc == 1 and "看不出" in tail() and es.unsettled(load()), tail())
        rc, _, _ = run("collect", "?h=4")
        check(f"{where}：过了五分钟没有新歌、积分也没少，collect 说明那次没生成", rc == 0 and "没有生成" in tail() and not es.unsettled(load()), tail())
        run("create", "?mode=silent&k=1", "--wait", "3")
        es.record_clips(proj, [{"id": f"{x * 8}-{x * 4}-4{x * 3}-8{x * 3}-{x * 12}", "title": "彼岸 Test"} for x in "12"], load()["want"], {}, None)
        rc, _, _ = run("collect", "?made=1&k=2")
        check(f"{where}：那两首已经由别的途径记进表，collect 照样结清，不重复记", rc == 0 and not es.unsettled(load()) and table.read_text(encoding="utf-8-sig").count("via ego lite") == 2, tail())
        table.unlink()
        run("create", "?mode=silent&i=1", "--wait", "3")
        rc, _, _ = run("collect", "", "--ids", "https://suno.com/song/55555555-5555-4555-8555-555555555555")
        check(f"{where}：自己写明编号也能补记", rc == 0 and "web-55555555" in table.read_text(encoding="utf-8-sig"))
        table.unlink()
        rc, rep, s = run("create", "?none=1", "--wait", "3")
        check(f"{where}：没点成就不留“点过”的记录", not es.unsettled(load()))
        check(f"{where}：作品列表读不到，不点创建", rc == 1 and rep.get("pressed_create") is False and "--empty-list" in log.read_text(encoding="utf-8")[-400:], (rc, rep))
        rec0, wait0 = es.record_clips, es.CreateDriver.wait_clips
        # two runs at once: the second finds the first one's record where there was none, and does not press
        fill0 = es.CreateDriver.fill

        def meanwhile(self: Any, want: dict[str, Any]) -> list[str]:
            rec.write_text(json.dumps({"pressed_at": common.now_iso(), "title": want["title"], "known": [], "clips": []}), encoding="utf-8")
            return fill0(self, want)

        keep = rec.read_text(encoding="utf-8")
        es.CreateDriver.fill = meanwhile
        rc, rep, s = run("create", "?m=1", "--wait", "3")
        es.CreateDriver.fill = fill0
        check(f"{where}：填表时别处已经点过，这次不点", rc != 0 and rep.get("pressed_create") is False and "别处" in tail(), (rc, rep))
        n = len(sess)
        rec.write_text('{"pressed_at": "2026', encoding="utf-8")
        rc, _, _ = run("create", "?m=2")
        rc2, _, _ = run("collect", "?m=3")
        check(f"{where}：上次的记录坏了，create 和 collect 都说清楚，不崩也不点", rc == 3 and rc2 == 2 and len(sess) == n and "--ids" in tail(), (rc, rc2, tail()))
        rc, _, _ = run("collect", "", "--ids", "66666666-6666-4666-8666-666666666666")
        check(f"{where}：没有可用的记录也能用 --ids 照卡补记（自己点的创建走这条）", rc == 0 and "web-66666666" in table.read_text(encoding="utf-8-sig"), tail())
        rc, _, _ = run("collect", "", "--ids", "66666666-6666-4666-8666-666666666666,1234")
        check(f"{where}：--ids 有一个不完整就不记", rc == 2)
        rec.write_text(json.dumps({**json.loads(keep), "recorded": True, "clips": [{"id": "11111111-1111-4111-8111-111111111111", "title": "x"}, {"id": "22222222-2222-4222-8222-222222222222", "title": "x"}], "credits_used": 20}), encoding="utf-8")
        card.write_text(CARD.replace("Weirdness: 45", "Weirdness: 70"), encoding="utf-8")
        rc, _, _ = run("collect", "", "--ids", "77777777-7777-4777-8777-777777777777,88888888-8888-4888-8888-888888888888")
        rows = [x for x in table.read_text(encoding="utf-8-sig").splitlines() if "web-77777777" in x or "web-88888888" in x]
        check(f"{where}：上次 create 已经结清，自己点的新歌按现在的卡记，不套用上次的设置和积分", rc == 0 and len(rows) == 2 and all(",70," in x and "积分没读准" in x for x in rows), (rc, rows, tail()))
        card.write_text(CARD, encoding="utf-8")
        rc, _, _ = run("collect")
        check(f"{where}：自己点的已经记过，collect 不去列表里猜", rc == 0 and len(sess) == n and "已经记过" in tail(), tail())
        rec.unlink()
        rec1, es.record_clips = es.record_clips, lambda *_: (_ for _ in ()).throw(PermissionError(13, "Permission denied", "takes.csv"))
        run("collect", "", "--ids", "99999999-9999-4999-8999-999999999999")
        es.record_clips = rec1
        rc, _, _ = run("create", "?m=5")
        rc2, _, _ = run("collect")
        check(f"{where}：自己点的歌没写进表时，create 先停下，collect 能补上", rc == 3 and rc2 == 0 and len(sess) == n and "web-99999999" in table.read_text(encoding="utf-8-sig"), (rc, rc2, tail()))
        table.write_bytes("take_id,notes\na,副歌好\n".encode("gbk"))
        rc, _, _ = run("create", "?m=4")
        check(f"{where}：takes.csv 读不了，点创建之前就说，不开页面", rc == 2 and len(sess) == n and "CSV UTF-8" in tail(), tail())
        table.unlink()
        rec.write_text(keep, encoding="utf-8")

        def locked(*_: Any) -> Any:
            raise PermissionError(13, "Permission denied", "takes.csv")

        es.record_clips = locked
        rc, rep, s = run("create", "?f=1", "--wait", "40")
        es.record_clips = rec0
        said = log.read_text(encoding="utf-8")[-700:]
        check(f"{where}：takes.csv 被别的程序占着：先报出新歌编号，说明怎么补记", rc == 1 and "11111111-1111" in said and "ego collect" in said and rep.get("pressed_create"), said)
        n = len(sess)
        rc, rep, _ = run("collect")
        check(f"{where}：表能写了，collect 直接补记，不开页面", rc == 0 and len(sess) == n and table.read_text(encoding="utf-8-sig").count("via ego lite") == 2, log.read_text(encoding="utf-8")[-500:])

        def cut(*_: Any, **__: Any) -> Any:
            raise eb.EgoError("和 ego 的连接断了：测试")

        es.CreateDriver.wait_clips = cut
        rc, rep, s = run("create", "?g=1", "--wait", "4")
        es.CreateDriver.wait_clips = wait0
        check(f"{where}：点完创建后断线：写明已经点过，页面留着，不当成没点", rc == 4 and rep.get("pressed_create") is True and s.keep_page and "不要重跑 create" in log.read_text(encoding="utf-8")[-400:], (rc, rep))
        def stop(*_: Any, **__: Any) -> Any:
            raise KeyboardInterrupt

        es.CreateDriver.wait_clips = stop
        aside = len(list((proj / "04_takes").glob("ego-create-*.json")))
        rc, rep, s = run("create", "?j=1", "--wait", "4", "--again")
        es.CreateDriver.wait_clips = wait0
        check(f"{where}：点完以后按 Ctrl+C，也说明已经点过，旧记录另存一份", rc == 130 and rep.get("pressed_create") is True and s.keep_page and "不要重跑 create" in log.read_text(encoding="utf-8")[-400:]
              and len(list((proj / "04_takes").glob("ego-create-*.json"))) == aside + 1, (rc, rep))
        rc, rep, s = run("create", "?mode=captcha", "--wait", "8", "--again")
        check(f"{where}：出现人机验证就交给你", rc == 3 and s.handed_off and "人机验证" in rep.get("need_user", ""), (rc, rep))
        rec.write_text(json.dumps({**load(), "pressed_at": "2026-01-01T00:00:00+09:00"}), encoding="utf-8")
        rc, _, _ = run("collect", "?p=1")
        check(f"{where}：停在人机验证的那次，没有新歌也不说“没生成”", rc == 1 and "可能还开着" in tail() and es.unsettled(load()), tail())
    finally:
        es.open_session, es.CreateDriver.navigate, es.FORM_MEMORY = old, path0, mem0
        srv.shutdown()


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ego", action="store_true", help="另外在 ego lite 里用本地假页面跑一遍（会短暂开几个后台任务空间）")
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="ego-selftest-", ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        t_units(tmp)
        t_bridge()
        t_start()
        t_modes()
        if se.find_browser_optional():
            loc = Local(tmp).start()

            def make() -> Local:
                loc.keep_page = loc.handed_off = False
                loc.page.js("location.href = 'about:blank'")
                time.sleep(0.3)
                return loc

            try:
                t_form(make, tmp, "无头浏览器")
            finally:
                loc.s.close(quit_browser=True)
                time.sleep(0.5)
        else:
            print("[跳过] 没有 Chrome 或 Edge，表单流程没测")
        if a.ego:
            if eb.status()["running"]:
                t_form(lambda: LocalEgo("suno selftest form", errors=(se.BrowserError, se.UIError)).start(), tmp, "ego")
                check("ego：Studio 单轨导出全流程（本地假页面）", se._run_selftest(with_browser=True, browser_mode="ego") == 0)
            else:
                print("[跳过] ego lite 没开")
    print(f"ego 与表单自测: {N - BAD}/{N} 通过")
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
