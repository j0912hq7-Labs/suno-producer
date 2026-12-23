# {{SONG}} — 原子配方（{{DATE}}）

> `sp.py new … --atoms` 开的项目会建出来（2026-11-23 起新歌默认加 `--atoms`），和 brief.md 一起用；老项目要用时手动复制。方案：skill 根目录 `设计稿` 第 4、5 节。
> 顺序：① 主轴 → ② 锚点与锁定 → ③ 跑 `sp.py compose` → ④ 给三张候选打连贯度 → ⑤ 选一张、写配方 → ⑥ 段落矩阵（`02_brief/atoms-matrix.yaml`）→ ⑦ `sp.py compile` 出输入卡 → ⑧ `sp.py check-input`（开关 atoms 打开时含 AF01–AF15）。
> 生成器只给候选；连贯度、选哪张由 Claude 判断并写理由。数值都是待校准的设计假设。

## 0 用户要求与锁定
- user_requests：<!-- 抄用户原话和日期：曲风、语言、人声、歌名、hook、点名的乐器；没有就写 无 -->
  <!-- atoms begin 2026-11-21 P6 -->
  - 同一段原话也抄进 `brief-creative.md` 设计区的 `user_requests`：check-input 从那里读 wild（v6.1-wild、v6-wild）和调式、转调（D1）的用户原话，不读这一行。项目里没有 brief-creative.md（`tiers` 关着）时，从 `templates/` 复制一份，按 `references/atoms-flow.md` 第 6 节只填那几处。
  <!-- atoms end 2026-11-21 P6 -->
- 调用方的锁定：<!-- 被别的 skill 调用时，它们锁的项（歌词、标题、签名句、标签名） -->
- 锁定的原子（写进 compose-spec 的 locks）：
- 锚定视图（compose-spec 的 view）：<!-- references/genre-views/ 的 id；没指定曲风写 无 -->

## 1 概念主轴（设计稿 4.1 ①）
- 这首站在哪个原型上（普遍的人类需要）：
- 声音隐喻（一句）：
- 感官靶子：材质 ___ ／ 空间 ___ ／ 运动 ___
- 关键词（8–14 个，中英都写，抄进 compose-spec 的 concept.keywords）：

## 2 锚点（设计稿 4.1 ②；保证好听，不计入新颖预算）
| 锚 | 原子 | 理由 |
|---|---|---|
| 脉冲锚（R） | | |
| 人声锚（V 或 M，tension ≤ 1） | | |
| 调性中心（H） | | |

## 3 生成
- `sp.py compose <项目>`：种子 ____，候选 ____ 个，过兼容硬规则 ____%。
- 候选表：`02_brief/atoms-candidates.md`。三张：A ____ ／ B ____ ／ C ____。
- 生成器的提醒（锚点、AF15、调性等）：

## 4 连贯度打分（设计稿 4.1 ⑤，每项 0 / 1 / 2）
| 候选 | 每个原子都打中靶子或是锚点 | 有桥（共用音阶、脉冲、持续音、同一空间） | 听起来是一个世界，不是拼盘 | 和歌词的原型对得上 | 合计 | 最大的风险 |
|---|---|---|---|---|---|---|
| A | | | | | | |
| B | | | | | | |
| C | | | | | | |

任一项 0 分的候选不进主卡（AF14）。

## 5 选定
- 主卡用：____（`sp.py compose <项目> --pick <A|B|C|候选 id>` 写出 `02_brief/atoms-recipe.yaml`）
- 理由：
- 换掉或补上的原子（理由写清，不为“新”而新，AF15）：

## 6 段落 × 维度矩阵（设计稿 4.6）
- 写在 `02_brief/atoms-matrix.yaml`（模板 `templates/atoms-matrix.yaml`）：全曲都在的原子写 `global`，每段写自己的原子或 `add` / `drop`，能量 0–10；`reasons` 写每个原子打中哪个靶子（AF10）。
- `sp.py compile <项目>` 读它出输入卡；矩阵按段查兼容（C06 层数、C01 低频主人、C02 网格、C10 冲突是硬规则；C07 人声频带、C08 音区是提醒），过不了先改矩阵。
- 段与段之间换了哪几维（换维模式，compile 后写回 atoms-recipe.yaml，账本记录）：
- 全曲“回来”的那个原子，以什么形式回来（矩阵的 `returns`、`returns_how`）：

## 7 防公式化自检（设计稿 5.2；全是提醒，不拦生成）
- AF01–AF04（不重复、离开中心、来源多样）：`sp.py ledger compare` 的原子重合 ____；锚点以外不典型的维度 ____ 个
- AF05 维度覆盖：显式选了 ____ / 10 维；H、M 有没有设计：
- AF06–AF09（反套路、段落形状、Style 形状、高频短语）：
- AF10 每个原子有理由：写在矩阵的 `reasons`（check-input 会列出没写理由的原子）
- AF11 地道性：生成器只抽地道的原子；手动加的原子出处：
- AF12 好听闸门：兼容硬规则过了；锚点齐；可唱性（写完歌词后查）：
- AF13 不默默回退：主卡是 A 档时写原因：
- AF14、AF15：见第 4、5 节
- 反参照（设计稿 4.4）：这个题材最可能的 5–10 种做法和典型度 ____；选中的组合避开了哪几种 ____

## 8 通道路由（设计稿 3.7）
- `sp.py compile` 写出 `02_brief/compile-report.md`：每个原子走了哪条通道（Style 文字 / 段落标签 / 歌词 / MIDI / 本地后期 / 只写在 brief），Style 有没有漏掉文字通道的原子。
- 和声、旋律原子要做实走 MIDI：只在用户说“这首要做和声”时把矩阵的 `midi` 改成 true（Q4），编译出 `02_brief/harmony-plan.yaml`，由用户本人在 Simple 模式上传。
- 制作原子 Suno 没做出来时，按 `02_brief/local-post.md` 在本地补（Q8）。
