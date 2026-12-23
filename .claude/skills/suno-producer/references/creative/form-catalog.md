# 曲式与段落手法目录（C3）
> 只在发散层总开关和 `form_catalog` 都 on 时读。
> 用途：用户没指定曲式时，给 B 档换掉输入卡预填的那条段落起伏；每条手法写明怎么做、在 Suno 上怎么写、可靠到哪一步、和工艺层怎么共处。

文中“设计稿”指 2026-11-14 的创意升级设计稿（没有随仓库发布，见 `references/glossary.md`），“E 笔记”是同一批的外部检索记录。

## 怎么用
- **B 档**：C10 的反参照（2b）列出默认骨架以后，从这里挑 1 条当这首的大新鲜点，最多再配 1 条小的，其余守流派惯例。挑了哪条，在 ① 和 brief-creative 里写编号（F01…）；复盘时可以记进账本：`sp.py ledger label <id> form_device=F09`。
- **A 档**：照旧用模板的 `structure` 和输入卡预填的起伏，不读本文件（C2）。
- **用户点名了曲式**（例如“做成 AABA”）：照用户的，本目录的写法当参考。
- **策略卡**：抽到曲式手法一轴的卡（strategy-deck.md）时，按卡上写的 F 编号落地。

## 通用写法（每条都适用）
- 段落名只用 structure-tags.md 目录里有的。末遍副歌也写 `[Chorus - …]`：目录里没有 Final Chorus，同名 `[Chorus]` 复用有助于保持旋律。
- 段落提示 1–2 个，只写和上一段的差别；一段的提示和独立演绎标签合计不超过 3 项。提示写物理动作：谁进谁退、密度、音区、唱法。社区单条报告说标签里的情绪词多半被忽略，soft 可能被唱成耳语（E 笔记第 12 条）。
- 全曲 4–8 处提示就够，放在结构关键点：前奏、预副歌、第一遍副歌、桥段或间奏、末遍副歌、尾奏（78 包的克制规则，社区）。
- 关键的编制事件在 Style 的乐器句或情绪句里再用一个短语说一次，和标签一致。suno-prompting.md 第 2 节允许这两句写编曲走向，mandarin-deadpan-minimal-trap 的停拍就是这样写的（F13）。Style 仍只写一个 BPM，不列段落名，不写否定词。
- 副歌每遍逐字相同（本项目约定，2026-11-14），变化只放在段落提示和编制上。不要用 `[Hook]` 写和副歌文字不同的段：check-input 把 `[Hook]` 和 `[Chorus]` 当同一类比文字，会报“副歌文字不一致”。
- 骨架只管标签，歌词照铁律四写：同段句长规整，两段主歌不同形，括号里的字会被唱出来，不用拟声词凑字。骨架里人声段下面填词；`[Intro]`、器乐段、`[Drop]` 下面不放字；整首以 `[Outro - …]` 加 `[End]` 收。
- 曲式改动会碰到 qc 的两项一票否决。阈值写在模板的 `qc` 里，模板在保留清单里不改，碰到就写进 ① 的风险：
  - `internal_silence_max_s`：默认 1.0 秒（低于 −60 dBFS 算静音），混音和伴奏版都查。只停鼓、人声继续时，混音不算静音，伴奏版却是。mandarin-deadpan-minimal-trap 为它的停拍放到了 3.5 秒，其他模板都是 1.0 秒。办法：停的时候留一层持续音，或者全停不超过 1 秒。
  - `duration_s`：默认 120–360 秒。省段落的手法会让歌变短。
- 评分卡（templates/scorecard.md）有三项按“副歌更大”打分：副歌短时响度高于主歌 ≥1.5 LU、副歌编制比主歌丰富、副歌有和声。手法不能让副歌整体输掉这三项（见 F09、F10）。
- 换流派、换速度仍按 suno-prompting.md 第 6 节的顺序，本目录不重复。Extend、Replace Section 由用户点，或用户另行授权后代点（ego-operator.md 第 4 节）。
- 锁定和弦或旋律只能用 MIDI 起歌，它只在 Simple 模式可用（默认 v6.1，`model-routing.md`）、效果未实测、要用户自己操作（suno-prompting.md 第 8 节），所以本目录不把它当“要稳就走”的退路。中段转调在 Suno 上不稳，只作强提示。

## 每条的格式
- **做法**：怎么做；适合哪些流派；什么时候别用。
- **Suno**：从第一段到 `[End]` 的标签骨架，需要时附 Style 短语。
- **可靠性**：本机实测、社区、教学、未验证；没在本账号用 v6 实测过的都是 `status: assumption`。
- **工艺层**：要守的规则，会碰到的预检、qc、评分卡。
- **来源**：S 编号和上游文件，许可见文末。

## 开头与段落

### F01 hook 开场
- **做法**：第一段就唱一遍副歌。两种开法：全编制直接冲进来；或只用人声加一件乐器，后面的副歌再上全编制。副歌因此多一遍，后面要省一段：第二轮去掉预副歌，或唱完第三遍副歌就收。适合：流行、K-pop、舞曲流行、流行说唱。别用：慢热的叙事歌；hook 不够硬时（最好的东西先用掉，后面只剩重复）；没有副歌的 AABA、分节歌。
- **Suno**：情绪句或制作句可加 `the song opens straight on the chorus`。
```text
[Chorus - voice and piano]
[Verse 1 - band enters]
[Pre-Chorus]
[Chorus - full band]
[Verse 2 - bass and voice]
[Chorus - drums return]
[Outro - voice and piano]
[End]
```
- **可靠性**：手法是社区做法（mc-form §3 的“以副歌开场”、78 包的 Hook First）；Suno 写法未验证，`status: assumption`。用到的标签在高、中两档。
- **工艺层**：开场那遍和后面每遍副歌逐字相同，不唱半遍，也不写成 `[Hook]`。不写 `[Intro]`，正好绕开它“来源不一致”的问题。
- **来源**：S14（78 包 genre-form-tags.md 的 Hook First；工具包 mc-form §3）。

### F02 前奏先放副歌动机
<!-- 2026-11-17：动机就是题眼那一行的节奏，由哪件乐器承担就是这首的单曲签名，见 arrangement-roles.md 的“动机即题眼节奏” -->
- **做法**：前奏 4–8 小节，由一件乐器先奏副歌旋律的头一句；主歌进来时它退下，到副歌才被认出来。适合：抒情、电影感流行、国风（二胡、笛子奏 hook）、K-pop。别用：开口就唱的说唱和舞曲；已经用了 F01；短于 2 分钟的歌。旋律由 Suno 定，文字只能请求，前奏奏出来的不一定就是后面副歌那条。
- **Suno**：乐器句写 `a lone erhu previews the chorus melody in the intro`（乐器换成这首的签名声音）。
```text
[Intro - erhu, chorus melody]
[Verse 1 - erhu out]
[Pre-Chorus]
[Chorus - erhu doubles the vocal]
[Verse 2 - drums out]
[Chorus - full band]
[Outro - erhu, chorus melody]
[End]
```
- **可靠性**：手法是社区做法（mc-form reference §2：前奏里埋一句预告副歌的乐句）；Suno 写法未验证，`status: assumption`。`[Intro]` 来源不一致：前奏没出来时，单变量换成 structure-tags.md 备注里的 `[Short Instrumental Intro]` 试一次。
- **工艺层**：前奏是器乐段，标签下不放字，不用哼唱或 la la 代替乐器。这件乐器算进乐器句的 2–4 件；`fusion_signature` 打开时它就是签名声音，按 C4 写在乐器句第一件。
- **来源**：S14（mc-form reference §2；78 包 song-section-tags.md 的 Opening Motif）。

### F03 没有预副歌
- **做法**：主歌直接进副歌。主歌最后一句把副歌第一句引出来，六要素里至少翻两项（例如主歌低音区碎句，副歌高音区长音）。上游作者的歌词语料（非说唱 3618 首）里，有预副歌的只有约四分之一，有桥段的约三分之一，两样都不写也是常态。适合：摇滚、民谣、乡村、R&B、独立流行、说唱。别用：用户指定的大副歌式华语流行或 K-pop（预副歌是惯例）；主歌和副歌落在同一音区时。
- **Suno**：情绪句可写 `low talky verses that jump straight into a high, open chorus`。
```text
[Intro]
[Verse 1 - low register, bass and voice]
[Chorus - higher register, full drums]
[Verse 2 - bass and voice]
[Chorus]
[Guitar Solo]
[Chorus - harmonies added]
[Outro - bass and voice]
[End]
```
- **可靠性**：手法有语料支持（社区：lw-structure 的统计）；Suno 写法未验证，`status: assumption`。
- **工艺层**：副歌逐字；`[Guitar Solo]` 下不放字。
- **来源**：S14（lw-structure SKILL §3.3、reference §1.7 和按年代的语料表）；S16（mc-form §4）。

### F04 第二主歌变形（含主歌去鼓）
- **做法**：第二主歌不照抄第一主歌的编制：第一主歌已经满，第二主歌就减；第一主歌很空，第二主歌就加，或者换鼓型。另一种是第一主歌直接去鼓，鼓留到第一遍副歌才进。判据不是加还是减，是两段必须不一样。适合：几乎所有有主歌的流派。别用：靠同一循环推进的 house、techno（第二遍原样是风格的一部分，换一层 hat 或 pad 就够）。
- **Suno**：乐器句写 `piano and voice alone in the first verse, drums entering at the first chorus`。
```text
[Intro]
[Verse 1 - drumless, piano and voice]
[Chorus - drums enter]
[Verse 2 - new drum pattern]
[Chorus]
[Bridge - higher register]
[Chorus - strings enter]
[Outro - piano and voice]
[End]
```
- **可靠性**：手法是社区做法（mc-arrangement-arch §6，“更空”和“更满”两种说法并排给出）；`drumless` 是 _common.md 收的律动词；Suno 写法未验证，`status: assumption`。
- **工艺层**：Style 不写 no drums，写 `drumless` 或写鼓从哪里进；Exclude 不写 drums（副歌要鼓）。减法落在主歌，不在桥段。上游另一个做法“第二主歌第一小节只剩人声”不收：伴奏版会出现约一小节静音。
- **来源**：S14、S15（mc-arrangement-arch §6；mc-form reference §2；78 包 genre-form-tags.md 的 Second Verse Switch-Up）。

### F05 通谱式主歌
- **做法**：每段主歌换新的句式往前走，不回到上一段主歌的旋律；副歌保留，当全曲的锚。连副歌也不要的全曲通谱，只用在线性叙事和长篇上。适合：叙事歌、艺术流行、影视歌曲、唱作人。别用：舞曲和靠重复取胜的流行；hook 弱的时候。
- **Suno**：旋律由 Suno 定，只能靠“段落形状不同、提示不同”去推：每段主歌的行数、句长、押的辙都不一样，提示写不同的音区或唱法。
```text
[Intro]
[Verse 1 - low register, legato]
[Chorus - full band]
[Verse 2 - higher register, staccato]
[Chorus]
[Verse 3 - spoken word, bass only]
[Chorus - harmonies added]
[Outro - bass only]
[End]
```
- **可靠性**：手法是社区资料里的成熟形式（lw-structure reference §1.5 的通体）；Suno 会不会给每段新旋律未验证，`status: assumption`。念白段的写法见 F06。
- **工艺层**：三段主歌自然满足“不同形”，同一段之内句长和韵仍要规整（铁律四）；副歌逐字；用了念白段，Style 也要写 spoken word。
- **来源**：S14（lw-structure reference §1.5；78 包 formal-development-tags.md 的 Development）。

### F06 念白插段
- **做法**：在桥段（或前奏、某段主歌之前）插 2–4 行念白，用唱法的对比代替编曲的减法，伴奏照常走。适合：说唱、独白式抒情、韩语和华语流行、带人声的电子。别用：全曲本来就是念白式说唱；用户要纯演唱时。
- **Suno**：情绪句写 `a spoken-word bridge over the full groove`。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus - full band]
[Verse 2]
[Chorus]
[Bridge - spoken word]
[Chorus - harmonies added]
[Outro - dead stop]
[End]
```
- **可靠性**：structure-tags.md 把演绎标签评为中，裸 `[Spoken Word]` 有 10 次以上失败记录，Style 里同时写 spoken word 才稳。本机 trap 模板里 `[Spoken]` 标出的短喊词唱出来了（模板 evidence），整段念白没测过；`status: assumption`。
- **工艺层**：念白也是歌词：数字写成文字，一段一种语言，括号里不放舞台指示。伴奏不停，免得出静音。
- **来源**：S14（mc-form §3 的朗读式前段；78 包 lyric-tag-knowledge.md 把演绎提示嵌进段落标签的写法）。

## 副歌与高潮

### F07 后副歌（尾声型、高潮型）
- **做法**：副歌唱完接一小段，通常不超过 8 小节。
  - 尾声型：副歌已经收住，后面拖个尾巴，把标题最后两三个字变成重复的口号，能量往下走，接回主歌。
  - 高潮型（E 笔记里叫颂歌型）：最高点落在后副歌上；副歌把能量推上去，后副歌放出来，例如 EDM 流行的 drop。
  - 2010–2015 年的 1335 首 Top-40 里约 13.3% 有后副歌（MTO 2022，两型合计）。适合：尾声型——流行、独立流行、R&B；高潮型——EDM 流行、K-pop、未来贝斯。别用：副歌已经 8 行以上；叙事民谣；同一首已经有 dance break（F11）或硬 drop。
- **Suno**：尾声型最稳的是“附着式”：口号写成副歌的最后两行，每遍逐字相同，代价是 Suno 不一定把它唱成另一段。要独立成段时用 `[Post-Chorus]`：
```text
[Intro]
[Verse 1]
[Chorus - full band]
[Post-Chorus - drums thin out]
[Verse 2]
[Chorus]
[Post-Chorus - drums thin out]
[Bridge - lower register]
[Chorus]
[Outro - voice and bass]
[End]
```
  高潮型放在电子流派里，用 `[Build]`、`[Drop]`：
```text
[Intro - filtered synths]
[Verse 1]
[Build - snare roll]
[Chorus]
[Drop - synth lead]
[Verse 2 - filtered synths]
[Build]
[Chorus]
[Drop - synth lead, heavier bass]
[Outro - filtered synths]
[End]
```
- **可靠性**：手法有教学来源（MTO 2022）；`[Post-Chorus]` 低（测试少），`[Build]`、`[Drop]` 中（一份 v6 文章称只在电子流派里成立）；Suno 写法未验证，`status: assumption`。
- **工艺层**：口号必须是真词，不用 la la、oh oh（铁律四）；后副歌每遍文字相同；不写成 `[Hook]`；`[Drop]` 是器乐段，下面不放字。
- **来源**：S14（MTO 2022 https://mtosmt.org/ojs/index.php/mto/article/view/809 ；78 包 song-section-tags.md 的 Post-Chorus、genre-form-tags.md 的 Main Drop）。

### F08 双副歌
- **做法**：副歌连唱两遍，第二遍加一层（换鼓型、加和声、加一条对位旋律），通常放在最后。有双副歌的歌常常不需要桥段。适合：流行、摇滚、乡村、福音、流行朋克。别用：副歌很长（中文每行十几个字、8 行以上）；全曲已经超过 4 分钟。
- **Suno**：
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus]
[Verse 2 - bass and voice]
[Pre-Chorus]
[Chorus - full band]
[Chorus - double-time drums, harmonies]
[Outro - bass and voice]
[End]
```
- **可靠性**：手法有教学来源（Davis 的说法，经 lw-structure reference §1.7 转述）；连着两段 `[Chorus]` 会不会被编得不同，未验证，`status: assumption`。
- **工艺层**：两遍各写成一个 `[Chorus]` 段，文字和其他副歌逐字相同。不要在一个副歌段里把词写两遍（那一段就和别的副歌不同了，check-input 会报），也不写 (x2)。
- **来源**：S14（lw-structure reference §1.7）。

### F09 回来更大（先落后起）
- **做法**：先真的落下，再回来。最稳的配法是落差副歌：某一遍副歌突然只剩人声和一件乐器，下一遍再全部回来。回来时写清加了什么：合唱进来、鼓换倍速、一条新的对位旋律。“更大”不等于“最满”：上游统计里编制最密的段落正好是最高潮的只有 42%（上游自己标为挂起），音区和律动也能让它变大。适合：流行、抒情、摇滚、福音、J-pop。别用：已经用了 F08；dub、minimal techno 这类平的流派。
- **Suno**：情绪句写 `a hushed piano chorus before the last chorus returns with a full choir`。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus - full band]
[Verse 2]
[Pre-Chorus]
[Chorus]
[Bridge - double-time drums]
[Chorus - voice and piano]
[Chorus - choir enters]
[Outro - piano]
[End]
```
- **可靠性**：手法是社区和教学都有的做法（mc-form 的落差副歌、78 包的 Return Bigger、mc-development §7.4）；Suno 写法未验证，`status: assumption`。layered harmonies 在 vocal-tags.md 里是不稳定的词，这里写 choir。
- **工艺层**：几遍副歌逐字相同。不写 biggest、fullest 这类笼统的“最大”：C14 会把它们和输入卡预填的那句归成一类；写具体加了什么。减法落在副歌上，不在桥段。评分卡的“副歌编制比主歌丰富”按其他几遍副歌听，落差那一遍是设计，在 ① 写明。
- **来源**：S14（mc-form §1、reference §2；78 包 formal-development-tags.md 的 Return Bigger；mc-development §7.4）。

### F10 反向起伏：副歌比主歌静
- **做法**：主歌密、推得紧（说唱、碎鼓），副歌反而“动得少”：鼓换半速、长音、铺底撑开，句子变少变长。静的是律动和句子，不是音量。适合：trip-hop、另类 R&B、emo rap、独立流行、梦幻流行。别用：体育场式颂歌、节庆舞曲、K-pop 舞曲；用户点名要“燃”的副歌时。
- **Suno**（完整示例，Exclude 写 `trap hi-hats, EDM drop, gang vocals`；10 个短语，458 字符，人声句 14 个词）：
```text
Low and husky Mandarin male baritone vocal, talk-rap verses and long held chorus notes. Alternative R&B and trip-hop at 88 BPM with a heavy swung groove. Dusty breakbeat drums and deep round bass driving the verses, a detuned Rhodes and warm synth pads holding the chorus. Brooding and tender, dense busy verses that settle into a slow, open half-time chorus. Late-90s sampler production in a small dark room with the vocal dry and upfront, wide stereo pads.
```
```text
[Intro - breakbeat drums]
[Verse 1 - rap, busy drums]
[Chorus - half-time, held notes]
[Verse 2 - full drums]
[Chorus]
[Bridge - rap, double-time]
[Chorus - harmonies added]
[Outro - pads and bass]
[End]
```
- **可靠性**：手法是社区做法（mc-form reference §3：人声和编曲同时拉满是生成模型的默认，错开是拉开差异的手段）；Suno 默认把副歌往“更大”拉，这样写能不能扳过来未验证，`status: assumption`。
- **工艺层**：副歌逐字。评分卡按“副歌更大”打分（短时响度高于主歌 ≥1.5 LU、编制比主歌丰富、有和声），所以副歌不撤乐器、不压音量，只减律动和句数，并把铺底和和声放进去；真把副歌做轻的版本不收（见“没收的”）。Style 不写 no drums；副歌想轻时写 held notes，不写 whisper（structure-tags.md：容易把整首带成气声；vocal-tags.md：会拉低整首能量）。
- **来源**：S16（mc-form reference §3；iZotope 的段落对比文章）；S15。

### F11 K-pop 的 dance break
- **做法**：最后一遍副歌前（或桥段的位置）放一段给编舞的器乐段：鼓和贝斯推到前面，常换一种律动，没有主唱，之后硬切回副歌。适合：K-pop、J-pop 偶像、舞曲流行、EDM 流行。别用：抒情、民谣、以人声为中心的歌；短于 2:30 的歌。
- **Suno**：情绪句写 `a heavy drum-led dance break before the last chorus`。换律动或速度仍按 suno-prompting.md 第 6 节，全曲同一个 BPM、倍速或半速切换最稳。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus]
[Verse 2 - rap]
[Pre-Chorus]
[Chorus]
[Instrumental Break - dance break, heavy drums]
[Chorus - full band]
[Outro - dead stop]
[End]
```
- **可靠性**：手法有教学来源（Robin Frederick 的 K-pop 写作文章）；`[Instrumental Break]` 中到高，dance break 当提示未验证；没有歌词的段落可能被拉长或循环上一段（structure-tags.md）；`status: assumption`。
- **工艺层**：器乐段标签下不放字；只写一个 BPM，流派词不超过 3 个。K-pop 常用英文 hook，但一段只用一种语言，多语言只在用户要求或曲风惯例时用（铁律三）。
- **来源**：S14（https://robinfrederick.com/how-to-write-a-k-pop-song/ ；E 笔记第 24 条）。

## 打断与转折

### F12 假结尾
- **做法**：歌像要结束了，最后一个和弦响着、停住，然后再回来唱最后一遍副歌或一段尾声。适合：摇滚、灵魂、福音、流行朋克、带现场感的流行、喜剧歌。别用：DJ 要接的舞曲、氛围音乐；短于 2:30 的歌；结尾已经用了 F17–F19（两个结尾手法会打架）。
- **Suno**：单次生成只能当提示：
```text
[Intro]
[Verse 1]
[Chorus]
[Verse 2 - bass and voice]
[Chorus - full band]
[Break - beat stops, final chord rings]
[Chorus - drums back, harmonies]
[Outro - dead stop]
[End]
```
  更像真结束的做法是 Extend：先生成到 `[Outro - dead stop]` 加 `[End]`，再从结尾 Extend，续写的词以 `[Continue]` 开头，后面接 `[Chorus - …]`、`[Outro - …]`、`[End]`。
- **可靠性**：手法是社区做法（78 包的 Fake Ending）；`[Break]` 中（约一小节），本机只在 trap 停拍上部分验证；Extend 是官方功能，这样用未验证；`status: assumption`。
- **工艺层**：混音里全静超过 1 秒，qc 的 internal_silence 判否决（默认 1.0 秒），所以写 final chord rings，让和弦响着。Extend 由用户点或另行授权；`[End]` 之后可能多出器乐，准备 Crop。
- **来源**：S14（78 包 formal-development-tags.md 的 Fake Ending）；S31。

### F13 计时静默（停拍）
- **做法**：在副歌第一句前、包袱前或标题前，让鼓和低频停一拍到一小节再进；停多久是设计好的，不是空掉了。一首最多三处，多了就不灵。适合：trap 和说唱（本机实测过）、流行、放克、K-pop、摇滚。别用：没有鼓的编制、氛围音乐；dub、minimal techno 这类靠持续律动的；同一首已经有 F12 或 F14。
- **Suno**：停拍段下面放一句短词（转折句或包袱），像 trap 模板那样；只放标签、不放词的停拍没测过。情绪句写 `the beat cutting out before each chorus`（模板写的是 before each punchline）。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Break - beat stops]
[Chorus - full drums]
[Verse 2]
[Pre-Chorus]
[Break - beat stops]
[Chorus]
[Outro - dead stop]
[End]
```
- **可靠性**：`[Break - beat stops]` 部分验证（trap，1 个提示词，三处停拍里一处只从后半句开始停）：见 mandarin-deadpan-minimal-trap.yaml 的 evidence，停住的地方底鼓与 808 掉 40–56 dB、0.9–1.5 秒。别的流派和模板未验证；同一结论还没有两条以上一致记录，按 producer-playbook 第 5 节仍是 `status: assumption`。
- **工艺层**：停拍时人声继续，混音不算静音；伴奏版在那里是静音，超过 1 秒 qc 判否决。mandarin-deadpan-minimal-trap 放到了 3.5 秒，其他模板是 1.0 秒：用别的模板时只停一拍，或写 `[Break - beat stops, pad holds]` 留一层持续音（未验证）。
- **来源**：S31；S14（78 包 genre-form-tags.md 的 Measured Silence、Ma Space）。

### F14 硬切
- **做法**：段落交界不铺垫：没有预副歌、没有 riser、没有过门，下一段直接以完全不同的编制或律动出现。配“进要硬切、出要迂回”：硬切进去，慢慢回来。适合：K-pop、hyperpop、drill、数学摇滚、戏剧化的歌、EDM。别用：民谣、抒情等讲究平滑的流派；全曲已经有 beat switch（换流派的硬切按第 6 节写）。
- **Suno**：情绪句写 `sparse verses that cut straight into a loud chorus`。
```text
[Intro]
[Verse 1 - bass and voice]
[Chorus - sudden full band]
[Verse 2 - bass and voice]
[Chorus]
[Bridge - abrupt switch, distorted synths]
[Pre-Chorus - drums build back]
[Chorus]
[Outro - dead stop]
[End]
```
- **可靠性**：手法是社区做法（78 包的 Hard Cut；mc-development §7.3 的进出不对称）；Suno 默认爱加过门和 riser，硬切写法未验证，`status: assumption`。
- **工艺层**：同一流派里的硬切只改编制；要换流派或速度按 suno-prompting.md 第 6 节（Beat Switch 的写法来源不一致）。Style 不写 no build、no fill。评分卡编曲套有“过渡自然”一项，试听题要按“这是设计好的硬切”来问。
- **来源**：S14（78 包 formal-development-tags.md 的 Hard Cut；mc-development §7.3）。

### F15 半速转换
- **做法**：BPM 不变，鼓改成半速感，段落一下子变重变慢；反过来倍速感让段落变急。常放在副歌、桥段或末遍副歌。适合：trap、金属和金属核、dubstep、摇滚、流行说唱、未来贝斯。别用：60–75 BPM 的慢歌再半速会拖成一团（这一档还有被翻倍的报告）；靠四踩一直推的 house（breakdown 除外）。
- **Suno**：流派句写 `at 140 BPM with a driving beat that drops to half-time in the chorus`。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus - half-time, heavier]
[Verse 2]
[Pre-Chorus]
[Chorus]
[Bridge - double-time drums]
[Chorus - half-time]
[Outro - bass only]
[End]
```
- **可靠性**：half-time 是 _common.md 收的律动词，double-time 出现在 suno-prompting.md 第 6 节的写法里；trap 模板写的是全曲 half-time bounce，实测速度对（模板 evidence），半速感本身没有单独核对；段中切换未验证，`status: assumption`。
- **工艺层**：Style 只写一个 BPM（写两个会触发“多个速度”提醒）；qc 的速度检查认半速和倍速候选，只报警告。
- **来源**：S14（78 包 movement-energy-tags.md 的 Half-Time Shift、Double-Time Lift）。

### F16 桥段换视角
- **做法**：桥段从第一句就不一样，三种翻法选一：换人称（一直写“我”，就转向对“你”说，或从“我”到“我们”）；换时间（一直写现在，就回到过去或写将来）；换焦点（一直在概括，就给一个能拍成照片的画面，反之亦然）。桥段约主歌一半长，用主歌、副歌没用过的韵（中文换辙）。音乐上靠音区或律动拉开，不默认做减法。适合：几乎所有有桥段的流派，叙事和抒情最明显。别用：说唱常常不写桥段；全曲已经在换视角（例如对唱）。
- **Suno**：
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus]
[Verse 2]
[Pre-Chorus]
[Chorus - full band]
[Bridge - low register, staccato]
[Chorus]
[Outro - piano]
[End]
```
- **可靠性**：手法有教学来源（Davis 的三种翻转、Pattison 的“桥段第一句就要不同”、Berklee 的视角）；`[Bridge]` 中，常被当主歌处理；`status: assumption`。
- **工艺层**：桥段的行数、句长、韵都和主歌不同，Suno 才不容易把它唱成第三段主歌。之后的副歌照旧逐字，靠桥段让它“变色”。换人称是“我对你说”，不是改写成第三人称的小故事，歌词尺度照旧。
- **来源**：S14、S9（lw-structure reference §2.5、§5；https://www.patpattison.com/pov ）。

## 收尾

### F17 动机回归
<!-- 2026-11-17：连续最多三次，第三次换乐器或换八度；全曲至少三次、最后一次变形，见 arrangement-roles.md -->
- **做法**：一个短的非人声动机（三四个音的 riff，或一个音色）在前奏出现，再在 2–3 个不均匀的位置回来（例如第一遍副歌后、尾奏），最后一次换一点：换八度、换音色或拉长。尾奏的循环音型也可以直接从 hook 缩出来。适合：所有流派，流行、电影感、国风、电子尤其常用。别用：编曲已经很满、主奏线太多；同一首已经用了 F02（两条动机会抢）。
- **Suno**：乐器句写 `a music box motif opens the song and returns in the outro`。
```text
[Intro - music box motif]
[Verse 1]
[Chorus]
[Melodic Interlude - music box]
[Verse 2]
[Chorus - full band]
[Bridge - higher register]
[Chorus]
[Outro - music box motif, lower octave]
[End]
```
- **可靠性**：手法是社区做法（mc-arrangement-arch §7 器乐 hook 的布局；78 包的 Motif Return）；Suno 能不能在尾奏奏回同一条动机未验证，`status: assumption`；`[Melodic Interlude]` 中到高。
- **工艺层**：动机是乐器，不用哼唱代替；人声句仍在 Style 最前，这件乐器写在乐器句第一件（`fusion_signature` 打开时它就是 C4 的签名声音）。
- **来源**：S14、S18（mc-arrangement-arch §7；mc-development §7.5；78 包 formal-development-tags.md 的 Motif Return）。

### F18 不解决的结尾
- **做法**：结尾不落回主和弦：停在挂留和弦、属和弦或半句上；歌词最后落在一个没回答的问题或没做完的动作上。适合：艺术流行、独立、氛围、电影感、emo、爵士、悲歌。别用：颂歌、庆典、舞曲；歌词的走向是“解决了”时（词曲打架）。
- **Suno**：情绪句写 `ending on an unresolved suspended chord`。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus]
[Verse 2 - bass and voice]
[Pre-Chorus]
[Chorus - strings enter]
[Bridge]
[Chorus]
[Outro - unresolved, hanging chord]
[End]
```
- **可靠性**：手法是社区做法（78 包的 Unresolved Ending；lw-structure 的开放式闭合）；Suno 选不选那个和弦管不住，只作强提示，`status: assumption`。
- **工艺层**：仍以 `[Outro - …]` 加 `[End]` 收。Exclude 不写 unresolved ending（exclude-catalog 的“过早淡出”配方会写它，两个配方不同时用）；`[End]` 后多出器乐用 Crop。只是终止方式时不算和声色彩；写成借用和弦就算 C4 的那一种色彩。
- **来源**：S14（78 包 formal-development-tags.md 的 Unresolved Ending；lw-structure reference §6.4）。

### F19 尾奏重配和声
- **做法**：尾奏把 hook 旋律或前奏动机再奏一次，下面换成不同的和弦（更暗、更亮，或一个持续低音），让同一句旋律换了颜色。适合：抒情、电影感流行、爵士流行、国风、独立。别用：这首已经用了别的和声色彩（C4：最多一种）；hook 旋律在 Suno 里还没稳定出现时。
- **Suno**：情绪句写 `the outro restates the hook on solo piano over darker chords`。
```text
[Intro - piano]
[Verse 1]
[Pre-Chorus]
[Chorus - full band]
[Verse 2]
[Pre-Chorus]
[Chorus]
[Outro - solo piano, darker chords]
[End]
```
- **可靠性**：只作强提示：Suno 管不住和弦；锁定和弦只能 MIDI 起歌，而它只在 Simple 模式可用、效果未实测、要用户自己操作（suno-prompting.md 第 8 节），不当退路；`status: assumption`。
- **工艺层**：算这首的那一种和声色彩（C4：写成 Style 里的一个自然短语，不改调，不替换模板的 `harmony_hint`）。设计稿第 6 章的 H1 把写明的借用和弦算作调内。
- **来源**：S14（78 包 instrument-knowledge.md 的 Section Motion：尾奏让签名声音变薄、延迟或重配和声）。

## 整体形式

### F20 AABA
- **做法**：三段 A（同一条旋律，每段在同一位置唱标题）、一段对比的 B（桥段），再回到 A。B 从第一句就不同，最后一句把人送回 A；最后一个 A 可以多两行做成高潮，也可以反过来收成最静的一段。整首讲同一个时刻、同一个视角、同一个场景。适合：爵士标准曲式、老派流行、时代曲、唱作人抒情、音乐剧。别用：舞曲、说唱、需要大副歌的流行；歌词要跳时间或换场景时（改用 F21）。
- **Suno**：
```text
[Intro - piano]
[Verse 1]
[Verse 2 - brushed drums enter]
[Bridge - higher register]
[Verse 3 - piano and voice]
[Outro - piano]
[End]
```
- **可靠性**：手法有教学来源（Open Music Theory 的 AABA 一章；Davis、Pattison）；Suno 会不会给三个 A 同一条旋律未验证，`status: assumption`。
- **工艺层**：没有副歌，“副歌逐字相同”“标题在副歌出现两次”没有对象；标题放在每个 A 的同一位置（首行或末行），那一行每次逐字相同。A 段之间仍满足“两段主歌不同形”：行数相同，每段至少一行字数不同（换头或换尾），同段之内句长和韵照旧规整。不要把 A 标成 `[Chorus]`。`[Bridge]` 常被当主歌，B 段的行数、句长、韵都要和 A 不同。
- **来源**：S14（lw-structure reference §1.3；Open Music Theory 7.5 https://human.libretexts.org/Bookshelves/Music/Music_Theory/Open_Music_Theory_2e_(Gotham_et_al.)/07%3A_Popular_Music/7.05%3A_AABA_Form_and_Strophic_Form ）。

### F21 分节歌
- **做法**：每段同一条旋律、不同的词，没有副歌，可以也没有桥段；每段末尾可以有一行固定的叠句，标题放在里面。起伏全靠编制逐段变化：一段加一件乐器，最后一段再撤回去。适合：民谣、叙事歌、赞美诗、蓝调、乡村叙事、童谣。别用：舞曲；超过 4–5 段（旋律最容易变成单调的节奏引擎）；短于 2 分钟的歌（qc 默认时长下限是 120 秒）。
- **Suno**（完整示例，Exclude 写 `electric guitar, heavy drums, polished pop`；11 个短语，482 字符，人声句 12 个词）：
```text
Plain and weathered Mandarin male baritone vocal, unhurried storytelling with clear diction. Northern Chinese folk ballad at 76 BPM with a slow, steady pulse. Fingerpicked acoustic guitar carries every verse, upright bass enters in the second verse, a lone cello in the third. Wistful and solemn, each verse adding one instrument before the last verse falls back to guitar and voice. Dry analog recording in a small wooden room with the vocal close and forward, narrow stereo image.
```
```text
[Intro - fingerpicked guitar]
[Verse 1 - guitar and voice]
[Verse 2 - upright bass enters]
[Verse 3 - cello enters]
[Verse 4 - guitar and voice]
[Outro - guitar]
[End]
```
- **可靠性**：手法有教学来源（Open Music Theory；固定旋律变奏，经 mc-development §6.3 转述）；Suno 写法未验证，`status: assumption`。
- **工艺层**：同 F20：没有副歌；叠句那一行逐字相同；段与段“不同形”靠换头或换尾，行数保持一样。最后一段撤回是收尾处的减法，不在桥段。
- **来源**：S14（lw-structure reference §1.2；mc-development §6.3；Open Music Theory 7.5）。

### F22 末段转调
- **做法**：最后一遍副歌（或尾声）换到新调。最俗的是升半音，它也是生成模型在 epic、final chorus 这类提示下自己会做的默认动作。替代：上行小三度、下行全音（有终曲的分量）、同主音的大小调切换，或者干脆不转调、改编制（多数时候更好，见 F09）。转调在当下的冠军单曲里已经少见（2010–2020 年只有一首；数据分析者的统计，媒体转述），用对了反而是辨识点。适合：抒情、福音、音乐剧、颂歌式流行。别用：说唱、舞曲、极简流派；这首已经用了别的和声色彩；评测期间（见工艺层）。
- **Suno**：调仍按工艺层写在流派句里（如 `at 96 BPM in G minor`，不写 `Key:` 这种冒号标签）；情绪句写 `modulating up a minor third into the last chorus`。
```text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus]
[Verse 2]
[Pre-Chorus]
[Chorus - strings enter]
[Bridge - half-time]
[Chorus - key change up]
[Outro - strings]
[End]
```
  另一条路：从最后一遍副歌之前 Extend，续写时把流派句里的调换成新调（例如 G minor 换成 B-flat minor）。官方说 Extend 可以给新的部分换 Style，能不能转准未验证；Extend 由用户点或另行授权。
- **可靠性**：中段转调在 Suno 上不稳（社区单条报告，E 笔记第 12 条），只作强提示；`status: assumption`。
- **工艺层**：算这首的那一种和声色彩（C4），不再加别的色彩。设计稿第 6 章的 E5 写的是“色彩不改调”，H1 按声明的调算调内比例，转调后的小节会被算成调外：音频验收通过之前，评测卡别用这一条，或者先让 H1 支持按段换调。MIDI 起歌不是退路（第 8 节）。转调理由写进 ①：为什么在这里转。
- **来源**：S14（mc-modulation §4、§6；E 笔记第 12、23 条）。

## 能量曲线（S15，社区说法，当建议，不当规则）
一位社区作者（mc-arrangement-arch）统计 62 首真实多轨：62 首都有能量下降；约七成有一处明显减法（能量跨度 ≥30%；上游表里写的是“36/62 = 70%”，分子分母对不上，只当大概）。
- **怎么标**：在 ① 的段落结构里给每段写一个 0–10 的能量值。只写在 ①，不进 Style，也不进标签。
- **建议**：
  - 数列不要一路不降。只升不降就是一条斜坡。
  - 全曲至少一处回落或减法，可以放在任何一段：主歌去鼓（F04）、副歌前停拍（F13）、某一遍副歌削薄（F09）、尾奏削薄（F17、F19、F21）。**不默认放在桥段**：作者的旧卡只要有桥段，桥段就全是减法（设计稿 1.1）。桥段可以用别的办法拉开（F06、F15、F16）。
  - 最高点不一定是最满的一段，可以靠音区、律动、新的对位旋律变大（F09）。
  - “最高潮之前先回落一下”可以用，不是规则：上游两组数据矛盾（全量 22%，人工标注的 7 首里 5 首）。
  - 结尾选一种，说得出为什么：镜像（把开头的累加倒着撤掉）、逐遍减层（每遍撤一层，以弱收）、淡出（只用在能一直循环下去的收尾素材上，`[Fade Out]`）；干脆收用 `[Outro - dead stop]`。
- **例外**：dub、minimal techno（张力靠声音设计和细微变化，平是风格本身）；很短的歌（广告、片头、短 loop）。持续高密度的舞曲和噪音向作品本来也少有减法。走这些路时在 ① 写一句。
- **示意**（数字只是示意）：

| 写法 | 能量数列 | 回落在哪 |
|---|---|---|
| 输入卡预填 | Intro 2 · V1 3 · PC 5 · C 7 · V2 4 · PC 6 · C 7 · Bridge 3 · C 10 · Outro 2 | 只在桥段；末遍最大 |
| F04 主歌去鼓 | Intro 2 · V1 2 · C 6 · V2 5 · C 7 · Bridge 8 · C 8 · Outro 3 | 第一主歌、尾奏；末遍不比桥段大 |
| F09 先落后起 | … C 7 · Bridge 8 · C 3 · C 9 · Outro 3 | 末遍前那一遍副歌 |
| F21 分节歌 | Intro 1 · V1 2 · V2 4 · V3 6 · V4 2 · Outro 1 | 最后一段主歌 |

## 段落对比六要素（S16）
相邻两段在下面六项里至少两项不同，否则容易被听成同一段；进副歌一次翻几项，段内的小变化只翻一项。先抓上一段开头最有特点的那一项，把它反过来。

| 要素 | 往哪边拉 | 在 Suno 上写在哪 | 管得住吗 |
|---|---|---|---|
| 音区 | 主歌低而窄、副歌高而宽，或反过来 | 段落提示 `low register`、`higher register`；人声句写音域 | 弱：旋律由 Suno 定；未验证 |
| 密度 | 碎句对长音；乐器音符多对少 | 歌词每行的字数和音节；提示 `busy phrasing`、`held notes`、`sparse` | 歌词这一侧管得住；编曲这一侧未验证 |
| 和声节奏 | 和弦换得勤，或一个和弦、一个持续音撑很久 | Style 里一个短语，如 `a single droning chord under the verses` | 弱，只作提示；写持续音就算 C4 的那一种和声色彩 |
| 编制 | 谁进、谁退 | 提示 `drums out`、`strings enter`；乐器句写谁在哪里进 | 中：社区称 v6 会读段落提示；本机 trap 停拍部分验证 |
| 唱法 | 说唱对演唱、气声对胸声、念白 | 提示 `rap`、`belt`、`spoken word`；独立演绎标签（中） | 中；`[Whisper]` 容易带满全曲，falsetto 不稳 |
| 句长 | 长句对短句；预副歌逐句缩短 | 歌词本身 | 强：歌词由 Claude 写 |

- **配套三条**：
  - 人声和编曲的起伏错开：人声收的时候编曲放，人声放的时候编曲收。两边同时拉满是生成模型的默认动作。
  - 预副歌要越来越急，靠逐句截短，不靠加速。
  - 新音色进来之前先留一个空隙（上一句句尾停一下）。Suno 做不做得出未验证。
- **和 PROMPT-SOP 的关系**：Suggestions 里“鼓组、低频、和声密度、人声唱法”四个维度照旧：鼓组、低频属于编制，和声密度属于密度和和声节奏。六要素多出音区和句长两项。
- **来源**：S16（mc-form §4、reference §1–§3；iZotope https://www.izotope.com/en/learn/music-production-tips-to-create-contrast-between-verse-and-chorus ）。

## 和默认骨架的对照
2026-11-17 之前输入卡模板预填的起伏（现在的 `templates/suno-input.md` 只留段落名，下面这串只作历史对照，不要照抄）：

① `[Verse 1 - quiet, close]` → ② `[Pre-Chorus - rising]` → ③ `[Chorus - open, lifted]` → ④ `[Bridge - stripped, exposed]` → ⑤ `[Final Chorus - biggest, layered harmonies]` → ⑥ `[Outro - fade]`

另有一个不带提示的 `[Intro]` 和 `[Verse 2 - new stakes]`。作者的旧卡大多照着它写：有桥段的，④ 全是减法；约一半的 ⑤ 写 biggest 或 fullest，过半的 ② 写 rising 一类（设计稿 1.1）。

| 手法 | 换掉哪一步 | 换成什么 |
|---|---|---|
| F01 hook 开场 | ① 之前的空 `[Intro]` | 先唱一遍副歌，第二轮省掉 ② |
| F02 前奏先放副歌动机 | 空 `[Intro]` | 前奏预告副歌旋律 |
| F03 没有预副歌 | ② | 主歌直接进副歌，靠两项以上的对比 |
| F04 第二主歌变形 | `Verse 2 - new stakes`；减法从 ④ 挪到主歌 | 第二主歌换编制，或第一主歌去鼓 |
| F05 通谱式主歌 | ① 和第二轮的主歌 | 每段主歌新句式、新音区 |
| F06 念白插段 | ④ | 桥段换成念白，伴奏不撤 |
| F07 后副歌 | ③ 之后加一段 | 尾声型的口号，或高潮型的 drop |
| F08 双副歌 | ⑤，常连 ④ 一起省掉 | 末遍副歌唱两遍，第二遍加一层 |
| F09 回来更大 | ④ 和 ⑤ | ④ 改成推高，末遍前加一遍落差副歌，⑤ 写具体加了什么 |
| F10 反向起伏 | ① 和 ③ | 主歌密，副歌动得少 |
| F11 dance break | ④ | 器乐舞段，再硬切回副歌 |
| F12 假结尾 | ⑥ | 假装结束，再回来；收尾干脆 |
| F13 计时静默 | ② | 副歌前停拍 |
| F14 硬切 | ② | 不铺垫直接切，出桥段时再迂回 |
| F15 半速转换 | ③ 或 ④ | 半速或倍速感，不靠加减乐器 |
| F16 桥段换视角 | ④ | 靠词、音区、律动拉开，不做减法 |
| F17 动机回归 | ⑥ | 尾奏收回前奏的动机 |
| F18 不解决的结尾 | ⑥ | 停在悬着的和弦上 |
| F19 尾奏重配和声 | ⑥ | hook 旋律换和弦再奏一次 |
| F20 AABA | ①–⑤ 整条 | 没有副歌，三段 A 夹一段 B |
| F21 分节歌 | ①–⑤ 整条 | 没有副歌和桥段，逐段加减乐器 |
| F22 末段转调 | ⑤ | 不写 biggest，靠换调（只作强提示） |

## 没收的
| 内容 | 出处 | 理由 |
|---|---|---|
| 概念标签当段落名：`[Fake Ending]`、`[Hard Cut]`、`[Measured Silence]`、`[Return Bigger]`、`[Hook First]`、`[Final Surge]`、`[Coda]`、`[Cold Ending]`、`[Refrain]`、`[Opening Motif]` 等 | 78 包各标签文件 | structure-tags.md 不许自造段落名。手法收了，写法改成 `[段落 - 提示]` 里的物理提示 |
| `[Final Chorus]` 段名 | 78 包 lyric-tag-knowledge.md；输入卡模板 | structure-tags.md 的目录里没有；本目录各遍副歌都写 `[Chorus - …]` |
| 末遍副歌改字、改一行 | lw-structure 语料（改字 25%）、Davis、lw-ai-tell-audit 第 8 条 | 和“副歌逐字相同”冲突，2026-11-14 起的本项目约定是保持。变化只放在提示和编制上；“加尾”改成单独的后副歌或尾声（F07、F12） |
| 用 `[Hook]` 写和副歌文字不同的段 | 上游说唱结构的 Final Hook | check-input 把 Hook 和 Chorus 当同一类比文字，会报不一致 |
| 副歌真的比主歌轻（音量低、乐器少） | 反向起伏的常见做法 | 评分卡按“副歌更大”打两项分，会判 0 分；F10 只收“动得少”的版本 |
| 第二主歌第一小节只剩人声；整段无伴奏清唱 | mc-arrangement-arch §6 转述的日式做法 | 伴奏版会出现静音，默认 qc 判否决 |
| “段落不能全是 8 小节的倍数” | mc-arrangement-arch §4.2 | Suno 的小节数标签只是近似，10 以上常被忽略；只能靠歌词行数间接影响，不单列 |
| 先快速填满再删减、照参考曲偷骨架 | mc-arrangement-arch §3–§4 | DAW 里的工作流，Suno 的文字提示落不了地 |
| 一个 Style 里写多段流派、多个 BPM | 多处 | suno-prompting.md 第 6 节已经规定，本目录只引用 |
| 跨流派宏标签（Chant Over Sub Bass 等） | 78 包 hybrid-movement-tags.md | 属于融合，归 C4；宗教仪式类（Qawwali-Style Climax、Devotional Peak、Prayerful Peak）还有 N15 的文化风险 |
| `[Producer Tag Intro]` | 78 包 genre-form-tags.md | 暗示真实制作人的签名，和“不写制作人名”同一类风险 |

## 来源
“78 包”“工具包”是整理资料时的叫法，对应哪个上游见下表和 `references/glossary.md`；上游文件都没有随仓库发布。

| 编号 | 上游与文件 | 许可 | 用在哪 | 改了什么 |
|---|---|---|---|---|
| S14 | 78 包，上游 NuNaught/suno-songwriting-skill：formal-development-tags.md、genre-form-tags.md、movement-energy-tags.md、structure-movement-tags.md、song-section-tags.md、hybrid-movement-tags.md；另参考 lyric-tag-knowledge.md 的克制规则、instrument-knowledge.md 的 Section Motion | Apache-2.0（全文在 `LICENSE-Apache-2.0.txt`） | 手法清单和适用流派：F01、F02、F04–F07、F09、F12–F15、F17–F19；提示放在结构关键点 | 英文释义全部用中文重写，没有整段搬；概念标签不当段落名，改成 `[段落 - 提示]` 的物理提示；去掉 Final Chorus 段名；补上 Suno 写法、可靠性和工艺层关系 |
| S14、S15、S16 | 工具包 01 组，上游 jtydhr88/music-composition-skills：mc-form（SKILL §1–§5、reference §1–§3）、mc-arrangement-arch（SKILL §2–§8、reference §3）、mc-development（§6.3、§7）、mc-modulation（§4、§6）；另有 skillsmp 下载的 mc-arrangement-arch 文本（和工具包版只差几行出处） | MIT；仓库 NOTICE 写明书摘、译文、谱例不在 MIT 范围 | 能量曲线、减法、第二遍、结尾三选一、六要素、落差副歌、以副歌开场、前奏预告句、末段转调的套路警戒 | 只转述方法和判据，没搬书摘、页码引文、歌名；ARR-SPEC 字段换成 Suno 标签骨架；62 首统计当社区证据，并注明上游表里 36/62 和 70% 对不上 |
| S14、S9 | 工具包 04 组，上游 jtydhr88/lyric-writing-skills：lw-structure（SKILL §3–§4、reference §1–§2、§5、§6.4、按年代的语料表） | MIT；同样的 NOTICE 限制 | F03、F05、F08、F16、F18、F20、F21 | 只转述形式的性格、桥段的三种翻转、预副歌和桥段的比例；Pattison、Davis 的原句不搬 |
| S14 | Music Theory Online 2022 的后副歌研究 https://mtosmt.org/ojs/index.php/mto/article/view/809 | 教学，只引统计 | F07 | 只用 13.3% 和两种类型的划分（经 E 笔记第 22 条） |
| S14 | Robin Frederick https://robinfrederick.com/how-to-write-a-k-pop-song/ | 教学，只借思路 | F11 | 没搬文字 |
| S14 | Open Music Theory 7.5（AABA 与分节歌） | 教学，只借思路 | F20、F21 | 没搬文字 |
| S16 | iZotope 的段落对比文章 | 教学，只借思路 | 六要素、F10 | 没搬文字 |
| S31 | 本机 `genre-templates/mandarin-deadpan-minimal-trap.yaml` 的 evidence 一节 | 本机实测 | F13，以及 F06、F15 的参照 | — |
| — | E 笔记第 12 条（pastebin 2026-09-21，社区单条报告）、第 23 条（Tedium、NPR 转述的数据分析） | 社区、个人，只引结论 | 通用写法的“提示写物理动作”，F22 | 没搬文字 |
