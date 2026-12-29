# 安装和第一次使用

**中文** · [English](INSTALL.en.md) · [한국어](INSTALL.ko.md)

[1 需要什么](#need) · [2 安装](#setup) · [3 连上 Suno](#connect) · [4 第一次做歌](#first-song) · [5 已经有一首歌，只想试后期](#own-song) · [6 可选工具](#extras) · [7 出了问题](#trouble) · [8 卸载](#uninstall)

<a id="need"></a>

## 1. 需要什么

| 东西 | 说明 |
|---|---|
| Windows 10 或 11，64 位（x64） | 只在 Windows 11 上实测过。macOS、Linux 没有安装器，也没有测过 |
| Claude Code | 要有一个能用的 Claude 账号。装法见 https://code.claude.com/docs |
| Git for Windows | https://git-scm.com/download/win 。每次对话自动读入制作规则的 hook 靠它里面的 bash 运行 |
| Suno 账号 | 自己注册、自己付费。要哪个档位看下表。只想处理一首现成的歌（第 5 节）就用不着 |
| 磁盘 | 约 2 GB。第 6 节的可选工具另算 |

Python 和 ffmpeg 不用先装。安装器会先找电脑上有没有，没有再问你要不要下载。

**Suno 档位**（2026 年 12 月核对，以 Suno 当时的页面为准）：

| 想做的事 | 要的档位 |
|---|---|
| 写方案、歌词和提示词 | 不要 Suno 账号 |
| 用官方 MCP 连上 Suno | 免费档也能连 |
| 用默认的旗舰模型 v6.1 生成 | Pro 以上。免费档只有 v6-mini，用它要先跟 Claude 说一声 |
| 下载 WAV（混音、母带要用） | Pro 以上，占当月的下载次数 |
| 取分轨 | 另花积分，自动拆分一次 50 |
| 从 Suno Studio 导出整曲 | Premier 以上 |
| 商用 | 付费档，而且要用额度内的官方下载。以 Suno 当时的条款为准 |

**Max Mode 默认打开，积分翻倍**：生成一次出两首，约 20 积分，不开约 10。不想开就跟 Claude 说“这首不开 Max Mode”；想一直关着，在 `CLAUDE.md` 最后“你自己的偏好”里加一行。

<a id="setup"></a>

## 2. 安装

1. 在仓库页点 Code，选 Download ZIP，**整个解压**出来；或者 `git clone`。路径里有空格和中文也测过。文件夹别放得太深，整条路径最好在 100 个字符以内。
2. 双击 `install.cmd`。要下载的东西，它会先列出名字、来源和大小，问你同不同意。
3. 看最后的结果，一共三种：
   - **全部装好**：可以开始了，看第 3、4 节。
   - **能用了，只是缺几样可选的**：也可以开始，缺什么、少哪个功能都列在上面。
   - **还不能用**：必需的东西没装好。照它列的先解决，再重跑一次，装好的部分会跳过。

**Windows 弹出“已保护你的电脑”时**：这两个脚本没有签名，所以会弹。先确认是从本仓库下载的，再用记事本打开 `install.cmd` 和 `install.ps1` 看一遍，两个都是纯文本，然后自己决定要不要运行。

安装器依次做五件事：

| 步骤 | 做什么 | 会下载什么 |
|---|---|---|
| 1 | 找 64 位的 Python 3.12，建 `.venv` | 没找到时：Python 3.12.10 便携版，15 MB，Python Software Foundation 发布在 nuget.org 的包，核对 SHA-256 |
| 2 | 装依赖。版本和哈希都锁在 `requirements.lock.txt`，对不上就停 | 从 pypi.org：必需 51 MB，推荐 0.2 MB，可选 145 MB |
| 3 | 找 ffmpeg 和 ffprobe | 没找到时：FFmpeg 9.0.2 essentials，115 MB，gyan.dev 的 GitHub 发布页，核对 SHA-256 |
| 4 | 检查环境（`sp.py env`） | 无 |
| 5 | 自测（`sp.py selftest`），1–2 分钟，用合成的声音，不联网 | 无 |

它只在这个文件夹里写东西，不改系统 PATH，不写注册表，不要管理员权限。

**它不删你的文件。** `.venv`、`tools\python`、`tools\ffmpeg` 已经在、但用不了时，会改名留着（例如 `tools\ffmpeg.old-20261223-101500`），再装新的；`.venv` 改名前还会先问你。确认没用了再自己删。

参数（在这个文件夹里打开 PowerShell）：

| 写法 | 作用 |
|---|---|
| `.\install.cmd -NoDownload` | 只检查：不下载、不新建、不删、不改名。列出有什么、缺什么。退出码 0 是全齐，1 是有缺，可选的缺了也算 |
| `.\install.cmd -Yes` | 全部同意，不再逐项问 |
| `.\install.cmd -SkipSelftest` | 不跑自测 |
| `.\install.cmd -Lang en` | 指定界面语言：`zh`、`en`、`ko`。不写就跟系统走，中文、韩文以外都显示英文 |
| `.\install.cmd -Python D:\py\python.exe` | 指定用哪个 Python 3.12 |

整个文件夹换了位置以后，再跑一次 `install.cmd`，同意重建 `.venv`。

<a id="connect"></a>

## 3. 连上 Suno

四种走法，选一种就行：

| 走法 | 怎么装 | 能做什么 |
|---|---|---|
| **官方 Suno MCP**（建议先用这个） | 见下面 | 生成、查曲库、听歌检查、取分轨 |
| **手动粘贴** | 什么都不用装 | Claude 写好一张卡，你照着贴进 suno.com，自己点创建，自己下载 |
| **ego lite**（第三方浏览器，免费） | https://lite.ego.app ，装好后自己登录 suno.com | 替你填表、逐项核对、点一次创建，从 Studio 导出整曲 |
| **Claude in Chrome**（Claude 官方浏览器扩展） | 在 Chrome 里装扩展 | ego lite 用不了时的备用 |

接官方 MCP：在这个文件夹里打开 PowerShell，运行

```powershell
claude mcp add --transport http suno https://api.suno.com/mcp
```

再打开 Claude Code，输入 `/mcp`，选 `suno`，在弹出的网页里自己登录授权。

**用浏览器代操作之前，先知道两件事：**

- 让程序代你操作网页，是否符合 Suno 的条款没有定论。介意就用官方 MCP，或者手动粘贴。
- ego lite 的填表、核对和清空在真的 suno.com 上测过。自动点创建（`sp.py ego create`）没在真站点上测过，只在仿真页面上测过。第一次用请盯着看，或者让 Claude 只填表，你自己点创建。

登录、付费、验证码、条款弹窗都由你自己处理，Claude 遇到就停下。

<a id="first-song"></a>

## 4. 第一次做歌

引号里的话可以直接照抄。

**第一步，打开。** 在这个文件夹里打开 Claude Code：在终端里进到这个文件夹，运行 `claude`；用桌面应用就选这个文件夹。第一次会问你信不信任这个文件夹，里面的 hook 写在 `.claude/settings.json`，作用是把制作规则读进对话。

**第二步，先看方案和歌词，不花钱。**

> 做一首歌，先给我看方案和歌词，暂时不要花积分。主题是深夜开车回家，R&B，男声，中文。

没想好曲风也行，只说主题，它会自己定，并写明理由。写好的卡在 `projects\<歌名>\03_suno_inputs\suno-input.md`。

**第三步，改到满意。**

> 副歌太长，缩短一点。第二段主歌换成下雨天。

**第四步，生成。**

> 可以了，生成一次。先告诉我要花多少积分。

没连 MCP、也没装 ego lite 时，说“给我一张可以照着粘贴的卡”，自己贴进 suno.com 点创建。

**第五步，在 Suno 上听，选一首，下载。** 告诉 Claude 选了哪首，再把文件放成这样（歌名里的空格会变成 `-`）：

```text
projects\<歌名>\inbox\
├─ <歌名>.wav             整曲，要 WAV，不要 MP3
└─ <歌名> stems\          分轨放这个子文件夹，名字里要有 stems
   ├─ 0 Lead Vocals.wav
   ├─ 1 Backing Vocals.wav
   ├─ 2 Drums.wav
   └─ …
```

- 分轨下载下来是 ZIP 的话，**先解压**，再把 ZIP 移出 `inbox`。里面有 ZIP 就导不进去。
- 分轨要另花积分。没有分轨也能出母带，只是没有伴奏、清唱和重混版。

**第六步，出成品。**

> 文件放好了，导入，出母带。

成品在 `projects\<歌名>\08_delivery\`：

| 文件夹 | 里面是什么 |
|---|---|
| `01_final_music` | 最终音乐：24-bit WAV、16-bit WAV、MP3 试听 |
| `02_instrumental` | 伴奏 |
| `03_vocals` | 主唱、和声、清唱 |
| `04_stems` | 分轨 |
| `05_project` | REAPER 工程 |
| `06_reports` | 检查报告 |

没有分轨时，没有 `02`、`03`、`04`。先看 `README.md`：没过的检查写在里面。

**想要重混版：**

> 再做一版重混，跟原来的比一比。

重混版单独放，不会替换成品：

- 重混版母带：`projects\<歌名>\07_master\post\remix\`
- 调到一样响的对比片段：`projects\<歌名>\07_master\post\listen\`，文件名只写 X 和 Y，答案在 `ab-key.json`，听完再看
- 报告：`projects\<歌名>\07_master\post\post-report.md`

听完更喜欢重混版，就说“用重混版”。它会换进 `01_final_music`，原来那版留在 `01_final_music\original_master\`，随时能换回来。

<a id="own-song"></a>

## 5. 已经有一首歌，只想试后期

不用 Suno 账号，不花积分。要一个 WAV 或 FLAC。MP3 也能跑完，但检查会判不通过：有损的文件不适合再做母带。

**跟 Claude 说**（换成你的文件）：

> 我有一首现成的歌 D:\Music\demo.wav，不用 Suno 生成。帮我建项目、导入、出母带，再拆成分轨做一版重混，跟原来的比一比。要下载什么先问我。

**自己敲命令**：在仓库文件夹里打开 PowerShell。第一行起个短名字，只在这个窗口里有效，下面几节也用它。

```powershell
function suno { & ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" @args }
```

### 只做母带（一分钟左右，不用另装东西）

```powershell
suno new "demo" --genre pop-band --mode A
Copy-Item "D:\Music\demo.wav" "projects\demo\inbox\demo.wav"
suno ingest "demo"
suno finish "demo"
```

成品在 `projects\demo\08_delivery\01_final_music\`。

`--genre` 决定母带和检查用哪一组数，选最接近的：

| 写什么 | 曲风 | 写什么 | 曲风 |
|---|---|---|---|
| `pop-band` | 流行 | `metal-heavy` | 金属 |
| `ballad` | 抒情慢歌 | `folk-acoustic` | 民谣、乡村、原声 |
| `rnb-soul` | R&B、灵魂 | `jazz-acoustic` | 爵士 |
| `hiphop-trap` | 说唱、trap | `cinematic-orchestral` | 影视、管弦 |
| `club-electronic` | 电子舞曲 | `latin-carib` | 拉丁、加勒比 |
| `synth-dark` | 暗黑合成器 | `ambient-lofi` | 氛围、lo-fi |
| `rock-band` | 摇滚 | | |

最后一行写“技术验收未通过”时，母带照样做出来了，`08_delivery\README.md` 写着哪一项没过。常见的一项是时长：每种曲风有一个范围，太短或太长都算没过。

### 拆成分轨，再重混

先装分离工具和两个模型，约 2.2 GB，装法见第 6 节“分离”。然后接着上面：

```powershell
suno separate "projects\demo\inbox\demo.wav" --out "projects\demo\inbox\demo stems"
suno ingest "demo"
suno finish "demo"
suno post "demo" --upgrade
```

- 采样率不用管：拆出来的分轨和原曲一样，44.1 kHz、48 kHz 都行。
- 只用 CPU 时，拆分要歌曲时长的两到四倍。在作者的电脑上，一段 3 分 10 秒的测试音频拆了 10 分钟，`post --upgrade` 用了 3 分半。
- 拆到一半出错，解决以后重跑 `separate`，成功了再跑 `ingest`，不然半成品也会被导进去。
- `--upgrade` 会先加固低音、修高频再混。没装第 6 节的采样乐器也能跑，只是跳过用采样重弹的那几层。
- `post` 最后会给一句推荐。结束时退出码是 1，也可能只是母带有一项检查没过，原因在 `post-report.md`。

对比片段和报告的位置见第 4 节末尾。选好以后：

```powershell
suno finish "demo" --promote post --choice "选重混版"       # 换成重混版
suno finish "demo" --promote original --choice "还是原版"   # 换回来
suno gates "demo"                                           # 查编码后的真峰值、单声道、小喇叭
suno deliver "demo"                                         # 打包成 08_delivery\07_release
```

`gates` 和 `deliver` 放在最后跑：重跑 `finish` 会把旧的 `08_delivery` 归档。

想让报告和工程按段落来，在 `projects\demo\project.json` 里填速度和段落，再跑一次 `finish`：

```json
"bpm": 96,
"sections": [{"name": "Verse 1", "start_s": 12.5}, {"name": "Chorus", "start_s": 41.0}]
```

分离出来的轨有串音，修得越重越容易听出来，所以一定要和原版比。听完有想法，用[“后期效果反馈”模板](https://github.com/j0912hq7-Labs/suno-producer/issues/new?template=post-production.yml)告诉我们。

<a id="extras"></a>

## 6. 可选工具（不自动装）

写词、检查、生成、导入官方分轨、混音、母带、验收、打包，都不需要这一节的东西。缺哪样，对应的命令会说缺什么。装完跑 `suno tools` 核对（短名字的写法见第 5 节）。

命令都在仓库文件夹的 PowerShell 里跑。“分离”（CPU 版）的安装命令 2026-12-23 重跑过，模型下载那两行没有重跑；其余按作者电脑上装好的版本写，没有逐条在一台新电脑上重跑过。

| 要用的功能 | 要装的 | 大小 | 没有它时 |
|---|---|---|---|
| `transcribe`：歌词逐词时间、段落定位、字幕 | faster-whisper-large-v3-turbo（MIT） | 1.6 GB | 段落时间手填；LRC、SRT 字幕要用别的时间来源 |
| `separate`：把整首歌拆成分轨 | audio-separator（MIT）和模型 | 环境约 1.3 GB，显卡版约 5 GB；模型约 1 GB | 只能用 Suno 官方分轨 |
| `audio2midi`、`notes` 的多声部 | basic-pitch（Apache-2.0），要 Python 3.10 | 约 0.5 GB | 多声部只能靠 Suno 自带的 MIDI |
| `separate --mode 4stem`、`notes`、`chords`：更准的分离、扒带、和弦 | SubRoformer（MIT）、dettato（Apache-2.0）、lv-chordia（MIT），共用一个环境 | 环境约 16 GB，权重约 0.35 GB，要 NVIDIA 显卡 | 分离退回 Demucs，扒带和和弦退回自带的算法 |
| `vocal-models`：主唱和声拆开、去混响、修发糊的人声 | 三个人声模型（两个 GPL-3.0，一个 MIT），在“分离”的显卡环境里跑 | 约 0.45 GB | 这三样用不了，别的不受影响 |
| `--reference`：母带向参考曲靠，任何采样率都行 | Matchering 2.1.0（GPL-3.0），独立环境 | 约 0.2 GB | 只能用主环境里的旧版，只认 44.1 kHz |
| `notes`：更准的拍点和主唱旋律 | beat_this（MIT）、PESTO（LGPL-3.0）、music21（BSD-3）、jianpu-ly（Apache-2.0） | 显卡版约 4.6 GB，CPU 版小得多 | 照样能跑，换成简单的算法，结果更粗 |
| `score --pdf`：五线谱 PDF | MuseScore Studio 4（GPL-3.0） | 约 0.4 GB | 只出 MusicXML 和文本 |
| `score --pdf`：简谱 PDF | LilyPond（GPL） | 约 0.1 GB | 只出简谱文本 |
| `upgrade`、`post --upgrade`：用采样乐器重弹 | sfizz（BSD-2）和 CC0 采样库 | 8 MB，加最多 3.7 GB | 跳过采样的几层；加固低音、修高频照做 |
| `render-midi`：MIDI 试听 | FluidSynth（LGPL-2.1）和 MuseScore_General.sf3（MIT） | 3 MB 加 40 MB | 用脚本自带的示意音色 |
| `session-mix`、打开工程 | REAPER 7（商业软件，有评估期）；Dragonfly Reverb（GPL-3.0，可选） | 约 15 MB 加 22 MB | 照样能混音出母带，只是不能打开工程 |
| `ear2`：本地听歌模型 | MOSS-Music-8B（Apache-2.0）、Music Flamingo（NVIDIA 非商用许可） | 18 GB、16.5 GB，环境各约 6 GB，要 16 GB 显存 | 用 Suno MCP 的听歌检查，或者自己听 |

### 歌词转写

```powershell
.\.venv\Scripts\hf.exe download mobiuslabsgmbh/faster-whisper-large-v3-turbo --local-dir tools\whisper-models\faster-whisper-large-v3-turbo
```

定位段落：先把歌词连同 `[Verse 1]`、`[Chorus]` 这样的段落标签写进 `projects\<歌名>\03_suno_inputs\suno-input.md` 的 Lyrics 一节（用这套流程写的歌已经在里面了），导入以后跑下面这行，它会把每段的起点写进 `project.json`：

```powershell
suno transcribe "projects\demo\04_takes\demo.wav" --project "demo" --write-sections
```

### 分离

```powershell
.\.venv\Scripts\python.exe -m venv .venv-sep
.\.venv-sep\Scripts\python.exe -m pip install --no-cache-dir "audio-separator[cpu]" audioread
.\.venv-sep\Scripts\audio-separator.exe -m vocals_mel_band_roformer.ckpt --model_file_dir .models-sep --download_model_only
.\.venv-sep\Scripts\audio-separator.exe -m htdemucs_6s.yaml --model_file_dir .models-sep --download_model_only
```

audio-separator 要 0.49.2 或更新的版本，旧版本拆出来的轨在分块的地方有小接缝。`audioread` 要写上：它不会自动装，少了它 `separate` 会报 `No module named 'audioread'`。

NVIDIA 显卡另建 `.venv-sep-gpu`，先装显卡版 torch，再装同样的包；两个环境都在时优先用显卡版：

```powershell
.\.venv\Scripts\python.exe -m venv .venv-sep-gpu
.\.venv-sep-gpu\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-sep-gpu\Scripts\python.exe -m pip install --no-cache-dir "audio-separator[cpu]" audioread
```

模型的权重各有各的许可，商用前自己查一遍发布页。

### 更准的分离、扒带和和弦

一个环境，三样工具共用。要 NVIDIA 显卡；没有显卡也能算，但一首三分半的歌要一个多小时，所以默认退回旧办法。

```powershell
.\.venv\Scripts\python.exe -m venv .venv-post
.\.venv-post\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-post\Scripts\python.exe -m pip install --no-cache-dir soundfile librosa omegaconf einops rotary-embedding-torch safetensors dettato==2.0.1 lv-chordia==1.1.0
git clone https://github.com/ArchiMickey/SubRoformer.git tools\SubRoformer
git -C tools\SubRoformer checkout adb2424
.\.venv\Scripts\hf.exe download archimickey/SubRoformer checkpoints/subroformer_base_4stem_1400000_ema_fp16.safetensors configs/sbroformer_base_4stem.yaml --revision 52aec5e --local-dir .models-post\subroformer
.\.venv\Scripts\hf.exe download kobimusic/dettato model.safetensors config.json --local-dir .models-post\dettato\dettato
.\.venv\Scripts\hf.exe download kobimusic/dettato-evidence model.safetensors config.json --local-dir .models-post\dettato\dettato-evidence
.\.venv\Scripts\hf.exe download kobimusic/dettato-drums model.safetensors config.json --local-dir .models-post\dettato\dettato-drums
```

SubRoformer 的权重写明可以商用，但训练数据里有一套只许非商业使用的 MUSDB18-HQ，作者提醒使用的人自己核对。

### 人声模型

先装好上面“分离”的显卡环境，再下载三个模型。只有点名才会用到它们。

```powershell
.\.venv\Scripts\hf.exe download anvuew/karaoke_bs_roformer karaoke_bs_roformer_anvuew.ckpt karaoke_bs_roformer_anvuew.yaml --revision 0d4423d --local-dir .models-post\anvuew-karaoke
.\.venv\Scripts\hf.exe download anvuew/dereverb_bs_roformer dereverb_bs_roformer_anvuew_sdr_22.5050.ckpt config.yaml --revision bd5c6b5 --local-dir .models-post\anvuew-dereverb
.\.venv\Scripts\hf.exe download smulelabs/Smule-Renaissance-Small smule-renaissance-small.pt model.py --revision 12024e3 --local-dir .models-post\smule-renaissance-small
```

前两个权重是 GPL-3.0，第三个是 MIT。`model.py` 和登记的那份对不上时，脚本不会运行它。

### 母带向参考曲靠

```powershell
.\.venv\Scripts\python.exe -m venv .venv-mg
.\.venv-mg\Scripts\python.exe -m pip install --no-cache-dir matchering==2.1.0
```

### 扒带扒谱

```powershell
.\.venv\Scripts\python.exe -m venv .venv-notes
.\.venv-notes\Scripts\python.exe -m pip install --no-cache-dir torch==2.9.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu128
.\.venv-notes\Scripts\python.exe -m pip install --no-cache-dir beat-this pesto-pitch music21 mido pretty_midi jianpu-ly soundfile soxr
.\.venv-notes\Scripts\python.exe -c "from beat_this.inference import load_checkpoint; load_checkpoint('final0')"
```

没有 NVIDIA 显卡，就把第二行的地址换成 `https://download.pytorch.org/whl/cpu`。最后一行下载 81 MB 的定拍权重，存在用户目录的 torch 缓存里，脚本会去那里找。

basic-pitch 只认 Python 3.10，用 uv（https://docs.astral.sh/uv/ ）装最省事：

```powershell
uv venv .venv-bp --python 3.10
uv pip install --python .venv-bp\Scripts\python.exe basic-pitch
```

### 直接解压的工具

| 工具 | 下载页 | 解压后应该有 |
|---|---|---|
| MuseScore Studio 4 | https://musescore.org/ | `tools\MuseScore\bin\MuseScore4.exe` |
| LilyPond（测过 2.24.4） | https://lilypond.org/download.html | `tools\lilypond\bin\lilypond.exe` |
| FluidSynth（测过 2.6.4） | https://github.com/FluidSynth/fluidsynth/releases | `tools\fluidsynth\bin\fluidsynth.exe` |
| MuseScore_General.sf3 | https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/ | `tools\soundfonts\MuseScore_General.sf3` |
| sfizz（测过 1.2.3） | https://github.com/sfztools/sfizz/releases | `tools\sfizz\bin\sfizz_render.exe` |
| Dragonfly Reverb（测过 3.2.10） | https://github.com/michaelwillis/dragonfly-reverb/releases | `tools\vst3\DragonflyPlateReverb.vst3` 等 |
| REAPER 7 | https://www.reaper.fm/download.php | 装在默认位置，或 `tools\REAPER\reaper.exe` |

采样库都是 CC0，在 https://github.com/sfzinstruments ，一个文件夹一个库，放进 `tools\sfz\`，文件夹名不要改：

| 文件夹 | 乐器 | 大小 |
|---|---|---|
| `Osiris_Piano` | 钢琴 | 467 MB |
| `karoryfer.growlybass` | 电贝斯 | 182 MB |
| `karoryfer.black-and-blue-basses` | 电贝斯，多种音色 | 1.1 GB |
| `dsmolken.double-bass` | 低音提琴 | 276 MB |
| `karoryfer.emilyguitar` | 电吉他，清音 | 120 MB |
| `karoryfer-bigcat.cello` | 大提琴 | 139 MB |
| `virtuosity_drums` | 真鼓 | 1.4 GB |

只装要用的就行，缺的乐器会跳过。成品里用了 MuseScore_General 的音色（合奏弦乐、电钢琴、风琴、铜管等）时，要在歌曲说明里署名。

本地听歌模型的装法比较长，写在 `.claude/skills/suno-producer/references/local-studio.md` 第 5 节。

工具装在别的位置时，在仓库文件夹里建一个 `studio-tools.yaml`，键名见 `suno tools` 的输出，例如：

```yaml
musescore: C:/Program Files/MuseScore 4/bin/MuseScore4.exe
```

<a id="trouble"></a>

## 7. 出了问题

先跑这两条，都会告诉你缺什么。第一条只看，不改任何东西；第二条会写一份 `env-report.json`：

```powershell
.\install.cmd -NoDownload
& ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" env
```

| 现象 | 怎么办 |
|---|---|
| 说“应用程序控制策略已阻止此文件” | Windows 智能应用控制拦了没签名的模块。`sp.py env` 会写明是哪个；必需的五个被拦才影响使用。不要为了它关掉智能应用控制。说明在 `.claude/skills/suno-producer/references/software-stack.md` |
| 安装时下载失败 | 多半是网络或代理。重跑 `install.cmd`，装好的部分会跳过 |
| 安装时说 SHA-256 不一致，停了 | 下载到的文件和清单不一样，它没有用这个文件。换个网络重跑；还是这样就提 issue |
| 装依赖时说找不到路径 | 文件夹放得太深，挪到浅一点的位置再装 |
| Claude 没有按制作规则来 | 看 `.venv` 在不在、Git for Windows 装了没有。hook 跑不起来时，`CLAUDE.md` 也会带上这两份规则 |
| 整个文件夹搬过位置 | 重跑 `install.cmd`，同意重建 `.venv` |
| Suno 页面对不上，脚本停了 | 页面改版了。先手动粘贴，再提 issue，附上 `sp.py ego doctor` 的输出 |

还解决不了就[提 issue](https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose)，贴日志前删掉用户名和账号。

提 issue 前可以把几套自测都跑一遍：`selftest`、`selftest-mcp`、`selftest-creative`、`selftest-upgrade`、`selftest-atoms`、`selftest-studio`、`selftest-post`、`selftest-ego`。`selftest-atoms` 和 `selftest-post` 各要 9 分钟左右，`selftest-ego` 约 5 分钟。都不碰 Suno 账号。

<a id="uninstall"></a>

## 8. 卸载

**先备份**：你的歌都在这个文件夹的 `projects\` 里，要留就先拷出来。

然后把整个文件夹删掉。便携 Python、ffmpeg、`.venv`、第 6 节装进来的环境和模型都在里面，会一起删掉。

文件夹外面可能还留着这些，用过对应的功能才有：

| 位置（可以直接粘进资源管理器的地址栏） | 是什么 | 怎么清 |
|---|---|---|
| `%LOCALAPPDATA%\suno-runner` | 没装 ego lite 时，`studio-export` 用的专用浏览器配置，**里面有你的 Suno 登录状态** | 先关掉那个浏览器窗口，再删整个文件夹 |
| `%USERPROFILE%\.cache\torch\hub\checkpoints\beat_this-final0.ckpt` | 扒带用的定拍权重，81 MB | 删这一个文件。同一个文件夹里别的文件可能是其他软件的 |
| `%TEMP%\suno-reaper-render-cfg` | 用 REAPER 渲染时的临时配置 | 删掉 |

安装器装依赖时不留 pip 缓存。第 6 节里用 uv 装 basic-pitch 的话，uv 会在用户目录留自己的缓存和 Python 3.10，别的项目也可能在用，要不要清看 uv 的说明。

另外两样不归这个文件夹管：在 Claude 里加过的 Suno 连接（在这个文件夹里运行 `claude mcp remove suno`，要在删文件夹之前），和自己装的 ego lite、REAPER 这类软件（在 Windows 设置里卸载）。
