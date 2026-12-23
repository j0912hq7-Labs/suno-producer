# Suno MCP（走连接器操作 Suno）

> 2026-12-02 核对更新，2026-12-22 按 v6.1 和当时加载到的约 67 个工具定义补充。“实测”= 真调用过；“说明”= 只读过工具自带的说明，没调用。接口会变，用之前以当时加载到的工具说明为准。
> 官方远程 MCP 端点为 `https://api.suno.com/mcp`（OAuth 授权）。在 Claude Code 的连接器里添加并由用户本人登录后，工具名形如 `mcp__<编号>__audio-create`。能读到用户私有的歌、积分与上传列表，歌曲 id 与 `takes.csv` 一致。
> 没连上时不要假设可用：登录授权由用户本人完成，降级顺序是 ego lite（`ego-operator.md`）→ Claude in Chrome（`chrome-operator.md`，先核对 deviceId）→ 手动操作卡，换通道要告诉用户。

## 1. 先做什么
1. 通过 ToolSearch / 工具清单确认已加载所需工具；调 `account-me` 核对当前账号，调 `account-usage` 看积分、下载额度、`allowed_models`。账号不对就停下。
2. MCP 直接作用在账号上，不经过浏览器，所以铁律 13（看设备）不适用；账号核对代替它。账号上可能同时有别的任务在生成，积分在每次调用的前后各读一次，差额对不上就写“不确定”，不要硬归因。
3. 生成前照旧：`sp.py preflight`、用户确认的预算（`suno.credits_budget`）、最多 3 轮、首轮只生成 B 档。

## 2. 用哪条路

生成走方案 C 或 B；取音频看用途。**要发行或商用的歌，由用户在 suno.com 官方下载（付费档，占当月下载额度）**，或者用户同意后走方案 A。`studio-export` 从 Studio 导出整曲，用于试听、挑选和内部处理：条款没写明 Studio 导出算不算合规下载（`rights-and-tos.md`）。

| 模式 | 适用场景 | 执行链路 | 消耗 |
|---|---|---|---|
| **方案 C（MCP 生成）** | 已接入 Suno MCP | `sp.py mcp-payload --project <歌>` 编译参数 → MCP `audio-create` → `audio-wait` → `audio-retrieve`（跳过网页填表/等待）→ 用户在站内试听选定 → 按用途取音频；内部处理用 `sp.py studio-export <选定的 clip_id> --project <歌> --ingest`（在 ego lite 的后台空间里导出 WAV+MP3，再把 STUDIO 副本移入回收站） | 生成的积分。Studio 导出实测积分前后不变 |
| **方案 B（ego lite）** | Suno MCP 未登录/不可用，或要用只有页面才有的设置 | `sp.py ego create <歌>` 填表、回读、点一次创建，再按用途取音频；协议 `ego-operator.md` | 生成的积分 |
| **方案 A（MCP 官方下载）** | 要官方下载的 WAV；clip 已在账号下解锁，或用户明确同意消耗 `download_allowance` | MCP `audio-download`（先不传 `confirm`，若返回 `requires_credit` 须用户同意后带 `confirm: true`）→ `sp.py mcp-fetch --spec-json <dl.json> --project <歌>` | 消耗账号下载额度（未解锁时） |

| 要做的事 | 首选 | 状态 / 本地配合 |
|---|---|---|
| 查曲库、找 clip、同步 takes | `library-search` / `library-list` / `audio-retrieve` | 搜索与取回实测可用；把列表 JSON 交给 `sp.py library-sync <lib.json> --project <歌> [--plan-downloads <out.json>]` 可自动增量同步 `takes.csv`（`via MCP`）并生成下载核对清单；要导出内部处理用的整曲，可以把 JSON 用 `--mcp-json` 传给 `sp.py studio-export` |
| 上传音频 / MIDI 到 Suno | `audio-upload-create` / `midi-upload-create` → `sp.py mcp-upload` → `audio-upload-complete` / `midi-upload-complete` | 说明 + 本地传输闭环：先由 MCP `*-upload-create` 拿官方预签名 `upload_url`（和 MIDI POST `fields`）→ 运行 `sp.py mcp-upload <文件> --spec-json <返回.json> --project <歌>` 做本地前置校验、HTTPS 主机白名单检查、SHA-256 幂等去重与真实上传（签名自动脱敏）→ 回传 MCP `*-upload-complete`。网络失败时对同一个 upload URL 重试（`sp.py mcp-upload` 遇 5xx/断线/超时自动重试 2 次，4xx 不重试）；URL 没过期就不要再调 `*-upload-create`。MIDI 限 `<=256 KB`、只在 simple 模式用；模型可以是 `v6.1`、`v6.1-wild`、`v6-wild`，别的返回 400，不写 `model` 会落到 `v6.1-wild`，所以要写明 `v6.1`；谱子先过版权检查才开始生成，之前一直排队；不能和 `custom_model_id` 一起用 |
| 生成 | `sp.py mcp-payload` → `audio-create`（custom：lyrics + style） | 实测可用（v6 custom 模式）；按第 3 节逐项核对，`idempotency_key` 防重，`audio-wait` 等完再 `audio-retrieve` 回读核对 |
| 翻唱、续写、拼接、Mashup | `audio-covers-create` / `audio-extensions-create` / `audio-full-song` / `audio-mashups-create` | 说明：配合已完成的 `audio_upload_id` 或既有 clip 使用；续写只返回续写段，整曲再用 `audio-full-song` |
| 逐字歌词时间 | `audio-lyrics-alignment` | 实测，不扣积分。按歌词强制对齐，`success` 全为 true 不等于每句都唱了，唱没唱要用户听。这些时间可以直接出 LRC / SRT |
| 节拍、BPM、调、段落、音色标签 | `audio-analysis` | 实测，不扣积分；第一次调用先回 processing，过一会再查。BPM 与调是估计，选曲仍以 `sp.py audit` 对官方 WAV 实测为准 |
| **听歌检查（2026-12-08）** | `sp.py listen ask` → `audio-listen` / `audio-listen-wait` → `sp.py listen add` | 实测，0 积分，每天 200 问、同时 5 问。Suno 的音乐 agent 听完 clip 用文字回答。`listen ask` 从段落矩阵出**盲问**：不说卡要什么，混入 3 个卡里没有的诱饵项（钢琴、木吉他、弦乐…），同一条 take 问 2–3 次投票（每次回答出入大）。`listen add` 解析结尾 JSON（会修补没闭合的括号），对照矩阵和 `scripts/data/listen-taste.yaml` 出 PASS / CHECK / CUT / UNRELIABLE、照做率和排序分，写 `01_analysis/listen/<take>.json` 与 `listen-report.md`。只用于“先筛、再给用户听”：速度、调以 `sp.py audit` 为准，好不好听仍问用户。它还能把听到的音符、和弦按 JSON 返回，扒谱时可以当第二份参考，不当准谱 |
| 分轨 | `audio-stems-create` | 说明：`two` 10 积分、`twelve` 50 积分，**默认出两套（最多 24 轨）**。分轨是逐轨重新生成的，相加不等于主混（两首实测残差 −6.5、−7.9 dB，峰值超过 0 dBFS）。花积分前先问用户；调用时带固定的 `idempotency_key`（如 `<歌名>-stems-<mode>-<clip前8位>`），超时重试用同一个 key，不会重复扣积分（返回 `409 idempotency_in_progress` 时稍后用同一 key 再试）；下载进 `inbox/` 后用 `sp.py ingest <歌> --stem-take 1`（或 `2`）一次择一导入、避免同名冲突 |
| 歌曲转 MIDI | `audio-midi` | 说明：10 积分，需 Premier / Platinum，先问用户。对生成式分轨免费，转过的再取免费，下载 MIDI 不占下载额度 |
| Studio 单轨导出整曲（WAV+MP3），试听和内部处理用 | `sp.py studio-export <clip_id\|--mcp-json> --project <歌> [--ingest]` | MCP 没有 Studio 导出工具；本命令只在后台做：ego lite 开着就用它的后台空间（`--mode ego`），装了 ego 但没开就停下提醒，写明 `--mode attach` / `dedicated` 才用别的浏览器；进入 `Edit ▸ Open in Studio ▸ Single-track ▸ Export ▸ Full Song`，下载 **WAV + MP3**（ego 里一次一种，别的浏览器一次勾两种；硬性拒绝 `Unlock` 按钮、监控积分未变），ffprobe/RIFF 核对后把 `STUDIO` 副本移到回收站。按钮没有要求解锁，积分前后不变；要发行的歌改用官方下载 |
| 官方 MCP 直链下载（方案 A） | `audio-download`（mp3 / wav） → `sp.py mcp-fetch` | 说明 + 本地保真下载：**首次调用不带 confirm（或 `confirm: false`）**；若返回 `requires_credit`，停下问用户同意后再带 `confirm: true` 拿 `download_url`。拿到直链后用 `sp.py mcp-fetch --spec-json <返回.json> --project <歌> [--ingest --stem-take 1]` 流式原样写入（零重采样、不剥元数据、SHA-256 去重、`*_2` 改名防覆盖） |

### 其他工具（2026-12-22 读过定义，都没调用过）
| 工具 | 干什么 | 花积分 / 写入 |
|---|---|---|
| `sounds-create` | 一次性音效或循环，可给 BPM 和调 | 1 积分 |
| `sequence-create / generate / update / export / get / list` | 按时间线拼段落 | 生成要花积分；写入 |
| `speech-create` | 念白 | 要花积分 |
| `audio-edit` | 改标题、歌词等元数据 | 写入 |
| `audio-settings` | 发布、取消发布 | 写入，公开可见 |
| `voices-list` / `voices-start`、`custom-models-list`、`characters-*` | 声音、自训模型、角色 | list 只读，其余写入 |
| `image-create`、`video-create`、`video-assemble`、`visuals-*` | 封面、画面、视频 | 生成要花积分 |
| `albums-*`、`playlists-*`、`workspaces-*`、`library-liked`、`audio-like` | 整理曲库 | list 只读，其余写入 |
| `account-upgrade` | 升级套餐 | 涉及付费，不调用 |

花积分和写入的，照第 4 节先问用户。MCP 没有 Advanced Split（点名乐器）的参数，要用得在网页上做。

## 3. 从 suno-input.md 到 audio-create
| 输入卡 | 参数 | 注意 |
|---|---|---|
| Title / Style / Lyrics / Exclude | `title` / `style` / `lyrics` / `negative_style` | 上限 256 / 1000 / 5000 / 1000。粘贴正文，去掉 HTML 注释；可先跑 `sp.py lyrics suno-input.md --mode normalize`。custom 模式不带 `description` |
| Model | `model`: `v6.1` | 先看 `allowed_models`，选最新非 mini 旗舰，告诉用户送的是哪个 |
| Custom Model | `custom_model_id` | 用自己训练的模型时才写；和 `midi_upload_id` 不能同时用 |
| Variety: Off | `controls.variety`: 0 | **0 是真设置，要写出来**；不写就是模型默认。刻度 0–4 五档，0 是 Off，往上变化越大 |
| Weirdness / Style Influence 50 | 不写，或 0.5 | 刻度是 0–1，不是 0–100 |
| Vocal Gender | `vocal_gender`: `male` / `female` | 对唱、Voice 不写 |
| Voice / Audio Influence | `voice_id` / `controls.audio_influence` | 只用用户账号里的 Voice |
| Max Mode: On | `max_mode`: true | **默认传 true**（本项目约定，2026-12-18）：积分翻倍，而且工具说明要求用户点名才开，所以第一次生成前要连同积分一起告诉用户并得到同意（ego-operator.md 第 2 节第 1 条）。`sp.py mcp-payload` 在卡写 On 或没写时都把 `max_mode: true` 放进参数；卡写 Off 或加 `--no-max-mode` 才不传。用户哪天说“这首不开 Max”，以那句为准 |
| Duration: Auto | 不写 | 写了 `duration`（15–360 秒）默认会到点硬截断；`duration_guidance`、`duration_strict` 管它是参考还是硬性。官方说单次最长 8 分钟，MCP 这里最多 360 秒 |
| 工作区 | `workspace_id` | 不写就进默认工作区；要归档到指定工作区才写 |
| 纯器乐 | `instrumental`: true | 网页是歌词框留空，这里是参数 |
| Personalize Off | 没有对应参数 | 官方说 My Taste 作用在 Styles 框的魔法棒上；MCP 会不会套用仍未知，第一次生成后写进 take 备注 |

- 每次调用出 2 首，等于网页点一次 Create。带 `idempotency_key`（例如 `<歌名>-r1-1`）：超时先用 `library-search` 和积分确认有没有生成，确实没有才用**同一个** key 重试，不换 key。
- 用 `audio-wait` 等结果，再用 `audio-retrieve` 回读 style、negative_style、model、max_mode、variety，与输入卡一致才算数；不一致写进 `takes.csv` 的 notes。
- `takes.csv` 的 notes 写 `via MCP`（`sp.py library-sync` 会自动写入）。

## 4. 不做的（合规与成本底线）
- **生成歌曲在预算内直接做，超出先问**：预算看 brief 第 5 节和 `project.json → suno.credits_budget`。第一次花积分前先问用户；用户说长期授权后，预算内不再逐首确认（规则和记在哪里见 `ego-operator.md` 第 2 节第 1 条）。
- **这些每次都先问用户**：`audio-download`（返回 `requires_credit` 时）、拆分轨，以及第 2 节里别的花积分或写入的工具。Cover 上传、MIDI 起歌默认由用户本人点（SOP 步骤 4）；用户在这次对话里明确让 Claude 代做，才经 MCP 做，做之前报积分。`mcp-upload` 与 `mcp-fetch` 只传输官方 MCP 返回的授权 URL，拒绝非 HTTPS 与非 Suno 白名单域名。
- **绝不绕过官方通道**：不使用任何播放流解密、伪装设备/浏览器指纹、隐藏条款越权确认或躲审核微切片/变调变速脚本；所有下载音频均按字节原样落盘。
- 用户没说就不改公开状态（`audio-settings` 会发布或取消发布歌曲，是写入工具）、不改标题或歌词（`audio-edit`）、不点赞、不建歌单、不动 Voice。
- 不把积分、账号名、私有歌曲内容或预签名 URL 查询串写进会分发的文件（`mcp-upload` 账本自动剥离 `?query` 签名参数）。

## 5. 实测记录（逐条追加）
| 日期 | 工具 | 做了什么 | 结果 |
|---|---|---|---|
| 2026-11-23 | account-me / account-usage / library-search / workspaces-list | 只读核对 | 可用；搜索结果的 10 条 clip id 与项目 `takes.csv` 逐条一致 |
| 2026-11-23 | audio-lyrics-alignment / audio-analysis | 对一条已有 clip 调用 | 可用；`suno_account.credits_remaining` 前后相同 |
| 2026-11-23 | audio-analysis | 拿分析结果和卡里写的速度、调比 | 出现过速度和调都对不上的情况：生成结果可能偏离卡，用它做选曲前的快速核对，再以 `sp.py audit` 对 WAV 的结果为准 |
| 2026-12-01 | audio-create（custom，v6，variety 0，weirdness / style_influence 0.5，vocal_gender male，negative_style，idempotency_key） | 首轮 B 档生成测试，一次调用出 2 首 | 可用；audio-wait 回读 style、negative_style、model、controls 与卡一致；返回里没有 max_mode 字段 |
| 2026-12-01 | audio-analysis | 同一张卡的两首 | 速度和卡差不到 1 BPM；调一首给大调、一首给它的关系小调，大小调只当提示 |
| 2026-12-01 | audio-create ×2 | 每次 2 首（v6、Max Mode 关） | 两次调用前后积分共差约 20，合一次 10（官方口径也是两首 10；开 Max Mode 一次约 20）；生成后对照 `audio-analysis` 与 `sp.py audit` 确认 |
| 2026-12-02 | OAuth MCP + `sp.py mcp-upload` / `mcp-fetch` / `library-sync` | 接入 `https://api.suno.com/mcp` 并构建本地上传/下载/同步闭环 | 连通只读端实测通过；上传/下载/同步本地 `selftest-mcp` 全部通过 |
| 2026-12-08 | audio-listen / audio-listen-wait | 同一条 take 先自由问、再带卡问、再盲问各 2–3 次 | 可用，0 积分。**带着卡的期望去问会被带偏**：自由问时没听到的乐器，带卡问时会说全程都在；盲问加诱饵后结果更可信，但同一问题前后两次对吉他、808 的判断会相反，所以要投票。调和 audio-analysis 给的一致。回答结尾的 JSON 有时括号没闭合或多一个反引号 |
| 2026-12-17 | audio-download（wav、mp3）+ `sp.py mcp-fetch` | 一条 v6.1 Max Mode 的 clip，不带 confirm 调用 | 直接返回 `ok` 和直链，没有回 `requires_credit`；下载额度少了 1，归因不确定。Suno 分轨附带的 MIDI 从第一拍起算，比音频早约 0.164 秒（按军鼓起音中位数对齐），拿 MIDI 做打点要先加这个偏移 |
