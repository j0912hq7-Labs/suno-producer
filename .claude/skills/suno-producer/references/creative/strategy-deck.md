# 斜向策略卡（C18）
> 只在发散层总开关和 `strategy_cards` 都 on 时读。
> 用途：B 档那一个大的新鲜点由脚本随机抽一张卡给出，不由 Claude 自己挑；本文件是牌组和抽卡规则。

牌组版本：2026-11-14，57 张（K01–K57）。牌面都没在本账号实测过，`status: assumption`。文中“设计稿”指 2026-11-14 的创意升级设计稿（没有随仓库发布，见 `references/glossary.md`），F 编号指 form-catalog.md 里的曲式手法。

## 抽卡规则
1. **脚本抽，不挑卡。** `sp.py draw` 用标准库 random 按种子抽。Claude 不挑卡，也不因为“不搭、风险大、不喜欢”跳过：模型自己挑，会挑最舒服的那张（S6）。
2. **什么时候抽。** C10 的 2c（创意轴表）那一步，A 档已经写完之后。A 档不抽卡。B 档抽 1 张，它就是 B 档那一个大的新鲜点；B 档另一条偏离的轴由 Claude 按 C10 定，写明理由。C 档只在探索轮用（C16），怎么抽等 exploration.md 定。`tiers` 是 off 时没有 B 档，也不抽。
3. **可复现。** 种子和牌组版本写进 brief-creative。同一个种子、同一版牌组，抽出同一串卡。
4. **只有这几种情况重抽，每次都记一行**（卡号、理由、下一张）：
   - 和用户在消息里明确提的约束冲突：曲风、语言、人声、歌名、hook。冲突是指照卡做就要改掉、删掉、翻译或压过用户说的东西；只给主流派加修饰，或在用户指定的流派里做少见的选择，不算冲突（方案附录 A 的 Q1）。用户给了完整歌词时，凡是要增删改歌词或调换段落顺序的卡也算冲突（歌词一轴全部，以及 K25、K26、K28、K31、K38 这类）。
   - 这首用不上：纯器乐抽到人声或歌词的卡；Cover 沿用上传音频的结构，抽到曲式手法的卡；用 Voice 时抽到要改性别或音域的卡；被别的 skill 调用时歌词、标题、签名句、标签名都锁定（它的 overrides 优先），抽到要改这些的卡。
   - 系列模式打开（C13）时和系列标志冲突。系列标志只是提醒、不是锁，这里按 C10 的优先级重抽并记下。
5. **怎么重抽。** 翻同一副洗好的牌的下一张，不换种子。最多重抽 3 次，还冲突就这首不用卡，在 brief 写“无可用卡”，新鲜点按 C10 由 Claude 定并写理由。
6. **怎么读。** 卡是一步棋，不是建议。写 1–2 种落地读法，选能过 check-input 的那种；读法必须真的动到卡上那一轴，不能读成本来就要写的东西。曲式手法的卡，`form_catalog` 打开时按 F 编号的骨架写，关着时按本表“落地”一栏写。
7. **和账本。** `sp.py ledger show --overused` 列出的是已经成了模式的习惯；抽到的卡正好落在同一轴上时，在 2c 写明它打破的是哪一条（S1，em-break-a-habit 的思路）。不为了对上习惯去挑卡。复盘时可以记一笔：`sp.py ledger label <id> strategy_card=K27`。
8. **改牌面。** 保持五列，编号不复用（删掉的卡留空号），每改一次更新上面的牌组版本；`sp.py draw` 按 `| K` 开头的行读牌。

记录示例（写在 brief-creative 的 2c 旁边）：
```text
策略卡：种子 371，牌组 2026-11-14 版 57 张
K39 → 重抽：用户指定女声独唱，卡要改成对唱
K27 → 采用。改动轴：曲式手法。读法：第三遍副歌只剩人声和钢琴，末遍合唱进来（F09）
```

## 牌组
| 编号 | 卡面 | 改动哪一轴 | 在 Suno 上怎么落地 | 和工艺层冲突吗 |
|---|---|---|---|---|
| K01 | 同一个 BPM，副歌换成半速感。 | 律动与拍号 | 流派句写 `at 140 BPM with a driving beat that drops to half-time in the chorus`；`[Chorus - half-time]`（F15） | 不冲突：只写一个 BPM；qc 的速度检查认半速和倍速 |
| K02 | 桥段换成倍速鼓，用速度感做对比，不做减法。 | 律动与拍号 | `[Bridge - double-time drums]`；情绪句可加 `a double-time bridge` | 不冲突；正好避开“减法只在桥段” |
| K03 | 拍号换成三拍子或 6/8（这个流派里有人这样做时）。 | 律动与拍号 | 流派句写 `in a lilting 6/8 sway` 或 `in waltz time`，BPM 仍只写一个数字 | 不冲突：模板的 `time_signature` 不改，偏离写进 ①；Suno 照不照做未验证 |
| K04 | 律动换成 shuffle 或摇摆八分。 | 律动与拍号 | 流派句写 `with a swung shuffle groove` | 不冲突 |
| K05 | 不用整套鼓，律动交给手鼓和沙锤。 | 律动与拍号 | 乐器句写 `hand drums and shaker carry the groove`；流派词不暗示鼓组时，Exclude 可加 `live drums` | 不冲突：流派词本身暗示鼓组时不写进 Exclude（exclude-catalog 规则 2） |
| K06 | 律动交给贝斯：一条行进贝斯带着走，鼓只留最少的点。 | 律动与拍号 | 乐器句写 `a walking upright bass carries the groove, drums keep a light pulse` | 不冲突 |
| K07 | 速度取模板 `bpm_range` 里离账本最近几首最远的那一头。 | 律动与拍号 | 流派句的 BPM 数字；先看 `sp.py ledger compare` 报的速度带 | 不冲突：仍在 `bpm_range` 内（设计稿第 6 章 E4） |
| K08 | 去掉这个流派最标志的一件乐器，换一件干同样的活。 | 流派与融合 | 乐器句写替代乐器和它干的活，例如 trap 里写 `upright bass carries the low end` | 不冲突，但 Exclude 压不过流派词的暗示：流派词暗示那件乐器时（trap 暗示 808）不写进 Exclude，只靠乐器句 |
| K09 | 加一个“对面车道”的流派做修饰，只负责一件听得见的事。 | 流派与融合 | 流派句写主流派加一个修饰，乐器句写那件事由谁做；`fusion_signature` 打开时按 fusion-and-signature.md 的分工 | 不冲突：流派词不超过 3 个，一个 BPM |
| K10 | 律动来自一个流派，主奏乐器和旋律语汇来自另一个。 | 流派与融合 | 写成上下层，例如 `guzheng lines over an Afrobeats groove` | 不冲突；乐器 2–4 件 |
| K11 | 修饰词换成一个冷门地方流派，只当修饰。 | 流派与融合 | `genre_pool` 打开时从 genre-pool.yaml 取；第一次用按 C5 先出一次器乐试样（约 10 积分，算一轮） | 不冲突：冷门流派不当主流派；宗教和仪式类慎用（设计稿 N15） |
| K12 | 在这个流派里选它最少用的子风格。 | 流派与融合 | 流派句换子风格词，从 style-vocab 对应流派的文件里取 | 不冲突；用户点名了子风格就重抽 |
| K13 | 让一件外来乐器只做共享机制：持续音、固定音型或应答，不抢主奏。 | 流派与融合 | 乐器句写 `a sitar drone holds under the verses` 这类上下层写法 | 不冲突；写成持续音时，它就是 C4 的那一种和声色彩 |
| K14 | 主奏交给一件这个流派里不常见的乐器。 | 签名声音 | 写在乐器句第一件，`[Intro - …]`、`[Outro - …]` 点名它（C4 的签名声音写法） | 不冲突：人声句仍在最前；乐器 2–4 件 |
| K15 | 签名声音用一个处理过的声音：反转的钢琴、变速的磁带弦乐、过滤过的采样。 | 签名声音 | 乐器句写 `a reversed piano swell` 或 `tape-warped strings` | 不冲突 |
| K16 | 签名是一条低音旋律，不是高音主奏。 | 签名声音 | 乐器句写 `a melodic fretless bass line leads` | 不冲突 |
| K17 | 两件不相干的乐器八度齐奏同一条短句。 | 签名声音 | 乐器句写 `violin and analog synth doubling one riff in octaves` | 不冲突：算两件乐器 |
| K18 | 用一个打击音色做签名，每遍副歌前响一次。 | 签名声音 | 乐器句写 `a dry woodblock click before every chorus` | 不冲突；只用乐器类的打击声，雨声、雷声这类环境音多半出不来（structure-tags.md 音效一行） |
| K19 | 签名声音只在前奏和尾奏出现。 | 签名声音 | 乐器句写 `a music box opens and closes the song`；`[Intro - music box]`、`[Outro - music box]`（F17） | 不冲突 |
| K20 | 主歌去掉鼓，鼓留到第一遍副歌才进。 | 曲式手法 | `[Verse 1 - drumless]`、`[Chorus - drums enter]`；乐器句写 `drums entering at the first chorus`（F04） | 不冲突：Style 不写 no drums，Exclude 不写 drums |
| K21 | 把副歌动机先放进前奏，由一件乐器奏出。 | 曲式手法 | 乐器句写 `a lone erhu previews the chorus melody in the intro`；`[Intro - erhu, chorus melody]`（F02） | 不冲突；旋律由 Suno 定；`[Intro]` 来源不一致 |
| K22 | 桥段只留人声和一种颜色，这种颜色是前面没出现过的乐器。 | 曲式手法 | `[Bridge - voice and cello]`；乐器句写 `a lone cello appears only in the bridge` | 不冲突；但它正是本机最常见的桥段减法（设计稿 1.1），C14 报“减法只在桥段”时在输入卡里写保留理由 |
| K23 | 结尾不解决，停在一个悬着的和弦上。 | 曲式手法 | `[Outro - unresolved, hanging chord]` 加 `[End]`；情绪句写 `ending on an unresolved suspended chord`（F18） | 不冲突：仍以 `[Outro - …]` 加 `[End]` 收；Exclude 不写 unresolved ending |
| K24 | 副歌比主歌更安静：静在律动和句子，不在音量。 | 曲式手法 | 情绪句写 `dense busy verses that settle into a slow, open half-time chorus`；`[Chorus - half-time, held notes]`（F10） | 2026-11-17 起评分卡按曲风身份打，副歌可以真的更轻：静在律动、句子或编制都行；前提是题眼仍能哼、曲风身份仍在（民谣、爵士、trap、克制的华语歌常见） |
| K25 | 用一遍副歌开场。 | 曲式手法 | 第一段写 `[Chorus - voice and piano]`，文字和后面每遍一样（F01） | 不冲突：不唱半遍，不写成 `[Hook]` |
| K26 | 去掉预副歌，主歌直接撞进副歌。 | 曲式手法 | 不写 `[Pre-Chorus]`；`[Chorus - higher register, full drums]`（F03） | 不冲突 |
| K27 | 某一遍副歌突然只剩人声和一件乐器，下一遍全部回来。 | 曲式手法 | `[Chorus - voice and piano]` 接 `[Chorus - choir enters]`（F09） | 不冲突：几遍副歌逐字相同，不写 biggest |
| K28 | 副歌后接一段后副歌，把标题最后几个字变成口号。 | 曲式手法 | 每遍副歌后接同一段 `[Post-Chorus - …]`（F07） | 不冲突：口号是真词，不用 la la；不写成 `[Hook]`；`[Post-Chorus]` 可靠性低 |
| K29 | 假结尾：像要结束了，停住，再回来唱最后一遍副歌。 | 曲式手法 | `[Break - beat stops, final chord rings]` 接 `[Chorus - …]`（F12） | 不冲突；混音里全静超过 1 秒 qc 判否决，所以让和弦响着 |
| K30 | 第二主歌比第一主歌更空。 | 曲式手法 | `[Verse 2 - bass and voice]`（F04） | 不冲突 |
| K31 | 整首不用副歌，改成 AABA 或分节歌。 | 曲式手法 | 按 F20、F21 写：标题放在每个 A 段的同一位置，那一行逐字相同 | 不冲突：没有副歌，副歌那两条规则没有对象；用户给了副歌歌词就重抽 |
| K32 | 尾奏把前奏的动机收回来，换一个八度或音色。 | 曲式手法 | `[Outro - music box motif, lower octave]` 加 `[End]`（F17） | 不冲突 |
| K33 | 主歌念白或半说半唱，到副歌才唱开。 | 人声概念 | 人声句加 `spoken-word verses`；`[Verse 1 - spoken word]`、`[Chorus - sung]` | 不冲突：裸 `[Spoken Word]` 不稳，Style 里同时写才稳 |
| K34 | 音区反着用：主歌高而轻，副歌落到低音区。 | 人声概念 | `[Verse 1 - high register]`、`[Chorus - low register]`；人声句写清音域 | 不冲突；falsetto 不稳（vocal-tags.md） |
| K35 | 和声只在最后一遍副歌出现一次，前面都是单声部。 | 人声概念 | 只在末遍写 `[Chorus - harmonies added]`；人声句写 `single lead voice` | 不冲突：评分卡的“副歌有和声”在末遍满足；layered harmonies 有时只是叠一遍（vocal-tags.md） |
| K36 | 人声处理换一次：一段电话滤波，下一段回到干声。 | 人声概念 | `[Verse 2 - telephone filter]`、`[Chorus - dry vocal]` | 不冲突；社区报告说处理不写何时恢复会一直开着 |
| K37 | 选这个流派里少见的唱法。 | 人声概念 | 人声句换唱法词（vocal-tags.md 唱法一行），例如流派默认 belting 就写 crooning | 不冲突；用户指定了唱法就重抽 |
| K38 | 副歌加一层应答：括号里两三个字的真歌词。 | 人声概念 | 歌词行尾写 `(…)`，每遍副歌的括号也逐字相同 | 不冲突：括号会被唱出来，这里正要它唱；不放舞台指示，不超过 3 个词 |
| K39 | 改成对唱：两个人声分段轮唱，副歌一起唱。 | 人声概念 | 人声句写二重唱（`male baritone and female mezzo duet, dual vocalists trading verses`）；`[Verse 2 - male]`、`[Chorus - both]`；Vocal Gender 不选 | 不冲突；用户指定了单一人声或用 Voice 就重抽 |
| K40 | 年代错位：这个流派用早几十年的器材和录法。 | 制作年代与空间 | 制作句写 `1970s tape machine and spring reverb` 这类年代器材 | 不冲突 |
| K41 | 空间换成一个具体的房间：木头教堂、楼梯间、地下车库。 | 制作年代与空间 | 制作句写 `in a concrete stairwell` 这类空间词 | 不冲突 |
| K42 | 主歌窄而近，最后一遍副歌才放宽。 | 制作年代与空间 | 制作句写 `narrow mono-leaning verses that open to wide stereo in the last chorus` | 不冲突；单声道折叠检查照常跑（任一频段损失超过 6 dB 一票否决） |
| K43 | 全曲干声、贴麦，几乎不加混响。 | 制作年代与空间 | 制作句写 `dry and intimate in a dead room, lead vocal close-mic` | 不冲突 |
| K44 | 现场感：乐手在同一个房间录，带一点串音和房间声。 | 制作年代与空间 | 制作句写 `live-room recording with natural bleed` | 不冲突 |
| K45 | 主歌像旧录音，副歌回到清晰。 | 制作年代与空间 | `[Verse 1 - lo-fi, narrow]`、`[Chorus - clean, wide]` | 不冲突；处理不写何时恢复可能一直开着 |
| K46 | 桥段换人称或换时间：一直写“我”就转向对“你”说，一直写现在就回到过去。 | 歌词视角与核心意象 | 只改歌词，桥段换一个韵（F16） | 不冲突：副歌仍逐字 |
| K47 | 核心意象换成一件能拍成照片的物件，不和账本最近几首重复。 | 歌词视角与核心意象 | 歌词；写完记 `sp.py ledger label <id> core_image=…` | 不冲突 |
| K48 | 副歌一字不改，两段主歌从两个不同角度走到同一句副歌。 | 歌词视角与核心意象 | 歌词 | 不冲突：正好配合副歌逐字相同 |
| K49 | 唱给一个原型对象，而不是恋人：母亲、故乡、祖先、自己的名字。 | 歌词视角与核心意象 | 歌词 | 不冲突 |
| K50 | 一件物件贯穿全曲，每次出现，周围的事实都变一次。 | 歌词视角与核心意象 | 歌词 | 不冲突 |
| K51 | 用一对镜像句承载全曲的反转：同一句式，换一个词，意思翻过来。 | 歌词视角与核心意象 | 歌词，放在桥段或最后一段主歌 | 不冲突：同段句长规整正好适合 |
| K52 | hook 交给一条器乐 riff，每遍副歌后由同一件乐器答一次。 | hook 由什么承担 | 乐器句写 `a fuzz guitar riff answers every chorus` | 不冲突：人声 hook 照旧 |
| K53 | hook 交给一个停顿：副歌第一句前全停一拍。 | hook 由什么承担 | 副歌前放 `[Break - beat stops]`（F13） | 不冲突；部分验证（trap，1 个提示词，三处停拍里一处只从后半句开始停）；`[Break]` 常停约一小节，超过 1 秒时伴奏版会被 qc 判否决 |
| K54 | hook 交给节奏：一个只在副歌出现的拍手型。 | hook 由什么承担 | 乐器句写 `handclaps on every offbeat in the chorus` | 不冲突 |
| K55 | hook 交给人声和一件乐器的齐奏：副歌第一句由一件乐器同度跟唱。 | hook 由什么承担 | 乐器句写 `a muted trumpet doubling the first chorus line` | 不冲突 |
| K56 | hook 交给一个音色事件：每遍副歌进来前同一个过渡声。 | hook 由什么承担 | 乐器句或制作句写 `a reversed cymbal swell into every chorus` | 不冲突；这类过渡声 Suno 听不听未验证 |
| K57 | 调式反着用：这个流派惯用小调就写大调，惯用大调就写小调。 | 流派与融合 | 流派句的调写成另一个调式，如 `at 140 BPM in D major`；① 写明模板 `harmony_hint` 的进行在新调式下怎么写（例如同一组和弦改从关系大调的 I 级起），其余照继承 | 不冲突的前提：用户和调用方都没定调或调式（定了就重抽）；这张卡就是这首唯一的大新鲜点，不再加 C4 的和声色彩（divergence-playbook 第 6 步的调式例外，本项目约定，2026-11-14）；Suno 照不照做未验证 |

## 没收的
| 卡 | 理由 |
|---|---|
| 副歌每遍改词；末遍改一行 | 和“副歌逐字相同”冲突：改词会被当成新旋律；2026-11-14 起的本项目约定是保持 |
| 在 Style 里写否定（no X、without X） | 铁律五：否定只写进 Exclude |
| 用拟声词填拍（la la、na na、oh oh） | 铁律四 |
| 一个 Style 里写两个 BPM，或塞进两套流派 | 铁律二和 suno-prompting.md 第 6 节；换速换流派按第 6 节的顺序做，不当策略卡 |
| 流派词堆到 4 个以上 | 铁律五：不超过 3 个 |
| 一段里混两种语言 | 铁律三：一段只用一种语言 |
| 逐行 `[Male]` / `[Female]` 换人；一首歌中途换主唱性别 | structure-tags.md：逐行标一两段后会乱，中途换性别要从切换点 Extend |
| 整段无伴奏清唱 | 伴奏版会出现长静音，qc 的 internal_silence 判否决（默认 1.0 秒） |
| ~~副歌真的比主歌轻，或比主歌编制少~~（2026-11-17 起收） | 评分卡已改为按曲风身份打（响度和编制只当事实），K24 不再限于“动得少”的读法；每首最多一次，前提是题眼仍能哼、曲风身份仍在 |
| 在 Style 文字里换成教会调式（dorian、lydian 等），或在曲中改调式 | 2026-11-17 起的本项目约定（D1）：MIDI 里可以写；Style 默认不写，用户要求时才写（原话抄进 brief 的 user_requests）。策略卡不发这类牌。走 MIDI 的做法见 `references/theory/harmony-midi.md` |
| 末段升半音转调 | 它是生成模型的默认动作，Suno 段中转调又不稳；只留在 form-catalog.md 的 F22 当强提示 |
| 换 v6.1-wild、开 Variety、大幅调滑块 | 设置不归策略卡：v6.1-wild 只在用户明确要求时走（`references/model-routing.md`），Variety 必须 Off，探索归 C16 |
| 用 MIDI 锁旋律或和弦 | 不当策略卡：它是控制通道，不是新鲜点（2026-11-17 起进流程）。在 brief 设计区的“控制通道”里选，见 `references/theory/harmony-midi.md` |
| 歌词里写乐器、BPM、流派或调名 | 这些属于 Style；C14 第 7 条也会提醒 |
| Style 里列段落名，标签里写整句 | suno-prompting.md 第 2 节的偏好、structure-tags.md 的写法 |
| n2p5 的牌面、原版 Oblique Strategies 卡片 | 只借抽卡机制，牌面全部自己写 |

## 来源
| 编号 | 上游 | 许可 | 用了什么 | 改了什么 |
|---|---|---|---|---|
| S6 | n2p5/skills 的 oblique-strategies（https://www.skills.sh/n2p5/skills/oblique-strategies ） | Unlicense | 抽卡机制：脚本抽、模型不挑、卡是一步棋不是建议、读成几种落地 | 56 张牌面全部自己写，没用它的牌面，也没用原版卡片的牌面；重抽从“用户要求才重抽、最多一次”改成“三种可记录的理由、最多三次”，因为这里的用户不做审美判断，重抽只能由约束冲突触发；加了种子、牌组版本和“翻下一张”的复现办法 |
| S1 | em-break-a-habit，上游 pemeunier/Electronic_Music_Mentor | MIT | 习惯的生命周期（出现一次、成了模式、戒掉），对着已成模式的习惯下手 | 不建记忆库，习惯由 `sp.py ledger show --overused` 给出；只在 2c 写这张卡打破了哪一条，不拿它来挑卡 |
| 牌面思路 | 本批的 form-catalog.md（曲式手法一轴，来源见那份文件）；设计稿 2.2 的 S5（mc-ai-tell-audit）、S7、S9（lw-imagery；Pattison、Berklee）、S13、S17–S19（78 包 instrument-knowledge.md；regiellis 的 suno-songwriter）；E 笔记第 25、28–30 条（Burns 1987 的 hook 分类，iZotope 等的段落对比、过渡声、节奏对比） | MIT、Apache-2.0、教学资料，见各条 | 只借维度和思路 | 全部用自己的话写成音乐版的一句话牌面；S5、S7、S9、S13、S17–S19 的上游原文这次没有重读，用的是设计稿里的转述 |
