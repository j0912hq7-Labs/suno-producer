# 软件栈与现状

> 价格、版本、Windows 兼容性的说明里，凡没写“实测”的都**没有联网核实**；购买前以官网为准。商业软件由使用者自己购买和授权，Claude 不代购、不代填授权信息。

## 安装器装的东西（Windows 10 / 11 x64，Python 3.12）
| 软件 | 版本 | 说明 |
|---|---|---|
| Python | 3.12（`<工作区>\.venv`） | 安装器先找本机的 3.12；没有时，经你同意后装官方便携版到 `<工作区>\tools\python` |
| 必需包 | numpy 2.5.4 · scipy 1.18.1 · soundfile 0.14.0 · pyloudnorm 0.2.0 · PyYAML 6.0.3 | `sp.py env` 逐个真实导入 |
| 推荐 | soxr 1.1.0 | 高质量重采样；不能用时自动改用 scipy |
| 可选 | matchering 2.0.6（`--reference` 母带对标的退路，只能做 44.1 kHz；平时用独立环境里的 2.1.0，见文末“2026-12-28”一节）、faster-whisper 1.2.1（`sp.py transcribe`，模型另外下载） | matchering 会顺带装上 statsmodels、pandas、resampy、numba，但脚本经 `sac_compat` 导入，不加载 pandas、resampy、numba |
| FFmpeg / ffprobe | 9.0.2 full build 上测过（`<工作区>\tools\ffmpeg\bin` 或 PATH） | 响度、真峰值、LRA（ebur128）、MP3 编码 |
| REAPER | 不自动安装；7.84 上测过 | 可选，只用来打开工程。评估版，长期使用需自行购买授权 |

别的工具（分离、扒谱、出谱、采样乐器、转写模型、本地听歌模型）都不自动装，各是干什么的、去哪装，见仓库根目录的 `INSTALL.md` 和 `local-studio.md` 第 5 节。

## Windows 智能应用控制（2026-11-12）
智能应用控制开启时，会拒绝加载没有签名、缺少信誉的 `.pyd` 文件，报错里带“应用程序控制策略已阻止此文件”（韩文系统是“애플리케이션 제어 정책에서 이 파일을 차단했습니다”）。拦截名单每天都可能变。实测记录：

| 日期 | 被拦截的文件 |
|---|---|
| 11-05 | `numba\_helperlib`、`pandas\_libs` 下 8 个 |
| 11-11 | `pedalboard_native` 在自测中途被拦过一次，随后又能加载；之后扫描到 `msgpack`、`sklearn` 各 1 个，`numba` 另外 4 个 |
| 11-12 | `numba\_num_threads` 1 个 |

处理办法（都在 `scripts/sac_compat.py`，智能应用控制保持开启）：

| 原来的依赖 | 现在的做法 | 结果有没有变 |
|---|---|---|
| 限幅释放用 numba 编译逐点循环 | 精确的向量化解法（对数域累积最大值） | 没变：和逐点循环的最大差 3.6e-15 |
| 母带 EQ 用 `pedalboard.PeakFilter` | 同一个 RBJ 双二阶公式（JUCE `makePeakFilter`），用 scipy 运行 | 没变：和 pedalboard 输出的残差约 −89 dB（白噪声，3500 Hz −1 dB 与 120 Hz +2.5 dB 两段） |
| Matchering 经 statsmodels.api 拉入 pandas、经 resampy 拉入 numba | 跳过 statsmodels 的包初始化，直接用它自己的 lowess 编译模块；resampy 换成 soxr（被拦时用 scipy） | 算法没变；只有参考曲需要重采样时，重采样器从 resampy 换成了 soxr。2.1 起它自带这两样，不需要这一步（2026-12-28） |
| 色度、节拍、调性用 librosa | 自写：STFT 色度、起音包络自相关测速 | **变了**，属于同类估计，见下面的校准 |

规则：新脚本不得依赖 librosa、numba、pandas、pedalboard、resampy。不要关闭智能应用控制，也不要给被拦的文件自签名或替换它们。

**残余风险：** numpy、scipy、soundfile、pyloudnorm、soxr、faster-whisper 理论上也可能被拦，目前没有备用方案；被拦时 `sp.py env` 会把它标成“已安装但被拦截”并判环境不通过。`sp.py env` 为了报告“不再使用”的包（numba、pandas、librosa、pedalboard），也会真实导入它们一次，这一步本身可能在 CodeIntegrity 日志里留下一条拦截记录。自测不导入它们。

### 用真实 Suno 歌曲校准（2026-11-12，3 个样本的官方下载，48 kHz）
| 样本 | 速度：旧（librosa）/ 新 | 调性：旧 / 新 | 计划调性 |
|---|---|---|---|
| 样本 1 | 136.0 / 138.2 | C major / G major | C minor |
| 样本 2 | 136.0 / 133.6 | D# major / C minor | C minor |
| 样本 3（样本 1 换人声） | 136.0 / 138.1 | C major / C major | C minor（确认过的速度是 136） |

| 分轨相加 vs 整曲的色度相关 | 旧（librosa） | 新 |
|---|---|---|
| 同一条 take | 0.631、0.370 | 0.825、0.495 |
| 同一首歌的另一条 take | 0.350、0.239 | 0.462、0.379 |
| 不同的歌（4 组） | 0.019–0.045 | 0.062–0.086 |

- **速度**：新算法和确认值 136 的偏差在 2% 以内，仍可能出现半速或倍速，报告照旧给出三个候选。
- **调性**：新旧都只有一半对，常见的是关系大小调和属调混淆。调性估计只能当提示，以 brief 和听感为准。
- **色度门限 `stems_chroma_min` = 0.3**：同一条 take 与不同的歌被清楚分开（新算法 ≥0.495 对 ≤0.086，旧算法 ≥0.370 对 ≤0.045）。同一首歌的另一条 take 落在 0.38–0.46，高于 0.3，所以色度挡不住“同一首歌、另一条 take 的分轨”，这一项仍靠波形相关和时长。门限仍是待确认假设，样本只有 3 个。

## 推荐购置（按优先级；Tier 2 的前提）
| 优先级 | 软件 | 作用 | 能否脚本化 |
|---|---|---|---|
| 1 | iZotope Ozone（最新版） | 母带模板链（EQ/动态/限幅/抖动） | 主要手动，模板一次校准后复用；能否被 pedalboard 加载需实测（注意 pedalboard 可能被智能应用控制拦截） |
| 1 | FabFilter Pro-Q 4 / Pro-L 2 / Pro-C 2 / Pro-MB / Pro-DS | 混音母带核心插件，去齿音 | 同上 |
| 2 | iZotope RX（Advanced） | De-reverb、De-click、Spectral Repair、Music Rebalance，用来清理 Suno 分轨串扰 | 手动 + 批处理 |
| 2 | Melodyne（Studio） | 人声音高/时间编辑 | 手动（ARA） |
| 3 | Soothe2、Valhalla 系列（VintageVerb / Room / Supermassive）| 共振抑制、混响 | 手动/模板 |
| 3 | Kontakt + Komplete、Superior Drummer 3、Keyscape/Omnisphere、Pianoteq | Tier 2 重演乐器 | 经 REAPER 渲染 |
| 3 | Youlean Loudness Meter 2 Pro、iZotope Insight、Voxengo SPAN、ADPTR Metric AB 或 Mastering The Mix REFERENCE | 计量与响度匹配的 A/B 对比 | 手动 |
| 4 | 监听：声卡 + 开放式/封闭式耳机或近场监听音箱 + Sonarworks SoundID Reference 校准 | 人耳终审 | — |
| 4 | 本地算力：32GB+ 内存、NVIDIA 显卡（12–16GB 显存以上） | 加速 Demucs/Whisper | — |

## 开源可选项
- **Demucs / MelBand Roformer**（2026-11-21 起接入）：自己装在独立环境 `.venv-sep`（audio-separator 0.49.2 以上 + torch；低于 0.49.2 会留接缝），模型放 `.models-sep`，由 `sp.py separate` 用子进程调用，见 `local-studio.md`。主环境 `.venv` 仍不装 torch。
- **basic-pitch**（音频转 MIDI）：在 Python 3.12 上装不上（TensorFlow 没有 cp312 轮子，2026-11-21 调研）；`sp.py audio2midi` 只认独立的 Python 3.10 环境 `.venv-bp`（用 ONNX 模型，不用 TensorFlow）。

## 内置限幅器的定位
`master.py` 用的是自写的 5 ms 前视、联动声道峰值限幅器，加 ffmpeg 真峰值终检，目的是可靠地做到 −14 LUFS / −1 dBTP 且不削波。前面的高通是 4 阶 Butterworth。限幅器遇到约 45 Hz 以下的重低频时，增益跟着波形走，会带来低频失真。它是**合规工具，不是审美工具**：要最好的听感，用 Pro-L 2 或 Ozone 做一次人工母带。（第一版用的 pedalboard Limiter 不是天花板限幅器，会自带增益并在 0 dBFS 硬削波，已弃用。）

## 后期和扒谱用的工具（都能从官方发布页免费下载，不用账号；下面是测过的版本）
| 工具 | 版本 | 许可 | 用在哪 |
|---|---|---|---|
| audio-separator（显卡版环境 `.venv-sep-gpu`） | 0.49.2（2026-12-28 升级），torch 2.9.1+cu128 | MIT | `sp.py separate` 优先用；177–227 秒的歌 30–40 秒拆完（2026-12-28） |
| MuseScore Studio | 4.7.8 | GPL-3.0 | 五线谱 PDF |
| LilyPond + jianpu-ly | 2.24.4、1.891 | GPL、Apache-2.0 | 简谱 PDF |
| FluidSynth + MuseScore_General.sf3 | 2.6.4 | LGPL-2.1、MIT | MIDI 渲染 |
| sfizz + 八个 CC0 采样库 | 1.2.3 | BSD-2-Clause、CC0-1.0 | 伴奏升级时按 MIDI 重演 |
| basic-pitch、beat_this、PESTO | 0.4.0、final0、— | Apache-2.0、MIT、LGPL-3.0 | 扒带：复音、定拍、单声部音高 |
| Dragonfly Reverb（VST3） | 3.2.10 | GPL-3.0 | REAPER 工程里的混响（Plate 实测能加载） |

没有接的：TDR Nova、Kotelnikov、Valhalla Supermassive、Melda 免费包（要点同意条款或注册，由使用者自己决定）；权重非商用的转写、唱法模型（只能分析，不进成品）。REAPER 7.84 渲染 24-bit 的抖动有缺陷，本 skill 一律渲染 32-bit float 再自己转，不受影响。
**效果器不再依赖商业插件**：均衡、动态均衡、压缩、多段压缩、去齿音、门、瞬态、饱和、混响、延迟、合唱、立体声、共振抑制、去嗡声、降噪、修音、限幅、抖动都有自写版本（`sp.py fx list`，66 个，只用 numpy 和 scipy）。它们是量过数的工程实现，没有和商业插件盲听对比过。

## 2026-12-28 新装的独立环境（用户同意后从 PyPI 装）
| 工具 | 版本 | 许可 | 用在哪 |
|---|---|---|---|
| Matchering（`.venv-mg`） | 2.1.0 | GPL-3.0-or-later | `master` / `finish` / `post` 的 `--reference`。按歌自己的采样率做，不用它的限幅和归一化；一首 3 分钟的歌 1–2 秒 |
| Zimtohrli（`.venv-post`） | 0.2.1.post1 | Apache-2.0 | `sp.py post` 报告里多一个听感距离，只量不处理；没装就少这一个数 |

两样都只由脚本起子进程调用（`matchering_runner.py`、`zimtohrli_worker.py`），主环境不导入，也不随 skill 分发。Matchering 是 GPL，没有抄它的代码。

## 2026-12-28 新装：分离、扒带、和弦的开源模型
都在独立环境 `.venv-post` 里，由脚本用子进程调用；权重只读本机文件，跑的时候不联网。

| 工具 | 版本 | 许可（代码 / 权重） | 用在哪 |
|---|---|---|---|
| SubRoformer base 4stem | 代码提交 adb2424，权重提交 52aec5e | MIT / MIT | `sp.py separate --mode 4stem` 的默认引擎，原生 48 kHz |
| dettato | 2.0.1 | Apache-2.0 / Apache-2.0 | `sp.py notes` 的一个来源，装了就先用它 |
| lv-chordia | 1.1.0（权重在包里） | MIT / MIT | `sp.py chords` 的第二来源，装了就默认一起听 |

## 商业插件的使用方式
Claude 无法直接设定商业插件的内部参数，所以：① 你买好后，在 REAPER 里和 Claude 一起做一次“模板校准会话”（用参考曲目 A/B 到满意）；② 把效果链保存为 `.RfxChain`/预设；③ 之后 `finish` 的工程包自动套用。pedalboard 能否离线加载这些 VST3 需要逐个实测，不能的就留在 REAPER 里手动一步。

## 工程文件验证记录
- `project.rpp`（第二轮修复后的版本）经 REAPER 7.84 命令行渲染验证，**全分轨 44.1 kHz、全分轨 48 kHz、两轨、部分分轨都测过**：渲染输出的采样率等于工程采样率，时长正确，发声的轨等量出现，静音的 REF 和静音轨没有进入渲染，带中文的段落标记和中文文件名没有导致加载失败。在界面里实时播放时，是否覆盖声卡采样率还取决于 REAPER 的偏好设置，这一点没测。
- REAPER 第一次打开会问两件事（Portable installation、音频设备）。回答之前，命令行 `-renderproject` 会一直等着。装好后先手动打开一次，把两个问题都回答掉。
- MARKER（段落标记）行的字段顺序与 ReaTeam 公开规范一致，但**未在 REAPER 界面里逐个验证**；如标记显示不对，以 REAPER 实际导出的格式为准修正 `pack_project.py`。
- 轨道颜色和标记在界面里的显示没人看过（命令行渲染看不到这些）。

## 2026-11-17 升级新增的脚本
| 命令 | 脚本 | 依赖 | 说明与校准 |
|---|---|---|---|
| `sp.py audit` | `form_audit.py`（复用 `analyze_audio.py` 新增的分段响度、人声频带、分窗调） | numpy、scipy、pyloudnorm、soundfile、sac_compat | 阈值在模块顶部，全部待确认假设；合成音频自测 `selftest_audio.py`。慢歌速度可能估成倍速（记 half_or_double）；关系大小调分不清时照做率记 None |
| `sp.py lint-lyrics`（check-input 自动调用） | `lyric_lint.py` + `data/zh_finals_tones.tsv` | 标准库、PyYAML | 字表 6762 字（GB2312 一、二级）；只出 WARN；自测 `selftest_flow.py` |
| `sp.py midi` | `midi_sketch.py` | 标准库 struct、numpy、soundfile | 写 Type-1 标准 MIDI 与加法合成预听 WAV；计划格式见 `templates/harmony-plan.yaml` |
| `sp.py transcribe` | `transcribe.py` | faster-whisper（函数内惰性导入）、difflib | 模型放 `<工作区>/tools/whisper-models/`；仓库里没有模型，下载前要用户确认；被智能应用控制拦截或没有模型时返回 2，改为手填 sections |
| `sp.py roles` | `file_roles.py` | PyYAML | 读 `references/file-roles.yaml`，发布前 `--check` |
| `sp.py device` | `chrome_device_guard.py` 的 `main` | 标准库 | 只报告，不拦截；只有走 Claude in Chrome 时用 |
| `sp.py ego` | `ego_suno.py`、`ego_bridge.py`（复用 `studio_export.py` 的页面驱动和 `studio_selectors.json`） | 标准库；本机要装 ego lite（实测 0.6.5，自带 `ego-browser` 命令） | Python 和 ego 里的脚本用本机回环端口加一次性口令通信；自测 `selftest-ego`，`--ego` 另在 ego 里跑本地仿真页 |
| `sp.py preflight`（`permit` 是停用别名） | `sop_gate.py` 的 `preflight` | 标准库 + char_budget | 只报告，不写许可文件 |
| `sp.py selftest-upgrade` | `selftest_upgrade.py` | 同上 | 跑 flow、audio 两个自测加集成检查和零僵尸检查 |
