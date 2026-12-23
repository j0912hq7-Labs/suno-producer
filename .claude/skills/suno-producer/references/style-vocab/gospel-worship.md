# 福音与敬拜 Gospel / Worship

> 词条是流派名、乐器名和常用短语。没有写明许可的资料里，较长的说法已经用自己的话改写；方括号写明这个用法在哪份公开资料里见到。花括号里的提醒是本 skill 加的：`{judgement word}` 表示这一条里有 radio-ready 这类评价词，`{negation}` 表示里面有 no X 这类否定，`{artist or brand name}` 表示里面有艺人或品牌名。按 `suno-prompting.md` 的规则，这三类都不要搬进 Style 框。标了 CC0 来源的示例提示词是别人的写法，里面的 `Key: ...` 和评价词不代表本 skill 的写法。
> 这些词不要写进 Style（`ai-defaults.md` P1；`creative/arrangement-roles.md`）：anthemic、soaring、radio-ready、catchy、singalong、emotional masterpiece、lush strings、key change up（末遍升 key）。可用词里原有的这几个词已删去或改写成物理描述；要“大副歌”，写清加了哪件乐器、换了什么音区。
> 标“站 A”的出处是一家第三方 API 站的公开教程文字，“站 C”是一家非官方中文站；都不列网址，本 skill 不使用、不集成任何第三方 Suno API。

```text
GENRE TAGS
- traditional Black gospel / old-school gospel / 1970s gospel [1]
- gospel shout, church praise break [1]
- contemporary gospel / urban contemporary gospel / gospel R&B / contemporary gospel anthem / modern gospel pop [1]
- mass gospel choir / a cappella gospel choir / gospel choir praise / gospel choir hymn [1]
- modern praise and worship / worship anthem / acoustic worship / upbeat praise / spontaneous worship [1]
- southern gospel quartet / bluegrass gospel / country gospel [1]
- Slow soul-gospel testimony, 12/8 feel [1]
- gospel ballad / uptempo gospel / gospel-soul / a cappella gospel [2]
- gospel ballad, church organ, choir harmonies [3]
- contemporary worship / worship pop / worship anthem / acoustic worship ballad / modern worship / instrumental worship [4]
- Contemporary worship, heartfelt congregation-style vocals [5]
- gospel-influenced worship / trap gospel [6]
- Gospel soul / Gospel blues [7]
- christian pop / christian lo-fi / christian a cappella / gospel rap / vintage gospel / classic praise / coptic hymn / spirituals [8]
- Gospel Choir, Soulful, Hip-Hop fusion, organ samples, chopped vocals [8]
- ambient worship / apostolic worship [9]

INSTRUMENTS & ARRANGEMENT
- swelling Hammond B3 organ / Hammond and Leslie / fast organ runs / soft organ pad (put the organ first in the list, later items get lost) [1]
- gospel piano / grand piano / big piano chords / neo-soul keys [1]
- Hammond organ swells / Hammond organ riffs / Hammond organ pad [2]
- handclaps and tambourine, upright bass [2]
- brushed drums, upright piano / brass stabs, walking bass / electric piano, snapping snare, warm bass [2]
- foot stomps for rhythm, no instruments (a cappella) [10]  {negation: say it positively, put the unwanted thing in Exclude}
- kick-and-clap pulse, bass guitar [2]
- ambient electric guitar swells / ambient pads / floor-tom build / fingerpicked guitar [1]
- Electric Guitar (dotted 8th note delay), Synth Pads, Acoustic Drums (CCM) [8]
- piano, acoustic guitar strums, soft kick, warm bass, electric guitar with delay, strings, soft pads [4]
- honky-tonk piano / banjo, mandolin / pedal steel (southern) [1]
- church organ, choir harmonies [3]
- hammond organ, call-and-response [11]
- Hammond B3 organ, gospel piano, full choir harmonies, bass, live drums [6]
- piano swells, ambient guitar, full kit enters at the chorus [5]
- programmed and live drums, R&B bass [1]

MOOD & ATMOSPHERE
- uplifting / joyful / tender / reflective / triumphant / reverent [2]
- joyful and triumphant / reverent, then jubilant / ecstatic / prayerful [1]
- heartfelt / intimate / meditative / energetic [1]
- reverent, choir climbs an octave [1]
- hopeful (one mood per prompt) [4]
- uplifting emotional climax [3]
- uplifting major-key energy / uplifting spiritual energy [7]
- Soul-stirring / Anointed / Powerful [8]
- spiritual, emotional, understated (background) [6]
- solemn (cathedral choir) [10]
- hopeful (children's choir) [10]
- Sacred [12]
- analog warmth (1970s gospel) [1]
- polished / modern and heartfelt [1]
- spiritual power, ancient, monumental (epic choir) [13]

VOCALS
- call-and-response choir / choir answers the lead (describe size and role, leave real choir names out) [2]  {negation: say it positively, put the unwanted thing in Exclude}
- raspy lead voice, soft choir backing vocals / breathy lead voice, choir harmonies on chorus / choir shouts / layered choir voices [2]
- fiery female lead, shouted choir replies [1]
- female lead, plain first, then runs and growls, trio oohs [1]
- full SATB choir, tight voicing, soloist and choir trade / ad-libbing soloist [1]
- wide bass-to-soprano spread (a cappella) / soprano lead / strong female lead, dense choir [1]
- congregational backing vocals / intimate breathy female lead / improvised female vocal (spontaneous worship) [1]
- male quartet, low bass anchor / tenor lead / high lonesome lead / weathered male lead [1]
- congregational chorus, layered voices, stays in a congregation range / single warm lead voice / small group unison [4]
- powerful lead tenor / mass choir / soft choir hum / choir sustained note [6]
- soulful lead vocal [3]
- Gospel Singing: melisma, call and response, soulful [12]
- [Lead] / give every other line a [Choir] tag; a [Choir]-only section right before the last chorus [1]
- Worship Leader / Quartet / Backing Choir / diva vocals [8]

PRODUCTION & MIX
- live room sound, loose drum feel, ad-libs, analog warmth (avoid 'pristine', 'crystal-clear', 'flawless' = sterile) [1]
- raw forward lead vocal, live choir behind, claps left, tambourine right, wide organ [1]
- dry close lead (verse), plate only on held notes, width saved for the last chorus [1]
- warm room reverb / wide room reverb [2]
- hall reverb, slow build / high ceiling reverb [10]
- warm mix / bright mix / wide mix / spacious mix / minimal reverb / wetter, wider chorus [4]
- polished professional production / quiet start, full-choir ending [6]  {judgement word: leave it out}
- Cathedral: long reverb tail, sacred, spacious [12]
- 有人在 v6 上用的设置：Variety 关，Weirdness 约 20，Style Influence 约 75 [1]

EXCLUDE（本项目自写；v6 起在 Exclude 框里写裸词，一次挑 2–4 个）
- 传统、原声福音：synths, electronic drums, auto-tune
- 独唱见证型，不要大合唱铺满：mass choir, rap, trap hi-hats
- 敬拜慢歌怕变成体育场摇滚：distorted guitar, stadium drums, EDM drop

BPM (source notes)
Traditional 66–88, shout 128–150, contemporary 76–110, choir 64–124, praise & worship 60–120, southern 68–132 (site U, V5/V6). Lyro gospel examples 66–116; worship 70–130 (reflective 70–90, full-band 110–125); choir 60–90 reverent / 90–110 build / 130–160 epic (lyromusic). mixmasterai 70–120 (G major examples). hookgenius 88–92. roo contemporary gospel 76.

STRUCTURE（要点）
- 传统型：领唱一句、合唱短短应三四个词；后段进 vamp，反复一句并让领唱即兴。
- 敬拜型：主歌只留一两件乐器和贴耳人声，副歌乐队和叠唱进来，桥段先抽掉再垒起来，结尾留一个长和弦。
- 升调只当强提示用（`form-catalog.md` 的 F22），不写进 Style。
```

来源（方括号编号对应上面每个词后的标记）：[1] 第三方提示词站 U（未列网址）；[2] https://lyromusic.com/prompts/gospel；[3] https://note.com/2525family/n/n548d7325c993?hl=en；[4] https://lyromusic.com/prompts/worship-song；[5] https://suno.bi/prompts/suno；[6] https://www.mixmasterai.co/suno-prompts/gospel；[7] https://hookgenius.app/suno-prompts/；[8] https://sunoprompt.com/music-style-genre/religious-gospel-music-genre；[9] https://sunoprompt.com/music-style-genre/ambient-music-genre；[10] https://lyromusic.com/prompts/choir；[11] 站 A；[12] 站 A；[13] https://hookgenius.app/learn/suno-epic-cinematic-prompts/

示例提示词（本项目自写，按五句写：人声 → 流派与律动 → 乐器 → 情绪 → 制作）：

```text
Powerful female lead with a small choir answering in short phrases, from a near-spoken first verse to full-voiced ad-libs in the vamp. Traditional gospel at 92 BPM in 6/8 with a deep swing. Hammond organ leads and an upright piano rolls under it, bass walks into every chorus, claps on two and four. Grateful and rising. Live church room, loose drums.

Gentle male tenor, one voice at first, three-part harmony from the second chorus. Acoustic worship ballad at 72 BPM. Felt piano holds the chords, a soft pad sits far behind, and brushed drums enter only in the bridge. Quiet trust that opens slowly. Natural hall, vocal dry in front.
```

使用要点：

- 控制在 6–7 个描述词。先写 organ 并与 piano 配对，否则 organ 可能被丢。
- 不写真实唱诗班名、教派和经文原句。
- 避免 pristine、crystal-clear、flawless，会显得无菌。写 live room、loose drum feel。
- 领唱与合唱的应答要写清规模和角色。
