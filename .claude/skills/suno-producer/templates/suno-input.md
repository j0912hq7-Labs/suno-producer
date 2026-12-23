# {{SONG}} — Suno 输入

<!-- 每个 ## 小节的正文就是要粘贴进 Suno 对应输入框的内容；HTML 注释会被脚本忽略。
     预检: sp.py check-input <本文件>   规则与依据: references/suno-prompting.md -->

<!-- brief 摘要（2026-11-17 升级；不会被粘进 Suno）：从 02_brief/brief-creative.md 的「3 设计区」抄
     控制通道: 文字 | MIDI | Cover | Song Editor | Studio
     曲风身份: references/creative/genre-identity/<曲风>.md
     音步: 主歌 ___ / 副歌 ___ / 桥段打破 ___
     四角色: 铺底 ___ / 律动 ___ / 抬副歌 ___ / 应答 ___
     题眼与动机: ___（承担动机的乐器 = 签名）
     和声疏密: ___（级数、调式只写在 brief，不进粘贴正文） -->

## Settings
- Model: v6.1   <!-- 默认 v6.1（最新非 mini 旗舰，生成前读选择器记实际名称）。v6.1-wild 只在用户明确要求时写，并在 brief 的 user_requests 抄原话；见 references/model-routing.md -->
- Variety: Off
- Max Mode: On
- Instrumental: Off   <!-- 界面没有这个开关（2026-11-12 核对）。On 表示纯器乐：歌词框留空，本卡 Lyrics 小节正文也留空 -->
- Vocal Gender:   <!-- 与 Style 第一句一致；对唱、用 Voice 或 Custom Model 时留空 -->
- Voice:   <!-- 用 Suno Voice 时写它的名字；不用就留空 -->
- Weirdness: 50
- Style Influence: 50   <!-- 首轮默认。第二轮起按 style-vocab/_common.md 的流派区间只动一个滑块 -->
- Duration: Auto
- Target length: 3:30
- Mode: Advanced
- Personalize: Off   <!-- My Taste / Personalize：生成前回读，必须 Off，不点魔杖（ego-operator.md） -->

## Title
{{SONG}}

## Style
<!-- 五句必写，另有两句可选；8–12 个短语（逗号或句号隔开的一段算一个），约 250–600 字符。形容词并进短语，不单占逗号位：
     人声句: 音色×2 + 语言 + 性别 + 音域 + vocal, 唱法或位置（约 14 个词，不超过 19 个）
     流派与律动句: 主流派 + 子流派或年代 at 数字 BPM with 节拍型和能量词（流派词不超过 3 个）
     乐器句: 带形容词的乐器 2–4 件, 谁在哪里进或密度
     情绪句: 情绪词×2 with 一句动态走向
     制作句: 年代或器材 production in 空间 with 人声位置 and 宽度
     用途与画面（可选）
     不写: 艺人名、否定句、方括号、多套 BPM；曲式放在歌词标签里。词库: references/style-vocab/ -->

## Exclude
<!-- 2–4 个裸词（autotune, gang vocals, EDM drop ...），对照 references/exclude-catalog.md。
     确实不需要排除时正文留空，并在本节另加一行只写「exclude: none」的 HTML 注释，表示已经考虑过。 -->

## Lyrics
<!-- 预填只有段落名（2026-11-17 去掉了 quiet/rising/biggest 这类固定走向）。按 brief 设计区填：每段一个标签，连字符后写 1–2 个提示，只写这一段唯一的变化（进出、音步、唱法），一段不超过 3 项。
     段落顺序按这首的曲式改（form-catalog.md），不必照预填。
     副歌每遍逐字相同；括号里的字会被唱成应答层；器乐段只写标签并点名乐器。目录: references/structure-tags.md -->
[Intro]

[Verse 1]

[Pre-Chorus]

[Chorus]

[Verse 2]

[Pre-Chorus]

[Chorus]

[Bridge]

[Chorus]

[Outro]
[End]
