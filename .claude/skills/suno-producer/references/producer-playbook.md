# 制作人手册：参考曲、出批、筛选、站内修补

唱片团队的顺序是：定这首歌的工作，分析参考，写作，前期制作，录多条，挑和修，混音，母带，质控，发行。Suno 把“录多条”压缩成了点一次 Create，前后的环节仍然要人做。本文件只写 skill 之前缺的四件事。

## 1. Sound Blueprint：把参考曲变成描述词
不写名字，把参考曲拆成五维，填进 `brief.md` 第 4 节，再搬进 Style 的对应句子。
```text
instrumentation : 3 named instruments with adjectives              -> Style: instruments sentence
vocal           : gender, range, timbre x2, delivery, placement    -> Style: vocal sentence
rhythm feel     : BPM, straight / swung / half-time, drum sound    -> Style: genre + feel sentence
production era  : decade or gear, room, width, dynamics            -> Style: production sentence
lyrical stance  : person, scale of theme, tone                     -> lyrics
```
情绪不在五维里，取自 brief 第 2 节的“情绪×2 + 走向”一列，写进 Style 的情绪句。
做法：借鼓组不借旋律；描述房间（dead vocal booth、wooden church、stadium echo）；用年代器材说年代（LinnDrum、gated reverb、Juno-106 pads）。

`sp.py analyze` 的数值翻译成词。速度、调式、低频、压缩四行来自一个开源分析 skill 的映射；LRA 和立体声两行是本 skill 的假设，前几首歌校准后再改。
| 实测 | 写成 |
|---|---|
| BPM <70 / <90 / <110 / <130 / <150 / 更高 | very slow / slow / mid-tempo / upbeat / driving / fast，同时写数字 |
| 大调 / 小调 | bright, uplifting / dark, melancholic |
| 超低频能量占比高 | sub-heavy, 808 bass |
| 峰均比很低 | heavily compressed, loud |
| LRA <5 LU / >9 LU（假设） | consistent, compressed / dynamic, breathing |
| 立体声相关 >0.7 / <0.3（假设） | narrow, mono-leaning / wide stereo |

能测的用数值，要听的（人声音色、律动感、年代感）用 A/B/C 选择题问用户。同响度下比较，差两三分贝就会让更响的那条显得更好。

### 1.1 借哪一点，不借什么
每首参考曲在 `brief.md` 第 4 节写两栏，每首歌恰好 2 首参考：

| 栏 | 写什么 | 例 |
|---|---|---|
| 借哪一点 | 五维里的**一维**，写成物理描述 | 鼓组：干、近、军鼓短；人声：气声多、离麦近 |
| 不借什么 | 旋律、和弦进行、歌词、标志性的 riff 和音色组合、编曲的段落顺序 | 不借它的前奏 riff；不借它副歌的那句节奏 |

- 一首参考只借一点。借两点以上，就是在仿一首歌。
- **测量值只进报告**：`sp.py analyze` 得到的 BPM、调、LUFS、LRA 写进 `01_analysis\` 的报告和 brief，用来校准“借的那一点”。数值本身不抄进 Style；Style 里只写第 1 节表格翻译出来的词，BPM 按这首自己的 `bpm_range` 定。
- **歌词只取统计特征**：参考曲的歌词只看行数、每行字数、押韵密度、重复几次题眼这类统计，不摘句子、不借意象、不借题眼。
- 参考曲的名字只记在 brief 里，不进提示词（`suno-prompting.md` 开头的约定）。

## 2. 出批与筛选
- 一次 Create 出 2 条。来源建议同一个提示词至少看 4 条再下结论，所以预算允许时每轮点 2 次；数量不是目标，候选集保持小。每轮几次以 `brief.md` 第 5 节为准。
- 一轮有 4 条时：先各听到第一个副歌结束，淘汰 1 条，其余最多 3 条完整听，这样不超过 SOP 的试听上限。
- 一轮只改一个变量，保留上一版并记 `takes.csv`。两条 clip 之间的差别常常比一次改动的效果还大，所以 Variety 必须 Off。
- 先器乐后人声（可选）：歌词框留空（界面没有 Instrumental 开关），用短版 Style 出一次，配器和质感对了再上歌词。
- 筛选顺序，先淘汰后比较：与提示词是否一致（流派、人声、速度、时长）；一票否决项；人声；hook；段落对比；混音。按 brief 评判，不按新鲜感，开头十秒会误导。
- 三轮还不对就停：概念错了，换方案或换模型，由用户选。
- 模型：成品和首轮用 v6.1。v6.1-wild 只在用户明确要求时走（`model-routing.md`），v6-mini 打草稿。不同模型的结论不要混成一条规则。

## 3. 先诊断，再选破坏最小的工具
说不出“哪里坏了、在第几秒、要保住什么”之前，不要动任何工具。只有全局失败才重新生成。
| 失败类型 | 工具 | 注意 |
|---|---|---|
| 方向错（流派、人声、速度） | 改提示词重新生成 | 一次只改一句 |
| 一段弱 | Edit ▸ Replace Section | 前后各留出过渡；整首变好才提交 |
| 词唱错或发音错 | 先 Edit ▸ Remaster，Variation strength 选 Subtle（官方说它能让人声咬字更清楚，help 8105281）；不行再改歌词后 Replace Section，同词换拼写 | Remaster 不改歌词；只改显示的歌词不会改变唱出来的音频 |
| 前奏或尾奏太长 | Edit ▸ Crop | 结果是一首新歌 |
| 结尾弱或被截断 | 从最后一个强点 Edit ▸ Extend，再 Get Whole Song | 起点按转写定位；只写接下去的词 |
| 歌对了、声音糙 | 先 `sp.py post <歌名> --upgrade`（不花积分）等响对比；不够再 Edit ▸ Remaster，从 Subtle 开始 | Remaster 不改歌词和风格 |
| 想换编曲、保留旋律 | Remix ▸ Cover | Variety Off、Max Mode On；跑偏了不要再叠更多变换去救 |
| 某件乐器的问题 | Get Stems 后在 DAW 里处理 | Split from Mix 和 Advanced Split 的分轨官方称是重新生成的，要对照主版本听 |

这些站内操作目前都由用户点；代操作的范围以 `ego-operator.md` 第 4 节为准。每次修补后听接缝。

## 3.1 三条硬通道工作流
文字管不住的决定走硬通道。每首在 `brief-creative.md` 的“控制通道”一栏选定，写进 `takes.csv` 的 `channel` 列。通道的官方依据和限制见 `suno-capabilities.md`“硬控制通道”。每一步只改一个变量；花积分的步骤按项目预算先确认；Simple 模式的 MIDI 起歌、Cover 上传由用户本人点。

**① 和声锁定**（要锁和弦进行、调式、转调）
1. brief 写和声计划表（`theory/harmony-midi.md`），写成 `harmony-plan.yaml`。
2. `sp.py midi` 生成 .mid 和一条预听 WAV，先自己听和声对不对。
3. 二选一：MIDI 起歌（Simple 模式，Pro / Premier）；或把预听 WAV 上传，走 Advanced 的 Cover，保住 Variety Off、Exclude、Max Mode【补充，待测 E7】。
4. 得到器乐后，用 Add Vocals 加人声（只对上传曲或器乐可用，help 6882817），或 Extend 续写带词的段落。
5. `sp.py audit` 的分窗调和色度对照计划，看照做了多少，写回 brief 和流派模板的 `evidence`。

**② 段落精修**（整首对了，某一段或某一句不对）
1. 先出整曲，按第 2 节选出最好的一条。
2. Song Editor 调段落顺序；要加桥段时按拍数插段（help 6141505）。段落起点按转写定位（`sp.py transcribe`），不看波形。
3. Edit Lyrics 修 flow 不顺的那一句：选区改词，Replace Section 重新生成（help 6141505、3271873）。
4. 每次出两个版本，听接缝再 Commit。

**③ 保旋律换编曲**（旋律最好的那条，编曲不对）
1. 选出旋律最好的 take。
2. 整首换编曲用 Cover（Variety Off、Max Mode On，起步先别改歌词，blog/covers）；只换一件乐器用 Studio 的 Stem Cover（Premier，help 9819905）。
3. 要在 Studio 里继续时，Studio 导出不计入下载额度（官方说法，见 `suno-capabilities.md`），但条款没写明它算不算合规下载：导出由用户本人点，用于试听和内部处理，要发行的歌用官方下载。

## 3.2 带回旗舰精修（只在 wild 路线）
官方路线是在 wild 里找想法，再带回 v6 精修（help 13924481）。步骤：
1. 选出 1 条 wild take，五秒定曲风必须过；写清要保住的那一点（一个声音、一条律动、一个人声性格）。
2. Remaster，模型选当前旗舰（读选择器，目前应是 v6.1），Variation strength 先 Subtle，不够再 Normal（help 8105281）。
3. 还要动编曲时改用 Cover 到 v6（Variety Off、Max Mode On，Style 补齐身份要素）。Cover 是大改，性格可能丢。
4. wild 原版和带回版同响度对听，问用户“要保住的那一点还在不在”（A 在 / B 弱了 / C 没了）。C 就留原版。
5. 之后同 v6 路线：Edit Lyrics → Song Editor 单段重做 → 本地后期层 → Remaster。`takes.csv` 的 `var` 写“带回 v6（Remaster Subtle）”或“带回 v6（Cover）”。
细节和路由规则见 `model-routing.md`。

## 4. 分轨与混音的两个档位
- Tier 1（已实现）：分轨只做平衡类处理。电平、声像、宽带音色、高通、单声道检查。`sp.py finish`。
- Tier 2（2026-12-22 起可用，按需打开）：对分轨做去混响、去刺、重新压缩和空间，或把露馅的乐器层转 MIDI 用采样乐器重演。`sp.py post`、`vocal`、`mix`、`upgrade`、`notes`，见 `post/README.md`；参数还没有盲听校准。来源称鼓、主唱、贝斯的分轨可靠，木吉他、钢琴、弦乐、背景人声是弱项。

## 5. 复盘
每首歌结束，把有效的 Style、Exclude、段落提示和失败的写法追加到流派模板的 `evidence`；同一结论有两条以上一致记录，再把 `status` 改成 `confirmed`。中文发音的结论记进 `pronunciation-zh.md`。

## 来源
- 行业流程：https://online.berklee.edu/takenote/how-music-publishers-pick-hit-songs/ ；https://www.soundonsound.com/techniques/what-references-are-good ；https://www.izotope.com/community/blog/how-to-mix-music ；https://www.soundonsound.com/techniques/vocal-comping
- Suno 官方（2026-11-17 升级补）：https://help.suno.com/en/articles/6882817 ；https://help.suno.com/en/articles/3271873 ；https://help.suno.com/en/articles/9819905 ；https://help.suno.com/en/articles/14594177 ；https://suno.com/blog/covers
- Suno 官方：https://help.suno.com/en/articles/13924481 ；https://help.suno.com/en/articles/2409601 ；https://help.suno.com/en/articles/6141505 ；https://help.suno.com/en/articles/8105281 ；https://help.suno.com/en/articles/2872257 ；https://help.suno.com/en/articles/13925185 ；https://suno.com/blog/stem-separation-updates
- Suno 制作人做法：https://jackrighteous.com/blogs/guides-using-suno-ai-music-creation/how-to-fix-a-bad-suno-song-in-5-minutes-suno-v5-guide ；https://jackrighteous.com/en-us/blogs/guides-using-suno-ai-music-creation/suno-remix-covers-edits-studio ；https://orustech.substack.com/p/suno-ai-pro-level-songs ；https://mixgenie.co/blog/lifting-the-lid-on-mixing-ai-stems ；https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/main/reference/suno/100-expert-tips.md ；https://github.com/RealBombi/suno-songsmith
- 数值映射：https://github.com/zawsstt/suno-prompt-audio-analyzer-skill/blob/main/scripts/compile_prompt.py
