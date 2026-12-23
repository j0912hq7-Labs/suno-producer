# 资料边界（U1）

> 用途：写卡时读什么、哪些只作对照、外来的词怎么进卡、哪些库不碰。
> 证据等级照 `suno-prompting.md`：【官方】【界面】【社区】【补充】。本文件的规则都是【补充】，是本 skill 的制作选择。
> 外部资料都没有随仓库带。取了哪些上游、各是什么许可，见仓库根目录的 `NOTICE.md` 和 `creative/NOTICE.md`。

## 1. 写卡时只读这几份
每首歌写 `suno-input.md` 时，打开的文件只有：

| 文件 | 管什么 |
|---|---|
| `creative/genre-identity/<曲风>.md` | 这一首的曲风身份，一次只读一份 |
| `creative/theory-pocket.md` | 一页乐理：律动词、调、和声一句疏密 |
| `creative/arrangement-roles.md` | 四个角色、段落进出、签名声音 |
| `flow/rhyme-<语言>.md` | 这一种歌词语言的 flow 与押韵 |
| 工艺层现有文件 | `suno-prompting.md`、`style-vocab/<流派>.md`、`style-vocab/_common.md`、`vocal-tags.md`、`structure-tags.md`、`exclude-catalog.md`、`pronunciation-zh.md`（中文） |

- 条件读：走 MIDI / Cover 渲染通道才读 `theory/harmony-midi.md`；说唱才读 `flow/rap-flow.md`；你要求 v6.1-wild 才读 `model-routing.md` 的 wild 部分。
- 写完一张卡还要去翻整本乐理或外部合集，说明上面几页缺东西。补进对应的那一页，不在卡里临时搬。

## 2. 只作对照、不进粘贴框
这些资料可以打开看“别人怎么写”，写进卡的词仍然来自第 1 节的文件。

| 资料 | 为什么只对照 |
|---|---|
| 网上的风格提示词合集（包括 CC0 的 awesome-suno-prompts） | 多数没在 v6 上做对照；评价词、艺人名混在里面 |
| 按歌手名拆解风格的指南 | 整份围绕真名展开；只看拆解的维度，不看内容 |
| 和声进行表 | 级数不进 Style（`theory-pocket.md`） |
| 六种 flow 原型 | 写成原型会变成新模具；只在 brief 里对照音步 |
| 卖提示词、卖工具的博客 | 只当故障旁证：先查 `failure-playbook.md`，再看它有没有同样症状 |

## 3. 清洗闸
从外部资料借来的任何一个词，进 Style、Exclude 或段落标签之前，过下面五道。任何一道没过，这个词就不用。

1. **五句结构**：能放进人声、流派与律动、乐器、情绪、制作中的某一句。放不进去的不收。
2. **8–12 个短语**：加进来以后全框仍在 8–12 个短语、1000 字符以内；超了就换掉一个旧短语，不硬加。
3. **物理词**：音色、音域、乐器、空间、年代器材、律动。评价词（professional、radio-ready、emotional masterpiece）和触发默认的词（epic、anthemic、soaring、catchy）不收。
4. **无艺人名**：对 `artist-blocklist.txt` 跑一遍 `sp.py check-input`；乐队名、制作人名、厂牌名、“X style”同样不收。
5. **Exclude 裸词 2–4 项**：借来的排除项写成裸词，不写 no、不写句子，和 Style 不冲突。

接入一个新的外部 skill 之前，先看它的脚本和权限，再谈上面五道。

## 4. 禁止名单
下面这几类库不读代码、不抄步骤、不运行，也不在任何文件里写它们的用法：

| 类 | 怎么认 |
|---|---|
| 非官方接口、令牌、Cookie 封装 | 名字里带 suno-api、suno-cli 之类，要你贴 Cookie 或令牌的 |
| 下载器、批量抓取 | 名字里带 downloader，或绕过官方下载取音频的 |
| 验证码、去水印 | 任何声称处理 hCaptcha 或去除水印的脚本和网站 |

带登录、代填、验证码脚本的 skill 只看文字说明，脚本一行都不执行。

这些规定和 `rights-and-tos.md`、工作区 CLAUDE.md 一致：不接非官方 API，不读 Cookie，不碰验证码，不移除水印。

## 5. 要补资料时去哪找
都是公开仓库。先核对许可，再用自己的话改写进对应的 reference 文件，出处记进 `creative/NOTICE.md`；原文不复制进 skill。

| 任务 | 上游 | 许可 | 怎么用 |
|---|---|---|---|
| 和声、曲式、编曲、配器、曲风特征 | jtydhr88/music-composition-skills | MIT（书摘、译文、谱例不在范围内） | 改写方法；和声只在 MIDI / Cover 通道用 |
| 歌词方法、多语种歌词 | jtydhr88/lyric-writing-skills | MIT（书中引文和歌词引用不在范围内） | 改写方法（已并进 `creative/lyric-craft.md`、`flow/`） |
| 流派档案、歌词审稿、发行流程 | bitwize-music-studio/claude-ai-music-skills | CC0-1.0 | 流派档案里 Artists、Reference Tracks 两节整节丢掉，再过 `artist-blocklist.txt` |
| 人声、标签、融合 | NuNaught/suno-songwriting-skill | Apache-2.0 | 过清洗闸才能借词 |
| 调式特征音 | Cabbagito 的 guitar-theory | MIT | 只在 MIDI 通道 |
| 电子音乐打磨 | pemeunier/Electronic_Music_Mentor | MIT | 改写方法 |

## 6. 许可的三条底线
- 没有许可证的外部资料只引结论，不抄文字。
- CC BY-NC、CC BY-NC-SA 的资料不改写进 skill。
- 网页文章只引事实，附出处。
