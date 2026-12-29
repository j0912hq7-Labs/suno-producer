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
| 主唱和和声拆开、去混响、修糊掉的人声（点名才做） | `sp.py vocal-models` | `mixing.md` 的“人声模型” |
| 低频、鼓、音色、音质升级 | `sp.py upgrade` | `instrument-upgrade.md` |
| 修音、改单个音（2026-12-28） | `sp.py vocal --tune natural`，混音里 `sp.py post --want VOC.tune.notes`；改表后 `--notes-table` | `tuning.md` |
| 扒成 MIDI / 出谱子 | `sp.py notes` / `sp.py score` | `transcription.md` |
| 某一拍静音、甩延时、断带 | `sp.py moves` | `local-moves.md` |
| 加速版、放慢版、补尾巴、几段接起来 | `sp.py versions` | 下面“点名才做的小功能” |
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

### 指标分六组

| 组 | 看什么 | 主要指标 |
|---|---|---|
| 单轨（整曲也用） | 响度、动态、瑕疵、频谱、立体声、瞬态、空间 | `lufs_i` `lra_lu` `true_peak_dbtp` `crest_db` `psr_db` `dc_offset` `clip_runs` `click_count` `hf_cutoff_hz` `spectral_tilt_db_oct` `band_*_db` `resonance_*` `low_corr` `width_db` `mono_fold_loss_db` `transient_index_db` `reverb_tail_s` |
| 人声（主唱、和声才量） | 齿音、爆破音、气口、音高 | `sibilance_ratio_db` `ess_to_vowel_db` `plosive_count` `breath_level_db` `pitch_dev_cents` `vibrato_rate_hz` |
| 分轨之间 | 主唱对伴奏、遮蔽、底鼓和贝斯、串音、和整曲的残差 | `vocal_to_inst_db` `vocal_masked_ratio` `kick_masked_ratio` `bleed_db` `shared_db` `stems_residual_db` |
| 两条轨 | 时间差、极性 | `pair_lag_samples` `pair_polarity` `pair_corr` |
| 处理前后 | 有没有伤到不该动的，一共改了多少 | `consonant_loss_db` `midband_loss_db` `below8k_diff_db` `null_residual_db` `spectral_distance` `delta_onset_corr` |
| 高频毛病（整曲和没写 `--role` 的文件才量） | 两侧缺块、会动的闪烁、高频不跟音乐走；只量不判，没有合格线 | `side_hole_ratio` `side_hole_5_10k` `side_hole_10_16k` `side_hole_16_20k` `hf_shimmer_per_s` `hf_incoherence` |

### 看数之前要知道的

- **齿音比** `sibilance_ratio_db` 是 5–10 kHz 电平的 95% 分位减全频带的 95% 分位，不挑帧，所以去齿音前后能直接比。齿音不到发声时间的 5% 时会偏低。去齿音的中心频率看 `detail.vocal.sibilance_peaks`，常常不止一个峰。
- **共振** 会把一直反复的音（主音、持续音）也算进来。动手前对照调性：频率正好是调内音的，先当音乐看。
- **串音** 分两个数。`shared_db` 只说“有多少成分两条轨都有”；`bleed_db` 只在方向说得通时才有值，否则是 -60。Suno 的分轨会在没声音的地方关成静音，方向经常判不出来，这时看 `shared_db`。高于 -10 多半是同一个声音被拆成两条，不是漏音。
- **主唱对伴奏** `vocal_to_inst_db` 的伴奏含和声轨。Suno 把主唱和和声拆得不干净时，同时看 `vocals_to_inst_db`（主唱加和声对器乐）。论文的量法没读到，和论文的数不保证可比。
- **音高** 只认单声部。多个声部叠在一条轨上的和声，基频、音准、颤音都不可信；滑音和蓝调音也会算成偏差。
- **混响尾** 把乐器自己的余音也算在内，2 秒左右的尾巴会低估一成多。
- **咔哒** 会把个别很尖的辅音、鼓点算进来，所以规则定在 10 个以上才报；位置在 `detail.click_times_s`，听了再修。
- **起音** 靠频谱通量，软起音的铺底和贝斯会偏少。
- **频谱距离** `spectral_distance`：两版对齐、等响以后，频谱一共差多少。同一个文件是 0，越大改得越多。它只说改了多少，不说改好还是改坏。拿一首 Suno 歌量过几个例子，好有个概念：1 kHz 加 2 dB 约 0.12，MP3 192k 约 0.27，鼓头压低 3 dB 约 0.10，换成另一首歌约 2.6。
- **起音相关** `delta_onset_corr`：改动是不是集中在鼓点、拨弦这些起音上。接近 0 是没关系；明显大于 0（约 0.3 以上）是起音被削掉了，常见于压缩、限幅、降噪过头；明显小于 0 是起音被抬高了，或者拿掉的是起音以外的东西（比如只压了铺底）。两版几乎一样时没有这个数。0.3 是待确认假设。
- **听感距离**（Zimtohrli，可选）：按人耳模型算的距离，0 是听不出差别。装了 `.venv-post` 才有，只写进 `post` 的报告，不参与判断。
- **差值文件** `listen/delta.wav`：原整曲版减重混版（对齐、等响以后），听到的就是被拿掉和加进去的东西。里面能清楚听出人声或鼓，说明动到了它们；它本来就很轻，要开大一点听。
- **高频毛病** 三样的可信度不一样（24 个 Suno 整曲、7 份别的录音实测）。两侧缺块大体分得开：10–16 kHz 一段 Suno 3–28%，别的录音 0–9%，有几首重叠；从 YouTube 转存的也有 20–27%，所以先问清来源。
  闪烁只分出一部分：Suno 每秒 5–14 个，别的录音 2–9 个，沙锤、碎镲、气声都会数进来，只拿来比同一首的前后两版。不跟音乐走分不开，只当参考。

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

## 高频修复（点名才做）

整曲高频常见的三种毛病，各有一条修复。默认都不跑，用户点名或听出毛病才做。没量到这个毛病就原样返回，一个样本都不动。

| 听到什么 | 看哪个指标 | 点名 | 单独用的名字 |
|---|---|---|---|
| 一根一直响的细声 | `hf_ring_count` `hf_ring_max_db` | `REP.ring.whistle` | `whistle_remove` |
| 高频像水声，沙沙地闪 | `hf_shimmer_per_s` | `REP.shimmer.dynamic` | `deshimmer` |
| 左右一会儿宽，一会儿缩到中间（戴耳机才明显） | `side_hole_ratio` 和分频段的三个 | `REP.side.hf-fill` | `side_hf_fill` |

- 跟着混音做：`sp.py mix <歌> --want REP.ring.whistle,REP.shimmer.dynamic,REP.side.hf-fill`，`sp.py post` 一样。
- 只修一个文件：`sp.py fx apply <输入.wav> --out <新文件.wav> --fx side_hf_fill`。三个一起做就写一个链文件（三行，`- fx: whistle_remove`、`- fx: deshimmer`、`- fx: side_hf_fill`），用 `--chain`。做没做、用了几成，屏幕上会说。
- 次序固定：先细线，再闪烁，再补两侧，补频宽（`REP.hf.extend`）最后。反过来会把中间的毛刺也复制到两侧。混音链里已经排好。
- 只挂在整曲上。分轨上不做：补两侧要从整曲的中间声道取材，而且默认的混法是原整曲加差值，分轨上修了，整曲里那一份还在。
- 每一条改完都过保真门（`scripts/fidelity_gate.py`）：处理频段外的信噪比 50 dB 以上，整首算一遍，每 85 毫秒一小块再各算一遍，所以安静段落里混进来的一声咔嗒也拦得住；高频能量不离谱、真峰值不多出 0.3 dB、处理的那段频率折成单声道不多掉、左右相关不多降、毛病真的变轻。过不了就用 75%、50%、25%，再不过就用原声。写新的修复类效果直接用它：`from fidelity_gate import gate, ADD, CLEAN`。
- `REP.ring.whistle` 会认音乐：离音符近的、长音的谐波（方波、脉冲波的音色也认得）、镲片和铃的泛音都不碰。先跑过 `sp.py notes` 的歌只避开歌里出现过的音，没跑过就避开每个半音。原来默认会跑的 `REP.ring.notch`、`REP.ring.comb` 不看音符；点名了这一条，那两条让路。
- `REP.shimmer.dynamic` 左右一起找闪点，压多少各看各的。左边在闪时，右边同一频率上一直响的音基本不跟着变轻（合成信号里多半只低 0.3 dB，最多 3 dB）；0.3 秒以内的短音还是会低几 dB。
- `REP.side.hf-fill` 只补突然缺掉的块。高频一直偏窄的不算毛病；真要整首补宽，用 `sp.py fx apply … --fx side_hf_fill --set what=narrow` 单独出一版，听了再说。补宽有底线：左右相关不低过 0，折成单声道最多多损失 2 dB，超过就少补一点。用之前先看 `mixing.md` 里关于它的两条提醒。
- 实测 4 首 Suno 整曲：两侧缺块从 11–20% 降到 2% 以下，闪烁减少约八成，改动比整曲低 35–48 dB。改得很小，听不听得出来、是不是更好听，还没有人听过。

## 点名才做的小功能

默认都不跑。不点名时，`sp.py mix`、`sp.py deliver` 做出来的东西和以前一样。

| 想要 | 怎么做 |
|---|---|
| 闪光混响：尾巴里一层层往上叠高八度 | `sp.py mix <歌> --want SPC.shimmer.octave` |
| 哇音 | `sp.py mix <歌> --want MUS.fx.wah` |
| 鼓的装饰音：重音前补一下轻的 | `sp.py moves apply` 的 `flam`，写法见 `local-moves.md` |
| 一句人声放慢降调，垫在原句后面 | `sp.py moves apply` 的 `slowed`，同上 |
| 结尾断了：最后一个音还响着就没了 | `sp.py versions tail <混音或母带.wav> --out <新文件.wav>` |
| 加速版、放慢加混响版 | `sp.py deliver <歌> --sped-up --slowed`；只有一个文件时用 `sp.py versions sped-up <母带.wav> --out <目录>`，放慢版把 `sped-up` 换成 `slowed` |
| 几段接成一首：两个 take 各取一半、剪短、换顺序 | `sp.py versions splice --part "A.wav@-b17" --part "B.wav@b17-" --bpm 98 --offset 0.42 --out <新文件.wav>` |

- **闪光混响**送哪几条轨写在 `mix-defaults.yaml` 的 `returns.shimmer`：先找合成器和吉他，没有就送键盘，再没有才送主唱（主唱响，送得比乐器少 8 dB）。想换轨、换电平，改 `mix-plan.yaml` 里那条轨的 `sends`。只出湿声，走返回，`--skip SPC.shimmer.octave` 就关掉。
- **哇音**点名以后吉他、键盘、合成器三条轨都会做；只要一条，就把计划里另外两条的这一步改成 `skip`。默认弹得越重峰越高；跟着拍子扫，把这一步的 `params` 写成 `{mode: beat, note: 1/2, offset_s: 第 1 小节在第几秒}`。只要某几小节，用 `sp.py moves apply` 的 `fx`，写 `chain: [{fx: wah}]`。
- **补尾巴**文件会变长，所以混音里不自动做。硬断的，断点以前逐样本不变。剪断的地方带着一小段淡出（大约 100 毫秒以内）的，那一段已经不是原来的声音，去掉它，从淡出开始的地方接；去掉了多少毫秒、从第几秒开始是新做的，打印出来，也写在 `.versions.json` 的 `fade_ms`、`cut_at_s`，再往前逐样本不变。结尾已经自己收住的、有长淡出的不动，也不写文件；淡出有多长是估的，说是长淡出可你听着确实断了，就先把变轻的那一段剪掉再补。接上的尾巴不会比断点前更响，样本峰和真峰都不超过。
- **加速版、放慢版**是派生版本，不替代主版本：默认 1.25 倍（升 3.86 个半音）和 0.85 倍（降 2.81 个半音，另加 3 秒混响），文件名和报告里都写倍率。变完重新过响度和真峰值，不再做 EQ 和压缩。只变速不变调用 `sp.py stretch`。
- **拼接**在接点前后半拍以内找两边最像的位置再淡化，不变速。报告写每个接点挪了几毫秒、有多像、响度差多少；差超过 1.5 dB 会提醒。速度或调不一样的先用 `sp.py stretch` 对好。后一段从文件开头接时，前面没有声音可用，只会往后挪；鼓点对不准会提醒你把起点往后写一拍。前一段到文件结尾、后一段从文件开头的（循环素材首尾相接），两边没有重叠的声音可以比，按原位接，不挪。终点写得比文件长，就接到文件结尾为止，会说一声。淡化的地方不比两边原来更高，淡化以外逐样本不变。
- 这几个命令都**不盖掉已有的文件**：输出名等于输入就停下；同名的旧文件改名 `.old1`、`.old2` … 留着，它的 `.versions.json` 跟着改名；旧文件正开着、改不了名，就不动它，新的写成 `-2`。先写临时文件，全做完才换成正式名字，中途断掉不会留下半个文件。
- 参数的线都是推定，好不好听还没有人听过。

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
