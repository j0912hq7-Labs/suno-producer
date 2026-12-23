# Exclude 补充：题材的字面声音（发散层 C8）
> 只在发散层总开关和 `descriptors_extra` 都 on 时读。
> 用途：题材本身就是一种声音（枪、雨、警笛、欢呼）时，给 Exclude 一类候选裸词，防止题材被做成音效。

## 0. 和 exclude-catalog.md 的关系
- 只叠加：`exclude-catalog.md` 一个字都不改。这里是它“按要防的失控选”之外的另一类候选，叫“题材的字面声音”（S24）。
- 只用于 B 档（和探索轮的 C 档）。A 档卡（`Tier: A`）照旧只用 exclude-catalog（C2）。

## 1. 规则
1. **只是候选**。Exclude 仍是 2–4 个裸词，逗号分隔（exclude-catalog 规则 1），不写 no、without（预检报 ERROR）。字面声音一般只占 1 项，其余留给 exclude-catalog 里人声、段落、质感那几类。
2. **不排除 Style 里要求或暗示的东西**（exclude-catalog 规则 2）。工艺层词库里本来就有正当的环境声写法：`lofi.md` 的 rain ambience，`ambient-newage.md` 的 ocean waves、wind in the trees，`kpop-jpop.md` 的 siren effects，`classical-film-score.md` 的 ticking clock rhythm，`electronic.md` 和 `rock.md` 的 crowd chants。Style 写了这些，就不排对应的声音。预检只按字面比对（`sirens` 对不上 `siren effects`），暗示要自己核对。
3. **什么时候放**：歌名、hook 或核心意象正好就是这个声音（例如副歌反复唱“枪声”“下雨”）时，首轮放 1 项；其他情况等听到泄漏再加（exclude-catalog 规则 3：说出你听到的具体泄漏）。
4. **要的是意象，不是音效**：歌词照写“雨”，Style 不写对应的环境声。
5. **写具体的，不写泛词**：排 `church bells`，不排 `bells`（会连 glockenspiel、bell keys 一起压低）；排 `fire crackling`，不排 `crackle`（vinyl crackle 是质感）；排 `gunshots`，不排 `drums`。
6. **可靠性**：Suno 会不会因为歌名、歌词自己加音效，加了以后 Exclude 压不压得住，都没在本账号验证（`status: assumption`）。`structure-tags.md` 记的是反方向的经验：主动要雨声、雷声多半出不来。所以这一类的优先级低于 exclude-catalog 原有的几类。

## 2. 题材 → 字面声音（18 类）
每行 1–3 个候选，挑 1 个（最多 2 个）放进 Exclude。

| 题材 | Exclude 候选（裸词） | 为什么 | 什么时候不排 |
|---|---|---|---|
| 战争、战场、抗争 | `gunshots, explosions, air-raid sirens` | 歌词里的“枪”“炮”“战场”可能被做成音效拼贴，盖住人声和律动 | Style 要了 war drums、taiko、timpani：那是乐器，只排具体的音效，不排 drums 一类 |
| 城市夜晚、街头、追逐 | `traffic noise, car horns, police sirens` | 防止做成街头采风，前奏里一片车流 | Style 写了 siren effects、siren riser 这类合成器效果时不排 sirens |
| 雨、雷、海 | `rain sound effects, thunder, ocean waves` | 防止环境声铺满全曲，抢掉“雨”在歌词里的位置 | 低保真、氛围曲写了 rain ambience、ocean waves 时不排 |
| 电话、等消息、失联 | `phone ringtone, phone vibration, notification sounds` | 防止副歌前后插一段铃声当“梗” | 人声的 telephone filter 是人声处理（exclude-catalog 里的一类），别连它一起排 |
| 舞台、成名、比赛、演唱会 | `crowd cheering, applause, stadium crowd noise` | 防止做成现场录音的欢呼和掌声 | Style 要了 crowd chants、gang vocals、stadium echo 时不排 crowd 一类 |
| 火车、车站、远行、离别 | `train horn, railway sounds, station announcements` | 防止加汽笛、轨道声和站台广播 | 乡村音乐的 train beat 是鼓的律动写法，不冲突 |
| 时间、钟表、倒计时 | `ticking clock, alarm clock` | 防止全曲铺一层滴答声 | Style 写了 ticking clock rhythm（电影配乐的节奏型）时不排 ticking clock |
| 心跳、医院、病痛、生死 | `heartbeat sound effect, heart monitor beeps` | 防止把生死题材做成医疗剧音效 | Style 用底鼓模仿心跳（heartbeat-like kick）时只排 heart monitor beeps |
| 酒、派对、夜店 | `glass clinking, crowd chatter, party noise` | 防止前奏、尾奏插碰杯和人声嘈杂 | 现场录音的串音（live-room bleed）是制作质感，不在这里排 |
| 婚礼、寺庙、教堂、祈福 | `church bells, wedding bells, temple bells` | 防止把仪式题材做成钟声音效 | Style 要了 bell keys、glockenspiel、tubular bells、bianzhong 这类钟类乐器时，只排具体的钟，不排 bells。宗教题材本身另按设计稿 N15 慎用 |
| 童年、校园、操场 | `school bell, playground noise, children laughing` | 防止插下课铃和孩子笑闹 | Style 要了 children's choir 时不排 children 一类 |
| 草原、森林、乡野、动物 | `birdsong, horse neighing, dog barking` | 防止插鸟叫、马嘶 | 马头琴模仿马嘶是演奏技法；写了 morin khuur 又排 horse neighing，可能连技法一起压低，二选一 |
| 风、雪、荒野 | `howling wind, wind sound effects` | 防止整首铺一层风声 | 氛围曲写了 wind in the trees 一类时不排 |
| 火、燃烧、篝火 | `fire crackling` | 防止把“火”做成噼啪声 | 只排这个具体的词，不排 crackle（vinyl crackle 是质感） |
| 争吵、分手、破碎 | `glass breaking, door slam` | 防止插摔门、碎玻璃 | — |
| 武侠、打斗、江湖 | `sword clashing, fight sound effects` | 防止国风武侠被做成打斗音效 | 战鼓、急促的琵琶轮指是乐器（`mandopop-guofeng.md`），不排 |
| 太空、科幻、机器人 | `sci-fi beeps, laser sounds, robot voice` | 防止插电子提示音和激光声 | 要 vocoder、robotic vocals 时不排 robot voice（exclude-catalog 把 vocoder 列在人声处理里，按需要选） |
| 新闻、广播、时代记录 | `news broadcast audio, radio static, announcer voice` | 防止插一段新闻播报录音 | 低保真故意要 radio static 当质感时不排它 |

## 没收的
| 内容 | 出处 | 为什么没收 |
|---|---|---|
| `[[ ]]` 包住的制作指令、全大写写法 | suno-super-prompt（据 E 笔记第 38 条） | 括号里的内容会被唱出来，全大写不稳定（`structure-tags.md`） |
| 最后一遍副歌改一行词 | 同上 | 和“副歌逐字相同”冲突；用户在设计稿 Q4 里定了保持逐字相同 |
| 现成的 no X 排除句（no fade out、no key change 等） | music-prompt `references/negatives.md` | Exclude 只写裸词；结尾、转调在 exclude-catalog 和 `form-catalog.md` 里处理，不属于题材的字面声音 |
| 一首里排 5 项以上 | 多处 | exclude-catalog 规则 1：2–4 项 |
| 排一整个大类（bells、drums、crackle） | — | 会连 Style 要的乐器和质感一起压低（exclude-catalog 规则 3：说具体的泄漏） |

## 来源
| 条目 | 上游与文件 | 许可 | 改了什么 |
|---|---|---|---|
| S24 排除题材的字面声音 | jasonmello/suno-super-prompt。据 E 笔记第 38 条转述，本稿没有读上游原文 | Apache-2.0 | 只取这一个思路；题材表、候选词、什么时候不排，全部自写 |
| 排除要指名一个可能出现的声音；只排明确的约束或已经听到的跑偏 | musegen/music-prompt-skill `references/negatives.md`；regiellis/suno-songwriter-agent-skill `references/genre-fusion.md` 最后一段 | MIT；MIT | 转述为第 1 节的规则 3、规则 5 |
| 规则 1–3 的依据、环境声的可靠性 | 本 skill：`exclude-catalog.md`、`structure-tags.md`、`style-vocab/` 里已有的环境声写法 | 本 skill | 只引用，不改 |
