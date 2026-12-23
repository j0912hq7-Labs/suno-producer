# 歌词框标签目录（v6）

> Suno 没有公布过标签清单。官方出现过的方括号只有 2024 年的 `[female vocals]` 和 `[drum break]`；2026-07 的歌词编辑器更新加了 “Song structure labels”（Verse、Outro）。
> 补充三条官方或准官方的出处：
> - **2026-07-09 发行说明**（歌词编辑器更新）：“Song structure labels：Add labels like "Verse" and "Outro" to organize your lyrics tell Suno how you want the song to flow”。这是官方第一次把段落标签写成功能【官方，suno.com/release-notes】。
> - **旧官方文档**（Suno 早期 Notion 文档 “Using Metatags”）：“Metatags guide prompts but aren’t verbalized themselves”，标签引导生成、本身不会被唱出来；那份文档写于 Bark / Chirp 时代，v6 是否同样成立没有官方新说法【官方，旧】。
> - **无效标签**：`[mix]`、`[Energy: High]`、`[Reverb: 30%]` 这类混音参数和数字旋钮，没有任何平台文档或对照测试表明它们被解析，方括号只放结构和演绎提示，不放测量值和混音设置【社区：SunoForge 的 CORE_02_LYRICS；`[mix]` 一条出自升级设计稿，本地副本里没找到它的原始测试】。见 `ai-defaults.md` P5。
>
> 下面的可靠性来自上游 bitwize、单账号手测记录（gh02t0/suno-studio，多数只测两次，v5.5 时代）和 2026 年的社区报告，互相有出入的地方已标出。第一次依赖某个标签前，用 Variety Off 先出一批验证。

## 写法
- 标签独占一行，放在该段歌词的上一行。行中的标签会被唱出来。
- 段落提示三种写法都能解析到同一个段落头：`[Verse 1 - guitar and voice]`、`[Chorus: breathy, close-mic]`、`[Bridge | Female | Whispered]`。本 skill 统一用连字符。
- 连字符后 1–2 个词，只写这一段与上一段的差别：密度（stripped、full）、音量（quiet、open）、人声（whisper、belt、rap）、情绪（cold、breaking）。一段内的提示加独立演绎标签不超过 3 项，一行最多两种人声模式。
- “有指向的段落头”可以写 2–3 项，按“乐器，含谁退出；人声唱法；能量或变化”排列：`[Verse 1 - breathy close-mic vocal, sub bass only]`、`[Pre-Chorus - drums enter, vocal tightens]`。
- 大小写不敏感。不要写整句、不要自造段落名、不要写数字旋钮。

- 2026-12-22：v6.1 官方称对歌词里的方括号指令遵循得比以前的模型都好，但没给写法。社区的 v6.1 示例用冒号加一句描述，和连字符没有对比测试；本 skill 继续用连字符，要测按 `suno-prompting.md` 第 14 节第 2 条做。下表的可靠性都是 v6.1 之前的记录。

## 目录与可靠性
| 家族 | 标签 | 可靠性 | 备注 |
|---|---|---|---|
| 段落 | `[Verse]` `[Verse 1]` `[Chorus]` `[Pre-Chorus]` | 高 | 每段必有；同名 `[Chorus]` 复用有助于保持旋律；没标签的块按主歌处理 |
| 段落 | `[Bridge]` `[Break]` `[Outro]` `[Hook]` `[Interlude]` | 中 | `[Bridge]` 常被当主歌处理；`[Break]` 约一小节 |
| 段落 | `[Intro]` | 来源不一致 | 上游称不可靠，建议 `[Short Instrumental Intro]` 或 `[Intro - spoken]`；另一份 v5.5 表评为高 |
| 段落 | `[Post-Chorus]` `[Fade In]` | 低 | 测试少 |
| 器乐 | `[Instrumental Break]` `[Guitar Solo]` `[Piano Solo]` `[Drum Break]` `[Melodic Interlude]` | 中到高 | 点名乐器优于 `[Solo]`；标签后空一行，不放占位文字；没有歌词的段落可能拉长或循环上一段 |
| 电子 | `[Build]` `[Drop]` `[Breakdown]` | 中 | 来源不一致：一份 v6 文章称只在电子类流派里成立，放进民谣会被忽略；一套 v6 预告片套件也用了 Build 和 Drop |
| 影视 | `[Theme]` `[Development]` `[Climax]` `[Resolution]` | 中 | 纯器乐的时间线；纯器乐现在要把歌词框留空，只放这些标签的效果未验证（见下方“纯器乐”） |
| 演绎 | `[Whispered]` `[Spoken Word]` `[Shout]` `[Belted]` `[Rap Verse]` | 中 | 放在受影响歌词的上一行；裸 `[Spoken Word]` 有 10 次以上失败记录，Style 里同时写 spoken word 才稳；`[Whisper]` 容易把整首歌带成气声 |
| 结尾 | `[End]` `[Fade Out]` `[Outro - dead stop]` `[Big Finish]` | 高（End、Fade Out） | `[End]` 后可能多出一段器乐：一份手测记录是 70–80% 的歌，另一份称 85–90% 有效。两种说法都要准备 Crop |
| 小节数 | `[CHORUS 8]` `[INTRO 4]` | 近似 | 是目标不是保证；10 小节以上的数字常被忽略 |
| 续写 | `[Continue]` | 中 | Extend 时放在续写歌词最前 |
| 音效 | `[applause]` `[crowd]` `[laughter]` | 低到中 | 只有人声类稳定；雨声、雷声等环境音多半失败，需要时同时写进 Style |

## 括号、大小写、标点
- 括号里的字会被唱成应答或和声层：`带我回家 (带我回家)`、`(ooh)`。少数来源说括号会被当成指示，本 skill 按多数处理：括号只放不超过 3 个词的真歌词。
- 全大写加感叹号接近喊唱，不稳定，只用一行。`...` 是拖音或停顿。`Loooove` 是延长音。行尾的 `[yeah]` 是 ad-lib，每段最多两三个。
- `(x2)` 和 `(repeat)` 不稳定，重复的行要完整写出。

## 对唱与多人声
```text
Style:  Warm and clear Mandarin male baritone and female mezzo duet, dual vocalists trading verses and harmonising the chorus. ...

[Verse 1 - female]
...
[Verse 2 - male]
...
[Chorus - both, layered harmony]
...
[Verse 3 - call and response, male lead]
male line (female answer)
```
- 段落级指定（`[Verse - Male]`、`[Chorus - Female]`）出自一位自称做过近 60 首对唱的用户；逐行的 `[Male]` / `[Female]` 有用户报告一两段后会乱。这位用户自己不在 Style 里写人声，v6 套件则把二重唱写在 Style 里，两种没有对照测试。
- 不要在一首歌中途换主唱性别；必须换时从切换点 Extend。精确对唱很费积分。
- 同一段要求两人同时叠唱，往往得到轮唱。
- Vocal Gender 不选；Style 里不写“不要男声”这类否定。

## 纯器乐
界面没有 Instrumental 开关（2026-11-12 本机核对，Advanced 模式）。歌词框的占位文字写着 `Leave this empty for an instrumental`：歌词框留空就是纯器乐。
```text
Settings:  Instrumental: On   （输入卡里的记号，表示歌词框留空；界面上没有这个开关）
Style:     Instrumental only. <流派与律动、乐器、情绪、制作四句，不写人声句；段落走向写进情绪句>
Exclude:   vocals, singing
Lyrics:    （留空）
```
歌词框里任何像歌词的文字都会被唱。只放段落标签（`[Intro - sparse]`、`[Theme - full]`、`[Outro]`、`[End]` 这类）不放歌词时，会不会被当成有词、会不会出人声，在 v6 上未验证；生成出来结构不对时，才把标签当作单变量试一次。用 Voice 的歌不能纯器乐（界面提示文案）。要无词合唱时 Exclude 写 `sung lyrics`，不写 `vocals`。

## 歌词体量（经验值，来源之间有出入）
- 英文 200–350 词，说唱到 500 词；每段 4–8 行，超过 8 行容易赶拍。
- 中文超过 14 字考虑拆行；每行 6–10 字是中文教程的经验值，说唱可以更长，都未测。
- 首个副歌不晚于 0:45。7:30 之后歌曲容易散。

## 按用途的段落模板（2026-12-22，社区模板改写；小节数是目标，不保证）
| 用途 | 段落顺序 | 备注 |
|---|---|---|
| 女团、男团主打曲 | Intro 4–8 → Verse 1 → Pre-Chorus 8 → Chorus 16 → Verse 2 → Pre-Chorus 8 → Chorus 16 → Dance Break 16 → Bridge 8 → Final Chorus 16 → Outro 4 | 末副歌升调写了多半听不到，靠加和声层和音区拉开 |
| 短 edit（健身、车载） | Intro 4 → Drop 16 → Break 4 → Drop 16 → Outro 4 | 140 BPM 约 75 秒；来源写 30 秒，是算错了 |
| 舞蹈挑战循环 | 器乐 hook 4 → 人声 hook 8 → 变奏 8 → Breakdown 4 → Build 4 → 回到第 1 小节 | 135 BPM 约 50 秒；要 30 秒以内就砍掉变奏 |
| DJ 工具 | 前奏 32，每 8 小节加一层 → 主体 → 干净的尾奏 8–16 | 前后奏给接歌用 |
| 短视频首发 | 第一句就是 hook，前奏不超过 2 小节 | 社区说法：前 3–8 秒出 hook |

## 来源
- 用途模板：https://github.com/naqashmunir21/awesome-suno-prompts （CC0，2026-10-19，小节换算成秒数时原文有错，已重算）
- https://github.com/bitwize-music-studio/claude-ai-music-skills （reference/suno/structure-tags.md、voice-tags.md、instrumental-tags.md、100-expert-tips.md）
- https://raw.githubusercontent.com/gh02t0/suno-studio/main/src/lib/lint.ts
- https://github.com/mttkllr/suno-field-guide
- https://hookgenius.app/learn/suno-v6-guide/ ；https://roo.beehiiv.com/p/suno-commands ；https://www.blakecrosley.com/guides/suno
- https://github.com/RealBombi/suno-songsmith ；https://github.com/NuNaught/suno-songwriting-skill
- 对唱：https://reddit.sentinel-team.org/posts/1so8m5n/snapshots/2026-04-18T02%3A00%3A04.501591Z （提问帖下的一条评论）；对唱和预告片套件 https://github.com/MeriaApp/suno-prompt-guide/blob/main/data/kits.json
- 官方发布说明：https://suno.com/release-notes （2026-07-09 Song structure labels）
- 旧官方文档：https://suno-ai.notion.site/Using-Metatags-34944efe09ec41d693e314f13af44695 （）
- 无效标签：https://github.com/sanic732/SunoForge （plugin/skills/sunoforge/references/CORE_02_LYRICS.md）
