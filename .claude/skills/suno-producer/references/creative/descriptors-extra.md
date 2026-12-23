# 扩展描述词（发散层 C8）
> 只在发散层总开关和 `descriptors_extra` 都 on 时读。
> 用途：给情绪、织体、律动和人声多一批可选的物理词，让同一个中文情绪不再每次都译成同一组英文词。

## 0. 怎么用
- 只用于 B 档（和探索轮的 C 档）。A 档卡（`Tier: A`）只用工艺层的 `style-vocab/`，不读本文件（C2）。
- 这是另一份词表。`style-vocab/_common.md` 的情绪表、各流派词库和 check-input 的 quality 组，一个字都不改。
- 写法照旧按 `suno-prompting.md` 第 2 节：情绪句是“两个情绪词 + 一句动态走向”，制作句是“年代或器材 + 空间 + 人声位置 + 宽度”；全框 8–12 个短语，不写否定、评价词。
- 每个词先过 PROMPT-SOP 的“可识别性检验”：它对应得上一种乐器、律动、人声或空间吗？对不上就不用。
- 用量：情绪从下面的路线一或路线二取一条，不混；织体、律动词每首 1–2 个就够，每个都占一个短语位。
- 本文件的词也会进账本。`sp.py ledger show --overused` 报出来的短语，换一个说法再用。
- 全部未在本账号用 v6 实测：`status: assumption`。

## 1. 情绪的扩展列（S23）
同一种情绪给两条不同的制作路线：情绪靠配器、空间和动态做出来，不靠堆形容词。中文情绪名和 `_common.md` 的情绪表一致，原表的英文词见那份文件，这里不重复。每条路线写成一个情绪句短语和一个制作句短语，都可以直接并进 Style；“少见同义词”可以替换原表里的一个词。

**忧伤/感伤**　少见同义词：rueful、forlorn、aching
- 路线一　贴耳独奏（一两件乐器，留长停顿）：情绪句 `rueful and hushed with long pauses between lines`；制作句 `close-mic production in a small dry room`
- 路线二　整队压着（乐队都在，始终不放开）：情绪句 `heavy-hearted, the full band held at half volume to the end`；制作句 `muted live-band recording with the cello tucked under the vocal`

**释然**　少见同义词：unburdened、lightened、settled
- 路线一　慢慢放亮：情绪句 `unburdened, brightening a little with each chorus`；制作句 `warm tape production that slowly widens to full stereo`
- 路线二　律动松开：情绪句 `settled and loose over an easy shuffle that sits back`；制作句 `airy natural room sound with light plate reverb`

**燃/热血**　少见同义词：rousing、rallying、galvanizing
- 路线一　鼓推着走，不靠加速：情绪句 `rousing, live drums pushing ahead of the beat`；制作句 `raw live-room recording with everything doubled and wide in the chorus`
- 路线二　合成器一层层叠：情绪句 `rallying, synth layers stacking into each chorus`；制作句 `sidechained club mix with a heavy sub and bright wide stereo`

**暧昧**　少见同义词：smoldering、slinky、coy
- 路线一　贴近，话留一半：情绪句 `smoldering and close, phrases left hanging`；制作句 `dim small-room mix with the dry vocal right at the ear`
- 路线二　律动牵着走：情绪句 `slinky, a swaying groove that lingers behind the beat`；制作句 `late-night tape warmth with a round low end`

**孤独**　少见同义词：solitary、stranded、adrift
- 路线一　小声源、大空间：情绪句 `solitary, one small sound in a vast space`；制作句 `a distant single instrument in a cavernous hall reverb`
- 路线二　长停顿：情绪句 `stranded, long silences between phrases`；制作句 `bare dry arrangement with room tone audible in the gaps`

**温暖**　少见同义词：glowing、cozy、affectionate
- 路线一　木头和磁带：情绪句 `glowing and close, soft from start to finish`；制作句 `wooden-room acoustic recording with gentle tape warmth`
- 路线二　铜管与和声环绕：情绪句 `affectionate, soft horns and group harmonies wrapped around the vocal`；制作句 `round analog mix with mellow room reverb`

**压抑**　少见同义词：airless、smothering、pent-up
- 路线一　持续音一直压着：情绪句 `pent-up, a low drone that keeps pressing until the very end`；制作句 `dark close mix with the low end swelling and the highs rolled off`。drone 是持续音，按第 2 节开头的规则用
- 路线二　机械循环越收越紧：情绪句 `airless, a mechanical loop that keeps tightening`；制作句 `dry compressed drums in a narrow mono-leaning mix`

**神秘**　少见同义词：uncanny、cryptic、veiled
- 路线一　半埋在混响里：情绪句 `veiled and uncanny, melodies half-buried in reverb`；制作句 `a distant vocal set behind filtered textures`
- 路线二　曲折旋律加稀疏打击：情绪句 `cryptic, a winding melody over sparse hand percussion`；制作句 `dry close percussion against a wide dark reverb`

**俏皮**　少见同义词：impish、sly、puckish
- 路线一　小而亮的声音到处冒：情绪句 `impish, small bright sounds popping around the vocal`；制作句 `crisp dry mix full of short plucked accents`
- 路线二　摇摆，不赶：情绪句 `sly and bouncy at an easy swing`；制作句 `warm close small-band recording`

**庄严**　少见同义词：stately、regal、ceremonial
- 路线一　慢而宽：情绪句 `stately and unhurried, long sustained chords`；制作句 `wide hall reverb with low brass and deep drums spaced far apart`
- 路线二　人声群为主：情绪句 `regal, slow chords carried by massed voices`；制作句 `stone-church acoustics with the lead dry and the group distant`

**绝望**　少见同义词：bereft、harrowing、forsaken
- 路线一　抽空到只剩一个声音：情绪句 `bereft, the arrangement draining away to one voice`；制作句 `an exposed dry vocal over a fading piano`
- 路线二　失真墙压到底：情绪句 `harrowing, a dense distorted wall held to the end`；制作句 `saturated crushed mix with the vocal strained at the top`

**希望**　少见同义词：buoyant、sanguine、heartening
- 路线一　一步步往上：情绪句 `heartening, the melody climbing step by step`；制作句 `airy mix that widens over the course of the song`
- 路线二　律动往前倾：情绪句 `buoyant and forward-leaning over a steady lifting pulse`；制作句 `clean bright production with a driving bass and handclaps`

**愤怒**　少见同义词：seething、irate、incensed
- 路线一　压着的怒：情绪句 `seething and coiled, held tight under the surface`；制作句 `dry close heavily compressed mix with a low distorted bass`
- 路线二　炸开的怒：情绪句 `incensed, hard accents slamming every downbeat`；制作句 `raw overdriven live-room recording`

**平静**　少见同义词：placid、still、unhurried
- 路线一　没有锐利的起音：情绪句 `placid, soft attacks only`；制作句 `low-passed warm mix with sustained pads in a gentle room`
- 路线二　呼吸般的慢脉冲：情绪句 `still and slowly breathing, a pulse you barely notice`；制作句 `open-room acoustic recording with soft natural ambience`

**怀旧**　少见同义词：bygone、reminiscent、homesick
- 路线一　媒介的瑕疵：情绪句 `reminiscent and hazy, slightly warped like an old tape`；制作句 `tape wobble, muffled highs and a soft vinyl crackle`
- 路线二　年代器材：情绪句 `bygone, a period-true arrangement`；制作句 `1980s drum machine and analog synths with gated reverb`

**情绪对**：两个情绪词有张力时才互相加分；意思相同的两个词只算一个信号，白占字符。
- 怀旧 × 希望：回忆里带着往前的劲，`nostalgic and hopeful`
- 暗 × 梦幻：不凶的不安，`brooding and dreamy`
- 快 × 忧伤：快歌配丧气的词，`driving and melancholic`
- 温柔 × 不安：安静的恐惧，`tender and uneasy`
- 俏皮 × 苦涩：笑着说狠话，`playful and bitter`
- 不要叠同义词：`melancholic, sorrowful, mournful` 只是同一个意思说三遍。

## 2. 织体与律动词（46 个）
- 这些词都不在工艺层词库里；ostinato、granular、room tone、sidechain、half-time、swung、vinyl crackle 这类已有的不重复列。
- 持续音（`drone bed`、`pedal tone`、`a low drone`）是和声词。`fusion_signature` 开着时，用了就算这首唯一的和声色彩（`fusion-and-signature.md` 第 5 节，id `pedal`）；关着时，只在所用模板的 `harmony_hint` 已经写了持续音，或所用流派的词库本来就有 drone（`ambient-newage.md`、`classical-film-score.md`）时才用。
- 来源列：“78”＝78 包上游里的术语；“通用”＝通用音乐术语，释义本稿自写。

**织体与编配**
| 词 | 含义 | 适合流派 | 用法短语 | 来源 |
|---|---|---|---|---|
| drone bed | 一两个音一直持续，在底下托住全曲 | 民族融合、氛围、暗黑民谣 | `over a low drone bed` | 78 |
| pedal tone | 低音钉在一个音上，上面的和弦照常换 | 抒情高潮前、电影感、摇滚前奏 | `a pedal-tone bass under shifting chords` | 78 |
| interlocking pattern | 两三件乐器各打一部分，拼成一条完整的律动 | 甘美兰、西非、放克、极简 | `interlocking marimba and guitar patterns` | 78 |
| polyrhythmic layer | 一层不同拍感的打击（例如三对二）叠在主律动上 | 西非、拉丁、数学摇滚 | `a polyrhythmic shaker layer against the kick` | 78 |
| heterophony | 两件乐器同时奏同一条旋律，各加各的装饰 | 东亚传统、阿拉伯、凯尔特 | `erhu and dizi in loose heterophony on the melody` | 通用 |
| hocket | 一条旋律拆给两件乐器，你一个音我一个音 | 实验、甘美兰、极简 | `a hocketed synth line bouncing left and right` | 通用 |
| counterline | 人声长音时动、人声密时停的第二条旋律 | 抒情、室内流行、民谣 | `a cello counterline moving when the vocal holds` | 78 |
| stop-time | 全队只在重拍齐奏，中间空出来给人声 | 布鲁斯、放克、摇滚 | `stop-time band hits under the verse` | 通用 |
| sparse percussion | 只有零星打击，暗示脉冲但不打满 | 民谣、氛围、R&B 主歌 | `sparse hand percussion in the verses` | 78 |
| full rhythm section | 鼓、贝斯、节奏乐器全部进来 | 灵魂、摇滚、流行副歌 | `the full rhythm section arriving at the first chorus` | 78 |
| noise wash | 宽频的噪声、失真或空气声铺成一层 | 后摇、工业、暗黑电子 | `a noise wash swelling under the last chorus` | 78 |
| filtered texture | 整段被滤掉高频或低频，像隔着一堵墙 | EDM 的前奏和 build、梦幻流行 | `a filtered texture opening into the chorus` | 78 |

**演奏声与质感**
| 词 | 含义 | 适合流派 | 用法短语 | 来源 |
|---|---|---|---|---|
| reversed piano | 倒放的钢琴，起音慢、尾巴突然断 | 梦幻流行、氛围、过渡段 | `reversed piano swells between phrases` | 78 |
| finger noise | 换把时手指擦弦的声音，近而真 | 民谣、独唱、低保真 | `audible finger noise on nylon strings` | 78 |
| bow scrape | 弓压弦的粗糙摩擦 | 暗黑民谣、电影、实验 | `a cello bow scrape ending each phrase` | 78 |
| close-mic breath | 贴麦时听得见的呼吸，人声或管乐都行 | 私密抒情、室内民谣 | `close-mic breath on every line` | 78 |
| saturated edge | 轻微过载带来的毛边 | 独立摇滚、低保真、复古灵魂 | `a saturated edge on the drums and bass` | 78 |
| harmonics | 轻触琴弦得到的铃声般泛音 | 民谣、后摇、电影 | `glassy guitar harmonics in the intro` | 通用 |
| col legno | 用弓杆敲弦，干、脆、像木头 | 电影、现代古典、暗黑 | `col legno strings ticking under the verse` | 通用 |
| ghost notes | 军鼓上很轻的装饰音，让律动发“活” | 放克、灵魂、R&B、爵士 | `ghost-note snare in the verses` | 通用 |
| cross-stick | 鼓棒横搭在鼓边敲出的轻脆“咔” | 抒情、波萨诺瓦、R&B 主歌 | `a cross-stick snare in the verses` | 通用 |
| body percussion | 拍手、拍腿、跺脚拼成的打击 | 民谣、合唱流行、儿歌 | `body percussion and stomps carrying the beat` | 78 |

**空间与媒介**
| 词 | 含义 | 适合流派 | 用法短语 | 来源 |
|---|---|---|---|---|
| live-room bleed | 乐手同屋录音，麦克风互相串音 | 现场乐队、灵魂、乡村、爵士 | `live-room bleed between the drums and piano` | 78 |
| tape wobble | 磁带转速不稳，音高轻轻晃 | 低保真、怀旧、梦幻 | `a slight tape wobble on the keys` | 通用 |
| dub delay | 回声按拍子反复、越来越远 | 雷鬼、dub、电子 | `dub delay throws on the snare` | 通用 |
| slapback echo | 只有一下、很短的回声 | 早期摇滚乐、复古乡村 | `slapback echo on the vocal` | 通用 |
| stairwell reverb | 楼梯间那种硬而长的混响 | 独立、低保真、民谣 | `stairwell reverb on the claps` | 通用 |
| mono-leaning mix | 偏单声道的窄声场 | 复古、车库、低保真 | `a mono-leaning mix` | 通用 |
| sustain-pedal haze | 钢琴延音踏板一直踩着，和声糊成一片雾 | 钢琴抒情、氛围 | `felt piano in a sustain-pedal haze` | 通用 |
| sub drop | 低频往下潜的一下冲击 | trap、EDM 的段落交接 | `a sub drop into each chorus` | 78 |
| tape stop | 像磁带急停一样整体减速下滑 | 电子、嘻哈的过渡 | `a tape-stop before the final chorus` | 通用 |
| trailer impacts | 预告片式的低频冲击 | 电影感流行、史诗感 trap | `trailer impacts on the chorus downbeats` | 78 |

**律动**
| 词 | 含义 | 适合流派 | 用法短语 | 来源 |
|---|---|---|---|---|
| motorik | 一成不变的 4/4 直拍往前推 | krautrock、后朋克、合成器流行 | `a steady motorik drum pulse` | 78 |
| pocketed | 鼓和贝斯咬得很紧，律动“在兜里” | R&B、放克、灵魂、嘻哈 | `a pocketed bass-and-drums groove` | 78 |
| ahead-of-the-beat | 略微抢拍，带紧迫感 | 朋克、放克、急躁的流行 | `bass pushing slightly ahead of the beat` | 78 |
| clave-aware | 乐句和律动都按 clave 的 3-2 或 2-3 骨架走 | 萨尔萨、拉丁爵士、雷鬼顿 | `a clave-aware piano montuno` | 78 |
| straight eighths | 八分音符平均，不摇摆 | 流行、摇滚、电子 | `straight eighths on the hi-hat` | 78 |
| two-step | 二拍子的“嘭嚓”踏步感；UK garage 的 2-step 是另一种碎拍，别混 | trot、乡村、波尔卡 | `a bouncing two-step rhythm` | 通用 |
| offbeat skank | 反拍上的短促吉他或键盘和弦 | 雷鬼、ska | `offbeat guitar skanks` | 通用 |
| tumbao | 古巴音乐里贝斯的切分固定型 | 萨尔萨、拉丁爵士 | `a syncopated tumbao bass line` | 通用 |
| unquantized | 不对齐网格的手打律动，有推有拉 | 放克、现场感嘻哈、灵魂 | `loose unquantized drums` | 通用（music-prompt 的 no quantisation 改成正面写法） |
| locked groove | 一个律动型反复到底不变 | 浩室、迷幻、恍惚舞曲 | `a locked groove repeating to the end` | 78（据 A 笔记 3.5 节） |
| off-grid swing | 军鼓和镲故意松、拖 | 低保真嘻哈、新灵魂 | `an off-grid swing on the snare` | 通用 |

**时间与拍子**
| 词 | 含义 | 适合流派 | 用法短语 | 来源 |
|---|---|---|---|---|
| free time | 开头不设拍子，自由伸缩，之后才进拍 | 抒情、民族、电影 | `a free-time opening before the beat enters` | 78（据 A 笔记 3.5 节） |
| 6/8 lilt | 六八拍的摇荡；BPM 按附点四分还是八分算，在 ① 写清 | 民谣、灵魂抒情、凯尔特 | `a lilting 6/8 sway` | 通用 |
| ritardando ending | 最后一两句慢下来收住 | 抒情、民谣、香颂 | `a ritardando into the last line` | 通用；段内变速不稳，未验证 |

## 3. 人声音色和唱法的通用词（S22）
- **边界**（设计稿 2.2 里 S22 与 N2 的边界）：只收跨多人通用的物理词。不收任何人名，不建“词 ↔ 艺人”对照，不从单条记录改写出一个原型，不抄句子。这份资料没有许可。
- **收词办法**：3 个歌手 txt 共 155 条记录，一条记录是一位歌手或一支乐队。只看英文提示词里含 vocal、voice、singing、rap、flow、tone、harmon 的短语，一个词至少在 2 条记录里出现才收；“记录数”就是它出现在几条记录里。录音词按整条记录算。
- **已在工艺层的不重复列**：breathy、gritty、silky、weathered、smoky、husky、belting、whispered、falsetto、chanting、layered harmonies、warm、bright、soft。
- **用法**照 `vocal-tags.md`：人声句选 2–3 个主要特征，不超过 19 个词；互相矛盾的不叠（whispered 加 soaring）；性格词、情绪词不当音色用。C7 的人声坐标可以直接取这一节的词。
- **和 `vocal-archetypes.md` 的分工**：那份的收词门槛是 3 条记录，并且不收 deep、rich、smooth 这类太泛的词（单用会退回流派默认）。选原型、写人声坐标时以那份为准；本节的词只在不用原型、自己拼人声句时补充。
- **“预检认得”一列**：写“否”的词单独放在人声句里时，check-input 会多一条“人声句没认出音域、音色或唱法词”。人声句里留一个音域词（alto、baritone 等）就不会。

| 词 | 层 | 含义 | 用法 | 记录数 | 预检认得 |
|---|---|---|---|---|---|
| deep | 音色 | 低而沉，声音往下坐 | `deep Mandarin male baritone vocal` | 10 | 是 |
| thick | 音色（重量） | 声带闭合重，声音厚 | `thick and smoky female alto vocal` | 8 | 否 |
| rich | 音色 | 泛音多，饱满 | `rich tenor vocal` | 5 | 是 |
| resonant | 音色 | 共鸣足，响亮但不尖 | `resonant baritone vocal` | 5 | 是 |
| mellow | 音色 | 柔和圆润，没有棱角 | `mellow male tenor vocal` | 5 | 否 |
| smooth | 音色 | 顺滑，没有毛刺 | `smooth female alto vocal` | 4 | 是 |
| raw | 音色、处理 | 不修饰，带毛边 | `raw unpolished vocal take` | 3 | 否（人声句里不认；制作词表认得） |
| wide-range | 音域 | 高低都唱得开 | `wide-range tenor vocal` | 2 | 否 |
| soaring | 唱法 | 高音长线往上扬 | `soaring held notes in the chorus` | 11 | 否 |
| strained | 唱法 | 唱到高处发紧，带紧张感 | `strained at the top of the last chorus` | 2 | 否 |
| storytelling | 唱法 | 叙述式，像在讲一件事 | `storytelling verses` | 11 | 否 |
| laid-back | 唱法（拍感） | 松，略靠后；`_common.md` 里它是律动词 | `laid-back vocal phrasing` | 20 | 否 |
| screaming | 唱法 | 嘶吼；只在摇滚、金属语境稳（`vocal-tags.md` 对 growling 也是这样记的） | `screaming on the final chorus` | 4 | 否 |
| tape grain | 录音 | 磁带的颗粒感 | `tape grain on the vocal` | 2 | 制作词表认得 tape |
| tape texture | 录音 | 模拟磁带的整体质感 | `warm analog tape texture` | 8 | 制作词表认得 |
| lush | 编配密度 | 层多、厚、铺满 | `lush backing layers` | 9 | 否 |

## 4. 和 quality 组的关系
- check-input 的 quality 组用几张小词表认情绪、制作、人声的音域音色唱法（`char_budget.py` 第 46–62 行）。本文件的词大多不在表里。
- 情绪句只用了本文件的词时，会多一条“没认出情绪词（如 wistful、euphoric、brooding）……已写了词表之外的情绪词可忽略”，这句话就在 `char_budget.py` 第 254 行。处理办法：在卡的 Style 小节加一行 HTML 注释：

  ```text
  <!-- 用的是 descriptors-extra 的词 -->
  ```

  注释不会被粘进 Suno，也算按 PROMPT-SOP 铁律一“写明了保留理由”。
- 人声句：见第 3 节“预检认得”一列；人声句里留一个音域词就不会多出那条警告。真多出来了，同一行注释也写明它。
- 制作句：本文件的空间、媒介短语大多带 room、tape、mix、reverb、stereo 这类预检认得的词，一般不会多报。
- 不把这些新词登记进预检的词表：那样会改变 quality 组的结果，设计稿 C8 已经取消了这个做法。
- A 档卡不用本文件的词，也不需要这行注释。

## 没收的
| 内容 | 出处 | 为什么没收 |
|---|---|---|
| 情绪路线里的否定写法：no drums、no percussion、no quantisation、no release、never fully opens、no rhythm、no harsh transients、no accompaniment | music-prompt `references/moods.md` | Style 不写否定。改成 drumless、unquantized、held at half volume、soft attacks only 这类正面写法；要去掉的乐器放进 Exclude |
| healing、ethereal、intense 三个情绪 | 同上 | `_common.md` 的情绪表里没有；healing 是功能词，ethereal 在 `vocal-tags.md` 里记为不稳定 |
| 歌手 txt 里的评价词和性格词：powerful、emotional、charismatic、iconic、timeless、mellifluous、healing、trendy、unique 等 | 歌手 txt | 评价词没有可听效果；性格词不对应嗓音（`vocal-tags.md` 原则） |
| 歌手 txt 里只在一条记录出现的词（例如 grainy） | 同上 | 不是跨多人通用的词，收了就接近照着某一个人写 |
| 人名、“词 ↔ 艺人”对照、由单条记录改写的原型 | 同上 | 设计稿 2.2 里 S22 与 N2 的边界 |
| delicate、sweet、tender 这类在人声短语里也常见的词 | 同上 | delicate 会把人声往年轻里带（`vocal-tags.md` 修法阶梯）；sweet、tender 是情绪词，不是音色 |
| 78 包的人声坐标取值（copper、honeyed、reedy 等）和虚构人声原型 | 78 包 `vocal-style-knowledge.md` 等 | 归 C7（`vocal-archetypes.md`），这里不重复 |
| 以人名命名的律动（某某式摇摆） | 工具包 mc-rhythm-section（据 B 笔记 D7） | 不写人名；改成 off-grid swing 这样的描述 |
| radio friendly 一类预设用词 | `AI 音乐风格 术语合集.txt` | 评价词；这份文件是流派预设，没有从里面收词 |
| 已经在工艺层词库里的词（ostinato、granular、room tone、sidechain、half-time、swung、vinyl crackle 等） | — | 不重复列 |
| 把新词登记进 check-input 的词表 | 设计稿 C8 第 1 版 | 会改变 quality 组的结果，方案已取消 |

## 来源
| 条目 | 上游与文件 | 许可 | 改了什么 |
|---|---|---|---|
| S23 情绪两条路线、情绪对 | musegen/music-prompt-skill：`references/moods.md` | MIT（Copyright 2026 MuseGen） | 只取“同一情绪两条制作路线”和“选有张力的情绪对”两个思路；15 个情绪按 `_common.md` 的表重做，路线、短语、同义词全部自写；否定写法改成正面 |
| 织体与律动词（来源列标“78”的） | NuNaught/suno-songwriting-skill：`references/texture-arrangement-tags.md`、`references/instrument-knowledge.md`（Rhythm Section、Lead and Texture）。free time、locked groove 据 A 笔记 3.5 节，出自上游的段落与能量标签文件，本稿没有直接读 | Apache-2.0 | 只取术语；含义、适合流派、用法短语自写 |
| 持续音的作用、固定音型当粘合 | jtydhr88/music-composition-skills：mc-texture-layering `SKILL.md` §4.6 | MIT（Copyright 2026 Terry Jia） | 只借概念 |
| 其余织体与律动词（标“通用”的） | 通用音乐术语 | — | 释义本稿自写 |
| S22 人声与录音词 | 「全球歌手&乐队风格提示词」的 3 个歌手 txt（155 条记录）。`AI 音乐风格 术语合集.txt` 读过，没有从中收词 | 无作者、无许可 | 只收单个词或两三个词的通用组合；按记录计数，至少 2 条才收；没有人名，没有对照，没有抄句子 |
| 和 quality 组的关系 | 本 skill：`scripts/char_budget.py` 第 46–62、254 行；设计稿 C8 | 本 skill | — |
