# 工作流（P0–P10，闸门 G1–G2）

| 阶段 | 做什么 | 谁 | 命令 / 产出 | 闸门 |
|---|---|---|---|---|
| P0 | 探测并安装环境 | Claude | `sp.py env` → `env-report.json` | — |
| P1 | 登记素材 | Claude | `00_input\` | —（2026-11-24 去掉权利闸门） |
| P2 | 素材分析（模式 A） | Claude | `sp.py analyze <素材> --out projects\<歌>\01_analysis\<名>.json` | 素材不达标 → 降级为模式 B 并告知 |
| P3 | 风格方案：先把参考曲拆成 Sound Blueprint 五维（`producer-playbook.md`），再套流派模板给 A/B/C；每个候选都要填情绪、律动、人声音色、制作、Exclude 五列 | Claude | `02_brief/brief.md` | **G1**：Claude 按专业标准选定并写明理由（SOP 第 5 节），用户可以改 |
| P4 | 歌词、结构、Suno 输入：先写 hook 和歌词，再按 `suno-prompting.md` 的五句写 Style（人声、流派与律动、乐器、情绪、制作；词从 `style-vocab/` 取），每段标签带段落提示，对照 `exclude-catalog.md` 选 Exclude（需要硬控制和弦/旋律时：先写 MIDI） | Claude | `03_suno_inputs/suno-input.md` + `sp.py check-input` | 预检无 ERROR；质量警告逐条处理或写明保留理由 |
| P5 | 在 Suno 生成：Variety Off；一轮只改一个变量；每轮几次 Create 按 brief 第 5 节（来源建议一个提示词至少看 4 条） | Suno MCP，或 ego lite（`sp.py ego create`），或用户手动 | `takes.csv`（含 round、batch、style_text、exclude_text；带逗号的字段用双引号包住） | 走网页先跑 `sp.py ego doctor`；改走 Claude in Chrome 时先跑 `sp.py device` 并核对 deviceId（只报告，没有 hook）；模型按 `model-routing.md`；Personalize 回读为 Off；积分在预算内；出现验证码/登录弹窗即停 |
| P6 | 候选先按 `producer-playbook.md` 的顺序淘汰（一轮有 4 条时先各听到第一个副歌结束，淘汰 1 条）；出了问题先诊断，选破坏最小的站内工具，全局失败才重新生成。**先听后下载**：用户在站内试听（Claude 听不到），只按站上能读到的信息（时长、与提示词是否一致）先淘汰；用户最多试听 3 个，点名要留的 take 下载 WAV（要分轨再提取）。留几条开几个项目：一个项目只放一条 take 的分轨 | 要发行的歌由用户本人点官方下载；只是试听和内部处理可以用 `sp.py studio-export` 导整曲（步骤见 `ego-operator.md` 第 7 节）；Claude 核对格式和时长后复制进 `inbox\` 并导入 | 下载文件进 `inbox\`；分轨 ZIP 先解压到 inbox 的子文件夹（文件夹名带 stems），.zip 移出 inbox | 下载与分轨的积分/额度先报给用户确认 |
| P6b | **段落定位与生成后审计**（下载后、母带前）：`sp.py transcribe <take>` 转写人声、按歌词找段落起点，写进 `project.json` 的 `sections`（D6；whisper 模型没下载，或 `sp.py env` 报告它被智能应用控制拦截时，自动退回由用户手填 `sections`，规则照旧“按转写定位，不看波形”）；然后 `sp.py audit <take>` 出分段响度与能量弧、能量下降、段落对比、人声频带占比、编制变化、副歌每遍相似度、重复度、和声变化率、网格偏移、分窗调估计，写进 `audit.json`、评分卡的自动项和 `takes.csv` 的 `audit_flags` 列。`finish` 也会调用 audit | Claude 脚本 | `audit.json`、`project.json → sections` | 阈值全部是待确认假设；audit 只报告，不阻断。没有 `sections` 时只报候选边界 |
| P6a | <!-- 2026-12-08 -->**听歌检查**（生成后、给用户试听前，不用下载）：`sp.py listen ask` → MCP `audio-listen`（盲问 + 诱饵，每条 take 2–3 次投票）→ `sp.py listen add`。CUT（签名声音丢了）的 take 不交给用户听；CHECK 的把问题写进试听选择题；排序分决定先给用户听哪条 | Claude + Suno MCP | `01_analysis/listen/*.json`、`listen-report.md` | agent 的回答是 AI 判断、前后会变；阈值在 `scripts/data/listen-taste.yaml`，全部是待确认假设 |
| P7 | 对下载的文件跑 `sp.py qc <take> --pre-master --genre <id> --out <目录>`（响度、真峰值等母带才决定的项显示 NA），用评分卡定选曲 | Claude 脚本 + 用户 | `scorecard.md` | **G2**：选定 take 无一票否决项 |
| P8–P10 | **`sp.py finish <歌>`**：导入 → 分析 → 分轨合成 → 母带 → QC → 打包 | Claude 脚本 | `08_delivery/` | 开跑前要有这条 take 的 WAV 和分轨：只有 MP3 时先补 WAV，不跑 finish；没有分轨就出不了伴奏和人声。状态 `TECH_PASS`（流程终点） |

- **开关 atoms 打开时**（原子化升级 2026-11-21 P6）：P3、P4 两行换成原子流程；P6b 的 audit、P7 的 qc 和评分卡按下面“极致线与发行线”里“开关 atoms 打开时”那一段（audit 多一层逐原子核对，有配方时用评分卡 v2，时长只在被截断或短于 30 秒时否决）；其余各行照旧。
  - P3：参考曲照旧按 `producer-playbook.md` 拆，拆出来的特征用 `sp.py atoms query` 对到原子上，用户点名的写进锁定。不再套流派模板给 A/B/C：填 `02_brief/brief-atoms.md` 和 `compose-spec.yaml`，`sp.py compose` 出三张候选，打连贯度、`--pick` 选定，再写段落矩阵。G1 照旧由 Claude 选定并写理由。
  - P4：歌词照旧先写；Style、段落标签、Exclude、Settings 由 `sp.py compile` 从矩阵编出（`suno-prompting.md` 第 13 节），再跑 `check-input`（多了 AF01–AF15，只有 AF12 兼容硬规则不过是 ERROR）。
  - 完整流程见 `atoms-flow.md`。开关关着时上表照旧。

## 实现状态（2026-11-05，如实记录）

| 部分 | 状态 |
|---|---|
| ingest / analyze / stems / master / qc / pack / finish | ✅ 已实现；合成音频自测全部通过（数量以 `sp.py selftest` 的输出为准），含两轮复核发现的回归用例与阳性对照 |
| 对抗式复核 | ✅ 两轮：第一轮确认 34 条，第二轮确认 42 条（3 高危）。代码与文档已全部处理，有两条按设计不改（见下一行）。第二轮每个方向都顶到 6 条上限，**真实问题数可能更多**，修完后还没有再复核过 |
| 按设计未做 | 伴奏不跟随 Matchering 的 EQ 转移（README 会如实写明伴奏没有做 Matchering）；分轨的 `sample` 角色等真实 ZIP 再定；平顶削波检测未加 |
| 母带限幅器 | ✅ 已重写：旧版（pedalboard Limiter）对动态大的素材会发散并交付削波文件；新版是自写的 5 ms 前视联动峰值限幅器 + ffmpeg 终检，不收敛就报错。它是**基础**限幅器，最好的听感仍需 Pro-L 2 / Ozone 人工母带 |
| REAPER 工程 | ✅ `project.rpp` 经 REAPER 7.84 命令行渲染验证：全分轨 44.1 kHz、全分轨 48 kHz、两轨（人声 + 伴奏）、部分分轨（人声 + 伴奏文件 + 静音的鼓）四种都测过，输出采样率、时长、分轨内容正确，静音轨不进渲染；颜色和标记在界面里的显示**没人看过**；段落标记需要用户在 `project.json` 的 `sections` 里手填 |
| Windows 智能应用控制 | ✅ 2026-11-12：母带、Matchering、分析、分轨比对不再加载 numba / pandas / librosa / pedalboard / resampy（`scripts/sac_compat.py`），自测里有导入记录检查；`sp.py env` 逐个真实导入并标出被拦的包。节拍、调性、色度换成了自写算法，属于同类估计，校准见 `software-stack.md` |
| 真实 Suno 文件（旧记录） | ⚠️ 2026-11-05 时还没用真实文件测过，下面是当时的记录；之后已有 3 个项目用真实下载跑过 ingest 和 finish（48 kHz，16-bit，个别分轨 24-bit）。原记录：**尚未用真实 Suno 的 WAV 和分轨测过**（2026-11-05 只见过一个 MP3：48 kHz、约 188 kbps、带封面）：分轨文件命名、位深、采样率都以首批真实文件为准。`ingest` 会实测并出分类表。只有在 stem 文件夹里、带编号或名字结尾像分轨的文件才进 `05_stems\_unassigned` 并提示 `--assign`；**其他文件名一律当整曲 take**，首批下载后要看分类表 |
| ego lite 代操作 suno.com | 2026-12-22 在真站上实测：`sp.py ego doctor`、填表、逐项回读、清空复原（没点创建，积分没变），歌曲菜单和下载框的勾选识别。`ego create` 点创建、真站上的 Studio 导出还没跑过，只在本地仿真页上跑通 |
| Claude in Chrome 代操作 suno.com | ⚠️ 第二条通道。2026-11-05 跑通粘贴、生成、解锁、提取分轨。操作前必须核对是不是这台电脑上的浏览器，见 `chrome-operator.md` |
| Suno MCP（连接器） | ⚠️ 2026-11-23 已连上：查曲库、逐字歌词对齐、节拍分析实测可用，不扣积分；生成（2026-12-01）、下载（2026-12-17）也实测可用；分轨和转 MIDI 没经 MCP 调用过。见 `suno-mcp.md`；登录授权由用户本人完成 |
| MIDI 起歌 | ⚠️ 2026-11-17 升级登记：`sp.py midi` 按 `harmony-plan.yaml` 生成 .mid 和预听 WAV（`theory/harmony-midi.md`）；上传和 MIDI 起歌由用户本人点（D2）。脚本是否已就绪以 `sp.py --help` 和 `sp.py selftest` 为准 |
| 段落定位（转写） | ⚠️ 2026-11-17 升级登记：`sp.py transcribe`（faster-whisper，D6）。模型（faster-whisper-large-v3-turbo，MIT）要自己下载到工作区 `tools\whisper-models\`，见 INSTALL.md；模型不在或被拦截时手填 `sections` |
| 生成后审计 | ⚠️ 2026-11-17 升级登记：`sp.py audit`（`form_audit.py`），P6b。脚本是否已就绪以 `sp.py selftest` 为准 |
| 人声音准 / 咬字可懂度 | ❌ 未接入。转写和歌词对不上的字多半是唱糊或唱错，可以从 `transcribe` 的结果里看；音准 2026-12-22 起由 `sp.py measure` 量（中位偏差，单位 cents），修音用 `sp.py vocal --tune` |
| 评分卡里的自动项 | ✅ 2026-11-17 起由 `sp.py audit`（段落对比、编制变化、副歌相似度、人声频带）和 `sp.py transcribe`（首个副歌时间点）给事实；`sp.py scorecard` 把自动项预填进评分卡，听的项留给用户 |
| Tier 2：音频转 MIDI + 采样乐器重演、再分离、人声和混音处理链 | ✅ 2026-12-22 起有自写版本：`sp.py notes`、`upgrade`、`separate`、`vocal`、`mix`、`post`（见 `post/README.md`）。只在一首真实歌曲上跑过，数值没有盲听校准；商业插件模板链仍未做 |
| 数值阈值 | ⚠️ 全部是“待确认假设”，见 `release-spec.md` 与 `genre-templates/*.yaml` |

## 状态标签
- 脚本写的状态：`ingest` 写 `TAKES`、`STEMS_IN` 或 `BLOCKED`（有阻断项，除报告外什么都没动）；`finish` 写 `MASTERED`（有未通过项）或 `TECH_PASS`（技术项全过）。
- `project.json.target_tier` 是目标档位；Tier 1 是默认走的，Tier 2 用后期层按需做（2026-12-22）。
- 用户决定不做了：在 `project.json` 写 `parked`（原因和日期），不删文件，也不再提示下载。

## 分档：B 出来以后问要不要出 A（D3）
- 发散层打开时，首轮仍只生成 B 档（`03_suno_inputs/suno-input.md`）。
- B 的试听结果出来后，用一道选择题问用户：“出不出 A 档作对照？”A 出（多花一次 Create 的积分）/ B 不出，按 B 继续迭代 / C 不出，B 不过线就整张换回 A。推荐项和理由照写。
- 用户选出，才点 A 档的 Create。3 轮上限不变，A 档那一次算进 3 轮。
- v6.1-wild 路线对应的是“首轮 C 档，问要不要出 B 档”（`model-routing.md`）。

## 极致线
不新增状态标签。
- **极致线**（每首都按它判断，不按平均水平；所有数值是待确认假设）：

| 维度 | 达标线 | 怎样判定 |
|---|---|---|
| 技术 | −14.0 LUFS ±0.5，真峰值 ≤ −1.0 dBTP，采样率和位深按实测 | `qc_gate` |
| 输入卡 | check-input 没有 ERROR；每条 WARN 都处理或写明理由；lyric_lint 没有未处理项 | 脚本 |
| 五条标准 | 五题全选“是”：可哼、具体的人与物、五秒定曲风、主副歌不同音步、有签名 | 听题（用户答） |
| 评分卡 | 每套 ≥85%（发行线是 75%），没有 0 分；可唱性没有 0 分 | `templates/scorecard.md` |
| 照做率 | brief 里写明“文字能管住”的决定，Suno 照做了 ≥80%（BPM 在 ±3% 内、声明的大小调命中、能量至少下降一次、退场提示兑现） | `sp.py audit` |
| AI 默认 | A1、A2、A4、L2、L4 一条都不出现；其余旗标总数 ≤2（编号见 `ai-defaults.md`） | audit、lyric_lint、听题 |
| 辨识度 | 和账本最近 8 首相同的轴 ≤3；签名声音不重复 | `sp.py ledger compare` |
| 隔时复听 | 隔一段时间再听一遍，结论不变 | 用户答 |

- **开关 atoms 打开时**（2026-11-21 原子化升级 P5）：极致线按这首的设计判（评分卡 v2 `templates/scorecard-atoms.md`）。
  - “照做率”是 audit 原子层的照做率：速度、调、能量轮廓（矩阵能量和实测段落响度的排序相关）、退场提示，加上配方里能自动核对的原子。调只在传给了 Suno 时算（矩阵 `key_in_style` 或 `midi` 开，或 Style 里写了调或调式词；P7f），没传的只作信息。
  - “AI 默认”一行改成：配方要求的 A1、A2、A4 兑现了；配方没要求的只作信息。L2、L4 仍然一条都不能出现，其余旗标总数 ≤2。
  - 听的原子按听题单答（`sp.py atoms evidence sheet`），答案记进证据（`sp.py atoms evidence add`）。
  - 技术项的时长只在被截断或短于 30 秒时否决，模板区间降为警告（`qc_gate`）。
  - 开关关着时，这一节以上的规则照旧。
- 关系：极致线在发行线**之上**。过了发行线没过极致线的歌，可以发行，但交付时写明差在哪一条。极致线不替代、不放宽发行线的任何一项。
- 逼近的顺序：按设计区写卡 → 首轮 B 档 → 每张卡至少 4 条再下结论 → 只修最大的一个缺口（Edit Lyrics → Song Editor 单段重做 → 本地后期层 `sp.py post`（不花积分）→ Remaster → 改卡重生成，一次一个变量；发音错例外，先试 Remaster Subtle，见 `failure-playbook.md`）→ 最多 3 轮。3 轮没过就停下，告诉用户差在哪一条，给选项：换方案、改走 v6.1-wild、走硬控制通道，或接受发行线。
- 母带之后重跑 audit 和 QC，确认后处理没有破坏对比和动态。
- TECH_PASS 后把这首的设计、照做率、旗标写回账本（`sp.py ledger add`，开关打开后由 writeback 自动做）。

## 后期层放在流程的哪里（2026-12-22）
在 P8–P10 的 `finish` 之后，是可选的一段，不改状态机，不加闸门。

1. `sp.py finish <歌>` 先跑到 `TECH_PASS`，得到原整曲母带（主版本）。
2. `sp.py post <歌> --upgrade`：量 → 伴奏升级 → 人声和各轨 → 混音 → 母带 → 检查 → 等响对比，写 `post-report.md`。要让 `finish` 顺手跑，加 `--post`，或在 `project.json` 写 `"post": {"enabled": true, "mode": "anchor", "upgrade": true}`。
3. 有听题就问用户（最多 3 个选项，写明去哪一段听什么）。用户选了重混版，才 `sp.py finish <歌> --promote post --choice "用户的原话"`。
4. 按需：低频弱、鼓没劲、音色假 → `sp.py upgrade <歌> --enable <层>` 点名打开那一层，再跑一次 `sp.py post <歌>`，做好的层会自动接进混音；要谱子或 MIDI → `sp.py notes`、`sp.py score`；要在 REAPER 里接着混 → `sp.py session-mix`。
5. 段落矩阵里选了、Suno 没做到的制作类原子：`sp.py post-atoms for-atoms <id…>` 查本地补法，`sp.py moves` 做时间轴上的手法。
6. 最后一次 `finish` 之后：`sp.py gates <歌>`，要上传或发行再 `sp.py deliver <歌>`。

## 质量档位
- **Tier 1 Suno 原生后期**（已实现）：Suno 整曲 + 分轨 → 母带 → QC → 打包。
- **Tier 2 混合再制作**（2026-12-22 起可用，按需打开，见下面“后期层”）：最容易露馅的乐器层音频转 MIDI（或用 Suno 的 MIDI 导出）后用高端虚拟乐器重演，人声保留 Suno / 本人 Voices / 真人。
- **Tier 3 制作人级**：Suno 仅作曲编曲草稿，其余在 DAW 内用真实乐器与真人主唱重做。
- 母带处理消除不了生成模型的源头伪影，这是 Tier 1 的上限。
