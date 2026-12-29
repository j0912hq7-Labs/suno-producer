"""分轨从哪来、能不能进要发行的成品。separate 写许可，ingest 把来源带进 source-spec.json，deliver 用它提醒。

只认两种证据，认不出就写“不知道”，不看文件名猜：
  - sha256 和 sp.py separate 记下的输出一样：本机分的，模型和许可照那份记录；
  - 文件自带的说明里有 made with suno：Suno 官方下载。
只提醒，不拦。许可登记在 studio_tools.SEP_MODELS。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import read_json  # noqa: E402
import studio_tools as st  # noqa: E402

STRICT = {"yes": 0, "unknown": 1, "no": 2}  # 一条轨经过几个模型时，最严的那个说了算
SEPARATED, SUNO, UNKNOWN = "本机 sp.py separate", "Suno 官方下载", "不知道"


def track_license(mode: str | None, track: str | None, licenses: dict | None = None) -> dict:
    """一条轨经过了哪几个模型、能不能进成品。full 里的乐器轨先过 MelBand 再过 Demucs，两个都算。"""
    if mode == "full":
        keys = ["vocals"] if track in ("vocals", "instrumental") else ["vocals", "6stem"]
    else:
        keys = [mode] if mode in st.SEP_MODELS else []
    lic = licenses or st.SEP_MODELS
    return {"models": [st.SEP_MODELS[k]["model"] for k in keys], "release_ok": max((lic[k]["release_ok"] for k in keys), key=STRICT.get, default="unknown")}


def separated(*folders: Path) -> dict[str, dict]:
    """这些目录里（含子目录）每份分离记录登记过的输出：sha256 → 来源。2026-12-28 以前的记录没写许可，按现在登记的补。"""
    out: dict[str, dict] = {}
    for root, f in [(Path(d), p) for d in folders if Path(d).is_dir() for n in ("manifest.json", "separation.json") for p in sorted(Path(d).rglob(n))]:
        try:
            d = read_json(f) or {}
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict):
            continue
        if d.get("tool") == "sp.py separate" and isinstance(d.get("params"), dict):
            # earlier_outputs：同一个目录里留着的、别的文件分出来的分轨（2026-12-28）
            mode, rows = d["params"].get("mode"), [(o.get("track"), o) for k in ("outputs", "earlier_outputs") for o in d.get(k) or [] if isinstance(o, dict)]
        elif f.name == "separation.json" and isinstance(d.get("tracks"), dict):
            mode, rows = d.get("mode"), [(t, o) for t, o in d["tracks"].items() if isinstance(o, dict)]
        else:
            continue
        mode = mode if isinstance(mode, str) else None
        for t, o in rows:
            if isinstance(o.get("sha256"), str) and o["sha256"]:      # 记录被改坏了的那几条当没有
                ok = isinstance(o.get("models"), list) and o.get("release_ok") in list(STRICT)
                lic = {k: o[k] for k in ("models", "release_ok")} if ok else track_license(mode, t)
                out.setdefault(o["sha256"], {"from": SEPARATED, "track": t, **lic, "record": f.relative_to(root).as_posix()})
    return out


def origin(sha: str | None, comment: str | None, known: dict[str, dict]) -> dict:
    if sha in known:
        return dict(known[sha])
    return {"from": SUNO if "made with suno" in (comment or "").lower() else UNKNOWN}


def comment_of(tags: dict | None) -> str | None:
    """ffprobe 的 format_tags 里的说明；不同容器大小写不一样。"""
    return next((v for k, v in (tags or {}).items() if k.lower() == "comment"), None)


# ------------------------------------------------------------------------------------------------ deliver
def _zh(role: str) -> str:
    return {"lead_vocals": "主唱", "backing_vocals": "和声", "instrumental": "伴奏整轨", "drums": "鼓", "percussion": "打击乐", "bass": "贝斯", "guitar": "吉他", "keyboard": "键盘",
            "strings": "弦乐", "brass": "铜管", "woodwinds": "木管", "synth": "合成器", "fx": "其他（fx）"}.get(role, role)


def delivery_check(project: Path, originals: list[dict]) -> tuple[list[dict], str | None]:
    """交付时每条分轨的来源，和要提醒的一句话（没有就是 None）。originals 是 deliver.originals() 的结果。"""
    from stems_build import VOCAL_ROLES

    mix = read_json(project / "06_mix" / "stems-report.json", {}) or {}
    stems = mix.get("all_stems_sha256") or {Path(r["file"]).stem: r["sha256"] for r in originals if r["file"].startswith("05_stems/") and r["file"].count("/") == 1}
    spec = {r.get("sha256"): r["stem_origin"] for r in (read_json(project / "01_analysis" / "source-spec.json", {}) or {}).get("files") or [] if isinstance(r, dict) and isinstance(r.get("stem_origin"), dict)}
    known = {s: o for s, o in spec.items() if o.get("from") in (SEPARATED, SUNO)} | separated(project)      # 不是 WAV 的官方分轨，来历只有导入时读得到
    comments = {r["sha256"]: r["comment"] for r in originals if r.get("comment")}
    rows = [{"role": r, "sha256": s, **origin(s, comments.get(s), known)} for r, s in sorted(stems.items())]
    bad = [r for r in rows if r.get("release_ok") == "no"]
    if not bad:
        return rows, None

    names = {r["role"] for r in bad}
    # 伴奏用的是哪份：整轨的 instrumental，还是各乐器相加（stems_build 决定的）
    acc = names & {"instrumental"} if mix.get("instrumental_source") == "instrumental_file" else names - {*VOCAL_ROLES, "instrumental"}
    post = ((read_json(project / "project.json", {}) or {}).get("post_promoted") or {}).get("version") == "post"
    used = [w for w, hit in (("主版本（选的是重混版）", post), ("伴奏", acc), ("TV 版", (acc or "backing_vocals" in names) and (project / "06_mix" / "instrumental_with_bgv.wav").is_file()), ("清唱", names & set(VOCAL_ROLES)), ("分轨包和工程", names)) if hit]
    no = [m for m in st.SEP_MODELS.values() if m["release_ok"] == "no" and any(m["model"] in r["models"] for r in bad)]
    text = (f"{'、'.join(_zh(r['role']) for r in bad)}这 {len(bad)} 条分轨不能进要发行的成品：是在本机用 {'、'.join(m['note'].split('：')[0] for m in no) or '许可不允许的模型'} 分的"
            + "".join(f"，{m['license_note']}（{m['license_urls'][0]}）" for m in no[:1])
            + f"。用到它们的有：{'、'.join(used)}{'' if post else '；主版本是整曲做的，不受影响'}。换法：从 Suno 下载这首歌的官方分轨，换掉 inbox 里的这几条，重跑 sp.py ingest 和 sp.py finish；"
              "没有官方分轨时，只留 sp.py separate --mode vocals 分的人声和伴奏两条也可以。这只是提醒，文件都照常做好了。")
    return rows, text
