# Exclude 目录（v6）

> 位置：Advanced 模式 ▸ More Options ▸ Exclude styles，上限 1000 字符。官方只说“填你不想要的东西（乐器等）”，没有给语法。官方的例子是裸词：排除 `male vocals`，歌曲页显示成 `-piano`。减号只是显示方式，不要自己输入。
> 排除只是降低概率。它压不过 Style 的暗示，也不保证每条 clip 都生效。Variety 会改写 Style，但不会动 Exclude。

## 规则
1. 写裸词，逗号分隔，不写句子。2–4 项是经验值，各家建议从 1–3 到 5–6 不等，都没有对照测试；超过 4 项预检会提醒。
2. 不要排除 Style 里要求或暗示的东西。Style 写 brushed snare 时排除 `heavy drums`，不排除 `drums`；要无词合唱时排除 `sung lyrics`，不排除 `vocals`。
3. 说出你听到的具体泄漏（hi-hats、808），比排除一个大流派准。排除整个流派会连带它的乐器一起压低。
4. 模式是“对面车道”：对面流派的鼓、对面的人声处理、对面车道的乐器。
5. 前奏、结尾、长度先用 Style 的正面描述和标签解决，Exclude 只做辅助。
6. 情绪和含糊的词（bad sound、low quality）基本无效。
7. 没有要排除的：正文留空，在 `suno-input.md` 的 Exclude 小节加一行只写 `exclude: none` 的 HTML 注释。
8. **不要排除 tonal、key 这类调性词。** 社区的一组对照实验里，用无调性（十二音）写法的提示词，四条成品只有 0:19–0:48；微分音写法同样变短，加上明确的调号也没保住时长【社区，有音频证据：danlex suno-lab 的 v130、v132】。排除调性词有把生成推向无调性的风险【补充，推论，未单独测】。同理，不排除曲风身份要的东西（`creative/genre-identity/<曲风>.md` 第 3 行）。

## 按要防的失控选
```text
unwanted group vocals ........ choir, crowd vocals, gang vocals, backing vocals, layered vocals, call-and-response
unwanted vocal processing .... autotune, vocoder, heavy reverb, distorted vocals
unwanted sections ............ rap verse, spoken intro, EDM drop, guitar solo, long intro, fade out, extended outro
wrong vocal identity ......... male vocals | female vocals | youthful or breathy vocals | generic polished pop vocal
wrong texture ................ synths, electric guitar, live drums, orchestral strings, 808, trap hi-hats
humming or vocal intro ....... humming, vocal intro, spoken intro, ad-libs（还有就换成 ooh vocals, wordless vocals, whispered intro；v5 时期的社区说法）
instrumental track ........... vocals, singing            (plus an empty Lyrics box: the Create form has no Instrumental toggle, checked 2026-11-12)
```

## 按流派的默认值（来源自己成对给出的清单，没有逐条实测）
```text
bedroom pop ................. belting, EDM drop, rap verse
80s synth-pop ............... trap hi-hats, autotune, modern 808
pop ballad .................. rap, heavy drums, autotune            [S]
big pop ballad .............. rap, autotune, lo-fi texture          [Mv]
2000s pop-punk .............. synths, slow ballad, growled vocals
grunge ...................... polished pop production, synths, falsetto
melodic metalcore ........... acoustic guitar, pop drums, rap
melodic house ............... rap verses, acoustic guitar, dubstep wobble
dark techno (instrumental) .. vocals, singing, piano, bright pop synths
melodic trap ................ live drums, acoustic guitar, choir, cheerful pop
90s boom bap ................ autotune, 808 slides, synth pads, trap hi-hats
indie folk .................. electric guitar, heavy drums, polished pop
modern country .............. rap, synths, autotune
late-90s R&B ................ trap hi-hats, distorted bass, rap verse
neo-soul .................... autotune, EDM synths, 808
smoky jazz ballad ........... autotune, falsetto, modern pop drums  [Mv]
cinematic trailer ........... pop drums, rap, sung lyrics
fantasy orchestral .......... drum kit, electric guitar, vocals
lo-fi background (instr.) ... vocals, singing, loud drops, sudden changes  [Mu]
K-pop ....................... acoustic, slow ballad                 [S]
Mandopop ballad ............. rap, autotune, EDM drop               [derived from the pop ballad and bedroom pop lines; untested]
amapiano .................... four-on-the-floor kick, marimba         [Aw]
drift phonk ................. long intro, clean vocals                [Aw]
Jersey club ................. trap hi-hats, long reverb tails, slow pads  [Aw]
regional Mexican ............ clean electric guitar, drum kit, synth leads  [Aw]
Cantopop electropop ......... harsh autotune, English rap             [Cb]
cinematic ambient ........... trailer hits, cymbal swells             [Cb]
```
没有标记的行来自 MeriaApp 的 v6 流派套件（CC BY 4.0，取了其中要排除的词，按本表重排）；[Mv] 是同一仓库的人声条目，[Mu] 是用途套件，[S] 来自 suno.bi；[Aw] 由 awesome-suno-prompts（CC0）、[Cb] 由 suno-v6-cookbook（CC BY 4.0）里“要避开的”改写成裸词（2026-12-22），没有实测。没有中文来源把提示词和排除清单成对给出，所以 Mandopop 一行是推导的。

## 按问题的配方
| 问题 | Style 里加 | Exclude |
|---|---|---|
| 过早淡出 | decisive ending, resolved final chord, short instrumental tail | fade-out, unresolved ending, extended outro |
| 开头有哼唱或念白 | 写清楚开头：the song opens on the first sung line | humming, vocal intro, spoken intro, ad-libs |
| 摇滚味混进流行 | 具体的流行配器 | distorted electric guitar, arena-rock drums |
| EDM 味混进抒情 | 具体的原声配器 | EDM, drops, festival, big room |
| 要纯吉他加人声 | fingerstyle acoustic guitar as the only accompaniment | drums, percussion；还出现就再加 bass，然后 strings, pads |
| 无鼓 | beatless, rubato，再点名一件持续音乐器 | drums, percussion, kick, snare, hi-hats（5 项，预检会提醒，可以删到 4 项） |

## 来源
- 官方：https://help.suno.com/en/articles/3161921 ；https://suno.com/release-notes/exclude-styles
- v6 套件清单：https://github.com/MeriaApp/suno-prompt-guide （data/kits.json）；https://suno.bi/en/blog/suno-prompt-tips-guide ；https://roo.beehiiv.com/p/best-suno-prompts-v6
- 规则与配方：https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/main/reference/suno/best-practices.md ；https://tinystudio.fm/guides/exclude-styles-cookbook/ ；https://diyai.io/ai-tools/audio-generation/suno-exclude-styles/ ；第三方提示词站 U（未列网址） ；https://github.com/mttkllr/suno-field-guide
- Variety 不改 Exclude：https://hookgenius.app/learn/suno-v6-guide/
- 无调性写法成品极短：danlex/suno-lab 的实验记录（仓库没有许可证，只引结论）
