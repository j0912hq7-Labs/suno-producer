"""母带：做到流媒体规格（默认 -14 LUFS，真峰值不高于 -1.0 dBTP）。

默认链路：20 Hz 四阶高通 → 流派模板的 EQ（可空）→ 响度搜索 + 真峰值限幅 → 24-bit WAV（另出 16-bit TPDF 抖动版、MP3 试听）
→ 用 ffmpeg 的 ebur128（和 QC 闸门同一把尺）复核，超了就降天花板重做。

限幅器：默认用 fx_core 的真峰值限幅（8 倍过采样检测、5 ms 前视、20 ms 保持、释放同模板），持续低音压 6 dB 时谐波失真在 −80 dB 以下（自测量的）。
写 limiter_mode: legacy（模板的 master 小节）或 --limiter-mode legacy 用回以前的算法，结果和以前逐样本相同；
旧算法在大约 45 Hz 以下、压得多时有谐波失真。

可选链（不写就不启用）：模板的 master.chain，或 --chain <yaml>。写法和环节见 references/post/master/chain-example.yaml。
启用后会同时算一版默认链，两版做等响度对比；有客观倒退就写进报告，并留下默认链的版本。
--auto 先量整曲，按目标给出建议链，只写进报告；加 --apply-auto 才照着做。

各步都不以去除 Suno 的标记为目的。母带是新写出的文件，不带源文件的容器标签；原始下载件在 04_takes、05_stems 里逐字节保留。
退出码：0 完成；1 没收敛或处理失败；2 参数、链文件有误。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

from common import SKILL_DIR, db, find_tool, is_lossless_codec, load_genre, now_iso, read_audio, run, sha256_file, true_peak_db, utf8_stdio, write_json, write_wav

DATA_DIR = SKILL_DIR / "references" / "post" / "master"
LIMITER_MODES = ("tp", "legacy")
CHAIN_REFUSED = {"limiter_tp": "限幅固定在链的后面，不用写进链里", "dither": "抖动由母带在写 16-bit 时做，不写进链里"}
LOOKAHEAD_MS = 5.0
LUFS_FLOOR = -70.0  # pyloudnorm's absolute gate: anything quieter is not measurable
MAX_ATTEMPTS = 4


def _lufs(y_nc: np.ndarray, sr: int) -> float:
    import pyloudnorm as pyln

    return float(pyln.Meter(sr).integrated_loudness(y_nc.astype(np.float64)))


def _release_pass():
    """The limiter release recursion (gain may only recover slowly). numba used to compile the per-sample loop;
    Smart App Control blocks numba, so this is the exact vectorised form in sac_compat (same result to 1e-9)."""
    from sac_compat import release_pass

    return release_pass


def peak_envelope(x: np.ndarray, oversample: int = 4, block: int = 1 << 20) -> np.ndarray:
    """Per-sample 'true' peak: max over channels and over the oversampled points that follow each sample."""
    from scipy.signal import resample_poly

    n = x.shape[0]
    out = np.empty(n, dtype=np.float32)
    pad = 512
    for s in range(0, n, block):
        a, b = max(0, s - pad), min(n, s + block + pad)
        up = np.abs(resample_poly(x[a:b], oversample, 1, axis=0))  # ((b-a)*oversample, ch)
        m = min(block, n - s)
        lo = (s - a) * oversample
        seg = up[lo : lo + m * oversample].reshape(m, oversample, -1)
        out[s : s + m] = seg.max(axis=(1, 2))
    return out


def limit(x: np.ndarray, p: np.ndarray, gain_lin: float, sr: int, ceiling_db: float, release_ms: float, release_pass) -> tuple[np.ndarray, float]:
    """Apply gain then a linked-channel look-ahead peak limiter. `p` is peak_envelope() of the UNGAINED signal.
    The gain curve is <= (ceiling / peak) at every sample, so the estimated true peak never exceeds the ceiling."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d

    c = 10 ** (ceiling_db / 20)
    g_req = np.minimum(1.0, c / np.maximum(p.astype(np.float64) * gain_lin, 1e-12))
    la = max(1, int(sr * LOOKAHEAD_MS / 1000))
    g_min = minimum_filter1d(g_req, size=2 * la + 1, mode="nearest")
    g_smooth = uniform_filter1d(g_min, size=la + 1, mode="nearest")
    g = release_pass(g_smooth, float(np.exp(-1.0 / (release_ms / 1000 * sr))))
    y = (x * (gain_lin * g)[:, None]).astype(np.float32)
    return y, float(-20 * np.log10(max(g.min(), 1e-12)))


def solve_gain(f, g0: float, tol: float = 0.05, max_iter: int = 20, accept: float = 0.3):
    """Find pre-gain (dB) with f(g) = LUFS_after - target ~ 0. Returns (g, err, converged).

    f is only piecewise non-decreasing: the BS.1770 relative gate can make loudness FALL as gain rises. If that shows
    up, take the closest point already seen within `accept` instead of bisecting across the jump into far harder limiting.
    """
    pts: list[tuple[float, float]] = []
    lo = hi = None  # lo: f<0 (too quiet) at the largest such g; hi: f>0 (too loud) at the smallest such g
    g = g0
    for _ in range(max_iter):
        e = f(g)
        pts.append((g, e))
        if abs(e) <= tol:
            return g, e, True
        s = sorted(pts)
        if any(b[1] < a[1] for a, b in zip(s, s[1:])):
            near = [t for t in pts if abs(t[1]) <= accept]
            if near:
                b_ = min(near, key=lambda t: abs(t[1]))
                return b_[0], b_[1], True
        if e < 0:
            lo = (g, e) if lo is None or g > lo[0] else lo
        else:
            hi = (g, e) if hi is None or g < hi[0] else hi
        if lo and hi:
            g_new = lo[0] + (hi[0] - lo[0]) * (-lo[1]) / (hi[1] - lo[1])
            if not (min(lo[0], hi[0]) < g_new < max(lo[0], hi[0])):
                g_new = (lo[0] + hi[0]) / 2
        else:
            g_new = float(np.clip(g - e, g - 12, g + 12))
        g = g_new
        if g > 60:
            break
    best = min(pts, key=lambda t: abs(t[1]))
    return best[0], best[1], abs(best[1]) <= 0.15


# ============================================================ 数据和可选链
def settings() -> dict:
    """references/post/master/master.yaml：限幅默认值、自动建议规则、倒退判定。"""
    import yaml

    return yaml.safe_load((DATA_DIR / "master.yaml").read_text(encoding="utf-8-sig"))


def target_curve(which: str, family: str) -> dict:
    """match_eq 的目标曲线：family = 流派族目标里的频带形状；其他名字到 curves.yaml 里找。"""
    import yaml

    if which == "family":
        import post_measure as pm

        t = pm.load_targets(family)["band_target"]["bands"]
        return {"freq_hz": [round(float(np.sqrt(lo * hi)), 1) for lo, hi in (pm.BANDS[k] for k in t)],
                "db": [float(v["value"]) for v in t.values()], "basis": "octave_band"}
    curves = yaml.safe_load((DATA_DIR / "curves.yaml").read_text(encoding="utf-8-sig"))["curves"]
    if which not in curves:
        raise ValueError(f"没有这条目标曲线: {which}（可用: family、{'、'.join(curves)}）")
    c = curves[which]
    return {"freq_hz": [float(p[0]) for p in c["points"]], "db": [float(p[1]) for p in c["points"]], "basis": c["basis"]}


def load_chain(spec, st: dict | None = None) -> list[dict]:
    """把链的写法（YAML 路径、列表、{chain: [...]}、None 或 "none"）整理成步骤列表并逐条核对。有问题抛 ValueError。

    环节就是 fx_registry 里的效果器，另有两处是母带自己的：
    sections  按段落加减增益，params: {gains_db: {段名: dB}, ramp_ms}
    match_eq  的 params 里多一个 target: family 或 curves.yaml 的 id"""
    import fx_registry

    if spec is None or (isinstance(spec, str) and spec.strip().lower() in ("", "none")):
        return []
    if isinstance(spec, (str, Path)):
        import yaml

        p = Path(spec)
        if not p.is_file() and not p.is_absolute():
            p = DATA_DIR / p
        if not p.is_file():
            raise ValueError(f"找不到链文件: {spec}")
        try:
            spec = yaml.safe_load(p.read_text(encoding="utf-8-sig"))
        except yaml.YAMLError as e:
            raise ValueError(f"链文件不是合法的 YAML: {e}") from None
    if isinstance(spec, dict):
        spec = spec.get("chain")
    if not isinstance(spec, list):
        raise ValueError("链要是一个列表，或者 {chain: [...]}")
    st = st or settings()
    out: list[dict] = []
    for i, raw in enumerate(spec, 1):
        if not isinstance(raw, dict) or not raw.get("fx"):
            raise ValueError(f"链第 {i} 步缺 fx")
        name, params = str(raw["fx"]), raw.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError(f"链第 {i} 步的 params 要是映射")
        if name in CHAIN_REFUSED:
            raise ValueError(f"链第 {i} 步 {name}：{CHAIN_REFUSED[name]}")
        if name == "clipper" and i != len(spec):
            raise ValueError("clipper 只能放在链的最后一步（它要等响度增益定了才削，后面紧接限幅）")
        if name == "sections":
            _check_section_params(params, st)
            if float(raw.get("wet", 1.0)) != 1.0:
                raise ValueError("sections 不支持 wet")
            out.append({"fx": name, "params": dict(params), "wet": 1.0, "bypass": bool(raw.get("bypass", False)), "atom": raw.get("atom"), "note": raw.get("note")})
            continue
        extra = {}
        if name == "match_eq":
            params = {**{k: v for k, v in st["match_eq_defaults"].items() if k not in ("status", "source")}, **params}
            if "target" in params:
                if params.get("curve") is not None:
                    raise ValueError("match_eq 的 target 和 curve 只能写一个")
                extra["target"] = str(params.pop("target"))
                target_curve(extra["target"], "default")  # 只核对名字
        try:
            step = fx_registry.normalize_chain([{**raw, "params": params}])[0]
        except KeyError as e:  # 效果器名字不对
            raise ValueError(f"链第 {i} 步：{e.args[0] if e.args else e}") from None
        out.append({**step, **extra})
    return out


def _check_section_params(params: dict, st: dict) -> None:
    extra = sorted(set(params) - {"gains_db", "ramp_ms"})
    if extra:
        raise ValueError(f"sections 有不认识的参数: {', '.join(extra)}")
    gains = params.get("gains_db")
    if not isinstance(gains, dict) or not gains:
        raise ValueError("sections 要写 gains_db: {段名: dB}")
    lim = float(st["sections"]["max_abs_db"])
    for k, v in gains.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not abs(float(v)) <= lim:
            raise ValueError(f"sections 的 {k} 要在正负 {lim:g} dB 之内: {v!r}")
    if not 0.0 <= float(params.get("ramp_ms", 0.0)) <= 5000.0:
        raise ValueError("sections 的 ramp_ms 要在 0 到 5000 之间")


def section_gain_curve(n: int, sr: int, sections: list[dict], gains_db: dict, ramp_ms: float) -> tuple[np.ndarray, dict]:
    """逐样本的段落增益（dB）。斜坡是升余弦，在下一段开始之前走完。第一段之前沿用第一段的值。

    段名先找完全一样的，再找最长的开头：写 Verse 管 Verse 1、Verse 2；Chorus 不会碰到 Pre-Chorus。"""
    if not sections:
        raise ValueError("sections 要有段落时间：项目的 project.json 里没有 sections，也没有用 --sections 给")
    low = {str(k).strip().casefold(): float(v) for k, v in gains_db.items()}
    used, rows = set(), []
    for s in sorted(sections, key=lambda s: float(s["start_s"])):
        nm = str(s["name"]).strip().casefold()
        hit = nm if nm in low else max((k for k in low if nm.startswith(k)), key=len, default=None)
        used.add(hit)
        rows.append({"name": s["name"], "start_s": round(float(s["start_s"]), 3), "gain_db": low[hit] if hit else 0.0})
    miss = [k for k in gains_db if str(k).strip().casefold() not in used]
    if miss:
        raise ValueError(f"段落里没有这些名字: {', '.join(map(str, miss))}（有: {', '.join(dict.fromkeys(r['name'] for r in rows))}）")
    g = np.full(n, rows[0]["gain_db"])
    prev = 0
    for a, b in zip(rows, rows[1:]):
        k = min(n, int(round(b["start_s"] * sr)))
        g[k:] = b["gain_db"]
        r = min(int(round(ramp_ms * sr / 1000.0)), max(0, (k - prev) // 2))
        if r > 0 and a["gain_db"] != b["gain_db"]:
            w = 0.5 - 0.5 * np.cos(np.pi * (np.arange(r) + 0.5) / r)
            g[k - r : k] = a["gain_db"] + (b["gain_db"] - a["gain_db"]) * w
        prev = k
    return g, {"sections": rows, "ramp_ms": float(ramp_ms), "max_gain_db": round(float(g.max()), 2), "min_gain_db": round(float(g.min()), 2)}


def _round(v, n: int = 2):
    return None if v is None else round(float(v), n)


def quick_measure(y: np.ndarray, sr: int) -> dict:
    """链上每一步前后用的几个数（一首歌约一两秒）：响度、峰值、频带占比、宽度、低频相关、折单声道损失。"""
    from scipy.signal import csd, welch

    import post_measure as pm

    y = np.asarray(y, dtype=np.float64)
    pk, rms = float(np.max(np.abs(y))), float(np.sqrt(np.mean(y * y)))
    m = {"lufs_i": _round(pm.lufs_i(y, sr), 3), "sample_peak_dbfs": round(db(pk), 2), "crest_db": round(db(pk) - db(rms), 2)}
    nper = min(8192, y.shape[0])
    L, R = y[:, 0], y[:, -1]
    f, pl = welch(L, sr, nperseg=nper)
    pr = welch(R, sr, nperseg=nper)[1]
    re = np.real(csd(L, R, sr, nperseg=nper)[1])
    avg, mid, side = (pl + pr) / 2, (pl + pr + 2 * re) / 4, (pl + pr - 2 * re) / 4
    tot = max(float(avg.sum()), 1e-30)

    def lv(v):
        return round(float(10 * np.log10(max(float(v), 1e-30))), 2)

    for k, (lo, hi) in pm.BANDS.items():
        s = (f >= lo) & (f < hi)
        if s.any():
            m[f"band_{k}_db"] = lv(avg[s].sum() / tot)
    s = (f >= 20) & (f < 120)
    e = float(np.sqrt(pl[s].sum() * pr[s].sum()))
    m["low_corr"] = round(float(re[s].sum()) / e, 3) if e > 1e-20 else None
    m["width_db"] = lv(side.sum() / max(float(mid.sum()), 1e-30))
    m["mono_fold_loss_db"] = round(-lv(mid.sum() / tot), 2)
    return m


def run_chain(y: np.ndarray, sr: int, steps: list[dict], ctx: dict, sections: list[dict], family: str, st: dict) -> tuple[np.ndarray, list[dict]]:
    """跑可选链（clipper 除外，它在响度增益定了以后才跑）。每一步都记参数、info 和前后测量。"""
    import fx_registry

    rows, y, before = [], np.asarray(y, dtype=np.float64), None
    for step in steps:
        rec = {"fx": step["fx"], "params": step["params"], "wet": step["wet"], "bypass": step["bypass"], "atom": step.get("atom"), "note": step.get("note")}
        if step.get("target"):
            rec["target"] = step["target"]
        rows.append(rec)
        if step["bypass"] or step["fx"] == "clipper":
            continue
        before = before or quick_measure(y, sr)
        try:
            if step["fx"] == "sections":
                g, info = section_gain_curve(y.shape[0], sr, sections, step["params"]["gains_db"], float(step["params"].get("ramp_ms", st["sections"]["ramp_ms"])))
                z = y * np.power(10.0, g / 20.0)[:, None]
            else:
                params = dict(step["params"])
                if step.get("target"):
                    params["curve"] = target_curve(step["target"], family)
                z, done = fx_registry.apply_chain(y, sr, [{"fx": step["fx"], "params": params, "wet": step["wet"]}], ctx)
                info = done[0].get("info")
        except ValueError as e:
            raise ValueError(f"链里的 {step['fx']} 跑不了：{e}") from None
        if z.shape != y.shape or not np.all(np.isfinite(z)):
            raise ValueError(f"链里的 {step['fx']} 改变了长度或算出了无效的数")
        after = quick_measure(z, sr)
        rec.update(info=info, before=before, after=after,
                   delta={k: round(after[k] - before[k], 3) for k in after if after[k] is not None and before.get(k) is not None})
        y, before = z, after
    return y, rows


# ============================================================ 自动建议
def _hit(op: str, v, limit) -> bool:
    import post_measure as pm

    return v is not None and bool(pm.OPS[op](v, limit))


def _section_kind(name: str) -> str | None:
    s = str(name).strip().casefold()
    if s.startswith(("chorus", "hook", "drop", "refrain", "副歌", "후렴")):
        return "chorus"
    if s.startswith(("verse", "主歌", "벌스", "rap")):
        return "verse"
    return None


def _loudest(y: np.ndarray, sr: int, sec: float) -> np.ndarray:
    """能量最大的连续 sec 秒（按 0.1 秒一格找）。"""
    n, hop = min(y.shape[0], int(sec * sr)), max(1, int(0.1 * sr))
    if n >= y.shape[0]:
        return np.asarray(y, dtype=np.float64)
    m = y.shape[0] // hop
    e = np.mean(np.asarray(y[: m * hop], dtype=np.float64).reshape(m, -1) ** 2, axis=1)
    w = max(1, n // hop)
    c = np.concatenate([[0.0], np.cumsum(e)])
    a = int(np.argmax(c[w:] - c[:-w])) * hop
    return np.asarray(y[a : a + n], dtype=np.float64)


def _fit_multiband(y: np.ndarray, sr: int, params: dict, aim_db: float) -> tuple[dict, float]:
    """在最响的 30 秒上定各段阈值，让衰减最多的一段平均压 aim_db。返回 (参数, 这一段量到的平均衰减)。"""
    import fx_core as fc
    import fx_registry

    seg = _loudest(y, sr, 30.0)
    hop = max(1, int(0.05 * sr))
    base = []
    for b in fc.split_bands(seg, sr, params["crossovers_hz"]):
        m = b.shape[0] // hop
        r = 10 * np.log10(np.maximum(np.mean(b[: m * hop].reshape(m, -1) ** 2, axis=1), 1e-12))
        base.append(float(np.percentile(r, 60)))
    lo, hi, best = -12.0, 15.0, None
    for _ in range(7):
        off = (lo + hi) / 2
        p = {**params, "bands": [{"threshold_db": round(float(np.clip(v + off, -80.0, 0.0)), 1)} for v in base]}
        _, steps = fx_registry.apply_chain(seg, sr, [{"fx": "multiband_comp", "params": p}])
        got = max(b["avg_gr_db"] for b in steps[0]["info"]["bands"])
        if got <= aim_db and (best is None or got > best[1]):
            best = (p, got)
        if got > aim_db:
            lo = off
        else:
            hi = off
    return best or (p, got)


def suggest(y: np.ndarray, sr: int, st: dict, family: str, sections: list[dict], target: float, ceiling_db: float) -> dict:
    """量一遍整曲（高通和模板 EQ 之后），按目标给建议链。只给方向和小幅度，每条都带触发它的指标、数、阈值、出处。"""
    import fx_core as fc
    import post_measure as pm

    au = st["auto"]
    targets = pm.load_targets(family)
    res = pm.measure_track(y, sr, "mix", sections, targets)
    m = dict(res["metrics"])
    known = m.get("true_peak_dbtp") is not None and m.get("lufs_i") is not None
    m["predicted_gr_db"] = round(m["true_peak_dbtp"] + (target - m["lufs_i"]) - ceiling_db, 2) if known else None
    by: dict[str, list[float]] = {"chorus": [], "verse": []}
    for s in res["sections"]:
        k = _section_kind(s["name"])
        if k and s.get("lufs_i") is not None:
            by[k].append(s["lufs_i"])
    m["section_contrast_lu"] = round(float(np.mean(by["chorus"]) - np.mean(by["verse"])), 2) if by["chorus"] and by["verse"] else None

    sug, manual, bands = [], [], []
    cap = float(au["max_eq_db"])
    dull = m.get("hf_cutoff_hz") is not None and m["hf_cutoff_hz"] < au["no_boost_above_cutoff_hz"]
    for t in pm.evaluate(res, targets):
        if not t["id"].startswith("band."):
            continue
        k = t["id"][5:]
        b = au["eq_bands"][k]
        g = float(np.clip(-float(au["eq_strength"]) * t["value"], -cap, float(b["max_boost"])))
        row = {n: t[n] for n in ("id", "metric", "value", "op", "limit", "unit", "status", "source")}
        if g > 0 and dull and k in ("high", "air"):
            manual.append({**row, "suggest": f"这一段偏少，但源里 {m['hf_cutoff_hz']:g} Hz 以上没有内容：不提"})
            continue
        band = {"type": b["type"], "freq": float(b["freq"]), "gain_db": round(g, 2), "q": float(b["q"])}
        bands.append(band)
        sug.append({**row, "fx": "linear_phase_eq", "params": {"bands": [band]}, "band": k})
    if bands:  # 几段叠起来也不超过上限
        grid = np.geomspace(20, min(20000, 0.49 * sr), 400)
        top = float(np.max(np.abs(20 * np.log10(np.maximum(fc.sos_mag(fc.eq_sos(bands, sr), grid, sr), 1e-9)))))
        if top > cap:
            for b in bands:
                b["gain_db"] = round(b["gain_db"] * cap / top * 0.99, 2)
    for s in sug:
        k, g = s.pop("band"), s["params"]["bands"][0]["gain_db"]
        s["why"] = (f"{pm.BANDS[k][0]}–{pm.BANDS[k][1]} Hz 比目标形状{'多' if s['value'] > 0 else '少'} {abs(s['value']):g} dB："
                    f"{'压' if g < 0 else '提'} {abs(g):g} dB（只修偏差的一部分，单段和叠加后都不超过 {cap:g} dB）")
    steps: dict[str, dict] = {}
    if bands:
        steps["eq"] = {"fx": "linear_phase_eq", "params": {"bands": bands}}

    for r in au["rules"]:
        v = m.get(r["metric"])
        if not _hit(r["op"], v, r["value"]):
            continue
        row = {"id": r["id"], "metric": r["metric"], "value": v, "op": r["op"], "limit": r["value"], "unit": r["unit"], "status": r["status"], "source": r["source"]}
        p, act = dict(r.get("params") or {}), r["action"]
        if act == "dc_remove":
            stp, why = {"fx": "dc_remove", "params": {}}, "有直流偏移，先减掉"
        elif act == "resonance":
            hit = [q for q in res["detail"].get("resonances") or [] if 1500 <= q["hz"] <= 14000 and _hit(r["op"], q["prominence_db"], r["value"])]
            if not hit:
                manual.append({**row, "suggest": f"固定突起在 {m.get('resonance_max_hz')} Hz：1.5 kHz 以下多半是反复出现的音，不自动压；听一下再决定"})
                continue
            stp, why = {"fx": "resonance_suppressor", "params": p}, f"{'、'.join(str(int(q['hz'])) for q in hit)} Hz 有固定突起：动态压，最多 {p['max_cut_db']:g} dB"
        elif act == "mono_below":
            stp, why = {"fx": "mono_below", "params": p}, f"低频左右不一致：{p['freq_hz']:g} Hz 以下收成单声道"
        elif act == "narrow":
            stp, why = {"fx": "ms_width", "params": p}, f"折单声道掉得多：侧声道收到 {p['width']:g} 倍"
        elif act == "multiband":
            p, got = _fit_multiband(y, sr, p, float(au["fit_avg_gr_db"]))
            stp = {"fx": "multiband_comp", "params": p}
            why = f"峰值比响度高出很多：轻压，最响的 30 秒里压得最多的一段平均 {got:g} dB（上限 {au['max_avg_gr_db']:g} dB）"
        elif act == "clipper":
            stp = {"fx": "clipper", "params": {**p, "ceiling_db": round(ceiling_db, 2)}}
            why = f"直接限幅预计最多要压 {v:g} dB：先削掉最高的 {p['max_shave_db']:g} dB，剩下的交给限幅"
        elif act == "sections":
            names = list(dict.fromkeys(s["name"] for s in sections if _section_kind(s["name"]) == "verse"))
            stp = {"fx": "sections", "params": {"gains_db": {k: float(p["verse_db"]) for k in names}, "ramp_ms": float(st["sections"]["ramp_ms"])}}
            why = f"副歌只比主歌响 {v:g} LU：主歌收 {abs(p['verse_db']):g} dB"
        else:
            raise ValueError(f"master.yaml 里有不认识的 action: {act}")
        steps[act] = stp
        sug.append({**row, **stp, "why": why})
    for r in au["manual"]:
        v = m.get(r["metric"])
        if _hit(r["op"], v, r["value"]):
            manual.append({"id": r["id"], "metric": r["metric"], "value": v, "op": r["op"], "limit": r["value"], "unit": r["unit"], "suggest": r["suggest"], "status": r["status"], "source": r["source"]})
    order = ("dc_remove", "eq", "resonance", "mono_below", "narrow", "multiband", "sections", "clipper")
    return {"family": family, "suggestions": sug, "manual": manual, "chain": [steps[k] for k in order if k in steps], "metrics": m,
            "note": "建议只来自测量，阈值都是待确认假设；没有触发就不建议。--apply-auto 才会照着做"}


# ============================================================ 响度和限幅
def limiter_params(mcfg: dict, st: dict, mode: str | None = None) -> dict:
    d = st["limiter"]
    mode = str(mode or mcfg.get("limiter_mode") or d["mode"]).strip().lower()
    if mode not in LIMITER_MODES:
        raise ValueError(f"limiter_mode 只能是 {' 或 '.join(LIMITER_MODES)}: {mode}")
    return {"mode": mode, "guard_db": 0.3 if mode == "legacy" else float(d["guard_db"]),
            "release_ms": float(mcfg.get("limiter_release_ms", 150.0)),
            **{k: float(mcfg.get(f"limiter_{k}", d[k])) for k in ("lookahead_ms", "hold_ms", "slow_release_ms", "slow_mix")}}


def _search(y: np.ndarray, sr: int, target: float, ceil_db: float, lim: dict, envelope: np.ndarray, base_lufs: float) -> tuple:
    """找到让限幅后响度等于 target 的增益。返回 (增益 dB, 是否收敛, 限幅后的信号, 最大衰减, 响度, 限幅器的其他读数)。"""
    if lim["mode"] == "legacy":
        cache: dict[float, tuple] = {}
        release_pass = _release_pass()

        def f_old(g_db: float) -> float:
            zz, gr = limit(y, envelope, 10 ** (g_db / 20), sr, ceil_db, lim["release_ms"], release_pass)
            lu = _lufs(zz, sr)
            cache[g_db] = (zz, gr, lu)
            return (lu if np.isfinite(lu) else LUFS_FLOOR) - target

        g_db, _err, converged = solve_gain(f_old, target - base_lufs)
        return (g_db, converged, *cache[g_db], {})

    from fx_core import limit_tp, limit_true_peak

    kw = {k: lim[k] for k in ("lookahead_ms", "hold_ms", "release_ms", "slow_release_ms", "slow_mix")}

    def f_new(g_db: float) -> float:
        lu = _lufs(limit_tp(y, envelope, 10 ** (g_db / 20), sr, ceil_db, **kw)[0], sr)
        return (lu if np.isfinite(lu) else LUFS_FLOOR) - target

    g_db, _err, converged = solve_gain(f_new, target - base_lufs)
    z, info = limit_true_peak(y, sr, g_db, ceil_db, envelope=envelope, **kw)
    z = z.astype(np.float32)
    return g_db, converged, z, float(info["max_gr_db"]), _lufs(z, sr), info


def _envelope(y: np.ndarray, sr: int, lim: dict) -> np.ndarray:
    if lim["mode"] == "legacy":
        return peak_envelope(y)
    from fx_core import true_peak_envelope

    return true_peak_envelope(y, sr)


def render(y: np.ndarray, sr: int, target: float, tp_ceiling: float, lim: dict, f24: Path, notes: list[str]) -> dict:
    """响度搜索 → 限幅 → 写 24-bit → ffmpeg 复核；超了降天花板重做，最多 MAX_ATTEMPTS 次。"""
    base_lufs = _lufs(y, sr)
    if not np.isfinite(base_lufs) or base_lufs < LUFS_FLOOR:
        raise SystemExit("处理链之后响度不可测，拒绝母带")
    p = _envelope(y, sr, lim)
    ffmpeg = find_tool("ffmpeg")
    ceil_db = tp_ceiling - lim["guard_db"]  # 留一点余量：下面复核用的尺子和 QC 闸门一样，分辨率 0.1 dB
    for attempt in range(1, MAX_ATTEMPTS + 1):
        applied_ceil = ceil_db
        g_db, converged, z, max_gr, lufs_z, info = _search(y, sr, target, applied_ceil, lim, p, base_lufs)
        tp_final, tp_meter = true_peak_db(z), "4x oversampled estimate"
        write_wav(f24, np.clip(z, -1.0, 0.9999999), sr, "PCM_24")
        if ffmpeg:
            from analyze_audio import ebur128

            ff = ebur128(f24)
            if ff and ff.get("true_peak_dbtp") is not None:
                tp_final, tp_meter = ff["true_peak_dbtp"], "ffmpeg ebur128"
            else:
                notes.append("ffmpeg 没有给出真峰值读数，改用 4 倍过采样估计")
        limit_db = tp_ceiling - 0.05
        if tp_final <= limit_db or attempt == MAX_ATTEMPTS or not ffmpeg:
            break
        ceil_db -= (tp_final - limit_db) + 0.15
        notes.append(f"第 {attempt} 次校验真峰值 {tp_final:.2f} dBTP 高于 {limit_db:.2f}，限幅天花板降到 {ceil_db:.2f} dB 重做")
    return {"z": z, "pre_gain_db": g_db, "converged": converged, "max_gr_db": max_gr, "lufs": lufs_z, "true_peak": float(tp_final), "meter": tp_meter,
            "ceiling_db": applied_ceil, "attempts": attempt, "info": info}


def _clip_stage(y: np.ndarray, sr: int, step: dict, target: float, tp_ceiling: float, lim: dict) -> tuple[np.ndarray, dict]:
    """削波级：先求出不削波时要加多少增益，在加了增益的电平上削，再除回去，交给 render 重新求增益和限幅。"""
    import fx_registry

    g = _search(y, sr, target, tp_ceiling - lim["guard_db"], lim, _envelope(y, sr, lim), _lufs(y, sr))[0]
    k = 10 ** (g / 20)
    z, done = fx_registry.apply_chain(np.asarray(y, dtype=np.float64) * k, sr, [{"fx": "clipper", "params": step["params"], "wet": step["wet"]}])
    return (z / k).astype(np.float32), {"info": done[0]["info"], "gain_when_clipping_db": round(g, 2)}


# ============================================================ 链前后对比
def _consonant_loss(before: np.ndarray, after: np.ndarray, sr: int, project: Path | None) -> tuple[float | None, str]:
    """整曲里主唱辅音段掉了多少 dB：辅音在哪由主唱分轨定，电平在整曲上量（所以也含同时响着的镲）。两版先调到等响。"""
    import post_measure as pm

    hits = sorted((project / "05_stems").glob("*lead_vocals*.wav")) if project else []
    if not hits:
        return None, "项目里没有主唱分轨"
    v, vsr = read_audio(hits[0])
    if vsr != sr or abs(v.shape[0] - before.shape[0]) > 0.1 * sr:
        return None, "主唱分轨和整曲的采样率或长度对不上"
    vf = pm._vocal_frames(v.astype(np.float64) - v.mean(axis=0), sr)
    if vf is None:
        return None, "主唱分轨太短或全静音"
    cons, voiced = vf["sib_mask"].copy(), vf["voiced"]
    for s in np.flatnonzero(np.diff(np.concatenate([[False], voiced]).astype(np.int8)) == 1):
        seg = slice(max(0, s - 4), s)
        cons[seg] |= vf["active"][seg] & ~voiced[seg]
    b, a = np.asarray(before, dtype=np.float64), np.asarray(after, dtype=np.float64)
    fb, fa = pm._band_levels(b, sr)["con"], pm._band_levels(a, sr)["con"]
    n = min(cons.size, fb.size, fa.size)
    cons = cons[:n]
    if cons.sum() < 5:
        return None, "主唱分轨里没找到辅音段"
    g = (pm.lufs_i(b, sr) or 0.0) - (pm.lufs_i(a, sr) or 0.0)
    return round(float(np.median(fb[:n][cons] - fa[:n][cons])) - g, 2), f"按 {hits[0].name} 的 {int(cons.sum())} 帧"


def compare_masters(default: dict, chained: dict, sr: int, tp_ceiling: float, st: dict, project: Path | None) -> dict:
    """默认链和可选链两版母带比：compare_versions 的数，加上主唱辅音损失、真峰值超出、限幅量变化，按 regressions 判倒退。"""
    import post_measure as pm

    c = pm.compare_versions(default["z"], chained["z"], sr, "mix")
    vals = {**c["metrics"], **{f"delta.{k}": v for k, v in c["delta"].items()}}
    vals["consonant_loss_db"], how = _consonant_loss(default["z"], chained["z"], sr, project)
    vals["true_peak_over_db"] = round(chained["true_peak"] - tp_ceiling, 2)
    vals["limiter_gr_change_db"] = round(chained["max_gr_db"] - default["max_gr_db"], 2)
    bad = [{"id": r["id"], "what": r["what"], "metric": r["metric"], "value": vals[r["metric"]], "op": r["op"], "limit": r["value"], "unit": r["unit"], "status": r["status"], "source": r["source"]}
           for r in st["regressions"] if _hit(r["op"], vals.get(r["metric"]), r["value"])]
    names = {r["metric"] for r in st["regressions"]}
    show = ("lufs_i", "true_peak_dbtp", "plr_db", "psr_db", "lra_lu", "low_corr", "width_db", "mono_fold_loss_db")
    return {"values": {k: v for k, v in vals.items() if not k.startswith("delta.") or k in names or (v is not None and abs(v) >= 0.05)},
            "consonant_method": how, "not_measured": sorted(k for k in names if vals.get(k) is None), "regressions": bad,
            "default": {k: c["before"]["metrics"].get(k) for k in show}, "chained": {k: c["after"]["metrics"].get(k) for k in show}}


# ============================================================ 主流程
def _ref_info(path: Path, used_by: str) -> dict:
    """参考曲只记文件名和 sha256，不记路径，也不往提示词里写。"""
    return {"file": Path(path).name, "sha256": sha256_file(Path(path)), "used_by": used_by}


def _write_suggested(path: Path, auto_rep: dict, src: str) -> Path:
    """把建议链写成可以直接给 --chain 用的文件，每步上面注明为什么。"""
    import json

    why: dict[str, list[str]] = {}
    for s in auto_rep["suggestions"]:
        why.setdefault(s["fx"], []).append(f"{s['id']}：{s['metric']} = {s['value']}（线是 {s['op']} {s['limit']} {s['unit']}）；{s['why']}")
    lines = [f"# --auto 对 {src} 的建议链（{now_iso()}）。阈值都是待确认假设；可以改了再用 --chain 传进来", "schema: 1", "chain:"]
    for step in auto_rep["chain"]:
        lines += [f"  # {w}" for w in why.get(step["fx"], [])]
        lines.append("  - " + json.dumps(step, ensure_ascii=False))  # JSON 就是合法的 YAML
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def would_overwrite(sources, out_dir: Path, name: str) -> str | None:
    """成品会不会盖到输入、参考曲自己身上。会就返回要告诉用户的话。"""
    outs = [f"{name}_master_24bit.wav", f"{name}_master_16bit_dither.wav", f"{name}_preview_320k.mp3", f"default-chain/{name}_default-chain_24bit.wav", f"chain-version/{name}_with-chain_24bit.wav"]
    for s in sources:
        for o in outs:
            f = Path(out_dir) / o
            if s and f.exists() and Path(s).exists() and f.samefile(s):
                return f"成品会写成 {f.name}，正好是你给的 {Path(s)}，会把它盖掉。换一个 --name，或者换一个 --out 目录"
    return None


def process(in_path: Path, out_dir: Path, name: str, genre: dict | None = None, target: float | None = None,
            tp_ceiling: float | None = None, reference: Path | None = None, *, limiter_mode: str | None = None, chain=None,
            auto: bool = False, apply_auto: bool = False, match_reference: Path | None = None, sections=None,
            family: str | None = None, keep_default: bool = False, force_chain: bool = False, match_engine: str = "auto", save_profile: Path | None = None) -> dict:
    """做一版母带，返回报告（也写成 {name}_master-report.json）。前七个参数和以前一样，后面的都可以不给。

    chain: None = 用模板的 master.chain（没有就不启用）；"none" = 不启用；路径或列表 = 用它。
    match_reference 没配 match_eq 时，等于在链尾（削波之前）加一步 match_eq。
    用了可选链、和默认链比有越线的倒退时，正式输出回到默认链那版，带链的另存一份给人比；force_chain=True 照样用带链的。
    reference 可以是一首、几首，或存好的 .mgprofile；match_engine、save_profile 见 matchering_bridge.match。"""
    from scipy.signal import butter, sosfilt

    import matchering_bridge
    from sac_compat import apply_peaking_eq

    from ingest_audio import probe

    genre = genre or load_genre(None)
    qc, mcfg = genre["qc"], genre["master"]
    target = qc["lufs_target"] if target is None else target
    tp_ceiling = qc["true_peak_max_dbtp"] if tp_ceiling is None else tp_ceiling
    st = settings()
    try:
        lim = limiter_params(mcfg, st, limiter_mode)
        steps = load_chain(mcfg.get("chain") if chain is None else chain, st)
        if apply_auto and (steps or match_reference):
            raise ValueError("--apply-auto 不能和可选链、--match-reference 一起用（可以把建议链存成文件，改好了用 --chain）")
        if match_reference:
            if not any(s["fx"] == "match_eq" for s in steps):
                at = len(steps) - 1 if steps and steps[-1]["fx"] == "clipper" else len(steps)
                steps[at:at] = load_chain([{"fx": "match_eq"}], st)
            if any(s["fx"] == "match_eq" and (s.get("target") or s["params"].get("curve")) for s in steps):
                raise ValueError("match_eq 已经写了 target 或 curve，就不能再用 --match-reference")
    except ValueError as e:
        raise SystemExit(f"母带设置有误：{e}") from None
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    hit = would_overwrite([in_path, *matchering_bridge.as_list(reference), match_reference], out_dir, name)
    if hit:
        raise SystemExit(hit)
    notes: list[str] = []

    x0, sr0 = read_audio(Path(in_path))
    if x0.shape[0] <= int(0.4 * sr0):
        raise SystemExit(f"{Path(in_path).name}: 音频短于 0.4 秒，无法测量响度，拒绝母带")
    pre_lufs = _lufs(x0, sr0)
    if not np.isfinite(pre_lufs) or pre_lufs < LUFS_FLOOR:
        raise SystemExit(f"{Path(in_path).name}: 静音或低于可测响度下限（{LUFS_FLOOR} LUFS），拒绝母带")
    pre_tp = true_peak_db(x0)
    codec = probe(Path(in_path)).get("codec")
    if codec and not is_lossless_codec(codec):
        notes.append(f"输入是有损格式 {codec}：这个母带只能试听，请从 Suno 下载 WAV")

    x, sr, mrep = x0, sr0, None
    refs_in = matchering_bridge.as_list(reference)
    if refs_in:
        x, mrep, said = matchering_bridge.match(x0, sr0, Path(in_path), refs_in, out_dir, name, match_engine, save_profile)
        notes += said
    matchering_applied = bool(mrep and mrep["route"] != "none")
    matchering_skip_reason = "；".join(mrep["why"]) if mrep and not matchering_applied else None

    sos = butter(4, float(mcfg.get("hpf_hz", 20.0)), "highpass", fs=sr, output="sos")
    hp = sosfilt(sos, x.astype(np.float64), axis=0).astype(np.float32)
    y = apply_peaking_eq(hp, sr, mcfg.get("eq", []))

    f24 = out_dir / f"{name}_master_24bit.wav"
    f16 = out_dir / f"{name}_master_16bit_dither.wav"
    f_back = out_dir / "default-chain" / f"{name}_default-chain_24bit.wav"
    f_chain = out_dir / "chain-version" / f"{name}_with-chain_24bit.wav"
    for f in (f_back, f_chain):  # 上一次留下的比较版本，不和这一次的混在一起
        f.unlink(missing_ok=True)
        if f.parent.is_dir() and not any(f.parent.iterdir()):
            f.parent.rmdir()

    auto_rep = post = default = project = None
    dn: list[str] = []
    if steps or auto or apply_auto:
        from form_audit import declared_info, find_project, load_sections
        from post_measure import family_for

        project = find_project(Path(in_path).resolve().parent)
        fam = family or family_for(genre.get("id"))
        dur = x.shape[0] / sr
        if sections is None:
            secs = load_sections(project, None, dur)[0]
        elif isinstance(sections, (str, Path)):
            secs = load_sections(None, Path(sections), dur)[0]
        else:
            secs = [s for s in sections if float(s["start_s"]) < dur]
        try:
            if auto or apply_auto:
                auto_rep = suggest(y, sr, st, fam, secs, target, tp_ceiling - lim["guard_db"])
                auto_rep["applied"] = bool(apply_auto and auto_rep["chain"])
                if apply_auto:
                    steps = load_chain(auto_rep["chain"], st)
                    if not steps:
                        notes.append("--apply-auto：没有触发任何建议，按默认链做")
            if steps:
                bpm = declared_info(project)["bpm"]
                ctx = {"bpm": bpm} if bpm else {}
                if match_reference:
                    ctx["reference"], ctx["reference_sr"] = read_audio(Path(match_reference))
                yc, rows = run_chain(y, sr, steps, ctx, secs, fam, st)
                yc = yc.astype(np.float32)
                if steps[-1]["fx"] == "clipper" and not steps[-1]["bypass"]:
                    yc, clip = _clip_stage(yc, sr, steps[-1], target, tp_ceiling, lim)
                    rows[-1].update(clip)
                default = render(y, sr, target, tp_ceiling, lim, f_back, dn)  # 同样的响度目标和限幅，只是没有链
                src = "auto" if auto_rep and auto_rep["applied"] else "模板" if chain is None and mcfg.get("chain") else "命令行"
                post = {"source": src, "family": fam, "steps": rows}
                y = yc
        except ValueError as e:
            raise SystemExit(f"可选链没有跑成：{e}") from None

    rn: list[str] = []
    (out_dir / f"{name}_master-report.json").unlink(missing_ok=True)      # : 写到一半被停掉时，旧报告不能还在给半个文件作证
    r = render(y, sr, target, tp_ceiling, lim, f24, rn)
    if post:
        cmp = compare_masters(default, r, sr, tp_ceiling, st, project)
        back = bool(cmp["regressions"]) and not force_chain
        info = lambda f, q: {"file": str(f) if f else None, "integrated_lufs": round(q["lufs"], 2), "true_peak_dbtp": round(q["true_peak"], 2), "max_gain_reduction_db": round(q["max_gr_db"], 2), "converged": bool(q["converged"])}  # noqa: E731
        keep = bool(keep_default or cmp["regressions"])
        post.update(compare=cmp, used="default" if back else "chain", default_version=info(f24 if back else f_back if keep else None, default), chain_version=info(f_chain if back else f24, r))
        bad = "、".join(f"{b['what']}（{b['metric']} {b['value']:g}，线是 {b['op']} {b['limit']:g} {b['unit']}）" for b in cmp["regressions"])
        if back:
            f_chain.parent.mkdir(parents=True, exist_ok=True)
            f24.replace(f_chain)
            f_back.replace(f24)
            r, rn = default, dn
            notes.append(f"可选链和默认链比有客观倒退：{bad}。正式输出用的是默认链那版；带链的留在 {f_chain} 给你比。听过还是要带链的，就加 --force-chain 重跑")
        elif bad:
            notes.append(f"可选链和默认链比有客观倒退：{bad}。写了 --force-chain，正式输出照样用带链的；默认链的版本留在 {f_back}")
        if back or not keep:
            f_back.unlink(missing_ok=True)
            if not any(f_back.parent.iterdir()):
                f_back.parent.rmdir()
    notes += rn
    z, pre_gain, converged, max_gr, lufs_z, tp_final = r["z"], r["pre_gain_db"], r["converged"], r["max_gr_db"], r["lufs"], r["true_peak"]
    if not converged:
        notes.append(f"增益搜索未收敛：最终响度 {lufs_z:.2f} LUFS（目标 {target}）。素材动态过大或已经很响，请人工检查，不要硬压")
    if abs(lufs_z - target) > 0.3:
        notes.append(f"最终响度 {lufs_z:.2f} LUFS 偏离目标 {target}")
    if tp_final > tp_ceiling:
        notes.append(f"真峰值 {tp_final:.2f} dBTP 仍高于 {tp_ceiling}：不得交付")
        converged = False
    if max_gr > qc.get("hard_gain_reduction_db", 15.0):
        notes.append(f"限幅最大增益衰减 {max_gr:.1f} dB，超过上限 {qc.get('hard_gain_reduction_db', 15.0)} dB（假设值）：判为未收敛，请换 take")
        converged = False
    elif max_gr > qc.get("max_gain_reduction_db", 6.0):
        notes.append(f"限幅最大增益衰减 {max_gr:.1f} dB 偏大（>{qc.get('max_gain_reduction_db', 6.0)}），过度限幅风险：优先换 take")
    if pre_gain > qc["max_pre_gain_db"]:
        notes.append(f"限幅前增益 {pre_gain:.1f} dB 偏大（>{qc['max_pre_gain_db']}）")

    rng = np.random.default_rng(20261105)
    tpdf = (rng.random(z.shape) - rng.random(z.shape)) * (1.0 / 32768)
    write_wav(f16, np.clip(z + tpdf, -1.0, 32767 / 32768).astype(np.float32), sr, "PCM_16")
    mp3, ffmpeg = None, find_tool("ffmpeg")
    if ffmpeg:
        mp3 = out_dir / f"{name}_preview_320k.mp3"
        run([ffmpeg, "-v", "error", "-y", "-i", f24, "-c:a", "libmp3lame", "-b:a", "320k", mp3], check=False)
        mp3 = mp3 if mp3.exists() else None
    else:
        notes.append("未找到 ffmpeg，未生成 MP3 试听版")

    legacy = lim["mode"] == "legacy"
    lim_rep = {"type": "linked-channel look-ahead peak limiter" if legacy else "linked-channel true-peak limiter with hold",
               "mode": lim["mode"], "lookahead_ms": LOOKAHEAD_MS if legacy else lim["lookahead_ms"], "release_ms": lim["release_ms"],
               "ceiling_db": round(r["ceiling_db"], 2), "max_gain_reduction_db": round(max_gr, 2)}
    if not legacy:
        lim_rep.update(hold_ms=lim["hold_ms"], slow_mix=lim["slow_mix"], avg_gain_reduction_db=r["info"].get("avg_gr_db"),
                       time_over_1db_pct=r["info"].get("gr_over_1db_pct"), passes=r["info"].get("passes"))
    refs = [_ref_info(r, mrep["used_by"]) for r in refs_in]   # : used_by 里写清是哪个引擎
    if match_reference:
        refs.append(_ref_info(Path(match_reference), "match_eq"))
    rep = {
        "tool": "master",
        "generated": now_iso(),
        "input": str(in_path),
        "input_sha256": sha256_file(Path(in_path)),
        "sample_rate": sr,
        "bit_depth_out": 24,
        "target_lufs": target,
        "true_peak_ceiling_dbtp": tp_ceiling,
        "before": {"integrated_lufs": round(pre_lufs, 2), "true_peak_dbtp": round(pre_tp, 2)},
        "after": {"integrated_lufs": round(lufs_z, 2), "true_peak_dbtp": round(float(tp_final), 2), "true_peak_meter": r["meter"]},
        "pre_gain_db": round(pre_gain, 2),
        "limiter": lim_rep,
        "matchering_applied": matchering_applied,
        "matchering_requested": bool(refs_in),
        "matchering_skip_reason": matchering_skip_reason,
        "matchering": mrep,   # : 走了哪条路、为什么、引擎版本、内部采样率、EQ 动了多少
        "converged": bool(converged),
        "iterations": r["attempts"],
        "chain": {"hpf_hz": mcfg.get("hpf_hz", 20.0), "hpf_order": 4, "eq": mcfg.get("eq", []), "reference": "；".join(map(str, refs_in)) if matchering_applied else None},
        "post_chain": post,
        "auto": auto_rep,
        "references": refs,
        "outputs": {"master_24bit": str(f24), "master_16bit_dither": str(f16), "preview_mp3": str(mp3) if mp3 else None},
        "notes": notes,
    }
    if auto_rep and auto_rep["chain"]:
        rep["outputs"]["suggested_chain"] = str(_write_suggested(out_dir / f"{name}_suggested-chain.yaml", auto_rep, Path(in_path).name))
    if post and post["used"] == "default":
        rep["outputs"]["with_chain_24bit"] = post["chain_version"]["file"]
    elif post and post["default_version"]["file"]:
        rep["outputs"]["default_chain_24bit"] = post["default_version"]["file"]
    write_json(out_dir / f"{name}_master-report.json", rep)
    return rep


def main(argv=None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py master", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--name", help="输出文件名前缀（默认取输入文件名）")
    ap.add_argument("--genre", help="流派模板 id")
    ap.add_argument("--reference", action="append", help="参考曲目音频（须为你合法持有），或存好的 .mgprofile；可以重复写几次给几首。Matchering 向它对标，按歌自己的采样率做；没装新引擎（.venv-mg）时只有 44.1 kHz 的歌能做")
    ap.add_argument("--save-profile", metavar="档案.mgprofile", help="把这次 --reference 的分析另存成对标档案，下一首歌拿它当 --reference（里面没有音频；采样率一样的歌才能用）")
    ap.add_argument("--target", type=float, help="目标响度 LUFS（默认取模板，-14）")
    ap.add_argument("--tp", type=float, help="真峰值上限 dBTP（默认取模板，-1.0）")
    ap.add_argument("--limiter-mode", choices=LIMITER_MODES, help="tp = 真峰值限幅带保持段（默认）；legacy = 以前的算法，逐样本一致")
    ap.add_argument("--chain", help="可选链的 YAML；none = 连模板里写的也不用。示例：references/post/master/chain-example.yaml")
    ap.add_argument("--auto", action="store_true", help="量一遍整曲给建议链，只写进报告和 *_suggested-chain.yaml")
    ap.add_argument("--apply-auto", action="store_true", help="照 --auto 的建议做（不能和 --chain、--match-reference 一起用）")
    ap.add_argument("--match-reference", help="用本机的匹配 EQ 向这个音频文件的频谱靠（不改采样率；默认走一半，单点不超过 2 dB）")
    ap.add_argument("--sections", help="段落时间的 JSON（要有 sections: [{name, start_s}]）；默认读所在项目的 project.json")
    ap.add_argument("--family", help="目标用哪个流派族（默认按 --genre 对应）")
    ap.add_argument("--keep-default", action="store_true", help="用了链也总是留下默认链的那一版（平时只在有倒退时留）")
    ap.add_argument("--force-chain", action="store_true", help="带链的版本有倒退也用它做正式输出（平时会自动回到默认链那版）")
    args = ap.parse_args(argv)
    try:
        if not Path(args.input).is_file():
            raise ValueError(f"找不到输入: {args.input}")
        for label, p in (*(("参考曲", r) for r in args.reference or []), ("参考曲", args.match_reference), ("段落文件", args.sections)):
            if p and not Path(p).is_file():
                raise ValueError(f"找不到{label}: {p}")
        hit = would_overwrite([args.input, *(args.reference or []), args.match_reference], Path(args.out), args.name or Path(args.input).stem)
        if hit:
            raise ValueError(hit)
        if args.save_profile:
            if not args.reference or any(str(r).lower().endswith(".mgprofile") for r in args.reference):
                raise ValueError("--save-profile 要配合音频的 --reference 用（已经是 .mgprofile 的不用再存）")
            if not args.save_profile.lower().endswith(".mgprofile"):
                raise ValueError("--save-profile 的文件名要以 .mgprofile 结尾")
        genre, st = load_genre(args.genre), settings()
        limiter_params(genre["master"], st, args.limiter_mode)
        steps = load_chain(genre["master"].get("chain") if args.chain is None else args.chain, st)
        if args.apply_auto and (args.match_reference or (steps and args.chain is not None)):
            raise ValueError("--apply-auto 不能和 --chain、--match-reference 一起用")
        if args.family:
            from post_measure import load_targets

            load_targets(args.family)
    except ValueError as e:
        print(f"⛔ {e}")
        return 2
    rep = process(Path(args.input), Path(args.out), args.name or Path(args.input).stem, genre, args.target, args.tp,
                  [Path(r) for r in args.reference] if args.reference else None, limiter_mode=args.limiter_mode, chain="none" if args.apply_auto else args.chain,
                  auto=args.auto, apply_auto=args.apply_auto, match_reference=Path(args.match_reference) if args.match_reference else None,
                  sections=args.sections, family=args.family, keep_default=args.keep_default, force_chain=args.force_chain, save_profile=Path(args.save_profile) if args.save_profile else None)
    print(f"响度 {rep['before']['integrated_lufs']} → {rep['after']['integrated_lufs']} LUFS | 真峰值 {rep['before']['true_peak_dbtp']} → {rep['after']['true_peak_dbtp']} dBTP（{rep['after']['true_peak_meter']}）"
          f" | 最大增益衰减 {rep['limiter']['max_gain_reduction_db']} dB | {'已收敛' if rep['converged'] else '未收敛'}")
    if rep["auto"]:
        a = rep["auto"]
        print(f"建议（目标族 {a['family']}；{'已照做' if a['applied'] else '没有执行，要执行加 --apply-auto'}）：" + ("" if a["suggestions"] or a["manual"] else "没有触发"))
        for s in a["suggestions"]:
            print(f"  - {s['fx']}：{s['why']}〔{s['metric']} {s['value']}，线 {s['op']} {s['limit']}；{s['source']}〕")
        for s in a["manual"]:
            print(f"  - 要人看：{s['suggest']}〔{s['metric']} {s['value']}，线 {s['op']} {s['limit']}〕")
    if rep["post_chain"]:
        c = rep["post_chain"]["compare"]
        print(f"可选链 {len(rep['post_chain']['steps'])} 步（来自{rep['post_chain']['source']}）；和默认链等响对比：" + (f"{len(c['regressions'])} 项倒退" if c["regressions"] else "没有越线的倒退") + ("。正式输出用默认链那版" if rep["post_chain"]["used"] == "default" else ""))
    for n in rep["notes"]:
        print("⚠", n)
    for k, v in rep["outputs"].items():
        print(f"  {k}: {v}")
    return 0 if rep["converged"] else 1


if __name__ == "__main__":
    sys.exit(main())
