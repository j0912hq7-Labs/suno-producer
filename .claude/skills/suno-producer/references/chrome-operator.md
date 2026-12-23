# Claude in Chrome：操作 suno.com 的第二条通道，和界面记录

> 主协议是 `ego-operator.md`。能做什么、不能做什么、生成步骤、脚本停下时怎么办，都以那一份为准，这里不再重复。这一份只写三样：走扩展时多出来的规矩（第 1 节）、一次性授权怎么写（第 2 节）、英文界面和 Studio 的记录（第 3、4 节）。

## 1. 什么时候用、怎么用

ego 用不了（没装、打不开、`sp.py ego` 报页面读不到），或用户点名时才用。换过来要告诉用户，不悄悄换。

1. **先核对浏览器。** 同一个账号可能连着别人的电脑，操作和下载都发生在浏览器所在的那台上。看 `list_connected_browsers`：用户在 CLAUDE.md 里指定了本机的 deviceId，就必须是那一个，列表里没有就停下告诉用户。没写时，连着多个用 `onThisComputer: true` 的那个；只连一个时没有这个字段是正常的，看它是不是在 Claude 应用里配对过的本机浏览器。`sp.py device` 只报告本机配对过哪些，不拦截。名字会变，只认 deviceId。
2. 新开一个标签页打开 `suno.com/create`，读页面确认已登录。没登录交还用户。
3. 按 `ego-operator.md` 第 2 节的顺序做，回读同样的十二项，Create 只点一次。
4. 扩展特有的坑：
   - **坐标点击前先重新截图，能用 `ref` 就不用坐标**（2026-11-12）：扩展第一次接管页面时，Chrome 会弹出“正在调试此浏览器”的提示条，把页面往下挤 56 像素（实测 820→764、811→755），用旧截图的坐标就会点偏。去掉提示条要加 `--silent-debugger-extension-api`，它同时会让所有扩展接管页面时都不再提示，属于安全设置，不由 Agent 改。
   - 滑块点轨道不生效，方向键也没反应，用 `left_click_drag` 拖手柄；旁边有数字框的直接输数字。
   - 歌词框是可编辑区，`form_input` 不支持：点进去用 `computer type`，换行正常。无障碍树回读会漏掉只有一两个字的行，要同时核对字数。
   - 不用 `read_network_requests`、`read_console_messages`、`javascript_tool` 读内部接口或音频地址。
   - 页面上做了、本地却没有结果时，先怀疑设备不对，重查第 1 条。

## 2. 一次性授权怎么写

下面这些操作会花积分、占下载额度或改曲库，默认由用户本人点：Extend、Replace Section、Remaster、Cover、付费提取分轨、“解锁并下载”，以及批量的 Studio 导出。用户在这次对话里明确让 Claude 代点时，先把授权写成一条记录（放进这首歌的 `02_brief/brief-creative.md` 的“控制通道”一行或 `project.json` 的备注），再动手。每条只对写明的那条 clip 有效，不能推广到别的歌。写法：

- **日期、项目、clip**：哪一天，哪首歌，哪一条 clip（写编号）。
- **允许做什么**：一个动作写一项，写清点几次。例如“Edit ▸ Extend 点一次，续写词用 `03_suno_inputs/extend-….md`”。
- **积分**：界面写了就写预计多少；没写就写“点之前读余额，点之后再读，记进 `takes.csv`”。
- **不允许**：改动或删除原 clip、发布、分享、买积分，以及这次没提到的一切。
- **用户原话**：照抄。

写不出这五项，就说明授权还不清楚，先问。

## 3. 英文界面记录（2026-11，只读核对）

界面以 `ego-operator.md` 第 6 节（2026-12-22，中文界面）为准。这里留英文界面的原名，换语言或对照旧记录时用。

- 页面：`https://suno.com/create`。顶部标签 “What to create”：Songs / Speech / Sounds；“Create form mode”：**Simple / Advanced**（用 Advanced）。
- 积分余额：按钮 “Credits remaining: N”（可读取，用于计算每轮消耗）。
- 输入框（Advanced）：
  - 歌词：`textbox "Lyrics editor"`，计数文本 “0 of 5000 characters used.”（上限 5000 ✔）；旁有 “Help me write lyrics”（Suno 自带写词，**不要点**）。
  - 风格：`textbox "Styles"`，计数 “0/1000”（上限 1000 ✔）。
  - 标题：`textbox "Song Title (Optional)"`。
  - “More Options” 展开后：`textbox "Exclude styles"`；Vocal Gender（Male / Female 按钮）；Duration（Custom / Auto）；**Max Mode（Off / 开关）**；滑块 **Weirdness**、**Style Influence**、**Variety**；Personalize → “My Taste”（2026-11-05 这次读到的是 Off）。官方写明 My Taste **默认开启**（help 11362561），这次读到 Off 不代表以后一直是 Off，所以第 4 步每次都回读。
- **默认值（与本 skill 要求不同，必须改）：Variety = “Normal”，Max Mode = “Off”**；Weirdness 50%，Style Influence 50%（“Moderate”）。Personalize 的官方默认是开启，要读到 Off。
- **2026-11-12 核对（Advanced，v6）：表单里没有 Instrumental 开关。** More Options 展开后依次是 Exclude styles、Vocal Gender（Male / Female）、Duration（Custom / Auto）、Max Mode（Off / On）、Weirdness、Style Influence、Variety、Personalize（My Taste）。歌词框的占位文字含 `Leave this empty for an instrumental`：纯器乐就是歌词框留空。已选的 Vocal Gender 再点一次即取消；歌词框可以点进去按 Ctrl+A、Delete 清空，计数回到 `0 of 5000 characters used.`。
- 滑块（2026-11-05 实测）：点击轨道不生效，方向键也没反应，要用 `left_click_drag` 拖手柄，拖完回读标签文字（Variety 要读到 “Off”）。
- 歌词框是 div，`form_input` 报不支持：点进框里用 `computer type` 输入，换行正常，字数与 `check-input` 一致。Styles、标题可用 `form_input`。首次进 Advanced 可能弹 “Go full screen” 提示，点 Got it。
- 无障碍树回读歌词时会漏掉只有一两个字的行，要同时核对字数。
- 生成按钮：`button "Create song"`（文字 “Create”）；另有 `button "Clear all form inputs"`。
- 生成结果在页面下方 “My Workspace” 列表：每个 clip 有标题、时长、风格摘要、链接 `/song/<uuid>`，以及 Like / Dislike / Share / Publish / Remix / More options 按钮（**Like / Share / Publish / Remix 一律不点**）。
- **模型选择器（截图核对）**：表单右上角、积分按钮右侧的 `v6 ▾` 按钮（**无障碍树里没有名字，只能用截图定位坐标后点击**）。点开后：顶部 “Create Custom Model (Beta) — 100 Credits”；“ALL MODELS” 下三项：**v6（Pro，默认选中）、v6-wild（Pro）、v6-mini**。
- **clip 菜单（`…` 按钮，在每个 clip 行最右侧）**：顶层依次为 Remix ▸ / Edit ▸ / Publish / Share / **Download** / Manage ▸ / Add to Queue / Add to Playlist / Song Radio / Report / **Move to Trash**。
  - **Download**（2026-11-05 已核对）：对话框可多选 M4A / MP3 / WAV / MP4 video asset，默认勾 MP3；另有 Stems & MIDI（Manage）。底部显示档位、剩余下载次数和刷新日期。首次是 “Unlock & Download”，解锁后变成 “Download”。解锁扣 1 次下载，重复下载不扣。
  - **Edit ▸**：Extend、Crop、Remove Section、Reverse、Adjust Speed、Find a Collaborator、Fade In（Pro）、Fade Out（Pro）、Replace Section（Pro）、**Get Stems / MIDI（Pro）**、Remaster（Pro）、Open in Studio（New）、Open in Editor（Pro）。
  - **Remix ▸**：Cover、Reuse Prompt、Mashup、Sample this song、Use as Inspiration（Pro）、Voice（Pro）。
  - **Manage ▸**：Song Details、Create Cover Art，以及 **Allow Remixes / Downloads / Allow Comments / Pin to Profile 四个开关**、Move to Workspace。**这些开关和 Publish、Share、Move to Trash 一律不碰。**
- **菜单操作规范**：打开菜单后用悬停展开子菜单；核对完用 Esc 关闭，再截图确认页面和模型没变；任何一项都不选。
- **Get Stems / MIDI**（2026-11-05 已核对）：对话框有 Auto split / Split from mix / Advanced split，**界面不显示价格**，点 Extract 立即开始，约 1 分半完成。Auto split 实测 50 积分，得到 11 轨：Lead Vocal、Backing Vocals、Drums、Bass、Guitar、Keyboards、Percussion、Synth、Other、Brass、Woodwinds。底部 Download 可选 MP3 / WAV / MIDI（默认 MP3），Tempo behavior 选 Fixed tempo 或 Follow tempo changes（默认）。**要选 Follow tempo changes**，否则分轨可能对不上整曲。

## 4. Studio 和 Voices 的记录

- **先核对设备。** 账号下连着两台浏览器时，操作和下载都发生在浏览器所在的那台电脑上：对方能看到全部操作，下载的文件也落在对方那里，这台电脑上当然找不到。设备名称会变，只看 `deviceId` 和 `onThisComputer`。
- **Studio（2026-11-06，界面核对）**：左侧栏 Studio 进入 `suno.com/studio`，默认打开最近的工程。工程名旁 `…` 菜单有 New Project / Open Project / Rename / Duplicate Project / Version History / Share Project / Open a copy in v1 / Studio Settings。New Project 可选 Empty Project 或从歌曲开始（Edit in Studio）。右上 Library 分 All Songs / Liked / Stems / Uploads，歌曲行会显示 Suno 估计的调和 BPM。
- **从 Studio 导出整曲 WAV（2026-11-12 实测，积分前后不变）**，供试听和内部处理；要发行的歌用官方下载。现在由 `sp.py studio-export` 做，手动做时照这个顺序：
  1. 歌曲页 More options ▸ Edit（悬停展开）▸ Open in Studio。弹窗选 **Single-track · Use the full mix**，绝不选 Multi-track · Separate stems（50 积分）。
  2. Studio 里显示 Tempo 和 Project key。这是 Suno 自己的估计：半拍型的歌会读成半速（trap 读 71、dubstep 读 72/73）；调也会错。
  3. 等歌载进工程（Export 菜单里出现 Full Song 才算载好），再点 Export ▸ Full Song。提示 “Song Saved! … was saved in your library”，资料库里多出一条带 STUDIO 标记的副本。提示里的 “Go to Song” 点了不跳转，要读它的 href 再导航过去。
  4. 副本要渲染约 20 秒，期间 Play 不可用，刷新后再继续。
  5. 副本页 More options ▸ Download。对话框写着 “You've unlocked this song”，MP3 默认勾选：点 WAV，再点一次 MP3 取消，放大截图确认只勾了 WAV，然后点 Download。按钮写着 “Unlock” 就停下，不点。文件落在 Downloads，同名的第二个带 “ (1)”。
  - 清理：副本页 More options ▸ Move to trash，没有确认框。之后菜单变成 Restore to library / Report / Delete permanently，说明在回收站里，可以恢复。**不点 Delete permanently。**
  - Open in Studio 还会给每条 clip 留下一个同名 Studio 工程（Library ▸ Studio Projects）。卡片菜单只有 Open / Details / Duplicate / Delete，没看到回收站，删除可能不可恢复，要先问用户。
- **界面上容易踩的坑**：
  - 后台窗口里鼠标点菜单、下拉常打不开：聚焦按钮后按 Enter。
  - 页面上的“正在准备你的视频…”通知也是 role=dialog，取“最后一个对话框”会取到它；要跳过通知类对话框。
  - 生成完的歌会被新歌挤出作品列表，不能靠列表判断有没有生成完，要打开那首歌的页面看。
  - 同一个账号在别的设备上也在生成或导出时，点创建后新冒出来的两条不一定是自己的：只认标题对得上的，对不上就停下核对。
  - 日、韩、越等文字的歌词和标题用剪贴板粘贴，再复制回来逐行比对。手打可能打错一个字而字数一样，计数查不出。
  - 用户会在 Suno 上手动改歌名；认歌只靠 clip 编号，改了名不算缺歌，不重新生成。
- **Voices**：Create 页 Advanced 表单顶部有 `+ Audio`、`+ Voice`、`+ Inspo`。`+ Voice` 弹窗分 My Voices / Favorites，顶部是 Create Voice。其后的 Create a Voice 窗口有 Record / Upload Audio / Select from library 和一个生物信息处理同意勾选框，勾选并上传样本后要对着麦克风朗读一句英文短句。勾选框和朗读校验都由用户本人完成，即使用户说“你自己操作”也不代勾：suno.com/voices 写明必须本人验证。
- **还没核对过的**，第一次用前只读核对、不点：
  - **Simple 模式的 MIDI 入口**：官方说在 Simple 模式拖入 .mid 或用附件按钮（help 14594177）；模型选择器在 Simple 模式下给哪些模型、能不能填歌词，都未核对。
  - **Add Vocals**：官方入口是器乐或上传曲的 More Actions ▸ remix 下拉（help 6882817）；v6 上在不在、Audio Strength 在哪里，未核对。
  - **Song Editor**：Edit ▸ Open in Editor；插段的拍数控件、Edit Lyrics、Commit 的位置未核对（help 6141505）。
  - **Studio 聊天栏**：Studio 中间的圆形图标或选中轨道后按 Enter（help 13670721）；它生成内容会花积分，未经用户授权不在聊天栏里提交生成请求。
- 页面里有用户已有的作品；读取时不得改动、不得下载、不得把其内容写入项目文件。
