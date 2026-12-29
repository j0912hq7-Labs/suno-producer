---
name: suno-producer
description: 用 Suno（最新旗舰模型）制作发行级歌曲的总编排 skill：风格方案 → Suno 提示词与预检 → 生成（官方 Suno MCP，或在 ego lite 里代填表、点生成，或用户手动）→ 分轨导入 → 混音 → -14 LUFS 母带 → 技术验收 → 最终音乐 / 伴奏 / 人声 / 分轨 / REAPER 工程交付包。用户给出歌曲、歌词、人声、伴奏、参考资料，或只给文字思路（流派、情绪、主题）时使用；也用于“做一首歌”“出伴奏”“母带”“出工程文件”“检查 Suno 输入”“处理 Suno 下载的文件”；后期：“混音”“修音”“人声处理”“扒带”“扒谱”“出谱子”“伴奏升级”“音质修复”“挂效果器”；以及本地拆歌和改编：把整首歌分离成人声、鼓、贝斯、吉他、钢琴等分轨，识别和弦，按和弦或小节截取片段、切采样，变速变调，组装 REAPER 多轨工程，整曲换风格、换声。EN – make a song with Suno, write Suno prompts or lyrics, mix, master, fix vocals, split stems, transcribe to MIDI or sheet music, build a REAPER session. KO – Suno로 노래 만들기, 가사·프롬프트 작성, 믹싱, 마스터링, 보컬 보정, 스템 분리, 채보, 악보.
argument-hint: <new 歌名 | finish 歌名 | check-input 文件 | env>
---

# suno-producer

**分工：Suno 负责作曲、演唱、初混；本 skill 负责 Suno 之前（brief、提示词、预检）和之后（导入、分轨、母带、验收、工程包）的一切。**
Suno 没有已文档化的公开 REST API（2026-11-05 核实），但官方现已提供 **Suno MCP**（`https://api.suno.com/mcp` OAuth，生成、查库、歌词对齐、节拍分析已实测可用；上传、下载、分轨、曲库同步可结合 `sp.py mcp-upload` / `mcp-fetch` / `library-sync` 完成，见 `references/suno-mcp.md`），也可以在 ego lite 浏览器里操作 suno.com（`sp.py ego`，见 `references/ego-operator.md`），或用手动操作卡，或用 **MIDI 起歌**（Simple 模式，默认 `v6.1`，见 `references/suno-capabilities.md`）。其余全部本地脚本化，不依赖第三方逆向 API。

```
PY = <工作区>\.venv\Scripts\python.exe        # 由工作区的 install.cmd 建好，见 INSTALL.md
SP = <工作区>\.claude\skills\suno-producer\scripts\sp.py
用法: & $PY $SP <命令> ...        # 命令一览: & $PY $SP --help。不要用裸 python：有的电脑上它是应用商店占位程序
```

| 用户要做的事 | 命令 / 动作 |
|---|---|
| 检查环境 | `sp.py env` |
| 开一首新歌 | `sp.py new <歌名> --genre <模板、视图或技术档案 id> --mode A|B --atoms`（2026-11-23 起新歌默认走原子流程；用户要旧流程、用 Voice 或翻唱时不加 `--atoms`，见下面“原子层”）；先试水时加 `--quick`（快速试样：设计区只要 3a 音步、3b 四角色、3c 题眼与动机；进冲发行轮次时把 project.json 的 `workflow` 改成 `full`） |
| 预检 Suno 输入 | `sp.py check-input projects\<歌>\03_suno_inputs\suno-input.md`（加 `--strict` 时提示词质量警告也算不通过） |
| 生成前核对 | `sp.py preflight <歌>`：check-input，只报告，不发许可（`sp.py permit` 已停用，等同于它）。2026-11-12 起的本项目约定：不要许可，也没有 hook 拦截页面操作 |
| 在 Suno 上生成 | **方案 C（MCP）**：已连 Suno MCP 时先 `sp.py mcp-payload --project <歌>` 编译参数 → MCP `audio-create` / `audio-wait` / `audio-retrieve` → 用户在站内试听选定；**方案 B**：未连 MCP 或要在页面上精调时用 ego lite：`sp.py ego doctor` → `sp.py ego fill <歌>`（填好并逐项回读，不点创建）或 `sp.py ego create <歌>`（一致后点一次创建，记 `takes.csv`；中途停了用 `sp.py ego collect <歌>` 补记，不再点），见 `references/ego-operator.md`；ego 用不了先走 Claude in Chrome（`references/chrome-operator.md`，先核对 deviceId），再不行才用手动操作卡，换通道要告诉用户。选定以后怎么取音频见下一行。模型按 `references/model-routing.md`：默认 v6.1，用户明确要求才走 v6.1-wild。**Max Mode 默认开**（本项目约定，2026-12-18；积分翻倍）；用户说这首不开就关。**第一次花积分前先问用户**（这次花多少、预算、Max Mode 翻倍），用户说长期授权后才不再逐首问，见 `references/ego-operator.md` |
| **取音频** | **要发行或商用**：由用户本人在 suno.com 官方下载 WAV 和分轨（付费档，占当月下载额度）；用户同意占额度时也可以走**方案 A**：MCP `audio-download` + `sp.py mcp-fetch`。**试听、挑选、内部处理**：可以 `sp.py studio-export <clip_id> --project <歌> --ingest` 从 Studio 导出整曲 WAV+MP3。条款没写明 Studio 导出算不算合规下载，用它做出来的版本要发行时，先换成官方下载的 WAV 再跑一遍（`references/rights-and-tos.md`） |
| **MCP 上传 / 导出 / 下载 / 同步** | `sp.py mcp-payload`（Mode C `suno-input.md` → `audio-create` 参数）；`sp.py studio-export <clip_id> --project <歌> [--ingest]`（在 ego lite 的后台空间里做，没开就停下提醒；走 Studio Single-track 导出整曲 WAV+MP3，再把 STUDIO 副本移到回收站；按钮要求解锁就停下不点。用于试听和内部处理）；`sp.py mcp-upload`（配 `*-upload-create`）；`sp.py mcp-fetch`（配 `audio-download`，原样无损写入、尊重 `requires_credit`）；`sp.py library-sync`（同步 `takes.csv`）。详看 `references/suno-mcp.md` |
| 导入下载 | 用户把 WAV + 分轨放进 `projects\<歌>\inbox\`（分轨 ZIP 先解压到子文件夹，文件夹名带 stems），`sp.py ingest <歌> [--stem-take 1|2]`（Suno 12 轨双套下载带 Take 1/2 时可加 `--stem-take 1` 自动择一并记入 `project.json`；也可用 `--assign 文件名=角色`） |
| 要留多条 take | 每条一个项目（`sp.py new <歌名>-b ...`；原子流程的歌加 `--atoms`，再把原项目 `02_brief/` 的 compose-spec、atoms-recipe、atoms-matrix、brief-atoms、brief-creative 复制过去，project.json 写 `"variant_of": "<原项目文件夹名>"`，审计和评分卡才按同一份配方和矩阵核对，见 `references/atoms-flow.md` 第 7 节），一个项目只放一条 take 的分轨 |
| 段落定位 | `sp.py transcribe <take.wav> --project <歌> --write-sections`（whisper 模型不随仓库提供，下载后放到工作区 tools\whisper-models\，见 INSTALL.md；模型不在时手填 project.json 的 sections） |
| 生成后审计 | `sp.py audit <take.wav 或 项目>`：能量弧、段落对比、副歌相似度、调、网格偏移、AI 默认旗标、照做率；结果进评分卡和极致线 |
| 听歌检查（不用下载，0 积分） | `sp.py listen ask <歌>` 出盲问 → MCP `audio-listen` + `audio-listen-wait`（每条 take 问 2–3 次）→ 每个回答存成文件跑 `sp.py listen add <歌> --take <id> --answer-file <文件>` → `01_analysis/listen-report.md`。生成完先跑它：签名声音丢了（CUT）或照做率低的 take 不必给用户听；结论是 AI 判断，见 `references/suno-mcp.md` |
| 第二、第三耳朵（本地显卡） | `sp.py ear2 check <歌> --take <id> --audio <wav>` 用本地 MOSS-Music-8B 和 Music Flamingo（非商用许可，只投票；两个都要自己装，需要显卡）逐项短问，作为一票并进 `listen` 投票；`sp.py ear2 describe <音频>` 描述任意音频（参考曲、旧歌）。`sp.py ear2 status` 看装好没有。只当多票之一，见 `references/local-studio.md`「第二耳朵」 |
| 评分卡预填 | `sp.py scorecard <歌>`：把审计和 QC 的自动项填进评分卡（`scorecard-filled.md`），听的项和五道听题留给用户 |
| 阈值校准 | `sp.py calibrate`：攒到 3–5 首后，统计各旗标在 KEEP / CUT 两组里的出现率，只报告不改阈值 |
| 选曲检查（G2） | `sp.py qc <take.wav> --pre-master --genre <id> --out <目录>`：母带才决定的项显示 NA |
| **一键后处理** | `sp.py finish <歌> [--genre id] [--take 整曲文件名] [--stem-take 1|2] [--assign 文件名=角色] [--ref-analysis 参考.json] [--reference 参考.wav] [--match-reference 参考.wav]`。有多个整曲时必须 `--take`；上一轮的输出会归档到 `_archive\`，不会混进新一轮；有阻断项时在母带之前就停下 |
| 单项 | `analyze` `stems`（支持 `--reuse-cache`，有和声轨时同步产出 `06_mix/instrumental_with_bgv.wav`） `master` `qc` `pack`（`master`、`qc` 必须带 `--out`；`analyze` 不带 `--out` 就不写文件）。用 `--help` 看参数 |
| 歌词检查与离线工具 | `sp.py lint-lyrics <suno-input.md> --project <歌>`（`check-input` 自动调用）；`sp.py lyrics <输入> --mode cantonese|mandarin|homophone|normalize`（100% 离线粤拼 `ToJyutping`、普通话拼音与多音词消歧、同音替字建议、输入卡规范化与缩写加点） |
| 硬控制通道：MIDI | `sp.py midi <harmony-plan.yaml> --out <目录>`：生成 .mid 和预听 WAV；计划格式见 `templates/harmony-plan.yaml`，要写声位、伴奏型、贝斯走法、鼓型和填充的用 `templates/arrange-plan.yaml`；说明 `references/theory/harmony-midi.md` |
| **本地工作室**（2026-11-21） | `sp.py tools` 看本机工具；`separate`（整曲拆成人声、鼓、贝斯、吉他、钢琴、其他；`--mode 4stem` 用 SubRoformer，分出来的轨能进要发行的成品；输出采样率默认跟源一样）、`chords`（和弦时间轴 / MIDI / 和声计划草稿；装了 lv-chordia 就两家一起听，认转位，`--engine own` 是以前的走法）、`cut`（按秒、小节、和弦、段落，及 `--smart-segments` 低能量边界分段）、`stretch`（保音高变速、变调）、`session`（任意分轨组装 REAPER 工程，可命令行渲染）、`suno-prep`、`audio2midi`、`render-midi`。流程见 `references/local-studio.md` |
| **后期层**（2026-12-22） | 一条命令：`sp.py post <歌> --upgrade`（量 → 伴奏升级 → 人声和各轨处理 → 混音 → 母带 → 检查 → 和原整曲母带等响对比，两版都留，不替换主版本；3 分钟的歌约 8–10 分钟，不要伴奏升级就去掉 `--upgrade`）。单步：`measure` 测量、`vocal` 人声（修音、骑行、压缩、去齿音、空间、合成和声）、`mix` 分轨混音、`moves` 只在某几拍上做的手法、`fx` 单个效果器（66 个）、`versions` 加速版、放慢加混响版、补尾巴、几段拼接（点名才做）、`upgrade` 伴奏升级（低频加固、鼓叠层、采样乐器重演、音质修复）、`session-mix` 带效果链的 REAPER 工程、`post-atoms` 查后期做法。先读下面“后期层”一节 |
| **扒带扒谱**（2026-12-22） | `sp.py notes <歌>`（分轨 → 干净的 MIDI、拍点、力度；装了 dettato 就先用它）→ `sp.py score <歌> [--pdf]`（主旋律谱带歌词和和弦、贝斯谱、鼓谱、键盘谱、六线谱、总谱、简谱）。自动转写只能当草稿，报告里写明每条轨有多可信。说明 `references/post/transcription.md` |
| **母带后检查和发行打包**（2026-12-22） | `sp.py gates <歌>`（编码后真峰值、单声道、小喇叭、各平台回放推算，只报告）；`sp.py deliver <歌>`（带标签的 WAV / FLAC / MP3 / M4A、歌词时间轴、TV 版、30 / 60 秒剪辑；用到权重不能商用的分轨会提醒）。放在最后一次 `finish` 之后：`finish` 重跑会把 `08_delivery` 移进 `_archive` |
| 项目安全清理 | `sp.py cleanup <歌>`（只扫描不删：`inbox` 残余临时分片与 `_archive/<时间戳>/{05_stems,06_mix}` 旧档，写进 `01_analysis/cleanup-plan.json`）；确认后运行 `sp.py cleanup <歌> --execute` 全量白名单复核放行，绝不删 `project.json`、`07_master`、`08_delivery` |
| 全流程自测（合成音频） | `sp.py selftest`；后期层 `selftest-post`（`--only <套件>` 只跑一套）；升级 `selftest-upgrade`；原子 `selftest-atoms`；本地工作室 `selftest-studio`；ego 与创作页表单 `selftest-ego`；MCP 与工具箱 `selftest-mcp`；零僵尸检查 `sp.py roles --check --privacy` |

> 开关 `atoms` 打开时（原子化升级 2026-11-21；2026-11-23 起新歌默认打开，哪些歌不开见下面“原子层”一节），开歌、写卡、预检、迭代、交付改按 `references/atoms-flow.md`，那里有命令、新旧规则对照和要读的文件。

## 铁律

1. **外部依赖先声明再降级。** 本地目录、Suno 能力、第三方服务、软件功能：不可用/未确认就先写明，再给降级方案和风险；绝不假设接口或功能存在。
2. （2026-11-24 删除：素材权利闸门。流程里不设这道闸门，不逐项追问素材是谁的；上传和发布的素材由使用者自己负责有权使用，Suno 也会自己拦截第三方录音和歌词。）
3. **不向用户要审美判断。** 给 A/B/C 三选一 + 推荐 + 理由；反馈用填空模板（`templates/brief.md`）。
4. **Claude 听不到音频。** 评分卡里标“听”的项必须向用户提选择题；标“自动”的项由脚本对下载的 WAV 判定。
5. **生成前必须预检**（`check-input`）：字符数、无艺人名、Variety=Off、Max Mode 规则、歌词括号规则（MIDI 起歌走 Simple 模式，Variety 规则不适用）。艺人名检查只是尽力而为（清单有限，普通词只警告），Claude 仍须自己通读一遍提示词。提示词质量类警告（Style 缺 BPM、情绪、制作、人声音色；Style 里有否定或多套速度；副歌文字不一致；Exclude 未考虑等）不阻断，但每条都要处理，或在 `suno-input.md` 里写明保留理由。
6. **一次只改一个变量，每个 take 记入 `takes.csv`。** 每首歌最多迭代 3 轮，超过先停下告知用户，由用户选择换模型或换方案。来源建议同一个提示词至少看 4 条 clip 再下结论；每轮点几次 Create 以 brief 第 5 节为准，一轮有 4 条时的试听办法见 `references/producer-playbook.md` 第 2 节。
7. **音频只来自 Suno 官方渠道。** 要发行或商用的用 suno.com 官方下载（WAV / 分轨）；Studio 导出只用于试听、挑选和内部处理。不用流式地址、录屏、第三方封装接口；它们会危及商用权。**不集成、不运行**任何绕验证码、拿 Cookie 当凭证、走非公开接口的第三方封装（违反条款）。
8. **任何步骤都不得以移除或篡改 Suno 水印、指纹、元数据为目的。** 原始下载文件逐字节保留；母带和合成是新文件，不带源文件标签，这一事实要告诉用户（`references/rights-and-tos.md`）。
9. （2026-11-24 删除：发行级手续。不填 rights.md、不重读条款、不写 RELEASE_CLEARED，TECH_PASS 就是终点。）
10. 模型不写死：每次生成前读 Suno 模型选择器，选最新的非 mini 旗舰，把实际名称记入 `takes.csv`。
11. 采样率/位深永远以 ffprobe 实测为准，不重采样、不伪升采样（除非用户明确要 Hi-Res 版并接受其无新增信息）。
12. 响度：流媒体主版本 −14.0 LUFS-I ±0.5，真峰值 ≤ −1.0 dBTP（本项目约定，2026-11-05）。
13. **suno.com 默认在 ego lite 里操作，只用这台电脑上的浏览器。** 先在 ego 里登录好 Suno；没开用 `sp.py ego doctor --open`（桌面快捷方式），不直接启动 ego.exe；打不开或没装就告诉用户，不悄悄换。Claude in Chrome 是第二条通道，走它之前先看 `list_connected_browsers`：用户在 CLAUDE.md 里指定了 deviceId 就必须是那一个；没指定时连着多个用 `onThisComputer: true` 的，不是本机就停下说明（`references/chrome-operator.md`）。Create 只点一次；验证码、登录、付费、条款弹窗一律交还用户。2026-11-12 起没有 hook 拦截，也不发许可（本项目约定）。操作在本地没有结果时，先怀疑设备。
14. **跑 `finish` 前先核对下载。** 要有这条 take 的 WAV 和分轨，时长对得上；只有 MP3 或分轨不全时先告诉用户。
15. **新脚本只用 numpy、scipy、soundfile、pyloudnorm、PyYAML（可加 soxr）。** 不得依赖 librosa、numba、pandas、pedalboard、resampy：Windows 智能应用控制会拦截它们的原生模块，拦截名单还会变。要用它们的功能，先看 `scripts/sac_compat.py` 里有没有替代；不要为此关闭智能应用控制，也不要给被拦的文件签名或替换它们。`sp.py env` 会逐个真实导入并标出被拦的包。要 torch、tensorflow 的本地工具（分离、换声、音频转 MIDI）装在各自的独立环境里，只能通过 `studio_tools.run_external` 用子进程调用，不进主环境（`references/local-studio.md`）。
16. **每个音乐决策写明通道与证据等级。** 和弦级数、调式、音步表、角色分工写在 `02_brief/brief-creative.md`；`suno-input.md` 的粘贴正文只写 Suno 听得懂的物理词、律动词、段落进出和歌词本身（`references/creative/theory-pocket.md` 的边界表）。文字管不住、又必须做实的，走硬控制通道（`references/suno-capabilities.md`）。Style 默认不写调式和转调，用户要求时才写（原话抄进 brief 的 `user_requests`）。
17. **仓库里每个文件都有角色。** 新加文件先登记 `references/file-roles.yaml`，`sp.py roles --check` 不过不发布。

## 流程（状态机，存于 `project.json.status`）

`INIT → ANALYZED → BRIEF_OK(G1) → PROMPT_OK → TAKES → STEMS_IN → MASTERED → TECH_PASS`

脚本只会写 `TAKES`、`STEMS_IN`、`BLOCKED`（ingest 有阻断项，已停下）、`MASTERED`、`TECH_PASS`；其余由 Claude 手动推进。**`TECH_PASS` 是流程终点（2026-11-24 去掉发行级手续）。**

详细步骤与闸门：`references/workflow.md`。两种模式的输入/输出边界：`references/modes.md`。

## 何时读哪份参考

> 外部公开资料（第三方 skill 仓库、流派档案）没有随仓库带，也不在任何一首的必读里；要用时按 `references/sources-boundary.md`。`style-vocab/`、`genre-identity/`、`flow/rhyme-*` 每首只读这一首用到的那一份。文档里的“设计稿”“r01–r18 调研”“本机实测”“本账号”是什么意思，见 `references/glossary.md`。

| 需要 | 读 |
|---|---|
| 写 Suno 提示词 / 歌词（每首必读） | `references/suno-prompting.md`（规则）→ `references/creative/theory-pocket.md`（一页乐理与边界）→ `references/creative/arrangement-roles.md`（四角色、动机、签名）→ `references/creative/genre-identity/<曲风>.md`（只读这一首的那一份）→ `references/style-vocab/<流派>.md`、`vocal-tags.md`、`structure-tags.md`、`exclude-catalog.md` → `genre-templates/*.yaml`；歌词 `references/creative/lyric-craft.md`、`references/flow/flow-design.md`、`references/flow/rhyme-<语言>.md`（说唱加 `rap-flow.md`）；中文发音 `pronunciation-zh.md` |
| AI 默认清单（H/R/A/M/L/V/P 编号） | `references/ai-defaults.md` |
| 模型路由（v6.1 / v6.1-wild） | `references/model-routing.md` |
| 和声锁定、调式、转调（走 MIDI / Cover 渲染时） | `references/theory/harmony-midi.md`、`templates/harmony-plan.yaml` |
| 外部资料能不能用 | `references/sources-boundary.md`；每个文件的角色 `references/file-roles.yaml`；第三方来源和许可 `NOTICE.md`（仓库根目录） |
| 参考曲怎么变成描述词、一轮出几条、出了问题用哪个站内工具 | `references/producer-playbook.md` |
| 会话里有 Suno MCP 工具（查曲库、生成、逐字对齐、节拍分析）：先读这份再决定走 MCP 还是网页 | `references/suno-mcp.md` |
| 在 Suno 页面上操作（ego lite） | `references/ego-operator.md`；ego 用不了、改走 Claude in Chrome 时加读 `references/chrome-operator.md` |
| 选用哪个浏览器工具、哪些绝不能碰 Suno | `references/browser-tools.md` |
| 判断 Suno 能做什么 | `references/suno-capabilities.md` |
| 给 take 打分、翻译用户反馈 | `references/taste-rubric.md`、`templates/scorecard.md` |
| 验收标准 / 交付规格 | `references/release-spec.md` |
| Suno 条款要点 | `references/rights-and-tos.md` |
| take 出问题怎么改 | `references/failure-playbook.md` |
| 软件栈与升级建议 | `references/software-stack.md` |
| 本地拆歌、和弦、切片、变速、多轨工程、什么素材能上传 Suno | `references/local-studio.md` |
| 后期层怎么走、量什么、一种声音问题用哪种做法 | `references/post/README.md`；混音 `post/mixing.md`；时间轴手法 `post/local-moves.md`；母带、检查、交付 `post/master/README.md`；REAPER 工程 `post/session.md` |
| 扒带扒谱 / 伴奏升级 | `references/post/transcription.md` / `references/post/instrument-upgrade.md` |
| 一种情绪除了小调和混响还能怎么做 | `sp.py atoms mood <情绪>`（数据 `references/atoms/mood-map.yaml`） |
| 配方选好了，段落矩阵怎么起头 | `sp.py atoms draft <歌名>`（草稿，理由和设计句自己写；`references/atoms-flow.md`“多出来的几个入口”） |
| 没有配方模板的流派，`--genre` 写什么 | 视图 id 或 `references/tech-profiles.yaml` 里的技术档案 id |

## 交付给用户时必须说清

- 用用户当前使用的语言说。脚本输出和本文件是中文，转述时换成用户的语言；命令、文件名、Style 正文照原样。
- 主版本用的是官方下载的 WAV 还是 Studio 导出；是后者就写明只供试听和内部使用，发行前要换成官方下载的。
- 技术项通过 / 未通过各是哪几项；仍需用户完成的：盲听清单、人声检查。
- 哪些数值仍是“待确认假设”（流派模板 `status: assumption`）。
- 速度是自动估计（可能半速/倍速）。段落标记 Suno 不提供：有 whisper 模型时用 `sp.py transcribe --write-sections` 按歌词自动定位（纯器乐段定不准时不写），没有模型时手填。两者都要用户在 `project.json` 里确认（`bpm`、`sections`）后重新 `pack`（多个整曲时用 `--take` 指定对照的那一个）。
- Suno 分轨可能是重新生成的，不是从混音切下来的：伴奏和人声可能与主版本不完全一致，要对照通听。
- 极致线（`references/workflow.md`）每一项过没过：audit 的照做率和 AI 默认旗标、评分卡四套、五道听题；没过的写明差在哪一条、给了什么选项。
- 这首走的是 v6.1 还是 v6.1-wild（写选择器上的实际名称）、用了哪些控制通道（文字 / MIDI / Cover / Song Editor / Studio）。

## 发散层（创意升级，2026-11-14；默认打开）

- 先读 `references/creative/switches.yaml`，以及这首歌 `project.json` 里的 `creative` 一项（有的话，它优先）。
- `switches.yaml` 里总开关 `divergence` 是 on（本项目约定，2026-11-14）。改成 off 时：本节到此为止，`references/creative/` 里的内容都不适用，按上面的规则做。
- 是 on：读 `references/creative/README.md`，按它列出的分项开关读对应的文件。发散层只决定“往哪里拉开”，写出来的卡仍然要符合上面的全部规则、通过 check-input。
- suno-producer 是独立的 skill，本身不加任何锁；被别的 skill 调用时，听调用方的指令，它们的 overrides 优先。

## 原子层（开关 atoms 打开时；原子化升级 2026-11-21）

- **什么时候生效**：这首的 project.json 写了 `"creative": {"atoms": "on"}`（`sp.py new … --atoms` 会写），或者没写这一项、但 `references/creative/switches.yaml` 的 `atoms` 是 on 而且 `02_brief/` 里有 `atoms-matrix.yaml`；都要总开关 `divergence` 也开着。2026-11-23 起 `atoms` 默认 on（三轮盲听过线后的本项目约定）。老项目（没写 `creative.atoms`、也没有段落矩阵）照旧按 off，写了 `"atoms": "off"` 的歌也是 off：这时本节不适用，上面的规则一字不变。
- **谁来打开**：2026-11-23 起 suno-producer 写新歌一律用 `sp.py new … --atoms` 开原子流程。不开的三种：用户说“这首用旧流程”；用 Voice 或翻唱的歌；别的 skill 调 `sp.py new` 不带 `--atoms`（它们的卡照原稿手写，这边不替它们加）。
- **打开时**：先读 `references/atoms-flow.md`，开歌、写卡、预检、迭代、交付全按它，上面各节和它冲突的地方按它读。知识从十个维度的原子出发（`references/atoms/README.md`），流派是视图（`references/genre-views/`），旧模板只读，`qc`、`master` 两节仍由技术流程读取。
- **照旧的**：音频只来自 Suno 官方渠道（要发行的用官方下载）、不碰水印、−14 LUFS、生成前必须预检、一次只改一个变量、最多 3 轮；副歌每遍逐字相同（例外只有用户点名要的两种，见 `references/suno-prompting.md` 第 13 节）；首轮只生成 B 档（D3）。铁律 16 照旧：乐理设计写在 brief（开关打开时是 brief-atoms 和段落矩阵），粘贴正文只写 Suno 听得懂的词。

## 后期层（2026-12-22）

- **什么时候用**：`finish` 之后，用户要“混音、修音、人声处理、伴奏升级”，或者听完说人声闷、刺、忽大忽小、低频糊、鼓没劲、音色假。没有测出问题、用户也没提，就不用跑，原整曲母带照旧是主版本。
- **怎么走**：先量，再处理，再量。没越线的不做；做了没做到、或伤到别的地方的，自动减半或退回。步骤和原因都写在报告里。`sp.py post <歌>` 是整条，单步命令见上表。
- **修音**（2026-12-28）：用户点名才做，`sp.py vocal <歌> --tune natural`。修音这一步只重做跑调的那几个音，不碰别的地方；每个音修不修、为什么写在 `06_mix/vocal/tune-notes.csv`。用户说“第二段某个字别修”，改那一行的“修不修”，再用 `--notes-table` 跑一次。要直接混进歌里就用 `sp.py post <歌> --want VOC.tune.notes`，表在 `06_mix/post/tune-notes.csv`，改完同样用 `--notes-table`。细则在 `references/post/tuning.md`。
- **两版并排**：重混版放 `06_mix/post/`、`07_master/post/`，不替换主版本。客观项有倒退就推荐原整曲母带；没有倒退时给等响度的 A/B 听题，用户选过重混版才 `sp.py finish <歌> --promote post --choice "用户的原话"`。
- **Suno 分轨相加不等于整曲**（本机实测残差约 −7.9 dB）：默认以原整曲为底，只把处理前后的差值叠上去；分轨和整曲对不齐时报告会写，改从分轨重混或只做母带。
- **高频修复（2026-12-28，点名才做）**：用户说高频有水声、沙沙地闪、有一根细哨音，或戴耳机听左右忽宽忽窄时，先 `sp.py measure <整曲>` 看“高频毛病”一组，再 `sp.py post <歌> --want REP.ring.whistle,REP.shimmer.dynamic,REP.side.hf-fill`（只修一个文件用 `sp.py fx apply`）。改动很小，还没盲听过；说明在 `references/post/README.md` 的“高频修复”。
- **点名才做的小功能（2026-12-28）**：闪光混响、哇音（`sp.py mix <歌> --want SPC.shimmer.octave` / `MUS.fx.wah`）；鼓的装饰音、一句人声放慢降调垫在后面（`sp.py moves` 的 `flam`、`slowed`）；加速版、放慢加混响版（`sp.py deliver <歌> --sped-up --slowed`）；补尾巴、几段接成一首（`sp.py versions tail` / `splice`）。用户没点名不做。加速版、放慢版是派生版本，不替代主版本，交付时写明倍率。用法在 `references/post/README.md` 的“点名才做的小功能”。
- **补上去的东西要告诉用户**：合成的和声、叠的低频和鼓采样、按 MIDI 重演的乐器、补出来的高频，都不是 Suno 原来唱的、弹的，交付时单列。
- **人声模型（2026-12-28，点名才做）**：`sp.py vocal-models split` 把一条人声拆成主唱和和声，`dereverb` 去混响，`restore` 修发糊的人声。用户说“只修主唱”“人声太远、混响太重”“人声糊”时用，`vocal`、`mix`、`post` 不会自己跑。要显卡和装好的模型（`status` 查）。结果是新文件，怎么接到混音见 `references/post/mixing.md` 的“人声模型”。
- **所有阈值和默认值都是待确认假设**，没有盲听过。Claude 听不到，只报数和给选择题，不说“更好听”。
- **母带要向某首参考曲靠**：用户给了合法持有的音频、并且说要像它，才加 `--reference`（`finish`、`post`、`master` 都行，48 kHz 也行）；只想音色轻轻靠一点，用 `--match-reference`。这只会更像，不保证更好听，做完给用户听。说明见 `references/post/master/README.md`。
- **改了多少**：`post-report.md` 有一节写两版差多少、差在哪几秒，`listen/delta.wav` 是被拿掉和加进去的声音。用户问“你动了什么”时给他听这个。
- **不做的**：去水印、躲平台检测、重采样充高清、俱乐部响度版。权重非商用的模型只用来分析，不进成品。
