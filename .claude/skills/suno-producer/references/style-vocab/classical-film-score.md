# 古典与影视配乐 Classical & Film Score（orchestral、trailer、hybrid、neoclassical、chamber、choral、game 与 anime OST）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- epic orchestral, full symphony [1]
- trailer music, massive impacts, building tension [1]
- cinematic electronic, hybrid orchestra [1]
- hybrid orchestral score, 2010s (orchestra and synth trailer cue) [2]
- orchestral film score, symphonic, sweeping [2]
- ambient cinematic score (drones, felt piano, no percussion) [2]  {negation: say it positively, put the unwanted thing in Exclude}
- dark cinematic (dissonant strings, deep low brass) [3]
- heroic fanfare / emotional underscore / action cinematic / sci-fi cinematic [3]
- classical crossover (piano, strings, modern production) [3]
- fantasy orchestral, Celtic-influenced strings [3]
- baroque / romantic orchestral / contemporary classical (era anchors with BPM) [4]
- period drama score, harpsichord, baroque strings [4]
- string quartet, classical era / chamber orchestra / solo piano, romantic era (name one period only) [5]
- neo-classical / modern chamber music / post-minimalism / opera chorus [6]
- thriller underscore / documentary underscore / logo sting [7]
- anime score (emotional piano, rock elements, dramatic violin runs) [8]
- Anime OST, orchestral strings, dramatic cinematic build [3]
- boss battle, epic orchestral, game soundtrack / RPG exploration / victory theme [9]
- chiptune, 8-bit, retro game music / 8-bit Chiptune, NES sound chip [10]
- SNES RPG style, 16-bit synths, overworld theme, classic RPG game music [4]
- MORE (other public word lists): orchestral, cinematic orchestral, epic trailer, hybrid orchestral, neoclassical piano, chamber music, impressionist, minimalist, film score, underscore, main title theme, game OST, anime soundtrack, spaghetti western, choral, gregorian chant [BW-genre][LAB]

INSTRUMENTS & ARRANGEMENT
- sweeping strings / powerful brass / brass hits / brass fanfare [1]
- staccato strings, thundering percussion, brass stabs [8]
- low string ostinato / high-register violins / string section [7]
- tense string tremolos / pulsing synth bass ostinato [3]
- pizzicato strings, marimba, clarinet and flute (light underscore) [7]
- solo cello / solo violin / solo harpsichord [5]
- french horns / low brass / trombone glides [7]
- taiko drums, timpani, brass stabs (climax) [2]
- sub booms / cymbal swells / tom percussion [7]
- harp, celesta (fantasy map theme) [7]
- felt piano, granular synth, drones, soft strings [2]
- analog synth, pulsing bass, electronic percussion (hybrid) [2]
- woodwinds / strings and woodwinds, long sustained phrases [5]
- wordless choir pads [7]
- square wave lead, triangle wave bass, noise channel drums [10]
- ostinato strings, heavy brass, ticking clock rhythm [8]
- celesta, pizzicato strings, choir (whimsical/gothic) [8]
- MORE (other public word lists): swelling strings, string ostinato, French horn, violin solo, huge percussion, choir swells, low choir, piano motif, harpsichord, pipe organ, synth pulses, distorted pulses, quiet tension intro rising to a massive climax [BW-inst][GEN][LAB][本机]

MOOD & ATMOSPHERE
- heroic [1]
- blockbuster / climactic / monumental [1]
- menacing / futuristic / brooding [2]
- tense anxious atmosphere [3]
- triumphant [11]
- solemn / reverent [11]
- noble, determined [7]
- bittersweet [7]
- dread / isolation / awe [7]
- majestic / emotional / dramatic [12]
- melancholic / meditative / formal / reflective [5]
- mystical wondrous mood [3]
- pastoral / ominous / serene / virtuosic [6]
- whimsical, gothic, dark fantasy [8]
- urgent, high stakes / curious, wandering / nostalgic (game) [9]
- introspective melancholic (underscore) [3]
- MORE (other public word lists): epic, tense, mournful, heartfelt, ethereal, mysterious, suspenseful, grand [LAB][GEN]

VOCALS
- instrumental, no vocals (state in Style; vocal words in Exclude) [2]
- wordless choir pads / choir ahs join for the last theme [7]
- massed choir [11]
- cathedral choir, distant voices [11]
- low male choir [11]
- children's choir [11]
- epic choir, latin chanting [1]
- one far-off soprano, no words / solo soprano / low male chants [7]
- ethereal female vocalise [3]
- classical soprano / classical tenor / classical baritone / classical countertenor / Gregorian chant [6]
- choir chants (boss battle) [13]
- Japanese female vocal (anime OST) [3]
- dramatic choir (boss battle) [10]
- MORE (other public word lists): choir texture, operatic soprano, wordless female vocal, ethereal vocalise, boy soprano, haunting solo voice, choral harmonies, whispered spoken word, epic chant [LAB][BW-voice][GEN]

PRODUCTION & MIX
- cinematic mix, sidechain pump, polished professional master, wide dimensional stereo [2]  {judgement word: leave it out}
- concert hall acoustics, wide stereo [2]
- wide film-score mix, deep low end, long reverb tail [7]
- close room mic / dry close recording / warm room reverb / hall reverb [5]
- massive reverb [1]
- sound design hits / trailer hits / braaam / wall of sound [8]
- starts near silence, ends tutti / building crescendo [12]
- loopable (consistent energy, ends where it began) [10]
- rubato phrasing, dynamic build-up [5]
- MORE (other public word lists): hall reverb production, wide spacious reverb, cinematic epic production, dry punchy production（underscore）, wide dramatic mix, concert hall, film-quality mix, builds to powerful release in the final third [LAB][GEN]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 纯器乐：vocals, choir（要无词合唱时改成 sung lyrics）
- 怕混进流行鼓组和电吉他：drum kit, electric guitar, synth bass
- 暗色配乐不想突然明亮收尾：ukulele, handclaps, whistling

BPM (source notes)
Trailers 90–110 (hybrid 110, pure orchestral 90); game loops 128–140 'sound like games' (sunomarket). Emotional cues 60–90, slow builds 90–110, action 130–160, meters 6/8 7/8 5/4 (lyromusic cinematic). Baroque 90–120, Classical 100–130, Romantic 60–100 slow / 120+ dramatic (lyromusic classical). Chiptune 140, anime OST 102, score-style solo piano 72 (hookgenius 200 lines).

STRUCTURE（要点）
- 三段弧线：小编制起头（一件乐器给动机）→ 固定音型和打击乐层层加上、中途突然停一下 → 全编制高潮，最后一击留长尾音。
- 纯器乐：歌词框留空，段落走向写进情绪句；结构不对时再把标签当单变量试。
- 游戏循环曲要全程能量一致、首尾接得上；拍号可以写 6/8、7/8、5/4。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://hookgenius.app/learn/suno-epic-cinematic-prompts/；[2] https://sunomarket.com/blog/suno-cinematic-prompt；[3] https://hookgenius.app/suno-prompts/；[4] https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026；[5] https://lyromusic.com/prompts/classical-music；[6] https://sunoprompt.com/music-style-genre/classical-music-genre；[7] https://lyromusic.com/prompts/cinematic；[8] https://sunoprompt.com/music-style-genre/soundtrack-music-genre；[9] https://hookgenius.app/learn/suno-gaming-music-prompts/；[10] https://sunoprompt.com/music-style-genre/gaming-music-genre；[11] https://lyromusic.com/prompts/choir；[12] https://www.mixmasterai.co/suno-prompts/classical；[13] https://suno.bi/prompts/suno

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Instrumental only. Hybrid orchestral trailer cue at 100 BPM in D minor. A lone cello states a four-note motif, low strings pick it up as a tight ostinato, and taiko with low brass push underneath from the middle on. Starts almost silent, stops dead once, then the full orchestra answers with the same motif. Concert hall depth, dry low drums, long final tail.

Instrumental only. Neoclassical chamber piece at 72 BPM. Felt piano plays a rocking left-hand figure, a string quartet enters one player at a time, and a clarinet carries the second theme. Tender and slightly restless, opening up once near the end. Close microphones, small wooden room.
```

使用要点：

- 只堆 epic、powerful、cinematic、huge 没有具体信息。写编制、动机乐器和三段式弧线。
- 不写 instrumental, no vocals 会被加上歌手。人声类词放进 Exclude。想要无词合唱时排除 sung lyrics，不要排除 vocals。
- 全程满强度会毁掉高潮。主导动机很难跨全曲保持。
- 只写一个年代（baroque 或 romantic）。不写作曲家、指挥、乐团名。
