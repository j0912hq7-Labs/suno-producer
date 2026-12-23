"""Self-test for the divergence-layer scripts (creativity upgrade). Kept apart from selftest.py so that `sp.py selftest`
stays exactly as in V6.1. Everything runs in a temporary folder; the real workspace is never touched.

    sp.py selftest-creative
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

CARD = """# 测试 — Suno 输入

## Settings
- Model: latest-flagship
- Variety: Off
- Weirdness: 50
- Style Influence: 50

## Title
测试歌

## Style
Husky Mandarin male baritone rap vocal with crisp diction. Dark trap at 140 BPM in C minor with a steady half-time bounce. Booming 808 bass, erhu lead and orchestral strings. Tense and defiant. Modern polished production in a wide dark room.

## Exclude
autotune, EDM drop

## Lyrics
[Intro]

[Verse 1 - quiet, close]
我从小路走出来
脚下的泥还没干

[Chorus - biggest, layered harmonies]
你叫我的名字
我就站起来

[Bridge - drums out, piano only]
灯还亮着

[Final Chorus - biggest]
你叫我的名字
我就站起来

[Outro - fade]
[End]
"""


def _docx(path: Path, paragraphs: list[str]) -> None:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{p}</w:t></w:r></w:p>' for p in paragraphs)
    xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{w}"><w:body>{body}</w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    import creative_switches as cs  # noqa: PLC0415
    import ledger as lg  # noqa: PLC0415

    results = []

    def expect(name, ok, detail=""):
        results.append((bool(ok), name, detail))

    tmp = Path(tempfile.mkdtemp(prefix="suno-creative-selftest-"))
    try:
        # --- switches
        sw = cs.load()
        expect("开关: 总开关读得出来，分项跟着总开关走", isinstance(sw["divergence"], bool) and cs.enabled("ledger_compare") == sw["divergence"],
               str(sw.get("divergence")))
        proj = tmp / "proj"
        proj.mkdir()
        (proj / "project.json").write_text(json.dumps({"creative": {"divergence": "on"}}), encoding="utf-8")
        expect("开关: project.json 能单首打开总开关，已实装的分项随之生效", cs.enabled("ledger_compare", proj), "")
        expect("开关: 没实装的分项仍然是 off", not cs.enabled("series_mode", proj) and not cs.enabled("exploration_round", proj), "")

        # --- features of a card
        f = lg.features(CARD)
        expect("特征: BPM、调式", f["bpm"] == [140] and f["mode"] == "minor" and f["keys"] == ["C minor"], f"{f['bpm']} {f['mode']} {f['keys']}")
        expect("特征: 流派和乐器", {"trap", "rap", "orchestral"} <= set(f["genres"]) and {"808", "erhu", "strings"} <= set(f["instruments"]),
               f"{f['genres']} {f['instruments']}")
        expect("特征: 段落骨架归一（Final Chorus 算 chorus，去掉 End）", f["skeleton"] == ["intro", "verse", "chorus", "bridge", "chorus", "outro"], str(f["skeleton"]))
        cues = {s: c for s, c in f["cues"]}
        expect("特征: 段落提示按同义归类", "subtract" in cues.get("bridge", []) and "biggest" in cues.get("chorus", []), str(f["cues"]))
        expect("特征: 小写的 a minor 不算调", lg.features("## Style\nWarm piano with a minor-key mood.\n")["keys"] == [], "")
        duet = lg.features("## Style\nDuet.\n\n## Lyrics\n[Verse 1]\n[Male]\n你好\n[Female]\n你好\n[Both]\n你好\n[Spoken]\n来\n[Chorus]\n好\n")
        expect("特征: [Male] [Female] [Both] [Spoken] 这类演唱标签不算段落", duet["skeleton"] == ["verse", "chorus"], str(duet["skeleton"]))
        expect("特征: 降号写法统一", lg.features("## Style\nPop in E-flat major and Eb major.\n")["keys"] == ["E♭ major"], "")
        expect("特征: hook 取第一遍副歌的第一句", f["hook"] == "你叫我的名字", str(f["hook"]))

        # --- ledger storage + compare
        pdir = tmp / "projects"
        card_b = ("## Style\nWarm female alto vocal. Acoustic folk waltz at 96 BPM in D major, 3/4. Fingerpicked acoustic guitar and upright bass. Tender. Live room.\n\n"
                  "## Lyrics\n[Verse 1]\n风吹过田埂\n[Pre-Chorus - rising]\n天快亮了\n[Chorus - open]\n回家吧\n[Verse 2]\n灯下的人\n[Chorus - open]\n回家吧\n")
        for name, style in (("song-a", CARD), ("song-b", card_b), ("song-a-ko", CARD)):
            (pdir / name / "03_suno_inputs").mkdir(parents=True)
            (pdir / name / "03_suno_inputs" / "suno-input.md").write_text(style, encoding="utf-8")
            (pdir / name / "project.json").write_text(json.dumps({"name": name, "created": "2026-11-0" + str(len(name) % 9) + "T00:00:00"}), encoding="utf-8")
        (pdir / "_variants.json").write_text(json.dumps({"song-a-ko": "song-a"}), encoding="utf-8")
        rc = lg.main(["--projects", str(pdir), "backfill"])
        recs = lg.load(pdir)
        expect("账本: 回填写出 3 条，语言版记成 variant_of", rc == 0 and len(recs) == 3 and next(r for r in recs if r["id"] == "song-a-ko")["variant_of"] == "song-a", str([r["id"] for r in recs]))
        before = (pdir / "_ledger.jsonl").read_text(encoding="utf-8")
        lg.main(["--projects", str(pdir), "backfill"])
        after = (pdir / "_ledger.jsonl").read_text(encoding="utf-8")
        strip = lambda t: "\n".join(json.dumps({k: v for k, v in json.loads(l).items() if k != "added"}, sort_keys=True) for l in t.splitlines())  # noqa: E731
        expect("账本: 重复回填结果不变", strip(before) == strip(after), "")
        new_card = lg.features(CARD.replace("Husky", "Raspy"))
        res = lg.compare_records(new_card, recs, group="new-song")
        top = {x["id"]: x for x in res}
        expect("比较: 风格相同的歌标成相近，语言版只算一首", top.get("song-a", {}).get("flag") and "song-a-ko" not in top, str([(x["id"], x["same"]) for x in res]))
        expect("比较: 风格不同的歌不标", not top.get("song-b", {}).get("flag", True), str(top.get("song-b", {}).get("same")))
        res_own = lg.compare_records(lg.features(CARD), recs, group="song-a")
        expect("比较: 同一组（原曲和它的语言版）互不比较", all(x["id"] not in ("song-a", "song-a-ko") for x in res_own), str([x["id"] for x in res_own]))
        empty_root = [{"id": "seg", "date": "2026-11-01", "empty": True, "style": ""},
                      {"id": "one", "date": "2026-11-02", "variant_of": "seg", **lg.features(CARD)}]
        reps = lg.representatives(empty_root)
        expect("比较: 原曲是空卡时，用它第一个非空的版本代表这首歌", list(reps) == ["seg"] and reps["seg"]["id"] == "one", str({k: v["id"] for k, v in reps.items()}))
        expect("账本: 808 bass 和 upright bass 不再另算一个 bass", lg.features("## Style\nDeep 808 bass and upright bass.\n")["instruments"] == ["808", "upright bass"], "")
        shutil.rmtree(pdir / "song-b")
        recs2 = lg.load(pdir)
        expect("账本: 删掉的项目只标已删除，不报错，比较时跳过",
               next(r for r in recs2 if r["id"] == "song-b")["deleted"] and all(x["id"] != "song-b" for x in lg.compare_records(new_card, recs2, group="x")), "")
        three = [{"id": f"r{i}", "date": f"2026-11-1{i}", **lg.features(CARD.replace("Husky", f"Husky{i}"))} for i in range(3)]
        o = lg.overused(three, last=10, min_count=3)
        expect("账本: 列出最近 10 首里用了 3 次以上的写法", ("808", 3) in o["instruments"], str(o["instruments"][:3]))

        # --- multilingual Word split: paragraph 2 lists every language and must not start a section
        dx = tmp / "테스트 다국어 최종본.docx"
        _docx(dx, ["테스트 — 원문·중국어", "한국어 원문 1편 · 중국어판·영어판·일본어판·베트남어판", "테스트 · 한국어 원문", "제목", "테스트",
                   "스타일", "acoustic folk, 84 BPM, warm male vocal", "가사", "[Verse 1]", "밥을 지었네", "[Chorus]", "같이 먹자",
                   "기타 설정", "BPM: 원고에 없어 84 BPM으로 지정", "테스트 · 중국어판", "제목", "测试", "스타일", "acoustic folk, 84 BPM, Mandarin Chinese vocals",
                   "가사", "[Verse 1]", "饭做好了", "[Chorus]", "一起吃吧"])
        secs = lg.docx_sections(lg.docx_paragraphs(dx))
        expect("Word 终稿: 按整段标题分成韩、中两节，韩语节不是只有标题", [s["lang"] for s in secs] == ["ko", "zh"] and secs[0]["paragraphs"] > 5 and secs[0]["title"] == "테스트",
               str([(s["lang"], s["paragraphs"]) for s in secs]))
        lrecs = lg.docx_records(dx, "测试系列")
        expect("Word 终稿: 中文版记成韩语原曲的语言版，BPM 读得到", lrecs[1]["variant_of"] == lrecs[0]["id"] and lrecs[0]["bpm"] == [84], str([(r["id"], r["variant_of"], r["bpm"]) for r in lrecs]))

        # --- batch 2: the divergence-layer files themselves
        import yaml  # noqa: PLC0415

        import creative_draw as cd  # noqa: PLC0415
        import new_project as npj  # noqa: PLC0415
        from char_budget import find_artists, load_blocklist, load_masks  # noqa: PLC0415

        creative = HERE.parent / "references" / "creative"
        deck = cd.load_deck()
        s1, a = cd.draw(deck, 2, seed=1234)
        s2, b = cd.draw(deck, 2, seed=1234)
        _, c = cd.draw(deck, 1, seed=1234, exclude={a[0]["id"]})
        expect("策略卡: 牌库至少 40 张，同一种子抽到同样的卡，跳过的卡不会再抽到",
               len(deck) >= 40 and [x["id"] for x in a] == [x["id"] for x in b] and c and c[0]["id"] != a[0]["id"], f"{len(deck)} 张")
        axes = {"律动与拍号", "流派与融合", "签名声音", "曲式手法", "人声概念", "制作年代与空间", "歌词视角与核心意象", "hook 由什么承担"}
        expect("策略卡: 每张卡都写了改动的轴，而且是方案里的 8 轴之一", all(any(ax in x["axis"] for ax in axes) for x in deck),
               str([x["id"] for x in deck if not any(ax in x["axis"] for ax in axes)][:5]))
        expect("策略卡: 重抽（同一种子加 --exclude）翻到的是同一副洗好的牌的下一张", a[1]["id"] == c[0]["id"], f"{a[1]['id']} / {c[0]['id']}")
        f_ids = set(re.findall(r"^### (F\d{2})\b", (creative / "form-catalog.md").read_text(encoding="utf-8"), re.M))
        f_refs = set(re.findall(r"\bF\d{2}\b", (creative / "strategy-deck.md").read_text(encoding="utf-8")))
        expect("策略卡: 引用的曲式手法编号在 form-catalog.md 里都有", f_refs and f_refs <= f_ids, str(sorted(f_refs - f_ids)))
        from char_budget import check as card_check  # noqa: PLC0415
        vocal = re.findall(r"\| 人声句 \| `([^`]+)`（\d+ 词） \| `([^`]+)`（\d+ 词） \|", (creative / "vocal-archetypes.md").read_text(encoding="utf-8"))
        vlines = [s for pair in vocal for s in pair]
        tail = (" Folk pop at 90 BPM in D major with a light swing. Fingerpicked acoustic guitar and upright bass. Wistful and hopeful,"
                " rising in the last chorus. Intimate room with tape warmth.\n\n## Exclude\nautotune, choir\n\n## Lyrics\n[Verse 1 - quiet]\n我走了\n"
                "[Chorus - open]\n回来吧\n[Outro - fade]\n[End]\n")
        v_bad = [s[:30] for s in vlines if len(s.rstrip(".").split()) > 19
                 or [i for i in card_check(f"## Settings\n- Variety: Off\n\n## Title\nT\n\n## Style\n{s}{tail}") if i["field"] == "style"]]
        expect("人声原型: 18 句人声句都不超过 19 个词，放进卡里预检没有 Style 警告", len(vlines) == 18 and not v_bad, f"{len(vlines)} 句；{v_bad[:2]}")
        base = yaml.safe_load((creative / "baselines.yaml").read_text(encoding="utf-8"))
        tpl_ids = {p.stem for p in (HERE.parent / "references" / "genre-templates").glob("*.yaml") if not p.stem.startswith("_")}
        bad_cues = [f"{k}:{s['name']}" for k, v in base.items() for s in v.get("section_cue_sets", []) for sec, cue in s["cues"] if len([x for x in cue.split(",") if x.strip()]) > 2]
        dip_ok = [k for k, v in base.items() if any(any(sec != "Bridge" and re.search(r"drops? out|drums out|alone|only|stops|silence|thinned|half|softer|sparse", cue) for sec, cue in s["cues"])
                                                    for s in v.get("section_cue_sets", [])[1:])]
        expect("基线: 10 个模板都有变化槽，都继承 harmony_hint、bpm_range、qc、master", set(base) == tpl_ids and all({"harmony_hint", "bpm_range", "qc", "master"} <= set(v["inherit"]) for v in base.values()),
               str(sorted(tpl_ids ^ set(base))))
        expect("基线: 段落提示每段不超过 2 个", not bad_cues, str(bad_cues[:3]))
        expect("基线: 每个模板至少一套带减法或回落、而且不放在桥段的段落提示", set(dip_ok) == tpl_ids, str(sorted(tpl_ids - set(dip_ok))))
        pool = yaml.safe_load((creative / "genre-pool.yaml").read_text(encoding="utf-8"))
        items = pool.get("genres", pool) if isinstance(pool, dict) else pool
        items = list(items.values()) if isinstance(items, dict) else items
        need = {"id", "name", "family", "groove", "bpm_range", "signature_instruments", "modifier_example", "status", "cultural_sensitivity"}
        expect("流派池: 20–30 个，字段齐全，全部 status: assumption", 20 <= len(items) <= 30 and all(need <= set(g) and g["status"] == "assumption" for g in items),
               f"{len(items)} 个；缺字段 {[g.get('id') for g in items if not need <= set(g)][:3]}")
        clusters = {}
        for lang in ("zh", "ko", "en"):
            rows = [l for l in (creative / f"cliche-{lang}.txt").read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
            clusters[lang] = sum(1 for l in rows if "\t" in l and l.split("\t", 1)[1].strip())
        expect("反陈词表: 中文至少 25 簇，韩语、英语各至少 20 簇，格式是“簇名<TAB>词|词”", clusters["zh"] >= 25 and clusters["ko"] >= 20 and clusters["en"] >= 20, str(clusters))
        entries, masks = load_blocklist(), load_masks()
        named = {}
        for p in sorted(creative.rglob("*")):
            if p.is_file() and p.suffix in (".md", ".yaml", ".txt") and p.name != "NOTICE.md":
                errs, _warn = find_artists(p.read_text(encoding="utf-8"), entries, masks)
                if errs:
                    named[p.name] = errs[:3]
        expect("发散层资料里没有黑名单上的艺人名", not named, str(named))
        tmp_sw = tmp / "switches-on.yaml"
        tmp_sw.write_text("divergence: on\ntiers: on\n", encoding="utf-8")
        tmp_off = tmp / "switches-off.yaml"
        tmp_off.write_text("divergence: off\ntiers: on\n", encoding="utf-8")
        real = cs.SWITCHES
        try:
            cs.SWITCHES = tmp_sw
            p_on = npj.create_project("creative-on", None, "B", tmp / "np")
            cs.SWITCHES = tmp_off
            p_off = npj.create_project("creative-off", None, "B", tmp / "np")
        finally:
            cs.SWITCHES = real
        bc = (p_on / "02_brief" / "brief-creative.md")
        expect("新建项目: 开关打开时多一份 brief-creative.md（填好歌名），关的时候没有", bc.exists() and "creative-on" in bc.read_text(encoding="utf-8")
               and not (p_off / "02_brief" / "brief-creative.md").exists(), "")

        # --- audio fingerprint on a synthetic click track (numpy, no librosa)
        try:
            import numpy as np  # noqa: PLC0415

            from common import write_wav  # noqa: PLC0415

            sr = 44100
            t = np.arange(int(sr * 20)) / sr
            y = 0.2 * np.sin(2 * np.pi * 220 * t)
            beat = (np.arange(len(t)) % int(sr * 0.5)) < int(sr * 0.02)  # 120 BPM clicks
            y = y + 0.6 * beat * np.sin(2 * np.pi * 2000 * t)
            wav = tmp / "click.wav"
            write_wav(wav, np.stack([y, y], axis=1).astype(np.float32), sr)
            fp = lg.fingerprint_file(wav)
            bpm = fp["bpm_est"]
            expect("指纹: 合成的 120 BPM 节拍测得出（半速、倍速也算）", any(abs(bpm - b) <= 4 for b in (60, 120, 240)) and len(fp["chroma_mean"]) == 12 and fp["centroid_hz"],
                   f"BPM {bpm}，质心 {fp['centroid_hz']}")
        except Exception as e:  # noqa: BLE001
            expect("指纹: 合成音频能算出来", False, str(e))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    width = max(len(n) for _, n, _ in results)
    for ok, n, d in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {n:<{width}}  {d}")
    failed = [n for ok, n, _ in results if not ok]
    print(f"\n发散层自测: {len(results) - len(failed)}/{len(results)} 通过" + (f"；失败: {failed}" if failed else ""))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
