"""separate.py 往输出目录里放东西的规矩：别人的文件一个不碰；新分轨要么整套换上，要么一条不换。

算自己的只有两种：清单里登记过、内容没变过的分轨；自己建的、放了记号文件的文件夹。
换新分轨：新的整套先写在 <中间文件夹>/new → 旧的挪到 old → 新的挪到位 → manifest.json 最后换，它换好才算数。
中途出错，挪过的全部挪回去。断电、被强杀来不及挪的，下次开跑先挪回去（照中间文件夹里的 swap.json）；原来的位置上有了别的文件就不盖，旧的放在旁边。
"""
from __future__ import annotations

import contextlib
import os
import shutil
import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import read_json, same_file, sha256_file, write_json  # noqa: E402

MARK = ".sp-separate"
SWAP = "swap.json"
REPORT = "separation.json"
WORK = ("input.wav", "melband", "demucs", "subroformer", "carried", "new", "old", SWAP)  # 中间文件夹里自己写的东西，清的时候只清这些
LOGS = ("melband.log", "demucs.log", "subroformer.log")


def own_folder(out: Path, name: str, src: Path, listed: bool) -> Path:
    """out 里放日志或中间文件的文件夹。没有就建；放过记号、或者清单里写着是自己的（listed）就接着用；别人的不碰，换个名字。
    要分的那个文件就在里面时也换个名字，免得开跑前把它清掉。"""
    for n in range(100):
        d = out / (name if n == 0 else f"{name}-separate{n if n > 1 else ''}")
        if not d.exists() or (d.is_dir() and ((d / MARK).is_file() or (n == 0 and listed)) and d.resolve() not in src.resolve().parents):
            break
    else:
        raise OSError(f"{out} 里 {name} 开头的文件夹太多了，都不是这条命令建的，没敢往里写；换一个 --out")
    d.mkdir(parents=True, exist_ok=True)
    (d / MARK).write_text("sp.py separate 建的文件夹。下次分离会清掉里面它自己写的文件，别的不碰。\n", encoding="utf-8")
    return d


def clear(d: Path, names, done: bool = False) -> None:
    """只删自己写的那几样。done：以后不用了，记号也删；里面还有别的东西，文件夹就留着。"""
    for p in (d / n for n in (*names, *([MARK] if done else []))):
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    if done and not any(d.iterdir()):
        d.rmdir()


def place(row: dict) -> str:
    """清单里的一条分轨在输出目录里的位置。只看名字，整个目录搬过地方也认得。"""
    return ("check/" if row.get("track") == "residual_vocals" else "") + Path(row["file"]).name


def our_report(p: Path) -> bool:
    """这份 separation.json 是不是这条命令写的（以前的版本也都有这几项）。"""
    try:
        d = read_json(p)
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and {"generated", "mode", "tracks", "verdict"} <= set(d)


def plan(out: Path, prev: dict, src: Path, sha: str, names: list[str]) -> tuple[list[str], list[dict], list[str]]:
    """看输出目录里已经有什么，返回 (要换下来的旧分轨, 留着的, 重名又不能盖的)。

    换下来的只有同一首歌上次分的那一套（免得换了模式，旧的鼓还留着被当成新结果）。别的歌分的、正拿来分的这个文件，都留着。
    names 是这次要写的文件。已经有同名的，又不在要换下来的里面，就是不能盖的：不知道哪来的，登记以后改过的，别的歌的，正在分的。"""
    first = next((i for i in prev.get("inputs") or [] if isinstance(i, dict)), {})
    rows = [{**o, "input": {k: first.get(k) for k in ("path", "sha256")}} for o in prev.get("outputs") or [] if isinstance(o, dict)]
    rows = {place(o): o for o in [*(o for o in prev.get("earlier_outputs") or [] if isinstance(o, dict)), *rows] if o.get("file")}
    rows = {r: o for r, o in rows.items() if (out / r).is_file() and o.get("sha256") in (None, sha256_file(out / r))}

    def same_song(o: dict) -> bool:
        i = o.get("input") or {}
        p = Path(i.get("path") or "")  # 以前的清单会写相对路径，换个目录就指到别的歌上，不拿来比
        return i.get("sha256") == sha or p.is_absolute() and same_file(p, src)

    stale = [r for r, o in rows.items() if same_song(o) and not same_file(out / r, src)]
    if prev and our_report(out / REPORT):
        stale.append(REPORT)
    going = {os.path.normcase(r) for r in stale}  # Windows 上 Song_drums.wav 和 song_drums.wav 是同一个
    return stale, [o for r, o in rows.items() if r not in stale], [n for n in names if (out / n).exists() and os.path.normcase(n) not in going]


def _move(a: Path, b: Path) -> None:
    b.parent.mkdir(parents=True, exist_ok=True)
    os.replace(a, b)


def swap_in(work: Path, out: Path, stale: list[str]) -> None:
    """work/new 里的整套换到 out，stale 先挪到 work/old。出错就全部挪回去，再把错抛出来。"""
    new = sorted((p.relative_to(work / "new").as_posix() for p in (work / "new").rglob("*") if p.is_file()), key=lambda r: (r == "manifest.json", r))
    write_json(work / SWAP, {"old": stale, "new": {r: sha256_file(work / "new" / r) for r in new}})
    try:
        for r in stale:
            _move(out / r, work / "old" / r)
        for r in new:
            _move(work / "new" / r, out / r)
    except BaseException:  # 用户按 Ctrl+C 也要挪回去
        put_back(work, out)
        raise
    with contextlib.suppress(OSError):  # 到这里已经换好了；记录文件删不掉（被占用）不算失败，下次开跑再清
        (work / SWAP).unlink()


def _free(p: Path) -> Path:
    """p 没被占就用 p，不然在后缀前加 .old1、.old2 ……"""
    return next(q for q in (p, *(p.with_name(f"{p.stem}.old{k}{p.suffix}") for k in range(1, 10000))) if not q.exists())


def put_back(work: Path, out: Path) -> tuple[bool, list[str]]:
    """换到一半的挪回去：换上去的新分轨回 work/new，旧的回原处。已经换完（新清单已就位）就不用挪。返回 (有没有挪, 换了名字的)。
    原来的位置上有了别的文件（断掉以后别人放进来的），不盖，旧的放在旁边。"""
    job, half, beside = read_json(work / SWAP), (work / "new" / "manifest.json").is_file(), []
    if half:
        for r, h in job["new"].items():
            if not (work / "new" / r).exists() and (out / r).is_file() and sha256_file(out / r) == h:
                _move(out / r, work / "new" / r)
        for r in job["old"]:
            if (work / "old" / r).is_file():
                to = _free(out / r)
                _move(work / "old" / r, to)
                beside += [to.relative_to(out).as_posix()] if to != out / r else []
    (work / SWAP).unlink()
    return half, beside


def recover(out: Path) -> tuple[bool, list[str]]:
    """上次换分轨换到一半就断了（断电、被强杀），把旧的一套放回去。返回同 put_back。"""
    got = [put_back(f.parent, out) for f in sorted(out.glob(f"*/{SWAP}")) if (f.parent / MARK).is_file()]
    return any(h for h, _ in got), [b for _, bs in got for b in bs]
