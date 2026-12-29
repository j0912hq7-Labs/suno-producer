# 时间轴手法：配方 L1–L20

> 2026-12-22 新增。音乐原子的 `local_post` 一行里写“配方 L几”的，都查这张表。
> 用途：Suno 没照做，或者只差这一下时，在选中的分轨上本地补。先看 `sp.py audit` 和听题答案，确认真的缺，再补。
> 全部是编曲效果，没有听感验证。口吃、切片只点在有名字的几个位置，不用来大面积改写整首歌，也不用来绕过平台检测。

## 怎么用
1. 位置写进计划文件：`b9.3` = 第 9 小节第 3 拍，也可以写秒数。`offset_s` 是第 1 小节第 1 拍在第几秒，从 `sp.py chords` 或 `project.json` 的段落里取，不要假设从 0 开始。
2. 跑 `sp.py moves apply <分轨.wav> --plan <计划.yaml> --out <新文件.wav>`。原件不动，新文件和原件等长，直接替换进混音或 REAPER 工程。
3. 手法和字段看 `sp.py moves list`；整条轨上的效果看 `sp.py fx list`。
4. 速度会飘的歌（不是锁网格生成的），小节换算会越走越偏：先用 `sp.py chords` 看实测拍点，偏得多就改写秒数。

```yaml
bpm: 96
offset_s: 0.42
moves:
  - {move: mute, from: b17.4, to: b18}                       # 副歌前最后一拍全停
  - {move: reverse_swell, at: b18, length_beats: 4}          # 倒放涌入副歌第一个字
  - {move: throw, from: b25.4, to: b26, gain_db: -8}         # 句尾那个字甩附点八分延迟
```

## 配方表
| 编号 | 做什么 | 怎么做 | 注意 |
|---|---|---|---|
| L1 | 时间窗静音、留空 | `move: mute` | 想留混响尾巴，只对干的分轨（鼓、低音）做，其余不动 |
| L2 | 时间窗滤波（电话、收音机、远处） | `move: filter`，电话约 `hpf_hz: 300, lpf_hz: 3400`；要随时间扫用 `move: sweep` | 滤薄之后接一拍静音，再接原落点，反差最大 |
| L3 | 倒放涌入 | `move: reverse_swell`，`at` 写落点；`reverb: false` = 只倒放不加混响 | 落点后面要有声音可以倒 |
| L4 | 自制过渡音效 | `move: sfx`，`kind`: sub_drop、riser、downlifter、zap、impact；`end_at` = 在落点结束 | 低频下坠和 808 撞在一起时，先把那一拍的 808 静音 |
| L5 | 单词甩延迟、甩混响 | `move: throw`；默认附点八分延迟，换混响写 `chain: [{fx: reverb, params: {kind: hall, decay_s: 3, mix: 1}}]` | 只放在句尾和空拍，一段一两次 |
| L6 | 口吃、重复 | `move: stutter`，`slice_beats: 0.25` = 十六分，`0.5` = 八分 | 会盖掉那几拍原来的内容 |
| L7 | 宽度按时间变 | `move: width`，`start`、`end` 是侧声道倍数，0 = 单声道 | 落点前收窄、落点放开，比一直很宽有用 |
| L8 | 削波、饱和 | 整轨：`sp.py fx apply --fx saturate` 或 `clipper`；只一段：`move: fx` 加链 | `clipper` 后面要接限幅 |
| L9 | 降位深、降采样 | `--fx bitcrush` | 当效果用在一层或一段，不动主版本格式 |
| L10 | 变速变调 | `sp.py stretch`（保音高变速、只移调）；整条轨移调 `--fx pitch_shift`；整首速度和音高一起变 `sp.py versions sped-up` / `slowed` | 降速同时降调的 slowed 版另存成版本，不替代主版本 |
| L11 | 侧链闪避 | `--fx ducker`，`--sidechain` 给底鼓或主唱分轨 | 可以只压某个频段 |
| L12 | 推远一件 | 链：`hpf` 约 180 Hz → `lpf` 约 5 kHz → `reverb`（多给一些） | 主唱往前靠，靠的是别的件往后退 |
| L13 | 卷积（空间或设备的脉冲响应） | `--fx ir_reverb`，`path` 写脉冲响应文件；没有文件就用合成的 `reverb` | 脉冲响应文件要逐个看许可，本机没有自带 |
| L14 | 段落电平台阶 | `move: gain`，`start_db`；给了 `end_db` 就是渐变 | 0.5–1.5 dB 就听得出，别拿它代替编制变化 |
| L15 | 走带抖动 | `move: wobble` | 放在一层上（钢琴、铺底），不放主唱和整首 |
| L16 | 有损压缩伪影 | ffmpeg 压成 32 kbps MP3 再解回 WAV：`ffmpeg -i in.wav -c:a libmp3lame -b:a 32k t.mp3`，再 `ffmpeg -i t.mp3 -c:a pcm_f32le out.wav` | MP3 编解码会让开头多出几十毫秒，放回去要对齐；只用在一层或一段 |
| L17 | 节奏门 | `move: gate`，`pattern: "x.xx"`，`steps_per_beat: 4` = 十六分 | 用在长音铺底上才有东西可切 |
| L18 | 拼贴一次性音效 | `move: place`，`file`、`at`、`gain_db`、`pan` | 采样率不同会拒绝，确认要转写 `resample: true`。来源和许可记进项目 |
| L19 | 自动左右移动 | `--fx auto_pan`；只一段用 `move: fx` | 低频件不要动 |
| L20 | 拓宽 | `--fx haas`、`chorus`、`doubler`、`stereoize` | 做完看 `sp.py qc` 的单声道折叠；haas 在单声道里会有梳状滤波 |

另有一个没给编号的：停带 `move: tape_stop`，放在段落最后半拍到两拍。

又加了两个，也没给编号：

- 鼓的装饰音 `move: flam`：在重音前补一下轻的，默认早 20 毫秒、轻 8 dB。`at` 写哪几拍（可以写一列），或写 `from`、`to` 让它自己挑这一段里最重的几下，`piece` 选 snare、kick、any，`count` 最多几下。做在鼓分轨上。30 毫秒以上听得出是两下。自动挑的时候跳过滚奏；点到的位置附近没有鼓，报告的 `skipped` 会写。
- 一句放慢降调垫在后面 `move: slowed`：`from`、`to` 写那一句，`rate` 默认 0.8 倍（低 3.9 个半音），`gain_db` 默认低 9 dB，`delay_s` 是晚多久进。后面留得出空当才好用：放慢以后会比原句长。

```yaml
moves:
  - {move: flam, at: [b17, b19, b21.3]}                      # 只在这三下前面补
  - {move: flam, from: b25, to: b33, piece: snare, count: 4} # 这八小节里最重的四下军鼓
  - {move: slowed, from: b15.3, to: b16.4, rate: 0.8}        # 句尾那几个字放慢，垫在后面
```

## 和自动后期链的先后
时间轴手法属于编曲，在混音之前做在分轨上；人声的修音、齿音、压缩在它之前。甩延迟、倒放涌入从处理过的干声取料，不从已经带混响的声音取。

## 来源
- r15 调研记录第 6 节：每条都在本机用 ffmpeg 试过语法，这里换成了自写的 `moves.py` 和 `fx_*` 适配器（可以重复、有自测、窗口边界不削下一个强拍）。
- 变速读取：带 Farrow 结构的分数延时插值（Farrow, 1988）；扫频滤波：短时傅里叶重叠相加。
