# 本地工作室（2026-11-21）

suno-producer 可以像制作人一样调用本地音乐软件，不只靠云端。本文件管：能用哪些工具、每个命令做什么、几条常用流程怎么串、哪些素材能进 Suno。

**分工：本地负责拆、测、切、改、拼；Suno 负责按文字生成新音乐。**

## 1. 工具表

先跑 `sp.py tools` 看本机实际情况（只读，写 `<工作区>/studio-tools.json`）。路径可以用工作区根目录的 `studio-tools.yaml` 或环境变量 `SUNO_STUDIO_<键名大写>` 覆盖，键名见 `scripts/studio_tools.py` 的 `KEYS`。

**下面的工具都不随仓库提供，要自己装**（主环境里自写的两行除外）。怎么装见第 5 节和仓库根目录的 `INSTALL.md`。没装时对应的命令返回 3，写明缺什么，别的功能不受影响。

| 工具 | 位置 | 干什么 | 命令 |
|---|---|---|---|
| audio-separator | `.venv-sep-gpu`（显卡版，有它就优先用）、`.venv-sep`（CPU 版，留作回退），模型在 `.models-sep` | 分离 | `sp.py separate` |
| MelBand Roformer | `.models-sep/vocals_mel_band_roformer.ckpt` | 人声 / 伴奏二分，人声最干净 | `separate --mode vocals` |
| Demucs htdemucs_6s | `.models-sep/htdemucs_6s.yaml` + `5c90dfd2-34c22ccb.th` | 人声、鼓、贝斯、吉他、钢琴、其他 | `separate --mode 6stem` / `full` |
| Demucs htdemucs_ft | `.models-sep/` | 四轨，更准、慢约 4 倍 | `separate --mode 4stem` |
| 自写和弦识别（numpy） | 主环境 | 和弦时间轴、级数、MIDI、和声计划草稿 | `sp.py chords` |
| ffmpeg + rubberband | `tools/ffmpeg` 或 PATH | 保音高变速、变调、格式转换 | `sp.py stretch`、`suno-prep` |
| 自写切片（numpy） | 主环境 | 按秒 / 小节 / 和弦 / 段落截取，按起音切单发采样，循环 | `sp.py cut` |
| REAPER 7 | `C:\Program Files\REAPER (x64)` 或工作区 `tools/REAPER` | 多轨工程、命令行渲染；带效果链的混音工程 | `sp.py session`、`sp.py pack`、`sp.py session-mix` |
| basic-pitch 0.4 | `.venv-bp`（Python 3.10） | 单件乐器音频转 MIDI 音符 | `sp.py audio2midi` |
| beat_this、PESTO、music21、jianpu-ly | `.venv-notes`，权重在 `.models-notes` | 整曲定拍、单声部测音高、出谱 | `sp.py notes`、`sp.py score` |
| MuseScore 4、LilyPond | `tools/MuseScore`、`tools/lilypond` | 五线谱、简谱排版成 PDF | `sp.py score --pdf` |
| FluidSynth + MuseScore_General.sf3 | `tools/fluidsynth`、`tools/soundfonts` | MIDI 渲染成乐器声音；没有时退回示意音色 | `sp.py render-midi` |
| sfizz + CC0 采样库 | `tools/sfizz`、`tools/sfz`（钢琴、吉他、大提琴、低音提琴、贝斯、鼓） | 按 MIDI 渲染真实采样乐器，伴奏升级用。输出 16-bit，渲染前压低力度防削波 | `sp.py upgrade` |
| Dragonfly Reverb（VST3） | `tools/vst3` | REAPER 工程里的混响；只有 Plate 实测能加载 | `sp.py session-mix` |
| Seed-VC、GPT-SoVITS | `.venv-vc` + `tools/seed-vc`、`.venv-tts` + `tools/GPT-SoVITS` | 换声、念白克隆 | 只登记位置，没有收进 sp.py |
| faster-whisper | 主环境 + `tools/whisper-models` | 转写歌词、逐词时间 | `sp.py transcribe` |

主环境 `.venv` 只装铁律 15 允许的包；torch 类工具都在独立环境里，由脚本通过 `studio_tools.run_external` 子进程调用。

显卡实测（RTX 5080，2026-12-22）：177 秒的歌 `separate --mode full` 共 51 秒。纯 CPU（Ryzen 5 5500GT）：一首 3 分 35 秒的歌跑 `separate --mode full` 共 12 分钟（MelBand 506 秒，约 2.3 倍实时；htdemucs_6s 206 秒，约 1 倍实时，2026-11-21）；Seed-VC 约 20 倍实时；REAPER 命令行渲染 30 秒的 8 轨工程约 2.6 秒。

退出码（所有本地命令通用）：0 完成；1 处理失败、超时或结果不对；2 参数或输入有误；3 缺工具或模型（不会自动下载、安装）；4 `separate` 缺分离环境、`session --render` 找不到 REAPER。

## 2. 命令

参数以 `sp.py <命令> --help` 为准；这里只写用途。

- `sp.py separate <音频> --out <目录> [--mode vocals|6stem|4stem|full]`：默认 `full`：MelBand 先拿人声和伴奏，再对伴奏跑 htdemucs_6s 拆乐器。输出 `<名>_<轨>.wav` 和 `separation.json`（各轨与原曲的残差、静音检查）。缺模型时退出码 3，不自动下载。
- `sp.py chords <音频> [--stems <分离目录>] [--harmony-plan <yaml>]`：和弦时间轴（`chords.json`、`chords.txt`、`chords.mid`）。给 `--stems` 时用除人声和鼓以外的分轨算，用贝斯轨定根音，比直接用混音准。**自动识别，只能当提示。**
- `sp.py cut <音频> --out <...>`：`--start/--end`、`--bars`、`--chord Am --chords chords.json [--all]`、`--section`、`--slices onset`（鼓轨切单发采样包）、`--smart-segments [--target-len 25 --max-seg-len 29.5 --search-win 4 --overlap-ms 100]`（在目标时长窗口找 RMS 最低能量边界自动切分长音频并在 `cut.json` 记录 `nominal_start_s`/`nominal_end_s`，`--target-len` 至少 1.0 秒），可加 `--loop`、`--fade-ms`。
- `sp.py stretch <音频> --out <wav> [--from-bpm --to-bpm | --ratio] [--semitones]`：rubberband 保音高变速和变调，人声默认保共振峰。
- `sp.py session --out <工程.rpp> --from <目录> [--track ...] [--midi ...] [--render]`：把任意分轨、采样、MIDI 组装成 REAPER 工程，可命令行渲染。
- `sp.py suno-prep <音频或 .mid> --for cover|add-vocals|add-instrumental|extend|midi|studio --out <目录>`：把素材整理成上传文件和一张操作卡 `upload-card.md`（第 4 节）。
- `sp.py audio2midi <音频> --out <目录>`：basic-pitch 转 MIDI；先用 `separate` 拿单件乐器再转最准。环境缺失时退出码 3。整首歌的分轨要扒成干净的 MIDI、再出谱子，用 `sp.py notes` 和 `sp.py score`（`post/transcription.md`），这条只转单个文件、不清理。
- `sp.py render-midi <.mid> --out <wav>`：FluidSynth 渲染；没装时用 `midi_sketch` 的示意音色。
- `sp.py tools`：工具表。
- `sp.py ingest <歌> [--stem-take 1|2]`：导入音频与分轨；下载 Suno 12 轨双套时可带 `--stem-take 1`（或 `2`）择一纳入并记住到 `project.json`（`finish` 自动沿用），另一套自动标 `exclude`，避免同名冲突。
- `sp.py stems <歌> [--reuse-cache]`：分块 `float64` 累加无损合并分轨；存在 `backing_vocals` 轨时同时产出 `06_mix/instrumental_with_bgv.wav`（含和声伴奏）与 `instrumental.wav`（纯伴奏）；`--reuse-cache` 先免解码校验全部输入分轨与输出 `sha256` 一致时复用缓存，改动任意分轨立即失效重算。
- `sp.py mcp-payload` / `studio-export` / `mcp-upload` / `mcp-fetch` / `library-sync`：配合官方 Suno MCP 和 Studio 用。`mcp-payload` 把 `suno-input.md` 编成 `audio-create` JSON；`studio-export` 从 Studio 导出整曲 WAV+MP3 供试听和内部处理，再把 STUDIO 副本移到回收站；其余三条管预签名上传、直链原样写入和 `takes.csv` 增量同步。要发行的歌用官方下载。详情见 `references/suno-mcp.md`。
- `sp.py lyrics <输入> --mode cantonese|mandarin|homophone|normalize`：100% 离线歌词助手（内置 BSD-2-Clause `ToJyutping` 粤拼转换、普通话多音词表注音、多音字与 3+3 连读同音替字建议、`【段落】`/`［段落］` 与 `## Lyrics` 内缩写加点规范化及风格裁剪）。
- `sp.py cleanup <歌> [--execute [PLAN_JSON]]`：两阶段白名单安全清理 `inbox` 残余 `.partial` 临时文件与 `_archive/<时间戳>/{05_stems,06_mix}` 旧档（默认只扫描写计划，`--execute` 全量二次校验路径、拒绝任何受保护/越权项时 0 删除中止，绝不动 `project.json`、`07_master`、`08_delivery`）。

每个命令都在输出目录写 manifest（输入 sha256、参数）。

几个要知道的细节：
- `separate` 默认输出 44.1 kHz（两个模型的训练采样率，48 kHz 源由 audio-separator 内部转换，`separation.json` 如实记录）；要源采样率用 `--sep-rate source`，质量未验证。htdemucs_6s 自身有约 −23 dB 的残差，吉他、钢琴、其他怎么分是模型猜的，没有这件乐器的歌对应轨会接近静音。
- `chords` 用 `--stems` 时明显更准（合成测试里人声很响时，混音的完全正确率掉到 0.5–0.8，用分轨仍是 1.0）。只认 9 种和弦性质，不认转位、6、9、add9、dim7；默认 4/4、恒定速度；60–70 BPM 的慢歌要手动给 `--bpm`。
- `cut --chord` / `--bars` 用 `chords.json` 的拍点，在合成测试里早约 12 ms；`--slices` 的 kick / snare / hat 分类只能当提示。
- `separate` 送进模型前把输入峰值压到 −12 dBFS、分完按同一增益还原，再统一降增益写 24-bit：audio-separator 会把峰值超过 1.0 的轨单独缩放，商业母带解码后常有 >0 dBFS 的峰（2026-11-21 真实歌曲，修之前 MelBand 两轨相加对原曲残差 −8.9 dB，修之后 −148 dB）。
- `stretch` 默认 `--transients mixed`；鼓轨用 `crisp`。人声文件名会自动保共振峰。输出峰值超过 0 dBFS 时自动写 32-bit float（不削波、不改电平）。ffmpeg 的 rubberband 会在长文件末尾少几十毫秒（215 秒的歌少 76 ms），开头不偏，和其他分轨对齐不受影响（实测三处偏移 ≤ 6 ms）。
- `session --midi` 加的轨默认推子 −12 dB（块和弦 ReaSynth 叠在整套分轨上会顶到 0 dBFS）。
- `session --render` 用渲染专用的 REAPER 配置（`%TEMP%\suno-reaper-render-cfg\reaper.ini`），因为没选过音频设备的 REAPER 会弹对话框卡住渲染；用户的 REAPER 设置不会被改。MIDI 轨自动挂 ReaSynth（示意音色），REAPER 按工程速度放 MIDI。
- `suno-prep` 的上传时长上限按 480 秒写，是假设（官方页面数字互相矛盾），超过 60 秒会提醒；入口和积分只写文档里有的，v6 上未核对的都标了。
- `audio2midi`（basic-pitch）的环境缺 `pkg_resources` 时，脚本在进程里补一个替身，不用另外装包。

## 3. 常用流程

**W1 把一首歌拆成“工程文件”**（任何来源都可以，本地处理）：
1. `sp.py separate 原曲.wav --out 拆解`
2. `sp.py chords 原曲.wav --stems 拆解 --out 拆解/chords`
3. `sp.py analyze 原曲.wav`（BPM、调、响度）；需要段落时 `sp.py transcribe`
4. `sp.py session --from 拆解 --midi 拆解/chords/chords.mid --out 拆解/工程.rpp`，在 REAPER 里打开。
5. 要采样：`sp.py cut 拆解/<名>_drums.wav --slices onset --out 拆解/鼓采样`；要某个和弦的片段：`sp.py cut 原曲.wav --chord Am --chords 拆解/chords/chords.json --all --out 拆解/Am`。

**W2 别人的歌换风格**：
1. W1 的第 1–3 步，拿到人声、BPM、调、和弦和段落。
2. Suno 只用文字生成新风格的纯器乐：Style 写新风格、同 BPM、同调（`suno-prompting.md`），歌词框留空。
3. 想让 Suno 跟着原和弦走：`chords --harmony-plan` 出草稿 → `sp.py midi` 渲染成自写的和弦 MIDI → `suno-prep --for midi` → 用户本人在 Suno 用 MIDI 起歌。
4. 下载新伴奏后：`sp.py analyze` 测速度，`sp.py stretch --from-bpm <新> --to-bpm <原>` 对齐，`sp.py cut` 选段，`sp.py session` 把原人声和新伴奏放进一个工程。和声对不上的段落多出几条挑着拼。

**W3 素材进 Suno**：
`separate` 拆出想要的那一轨（例如自己歌里的鼓或伴奏）→ `suno-prep --for cover|add-vocals|extend` → 按 `upload-card.md` 由用户本人上传（`ego-operator.md` 第 4 节：Cover 上传、MIDI 起歌由用户本人点）。

**W4 换声**：`separate --mode vocals` 拿干声 → Seed-VC 或 GPT-SoVITS（自己跑，没有收进 sp.py）→ `stretch` / `session` 合回。要换得像，参考素材用目标声音的**清唱**，不要用说话录音。**只用自己的声音，或者得到本人同意的声音。**

**W5 现成的歌只做后期**（混音、修音、扒谱、升级伴奏，没有 Suno 分轨）：
1. `sp.py new <歌名> --genre <模板、视图或技术档案 id> --mode A`，整曲放进 `inbox/`。
2. `sp.py separate <整曲> --out "projects/<歌名>/inbox/<歌名> stems"`。整曲不是 44.1 kHz 时加 `--sep-rate source`：后期不重采样，分轨和整曲的采样率要一样（模型按 44.1 kHz 训练，别的采样率质量没验证，要告诉用户）。
3. `sp.py ingest <歌名>`。文件夹名带 stems 时认得 `<歌名>_<轨>.wav`；认不出的用 `--assign 文件名=角色`。
4. 要定段落，先把这首的歌词带段落标签写进 `03_suno_inputs/suno-input.md` 的 Lyrics（`new` 建的是空模板），再跑 `transcribe`；没有歌词就手填 `project.json` 的 `sections`。
5. 接 SOP 步骤 5：`transcribe` → `finish` → `post --upgrade` → `notes` / `score`。
`other` 轨导入后记成 fx，扒谱时不转写；要转就对分离文件夹直接跑 `sp.py notes "projects/<歌名>/inbox/<歌名> stems"`，结果写在 `10_transcription/<歌名> stems_notes/`。
分离出来的轨有串音，来自成品母带，修得越重越容易听出来；做完一定和原整曲等响对比（`post-report.md`）。

## 4. 上传 Suno

本地工作室命令不登记素材权利（本项目约定，2026-11-24）：没有 `--rights` 选项，manifest 里也不写 `source_rights`（旧 manifest 里有这个字段时一律忽略）。上传什么、有没有权利用，由使用者自己负责。Suno 自己也会识别并拦截第三方录音和已发行歌词（`suno-capabilities.md`，2026-11-12 本机实测）；被拦时不做变调、截短、加噪这类躲识别的处理，命令里也没有这些选项。

## 5. 安装缺的工具（先经用户同意再装）

| 工具 | 装法 | 大小（估计） |
|---|---|---|
| 分离环境 | `uv venv .venv-sep --python 3.12`；`uv pip install --python .venv-sep\Scripts\python.exe "audio-separator[cpu]" audioread`（`audioread` 不会自动装，少了它会报错）。NVIDIA 显卡另建 `.venv-sep-gpu`，先装 cu128 版 torch 再装同样的包（见 INSTALL.md 第 6 节） | CPU 版约 1.3 GB，显卡版约 5 GB |
| MelBand Roformer、htdemucs_6s（`full` 模式用） | `.venv-sep\Scripts\audio-separator.exe -m vocals_mel_band_roformer.ckpt --model_file_dir <工作区>\.models-sep --download_model_only`，再把 `-m` 换成 `htdemucs_6s.yaml` 跑一次 | 约 900 MB + 约 55 MB |
| htdemucs_ft（4 轨） | `.venv-sep\Scripts\audio-separator.exe -m htdemucs_ft.yaml --model_file_dir <工作区>\.models-sep --download_model_only` | 约 320 MB |
| basic-pitch | `uv python install 3.10`，再 `uv venv <工作区>\.venv-bp --python 3.10`，`uv pip install --python <工作区>\.venv-bp basic-pitch`| 约 0.5–1 GB |
| FluidSynth | GitHub 官方 Windows 发布包解压到 `tools\fluidsynth`（`bin\fluidsynth.exe`） | 约 10 MB |
| SoundFont | 免费音色库（如 GeneralUser GS）放到 `tools\soundfonts\` | 约 30 MB |
| MOSS-Music（第二耳朵） | `git clone --depth 1 https://github.com/OpenMOSS/MOSS-Music.git tools\MOSS-Music`；`uv venv .venv-moss --python 3.12`；在 `tools\MOSS-Music` 里 `uv pip install --python .venv-moss\Scripts\python.exe --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match -e ".[torch-runtime]" bitsandbytes`；`.venv-moss\Scripts\hf.exe download OpenMOSS-Team/MOSS-Music-8B-Instruct --local-dir .models-moss\MOSS-Music-8B-Instruct`。要 NVIDIA 显卡；RTX 50 系要 cu128 以上的 torch；不装 flash-attn | 权重 18 GB，环境约 6 GB |
| Music Flamingo 2601（第三耳朵） | `uv venv .venv-mf --python 3.12`；`uv pip install --python .venv-mf\Scripts\python.exe --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match "torch==2.9.1+cu128" "torchaudio==2.9.1+cu128" "transformers>=5.0" accelerate bitsandbytes soundfile scipy`；`hf download nvidia/music-flamingo-2601-hf --local-dir .models-mf\music-flamingo-2601-hf`。单独一个环境，因为 MOSS 锁死 transformers 4.57.1。**NVIDIA 非商用许可**：只拿它分析投票，不用它产出任何发行内容 | 权重 16.5 GB，环境约 6 GB |

装完跑 `sp.py tools` 核对。每次下载前把来源和大小告诉用户，用户同意再装；要注册账号、要点同意条款、要付费的由用户本人操作。出谱、采样乐器、混响这几样的下载地址见 INSTALL.md。

### 第二、第三耳朵（sp.py ear2）

- 两只本地耳朵：MOSS-Music-8B（Apache-2.0）和 Music Flamingo 2601（NVIDIA 非商用许可）。
- `--ear all`（默认）跑所有装好的耳朵，每只投一票，和 Suno audio-listen 的回答一起按多数算；`--ear moss` 或 `--ear mf` 只跑一只。
- 显存一次只装一个模型，两只依次跑。两只都跑完约 3 分钟。
- 2026-12-08 拿同一段测试音频对比两只耳朵：
  - **Music Flamingo 明显更准**：3 个诱饵全答"没有"；0–10 打分在合理范围（AI 味 2，MOSS 给 10）；主歌是唱的它答对了（MOSS 说是说唱）。
  - 换一段音频，它给的速度和调跟本地实测一致。
  - 它的描述能把歌词逐字听写出来。
  - 4-bit 显存峰值 14.7 GB。
- transformers 5 默认会从 Hub 下载加速内核，这个内核要 triton，Windows 上没有。ear3_runner 设了 `USE_HUB_KERNELS=0`、传了 `use_kernels=False`；还报错就在那个环境里卸掉 `kernels` 包。

- `sp.py ear2 check <歌> --take <id> --audio <wav>`：按段落矩阵逐项短问（是 / 否、0–10），4-bit 约 1 分钟、显存峰值约 11 GB，结果作为一票并进 `sp.py listen` 的投票。
- `sp.py ear2 describe <音频…>`：自由描述任意音频，参考曲、旧歌都能听（Suno 的 audio-listen 只能听 suno.com 上的歌）。
- 2026-12-08 实测：
  - 一次问一长串 JSON 清单时，它会跑题刷时间戳，所以改成一项一问、贪心解码。
  - 它偏向回答"有"（17 项答了 12 项"有"，3 个诱饵里中了 1 个）。
  - 0–10 打分常给极端值。
  - 速度和本地实测差约 2 BPM；结构的时间点大致对。
  - 所以它只当多票里的一票，不单独定结论。
- 8-bit 显存峰值 14.5 GB，生成很慢（长描述约 130 秒）；默认用 4-bit。

## 6. 局限

- Claude 听不到音频，这些命令给的是测量值。和弦、调、BPM 都是自动估计，非 Suno 素材没有校准数据。
- 分离有串音和残余混响；分轨相加不完全等于原曲（`separation.json` 的残差）。
- 不带第三方虚拟乐器，REAPER 自带的 ReaSynth 只是示意音色；“本地编曲”目前靠采样拼接、Suno 生成的素材和 MIDI。
- 本地改编成品只供个人试听。
