"""Draw oblique-strategy cards for the divergence layer (creativity upgrade, plan C18). Standard library only.

    sp.py draw [--n 1] [--seed S] [--exclude K05,K12] [--axis 曲式手法] [--json]

The deck is references/creative/strategy-deck.md: every table row that starts with `| Knn |`. The script, not the
model, picks the card, so the "new idea" does not drift to the most comfortable option. Every draw prints its seed;
write it into brief-creative.md so the draw can be repeated. A card that conflicts with what the user asked for
(genre, language, vocal, title, hook) is redrawn with `--exclude <id>` and the same seed, and the conflict is noted.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import secrets
import sys
from pathlib import Path

DECK = Path(__file__).resolve().parents[1] / "references" / "creative" / "strategy-deck.md"
ROW = re.compile(r"^\|\s*(K\d{2,3})\s*\|(.*)\|\s*$")


def load_deck(path: Path = DECK) -> list[dict]:
    cards = []
    if not path.exists():
        return cards
    for line in path.read_text(encoding="utf-8").splitlines():
        m = ROW.match(line.strip())
        if not m:
            continue
        cols = [c.strip() for c in m.group(2).split("|")]
        cards.append({"id": m.group(1), "card": cols[0] if cols else "", "axis": cols[1] if len(cols) > 1 else "",
                      "suno": cols[2] if len(cols) > 2 else "", "conflict": cols[3] if len(cols) > 3 else ""})
    return cards


def draw(cards: list[dict], n: int = 1, seed: int | None = None, exclude: set[str] | None = None, axis: str | None = None) -> tuple[int, list[dict]]:
    """Shuffle the whole deck with the seed, then deal from the top, skipping excluded cards. A redraw with the same
    seed and --exclude therefore turns up the next card of the same shuffle (strategy-deck.md rule 5)."""
    seed = int(seed) if seed is not None else secrets.randbelow(10**6)
    order = list(cards)
    random.Random(seed).shuffle(order)
    pool = [c for c in order if c["id"] not in (exclude or set()) and (not axis or axis in c["axis"])]
    return seed, pool[:max(0, n)]


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="sp.py draw", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=1, help="抽几张（默认 1）")
    ap.add_argument("--seed", type=int, help="随机种子；不给就随机生成一个并打印出来")
    ap.add_argument("--exclude", default="", help="跳过的卡，例如 K05,K12（重抽时用）")
    ap.add_argument("--axis", help="只从改动这一轴的卡里抽，例如 曲式手法")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        from creative_switches import enabled  # noqa: PLC0415

        if not enabled("strategy_cards"):
            print("（发散层或 strategy_cards 开关是 off：照样可以抽，但写卡流程不会用到）", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass
    cards = load_deck()
    if not cards:
        print(f"找不到牌：{DECK}")
        return 2
    exclude = {x.strip().upper() for x in args.exclude.split(",") if x.strip()}
    seed, got = draw(cards, args.n, args.seed, exclude, args.axis)
    if args.json:
        print(json.dumps({"seed": seed, "exclude": sorted(exclude), "cards": got}, ensure_ascii=False, indent=1))
        return 0
    print(f"种子 {seed}" + (f"（跳过 {', '.join(sorted(exclude))}）" if exclude else "") + f"，牌库 {len(cards)} 张：")
    for c in got:
        print(f"- {c['id']}｜{c['card']}｜改动：{c['axis']}｜Suno 上：{c['suno']}" + (f"｜注意：{c['conflict']}" if c["conflict"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
