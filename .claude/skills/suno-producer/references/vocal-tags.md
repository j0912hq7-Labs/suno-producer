# 人声描述（Style 的人声句与段落里的人声提示）

## 原则
- 写“谁在唱、怎么唱”：语言与性别、音域、音色、唱法、位置。charismatic、elegant、powerful、defiant 这类性格词和情绪词说的是表演的感觉，不是嗓音，模型会退回该流派的默认歌手【社区】。
- 选 2–3 个主要特征。互相矛盾的人声词（whispered 加 anthemic belt）会把人声弄糊。
- 语言写进人声短语：`Mandarin female mezzo`、`female vocals in Korean + English`。不写语言时默认英语。
- 官方的 Vocal Gender 按钮只是引导；官方示例是在 Style 里写 `blues rock with gritty male vocal` 并同时选 Male。

## 五层词
| 层 | 词 |
|---|---|
| 音域 | soprano, mezzo-soprano, alto, contralto, tenor, baritone, bass, countertenor, low register, high register |
| 音色 | breathy, smoky, gravelly, raspy, husky, airy, glassy, nasal, chesty, velvety, weathered, gritty, silky, throaty, warm, bright, dark, rounded |
| 唱法 | belting, crooning, melismatic runs, legato, staccato, spoken word, whispered, chanting, talk-rap, triplet flow, behind-the-beat phrasing, clear diction, conversational |
| 位置与处理 | close-mic, dry, forward in the mix, in front of the band, double-tracked, plate reverb on held notes, autotuned, vocoded, telephone filter, megaphone, band-pass filtered, delay throws on the last word of a line, ping-pong delay, harmonies panned wide |
| 群体 | layered harmonies, stacked harmonies, gang vocals, mixed group vocals, call-and-response, choir |

官方词汇表里的人声词：falsetto, belt, melisma, vocal run, harmonization, a cappella, call and response, scat, crooning, rapping。

## 两种写法
```text
SHORT       Warm and slightly breathy Mandarin female mezzo vocal, restrained and close-mic in the verses
COORDINATE  smoky alto, low-set tessitura, breathy close-mic phonation, delayed vibrato, soft consonants, behind-the-beat phrasing
```
坐标式从这些维度里取 5–8 个：角色、音域与音区、重量、音色、发声方式、颤音、咬字、乐句位置。普通歌用短写法就够。

## 修法阶梯
| 现象 | 依次试 |
|---|---|
| 人声像流派默认、没有辨识度 | 把情绪词换成音域 + 音色 + 唱法；把音色写进每段标签 `[Chorus - gritty raw belt]`；Exclude 加 `generic polished pop vocal`；仍不行，向用户提出换 v6.1-wild，或用 Voice、Custom Model，由用户决定 |
| 人声太年轻 | 去掉 breathy、whispered、delicate、intimate；写 alto / contralto / baritone 加 smoky、weathered、resonant；Exclude 加 `youthful or breathy vocals`；把流派词从 pop 换成 torch song、vintage soul 这类偏成熟的 |
| 人声被埋 | 写 `lead vocal in front of the band, close-miked and dry`；主歌配器写 sparse；Exclude 加 `pads, backing vocals` |
| 咬字糊 | 写 `clear diction`；缩短歌词行；一段只用一种语言 |
| 想要不完美的人声 | 直接写出来：recording quality、unpolished、rough edges。官方说 v6 默认偏精致 |

## 不稳定的词
来源的测试或经验里评价不一：falsetto（不稳定）、layered harmonies（有时只是把人声叠一遍）、whispered vocals（会拉低整首能量）、intimate（可能只被读成小声）、growling（金属语境外无效）、yodeling（基本出不来）、ethereal（不稳定）。

## Voice 与 Custom Model
- Voice：Settings 加一行 `- Voice: <名字>`；Style 去掉性别和音域；Audio Influence 约 70–85（0–100 的刻度，上游写作 0.70–0.85）；Max Mode On。用 Voice 的歌不能纯器乐（界面提示文案）。v6 上的实际表现未在本机核对。
- Custom Model：去掉通用制作词，保留流派和段落提示。

## 说唱演绎词（2026-11-17，U5）
说唱怎么念写在 Style 或段落标签里，不写进歌词正文：正文只放要念的字，演绎词进了正文会被念出来。全曲都这样念的进 Style 人声句；只有某一段这样念、或和上一段不同的进那一段的标签（一段的提示加独立演绎标签合计不超过 3 项）。细则见 `references/flow/rap-flow.md`。全部是【社区】说法，没有在本账号的 v6 上逐项对照。

| 想要 | 进 Style（全曲） | 进段落标签（这一段） |
|---|---|---|
| 这段是说唱 | 人声句写 `rap vocal`：`gritty Mandarin male baritone rap vocal` | `[Rap Verse]`、`[Verse 2 - rap]` |
| 像说话的说唱 | `talk-rap delivery`、`conversational flow` | `[Verse 1 - talk-rap]` |
| 三连音 flow | `triplet flow`（整首都是时） | `[Verse 2 - triplet flow]` |
| 倍速 | 不写（整首倍速会被读成更快的 BPM） | `[Verse 3 - double-time]` |
| 半唱 | `half-sung melodic rap` | `[Hook - half-sung]`、`[Chorus - sung]` |
| 在拍后、放松 | `laid-back, behind-the-beat flow` | `[Verse 1 - laid-back]` |
| 在拍前、紧 | `urgent, on-top-of-the-beat delivery` | `[Verse 2 - urgent]` |
| 一字一顿、打击感 | `staccato delivery`、`punchy diction` | `[Verse 2 - staccato]` |
| 低沉权威 / 平静单调 | `low monotone delivery` | `[Bridge - low monotone]` |
| 喊 | 不写进 Style（会整首喊） | `[Shout]`、`[Hook - shouted]`；全大写只用一行 |
| 念白 | — | `[Spoken Word]`、`[Intro - spoken]` |
| ad-lib、应答 | `sparse ad-libs` | 歌词括号里只叠关键词，例如每小节最后一个词（括号里的字会被唱出来） |

- 说唱段的唱法变化（念 → 半唱 → 唱）每段只换一项，换在段落边界。
- 不写进任何位置：flow diagram、韵数串、`16 bars`、`[Bars: 16]` 这类计数，它们留在 brief 和 flow 表里。

## v6.1 官方说了什么（2026-12-14）
| 官方原意 | 写卡时怎么用 |
|---|---|
| 人声更清楚，多语言发音更准（没点名哪些语言） | 发音问题先照旧排查，别默认已经好了 |
| 方括号里的提示可以对准某一刻，比以前的模型跟得更好（没给例子，也没给标签表） | 段落里的人声提示值得多写一层，但仍按“合计不超过 3 项”；照没照做用听题核对 |
| 对唱的进出更准 | 每段写清谁唱，如 `[Verse 2 - male]`、`[Chorus - both]` |
| 更长、更细、指向某一处的提示词跟得更紧 | 只在某段出现的唱法写位置词：`falsetto only in the final chorus` |
| v6.1-wild 每次旋律更多变，点名适合粗粝的朋克人声和留白多的实验编曲 | 只在用户点名 wild 时走（`model-routing.md`） |

- 官方没说和声、ad-lib、双轨、Max Mode、滑块有没有变。
- **Suno 没有发布过 v6 或 v6.1 的标签清单**；流传的人声标签表都是 v5.5 及更早整理的，照做率按没验证处理。
- 来源：Suno 官方博客与 release notes（2026-12-14）。

## 华语
- 只写 `Mandarin female vocal` 不够，要补音域和音色，例如 `warm and slightly breathy Mandarin female mezzo vocal`。来源里的写法还有 `tender Mandarin vocal`、`airy Mandarin female vocals`、`clear Mandarin articulation, forward placement`。
- 口音与咬字：`standard Mandarin, crisp diction`。粤语写 `Cantonese`。方言标签（川话、闽南语等）在来源里基本不生效。
- 戏腔只放副歌：标签写 `[Chorus - traditional opera vocal]`，全曲戏腔会变成尖叫【社区，第三方平台手册】。

## 来源
- https://help.suno.com/en/articles/10153473 ；https://help.suno.com/en/articles/9010177
- https://github.com/bitwize-music-studio/claude-ai-music-skills （reference/suno/voice-tags.md、tips-and-tricks.md）
- https://github.com/NuNaught/suno-songwriting-skill
- https://hookgenius.app/learn/suno-style-tags-guide/ ；第三方提示词站 U（未列网址）
- https://reddit.sentinel-team.org/posts/1sh9cyu/snapshots/2026-04-10T16%3A25%3A56.478168Z
- 华语：`style-vocab/mandopop-guofeng.md` 里的来源表
