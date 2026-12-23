# 编曲角色、动机与签名（U7、U8）

> 2026-11-17 升级新增（设计稿 6.4）。写卡时打开（`sources-boundary.md` 第 1 节）。
> 不新增曲式手法：段落顺序和段落对比继续用 `form-catalog.md`；融合、反差乐器的写法照 `fusion-and-signature.md`。本文件只管四件乐器各干什么、什么时候进出、动机由谁承担。
> 证据等级：编曲规则改写自工具包的 MIT 资料【社区】，其中“中途进场、提前退场、能量下降”有 62 首真实多轨的实测（`mc-arrangement-arch` §2.2、§5.1）；Suno 会不会照段落标签进出没有本机记录【补充，待测】。
> 设计写进 `02_brief/brief-creative.md` 的“四角色”“题眼与动机”两栏；卡里只出现乐器句和段落标签。
> 四角色表要填“哪段进 / 哪段退”两列，check-input 会查。
> 这首走原子流程时（开关 `atoms`，按首算，见 `references/atoms-flow.md` 开头；原子化升级 2026-11-21）：四角色只是织体的一种写法，每段用哪些原子、谁进谁出由段落矩阵定。第 5 节的硬约束变成可选原子：check-input 只在配方选了减法、副歌变化这类原子时才查对应的提示（CB-26、CB-27），audit 的 A1、A2、A4 也只在配方要了时才判；四角色表不查（CB-30）。第 2 节中频让位照旧，已进兼容规则 C07（按段提醒）。动机照样可以写进矩阵；签名声音仍是极致线要求的，不是可选项（`references/atoms-flow.md` 第 6 节）。

## 1. 四个角色，各干一件活
| 角色 | 是什么 | 主歌里 | 写进卡的样子 |
|---|---|---|---|
| **铺底** | 一件和声乐器 | 拉长音、换和弦慢 | `warm electric piano holding long chords` |
| **律动** | 贝斯加上带着走的那一个鼓元素 | 低音管音高方向，底鼓管冲击，两者不同时占满每一拍 | `round bass locking with a soft kick` |
| **抬副歌** | 只在副歌进来的一件 | 不在 | 鼓刷、扫弦、一条副旋律，三选一 |
| **应答** | 只在人声换气时响 | 句与句之间 | `a muted trumpet answering each vocal line` |

- **贝斯与底鼓三选一**，写进 brief（`mc-rhythm-section` §7.1）：
  - **咬紧**：贝斯节奏跟底鼓重合，结实；
  - **互答**：贝斯避开底鼓的点，一问一答，舞曲常用，低频不糊；
  - **交织**：需要时重合，不需要时分开。写不出哪里合、哪里分，就退回咬紧。
- **应答**不和人声同节奏、同音区；弦乐应答和吉他应答不同时上。
- 四个角色可以由同一件乐器兼两件（例如钢琴既铺底又应答），但每一件活都要说得出是谁。

## 2. 中频让位
- 300 Hz–2 kHz 让给主唱。钢琴、吉他不在人声音区里和人声同节奏挤占。
- 应答和抬副歌放在高音区短奏，或者放进人声的空档。空档短于约 0.2 秒的“交替”不算交替：后面的弱音会被前面的响声盖住（`mc-texture-layering` §4.2）。
- 两件乐器抢同一频段时三选一并写进 brief：让频（一方减音符、缩短延音）、错开音区、交替出现。交替出现往往最好。
- 背景元素少变，前景元素才多变。背景变得和主角一样勤，就没有主角（`mc-texture-layering` §5）。
- 生成后 `sp.py audit` 按段报人声频带占比，评分卡“人声与伴奏比例”参考它，听感由你答。

## 3. 弦乐只选一种写法
一首只选一种，在四个角色里只占一个：

| 写法 | 角色 |
|---|---|
| 铺底（长音 pad） | 铺底 |
| 加花（拨奏、短句点缀） | 应答 |
| 副旋律（一条对位线） | 抬副歌 |
| 齐奏（和人声或主旋律同度、八度） | 抬副歌，只用在最后一遍副歌 |

不写 `lush strings`、`full orchestra`、总谱术语（`sul ponticello`、`divisi`）；它们写了也听不到具体分工（升级设计稿第 5 节“写了也听不到”一栏）。

## 4. 段落标签只写进出
- 每段标签只写这一段与上一段的差别，1–2 个词，优先写谁进谁出：

```text
[Verse 1 - bed and voice]
[Pre-Chorus - bass enters]
[Chorus - lift enters]
[Verse 2 - drums out]
[Bridge - bed only]
[Final Chorus - answer joins]
```

- 不写 full band、lush strings、choir、key change up、`[Energy: High]` 这类。
- 全局走向在情绪句写一个短语，例如 `first chorus sparse, final chorus full`；力度用官方词汇表的写法（`crescendo into the chorus`、`sparse piano and vocals`）【官方，help 9010177】。
- `[Build]`、`[Drop]` 只在电子类流派用（`structure-tags.md`）。

## 5. 硬约束（每首都查）
1. 至少一件乐器中途进场、一件提前退场。说不出“什么时候退”的乐器，通常就是让编曲变平的那一件（`mc-arrangement-arch` §5）。
2. 第二段主歌和第一段至少差一项（`mc-arrangement-arch` §6）。判据不是加或减，是不一样：主歌一已经很满，主歌二就减；主歌一是极简开场，主歌二就加。
3. 每遍副歌编制差一项；歌词仍逐字相同。
4. 能量曲线至少下降一次（`ai-defaults.md` A2）。把每段能量写成 0–10 的数列，不能是一路不降的斜坡。dub、minimal techno 这类靠音色缓变的形式例外，要在 brief 写明走的是这条路。
5. 极简编制（人声加一把吉他、独奏钢琴）没有足够的层可进退：这时用音区、力度、织体疏密承担段落对比，并写明。

## 6. 副歌怎么拉开
- 主副歌同一个 BPM。
- 副歌靠这三样拉开，选一到两样：
  1. 人声上方加一个短奏 hook（高音区、句尾）；
  2. 句与句之间一句反音区的应答；
  3. 换和弦的频率加快一倍（`theory-pocket.md` 第 3 节）。
- 不靠加响、加满。流行抒情的副歌爬升是它的身份，可以要；民谣、爵士、trap 的副歌可以更静（`genre-identity/<曲风>.md`）。

## 7. 乐器句用动词
- 每件乐器都要回答“它干什么”，用动词写：`active melodic bassline answering the vocal`、`fingerpicked guitar carrying the verse`、`piano stabs punctuating the chorus`。
- 两件以上光名词乐器（`piano, guitar, strings`）是默认写法（`ai-defaults.md` P3），会把角色交给模型去猜。
- 乐器句仍是 2–4 件（`suno-prompting.md` 第 2 节）；抬副歌、应答如果不在 Style 里，就只写进段落标签。

## 8. 动机就是题眼的节奏（U8）
用已有的 `form-catalog.md` F02、F17，不另写动机手法。
- **题眼那一行的字数和重音就是动机。** 先在 brief 写出它的节奏（例：七个字，重-轻-轻-重-轻-重-重）。
- 前奏用铺底或应答乐器先走这个节奏，前 20 秒内出现。副歌的音高由 Suno 定，节奏由这句词定。
- 器乐动机连续最多出现三次，第三次换乐器或换八度；全曲至少出现三次，位置不要平均分布，最后一次变形（换音色、移八度、拉长）（`mc-arrangement-arch` §7）。词不改。
- 写进卡的位置：`[Intro - <乐器> plays the hook rhythm]`、`[Outro - hook rhythm on <另一件乐器>]`，以及乐器句里承担动机的那件乐器。
- 生成后前奏听不到题眼节奏：下一轮只改前奏标签（一次一个变量）。
- “说三遍”（Style、Intro 标签、Exclude 排掉同音区的竞争乐器）是社区说法，列为待验证实验 E4，不当规则用。

## 9. 签名声音：两级
| 级别 | 是什么 | 规则 |
|---|---|---|
| **单曲签名** | 承担动机的那件乐器（或一种律动、一个音色） | 和账本最近 8 首不撞（`sp.py ledger compare`）；人声不算签名 |
| **系列招牌** | 同一系列、同一张专辑共用的 1–2 件乐器或一种制作质感 | 可以保留；单曲签名仍然每首不同 |

- 签名声音和歌词里的签名句、系列标志（C13）是三件事，分开用（`fusion-and-signature.md` 第 0 节）。
- 签名乐器要有活干：它就是第 1 节里的应答或抬副歌，不是挂名。

## 10. 生成后查什么
| 听到的 | 下一轮只改 |
|---|---|
| 没有一次句间应答 | 应答的进出（段落标签） |
| 编制从头到尾不变 | 段落进出（`failure-playbook.md`） |
| 副歌三遍一样 | 每遍差的那一项 |
| 前奏听不到题眼节奏 | 前奏标签 |
| 签名乐器听不见 | 乐器句里它的位置（放第一件）或它的动词 |

结果记进 `takes.csv` 的 `motif`、`var` 两列；用听题问你（A 听得见 / B 弱 / C 没有），不凭感觉填。

## 来源
工具包 = 一份第三方 MIT skill 的合集（没有随仓库发布，见 `references/glossary.md`）。只改写方法，书中原文、谱例、真名样本都没有搬。
- `01-作曲理论与和声\mc-arrangement-arch\SKILL.md` §2.2、§5、§6、§7（MIT，jtydhr88-music-composition-skills）：能量下降、中途进与提前退、第二遍不复制、非人声 hook 的布局
- `01-作曲理论与和声\mc-texture-layering\SKILL.md` §4.2、§5（MIT）：频段冲突三解、变化率
- `01-作曲理论与和声\mc-rhythm-section\SKILL.md` §7.1（MIT）：贝斯与底鼓三种关系
- regiellis suno-songwriter-agent-skill（MIT）：乐器写动词，经 `fusion-and-signature.md` 转来
- 官方词汇表：https://help.suno.com/en/articles/9010177
