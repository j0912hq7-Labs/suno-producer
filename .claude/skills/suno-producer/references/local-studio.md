# 本地工作室（2026-11-21）

suno-producer 可以像制作人一样调用本地音乐软件，不只靠云端。本文件管：能用哪些工具、每个命令做什么、几条常用流程怎么串、哪些素材能进 Suno。

**分工：本地负责拆、测、切、改、拼；Suno 负责按文字生成新音乐。**

## 1. 工具表

先跑 `sp.py tools` 看本机实际情况（只读，写 `<工作区>/studio-tools.json`）。路径可以用工作区根目录的 `studio-tools.yaml` 或环境变量 `SUNO_STUDIO_<键名大写>` 覆盖，键名见 `scripts/studio_tools.py` 的 `KEYS`。

**下面的工具都不随仓库提供，要自己装**（主环境里自写的两行除外）。怎么装见第 5 节和仓库根目录的 `INSTALL.md`。没装时对应的命令返回 3，写明缺什么，别的功能不受影响。

| 工具 | 位置 | 干什么 | 命令 |
|---|---|---|---|
| audio-separator | `.venv-sep-gpu`（显卡版，有它就优先用）、`.venv-sep`（CPU 版，留作回退），要 0.49.2 以上，模型在 `.models-sep` | 分离 | `sp.py separate` |
| MelBand Roformer | `.models-sep/vocals_mel_band_roformer.ckpt` | 人声 / 伴奏二分，人声最干净 | `separate --mode vocals` |
| Demucs htdemucs_6s | `.models-sep/htdemucs_6s.yaml` + `5c90dfd2-34c22ccb.th` | 人声、鼓、贝斯、吉他、钢琴、其他 | `separate --mode 6stem` / `full` |
| SubRoformer | `.venv-post` + `tools/SubRoformer`，权重 `.models-post/subroformer` | 四轨：人声、鼓、贝斯、其他。原生 48 kHz，权重 MIT，分出来的轨能进要发行的成品 | `separate --mode 4stem` |
| Demucs htdemucs_ft | `.models-sep/` | 四轨，SubRoformer 没装齐或没有显卡时的退路；权重只供科研 | `separate --mode 4stem --engine demucs` |
| 自写和弦识别（numpy） | 主环境 | 和弦时间轴、级数、MIDI、和声计划草稿 | `sp.py chords` |
| lv-chordia 1.1.0 | `.venv-post`（权重在包里） | 和弦识别的第二来源，九和弦、挂留、转位都认；装了就默认一起听 | `sp.py chords` |
| ffmpeg + rubberband | `tools/ffmpeg` 或 PATH | 保音高变速、变调、格式转换 | `sp.py stretch`、`suno-prep` |
| 自写切片（numpy） | 主环境 | 按秒 / 小节 / 和弦 / 段落截取，按起音切单发采样，循环 | `sp.py cut` |
| REAPER 7 | `C:\Program Files\REAPER (x64)` 或工作区 `tools/REAPER` | 多轨工程、命令行渲染；带效果链的混音工程 | `sp.py session`、`sp.py pack`、`sp.py session-mix` |
| basic-pitch 0.4 | `.venv-bp`（Python 3.10） | 单件乐器音频转 MIDI 音符 | `sp.py audio2midi` |
| dettato 2.0.1 | `.venv-post`，权重 `.models-post/dettato` | 单条分轨转音符和鼓点，扒带时装了就参加评选 | `sp.py notes` |
| beat_this、PESTO、music21、jianpu-ly | `.venv-notes`，权重在 `.models-notes` | 整曲定拍、单声部测音高、出谱 | `sp.py notes`、`sp.py score` |
| MuseScore 4、LilyPond | `tools/MuseScore`、`tools/lilypond` | 五线谱、简谱排版成 PDF | `sp.py score --pdf` |
| FluidSynth + MuseScore_General.sf3 | `tools/fluidsynth`、`tools/soundfonts` | MIDI 渲染成乐器声音；没有时退回示意音色 | `sp.py render-midi` |
| sfizz + CC0 采样库 | `tools/sfizz`、`tools/sfz`（钢琴、吉他、大提琴、低音提琴、贝斯、鼓） | 按 MIDI 渲染真实采样乐器，伴奏升级用。输出 16-bit，渲染前压低力度防削波 | `sp.py upgrade` |
| Dragonfly Reverb（VST3） | `tools/vst3` | REAPER 工程里的混响；只有 Plate 实测能加载 | `sp.py session-mix` |
| 人声模型三个：主唱与和声拆分、去混响、人声修复 | `.models-post`，在 `.venv-sep-gpu` 里跑 | 拆主唱和和声、去混响、修发糊的人声；点名才跑 | `sp.py vocal-models` |
| Seed-VC、GPT-SoVITS | `.venv-vc` + `tools/seed-vc`、`.venv-tts` + `tools/GPT-SoVITS` | 换声、念白克隆 | 只登记位置，没有收进 sp.py |
| faster-whisper | 主环境 + `tools/whisper-models` | 转写歌词、逐词时间 | `sp.py transcribe` |
| Matchering 2.1.0 | `.venv-mg`（2026-12-28 装） | 母带向参考曲靠，44.1、48 kHz 都行 | `sp.py master` / `finish` / `post` 的 `--reference` |
| Zimtohrli 0.2.1.post1 | `.venv-post`（2026-12-28 装，可选） | 两版差多少的听感距离，只量 | `sp.py post` 自动用，没装就跳过 |

主环境 `.venv` 只装铁律 15 允许的包；torch 类工具都在独立环境里，由脚本通过 `studio_tools.run_external` 子进程调用。

显卡实测（RTX 5080，2026-12-28，MelBand 重叠 2 份以后）：177–227 秒的歌 `separate --mode full` 整条命令 30–40 秒，别的活占满 CPU 时 62–145 秒。纯 CPU（Core Ultra 7 270K Plus，2026-12-28，重叠 2 份）：60 秒片段 MelBand 152 秒，约 2.5 倍实时；别的活占满 CPU 时 536 秒，约 9 倍。纯 CPU（Ryzen 5 5500GT，重叠 1 份时量的，重叠 2 份以后 MelBand 会更久，没重测）：一首 3 分 35 秒的歌跑 `separate --mode full` 共 12 分钟（MelBand 506 秒，约 2.3 倍实时；htdemucs_6s 206 秒，约 1 倍实时，2026-11-21）；Seed-VC 约 20 倍实时；REAPER 命令行渲染 30 秒的 8 轨工程约 2.6 秒。

四轨（2026-12-28，同一张显卡，当时别的活占满 CPU）：SubRoformer 分 177–227 秒的歌，整条命令 61–82 秒，显存 3.3 GB（不够会自动降到 1.8 GB，再不够就停下说明白，不悄悄改用 CPU）；Demucs htdemucs_ft 分 212–227 秒的歌 56–211 秒。没有显卡时 SubRoformer 一块 4 秒要算 20–28 秒（当时 CPU 占满），一首三分半的歌要一个多小时，所以默认退回 Demucs，等得起就加 `--engine subroformer`。

退出码（所有本地命令通用）：0 完成；1 处理失败、超时或结果不对；2 参数或输入有误；3 缺工具或模型（不会自动下载、安装）；4 `separate` 缺分离环境、`session --render` 找不到 REAPER。

## 2. 命令

参数以 `sp.py <命令> --help` 为准；这里只写用途。

- `sp.py separate <音频> --out <目录> [--mode vocals|6stem|4stem|full]`：默认 `full`：MelBand 先拿人声和伴奏，再对伴奏跑 htdemucs_6s 拆乐器。`4stem` 用 SubRoformer，`--engine demucs` 换回 Demucs；要四轨相加严格等于原曲就加 `--strict-sum`。输出 `<名>_<轨>.wav` 和 `separation.json`（各轨与原曲的残差、静音检查）。缺模型时退出码 3，不自动下载。同一首歌再分一次会换掉旧的一套；目录里别的文件不碰，有重名就停下。
- `sp.py chords <音频> [--stems <分离目录>] [--engine both|lv|own] [--harmony-plan <yaml>]`：和弦时间轴（`chords.json`、`chords.txt`、`chords.mid`）。给 `--stems` 时用除人声和鼓以外的分轨算，用贝斯轨定根音，比直接用混音准。装了 lv-chordia 就默认两家一起听（`both`），能写转位，两家不一样的小节列出两个候选；`--engine own` 是以前的走法。**自动识别，只能当提示。**
- `sp.py cut <音频> --out <...>`：`--start/--end`、`--bars`、`--chord Am --chords chords.json [--all]`（`C9`、`Bm7b5`、`C7sus4` 也认；`C/E` 只找低音是 E 的，只写 `C` 时两种都找）、`--section`、`--slices onset`（鼓轨切单发采样包）、`--smart-segments [--target-len 25 --max-seg-len 29.5 --search-win 4 --overlap-ms 100]`（在目标时长窗口找 RMS 最低能量边界自动切分长音频并在 `cut.json` 记录 `nominal_start_s`/`nominal_end_s`，`--target-len` 至少 1.0 秒），可加 `--loop`、`--fade-ms`。`--out` 写成源文件自己就停下，什么都不写。
- `sp.py stretch <音频> --out <wav> [--from-bpm --to-bpm | --ratio] [--semitones]`：rubberband 保音高变速和变调，人声默认保共振峰。
- `sp.py session --out <工程.rpp> --from <目录> [--track ...] [--midi ...] [--render]`：把任意分轨、采样、MIDI 组装成 REAPER 工程，可命令行渲染。渲染只盖自己上次渲染出来的文件：那里已经有别的文件（某条轨、原来的整曲、别的混音）就停下（退出码 2）；`--from` 目录里上次渲染出来的那个不当分轨。
- `sp.py suno-prep <音频或 .mid> --for cover|add-vocals|add-instrumental|extend|midi|studio --out <目录>`：把素材整理成上传文件和一张操作卡 `upload-card.md`（第 4 节）。
- `sp.py audio2midi <音频> --out <目录>`：basic-pitch 转 MIDI；先用 `separate` 拿单件乐器再转最准。环境缺失时退出码 3。整首歌的分轨要扒成干净的 MIDI、再出谱子，用 `sp.py notes` 和 `sp.py score`（`post/transcription.md`），这条只转单个文件、不清理。
- `sp.py render-midi <.mid> --out <wav>`：FluidSynth 渲染；没装时用 `midi_sketch` 的示意音色。
- `sp.py tools`：工具表。
- `sp.py vocal-models split|dereverb|restore <人声.wav 或项目>`：主唱与和声拆分、去混响、人声修复，点名才跑；`status` 看装没装。怎么用、量到多少见 `post/mixing.md` 的“人声模型”。
- `sp.py ingest <歌> [--stem-take 1|2]`：导入音频与分轨；下载 Suno 12 轨双套时可带 `--stem-take 1`（或 `2`）择一纳入并记住到 `project.json`（`finish` 自动沿用），另一套自动标 `exclude`，避免同名冲突。
- `sp.py stems <歌> [--reuse-cache]`：分块 `float64` 累加无损合并分轨；存在 `backing_vocals` 轨时同时产出 `06_mix/instrumental_with_bgv.wav`（含和声伴奏）与 `instrumental.wav`（纯伴奏）；`--reuse-cache` 先免解码校验全部输入分轨与输出 `sha256` 一致时复用缓存，改动任意分轨立即失效重算。
- `sp.py mcp-payload` / `studio-export` / `mcp-upload` / `mcp-fetch` / `library-sync`：配合官方 Suno MCP 和 Studio 用。`mcp-payload` 把 `suno-input.md` 编成 `audio-create` JSON；`studio-export` 从 Studio 导出整曲 WAV+MP3 供试听和内部处理，再把 STUDIO 副本移到回收站；其余三条管预签名上传、直链原样写入和 `takes.csv` 增量同步。要发行的歌用官方下载。详情见 `references/suno-mcp.md`。
- `sp.py lyrics <输入> --mode cantonese|mandarin|homophone|normalize`：100% 离线歌词助手（内置 BSD-2-Clause `ToJyutping` 粤拼转换、普通话多音词表注音、多音字与 3+3 连读同音替字建议、`【段落】`/`［段落］` 与 `## Lyrics` 内缩写加点规范化及风格裁剪）。
- `sp.py cleanup <歌> [--execute [PLAN_JSON]]`：两阶段白名单安全清理 `inbox` 残余 `.partial` 临时文件与 `_archive/<时间戳>/{05_stems,06_mix}` 旧档（默认只扫描写计划，`--execute` 全量二次校验路径、拒绝任何受保护/越权项时 0 删除中止，绝不动 `project.json`、`07_master`、`08_delivery`）。

每个命令都在输出目录写 manifest（输入 sha256、参数）。

几个要知道的细节：
- `separate` 的 MelBand 那一步重叠 2 份（2026-12-28）。以前块和块硬拼，人声和伴奏每 11 秒留一个台阶，大的地方突变是周围的 10–30 倍，像咔嗒一声；以前分的轨要用在成品里，建议重分一遍。要 audio-separator 0.49.2 以上才真的没有，版本低会提醒。分完自己在分块边界上查一遍，结果在 `separation.json` 的 `seams`。
- 能不能进要发行的成品，看 `separation.json` 里每条轨的 `release_ok`。MelBand 的代码和权重都是 MIT，它分的人声和伴奏能用。Demucs 两个模型代码是 MIT，权重作者说只供科研，它分的鼓、贝斯、吉他、钢琴、其他只用来分析、扒谱、做小样。SubRoformer 的代码和权重也是 MIT，作者写明可以商用；训练数据里有 MUSDB18-HQ，那套数据本身只许非商业使用，作者提醒使用的人自己核对。`ingest` 按 sha256 把这份来源带进 `source-spec.json`，对不上的写不知道；`deliver` 发现成品用到了会提醒一条，不拦。
- `separate` 输出的采样率默认和源一样。MelBand 和 Demucs 按 44.1 kHz 训练，别的采样率的歌先换一份 44.1 kHz 的副本去分，各轨再换回来，差额归到伴奏和 `other`；原曲不重采样，所以相加严格等于原曲，人声和各乐器轨 22.05 kHz 以上没有内容。44.1 kHz 的歌走法和以前一样。以前的两种走法还能选：`--sep-rate model` 输出 44.1 kHz；`--sep-rate source` 让模型直接跑在源采样率上。
- 48 kHz 的歌为什么不直接按 48 kHz 分（2026-12-28，伴奏里剩的人声，新默认对 `source`）：
  - 真人声已知的四道题，直接算：新默认少 2.0、0.8、1.6、0.1 dB，人声的 SDR 高 0.2–1.4 dB，没有一道更差。
  - 三首真歌，用没参加比较的 htdemucs_6s 再听一遍伴奏：少 32、15、13 dB。同一个模型去听上面那几道题，两种做法却听不出差别，所以这一把尺子会夸大，真正的差距按一两分贝算。
  - 语音识别去听伴奏：原曲里认得出 78–97% 的歌词，两种伴奏里都不到 2%。
- `--mode 4stem` 默认用 SubRoformer，原生 48 kHz。和 Demucs htdemucs_ft 比，8 道有标准答案的题，SDR 平均（越高越干净）：

  | 引擎 | 人声 | 鼓 | 贝斯 | 其他 | 平均 | 四轨相加对原曲 |
  |---|---|---|---|---|---|---|
  | SubRoformer | 13.5 | 14.8 | 10.2 | 8.1 | 11.7 | −33 到 −43 dB |
  | Demucs htdemucs_ft | 10.7 | 13.1 | 9.4 | 6.1 | 9.8 | −14 到 −23 dB |

  7 道是采样乐器渲染加真人声，每道 60 秒；1 道是一首 Suno 歌的 11 条官方分轨相加，177 秒。SubRoformer 赢 6 道（高 1.6–3.8 dB），输 2 道（低 1.3、1.2 dB），输的是那首 Suno 歌，和用它的 MIDI 做的两道里的一道。输在个别几秒：鼓和贝斯互相串，或者很轻的和声跑进 `other`；按 3 秒一段比，那两道里也有六七成的段是它更好。真歌也有：三首里有两首，各有 3 到 5 秒的贝斯跑进了鼓和 `other`。听到哪几秒贝斯没了、和声没了，加 `--engine demucs` 再分一份来补；补过的轨只能做小样，不能进要发行的成品。
- 48 kHz 的歌直接进 SubRoformer，不换采样率。别的采样率先换一份 48 kHz 的副本去分，各轨再换回来，差额归到 `other`，相加严格等于原曲。
- 48 kHz 的歌，SubRoformer 四轨各算各的，相加不严格等于原曲。要严格相等加 `--strict-sum`，差额归到 `other`（8 道题上 `other` 的 SDR 最多因此低 0.3 dB）。它没有吉他、钢琴轨，要就用 `full` 或 `6stem`。
- 只要人声和伴奏时用 `vocals`（MelBand），不要用 `4stem` 的人声：真人声已知的四道题里，MelBand 的人声 SDR 三道更高（高 0.1–5.1 dB），剩的人声四道都更少。
- 一块看 4 秒、重叠 4 份是量出来的：8 道题平均，2 秒 11.4、4 秒 11.7；6 秒有的题高 1.7 dB，有的低 1.6 dB；重叠减到 2 份快一倍，低 0.13 dB。上游自带的拼法用 Hamming 窗，低频轨的块边界上会留台阶（一首歌的贝斯 239 处里有 199 处），这里换成两端归零的窗，没有台阶。
- 补过差额的轨，相加永远对得上，看不出模型漏了什么。所以模型刚吐出来的那一套先单独查一遍：长度差 0.1 秒以上、整条是零、相加差得比 −15 dB 多，就标“分离不完整，只能当素材”（`separation.json` 的 `problems`），退出码仍是 0；空文件、有坏值的当没分成，退出码 1，旧的不动。两个残差都写：`model_residuals` 是模型自己的，`residuals` 是交付的这一套。
- 同一首歌再分一次：新的一套全写好、读回来核对过，才换下旧的；断在半路，旧的还在，下次开跑先放回原处；原处已经有了别的文件，就不盖，旧的放在旁边（名字加 `.old1`）。输入文件、别的歌分出来的轨、你自己放在里面的文件都不动；要写的名字已经被它们占了，就停下（退出码 2，什么都不写）。目录里已经有别人的 `logs`、`intermediate`，就另起名字。
- htdemucs_6s 自身有约 −23 dB 的残差，吉他、钢琴、其他怎么分是模型猜的，没有这件乐器的歌对应轨会接近静音。
- `chords` 用 `--stems` 时明显更准（合成测试里人声很响时，混音的完全正确率掉到 0.5–0.8，用分轨仍是 1.0）。`--engine own` 只认 9 种和弦性质，不认转位、6、9、add9、dim7。拍子按 4/4、恒定速度算；60–70 BPM 的慢歌要手动给 `--bpm`。
- `chords` 默认两家一起听（`both`，2026-12-28 起，多约 16 秒）：
  - 平时听 lv-chordia 的。根音一样、它说是普通三和弦而自己听出挂留时，用自己的。
  - 它说这里没有和弦，就写 `N`。只剩鼓、只剩说唱的地方，自己的模板总会硬凑一个：造的 13 首里有 364 拍，自己一次都没说过没有，它说对 332 拍；有和弦的 1824 拍它一次没误说。真歌里觉得写错了，看“不一样的小节”里自己的候选，或者用 `--engine own` 再跑。
  - 转位看贝斯轨弹的基频。在一个和弦音上连着停够两拍才算，五音要停满一小节（和弦不到一小节，就停满整个和弦）；和弦没换、低音换了，也切成两段（`C`、`C/E`）。贝斯歇了一小节以上，或者一拍换一个音，就听 lv-chordia 的低音。
  - 两家不一样的小节列在 `chords.txt` 末尾和 `chords.json` 的 `disagree`，只差转位的也列。拍子、小节、调仍是自己的。
  - 每段的 `agree` 是两家认得一样的拍占几成；`confidence` 是像这样的段落，在下面那些题上整个认对的比例，真歌会低一些。`own` 的 `confidence` 是模板得分算的，两种不能放在一起比；是哪一种，看文件里的 `confidence_note`。
  - 没装 lv-chordia，或者它没跑通，就自动只用自己的，屏幕上说一句。点名 `--engine both`、`lv` 而没装，返回 3，不悄悄换。`--engine lv` 的和弦只听它，转位照样看贝斯轨。
- 28 道有标准答案的和弦题（采样乐器渲染），有分轨时，按时长算认对的比例。斜线隔开三批：10 道定规则时用过；8 道没用过；10 道专门出的难题（半小节换和弦、换低音、八度跳、走音型、没有贝斯轨），定转位的规则时用过。

  | 来源 | 根音 | 根音 + 大小 | 完整和弦名 | 完整和弦名 + 转位 | 只有整混时（最后一列） |
  |---|---|---|---|---|---|
  | `own` | 0.84 / 0.83 / 0.75 | 0.80 / 0.80 / 0.75 | 0.73 / 0.72 / 0.72 | 0.73 / 0.72 / 0.71 | 0.70 / 0.67 / 0.76 |
  | `lv` | 0.95 / 0.98 / 0.97 | 0.89 / 0.91 / 0.97 | 0.86 / 0.85 / 0.96 | 0.86 / 0.85 / 0.95 | 0.87 / 0.82 / 0.94 |
  | `both`（默认） | 0.95 / 0.98 / 0.97 | 0.92 / 0.97 / 0.97 | 0.89 / 0.91 / 0.96 | 0.89 / 0.91 / 0.95 | 0.88 / 0.84 / 0.94 |

  真歌没有标准答案。拿一首 Suno 歌的官方 MIDI 对，两家都写了和弦又不一样的 70 拍里，`both` 更像的 39 拍，`own` 更像的 29 拍；另有 12 拍 `both` 写成 N，MIDI 在那里也只有零星几个音。N 不全对：另一首真歌的开头 4 秒和 3 分 26 秒起的几秒，和声轨响着，它也写 N。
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
2. `sp.py separate <整曲> --out "projects/<歌名>/inbox/<歌名> stems"`。输出的采样率和整曲一样，不用另加开关（2026-12-28 起；以前要加的 `--sep-rate source` 不用了）。要发行的歌，加 `--mode vocals` 只要人声和伴奏，或者加 `--mode 4stem` 要人声、鼓、贝斯、其他；`full` 和 `6stem` 的乐器轨不能进成品（见第 2 节的许可一条）。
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
| SubRoformer（四轨） | `uv venv --python 3.12 <工作区>\.venv-post`；`uv pip install --python <工作区>\.venv-post\Scripts\python.exe --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match "torch==2.9.1+cu128" "torchaudio==2.9.1+cu128" soundfile librosa omegaconf einops rotary-embedding-torch safetensors`；`git clone https://github.com/ArchiMickey/SubRoformer.git tools\SubRoformer`（用的是提交 adb2424）；Hugging Face 的 `archimickey/SubRoformer`（提交 52aec5e）下载 `checkpoints/subroformer_base_4stem_1400000_ema_fp16.safetensors` 和 `configs/sbroformer_base_4stem.yaml` 到 `.models-post\subroformer\`，目录照原样。要 NVIDIA 显卡。命令是照装好的环境写的，没有重装验证 | 权重 200 MB，代码 44 MB，环境 16 GB（下面两个和别的后期模型共用） |
| dettato（扒带） | 装进同一个 `.venv-post`：`uv pip install --python <工作区>\.venv-post\Scripts\python.exe dettato==2.0.1`；Hugging Face 的 `kobimusic/dettato`、`dettato-evidence`、`dettato-drums` 各下载 `model.safetensors` 和 `config.json` 到 `.models-post\dettato\<同名文件夹>\` | 权重 102 MB |
| lv-chordia（和弦第二来源） | 装进同一个 `.venv-post`：`uv pip install --python <工作区>\.venv-post\Scripts\python.exe lv-chordia==1.1.0`，权重在包里 | — |
| basic-pitch | `uv python install 3.10`，再 `uv venv <工作区>\.venv-bp --python 3.10`，`uv pip install --python <工作区>\.venv-bp basic-pitch`| 约 0.5–1 GB |
| FluidSynth | GitHub 官方 Windows 发布包解压到 `tools\fluidsynth`（`bin\fluidsynth.exe`） | 约 10 MB |
| SoundFont | 免费音色库（如 GeneralUser GS）放到 `tools\soundfonts\` | 约 30 MB |
| 人声模型三个 | 从模型页把文件放进 `.models-post\` 下各自的文件夹：[anvuew/karaoke_bs_roformer](https://huggingface.co/anvuew/karaoke_bs_roformer) 的 `.ckpt` 和 `.yaml` 放 `anvuew-karaoke`；[anvuew/dereverb_bs_roformer](https://huggingface.co/anvuew/dereverb_bs_roformer) 的 `dereverb_bs_roformer_anvuew_sdr_22.5050.ckpt` 和 `config.yaml` 放 `anvuew-dereverb`；[smulelabs/Smule-Renaissance-Small](https://huggingface.co/smulelabs/Smule-Renaissance-Small) 的 `.pt` 和 `model.py` 放 `smule-renaissance-small`。提交号和 sha256 在 `scripts/studio_tools.py` 的 `POST_MODELS`，`model.py` 对不上就不运行。不用另建环境。前两个权重是 GPL-3.0，只装在用户自己电脑上，不放进 skill、不转发；第三个是 MIT | 205 + 205 + 42 MB |
| MOSS-Music（第二耳朵） | `git clone --depth 1 https://github.com/OpenMOSS/MOSS-Music.git tools\MOSS-Music`；`uv venv .venv-moss --python 3.12`；在 `tools\MOSS-Music` 里 `uv pip install --python .venv-moss\Scripts\python.exe --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match -e ".[torch-runtime]" bitsandbytes`；`.venv-moss\Scripts\hf.exe download OpenMOSS-Team/MOSS-Music-8B-Instruct --local-dir .models-moss\MOSS-Music-8B-Instruct`。要 NVIDIA 显卡；RTX 50 系要 cu128 以上的 torch；不装 flash-attn | 权重 18 GB，环境约 6 GB |
| Music Flamingo 2601（第三耳朵） | `uv venv .venv-mf --python 3.12`；`uv pip install --python .venv-mf\Scripts\python.exe --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match "torch==2.9.1+cu128" "torchaudio==2.9.1+cu128" "transformers>=5.0" accelerate bitsandbytes soundfile scipy`；`hf download nvidia/music-flamingo-2601-hf --local-dir .models-mf\music-flamingo-2601-hf`。单独一个环境，因为 MOSS 锁死 transformers 4.57.1。**NVIDIA 非商用许可**：只拿它分析投票，不用它产出任何发行内容 | 权重 16.5 GB，环境约 6 GB |
| Matchering 2.1（参考母带） | `uv venv --python 3.12 <工作区>\.venv-mg`，再 `uv pip install --python <工作区>\.venv-mg\Scripts\python.exe matchering==2.1.0` | 约 170 MB |
| Zimtohrli（听感距离，可选） | 装进 `<工作区>\.venv-post`（没有就先 `uv venv --python 3.12 <工作区>\.venv-post`）：`uv pip install --python <工作区>\.venv-post\Scripts\python.exe zimtohrli==0.2.1.post1 soundfile` | 它自己不到 0.1 MB，另要 numpy、soundfile |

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
- 分离有串音和残余混响；44.1 kHz 的歌用 MelBand 和 Demucs、`--sep-rate model` 和 `source`、48 kHz 的歌不加 `--strict-sum` 的四轨，分轨相加不完全等于原曲（`separation.json` 的残差）。
- 不带第三方虚拟乐器，REAPER 自带的 ReaSynth 只是示意音色；“本地编曲”目前靠采样拼接、Suno 生成的素材和 MIDI。
- 本地改编成品只供个人试听。
