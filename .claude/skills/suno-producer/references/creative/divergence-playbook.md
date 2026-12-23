# 发散层的做法（divergence-playbook）

只在发散层总开关和 `tiers` 都 on 时读。
写方案时“往哪里拉开”的流程；工艺层（SKILL.md、suno-prompting.md、PROMPT-SOP 的五组铁律）全部照旧。

## 什么时候用、谁优先
- **时机**：SOP 第 4 节步骤 2（制作方案），定方案、写卡之前。
- **用户的要求优先**：曲风、语言、人声、歌名、hook 照旧优先，偏离只发生在这些以外的轴上。
  - 本项目约定（2026-11-14）：B 档可以在用户指定的流派里做少见的选择，例如 trap 不用 808、换成大调。流派名本身不换。
- **被调用时听调用方**：被别的 skill 调用时，听调用方的指令。锁定哪些内容、写几张卡、怎么选，都按它们的规则（例如只锁歌词、标题、标签名，音乐部分放开）。
- **不加锁**：发散层本身不加任何锁。账本结果、系列标志只是提醒，不拦截。

## 步骤：边做边填 `02_brief/brief-creative.md`

0. **先写 A 档（稳妥版）**
   - 按工艺层写出“不用发散层也会写的那张卡”，存成 `03_suno_inputs/suno-input-A.md`，Settings 加一行 `- Tier: A`。
   - 写完就不再改。A 档不用 `references/creative/` 下的资料，也不参考下面几步的结果。
1. **2a 账本**
   - 跑 `sp.py ledger compare 03_suno_inputs/suno-input-A.md`。A 档就是“最可能的写法”，拿它和以前的歌比，最容易看出撞在哪。
   - 再跑 `sp.py ledger show --overused`。
   - 把“相近”的歌、相同的轴、用得太多的写法抄进 2a。
2. **2b 反参照**（Verbalized Sampling，升级设计稿 S4）
   - 一次列出这个题材最可能的 5–10 个默认选择，覆盖流派、速度、调式、配器、骨架、核心意象、hook 方式。
   - 每个写估计的典型度（%，加起来不必等于 100）。
   - 典型度高、又在 2a 里撞过的，优先避开。
3. **2c 创意轴**
   - 8 轴：律动与拍号、流派与融合、签名声音、曲式手法、人声概念、制作年代与空间、歌词视角与核心意象、hook 由什么承担。A 档、B 档各填一格。
   - 新鲜点可以来自 `sp.py draw`（`strategy-deck.md`），把种子写在表下面。抽到和用户要求冲突的卡，用同一个种子加 `--exclude` 重抽，并记下原因。
4. **2d 分档**
   - **A 稳**：第 0 步那张。
   - **B 拉伸**：至少 2 轴偏离 2b 的默认清单，只放**一个**大的新鲜点，其余守住流派惯例。
   - **C 大胆**：至少 4 轴偏离，必须含融合或冷门流派修饰。平时只在探索轮用（`exploration_round` 是 off）；**用户明确要求走 v6.1-wild 时可以当主卡**（`references/model-routing.md`，2026-11-17）。
   - 每档写：偏离了哪几轴、和最近几首的距离（2a 里相同的轴数）、风险。
5. **2e AI 默认反查**
   - 作曲 14 条、歌词 8 条，逐条写“这次选了什么”。统一编号（H/R/A/M/L/V/P）和旧编号对照在 `references/ai-defaults.md`。
   - 作曲 14 条里，Suno 能用提示词影响的写清怎么写；只能听出来的标“听”，留给试听。
5b. **设计区**（2026-11-17 升级）：填 `brief-creative.md` 的“3 设计区”：user_requests、模型路由、控制通道、曲风身份、音步三行、四角色、题眼与动机、和声疏密、AI 默认自查。读 `theory-pocket.md`、`arrangement-roles.md`、这首的 `genre-identity/<曲风>.md`、`references/flow/flow-design.md`。check-input 会检查这一区有没有填。
6. **写 B 档**
   - 存成 `03_suno_inputs/suno-input.md`（主卡，先生成它），Settings 加一行 `- Tier: B`。
   - B 档仍然按工艺层的全部规则写：五句、字符、标签、副歌逐字相同、Exclude、设置。
   - 以流派模板为基线，词和写法可以另取自这些文件：

     | 文件 | 取什么 |
     |---|---|
     | `form-catalog.md` | 骨架、段落提示 |
     | `fusion-and-signature.md` | 融合、签名声音、乐器角色、和声色彩 |
     | `genre-pool.yaml` | 冷门流派修饰 |
     | `descriptors-extra.md` | 情绪、织体、人声的扩展词 |
     | `vocal-archetypes.md` | 人声坐标 |
     | `lyric-craft.md` | 歌词 |
     | `baselines.yaml` | 每个模板的变化槽 |

   - 必须继承所用模板的 `harmony_hint`、`bpm_range`（要离开它时在 ① 写理由）、`qc`、`master`。
   - 调式例外（本项目约定，2026-11-14，例子是 trap 用大调）：
     - 大调和小调可以互换，前提是用户和调用方都没定调或调式。
     - 互换就算这首唯一的大新鲜点，这张卡不再加 C4 的和声色彩。
     - `harmony_hint` 里调式以外的部分（进行的骨架、持续音、和声节奏）照样继承，① 写明进行在新调式下怎么写，例如同一组和弦改从关系大调的 I 级起。
     - 教会调式（dorian、lydian 等）和曲中改调式不在此列：它们走 MIDI（`references/theory/harmony-midi.md`）；Style 默认不写，用户要求时才写（本项目约定 D1，2026-11-17）。
   - check-input 对 descriptors-extra 里的情绪词报“没认出情绪词”时，按它自己的说明可以忽略，在卡里写 `<!-- 用的是 descriptors-extra 的词 -->`。
   - 两张卡都跑 `sp.py check-input`，都没有 ERROR。
7. **① 里追加**：创意轴表（A、B 各一列），以及 B 档和最近几首的距离。可以对 B 档再跑一次 `ledger compare` 核对。

## 生成和选择
- **首轮只生成 B 档**（本项目约定，2026-11-14，2026-11-17 再次确认，编号 D3）。B 的试听结果出来后，用一道选择题问用户要不要出 A 档；用户说出才点 A 档的 Create。3 轮上限不变。
- **B 档不过线就换回 A**：
  - “不过线”按原来的标准：scorecard 的一票否决项，或者用户听后选的反馈。
  - 第二轮改成生成 A 档那张卡。这是一次换整张卡，不是单变量迭代，属于约定好的例外。
  - takes.csv 的 notes 写“换回 A 档”。之后照旧一次只改一个变量，最多 3 轮。
- **试听和筛选照旧**：先听后下载、最多试听 3 条、按 brief 评判。辨识度只作人听的选择题（评分卡辨识度一套），不作为自动加分；`distinctness_tiebreak` 仍 off。
- **冷门流派试样**：某个冷门流派第一次当修饰用时，先出一次纯器乐试样（见 `genre-pool.yaml` 开头），算 3 轮里的 1 轮。

## 不做的
- 不为了“新”违反工艺层：否定词、评价词、艺人名、拟声词凑字、副歌改词，一律照旧不写。
- 不在一张卡上叠多个大的新鲜点。B 档只放一个，其余守住惯例。
- 不替用户做审美选择题以外的决定：听的项照旧问用户选择题。

## 记录
- `brief-creative.md` 填完，两张卡都留着。
- 复盘写回账本：TECH_PASS 后由 finish 自动写回（`ledger_writeback` 开着时）；关着时手动跑 `sp.py ledger add <项目>`。

## 原子层（这首走原子流程时；开关 atoms，原子化升级 2026-11-21）
按首算（见 `references/atoms-flow.md` 开头）：不走原子流程的歌本节不适用。走原子流程时，上面第 0–7 步由下面的步骤代替，完整流程和命令见 `references/atoms-flow.md`。“什么时候用、谁优先”“记录”照旧。“生成和选择”照旧，但“B 档不过线就换回 A”要先按下面“出 A 档”编出 A 档的卡。“不做的”第 1、3 条照旧，第 2 条（一张卡只放一个大新鲜点）由新颖预算代替。边做边填 `02_brief/brief-atoms.md`。

1. **用户要求与锁定**（brief-atoms 第 0 节）：用户原话抄两处：brief-atoms 第 0 节，和 `brief-creative.md` 设计区的 `user_requests`（check-input 从那里读 wild（v6.1-wild、v6-wild）和调式、转调的原话）。用户点名的曲风、人声、乐器写进 `compose-spec.yaml` 的 `view`、`locks`、`vocal_gender`、`language`。被别的 skill 调用时，它们锁的项照旧锁。
2. **账本**：定主轴前先看 `sp.py ledger show --overused`。`--pick` 以后就能用 `sp.py ledger compare` 看原子重合（对着模板空卡跑也行），Style 各轴等第 7 步正式卡编出来再看；结论写进 brief-atoms 第 7 节 AF01 那一行。
3. **概念主轴和锚点**（第 1–2 节）：原型、声音隐喻、三个感官靶子、8–14 个关键词。anchors 空着时，生成器按视图身份每一条各取一个原子当锚，脉冲、人声、调性中心哪个还缺再从视图中心补；没有视图时不补，只提醒。
4. **生成**：`sp.py compose <歌>`。候选按新颖预算分三档：A 低、B 中、C 高（区间是 P7 第一次校准后的值，P7 三轮用过、第三轮过线，仍是待确认假设）。A 档不再是模板卡，是新颖预算低的组合（本项目约定，2026-11-21）。
5. **连贯度和选定**（第 4–5 节）：四项各 0–2 分，任一项 0 分的候选不进主卡（AF14）；`sp.py compose <歌> --pick B` 写配方。换掉或补上的原子写理由（矩阵 reasons，AF10；手动加的写出处，AF11），不为新而新（AF15：同一维不放两个 tension 3，人声锚 tension ≤ 1）。B 那张有 0 分时怎么办，见 `references/atoms-flow.md` 第 2 节第 3 步。
6. **反参照**：照做，写进 brief-atoms 第 7 节末尾：这个题材最可能的 5–10 种做法和典型度，选中的组合避开了哪几种（设计稿 4.4）。
7. **段落矩阵、编译、预检**：`02_brief/atoms-matrix.yaml` → `sp.py compile <歌>` → `sp.py check-input`（写法和口径见 `references/suno-prompting.md` 第 13 节）。段与段换哪几维由这首决定，不规定“副歌要更大”；至少一个原子在全曲回来（`returns`）。新项目里的卡是模板空卡：先看 `.compiled.md`，确认后加 `--force`。
8. **① 里写**：档位、新颖度、偏离了哪几维、和最近几首的原子重合（`ledger compare`），代替创意轴表。

- **不再适用的**：第 6 步“以流派模板为基线”“必须继承所用模板的 `harmony_hint`、`bpm_range`”，以及调式例外的前三小条（大小调互换算作唯一的大新鲜点那一套）。继承的是锚点和锁定的原子。速度定了就写进 compose-spec 的 `tempo`（按半速、倍速等价过滤原子的速度带），矩阵里只写一个 BPM；全曲原子的速度带要有交集（兼容硬规则 C03）。`qc`、`master` 仍由 `sp.py new --genre` 的模板给。调式例外的最后一小条（D1）照旧：调式原子写进矩阵的 `design` 和 brief，Style 不写调式词，用户要求时才写（原话进 user_requests）。
- **出 A 档**：一个项目同一时间只放一档的配方和矩阵。用户选出 A 档时，`--pick A` 会先把 B 的配方和矩阵存进 `02_brief/_archive/`（文件名带档位），再写 A 的配方；接着写 A 的矩阵、`sp.py compile`（A 档配方编到 `suno-input-A.md`）；编完把 A 的两份另存进 `_archive/`，再把 B 的两份拷回 `02_brief/`；编 A 卡时 `local-post.md` 也换成了 A 的，放回 B 时一起从 `_archive/` 拿回。留哪一档的 take，后处理前就把那一档的两份放回 `02_brief/`。`--pick` 会按当前 compose-spec 重跑生成器，`--pick A` 前别改 spec。
- **v6.1-wild**：用户明确要求时，C 档可以当主卡，B 档对照另开一个项目，project.json 写 `"variant_of": "<原项目文件夹名>"`（`references/model-routing.md` 第 4 节后面的“开关 atoms 打开时”）。
