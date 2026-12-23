# 失败对策手册（一次只改一个变量；对策来源多为第三方资料，待实测）

> 这首走原子流程时（开关 `atoms`，按首算，见 `references/atoms-flow.md` 开头；原子化升级 2026-11-21）：下面的对策都落到段落矩阵上：Style 的一句改矩阵的 `phrases` 或换一个原子；Exclude 改矩阵的 `exclude`；段落提示、谁进谁出改那一段的 `cue`、`add` / `drop`。改完跑 `sp.py compile <歌> --force`，一次一个变量照旧；手改正式卡会被下一次 `--force` 盖掉。“编制从头到尾不变”“副歌三遍一样”只在配方选了减法类、副歌变化类原子时才按缺陷处理。要留两条 take 时，`02_brief/` 里的 compose-spec、atoms-recipe、atoms-matrix、brief-atoms、brief-creative 一起复制，新项目的 project.json 写 `"variant_of": "<原项目文件夹名>"`（`references/atoms-flow.md` 第 7 节）。

| 现象 | 先试 |
|---|---|
| 人声被埋 | 人声句放最前，写位置词 `lead vocal in front of the band, close-miked and dry`，主歌配器写 sparse（来源称 prominent 这类评价词效果弱） |
| 流派跑偏 | 流派词写得更具体（2–3 个，不超过） |
| 歌曲提前截断 / 收不住 | 加 `[Outro]` 与 `[End]`，减少段落数 |
| 主歌被重复唱、或多唱出一段 | 标签写清楚（Verse 1 / Verse 2），两段主歌写成不同形；副歌仍然逐字重复。多出来的整段用 Crop 或 Replace Section |
| 发音错 | 第一步 Remaster，Variation strength 选 Subtle（官方说它能让咬字更清楚，help 8105281）；不行再在歌词框内拼写替换后 Replace Section（只放歌词框）；英文同形异义词先问用户；中文多音字按 `pronunciation-zh.md` |
| 出现不想要的元素 | Exclude 里写 2–4 个裸元素（不写 no） |
| 比预期慢、稀、长 | Style 显式写 BPM、密度、长度 |
| 摇滚/金属人声音色泛化 | 加强人声质感描述；仍不行 → 向用户提出改走 v6.1-wild（用户同意才走，`model-routing.md`），选中的 wild take 按官方路线带回 v6.1 精修（先 Remaster Subtle，再考虑 Cover），或 Custom Model |
| Cover 偏离原旋律 | 先确认 Variety=Off 且 Max Mode=On，再考虑提高 Audio Influence |
| 没感觉、太平 | **不再先加情绪词。** 先查三样：歌里有没有一个具体的人和一个时刻（`creative/lyric-craft.md`）；Exclude 有没有把曲风身份排掉（`creative/genre-identity/<曲风>.md` 第 3 行）；段落之间有没有编制进出（`creative/arrangement-roles.md` 第 5 节）。三样都在，才改每段的段落提示（只写与上一段的差别）。同一句抱怨第二次出现，按下面“硬停”处理 |
| 人声像流派默认、没有辨识度 | 人声句改成音域 + 音色 + 唱法；仍然通用就把音色写进段落标签，Exclude 加 `generic polished pop vocal`；再不行，向用户提出换 v6.1-wild，由用户决定 |
| 换流派或换速度的歌糊成一团 | 不要把几套流派和 BPM 写进一个 Style：全曲用同一个速度，或从切换点 Extend 并换 Style，或分段生成后拼接（`suno-prompting.md` 第 6 节） |
| 前奏太长或开头有哼唱 | Style 写清楚开头怎么进；Exclude 加 `long intro, humming, spoken intro`；仍不行用 Crop |
| 一段不好、其余都好 | 不重新生成：Replace Section 只换那一段，前后各留出过渡 |
| 念歌词、不唱（2026-12-22，社区说法，待本机验证） | 按顺序试，一次一项：这几行砍掉约三分之一的音节 → 句尾要拖长的字换成开口元音 → Style 人声句加演唱动词（`sings long, held notes`）→ 用一段自己哼的旋律当参考音频（你本人上传） |
| 结尾弱、被截断或多出一段器乐 | 从最后一个强点 Extend；多出来的用 Crop |
| 歌对了但声音糙 | 先 `sp.py post <歌名> --upgrade`（不花积分）等响对比；不够再 Remaster，从 Subtle 开始 |
| 想换编曲但保留旋律 | Cover：Variety Off、Max Mode On；跑偏了不要再叠变换去救 |
| 不知道提示词好不好 | 来源建议同一提示词至少看 4 条再下结论；一轮只改一个变量 |
| 立体声偏窄 | 不改提示词，混音/母带阶段处理，改后跑单声道折叠检查 |
| 分轨串扰 / 混响共享 | 改用 Split from Mix 单独拉目标轨（官方称会重新生成，可能和主版本不完全一致，要对照通听）；仍有串扰则对已提取的轨再提取一次 |
| QC：`mono_fold_loss` 否决 | 看 `qc-report` 里哪个频段；回到混音阶段缩窄该频段，或换 take |
| QC：`source_lossless` 否决 | 有损文件可以跑，但会判未通过（技术决定，见 `release-spec.md`）。从 Suno 重新下载 WAV，不要用 MP3 |
| QC：`limiter_pre_gain` 警告 | 源太安静/太动态：优先换 take，其次接受并检查 LRA |
| QC：响度偏离 >0.3 LU | 素材动态异常；人工检查，不要硬压 |
| 下载额度不够 | 先站内试听，只下载入选 take；重复下载不计额度。耗尽时由用户选：等账单日、本人买额外下载；只是内部处理就先用 Studio 导出（Premier），发行前再换官方下载 |
| 出现验证码 / 登录弹窗 | 停止，交还用户，等用户回复“完成” |
| ingest 状态 `BLOCKED` | 有阻断项，除报告外磁盘上什么都没动，上一轮结果还在。按提示解决后重跑 |
| ingest 提示“inbox 里有压缩包” | 把 ZIP 解压到 inbox 的子文件夹（文件夹名带 stems），再把 .zip 移出 inbox |
| 两个文件夹里有同名分轨 | `--assign` 要写 inbox 内的相对路径，或把旧文件移出 inbox |
| ingest 提示文件读不出 | 文件损坏或下载没完成，重新下载（重复下载不计额度） |
| ingest 提示“角色冲突” | 同一角色有两个文件，已阻断。按提示用 `--assign 文件名=角色` 逐个指定（`=mix` 表示整曲，`=exclude` 表示不用，`=auto` 清除之前的指定）；不要手工往 05_stems 放文件 |
| ingest 提示“角色无法识别” | 文件放在 `05_stems\_unassigned`，不会进入伴奏和工程。用 `--assign` 指定；有效角色见 `sp.py ingest --help` |
| finish 要求选定整曲 | 用 `--take 整曲文件名`；如果整曲被误认成分轨（歌名恰好像分轨），用 `--assign 文件名=mix` |
| finish 说 selected_take 与 inbox 矛盾 | 之前选过别的整曲。用 `--take` 明确指定这次要处理哪一个。inbox 里有多个整曲时必须 `--take`，`selected_take` 不会替你决定 |
| finish 说分轨和整曲不像同一个 take | 分轨很可能来自另一条 clip：重新下载这条 take 的分轨，不要强行继续 |
| finish 提示分轨“可能不全” | 分轨相加与整曲差异偏大：对照通听，缺乐器就重新提取 |
| 母带“未收敛” / 增益衰减偏大 | 素材动态过大或本身已很响：优先换 take，不要硬压。内置限幅器很基础，高要求用 Pro-L 2 / Ozone 人工母带 |
| 页面操作成功，本地却没有结果 | 走 Claude in Chrome 时先查 `list_connected_browsers`：动作可能跑到了别的设备，不要先怀疑浏览器设置或下载被拦。走 ego 时看 `sp.py ego doctor` 和作品列表 |
| `sp.py ego` 说读不到控件，或填的和卡对不上 | Suno 改版了，或页面还没加载完。先重跑一次 `sp.py ego doctor`；还读不到就按 `ego-operator.md` 第 5 节看页面，改 `scripts/studio_selectors.json` 的标签 |
| `sp.py ego create` 点了创建却没等到新歌 | 不再点。先看作品列表和积分：扣了分就等歌出来，跑 `sp.py ego collect <歌名>` 补记（只认歌，不点创建）；没扣分再查原因 |
| 收到的是 MP3 | 只能试听：finish 判未通过，也出不了伴奏和人声。回到这条 take 重新下载 WAV，已解锁的歌重复下载不扣额度 |
| 要留两条 take | 第二条开新项目，做法见 SKILL.md 命令表“要留多条 take”一行：原子流程的歌加 `--atoms`，把配方、矩阵、两份 brief 一起复制，`project.json` 写 `variant_of`；另外复制 `suno-input.md` 和这条 take 的那一行 `takes.csv`。两套分轨不能放进同一个项目 |
| 同一首歌有多个同名文件 | 用 ffprobe 实测时长区分，不靠文件名 |
| 想再次下载分轨 | 重新打开 Get Stems / MIDI 后直接点 Download，不要点 Extract |
| 找上一轮的成品 | `finish` 会把 06_mix、07_master、08_delivery 移到 `_archive\<时间戳>\`，失败时自动移回；`ingest` 归档有变化的 05_stems；`pack` 单独重跑时备份 `project.rpp`（`project.rpp.bak-<时间戳>`）并重建 media。脚本从不删除 |
| 工程的对照整曲不对 | 重跑 `finish --take`，或 `sp.py pack <歌> --take 整曲文件名` |
| Extend 后歌词重复或残留不想要的段 | 起点不能只看波形：先转写 clip（faster-whisper 传数组，别传路径，av 版本不兼容），用歌词定起点 |
| 分轨相对整曲逐步漂移、分轨更短 | 先按 Follow tempo changes 重新下载（不要再点 Extract）；整曲来自 Studio 导出时尤其要查 |
| 长窗口 librosa.yin 崩溃（Windows 访问冲突） | numba 问题，改用 FFT 自相关 |

## 同一句抱怨说两次就停
同一句反馈出现第二次（太平、不像、没人、咬字糊……），说明上一轮的改法方向错了：
1. **停止改词面，停止往 Style 里加同义词**（`ai-defaults.md` P2）。
2. 按顺序查四样，写进 `takes.csv` 的 notes：
   - 身份要素还在不在（`creative/genre-identity/<曲风>.md` 第 1 行）；
   - Exclude 有没有误杀身份（同一文件第 3 行）；
   - 核心段是不是太长、太绕，普通人哼不出来（`creative/lyric-craft.md` 的可唱性）；
   - 是不是旋律故障（下一节的 `fault`）。
3. 查完再动**一个**变量，写进 `var` 列。
4. 同一个 `fault` 出现两次，停下改 brief，不再在卡上修。

## 旋律故障：每类只有一种修法
`takes.csv` 记三列：`motif`（动机怎么用：重复 / 模进 / 倒影 / 分裂 / 扩缩）、`fault`（下表六类之一）、`var`（这一轮唯一的改动）。故障类型由用户的听题答案定，Claude 听不到，不凭感觉填。

| fault | 听到的 | 唯一修法 |
|---|---|---|
| 音域越界 | 主唱够不着或喊破了 | 改人声句的音区词（mezzo → alto、tenor → baritone 一类） |
| 大跳不回收 | 旋律跳上去就不下来，句子悬着 | 改人声句的音区词，把音域收窄一档 |
| 节奏同质 | 主歌副歌同一种句子节奏 | 改主歌音步里重音之间的轻音节数（`flow/flow-design.md`） |
| 高潮无预备 | 副歌突然来，没有推上去的感觉 | 预副歌行长减半 |
| 动机不回归 | 题眼的节奏前面有、后面没了 | 把主歌动机移回副歌首句（题眼行的字数和重音照抄） |
| 调式漂移 | 副歌听着换了调或换了大小调 | Style 里只留一个大调或小调写法，删掉其他调色词；还漂就走 MIDI（`theory/harmony-midi.md`） |

**禁止用“副歌更响更满”来修任何一类。**

## 新增症状
| 现象 | 先试 |
|---|---|
| 编制从头到尾不变 | 改段落进出：段落标签写谁进谁出（`[Verse 2 - drums out]`），至少一件中途进、一件提前退（`creative/arrangement-roles.md`） |
| 副歌三遍一样 | 改每遍差的那一项（编制、应答、和声节奏三选一），歌词仍逐字相同 |
| 60 秒后和弦循环 | 从循环开始前 Extend 续写，续写时换一句和声疏密；或分段生成再拼接（`suno-prompting.md` 第 6 节） |
| 说唱吞字 | 先减行数，再减每行音节，最后才动 BPM |
| 前奏听不到题眼节奏 | 只改前奏标签（`creative/arrangement-roles.md` 第 8 节） |
| 没有一次句间应答 | 只改应答的进出 |

## v6.1-wild 路线的症状
只在用户要求了 v6.1-wild 时适用（`model-routing.md`）。wild 每轮至少 4 条再下结论。

| 现象 | 先试 |
|---|---|
| 曲风漂移（五秒听不出是哪个曲风） | 一票否决，淘汰这条。下一轮 Style 把身份三条写全；Style Influence 首轮 60【补充，待测】；不加 Weirdness |
| 人声性格跑偏（音色、唱法和人声句对不上） | 人声句改成音域 + 音色 + 唱法 + 换声点（`vocal-tags.md`）；选中的 take 带回 v6.1 用 Remaster Subtle 保住其余部分 |
| 结构散（段落认不出、副歌不回来） | 段落标签补齐、副歌逐字相同；还散就带回 v6.1，用 Song Editor 调段落（`producer-playbook.md` 3.2） |
| 3 轮不过线 | 停下给选项：回 v6.1 用 B 档，或换方案 |
