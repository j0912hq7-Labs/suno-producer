"""tune_table.py — 修音前后的事：读旁证（旋律 MIDI、和弦识别、歌词时间）、出计划、写逐音表、读你改过的表（2026-12-28）。

给 vocal_chain.py 用（sp.py vocal --tune …、--notes-table 改过的表、--melody 旋律.mid），也给 mix_engine.py、post_run.py 用（sp.py mix、sp.py post 的同名参数）。没有自己的命令。
怎么修在 tune_notes.py；这里不碰音频。

逐音表（CSV，UTF-8 带 BOM，Excel 能直接打开）一行一个音，太短的碎片不列：
  序号、段落、开始秒、结束秒、歌词、实唱音、目标音、修正音分、修不修、理由、原值（别改）
能改的只有三格：
  修不修    写“修”或“不修”
  目标音    写音名（E4、Bb3、F#4）；改了就按新的目标重算修正，等于要修
  修正音分  写数字，−300 到 300；改了就照这个数挪，等于要修，不再乘力度
删掉一行等于那个音不修。别的格子不要改。表里有错会说清是第几行、什么问题，有一处错就整张不用。
“原值”记着导出时的档名、调和三格原来的内容，拿来看你改了哪一格（所以照表修不用再写 --tune 和 --key）；没改过的修正音分按现在的档重算，不是照抄。
它还记着人声多长、是哪个文件、整条先平移了多少音分：表不是这条人声的就拦下来，不硬修（2026-12-28 以前出的表没有这三样，只按唱的音核对）。
伴奏的标准音不在 440 时，那一格还记着出表时对着多少赫兹修的（A=447.69），照表重跑用它，手边没有伴奏也一样。
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
from pathlib import Path

import numpy as np

from tune_notes import TuneError, _islands, centre, cents_of, config, key_words, make_plan, note_name, second_opinion

NOTES, HARD, LIGHT, WHOLE = "VOC.tune.notes", "VOC.tune.hard", "VOC.tune.light", "VOC.tune.global-offset"
COLUMNS = ("序号", "段落", "开始秒", "结束秒", "歌词", "实唱音", "目标音", "修正音分", "修不修", "理由", "原值（别改）")
YES, NO = {"修", "是", "要", "1", "y", "yes", "true", "√"}, {"不修", "否", "不", "不要", "0", "n", "no", "false", "×", "x"}
MAX_EDIT = 300.0  # 音分；再大就不是修音，是换旋律，叠加出来的声音也会变
SAME_LENGTH_S = 0.05  # 出表时的人声和现在的长度差超过它，就不是同一条
HAND_CENTS = 15.0  # 你手写的音分是照出表时唱的音高定的，现在唱的和那时差超过它就不能照抄
TOUCH_S = 0.002  # 表里的秒数只写三位小数，前后两行差这么一点不算叠着


# ===================================================================================== 音名
def parse_note(text: str) -> int | None:
    """E4、Bb3、F#4、e♭4 → MIDI 音号；认不出返回 None。"""
    m = re.fullmatch(r"([A-Ga-g])\s*([#b♯♭]?)\s*(-?\d)", str(text).strip())
    if not m:
        return None
    pc = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(1).upper()] + {"": 0, "#": 1, "♯": 1, "b": -1, "♭": -1}[m.group(2)]
    n = pc + 12 * (int(m.group(3)) + 1)
    return n if 0 <= n <= 127 else None


def sung_name(centre_: float) -> str:
    """实唱音写成“最近的半音 ± 几音分”，如 E4 +23。"""
    k = int(round(centre_))
    return f"{note_name(k)} {round(100 * (centre_ - k)):+d}"


# ===================================================================================== 写表
def stamp(preset: str, key: tuple[str, str], source: dict | None = None, shift_cents: float = 0.0, a4_hz: float = 440.0) -> str:
    """原值那一格的开头：档名、调；对着修的标准音不是 440 时写 A=多少赫兹；知道是哪个文件时再加人声多长（秒）、文件 sha256 的前 8 位、整条平移了多少音分。如 natural G major 177.400 1a2b3c4d +0.00"""
    src = source or {}
    return " ".join([preset, *key] + ([f"A={a4_hz:g}"] if a4_hz != 440.0 else []) + ([f"{src['seconds']:.3f}", (src.get("sha256") or "-")[:8], f"{shift_cents + 0.0:+.2f}"] if src.get("seconds") else []))


def _mark(preset: str, v: dict) -> str:
    """原值那一格：档名和调（stamp）|目标音|修正音分|修不修，修正音分是你手写的再加一个“|手”，下次照抄不重算。"""
    return f"{preset}|{note_name(v['target'])}|{v['shift']:.0f}|{'修' if v['fix'] else '不修'}" + ("|手" if "cents" in v else "")


def rows_of(plan: dict, preset: str, sections: list[dict] | None = None, words: list[dict] | None = None, late_s: float = 0.0) -> list[dict]:
    """把计划写成表的行。preset 是 stamp 写的那一串。late_s：混音时分轨往前挪过这么多秒，表里写的是分轨文件里的时间，加回去。"""
    say = lyric_for(plan["notes"], words or [])  # 碎片也算进去，“词·2”才数得对
    out = []
    for v, w in zip(plan["notes"], say):
        if "no" not in v:
            continue
        sec = next((s["name"] for s in sections or [] if s["start_s"] <= v["start"] + 0.05 < s["end_s"]), "")
        out.append(dict(zip(COLUMNS, (v["no"], sec, f"{v['start'] + late_s:.3f}", f"{v['end'] + late_s:.3f}", _plain(w), sung_name(v["centre"]), note_name(v["target"]),
                                      f"{v['shift']:.0f}", "修" if v["fix"] else "不修", v["why"], _mark(preset, v)))))
    return out


def _plain(s: str) -> str:
    """歌词里开头的 = + - @ 会被 Excel 当成公式，前面垫一个撇号。"""
    s = str(s).strip()
    return "'" + s if s[:1] in "=+-@" else s


def write(path: Path, rows: list[dict], kept: list | None = None) -> Path:
    """写表，返回写到了哪里。已经有同名的表、而且内容不一样（可能是你改过的），先改名留着，留成什么名字记进 kept；那张表正开在 Excel 里、改不了名，或者被别的程序占着、连读都读不了，就不动它，新表另起一个名字。"""
    b = io.StringIO()
    w = csv.DictWriter(b, COLUMNS)
    w.writeheader()
    w.writerows(rows)
    data = b.getvalue().encode("utf-8-sig")
    path = Path(path)
    if path.is_file():
        k = 1
        while (keep := path.with_name(f"{path.stem}.old{k}{path.suffix}")).exists():
            k += 1
        try:
            if path.read_bytes() == data:
                return path
            path.rename(keep)
            if kept is not None:
                kept.append(keep)
        except OSError:
            k, first = 2, path
            while (path := first.with_name(f"{first.stem}-{k}{first.suffix}")).exists():
                k += 1
    path.write_bytes(data)
    return path


def where(f: Path, name: str, kept: list, given: Path | None = None) -> list[str]:
    """写完表以后要告诉你的：原来那张留在哪里、哪一张没有动。f 是写成的表，name 是本来要写的文件名，kept 是 write 记下的，given 是这次照着修的那张。"""
    if kept and given and Path(given).is_file() and os.path.samefile(given, f):
        return [f"你改过的那张留成 {kept[0]}；{f.name} 是照它修完重新出的，再改就改这一张"]
    if kept:
        return [f"输出目录里原来那张逐音表和这次的不一样，改名留成 {kept[0]}" + ("" if given else "。这次没有照它修；你改过它、要照它，就用 --notes-table 给它")]
    return [f"{name} 正开在别的程序里（多半是 Excel），没有动它；这次的表写在 {f.name}"] if f.name != name else []


# ===================================================================================== 读表
def overlaps(rows: list[dict]) -> list[str]:
    """哪两行的时间叠着：一个时间只能有一个音，叠着修会把同一截改两遍。"""
    out, last = [], None
    for r in sorted(rows, key=lambda r: (r["start"], r["end"])):
        if last is not None and r["start"] < last["end"] - TOUCH_S:
            a, b = sorted((last, r), key=lambda v: v["row"])
            out.append(f"第 {a['row']} 行和第 {b['row']} 行：时间叠着（{a['start']:.2f}–{a['end']:.2f} 秒、{b['start']:.2f}–{b['end']:.2f} 秒），一个时间只能有一个音。删掉一行，或者把开始秒、结束秒抄回原来的")
        if last is None or r["end"] > last["end"]:
            last = r
    return out


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise TuneError("这张表的文字编码认不出来：在 Excel 里另存为“CSV UTF-8（逗号分隔）”再试")


def read(path: Path) -> list[dict]:
    """读改过的表。返回每行 {row 第几行, no, start, end, sung, target, fix, cents 你手写的音分, preset 档名, key 调, edited 改了哪几格, was 出表时写的音分,
    seconds、sha、shift_cents 出表时的人声多长、是哪个文件、整条平移了多少（老表是 None）, a4_hz 出表时对着修的标准音}；有错就一次列全，抛 TuneError。"""
    from fx_space import KEYS, SCALES

    path = Path(path)
    if not path.is_file():
        raise TuneError(f"没有这张表: {path}")
    if path.suffix.lower() in (".xlsx", ".xls", ".xlsm"):
        raise TuneError(f"{path.name} 是 Excel 工作簿：在 Excel 里另存为“CSV UTF-8（逗号分隔）”再给我")
    try:
        text = _decode(path.read_bytes())
    except OSError as e:
        raise TuneError(f"{path.name} 读不了，多半正开在别的程序里：先把它关掉再试（{e.strerror or type(e).__name__}）") from None
    head = text.splitlines()[0] if text.strip() else ""
    sep = max(",;\t", key=head.count)
    table = list(csv.reader(io.StringIO(text, newline=""), delimiter=sep))
    if not table:
        raise TuneError(f"{path.name} 是空的")
    names = [h.strip() for h in table[0]]
    need = [c for c in COLUMNS if c not in ("段落", "歌词", "理由")]
    lack = [c for c in need if c not in names]
    if lack:
        raise TuneError(f"第 1 行：缺这几列: {'、'.join(lack)}（第一行要是列名，别删也别改）")
    at = {c: names.index(c) for c in need}
    out, bad, seen = [], [], {}
    for i, line in enumerate(table[1:], start=2):
        if not any(c.strip() for c in line):
            continue
        cell = {c: (line[k].strip() if k < len(line) else "") for c, k in at.items()}
        err = lambda s, i=i: bad.append(f"第 {i} 行：{s}")  # noqa: E731
        num = {}
        for c in ("序号", "开始秒", "结束秒", "修正音分"):
            try:
                n = cell[c].replace("，", ".").replace("−", "-")
                num[c] = float(n if sep == "," else n.replace(",", "."))  # 欧洲的 Excel 用分号隔开，小数点写成逗号
                if not math.isfinite(num[c]):
                    raise ValueError
            except ValueError:
                err(f"“{c}”要是数字，现在是“{cell[c] or '空的'}”")
        old = cell["原值（别改）"].split("|")
        made = old[0].split()
        tone = float(made.pop(3)[2:]) if len(made) in (4, 7) and re.fullmatch(r"A=\d{3}(\.\d+)?", made[3]) else 440.0
        if len(old) not in (4, 5) or len(made) not in (3, 6) or not 400 <= tone <= 480 or not re.fullmatch(r"(\d+\.\d{3} ([0-9a-f]{8}|-) [+-]\d+\.\d\d)?", " ".join(made[3:])) or made[1] not in KEYS or made[2] not in SCALES or parse_note(old[1]) is None or not re.fullmatch(r"-?\d+", old[2]) or old[3] not in ("修", "不修") or old[4:] not in ([], ["手"]):
            err("“原值（别改）”这一格被改过，没法知道你改了哪里；从原来的表里把它抄回来")
            continue
        target = parse_note(cell["目标音"])
        if target is None:
            err(f"“目标音”认不出: “{cell['目标音'] or '空的'}”（写成 E4、Bb3、F#4 这样）")
        yes = cell["修不修"].lower()
        if yes not in YES | NO:
            err(f"“修不修”只能写“修”或“不修”，现在是“{cell['修不修'] or '空的'}”")
        if len(num) < 4 or target is None or yes not in YES | NO:
            continue
        no = int(num["序号"])
        if no in seen:
            err(f"序号 {no} 和第 {seen[no]} 行重了")
            continue
        seen[no] = i
        if num["结束秒"] <= num["开始秒"]:
            err("结束秒不比开始秒晚")
            continue
        if abs(num["修正音分"]) > MAX_EDIT:
            err(f"修正音分 {num['修正音分']:g} 太大，只能在 −{MAX_EDIT:g} 到 {MAX_EDIT:g} 之间")
            continue
        e_target, e_shift, e_fix = target != parse_note(old[1]), round(num["修正音分"]) != int(old[2]), (yes in YES) != (old[3] == "修")
        fix = (yes in YES) if e_fix else (old[3] == "修" or e_target or e_shift)  # 只改了目标或音分、没动“修不修”，也算要修
        out.append({"row": i, "no": no, "start": num["开始秒"], "end": num["结束秒"], "sung": cell["实唱音"], "target": target, "fix": fix, "preset": made[0], "key": (made[1], made[2]),
                    "was": int(old[2]), **dict(zip(("seconds", "sha", "shift_cents"), (float(made[3]), made[4], float(made[5])) if len(made) == 6 else (None, None, None))), "a4_hz": tone,
                    "cents": num["修正音分"] if e_shift or (old[4:] and not e_target) else None, "edited": [n for n, e in (("目标音", e_target), ("修正音分", e_shift), ("修不修", e_fix)) if e]})
    bad += overlaps(out)
    if bad:
        raise TuneError(f"{path.name} 有 {len(bad)} 处要改：\n" + "\n".join(bad[:30]) + (f"\n……还有 {len(bad) - 30} 处" if len(bad) > 30 else ""))
    if not out:
        raise TuneError(f"{path.name} 里一个音都没有")
    if len({r["shift_cents"] for r in out}) > 1:
        raise TuneError(f"{path.name} 里有的行是整条平移以后的数，有的不是：两张表拼在一起了，用一张完整的")
    if len({r["a4_hz"] for r in out}) > 1:
        raise TuneError(f"{path.name} 里的行不是对着同一个标准音出的：两张表拼在一起了，用一张完整的")
    return out


def clash(rows: list[dict], want, skip, name: str = "表", saved: bool = False) -> None:
    """表和命令行说的是两回事，就在动手之前停下来，说清是哪两样、两条路各怎么走。saved = 表是混音计划里写着的，不是这次命令行给的。"""
    if NOTES in skip:
        if saved:  # 计划里照着表，这次说不修：不是矛盾
            return
        raise TuneError(f"给了逐音表，又写了 --skip {NOTES}（不做）：去掉一样")
    drop, preset, moved = "把计划 tune 里的 notes_table 写成 null" if saved else "不给这张表", rows[0]["preset"], rows[0].get("shift_cents")
    if HARD in want and preset != "hard":
        raise TuneError(f"{name} 和 {HARD} 不能一起用：表是按 {preset} 出的，照它修就不是硬修音。照表修，就去掉 --want {HARD}；要硬修音，就{drop}")
    if HARD in skip and preset == "hard":
        raise TuneError(f"{name} 是按硬修音出的，又写了 --skip {HARD}；不照它修，就{drop}；照它修，就去掉 --skip {HARD}")
    if LIGHT in want:
        raise TuneError(f"{name} 和 {LIGHT} 不能一起用：照表修用的是 {NOTES}。照表修，就去掉 --want {LIGHT}；要轻度修音，就{drop}")
    if WHOLE in skip and moved:
        raise TuneError(f"{name} 是整条平移 {moved:+g} 音分以后出的，又写了 --skip {WHOLE}：不平移，照表修出来就都差这么多。照表修，就去掉 --skip {WHOLE}；不要平移，就{drop}，重新出一张")
    if WHOLE in want and moved == 0:
        raise TuneError(f"{name} 是没有整条平移时出的，又点了 --want {WHOLE}：平移以后，表里的数就对不上了。照表修，就去掉 --want {WHOLE}；要整条平移，就{drop}，重新出一张")


def other_key(rows: list[dict], key: tuple[str, str], name: str = "表") -> list[str]:
    """给了表又写了 --key，两个调不一样：说一声。目标音是表里写好的，--key 改不了它们。"""
    from fx_space import KEYS

    was = rows[0]["key"]
    if (KEYS[was[0]], was[1]) == (KEYS[key[0]], key[1]):
        return []
    return [f"--key 写的是 {' '.join(key)}，{name} 是按 {' '.join(was)} 出的：目标音照表里的，--key 没有改它们；要按新调重新定，就不要给表"]


def same_voice(rows: list[dict], source: dict | None, name: str = "表") -> list[str]:
    """表是不是这条人声的：长度不一样就拦下来。只是文件不一样（重新导出、转过格式）就说一声，照修之前每个音还要和唱的核对。"""
    src = source or {}
    if not src.get("seconds"):
        return []
    bad = next((r for r in rows if r["seconds"] is not None and abs(r["seconds"] - src["seconds"]) > SAME_LENGTH_S), None)
    if bad:
        raise TuneError(f"{name} 是照另一条人声出的：那条长 {bad['seconds']:.3f} 秒，这条长 {src['seconds']:.3f} 秒，没有照它修。分轨换过的话，先点名修音、不给表跑一遍，出一张新表再改")
    if src.get("sha256") and any(r["sha"] not in (None, "-", src["sha256"][:8]) for r in rows):
        return [f"{name} 出表时的人声文件和现在的不是同一个，长度一样：每个音都和唱的核对过，对得上才照它修"]
    return []


def request(saved: dict | None, table: Path | None = None, melody: Path | None = None, vote: bool = False, beside: Path | None = None) -> dict | None:
    """给混音用：这次照哪张表、听哪条旋律、要不要第二个检测器。命令行写了听命令行的，没写看计划里的 tune（saved）；文件先读好、核对好，有问题这里就停。

    beside 是计划所在的目录：finish 会把上一轮的混音目录整个搬走，计划里写的路径就不在了，旁边内容一样的那张照样能用。
    返回 {rows, table, sha256, melody, vote, asked 命令行点了哪几样, say}；什么都没点就是 None。"""
    from common import sha256_file

    saved, say = saved or {}, []
    asked = [k for k, v in (("--notes-table", table), ("--melody", melody), ("--tune-vote", vote)) if v]
    if table is None and saved.get("notes_table"):
        table = Path(saved["notes_table"])
        if beside and not table.is_absolute():  # 你自己在计划里写的文件名：先当成和计划放在一起
            table = beside / table
        near = beside / table.name if beside else table

        def same(p):
            try:
                return p.is_file() and sha256_file(p) == saved.get("sha256")
            except OSError:  # 被别的程序占着，读不了
                return False

        if not same(table) and same(near):
            say.append(f"计划里写的逐音表 {table} {'换过了' if table.is_file() else '不在了'}，用的是计划旁边、和写计划时一样的那张：{near}")
            table = near
        elif not table.is_file():
            raise TuneError(f"计划里写着照逐音表 {table} 修，这张表不在了，没有改成自动。把它放回去；或者用 --notes-table 给现在的那张；要改成自动定，就把计划里 tune 的 notes_table 写成 null")
        elif saved.get("sha256") and not same(table):
            say.append(f"逐音表 {table.name} 和写计划时不一样了（改过），照现在的修")
    rows = read(table) if table else None
    if rows is None:  # 有表就不用再听旋律、再投票：出表时听过了，结果都在表里
        melody, vote = melody or saved.get("melody"), vote or bool(saved.get("vote"))
    if melody and not Path(melody).is_file():
        raise TuneError(f"没有这个旋律 MIDI: {melody}" + ("" if "--melody" in asked else "（计划里 tune 的 melody 写的；不要它就写成 null）"))
    if rows is None and not melody and not vote:
        return None
    full = lambda p: Path(os.path.abspath(p)) if p else None  # noqa: E731
    return {"rows": rows, "table": full(table), "sha256": sha256_file(table) if table else None, "melody": full(melody), "vote": bool(vote), "asked": asked, "say": say}


def use_table(plan: dict, rows: list[dict], prm: dict, cfg: dict, name: str = "表") -> list[str]:
    """照改过的表定每个音修不修、修多少，换掉 plan["notes"]。返回要写进报告的话。

    表里的行按起止时间对上刚切出来的音；对不上的（表是老版本导出的）就照表里的起止时间现切一个。
    表里没有的音也留在计划里（不修）：重做的时候要靠它们知道一口气唱到哪，少了，旁边的音修出来就和上次不一样。
    唱的音和表里写的差太多，说明表不是这条人声的，抛 TuneError；两行时间叠着的也拦下来。"""
    if both := overlaps(rows):
        raise TuneError(f"{name} 不能用：\n" + "\n".join(both[:30]))
    t, hop, notes = plan["t"], plan["hop"], plan["notes"]
    c = cents_of(plan["f0"], plan["a4_hz"])
    runs = _islands(plan["f0"], c, max(1, round(cfg["segment"]["bridge_s"] / hop)))
    frames = lambda a, b: (round((a - t[0]) / hop), round((b - t[0]) / hop))  # noqa: E731
    known = {frames(v["start"], v["end"]): v for v in notes}
    out, bad, drift = [], [], []
    for r in rows:
        a, b = frames(r["start"], r["end"])
        v = known.get((a, b))
        if v is None:
            z = c[max(a, 0): max(b, 0)]
            ok = np.isfinite(z)
            if ok.sum() < 5:
                bad.append(f"第 {r['row']} 行：{r['start']:.2f}–{r['end']:.2f} 秒没有唱")
                continue
            z = np.interp(np.arange(z.size), np.flatnonzero(ok), z[ok])
            v = {"a": max(a, 0), "b": max(a, 0) + z.size, "island": next((i for i, (p, q) in enumerate(runs) if p < b and a < q), 0), "start": r["start"], "end": r["end"], "centre": centre(z, ok), "steady": True}
            v.update(lo=v["a"], hi=v["b"])
        m = re.fullmatch(r"\s*([A-Ga-g][#b♯♭]?-?\d)\s*([+-]\d+)?\s*", r["sung"])
        was = parse_note(m.group(1)) + float(m.group(2) or 0) / 100.0 if m and parse_note(m.group(1)) is not None else None
        if was is None or abs(was - v["centre"]) * 100 > 60:
            bad.append(f"第 {r['row']} 行：表里写唱的是“{r['sung']}”，这条人声在 {r['start']:.2f} 秒唱的是 {sung_name(v['centre'])}")
            continue
        if r["cents"] is not None and r["fix"] and abs(was - v["centre"]) * 100 > HAND_CENTS:
            bad.append(f"第 {r['row']} 行：修正音分是你照“{r['sung']}”写的，这条人声在 {r['start']:.2f} 秒唱的是 {sung_name(v['centre'])}，照抄会挪错")
            continue
        v = dict(v, no=r["no"], target=r["target"], fix=r["fix"], edited=r["edited"], dev=100.0 * (v["centre"] - r["target"]))
        if r["cents"] is not None and r["fix"]:
            v["cents"] = float(r["cents"])  # 你手写的数，不乘力度
        v["shift"] = 0.0 if not r["fix"] else v.get("cents", -v["dev"] * prm["strength"])
        if abs(v["shift"]) > MAX_EDIT:
            bad.append(f"第 {r['row']} 行：目标 {note_name(r['target'])} 离唱的 {sung_name(v['centre'])} 太远（要挪 {v['shift']:+.0f} 音分，最多 {MAX_EDIT:g}）")
            continue
        if r["fix"] and not r["edited"] and r["cents"] is None:
            drift.append(abs(v["shift"] - r["was"]))
        if r["edited"]:
            v["code"], v["why"] = ("修" if v["fix"] else "你改的"), "你在表里改了" + "、".join(r["edited"])
        elif v["fix"] and v.get("code") != "修":
            v["code"], v["why"] = "修", "照表修"
        elif not v["fix"] and v.get("code") in (None, "修"):
            v["code"], v["why"] = "不修", "表里写不修"
        out.append(v)
    if bad:
        raise TuneError(f"{name} 和这条人声对不上，或者有 {len(bad)} 处不能用：\n" + "\n".join(bad[:30]) + (f"\n……还有 {len(bad) - 30} 处" if len(bad) > 30 else ""))
    have, gone = [(v["a"], v["b"]) for v in out], []
    for v in notes:
        if any(p < v["b"] and v["a"] < q for p, q in have):
            continue
        if "no" in v:  # 太短的碎片没有序号，本来就不在表里
            gone.append(v["no"])
            v = dict(v, fix=False, shift=0.0, edited=["删掉"], code="你改的", why="表里删掉了这一行，不修")
        out.append(v)
    out.sort(key=lambda v: v["start"])
    say = [f"照 {name} 修：{sum(v['fix'] for v in out)} 个音要修，你改过 {sum(bool(v.get('edited')) for v in out) - len(gone)} 行"]
    for i, v in enumerate([v for v in out if "no" in v]):  # 切音没变时序号也不变；变了就重新排，免得重号
        v["no"] = i + 1
    plan["notes"] = out
    if drift and np.median(drift) > 2:
        say.append(f"你没改过的音是按现在的参数重算的，和表里写的平均差 {np.median(drift):.0f} 音分：力度这些参数和出表时不一样")
    if gone:
        say.append(f"表里少了 {len(gone)} 行（序号 {'、'.join(map(str, gone[:12]))}{' …' if len(gone) > 12 else ''}），这些音按不修处理")
    return say


# ===================================================================================== 歌词
_CJK = re.compile(r"[぀-ヿ㐀-鿿가-힣]")


def load_words(project: Path | None) -> tuple[list[dict], str]:
    """逐词时间 [{text, start, end}]，来源同 sp.py deliver：本机转写，或 id 对得上的 Suno 对齐结果。没有就是空表。"""
    if project is None:
        return [], "没有项目，表里不带歌词"
    from deliver import DeliverError, find_timing, read_timing

    f, how = find_timing(Path(project), None, None)
    if f is None:
        return [], "没有逐词时间，表里不带歌词（先跑 sp.py transcribe 就有）"
    try:
        segs, _, _ = read_timing(f)
    except (DeliverError, OSError, ValueError, KeyError, TypeError) as e:
        return [], f"{f.name} 读不了，表里不带歌词（{e}）"
    out = []
    for s in segs:
        for w in s.get("words") or []:
            text = str(w.get("word", "")).strip()
            if not text:
                continue
            a, b = float(w["start"]), float(w["end"])
            parts = [ch for ch in text if _CJK.match(ch)] if _CJK.search(text) else [text]  # 汉字、假名、谚文一字一格
            step = (b - a) / max(len(parts), 1)
            out += [{"text": p, "start": a + i * step, "end": a + (i + 1) * step} for i, p in enumerate(parts)]
    return out, f"歌词时间来自{how}"


def lyric_for(notes: list[dict], words: list[dict]) -> list[str]:
    """每个音配上唱的字：盖得最多的那个词。一个词唱了几个音，第二个起写成“词·2”。"""
    out, last, k = [], None, 0
    for v in notes:
        best, share = None, 0.0
        for i, w in enumerate(words):
            o = min(v["end"], w["end"]) - max(v["start"], w["start"])
            if o > share:
                best, share = i, o
        if best is None or share < 0.25 * min(v["end"] - v["start"], words[best]["end"] - words[best]["start"]):
            out.append("")
            continue
        k = k + 1 if best == last else 1
        last = best
        out.append(words[best]["text"] + (f"·{k}" if k > 1 else ""))
    return out


# ===================================================================================== 和弦、旋律
def load_chords(project: Path | None, seconds: float) -> tuple[list[dict] | None, str]:
    """项目里 sp.py chords 的结果，变成 [{start, end, pcs, confidence}]。时长对不上的（参考曲的、别的 take 的）不用。"""
    lack = "没有和弦识别，长音只看调和前后音（先对整曲跑 sp.py chords，长音跑调时多一个凭据）"
    if project is None:
        return None, lack
    from chords import SHAPES as QUALITIES  # 九和弦、dim7、m7b5 这些也算
    from common import read_json

    other = 0
    for f in sorted(Path(project).rglob("chords.json")):
        d = read_json(f, {}) or {}
        if abs(float(d.get("duration_s") or -99) - seconds) > 1.0:
            other += 1
            continue
        out = []
        for s in d.get("segments") or []:
            if s.get("quality") in QUALITIES and s.get("root_pc") is not None:
                out.append({"start": float(s["start"]), "end": float(s["end"]), "confidence": float(s.get("confidence") or 0), "pcs": {(int(s["root_pc"]) + i) % 12 for i in QUALITIES[s["quality"]][0]}})
        if out:
            return out, f"长音参考 {f.relative_to(project).as_posix()} 的和弦"
    return None, lack if not other else f"项目里的 chords.json 时长和这条人声对不上（{other} 份，多半是参考曲的），没有用"


def load_melody(path: Path, notes: list[dict]) -> tuple[list[dict], str]:
    """读旋律 MIDI，和人声对齐（整体挪 −0.5 到 0.5 秒里最合的一个），差整八度不算错。对不上就抛 TuneError。"""
    from audio_to_midi import SMFError, parse_smf

    path = Path(path)
    if not path.is_file():
        raise TuneError(f"没有这个旋律 MIDI: {path}")
    try:
        d = parse_smf(path)
    except SMFError as e:
        raise TuneError(f"{path.name} 读不了: {e}") from None
    mel = [{"start": n["s0"], "end": n["s1"], "midi": int(n["pitch"])} for n in d["notes"] if n["ch"] != 9 and n["s1"] > n["s0"]]
    sung = [v for v in notes if v["end"] - v["start"] >= 0.1]
    if not mel or not sung:
        raise TuneError(f"{path.name} 里没有能用的音" if not mel else "这条人声里没有切出能对的音")
    s, e, p = (np.array([m[k] for m in mel], dtype=float) for k in ("start", "end", "midi"))
    a, b, c = (np.array([v[k] for v in sung], dtype=float) for k in ("start", "end", "centre"))
    d = c[:, None] - p[None, :]
    near = np.clip(1.0 - np.abs(d - 12.0 * np.round(d / 12.0)), 0.0, 1.0)

    def agree(off):
        o = np.clip(np.minimum(b[:, None], e[None, :] + off) - np.maximum(a[:, None], s[None, :] + off), 0.0, None)
        return float((o * near).max(axis=1).sum() / (b - a).sum())

    offs = np.round(np.arange(-0.5, 0.501, 0.02), 2)
    got = np.array([agree(o) for o in offs])
    k = int(got.argmax())
    if got[k] < 0.35:
        raise TuneError(f"{path.name} 和这条人声对不上（最好也只对上 {got[k]:.0%} 的时长）：看看是不是这首歌、速度和起点一不一样")
    off = float(offs[k])
    return [dict(m, start=m["start"] + off, end=m["end"] + off) for m in mel], f"目标音听旋律 MIDI {path.name}（整体挪 {off:+.2f} 秒，对上 {got[k]:.0%} 的时长）"


# ===================================================================================== 给 vocal_chain、mix_engine 用的几步
def prepare(x, sr: int, preset: str, params: dict, key: tuple[str, str], *, f0, project: Path | None = None, offset_cents: float = 0.0, table: list[dict] | None = None, table_name: str = "表",
            melody: Path | None = None, vote: bool = False, source: dict | None = None, log=None, a4_hz: float = 440.0, seconds: float | None = None) -> dict:
    """修之前：读旁证、出计划；给了表就照表。返回 {plan 或 None, say 要写进报告的话, words, preset, stamp}。

    offset_cents：整条要先平移这么多才对上标准音（人声链里的“整条平移”那一步做），这里的偏差按平移以后算。
    source：是哪条人声 {seconds 文件多长, sha256, late_s 混音时往前挪过多少秒}，写进表、照表时核对。
    a4_hz：对着哪个标准音修（tune_ref.py 量伴奏得来）。seconds：整曲多长，认 chords.json 用；不给就用这条人声的长度。"""
    from fx_space import KEYS, SCALES

    cfg, say = config(), []
    second, late = None, float((source or {}).get("late_s") or 0.0)
    if table is not None:
        say += same_voice(table, source, table_name)
        table = [{**r, "start": r["start"] - late, "end": r["end"] - late} for r in table]
        if melody or vote:
            say.append("照表修的时候，旋律 MIDI 和第二个检测器都不用：目标音、修不修听表的")
            melody, vote = None, False
    if vote:
        second, how = second_opinion(x, sr, log)
        say.append(how)
    words, how = load_words(project)
    say.append(how)
    chords, how = load_chords(project, seconds or x.shape[0] / sr)
    if table is None:
        say.append(how)

    def tune_in(notes):
        got, how = load_melody(melody, notes)
        say.append(how)
        return got

    pcs = {(KEYS[key[0]] + i) % 12 for i in SCALES[key[1]]}
    plan = make_plan(x, sr, pcs, params, f0=f0, second=second, chords=chords, melody=tune_in if melody else None, cfg=cfg, a4_hz=a4_hz * 2.0 ** (offset_cents / 1200.0), check=table is None)
    if not plan["fit"]["ok"]:
        return {"plan": None, "say": [plan["fit"]["why"]], "fit": plan["fit"], "words": words, "preset": preset}
    if table is not None:
        say += use_table(plan, table, params, cfg, table_name)
    else:
        sure = [v for v in plan["notes"] if v["end"] - v["start"] >= 0.15 and abs(v["centre"] - round(v["centre"])) <= 0.2]
        far = sum(v["end"] - v["start"] for v in sure if round(v["centre"]) % 12 not in pcs) / max(sum(v["end"] - v["start"] for v in sure), 1e-9)
        if len(sure) >= 20 and far > cfg["target"]["off_key_warn_share"]:
            say.append(f"唱得准的音里有 {far:.0%} 不在 {' '.join(key)} 里：调很可能给错了，先核对，再用 --key、--mode 给对的")
        if any(v.get("free") and v["by"] != "旋律" for v in plan["notes"]):  # 那几段全听旋律 MIDI 的，就没有这回事
            say.append(key_words(plan["key_changes"]))
    if offset_cents:
        say.append(f"整条人声{'偏高' if offset_cents > 0 else '偏低'} {abs(offset_cents):.0f} 音分，先整条平移；逐音表里的数是平移以后的")
    return {"plan": plan, "say": say, "fit": plan["fit"], "words": words, "preset": preset, "key": key, "stamp": stamp(preset, key, source, -offset_cents, a4_hz), "late_s": late}


def start(make, offset_cents: float, notes: list[str]) -> dict:
    """出计划，要说的话记进 notes。make(整条偏多少音分) 就是调一次 prepare。返回它的结果，另加 ctx：交给 run_chain，修音那一步照这份计划做。

    整条平移要是没留下（没过验收），run_chain 会叫 tune_replan：计划是照平移以后的音高做的，要按现在的音高重做一份，不然每个音都以为自己准。"""
    prep = make(offset_cents)
    notes += prep["say"]
    if prep["plan"] is None:
        return prep
    plan = prep["plan"]

    def replan() -> None:
        new = make(0.0)
        notes[:] = [n for n in notes if n not in prep["say"]]
        if new["plan"] is None:
            for v in plan["notes"]:
                v.update(fix=False, shift=0.0, code="退回", why=new["fit"]["why"])
            plan["fit"] = new["fit"]
        else:
            plan.clear()
            plan.update(new["plan"])
            prep["stamp"] = new["stamp"]
        prep["say"] = [*new["say"], "整条平移没有留下（没过验收或没跑成）：改成一个音一个音修"]
        notes.extend(prep["say"])

    prep["ctx"] = {"tune_plan": plan, "tune_replan": replan}
    return prep


def settle(prep: dict, step: dict | None, sections: list[dict] | None = None) -> dict:
    """修完以后：那一步要是整个退回了，每个音都改成没修；出表的行和报告里的汇总。step 是人声链里修音那一步的记录，None = 还没跑（只看计划）。"""
    plan = prep["plan"]
    if step is not None and step["status"] not in ("run", "halved"):
        for v in plan["notes"]:
            if v["fix"]:
                v.update(fix=False, shift=0.0, code="退回", why=f"这一步整个没有留下：{step.get('reason_back') or step.get('verdict') or step.get('reason')}")
                v.pop("cents", None)
    notes, count = plan["notes"], {}
    for v in notes:
        count[v["code"]] = count.get(v["code"], 0) + 1
    fixed = [v for v in notes if v["fix"]]
    left = [abs(v["left"]) for v in fixed if "left" in v]
    return {"rows": rows_of(plan, prep["stamp"], sections, prep["words"], prep["late_s"]),
            "report": {"preset": prep["preset"], "fit": plan["fit"], "notes": len(notes), "fixed": len(fixed), "count": count, "said": prep["say"], "octave_frames": plan["octave_frames"], "doubt_share": plan["doubt_share"],
                       "before_median_cents": round(float(np.median([abs(v["dev"]) for v in fixed])), 1) if fixed else None, "after_median_cents": round(float(np.median(left)), 1) if left else None}}


def aside(steps: dict[str, list[dict]]) -> list[str]:
    """没有先出计划的修法（VOC.tune.light、和声轨、sp.py vocal 只写 --want 的）修的时候要提醒的，如可能转调了。steps 是每条轨的步骤记录。"""
    return [f"{k} 的 {s['atom']}：{s['info']['note']}" for k, v in steps.items() for s in v if s["atom"] in (NOTES, HARD, LIGHT) and s["status"] in ("run", "halved") and (s.get("info") or {}).get("note")]


def summary(q: dict, planned: bool = False) -> list[str]:
    """报告里的两句：切出几个音、修了几个、没修的都是什么情况。q 是 settle 的 report。"""
    return [f"切出 {q['notes']} 个音，{'要修' if planned else '修了'} {q['fixed']} 个" + (f"：离目标音的中位数从 {q['before_median_cents']} 音分到 {q['after_median_cents']} 音分（频谱法复测）" if q.get("after_median_cents") is not None else "") + "。",
            "没修的：" + ("、".join(f"{'太短的碎片（不进表）' if k == '短' else k} {n}" for k, n in sorted(q["count"].items(), key=lambda kv: -kv[1]) if k != "修") or "没有") + "。每个音的理由在逐音表里。"]
