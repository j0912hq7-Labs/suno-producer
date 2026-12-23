"""保音高变速、变调（sp.py stretch）。用 ffmpeg 的 rubberband 滤镜；输出采样率、声道数与源一致（铁律 11：不重采样）。

用法:
  sp.py stretch <音频> --out <文件> [--ratio 1.05 | --from-bpm 128 --to-bpm 140] [--semitones -2]
                [--formant auto|preserve|shift] [--quality high|standard|fast] [--transients crisp|mixed|smooth]
                [--subtype PCM_24]

  --ratio      速度倍数：1.05 = 快 5%，输出时长 = 原时长 / 1.05
  --from-bpm / --to-bpm   按速度换算倍数（ratio = to / from）
  --semitones  变调半音数（可以是小数，例如 -0.5）
  --formant    共振峰：preserve = 保持（人声变调不变“娃娃音 / 怪物音”），shift = 跟着移；
               auto（默认）= 文件名像人声（vocal、voice、vox、人声、唱）时 preserve，否则 shift
  --quality    high（默认）= rubberband pitchq=quality、立体声一起处理；standard = pitchq=speed；fast = 再加短窗口
  --transients mixed（默认）/ crisp（鼓、打击乐分轨）/ smooth（弦乐、pad）。实测 ffmpeg 里的 rubberband（实时模式）用 crisp
               处理持续的谐波音会把谱线抹宽（合成 220 Hz 音变速 ×1.1：crisp 时第 8 强的频点只比主峰低 3.9 dB，mixed 时低 42.7 dB），
               所以默认 mixed

没有 rubberband 滤镜时退回 ffmpeg atempo：只变速、不能变调（给了 --semitones 会警告并只做变速；只要求变调时直接报错）。
不会用 asetrate 之类改采样率的办法变调。

校验（写进 stretch.json，结果只能当提示）:
  时长    输出时长 vs 原时长 / ratio，报误差毫秒和百分比
  音高    整曲平均频谱在对数频率轴上和源做互相关，找最像的平移量（半音）；另报 FFT 主峰的偏移。两者都是粗测
输出目录写 / 更新 stretch.json（manifest：源、sha256、参数、ffmpeg 滤镜串、校验、输出）；ffmpeg 日志写在
<输出名>.stretch.log。不登记素材权利（本项目约定，2026-11-24）；旧 manifest 里的 source_rights 字段一律忽略。
"""
from __future__ import annotations

import argparse
import math
import sys
import tempfile
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import find_tool, now_iso, read_audio, sha256_file, write_wav  # noqa: E402
from cut_audio import update_manifest  # noqa: E402

TOOL = "stretch"
VERSION = "1.0"
HINT = "时长和音高校验是粗测，只能当提示"
VOCAL_WORDS = ("vocal", "voice", "vox", "人声", "唱", "acapella", "a_cappella")
QUALITY = {
    "high": {"pitchq": "quality", "channels": "together"},
    "standard": {"pitchq": "speed", "channels": "together"},
    "fast": {"pitchq": "speed", "channels": "apart", "window": "short"},
}
PITCH_SEARCH_ST = 13.0      # 音高校验的搜索范围（± 半音）
PITCH_RES_ST = 0.02         # 对数频率轴的分辨率（半音）


def atempo_chain(ratio: float) -> list[str]:
    """atempo 每级只能 0.5–2.0（老版本），拆成几级相乘。"""
    parts = []
    r = ratio
    while r > 2.0:
        parts.append(2.0)
        r /= 2.0
    while r < 0.5:
        parts.append(0.5)
        r /= 0.5
    parts.append(r)
    return [f"atempo={p:.10g}" for p in parts]


def log_spectrum(mono: np.ndarray, sr: int, lo: float = 60.0, hi: float = 5000.0) -> tuple[np.ndarray, np.ndarray]:
    """整曲平均功率谱（Welch），重采样到对数频率轴（每 PITCH_RES_ST 半音一点），取 dB、去均值。"""
    from scipy.signal import welch  # noqa: PLC0415

    nper = int(min(1 << 15, max(1024, 1 << int(math.log2(max(mono.size, 2))))))
    f, p = welch(mono.astype(np.float64), fs=sr, nperseg=min(nper, mono.size))
    hi = min(hi, sr / 2 * 0.95)
    st = np.arange(12 * math.log2(lo / 440.0), 12 * math.log2(hi / 440.0), PITCH_RES_ST)
    fq = 440.0 * 2 ** (st / 12)
    v = 10 * np.log10(np.interp(fq, f, p) + 1e-20)
    return st, v - v.mean()


def pitch_shift_xcorr(src: np.ndarray, out: np.ndarray, sr: int) -> float | None:
    """对数频率轴上的互相关峰（半音），正 = 输出更高。"""
    st, a = log_spectrum(src, sr)
    _, b = log_spectrum(out, sr)
    k = int(round(PITCH_SEARCH_ST / PITCH_RES_ST))
    if a.size <= 2 * k + 10:
        return None
    best, arg = -np.inf, 0
    core = slice(k, a.size - k)
    for d in range(-k, k + 1):
        c = float(np.dot(a[core], b[k + d:a.size - k + d]))
        if c > best:
            best, arg = c, d
    return round(arg * PITCH_RES_ST, 3)


def main_peak_hz(mono: np.ndarray, sr: int, lo: float = 100.0, hi: float = 5000.0) -> float | None:
    from scipy.signal import welch  # noqa: PLC0415

    if mono.size < 2048:
        return None
    nper = int(min(1 << 16, 1 << int(math.log2(mono.size))))
    f, p = welch(mono.astype(np.float64), fs=sr, nperseg=nper)
    sel = np.flatnonzero((f >= lo) & (f <= min(hi, sr / 2)))
    if sel.size < 3:
        return None
    i = int(sel[np.argmax(p[sel])])
    if 0 < i < p.size - 1:
        a, b, c = np.log(p[i - 1] + 1e-30), np.log(p[i] + 1e-30), np.log(p[i + 1] + 1e-30)
        den = a - 2 * b + c
        sh = 0.5 * (a - c) / den if den != 0 else 0.0
        return float(f[i] + sh * (f[1] - f[0]))
    return float(f[i])


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="sp.py stretch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", help="源音频")
    ap.add_argument("--out", required=True, help="输出文件（.wav / .flac）")
    ap.add_argument("--ratio", type=float, help="速度倍数（1.05 = 快 5%%）")
    ap.add_argument("--from-bpm", type=float, help="原速度（和 --to-bpm 一起用）")
    ap.add_argument("--to-bpm", type=float, help="目标速度")
    ap.add_argument("--semitones", type=float, default=0.0, help="变调半音数（默认 0）")
    ap.add_argument("--formant", choices=["auto", "preserve", "shift"], default="auto", help="共振峰（默认 auto：人声 preserve，其他 shift）")
    ap.add_argument("--quality", choices=list(QUALITY), default="high", help="处理质量（默认 high）")
    ap.add_argument("--transients", choices=["crisp", "mixed", "smooth"], default="mixed", help="瞬态处理（默认 mixed；鼓分轨可用 crisp）")
    ap.add_argument("--subtype", default=None, choices=["PCM_16", "PCM_24", "FLOAT"],
                    help="输出位深（默认 PCM_24；输出峰值超过 0 dBFS 时自动改写 FLOAT，不削波、不改电平）")
    a = ap.parse_args(argv)

    src = Path(a.audio)
    if not src.is_file():
        print(f"⛔ 找不到音频: {src}")
        return 2
    out = Path(a.out)
    if out.suffix.lower() not in (".wav", ".flac"):
        print("⛔ --out 要是 .wav 或 .flac 文件")
        return 2
    if out.resolve() == src.resolve():
        print("⛔ --out 不能和源文件是同一个文件")
        return 2
    if a.ratio is not None and (a.from_bpm or a.to_bpm):
        print("⛔ --ratio 和 --from-bpm/--to-bpm 只能选一种")
        return 2
    if (a.from_bpm is None) != (a.to_bpm is None):
        print("⛔ --from-bpm 和 --to-bpm 要一起给")
        return 2
    if a.from_bpm is not None:
        if a.from_bpm <= 0 or a.to_bpm <= 0:
            print("⛔ BPM 要大于 0")
            return 2
        ratio = a.to_bpm / a.from_bpm
    else:
        ratio = a.ratio if a.ratio is not None else 1.0
    if not math.isfinite(ratio) or not 0.25 <= ratio <= 4.0:
        print(f"⛔ 速度倍数 {ratio:g} 超出 0.25–4 的范围")
        return 2
    if not math.isfinite(a.semitones) or abs(a.semitones) > 24:
        print("⛔ --semitones 应在 -24 到 +24 之间")
        return 2
    if abs(ratio - 1.0) < 1e-9 and abs(a.semitones) < 1e-9:
        print("⛔ 速度和音高都没变（给 --ratio、--from-bpm/--to-bpm 或 --semitones）")
        return 2

    ff = find_tool("ffmpeg")
    if not ff:
        print("⛔ 找不到 ffmpeg（应在 <工作区>/tools/ffmpeg/bin 或 PATH 里）。装法见 references/local-studio.md，要先经使用者同意再装")
        return 3
    from studio_tools import ffmpeg_has_filter, run_external  # noqa: PLC0415

    has_rb = ffmpeg_has_filter("rubberband")
    warnings: list[str] = []
    pitch_applied = a.semitones
    if not has_rb:
        if abs(ratio - 1.0) < 1e-9:
            print("⛔ 这个 ffmpeg 没有 rubberband 滤镜，不能保速变调（atempo 只能变速）。换带 librubberband 的 ffmpeg 版本，"
                  "装法见 references/local-studio.md，要先经使用者同意再装")
            return 3
        if abs(a.semitones) > 1e-9:
            warnings.append(f"这个 ffmpeg 没有 rubberband 滤镜，退回 atempo：只变速，--semitones {a.semitones:g} 没有执行")
            pitch_applied = 0.0
        else:
            warnings.append("这个 ffmpeg 没有 rubberband 滤镜，退回 atempo（只变速）")

    x, sr = read_audio(src)
    n_src, ch = x.shape
    dur_src = n_src / sr
    if n_src < int(0.05 * sr):
        print(f"⛔ 源文件只有 {dur_src * 1000:.1f} ms，太短，变速变调没有意义")
        return 2
    formant = a.formant
    if formant == "auto":
        formant = "preserve" if any(w in src.stem.lower() for w in VOCAL_WORDS) else "shift"
    pitch_scale = 2 ** (pitch_applied / 12.0)
    if has_rb:
        opts = {"tempo": f"{ratio:.10g}", "pitch": f"{pitch_scale:.10g}", "transients": a.transients,
                "formant": "preserved" if formant == "preserve" else "shifted", **QUALITY[a.quality]}
        filt = "rubberband=" + ":".join(f"{k}={v}" for k, v in opts.items())
        engine = "ffmpeg rubberband"
    else:
        filt = ",".join(atempo_chain(ratio))
        engine = "ffmpeg atempo（回退）"

    out.parent.mkdir(parents=True, exist_ok=True)
    log = out.with_suffix(out.suffix + ".stretch.log")
    with tempfile.TemporaryDirectory(prefix="sp-stretch-", dir=str(out.parent)) as td:
        tmp = Path(td) / "out.wav"
        cmd = [ff, "-hide_banner", "-nostdin", "-y", "-i", str(src), "-vn", "-af", filt, "-ar", str(sr), "-ac", str(ch),
               "-c:a", "pcm_f32le", str(tmp)]
        try:
            run_external(cmd, log_path=log, timeout=3600)
        except Exception as e:  # noqa: BLE001
            print(f"⛔ ffmpeg 失败，日志: {log}\n{e}")
            return 1
        y, sr2 = read_audio(tmp)
    if sr2 != sr or y.shape[1] != ch:
        print(f"⛔ 输出格式和源不一致（{sr2} Hz / {y.shape[1]} 声道 vs {sr} Hz / {ch} 声道），不写入")
        return 1
    clip = float(np.max(np.abs(y))) if y.size else 0.0
    if a.subtype is None:
        # 变速变调会让峰值高过源（2026-11-21 真实分轨实测 +0.2～+0.6 dBFS）。写 PCM 会削波，改电平又会打乱和其他分轨的相对电平，
        # 所以默认改写 32-bit float，电平原样保留。
        a.subtype = "FLOAT" if clip > 1.0 and out.suffix.lower() != ".flac" else "PCM_24"
        if clip > 1.0 and a.subtype != "FLOAT":
            warnings.append(f"输出峰值 {20 * math.log10(clip):+.2f} dBFS 超过 0，FLAC 不能存浮点，写出的文件会削波；改输出 .wav 可避免")
        elif a.subtype == "FLOAT":
            warnings.append(f"输出峰值 {20 * math.log10(clip):+.2f} dBFS 超过 0：改写 32-bit float，不削波、电平不变")
    elif clip > 1.0 and a.subtype != "FLOAT":
        warnings.append(f"输出峰值 {20 * math.log10(clip):+.2f} dBFS 超过 0，你指定了 {a.subtype}，写出的文件会削波")
    write_wav(out, y.astype(np.float32), sr, a.subtype)

    # ---------- 校验
    dur_out = y.shape[0] / sr
    expect = dur_src / ratio
    err_ms = (dur_out - expect) * 1000.0
    ms, mo = x.mean(axis=1), y.mean(axis=1)
    xc = pitch_shift_xcorr(ms, mo, sr)
    f_in, f_out = main_peak_hz(ms, sr), main_peak_hz(mo, sr)
    peak_st = round(12 * math.log2(f_out / f_in), 3) if f_in and f_out else None
    check = {
        "hint": HINT,
        "duration_src_s": round(dur_src, 6), "duration_out_s": round(dur_out, 6), "duration_expected_s": round(expect, 6),
        "duration_error_ms": round(err_ms, 2), "duration_error_pct": round(err_ms / 10.0 / expect, 3) if expect > 0 else None,
        "pitch_target_st": round(pitch_applied, 3),
        "pitch_measured_st_xcorr": xc, "pitch_error_st_xcorr": round(xc - pitch_applied, 3) if xc is not None else None,
        "main_peak_hz_src": round(f_in, 2) if f_in else None, "main_peak_hz_out": round(f_out, 2) if f_out else None,
        "pitch_measured_st_peak": peak_st, "pitch_error_st_peak": round(peak_st - pitch_applied, 3) if peak_st is not None else None,
        "method": "时长按样本数；音高 = 整曲平均频谱在对数频率轴上的互相关峰（分辨率 0.02 半音）与 FFT 主峰频率比，都只是粗测",
    }

    created = now_iso()
    src_sha = sha256_file(src)
    item = {"file": out.name, "path": str(out.resolve()), "source": str(src.resolve()), "source_sha256": src_sha,
            "ratio": round(ratio, 8), "semitones": pitch_applied, "semitones_requested": a.semitones, "formant": formant,
            "quality": a.quality, "transients": a.transients, "engine": engine, "filter": filt,
            "sample_rate": sr, "channels": ch, "subtype": a.subtype, "check": check, "warnings": warnings,
            "created": created}
    run = {"tool": TOOL, "version": VERSION, "created": created, "params": {k: v for k, v in vars(a).items() if k not in ("audio", "out")},
           "inputs": [{"path": str(src.resolve()), "sha256": src_sha}], "outputs": [str(out.resolve()), str(log.resolve())],
           "ffmpeg": ff, "filter": filt}
    mpath = update_manifest(out.parent, "stretch.json", [item], run)

    print(f"源: {src.name}（{sr} Hz，{ch} 声道，{dur_src:.3f} s）")
    print(f"处理: {engine}  速度 ×{ratio:.6g}  变调 {pitch_applied:+g} 半音  共振峰 {formant}  质量 {a.quality}")
    print(f"  滤镜: {filt}")
    print(f"输出: {out}（{sr} Hz，{ch} 声道，{a.subtype}，{dur_out:.3f} s）")
    print(f"校验（{HINT}）:")
    print(f"  时长 {dur_out:.4f} s，应为 {expect:.4f} s，误差 {err_ms:+.1f} ms（{check['duration_error_pct']:+.3f}%）")
    if xc is not None:
        print(f"  音高（频谱互相关）{xc:+.2f} 半音，目标 {pitch_applied:+.2f}，差 {xc - pitch_applied:+.2f}")
    if peak_st is not None:
        print(f"  音高（FFT 主峰 {f_in:.1f} → {f_out:.1f} Hz）{peak_st:+.2f} 半音，差 {peak_st - pitch_applied:+.2f}")
    if xc is not None and peak_st is not None and abs(xc - peak_st) > 0.3:
        print("  · 两种粗测不一致（FFT 主峰容易被换成别的泛音或被调幅边带带偏），以频谱互相关为参考，最终要听")
    for w in warnings:
        print("  ⚠ " + w)
    print(f"manifest: {mpath}   日志: {log}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
