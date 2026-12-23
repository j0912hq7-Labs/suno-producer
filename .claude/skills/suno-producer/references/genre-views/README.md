# 流派视图（references/genre-views/）

> 2026-11-21 原子化升级 P2 建立。方案：`设计稿`（skill 根目录）第 3.5 节。
> 状态：开关 `atoms` 是 on（2026-11-23 起；新歌用 `sp.py new … --atoms` 开原子流程）。原子流程的歌由生成器用视图算“离中心多远”、用身份原子保辨识度；老项目和不走原子流程的歌照旧用模板写卡。
> 2026-11-21 更新（P6）：生成器（P3）和编译器（P4）都已经用视图：`sp.py compose` 用它算典型度、补锚点，`sp.py compile` 从它的滑坡原子起草 Exclude。开关仍是 off。下面“和旧模板的关系”说的 qc、master 拆成技术档案，P5 没做，还没排期。

## 是什么
一个流派视图 = 这个流派的**中心**和**底线**，不是配方：
- `identity`：少了任一条就不像的那几条，每条可以有几种原子实现（`any_of`）。指定了曲风时，生成器把它们当锚点。
- `gravity` / `gravity_atoms`：最容易被平均成的邻近曲风，和滑坡时冒出来的原子。
- `taboo_in_exclude`：Exclude 里不许出现的词，防止把身份排掉。
- `tempo_band`、`meter_feel`：地道的速度带和拍感。
- **典型度不写在视图里**：由原子自己的 `seen_in` 反查（原子是唯一的数据源）。`typical_extra` 只在原子里补不了时用。
- **`inherits`（2026-12-22）**：新流派自己的典型原子只有十来条，生成器在和声、旋律、曲式这些维上没有中心可抓，A 档会抽到不相干的东西。写 `inherits: [{from: post-punk, weight: 0.85, dims: [H, M]}]` 从相近语境借典型度（乘 weight；不写 dims 是全部维度；`skip` 列不借的；滑坡原子一律不借）。只有写了它的视图受影响。
- `kind: template` 的视图来自旧模板，带 `reconstruct`：旧模板里的每个英文短语由哪些原子覆盖。这是“迁移没丢信息”的证明。

一共三类：`template`（12 个旧模板）、`genre`（28 个：17 份 style-vocab 词库，加 2026-12-22 的 11 个近年流派）、`pool`（26 个冷门流派）。

## 怎么用
```
sp.py atoms views                 # 校验全部视图（身份原子都在、Exclude 禁区、模板重建覆盖率）
sp.py atoms view pop-mandopop     # 看一个视图：身份、滑坡、禁区，以及各维度最典型的原子
sp.py atoms query --context lofi --max-typ 0.3 --dim T   # 在这个视图里不典型的音色原子（拉开用）
```

## 和旧模板的关系
`references/genre-templates/*.yaml` 保留，只读，作“历史参考组合”：qc、master 两节仍由技术流程读取（P5 再拆成技术档案）。模板里的音乐信息已经全部由视图 + 原子承接（`reconstruct`）。

## 怎么改
- 改完跑 `sp.py atoms views`（0 个错误）。
- 新加视图：id 先加进 `references/atoms/schema.yaml` 的 contexts，再给相关原子的 `seen_in` 补上这个语境，最后写视图。
- 听过以后把结论写进 `evidence`（日期、clip、哪条身份听到了）。
