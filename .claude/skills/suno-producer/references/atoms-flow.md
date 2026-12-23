# 原子层的流程（开关 atoms 打开时）

> 2026-11-21 原子化升级 P6 新增；2026-11-23 起默认打开（三轮盲听过线后的本项目约定）。只在这首走原子流程时读：project.json 写了 `"creative": {"atoms": "on"}`（`sp.py new … --atoms` 会写），或者没写这一项、但 `references/creative/switches.yaml` 的 `atoms` 是 on 而且 `02_brief/` 里有 `atoms-matrix.yaml`；都要总开关 `divergence` 也开着。老项目（没写 `creative.atoms`、也没有段落矩阵）和写了 `"atoms": "off"` 的歌不适用本文件，SKILL.md 和各参考文件照旧。
> 方案：skill 根目录 `设计稿`（4.1 总流程、4.6 分档与段落矩阵、4.7 编译、4.8 回写、5.2–5.3 检查）。原子库怎么查：`references/atoms/README.md`。

## 1. 谁来打开、打开后谁优先
- 2026-11-23 起 suno-producer 写新歌一律开原子流程（`sp.py new … --atoms`）。不开的三种：用户说“这首用旧流程”（原话抄进 brief 的 user_requests）；用 Voice 或翻唱的歌；别的 skill 调 `sp.py new` 不带 `--atoms`，它们的卡照原稿手写。已经开了的歌要退回旧流程，在 project.json 的 `creative` 里写 `"atoms": "off"`。复制原子流程的项目去做 Voice 或翻唱时（复制会带着 `creative.atoms: on` 和段落矩阵），把新项目 project.json 的 `creative.atoms` 改成 `"off"`。
- 打开以后，SKILL.md 和各参考文件里和本文件冲突的旧写法按本文件读（第 4 节对照表、第 9 节）。用户在 `PROMPT-SOP.md`、`SOP.md` 里的规则，以它们里面“原子层打开时”的段落为准；没有那一段的地方照原文。

## 2. 一首歌怎么走
1. **开项目**：`sp.py new <歌名> --genre <模板id> --mode A|B --atoms`。`--genre` 仍要写：qc、master 区间和 check-input 提醒的参考歌名（CB-32）从模板读；要锚定的视图没有同名模板时，直接写视图 id 或技术档案 id，不借别的流派的模板（见本节 2026-12-22 那一条）。模板 id 和视图同名时，`02_brief/compose-spec.yaml` 的 `view` 会自动填上；要锚定的视图和 `--genre` 不同时，把 `view` 改成那个视图。
   - `--atoms` 建 `brief-atoms.md`、`compose-spec.yaml`、`atoms-matrix.yaml`，并在 project.json 写上 `"creative": {"atoms": "on"}`；不加 `--atoms` 时这些都不建、也不写（2026-11-23 起和 switches.yaml 无关，别的 skill 调用的 `sp.py new` 照旧）。老项目要打开，就在 project.json 写上这一项，再从 `templates/` 手动复制这三份进 `02_brief/`，把 brief-atoms.md 里的 `{{SONG}}`、`{{DATE}}` 换掉，compose-spec 的 `view` 自己填。
2. **定主轴和锚点**：先看 `sp.py ledger show --overused`，避开最近用滥的写法。再填 `02_brief/brief-atoms.md` 第 0–2 节和 `compose-spec.yaml`：用户原话和锁定、锚定视图、概念主轴（原型、声音隐喻、三个感官靶子、8–14 个关键词）、锚点。
   - anchors 空着时，生成器按视图身份每一条各取一个原子当锚；脉冲、人声、调性中心哪个还缺，再从视图中心补典型度 ≥0.5 的；没有视图时不补，只提醒。按视图身份补锚点时跳过 `ai_default` 和 `default_off` 原子（一条身份只剩这类原子时不补，给提醒），歌词维（L）原子不跳过：要避开它们，就自己写 anchors。compose-spec 写了 `language`（`ko`，混语写 `ko+en`）时，别的语言的歌词原子（`L.<子维>.<语言>-…`，例如韩语歌里的 `L.prosody.ja-no-n-tsu-peak`）不补成锚点，也不进抽样（P7）。按视图身份补的锚点还要合这首的速度（compose-spec 的 tempo，半速、倍速算等价；P7 校准）；缺调性中心时在 spec 的 locks 里写一个 H 原子，或者在矩阵写 key 和 mode，不要写进 anchors（写了 anchors，视图身份的锚就都不补了）。
3. **生成和选定**：`sp.py compose <歌>` 按种子出几十个候选，过兼容硬规则，按新颖预算挑出 A、B、C 三张（`02_brief/atoms-candidates.md`）。在 brief-atoms 第 4 节给三张打连贯度，任一项 0 分的不进主卡（AF14）。选定后 `sp.py compose <歌> --pick B` 写 `02_brief/atoms-recipe.yaml`（已有不同的配方时，先把它和不是模板的矩阵存进 `02_brief/_archive/`）。`--pick` 会按当前 compose-spec 和账本重跑生成器，两次之间别改 spec。
   - B 那张有一项 0 分时，按破坏从小到大处理：先在矩阵里换掉拖后腿的原子（reasons 写理由）；不够就 `--pick` atoms-candidates.md 里同一档的另一个候选 id；还不行就改 compose-spec 的 locks、exclude_atoms 或 seed 重跑。退回 A 档当主卡时，在 brief-atoms 第 5 节写明原因（AF13）。C 档只在用户要了 v6.1-wild 时当主卡（`model-routing.md`）。
   - 反参照照做：在 brief-atoms 第 7 节末尾列出这个题材最可能的 5–10 种做法和典型度，写明选中的组合避开了哪几种（设计稿 4.4）。
4. **段落矩阵**（2026-12-22 起可以先跑 `sp.py atoms draft <歌名>` 出一份草稿再改，见下面“多出来的几个入口”）（P7 第二轮起另外三条：写 `genre`，一段英文流派词，编进 Style 的前 20 个词；唱的歌全曲要有一个 V.timbre 和一个 V.part（放 global 或每段都放；对唱只要 V.timbre，声部按段放，编译器写成每段谁唱）；副歌至少换一项唱法（V）或律动（R），不只换乐器。P7 第一次盲听新流程输在这三处，check-input 的 AM-11、AM-12、AM-13 会提醒）：`02_brief/atoms-matrix.yaml`（模板 `templates/atoms-matrix.yaml`，写好后删掉 `template: true`）：每段的原子、能量、每个原子的理由（reasons）、全曲回来的原子（returns），以及调、速度、语言、`target_length` 和设置。段与段换哪几维、换几维由这首决定，不规定“副歌要更大”。
5. **歌词**：写进 `02_brief/lyrics.md`，并在矩阵写 `lyrics: 02_brief/lyrics.md`（`lyrics` 填文件路径，不是歌词正文）。矩阵指定的文件最先读；没指定时编译器先读输入卡里有词的 Lyrics，所以第一次 `--force` 以后再改 lyrics.md 就不生效。在 Suno 上用 Edit Lyrics 改过的词，同步改进这份文件再编译。歌词维默认不随机抽（compose-spec 的 `lock_dims: [L]`），由作词承担。
6. **编译**：`sp.py compile <歌>` 从矩阵编出输入卡（Style、段落标签、Exclude、Settings）、`02_brief/compile-report.md`（每个原子走哪条通道）、`02_brief/local-post.md`（本地后期单）；矩阵写了 `midi: true` 才出和声计划。写法规则见 `suno-prompting.md` 第 13 节。
   - 已有输入卡时只写 `.compiled.md`。新项目里的卡是模板空卡：核对 `.compiled.md` 后用 `--force` 写成正式卡（旧卡先存进 `03_suno_inputs/_archive/`），这时矩阵和换维模式才写回 atoms-recipe.yaml；目标卡原来不存在时，第一次编译就写回。
7. **预检和账本**：`sp.py check-input`（口径见第 5 节）。`--pick` 以后就能用 `sp.py ledger compare 03_suno_inputs/suno-input.md` 看原子重合（对着模板空卡跑也行），Style 各轴要等正式卡编出来再看；原子重合写进 brief-atoms 第 7 节 AF01 那一行。

**2026-12-22 扩库以后多出来的几个入口**
- **定主轴时先查情绪**：`sp.py atoms mood 夜`、`sp.py atoms mood "3am drive" --context city-pop`。27 族情绪，每族三栏：core（最直接的做法）、twist（少见但说得通的）、avoid（会冲掉它的）。至少从 twist 里挑一条进候选，不然容易又落回小调加混响。
- **新视图**：流派视图加了 11 份：amapiano、afro-house、phonk、memphis-rap、jersey-club、baltimore-club、k-pop、hyperpop、corridos-tumbados、norteno-banda、darkwave。`sp.py atoms view <id>` 看，写进 compose-spec 的 `view`。自己典型原子太少的视图用 `inherits` 从相近流派借（写法见 `references/genre-views/README.md`），没有它 A 档会抽到不相干的和声和曲式。选了“不用鼓组”（R.perc.drumless）就不会再抽到整套鼓型；想主歌无鼓、副歌进鼓，自己在段落矩阵里分段写。
- **段落矩阵可以先起草**：`sp.py compose <歌名> --pick B` 之后跑 `sp.py atoms draft <歌名>`，按配方和歌词的段落标签把原子排进各段，写 `02_brief/atoms-matrix.draft.yaml`（正式矩阵还是模板时可以加 `--write` 直接写进去）。它守的是 compat 和 P7 盲听的规则：曲风身份的鼓型从头就在，主副歌唱法或律动不同，有主唱的段落只有一件伴奏占人声频带，签名声音在前奏、副歌、尾奏回来；配方里没有音色、声部、鼓型时替你补一条并写明。**草稿不懂这首的主轴**：理由、和声旋律的设计句、情绪句、补上去的唱法，都要你按这首改过再编译。
- **`--genre` 不再只有 12 份模板**：`sp.py new <歌名> --genre darkwave --atoms` 这样直接写视图 id 也行（会顺手填好 compose-spec 的 `view`），或者写技术档案 id：pop-band、ballad、rnb-soul、hiphop-trap、club-electronic、synth-dark、rock-band、metal-heavy、folk-acoustic、jazz-acoustic、cinematic-orchestral、latin-carib、ambient-lofi（`references/tech-profiles.yaml`，只管 qc、master 和后期测量的流派族，没有配方；数值是待确认假设）。抒情慢歌写 `--genre ballad`，不要借舞曲模板。
- **新子维**：F.build、F.drop（铺垫和落点）、E.tension、E.release（张力和释放）、P.depth（纵深）、P.medium（介质质感）。`sp.py atoms query --sub F.build` 查。
- **Suno 没做到的，本地补**：`sp.py post-atoms for-atoms <原子 id…>` 告诉你哪些能在分轨上补、怎么补，哪些补不了、为什么（第 8 节“本地后期单”照它做）。只在某几拍、某一句上做的手法用 `sp.py moves`（`references/post/local-moves.md`）。
新原子大多没在 Suno 上听证过（`status: assumption`），一张配方里不要全是没验证过的。

## 3. 不变的
- 音频只来自 Suno 官方渠道（要发行的用官方下载）、不碰水印、−14 LUFS、真峰值、采样率实测。
- 副歌每遍逐字相同（例外只有用户点名要的两种，见 `suno-prompting.md` 第 13 节）。
- 提示词不写艺人名；Variety Off、Personalize Off；默认 v6.1，v6.1-wild 要用户原话（`model-routing.md`）。
- 首轮只生成 B 档（D3）；听的项用选择题问用户；迭代一次只改一个变量，最多 3 轮。

## 4. 新旧规则对照（左边在开关关着时照旧）

| 旧规则 | 开关打开时 |
|---|---|
| 开歌先选模板 id，从模板的 style_box 改起 | 锚定视图 + 锁定 + 锚点；模板只作历史参考组合，`--genre` 只管 qc、master 和参考歌名 |
| Style 五句必写、人声句在前、8–12 个短语、乐器 2–4 件 | 编译器写成整句（P7c，照第二轮手写版）：人声句带主副歌唱法弧线、流派和速度带律动、签名和应答在前的声音句、mood 和事件、一句混音句；位置词从矩阵算，不写少于 4 个词的句子；描述词超过 12 个、人声句超过 19 个词只给数字（INFO），乐器件数不要求。1000 字符、单一 BPM、物理词、无否定、无艺人名、无方括号和冒号标签照旧（`suno-prompting.md` 第 13 节） |
| 词从 `style-vocab/<流派>.md` 取 | 从原子库取（`sp.py atoms query`、`sp.py atoms show`），每个原子挑最合这首的一句写法 |
| A 档 = 模板卡；B 档偏离 ≥2 轴、只放一个大新鲜点；C 档 ≥4 轴含冷门修饰 | 三档按新颖预算定（A 低、B 中、C 高），都是组合 |
| 设计区的四角色、一句和声 | 段落矩阵；四角色只是织体写法之一 |
| 音步三行、同段句长规整 | 按 PROMPT-SOP 铁律四（开关打开时怎么读，看 PROMPT-SOP 文末“原子层打开时另外遵守”）；音步三行照写在 brief-creative 的 3a，账本从那里记 |
| “标题在副歌出现两次”“两段主歌不同形” | L 维原子，由这首的组合决定 |
| 能量必须降一次、动机 20 秒内出现之类每首必做的动作 | 可选原子，加用量统计（AF06、AF07），全是提醒 |
| AI 默认清单逐条反查（`ai-defaults.md`） | 标了 `ai_default` 的原子，生成器随机抽、算子换原子、按视图身份补锚点时都不用；A1、A2、A4 只在配方要了对应原子时判 |
| Exclude 按流派从 `exclude-catalog.md` 选 | 编译器起草（`suno-prompting.md` 第 13 节） |
| 评分卡对模板区间 | 评分卡 v2（`templates/scorecard-atoms.md`），按本首的设计判 |

## 5. check-input 的口径
- AF04（来源多样）只看锚点和锁定以外的原子；AF12 的“锚点不齐”里，矩阵写了 key 和 mode 就算有调性中心，只给信息（P7 校准）。
- AF01–AF15 都是提醒，只有 AF12 的兼容硬规则不过是 ERROR：有可用矩阵时按段查层数超过 6、低频主人、网格、原子声明的冲突，整首查速度带交集和原子声明的依赖；矩阵不能用时全部按整首查。
- P7 第二轮新增三条 WARN：AM-11 矩阵没写 genre（有视图时才报）、AM-12 唱的歌没有音色或声部原子（对唱只要音色）、AM-13 第一段主歌和副歌的唱法律动原子完全一样（副歌写了 cue 时只给信息）。P7 第三轮新增 AM-14：Intro 和 Verse 1 都没有视图身份里的 R 维原子（global 也算）时报 WARN，Intro 的 cue 写明无鼓时只给信息。
- “没有任何结构标签”从 ERROR 降为 WARN。vocals first、标签提示比例、设计区检查不再报。描述词数、人声句词数、Exclude 项数、段落名清单这类形状规则只给数字（INFO）。
- 用了默认关的原子（`default_off`）报 AM-10（WARN，写明它被哪条规则挡着）。副歌的两种例外原子（末遍改一行、累积式曲式）只在 brief-creative 或 brief-atoms 的 user_requests 里有用户原话时才不报；没有原话时 AM-10 和副歌文字不同（CB-18）都照报。用户真要了，在歌词里写 `<!-- keep: AM-10 用户原话 -->`。
- 照旧是 ERROR：三个框的字符上限，标题或 Style 为空、唱的歌没有歌词，Variety，Exclude 写 no 或 without，艺人名，整行括号，wild（v6.1-wild、v6-wild）没有用户原话。
- 想把一条 WARN 变成信息，在歌词来源里（`02_brief/lyrics.md`，或卡的 Lyrics 小节）写 `<!-- keep: 规则号 理由 -->`，编译器会把它带进新卡；写在别的小节，下一次 `--force` 就跟着旧卡进了 `_archive`。纯器乐的歌也一样写在 `02_brief/lyrics.md`：编译器把 keep 注释放进卡的 Lyrics 小节，正文仍留空。屏幕上只印 AF 编号，其余规则号在 `sp.py check-input <卡> --json <文件>` 存出的 JSON 里。

## 6. 三份 brief
- `brief-atoms.md`：主轴、锚点、连贯度、选定理由、防公式化自检。配方本身是 `--pick` 写的 `02_brief/atoms-recipe.yaml`。
- `brief-creative.md` 只填这几处：
  - “3 设计区”开头的 user_requests、模型路由、控制通道三行：check-input 从这里读 wild（v6.1-wild、v6-wild）和调式、转调的用户原话。控制通道写这首用的文字、MIDI、Cover、Song Editor、Studio；每个原子走哪条通道看 compile-report。
  - 3a 的音步三行。
  - 3c 的“题眼行”“承担动机的乐器（= 签名声音）”：账本从这两行记题眼和签名，极致线“签名声音不重复”靠它判断。签名声音仍是极致线和五道听题第 5 题要的：矩阵里要有一个原子承担它（多半就是 returns 那个），reasons 写明。
  - 第 0 节、2a–2e、3b、3d、3e 由配方和矩阵代替。开关打开时 check-input 不查设计区（CB-30）和三行音步（LL-19）；2a 的账本一行（CB-31b）改看 brief-atoms 第 7 节 AF01 那一行。
- `brief.md` 照旧填第 1、3、4、5 节；第 2 节候选方案不按五句写，只写一行“候选见 02_brief/atoms-candidates.md，连贯度和选定见 brief-atoms 第 4–5 节”。

## 7. 生成、迭代和换档
- 一个项目同一时间只放一档的配方和矩阵：check-input、audit、听题单、评分卡、账本都读 `02_brief/` 里那一份，并按它的档位找卡（A 档找 `suno-input-A.md`，其余找 `suno-input.md`）。
- 用户要出 A 档时：`--pick A` 会先把 B 的配方和矩阵存进 `02_brief/_archive/`（文件名带档位，例如 `atoms-recipe.B.<时间>.yaml`），再写 A 的配方；接着写 A 的矩阵、`sp.py compile`（编到 `suno-input-A.md`）；编完把 A 的两份另存进 `_archive/`，再把 B 的两份从 `_archive/` 拷回 `02_brief/`，改回原来的文件名。编 A 卡时 `compile-report.md` 和 `local-post.md` 也换成了 A 的（旧的 local-post 进了 `_archive/`）：放回 B 时把 `local-post.md` 一起拿回；要看 B 的 compile-report，再跑一次不加 `--force` 的 `sp.py compile`。用户留哪一档的 take，跑 audit 和 `atoms evidence` 之前，先确认 `02_brief/` 里放的是那一档。
- B 档不过线要换回 A 时，照上一条先编出 A 档的卡；这次换整张卡仍算 3 轮里的一轮，takes.csv 写“换回 A 档”。
- v6.1-wild 路线的 B 档对照另开一个项目（C 档和 B 档都编到 `suno-input.md`）；新项目的 project.json 写 `"variant_of": "<原项目文件夹名>"`，证据和账本才把两个项目算成同一首。
- 迭代时一次只改矩阵里的一个原子或一项设置，再 `sp.py compile <歌> --force`。出了问题怎么改见 `failure-playbook.md` 开头。
- 要留多条 take 时，新开的项目把 `02_brief/` 里的 compose-spec、配方、矩阵、brief-atoms、brief-creative 一起复制过去；新项目的 project.json 写 `"variant_of": "<原项目文件夹名>"`（同一张卡的两条 take 是一首歌，证据不能当成两首）；再写上 `"creative": {"atoms": "on"}`（复制过去的矩阵也会让它按 on 算，写上更明确）。

## 8. 生成后和交付
- `sp.py audit` 多一层逐原子核对；有配方的歌，`sp.py scorecard` 用评分卡 v2；`sp.py qc` 的时长只在被截断或短于 30 秒时否决。极致线见 `workflow.md`，评分口径见 `taste-rubric.md`。
- P7（2026-11-22）起 audit 还有明暗、宽度、人声频带三项标“校准中”的核对（数在 audit.json 的 `atom_measures`，阈值是 P7 暂定）：只作信息，不算照做率、不当原子证据，这些原子照样出听题；补本地后期也不能单凭它们，以听题答案为准。P7f 起：调只在传给了 Suno 时算照做率（矩阵 `key_in_style` 开、`midi` 开，或卡的 Style 里写了调；Style 里只有大小调或调式词时只比大小调），没传的调照样核对，只作信息；缺鼓原子只核对它所在的段（global 或每段都有时按全曲）。
- `sp.py atoms evidence sheet <歌>` 出听题单，用户答完 `sp.py atoms evidence add <歌>` 记下。同一种写法在两首不同的歌里都听到了（升一级、status 改 confirmed）或都没听到（降一级），`sp.py atoms evidence apply --write` 才改原子库；两头都够数算矛盾，不改；只看最近 4 首；不加 `--write` 只出计划（设计稿 4.8）。
- 本地后期单：拿到分轨、跑完 audit 和听题以后，只补 audit 原子层和听题判为“没有”的制作原子（Q8）。补出来的是新文件（铁律 8），交付时单列并告诉用户；补过的版本再跑一次 `sp.py qc`，技术验收仍以 `sp.py finish` 的输出为准。
- 交付时另写：档位、新颖度、原子层的照做率、听题答案。待确认假设另外列出：新颖度档位区间（A 0.50–0.64、B 0.62–0.76、C 0.76–0.92：P7 第一次校准后的值，P7 三轮用过、第三轮过线，仍是待确认假设）、AF 阈值（`atoms/af-rules.yaml`），以及这首第一次用到的 `status: assumption` 原子（check-input 的 AM-07 列出的那些）。

## 9. 读什么、哪些旧写法不适用
- 先读：`suno-prompting.md` 第 13 节（Style、标签、歌词、Exclude、预检怎么变）；`creative/divergence-playbook.md` 末尾“原子层”（步骤与分档）；`creative/README.md` 末尾（发散层的文件哪些还读）；`model-routing.md` 第 4 节后面的“开关 atoms 打开时”（wild 路线）；`failure-playbook.md` 开头的“开关 atoms 打开时”（出了问题改哪里）。原子库不整库读，用 `sp.py atoms query` 取切片。
- SKILL.md“每首必读”那一行这样读：style-vocab 不读（词从原子库取）；exclude-catalog 只在编译器推不满 2 项、要补的时候查；genre-templates 只看 qc、master；genre-identity 先看视图（`sp.py atoms view <id>`），有这一首对应的那份也照读；theory-pocket 看第 5 节；arrangement-roles 看第 2 节和开头的“开关 atoms 打开时”；vocal-tags、structure-tags、lyric-craft（看它第 0 节里的“开关 atoms 打开时”）、flow、rhyme、pronunciation-zh 照读。
- 这几处的旧写法开关打开时不适用：`modes.md` 模式 B 的“缺项用流派模板默认值”（改从视图身份和锚点取）；`sources-boundary.md` 清洗闸第 1、2 道的“五句结构”“8–12 个短语”（按 `suno-prompting.md` 第 13 节“资料边界”）；模板卡 `templates/suno-input.md` 里的五句注释和设计区注释（正式卡由 compile 写）；`ai-defaults.md` 的“在 brief-creative 的 AI 默认自查逐条写”和第 3 节“每首只放一个大新鲜点”（由新颖预算代替，极致线口径以 `workflow.md` 里“开关 atoms 打开时”那一段为准）。
- 被别的 skill 调用时仍听调用方的指令（SKILL.md 发散层 C2 一节）。
