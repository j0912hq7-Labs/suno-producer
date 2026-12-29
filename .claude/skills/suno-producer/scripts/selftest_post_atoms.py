"""selftest_post_atoms.py — 后期原子库（post_atoms.py 和 references/post/ 的原子、链预设、旁表）的自测。

用法  sp.py selftest-post --only post-atoms     （也可以单独跑：python selftest_post_atoms.py [--only 关键字] [--quick]）
输出  逐条 [PASS] / [FAIL]，末行“后期原子自测: N/M 通过”。
退出码  0 全过；1 有没过的。

全部用自己合成的信号，不读 projects，不联网；临时文件写在系统临时目录，跑完删掉。
--quick 不跑“每条有适配器的原子都真的跑一遍”那一节（那一节占大半时间）。
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import fx_base  # noqa: E402
import fx_registry  # noqa: E402
import post_atoms as pa  # noqa: E402
import post_measure as pm  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
SR = 48000
CTX = {"bpm": 98.0, "key": "C", "scale": "major"}


def check(name: str, ok, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""), flush=True)


def raises(name: str, fn, word: str) -> None:
    """要报 PostAtomError，而且话里有 word。"""
    try:
        fn()
    except pa.PostAtomError as e:
        check(name, word in str(e), " ".join(str(e).split())[:110])
    except Exception as e:  # noqa: BLE001
        check(name, False, f"报的是 {type(e).__name__}: {e}")
    else:
        check(name, False, "没有报错")


# ---------------------------------------------------------------- 合成信号（约 2 秒）
def _decay(n: int, t: float) -> np.ndarray:
    return np.exp(-np.arange(n) / SR / t)


def voice(sec: float = 2.0, f0: float = 220.0) -> np.ndarray:
    """像人声的东西：带颤音的谐波串，两句，中间停 0.3 秒，每句开头有一段齿音，低处有一点噪声。"""
    n = int(sec * SR)
    t = np.arange(n) / SR
    ph = 2 * np.pi * np.cumsum(f0 * 2 ** (0.2 / 12 * np.sin(2 * np.pi * 5.5 * t))) / SR
    x = sum(np.sin(k * ph) / k ** 1.3 for k in range(1, 25))
    env = np.clip(np.minimum((t % (sec / 2)) / 0.03, (sec / 2 - 0.3 - t % (sec / 2)) / 0.05), 0, 1)
    r = np.random.default_rng(3)
    s = np.diff(r.standard_normal(n + 1)) * (((t % (sec / 2)) < 0.09) & ((t % (sec / 2)) > 0.02)) * 0.12
    y = 0.12 * x * env + s + 2e-4 * r.standard_normal(n)
    return np.column_stack([y, 0.96 * y + 1e-4 * r.standard_normal(n)])


def drums(sec: float = 2.0) -> np.ndarray:
    n = int(sec * SR)
    x = np.zeros(n)
    r = np.random.default_rng(5)
    for k in range(int(sec / 0.25)):
        i = int(k * 0.25 * SR)
        m = min(n - i, int(0.22 * SR))
        t = np.arange(m) / SR
        if k % 4 == 0:
            x[i:i + m] += 0.6 * np.sin(2 * np.pi * (50 * t + 1.2 * (1 - np.exp(-t / 0.02)))) * np.exp(-t / 0.09)
        elif k % 4 == 2:
            x[i:i + m] += 0.35 * (r.standard_normal(m) * np.exp(-t / 0.05) + np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.06))
        x[i:i + m] += 0.12 * np.diff(r.standard_normal(m + 1)) * np.exp(-t / 0.02)
    w = 0.02 * r.standard_normal((n, 2)) * np.exp(-((np.arange(n) / SR) % 0.5) / 0.1)[:, None]
    return np.column_stack([x, x]) * 0.8 + w


def bass(sec: float = 2.0) -> np.ndarray:
    n = int(sec * SR)
    t = np.arange(n) / SR
    f = np.where((t % 1.0) < 0.5, 55.0, 73.4)
    ph = 2 * np.pi * np.cumsum(f) / SR
    e = np.exp(-(t % 0.5) / 0.4) * np.clip((t % 0.5) / 0.005, 0, 1)
    y = 0.35 * (np.sin(ph) + 0.4 * np.sin(2 * ph) + 0.15 * np.sin(3 * ph)) * e
    return np.column_stack([y, y])


def pad(sec: float = 2.0) -> np.ndarray:
    n = int(sec * SR)
    t = np.arange(n) / SR
    ch = [sum(np.sin(2 * np.pi * f * (1 + d) * t + p) / k for k, f in enumerate((261.6, 329.6, 392.0, 523.3), 1)) for d, p in ((0.0, 0.0), (0.0015, 0.9))]
    e = 0.6 + 0.4 * np.exp(-(t % 0.5) / 0.15)
    return 0.08 * np.column_stack(ch) * e[:, None]


def signals() -> dict[str, np.ndarray]:
    s = {"voice": voice(), "drums": drums(), "bass": bass(), "pad": pad()}
    s["mix"] = 0.7 * (s["voice"] + s["drums"] + s["bass"] + s["pad"])
    return s


PICK = {"lead_vocals": "voice", "rap_vocal": "voice", "backing_vocals": "voice", "vocal_bus": "voice", "drums": "drums", "percussion": "drums", "drum_bus": "drums",
        "bass": "bass", "bass_bus": "bass", "mixbus": "mix", "master": "mix", "returns": "voice"}


def side_for(sig: dict, key: str | None) -> np.ndarray:
    return sig[{"drums": "drums", "bass": "bass", "music_bus": "pad"}.get(key or "", "voice")]


# ---------------------------------------------------------------- 1 全库
def t_library(lib: dict) -> None:
    R = pa.check(lib)
    check("全库核对没有错误", not R.errors, "；".join(f"{w}: {m}" for w, m in R.errors[:3]) or f"{R.counts['atoms']} 条")
    check("全库核对没有提醒", not R.warns, "；".join(f"{w}: {m}" for w, m in R.warns[:3]))
    A = lib["atoms"].values()
    check("后期原子不少于 250 条", len(lib["atoms"]) >= 250, str(len(lib["atoms"])))
    per = {st: sum(a["stage"] == st for a in A) for st in lib["schema"]["stages"]}
    check("十二个阶段都有原子", len(per) == 12 and min(per.values()) > 0, " ".join(f"{k}{v}" for k, v in per.items()))
    check("状态都是待确认假设", all(a["status"] == "assumption" for a in A))
    m = lib["local"]["map"]
    check("旁表不少于 80 条", len(m) >= 80, str(len(m)))
    check("旁表每条都写了怎么补", all(str(r.get("how") or "").strip() for r in m.values()))
    d1 = {}
    for a in A:
        if a["adapter"] == "none":
            continue
        k = (a["adapter"], json.dumps(a["params"], sort_keys=True, ensure_ascii=False), json.dumps(a["when"], sort_keys=True, ensure_ascii=False))
        d1.setdefault(k, []).append(a["id"])
    same = [v for v in d1.values() if len(v) > 1]
    check("没有参数和触发完全一样的两条", not same, str(same[:3]))
    levels = {"lufs_i", "true_peak_dbtp", "rms_dbfs", "active_rms_dbfs", "sample_peak_dbfs"}
    odd = [a["id"] for a in A if a["verify"].get("metric") in levels and a["adapter"] not in ("gain", "lufs_gain", "limiter_tp", "ducker", "none")]
    check("响度和峰值指标只用来验收调电平、闪避、限幅的原子", not odd, str(odd[:5]))
    music = [f for a in A for f in a if f in ("axis", "budget", "style_words")]
    check("后期原子里没有混进十维音乐原子的字段", not music)


# ---------------------------------------------------------------- 2 格式校验的反例
def t_bad(lib: dict) -> None:
    def errs(change, atom: str = "VOC.eq.mud") -> str:
        L = dict(lib)
        L["atoms"] = dict(lib["atoms"])
        a = copy.deepcopy(lib["atoms"][atom])
        L["atoms"][atom] = a
        change(a)
        R = pa.Report()
        pa._check_atom(a, L, fx_registry.adapters(), R)
        return "；".join(m for _, m in R.errors)

    def want(name: str, change, word: str, atom: str = "VOC.eq.mud") -> None:
        e = errs(change, atom)
        check(f"反例：{name}", word in e, (e or "没报错")[:110])

    check("原样的这一条没有错误", errs(lambda a: None) == "")
    first = next(iter(lib["atoms"]["VOC.eq.mud"]["params"]))
    want("缺 source", lambda a: a.pop("source"), "source")
    want("source 是空的", lambda a: a.update(source=" "), "source")
    want("缺 fallback", lambda a: a.pop("fallback"), "fallback")
    want("多了不认识的字段", lambda a: a.update(command="sp.py x"), "不认识的字段")
    want("阶段不在清单里", lambda a: a.update(stage="vocals"), "没有这个阶段")
    want("角色不在清单里", lambda a: a.update(roles=["singer"]), "没有这个角色")
    want("流派族不在清单里", lambda a: a.update(family=["polka"]), "family")
    want("适配器不存在", lambda a: a.update(adapter="magic_eq"), "没有这个适配器")
    want("参数名不存在", lambda a: a["params"].update(warmth={"value": 1, "unit": "无", "range": [0, 1]}), "没有参数 warmth")
    want("参数超出适配器范围", lambda a: a["params"][first].update(value=9e5, range=[1, 9e5]), "超出适配器范围")
    want("默认值不在自己的推荐范围里", lambda a: a["params"][first].update(range=[600, 700]), "不在自己写的范围")
    want("单位写错", lambda a: a["params"][first].update(unit="kHz"), "单位")
    want("没写推荐范围", lambda a: a["params"][first].pop("range"), "range")
    want("绑定到不存在的指标", lambda a: a["params"][first].update({"from": {"metric": "mud_index"}}), "不存在的指标")
    want("触发用了不存在的指标", lambda a: a.update(when={"metric": "mud_index", "op": ">", "value": 1}), "没有这个指标")
    want("触发的比较符不对", lambda a: a.update(when={"metric": "band_low_mid_db", "op": "~", "value": 1}), "op 只能是")
    want("触发用了处理前后对比的指标", lambda a: a.update(when={"metric": "null_residual_db", "op": ">", "value": -30}), "不能用处理前后对比")
    want("触发和 targets 里的规则对不上", lambda a: a["when"].update(value=-0.123), "对不上", next(i for i, a in lib["atoms"].items() if isinstance(a["when"], dict) and a["when"].get("rule") and _num(a["when"]["value"])))
    want("验收用了不存在的指标", lambda a: a.update(verify={"metric": "sounds_good", "op": ">", "value": 0}), "没有这个指标")
    want("有适配器又是测量触发的，只靠听来验收", lambda a: a.update(verify={"ear": True}, ear={"question": "?", "options": ["一", "二"]}), "不能只靠听")
    want("听题多于 3 个选项", lambda a: a.update(ear={"question": "?", "options": ["一", "二", "三", "四"]}), "2 到 3 个选项")
    want("conflicts 指向不存在的原子", lambda a: a.update(conflicts=["VOC.eq.nothing"]), "不存在")
    want("状态不在清单里", lambda a: a.update(status="verified"), "status")
    want("减半却没写减哪个", lambda a: (a.update(fallback="halve"), a.pop("amount", None)), "amount")
    want("没有适配器又没写 tool", lambda a: a.update(adapter="none", params={}), "tool")
    want("tool 点了没登记也不在计划里的命令", lambda a: a.update(tool="sp.py make-magic"), "没有这个命令", next(i for i, a in lib["atoms"].items() if a["adapter"] == "none"))
    want("用音符长度却没写 needs", lambda a: a.pop("needs"), "needs", next(i for i, a in lib["atoms"].items() if (a["params"].get("note") or {}).get("value")))
    want("侧链处理没写键控轨", lambda a: a.pop("key_from"), "key_from", next(i for i, a in lib["atoms"].items() if a["adapter"] == "ducker"))

    def chain_errs(role: str, change) -> str:
        doc = copy.deepcopy(lib["chains"][role])
        change(doc["families"])
        R = pa.Report()
        pa._check_chain(role, doc, "role", lib, fx_registry.adapters(), R)
        return "；".join(m for _, m in R.errors)

    def wantc(name: str, change, word: str, role: str = "lead_vocals") -> None:
        e = chain_errs(role, change)
        check(f"反例（链）：{name}", word in e, (e or "没报错")[:110])

    check("原样的主唱链没有错误", chain_errs("lead_vocals", lambda f: None) == "")
    wantc("引用不存在的原子", lambda f: f["default"]["steps"].append("VOC.eq.nothing"), "不存在")
    wantc("用了不适用这个角色的原子", lambda f: f["default"]["steps"].append("DRM.comp.parallel"), "不适用于")
    wantc("同一条出现两次", lambda f: f["default"]["steps"].append("PRE.gain.restore-level"), "两次")
    wantc("工作电平没有还原", lambda f: f["default"]["steps"].remove("PRE.gain.restore-level"), "成对")
    wantc("发送到不存在的返回", lambda f: f["default"]["sends"].append({"to": "cave", "level_db": -12}), "returns")
    wantc("发送电平离谱", lambda f: f["default"]["sends"][0].update(level_db=40), "level_db")
    wantc("别的族没写继承", lambda f: f.update(rock={"steps": ["VOC.eq.mud"]}), "extends")
    wantc("去掉上一级没有的步骤", lambda f: f.update(rock={"extends": "default", "remove": ["DRM.comp.parallel"]}), "不在上一级")
    wantc("预设不存在", lambda f: f["default"]["steps"].append({"atom": "VOC.tune.global-offset", "preset": "huge"}), "预设")

    def local_errs(change) -> str:
        L = dict(lib)
        L["local"] = copy.deepcopy(lib["local"])
        change(L["local"])
        R = pa.Report()
        pa._check_local(L, fx_registry.adapters(), R, {i for i in [*lib["local"]["map"], *lib["local"]["why_none"]]})
        return "；".join(m for _, m in R.errors)

    k0 = next(iter(lib["local"]["map"]))
    check("原样的旁表没有错误", local_errs(lambda d: None) == "")
    for name, change, word in (
        ("音乐原子 id 不存在", lambda d: d["map"].update({"T.nothing.here": d["map"][k0]}), "没有这个 id"),
        ("后期原子不存在", lambda d: d["map"][k0].update(post=["VOC.eq.nothing"]), "不存在"),
        ("没写怎么补", lambda d: d["map"][k0].pop("how"), "how"),
        ("两头都写了", lambda d: d["why_none"].update({k0: "做不了"}), "同时写在"),
        ("什么都没接", lambda d: (d["map"][k0].pop("post", None), d["map"][k0].pop("sends", None)), "至少写一个"),
    ):
        e = local_errs(change)
        check(f"反例（旁表）：{name}", word in e, (e or "没报错")[:110])

    for w in ("去水印", "躲检测", "undetectable"):
        L = dict(lib)
        L["atoms"] = {**lib["atoms"], "REP.x.y": {**lib["atoms"]["VOC.eq.mud"], "id": "REP.x.y", "what": f"处理一下，用来{w}"}}
        R = pa.Report()
        pa._check_banned(L, R)
        check(f"反例：用途里写了“{w}”会报错", any("禁用" in m for _, m in R.errors))
    R = pa.Report()
    pa._check_banned(lib, R)
    check("现有的库里没有禁用的用途", not R.errors, str(R.errors[:2]))


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def t_load(lib: dict, tmp: Path) -> None:
    root = tmp / "post"
    shutil.copytree(pa.ROOT / "atoms", root / "atoms")
    shutil.copytree(pa.ROOT / "chains", root / "chains")
    shutil.copy(pa.ROOT / "schema.yaml", root / "schema.yaml")
    p = root / "atoms" / "space.yaml"
    txt = p.read_text(encoding="utf-8")
    one = lib["atoms"]["VOC.eq.mud"]
    p.write_text(txt + "\n" + json.dumps([{k: v for k, v in one.items() if not k.startswith("_")}], ensure_ascii=False)[1:-1].join(["- ", "\n"]), encoding="utf-8", newline="\n")
    L = pa.load_library(root)
    check("同一个 id 写了两次会记下来", L["dup"] == [("VOC.eq.mud", "vocal.yaml", "space.yaml")], str(L["dup"]))
    p.write_text("- id: [没有收尾", encoding="utf-8")
    pa._load_library.cache_clear()
    raises("坏掉的 YAML 报出文件名", lambda: pa.load_library(root), "space.yaml")
    raises("数据夹不存在时说清楚", lambda: pa.load_library(tmp / "没有"), "没有这个文件")
    L = pa.load_library()
    L["atoms"]["VOC.eq.mud"]["name"] = "改掉"
    check("改了拿到手的库，不影响下一次读", pa.load_library()["atoms"]["VOC.eq.mud"]["name"] != "改掉")


# ---------------------------------------------------------------- 3 继承
def t_extends(lib: dict) -> None:
    doc = {"families": {
        "default": {"steps": ["A", {"atom": "B", "params": {"x": 1, "y": 2}}, {"atom": "C", "preset": "p", "params": {"z": 3}}], "sends": [{"to": "plate", "level_db": -16}]},
        "pop": {"extends": "default", "set": {"B": {"params": {"x": 9}}}, "add": [{"atom": "D", "after": "A"}], "set_sends": {"plate": {"level_db": -12}, "slap": {"level_db": -20}}},
        "rnb": {"extends": "pop", "remove": ["A"], "set": {"C": {"preset": "q"}}, "add": [{"atom": "E", "before": "B"}, {"atom": "F"}], "set_sends": {"plate": None}},
        "loop1": {"extends": "loop2"}, "loop2": {"extends": "loop1"},
    }}
    s, snd, path = pa._expand(copy.deepcopy(doc), "pop")
    check("继承：加步骤放在点名的那条后面", [x["atom"] for x in s] == ["A", "D", "B", "C"], str([x["atom"] for x in s]))
    check("继承：只改写到的参数，别的留着", s[2]["params"] == {"x": 9, "y": 2}, str(s[2]))
    check("继承：发送改电平、加一路", snd == [{"to": "plate", "level_db": -12}, {"to": "slap", "level_db": -20}], str(snd))
    s, snd, path = pa._expand(copy.deepcopy(doc), "rnb")
    check("继承两级：路径、去掉、插到前面、加在末尾", path == ["default", "pop", "rnb"] and [x["atom"] for x in s] == ["D", "E", "B", "C", "F"], f"{path} {[x['atom'] for x in s]}")
    check("继承：换预设时，上一级写死的参数不留", s[3] == {"atom": "C", "preset": "q"}, str(s[3]))
    check("继承：发送写 null 就是去掉", [x["to"] for x in snd] == ["slap"], str(snd))
    s0, _, _ = pa._expand(copy.deepcopy(doc), "default")
    check("继承：展开下一级不改上一级", [x["atom"] for x in s0] == ["A", "B", "C"] and s0[1]["params"]["x"] == 1)
    raises("继承绕圈会报错", lambda: pa._expand(doc, "loop1"), "绕圈")
    a, b = pa.load_chain("lead_vocals", None, lib), pa.load_chain("lead_vocals", "default", lib)
    check("不写族等于 default", a["steps"] == b["steps"])
    miss = next(((r, f) for r in lib["chains"] for f in lib["schema"]["families"] if f not in lib["chains"][r]["families"]), None)
    check("没单独写的族用 default 的写法", miss is None or pa.load_chain(*miss, lib)["steps"] == pa.load_chain(miss[0], "default", lib)["steps"], str(miss))
    raises("没有这条链时列出可用的", lambda: pa.load_chain("kazoo", None, lib), "可用")
    raises("没有这个族时列出可用的", lambda: pa.load_chain("drums", "polka", lib), "可用")
    for r in ("vocal_bus", "plate"):
        check(f"总线和返回也能展开：{r}", len(pa.load_chain(r, "pop", lib)["steps"]) > 0)


# ---------------------------------------------------------------- 4 展开
BASE = {"lufs_i": -23.0}


def one(aid: str, m: dict, **k) -> dict:
    return pa.resolve([aid], {**BASE, **m}, **k)[0]


def t_resolve(lib: dict) -> None:
    A = lib["atoms"]
    s = one("BAS.low.mono", {"low_corr": 0.5})
    check("触发：越线就跑，写明依据", s["status"] == "run" and "low_corr=0.5" in s["reason"] and s["evidence"]["limit"] == 0.9, s["reason"])
    s = one("BAS.low.mono", {"low_corr": 0.98})
    check("没触发：跳过并写出数和线", s["status"] == "skip" and "0.98" in s["reason"] and "0.9" in s["reason"], s["reason"])
    s = one("BAS.low.mono", {})
    check("缺指标：跳过并写明缺哪个，不当成没问题", s["status"] == "skip" and "缺指标 low_corr" in s["reason"], s["reason"])
    aid = next(i for i, a in A.items() if a["when"] == "always" and a["adapter"] != "none" and not a.get("needs") and not i.startswith("PRE.gain."))
    check("恒做：没有数也跑", one(aid, {})["status"] == "run", aid)
    aid = next(i for i, a in A.items() if a["when"] == "request" and a["adapter"] != "none" and not a.get("needs") and not a.get("family"))
    check("点名才做：没点名不跑", one(aid, {})["status"] == "skip", aid)
    check("点名才做：点了就跑", one(aid, {}, want=[aid])["status"] == "run")
    s = one("BAS.low.mono", {"low_corr": 0.98}, want=["BAS.low.mono"])
    check("点名能让没触发的也跑，并留下原来的数", s["status"] == "run" and "0.98" in s["reason"], s["reason"])
    s = one("BAS.low.mono", {"low_corr": 0.5}, skip_ids=["BAS.low.mono"])
    check("点名跳过", s["status"] == "skip" and "点名跳过" in s["reason"])
    raises("点名不存在的原子会报错", lambda: one("BAS.low.mono", {}, want=["X.y.z"]), "没有这些原子")
    m = {"stem_rel_lu": -3.0, "vocal_to_inst_db": -4.0, "shared_db": -30.0}
    s = one("VOC.level.lead", m)
    check("推子：拉到区间内侧，不拉到中点", s["status"] == "run" and 0 < s["params"]["gain_db"] <= 3, str(s["params"]))
    s2 = one("VOC.level.lead", {**m, "vocal_to_inst_db": 9.0})
    check("推子：太响时往下拉", s2["status"] == "run" and s2["params"]["gain_db"] < 0, str(s2["params"]))
    s = one("VOC.level.lead", {**m, "shared_db": -3.0})
    check("不适合做的条件：触发了也跳过", s["status"] == "skip" and "虽然触发" in s["reason"], s["reason"])
    s = one("REP.res.dynamic", {"resonance_max_db": 9.0, "resonance_max_hz": 1234.0})
    check("绑定：频率取自量到的共振点", s["params"].get("freq_hz") == 1234.0, str(s["params"].get("freq_hz")))
    s = one("REP.res.dynamic", {"resonance_max_db": 9.0, "resonance_max_hz": 15000.0})
    check("绑定：越界时夹回推荐范围，并写明", s["params"]["freq_hz"] == A["REP.res.dynamic"]["params"]["freq_hz"]["range"][1] and any("夹到推荐范围" in n for n in s["notes"]), str(s["notes"]))
    s = one("REP.res.dynamic", {"resonance_max_db": 9.0})
    check("绑定：没量到就用默认值，并写明", s["params"]["freq_hz"] == A["REP.res.dynamic"]["params"]["freq_hz"]["value"] and any("默认值" in n for n in s["notes"]), str(s["notes"]))
    note = next(i for i, a in A.items() if (a["params"].get("note") or {}).get("value") and a["when"] != "request")
    check("要速度的：没给 bpm 就跳过并说明", "bpm" in one(note, {})["reason"] and one(note, {})["status"] == "skip", note)
    check("要速度的：给了 bpm 就跑", one(note, {}, context=CTX)["status"] == "run")
    s = one("VOC.tune.light", {"pitch_dev_p90_cents": 40.0}, context={"key": "F#", "scale": "minor"})
    check("修音：调取自项目，不用原子里的默认值", s["status"] == "run" and (s["params"]["key"], s["params"]["scale"]) == ("F#", "minor"), str((s["params"].get("key"), s["params"].get("scale"))))
    man = next(i for i, a in A.items() if a["adapter"] == "none" and a["when"] == "always")
    s = one(man, {})
    check("没有适配器的：标成要别的命令，不进 fx 链", s["status"] == "manual" and s["tool"] and not pa.to_fx_chain([s]), man)
    pair = next(((i, c) for i, a in A.items() for c in a.get("conflicts") or [] if a["adapter"] != "none" and A[c]["adapter"] != "none" and not a.get("needs") and not A[c].get("needs")), None)
    r = pa.resolve([pair[1], pair[0]], BASE, want=pair)
    check("冲突：只留前面那条", [x["status"] for x in r] == ["run", "skip"] and "冲突" in r[1]["reason"], f"{pair} {r[1]['reason']}")
    fam = next(i for i, a in A.items() if a.get("family") and a["when"] == "always" or a.get("family") and isinstance(a["when"], dict))
    out = next(f for f in lib["schema"]["families"] if f != "default" and f not in A[fam]["family"])
    check("流派族不对就不做", "只用在" in one(fam, {}, family=out)["reason"], f"{fam} / {out}")
    # 前面的步骤会改变后面的数
    ch = pa.load_chain("lead_vocals", "pop", lib)
    hot = {**BASE, "momentary_spread_lu": 9.0, "crest_db": 20.0, "hpf_safe_hz": 90.0, "sibilance_db": -5.0, "sibilance_max_db": -1.0, "subsonic_share_db": -20.0}
    r = pa.resolve(ch, hot, context=CTX)
    rc = [x for x in r if x["status"] == "recheck"]
    check("前面的步骤会改变触发数的，标成重新量", bool(rc) and all("会改变这个数" in x["reason"] for x in rc), ", ".join(x["atom"] for x in rc))
    if rc:
        a = A[rc[0]["atom"]]
        c = a["when"] if isinstance(a["when"], dict) else None
        if c:
            lim = c["value"][1] if isinstance(c["value"], list) else c["value"]
            far = {">": lim + 50, ">=": lim + 50, "<": lim - 50, "<=": lim - 50, "abs>": abs(lim) + 50, "outside": lim + 50}.get(c["op"])
            calm = {">": lim - 50, ">=": lim - 50, "<": lim + 50, "<=": lim + 50, "abs>": 0.0, "outside": lim - 1e-6}.get(c["op"])
            hi = {x["metric"]: {">": x["value"] + 50 if _num(x["value"]) else 0, "<": x["value"] - 50 if _num(x["value"]) else 0}.get(x["op"], 0) for x in c.get("also") or []}
            check("重新量以后再定：越线的跑，没越的跳过", pa.recheck(rc[0], {**BASE, **hi, c["metric"]: far}, CTX)["status"] == "run" and pa.recheck(rc[0], {**BASE, **hi, c["metric"]: calm}, CTX)["status"] == "skip", rc[0]["atom"])
    # 工作电平
    ids = [x["atom"] for x in r if x["status"] == "run"]
    check("工作电平在最前，还原在最后", ids[0] == "PRE.gain.work-level" and "PRE.gain.restore-level" in ids[-2:], " → ".join(ids))
    quiet = pa.resolve([{"atom": "PRE.gain.work-level"}, {"atom": "BAS.low.mono"}, {"atom": "PRE.gain.restore-level"}], {**BASE, "low_corr": 1.0})
    check("中间什么都不跑时，不白白调工作电平", all(x["status"] == "skip" for x in quiet))
    k = next(((i, n) for i, a in A.items() for n, p in a["params"].items() if (p.get("from") or {}).get("metric") in pa.LEVEL_METRICS and not p["from"].get("raw") and a["when"] != "request" and a["stage"] in ("vocal", "drums", "bass", "music", "repair")), None)
    if k:
        mt = A[k[0]]["params"][k[1]]["from"]["metric"]
        P = A[k[0]]["params"][k[1]]
        sc, of = float(P["from"].get("scale", 1)), P["from"].get("offset", 0)
        mid = sum(P["range"]) / 2
        v = (mid - float(of)) / sc if of != "edge" else -30.0
        a1 = pa.resolve([k[0]], {"lufs_i": -23.0, mt: v}, want=[k[0]], context=CTX)[0]["params"][k[1]]
        a2 = pa.resolve(["PRE.gain.work-level", k[0]], {"lufs_i": -23.0, mt: v}, want=[k[0]], context=CTX)[1]["params"][k[1]]
        check("绝对电平类的参数跟着工作电平移", abs((a2 - a1) - 5.0 * sc) < 0.6, f"{k[0]}.{k[1]}: {a1} → {a2}（工作电平抬了 5 dB）")
    # 静音占位
    sil = pa.resolve(ch, {"metrics": {"lufs_i": None}, "detail": {"silent": True}})
    check("静音占位的轨整条跳过", all(x["status"] == "skip" for x in sil))
    # 按族换数
    rid = next(i for i, a in A.items() if isinstance(a["when"], dict) and a["when"].get("rule") and not a.get("family") and pa._rules("default").get(a["when"]["rule"], {}).get("value") != pa._rules("jazz_acoustic").get(a["when"]["rule"], pa._rules("default").get(a["when"]["rule"])).get("value")) if _family_diff(A) else None
    if rid:
        d, j = (pa._rules(f)[A[rid]["when"]["rule"]]["value"] for f in ("default", "jazz_acoustic"))
        e = [one(rid, {A[rid]["when"]["metric"]: 1e3}, family=f)["evidence"].get("limit") for f in ("default", "jazz_acoustic")]
        check("阈值按流派族换", e == [d, j], f"{rid}: {e}")


def _family_diff(A: dict) -> bool:
    d, j = pa._rules("default"), pa._rules("jazz_acoustic")
    return any(isinstance(a["when"], dict) and a["when"].get("rule") in d and a["when"]["rule"] in j and not a.get("family") and d[a["when"]["rule"]]["value"] != j[a["when"]["rule"]]["value"] for a in A.values())


# ---------------------------------------------------------------- 5 验收
def t_verify(lib: dict) -> None:
    v = pa.verify("BAS.low.mono", {"low_corr": 0.4}, {"low_corr": 0.97, "mono_fold_loss_db": 0.1})
    check("验收：做到了就过", v["passed"] is True, v["why"])
    v = pa.verify("BAS.low.mono", {"low_corr": 0.4}, {"low_corr": 0.6, "mono_fold_loss_db": 0.1})
    check("验收：没做到就不过，说出数和该怎么办", v["passed"] is False and v["action"] == lib["atoms"]["BAS.low.mono"]["fallback"] and "0.6" in v["why"], f"{v['why']}；{v['action_zh']}")
    v = pa.verify("BAS.low.mono", {}, {})
    check("验收：缺数是判不了，不算过", v["passed"] is None and "缺" in v["why"], v["why"])
    d = next(i for i, a in lib["atoms"].items() if a["verify"].get("basis") == "delta" and a["verify"]["op"] == "<=" and a["verify"]["metric"] not in pa.RAW_DELTA and not a["verify"].get("also"))
    m, lim = lib["atoms"][d]["verify"]["metric"], lib["atoms"][d]["verify"]["value"]
    v1 = pa.verify(d, {m: 9.0}, {m: 9.0}, {"metrics": {}, "delta": {m: lim - 0.5}})
    v2 = pa.verify(d, {m: 9.0}, {m: 9.0}, {"metrics": {}, "delta": {m: lim + 0.5}})
    check("验收：变化量用等响以后的差", v1["passed"] is True and v2["passed"] is False, f"{d}: {v1['why']} / {v2['why']}")
    m = "phrase_spread_change_lu"
    v1 = pa.verify("VOC.ride.word", {}, {}, {"metrics": {m: -3.0}, "delta": {}})
    v2 = pa.verify("VOC.ride.word", {}, {}, {"metrics": {m: 0.2}, "delta": {}})
    check("验收：骑行看句和句的响度差收了多少，从前后对比里读", v1["passed"] is True and v2["passed"] is False, f"{v1['why']} / {v2['why']}")
    g = next(i for i, a in lib["atoms"].items() if a["adapter"] == "peak" and any(c.get("basis") == "delta" for c in [a["verify"]]))
    c = lib["atoms"][g]["verify"]
    good = {"<=": c["value"] - 1, ">=": c["value"] + 1, "<": c["value"] - 1, ">": c["value"] + 1}[c["op"]]
    also = {x["metric"]: (x["value"] - 1 if x["op"] in ("<=", "<") else x["value"] + 1) for x in c.get("also") or []}
    v = pa.verify(g, {c["metric"]: 0.0}, {c["metric"]: good}, {"metrics": also, "delta": also})
    check("验收：没有对比结果时，用前后两次测量相减", v["passed"] is True, f"{g}: {v['why']}")
    t = next(i for i, a in lib["atoms"].items() if a["verify"].get("basis") == "toward" and not a["verify"].get("rule"))
    c = lib["atoms"][t]["verify"]
    near, far = {c["metric"]: c["value"] + 1.0}, {c["metric"]: c["value"] + 3.0}
    check("验收：离目标更近算过，更远不算", pa.verify(t, far, near)["passed"] is True and pa.verify(t, near, far)["passed"] is False, t)
    t = next(i for i, a in lib["atoms"].items() if a["verify"].get("basis") == "toward" and a["verify"].get("rule"))
    c = lib["atoms"][t]["verify"]
    lims = [pa.verify(t, {c["metric"]: -30.0}, {c["metric"]: -20.0}, family=f)["checks"][0]["limit"] for f in ("default", "jazz_acoustic")]
    want = [sum(pa._rules(f)[c["rule"]]["value"]) / 2 for f in ("default", "jazz_acoustic")]
    check("验收：推子的目标按流派族换", lims == want, f"{t}: {lims}")
    v = pa.verify("VOC.eq.mud", {}, {}, None, info={"applied": False})
    check("验收：处理器自己判断不用动，算过并写明", v["passed"] is True and v.get("noop"))
    L = {**lib, "atoms": {**lib["atoms"], "VOC.fx.x": {**lib["atoms"]["VOC.eq.mud"], "id": "VOC.fx.x", "verify": {"ear": True}, "ear": {"question": "?", "options": ["有", "没有"]}}}}
    v = pa.verify("VOC.fx.x", {}, {}, lib=L)
    check("验收：量不出来的交给听题，不替用户判", v["passed"] is None and v["ear"]["options"] == ["有", "没有"], v["why"])
    q = [i for i, a in lib["atoms"].items() if a["adapter"] != "none" and not a["verify"].get("metric")]
    check("有适配器的原子，验收都写了能量的指标", not q, str(q[:3]))
    k = next(i for i, a in lib["atoms"].items() if a["verify"].get("check"))
    check("验收：交付件写人工核对什么", pa.verify(k, {}, {})["passed"] is None and "人工核对" in pa.verify(k, {}, {})["why"])
    raises("验收不存在的原子会报错", lambda: pa.verify("X.y.z", {}, {}), "没有这条原子")
    h = next(i for i, a in lib["atoms"].items() if a["fallback"] == "halve" and a["adapter"] == "peak" and "gain_db" in a["amount"] and a["verify"].get("basis") == "delta")
    s = pa.resolve([h], BASE, want=[h], context=CTX)[0]
    s2 = pa.halve(s)
    check("减半：增益变一半，别的不动", abs(s2["params"]["gain_db"] - s["params"]["gain_db"] / 2) < 1e-6 and s2["params"]["freq_hz"] == s["params"]["freq_hz"], f"{h}: {s['params']['gain_db']} → {s2['params']['gain_db']}")
    c = lib["atoms"][h]["verify"]
    miss = {c["metric"]: 5.0 if c["op"] in ("<=", "<") else -5.0}
    w = pa.verify(s, {}, {}, {"metrics": {}, "delta": miss})
    check("没过是因为动得不够：不减半，直接旁路", w["passed"] is False and w["action"] == "bypass" and "减半只会更少" in w["action_zh"], f"{h}: {w['why']}；{w['action_zh']}")
    d = pa.resolve(["VOC.deess.split-band"], BASE, want=["VOC.deess.split-band"])[0]
    over = {"metrics": {"consonant_loss_db": 6.0}, "delta": {"sibilance_ratio_db": -9.0}}
    a1, a2 = (pa.verify(x, {}, {}, over)["action"] for x in (d, pa.halve(d)))
    check("没过是因为过头：先减半，减过一次还不过就旁路", (a1, a2) == ("halve", "bypass"), f"{a1} → {a2}")
    C = "REP.ring.comb"
    rs = lambda *hz: {"metrics": {"lufs_i": -18.0, "hf_ring_count": len(hz), "hf_ring_max_db": 12.0}, "detail": {"hf_rings": [{"hz": float(h), "prominence_db": 9.0} for h in hz]}}  # noqa: E731
    r1, r2, r3 = (pa.resolve([C], rs(*hz))[0] for hz in ((16002, 7998, 6293), (6293, 6527), (12800,)))
    b1 = r1["params"].get("bands") or []
    check("成排细线：只挖落在 400 Hz 倍数上的，频率对齐到倍数", r1["status"] == "run" and [b["freq"] for b in b1] == [8000.0, 16000.0] and all(b["type"] == "notch" for b in b1), str(r1["notes"]))
    check("成排细线：一条都不在倍数上就跳过", r2["status"] == "skip" and "谐波" in r2["reason"], r2["reason"])
    check("成排细线：只有一条时不用它", r3["status"] == "skip", r3["reason"])
    R = "PRE.gain.restore-level"
    v0, v1, v2 = pa.verify(R, {}, {}, {"metrics": {"gain_match_db": -1.8}}), pa.verify(R, {}, {}, None, chain_compare={"metrics": {"gain_match_db": 0.02}}), pa.verify(R, {}, {}, None, chain_compare={"metrics": {"gain_match_db": 1.5}})
    check("还原电平没过：退回整条链的输入，不是只撤这一步", v2.get("revert_to") == "chain" and v2["action"] == "revert" and "revert_to" not in v1, v2.get("action_zh", ""))
    check("验收：看整条链前后的，只认整条链的对比", (v0["passed"], v1["passed"], v2["passed"]) == (None, True, False), f"{v0['why']} / {v1['why']} / {v2['why']}")


# ---------------------------------------------------------------- 6 每条原子真的跑一遍
def t_run_atoms(lib: dict, tmp: Path) -> None:
    sig = signals()
    ir = np.random.default_rng(9).standard_normal((SR // 2, 2)) * _decay(SR // 2, 0.12)[:, None] * 0.2
    irp = tmp / "ir.wav"
    sf.write(irp, ir, SR)
    bad, slow, n, npre = [], (0.0, ""), 0, 0
    t0 = time.time()
    for aid, a in lib["atoms"].items():
        if a["adapter"] == "none":
            continue
        ad = fx_registry.get(a["adapter"])
        roles = pa.roles_of(lib["schema"], a["roles"])
        role = next((r for r in lib["schema"]["roles"] if r in roles), "lead_vocals")
        x = sig[PICK.get(role, "pad")]
        ctx = {"bpm": 98.0, "sidechain": side_for(sig, a.get("key_from")), "reference": sig["mix"], "reference_sr": SR}
        for pre in [None, *(a.get("presets") or {})]:
            p, _ = pa.params_of(a, pre)
            for k in ("key", "scale"):
                if k in (a.get("needs") or []) and k in p:
                    p[k] = CTX[k]
            if "ir_path" in (a.get("needs") or []):
                p["path"] = str(irp)
            t1 = time.time()
            try:
                y, _info = fx_base.run(ad, x, SR, p, ctx)
                y = np.asarray(y)
                if y.shape[0] != x.shape[0] or not np.isfinite(y).all():
                    raise ValueError(f"输出形状 {y.shape} 或数值不对")
                if float(np.max(np.abs(y))) < 1e-6 and a.get("use") != "return" and a["adapter"] != "gate_expander":
                    raise ValueError("输出是静音")
            except Exception as e:  # noqa: BLE001
                bad.append(f"{aid}{'/' + pre if pre else ''}: {type(e).__name__}: {e}")
            slow = max(slow, (time.time() - t1, aid))
            n, npre = n + (pre is None), npre + (pre is not None)
    check("每条有适配器的原子，默认参数对 2 秒合成信号都能跑", not [b for b in bad if "/" not in b.split(":")[0]], "；".join(bad[:4]) or f"{n} 条")
    check("每个预设也都能跑", not [b for b in bad if "/" in b.split(":")[0]], "；".join([b for b in bad if "/" in b.split(":")[0]][:4]) or f"{npre} 个，合计 {time.time() - t0:.0f} 秒，最慢 {slow[1]} {slow[0]:.1f} 秒")


# ---------------------------------------------------------------- 7 每条链都能展开
def synth_metrics(over: bool, lib: dict) -> dict:
    """给每个指标编一个数：over=True 时尽量让条件成立，否则尽量不成立。只用来看展开会不会出错。"""
    m = {k: 0.0 for k, d in pm.METRICS.items() if d.scope != "compare"}
    for a in lib["atoms"].values():
        if not isinstance(a["when"], dict):
            continue
        for c in [a["when"], *(a["when"].get("also") or [])]:
            v, op = c["value"], c["op"]
            lo, hi = v if isinstance(v, list) else (v, v)
            hit = {">": hi + 1, ">=": hi + 1, "<": lo - 1, "<=": lo - 1, "abs>": abs(hi) + 1, "outside": hi + 1, "inside": (lo + hi) / 2}[op]
            miss = {">": hi - 1, ">=": hi - 1, "<": lo + 1, "<=": lo + 1, "abs>": 0.0, "outside": (lo + hi) / 2, "inside": hi + 1}[op]
            m[c["metric"]] = hit if over else miss
    m["lufs_i"] = -20.0
    return m


def t_chains(lib: dict) -> None:
    names = [*lib["chains"], *lib["routing"]["buses"], *lib["routing"]["returns"]]
    bad, n, runs = [], 0, 0
    ctx = {**CTX, "reference": "x.wav", "ir_path": "x.wav"}
    hot, calm = synth_metrics(True, lib), synth_metrics(False, lib)
    for name in names:
        for fam in lib["schema"]["families"]:
            for m in (hot, calm):
                try:
                    ch = pa.load_chain(name, fam, lib)
                    ms = pa.metrics_for(m, name if name in lib["schema"]["roles"] else "returns", lib=lib)
                    st = pa.resolve(ch, ms, context=ctx, lib=lib)
                    want = [s["atom"] for s in ch["steps"]]
                    full = pa.resolve(ch, ms, context=ctx, want=[w for w in want if lib["atoms"][w]["adapter"] != "none"], lib=lib)
                    for s in (st, full):
                        fx = pa.to_fx_chain(s)
                        runs += len(fx)
                        for q in fx_registry.normalize_chain(fx):
                            ad = fx_registry.get(q["fx"])
                            _, notes = fx_base.clean_params(ad, q["params"])
                            if notes:
                                raise ValueError(f"{q.get('atom')}: {notes}")
                    pa.resolve_sends(ch, ms, ctx, lib)
                    if len(st) != len(ch["steps"]) or any(not s["reason"] for s in st):
                        raise ValueError("有步骤没写原因")
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{name}/{fam}: {type(e).__name__}: {e}")
                n += 1
    check("每条链在每个流派族下都能展开，参数都在适配器范围里", not bad, "；".join(bad[:3]) or f"{len(names)} 条链 × {len(lib['schema']['families'])} 族 × 2 组数 = {n} 次，合计 {runs} 步")
    ends = []
    for fam in lib["schema"]["families"]:
        st = [s for s in pa.resolve(pa.load_chain("master", fam, lib), pa.metrics_for(hot, "master", lib=lib), context=ctx, want=[], lib=lib) if s["status"] == "run"]
        fx = [s["fx"] for s in st]
        k = [i for i, f in enumerate(fx) if f in ("clipper", "lufs_gain")]
        lim = [i for i, f in enumerate(fx) if "limiter" in f]
        if not lim or (k and max(k) > max(lim)) or any(f not in ("dither",) for f in fx[max(lim) + 1:]):
            ends.append(f"{fam}: {fx}")
    check("母带链：削峰和响度都在真峰值限幅前面，限幅后面只有抖动", not ends, str(ends[:2]))
    ret = [n for n in lib["routing"]["returns"] for s in pa.load_chain(n, "default", lib)["steps"]
           if fx_registry.get(lib["atoms"][s["atom"]]["adapter"]).stage == "space" and "mix" in lib["atoms"][s["atom"]]["params"] and lib["atoms"][s["atom"]]["params"]["mix"]["value"] != 1]
    check("返回链上的混响和延迟只出湿声（mix = 1）", not ret, str(ret))


def t_apply(lib: dict) -> None:
    """拿几条链真的跑一遍：展开、处理、再量、验收。"""
    sig = signals()
    for role, name, key in (("lead_vocals", "voice", "drums"), ("drums", "drums", None), ("bass", "bass", "drums"), ("master", "mix", None)):
        x = sig[name]
        whole = role == "master"
        t = pm.load_targets("default")
        rep = pm.measure_track(x, SR, "mix" if whole else role, None, t if whole else None)
        st = pa.resolve(pa.load_chain(role, "pop", lib), pa.metrics_for(rep, role, lib=lib), context=CTX, lib=lib)
        fx = pa.to_fx_chain(st)
        try:
            y, rows = fx_registry.apply_chain(x, SR, fx, {"bpm": 98.0, "sidechain": sig["drums"]})
            ok = y.shape == x.shape and np.isfinite(y).all() and len(rows) == len(fx)
            det = f"{len(fx)} 步：{' → '.join(s['fx'] for s in fx)}"
        except Exception as e:  # noqa: BLE001
            ok, det = False, f"{type(e).__name__}: {e}"
        check(f"真跑一条链：{role}", ok and fx, det)
        if ok and whole:
            a = pm.measure_track(y, SR, "mix")["metrics"]
            check("母带链跑完，真峰值不超过 -1.0 dBTP", a["true_peak_dbtp"] <= -0.95, f"{a['true_peak_dbtp']} dBTP，{a['lufs_i']} LUFS")
        if ok and role == "lead_vocals":
            d = pm.lufs_i(y, SR) - pm.lufs_i(x, SR)
            check("分轨的链跑完，响度和进来时差不多（工作电平还原了）", abs(d) < 3.0, f"差 {d:+.2f} LU")


# ---------------------------------------------------------------- 8 触发 → 处理 → 验收，走一整圈
def t_loop(lib: dict) -> None:
    v, d, b = voice(4.0), drums(4.0), bass(4.0)
    t = np.arange(len(v)) / SR
    mix = 0.7 * (v + d + b + pad(4.0))
    lag = lambda x, k: np.vstack([np.zeros((k, 2)), x[:-k]])  # noqa: E731
    hiss = np.random.default_rng(8).standard_normal((len(v), 1)) * (((t % 0.5) > 0.2) & ((t % 0.5) < 0.3))[:, None] * 0.16
    hiss = signal.sosfilt(signal.butter(4, [5500, 10000], "bandpass", fs=SR, output="sos"), hiss, axis=0)      # 每半秒一个响的“嘶”
    cases = (
        ("直流偏移", "PRE.dc.mean", "lead_vocals", v + 0.02),
        ("整条轨下面有次声", "PRE.hpf.subsonic", "lead_vocals", v + (0.05 * np.sin(2 * np.pi * 14 * t))[:, None]),
        ("低频左右错开", "BAS.low.mono", "bass", np.column_stack([b[:, 0], lag(b, 260)[:, 0]])),
        ("齿音太多", "VOC.deess.split-band", "lead_vocals", v + hiss),
        ("固定的高频细线", "REP.ring.notch", "drums", d + (0.02 * np.sin(2 * np.pi * 12800 * t))[:, None]),
        ("结尾没收干净", "REP.tail.fade", "mixbus", mix * np.where(t > 2.6, 0.06, 1.0)[:, None]),
    )
    for name, aid, role, x in cases:
        a = lib["atoms"].get(aid)
        if a is None or a["adapter"] == "none":
            check(f"一整圈：{name}", False, f"{aid} 不在库里或没有适配器")
            continue
        r = "mix" if role == "mixbus" else role
        rep = pm.measure_track(x, SR, r)
        st = pa.resolve([aid], pa.metrics_for(rep, role, lib=lib), context=CTX, lib=lib)[0]
        if st["status"] != "run":
            check(f"一整圈：{name}", False, f"{aid} 没触发：{st['reason']}")
            continue
        y, info = fx_base.run(fx_registry.get(st["fx"]), x, SR, st["params"], {"bpm": 98.0})
        w = pa.verify(st, rep, pm.measure_track(y, SR, r), pm.compare_versions(x, y, SR, r), info)
        check(f"一整圈：{name}", w["passed"] is True and not w.get("noop"), f"{aid}：{st['reason']}；做完 {w['why']}")
    y = v.copy()                                    # 什么都没做
    st = {"atom": "VOC.deess.split-band", "family": "default"}
    w = pa.verify(st, pm.measure_track(v, SR, "lead_vocals"), pm.measure_track(y, SR, "lead_vocals"), pm.compare_versions(v, y, SR, "lead_vocals"))
    check("一整圈：什么都没改时，验收不能过", w["passed"] is False, w["why"])


# ---------------------------------------------------------------- 9 测量报告、命令
def report() -> dict:
    tr = lambda **m: {"metrics": {"lufs_i": -22.0, **m}, "detail": {"hf_rings": [{"hz": 12800.0, "db": 14.0}]}}  # noqa: E731
    return {"family": "pop", "mix": tr(lufs_i=-15.0, band_low_mid_dev_db=3.0, lra_lu=5.0, plr_db=11.0),
            "tracks": {"lead_vocals": tr(low_corr=1.0), "bass": tr(low_corr=0.4), "woodwinds": tr(lufs_i=-40.0), "brass": tr(lufs_i=-25.0), "keyboard": tr(band_low_mid_db=-2.0)},
            "relations": {"metrics": {"vocal_to_inst_db": -5.0, "kick_masked_ratio": 0.2}, "per_stem": {"lead_vocals": {"stem_rel_lu": -4.0, "shared_db": -30.0}, "bass": {"stem_rel_lu": -8.0}},
                          "sections": [{"name": "Verse 1", "vocal_to_inst_db": 2.0}, {"name": "Chorus", "vocal_to_inst_db": -6.0}],
                          "detail": {"low_pairs": [{"a": "bass", "b": "lead_vocals", "sum_gain_db": -2.0}]}}}


def t_report(lib: dict) -> None:
    rep = report()
    ms = pa.metrics_for(rep, "bass", lib=lib)
    check("整份报告摊平：带上轨间关系和整曲的数", ms["m"]["low_corr"] == 0.4 and ms["m"]["stem_rel_lu"] == -8.0 and ms["mix"]["band_low_mid_dev_db"] == 3.0)
    check("低频抵消：只点名较轻的那条轨", ms["context"].get("low_pair_pick") == "lead_vocals" and "low_pair_pick" not in pa.metrics_for(rep, "lead_vocals", lib=lib)["context"])
    check("角色名和轨名不同时对得上：键盘", pa.metrics_for(rep, "keys", lib=lib)["track"] == "keyboard")
    check("一个角色有两条轨时取响的，也能点名", pa.metrics_for(rep, "winds", lib=lib)["track"] == "brass" and pa.metrics_for(rep, "winds", "woodwinds", lib=lib)["track"] == "woodwinds")
    raises("报告里没有这条轨时说清楚有哪些", lambda: pa.metrics_for(rep, "drums", lib=lib), "没有 drums")
    s = pa.resolve([{"atom": "MUS.eq.mud"}], pa.metrics_for(rep, "keys", lib=lib))[0]
    check("条件能同时看整曲和这条轨", s["status"] == "run" and "整曲的" in s["reason"], s["reason"])
    sec = next((i for i, a in lib["atoms"].items() if isinstance(a["when"], dict) and a["when"].get("scope") == "section"), None)
    if sec:
        s = pa.resolve([sec], pa.metrics_for(rep, "lead_vocals", lib=lib), "pop")[0]
        check("按段落触发：写出是哪一段", "Chorus" in s["reason"] and "Verse 1" not in s["reason"], f"{sec}: {s['reason']}")
    ch = pa.load_chain("lead_vocals", "pop", lib)
    check("发送：给出送哪几个返回和送多少", all({"to", "level_db", "run", "reason"} <= set(r) for r in pa.resolve_sends(ch, pa.metrics_for(rep, "lead_vocals", lib=lib), CTX, lib)))
    space = pa.id_list("SPC.*", lib)
    s0, s1, s2 = (pa.resolve_sends(ch, pa.metrics_for(rep, "lead_vocals", lib=lib), CTX, lib, skip_ids=k) for k in ((), space, ["SPC.send.deess"]))
    check("发送：空间原子全点名跳过就不送，写明原因；只跳过发送前去齿音，照样送", any(q["run"] for q in s0) and not any(q["run"] for q in s1) and all("点名跳过" in q["reason"] for q in s1) and s2 == s0, str(s1))
    left = [f"{n}/{f}" for n in lib["routing"]["returns"] for f in lib["schema"]["families"] if not pa.return_skipped(n, f, space, lib) or pa.return_skipped(n, f, [i for i in space if ".send." in i or ".return." in i], lib)]
    check("每条返回、每个流派族：空间原子全跳过就不做，只跳过去齿音这类就照做", not left and len(space) > 10, str(left[:4]))
    check("原子名单：带星号的换成全部，写错的原样留着让后面报错", pa.id_list("BUS.music.glue， SPX.*,NO", lib) == ["BUS.music.glue", "SPX.*", "NO"] and pa.id_list("", lib) == [])
    r = pa.for_atoms([next(iter(lib["local"]["map"])), next(iter(lib["local"]["why_none"])), "X.no.such"], lib)
    check("旁表：接得上、做不了、没有，三种分得开", [bool(x["found"]) for x in r] == [True, False, False] and r[1]["why_none"] and r[2]["why_none"] is None)


def call(*argv) -> tuple[int, str]:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        try:
            code = pa.main([str(a) for a in argv])
        except SystemExit as x:
            code = int(x.code or 0)
    return code, o.getvalue() + e.getvalue()


def t_cli(lib: dict, tmp: Path) -> None:
    check("命令 check --strict 返回 0", call("check", "--strict")[0] == 0)
    c, o = call("stats")
    check("命令 stats", c == 0 and str(len(lib["atoms"])) in o)
    c, o = call("query", "--stage", "vocal", "--role", "lead_vocals", "--metric", "sibilance_ratio_db", "--json")
    rows = json.loads(o)
    check("命令 query：几个条件一起筛", c == 0 and rows and all(r["stage"] == "vocal" for r in rows), f"{len(rows)} 条")
    check("命令 query：查不到返回 1", call("query", "--text", "没有这种东西xyz")[0] == 1)
    check("命令 show", call("show", "VOC.eq.mud")[0] == 0 and "验收" in call("show", "VOC.eq.mud")[1])
    c, o = call("show", "VOC.eq")
    check("命令 show：没有时给相近的", c == 1 and "VOC.eq." in o)
    c, o = call("chain", "drums", "--family", "rap", "--json")
    check("命令 chain --json", c == 0 and json.loads(o)["extends_path"][0] == "default")
    check("命令 chain：角色写错返回 2", call("chain", "kazoo")[0] == 2)
    p, y = tmp / "m.json", tmp / "链.yaml"
    p.write_text(json.dumps(report(), ensure_ascii=False), encoding="utf-8")
    c, o = call("resolve", p, "--role", "bass", "--bpm", "98", "--out", y)
    import yaml
    doc = yaml.safe_load(y.read_text(encoding="utf-8"))
    ok = c == 0 and "BAS.low.mono" in o
    x = bass()
    out, rows = fx_registry.apply_chain(x, SR, fx_registry.normalize_chain(doc), {"bpm": 98.0, "sidechain": drums()})
    check("命令 resolve --out：写出的 YAML 能直接给 fx 跑", ok and len(rows) == len(doc["chain"]) > 0 and out.shape == x.shape, f"{len(rows)} 步")
    wav, wo = tmp / "in.wav", tmp / "out.wav"
    sf.write(wav, x, SR, subtype="PCM_24")
    side = tmp / "side.wav"
    sf.write(side, drums(), SR, subtype="PCM_24")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = int(fx_registry.main(["apply", str(wav), "--chain", str(y), "--out", str(wo), "--sidechain", str(side), "--bpm", "98"]) or 0)
        except SystemExit as e:
            code = e.code
    check("sp.py fx apply --chain 认得这份 YAML", code == 0 and wo.is_file() and sf.info(wo).samplerate == SR, buf.getvalue().strip().splitlines()[-1][:100] if buf.getvalue().strip() else "")
    c, o = call("resolve", p, "--role", "drums")
    check("命令 resolve：报告里没有这条轨返回 2", c == 2 and "没有 drums" in o)
    check("命令 resolve：文件不存在返回 2", call("resolve", tmp / "没有.json", "--role", "bass")[0] == 2)
    c, o = call("resolve", p, "--role", "plate", "--source", "lead_vocals", "--json")
    check("命令 resolve：返回链看送进来的那条轨", c == 0 and json.loads(o)["chain"])
    k = next(iter(lib["local"]["map"]))
    check("命令 for-atoms", call("for-atoms", k)[0] == 0 and call("for-atoms", "X.no.such")[0] == 1)


GROUPS = {"library": lambda L, t: t_library(L), "bad": lambda L, t: t_bad(L), "load": t_load, "extends": lambda L, t: t_extends(L), "resolve": lambda L, t: t_resolve(L),
          "verify": lambda L, t: t_verify(L), "run": t_run_atoms, "chains": lambda L, t: t_chains(L), "apply": lambda L, t: t_apply(L), "loop": lambda L, t: t_loop(L),
          "report": lambda L, t: t_report(L), "cli": t_cli}


def main(argv=None) -> int:
    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_post_atoms.py", description="后期原子库自测（合成信号）")
    ap.add_argument("--only", default="", help=f"只跑名字里带这个字的几节: {', '.join(GROUPS)}")
    ap.add_argument("--quick", action="store_true", help="不跑“每条原子都真的跑一遍”")
    a = ap.parse_args(argv)
    RESULTS.clear()
    lib = pa.load_library()
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="post-atoms-") as d:
        for name, fn in GROUPS.items():
            if a.only and a.only not in name or a.quick and name == "run":
                continue
            try:
                fn(lib, Path(d))
            except Exception as e:  # noqa: BLE001  一节崩了接着跑下一节，但要记成没过
                import traceback
                check(f"{name} 这一节跑完", False, f"{type(e).__name__}: {e} @ {traceback.extract_tb(e.__traceback__)[-1].lineno} 行")
    ok = sum(r[1] for r in RESULTS)
    print(f"用时 {time.time() - t0:.0f} 秒")
    print(f"后期原子自测: {ok}/{len(RESULTS)} 通过")
    return 0 if RESULTS and ok == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
