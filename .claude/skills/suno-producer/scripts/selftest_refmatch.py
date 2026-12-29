"""参考母带（Matchering 2.1）的接线和退回、改前改后评测的自测。合成信号、临时目录，不联网，不碰真实项目。

用法
  python scripts/selftest_refmatch.py                 # 全部
  python scripts/selftest_refmatch.py --only engine,matrix

新引擎用一个假的顶替：临时建一个独立环境，里面放一个接口和 Matchering 2.1 一样、算法很简单的包，真的起子进程、真的走
matchering_runner.py。所以没装 .venv-mg 的电脑也能测接线、格式、退回和报告。假的证明不了三件事：对标以后音色像不像参考曲，
参考曲换采样率的质量，真包的接口有没有变。这几样只有真引擎能证明：本机装了 .venv-mg 时 real 这一组会真跑一小段，没装就跳过并写明。

退出码：0 全过；1 有没过的；2 参数有误。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import common  # noqa: E402
import master  # noqa: E402
import matchering_bridge as mb  # noqa: E402
import sac_compat  # noqa: E402
import spectral_distance as sd  # noqa: E402
import studio_tools  # noqa: E402

RES: list[tuple[str, bool, str]] = []
NONE = str(Path(tempfile.gettempdir()) / "suno-no-such-env" / "python.exe")
GONE = {"SUNO_STUDIO_MG_PYTHON": NONE, "SUNO_STUDIO_POST_PYTHON": NONE}

# 假的 matchering：公开接口照 2.1 的样子写（参数名、返回值、错误类），里面只做一件简单的事，方便认出“真的经过了它”
FAKE_MG = r'''
import json, os, sys, time
from pathlib import Path
import numpy as np, soundfile as sf
__version__ = "VERSION"
_warn = [None]
class ModuleError(Exception):
    pass
class Config:
    def __init__(self, internal_sample_rate=44100, fft_size=4096, temp_folder=None):
        if not isinstance(internal_sample_rate, int):
            raise TypeError("internal_sample_rate")
        self.internal_sample_rate, self.asked, self.fft_size, self.temp_folder = internal_sample_rate, fft_size, 4096 if fft_size == "auto" else fft_size, temp_folder
class Result:
    def __init__(self, file, subtype, use_limiter=True, normalize=True, dither=True):
        self.file, self.subtype, self.use_limiter, self.normalize = file, subtype, use_limiter, normalize
class Profile:
    def __init__(self, tilt, rate):
        self.tilt, self.rate = tilt, rate
    def save(self, path):
        if "bad" in Path(path).name:
            raise OSError("cannot write")
        Path(path).write_text(json.dumps({"tilt": self.tilt, "rate": self.rate}))
def log(warning_handler=None, show_codes=False, **_):
    _warn[0] = warning_handler
def _tilt(ref, cfg, audio_only=False):
    if str(ref).endswith(".mgprofile"):
        if audio_only:
            raise ModuleError("4106: audio only")
        q = json.loads(Path(ref).read_text())
        if q["rate"] != cfg.internal_sample_rate:
            raise ModuleError("4108: The REFERENCE profile uses a different sample rate or FFT size")
        return q["tilt"]
    x, sr = sf.read(str(ref), always_2d=True)
    if len(x) < 4096:
        raise ModuleError("4103: The track length is too small in the REFERENCE file")
    m = x.mean(axis=1)
    return float(np.sqrt(np.mean(np.diff(m) ** 2)) * sr / 48000 / (np.sqrt(np.mean(m ** 2)) + 1e-12))
def _all(reference, cfg, audio_only=False):
    refs = reference if isinstance(reference, list) else [reference]
    return float(np.mean([_tilt(r, cfg, audio_only) for r in refs])), refs
def analyze(reference, config=None):
    return Profile(_all(reference, config, True)[0], config.internal_sample_rate)
class _O:
    def __init__(self, **k):
        self.__dict__.update(k)
def process(target, reference, results, config=None):
    mode, r = os.environ.get("FAKE_MODE", ""), results[0]
    x, sr = sf.read(str(target), always_2d=True)
    if sr != config.internal_sample_rate:
        raise ModuleError("the runner let a target with another sample rate through")
    tilt, refs = _all(reference, config)
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"rate": config.internal_sample_rate, "fft": config.asked, "limiter": r.use_limiter, "normalize": r.normalize, "subtype": r.subtype, "refs": [Path(q).name for q in refs], "temp": config.temp_folder}) + "\n")
        f.flush()
    if mode.startswith("once:"):
        flag = Path(mode[5:])
        try:
            flag.touch(exist_ok=False)
            mode = "error"
        except FileExistsError:
            mode = ""
    x = np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x
    y = x + 0.6 * np.vstack([np.zeros((1, 2)), np.diff(x, axis=0)]) * (1 + min(2.0, tilt))
    if mode == "partial":
        sf.write(r.file, y[: len(y) // 2], sr, "FLOAT")
        raise ModuleError("4001: Audio stream error")
    if mode == "error":
        raise ModuleError("4109: The REFERENCE has no usable signal when mixed to mono")
    if mode == "sleep":
        Path(os.environ["FAKE_LOG"] + ".pid").write_text(str(os.getpid()))
        time.sleep(60)
    if mode == "nan":
        y[100] = np.nan
    if mode == "silent":
        y = y * 0
    if mode == "crash":
        os._exit(134)
    if mode == "quiet-exit":
        os._exit(0)
    sf.write(r.file, y[:-7] if mode == "short" else y, sr // 2 if mode == "rate" else sr, r.subtype)
    if mode == "warn":
        _warn[0]("3005: Stereo widening may amplify background noise")
    f = np.linspace(0, sr / 2, 2049)
    return _O(eq=_O(frequencies_hz=f, mid_db=f / 4000, side_db=f / 8000), levels=_O(match_db=1.25))
'''
FAKE_ZT = r'''
import os
import numpy as np
class Pyohrli:
    def distance(self, a, b):
        if len(a) < 4800 or not (np.isfinite(a).all() and np.isfinite(b).all()) or os.environ.get("FAKE_MODE") == "zt-crash":
            os._exit(127)          # 真的那个遇到这种输入会直接崩
        return float(np.sqrt(np.mean((np.asarray(a, dtype=float) - np.asarray(b)) ** 2)))
'''


def check(name: str, ok, detail="") -> None:
    RES.append((name, bool(ok), str(detail)))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  {detail}"))


@contextlib.contextmanager
def env(**kw):
    """临时改环境变量，用完还原。"""
    old = {k: os.environ.get(k) for k in kw}
    os.environ.update({k: str(v) for k, v in kw.items()})
    try:
        yield
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def quiet(fn, *a, **k):
    o = io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
        r = fn(*a, **k)
    return r, o.getvalue()


def fake_env(root: Path, packages: dict[str, tuple[str, str]]) -> Path:
    """建一个独立环境，numpy、soundfile 借主环境的，再放进假的包。packages：包名 → (版本, 源码)。"""
    import venv

    import soundfile

    venv.EnvBuilder(with_pip=False, symlinks=os.name != "nt").create(root)
    site = next(iter([*root.glob("Lib/site-packages"), *root.glob("lib/python*/site-packages")]))
    (site / "main-env.pth").write_text("\n".join(sorted({str(Path(m.__file__).resolve().parents[d]) for m, d in ((np, 1), (soundfile, 0))})) + "\n", encoding="utf-8")
    for name, (version, src) in packages.items():
        (site / name).mkdir()
        (site / name / "__init__.py").write_text(src.replace("VERSION", version), encoding="utf-8")
        (site / f"{name}-{version}.dist-info").mkdir()
    return root / studio_tools.SCRIPTS / f"python{studio_tools.EXE}"


_ENV: dict[str, Path] = {}


def fake(tmp: Path) -> dict[str, str]:
    """整个自测共用一个假环境。返回要设的环境变量。"""
    if "root" not in _ENV or not _ENV["py"].exists():
        root = Path(tempfile.mkdtemp(prefix="suno-fake-env-")).resolve()
        _ENV.update(root=root, py=fake_env(root / "env", {"matchering": ("2.1.0", FAKE_MG), "zimtohrli": ("0.2.1", FAKE_ZT)}))
    return {"SUNO_STUDIO_MG_PYTHON": str(_ENV["py"]), "SUNO_STUDIO_POST_PYTHON": str(_ENV["py"]), "FAKE_LOG": str(tmp / "calls.jsonl"), "FAKE_MODE": ""}


def calls(tmp: Path) -> list[dict]:
    f = tmp / "calls.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []


def song(sr: int, sec: float, seed: int = 1, slope: float = 1.0, ch: int = 2) -> np.ndarray:
    """一段像音乐的东西：有斜率的噪声加几个音，一秒一次的鼓点，左右不全一样。slope 越大高频越少。"""
    n, r = int(sr * sec), np.random.default_rng(seed)
    t, f = np.arange(n) / sr, np.maximum(np.fft.rfftfreq(n, 1 / sr), 30.0)
    w = [np.fft.irfft(np.fft.rfft(r.standard_normal(n)) * (f / 1000) ** -slope, n) for _ in range(2)]
    tone = sum(np.sin(2 * np.pi * h * t) for h in (110.0, 220.0, 329.6)) * 0.05
    hit = np.exp(-(t % 0.5) * 30) * np.sin(2 * np.pi * 180 * t) * 0.35
    x = np.stack([tone + hit + 0.05 * (0.8 * w[0] + 0.3 * s * w[1]) / np.std(w[0]) for s in (1, -1)], axis=1)
    return (x if ch == 2 else x.mean(axis=1, keepdims=True)).astype(np.float32)


def info(f: Path) -> tuple[int, int, int]:
    import soundfile as sf

    i = sf.info(str(f))
    return i.samplerate, i.channels, i.frames


def left(d: Path) -> list[str]:
    return [p.name for p in d.rglob("*") if "tmp" in p.name.lower()]


# ====================================================================== 选哪条路
def t_engine(tmp: Path) -> None:
    a, b, p = tmp / "a.wav", tmp / "b.wav", tmp / "c.mgprofile"
    with env(**GONE):
        e, q48, q44 = mb.engine(), mb.plan(48000, [a]), mb.plan(44100, [a])
        check("没装新引擎：说清缺什么", e["version"] is None and ".venv-mg" in e["why"], e)
        check("没装新引擎：48 kHz 不做，44.1 kHz 走老路", (q48["route"], q44["route"]) == ("none", "legacy") and "44.1 kHz" in "".join(q48["why"]), (q48, q44))
        check("老路只能用一首音频参考曲", [mb.plan(44100, r)["route"] for r in ([a, b], [p])] == ["none", "none"])
        rows = {r["name"]: r for r in studio_tools.tool_status()}
        check("工具表里有新引擎和听感距离两行，没装写没装", [rows[k]["ok"] for k in rows if "Matchering" in k or "Zimtohrli" in k] == [False, False], list(rows))
    with env(**fake(tmp)):
        check("装了就用新引擎，44.1 和 48 kHz 都用", [mb.plan(s, [a])["route"] for s in (44100, 48000)] == ["new", "new"] and mb.plan(48000, [a, p])["used_by"] == "matchering 2.1.0")
        check("点名走老路、点名不做：照办", [mb.plan(44100, [a], w)["route"] for w in ("legacy", "none")] == ["legacy", "none"])
        rows = {r["name"]: r for r in studio_tools.tool_status()}
        check("工具表里写出装的版本", [r["detail"] for k, r in rows.items() if "Matchering" in k] == ["2.1.0"])
    for version, want in (("2.0.6", "2.1 以上"), (None, "里没有 matchering")):
        root = tmp / f"env-{version}"
        py = root / studio_tools.SCRIPTS / f"python{studio_tools.EXE}"
        (root / "Lib" / "site-packages" / (f"matchering-{version}.dist-info" if version else "matchering_lowess-0.1.0.dist-info")).mkdir(parents=True)
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text("")
        with env(SUNO_STUDIO_MG_PYTHON=py):
            e = mb.engine()
            check(f"独立环境里{'是旧版' if version else '没有这个包'}：不当成新引擎，写明原因", e["version"] is None and want in e["why"], e)

    import ast

    mods = lambda name: {(a if isinstance(q, ast.Import) else q.module or "").split(".")[0] for q in ast.walk(ast.parse((Path(_HERE) / name).read_text(encoding="utf-8"))) if isinstance(q, (ast.Import, ast.ImportFrom)) for a in [x.name for x in q.names]}  # noqa: E731
    odd = {f: sorted(m for m in mods(f) if m not in sys.stdlib_module_names and m not in {"numpy", "scipy", "soundfile", "pyloudnorm", "yaml", "soxr"} and not (Path(_HERE) / f"{m}.py").exists()) for f in ("matchering_bridge.py", "spectral_distance.py", "matchering_runner.py", "zimtohrli_worker.py")}
    check("主环境的新模块只用准许的包；matchering、zimtohrli 只在各自环境的脚本里导入", odd == {"matchering_bridge.py": [], "spectral_distance.py": [], "matchering_runner.py": ["matchering"], "zimtohrli_worker.py": ["zimtohrli"]}, odd)

    # 主环境里的 matchering：2.1 起不再要 statsmodels
    import importlib
    import importlib.util as iu
    keep = {k: sys.modules.pop(k, None) for k in ("matchering", "statsmodels.api", "resampy")}
    old, got = (sac_compat.matchering_version, iu.find_spec, importlib.import_module), {}
    try:
        iu.find_spec = lambda n, *q: None if n == "statsmodels" else old[1](n, *q)
        importlib.import_module = lambda n, *q: "引擎" if n == "matchering" else old[2](n, *q)
        for v in ("2.0.6", "2.1.0"):
            sac_compat.matchering_version = lambda v=v: v
            try:
                got[v] = sac_compat.import_matchering()
            except ImportError as e:
                got[v] = str(e)
    finally:
        sac_compat.matchering_version, iu.find_spec, importlib.import_module = old
        for k, m in keep.items():
            sys.modules.pop(k, None)
            if m is not None:
                sys.modules[k] = m
    check("主环境：2.0.6 缺 statsmodels 要报缺，2.1.0 不需要它", got["2.1.0"] == "引擎" and "statsmodels" in got["2.0.6"], got)


# ====================================================================== 六组
def t_matrix(tmp: Path) -> None:
    genre, songs, refs = common.load_genre(None), {}, {}
    for sr in (44100, 48000):
        songs[sr], refs[sr] = tmp / f"song{sr}.wav", tmp / f"ref{sr}.wav"
        common.write_wav(songs[sr], song(sr, 8), sr, "PCM_24")
        common.write_wav(refs[sr], song(sr, 9, 2, 0.4), sr, "PCM_24")
    was = {f: common.sha256_file(f) for f in (*songs.values(), *refs.values())}
    with env(**fake(tmp)):
        for sr in songs:
            n, plain = info(songs[sr])[2], None
            for label, ref in (("没有参考曲", None), ("同采样率", refs[sr]), ("不同采样率", refs[92100 - sr])):
                out = tmp / f"{sr}-{label}"
                rep, _ = quiet(master.process, songs[sr], out, "t", genre, reference=ref)
                m, files = rep["matchering"], [Path(rep["outputs"][k]) for k in ("master_24bit", "master_16bit_dither")]
                check(f"{sr} Hz、{label}：两份母带的采样率、声道、长度都和歌一样", all(info(f) == (sr, 2, n) for f in files) and rep["sample_rate"] == sr, [info(f) for f in files])
                check(f"{sr} Hz、{label}：响度和真峰值达标，没留临时文件", rep["converged"] and abs(rep["after"]["integrated_lufs"] + 14) <= 0.5 and rep["after"]["true_peak_dbtp"] <= -1 and not left(out), (rep["after"], left(out)))
                if ref is None:
                    check(f"{sr} Hz、{label}：报告里没有参考曲的内容", m is None and rep["references"] == [] and not rep["matchering_requested"] and not rep["matchering_applied"], m)
                    plain = common.read_audio(files[0])[0]
                    continue
                check(f"{sr} Hz、{label}：走新引擎，按歌自己的采样率做，报告写明引擎和版本", m["route"] == "new" and m["internal_sample_rate"] == sr and "2.1.0" in m["engine"] and rep["references"][0] == {"file": ref.name, "sha256": was[ref], "used_by": "matchering 2.1.0"}
                      and rep["matchering_applied"] and rep["matchering_skip_reason"] is None and any("Matchering 2.1.0" in s and "没有换采样率" in s for s in rep["notes"]), (m, rep["references"], rep["notes"]))
                check(f"{sr} Hz、{label}：成品真的经过了它（音色变了）", (sd.compare(plain, common.read_audio(files[0])[0], sr)["distance"] or 0) > 0.05)
        got = calls(tmp)
        check("四次都只跑了一遍；不用它的限幅和归一化，32 位浮点，FFT 用 auto，临时文件放在母带目录里", len(got) == 4 and all((c["limiter"], c["normalize"], c["subtype"], c["fft"]) == (False, False, "FLOAT", "auto") and "_matchering_tmp" in c["temp"] for c in got) and [c["rate"] for c in got] == [44100, 44100, 48000, 48000], got)
        mono = tmp / "mono.wav"
        common.write_wav(mono, song(48000, 6, ch=1), 48000, "PCM_24")
        rep, _ = quiet(master.process, mono, tmp / "mono", "t", genre, reference=refs[48000])
        check("单声道的歌还是单声道", info(Path(rep["outputs"]["master_24bit"]))[1] == 1 and rep["matchering"]["route"] == "new")
        with env(FAKE_MODE="warn"):
            rep, _ = quiet(master.process, songs[48000], tmp / "warn", "t", genre, reference=refs[48000])
        check("引擎自己的提醒翻成中文写进报告", any("底噪" in s for s in rep["notes"]) and rep["matchering"]["warnings"], rep["notes"])
    check("歌和参考曲跑完以后逐字节没变", all(common.sha256_file(f) == h for f, h in was.items()))
    own = tmp / "own"
    for label, inp, ref, out in (("输入", "歌_master_24bit.wav", None, own), ("输入，路径大小写不同", "歌_master_24bit.wav", None, Path(str(own).upper())), ("参考曲", "别的.wav", "歌_master_16bit_dither.wav", own)):
        own.mkdir(exist_ok=True)
        for f in filter(None, (inp, ref)):
            common.write_wav(own / f, song(48000, 6), 48000, "PCM_24")
        h = {f: common.sha256_file(own / f) for f in filter(None, (inp, ref))}
        rc = quiet(master.main, [str(own / inp), "--out", str(out), "--name", "歌", *(["--reference", str(own / ref)] if ref else [])])[0]
        check(f"成品的名字正好是{label}自己：返回 2，原件逐字节没变", rc == 2 and all(common.sha256_file(own / f) == v for f, v in h.items()), rc)


# ====================================================================== 做不成时怎么退
def t_fallback(tmp: Path) -> None:
    genre, base, how = common.load_genre(None), {}, {}
    have_old = sac_compat.matchering_version() is not None
    for sr in (44100, 48000):
        common.write_wav(tmp / f"s{sr}.wav", song(sr, 6), sr, "PCM_24")
        common.write_wav(tmp / f"r{sr}.wav", song(sr, 7, 2, 0.4), sr, "PCM_24")
        with env(**GONE):         # 没有新引擎时就是以前的行为，拿它当对照
            rep, _ = quiet(master.process, tmp / f"s{sr}.wav", tmp / f"gone{sr}", "t", genre, reference=tmp / f"r{sr}.wav")
            base[sr], how[sr] = common.sha256_file(Path(rep["outputs"]["master_24bit"])), rep
        rep, _ = quiet(master.process, tmp / f"s{sr}.wav", tmp / f"plain{sr}", "t", genre)
        plain = common.sha256_file(Path(rep["outputs"]["master_24bit"]))
        check(f"没装新引擎，{sr} Hz：{'跳过，和不给参考曲逐字节一样' if sr == 48000 else '走老路，和不给参考曲不一样'}", (base[sr] == plain) == (sr == 48000 or not have_old))
    r48, r44 = how[48000], how[44100]
    check("没装新引擎，48 kHz：写明没有运行、为什么", not r48["matchering_applied"] and r48["matchering_requested"] and "44.1 kHz" in r48["matchering_skip_reason"] and any("Matchering" in n and "跳过" in n for n in r48["notes"]) and r48["references"][0]["used_by"] == mb.NOT_RUN and r48["chain"]["reference"] is None, r48["notes"])
    if have_old:
        check("没装新引擎，44.1 kHz：used_by 和以前的写法一样，也写明为什么没用新的", r44["references"][0]["used_by"] == "matchering" and ".venv-mg" in "".join(r44["matchering"]["why"]) and "主环境" in r44["matchering"]["engine"], r44["matchering"])
    was, keep = mb.TIMEOUT_S, {"error": "4109", "partial": "4001", "short": "应该是 288000 个", "rate": "24000 Hz", "nan": "nan", "silent": "静音", "crash": "", "quiet-exit": "没有交回结果", "sleep": "2 秒没做完"}
    with env(**fake(tmp)):
        for mode, said in keep.items():
            t0 = time.perf_counter()
            with env(FAKE_MODE=mode):
                mb.TIMEOUT_S = 2.0 if mode == "sleep" else was
                try:
                    rep, _ = quiet(master.process, tmp / "s48000.wav", tmp / mode, "t", genre, reference=tmp / "r48000.wav")
                    r2, _ = quiet(master.process, tmp / "s44100.wav", tmp / f"{mode}44", "t", genre, reference=tmp / "r44100.wav") if mode in ("error", "short", "sleep") else (None, "")
                finally:
                    mb.TIMEOUT_S = was
            why = rep["matchering_skip_reason"] or ""
            check(f"新引擎出错（{mode}），48 kHz：母带照常做、和不给参考曲一样，写明原因，没留半成品", rep["matchering"]["route"] == "none" and common.sha256_file(Path(rep["outputs"]["master_24bit"])) == base[48000] and "2.1.0 没跑成" in why and said in why and not left(tmp / mode), (why, left(tmp / mode)))
            if r2:
                check(f"新引擎出错（{mode}），44.1 kHz：退回老路，和没装新引擎时逐字节一样", common.sha256_file(Path(r2["outputs"]["master_24bit"])) == base[44100] and r2["references"][0]["used_by"] == how[44100]["references"][0]["used_by"] and "2.1.0 没跑成" in "".join(r2["matchering"]["why"]) and not left(tmp / f"{mode}44"), r2["matchering"])
            if mode == "sleep":
                pid = int((tmp / "calls.jsonl.pid").read_text())
                check("超时：到时间就停（不停的话一次要等 60 秒），卡住的进程真的停掉了", time.perf_counter() - t0 < 55 and not alive(pid), (pid, round(time.perf_counter() - t0, 1)))


def alive(pid: int) -> bool:
    """这个进程还在不在。"""
    if os.name == "nt":
        import subprocess

        return f'"{pid}"' in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# ====================================================================== 几首参考曲、对标档案
def t_profile(tmp: Path) -> None:
    s, a, b, prof = tmp / "s.wav", tmp / "a.wav", tmp / "b.wav", tmp / "两首.mgprofile"
    for f, seed, slope in ((s, 1, 1.0), (a, 2, 0.4), (b, 3, 0.7)):
        common.write_wav(f, song(48000, 6, seed, slope), 48000, "PCM_24")
    run = lambda *args: quiet(master.main, [str(s), "--name", "t", *map(str, args)])  # noqa: E731
    rep = lambda d: common.read_json(tmp / d / "t_master-report.json")  # noqa: E731
    with env(**fake(tmp)):
        code, _ = run("--out", tmp / "two", "--reference", a, "--reference", b, "--save-profile", prof)
        r = rep("two")
        check("命令行写两次 --reference：两首都用上，都登记", code == 0 and [q["file"] for q in r["references"]] == ["a.wav", "b.wav"] and calls(tmp)[-1]["refs"] == ["a.wav", "b.wav"] and r["matchering"]["route"] == "new", r["references"])
        check("--save-profile 存下了对标档案", prof.is_file() and r["matchering"]["profile"] == str(prof), r["matchering"])
        code, _ = run("--out", tmp / "prof", "--reference", prof)
        check("拿存好的档案当参考曲：和直接给那两首一样", code == 0 and common.sha256_file(tmp / "prof" / "t_master_24bit.wav") == common.sha256_file(tmp / "two" / "t_master_24bit.wav") and rep("prof")["references"][0]["used_by"] == "matchering 2.1.0")
        code, _ = run("--out", tmp / "bad", "--reference", a, "--save-profile", tmp / "bad.mgprofile")
        r = rep("bad")
        check("档案没存成：母带照样做完，写明原因", code == 0 and r["matchering"]["route"] == "new" and any("档案没存成" in n for n in r["notes"]), r["notes"])
        wrong = {"没有 --reference": ["--save-profile", prof], "后缀不对": ["--reference", a, "--save-profile", tmp / "x.json"], "参考曲已经是档案": ["--reference", prof, "--save-profile", tmp / "y.mgprofile"], "第二首不存在": ["--reference", a, "--reference", tmp / "none.wav"]}
        got = {k: run("--out", tmp / "wrong", *v)[0] for k, v in wrong.items()}
        check("参数写错返回 2，什么都不做", set(got.values()) == {2} and not (tmp / "wrong").exists(), got)
    with env(**GONE):
        code, _ = run("--out", tmp / "old", "--reference", prof)
        r = rep("old")
        check("没有新引擎时给档案：跳过并写明老引擎不认它", code == 0 and r["matchering"]["route"] == "none" and "不" in r["matchering_skip_reason"], r["matchering_skip_reason"])


# ====================================================================== finish 和 post
def t_flow(tmp: Path) -> None:
    """三条路用同一套设置；新旧引擎的母带不混着复用；一版跑成一版没跑成时，两版改用同一套再比。"""
    import finish
    import post_run
    import selftest_mix as sm

    keep, sm.SR = sm.SR, 48000
    try:
        parts = sm.song_parts()
        proj = sm.project(tmp, {}, mix=np.zeros((48, 2)))
    finally:
        sm.SR = keep
    pj = common.read_json(proj / "project.json")
    del pj["selected_take"]
    common.write_json(proj / "project.json", pj)
    (proj / "04_takes" / "take.wav").unlink()
    (proj / "inbox" / "stems").mkdir()
    common.write_wav(proj / "inbox" / "take.wav", sum(np.asarray(v, dtype=np.float64) for v in parts.values()) * 0.7, 48000, "PCM_24")
    for i, (r, v) in enumerate(parts.items(), 1):
        common.write_wav(proj / "inbox" / "stems" / f"{i} {r.replace('_', ' ').title()}.wav", v * 0.7, 48000, "PCM_24")
    ref, other, genre = tmp / "ref.wav", tmp / "ref44.wav", common.load_genre("pop-mandopop")
    common.write_wav(ref, song(48000, 12, 2, 0.4), 48000, "PCM_24")
    common.write_wav(other, song(44100, 12, 3, 0.5), 44100, "PCM_24")
    take = proj / "04_takes" / "take.wav"
    n, rp = info(proj / "inbox" / "take.wav")[2], lambda f: common.read_json(Path(str(f).replace("_24bit.wav", "-report.json")))
    main = proj / "07_master" / "main" / "tune_master_24bit.wav"
    with env(**fake(tmp)):
        res, _ = quiet(finish.finish, proj, None, None, ref, None)
        r, readme = rp(main), (proj / "08_delivery" / "README.md").read_text(encoding="utf-8")
        inst = common.read_json(proj / "07_master" / "instrumental" / "tune_instrumental_master-report.json")
        check("finish：48 kHz 的完整版走新引擎，README 写明引擎；伴奏版不对标并提醒", r["matchering"]["route"] == "new" and "Matchering 2.1.0" in readme and inst["references"] == [] and any("伴奏版没有做" in w for w in res["warnings"]) and info(main) == (48000, 2, n), (r["matchering"], res["warnings"]))
        h = {f: common.sha256_file(f) for f in (*(proj / "05_stems").glob("*.wav"), take, ref, main)}
        q, _ = quiet(post_run.run, str(proj), reference=ref)
        a, b = Path(q["original"]), Path(q["remix"])
        check("post：同一个引擎做的母带直接复用，重混版用同一套设置", a == main and mb.state(rp(a)) == mb.state(rp(b)) == ("new", False) and rp(b)["matchering"]["settings"] == rp(a)["matchering"]["settings"] == {"internal_sample_rate": 48000, "fft_size": "auto"}, (q["original"], rp(b)["matchering"]))
        c = calls(tmp)
        check("三条路给引擎的设置完全一样", len({json.dumps({k: x[k] for k in ("rate", "fft", "limiter", "normalize", "subtype")}) for x in c}) == 1 and len(c) == 2, c)
        d = proj / "07_master" / "post" / "listen" / "delta.wav"
        x, y, z = (common.read_audio(f)[0].astype(np.float64) for f in (a, b, d))
        g = 10 ** (q["compare"]["gain_match_db"] / 20)
        check("delta.wav：格式和母带一样，内容就是对齐等响以后的差", info(d) == (48000, 2, n) and q["compare"]["align_lag_samples"] == 0 and float(np.abs(x - y * g - z).max()) < 1e-4, (info(d), float(np.abs(x - y * g - z).max())))
        md = Path(q["report"]).read_text(encoding="utf-8")
        check("报告里有“改了多少”一节：频谱距离、听感距离、差值文件，写明不说哪版好听", all(w in md for w in ("改了多少、改在哪", "频谱距离", "Zimtohrli 0.2.1", "listen/delta.wav", "不说哪版好听")) and q["change"]["distance"] > 0 and not re.search(r"\bnan\b", md.lower()), q["change"])
        check("分轨、整曲、参考曲、finish 的母带都没动", all(common.sha256_file(f) == v for f, v in h.items()) and not left(proj))
        with env(FAKE_MODE=f"once:{tmp / 'flag'}"):          # 两次里有一次失败：两版不能一版对标一版没对标
            q, _ = quiet(post_run.run, str(proj), reference=[ref, other], out=tmp / "once")
        a, b = Path(q["original"]), Path(q["remix"])
        check("一版对标成功、一版失败：都改成不对标再比，写明原因", mb.state(rp(a)) == mb.state(rp(b)) == ("none", False) and any("对不上" in s for s in q["notes"]) and common.sha256_file(main) == h[main], (mb.state(rp(a)), mb.state(rp(b)), q["notes"][:3]))
        lone = tmp / "lone" / "tune_master_24bit.wav"            # 复核挑出来的：旁边没有报告的母带，不能当成“没对标过”
        common.write_wav(lone, common.read_audio(main)[0], 48000, "PCM_24")
        q, _ = quiet(post_run.run, str(proj), reference=ref, original_master=lone, out=tmp / "lone-out")
        a, b = Path(q["original"]), Path(q["remix"])
        check("原整曲版母带旁边没有报告：重做一份来比，不把重混版也降成没对标", a != lone and lone.is_file() and mb.state(rp(a)) == mb.state(rp(b)) == ("new", False) and any("没有报告" in s for s in q["notes"]), (str(a), q["notes"][:3]))
        try:
            said = str(quiet(post_run.run, str(proj), mix=tmp / "lone-out" / "master" / "listen" / "delta.wav", out=tmp / "lone-out")[0].get("take"))
        except Exception as e:  # noqa: BLE001
            said = str(e)
        check("要处理的歌就是这次要写的差值文件：先停下说明白，不盖掉它", "会被盖掉" in said, said)
        only = [quiet(post_run.run, str(proj), mode="master-only", out=tmp / f"mo{i}", **k)[0] for i, k in enumerate(({"reference": other}, {"match_reference": ref}, {"reference": ref}))]
        reps = [rp(q["original"]) for q in only]
        check("只做母带（--mode master-only）：--reference 走新引擎，--match-reference 做匹配 EQ；已有同样设置的母带就直接用", [mb.state(r)[0] for r in reps] == ["new", "none", "new"] and [[x["used_by"] for x in r["references"]] for r in reps]
              == [["matchering 2.1.0"], ["match_eq"], ["matchering 2.1.0"]] and [Path(q["original"]) == main for q in only] == [False, False, True], [(mb.state(r), r["references"], r["notes"]) for r in reps])
        use = lambda **k: post_run.reuse_master(proj, "tune", take, genre, **k)[0]  # noqa: E731
        check("复用：同引擎同参考曲可以；换了参考曲、多一首、要匹配 EQ、不要参考曲都重做", use(reference=ref) == main and not any((use(reference=other), use(reference=[ref, other]), use(reference=ref, match_reference=ref), use())))
    with env(**GONE):
        check("复用：新引擎做的母带，现在没有新引擎了就重做", use(reference=ref) is None)
    f = Path(str(main).replace("_24bit.wav", "-report.json"))
    r = common.read_json(f)
    for label, used, mg in (("老引擎做的", "matchering", {"route": "legacy"}), ("以前没跑成的", mb.NOT_RUN, None), ("设置不一样的新引擎做的", "matchering 2.1.0", {"route": "new", "settings": {"internal_sample_rate": 48000, "fft_size": 4096}})):
        common.write_json(f, {**r, "references": [{**r["references"][0], "used_by": used}], "matchering": mg})
        with env(**fake(tmp)):
            check(f"复用：{label}母带，有新引擎时重做", use(reference=ref) is None)
    common.write_json(f, {**r, "references": [{**r["references"][0], "used_by": mb.NOT_RUN}], "matchering": None})
    with env(**GONE):
        check("复用：两边都是“没有运行”，和以前一样可以直接用", use(reference=ref) == main)

    with env(**GONE):
        near = tmp / "near.wav"                               # 参考曲和歌差得不多，匹配 EQ 才不会因为倒退被退回
        common.write_wav(near, common.read_audio(take)[0] * 0.5, 48000, "PCM_24")
        res, _ = quiet(finish.finish, proj, None, None, None, None, post=True, match_reference=near)
        ra, readme = rp(main), (proj / "08_delivery" / "README.md").read_text(encoding="utf-8")
        q = common.read_json(proj / "07_master" / "post" / "post-report.json")
        rb = rp(q["remix"])
        check("finish --match-reference --post：完整版和重混版都做匹配 EQ，两版状态一样，README 写明用没用上", "error" not in res["post"] and [x["used_by"] for x in ra["references"]] == ["match_eq"] and [x["used_by"] for x in rb["references"]] == ["match_eq"] and mb.settle(rp(q["original"]), rb) is None and "--match-reference" in readme, (res.get("post"), ra["references"], rb["references"]))
    seen, old = [], (finish.finish, post_run.run)
    try:
        finish.finish = lambda *a, **k: seen.append((a, k)) or {"technical_pass": True}
        post_run.run = lambda *a, **k: seen.append((a, k)) or {"dry_run": True, "plan": "", "anchor": {"recommend": ""}, "seconds": 0}
        for m in (finish.main, post_run.main):
            quiet(m, [str(proj), "--reference", str(ref), "--reference", str(other), "--match-reference", str(ref)])
    finally:
        finish.finish, post_run.run = old
    check("命令行：finish 和 post 都收几首 --reference 和一首 --match-reference", len(seen) == 2 and seen[0][0][3] == [ref, other] and seen[1][1]["reference"] == [ref, other] and all(k["match_reference"] == ref for _, k in seen), seen)
    check("命令行：参考曲不存在时 post 返回 2", quiet(post_run.main, [str(proj), "--reference", str(tmp / "none.wav")])[0] == 2)
    s = lambda route, eq=False: {"matchering": {"route": route}, "references": [{"used_by": "match_eq"}] if eq else [], "post_chain": {"used": "chain" if eq else "default"}}  # noqa: E731
    check("两版对不上时取两版都做得到的那一套", mb.settle(s("new"), s("new")) is None and mb.settle(s("new"), s("legacy"))[:2] == ("legacy", False) and mb.settle(s("none"), s("new"))[:2] == ("none", False) and mb.settle(s("new", True), s("new"))[:2] == ("auto", False))


# ====================================================================== 改了多少
def t_distance(tmp: Path) -> None:
    import fx_registry
    import post_measure as pm

    up = lambda v: all(x < y for x, y in zip(v, v[1:]))  # noqa: E731
    for sr, ch in ((44100, 2), (48000, 2), (48000, 1)):
        x = song(sr, 24, ch=ch).astype(np.float64)
        r = np.random.default_rng(7)
        w, at, sign = r.standard_normal(x.shape), r.integers(0, len(x) - 40, 200), ((-1.0) ** np.arange(24))[:, None]

        def clicks(k: int) -> np.ndarray:
            y = x.copy()
            for i in at[:k]:
                y[i: i + 24] += 0.4 * sign
            return y

        pk, D = float(np.abs(x).max()), lambda y: sd.compare(x, y, sr)["distance"]
        what = f"{sr} Hz {'立体声' if ch == 2 else '单声道'}"
        check(f"频谱距离（{what}）：自己比自己是 0，两版对调结果一样", D(x) == 0.0 and D(x + w * 0.01) == sd.compare(x + w * 0.01, x, sr)["distance"])
        for name, got in {"噪声": [D(x + w * 10 ** (g / 20)) for g in (-80, -70, -60, -50, -40, -30)], "削波": [D(np.clip(x, -c * pk, c * pk)) for c in (0.8, 0.6, 0.4, 0.25, 0.15)], "毛刺": [D(clicks(k)) for k in (1, 5, 25, 100, 200)]}.items():
            check(f"频谱距离（{what}）：{name}一档档加重，距离一档档变大", got[0] > 0 and up(got), got)
    sr, x = 48000, song(48000, 30).astype(np.float64)
    y = x.copy()
    y[12 * sr: 14 * sr] += 0.01 * np.random.default_rng(1).standard_normal((2 * sr, 2))
    q = sd.compare(x, y, sr)
    check("能指出差在哪一段", q["top"][0]["start_s"] < 12 < 14 < q["top"][0]["end_s"] and q["top"][0]["distance"] > 5 * q["windows"][0]["distance"], q["windows"])
    eq = lambda v, s: fx_registry.apply_chain(v.astype(np.float32), s, [{"fx": "eq", "params": {"bands": [{"type": "peak", "freq": 1000, "gain_db": 3, "q": 1.0}]}}], {})[0]  # noqa: E731
    got = [sd.compare(v, eq(v, s), s)["distance"] for s, v in ((s, sac_compat.resample(x, 48000, s)) for s in (44100, 48000, 96000))]
    check("同样的改动，44.1、48、96 kHz 量出来差不多", max(got) - min(got) < 0.05 * max(got), got)
    m = np.repeat(x.mean(axis=1, keepdims=True), 2, axis=1)
    check("单声道变宽、静音、很短：有数或写明没有，不出 nan", 0 < sd.compare(m, x, sr)["distance"] < 20 and sd.compare(x * 0, x * 0, sr)["distance"] is None and sd.compare(x[:300], x[:300], sr)["distance"] is None and "nan" not in json.dumps(sd.compare(np.vstack([x, x * 0]), np.vstack([x, x * 0 + 1e-4]), sr)).lower())

    # 起音：鼓头被削、被抬、和鼓头无关
    lv = lambda v: v * 10 ** ((pm.lufs_i(x, sr) - pm.lufs_i(v, sr)) / 20)  # noqa: E731
    shape = lambda a: lv(fx_registry.apply_chain(x.astype(np.float32), sr, [{"fx": "transient_shaper", "params": {"attack_db": a, "sustain_db": 0.0}}], {})[0])  # noqa: E731
    C = lambda v: sd.compare(x, v, sr)["onset"]  # noqa: E731
    cut, boost, noise = C(shape(-4)), C(shape(4)), C(lv(x + 0.01 * np.random.default_rng(2).standard_normal(x.shape)))
    check("起音相关：削鼓头明显大于 0，抬鼓头明显小于 0，加底噪接近 0", cut["corr"] > 0.4 and boost["corr"] < -0.4 and abs(noise["corr"]) < 0.1, (cut, boost, noise))
    check("起音那些时刻比别处多掉多少：削鼓头是正数，抬鼓头是负数", cut["extra_loss_db"] > 0.3 and boost["extra_loss_db"] < -0.3, (cut, boost))
    check("只拿差值的包络去比分不出削和抬，所以没用它", cut["envelope_corr"] > 0.2 and boost["envelope_corr"] > 0.2, (cut, boost))
    check("两版一样：起音相关不给数，写明原因", C(x)["corr"] is None and C(x)["why"])

    r = pm.compare_versions(x, shape(-4) * 0.5, sr, "mix")
    check("接进了 compare_versions：先对齐、等响再算，两个数都在，登记过", abs(r["metrics"]["spectral_distance"] - sd.compare(x, shape(-4), sr)["distance"]) < 0.01 and r["metrics"]["delta_onset_corr"] > 0.4 and r["detail"]["spectral"]["top"] and {"spectral_distance", "delta_onset_corr"} <= set(pm.METRICS), r["metrics"])
    late = np.vstack([np.zeros((300, 2)), x[:-300] * 0.5])
    q = pm.compare_versions(x, late, sr, "mix")["metrics"]
    check("晚 300 个样本、小 6 dB 的同一首：距离还是几乎 0", q["align_lag_samples"] == 300 and q["spectral_distance"] < 0.001, q)
    d, i = sd.delta(x, late, 300, 20 * np.log10(2))
    d2, _ = sd.delta(late, x, -300, -20 * np.log10(2))
    check("差值：早了晚了都能对齐，同一首减出来是空的，长度不变", d.shape == d2.shape == x.shape and max(np.abs(d).max(), np.abs(d2).max()) < 1e-6 and i["below_original_db"] < -100, i)


# ====================================================================== 听感距离（可选）
def t_zimtohrli(tmp: Path) -> None:
    x = song(48000, 22)
    y = x + 0.01 * np.random.default_rng(1).standard_normal(x.shape).astype(np.float32)
    with env(**GONE):
        q = sd.zimtohrli(x, y, 48000, tmp)
        check("没装：不给数，写明原因，不报错", q["distance"] is None and "没装" in q["why"], q)
    with env(**fake(tmp)):
        q = sd.zimtohrli(x, y, 48000, tmp)
        w = q.get("windows") or []
        check("四路分开算、分块算，最后不足 1 秒的并进前一块", set(q["channels"]) == {"left", "right", "mid", "side"} and len(w) == 3 and w[-1]["end_s"] == 22 and q["distance"] == max(q["channels"].values()) > 0, q)
        check("20.5 秒：最后半秒并进前一块", [v["end_s"] for v in sd.zimtohrli(x[: 984000], y[: 984000], 48000, tmp)["windows"]] == [10.0, 20.5])
        check("自己比自己是 0；44.1 kHz 换成 48 kHz 再量，歌不变", sd.zimtohrli(x, x, 48000, tmp)["distance"] == 0 and sd.zimtohrli(x, y, 44100, tmp)["windows"][-1]["end_s"] > 20)
        m = np.repeat(x.mean(axis=1, keepdims=True), 2, axis=1)
        check("单声道内容没有差声道这一路", set(sd.zimtohrli(m, m * 0.9, 48000, tmp)["channels"]) == {"left", "right", "mid"})
        bad = y.copy()
        bad[7] = np.nan
        got = [sd.zimtohrli(x[:9000], y[:9000], 48000, tmp), sd.zimtohrli(x, bad, 48000, tmp)]
        check("太短、有 nan（会让它的底层代码直接崩掉）：事先挡住", all(q["distance"] is None and "nan" in q["why"] for q in got), got)
        with env(FAKE_MODE="zt-crash"):
            q = sd.zimtohrli(x, y, 48000, tmp)
        check("它崩掉了也不拦后面的：不给数，写明原因，没留临时文件", q["distance"] is None and "没有算成" in q["why"] and not left(tmp), (q, left(tmp)))


# ====================================================================== 复核挑出来的
def t_review(tmp: Path) -> None:
    """2026-12-28 请别家模型复核时挑出来、造数据复现过的问题，每条留一个测试。"""
    import threading

    import post_measure as pm
    import post_run
    import stem_origin

    sr, genre = 48000, common.load_genre(None)
    x = song(sr, 8)
    noise = np.random.default_rng(3).standard_normal(x.shape).astype(np.float32)
    pairs, got = [(x, x + 0.02 * noise), (x * 0.1, x * 0.1 + 0.001 * noise)], [None, None]
    with env(**fake(tmp)):
        want = [sd.zimtohrli(a, b, sr, tmp)["distance"] for a, b in pairs]
        ts = [threading.Thread(target=lambda i=i: got.__setitem__(i, sd.zimtohrli(*pairs[i], sr, tmp))) for i in (0, 1)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        check("听感距离：两个线程同时量，各量各的，和分开量一样", [(q or {}).get("distance") for q in got] == want and not left(tmp), (got, want))
        (tmp / "zimtohrli_tmp").write_text("x", encoding="utf-8")
        try:
            q = sd.zimtohrli(x, x, sr, tmp)
        except OSError as e:
            q = {"distance": 0.0, "why": repr(e)}
        (tmp / "zimtohrli_tmp").unlink()
        check("听感距离：临时文件夹建不了也不拦后面的，写明原因", q["distance"] is None and "没有算成" in q["why"], q)

    y = x.astype(np.float64) * 10 ** (-1.0004 / 20)
    c = pm.compare_versions(x, y, sr, "mix")
    d = post_run.write_delta(x, y, sr, 0, c["detail"]["gain_db"], tmp / "d")
    check("差值：只差 1.0004 dB 的同一首，减完是空的（增益不能先取整）", d["below_original_db"] < -120, d)

    P, e = np.full((400, 22), 1e-3), np.full(400, 0.022)          # 起音很稀：400 帧里只有 8 帧在涨
    P[200:204] *= 10
    q = sd._onset(P, e, e * 0.1, e * 0.01)
    check("起音很稀：给得出数，或者写不知道，不能冒出 −60 dB", q["extra_loss_db"] is None or abs(q["extra_loss_db"]) < 1, q)
    seen, real = [], sd._onset
    try:
        sd._onset = lambda p, en, *r: seen.append((p, en)) or real(p, en, *r)
        t = np.arange(sr * 6) / sr
        low, high = (np.repeat(0.1 * np.sin(2 * np.pi * f * t)[:, None], 2, axis=1) for f in (105.0, 19000.0))
        for v in (low, high):
            sd.compare(v, v * 0.9, sr)
    finally:
        sd._onset = real
    share = [float(np.median(p.sum(axis=1) / en)) for p, en in seen]
    check("起音的频带：同一个频点只算一次，16 kHz 以上不算进来", 0.9 < share[0] <= 1.0001 and share[1] < 0.01, share)

    s = lambda by: {"references": [{"used_by": "match_eq"}], "post_chain": {"used": "chain", "steps": [{"fx": "eq", "bypass": False}, *({"fx": "match_eq", "bypass": b} for b in by)]}}  # noqa: E731
    check("匹配 EQ：链里写了 bypass 就是没做；有一步真做了才算", [mb.state(s(v))[1] for v in ((True,), (False,), (True, False))] == [False, True, True])

    box = tmp / "o" / "t_matchering_tmp"                      # 歌就放在和临时文件夹同名的地方
    box.mkdir(parents=True)
    common.write_wav(box / "t.wav", x, sr, "PCM_24")
    common.write_wav(tmp / "ref.wav", song(sr, 8, 2, 0.4), sr, "PCM_24")
    h = common.sha256_file(box / "t.wav")
    with env(**fake(tmp)):
        rep, _ = quiet(master.process, box / "t.wav", tmp / "o", "t", genre, reference=tmp / "ref.wav")
        check("歌放在 <名字>_matchering_tmp 里：不删它，对标照做，自己的临时文件夹收干净", (box / "t.wav").is_file() and common.sha256_file(box / "t.wav") == h and rep["matchering"]["route"] == "new" and left(tmp / "o") == ["t_matchering_tmp"], (rep["matchering"]["route"], left(tmp / "o")))

        prof = tmp / "p.mgprofile"
        with env(FAKE_MODE="nan"):
            rep, _ = quiet(master.process, box / "t.wav", tmp / "p1", "t", genre, reference=tmp / "ref.wav", save_profile=prof)
        check("新引擎交回来的音频不能用：对标档案也不留，和报告说的一致", not prof.exists() and rep["matchering"]["route"] == "none" and any("对标档案没存" in n for n in rep["notes"]), rep["notes"])
        prof.write_text("以前的", encoding="utf-8")
        with env(FAKE_MODE="nan"):
            quiet(master.process, box / "t.wav", tmp / "p2", "t", genre, reference=tmp / "ref.wav", save_profile=prof)
        kept = prof.read_text(encoding="utf-8") == "以前的"
        rep, _ = quiet(master.process, box / "t.wav", tmp / "p3", "t", genre, reference=tmp / "ref.wav", save_profile=prof)
        check("同名的对标档案：没做成时原样留着，做成了才换，并且写明换了", kept and prof.read_text(encoding="utf-8") != "以前的" and any("本来就有一份" in n for n in rep["notes"]) and not list(tmp.glob("*.part")), (kept, rep["notes"]))

    if sac_compat.matchering_version() is not None:
        common.write_wav(tmp / "m.wav", song(44100, 8, ch=1), 44100, "PCM_24")
        common.write_wav(tmp / "r44.wav", song(44100, 8, 2, 0.4), 44100, "PCM_24")
        with env(**GONE):
            rep, _ = quiet(master.process, tmp / "m.wav", tmp / "mono", "t", genre, reference=tmp / "r44.wav")
        check("老引擎：单声道的歌出来还是单声道", rep["matchering"]["route"] == "legacy" and info(Path(rep["outputs"]["master_24bit"])) == (44100, 1, 44100 * 8), (rep["matchering"]["route"], info(Path(rep["outputs"]["master_24bit"]))))
        import sac_compat as sc
        old = sc.import_matchering
        try:
            class Half:
                Result = staticmethod(lambda f, *a, **k: f)

                @staticmethod
                def process(target, reference, results):
                    v, r = common.read_audio(Path(target))
                    common.write_wav(Path(results[0]), v[: len(v) // 2], r, "FLOAT")
            sc.import_matchering = lambda: Half
            with env(**GONE):
                rep, _ = quiet(master.process, tmp / "r44.wav", tmp / "half", "t", genre, reference=tmp / "r44.wav")
        finally:
            sc.import_matchering = old
        check("老引擎交回来的长度不对：不用它，写明原因", rep["matchering"]["route"] == "none" and "个样本" in rep["matchering_skip_reason"] and info(Path(rep["outputs"]["master_24bit"]))[2] == 44100 * 8, rep["matchering_skip_reason"])

    quiet(master.process, box / "t.wav", tmp / "stop", "t", genre)
    f, keep = tmp / "stop" / "t_master-report.json", master.render
    had = f.is_file()
    try:
        master.render = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
        try:
            quiet(master.process, box / "t.wav", tmp / "stop", "t", genre)
        except KeyboardInterrupt:
            pass
    finally:
        master.render = keep
    check("母带写到一半被停掉：旧报告不会留着给它作证", had and not f.exists())

    known = tmp / "k"
    known.mkdir()
    common.write_json(known / "separation.json", {"tracks": {"drums": {"sha256": [1]}, "bass": {"sha256": "ab", "models": 3, "release_ok": []}, "vocals": {"sha256": "cd", "models": ["m"], "release_ok": "yes"}}, "mode": ["x"]})
    try:
        q = stem_origin.separated(known)
    except TypeError as e:
        q = {"崩了": repr(e)}
    check("分离记录被改坏了：坏的那几条当没有，别的照认，不崩", set(q) == {"ab", "cd"} and q["ab"]["release_ok"] == "unknown" and q["cd"]["models"] == ["m"], q)
    pj = tmp / "pj"
    (pj / "01_analysis").mkdir(parents=True)
    common.write_json(pj / "01_analysis" / "source-spec.json", {"files": [{"role": "drums", "sha256": "ef", "stem_origin": {"from": stem_origin.SUNO}}]})
    q = stem_origin.delivery_check(pj, [{"file": "05_stems/drums.mp3", "sha256": "ef"}])
    check("官方分轨不是 WAV：交付清单认得出是 Suno 下载的（导入时读到过）", q[0][0]["from"] == stem_origin.SUNO and q[1] is None, q)


# ====================================================================== 真引擎（装了才跑）
def t_real(tmp: Path) -> None:
    e = mb.engine()
    if not e["version"]:
        print(f"[SKIP] 真引擎：{e['why']}。对标效果和换采样率的质量没有验证")
        return
    dark, bright = song(48000, 20, 1, 1.3), song(44100, 20, 2, 0.5)
    common.write_wav(tmp / "s.wav", dark, 48000, "PCM_24")
    common.write_wav(tmp / "参考 曲.wav", bright, 44100, "PCM_24")
    one, two = (quiet(master.process, tmp / "s.wav", tmp / k, "t", common.load_genre(None), reference=tmp / "参考 曲.wav")[0] for k in ("一", "二"))
    plain = quiet(master.process, tmp / "s.wav", tmp / "plain", "t", common.load_genre(None))[0]
    f, g, h = (Path(r["outputs"]["master_24bit"]) for r in (one, two, plain))
    check("真引擎：48 kHz 的歌配 44.1 kHz 的参考曲，长度、声道、采样率不变，两次结果一样", one["matchering"]["route"] == "new" and info(f) == (48000, 2, len(dark)) and common.sha256_file(f) == common.sha256_file(g), one["matchering"])

    def tilt(x: np.ndarray, sr: int) -> float:
        p, q = np.abs(np.fft.rfft(x.mean(axis=1))) ** 2, np.fft.rfftfreq(len(x), 1 / sr)
        return 10 * float(np.log10(p[(q > 4000) & (q < 12000)].sum() / p[(q > 300) & (q < 1500)].sum()))

    a, b, c = tilt(common.read_audio(f)[0], 48000), tilt(common.read_audio(h)[0], 48000), tilt(bright, 44100)
    check("真引擎：高低频的比例明显向参考曲靠（只说明像，不说明好听）", abs(a - c) < 0.4 * abs(b - c), f"参考曲 {c:.1f} dB，对标后 {a:.1f}，没对标 {b:.1f}")


SUITES = {"engine": t_engine, "matrix": t_matrix, "fallback": t_fallback, "profile": t_profile, "flow": t_flow, "distance": t_distance, "zimtohrli": t_zimtohrli, "review": t_review, "real": t_real}


def main(argv=None) -> int:
    import shutil

    common.utf8_stdio()
    ap = argparse.ArgumentParser(prog="selftest_refmatch", description="参考母带的接线和退回、改前改后评测的自测")
    ap.add_argument("--only", help="只跑哪几组：" + ",".join(SUITES))
    a = ap.parse_args(argv)
    names = [w for w in (a.only or ",".join(SUITES)).split(",") if w]
    if any(n not in SUITES for n in names):
        print(f"没有这一组: {a.only}", file=sys.stderr)
        return 2
    RES.clear()
    try:
        for n in names:
            t0 = time.perf_counter()
            with tempfile.TemporaryDirectory(prefix="suno-refmatch-", ignore_cleanup_errors=True) as d:
                try:
                    SUITES[n](Path(d).resolve())
                except (Exception, SystemExit) as e:  # noqa: BLE001  一组崩了接着跑下一组
                    check(f"{n} 这一组跑完", False, f"{type(e).__name__}: {e} | " + " | ".join(ln.strip() for ln in traceback.format_exc().splitlines()[-7:-1]))
            print(f"  {n}: {time.perf_counter() - t0:.1f} 秒")
    finally:
        if _ENV.get("root"):
            shutil.rmtree(_ENV["root"], ignore_errors=True)
            _ENV.clear()
    ok = sum(r[1] for r in RES)
    for name, _, d in [r for r in RES if not r[1]]:
        print(f"没过：{name}  {d}")
    print(f"参考母带与改动评测自测: {ok}/{len(RES)} 通过")
    return 0 if ok == len(RES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
