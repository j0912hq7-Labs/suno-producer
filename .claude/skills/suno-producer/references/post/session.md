# REAPER 混音工程（sp.py session-mix）

`scripts/session_fx.py` 把分轨写成带效果链的 `.rpp`：分轨 → 总线文件夹 → 发送返回 → 混音总线。装了 REAPER 就读回参数核对，也可以无界面渲染。它和 `sp.py pack` 的区别：那个工程只摆分轨、不带效果；这个带全套效果、发送、侧链和包络。

重混只和 Suno 原整曲并排放，不替换它。交付和母带照旧走 `finish`。

## 怎么跑

| 要做的事 | 命令 |
|---|---|
| 按默认计划写工程，读回核对 | `sp.py session-mix <项目名或分轨目录> [--family 族]` |
| 再渲染混音 | 加 `--render`；`--bits 24` 另转一份 24-bit |
| 再渲染每条总线 | 加 `--groups` |
| 核对接线 | 加 `--bypass-fx`：效果全旁通、推子归零渲染一次，和分轨直接相加比残差，要在 −80 dBFS 以下 |
| 用现成的或手改过的计划 | `sp.py session-mix --from-plan session-plan.json` |
| 只检查计划 | `sp.py session-mix --check-plan session-plan.json` |
| 看能写哪些效果 | `sp.py session-mix --list-fx` |
| 自测 | `sp.py selftest-post --only session-fx`（约 1 分钟） |

项目的输出在 `06_mix/session/`：`session.rpp`、`session-plan.json`、`session-report.json`、`fx-readback.md`、`render/`。只给分轨目录时放在它旁边的 `session_mix/`。`--out` 可以改。

退出码：0 完成；1 读回对不上或渲染核对不过；2 参数、计划或输入有误；3 要渲染但没有 REAPER、超时或被弹窗卡住。没有 REAPER 时照样写工程，报告里写明没读回。

分轨只引用，不复制、不改。要拷到别的电脑用 `--copy`，分轨进 `media/`，工程写相对路径。

## 默认计划做什么

数都在 `scripts/data/reaper/default-plan.yaml`，**全部是待确认假设**，改数改那里。先测量，条件不满足的步骤不加，没加的写进报告。

- **余量**：分轨直接相加的峰值超过 −6 dBFS，就把每条轨的推子同样降下来，相对平衡不变。
- **每条轨**：高通；主唱、和声、贝斯加压缩；主唱的均衡和去齿音量到了才加。高通切掉的响度超过 0.5 LU 就把频率往下降，降不下来就不加。
- **压缩阈值**：按这条轨自己的电平和想压多少（`target_gr_db`）算，不写死 dBFS。处理后响度变了，用推子补回来（±3 dB 以内）。
- **侧链**：鼓 → 贝斯最多让 3 dB，主唱 → 音乐总线最多让 1.5 dB。键控走 3/4 声道的推子前发送。
- **返回**：混响一条、延迟一条。主唱分轨自带的尾巴超过 1 秒时，混响换成短的，发送再降 4 dB。
- **包络**：主唱句间忽大忽小时画骑行（压缩之前）；延迟的发送平时关着，只在句尾最后 350 ms 打开，最多 12 处；副歌的音乐总线没比主歌响够时抬 0.7 dB。
- **对照轨**：Suno 原整曲在最上面一条，默认静音，不进混音总线。
- **混音总线**不压、不限，响度交给母带。

段落和速度从 `project.json` 的 `sections`、`bpm` 读。没有速度时网格不能用，延迟也不加。

## session-plan 的字段

JSON 或 YAML，`schema` 写 `suno-session-plan/1`。除 `tracks` 外都可以不写。不认识的键会报错。所有 `id` 用字母、数字、`_`、`-`，轨、总线、返回、发送之间不能重名，`mix` 留给混音总线。时间单位秒，dB 写 −150 就是关掉。

| 块 | 字段（括号里是默认值） |
|---|---|
| 顶层 | `title`、`family`、`sample_rate`(48000)、`tempo`{`bpm`、`time_sig`([4,4])}、`tail_s`(2.0，歌尾多渲染几秒)、`notes` |
| `tracks[]` | `id`、`file`、`bus`(mix)、`role`、`name`、`gain_db`(0)、`pan`(0，−1 到 1)、`mute`、`polarity`(+)、`offset_s`(0)、`trim_db`(0，素材增益，在效果之前)、`fx[]` |
| `buses[]` | `id`、`name`、`parent`(mix)、`gain_db`、`pan`、`mute`、`fx[]` |
| `mixbus` | `name`、`gain_db`、`pan`、`mute`、`fx[]` |
| `returns[]` | `id`、`name`、`bus`(mix)、`gain_db`、`pan`、`mute`、`fx[]`。混响、延迟的 `mix` 要写 1 |
| `sends[]` | `id`、`from`、`to`、`db`(0)、`mode`(post-fader，另有 pre-fader、pre-fx)、`dest`(main，另有 sidechain)、`pan`、`polarity`、`mute` |
| `envelopes[]` | `param`、`target`、`points[]`、`active`(true) |
| `markers[]` | `name`、`start_s`、`end_s`。有 `end_s` 写成区域，没有写成标记 |
| `reference` | `file`、`gain_db` |

**效果**：`{fx: compressor, threshold_db: -24, ratio: 3, wet: 1.0, bypass: false}`。名字和参数跟 `sp.py fx` 一样（`sp.py fx show <名字>` 看参数），也可以把参数放进 `params`。写音符长度（`note: "1/8d"`）的效果要有速度。

**包络**的 `param`：

| 写法 | 位置 | 点 |
|---|---|---|
| `volume` | 推子后，和推子相乘 | `{t, db, shape}` |
| `volume_prefx` | 效果之前，骑行用它 | 同上 |
| `mute` | 静音 | `{t, v}`，v=1 是静音 |
| `send:<发送 id>` | 发送量，和发送推子相乘；不用写 `target` | `{t, db, shape}` |

`shape` 是 `linear`（默认）、`hold`（静音包络的默认）或 `smooth`。

**会被拦下的接法**：信号绕圈；用了侧链的效果但没有 `dest: sidechain` 的发送；一条轨和它的上级总线都收侧链（实测 3/4 声道的键控会从子轨漏进上级的检波）。

```json
{"schema": "suno-session-plan/1", "sample_rate": 48000, "tempo": {"bpm": 98},
 "buses": [{"id": "drum_bus"}, {"id": "bass_bus", "fx": [{"fx": "ducker", "threshold_db": -30, "range_db": 3, "ratio": 4}]}],
 "tracks": [{"id": "drums", "file": "05_stems/drums.wav", "bus": "drum_bus"},
            {"id": "bass", "file": "05_stems/bass.wav", "bus": "bass_bus", "fx": [{"fx": "hpf", "freq_hz": 30}]}],
 "sends": [{"id": "key", "from": "drum_bus", "to": "bass_bus", "mode": "pre-fader", "dest": "sidechain"}]}
```

相对路径按计划文件所在的目录找。

## 效果映射

没有对应的参数逐条写进报告的“换算说明”，没有对应的效果跳过并写原因。`sp.py session-mix --list-fx` 打印的是代码里的现行版本。

| 计划里的名字 | 落到 | 和 `sp.py fx` 的差 |
|---|---|---|
| eq hpf lpf peak low_shelf high_shelf notch tilt gain linear_phase_eq | ReaEQ | 曲线一致（频响差 0.01 dB 级），相位变成最小相位；tilt 是拟合，偏差写在说明里 |
| compressor opto_leveler | ReaComp | rms 检波：平均响度差 −0.17 dB，单条 −0.34 到 +0.12。peak 检波：平均 +0.12 dB，单条 −1.65（贝斯）到 +1.06（主唱） |
| ducker | ReaComp 外部侧链 | 最多让多少用干湿比做，上限是写的数的 1.0–1.1 倍 |
| gate_expander | ReaGate | 是门不是扩展器，低电平处多压约 6 dB |
| multiband_comp deesser | ReaXcomp | 粉噪声多压 1.65 dB，分频点附近的单频最多多压 5 dB；左右取较大的检波。deesser 只收 `threshold_mode: absolute` |
| limiter_tp | ReaLimit | 残差约 −28 dB |
| reverb | ReaVerbate | 按实测的 RT60 表换算，粉噪声电平差 0.4–0.6 dB；plate、room、hall 是同一个算法；第一个反射固有晚 25.3 ms |
| delay slapback tape_echo | ReaDelay（来回延时用自带 JSFX） | tape_echo 没有抖晃和饱和 |
| saturate exciter transient_shaper | 自带 JSFX | saturate 按三次谐波对齐，不过采样；后两个是近似换算 |
| ms_width mono_below time_shift dc_remove polarity tremolo | 自带 JSFX | ms_width、tremolo 残差 −128 dB 以下；mono_below 的分频更缓 |
| chorus flanger phaser | 自带 JSFX | 近似，没有标定，电平差 1 dB 以内 |
| js | 自带的任意 JSFX，或第二个目录里的 | `{fx: js, path: "loser/Saturation", values: [20]}`；第二个目录见下面 |
| vst3 | 可选的 VST3 | 见下面 Dragonfly 一节 |

没有映射的：match_eq、dynamic_eq、clipper、denoise、dehum、音高类等。先用 `sp.py fx apply` 离线做好，再把结果当作轨的 `file`。骑行、淡入淡出写成包络。

标定数在 `scripts/data/reaper/calibration.yaml`，在 REAPER 7.84、48 kHz 上量的。换 REAPER 大版本后重跑自测，对不上就重量。

## 怎么确认效果真的生效

REAPER 渲染返回 0 不代表效果生效：缺插件、缺 JSFX 时它会静默变成直通。所以：

1. 效果器的状态块由脚本直接写进工程。没有 REAPER 也能写。
2. 有 REAPER 时用 ReaScript 打开工程，把每个参数的原始值和显示文字读回来，和想要的物理量比，写进 `fx-readback.md`。轨、文件夹、发送、包络、标记也一起核对。
3. 哪个效果器读回不对，就改用 ReaScript 设参数，再取回状态块。ReaXcomp、多抽头的 ReaDelay、超过 5 段的 ReaEQ 不能走这条路，只能直接写。
4. 还不对就列进报告，返回 1。

两条路写出来的工程渲染相减，峰值 −144.5 dBFS。

## REAPER 怎么被调用

- 每次用一个临时的私有配置目录（`-cfgfile`），用完删掉。不读、不改用户的 REAPER 配置；用户开着的 REAPER 不碰，只在报告里记进程号。
- 默认每次最多等 300 秒，超时就按进程号结束自己启动的那个，把停在哪个窗口写进错误，返回 3。
- **波形缓存**写到私有目录，不在分轨旁边留 `peaks` 文件夹。用户自己双击打开工程时，按用户自己的 REAPER 设置来，那时可能会在分轨旁边生成。
- 私有配置里关了启动时的新版本检查。
- **不出窗口**：REAPER 开在一个看不见的桌面上（`scripts/quiet_desktop.py`），不出现在屏幕上，也不抢焦点。`sp.py session --render` 也一样；只有加了 `--reaper-config user`、用你自己的配置时照旧开窗口，因为可能要你点对话框。
- **抖动缺陷**：REAPER 7.83–7.85 渲染时加抖动有缺陷，7.86 修了。这里一律渲染成 32-bit float、不加抖动；24-bit 由本脚本自己转并加抖动。手工在 REAPER 里渲染时也选 32-bit float，不勾 Dither。

## 第二个 JSFX 目录

想用 REAPER 没自带的 JSFX（自己写的，或者自己下载、看过许可的），在工作区根目录的 `studio-tools.yaml` 里写一行。默认没有：

```yaml
jsfx_dir: tools/jsfx        # 相对路径从工作区根目录算，也可以写完整路径
```

计划里和自带的一样写：`{fx: js, path: "mine/gain.jsfx", values: [-6]}`，`path` 是在那个目录里面的路径。只能写相对路径：带 `..` 的、完整路径的一律算找不到，跳过并说明（自带的也一样）。

- 先找 REAPER 自带的，没有才找这个目录；两边都有就用自带的。没写，或者目录不在，和以前一样。
- 读回和渲染时，用到的文件连它 `import` 的一起拷进私有配置，拷完逐字节核对。`import` 的文件找不到就跳过这一步，原因写进报告。`import` 那一行后面带 `//` 注释的也算找不到：REAPER 自己就不认这种写法，渲染出来是静音，把注释挪到别的行就好。
- 自己打开工程之前，要把报告里列的那几个文件拷进自己 REAPER 的 `Effects` 文件夹，不然这一步是直通，没有声音变化。
- 不下载任何 JSFX。用一个自己写的增益脚本测过查找、拷贝、写进工程；2026-12-28 在 REAPER 里也跑过一次：加载、读回都对，设 −6 dB，渲染出来量到 −6.000 dB。

## Dragonfly VST3

`tools/vst3` 里有 Dragonfly 时可以写成返回轨上的效果，默认计划不用它：

```json
{"fx": "vst3", "name": "VST3: Dragonfly Plate Reverb", "params": {"Dry Level": 0, "Wet Level": 80, "Decay": 1.2}}
```

2026-12-22 试过 Plate：在私有配置里能扫描到，无界面能加载、设参数、存进工程、渲染，歌尾之后有混响尾。参数按显示名和显示的数写。找不到插件、参数名写错、数超出插件范围，都会报出来并返回 1。Hall、Room、Early Reflections 没试过。

## 没做、没验证的

- 效果器参数的包络（自动化）不支持，只有音量、静音、发送量。
- ReaVerb（冲激响应）和 ReaTune 没有接。
- 真实素材只在 48 kHz 上跑过；44.1 kHz 和单声道分轨只用合成信号核对了参数读回和接线。混响时间的标定是 48 kHz 量的。REAPER 只试过 7.84。
- 用界面打开工程、播放，没有看过，只核对了无界面读回和渲染。
- 默认计划好不好听没有人听过。报告里的 `listen_questions` 是给用户的三道选择题，照着问，不替用户答。
