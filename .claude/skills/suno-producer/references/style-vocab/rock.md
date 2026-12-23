# 摇滚 Rock（classic、alt、indie、hard、punk、post-rock）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- classic rock [1]
- hard rock [1]
- alternative rock [2]
- indie rock (tested, reliable) [3]
- punk rock [4]
- post-punk (tested, reliable) [3]
- post-rock [5]
- grunge (tested, reliable) [3]
- garage rock [1]
- pop-punk / skate punk / hardcore punk [4]
- arena rock / AOR / melodic rock [6]
- shoegaze [7]
- psychedelic rock / progressive rock [1]
- Southern rock / glam rock / surf rock [1]
- math rock / emo / stoner rock / space rock [7]
- post-punk revival [8]
- Soft Rock, Rockabilly, Rock and Roll (official genre-library names) [9]
- heartland rock [10]
- blues rock [11]
- MORE (other public word lists): Midwest emo, Britpop, stoner rock；金属：heavy metal, thrash metal, metalcore, doom metal, symphonic metal, nu metal [BW-genre][LAB]

INSTRUMENTS & ARRANGEMENT
- distorted guitar, power chords, guitar riff, guitar solo [1]
- dual guitars, slide guitar, drum fill [1]
- fuzzy / crunchy / jangly / angular guitars [1]
- Hammond organ [12]
- warm Les Paul tones [12]
- clean Rickenbacker-style guitar tone [13]
- palm-muted power chords, double-tracked guitars [13]
- heavy drop-D tuning [13]
- gated snare, big reverb drums (arena) [6]
- "whoa-oh" backing vocals, gang vocals [14]
- feedback textures, chorus/delay/distortion pedals [7]
- clean delay guitars, tom-driven drums (post-rock) [15]
- tremolo picking, clean guitar arpeggios, bowed guitar, string quartet (post-rock) [5]
- downstroke guitar, snare backbeat, crash cymbals (punk) [4]
- driving bass, fuzz bass [7]
- wah pedal, chorus and flanger (grunge) [16]
- room mic drums [17]
- jangly chorus-soaked electric guitars, buzzsaw downstroke guitars, dual harmonised lead guitars [11]
- MORE (other public word lists): palm-muted guitars, clean guitar in verses / distorted chorus, driving drums, live drums with room ambience, octave guitars, guitar feedback, melodic bass, distorted bass, gang vocal accents, double bass drumming, galloping riffs, quiet-loud dynamics, anthem chorus, solo bridge [BW-inst][BW-prac][GEN][MED]

MOOD & ATMOSPHERE
- aggressive, defiant, introspective, melancholic [1]
- raw energy, trippy, spacey, dark, moody, atmospheric [1]
- epic, theatrical, loud, heavy, primal [1]
- angst-driven, brooding, cathartic release, tension and release [7]
- detached cool, ironic [7]
- triumphant, uplifting, fist-pumping, larger-than-life [6]
- explosive, relentless, rebellious, anti-establishment [4]
- urgent [2]
- cinematic, transcendent, glacial (post-rock) [5]
- youthful energy, suburban angst, summer anthem [14]
- tense and angular, cold (post-punk) [8]
- alienation, disillusionment (grunge) [16]
- patient, wide, cathartic peak (post-rock) [15]
- aggressive / dark / haunting (all tested reliable) [3]
- MORE (other public word lists): raw, youthful, angsty, swaggering, gritty, cathartic, driving, bluesy [LAB][MED]

VOCALS
- raspy male vocals ('raspy vocals' tested reliable) [3]
- shouted vocals, sneering, snarling, gang vocals [4]
- raspy belted male vocals [11]
- snotty bratty punk delivery [11]
- detached deadpan baritone [11]
- smoky bluesy female vocals [11]
- whispered verses building to screaming chorus [13]
- high-register belted stadium vocals, crowd-chant chorus [13]
- monotone / detached vocal delivery (post-punk) [18]
- bluesy male vocals [12]
- belted, vibrato-heavy, multi-tracked (arena) [6]
- anguished, raw, mumbled, full-throated screams (grunge) [16]
- nasal punk vocals, clean punk singing, whoa-oh backing vocals [14]
- buried vocals (shoegaze) [18]
- gritty male vocals [2]
- MORE (other public word lists): gritty male vocal, raspy baritone, powerful belting, snotty punk vocal, shouted, screamed vocals, high tenor, gravelly, raw chest voice, emotional with quiet-loud dynamics, harmonized backing vocals, British indie vocal, theatrical rock vocal, growling [BW-voice][BW-prac][MED]

PRODUCTION & MIX
- guitar amp distortion, room ambiance, multiple guitar tracks [1]
- lo-fi, wall of sound, heavy spring reverb [1]
- tube distortion, vintage analog distortion [13]
- 70s analog tape warmth [12]
- garage recording aesthetic / raw 4-track production [19]
- DIY production, lo-fi aesthetic [7]
- wide stereo, modern production [2]
- reverb-drenched (tested reliable); stadium reverb (tested mixed) [3]
- dry punchy drum kit, tight distorted bass (punk) [20]
- polished, reverb-heavy drums and vocals, gated snare, wide stereo imaging (arena) [6]
- MORE (other public word lists): live room natural production, wall of sound in the chorus, punchy mix, raw garage production, 90s mid-heavy grunge mix, modern rock polish, analog glue compression [BW-prac][GEN]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 70 年代摇滚：drum machine, synth pads, rap
- grunge：auto-tune, choir, strings
- pop-punk：slow tempo, synth bass, growls
- 器乐 post-rock：vocals, spoken word, drum machine

BPM (source notes)
Power ballads 60-80, mid-tempo 90-120, driving 120-140, punk/fast 160-200+; '120 BPM is the sweet spot' (bitwize rock). Stadium 130-150, grunge 90-130, classic 110-140, punk 160-200, indie 120-145 (awesome-suno-prompts rock.md). Post-rock 60-100 (bitwize post-rock). Pop-punk 150-180, hardcore 180-220+, post-punk 100-140 (bitwize punk). site U: classic 96-132, indie/alt 102-140, punk 150-190.

STRUCTURE（要点）
- 主歌—副歌加桥段，独奏和器乐间奏，轻主歌对重副歌；3–5 分钟。[bitwize]
- grunge 走轻—重—轻，段间留反馈噪声。[awesome-suno-prompts]
- punk 1:30–3:00，常常没有桥段；post-rock 是一条长弧线，从很轻推到全开。[bitwize]
- 主歌容易变空：给每件乐器写它在这一段干什么（riff、长音、闷音、走线），独奏位置写 `[Guitar Solo]`。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/rock/README.md；[2] https://hookgenius.app/suno-cheat-sheet/；[3] https://hookgenius.app/learn/suno-style-tags-guide/；[4] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/punk/README.md；[5] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/post-rock/README.md；[6] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/arena-rock/README.md；[7] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/alternative/README.md；[8] https://aivideosensei.com/prompts/suno-prompt-library；[9] https://suno.com/music-library/genres；[10] 第三方提示词站 U（未列网址）；[11] 第三方提示词站 U（未列网址）；[12] https://hookgenius.app/suno-prompts/；[13] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/rock.md；[14] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/pop-punk/README.md；[15] https://usesuno.pages.dev/guide/genre/rock-metal/post-rock；[16] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/grunge/README.md；[17] https://blakecrosley.com/guides/suno；[18] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/indie.md；[19] https://roo.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026；[20] https://usesuno.pages.dev/guide/reference/punk-list

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Raspy male vocal, low and tired in the verses, shouted at the end of the chorus. Alternative rock at 132 BPM, pushing forward. A clean chorus guitar holds the verse, two distorted guitars split left and right in the chorus, and the bass keeps the same riff underneath. Restless, then blunt. Real drums in a small room, little reverb.

Snotty young male lead with gang shouts on the title. Punk rock at 172 BPM, straight and fast. Downstroked guitar, a bass that never stops, and a snare on every backbeat. Fed up and laughing about it. Raw four-track sound, everything close.
```

使用要点：

- 只写 rock 得到中速通用摇滚。摇滚词与电子词混用会两头不靠。
- v6 上最常见的抱怨是前奏很强、主歌变空。重型风格的人声容易漂向通用音色，社区在 v6 时期建议首轮用 v6-wild。本 skill 首轮仍用 v6.1，换 v6.1-wild 要用户在 brief 里同意。
- 独奏只是草图，写短。用 [Guitar Solo]，不用 [Solo]。
- grunge 这类粗粝风格不要同时写 polished pop production。
