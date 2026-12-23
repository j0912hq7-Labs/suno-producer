# 母带、母带后检查、交付

三个命令：`sp.py master`（做母带）、`sp.py gates`（母带后检查）、`sp.py deliver`（补交付物）。这里的数都是待确认假设，文件里写着出处。

| 文件 | 管什么 |
|---|---|
| `master.yaml` | 限幅默认值、`--auto` 的建议规则和幅度上限、链前后对比时什么算倒退 |
| `curves.yaml` | 匹配 EQ 用的目标曲线 |
| `chain-example.yaml` | 可选链的写法示例，复制一份再改 |
| `gates.yaml` | `gates` 每一项的线、结果等级、提示、出处 |
| `platforms.yaml` | 各平台播放时怎么加减响度，写着核对日期。平台会改，过期就重新核对 |
| `delivery.yaml` | 标签、剪辑、歌词时间轴、CD 规格、ISRC 提醒 |

## 母带

- 默认：20 Hz 高通 → 模板 EQ → 真峰值限幅（带保持段）→ 响度收敛到目标。`finish` 走的就是这条。
- 旧限幅：模板写 `master.limiter_mode: legacy`，或命令行 `--limiter-mode legacy`，输出和升级前逐样本相同。
- 可选链：模板写 `master.chain`，或 `--chain <yaml>`。都没写就不启用。`--chain none` 连模板里的也不用。
- 用了链，报告里会有每一步的参数、前后测量，还有和默认链等响对比的结果。有倒退（中频、辅音、真峰值、折单声道、低频相关等越线）时，正式输出（24-bit、16-bit、MP3）自动用默认链那版，带链的留在 `chain-version/` 给人比，原因写进 `notes`。听过还是要带链的，加 `--force-chain` 重跑。
- `--auto` 只给建议，写进报告和 `*_suggested-chain.yaml`；加 `--apply-auto` 才照做。单段 EQ 不超过正负 2 dB，多段压缩平均衰减不超过 2 dB。
- 参考曲：`--reference` 走 Matchering（只在 44.1 kHz 源上跑）；`--match-reference` 用本机的匹配 EQ，不改采样率。参考文件只在本机读，报告里只写文件名和 sha256，不进提示词。
- 段落增益 `sections` 的段名对 `project.json` 的 `sections`：写 `Verse` 管 `Verse 1`、`Verse 2`，不会碰到 `Pre-Chorus`。单段不超过正负 2 dB，斜坡在下一段开始前走完。

建议的顺序：先不带链跑一版，听了有具体问题再加对应的一环，一次只加一环。

## 母带后检查

- 结果只有 PASS / WARN / INFO，不阻断。主版本的响度和真峰值由 `qc` 判，这里不重复。
- 项目模式查完整版和伴奏版，自动找母带前文件、主唱分轨、清唱和带和声伴奏。单个文件用 `--premaster` 给母带前文件，用 `--version-of` 给主版本。
- “小喇叭上主唱比伴奏”用分轨量，不是从母带里分出来的。
- 平台那张表是按公开规则推算，不是实测；“依据”一列写了原文、二手还是社区。

## 交付

- 先跑完最后一次 `finish` 再跑 `deliver`。`finish` 重跑会把整个 `08_delivery` 移进 `_archive`，`deliver` 写的文件也跟着走，要重跑一次。
- 新文件写进 `08_delivery/07_release`，已有就写 `07_release_2`，不覆盖、不删除。
- 没给的发行信息空着，列进“要你填”。ISRC、权利信息不编造。
- 歌词时间只来自转写或 Suno 对齐结果。对不上的行不给时间，列在清单的 `missing`。转写的时间误差常有零点几秒，做卡拉OK 前要抽查。
- 16-bit/44.1 kHz 只在用户点名要 CD 规格时加 `--cd`，文件是重采样得到的，清单里会写明。
- 不做：DDP、Dolby Atmos、C2PA 签名、自动上传。
