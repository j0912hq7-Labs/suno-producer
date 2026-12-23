# 后期层

这一层管生成之后的事：在分轨和整曲上量、修、混、做母带。各节由各模块自己写。

## 这一层怎么用

```
量 → 展开链 → 跑 → 再量 → 验收（没过就减半、旁路或退回）→ 只有量不出来的才问用户
```

平时一条命令走完：`sp.py post <项目名> --upgrade`。它自己量、展开、跑、验收、做母带、和原整曲版对比，说明在 `mixing.md`。

| 想要 | 命令 | 说明 |
|---|---|---|
| 混音加母带，和原整曲版对比 | `sp.py post` | `mixing.md` |
| 只处理人声 / 只混音 | `sp.py vocal` / `sp.py mix` | `mixing.md` |
| 低频、鼓、音色、音质升级 | `sp.py upgrade` | `instrument-upgrade.md` |
| 扒成 MIDI / 出谱子 | `sp.py notes` / `sp.py score` | `transcription.md` |
| 某一拍静音、甩延时、断带 | `sp.py moves` | `local-moves.md` |
| 带效果链的 REAPER 工程 | `sp.py session-mix` | `session.md` |
| 母带后检查 / 发行打包 | `sp.py gates` / `sp.py deliver` | `master/README.md` |

下面是手动一步一步走的办法，查问题或单独处理一条轨时用：

1. `sp.py measure <项目名>` 量分轨、整曲和它们之间的关系，写 `01_analysis/post-measure.json`。
2. `sp.py post-atoms resolve <post-measure.json> --role lead_vocals --bpm 98 --key A --scale minor --out 主唱链.yaml`。每个步骤都写着跑、跳过、要别的命令、到这一步重新量，和原因。没越线的不做。
3. `sp.py fx apply <分轨.wav> --chain 主唱链.yaml --out <新文件.wav>`。要键控的步骤在 `note` 里写了用哪条轨，加 `--sidechain`。
4. 再量一次，用 `post_atoms.verify` 判每一步有没有做到。做不到按 `fallback` 处理。
5. 写着 `ear` 的，把那道选择题（最多 3 个选项）拿去问用户。

三类文件分开放：声音上的动作在 `atoms/`，顺序和取舍在 `chains/`，阈值在 `targets/`。改线改 `targets/`，改做法改 `atoms/`，改顺序改 `chains/`，都不用动代码；改完跑 `sp.py post-atoms check --strict`。

- 后期原子和 `references/atoms/` 的十维音乐原子是两套东西：不进 Style，不参与抽样，不进账本。两边靠旁表对上。
- 所有数值都是待确认假设（`status: assumption`），没有盲听过。脚本只说量到多少、越没越线，不说好不好听。
- 原件不动；不重采样；不加底噪、嘶声；不收任何去水印、躲检测的做法（`check` 会查这些词）。
- 别的几节各有各的说明：人声和混音 `mixing.md`，扒带扒谱 `transcription.md`，伴奏升级 `instrument-upgrade.md`，时间轴手法 `local-moves.md`，REAPER 混音工程 `session.md`，母带、检查和交付 `master/README.md`。

## 测量

`scripts/post_measure.py`，命令 `sp.py measure`。只量，不处理，也不判好坏；听感一律出选择题问用户。

### 怎么跑

| 要做的事 | 命令 |
|---|---|
| 量整个项目（分轨 + 选定的整曲） | `sp.py measure <项目名>`，写 `01_analysis/post-measure.json` 和 `post-measure.md` |
| 量一条轨 | `sp.py measure <文件> --role lead_vocals`；不写 `--role` 只量通用指标 |
| 量一个分轨目录，加整曲 | `sp.py measure <目录> --mix <整曲> --out <目录>` |
| 指定流派族 | `--family rap`；项目模式不写就按 `genre_template` 对应 |
| 看每个指标怎么算、出处 | `sp.py measure --list`（`--json` 给程序读） |
| 自测 | `sp.py selftest-post --only measure` |

### 给别的脚本用

```python
import post_measure as pm
t = pm.measure_track(x, sr, role="lead_vocals")        # t["metrics"]["sibilance_ratio_db"]
m = pm.measure_mix({"lead_vocals": (x, sr), ...}, (mix, sr), sections=[...])   # m["metrics"]、m["per_stem"][角色]、m["sections"]
c = pm.compare_versions(before, after, sr, role="lead_vocals")                 # c["metrics"]["consonant_loss_db"]、c["delta"][单轨指标]
hits = pm.evaluate(t, pm.load_targets("pop"))          # 越过阈值的清单：指标、量到的数、阈值、建议的方向、出处
```

- 指标名写在 `METRICS` 里，后期原子的 `when` / `verify` 引用的就是这些名字，不要改名。
- 量不出来的指标是 `None`，原因在 `skipped`；`when` 遇到 `None` 按“不触发”处理。
- `delta` 是等响、对齐之后的“处理后减处理前”。电平类指标的 `delta` 已经扣掉了等响增益（`gain_match_db`）。

### 指标分五组

| 组 | 看什么 | 主要指标 |
|---|---|---|
| 单轨（整曲也用） | 响度、动态、瑕疵、频谱、立体声、瞬态、空间 | `lufs_i` `lra_lu` `true_peak_dbtp` `crest_db` `psr_db` `dc_offset` `clip_runs` `click_count` `hf_cutoff_hz` `spectral_tilt_db_oct` `band_*_db` `resonance_*` `low_corr` `width_db` `mono_fold_loss_db` `transient_index_db` `reverb_tail_s` |
| 人声（主唱、和声才量） | 齿音、爆破音、气口、音高 | `sibilance_ratio_db` `ess_to_vowel_db` `plosive_count` `breath_level_db` `pitch_dev_cents` `vibrato_rate_hz` |
| 分轨之间 | 主唱对伴奏、遮蔽、底鼓和贝斯、串音、和整曲的残差 | `vocal_to_inst_db` `vocal_masked_ratio` `kick_masked_ratio` `bleed_db` `shared_db` `stems_residual_db` |
| 两条轨 | 时间差、极性 | `pair_lag_samples` `pair_polarity` `pair_corr` |
| 处理前后 | 有没有伤到不该动的 | `consonant_loss_db` `midband_loss_db` `below8k_diff_db` `null_residual_db` |

### 看数之前要知道的

- **齿音比** `sibilance_ratio_db` 是 5–10 kHz 电平的 95% 分位减全频带的 95% 分位，不挑帧，所以去齿音前后能直接比。齿音不到发声时间的 5% 时会偏低。去齿音的中心频率看 `detail.vocal.sibilance_peaks`，常常不止一个峰。
- **共振** 会把一直反复的音（主音、持续音）也算进来。动手前对照调性：频率正好是调内音的，先当音乐看。
- **串音** 分两个数。`shared_db` 只说“有多少成分两条轨都有”；`bleed_db` 只在方向说得通时才有值，否则是 -60。Suno 的分轨会在没声音的地方关成静音，方向经常判不出来，这时看 `shared_db`。高于 -10 多半是同一个声音被拆成两条，不是漏音。
- **主唱对伴奏** `vocal_to_inst_db` 的伴奏含和声轨。Suno 把主唱和和声拆得不干净时，同时看 `vocals_to_inst_db`（主唱加和声对器乐）。论文的量法没读到，和论文的数不保证可比。
- **音高** 只认单声部。多个声部叠在一条轨上的和声，基频、音准、颤音都不可信；滑音和蓝调音也会算成偏差。
- **混响尾** 把乐器自己的余音也算在内，2 秒左右的尾巴会低估一成多。
- **咔哒** 会把个别很尖的辅音、鼓点算进来，所以规则定在 10 个以上才报；位置在 `detail.click_times_s`，听了再修。
- **起音** 靠频谱通量，软起音的铺底和贝斯会偏少。

### 目标和阈值：`targets/*.yaml`

一个流派族一份：`default` `pop` `rap` `rnb` `rock` `edm` `ballad` `jazz_acoustic` `cinematic`。读的时候先读 `default`，再用本族的覆盖：`band_target` 整块换，`rules` 按 `id` 换，写 `off: true` 表示这一族不用这条。`genres` 列的是 `genre-templates` 的模板 id，新加模板时在对应的族里补上。

- 每个数都标了 `status: assumption` 和 `source`。`source` 写“推定”的没有外部依据。改阈值只改这里，不改代码。
- 一条规则：`{id, metric, op, value, roles, suggest, status, source}`。`op` 可以是 `>` `>=` `<` `<=` `abs>` `outside`（配 `[下, 上]`）。`roles` 写角色名，或 `any`（所有）、`stems`（除整曲外）、`vocals`、`rhythm`、`music`、`whole`。`scope: section` 对每个段落判，`scope: compare` 对处理前后判（单轨指标写在这里时比的是差）。`if` 是附加条件，全满足才触发。
- `band_target` 是整曲的频带形状：每倍频程的能量，减去 150 Hz–10 kHz 五段的均值，和整体响度无关。
- 加载时会检查指标名、比较符、范围、角色和出处，写错就报错。

## 后期原子

一条原子是一个动作：在哪类轨上、什么情况下、用哪个处理器、参数多少、做完怎么算做到了。写在 `atoms/<阶段>.yaml`，格式和各项清单见 `schema.yaml`。

| 要做的事 | 命令 |
|---|---|
| 核对全库（字段、适配器、参数范围、指标名、引用、旁表、禁用词） | `sp.py post-atoms check [--strict]` |
| 看各阶段各适配器有多少条 | `sp.py post-atoms stats` |
| 按阶段、角色、族、指标、适配器、文字查 | `sp.py post-atoms query --stage vocal --metric crest_db` |
| 看一条的全部内容 | `sp.py post-atoms show VOC.deess.split-band` |

```yaml
- id: VOC.deess.split-band
  name: 分频去齿音
  stage: vocal                         # 十二个阶段之一，决定写在哪个文件
  roles: [lead_vocals, rap_vocal, vocal_bus]
  adapter: deesser                     # sp.py fx list 里有的名字；现在还没有能做的写 none，另写 tool
  params:
    freq_lo: {value: 5500, unit: Hz, range: [4000, 8000], from: {metric: sibilance_hz, scale: 0.75}}
  when: {metric: sibilance_ratio_db, op: ">", value: -14, rule: sibilance}
  verify: {metric: sibilance_ratio_db, op: "<=", value: -0.8, basis: delta, also: [...]}
  fallback: halve
  amount: [max_reduction_db]
  order: 30
  conflicts: [VOC.deess.wide]
  source: …
  status: assumption
```

- `when`：`always` 恒做；`request` 点名才做（效果类）；其余是条件，`also` 里的要一起成立。写了 `rule` 的，数跟着 `targets/` 按流派族换，`check` 会核对两边一致。缺指标按没触发处理，并写明缺哪个。
- `skip_if`：触发了也不适合做的情况。例如两条轨其实是同一个声音被拆开时，不单推主唱。
- `from`：参数跟着量到的数走，再夹回 `range`。`range` 是推荐范围，不是适配器能到的范围。
- 高频细线：单独一条用 `REP.ring.notch`；两条以上用 `REP.ring.comb`，只挖落在 400 Hz 倍数上的，每条一段窄陷波。不在倍数上的多半是长音的谐波，不挖。
- `recheck`：前面有步骤会改变这个数，这一步先不定，跑到这里重新量再判（库里用 `post_atoms.recheck`）。
- `verify` 的 `basis`：`after` 做完的数；`delta` 做完减做之前（已等响，除了 `lufs_i`、`rms_dbfs`、`active_rms_dbfs` 三个）；`toward` 离目标近了多少；`chain` 整条链的前后（`verify` 要另给 `chain_compare`；没过时返回 `revert_to: chain`，整条链退回输入文件，只撤最后一步会留下没还原的电平）。
- `fallback: halve` 是减半再试一次。没过是因为动得不够时，减半只会更少，`verify` 会直接说旁路。
- 起伏压没压平，压缩看 `lra_lu`，骑行看 `phrase_spread_change_lu`（只比一段之内的起伏；骑行故意留着段和段的差，用整条的数会把它当成没做到）。`momentary_spread_lu` 只适合当触发：它的窗口从最响处往下数 15 LU，压平以后更多轻的地方掉进窗口，数反而会变大。
- `adapter: none` 的那些不会假装能跑：`resolve` 把它们列成“要别的命令”，`tool` 写着用哪个命令（多数由 `sp.py mix`、`upgrade`、`notes` 自己做），没做成命令的写着手工做法。

加一条之前先查有没有：同一件事只留一条，不同的力度写成 `presets`，只适用某些流派的写 `family`。

## 链预设

`chains/<角色>.yaml` 是这个角色的有序步骤加发送，`chains/routing.yaml` 是总线和返回（混响、延迟）。`default` 必有；别的流派族写 `extends`，只写不同的地方。

| 键 | 意思 |
|---|---|
| `steps` | 整条重写。写 `VOC.eq.mud`，或 `{atom, preset, params, when, skip_if, key, why}` |
| `set` | 改上一级里某几步：`{原子 id: {preset 或 params}}` |
| `add` / `remove` | 加几步（`after` 或 `before` 定位置）；去掉几步 |
| `sends` / `set_sends` | 发送：`{to, level_db, when, skip_if}`；`set_sends` 写 `null` 是去掉这一路 |

- 看展开结果：`sp.py post-atoms chain drums --family rap`；总线和返回也能看：`chain vocal_bus`、`chain plate`。
- 同一阶段里按原子的 `order` 排，要反着来得写 `reorder: 理由`，否则 `check` 报错。
- 分轨的链都是先拉到 −18 LUFS 工作电平，最后还原：压缩、饱和的门限写的是绝对电平。中间什么都没触发时，这两步也省掉。
- 返回链上的混响和延迟都是 `mix = 1`，只出湿声；`level_db` 是相对这条轨推子之后的送出量。
- 一首歌里同一个声音的几条轨（`shared_db` 高）要绑成一组处理，不分开推。
- 去齿音和压刺耳的动态均衡先在人声轨、鼓轨上做。整曲上只有频带偏差越线才做：镲片会让它们一直在动（默认参数放在整曲上，本机量到 35% 的时间在压）。

给别的脚本用：

```python
import post_atoms as pa, fx_registry
chain = pa.load_chain("lead_vocals", "pop")
steps = pa.resolve(chain, pa.metrics_for(report, "lead_vocals"), context={"bpm": 98, "key": "A", "scale": "minor"})
for s in steps:                       # s["status"]: run / skip / manual / recheck；s["reason"] 写着依据
    if s["status"] == "recheck":      # 跑到这一步，用新量的数再判
        s = pa.recheck(s, new_metrics, context)
y, log = fx_registry.apply_chain(x, sr, pa.to_fx_chain(steps), ctx)
r = pa.verify(step, before, after, pm.compare_versions(x, y, sr, role), info)    # r["passed"]: True / False / None（判不了）
again = pa.halve(step)                # r["action"] 是 halve 时减半再试一次；是 bypass 就用这一步之前的
```

`verify` 判的是“这一步做到它要做的没有”，要拿这一步的前后来比，不能拿整条链的前后；只有链尾的还原电平例外，它要的是链的输入和最后的输出，用 `chain_compare=pm.compare_versions(链的输入, 现在, sr, role)` 给。轨间指标（遮蔽、主唱对伴奏）要把处理过的轨放回去，和别的轨一起重新量。

## 旁表

`references/atoms/local-post.yaml`：段落矩阵里选了某条音乐原子，Suno 没做到，而这件事属于混音或效果，就照这张表在分轨上补，不为它再生成一轮。

- 查：`sp.py post-atoms for-atoms <音乐原子 id…>`。能补的给做法、动哪几条轨、用哪几条后期原子、送哪个返回；补不了的给原因。
- 前提是分轨上有这个素材。编曲、演奏、唱法本身没有的，后期变不出来，写在 `why_none` 里。
- Suno 已经做到的不要再做一遍。先看 `sp.py audit` 和听题答案，缺了再补。
- 原子库各维的 yaml 不改；这张表的 id 和参数由 `sp.py post-atoms check` 核对。
