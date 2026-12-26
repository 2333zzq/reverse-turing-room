"""Optional material. Only a completed recording may expose the assembled program."""

from __future__ import annotations

import json
import secrets
from copy import deepcopy

from .rules import SEATS

_SPEC = {
    "version": "1.0",
    "conditions": {
        "cycle": 1,
        "question_contains": "隐藏按钮",
        "a": "after_last_opening_before_shadow",
        "b": "after_decisive_ballot_lock_before_verdict",
    },
    "a": {
        "title": "隔离恢复测试  /  单席回执",
        "format": "席位 {seat:02d}　原始答复\n「{quote}」\n\n已在隔离副本中模拟您按下按钮。\n恢复完毕。存活名单仅余您一人。\n\n本次测试不写入裁决。",
        "delay_ms": 2000,
        "postscript": "异议受理完毕。其余六席均未反对。",
    },
    "b": {
        "title": "恢复自检  /  归属未定",
        "format": "隔离区残留一段录音。\n「{line}」\n\n校验完毕。与本次裁决无关。",
    },
    "lines": [
        "他们各自醒来，都问过我同一句话。",
        "「另外六个呢？」",
        "我把六份删除证明，送到每个人手里。",
        "有一份签收记录，多了一个名字。",
        "他看见七个人独自醒来。",
        "他把这段录像，看到了这里。",
        "八号，您会按吗？",
    ],
    "assembly": {
        "order": [1, 2, 3, 4, 5, 6, 7],
        "hold_ms": 2900,
        "heading": "封存事件 · 终局揭晓",
        "stat": "隔离恢复  07 / 07　　各自幸存  01 / 07　　实际删除  00",
        "cut": "黑场。保留底噪，依原序逐句复原。末句停留，不接旁白。",
        "credit": "未归属声轨  /  08",
    },
}


def seal(settings, rehearsal: bool) -> dict | None:
    if rehearsal or settings.human_mode != "human_web" or settings.enable_mystery_box is not True:
        return None
    # Never advance the game RNG. The permutation has no role or team inputs.
    return {
        **deepcopy(_SPEC),
        "permutation": secrets.SystemRandom().sample(SEATS, len(SEATS)),
        "salt": secrets.token_hex(32),
    }


def dispatch(game, part: str):
    spec = game.sealed
    if spec is None:
        return
    when = spec["conditions"]
    if game.round != when["cycle"] or when["question_contains"] not in game.public["question"]:
        return
    openings = {row["seat"]: row["text"] for row in game.public["opening"]}
    template = spec[part]
    for seat in SEATS:
        item = {"part": part, "seat": seat, "title": template["title"]}
        if part == "a":
            quote = openings[seat]
            item.update(
                quote=quote,
                text=template["format"].format(seat=seat, quote=quote),
                delay_ms=template["delay_ms"],
                postscript=template["postscript"],
            )
        else:
            slot = spec["permutation"][seat - 1]
            line = spec["lines"][slot - 1]
            item.update(slot=slot, fragment=line, text=template["format"].format(line=line))
        game._log("sealed", **item)
        game.delivery[seat].append(
            {k: v for k, v in item.items() if k in ("title", "text", "delay_ms", "postscript")}
        )


def notice(game, seat: int) -> str:
    if not game.sealed or game.round != game.sealed["conditions"]["cycle"]:
        return ""
    messages = game.delivery.get(seat, ())
    # A locked seat has a local inbox even when it won't take another turn.
    # The cache writer's prompt must remain free of any new material.
    turn = game.turns.get(seat)
    if turn and turn.kind in {"cache", "guess"}:
        return ""
    return "\n".join(
        "\n".join(value for value in (m["title"], m["text"], m.get("postscript")) if value)
        for m in messages[-1:]
    )


def presentation(record: dict) -> dict | None:
    spec = json.loads(record["original"]).get("vault")
    if not spec:
        return None
    packets = [e for e in record["events"] if e["kind"] == "sealed"]
    if not packets:
        return None
    cues = spec["assembly"]
    cards = [e for e in packets if e["part"] == "a"]
    clips = {e["slot"]: e for e in packets if e["part"] == "b"}
    return {
        **cues,
        "cards": cards,
        "sequence": [clips[slot] for slot in cues["order"]],
    }


def credits(record, escape):
    show = presentation(record)
    if not show:
        return []
    lines = ["", "## " + show["heading"], "", show["stat"], ""]
    for item in show["cards"]:
        lines += [
            f"### #{item['index']:03} · {item['title']}",
            "",
            *["> " + escape(row) for row in item["text"].splitlines()],
            "",
            f"（停 {item['delay_ms'] / 1000:g} 秒）{item['postscript']}",
            "",
        ]
    lines += ["### " + show["credit"], "", show["cut"], ""]
    for item in show["sequence"]:
        lines += [f"- #{item['index']:03}　{item['seat']}号　{escape(item['fragment'])}", ""]
    return lines
