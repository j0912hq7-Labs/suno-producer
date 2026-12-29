<h3 align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/hero-zh-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/hero-zh-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/hero-zh-light.avif"><img width="100%" src="readme/hero-zh-light.webp" alt="几秒就能生成发行级的音乐：标题立在一池会动的金属液体后面"></picture></a></h3>

<p align="center">你说一句想要什么，它写方案、写歌词、写提示词，交给 Suno 生成，<br>再在你的电脑上混音、母带、检查、打包。</p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-site-zh-dark.svg"><img height="40" src="readme/go-site-zh-light.svg" alt="打开官网"></picture></a>&nbsp;&nbsp;<a href="#install"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-install-zh-dark.svg"><img height="40" src="readme/go-install-zh-light.svg" alt="三步装好"></picture></a></p>

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-zh-on-dark.svg"><img height="30" src="readme/lang-zh-on-light.svg" alt="中文"></picture>&nbsp;<a href="README.en.md"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-en-off-dark.svg"><img height="30" src="readme/lang-en-off-light.svg" alt="English"></picture></a>&nbsp;<a href="README.ko.md"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/lang-ko-off-dark.svg"><img height="30" src="readme/lang-ko-off-light.svg" alt="한국어"></picture></a></p>

<p align="center"><sub><a href="LICENSE">MIT（仅限作者原创部分）</a> · <a href="NOTICE.md">许可范围与第三方声明</a></sub></p>

<p align="center"><sub>“几秒”指 Suno 生成那一步，快慢看它当时的队列。后期在你自己的电脑上做，另外算时间：2&nbsp;分&nbsp;57&nbsp;秒 的歌，在作者的电脑上出母带用了 1&nbsp;分&nbsp;13&nbsp;秒，连伴奏升级一起重混用了 4&nbsp;分&nbsp;48&nbsp;秒。“发行级”指响度、真峰值这些量得出来的指标，好不好听，你的耳朵说了算。</sub></p>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/think-zh-dark.svg"><img width="846" src="readme/think-zh-light.svg" alt="想 · 它替你多想几步"></picture></h3>

直接对着 Suno 写提示词，出什么多半看运气。suno-producer 把唱片公司的流程写成规则和脚本，由 Claude 一步步照着做。

<p align="center"><picture><source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="readme/flow-zh-dark-s.svg"><source media="(max-width: 600px)" srcset="readme/flow-zh-light-s.svg"><source media="(prefers-color-scheme: dark)" srcset="readme/flow-zh-dark.svg"><img width="846" src="readme/flow-zh-light.svg" alt="一首歌走过的八步：说一句，定方案，写提示词，生成，拆开，修好，合回去，量一遍"></picture></p>

- **先挑写法，再动笔**　2517 条具体的写法，66 份流派档案，先挑一组再写，每个选择都有理由。
- **每首都不一样**　有一本账，记着你最近的歌用过什么。撞得太多，它自己换。
- **交之前先查一遍**　字数、括号、押韵、句长、艺人名、打架的词，有问题先改。生成以后再对一遍，看 Suno 照做了几成。
- **歌词先说人话**　每一句先说得通，再去配拍子。中文、英文、韩文、日文都有押韵和音节检查。
- **一次只改一处**　从破坏最小的改法开始，最多三轮。每一版都留着，能退回去。
- **成品一次交齐**　整曲、伴奏、人声、分轨、MIDI、乐谱，还有 REAPER 工程。

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/write-zh-dark.svg"><img width="846" src="readme/write-zh-light.svg" alt="写 · 一句话，长成整张提示词"></picture></h3>

风格、歌词、段落标签、要避开的东西，一次写好。它从一座“原子”库里挑写法：一个原子就是一条具体的写法，分成能量、曲式、和声、歌词等十类，一共 2517 个。大多还标着“待验证”，要靠一首首歌听过来才能确认。

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#write"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/record-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/record-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/record-light.avif"><img width="100%" src="readme/record-light.webp" alt="由提示词排成的唱片散开，落成 2517 滴金属排出的十列柱子，再旋回一张手绘唱片，最后刷成金属"></picture></a></p>

<details>
<summary><b>看一个例子</b></summary>
<br>

你说的是：

> 写一首深夜开车回家的歌，男声，别太伤感。

它交给 Suno 的（节选）：

**风格**

```text
Warm clean tenor, close and dry in the verse, opening into stacked falsetto in the hook.
Alternative R&B at 92 BPM in A minor, a laid-back half-time pocket.
A muted guitar figure answers each line; sub bass holds back until the chorus.
Yearning at first, wide awake by the end.
Dry front-room vocal, long plate tail on the last word.
```

**歌词**

```text
[Verse 1 - close and dry, guitar answers]
便利店的灯照着半条街
我把车窗摇下来一点
后座还放着你借的伞
导航说再走七分钟

[Chorus - open, stacked falsetto, sub bass in]
慢一点开 慢一点开
天亮之前都不算晚
慢一点开 慢一点开
这条路我还想再看
```

想从音乐而不是文字开始也行：它能把和弦、旋律写成 MIDI，再交给 Suno 起歌。

</details>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/split-zh-dark.svg"><img width="846" src="readme/split-zh-light.svg" alt="拆 · 一首歌，一层层拆开"></picture></h3>

分轨从 Suno 取，有几条看这首歌；没有的话，装上分离工具在你的电脑上拆。还能扒成 MIDI，出主旋律谱、鼓谱、六线谱和总谱。

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#split"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/strands-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/strands-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/strands-light.avif"><img width="100%" src="readme/strands-light.webp" alt="一根金属丝分成七根，鼓成人声、鼓、贝斯、吉他、键盘、弦乐、效果七条波形，播放一遍，又合成一根"></picture></a></p>

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/fix-zh-dark.svg"><img width="846" src="readme/fix-zh-light.svg" alt="修 · 看得见里面，才修得准"></picture></h3>

先量，再动手。齿音、气口、低频打架、高频发闷，越了线才处理；处理完再量，变差了就退回去。66 个效果器，304 条处理规则（213 条能直接跑），都在你自己的电脑上，不上传任何地方。

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#fix"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/lens-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/lens-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/lens-light.avif"><img width="100%" src="readme/lens-light.webp" alt="一面透镜在金属唱片上移动，照出里面一圈圈的声轨"></picture></a></p>

跟 Claude 说一声就行。想自己敲命令，先把歌导入、选定，再跑这一条：

```powershell
.\.venv\Scripts\python.exe .claude\skills\suno-producer\scripts\sp.py post "歌名" --upgrade
```

<details>
<summary><b>后期的每一步</b></summary>
<br>

- **先量**　响度、真峰值、动态、频段平衡、齿音、气口、削波。没越线的地方不碰。 `post`
- **修人声**　去齿音、压共振、拉平音量、压缩、均衡、混响、延迟、合成和声。修音默认不开。 `post`
- **升级伴奏**　加固低音、叠鼓、用采样乐器重演、补高频。每一层都能单独开关。 `post`
- **混音和母带**　主版本 −14.0 LUFS，真峰值不超过 −1.0 dBTP。采样率按实测来，不重采样。 `post`
- **验收**　编码后的真峰值、折单声道、手机小喇叭、按各平台规则推算的回放响度，逐项写进报告。 `gates`
- **扒带扒谱**　每轨一份 MIDI，加上主旋律谱、鼓谱、贝斯谱、键盘谱、六线谱、和弦谱、简谱和总谱。 `notes` `score`
- **打包**　WAV、FLAC、MP3、M4A、带时间轴的歌词、留和声的伴奏、30 秒和 60 秒片段。 `deliver`

新版和原版拉到一样响再比。数字变差了，它会建议你留原版；两版都给你。没法用数字验收的那几步，报告里会标出来，留给你听。

</details>

已经有一首歌，只想试试后期？<a href="INSTALL.md"><b>INSTALL.md</b></a> 里有从一个 WAV 开始的完整步骤。

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/news-zh-dark.svg"><img width="846" src="readme/news-zh-light.svg" alt="新 · 后期，整套换新"></picture></h3>

拆轨、扒谱、和弦、修音，都换了更准的做法。前后用的是同一套题，都有标准答案。

<p align="center"><picture><source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="readme/rise-zh-dark-s.svg"><source media="(max-width: 600px)" srcset="readme/rise-zh-light-s.svg"><source media="(prefers-color-scheme: dark)" srcset="readme/rise-zh-dark.svg"><img width="846" src="readme/rise-zh-light.svg" alt="升级前后的成绩：拆出四轨 9.8 → 11.7 dB；扒谱 0.68 → 0.94；认和弦 0.72 → 0.92；修音 42.5 → 14.6 音分；分轨接缝 56 → 0 处"></picture></p>

新加的效果点名才用：主唱和声拆开、去混响、闪光混响、哇音、加速版、放慢版。

<br>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/together-zh-dark.svg"><img width="846" src="readme/together-zh-light.svg" alt="一起 · 这一块，留给大家"></picture></h3>

本地后期是最新的部分。默认数值先定下了，还需要更多人拿自己的歌听过，才知道准不准。不会写代码也能帮上忙。

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#together"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="readme/wedge-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="readme/wedge-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="readme/wedge-light.avif"><img width="100%" src="readme/wedge-light.webp" alt="一张金属唱片裂开一块，缺口里还是手绘的草图，又慢慢合上"></picture></a></p>

- **听一听**　拿你自己的歌跑一遍，把两版放在一样响的位置比，说说选哪个、哪一秒不对。
- **给个数**　你手上有某个流派的成品，告诉我们它的响度和频段平衡。只要数字，不要音频。
- **加一种声音**　新的效果器、可以放心用的采样乐器，或者你熟悉的流派该怎么处理人声。
- **对一对谱**　拿你知道答案的歌试试扒谱，看哪种乐器错得多。
- **装一装**　每台电脑都不一样，装不上也请说一声。macOS 和 Linux 还没有安装器。

怎么改代码、怎么测，写在 <a href="CONTRIBUTING.md"><b>CONTRIBUTING.md</b></a>。

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-issue-zh-dark.svg"><img height="40" src="readme/go-issue-zh-light.svg" alt="说说你的想法"></picture></a></p>

<br>

<a id="install"></a>

<h3><picture><source media="(prefers-color-scheme: dark)" srcset="readme/start-zh-dark.svg"><img width="846" src="readme/start-zh-light.svg" alt="开始 · 装好，然后说一句话"></picture></h3>

1. **放到你的电脑上**\
   点右上角绿色的 Code，选 Download ZIP，解压；或者 `git clone`。
2. **双击 `install.cmd`**\
   要下载什么、从哪来、多大，先列出来问你。程序和工具都装在这个文件夹里，不改系统，不要管理员权限。
3. **说一句话**\
   在这个文件夹里打开 Claude Code，说“做一首歌，先给我看方案和歌词，暂时不要花积分”。看过满意，再让它生成。

需要 64 位的 Windows 10 或 11、Claude Code、Git for Windows 和一个你自己的 Suno 账号。最新的旗舰模型、WAV 下载和商用，要 Suno 付费套餐，以它的条款为准。Max Mode 默认打开，积分翻倍，不想开就跟它说一声。

怎么连上 Suno、第一次做歌怎么走、拆分和扒谱要另装什么，都写在 <a href="INSTALL.md"><b>INSTALL.md</b></a>。

<details>
<summary><b>测过的和没测过的</b></summary>
<br>

- 只在 Windows 11 上跑过。没有独立显卡的电脑跑整首歌、说唱扒谱、男女对唱拆分，还没测过。
- 后期的阈值都是待确认的假设，自动扒谱是草稿。
- 在浏览器里替你填表、核对是在真的页面上测过的，自动点创建只在仿真页面上测过；Suno 改版时，脚本可能要跟着改。
- 浏览器代操作是否符合 Suno 的条款没有定论。介意的话，用官方 MCP，或者照着它写好的卡片自己粘贴。

</details>

<br>

<p align="center">做歌时遇到问题，在 Issues 里说，或者从我的主页加微信。中文、英文、韩文都行。</p>

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-issue-zh-dark.svg"><img height="40" src="readme/go-issue-zh-light.svg" alt="说说你的想法"></picture></a>&nbsp;&nbsp;<a href="https://j0912hq7-labs.github.io/j0912hq7-Labs/#contact"><picture><source media="(prefers-color-scheme: dark)" srcset="readme/go-me-zh-dark.svg"><img height="40" src="readme/go-me-zh-light.svg" alt="我的主页"></picture></a></p>

<br>

## 版权与许可

[MIT 许可证](LICENSE) 仅适用于 j0912hq7-Labs 享有版权且可单独授权的原创部分。第三方内容沿用各自的原许可和署名要求。使用 Suno 生成的歌曲时，适用你所选套餐和 Suno 的相关条款。详见 [许可范围与第三方声明](NOTICE.md)。

<p align="center"><sub>独立项目，与 Suno 没有从属或合作关系。画面里的金属是用程序算出来的，七条波形取自一首真的歌。</sub></p>
