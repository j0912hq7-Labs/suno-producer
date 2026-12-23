# R&B、Soul 与 Neo-soul

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- neo-soul [1]
- modern trap-soul / trap soul / R&B trap [2]
- alternative R&B / alt-R&B / PBR&B / dark R&B / experimental R&B [3]
- quiet storm / slow jam / late-night r&b [4]
- classic soul / Motown soul / Southern soul / 70s soul groove [5]
- 90s R&B / new jack swing [6]
- contemporary R&B / modern R&B / upbeat modern R&B [7]
- bedroom R&B / lo-fi R&B / vapor soul [8]
- gospel soul / philly soul / northern soul / psychedelic soul / retro soul [8]
- neo soul-jazz / soul jazz / jazzy r&b [8]
- afro-R&B / Afro-soul / K-R&B / hip-hop soul / southern soul (quick lines) [9]
- electronic R&B fusion / sensual slow jam / neo-soul ballad [5]
- Suno's neo soul page: 84 to 92 BPM, Rhodes comping, breathy female vocals, swung drum machine (paraphrased) [10]
- era tags: 'early 2000s R&B production', 'trap soul', 'alternative R&B' (v6 hybrid examples) [11]
- Contemporary R&B, Funk, Gospel music, Neo soul, Quiet storm (2024 wiki list, possibly outdated) [12]
- MORE (other public word lists): smooth R&B, Motown, gospel-tinged soul, future soul, Mandopop R&B [BW-genre][LAB]

INSTRUMENTS & ARRANGEMENT
- Rhodes electric piano / Fender Rhodes / Wurlitzer [1]
- Hammond organ / B-3 organ [1]
- 808 bass slides, trap drums, hi-hat rolls, atmospheric pads (trap-soul) [5]
- wah-wah guitar, tight horn section, slapped bass lines [5]
- tambourine, handclaps, string arrangements, live band feel (Motown) [5]
- rim shot, brushed drums, understated drums, upright bass, muted bass [1]
- jazzy extended chords (7ths/9ths), Rhodes seventh and ninth chords [7]
- fat fingered bass / fretless bass / warm round bass [7]
- finger-snap groove, glossy electric piano, deep sub bass (contemporary) [7]
- Muted trumpet, snare rimshots, snap tracks [13]
- clavinet, horn stabs, guitar scratches, swung drums, dry live drums [8]
- Suno's neo soul page: muted trumpet, warm Rhodes, fingerpicked nylon guitar, tape saturation (paraphrased) [10]
- icy synth pads, glitchy syncopated drums, ambient textures (alt-R&B) [7]
- gospel organ, electric guitar licks, punchy horn section (soul) [7]
- muted wah guitar, ghost-note snare, Rhodes with tremolo [14]
- MORE (other public word lists): warm Rhodes, clean guitar, subtle guitar, melodic bass, sub bass, deep bass, rimshot drums, laid-back drums, brush drums, horn arrangements, subtle strings, finger snaps, lush chords, slow pocket groove, intimate verse into a memorable chorus [GEN][CS][BW-inst]

MOOD & ATMOSPHERE
- sultry [6]
- intimate / late-night vibe / candlelit [15]
- sensual, nocturnal, bedroom, moody (trap soul) [2]
- introspective, melancholic, vulnerable, confessional (alt-R&B) [3]
- romantic atmosphere, late-night radio vibe (quiet storm) [5]
- joyful energy, 60s nostalgia, vintage warmth (Motown) [5]
- warm and organic, earthy, conscious (neo-soul) [6]
- heartfelt, passionate, yearning, uplifting [13]
- 'intimate and late-night', 'warm and nostalgic', 'moody and atmospheric', 'heartbroken and raw' [7]
- laid-back, sophisticated, coffee shop vibes [5]
- dark and moody, minimalist, experimental textures [6]
- groove / pocket / behind the beat / deep groove [1]
- seductive, bedroom mood lighting vibe [5]
- churchy, spiritual, gospel roots [4]
- head-nodding, body-moving (HookGenius quick fixes) [6]
- MORE (other public word lists): warm, late night, smooth, romantic, soulful, groovy, bittersweet [LAB][GEN][CS]

VOCALS
- silky smooth vocals [5]
- breathy vocals / breathy male vocals / breathy female vocals [7]
- melismatic runs / silky female vocal, melisma / vocal runs [7]
- falsetto / soft falsetto / head voice [2]
- layered three-part harmonies / layered vocal harmonies / background vocals [7]
- conversational delivery, behind-the-beat phrasing, whisper tone (neo-soul) [1]
- Suno's neo soul page: behind the beat, long held vowels, smoky alto (paraphrased) [10]
- gospel-influenced vocals, church-inspired harmonies, raw emotional delivery (Southern soul) [5]
- Velvety, Raspy, Soulful, Gospel-influenced, Falsetto; 'buttery smooth vocals' [13]
- auto-tuned vocals as instrument / pitch-shifted vocals (alt / trap-soul) [5]
- intimate whispered vocals, vulnerable delivery (bedroom R&B) [5]
- breathy female alto with small R&B runs, sultry and smooth [16]
- powerful vocals, belting, heartfelt delivery (avoid soft/breathy if you want power) [6]  {negation: say it positively, put the unwanted thing in Exclude}
- official glossary: Melisma, Vocal Run, Falsetto, Belt, Crooning, Harmonization [17]
- MORE (other public word lists): smooth melismatic delivery, runs and riffs, silky falsetto, sultry female alto, velvet vocals, breathy R&B phrasing, powerful soul vocals, gospel-style riffs, layered 3-part harmonies, call and response, smooth duet vocals, ad-libs, chest voice belt, soft falsetto hook, whispered intro [BW-voice][CS][LAB]

PRODUCTION & MIX
- live kit, relaxed swing / late pocket drums [7]
- analog tape saturation, vintage warmth, organic warmth [5]
- vocal production by era: trap-soul = auto-tune + heavy reverb/delay; classic soul = raw, compression only; neo-soul = light compression, warmth; quiet storm = de-esser, gentle compression; alt-R&B = heavy effects, layering [5]
- half-time feel (trap-soul) / counted fast, felt slow [7]
- spacious production, breathing room, minimal arrangement, live feel, imperfect groove [1]
- sub-bass prominence, reverb-heavy vocals, trap mix approach (modern R&B) [5]
- hard swung 16th groove；不够摇摆时在主歌标签的提示里写 swung，Style Influence 调到约 80（new jack swing，v6） [7]
- lush production, polished production, earthy production, minimalist [6]
- [Vocal Run], [Ad-libs], [Hook], [Bridge] lyric tags [7]
- MORE (other public word lists): intimate dry production, warm analog saturation, vocal-forward mix, soft and spacious, vintage soul warmth, tape saturation, modern R&B polish [LAB][CS][GEN]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- neo-soul 真乐队感：trap hi-hats, 808 bass, auto-tune
- 90 年代慢 R&B：EDM synths, distorted bass, rap
- alt-R&B：stadium drums, horn section, belting
- 不要修音痕迹：auto-tune，同时在人声句写 natural pitch。[bitwize]

BPM (source notes)
Modern trap-soul 65–80 (or 130–150 counted half-time), classic soul 100–125 (uptempo) / 60–100 (ballads), neo-soul 85–95 (70–110 range), quiet storm 60–75, alt-R&B 70–130, upbeat R&B 105–120, contemporary R&B 60–90 (https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/rnb-soul.md ; 第三方提示词站 U（未列网址） ; https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/neo-soul/README.md). HookGenius quick lines: modern R&B 68, neo-soul 88, 90s R&B 98, classic soul 114, quiet storm 78 (https://hookgenius.app/suno-prompts/). Suno library neo-soul entries cluster at 82–92 BPM (https://suno.com/music-library/genres/neo-soul).

STRUCTURE（要点）
- neo-soul：尾奏拉长成 vamp，桥段像间奏一样松下来。[bitwize]
- trap-soul：预副歌蓄力，8 小节 hook，第二段主歌可以改成半唱半说。[bitwize]
- 慢 R&B：主歌—预副歌—副歌走两遍，桥段换和声，末副歌加即兴。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/neo-soul/README.md；[2] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/trap-soul/README.md；[3] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/alternative-rnb/README.md；[4] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/rnb/README.md；[5] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/rnb-soul.md；[6] https://hookgenius.app/learn/suno-rnb-prompts/；[7] 第三方提示词站 U（未列网址）；[8] https://usesuno.pages.dev/guide/reference/rnb-list；[9] https://hookgenius.app/suno-prompts/；[10] https://suno.com/music-library/genres/neo-soul；[11] https://www.mysoniq.com/blog/suno-prompts；[12] https://sunoaiwiki.com/resources/2024-05-03-list-of-music-genres-and-styles/；[13] https://sunoprompt.com/music-style-genre/rnb-soul-music-genre；[14] https://james-palm.medium.com/suno-ai-exact-prompts-genre-guide-a2ddaaf20f30；[15] https://raw.githubusercontent.com/bitwize-music-studio/claude-ac-music-skills/main/genres/neo-soul/README.md；[16] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/reference/suno/best-practices.md；[17] https://help.suno.com/en/articles/9010177

示例提示词（没写来源的是本项目自写，按五句写；标了来源的取自 CC0 仓库）：

```text
Modern trap-soul, smooth R&B vocals over trap drums, 808 bass slides, atmospheric pads, hi-hat rolls, intimate vocal delivery, reverb-soaked, lo-fi texture, BPM: 70 (half-time feel), Key: D Minor
  source: https://github.com/naqashmunir21/awesome-suno-prompts （CC0）

Warm male tenor, relaxed and slightly behind the beat, short runs only at the ends of phrases, three-part harmony in the chorus. Neo-soul at 86 BPM with a deep swung pocket. Rhodes leads, electric bass talks back, and rimshot replaces the snare in the verses. Easy confidence. Live room, dry drums, soft tape edge.
```

使用要点：

- 只写 R&B 跨了六十年，必须写年代。混写年代会糊。
- 写 72 BPM 比写 slow groove 有效。加 groove 或 pocket 推律动。量化得太直是 AI 味的头号破绽。
- 人声质量在各条之间波动大，来源建议多出几版再选。melismatic runs 只能当起点。
- v6 发布周有一条报告：要了 brushed drums 和 upright bass，仍然出了编程鼓。
