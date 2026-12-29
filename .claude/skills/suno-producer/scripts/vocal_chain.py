"""vocal_chain.py — 人声链，以及“逐步执行、逐步验收、没过就退回”的引擎（后期层，2026-12-22）。

用法
  sp.py vocal <人声.wav | 项目> [--role lead_vocals|rap_vocal|backing_vocals] [--family 族] [--key C --mode major]
              [--tune off|natural|polished|hard] [--level dB] [--music 伴奏.wav]
              [--make-harmony 3rd-above|3rd-below|5th-above] [--sections chorus]
              [--want 原子,…] [--skip 原子,…] [--out 目录] [--dry-run] [--json]
  修音另有（2026-12-28）：[--notes-table 改过的逐音表.csv] [--melody 旋律.mid] [--tune-vote]

做什么
  先量，再按 references/post/chains 里这个角色的链决定哪些步骤要跑（没越线的不做），一步一步跑。每一步前后都量，用原子自己写的
  验收条件判；没过就按它的 fallback 退回（减半再试一次、旁路、或退回整条链），退回的声音不留在输出里。
  修音默认关：只报告偏了多少。调从 --key、project.json 或方案来（chords.json 只当提示），没有就不修并说明。
  有伴奏的歌对着伴奏的标准音修，不是一律往 440 拉（量法在 tune_ref.py）；伴奏就在 440 附近的没有区别。
  修音那一步只重做要修的那几个音，不碰别的地方；每个音偏多少、修不修、为什么写进 tune-notes.csv（Excel 能直接打开）。
  改表里的一格（修不修、目标音、修正音分），用 --notes-table 再跑一次就照你的来。--dry-run 只出表不修。
  只修单声部主唱：和声、整曲、混响很重的轨量出来就不修，写明原因。
  合成和声默认不做；做出来的是用这条主唱移调得到的，报告里写明“合成”。

输出（默认写到 <项目>/06_mix/vocal/ 或 <文件所在目录>/vocal-<文件名>/；全是新文件，原文件不动，采样率不变，32-bit float）
  <轨名>_dry.wav       处理后的干声
  <轨名>_reverb.wav    混响返回，只有湿声
  <轨名>_delay.wav     延迟返回，只有湿声
  <轨名>_harmony.wav   点名要和声时才有
  envelopes.json       逐句的音量包络，session_fx 的 envelopes 格式（param: volume_prefx）
  tune-notes.csv       点名修音时才有：逐音表
  vocal-report.json / vocal-report.md

退出码  0 完成；1 有步骤出错或输出不对；2 参数或输入有误；3 要的外部工具不在（目前没有必须的）。
要去混响、去串音、拆主唱和和声时只给建议的命令（sp.py vocal-models、separate），不自动跑模型。
阈值在 references/post/（targets、atoms、mix-defaults.yaml），都是待确认假设。

参考  引擎的做法是自写；测量口径来自 post_measure；修音用 tune_notes（逐音）和 fx_space 的 TD-PSOLA；和声按调内音级逐音移调（r12 第 3.12 节）。
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import fx_base  # noqa: E402
import fx_registry  # noqa: E402
import post_atoms as pa  # noqa: E402
import post_measure as pm  # noqa: E402
import tune_notes as tn  # noqa: E402
import tune_ref  # noqa: E402
import tune_table as tt  # noqa: E402
from fx_base import as2d, db2lin  # noqa: E402

VERSION = 1
DEFAULTS = common.REFERENCES_DIR / "post" / "mix-defaults.yaml"
ROLES = ("lead_vocals", "rap_vocal", "backing_vocals")
# 绝对电平类：等响以后要加上等响用的增益，才和 post_measure.compare_versions 的 delta 一个意思
LEVELS = {"rms_dbfs", "active_rms_dbfs", "noise_floor_dbfs", "lufs_i", "lufs_m_max", "lufs_s_max", "sample_peak_dbfs", "true_peak_dbtp", "tail_rms_dbfs"}
COMPARE = {"gain_match_db", "null_residual_db", "below8k_diff_db", "above8k_change_db", "midband_loss_db", "consonant_loss_db"}
PAIR = {k for k, d in pm.METRICS.items() if d.scope == "pair"}
RELATION = {"vocal_to_inst_db", "vocals_to_inst_db", "vocal_masked_ratio", "vocal_presence_margin_db", "bgv_to_lead_db", "stem_rel_lu", "kick_masked_ratio",
            "bass_duck_db", "kick_bass_env_corr", "low_pair_sum_gain_db", "mix_corr", "mix_lag_ms"}
VOICES = ("lead_vocals", "backing_vocals", "harmony", "vocals", "acapella", "rap_vocal")
ZH = {"run": "跑了", "halved": "减半后跑了", "bypassed": "退回", "reverted": "退回", "chain-reverted": "整条链退回", "skip": "跳过", "manual": "要手工", "noop": "没找到要修的", "error": "出错"}


class VocalError(ValueError):
    """参数或输入有误（退出码 2）。"""


def defaults(path: Path = DEFAULTS) -> dict:
    import yaml

    d = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    if d.get("schema") != "suno-mix-defaults/1":
        raise VocalError(f"{path.name} 的 schema 不认识: {d.get('schema')}")
    return d


def val(d: dict, *keys):
    """取数据文件里的一个数：{value: …} 或直接写的数都认。"""
    for k in keys:
        d = d[k]
    return d["value"] if isinstance(d, dict) and "value" in d else d


# ====================================================================== 按需测量
def _levels(x: np.ndarray, sr: int) -> dict[str, np.ndarray]:
    """10 ms 一帧的几条电平曲线，和 post_measure 的 _vocal_frames、_band_levels 同一套帧。"""
    nfft = 1024 if sr <= 50000 else 2048
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    sel = {"all": (40, 20000), "mid": (1000, 4000), "con": pm.CONSONANT_HZ, "sib": pm.SIB_HZ, "ref": pm.SIB_REF_HZ}
    ix = {k: (int(np.searchsorted(f, lo)), int(np.searchsorted(f, min(hi, sr / 2)))) for k, (lo, hi) in sel.items()}
    out: dict[str, list] = {k: [] for k in sel}
    for _, P in pm._stft_power(x, nfft, int(round(0.01 * sr))):
        for k, (a, b) in ix.items():
            out[k].append(P[:, a:b].sum(1))
    return {k: pm._pdb(np.concatenate(v), 1e-14) if v else np.zeros(0) for k, v in out.items()}


class Frames:
    """人声的几类帧：浊音、齿音、辅音、气口。只在链的入口认一次，后面每一步都用同一批帧比，不会因为处理改了判定而变。

    认法和 post_measure._vocal、compare_versions 相同；整条链不挪时间，所以帧的位置一直有效。"""

    def __init__(self, x, sr: int):
        x = as2d(x)
        self.ok = False
        fr = pm._vocal_frames(x - x.mean(axis=0), sr)
        if fr is None:
            return
        self.ok, self.f0, self.hop = True, fr["f0"], fr["hop_s"]
        v, act, sib, lv = fr["voiced"], fr["active"], fr["sib_mask"], fr["all"]
        cons = sib.copy()
        st, en = pm._runs(v)
        for s in st:
            seg = slice(max(0, s - 4), s)
            cons[seg] |= act[seg] & ~v[seg]
        self.voiced, self.active, self.sib, self.cons = v, act, sib, cons
        self.breaths: list[tuple[int, int]] = []
        self.phrases: list[tuple[int, int]] = []
        if v.sum() < 10:
            return
        vl = float(np.median(lv[v]))
        st, en = pm._runs(ndimage.binary_closing(np.pad(v, 3), np.ones(5))[3:-3])
        for i, s in enumerate(st):
            lo = en[i - 1] if i else 0
            if (s - lo) * self.hop < 0.2:
                continue
            z = slice(lo, s)
            seg = (lv[z] < vl - 8) & (lv[z] > vl - 45) & (lv[z] > -75) & (fr["flat"][z] > 0.15) & ~sib[z]
            seg = ndimage.binary_closing(seg, np.ones(3))
            a, b = pm._runs(seg)
            for p, q in zip(a[::-1], b[::-1]):
                if 0.1 <= (q - p) * self.hop <= 0.7 and (seg.size - q) * self.hop <= 0.25:
                    self.breaths.append((lo + p, lo + q))
                    break
        # 句子：有音高或齿音、又不比元音低 15 dB 以上的地方连起来，停 0.25 秒以上算换句（分轨里常有别人漏进来的声音，只看电平分不开句）
        on = (v | sib) & (lv > vl - 15)
        ps, pe = pm._runs(ndimage.binary_closing(np.pad(on, 40), np.ones(int(0.25 / self.hop) | 1))[40:-40])
        self.phrases = [(int(a), int(b)) for a, b in zip(ps, pe) if (b - a) * self.hop >= 0.4]


class Probe:
    """一条信号的按需测量：点到哪个指标才算哪一组，算过的留着。口径和 post_measure.measure_track 一致（自测逐项核对）。"""

    GROUPS = {
        "basic": ("dc_offset", "sample_peak_dbfs", "rms_dbfs", "over_fs_count"), "clip": ("clip_runs", "clip_longest_samples"), "tp": ("true_peak_dbtp",),
        "frames": ("silence_ratio", "digital_silence_ratio", "active_rms_dbfs", "crest_db", "gap_level_db"), "noise": ("noise_floor_dbfs",),
        "edge": ("lead_silence_s", "tail_silence_s", "tail_rms_dbfs"), "click": ("click_count",),
        "loud": ("lufs_i", "lufs_m_max", "lufs_s_max", "momentary_spread_lu", "lra_lu", "psr_db", "psr_min_db"), "plr": ("plr_db",),
        "spec": tuple(f"band_{k}_db" for k in pm.BANDS) + ("subsonic_share_db", "centroid_hz", "spectral_tilt_db_oct"),
        "hf": ("hf_cutoff_hz", "hf_cliff_db", "hf_cliff_db_oct"),
        "res": ("resonance_count", "resonance_max_db", "resonance_max_hz", "hf_ring_count", "hf_ring_max_db"),
        "stereo": tuple(k for k, d in pm.METRICS.items() if d.group == "立体声"), "trans": ("onset_density_hz", "transient_index_db"),
        "rev": ("reverb_tail_s", "reverb_level_db"), "sib": ("sibilance_ratio_db",), "voc": ("ess_to_vowel_db", "breath_level_db"),
        "side_hf": ("side_hole_ratio", "side_hole_5_10k", "side_hole_10_16k", "side_hole_16_20k"), "shimmer": ("hf_shimmer_per_s",), "incoherence": ("hf_incoherence",),
        "vocal_all": ("sibilance_per_min", "sibilance_hz", "breath_count", "plosive_count", "f0_voiced_ratio", "f0_median_hz", "f0_low_hz", "f0_high_hz"),
        "pitch": ("tuning_offset_cents", "pitch_dev_cents", "pitch_dev_p90_cents", "vibrato_ratio", "vibrato_rate_hz", "vibrato_depth_cents"),
    }
    WHERE = {m: g for g, ms in GROUPS.items() for m in ms}

    def __init__(self, x, sr: int, role: str | None = None, frames: Frames | None = None, seed: dict | None = None, detail: dict | None = None, sections=None, a4: float = tune_ref.A440):
        self.x, self.sections = as2d(x), sections
        self.sr, self.role, self.frames = int(sr), role, frames
        self.m: dict = dict(seed or {})
        self.a4 = a4  # tuning_offset_cents 对着哪个标准音说；seed 里的是对着 440 量的
        if a4 != tune_ref.A440 and "tuning_offset_cents" in self.m:
            self.m["tuning_offset_cents"] = tune_ref.shifted(self.m["tuning_offset_cents"], a4)
        self.detail_: dict = dict(detail or {})
        self._keep: dict = {}
        self._lock = threading.Lock()

    # -- 映射的样子，好让 post_atoms 直接拿来判条件
    def get(self, name, default=None):
        v = self.metric(name)
        return default if v is None else v

    def __contains__(self, name):
        return name in self.WHERE

    def __getitem__(self, name):
        return self.metric(name)

    def metric(self, name: str):
        if name in self.m:
            return self.m[name]
        g = self.WHERE.get(name)
        if g is None:
            return None
        for k in self.GROUPS[g]:
            self.m.setdefault(k, None)
        self.m.update(getattr(self, "_g_" + g)() if self.x.shape[0] and np.any(self.x) else {})
        return self.m[name]

    def warm(self, groups=("basic", "clip", "tp", "frames", "noise", "edge", "click", "loud", "spec", "hf", "res", "stereo", "trans", "rev"), workers: int = 5) -> "Probe":
        """几组一起并行量好：整曲、总线判条件时差不多每组都要。结果和一个一个量相同。"""
        if not self.x.shape[0] or not np.any(self.x):
            return self
        self.ac, self.kp, self.psd  # noqa: B018  几组共用的先算
        need = [g for g in groups if any(k not in self.m for k in self.GROUPS[g])]
        with ThreadPoolExecutor(workers) as ex:
            for g, r in zip(need, ex.map(lambda g: getattr(self, "_g_" + g)(), need)):
                for k in self.GROUPS[g]:
                    self.m.setdefault(k, None)
                self.m.update(r)
        return self

    def _once(self, key, fn):
        if key not in self._keep:
            self._keep[key] = fn()
        return self._keep[key]

    @property
    def ac(self):
        return self._once("ac", lambda: self.x - self.x.mean(axis=0))

    @property
    def kp(self):
        return self._once("kp", lambda: pm.k_power(self.ac, self.sr))

    @property
    def psd(self):
        return self._once("psd", lambda: pm._psd(self.ac, self.sr))

    @property
    def levels(self):
        return self._once("levels", lambda: _levels(self.ac, self.sr))

    @property
    def rms(self):
        return self._once("rms", lambda: float(np.sqrt(np.mean(self.x ** 2))) if self.x.size else 0.0)

    def _g_basic(self):
        return {"dc_offset": pm._r(np.max(np.abs(self.x.mean(axis=0))), 6), "sample_peak_dbfs": pm._r(common.db(float(np.max(np.abs(self.x))))),
                "rms_dbfs": pm._r(common.db(self.rms)), "over_fs_count": int((np.abs(self.x) >= 0.999).sum())}

    def _g_clip(self):
        a, b = pm._runs(pm._clip_mask(self.x))
        return {"clip_runs": int(a.size), "clip_longest_samples": int((b - a).max()) if a.size else 0}

    def _g_tp(self):
        return {"true_peak_dbtp": pm._r(max(common.true_peak_db(self.x), common.db(float(np.max(np.abs(self.x))))))}

    def _g_frames(self):
        fp = pm._frame_power(self.ac, max(1, int(round(pm.FRAME_S * self.sr))))
        out: dict = {}
        if not fp.size:
            return out
        lv = pm._pdb(fp, 1e-14)
        out["silence_ratio"], out["digital_silence_ratio"] = pm._r(float((lv < pm.SILENCE_DB).mean()), 3), pm._r(float((lv < pm.DIGITAL_SILENCE_DB).mean()), 3)
        on = pm._active(lv)
        if on.any():
            a = float(pm._pdb(fp[on].mean()))
            out["active_rms_dbfs"], out["crest_db"] = pm._r(a), pm._r(common.db(float(np.max(np.abs(self.ac)))) - a)
        off = ~on & (lv > pm.DIGITAL_SILENCE_DB)
        if on.any() and off.sum() * pm.FRAME_S >= 2.0:
            out["gap_level_db"] = pm._r(float(np.median(lv[off]) - np.median(lv[on])), 1)
        return out

    def _g_noise(self):
        q = pm._pdb(pm._frame_power(self.ac, int(round(0.1 * self.sr))), 1e-14)
        q = q[q > pm.DIGITAL_SILENCE_DB]
        return {"noise_floor_dbfs": pm._r(np.percentile(q, 5), 1)} if q.size >= 10 else {}

    def _g_edge(self):
        if self.x.shape[0] < self.sr:
            return {}
        from analyze_audio import silence_info

        ac = self.ac
        si = silence_info(ac.mean(axis=1) if ac.shape[1] == 1 else ac[:, int(np.argmax(np.mean(ac ** 2, axis=0)))], self.sr)
        return {"lead_silence_s": si["lead_s"], "tail_silence_s": si["tail_s"], "tail_rms_dbfs": si["tail_rms_db"]}

    def _g_click(self):
        t = pm.find_clicks(self.ac, self.sr)
        self.detail_.setdefault("click_times_s", [pm._r(v, 3) for v in t[:40]])
        return {"click_count": len(t)}

    def _g_loud(self):
        kp, out = self.kp, {}
        out["lufs_i"] = pm._r(pm.gated_lufs(kp))
        mom, sht = pm._lk(pm._slide(kp, 4)), pm._lk(pm._slide(kp, 30))
        if mom.size:
            out["lufs_m_max"] = pm._r(mom.max())
            a = mom[mom > -60.0]
            a = a[a > np.percentile(a, 95) - pm.VOCAL_ON_LU] if a.size else a
            if a.size >= 10:
                out["momentary_spread_lu"] = pm._r(np.percentile(a, 95) - np.percentile(a, 5), 1)
        if sht.size:
            out["lufs_s_max"], out["lra_lu"] = pm._r(sht.max()), pm._r(pm._loudness_range(sht), 1)
            ns = int(round(0.1 * self.sr))
            pk = np.max(np.abs(self.x[: kp.size * ns]).reshape(kp.size, ns, -1).max(axis=1), axis=1)
            pk3 = ndimage.maximum_filter1d(pk, 30, origin=-15)[: sht.size][::10]
            s1 = sht[::10]
            ok = (s1 > s1.max() - 20) & (s1 > -70)
            if ok.any():
                psr = 20 * np.log10(np.maximum(pk3[ok], 1e-9)) - s1[ok]
                out["psr_db"], out["psr_min_db"] = pm._r(np.median(psr), 1), pm._r(np.percentile(psr, 5), 1)
        return out

    def _g_plr(self):
        a, b = self.metric("true_peak_dbtp"), self.metric("lufs_i")
        return {"plr_db": pm._r(a - b)} if a is not None and b is not None else {}

    def _g_spec(self):
        if self.psd is None or self.x.shape[0] < 4096 or float(self.psd[1].sum()) <= pm.EPS:
            return {}
        f, p = self.psd
        inb = (f >= 20) & (f < 20000)
        tot = float(p[inb].sum())
        out = {f"band_{k}_db": pm._r(v, 1) for k, v in pm.band_shares(f, p).items()}
        out["subsonic_share_db"] = pm._r(float(pm._pdb(p[(f > 0) & (f < 20)].sum() / tot, 1e-12)), 1)
        out["centroid_hz"] = pm._r(float((f[inb] * p[inb]).sum()) / tot, 0)
        c, W = pm._log_grid(f, pm.TILT_HZ[0], min(pm.TILT_HZ[1], 0.45 * self.sr), 12)
        out["spectral_tilt_db_oct"] = pm._r(np.polyfit(np.log2(c), pm._pdb(p @ W), 1)[0])
        return out

    def _g_hf(self):
        if self.psd is None or self.x.shape[0] < 4096 or float(self.psd[1].sum()) <= pm.EPS:
            return {}
        e = pm.hf_edge(*self.psd, self.sr)
        self.detail_.setdefault("hf_has_cliff", e["has_cliff"])
        return {"hf_cutoff_hz": pm._r(e["cutoff_hz"], 0), "hf_cliff_db": pm._r(e["cliff_db"], 1), "hf_cliff_db_oct": pm._r(e["cliff_db_oct"], 0)}

    def _g_res(self):
        r = pm._resonances(self.ac, self.sr)
        if not r:
            return {}
        self.detail_["resonances"], self.detail_["hf_rings"] = r["peaks"][:12], r["rings"][:12]
        return {"resonance_count": len(r["peaks"]), "resonance_max_db": pm._r(r["max_db"], 1), "resonance_max_hz": r["peaks"][0]["hz"] if r["peaks"] else None,
                "hf_ring_count": len(r["rings"]), "hf_ring_max_db": pm._r(r["ring_max_db"], 1)}

    def _g_stereo(self):
        if self.x.shape[1] != 2:
            return {}
        m, d = pm._stereo(self.ac, self.sr)
        self.detail_.update(d)
        return m

    def _g_side_hf(self, what: str = "side"):
        import hf_defects

        m, d, _ = hf_defects.measure(self.ac, self.sr, (what,))
        self.detail_.update(d)
        return m

    def _g_shimmer(self):
        return self._g_side_hf("shimmer")

    def _g_incoherence(self):
        return self._g_side_hf("incoherence")

    def _g_trans(self):
        return pm._transients(self.ac, self.sr) if self.x.shape[0] >= self.sr else {}

    def _g_rev(self):
        if self.x.shape[0] < self.sr:
            return {}
        r = pm._release_tails(self.ac, self.sr)
        r.pop("release_points", None)
        return r

    def _g_sib(self):
        lv = self.levels
        act = pm._active(lv["all"], 40.0)
        return {"sibilance_ratio_db": pm._r(np.percentile(lv["sib"][act], 95) - np.percentile(lv["all"][act], 95), 1)} if act.any() else {}

    def _fr(self) -> Frames | None:
        if self.frames is None and self.role in pm.VOCALS:
            self.frames = Frames(self.x, self.sr)
        return self.frames if self.frames is not None and self.frames.ok else None

    def _g_voc(self):
        fr = self._fr()
        if fr is None or fr.voiced.sum() < 10:
            return {}
        lv, out = self.levels["all"], {}
        vl = float(np.median(lv[fr.voiced]))
        if fr.sib.sum() >= 5:
            out["ess_to_vowel_db"] = pm._r(np.median(lv[fr.sib]) - vl, 1)
        if fr.breaths:
            out["breath_level_db"] = pm._r(np.median([np.median(lv[a:b]) for a, b in fr.breaths]) - vl, 1)
        return out

    def _g_vocal_all(self):
        if self.role not in pm.VOCALS:
            return {}
        m, d, _ = pm._vocal(self.ac, self.sr)
        self.detail_["vocal"] = d
        return {k: m.get(k) for k in self.GROUPS["vocal_all"]}

    def _g_pitch(self):
        if self.role not in pm.VOCALS:
            return {}
        f0, _ = pm.track_f0(self.ac.mean(axis=1), self.sr)
        p = pm.pitch_stats(f0)
        return {k: p.get(k) for k in self.GROUPS["pitch"]} | {"tuning_offset_cents": tune_ref.shifted(p.get("tuning_offset_cents"), self.a4)}


class _Detail:
    """detail 的按需版：要细线和共振的列表时，先把那一组量出来。"""

    def __init__(self, probe: Probe):
        self.p = probe

    def get(self, k, default=None):
        if k in ("hf_rings", "resonances"):
            self.p.metric("hf_ring_count")
        elif k == "vocal":
            self.p.metric("breath_count")
        elif k in ("width_mid_db", "width_high_db", "stereo_kind"):
            self.p.metric("width_db")
        return self.p.detail_.get(k, default)

    def __getitem__(self, k):
        v = self.get(k)
        if v is None:
            raise KeyError(k)
        return v


def compare(b: Probe, a: Probe, names) -> dict:
    """处理前后对比，只算点到的。返回 {metrics, delta}，意思和 post_measure.compare_versions 相同。

    和那个函数的两点不同：不做整体对齐（适配器自己补偿延迟，由它们的自测保证）；辅音帧用链入口认的那一批。"""
    lb, la = b.metric("lufs_i"), a.metric("lufs_i")
    if lb is None or la is None:
        g = common.db(b.rms) - common.db(a.rms) if b.rms > 1e-7 and a.rms > 1e-7 else 0.0
    else:
        g = pm.gated_lufs(b.kp) - pm.gated_lufs(a.kp)
    m: dict = {"gain_match_db": pm._r(g, 3)}
    names = set(names)
    if "null_residual_db" in names and b.rms > 1e-7:
        m["null_residual_db"] = pm._r(max(-160.0, common.db(float(np.sqrt(np.mean((a.x * db2lin(g) - b.x) ** 2))) / b.rms, 1e-9)), 1)
    if names & {"below8k_diff_db", "above8k_change_db"} and b.psd is not None:
        f = b.psd[0]
        lo, hi = (f >= 20) & (f < 8000), (f >= 8000) & (f < 20000)
        k = 10 ** (g / 10)
        if "below8k_diff_db" in names:
            pd = pm._psd(a.x * db2lin(g) - b.x, b.sr)
            m["below8k_diff_db"] = pm._r(max(-160.0, float(pm._pdb(pd[1][lo].sum(), 1e-30) - pm._pdb(b.psd[1][lo].sum(), 1e-30))), 1)
        m["above8k_change_db"] = pm._r(float(pm._pdb(a.psd[1][hi].sum() * k, 1e-20) - pm._pdb(b.psd[1][hi].sum(), 1e-20)), 2)
    if names & {"midband_loss_db", "consonant_loss_db"} and b.x.shape[0] >= b.sr:
        fb, fa = b.levels, a.levels
        on = pm._active(fb["all"])
        if on.any():
            m["midband_loss_db"] = pm._r(float(np.median(fb["mid"][on] - fa["mid"][on])) - g)
        fr = b._fr()
        if fr is not None and fr.cons.sum() >= 5:
            m["consonant_loss_db"] = pm._r(float(np.median(fb["con"][fr.cons] - fa["con"][fr.cons])) - g)
    if "phrase_spread_change_lu" in names and b.rms > 1e-7:
        m["phrase_spread_change_lu"] = pm._r(pm.phrase_spread_change(b.kp, a.kp, pm._norm_sections(b.sections, b.x.shape[0] / b.sr)))
    if names & PAIR:
        m.update({k: v for k, v in pm.measure_pair(a.x, b.x, b.sr)["metrics"].items()})
    delta = {}
    for k in names:
        if k in Probe.WHERE:
            v0, v1 = b.metric(k), a.metric(k)
            if v0 is not None and v1 is not None:
                delta[k] = pm._r(v1 - v0 + (g if k in LEVELS else 0.0), 4)
    return {"metrics": m, "delta": delta}


# ====================================================================== 一条轨和别的轨、整曲的关系
def blank_section(s: dict) -> dict:
    return {**s, "vocal_on_s": 0.0, "vocal_to_inst_db": None, "vocals_to_inst_db": None, "vocal_masked_ratio": None}


def music_key(stems: dict):
    """人声以外全部相加，给“跟着伴奏走”的那一步当键控。没有别的轨时是 None。"""
    v = [as2d(x) for r, x in stems.items() if r not in VOICES and x is not None]
    if not v:
        return None
    y = np.zeros((max(x.shape[0] for x in v), 2))
    for x in v:
        y[: x.shape[0]] += common.ensure_stereo(x)
    return y


class Scene:
    """全部分轨摆在一起，回答“这条轨改成这样以后，和别人的关系变成多少”。口径和 post_measure.measure_mix 相同。

    stems 是 {ingest 的角色名: (n, 2)}，都要等长。主唱在不在唱的判断用原来的主唱，处理前后看的是同一些时刻。"""

    def __init__(self, stems: dict, sr: int, mix=None, sections=None, lead: str | None = None):
        self.sr, self.base = int(sr), {k: common.ensure_stereo(np.asarray(v)) for k, v in stems.items()}
        self.n = max(v.shape[0] for v in self.base.values())
        self.total = np.zeros((self.n, 2))
        for v in self.base.values():
            self.total[: v.shape[0]] += v
        self.lead = lead or next((r for r in ("lead_vocals", "vocals", "acapella") if r in self.base), None)
        self.sections = pm._norm_sections(sections, self.n / self.sr)
        self.mix = None if mix is None else common.ensure_stereo(as2d(mix))
        self._c: dict = {}
        self._lock = threading.RLock()

    def _once(self, k, fn):
        with self._lock:
            if k not in self._c:
                self._c[k] = fn()
            return self._c[k]

    def update(self, r: str, x) -> None:
        """这条轨换成新的声音。跟它有关的留存全部作废；“主唱在不在唱”照旧用原来的判断。"""
        x = common.ensure_stereo(as2d(x))
        with self._lock:
            self.on  # noqa: B018  先按现在的主唱定下来
            self.total = self.total + (x - self.stem(r) if r in self.base else x)
            self.base[r] = x
            keep = {}
            for k, v in self._c.items():
                if k == "on" or (isinstance(k, tuple) and k[0] == "kp" and isinstance(k[1], str) and k[1] != r) or (isinstance(k, tuple) and isinstance(k[1], tuple) and r in k[1]):
                    keep[k] = v
                elif k == "band_lead" and r != self.lead or k == "kp_voc" and r not in (self.lead, "backing_vocals") or k == "kick" and r not in ("drums", "bass"):
                    keep[k] = v
            self._c = keep

    def _kp(self, x):
        return pm.k_power(as2d(x), self.sr)

    def _band(self, x):
        from form_audit import band_frames
        return band_frames(x, self.sr, 0.1, *pm.MASK_HZ)

    def stem(self, r):
        v = self.base[r]
        return v if v.shape[0] == self.n else np.vstack([v, np.zeros((self.n - v.shape[0], 2), v.dtype)])

    @property
    def on(self):
        """主唱在唱的 0.1 秒格。没有主唱时全是 False。"""
        def f():
            if self.lead is None:
                return np.zeros(self._kp(self.total).shape[0], dtype=bool)
            ll = pm._lk(self.kp_of(self.lead))
            ok = ll > -60
            return ok & (ll > np.percentile(ll[ok], 95) - pm.VOCAL_ON_LU) if ok.any() else ok
        return self._once("on", f)

    def kp_of(self, r):
        return self._once(("kp", r), lambda: self._kp(self.stem(r)))

    def lufs_total(self):
        return self._once("lufs_total", lambda: pm.gated_lufs(self._kp(self.total)))

    def _rest(self, excl: tuple, changed: dict) -> np.ndarray:
        """除了 excl 以外全部相加，changed 里的轨用新的。"""
        y = self.total.copy()
        for r in excl:
            y -= self.stem(r)
        for r, x in changed.items():
            if r not in excl:
                y += x - self.stem(r)
        return y

    def _part(self, tag: str, excl: tuple, changed: dict, fn):
        """changed 没碰到这一部分时用留着的结果。"""
        hit = {r: x for r, x in changed.items() if r not in excl}
        if not hit:
            return self._once((tag, excl), lambda: fn(self._rest(excl, {})))
        return fn(self._rest(excl, hit))

    def metrics(self, names, changed: dict | None = None, role: str | None = None) -> dict:
        """changed 是 {角色: 处理后的 x}；role 是问的哪条轨（stem_rel_lu、mix_corr 用）。"""
        names, changed = set(names) & RELATION, {k: common.ensure_stereo(as2d(v)) for k, v in (changed or {}).items()}
        out: dict = {}
        L, B = self.lead, "backing_vocals"
        now = lambda r: changed[r] if r in changed else self.stem(r)  # noqa: E731
        kpn = lambda r: self._kp(changed[r]) if r in changed else self.kp_of(r)  # noqa: E731
        if L and len(self.base) > 1 and names & {"vocal_to_inst_db", "vocals_to_inst_db", "vocal_masked_ratio", "vocal_presence_margin_db", "bgv_to_lead_db", "_sections"}:
            on = self.on
            if on.sum() >= 4:
                if "vocal_to_inst_db" in names:
                    kr = self._part("kp", (L,), changed, self._kp)
                    out["vocal_to_inst_db"] = pm._r(float(pm._pdb(kpn(L)[on].mean()) - pm._pdb(kr[on].mean())))
                if "vocals_to_inst_db" in names and B in self.base and len(self.base) > 2:
                    kv = self._kp(now(L) + now(B)) if L in changed or B in changed else self._once("kp_voc", lambda: self._kp(self.stem(L) + self.stem(B)))
                    ki = self._part("kp", (L, B), changed, self._kp)
                    out["vocals_to_inst_db"] = pm._r(float(pm._pdb(kv[on].mean()) - pm._pdb(ki[on].mean())))
                if names & {"vocal_masked_ratio", "vocal_presence_margin_db"}:
                    d, o = self._margin(changed)
                    out["vocal_masked_ratio"], out["vocal_presence_margin_db"] = pm._r(float((d[o] < pm.MASK_MARGIN_DB).mean()), 3), pm._r(np.median(d[o]), 1)
                if "bgv_to_lead_db" in names and B in self.base and L != B:
                    lb = pm._lk(self.kp_of(B))
                    okb = lb > -60
                    if okb.any():
                        o2 = okb & (lb > np.percentile(lb[okb], 95) - pm.VOCAL_ON_LU) & on
                        if o2.sum() >= 10:
                            out["bgv_to_lead_db"] = pm._r(float(pm._pdb(kpn(B)[o2].mean()) - pm._pdb(kpn(L)[o2].mean())))
        if "stem_rel_lu" in names and role in self.base:
            a = pm.gated_lufs(kpn(role))
            t = pm.gated_lufs(self._kp(self._rest((), changed))) if changed else self.lufs_total()
            out["stem_rel_lu"] = pm._r(a - t) if a is not None and t is not None else None
        if names & {"kick_masked_ratio", "bass_duck_db", "kick_bass_env_corr"} and {"drums", "bass"} <= set(self.base):
            mono = lambda r: now(r).mean(axis=1, dtype=np.float64)  # noqa: E731
            r = pm._kick_bass(mono("drums"), mono("bass"), self.sr) if changed else self._once("kick", lambda: pm._kick_bass(mono("drums"), mono("bass"), self.sr))
            out.update({k: r.get(k) for k in ("kick_masked_ratio", "bass_duck_db", "kick_bass_env_corr")})
        if "low_pair_sum_gain_db" in names:
            v = self._low_pair(now, role)
            if v is not None:
                out["low_pair_sum_gain_db"] = v
        if names & {"mix_corr", "mix_lag_ms"} and self.mix is not None and role in self.base:
            k = min(self.n, self.mix.shape[0])
            xc = pm._xcorr(now(role)[:k].mean(axis=1, dtype=np.float64), self.mix[:k].mean(axis=1), self.sr, 40.0)
            if xc:
                out["mix_corr"], out["mix_lag_ms"] = pm._r(xc[1], 3), pm._r(xc[0] / self.sr * 1000, 3) if abs(xc[1]) >= 0.1 else None
        return {k: v for k, v in out.items() if k in names}

    def _low_pair(self, now, role: str | None):
        """低频里互相抵消得最厉害的一对，相加比相减响多少。问的是某条轨时只看有它的那几对：翻它的极性改得动的就是这些。"""
        R = [role, *(r for r in self.base if r != role)] if role in self.base else list(self.base)
        if len(R) < 2 or self.n < 4096 * 8:
            return None
        f, C, _, _ = pm._cross_spectra([now(r).mean(axis=1, dtype=np.float64) for r in R], self.sr, 4096)
        c = np.real(C[(f >= pm.LOW_PAIR_HZ[0]) & (f < pm.LOW_PAIR_HZ[1])].sum(axis=0))
        p, lo = np.diag(c), max(np.diag(c).max() * 10 ** -2.5, pm.EPS)
        v = [float(pm._pdb(p[i] + p[j] + 2 * c[i, j]) - pm._pdb(p[i] + p[j] - 2 * c[i, j]))
             for i in range(1 if role in self.base else len(R)) for j in range(i + 1, len(R)) if min(p[i], p[j]) > lo]
        return pm._r(max(-60.0, min(60.0, min(v)))) if v else None

    def _margin(self, changed: dict):
        L = self.lead
        va = self._band(changed[L]) if L in changed else self._once("band_lead", lambda: self._band(self.stem(L)))
        ia = self._part("band", (L,), changed, self._band)
        q = min(self.on.size, va.size, ia.size)
        return pm._pdb(va[:q], 1e-12) - pm._pdb(ia[:q], 1e-12), self.on[:q]

    def by_section(self, changed: dict | None = None) -> list[dict]:
        """每一段的主唱对伴奏、主唱加和声对伴奏（dB）和被盖住的时间占比。没有主唱、只有一条轨时段落照给，这几个数是 None。"""
        changed = {k: common.ensure_stereo(as2d(v)) for k, v in (changed or {}).items()}
        L, out = self.lead, []
        if not L or len(self.base) < 2 or self.on.sum() < 4:
            return [blank_section(s) for s in self.sections]
        kl = self._kp(changed[L]) if L in changed else self.kp_of(L)
        kr = self._part("kp", (L,), changed, self._kp)
        d, o = self._margin(changed)
        B, kv, ki = "backing_vocals", None, None
        if B in self.base and len(self.base) > 2:
            now = lambda r: changed[r] if r in changed else self.stem(r)  # noqa: E731
            kv = self._kp(now(L) + now(B)) if L in changed or B in changed else self._once("kp_voc", lambda: self._kp(self.stem(L) + self.stem(B)))
            ki = self._part("kp", (L, B), changed, self._kp)
        for s in self.sections:
            w = np.zeros(self.on.size, dtype=bool)
            w[int(s["start_s"] * 10): int(s["end_s"] * 10)] = True
            w &= self.on
            row = {**blank_section(s), "vocal_on_s": pm._r(float(w.sum()) * 0.1, 1)}
            if w.sum() >= 10:
                row["vocal_to_inst_db"] = pm._r(float(pm._pdb(kl[w].mean()) - pm._pdb(kr[w].mean())))
                if kv is not None:
                    row["vocals_to_inst_db"] = pm._r(float(pm._pdb(kv[w].mean()) - pm._pdb(ki[w].mean())))
                row["vocal_masked_ratio"] = pm._r(float((d[w[: d.size]] < pm.MASK_MARGIN_DB).mean()), 3)
            out.append(row)
        return out


# ====================================================================== 引擎
class LazyMetrics:
    """给 post_atoms.resolve 用的指标表：先看定死的数，再向 Probe 要，最后问轨间关系。"""

    def __init__(self, probe: Probe, extra: dict | None = None, relation=None):
        self.p, self.extra, self.rel = probe, dict(extra or {}), relation

    def get(self, name, default=None):
        if name in RELATION and self.rel is not None:
            if name not in self.extra or self.extra[name] is None:
                self.extra.update(self.rel([name]))
            v = self.extra.get(name)
        elif name in self.extra:
            v = self.extra[name]
        else:
            v = self.p.metric(name)
        return default if v is None else v


def flat_metrics(role: str, probe: Probe, *, mix=None, source=None, sections=None, extra=None, relation=None, detail=None, context=None) -> dict:
    """拼一份 post_atoms 认得的“摊平的测量结果”，里面的数按需才算。"""
    d = _Detail(probe)
    probe.detail_.update(detail or {})
    return {"_flat": True, "role": role, "track": role, "m": LazyMetrics(probe, extra, relation), "mix": mix if mix is not None else {}, "source": source or {},
            "sections": sections or [], "detail": d, "context": dict(context or {}), "silent": False}


def _names(atom: dict) -> list[str]:
    v = atom["verify"]
    return [c["metric"] for c in [v, *(v.get("also") or [])] if isinstance(c, dict) and c.get("metric")]


def _num_info(info: dict) -> dict:
    out = {}
    for k, v in (info or {}).items():
        if k in ("params", "param_notes"):
            continue
        if isinstance(v, bool) or v is None or isinstance(v, str):
            out[k] = v
        elif isinstance(v, (int, float, np.integer, np.floating)):
            out[k] = float(f"{float(v):.5g}")
        elif isinstance(v, (list, tuple)) and len(v) <= 12 and all(isinstance(i, (int, float, str)) for i in v):
            out[k] = list(v)
    return out


def undo_steps(records: list[dict]) -> list[dict]:
    """留在输出里的那几步，写成 fx_registry.apply_chain 认的链。"""
    return [{"fx": r["fx"], "params": r["params"], "atom": r["atom"]} for r in records if r["status"] in ("run", "halved")]


def run_chain(x, sr: int, steps: list[dict], *, role: str, family: str, flat: dict | None = None, keys: dict | None = None, context: dict | None = None,
              relation=None, frames: Frames | None = None, raw: dict | None = None, f0=None, sections=None, want=(), log=None) -> dict:
    """一步一步跑一条链。每一步：跑 → 量要验收的几项 → post_atoms.verify → 没过就退回。

    steps    post_atoms.resolve 的结果（或从计划里读回来的同样的东西）
    flat     flat_metrics 的结果，给“跑到这里再量”的步骤用
    keys     侧链键控：{lead_vocals: x, drums: x, …}
    relation 函数 (指标名列表, 现在的 x) → {指标: 数}；没有就是缺数
    raw      {原子 id: 链里那一步的原文}，重新判断时要用链里改过的条件和参数
    want     点名要做的：重新判断时也算点名（步骤里写了 named: true 的一样）
    返回 {y, steps, reverted, probe_in, probe_out}。退回的步骤不留在 y 里；没有一步留下时 y 就是 x 本身。"""
    lib = pa.load_library()
    say = log or (lambda s: None)
    x0 = as2d(x)
    # 各步用同一批人声帧比
    if frames is None and role in ROLES + ("vocal_bus",):
        frames = Frames(x0, sr)
    measure_role = "lead_vocals" if role in ("rap_vocal", "vocal_bus") else role
    pin = flat["m"].p if flat is not None and isinstance(flat.get("m"), LazyMetrics) else Probe(x0, sr, measure_role, frames)
    pin.frames, pin.sections = pin.frames or frames, sections
    cur, pcur = x0, pin
    work_db = 0.0          # 现在比原来多出来的“工作电平”增益；算轨间关系时要扣掉
    out: list[dict] = []
    whole_reverted = False
    fxctx = {"bpm": (context or {}).get("bpm"), "sections": sections, "role": role, "f0": f0, "reference": (context or {}).get("reference")}
    fxctx["notes"] = (context or {}).get("notes")  # 扒带结果的路径，去哨音用

    def rel_now(names, y, gain):
        if relation is None:
            return {}
        return relation(names, y if abs(gain) < 1e-9 else y * db2lin(-gain))

    fxctx["tune_plan"] = (context or {}).get("tune_plan")  # 修音的计划，pitch_correct 用
    for st in steps:
        t0 = time.perf_counter()
        atom = lib["atoms"].get(st["atom"])
        if atom is None:
            raise VocalError(f"没有这条后期原子: {st['atom']}")
        rec = {"atom": atom["id"], "name": atom["name"], "fx": None if atom["adapter"] == "none" else atom["adapter"], "status": st["status"], "reason": st.get("reason", ""),
               "params": copy.deepcopy(st.get("params") or {}), "key_from": st.get("key_from"), "notes": list(st.get("notes") or [])}
        out.append(rec)
        if st["status"] == "recheck":
            def rel(names, _y=cur, _g=work_db):
                return rel_now(names, _y, _g)
            now = flat_metrics(role, pcur, mix=(flat or {}).get("mix"), source=(flat or {}).get("source"), sections=(flat or {}).get("sections"), relation=rel)
            try:
                st = pa.resolve([dict((raw or {}).get(atom["id"]) or {"atom": atom["id"], **({"preset": st["preset"]} if st.get("preset") else {})})], now, family, context=context,
                                want={atom["id"]} if st.get("named") or atom["id"] in want else ())[0]
            except pa.PostAtomError as e:
                rec.update(status="error", reason=f"重新判断时出错: {e}")
                continue
            rec.update(status=st["status"], reason="跑到这里重新量：" + st["reason"], params=copy.deepcopy(st["params"]), notes=list(st["notes"]))
        if st["status"] != "run":
            if st["status"] == "manual":
                rec["tool"] = atom.get("tool")
            continue
        key = st.get("key_from") or atom.get("key_from")
        ctx = {k: v for k, v in fxctx.items() if v is not None}
        if key:
            sc = {"dry": cur}.get(key) if key == "dry" else (keys or {}).get(key)
            if sc is None:
                rec.update(status="skip", reason=f"触发了，但没有 {key} 这条键控轨")
                continue
            ctx["sidechain"] = sc
        need = _names(atom)
        chain_basis = any(c.get("basis") == "chain" for c in [atom["verify"], *(atom["verify"].get("also") or [])])
        relset = [n for n in need if n in RELATION]
        before = {n: pcur.metric(n) for n in need if n in Probe.WHERE}
        before.update(rel_now(relset, cur, work_db) if relset else {})
        step, tries = dict(st, atom=atom["id"], family=family), 0
        if pin.a4 != tune_ref.A440 and atom["adapter"] == "pitch_correct" and step["params"].get("a4_hz") in (None, tune_ref.A440):  # 对着这首歌的标准音修；计划里自己写了别的数就听它的
            step["params"] = {**step["params"], "a4_hz": pin.a4}
        while True:
            tries += 1
            try:
                y, info = fx_base.run(fx_registry.get(atom["adapter"]), cur, sr, step["params"], ctx)
            except (ValueError, RuntimeError, KeyError) as e:
                rec.update(status="error", reason=f"{atom['adapter']} 没跑成: {e}")
                break
            gain = work_db
            if atom["adapter"] == "lufs_gain":
                gain = 0.0 if atom["id"] == "PRE.gain.restore-level" else work_db + float(info.get("gain_db") or 0.0)
            pnew = Probe(y, sr, measure_role, frames, sections=sections, a4=pin.a4)
            after = {n: pnew.metric(n) for n in need if n in Probe.WHERE}
            after.update(rel_now(relset, y, gain) if relset else {})
            cmp_ = compare(pcur, pnew, [n for n in need if n not in RELATION])
            cc = compare(pin, pnew, ["gain_match_db"]) if chain_basis else None
            res = pa.verify(step, before, after, cmp_, info, family, chain_compare=cc)
            if res["passed"] is None and atom["id"].startswith(("PRE.polarity.", "PRE.time.")):
                # 翻极性、挪时间没有数证明是对的就不留：猜错了比不做糟
                res.update(passed=False, action="revert", why=f"验收要的数量不出来，不留（{res['why']}）")
            rec.update(params=copy.deepcopy(step["params"]), info=_num_info(info), before=before, after=after,
                       delta={k: v for k, v in cmp_["delta"].items() if k in need}, compare={k: v for k, v in cmp_["metrics"].items() if k in need or k == "gain_match_db"},
                       checks=[c["why"] for c in res["checks"]], verdict=res["why"], passed=res["passed"])
            if res["passed"] is not False:
                rec["status"] = "noop" if res.get("noop") else "halved" if step.get("halved") else "run"
                if res["passed"] is None:
                    rec["notes"].append("这一步没法用数验收：" + (res["why"] or "缺数"))
                if not res.get("noop"):
                    cur, pcur, work_db = y, pnew, gain
                break
            if res.get("revert_to") == "chain":
                rec["status"], whole_reverted = "chain-reverted", True
                break
            if res["action"] == "halve" and tries == 1:
                rec["first_try"] = {"params": rec["params"], "why": res["why"]}
                step = pa.halve(step)
                continue
            rec["status"] = "reverted" if res["action"] == "revert" else "bypassed"
            rec["reason_back"] = res["why"]
            break
        if atom["id"] == "VOC.tune.global-offset" and fxctx["tune_plan"]:
            if rec["status"] == "run":
                semis = float(rec["params"]["semitones"])
                tn.shift_plan(fxctx["tune_plan"], semis)
                if fxctx["f0"] is not None:  # 混音里不给基频，由要用的那一步自己量
                    fxctx["f0"] = (fxctx["f0"][0], fxctx["f0"][1] * 2.0 ** (semis / 12.0), fxctx["f0"][2])
            elif (context or {}).get("tune_replan"):
                context["tune_replan"]()
        rec["seconds"] = round(time.perf_counter() - t0, 2)
        if whole_reverted:
            break
    if whole_reverted:
        for r in out:
            if r["status"] in ("run", "halved"):
                r["status"] = "chain-reverted"
        cur, pcur = x0, pin
        say(f"{role}: 还原电平没过，整条链退回原来的声音")
    elif not any(r["status"] in ("run", "halved") for r in out):
        cur, pcur = x0, pin
    else:
        left = {r["atom"] for r in out if r["status"] in ("run", "halved")}
        if left <= {"PRE.gain.work-level", "PRE.gain.restore-level"}:   # 中间的步骤都退回了：两次改电平没有意义，直接用原来的
            for r in out:
                if r["status"] in ("run", "halved"):
                    r["status"], r["reason"] = "skip", "中间的步骤都没留下，不改电平"
            cur, pcur = x0, pin
    return {"y": cur, "steps": out, "reverted": whole_reverted, "probe_in": pin, "probe_out": pcur, "changed": cur is not x0}


# ====================================================================== 返回：混响、延迟
def source_metrics(probe: Probe, extra: dict | None = None):
    return LazyMetrics(probe, extra)


# 多一个 skip_ids：点名跳过的原子，返回里也不做
def run_return(name: str, send: np.ndarray, sr: int, *, family: str, source, mix, key_lead=None, context: dict | None = None, preset_chain: dict | None = None, skip_ids=()) -> dict:
    """一条返回：把送进来的声音过一遍它的链，只出湿声。混响或延迟那一步没过验收，就整条不要（返回里不能混进干声）。"""
    lib = pa.load_library()
    ch = preset_chain or pa.load_chain(name, family)
    p = Probe(send, sr, "fx")
    flat = flat_metrics("returns", p, mix=mix, source=source)
    ctx = {k: v for k, v in (context or {}).items() if v is not None}
    try:
        steps = pa.resolve(ch, flat, family, context=ctx, skip_ids=skip_ids)
    except pa.PostAtomError as e:
        return {"y": None, "steps": [], "why": str(e)}
    space = pa.space_atoms(ch, lib)  # 和 return_skipped 用同一个认法
    r = run_chain(send, sr, steps, role="returns", family=family, flat=flat, keys={"lead_vocals": key_lead, "dry": send}, context=ctx, raw={s["atom"]: s for s in ch["steps"]})
    ok = [s for s in r["steps"] if s["atom"] in space and s["status"] in ("run", "halved")]
    if space and not ok:
        bad = [s for s in r["steps"] if s["atom"] in space]
        return {"y": None, "steps": r["steps"], "why": f"{bad[0]['name']}没有留下：{bad[0].get('reason_back') or bad[0]['reason']}" if bad else "链里没有空间效果"}
    return {"y": r["y"], "steps": r["steps"], "why": ""}


# ====================================================================== 修音的报告
def parse_key(text) -> tuple[str, str] | None:
    """“A minor”“Am”“C# major” → (主音, 音阶名)。认不出来给 None。"""
    from fx_space import KEYS, SCALES

    s = str(text or "").strip().replace("♯", "#").replace("♭", "b")
    m = re.fullmatch(r"([A-Ga-g][#b]?)\s*[-_ ]?\s*(.*)", s)
    if not m:
        return None
    k, mode = m.group(1)[0].upper() + m.group(1)[1:], m.group(2).strip().lower().replace(" ", "_")
    mode = {"": "major", "m": "minor", "min": "minor", "maj": "major", "minor": "minor", "major": "major", "大调": "major", "小调": "minor", "natural_minor": "minor"}.get(mode, mode)
    return (k, mode) if k in KEYS and mode in SCALES else None


def project_key(project: Path | None, seconds: float | None = None) -> tuple[tuple[str, str] | None, str]:
    """调从哪来：project.json、方案、输入卡（form_audit.declared_info）。都没写就再看 chords.json：估出来的调不用来修音，只写出来提醒。
    seconds 是这首歌多长；时长对不上的 chords.json 是参考曲或别的 take 的，不看。"""
    if project is None:
        return None, "没给调"
    try:
        from form_audit import declared_info
        d = declared_info(project)
        k = parse_key(d.get("key"))
        if k:
            return k, str(d.get("key_source"))
    except Exception:  # noqa: BLE001  读不到就接着找
        pass
    other = ""
    for f in sorted(project.rglob("chords.json")):
        d = common.read_json(f, {}) or {}
        k = parse_key(d["key"].get("name") if isinstance(d.get("key"), dict) else d.get("key"))
        if k and seconds is not None and abs(float(d.get("duration_s") or -99) - seconds) > 1.0:
            other = "（项目里有 chords.json，时长和这首对不上，没有看）"
        elif k:
            k = " ".join(k)
            return None, f'project.json 和方案都没写调；和弦识别估的调是 {k}（{f.relative_to(project).as_posix()}），没有用来修音，核对过再写 --key "{k}"'
    return None, "project.json 和方案都没写调" + (other or "；跑 `sp.py chords` 能得到一个提示，核对过再写 --key")


def pitch_table(x, sr: int, key: str, scale: str, cfg: dict | None = None, f0=None, a4_hz: float = tune_ref.A440) -> dict:
    """音准的分布：每个音中段离最近调内音多少音分。"""
    from fx_space import pitch_curve, track_f0

    t, f, conf = f0 if f0 is not None else track_f0(as2d(x), sr)
    _, notes = pitch_curve(t, np.where(conf >= 0.75, f, np.nan), key, scale, a4_hz=a4_hz)
    hop = t[1] - t[0] if len(t) > 1 else 0.005
    rows = [n for n in notes if n["state"] != "太短" and (n["end"] - n["start"]) * hop >= 0.1]
    if not rows:
        return {"notes": 0}
    sg = -np.array([n["offset_cents"] for n in rows])          # pitch_curve 给的是要改多少；这里写成偏了多少，偏高为正
    off = np.abs(sg)
    lim = val(cfg or defaults(), "tune_report", "off_cents")
    p10, _ = pm.track_f0(as2d(x).mean(axis=1), sr)
    ps = pm.pitch_stats(p10)
    return {"notes": len(rows), "median_cents": pm._r(np.median(off), 1), "p90_cents": pm._r(np.percentile(off, 90), 1), "over_limit_cents": lim,
            "over_limit_share": pm._r(float((off > lim).mean()), 3), "over_50_share": pm._r(float((off > 50).mean()), 3),
            "signed_median_cents": pm._r(np.median(sg), 1), "same_side_share": pm._r(float(max((sg > 0).mean(), (sg < 0).mean())), 3),
            "vibrato_depth_cents": ps.get("vibrato_depth_cents"), "vibrato_ratio": ps.get("vibrato_ratio")}


# ====================================================================== 用主唱合成一条和声
def make_harmony(x, sr: int, kind: str, key: str, scale: str, spans: list[tuple[float, float]], cfg: dict | None = None, f0=None, a4_hz: float = tune_ref.A440) -> tuple[np.ndarray, dict]:
    """按调内音级给主唱配一条和声：每个音先找到它最近的调内音，再往上或往下走两级、四级，算出要移几个半音。

    变调用 TD-PSOLA，共振峰不动。做成左右两份，各自错开时间和几音分；清音压低，免得齿音叠双。spans 之外是静音。
    返回 ((n, 2) 的和声, 说明)。它是从这条主唱算出来的，不是另一个人唱的。"""
    import fx_space as fs

    c = (cfg or defaults())["harmony"]
    if kind not in c["steps"]:
        raise VocalError(f"和声只有 {'、'.join(c['steps'])}")
    x = as2d(x)
    m = x.mean(axis=1, keepdims=True)
    t, f, conf = f0 if f0 is not None else fs.track_f0(x, sr)
    f = np.where(conf >= 0.75, f, np.nan)
    hop = t[1] - t[0] if len(t) > 1 else 0.005
    _, notes = fs.pitch_curve(t, f, key, scale, a4_hz=a4_hz)  # a4_hz：和声也要和伴奏对得上
    pcs = {(fs.KEYS[key] + s) % 12 for s in fs.SCALES[scale]}
    allowed = [n for n in range(128) if n % 12 in pcs]
    k, lim = int(c["steps"][kind]), float(val(c, "max_ratio_semitones"))
    semi, made, over = np.zeros(len(t)), 0, 0
    for n in notes:
        j = allowed.index(int(round(n["target"])))
        if not 0 <= j + k < len(allowed):
            continue
        d = allowed[j + k] - allowed[j]
        if abs(d) > lim:
            over += 1
            continue
        semi[n["start"]: n["end"]] = d + n["offset_cents"] / 100.0      # 顺手把这个音拉到准的地方，和声要准
        made += 1
    voiced = np.isfinite(f)
    if not made:
        raise VocalError("这条人声里没有可用的音，做不出和声")
    # 换音处 25 ms 平滑；颤音收一点
    s = ndimage.gaussian_filter1d(semi, 0.025 / hop / 2.0)
    cents = np.where(voiced, 69 + 12 * np.log2(np.where(voiced, f, 440.0) / 440.0), 0.0)
    for a, b in pm_runs(voiced):
        if (b - a) * hop > 0.2:
            slow = fs._gauss_in(cents[a:b], 0.080 / hop)
            s[a:b] -= (1.0 - float(val(c, "keep_vibrato"))) * (cents[a:b] - slow)
    marks = fs._pitch_marks(m[:, 0], sr, t, f)
    gate = np.zeros(x.shape[0])
    for a, b in spans:
        gate[int(a * sr): int(b * sr)] = 1.0
    ramp = int(0.03 * sr) | 1
    gate = ndimage.uniform_filter1d(gate, ramp)
    un = ndimage.uniform_filter1d(np.interp(np.arange(x.shape[0]) / sr, t, np.where(voiced, 1.0, 0.0)), int(0.01 * sr) | 1)
    un = db2lin(float(val(c, "unvoiced_db"))) * (1 - un) + un
    out = np.zeros((x.shape[0], 2))
    for v in c["voices"]:
        y, _ = fs._psola(m, sr, marks, lambda p, _c=v["cents"]: 2.0 ** ((np.interp(p / sr, t, s) + _c / 100.0) / 12.0))
        y = y[:, 0] * un
        d = int(round(v["delay_ms"] * sr / 1000))
        y = np.concatenate([np.zeros(d), y[: y.size - d]]) if d else y
        th = (v["pan"] + 1) * math.pi / 4
        out[:, 0] += y * math.cos(th)
        out[:, 1] += y * math.sin(th)
    out, _ = fx_base.run(fx_registry.get("hpf"), out, sr, {"freq_hz": float(val(c, "hpf_hz"))}, {})
    ref, now = pm.lufs_i(x * gate[:, None], sr), pm.lufs_i(out * gate[:, None], sr)
    g = (ref + float(val(c, "level_db")) - now) if ref is not None and now is not None else float(val(c, "level_db"))
    out *= (gate * db2lin(g))[:, None]
    return out, {"kind": kind, "synthetic": True, "note": "这条和声是用主唱移调合成的，不是另外唱的", "key": key, "scale": scale, "notes_shifted": made, "notes_skipped_too_far": over,
                 "level_vs_lead_db": float(val(c, "level_db")), "gain_db": pm._r(g), "spans_s": [[round(a, 2), round(b, 2)] for a, b in spans], "voices": c["voices"], **({"a4_hz": a4_hz} if a4_hz != tune_ref.A440 else {})}


def pm_runs(mask):
    a, b = pm._runs(mask)
    return list(zip(a.tolist(), b.tolist()))


def pick_sections(sections: list[dict], text: str) -> list[tuple[float, float]]:
    """按名字挑段落：chorus、副歌、verse…；写 all 就是全曲。"""
    if text.strip().lower() in ("all", "全曲"):
        return [(0.0, 1e9)]
    from form_audit import is_pre, section_kind

    alias = {"bridge": ("bridge", "桥"), "outro": ("outro", "尾"), "副歌": ("chorus",), "主歌": ("verse",)}
    words = [w for t in re.split(r"[,，、]", text) if t.strip() for w in alias.get(t.strip().lower(), (t.strip().lower(),))]
    out = []
    for s in sections:
        n, kind = s["name"].lower(), section_kind(s["name"])
        if any(w == kind or w in n and (is_pre(w) or not is_pre(n)) for w in words):
            out.append((s["start_s"], s["end_s"]))
    return out


# ====================================================================== 音量包络
def ride_envelope(x, sr: int, chain: dict, frames: Frames | None, tol_db: float = 0.25, sections=None, keys: dict | None = None) -> dict:
    """把骑行那几步的推子动作画成包络（session_fx 的 envelopes 格式），再列出每一句的响度和推了多少。

    适配器不返回曲线，这里用同样的参数、同样的段落和键控对骑行之前的声音再算一遍（vocal_ride_curve 是同一个函数）。"""
    from fx_core import vocal_ride_curve
    from session_fx import thin

    x = as2d(x)
    grid = np.arange(0.005, x.shape[0] / sr, 0.01)
    total, used = np.zeros(grid.size), []
    y = x
    for r in chain["steps"]:
        if r["status"] not in ("run", "halved"):
            continue
        ctx = {k: v for k, v in (("sidechain", (keys or {}).get(r.get("key_from"))), ("sections", sections)) if v is not None}
        if r["fx"] == "vocal_rider":
            p = {k: v for k, v in r["params"].items() if k in fx_registry.get("vocal_rider").params}
            t, g, _ = vocal_ride_curve(y, sr, ctx.get("sidechain"), sections=sections, **p)
            total += np.interp(grid, t, g)
            used.append(r["atom"])
        if r["fx"] in ("vocal_rider", "lufs_gain", "gain"):
            y, _ = fx_base.run(fx_registry.get(r["fx"]), y, sr, r["params"], ctx)
    pts = [{"t": round(t, 3), "db": round(v, 2), "shape": "linear"} for t, v in thin(grid, total, tol_db)] if used else []
    phrases = []
    if frames is not None and frames.ok:
        for a, b in frames.phrases:
            s, e = a * frames.hop, min(b * frames.hop, x.shape[0] / sr)
            seg = (grid >= s) & (grid < e)
            phrases.append({"start_s": round(s, 2), "end_s": round(e, 2), "lufs": pm._r(pm.lufs_i(x[int(s * sr): int(e * sr)], sr), 1),
                            "ride_db": pm._r(float(np.mean(total[seg])) if seg.any() else 0.0)})
    return {"points": pts, "from_steps": used, "phrases": phrases}


# ====================================================================== 命令
def step_rows(steps: list[dict]) -> list[str]:
    """报告里每一步一行。"""
    out = []
    for s in steps:
        if s["status"] == "skip":
            continue
        num = "；".join(s.get("checks") or []) or ("" if s["atom"].startswith("PLAN.") else s.get("reason", ""))
        p = "，".join(f"{k}={v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else f"{k}={v}" for k, v in (s.get("params") or {}).items() if not isinstance(v, (list, dict)))
        out.append(f"| {ZH.get(s['status'], s['status'])} | {s['name']} `{s['atom']}` | {s.get('reason', '')} | {num} | {p} |".replace("\n", " "))
    return out


def advice(role: str, m, steps: list[dict]) -> list[str]:
    """去串音、去混响：只在量到需要、而且本机环境和模型都在的时候，给出命令。"""
    from studio_tools import post_model_ready, sep_model_ready, tool  # 去混响改用 sp.py vocal-models

    out = []
    bleed, wet = m.get("bleed_db"), m.get("reverb_level_db")
    if bleed is not None and bleed > -6:
        ready = tool("sep_python") and sep_model_ready("vocals")[0]
        out.append(f"这条轨里别的声音占 {bleed:g} dB（线是 −6）。" + ("可以再分一次：sp.py separate <这条轨> --mode vocals --out <目录>，听过再决定用不用。" if ready
                   else "本机没有分离环境或模型，没有可跑的命令；不自动下载。"))
    if wet is not None and wet > -6:
        out.append(f"人声自带混响 {wet:g} dB（线是 −6）。" + ("可以试：sp.py vocal-models dereverb <这条轨>，听过再决定用不用。" if post_model_ready("dereverb")[0]
                   else "去混响的模型没装；链里的轻度去混响（REP.room.light）已经按量到的数判过，见步骤表。"))
    return out


def load_vocal(target: str, role: str, music: str | None) -> dict:
    """读输入。项目：分轨和整曲都读，好量主唱和伴奏的关系；单个文件：只有它自己，外加可选的 --music。"""
    p = Path(target)
    track = "lead_vocals" if role == "rap_vocal" else role
    if p.is_file():
        x, sr = common.read_audio(p)
        stems = {track: x}
        if music:
            y, s2 = common.read_audio(Path(music))
            if s2 != sr:
                raise VocalError(f"伴奏是 {s2} Hz，人声是 {sr} Hz：不重采样")
            n = max(len(x), len(y))
            stems = {track: _pad(common.ensure_stereo(x), n), "instrumental": _pad(common.ensure_stereo(y), n)}
        return {"project": None, "path": p, "x": as2d(x), "sr": sr, "stems": stems if music else None, "mix": None, "sections": [], "bpm": None, "family": None, "name": p.stem, "track": track}
    if music:
        raise VocalError("--music 只给单个文件用；项目里的伴奏从分轨来")
    project = common.resolve_project(target)
    tracks, inputs, notes = pm.load_parts(project / "05_stems")
    if track not in tracks:
        raise VocalError(f"05_stems 里没有 {track}（有的是 {'、'.join(tracks) or '空'}）")
    sr = tracks[track][1]
    if any(r != sr for _, r in tracks.values()):
        raise VocalError("分轨采样率不一致：不重采样，先确认来源")
    from form_audit import declared_info, load_sections

    n = max(v.shape[0] for v, _ in tracks.values())
    pj = common.read_json(project / "project.json", {}) or {}

    def take():
        from stems_build import _resolve_ref_take

        f = _resolve_ref_take(project, pj.get("selected_take") or pj.get("last_take"))
        try:
            y, r = common.read_audio(Path(f)) if f else (None, sr)
        except (OSError, RuntimeError, ValueError):  # 读不了就当没有整曲
            return None
        return None if y is None or r != sr else common.ensure_stereo(y)

    secs, _, _ = load_sections(project, None, n / sr)
    return {"project": project, "path": Path(next(i["path"] for i in inputs if i["role"] == track)), "x": as2d(tracks[track][0]), "sr": sr,
            "stems": {k: _pad(common.ensure_stereo(v), n) for k, (v, _) in tracks.items()}, "mix": None, "sections": secs, "bpm": declared_info(project)["bpm"],
            "family": pm.family_for(pj.get("genre_template")), "name": track, "track": track, "notes": notes, "take": take}


def _pad(x: np.ndarray, n: int) -> np.ndarray:
    return x if x.shape[0] == n else np.vstack([x, np.zeros((n - x.shape[0], x.shape[1]), x.dtype)])


def process(inp: dict, role: str, *, family: str, tune: str = "off", key: tuple | None = None, key_from: str = "", level_db: float = 0.0, want=(), skip=(),
            harmony: str | None = None, harmony_sections: str = "chorus", dry_run: bool = False, log=None, notes_table: list[dict] | None = None, table_name: str = "表",
            melody: Path | None = None, tune_vote: bool = False) -> dict:
    """跑一条人声。返回 {dry, reverb, delay, harmony, envelope, report…}（数组），不写文件。"""
    from fx_space import track_f0

    say, cfg, lib = log or (lambda s: None), defaults(), pa.load_library()
    harmony_key, other = key, []
    if notes_table:
        tt.clash(notes_table, want, skip, table_name)
        if key and key_from == "命令行":
            other = tt.other_key(notes_table, key, table_name)
        else:
            harmony_key = notes_table[0]["key"]
        key, key_from = notes_table[0]["key"], "逐音表"
    x, sr, track = inp["x"], inp["sr"], inp["track"]
    source = {"seconds": x.shape[0] / sr, "sha256": common.sha256_file(inp["path"]) if inp.get("path") and (notes_table or tune != "off") else None}
    if notes_table:
        tt.same_voice(notes_table, source, table_name)
    moved = notes_table[0]["shift_cents"] if notes_table else None
    if x.shape[0] < sr or not np.any(np.abs(x) > 1e-5):
        raise VocalError("这条人声不到 1 秒，或者是静音")
    t0 = time.perf_counter()
    say("量这条人声 …")
    many = bool(inp["stems"]) and len(inp["stems"]) > 1
    with ThreadPoolExecutor(3) as ex:
        a, b = ex.submit(Frames, x, sr), ex.submit(pm.measure_track, x, sr, track, inp["sections"], pm.load_targets(family))
        c = ex.submit(lambda: pm.measure_mix({k: (v, sr) for k, v in inp["stems"].items()}, None, sections=inp["sections"])) if many else None
        frames, full, rm = a.result(), b.result(), c.result() if c else None
    scene = Scene(inp["stems"], sr, inp["mix"], inp["sections"]) if many else None
    relation = (lambda names, y: scene.metrics(names, {track: y}, track)) if scene else None
    tune_atoms = {tt.LIGHT, tt.NOTES, tt.HARD, tt.WHOLE}
    a4, ref = tune_ref.A440, None
    if tune != "off" or harmony or tune_atoms & set(want):
        ref = tune_ref.reference(inp["stems"] or {track: x}, sr, inp.get("take"))
        a4 = notes_table[0]["a4_hz"] if notes_table else ref["a4_hz"]
    probe = Probe(x, sr, track, frames, seed=full["metrics"], detail=full["detail"], a4=a4)
    extra = {}
    if scene is not None:
        extra = {**{k: v for k, v in rm["metrics"].items() if isinstance(v, (int, float))}, **{k: v for k, v in rm["per_stem"][track].items() if isinstance(v, (int, float))}}
    secs = scene.by_section() if scene else []
    ctx = {"bpm": inp["bpm"], "key": key[0] if key else None, "scale": key[1] if key else None}
    ctx = {k: v for k, v in ctx.items() if v is not None}
    flat = flat_metrics(role, probe, sections=secs, extra=extra, relation=(lambda names: relation(names, x)) if relation else None, detail=full["detail"])
    flat["mix"] = extra
    if tune != "off" and role != "backing_vocals":
        from vocal_models import harmony_hint
        inp = {**inp, "notes": [*(inp.get("notes") or []), *harmony_hint(inp)]}
    ch = pa.load_chain(role, family)
    notes: list[str] = [*(inp.get("notes") or []), *other]
    want, skip = set(want), set(skip) | {"PRE.time.all-stems", "PRE.time.stem-align"}
    f0 = None
    prep = None  # 修音的计划
    if tune == "off":
        skip |= tune_atoms - want
        tcfg = None
    else:
        if role == "backing_vocals":
            notes.append("和声轨多声部叠在一起时基频不可信，修音很可能被验收退回")
        tcfg = cfg["tune"][tune]
        if key is None:
            notes.append(f"点了 --tune {tune}，但没有调（{key_from}）：没有修音。用 --key 和 --mode 给出来再跑")
            skip |= tune_atoms
            tcfg = None
        else:
            tatom = "VOC.tune.notes" if notes_table else tcfg["atom"]  # 照表修一律用逐音的做法
            want.add(tatom)
            # 整条偏高偏低是从 12 平均律的网格上估的，不看调；一个音高一个音低时会估出一个假的整体偏差。知道调了就用逐音的方向核对
            f0 = track_f0(x, sr)
            pt, off, tr = pitch_table(x, sr, *key, cfg, f0, a4), flat["m"].get("tuning_offset_cents"), cfg["tune_report"]
            agree = off is not None and pt.get("signed_median_cents") is not None and abs(off - pt["signed_median_cents"]) <= val(cfg, "tune_report", "global_agree_cents") and pt.get("same_side_share", 0) >= val(cfg, "tune_report", "global_same_side")
            if moved is not None:  # 出表时平移过就照样平移，没平移过就不平移：表里的数是照那时的音高写的
                (want if moved else skip).add("VOC.tune.global-offset")
            elif tune == "hard" or not agree:
                skip.add("VOC.tune.global-offset")
                if tune != "hard" and off is not None and abs(off) > 15:
                    notes.append(f"量到整条偏 {off:g} 音分，但逐个音的偏差并不都朝一边（中位 {pt.get('signed_median_cents')} 音分，{pt.get('same_side_share')} 的音在同一边）：没有整条平移，只逐音修")
            ch["steps"] = [s for s in ch["steps"] if s["atom"] not in {"VOC.tune.light", "VOC.tune.notes", "VOC.tune.hard"}]
    try:
        steps = pa.resolve(ch, flat, family, want=want, context=ctx, skip_ids=skip & set(lib["atoms"]))
    except pa.PostAtomError as e:
        raise VocalError(str(e)) from None
    for s in steps:
        if s["atom"] in tune_atoms and tune == "off" and s["status"] == "skip":
            s["reason"] = "修音默认关（--tune）"
        if tcfg and s["atom"] == tatom and s["status"] == "run":
            s["params"].update(tcfg["params"], key=key[0], scale=key[1])
            s["reason"] = f"点名 --tune {tune}：{tcfg['what']}"
        if tcfg and moved and s["atom"] == "VOC.tune.global-offset" and s["status"] == "run":
            s["params"]["semitones"], s["reason"] = moved / 100.0, f"照表：出表时整条平移了 {moved:+g} 音分"
    if tcfg:
        say("切音、定目标音 …")
        whole = next((s for s in steps if s["atom"] == "VOC.tune.global-offset" and s["status"] in ("run", "recheck")), None)

        def plan_tune(offset_cents):
            try:
                got = tt.prepare(x, sr, tune, tcfg["params"], key, f0=f0, project=inp.get("project"), offset_cents=offset_cents, table=notes_table,
                                 table_name=table_name, melody=melody, vote=tune_vote, source=source, log=say, a4_hz=a4)
            except tn.TuneError as e:
                raise VocalError(str(e)) from None
            if role == "backing_vocals" and not got["fit"]["ok"]:  # 和声轨本来就几个声部叠着：拆主唱和声帮不上，不提
                got["say"], got["fit"]["why"] = [w.replace(tn.MORE, "") for w in got["say"]], got["fit"]["why"].replace(tn.MORE, "")
            return got

        prep = tt.start(plan_tune, -100.0 * float(whole["params"]["semitones"]) if whole else 0.0, notes)
        if prep["plan"] is None:
            if notes_table:  # 点明了照表修，修不了就停下来，和 sp.py mix 一样
                raise VocalError(f"没有照 {table_name} 修。这条轨不能修音：{prep['fit']['why']}")
            for s in steps:
                if s["atom"] in tune_atoms and s["status"] != "skip":
                    s.update(status="skip", reason="这条轨不能修音：" + prep["fit"]["why"])
    tuning = any(s["atom"] in tune_atoms and s["status"] in ("run", "recheck") for s in steps)
    if tuning:
        notes += tune_ref.words(ref, a4, full["metrics"].get("tuning_offset_cents"), table=table_name if notes_table else None)
    rep: dict = {"role": role, "track": track, "family": family, "tune": tune, "key": " ".join(key) if key else None, "key_from": key_from, "before": full["metrics"],
                 "sections": secs, "relations_before": {k: v for k, v in extra.items() if k in RELATION or k in ("shared_db", "bleed_db")}, "notes": notes,
                 **({"tune_reference": {"a4_hz": a4, "measured": ref}} if tuning else {})}
    if dry_run:
        rep["planned"] = [{k: s.get(k) for k in ("atom", "name", "status", "reason", "params", "tool")} for s in steps]
        rep["sends"] = pa.resolve_sends(ch, flat, ctx, skip_ids=skip)  # skip_ids，下面两处一样
        rep["advice"] = advice(role, flat["m"], steps)
        res = {"report": rep, "dry": None}
        if prep and prep["plan"]:
            done = tt.settle(prep, None, inp["sections"])
            rep["tune_notes"], res["notes_table"] = done["report"], done["rows"]
        return res
    if key is not None and f0 is None:
        f0 = track_f0(x, sr)
    if key is not None:
        rep["pitch_before"] = pitch_table(x, sr, *key, cfg, f0, a4)  # a4，下面 pitch_after 一样
    say(f"跑 {sum(s['status'] in ('run', 'recheck') for s in steps)} 步 …")
    keys = {"lead_vocals": inp["stems"].get("lead_vocals"), "drums": inp["stems"].get("drums")} if inp["stems"] else {}
    if inp["stems"] and any((s.get("key_from") or lib["atoms"][s["atom"]].get("key_from")) == "music_bus" for s in steps if s["status"] in ("run", "recheck")):
        keys["music_bus"] = music_key(inp["stems"])
    ctx_run = {**ctx, **prep["ctx"]} if prep and prep["plan"] else ctx
    r = run_chain(x, sr, steps, role=role, family=family, flat=flat, keys=keys, context=ctx_run, relation=relation, frames=frames, raw={s["atom"]: s for s in ch["steps"]}, f0=f0,
                  sections=inp["sections"], want=want, log=say)
    y = r["y"]
    if level_db:
        y = y * db2lin(level_db)
        notes.append(f"点名 --level：最后整条 {level_db:+g} dB")
    rep["steps"] = r["steps"]
    notes += tt.aside({track: r["steps"]})
    if key is not None:
        done = any(s["atom"] in tune_atoms and s["status"] in ("run", "halved") for s in r["steps"])
        rep["pitch_after"] = pitch_table(y, sr, *key, cfg, a4_hz=a4) if done else rep["pitch_before"]
        b, a = rep["pitch_before"], rep["pitch_after"]
        if done and b.get("vibrato_depth_cents") and a.get("vibrato_depth_cents"):
            rep["vibrato_depth_change_cents"] = pm._r(a["vibrato_depth_cents"] - b["vibrato_depth_cents"], 1)
        if b.get("over_50_share") is not None and b["over_50_share"] > val(cfg, "tune_report", "redo_over_50_share"):
            notes.append(f"偏 50 音分以上的音占 {b['over_50_share']:.0%}：先核对调对不对；调没错就更适合换一个 take，不要硬修")
    # 返回
    wet_src = r["probe_out"]
    reverb, delay = np.zeros((x.shape[0], 2)), np.zeros((x.shape[0], 2))
    rets = []
    dry2 = common.ensure_stereo(y)
    for s in pa.resolve_sends(ch, flat, ctx, skip_ids=skip):
        row = {"to": s["to"], "level_db": s["level_db"], "run": s["run"], "reason": s["reason"]}
        rets.append(row)
        if not s["run"]:
            continue
        aw = cfg["returns"]["already_wet"]
        isdelay, wet = s["to"] in cfg["returns"]["delays"], full["metrics"].get("reverb_level_db")
        if not isdelay and wet is not None and wet > aw["reverb_level_db"]:
            row["level_db"] = s["level_db"] + aw["extra_db"]
            row["reason"] += f"；这条轨自带混响 {wet:g} dB，再减 {-aw['extra_db']:g} dB"
        q = run_return(s["to"], dry2 * db2lin(row["level_db"]), sr, family=family, source=source_metrics(wet_src, extra), mix=extra, key_lead=dry2, context=ctx, skip_ids=skip & set(lib["atoms"]))
        row["steps"] = q["steps"]
        if q["y"] is None:
            row.update(run=False, reason=q["why"])
            continue
        lv = pm.lufs_i(q["y"], sr)
        row["rel_dry_db"] = pm._r(lv - pm.lufs_i(dry2, sr)) if lv is not None else None
        (delay if isdelay else reverb)[:] += q["y"]
    cap = float(val(cfg, "returns", "vocal_wet_rel_db"))
    tot, d0 = pm.lufs_i(reverb + delay, sr), pm.lufs_i(dry2, sr)
    trim = 0.0
    if tot is not None and d0 is not None and tot - d0 > cap:
        trim = cap - (tot - d0)
        reverb *= db2lin(trim)
        delay *= db2lin(trim)
        notes.append(f"人声的返回比主唱只低 {d0 - tot:.1f} dB，一起再降 {-trim:.1f} dB 到 {cap:g} dB")
    rep["returns"], rep["returns_trim_db"] = rets, pm._r(trim)
    env = ride_envelope(x, sr, r, frames, sections=inp["sections"], keys=keys)
    harm = None
    if harmony:
        if key is None:
            raise VocalError(f"做和声要知道调（{key_from}）：加 --key 和 --mode")
        dur = x.shape[0] / sr
        spans = [(max(0.0, a), min(b, dur)) for a, b in pick_sections(inp["sections"], harmony_sections)]
        if not spans:
            raise VocalError(f"没有叫 {harmony_sections} 的段落（段落从 project.json 的 sections 来）；单个文件用 --sections all")
        say("合成和声 …")
        harm, hrep = make_harmony(y, sr, harmony, *harmony_key, spans, cfg, a4_hz=a4)
        if scene is not None and track == "lead_vocals":
            b0 = inp["stems"].get("backing_vocals", np.zeros_like(scene.stem(track)))
            on = np.zeros(scene.on.size, bool)
            for a, b in spans:
                on[int(a * 10): int(b * 10)] = True
            on &= scene.on
            kb, kl = scene._kp(harm + b0), scene._kp(dry2)
            if on.sum() >= 10:
                hrep["bgv_to_lead_db"] = pm._r(float(pm._pdb(kb[on].mean()) - pm._pdb(kl[on].mean())))
                hrep["within_minus14_to_minus3"] = bool(-14 <= hrep["bgv_to_lead_db"] <= -3)
        rep["harmony"] = hrep
        notes.append("和声是用主唱移调合成的，不是另外唱的；听过再决定用不用")
    with ThreadPoolExecutor(2) as ex:
        a = ex.submit(pm.measure_track, y, sr, track, None, None)
        b = ex.submit(pm.compare_versions, x, y, sr, track) if r["changed"] else None
        after, cmp_ = a.result(), b.result() if b else None
    rep["after"] = after["metrics"]
    rep["compare"] = {**cmp_["metrics"]} if cmp_ else {}
    rep["delta"] = cmp_["delta"] if cmp_ else {}
    rep["triggers_after"] = pm.evaluate(cmp_, pm.load_targets(family)) if cmp_ else []
    if scene is not None:
        rep["relations_after"] = scene.metrics(list(RELATION), {track: common.ensure_stereo(y)}, track)
        rep["sections_after"] = scene.by_section({track: common.ensure_stereo(y)})
    rep["advice"] = advice(role, flat["m"], r["steps"])
    rep["envelope"] = env
    rep["seconds"] = round(time.perf_counter() - t0, 1)
    res = {"dry": y, "reverb": reverb, "delay": delay, "harmony": harm, "envelope": env, "report": rep, "chain": r}
    if prep and prep["plan"]:
        done = tt.settle(prep, next((s for s in r["steps"] if s["atom"] == tatom), None), inp["sections"])
        rep["tune_notes"], res["notes_table"] = done["report"], done["rows"]
    return res


def envelopes_doc(track: str, env: dict) -> dict:
    """session_fx 的计划可以直接抄进去的 envelopes。没有骑行时 points 是空的，那一行不要抄。"""
    return {"schema": "suno-session-envelopes/1", "envelopes": [{"target": track, "param": "volume_prefx", "points": env["points"], "note": "人声骑行"}] if env["points"] else [],
            "phrases": env["phrases"], "from_steps": env["from_steps"], "how": "把 envelopes 里的项抄进会话计划的 envelopes；那条轨的 fx 里就不要再放同一步骑行"}


def render_md(rep: dict) -> str:
    L = [f"# 人声链报告：{rep['name']}", "", f"- 生成: {rep['created']}；角色 {rep['role']}；流派族 {rep['family']}；修音 {rep['tune']}；调 {rep.get('key') or '没有'}（{rep.get('key_from')}）"]
    L += [f"- {n}" for n in rep.get("notes") or []]
    if rep.get("tune_notes"):
        q = rep["tune_notes"]
        L += ["", "## 逐音修音" + ("（只是计划，没有真的修）" if rep.get("planned") else ""), "",
              *tt.summary(q, bool(rep.get("planned"))),
              "想改哪个音，在 tune-notes.csv 里改“修不修”“目标音”“修正音分”中的一格，再跑 sp.py vocal … --notes-table 改过的表.csv；要进混音就跑 sp.py mix … --notes-table 改过的表.csv。"]
    if rep.get("planned"):
        L += ["", "## 会做哪些（没有真的跑）", "", "| 状态 | 步骤 | 原因 |", "|---|---|---|"] + [f"| {ZH.get(s['status'], '到时再量')} | {s['name']} `{s['atom']}` | {s['reason']} |" for s in rep["planned"] if s["status"] != "skip"]
        return "\n".join(L) + "\n"
    L += ["", "## 每一步", "", "| 结果 | 步骤 | 为什么 | 前后的数 | 参数 |", "|---|---|---|---|---|"] + step_rows(rep["steps"])
    sk = [s for s in rep["steps"] if s["status"] == "skip"]
    L += ["", f"没触发、跳过的有 {len(sk)} 步，原因在 vocal-report.json。"]
    if rep.get("pitch_before"):
        b, a = rep["pitch_before"], rep["pitch_after"]
        L += ["", "## 音准（离最近调内音多少音分）", "", "| | 音数 | 中位 | 90% 分位 | 超过 30 音分的占比 | 颤音幅度 |", "|---|---|---|---|---|---|"]
        for n, d in (("改前", b), ("改后", a)):
            L.append(f"| {n} | {d.get('notes')} | {d.get('median_cents')} | {d.get('p90_cents')} | {d.get('over_limit_share')} | {d.get('vibrato_depth_cents')} |")
    keys = ["lufs_i", "crest_db", "lra_lu", "sibilance_ratio_db", "ess_to_vowel_db", "breath_level_db", "resonance_max_db", "band_low_mid_db", "band_presence_db", "band_air_db", "noise_floor_dbfs", "width_db", "reverb_level_db"]
    L += ["", "## 处理前后", "", "| 指标 | 前 | 后 |", "|---|---|---|"] + [f"| {pm.METRICS[k].meaning}（{k}） | {rep['before'].get(k)} | {rep['after'].get(k)} |" for k in keys if rep["before"].get(k) is not None]
    c = rep.get("compare") or {}
    if c:
        L += ["", f"等响以后：辅音少了 {c.get('consonant_loss_db')} dB，1–4 kHz 少了 {c.get('midband_loss_db')} dB。"]
    L += ["", "## 返回", ""] + [f"- {r['to']}：{'送 ' + format(r['level_db'], '+g') + ' dB，返回比干声 ' + str(r.get('rel_dry_db')) + ' dB' if r['run'] else '没有送'}（{r['reason']}）" for r in rep["returns"]]
    if rep.get("advice"):
        L += ["", "## 建议", ""] + [f"- {a}" for a in rep["advice"]]
    L += ["", "数值都是待确认假设；这里只写量到的数，好不好听要你听。"]
    return "\n".join(L) + "\n"


def write_outputs(out: Path, name: str, res: dict, sr: int, meta: dict) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rep = {"tool": "sp.py vocal", "script": "vocal_chain.py", "version": VERSION, "created": common.now_iso(), "name": name, **meta, **res["report"], "outputs": {}}
    if res["dry"] is not None:
        for k in ("dry", "reverb", "delay", "harmony"):
            a = res.get(k)
            if a is None or (k != "dry" and not np.any(a)):
                continue
            p = out / f"{name}_{k}.wav"
            common.write_wav(p, a, sr, "FLOAT")
            rep["outputs"][k] = {"file": str(p), "sha256": common.sha256_file(p), "peak_dbfs": pm._r(common.db(float(np.max(np.abs(a)))))}
        common.write_json(out / "envelopes.json", envelopes_doc(meta["track_name"], res["envelope"]))
        rep["outputs"]["envelopes"] = {"file": str(out / "envelopes.json")}
    if res.get("notes_table"):
        kept, given = [], (meta.get("argv") or {}).get("notes_table")
        f = tt.write(out / "tune-notes.csv", res["notes_table"], kept)
        rep["outputs"]["tune_notes"] = {"file": str(f)}
        rep["notes"] = [*rep["notes"], *tt.where(f, "tune-notes.csv", kept, given and Path(given))]
    common.write_json(out / "vocal-report.json", rep)
    (out / "vocal-report.md").write_text(render_md(rep), encoding="utf-8", newline="\n")
    return rep


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py vocal", description="人声链：先量再处理，每一步都验收，没过就退回；出干声、混响、延迟和音量包络")
    ap.add_argument("target", help="人声 WAV，或项目名 / 项目目录")
    ap.add_argument("--role", default="lead_vocals", choices=ROLES)
    ap.add_argument("--family", help="流派族；不写就按项目的流派模板，单个文件用 default")
    ap.add_argument("--key", help="主音，如 C、A、F#；也可以写 'A minor'")
    ap.add_argument("--mode", help="音阶：major、minor、chromatic、harmonic_minor、dorian …")
    ap.add_argument("--tune", default="off", choices=["off", "natural", "polished", "hard"], help="修音，默认关")
    ap.add_argument("--notes-table", help="照改过的逐音表（tune-notes.csv）修；不写 --tune 就用出表时的档")
    ap.add_argument("--melody", help="旋律 MIDI：目标音听它的，不猜")
    ap.add_argument("--tune-vote", action="store_true", help="修音时再用第二个音高检测器核对（SwiftF0，要 .venv-post），对不上的音不修")
    ap.add_argument("--level", type=float, default=0.0, help="最后整条加减多少 dB（−24 到 12）")
    ap.add_argument("--music", help="单个文件时，用来量遮蔽和人声比例的伴奏 WAV")
    ap.add_argument("--make-harmony", choices=["3rd-above", "3rd-below", "5th-above"], help="用这条主唱合成一条和声，默认不做")
    ap.add_argument("--sections", default="chorus", help="和声放在哪些段落，逗号分开；all = 全曲")
    ap.add_argument("--want", default="", help="点名要做的后期原子，逗号分开")
    ap.add_argument("--skip", default="", help="点名不做的后期原子，逗号分开；'SPC.*' 是全部空间原子（混响和延迟都不要）")
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--dry-run", action="store_true", help="只量、只列会做哪些，不处理")
    ap.add_argument("--json", action="store_true", help="把报告打印成 JSON")
    a = ap.parse_args(argv)
    say = (lambda s: print(s, file=sys.stderr)) if a.json else print
    ids = pa.id_list  # 认 SPC.* 这种写法
    try:
        if not -24 <= a.level <= 12:
            raise VocalError("--level 要在 −24 到 12 dB 之间")
        inp = load_vocal(a.target, a.role, a.music)
        fam = a.family or inp["family"] or "default"
        if fam not in pm.families():
            raise VocalError(f"没有这个流派族: {fam}（可用: {'、'.join(pm.families())}）")
        if a.key:
            key = parse_key(a.key if not a.mode else f"{a.key.split()[0]} {a.mode}")
            if key is None:
                raise VocalError(f"认不出这个调: {a.key} {a.mode or ''}")
            kfrom = "命令行"
        else:
            key, kfrom = project_key(inp["project"], inp["x"].shape[0] / inp["sr"])
            if a.mode and key:
                key = parse_key(f"{key[0]} {a.mode}")
        bad = [i for i in ids(a.want) + ids(a.skip) if i not in pa.load_library()["atoms"]]
        if bad:
            raise VocalError(f"没有这些原子: {'、'.join(bad)}")
        table = tt.read(Path(a.notes_table)) if a.notes_table else None
        if table and a.tune == "off":
            a.tune = table[0]["preset"]
            if a.tune not in defaults()["tune"]:
                raise VocalError(f"表里写的档名不认识: {a.tune}；用 --tune 写明")
        if a.melody and a.tune == "off":
            raise VocalError("--melody 是给修音定目标的，要一起写 --tune natural 或别的档")
        if a.tune_vote and a.tune == "off":
            raise VocalError("--tune-vote 是修音时用的，要一起写 --tune natural 或别的档")
        out = Path(a.out) if a.out else (inp["project"] / "06_mix" / "vocal" if inp["project"] else inp["path"].parent / f"vocal-{inp['path'].stem}")
        res = process(inp, a.role, family=fam, tune=a.tune, key=key, key_from=kfrom, level_db=a.level, want=ids(a.want), skip=ids(a.skip), harmony=a.make_harmony,
                      harmony_sections=a.sections, dry_run=a.dry_run, log=say, notes_table=table, table_name=Path(a.notes_table).name if a.notes_table else "", melody=Path(a.melody) if a.melody else None,
                      tune_vote=a.tune_vote)
    except (VocalError, tn.TuneError, pa.PostAtomError, FileNotFoundError) as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2
    except SystemExit as e:           # common.resolve_project 找不到项目时这样退出
        print(f"错误：{e}", file=sys.stderr)
        return 2
    rep = write_outputs(out, inp["name"], res, inp["sr"], {"input": {"path": str(inp["path"]), "sha256": common.sha256_file(inp["path"])}, "sample_rate": inp["sr"],
                                                           "bpm": inp["bpm"], "track_name": inp["track"], "argv": {k: v for k, v in vars(a).items() if k != "json"}})
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        for s in rep.get("steps") or rep.get("planned") or []:
            if s["status"] != "skip":
                print(f"  {ZH.get(s['status'], '到时再量'):6} {s['name']}（{s['atom']}） {s.get('reason_back') or s.get('verdict') or s['reason']}")
        for n in rep.get("notes") or []:
            print("  注意：" + n)
        for n in rep.get("advice") or []:
            print("  建议：" + n)
        print(f"写到 {out}" + (f"（{rep['seconds']} 秒）" if rep.get("seconds") else ""))
    return 1 if any(s["status"] == "error" for s in rep.get("steps") or []) else 0


if __name__ == "__main__":
    raise SystemExit(main())
