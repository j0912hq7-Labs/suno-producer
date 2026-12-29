"""moves.py 的自测：合成信号，断言都是能量出来的数。不联网、不碰真实项目。

用法    python selftest_moves.py
退出码  0 全部通过；1 有失败。末行“时间轴手法自测: N/M 通过”。
"""
from __future__ import annotations

import ast
import contextlib
import io
import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import moves as mv  # noqa: E402

SR = 48000
RESULTS: list[tuple[str, bool, str]] = []


def expect(name: str, ok, detail="") -> None:
    RESULTS.append((name, bool(ok), str(detail)))


def near(name: str, got: float, want: float, tol: float, unit: str = "") -> None:
    expect(name, math.isfinite(got) and abs(got - want) <= tol, f"量到 {got:.4f}{unit}，应为 {want:.4f} ±{tol:g}{unit}")


def raises(name: str, plan, x=None) -> None:
    try:
        mv.apply_moves(tone(440, 2.0) if x is None else x, SR, plan)
    except mv.PlanError as e:
        expect(name, True, str(e))
    except Exception as e:  # noqa: BLE001
        expect(name, False, f"抛的是 {type(e).__name__}: {e}")
    else:
        expect(name, False, "没有报错")


def tone(f: float, dur: float, amp: float = 0.25, ch: int = 2) -> np.ndarray:
    y = amp * np.sin(2 * np.pi * f * np.arange(int(dur * SR)) / SR)
    return np.repeat(y[:, None], ch, axis=1)


def rms_db(x) -> float:
    return 10 * math.log10(float(np.mean(np.square(x))) + 1e-20)


def seg(x, a: float, b: float) -> np.ndarray:
    return x[int(a * SR):int(b * SR)]


def one(x, **m):
    return mv.apply_moves(x, SR, {"bpm": 120, "moves": [m]})


def freq(x) -> float:
    """过零法量单音频率。"""
    m = x[:, 0]
    z = np.where((m[:-1] < 0) & (m[1:] >= 0))[0]
    fr = z + (-m[z]) / (m[z + 1] - m[z])
    return (len(fr) - 1) * SR / (fr[-1] - fr[0])


def test_clock() -> None:
    c = mv.Clock(120, 0.5, 4)
    near("位置：b1 就是 offset", c.seconds("b1"), 0.5, 1e-9, " s")
    near("位置：b3.2.5 换成秒", c.seconds("b3.2.5"), 0.5 + (8 + 1.5) * 0.5, 1e-9, " s")
    near("位置：分秒写法", c.seconds("1:02.5"), 62.5, 1e-9, " s")
    raises("位置：没给 bpm 却用小节", {"moves": [{"move": "mute", "from": "b1", "to": "b2"}]})
    raises("位置：拍超出一小节", {"bpm": 120, "moves": [{"move": "mute", "from": "b1.5", "to": "b2"}]})
    raises("计划：不认识的手法", {"moves": [{"move": "nope", "at": 1}]})
    raises("计划：不认识的键", {"moves": [{"move": "mute", "from": 0, "to": 1, "foo": 1}]})
    raises("计划：超出范围", {"moves": [{"move": "gain", "from": 0, "to": 1, "start_db": 60}]})
    raises("计划：结束早于开始", {"moves": [{"move": "mute", "from": 1, "to": 0.5}]})
    raises("计划：从文件末尾之后开始", {"moves": [{"move": "mute", "from": 5, "to": 6}]})
    raises("计划：空列表", {"moves": []})
    raises("计划：链里写了没登记的效果器", {"moves": [{"move": "fx", "from": 0, "to": 1, "chain": [{"fx": "magic"}]}]})


def test_window_moves() -> None:
    x = tone(440, 4.0)
    y, _ = one(x, move="mute", **{"from": 1.0, "to": 2.0})
    expect("静音：窗口里是零", np.max(np.abs(seg(y, 1.0, 1.98))) == 0.0)
    expect("静音：窗口外逐样本不变", np.array_equal(seg(y, 0, 0.98), seg(x, 0, 0.98)) and np.array_equal(seg(y, 2.0, 4.0), seg(x, 2.0, 4.0)))
    step = np.max(np.abs(np.diff(y[:, 0])))
    expect("静音：没有爆音", step <= np.max(np.abs(np.diff(x[:, 0]))) * 1.05, f"最大样本差 {step:.4f}")
    y, _ = one(x, move="gain", start_db=-6.0, **{"from": 1.0, "to": 2.0})
    near("增益：窗口里正好 −6 dB", rms_db(seg(y, 1.1, 1.9)) - rms_db(seg(x, 1.1, 1.9)), -6.0, 0.01, " dB")
    y, _ = one(x, move="gain", start_db=-12.0, end_db=0.0, **{"from": 1.0, "to": 3.0})
    near("增益渐变：中点 −6 dB", rms_db(seg(y, 1.95, 2.05)) - rms_db(seg(x, 1.95, 2.05)), -6.0, 0.1, " dB")
    x2 = tone(100, 4.0) + tone(1000, 4.0) + tone(9000, 4.0)

    def level(z, f, a, b):
        s = seg(z, a, b)[:, 0]
        t = np.arange(len(s)) / SR
        return 20 * math.log10(abs(2 * np.mean(s * np.exp(-2j * np.pi * f * t))) + 1e-12)

    y, _ = one(x2, move="filter", hpf_hz=300, lpf_hz=3400, **{"from": 1.0, "to": 3.0})
    expect("电话滤波：100 Hz 压 30 dB 以上", level(y, 100, 1.5, 2.5) < level(x2, 100, 1.5, 2.5) - 30, f"{level(y, 100, 1.5, 2.5):.1f} dB")
    expect("电话滤波：9 kHz 压 30 dB 以上", level(y, 9000, 1.5, 2.5) < level(x2, 9000, 1.5, 2.5) - 30, f"{level(y, 9000, 1.5, 2.5):.1f} dB")
    near("电话滤波：1 kHz 不动", level(y, 1000, 1.5, 2.5) - level(x2, 1000, 1.5, 2.5), 0.0, 0.1, " dB")
    y, _ = one(x2, move="sweep", kind="lpf", start_hz=300, end_hz=18000, **{"from": 0.5, "to": 3.5})
    expect("扫滤波：开头 9 kHz 听不到、结尾回来", level(y, 9000, 0.6, 0.9) < -60 and abs(level(y, 9000, 3.3, 3.48) - level(x2, 9000, 3.3, 3.48)) < 1.0,
           f"{level(y, 9000, 0.6, 0.9):.1f} / {level(y, 9000, 3.3, 3.48):.1f} dB")
    rng = np.random.default_rng(1)
    st = 0.1 * rng.standard_normal((4 * SR, 2))
    y, _ = one(st, move="width", start=0.0, **{"from": 1.0, "to": 2.0})
    expect("宽度 0：左右一样", np.max(np.abs(seg(y, 1.0, 1.98)[:, 0] - seg(y, 1.0, 1.98)[:, 1])) < 1e-12)
    expect("宽度：单声道和不变", np.max(np.abs(y.sum(axis=1) - st.sum(axis=1))) < 1e-12)
    raises("宽度：单声道文件报错", {"moves": [{"move": "width", "from": 0, "to": 1}]}, tone(440, 2.0, ch=1))
    y, _ = one(x, move="fx", chain=[{"fx": "gain", "params": {"gain_db": -3.0}}], **{"from": 1.0, "to": 2.0})
    near("窗口效果链：−3 dB", rms_db(seg(y, 1.1, 1.9)) - rms_db(seg(x, 1.1, 1.9)), -3.0, 0.01, " dB")
    y, _ = one(x, move="gate", pattern="x.", steps_per_beat=2, depth_db=-40, **{"from": 0.0, "to": 4.0})
    near("节奏门：120 BPM 八分，关的那半拍压 40 dB", rms_db(seg(y, 0.27, 0.48)) - rms_db(seg(x, 0.27, 0.48)), -40.0, 0.5, " dB")
    near("节奏门：开的那半拍不动", rms_db(seg(y, 0.02, 0.23)) - rms_db(seg(x, 0.02, 0.23)), 0.0, 0.1, " dB")
    x1k = tone(1000, 6.0)
    y, _ = one(x1k, move="wobble", wow_hz=0.5, wow_cents=30, flutter_cents=0, **{"from": 0.0, "to": 6.0})
    fs = [freq(seg(y, 1.0 + k * 0.05, 1.05 + k * 0.05)) for k in range(80)]
    near("走带抖动：最大偏移约 30 音分", 1200 * math.log2(max(fs) / 1000), 30.0, 2.0, " 音分")
    near("走带抖动：平均音高不变", 1200 * math.log2(float(np.mean(fs)) / 1000), 0.0, 1.0, " 音分")


def test_point_moves() -> None:
    x = tone(1000, 4.0)
    y, _ = one(x, move="tape_stop", at=1.0, length_s=1.0)
    near("停带：走到一半时速度减半", freq(seg(y, 1.48, 1.52)), 500.0, 12.0, " Hz")
    expect("停带：之后恢复原声", np.array_equal(seg(y, 2.0, 4.0), seg(x, 2.0, 4.0)))
    rng = np.random.default_rng(2)
    nz = 0.1 * rng.standard_normal((4 * SR, 2))
    y, _ = one(nz, move="stutter", at=1.0, slice_beats=0.25, repeats=4)
    m = int(0.125 * SR)
    a = SR
    k = int(0.004 * SR) + 1
    expect("口吃：第二块和第一块一样（去掉淡变）", np.allclose(y[a + m + k:a + 2 * m - k], nz[a + k:a + m - k]))
    expect("口吃：后面的原声不变", np.array_equal(y[a + 4 * m:], nz[a + 4 * m:]))
    click = np.zeros((6 * SR, 2))
    click[2 * SR:2 * SR + 480] = 0.5 * rng.standard_normal((480, 1))
    y, _ = one(click, move="throw", gain_db=-6, tail_s=3.0, **{"from": 1.99, "to": 2.05})
    d = np.abs(y - click).max(axis=1)
    first = int(np.argmax(d > 0.02)) / SR
    near("甩延迟：第一声回在附点八分之后", first, 2.0 + 0.375, 0.003, " s")
    expect("甩延迟：干声不变", np.max(d[:int(2.3 * SR)]) < 1e-9)
    note = np.zeros((5 * SR, 2))
    note[3 * SR:] = tone(330, 2.0)
    y, r = one(note, move="reverse_swell", at=3.0, length_s=1.5, gain_db=-6)
    add = y - note
    e = [rms_db(seg(add, 1.5 + 0.3 * i, 1.8 + 0.3 * i)) for i in range(5)]
    expect("倒放涌入：一段比一段响", all(b > a for a, b in zip(e, e[1:])), " ".join(f"{v:.0f}" for v in e))
    near("倒放涌入：到头时比音头低 6 dB", rms_db(seg(add, 2.9, 3.0)) - rms_db(seg(note, 3.0, 3.1)), -6.0, 0.3, " dB")
    expect("倒放涌入：落点之后不变", np.max(np.abs(add[3 * SR:])) == 0.0)
    y, _ = one(note, move="reverse_swell", at=3.0, length_s=0.5, source_s=0.5, reverb=False)
    expect("直接倒放：只动落点前 0.5 秒", np.max(np.abs(seg(y - note, 0, 2.49))) == 0.0 and np.max(np.abs(seg(y - note, 2.6, 3.0))) > 0.01)
    y, r = one(np.zeros((4 * SR, 2)), move="reverse_swell", at=3.0)
    expect("倒放涌入：落点没声音就跳过并说明", "warning" in r[0] and np.max(np.abs(y)) == 0.0)
    for kind in ("sub_drop", "riser", "downlifter", "zap", "impact"):
        z = mv.make_sfx(kind, SR, 1.0, -12.0)
        near(f"音效 {kind}：峰值 −12 dBFS", 20 * math.log10(np.max(np.abs(z))), -12.0, 0.01, " dB")
        expect(f"音效 {kind}：同一种子结果一样", np.array_equal(z, mv.make_sfx(kind, SR, 1.0, -12.0)))
    z = mv.make_sfx("riser", SR, 2.0, -12.0)
    expect("上扬：后半比前半响 15 dB 以上", rms_db(z[SR:]) - rms_db(z[:SR]) > 15)
    y, r = mv.apply_moves(np.zeros((4 * SR, 2)), SR, {"bpm": 120, "moves": [{"move": "sfx", "kind": "riser", "end_at": "b2", "length_beats": 2}]})
    near("音效：end_at 倒推起点", r[0]["start_s"], 1.0, 1e-6, " s")


def test_place_and_cli(tmp: Path) -> None:
    common.write_wav(tmp / "hit.wav", tone(200, 0.2), SR)
    common.write_wav(tmp / "hit44.wav", tone(200, 0.2)[: int(0.2 * 44100)], 44100)
    y, r = mv.apply_moves(np.zeros((2 * SR, 2)), SR, [{"move": "place", "file": "hit.wav", "at": 0.5, "pan": -1.0}], tmp)
    expect("放音效：只在左边", np.max(np.abs(y[:, 1])) < 1e-6 and np.max(np.abs(y[:, 0])) > 0.3, f"{np.abs(y).max(axis=0)}")
    try:
        mv.apply_moves(np.zeros((2 * SR, 2)), SR, [{"move": "place", "file": "hit44.wav", "at": 0.5}], tmp)
        expect("放音效：采样率不同先拒绝", False)
    except mv.PlanError as e:
        expect("放音效：采样率不同先拒绝", "resample" in str(e), e)
    _, r = mv.apply_moves(np.zeros((2 * SR, 2)), SR, [{"move": "place", "file": "hit44.wav", "at": 0.5, "resample": True}], tmp)
    expect("放音效：点名转换后记进报告", r[0].get("resampled_to") == SR)
    src, out, plan = tmp / "输入.wav", tmp / "o" / "输出.wav", tmp / "plan.yaml"
    common.write_wav(src, tone(440, 3.0), SR)
    sha = common.sha256_file(src)
    plan.write_text("bpm: 120\nmoves:\n  - {move: mute, from: b1.3, to: b2}\n", encoding="utf-8")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = mv.main(["apply", str(src), "--plan", str(plan), "--out", str(out)])
        same = mv.main(["apply", str(src), "--plan", str(plan), "--out", str(src)])
        plan.write_text("moves: [{move: mute, from: b1, to: b2}]\n", encoding="utf-8")
        bad = mv.main(["apply", str(src), "--plan", str(plan), "--out", str(out)])
        lst = mv.main(["list", "--json"])
    y, sr = common.read_audio(out)
    rep = json.loads(out.with_suffix(".moves.json").read_text(encoding="utf-8"))
    expect("命令行：写出新文件和报告", code == 0 and sr == SR and len(y) == 3 * SR and rep["moves"][0]["start_s"] == 1.0, buf.getvalue()[-300:])
    expect("命令行：原文件没动", common.sha256_file(src) == sha and rep["input_sha256"] == sha)
    expect("命令行：不许覆盖输入，计划有误返回 2", same == 2 and bad == 2 and lst == 0)
    tree = ast.parse(Path(mv.__file__).read_text(encoding="utf-8"))
    names = {(n.module or "").split(".")[0] if isinstance(n, ast.ImportFrom) else a.name.split(".")[0]
             for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    extra = names - set(sys.stdlib_module_names) - {"numpy", "scipy", "yaml", "common", "fx_base", "fx_space", "fx_registry", "cut_audio"}
    extra -= {"instrument_upgrade", "versions"}  # flam 找击打、slowed 变速；这两个也只用主环境的库
    expect("只用主环境允许的库", not extra, extra)


def main(argv=None) -> int:
    common.utf8_stdio()
    test_clock()
    test_window_moves()
    test_point_moves()
    with tempfile.TemporaryDirectory() as d:
        test_place_and_cli(Path(d))
    ok = sum(r[1] for r in RESULTS)
    for name, good, detail in RESULTS:
        print(f"[{'PASS' if good else 'FAIL'}] {name}" + ("" if good else f"  {detail}"))
    print(f"时间轴手法自测: {ok}/{len(RESULTS)} 通过")
    return 0 if ok == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
