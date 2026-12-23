# Suno v6 提示词规则（入口）

> 证据等级：【官方】help.suno.com 与 suno.com；【界面】本机 2026-11-05/06 实测，或 suno.com 公开的界面文案文件；【社区】GitHub 与教程，多数没有在 v6 上做对照测试。【社区】规则都是概率性的：某个流派第一次用时，先按 `producer-playbook.md` 出一批验证，有效的写回流派模板的 `evidence`。
> 本项目约定：用最新旗舰模型；不写艺人名；参考只记歌名，歌名也不进提示词。
> 配套文件：词库 `style-vocab/<流派>.md` 与 `style-vocab/_common.md`；人声 `vocal-tags.md`；标签 `structure-tags.md`；排除 `exclude-catalog.md`；中文发音 `pronunciation-zh.md`；流程 `producer-playbook.md`。
> 2026-12-22：最新旗舰是 v6.1（2026-12-14 上线）。字段上限和设置没变，下面写“v6”的规则照样用；v6.1 多出来的写法在第 14 节。
> 版本：本文只写 v6 家族，2026-09-09 起旧模型全部退役。读旧教程时注意三点：v4 及更早的 Style 框只有约 200 字符、Lyrics 3000；Variety 和 Max Mode 是 v6 才有的；在 Style 末尾写 no X 是旧教程的写法，v6 上放进 Exclude。
> 原子层：开关 `atoms` 打开时（原子化升级 2026-11-21；2026-11-23 起新歌默认打开，老项目和不走原子流程的歌见 `atoms-flow.md` 开头），第 0 节第 2 条的短语数和字数、第 2 节的五句和句子槽位、第 3 节的标题两次、主歌不同形和纯器乐的四句、第 4 节的 Exclude 选法、第 6 节的四种做法、第 10 节的预检口径、第 11 节和“资料边界”的一部分，按第 13 节读；其余照旧。

## 0. 五条总原则
1. **Style 框描述一个声音世界**：谁在唱、什么流派、什么律动、哪几件乐器、什么情绪、怎么录的。一首歌里要换流派或换速度时，不要把几套流派和 BPM 塞进同一个 Style 框，见第 6 节。
2. **每个短语都带来新信息。** 全框写成 8–12 个短语（逗号或句号隔开的一段算一个），约 250–600 字符【社区】。形容词并进短语里，不要每个形容词单占一个逗号位。稀释效果的是同义词堆和互相矛盾的词（intimate 加 stadium）。
3. **用物理词，不用评价词。** 音域、音色、乐器名、空间、年代器材有效；professional、beautiful、radio-ready 这类词在来源测试里没有可听效果【社区】。
4. **否定只写进 Exclude 框。** 有来源称 Style 框里的 no X 不被可靠执行，有时反而生成该元素【社区，测试细节未公布】。
5. **Variety 必须 Off。** 高于 Off 时 Suno 会改写你的 Style 框，两条 clip 拿到的还不一样【官方：降到 0 才保留对风格标签的控制】。

## 1. 输入面（v6，Advanced 模式）
| 输入 | 上限或取值 | 依据 |
|---|---|---|
| Styles | 1000 字符 | 界面计数 0/1000【界面】；Suno 官方 MCP 的 style 字段上限 1000 |
| Lyrics | 5000 字符 | 界面计数【界面】；MCP 的 lyrics 字段上限 5000 |
| Exclude styles | 1000 字符，在 More Options 里 | 界面文案；MCP 的 negative_style 字段上限 1000。帮助中心没有公布任何字符上限 |
| Title | 网页输入框没有上限；MCP 256；歌曲详情页 100 | 对音乐影响极小，写真实歌名 |
| Vocal Gender | Male / Female，可不选 | 【官方】用词是 can help guide，不保证 |
| Duration | Auto，或 Custom 10 秒到 6 分钟 | 界面提示文案；单次最长 8 分钟【官方】，超过 6 分钟只能用 Auto；Custom 到点硬截断【社区】 |
| Max Mode | 开关，2 倍积分（实测 v6 一次 Create 20 积分） | 界面提示文案；【官方】建议用于 2 分钟以上、贴近原曲的 Cover、风格迁移、人声一致。本 skill 2026-12-18 起默认开（本项目约定） |
| Weirdness / Style Influence | 0–100，默认 50 | 【官方】50% 是正常预期 |
| Variety | Off / Normal / High / Extra / Max | 【官方】设到 0 才保留你的风格标签。默认值是社区记录的：v6 与 v6-mini 为 Normal，v6-wild 为 Off；切换模型后要重新确认【社区】 |
| Personalize（My Taste） | **必须 Off**；Styles 框右上的魔杖**不点** | 【官方】My Taste 默认开启，点魔杖会按你的收听和创作习惯生成一段 Style 描述（help 11362561）。它是不在卡里的隐藏变量，会让两轮之间的差别说不清来自哪里。每次生成前回读，记进 `takes.csv` 的 `personalize` 列（`ego-operator.md`） |
| 纯器乐 | 没有开关：歌词框留空 | 2026-11-12 本机核对（Advanced，v6）：表单和 More Options 里都没有 Instrumental 开关，歌词框的占位文字写着 `Leave this empty for an instrumental`【界面】。旧教程里的 Instrumental 开关已经不在。用 Voice 的歌不能纯器乐【界面】：提示文案 `Songs with Voices cannot be instrumental.` |

帮助中心的旧文章把 Advanced 叫 Custom，把 More Options 叫 Advanced Options，指的是同一处。本 skill 只用 Advanced，这是制作选择：Advanced 保留 Variety、Exclude、Max Mode 这几项控制【界面】。Simple 模式在 v6 上能接多种输入、自己决定用 Cover / Remix / Extend（help 13924481），控制项少，只在走 MIDI 起歌这类硬通道时用（`suno-capabilities.md`“硬控制通道”）。

## 2. Style 框：五句必写，两句可选
五句必写：人声、流派与律动、乐器、情绪、制作。用途和专辑后缀两句可选。全框 8–12 个短语，逗号或句号隔开的一段算一个短语：
```text
[VOCAL]         {timbre 1} and {timbre 2} {language} {gender} {range} vocal, {delivery or where it sits}.     keep it to about 14 words
[GENRE + FEEL]  {primary genre} {sub-genre or era} at {BPM} BPM with a {groove type and energy word}.        <= 3 genre words
[INSTRUMENTS]   {instrument + adjective} and {instrument}, {instrument}, {what enters when, or density}.     2-4 instruments
[MOOD]          {mood 1} and {mood 2} with {one phrase for the dynamic arc}.
[PRODUCTION]    {era or gear} production in {room or space} with {where the vocal sits} and {width}.
[ROLE]          optional: {use case}, {one image}.
[HOUSE]         optional: album suffix, 10-15 words, identical on every track.
```
- 方括号里的名字只是读模板用的，不要打进 Suno。逗号分隔短语，句号分句。形容词用 and、with 并进短语。不用方括号、引号、冒号标签。
- 人声句在最前，而且要短（约 14 个词，不超过 19 个），让流派落在前 20 个词以内。人声的强弱起伏写进情绪句，不要堆在人声句里。预检在人声句超过 19 个词时会提醒。
- **来源不一致**：上游的 suno-engineer 主张人声在前，本 skill 的预检一直按这条检查；多数 2026 年的教程和 v6 套件用的是“流派，BPM，人声，乐器，制作，情绪”的顺序。两派都认为开头权重最大。想对比时用下面的 KIT ORDER 写法各出一次。
- 速度写数字，能量写词（driving、laid-back、relentless、floating）。慢歌的 60–75 BPM 有被翻倍的报告，同时写 slow 或 half-time 这类感觉词【社区，V5.5】。
- 调只写大调或小调，并进流派句（`at 96 BPM in G minor`）。**教会调式（dorian、lydian、mixolydian、phrygian、locrian）和曲中转调（key change）Style 默认不写**：写了基本听不到（`creative/theory-pocket.md` 的证据表）。用户在当前消息里要求、并抄进 `brief-creative.md` 的 `user_requests` 时才写，否则 check-input 报 WARN。要真做出来，走 MIDI（`theory/harmony-midi.md`）。
- 乐器和情绪两句可以写编曲走向，例如 strings enter at the second chorus、quiet verses that open into a loud chorus。这是同一个声音世界里的起伏，和第 6 节说的换流派换速度不是一回事。
- 乐器句点名 2–4 件带形容词的乐器；管弦这类配器本身就是内容的歌可以多写。
- 预检在短语超过 12 个时会提醒。超了就把单个形容词并回它修饰的名词短语里。
- 不写：艺人名、乐队名、制作人名（会被删掉并改写成风格词【官方】）；no X；评价词。
- 偏好：曲式（段落顺序）放在歌词框的标签里，不在 Style 里列段落名。官方词汇表允许在提示词里写 verse-chorus-verse 这类曲式词，所以这条是偏好，不是硬规则【社区：分段指示写进 Style 会糊到全曲】。
- 用 Voice 时去掉人声句里的性别和音域；用 Custom Model 时去掉制作句里的通用制作词【社区】。
- 每句的词从 `style-vocab/<流派>.md` 取；人声写法看 `vocal-tags.md`。

示例（华语中速抒情，9 个短语，514 字符，人声句 14 个词）：
```text
Warm and slightly breathy Mandarin female mezzo vocal, restrained and close-mic in the verses. Mandopop mid-tempo ballad at 96 BPM with a steady laid-back groove. Warm grand piano and fingerpicked acoustic guitar, soft string pads, tight drums entering at the first chorus, layered harmonies on the big chorus. Wistful and tender with quiet verses opening to a full chest-voice chorus that grows each time. Modern polished production in an intimate studio room with the lead vocal forward and a wide stereo chorus.
```
其他档位：
```text
PALETTE    Instrumental only. Mandopop mid-tempo ballad at 96 BPM, wistful, warm grand piano and soft string pads
           (lyrics box left empty = instrumental: check the instruments and the feel before spending credits on lyrics)
SKETCH     Warm and slightly breathy Mandarin female mezzo vocal, Mandopop mid-tempo ballad at 96 BPM, wistful, warm grand piano and soft string pads
           (a v6-mini draft)
KIT ORDER  Mandopop mid-tempo ballad, 96 BPM, a warm and slightly breathy Mandarin female mezzo sung soft and close in the verses that opens into a full chorus, warm grand piano and fingerpicked acoustic guitar, soft string pads, tight drums entering at the first chorus, a wide polished mix in an intimate room, wistful and tender
           (the order used by v6 kits: genre, BPM, voice, instruments, production, mood)
```
PALETTE 和 SKETCH 两档预检会提示缺制作描述、字符数少，这是预期的。

## 3. Lyrics 框
- 每段一个结构标签，独占一行。连字符后写 1–2 个段落提示，只写这一段与上一段的差别，写进出而不是“更大”：`[Verse 1 - guitar and voice]`、`[Chorus - lift enters]`、`[Verse 2 - drums out]`（`creative/arrangement-roles.md`）。一段内的提示和独立演绎标签合计不超过 3 项。v6 会读段落里的提示【社区，单曲测试】。
- 副歌每遍逐字相同，改词会被当成新旋律；标题在副歌出现两次；两段主歌不同形。
- 括号里的字会被唱成应答层：`带我回家 (带我回家)`。只在想要应答时用，舞台指示永远不写括号。
- 器乐段只写标签并点名乐器：`[Guitar Solo]`、`[Instrumental Break]`，标签下不放占位文字。
- 结尾写 `[Outro - ...]` 加 `[End]`。`[End]` 之后有时会多出一段器乐，准备用 Crop 裁掉。
- 对唱：Style 的人声句写成二重唱，如 `male baritone and female mezzo duet, dual vocalists trading verses`；每段标签写谁唱：`[Verse 2 - male]`、`[Chorus - both]`；Vocal Gender 不选。逐行的 `[Male]` / `[Female]` 有用户报告一两段后会乱【社区】。
- 纯器乐：界面没有 Instrumental 开关（2026-11-12 核对），**歌词框留空**就是纯器乐；输入卡的 Lyrics 小节正文也留空，Settings 写 `Instrumental: On` 作记号（预检据此按器乐检查）。Style 以 `Instrumental only.` 开头，后面接流派与律动、乐器、情绪、制作四句，不写人声句；段落走向写进情绪句，如 `opening filtered and sparse, then building into a full drop`。Exclude 写 `vocals, singing`。要无词合唱时把 `vocals` 换成 `sung lyrics`。只放段落标签、不放歌词时会不会被唱、会不会出人声，在 v6 上未验证；生成出来结构不对时，才把标签当作单变量试一次。
- 数字写成文字；不写 `(x2)`，重复的行完整写出；一段只用一种语言。
- 完整目录、可靠性分级和不要用的写法：`structure-tags.md`。

## 4. Exclude 框
- 写裸词，逗号分隔：`autotune, gang vocals, EDM drop`。2–4 项是经验值，没有对照测试；超过 4 项预检会提醒【社区】。
- 按“要防的失控”和流派去 `exclude-catalog.md` 里选。不要排除 Style 里要求或暗示的东西。
- 排除只是降低概率，压不过 Style 的暗示：写了 piano ballad 再排除 piano 没用【社区】。
- 确实不需要排除时正文留空，并在 `suno-input.md` 的 Exclude 小节加一行只写 `exclude: none` 的 HTML 注释。不要把 none 写进正文，正文会被原样粘进 Suno。

## 5. 设置
- **模型**：默认 v6.1（最新非 mini 旗舰）；只有用户在当前消息里明确要求时才走 v6.1-wild。触发词、`user_requests` 的记法、check-input 的 ERROR、两条路线的差别、带回旗舰精修的步骤，全部见 `model-routing.md`。官方推荐的路线是在 wild 里找想法，再“bring back into v6 for further refinement”【官方，help 13924481】；带回后保不保得住性格，本机没验证。来源称 v6 在摇滚、金属、grunge、alt-country、复古灵魂这些流派人声容易漂向通用音色【社区】。v6-mini 只打草稿。条款与定价页按档位和合规下载判定商用权，没有按模型区分；成品用旗舰的理由是质量和发行商资格，不是商用权。每次生成前读模型选择器，实际名称记入 `takes.csv`。
- **Variety = Off**【官方】，**Max Mode = On**：2026-12-18 起默认开，不分时长（本项目约定）；只有用户说关才写 Off。官方建议的场景是超过约 2:00、Cover【官方】，用 Voice 时【社区】。本机对照过一次（同一张卡，两轮，不算结论）：开了以后速度更贴近卡写的 BPM，没开时出现过明显跑快；开了也可能漏掉卡里写的某件乐器。
- **Weirdness / Style Influence**：首轮 50 / 50 生成一次。换流派的切换曲模板首轮 Style Influence 用 65，这是现有模板的假设，待实测。第二轮起按 `style-vocab/_common.md` 的流派区间只动一个；先判断是提示词问题还是滑块问题（同一文件）。
- **Vocal Gender**：界面只有 Male / Female。与 Style 的人声句一致【官方】；对唱、Voice、Custom Model 时不选【社区】。
- **Voices**：在 Settings 里加一行 `- Voice: <名字>`，预检据此不再要求人声句写音域。Audio Influence 约 70–85（界面是 0–100 的刻度，上游写作 0.70–0.85，官方只说要调得相当高）；Style 去掉性别和音域描述。用 Voice 的歌不能纯器乐【界面】。Voices 在 v6 上的实际表现还没有在本机核对。
- **Duration**：歌曲用 Auto，靠段落数和 `[End]` 控长度；固定时长的广告或片头才用 Custom。
- **Cover（上传音频）**：Settings 加一行 `- Cover: <来源>`，歌词与旋律来自上传的音频，输入卡的 Lyrics 可以留空，预检据此把“没有歌词”从 ERROR 降为 WARN。上传和 Suno 页面上的确认由用户本人点。Cover 沿用上传音频的段落结构，段落标签换风格的写法用不上，Style 只写一个声音世界。2026-11-12 加入，界面流程见 `chrome-operator.md`。

## 6. 一首歌里换流派或换速度
把几套流派和几种 BPM 写成 Part 1、Part 2 塞进一个 Style 框，是本工作区两个旧项目里出现过的写法。来源认为这样容易糊成一团：流派标签超过 3 个容易四不像，一条提示词也做不出换速【社区】。按下面的顺序选：
1. **全曲同一个速度。** 让各段落在倍速关系里切换（70 的 half-time trap 接 140 的 Jersey club），Style 只写一个 BPM。本 skill 的 `trap-classical-jersey-club-rap` 和 `jazz-rnb-memphis-melodic-rap` 两个模板已经这样设计；`pop-rap-edm-switch` 是 105 接 140，不属于这种。
2. **Extend 换 Style。** 先生成第一种风格到切换点；Edit ▸ Extend 从切换点续写，续写时换 Style 和歌词【官方：Extend 可以给新部分写新的歌词和风格】。起点按转写定位，不看波形。
3. **分段生成，再拼接。** 每段各自是一首干净的短曲，在 Suno Studio（Premier）或 DAW 里拼【社区】。
4. **单次生成赌一把。** 唯一写清楚做法的来源是一个小的社区仓库，没有对照测试：Style 写主导流派，点明切换，并给出 BPM，例如 `warm retro pop-rock that breaks into a hard, fast double-time hip-hop section, then snaps back to the pop chorus, pop sections 92 BPM`；切换段的标签写 `[Beat Switch - fast rap, double-time, aggressive]`，不灵就写 `[HARD BEAT SWITCH]`；切换前用一小段越来越短的重复句做铺垫；出 4–6 条；一条里前半好、切换弱时改那一段，不整首重来。它建议用 v6-wild，并把 Variety 开到中高：换模型要用户同意，Variety 本 skill 仍用 Off。这样写会触发预检的“多个速度”提醒，属于预期。**来源不一致**：另一份 v6 文章把 `[Beat Switch 2]` 这类标签列为不被识别的自造标签。

## 7. 发音
- 英文同形异义词（live、read、lead、wound、bass、tear）必须问用户意图，不能猜；修正只用拼写替换，只放歌词框。
- 中文多音字、中英混排、粤语：`pronunciation-zh.md`。

## 8. MIDI 起歌（官方，2026-11-04 上线）
需要锁定旋律或和弦时用它：把 .mid/.midi 拖到 Create 页（或 “+” 菜单），在提示里说“按文件里的音符与和弦进行原样演奏”或“发展这个动机”。官方只确认桌面网页、Simple 模式、Pro / Premier（help 14594177）；上线时只给 v6-wild，2026-12-22 官方 MCP 上 v6.1、v6.1-wild、v6-wild 都能做，本 skill 默认 v6.1；网页界面待核。“不能带歌词”是社区说法。Simple 模式没有 Variety / Max Mode / Exclude 这些控制【界面】，所以 `check-input` 的 Variety 规则不适用，也不走 `ego-operator.md` 的代操作流程，由用户本人操作（D2）。界面只给 wild 时按 `model-routing.md` 停下问用户。官方的写法建议同样适用于 Style 框：点名乐器，描述感觉而不只是流派。效果尚未实测。和声计划怎么写、怎么用 `sp.py midi` 生成 .mid：`theory/harmony-midi.md`。

## 9. 迭代
一次只改一个变量：Style 的一句、一个设置，或一段歌词；每条 clip 记进 `takes.csv`（含 round、batch、style_text、exclude_text）。style_text 和 exclude_text 里有逗号，写进 CSV 时用双引号包住，内部的双引号写两次。来源建议同一个提示词至少看 4 条再下结论；只出 2 条时结论要保守。每轮点几次 Create 以 brief 第 5 节为准。出了问题先查 `failure-playbook.md`，再按 `producer-playbook.md` 选破坏最小的站内工具。

## 10. 预检
`sp.py check-input <suno-input.md>`：字符数、艺人名、Variety、歌词括号规则仍是 ERROR。提示词质量类检查全部是 WARN，不阻断 `permit`，但每条都要处理或写明保留理由：Style 缺 BPM、情绪、制作、人声音色；人声句过长；Style 里有否定、方括号、段落名清单、多套 BPM；段落提示超过 3 项；副歌文字不一致；歌词里有数字或 (x2)；一段混用多种语言；对唱没写谁唱；Exclude 未考虑、与 Style 冲突或正文写了 none。加 `--strict` 时质量警告也算不通过。这些检查用的是小词表，认不出词表之外的情绪词时会多报一条，按实际情况处理。

## 11. 翻译规则：brief 里的设计怎么进卡
设计写在 `02_brief`（乐理、编曲、flow 三条线在 `brief-creative.md` 汇合）；`suno-input.md` 只写 Suno 听得懂的东西。
- brief 里的级数、字母和弦、调式名、音步表，**不进** `suno-input.md` 的粘贴正文。音步体现在歌词本身；flow 设计表写成 HTML 注释放在歌词旁，不会被粘进 Suno。
- 律动句只占两个短语：数字 BPM 加拍型体感（`at 92 BPM with a laid-back groove`），最多再加一个和声动作（`creative/theory-pocket.md` 第 3 节）。
- 四个角色进乐器句（每件用动词写）；谁进谁出进段落标签（`creative/arrangement-roles.md`）。
- 每段标签只取这一段“唯一的变化”，写 1–2 个词。
- 题眼动机进 Intro / Outro 标签和乐器句（`creative/arrangement-roles.md` 第 8 节）。
- 曲风身份进 Style；身份词不进 Exclude（`creative/genre-identity/<曲风>.md`）。
- `check-input` 读 `brief-creative.md`，设计区没填的报 WARN。

## 12. 不要用的社区写法
| 写法 | 为什么不用 |
|---|---|
| Style 里写 `Avoid: …` 行 | 否定只进 Exclude（第 0 节第 4 条） |
| `[Is_MAX_MODE: MAX]` 一类伪标签 | Max Mode 是界面开关，写进歌词框会被当成歌词 |
| “空歌词框会被乱唱”（v5.5 时代的说法） | v6 界面写明歌词框留空就是纯器乐（第 1 节） |
| 用 Cover 当母带的固定滑块值 | 母带按 `release-spec.md` 在本地做；Cover 是大改（help 8105281） |
| 按流派给的固定滑块数值 | 首轮 50 / 50，第二轮起按 `style-vocab/_common.md` 的区间只动一个 |
| Style 里写 `NEGATIVE: no …` 行 | 同第一条；写这种例子的仓库只在 v5 上说过有效，没有对照 |
| 流派百分比（60% house, 40% jazz） | 没有对照测试；用“主导流派加一个点缀”表达主次 |
| 分贝、赫兹、混响秒数、swing 百分比 | 没有证据表明被解析；留下意思，写成词（`aggressive sidechain pumping`、`a long plate reverb`） |
| 按第几秒排结构 | 属于数字旋钮，没有证据；用段落标签和歌词行数 |
| “免费档 7 次终身下载” | 没有官方出处；下载额度以 `suno-capabilities.md` 的官方条目为准 |

## 13. 这首走原子流程时（开关 atoms，原子化升级 2026-11-21）
本节按首适用，不是看开关文件：这首的 project.json 写了 `"creative": {"atoms": "on"}`（`sp.py new … --atoms` 会写），或者没写这一项、但 `creative/switches.yaml` 的 `atoms` 是 on 而且 `02_brief/` 里有 `atoms-matrix.yaml`；都要总开关 `divergence` 也开着（同 SKILL.md“原子层”第一条）。老项目（没写 `creative.atoms`、也没有段落矩阵）、写了 `"atoms": "off"` 的歌、不走原子流程写的卡（用户要旧流程、Voice 或翻唱、别的 skill 建的项目）本节不适用，上面各节一字不变。走原子流程时，输入卡由 `sp.py compile` 从段落矩阵编出，流程见 `atoms-flow.md`。下面几条代替上面对应的写法；没提到的照旧：第 0 节第 1、3、4、5 条和第 2 条的“每个短语都带来新信息、不堆同义词”，第 1 节，第 5 节（Voice、Cover、对唱、Max Mode 见下面“编译器管不到的设置”），第 7–9 节，第 12 节。

**Style（代替第 0 节第 2 条的“8–12 个短语、约 250–600 字符”和第 2 节的五句、句子槽位）**
- P7c 起（第二轮盲听：同一配方、同一矩阵配手写 Style 过线，编译稿没过）编译器写成整句，形状照手写版：① 人声句带主副歌的唱法弧线，用矩阵里主歌、副歌各自的 V 原子组句（`Bright Korean male tenor vocal, rap in the verses that breaks into half-sung melodic rap on the hook`；没有主歌那一边时写 `with a belted chorus`），唱的 hook 原子并进来；② `<genre> at <BPM> BPM with <R 原子>`，跟拍子有关的段落事件接在后面（`the beat cutting out before each chorus`）；③ 签名声音（矩阵 `returns`）和应答原子（X.answer）按“名词 + 动词 + 对象”放在句首（`A kora riff answering the rap`，动词先用原子自带写法里的，矩阵 `phrases` 照旧优先；没有自带动词时，主歌是说唱、念白一类写 `answering the rap`，纯唱的歌写 `answering the vocal`），其余声音跟在后面，一到两句；④ mood 和全曲的事件（E、F、H 等，只在一段的人声效果也放这里），mood 里和人声句重复的半句不写；⑤ 一句混音句：写法以 mix 结尾的做句头（`Vocal-forward mix, ...`），整段录音、空间的写法自己成句（`A vast temple hall with incense-thick reverb`），否则舞曲类视图写 `Club mix with ...`，其余写 `Mix with ...`；只有一句 `X mix` 要补写法时，跳过点名了这首没有的乐器、乐队、编制的那一截（`Vocal-forward mix, close-miked and dry`），补不上就按视图句头写（`Mix with a mid-forward broadcast sound`）。不出现少于 4 个词的句子（短句并进相邻那句，`Instrumental only.` 除外）；mood 句太短时先接本首别的 E 原子的写法，还不够就并进前一句，不并进混音句。两条都在说往上推的（`crescendo into the chorus` 和 `long builds ... into each drop`）：一条是 E 维（整首的能量弧）、一条是 R 或 F 维（段落里的 build）时两条都写，E 那条改成指向矩阵里能量最高的一段（`a crescendo into the last chorus`，并列取最后一段）；E 的写法改不了方向时，以及别的组合，只留分高的那条，卡头注释写明，check-input 的 AM-06 不再报它缺。目标长度参照手写版 380–560 字符，硬上限照旧 1000。P7f 起（独立审查）：人声句里，主歌或副歌那一边剥掉 vocal 以后只剩形容词的，保留名词（`breaks into whispered vocals on the hook`，`rap` 本身是名词照旧）；开头那组人声原子（global，或每段主歌和副歌都有的）不加位置词；只有冷面唱（deadpan）、没有说唱或念白时写 `answering the vocal`；签名声音是贝斯时写成 `a slap bass line answering the rap`，不套 riff；对唱时声部原子不并进人声句（只用来写每段谁唱）；只在几段的单词律动原子接在流派句末尾（`..., drumless in the bridge`）；为了 1000 字符删掉的 E 原子不会再从 mood 补句里回来。
- 进 Style 的是文字通道的原子：`control` 是 strong 或 request 的，锚点和锁定里的 weak，以及矩阵 `phrases` 写了的。每个从它的写法（`suno.text`）里挑最合这首的一句：性别相反、点名这首没有的乐器、不用鼓组却写鼓的写法不用（P7f 起“不用鼓组”指缺鼓原子是 global 或每段都有；只在几段没有鼓时鼓组照样写，Exclude 也不排 drums），声部不对只降分；调和速度换成这首的。挑不出来就不写进 Style，编译报告会提醒，在矩阵的 `phrases` 里给它写一句。P7 起：声部和人声性别相反（男声歌的 `soprano`）也不用；乐器按原子库的乐器原子认（笙、古琴这类也认得），有鼓组时 kick、snare、hats 不算外来；check-input 当混音参数的写法（`sidechain`）排在物理描述后面。人声句：配方有人声性别、人声短语里没写时补进去（`Korean male vocal`，对唱照旧）；挨着的人声短语中心词相同只写一次（`speech-like and talk-rap delivery`）。P7b 起：矩阵写了 `genre`（一段英文流派词）时，编译器把它和速度写成一句，紧跟人声句（P7c 写成 `Vocal house and dance-pop at 124 BPM with a four-on-the-floor kick.`），从前 20 个词里开始，没写时编译报告提醒；矩阵 `returns` 的签名声音在它那一句里排第一个；声部和音色原子不会为了 1000 字符被删，音色的写法都写着另一性别时换成这首的性别词。
- 只在某几段出现的声音，编译器从矩阵算出它在哪里、带一个短位置词（P7c）：只在主歌 `in the verses`，只在副歌 `in the choruses`（人声类 `on the hook`），只在 Drop `on the drop`，只在 Bridge `in the bridge`，只出现一次 `in the second verse`、`in the last chorus`、`before the last chorus`；最多两处（`in the verses and choruses`、`on the drop and in the bridge`，预副歌和 build 让给主歌、副歌、Drop、Bridge）。global 的、出现在至少四分之三唱段里的、签名声音不加；说不清的（四遍副歌里中间两遍）不加，由段落标签说。矩阵 `phrases` 里的句子不自动加，要就写进句子里。写成 X.role 或 `over ...` 的底放在那一句最后（`... over a low drone bed`）。
- 全曲只写矩阵里的一个 BPM。矩阵 `key_in_style: true` 时才写调，写法照旧（`in A minor`）；调式词和转调照旧默认不写（D1）。
- 情绪不是原子：写在矩阵的 `mood`，编译器放在制作句前面。想自己润色整段 Style，写进矩阵的 `style`，编译器照样核对文字通道的原子是不是都在（AM-06）。
- 照旧：1000 字符、单一 BPM、物理词、无否定、无艺人名、无评价词、无方括号和冒号标签。描述词超过 12 个（CB-05）、人声句超过 19 个词（CB-11）只给数字（INFO），不再要求；乐器件数本来就没有检查，也不要求。流派名尽量少写，原子本身就是物理描述（设计稿 4.7）。
- 纯器乐：编译器以 `Instrumental only.` 开头，后面不必是四句（代替第 3 节纯器乐一条里的“四句”）；Exclude 先排 `vocals, singing`。

**段落标签（第 3 节第一条照旧，内容来源换了）**
- 每段写这一段和上一段换掉的原子。矩阵写了 `cue` 就原样用（超过 3 项、超过 12 个词会提醒）；没写时编译器按增减起草：`<x> enters`、`<x> out`，变薄的段写 `<a>, <b> and voice only`，不唱的段写 `<a> and <b> only`，第一段写它自己的原子；最多 2 项，整个标签（含段落名）不超过 11 个词。一段不超过 3 项照旧。P7 起：变薄是指只剩一两件声音、比上一段少、件件叫得出名字，而且没有一直垫在下面的底（`over a low drone bed`）；能量掉 4 级以上、落到 2 或更低的段也按变薄写，只写这一段自己的声音，global 里的鼓组和 R 维的打击乐、贝斯型留在画面里（P7c 起），global 里别的声音（T 维的贝斯也算）当作退出，编译报告会写明（要它们留着就写 cue，要它们真的退出就从 global 挪进各段）。进出按显著度排：鼓组、低音、乐器和声部、奏法和和声人声、其余，只在这一段出现的声音往前排；能量往下走时先写退出，第二项取剩下最显著的。提示用 3 个词以内的名词（`sheng chords`，不写 `sheng chords sustain`），不写段落名。P7b 起：这一段比上一段换了唱法（V 维，和声人声除外）或律动（R 维、鼓组）时，这些排在乐器进出前面（`[Chorus - belted, half-time]`；唱法和律动的音型直接写名字，鼓组和打击乐写 enters / out）；前奏里有签名声音时先点它的名字（只有它一件时写 `<名字> alone`，旋律乐器写 `<名字> riff`）。P7c 起：第一段把 global 的鼓型或律动和签名写在一起（`[Intro - kora riff over Jersey club kicks]`；第二轮前奏只写了签名，Suno 让鼓 27–42 秒才进），不用鼓的歌不加，要无鼓前奏就在矩阵写 cue；global 原子不会在中途写成 enters，only 的画面不会把 global 鼓组排除掉，能量往上走的段不写 only；原子自带的标签说停拍（`beat stops`）时，旁边不再点鼓、律动和退出。check-input 的 AM-14：Intro 和 Verse 1 都没有视图身份里的 R 维原子（global 也算）时报 WARN，Intro 写了无鼓的 cue 时只给信息。P7d 起：原子自带的举例标签里，点名了这首没有的乐器、乐队、编制的那一项不直接用（判断和 Style 一样，用原子库的乐器词表加 band 一类；808、synth、upright 这类都算 bass；声音原子可以点自己的名），先换这个原子的另一种短写法，没有就不进提示，编译报告写明（`[Verse - voice and one guitar]` 在没有吉他的歌里变成 `just two layers`）。P7f 起：举例标签说某件乐器进来（`bass enters`），而它或同家族的（808 也算 bass）上一段就在、是 global、或已在这一段的 only 画面里时，这一项不用；缺鼓原子（`R.perc.drumless`、`R.perc.beatless`）只放在几段时，那一段写 `drums out`、下一段写 `drums back`，不写 `drumless enters / out`，那一段的 only 画面不算鼓组；对唱（配方 `vocal_gender: duet`）时，按段放的声部原子写成那一段谁唱（`male`、`female`、`both`，排第一项），global 的声部不写。
- 起草时不写 bigger、biggest、full band、wall of sound 这类加满的词（按 `char_budget.py` 的 `BIGGER_RE` 词表认）；矩阵 cue 里写了，check-input 会问一句（CB-28b）。这首选了满编高潮类原子时都不管。

**歌词（代替第 3 节第二条）**
- 副歌每遍逐字相同照旧（本项目约定，2026-11-14；2026-11-21 维持）。例外只有两个，都要用户在当前消息里点名要（原话抄进 brief-atoms 第 0 节和 brief-creative 的 user_requests），Claude 不能为了新鲜自己选：末遍改一行（`L.function.final-chorus-line-change`，默认关）；每遍多一句的累积式曲式（`F.whole.cumulative`）。用户要了，把原子写进 compose-spec 的 locks 或矩阵；check-input 在 user_requests 里看到用户原话、而且副歌文字最多两种（或用了累积式曲式）时，才不报副歌文字不同（脚本不核对改的是不是末遍）；没有原话时照报，另报 AM-10。没要时，矩阵和 locks 里不放这两个原子。
- “标题在副歌出现两次”“两段主歌不同形”是 L 维原子（例如 `L.title.chorus-twice`、`L.function.verse2-advances`），由这首的组合决定，写进矩阵。
- 句长、押韵位置、音步按 PROMPT-SOP 铁律四（开关打开时怎么读，看 PROMPT-SOP 文末“原子层打开时另外遵守”）。开关打开时 `lint-lyrics` 有几条放宽了（P4 按设计稿 5.3.2 做的，见 `scripts/lyric_lint.py` 文件头）：相邻行字数差（LL-08）只在用了规整句长的原子时报，三行音步（LL-19）不查。
- 其余照旧：括号是应答层、数字写成文字、不写 (x2)、一段一种语言、`[Outro - ...]` 加 `[End]`，仍过 `lint-lyrics`。

**Exclude（代替第 4 节的选法）**
- 编译器先放纯器乐的 `vocals, singing`、单一性别的歌另一性别的人声、不用鼓组时的 `drums`，再从视图的滑坡原子轮流取词（`atoms/exclude-words.yaml`：每个滑坡先出第一个词，不够再轮第二个），最多 4 个；有视图时不保证凑够 2 个，不够就从 `exclude-catalog.md` 挑词补进矩阵的 `exclude`。Style 里写了的、视图身份里的、用到的原子已经说了的词不排除。也可以在矩阵的 `exclude` 里整段自己写。
- 第 4 节的“不排除 Style 里要求或暗示的东西”“排除只是降低概率”照旧。check-input 对“超过 4 项”“Exclude 为空”只给信息（INFO），写 no 或 without 仍是 ERROR，和 Style 冲突仍是 WARN。

**编译器管不到的设置（第 5 节）**
- 矩阵没有 Voice、Cover 两项，编译器写一行空的 `- Voice:`，不写 `- Cover:`。用 Suno Voice 或 Cover 的歌，这首先不开 atoms；一定要开，每次 `compile --force` 之后手动补上 Settings 的这两行，人声句去掉性别和音域，Vocal Gender 留空，矩阵写 `max_mode: on`。
- 对唱：compose-spec 写 `vocal_gender: duet`，每段谁唱写进矩阵那一段的 `cue`（例如 `cue: male`、`cue: both`）；歌词里原来的标签提示会被换成矩阵的。
- Max Mode：2026-12-18 起默认开（本项目约定）。矩阵写 `on` 或 `auto` 都编成 `Max Mode: On`，只有写 `max_mode: off` 才编成 Off；`target_length` 只作目标时长记录，不再决定 Max Mode。

**一首里换流派或换速度（第 6 节）**
- 做法 1（全曲同一速度、倍速切换）照旧，兼容规则 C03 把半速、倍速算作等价。做法 2、3 要两张卡：每一段各开一个项目（各有自己的 compose-spec、矩阵和卡），或者这首不开 atoms。做法 4（一张卡写多个 BPM）在原子流程里不做。① 照旧写明选了哪种。

**预检（第 10 节的口径变化）**
- 照旧是 ERROR：三个框的字符上限，标题或 Style 为空、唱的歌没有歌词，Variety，Exclude 写 no 或 without，艺人名，整行括号，v6-wild 没有用户原话。
- 新增 ERROR：AF12 兼容硬规则不过（有可用矩阵时按段查层数超过 6、低频主人、网格、原子声明的冲突，整首查速度带交集和原子声明的依赖；矩阵不能用时全部按整首查）。
- 新增 WARN：用了默认关的原子（AM-10，见 `atoms-flow.md` 第 5 节）。
- 降级：“没有任何结构标签”从 ERROR 降为 WARN；描述词数、人声句词数、没写数字 BPM（选了自由速度原子时不报）、段落名清单、Exclude 项数这类只给数字（INFO）；vocals first、标签提示比例、设计区检查不再报，“未听过的高风险槽”换成“首次使用未验证的原子”（INFO，AM-07）。有配方时，按小词表认情绪、制作、人声音色的几条不报，类目在不在由配方决定。
- keep 注释写在歌词来源里才留得住（`atoms-flow.md` 第 5 节）。

**设计怎么进卡（代替第 11 节）**
- 每个原子走哪条通道（Style 文字、段落标签、歌词、MIDI、本地后期、只写在 brief），看 `02_brief/compile-report.md`。
- 和声、旋律原子文字管不住：写在矩阵的 `design` 和 brief 里；用户说“这首要做和声”时，矩阵写 `midi: true`，编出 `02_brief/harmony-plan.yaml` 走 MIDI（设计稿 Q4）。Suno 只能“请求”的制作原子进 `02_brief/local-post.md`，什么时候补见 `atoms-flow.md` 第 8 节（Q8）。
- 级数、字母和弦、调式名不进粘贴正文，照旧（铁律 16）。

**资料边界（代替清洗闸里的“五句结构、8–12 短语”）**
- 借来的词进卡前仍过清洗闸：物理词、无艺人名、Exclude 裸词、1000 字符；句子怎么排由编译器定。
- 词不从 `style-vocab/<流派>.md` 取，从原子库取（`sp.py atoms query`、`sp.py atoms show`），不整库读。

**证据（代替本文第 3 行和 `producer-playbook.md` 第 3.1 节第 5 步、第 5 节写回模板的做法）**
- 开关打开时结论不写回流派模板的 `evidence`（那一项留给开关关着时的旧流程）。听题答案用 `sp.py atoms evidence add` 记下，够数再用 `sp.py atoms evidence apply --write` 改原子库（`atoms-flow.md` 第 8 节）；哪条视图身份听到了，写进那个视图的 `evidence`；中文发音的结论照旧记进 `pronunciation-zh.md`。

## 14. v6.1 的写法（2026-12-22）
官方只说了 v6.1 更听长提示、更听针对某一段的指令、更听歌词里的方括号指令（官方叫 production cues），没给任何写法示例，也没给数字【官方，help 15140993】。下面是由此推出的做法，**全部没有在本账号上对照测试过**。

1. **位置词更值得写。** 只在某一段出现的东西，写进 Style 时带上位置（`a cello line enters in the second verse`），同时在那一段的标签里写进出。两处说的要是同一件事。
2. **段落提示仍用连字符**，一段合计不超过 3 项。社区的 v6.1 示例用冒号加一句描述（`[Verse 1: quiet, intimate lead vocal]`）；哪种更听话没有对比。要测就同一张卡只换分隔符，每边至少 4 条，花积分，先问用户。测之前两种都别放宽。
3. **标签里可以写的四类事**：谁唱、怎么唱；哪件乐器进或退；密度；这一段怎么收。混音数字照旧不写。
4. **对唱**：v6.1 官方说进出更准。写法不变（段落级指定，Vocal Gender 不选），以前必须分段生成的对唱，可以先整首试一次。
5. **发闷**：以前为了补 v6 发闷而加的提亮词（`crisp`、`airy top end`），在 v6.1 上先不加，听了再说；写多了容易刺。
6. **中文、韩文咬字**：v6.1 官方说多语言发音更准。拼写替换、同音字替换先不做，唱错了再按 `pronunciation-zh.md` 修。
7. **长歌**：官方说后段不再掉质量。三分钟以上的歌先整首生成，不急着拆段。

### 编辑类指令怎么写（Song Editor、Replace Section、Simple 模式）
一条编辑指令写清六件事：来源（哪一条、哪几秒）、留什么、换什么、时间点、和前后的关系、哪些不许动【社区模板，未核实，suno-v6-cookbook，CC BY 4.0】。
| 场景 | 要写清的 | 容易出的问题 |
|---|---|---|
| 改一句词 | 原句和新句逐字写出；音节数和重音对齐；列出不动的（人声、速度、调、配器、前后歌词）；改词时不夹带新的风格要求 | 别的行被改；音节太多挤拍 |
| 换一段 | 先定这一段的任务（铺垫、抬起、揭晓、收束选一个）；先写好新词；密度对齐相邻段；说明要像同一场录音 | 副歌的重复性变弱 |
| 采样自己的歌 | 写明秒数和要采的元素；辨认度三选一：明显、半变形、藏成质感；采样只担一个功能 | 音高、节奏、音色全要保留，新编曲没有空间 |
| 拆一层再重做 | 点名要的那一层和每一层不要的；处理程度三选一：保持干、轻处理、大改 | 别的层漏进来 |
| 拼自己的两首歌 | 每个来源一个角色；点名谁是主导；写清各自在哪段进出 | 两个 hook 打架 |

### 出了问题怎么查
先砍半 Style；还不对就退到最小提示（流派、速度、人声三项）；确认基础对了，再一次加回一项【社区模板，未核实】。和第 9 节“一次只改一个变量”一致。

## 来源
- 2026-12-22 新增：https://help.suno.com/en/articles/15140993 ；https://suno.com/blog/v6-1-and-v6-1-wild-crisper-vocals-more-control-and-bigger-exploration ；https://github.com/MJorgin/suno-v6-cookbook （CC BY 4.0，编辑指令模板和诊断流程的出处，已改写）；https://github.com/naqashmunir21/awesome-suno-prompts （CC0）
- 官方：v6 FAQ https://help.suno.com/en/articles/13924481 ；模型 https://help.suno.com/en/articles/13924737 ；滑块 https://help.suno.com/en/articles/6141377 ；Exclude https://help.suno.com/en/articles/3161921 ；Vocal Gender https://help.suno.com/en/articles/10153473 ；词汇表与六条写法 https://help.suno.com/en/articles/9010177 ；Extend https://help.suno.com/en/articles/2409601 ；MIDI https://help.suno.com/en/articles/14594177 ；艺人名 https://suno.com/blog/building-the-future-of-music-responsibly
- 界面文案与 MCP 字段上限：https://suno.com/locales/en/create.json ；https://github.com/sanic732/SunoForge/blob/main/plugin/skills/sunoforge/references/DATA_SUNO_LIVE_2026-10.md
- 纯器乐没有开关：2026-11-12 本机 suno.com/create 核对（六段器乐按歌词框留空生成）。帮助中心没有找到 v6 纯器乐的说明；社区旧资料（v3–v5.5）写的是 Instrumental 开关，或在歌词框放 `[Instrumental]` 标签，都没有在 v6 上验证
- 人声在前：https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/main/skills/suno-engineer/SKILL.md ；v6 套件的顺序和长度（262–353 字符、8–11 个逗号短语）：https://github.com/MeriaApp/suno-prompt-guide/blob/main/data/kits.json ；长度 250–600 字符并写成句子：https://roo.beehiiv.com/p/best-suno-prompts-v6
- 换流派与换速：https://github.com/trumanzhongqiang/music-skill （style-prompts.md）；https://sunoprompt.com/music-elements/music-rhythm ；https://github.com/RealBombi/suno-songsmith/blob/main/suno-songsmith/references/genre-switch.md
- 曲式放标签：https://github.com/RealBombi/suno-songsmith/blob/main/suno-songsmith/references/prompt-architecture.md
- 社区：bitwize claude-ai-music-skills https://github.com/bitwize-music-studio/claude-ai-music-skills （reference/suno）；hookgenius https://hookgenius.app/learn/suno-v6-guide/ 与 https://hookgenius.app/learn/suno-prompt-guide-2026/ ；200 次单变量测试 https://james-palm.medium.com/reverse-engineered-200-suno-prompts-12-words-that-work-d8f06c0da727 ；对唱的提问帖 https://reddit.sentinel-team.org/posts/1so8m5n/snapshots/2026-04-18T02%3A00%3A04.501591Z
- 2026-11-17 升级对照的官方原文：https://help.suno.com/en/articles/11362561 （My Taste）；https://help.suno.com/en/articles/8105281 （Remaster）

## 资料边界
- 写卡时只读：这一首的 `creative/genre-identity/<曲风>.md`、`creative/theory-pocket.md`、`creative/arrangement-roles.md`、对应语言的 `flow/rhyme-<语言>.md`，以及上面列的工艺层文件。
- 外部风格合集、歌手拆解、和声进行表、flow 原型只作对照，不进粘贴框。
- 借来的词进卡前过清洗闸：五句结构、8–12 短语、物理词、无艺人名、Exclude 裸词 2–4 项。
- 接口、令牌、验证码、下载器、去水印类的库不读、不跑。
- 哪些外部资料能用、怎么清洗：`sources-boundary.md`；第三方来源和许可：仓库根目录的 `NOTICE.md`。
