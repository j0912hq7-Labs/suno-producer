"""母带后的检查：编码、头尾、和母带前相比的损伤、折单声道、小喇叭、各平台回放、版本之间。

用法
  sp.py gates <母带文件> [--premaster 母带前文件] [--version-of 主版本] [--out 目录] [--json]
  sp.py gates <项目> [--out 目录] [--json]        # 完整版和伴奏版的母带都查，自动找母带前文件、主唱分轨和其他版本

每条给 PASS / WARN / INFO，附量到的数、线、出处。这里不阻断交付：主版本的响度和真峰值由 qc_gate 判，这里不重复。
阈值在 references/post/master/gates.yaml，平台数字在 platforms.yaml（写着核对日期和出处），都是待确认假设。
报告：<项目>/07_master/gates/gates-report.json 和 .md；单个文件写在它旁边，或 --out 指定的目录。
编码检查要 ffmpeg，没有就跳过并写明。ffmpeg 自带的 AAC 不是 Apple 的编码器，数只作参考。

退出码：0 查完（有 WARN 也是 0）；1 有文件处理失败；2 输入有误。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import post_measure as pm  # noqa: E402
from common import SKILL_DIR, db, find_tool, now_iso, read_audio, read_json, run, sha256_file, utf8_stdio, write_json  # noqa: E402

DATA_DIR = SKILL_DIR / "references" / "post" / "master"
SILENT_DB = -60.0
CODEC_MISSING = "没有 ffmpeg，编码检查跳过"


def load_spec() -> tuple[dict, dict]:
    import yaml

    return tuple(yaml.safe_load((DATA_DIR / n).read_text(encoding="utf-8-sig")) for n in ("gates.yaml", "platforms.yaml"))  # type: ignore[return-value]


# ============================================================ 逐项
class Sheet:
    """收集一个文件的检查结果。阈值按 id 从 gates.yaml 取。"""

    def __init__(self, spec: dict):
        self.spec, self.rows = spec["checks"], []

    def add(self, cid: str, value, *, label: str | None = None, where=None, note: str | None = None, id_suffix: str = "") -> str:
        c = self.spec[cid]
        if value is None:
            status = "INFO"
            note = note or "量不出来"
        else:
            status = c["level"] if pm.OPS[c["op"]](value, c["value"]) else "PASS"
        row = {"id": cid + id_suffix, "name": label or cid, "status": status, "value": value, "op": c["op"], "limit": c["value"], "unit": c["unit"],
               "source": c["source"], "threshold": "assumption"}
        if status != "PASS":
            row["hint"] = c["hint"]
        if where:
            row["where"] = where
        if note:
            row["note"] = note
        self.rows.append(row)
        return status

    def info(self, cid: str, label: str, value, unit: str = "", note: str | None = None) -> None:
        self.rows.append({"id": cid, "name": label, "status": "INFO", "value": value, "op": None, "limit": None, "unit": unit, "note": note})


def _r(v, n: int = 2):
    return None if v is None or not np.isfinite(v) else round(float(v), n)


def edges(x: np.ndarray, sr: int, fade_cfg: dict) -> dict:
    """头尾：起始静音、第一个和最后一个样本、最后 50 毫秒的电平、尾静音、淡出从哪开始。"""
    a = np.max(np.abs(x), axis=1)
    on = np.flatnonzero(a > 10 ** (SILENT_DB / 20))
    if not on.size:
        return {"silent": True}
    k = max(1, int(0.05 * sr))
    out = {"silent": False, "lead_ms": _r(1000.0 * on[0] / sr, 1), "first_sample_dbfs": _r(max(-160.0, db(float(a[0]))), 1),
           "last_sample_dbfs": _r(max(-160.0, db(float(a[-1]))), 1), "tail_50ms_dbfs": _r(max(-160.0, db(float(np.sqrt(np.mean(np.square(x[-k:], dtype=np.float64)))))), 1),
           "tail_silence_s": _r((a.size - 1 - on[-1]) / sr, 2), "fade": None}
    # 从最后有声的地方往回走，电平一直在涨（允许 1 dB 的起伏）就还算在淡出里
    hop = max(1, int(0.1 * sr))
    y = x[: on[-1] + 1]
    y = y[max(0, y.shape[0] - 20 * sr) :]
    m = y.shape[0] // hop
    if m >= 10:
        p = np.mean(np.square(y[y.shape[0] - m * hop :], dtype=np.float64).reshape(m, -1), axis=1)
        lv = 10 * np.log10(np.maximum(np.convolve(p, np.ones(5) / 5, "same"), 1e-12))
        i = top = m - 3
        while i > 2 and lv[i - 1] >= lv[top] - 1.0:
            i -= 1
            if lv[i] > lv[top]:
                top = i
        sec, drop = (m - 3 - top) * 0.1, lv[top] - lv[m - 3]
        if sec >= fade_cfg["min_s"] and drop >= 10:
            out["fade"] = {"length_s": _r(sec, 1), "drop_db": _r(drop, 1), "ends_at_dbfs": _r(lv[m - 3], 1)}
    return out


def zero_runs(x: np.ndarray, sr: int, min_s: float) -> list[dict]:
    """中间整段的零（头尾的不算）。"""
    z = np.max(np.abs(x), axis=1) < 2.0**-24
    s, e = pm._runs(z)
    return [{"start_s": _r(a / sr, 3), "length_s": _r((b - a) / sr, 3)} for a, b in zip(s, e) if a > 0 and b < z.size and (b - a) >= min_s * sr]


def codec_roundtrip(path: Path, codecs: list[dict], tp_in: float) -> list[dict]:
    """各编码器编一遍再解成 32 位浮点，量解码后的真峰值和超过满刻度的样本。没有 ffmpeg 返回空列表。"""
    from fx_core import true_peak_db

    ff = find_tool("ffmpeg")
    if not ff:
        return []

    def one(c: dict) -> dict:
        row = {"id": c["id"], "name": c["name"]}
        with tempfile.TemporaryDirectory(prefix="gates-") as td:
            enc, dec = Path(td) / f"e.{c['ext']}", Path(td) / "d.wav"
            r = run([ff, "-v", "error", "-y", "-i", path, "-map", "0:a:0", "-vn", *c["args"], enc], check=False)
            if r.returncode == 0:
                r = run([ff, "-v", "error", "-y", "-i", enc, "-c:a", "pcm_f32le", dec], check=False)
            if r.returncode != 0 or not dec.is_file():
                return {**row, "error": (r.stderr or "编码失败").strip().splitlines()[-1][:200]}
            y, sr = read_audio(dec)
        tp = true_peak_db(y, sr)
        return {**row, "decoded_rate": sr, "true_peak_dbtp": _r(tp), "change_db": _r(tp - tp_in), "samples_over_fs": int(np.count_nonzero(np.abs(y) > 1.0))}

    with ThreadPoolExecutor(max_workers=3) as ex:
        return list(ex.map(one, codecs))


def small_speaker_signal(x: np.ndarray, sr: int, cfg: dict) -> np.ndarray:
    """小喇叭：折成单声道，只留中间频段（零相位），再复制成双声道，好和原来的响度比。"""
    from scipy.signal import butter, sosfiltfilt

    sos = butter(int(cfg["slope_order"]), [float(cfg["lo_hz"]), min(float(cfg["hi_hz"]), 0.45 * sr)], "bandpass", fs=sr, output="sos")
    m = sosfiltfilt(sos, np.asarray(x, dtype=np.float64).mean(axis=1))
    return np.repeat(m[:, None], 2, axis=1)


def _voiced_ratio(v: np.ndarray, i: np.ndarray, sr: int, active: np.ndarray | None = None) -> tuple[float | None, np.ndarray]:
    """主唱唱着的时候，主唱比伴奏响多少 dB（K 计权功率）。active 用同一组时间段，两种听法才能比。"""
    n = min(v.shape[0], i.shape[0])
    kv, ki = (np.asarray(pm.k_power(a[:n], sr)).reshape(-1) for a in (v, i))
    if active is None:
        active = kv > kv.max() * 1e-3 if kv.size and kv.max() > 1e-9 else np.zeros(kv.size, dtype=bool)
    m = min(kv.size, ki.size, active.size)
    s = active[:m]
    if not s.any():
        return None, active
    return float(10 * np.log10(max(kv[:m][s].sum(), 1e-15) / max(ki[:m][s].sum(), 1e-15))), active


def time_lag(a: np.ndarray, b: np.ndarray, sr: int, max_ms: float = 50.0) -> tuple[float, float] | None:
    """a 比 b 晚多少个样本，和对上时的相关。只看 300 Hz 以上：母带的高通会转低频的相位，
    低音重的伴奏用全频段比，会把相位差误当成整体挪了位置（实测一条伴奏误报 284 个样本）。"""
    from scipy.signal import butter, sosfiltfilt

    n = min(a.shape[0], b.shape[0])
    sos = butter(4, 300.0, "highpass", fs=sr, output="sos")
    u, v = (sosfiltfilt(sos, np.asarray(q[:n], dtype=np.float64).mean(axis=1)) for q in (a, b))
    r = pm._xcorr(u, v, sr, max_ms)
    return None if r is None else (r[0], r[1])


def playback(lufs: float, tp: float, p: dict) -> dict:
    """这个平台放出来会是多响、峰值多高。只按公开的规则推算，不是实测。"""
    row = {k: p.get(k) for k in ("id", "name", "target_lufs", "turn_up", "confidence", "source")}
    if p.get("target_lufs") is None:
        return {**row, "gain_db": None, "playback_lufs": None, "playback_true_peak_dbtp": None, "note": "没有可靠的数字，不推算"}
    off, note, limited = float(p["target_lufs"]) - lufs, None, 0.0
    head = float(p.get("headroom_db") or 0.0)
    gain = off
    if off > 0:
        if p["turn_up"] == "headroom":
            gain = min(off, max(0.0, -head - tp))
            if gain < off - 0.05:
                note = f"差 {off - gain:.1f} dB 抬不满：峰值余量不够"
        elif p["turn_up"] == "limiter":
            limited = max(0.0, tp + off + head)
            note = f"平台的限幅器要压掉约 {limited:.1f} dB" if limited > 0.05 else None
        else:
            gain = 0.0
            note = "不往上抬" if p["turn_up"] == "none" else "往不往上抬不知道，按不抬算"
    return {**row, "gain_db": _r(gain, 1), "playback_lufs": _r(lufs + gain, 1), "playback_true_peak_dbtp": _r(min(tp + gain, -head) if p["turn_up"] == "limiter" and off > 0 else tp + gain, 1), "note": note}


def gate_file(path: Path, spec: dict, plats: dict, *, premaster: Path | None = None, version_of: Path | None = None, vocal: Path | None = None,
              instrumental: Path | None = None, label: str | None = None) -> dict:
    """查一个母带文件，返回 {file, checks, codecs, platforms, small_speaker, compare, measured, skipped}。"""
    from fx_core import true_peak_db

    path = Path(path)
    x, sr = read_audio(path)
    S = Sheet(spec)
    skipped: list[str] = []
    res = {"file": str(path), "sha256": sha256_file(path), "label": label or path.stem, "sample_rate": sr, "channels": x.shape[1], "samples": x.shape[0],
           "duration_s": _r(x.shape[0] / sr, 3), "premaster": str(premaster) if premaster else None, "version_of": str(version_of) if version_of else None}
    ed = edges(x, sr, spec["fade"])
    if ed["silent"] or x.shape[0] < sr:
        S.info("silent", "静音或不足 1 秒", None, note="其他检查都没做")
        return {**res, "checks": S.rows, "codecs": [], "platforms": [], "small_speaker": None, "compare": None, "measured": {}, "skipped": ["静音或不足 1 秒"]}

    m = pm.measure_track(x, sr, "mix")
    mm, det = m["metrics"], m["detail"]
    lufs, tp = mm["lufs_i"], true_peak_db(x, sr)
    res["measured"] = {**{k: mm.get(k) for k in ("lufs_i", "lra_lu", "plr_db", "psr_db", "crest_db", "stereo_corr", "width_db", "low_corr", "mono_fold_loss_db")}, "true_peak_dbtp": _r(tp), "edges": ed}

    # 编码
    codecs = codec_roundtrip(path, spec["codecs"], tp)
    if not codecs:
        skipped.append(CODEC_MISSING)
    for c in codecs:
        if c.get("error"):
            S.info(f"codec_true_peak.{c['id']}", f"{c['name']} 编码后真峰值", None, note=f"没有编成：{c['error']}")
            continue
        S.add("codec_true_peak", c["true_peak_dbtp"], label=f"{c['name']} 编码再解码后的真峰值", id_suffix=f".{c['id']}", note=f"比母带{'高' if c['change_db'] >= 0 else '低'} {abs(c['change_db']):g} dB")
        S.add("codec_over_fs", c["samples_over_fs"], label=f"{c['name']} 解码后超过满刻度的样本", id_suffix=f".{c['id']}")

    # 头尾
    S.add("lead_short", ed["lead_ms"], label="开头静音（太短）")
    S.add("lead_long", ed["lead_ms"], label="开头静音（太长）")
    S.add("start_step", ed["first_sample_dbfs"], label="第一个样本的电平")
    S.add("tail_level", ed["tail_50ms_dbfs"], label="最后 50 毫秒的电平")
    S.add("tail_step", ed["last_sample_dbfs"], label="最后一个样本的电平")
    S.add("tail_silence_long", ed["tail_silence_s"], label="结尾静音")
    S.info("fade", "淡出", (ed["fade"] or {}).get("length_s"), "s", note=f"最后 {ed['fade']['length_s']:g} 秒降了 {ed['fade']['drop_db']:g} dB" if ed["fade"] else "没有明显的淡出")

    # 瑕疵
    S.add("dc", mm["dc_offset"], label="直流偏移")
    S.add("clicks", mm["click_count"], label="咔哒", where=det.get("click_times_s"))
    z = zero_runs(x, sr, spec["checks"]["digital_silence"]["min_s"])
    S.add("digital_silence", len(z), label="中间的数字静音", where=z[:20] or None)

    # 单声道和低频
    S.add("mono_fold", mm["mono_fold_loss_db"], label="折单声道的响度损失")
    S.add("mono_fold_band", mm["mono_fold_worst_db"], label="折单声道掉得最多的倍频程", where=f"{mm['mono_fold_worst_hz']} Hz" if mm.get("mono_fold_worst_hz") else None)
    S.add("low_corr", mm["low_corr"], label="120 Hz 以下左右相关")

    # 小喇叭
    y = small_speaker_signal(x, sr, spec["small_speaker"])
    sp = {"band_hz": [spec["small_speaker"]["lo_hz"], spec["small_speaker"]["hi_hz"]], "loudness_change_lu": _r((pm.lufs_i(y, sr) or -70.0) - lufs)}
    S.add("small_loudness", sp["loudness_change_lu"], label="小喇叭上整体响度的变化")
    if vocal and instrumental:
        (v, vs), (i, isr) = read_audio(vocal), read_audio(instrumental)
        if vs == isr:
            full, act = _voiced_ratio(v, i, vs)
            small, _ = _voiced_ratio(small_speaker_signal(v, vs, spec["small_speaker"]), small_speaker_signal(i, vs, spec["small_speaker"]), vs, act)
            sp.update(vocal_to_inst_full_db=_r(full), vocal_to_inst_small_db=_r(small), measured_on=[vocal.name, instrumental.name])
            S.add("small_vocal", _r(small), label="小喇叭上主唱比伴奏", note="用分轨量的，不是从母带里分出来的")
            S.add("small_vocal_drop", _r(small - full) if small is not None and full is not None else None, label="主唱比伴奏：小喇叭减全频段")
        else:
            skipped.append("主唱分轨和伴奏采样率不同，小喇叭上的主唱没量")
    else:
        skipped.append("没有主唱分轨或伴奏文件，小喇叭上的主唱没量")
    res["small_speaker"] = sp

    # 平台
    res["platforms"] = [playback(lufs, tp, p) for p in plats["platforms"]]
    louder = spec["checks"]["loud_true_peak"]["louder_than"]
    if lufs > louder:
        S.add("loud_true_peak", _r(tp), label=f"母带比 {louder:g} LUFS 响时的真峰值")

    # 和母带前比
    res["compare"] = None
    if premaster:
        b, bsr = read_audio(premaster)
        if bsr != sr:
            skipped.append(f"母带前是 {bsr} Hz、母带是 {sr} Hz，前后对比没做")
        else:
            c = pm.compare_versions(b, x, sr, "mix")
            d = c["delta"]
            bands = {k[5:-3]: v for k, v in d.items() if k.startswith("band_") and k.endswith("_db") and not k.endswith("_dev_db") and v is not None}
            worst = max(bands, key=lambda k: abs(bands[k])) if bands else None
            res["compare"] = {"metrics": c["metrics"], "band_change_db": bands, "delta": {k: d.get(k) for k in ("psr_db", "psr_min_db", "plr_db", "crest_db", "lra_lu", "width_db", "low_corr", "mono_fold_loss_db", "click_count", "hf_cutoff_hz")}}
            S.add("psr_drop", d.get("psr_db"), label="瞬态余量 PSR：母带减母带前")
            S.add("plr_drop", d.get("plr_db"), label="峰值余量 PLR：母带减母带前")
            S.add("width_change", d.get("width_db"), label="声场宽度：母带减母带前")
            S.add("band_shift", bands.get(worst) if worst else None, label="偏得最多的频段（等响后）", where=f"{worst} {pm.BANDS[worst][0]}–{pm.BANDS[worst][1]} Hz" if worst else None)
            S.add("low_corr_drop", d.get("low_corr"), label="低频左右相关：母带减母带前")
            S.add("midband_loss", c["metrics"].get("midband_loss_db"), label="1–4 kHz 损失（等响后）")
            lag = time_lag(x, b, sr)
            S.add("align_lag", _r(round(lag[0]), 0) if lag else None, label="和母带前的时间差", note=f"相关 {lag[1]:.2f}，只看 300 Hz 以上" if lag else None)
            S.add("new_clicks", d.get("click_count"), label="比母带前多出的咔哒")
    else:
        skipped.append("没有母带前文件，前后对比没做")

    if version_of:
        _version_checks(S, x, sr, Path(version_of), skipped)
    return {**res, "codecs": codecs, "checks": S.rows, "skipped": skipped}


def _version_checks(S: Sheet, x: np.ndarray, sr: int, main: Path, skipped: list[str], suffix: str = "", name: str = "") -> None:
    a, asr = read_audio(main)
    if asr != sr:
        skipped.append(f"{name or '这个版本'}和主版本采样率不同（{sr} 和 {asr}），长度没比")
        return
    d = x.shape[0] - a.shape[0]
    S.add("length_diff", _r(1000.0 * d / sr, 3), label=f"{name}和主版本的长度差", id_suffix=suffix, note=f"{d:+d} 个样本")
    n = min(x.shape[0], a.shape[0], 90 * sr)
    xc = time_lag(x[:n], a[:n], sr)
    if xc and abs(xc[1]) >= 0.3:
        S.add("version_lag", _r(1000.0 * xc[0] / sr, 3), label=f"{name}和主版本的时间差", id_suffix=suffix, note=f"相关 {xc[1]:.2f}")
    else:
        S.info(f"version_lag{suffix}", f"{name}和主版本的时间差", None, note="两版波形太不像，时间差量不准")


# ============================================================ 项目
def _source_of(project: Path, master: Path, folders: tuple[str, ...]) -> Path | None:
    """母带是从哪个文件做的：先看母带报告里的 input，路径搬过家就按文件名在项目里找。"""
    rep = read_json(master.with_name(master.name.replace("_master_24bit.wav", "_master-report.json")), {}) or {}
    src = rep.get("input")
    if not src:
        return None
    if Path(src).is_file():
        return Path(src)
    name = str(src).replace("\\", "/").rsplit("/", 1)[-1]
    return next((project / d / name for d in folders if (project / d / name).is_file()), None)


def project_targets(project: Path) -> tuple[Path, Path | None]:
    """(完整版母带, 伴奏版母带或 None)。"""
    def one(sub):
        hits = sorted((project / "07_master" / sub).glob("*_master_24bit.wav"))
        return max(hits, key=lambda p: p.stat().st_mtime) if hits else None

    main = one("main")
    if main is None:
        raise ValueError(f"{project.name} 里没有 07_master/main/*_master_24bit.wav：先跑 sp.py finish 或 master")
    return main, one("instrumental")


def gate_project(project: Path, spec: dict, plats: dict) -> list[dict]:
    main, inst = project_targets(project)
    vocal = next(iter(sorted((project / "05_stems").glob("*lead_vocals*.wav"))), None)
    band = project / "06_mix" / "instrumental.wav"
    out = [gate_file(main, spec, plats, premaster=_source_of(project, main, ("04_takes", "inbox")), vocal=vocal if band.is_file() else None,
                     instrumental=band if band.is_file() and vocal else None, label="完整版")]
    S = Sheet(spec)
    skipped: list[str] = []
    for f, nm in ((project / "06_mix" / "acapella.wav", "清唱"), (project / "06_mix" / "instrumental_with_bgv.wav", "带和声伴奏")):
        if f.is_file():
            x, sr = read_audio(f)
            _version_checks(S, x, sr, main, skipped, f".{f.stem}", nm)
    out[0]["checks"] += S.rows
    out[0]["skipped"] += skipped
    if inst:
        out.append(gate_file(inst, spec, plats, premaster=_source_of(project, inst, ("06_mix",)), version_of=main, label="伴奏版"))
    return out


# ============================================================ 报告
def summarize(files: list[dict]) -> dict:
    c = {"PASS": 0, "WARN": 0, "INFO": 0}
    for f in files:
        for r in f["checks"]:
            c[r["status"]] += 1
    return c


def _val(r: dict) -> str:
    if r["value"] is None:
        return "—"
    return f"{r['value']:g} {r['unit']}".strip() if isinstance(r["value"], (int, float)) else str(r["value"])


def _limit(r: dict) -> str:
    if r.get("op") is None:
        return ""
    return f"越线条件 {'绝对值 >' if r['op'] == 'abs>' else r['op']} {r['limit']:g}"


def render_md(rep: dict) -> str:
    L = ["# 母带后的检查", "", f"- 生成：{rep['created']}", f"- 结果：{rep['summary']['WARN']} 条 WARN、{rep['summary']['PASS']} 条 PASS、{rep['summary']['INFO']} 条 INFO。只作信息，不阻断交付。",
         f"- 阈值都是待确认假设（references/post/master/gates.yaml）；平台数字核对于 {rep['platforms_checked']}。", ""]
    for f in rep["files"]:
        L += [f"## {f['label']}：{Path(f['file']).name}", "", "| 结果 | 检查 | 量到 | 线 | 说明 |", "|---|---|---|---|---|"]
        for r in sorted(f["checks"], key=lambda r: {"WARN": 0, "INFO": 1, "PASS": 2}[r["status"]]):
            w = r.get("where")
            where = "" if not w else f"位置：{w if isinstance(w, str) else '、'.join(str(q['start_s']) + ' s' if isinstance(q, dict) else str(q) + ' s' for q in w[:8])}"
            L.append(f"| {r['status']} | {r['name']} | {_val(r)} | {_limit(r)} | {'；'.join(t for t in (r.get('note'), where, r.get('hint')) if t)} |")
        if f["platforms"]:
            L += ["", "| 平台 | 目标 | 放出来的响度 | 放出来的真峰值 | 平台加减 | 备注 | 依据 |", "|---|---|---|---|---|---|---|"]
            for p in f["platforms"]:
                L.append(f"| {p['name']} | {_cell(p['target_lufs'])} | {_cell(p['playback_lufs'])} | {_cell(p['playback_true_peak_dbtp'])} | {_cell(p['gain_db'])} | {p.get('note') or ''} | {p['confidence']}：{p['source']} |")
        if f["skipped"]:
            L += ["", "没查的：" + "；".join(f["skipped"])]
        L.append("")
    return "\n".join(L)


def _cell(v) -> str:
    return "不知道" if v is None else f"{v:g}"


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py gates", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="母带文件，或项目目录 / 项目名")
    ap.add_argument("--premaster", help="母带前的文件，用来查母带造成的损伤（项目会自动找）")
    ap.add_argument("--version-of", help="主版本：查长度和时间是不是对得上（给伴奏版、清唱版用）")
    ap.add_argument("--out", help="报告写到哪个目录")
    ap.add_argument("--json", action="store_true", help="把报告打印成 JSON")
    a = ap.parse_args(argv)
    spec, plats = load_spec()
    t = Path(a.target)
    try:
        for p in (a.premaster, a.version_of):
            if p and not Path(p).is_file():
                raise ValueError(f"找不到文件: {p}")
        if t.is_file():
            pre = Path(a.premaster) if a.premaster else None
            if pre is None and t.name.endswith("_master_24bit.wav"):
                from form_audit import find_project

                pj = find_project(t.resolve().parent)
                pre = _source_of(pj or t.parent, t, ("04_takes", "inbox", "06_mix"))
            files = [gate_file(t, spec, plats, premaster=pre, version_of=Path(a.version_of) if a.version_of else None)]
            out = Path(a.out) if a.out else t.parent
            stem = f"{t.stem}_gates-report"
        else:
            if a.premaster or a.version_of:
                raise ValueError("--premaster 和 --version-of 只用在单个文件上，项目会自动找")
            from common import PROJECTS_DIR

            pj = next((d for d in (t, PROJECTS_DIR / a.target) if (d / "project.json").is_file()), None)
            if pj is None:
                raise ValueError(f"既不是文件也不是项目: {a.target}")
            files = gate_project(pj, spec, plats)
            out = Path(a.out) if a.out else pj / "07_master" / "gates"
            stem = "gates-report"
    except ValueError as e:
        print(f"⛔ {e}")
        return 2
    except (OSError, RuntimeError) as e:
        print(f"⛔ 处理失败：{e}")
        return 1
    rep = {"tool": "gates", "created": now_iso(), "status_note": "全部是 PASS / WARN / INFO，不阻断；阈值是待确认假设", "platforms_checked": str(plats["checked"]), "summary": summarize(files), "files": files}
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / f"{stem}.json", rep)
    (out / f"{stem}.md").write_text(render_md(rep) + "\n", encoding="utf-8", newline="\n")
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
        return 0
    for f in files:
        n = summarize([f])
        print(f"{f['label']}（{Path(f['file']).name}）：{n['WARN']} 条 WARN、{n['PASS']} 条 PASS、{n['INFO']} 条 INFO")
        for r in f["checks"]:
            if r["status"] == "WARN":
                print(f"  WARN {r['name']}：{_val(r)}（{_limit(r)}）。{r['hint']}")
        for s in f["skipped"]:
            print(f"  没查：{s}")
    print(f"  报告：{out / (stem + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
