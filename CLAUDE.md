# Suno 音乐制作工作区

@SOP.md
@PROMPT-SOP.md

**所有制作任务必须按 SOP.md 执行，开工前先调用 suno-producer skill。** 写方案、Style、歌词、Exclude、设置时另按 PROMPT-SOP.md。`.claude/settings.json` 的 hook 会在每次会话开始重新注入这两份文件。这些 hook 只注入文字，不拦截任何操作。

- 命令入口（工作区根目录，PowerShell）：`& ".venv\Scripts\python.exe" ".claude\skills\suno-producer\scripts\sp.py" --help`。`.venv` 由 `install.cmd` 建好，只有这个 Python 装着 skill 的依赖。不要用裸 `python`：在一些电脑上它是应用商店的占位程序，什么都跑不起来。没有 `.venv` 时先让用户双击 `install.cmd`。
- 上面的 `@SOP.md`、`@PROMPT-SOP.md` 两行是 hook 失败时的保险：hook 启动不了时 Claude Code 不会提示，SOP 只能靠这两行随 CLAUDE.md 加载。不要删。
- 主 skill：`.claude/skills/suno-producer`（用 `/suno-producer` 调用）。
- 每首歌一个项目目录 `projects/<歌名>/`；Suno 下载放 `inbox/`；成品在 `08_delivery/`。
- 采样率/位深一律实测，不假设。
- 不运行、不集成任何基于 Cookie 或绕验证码的第三方 Suno 接口；不处理验证码/登录；不读取或导出 Cookie；不移除 Suno 水印。
- 会话里连着官方 Suno MCP 时，生成和查库先用 MCP（`references/suno-mcp.md`）。没连时默认在 ego lite 里操作 suno.com（装了并登录了 Suno 的话）：先 `sp.py ego doctor`，再 `sp.py ego fill` / `create`（中途停了用 `ego collect` 补记），试听和内部处理用的整曲可以用 `sp.py studio-export` 导出，要发行或商用的歌由用户在 suno.com 官方下载；协议见 `references/ego-operator.md`。没装 ego lite 就用 Claude in Chrome（先核对是不是这台电脑上的浏览器，见 `references/chrome-operator.md`），或者把 `suno-input.md` 当操作卡交给用户手动粘贴。换通道要告诉用户。
- 后期：`sp.py post`（重混）、`notes` / `score`（扒带扒谱）、`upgrade`（伴奏升级）、`gates` / `deliver`（检查和发行打包），说明在 skill 的 `references/post/README.md`。

## 花积分的授权（由使用者本人填写）

生成、延长、取分轨、单段重做都会花 Suno 积分。**第一次花积分之前先问使用者**：说清这次大约花多少、预算上限是多少、Max Mode 打开会翻倍，等明确同意。使用者说“以后不用逐次问”才算长期授权，把原话和日期写在下面；超出预算、换模型、买积分或升级套餐仍然要单独问。

- 长期授权：（没有）
- 每首歌的积分上限：（没填，按 brief 第 5 节逐首确认）

## 你自己的偏好（可以改）

- 模型：默认 Suno 最新的非 mini 旗舰。
- 响度目标：流媒体主版本 −14 LUFS。
- 沟通语言：跟着用户当前用的语言走（用户写英文就回英文，写韩文就回韩文）。想固定成一种，把这一行改掉。歌词用什么语言另按 PROMPT-SOP.md 定。
