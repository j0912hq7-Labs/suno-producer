"""Objective audio analysis: loudness (EBU R128), true peak, LRA, clipping, stereo, spectrum, BPM, key, silence."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np

from common import db, find_tool, now_iso, read_audio, run, true_peak_db, write_json

THIRD_OCT = [25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600,
             2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000]
OCTAVE = [63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def ebur128(path: Path) -> dict | None:
    """Integrated loudness, LRA and true peak from ffmpeg's ebur128 filter (authoritative when available)."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        return None
    r = run([ffmpeg, "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"], check=False)
    txt = r.stderr
    i = txt.rfind("Summary:")
    if i < 0:
        return None
    s = txt[i:]

    def grab(pat):
        m = re.search(pat, s)
        return float(m.group(1)) if m else None

    return {
        "integrated_lufs": grab(r"I:\s+(-?[\d.]+)\s+LUFS"),
        "lra_lu": grab(r"LRA:\s+(-?[\d.]+)\s+LU\b"),
        "true_peak_dbtp": grab(r"Peak:\s+(-?[\d.]+)\s+dBFS"),
    }


def band_power(sig: np.ndarray, sr: int, centers, frac: int) -> dict:
    from scipy.signal import welch

    nper = int(min(16384, max(1024, len(sig) // 4)))
    f, p = welch(sig.astype(np.float64), fs=sr, nperseg=nper)
    df = f[1] - f[0]
    half = 2 ** (1 / (2 * frac))
    out = {}
    for fc in centers:
        lo, hi = fc / half, fc * half
        if hi > sr / 2:
            continue
        m = (f >= lo) & (f < hi)
        out[fc] = float(p[m].sum() * df) if m.any() else 0.0
    return out


def stereo_info(x: np.ndarray, sr: int) -> dict:
    if x.shape[1] < 2:
        return {"channels": 1, "correlation": 1.0, "mono_fold_loss_db": {}, "worst_band_hz": None, "worst_loss_db": 0.0, "side_to_mid_db": None}
    L, R = x[:, 0].astype(np.float64), x[:, 1].astype(np.float64)
    corr = float(np.corrcoef(L, R)[0, 1]) if np.std(L) > 1e-9 and np.std(R) > 1e-9 else 1.0
    M, S = (L + R) / 2, (L - R) / 2
    pl, pr, pm = (band_power(v, sr, OCTAVE, 1) for v in (L, R, M))
    ref_floor = max(((pl[k] + pr[k]) / 2) for k in pl) * 1e-5  # ignore bands >50 dB below the loudest
    loss = {}
    for fc in pl:
        ref = (pl[fc] + pr[fc]) / 2
        if ref > ref_floor and pm[fc] > 0:
            loss[fc] = round(10 * np.log10(pm[fc] / ref), 2)
        elif ref > ref_floor:
            loss[fc] = -60.0
    worst_fc = min(loss, key=loss.get) if loss else None
    side_mid = db(np.sqrt(np.mean(S**2)) / max(np.sqrt(np.mean(M**2)), 1e-12))
    return {
        "channels": int(x.shape[1]),
        "correlation": round(corr, 3),
        "mono_fold_loss_db": {str(k): v for k, v in loss.items()},
        "worst_band_hz": worst_fc,
        "worst_loss_db": loss[worst_fc] if worst_fc else 0.0,
        "side_to_mid_db": round(side_mid, 2),
    }


def silence_info(mono: np.ndarray, sr: int, thresh_db: float = -60.0, win: float = 0.1) -> dict:
    hop = int(sr * win)
    n = len(mono) // hop
    if n == 0:
        return {"lead_s": 0.0, "tail_s": 0.0, "tail_rms_db": None, "internal_gaps": []}
    frames = mono[: n * hop].reshape(n, hop).astype(np.float64)
    rdb = 20 * np.log10(np.maximum(np.sqrt(np.mean(frames**2, axis=1)), 1e-9))
    quiet = rdb < thresh_db
    lead = 0
    while lead < n and quiet[lead]:
        lead += 1
    tail = 0
    while tail < n - lead and quiet[n - 1 - tail]:
        tail += 1
    gaps, i = [], lead
    while i < n - tail:
        if quiet[i]:
            j = i
            while j < n - tail and quiet[j]:
                j += 1
            if (j - i) * win >= 0.5:
                gaps.append({"start_s": round(i * win, 2), "len_s": round((j - i) * win, 2)})
            i = j
        else:
            i += 1
    last = rdb[-10:]
    return {"lead_s": round(lead * win, 2), "tail_s": round(tail * win, 2), "tail_rms_db": round(float(last.mean()), 1), "internal_gaps": gaps}


def estimate_key(chroma: np.ndarray) -> dict:
    scores = []
    for k in range(12):
        for mode, prof in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            c = float(np.corrcoef(np.roll(prof, k), chroma)[0, 1])
            scores.append((c, NOTE_NAMES[k], mode))
    scores.sort(reverse=True)
    return {"key": f"{scores[0][1]} {scores[0][2]}", "corr": round(scores[0][0], 3), "margin_to_runner_up": round(scores[0][0] - scores[1][0], 3), "runner_up": f"{scores[1][1]} {scores[1][2]}"}


def musical_features(mono: np.ndarray, sr: int) -> dict:
    """Tempo and key. Uses sac_compat instead of librosa (Smart App Control blocks numba, which librosa needs): the
    same kind of estimate, not numerically identical to the librosa figures in older reports."""
    from sac_compat import chroma as chroma_of, resample, tempo as tempo_of

    y = np.asarray(resample(mono.astype(np.float32), sr, 22050), dtype=np.float32) if sr != 22050 else mono.astype(np.float32)
    max_n = 150 * 22050  # analyse at most 150 s from the middle
    if len(y) > max_n:
        s = (len(y) - max_n) // 2
        y = y[s : s + max_n]
    bpm = float(tempo_of(y, 22050))
    chroma = chroma_of(y, 22050, n_fft=8192, hop=4096).mean(axis=1)
    return {
        "method": "sac_compat: onset autocorrelation tempo + STFT chroma (not librosa)",
        "bpm_est": round(bpm, 1),
        "bpm_note": "节拍估计可能是半速/倍速；以听感与 project.json 里确认的 bpm 为准",
        "bpm_candidates": [round(bpm / 2, 1), round(bpm, 1), round(bpm * 2, 1)],
        "key_est": estimate_key(chroma),
    }


def short_term_lufs(x: np.ndarray, sr: int, win: float = 3.0) -> list:
    import pyloudnorm as pyln

    meter = pyln.Meter(sr)
    n = int(win * sr)
    out = []
    for s in range(0, max(1, len(x) - n + 1), n):
        try:
            v = float(meter.integrated_loudness(x[s : s + n].astype(np.float64)))
            out.append(round(v, 1) if np.isfinite(v) else None)
        except Exception:  # noqa: BLE001
            out.append(None)
    return out


# ------------------------------------------------------------------ 分段与分窗（2026-11-17 追加，form_audit 复用）
VOCAL_BAND_HZ = (300.0, 3400.0)  # 人声频带（电话带宽）；待确认假设
KEY_WIN_S = 20.0                 # 分窗调估计的窗长（秒）；设计稿 6.8
KEY_HOP_S = 10.0                 # 窗移（秒）：半重叠，转调点的定位精度约 ±10 s；待确认假设
_MODE_WORDS = {
    "major": "major", "maj": "major", "大调": "major", "大調": "major", "장조": "major", "ionian": "major",
    "minor": "minor", "min": "minor", "m": "minor", "小调": "minor", "小調": "minor", "단조": "minor", "aeolian": "minor",
}
_ACC = {"#": 1, "♯": 1, "b": -1, "♭": -1, "升": 1, "降": -1}


def equal_bounds(duration_s: float, n: int = 8) -> list[tuple[float, float]]:
    """全曲等分成 n 段的 (起, 止) 秒。"""
    edges = np.linspace(0.0, float(duration_s), n + 1)
    return [(round(float(edges[i]), 3), round(float(edges[i + 1]), 3)) for i in range(n)]


def segment_lufs(x: np.ndarray, sr: int, bounds) -> list:
    """每段的积分响度（LUFS，BS.1770 门限）。不足 0.4 s 或全静音的段给 None。x 是 (n, ch) 或单声道。"""
    import pyloudnorm as pyln

    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    meter = pyln.Meter(sr)
    out = []
    for s, e in bounds:
        a, b = int(max(0.0, s) * sr), int(min(x.shape[0] / sr, e) * sr)
        if b - a < int(0.4 * sr):
            out.append(None)
            continue
        try:
            v = float(meter.integrated_loudness(x[a:b]))
        except Exception:  # noqa: BLE001
            v = float("-inf")
        out.append(round(v, 2) if np.isfinite(v) else None)
    return out


def band_ratio(sig: np.ndarray, sr: int, lo: float = VOCAL_BAND_HZ[0], hi: float = VOCAL_BAND_HZ[1], ref: np.ndarray | None = None) -> float | None:
    """lo–hi 频带能量占比。ref 为 None 时是 sig 自身全频带能量里的占比；给了 ref（例如整曲）时是 sig 的带内能量 / ref 的带内能量
    （用人声分轨算“人声在中频里占多少”）。信号太短或静音时给 None。"""
    from scipy.signal import welch

    sig = np.asarray(sig, dtype=np.float64)
    if sig.ndim > 1:
        sig = sig.mean(axis=1)
    if sig.shape[0] < 2048:
        return None

    def bandpow(v):
        nper = int(min(8192, max(1024, v.shape[0] // 8)))
        f, p = welch(v, fs=sr, nperseg=nper)
        m = (f >= lo) & (f < hi)
        return float(p[m].sum()), float(p.sum())

    inband, total = bandpow(sig)
    if ref is None:
        return round(inband / total, 4) if total > 1e-20 else None
    r = np.asarray(ref, dtype=np.float64)
    if r.ndim > 1:
        r = r.mean(axis=1)
    rin, _ = bandpow(r[: sig.shape[0]])
    return round(min(inband / rin, 10.0), 4) if rin > 1e-20 else None


def chroma_track(mono: np.ndarray, sr: int, n_fft: int = 8192, hop: int = 2048) -> tuple[np.ndarray, float]:
    """整曲色度序列 (12, 帧) 与帧率（帧/秒），先重采样到 22050 Hz。每帧最大值归一（sac_compat.chroma）。"""
    from sac_compat import chroma as chroma_of, resample

    y = np.asarray(resample(mono.astype(np.float32), sr, 22050), dtype=np.float32) if sr != 22050 else mono.astype(np.float32)
    return chroma_of(y, 22050, n_fft=n_fft, hop=hop), 22050.0 / hop


def windowed_keys(mono: np.ndarray | None, sr: int, win_s: float = KEY_WIN_S, hop_s: float = KEY_HOP_S, chroma=None) -> list[dict]:
    """按 win_s 秒一窗（hop_s 窗移）估计调，用来看有没有转调。chroma=(C, fps) 可复用已算好的色度。静音窗跳过。"""
    C, fps = chroma if chroma is not None else chroma_track(mono, sr)
    n = C.shape[1]
    dur = n / fps
    starts = [float(s) for s in np.arange(0.0, max(dur - win_s, 0.0) + 1e-6, hop_s)]
    if starts and starts[-1] + win_s < dur - 1.0:
        starts.append(dur - win_s)  # 末尾不足一个窗移的部分也覆盖到
    out = []
    for t in starts:
        a, b = int(t * fps), min(n, int((t + win_s) * fps))
        if b - a < 2:
            continue
        seg = C[:, a:b]
        voiced = float((seg.sum(axis=0) > 0).mean())
        v = seg.mean(axis=1)
        if voiced >= 0.5 and np.std(v) > 1e-6:
            out.append({"start_s": round(t, 1), "end_s": round(min(t + win_s, dur), 1), **estimate_key(v)})
    return out


def parse_key(text) -> tuple[int | None, str | None] | None:
    """把 'C# minor'、'Am'、'Bb major'、'G 小调'、'降E大调'、'in D minor' 解析成 (主音音级 0–11 或 None, 'major'/'minor' 或 None)。
    只写了大小调（'minor'、'小调'）时主音为 None。读不懂给 None。"""
    if not text:
        return None
    s = str(text).strip()
    s = re.sub(r"^(?:in|key\s*(?:of)?|调性|調性|调|key)\s*[:：]?\s*", "", s, flags=re.I).strip()
    m = re.match(r"^(升|降)?\s*([A-Ga-g])\s*([#♯b♭]?)\s*(.*)$", s)
    if m:
        pc = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(2).upper()]
        pc += _ACC.get(m.group(1) or "", 0) + _ACC.get(m.group(3) or "", 0)
        rest = m.group(4).strip().lower()
        mode = None
        for w in sorted(_MODE_WORDS, key=len, reverse=True):
            if rest.startswith(w):
                mode = _MODE_WORDS[w]
                break
        if mode is None and rest == "":
            mode = "minor" if m.group(2).islower() else "major"
        if mode is None:
            return None
        return pc % 12, mode
    low = s.lower()
    for w in sorted(_MODE_WORDS, key=len, reverse=True):
        if len(w) > 1 and low.startswith(w):
            return None, _MODE_WORDS[w]
    return None


def key_name(pc: int | None, mode: str | None) -> str:
    return f"{NOTE_NAMES[pc % 12]} {mode}" if pc is not None else f"(任意主音) {mode}"


def key_relation(declared, estimated) -> str | None:
    """声明调与估计调的关系：same / mode_only_match / relative（关系大小调）/ parallel（同主音异大小调）/ other。读不懂给 None。"""
    d, e = parse_key(declared), parse_key(estimated)
    if not d or not e or e[0] is None:
        return None
    dpc, dmode = d
    epc, emode = e
    if dpc is None:
        return "mode_only_match" if dmode == emode else "other"
    if dpc == epc and dmode == emode:
        return "same"
    if dmode != emode and ((dmode == "major" and (dpc + 9) % 12 == epc) or (dmode == "minor" and (dpc + 3) % 12 == epc)):
        return "relative"
    if dpc == epc:
        return "parallel"
    return "other"


def analyze_file(path: Path, musical: bool = True) -> dict:
    path = Path(path)
    x, sr = read_audio(path)
    n, ch = x.shape
    mono = x.mean(axis=1)
    sample_peak = float(np.max(np.abs(x))) if x.size else 0.0
    ff = ebur128(path)
    method = "ffmpeg-ebur128"
    if ff is None or ff.get("integrated_lufs") is None:
        import pyloudnorm as pyln

        i_lufs = float(pyln.Meter(sr).integrated_loudness(x.astype(np.float64)))
        ff = {"integrated_lufs": i_lufs, "lra_lu": None, "true_peak_dbtp": true_peak_db(x)}
        method = "pyloudnorm+oversampled-peak (ffmpeg unavailable)"
    clipped = np.abs(x) >= 0.999
    runs = int(np.sum(np.diff(np.concatenate([[0], clipped.any(axis=1).astype(int)])) == 1)) if x.size else 0
    i_lufs, tp = ff["integrated_lufs"], ff["true_peak_dbtp"]
    result = {
        "path": str(path),
        "analyzed": now_iso(),
        "duration_s": round(n / sr, 3),
        "sample_rate": sr,
        "channels": ch,
        "loudness": {
            "integrated_lufs": i_lufs,
            "lra_lu": ff["lra_lu"],
            "true_peak_dbtp": tp,
            "sample_peak_dbfs": round(db(sample_peak), 2),
            "plr_db": round(tp - i_lufs, 2) if (tp is not None and i_lufs is not None) else None,
            "method": method,
        },
        "clipping": {"samples_ge_0.999": int(clipped.sum()), "runs": runs},
        "dc_offset": round(float(np.max(np.abs(x.mean(axis=0)))), 6),
        "stereo": stereo_info(x, sr),
        "silence": silence_info(mono, sr),
        "third_octave_db": {str(fc): round(10 * np.log10(max(p, 1e-20)), 2) for fc, p in band_power(mono, sr, THIRD_OCT, 3).items()},
        "short_term_lufs_3s": short_term_lufs(x, sr),
    }
    if musical:
        try:
            result["musical"] = musical_features(mono, sr)
        except Exception as e:  # noqa: BLE001
            result["musical"] = {"error": str(e)}
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--out", help="写 JSON 的路径")
    ap.add_argument("--no-musical", action="store_true", help="跳过 BPM/调估计（更快）")
    args = ap.parse_args(argv)
    res = analyze_file(Path(args.file), musical=not args.no_musical)
    L = res["loudness"]
    print(f"{Path(args.file).name}: {res['duration_s']}s {res['sample_rate']}Hz {res['channels']}ch")
    print(f"  I={L['integrated_lufs']} LUFS  LRA={L['lra_lu']} LU  TP={L['true_peak_dbtp']} dBTP  PLR={L['plr_db']} dB  ({L['method']})")
    print(f"  clipped samples={res['clipping']['samples_ge_0.999']}  DC={res['dc_offset']}  corr={res['stereo']['correlation']}  worst mono-fold={res['stereo']['worst_loss_db']} dB @ {res['stereo']['worst_band_hz']} Hz")
    if "musical" in res and "bpm_est" in res["musical"]:
        m = res["musical"]
        print(f"  BPM≈{m['bpm_est']} (候选 {m['bpm_candidates']})  key≈{m['key_est']['key']} (margin {m['key_est']['margin_to_runner_up']})")
    if args.out:
        write_json(Path(args.out), res)
        print("  已写入", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
