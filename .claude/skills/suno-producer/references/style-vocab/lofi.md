# Lo-fi 与 chillhop

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- lo-fi hip-hop / lofi / lo-fi beats [1]
- chillhop [2]
- study beats / lofi study beats / study music [3]
- jazzhop / lo-fi jazzhop / vinyl jazzhop [4]
- ambient lofi / lo-fi ambient / meditation lofi ambient bed [4]
- downtempo / downtempo chill / sophisticated chill [2]
- lo-fi jazz / lo-fi pop / lo-fi house / lo-fi indie / vaporwave (quick lines) [5]
- lo-fi instrumental / lofi beat [4]
- bedroom recording / bedroom production / home recording aesthetic [1]
- chill phonk (lo-fi hip hop drums, jazz samples, 90 BPM) / lo-fi trap [6]
- cinematic lo-fi hip-hop / cozy study music [7]
- Lo-fi Hip Hop, Chillwave, Trip Hop, Vaporwave, Downtempo (bitwize genre list) [8]
- Lo-fi Jazz, Chillhop, Jazzhop, Study beats (sunoprompt keyword set) [9]
- Hindi lo-fi slowed (v6 rewrite: soft piano, flute, boom-bap drums, heavy reverb) [10]
- Suno's lo-fi page: late snare, muted jazz chords, a loop that barely changes (paraphrased) [11]
- 2024 年的一份社区 wiki 说：lofi 的 soul、R&B、chill hop 分支做得较好（可能过时） [12]

INSTRUMENTS & ARRANGEMENT
- dusty Rhodes chords / jazzy Rhodes piano / warm Rhodes chord progressions [7]
- vinyl crackle [2]
- tape hiss / tape warble / wow and flutter [1]
- dusty keys / mellow electric piano / simple piano motif / distant piano [4]
- brushed drums / soft swung drums / jazzy brushed drum kit [7]
- upright bass / warm bass / rounded sub bass / muted bass [4]
- soft felt piano, sparse muted-trumpet replies [10]
- soft pads / warm pads / floating pads [2]
- subtle rain ambience / rain sounds / room tone / vinyl noise [1]
- MPC drums, SP-404 style, sidestick, soft snare, boom-bap drums [1]
- jazz samples, soul samples, chopped samples, pitched-down samples [1]
- detuned jazz piano, sidechained bass, boom-bap drum pattern [13]
- Flute, Guitar, Muted bass, Jazzy drums [7]
- clean guitar, fingerpicked guitar, vintage synth pad, string sample [1]
- jazzy samples, smooth drums, gentle beats, muted drums [2]

MOOD & ATMOSPHERE
- late night study vibe [2]
- warm and relaxed / laid-back groove / coffee shop vibe [2]
- nostalgic / melancholic / bittersweet / wistful [1]
- cozy / rainy day vibe [7]
- calm, dreamy, mellow, peaceful, minimal [4]
- low-distraction / non-distracting / voiceover-friendly [4]
- hazy, intimate, memory-like, sepia-toned [1]
- meditative, ethereal, spacious, soft glow, 3am mood [2]
- late, loose swing, quiet close mix, muffled like next-door music [10]
- rainy dorm atmosphere [13]
- contemplative, steady, restrained dynamics [3]
- chill and nostalgic [14]
- dusty and reflective [15]
- head-nodding (chillhop groove) [2]
- relaxing, calming, gentle, soft, focus music [1]

VOCALS
- instrumental (append as a tag) / 'Instrumental, no vocals.' [2]
- 'instrumental' in Style + 'vocals, singing' in Exclude Styles [16]
- instrumental only / no vocal [4]
- instrumental only [3]
- soft instrumental hum, no lead vocal [15]  {negation: say it positively, put the unwanted thing in Exclude}
- half-sung male vocal (Hindi lo-fi v6 rewrite) [10]
- mellow, reflective rap vocals (lo-fi hip hop example) [17]
- relaxed vocal delivery, laid-back flow (slow melodic rap, 84 BPM) [18]
- intimate whispered vocals, vulnerable delivery (bedroom/lo-fi R&B) [19]
- Whispered, Dreamy, Chilled, Breathy exhale (voice texture tags) [20]
- vocal chops / chopped vocal loops (if any vocal texture is wanted) [1]
- 单一来源、未验证：v5.5 里 instrumental 没写在最后，容易冒出人声 [2]

PRODUCTION & MIX
- dusty samples / dusty vinyl sample texture [7]
- tape warmth / tape saturation / analog warmth / analog hiss [2]
- low-pass filtered, muffled, rolled-off highs, soft clipping, bit-crushed [1]
- off-grid, drunken swing, loose timing, humanized [1]
- loop-friendly structure / slow evolving loop / subtle variation / soft outro [4]
- 'no slow intro, hook starts immediately' (short-form edits) [7]  {negation: say it positively, put the unwanted thing in Exclude}
- gentle compression, warm mastering, sidechain compression [1]
- avoid 'crisp', 'clear', 'polished', 'modern' (push toward clean sound) [2]
- Suno lo-fi output typically -12 to -11 LUFS pre-master (plugin note) [21]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 学习、睡眠用：vocals, lead synth, crash cymbals
- 怕太亮太硬：bright synths, hard snare, risers
- 不要鼓的氛围版：drums, percussion, sidechain pump

BPM (source notes)
65–90 overall; 'around 75 BPM' typical; mixmasterai 65–85 (70–80 sweet spot; below 65 too slow, above 85 no longer lo-fi); suno-prompt-lab examples 62–78; HookGenius quick lines: chillhop 72, ambient 60, study beats 75, lo-fi jazz 84, lo-fi house 110, vaporwave 70 (https://hookgenius.app/learn/suno-lofi-prompts/ ; https://www.mixmasterai.co/suno-prompts/lo-fi-hip-hop ; https://suno-prompt-lab.vercel.app/suno-prompt-examples-for-lofi/ ; https://hookgenius.app/suno-prompts/).

STRUCTURE（要点）
- 循环结构：一段能接回自己的前奏，A 段、B 段各换一件乐器，全程一个律动，不写 drop。
- 变化靠抽掉一层：B 段抽鼓，结尾留唱片噪声和一个和弦。
- 纯器乐时歌词框留空；要控制进出，写进情绪句。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/lo-fi/README.md；[2] https://hookgenius.app/learn/suno-lofi-prompts/；[3] https://usesuno.pages.dev/guide/reference/study-focus-list；[4] https://suno-prompt-lab.vercel.app/suno-prompt-examples-for-lofi/；[5] https://hookgenius.app/suno-prompts/；[6] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/phonk.md；[7] https://www.mixmasterai.co/suno-prompts/lo-fi-hip-hop；[8] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/genre-list.md；[9] https://sunoprompt.com/music-style-genre/jazz-music-genre；[10] https://roo.beehiiv.com/p/best-suno-prompts-v6；[11] https://suno.com/music-library/genres/lofi；[12] https://sunoaiwiki.com/tips/2024-06-09-suno-subgenre-performance/；[13] https://james-palm.medium.com/suno-ai-exact-prompts-genre-guide-a2ddaaf20f30；[14] https://roo.beehiiv.com/p/suno-ai-prompt-style-guide；[15] https://aiunfiltered.beehiiv.com/p/suno-prompts-list；[16] https://hookgenius.app/learn/suno-prompt-guide-2026/；[17] https://sunoprompt.com/music-style-genre/hip-hop-rap-music-genre；[18] https://suno-prompt-lab.vercel.app/suno-prompt-examples-for-rap/；[19] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/rnb-soul.md；[20] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/voice-tags.md；[21] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/best-practices.md

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Instrumental only. Lo-fi hip hop at 76 BPM with a lazy swing behind the beat. A detuned Rhodes loops four chords, a soft kick and brushed snare drag slightly, and a muted guitar answers every second bar. Sleepy and warm, the drums step out once in the middle. Vinyl crackle, rolled-off highs, everything a little far away.

Wordless female humming, low and breathy, only between phrases. Jazzy chillhop at 84 BPM. Upright bass walks, a dusty piano loop skips on the last beat, and light rain sits under it. Quiet company on a grey afternoon. Narrow, mono-leaning, tape-soft mix.
```

使用要点：

- 不写 vinyl crackle 等质感词会得到干净的数字声。只写 drums 会偏硬，写 brushed drums 或 jazzy drum kit。
- 不写 instrumental 会冒出人声。upbeat、energetic、driving 与 lo-fi 冲突。
- v6 上短标签列表容易漂，用描述句。行内的 -autotune、no vocals 只是显示，否定写进 Exclude。
