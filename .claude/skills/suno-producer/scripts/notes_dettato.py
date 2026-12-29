"""notes.py 的来源 dettato：叫独立环境里的小工人（dettato_worker.py）转，再用音频把几处短板补上。

补的都是在有标准答案的题上量出来的（38 条单轨，数字见 references/post/transcription.md）：
  贝斯的八度   低音弦的二次谐波常比基频响，它会整条高八度。音头里低八度的奇次谐波占得多，就移下来；
               低八度那个音自己转出来了、还在响时不移，奇次谐波是它的（八度跳的贝斯）
  力度         音高模型只给把握，不给力度。按音头的响度量，量完只写进音符，不拿来删音
  鼓的起音     它按 20 毫秒一格出，贴到音频里最近的起音上
  两种镲       敲一下叮叮镲，它常顺带报一下踩镲。有叮叮镲的那一刻不要踩镲
  贝斯的泛音   它按多声部听，真歌的贝斯里常把泛音也报成音。和低音一起起来的，低音还在响时冒出来、音频里又没有新起音的，整个去掉
没补的：嗵鼓容易漏；教堂式的管风琴音色（低八度也在响）整条不准。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# 都是待确认假设（status: assumption），只在上面那 38 条题和一首真歌的贝斯上定过
ODD_SHARE = 0.20         # 低八度的奇次谐波占音头能量多少，算高了八度
HARMONIC = (12, 19, 24, 28, 31, 34, 36)  # 泛音比基音高几个半音
TOGETHER_S, SAME_S = 0.15, 0.06          # 泛音比基音早晚多少以内算跟着它来的；几乎同一下起的，差几个半音都只留低的
NEW_S, SURE = 0.05, 0.97                 # 低音还在响时起的高音，离音频起音这么近、或者模型的把握有这么高，才算新弹的
SNAP_S = 0.03            # 鼓点离音频起音多近就贴过去
SAME_HIT_S = 0.03        # 两种镲差多少以内算同一下
RIDE, HATS = (51, 53, 59), (42, 44)
VEL_TOP, VEL_LOW = 112, 25
# 挑来源时别的来源要比它高出多少才换。吻合分比的是渲染回去像不像，音色像的占便宜，不等于音符对：32 条题上只按分数挑，平均 F1 是 0.83，
# 让 0.25 分以上是 0.94，只用旧来源是 0.68。真歌里它明显转错的那一次差 0.37，所以取 0.3
LEAD = 0.3
WHY = "吻合分比的是渲染回去像不像，音色像的占便宜。有标准答案的 32 条题上，只按分数挑，平均 F1 是 0.83，先用它是 0.94。"


def rank(engine: str, score: float) -> float:
    """挑来源时排队用的分：dettato 加 LEAD。"""
    return score + (LEAD if engine == "dettato" else 0.0)


def ready() -> tuple[Path | None, Path | None, str | None]:
    """(环境的 Python, 权重目录, 用不了的原因)。只看文件在不在，不启动。"""
    import studio_tools as st
    from dettato_worker import lacking

    py, models = st.tool("post_python"), st.tool("post_models")
    if not py:
        return None, None, f"没有 {st.studio_paths()['post_python']}"
    root = py.parent.parent
    if not any(True for p in ("Lib/site-packages/dettato", "lib/python*/site-packages/dettato") for _ in root.glob(p)):
        return None, None, f"{root} 里没装 dettato"
    w = Path(models or st.studio_paths()["post_models"]) / "dettato"
    lacks = lacking(w, ("drums", "tonal"))  # 和小工人点的是同一批文件
    return (None, None, f"{w} 里缺 {'、'.join(lacks)}") if lacks else (py, w, None)


def _peaks(m: np.ndarray, sr: int, t: float, secs: float, freqs) -> np.ndarray:
    """从 t 秒起 secs 秒这一小段，在每个频率 ±3% 里最大的功率。"""
    a = max(0, int(t * sr))
    seg = m[a:a + max(256, int(secs * sr))]
    if seg.size < 256:
        return np.zeros(len(freqs))
    n = max(1 << 15, seg.size)
    p, df = np.abs(np.fft.rfft(seg * np.hanning(seg.size), n)) ** 2 / seg.size, sr / n
    out = []
    for f in freqs:
        i, j = int(f * 0.97 / df), int(f * 1.03 / df) + 2
        out.append(float(p[i:j].max()) if i < p.size - 1 else 0.0)
    return np.array(out)


def fix_octave(notes: list[dict], m: np.ndarray, sr: int, low: int) -> tuple[list[dict], int]:
    """单音低音轨：找到的音其实高了八度的，移下来。返回 (音符, 移了几个)。

    真音低八度时，0.5、1.5、2.5 倍处是它的一、三、五次谐波，有实打实的能量；真音没错时那几处是空的。
    低八度那个音本来就转出来了，起音时它在响、或者大半时间和它一起响，就不移：那几处的能量是它的。"""
    out, moved, kept = [], 0, []
    for n in sorted(notes, key=lambda n: n["pitch"]):  # 从低到高：轮到一个音时，低八度的那些已经定了
        if any(x["pitch"] == n["pitch"] - 12 and (x["on"] <= n["on"] < x["off"] or min(x["off"], n["off"]) - max(x["on"], n["on"]) >= (n["off"] - n["on"]) / 2) for x in kept):
            out.append(n)
            kept.append(n)
            continue
        f0 = 440.0 * 2 ** ((n["pitch"] - 69) / 12)
        p = _peaks(m, sr, n["on"] + 0.03, min(0.25, max(0.1, n["off"] - n["on"])), [f0 * h for h in (0.5, 1, 1.5, 2, 2.5, 3)])
        down = n["pitch"] - 12 >= low and p.sum() > 0 and p[[0, 2, 4]].sum() / p.sum() > ODD_SHARE and p[0] > 0.02 * p[1]
        moved += bool(down)
        out.append({**n, "pitch": n["pitch"] - 12} if down else n)
        kept += [] if down else [n]
    return sorted(out, key=lambda n: (n["on"], n["pitch"])), moved


def one_voice(notes: list[dict], onsets: np.ndarray | None = None) -> tuple[list[dict], int]:
    """贝斯一次只弹一个音。返回 (音符, 去掉几个)。

    去掉的整个去掉，露出来的头尾不留：和低音一起起来的泛音；低音还在响时冒出来、音频里又没有新起音的高音。
    剩下的都是真弹的，新的一起，旧的就停，停了不再接回来。
    比最短的音还短的（底鼓漏进来的一下，常比真音低）不拿来比，也不截断别人；
    同一个音高：同一下起的，或者整个落在长音里面、又没有新起音的，是它的碎片，并回去；又弹了一下的，接着响到原来那个停的地方。"""
    from notes import MIN_NOTE_S

    tiny = lambda x: x["off"] - x["on"] < MIN_NOTE_S["mono"]  # noqa: E731
    ns, on, keep = sorted(notes, key=lambda n: (n["on"], n["pitch"])), np.asarray([] if onsets is None else onsets, dtype=float), []
    for n in ns:
        long, new = n["off"] - n["on"], n["conf"] >= SURE or bool(on.size and np.abs(on - n["on"]).min() <= NEW_S)
        for x in ns:
            up, late, both = n["pitch"] - x["pitch"], n["on"] - x["on"], min(x["off"], n["off"]) - max(x["on"], n["on"])
            if up > 0 and not tiny(x) and (abs(late) <= (TOGETHER_S if up in HARMONIC else SAME_S) and both >= min(long, x["off"] - x["on"]) / 2 or late > 0 and not new and both >= long / 2):
                break
        else:
            last = next((x for x in reversed(keep) if not tiny(x)), None)
            if last and last["pitch"] == n["pitch"] and n["on"] < last["off"]:
                if n["on"] - last["on"] <= SAME_S or n["off"] <= last["off"] and not new:
                    last["off"] = max(last["off"], n["off"])
                    continue
                n = {**n, "off": max(n["off"], last["off"])}
            if last and not tiny(n):
                last["off"] = min(last["off"], n["on"])
            keep.append(dict(n))
    return [n for n in keep if n["off"] > n["on"]], len(ns) - len(keep)


def velocity(notes: list[dict], m: np.ndarray, sr: int) -> list[dict]:
    """力度按音头响度量：这个音前六个谐波在起音后 120 毫秒里的能量，95 分位对到 VEL_TOP。
    起音前就在响的不减掉：试过三种减法，和真实力度的相关都更低（24 条题平均 0.40–0.44，不减是 0.45）。"""
    if not notes:
        return notes
    lev = np.array([10 * np.log10(_peaks(m, sr, n["on"], 0.12, [440.0 * 2 ** ((n["pitch"] - 69) / 12) * h for h in range(1, 7)]).sum() + 1e-20) for n in notes])
    v = VEL_TOP * 10 ** ((lev - np.percentile(lev, 95)) / 40)  # 通用 MIDI 的力度曲线：分贝 = 40·log10(力度 / 127)
    return [{**n, "vel": int(np.clip(round(x), VEL_LOW, 127))} for n, x in zip(notes, v)]


def snap_hits(notes: list[dict], onsets: np.ndarray) -> list[dict]:
    """鼓点贴到最近的音频起音，离得远的不动。"""
    if not len(onsets):
        return notes
    out = []
    for n in notes:
        d = float(onsets[int(np.argmin(np.abs(onsets - n["on"])))]) - n["on"]
        d = d if abs(d) <= SNAP_S else 0.0
        out.append({**n, "on": n["on"] + d, "off": n["off"] + d})
    return sorted(out, key=lambda n: (n["on"], n["pitch"]))


def one_cymbal(notes: list[dict]) -> tuple[list[dict], int]:
    """有叮叮镲的那一刻，去掉同时报的闭镲和脚踩镲。返回 (音符, 去了几个)。"""
    ride = np.array([n["on"] for n in notes if n["pitch"] in RIDE])
    keep = [n for n in notes if not (n["pitch"] in HATS and ride.size and np.abs(ride - n["on"]).min() <= SAME_HIT_S)]
    return keep, len(notes) - len(keep)


def polish(rows: list, role: str, kind: str, stem: dict, low: int) -> tuple[list[dict], dict]:
    """小工人给的 [起, 止, 音高, 强度] → notes.py 的音符，加上改了什么。stem: {m, sr, onsets}。"""
    from notes import note

    if kind == "drums":
        ns = snap_hits([note(a, b, p, 127 * v, v) for a, b, p, v in rows], stem["onsets"])
        ns, k = one_cymbal(ns)
        return ns, {"叮叮镲带出来的踩镲去掉": k} if k else {}
    ns = [note(a, b, p, 80, v) for a, b, p, v in rows]
    k = 0
    if role == "bass":
        ns, k = fix_octave(ns, stem["m"], stem["sr"], low)
    return velocity(ns, stem["m"], stem["sr"]), {"高八度移下来": k} if k else {}


def tidy(notes: list[dict], role: str, onsets: np.ndarray | None = None) -> tuple[list[dict], dict]:
    """notes.clean 那一套，三处不同：挨着的同音高不合并（它分得清同音反复）；不按力度删（轻音也是真音，多报的本来就少）；
    贝斯先去泛音、变成一次一个音。onsets: 这条轨在音频里的起音。"""
    from notes import ROLES, clean

    if ROLES.get(role, ROLES["other"])["kind"] == "drums":
        return clean(notes, role)
    k = 0
    if role == "bass":  # 主唱走 clean 里的规则，同时响的留高的：旋律通常在上面
        notes, k = one_voice(notes, onsets)
    out, st = clean([{**n, "vel": 80, "loud": n["vel"]} for n in notes], role, None, True)
    if k:
        st = {"贝斯的泛音去掉": k, **st}
    return [{**{x: v for x, v in n.items() if x != "loud"}, "vel": n["loud"]} for n in out], st
