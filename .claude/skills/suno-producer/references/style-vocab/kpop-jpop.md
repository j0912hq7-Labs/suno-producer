# K-pop 与 J-pop（含 anime opening、city pop）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。
> 标“站 A”的出处是一家第三方 API 站的公开教程文字，“站 C”是一家非官方中文站；都不列网址，本 skill 不使用、不集成任何第三方 Suno API。

```text
GENRE TAGS
- Modern K-pop, glossy polished production [1]
- K-ballad / K-hip-hop / K-R&B [1]
- K-pop, dance-pop; add '2nd gen' (2008–2012) / '3rd gen' / '4th gen' and 'girl group style' / 'boy group style' [2]
- hip-hop-based K-pop / retro synth-pop K-pop / K-pop ballad / UK garage K-pop / short-form dance hook [3]
- K-pop, Idol Group, trap beat [4]
- K-pop instrumental, girl crush concept [5]  {artist or brand name: describe the sound instead}
- Modern J-pop / J-rock / Shibuya-kei [1]
- mid-tempo J-pop / alternative J-pop / J-pop ballad [6]
- emotional Japanese pop, clear verse-pre-chorus-chorus structure [7]
- anime opening style J-pop / alternative J-pop, anime opening (not 'anime song') [6]
- anime opening / anime ending / anime ballad / Japanese lo-fi / City Pop Revival [8]
- J-Rock, Anime Opening, high tempo (170-190 BPM) [4]
- TV-size / 90 second opening structure (J-rock, cinematic J-rock, J-pop/rock hybrid) [9]
- Japanese 80s city pop / smooth city pop [7]
- 80s Japanese city-pop / City-pop revival [1]
- idol pop song, / vocaloid song, / character song, / anime song, [10]
- korean r&b / korean city pop / korean ost / korean underground rap / japanese dream pop / japanese emo / japanese vgm [11]

INSTRUMENTS & ARRANGEMENT
- punchy synth bass, hard claps [12]
- punchy 808 bass, bright synth chords, Brass stabs, Drum machine [2]
- hybrid drums, synth bass, stab chords, risers and impacts [3]
- brass synth riff, siren effects, chant-style shouts / whistle lead / pitched vocal chops [3]
- slap bass, clean guitar chops, synth arpeggios, handclaps (summer K-pop) [3]
- gated snare, pulsing synth bass, electric piano, bridge sax solo [3]
- orchestral strings, piano-driven (K-ballad) [1]
- distorted guitar, live drums, melodic bass runs / guitar riff / snare-led drums / walking bass [9]
- synth arpeggios, electronic drums, bouncy bass (idol-style OP) / minor-key strings, driving toms (dark fantasy OP) [9]
- bright piano, clean electric guitar, tight drums, warm bass [6]
- driving drums, bright electric guitars, piano stabs, intricate guitars [6]
- smooth electric piano, clean funk guitar, warm melodic bassline, soft drums, maj7 and 9th chords [7]
- slap bass, glossy Rhodes, bright brass stabs (city pop) [13]
- DX7 electric piano, gated reverb drums (80s city-pop) [1]
- groovy bass, 80s synths, funky rhythm guitar [8]
- koto, shamisen, shakuhachi, taiko / gayageum, haegeum, janggu [4]

MOOD & ATMOSPHERE
- glossy polished / polished global production [1]
- girl crush concept, confident, sassy [5]  {artist or brand name: describe the sound instead}
- dark and powerful, intimidating / swaggering, triumphant [3]
- cheerful, refreshing (summer) / tearful, cinematic (drama ending) / dreamy, youthful [3]
- euphoric chorus / energetic and addictive [2]
- late-night mood (K-R&B) [1]
- bright and hopeful / bittersweet and emotional / dark but warm / quietly dramatic [6]
- fast-paced and dramatic (anime OP) [6]
- bright but bittersweet melody [7]
- romantic urban night mood (city pop) [7]
- nostalgic night-drive mood / mellow and nostalgic [6]
- 80s Tokyo night drive [13]
- anime-opening-track energy [1]
- kawaii aesthetic / summer vibes / emotional intensity [8]
- heroic battle theme / magical isekai / heartfelt [14]
- bright, energetic, uplifting, dark, tension-building (max 3 mood words) [9]

VOCALS
- stacked bright female vocal, Korean and English [1]
- Korean female ballad vocal / Korean melodic rap, male / Korean male falsetto [1]
- Korean mixed group vocals [15]
- stacked female group vocals / fierce female group vocals / male group, falsetto chorus, close harmony [3]
- Korean vocal, native diction, a few English hook words; spoken ad-libs, shouted ad-lib, high-note ad-libs [3]
- female group vocals, rap verse / rap break in verse / group vocal chant / full group harmony [2]
- powerful female group vocals [16]
- Japanese female vocal, upbeat / Japanese male vocal, strong / Japanese female vocals (lyrics in kana and kanji, not romaji) [8]
- Japanese-language vocalist, + female vocalist, / bilingual vocalist, Japanese / English, [10]
- soft breathy female vocal / clear female vocal / intimate female vocal / energetic female vocal [6]
- breathy female vocal (city pop) / powerful female vocal (anime OP) [7]
- bright female vocals / raspy male lead, gang shouts on the chorus only / layered female group harmonies / male-female line trading / belting (tone words such as bright or raspy work better than feeling words) [9]
- Japanese soprano, silky / Japanese female vocal, breezy [1]
- high belted female vocals / smooth vocals / aggressive rap verse, melodic chorus [4]

PRODUCTION & MIX
- ultra-polished production / high-production K-pop style / tight production / synth swell [2]
- loud dense glossy mix / small-speaker mix / airy mix, soft top end / modern low end [3]
- half-time dance break [3]
- polished vocal-forward mix / glossy 80s-inspired mix / close vocal mix [6]
- vocal-forward mix [7]
- synth-pop production / warm analog production / vinyl crackle [8]
- big double chorus / big drop into chorus / big final hit [9]
- retro-futurist polish / glossy polished (city-pop revival) [1]
- add 'modern', polished, clean mix: keeps city pop from turning into old kayokyoku [6]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- K-pop 舞曲：acoustic ballad, lo-fi, live drum kit
- J-pop：enka, traditional folk, growls
- city pop：trap hi-hats, distorted guitar, EDM drop
- anime opening：lounge jazz, whispered vocals, slow tempo

BPM (source notes)
K-pop dance 95–135 (examples 100–132), K-ballads 65–85 (lyromusic k-pop); 100–140, examples 125/128 (mixmasterai); 124 (suno.bi); 126 (roo); K-ballad 76, K-hip-hop 140, K-R&B 84 (hookgenius). Anime openings 160–190, examples 168–180; slower atmospheric 120–140 (lyromusic anime); 170–190 (sunoprompt); 180 (suno.bi). J-pop 130, J-rock 150, Shibuya-kei 112, anime OST 102 (hookgenius). City pop 96 (2525family), 106 (hookgenius), 110–112 (suno.bi).

STRUCTURE（要点）
- K-pop：主歌 → 预副歌 → 副歌 → 第二段主歌换说唱 → 预副歌、副歌 → 桥段换速度感 → dance break → 末副歌；dance break 要单独写标签。
- anime opening：按 90 秒电视版写，一段主歌、预副歌、两遍副歌；末遍升调只当强提示（F22）。
- 一首选一个流派锚点，别把几个世代的写法叠在一起。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://hookgenius.app/suno-prompts/；[2] https://www.mixmasterai.co/suno-prompts/k-pop；[3] https://lyromusic.com/prompts/k-pop；[4] https://sunoprompt.com/music-style-genre/east-asian-music-genre；[5] 站 A；[6] https://note.com/2525family/n/n5d582452fe41?hl=en；[7] https://note.com/2525family/n/n548d7325c993?hl=en；[8] https://hookgenius.app/learn/suno-japanese-prompts/；[9] https://lyromusic.com/prompts/anime-opening；[10] https://note.com/webdirector/n/n26195398f6c6?hl=en；[11] https://sunoprompt.com/zh/music-style-genre/east-asian-music-genre；[12] https://roo.beehiiv.com/p/best-suno-prompts-v6；[13] https://suno.bi/prompts/suno；[14] https://promptbazzar.com/suno-ai-anime-opening-prompts/；[15] https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026；[16] https://suno.bi/en/blog/suno-prompt-tips-guide

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Female group vocals in Korean, airy and rhythmic in the verses, stacked unison on the hook, one low rap verse. K-pop dance track at 124 BPM with a tight house groove. A plucked synth riff carries the hook, sub bass drops out before every chorus, and dry claps answer the last word. Cool, then suddenly bright. Wide synths, punchy dry drums.

Clear female vocal in Japanese, light vibrato, pushing slightly ahead of the beat. City pop at 108 BPM. Slap bass and clean chorus guitar trade off, electric piano fills the middle, and a sax line enters in the second verse. Night drive, sweet and a little lonely. Analog warmth, short plate reverb.
```

使用要点：

- 只写 K-pop 得到通用明亮舞曲。写世代（3rd gen、4th gen）、团体类型（girl group style）和概念。
- 语言写进人声短语，例如 female vocals in Korean + English。一条来源要求日语歌词写假名汉字、不写罗马音，这与上游“韩语用连字符罗马音”的说法不同，需要自测。
- anime song 会漂，写 anime opening 或 anime ending。city pop 要加 modern、polished，否则滑向老歌谣曲。
- 转调只是强提示，不是保证。
