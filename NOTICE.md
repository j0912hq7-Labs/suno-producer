# 出处与许可 / Notices / 출처와 라이선스

The [MIT licence](LICENSE) applies only to original work that j0912hq7-Labs owns and can license separately. Third-party materials retain their original licences and attribution requirements. This MIT grant covers the author’s original contributions to the code, documentation, website and images. The licence does not grant rights to songs generated with Suno. This is an independent project with no affiliation to Suno.

[MIT 라이선스](LICENSE)는 j0912hq7-Labs가 저작권을 보유하고 별도로 허가할 수 있는 창작물에만 적용됩니다. 제3자 자료에는 원래의 라이선스와 저작자 표시 조건이 그대로 적용됩니다. 이 MIT 라이선스는 코드, 문서, 웹사이트와 이미지 중 저자가 직접 만든 부분에 적용됩니다. 이 라이선스는 Suno로 생성한 곡에 대한 권리를 부여하지 않습니다. 이 프로젝트는 Suno와 제휴 관계가 없는 독립 프로젝트입니다.

## 1. 本仓库

- [MIT 许可证](LICENSE) 仅适用于 j0912hq7-Labs 享有版权且可单独授权的原创部分。第三方内容沿用各自的原许可和署名要求。授权范围包括代码、文档、官网和图片中由作者独立创作且有权授权的部分。使用、修改、再分发或商用时，应按 MIT 条款在所有副本或实质性部分中保留版权声明和许可声明。
- **本仓库的 MIT 授权不覆盖第三方内容，包括第 2、3 节列出的代码和资料。** 它们仍按各自的许可（BSD-2-Clause、MIT、Apache-2.0、CC BY 4.0、OFL 1.1），再分发时要一起保留它们的版权声明、许可原文和署名，请一并保留本文件和相应的许可原文。
- 本项目和 Suno, Inc. 没有关系，也没有得到它的认可。Suno、REAPER、MuseScore、Claude 等名称是各自权利人的商标，这里只用来说明能和什么一起用。
- 用 Suno 生成的歌能不能商用、归谁，由你的 Suno 套餐和 Suno 当时的条款决定。本仓库不提供法律意见。
- 仓库里没有音频文件、采样、模型权重，也没有歌曲。官网上的七条波形是从一首真的歌算出来的包络数字，还原不出声音。

## 2. 随仓库分发的第三方代码和数据

| 名字 | 来源 | 许可 | 在哪 |
|---|---|---|---|
| ToJyutping（粤语注音） | https://github.com/CanCLID/ToJyutping | BSD-2-Clause，© 2024 Cantonese Computational Linguistics Infrastructure Development Workgroup，许可原文随附 | `scripts/vendor/ToJyutping/` |
| pypinyin 的 pinyin_dict（汉字读音） | https://github.com/mozillazg/python-pinyin | MIT，© 2016 mozillazg, 闲耘；单字数据来自 pinyin-data，MIT，© 2016 mozillazg | `scripts/data/zh_finals_tones.tsv`，由它生成的韵母声调表 |
| lyric-writing 的 verify_zh（韵表、多音字表） | https://github.com/bq1998-dot/lyric-writing | MIT，© 2026 bq1998-dot | 同上，以及 `scripts/lyric_lint.py` 的多音字修正 |
| rhymewright 的英文音节估计 | https://github.com/Heisreason/rhymewright | MIT，© 2026 Heisreason | `scripts/lyric_lint.py`，移植成 Python |
| Sidespread 的缺损检测、侧声道取材、保真门 | https://github.com/backrunner/sidespread | Apache-2.0，Copyright 2026 Sidespread contributors；改过，改动写在代码注释里 | `scripts/fidelity_gate.py`、`scripts/hf_defects.py`、`scripts/fx_repair.py` |
| Deshimmer 的闪烁检测和压制 | https://github.com/TheApeMachine/deshimmer | MIT，Copyright (c) 2025-2026 TheApeMachine | `scripts/hf_defects.py`、`scripts/fx_repair.py` |
| noslop 的包络相关 | https://github.com/leckminartor/noslop | MIT，Copyright (c) 2026 Klaus (leckminartor) | `scripts/hf_defects.py` |

官网用的字体也随仓库分发，都是子集，许可是 SIL Open Font License 1.1，原文在 `docs/fonts/OFL.txt`：

| 字体 | 来源 | 文件 |
|---|---|---|
| Geist，© 2024 The Geist Project Authors | https://github.com/vercel/geist-font | `docs/fonts/geist-400.woff2`、`geist-700.woff2` |
| Noto Sans SC、Noto Sans KR，© 2014-2021 Adobe | https://github.com/notofonts/noto-cjk | `docs/fonts/display.woff2`、`display-ko.woff2` |

第一张表的路径都在 `.claude/skills/suno-producer/` 下。MIT 许可原文见本文件第 7 节，Apache-2.0 的许可原文在 `references/creative/LICENSE-Apache-2.0.txt`。

## 3. 改编自第三方的资料

需要署名的（CC BY 4.0，https://creativecommons.org/licenses/by/4.0/ ）。都做过改写、翻译或重排：

| 名字 | 来源 | 用在哪 |
|---|---|---|
| suno-lyrics-skill，previtlab | https://github.com/previtlab/suno-lyrics-skill | `references/flow/rhyme-ko.md` 的韩语音节、收音、语尾规则 |
| suno-prompt-guide，MeriaApp | https://github.com/MeriaApp/suno-prompt-guide | `references/exclude-catalog.md` 的分流派排除词，`structure-tags.md` 的对唱示例 |
| Suno v6 Cookbook，MJorgin 和贡献者 | https://github.com/MJorgin/suno-v6-cookbook | `references/exclude-catalog.md`、`suno-prompting.md` 的一部分写法 |
| Trado / Casal 的出厂风格目录，Valongo Audio | https://github.com/valongo-audio/trado-casal （目录是 CC BY 4.0，源码是 AGPL，没有用源码） | `references/atoms/R-rhythm.yaml` 里标 S4 的鼓型、速度、摇摆值 |

Apache-2.0，许可原文在 `references/creative/LICENSE-Apache-2.0.txt`：

| 名字 | 来源 | 用在哪 |
|---|---|---|
| suno-songwriting-skill，NuNaught | https://github.com/NuNaught/suno-songwriting-skill | 人声原型、融合方法、曲式目录 |
| SunoForge，sanic732 | https://github.com/sanic732/SunoForge | 桥接流派的思路、字段上限、无效标签清单 |
| suno-super-prompt，jasonmello | https://github.com/jasonmello/suno-super-prompt | 一条排除思路 |

MIT，只取思路、术语或少量短语：coroboros/agent-skills，regiellis/suno-songwriter-agent-skill（© 2026 Regi Ellis），jtydhr88/music-composition-skills 和 jtydhr88/lyric-writing-skills（© 2026 Terry Jia；其中的书摘不在 MIT 范围，没有用），musegen/music-prompt-skill（© 2026 MuseGen），pemeunier/Electronic_Music_Mentor，zarlor/suno-band-manager，trumanzhongqiang/music-skill，Hao0321/ai-media-generator，gh02t0/suno-studio，lewyk510/songwriting-suno（仓库写 MIT；用在 `references/atoms/R-rhythm.yaml` 和 `M-melody.yaml` 里 `license` 写了它的 19 条），AIMusicAlliance/suno-prompt-tool，NousResearch/hermes-agent，tonaljs/tonal，Cabbagito 的 guitar-theory，tubone24 的 midi-agent，fridzema 的 suno-skill。felixroos/leetsheet（package.json 写 ISC）：只取乐谱文本的写法，解析代码另写。

不要求署名，照样列出：bitwize-music-studio/claude-ai-music-skills（CC0，流派档案、词汇、艺人名拦截表的种子）、naqashmunir21/awesome-suno-prompts（CC0）、n2p5/skills（Unlicense）。

逐个文件用了什么、改了什么，见 `references/creative/NOTICE.md` 和各文件的“来源”。

## 4. 只引用事实或结论，没有复制

- 没有许可的仓库：RealBombi/suno-songsmith、2253313452why-eng/suno-songcraft、mttkllr/suno-field-guide、danlex/suno-lab、zawsstt/suno-prompt-audio-analyzer-skill、woneway/suno-song-creation、frankxai、jwynia。
- 鼓型资料：早期版本引用过 GiantSteps/drum-pattern-datasets、stephenhandley/DrumMachinePatterns、darosh/pocket-patterns 的鼓型网格，前一份没有许可，后两份的底本是鼓机书和手册，许可说不清。公开前这些网格已经全部换成按通行打法自己写的，写着“网格为本项目自写”。少数条目和任何一份鼓型资料都会有几格相同，因为那几格就是这个律动的定义（二、四拍军鼓，雷鬼第三拍的底鼓，gahu 和 shiko 的铃声时间线这类传统节奏型）。
- 许可不兼容、只取思路：libraz/midi-sketch（AGPL-3.0）、cantopop（CC BY-NC-SA）、music-understand（CC BY-NC）。
- 维基百科（CC BY-SA 4.0）：只取事实。
- Suno 帮助中心、发布说明和流派页：取事实。流派页的示例写法只留转述；界面提示、模型介绍、发布说明里有几处带出处的英文短引用，用来说明官方原话是怎么说的。
- 音乐教学和制作文章（Attack Magazine、Native Instruments、iZotope、Sound on Sound、MusicRadar、Splice、EDMProd、Open Music Theory 等）：取速度、摇摆值、做法这类事实，附链接。
- 算法出处：RBJ Audio EQ Cookbook；Moorer 1979；Dattorro 1997；J. O. Smith 的数字滤波资料；ITU-R BS.1770。代码自己写。
- 修音：切音和重做的规则、一部分取值来自 miskibin/synkopa（AGPL-3.0），只取思路，没有抄代码；小弯音不修来自 sammythayermusic-ship-it/Mahogany（MIT）；音中心和整音平移来自 BERT-APC 论文（arXiv 2511.20006），选目标音的四项代价来自 MIDIBack 论文（arXiv 2609.28008）。
- 改前改后的评测：多分辨率频谱距离的思路来自 auraloss（Apache-2.0，https://github.com/csteinmetz1/auraloss ）；差值和起音强度求相关的思路来自 Deshimmer（MIT）；听觉频带用 Glasberg 与 Moore 1990 年的公式。
- 啸叫检测里“离音符 15 音分以内当音乐”来自 henricksmedia/shimmer，没有用代码。
- 分离、扒带、和弦的分块拼接、补八度、量力度、合成和弦都是自己写的，只调用第 5 节那些工具公开的函数。

## 5. 安装时下载的东西（不在仓库里）

| 名字 | 来源 | 许可 |
|---|---|---|
| Python 3.12.10 | https://www.nuget.org/packages/python/3.12.10 ，Python Software Foundation | PSF License |
| FFmpeg 9.0.2 essentials | https://github.com/GyanD/codexffmpeg/releases ，gyan.dev 构建 | GPL v3 |
| numpy、scipy、soundfile、python-soxr | https://pypi.org | BSD-3-Clause；soxr 和 soundfile 自带的 libsndfile 是 LGPL |
| pyloudnorm、PyYAML、faster-whisper | https://pypi.org | MIT |
| matchering 2.0.6 | https://pypi.org/project/matchering/ | GPL-3.0，可选；没有它只是少一种参考母带。它不在本仓库里；把它和本项目打成一个包再分发时，要另外满足 GPL-3.0 |

`INSTALL.md` 第 6 节的可选工具各按自己的许可使用，都由你自己下载，仓库里没有它们的代码和权重。后期用到的几样：

| 名字 | 来源 | 许可 |
|---|---|---|
| matchering 2.1.0（独立环境 `.venv-mg`） | https://github.com/sergree/matchering | GPL-3.0-or-later，只当外部程序跑 |
| SubRoformer，代码提交 adb2424，权重提交 52aec5e | https://github.com/ArchiMickey/SubRoformer | 代码 MIT，权重 MIT，写明可以商用；训练数据含 MUSDB18-HQ（那套数据只许非商业），作者提醒使用的人自己核对 |
| dettato 2.0.1，三份权重 | https://github.com/KobiMusic/dettato | 代码、权重都是 Apache-2.0 |
| lv-chordia 1.1.0，权重在包里 | Music X Lab，ISMIR 2019《Large-Vocabulary Chord Transcription via Chord Structure Decomposition》 | MIT |
| Smule Renaissance Small（人声修复） | https://huggingface.co/smulelabs/Smule-Renaissance-Small | 代码和权重 MIT，Copyright (c) 2025 smulelabs |
| anvuew 的主唱与和声拆分、去混响权重 | https://huggingface.co/anvuew/karaoke_bs_roformer 、https://huggingface.co/anvuew/dereverb_bs_roformer | GPL-3.0 |
| audio-separator 自带的 BS-Roformer 网络 | https://github.com/karaokenerds/python-audio-separator | MIT，Copyright (c) 2023 karaokenerds |
| zimtohrli 0.2.1.post1（量两版差多少） | https://github.com/google/zimtohrli | Apache-2.0 |

特别注意：

- **Music Flamingo 是 NVIDIA 非商用许可**，只当分析用的第二双耳朵，不进成品，也不自动安装。
- MuseScore、LilyPond、Dragonfly Reverb 是 GPL，本仓库只把它们当外部程序调用。
- REAPER 是商业软件，评估期过后要买许可。
- 分离模型的权重各有许可，商用前自己核对。

## 6. 拿不准的

下面两处参考过没有写明许可的资料，现在只剩单词和很短的通用说法。权利人有意见，请提 issue，会改写或删除。

1. `references/style-vocab/` 各文件末尾列出的提示词网站：留下来的是流派名、乐器名和 felt piano、sidechain pump 这类行内通用短语。较长的说法和示例句，公开前已经改写成自己的话，方括号里的编号只说明这个用法在哪见过。
2. 「全球歌手&乐队风格提示词」：网上流传的文本，没有作者和许可，没有随仓库分发。只用它数过哪些词常见，留下来的是 mellow、laid-back、tape grain 这类单词和两三个词的通用组合，见 `references/creative/vocal-archetypes.md` 标 S22 的词和 `descriptors-extra.md` 第 3 节。没有收人名、句子，也没有“词对应哪位歌手”的对照。

## 7. MIT 许可原文

适用于第 2 节的 pypinyin、lyric-writing、rhymewright、Deshimmer、noslop，各自的版权声明见表内。

> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
