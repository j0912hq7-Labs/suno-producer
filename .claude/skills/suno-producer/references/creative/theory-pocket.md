# 一页乐理（写卡时只打开这一页）

> 2026-11-17 升级新增（设计稿 6.1 U2、第 5 节）。要翻整本乐理才能写完卡，说明这页失败了，补进这页。
> 设计（级数、调式、音步、角色）写在 `02_brief`；`suno-input.md` 只写 Suno 听得懂的：一个 BPM 数字、律动词、大调或小调、一句和声疏密、段落进出。规则见 `suno-prompting.md` 第 11 节。
> 要锁和声、调式、转调，走硬通道读 `theory/harmony-midi.md`。

## 1. 五个律动词，各给谁、伤谁
| 词 | 给谁 | 不给谁（写了会伤身份） |
|---|---|---|
| straight | 流行、摇滚、多数电子 | 爵士、蓝调、shuffle 类 |
| swing | 爵士、蓝调、swing 类 | 电子、trap、流行抒情 |
| behind the beat（laid-back） | 民谣、爵士、bossa、R&B | 电子、说唱、朋克 |
| half-time | 桥段换感觉；trap 的体感 | 舞曲的主段落（会丢四拍底鼓） |
| four-on-the-floor | 舞曲、house、disco | 民谣、抒情、trap |

- 每首只写一个律动词，和 BPM 数字放在同一句：`at 92 BPM with a laid-back groove`。
- 拍子写感觉词，不写数字：`waltz`、`swaying 6/8 feel`、`12/8 slow blues`、`shuffle`。Studio 里改拍号不会传给生成模型【官方，help 10625089】。

## 2. 调
- 大调或小调二选一，要写时并进流派句：`at 96 BPM in G minor`。不写 `Key: G Minor` 这种冒号标签。
- 中国风才写 `Chinese pentatonic`。
- 慢歌 60–75 BPM 同时写 slow 或 half-time，防止被翻倍【社区】。trap 注明半速体感：`at 140 BPM with a half-time bounce`。
- **教会调式（dorian、lydian、mixolydian、phrygian）和曲中转调：Style 默认不写**（D1）。你在当前消息里要求、并且抄进 `brief-creative.md` 的 `user_requests` 时才写；否则 check-input 报 WARN。要真做出来走 MIDI。

## 3. 和声：只写一句疏密
- Style 里只写一句和声疏密，例如 `chords change every two bars in the verse and every bar in the chorus`。级数、字母和弦（`C-Am-F-G`）不写。
- 全曲最多一个和声动作，五选一：`tonic pedal`、`chords land on the one`、`minor-four color`、`major final chord`、`chords double in the chorus`。只有它就是 B 档那个新鲜点时，才写进情绪句。
- **和声节奏是最省事的拉开手段**：主歌、副歌换和弦的频率不同，本身就是段落对比（工具包 `mc-progressions` §3）。
- 四条段落和声判据只在 brief 里用：每段起始和弦不同、每段至少一个新和弦、只有副歌完全终止、每段乐句长度不同（`mc-harmony` §3.2）。
- 末段上行半音是生成模型的默认动作（`ai-defaults.md` H3），只留在 `form-catalog.md` 的 F22 当强提示。要真转调，走 Extend 或 Studio。

## 4. 中文声调（hook、句尾长音、最高音三个位置）
- 这三个位置做声调同向：用阴平、阳平配开口元音（a、o、e、ang、ong 一类）。
- 上声不落句尾长音；行尾连续两个上声算 FAIL。
- 依据：国语流行歌声调与旋律同向约 38%、倒字约 25%（Kirby 2023，经 woneway 引用；该仓库没有许可证，只引结论）。多音字、倒字的处理见 `pronunciation-zh.md`。

## 5. Suno 对乐理文字的实际响应（证据表）
| 决策 | 证据 |
|---|---|
| 速度 | 【社区】近似引导，慢歌 60–75 BPM 有被翻倍的报告；本机 1 条命中（140 BPM，估计 140.0） |
| 拍号 | 【官方】Studio 拍号只影响网格和节拍器，不传给生成模型（help 10625089）；感觉词有效【社区】 |
| 调 / 大小调 | 【社区】提高命中概率，不保证；本机无记录 |
| 调式、和弦进行、转调 | 无证据；社区认为“基本不可控”；danlex 的实验没测 Suno 是否真的转调 |
| 时长写进提示词 | 【社区，有音频证据】无效（danlex v113–117 五轮全失败） |
| 无调性写法 | 【社区，有音频证据】成品极短（danlex v130 十二音写法四条 0:19–0:48），所以 Exclude 不排 tonal / key（`exclude-catalog.md`） |
| 60 秒后循环 | 【社区】提示词约束 30–60 秒后衰减，长歌后段容易循环和弦（mttkllr field guide） |

拿不准一个乐理词有没有用时，按这张表：没有证据的不进默认句，写在 brief 里；想做实，走硬通道。
