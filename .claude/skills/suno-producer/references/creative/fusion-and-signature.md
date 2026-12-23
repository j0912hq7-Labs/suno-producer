# 融合、签名声音与乐器角色（发散层 C4）
> 只在发散层总开关和 `fusion_signature` 都 on 时读。
> 用途：不多写流派词、不多写 BPM，靠乐器分工、每首一个签名声音和最多一种和声色彩，让 B 档的歌和以前的歌一耳分得开。

## 0. 先守住的（工艺层，本文件不改）
- 只用于 B 档（和探索轮的 C 档）。A 档卡（Settings 写 `Tier: A`）按 V6.1 写，不读本文件（C2）。
- Style 仍按 `suno-prompting.md` 第 2 节的五句：人声 → 流派与律动 → 乐器 → 情绪 → 制作；8–12 个短语，约 250–600 字符，硬上限 1000；流派词不超过 3 个；乐器句 2–4 件；只写一个 BPM。不写艺人名、乐队名、歌名、no X、评价词、方括号、冒号标签；否定只进 Exclude。
- 用户在消息里点名的曲风、语言、人声、乐器、歌名、hook 照旧优先（PROMPT-SOP）。2026-11-14 起的本项目约定：在用户指定的流派里也可以做少见的选择（例如 trap 不用 808）；用户点名要的东西（例如“要 808”）不换。
- 一首歌里换流派、换速度不归本文件，按 `suno-prompting.md` 第 6 节的四种做法。
- 本文件的写法、乐器、和声色彩都没在本账号用 v6 实测：`status: assumption`。用过以后，有效和失败的写法照旧追加到所用流派模板的 `evidence`（producer-playbook 第 58 行）。
- 三个词分开用：**签名声音**（本文件，非人声）≠ 歌词里的**签名句**（不归这里管）≠ **系列标志**（C13）。

## 1. 融合：一个主干，加一件外来的（S17）

### 1.1 公式
主干律动 + 一件反差乐器 + 一个共享机制 + 一种制作粘合。

| 成分 | 是什么 | 写进哪一句 | 例 |
|---|---|---|---|
| 主干律动 | 拍子和低频，听众跟着它点头；一般就是用户指定或模板的流派 | 流派与律动句 | `melodic trap at 134 BPM with a half-time bounce` |
| 反差乐器 | 一件不属于这个流派的乐器，通常兼任签名声音（第 2 节） | 乐器句第一件 | `a plucked guzheng ostinato` |
| 共享机制 | 让两边说同一种话：持续音、固定音型、应答，三选一 | 反差乐器的角色动词（第 3 节） | `carries the hook over ...`、`answers each vocal line` |
| 制作粘合 | 让两边像在同一个房间录的：磁带暖、俱乐部低频、电影混响、低保真采样、颗粒处理、近距离房间，选一 | 制作句 | `warm late-night tape production in a small room` |

### 1.2 分工：每个外来元素只负责一件听得见的事
| 外来元素可以负责的 | 听得见的样子 | 写在哪 |
|---|---|---|
| 律动 | 鼓和贝斯换成另一种传统的骨架（clave、二拍子、交错节奏） | 流派与律动句、乐器句 |
| 音色 | 一件乐器的声音 | 乐器句第一件 |
| 句法 | 主唱怎么进、怎么换气（说唱主歌、戏腔副歌） | 人声句或段落提示 |
| 曲式 | 段落怎么排（分节歌、dance break） | 歌词框标签（`form-catalog.md`） |
| 空间 | 一种录音、混音质感 | 制作句 |

- 一个外来元素只占上表一行。三个以上的影响源各占一行，重复的删掉。
- 律动一般归主干。用户要的就是外来流派的律动时反过来：律动归它，另一个流派只给音色或句法。

### 1.3 写法
1. **写成上下层关系**：`guzheng over a gliding sub bass`、`haegeum answers each vocal line`、`sheng stabs punctuate each bar`。来源称两套配器平铺并列时，模型可能只挑其中一套（未验证）。
2. **主干在前，修饰在后**：流派句先写锚定的流派，外来的东西放进乐器句。
3. **冲突先解决**：

   | 冲突 | 处理 |
   |---|---|
   | 两种低音身份 | 只留一个；另一个移到高音区，或只在某一段出现 |
   | 移动的和弦对一个固定持续音 | 持续音只放前奏或主歌，或选两边都能用的音（这时它就是这首的和声色彩，见第 5 节） |
   | 大混响对快速咬字 | 人声保持干，混响层放在句与句之间 |
   | 密集歌词对忙碌的 riff | 主歌里 riff 让出来，只在句尾和间奏出现 |

4. **只写一个 BPM**：两种流派的速度惯例不同时，用倍速关系写感觉，例如 `at 140 BPM with a half-time sway`。不写两个数字，否则预检报“多个速度”。
5. **数量**：流派词不超过 3 个（含修饰）；乐器句 2–4 件，反差乐器算其中一件；一首一个新鲜点（第 2 节）。
6. **融合动词**（可选，并进乐器短语，不另占短语）：braid（交缠）、pulse under（在下面打脉冲）、shimmer over（在上面闪）、answer / trade phrases（应答、轮流对句）、shadow（影随人声）、bloom behind（在后面慢慢铺开）、double（同度或八度叠）、collide（故意正面相撞）、sample-chop（切成采样）。
7. **档位**：B 档只放一个融合，它就是那一个新鲜点；探索轮的 C 档才叠冷门流派修饰（`genre-pool.yaml`），工艺层上限照旧。

### 1.4 示例（8 个）
写法演示，没有在 Suno 上生成过，`status: assumption`。没有绑定流派模板：真写卡时 BPM 和调按所选模板的 `bpm_range`、`harmony_hint`（C11：B 档继承这两项）。示例里的调只为演示写法。模板的 `harmony_hint` 写死了调式时（名字带 trap 的 3 个模板都写了小调），默认照它写；要换成另一个调式，按 `divergence-playbook.md` 第 6 步的调式例外：用户和调用方都没定调式，换调式就是这首唯一的大新鲜点，这张卡不再加第 5 节的和声色彩。计数按 check-input 的切法：逗号、句号、分号隔开的一段算一个短语；人声句是第一个句号之前的部分。

**示例 1　华语旋律 trap × 古筝**　主干 半速 trap；反差 古筝（签名声音）；共享机制 固定音型；粘合 干声小间。新鲜点：古筝。小偏离：低频写 sub bass，不写 808。调照 trap 模板的小调写：新鲜点已经是古筝，不再换调式。
```text
Dry and slightly husky Mandarin male tenor vocal, half-sung melodic rap close to the mic. Melodic trap at 134 BPM in D minor with a half-time bounce. A plucked guzheng ostinato carries the hook over a gliding sub bass, rolling hi-hats and a dry clap on the backbeat. Defiant and restless, the verses pared back before a wide open chorus. Modern club production in a dry vocal booth with the vocal upfront and wide stereo on the chorus.
```
8 个短语，435 字符，人声句 15 词；流派词 1，乐器 4。段落提示 `[Intro - solo guzheng ostinato]`、`[Outro - guzheng ostinato alone]`。Exclude `acoustic guitar, live drums, choir`（exclude-catalog 的 melodic trap 行）。trap 一词暗示 808，所以 808 不进 Exclude（第 7 节）。

**示例 2　韩语 R&B × 奚琴**　主干 neo-soul 慢律动；反差 奚琴（签名声音）；共享机制 应答；粘合 深夜磁带小房间。新鲜点：奚琴和人声对句。小偏离：大调；低频用电贝斯。
```text
Smoky and slightly breathy Korean female alto vocal, behind-the-beat phrasing close to the mic. Korean neo-soul R&B at 76 BPM in E-flat major with a slow pocket groove. A bowed haegeum answers each vocal line, warm Rhodes chords, round electric bass locked to soft brushed drums. Yearning and bittersweet, the haegeum and the voice trading phrases more closely each chorus. Warm late-night tape production in a small room with the vocal close and forward, moderate stereo width.
```
10 个短语，478 字符，人声句 14 词；流派词 2，乐器 4。段落提示 `[Intro - solo haegeum]`、`[Outro - haegeum, fading]`。Exclude `808, trap hi-hats, autotune`（exclude-catalog 的 neo-soul 行本来就有 808）。

**示例 3　华语 house × 笙**　主干 四四拍 deep house；反差 笙的和弦切音（签名声音）；共享机制 反拍上的固定音型（和反拍贝斯落在同一位置）；粘合 sidechain。新鲜点：笙。
```text
Bright and airy Mandarin female soprano vocal, light and floating over the beat. Mandopop deep house at 122 BPM in A major with a four-on-the-floor pulse. Short sheng chord stabs punctuate each bar, a rubbery offbeat bass, crisp shaker and claps. Euphoric and carefree with a filtered opening that blooms into a full chorus. Sidechained club production in a wide open space with the vocal forward and bright stereo width.
```
8 个短语，421 字符，人声句 13 词；流派词 2，乐器 4。段落提示 `[Intro - filtered sheng stabs]`、`[Outro - sheng stabs, drums out]`。Exclude `rap verses, dubstep wobble`（exclude-catalog 的 melodic house 行）。笙在民乐队里本来就是融合剂；当签名声音时写成短促的切音，比长音更像钩子。

**示例 4　韩语民谣圆舞曲 × 伽倻琴**　主干 三拍子民谣（brushes、upright bass）；反差 伽倻琴（签名声音，顶替木吉他当推动）；共享机制 拨弦固定音型；粘合 木头大厅的现场房间。新鲜点：伽倻琴代替吉他。小偏离：三拍子；减法放在最后一遍副歌，不放桥段。
```text
Warm and weathered Korean male baritone vocal, conversational and unhurried with clear diction. Korean folk waltz at 102 BPM in F major with a lilting triple-meter sway. A fingerpicked gayageum carries the pulse, plucked upright bass on each downbeat, soft brushes, a cello swelling under the chorus. Tender and wistful, each verse a little fuller until the last chorus settles back to gayageum and voice. Natural live-room recording in a wooden hall with the vocal close and dry, narrow stereo.
```
11 个短语，495 字符，人声句 13 词；流派词 2，乐器 4。段落提示 `[Intro - solo gayageum]`、`[Outro - gayageum alone, slowing]`。Exclude `heavy drums, synths, gang vocals`。folk 一词暗示原声吉他，按 exclude-catalog 规则 2 不排 guitar，靠乐器句把伽倻琴写成推动的那一件。用户没指定 folk、账本又显示吉他用得多时，可以把流派词换成 `fusion gugak`（Suno 认不认这个词未验证），再在 Exclude 写 `acoustic guitar`。

**示例 5　华语 boom bap × 二胡**　主干 摇摆碎拍；反差 二胡采样（签名声音）；共享机制 应答（二胡接每句说唱的句尾）；粘合 九十年代采样器加黑胶。新鲜点：二胡。
```text
Gravelly and dry Mandarin male baritone rap vocal, conversational flow sitting behind the beat. Mandarin boom bap at 89 BPM with a dusty swung breakbeat. A weeping erhu sample answers each rap phrase, a round sampled upright bass, crackling vinyl drums with a hard snare. Nostalgic and proud, the erhu shadowing the hook a little louder each time. Late-90s sampler production in a small dark studio with the rap dry and upfront, narrow stereo.
```
10 个短语，443 字符，人声句 14 词；流派词 1，乐器 3。段落提示 `[Intro - erhu sample alone]`、`[Outro - erhu sample, drums out]`。Exclude `808 slides, trap hi-hats, autotune`（exclude-catalog 的 90s boom bap 行）。

**示例 6　粤语 city pop × 扬琴（带一种和声色彩）**　主干 放克律动；反差 扬琴琶音（签名声音）；共享机制 固定音型；粘合 八十年代模拟调音台。新鲜点：扬琴。和声色彩：`borrowed-iv`，这首唯一的一种（第 5 节）。
```text
Silky and bright Cantonese female mezzo vocal, light crooning with crisp diction. Cantonese city pop at 108 BPM in B-flat major with a borrowed minor iv in the chorus and a bouncy funk groove. Hammered yangqin arpeggios sparkle over the hook, slap bass locked to tight drums, chorused electric piano. Carefree and sentimental with a sunlit chorus that cools down in the last verse. Mid-80s analog console production in a bright studio with the vocal forward and wide stereo keys.
```
8 个短语，479 字符，人声句 12 词；流派词 2，乐器 4。段落提示 `[Intro - yangqin arpeggios]`、`[Outro - yangqin arpeggios, fade]`。Exclude `trap hi-hats, autotune, modern 808`（exclude-catalog 的 80s synth-pop 行）。卡的 Style 小节另加一行 `<!-- harmony_color: borrowed-iv -->`。

**示例 7　韩语电子 trot × 杖鼓**　主干 四四拍底鼓上的 trot 二拍子；反差 杖鼓（签名声音）；共享机制 交错节奏；粘合 sidechain。新鲜点：杖鼓。hook 主要由节奏承担。
```text
Bright and slightly nasal Korean male tenor vocal, trot-style bends on the held notes. Korean electro trot at 128 BPM in G major with a bouncing two-beat pulse. Interlocking janggu patterns answer the four-on-the-floor kick, an octave disco bass, bright brass stabs on the hook. Playful and festive, the janggu breaking loose alone before the last chorus. Sidechained dance production in a big bright room with the vocal upfront and wide stereo.
```
9 个短语，445 字符，人声句 14 词；流派词 2，乐器 4。段落提示 `[Intro - janggu pattern alone]`、`[Outro - janggu and kick, dead stop]`。Exclude `808, dubstep wobble, rap verse`。

**示例 8　华语卧室流行 × 走音八音盒**　主干 低保真鼓机；反差 走音八音盒（签名声音是一种音色，不是民族乐器）；共享机制 动机回归（每遍副歌首尾出现）；粘合 家庭录音加磁带抖动。新鲜点：八音盒。
```text
Soft and airy Mandarin female alto vocal, close-mic and half-whispered in the verses. Mandarin bedroom pop at 92 BPM with a loose lo-fi drum-machine beat. A detuned music-box motif opens and closes every chorus, soft electric bass, warm tape-warped keys. Dreamy and lonely with long gaps between lines and a chorus that only half opens. Home-recorded lo-fi production in a small bedroom with the vocal close and dry, slight wow and flutter across the mix.
```
9 个短语，455 字符，人声句 13 词；流派词 2（bedroom pop、lo-fi），乐器 3。段落提示 `[Intro - detuned music box]`、`[Outro - music box winding down]`。Exclude `belting, EDM drop, rap verse`（exclude-catalog 的 bedroom pop 行）。

8 个示例的 Style 都没有写 808，人声都在第一句，情绪句和制作句都含预检认得的词，也都对过艺人黑名单。示例只用工艺层词库和本文件的词；`descriptors-extra.md` 的词没有混进来，那个开关关着时也能照用。

### 1.5 另外三个组合（2026-12-22，只写分工，没有生成过）
| 组合 | 主干（律动和低频） | 反差（签名声音） | 共享机制 | 粘合 | 最容易坏在哪 |
|---|---|---|---|---|---|
| bossa nova trap | 半速 trap，滑音低频 | 尼龙弦吉他的 bossa 切分和弦 | 切分型叠在半速鼓的空档里 | 干而近的小房间 | 两边都抢切分：踩镲滚奏要减到一两处；人声写轻声、贴着麦 |
| Appalachian gothic（阿巴拉契亚暗色民谣） | 跺脚和拍手的慢两拍，低音持续音 | 班卓琴或锯弦提琴的单线条 | 持续低音上的重复短句 | 木屋的自然混响 | 写成乡村流行：不写 upbeat、twang，鼓组不要全套 |
| chiptune jazz | 摇摆刷鼓、行走贝斯 | 方波主奏（游戏机音色） | 方波按摇摆八分吹奏句子，和人声应答 | 磁带轻饱和 | 方波太亮盖住人声：只在应答和间奏出现 |

原子层打开时：每一格都能在库里找到对应原子（`sp.py atoms query`），共享机制照旧要落在一个具体的 X 或 R 原子上。

## 2. 签名声音（S18）
- **是什么**：每首一个非人声的辨识元素。可以是一件乐器的短动机（来源说签名 lick 一般 4–8 小节，一首一个就够）、一种音色（示例 8）、一个节奏型（示例 7）、一个制作手势（倒放钢琴、磁带急停）。人声切片（vocal chops、vocal stabs）不算：它们是人声，本机 8 首里已有 3 首用过。
- **写在哪**：
  - Style：乐器句的**第一件**，带形容词和角色动词（第 3 节），例如 `A bowed haegeum answers each vocal line`。
  - 歌词框：`[Intro - ...]` 和 `[Outro - ...]` 的段落提示里点名同一个词。前奏让它先出场；尾奏让它变薄、拉远或单独收尾，例如 `[Outro - haegeum, fading]`。一段的提示仍不超过 3 项。曲式没有 Intro（例如 hook 开场）时，点名放在第一个段落的提示里。
  - 不写进歌词正文，也不写进括号（括号里的字会被唱出来）。
  - ① 写明：签名声音是什么、它的角色、hook 由什么承担、这首唯一的新鲜点是什么。
- **80% 熟悉 + 20% 新鲜**：这是排优先级用的比喻，不是测出来的比例，也和滑块无关（上游自己这样说明）。做法：流派、人声身份、曲式、律动守惯例，新鲜点只放一个（来源称 Suno 处理一个强转折比处理一串概念好）。签名声音通常就是那个新鲜点；新鲜点已经在别处（例如换了拍号）时，签名声音挑流派里常见、但最近没用过的乐器。
- **hook 也可以不是歌词**：hook 可以由歌词、旋律、节奏、乐器、音色、制作效果承担（Burns 1987 的 hook 分类）。① 写一行“hook 载体”。副歌的歌词规则不变：逐字相同，标题出现两次。
- **怎么选**：
  1. 用户点名的乐器优先。
  2. 查账本：`sp.py ledger show --overused` 列出的乐器（最近 10 首里用了 3 次以上）不选；最近几首 ① 里写过的签名声音不重复。
  3. 和人声语言、主干律动合得来（第 4 节“适配人声语言”一列）。
  4. 能写成一个短语，能在前奏单独出场。
- **听不出来时**（一次只改一个变量）：前奏改成 `[Intro - solo <乐器>]`；给它更明确的角色动词（answers、doubles the hook）；换同族里更常见的写法（`daegeum` 换成 `bamboo flute`）；还不行就撤掉，按 X2 第二轮整张换回 A 档。
- **记账**：歌做完后可以 `sp.py ledger label <id> signature=<英文短语>` 记一笔；2026-11-17 起 `ledger compare` 读这个标注，和最近几首撞了会报。
- **两级：系列招牌 vs 单曲签名**（2026-11-17 升级）：
  - 系列招牌：一个系列（专辑、同一个企划）保留 1–2 件招牌乐器或音色，可以在系列里重复；写进 brief 的 `user_requests` 或系列设定。
  - 单曲签名：这首题眼动机由哪件乐器承担（`arrangement-roles.md` 的“动机即题眼节奏”），和账本最近 8 首不重复。
  - 两者可以是同一件乐器，但单曲签名必须有这首自己的动机（题眼的节奏），不能只是“又出现了招牌乐器”。
- **为什么不跟上游放在 Style 最前**：上游（78 包 `style-writing-instructions.md` 的 Default Formula 和 Ordering Rules）把签名声音写在整个 Style 的第一位，和工艺层的“人声在前”冲突。不跟，原因：
  1. 人声在前是工艺层规则（`suno-prompting.md` 第 2 节、PROMPT-SOP 铁律五），预检对第一句不是人声报 WARN（`char_budget.py` 第 388 行）。
  2. 两种顺序都没有对照测试，来源只说“开头权重最大”。没有证据就不改工艺层。
  3. 想试“签名在前”，按设计稿 V4 的可选项单独做一次单变量对照，不混进正式卡。

## 3. 乐器角色（S19）
| 角色 | 做什么 | 动词 | 用法 |
|---|---|---|---|
| 推动 | 给出清楚的脉冲，又不挤 | carries, drives, ticks, chops, strums, arpeggiates | `fingerpicked gayageum carries the pulse`：主歌只留一件推动，给歌词让地方 |
| 稳律动 | 把律动的感觉钉住 | locks, leans, swings, pushes, lays back | `upright bass locks with the kick`：写清贝斯和底鼓是咬紧、互答还是错开 |
| 铺和声 | 托住人声，给情绪留空间 | cushions, sustains, blooms, drones, warms | `sheng chords sustain under the chorus`：和声床放在人声下面，副歌再加厚 |
| 钩子 | 非人声的记忆点 | answers, riffs, doubles, sparkles, punctuates | `haegeum answers each vocal line`：一首只给一件乐器当钩子，通常就是签名声音 |
| 副旋律 | 在人声周围走动 | weaves, replies, shadows, circles, descends | `cello shadows the vocal an octave below`：人声长音时它动，人声密时它停 |
| 冲击 | 段落的重量和转折 | hits, slams, swells, drops | `taiko hits mark the chorus downbeats`：留给副歌和高潮，不要每段都打 |
| 黏合 | 让各层听起来是一个整体 | washes, smears, saturates, shimmers, breathes | `tape-saturated pads breathe behind the band`：让外来乐器和主干像在同一个房间 |
| 反差 | 制造对比、留白 | strips down, exposes, thins, suspends | `the bridge thins to solo guqin`：前奏、桥段、尾奏或任何一段的减法都能用 |

- 乐器句的 2–4 件里，至少给反差乐器（签名声音）一个角色动词，其余有角色更好。动词并进乐器短语，不另占短语。
- 一件乐器一个角色；同一个角色不给两件，低音尤其如此。
- 角色随段落变时写进段落提示（`[Verse 1 - gayageum only]`），不在 Style 里列段落名。
- drones 是持续音：用它就算这首的和声色彩（第 5 节）。
- 这些动词 Suno 听不听得懂，未验证。

## 4. 世界乐器（56 件）
- 第一次用某一件，可以按 producer-playbook 第 2 节的“先器乐后人声”出一次短版：歌词框留空，听前奏里有没有这件乐器。这次算 3 轮里的 1 轮，不另加轮次。没出声就换一件，不靠堆词去救。
- 写法：英文名后面可以带一个类别词帮模型认，例如 `dizi bamboo flute`、`morin khuur horse-head fiddle`，仍算一个短语。
- 角色用第 3 节的 8 种名称。语言列：中＝普通话、粤语；“任意”＝和人声语言关系不大，当音色用。语言适配是本稿的判断，未验证。
- 文化列：“慎用”＝主要用途是宗教或仪式；不当异域点缀，只在题材相关时作为主体使用（设计稿 N15）。“注意语境”＝有仪式用途，日常也常见；别把它和对应仪式的形象堆在一起。
- 验证列一律“未验证”；“词库已收”表示工艺层的 style-vocab 里已经有这个词。

| 乐器（Style 写法） | 音色 | 角色 | 适配人声语言 | 文化 | 验证 |
|---|---|---|---|---|---|
| **韩国** | | | | | |
| `gayageum` | 丝弦拨奏，比古筝圆、余音短，可以揉弦弯音 | 推动、钩子 | 韩首选；中、日可（容易听成筝） | 无 | 未验证（词库已收） |
| `geomungo` | 用竹棒拨击的低音琴，沉，带“咚”的击弦声 | 稳律动、反差 | 韩；其他语言当低音色 | 无 | 未验证 |
| `haegeum` | 两弦拉弦，鼻音重、带沙，比二胡野 | 钩子、副旋律 | 韩首选；中可 | 无 | 未验证（词库已收） |
| `ajaeng` | 用木棒擦弦的低音筝，粗粝沙哑的长音 | 铺和声、反差 | 韩；暗色段落任意 | 无 | 未验证 |
| `daegeum` | 大竹笛，带膜的嗡鸣，气声重、偏低 | 钩子、黏合 | 韩首选；中可 | 无 | 未验证 |
| `Korean piri` | 竹制双簧，尖亮、带哭腔、音量大 | 钩子 | 韩 | 无 | 未验证（单写 piri 可能认不出，加 Korean） |
| `taepyeongso` | 锥形双簧，极亮极响，穿透一切 | 冲击、钩子（短句） | 韩 | 注意语境（宫廷行进乐和仪式音乐里常用） | 未验证（同类的 suona 有来源称写了基本不生效） |
| `janggu` | 沙漏形双面鼓，一面沉一面脆，适合交错节奏 | 稳律动、推动 | 韩首选；任意（当打击乐） | 无 | 未验证（词库已收） |
| `kkwaenggwari` | 手持小锣，金属尖响，带着农乐往前冲 | 推动、冲击 | 韩 | 无 | 未验证 |
| **华语** | | | | | |
| `erhu` | 两弦拉弦，像人声的歌唱线，滑音揉弦多；越往高越弱 | 副旋律、钩子 | 中首选；韩、日可 | 无 | 未验证（词库已收） |
| `guzheng` | 多弦筝，清亮流动，一个刮奏就带出国风；五声定弦 | 推动、钩子 | 中首选；韩、日可（听感接近各自的筝） | 无 | 未验证（词库已收） |
| `guqin` | 七弦，低沉、像说话，泛音和滑音多，音量很小 | 反差、钩子（只在安静段） | 中 | 无（文人传统，别放进喧闹的段落） | 未验证（词库已收） |
| `pipa` | 梨形琵琶，颗粒感强，轮指像一串雨点，可急可柔 | 推动、钩子 | 中首选 | 无 | 未验证（词库已收） |
| `zhongruan` | 圆形阮，中音区温暖圆厚，带木头味 | 推动、铺和声（可以顶替原声吉他） | 中 | 无 | 未验证（词库已收） |
| `yangqin` | 竹槌击弦，亮、颗粒、余音长，各音区都能铺和声 | 推动、钩子 | 中首选（粤语歌也顺） | 无 | 未验证（词库已收） |
| `dizi bamboo flute` | 带笛膜的竹笛，清脆带嗡，高音尖 | 钩子 | 中首选 | 无 | 未验证（词库已收；来源称只写 flute 会出西洋长笛） |
| `xiao` | 竖吹洞箫，低柔、气声多，比笛子暗 | 黏合、副旋律 | 中 | 无 | 未验证（词库已收） |
| `sheng` | 簧管口琴，吹吸都响，能奏和弦，乐队里的“融合剂” | 黏合、铺和声 | 中 | 无 | 未验证（词库已收） |
| `suona` | 锥形双簧，极亮极响，很难和别的乐器融在一起 | 冲击、钩子（短句） | 中 | 注意语境（婚丧仪式常用） | 未验证（词库已收；来源称写了基本不生效） |
| `hulusi` | 葫芦丝，柔和带鼻音的长音，自带持续音管 | 钩子、黏合 | 中（西南色彩） | 无 | 未验证 |
| `bianzhong bronze bells` | 青铜编钟，长余音、庄重 | 冲击、反差 | 中 | 慎用（古代礼乐与祭祀用器） | 未验证（词库已收） |
| `Chinese opera gongs and cymbals` | 锣、钹、板的锣鼓点，锵锵的急促 | 冲击（段落交接） | 中 | 无 | 未验证（来源建议只在起、转、收点缀） |
| **日本** | | | | | |
| `koto` | 十三弦筝，比古筝干、更“点状” | 推动、钩子 | 日首选；任意当音色 | 无 | 未验证（词库已收） |
| `shamisen` | 三弦，拨子击皮的“啪”，干而冲 | 推动、钩子 | 日首选 | 无 | 未验证（词库已收） |
| `shakuhachi` | 尺八，气声大，音头可以吹破 | 钩子、黏合、反差 | 日首选；任意的安静段 | 注意语境（和禅宗修行传统有关） | 未验证（词库已收） |
| `taiko drums` | 大鼓，低沉、冲击大、空间感足 | 冲击 | 任意 | 无 | 未验证（词库已收） |
| **蒙古与中亚** | | | | | |
| `morin khuur horse-head fiddle` | 马头琴，低而宽的拉弦，带泛音，像风 | 铺和声、副旋律 | 蒙古语；中（草原题材） | 无 | 未验证 |
| `dombra` | 两弦拨弦，干而快的扫弦律动 | 推动 | 哈萨克语等；任意当节奏 | 无 | 未验证 |
| `jaw harp` | 口弦，嘴里共鸣的嗡嗡和泛音 | 推动、黏合 | 任意 | 注意语境（西伯利亚等地的萨满传统里也用） | 未验证 |
| **南亚** | | | | | |
| `sitar` | 共鸣弦带一圈嗡响，滑音弯音多 | 钩子、黏合 | 印地语、英；中、韩当音色 | 无 | 未验证 |
| `tabla` | 一对手鼓，音高会变，像在说话 | 推动、稳律动 | 任意 | 无 | 未验证 |
| `tanpura drone` | 只奏持续音的拨弦，泛音闪烁 | 铺和声 | 任意 | 无 | 未验证（它就是持续音：用了就算这首的和声色彩） |
| `sarangi` | 短颈拉弦，像人声的哭腔 | 副旋律、钩子 | 印地语、乌尔都语；其他当音色 | 无 | 未验证 |
| `bansuri` | 无膜竹笛，比笛子暖、气声多 | 钩子、黏合 | 任意 | 无 | 未验证 |
| **中东、北非与高加索** | | | | | |
| `oud` | 无品鲁特琴，温暖低沉，滑音带微分音 | 钩子、推动 | 阿拉伯语、土耳其语；中、韩当音色 | 无 | 未验证 |
| `qanun` | 梯形拨弦，闪亮的琶音和颤音 | 推动、黏合 | 阿拉伯语、土耳其语；任意当音色 | 无 | 未验证 |
| `ney flute` | 斜吹芦笛，气声很重 | 钩子、黏合 | 任意 | 注意语境（苏菲派仪式里地位重要） | 未验证 |
| `darbuka` | 杯形鼓，“咚—嗒”清脆 | 推动、稳律动 | 任意 | 无 | 未验证 |
| `duduk` | 杏木双簧管，暗、柔、带哭腔的长音 | 副旋律、钩子 | 任意（电影感） | 无 | 未验证 |
| **非洲** | | | | | |
| `kora` | 二十一弦竖琴鲁特，流水般的琶音 | 推动、钩子 | 曼丁语族、英、法；中、韩当音色 | 无 | 未验证（词库已收） |
| `mbira` | 拇指琴，金属片拨奏，带蜂鸣的颗粒 | 推动、钩子 | 任意 | 注意语境（绍纳人的祭祖仪式里用） | 未验证（词库已收） |
| `balafon` | 木琴，葫芦共鸣带嗡响 | 推动、钩子 | 任意 | 无 | 未验证（词库已收） |
| `talking drum` | 腋下夹鼓，挤压出变化的音高，像说话 | 钩子、推动 | 约鲁巴语等；任意当节奏 | 无 | 未验证（词库已收） |
| `guembri` | 三弦低音鲁特，木头味重的低音固定型 | 稳律动 | 任意 | 慎用（格纳瓦的通宵疗愈仪式以它为核心） | 未验证 |
| **欧洲** | | | | | |
| `uilleann pipes` | 爱尔兰风笛，持续音管托着柔和的旋律 | 钩子、铺和声 | 英、爱尔兰语；任意 | 无 | 未验证 |
| `nyckelharpa` | 键子提琴，共鸣弦让每个音带一圈回响 | 副旋律、黏合 | 任意（北欧色彩） | 无 | 未验证 |
| `hurdy-gurdy` | 手摇轮擦弦，持续音加嗡嗡的节奏蜂鸣 | 黏合、推动 | 任意（中世纪、暗黑民谣） | 无 | 未验证 |
| `cimbalom` | 东欧大扬琴，比扬琴低、厚 | 推动、钩子 | 任意（华语歌用 yangqin 更顺） | 无 | 未验证 |
| **拉美与加勒比** | | | | | |
| `charango` | 十弦小拨弦，高而亮的颤音 | 推动、钩子 | 西班牙语、克丘亚语；任意当音色 | 无 | 未验证 |
| `quena` | 安第斯竖笛，气声、高亢 | 钩子 | 任意 | 无 | 未验证 |
| `bandoneon` | 探戈手风琴，叹息般的长音和断奏 | 钩子、铺和声 | 西班牙语；任意（探戈色彩） | 无 | 未验证 |
| `steel pan` | 钢鼓，明亮带金属泛音 | 钩子 | 任意（加勒比色彩） | 无 | 未验证（词库已收） |
| **东南亚** | | | | | |
| `gamelan metallophones` | 青铜排琴，交错的闪烁音型，调律和西方不同 | 推动、黏合 | 任意 | 注意语境（巴厘岛甘美兰常在寺庙仪式里演奏） | 未验证 |
| `angklung` | 竹摇琴，摇出来的沙啦颤音 | 黏合、钩子 | 任意 | 无 | 未验证 |
| `khene` | 竹排笙，持续和声加律动 | 铺和声、推动 | 老挝语、泰语；中可（笙的远亲） | 无 | 未验证 |
| **大洋洲** | | | | | |
| `didgeridoo` | 长木管，低沉的持续音加循环换气的律动 | 铺和声、推动 | 任意 | 慎用（澳大利亚原住民的仪式乐器，部分社群对演奏者有限制） | 未验证（它也是持续音：用了就算和声色彩） |

## 5. 和声色彩（可选，B 档最多一种）
- 只是可选的颜色，不是要求。A 档不用；B 档最多选一种；不选也行。
- 写成 Style 里的**一个自然短语**，一般接在流派句的调后面，例如 `at 108 BPM in B-flat major with a borrowed minor iv in the chorus`；结尾类的放情绪句末尾。只写在 ① 里到不了 Suno。不再另写进段落提示：同一条指令写两处，分不清是哪一处起的作用。
- **不改调**：① 和 Style 只写一个调。颜色不能和调冲突（小调歌不选 `borrowed-iv`、`flat-seven`，它们在小调里本来就是调内和弦）。
- **不替换流派模板的 `harmony_hint`**：颜色叠在 harmony_hint 上；harmony_hint 已经含有这种手法时不再选。
- **名额只有一个**：`form-catalog.md` 的末段转调（F22）、本文件和 `descriptors-extra.md` 里的持续音写法（drone、pedal tone、tanpura、didgeridoo）都占这一个名额，用了其中一种就不再加别的。
- **卡里注明**：Style 小节加一行 `<!-- harmony_color: <id> -->`，① 也写明。设计稿第 6 章的和声检查 H1 据此把对应的借用和弦算作调内。
- **停手规则**：说不出这首歌为什么需要这个颜色，就不加（来源：工具包 mc-harmony 的重配和声表最后一步）。
- Suno 会不会照做没有验证：`status: assumption`。
- **要锁定和弦走硬控制通道**（2026-11-17 升级，用户定 D2：现在进流程）：MIDI 起歌官方确认是桌面网页、Simple 模式、Pro/Premier（help 14594177）；默认走 v6.1，网页界面待核，若界面只给 wild，按 `references/model-routing.md` 停下问用户。和声计划写进 `02_brief/harmony-plan.yaml`，用 `sp.py midi` 生成 .mid 与预听 WAV，见 `references/theory/harmony-midi.md`。教会调式与转调在 MIDI 里可以写；Style 默认不写，用户要求时才写（D1）。

| id | 手法 | 听起来 | Style 短语 | 适合 | 不和什么同用 | 来源 |
|---|---|---|---|---|---|---|
| `borrowed-iv` | 大调里借同主音小调的 iv | 明亮里一阵阴影、怅惘 | `with a borrowed minor iv in the chorus` | 大调抒情、city pop、民谣 | 小调歌 | mc-harmony §6；B 笔记 3.3 |
| `descending-bass` | 低音一级一级往下走 | 叹气、往回看 | `over a stepwise descending bass line` | 抒情、民谣、灵魂 | 低频已经是固定音型（两条线打架） | mc-progressions §4；B 笔记 3.3 |
| `pedal` | 低音钉在一个音上，上面照常换和弦 | 又紧又稳 | `over a pedal-tone bass` | 民族乐器融合、电影感、前奏 | harmony_hint 已经写了持续音（例如 `dongbei-shaman-orchestral-trap` 的低音 E）；乐器句里已经有 tanpura、didgeridoo、drone 这类持续音 | mc-harmony §6；mc-texture-layering §4.6 |
| `mode-switch` | 末段同主音大小调切换：主音不变，不是转调 | 最后一遍副歌转亮（或转暗），比升调克制 | `with the final chorus brightening to the parallel major` | 小调抒情、叙事歌的收尾 | 已经选了末段升调（`form-catalog.md` 的末段转调）；Suno 可能把它做成整体转调，或者忽略 | B 笔记 3.3 |
| `flat-seven` | 大调里借一个降七级大三和弦 | 摇滚、民谣式的开阔和粗粝 | `with a flat-seven chord lifting into each chorus` | 摇滚、民谣摇滚、颂歌式流行 | 小调歌 | B 笔记 3.3 |
| `unresolved-sus` | 结尾停在挂留和弦上 | 悬着，没说完 | `ending on an unresolved suspended chord` | 不解决的结尾、梦幻流行 | exclude-catalog“过早淡出”配方里的 `resolved final chord` | mc-harmony §6；B 笔记 3.3 |
| `harmonic-rhythm` | 和弦不换，换得更勤 | 副歌更推，不用更响 | `with faster chord changes in the chorus` | 循环进行的流行、舞曲 | 已经很满的副歌。别用 twice 这个词：它和艺人黑名单里一个“像普通词的名字”同形，预检会报 WARN | mc-progressions §3 |

**只能靠 MIDI 的**（Style 里不写）：副属和弦、三全音代换、经过减和弦、内声部半音线、各种假终止、教会调式、曲中转调。文字提示做不出可靠的结果；走 `sp.py midi`（`references/theory/harmony-midi.md`）。

## 5b. 桥接流派与速度兼容（2026-11-17 升级）
- **桥接流派**：两种难接的流派，找一个两边都通的流派当桥，写成融合的主干或过渡段【社区：SunoForge CORE_01_STYLE §10，Apache-2.0；只取思路】。例：afrobeats 加 house → 经 amapiano；trap 加古典 → 经 orchestral hip-hop；民谣加电子 → 经 folktronica；爵士加嘻哈 → 经 jazz rap / lo-fi hip-hop；摇滚加电子 → 经 big beat / industrial rock。
- **主次比例**：主干 70%、外来 30%；Metal + Jazz、Country + EDM 这类高风险组合先出纯器乐试样【社区：sunohk 手册 12】。
- **速度兼容**：两种流派的常用速度不兼容时，Suno 会把它们平均掉（例如 78 与 174 被做成 120）【社区：coroboros，MIT】。按 `suno-prompting.md` 第 6 节，全曲一个 BPM，在倍速关系里切换，写 `145 BPM half-time` 这类；一个 Style 只写一个 BPM。
- **共享一样东西**：两种流派至少共享速度、音区或唱法中的一样，否则先选桥接流派。

## 6. 写完核对
- [ ] 人声句在最前，不超过 19 个词；流派词不超过 3 个；只有一个 BPM。
- [ ] 乐器句 2–4 件，第一件是签名声音，至少它带了角色动词。
- [ ] 每个外来元素只负责一件事；两种低音只留一个。
- [ ] 新鲜点只有一个，① 里写明了新鲜点、签名声音、hook 载体。
- [ ] 和声色彩最多一种，写成一个短语，`<!-- harmony_color: <id> -->` 和 ① 都写了；没改调，没和 harmony_hint 冲突。
- [ ] 签名声音在 Intro、Outro 的段落提示里点了名，没进歌词正文和括号。
- [ ] Exclude 2–4 项，没排 Style 要求或暗示的东西（trap 暗示 808，folk 暗示吉他）。
- [ ] `sp.py check-input` 没有 ERROR，每条 WARN 已处理或写明理由。

## 7. 808 的替代
作者的旧卡每一张都写了 808，连 trot EDM 和 R&B 也写（设计稿 1.1）。808 不是错，trap 里它就是惯例；问题是它成了不加思考的默认。先跑 `sp.py ledger show --overused`：808 在列表里、用户也没点名要 808 时，按下表换。表里的替代全部未验证。

| 流派（808 常在的位置） | 808 在做什么 | 可以换成（偏离大小） | 换了以后要跟着改 |
|---|---|---|---|
| trap：主歌、副歌的低频主体 | 低频、滑音，兼当底鼓的“轰” | `sub-heavy synth bass with glides`（小，同一角色）；`reese bass`（小，更暗更脏）；`bowed upright bass`（大，偏爵士的 trap）；`low taiko hits` 加一条持续的 sub（大，冲击归 taiko，低频归 sub）；`bass clarinet ostinato`（大） | 乐器句：把 808 那一个短语换成新低频，写上角色（`locks with the kick`、`glides under the hook`）。流派与律动句：留住 half-time、hi-hat 一类 trap 标志，不然会听成别的流派。段落提示：删掉 `808 entry`、`808 slides` 一类写法。Exclude：流派句里还写着 trap 时不排 808（trap 暗示 808，按 exclude-catalog 规则 2 不排，排了也压不过暗示），全靠乐器句；只写 trap、不写 808 时 Suno 会不会自己加，未验证。制作句：换成 upright bass、taiko 时，把俱乐部低频一类词换成房间、大厅一类词 |
| R&B：trap-soul、慢歌下面的长低音 | 低频垫子 | `warm fingerstyle electric bass`（小，neo-soul 惯例）；`upright bass`（小）；`analog synth bass with a soft attack`（小，八十年代 R&B）；`bass clarinet`（大） | 流派句：用户没指定 trap-soul 时写 neo-soul 或 slow jam；律动词换成 pocket、behind-the-beat 一类。乐器句。Exclude 可以加 `808`（exclude-catalog 的 neo-soul 行本来就有）。制作句：俱乐部词换成 small room、tape |
| EDM、舞曲：drop 的低频；trot EDM 的 sliding 808 | drop 的重量和滑音 | `rolling offbeat bass`（小，house 惯例）；`octave disco bass`（小，disco 和 trot 都顺）；`reese bass`（小，偏 drum and bass）；`distorted mid-bass stabs`（中） | 律动句：半速写法换回 four-on-the-floor，或 UK garage 式的 two-step；乐器句；`[Drop - ...]` 的提示里点名新低频。流派句里没有 trap 时，Exclude 可以加 `808` |
| boom bap、lo-fi：808 本来不是惯例 | 常被顺手加进去的现代低频 | `round sampled bass`、`sampled upright bass`（都是惯例，不算偏离） | 乐器句写清是采样贝斯；Exclude 写 `808 slides`（exclude-catalog 的 90s boom bap 行） |
| 管弦 trap、电影感 trap（`dongbei-shaman-orchestral-trap`、`trap-classical-jersey-club-rap` 这类） | 管弦底下的电子低频 | `timpani and a low contrabass section`（大）；`taiko hits`（大）；`low brass ostinato`（大） | 乐器句守 2–4 件：加一件就删一件管弦。制作句：俱乐部低频换成 hall 一类。流派句还写 trap 时同第一行，不排 808 |
| 华语抒情、流行：为“现代感”加的 808 | 现代感的低频 | `soft electric bass`、`fretless bass`、`warm cello bass line`（都是惯例） | 乐器句；Exclude 可以加 `808` |

- 用了“大”的替代，它就是这首唯一的新鲜点：签名声音从同一件里出（例如 bowed upright bass 本身就是签名声音），不再另加一个新鲜点。
- “小”的替代只算小偏离，可以和一个签名声音并存（示例 1）。

## 没收的
| 内容 | 出处 | 为什么没收 |
|---|---|---|
| 签名声音放在整个 Style 的第一位 | 78 包 `style-writing-instructions.md`（Default Formula、Ordering Rules）；工具包 ai-songwriting 同一份文件 | 和“人声在前”冲突，见第 2 节；只作 V4 的可选单变量对照 |
| 有意的最大化融合：角色清楚就可以叠多套不相干的调色板 | 78 包 `instrument-knowledge.md`（Guardrails、Unlikely hybrid） | 和流派词不超过 3 个、乐器 2–4 件冲突；改成“一个主干加一件外来的” |
| 一条 Style 里写两个 BPM 表示两层律动的倍速关系 | regiellis `genre-fusion.md`（民谣加 drum and bass 的示例） | 只写一个 BPM；改成一个数字加 half-time 一类感觉词 |
| Style 里写歌词前提（lyrics about …） | 78 包 `style-writing-instructions.md`（Default Formula） | Style 不写题材；A 笔记第 14 条只建议作单变量试验 |
| 调写成逗号隔开的独立标签（`92 BPM, G major`） | 78 包 `style-writing-instructions.md` 的示例 | 调用自然短语并进流派句（PROMPT-SOP 铁律五） |
| 流派调色板的起手式“808 anchors chorus” | 78 包 `instrument-knowledge.md`（Genre Palette Starters） | 正是 808 默认的来源之一；808 的去留见第 7 节 |
| “原住民、仪式色彩”这一泛类（frame drum、rattles、chant-like percussion） | 78 包 `instrument-knowledge.md` 地区表最后一行 | 把仪式音乐当点缀有文化风险（设计稿 N15）；具体的仪式乐器在第 4 节逐件标注 |
| 带艺人名或歌名的和弦进行名 | 工具包 mc-progressions | 工艺层不写艺人名、歌名 |
| 副属、三全音代换、经过减和弦写进 Style | 工具包 mc-harmony §6–§7 | Style 里写不可靠，只列为“只能靠 MIDI” |
| 末段升半音转调当颜色 | 工具包 mc-modulation；mandopop 词库的 key change up | 属于曲式手法（`form-catalog.md`），而且改调 |
| 尾奏重配和声 | 78 包 `instrument-knowledge.md`（Section Motion 的 Outro） | 文字提示做不到可靠的重配和声；尾奏只取“变薄、拉远” |
| 否定写法和评价词（no drums、epic） | 工具包 music-prompt 的示例 | 否定只进 Exclude，评价词不写 |

## 来源
| 条目 | 上游与文件 | 许可 | 改了什么 |
|---|---|---|---|
| S17 融合公式、融合动词、冲突处理的一部分 | NuNaught/suno-songwriting-skill：`references/instrument-knowledge.md`（Unlikely Fusion Builder、Guardrails）、`references/genre-knowledge.md`（Fusion Guardrails） | Apache-2.0 | 用中文重写；去掉“允许最大化堆叠”；加上工艺层的数量上限；动词只取单词，中文释义自写 |
| S17 分工表、冲突表 | regiellis/suno-songwriter-agent-skill：`references/genre-fusion.md` | MIT（Copyright 2026 Regi Ellis） | 只取“每个影响源负责一件事、先解决冲突”的思路，重写成两张表；双 BPM 的写法改掉 |
| S17 上下层关系 | musegen/music-prompt-skill：`references/genres.md`（Guofeng 一节） | MIT（Copyright 2026 MuseGen） | 只转述“写成上下层关系，平铺可能只挑一套”这一条 |
| S18 签名声音 | NuNaught：`references/style-writing-instructions.md`（Default Formula、Ordering Rules）、`references/instrument-knowledge.md`（Signature hook、Section Motion） | Apache-2.0 | 内容采纳，位置改成乐器句第一件；Intro、Outro 落成段落提示 |
| S18 80/20、一个新鲜点、hook 载体 | regiellis：`references/eighty-twenty.md`、`references/song-matrix.md`、`references/songwriting-craft.md` | MIT | 重写；保留它“80/20 是比喻”的说明 |
| S18 hook 分类、签名 lick 的长度 | Burns 1987（Popular Music 期刊）；BMI 关于签名 lick 的文章。都据 E 笔记第 25 条，BMI 只看过搜索摘要 | 只引用 | 只转述 |
| S19 乐器角色 | NuNaught：`references/instrument-knowledge.md`（Role Vocabulary） | Apache-2.0 | 角色名中文化为 8 种；动词保留单词；用法句自写 |
| 世界乐器 | NuNaught：`references/instrument-knowledge.md`（Global Folk and Regional Instruments）和 A 笔记 3.2 节的乐器清单；jtydhr88/music-composition-skills 的 mc-orchestration（`SKILL.md` §8、`reference-minyue.md`）；本 skill 的 `style-vocab/mandopop-guofeng.md`、`kpop-jpop.md`、`latin-afrobeats.md` | Apache-2.0；MIT（Copyright 2026 Terry Jia）；本 skill | 乐器名是通用名词；音色、角色、语言适配、文化标记是本稿的判断。mc-orchestration 引用的教科书内容没有搬，只用了唢呐难融合、笙是融合剂、胡琴越往高越弱、锣鼓只在起转收点缀这几条常识。geomungo、ajaeng、daegeum、piri、taepyeongso、kkwaenggwari、hulusi、didgeridoo 和“Chinese opera gongs and cymbals”这一写法是本稿补的，上游和词库里都没有 |
| 和声色彩 | jtydhr88 的 mc-harmony（`SKILL.md` §6–§7）、mc-progressions（`SKILL.md` §3–§4）、mc-texture-layering（`SKILL.md` §4.6）；B 笔记 3.3 节；Open Music Theory 的 modal mixture 一章（据 E 笔记第 31 条） | MIT；教学（只引用） | 只取手法名和“一次只加一处、说不出好在哪就退回”的原则；Style 短语和 id 自写 |
| 808 替代 | 本稿自写；参照 `exclude-catalog.md`（neo-soul、90s boom bap、80s synth-pop 三行）和流派模板里 808 的写法 | — | — |
| 示例 1–8 | 本稿自写 | — | 按工艺层写法逐条计数 |
