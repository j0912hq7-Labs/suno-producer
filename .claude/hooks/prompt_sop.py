"""Inject PROMPT-SOP.md from the project root (how to write the plan, Style, lyrics, Exclude and settings). Runs as Claude Code hooks; see .claude/settings.json.

  session  SessionStart: put the whole file into context (new, resumed, cleared, compacted).
  prompt   UserPromptSubmit: one line, so a long conversation does not drift.

Reads the file on every run, so editing PROMPT-SOP.md needs no hook change. Standard library only, run with python -I.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "PROMPT-SOP.md"
REMINDER = ("写 Suno 方案、Style、歌词、Exclude、设置时按工作区根目录的 PROMPT-SOP.md 的五组铁律执行，输出按 ①–④，"
            "写进 suno-input.md 并跑 check-input。与 suno-producer skill 冲突时以 skill 为准。")


def session_text() -> str:
    try:
        return f"以下是 {DOC}，在本工作区写 Suno 方案与提示词时执行。\n\n" + DOC.read_text(encoding="utf-8-sig")
    except OSError as e:
        return f"警告：{DOC} 读不到（{e}）。写提示词前先告诉用户。"


def main(mode: str) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    if mode == "session":
        event, text = "SessionStart", session_text()
    elif mode == "prompt":
        event, text = "UserPromptSubmit", REMINDER
    else:
        print(f"用法: prompt_sop.py session|prompt（收到 {mode!r}）", file=sys.stderr)
        return 2
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
