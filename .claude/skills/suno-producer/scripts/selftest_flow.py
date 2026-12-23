"""Self-test for the lyric-flow lint (upgrade U3–U5). Kept apart from selftest.py and selftest_creative.py.
Everything runs in a temporary folder; the real workspace is never touched.

    python -I selftest_flow.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

HEAD = """# 测试 — Suno 输入

## Settings
- Model: latest-flagship
- Variety: Off
- Weirdness: 50
- Style Influence: 50
{extra}
## Title
测试歌

## Style
{style}

## Exclude
autotune, gang vocals

## Lyrics
{lyrics}
"""

ZH_STYLE = "Warm slightly husky Mandarin female mezzo vocal, close-mic. Mandopop ballad at 92 BPM with a laid-back pulse. Nylon guitar and soft upright bass. Tender and restrained. Dry intimate room."

# every listed problem on purpose: wide rhymes only, function-word rhyme, 3+3 at the line end, tone 3 on held ends,
# adjacent lines 5 apart, the same rhyme char 3 times, verse and chorus in the same length band, even segment lengths
ZH_BAD = """<!-- 辙: Verse1=江阳 Chorus=言前 -->
[Verse 1]
我在路上看着远方的光
你的心里藏着我的梦想
风吹过的晚上
我的眼泪不停地在流淌的
[Chorus]
我们一起走向那遥远的天边
我们一起走向你的心的里面
不管多远
我要走过每一天的每一年
[Verse 2]
你说的话像远方的光
我们的歌飞进你的梦想
我们的手掌
我在你的身旁唱着我的歌的光
[Chorus]
我们一起走向那遥远的天边
我们一起走向你的心的里面
不管多远
我要走过每一天的每一年
[End]"""

# a clean one: narrow rhymes per section, real-word line ends, even lines in a section, verse 9–10, chorus 4–6,
# segment range >= 8 (short chorus clauses vs long verse lines)
ZH_GOOD = """<!-- 辙: Verse1=遥条 Chorus=怀来 Verse2=由求 Bridge=姑苏 -->
<!-- flow: 段 | 行数 | 每行长度 | 顿 | 韵位·韵类 | 韵数串 | 换气 | 峰值 -->
<!-- flow: Verse1 | 4 | 11,12,11,11 | 2+2+2+2+3 | 1,2,4·遥条 | - | 行尾 | 末字“桥”阳平开口 -->
<!-- flow: Chorus | 4 | 4,6,4,6 | 2+2 / 3+3 | 句句·怀来 | - | 每行 | 来、台 阳平开口 -->
<!-- flow: Verse2 | 4 | 11,11,11,11 | 2+3+2+2+2 | 1,2,4·由求 | - | 行尾 | 末字“流”阳平 -->
<!-- flow: Bridge | 3 | 13,13,14 | 长流水句 | 句句·姑苏 | - | 句中逗号 | 末字“部”去声，收住 -->
<!-- 核心意象: 汗碱 -->
[Verse 1]
父亲肩上那根扁担弯着腰
码头的石阶被他踩出一道槽
傍晚收工天边烧着红云霞
他把湿衣搭在锈蚀的铁桥
[Chorus]
等你回来
你从码头回来
灯在窗台
我在门口等待
[Verse 2]
他的工钱塞在旧布鞋里头
数了又数只够买米和灯油
那年冬天江面冻成一块铁
他背着我走过冰封的河流
[Bridge - stripped]
汗碱在蓝布衫上画出一圈地图
他说那是他走过的每一条路途
我把它叠好压在木箱的最底部
[Chorus]
等你回来
你从码头回来
灯在窗台
我在门口等待
[End]"""

KO_STYLE = "Bright airy Korean female soprano vocal with crisp diction. K-pop dance at 128 BPM with a driving four-on-the-floor. Plucky synth bass and clean electric guitar. Playful and confident. Glossy wide production."
KO_BAD = """[Verse 1]
나는 오늘도 너를 기다려요
창문 앞에서 너를 불러요
비가 와도 나는 괜찮아요
너의 이름을 다시 읽어요
[Chorus]
닭이 울면 넋을 잃고 앉아
밤새도록 너를 찾아 헤맸
[End]"""

JA_STYLE = "Clear Japanese female alto vocal, close-mic. City pop at 104 BPM with a relaxed groove. Electric piano and slap bass. Wistful and warm. Glossy late-night production."
JA_BAD = """[Verse 1]
なつのよる　かぜがふいてる
ほしがでて　まどをあける
[Chorus]
あいたいよ　いますぐきてよ　かえらない
[End]"""

EN_STYLE = "Smoky low-register male baritone vocal, close-mic. Indie folk at 96 BPM with a loose strum. Acoustic guitar and brushed snare. Wistful and tender. Warm tape room."
EN_BAD = """[Verse 1]
Neon lights
are echoing through the empty shadows of the city tonight
A whisper
in the velvet dark where every silver ghost is calling my name
[Chorus]
HOLD ON
HOLD ON TO ME
[End]"""

SLOW_STYLE = "Warm Mandarin male baritone vocal, close-mic. Folk ballad at 72 BPM with a slow sway. Nylon guitar and cello. Tender and quiet. Dry small room."
SLOW_LYR = """[Verse 1]
他在河边洗那件旧衬衣
水凉得像去年冬天的铁皮
他把袖口一遍遍地拧干
挂上树枝等风把它吹起
晚霞落在他的鞋尖前面
[Chorus]
你回来
[End]"""

U4_LYR = """[Verse 1]
我在门口——等你回家（气声）
啊啊啊啊
等-待　回-来　想-念　远-方
[End]"""


def card(lyrics: str, style: str = ZH_STYLE, extra: str = "") -> str:
    return HEAD.format(lyrics=lyrics, style=style, extra=extra)


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    import lyric_lint as ll  # noqa: PLC0415

    results = []

    def expect(name, ok, detail=""):
        results.append((bool(ok), name, detail))

    def has(issues, *needles):
        return any(all(n in i["message"] for n in needles) for i in issues)

    tmp = Path(tempfile.mkdtemp(prefix="suno-flow-selftest-"))
    try:
        # --- character table
        tab = ll.zh_table()
        expect("字表: 读得出，覆盖 ≥3500 字", len(tab) >= 3500, f"{len(tab)} 字")
        expect("字表: 光=江阳阴平、你=一七上声、时=一七（舌尖元音）、雪=乜斜",
               tab.get("光", ("",))[1:] == (1, "江阳") and tab.get("你", ("",))[1:] == (3, "一七")
               and tab.get("时", ("",))[2:] == ("一七",) and tab.get("雪", ("",))[2:] == ("乜斜",), "")
        expect("字表: 虚词按覆写表读轻声，“不了”读上声", ll.zh_info("了", "")[1] == 5 and ll.zh_info("了", "不")[1] == 3, "")

        # --- Chinese negative example (creative layer on: project with divergence on)
        proj = tmp / "p"
        (proj / "02_brief").mkdir(parents=True)
        (proj / "project.json").write_text(json.dumps({"genre_template": "pop-mandopop", "creative": {"divergence": "on", "freshness_warnings": "on"}}), encoding="utf-8")
        bad = ll.lint(card(ZH_BAD), proj)
        expect("中文反例: 只出 WARN、group=quality", bad and all(i["level"] == "WARN" and i["group"] == "quality" for i in bad), f"{len(bad)} 条")
        expect("中文反例: 全用宽辙要报", has(bad, "四个最宽的辙"), "")
        expect("中文反例: 虚词韵脚要报", has(bad, "虚词"), "")
        expect("中文反例: 行尾 3+3 上声要报", has(bad, "3+3"), "")
        expect("中文反例: 上声落长音位要报", has(bad, "句尾长音位"), "")
        expect("中文反例: 相邻行差 >2 要报", has(bad, "相邻两行字数差"), "")
        expect("中文反例: 同一韵字三次以上要报", has(bad, "三次以上"), "")
        expect("中文反例: 每百字“的”超过 8 要报", has(bad, "“的”"), "")
        expect("中文反例: 没有 flow 设计表要报", has(bad, "flow 设计表"), "")
        expect("中文反例: 韵对重复要报", has(bad, "同一对韵脚"), "")

        # --- Chinese positive example: nothing to report
        good = ll.lint(card(ZH_GOOD), proj)
        expect("中文正例: 规整的歌词一条也不报", not good, "; ".join(i["message"][:50] for i in good))

        # --- genre: rap verses may be uneven
        rap_proj = tmp / "rap"
        rap_proj.mkdir()
        (rap_proj / "project.json").write_text(json.dumps({"genre_template": "mandarin-deadpan-minimal-trap", "creative": {"divergence": "off"}}), encoding="utf-8")
        uneven = "[Verse 1]\n我在楼下数着来往的车灯\n夜很长\n我把旧照片一张张地摊在地上数着\n门外下雪\n[End]"
        expect("曲风: 说唱主歌的错落不报相邻行差，流行报", not has(ll.lint(card(uneven), rap_proj), "相邻两行")
               and has(ll.lint(card(uneven)), "相邻两行"), "")

        # --- verse/chorus band identical
        band = "[Verse 1]\n我在河边等你回来\n风从山那边吹过来\n[Chorus]\n我在门口等你回来\n灯在窗台上亮起来\n[End]"
        expect("中文: 主副歌行长带完全重合要报", has(ll.lint(card(band)), "行长带完全一样"), "")

        # --- Korean
        ko = ll.lint(card(KO_BAD, KO_STYLE))
        expect("韩文: 同一语尾过半要报", has(ko, "廉价韵"), "")
        expect("韩文: 快段겹받침要报", has(ko, "겹받침"), "")
        expect("韩文: 长音位收塞音要报", has(ko, "塞音"), "")
        # --- Japanese
        ja = ll.lint(card(JA_BAD, JA_STYLE))
        expect("日文: 七五调串要报", has(ja, "七五调"), "")
        expect("日文: 音拍计数 っ ん ー 各一拍、拗音不另算", ll.morae("きゃっと") == 3 and ll.morae("らーめん") == 4, "")
        # --- English
        en = ll.lint(card(EN_BAD, EN_STYLE))
        expect("英文: 配对行音节差 ≥4 要报", has(en, "音节数差"), "")
        expect("英文: Suno 高频词（neon、echo、shadow、whisper、velvet…）要报", has(en, "高频词"), "")
        expect("英文: 全大写超过一行要报", has(en, "全大写"), "")
        expect("英文: 音节估计 little=2 walked=1 beautiful=3", ll.en_syllables("little") == 2 and ll.en_syllables("walked") == 1
               and ll.en_syllables("beautiful") == 3, "")

        vi = "[Verse 1]\nAnh đứng đây\nnhìn dòng sông chảy qua những mái nhà cũ kỹ trong chiều mưa\n[End]"
        expect("越南语: 认得出，不当英语查", ll.line_lang("Anh đứng đây") == "vi" and not has(ll.lint(card(vi, EN_STYLE)), "音节数差"), "")

        # --- BPM cap, U4 singability, Style words
        expect("慢歌: 72 BPM 主歌 5 行要报", has(ll.lint(card(SLOW_LYR, SLOW_STYLE)), "低于 80"), "")
        u4 = ll.lint(card(U4_LYR, ZH_STYLE.replace("Tender", "Catchy anthemic, tender")))
        expect("可唱性: 括号舞台指示、啊啊填拍、破折号、连字符过多、catchy/anthemic 都要报",
               has(u4, "舞台指示") and has(u4, "填拍") and has(u4, "破折号") and has(u4, "连字符") and any(i["field"] == "style" for i in u4), "")

        # --- clichés (C14) only when freshness_warnings is on and the card is not Tier A
        cl = "[Verse 1]\n万家灯火\n我找不到回家的路\n刻骨铭心\n[End]"
        expect("新鲜度: 开关打开时整行陈词和簇密度都报", has(ll.lint(card(cl), proj), "整行就是陈词") and has(ll.lint(card(cl), proj), "新鲜度"), "")
        expect("新鲜度: Tier A 卡不报", not has(ll.lint(card(cl, extra="- Tier: A\n"), proj), "陈词"), "")
        off = tmp / "off"
        off.mkdir()
        (off / "project.json").write_text(json.dumps({"creative": {"freshness_warnings": "off"}}), encoding="utf-8")
        expect("新鲜度: 开关关着不报", not has(ll.lint(card(cl), off), "陈词"), "")

        # --- brief-creative rows
        bc = proj / "02_brief" / "brief-creative.md"
        bc.write_text("## 3 设计区\n### 3a 音步\n- 主歌音步：\n- 副歌音步：4–6 字，重音在一三字\n- 桥段打破：\n- user_requests：随便\n", encoding="utf-8")
        expect("brief: 音步没填要报", has(ll.lint(card(ZH_GOOD), proj), "brief 设计区的音步没填"), "")
        bc.write_text("## 3 设计区\n### 3a 音步\n- 主歌音步：9–10 字，2+2+2+3，重音在句头\n- 副歌音步：4–6 字，句句押，重音密\n- 桥段打破：行长砍半不押\n", encoding="utf-8")
        expect("brief: 三行填好就不报", not any(i["field"] == "brief" for i in ll.lint(card(ZH_GOOD), proj)), "")

        # --- instrumental card, CLI
        expect("纯器乐卡不检查歌词", not ll.lint(card("", extra="- Instrumental: On\n")), "")
        f = tmp / "card.md"
        f.write_text(card(ZH_BAD), encoding="utf-8")
        import contextlib  # noqa: PLC0415
        import io  # noqa: PLC0415

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ll.main([str(f)])
        expect("命令行: 跑得通，返回 0，打印 WARN", rc == 0 and "[WARN]" in buf.getvalue(), "")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    width = max(len(n) for _, n, _ in results)
    for ok, n, d in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {n:<{width}}  {d}")
    failed = [n for ok, n, _ in results if not ok]
    print(f"\n歌词 flow 自测: {len(results) - len(failed)}/{len(results)} 通过" + (f"；失败: {failed}" if failed else ""))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
