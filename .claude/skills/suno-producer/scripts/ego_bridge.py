"""Bridge between the sp.py scripts and ego lite, the user's own logged-in browser (2026-12-22).

ego lite (a Chromium browser) ships a command line, `ego-browser nodejs`, that runs a JavaScript program with access to
the browser. This module keeps one such program alive for the length of a job and drives it over a loopback socket, so
the Python drivers (studio_export.py, ego_suno.py) work in the browser the user is already signed in to, in a background
task space of their own. The user's tabs, windows and focus are left alone.

    sess = EgoSession("suno studio export"); sess.start(url); sess.page.js("document.title"); sess.close()

EgoPage and EgoDownloads offer the same methods as studio_export.Page and Downloads, so a driver written for one works
with the other. Standard library only. No cookies, tokens, storage or network traffic are read, nothing about the
browser is disguised, and a captcha or a sign-in page is handed over to the user (hand_off).
"""
from __future__ import annotations

import contextlib
import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

EXE_REL = Path(".local") / "share" / "ego" / "active_version_dir" / "ego-browser.exe"
SHORTCUT_NAMES = ("ego (lite).lnk", "ego lite.lnk")
RC_NOT_CONNECTED = 5          # ego-browser exit code when ego lite itself is not running (measured, 0.6.5)
CONNECT_TIMEOUT_S = 25.0
INPUT_OPS = ("click", "key", "text", "paste")


class EgoError(Exception):
    """The bridge or ego lite could not do what was asked."""


class EgoNotRunning(EgoError):
    """ego-browser is installed, but ego lite is not open."""


class EgoUserControl(EgoError):
    """The user has taken over the task space: stop, do not work around it."""


# The program that runs inside ego-browser. It receives one JSON command per line and answers with one JSON line.
BRIDGE_JS = r"""
const net = await import("node:net");
const PORT = __PORT__, TOKEN = __TOKEN__, NAME = __NAME__, REUSE = __REUSE__;
let task = null, page = null, seq = 0;
const downloads = [];
const err = e => ({name: String((e && (e.code || e.name)) || "Error"), message: String((e && e.message) || e).slice(0, 600)});

async function open() {
  const spaces = await listTaskSpaces();
  let name = NAME;
  const mine = spaces.find(s => s.name === name);
  if (mine && mine.ownership !== "user" && mine.ownership !== "agentDelegatedToUser" && REUSE) {
    task = await useTaskSpace(name);
  } else {
    for (let i = 2; spaces.some(s => s.name === name); i++) name = `${NAME} ${i}`;
    task = await createTaskSpace(name);
  }
  const pages = await task.pages();
  page = pages.length ? pages[0] : await task.newPage();
  return {space: name, spaceId: task.spaceId, label: page.label};
}

// Downloads: one waiter at a time for the whole life of the program, so a finished capture leaves no second listener.
let want = 0, dir = "", looping = false;
async function listen() {
  if (looping) return;
  looping = true;
  try {
    while (true) {
      const d = await page.waitForEvent("download", {timeout: 6 * 3600 * 1000});
      if (want <= 0) continue;
      want--;
      const it = {n: ++seq, state: "begin", name: d.suggestedFilename(), url: ""};
      downloads.push(it);
      const p = `${dir}/ego-${it.n}`;
      d.saveAs(p).then(() => { it.path = p; it.state = "completed"; }, e => { it.state = "canceled"; it.error = err(e).message; });
    }
  } catch (e) { looping = false; }
}

const OPS = {
  open,
  goto: async a => { await page.goto(a.url); return {url: await page.url()}; },
  cdp: async a => page.cdp(a.method, a.params || {}, {timeout: a.timeout_ms || 30000}),
  click: async a => { await page.mouse.click(a.x, a.y, {label: a.label || "suno-producer"}); return true; },
  move: async a => { await page.mouse.move(a.x, a.y, {label: a.label || "suno-producer"}); return true; },
  key: async a => { await page.keyboard.press(a.chord); return true; },
  text: async a => { await page.keyboard.insertText(a.text); return true; },
  paste: async a => { await page.keyboard.paste(a.text); return true; },
  shot: async a => page.screenshot({path: a.path}),
  dl_arm: async a => { downloads.length = 0; dir = a.dir; want = a.count; listen(); return true; },
  dl_list: async () => downloads,
  dl_stop: async () => { want = 0; return true; },
  hand_off: async () => { await task.handOff(); return true; },
  finish: async a => { await task.finish({keep: a.keep ? [page.label] : []}); return true; },
};

// Commands run one after another, in the order they arrive: a slow click is never overtaken by the next one.
let chain = Promise.resolve();
const sock = net.connect(PORT, "127.0.0.1");
sock.setEncoding("utf8");
let buf = "";
await new Promise(done => {
  sock.on("connect", () => sock.write(JSON.stringify({token: TOKEN}) + "\n"));
  sock.on("error", done); sock.on("close", done);
  sock.on("data", chunk => {
    buf += chunk;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i); buf = buf.slice(i + 1);
      if (!line.trim()) continue;
      let m; try { m = JSON.parse(line); } catch { continue; }
      if (m.op === "quit") { sock.end(JSON.stringify({id: m.id, ok: true}) + "\n"); done(); return; }
      chain = chain.then(() => { const f = OPS[m.op]; if (!f) throw new Error("unknown op " + m.op); return f(m); })
        .then(v => sock.write(JSON.stringify({id: m.id, ok: true, value: v === undefined ? null : v}) + "\n"),
              e => sock.write(JSON.stringify({id: m.id, ok: false, error: err(e)}) + "\n"));
    }
  });
});
"""


# ------------------------------------------------------------------ finding and starting ego lite
def find_ego() -> str | None:
    """Path of the ego-browser command, or None when ego lite is not installed."""
    for cand in (os.environ.get("EGO_BROWSER_EXE", ""), shutil.which("ego-browser") or "", str(Path.home() / EXE_REL)):
        if cand and Path(cand).is_file():
            return cand
    return None


def find_shortcut() -> Path | None:
    """The desktop shortcut that opens ego lite with the user's own profile."""
    roots = [os.environ.get("PUBLIC", ""), os.environ.get("USERPROFILE", "")]
    for root in roots:
        for name in SHORTCUT_NAMES:
            p = Path(root) / "Desktop" / name if root else None
            if p and p.is_file():
                return p
    return None


def _run(args: list[str], timeout: float = 20.0, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    exe = find_ego()
    if not exe:
        raise EgoError("这台电脑没装 ego lite（找不到 ego-browser 命令）")
    try:
        # ego-browser prints script output on stderr when it is not on a terminal, so the two streams are read as one
        return subprocess.run([exe, *args], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise EgoError(f"ego-browser {args[0]} 超过 {timeout:.0f} 秒没有返回") from exc


def status() -> dict[str, Any]:
    """{'installed', 'running', 'version', 'exe', 'shortcut', 'why'}; asks ego lite, opens nothing."""
    exe = find_ego()
    out: dict[str, Any] = {"installed": bool(exe), "running": False, "version": "", "exe": exe or "",
                           "shortcut": str(find_shortcut() or ""), "why": ""}
    if not exe:
        out["why"] = "找不到 ego-browser 命令"
        return out
    try:
        v = _run(["--version"])
        out["version"] = (v.stdout.splitlines() or [""])[0].replace("ego-browser", "").strip()
        r = _run(["nodejs"], stdin="console.log('spaces ' + (await listTaskSpaces()).length)")
        out["running"] = r.returncode == 0 and "spaces " in r.stdout
        if not out["running"]:
            out["why"] = "ego lite 没开" if r.returncode == RC_NOT_CONNECTED else r.stdout.strip()[:200]
    except EgoError as exc:
        out["why"] = str(exc)
    return out


def open_ego(wait_s: float = 30.0) -> bool:
    """Open ego lite through its desktop shortcut and explorer.exe, never by starting ego.exe from this process: from an
    elevated shell that can lose the user's profile."""
    if status()["running"]:
        return True
    lnk = find_shortcut()
    if not lnk or os.name != "nt":
        return False
    subprocess.Popen(["explorer.exe", str(lnk)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(1.5)
        if status()["running"]:
            return True
    return False


# ------------------------------------------------------------------ the bridge
class EgoBridge:
    """One running ego-browser program and the socket to it."""

    def __init__(self, name: str, reuse: bool = True, exe: str | None = None):
        self.name, self.reuse = name, reuse
        self.exe = exe or find_ego()
        self.proc: subprocess.Popen[bytes] | None = None
        self.sock: socket.socket | None = None
        self.space: dict[str, Any] = {}
        self._id = 0
        self._lock = threading.Lock()
        self._waiting: dict[int, queue.Queue] = {}
        self._out: list[str] = []
        self.dead: str = ""
        self.stuck: str = ""              # an input command that never answered: nobody knows whether it happened
        self.user_control = False         # the user holds the task space now: nothing more is sent to it

    def start(self) -> "EgoBridge":
        if not self.exe:
            raise EgoError("这台电脑没装 ego lite（找不到 ego-browser 命令）")
        token = secrets.token_hex(16)
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        srv.settimeout(0.5)
        js = (BRIDGE_JS.replace("__PORT__", str(srv.getsockname()[1])).replace("__TOKEN__", json.dumps(token))
              .replace("__NAME__", json.dumps(self.name, ensure_ascii=True)).replace("__REUSE__", "true" if self.reuse else "false"))
        flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
        self.proc = subprocess.Popen([self.exe, "nodejs"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, creationflags=flags)
        assert self.proc.stdin is not None
        self.proc.stdin.write(js.encode("utf-8"))
        self.proc.stdin.close()
        threading.Thread(target=self._drain, daemon=True).start()
        try:
            self.sock, rest = self._accept(srv, token)
        except BaseException:
            self._kill()
            raise
        finally:
            srv.close()
        threading.Thread(target=self._loop, args=(rest,), daemon=True).start()
        try:
            self.space = self.call("open", timeout=30)
        except BaseException:
            if not self.user_control:
                with contextlib.suppress(EgoError):       # the space may exist even though the answer never came
                    self.call("finish", timeout=6, keep=False)
            self.close()                  # the helper is connected but has no page: do not leave it running
            raise
        return self

    def _drain(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        for raw in self.proc.stdout:
            self._out.append(raw.decode("utf-8", "replace").rstrip())
            del self._out[:-40]

    def _accept(self, srv: socket.socket, token: str) -> tuple[socket.socket, bytes]:
        """Take the one connection that knows the token; anything else on this port is dropped."""
        t0 = time.time()
        while time.time() - t0 < CONNECT_TIMEOUT_S:
            try:
                conn, _ = srv.accept()
            except (TimeoutError, socket.timeout):
                assert self.proc is not None
                rc = self.proc.poll()
                if rc is not None:
                    time.sleep(0.2)
                    text = " ".join(self._out)[-300:]
                    if rc == RC_NOT_CONNECTED or "bootstrap" in text:
                        raise EgoNotRunning("ego lite 没开，连不上")
                    raise EgoError(f"ego-browser 提前退出（{rc}）：{text}")
                continue
            conn.settimeout(5)
            buf = b""
            with contextlib.suppress(OSError):
                while b"\n" not in buf and len(buf) < 4096:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
            line, _, rest = buf.partition(b"\n")
            ok = False
            with contextlib.suppress(ValueError, AttributeError):
                ok = secrets.compare_digest(str(json.loads(line.decode("utf-8")).get("token", "")), token)
            if ok:
                conn.settimeout(None)
                return conn, rest
            conn.close()
        raise EgoError(f"ego-browser {CONNECT_TIMEOUT_S:.0f} 秒内没有连回来")

    def _loop(self, rest: bytes) -> None:
        buf = rest
        try:
            assert self.sock is not None
            while True:
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    if not line.strip():
                        continue
                    msg = json.loads(line.decode("utf-8"))
                    q = self._waiting.pop(msg.get("id"), None)
                    if q is not None:
                        q.put(msg)
                chunk = self.sock.recv(1 << 16)
                if not chunk:
                    raise EgoError("连接已关闭")
                buf += chunk
        except Exception as exc:  # noqa: BLE001
            self.dead = str(exc) or type(exc).__name__
            for q in list(self._waiting.values()):
                q.put({"ok": False, "error": {"name": "Closed", "message": f"和 ego 的连接断了：{self.dead}"}})
            self._waiting.clear()

    def call(self, op: str, timeout: float = 35.0, **args: Any) -> Any:
        if self.dead or self.sock is None:
            raise EgoError(f"和 ego 的连接断了：{self.dead or '还没连上'}")
        if self.user_control and op != "quit":       # also when a caller swallowed the first notice
            raise EgoUserControl("你已经接手了 ego 里的这个任务，脚本不再动它")
        if self.stuck and op not in ("finish", "hand_off", "quit"):
            raise EgoError(f"上一步 {self.stuck} 没有回音，不知道做没做成，后面的不再做")
        with self._lock:
            self._id += 1
            mid = self._id
            q: queue.Queue = queue.Queue(maxsize=1)
            self._waiting[mid] = q
            try:
                self.sock.sendall((json.dumps({"id": mid, "op": op, **args}, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError as exc:
                self._waiting.pop(mid, None)
                raise EgoError(f"发给 ego 失败：{exc}") from exc
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty as exc:
            self._waiting.pop(mid, None)
            if op in INPUT_OPS:
                self.stuck = op
            raise EgoError(f"ego 执行 {op} 超过 {timeout:.0f} 秒没有返回") from exc
        if msg.get("ok"):
            return msg.get("value")
        e = msg.get("error") or {}
        text = f"{e.get('name', '')}: {e.get('message', '')}".strip(": ")
        low = text.lower()
        if any(k in low for k in ("user_control", "user control", "user now controls", "taken over", "delegated")):
            self.user_control = True
            if "permission prompt" in low or "device chooser" in low:
                raise EgoUserControl("ego 里弹出了浏览器权限提示，要你在 ego 里处理；脚本停下，不替你点")
            raise EgoUserControl(f"你已经接手了 ego 里的这个任务，脚本停下：{text[:200]}")
        raise EgoError(text[:400])

    def close(self) -> None:
        if self.sock is not None and not self.dead:
            with contextlib.suppress(Exception):
                self.call("quit", timeout=3)
        with contextlib.suppress(Exception):
            if self.sock is not None:
                self.sock.close()
        self._kill()

    def _kill(self) -> None:
        if self.proc is None:
            return
        try:
            self.proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(Exception):      # only the helper process this object started, never ego lite itself
                self.proc.terminate()
                self.proc.wait(timeout=3)


class EgoPage:
    """The page of a bridge, with the methods studio_export.Page has."""

    def __init__(self, bridge: EgoBridge, errors: tuple[type[Exception], type[Exception]] = (EgoError, EgoError)):
        self.b = bridge
        self.browser_error, self.ui_error = errors
        self.tid = str(bridge.space.get("label") or "p1")

    def _op(self, op: str, timeout: float = 35.0, **a: Any) -> Any:
        try:
            return self.b.call(op, timeout=timeout, **a)
        except EgoUserControl:
            raise
        except EgoError as exc:
            if self.browser_error is EgoError:
                raise
            raise self.browser_error(str(exc)) from exc

    def detach(self) -> None:
        return None

    def main_frame_id(self) -> str | None:
        return None                  # ego reports only this page's own downloads, so there is nothing to tell apart

    def call(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        if method == "Page.navigate":
            url = str((params or {}).get("url") or "")
            try:
                self._op("goto", timeout=max(timeout, 60.0), url=url)
            except self.browser_error as exc:
                return {"errorText": str(exc)[:200]}
            return {}
        return self._op("cdp", timeout=timeout + 5, method=method, params=params or {}, timeout_ms=int(timeout * 1000)) or {}

    def js(self, expr: str, timeout: float = 30.0) -> Any:
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
        ex = r.get("exceptionDetails")
        if ex:
            desc = (ex.get("exception") or {}).get("description") or ex.get("text") or "JS 出错"
            raise self.ui_error(desc.splitlines()[0][:240])
        return (r.get("result") or {}).get("value")

    def mouse_click(self, x: float, y: float, label: str = "") -> None:
        self._op("click", x=x, y=y, label=label)

    def mouse_move(self, x: float, y: float) -> None:
        self._op("move", x=x, y=y)

    def press(self, name: str) -> None:
        self._op("key", chord=name)

    def select_all(self) -> None:
        self._op("key", chord="ControlOrMeta+A")

    def insert_text(self, text: str) -> None:
        self._op("text", text=text)

    def paste(self, text: str) -> None:
        self._op("paste", text=text)

    def screenshot(self, path: Path | str) -> str:
        return str(self._op("shot", path=str(path).replace("\\", "/")))


class EgoDownloads:
    """Files the page downloads, with the capture/wait pair of studio_export.Downloads.

    One click, one file. When a page starts a second download from the same click, the browser asks for permission and
    ego hands the space to the user (measured 2026-12-22), so ONE_PER_CLICK tells the drivers to fetch formats in turn.
    """

    ONE_PER_CLICK = True

    def __init__(self, bridge: EgoBridge, not_ready: type[Exception] = EgoError, error: type[Exception] = EgoError):
        self.b, self.not_ready, self.error = bridge, not_ready, error

    def detach(self) -> None:
        return None

    def _call(self, op: str, **a: Any) -> Any:
        try:
            return self.b.call(op, **a)
        except EgoUserControl:
            raise
        except EgoError as exc:
            if self.error is EgoError:
                raise
            raise self.error(str(exc)) from exc

    @contextlib.contextmanager
    def capture(self, folder: Path, restore: bool = False, owner_frame_id: str | None = None, expect: int = 4):
        folder.mkdir(parents=True, exist_ok=True)
        self._call("dl_arm", dir=str(folder).replace("\\", "/"), count=expect)
        try:
            yield self
        finally:
            with contextlib.suppress(EgoError):
                self.b.call("dl_stop")

    def wait(self, expect: int, timeout: float, folder: Path, start_timeout: float = 45.0,
             next_start_timeout: float = 120.0) -> list[dict[str, Any]]:
        t0 = last = time.time()
        seen = (0, 0)
        while True:
            items = self._call("dl_list") or []
            done = [i for i in items if i.get("state") in ("completed", "canceled")]
            now = time.time()
            if (len(items), len(done)) != seen:
                seen, last = (len(items), len(done)), now
            if len(done) >= expect and len(done) == len(items):
                break
            if items and len(done) == len(items) and now - last >= next_start_timeout:
                break
            if not items and now - t0 >= min(timeout, start_timeout):
                raise self.not_ready(f"点击下载后 {min(timeout, start_timeout):.0f}s 内未收到本页下载事件，可能仍在准备")
            if now - t0 >= timeout:
                break
            time.sleep(0.4)
        return [{"guid": f"ego-{i['n']}", "path": i.get("path") or str(folder / f"ego-{i['n']}"), **i} for i in items]


class EgoSession:
    """studio_export.Session for ego lite: .page, .downloads, .close()."""

    actual_mode = "ego"
    reused_browser = True
    running_headless = False

    def __init__(self, name: str = "suno-producer", *, errors: tuple[type[Exception], type[Exception]] = (EgoError, EgoError),
                 not_ready: type[Exception] = EgoError, reuse: bool = False):
        self.bridge = EgoBridge(name, reuse=reuse)
        self.errors, self.not_ready = errors, not_ready
        self.page: EgoPage | None = None
        self.downloads: EgoDownloads | None = None
        self.keep_page = False
        self.handed_off = False

    def start(self, start_url: str = "") -> "EgoSession":
        self.bridge.start()               # cleans up after itself when it fails
        self.page = EgoPage(self.bridge, self.errors)
        self.downloads = EgoDownloads(self.bridge, self.not_ready, self.errors[0])
        if start_url:
            r = self.page.call("Page.navigate", {"url": start_url}, timeout=60)
            if r.get("errorText"):
                self.close()
                raise self.errors[0](f"打不开 {start_url}: {r['errorText']}")
        return self

    def hand_off(self) -> bool:
        """Give the page to the user (captcha, sign-in). The page stays open in ego lite, also when the hand-over itself
        fails: then this returns False and close() ends the job without closing the page."""
        self.keep_page = True
        if self.bridge.user_control:
            self.handed_off = True        # already theirs
            return True
        with contextlib.suppress(EgoError):
            self.bridge.call("hand_off", timeout=10)
            self.handed_off = True
        return self.handed_off

    def close(self, quit_browser: bool = False) -> None:
        """Close this job's own page and task space. ego lite itself always stays open, and a space the user has taken
        over is left exactly as it is."""
        if not self.handed_off and not self.bridge.user_control and not self.bridge.dead:
            with contextlib.suppress(EgoError):
                self.bridge.call("finish", timeout=15, keep=self.keep_page)
        self.bridge.close()
