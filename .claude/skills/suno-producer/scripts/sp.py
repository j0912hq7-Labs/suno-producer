"""suno-producer command line entry.

Usage:  <workspace>\\.venv\\Scripts\\python.exe <workspace>\\.claude\\skills\\suno-producer\\scripts\\sp.py <command> [args]
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

# `python -I` / `-P` leave the script's folder off sys.path; the commands live next to this file.
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

COMMANDS = {
    "env": ("probe_env", "探测环境 / 依赖 / 已装软件，写 env-report.json"),
    "new": ("new_project", "创建歌曲项目目录 projects\\<歌名>\\"),
    "check-input": ("char_budget", "Suno 输入预检（字符数 / 艺人名 / Variety / 歌词规则）"),
    "ingest": ("ingest_audio", "导入 inbox\\ 里的 Suno 下载文件，实测采样率 / 位深"),
    "analyze": ("analyze_audio", "分析音频：LUFS / 真峰值 / LRA / 频谱 / 相位 / BPM / 调"),
    "stems": ("stems_build", "由分轨生成伴奏 / 人声 / 总线"),
    "master": ("master", "母带：-14 LUFS-I / -1 dBTP，24-bit + 16-bit 抖动 + MP3 试听"),
    "qc": ("qc_gate", "技术验收，输出 qc-report"),
    "pack": ("pack_project", "生成 REAPER 工程 + 交付包"),
    "finish": ("finish", "一键后处理：导入→分析→分轨→母带→QC→打包"),
    "preflight": ("sop_gate", "生成前核对：check-input（只报告，不发许可）"),
    "permit": ("sop_gate", "已停用（2026-11-12）；照常做生成前核对，同 preflight", "permit_alias"),
    # upgrade begin 2026-11-17
    "device": ("chrome_device_guard", "本机浏览器核对：配对的浏览器、deviceId（只报告，不拦截）"),
    "lint-lyrics": ("lyric_lint", "歌词 flow 与可唱性检查（check-input 也会调用）"),
    "audit": ("form_audit", "生成后审计：能量弧、段落对比、副歌相似度、调、网格偏移、AI 默认旗标"),
    "transcribe": ("transcribe", "whisper 转写人声，按歌词定位段落（模型要自己下载，见 INSTALL.md）"),
    "midi": ("midi_sketch", "由和声计划生成 MIDI 与预听 WAV（硬控制通道）"),
    "roles": ("file_roles", "核对仓库里每个文件都登记了角色（零僵尸检查）"),
    "switches": ("creative_switches", "列出当前生效的发散层与升级开关（可带项目目录）"),
    "scorecard": ("scorecard_fill", "把审计和 QC 的自动项预填进评分卡，听的项留给用户"),
    "calibrate": ("calibrate", "统计已完成歌曲的旗标与 KEEP / CUT 的关系（只报告，不改阈值）"),
    "selftest-upgrade": ("selftest_upgrade", "2026-11-17 升级新增部分的自测"),
    # upgrade end 2026-11-17
    "selftest": ("selftest", "合成音频全流程自测"),
    # local studio begin 2026-11-21
    "tools": ("studio_tools", "本地工作室工具表：分离、REAPER、rubberband、basic-pitch、FluidSynth（只读）"),
    "separate": ("separate", "本地分离整曲：人声 / 伴奏 / 鼓 / 贝斯 / 吉他 / 钢琴 / 其他"),
    "chords": ("chords", "识别和弦时间轴，出 chords.json / .txt / .mid，可写和声计划草稿"),
    "cut": ("cut_audio", "按秒 / 小节 / 和弦 / 段落截取片段，按起音切单发采样，循环"),
    "stretch": ("stretch", "保音高变速、变调（ffmpeg rubberband）"),
    "session": ("session_build", "把任意分轨、采样、MIDI 组装成 REAPER 工程，可命令行渲染"),
    "suno-prep": ("suno_prep", "把素材整理成 Suno 上传文件和操作卡"),
    "audio2midi": ("audio_to_midi", "音频转 MIDI（独立环境的 basic-pitch）"),
    "render-midi": ("audio_to_midi", "把 MIDI 渲染成 WAV（FluidSynth，缺时用示意音色）", "render_main"),
    "ego": ("ego_suno", "在 ego lite（已登录 Suno 的浏览器）里操作 Suno 创作页：doctor 检查、fill 填表回读、create 点一次创建、collect 补记"),
    "selftest-ego": ("selftest_ego", "ego 与创作页表单的自测（本地仿真页，不碰 Suno）"),
    "selftest-studio": ("selftest_studio", "本地工作室新命令的自测（合成音频）"),
    # local studio end 2026-11-21
    # creative begin C9
    "ledger": ("ledger", "歌曲账本：回填 / 记录 / 比较以前的歌（发散层 C9；随时可手动跑）"),
    # creative end C9
    # creative begin C2
    "selftest-creative": ("selftest_creative", "发散层新脚本的自测"),
    # creative end C2
    # atoms begin 2026-11-21
    "atoms": ("atoms", "音乐原子库：校验 / 查询 / 查看 / 统计（原子化升级 P1a；开关 atoms 只管写卡流程用不用它）"),
    "selftest-atoms": ("selftest_atoms", "原子库与校验脚本的自测"),
    "compose": ("compose", "原子组合生成器：按种子出候选、兼容过滤、新颖度与可执行度、挑 A/B/C（原子化升级 P3）"),
    "compile": ("compile_card", "把原子配方和段落矩阵编译成输入卡、和声计划、本地后期单（原子化升级 P4）"),
    # atoms end 2026-11-21
    # creative begin C18
    "draw": ("creative_draw", "抽斜向策略卡（发散层 C18）"),
    # creative end C18
    # mcp-studio begin 2026-12-02
    "mcp-upload": ("mcp_io", "用 Suno MCP 预签名 URL 直传本地音频或 MIDI", "upload_main"),
    "mcp-fetch": ("mcp_io", "原样无损下载 Suno MCP 官方音频/分轨链接并可选入库", "fetch_main"),
    "mcp-payload": ("mcp_io", "从 suno-input.md 编译官方 Suno MCP audio-create 参数载荷（Mode C 第一步）", "payload_main"),
    "studio-export": ("studio_export", "从 Studio 导出整曲 WAV+MP3，供试听和内部处理（优先用 ego lite，自动清理副本；要发行的歌用官方下载）"),
    "library-sync": ("mcp_io", "解析 Suno MCP 曲库/分轨 JSON，同步 takes.csv 与下载核对清单", "library_main"),
    "lyrics": ("lyric_tools", "离线歌词工具：粤拼 / 普通话拼音 / 多音字同音替字 / 格式整理"),
    "cleanup": ("temp_cleanup", "两阶段白名单临时文件清理（_archive 与 .partial 暂存）"),
    "selftest-mcp": ("selftest_mcp_studio", "Suno MCP 传输与本地工具升级自测"),
    "ear2": ("ear2", "第二耳朵：本地 MOSS-Music-8B 在显卡上听歌；check 按卡逐项投一票，describe 描述任意音频"),
    "listen": ("listen", "用 Suno MCP audio-listen 按段落矩阵逐条检查 take：出题 / 录入回答 / 报告（0 积分）"),
    # mcp-studio end 2026-12-02
    # post begin 2026-12-22（后期层）
    "fx": ("fx_registry", "本地后期效果器：list 列出 / show 看参数 / apply 对一个文件跑一个效果器或一条链（写新文件）"),
    "measure": ("post_measure", "测量单轨、分轨之间、整曲，按流派族列出越过阈值的项（只量不处理）"),
    "selftest-post": ("selftest_post", "后期层自测（合成信号）；--list 看分几套，--only 只跑几套"),
    "moves": ("moves", "时间轴手法：在某几小节做静音、扫频、抛延时、断带、结巴、倒放涌入（list / apply）"),
    "post-atoms": ("post_atoms", "后期原子库：check / stats / query / show / chain（链预设）/ resolve（按测量结果展开）/ for-atoms（音乐原子没做到时本地怎么补）"),
    "gates": ("post_gates", "母带后检查：编码后真峰值、头尾、和母带前比的损伤、折单声道、小喇叭、各平台回放推算（只报告）"),
    "deliver": ("deliver", "补交付物：带标签的 WAV/FLAC/MP3/M4A、歌词时间轴、TV 版、30/60 秒剪辑、交付清单（写新目录，不覆盖）"),
    "versions": ("versions", "派生版本（点名才做）：sped-up 加速版、slowed 放慢加混响版、tail 补尾巴、splice 几段对拍拼接"),
    "session-mix": ("session_fx", "带效果链的 REAPER 混音工程（自带插件；参数读回核对；--render 无界面渲染，--bypass-fx 核对接线）"),
    "vocal": ("vocal_chain", "人声链：修音（默认关）、骑行、压缩、去齿音、共振、EQ、混响延迟返回、合成和声（逐步验收，没过就退回）"),
    "mix": ("mix_engine", "分轨混音：以原整曲为底叠差值（anchor，默认）或全部重混（rebuild）；先写 mix-plan.yaml，可以改了再跑"),
    "post": ("post_run", "后期总流程：伴奏升级（--upgrade）→ 混音 → 母带 → 检查 → 和原整曲母带等响对比；两版都留，不替换交付件"),
    "notes": ("notes", "扒带：分轨转成干净的 MIDI（定拍、挑来源、清理、量化、渲染核对；只能当草稿）"),
    "score": ("score_build", "扒谱：主旋律谱、鼓谱、贝斯谱、键盘谱、六线谱、和弦谱、简谱、总谱（MusicXML，--pdf 出 PDF）"),
    "upgrade": ("instrument_upgrade", "伴奏升级：低音加固、鼓叠层、采样乐器重演、补高频、修音质；写成新层，sp.py mix 会接上"),
    "vocal-models": ("vocal_models", "人声模型（点名才做）：split 主唱与和声拆分、dereverb 去混响、restore 人声修复、status 装没装"),
    # post end 2026-12-22
}


def usage() -> str:
    lines = ["sp.py <command> [args]", ""]
    for name, spec in COMMANDS.items():
        lines.append(f"  {name:<16} {spec[1]}")
    return "\n".join(lines)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(usage())
        return 0
    cmd = sys.argv[1]
    if cmd not in COMMANDS:
        print(f"未知命令: {cmd}\n\n{usage()}")
        return 2
    spec = COMMANDS[cmd]
    mod = importlib.import_module(spec[0])
    func = getattr(mod, spec[2] if len(spec) > 2 else "main")
    from common import NotAReport

    try:
        return int(func(sys.argv[2:]) or 0)
    except NotAReport as e:
        print(f"⛔ {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
