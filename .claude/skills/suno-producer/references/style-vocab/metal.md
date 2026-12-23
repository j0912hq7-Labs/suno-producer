# 金属 Metal（heavy、thrash、metalcore、symphonic）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- heavy metal [1]
- thrash metal [2]
- metalcore / melodic metalcore [3]
- symphonic metal / orchestral metal / operatic metal [4]
- power metal / symphonic power metal [5]
- death metal / melodic death metal / Swedish death metal [6]
- black metal / atmospheric black metal [1]
- doom metal / sludge metal / stoner metal [1]
- progressive metal [1]
- nu-metal / groove metal [1]
- djent [7]
- deathcore / mathcore / electronicore [3]
- Bay Area thrash / Teutonic thrash / crossover thrash [2]
- speed metal, folk metal, industrial metal, post-metal, viking metal [6]
- symphonic gothic metal / opera metal [4]
- NWOBHM [8]
- blackgaze [9]
- glam metal / hair metal [7]
- metal (tested: mixed, 'Better with subgenre') [10]

INSTRUMENTS & ARRANGEMENT
- distorted electric guitars (multiple), double-kick drums [1]
- palm-muted chugging, harmonized leads [1]
- tremolo picking, blast beats, shredding guitars [2]
- galloping palm-muted rhythm, twin harmonized lead guitars [8]
- drop-C / drop-D tuning, seven- and eight-string guitar [3]
- open string chugs, half-time breakdown, crushing breakdown [3]
- full orchestra, symphonic strings, brass fanfares, orchestral choir [4]
- pipe organ, harpsichord, timpani, French horn [4]
- down-tuned guitars (Drop D, Drop A), high-gain distortion [7]
- 8-string guitar, polyrhythmic, syncopated (djent) [7]
- dual lead guitars, neoclassical guitar, keyboard layers [5]
- rapid double-kick drums, operatic or growled vocals [11]
- monolithic bass, feedback drones (doom) [11]
- downpicked riffs, sweep-picked, pick bass, church organ [8]
- scooped mids, wall of guitars [12]
- triggered kicks, tight low-end [1]

MOOD & ATMOSPHERE
- aggressive, intense, powerful, crushing, brutal, dark, epic [1]
- intense energy, controlled chaos, confrontational tone, raw power [2]
- emotional intensity, cathartic, circle pit energy [3]
- dramatic, majestic, grand, bombastic, gothic ambiance [4]
- triumphant, uplifting, heroic themes, fantasy metal [5]
- doom-laden, angst-filled, atmospheric, groovy [7]
- relentless, violent, breakneck speed, heavy as hell [12]
- ominous [13]
- dark atmosphere, technical [12]
- slow and heavy, despair (doom) [14]
- aggressive / dark / haunting / cinematic (tested reliable) [10]
- cinematic metal, epic atmosphere [5]
- dark aggression [13]
- sludgy, glacial (post-metal) [15]
- angst-driven, rap-to-scream (nu-metal) [16]

VOCALS
- clean / harsh / hybrid; operatic, raspy, melodic; growls, screams, shouts, pig squeals [1]
- death growls, guttural vocals, shrieked vocals, clean singing, high clean vocals [1]
- screaming verses clean chorus; clean and harsh vocals [12]
- strong male vocals, clean power vocals, harsh vocals [12]
- operatic female vocals, soprano, mezzo-soprano [4]
- beauty and the beast vocals (male growls with female clean vocals), dramatic baritone, choir vocals [4]
- clean high-register tenor with wide vibrato and operatic projection [5]
- dual vocals, hardcore shouts, gang vocals [3]
- barked, rasped screams, high black-metal shriek [8]
- aggressive shouted male vocals (thrash) [8]
- fried screams, guttural growls [7]
- growling (tested weak outside metal), operatic (tested mixed) [10]
- operatic female vocal, clean [8]

PRODUCTION & MIX
- high-gain amplifiers, tight low-end, triggered kicks; natural sounds preferred in traditional/doom [1]
- wall of sound, massive production, lo-fi raw, organic drums, tube amp [1]
- heavy distortion, raw punchy production [2]
- compressed guitars, triggered drums, modern metal production [3]
- polished production, wide stereo mix, cinematic production, orchestral layering [4]
- bright cutting guitar tone, tight triggered drums, clarity and separation [5]
- dry raw production (thrash); polished Gothenburg production (melodeath) [8]
- raw or modern, pick one; extreme styles come out too clean by default [12]
- clean digital production (djent), vintage distortion [7]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- thrash：clean ballad vocals, synth pads, choir
- doom：blast beats, fast tempo, rap
- 80 年代重金属：growls, breakdowns, trap hi-hats
- metalcore：acoustic guitar, lo-fi, spoken word

BPM (source notes)
Doom 40-80, heavy/traditional 100-140, thrash 150-220, death 140-280, black 120-200, power 140-180 (bitwize metal). Metalcore verses 100-180, breakdowns 60-90, blast sections 200+ (bitwize metalcore). Symphonic overall 100-160; symphonic power 140-180 (bitwize symphonic-metal). site U v6 examples: heavy 150, thrash 190, symphonic 140, melodeath 172, metalcore 165, power 168. awesome-suno-prompts: metal 140-220.

STRUCTURE（要点）
- 主歌—副歌加长器乐段、独奏和 breakdown；3–6 分钟，prog、doom 可以更长；100–140 BPM 时一段主歌 6–8 行。[bitwize]
- metalcore：breakdown 放中段或结尾，2–4 行能跟着喊的短句。[bitwize]
- symphonic：管弦前奏和尾声，中间留一段合唱；power 的末副歌再抬一层，升调只当强提示（F22）。[bitwize]
- thrash 一段主歌超过 10 行容易被赶着唱完。[bitwize]
```

来源（方括号编号对应上面每个词后的标记）：[1] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/metal/README.md；[2] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/thrash-metal/README.md；[3] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/metalcore/README.md；[4] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/symphonic-metal/README.md；[5] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/power-metal/README.md；[6] https://usesuno.pages.dev/guide/reference/metal-list；[7] https://sunoprompt.com/music-style-genre/metal-music-genre；[8] 第三方提示词站 U（未列网址）；[9] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/indie.md；[10] https://hookgenius.app/learn/suno-style-tags-guide/；[11] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/rock.md；[12] https://hookgenius.app/learn/suno-metal-prompts/；[13] https://roo.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026；[14] https://musci.io/blog/suno-prompts；[15] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/post-rock/README.md；[16] https://aivideosensei.com/prompts/suno-prompt-library

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Gritty male vocal, barked verses, sung chorus with gang shouts behind it. Thrash metal at 186 BPM, galloping. Palm-muted guitars lock with double kick, bass follows an octave below, and a short tremolo-picked solo sits after the second chorus. Furious and precise. Tight dry guitars left and right, snare in front.

Operatic female lead over a low growled second voice in the bridge only. Symphonic metal at 142 BPM. Down-tuned guitars chug under a string ostinato, timpani mark the section changes, and a choir enters in the final chorus. Tragic and stately. Big hall for the orchestra, dry close guitars.
```

使用要点：

- 只写 metal 会滑向通用重摇滚。先描述 riff（down-tuned、palm-muted、tremolo-picked），再说 heavy。
- 嘶吼类提示不稳定，可能只出喊唱。growling 在金属语境之外基本无效。
- 金属词不要搭配柔和情绪词。想更凶就删掉 melodic、atmospheric、ambient。
- 社区在 v6 时期的做法是首轮 v6-wild，再在 v6 上 Cover（v6.1 上没有对照）。本 skill 首轮仍用 v6.1，换 v6.1-wild 要用户在 brief 里同意。
