# 人声坐标与原型（发散层 C7）
> 只在发散层总开关 `divergence` 和 `vocal_archetypes` 都 on 时读；任一项 off，本文件不适用。
> 用途：用 8 维坐标、18 个虚构人声原型和“一次只换一条轴”的迭代，让人声句不再总是“温暖的男声”。

`status: assumption`：这里的取值、原型、近邻、失败模式和“可听度”顺序，都没有在本账号的 v6 上验证过。某个原型第一次用时按 `producer-playbook.md` 出一批，结论写进第 5 节。

## 0. 先读：和工艺层的关系
- **写法不变。** 人声句是 Style 的第一句，约 14 个词，最多 19 个；写音域 + 音色 + 唱法，语言（Mandarin / Korean）写进人声短语；不写艺人名、否定词、评价词、方括号、冒号标签（`suno-prompting.md` 第 0、2 节，PROMPT-SOP 铁律五）。写完照跑 `check-input`。`vocal-tags.md` 不改，两边说法不同时以它为准。
- **用在哪。** 首轮定方案时选一个原型，或者按第 1 节的坐标自己拼一句；迭代时按第 3 节一次只换一条轴。`tiers` 开着时只有 B 档卡用本文件，A 档照 `vocal-tags.md` 写。
- **指定优先。** 用户指定了性别、音色、唱法，或者给了参考音频（按 `producer-playbook.md` 转成描述词），先照指定写，原型只补没指定的轴。调用方（别的 skill）锁了人声时照调用方。
- **避开最近用过的。** 账本每行的 `vocal` 字段记着人声句（`sp.py ledger show --json --last 8` 能看到；普通的 `show` 不显示它，`compare` 现在也不比人声）。选之前看最近 8 首，不重复同一个“声部 × 音色”。最近多是男声时，先从女声和对唱里选。
- **人声句只写 3–6 条坐标。** 没写进句子的坐标是这个原型的默认听感，试听时拿来对照。要强调时写进段落标签，只写和上一段的差别，如 `[Chorus - open-throat]`、`[Bridge - head voice]`，一段的提示合计不超过 3 项。互相矛盾的两种唱法（气声和大唱）拆到不同段落。
- **Vocal Gender。** 独唱和人声句一致；对唱不选，每段标签写谁唱：`[Verse 2 - male]`、`[Chorus - both]`。
- **用 Voice（本人声音）。** 人声句去掉性别和音域，Vocal Gender 不选；音色交给那个声音，只在发声、换声、颤音、装饰、气息、拍感、投射里换轴；Audio Influence 约 70–85，Max Mode On，不能做纯器乐。纯器乐不用本文件。
- **试听。** Claude 听不到音频。各原型的“听点”按 SOP 第 3 节改成 A/B/C 选择题交给用户。

## 1. 坐标取值表（8 维）
每个值都是能直接写进人声句的英文短语。来源：**78** = 上游 NuNaught 包；**S22** = 歌手提示词里 3 条以上记录都出现的通用词（条数见第 7 节）；**VT** = `vocal-tags.md` 已有。每张表下面列出 `vocal-tags.md` 已有、照样能用的词。

### 1.1 音色（声音的颜色）
| 取值 | 解释 | 来源 |
|---|---|---|
| `copper` | 暖里带亮，有一点铜管似的边，能从乐队里透出来 | 78 |
| `reedy` | 细而集中，带簧片似的嗡声；比 nasal 少一点“捏着” | 78 |
| `honeyed` | 甜、厚、元音圆，灵歌和 R&B 常见的那种暖 | 78 |
| `woody` | 干、暖、发木，像原声吉他的琴箱，不发亮 | 78 |
| `matte` | 哑光：没有光泽和水分，听着冷静 | 78 |
| `steel` | 硬、窄、集中，穿透力强，压得住大编制 | 78 |
| `dusky` | 暗而柔，像傍晚的光；比 smoky 少颗粒 | 78 |
| `ringing` | 长音带铃一样的余韵，亮而传得远 | 78 |
| `grainy` | 表面有细颗粒；比 gritty 轻，还不到沙哑 | 78 |
| `mellow` | 圆、软、高频收着，不刺耳（≈ 醇厚、温润） | S22 |
| `thick` | 密、厚、中低频多，声音“占地方”（≈ 浑厚） | S22 |
| `resonant` | 共鸣足、余音长，胸腔或头腔在响 | S22 |

已有：warm、bright、dark、breathy、smoky、husky、raspy、gravelly、gritty、airy、glassy、velvety、silky、nasal、chesty、throaty、weathered、rounded。

### 1.2 发声（怎么起音、怎么出声）
| 取值 | 解释 | 来源 |
|---|---|---|
| `breath-veiled` | 实声外面罩一层气，字仍清楚；比 breathy 气少、芯多 | 78 |
| `clean` | 声带闭合干净，没有气声和沙，音准和字最清楚 | 78 |
| `pressed` | 声门压紧：紧、亮、急，过头会刺耳 | 78 |
| `speech-like` | 接近说话的发声，音高起伏小，但仍然在唱 | 78 |
| `creaky` | 句头句尾带一点气泡音（vocal fry），近而冷 | 78 |
| `aspirate onset` | 先出一点气再出声的软起音 | 78 |
| `glottal onset` | 硬起音，字头有一下“顶”，节奏点清楚 | 78 |
| `controlled rasp` | 沙哑只在表面，里面的实声是清的 | 78 |
| `raw` | 不修饰、带毛边，听着没有精修过 | S22 |
| `screamed` | 撕裂的喊唱；金属、后硬核以外容易失控 | S22 |

已有：whispered（会拉低整首能量）、spoken word；breathy 在 vocal-tags 里列在音色层。

### 1.3 换声（真声、混声、头声、假声怎么用）
| 取值 | 解释 | 来源 |
|---|---|---|
| `chest-dominant` | 以真声为主，扎实、贴近说话 | 78 |
| `mix-voice centered` | 以混声为主，往上走也不换颜色 | 78 |
| `head voice` | 以头声为主，轻、高、飘 | 78 |
| `falsetto-forward` | 把假声当招牌，hook 或句尾翻上去 | 78 |
| `break-embracing` | 真假声交界的“破”留着当表情 | 78 |
| `seamless register shifts` | 换声无缝，高低是一个颜色 | 78 |
| `chesty mix belt` | 带胸声的混声大唱，有力但不是喊 | 78 |
| `passaggio-exposed` | 让换声区的不稳露出来，听着脆弱 | 78 |
| `soaring upper register` | 高音区的长音往上扬、撑得住（≈ 高亢） | S22 |

已有：belting、falsetto（vocal-tags 记为不稳定）。预检的音域词表认得 head voice、chest voice、falsetto。

### 1.4 颤音（长音上的音高波动）
| 取值 | 解释 | 来源 |
|---|---|---|
| `straight-tone` | 长音几乎不抖，直而干净，现代或像合唱 | 78 |
| `delayed vibrato` | 先直后抖，长音后半才开颤 | 78 |
| `narrow fast vibrato` | 幅度小、速度快，细碎发亮 | 78 |
| `wide slow vibrato` | 幅度大、速度慢，复古、戏剧化 | 78 |
| `tremolo-like flutter` | 快速抖动，有老派或紧张感；容易被听成不稳 | 78 |
| `phrase-end vibrato` | 句中直，只在句尾开颤 | 78 |
| `minimal vibrato` | 很少颤，但不刻意拉直 | 78 |

已有：vocal-tags 只在坐标式示例里写过 delayed vibrato。

### 1.5 装饰（音高上的小动作）
| 取值 | 解释 | 来源 |
|---|---|---|
| `unadorned` | 一字一音，不加装饰 | 78 |
| `scoops` | 从下往上滑进目标音 | 78 |
| `late-phrase scoops` | 只在句尾往上勾一下 | 78 |
| `slides` | 音和音之间连着滑过去 | 78 |
| `vocal runs` | 一个字上快速走好几个音（≈ 转音），要控制密度 | S22 |
| `quick turns` | 绕着主音上下快速转一圈的小装饰 | 78 |
| `cry-like breaks` | 带哭腔的断裂或下坠 | 78 |
| `sighing falls` | 句尾像叹气一样往下落 | 78 |
| `blues bends` | 蓝调式的音高弯曲，带略低的音 | 78 |
| `fall-offs` | 句尾音高往下一甩就收，不拖 | 78 |

已有：melismatic runs（官方词表有 melisma、vocal run）。

### 1.6 气息（句子多长、换气听不听得见）
| 取值 | 解释 | 来源 |
|---|---|---|
| `long breath arcs` | 一口气唱很长的句子，线条连贯 | 78 |
| `short phrase bursts` | 短句一口一口往外送，急 | 78 |
| `audible breaths` | 换气声留在录音里，近、真实 | 78 |
| `hidden breaths` | 换气藏起来，线条无缝，像精修过 | 78 |
| `sustained notes` | 句尾长音撑满 | 78 |
| `clipped endings` | 句尾收得短、利落 | 78 |
| `swells on held notes` | 同一个长音先弱、再强、再收（messa di voce） | 78 |
| `gasping urgency` | 喘一样的急促，恐惧或渴望；容易过火 | 78 |

已有：没有，这是新的一维。

### 1.7 拍感（人声和拍子的关系）
| 取值 | 解释 | 来源 |
|---|---|---|
| `on the grid` | 卡在拍点上，直、整齐 | 78 |
| `backphrased` | 句头故意晚进，句中追回来，老练 | 78 |
| `behind-the-beat` | 整体略拖在拍子后面，松 | VT |
| `ahead-of-the-beat` | 抢在拍子前面，急、推着走 | 78 |
| `laid-back` | 松弛、不着急（≈ 慵懒）；歌手资料里最常见，单用接近默认 | S22 |
| `syncopated` | 重音落在反拍和切分上 | 78 |
| `swung` | 三连音式的摇摆 | 78 |
| `rubato` | 速度自由伸缩，像散板 | 78 |
| `floating over the beat` | 和拍子若即若离，飘在上面 | 78 |
| `chant pulse` | 用固定的节奏小单元反复念唱 | 78 |

已有：triplet flow、talk-rap。

### 1.8 投射（唱给多远的人听）
| 取值 | 解释 | 来源 |
|---|---|---|
| `close-mic` | 嘴贴话筒，近、干 | VT·78 |
| `soft-sung` | 轻声唱，音量小但实声在，不是气声耳语 | S22 |
| `conversational` | 像对着一个人说话的距离；本机最常用，慎用 | VT·78 |
| `chamber` | 小房间里的精致唱法，不推音量 | 78 |
| `open-throat` | 喉咙打开的大声唱，饱满不挤 | 78 |
| `theatrical` | 舞台式，字清楚、动作大 | 78 |
| `stadium` | 体育场尺度，宽、大，适合齐唱 | 78·S22 |
| `choral blend` | 收着个性，融进合唱 | 78 |
| `storytelling` | 先把故事讲清，字比音色要紧（≈ 叙事）；同样常见，单用接近默认 | S22 |

已有：dry、forward in the mix、in front of the band（位置与处理层）。

### 1.9 附：年代与录音（S22；不算坐标轴，写进制作句）
| 写法 | 解释 |
|---|---|
| `tape-saturated vocal` | 人声过磁带后的饱和：暖、略压缩 |
| `analog tape grain` | 模拟磁带的细颗粒底噪 |
| `lo-fi tape` | 低保真磁带感，高频收窄 |
| `70s / 80s / 90s analog` | 写具体年代，比 vintage、retro 准 |
| `soft vocal reverb` | 人声上一层轻混响，不糊字 |
| `raw room recording` | 在房间里直接录的原始感，不精修 |

## 2. 人声原型（18 个，9 族）
- 9 族，每族两个，族内**只差一条轴**（族名后标出），两个互为近邻：把人声句里那条轴的词换掉，就从一个变成另一个。9 族把 8 条轴和“声部”各演示一遍。
- 族与族之间至少差 3 条轴（只有 D、F 两族这么近），多数差 7–8 条，所以跨族换原型是换方案，不是迭代。
- 女声独唱 7 个、男声独唱 7 个、对唱 4 个；人声句里 8 个用 Korean、10 个用 Mandarin，换语言只改这一个词，其余不动。
- 全部是虚构的坐标组合，不对应任何一位真人，也不是从歌手资料里的某一条改写的。
- 失败模式是推测：来自上游原型卡的失败模式、`vocal-tags.md` 的不稳定词和 `suno-prompting.md` 第 5 节，没在本账号上听过。
- Exclude 候选是裸词，逐首挑，和这首的流派默认合并后删到 4 项以内。† = `exclude-catalog.md` 里没有的词，没测过。

### 2.1 坐标总览
粗体 = 写进了人声句；其余是这个原型的默认听感。对唱的“甲 / 乙”按人声句里的先后。

| # | 名字 | 声部 | 语言 | 音色 | 发声 | 换声 | 颤音 | 装饰 | 气息 | 拍感 | 投射 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 | 木色贴麦女低音 | female alto | Korean | **woody** | **clean** | chest-dominant | **straight-tone** | **unadorned** | **long breath arcs** | on the grid | **close-mic** |
| A2 | 木色开嗓女低音 | female alto | Korean | **woody** | **clean** | chest-dominant | **straight-tone** | **unadorned** | **long breath arcs** | on the grid | **open-throat** |
| B1 | 气纱头声女高音 | female soprano | Mandarin | **glassy** | **breath-veiled** | **head voice** | minimal vibrato | **slides** | hidden breaths | **floating over the beat** | soft-sung |
| B2 | 清亮头声女高音 | female soprano | Mandarin | **glassy** | **clean** | **head voice** | minimal vibrato | **slides** | hidden breaths | **floating over the beat** | soft-sung |
| C1 | 铜色迟颤女中音 | female mezzo | Korean | **copper** | **pressed** | **chesty mix belt** | **delayed vibrato** | late-phrase scoops | **sustained notes** | on the grid | open-throat |
| C2 | 铜色直音女中音 | female mezzo | Korean | **copper** | **pressed** | **chesty mix belt** | **straight-tone** | late-phrase scoops | **sustained notes** | on the grid | open-throat |
| D1 | 哑光念唱女低音 | female alto | Mandarin | **matte** | **speech-like** | chest-dominant | minimal vibrato | fall-offs | **clipped endings** | **on the grid** | **close-mic** |
| D2 | 哑光念唱男中音 | male baritone | Mandarin | **matte** | **speech-like** | chest-dominant | minimal vibrato | fall-offs | **clipped endings** | **on the grid** | **close-mic** |
| E1 | 簧色假声男高音 | male tenor | Korean | **reedy** | **breath-veiled** | **falsetto-forward** | narrow fast vibrato | **slides** | **short phrase bursts** | **syncopated** | soft-sung |
| E2 | 簧色混声男高音 | male tenor | Korean | **reedy** | **breath-veiled** | **mix-voice centered** | narrow fast vibrato | **slides** | **short phrase bursts** | **syncopated** | soft-sung |
| F1 | 颗粒后拍男中音 | male baritone | Mandarin | **grainy** | **controlled rasp** | chest-dominant | minimal vibrato | fall-offs | **clipped endings** | **backphrased** | **close-mic** |
| F2 | 颗粒抢拍男中音 | male baritone | Mandarin | **grainy** | **controlled rasp** | chest-dominant | minimal vibrato | fall-offs | **clipped endings** | **ahead-of-the-beat** | **close-mic** |
| G1 | 共鸣长线低男中音 | male bass-baritone | Mandarin | **resonant** | **clean** | chest-dominant | delayed vibrato | **slides** | **long breath arcs** | **chant pulse** | **open-throat** |
| G2 | 共鸣号子低男中音 | male bass-baritone | Mandarin | **resonant** | **clean** | chest-dominant | delayed vibrato | **slides** | **short phrase bursts** | **chant pulse** | **open-throat** |
| H1 | 蜜色转音对唱 | female mezzo + male tenor | Mandarin | **honeyed / mellow** | aspirate onset | mix-voice centered | narrow fast vibrato | **vocal runs** | hidden breaths | **behind-the-beat** | close-mic |
| H2 | 蜜色素唱对唱 | female mezzo + male tenor | Mandarin | **honeyed / mellow** | aspirate onset | mix-voice centered | narrow fast vibrato | **unadorned** | hidden breaths | **behind-the-beat** | close-mic |
| I1 | 暗色摇摆对唱 | male baritone + female soprano | Korean | **dusky / glassy** | clean | chest-dominant / head voice | delayed vibrato | **sighing falls** | audible breaths | **swung** | chamber |
| I2 | 颗粒摇摆对唱 | male baritone + female soprano | Korean | **grainy / glassy** | clean | chest-dominant / head voice | delayed vibrato | **sighing falls** | audible breaths | **swung** | chamber |

### 2.2 原型卡

#### A 族　木色女低音｜只差【投射】｜`status: assumption`
female alto · Vocal Gender 选 Female · 句子用 Korean

| | A1 木色贴麦女低音 | A2 木色开嗓女低音 |
|---|---|---|
| 投射 | close-mic | open-throat |
| 人声句 | `Woody Korean female alto vocal, clean straight-tone lines on long breath arcs, close-mic and unadorned.`（15 词） | `Woody Korean female alto vocal, clean straight-tone lines on long breath arcs, open-throat and unadorned.`（15 词） |
| 适合 | 原声民谣、室内民谣、钢琴叙事 | 民谣摇滚、齐唱式的民谣副歌、原型主题（生存、尊严）的大副歌 |
| 强项 | 字清楚，低音区有分量又不腻；贴得住指弹吉他和大提琴 | 不靠高音也能把副歌撑开；直着唱，有站着唱的分量 |
| 失败模式 | 被拉回“温柔女声”：自动加气声、颤音和上扬的尾音；副歌打不开，整首偏平 | open-throat 被读成流行抒情的高音大唱，或者变成喊；直音保不住 |
| Exclude 候选 | `youthful or breathy vocals, layered vocals, autotune` | `generic polished pop vocal, gang vocals, autotune` |
| 近邻 | A2：投射 close-mic → open-throat | A1：投射 open-throat → close-mic |
| 听点 | 长音是直的还是在抖？主歌每个字都听得清吗？ | 副歌是“更满”还是“更高更尖”？音色还是木的，还是变亮了？ |

#### B 族　头声女高音｜只差【发声】｜`status: assumption`
female soprano · Female · Mandarin

| | B1 气纱头声女高音 | B2 清亮头声女高音 |
|---|---|---|
| 发声 | breath-veiled | clean |
| 人声句 | `Glassy Mandarin female soprano vocal, breath-veiled head voice with gentle slides, floating over the beat.`（15 词） | `Glassy Mandarin female soprano vocal, clean head voice with gentle slides, floating over the beat.`（15 词） |
| 适合 | 梦幻流行、氛围流行、古风抒情的主歌 | 室内流行、古风副歌、影视插曲 |
| 强项 | 高而不尖，和 pad、混响融在一起；留白多的编曲最合适 | 音准和字最清楚，长音干净，能接在合唱前面独唱 |
| 失败模式 | 唱成少女感的甜嗓，气太多听不清字（vocal-tags：气声会让人声变年轻）；Suno 可能自己加大混响 | 变成美声或音乐剧腔（颤音变宽），或者冷得像练声；head voice 被唱成尖的假声 |
| Exclude 候选 | `belting, choir, autotune`（这个原型要气声，不排 breathy） | `operatic vocals†, choir, autotune` |
| 近邻 | B2：发声 breath-veiled → clean | B1：发声 clean → breath-veiled |
| 听点 | 字听得清吗？高音是轻飘的还是尖的？ | 长音是干净的，还是带着宽颤音像美声？ |

#### C 族　铜色女中音｜只差【颤音】｜`status: assumption`
female mezzo · Female · Korean

| | C1 铜色迟颤女中音 | C2 铜色直音女中音 |
|---|---|---|
| 颤音 | delayed vibrato | straight-tone |
| 人声句 | `Copper Korean female mezzo vocal, chesty mix belt, delayed vibrato on sustained notes, pressed at peaks.`（16 词） | `Copper Korean female mezzo vocal, chesty mix belt, straight-tone on sustained notes, pressed at peaks.`（15 词） |
| 适合 | 韩式抒情、华语大抒情 | 另类摇滚、流行摇滚的副歌 |
| 强项 | 副歌压得住乐队和弦乐；颤音晚出，主歌不油 | 现代、硬、直接，长音像吉他一样直着顶出去 |
| 失败模式 | 主歌也在大唱；颤音又宽又早，成了老派抒情；铜色被磨成通用的明亮流行女声 | straight-tone 被忽略，照样加颤音；pressed 过头变尖；v6 在摇滚里人声容易漂向通用音色（suno-prompting 第 5 节） |
| Exclude 候选 | `generic polished pop vocal, autotune, gang vocals` | `generic polished pop vocal, autotune, wide vibrato†` |
| 近邻 | C2：颤音 delayed vibrato → straight-tone | C1：颤音 straight-tone → delayed vibrato |
| 听点 | 颤音是长音后半才出来，还是一开口就抖？主歌收住了吗？ | 长音是直的吗？高音是“开”还是“挤”？ |

主歌收、副歌放写进情绪句和段落标签，不堆在人声句里。

#### D 族　哑光念唱｜只差【声部】｜`status: assumption`
Mandarin。D2 和模板 `mandarin-deadpan-minimal-trap` 的人声相近（那里是 husky、talk-rap）；这一族的用处主要在 D1：同一套坐标换成女声。deadpan 是那个模板用过的词，不是坐标值。

| | D1 哑光念唱女低音 | D2 哑光念唱男中音 |
|---|---|---|
| 声部 | female alto（Vocal Gender 选 Female） | male baritone（选 Male） |
| 人声句 | `Matte Mandarin female alto vocal, speech-like deadpan delivery on the grid, clipped endings, dry close-mic.`（15 词） | `Matte Mandarin male baritone vocal, speech-like deadpan delivery on the grid, clipped endings, dry close-mic.`（15 词） |
| 适合 | 极简 trap、电子流行、后朋克式念唱、冷幽默 | 同左 |
| 强项 | 冷，字清楚，和 808、合成器之间留出距离；适合说反话 | 同左；低音区的念唱更压得住低频 |
| 失败模式 | 变成说唱 flow，或者被拉回旋律化的流行女声；可能被换成男声 | 变成 talk-rap；speech-like 被读成完全没有音高的念白 |
| Exclude 候选 | `male vocals, belting, choir`（要念唱不要说唱时加 `rap`） | `female vocals, belting, choir`（同左） |
| 近邻 | D2：声部换成 male baritone（Vocal Gender、Exclude 的性别词一起换） | D1：声部换成 female alto；跨族最近的是 F1，差三条：音色 matte → grainy、发声 speech-like → controlled rasp、拍感 on the grid → backphrased |
| 听点 | 是念唱（有一点音高）还是说唱？有没有被换成男声？ | 是念唱还是说唱 flow？句尾是不是干脆收掉？ |

#### E 族　簧色男高音｜只差【换声】｜`status: assumption`
male tenor · Male · Korean

| | E1 簧色假声男高音 | E2 簧色混声男高音 |
|---|---|---|
| 换声 | falsetto-forward | mix-voice centered |
| 人声句 | `Reedy Korean male tenor vocal, falsetto-forward with a breath-veiled tone, syncopated short phrases and quick slides.`（16 词） | `Reedy Korean male tenor vocal, mix-voice centered with a breath-veiled tone, syncopated short phrases and quick slides.`（17 词） |
| 适合 | 韩式 R&B、卧室流行、独立流行 | 中速流行、城市流行、偶像流行里的抒情曲 |
| 强项 | hook 落在高处，有记忆点；切分让主歌有律动 | 稳，副歌往上走不换色，比 E1 扛得住大副歌 |
| 失败模式 | 假声变细变尖，或者整首都在假声；Suno 自动叠和声、加 autotune；falsetto 这个词本身不稳定（vocal-tags），不灵时仍在换声轴上改成 `head voice` | 退回最普通的流行男高音（混声本来就是默认）；reedy 被磨平 |
| Exclude 候选 | `autotune, belting, layered vocals` | `generic polished pop vocal, autotune, layered vocals` |
| 近邻 | E2：换声 falsetto-forward → mix-voice centered | E1：换声 mix-voice centered → falsetto-forward |
| 听点 | 假声是落在 hook 上，还是满篇都是？ | 高音是混声顶上去，还是翻成了假声？音色还细而集中吗？ |

#### F 族　颗粒男中音｜只差【拍感】｜`status: assumption`
male baritone · Male · Mandarin

| | F1 颗粒后拍男中音 | F2 颗粒抢拍男中音 |
|---|---|---|
| 拍感 | backphrased | ahead-of-the-beat |
| 人声句 | `Grainy Mandarin male baritone vocal, controlled rasp, backphrased lines with clipped endings, dry close-mic.`（14 词） | `Grainy Mandarin male baritone vocal, controlled rasp, ahead-of-the-beat lines with clipped endings, dry close-mic.`（14 词） |
| 适合 | lo-fi 灵魂、独立 R&B、慢 hip-hop 里的唱段 | 车库摇滚、后朋克、快节奏的民谣摇滚 |
| 强项 | 松而不懒，句头晚进有老练感；沙在表面，字还清楚 | 推着乐队往前走，急；字一个一个砸出来 |
| 失败模式 | rasp 失控成失真；晚进被唱成拖拍；被拉回“温暖男声” | 抢拍被纠正成正拍；变成朋克式的喊 |
| Exclude 候选 | `distorted vocals, autotune, gang vocals` | `distorted vocals, gang vocals, autotune` |
| 近邻 | F2：拍感 backphrased → ahead-of-the-beat；跨族最近的是 D2（差音色、发声、拍感三条） | F1：拍感 ahead-of-the-beat → backphrased |
| 听点 | 每句都晚一点进，但没有乱拍吧？沙哑盖住字了吗？ | 句子是不是比鼓点早一点进？有没有变成喊？ |

#### G 族　共鸣低男中音｜只差【气息】｜`status: assumption`
male bass-baritone · Male · Mandarin

| | G1 共鸣长线低男中音 | G2 共鸣号子低男中音 |
|---|---|---|
| 气息 | long breath arcs | short phrase bursts |
| 人声句 | `Resonant Mandarin male bass-baritone vocal, clean open-throat chant on long breath arcs with slow slides.`（15 词） | `Resonant Mandarin male bass-baritone vocal, clean open-throat chant in short phrase bursts with slow slides.`（15 词） |
| 适合 | 庄严抒情、生死与母亲这类原型主题、仪式感的民族融合、片尾曲 | 号子式的民族融合、战歌、神调感的副歌 |
| 强项 | 低音有共鸣，长句一口气撑住，庄重而不苦情 | 句短有冲击，适合应答和齐唱 |
| 失败模式 | 变成美声男低音；被升成男中高音的流行抒情（低音区不稳）；吟诵被唱成念白或说唱 | 变成吼或说唱；Suno 自动加群喊 |
| Exclude 候选 | `rap, autotune, operatic vocals†` | `rap, gang vocals, autotune`（要群体应答时删掉 gang vocals） |
| 近邻 | G2：气息 long breath arcs → short phrase bursts | G1：气息 short phrase bursts → long breath arcs |
| 听点 | 低音稳吗、浑不浑？长句中间断气了吗？ | 每句是不是短而有力、句尾干净？ |

#### H 族　蜜色对唱｜只差【装饰】｜`status: assumption`
female mezzo + male tenor · Vocal Gender 不选 · Mandarin · 标签 `[Verse 1 - female]`、`[Verse 2 - male]`、`[Chorus - both]`

| | H1 蜜色转音对唱 | H2 蜜色素唱对唱 |
|---|---|---|
| 装饰 | vocal runs | unadorned |
| 人声句 | `Honeyed female mezzo and mellow male tenor Mandarin duet, trading verses with vocal runs, behind the beat.`（17 词） | `Honeyed female mezzo and mellow male tenor Mandarin duet, trading verses in unadorned lines, behind the beat.`（17 词） |
| 适合 | 华语 R&B 对唱、慢 jam、都市情歌 | 城市民谣对唱、独立流行对唱 |
| 强项 | 两个人都有转音，副歌交织像对话 | 字清楚，两个人像在说同一件事；比 H1 干净 |
| 失败模式 | 每个字都绕，盖住歌词；两个声部糊成一个人，或者只出一个性别；段落标签的分工没照做 | 两个人都变平，像念；被拉回“温暖男声 + 温柔女声”的默认对唱 |
| Exclude 候选 | `autotune, rap verse, gang vocals` | `generic polished pop vocal, autotune, gang vocals` |
| 近邻 | H2：装饰 vocal runs → unadorned | H1：装饰 unadorned → vocal runs |
| 听点 | 标签写的谁唱照做了吗？转音落在关键字上，还是每个字都绕？ | 两个音色分得开吗？副歌合在一起时有和声吗？ |

#### I 族　摇摆对唱｜只差【音色】（男声一方）｜`status: assumption`
male baritone + female soprano · Vocal Gender 不选 · Korean · 标签同 H 族

| | I1 暗色摇摆对唱 | I2 颗粒摇摆对唱 |
|---|---|---|
| 男声音色 | dusky | grainy |
| 人声句 | `Dusky male baritone and glassy female soprano Korean duet, trading swung lines with sighing falls.`（15 词） | `Grainy male baritone and glassy female soprano Korean duet, trading swung lines with sighing falls.`（15 词） |
| 适合 | 爵士对唱、lounge、复古影视插曲 | 布鲁斯爵士、复古灵魂对唱 |
| 强项 | 音区差得大，一听就分得开；摇摆让对唱像对话 | 男声更粗粝，和玻璃质的女高音反差更大 |
| 失败模式 | 只出一个人（女高音可能被吞掉），或者两人一直齐唱；swing 被拉直成流行的平直四拍；dusky 变成通用的低音男声 | 颗粒变成失真；v6 在复古灵魂里人声容易漂向通用音色（suno-prompting 第 5 节） |
| Exclude 候选 | `autotune, modern pop drums, rap` | `autotune, modern pop drums, distorted vocals` |
| 近邻 | I2：男声音色 dusky → grainy | I1：男声音色 grainy → dusky |
| 听点 | 两个人都出现了吗？是真的在摇摆，还是平直的四拍？ | 男声的颗粒是质地，还是变成了失真？ |

## 3. 迭代：一次只沿一条轴换
- **一轮只动人声的一个变量**：人声句里一条轴的词，或者一个段落标签里的一个人声提示。Style 其余几句、歌词、Exclude、设置都不动，每条 take 照常记进 `takes.csv`。一轮 = 改一处后生成一批，最多 3 轮（SOP 第 4 节步骤 6）。
- **声部算一个变量**：改声部时 Vocal Gender 和 Exclude 里的性别词跟着改，三处保持一致，仍算一个变量。
- **跨族不是迭代**：从一族换到另一族一次改 3–8 条轴，是换方案，只在首轮定方案时做。迭代轮在族内换，或者按下表只改一处。
- **先问再动**：先用 A/B/C 问用户问题出在哪，再动对应的轴。分不清时按可听度从高到低试：声部、音色、投射、换声 → 发声、拍感 → 颤音、装饰、气息。这个顺序是推测：`vocal-tags.md` 说音域、音色、唱法最管用；后三条最细，Suno 可能不照做。
- `vocal-tags.md` 的修法阶梯照样用；两边不一致时以它为准。

| 用户选的问题 | 先动哪条轴 | 只改这一处 |
|---|---|---|
| 像流派默认，听不出是谁 | 音色，或者声部 | 音色词换成 1.1 里最近 8 首没用过的一个；或者男声 ↔ 女声 |
| 太甜、太年轻 | 发声 | breath-veiled、breathy → clean（vocal-tags“人声太年轻”的第一步也是去掉气声） |
| 副歌撑不开 | 投射 | close-mic、soft-sung → open-throat |
| 副歌在喊、太用力 | 发声 | pressed → clean；还喊，下一轮再动换声：chesty mix belt → mix-voice centered |
| 太油，颤音太多 | 颤音 | → delayed vibrato 或 straight-tone |
| 字糊，转音太多 | 装饰 | vocal runs → slides → unadorned，一轮走一步 |
| 律动呆板 | 拍感 | on the grid → backphrased 或 syncopated |
| 太赶、太急 | 拍感 | ahead-of-the-beat → on the grid 或 behind-the-beat |
| 句子太碎，或者长得没有起伏 | 气息 | short phrase bursts ↔ long breath arcs |
| 人声被埋、咬字糊 | 不是坐标问题 | 按 `vocal-tags.md` 修法阶梯 |

**例 1　同声部、同音色（grainy 男中音），只换【拍感】**
```text
第 1 轮  Grainy Mandarin male baritone vocal, controlled rasp, backphrased lines with clipped endings, dry close-mic.
第 2 轮  Grainy Mandarin male baritone vocal, controlled rasp, ahead-of-the-beat lines with clipped endings, dry close-mic.
```
- 用户答“拖、跟不上”，问题在拍感：只把 `backphrased` 换成 `ahead-of-the-beat`（F1 → F2）。
- 这一轮不动 controlled rasp、情绪句、段落标签和滑块。
- 抢过头变乱时，第 3 轮仍然只动拍感，退到 `on the grid`。

**例 2　同一套坐标，只换【声部】（系列里男声已经太多）**
```text
第 1 轮  Matte Mandarin male baritone vocal, speech-like deadpan delivery on the grid, clipped endings, dry close-mic.
第 2 轮  Matte Mandarin female alto vocal, speech-like deadpan delivery on the grid, clipped endings, dry close-mic.
```
- 配套一起改：Vocal Gender Male → Female；Exclude 的 `female vocals` → `male vocals`。三处一起改，算一个变量（D2 → D1）。
- 听：主歌还是念唱吗，有没有被唱成旋律化的女声？

**例 3　从默认句出发，同其余、先换【音色】，下一轮再换【拍感】**
```text
起点    Warm Korean male baritone vocal, plain steady talk-singing, close-mic.
第 2 轮  Reedy Korean male baritone vocal, plain steady talk-singing, close-mic.
第 3 轮  Reedy Korean male baritone vocal, plain backphrased talk-singing, close-mic.
```
- 起点是一句很常见的默认写法（示意）。用户答“还是像默认”：第 2 轮只换音色词，从 1.1 里挑最近 8 首没用过的。
- 第 2 轮还像默认：第 3 轮再动一条，拍感 `steady` → `backphrased`。每轮只动一处，才听得出是哪一处起的作用。
- 不做：一轮里把音色、唱法、声部一起换掉。

## 4. Exclude 候选：上游 Avoid 句的去向
上游每个原型的 prompt 都带一句 Avoid 和一行 avoid list，共约 120 处，全是否定句。Style 框不写否定（`suno-prompting.md` 第 0 节第 4 条），所以全部删掉，按下表处理。最终的 Exclude 按 `exclude-catalog.md`：裸词，2–4 项，不排除 Style 要求或暗示的东西。

| 上游想防的 | 这里怎么处理 |
|---|---|
| 修音过度、机器味 | Exclude `autotune`；要 vocoder 质感的歌不排 |
| 混响太大、字被糊掉 | Exclude `heavy reverb`；制作句写了大混响时不排 |
| 退回通用流行嗓 | Exclude `generic polished pop vocal`，并在 Style 里换一条音色轴 |
| 自己加群唱、叠声，主唱被盖住 | Exclude `gang vocals`、`choir`、`layered vocals`、`backing vocals` 里挑一两个 |
| 变年轻、气声太重 | Exclude `youthful or breathy vocals`；原型本身要气声时不用 |
| 沙哑失控成失真 | Exclude `distorted vocals` |
| 换成了另一个性别 | Exclude `male vocals` 或 `female vocals`；对唱不用 |
| 尖、刺、破音、跑调、颤音夸张、拖沓、煽情 | 没有可用的裸词（`exclude-catalog.md` 规则 6：含糊的质量词基本无效）。改成正面坐标，在颤音、换声、拍感轴里换一个值（第 3 节） |
| 口音夸张、像某位真人 | 不进 Exclude。Style 本来就不写艺人名；华语按 `pronunciation-zh.md`，韩语写 Korean |

## 5. 实测记录（逐条追加）
| 日期 | 项目 | 原型或轴 | 人声句 | 结果（用户的选择题答案） | 模型 |
|---|---|---|---|---|---|

## 6. 没收的
| 内容 | 出处 | 理由 |
|---|---|---|
| 约 120 处 Avoid 句 | 78 包 `vocal-prompts-*.md`（60 条 prompt 各一句 Avoid、一行 avoid list）；`vocal-profile-compact-table.md` 的 60 条也带 | 都是否定句，Style 不写否定。能写成裸词的进各原型的 Exclude 候选，写不成的改成正面坐标（第 4 节） |
| prompt 和原型卡里的逐段行为（主歌低、副歌开、桥段露头声……） | 78 包 `vocal-profiles-*.md`、`vocal-prompts-*.md` | 人声句只写全局坐标；强弱起伏写进情绪句，段落差别写进标签（`suno-prompting.md` 第 2 节） |
| 60 个上游原型的英文名和整条 prompt | 同上 | 名字是诗化英文，不利于检索。这里按坐标重新设计成 9 对，没有逐条翻译（参考了哪些见第 7 节） |
| 上游 23 维里的其余 14 维（phrasing 已并进拍感和气息） | `vocal-feature-space.md`、`vocal-style-knowledge.md` | 方案定的是 8 维。角色、音域、音区合并成“声部”；动作行为见上一行；失败敏感度改成了各原型的失败模式和 Exclude 候选；情绪立场是性格词，不对应嗓音（vocal-tags 原则），进情绪句；流派引力归流派句；动态形状归情绪句；制作质感只收 1.9 的 6 个录音词；合唱角色按 vocal-tags 的群体层写；咬字按 vocal-tags 的 clear diction 和 `pronunciation-zh.md`；重量和音色、投射重叠；Fach 和音名音域（如 A3–F5）对流行歌用处小，也没有 Suno 读得懂的依据 |
| 口音当一条轴 | 78 包 diction/accent 维和 VP043–048 一族 | 容易变成模仿和刻板印象（上游自己也要求不夸张）；`mandopop-guofeng.md` 记录方言标签基本不生效 |
| 11 项评分卡（含辨识度、与近邻比） | `vocal-evaluation-rubric.md` | 打分属于选歌和辨识度（C15），而且 SOP 第 3 节规定听的项转成用户的选择题；这里只留“听点” |
| 测试歌和选角轮 | `vocal-comparison-song.md`（在 78 包里，这次没读，依据设计稿 N4 的记录） | 测试歌用 Mm、Tap-tap 拟声，违反铁律四；选角轮属于 C15、C16 |
| 8 条常用人声短语 | `vocal-routing-index.md` | 多半就是流派默认（如 warm baritone storyteller），本文件要离开默认 |
| 7 个演唱提示（Spoken Intro、Chanted Hook 等） | `vocal-delivery-tags.md` | 属于段落标签，归 C3 |
| 120 条相近原型的边、上游说另附的 JSON | `vocal-profile-graph.md` | 边连的是上游原型；这里的近邻改成“只差一条轴”的配对。JSON 包内和上游都没有（审阅笔记 A） |
| 歌手资料的人名、按人索引的结构、整条提示词和句子 | 歌手提示词的 4 个文本文件 | 没有许可；去名后照搬仍是照着真人写（设计稿 N2） |
| 评价词、性格词 | 同上，如 Timeless、Iconic、radio friendly、healing、powerful、charismatic、magnetic、soulful、emotional | Style 不写评价词；性格词不对应嗓音（vocal-tags 原则） |
| 只在一两条记录里出现的词 | 同上，如 strained（2 条）和几种地方戏、民族唱法的专门说法（各 1 条） | 不是跨多人通用，而且贴着某一位真人 |
| 太泛的词 | 同上：deep、rich、sweet、delicate、smooth，以及单用的 soft | 单用会退回流派默认；soft 只以 soft-sung 的形式收进投射 |
| ethereal（≈ 空灵，中文概括里 14 条） | 同上 | vocal-tags 记为不稳定；原型里用 glassy、head voice 代替 |
| vintage、retro（25、23 条） | 同上 | 太泛；1.9 改写成具体年代 |

## 7. 来源
**上游 A：NuNaught / suno-songwriting-skill**
- 地址：https://github.com/NuNaught/suno-songwriting-skill
- 许可：Apache License 2.0。2026-11-14 读了上游 main 分支的 LICENSE 原文；仓库根目录没有 NOTICE 文件（请求返回 404）。本文里的“78 包”就是它；许可全文在 `LICENSE-Apache-2.0.txt`。
- 读过的文件：`vocal-style-knowledge.md`、`vocal-feature-space.md`、`vocal-profile-graph.md`、`vocal-profiles-*.md`（10 份）、`vocal-evaluation-rubric.md`、`vocal-identity-library.md`、`vocal-delivery-tags.md`、`vocal-routing-index.md`。另外只统计了 `vocal-prompts-*.md` 里 Avoid 句的数量和类别，没有收内容。
- 改了什么：
  1. 维度：23 维收成 8 维（音色、发声、换声、颤音、装饰、气息、拍感、投射），角色、音域、音区合成“声部”；每维的值删减、合并，改成能直接粘贴的短语；解释全部用中文重写（第 1 节）。
  2. 取值：加进 S22 的 10 个通用词（标 S22），stadium 和 78 共有（标 78·S22），1.9 的 6 个录音写法也来自 S22；`vocal-tags.md` 已有的词只列名。
  3. 原型：60 个上游原型 → 18 个重新设计的原型（9 对，每对只差一条轴）；中文命名，人声句改成 Mandarin / Korean、≤19 词，按本 skill 的人声句写法；没有逐条翻译。失败模式和听点用中文重写，部分思路来自上游原型卡的同名栏目。
  4. 删掉：全部 Avoid 句、逐段行为、英文原型名、评分卡、测试歌。
  5. 近邻：上游 120 条“相近但有对比”的边 → 本文件族内“只差一条轴”的配对。
  6. 新增：Exclude 候选（按 `exclude-catalog.md`）、迭代规则和症状表、对唱与 Voice 的写法（按本 skill 现有规则）。
- 设计时参考过的上游原型（都是上游虚构的人声；只取方向，没有搬内容）：

| 本文件 | 参考的上游原型 |
|---|---|
| A 族 木色女低音 | VP019 Cedar Thread Narrator、VP043 North Sea Plainspoken Alto |
| B 族 头声女高音 | VP001 Glassline Soprano、VP038 Chapel Glass Mezzo、VP040 Madrigal Silver Soprano |
| C 族 铜色女中音 | VP004 Amber Belt Architect、VP008 Iron Bloom Mezzo |
| D 族 哑光念唱 | VP026 Vapor Monotone Oracle、VP059 Minimalist Pulse Alto |
| E 族 簧色男高音 | VP003 Neon Falsetto Runner、VP044 Urban Pacific Cool Tenor；reedy 一词见 VP055、VP058 |
| F 族 颗粒男中音 | VP009 Static Shout Baritone（grainy、抢拍）、VP007 Gravel Lantern Tenor（controlled rasp） |
| G 族 共鸣低男中音 | VP027 Subpulse Chant Leader、VP037 Drone Lotus Baritone、VP041 Dhrupad Stone Bass |
| H 族 蜜色对唱 | VP005 Chrome Melisma Weaver、VP014 Honeyed Gospel Anchor |
| I 族 摇摆对唱 | VP013 Blue Velvet Crooner、VP016 Late-Night Cassia Alto、VP018 Satin Swing Tenor |

**上游 B：歌手与流派风格提示词（4 个文本文件）**
- 名字：「全球歌手&乐队风格提示词」，三份歌手文件加一份《AI 音乐风格术语合集》。没有随仓库发布。
- 许可：没有作者、出处和许可声明。按设计稿 S22 只收跨 3 条以上记录出现的通用单词和短语；不收句子和人名，不建任何“原型 ↔ 艺人”对照，没有一个原型是从单条记录改写的。
- 统计方法：三个歌手文件共 153 条英文提示词，术语合集 69 条；用 grep 数含这个词的条数（整词匹配，只读）。

| 词 | 条数（歌手 + 术语） | 其中用在人声短语里 | 去处 |
|---|---|---|---|
| mellow | 16 + 2 | 5 | 1.1 音色 |
| thick | 10 + 1 | 4 | 1.1 音色 |
| resonant | 5 + 0 | 5 | 1.1 音色 |
| raw | 8 + 3 | 3 | 1.2 发声；1.9 |
| screaming → screamed | 4 + 0 | 4 | 1.2 发声 |
| soaring | 11 + 0 | 11 | 1.3 换声 |
| vocal runs | 5 + 0 | 5 | 1.5 装饰 |
| laid-back | 19 + 2 | 19 | 1.7 拍感 |
| soft → soft-sung | 29 + 8 | 12 | 1.8 投射 |
| storytelling | 24 + 3 | 11 | 1.8 投射 |
| stadium | 7 + 0 | 0 | 1.8 投射（和 78 共有） |
| tape | 15 + 2 | 0 | 1.9 |
| analog | 11 + 4 | 0 | 1.9 |
| lo-fi | 10 + 5 | 0 | 1.9 |
| grain | 4 + 2 | 0 | 1.9 |
| 70s / 80s / 90s | 3+2 / 6+1 / 5+0 | 0 | 1.9 |
| reverb | 8 + 6 | 0 | 1.9 |
| recording | 3 + 2 | 0 | 1.9 |

- 解释里的中文对应词取自 153 条中文概括的常用词：慵懒 22、叙事 28、浑厚 8、温润 9、醇厚 5、高亢 8、转音 8。

**本 skill 的规则（引用，没改）**：`vocal-tags.md`；`suno-prompting.md` 第 0、2、3、5、9 节；`exclude-catalog.md`；`pronunciation-zh.md`；工作区根目录 `PROMPT-SOP.md` 的铁律三、五；`SOP.md` 第 3、4 节。
