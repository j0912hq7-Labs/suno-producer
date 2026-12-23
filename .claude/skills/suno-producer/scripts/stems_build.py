"""Build instrumental / a-cappella / bus stems by SUMMING Suno stems (no phase inversion, no resampling).

Note: Suno says Split from Mix / Advanced Split stems are regenerated, so a stem sum is a reconstruction, not "the mix
minus the vocals". When a complete Instrumental file exists and the split does not reproduce it, that file is used.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np

from common import (
    AUDIO_EXTS, DEFAULT_QC, db, ensure_stereo, is_placeholder, now_iso, read_audio, read_json, require_unblocked,
    resolve_project, sha256_file, write_json, write_wav,
)
from ingest_audio import VALID_ROLES

CACHE_SCHEMA = 3  # 2026-12-22: 3 = tail fade on the summed files
VOCAL_ROLES = ["lead_vocals", "backing_vocals"]
BUSES = {
    "drums": ["drums", "percussion"],
    "bass": ["bass"],
    "music": ["guitar", "keyboard", "strings", "brass", "woodwinds", "synth", "fx"],
    "vocals": VOCAL_ROLES,
}


def _scan_stem_files(stem_dir: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    """Return sorted (role, path) pairs in 05_stems without decoding audio."""
    found: list[tuple[str, Path]] = []
    unrecognized: list[str] = []
    seen: dict[str, str] = {}
    if not stem_dir.is_dir():
        return found, unrecognized
    for p in sorted(Path(stem_dir).iterdir()):
        if not p.is_file() or p.suffix.lower() not in AUDIO_EXTS:
            continue
        role = re.sub(r"_\d+$", "", p.stem)
        if role not in VALID_ROLES:
            unrecognized.append(p.name)
            continue
        if role in seen:
            raise SystemExit(
                f"05_stems 里同一角色 {role} 有多个文件: {seen[role]} 与 {p.name}。"
                "请重新运行 ingest（用 --assign 或 --stem-take 解决冲突），不要手工往 05_stems 放文件。"
            )
        seen[role] = p.name
        found.append((role, p))
    return found, unrecognized


def _unknown_unassigned_shas(project: Path, stem_dir: Path) -> dict[str, str]:
    """Return hashes of files in 05_stems/_unassigned that are NOT explicitly role=exclude."""
    un_dir = stem_dir / "_unassigned"
    if not un_dir.is_dir():
        return {}
    spec = read_json(project / "01_analysis" / "source-spec.json", {}) or {}
    excluded_names = {
        Path(str(r.get("source_path") or r.get("file") or "")).name
        for r in (spec.get("files") or [])
        if isinstance(r, dict) and r.get("role") == "exclude"
    }
    return {
        f.name: sha256_file(f)
        for f in sorted(un_dir.iterdir())
        if f.is_file() and f.name not in excluded_names
    }


def select_stems(stem_dir: Path, with_audio: bool = False) -> tuple[list[dict], list[dict], list[str]]:
    """Single source of truth for which files in 05_stems are real stems (used by stems_build, pack_project, finish).

    Returns (used, skipped_silent, unrecognized). Sub-folders (e.g. _unassigned) are ignored.
    Raises SystemExit if one role has more than one file (ingest guarantees that cannot happen).
    """
    used: list[dict] = []
    silent: list[dict] = []
    pairs, unrecognized = _scan_stem_files(stem_dir)
    for role, p in pairs:
        x, sr = read_audio(p)
        rms = db(float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))) if x.size else -240.0
        peak = db(float(np.max(np.abs(x)))) if x.size else -240.0
        item = {
            "role": role, "path": str(p), "name": p.name, "sample_rate": sr,
            "rms_db": round(rms, 1), "peak_db": round(peak, 1),
        }
        if with_audio:
            item["audio"] = ensure_stereo(x)
        (silent if is_placeholder(rms, peak) else used).append(item)
    for s in silent:
        s.pop("audio", None)
    return used, silent, unrecognized


def mix(parts: list[np.ndarray]) -> np.ndarray | None:
    """Chunked float64 stem summation (bounded accumulator RAM, lossless float32 output)."""
    if not parts:
        return None
    n = max(p.shape[0] for p in parts)
    out = np.zeros((n, 2), dtype=np.float32)
    chunk = 1 << 18
    for off in range(0, n, chunk):
        end = min(n, off + chunk)
        acc = np.zeros((end - off, 2), dtype=np.float64)
        for p in parts:
            if off < p.shape[0]:
                hi = min(p.shape[0], end)
                acc[: hi - off] += p[off:hi]
        out[off:end] = acc.astype(np.float32)
    return out


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2))) if x.size else 0.0


def residual_db(a: np.ndarray, ref: np.ndarray) -> float:
    k = min(a.shape[0], ref.shape[0])
    return round(db(_rms(a[:k] - ref[:k]) / max(_rms(ref[:k]), 1e-12)), 1)


def pick_accompaniment(split: np.ndarray, inst: np.ndarray, unassigned: bool) -> tuple[str, float, str]:
    """同时有 instrumental 整轨和单独的乐器分轨时，伴奏用哪一份：(stems 或 instrumental_file, 残差 dB, 一句话)。两份都用就叠了两遍。"""
    resid, limit = residual_db(split, inst), DEFAULT_QC["stems_split_residual_max_db"]
    if resid <= limit and not unassigned:
        return "stems", resid, f"同时存在 instrumental 与单独分轨：分轨之和能还原它（残差 {resid} dB），伴奏由分轨相加，instrumental 文件只作对照"
    why = "有分轨尚未指定角色" if unassigned else f"分轨之和与它相差较大（残差 {resid} dB，门限 {limit} dB，假设值）"
    return "instrumental_file", resid, f"单独分轨不完整（{why}）：伴奏直接使用完整的 instrumental 文件"


def best_corr(a: np.ndarray, b: np.ndarray, sr: int, max_ms: float = 100.0) -> float | None:
    """Peak normalised cross-correlation within +/-max_ms: ignores gain and small offsets."""
    n = min(len(a), len(b))
    if n == 0:
        return None
    x, y = a[:n].astype(np.float64), b[:n].astype(np.float64)
    x, y = x - x.mean(), y - y.mean()
    nx, ny = np.sqrt((x**2).sum()), np.sqrt((y**2).sum())
    if nx < 1e-9 or ny < 1e-9:
        return None
    size = int(2 ** np.ceil(np.log2(2 * n)))
    c = np.fft.irfft(np.fft.rfft(x, size) * np.conj(np.fft.rfft(y, size)), size)
    lag = int(sr * max_ms / 1000)
    return round(float(np.max(np.abs(np.concatenate([c[: lag + 1], c[-lag:]]))) / (nx * ny)), 3)


def chroma_corr(a: np.ndarray, b: np.ndarray, sr: int) -> float | None:
    """Harmony over time. Survives regenerated stems, whose waveforms need not match the mix."""
    from sac_compat import chroma, resample  # not librosa: Smart App Control blocks numba, which librosa needs

    n = min(len(a), len(b))
    if n < sr:
        return None
    sr2 = 11025
    c1 = chroma(resample(a[:n].astype(np.float32), sr, sr2), sr2, n_fft=4096, hop=4096)
    c2 = chroma(resample(b[:n].astype(np.float32), sr, sr2), sr2, n_fft=4096, hop=4096)
    m = min(c1.shape[1], c2.shape[1])
    if m < 2:
        return None
    v = np.corrcoef(c1[:, :m].ravel(), c2[:, :m].ravel())[0, 1]
    return round(float(v), 3) if np.isfinite(v) else None


def _resolve_ref_take(project: Path, eff_take: str | None) -> Path | None:
    takes = [p for p in (project / "04_takes").glob("*") if p.suffix.lower() in AUDIO_EXTS]
    if eff_take:
        cand = project / "04_takes" / eff_take
        return cand if cand.is_file() else None
    return takes[0] if len(takes) == 1 else None


def _cache_outputs_valid(old_outs: dict, mix_dir: Path) -> bool:
    if not isinstance(old_outs, dict) or not old_outs:
        return False
    for name, meta in old_outs.items():
        if not isinstance(meta, dict):
            return False
        p = Path(str(meta.get("file") or ""))
        if not p.is_file():
            p = mix_dir / f"{name}.wav"
        if not p.is_file():
            return False
        expected_sha = meta.get("sha256")
        if expected_sha and sha256_file(p) != expected_sha:
            return False
    return True


# 分轨相加的文件，最后一个样本不在零附近就在末尾做一小段淡出，免得结尾“啪”一声（2026-12-22）。
# 线取 post/master/gates.yaml 的 tail_step（−60 dBFS，r18 第 12.2 节）；长度在 5–10 毫秒里取中间。都是待确认假设。
TAIL_STEP_DBFS = -60.0
TAIL_FADE_MS = 8.0


def fade_tail(x: np.ndarray, sr: int) -> tuple[np.ndarray, dict | None]:
    """末样本高于 TAIL_STEP_DBFS 时，最后 TAIL_FADE_MS 毫秒用半个余弦淡到零；否则原样返回同一个数组，逐样本不变。"""
    if x.shape[0] == 0:
        return x, None
    last = float(np.max(np.abs(x[-1])))
    if db(last) <= TAIL_STEP_DBFS:
        return x, None
    n = min(x.shape[0], max(2, int(round(TAIL_FADE_MS / 1000 * sr))))
    y = x.copy()
    y[-n:] = y[-n:] * (0.5 + 0.5 * np.cos(np.linspace(0.0, np.pi, n)))[:, None].astype(y.dtype)
    return y, {"last_sample_dbfs": round(db(last), 1), "fade_ms": round(n / sr * 1000, 2), "samples": n}


def build(project: Path, take: str | None = None, *, reuse_cache: bool = False) -> dict:
    require_unblocked(project)
    stem_dir, mix_dir = project / "05_stems", project / "06_mix"
    mix_dir.mkdir(exist_ok=True)
    pj = read_json(project / "project.json", {})
    eff_take = take or pj.get("selected_take") or pj.get("last_take")
    ref = _resolve_ref_take(project, eff_take)

    # Zero-decode cache check: inspect filenames & SHA-256 before decoding any stem WAV.
    pairs, _meta_unrec = _scan_stem_files(stem_dir)
    all_stem_shas = {role: sha256_file(p) for role, p in pairs}
    unassigned_unknown_shas = _unknown_unassigned_shas(project, stem_dir)
    cache_meta = {
        "schema": CACHE_SCHEMA,
        "qc_limit": DEFAULT_QC["stems_split_residual_max_db"],
        "unassigned_unknown_shas": unassigned_unknown_shas,
        "compared_take": eff_take,
        "ref_name": ref.name if ref else None,
        "ref_sha": sha256_file(ref) if (ref and ref.is_file()) else None,
    }
    report_path = mix_dir / "stems-report.json"
    if reuse_cache and all_stem_shas and report_path.is_file():
        old = read_json(report_path, {}) or {}
        if (
            old.get("all_stems_sha256") == all_stem_shas
            and old.get("cache_meta") == cache_meta
            and _cache_outputs_valid(old.get("outputs") or {}, mix_dir)
        ):
            cached = dict(old)
            cached["cached"] = True
            return cached

    # 上一份报告里登记过的派生文件名（写新报告前先读），清理只限这些名字
    prev_report = read_json(report_path, {}) if report_path.is_file() else {}
    prev_outputs = (prev_report or {}).get("outputs") if isinstance(prev_report, dict) else None
    prev_output_names = set(prev_outputs) if isinstance(prev_outputs, dict) else set()

    used, silent, unrecognized = select_stems(stem_dir, with_audio=True)
    notes: list[str] = []
    for s in silent:
        notes.append(f"跳过静音占位轨 {s['name']}（峰值 {s['peak_db']} dBFS，RMS {s['rms_db']} dBFS）")
    for n in unrecognized:
        notes.append(f"未识别的文件未参与合成: {n}")
    if not used:
        if silent:
            raise SystemExit(f"05_stems 里的分轨全部被判为静音占位: {[s['name'] for s in silent]}")
        raise SystemExit("05_stems 里没有可用分轨。先放入 inbox 并运行 ingest。")
    rates = sorted({u["sample_rate"] for u in used})
    if len(rates) > 1:
        raise SystemExit(f"分轨采样率不一致 {rates}：为避免静默重采样，已中止。请先确认来源。")
    sr = rates[0]
    stems = {u["role"]: u["audio"] for u in used}
    lengths = {k: v.shape[0] for k, v in stems.items()}
    spread = (max(lengths.values()) - min(lengths.values())) / sr
    if spread > 0.05:
        notes.append(f"分轨长度相差 {spread:.3f}s，较短的轨在尾部补零")

    outputs: dict[str, dict] = {}

    def emit(name: str, arr: np.ndarray | None):
        if arr is None:
            return
        out_path = mix_dir / f"{name}.wav"
        write_wav(out_path, arr, sr, subtype="FLOAT")
        peak_dbfs = round(db(float(np.max(np.abs(arr)))), 2)
        if peak_dbfs > 0.0:
            notes.append(f"{name}.wav 峰值 {peak_dbfs} dBFS（>0 dBFS，32-bit FLOAT 未削波；直接转 PCM 前需限幅）")
        outputs[name] = {
            "file": str(out_path),
            "peak_dbfs": peak_dbfs,
            "seconds": round(arr.shape[0] / sr, 2),
            "sha256": sha256_file(out_path),
        }

    for bus, roles in BUSES.items():
        emit(f"bus_{bus}", mix([stems[r] for r in roles if r in stems]))

    inst_stem = stems.pop("instrumental", None)  # a ready-made instrumental (2-stem download)
    non_vocal = [v for k, v in stems.items() if k not in VOCAL_ROLES]
    split_resid = None
    source = None
    if non_vocal and inst_stem is not None:
        split = mix(non_vocal)
        source, split_resid, why = pick_accompaniment(split, inst_stem, bool(unassigned_unknown_shas))
        inst = split if source == "stems" else inst_stem
        notes.append(why)
    elif non_vocal:
        inst, source = mix(non_vocal), "stems"
    else:
        inst, source = inst_stem, ("instrumental_file" if inst_stem is not None else None)
    vocals = mix([stems[r] for r in VOCAL_ROLES if r in stems])
    all_sum = mix([x for x in (inst, vocals) if x is not None])
    tail_fades: dict[str, dict] = {}

    def emit_faded(name: str, arr: np.ndarray | None):
        if arr is not None:
            arr, info = fade_tail(arr, sr)
            if info:
                tail_fades[name] = info
                notes.append(f"{name}.wav 最后一个样本在 {info['last_sample_dbfs']} dBFS，结尾加了 {info['fade_ms']:g} 毫秒淡出，前面不变")
        emit(name, arr)

    # Suno 给的整条 instrumental 文件原样写出；相加做出来的才淡出。remix_sum 只用来比对，不动
    (emit_faded if source == "stems" else emit)("instrumental", inst)
    if "backing_vocals" in stems and inst is not None:
        emit_faded("instrumental_with_bgv", mix([inst, stems["backing_vocals"]]))
    emit_faded("acapella", vocals)
    emit("remix_sum", all_sum)

    # 只删上一份 stems-report 登记过、这次不再产出的派生 WAV；06_mix 里其他 .wav（用户文件、混音、母带）一律不动
    for name in sorted(prev_output_names - set(outputs)):
        old_wav = mix_dir / f"{name}.wav"
        if old_wav.is_file():
            try:
                old_wav.unlink()
                notes.append(f"删除上次产出、这次不再产出的 {old_wav.name}")
            except OSError:
                pass

    input_shas = {u["role"]: all_stem_shas[u["role"]] for u in used if u["role"] in all_stem_shas}
    report = {
        "generated": now_iso(), "sample_rate": sr,
        "stems_used": sorted(u["role"] for u in used),
        "input_stems_sha256": input_shas,
        "all_stems_sha256": all_stem_shas,
        "compared_take": eff_take,
        "cache_meta": cache_meta,
        "cached": False,
        "skipped_silent": [s["name"] for s in silent], "unrecognized": unrecognized,
        "instrumental_source": source, "split_vs_instrumental_residual_db": split_resid,
        "tail_fades": tail_fades,
        "notes": notes, "outputs": outputs,
    }
    report["stems_vs_mix_compared"] = False
    if not (ref and ref.exists()):
        notes.append("没有可比对的整曲：未检查分轨与整曲是否属于同一 take")
    elif all_sum is not None:
        m, msr = read_audio(ref)
        if msr != sr:
            notes.append(f"整曲采样率 {msr} 与分轨 {sr} 不同：未检查分轨与整曲是否属于同一 take")
        else:
            m = ensure_stereo(m)
            report["stems_vs_mix_compared"] = True
            report["stems_sum_vs_mix_residual_db"] = residual_db(all_sum, m)
            report["stems_sum_vs_mix_best_corr"] = best_corr(all_sum.mean(axis=1), m.mean(axis=1), sr)
            report["stems_sum_vs_mix_chroma_corr"] = chroma_corr(all_sum.mean(axis=1), m.mean(axis=1), sr)
            report["stems_sum_vs_mix_note"] = "残差越小越吻合；Suno 分轨通常不能精确相加还原整曲（有串扰/重新生成），所以主要看相关值"
    write_json(report_path, report)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project")
    ap.add_argument("--take", help="用来比对的整曲文件名（默认 selected_take 或上次 finish 用的）")
    ap.add_argument("--reuse-cache", action="store_true", help="05_stems 哈希与 06_mix 输出未变时直接复用缓存")
    args = ap.parse_args(argv)
    rep = build(resolve_project(args.project), args.take, reuse_cache=args.reuse_cache)
    print("使用分轨:", ", ".join(rep["stems_used"]), "| 伴奏来源:", rep["instrumental_source"],
          "| 已复用缓存" if rep.get("cached") else "")
    for n in rep["notes"]:
        print("⚠", n)
    for k, v in rep["outputs"].items():
        print(f"  {k}: {v['seconds']}s peak {v['peak_dbfs']} dBFS")
    if rep["stems_vs_mix_compared"]:
        print(f"  分轨相加 vs 整曲: 残差 {rep['stems_sum_vs_mix_residual_db']} dB，波形相关 {rep['stems_sum_vs_mix_best_corr']}，色度相关 {rep['stems_sum_vs_mix_chroma_corr']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
