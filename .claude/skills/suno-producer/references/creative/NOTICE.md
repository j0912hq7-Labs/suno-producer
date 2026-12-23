# 出处与许可（发散层资料，2026-11-14）

`references/creative/` 下的资料是本 skill 自己写的。其中一部分思路、术语和取值，改写自下面这些外部资料：
- 没有整段搬运原文，各文件的“来源”一节写明了取了什么、改了什么。
- 这里的内容都是 `status: assumption`，不是 Suno 官方资料。

## 许可原文
- **Apache-2.0**：随附原文 `LICENSE-Apache-2.0.txt`（本目录）。
  - 改写过的文件都在自己的“来源”一节写明改了什么（Apache-2.0 第 4 条 b 款）。
  - 上游仓库根目录没有 NOTICE 文件，所以没有需要转载的 NOTICE 内容。
- **MIT**：只借了思路、术语和事实，没有复制代码，也没有复制文本的实质部分。下面照样列出版权人，标明来源。
- **CC0-1.0、Unlicense**：不要求署名，照样列出。

## 上游清单
| 上游 | 许可 | 版权人 | 用在哪些文件 | 用了什么 |
|---|---|---|---|---|
| NuNaught/suno-songwriting-skill（https://github.com/NuNaught/suno-songwriting-skill ）。别的文件里写的“78 包”就是它 | Apache-2.0 | 该仓库的作者 | `vocal-archetypes.md`、`fusion-and-signature.md`、`form-catalog.md`、`descriptors-extra.md`、`strategy-deck.md` | 人声坐标的维度和部分取值、参考原型的方向；融合公式、签名声音、乐器角色、世界乐器清单；曲式手法清单；织体与律动术语；牌面思路。全部用中文重写并删减 |
| jtydhr88/music-composition-skills（“工具包”01、02 组） | MIT | Copyright 2026 Terry Jia。仓库 NOTICE 写明书摘、译文、谱例不在 MIT 范围，这些都没有用 | `form-catalog.md`、`fusion-and-signature.md`、`descriptors-extra.md`、`genre-pool.yaml` | 能量曲线、段落对比、落差副歌、转调警戒、和声色彩、持续音和配器常识；拉丁律动的速度和底鼓型（只取事实） |
| jtydhr88/lyric-writing-skills（工具包 04 组） | MIT | 同上，NOTICE 的限制也相同 | `form-catalog.md`、`strategy-deck.md`、`lyric-craft.md` | 形式的性格、桥段的翻转、预副歌和桥段的比例；歌词技艺的方法（见 `lyric-craft.md` 的来源） |
| bitwize-music-studio/claude-ai-music-skills 0.103.0 | CC0-1.0 | — | `genre-pool.yaml` | 26 个流派的特征、歌词惯例、提示词关键词，去名后用中文改写 |
| regiellis/suno-songwriter-agent-skill | MIT | Copyright 2026 Regi Ellis | `fusion-and-signature.md`、`exclude-extra.md` | 影响源分工、冲突处理、80/20 的比喻、hook 载体；排除要指名具体的声音 |
| musegen/music-prompt-skill（工具包 06 组） | MIT | Copyright 2026 MuseGen | `fusion-and-signature.md`、`descriptors-extra.md`、`exclude-extra.md` | 上下层写法；同一情绪的两条制作路线、情绪对；排除要指名 |
| n2p5/skills 的 oblique-strategies | Unlicense | — | `strategy-deck.md` | 抽卡机制：脚本抽、模型不挑。牌面全部自写，没用原版卡片 |
| pemeunier/Electronic_Music_Mentor（em-break-a-habit，工具包 08 组） | MIT | 该仓库的作者 | `strategy-deck.md` | 对着已经成了模式的习惯下手 |
| jasonmello/suno-super-prompt | Apache-2.0（2026-12-23 在 GitHub 核对） | 该仓库的作者 | `exclude-extra.md` | “排除题材的字面声音”这一个思路，没有读原文 |

## 只引用结论的教学和研究资料
- Music Theory Online 2022 的后副歌研究：`form-catalog.md` F07。
- Open Music Theory（AABA 与分节歌、调式混用）：`form-catalog.md` F20、F21；`fusion-and-signature.md` 第 5 节。
- Robin Frederick 的 K-pop 写作文章：F11。
- iZotope 的段落对比文章：段落对比六要素、F10。
- Gary Burns 1987 的 hook 分类，BMI 关于签名 lick 的文章：`fusion-and-signature.md` 第 2 节。
- Pat Pattison 的视角文章，以及 Berklee 的教学材料：F16。
- 社区报告（pastebin、媒体转述的数据分析）：只引结论，见各文件来源一节。

## 没有许可的资料
- 「全球歌手&乐队风格提示词」4 个文本文件，没有作者，也没有许可。没有随仓库发布。
- 只收了在多条记录里都出现的通用单词和两三个词的组合，例如 mellow、laid-back、tape grain。这些词本来就是行内通用词，换一份资料也会得到同样的词：
  - 不收人名和句子；
  - 不建“词 ↔ 艺人”对照；
  - 没有一个原型或条目是从单条记录改写的。
- 用在 `vocal-archetypes.md`（标 S22）和 `descriptors-extra.md` 第 3 节。

## 本 skill 自己的资料
`suno-prompting.md`、`style-vocab/`、`vocal-tags.md`、`structure-tags.md`、`exclude-catalog.md`、流派模板和本机实测记录，只引用，不改。

## 2026-11-17 升级新增的改写来源
| 用在哪 | 上游 | 许可 | 怎么用 |
|---|---|---|---|
| `theory/harmony-midi.md`、`creative/theory-pocket.md`、`creative/arrangement-roles.md`、`flow/rap-flow.md`、`flow/rhyme-*.md` | jtydhr88/music-composition-skills（mc-*）、jtydhr88/lyric-writing-skills（lw-*）、Cabbagito guitar-theory、tubone24 midi-agent | MIT（书摘、译文、谱例、歌词原文不在 MIT 范围内） | 只改写方法，不搬原句、例句和歌词 |
| `scripts/lyric_lint.py`、`scripts/data/zh_finals_tones.tsv` | pypinyin 0.55.0 的 pinyin_dict（只读作数据）；bq1998-dot/lyric-writing 的 verify_zh 韵表与多音字表 | MIT | 生成字表与十三辙映射 |
| `scripts/lyric_lint.py` 的英文音节估计 | Heisreason/rhymewright `services/sunoFormat.ts` | MIT | 移植正则思路 |
| `flow/rhyme-ko.md` | previtlab/suno-lyrics-skill | CC BY 4.0 | 改写韩语音节、받침、语尾规则，注明出处 |
| `creative/fusion-and-signature.md` 5b 节 | sanic732/SunoForge（CORE_01_STYLE §10）；coroboros/agent-skills（suno-produce） | Apache-2.0；MIT | 桥接流派与速度兼容的思路 |
| `creative/arrangement-roles.md` 的乐器动词写法 | regiellis/suno-songwriter-agent-skill | MIT | 思路 |
| `creative/genre-identity/` | bitwize-music-studio/claude-ai-music-skills 的流派档案（CC0）；woneway/suno-song-creation genre-profiles（无许可证） | CC0；无许可证只借思路 | 去掉 Artists、Reference Tracks；不抄 woneway 文字 |
| `scripts/form_audit.py` 的指标设计 | jtydhr88 的 mc-ai-tell-audit；zarlor/suno-band-manager section_map | MIT | 只借指标定义，算法用 numpy / scipy 自写 |
| 只引结论（无许可证 / 非商用） | woneway（Kirby 2023 声调数据转引）、mttkllr field guide、danlex suno-lab、zawsstt、frankxai、工业化手册；cantopop（CC BY-NC-SA）、music-understand（CC BY-NC） | — | 不复制文字 |
