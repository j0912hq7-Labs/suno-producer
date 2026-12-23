# 流行 Pop（含 synth-pop、indie pop、dance-pop）

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。

```text
GENRE TAGS
- pop [1]
- synth-pop (HookGenius: tested, reliable) [2]
- dance-pop [1]
- indie pop [1]
- electropop [3]
- dream pop (tested, reliable) [2]
- bedroom pop [4]
- art pop [1]
- power pop [1]
- pop ballad / piano ballad [1]
- bubblegum pop [5]
- chamber pop [1]
- teen pop [1]
- alt pop [2]
- dark pop [6]
- adult contemporary [4]
- chillwave [4]
- 80s synth-pop revival [4]
- pop-rock / pop-punk (official genre-library names) [7]
- city pop (official genre-library name) [7]
- hyperpop [4]
- MORE (other public word lists): modern pop, glossy pop, top 40 pop, 80s synth-pop, 2000s pop, Y2K pop [BW-genre][LAB][GEN]

INSTRUMENTS & ARRANGEMENT
- synthesizers [1]
- programmed drums [1]
- arpeggiated synths [1]
- 80s gated reverb drums [8]
- four-on-the-floor kick [9]
- sidechained synths / sidechained pads [9]
- supersaw leads [9]
- pulsing 808 bass [4]
- vocal chops [4]
- jangly guitars [1]
- handclaps [4]
- vocoder [1]
- analog synth leads, retro drum machines [4]
- LinnDrum, TR-808, TR-909 drum machines [10]
- Juno-106 thick chord pads, Prophet-5 arpeggio, Minimoog bass [11]
- plucked synth hook [12]
- tambourine [13]
- string arrangements / strings [1]
- soft grand piano, thin strings (ballad) [9]
- MORE (other public word lists): punchy drums, four-on-the-floor pop beat, warm synth bass, round synth bass, piano stabs, bright synths, shimmering arpeggios, finger snaps, jangly electric guitar, nylon guitar, soft synth pads, crisp snap drums, gated snare, layered backing vocals, short intro, big chorus, stripped bridge [GEN][BW-inst][CS]

MOOD & ATMOSPHERE
- euphoric (tested, reliable) [2]
- intimate [1]
- vulnerable [1]
- heartfelt [1]
- cinematic / theatrical [1]
- bittersweet [10]
- nostalgic (tested, reliable) [2]
- futuristic [10]
- upbeat, danceable [10]
- romantic [10]
- driving [10]
- wistful [13]
- dreamy (tested, reliable) [2]
- melancholic (tested, reliable) [2]
- summer vibes [6]
- moody, introspective [6]
- joyful, feel-good [4]
- dancefloor-ready, neon, slick [3]
- MORE (other public word lists): uplifting, infectious, playful, confident, summer-anthem energy, hook-forward, bright, glossy, yearning, hopeful [LAB][GEN][CS]

VOCALS
- female powerhouse vocals with layered harmonies [4]
- breathy female vocals [6]
- airy female lead, stacked harmony [9]
- confident male pop vocal [9]
- male falsetto chorus (note: 'falsetto' tested weak/inconsistent) [2]
- clear vocals, upfront vocals, short repeated vocal hook [10]
- deadpan vocal [10]
- belted chorus / whispered verse [13]
- stacked vocals, layered harmonies, pitch-perfect [1]
- heavily processed: auto-tune, vocoded passages [3]
- polished female vocals [14]
- earnest male tenor [5]
- warm female vocals [13]
- breathy ethereal airy vocals (dream pop) [15]
- MORE (other public word lists): bright female lead vocal, clear and prominent vocals, pop vocals with tight harmonies, breathy soprano, airy male tenor, smooth with falsetto moments, stacked harmonies, double-tracked chorus, pop-produced vocal, intimate verse to belted chorus, chirpy hook, youthful energy, polished and clean, ad-libs in the final chorus [LAB][BW-voice][CS]

PRODUCTION & MIX
- polished production (tested, reliable) [2]
- compressed, punchy drums, bass-heavy [1]
- bright mix, clean production, synthesizer-driven [10]
- sidechain compression, sub-bass and kick ducking [3]
- gated reverb [10]
- tape saturation (tested, reliable) [2]
- lo-fi warmth / bedroom-recording feel [4]
- radio-perfect mix [4]  {judgement word: leave it out}
- wide stereo [13]
- reverb-heavy, wide stereo field, soft transients (dream pop) [15]
- MORE (other public word lists): crystal clear modern production, wide stereo chorus, punchy compressed drums, big reverb on snare, clean low end, polished, bright top end [GEN][LAB][CS]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 夏日流行：lo-fi, orchestral strings, spoken word
- 钢琴慢歌：electronic drums, synth bass, rap
- 短视频用：long intro, slow tempo, guitar solo
- 女声主唱怕串成男声：male vocals（改自 awesome-suno-prompts，CC0）

BPM (source notes)
Ballads 60-80, mid-tempo 90-110, uptempo dance-pop 115-130, high-energy 130-150 (bitwize pop); synth-pop 110-130, classic 118-126 (bitwize synth-pop); dance-pop/electropop 120-128, indie pop 105-120, radio pop 100-124 (site U pop); 'typical range 100-140' (awesome-suno-prompts pop.md)

STRUCTURE（要点）
- 常见骨架：前奏—主歌—预副歌—副歌，走两遍，桥段，末副歌；短视频用途把 hook 放进前 8 秒。[awesome-suno-prompts]
- 主歌 4–8 行、预副歌 2–4 行、副歌 4–6 行，2:30–3:30。[bitwize]
- 副歌每遍逐字相同。
```

来源（方括号编号对应上面每个词后的标记）：[1] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/pop/README.md；[2] https://hookgenius.app/learn/suno-style-tags-guide/；[3] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/electropop/README.md；[4] https://raw.githubusercontent.com/naqashmunir21/awesome-suno-prompts/main/prompts/pop.md；[5] https://hookgenius.app/suno-prompts/；[6] https://musci.io/blog/suno-prompts；[7] https://suno.com/music-library/genres；[8] https://aivideosensei.com/prompts/suno-prompt-library；[9] 第三方提示词站 U（未列网址）；[10] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/synth-pop/README.md；[11] https://hookgenius.app/learn/suno-style-prompt/；[12] https://hookgenius.app/learn/suno-prompt-guide-2026/；[13] https://hookgenius.app/suno-cheat-sheet/；[14] https://roo.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026；[15] https://raw.githubusercontent.com/bitwize-music-studio/claude-ai-music-skills/main/genres/dream-pop/README.md

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Light female soprano, conversational verses, a doubled falsetto line on the hook. Indie pop at 114 BPM with a bouncing eighth-note pulse. A jangly guitar opens, a round synth bass takes over in the pre-chorus, and handclaps only appear in the chorus. Shy, then sure of itself. Slight tape warmth, dry drums, wide backing vocals.

Male tenor, breathy and close, stacked in thirds from the second chorus. Synth-pop at 118 BPM in A minor. A pulsing arpeggio runs throughout, gated snare hits on two and four, and a glassy lead repeats the title melody after each chorus. Cold air, warm centre. Mono bass, wide synths.
```

使用要点：

- 只写 pop 会得到“AI 流行平均值”，并带偏亮偏年轻的人声倾向。写子流派、年代、速度和一件主奏乐器。
- 来源的标签测试称 falsetto 不稳定，layered harmonies 有时只是把人声叠一遍，whispered vocals 会拉低全曲能量，intimate 可能只被读成小声。
- 副歌每遍逐字相同。互相矛盾的人声词（whispered 加 anthemic belt）会把人声弄糊。
- 首个副歌尽早出现。短视频用途把 hook 放进前 8 秒。
