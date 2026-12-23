# 乡村 Country（modern、outlaw、bluegrass）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- traditional country / nashville country / country pop / country rock [1]
- outlaw country [2]
- bluegrass / progressive bluegrass / newgrass / jamgrass / bluegrass gospel [3]
- honky tonk / western swing / bakersfield sound [1]
- alt-country / red dirt country / texas country [1]
- bro-country / country rap / arena country [4]
- country soul / country gospel / progressive country [1]
- neotraditional country / countrypolitan / cowpunk / country blues [5]
- modern country / classic country [6]
- country folk [7]
- old-time / Appalachian [3]
- Contemporary Country, Traditional Country, Outlaw country, Bluegrass, Americana (official genre-library names) [8]
- heartland country rock / southern country rock [9]
- Western / cowboy [10]
- country (tested: mixed, 'Best with a subgenre') [11]
- Nashville sound, country pop (2024 wiki list, possibly outdated) [12]

INSTRUMENTS & ARRANGEMENT
- pedal steel guitar (signature crying/sliding sound) [10]
- fiddle, banjo, mandolin, dobro, harmonica [10]
- acoustic guitar (fingerpicking or strumming), crying steel guitar [10]
- Fender Telecaster twangy overdriven tone, honky-tonk piano [2]
- 5-string banjo (three-finger Scruggs or clawhammer), flatpicked guitar, upright bass [3]
- mandolin chop on offbeats, kickoffs, no drums in traditional bluegrass [3]  {negation: say it positively, put the unwanted thing in Exclude}
- programmed drums, bass drops, synthesizers, gang vocal chants (bro-country) [4]
- brushed drums, slide guitar [7]
- walking bass line, simple shuffle drums, barroom piano [13]
- stadium drums, fiddle fills, banjo + trap drums (bro-country) [13]
- lap steel, steel guitar, horn section, string section (countrypolitan) [5]
- brushed train beat, walking two-beat bass [9]
- Resonator steel guitar, brushed snare, late backbeat [14]
- steel guitar accents, twangy guitar, honky tonk piano [6]
- twangy Telecaster [15]
- '[Bluegrass Fiddle Break]' section cue [16]

MOOD & ATMOSPHERE
- heartfelt, nostalgic, melancholic, celebratory, defiant [10]
- restless, world-weary, bittersweet (outlaw) [2]
- whiskey-soaked, rebellious, working-class [2]
- joyful yet emotionally deep, communal energy, driving rhythm (bluegrass) [3]
- carefree, party anthem energy, summer vibes, small-town nostalgia (bro) [4]
- earnest [17]
- raw and rebellious, authentic attitude, lived-in, down-home, heartland [6]
- storytelling, authentic storytelling [6]
- dusty road atmosphere, railroad rhythm [13]
- grief-held stoicism, low-flame temperature [14]
- warm, evocative, authentic [18]
- beer-and-bonfire energy [19]
- front-porch warmth [7]
- raw and honest; warm [7]
- reverent (gospel), lyrical gut-punch (heartbreak ballad) [5]

VOCALS
- storytelling delivery, Southern drawl, twang, vocal bends and emotional tremor [10]
- rough-edged conversational delivery, baritone, behind-the-beat phrasing [2]
- high lonesome harmony vocals, nasal mountain timbre, tenor harmony [3]
- talk-singing, group shout-along choruses [4]
- twangy male vocals with slight rasp; gruff weathered vocals [13]
- twangy weathered baritone, gravelly, drawling, high lonesome tenor [9]
- light Southern female vocal [9]
- heartfelt male vocals, traditional vocals, weathered vocals, gravelly vocals, smooth country vocals, country drawl [6]
- Southern-drawl male vocal [17]
- 'twang', 'drawl', 'storytelling' steer phrasing [1]
- a bare 'male vocals' says too little; name the range, wear and drawl [5]
- close trio harmony, chorus only (bluegrass) [9]
- yodeling (tested weak, 'Not recommended') [11]

PRODUCTION & MIX
- stripped-down acoustic recordings (traditional); highly polished Nashville productions (country pop) [10]
- stripped-down and raw, live-in-the-room feel, minimal overdubs [2]
- acoustic-only recording, live ensemble feel, minimal or no studio effects (bluegrass) [3]  {negation: say it positively, put the unwanted thing in Exclude}
- polished, loud; hip-hop influenced beat programming; EDM-style builds (bro) [4]  {judgement word: leave it out}
- polished nashville production, radio ready, vintage recording, earthy production, live band feel [6]  {judgement word: leave it out}
- warm analog tape, live off-the-floor, small wooden room, acoustic take [9]
- compressed stadium drums (modern) vs brushes/shuffles (traditional) vs raw uncompressed (outlaw) [13]
- warm analog, room ambience, live-off-the-floor; 'Suno's default is clean' [5]
- roadhouse production, Telecaster twang meets rock attitude [13]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 传统、根源向：synths, drum machine, auto-tune
- bluegrass（原声、不用鼓组）：drum kit, electric guitar, synth pads
- 怕变成流行舞曲：four-on-the-floor kick, EDM drop, trap hi-hats

BPM (source notes)
Ballads 60-80, mid-tempo story songs 90-120, uptempo party 130-160 (bitwize country). Outlaw mid-tempo 90-130, ballads 65-85, uptempo honky-tonk 130-160 (bitwize outlaw-country). Bluegrass ballads 60-80, medium 100-120, showcase up to 180+ (bitwize bluegrass). Bro-country 120-140 (bitwize bro-country). awesome-suno-prompts: modern pop-country 110-130, traditional 90-110, outlaw 100-120, bluegrass 130-160, country rock 120-140. sunoaipromptguide table: outlaw 85-105, bluegrass 90-140, country pop 110-130, cowpunk 140-170. site U v6: outlaw 108 (two-beat shuffle), bluegrass 150 (2/4 feel).

STRUCTURE（要点）
- 主歌讲故事、副歌收一句话；3–4 分钟，90–120 BPM 时一段主歌 6 行左右。[bitwize]
- 小提琴、踏板钢棒或 Telecaster 在段间独奏；outlaw 少写桥段，bluegrass 每件乐器轮流独奏、两句一应答。[bitwize]
- 三拍子的 country waltz 也常见。[awesome-suno-prompts]
```

来源（方括号编号对应上面每个词后的标记）：[1] https://usesuno.pages.dev/guide/reference/country-list；[2] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/outlaw-country/README.md；[3] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/bluegrass/README.md；[4] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/bro-country/README.md；[5] https://sunoaipromptguide.org/country-music-prompts/；[6] https://hookgenius.app/learn/suno-country-prompts/；[7] https://aivideosensei.com/prompts/suno-prompt-library；[8] https://suno.com/music-library/genres；[9] 第三方提示词站 U（未列网址）；[10] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/country/README.md；[11] https://hookgenius.app/learn/suno-style-tags-guide/；[12] https://sunoaiwiki.com/resources/2024-05-03-list-of-music-genres-and-styles/；[13] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/country.md；[14] https://hookgenius.app/learn/suno-style-prompt/；[15] https://hookgenius.app/suno-prompts/；[16] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/instrumental-tags.md；[17] https://hookgenius.app/suno-cheat-sheet/；[18] https://www.mixmasterai.co/suno-prompts/country；[19] https://roo.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Weathered male baritone, plain and close, almost talking in the verses and opening up in the chorus. Outlaw country at 102 BPM with a loose two-step train beat. A Telecaster snaps short answers after each line, upright bass walks, and pedal steel slides in from the first chorus. Stubborn but warm. Live room, light tape saturation, dry vocal.

Bright female lead with a second voice a third above in every chorus. Bluegrass at 138 BPM, driving and light on its feet. Mandolin chops the offbeats, banjo rolls underneath, and a fiddle takes the breaks between verses. Restless and hopeful. One room, one stereo pair, no polish.
```

使用要点：

- 必须写子流派。country 加电子制作词容易变成混乱的流行。
- 听起来太流行时加 twangy、traditional、acoustic、steel guitar、fiddle。yodeling 基本出不来。
- Suno 默认偏干净。根源风格要主动写粗粝和现场感。
