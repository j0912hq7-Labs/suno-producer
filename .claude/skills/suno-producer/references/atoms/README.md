# 音乐原子库（references/atoms/）

> 2026-11-21 建立。文中的“设计稿”是没有随仓库发布的内部文档，见 `references/glossary.md`。
> 状态：开关 `atoms` 是 on（`references/creative/switches.yaml`，2026-11-23 起；三轮盲听过线后的本项目约定）。suno-producer 的新歌一律用 `sp.py new … --atoms` 开原子流程，生成器和编译器接管 B 档；老项目（project.json 没写 `creative.atoms`、也没有段落矩阵）、用户要旧流程的歌、Voice 和翻唱的歌、别的 skill 不带 `--atoms` 开的项目照旧用模板和词库，原子库这时只能手动查（`sp.py atoms`）。单首可在 project.json 的 `creative` 里写 on 或 off。

## 是什么
一条原子 = 作曲或制作中的一个决定：不提流派也能说清、能单独换掉、听得出来、说得出在 Suno 上怎么落地。十个维度，一维一个文件：

| 维 | 文件 | 管什么 |
|---|---|---|
| H | `H-harmony.yaml` | 进行、和弦色彩、配置、和声节奏、终止、调式、转调、持续音、非功能手法 |
| M | `M-melody.yaml` | 轮廓、音域、音程、音阶、动机、hook 构造、起句 |
| R | `R-rhythm.yaml` | 速度带、拍感、鼓型、微时值、切分、贝斯律动、复合节奏、打击乐 |
| T | `T-timbre.yaml` | 乐器、演奏法、处理过的音色、年代器材、合成器 |
| X | `X-texture.yaml` | 声部关系、密度、音区、进入方式、应答 |
| F | `F-form.yaml` | 整体形式、段落单元、开头、过渡、打断、收尾、动机布局、事件、铺垫（build）、落点（drop） |
| E | `E-energy.yaml` | 能量轮廓、对比来源、动态、张力（tension）、释放（release） |
| V | `V-vocal.yaml` | 音色、发声、音区、唱法、装饰、颤音、气息、拍感、投射、叠唱、角色、flow、处理 |
| P | `P-production.yaml` | 空间、质感、动态、立体声、频谱、剪辑、年代、用途、前后深度（depth）、重放介质（medium） |
| L | `L-lyric.yaml` | 押韵、音步、视角、时间、意象、修辞、标题、韵律、歌曲类型、段落功能 |

另有：`retired.yaml`（合并、改名后退役的 id，不得复用）、`schema.yaml`（格式与取值，校验以它为准）、`compat.yaml`（组合兼容规则）、`operators.yaml`（创意算子，和策略卡 K01–K57 的对应）、`lexicon-mood.yaml`（情绪描述词表；情绪不是原子，作为描述词挂在原子上）、`af-rules.yaml`（防公式化规则 AF01–AF15 的阈值和原子集合，check-input 的原子层读它，P4）、`exclude-words.yaml`（滑坡原子 → Exclude 裸词，`sp.py compile` 起草 Exclude 用，P4）。

## 一首歌怎么走（开关 atoms 打开时，P3–P4）
`sp.py compose <项目> --pick B` 出配方 `02_brief/atoms-recipe.yaml` → Claude 在 `brief-atoms.md` 打连贯度、换原子 → 写段落矩阵 `02_brief/atoms-matrix.yaml`（模板 `templates/atoms-matrix.yaml`）→ `sp.py compile <项目>` 出输入卡、编译报告、本地后期单（`midi: true` 时还有和声计划）→ `sp.py check-input`（含 AF01–AF15 和按段兼容检查）。
- 新歌开项目用 `sp.py new … --atoms`（2026-11-23 起的默认；哪些歌不开见 `references/atoms-flow.md` 第 1 节）：建好 brief-atoms.md、compose-spec.yaml、atoms-matrix.yaml，并在 project.json 写上开关。已经建好的项目，在 project.json 写 `"creative": {"atoms": "on"}`，再从 `templates/` 手动复制这三份进 `02_brief/`（换掉 brief-atoms.md 里的 `{{SONG}}`、`{{DATE}}`，compose-spec 的 `view` 自己填）。新项目的输入卡是模板空卡，第一次 `sp.py compile` 只写 `.compiled.md`，核对后加 `--force`。`compose --pick` 换一张之前，会把旧配方和不是模板的矩阵存进 `02_brief/_archive/`。完整流程在 `references/atoms-flow.md`（P6）。

## 2026-12-22 扩库
- 新增约八百多条，来源是十八路调研（v6.1 官方说明、社区词库、乐理与编曲文献、流派资料、制作资料），每条的 `source` 写明出处和性质。`evidence` 是“未验证”或“社区无试听”的占绝大多数：能不能照做要靠听题慢慢核。
- 新子维六个：`F.build`、`F.drop`、`E.tension`、`E.release`、`P.depth`、`P.medium`。
- Suno 没做到、但属于混音或效果的，查 `local-post.yaml`（`sp.py post-atoms for-atoms <原子 id>`）或原子自己的 `local_post`；里面写“配方 L几”的，对照 `../post/local-moves.md`。

## 怎么读
- **不要整库打开。** 2517 条原子（2026-12-22），整库读会把上下文塞满。用查询取一个切片：
  ```
  sp.py atoms query --dim R --tempo 84 --pulse swung-16 --context mandopop-guofeng --max-typ 0.5
  sp.py atoms query --dim T --text guzheng
  sp.py atoms show T.inst.felt-piano
  sp.py atoms stats
  sp.py atoms render --dim H --out <目录> --wav      # 把和声、旋律原子的 midi_example 渲染成 MIDI 和预听 WAV
  ```
- `seen_in` 是“常见于哪里”的统计（典型度 0–1），不是归属。同一个原子可以出现在任何流派里。
- `suno.control` 和 `suno.evidence` 说的是 Suno 会不会照做；乐理依据写在 `source`。`control: none` 的原子文字管不住，要走 MIDI、Cover 或本地后期，或者只写在 brief 里、不计照做率。
- 和声（H）、旋律（M）原子带 `midi_example`：一段能用 `sp.py midi` 渲染的小例子（2026-11-21 P1b）。想听某个和声手法是什么样，渲染它就行；要在 Suno 上锁住它，把例子扩成整首的和声计划走 MIDI 起歌（`theory/harmony-midi.md`）。
- `see_also` 指向相关但不是同一个决定的原子（例如同一个手法在节奏和织体两维的两个侧面）。
- 流派视图在 `references/genre-views/`：身份、滑坡、Exclude 禁区、速度带；典型度由这里各原子的 `seen_in` 反查（`sp.py atoms view <id>`）。
- `default_off` 的原子被你的规则挡着（例如副歌末遍改一行），默认不用，逐首打开。

## 怎么改
- 改完跑 `sp.py atoms check`（0 个错误才算改好）和 `sp.py selftest-atoms`。
- id 永不复用。装进 skill 以后要淘汰一条原子：改 `status: rejected`，不要真删，账本里可能还引用它；合并、改名掉的 id 记进 `retired.yaml`（校验会拦住复用）。
- 听过以后更新 `suno.evidence`、`status`：本机两次以上听题一致才改 `confirmed`（设计稿 4.8）。
- 新加文件先登记 `references/file-roles.yaml`（铁律 17）。

## 回退
不想用原子流程时，把 `references/creative/switches.yaml` 的 `atoms` 改成 off（2026-11-23 起默认 on）；单独一首歌要退回旧流程，在它的 `project.json` 里写 `"creative": {"atoms": "off"}`。关掉以后别的流程不读 `references/atoms/`，这个文件夹留着就行，不用删。想找回改动前的内容，看 git 历史，或者从仓库重新取一份。
