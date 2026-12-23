# 氛围与新世纪 Ambient & New Age（meditation、sleep、drone、healing）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。
> 标“站 A”的出处是一家第三方 API 站的公开教程文字，“站 C”是一家非官方中文站；都不列网址，本 skill 不使用、不集成任何第三方 Suno API。

```text
GENRE TAGS
- ambient, slow evolving pads, spacious reverb (rated A, not much help on a sung track) [1]
- ambient cinematic instrumental, slow adagio / cinematic ambient pop [2]
- ambient electronic / ambient cinematic soundscape / drone ambient / dark ambient / nature ambient [3]
- meditation music / new age / ambient study music [3]
- new age, peaceful, crystal bowls / peaceful piano, solo / light classical, peaceful [4]
- Dark Ambient, deep, peaceful, hypnotic, still (Suno v5.5 examples) [5]
- ambient, meditative, grounding / focused, calm, productive [5]
- beatless soundscape / space ambient / tape-loop ambient / guitar ambient / vocal ambient / piano-led ambient [6]
- ambient meditation / drone / meditation music [7]
- Ambient drone, deep sub bass, warm pads, no melody, static, meditative [8]  {negation: say it positively, put the unwanted thing in Exclude}
- Tibetan singing bowls, sound bath / Ambient drone, floating textures, yoga [8]
- Sleep music, delta waves / dark ambient / drone ambient / space ambient / ambient worship / ambient pop / organic ambient / ritual ambient [9]
- ambient, 55 BPM, deeply calm, meditation / sleep ambient, 50 BPM, ultra slow [10]
- Ethereal ambient pop, shimmering pads, soft harp [11]
- ambient, slowly evolving synth pads, spacious, no percussion, meditative (New Age = 'ambient, meditative, soothing') [12]  {negation: say it positively, put the unwanted thing in Exclude}
- 冥想与深度睡眠音乐, 432Hz 疗愈泛音 [13]

INSTRUMENTS & ARRANGEMENT
- slow evolving pads, field recordings [1]
- evolving pads, piano motifs, soft strings / airy synth pads [2]
- deep sub-drone, sparse atmospheric pads, occasional piano phrase [3]
- Tibetan bowls, nature ambience / pan flute, gentle acoustic guitar / field recording water [3]
- crystal bowls, soft synth pads / gentle arpeggios / gentle strings, soft woodwinds [4]
- bowed glass, deep sub drones, very slow pad swells, soft white noise layer [5]
- distant rain, wind in the trees, Tibetan singing bowl, low bass hum, soft piano notes [5]
- soft synth pads, subtle synth pulse, warm sub bass, gentle arpeggiated tones / slowly evolving analog synths, metallic resonance [5]
- felt piano, hammer and pedal noise left in, warm string pad / granular textures [6]
- kalimba, wooden flute, bowed cello drone / volume-pedal swells on clean guitar, bowed guitar drone [6]
- singing bowl, long ring-out, sparse chime accents, soft mallet pulse, sparse low bass [7]
- low sustained drone, soft airy pad, slow swelling pad, deep warm pad [7]
- bell chime / rain and distant thunder (sleep piano) [8]
- shimmering pads, soft harp [11]
- soft piano, nature textures / piano lullaby, soft string texture, ocean waves [10]
- 颂钵微鸣, 舒缓流水自然声 [13]

MOOD & ATMOSPHERE
- calm introspective atmosphere [1]
- reflective / dreamy [2]
- peaceful / serene / tranquil / calming / meditative / gentle / delicate / spiritual / healing energy [4]
- meditative spaciousness / calming peaceful / peaceful uplifting / unsettling atmospheric (dark) [3]
- hypnotic, still / grounding, grateful / vast, awe struck, tender / warm, comfortable, studious [5]
- weightless / sacred, still, comforting / cold, abandoned / nostalgic / open, hopeful [6]
- calm / still / peaceful / tranquil / sleepy (one steady mood word) [7]
- floating, airy and spacey, healing / holy, elevating / melancholic, soft and cozy [8]
- deeply calm / ultra slow [10]
- floating in space [11]
- spacious, immersive, relaxing, cavernous, brooding, cozy [9]
- Calm / Peaceful (serene, tranquil, meditative); Floating (dreamy, weightless, ambient); Ethereal; Hollow [14]
- spa music / simple beauty / pastoral [4]
- 彻底放松身心 / 零重力悬浮感 [13]
- reverent, slow build (cinematic gospel-choir ambient) [15]

VOCALS
- instrumental, no vocals [5]
- wordless female choir, one whispered phrase, soft breathy layers [5]
- soft spoken-word female voice, slow unhurried delivery, long pauses between lines [5]
- distant male baritone, slow drawn-out phrasing, closing choir swell [5]
- murmured female vocal, half-sung lines, sitting well under the pads [5]
- women's choir pad on ah and oh, cathedral reverb (no words) [6]  {negation: say it positively, put the unwanted thing in Exclude}
- wordless voice, long tail / sustained open vowels / breathy layers / single sustained note / distant reverberant hum [6]
- a hum, or one held note, soft, breathy, or distant; for no voice at all leave the lyrics box empty [7]
- Ethereal non-lyrical female vocals, humming, reverb, cathedral atmosphere [8]
- breathy female vocals (ambient pop) [11]
- soft female vocal, vocal up front / ask for a clear vocal, the pads tend to cover it [2]
- breathy soprano [4]
- 女高音天籁和声 / 悠远鲸歌吟唱 [13]

PRODUCTION & MIX
- spacious reverb, minimal melody [1]
- wide reverb-heavy soundscape [2]
- modern hi-fi, long reverb tails, wide stereo field, soft dynamics / gentle room reverb / vintage tape warmth, muffled background mix [5]
- clean minimal mix, soft rounded transients, wide stereo pads / very long reverb tails, deep low end [5]
- cathedral reverb / shimmer reverb / tape hiss, room tone, wow and flutter / delay trails, filter sweeps, granular smearing [6]
- spacious reverb / wide reverb / heavy reverb / long decay (2–4 production cues; avoid 'sidechained pad' jargon) [7]
- no sudden changes, background sound / no percussion, gentle fade [10]  {negation: say it positively, put the unwanted thing in Exclude}
- no rhythm / temple atmosphere / cathedral atmosphere [8]  {negation: say it positively, put the unwanted thing in Exclude}
- soft dynamics / sparse reverb [4]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 不想要节拍：drums, kick, hi-hats, percussion loop
- 不想要旋律线和人声：lead melody, vocals, humming
- 怕滑向影视配乐或舞曲：risers, orchestral hits, club bass

BPM (source notes)
Usually no fixed tempo; if a pulse is wanted 50–80 (lyromusic ambient) or 50–70 (lyromusic meditation, examples 55/60). wavecanvas v5.5 examples 60–70. hookgenius: dark ambient 48, nature 54, meditation 58, ambient electronic 60, study 70, new age 72. aiunfiltered 50–55. 站 A ambient 60. 站 C sleep 45.

STRUCTURE（要点）
- 没有主副歌：一层淡入，两三层交替进出，最后留一层慢慢收掉；常见 3–10 分钟，短视频铺底 30–60 秒。
- 用缓慢的长和弦代替节拍；想要可循环，首尾用同一层声音。
- 段落标签写进出就够：`[Intro - one pad]`、`[Drift - bells join]`、`[Outro - pad alone]`。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://note.com/2525family/n/n548d7325c993?hl=en；[2] https://note.com/2525family/n/n5d582452fe41?hl=en；[3] https://hookgenius.app/suno-prompts/；[4] https://hookgenius.app/learn/suno-peaceful-prompts/；[5] https://wavecanvas.io/suno-prompts/ambient；[6] https://lyromusic.com/prompts/ambient；[7] https://lyromusic.com/prompts/meditation-music；[8] 站 A；[9] https://sunoprompt.com/music-style-genre/ambient-music-genre；[10] https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026；[11] https://suno.bi/prompts/suno；[12] 站 A；[13] 站 C；[14] 站 A；[15] https://lyromusic.com/prompts/choir

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Instrumental only. Beatless ambient drone in D major, very slow and floating. Bowed glass holds a long tone while a warm analog pad breathes in and out underneath, and a single felt piano note lands every few bars. Still, weightless and unhurried from start to end. Long hall reverb, soft tape hiss, nothing close to the microphone.

Instrumental only. Meditative new age piece at 56 BPM with a barely felt pulse. Singing bowls ring first, a wooden flute answers them with short breaths, and a low cello drone stays under both. Calm and patient, the same energy throughout. Natural room, wide and quiet.
```

使用要点：

- ambient 不适合人声发展，要成歌就写 ambient pop。
- 默认会加轻鼓。来源在 Style 里写 no drums，v6 上以 Exclude 为准：把 drums、kick、snare、hi-hats 放进 Exclude，再在 Style 里写 beatless。
- 质感乐器（bowed glass、singing bowls）比旋律乐器有效。不要写起伏和高潮，否则变成影视配乐。
- BPM 只被松散遵循。
