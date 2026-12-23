# 儿歌、广告歌与商业配乐 Children's / jingle / advertising

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。
> 标“站 A”的出处是一家第三方 API 站的公开教程文字，“站 C”是一家非官方中文站；都不列网址，本 skill 不使用、不集成任何第三方 Suno API。

```text
GENRE TAGS
- nursery pop / kids pop / simple pop [1]
- gentle lullaby pop / acoustic lullaby / piano lullaby / children's lullaby / ambient lullaby / instrumental lullaby [1]
- kids music, call-and-response chorus / educational song / kids dance party / kids adventure, playful orchestra [2]
- preschool children's music / children's choir / children's story / nursery / instrumental lullaby [3]
- Musical Theater, orchestral pop, Teen Pop / Nursery Rhyme [3]
- Cartoon music, marimba / Orchestral march, bouncy / Music box, bedtime story background [4]
- children's song, / kids song, / lullaby song, / educational song, / fingerplay song, / traditional children's song, [5]
- Children's song, xylophone, simple piano, playful vocals, easy to sing along [6]
- Gentle lullaby, music box, soft celesta [7]
- upbeat pop jingle / pop sonic logo / playful pop jingle / smooth pop jingle / pop jingle, instrumental [8]
- Cheerful jingle, ukulele, hand claps, whistling [6]
- upbeat acoustic pop / energetic rock / corporate / modern electronic pop / upbeat pop (industry jingles) [9]
- corporate, modern tech feel / lifestyle commercial / sports commercial / warm commercial / fashion commercial [10]
- Upbeat pop rock, hand claps, whistling, advertising / Uplifting pop rock, optimistic, unity [4]
- commercial song, / jingle, [5]
- 科技数码开箱 BGM / 高端美妆轻奢广告 / 母婴温情公益配乐 [11]

INSTRUMENTS & ARRANGEMENT
- ukulele and xylophone, simple bassline, handclaps [1]
- glockenspiel, light strings / soft music box / light bells / light shaker / tambourine / fingerpicked guitar [1]
- celesta, harp, flute / tuba and flute / marimba [4]
- bouncy tuba, bright xylophone melody, playful whistling / toy piano, pizzicato strings / celesta, soft pads [3]
- soft music box, clapping, silly sounds, playful orchestra [2]
- music box, soft celesta [7]
- ukulele, hand claps, whistling / xylophone, simple piano [6]
- claps, bouncy synth bass, bright piano hook [8]
- three-note synth hook, light claps (sonic logo) [8]
- xylophone, handclaps, bouncy bass (kids' brand) / warm electric piano, soft brushed drums, upright bass (luxury) [8]
- clean synth pluck, tight electronic drums, subtle sub bass (tech) / marimba lead, light percussion, warm bass (instrumental) [8]
- bright plucky synths, driving beat / confident piano, reassuring strings / sleek synths [9]
- clean synths, driving beat / gentle acoustic, soft piano / minimal beats [10]
- Glockenspiel (bell-like, bright, delicate) / Xylophone (bright, percussive, playful) / Bouncy Rhythm [12]
- 纯真八音盒叮咚, 大提琴、木吉他 / 优雅竖琴琶音 [11]
- muted electric guitar, delay effects, driving drums, piano melody (corporate) [4]

MOOD & ATMOSPHERE
- playful / cheerful / bright / upbeat / calm / gentle / soothing / dreamy [1]
- silly, jumping, celebration, colorful / whimsical, magical, curious, imaginative / sleepy, nurturing [2]
- pure and child-like, magical but grounded / dreamy, innocent / colorful and happy, sweet / bouncy and silly [4]
- upbeat, bouncy, high energy, major key, danceable / calming, ambient (sleep) / magical atmosphere [3]
- very calm and slow (lullaby) [7]
- cheerful / playful / confident / elegant / energetic (one dominant mood word) [8]
- friendly, warm and inviting, family-friendly, feel-good [9]
- trustworthy, reassuring, reliable, professional [9]  {judgement word: leave it out}
- innovative, forward-thinking, youthful energy / shopping spree energy, fun and bouncy / anthem-like [9]
- optimistic, inspirational / aspirational, authentic, organic / wholesome, inviting, comforting / cool and sleek, sophisticated, chic [10]
- short hook, repeated, high energy, happy and confident / optimistic, unity [4]
- Childlike (innocent, bright, pure) / Innocent (naive, simple, sweet) / Motivational [12]
- warm and dark mood (ambient lullaby) [1]
- 阳光明媚治愈感 / 现代高级感 / 充满母爱与安全感 [11]
- heartfelt, playful (Mandopop children's row: 童声声线) [13]

VOCALS
- clear cheerful child-friendly voice [1]
- two bright voices, line by line (echo chorus) [1]
- warm quiet voice / humming voice / breathy vocal / soft female vocal / gentle female vocal / gentle humming [1]
- bright children's-choir-style voice [8]
- cheerful female voice / single male voice / calm confident female voice / bright male voice [8]
- bright mixed duo (jingle) / playful vocals, easy to sing along (children's) [6]
- warm hummed female vocals (lullaby) [7]
- tender vocals / kids answer the lead [2]
- Children's Choir / Female Narrator / Cartoon Voice / high clear female vocals, storytelling lyrics [3]
- child voice / girl child vocal / boy soprano / teen voice / cartoon child voice; children's backing vocals / kids chorus (keep it to choruses and harmony parts, not the whole song) [14]
- female lead, kids choir behind / teen lead, kids choir at the end [14]
- children's choir, gentle piano, light strings, hopeful mood [15]
- warm vocals (lifestyle commercial) / leave the vocal out when a voiceover comes later [10]
- Ethereal non-lyrical female vocals, humming (bedtime variant) [4]

PRODUCTION & MIX
- bright mix / warm mix / simple melody / repetitive melody / no drums (lullaby) [1]  {negation: say it positively, put the unwanted thing in Exclude}
- clean mix / simple mix / polished mix / modern mix [8]  {judgement word: leave it out}
- clean production / simple stepwise melody / driving rhythm / irresistible beat [9]
- polished, professional production, clean mix, broadcast quality / background music, subtle, non-intrusive, supporting role [2]  {judgement word: leave it out}
- repetitive structure, easy to remember [2]
- major key, simple melody, repetition, repetitive hook, dynamic build, radio-friendly [3]  {judgement word: leave it out}
- short (added at the end of the jingle line) [6]
- Broadcast Mix (mid-forward, compressed) / Polished Mix [12]  {judgement word: leave it out}
- 干净透亮 / 丝滑高级感慢节拍 [11]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 儿歌：distorted guitar, minor-key pads, rap
- 摇篮曲：drums, 808 bass, belting
- 广告歌：long intro, sad strings, spoken word
- 后期要配旁白的商业配乐：vocals, humming, vocal chops

BPM (source notes)
Nursery/kids pop 90–130 (most 100–125): clap-along 110–120, group-sing songs 100–110, counting/ABC 95–105; lullabies 65–80 (examples 60–70) (lyromusic kids). Jingles 90–130 (most 100–125; calm/premium 90–100; youth >120) (lyromusic jingle); hookgenius industry examples 118–130; suno.bi jingle 110, children's 100; suno.bi lullaby 60; 站 A 'fast tempo' cartoon, 'slow tempo' music box.

STRUCTURE（要点）
- 儿歌：短句、日常词，副歌至少回来两次，30 秒到 3 分钟。
- 广告歌：一段副歌反复，品牌名放第一句或 hook，落在强拍上，至少出现两次；不常见的名字在歌词框里按读音拼。
- 15、30、60 秒的版位：先出 30 秒左右再剪；要可循环就首尾同一层。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://lyromusic.com/prompts/kids-song；[2] https://hookgenius.app/learn/suno-kids-music-prompts/；[3] https://sunoprompt.com/music-style-genre/children-music-genre；[4] 站 A；[5] https://note.com/webdirector/n/n26195398f6c6?hl=en；[6] https://suno.bi/en/blog/suno-prompt-tips-guide；[7] https://suno.bi/prompts/suno；[8] https://lyromusic.com/prompts/jingle；[9] https://hookgenius.app/learn/ai-jingle-generator-guide/；[10] https://hookgenius.app/learn/suno-commercial-music-prompts/；[11] 站 C；[12] 站 A；[13] https://raw.githubusercontent.com/2253313452why-eng/suno-songcraft/main/skills/suno-prompt-engineer/references/prompt-library.md；[14] 站 A；[15] https://lyromusic.com/prompts/choir

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Friendly young female voice, bouncy and clear, every word easy to sing back. Children's pop at 112 BPM with a skipping beat. Ukulele strums, a glockenspiel doubles the hook, and handclaps land on two and four. Curious and cheerful all the way through. Bright, dry, close mix.

Warm male voice with two backing voices on the brand name. Upbeat pop jingle at 118 BPM. A short piano riff opens, a bouncy bass follows it, and finger snaps fill the gaps. Friendly and confident, straight to the hook. Tight modern mix, vocal in front.
```

使用要点：

- 开头几个词权重最大，风格行保持短。只留一两个一致的情绪词。
- 来源称童声最适合放在副歌或和声层，不适合整首。
- 广告歌用一段重复副歌，品牌名放第一句或 hook，并重复两次以上。后期要配旁白就写 instrumental。
- 商用需要付费档。
