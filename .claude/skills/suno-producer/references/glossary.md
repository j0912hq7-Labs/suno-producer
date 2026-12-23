# 文档里的几个叫法

这套文档是在作者自己的工作区里写出来的，有些叫法只有内部资料才对得上。那些资料没有随仓库发布；不影响使用，知道它指什么就够了。

| 文档里写的 | 是什么 |
|---|---|
| 设计稿、升级设计稿、创意升级设计稿、原子化设计稿、upgrade-spec | 各次升级前写的内部设计文档，没有发布。“设计稿 4.8”这类编号只说明一条规则是哪次定的 |
| Q1、D3、C12、S5、N2、P7、F10 这类编号 | 同一批设计稿里的决定、批次、检查编号。写着“本项目约定”的就是默认规则，你可以改 |
| r01–r18 调研 | 2026-12-22 升级时的 18 份调研笔记，没有发布。结论已经写进各份文件，外部来源的许可见仓库根目录 `NOTICE.md` |
| 本机、本机实测 | 作者的电脑：Windows 11、Python 3.12、RTX 5080。换一台机器数值可能不同 |
| 作者的旧卡 | 作者升级 skill 之前写过的 Suno 输入卡。只用来说明哪些写法最容易写成套路，你自己的情况看 `sp.py ledger show --overused` |
| P7 盲听、三轮盲听 | 作者默认打开原子流程之前做的三轮小样本对照试听，每轮只有几首。写着“更吃亏”“输”的是那几轮的结果，不是统计结论 |
| 本账号 | 作者的 Suno 账号。“没在本账号验证”就是没有做过对照生成 |
| 【官方】【界面】【社区】【补充】 | 证据等级：Suno 官方页写的；界面上看到的；别人说的；本 skill 自己的选择 |
| `status: assumption` | 假设，没有验证过。验证过才改成 `confirmed` |
| 工具包 01、02（`mc-*`） | jtydhr88/music-composition-skills（MIT） |
| 工具包 04、05、11（`lw-*`） | jtydhr88/lyric-writing-skills（MIT） |
| 工具包 06（“78 包”） | musegen/music-prompt-skill（MIT）和 NuNaught/suno-songwriting-skill（Apache-2.0） |
| 工具包 08 | pemeunier/Electronic_Music_Mentor（MIT） |
| 工具包 09 | Cabbagito 的 guitar-theory、tubone24 的 midi-agent（都是 MIT） |
| bitwize | bitwize-music-studio/claude-ai-music-skills（CC0-1.0） |
| E 笔记 | 更早的一批外部资料笔记，没有发布 |
| 第三方提示词站 U、W | 只当故障旁证的商业网站，不列网址 |
| `t1a`、`t2b` | 第几轮、第几次点创建里的第几条 take |
| KEEP / CUT | 试听后留下 / 不要的 take |
| A 档、B 档、C 档 | 同一首歌的稳妥版、拉开版、更冒险的版本 |
