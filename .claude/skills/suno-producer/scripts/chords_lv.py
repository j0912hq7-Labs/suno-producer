"""chords.py 的第二来源 lv-chordia：在独立环境里认一遍（大词表、认转位），再和自己的结果合成一份。

--engine lv    和弦听它的；拍子、小节、调仍是自己的；转位看贝斯
--engine both  两家一样就用；不一样时听它的，只有一种例外：根音一样、它说是普通三和弦、自己听出挂留，用自己的
               （它常把 sus2、sus4 认成大三和弦）。它说这里没有和弦，也听它的：只剩鼓、只剩说唱和鼓的地方，自己的模板总会硬凑一个
               （2026-12-28 造的 13 首里 364 拍一次都没说过没有，它说对 332 拍；有和弦的 1824 拍它一次没误说）。
               凡是两家不一样的小节，都把两家的候选列出来
低音   给了 --stems 就看贝斯轨（量基频）：在一个和弦音上连着停够两拍，就按它写转位；五音要停满一小节（和弦不到一小节，就停满整个和弦）。
       和弦没换、低音换了，也这样切成两段（C、C/E）。
       贝斯没在弹，或者一拍换一个音（走音型、经过音），就用 lv-chordia 自己认的低音，也要是和弦里的音。
对照数字见 references/local-studio.md 第 2 节。lv-chordia 1.1.0，MIT（Music X Lab）。
"""
from __future__ import annotations

import subprocess
import sys
from itertools import groupby
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import chords as ch  # noqa: E402

NAMES = {"maj": "maj", "min": "min", "7": "7", "maj7": "maj7", "min7": "m7", "sus2": "sus2", "sus4": "sus4", "sus4(b7)": "7sus4", "dim": "dim", "aug": "aug",
         "dim7": "dim7", "hdim7": "m7b5", "9": "9", "maj9": "maj9", "min9": "m9", "11": "11", "13": "13", "maj6": "maj", "min6": "min"}
STEPS = {"b2": 1, "2": 2, "9": 2, "b3": 3, "3": 4, "4": 5, "#4": 6, "b5": 6, "5": 7, "#5": 8, "b6": 8, "6": 9, "bb7": 9, "b7": 10, "7": 11}
LETTERS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
AGREE_NOTE = "agree = 这一段里两家认得一样（根音和性质，不看低音）的拍占几成。低不等于错：去 disagree 里看两家各说了什么，再听一遍"
# 两家认得一样、只有根音一样、根音也不一样时，合成出来的和弦整个认对的比例（28 道有标准答案的题，3648 拍；真歌会低一些）
CONFIDENCE = (0.94, 0.69, 0.87)
CONFIDENCE_NOTE = "confidence = 两家像这一段这样（认得一样 {}、只有根音一样 {}、根音也不一样 {}）时，合成的和弦整个认对的比例，在 28 道有标准答案的题上量的；真歌会低一些".format(*CONFIDENCE)
SUS_FROM = ("maj", "min")    # 它说是这几种、自己听出挂留时，用自己的
BASS_CLEAR = 1.15            # 贝斯弹得最久的音级要比第二久的多这么多倍才算听清（status: assumption）
STAY, STAY_FIFTH = 2, 4      # 同一个和弦里低音换成别的和弦音，停够几拍才算换了转位；五音要满一小节：根音两拍、五音两拍来回走是伴奏型（status: assumption）
BASS_HZ = (29.0, 400.0)      # 贝斯基频的范围
BEAT_LEAST = 0.25            # 一拍里贝斯响不到这么多，就当这一拍没弹（status: assumption）
BASS_QUIET_DB = 30.0         # 比这条贝斯轨响的地方（95 分位）轻这么多，就当它没在弹（status: assumption）


def ready() -> tuple[Path | None, str | None]:
    """(环境的 Python, 用不了的原因)。"""
    import studio_tools as st
    from lv_chordia_worker import lacking

    py = st.tool("post_python")
    if not py:
        return None, f"没有 {st.studio_paths()['post_python']}"
    root = py.parent.parent
    if not any(True for p in ("Lib/site-packages/lv_chordia", "lib/python*/site-packages/lv_chordia") for _ in root.glob(p)):
        return None, f"{root} 里没装 lv-chordia"
    lacks = lacking(root)  # 和小工人点的是同一批文件
    return (None, f"{root / 'share/lv-chordia/cache_data'} 里缺权重 {'、'.join(Path(x).name for x in lacks)}") if lacks else (py, None)


def recognise(audio: Path, work: Path, harm: np.ndarray | None = None) -> tuple[list, dict]:
    """叫小工人认一遍，返回 ([[起, 止, 'C:maj/3'], …], {seconds, device})。harm: 有分轨时给和声轨之和（22.05 kHz），听它比听整混准。"""
    import studio_tools as st
    from common import read_json, write_json, write_wav

    py, why = ready()
    if not py:
        raise FileNotFoundError(why)
    work.mkdir(parents=True, exist_ok=True)
    if harm is not None:
        audio = work / "harmonic.wav"
        write_wav(audio, harm / max(1.0, float(np.max(np.abs(harm)))), ch.ANALYSIS_SR, "PCM_16")
    job, out = work / "lv-chordia.job.json", work / "lv-chordia.json"
    out.unlink(missing_ok=True)  # 上次的结果不能当成这次的
    write_json(job, {"audio": str(Path(audio).resolve()), "out": str(out)})
    try:
        r = st.run_restart([py, "-I", Path(_HERE) / "lv_chordia_worker.py", job], work / "lv-chordia.log", timeout=1800, label="lv-chordia")
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"{e.timeout:.0f} 秒还没跑完，已经停掉") from None
    rows = (read_json(out) or {}).get("segments")
    if not rows:
        raise RuntimeError("它跑完了，一段都没还回来")
    return rows, st.last_json(r.stdout) or {}


def parse(label: str) -> tuple[int, str, int] | None:
    """'Bb:min7/b3' → (根音音级, 性质, 低音音级)；N、X → None。"""
    if label in ("N", "X", ""):
        return None
    head, _, bass = label.partition("/")
    root, _, q = head.partition(":")
    pc = (LETTERS[root[0]] + root.count("#") - root[1:].count("b")) % 12
    return pc, NAMES[q or "maj"], (pc + STEPS[bass]) % 12 if bass else pc


def on_beats(rows: list, edges: np.ndarray) -> list:
    """每一拍取占得最久的那个和弦。"""
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        t: dict = {}
        for s, e, lab in rows:
            o = min(b, e) - max(a, s)
            if o > 0:
                t[lab] = t.get(lab, 0.0) + o
        out.append(parse(max(t, key=t.get)) if t else None)
    return out


def low_notes(y: np.ndarray, sr: int, edges: np.ndarray) -> np.ndarray:
    """每一拍里贝斯弹了哪些音级、各多久（帧数），[拍, 12]。

    量基频，不看色度：Db1、Eb1 这么低的音，三次谐波常比基频响，色度会把五音当成低音（2026-12-28 一首真歌上，贝斯弹 Db 写成了 Db/Ab）。
    贝斯没在弹的地方全是 0：那里剩的是别的乐器漏进来的一点声音，不能拿来定转位。"""
    from fx_space import track_f0

    t, f, _ = track_f0(y, sr, fmin=BASS_HZ[0], fmax=BASS_HZ[1], hop_ms=10.0)
    c = np.concatenate([[0.0], np.cumsum(np.square(y, dtype=np.float64))])
    a, i, b = (np.clip(((t + d) * sr).astype(int), 0, len(y)) for d in (-0.025, 0.0, 0.025))
    # 前后各 25 毫秒都够响才算在弹：刚停的那两三帧，音高已经是漏进来的音，平均音量却还够
    level = 10 * np.log10(np.minimum((c[i] - c[a]) / np.maximum(i - a, 1), (c[b] - c[i]) / np.maximum(b - i, 1)) + 1e-20)
    k = np.searchsorted(edges, t, side="right") - 1
    on = np.isfinite(f) & (level > np.percentile(level, 95) - BASS_QUIET_DB) & (k >= 0) & (k < len(edges) - 1)
    out = np.zeros((len(edges) - 1, 12))
    np.add.at(out, (k[on], np.round(69 + 12 * np.log2(f[on] / 440.0)).astype(int) % 12), 1.0)
    out[out.sum(axis=1) < BEAT_LEAST * np.diff(edges) * 100] = 0  # 上一个音拖过来的一点尾巴，不算这一拍弹的
    return out


def bass_of(bass: np.ndarray, a: int, b: int) -> int | None:
    """第 a 到 b 拍里贝斯弹得最久的音级；第一拍算两份（转位听的是和弦落下来那一下）。没在弹、或者不够突出就返回 None。"""
    e = bass[a:b].sum(axis=0) + bass[a]
    k = np.argsort(e)[::-1]
    return int(k[0]) if e[k[0]] > 0 and e[k[0]] >= BASS_CLEAR * e[k[1]] else None


def inversions(bass: np.ndarray | None, got: list, a: int, b: int) -> list[tuple[int, int, int]]:
    """第 a 到 b 拍是同一个和弦，低音怎么走：[(起拍, 止拍, 低音音级), …]，至少一段。got 是逐拍的 (根音, 性质, lv 认的低音)。

    贝斯轨上停稳了的音才算数。一拍换一个的走音型、经过音不算，那几拍听 lv 的；它给的低音不是和弦里的音就写原位。"""
    r, q = got[a][:2]
    tones = {(r + x) % 12 for x in (*ch.SHAPES[q][0], *((10, 11) if q in ("maj", "min") else ()))}  # Am/G、C/B：三和弦的低音还可以是七音
    need = lambda p: min(b - a, STAY_FIFTH if (p - r) % 12 in (6, 7, 8) else STAY)  # noqa: E731

    def other(i, j):  # 走音型从根音起步就是原位；不然听 lv 认的低音，占一半以上才算
        if bass is not None and bass_of(bass, i, i + 1) == r:
            return int(r)
        near = [x[2] for x in got[i:j] if x[2] != r and x[2] in tones]
        p = max(set(near), key=near.count) if near else r
        return int(p) if near.count(p) * 2 > j - i else int(r)

    quiet = [0] * (b - a)  # 每一拍：贝斯在这儿连着歇几拍；在弹是 0
    for o, g in groupby(range(a, b), key=lambda k: bass is not None and not bass[k].any()):
        ks = list(g)
        quiet[ks[0] - a:ks[-1] - a + 1] = [len(ks) * o] * len(ks)
    groups, run = [], 0  # [低音, 起拍, 最多连着停了几拍]；弹完歇着不到一小节的，还算那个音，但不计拍数；歇得更久的听 lv 的
    for k, q0 in zip(range(a, b), quiet):
        hold = bool(groups) and 0 < q0 < ch.BEATS_PER_BAR
        p = groups[-1][0] if hold else got[k][2] if bass is None or q0 else bass_of(bass, k, k + 1)
        if p in tones and not (groups and groups[-1][0] == p):
            groups.append([p, k, 0])
            run = 0
        run = (run + (not hold)) if p in tones else 0  # 中间弹了别的音，就要从头数：E F E D 里没有一个音停住
        if groups:
            groups[-1][2] = max(groups[-1][2], run)
    parts = []  # [低音, 起拍]；没停稳、又够一小节的一截听 lv 的，不够一小节的并进前一段；开头从根音往上走的（C D Eb | E），走的那几拍是原位
    for i, (p, s, n) in enumerate(groups):
        e = groups[i + 1][1] if i + 1 < len(groups) else b
        if n >= need(p):
            parts.append([p, s, e])
        elif parts and parts[-1][0] is None:
            parts[-1][2] = e
        else:
            parts.append([None, s, e])
    parts = [[other(s, e) if p is None else p, s] for p, s, e in parts if p is not None or e - s >= ch.BEATS_PER_BAR or s == a and e - s >= STAY and bass is not None and bass_of(bass, a, a + 1) == r]
    parts = [x for i, x in enumerate(parts) if not i or x[0] != parts[i - 1][0]] or [[other(a, b), a]]
    parts[0][1] = a
    return [(s, e, int(p)) for (p, s), e in zip(parts, [x[1] for x in parts[1:]] + [b])]


def merge(own: list, lv: list, how: str) -> list:
    """逐拍合成 (根音, 性质, lv 认的低音)。own、lv 是逐拍的 (根音, 性质[, 低音]) 或 None（没有和弦）。"""
    out = []
    for o, v in zip(own, lv):
        if v is None:
            out.append(None)
        elif how == "both" and o and o[0] == v[0] and v[1] in SUS_FROM and o[1] in ("sus2", "sus4"):
            out.append((v[0], o[1], v[2] if (v[2] - v[0]) % 12 in ch.SHAPES[o[1]][0] else v[0]))  # 它给的低音是三音时，挂留和弦里没有这个音
        else:
            out.append(v)
    return out


def apply(res: dict, rows: list, how: str) -> dict:
    """把 chords.analyze 的结果换成合成后的：segments、beat_chords、和声计划要用的内部字段。拍子、小节、调不动。"""
    names, tonic, mode, o0, bpb = res["_names"], res["_tonic"], res["_mode"], res["first_downbeat_index"], ch.BEATS_PER_BAR
    edges, NS = res["_edges"], res["_n_state"]
    own = [None if p == NS else res["_labels"][p] for p in res["_path"]]
    lv = on_beats(rows, edges)
    got = merge(own, lv, how)
    bass = None if res["_bass"] is None else low_notes(res["_bass"], ch.ANALYSIS_SR, edges)
    segs, labels, path, used = [], [], [], []  # labels 每段一个；没有和弦的段在 path 里先记 None，最后换成 len(labels)
    cuts = runs(got, bass)
    for i, j, b in cuts:
        seg = {"start": ch._r(edges[i], 3), "end": ch._r(edges[j], 3), "beats": j - i, "bar": (i - o0) // bpb + 1, "beat_in_bar": (i - o0) % bpb + 1}
        how_near = [0 if (a and a[:2]) == (b and b[:2]) else 1 if a and b and a[0] == b[0] else 2 for a, b in zip(own[i:j], lv[i:j])]
        seg.update(agree=ch._r(how_near.count(0) / (j - i), 2), confidence=ch._r(np.mean([CONFIDENCE[k] for k in how_near]), 3))
        if got[i] is None:
            seg.update(chord="N", root=None, quality="N", roman=None)
            path += [None] * (j - i)
        else:
            r, q = got[i][:2]
            seg.update(chord=ch.chord_name(r, q, names), root=names[r], root_pc=int(r), quality=q, roman=ch.roman_conventional(r, q, tonic, mode) if tonic is not None else None,
                       bass=names[b], bass_pc=int(b))
            if b != r:
                seg["symbol"] = f"{seg['chord']}/{names[b]}"
            path += [len(labels)] * (j - i)
            labels.append((r, q, b))
        segs.append(seg)
        used += [seg.get("symbol", seg["chord"])] * (j - i)
    name = lambda x: "N" if x is None else ch.chord_name(x[0], x[1], names)  # noqa: E731
    slash = lambda x: name(x) + (f"/{names[x[2]]}" if x and x[2] != x[0] else "")  # noqa: E731
    mine = [None if x is None else (*x[:2], x[0]) for x in own]  # 自己的模板不认转位：有贝斯轨就配上贝斯轨的低音再比，没有就只比和弦名
    if bass is not None:
        mine = [None if mine[i] is None else (*mine[i][:2], b) for i, j, b in runs(mine, bass) for _ in range(j - i)]
    said = slash if bass is not None else name
    diff = []
    for s in range(o0 - bpb if o0 else 0, len(got), bpb):
        a, b = max(0, s), min(len(got), s + bpb)
        if [said(v) for v in mine[a:b]] != [said(v) for v in lv[a:b]]:
            diff.append({"bar": (s - o0) // bpb + 1, "start": ch._r(edges[a], 3), "own": _run([slash(v) for v in mine[a:b]]), "lv": _run([slash(v) for v in lv[a:b]]), "used": _run(used[a:b])})
    return {**res, "confidence_note": CONFIDENCE_NOTE, "agree_note": AGREE_NOTE, "segments": segs, "beat_chords": [None if g is None else name(g) for g in got], "disagree": diff,
            "_labels": labels, "_path": [len(labels) if x is None else x for x in path], "_n_state": len(labels)}


def runs(got: list, bass: np.ndarray | None) -> list[tuple[int, int, int | None]]:
    """逐拍的结果合成段：[(起拍, 止拍, 低音)]。和弦一样的并在一起，低音换了再切。"""
    out, i = [], 0
    while i < len(got):
        j = i + 1
        while j < len(got) and (got[j] is None) == (got[i] is None) and (got[i] is None or got[j][:2] == got[i][:2]):
            j += 1
        out += [(i, j, None)] if got[i] is None else inversions(bass, got, i, j)
        i = j
    return out


def _run(xs: list[str]) -> str:
    """['G','G','Em','Em'] → 'G Em'。"""
    return " ".join(x for i, x in enumerate(xs) if not i or x != xs[i - 1])
