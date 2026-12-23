"""sp.py ear2: the local second ear (MOSS-Music-8B on the user's GPU).

Suno's audio-listen (sp.py listen) can only hear clips on suno.com. MOSS-Music runs locally on any audio file
(downloaded takes, reference tracks, old songs) and gives an independent vote.

  sp.py ear2 check <song> --take r1-1 --audio <wav>   [--quant 4bit|8bit]
      Ask the same card items as `sp.py listen` (plus the decoys and taste scores), one short yes/no or
      0-10 question each with greedy decoding (MOSS loses the thread on one long JSON checklist; tested
      2026-12-08). The answers become one more vote in 01_analysis/listen/<take>.json via `listen add`.

  sp.py ear2 describe <audio> [<audio> ...] [--prompt "..."] [--out file.json]
      Free description of any file: genre, tempo feel, instruments, vocal, structure with timestamps.

The model lives in its own environment (.venv-moss) and is driven through studio_tools.run_external
(Iron Rule 15). Paths are in studio_tools KEYS: moss_python, moss_repo, moss_model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from common import find_tool, now_iso, resolve_project, run, utf8_stdio, write_json  # noqa: E402

EARS = {
    "moss": {"runner": _HERE / "ear2_runner.py", "keys": ("moss_python", "moss_repo", "moss_model"),
             "label": "MOSS-Music-8B (local)"},
    "mf": {"runner": _HERE / "ear3_runner.py", "keys": ("mf_python", None, "mf_model"),
           "label": "Music Flamingo 2601 (local, non-commercial licence)"},
}
READABLE = {".wav", ".flac", ".ogg", ".aiff", ".aif"}

DESCRIBE_PROMPT = ("Describe this song as a pop/R&B/hip-hop producer: genre, tempo feel, every instrument you hear, "
                   "the lead vocal (register, warm or bright, rasp, breathiness, twang) and how each section is "
                   "delivered (sung, melodic rap, rap), the song structure with timestamps, how the first 10 "
                   "seconds work, and the mix character.")

TASTE_Q = {
    "rasp": "Rate the rasp or grit in the lead vocal from 0 (perfectly clean) to 10 (very raspy). Answer with one integer only.",
    "breathiness": "Rate how breathy the lead vocal is from 0 to 10. Answer with one integer only.",
    "twang_brightness": "Rate the twang or bright metallic edge of the lead vocal from 0 to 10. Answer with one integer only.",
    "ai_vocal_artifacts": "Rate how synthetic or artifact-laden the lead vocal sounds from 0 (fully natural) to 10. Answer with one integer only.",
    "chorus_hook_strength": "Rate how catchy and hummable the chorus melody is from 0 to 10. Answer with one integer only.",
}
SECTION_WORDS = {"Verse 1": "the first verse", "Verse 2": "the second verse", "Bridge": "the bridge",
                 "Outro": "the outro", "Pre-Chorus": "the pre-chorus", "Chorus": "the chorus"}


def paths(ear: str = "moss") -> dict[str, Path]:
    from studio_tools import studio_paths
    p = studio_paths()
    py, repo, model = EARS[ear]["keys"]
    return {"python": p[py], "repo": p[repo] if repo else None, "model": p[model]}


def ready(ear: str = "moss") -> tuple[bool, str]:
    p = paths(ear)
    if not p["python"].exists():
        return False, f"{ear}: 缺环境 {p['python']}（装法见 references/local-studio.md「第二耳朵」）"
    if p["repo"] is not None and not (p["repo"] / "src").is_dir():
        return False, f"{ear}: 缺代码 {p['repo']}"
    if not any(p["model"].glob("*.safetensors")):
        return False, f"{ear}: 缺权重 {p['model']}"
    return True, ""


def installed_ears() -> list[str]:
    return [e for e in EARS if ready(e)[0]]


def readable_copy(audio: Path, tmp: Path) -> Path:
    """The runner reads with soundfile; anything else goes through ffmpeg to a temporary WAV (original untouched)."""
    if audio.suffix.lower() in READABLE:
        return audio
    ff = find_tool("ffmpeg")
    if not ff:
        raise SystemExit(f"⛔ {audio.name} 不是 WAV/FLAC，又找不到 ffmpeg 转换")
    out = tmp / (hashlib.sha1(str(audio).encode()).hexdigest()[:10] + ".wav")
    run([ff, "-y", "-v", "error", "-i", str(audio), "-ac", "2", str(out)])
    return out


def run_jobs(jobs: list[dict], quant: str, log: Path | None = None, temperature: float = 0.3,
             ear: str = "moss") -> dict:
    from studio_tools import run_external
    ok, why = ready(ear)
    if not ok:
        raise SystemExit("⛔ " + why)
    p = paths(ear)
    with tempfile.TemporaryDirectory(prefix="ear2-") as td:
        jf, of = Path(td) / "jobs.json", Path(td) / "out.json"
        jf.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
        run_external([p["python"], EARS[ear]["runner"], "--repo", p["repo"] or "", "--model", p["model"], "--jobs", jf, "--out", of,
                      "--quant", quant, "--temperature", temperature], log_path=log, timeout=3600,
                     env={"PYTHONWARNINGS": "ignore"})
        return json.loads(of.read_text(encoding="utf-8"))


def yes_no(text: str):
    t = (text or "").strip().lower()
    if re.match(r"^\W*(yes|yeah|present|true)\b", t):
        return True
    if re.match(r"^\W*(no|not|absent|false)\b", t):
        return False
    return None


def first_int(text: str):
    m = re.search(r"\b(10|[0-9])\b", text or "")
    return int(m.group(1)) if m else None


def delivery_of(text: str) -> str | None:
    t = (text or "").lower()
    if "melodic" in t:
        return "melodic rap"
    if "rap" in t:
        return "rap"
    if "spoken" in t:
        return "spoken"
    if "sung" in t or "sing" in t:
        return "sung"
    return None


# ----------------------------------------------------------------------------- commands

def cmd_check(a) -> int:
    ears = installed_ears() if a.ear == "all" else [a.ear]
    if not ears:
        print("⛔ 一只本地耳朵都没装好；sp.py ear2 status 看缺什么")
        return 2
    rc = 0
    for ear in ears:
        rc = max(rc, check_one(a, ear))
    return rc


def check_one(a, ear: str) -> int:
    import listen

    proj = resolve_project(a.song)
    card = listen.load_card(proj)
    audio = Path(a.audio).resolve()
    if not audio.exists():
        print(f"⛔ 找不到音频：{audio}")
        return 2
    jobs = []
    with tempfile.TemporaryDirectory(prefix="ear2a-") as td:
        src = readable_copy(audio, Path(td))
        for it in card["items"] + card["decoys"]:
            jobs.append({"id": "item:" + it["key"], "audio": str(src), "time_marker": False, "temperature": 0,
                         "max_new_tokens": 4,
                         "prompt": f"Listen to the whole song. Is this clearly present: {it['listen_for']}? "
                                   "Answer only yes or no."})
        for f, q in TASTE_Q.items():
            jobs.append({"id": "num:" + f, "audio": str(src), "time_marker": False, "temperature": 0,
                         "max_new_tokens": 4, "prompt": q})
        jobs.append({"id": "lift", "audio": str(src), "time_marker": False, "temperature": 0, "max_new_tokens": 4,
                     "prompt": "Does the final chorus clearly lift above the earlier choruses? Answer only yes or no."})
        labels = card["sections"]
        for num, want in card["delivery"].items():
            lab = labels[int(num) - 1].split(" (")[0]
            base = re.sub(r"\s+\d+$", "", lab)
            if want == "sung" and base not in ("Verse 1", "Verse 2", "Verse", "Bridge"):
                continue
            words = SECTION_WORDS.get(lab) or SECTION_WORDS.get(base) or f"the {lab.lower()}"
            jobs.append({"id": f"deliv:{num}", "audio": str(src), "time_marker": False, "temperature": 0,
                         "max_new_tokens": 6,
                         "prompt": f"How is the lead vocal delivered in {words}: sung, melodic rap, or rap? "
                                   "Answer with one of these only."})
        log = proj / "01_analysis" / "listen" / f"ear2-{ear}-{a.take}.log"
        print(f"{EARS[ear]['label']} 本地听：{len(jobs)} 个短问题（{a.quant}）…")
        out = run_jobs(jobs, a.quant, log, ear=ear)

    ans: dict = {"checklist": {}, "delivery": {}}
    raw = {}
    for r in out["results"]:
        raw[r["id"]] = r.get("answer") if r.get("ok") else ("ERROR " + r.get("error", ""))
        if not r.get("ok"):
            continue
        kind, _, key = r["id"].partition(":")
        if kind == "item":
            h = yes_no(r["answer"])
            if h is not None:
                ans["checklist"][key] = {"heard": h, "where": []}
        elif kind == "num":
            v = first_int(r["answer"])
            if v is not None:
                ans[key] = v
        elif kind == "deliv":
            d = delivery_of(r["answer"])
            if d:
                ans["delivery"][key] = d
        elif r["id"] == "lift":
            h = yes_no(r["answer"])
            if h is not None:
                ans["final_chorus_lift"] = h
    sha = hashlib.sha1(audio.read_bytes()[:1 << 20]).hexdigest()[:10]
    doc = {"id": f"{ear}-{sha}-{out['quant']}", "source": EARS[ear]["label"], "status": "complete",
           "created_at": now_iso(), "audio": str(audio), "raw": raw,
           "answer": f"Local {ear} short-question answers.\n```json\n" + json.dumps(ans, ensure_ascii=False) + "\n```"}
    ans_file = proj / "01_analysis" / "listen" / f"ear2-{ear}-{a.take}-{sha}.json"
    write_json(ans_file, doc)
    print(f"✓ 回答 {ans_file}（显存峰值 {out.get('peak_vram_gb')} GB）")
    return listen.main(["add", a.song, "--take", a.take, "--answer-file", str(ans_file)])


def cmd_describe(a) -> int:
    files = [Path(x).resolve() for x in a.audio]
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        print("⛔ 找不到：" + "；".join(missing))
        return 2
    with tempfile.TemporaryDirectory(prefix="ear2d-") as td:
        jobs = [{"id": str(f), "audio": str(readable_copy(f, Path(td))), "prompt": a.prompt or DESCRIBE_PROMPT,
                 "max_new_tokens": a.max_tokens, "time_marker": True} for f in files]
        ears = installed_ears() if a.ear == "all" else [a.ear]
        outs = {}
        for ear in ears:
            outs[ear] = out = run_jobs(jobs, a.quant, temperature=0.3, ear=ear)
            for r in out["results"]:
                print(f"\n=== [{ear}] {Path(r['id']).name}（{r.get('seconds')} 秒）===\n{r.get('answer') or r.get('error')}")
    if a.out:
        write_json(Path(a.out), {"generated": now_iso(), "ears": outs})
        print(f"\n✓ {a.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="sp.py ear2", description="第二耳朵：本地 MOSS-Music-8B（显卡）听歌")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="按卡逐项短问，结果作为一票并进 sp.py listen 的投票")
    p.add_argument("song")
    p.add_argument("--take", required=True)
    p.add_argument("--audio", required=True, help="这条 take 的音频（官方 WAV，或 MP3：会临时转成 WAV，原文件不动）")
    p.add_argument("--quant", choices=["4bit", "8bit"], default="4bit")
    p.add_argument("--ear", choices=["all", *EARS], default="all", help="用哪只耳朵（默认装好的全部，每只一票）")
    p = sub.add_parser("describe", help="自由描述任意音频（参考曲、旧歌）")
    p.add_argument("audio", nargs="+")
    p.add_argument("--prompt")
    p.add_argument("--max-tokens", type=int, default=700)
    p.add_argument("--quant", choices=["4bit", "8bit"], default="4bit")
    p.add_argument("--out")
    p.add_argument("--ear", choices=["all", *EARS], default="all")
    p = sub.add_parser("status", help="第二耳朵装好了没有")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        for ear in EARS:
            ok, why = ready(ear)
            print(f"✓ {EARS[ear]['label']}：{paths(ear)['model']}" if ok else "✗ " + why)
        return 0 if installed_ears() else 1
    return {"check": cmd_check, "describe": cmd_describe}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
