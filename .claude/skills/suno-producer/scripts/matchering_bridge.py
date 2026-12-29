"""matchering_bridge.py — 参考母带（--reference）走哪条路（2026-12-28）。

master.py 调它；finish、post 也都经过 master.py，所以三处用的是同一套设置。
  新引擎  独立环境 .venv-mg 里的 Matchering 2.1，由 matchering_runner.py 在子进程里跑。按歌自己的采样率做（44.1、48 kHz 都行），
          歌不换采样率，只有参考曲会被换；可以给几首参考曲，也可以给存好的对标档案（.mgprofile，里面没有音频）
  老路    主环境里的 Matchering 2.0.6，内部固定 44.1 kHz，所以只用在 44.1 kHz 的歌、一首音频参考曲上
  不做    前两条都走不了：母带照常做，只是没有向参考曲靠
新引擎没装、报错、超时、交回来的东西不对，都退到下一条，原因写进报告，临时文件夹一律删掉。两个引擎都不用自带的限幅和归一化，
响度和真峰值由 master.py 后面的链定。Matchering 是 GPL-3.0：2.1 只当外部程序跑，主环境不 import 它。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import studio_tools  # noqa: E402
from common import read_audio, sha256_file, write_wav  # noqa: E402

MIN_VERSION = (2, 1)
TIMEOUT_S = 600.0        # 3 分钟的歌实测约 2 秒，这里只防卡死（status: assumption）
PROFILE = ".mgprofile"
LEGACY, NOT_RUN = "matchering", "matchering（没有运行）"      # 报告 references 的 used_by。和以前的写法一样，旧报告照样能比
ROUTES = {"none": "没有向参考曲靠", "legacy": "主环境的老引擎", "new": "独立环境的新引擎"}      # 从最少到最多，两版不一致时取前面那个
WARNINGS = {"3001": "输入有削波", "3002": "输入像是已经限幅过", "3003": "歌被换了采样率", "3004": "有一个输入是有损格式", "3005": "加宽立体声可能把底噪抬起来"}


def as_list(reference) -> list[Path]:
    """reference 可以是 None、一个路径、几个路径。"""
    if not reference:
        return []
    return [Path(r) for r in (reference if isinstance(reference, (list, tuple)) else [reference])]


def settings(sr: int) -> dict:
    """给新引擎的设置。只此一份：主版本、原整曲版、重混版都用它。"""
    return {"internal_sample_rate": int(sr), "fft_size": "auto"}


def engine() -> dict:
    """独立环境里的新引擎：{python, version, why}。version 是 None 就是没有能用的，why 写原因。只看文件，不启动那个环境。"""
    py = studio_tools.studio_paths()["mg_python"]
    v = studio_tools.env_version(py, "matchering") if py.exists() else None
    if v and tuple(int(p) for p in re.findall(r"\d+", v)[:2]) >= MIN_VERSION:
        return {"python": py, "version": v, "why": ""}
    why = f"新引擎的版本是 {v}，要 {'.'.join(map(str, MIN_VERSION))} 以上" if v else "独立环境 .venv-mg 里没有 matchering" if py.exists() else "没有装新引擎（独立环境 .venv-mg 不在）"
    return {"python": py, "version": None, "why": why}


def plan(sr: int, refs: list[Path], want: str = "auto") -> dict:
    """这一次会走哪条路（route：new / legacy / none），不动手做。used_by 是写进报告的名字，why 是前面的路为什么没走。
    want：auto = 能走新的就走新的；legacy = 只许走老路；none = 不做。后两个给 post 用，好让两版母带一致。"""
    why: list[str] = []
    if want == "auto":
        e = engine()
        if e["version"]:
            return {"route": "new", "used_by": f"matchering {e['version']}", "engine": e, "why": why}
        why.append(e["why"])
    if want in ("auto", "legacy"):
        no = (f"主环境的老引擎内部固定 44.1 kHz，而源是 {sr} Hz，不静默重采样（铁律 11）" if sr != 44100 else "主环境的老引擎只能用一首参考曲" if len(refs) != 1
              else f"主环境的老引擎不认 {PROFILE}" if refs[0].suffix.lower() == PROFILE else "")
        if not no:
            return {"route": "legacy", "used_by": LEGACY, "engine": None, "why": why}
        why.append(no)
    return {"route": "none", "used_by": NOT_RUN, "engine": None, "why": why or ["这一次点名不用"]}


def expected(sr: int, reference) -> list[list]:
    """现在重做一遍的话，报告 references 里会写什么：[[哈希, used_by], …]。post 用它判断已有的母带能不能直接拿来比。"""
    refs = as_list(reference)
    return [[sha256_file(r), plan(sr, refs)["used_by"]] for r in refs]


def _reason(e: Exception) -> str:
    from sac_compat import is_blocked_message

    if isinstance(e, subprocess.TimeoutExpired):
        return f"{e.timeout:g} 秒没做完，已经停掉"
    if is_blocked_message(str(e)):
        return f"被 Windows 智能应用控制拦截（{e}）"
    return str(e) if isinstance(e, EngineError) else f"运行出错（{type(e).__name__}: {str(e)[-400:]}）"


class EngineError(Exception):
    """新引擎自己说的原因，或者它交回来的东西不对。"""


def _wrong(y: np.ndarray, sr: int, x0: np.ndarray, sr0: int) -> str:
    """交回来的音频能不能用。能用返回空字符串。"""
    if sr != sr0:
        return f"交回来的是 {sr} Hz，应该是 {sr0} Hz"
    if y.shape != x0.shape:
        return f"交回来 {y.shape[0]} 个样本、{y.shape[1]} 声道，应该是 {x0.shape[0]} 个、{x0.shape[1]} 声道"
    if not np.isfinite(y).all():
        return "交回来的音频里有 nan 或 inf"
    return "交回来的是静音" if float(np.abs(y).max()) < 1e-4 else ""


def _run_new(eng: dict, x0: np.ndarray, sr0: int, refs: list[Path], work: Path, save_profile) -> tuple[np.ndarray, dict]:
    write_wav(work / "in.wav", x0, sr0, "FLOAT")      # 给它解码好的那一份，不碰原文件；32 位浮点，逐样本一样
    job = {"target": str(work / "in.wav"), "references": [str(r.resolve()) for r in refs], "out": str(work / "out.wav"), "settings": settings(sr0), "save_profile": str(work / Path(save_profile).name) if save_profile else None}
    (work / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    log = work / "runner.log"
    try:
        info = studio_tools.last_json(studio_tools.run_external([eng["python"], "-I", _HERE / "matchering_runner.py", work / "job.json"], log, timeout=TIMEOUT_S).stdout)
    except RuntimeError as e:
        said = studio_tools.last_json(log.read_text(encoding="utf-8", errors="replace")) if log.is_file() else None
        raise EngineError(said["error"]) from e if said and said.get("error") else e
    if not info or not (work / "out.wav").is_file():
        raise EngineError("没有交回结果")
    y, sr = read_audio(work / "out.wav")
    if x0.shape[1] == 1 and y.shape[1] == 2:           # 它总是出立体声；单声道的歌折回单声道
        y = y.mean(axis=1, keepdims=True)
    bad = _wrong(y, sr, x0, sr0)
    if bad:
        raise EngineError(bad)
    if save_profile and info.get("profile"):          # 音频没问题才把档案搬到用户要的地方；先写旁边再换名，断在半路也不会留下半个
        to = Path(save_profile).resolve()
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            part, info["profile_replaced"] = to.with_name(to.name + ".part"), to.exists()
            shutil.copyfile(info["profile"], part)
            part.replace(to)
            info["profile"] = str(to)
        except OSError as e:
            info.update(profile=None, profile_error=f"{type(e).__name__}: {e}")
    return y, info


def _run_legacy(x0: np.ndarray, sr0: int, ref: Path, work: Path) -> np.ndarray:
    from sac_compat import import_matchering

    mg = import_matchering()  # 不经过 pandas / numba，见 sac_compat
    write_wav(work / "in.wav", x0, sr0, "FLOAT")      # 和新引擎一样，给它解码好的那一份
    # 不用 Matchering 自带的限幅：后面的限幅器做全部限幅，报告里的数才是真的
    mg.process(target=str(work / "in.wav"), reference=str(ref), results=[mg.Result(str(work / "out.wav"), "FLOAT", use_limiter=False, normalize=False)])
    y, sr = read_audio(work / "out.wav")
    if x0.shape[1] == 1 and y.shape[1] == 2:           # 它也总是出立体声
        y = y.mean(axis=1, keepdims=True)
    bad = _wrong(y, sr, x0, sr0)
    if bad:
        raise EngineError(bad)
    return y


def match(x0: np.ndarray, sr0: int, in_path: Path, reference, out_dir: Path, name: str, want: str = "auto", save_profile=None) -> tuple[np.ndarray, dict, list[str]]:
    """向参考曲对标。返回 (处理后的音频, 写进报告的 matchering 一栏, 写进 notes 的话)。做不成就原样交回 x0，不抛错。"""
    from sac_compat import matchering_version

    refs = as_list(reference)
    p = plan(sr0, refs, want)
    why, said, y, info, names = list(p["why"]), [], x0, {}, "、".join(r.name for r in refs)
    work = Path(out_dir) / f"{name}_matchering_tmp"
    if any(work.resolve() in Path(p).resolve().parents for p in (in_path, *refs)):      # 歌或参考曲就放在同名的文件夹里：另找一个，别把它们删了
        work = Path(tempfile.mkdtemp(prefix=work.name + "_", dir=out_dir))
    else:
        shutil.rmtree(work, ignore_errors=True)       # 上次被强行停掉时留下的
        work.mkdir(parents=True)
    try:
        if p["route"] == "new":
            try:
                y, info = _run_new(p["engine"], x0, sr0, refs, work, save_profile)
            except Exception as e:  # noqa: BLE001  什么错都退到下一条路，原因写进报告
                why.append(f"新引擎 {p['engine']['version']} 没跑成：{_reason(e)}")
                p = plan(sr0, refs, "legacy")
                why += p["why"]
        if p["route"] == "legacy":
            try:
                y = _run_legacy(x0, sr0, refs[0], work)
            except Exception as e:  # noqa: BLE001
                why.append(f"主环境的老引擎没跑成：{_reason(e)}")
                p = plan(sr0, refs, "none")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if work.exists():
        said.append(f"临时文件夹没删干净，可以手动删：{work}")
    rep = {"route": p["route"], "used_by": p["used_by"], "why": why, "references": [r.name for r in refs]}
    if p["route"] == "new":
        v = p["engine"]["version"]
        said.append(f"已用 Matchering {v} 向参考曲目对标频谱: {names}（按歌自己的 {sr0} Hz 做，歌没有换采样率；响度仍由下面的目标决定）")
        warn = [WARNINGS.get(str(w)[:4], str(w)) for w in info.get("warnings") or []]
        said += [f"Matchering 的提醒：{w}" for w in warn]
        rep.update(engine=f"Matchering {v}（独立环境）", settings=settings(sr0), warnings=warn, **{k: info.get(k) for k in ("internal_sample_rate", "fft_size", "level_match_db", "eq_octaves_db", "references", "profile", "seconds")})
        if info.get("profile_error"):
            said.append(f"对标档案没存成：{info['profile_error']}")
        elif info.get("profile_replaced"):
            said.append(f"对标档案 {Path(save_profile).name} 本来就有一份，已经换成这次的")
    elif p["route"] == "legacy":
        said.append(f"已用 Matchering 向参考曲目对标频谱: {names}（响度仍由下面的目标决定）" + (f"。用的是主环境的老引擎：{'；'.join(why)}" if why else ""))
        rep.update(engine=f"Matchering {matchering_version()}（主环境）", internal_sample_rate=44100)
    else:
        said.append(f"Matchering 没有运行，已跳过：{'；'.join(why)}。母带照常做，只是没有向参考曲靠")
        rep.update(engine=None)
    if save_profile and p["route"] != "new":
        said.append("对标档案没存：只有新引擎能存")
    return y, rep, said


# ---------------------------------------------------------------------------------------------- 两版母带要一致
def state(rep: dict) -> tuple[str, bool]:
    """一份母带报告里和参考曲有关的两件事：Matchering 走了哪条路；匹配 EQ（--match-reference）最后用没用上。"""
    route = (rep.get("matchering") or {}).get("route") or ("legacy" if rep.get("matchering_applied") else "none")
    pc = rep.get("post_chain") or {}
    eqs = [s for s in pc.get("steps") or [] if isinstance(s, dict) and s.get("fx") == "match_eq"]
    eq = any(q.get("used_by") == "match_eq" for q in rep.get("references") or []) and pc.get("used") == "chain" and not (eqs and all(s.get("bypass") for s in eqs))      # 链里写了 bypass 的那一步没有做
    return route, eq


def settle(a: dict, b: dict) -> tuple[str, bool, str] | None:
    """两版母带的参考设置一样就返回 None。不一样，比的就不只是混音了：返回两版都做得到的那一套（want, 还用不用匹配 EQ）和原因。"""
    (ra, ea), (rb, eb) = state(a), state(b)
    if (ra, ea) == (rb, eb):
        return None
    low = min(ra, rb, key=list(ROUTES).index)
    why = [f"原整曲版{ROUTES[ra]}，重混版{ROUTES[rb]}"] if ra != rb else []
    if ea != eb:
        why.append(f"匹配 EQ {'原整曲版' if ea else '重混版'}留下了，另一版因为有倒退没用上")
    return {"new": "auto"}.get(low, low), ea and eb, "；".join(why)
