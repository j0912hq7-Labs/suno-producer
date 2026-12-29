"""后期层自测总入口：依次跑各模块自己的自测，汇总成一行。

用法:
    sp.py selftest-post                 # 全部（几分钟，看机器忙不忙）
    sp.py selftest-post --only fx-core,measure
    sp.py selftest-post --list
各模块也可以单独跑：python scripts/selftest_fx_core.py。
全部用合成信号和临时目录，不联网，不碰真实项目。

退出码：0 全过；1 有没过的；2 参数有误。
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import re
import sys
import time
import traceback
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import utf8_stdio  # noqa: E402

# 名字 -> (模块, 说明)。新模块在这里加一行
SUITES: dict[str, tuple[str, str]] = {
    "fx-core": ("selftest_fx_core", "EQ、动态、饱和、限幅、抖动"),
    "fx-space": ("selftest_fx_space", "空间、调制、立体声、频谱修复、音高"),
    "tune": ("selftest_tune", "修音：注入已知的跑调，修完用频谱法复测"),
    "measure": ("selftest_measure", "测量指标、目标和触发"),
    "midi": ("selftest_midi", "和声计划与编配的 MIDI"),
    "moves": ("selftest_moves", "时间轴手法"),
    "master2": ("selftest_master2", "母带链、母带后检查、交付"),
    "post-atoms": ("selftest_post_atoms", "后期原子库、链预设、展开和验收"),
    "session-fx": ("selftest_session_fx", "带效果器链的 REAPER 工程"),
    "mix": ("selftest_mix", "人声链、混音引擎、后期一条龙"),
    "vocal-models": ("selftest_vocal_models", "人声模型：主唱与和声拆分、去混响、人声修复"),
    "notes": ("selftest_notes", "扒带、扒谱"),
    "upgrade-instr": ("selftest_upgrade_instr", "伴奏升级"),
    "refmaster": ("selftest_refmatch", "参考母带的接线和退回、改前改后的评测"),
    "repair": ("selftest_repair", "高频毛病的检测和修复、保真门"),
    "extra": ("selftest_extra", "闪光混响、哇音、装饰音、补尾巴、变速版本、拼接、第二个 JSFX 目录"),
}
_LAST = re.compile(r"自测[:：]\s*(\d+)\s*/\s*(\d+)\s*通过")


def run_suite(module: str, verbose: bool = False) -> tuple[int, int, int, list[str]]:
    """返回 (退出码, 通过数, 总数, 没过的行)。"""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = int(importlib.import_module(module).main([]) or 0)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    except Exception:  # noqa: BLE001  自测自己崩了也要接着跑下一套
        return 1, 0, 0, traceback.format_exc().strip().splitlines()[-3:]
    text = buf.getvalue()
    if verbose:
        print(text, end="")
    hits = _LAST.findall(text)
    ok, total = (int(hits[-1][0]), int(hits[-1][1])) if hits else (0, 0)
    bad = [ln.strip() for ln in text.splitlines() if ln.lstrip().startswith("[FAIL]")]
    if not hits:
        bad.append("没有打印“自测: N/M 通过”这一行")
        code = code or 1
    return code, ok, total, bad


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py selftest-post", description="后期层自测总入口（合成信号）")
    ap.add_argument("--only", default="", help="只跑这几套，逗号分隔")
    ap.add_argument("--list", action="store_true", help="列出有哪几套")
    ap.add_argument("--verbose", action="store_true", help="把每套的全部输出也打出来")
    a = ap.parse_args(argv)
    if a.list:
        for k, (m, d) in SUITES.items():
            print(f"  {k:<12} {m:<26} {d}")
        return 0
    want = [s.strip() for s in a.only.split(",") if s.strip()] or list(SUITES)
    unknown = [s for s in want if s not in SUITES]
    if unknown:
        print(f"没有这几套：{', '.join(unknown)}；可用：{', '.join(SUITES)}")
        return 2
    n_ok = n_all = failed = 0
    for k in want:
        t0 = time.time()
        code, ok, total, bad = run_suite(SUITES[k][0], a.verbose)
        good = code == 0 and total > 0 and ok == total
        failed += not good
        n_ok += ok
        n_all += total
        print(f"[{'PASS' if good else 'FAIL'}] {k}: {ok}/{total}（{time.time() - t0:.0f} 秒）", flush=True)
        for ln in bad[:20]:
            print("    " + ln)
    print(f"后期层自测: {n_ok}/{n_all} 通过" + (f"，{failed} 套没过" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
