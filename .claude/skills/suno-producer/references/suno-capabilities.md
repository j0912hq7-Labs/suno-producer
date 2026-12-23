# Suno 能力矩阵（核实日期 2026-11-05，v6.1 相关 2026-12-22 更新）

> 状态：**可用** / **不可用** / **未确认**。凡“未确认”，skill 必须先声明，再走降级路径。
> “资料”指第三方社区资料（bitwize-music 0.103.0、creator-skills 等），仅供参考，**不是 Suno 官方文档**。
> 官方事实对照的是 2026-11-17 读到的帮助文章；帮助文章编号写成 help 加数字，对应 https://help.suno.com/en/articles/<编号>。

| 能力 | 状态 | 依据 | 降级 / 备注 |
|---|---|---|---|
| 官方公开 API | **不可用** | 二手报道：2026-07-01 Suno CPO 称“正在探索开发者 API”，仅限少数合作伙伴，无文档/价格/时间表（[aimusicpreneur](https://www.aimusicpreneur.com/ai-tools-news/suno-developer-api/)，二手来源）；suno.com/developers 目前 404 | Suno MCP、ego lite 代操作，或手动 |
| 第三方封装（各种 suno-api、下载器） | **不用** | 这类项目拿 Cookie 当凭证、走没有公开的内部接口、绕过验证码 | 违反条款第 9/11/12 项的风险；取回流式地址可能丧失商用权；封号风险 |
| 最新模型 | **v6.1、v6.1-wild**，2026-12-14 发布，Pro / Premier / Platinum 可用；MCP 的 `allowed_models` 读到的是 v6.1、v6.1-wild、v6、v6-wild、v6-mini（2026-12-22 读）。改了什么见 `model-routing.md` 第 0 节。上一代 v6 家族 2026-09-09 发布。**2026-11-05 在模型选择器里核对：只有 v6（Pro，默认）、v6-wild（Pro）、v6-mini（所有档位），外加 “Create Custom Model (Beta)”（100 积分）；没有更新的模型** | 界面核对 + [Introducing v6](https://suno.com/blog/introducing-v6)；博客与发行说明到 2026-11-04 没有更新的模型；v6.1：[help 15140993](https://help.suno.com/en/articles/15140993)、[官方博文](https://suno.com/blog/v6-1-and-v6-1-wild-crisper-vocals-more-control-and-bigger-exploration) | 运行时仍读模型选择器，选最新非 mini 旗舰（目前是 v6.1） |
| 单次生成时长 | **最长 8 分钟**，实际长度会变；MCP 的 `duration` 只收 15–360 秒 | [help 13924929](https://help.suno.com/en/articles/13924929)、MCP 定义 | 本机记录：Max Mode 不听 6 分钟目标，长度跟着歌词走 |
| WAV 下载（Create 页） | **可用**（Pro/Premier，suno.com；手机默认 MP3） | 官方帮助页 [13926081](https://help.suno.com/en/articles/13926081) | 免费档不能商用 |
| 分轨（Get Stems，Studio 之外） | **可用，要花积分**：Auto Split（最多 12 轨，**50 积分/次**）、Split from Mix（**10 积分/轨**，含互补轨共 20）、Advanced Split（**10 积分/轨**，仅 Premier）。入口：clip 的 `…` → Edit ▸ → Get Stems / MIDI。2026-11-05 实测 Auto Split 扣 50 积分，出 11 轨；下载时 Tempo behavior 要选 Follow tempo changes | [帮助页 13925185](https://help.suno.com/en/articles/13925185)、[12702337](https://help.suno.com/en/articles/12702337)、界面核对。分轨不额外计下载 | **Split from Mix 和 Advanced Split 官方称是重新生成的**（[博文](https://suno.com/blog/stem-separation-updates)），不是从混音切下来的；Auto Split 官方称 “classic model”，未说明。Auto 可能标错乐器；请求歌里没有的乐器也可能扣积分。分轨相加不等于“整曲减人声”，也不等于主混：本机两首实测残差 −6.5、−7.9 dB，相加后峰值超过 0 dBFS。v6.1 带了新的分轨模型，官方说串音更少，没说三种分法里换了哪几种。`ingest` 实测格式 |
| Studio 导出 | **可用（Premier）**：整曲、单轨分轨、多轨都是 **32-bit/48 kHz**，**不受下载额度限制**；单轨可下载 WAV | [suno.com/studio](https://suno.com/studio) FAQ（要点开折叠项）、[博文 studio-2](https://suno.com/blog/studio-2)、[帮助页 13670529](https://help.suno.com/en/articles/13670529)。官方没写是浮点还是整数；整曲的 32/48 只有 FAQ 提到 | 48 kHz 源用不了 `--reference`（Matchering 只在 44.1 kHz 运行），请用 `--ref-analysis`。条款只写 download allocations，没提 Studio：Studio 导出算不算条款里的合规 Download 未明确：本 skill 只把它用于试听和内部处理，要发行的歌走官方下载 |
| Create 页 WAV 与 Get Stems 的采样率 / 位深 | **本机实测两首都是 48 kHz / 16-bit**（2026-12 的 v6 和 v6.1 各一首，整曲和分轨都是）；官方页没写；44.1 kHz 只是资料说法，第三方另称 48 kHz/16-bit | 帮助页 13926081、13925185、2409921、2479873。2026-11-05 实测 Create 页 MP3 是 48 kHz | 仍然一律 ffprobe 实测，不预设 |
| 下载额度 | **可用（官方）**：Pro 20、Premier 60、Platinum 120 首/月；账单日重置，不结转；一首歌算一次（不论格式，含全部分轨）；重复下载和失败下载不计；可购买额外下载；Premier 的 Studio 导出不受限额 | [suno.com/pricing](https://suno.com/pricing)、帮助页 [13926209](https://help.suno.com/en/articles/13926209)、[13926145](https://help.suno.com/en/articles/13926145) | 账户实际余量以 suno.com/account 为准。额度耗尽时由用户选：等账单日、本人买额外下载；只是试听和内部处理可以先用 Studio 导出，要发行的歌仍等官方下载 |
| MIDI 导出 | **可用**（Studio，Premier / Platinum；Get MIDI 10 积分） | 帮助页 13926081、13925249 | 否则用本地音频转 MIDI：`sp.py notes` 或 `audio2midi`（草稿，精度有限） |
| **MIDI 起歌** | **可用（Pro / Premier）**，2026-11-04 上线。上线时官方写明用 v6-wild；2026-12-22 读 MCP 定义，v6.1、v6.1-wild、v6-wild 都行 | [官方博文](https://suno.com/blog/MIDI-in-create)、帮助页 14594177：把 .mid/.midi 拖到 Create 页，或从 “+” 菜单选 MIDI（桌面网页）；可让 Suno 发展其中的动机，或“按文件里的音符与和弦进行原样演奏”。**官方只确认三件事：桌面网页、Simple 模式、Pro / Premier**（help 14594177，原话 “Your MIDI shapes the bones of the song. Your prompt shapes everything else.”）。“仅限 v6-wild”“不能带歌词”是【社区 / MCP 字段】的说法，**界面待核**；帮助文章没提模型。MIDI 本身不含声音 | 这是和弦/旋律的**官方硬控制通道**，比提示词里写和弦可靠得多。限制：Simple 模式下没有 Variety / Max Mode / Exclude 等控制【界面】；何时支持 Advanced 模式没说。默认走 v6.1；网页界面真的只给 wild 时按 `model-routing.md` 停下问用户。谱子先过版权检查才开始生成。由用户本人操作（D2）。没走 MIDI 时，和弦仍只能作提示词软约束。做法见下方“硬控制通道”和 `theory/harmony-midi.md` |
| Voices（声音克隆） | **可用**（Suno 建声音时要朗读同意校验） | 官方：15 秒–4 分钟素材；朗读同意校验；18+。“不能用于纯器乐”只有资料说法。官方 Voices FAQ 11362433 还写着选 v5.5，已过期，而 /mcp 又宣传 Voices，所以它在 v6 上的表现**未确认**。免费档：官方口径是**可以试用**（release notes 2026-08-07 “Updates to Voices”：“Now available to try on free plans. Do more on paid plans.”；/voices 的 limited access 与之一致），旧定价表的 Free 不含按过期处理。模型兼容：官方只提示“用 Voices、Custom Models、My Taste 时确认在兼容的模型上”（help 13924993），Voices FAQ 仍写选 v5.5，v6 兼容性仍未确认 | 其他声音 → Suno 内置人声描述或 Custom Model |
| Custom Model | **可用**（官方：至少 6 首，最多 3 个，Pro/Premier，100 积分）。已有的模型官方自动升到了 v6；会不会跟到 v6.1 没有说法 | 官方页面（help 11362497）、界面核对。分享：**Premier 可以分享**，每个模型最多 10 人（含待接受的邀请），协作者只能用来生成，不能编辑、删除或转分享；训练用的歌保持私有，协作者用自己的积分（help 14616897；release notes 2026-10-15 “Shareable custom models … Premier users only”）。旧的 /custom-models FAQ 说不能分享，按过期处理 | 用于整张专辑音色统一；系列招牌见 `creative/arrangement-roles.md` 第 9 节 |
| Instrumental 开关 | **不可用（界面已移除）** | 2026-11-12 本机 suno.com/create（Advanced，v6）核对：表单和 More Options 里都没有；歌词框的占位文字写着 `Leave this empty for an instrumental`。帮助中心没有 v6 纯器乐的说明 | 纯器乐 = 歌词框留空（写法见 `suno-prompting.md` 第 3 节）；只放段落标签会不会出人声未验证；Simple 模式、手机端、Suno MCP 有没有开关未核对 |
| 上传第三方商业录音做 Cover | **不可用（被拦截）** | 实测会被拦（2026-11）：在 Create 页 + Audio ▸ Upload 上传已发行歌曲的录音，页面弹出 “This audio matches an existing recording. Our system matched this upload to a known recording. If you own the rights, please contact support@suno.com.”，没有扣积分。官方出处：v6 起 Suno 加了筛查上传音频和歌词的保护措施（suno.com/blog/introducing-v6：“safeguards to screen uploaded audio files and lyrics for unauthorized use”）。 | 权利人走官方渠道：由用户本人联系 support@suno.com 提供权利证明。不做任何规避识别的处理（变调、加噪、截短等），条款第 11 项禁止规避内容保护。降级：本地用原曲录音做 remix（只供个人试听），或只用歌词由 Suno 重新作曲 |
| 已发行歌曲的原歌词进歌词框 | **不可用（被拦截）** | 实测会被拦（2026-11）：Advanced 表单的歌词框里放已发行歌曲的原词，点 Create 后弹出 “Couldn't generate that. Your lyrics contain copyrighted material. Please change it and try again.”，没有扣积分，没有生成。官方出处同上一行（v6 筛查歌词） | 不规避（换字、插符号绕过识别都算规避内容保护）。降级：用原唱录音在本地做 remix，只供个人试听；或由权利人联系 Suno |
| Add Vocals / Add Instrumentals | **官方在售，v6 入口未核对** | [suno.com/pricing](https://suno.com/pricing) 对比表（2026-11-05 读取，含 v6 型号）：Pro/Premier 含，Free 不含。官方入口（help 6882817）：**只对上传的曲子或生成的器乐可用**；在 Library 或 Workspaces 里该歌的 (...) More Actions ▸ remix 下拉 ▸ Add Vocals，填歌词后 Create；advanced options 里有 **Audio Strength** 滑块，决定新歌多大程度贴住原器乐；Style 框要描述“器乐加人声”的成品；Beta，仅 Pro/Premier。这篇文章还提到表单里的 Instrumental 开关，本机 2026-11-12 已核对开关不在，说明文章早于 v6。2026-11-05 记录的 Remix ▸ 菜单里没有它，可能就是因为那条 clip 不是器乐 | 首次使用前让用户在一条上传或器乐 clip 上确认入口；界面没有入口时走整曲一次生成，或 Cover + Audio Influence。核对前不进 Chrome 协议的可点击动作 |
| **Suno MCP（官方，Beta）** | **实测连得上（2026-11-23）；只读、分析、生成、下载实测可用；分轨和转 MIDI 没经 MCP 调用过** | [suno.com/mcp](https://suno.com/mcp)、帮助文章 [14551425](https://help.suno.com/en/articles/14551425)、[14486145](https://help.suno.com/en/articles/14486145)、[14551361](https://help.suno.com/en/articles/14551361)、[发行说明](https://suno.com/release-notes)（2026-11-05 读取）：端点 `https://api.suno.com/mcp`；支持 Claude / Claude Code / ChatGPT / Cursor / Gemini。**官方写明所有档位可用（含 Free）**；个别 AI 客户端可能要求其自身的付费档。页面主按钮仍是 “Get early access”，但帮助文章的接入步骤没提早期访问，是否必须先获批未写明。可文字起歌、上传音频成歌、Cover / Mashup / 续写、用已存 Voices、追问微调、Speech、加入播放列表、查积分；生成消耗当前档位积分。帮助文章没提分轨、WAV、选模型、下载，但 2026-11-23 加载到的工具里**都有**（`audio-stems-create`、`audio-download`、`model` 参数）；下载和 `model` 参数已实测，`audio-stems-create`、`audio-midi` 没调用过 | 用法、参数对照、不做的事：`suno-mcp.md`。沿用 preflight、`suno.credits_budget`；花积分、占下载额度的动作先问。发行用 WAV / 分轨仍由用户本人在网页下载 |
| 脚本直连 Suno 接口 | **不可用** | 没有公开 API | 不做逆向；Suno MCP（`suno-mcp.md`）、ego lite 代操作（`ego-operator.md`）或手动 |
| 界面自动化是否合规 | **未确认** | 条款第 12 项措辞：“engage in or use any data mining, robots, scraping, or similar data gathering or extraction methods” | 第一次代操作前告诉用户，由用户决定；默认只在用户会话内串行操作 |
| 商用 | **有条件** | 条款（2026-11-05 读取）：付费档（Pro/Premier）商用需“档位额度内的合规下载”；免费档仅个人非商用；Remix 他人歌曲始终非商用；合规下载的权利永久，不随退订或额度用尽失效 | 见 `rights-and-tos.md` |

## 其他官方能力（2026-11-17 对照帮助文章补）
状态同上表。都没在本账号上逐项实测；第一次用前按 `producer-playbook.md` 做单变量验证。

| 能力 | 状态 | 依据 | 备注 |
|---|---|---|---|
| Song Editor（Replace、Edit Lyrics、移动段落、按拍数插段、拖动过渡、Fade） | **可用（官方）** | help 6141505：段落可拖动换位；`+` 插新段，左下角调新段的拍数再写词，Create Section 出两个版本，Commit 或 Regenerate；Replace 可写提示词，拖动边界线微调过渡；Edit Lyrics 选区改词后 Replace Section 重新生成 | 每次出两个版本。只改显示的歌词不会改变唱出来的音频，要走 Edit Lyrics / Replace Section |
| Replace Section | **可用（官方，Pro / Premier）** | help 3271873：选区改词后 Recreate Section，出两个版本，选中后生成带 Section / Full Song 标记的新整曲 | 发音问题先试 Remaster Subtle（help 8105281），再用它 |
| Remaster | **可用（官方）** | help 8105281：有模型选择和 Variation strength（Subtle / Normal / High）；Subtle 只改细小的声学和制作细节，可用来“clearer pronunciation”；不用于改歌词或大改风格 | 也是 v6-wild 带回 v6 的第一步（`model-routing.md`） |
| Studio 聊天栏（Chat Bar，Beta） | **可用（官方，Premier）** | help 13670721：用自然语言改工程，能读工程、编辑轨道和片段、生成 MIDI 片段和所选段落的替代 take、按描述做效果插件；改动都可撤销；有歧义时先问 | 只在 Studio 里用。要它生成新内容会花积分，按项目预算 |
| Context Window | **可用（官方，Studio）** | help 8967489（Studio v1.1）：只用选区去影响新生成，选区前后的内容被忽略 | Studio 是 Premier（help 13670529） |
| Stem Cover 与 Recreate | **可用（官方，Studio）** | help 9819905：把 Studio 里的一个片段 Cover 成另一种声音或乐器，保留原片段的旋律和节奏；每次出两个生成，在 Take Lanes 里；**Cover 总是回到最早的源音频，Recreate 以当前那条为源** | 用来保住一条旋律换乐器 |
| Remove FX（Get Dry） | **可用（官方，Studio）** | help 13671105：去掉片段里的混响、延迟等效果，得到干声，作为新的 take lane | 分轨露馅时先去效果再处理 |
| Persona | **可用（官方），在 Voices 菜单里** | suno.com/blog/personas：保存一首歌的人声、风格和气质，用到别的歌上；help 11362433（Voices FAQ）：Create 页的 Voices 按钮取代了 Personas，Style Personas 仍在 Voices 菜单里 | 系列招牌的一种做法；不涉及克隆别人的声音 |
| Inspo（Inspire） | **可用（官方）** | help 6882753：Advanced（文中叫 custom mode）表单歌词框上方的 `+Inspo`，选一个含自己歌的播放列表，Suno 提取情绪、速度、配器等写成新歌；要控制得好，用 3–5 首的短列表 | 只用自己的歌；系列模式时考虑 |
| Sounds | **可用（官方，Beta）** | help 10625537：Create 页顶部的 Sounds；One Shot 或 Loop，可设 BPM 和调；一次出两条 | 可以做签名动机的 loop。帮助文章没写档位，其他资料说的 Pro / Premier 未核对 |
| Sample / Mashup | **可用（官方）** | help 13924481（v6 FAQ）：v6 在 Simple 模式可一次请求做 mashup、采样某一秒的 riff 再搭 beat；clip 的 Remix ▸ 菜单有 Mashup、Sample this song【界面，2026-11-05】 | 只对自己的歌；Simple 模式没有 Variety / Exclude / Max Mode |
| My Taste 与魔杖 | **默认开启（官方）** | help 11362561：My Taste 按你的收听和创作习惯做个性化，**默认开启**；点 Styles 框右上的魔杖，会生成一段个性化的 Style 描述；可在头像菜单里查看、编辑、关闭 | 本 skill：每次生成前回读 Personalize（My Taste）为 Off，**不点魔杖**（`suno-prompting.md` 第 1 节、`ego-operator.md`） |
| Studio 改拍号 | **只影响网格和节拍器（官方）** | help 10625089（Studio 1.2）：拍号目前只调整 Studio 的网格和节拍器，**不传给生成模型** | 拍子用感觉词写（`creative/theory-pocket.md`） |

## Studio 2.1 和近期新增（2026-12-22 读官方文档，都没在本账号上实测）
Studio 在 Premier / Platinum 上可用；不支持 VST / AU，也不和 DAW 直接同步。

| 能力 | 内容 | 依据 |
|---|---|---|
| Vocal Tune | 参数 Key、Time（默认 25 ms）、Flex（默认 0%）。Time 往 0 调、Flex 低是机器人感；自然约 150–200 ms 加一点 Flex | help 15371649 |
| Actions | 聊天栏打 `/`：Create / Cover Audio、MIDI to Audio、Convert to MIDI、Trim Silence、Split Stems、Chop（按网格或瞬态）、Reverse、Build Plugin | help 15371777 |
| 内置效果器 | 压缩（可侧链）、6 段 EQ、算法混响、卷积、延迟、失真、门、Vocal Tune；几乎所有参数能画自动化，会带进导出 | help 13670785、8935873 |
| 片段设置 | Stretch、Quantize、Pitch（半音.音分）、Formant、Speed、Loop、Reverse | help 13670977 |
| Video Tracks | 导出 MP4，1280×720 以内，最长 10 分钟 | blog/studio-2-1 |
| 导出 | 整曲、选区、Multitrack（每轨一个 32-bit / 48 kHz WAV）、MIDI、视频，不占下载额度 | help 13925249 |
| **DAW 工程文件** | **没有**。官方文档里没有 .als、.rpp、AAF 之类的导出。最接近的是 Multitrack + MIDI + 速度，工程由本机 `sp.py session` / `sp.py session-mix` 拼 | help 13925249、8128193 |
| Suno Credentials | 新下载的文件带 C2PA 凭证。本机混音、母带会重写文件，新文件大概率不再带凭证（没测）；原始下载件照旧逐字节保留，交付说明里写明成品经过本机处理 | https://suno.com/suno-credentials |

## 硬控制通道（D2：现在进流程）
文字管不住、又必须做实的决定（和声、旋律、段落、单件乐器），走这些通道。每首在 `brief-creative.md` 的“控制通道”一栏选一项（文字 / MIDI / Cover / Song Editor / Studio），记进 `takes.csv` 的 `channel` 列。
- 全部是付费档功能（写 Premier 的，Platinum 也有），多数要花积分；第一次用前做单变量实测；花积分的通道每次按项目预算确认。
- **Simple 模式的 MIDI 起歌、Cover 上传由用户本人点**（D2）。其他通道的代点范围以 `ego-operator.md` 第 4 节为准。

| 通道 | 能锁什么 | 官方依据 | 限制 / 待核 |
|---|---|---|---|
| MIDI 起歌 | 音符、和弦、节奏骨架 | help 14594177：桌面网页、Simple 模式、Pro / Premier；原话 “Your MIDI shapes the bones of the song” | MCP 上 v6.1、v6.1-wild、v6-wild 都能做，网页界面待核；“不能带歌词”来自社区；Simple 模式没有 Variety、Exclude、Max Mode；由用户操作 |
| Studio MIDI 轨（Premier） | 按 MIDI 片段生成单件乐器的音频分轨；钢琴卷帘、调内辅助（scale assist） | help 13670529（Studio 2.0：音频↔MIDI，可让聊天栏给 MIDI 生成音频）、13670593（MIDI in Studio）；release notes 2026-09-17（让聊天栏按 MIDI 片段生成音频分轨，更准） | 新片段会不会偏拍未核；改拍号不进模型（help 10625089） |
| Cover | 保旋律，换编曲 | help 2872257、8105281；blog/covers（起步先别改歌词） | 第三方录音会被识别拦截（v6 筛查上传，blog/introducing-v6）；Max Mode 建议开（help 13924481） |
| Stem Cover / Recreate | 保住一条分轨的旋律和节奏，换乐器 | help 9819905 | Studio（Premier）；Cover 回到最早的源，Recreate 以当前那条为源 |
| Song Editor / Replace Section / Edit Lyrics | 段落顺序、按拍数插段、单段重做、单句改词、拖动过渡 | help 6141505、3271873 | 每次出两个版本 |
| Extend | 续写，可换风格和歌词，用于换段、换调、换速 | help 2409601 | 能否转准调、速未验证；起点按转写定位 |
| Context Window | 只按选区生成 | help 8967489 | Studio（Premier） |
| Sounds | 固定 BPM 和调的 loop，可做签名动机 | help 10625537 | Beta；档位帮助文章没写 |
| Add Vocals | 在锁定的器乐上加人声 | help 6882817 | Beta；只对上传曲或生成的器乐；v6 上的入口待核 |
| Persona / Inspo / Custom Model | 跨歌保持声音特征（系列招牌） | blog/personas；help 6882753（3–5 首最好控制）、11362497、14616897 | Custom Model 要至少 6 首自有歌 |

三条工作流（和声锁定、段落精修、保旋律换编曲）写在 `producer-playbook.md`；和声计划和 `sp.py midi` 的用法写在 `theory/harmony-midi.md`。
