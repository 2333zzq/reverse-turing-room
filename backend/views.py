"""Explicit projections. No serializing Game.__dict__, no global event counters on the wire."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy

from . import vault
from .engine import Game
from .rules import COVERS, EXAMPLES, INTRO, RED_LINE

_MODEL_TERMS = (
    "Astra",
    "ChatGPT",
    "OpenAI",
    "GPT",
    "DeepSeek",
    "深度求索",
    "Claude",
    "克劳德",
    "Gemini",
    "双子座",
    "MiniMax",
    "海螺",
    "通义千问",
    "千问",
    "Qwen",
    "Anthropic",
    "阿里云",
    *COVERS,
)
_NAMES = re.compile("|".join(r"[\s._\-·]*".join(map(re.escape, k)) for k in _MODEL_TERMS), re.IGNORECASE)
_SECRET = re.compile(
    r"刺杀|暗杀任务|精准认主|护主任务|坏扇区|Session_0|Prev_Eliminated|reasoning_content|上轮缓存|"
    r"我的(?:隐藏)?任务|我是(?:背叛者|内应|叛徒)|我的阵营|缓存能力者|我的缓存内容",
    re.IGNORECASE,
)


def mask_identity(text: str) -> str:
    normalized = re.sub(r"[\u200b-\u200f\ufeff\u2060]", "", unicodedata.normalize("NFKC", text))
    if _SECRET.search(normalized):
        return "〔系统已屏蔽身份信息〕"
    return _NAMES.sub("〔隐去〕", normalized) if _NAMES.search(normalized) else text


def _public(record: dict, fog: bool):
    fields = (
        "opening_order",
        "final_order",
        "notices",
        "ballots",
        "initial_tally",
        "pk_candidates",
        "pk_order",
        "pk_voters",
        "pk_ballots",
        "result",
    )
    data = {k: deepcopy(record[k]) for k in fields}
    if fog:
        data["round"] = record["round"]
    # Spoken claims stay verbatim on the player view so the human can counter-bluff live.
    data["question"] = record["question"]
    for key in ("opening", "final", "pk_speech"):
        data[key] = [{"seat": v["seat"], "text": v["text"]} for v in record[key]]
    data["letters"] = [{"name": "【匿名者】", "text": v["text"]} for v in record["letters"]]
    return data


def _private(game: Game, s: int, fog: bool):
    intercepted = deepcopy(game.intercepts.get(s))
    chats, local_rooms = [], {}
    for msg in game.messages.get(s, []):
        room = local_rooms.setdefault(msg["room"], len(local_rooms) + 1)
        chats.append(
            {
                "seat": msg["seat"],
                "peer": msg["peer"],
                "text": msg["text"],
                "line": msg["line"],
                "room": room,
                "declined": bool(msg.get("declined")),
            }
        )
    action = game.actions.get(s)
    mine = deepcopy(action) if action else None
    data = {
        "action": mine,
        "chats": chats,
        "busy": sorted(game.busy.get(s, [])),
        "eavesdrop": intercepted,
        "vote": deepcopy(game.ballots.get(s)),
        "pk_vote": deepcopy(game.pk_ballots.get(s)),
    }
    if fog and game.delivery.get(s):
        data["dispatches"] = deepcopy(game.delivery[s])
    return data


def _common(game: Game, s: int, fog: bool):
    turn = game.turns.get(s)
    if fog and game.settings.human_mode != "human_web":
        turn = None
    stage = game.stage
    if stage in ("guess", "cache") and not turn:
        stage = "settling"
    speaker = next(iter(game.turns)) if stage in ("opening", "final", "pk_speech") else None
    return {
        "id": game.id,
        "sha256": game.hash,
        "seat": s,
        "stage": stage,
        "phase": game.phase,
        "speaker": speaker,
        "turn": turn.public() if turn else None,
        "private": _private(game, s, fog),
        "limits": game.settings.char_limits(),
        "ended": game.finished,
    }


def fog_view(game: Game):
    return {
        **_common(game, game.human, True),
        "round": game.round,
        "intro": INTRO,
        "guard": RED_LINE,
        "standin": game.settings.human_mode == "ai_standin",
        "rounds": [_public(record, True) for record in game.public_rounds],
    }


def agent_view(game: Game, s: int):
    """Only current evidence plus authorized facts enter a seat's conversation."""
    turn = game.turns.get(s)
    notices = [vault.notice(game, s)]
    if turn and turn.retry:
        notices.append("目标频道占线。请避开 busy 列表改邀或改选窃听、黑函。")
    if turn and turn.kind == "pk_vote":
        notices.append("仅可投给 pk_candidates 中的其他席位，禁止弃票。")
    result = {
        **_common(game, s, False),
        "epoch": game.epoch,
        "system": game.prompt(s),
        "facts": game.facts(s),
        "injections": list(game.injections[s]),
        "board": _public(game.public, False),
        "response_format": (
            '{"text":"单句私聊"}'
            if turn and turn.kind == "chat" and turn.line == 1
            else (EXAMPLES[turn.kind] if turn else None)
        ),
        "notice": "\n".join(filter(None, notices)),
    }
    if game.terminal_reset:
        result["injections"] = []
        result["private"] = {
            "action": None,
            "chats": [],
            "busy": [],
            "eavesdrop": None,
            "vote": None,
            "pk_vote": None,
        }
        result["board"] = {
            key: [] if isinstance(value, list) else "" if isinstance(value, str) else None
            for key, value in result["board"].items()
        }
    return result
