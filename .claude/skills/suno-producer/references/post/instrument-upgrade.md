# 伴奏升级（sp.py upgrade）

`scripts/instrument_upgrade.py` 给伴奏分轨叠新层、补被截断的高频、修音质。`scripts/sampler_render.py` 是它用的采样渲染。

三条原则：
- **叠在旁边，不替换。** 新层写成新文件，原分轨一个字节不动（跑完会核对 sha256）。
- **每一层能单独开关、单独退回。** 不要哪层，把计划里的 `enabled` 改成 `false`，或者在清单里删掉那一行。
- **没测出问题就不做。** 触发线用后期原子的 `when`；没触发的层也列出来，写明量到多少。

所有触发线、频段、电平、验收线都是**待确认假设**，没有盲听过。改数改 `references/post/upgrade/recipes.yaml`。

## 怎么跑

| 要做的事 | 命令 |
|---|---|
| 量一遍，做触发了的层 | `sp.py upgrade <项目名或分轨目录>` |
| 只看几类 | `--what bass,drums,replay,bandwidth,repair`（默认 all） |
| 只出计划，不渲染 | `--write-plan-only` |
| 按改过的计划做 | `--plan <upgrade-plan.yaml>` |
| 点名打开、关掉某一层 | `--enable bass-sub-octave`、`--disable bass-di` |
| 指定 MIDI | `--midi bass=贝斯.mid`，或 `--midi <目录>`；不给就在项目的 `inbox/` 里按文件名认 |
| 看有哪些采样乐器 | `--list-instruments` |
| 自测 | `sp.py selftest-post --only upgrade-instr`（约 1 分钟） |

先跑 `--write-plan-only` 看原因，再决定做哪几层。3 分钟的歌：九条轨全量一遍约 1 分钟；低音、鼓的层每层 15–30 秒；重演的层每层 30–70 秒；修复每条轨 10–40 秒。

退出码：0 完成（“都没触发，什么都没做”也算）；1 有的层处理失败；2 参数、计划或输入有误；3 要做的层缺工具或音色库。

输出（项目在 `06_mix/upgrade/`，分轨目录在它旁边的 `upgrade/`，`--out` 可以改）：

| 文件 | 内容 |
|---|---|
| `upgrade-plan.yaml` | 每一层的开关、触发原因、参数 |
| `<角色>.layer-<名>.wav` | 新层，32-bit float，和原分轨同采样率、同长度、同起点。文件里已经是建议电平，和原轨相加就是叠好的样子 |
| `<角色>.fix-repair.wav` | 修过的分轨，代替原轨用 |
| `<角色>.hits.csv`、`.mid` | 找到的底鼓、军鼓、镲的时间和力度（用到鼓的层时才写） |
| `upgrade-layers.yaml` | 给混音引擎的清单 |
| `upgrade-report.json`、`.md` | 为什么做、前后的数、没做的原因、听题 |
| `preview/` | 每条轨最响的 25 秒，A 原轨、B 升级后，调到一样响 |

不要把输出放进 `05_stems/`：那里一个角色只能有一个文件，多出来的会让后面的命令报错。命令自己也会拦。

## 有哪些层

层的 id 是 `<分轨角色>-<配方 id>`，例如 `bass-sub`、`keyboard-piano`、`drums-kick-click`。

| 配方 | 轨 | 做什么 | 什么时候做 |
|---|---|---|---|
| `sub` | 贝斯 | 跟着基频走的正弦，相位锁在原贝斯的基频上，音量跟随原轨 | 30–60 Hz 太弱；或整体够但各音基频忽强忽弱（改用 `fill`） |
| `sub-octave` | 贝斯 | 低八度正弦 | 点名 |
| `harmonics` | 贝斯 | 小喇叭听得见的谐波（`sub_harmonic`） | 低中频太空 |
| `di` | 贝斯 | 采样贝斯按 MIDI 重弹，垫 80 Hz–1.2 kHz | 中频太空，并且有 MIDI |
| `kick-click`、`kick-body` | 鼓 | 底鼓点头、底鼓身体 | 起音太软；低频太弱 |
| `snare-crack`、`clap`、`own-kick` | 鼓 | 军鼓响弦、拍手、用这首歌自己最干净的底鼓加强 | 点名 |
| `punch`、`parallel` | 鼓、打击乐 | 不叠采样，只加强起音，或并联压缩 | 点名。走混音引擎时不要开，那边的鼓处理已经有这两样 |
| `kit` | 鼓 | 采样鼓组照 MIDI 重打一遍垫在下面 | 点名 |
| `piano` | 键盘 | 采样钢琴垫底 | 起音太糊，并且有 MIDI |
| `section`、`double`、`pad`、`octave` | 弦乐、吉他、合成器、旋律 | 大提琴垫底；吉他再弹两遍分左右；铺底音色；高八度跟一遍 | 点名 |
| `air` | 全部伴奏 | 补被截断的高频（`hf_extend`） | `find_cutoff` 测到陡截断。补出来的高频不是原录音里的，报告会写明 |
| `<角色>-repair` | 全部伴奏 | 链里 `stage: repair` 的几步：去咔哒、嗡声、高频细线、降噪、轻去混响、折单声道等 | 各原子自己的触发线，一步一验，没过就减半，再不过退回 |

分轨串音太重时只给建议（Suno 的 Split from Mix，或 `sp.py separate`），不自动跑。

## 计划里能改什么

每一步的公共键：`enabled` 开关；`trim_db` 在建议电平上再加减；`triggered`、`reason` 只是记录，不影响执行。

`force: true` 跳过原子的那条验收（“没达到这一层的目的就退回”）。响度、低频抵消、对齐、重演层电平这几条照样要过。只在你听过、确定要的时候用。

| 类 | `params` |
|---|---|
| 低音（kind: sub） | `wave` sine / triangle；`mode` follow 整体加一条、fill 只补弱的音；`rise_db` 30–100 Hz 抬多少；`octave_above_hz` 比这高的音改用低八度；`lowpass_hz`；`attack_ms`、`release_ms`；`duck_db` 底鼓响时让多少 |
| 击打（kind: hits） | `piece` kick / snare / hat；`sample` 写 synth、synth-clap、own、音色 id，或一个 WAV 路径；`band_hz` 只留这一段；`level_db` 比原来那一击低多少；`length_ms`；`follow` 力度跟随 0–1；`phase_ms` 为了低频相加最多挪几毫秒 |
| 重演（kind: replay） | `level_lu` 比原轨低多少 LU；`band_hz`；`mono`；`rotate` 常数相位旋转；`double`、`spread`、`jitter_ms` 弹两遍；`transpose` 半音。层级的 `instrument` 写音色 id，`midi` 写文件（这一层就用它自己的 MIDI 对时间） |
| 只用处理器（kind: fx） | `chain` 效果链；`take: difference` 取处理前后的差，`level_db` 缩放；`take: wet` 取处理后的声音，`level_lu` 定电平 |
| 修复（kind: repair） | `skip` 不做的原子 id；`want` 点名要做的原子 id |

## 验收

每一层叠上去再量一遍，下面任何一条不过就退回，不写进清单：

- 整条轨响度变化不超过 +1 LU。超了先自动减电平。
- 折成单声道后，层所在的频段和 40–120 Hz 不能比原来弱（容差 0.3 dB）。
- 击打层起音差中位数 ≤1 毫秒；重演层 ≤12 毫秒，并且至少比原轨低 8 LU。
- 低音层和原基频的相位差 90% 分位 ≤20 度，被抵消的音不超过 5%。
- 同名原子的 `verify`。

重演层分三种对齐结果：逐个起音对过（写误差）；起音太少，用整条起音包络对过；两样都不行，只按同一批 MIDI 的整体偏移放。第三种报告里有“注意”一行，清单里 `align_checked: false`，**必须听**。

同一条轨叠了几层（或层加修复），合起来还会再量一次：超过 1 LU 时每层一起往下减，写在清单的 `gain_db`；减到底还超，或者几层互相抵消让低频变弱，就从最响的一层开始撤，撤到过为止，撤掉的在报告里写“做了又退回”。

`finish` 重跑会把整个 `06_mix` 归档，做好的层会拷一份回来接着用。

## 给混音引擎的清单

`sp.py mix` 和 `sp.py post` 会自己读项目里的 `06_mix/upgrade/upgrade-layers.yaml`；`sp.py post <项目> --upgrade` 连这一步一起跑。怎么开关某一层见 `mixing.md` 的“接上伴奏升级的层”。

```yaml
base_sha256: {bass: 3f…, percussion: a1…}     # 做这些层时用的原分轨；分轨换过，混音就不用这份清单
layers:
  - {file: bass.layer-harmonics.wav, bus: bass_bus, role: bass, gain_db: 0.0, align_checked: true, source: 由低音段生成的谐波, license: 来自原分轨, id: bass-harmonics, skip_atoms: [BAS.sat.small-speaker]}
replacements:
  - {file: percussion.fix-repair.wav, bus: drum_bus, role: percussion, gain_db: 0.0, source: percussion.wav, what: 修过的分轨，代替原轨用；原轨没有动}
```

- `file` 相对清单所在的目录。`role` 是分轨文件的角色名（bass、keyboard…），`bus` 是 drum_bus、bass_bus、music_bus。
- `layers`：在本轨处理之前就加进去，和原轨当一条轨处理；`gain_db` 是在文件自己的电平上再加多少。
- `replacements`：读原分轨的地方换成这个文件。层是按原轨算的，和修过的轨一起放也能用。
- 每一行另有 `sha256`：文件做完以后被改过，混音自动接入时这一条不用（别的照常用），原因写在计划里；重跑 `sp.py upgrade`，或者改过的就是要用，在 `mix-plan.yaml` 的 `layers` 里把那一条的 `use` 写成 `true`。
- `skip_atoms`：已经做在这一层里的处理，混音链里不要再做一次。
- `align_checked: false`：起音没有对过，混音默认不用；这种层总会写试听片段到 `preview/`，听过能用，就在 `mix-plan.yaml` 的 `layers` 里把它的 `use` 改成 `true`。

## 采样乐器

映射在 `references/post/upgrade/instruments.yaml`：每条写 id、音色库的相对路径、许可、音域、八度偏移、能不能用。路径从 `studio_tools` 的 `sfz_library`、`soundfont` 两个键取，不写绝对路径。八个 SFZ 库是 CC0，SoundFont 是 MIT（成品说明里带署名）。

- 渲染默认用 sfizz 的 dll（32-bit float）；dll 用不了退到 exe（16-bit，先把力度乘 0.7，渲染后量峰值，还顶满就再压一次重来）；SoundFont 用 FluidSynth。都在子进程里跑。
- `status: partial` 表示有渲染器不认识的 SFZ 指令，多是颤音和滤波微调，能响、音准正常。
- **黑绿吉他库（Black And Green Guitars）用不了**：库里的 WAV 在下载时被当成文本转了换行符，长度和文件头对不上，渲染出来是噪声。重新取这个库（不经过换行转换）以后，把映射里 `broken` 那条删掉再试。
- 加新音色：先跑 `python scripts/sampler_render.py probe <乐器.sfz>`，看音域、八度、音准，再按现有条目的格式写一条。

## 已知限制

- 能做到的是“垫一层”，不是换掉原乐器。鼓的替换要先把鼓拆成单件，这里没做。
- 击打检测只认底鼓、军鼓、镲三类；通鼓、拍手会被归到最像的一类或漏掉。两件只差几毫秒时，弱的那件的起音会被认到强的那件上。
- Suno 导出的 MIDI 比音频早 0.1–0.3 秒，每首不同，命令每次重测。自己这条轨的互相关低于 0.25 时，借同一批里鼓、打击乐或贝斯测到的偏移，报告写 `midi_offset_from`。
- MIDI 里转写错的音会照样弹出来。重演层默认都压得很低，点名打开以后要听有没有错音。
- 弦乐、铺底、管乐这类慢起音的声音，对齐量不准，只能听。
- `pad` 是按这条轨的 MIDI 重弹，不是从和弦表另写一条铺底。
- 频宽修复只看陡截断。自然滚降（声音本来就没有高频）不算问题，不补。

可选、非商用、只作分析：MuScriptor、GAME、ADTOF 这类扒谱、扒鼓模型的权重不许商用，本机没装，也不是默认路线。用它们得到的音符只能拿来对照，不能渲染成成品里的层。
