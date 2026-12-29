"""fx_registry.py — 本地后期效果器的总表，和 `sp.py fx` 命令（后期层，2026-12-22）。

用法
  sp.py fx list [--stage eq|dyn|sat|space|mod|stereo|spectral|pitch|limit|util] [--json]
  sp.py fx show <适配器名>
  sp.py fx apply <输入.wav> --out <输出.wav> --fx <适配器名> [--set 键=值 ...]
  sp.py fx apply <输入.wav> --out <输出.wav> --chain <链.yaml> [--sidechain <键控.wav>] [--bpm 120]

链文件是一个列表，每一步：{fx: 适配器名, params: {…}, wet: 0–1（可省，默认 1）, bypass: false}。
也可以是 {chain: [...]}。链里只能写登记过的适配器和它认识的参数，别的一律拒绝。

输出  新的 WAV（32-bit float，采样率和输入相同；原文件不动）和同名的 .fx.json（输入 sha256、每一步的参数和 info、
      处理前后的峰值和响度）。
退出码  0 完成；1 处理失败；2 参数或输入有误。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

import fx_base

_CACHE: dict | None = None


def adapters() -> dict[str, fx_base.Adapter]:
    """合并 fx_core、fx_space、fx_repair 和 fx_extra 的适配器。重名是写错了，直接报错。"""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    import fx_core
    import fx_extra  # 闪光混响、哇音
    import fx_repair  # 高频毛病的三个修复
    import fx_space

    table: dict[str, fx_base.Adapter] = {}
    for mod in (fx_core, fx_space, fx_repair, fx_extra):
        for name, a in mod.ADAPTERS.items():
            if name in table:
                raise RuntimeError(f"适配器重名: {name}（{mod.__name__}）")
            if a.stage not in fx_base.STAGES:
                raise RuntimeError(f"适配器 {name} 的 stage 不认识: {a.stage}")
            table[name] = a
    _CACHE = table
    return table


def get(name: str) -> fx_base.Adapter:
    table = adapters()
    if name not in table:
        raise KeyError(f"没有这个适配器: {name}（sp.py fx list 看全部）")
    return table[name]


def normalize_chain(chain) -> list[dict]:
    """把链整理成 [{fx, params, wet, bypass}]，顺便核对名字和参数。"""
    if isinstance(chain, dict):
        chain = chain.get("chain")
    if not isinstance(chain, list):
        raise ValueError("链要是一个列表，或者 {chain: [...]}")
    out = []
    for i, step in enumerate(chain, 1):
        if not isinstance(step, dict) or not step.get("fx"):
            raise ValueError(f"链第 {i} 步缺 fx")
        extra = sorted(set(step) - {"fx", "params", "wet", "bypass", "note", "atom"})
        if extra:
            raise ValueError(f"链第 {i} 步有不认识的键: {', '.join(extra)}")
        a = get(str(step["fx"]))
        params = step.get("params") or {}
        if not isinstance(params, dict):
            raise ValueError(f"链第 {i} 步的 params 要是映射")
        fx_base.clean_params(a, params)
        wet = float(step.get("wet", 1.0))
        if not 0.0 <= wet <= 1.0:
            raise ValueError(f"链第 {i} 步的 wet 要在 0 到 1 之间")
        out.append({"fx": a.name, "params": dict(params), "wet": wet, "bypass": bool(step.get("bypass", False)),
                    "atom": step.get("atom"), "note": step.get("note")})
    return out


def apply_chain(x, sr: int, chain, ctx: dict | None = None) -> tuple[np.ndarray, list[dict]]:
    """按顺序跑一条链。返回 (处理后的信号, 每一步的记录)。某一步出错就抛出，不留半成品。"""
    y = fx_base.as2d(x)
    steps = []
    for step in normalize_chain(chain):
        rec = {"fx": step["fx"], "atom": step["atom"], "wet": step["wet"], "bypass": step["bypass"]}
        if step["bypass"]:
            steps.append(rec)
            continue
        z, info = fx_base.run(get(step["fx"]), y, sr, step["params"], ctx)
        if step["wet"] < 1.0:
            z = step["wet"] * z + (1.0 - step["wet"]) * y
        rec["info"] = info
        steps.append(rec)
        y = z
    return y, steps


def _parse_value(text: str):
    low = text.strip().lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return json.loads(text)
    except ValueError:
        return text


def _describe(a: fx_base.Adapter) -> dict:
    return {"name": a.name, "stage": a.stage, "doc": a.doc, "needs": list(a.needs),
            "params": {k: {"default": p.default, "lo": p.lo, "hi": p.hi, "unit": p.unit, "choices": list(p.choices),
                           "doc": p.doc} for k, p in a.params.items()}}


def main(argv=None) -> int:
    import common

    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py fx", description="本地后期效果器：列出、查看、对一个文件跑一个效果器或一条链")
    sub = ap.add_subparsers(dest="cmd")
    p_list = sub.add_parser("list", help="列出登记过的适配器")
    p_list.add_argument("--stage")
    p_list.add_argument("--json", action="store_true")
    p_show = sub.add_parser("show", help="看一个适配器的参数")
    p_show.add_argument("name")
    p_apply = sub.add_parser("apply", help="对一个文件跑一个适配器或一条链，写出新文件")
    p_apply.add_argument("input")
    p_apply.add_argument("--out", required=True)
    p_apply.add_argument("--fx")
    p_apply.add_argument("--set", action="append", default=[], metavar="键=值")
    p_apply.add_argument("--chain")
    p_apply.add_argument("--sidechain")
    p_apply.add_argument("--bpm", type=float)
    args = ap.parse_args(argv)

    if args.cmd == "list":
        rows = [a for a in adapters().values() if not args.stage or a.stage == args.stage]
        rows.sort(key=lambda a: (fx_base.STAGES.index(a.stage), a.name))
        if args.json:
            print(json.dumps([_describe(a) for a in rows], ensure_ascii=False, indent=1))
        else:
            for a in rows:
                print(f"{a.stage:9s} {a.name:28s} {a.doc}")
            print(f"共 {len(rows)} 个适配器")
        return 0
    if args.cmd == "show":
        try:
            print(json.dumps(_describe(get(args.name)), ensure_ascii=False, indent=1))
        except KeyError as e:
            print(e.args[0])
            return 2
        return 0
    if args.cmd != "apply":
        ap.print_help()
        return 2

    src, dst = Path(args.input), Path(args.out)
    if not src.is_file():
        print(f"找不到输入文件: {src}")
        return 2
    if dst.resolve() == src.resolve():
        print("输出不能覆盖输入：处理结果一律写成新文件")
        return 2
    if bool(args.fx) == bool(args.chain):
        print("--fx 和 --chain 要给其中一个")
        return 2
    try:
        if args.chain:
            import yaml

            chain = yaml.safe_load(Path(args.chain).read_text(encoding="utf-8-sig"))
        else:
            params = {}
            for item in args.set:
                if "=" not in item:
                    print(f"--set 要写成 键=值: {item}")
                    return 2
                k, v = item.split("=", 1)
                params[k.strip()] = _parse_value(v)
            chain = [{"fx": args.fx, "params": params}]
        chain = normalize_chain(chain)
    except (KeyError, ValueError) as e:
        print(e.args[0] if e.args else str(e))
        return 2

    x, sr = common.read_audio(src)
    x = fx_base.as2d(x)
    ctx: dict = {}
    if args.bpm:
        ctx["bpm"] = float(args.bpm)
    if args.sidechain:
        sc, sc_sr = common.read_audio(Path(args.sidechain))
        if sc_sr != sr:
            print(f"键控信号的采样率（{sc_sr}）和输入（{sr}）不一样；不重采样")
            return 2
        sc = fx_base.as2d(sc)
        n = x.shape[0]
        ctx["sidechain"] = sc[:n] if sc.shape[0] >= n else np.vstack([sc, np.zeros((n - sc.shape[0], sc.shape[1]))])
    try:
        y, steps = apply_chain(x, sr, chain, ctx)
    except (ValueError, RuntimeError) as e:
        print(f"处理失败: {e}")
        return 1
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    dst.parent.mkdir(parents=True, exist_ok=True)
    common.write_wav(dst, y.astype(np.float32), sr, "FLOAT")
    report = {"tool": "sp.py fx apply", "script": "fx_registry.py", "created": common.now_iso(),
              "input": {"path": str(src), "sha256": common.sha256_file(src), "sample_rate": sr,
                        "peak_dbfs": common.db(float(np.max(np.abs(x))) if x.size else 0.0)},
              "output": {"path": str(dst), "subtype": "FLOAT", "peak_dbfs": common.db(peak)}, "steps": steps}
    common.write_json(dst.with_suffix(".fx.json"), report)
    print(f"写出 {dst}（{len([s for s in steps if not s['bypass']])} 步，峰值 {common.db(peak):.2f} dBFS）")
    import fx_repair

    for s in steps:
        if s["fx"] in fx_repair.ADAPTERS and not s["bypass"]:
            i = s["info"]
            print(f"  {s['fx']}：" + (f"做了，用了 {i['gate']['mix']:.0%}" if i.get("applied") else f"没动。{i.get('note', '')}"))
    if peak > 1.0:
        print("提醒: 峰值超过 0 dBFS。文件是 32-bit float，没有削波，但后面要留余量或过限幅。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
