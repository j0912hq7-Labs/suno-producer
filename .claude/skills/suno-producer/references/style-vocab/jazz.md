# 爵士 Jazz（swing、bebop、smooth、jazz-hop）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- bebop / hard bop / post-bop / modal jazz [1]
- big band swing / swing jazz / 1940s swing / vocal swing standard [2]
- smooth jazz / contemporary smooth jazz / quiet storm smooth jazz [2]
- cool jazz / West Coast jazz / chamber jazz [3]
- jazz rap / jazzy hip-hop / boom-bap jazz / Neo-soul jazz [4]
- lo-fi jazzhop / jazz boom bap / jazztronica / nu jazz [5]
- Jazzhop / Lo-fi Jazz / Dark Jazz / Doom Jazz / Film Noir [6]
- jazz fusion / funk-jazz fusion / Latin jazz / jazz-house [1]
- gypsy jazz (manouche) / hot jazz / electro swing / jump blues [7]
- lounge jazz / cocktail jazz piano trio / speakeasy lounge jazz / late-night jazz ballad [2]
- vocal jazz / contemporary vocal jazz / spiritual jazz / straight-ahead jazz [5]
- ambient jazz (ECM aesthetic), modern big band [1]
- era tags: '50s Swing', '40s Bebop', '80s Smooth Jazz', '2000s Nu Jazz' (artist names rejected) [8]
- HookGenius quick lines: bebop 220, modal 78, smooth 96, fusion 130, swing big band 140, cool 100, gypsy 150, vocal jazz 92, nu-jazz 100, jazz blues 94 [9]
- Bebop, Big Band, Cool Jazz, Jazz Fusion, Smooth Jazz (2024 wiki list) [10]
- MORE (other public word lists): jazz, jazz-hop, cafe jazz；lo-fi: lo-fi hip hop, chillhop, jazzy lo-fi [BW-genre][LAB][GEN]

INSTRUMENTS & ARRANGEMENT
- walking upright bass / walking bass [11]
- brushed drums / brushes / ride cymbal swing [1]
- piano comping / sparse piano / Rhodes electric piano [11]
- tenor/alto/soprano saxophone / silky saxophone lead [1]
- muted trumpet / harmon mute / plunger mute / flugelhorn [7]
- full horn section, stacked saxes, brass stabs, clarinet lead (big band) [2]
- vibraphone, stride piano, banjo (lounge / hot jazz) [2]
- Hammond organ, montuno piano, clave, Latin percussion (hard bop / Latin jazz) [1]
- 'la pompe' rhythm guitar, acoustic guitar lead, violin, no drums (gypsy jazz) [1]  {negation: say it positively, put the unwanted thing in Exclude}
- electric bass slap, distorted guitar, synth lead, clavinet (fusion) [2]
- fretless bass, synth pads, clean guitar with chorus (smooth jazz) [12]
- jazz samples, Blue Note samples, vinyl crackle, jazz drumming (jazz rap) [4]
- piano trio / quartet / big band ensemble shapes [5]
- walking bass, jazz piano, brushed drums, saxophone, trumpet, upright bass, jazz guitar, vibraphone (bitwize instrument set) [13]
- Suno's swing page: walking bass, ride cymbal with space between phrases, hi-hat on two and four (paraphrased) [14]
- MORE (other public word lists): ride cymbal, tenor saxophone, warm saxophone fills, horn section, head – solos – head out, trading fours；lo-fi: dusty keys, mellow Rhodes, muted guitar, soft kick and snare, rain ambience [BW-inst][GEN][CS]

MOOD & ATMOSPHERE
- smoky [8]
- late-night lounge / evening lounge vibe [1]
- sophisticated / sophisticated but accessible [1]
- Noir, Film Noir, Blue Note, Coffee Shop, Mellow [6]
- intense, virtuosic, energetic, restless (bebop) [8]
- cool understated sophistication, contemplative, introspective (modal / cool) [1]
- relaxed, warm, romantic, candlelit (smooth jazz) [12]
- celebratory, swinging, lush, dynamic (big band) [15]
- feel-good, danceable (upbeat smooth jazz) [1]
- intimate, hushed, 1950s Blue Note-era aesthetic [16]
- urbane, airy, spacious, nocturnal (cool jazz) [3]
- 1940s vintage warmth, cool and contemplative [11]
- mellow groove, cerebral, chill (jazz rap) [4]
- nocturnal metropolitan, cinematic, cool and composed (nu jazz) [17]
- relaxed swing, laid-back (v6 jazz lounge rewrite) [18]
- MORE (other public word lists): late night, cool, playful, nostalgic, cozy, rainy afternoon, unhurried, dusty [LAB][GEN]

VOCALS
- scat singing / scatting [19]
- crooner vocals / warm crooner male vocal / jazz crooner [11]
- smoky female lead vocal [2]
- 'smoky, intimate, behind-the-beat delivery' [2]
- vocalese / instrumental-like phrasing / complex rhythms (bebop vocals) [1]
- sophisticated phrasing, interpretive freedom (standards); smooth crooning (jazz-soul) [1]
- restrained vocal phrasing [5]
- jazz phrasing / articulation, jazz vocalist female [11]
- torch vocal, duet, spoken word (WaveCanvas prompt cards) [8]
- quiet close male vocal, legato (v6 bossa / jazz) [2]
- conversational flow, laid-back delivery, smooth rap, poetic delivery (jazz rap) [4]
- whispery, understated, vibrato used sparingly (cool jazz) [3]
- 2024 年的一份社区 wiki 说：二十到五十年代的爵士配女声效果较好，但人声有时发机械（可能过时） [20]
- MORE (other public word lists): crooner, warm baritone, smoky female alto, scat vocals, soft female vocal, vocal jazz phrasing behind the beat, breathy and intimate, torch song delivery, spoken-word intro, wordless humming, no vocals, subtle vocal samples [BW-voice][LAB][CS]

PRODUCTION & MIX
- swing feel / swung rhythm / 'fast swing' / 'relaxed swing' (without a swing word you get straight eighths) [8]
- natural room sound, live ensemble recording, vintage mic techniques (bebop / big band) [1]
- polished radio production, compressed, pristine clarity (smooth jazz) [1]
- swing, hip-hop-influenced drums (neo-soul jazz / jazz-hop) [1]
- head-solos-head, trading fours, [Head], [Sax Solo], [Piano Solo], [Trumpet Solo], [Head Out] [2]
- bebop 掉成中速 swing 时：在鼓那一句开头把 240 BPM 再写一遍 [2]
- extended chords, jazz voicings, complex time signatures, rhythmic pocket [11]
- avoid stacking 'precise, tight, quantized, pristine' — pushes toward sterile sound [2]  {negation: say it positively, put the unwanted thing in Exclude}
- warm analog tape, vinyl crackle, 'Vinyl crackle, Looped samples' (jazzhop) [6]
- MORE (other public word lists): intimate cafe mix, live room, vintage analog warmth, dry and close, low-distraction background；lo-fi: warm analog production, dusty vinyl texture, compressed nostalgic bedroom feel [GEN][LAB][CS]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 器乐小编制：vocals, synths, electric guitar
- bossa 或耳语人声：belting, rap, heavy drums
- 要 bebop 的冲劲：smooth jazz, drum machine, strings
- gypsy jazz 本来就没有鼓：drum kit, drum machine（改自 awesome-suno-prompts，CC0）

BPM (source notes)
Smooth jazz 80–110; bebop 180–260 (set explicitly high, e.g. 240); big band swing 130–160; fusion 100–180; contemporary 70–120 (https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/jazz-blues.md). site U tested values: smooth 76–100, bebop 168–240, hard bop 152, cool 120, big band 168, gypsy 200, vocal swing 132, lounge 88–100, late-night ballad 64 rubato, nu jazz 90 (第三方提示词站 U（未列网址）). Jazz rap 80–100 (https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/jazz-rap/README.md). 'Add tempo as a range or feel, not a promise' (https://usesuno.pages.dev/guide/reference/jazz-list).

STRUCTURE（要点）
- 主题—独奏—主题：`[Head]` → `[Piano Solo]` → `[Bass Solo]` → `[Trading Fours]` → `[Head Out]`。[bitwize]
- 独奏别叠太多，一首里一到两段；标签写清是哪件乐器。
- smooth jazz：主题—独奏—主题，3–5 分钟，多用淡出。[bitwize]
```

来源（方括号编号对应上面每个词后的标记）：[1] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/jazz-blues.md；[2] 第三方提示词站 U（未列网址）；[3] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/cool-jazz/README.md；[4] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/jazz-rap/README.md；[5] https://usesuno.pages.dev/guide/reference/jazz-list；[6] https://sunoprompt.com/music-style-genre/jazz-music-genre；[7] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/swing/README.md；[8] https://wavecanvas.io/suno-prompts/jazz；[9] https://hookgenius.app/suno-prompts/；[10] https://sunoaiwiki.com/resources/2024-05-03-list-of-music-genres-and-styles/；[11] https://hookgenius.app/learn/suno-jazz-prompts/；[12] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/smooth-jazz/README.md；[13] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/instrumental-tags.md；[14] https://suno.com/music-library/genres/swing；[15] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/big-band/README.md；[16] https://james-palm.medium.com/suno-ai-exact-prompts-genre-guide-a2ddaaf20f30；[17] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/nu-jazz/README.md；[18] https://roo.beehiiv.com/p/best-suno-prompts-v6；[19] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/voice-tags.md；[20] https://sunoaiwiki.com/tips/2024-06-09-suno-subgenre-performance/

示例提示词（没写来源的是本项目自写，按五句写；标了来源的取自 CC0 仓库）：

```text
Smooth jazz, silky saxophone lead, Rhodes electric piano, soft brushed drums, walking bass line, evening lounge vibe, radio-friendly production, sophisticated but accessible, BPM: 95, Key: Eb Major
  source: https://github.com/naqashmunir21/awesome-suno-prompts （CC0）

Bebop jazz, blazing fast tempo, complex chord changes, virtuosic improvisation, walking bass at breakneck speed, ride cymbal swing, sophisticated harmonic movement, BPM: 240, Key: Bb Major
  source: https://github.com/naqashmunir21/awesome-suno-prompts （CC0）

Low smoky female vocal, slightly behind the beat, half-sung at the ends of lines. Slow swing at 84 BPM for a trio. Brushes stir on the snare, upright bass walks from the second verse, and a muted trumpet answers once between phrases. Late, amused, unhurried. Small club, close and warm, audience silent.
```

使用要点：

- 只写 jazz 默认成 smooth jazz。Suno 默认直拍，不写 swing 或 swung groove 节奏会发僵。
- 写明编制（trio、quartet、big band）。bebop 要把速度明确写高。
- 独奏只是作曲草图。歌词行要短，多用开口元音。
- 速度写成区间或感觉，不要当作保证。
