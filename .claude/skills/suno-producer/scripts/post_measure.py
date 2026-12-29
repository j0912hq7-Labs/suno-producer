"""post_measure.py — 后期层的测量：单轨、分轨之间、整曲、处理前后（2026-12-22）。只量，不处理，也不判好坏。

用法
  sp.py measure <音频文件> [--role 角色] [--family 流派族] [--out 目录] [--json]
  sp.py measure <音频文件> --stems <分轨目录> [--out 目录]      整曲和分轨一起量
  sp.py measure <分轨目录> [--mix 整曲文件] [--out 目录]
  sp.py measure <项目名或项目目录> [--family 流派族] [--out 目录] 读 05_stems 和选定的整曲，写 01_analysis/
  sp.py measure --list [--json]                              列出全部指标

角色  lead_vocals backing_vocals drums percussion bass guitar keyboard strings brass woodwinds synth fx instrumental mix
输出  post-measure.json 和 post-measure.md（给了 --out 就写到那里；单个文件没给 --out 时只打印）。
退出码  0 完成；1 测量失败；2 参数或输入有误。

给别的脚本用的函数
  measure_track(x, sr, role=None, sections=None, targets=None) -> dict   一条轨或整曲
  measure_mix(stems, mix=None, sr=None, sections=None, lead=None)        分轨之间、分轨和整曲的关系
  measure_pair(a, b, sr) -> dict                                        两条轨的时间差、极性、相关
  compare_versions(before, after, sr, role=None) -> dict                等响度对齐后的前后差
  load_targets(family) / evaluate(result, targets) -> list              哪条指标越过哪个阈值
  结果都是 {"metrics": {名字: 数或 None}, "detail": {...}, "skipped": {名字: 原因}, ...}。名字见 METRICS，后期原子的 when / verify
  引用的就是这些名字，改名等于改接口。

写在代码里的常数是“怎么量”的定义（帧长、频段、判活动的线）；“量到多少要动手”的阈值全在 references/post/targets/*.yaml，
都是待确认假设。依赖只有 numpy、scipy、pyloudnorm、soxr（经 sac_compat）、PyYAML。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy import fft as sfft
from scipy import ndimage, signal, sparse

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import spectral_distance  # noqa: E402
from fx_base import as2d, db2lin  # noqa: E402

VERSION = 1
TARGETS_DIR = common.REFERENCES_DIR / "post" / "targets"
VOCALS = ("lead_vocals", "backing_vocals", "vocals", "acapella")
WHOLE = ("mix", "master")
ROLE_GROUPS = {
    "vocals": VOCALS,
    "rhythm": ("drums", "percussion"),
    "music": ("guitar", "keyboard", "strings", "brass", "woodwinds", "synth", "fx"),
    "whole": WHOLE,
}

# ---- 测量的定义（不是动手的阈值）
EPS = 1e-20
FRAME_S = 0.05            # 电平帧长
DIGITAL_SILENCE_DB = -115.0  # 低于它当数字静音（16-bit 的抖动噪声约 -96 dBFS）
SILENCE_DB = -60.0        # 静音线，和 analyze_audio.silence_info 一致
ACTIVE_REL_DB = 25.0      # 帧电平离 95% 分位不到这么多 dB、且高于静音线 = 在发声
BANDS = {"sub": (20, 60), "bass": (60, 150), "low_mid": (150, 400), "mid": (400, 1000), "upper_mid": (1000, 2000),
         "presence": (2000, 5000), "high": (5000, 10000), "air": (10000, 20000)}
SHAPE_REF_BANDS = ("low_mid", "mid", "upper_mid", "presence", "high")  # 比频带形状时用这几段的均值对齐
TILT_HZ = (100.0, 10000.0)
LOW_HZ = 120.0            # “低频单声道”看这个频率以下
CLIFF_MIN_DB = 12.0       # 1/4 倍频程里比原有走势多掉这么多 dB = 有截断
EXTENT_DB = 60.0          # 没有截断时，频宽上沿 = 比 100 Hz 以上最高的带低这么多 dB 的位置
RES_MIN_DB = 3.0          # 四分之三的时间里都比周围 1 个倍频程高出这么多 = 记一个共振
RING_MIN_DB = 6.0         # 5 kHz 以上固定频率的窄线，高出邻域这么多才记
SIB_HZ, SIB_REF_HZ = (5000.0, 10000.0), (1000.0, 4000.0)
CONSONANT_HZ = (2000.0, 5000.0)
MASK_HZ = (2000.0, 5000.0)
MASK_MARGIN_DB = 3.0
VOCAL_ON_LU = 15.0        # 主唱 100 ms 响度离 95% 分位不到这么多 LU = 在唱
KICK_HZ = (40.0, 120.0)
LOW_PAIR_HZ = (40.0, 200.0)


# ====================================================================== 指标登记表
@dataclass(frozen=True)
class Metric:
    """一个指标。scope：track 单轨或整曲；mix 分轨之间和整曲；stem 分轨放在整首里看；pair 两条轨；compare 处理前后。"""

    name: str
    unit: str
    scope: str
    group: str
    meaning: str
    how: str
    roles: tuple = ()            # 空 = 所有角色
    normal: tuple | None = None  # (下限, 上限)，某一头不限写 None；没有依据的整个留空
    source: str = "通用定义"


def _m(name, unit, scope, group, meaning, how, roles=(), normal=None, source="通用定义"):
    return Metric(name, unit, scope, group, meaning, how, tuple(roles), normal, source)


_QC = "common.DEFAULT_QC（skill 现有 QC 阈值，待确认假设）"
_LIST = [
    # ---- 响度和动态
    _m("lufs_i", "LUFS", "track", "响度", "整条的积分响度", "K 计权（系数取自 pyloudnorm）加双重门限；短于 0.4 s 或全静音给空",
       source="ITU-R BS.1770-4"),
    _m("lufs_s_max", "LUFS", "track", "响度", "最响的 3 秒", "K 计权功率 3 s 滑窗、步长 0.1 s 的最大值", source="EBU Tech 3341"),
    _m("lufs_m_max", "LUFS", "track", "响度", "最响的 0.4 秒", "K 计权功率 0.4 s 滑窗、步长 0.1 s 的最大值", source="EBU Tech 3341"),
    _m("lra_lu", "LU", "track", "响度", "响度范围：安静段和响段差多少", "短时响度过 -70 LUFS 和相对 -20 LU 两道门后，95% 分位减 10% 分位",
       normal=(3.0, 10.0), source="EBU Tech 3342；区间出自 " + _QC),
    _m("momentary_spread_lu", "LU", "track", "响度", "逐字、逐下的起伏", "0.4 s 响度里离 95% 分位 15 LU 以内的部分，95% 分位减 5% 分位（上限 15）", source="r12 第 7 节（自拟）"),
    _m("true_peak_dbtp", "dBTP", "track", "响度", "真峰值", "common.true_peak_db（4 倍过采样）", source="ITU-R BS.1770-4 附录 2"),
    _m("sample_peak_dbfs", "dBFS", "track", "响度", "样本峰值", "最大绝对值"),
    _m("rms_dbfs", "dBFS", "track", "响度", "整条均方根", "各声道功率平均"),
    _m("active_rms_dbfs", "dBFS", "track", "响度", "发声段的均方根", "50 ms 帧里高于 -60 dBFS 且离 95% 分位 25 dB 以内的帧"),
    _m("crest_db", "dB", "track", "动态", "峰均比（按发声段算，稀疏的轨不会被静音抬高）", "样本峰值减 active_rms_dbfs；正弦是 3.01",
       source="通用定义；只算发声段出自 r12 第 7 节"),
    _m("plr_db", "dB", "track", "动态", "峰值对整曲响度之比", "true_peak_dbtp 减 lufs_i", normal=(8.0, 13.5), source="区间出自 " + _QC),
    _m("psr_db", "dB", "track", "动态", "峰值对短时响度之比，全曲中位数", "每 3 s 窗的样本峰值减短时响度，步长 1 s，低于最响窗 20 LU 的窗不算",
       source="PSR 的通行定义（用样本峰值，不是真峰值）"),
    _m("psr_min_db", "dB", "track", "动态", "被压得最扁的地方", "同上，取 5% 分位"),
    # ---- 瑕疵
    _m("dc_offset", "线性", "track", "瑕疵", "直流偏移", "各声道均值绝对值的最大者", normal=(0.0, 0.001), source=_QC),
    _m("clip_runs", "段", "track", "瑕疵", "削平的波峰有几段",
       "某声道某一极性的最高电平上，连续 3 个以上样本相差不超过 1.5 个 16-bit 刻度，且边上有陡的跳变（排除低频正弦的圆顶）；低于 0 dBFS 的平顶也算。方波会被算进来",
       normal=(0, 0), source="r03 第 4.1 节、r18 第 2.3 节的思路，判据自拟"),
    _m("clip_longest_samples", "样本", "track", "瑕疵", "最长的一段削平", "同 clip_runs"),
    _m("over_fs_count", "个", "track", "瑕疵", "达到满刻度的样本数", "绝对值 >= 0.999 的样本（和 qc_gate 的 clipping 同一口径）", normal=(0, 0), source=_QC),
    _m("click_count", "个", "track", "瑕疵", "咔哒：孤立的瞬间跳变",
       "二阶差分超过 10 ms 邻域稳健尺度的 12 倍、宽度不超过 1 ms、并且是前后 0.5–5 ms 里最大跳变的 4 倍以上（鼓的起音后面有持续能量，会被排除）",
       normal=(0, 0), source="Godsill 和 Rayner《Digital Audio Restoration》的检测思路，判据自拟"),
    _m("noise_floor_dbfs", "dBFS", "track", "瑕疵", "底噪：最安静的地方有多响", "0.1 s 帧电平（数字静音帧不算）的 5% 分位。一直在响的轨量到的是最弱的音乐，不是噪声"),
    _m("silence_ratio", "0–1", "track", "瑕疵", "静音占比", "低于 -60 dBFS 的 50 ms 帧占比"),
    _m("digital_silence_ratio", "0–1", "track", "瑕疵", "数字静音占比", "低于 -115 dBFS 的 50 ms 帧占比"),
    _m("lead_silence_s", "s", "track", "瑕疵", "开头静音", "analyze_audio.silence_info", normal=(0.0, 1.5), source=_QC),
    _m("tail_silence_s", "s", "track", "瑕疵", "结尾静音", "analyze_audio.silence_info"),
    _m("tail_rms_dbfs", "dBFS", "track", "瑕疵", "最后 1 秒的电平", "analyze_audio.silence_info；高说明尾巴没收住", normal=(None, -50.0), source=_QC),
    _m("gap_level_db", "dB", "track", "瑕疵", "停顿处剩下多少（串音、混响尾、噪声都在里面）",
       "不发声帧（数字静音除外）的电平中位数减发声帧的电平中位数；不发声的帧不到 2 s 给空", source="r10 第 8.5 节第 7 条，改成按能量分段"),
    # ---- 频谱
    _m("hf_cutoff_hz", "Hz", "track", "频谱", "高频到哪里为止",
       "有截断时是截断处（比前面低 6 dB 的频率）；没有截断时是最后一个高于（100 Hz 以上最高带 - 60 dB）的频率", source="r08 M17 的思路，判据自拟"),
    _m("hf_cliff_db", "dB", "track", "频谱", "截断有多深", "1/24 倍频程谱上，1/4 倍频程里比原有走势多掉的 dB 数的最大值；12 以上才当截断", source="自拟"),
    _m("hf_cliff_db_oct", "dB/oct", "track", "频谱", "截断有多陡", "从掉 20% 深度到掉 80% 深度的斜率；没有截断给空", source="自拟"),
    _m("spectral_tilt_db_oct", "dB/oct", "track", "频谱", "频谱倾斜，越负越暗",
       "100 Hz–10 kHz 逐频点功率谱在 1/12 倍频程网格上的回归斜率：白噪声 0，粉红噪声 -3。form_audit 的 tilt_db_oct 用 1/3 倍频程带电平，数值大约高 3.01",
       source="Pestana 等 AES 135（2013）的量法；口径换算见 r09 第 9.1 节"),
    _m("centroid_hz", "Hz", "track", "频谱", "谱重心", "20 Hz 以上按功率加权的平均频率"),
    _m("subsonic_share_db", "dB", "track", "频谱", "20 Hz 以下的能量占比", "相对 20 Hz–20 kHz 的总能量", source="r08 M26"),
    *[_m(f"band_{k}_db", "dB", "track", "频谱", f"{lo}–{hi} Hz 的能量占比", "相对 20 Hz–20 kHz 总能量；左右声道功率平均的 Welch 谱", source="r08 M06，改成 8 段")
      for k, (lo, hi) in BANDS.items()],
    *[_m(f"band_{k}_dev_db", "dB", "track", "频谱", f"{lo}–{hi} Hz 和目标形状差多少（正 = 偏多）",
         "每倍频程能量，减去 150 Hz–10 kHz 五段的均值后，和 targets 的 bands 相减；没给 targets 就没有", roles=WHOLE, source="自拟；分流派的方向见 r09 第 9.1 节")
      for k, (lo, hi) in BANDS.items()],
    _m("resonance_count", "个", "track", "频谱", "一直停在同一频率的突起有几个",
       "谱先平滑 0.35 s，减去自己 1 个倍频程的中位数包络，再对时间取 25% 分位：120 Hz–12 kHz 里四分之三的时间都高出 3 dB 的峰。一直压着同一个音的声部（持续音、主音反复）也会被算进来，先对照调性再动手", source="自拟"),
    _m("resonance_max_db", "dB", "track", "频谱", "最突出的那个高出多少", "同上；没有峰时给最大的起伏"),
    _m("resonance_max_hz", "Hz", "track", "频谱", "最突出的那个在哪", "同上；没有峰给空"),
    _m("hf_ring_count", "条", "track", "频谱", "5 kHz 以上固定频率的细线有几条（哨音、金属声的客观近似）",
       "5.9 Hz 分辨率的谱对时间取中位数，减去 360 Hz 邻域中位数，高出 6 dB 的峰。只为听感，不拿来做去指纹的处理", source="r08 M15，按时间中位数改写"),
    _m("hf_ring_max_db", "dB", "track", "频谱", "最突出的细线高出多少", "同上"),
    # ---- 立体声
    _m("stereo_corr", "-1–1", "track", "立体声", "左右相关系数", "整条的皮尔逊相关；单声道文件给空", normal=(0.3, 1.0), source=_QC),
    _m("stereo_corr_p5", "-1–1", "track", "立体声", "最差的时段左右有多不相关", "0.4 s 窗相关系数的 5% 分位（只看发声的窗）", source="r08 M09"),
    _m("neg_corr_ratio", "0–1", "track", "立体声", "左右反相的时间占比", "0.4 s 窗相关系数小于 0 的占比", source="r18 第 3 节，窗长改用 0.4 s"),
    _m("low_corr", "-1–1", "track", "立体声", "120 Hz 以下的左右相关", "4 阶低通后算相关；低频比整条低 40 dB 以上时给空", normal=(0.9, 1.0), source="r18 第 3 节（待确认假设）"),
    _m("width_db", "dB", "track", "立体声", "宽度：侧声道比中声道", "(L-R)/2 和 (L+R)/2 的均方根之比；越高越宽，0 = 一样大"),
    _m("low_width_db", "dB", "track", "立体声", "120 Hz 以下的宽度", "同上，先低通"),
    _m("balance_db", "dB", "track", "立体声", "左右平衡", "右声道均方根减左声道（正 = 偏右）"),
    _m("mono_fold_loss_db", "dB", "track", "立体声", "折成单声道掉多少（写成正数）", "左右功率平均对 (L+R)/2 的功率之比；同相 0，不相关 3.01，反相很大",
       normal=(0.0, 1.5), source="r18 第 3 节（待确认假设）"),
    _m("mono_fold_worst_db", "dB", "track", "立体声", "掉得最多的倍频程带掉多少（正数）", "63 Hz–16 kHz 各倍频程带的折叠损失取最大，和 analyze_audio.stereo_info 同一算法（那边写成负数）", normal=(0.0, 3.0), source=_QC),
    _m("mono_fold_worst_hz", "Hz", "track", "立体声", "掉得最多的倍频程带", "同上"),
    _m("lr_lag_ms", "ms", "track", "立体声", "左右声道的时间差（延迟式展宽的标志）", "左右互相关峰的位置，±30 ms 内；峰不比零延时处高 0.05 以上时记 0。正 = 左声道晚",
       normal=(-0.5, 0.5), source="r18 第 3 节（待确认假设）"),
    _m("side_hole_ratio", "0–1", "track", "高频毛病", "两侧高频缺块：侧声道一块一块突然没了，中间还在响（5–20 kHz 合计）",
       "85 ms 一帧、500 Hz 一带。侧/中比低于 3–4.5 kHz 的侧/中比，并且侧声道比自己前后 2 秒该有的电平低 10 dB 上下，这一格算缺；占中间声道在响的格子的几成。有损编码的文件也会有。这一组只量整曲和没写 --role 的文件",
       source="sidespread（Apache-2.0）的缺损检测，加了“侧声道自己掉下去”这一条"),
    _m("side_hole_5_10k", "0–1", "track", "高频毛病", "两侧高频缺块，只看 5–10 kHz", "同上"),
    _m("side_hole_10_16k", "0–1", "track", "高频毛病", "两侧高频缺块，只看 10–16 kHz", "同上"),
    _m("side_hole_16_20k", "0–1", "track", "高频毛病", "两侧高频缺块，只看 16–20 kHz", "同上；mp3 在这一段经常整段没有，读数会很高"),
    _m("hf_shimmer_per_s", "个/s", "track", "高频毛病", "会动的闪烁：5–16 kHz 里零点几秒就没的孤立小尖峰，每秒几个",
       "比左右 9 个频点的中位数高 8 dB 以上，持续 40–150 ms，周围像噪声、不是起音、不是一直在的频率。沙锤、碎镲、气声也会数进来，只和同一首的另一版比",
       source="Deshimmer（MIT）的三个门，加了时间平滑、“够短”和“不常驻”两道门"),
    _m("hf_incoherence", "0–1", "track", "高频毛病", "高频不跟音乐走：0 = 和低一个八度一起起伏，1 = 自己响自己的",
       "5–16 kHz 每 250 Hz 一带的包络和低一个八度的包络做 1 秒滑动相关，1 减平均。单独的鼓轨、打击乐轨不误报（0.1 上下），平的铺底会高（0.6）；实测分不开 Suno 和别的录音，只当参考",
       source="noslop（MIT）的包络不相关度，按带算"),
    # ---- 瞬态和空间
    _m("onset_density_hz", "个/s", "track", "瞬态", "瞬态密度", "频谱通量的峰（发声段先调到同一电平，突出量超过 99% 分位的四分之一）的个数除以时长"),
    _m("transient_index_db", "dB", "track", "瞬态", "瞬态突出度：起音比后面的主体高多少", "每个起音最响的 5 ms，减它之后 15–115 ms 的均方根，取各起音的中位数；上限 40。持续的声音接近 0，短促的鼓十几到三十几", source="自拟（起音对主体，和瞬态整形的两个旋钮对应）"),
    _m("reverb_tail_s", "s", "track", "空间", "收声后的衰减时间（折算成掉 60 dB）", "找持续 0.2 s 以上后收声的位置，跳过 50 ms，拟合其后 0.3 s 的斜率；不到 3 处给空。乐器自己的余音也算在里面",
       source="r08 M18，判据改写"),
    _m("reverb_level_db", "dB", "track", "空间", "干湿估计：收声后 0.1–0.2 s 还剩多少", "这一段的功率减收声前 0.2 s 的功率；越低越干，-60 封底", source="自拟"),
    # ---- 人声
    _m("sibilance_ratio_db", "dB", "track", "人声", "齿音比：最响的高频比唱得最响的时候低多少",
       "发声的 10 ms 帧里，5–10 kHz 电平的 95% 分位减全频带电平的 95% 分位。不挑帧，去齿音前后可以直接比；齿音不到发声时间的 5% 时会偏低", roles=VOCALS, source="r08 M21，改成比值"),
    _m("ess_to_vowel_db", "dB", "track", "人声", "齿音帧对元音帧的全频带电平差", "两类帧电平的中位数相减。齿音帧 = 无基频、5–10 kHz 高过 1–4 kHz、连续 30–400 ms；元音帧 = 有基频的帧", roles=VOCALS, source="r12 第 3.3 节"),
    _m("sibilance_hz", "Hz", "track", "人声", "齿音集中在哪", "齿音帧各自归一后的平均谱（3–13.5 kHz、1/3 倍频程平滑）的最高点；常有两个峰，都列在 detail.vocal.sibilance_peaks", roles=VOCALS, source="自拟"),
    _m("sibilance_per_min", "次/分", "track", "人声", "每分钟几次齿音", "齿音段数除以时长", roles=VOCALS),
    _m("plosive_count", "次", "track", "人声", "爆破音（喷麦）次数", "70 Hz 以下 10 ms 包络上，比浊音帧的低频中位数高 12 dB、不低于全频带电平 8 dB、半高宽 10–150 ms 的峰", roles=VOCALS, source="自拟"),
    _m("breath_count", "段", "track", "人声", "气口段数", "两句之间、无基频、紧接着（0.25 s 内）起唱、长 0.1–0.7 s、比浊音低 8–45 dB、谱平坦、不是齿音的段", roles=VOCALS, source="r12 第 3.2 节，判据改写"),
    _m("breath_level_db", "dB", "track", "人声", "气口比唱词低多少", "气口段电平的中位数减浊音帧电平的中位数", roles=VOCALS, source="r12 第 7 节"),
    _m("f0_voiced_ratio", "0–1", "track", "人声", "发声时间里有音高的占比", "YIN 判为有基频的帧除以发声帧", roles=VOCALS, source="de Cheveigné 和 Kawahara 2002（YIN）"),
    _m("f0_median_hz", "Hz", "track", "人声", "音高中位数", "YIN，10 ms 一帧", roles=VOCALS, source="同上"),
    _m("f0_low_hz", "Hz", "track", "人声", "常用音区的下沿", "基频的 5% 分位。YIN 只认单声部：多个声部叠在一起的和声轨，基频、音准、颤音都不可信", roles=VOCALS, source="同上"),
    _m("f0_high_hz", "Hz", "track", "人声", "常用音区的上沿", "基频的 95% 分位", roles=VOCALS, source="同上"),
    _m("tuning_offset_cents", "音分", "track", "人声", "整体音高离 A=440 偏多少", "各音中心对十二平均律的圆周平均，-50 到 50", roles=VOCALS, source="自拟"),
    _m("pitch_dev_cents", "音分", "track", "人声", "对最近半音的偏差（只报事实）", "长 0.2 s 以上的音，中间 60% 的中位数，扣掉整体偏移后离最近半音多远，取中位数。完全随机时是 25", roles=VOCALS, source="r12 第 7 节"),
    _m("pitch_dev_p90_cents", "音分", "track", "人声", "偏得较多的音偏多少", "同上，90% 分位；上限 50", roles=VOCALS, source="r12 第 7 节"),
    _m("vibrato_ratio", "0–1", "track", "人声", "长音里带颤音的占比", "0.7 s 以上的音里，3.5–9 Hz 处有明显周期起伏（幅度 20 音分以上、占起伏能量一半以上）的比例；没有长音给空", roles=VOCALS, source="r12 第 2 节，判据自拟"),
    _m("vibrato_rate_hz", "Hz", "track", "人声", "颤音率", "同上，各音的中位数", roles=VOCALS, source="同上"),
    _m("vibrato_depth_cents", "音分", "track", "人声", "颤音深度（中心到峰，±）", "同上", roles=VOCALS, source="同上"),
    # ---- 分轨之间
    _m("vocal_to_inst_db", "dB", "mix", "平衡", "主唱比伴奏响多少", "只看主唱在唱的 0.1 s 段，主唱和其余分轨之和（含和声）的 K 计权平均功率之差；各段落另有一份",
       source="r12 第 7 节；论文 Gerdes 和 Siedenburg 2023 的量法没读到，不保证可比"),
    _m("vocals_to_inst_db", "dB", "mix", "平衡", "主唱加和声比器乐响多少", "同一批 0.1 s 段里，主唱与和声之和对其余分轨之和的 K 计权平均功率之差；Suno 把主唱和和声拆得不干净时看这个", source="自拟"),
    _m("vocal_to_mix_lu", "LU", "mix", "平衡", "主唱比整首低多少", "主唱积分响度减分轨之和的积分响度", source="r08 M02"),
    _m("bgv_to_lead_db", "dB", "mix", "平衡", "和声比主唱响多少", "和声在唱的段里，和声和主唱的 K 计权平均功率之差", source="自拟"),
    _m("vocal_masked_ratio", "0–1", "mix", "平衡", "主唱被伴奏盖住的时间占比", "主唱在唱的 0.1 s 帧里，2–5 kHz 伴奏电平高过（主唱 - 3 dB）的占比", source="r08 M20，频段改成 2–5 kHz"),
    _m("vocal_presence_margin_db", "dB", "mix", "平衡", "2–5 kHz 里主唱比伴奏高多少", "同一批帧的电平差中位数", source="自拟"),
    _m("kick_bass_overlap", "0–1", "mix", "低频", "底鼓和贝斯的频谱重叠", "鼓轨、贝斯轨 30–150 Hz 归一化功率谱逐点取小再求和；1 = 完全一样", source="自拟"),
    _m("kick_masked_ratio", "0–1", "mix", "低频", "底鼓响的时候贝斯也占着低频的时间占比", "鼓轨 40–120 Hz 在响的 20 ms 帧里，贝斯同频段不低于（鼓 - 3 dB）的占比", source="自拟"),
    _m("kick_bass_env_corr", "-1–1", "mix", "低频", "鼓和贝斯的低频包络相关", "40–120 Hz 的 20 ms 包络（dB）相关系数；高说明贝斯轨里可能有底鼓", source="r08 AI-BL-01"),
    _m("bass_duck_db", "dB", "mix", "低频", "底鼓一响贝斯让多少（负 = 让了）", "底鼓起音后 0–60 ms 的贝斯电平中位数减起音前 80–10 ms 的中位数", source="r08 M22"),
    _m("low_pair_corr_min", "-1–1", "mix", "低频", "两条轨在低频互相抵消得最厉害的一对", "40–200 Hz 零延时相关系数的最小值，只看低频不低于最响一条 25 dB 的轨", source="r08 AI-PH-01"),
    _m("low_pair_sum_gain_db", "dB", "mix", "低频", "那一对相加对相减的电平差", "小于 0 说明把其中一条反相再加反而更响", source="r08 M13"),
    _m("stems_residual_db", "dB", "mix", "对主混", "分轨之和减整曲剩多少（不对齐、不调增益）", "stems_build.residual_db；-60 以下是逐样本一致，-10 以上按另一个演绎看", source="r10 第 8.5 节第 3 条"),
    _m("stems_residual_fit_db", "dB", "mix", "对主混", "对齐延时、配好增益后剩多少", "先互相关找延时，再求最小二乘增益", source="r10 第 8.5 节第 3 条"),
    _m("stems_lag_ms", "ms", "mix", "对主混", "分轨之和比整曲晚多少", "互相关峰，±100 ms 内", source="r08 M12"),
    _m("stems_gain_db", "dB", "mix", "对主混", "分轨之和要乘多少才最像整曲", "最小二乘增益"),
    _m("stems_corr", "-1–1", "mix", "对主混", "分轨之和与整曲的波形相关", "对齐之后的相关系数"),
    _m("stems_chroma_corr", "-1–1", "mix", "对主混", "分轨之和与整曲的和声内容相关", "stems_build.chroma_corr", normal=(0.3, 1.0), source=_QC),
    _m("stem_rel_lu", "LU", "stem", "平衡", "这条轨比整首低多少", "分轨积分响度减分轨之和的积分响度", source="r08 M02"),
    _m("bleed_db", "dB", "stem", "串音", "这条轨里有多少是别的轨漏过来的（估计）",
       "和每条别的轨求互谱：相干部分（扣掉偶然相关，只计显著的频点）的功率除以本轨功率，取最大的一条；只认方向说得通的：别的轨在响的时候，本轨从来没有低过漏音应有的电平。方向定不了的看 shared_db", source="Welch 相干函数；方向判断自拟"),
    _m("shared_db", "dB", "stem", "串音", "这条轨里有多少成分同时出现在另一条轨里（不分谁漏给谁）",
       "同 bleed_db 的相干份额，不判方向，取最大的一条。本机那套 Suno 分轨量到 -5 到 -17：同一个声音被拆进了两条轨，或两条轨本来就在奏同一个东西", source="Welch 相干函数"),
    _m("mix_corr", "-1–1", "stem", "对主混", "这条轨和整曲的相关", "单声道互相关在 ±40 ms 内的峰值，带符号；负 = 极性相反", normal=(0.0, 1.0), source="r18 第 3 节"),
    _m("mix_lag_ms", "ms", "stem", "对主混", "这条轨比整曲晚多少", "同上，峰的位置；相关弱于 0.1 给空", source="r08 M12"),
    # ---- 两条轨
    _m("pair_lag_samples", "样本", "pair", "两轨", "a 比 b 晚多少样本", "互相关峰，±100 ms 内，抛物线插值到小数", source="r08 M12"),
    _m("pair_lag_ms", "ms", "pair", "两轨", "a 比 b 晚多少毫秒", "同上"),
    _m("pair_corr", "-1–1", "pair", "两轨", "对齐后的相关（带符号）", "峰值相关系数"),
    _m("pair_corr_zero", "-1–1", "pair", "两轨", "不对齐时的相关", "零延时相关系数"),
    _m("pair_polarity", "±1", "pair", "两轨", "极性：-1 = 反相", "峰值相关的符号；相关弱于 0.1 时给空"),
    _m("pair_gain_db", "dB", "pair", "两轨", "b 要乘多少才最像 a", "对齐后的最小二乘增益（取绝对值）"),
    _m("pair_residual_db", "dB", "pair", "两轨", "对齐、配增益、翻好极性后 a 里还剩多少不一样", "相对 a 的均方根"),
    _m("pair_low_sum_gain_db", "dB", "pair", "两轨", "40–200 Hz 相加对相减的电平差", "小于 0 = 反相相加更响", source="r08 M13"),
    _m("pair_env_corr", "-1–1", "pair", "两轨", "包络相关", "50 ms 均方根包络（dB）的相关；重新生成的分轨看这个，不看波形相关", source="r10 第 8.5 节第 9 条"),
    _m("pair_level_diff_lu", "LU", "pair", "两轨", "a 比 b 响多少", "积分响度之差；太短时用均方根"),
    # ---- 处理前后
    _m("gain_match_db", "dB", "compare", "前后", "为了等响，给处理后的版本加了多少增益", "处理前积分响度减处理后；太短时用均方根"),
    _m("align_lag_samples", "样本", "compare", "前后", "处理后比处理前晚多少样本", "互相关峰取整，比较前已移回", normal=(0, 0)),
    _m("null_residual_db", "dB", "compare", "前后", "等响、对齐后两版差多少", "差信号的均方根相对处理前；越低改得越少"),
    _m("consonant_loss_db", "dB", "compare", "前后", "辅音掉了多少（正 = 掉了）", "处理前判出的辅音帧（齿音帧和起唱前 40 ms 的无基频帧）里，2–5 kHz 电平差的中位数", roles=VOCALS, source="r12 第 7 节的护栏，频段自拟"),
    _m("midband_loss_db", "dB", "compare", "前后", "1–4 kHz 掉了多少（正 = 掉了）", "发声帧里该频段电平差的中位数", source="r12 第 7 节"),
    _m("below8k_diff_db", "dB", "compare", "前后", "8 kHz 以下动了多少", "差信号 8 kHz 以下的能量相对处理前；只修高频时应当很低", source="r10 第 8.5 节第 11 条"),
    _m("phrase_spread_change_lu", "LU", "compare", "前后", "一段里句和句、字和字的响度差变了多少（负 = 更平）", "0.4 s 响度减去本段中位数，10–90% 分位差，处理后减处理前；算哪些时刻由处理前定；没有段落时整条当一段", source="自拟"),
    _m("above8k_change_db", "dB", "compare", "前后", "8 kHz 以上的能量变化", "等响后该频段功率之比", source="r10 第 8.5 节第 11 条"),
    _m("spectral_distance", "无单位", "compare", "前后", "两版的频谱差多少（0 = 一样，越大改得越多）", "三种窗长、和声道与差声道，幅度差的比例加每个听觉频带的平均对数差；只说改动大小，不说哪版好", source="思路 auraloss，公式自写"),
    _m("delta_onset_corr", "−1 到 1", "compare", "前后", "拿走的东西和鼓头有没有关系", "每帧被拿走的比例和处理前起音强度的相关；接近 0 = 没关系，明显大于 0 = 鼓头被带走，明显小于 0 = 起音被抬了或拿走的是别处", source="思路 Deshimmer，公式自写"),
]
METRICS: dict[str, Metric] = {m.name: m for m in _LIST}
if len(METRICS) != len(_LIST):
    raise RuntimeError("METRICS 里有重名")


def applies(metric: str, role: str | None) -> bool:
    """这个指标适不适用于这个角色。没说角色时只给通用的。"""
    if METRICS[metric].group == "高频毛病":
        return role is None or role in WHOLE
    roles = METRICS[metric].roles
    return not roles or (role in roles)


# ====================================================================== 小工具
def _r(v, n: int = 2):
    if v is None:
        return None
    v = float(v)
    return round(v, n) if math.isfinite(v) else None


def _pdb(p, floor: float = EPS):
    """功率转 dB。"""
    return 10.0 * np.log10(np.maximum(p, floor))


def _frame_power(x: np.ndarray, n: int) -> np.ndarray:
    """不重叠的 n 样本一帧，各声道功率平均。"""
    k = x.shape[0] // n
    if k < 1:
        return np.zeros(0)
    y = x[: k * n]
    if y.ndim == 1:
        return np.mean(y.reshape(k, n) ** 2, axis=1)
    return np.mean([np.mean(y[:, c].reshape(k, n) ** 2, axis=1) for c in range(y.shape[1])], axis=0)


def _active(level_db: np.ndarray, rel: float = ACTIVE_REL_DB) -> np.ndarray:
    """哪些帧在发声：高于静音线，且离（非静音帧的）95% 分位不到 rel dB。"""
    ok = level_db > SILENCE_DB
    if not ok.any():
        return ok
    return ok & (level_db > np.percentile(level_db[ok], 95) - rel)


def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """布尔序列里每一段 True 的 [起, 止)。"""
    d = np.diff(np.concatenate([[0], np.asarray(mask, dtype=np.int8), [0]]))
    return np.flatnonzero(d == 1), np.flatnonzero(d == -1)


def _stft_power(x: np.ndarray, nfft: int, hop: int, chunk: int = 512):
    """逐块给出 (帧, 频点) 的单边功率谱，各声道平均；一帧各频点相加约等于加窗后的均方值。x 是 (n, ch)。"""
    n = x.shape[0]
    k = 1 + (n - nfft) // hop if n >= nfft else 0
    w = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(nfft) / nfft)).astype(np.float32)
    scale = 2.0 / (nfft * float(np.sum(w.astype(np.float64) ** 2)))
    for s in range(0, k, chunk):
        e = min(k, s + chunk)
        acc = None
        for c in range(x.shape[1]):
            seg = np.ascontiguousarray(x[s * hop: (e - 1) * hop + nfft, c], dtype=np.float32)
            fr = np.lib.stride_tricks.sliding_window_view(seg, nfft)[::hop] * w
            z = sfft.rfft(fr, axis=1)
            p = z.real ** 2 + z.imag ** 2
            acc = p if acc is None else acc + p
        yield s, acc * (scale / x.shape[1])


def _psd(x: np.ndarray, sr: int, nfft: int = 8192):
    """各声道功率平均的 Welch 谱 (频率, 每个频点的功率)。不足 1024 个样本给 None。"""
    n = x.shape[0]
    if n < 1024:
        return None
    nfft = min(nfft, n)
    acc, k = 0.0, 0
    for _, P in _stft_power(x, nfft, nfft // 2):
        acc = acc + P.sum(axis=0, dtype=np.float64)
        k += P.shape[0]
    return np.fft.rfftfreq(nfft, 1.0 / sr), acc / max(k, 1)


def _log_grid(f: np.ndarray, lo: float, hi: float, per_oct: int):
    """对数频率网格：中心频率和把线性频点平均进每一格的矩阵（频点 × 格）。窄于一个频点的格取两侧插值。"""
    k = int(math.floor(per_oct * math.log2(hi / lo))) + 1
    c = lo * 2.0 ** (np.arange(k) / per_oct)
    h = 2.0 ** (0.5 / per_oct)
    df = f[1] - f[0]
    W = np.zeros((f.size, k))
    for j, fc in enumerate(c):
        a, b = int(math.ceil(fc / h / df)), int(math.ceil(fc * h / df))
        if b - a >= 2:
            W[a: min(b, f.size), j] = 1.0 / (min(b, f.size) - a)
        else:
            p = min(fc / df, f.size - 1.000001)
            i = int(p)
            W[i, j], W[i + 1, j] = 1 - (p - i), p - i
    return c, W


def _corr(a: np.ndarray, b: np.ndarray) -> float | None:
    a, b = a - a.mean(), b - b.mean()
    d = math.sqrt(float(np.dot(a, a)) * float(np.dot(b, b)))
    return float(np.dot(a, b)) / d if d > 1e-14 * max(a.size, 1) else None


def _xcorr(a: np.ndarray, b: np.ndarray, sr: int, max_ms: float) -> tuple[float, float, float] | None:
    """整条互相关在 ±max_ms 内绝对值最大的位置。返回 (延时样本数，正 = a 晚；峰值相关；零延时相关)。"""
    n = min(a.shape[0], b.shape[0])
    if n < 16:
        return None
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    na, nb = math.sqrt(float(np.dot(a, a))), math.sqrt(float(np.dot(b, b)))
    if na < 1e-9 or nb < 1e-9:
        return None
    m = min(int(max_ms * sr / 1000), n - 1)
    size = sfft.next_fast_len(n + m + 1, real=True)
    c = sfft.irfft(sfft.rfft(a, size) * np.conj(sfft.rfft(b, size)), size)
    seg = np.concatenate([c[size - m:], c[: m + 1]]) / (na * nb) if m else c[:1] / (na * nb)
    return _peak_lag(seg, m)


def _peak_lag(seg: np.ndarray, m: int) -> tuple[float, float, float]:
    """seg 的下标 m 是零延时。零延时处已有峰值 98% 以上时按零延时算（周期信号的多个峰几乎一样高）。"""
    k = int(np.argmax(np.abs(seg)))
    if abs(seg[m]) >= 0.98 * abs(seg[k]):
        k = m
    lag, peak = float(k - m), float(seg[k])
    if 0 < k < seg.size - 1 and k != m:
        y0, y1, y2 = seg[k - 1], seg[k], seg[k + 1]
        den = y0 - 2 * y1 + y2
        if den != 0:
            d = float(np.clip(0.5 * (y0 - y2) / den, -0.5, 0.5))
            lag += d
            peak = float(y1 - 0.25 * (y0 - y2) * d)
    return lag, max(-1.0, min(1.0, peak)), float(seg[m])


def _shift(v: np.ndarray, lag: int) -> np.ndarray:
    """把 v 往前移 lag 个样本（lag > 0 = v 晚了），长度不变，空出来的补零。"""
    if lag == 0:
        return v
    out = np.zeros_like(v)
    if lag > 0:
        out[: v.shape[0] - lag] = v[lag:]
    else:
        out[-lag:] = v[: v.shape[0] + lag]
    return out


def _overlap(n: int, lag: int) -> slice:
    """移动 lag 之后两条信号都有内容的那一段（补零的边不拿来比）。"""
    return slice(max(0, -lag), n - max(0, lag))


def _norm_sections(sections, duration: float) -> list[dict]:
    """[{name, start_s, end_s}]；也收 fx_base 的 {name, start, end}。超出时长的截掉，短于 0.4 s 的不要。"""
    out = []
    for s in sections or []:
        a = float(s.get("start_s", s.get("start", 0.0)))
        b = s.get("end_s", s.get("end"))
        out.append({"name": str(s.get("name", "")), "start_s": max(0.0, a), "end_s": None if b is None else float(b)})
    out.sort(key=lambda s: s["start_s"])
    for i, s in enumerate(out):
        nxt = out[i + 1]["start_s"] if i + 1 < len(out) else duration
        s["end_s"] = min(duration, nxt if s["end_s"] is None else s["end_s"])
    return [s for s in out if s["end_s"] - s["start_s"] >= 0.4]


# ====================================================================== 响度
def k_power(x: np.ndarray, sr: int) -> np.ndarray:
    """K 计权后每 0.1 s 的功率（各声道相加，BS.1770 的 z）。滤波器系数取自 pyloudnorm。"""
    import pyloudnorm as pyln

    n = int(round(0.1 * sr))
    if x.shape[0] < n:
        return np.zeros(0)
    sos = np.array([np.concatenate([st.b, st.a]) / st.a[0] for st in pyln.Meter(sr)._filters.values()])
    dith = np.tile([1e-13, -1e-13], n // 2 + 1)[:n]  # -260 dB 的交替小数：数字静音段里滤波器不落进次正规数，否则慢几倍
    tot = 0.0
    for c in range(x.shape[1]):
        v = np.array(x[:, c], dtype=np.float64)
        v[: v.size // n * n].reshape(-1, n)[:] += dith
        tot = tot + _frame_power(signal.sosfilt(sos, v), n)
    return tot


def gated_lufs(kp: np.ndarray) -> float | None:
    """0.1 s 功率 → 积分响度：0.4 s 块、75% 重叠，-70 LUFS 绝对门和 -10 LU 相对门（BS.1770-4）。不足 0.4 s 或全在门下给 None。"""
    z = _slide(kp, 4)
    z = z[_lk(z) > -70.0]
    if not z.size:
        return None
    z = z[_lk(z) > _lk(z.mean()) - 10.0]
    return float(_lk(z.mean()))


def lufs_i(x, sr: int) -> float | None:
    """积分响度。短于 0.4 s、全静音、低于 -70 LUFS 给 None。和 pyloudnorm 相差在 0.05 LU 以内（见自测）。"""
    return gated_lufs(k_power(as2d(x), sr))


def _lk(p):
    return -0.691 + _pdb(p)


def phrase_spread_change(kb: np.ndarray, ka: np.ndarray, sections=None) -> float | None:
    """段内起伏变了多少。kb、ka 是处理前后的 0.1 s 功率。段和段之间的强弱差不算在内：骑行故意留着它，用整条的 lra_lu 会把留着的差当成没做到。"""
    b, a = _lk(_slide(kb, 4)), _lk(_slide(ka, 4))
    n = min(b.size, a.size)
    b, a = b[:n], a[:n]
    on = b > -60.0
    if not on.any():
        return None
    on &= b > np.percentile(b[on], 95) - VOCAL_ON_LU
    rb, ra = [], []
    for s, e in [(int(s["start_s"] * 10), int(s["end_s"] * 10)) for s in sections or []] or [(0, n)]:
        m = np.zeros(n, dtype=bool)
        m[s:e] = True
        m &= on
        if m.sum() >= 20:
            rb.append(b[m] - np.median(b[m]))
            ra.append(a[m] - np.median(a[m]))
    if not rb:
        return None
    w = lambda v: float(np.subtract(*np.percentile(np.concatenate(v), [90, 10])))  # noqa: E731
    return w(ra) - w(rb)


def _slide(p: np.ndarray, k: int) -> np.ndarray:
    """k 格滑动平均（只要完整的窗）。"""
    if p.size < k:
        return np.zeros(0)
    c = np.concatenate([[0.0], np.cumsum(p)])
    return (c[k:] - c[:-k]) / k


def _loudness_range(short: np.ndarray) -> float | None:
    v = short[short > -70.0]
    if v.size < 2:
        return None
    v = v[v > _pdb(np.mean(10 ** (v / 10))) - 20.0]
    return float(np.percentile(v, 95) - np.percentile(v, 10)) if v.size >= 2 else None


# ====================================================================== 瑕疵
def _clip_mask(x: np.ndarray) -> np.ndarray:
    """哪些样本落在削平的波峰里（任一声道）。判据见 METRICS['clip_runs']。"""
    lsb = 1.0 / 32768.0
    out = np.zeros(x.shape[0], dtype=bool)
    for c in range(x.shape[1]):
        for sign in (1.0, -1.0):
            v = sign * x[:, c]
            top = float(v.max()) if v.size else 0.0
            if top < 0.01:
                continue
            tol = max(1.5 * lsb, 1e-4 * top)
            s, e = _runs(v >= top - tol)
            keep = (e - s) >= 3
            s, e = s[keep], e[keep]
            if not s.size:
                continue
            left = np.where(s > 0, top - v[np.maximum(s - 1, 0)], 0.0)
            right = np.where(e < v.size, top - v[np.minimum(e, v.size - 1)], 0.0)
            for a, b in zip(s[np.maximum(left, right) >= 8 * tol], e[np.maximum(left, right) >= 8 * tol]):
                out[a:b] = True
    return out


def find_clicks(x: np.ndarray, sr: int, k: float = 12.0) -> list[float]:
    """咔哒的位置（秒）。判据见 METRICS['click_count']。"""
    n = x.shape[0]
    blk = max(16, int(0.01 * sr))
    if n < 4 * blk:
        return []
    guard, look, width = max(2, int(0.0005 * sr)), int(0.005 * sr), int(0.001 * sr)
    hits: list[int] = []
    for c in range(x.shape[1]):
        e = np.abs(np.diff(x[:, c], n=2, prepend=[x[0, c]] * 2))
        m = n // blk
        med = np.median(e[: m * blk].reshape(m, blk), axis=1) / 0.6745
        med = ndimage.maximum_filter1d(med, 3)
        thr = np.maximum(k * np.repeat(med, blk), 1e-3)
        thr = np.concatenate([thr, np.full(n - thr.size, thr[-1])])
        idx = np.flatnonzero(e > thr)
        if not idx.size:
            continue
        cut = np.flatnonzero(np.diff(idx) > width) + 1
        starts, ends = idx[np.concatenate([[0], cut])], idx[np.concatenate([cut - 1, [idx.size - 1]])]
        ok = (ends - starts) <= width
        for a, b in zip(starts[ok], ends[ok]):
            pk = float(e[a: b + 1].max())
            pre, post = e[max(0, a - look): max(0, a - guard)], e[b + 1 + guard: b + 1 + look]
            if not pre.size or not post.size:
                continue  # 文件头尾看不到两侧，不判
            if pk >= 4.0 * max(float(pre.max()), float(post.max())):
                hits.append(int(a))
    hits.sort()
    out: list[int] = []
    for h in hits:
        if not out or h - out[-1] > width:
            out.append(h)
    return [h / sr for h in out]


# ====================================================================== 频谱
def band_shares(f, p) -> dict[str, float]:
    tot = float(p[(f >= 20) & (f < 20000)].sum())
    return {k: float(_pdb(p[(f >= lo) & (f < hi)].sum() / tot, 1e-12)) for k, (lo, hi) in BANDS.items()} if tot > EPS else {}


def band_shape(shares: dict[str, float]) -> dict[str, float]:
    """每倍频程能量（dB），减去 150 Hz–10 kHz 五段的均值：和响度、总能量无关的形状。"""
    d = {k: v - 10 * math.log10(math.log2(BANDS[k][1] / BANDS[k][0])) for k, v in shares.items()}
    ref = float(np.mean([d[k] for k in SHAPE_REF_BANDS]))
    return {k: v - ref for k, v in d.items()}


def hf_edge(f: np.ndarray, p: np.ndarray, sr: int) -> dict:
    """高频上沿和截断。返回 cutoff_hz、cliff_db、cliff_db_oct、has_cliff。"""
    c, W = _log_grid(f, 1000.0, 0.985 * sr / 2, 24)
    g = _pdb(p @ W)
    best, bi, pre_lv, post_lv = 0.0, None, 0.0, 0.0
    idx = np.arange(g.size)
    for i in range(8, g.size - 3):
        post = g[i + 2: i + 6]
        if post.size < 2:
            break
        pre = g[i - 4: i]
        k0 = max(0, i - 24)
        slope = min(0.0, float(np.polyfit(idx[k0:i], g[k0:i], 1)[0]))
        dist = (i + 2 + (post.size - 1) / 2) - (i - 2.5)
        drop = float(pre.mean() - post.mean()) + slope * dist
        if drop > best:
            best, bi, pre_lv, post_lv = drop, i, float(pre.mean()), float(post.mean())
    if bi is not None and best >= CLIFF_MIN_DB:
        s = _pdb(ndimage.uniform_filter1d(p, 7))
        m = (f >= c[bi - 4]) & (f <= c[min(bi + 6, c.size - 1)])
        ff, ss = f[m], s[m]
        depth = pre_lv - post_lv

        def cross(dv):
            hit = np.flatnonzero(ss < pre_lv - dv)
            return float(ff[hit[0]]) if hit.size else float(ff[-1])

        f1, f2 = cross(0.2 * depth), cross(0.8 * depth)
        width = max(math.log2(max(f2, f1 + (f[1] - f[0])) / f1), 1e-6)
        return {"cutoff_hz": cross(min(6.0, 0.5 * depth)), "cliff_db": best, "cliff_db_oct": 0.6 * depth / width, "has_cliff": True}
    c2, W2 = _log_grid(f, 100.0, 0.985 * sr / 2, 12)
    g2 = _pdb(p @ W2)
    above = np.flatnonzero(g2 > g2.max() - EXTENT_DB)
    return {"cutoff_hz": float(c2[above[-1]]) if above.size else None, "cliff_db": best, "cliff_db_oct": None, "has_cliff": False}


def _resonances(x: np.ndarray, sr: int) -> dict | None:
    """固定频率的突起（120 Hz–12 kHz）和 5 kHz 以上的细线。帧数不够（约 3 s 以下）给 None。"""
    nfft, hop = 8192, 4096
    k = 1 + (x.shape[0] - nfft) // hop if x.shape[0] >= nfft else 0
    if k < 30:
        return None
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    c, W = _log_grid(f, 120.0, min(12000.0, 0.45 * sr), 24)
    W = sparse.csr_matrix(W.T.astype(np.float32))
    hi = f >= 4500.0
    hi &= f <= min(19000.0, sr / 2 - 500)
    G, H, T = [], [], []
    for _, P in _stft_power(x, nfft, hop, 256):
        G.append((W @ P.T).T)
        H.append(P[:, hi])
        T.append(P.sum(axis=1))
    lv = _pdb(np.concatenate(T))
    on = _active(lv)
    if on.sum() < 30:
        return None
    G = _pdb(ndimage.uniform_filter1d(np.concatenate(G), 4, axis=0, mode="nearest")[on])
    ex = np.percentile(G - ndimage.median_filter(G, size=(1, 25), mode="nearest"), 25, axis=0)
    pk, _ = signal.find_peaks(ex, height=RES_MIN_DB)
    peaks = []
    for i in pk:
        a = b = i
        while a > 0 and ex[a] > ex[i] - 3:
            a -= 1
        while b < ex.size - 1 and ex[b] > ex[i] - 3:
            b += 1
        peaks.append({"hz": _r(c[i], 0), "prominence_db": _r(ex[i], 1), "q": _r(c[i] / max(c[b] - c[a], 1e-9), 1)})
    peaks.sort(key=lambda d: -d["prominence_db"])
    # 细线：中位数谱减邻域中位数
    fh = f[hi]
    med = _pdb(np.median(np.concatenate(H)[on], axis=0))
    e = med - ndimage.median_filter(med, size=61, mode="nearest")
    e[med < med.max() - 80] = 0.0
    use = fh >= 5000.0
    e = np.where(use, e, 0.0)
    rk, _ = signal.find_peaks(e, height=RING_MIN_DB, distance=5)
    rings = sorted(({"hz": _r(fh[i], 0), "prominence_db": _r(e[i], 1)} for i in rk), key=lambda d: -d["prominence_db"])
    return {"peaks": peaks, "max_db": float(ex.max()), "rings": rings, "ring_max_db": float(e.max()) if e.size else 0.0}


# ====================================================================== 立体声
def _stereo(x: np.ndarray, sr: int) -> tuple[dict, dict]:
    from analyze_audio import OCTAVE

    out: dict = {}
    L, R = x[:, 0], x[:, 1]
    pl, pr = float(np.mean(L * L)), float(np.mean(R * R))
    pm, ps = float(np.mean((L + R) ** 2)) / 4, float(np.mean((L - R) ** 2)) / 4
    if pl + pr < EPS:
        return {}, {}
    out["stereo_corr"] = _r(_corr(L, R), 3)
    out["width_db"] = _r(max(-120.0, min(120.0, float(_pdb(ps) - _pdb(pm)))))
    out["balance_db"] = _r(max(-120.0, min(120.0, float(_pdb(pr) - _pdb(pl)))))
    out["mono_fold_loss_db"] = _r(max(0.0, min(120.0, float(_pdb((pl + pr) / 2) - _pdb(pm)))))
    # 分窗相关
    n = int(0.4 * sr)
    k = x.shape[0] // n
    if k >= 3:
        l, r = L[: k * n].reshape(k, n), R[: k * n].reshape(k, n)
        ll, rr, lr = (l * l).sum(1), (r * r).sum(1), (l * r).sum(1)
        lv = _pdb((ll + rr) / (2 * n))
        on = _active(lv) & (np.minimum(ll, rr) > 1e-9)
        if on.any():
            cw = lr[on] / np.sqrt(ll[on] * rr[on])
            out["stereo_corr_p5"] = _r(np.percentile(cw, 5), 3)
            out["neg_corr_ratio"] = _r(float((cw < 0).mean()), 3)
    # 低频
    if x.shape[0] >= int(0.5 * sr):
        lo = signal.sosfilt(signal.butter(4, LOW_HZ, fs=sr, output="sos"), x, axis=0)
        pw = float(np.mean(lo ** 2))
        if _pdb(pw) > _pdb((pl + pr) / 2) - 40:
            out["low_corr"] = _r(_corr(lo[:, 0], lo[:, 1]), 3)
            out["low_width_db"] = _r(max(-120.0, min(120.0, float(_pdb(np.mean((lo[:, 0] - lo[:, 1]) ** 2)) - _pdb(np.mean((lo[:, 0] + lo[:, 1]) ** 2))))))
    detail: dict = {}
    if x.shape[0] >= 8192:
        f, C, _, _ = _cross_spectra([L, R], sr, 8192)
        pL, pR, cLR = np.real(C[:, 0, 0]), np.real(C[:, 1, 1]), C[:, 0, 1]
        pM, pS = np.maximum(pL + pR + 2 * np.real(cLR), 0) / 4, np.maximum(pL + pR - 2 * np.real(cLR), 0) / 4
        # 各倍频程带折成单声道掉多少（和 analyze_audio.stereo_info 同一算法：比最响的带低 50 dB 以上的带不看）
        bands = [(fc, (f >= fc / 2 ** 0.5) & (f < fc * 2 ** 0.5)) for fc in OCTAVE if fc * 2 ** 0.5 <= sr / 2]
        ref = {fc: float((pL[b] + pR[b]).sum()) / 2 for fc, b in bands}
        loss = {fc: float(_pdb(ref[fc]) - _pdb(pM[b].sum())) for fc, b in bands if ref[fc] > max(ref.values()) * 1e-5}
        if loss:
            worst = max(loss, key=loss.get)
            out["mono_fold_worst_db"], out["mono_fold_worst_hz"] = _r(max(0.0, min(60.0, loss[worst]))), worst
            detail["mono_fold_by_octave_db"] = {str(k): _r(max(0.0, min(60.0, v))) for k, v in loss.items()}
        # 左右延时：分段互谱平均后变回时域
        w = np.ones(f.size)
        w[1:-1] = 2.0
        nrm = math.sqrt(float((w * pL).sum()) * float((w * pR).sum()))
        if nrm > 1e-18:
            m = int(0.03 * sr)
            cc = np.fft.irfft(cLR) * 8192 / nrm
            seg = np.concatenate([cc[-m:], cc[: m + 1]])
            seg = seg / np.maximum(1 - np.abs(np.arange(-m, m + 1)) / 8192, 0.5)  # 窗错开造成的压低，粗略补回
            lag, pk, z = _peak_lag(seg, m)
            out["lr_lag_ms"] = _r(lag / sr * 1000, 3) if abs(pk) > abs(z) + 0.05 and abs(pk) > 0.3 else 0.0
            detail["lr_peak_corr"] = _r(pk, 3)
        # 立体声的类型（r08 AI-ST-01）
        def sm(lo_hz, hi_hz):
            b = (f >= lo_hz) & (f < hi_hz)
            return float(_pdb(pS[b].sum(), 1e-14) - _pdb(pM[b].sum(), 1e-14))

        detail["width_mid_db"], detail["width_high_db"] = _r(sm(500, 5000)), _r(sm(5000, 16000))
        corr = out["stereo_corr"] if out["stereo_corr"] is not None else 1.0
        if corr > 0.98 and out["width_db"] < -25:
            kind = "实际单声道"
        elif out.get("lr_lag_ms") and 1.0 <= abs(out["lr_lag_ms"]) <= 30.0:
            kind = "延迟式展宽"
        elif corr < 0.5 and abs(out["balance_db"]) < 1.5:
            kind = "去相关式展宽"
        elif sm(5000, 16000) - sm(500, 5000) > 10:
            kind = "只有高频有侧声道"
        else:
            kind = "普通立体声"
        detail["stereo_kind"] = kind
    return out, detail


# ====================================================================== 瞬态、空间
def find_onsets(x: np.ndarray, sr: int) -> np.ndarray:
    """起音时刻（秒）。频谱通量用 sac_compat.onset_envelope；先把发声段调到 -20 dBFS，再挑突出量够的峰，这样轻的轨和响的轨口径一样。
    突出量的下限取包络中位数的 0.7 倍：平稳噪声自己的起伏到不了。软起音的铺底、窄频带的贝斯会偏低。"""
    from sac_compat import onset_envelope, resample

    mono = x.mean(axis=1) if x.shape[1] == 1 or np.mean((x[:, 0] + x[:, 1]) ** 2) > 0.05 * np.mean(x ** 2) else x[:, 0]
    y = np.asarray(resample(mono.astype(np.float32), sr, 22050), dtype=np.float32)
    lv = _pdb(_frame_power(y.astype(np.float64), 1102))
    on = _active(lv)
    if not on.any():
        return np.zeros(0)
    y = y * db2lin(-20.0 - float(_pdb(np.mean(10 ** (lv[on] / 10)))))
    env = onset_envelope(y, 22050, n_fft=1024, hop=128).astype(np.float64)
    fps = 22050 / 128
    act = on[np.minimum((np.arange(env.size) / fps / 0.05).astype(int), on.size - 1)]
    if act.sum() < 20:
        return np.zeros(0)
    need = max(0.25 * float(np.percentile(env[act], 99)), 0.7 * float(np.median(env[act])), 0.04)
    pk, _ = signal.find_peaks(env, prominence=need, distance=max(1, int(0.05 * fps)))
    return (pk + 4.0) / fps  # 通量在新的能量刚进窗时就升高，比真正的起音早约半窗（23 ms = 4 帧）


def _transients(x: np.ndarray, sr: int) -> dict:
    out = {"onset_density_hz": None, "transient_index_db": None}
    dur = x.shape[0] / sr
    if dur < 1.0:
        return out
    t = find_onsets(x, sr)
    out["onset_density_hz"] = _r(len(t) / dur, 2)
    n = max(1, int(round(0.001 * sr)))
    p = _frame_power(x, n)
    step = n / sr
    v = []
    for s in t:
        i = max(0, int((s - 0.03) / step))
        seg = p[i: int((s + 0.04) / step)]
        if seg.size < 10:
            continue
        five = _slide(seg, 5)
        k = i + int(np.argmax(five)) + 5  # 起音的 5 ms 结束的位置
        body = p[k + 15: k + 115]
        if body.size == 100 and five.max() > 1e-8:
            v.append(min(40.0, float(_pdb(five.max()) - _pdb(body.mean(), 1e-12))))
    if len(v) >= 3:
        out["transient_index_db"] = _r(float(np.median(v)))
    return out


def _release_tails(x: np.ndarray, sr: int) -> dict:
    """收声之后的衰减：RT60 估计和 0.1–0.2 s 处剩下的电平。"""
    p = _frame_power(x, int(round(0.01 * sr)))
    e = _pdb(p, 1e-12)
    out = {"reverb_tail_s": None, "reverb_level_db": None, "release_points": 0}
    ok = e > SILENCE_DB
    if e.size < 60 or not ok.any():
        return out
    on = e > max(np.percentile(e[ok], 95) - 20.0, SILENCE_DB)
    rt, lv, i = [], [], 20
    while i < e.size - 36:
        if on[i - 20: i].all():
            before = float(_pdb(p[i - 20: i].mean(), 1e-12))
            after = e[i + 5: i + 35]
            if e[i] <= e[i - 1] and e[i + 5] < before - 3 and after.max() < before - 3 and p[i + 10: i + 35].mean() < p[i - 20: i].mean() / 4:
                lv.append(max(-60.0, float(_pdb(p[i + 10: i + 20].mean(), 1e-12)) - before))
                use = after > -75.0
                k = int(np.argmin(use)) if not use.all() else after.size
                if k >= 10:
                    tt = np.arange(k) * 0.01
                    b, a = np.polyfit(tt, after[:k], 1)
                    if b < -10 and np.std(after[:k] - (a + b * tt)) < 3.0:
                        rt.append(min(10.0, 60.0 / -b))
                i += 35
                continue
        i += 1
    out["release_points"] = len(lv)
    if len(lv) >= 3:
        out["reverb_level_db"] = _r(float(np.median(lv)), 1)
    if len(rt) >= 3:
        out["reverb_tail_s"] = _r(float(np.median(rt)), 2)
    return out


# ====================================================================== 人声
def track_f0(mono: np.ndarray, sr: int, fmin: float = 65.0, fmax: float = 1100.0, hop_s: float = 0.01) -> tuple[np.ndarray, np.ndarray]:
    """YIN 基频（10 ms 一帧）。返回 (f0，无基频是 nan；非周期度 0–1)。帧 i 的中心在 i*hop_s + 约 20 ms。

    算法出自 de Cheveigné 和 Kawahara, YIN, JASA 111(4), 2002：差分函数、累积均值归一、绝对阈值、抛物线插值。
    差分函数用 FFT 求互相关，积分窗 25 ms。之后做短段剔除和八度跳变修正（自拟）。"""
    q = max(1, int(round(sr / 24000)))
    y = signal.resample_poly(np.asarray(mono, dtype=np.float64), 1, q) if q > 1 else np.asarray(mono, dtype=np.float64)
    s2 = sr / q
    tmax, tmin = int(math.ceil(s2 / fmin)) + 1, max(2, int(s2 / fmax))
    w = int(round(0.025 * s2))
    flen, hop = w + tmax, hop_s * s2
    k = int((y.size - flen) // hop) + 1 if y.size >= flen else 0
    f0, ap = np.full(max(k, 0), np.nan), np.ones(max(k, 0))
    if k < 1:
        return f0, ap
    size = sfft.next_fast_len(flen + w, real=True)
    starts = np.round(np.arange(k) * hop).astype(int)
    view = np.lib.stride_tricks.sliding_window_view(y, flen)
    tau = np.arange(1, tmax + 1)
    for s in range(0, k, 1024):
        fr = view[starts[s: s + 1024]]
        fr = fr - fr.mean(axis=1, keepdims=True)
        r = sfft.irfft(np.conj(sfft.rfft(fr[:, :w], size, axis=1)) * sfft.rfft(fr, size, axis=1), size, axis=1)[:, : tmax + 1]
        cs = np.concatenate([np.zeros((fr.shape[0], 1)), np.cumsum(fr ** 2, axis=1)], axis=1)
        en = cs[:, w: w + tmax + 1] - cs[:, : tmax + 1]
        d = np.maximum(en[:, :1] + en - 2 * r, 0.0)
        cm = np.cumsum(d[:, 1:], axis=1)
        nd = np.ones_like(d)
        nd[:, 1:] = d[:, 1:] * tau / np.maximum(cm, 1e-18)
        mid = nd[:, tmin: tmax]
        dip = (mid < nd[:, tmin - 1: tmax - 1]) & (mid <= nd[:, tmin + 1: tmax + 1]) & (mid < 0.15)
        first = np.where(dip.any(axis=1), dip.argmax(axis=1), mid.argmin(axis=1)) + tmin
        ii = np.arange(fr.shape[0])
        val = nd[ii, first]
        a, b, c = d[ii, first - 1], d[ii, first], d[ii, np.minimum(first + 1, tmax)]
        den = a - 2 * b + c
        sh = np.where(np.abs(den) > 1e-18, 0.5 * (a - c) / np.where(np.abs(den) > 1e-18, den, 1.0), 0.0)
        f = s2 / (first + np.clip(sh, -0.5, 0.5))
        good = (val < 0.25) & (en[:, 0] / w > 1e-7)
        f0[s: s + 1024] = np.where(good, f, np.nan)
        ap[s: s + 1024] = np.clip(val, 0, 1)
    return _clean_f0(f0), ap


def _clean_f0(f0: np.ndarray) -> np.ndarray:
    """短于 5 帧的有声段去掉；段内离中位数正好差一个八度的帧搬回来。"""
    out = f0.copy()
    s, e = _runs(np.isfinite(out))
    for a, b in zip(s, e):
        if b - a < 5:
            out[a:b] = np.nan
            continue
        c = 1200 * np.log2(out[a:b])
        ref = ndimage.median_filter(c, size=min(31, (b - a) // 2 * 2 + 1), mode="nearest")
        jump = np.round((c - ref) / 1200.0)
        fix = (jump != 0) & (np.abs(c - ref - 1200 * jump) < 120)
        out[a:b] = np.where(fix, 2 ** ((c - 1200 * jump) / 1200), out[a:b])
    return out


def _notes(f0: np.ndarray, hop_s: float) -> list[tuple[int, int]]:
    """把基频切成音：平滑后的音高 50 ms 内变化超过 60 音分的地方断开；只要 0.2 s 以上的。"""
    out = []
    s, e = _runs(np.isfinite(f0))
    for a, b in zip(s, e):
        if (b - a) * hop_s < 0.2:
            continue
        c = 1200 * np.log2(f0[a:b])
        m = ndimage.uniform_filter1d(ndimage.median_filter(c, size=15, mode="nearest"), 9, mode="nearest")
        g = np.zeros(m.size)
        g[2:-3] = np.abs(m[5:] - m[:-5])
        ns, ne = _runs(g < 60)
        out += [(a + i, a + j) for i, j in zip(ns, ne) if (j - i) * hop_s >= 0.2]
    return out


def pitch_stats(f0: np.ndarray, hop_s: float = 0.01) -> dict:
    """音准和颤音的统计。只报事实：对最近半音的偏差大，可能是走音，也可能是滑音、蓝调音。"""
    out = {k: None for k in ("tuning_offset_cents", "pitch_dev_cents", "pitch_dev_p90_cents", "vibrato_ratio", "vibrato_rate_hz", "vibrato_depth_cents")}
    out["notes"] = 0
    notes = _notes(f0, hop_s)
    out["notes"] = len(notes)
    if not notes:
        return out
    cen, wt = [], []
    for a, b in notes:
        t = max(1, int((b - a) * 0.2))
        cen.append(float(np.median(1200 * np.log2(f0[a + t: b - t] / 440.0))))
        wt.append(b - a)
    cen, wt = np.array(cen), np.array(wt, dtype=float)
    z = np.sum(wt * np.exp(2j * np.pi * cen / 100.0)) / wt.sum()
    off = float(np.angle(z)) / (2 * np.pi) * 100.0
    dev = np.abs((cen - off + 50.0) % 100.0 - 50.0)
    out.update(tuning_offset_cents=_r(off, 1), pitch_dev_cents=_r(np.median(dev), 1), pitch_dev_p90_cents=_r(np.percentile(dev, 90), 1))
    rate, depth, long_ = [], [], 0
    for a, b in notes:
        n = b - a
        if n * hop_s < 0.7:
            continue
        long_ += 1
        c = signal.detrend(1200 * np.log2(f0[a:b]))
        w = np.hanning(n)
        size = 4096
        sp = np.abs(np.fft.rfft(c * w, size)) * 2 / w.sum()
        fr = np.fft.rfftfreq(size, hop_s)
        band = (fr >= 3.5) & (fr <= 9.0)
        i = int(np.argmax(np.where(band, sp, 0)))
        half = 2.0 / (n * hop_s)  # 汉宁窗主瓣的半宽
        near = np.abs(fr - fr[i]) <= half
        wide = (fr >= 1.0) & (fr <= 20.0)
        if sp[i] >= 20.0 and sp[i] >= sp[i - 1] and sp[i] >= sp[i + 1] and float((sp[near] ** 2).sum()) >= 0.5 * float((sp[wide | near] ** 2).sum()):
            rate.append(float(fr[i]))
            depth.append(float(sp[i]))
    if long_:
        out["vibrato_ratio"] = _r(len(rate) / long_, 3)
        if rate:
            out["vibrato_rate_hz"], out["vibrato_depth_cents"] = _r(np.median(rate), 2), _r(np.median(depth), 1)
    out["long_notes"] = long_
    return out


def _vocal_frames(x: np.ndarray, sr: int) -> dict | None:
    """人声用的逐帧量（10 ms 一帧，窗 1024）：各频带电平、谱平坦度、基频、齿音帧。不足 1 s 或全静音给 None。"""
    nfft = 1024 if sr <= 50000 else 2048
    hop = int(round(0.01 * sr))
    if x.shape[0] < sr:
        return None
    f = np.fft.rfftfreq(nfft, 1.0 / sr)

    def sel(lo, hi):
        return (f >= lo) & (f < min(hi, sr / 2))

    b_all, b_sib, b_ref, b_con, b_flat = sel(40, 20000), sel(*SIB_HZ), sel(*SIB_REF_HZ), sel(*CONSONANT_HZ), sel(1000, 8000)
    cols: dict[str, list] = {k: [] for k in ("all", "sib", "ref", "con", "flat")}
    top = []
    for _, P in _stft_power(x, nfft, hop):
        cols["all"].append(P[:, b_all].sum(1))
        cols["sib"].append(P[:, b_sib].sum(1))
        cols["ref"].append(P[:, b_ref].sum(1))
        cols["con"].append(P[:, b_con].sum(1))
        q = P[:, b_flat].astype(np.float64) + 1e-18
        cols["flat"].append(np.exp(np.mean(np.log(q), axis=1)) / q.mean(axis=1))
        top.append(P[:, sel(3000, 14000)])
    d = {k: (np.concatenate(v) if k == "flat" else _pdb(np.concatenate(v))) for k, v in cols.items()}
    act = _active(d["all"], 40.0)
    if not act.any():
        return None
    mono = x.mean(axis=1)
    f0, ap = track_f0(mono, sr)
    n = min(act.size, f0.size)
    # 两边的帧中心差约 10 ms（YIN 的窗长 40 ms、谱的窗长 21 ms），把基频往后挪一帧对齐
    f0a = np.full(act.size, np.nan)
    f0a[1:n] = f0[: n - 1]
    f0a[~act] = np.nan
    voiced = np.isfinite(f0a)
    sib = act & ~voiced & (d["sib"] > d["ref"])
    if sib.any():
        sib &= d["sib"] > np.percentile(d["sib"][act], 95) - 15
    sib = ndimage.binary_closing(sib, np.ones(3))
    s, e = _runs(sib)
    keep = np.zeros_like(sib)
    ev = []
    for a, b in zip(s, e):
        if 3 <= b - a <= 40:
            keep[a:b] = True
            ev.append((a, b))
    d.update(active=act, f0=f0a, voiced=voiced, sib_mask=keep, sib_events=ev, hop_s=hop / sr, freqs=f, nfft=nfft)
    if keep.any():
        q = np.concatenate(top)[keep].astype(np.float64)
        d["sib_spectrum"] = (q / np.maximum(q.sum(axis=1, keepdims=True), EPS)).mean(axis=0)  # 每帧先归一，不让最响的几下说了算
        d["sib_freqs"] = f[sel(3000, 14000)]
    return d


def _vocal(x: np.ndarray, sr: int) -> tuple[dict, dict, dict | None]:
    m: dict = {}
    fr = _vocal_frames(x, sr)
    if fr is None:
        return m, {}, None
    dur, hop = x.shape[0] / sr, fr["hop_s"]
    v, lv = fr["voiced"], fr["all"]
    detail: dict = {}
    m["sibilance_ratio_db"] = _r(np.percentile(fr["sib"][fr["active"]], 95) - np.percentile(lv[fr["active"]], 95), 1)
    m["f0_voiced_ratio"] = _r(float(v.sum()) / float(fr["active"].sum()), 3)
    if v.sum() >= 10:
        f0 = fr["f0"][v]
        m["f0_median_hz"], m["f0_low_hz"], m["f0_high_hz"] = (_r(np.percentile(f0, q), 1) for q in (50, 5, 95))
        ps = pitch_stats(fr["f0"], hop)
        detail["notes"], detail["long_notes"] = ps.pop("notes"), ps.pop("long_notes", 0)
        m.update(ps)
        vl = float(np.median(lv[v]))
        detail["voiced_level_dbfs"] = _r(vl, 1)
        # 齿音
        sib = fr["sib_mask"]
        m["sibilance_per_min"] = _r(len(fr["sib_events"]) / dur * 60, 1)
        if sib.sum() >= 5:
            m["ess_to_vowel_db"] = _r(np.median(lv[sib]) - vl, 1)
            c, W = _log_grid_on(fr["sib_freqs"], 3000.0, 13500.0, 12, 1 / 3)
            g = _pdb(fr["sib_spectrum"] @ W)
            m["sibilance_hz"] = _r(c[int(np.argmax(g))], 0)
            pk, _ = signal.find_peaks(np.pad(g, 1, constant_values=-200.0), prominence=1.5)
            detail["sibilance_peaks"] = [{"hz": _r(c[i - 1], 0), "rel_db": _r(g[i - 1] - g.max(), 1)} for i in pk]
        # 气口：两句之间，紧挨着起唱的那一段
        st, en = _runs(ndimage.binary_closing(np.pad(v, 3), np.ones(5))[3:-3])
        br = []
        for i, s in enumerate(st):
            lo = en[i - 1] if i else 0
            if (s - lo) * hop < 0.2:
                continue
            seg = np.zeros(s - lo, dtype=bool)
            z = slice(lo, s)
            seg |= (lv[z] < vl - 8) & (lv[z] > vl - 45) & (lv[z] > -75) & (fr["flat"][z] > 0.15) & ~sib[z]
            seg = ndimage.binary_closing(seg, np.ones(3))
            a, b = _runs(seg)
            for p, q in zip(a[::-1], b[::-1]):
                if 0.1 <= (q - p) * hop <= 0.7 and (seg.size - q) * hop <= 0.25:
                    br.append((lo + p, lo + q))
                    break
        m["breath_count"] = len(br)
        if br:
            m["breath_level_db"] = _r(np.median([np.median(lv[a:b]) for a, b in br]) - vl, 1)
            detail["breath_times_s"] = [_r(a * hop, 2) for a, _ in br][:60]
        # 爆破音
        sos = signal.butter(4, 70.0, fs=sr, output="sos")
        low = _pdb(np.mean([_frame_power(signal.sosfiltfilt(sos, x[:, c]), int(round(0.01 * sr))) for c in range(x.shape[1])], axis=0), 1e-12)
        k = min(low.size, v.size)
        base = float(np.median(low[:k][v[:k]])) if v[:k].any() else -120.0
        pk, _ = signal.find_peaks(low[:k], height=max(base + 12, -55.0), distance=8)
        pl = []
        for i in pk:
            a = b = i
            while a > 0 and low[a] > low[i] - 6:
                a -= 1
            while b < k - 1 and low[b] > low[i] - 6:
                b += 1
            if 1 <= b - a - 1 <= 15 and low[i] > lv[i] - 8:
                pl.append(i)
        m["plosive_count"] = len(pl)
        detail["plosive_times_s"] = [_r(i * 0.01, 2) for i in pl][:40]
    return m, detail, fr


def _log_grid_on(f: np.ndarray, lo: float, hi: float, per_oct: int, width_oct: float):
    """给一段不从 0 开始的频点做带宽为 width_oct 的对数网格平均。"""
    c = lo * 2.0 ** (np.arange(int(per_oct * math.log2(hi / lo)) + 1) / per_oct)
    h = 2.0 ** (width_oct / 2)
    W = np.stack([((f >= x / h) & (f < x * h)).astype(float) for x in c], axis=1)
    return c, W / np.maximum(W.sum(axis=0), 1)


# ====================================================================== 单轨
def measure_track(x, sr: int, role: str | None = None, sections=None, targets: dict | None = None) -> dict:
    """量一条轨或一首整曲。x 是 (n,) 或 (n, 1|2)。role 决定要不要量人声那一组；targets 给了才有 band_*_dev_db。

    返回 {role, sample_rate, channels, duration_s, metrics, detail, skipped, sections}。量不出来的指标是 None，原因在 skipped。"""
    x = as2d(x)
    sr = int(sr)
    if x.shape[1] > 2:
        raise ValueError(f"只量单声道和立体声，现在是 {x.shape[1]} 声道")
    if not np.all(np.isfinite(x)):
        raise ValueError("信号里有非有限数")
    role = str(role).strip().lower() if role else None
    n = x.shape[0]
    dur = n / sr
    m: dict = {k: None for k, d in METRICS.items() if d.scope == "track" and applies(k, role)}
    skipped: dict[str, str] = {}
    detail: dict = {}
    res = {"tool": "post_measure.measure_track", "version": VERSION, "role": role, "sample_rate": sr, "channels": int(x.shape[1]),
           "duration_s": round(dur, 3), "metrics": m, "detail": detail, "skipped": skipped, "sections": []}

    def skip(names, why):
        for k in names:
            if k in m and m[k] is None:
                skipped.setdefault(k, why)

    if n == 0:
        skip(list(m), "空文件")
        return res
    peak = float(np.max(np.abs(x)))
    dc = x.mean(axis=0)
    m["dc_offset"] = _r(np.max(np.abs(dc)), 6)
    m["sample_peak_dbfs"] = _r(common.db(peak))
    m["over_fs_count"] = int((np.abs(x) >= 0.999).sum())
    cm = _clip_mask(x)
    cs, ce = _runs(cm)
    m["clip_runs"], m["clip_longest_samples"] = int(cs.size), int((ce - cs).max()) if cs.size else 0
    detail["clip_times_s"] = [_r(a / sr, 3) for a in cs[:20]]
    if peak < 1e-7:
        m["silence_ratio"] = m["digital_silence_ratio"] = 1.0
        m["sample_peak_dbfs"] = None
        skip(list(m), "全静音")
        detail["silent"] = True
        return res
    rms = float(np.sqrt(np.mean(x ** 2)))
    detail["silent"] = common.is_placeholder(common.db(rms), common.db(peak))
    m["rms_dbfs"] = _r(common.db(rms))
    m["true_peak_dbtp"] = _r(max(common.true_peak_db(x), common.db(peak)))

    ac = x - dc  # 直流不该算进电平帧和频谱
    fp = _frame_power(ac, max(1, int(round(FRAME_S * sr))))
    if fp.size:
        lv = _pdb(fp, 1e-14)
        m["silence_ratio"] = _r(float((lv < SILENCE_DB).mean()), 3)
        m["digital_silence_ratio"] = _r(float((lv < DIGITAL_SILENCE_DB).mean()), 3)
        on = _active(lv)
        if on.any():
            m["active_rms_dbfs"] = _r(float(_pdb(fp[on].mean())))
            m["crest_db"] = _r(common.db(float(np.max(np.abs(ac)))) - float(_pdb(fp[on].mean())))
        off = ~on & (lv > DIGITAL_SILENCE_DB)
        if on.any() and off.sum() * FRAME_S >= 2.0:
            m["gap_level_db"] = _r(float(np.median(lv[off]) - np.median(lv[on])), 1)
        detail["active_ratio"] = _r(float(on.mean()), 3)
    else:
        lv = np.zeros(0)
    q = _pdb(_frame_power(ac, int(round(0.1 * sr))), 1e-14)
    q = q[q > DIGITAL_SILENCE_DB]
    if q.size >= 10:
        m["noise_floor_dbfs"] = _r(np.percentile(q, 5), 1)
    if dur >= 1.0:
        from analyze_audio import silence_info

        si = silence_info(ac.mean(axis=1) if x.shape[1] == 1 else ac[:, int(np.argmax(np.mean(ac ** 2, axis=0)))], sr)
        m["lead_silence_s"], m["tail_silence_s"], m["tail_rms_dbfs"] = si["lead_s"], si["tail_s"], si["tail_rms_db"]
    clicks = find_clicks(ac, sr)
    m["click_count"] = len(clicks)
    detail["click_times_s"] = [_r(t, 3) for t in clicks[:40]]

    # 响度
    kp = k_power(ac, sr)
    m["lufs_i"] = _r(gated_lufs(kp))
    mom, sht = _lk(_slide(kp, 4)), _lk(_slide(kp, 30))
    if mom.size:
        m["lufs_m_max"] = _r(mom.max())
        a = mom[mom > -60.0]
        a = a[a > np.percentile(a, 95) - VOCAL_ON_LU] if a.size else a
        if a.size >= 10:
            m["momentary_spread_lu"] = _r(np.percentile(a, 95) - np.percentile(a, 5), 1)
    if sht.size:
        m["lufs_s_max"] = _r(sht.max())
        m["lra_lu"] = _r(_loudness_range(sht), 1)
        ns = int(round(0.1 * sr))
        pk100 = np.max(np.abs(x[: kp.size * ns]).reshape(kp.size, ns, -1).max(axis=1), axis=1)
        pk3 = ndimage.maximum_filter1d(pk100, 30, origin=-15)[: sht.size][::10]
        s1 = sht[::10]
        ok = (s1 > s1.max() - 20) & (s1 > -70)
        if ok.any():
            psr = 20 * np.log10(np.maximum(pk3[ok], 1e-9)) - s1[ok]
            m["psr_db"], m["psr_min_db"] = _r(np.median(psr), 1), _r(np.percentile(psr, 5), 1)
    if m["lufs_i"] is not None:
        m["plr_db"] = _r(m["true_peak_dbtp"] - m["lufs_i"])

    # 频谱
    spec = _psd(ac, sr)
    if spec is not None and n >= 4096 and float(spec[1].sum()) > EPS:
        f, p = spec
        inb = (f >= 20) & (f < 20000)
        tot = float(p[inb].sum())
        for k, v in band_shares(f, p).items():
            m[f"band_{k}_db"] = _r(v, 1)
        m["subsonic_share_db"] = _r(float(_pdb(p[(f > 0) & (f < 20)].sum() / tot, 1e-12)), 1)
        m["centroid_hz"] = _r(float((f[inb] * p[inb]).sum()) / tot, 0)
        hi = min(TILT_HZ[1], 0.45 * sr)
        c, W = _log_grid(f, TILT_HZ[0], hi, 12)
        m["spectral_tilt_db_oct"] = _r(np.polyfit(np.log2(c), _pdb(p @ W), 1)[0])
        ed = hf_edge(f, p, sr)
        m["hf_cutoff_hz"], m["hf_cliff_db"], m["hf_cliff_db_oct"] = _r(ed["cutoff_hz"], 0), _r(ed["cliff_db"], 1), _r(ed["cliff_db_oct"], 0)
        detail["hf_has_cliff"] = ed["has_cliff"]
        if not ed["has_cliff"]:
            skipped["hf_cliff_db_oct"] = "没有截断"
        shape = band_shape(band_shares(f, p))
        detail["band_shape_db"] = {k: _r(v, 1) for k, v in shape.items()}
        if targets and role in WHOLE:
            for k, t in ((targets.get("band_target") or {}).get("bands") or {}).items():
                m[f"band_{k}_dev_db"] = _r(shape[k] - float(t["value"]), 1)
    rs = _resonances(ac, sr)
    if rs:
        m["resonance_count"], m["resonance_max_db"] = len(rs["peaks"]), _r(rs["max_db"], 1)
        m["resonance_max_hz"] = rs["peaks"][0]["hz"] if rs["peaks"] else None
        if not rs["peaks"]:
            skipped["resonance_max_hz"] = "没有超过 3 dB 的共振"
        m["hf_ring_count"], m["hf_ring_max_db"] = len(rs["rings"]), _r(rs["ring_max_db"], 1)
        detail["resonances"], detail["hf_rings"] = rs["peaks"][:12], rs["rings"][:12]

    # 立体声
    if x.shape[1] == 2:
        st, sd = _stereo(ac, sr)
        m.update(st)
        detail.update(sd)
    else:
        skip([k for k, d in METRICS.items() if d.group == "立体声"], "单声道文件")
    if "side_hole_ratio" in m:
        import hf_defects

        hm, hd, hwhy = hf_defects.measure(ac, sr)
        m.update(hm)
        detail.update(hd)
        for k, why in hwhy.items():
            skip([k], why)
    if n >= sr:
        m.update(_transients(ac, sr))
        rt = _release_tails(ac, sr)
        detail["release_points"] = rt.pop("release_points")
        m.update(rt)
    if role in VOCALS:
        vm, vd, _ = _vocal(ac, sr)
        m.update(vm)
        detail["vocal"] = vd

    secs = _norm_sections(sections, dur)
    if secs:
        from analyze_audio import segment_lufs

        ls = segment_lufs(x, sr, [(s["start_s"], s["end_s"]) for s in secs])
        for s, l in zip(secs, ls):
            a, b = int(s["start_s"] * sr), int(s["end_s"] * sr)
            res["sections"].append({**s, "lufs_i": l, "rms_dbfs": _r(common.db(float(np.sqrt(np.mean(ac[a:b] ** 2)))))})
    skip(["reverb_tail_s", "reverb_level_db"], "找不到 3 处以上的收声（一直在响，或太短）")
    skip([k for k in m if k.startswith("band_") and k.endswith("_dev_db")], "没给 targets")
    skip([k for k in m if k.startswith("vibrato")], "没有带颤音的长音")
    skip(["gap_level_db"], "不发声的时间不到 2 秒")
    skip(["low_corr", "low_width_db"], "120 Hz 以下几乎没有能量")
    skip(list(m), "信号太短，或这一项在这条轨上量不出来")
    return res


# ====================================================================== 两条轨
def measure_pair(a, b, sr: int, max_ms: float = 100.0) -> dict:
    """两条轨的时间差、极性、相关、增益、残差。长度不同按短的算；立体声先折成单声道。"""
    a, b = as2d(a).mean(axis=1), as2d(b).mean(axis=1)
    n = min(a.size, b.size)
    a, b = a[:n], b[:n]
    m: dict = {k: None for k, d in METRICS.items() if d.scope == "pair"}
    res = {"tool": "post_measure.measure_pair", "version": VERSION, "sample_rate": int(sr), "duration_s": round(n / sr, 3), "metrics": m, "detail": {}, "skipped": {}}
    xc = _xcorr(a, b, sr, max_ms)
    if xc is None:
        res["skipped"] = {k: "有一条是静音，或太短" for k in m}
        return res
    lag, pk, z = xc
    m["pair_lag_samples"], m["pair_lag_ms"] = _r(lag, 2), _r(lag / sr * 1000, 4)
    m["pair_corr"], m["pair_corr_zero"] = _r(pk, 4), _r(z, 4)
    if abs(pk) >= 0.1:
        m["pair_polarity"] = 1 if pk > 0 else -1
    a0, b0 = a - a.mean(), b - b.mean()
    ol = _overlap(n, int(round(lag)))
    al, bl = _shift(a0, int(round(lag)))[ol], b0[ol]
    bb = float(np.dot(bl, bl))
    g = float(np.dot(al, bl)) / bb if bb > 0 else 0.0
    m["pair_gain_db"] = _r(common.db(abs(g))) if g else None
    m["pair_residual_db"] = _r(max(-160.0, common.db(float(np.sqrt(np.mean((al - g * bl) ** 2))) / max(float(np.sqrt(np.mean(al ** 2))), 1e-12), 1e-9)))
    if n >= int(0.25 * sr):
        sos = signal.butter(4, LOW_PAIR_HZ, btype="band", fs=sr, output="sos")
        la, lb = signal.sosfiltfilt(sos, a0), signal.sosfiltfilt(sos, b0)
        if min(np.mean(la ** 2), np.mean(lb ** 2)) > 1e-12:
            m["pair_low_sum_gain_db"] = _r(max(-60.0, min(60.0, float(_pdb(np.mean((la + lb) ** 2)) - _pdb(np.mean((la - lb) ** 2))))))
    ea, eb = (_pdb(_frame_power(v, int(round(FRAME_S * sr))), 1e-9) for v in (a0, b0))
    if ea.size >= 10:
        m["pair_env_corr"] = _r(_corr(ea, eb), 3)
    la_, lb_ = lufs_i(a, sr), lufs_i(b, sr)
    if la_ is not None and lb_ is not None:
        m["pair_level_diff_lu"] = _r(la_ - lb_)
    else:
        m["pair_level_diff_lu"] = _r(float(_pdb(np.mean(a0 ** 2)) - _pdb(np.mean(b0 ** 2))))
    for k in m:
        if m[k] is None:
            res["skipped"][k] = "太短、太弱，或两条轨不相关"
    return res


# ====================================================================== 分轨之间
def _cross_spectra(sigs: list[np.ndarray], sr: int, nfft: int = 4096):
    """各轨单声道的互谱。逐块累加，内存不随时长涨。返回 (频率, 互谱矩阵 C[频点, 轨, 轨], 每轨每帧的电平 dB, D)。

    D[f, i, j] = Σ|Zi|²|Zj|²（同 C 一样除以帧数，再除一次）是两条互不相关的轨 |C|² 的期望值：稀疏的轨（只有几十下的鼓）
    有效帧数远小于总帧数，用它扣偏差才对。"""
    hop = nfft // 2
    n = sigs[0].shape[0]
    k = 1 + (n - nfft) // hop if n >= nfft else 0
    N = len(sigs)
    C = np.zeros((nfft // 2 + 1, N, N), dtype=np.complex128)
    D = np.zeros((nfft // 2 + 1, N, N))
    w = np.hanning(nfft + 1)[:-1].astype(np.float32)
    lv = []
    for s in range(0, k, 128):
        e = min(k, s + 128)
        Z = np.empty((N, e - s, nfft // 2 + 1), dtype=np.complex64)
        for i, v in enumerate(sigs):
            seg = np.asarray(v[s * hop: (e - 1) * hop + nfft], dtype=np.float32)
            Z[i] = sfft.rfft(np.lib.stride_tricks.sliding_window_view(seg, nfft)[::hop] * w, axis=1)
        zz = Z.transpose(2, 0, 1)  # (频点, 轨, 帧)
        C += zz @ np.conj(zz.transpose(0, 2, 1))
        pw = zz.real ** 2 + zz.imag ** 2
        D += pw @ pw.transpose(0, 2, 1)
        lv.append(pw.sum(axis=0))
    level = _pdb(np.concatenate(lv, axis=1) * 2 / (nfft * float((w ** 2).sum()))) if lv else np.zeros((N, 0))
    return np.fft.rfftfreq(nfft, 1 / sr), C / max(k, 1), level, D / max(k, 1) ** 2


def _bleed(C: np.ndarray, level: np.ndarray, D: np.ndarray, names: list[str]) -> dict[str, dict]:
    """每条轨里相干地来自别的轨的部分。见 METRICS['bleed_db']。"""
    N = len(names)
    P = np.real(np.einsum("fii->fi", C))
    out: dict[str, dict] = {}
    for i in range(N):
        tot = float(P[:, i].sum())
        rows = []
        for j in range(N):
            if i == j or tot <= EPS or P[:, j].sum() <= EPS:
                continue
            c2 = np.abs(C[:, i, j]) ** 2
            sure = c2 > 4.0 * D[:, i, j]  # 不相关的两条轨只有约 2% 的频点会超过（指数分布）
            coh = np.where(sure, np.clip((c2 - D[:, i, j]) / np.maximum(P[:, i] * P[:, j], EPS), 0, 1), 0.0)
            share = float((coh * P[:, i]).sum()) / tot
            sj = P[:, j] / P[:, j].sum()
            gain = float((np.where(sure, np.abs(C[:, i, j] / np.maximum(P[:, j], EPS)) ** 2, 0.0) * sj).sum())  # j 以多大增益出现在 i 里
            on = level[j] > max(np.percentile(level[j], 95) - 10, SILENCE_DB)
            bound = float(np.percentile(level[i][on] - level[j][on], 5)) if on.sum() >= 20 else None
            gdb = float(_pdb(gain))
            rows.append({"from": names[j], "share_db": _r(_pdb(share), 1), "gain_db": _r(gdb, 1), "floor_when_playing_db": _r(bound, 1),
                         "direction_ok": bound is None or gdb <= bound + 3.0})
        rows.sort(key=lambda d: -(d["share_db"] or -200))
        ok = [d for d in rows if d["direction_ok"]]
        out[names[i]] = {"bleed_db": max(-60.0, ok[0]["share_db"]) if ok else (-60.0 if rows else None), "bleed_from": ok[0]["from"] if ok and ok[0]["share_db"] > -60 else None,
                         "shared_db": max(-60.0, rows[0]["share_db"]) if rows else None, "shared_with": rows[0]["from"] if rows and rows[0]["share_db"] > -60 else None,
                         "candidates": rows[:3]}
    return out


def _low_env(v: np.ndarray, sr: int, lo: float, hi: float, frame_s: float) -> tuple[np.ndarray, np.ndarray, int]:
    """降到约 2 kHz 后取 lo–hi 带通，返回 (每帧电平 dB, 带通信号, 降后的采样率)。"""
    q = max(1, sr // 2000)
    y = signal.resample_poly(v, 1, q)
    s2 = sr / q
    y = signal.sosfiltfilt(signal.butter(4, (lo, hi), btype="band", fs=s2, output="sos"), y)
    return _pdb(_frame_power(y, max(1, int(round(frame_s * s2)))), 1e-12), y, s2


def _kick_bass(drums: np.ndarray, bass: np.ndarray, sr: int) -> dict:
    out: dict = {}
    if drums.size < sr:
        return out
    fs = 0.02
    d, _, _ = _low_env(drums, sr, *KICK_HZ, fs)
    b, _, _ = _low_env(bass, sr, *KICK_HZ, fs)
    if d.size < 50:
        return out
    dk, bk = d > SILENCE_DB, b > SILENCE_DB
    if not dk.any() or not bk.any():
        return out
    pf = [signal.welch(v, sr, nperseg=16384 if v.size >= 16384 else v.size) for v in (drums, bass)]
    sel = (pf[0][0] >= 30) & (pf[0][0] < 150)
    a, c = pf[0][1][sel], pf[1][1][sel]
    if a.sum() > EPS and c.sum() > EPS:
        out["kick_bass_overlap"] = _r(float(np.minimum(a / a.sum(), c / c.sum()).sum()), 3)
    on = d > np.percentile(d[dk], 95) - 12
    out["kick_masked_ratio"] = _r(float((b[on] >= d[on] - 3).mean()), 3)
    out["kick_bass_env_corr"] = _r(_corr(np.maximum(d, -70), np.maximum(b, -70)), 3)
    # 底鼓起音：40 ms 里低频涨 6 dB 以上、并涨到响的一档
    rise = np.zeros_like(d)
    rise[2:] = d[2:] - d[:-2]
    pk, _ = signal.find_peaks(np.where(on, rise, 0), height=6.0, distance=int(0.15 / fs))
    v = [float(np.median(b[i: i + 3]) - np.median(b[i - 5: i - 1])) for i in pk if i >= 5 and i + 3 <= b.size and np.median(b[i - 5: i - 1]) > SILENCE_DB]
    if len(v) >= 8:
        out["bass_duck_db"] = _r(np.median(v), 1)
    return out


def measure_mix(stems: dict, mix=None, sr: int | None = None, sections=None, lead: str | None = None, lufs: dict | None = None) -> dict:
    """分轨之间、分轨和整曲的关系。stems 是 {角色: (x, sr)}（角色用 ingest 的名字）；mix 是整曲 x 或 (x, sr)。

    采样率不一样直接报错，不重采样；长度不齐在尾部补零。lufs 是已经量过的 {角色: 积分响度}，给了就不重算。返回 metrics（整首的数）、per_stem（每条轨在整首里的数）、
    sections（各段落的主唱对伴奏）、detail。"""
    from form_audit import band_frames
    from stems_build import VOCAL_ROLES, chroma_corr, residual_db

    if not stems:
        raise ValueError("没有分轨")
    data, rates = {}, set()
    for k, v in stems.items():
        arr, r = v if isinstance(v, tuple) else (v, sr)
        if r is None:
            raise ValueError(f"分轨 {k} 没给采样率")
        rates.add(int(r))
        data[k] = common.ensure_stereo(as2d(arr)).astype(np.float32)
    if isinstance(mix, tuple):
        mix, msr = mix
        rates.add(int(msr))
    if sr is not None:
        rates.add(int(sr))
    if len(rates) > 1:
        raise ValueError(f"采样率不一致 {sorted(rates)}：不重采样，先确认来源。分轨是 sp.py separate 出的，重分一次就行（2026-12-28 起默认输出源采样率）")
    sr = rates.pop()
    names = list(data)
    n = max(v.shape[0] for v in data.values())
    lens = {k: v.shape[0] for k, v in data.items()}
    data = {k: (v if v.shape[0] == n else np.vstack([v, np.zeros((n - v.shape[0], 2), dtype=np.float32)])) for k, v in data.items()}
    total = np.zeros((n, 2))
    for v in data.values():
        total += v
    m: dict = {k: None for k, d in METRICS.items() if d.scope == "mix"}
    skipped: dict[str, str] = {}
    detail: dict = {}
    per: dict[str, dict] = {k: {q: None for q, d in METRICS.items() if d.scope == "stem"} for k in names}
    res = {"tool": "post_measure.measure_mix", "version": VERSION, "sample_rate": sr, "duration_s": round(n / sr, 3), "stems": names,
           "metrics": m, "per_stem": per, "sections": [], "detail": detail, "skipped": skipped, "notes": []}
    if max(lens.values()) - min(lens.values()) > 0.05 * sr:
        res["notes"].append(f"分轨长度相差 {(max(lens.values()) - min(lens.values())) / sr:.3f} s，短的在尾部补零")
    lt = lufs_i(total, sr)
    for k in names:
        lk = lufs[k] if lufs and k in lufs else lufs_i(data[k], sr)
        per[k]["stem_rel_lu"] = _r(lk - lt) if lk is not None and lt is not None else None

    lead = lead or next((r for r in ("lead_vocals", "vocals", "acapella") if r in data), None)
    secs = _norm_sections(sections, n / sr)
    others = [k for k in names if k != lead]
    if lead and others and n >= int(0.5 * sr):
        rest = total - data[lead]
        kl, kr = k_power(data[lead].astype(np.float64), sr), k_power(rest, sr)
        ll = _lk(kl)
        ok = ll > -60
        on = ok & (ll > np.percentile(ll[ok], 95) - VOCAL_ON_LU) if ok.any() else ok
        if on.sum() >= 4:
            m["vocal_to_inst_db"] = _r(float(_pdb(kl[on].mean()) - _pdb(kr[on].mean())))
            m["vocal_to_mix_lu"] = per[lead]["stem_rel_lu"]
            if "backing_vocals" in data and len(others) > 1:
                kv, ki = k_power(data[lead].astype(np.float64) + data["backing_vocals"], sr), k_power(rest - data["backing_vocals"], sr)
                m["vocals_to_inst_db"] = _r(float(_pdb(kv[on].mean()) - _pdb(ki[on].mean())))
            detail["vocal_on_ratio"] = _r(float(on.mean()), 3)
            fs = 0.1
            va, ia = band_frames(data[lead], sr, fs, *MASK_HZ), band_frames(rest, sr, fs, *MASK_HZ)
            q = min(on.size, va.size, ia.size)
            o = on[:q]
            diff = _pdb(va[:q], 1e-12) - _pdb(ia[:q], 1e-12)
            m["vocal_masked_ratio"] = _r(float((diff[o] < MASK_MARGIN_DB).mean()), 3)
            m["vocal_presence_margin_db"] = _r(np.median(diff[o]), 1)
            for s in secs:
                a, b = int(s["start_s"] * 10), int(s["end_s"] * 10)
                w = np.zeros(on.size, dtype=bool)
                w[a:b] = True
                w &= on
                row = {**s, "vocal_on_s": _r(float(w.sum()) * 0.1, 1), "vocal_to_inst_db": None, "vocal_masked_ratio": None}
                if w.sum() >= 10:
                    row["vocal_to_inst_db"] = _r(float(_pdb(kl[w].mean()) - _pdb(kr[w].mean())))
                    row["vocal_masked_ratio"] = _r(float((diff[w[:q]] < MASK_MARGIN_DB).mean()), 3)
                res["sections"].append(row)
        if "backing_vocals" in data and lead != "backing_vocals":
            kb = k_power(data["backing_vocals"].astype(np.float64), sr)
            lb = _lk(kb)
            okb = lb > -60
            if okb.any():
                o2 = okb & (lb > np.percentile(lb[okb], 95) - VOCAL_ON_LU) & on
                if o2.sum() >= 10:
                    m["bgv_to_lead_db"] = _r(float(_pdb(kb[o2].mean()) - _pdb(kl[o2].mean())))
        del rest

    monos = {k: v.mean(axis=1, dtype=np.float64) for k, v in data.items()}
    if "drums" in data and "bass" in data:
        m.update(_kick_bass(monos["drums"], monos["bass"], sr))

    mixx = None
    if mix is not None:
        mixx = common.ensure_stereo(as2d(mix))
        k = min(n, mixx.shape[0])
        if abs(n - mixx.shape[0]) > 0.05 * sr:
            res["notes"].append(f"分轨 {n / sr:.3f} s，整曲 {mixx.shape[0] / sr:.3f} s：按短的比")
        m["stems_residual_db"] = residual_db(total, mixx)
        mm, tm = mixx[:k].mean(axis=1), total[:k].mean(axis=1)
        xc = _xcorr(tm, mm, sr, 100.0)
        if xc:
            lag = int(round(xc[0]))
            ol = _overlap(k, lag)
            t2, ref = _shift(total[:k], lag)[ol], mixx[:k][ol]
            den = float(np.sum(t2 ** 2))
            g = float(np.sum(t2 * ref)) / den if den > 0 else 0.0
            diff = ref - g * t2
            m["stems_lag_ms"], m["stems_corr"] = _r(xc[0] / sr * 1000, 3), _r(xc[1], 3)
            m["stems_gain_db"] = _r(common.db(abs(g))) if g else None
            m["stems_residual_fit_db"] = _r(max(-160.0, common.db(float(np.sqrt(np.mean(diff ** 2))) / max(float(np.sqrt(np.mean(ref ** 2))), 1e-12), 1e-9)), 1)
            sd, sm_ = _psd(diff, sr), _psd(ref, sr)
            if sd is not None and sm_ is not None:
                f = sd[0]
                detail["residual_by_band_db"] = {b: _r(float(_pdb(sd[1][(f >= lo) & (f < hi)].sum()) - _pdb(sm_[1][(f >= lo) & (f < hi)].sum())), 1)
                                                 for b, (lo, hi) in BANDS.items()}
        m["stems_chroma_corr"] = chroma_corr(total.mean(axis=1), mixx.mean(axis=1), sr)
    else:
        for k_ in [q for q, d in METRICS.items() if d.group == "对主混" and d.scope == "mix"]:
            skipped[k_] = "没给整曲"

    # 互谱：串音、低频极性、每条轨对整曲
    order = names + (["__mix__"] if mixx is not None else [])
    sigs = [monos[k] for k in names]
    if mixx is not None:
        mv = np.zeros(n)
        k = min(n, mixx.shape[0])
        mv[:k] = mixx[:k].mean(axis=1)
        sigs.append(mv)
    nfft = 4096
    if n >= nfft * 8:
        f, C, level, D = _cross_spectra(sigs, sr, nfft)
        N = len(names)
        if N > 1:
            bl = _bleed(C[:, :N, :N], level[:N], D[:, :N, :N], names)
            for r in names:
                per[r].update({q: bl[r][q] for q in ("bleed_db", "bleed_from", "shared_db", "shared_with")})
            detail["bleed"] = {r: bl[r]["candidates"] for r in names}
            sel = (f >= LOW_PAIR_HZ[0]) & (f < LOW_PAIR_HZ[1])
            Cl = np.real(C[sel][:, :N, :N].sum(axis=0))
            pw = np.diag(Cl)
            pairs = []
            for i in range(N):
                for j in range(i + 1, N):
                    if min(pw[i], pw[j]) > max(pw.max() * 10 ** -2.5, EPS):
                        r = Cl[i, j] / math.sqrt(pw[i] * pw[j])
                        s2, d2 = pw[i] + pw[j] + 2 * Cl[i, j], pw[i] + pw[j] - 2 * Cl[i, j]
                        pairs.append({"a": names[i], "b": names[j], "corr": _r(r, 3), "sum_gain_db": _r(max(-60, min(60, float(_pdb(s2) - _pdb(d2)))))})
            pairs.sort(key=lambda d: d["corr"])
            if pairs:
                m["low_pair_corr_min"], m["low_pair_sum_gain_db"] = pairs[0]["corr"], pairs[0]["sum_gain_db"]
                detail["low_pairs"] = pairs[:3] + [p for p in pairs[3:] if abs(p["corr"]) > 0.3]
        if mixx is not None:
            j = len(names)
            mlag = int(0.04 * sr)
            for i, r in enumerate(names):
                den = math.sqrt(float(np.real(C[:, i, i]).sum()) * float(np.real(C[:, j, j]).sum()))
                if den <= EPS:
                    continue
                cc = np.fft.irfft(C[:, i, j]) * (nfft / 2) / den
                seg = np.concatenate([cc[-mlag:], cc[: mlag + 1]])
                lag, pk, _ = _peak_lag(seg, mlag)
                per[r]["mix_corr"] = _r(pk, 3)
                per[r]["mix_lag_ms"] = _r(lag / sr * 1000, 3) if abs(pk) >= 0.1 else None
    else:
        res["notes"].append("太短，没算串音和低频极性")
    if not lead:
        res["notes"].append("没有主唱轨：主唱相关的指标为空")
    for q in m:
        if m[q] is None:
            skipped.setdefault(q, "缺需要的轨，或那条轨太弱、太短")
    return res


# ====================================================================== 处理前后
def _above300(x: np.ndarray, sr: int) -> np.ndarray:
    """对齐只看 300 Hz 以上：高通、低频 EQ 会转低频的相位，低音重的素材会被误判成整体挪位。
    300 Hz 以上几乎没东西（纯低音）时原样返回。"""
    if x.shape[0] < sr // 10:
        return x
    y = signal.sosfiltfilt(signal.butter(4, 300, "highpass", fs=sr, output="sos"), x)
    return y if float(np.sqrt(np.mean(y ** 2))) > 0.01 * float(np.sqrt(np.mean(x ** 2))) + 1e-9 else x


def compare_versions(before, after, sr: int, role: str | None = None, sections=None) -> dict:
    """处理前后对比：先对齐延时，再把处理后的版本调到和处理前等响，然后各量一遍、逐项相减。只给数，不判哪版好。

    返回 {metrics（compare 那一组）, delta（各单轨指标的后减前）, before, after, gain_match_db}。"""
    b, a = as2d(before), as2d(after)
    if b.shape[1] != a.shape[1]:
        b, a = common.ensure_stereo(b), common.ensure_stereo(a)
    n = min(a.shape[0], b.shape[0])
    note = [] if a.shape[0] == b.shape[0] else [f"两版长度不同（{b.shape[0]} 和 {a.shape[0]} 个样本），按短的比"]
    more: dict = {}
    b, a = b[:n], a[:n]
    role = str(role).strip().lower() if role else None
    m: dict = {k: None for k, d in METRICS.items() if d.scope == "compare" and applies(k, role)}
    xc = _xcorr(_above300(a.mean(axis=1), sr), _above300(b.mean(axis=1), sr), sr, 50.0)
    lag = int(round(xc[0])) if xc and abs(xc[1]) > 0.3 else 0
    m["align_lag_samples"] = lag
    ol = _overlap(n, lag)
    a, b = _shift(a, lag)[ol], b[ol]
    n = a.shape[0]
    lb, la = lufs_i(b, sr), lufs_i(a, sr)
    if lb is not None and la is not None:
        g = lb - la
    else:
        rb, ra = float(np.sqrt(np.mean(b ** 2))) if n else 0.0, float(np.sqrt(np.mean(a ** 2))) if n else 0.0
        g = common.db(rb) - common.db(ra) if rb > 1e-7 and ra > 1e-7 else 0.0
    m["gain_match_db"], more["gain_db"] = _r(g, 3), float(g)      # : 差值要用没取整的
    a = a * db2lin(g)
    with ThreadPoolExecutor(max_workers=2) as ex:
        mb, ma = ex.map(lambda v: measure_track(v, sr, role, sections), (b, a))
    rb = float(np.sqrt(np.mean(b ** 2))) if n else 0.0
    if rb > 1e-7:
        m["null_residual_db"] = _r(max(-160.0, common.db(float(np.sqrt(np.mean((a - b) ** 2))) / rb, 1e-9)), 1)
        pd, pb, pa = _psd(a - b, sr), _psd(b, sr), _psd(a, sr)
        if pd is not None:
            f = pb[0]
            lo, hi = (f >= 20) & (f < 8000), (f >= 8000) & (f < 20000)
            m["below8k_diff_db"] = _r(max(-160.0, float(_pdb(pd[1][lo].sum(), 1e-30) - _pdb(pb[1][lo].sum(), 1e-30))), 1)
            m["above8k_change_db"] = _r(float(_pdb(pa[1][hi].sum(), 1e-20) - _pdb(pb[1][hi].sum(), 1e-20)), 2)
        m["phrase_spread_change_lu"] = _r(phrase_spread_change(k_power(b - b.mean(axis=0), sr), k_power(a - a.mean(axis=0), sr), _norm_sections(sections, n / sr)))
        more["spectral"] = spectral_distance.compare(b, a, sr)
        m["spectral_distance"], m["delta_onset_corr"] = more["spectral"]["distance"], more["spectral"]["onset"]["corr"]
    if n >= sr and rb > 1e-7:
        fb, fa = _band_levels(b, sr), _band_levels(a, sr)
        on = _active(fb["all"])
        if on.any():
            m["midband_loss_db"] = _r(float(np.median(fb["mid"][on] - fa["mid"][on])))
        if role in VOCALS:
            vf = _vocal_frames(b - b.mean(axis=0), sr)
            if vf is not None:
                cons = vf["sib_mask"].copy()
                v = vf["voiced"]
                st, _ = _runs(v)
                for s in st:
                    seg = slice(max(0, s - 4), s)
                    cons[seg] |= vf["active"][seg] & ~v[seg]
                if cons.sum() >= 5:
                    m["consonant_loss_db"] = _r(float(np.median(fb["con"][cons] - fa["con"][cons])))
    delta = {}
    for k in mb["metrics"]:
        x0, x1 = mb["metrics"][k], ma["metrics"].get(k)
        delta[k] = _r(x1 - x0, 4) if x0 is not None and x1 is not None else None
    return {"tool": "post_measure.compare_versions", "version": VERSION, "role": role, "sample_rate": int(sr), "duration_s": round(n / sr, 3),
            "metrics": m, "delta": delta, "before": mb, "after": ma, "detail": more, "notes": note,
            "skipped": {k: "太短、静音，或没有这类帧" for k, v in m.items() if v is None}}


def _band_levels(x: np.ndarray, sr: int) -> dict[str, np.ndarray]:
    """和 _vocal_frames 同一套帧的三条电平曲线。"""
    nfft = 1024 if sr <= 50000 else 2048
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    sel = {"all": (f >= 40) & (f < 20000), "mid": (f >= 1000) & (f < 4000), "con": (f >= CONSONANT_HZ[0]) & (f < CONSONANT_HZ[1])}
    out: dict[str, list] = {k: [] for k in sel}
    for _, P in _stft_power(x, nfft, int(round(0.01 * sr))):
        for k, s in sel.items():
            out[k].append(P[:, s].sum(1))
    return {k: _pdb(np.concatenate(v), 1e-14) for k, v in out.items()}


# ====================================================================== 目标和触发
OPS = {
    ">": lambda v, t: v > t, ">=": lambda v, t: v >= t, "<": lambda v, t: v < t, "<=": lambda v, t: v <= t,
    "abs>": lambda v, t: abs(v) > t, "outside": lambda v, t: v < t[0] or v > t[1],
}
STATUSES = ("assumption", "source", "confirmed")


def families() -> list[str]:
    return sorted(p.stem for p in TARGETS_DIR.glob("*.yaml"))


def _check_targets(d: dict, name: str) -> list[str]:
    """目标文件的格式检查，返回问题列表。每个数都要有 status 和 source。"""
    bad = []
    for k, t in ((d.get("band_target") or {}).get("bands") or {}).items():
        if k not in BANDS:
            bad.append(f"band_target 里不认识的频带 {k}")
        elif not isinstance(t.get("value"), (int, float)) or len(t.get("tol") or []) != 2:
            bad.append(f"band_target.{k} 要有 value 和 tol: [下, 上]")
    bt = d.get("band_target")
    if bt and (bt.get("status") not in STATUSES or not bt.get("source")):
        bad.append("band_target 缺 status 或 source")
    seen = set()
    for r in d.get("rules") or []:
        i = r.get("id")
        if not i or i in seen:
            bad.append(f"rules 里 id 缺失或重复: {i}")
        seen.add(i)
        if r.get("off"):
            continue
        for c in [r] + list(r.get("if") or []):
            if c.get("metric") not in METRICS:
                bad.append(f"{i}: 不认识的指标 {c.get('metric')}")
            if c.get("op") not in OPS:
                bad.append(f"{i}: 不认识的比较 {c.get('op')}")
            v = c.get("value")
            if not (isinstance(v, (int, float)) and not isinstance(v, bool)) and not (c.get("op") == "outside" and isinstance(v, list) and len(v) == 2):
                bad.append(f"{i}: value 写法不对 {v!r}")
        if r.get("status") not in STATUSES or not r.get("source") or not r.get("suggest"):
            bad.append(f"{i}: 缺 status、source 或 suggest")
        met = METRICS.get(r.get("metric"))
        ok = {"track": ("track", "compare"), "mix": ("mix", "section")}.get(met.scope, (met.scope,)) if met else ()
        if met and r.get("scope", met.scope) not in ok:
            bad.append(f"{i}: scope 写了 {r.get('scope')}，这个指标只能是 {' 或 '.join(ok)}")
        known = set(_known_roles()) | set(ROLE_GROUPS) | {"any", "stems", "vocals"}
        bad += [f"{i}: 不认识的角色 {x}" for x in r.get("roles") or [] if x not in known]
    return [f"{name}: {b}" for b in bad]


def load_targets(family: str | None = None) -> dict:
    """读 default.yaml，再用流派族的文件覆盖：band_target 整块换；rules 按 id 换（写 off: true 表示这一族不用这条）。"""
    import yaml

    def read(name):
        p = TARGETS_DIR / f"{name}.yaml"
        if not p.is_file():
            raise ValueError(f"没有这个流派族: {name}（可用: {', '.join(families())}）")
        d = yaml.safe_load(p.read_text(encoding="utf-8-sig")) or {}
        bad = _check_targets(d, p.name)
        if bad:
            raise ValueError("目标文件有问题:\n  " + "\n  ".join(bad))
        return d

    base = read("default")
    fam = family or "default"
    if fam == "default":
        return {**base, "family": "default"}
    over = read(fam)
    rules = {r["id"]: r for r in base.get("rules") or []}
    for r in over.get("rules") or []:
        rules[r["id"]] = r
    out = {**base, **over, "family": fam, "rules": [r for r in rules.values() if not r.get("off")]}
    return out


def family_for(genre_template: str | None) -> str:
    """genre-templates 的模板 id → 流派族（各目标文件的 genres 列表）。对不上给 default。"""
    import yaml

    for name in families():
        d = yaml.safe_load((TARGETS_DIR / f"{name}.yaml").read_text(encoding="utf-8-sig")) or {}
        if genre_template and genre_template in (d.get("genres") or []):
            return name
    found = common.tech_profile(genre_template)
    if found and found[1].get("family") in families():
        return found[1]["family"]
    return "default"


def _role_match(rule: dict, role: str | None) -> bool:
    """roles 里写角色名，或 any（所有）、stems（除整曲外的分轨）、vocals、rhythm、music、whole。没说角色的文件只对 any。"""
    for r in rule.get("roles") or ["any"]:
        if r == "any" or (r == "stems" and role and role not in WHOLE):
            return True
        if r == role or role in ROLE_GROUPS.get(r, ()):
            return True
    return False


def _scope(rule: dict) -> str:
    """规则看哪份结果。compare 规则也可以用单轨指标，这时比的是处理后减处理前。"""
    return rule.get("scope") or METRICS[rule["metric"]].scope


def _apply_rule(rule: dict, metrics: dict, role: str | None, extra: dict | None = None) -> dict | None:
    v = metrics.get(rule["metric"])
    if v is None or not OPS[rule["op"]](v, rule["value"]):
        return None
    for c in rule.get("if") or []:
        w = metrics.get(c["metric"])
        if w is None or not OPS[c["op"]](w, c["value"]):
            return None
    return {"id": rule["id"], "scope": _scope(rule), "role": role, "metric": rule["metric"], "value": v, "op": rule["op"], "limit": rule["value"],
            "unit": METRICS[rule["metric"]].unit, "suggest": rule["suggest"], "status": rule["status"], "source": rule["source"], **(extra or {})}


def evaluate(result: dict, targets: dict) -> list[dict]:
    """哪条指标越过了哪个阈值。result 是 measure_track / measure_mix / compare_versions 的结果，或命令写出的整份报告。

    每条触发：指标、量到的数、比较、阈值、建议的方向、出处。只说“越过了”，不说好坏；阈值都是待确认假设。静音占位轨不判。"""
    rules = targets.get("rules") or []
    out: list[dict] = []
    if "tracks" in result or "relations" in result:
        for tr in (result.get("tracks") or {}).values():
            out += evaluate(tr, targets)
        for k in ("mix", "relations"):
            if result.get(k):
                out += evaluate(result[k], targets)
        return out
    tool = str(result.get("tool", ""))
    if tool.endswith("measure_track"):
        role = result.get("role")
        if (result.get("detail") or {}).get("silent"):
            return out
        for r in rules:
            if _scope(r) == "track" and _role_match(r, role):
                t = _apply_rule(r, result["metrics"], role)
                if t:
                    out.append(t)
        bt = targets.get("band_target") or {}
        if role in WHOLE:
            for k, t in (bt.get("bands") or {}).items():
                v = result["metrics"].get(f"band_{k}_dev_db")
                if v is not None and not t["tol"][0] <= v <= t["tol"][1]:
                    out.append({"id": f"band.{k}", "scope": "track", "role": role, "metric": f"band_{k}_dev_db", "value": v, "op": "outside", "limit": list(t["tol"]), "unit": "dB",
                                "suggest": f"{BANDS[k][0]}–{BANDS[k][1]} Hz 比目标形状{'多' if v > 0 else '少'}：先查是哪条轨造成的，在那条轨上动；总线上只做 ±1 dB 以内",
                                "status": bt.get("status"), "source": bt.get("source")})
    elif tool.endswith("measure_mix"):
        for r in rules:
            sc = _scope(r)
            if sc == "section":
                for s in result.get("sections") or []:
                    t = _apply_rule(r, s, None, {"scope": "section", "section": s["name"], "start_s": s["start_s"]})
                    if t:
                        out.append(t)
            elif sc == "mix":
                t = _apply_rule(r, result["metrics"], None)
                if t:
                    out.append(t)
            elif sc == "stem":
                for role, row in result["per_stem"].items():
                    if _role_match(r, role):
                        t = _apply_rule(r, row, role, {"from": row.get("bleed_from")} if r["metric"] == "bleed_db" else None)
                        if t:
                            out.append(t)
    elif tool.endswith("compare_versions"):
        both = {**result.get("delta", {}), **result["metrics"]}
        for r in rules:
            if _scope(r) == "compare" and _role_match(r, result.get("role")):
                t = _apply_rule(r, both, result.get("role"), {"scope": "compare"})
                if t:
                    out.append(t)
    return out


# ====================================================================== 报告
_COLS = [
    ("响度和动态", ["lufs_i", "lra_lu", "true_peak_dbtp", "crest_db", "plr_db", "psr_db", "momentary_spread_lu", "active_rms_dbfs"]),
    ("瑕疵", ["dc_offset", "clip_runs", "clip_longest_samples", "click_count", "noise_floor_dbfs", "silence_ratio", "digital_silence_ratio", "gap_level_db", "tail_rms_dbfs"]),
    ("频谱", ["spectral_tilt_db_oct", "centroid_hz", "hf_cutoff_hz", "hf_cliff_db", "hf_cliff_db_oct", "resonance_count", "resonance_max_db", "resonance_max_hz", "hf_ring_count", "hf_ring_max_db"]),
    ("频带占比（dB，相对 20 Hz–20 kHz）", ["subsonic_share_db"] + [f"band_{k}_db" for k in BANDS]),
    ("立体声", ["stereo_corr", "stereo_corr_p5", "neg_corr_ratio", "low_corr", "width_db", "balance_db", "mono_fold_loss_db", "mono_fold_worst_db", "mono_fold_worst_hz", "lr_lag_ms"]),
    ("高频毛病（只量不判，没有合格线）", ["side_hole_ratio", "side_hole_5_10k", "side_hole_10_16k", "side_hole_16_20k", "hf_shimmer_per_s", "hf_incoherence"]),
    ("瞬态和空间", ["onset_density_hz", "transient_index_db", "reverb_tail_s", "reverb_level_db"]),
]
_VCOLS = [k for k, d in METRICS.items() if d.group == "人声"]


def _cell(v) -> str:
    if v is None:
        return "—"
    return f"{v:g}" if isinstance(v, float) else str(v)


def _fmt_limit(t: dict) -> str:
    lim = t["limit"]
    return f"不在 {lim[0]:g} 到 {lim[1]:g}" if t["op"] == "outside" else f"{t['op'].replace('abs>', '绝对值 >')} {lim:g}"


def render_md(rep: dict) -> str:
    L = [f"# 后期测量：{rep['name']}", "", f"生成于 {rep['created']}，流派族 {rep['family']}，用时 {rep['timing_s']['total']:.1f} 秒。只报数，不判好坏；阈值都是待确认假设。", ""]
    rows = dict(rep.get("tracks") or {})
    if rep.get("mix"):
        rows = {"整曲": rep["mix"], **rows}
    for title, keys in _COLS:
        L += [f"## {title}", "", "| 轨 | " + " | ".join(keys) + " |", "|---" * (len(keys) + 1) + "|"]
        L += [f"| {k} | " + " | ".join(_cell(t["metrics"].get(q)) for q in keys) + " |" for k, t in rows.items()]
        L.append("")
    voc = {k: t for k, t in rows.items() if t.get("role") in VOCALS}
    if voc:
        L += ["## 人声", "", "| 指标 | " + " | ".join(voc) + " |", "|---" * (len(voc) + 1) + "|"]
        L += [f"| {q}（{METRICS[q].unit}） | " + " | ".join(_cell(t["metrics"].get(q)) for t in voc.values()) + " |" for q in _VCOLS]
        L.append("")
    if rep.get("mix"):
        dev = {k: rep["mix"]["metrics"].get(f"band_{k}_dev_db") for k in BANDS}
        L += ["## 整曲频带形状对目标", "", "| 频带 | 量到（每倍频程，对齐后） | 和目标差 |", "|---|---|---|"]
        shp = rep["mix"]["detail"].get("band_shape_db") or {}
        L += [f"| {k}（{BANDS[k][0]}–{BANDS[k][1]} Hz） | {_cell(shp.get(k))} | {_cell(dev[k])} |" for k in BANDS] + [""]
    rel = rep.get("relations")
    if rel:
        L += ["## 分轨之间", "", "| 指标 | 值 | 单位 | 含义 |", "|---|---|---|---|"]
        L += [f"| {k} | {_cell(v)} | {METRICS[k].unit} | {METRICS[k].meaning} |" for k, v in rel["metrics"].items()] + [""]
        keys = ["stem_rel_lu", "bleed_db", "bleed_from", "shared_db", "shared_with", "mix_corr", "mix_lag_ms"]
        L += ["| 轨 | " + " | ".join(keys) + " |", "|---" * (len(keys) + 1) + "|"]
        L += [f"| {k} | " + " | ".join(_cell(r.get(q)) for q in keys) + " |" for k, r in rel["per_stem"].items()] + [""]
        if rel.get("sections"):
            L += ["| 段落 | 起（s） | 止（s） | 主唱在唱（s） | 主唱对伴奏（dB） | 被盖住的占比 |", "|---|---|---|---|---|---|"]
            L += [f"| {s['name']} | {s['start_s']:g} | {s['end_s']:g} | {_cell(s['vocal_on_s'])} | {_cell(s['vocal_to_inst_db'])} | {_cell(s['vocal_masked_ratio'])} |" for s in rel["sections"]] + [""]
        if rel["detail"].get("residual_by_band_db"):
            L += ["分轨之和对整曲的残差，按频带（dB）：" + "，".join(f"{k} {_cell(v)}" for k, v in rel["detail"]["residual_by_band_db"].items()), ""]
    L += [f"## 触发（{len(rep['triggers'])} 条）", ""]
    if rep["triggers"]:
        L += ["| 轨或段落 | 指标 | 量到 | 阈值 | 建议的方向 |", "|---|---|---|---|---|"]
        L += [f"| {t.get('section') or t.get('role') or '整首'} | {t['metric']} | {_cell(t['value'])} {t['unit']} | {_fmt_limit(t)} | {t['suggest']} |" for t in rep["triggers"]]
    else:
        L.append("没有指标越过阈值。")
    L.append("")
    if rep.get("notes"):
        L += ["## 说明", ""] + [f"- {x}" for x in rep["notes"]] + [""]
    L += ["各指标的定义：`sp.py measure --list`。", ""]
    return "\n".join(L)


def measure_all(name: str, tracks: dict, mix=None, family: str = "default", sections=None, inputs=None, notes=None, log=None, workers: int = 4) -> dict:
    """把一首歌的分轨和整曲都量一遍，合成一份报告。tracks 是 {角色: (x, sr)}；mix 是 (x, sr) 或 None。"""
    say = log or (lambda s: None)
    targets = load_targets(family)
    t0 = time.perf_counter()
    rep: dict = {"tool": "sp.py measure", "script": "post_measure.py", "version": VERSION, "created": common.now_iso(), "name": name, "family": family,
                 "inputs": inputs or [], "tracks": {}, "mix": None, "relations": None, "timing_s": {}, "notes": list(notes or [])}
    jobs = ([("mix", mix)] if mix is not None else []) + list(tracks.items())

    def one(job):
        t = time.perf_counter()
        role, (x, sr) = job
        res = measure_track(x, sr, role, sections, targets)
        dt = round(time.perf_counter() - t, 2)
        say(f"{'整曲' if role == 'mix' else role} {dt:.1f} s")
        return role, res, dt

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(jobs)))) as ex:  # numpy、scipy 的重活都放开全局锁
        for role, res, dt in ex.map(one, jobs):
            rep["timing_s"][role] = dt
            if role == "mix":
                rep["mix"] = res
            else:
                rep["tracks"][role] = res
    if len(tracks) >= 2 or (tracks and mix is not None):
        t = time.perf_counter()
        rep["relations"] = measure_mix(tracks, mix, sections=sections, lufs={k: v["metrics"]["lufs_i"] for k, v in rep["tracks"].items()})
        rep["notes"] += rep["relations"]["notes"]
        rep["timing_s"]["relations"] = round(time.perf_counter() - t, 2)
        say(f"分轨之间 {rep['timing_s']['relations']:.1f} s")
    rep["triggers"] = evaluate(rep, targets)
    rep["timing_s"]["total"] = round(time.perf_counter() - t0, 2)
    return rep


def _load_stems(folder: Path) -> tuple[dict, list[dict], list[str]]:
    from stems_build import select_stems

    used, silent, unknown = select_stems(folder, with_audio=True)
    notes = [f"跳过静音占位轨 {s['name']}（峰值 {s['peak_db']} dBFS）" for s in silent]
    notes += [f"文件名认不出角色，没有量: {u}" for u in unknown]
    return ({u["role"]: (u["audio"], u["sample_rate"]) for u in used},
            [{"path": u["path"], "role": u["role"], "sha256": common.sha256_file(Path(u["path"]))} for u in used], notes)


def load_parts(folder: Path) -> tuple[dict, list[dict], list[str]]:
    """和 _load_stems 一样，但同时有 instrumental 整轨和单独的乐器分轨时只留一份（和 sp.py stems 同一个判断），不让伴奏叠两遍。"""
    from stems_build import VOCAL_ROLES, _unknown_unassigned_shas, pick_accompaniment

    tracks, inputs, notes = _load_stems(folder)
    parts = [k for k in tracks if k not in VOCAL_ROLES and k != "instrumental"]
    if "instrumental" not in tracks or not parts or len({r for _, r in tracks.values()}) != 1:
        return tracks, inputs, notes
    y = np.zeros((max(tracks[k][0].shape[0] for k in parts), 2))
    for k in parts:
        v = common.ensure_stereo(as2d(tracks[k][0]))
        y[: v.shape[0]] += v
    source, _, why = pick_accompaniment(y, common.ensure_stereo(as2d(tracks["instrumental"][0])), bool(_unknown_unassigned_shas(folder.parent, folder)))
    drop = {"instrumental"} if source == "stems" else set(parts)
    return {k: v for k, v in tracks.items() if k not in drop}, [i for i in inputs if i["role"] not in drop], [*notes, why]


def _load_mix(path: Path) -> tuple[tuple, dict]:
    x, sr = common.read_audio(path)
    return (x, sr), {"path": str(path), "role": "mix", "sha256": common.sha256_file(path)}


def _print_list(as_json: bool) -> None:
    if as_json:
        print(json.dumps([asdict(d) for d in METRICS.values()], ensure_ascii=False, indent=1))
        return
    last = None
    for d in METRICS.values():
        if (d.scope, d.group) != last:
            last = (d.scope, d.group)
            print(f"\n[{ {'track': '单轨', 'mix': '整首', 'stem': '分轨在整首里', 'pair': '两条轨', 'compare': '处理前后'}[d.scope] }] {d.group}")
        rng = "" if not d.normal else f"  常见范围 {'' if d.normal[0] is None else f'{d.normal[0]:g}'}~{'' if d.normal[1] is None else f'{d.normal[1]:g}'}"
        who = "" if not d.roles else f"  只量 {'、'.join(r for r in d.roles if r not in ('vocals', 'acapella', 'master'))}"
        print(f"  {d.name}（{d.unit}）{d.meaning}{rng}{who}\n      怎么算: {d.how}\n      出处: {d.source}")
    print(f"\n共 {len(METRICS)} 个指标；流派族: {', '.join(families())}")


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py measure", description="后期测量：单轨、分轨之间、整曲的客观指标，和流派族目标比，列出越线的项（只报数，不处理）")
    ap.add_argument("target", nargs="?", help="音频文件、分轨目录、项目名或项目目录")
    ap.add_argument("--role", help="单个文件的角色（lead_vocals、drums、bass、mix …）；不写就只量通用的，给了 --stems 时按 mix")
    ap.add_argument("--stems", help="分轨目录（文件名是角色名，和 05_stems 一样）")
    ap.add_argument("--mix", help="整曲文件")
    ap.add_argument("--family", help="流派族（references/post/targets/ 里的文件名）；项目模式不写就按模板对应")
    ap.add_argument("--out", help="输出目录；项目模式默认写 01_analysis/")
    ap.add_argument("--list", action="store_true", help="列出全部指标的定义")
    ap.add_argument("--json", action="store_true", help="把结果打印成 JSON")
    args = ap.parse_args(argv)
    if args.list:
        _print_list(args.json)
        return 0
    if not args.target:
        ap.print_help()
        return 2
    log = (lambda s: None) if args.json else (lambda s: print(f"  {s}", flush=True))
    p = Path(args.target)
    tracks: dict = {}
    mix = None
    inputs: list[dict] = []
    notes: list[str] = []
    sections = None
    out = Path(args.out) if args.out else None
    fam = args.family
    try:
        if fam and fam not in families():
            print(f"没有这个流派族: {fam}（可用: {', '.join(families())}）")
            return 2
        if args.role and args.role not in _known_roles():
            print(f"不认识的角色: {args.role}（可用: {', '.join(_known_roles())}）")
            return 2
        for q, what in ((args.stems, "分轨目录"), (args.mix, "整曲文件")):
            if q and not Path(q).exists():
                print(f"找不到{what}: {q}")
                return 2
        if p.is_file():
            name = p.stem
            (x, sr), rec = _load_mix(p)
            if args.stems or args.role in WHOLE:
                mix = (x, sr)
                inputs.append(rec)
                if args.stems:
                    tracks, rec2, notes = _load_stems(Path(args.stems))
                    inputs += rec2
            else:
                role = args.role
                rec["role"] = role
                inputs.append(rec)
                tracks = {role or name: (x, sr)}
                if role is None:
                    return _single(name, x, sr, fam or "default", inputs, out, args.json)
        elif p.is_dir() and not (p / "project.json").is_file():
            name = p.resolve().name
            tracks, inputs, notes = _load_stems(p)
            if args.mix:
                mix, rec = _load_mix(Path(args.mix))
                inputs.append(rec)
        else:
            try:
                proj = common.resolve_project(args.target)
            except SystemExit as e:
                print(e)
                return 2
            from form_audit import load_sections
            from stems_build import _resolve_ref_take

            name = proj.name
            pj = common.read_json(proj / "project.json", {}) or {}
            fam = fam or family_for(pj.get("genre_template"))
            stem_dir = Path(args.stems) if args.stems else proj / "05_stems"
            if stem_dir.is_dir():
                tracks, inputs, notes = _load_stems(stem_dir)
            take = Path(args.mix) if args.mix else _resolve_ref_take(proj, pj.get("selected_take") or pj.get("last_take"))
            if take and take.is_file():
                mix, rec = _load_mix(take)
                inputs.append(rec)
                sections, _, flags = load_sections(proj, None, mix[0].shape[0] / mix[1])
                notes += flags
            else:
                notes.append("没有找到选定的整曲：只量分轨")
            out = out or proj / "01_analysis"
        if not tracks and mix is None:
            print("没有可量的音频：05_stems 是空的，也没有选定的整曲")
            return 2
        log(f"{name}：分轨 {len(tracks)} 条，整曲 {'有' if mix is not None else '无'}，流派族 {fam or 'default'}")
        rep = measure_all(name, tracks, mix, fam or "default", sections, inputs, notes, log)
    except (SystemExit, ValueError) as e:
        print(f"量不了: {e}")
        return 2
    except Exception as e:  # noqa: BLE001
        print(f"测量失败: {type(e).__name__}: {e}")
        return 1
    return _finish(rep, out, args.json)


def _known_roles() -> list[str]:
    from ingest_audio import VALID_ROLES

    return list(VALID_ROLES) + ["mix", "master", "acapella"]


def _single(name, x, sr, fam, inputs, out, as_json) -> int:
    """没说角色的单个文件：只量通用指标，不套角色阈值。"""
    t = time.perf_counter()
    tr = measure_track(x, sr, None)
    dt = round(time.perf_counter() - t, 2)
    rep = {"tool": "sp.py measure", "script": "post_measure.py", "version": VERSION, "created": common.now_iso(), "name": name, "family": fam, "inputs": inputs,
           "tracks": {name: tr}, "mix": None, "relations": None, "timing_s": {name: dt, "total": dt}, "triggers": evaluate(tr, load_targets(fam)),
           "notes": ["没给 --role：只量通用指标，触发只看对所有轨都适用的规则"]}
    return _finish(rep, out, as_json)


def _finish(rep: dict, out: Path | None, as_json: bool) -> int:
    if out:
        out.mkdir(parents=True, exist_ok=True)
        rep["outputs"] = [str(out / "post-measure.json"), str(out / "post-measure.md")]
        common.write_json(out / "post-measure.json", rep)
        (out / "post-measure.md").write_text(render_md(rep), encoding="utf-8", newline="\n")
    if as_json:
        print(json.dumps(rep, ensure_ascii=False, indent=1, default=common._json_default))
        return 0
    if rep["mix"]:
        q = rep["mix"]["metrics"]
        print(f"整曲: {q['lufs_i']} LUFS，真峰值 {q['true_peak_dbtp']} dBTP，LRA {q['lra_lu']} LU，倾斜 {q['spectral_tilt_db_oct']} dB/oct，宽度 {q['width_db']} dB")
    if not rep["mix"] and len(rep["tracks"]) == 1:
        for k, v in next(iter(rep["tracks"].values()))["metrics"].items():
            print(f"  {k:26s} {_cell(v)} {METRICS[k].unit if v is not None else ''}")
    if rep["relations"]:
        q = rep["relations"]["metrics"]
        print(f"主唱对伴奏 {_cell(q['vocal_to_inst_db'])} dB，被盖住 {_cell(q['vocal_masked_ratio'])}；分轨之和对整曲残差 {_cell(q['stems_residual_db'])} dB")
    print(f"越过阈值 {len(rep['triggers'])} 条（阈值都是待确认假设）")
    for t in rep["triggers"][:40]:
        print(f"  [{t.get('section') or t.get('role') or '整首'}] {t['metric']} = {_cell(t['value'])} {t['unit']}（{_fmt_limit(t)}）→ {t['suggest']}")
    for x in rep["notes"]:
        print(f"  说明: {x}")
    if out:
        print(f"写出 {out / 'post-measure.json'} 和 post-measure.md（{rep['timing_s']['total']:.1f} 秒）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
