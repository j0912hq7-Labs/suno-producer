"""Keep Claude in Chrome on this computer.

Since 2026-11-12 (no blocking hooks) this is no longer a hook; current installs have no such entry
(retired). Its device logic now backs the report-only command `sp.py device` (main below), which chrome-operator.md
runs before touching suno.com: it shows this computer's name, the browser paired in the Claude desktop app, and the
deviceIds seen here before, and, given the JSON of list_connected_browsers, says whether the browser in use is on this
computer. It never blocks. The pre/post hook functions are kept for that verdict logic and its tests.

History:

One account can have browsers on several computers connected, and a session may silently act in any of them.
That can send a whole session of clicks and downloads to the wrong computer. A rule in a document can be forgotten,
so this guard used to enforce it:

  post  after list_connected_browsers: record whether the browser in use has onThisComputer: true.
        after select_browser / switch_browser: forget the result, the target just changed.
  pre   before any other Claude in Chrome tool: block unless this session has a fresh, positive result.

Single browser (2026-11-12): in the versions tried, list_connected_browsers only reports onThisComputer when two or
more browsers are connected. With only the user's own browser connected the field is simply absent, and the old rule blocked the safest case every time. When exactly
one browser is listed and the field is absent, it passes only with local evidence: its deviceId was seen with
onThisComputer: true before (kept in <state>-known.json), or it is the browser paired in the Claude desktop app
(claude_desktop_config.json chromeExtension.pairedDeviceId) and the pairing name equals this computer's name.
With two or more browsers the rule is unchanged: only onThisComputer: true passes.

isLocal is ignored on purpose: it only means the operating system matches. Standard library only, run with python -I.
Exit code 2 from `pre` is what blocks the tool. Anything unreadable blocks too.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import time
from pathlib import Path

PREFIX = "mcp__claude-in-chrome__"
LIST = "list_connected_browsers"
SWITCH = {"select_browser", "switch_browser"}
EXEMPT = {LIST} | SWITCH
TTL_S = 30 * 60
STATE = Path(os.environ.get("CHROME_GUARD_STATE") or Path(__file__).resolve().parents[3] / "chrome-device-state.json")


def _from_text(text: str):
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\[\s*\{", text):
        try:
            value, _ = decoder.raw_decode(text[m.start():])
        except ValueError:
            continue
        yield from devices(value)


def devices(obj):
    """Device records from a tool response, whatever wraps them (plain list, content blocks, JSON inside text)."""
    if isinstance(obj, dict):
        if "deviceId" in obj:
            yield obj
        else:
            for v in obj.values():
                yield from devices(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from devices(v)
    elif isinstance(obj, str):
        yield from _from_text(obj)


def known_path(state_path: Path) -> Path:
    p = Path(state_path)
    return p.with_name(p.stem + "-known.json")


def read_known(path: Path) -> dict:
    """deviceIds that Claude itself once reported with onThisComputer: true, with the last time seen."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def remember_local(path: Path, device_id: str, now: float) -> None:
    known = read_known(path)
    known[device_id] = now
    try:
        Path(path).write_text(json.dumps(known, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def desktop_configs() -> list[Path]:
    if os.environ.get("CHROME_GUARD_DESKTOP_CONFIG"):
        return [Path(os.environ["CHROME_GUARD_DESKTOP_CONFIG"])]
    found: list[Path] = []
    if os.environ.get("LOCALAPPDATA"):
        found += sorted(Path(os.environ["LOCALAPPDATA"], "Claude-Data").glob("*/claude_desktop_config.json"))
    if os.environ.get("APPDATA"):
        found.append(Path(os.environ["APPDATA"], "Claude", "claude_desktop_config.json"))
    return found


def paired_device() -> tuple[str, str] | None:
    """(deviceId, name) of the browser the user paired in the Claude desktop app, if any."""
    for path in desktop_configs():
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(cfg, dict):
            continue
        prefs = cfg.get("preferences") if isinstance(cfg.get("preferences"), dict) else {}
        for ext in (prefs.get("chromeExtension"), cfg.get("chromeExtension")):  # desktop app 5.x keeps it under preferences
            if isinstance(ext, dict) and ext.get("pairedDeviceId"):
                return str(ext["pairedDeviceId"]), str(ext.get("pairedDeviceName") or "")
    return None


def this_computer() -> str:
    try:
        host = socket.gethostname()
    except OSError:
        host = ""
    return (os.environ.get("CHROME_GUARD_COMPUTERNAME") or os.environ.get("COMPUTERNAME") or host or "").strip()


def verdict(devs: list[dict], paired: tuple[str, str] | None = None, host: str = "",
            known: dict | None = None) -> tuple[bool, dict | None, str]:
    """(ok, device in use, text). text is why it failed, or, when it passed on local evidence, what that evidence was."""
    uniq: dict[str, dict] = {}
    for d in devs:
        key = str(d.get("deviceId"))
        if key not in uniq or d.get("inUse") is True:
            uniq[key] = d
    devs = list(uniq.values())
    if not devs:
        return False, None, "没有读到设备列表"
    used = [d for d in devs if d.get("inUse") is True]
    if len(used) != 1:
        return False, None, "这个会话还没有选定浏览器"
    d = used[0]
    if d.get("onThisComputer") is True:
        return True, d, ""
    name = d.get("name", "?")
    if len(devs) == 1 and "onThisComputer" not in d:
        dev_id = str(d.get("deviceId") or "")
        lead = "只连着一个浏览器（这时 Claude 不给出 onThisComputer）"
        if dev_id and known and dev_id in known:
            return True, d, f"{lead}；{name} 的设备号以前被 Claude 确认在这台电脑上，按本机放行"
        if dev_id and paired and paired[0] == dev_id and host and paired[1].strip().lower() == host.strip().lower():
            return True, d, f"{lead}；它是 Claude 应用里配对过的本机浏览器（{paired[1]}），按本机放行"
        return False, d, (f"{lead}，而 {name} 既不是 Claude 应用里配对过的本机浏览器，也没有被确认过在这台电脑上，"
                          "不能确定它在本机")
    return False, d, f"正在使用的浏览器 {name} 不在这台电脑上"


def read_state(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(path: Path, state: dict) -> None:
    Path(path).write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def pre(payload: dict, path: Path, now: float) -> str | None:
    """None lets the tool run; a string is why it was blocked."""
    tool = str(payload.get("tool_name", ""))
    if not tool.startswith(PREFIX) or tool[len(PREFIX):] in EXEMPT:
        return None
    s = read_state(path)
    if not s.get("ok"):
        why = s.get("reason") or "这个会话还没有确认设备"
    elif s.get("session_id") != payload.get("session_id"):
        why = "这是新会话，要重新确认设备"
    elif now - float(s.get("checked_at", 0)) > TTL_S:
        why = "设备确认已过期"
    else:
        return None
    return (f"已拦截 {tool}：{why}。先调用 {LIST}，只有 inUse 的浏览器同时 onThisComputer: true 才能继续。"
            "不满足时停下，把设备列表告诉用户，由用户决定是否 select_browser；不要换别的工具绕过。")


def post(payload: dict, path: Path, now: float) -> str | None:
    """Record the check. A string goes back to Claude as context."""
    tool = str(payload.get("tool_name", ""))
    name = tool[len(PREFIX):] if tool.startswith(PREFIX) else ""
    base = {"session_id": payload.get("session_id"), "checked_at": now}
    if name in SWITCH:
        write_state(path, {**base, "ok": False, "reason": "刚切换过浏览器，要重新确认设备"})
        return "浏览器刚切换过，操作前要重新调用 list_connected_browsers。"
    if name != LIST:
        return None
    kp = known_path(path)
    try:
        paired = paired_device()
    except Exception:  # a broken config must not unblock anything; it only removes one kind of evidence
        paired = None
    ok, device, text = verdict(list(devices(payload.get("tool_response"))), paired, this_computer(), read_known(kp))
    if ok and device and device.get("onThisComputer") is True and device.get("deviceId"):
        remember_local(kp, str(device["deviceId"]), now)
    write_state(path, {**base, "ok": ok, "reason": "" if ok else text, "basis": text if ok else "",
                       "device_id": (device or {}).get("deviceId"), "device_name": (device or {}).get("name")})
    if ok:
        return text or None
    return f"{text}。不要操作这个浏览器，先告诉用户。"


def hook_main() -> int:
    """Retired hook entry (2026-11-12: no blocking). An old settings.json entry that still calls this must not block
    anything: it drains the payload, prints a notice and exits 0. Delete the entry from settings.json if an old install still has it.
    The pre()/post() verdict functions above stay for `sp.py device` and their tests."""
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.stdin.buffer.read()
    except (OSError, ValueError):
        pass
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    print(f"chrome_device_guard {mode or ''} 已停用（2026-11-12 起的本项目约定：不拦截）。改用只报告的 sp.py device；"
          "这条 hook 记录可以从 .claude/settings.json 里删掉。", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    """sp.py device [--browsers FILE|-]: report only, never blocks."""
    import argparse

    ap = argparse.ArgumentParser(description="本机浏览器核对（只报告，不拦截）")
    ap.add_argument("--browsers", help="list_connected_browsers 返回的 JSON 文件；写 - 从标准输入读")
    args = ap.parse_args(argv)
    host = this_computer()
    try:
        paired = paired_device()
    except Exception as e:  # a broken desktop config only removes one kind of evidence
        paired, note = None, f"（读 Claude 桌面配置出错：{e}）"
    else:
        note = ""
    known = read_known(known_path(STATE))
    print(f"这台电脑: {host or '未知'}")
    print(f"Claude 应用里配对的浏览器: {paired[0] + '（' + paired[1] + '）' if paired else '没找到'}{note}")
    print(f"以前在这台电脑上确认过的 deviceId: {', '.join(known) if known else '无'}")
    if not args.browsers:
        print("要判断正在用的浏览器：把 list_connected_browsers 的结果存成 JSON，用 --browsers 传进来。")
        return 0
    raw = sys.stdin.read() if args.browsers == "-" else Path(args.browsers).read_text(encoding="utf-8-sig")
    try:
        obj = json.loads(raw)
    except ValueError:
        obj = raw
    ok, device, text = verdict(list(devices(obj)), paired, host, known)
    print(("是本机浏览器：" if ok else "不是本机浏览器或无法确认：") + (text or ""))
    if ok and device and device.get("onThisComputer") is True and device.get("deviceId"):
        remember_local(known_path(STATE), str(device["deviceId"]), time.time())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(hook_main())
