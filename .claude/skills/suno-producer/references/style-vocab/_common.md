# 通用词表（跨流派）

> anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）。要“燃”写 driving；要“大副歌”写清加了哪件乐器、换了什么音区。

**情绪（按明暗 × 能量；中文 brief 用语 → 英文）**：忧伤/感伤 → melancholic, wistful, sorrowful；释然 → serene, bittersweet；燃/热血 → triumphant, driving, pounding；暧昧 → seductive, hazy, sultry；孤独 → lonely, desolate, hollow；温暖 → warm, tender, heartfelt；压抑 → brooding, oppressive, tense；神秘 → mysterious, eerie, ominous；俏皮 → playful, cheeky, whimsical；庄严 → majestic, solemn, dignified；绝望 → desperate, anguished；希望 → hopeful, uplifting, luminous；愤怒 → defiant, furious, confrontational；平静 → peaceful, tranquil, floating；怀旧 → nostalgic, vintage, faded。[LAB 30 词][SP 情绪维度][CS 情绪梯度]

**能量 / 律动**：glacial, slow and sparse, laid-back, mid-tempo, swing feel, driving, building, relentless, frenetic, floating, syncopated；节拍型：four-on-the-floor pop beat, half-time 808 trap beat, laid-back boom bap groove, hybrid orchestral pulse, sidechain club beat, steady mid-tempo country groove, slow pocket groove, driving live drum beat, syncopated afrobeats groove, brushed swing groove, retro gated drum beat, drumless（LAB 站原文是 no drums；否定写法在 Style 框里不可靠，不要鼓时写 drumless 并把 drums 放进 Exclude）。[LAB][GEN]

**动态走向**：slow build, quiet opening that opens up in the final chorus, builds to powerful release in the final third, sudden contrast, quiet-to-explosive, strong-to-tender, constant intensity, gradual tension, crescendo, decrescendo。[LAB 弧线][SP 动态]

**制作质感**：dry and intimate, wide and spacious, punchy modern, lo-fi warm, cinematic epic, stripped raw, vintage analog, crystal clear, club ready, hall reverb, glitchy textural, sample-based, ostinato-driven；年代锚点：1984 LinnDrum and gated reverb, Juno-106 pads, 1994 boom bap, late-70s AOR, Sun Records warmth, 2008 lo-fi warmth, modern radio polish；空间：dead vocal booth, wooden church, stadium echo, live room, bedroom。[LAB][BW-tips #16/#50/#51]

**用途**：standalone song, TV underscore, YouTube background, emotional scene, action sequence, main title, podcast bumper, social media hook, commercial, sports highlight, news intro, documentary, chase, romantic scene, comedy sting, end credits, cold open, slow motion, montage, villain intro, hero moment, wedding, memorial, study BGM, meditation。[LAB][GEN]

**人声（通用四层）**：音域 soprano / mezzo-soprano / alto / contralto / tenor / baritone / bass；质感 breathy, smoky, gravelly, raspy, husky, airy, glassy, nasal, chesty, velvety, weathered, gritty, silky, throaty, boyish；唱法 belting, falsetto, melismatic, legato, staccato, spoken word, whispered, chanting, rapping, scatting, yodeling, humming, growling；处理 close-mic, dry, double-tracked, reverb-drenched, autotuned, vocoded, telephone filter, distorted；群体 layered harmonies, stacked harmonies, gang vocals, mixed group vocals, call-and-response, choir。[BW-voice][SP 演唱方式][LAB 声线]

## LOCAL 行的来源缩写

| 缩写 | 链接 |
|---|---|
| BW-* | https://github.com/bitwize-music-studio/claude-ai-music-skills （`reference/suno/genre-list.md`、`instrumental-tags.md`、`voice-tags.md`、`best-practices.md`、`skills/suno-engineer/genre-practices.md`、`reference/suno/100-expert-tips.md`） |
| LAB | https://sunopromptlab.com/ |
| GEN | https://suno-prompt-lab.vercel.app/ （及 `/suno-v5-prompt-generator/`、`/suno-prompt-examples/`） |
| SP | https://sunoprompt.com/zh |
| MED | https://travisnicholson.medium.com/complete-list-of-prompts-styles-for-suno-ai-music-2024-33ecee85f180 |
| CS | creator-skills 里的 suno-ai-mastery、suno-prompt-architect（标注为 v4.5+ 时代；没有核实到许可，只取单词） |

## 滑块起始区间（第二轮起才用；首轮 50 / 50，切换曲模板的 Style Influence 首轮 65）
官方只定义了 Weirdness 的 50% 是正常预期、Style Influence 从 Loose 到 Strong。下面的区间是上游 bitwize 的起点建议，不是官方数值；社区里精确提示词常配 Style Influence 65–85、Weirdness 20–40。

| 流派 | Weirdness | Style Influence |
|---|---|---|
| 商业流行 | 10–30 | 60–80 |
| 嘻哈 | 20–40 | 50–70 |
| 摇滚、朋克 | 20–45 | 55–75 |
| 民谣、原声 | 10–30 | 60–80 |
| 电子 | 30–55 | 45–65 |
| K-pop | 20–40 | 65–85 |
| 影视配乐 | 15–40 | 55–75 |
| 爵士 | 40–65 | 40–60 |
| 氛围、实验 | 55–85 | 25–50 |
| 金属 | 10–30 | 65–85 |

## 提示词问题还是滑块问题
| 症状 | 先动哪里 |
|---|---|
| 流派、乐器、情绪、速度错 | 改 Style，滑块救不了内容 |
| 太安全、像流派平均值 | Weirdness 加 10，或 Style Influence 减 10，二选一；仍不行，向用户提出换 v6.1-wild |
| 偏离流派、无视标签 | Style Influence 加 15；还不行就把流派词写具体 |
| 混乱、不连贯 | Weirdness 减 15 |
| 僵硬、呆板 | Style Influence 减 10，或精简 Style |
| 发音或歌词错 | 改歌词框的拼写，或 Replace Section |
| Cover 不像原曲 | 先确认 Variety Off 和 Max Mode On，再升 Audio Influence |
| 两条 clip 的差别比改动的效果还大 | Variety 不是 Off |

来源：https://help.suno.com/en/articles/6141377 ；https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/main/reference/suno/creative-sliders.md
