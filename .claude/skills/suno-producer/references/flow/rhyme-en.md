# 英语的重音、行长与韵（U5）

> 用途：写英语歌词时数行长、对齐重音、选韵。韵型配情绪和现成韵对在 `creative/lyric-craft.md` 第 6.1、6.4 节，本文件补 flow 这一侧。
> 证据等级同 `flow-design.md`。`status: assumption`（2026-11-17）。

## 1. 数重音，不数总音节
- 英语一行“多长”看重读音节的个数，轻音节可以多一两个，挤进同一拍【社区：lw-english §3】。
- 分节歌每段相应的行，重音拍要对齐：主歌一第二行有四个重音，主歌二第二行也是四个。
- brief 的音步写“几个重音 + 落在哪”，例如 `主歌音步：4 重音，弱起，行尾落名词`。flow 表的“每行长度”写重音数。
- 重读音节落在强拍上；行尾落在名词和动词上，不落在 the、of、and 上。错位会让词听着别扭，甚至改了意思。
- 重音是词自带的，不能选（record 名词、动词重音不同）：先标重音，再对拍。

## 2. 句长是油门和刹车
- 短句加密韵会加速；长句加疏韵会刹车【社区：lw-english §5.2】。副歌要更短或重音更密（`flow-design.md` 第 1 节），英语里多半是短句加密韵。
- 一行一个乐句、一口气。跨行（enjambment）是有意的推进手段，不是默认；流行副歌先保第一遍能听懂。
- 长音配长元音：拖长的字要经得起拉（go、away、night），短促闭元音加塞音结尾（bit、stop）拖不住。

## 3. 韵
- 完全韵、近韵、只押元音、不押，四种韵型的情绪见 lyric-craft.md 第 6.1 节。
- 现成韵对（fire / desire、heart / apart、eyes / realize、forever / together）先写出来、划掉，再从近韵和元音韵里找。

## 4. lint 的口径
- **音节估计**：移植自 rhymewright 的正则（MIT），对单词数元音组、扣掉不发音的 e 和 -es、-ed。只是估计，用来抓“两行唱不进同一条旋律”。
- **配对行**：每段第 1–2、3–4……行，音节数差 ≥4 报 WARN。数重音再核一遍：重音对齐、只是轻音节多了，可以留。
- **Suno 高频词**：`creative/cliche-en.txt` 末尾的 suno- 簇（neon、echo、ghost、silver、shadow、whisper、crystal、velvet、ember、silhouette、void），歌词正文命中 3 簇以上报 WARN。这些词在 Style 里当音色词是正常的，只查歌词。
- **全大写**：偏向喊，超过一行报 WARN。

## 5. 去 AI 味（英语）
- 三连排比（We rise, we fight, we shine）。
- 否定式平行（not X, not Y, but Z）。
- 泛化的励志结尾（we will rise again、never give up）。
- Suno 高频意象词（第 4 节）。

## 来源
- 工具包 `05-多语种歌词\lw-english\SKILL.md` §1、§3、§4.4、§5（jtydhr88，MIT）：重读配重拍、数重音、长音节配长音符、短语长度是油门和刹车。其中引用的教材原句没有搬。
- Heisreason rhymewright（MIT，© 2026 Heisreason）`services\sunoFormat.ts` 第 88–117 行：音节估计，移植进 `lyric_lint.py` 的 `en_syllables`。
- fridzema（MIT）的英文 AI 腔条目：三连排比、否定式平行、泛化励志结尾，只取条目名，用自己的话写。
- `creative/cliche-en.txt` 的 suno- 簇（bitwize best-practices Token Biases，CC0-1.0）。
