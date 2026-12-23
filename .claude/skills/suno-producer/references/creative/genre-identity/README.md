# 曲风身份（genre-identity）

> 2026-11-17 升级新增（设计稿 6.3 U6）。**一个曲风一个文件，一次只读这一首用的那一份。** 不要为了“参考”把几份一起打开：几份身份混在一起，正是曲风被平均掉的原因。
> 用途：写卡前守住“少了它就不像”的东西；Exclude 不误杀身份；反馈“不像这个曲风”时先对这里。

## 文件清单
| 文件 | 对应 |
|---|---|
| `pop-mandopop.md` | 模板 `pop-mandopop`（华语中速抒情） |
| `dance-pop-house.md` | 模板 `dance-pop-house` |
| `dark-edm-cover-remix.md` | 模板 `dark-edm-cover-remix`（Cover 通道） |
| `dongbei-shaman-orchestral-trap.md` | 模板 `dongbei-shaman-orchestral-trap` |
| `jazz-rnb-memphis-melodic-rap.md` | 模板 `jazz-rnb-memphis-melodic-rap` |
| `mandarin-deadpan-minimal-trap.md` | 模板 `mandarin-deadpan-minimal-trap` |
| `pop-rap-edm-switch.md` | 模板 `pop-rap-edm-switch` |
| `trap-classical-jersey-club-rap.md` | 模板 `trap-classical-jersey-club-rap` |
| `trot-dj-multigenre-remix.md` | 模板 `trot-dj-multigenre-remix` |
| `trot-edm-oneshot.md` | 模板 `trot-edm-oneshot` |
| `kr-rap-jersey-club-dj-remix.md` | 模板 `kr-rap-jersey-club-dj-remix`（韩语说唱 DJ Remix，2026-11-18） |
| `kr-rnb-trap-jersey-club.md` | 模板 `kr-rnb-trap-jersey-club`（韩语女声 R&B × trap × Jersey club，2026-11-19） |
| `folk.md` | 民谣（还没有模板；词库 `style-vocab/folk-acoustic.md`） |
| `rock.md` | 摇滚（还没有模板；词库 `style-vocab/rock.md`） |

文件名用模板 id；没有模板的曲风用英文通名。

## 每份七行
1. **身份三条**：少了任意一条就不像这个曲风。生成和迭代的资源优先保它。
2. **邻近滑坡**：最容易被平均成的邻近曲风（例：只写 jazz 会被平均成 smooth jazz）。
3. **Exclude 禁区**：Exclude 里不许出现的词，防止把身份排掉。
4. **音步**：对称音步还是错落音步（`flow/flow-design.md`）。
5. **四角色**：铺底、律动、抬副歌、应答惯用什么（`arrangement-roles.md`）。
6. **AI 默认跑偏**：这个曲风最常见的默认，引用 `ai-defaults.md` 的编号。
7. **证据**：听过的 take 和日期，或写“未听过”。

## 怎么用
- 写卡前：身份三条要在 Style 或段落标签里落地；第 3 行的词出现在 Exclude 里就删。
- wild 路线：身份三条写全；选优时“五秒定曲风”一票否决（`model-routing.md`）。
- 反馈“不像这个曲风”：先对身份三条，再查 Exclude 有没有把身份杀掉；第一步不加 authentic、emotional、heartfelt。
- 用户在消息里指定的曲风、乐器、人声优先；这里写的惯用乐器只是默认。
- 听过以后：把结论写进第 7 行（日期、clip、哪条身份听到了、哪条没有），同时写进对应模板的 `evidence`。

## 来源与清洗
- 材料：本 skill 的 `style-vocab/`、`genre-templates/*.yaml`；bitwize-music-studio/claude-ai-music-skills 的流派档案（CC0-1.0）的 Characteristics 与 Lyric Conventions 两节。
- 清洗：`genres\` 的 Artists、Reference Tracks 两节整节丢掉；过 `artist-blocklist.txt`；删掉“X style”、厂牌名、评价词。
- 外部 `github\woneway__suno-song-creation\references\genre-profiles.md` 没有许可证，只借了“身份要素、常见跑偏”这个分栏思路，没有抄文字。

## 第二期
从上面那个上游的流派档案（388 个，CC0）按需补，一次补一份，规则同上。`music-genre-finder` 的约 5900 个流派只用来查一个修饰名；`genre-pool.yaml` 仍是“冷门修饰加第一次器乐试样”，不倒进 Style。
