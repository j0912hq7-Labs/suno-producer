"""Probe the machine: Python, ffmpeg, packages, DAW, VST3 plugins, hardware. Read-only.

Every package is really imported once, each in its own child process, because an installed package can still be
unusable: Windows Smart App Control refuses unsigned native modules, and which ones it refuses changes from day to
day. Each package is reported as 可用 / 已安装但被拦截 / 已安装但导入失败 / 未安装. Only the required group decides
whether the environment passes. Probing a package Smart App Control refuses may itself add a CodeIntegrity event.
"""
from __future__ import annotations

import argparse
import ctypes
import importlib.metadata as md
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from common import SUNO_ROOT, find_tool, now_iso, run, write_json

SCRIPTS_DIR = Path(__file__).resolve().parent
# distribution name -> import name
REQUIRED = {"numpy": "numpy", "scipy": "scipy", "soundfile": "soundfile", "pyloudnorm": "pyloudnorm", "PyYAML": "yaml"}
OPTIONAL = {"soxr": "soxr", "matchering": "matchering", "faster-whisper": "faster_whisper"}
NOT_USED = {"numba": "numba", "pandas": "pandas", "librosa": "librosa", "pedalboard": "pedalboard"}  # reported only
OTHER_PKGS = ["demucs", "torch", "basic-pitch", "noisereduce"]  # version only; importing torch is slow
LABEL = {"ok": "可用", "blocked": "已安装但被拦截", "broken": "已安装但导入失败", "missing": "未安装"}
# Test hook: SUNO_SIMULATE_BLOCK=numba,pandas makes those imports fail with the Code Integrity message. Self-test only.
_BLOCK_TEXT = "ImportError: DLL load failed while importing _helperlib: 애플리케이션 제어 정책에서 이 파일을 차단했습니다."

PLUGIN_PATTERNS = {
    "iZotope Ozone": r"ozone",
    "iZotope RX": r"(^|[^a-z])rx[ _-]?\d",
    "iZotope Nectar": r"nectar",
    "FabFilter Pro-Q": r"pro-?q",
    "FabFilter Pro-L": r"pro-?l",
    "FabFilter Pro-C": r"pro-?c",
    "FabFilter Pro-MB": r"pro-?mb",
    "FabFilter Pro-DS": r"pro-?ds",
    "Melodyne": r"melodyne",
    "Soothe2": r"soothe",
    "Valhalla": r"valhalla",
    "Kontakt": r"kontakt",
    "Youlean Loudness Meter": r"youlean",
    "Voxengo SPAN": r"span",
}


def classify(returncode: int, stderr: str) -> str:
    from sac_compat import is_blocked_message

    if returncode == 0:
        return "ok"
    return "blocked" if is_blocked_message(stderr) else "broken"


def _import_code(dist: str, module: str) -> str:
    simulated = {m.strip() for m in os.environ.get("SUNO_SIMULATE_BLOCK", "").split(",") if m.strip()}
    if module in simulated or dist in simulated:
        return f"raise ImportError({_BLOCK_TEXT!r})"
    if dist == "matchering":  # the way the scripts import it: without pandas / numba
        return f"import sys; sys.path.insert(0, {str(SCRIPTS_DIR)!r}); import sac_compat; sac_compat.import_matchering()"
    return f"import {module}"


def _decode(raw: bytes) -> str:
    """UTF-8 first; if that fails, the ANSI code page (a message Windows itself printed before Python took over)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        import locale

        return raw.decode(locale.getpreferredencoding(False) or "mbcs", errors="replace")


def import_status(dist: str, module: str, timeout: float = 180.0) -> dict:
    try:
        version = md.version(dist)
    except md.PackageNotFoundError:
        version = None
    simulated = dist in os.environ.get("SUNO_SIMULATE_BLOCK", "") or module in os.environ.get("SUNO_SIMULATE_BLOCK", "")
    if version is None and not simulated:
        return {"status": "missing", "label": LABEL["missing"], "version": None, "error": None}
    try:
        # -X utf8: otherwise a child without a console writes the Windows error text in the ANSI code page (cp949 on
        # Korean Windows), and the Smart App Control message would no longer be recognisable
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", _import_code(dist, module)], capture_output=True, timeout=timeout)
        stderr = _decode(r.stderr)
        status = classify(r.returncode, stderr)
        err = None if status == "ok" else ((stderr.strip().splitlines() or ["?"])[-1])[:300]
    except subprocess.TimeoutExpired:
        status, err = "broken", f"导入超过 {timeout:.0f} 秒没有结束"
    return {"status": status, "label": LABEL[status], "version": version, "error": err}


def smart_app_control() -> str:
    """off / on / evaluation / unknown, from the registry value Windows keeps for Smart App Control."""
    if os.name != "nt":
        return "n/a"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\CI\Policy") as k:
            v, _ = winreg.QueryValueEx(k, "VerifiedAndReputablePolicyState")
        return {0: "off", 1: "on", 2: "evaluation"}.get(int(v), f"unknown({v})")
    except OSError:
        return "unknown"


def ram_gb() -> float | None:
    if os.name != "nt":
        return None

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
    return round(st.ullTotalPhys / 1024**3, 1)


def gpus() -> list[str]:
    names: list[str] = []
    if os.name == "nt":
        try:
            r = run(
                ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }"],
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):  # no powershell on PATH, or it hangs: informational only
            return names
        names = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    return names


def pkg_versions(names) -> dict:
    out = {}
    for n in names:
        try:
            out[n] = md.version(n)
        except md.PackageNotFoundError:
            out[n] = None
    return out


def vst3_found() -> dict:
    dirs = [
        Path(os.environ.get("CommonProgramFiles", r"C:\Program Files\Common Files")) / "VST3",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Common" / "VST3",
    ]
    files: list[str] = []
    for d in dirs:
        if d.exists():
            files += [p.name for p in d.glob("*.vst3")]
    files = sorted(set(files))
    detected = {}
    for label, pat in PLUGIN_PATTERNS.items():
        detected[label] = any(re.search(pat, f.lower()) for f in files)
    return {"count": len(files), "files": files[:300], "detected": detected}


def reaper_path() -> str | None:
    for p in (
        str(SUNO_ROOT / "tools" / "REAPER" / "reaper.exe"),
        r"C:\Program Files\REAPER (x64)\reaper.exe",
        r"C:\Program Files\REAPER\reaper.exe",
        r"C:\Program Files (x86)\REAPER\reaper.exe",
    ):
        if Path(p).exists():
            return p
    return shutil.which("reaper")


def tool_version(path: str | None, flag: str = "-version") -> str | None:
    if not path:
        return None
    r = run([path, flag], check=False, timeout=30)
    first = (r.stdout or r.stderr).splitlines()[:1]
    return first[0] if first else None


def studio_summary() -> dict:
    """后期工具（分离、扒谱、渲染）装没装：细节看 sp.py tools。这里只报告，不影响环境是否通过。"""
    try:
        import studio_tools  # noqa: PLC0415

        rows = studio_tools.tool_status()
        return {"ok": [r["name"] for r in rows if r["ok"]], "missing": [r["name"] for r in rows if not r["ok"]]}
    except Exception as e:  # noqa: BLE001 - a report line must not fail the environment check
        return {"ok": [], "missing": [], "error": str(e)}


def probe() -> dict:
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    usage = shutil.disk_usage(SUNO_ROOT if SUNO_ROOT.exists() else Path.home())
    imports = {group: {d: import_status(d, m) for d, m in table.items()} for group, table in
               (("required", REQUIRED), ("optional", OPTIONAL), ("not_used", NOT_USED))}
    return {
        "generated": now_iso(),
        "python": {"version": platform.python_version(), "executable": sys.executable},
        "os": platform.platform(),
        "smart_app_control": smart_app_control(),
        "ram_gb": ram_gb(),
        "disk_free_gb": round(usage.free / 1024**3),
        "gpus": gpus(),
        "nvidia_smi": find_tool("nvidia-smi"),
        "ffmpeg": {"path": ffmpeg, "version": tool_version(ffmpeg)},
        "ffprobe": {"path": ffprobe, "version": tool_version(ffprobe)},
        "reaper": reaper_path(),
        "imports": imports,
        # kept for older readers: version only when the import really works
        "packages_required": {d: (s["version"] if s["status"] == "ok" else None) for d, s in imports["required"].items()},
        "packages_optional": {**{d: (s["version"] if s["status"] == "ok" else None) for d, s in imports["optional"].items()},
                              **pkg_versions(OTHER_PKGS)},
        "vst3": vst3_found(),
        "studio_tools": studio_summary(),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(SUNO_ROOT / "env-report.json"))
    args = ap.parse_args(argv)
    rep = probe()
    write_json(Path(args.out), rep)

    def mark(ok):
        return "OK     " if ok else "MISSING"

    tag = {"ok": "OK     ", "blocked": "BLOCKED", "broken": "BROKEN ", "missing": "MISSING"}
    py_ok = sys.version_info[:2] == (3, 12)
    print(f"[{mark(py_ok)}] Python {rep['python']['version']} (目标 3.12.x)  {rep['python']['executable']}")
    print(f"[{'INFO   '}] 智能应用控制: {rep['smart_app_control']}")
    print(f"[{mark(rep['ffmpeg']['path'])}] ffmpeg  {rep['ffmpeg']['version'] or ''}")
    print(f"[{mark(rep['ffprobe']['path'])}] ffprobe")
    for group, title in (("required", "必需"), ("optional", "可选"), ("not_used", "不再使用")):
        for d, s in rep["imports"][group].items():
            t = tag[s["status"]] if group == "required" or s["status"] == "ok" else ("optional" if s["status"] == "missing" else tag[s["status"]])
            extra = "（Windows 智能应用控制拦截了它的原生模块）" if s["status"] == "blocked" else (f"：{s['error']}" if s["status"] == "broken" else "")
            print(f"[{t}] {title} {d} {s['version'] or ''} {s['label']}{extra}")
    for k, v in pkg_versions(OTHER_PKGS).items():
        print(f"[{'OK     ' if v else 'optional'}] 其他 {k} {v or ''}")
    print(f"[{mark(rep['reaper'])}] REAPER  {rep['reaper'] or ''}")
    print(f"RAM {rep['ram_gb']} GB | 磁盘剩余 {rep['disk_free_gb']} GB | GPU: {', '.join(rep['gpus']) or '未知'}")
    print(f"NVIDIA GPU: {'有' if rep['nvidia_smi'] else '无（Demucs/Whisper 只能用 CPU）'}")
    found = [k for k, v in rep["vst3"]["detected"].items() if v]
    print(f"VST3 目录共 {rep['vst3']['count']} 个插件；识别到: {', '.join(found) or '无商业目标插件'}")
    st = rep["studio_tools"]
    print(f"后期工具: {len(st['ok'])} 项可用" + (f"；没装: {'、'.join(st['missing'])}" if st["missing"] else "") + "（明细: sp.py tools）"
          + (f"；检查出错: {st['error']}" if st.get("error") else ""))
    print(f"报告: {args.out}")
    required_ok = py_ok and all(s["status"] == "ok" for s in rep["imports"]["required"].values()) and rep["ffmpeg"]["path"] and rep["ffprobe"]["path"]
    if not required_ok:
        bad = [d for d, s in rep["imports"]["required"].items() if s["status"] != "ok"]
        print("环境未通过" + (f"：必需包不可用 {bad}" if bad else "：缺 ffmpeg / ffprobe 或 Python 不是 3.12"))
    return 0 if required_ok else 1


if __name__ == "__main__":
    sys.exit(main())
