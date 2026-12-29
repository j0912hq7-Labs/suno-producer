#!/usr/bin/env python3
"""在看不见的桌面上跑一个带窗口的程序（现在只有 REAPER 用）：窗口开在另一个桌面，不出现在用户屏幕上，也不抢焦点。

run(命令, 超时秒数, cwd) 返回 {returncode, timed_out, windows, hidden, pid}：
  windows  超时的时候那个桌面上开着的窗口标题，用来说明卡在哪个弹窗上
  hidden   真的藏起来了没有。建不了桌面时改成最小化启动、不激活，这一项是 False
超时只结束自己启动的进程和它的子进程。不是 Windows 时照常启动。

做法：CreateDesktopW 建一个只有自己用的桌面，CreateProcessW 的 STARTUPINFO.lpDesktop 指过去（Python 的 subprocess 不支持这个字段）。
"""
from __future__ import annotations

import itertools
import os
import subprocess
import sys
import time

_COUNT = itertools.count(1)
_STILL_ACTIVE, _WAIT_TIMEOUT, _GENERIC_ALL = 259, 0x102, 0x10000000


def _api():
    import ctypes
    from ctypes import wintypes as w

    class Startup(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), *((n, w.DWORD) for n in ("x", "y", "cx", "cy", "ccx", "ccy", "fill", "flags")),
                    ("show", w.WORD), ("cb2", w.WORD), ("reserved2", ctypes.c_void_p), ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]

    class Info(ctypes.Structure):
        _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]

    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    each = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u.CreateDesktopW.restype, u.CreateDesktopW.argtypes = w.HANDLE, [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
    u.CloseDesktop.argtypes, u.EnumDesktopWindows.argtypes = [w.HANDLE], [w.HANDLE, each, w.LPARAM]
    k.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(Startup), ctypes.POINTER(Info)]
    k.WaitForSingleObject.argtypes, k.GetExitCodeProcess.argtypes, k.CloseHandle.argtypes = [w.HANDLE, w.DWORD], [w.HANDLE, ctypes.POINTER(w.DWORD)], [w.HANDLE]
    return ctypes, w, u, k, each, Startup, Info


def titles(desktop=None) -> list[str]:
    """一个桌面上看得见、有标题的窗口。不给桌面就是用户正在用的那个。"""
    ctypes, w, u, _, each, _, _ = _api()
    out: list[str] = []

    @each
    def add(h, _):
        if u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(h, b, 512)
            if b.value.strip():
                out.append(b.value.strip())
        return True

    u.EnumDesktopWindows(desktop, add, 0)
    return list(dict.fromkeys(out))


def _kill(pid: int) -> None:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)


def _plain(cmd: list[str], timeout: float, cwd: str | None) -> dict:
    si = None
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags, si.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 7  # 最小化，不激活
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=cwd, startupinfo=si)
    try:
        return {"returncode": p.wait(timeout=timeout), "timed_out": False, "windows": [], "hidden": False, "pid": p.pid}
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            _kill(p.pid)
        else:
            p.kill()
        p.wait()
        return {"returncode": None, "timed_out": True, "windows": [], "hidden": False, "pid": p.pid}


def run(cmd, timeout: float, cwd=None) -> dict:
    cmd, cwd = [str(c) for c in cmd], str(cwd) if cwd else None
    if sys.platform != "win32":
        return _plain(cmd, timeout, cwd)
    ctypes, w, u, k, _, Startup, Info = _api()
    name = f"suno-quiet-{os.getpid()}-{next(_COUNT)}"
    desk = u.CreateDesktopW(name, None, None, 0, _GENERIC_ALL, None)
    if not desk:
        return _plain(cmd, timeout, cwd)
    try:
        si, pi = Startup(), Info()
        si.cb, si.desktop = ctypes.sizeof(Startup), name
        if not k.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd)), None, None, False, 0, None, cwd, ctypes.byref(si), ctypes.byref(pi)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            end = time.monotonic() + timeout
            while k.WaitForSingleObject(pi.process, 100) == _WAIT_TIMEOUT:
                if time.monotonic() > end:
                    seen = titles(desk)
                    _kill(pi.pid)
                    k.WaitForSingleObject(pi.process, 30000)
                    return {"returncode": None, "timed_out": True, "windows": seen, "hidden": True, "pid": pi.pid}
            code = w.DWORD()
            k.GetExitCodeProcess(pi.process, ctypes.byref(code))
            return {"returncode": ctypes.c_int32(code.value).value, "timed_out": False, "windows": [], "hidden": True, "pid": pi.pid}
        finally:
            k.CloseHandle(pi.thread)
            k.CloseHandle(pi.process)
    finally:
        u.CloseDesktop(desk)
