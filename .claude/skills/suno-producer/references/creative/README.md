# 发散层（创意升级，2026-11-14）

> 只有 `switches.yaml` 的总开关 `divergence` 是 on 时才读这份文件；总开关 off 时，这里的内容全部不适用。

## 原则
- 发散层只决定“往哪里拉开”。写出来的卡仍然按 SKILL.md、suno-prompting.md 和 PROMPT-SOP 的全部规则写，通过 check-input。
- suno-producer 是独立的 skill，本身不加任何锁，也不放别的 skill 专用的设置。被别的 skill 调用时，听调用方的指令（它们的 overrides 优先）。
- 用户在消息里明确提的要求（曲风、语言、人声、歌名、hook）照旧优先，那是这首歌的要求，不是锁。
- 一项只有在总开关 on、它自己也 on 时才生效。单首歌可以在 project.json 的 `creative` 里覆盖。查当前生效的开关：`python -I scripts/creative_switches.py <项目目录>`。

## 从哪里开始
写方案时按 `divergence-playbook.md` 的步骤做，边做边填项目里的 `02_brief/brief-creative.md`（开关打开时 `sp.py new` 会建出来）。

## 已实装

| 开关 | 文件 | 什么时候读 |
|---|---|---|
| `tiers`（C10） | `divergence-playbook.md`、`templates/brief-creative.md` | 每次定方案：先写 A 档，再做账本、反参照、创意轴、分档、AI 默认反查，最后写 B 档 |
| `ledger_compare`（C9） | `sp.py ledger compare` | 定方案前：报出和最近 8 首在哪几轴相同、哪些首“相近”。只报告，不拦截 |
| `strategy_cards`（C18） | `strategy-deck.md`、`sp.py draw` | 2c 要一个新鲜点时：由脚本抽卡，种子写进 brief |
| `baselines`（C11） | `baselines.yaml` | 写 B 档时：所用模板的变化槽和几套段落提示 |
| `form_catalog`（C3） | `form-catalog.md` | 定骨架和段落提示时 |
| `fusion_signature`（C4） | `fusion-and-signature.md` | 定融合、签名声音、乐器角色、和声色彩时 |
| `genre_pool`（C5） | `genre-pool.yaml` | 想加一个冷门流派当修饰时（第一次用先出纯器乐试样） |
| `lyric_craft`（C6） | `lyric-craft.md`、`cliche-zh.txt`、`cliche-ko.txt`、`cliche-en.txt` | 写歌词时 |
| `vocal_archetypes`（C7） | `vocal-archetypes.md` | 定人声时 |
| `descriptors_extra`（C8） | `descriptors-extra.md`、`exclude-extra.md` | 写情绪句、制作句和 Exclude 时 |

账本命令（`sp.py ledger …`，随时可以手动跑，不受开关影响）：
- `backfill [--docx-dir <文件夹>] [--series <系列>]`：回填本机项目，以及一份 Word 里放着多首歌、多种语言的歌词终稿，只读源文件。
- `add <项目>`：记录或更新一首。
- `show [--overused]`：列出账本；`--overused` 列出最近 10 首里用了 3 次以上的 Style 短语、乐器、段落起伏。
- `compare <输入卡>`：逐轴比较。
- `fingerprint (<项目> | --all)`：给已下载的 WAV 算音频指纹，只给复盘和以后的比较用，不用于试听前的筛选。
- `label <id> key=value …`：写人工标注，例如 `core_image=…`、`pov=…`、`hook_carrier=…`。

数据放在工作区：`projects\_ledger.jsonl`（每首一行）和可选的 `projects\_variants.json`（`{"语言版或 Cover": "原曲"}`）。同一首歌的语言版、Cover、副本互不算“相近”。项目被删掉以后，账本只标“已删除”，不报错。

## 2026-11-17 升级新增

| 开关 / 文件 | 内容 | 什么时候读或运行 |
|---|---|---|
| `theory-pocket.md` | 一页乐理与“Suno 能管什么”的边界 | 每首写卡时 |
| `arrangement-roles.md` | 四角色、中频让位、动机即题眼节奏、签名两级 | 每首写卡时 |
| `genre-identity/<曲风>.md` | 曲风身份七行 | 每首只读这一首的那一份 |
| `flow_layer` | `references/flow/`、`sp.py lint-lyrics` | 写歌词时。check-input 读：off 时不调用 lyric_lint |
| `post_audit` | `sp.py audit` | 下载后、母带前。finish 读：off 时不跑审计 |
| `freshness_warnings`（C14） | check-input 的新鲜度警告组（陈词整行、陈词簇密度，`flow/flow-design.md`） | lyric_lint 读：divergence 和它都 on、卡不是 Tier A 时才报 |
| `ledger_writeback`（C17） | 复盘写回账本，带设计区和 audit 结果 | finish 读：到 TECH_PASS 后自动 `ledger add`；off 时手动 `sp.py ledger add <项目>`。写回失败不挡交付 |
| `references/model-routing.md` | v6.1 / v6.1-wild 路由 | 每次生成前 |
| `references/theory/harmony-midi.md` | 和声计划、MIDI 硬通道 | 走 MIDI / Cover 渲染时 |

## 还没实装（对应的开关保持 off）

| 批次 | 开关 | 内容 |
|---|---|---|
| 3 | `series_mode` | 系列模式 |
| 4 | `distinctness_tiebreak` | off；评分卡里有辨识度听题（人听），脚本不读这个开关 |
| 5 | `exploration_round` | 探索轮（先只在评测里用） |

## 出处和文件归属
- 改写自外部资料的内容，出处和许可在 `NOTICE.md`；Apache-2.0 的许可原文是 `LICENSE-Apache-2.0.txt`。
- `_files.json` 列出每个改动编号新增的文件。要撤回某一项，把对应的开关改成 off 就行。

## 这首走原子流程时（开关 atoms，原子化升级 2026-11-21）
按首算：不走原子流程的歌本节不适用。`atoms` 也要总开关 `divergence` 开着才生效；2026-11-23 起新歌默认打开，单首可以在 project.json 的 `creative` 里写 on 或 off（哪些歌不开见 `references/atoms-flow.md` 第 1 节）。打开时分档流程（A、B、C 三档）由原子引擎接管，流程见 `references/atoms-flow.md` 和 `divergence-playbook.md` 末尾“原子层”；上面各项按下表读：

| 开关或文件 | 开关 atoms 打开时 |
|---|---|
| `tiers`：`divergence-playbook.md` 第 0–7 步，`templates/brief-creative.md` | 由 `brief-atoms.md`、`sp.py compose`、段落矩阵代替。brief-creative 只填设计区开头三行、3a 音步、3c 的题眼行和签名（`references/atoms-flow.md` 第 6 节） |
| `ledger_compare` | 定主轴前看 `sp.py ledger show --overused`；`--pick` 以后就能用 `sp.py ledger compare` 看原子重合，Style 各轴要等正式卡编出来。`sp.py compose` 自己也读账本（离账本的距离算进新颖度），check-input 的 AF01、AF02、AF06–AF09、AF13 和 AM-07 也读 |
| `strategy_cards`（`strategy-deck.md`、`sp.py draw`） | 不再抽卡：牌面已经拆进 `sp.py compose` 的创意算子（`references/atoms/operators.yaml`，保留卡号） |
| `baselines` | 不用：变化槽绑在模板上 |
| `form_catalog`、`fusion_signature`、`genre_pool`、`vocal_archetypes`、`descriptors_extra` | 内容已经迁进原子库和视图（设计稿 3.8）：写卡时用 `sp.py atoms query` 取，不再整份读。要出处和例子时再翻原文 |
| `lyric_craft` | 照旧：写歌词时读，先看它第 0 节里的“开关 atoms 打开时” |
| `theory-pocket.md` | 第 5 节“Suno 对乐理文字的实际响应”的证据表照旧有用；第 1 节的律动词、第 3 节的一句和声这些限额由原子代替 |
| `arrangement-roles.md` | 中频让位照旧（已进兼容规则 C07）；四角色只是织体写法之一，硬约束变成可选原子（看它开头的“开关 atoms 打开时”） |
| `genre-identity/<曲风>.md` | 身份已经进了视图（`sp.py atoms view <id>`），有这一首对应的那份也照读；身份原子的词照旧不进 Exclude |
| `freshness_warnings`、`flow_layer`、`post_audit`、`ledger_writeback` | 照旧 |
