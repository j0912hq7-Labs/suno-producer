"""fx_base.py — 本地后期效果器的公共约定（后期层，2026-12-22）。

这里只放约定和校验，不放任何处理算法。算法在 fx_core.py（滤波、动态、饱和、限幅）和 fx_space.py（空间、调制、
立体声、频谱修复、音高）；fx_registry.py 把两边的适配器合成一张表。后期配方（references/post/）只能点名表里的
适配器并给参数，不能带任何命令：执行器不认识的名字、不认识的参数一律拒绝。

约定
  信号    numpy float64，形状 (n, ch)，ch 为 1 或 2；采样率 sr 是 int。不重采样：处理内部可以过采样，出来必须回到 sr。
  适配器  func(x, sr, ctx=None, **params) -> (y, info)。y 和 x 等长、对齐（内部延迟自己补偿）、全是有限数。
          info 是 dict，放可核对的事实（如 max_gr_db、avg_gr_db、detected_hz）；没有可报的给 {}。
  ctx     dict，可选。键：sidechain（(n, ch) 的键控信号）、bpm、sections（[{name, start, end}] 秒）、f0、role、sr_native。
  依赖    只用标准库、numpy、scipy（铁律 15）。不得 import librosa、numba、pandas、pedalboard、resampy、sklearn、torch。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

STAGES = ("util", "eq", "dyn", "sat", "space", "mod", "stereo", "spectral", "pitch", "limit")


@dataclass(frozen=True)
class Param:
    """一个参数：默认值、范围、单位。choices 非空时只收其中的值；lo / hi 为 None 表示那一头不限。"""

    default: Any
    lo: float | None = None
    hi: float | None = None
    unit: str = ""
    choices: tuple = ()
    doc: str = ""


@dataclass(frozen=True)
class Adapter:
    """一个登记过的效果器。name 全小写、下划线；stage 是 STAGES 之一；needs 是它要用到的 ctx 键。"""

    name: str
    func: Callable
    params: dict = field(default_factory=dict)
    stage: str = "util"
    doc: str = ""
    needs: tuple = ()


def as2d(x) -> np.ndarray:
    """转成 float64 的 (n, ch)。单声道的一维数组变成 (n, 1)。"""
    a = np.asarray(x, dtype=np.float64)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2:
        raise ValueError(f"信号要是一维或二维数组，现在是 {a.ndim} 维")
    return a


def db2lin(db: float) -> float:
    return float(10.0 ** (float(db) / 20.0))


def lin2db(v, floor: float = 1e-12):
    return 20.0 * np.log10(np.maximum(np.abs(v), floor))


def clean_params(adapter: Adapter, params: dict | None) -> tuple[dict, list[str]]:
    """核对参数：不认识的键报错；超出范围的夹回范围并记一条说明；没给的用默认值。返回 (参数, 说明)。"""
    params = dict(params or {})
    unknown = sorted(set(params) - set(adapter.params))
    if unknown:
        raise ValueError(f"适配器 {adapter.name} 没有这些参数: {', '.join(unknown)}")
    out, notes = {}, []
    for key, spec in adapter.params.items():
        v = params.get(key, spec.default)
        if spec.choices:
            if v not in spec.choices:
                raise ValueError(f"{adapter.name}.{key} 只能是 {list(spec.choices)}，现在是 {v!r}")
        elif isinstance(v, bool) or v is None or isinstance(v, (str, list, tuple, dict)):
            pass
        else:
            f = float(v)
            if not np.isfinite(f):
                raise ValueError(f"{adapter.name}.{key} 不是有限数: {v!r}")
            if spec.lo is not None and f < spec.lo:
                notes.append(f"{adapter.name}.{key}={f:g} 低于下限，按 {spec.lo:g}{spec.unit}")
                f = float(spec.lo)
            if spec.hi is not None and f > spec.hi:
                notes.append(f"{adapter.name}.{key}={f:g} 高于上限，按 {spec.hi:g}{spec.unit}")
                f = float(spec.hi)
            v = int(round(f)) if isinstance(spec.default, int) and not isinstance(spec.default, bool) else f
        out[key] = v
    return out, notes


def run(adapter: Adapter, x, sr: int, params: dict | None = None, ctx: dict | None = None) -> tuple[np.ndarray, dict]:
    """按约定跑一个适配器，并核对输出：等长、同声道数、全是有限数。缺 ctx 键时报错，不静默跳过。"""
    x = as2d(x)
    ctx = dict(ctx or {})
    missing = [k for k in adapter.needs if ctx.get(k) is None]
    if missing:
        raise ValueError(f"适配器 {adapter.name} 需要 ctx 里的 {', '.join(missing)}")
    clean, notes = clean_params(adapter, params)
    y, info = adapter.func(x, int(sr), ctx=ctx, **clean)
    y = as2d(y)
    if y.shape != x.shape:
        raise RuntimeError(f"适配器 {adapter.name} 改了形状: {x.shape} -> {y.shape}")
    if not np.all(np.isfinite(y)):
        raise RuntimeError(f"适配器 {adapter.name} 输出里有非有限数")
    info = dict(info or {})
    if notes:
        info["param_notes"] = notes
    info["params"] = clean
    return y, info
