<h3 align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/title-zh-dark.svg"><img width="846" src="docs/readme/title-zh-light.svg" alt="几秒就能生成发行级的音乐"></picture></a></h3>

<p align="center">你说一句想要什么，它写方案、写歌词、写提示词，交给 Suno 生成，<br>再在你自己的电脑上混音、母带、检查、打包。</p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-site-zh-dark.svg"><img height="40" src="docs/readme/go-site-zh-light.svg" alt="打开官网"></picture></a>&nbsp;&nbsp;<a href="#install"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-install-zh-dark.svg"><img height="40" src="docs/readme/go-install-zh-light.svg" alt="三步装好"></picture></a></p>

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/lang-zh-on-dark.svg"><img height="30" src="docs/readme/lang-zh-on-light.svg" alt="中文"></picture>&nbsp;<a href="README.en.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/lang-en-off-dark.svg"><img height="30" src="docs/readme/lang-en-off-light.svg" alt="English"></picture></a>&nbsp;<a href="README.ko.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/lang-ko-off-dark.svg"><img height="30" src="docs/readme/lang-ko-off-light.svg" alt="한국어"></picture></a></p>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/hero-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/hero-light.avif"><img width="100%" src="docs/readme/hero-light.webp" alt="一盘液态金属荡开波纹，沉降成一张唱片，又化开"></picture></a></p>

<p align="center"><sub>“几秒”说的是 Suno 生成那一步，快慢看它当时的队列。本地后期另算：在作者的电脑上，45 秒的歌出母带 13.9 秒，连伴奏升级一起重混 39.7 秒；3 分钟的歌大约要 8 到 10 分钟。<br>“发行级”指响度、真峰值这些能量出来的技术指标，好不好听还是你的耳朵说了算。要商用，请用 Suno 付费套餐里的官方下载，以它的条款为准。</sub></p>

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/why-zh-dark.svg"><img width="846" src="docs/readme/why-zh-light.svg" alt="它替你多想了几步"></picture></h3>

<p align="center">直接对着 Suno 写提示词，出什么多半看运气。suno-producer 把唱片公司的流程写成了规则和脚本，由 Claude 一步步照着做。</p>

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/flow-zh-dark.svg"><img width="846" src="docs/readme/flow-zh-light.svg" alt="一首歌走过的八步：说一句，定方案，写提示词，生成，拆开，修好，合回去，量一遍"></picture></p>

| 平时自己写 | 交给 suno-producer |
| :--- | :--- |
| 写“好听的 R&B”，然后抽卡 | 库里有 <b>2517 条具体的写法</b>，我们叫它“原子”，分成能量、曲式、和声、歌词、旋律、制作、节奏、音色、人声、织体十类。先挑一组再动笔，另有 <b>66 份流派档案</b>，每个选择都写明理由 |
| 做着做着，每首都像上一首 | 有一本账，记着你最近的歌用过什么。撞得太多，它自己换 |
| 提示词写了一大段，Suno 没照做 | 提交之前先查字数、括号、押韵、每句的长短、艺人名、互相打架的词，查出问题就改，改好再交。生成之后再对一遍，看它照做了几成 |
| 歌词为了押韵，说不成人话 | 先让每一句说得通，再去配拍子。中文、英文、韩文、日文各有押韵和音节检查 |
| 在网页上一格一格地粘贴 | 连着 Suno 官方 MCP 就直接提交；没连，就在浏览器里替你填好，逐格核对，创建只点一次 |
| 听着不对，整首重来 | 一次只改一处，从破坏最小的改法开始，最多三轮。每一版都留着，能退回去 |
| 下载了一堆分轨，不知道拿来干什么 | 一条命令混音、母带、验收，交出整曲、伴奏、人声、分轨和 REAPER 工程 |

<p align="center"><sub>原子库里几乎每一条都还标着“待验证”：它们来自资料和推断，要靠一首首歌听过来才能确认。</sub></p>

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/write-zh-dark.svg"><img width="846" src="docs/readme/write-zh-light.svg" alt="一句话，长成整张提示词"></picture></h3>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#write"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/write-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/write-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/write-light.avif"><img width="86%" src="docs/readme/write-light.webp" alt="由提示词排成的唱片散成像素，变成 2517 个点组成的十列柱子，再旋回一张手绘唱片，最后刷成金属"></picture></a></p>

<p align="center">风格、歌词、段落标签、要避开的东西，一次写好。下面是一个示例，你说的是：</p>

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

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/post-zh-dark.svg"><img width="846" src="docs/readme/post-zh-light.svg" alt="后期也在本地做完"></picture></h3>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#split"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/post-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/post-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/post-light.avif"><img width="86%" src="docs/readme/post-light.webp" alt="唱片炸成粒子，落成人声、鼓、贝斯、吉他、键盘、弦乐、效果七条波形，再旋回唱片，透出里面的声轨，最后合拢"></picture></a></p>

<p align="center">歌生成以后，修好、合回去、量一遍，全在你自己的电脑上，不上传任何地方。<br>直接跟 Claude 说就行；想自己敲命令，先把歌导入、选定，再跑这一条，它包办表里的前四步：</p>

```powershell
.\.venv\Scripts\python.exe .claude\skills\suno-producer\scripts\sp.py post "歌名" --upgrade
```

| 这一步 | 它做什么 | 命令 |
| :--- | :--- | :--- |
| <b>先量</b> | 响度、真峰值、动态、频段平衡、齿音、气口、削波。没越线的地方不碰 | `post` |
| <b>修人声</b> | 去齿音、压共振、拉平音量、压缩、均衡、混响、延迟、合成和声。修音默认不开 | `post` |
| <b>升级伴奏</b> | 加固低音、叠鼓、用采样乐器重演、补高频。每一层都能单独开关 | `post` |
| <b>混音和母带</b> | 主版本 −14.0 LUFS，真峰值不超过 −1.0 dBTP。采样率按实测来，不重采样 | `post` |
| <b>验收</b> | 编码后的真峰值、折单声道、手机小喇叭、按各平台规则推算的回放响度，逐项写进报告 | `gates` |
| <b>扒带扒谱</b> | 每轨一份 MIDI，加上主旋律谱、鼓谱、贝斯谱、键盘谱、六线谱、和弦谱、简谱和总谱 | `notes` `score` |
| <b>打包</b> | WAV、FLAC、MP3、M4A、带时间轴的歌词、TV 版（留和声的伴奏）、30 秒和 60 秒片段 | `deliver` |

<b>量出来变差了，就退回去。</b>每处理一步都再量一次；没法用数字验收的那几步，会在报告里标出来，留给你听。新版和原版拉到一样响再比，测出来的数变差了，它会建议你留原版。两版都给你。<br>已经有一首歌，只想试试后期？<a href="INSTALL.md"><b>INSTALL.md</b></a> 里有从一个 WAV 开始的完整步骤。

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/join-zh-dark.svg"><img width="846" src="docs/readme/join-zh-light.svg" alt="后期这一块，希望和大家一起完善"></picture></h3>

<p align="center"><a href="https://j0912hq7-labs.github.io/suno-producer/#together"><picture><source type="image/avif" media="(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" srcset="docs/readme/join-dark.avif"><source media="(prefers-color-scheme: dark)" srcset="docs/readme/join-dark.webp"><source type="image/avif" media="(prefers-reduced-motion: no-preference)" srcset="docs/readme/join-light.avif"><img width="86%" src="docs/readme/join-light.webp" alt="一张金属唱片上缺了一块，缺口里还是手绘的草图"></picture></a></p>

<p align="center">本地后期是最近才加上的。61 个效果器都能用；300 条处理规则里，207 条能直接跑，其余要配合别的命令或手工做。<br>自测都过了，但默认数值还需要更多人拿自己的歌听过，才知道准不准。<br>不会写代码也能帮上忙。</p>

- **听一听**　拿你自己的歌跑一遍，把两版放在一样响的位置比，说说选哪个、哪一秒不对
- **给个数**　你手上有某个流派的成品，告诉我们它的响度和频段平衡。只要数字，不要音频
- **加一种声音**　新的效果器、可以放心用的采样乐器，或者你熟悉的流派该怎么处理人声
- **对一对谱**　拿你知道答案的歌试试扒谱，看哪种乐器错得多
- **装一装**　每台电脑都不一样，装不上也请说一声。macOS 和 Linux 还没有安装器

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-issue-zh-dark.svg"><img height="40" src="docs/readme/go-issue-zh-light.svg" alt="说说你的想法"></picture></a></p>

<p align="center">怎么改代码、怎么测，写在 <a href="CONTRIBUTING.md"><b>CONTRIBUTING.md</b></a>。</p>

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/no-zh-dark.svg"><img width="846" src="docs/readme/no-zh-light.svg" alt="有些事，它不做"></picture></h3>

<p align="center">不绕过验证码<br>不读取、不导出 Cookie<br>不去掉 Suno 的水印<br>不接来路不明的接口，音频只走官方下载<br>创建只点一次，花积分之前先问你<br>登录、付费、条款，全都交还给你</p>

<br>

<a id="install"></a>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/install-zh-dark.svg"><img width="846" src="docs/readme/install-zh-light.svg" alt="装好它，三步"></picture></h3>

1. **放到你的电脑上**\
   点右上角绿色的 Code，选 Download ZIP，解压；或者 <code>git clone</code>。
2. **双击 `install.cmd`**\
   要下载什么、从哪来、多大，先列出来问你。程序和工具都装在这个文件夹里，不改系统，不要管理员权限。
3. **说一句话**\
   在这个文件夹里打开 Claude Code，说“做一首歌，先给我看方案和歌词，暂时不要花积分”。看过满意，再让它生成。

需要 64 位的 Windows 10 或 11、Claude Code、Git for Windows，和一个你自己的 Suno 账号。最新的旗舰模型和 WAV 下载要 Suno 付费套餐；Max Mode 默认打开，积分翻倍，不想开就跟它说一声。

怎么连上 Suno、第一次做歌怎么走、拆分整首歌和扒谱要另装什么，都写在 <a href="INSTALL.md"><b>INSTALL.md</b></a>。

> [!NOTE]
> <b>测过的和没测过的</b>\
> 只在 Windows 11 上跑过。所有后期阈值都是待确认的假设，自动扒谱是草稿。
>
> 在浏览器里替你填表、核对是在真的页面上测过的，自动点创建只在仿真页面上测过；Suno 改版时，脚本可能要跟着改。浏览器代操作是否符合 Suno 的条款没有定论，介意的话，用官方 MCP，或者照着它写好的卡片自己粘贴。

<br>

<h3 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/chat-zh-dark.svg"><img width="846" src="docs/readme/chat-zh-light.svg" alt="做歌时遇到问题，找我"></picture></h3>

<p align="center">在 Issues 里说，或者从我的主页加微信。中文、英文、韩文都行。</p>

<p align="center"><a href="https://github.com/j0912hq7-Labs/suno-producer/issues/new/choose"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-issue-zh-dark.svg"><img height="40" src="docs/readme/go-issue-zh-light.svg" alt="说说你的想法"></picture></a>&nbsp;&nbsp;<a href="https://j0912hq7-labs.github.io/j0912hq7-Labs/#contact"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/readme/go-me-zh-dark.svg"><img height="40" src="docs/readme/go-me-zh-light.svg" alt="我的主页"></picture></a></p>

<br>

<p align="center"><sub>独立项目，与 Suno 没有从属或合作关系。页面里的唱片是用程序渲染的三维画面，七条波形取自一首真的歌。仓库还没有选定许可，见 <a href="NOTICE.md">NOTICE.md</a>。</sub></p>
