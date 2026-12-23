# 深层乐理：和声计划与 MIDI（只在硬通道读）

> 2026-11-17 升级新增（设计稿 6.1 末段、6.7）。
> **只在 brief 的“控制通道”选了 MIDI 或 Cover 渲染时读。** 纯文字通道不读本文件，写卡用 `creative/theory-pocket.md` 那一页就够。
> 理由：级数、调式、转调写进 Style 基本听不到（`theory-pocket.md` 的证据表）；写进 MIDI 文件才是硬约束。MIDI 文件只告诉 Suno 弹什么音，不含声音；“Your MIDI shapes the bones of the song. Your prompt shapes everything else.”【官方，help 14594177】
> D1（2026-11-17 你选定）：教会调式、曲中转调在 MIDI 里正常写；Style 默认不写，你在 `user_requests` 里要求时才写。
> 证据等级：方法改写自工具包的 MIT 资料【社区】；“这样写 Suno 会照做”没有本机验证【补充，待测】。

## 1. 什么时候走这条路
| 想锁住的 | 走哪条 | 谁点 |
|---|---|---|
| 和弦进行、和声节奏、调式色彩 | MIDI 起歌：Create 页 Simple 模式上传 .mid【官方，help 14594177：桌面网页，Pro / Premier】 | 你本人（D2） |
| 想保住 Variety Off、Exclude、Max Mode | Cover 渲染：把 `sp.py midi` 渲染的预听 WAV 上传，走 Advanced 的 Cover【补充，待测 E7】 | 你本人上传（D2） |
| 只要一件乐器照 MIDI 演奏 | Studio MIDI 轨（Premier）：在聊天栏让它按 MIDI clip 生成音频分轨【官方，release notes 2026-09-17；help 13670529】 | 你本人，或另行授权后代点（`ego-operator.md` 第 4 节） |

- MIDI 起歌默认走 v6.1（2026-12-22：官方 MCP 上 v6.1、v6.1-wild、v6-wild 都能做；不写 `model` 会落到 v6.1-wild，要写明）。官方称 v6.1 跟 MIDI 跟得更紧。网页界面待核，界面真的只给 wild 时，按 `model-routing.md` 停下问你。“不能带歌词”是社区说法（`suno-capabilities.md`）。
- Simple 模式没有 Variety、Exclude、Max Mode，`check-input` 的这几条不适用【界面】。

## 2. 和声计划表
先在 brief 里写成表，再照着写成 YAML。每段一行：

| 段落 | 小节数 | 调或调式 | 级数骨架 | 和声节奏 | 终止 | 低音线 |
|---|---|---|---|---|---|---|
| Intro | 4 | A dorian | i – IV | 两小节一和弦 | 无 | 根音持续 |
| Verse | 8 | A dorian | i – IV – i – v | 一小节一和弦 | 半终止（停在 v） | 级进下行 |
| Pre | 4 | A dorian | iv – v | 两拍一和弦 | 无 | 上行 |
| Chorus | 8 | A dorian | ♭III – IV – i | 两拍一和弦 | ♭VII – i | 跳进 |
| Bridge | 6 | A aeolian（同主音换色，还原 6 变降 6） | iv – ♭VI – v | 一小节一和弦 | 停在 v | 根音 |

- **和声节奏是最省的拉开手段**：主歌、副歌换和弦的频率不同，本身就是段落对比。模型擅长“是什么和弦”，不擅长“什么时候换”，所以改换的时机比换和弦更有效（工具包 `mc-progressions` §3 的思路）。
- **四条段落判据**（只在 brief 里核对，`mc-harmony` §3.2）：每段起始和弦不同；每段至少一个新和弦；只有副歌出现完全终止；每段乐句长度不同。四条都没做到的两段，听起来是同一段。
- **套路警戒**：计划表命中 I–V–vi–IV、vi–IV–I–V、I–vi–IV–V、IV–V–iii–vi（`ai-defaults.md` H1）时，在 brief 写一句“为什么仍然选它”；或保留进行、改和声节奏；或换一个功能相同的进行。
- **小节数**：不必都是 8 的倍数（H2、R2）。有一段是 6 或 10 小节，写明为什么。
- **主旋律**：MIDI 里可以放一条旋律，也可以只放和弦和低音，旋律交给 Suno。要保旋律就放；只想锁和声就不放。

## 3. 调式特征音
调式按“同一个主音的大调或小调改了哪个音”来想，不按“从别的音起的大调”来想（`guitar-theory/theory/modes.md` 的平行思路）。特征音就是那一个改动，计划表里要让它落在和弦或低音上，否则听起来就是普通大小调。

| 调式 | 和谁比 | 特征音 | 色彩 | 让它出现的和弦（以 A 为主音举例） |
|---|---|---|---|---|
| Lydian | 大调 | 升 4 | 飘、梦 | I – II（A – B） |
| Mixolydian | 大调 | 降 7 | 布鲁斯味的大调、摇滚 | I – ♭VII（A – G） |
| Dorian | 小调 | 还原 6 | 有希望的小调、爵士 | i – IV（Am – D） |
| Phrygian | 小调 | 降 2 | 暗、异域 | i – ♭II（Am – B♭） |
| Aeolian | 小调 | 无 | 默认小调 | 作为对照 |
| Locrian | 减 | 降 5 | 不稳定 | 只作短暂色彩 |

- Dorian 没有完全终止（`mc-harmony` §3.1），副歌收束用 ♭VII – i 或停在 IV。
- 中国风五声调式：近关系的五声转调在旋律上看不出来，转调感全靠和声承担（`mc-modulation` §2.2）。计划表里让新调的那个音落在和弦里。

## 4. 转调：距离决定性格
曲中转调写在 MIDI 里；要靠文字让 Suno 转调，走 Extend 换 Style，能否转准未验证（`suno-capabilities.md`）。

| 方向 | 性格 |
|---|---|
| 上行半音 | 情绪抬升；末段升半音是生成模型的默认动作（H3），只在你明确要时用 |
| 下行半音 | 远关系的冲击，不需要特殊手法 |
| 上行全音 | 汹涌 |
| 下行全音 | 自然的终曲感、分量感 |
| 上行小三度 | 大调：华丽壮大；小调：微妙换色 |
| 下行小三度 | 大调：明亮安定 |
| 同主音大小调 | 直接的明暗切换 |
| 关系大小调 | 最平滑的明暗切换 |
| 属调、下属调 | 共同和弦最多，最平滑 |
| 三全音 | 最远，架好过渡就最有戏剧性 |

- 末段想“更强”时，先考虑四种替代：下行全音、上行小三度、不转调改编制、同主音切换。多数时候改编制才是正解（`mc-modulation` §6.1；`creative/arrangement-roles.md`）。
- 仍要升半音：让它和一个编制事件同时发生（撤掉一件、加进一件），并在 brief 写一句为什么在这里转。写不出就不转。
- 只停一小节的借用和弦、副属，不算转调，算离调。

## 5. 九步重配和声：什么时候退回
一个进行太平时，可以按顺序试：七和弦化 → 代理替换 → 插副属 → 属和弦二五化 → 三全音代换 → 借小调下属 → 减七、分数和弦、挂留 → 张力音 → **第 9 步：是不是做过头了**（`mc-harmony` §7）。

退回条件（满足任意一条就退回上一版）：
1. 把升级版和原版轮流放，**说不出升级版好在哪**；
2. 和弦切得比歌词的意群还碎（一个词跨两个和弦以上，不是有意为之）；
3. 这首的大新鲜点已经在别处（策略卡、融合、签名乐器），重配会变成第二个新鲜点（`ai-defaults.md` 第 3 节）；
4. 曲风身份里写着“和声简单”（民谣、朋克、trot 这类），重配把身份改了。

升级的复杂度不是分数。选哪一版由这段要什么色彩决定，不由“高级程度”决定。

## 6. 写成 YAML，交给 `sp.py midi`
计划表定下来后，写成 `02_brief/harmony-plan.yaml`，格式以 `templates/harmony-plan.yaml` 为准（字段名、可选项都看那份模板；下面只是示意，和模板不一致时以模板为准）：

```yaml
key: A
mode: dorian            # major | minor | dorian | lydian | mixolydian | phrygian | ...
bpm: 92
meter: "4/4"
sections:
  - name: Verse
    bars: 8
    chords: [i, IV, i, v]
    bass: root              # 低音型见第 7 节
    voicing: close          # 排列见第 7 节
  - name: Chorus
    bars: 8
    chords: [bIII, IV, i]
    voicing: open
    bass: fifths
```

写好计划后用 `sp.py midi` 生成 `.mid` 和一条预听 WAV（钢琴加贝斯的干净渲染），参数看 `sp.py midi --help`。
- 先自己听预听 WAV 的和声对不对，再上传。预听 WAV 只用来检查和 Cover 渲染，不进交付包。
- 上传、MIDI 起歌、Cover 的点击由你本人做（D2）。每次花积分前按项目预算确认。
- 生成后用 `sp.py audit` 的分窗调估计和色度对照计划，看 Suno 有没有照做；结果写回 brief 和流派模板的 `evidence`。

## 7. 编配字段：排列、织体、低音、鼓（2026-12-22）
`sp.py midi` 除了和弦、低音、旋律，还能把下面这些写进 MIDI。字段全部可选，完整示例在 `templates/arrange-plan.yaml`；一个都不写，输出和以前逐字节一样。

| 字段 | 写什么 | 什么时候用 |
|---|---|---|
| `voicing` | close（密集）、open（开放）、drop2、drop3、rootless（去根音）、shell（根三七）、block（旋律在最上面） | 主歌密、副歌开，靠音区拉开；爵士、R&B 用 rootless 配单独的贝斯 |
| `voice_lead` | true / false | 相邻和弦选移动最少的排列。写了 voicing 就默认开 |
| `comp` | block、half、quarter、eighth、push、arp-up、arp-updown、alberti、offbeat、charleston、tresillo | 和弦怎么弹。主歌少弹、副歌多弹，是最省的段落对比 |
| `bass` | root、pulse、eighths、fifths、walking、octave、octave-bounce、syncopated、tresillo、offbeat、sub808、late16、rnb、tumbao、pedal-tonic、pedal-dominant、none | 对着底鼓写；late16 让开底鼓，pedal 做持续低音 |
| `approach` | auto、chromatic、step、dominant、none | 进下一个根音前的那个音 |
| `drums` | 内置型的名字；`{from_atom: R.kit.xxx}` 直接取原子库里的网格；`{rows: {...}, unit: 16th}` 自己写 | 听一条节奏原子的型用 `sp.py midi --groove R.kit.xxx --out <目录>` |
| `fill`、`crash` | none、last-bar、stop；true / false | 段尾过门、停拍、段首镲 |
| `swing`、`offset_ms`、`humanize` | 50–75；按件写毫秒；0–1 | 摇摆 52–58 是轻微，三连音约 67。humanize 的随机种子固定，结果可重复 |
| `pad`、`counter` | true；第二条旋律 | 铺底和对位线各占一轨 |
| `meter`、`bpm_end` | 段内换拍号；段内渐慢或渐快 | 尾奏渐慢、桥段换 3/4 |

- **从谱子起**：`sp.py midi --from-sheet <谱.txt> --out <目录>` 读 lead sheet 文本：`|` 分小节，`|: :|` 反复，`1.` `2.` 房子，`%` 重复上一小节，`(DC)`、`(Fine)`、`(Coda)`。
- **报告里多了几项**：声部平均移动几个半音、平行五八度几处、旋律强拍落在和弦外音的比例。它们是提示，不是对错。
- **鼓轨**：标准 MIDI 第 10 通道。Suno 认不认上传 MIDI 里的鼓没有实测；要给 Suno 用时先出一份 `drums: none` 的，别让一条不确定的轨影响和声。
- **这些默认值都没有听过**：排列的中心音、人性化的幅度、重音和鬼音的力度全是设计假设。

## 来源
工具包 = 一份第三方 MIT skill 的合集（没有随仓库发布，见 `references/glossary.md`）。只改写方法，书摘、谱例、书中例句都没有搬。
- `01-作曲理论与和声\mc-harmony\SKILL.md` §3.1–3.2、§7（MIT，jtydhr88-music-composition-skills）
- `01-作曲理论与和声\mc-progressions\SKILL.md` §3（MIT）
- `01-作曲理论与和声\mc-modulation\SKILL.md` §2.2、§4、§6（MIT）
- `09-乐器演奏与MIDI\guitar-theory\theory\modes.md`（MIT，Cabbagito-guitar-theory-skill）
- 官方：https://help.suno.com/en/articles/14594177 （MIDI in Create）；https://help.suno.com/en/articles/13670529 （Studio 2.0）；https://help.suno.com/en/articles/13670593 （MIDI in Studio）；https://suno.com/release-notes （2026-09-17 Studio MIDI 改进）
- 编配层的思路（2026-12-22，只取思路、自写代码）：https://github.com/libraz/midi-sketch （声部、低音型、人性化）；https://github.com/felixroos/leetsheet （lead sheet 文本写法）；https://github.com/GiantSteps/drum-pattern-datasets （没有许可，只看了鼓网格的行列写法，没有用它的数据）
