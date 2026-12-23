# Suno 条款（读取日期 2026-11-05；2026-11-17 补两条；不是法律意见）

条款原文：https://suno.com/terms （Last Revision 2026-08-10，2026-09-03 生效）。下面只是 2026-11-05 读取时的要点。

## 与本 skill 直接相关的条款要点
| 主题 | 要点 |
|---|---|
| 自动化 | 禁止 “data mining, robots, scraping, or similar data gathering or extraction methods”（第 12 项）；禁止通过服务本意之外的方式获取内容（第 9 项）；禁止干扰服务（第 2 项） |
| 逆向与规避 | 禁止逆向工程；禁止规避内容保护（第 11 项）、规避 IP 封锁（第 13 项）。条款页未提验证码，但绕过人机验证与上述精神冲突 |
| API | 条款页没有 API 条款 |
| 账号 | 用户对账号凭证保密、对账号下一切活动负责 |
| 商用 | Free/Basic：仅个人非商用。Pro/Premier：Suno 将其对输出的权利转让给用户，但仍受条款约束；**商用需要“档位月度额度内的合规下载”**；合规下载的权利是永久的，不随退订或额度用尽失效。条款只写 download allocations，没提 Studio：Studio 是 Suno 提供的渠道，但是否算条款定义的 Download 未明确，发行前复核 |
| 认可渠道 | 条款写明不得对“未通过认可渠道由你下载”（“by you”）的输出做商业利用，录屏、录流被禁止。**Agent 在你的浏览器里代点下载，算不算“by you”未确认**。“由你本人点击”是本项目的保守解读，不是条款原文 |
| Remix | 无论档位，Remix 他人歌曲仅限个人非商用 |
| 竞争 | 输出和 Voice Model 不得用于与 Suno 竞争 |
| 水印/指纹/元数据 | 条款原文禁止移除或篡改 Suno 附加的指纹、水印、元数据，**限定条件是 “for the purpose of concealing or misrepresenting the provenance, service tier, or status of that Output”**。本项目的“任何步骤都不以此为目的”比条款更严，是项目规则 |
| 编辑与处理 | 下一句：“You may edit, process, or convert the format of an Output you are otherwise permitted to use to the extent such use is incidental.” “incidental” 没有定义，发行级母带是否算 incidental **未确认**，由用户发行前自行判断 |
| Suno 保留的权利 | Suno 保留附加指纹、水印或元数据的权利，用来标明档位和是否合规下载 |

## 对流程的约束
1. 要发行或商用的音频，只用 suno.com 的官方下载（WAV / 分轨；付费档，占当月额度）。Studio 导出算不算条款里的 Download 没有明确（见上文），只用于试听、挑选和内部处理；用它做出来的版本要发行时，换成官方下载的 WAV 重做一遍。
2. 不使用任何非官方的接口封装；不用流式地址、录屏。
3. 他人歌曲（含参考曲目）只用于本地分析与对标，不上传 Suno 做发行用途，不做 Cover/Remix 发行。注意 `--reference`（Matchering）会按参考曲目塑形母带的频谱：成品不含参考音频，但它确实影响成品，只用你合法持有的音频；只想做独立验收请用 `--ref-analysis`。
4. Suno Voices 建声音时要过 Suno 自己的朗读同意校验（官方流程，不是本 skill 的规则），校验由用户本人完成。只用自己的声音，或者已经得到本人同意的声音。
5. 发行商是否接收 AI 生成音乐、是否要求披露，发行前核对。Suno 博文（2026-09-08，“A New Partnership with Believe and TuneCore”）称用其 “new industry partner model” 制作的曲目可经 Believe/TuneCore 发行，并称二者此前拒收当时的 Suno 模型；未写明具体版本（v6、v6-wild、v6-mini），也未涉及 AI 披露要求，披露仍需发行前自查。
7. **上传音频和歌词会被筛查**：v6 起 Suno 加了筛查上传音频和歌词的保护措施，“safeguards to screen uploaded audio files and lyrics for unauthorized use”【官方，https://suno.com/blog/introducing-v6】。实测已发行歌曲的录音和歌词都会被拦（`suno-capabilities.md`）。被拦时不做任何规避（变调、加噪、截短、换字、插符号都算规避内容保护，条款第 11 项）。

## 母带与元数据（已知事实，勾选前要知情）
- 母带、伴奏、总线和清唱合成是**新写出的文件，不带源文件的容器标签**，信号经过 EQ 和限幅。没有任何步骤以隐藏或伪造 Suno 输出的来源、档位或状态为目的。
- 原始下载文件在 `04_takes`、`05_stems` 和交付的 `04_stems` 里逐字节保留；`source-spec.json` 记录了源文件的容器标签。
- 音频内水印是否被 EQ/限幅改变**未测过**。真实 Suno 文件是否带容器标签也未知，首批下载时要看 `source-spec.json`。
- 不把元数据原样写回母带：把标明档位或合规下载状态的数据盖到已修改的文件上，含义未必准确，等看过真实文件再决定。
