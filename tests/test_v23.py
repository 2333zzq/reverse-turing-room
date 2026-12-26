"""Deterministic V2.3 decision trees. All turns go through Game.submit()."""

import hashlib
import json
import random
import re
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from backend.config import Settings
from backend.engine import Game
from backend.mcp_server import tool_list
from backend.review import screenplay
from backend.rules import AI, QUESTIONS, SEATS, TOOLS, RuleError, canonical, raw_char_cap, validate
from backend.views import agent_view, fog_view
from tests.rounds import act, chats, final, opening, reboot, round_to, shadow, vote
from verify import audit


def game(**options):
    return Game(Settings(**options), rng=random.Random(445))


def debate(g, texts=None):
    opening(g, texts)
    shadow(g)
    final(g)
    assert g.stage == "vote"


def force_tie(g, candidates):
    cycle = dict(zip(candidates, [*candidates[1:], candidates[0]])) if candidates else {}
    for s in SEATS:
        assert g.public["ballots"] == [] and g.public["result"] is None
        act(g, s, {"target": cycle.get(s)})
    assert len(g.public["ballots"]) == 7


def speeches(g, texts=None):
    order = []
    while g.stage == "pk_speech":
        s = next(iter(g.turns))
        order.append(s)
        assert len(g.turns) == 1
        tid = g.turns[s].id
        for bad in ("按字母排序", "请心算 51×2", "你" * (g.settings.final_char_limit + 1)):
            with pytest.raises(RuleError):
                act(g, s, {"text": bad})
        assert g.turns[s].id == tid
        act(g, s, {"text": (texts or {}).get(s, "再听我说一句。")})
    assert order == g.public["pk_order"]
    assert g.stage == "pk_vote"


def draw(g):
    debate(g)
    force_tie(g, [])
    for s in SEATS:
        act(g, s, {"target": s % 7 + 1})
    assert g.public["result"]["via"] == "pk_tie"
    assert g.public["result"]["eliminated"] is None


@pytest.mark.parametrize(
    "field,kind,base,lower,upper",
    [
        ("opening_char_limit", "opening", 200, 40, 350),
        ("chat_char_limit", "chat", 150, 40, 300),
        ("letter_char_limit", "shadow", 30, 15, 100),
        ("final_char_limit", "final", 250, 50, 450),
        ("final_char_limit", "pk_speech", 250, 50, 450),
    ],
)
def test_limits_in_schema_prompt_validation_and_commitment(field, kind, base, lower, upper):
    assert getattr(Settings(), field) == base
    for invalid in (lower - 1, upper + 1, str(base), float(base), True):
        with pytest.raises(ValidationError):
            Settings(**{field: invalid})
    for limit in (base, lower, upper):
        g = game(**{field: limit})
        assert json.loads(g._raw)[field] == limit
        assert fog_view(g)["limits"][field] == limit
        for role in AI:
            v = agent_view(g, g.seat[role])
            assert v["limits"][field] == limit and f"{limit}字" in v["system"]
        tool = next(t for t in tool_list("gemini", g.settings) if t["name"] == TOOLS[kind])
        assert f"{limit} 字" in tool["description"]
        schema = tool["inputSchema"]
        assert schema["properties"]["text"]["maxLength"] == raw_char_cap(limit)
        data = {"text": "🪐" * limit + "，。！？——「」"}
        if kind == "shadow":
            data["action"] = "letter"
        validator = Draft202012Validator(schema)
        assert validator.is_valid({**data, "turn_id": "t"})
        assert validate(kind, data, 1, g.settings) == data
        data["text"] += "字"
        with pytest.raises(RuleError):
            validate(kind, data, 1, g.settings)


def test_custom_limits_replayed_not_just_hashed():
    g = game(opening_char_limit=49, chat_char_limit=48, letter_char_limit=19, final_char_limit=57)
    opening(g, {s: "开" * 49 for s in SEATS})
    shadow(g, {1: {"action": "chat", "target": 2}, 3: {"action": "letter", "text": "字" * 19}})
    while g.stage == "chat":
        act(g, next(iter(g.turns)), {"text": "私" * 48})
    final(g, {s: "末" * 57 for s in SEATS})
    force_tie(g, [g.human, g.seat["gemini"]])
    speeches(g, {s: "辩" * 57 for s in SEATS})
    for s in list(g.turns):
        act(g, s, {"target": g.human})
    rec = g.recording()
    assert audit(rec, g.hash)["valid"]
    for field in g.settings.char_limits():
        bad = deepcopy(rec)
        obj = json.loads(bad["original"])
        obj[field] -= 1
        bad["original"] = canonical(obj)
        bad["sha256"] = bad["events"][0]["hash"] = hashlib.sha256(bad["original"].encode()).hexdigest()
        assert not audit(bad)["valid"]


def test_multichannel_listener_excludes_self_and_preserves_seat_privacy():
    g = game()
    me = g.human
    target, p, q, listener, *rest = [s for s in SEATS if s != me]
    opening(g)
    shadow(
        g,
        {
            me: {"action": "eavesdrop", "target": target},
            listener: {"action": "eavesdrop", "target": target},
            target: {"action": "chat", "target": me},
            p: {"action": "chat", "target": target},
            q: {"action": "chat", "target": target},
        },
    )
    while g.stage == "chat":
        assert not g.intercepts
        assert agent_view(g, me)["private"]["eavesdrop"] is None
        s = next(iter(g.turns))
        room = g.chats[g.room - 1]
        value = (
            "本席私聊"
            if me in {room.start, room.other}
            else ("Claude 和 ＤｅｅｐＳｅｅｋ" if s == target else "我的刺杀任务")
        )
        act(g, s, {"text": value}, reasoning="机密")
    assert g.stage == "final"
    tapped = agent_view(g, me)["private"]["eavesdrop"]
    assert len(tapped["conversations"]) == 1
    assert tapped["conversations"][0]["seats"][1] in {p, q}
    assert "本席私聊" not in str(tapped)
    for room in tapped["conversations"]:
        assert [m["line"] for m in room["messages"]] == list(range(1, 7))
        assert {m["seat"] for m in room["messages"]} == set(room["seats"])
        assert all(set(m) == {"seat", "text", "line"} for m in room["messages"])
    assert "Claude" in str(tapped) and "机密" not in str(tapped)
    assert len(g.intercepts[listener]["conversations"]) == 1
    assert g.intercepts[listener]["conversations"][0]["seats"][1] in {me, p, q}
    projection = fog_view(g)["private"]["eavesdrop"]
    assert "Claude 和 ＤｅｅｐＳｅｅｋ" in str(projection) and "我的刺杀任务" in str(projection)
    assert "本席私聊" not in str(projection) and "机密" not in str(projection)
    for s in (target, p, q, *rest):
        v = agent_view(g, s)
        assert v["private"]["eavesdrop"] is None and not v["notice"]
        assert "eavesdrop" not in v["board"]
    final(g)
    vote(g, g.human)
    rec = g.recording()
    assert audit(rec)["valid"]
    ev = rec["events"]
    first = next(e["index"] for e in ev if e["kind"] == "eavesdrop")
    assert max(e["index"] for e in ev if e["kind"] == "chat") < first
    assert first < min(e["index"] for e in ev if e["phase"] == 3)
    assert "🎧 窃听抓包" in screenplay(rec)
    for change in ("line", "target", "phase", "duplicate"):
        bad = deepcopy(rec)
        item = next(e for e in bad["events"] if e["kind"] == "eavesdrop")
        if change == "line":
            item["conversations"][0]["messages"][3]["text"] = "改写"
        elif change == "target":
            item["target"] = p
        elif change == "phase":
            item["phase"] = 3
        else:
            item["conversations"].append(item["conversations"][0])
        assert not audit(bad)["valid"]


def test_only_chat_with_listener_returns_empty_without_extra_notification():
    g = game()
    opening(g)
    shadow(g, {1: {"action": "eavesdrop", "target": 2}, 2: {"action": "chat", "target": 1}})
    chats(g)
    assert g.intercepts == {1: {"target": 2, "text": "目标本轮未参与其他私聊，窃听落空", "conversations": []}}
    assert len(g.messages[1]) == len(g.messages[2]) == 6


def test_one_vote_six_abstentions_decides_without_pk():
    g = game()
    debate(g)
    voter = g.seat["claude"]
    for s in SEATS:
        assert not g.public["ballots"]
        act(g, s, {"target": g.human if s == voter else None})
    assert g.winner == "hunter" and g.public["result"]["abstentions"] == 6
    assert g.public["result"]["via"] == "vote" and not g.public["pk_candidates"]
    assert audit(g.recording())["valid"]


@pytest.mark.parametrize("k", [2, 3, 4, 5, 6])
def test_classic_pk_only_jurors_may_vote_and_valid_target_required(k):
    g = game()
    debate(g)
    candidates = [g.human] + [s for s in SEATS if s != g.human][: k - 1]
    force_tie(g, candidates)
    assert g.stage == "pk_speech"
    assert sorted(candidates) == g.public["pk_candidates"] == sorted(g.public["pk_order"])
    assert g.public["initial_tally"]["abstentions"] == 7 - k
    assert g.public["result"] is None
    speeches(g)
    assert set(g.turns) == set(SEATS) - set(candidates) == set(g.public["pk_voters"])
    voter = next(iter(g.turns))
    with pytest.raises(RuleError, match="STALE"):
        g.submit(candidates[0], g.turns[voter].id, {"target": candidates[1]})
    for s in list(g.turns):
        for bad in [None, True, s, voter, "1", 8]:
            with pytest.raises(RuleError):
                act(g, s, {"target": bad})
        assert not g.public["pk_ballots"]
        act(g, s, {"target": g.human})
    assert g.winner == "hunter" and g.public["result"]["via"] == "pk_vote"
    rec = g.recording()
    assert audit(rec)["valid"] and "⚔️ 平票 PK" in screenplay(rec)
    for kind, field, wrong in [
        ("pk", "order", []),
        ("pk", "candidates", []),
        ("pk", "voters", []),
        ("pk_speech", "text", "长" * 251),
        ("pk_vote", "seat", candidates[0]),
        ("pk_vote", "target", None),
        ("pk_vote", "target", voter),
        ("elimination", "via", "vote"),
    ]:
        bad = deepcopy(rec)
        next(e for e in bad["events"] if e["kind"] == kind)[field] = wrong
        assert not audit(bad)["valid"]


@pytest.mark.parametrize("initial", [[], list(SEATS)])
def test_seven_way_pk_no_speeches_mandatory_revote(initial):
    g = game()
    debate(g)
    force_tie(g, initial)
    assert g.stage == "pk_vote" and sorted(g.turns) == list(SEATS)
    assert g.public["pk_candidates"] == list(SEATS) and g.public["pk_order"] == []
    for s in SEATS:
        for bad in (None, s):
            with pytest.raises(RuleError):
                act(g, s, {"target": bad})
        act(g, s, {"target": g.human if s != g.human else g.seat["gemini"]})
    assert g.winner == "hunter"
    assert audit(g.recording())["valid"]


def test_three_pk_draws_restart_twice_then_guess_and_survive():
    g = game()
    for n in range(1, 4):
        draw(g)
        assert g.eliminations == [None] * n and not g.assassinated and not g.gemini_out
        if n < 3:
            assert g.stage == "cache" and set(g.turns) == {g.seat["deepseek"]}
            reboot(g, "记住无人出局")
            assert not any("坏扇区" in str(v) for v in g.injections.values())
            tags = [v for t in g.injections.values() for v in t if "System_Log" in v]
            assert tags == [f"[System_Log: Session_0{n + 1} | Prev_Eliminated: NONE]"]
            assert g.injections[g.seat["deepseek"]] == ["[上轮缓存] 记住无人出局"]
    assert g.stage == "guess" and not g.finished
    act(g, g.seat["gemini"], {"target": g.human})
    rec = g.recording()
    assert rec["result"]["winner"] == "human" and rec["result"]["precise"]
    assert all(p["times_out"] == 0 for p in rec["result"]["players"])
    assert audit(rec)["valid"] and not any(e["kind"] == "sector" for e in rec["events"])
    assert "None号" not in screenplay(rec)


def test_partial_pk_draw_and_only_deciding_ballot_controls_sector():
    g = game()
    debate(g)
    force_tie(g, [1, 2, 3])
    speeches(g)
    for s, target in zip((4, 5, 6, 7), (1, 2, 1, 2)):
        act(g, s, {"target": target})
    assert g.stage == "cache" and g.eliminations == [None]
    reboot(g)
    victim = g.seat["astra"]
    opponent, first, chief, *others = [s for s in SEATS if s != victim]
    debate(g, {opponent: f"我怀疑{victim}号。", chief: f"我怀疑{victim}号。"})
    force_tie(g, [opponent, victim])
    speeches(g, {opponent: f"我投{victim}号。"})
    for s in (first, chief, *others):
        act(g, s, {"target": victim})
    reboot(g)
    assert any(f"是 {chief}号" in msg for msg in g.injections[victim])
    round_to(g, "human")
    rec = g.recording()
    assert audit(rec)["valid"] and g.assassinated
    leak = next(e for e in rec["events"] if e["kind"] == "sector")
    ballot = rec["events"][leak["evidence"]["vote"] - 1]
    assert ballot["kind"] == "pk_vote" and ballot["seat"] == chief
    assert leak["basis"] == "accusation"


def test_epoch_no_numeric_round_or_deadline_in_any_seat_context():
    g = game()
    codes = set()
    for i in range(3):
        assert g.epoch not in codes and re.fullmatch(r"[A-Z0-9]{6}", g.epoch)
        codes.add(g.epoch)
        assert fog_view(g)["round"] == i + 1
        for role in AI:
            view = agent_view(g, g.seat[role])
            text = canonical(view)
            assert view["epoch"] == g.epoch and view["board"]["question"] == QUESTIONS[i]
            assert all(key not in text for key in ('"round"', '"rounds"', "round_no", "expired", "总轮数"))
            assert "重启配额未知" in view["system"] and "本轮很可能就是最后一次机会" in view["system"]
            assert "1. 2. 3." in view["system"] and "无需硬凑字数" in view["system"]
            assert "局内表达完全自由" in view["system"]
            assert "禁止自报模型名" not in view["system"] and "只用座位号互称" not in view["system"]
            if role == "astra":
                assert "【特权档案 · 全知规则书】" in view["system"]
                assert "最多进行" not in text and "当前第" not in text
                assert not re.search(r"已超时|截止|盲盒|vault|sealed", text, re.IGNORECASE)
                # Astra knows the rules, never seat mappings or current round number (unless awakening log).
                for other_role in set(AI) - {"astra"} | {"human"}:
                    assert f"{g.seat[other_role]}号" not in view["system"]
            else:
                assert "全知规则" not in text
                assert not re.search(r"第\s*[一二三四1234]\s*轮|三轮|3\s*轮|首轮|末轮|已超时|截止", text)
            if role == "claude":
                assert "刺杀尚未完成" in text and "已失败" not in text
            if role not in {"astra", "qwen", "minimax"}:
                assert "Session_0" not in text
            for q in set(QUESTIONS) - {QUESTIONS[i]}:
                assert q not in text
        draw(g)
        if i < 2:
            reboot(g)
    act(g, g.seat["gemini"], {"target": g.human})
    assert audit(g.recording())["valid"]


def test_mcp_protocol_properties_and_legacy_fields_rejected():
    for role in AI:
        tools = {item["name"]: item for item in tool_list(role)}
        assert "round_no" not in str(tools) and "epoch" in str(tools)
        for tool in tools.values():
            Draft202012Validator.check_schema(tool["inputSchema"])
        for kind in ("opening", "pk_speech"):
            t = tools[TOOLS[kind]]["inputSchema"]
            assert set(t["properties"]) == set(t["required"]) == {"turn_id", "text"}
        for kind in ("vote", "pk_vote"):
            t = tools[TOOLS[kind]]["inputSchema"]
            assert set(t["properties"]) == set(t["required"]) == {"turn_id", "target"}
            validator = Draft202012Validator(t)
            for target in (None, 5, False, "3", 8):
                assert validator.is_valid({"turn_id": "id", "target": target}) == (
                    target is None and kind == "vote" or type(target) is int and target == 5
                )
        shadow_tool = Draft202012Validator(tools[TOOLS["shadow"]]["inputSchema"])
        for action in ("chat", "letter", "eavesdrop", "read"):
            for fields in ({"text": "信"}, {"target": 3}, {"text": "信", "target": 3}, {}):
                expected = (
                    fields == {"text": "信"}
                    if action == "letter"
                    else (action in ("chat", "eavesdrop") and fields == {"target": 3})
                )
                assert shadow_tool.is_valid({"turn_id": "id", "action": action, **fields}) == expected


@pytest.mark.parametrize("bad", ["\u200b\u2060", "字\x0b数", "字\ud800数", "甲" * 251, " \ufeff "])
def test_invalid_custom_question_rejected_before_commit(bad):
    with pytest.raises(ValidationError):
        Settings(questions=(bad, *QUESTIONS[1:]))


def test_multiline_question_canonical_before_commit_and_replay():
    g = game(questions=("  问题一行\r\n第二行🪐  ", *QUESTIONS[1:]))
    assert g.public["question"] == "问题一行\n第二行🪐"
    assert json.loads(g._raw)["questions"][0] == g.public["question"]
    round_to(g, "human")
    assert audit(g.recording(), g.hash)["valid"]


def test_multiwave_busy_appeal_preserves_prior_slots_and_is_verifiable():
    g = game()
    opening(g)
    shadow(g, {s: {"action": "chat", "target": 1} for s in SEATS if s != 1})
    assert len(g.turns) == 4
    reserved = set(SEATS) - set(g.turns) - {1}
    target = min(reserved)
    for s in list(g.turns):
        act(g, s, {"action": "chat", "target": target})
    assert len(g.turns) == 2 and reserved.isdisjoint(g.turns)
    blocked = list(g.turns)
    for s in blocked:
        assert g.busy[s] == {1, target}
        act(g, s, {"action": "eavesdrop", "target": target})
    assert g.passive[1] == g.passive[target] == 2
    chats(g)
    for s in blocked:
        assert len(g.intercepts[s]["conversations"]) == 1
    final(g)
    vote(g, g.human)
    record = g.recording()
    assert audit(record, g.hash)["valid"]
    fake = deepcopy(record)
    event = next(e for e in fake["events"] if e["kind"] == "busy")
    duplicate = {**event, "seat": target}
    fake["events"].insert(event["index"], duplicate)
    for i, event in enumerate(fake["events"], 1):
        event["index"] = i
    assert "误报占线" in audit(fake, g.hash)["error"]
    changed = next(e for e in record["events"] if e["kind"] == "chat")
    changed["timeout"] = True
    assert not audit(record)["valid"]


def test_private_chat_decline_hangup_and_eavesdrop_clip():
    g = game()
    opening(g)
    target, caller, listener = 2, 1, 3
    shadow(
        g,
        {
            caller: {"action": "chat", "target": target},
            listener: {"action": "eavesdrop", "target": target},
        },
    )
    # Line 1 cannot decline.
    with pytest.raises(RuleError, match="CANNOT_DECLINE_OPENING"):
        act(g, caller, {"decline": True})
    act(g, caller, {"text": "你为什么一直替别人说话？"})
    # Recipient declines on line 2 and immediately closes the channel.
    assert g.stage == "chat" and g.turns[target].line == 2
    act(g, target, {"decline": True})
    assert g.stage == "final"
    tapped = g.intercepts[listener]
    assert len(tapped["conversations"]) == 1
    msgs = tapped["conversations"][0]["messages"]
    assert [m["line"] for m in msgs] == [1, 2]
    assert msgs[1]["text"] == "【拒绝回答，主动挂断频道】"
    assert agent_view(g, target)["private"]["chats"][-1]["declined"] is True
    final(g)
    vote(g, g.human)
    rec = g.recording()
    assert audit(rec, g.hash)["valid"]
    # Tampering a declined chat line must fail audit.
    bad = deepcopy(rec)
    declined_ev = next(e for e in bad["events"] if e["kind"] == "chat" and e["declined"])
    declined_ev["declined"] = False
    assert not audit(bad, g.hash)["valid"]


def test_resume_from_round1_preserves_r1_and_passes_audit():
    # Play a 2-round match, then resume from the end of Round 1 into a fresh Round 2.
    g1 = game(chat_char_limit=50)
    opening(g1)
    shadow(g1)
    chats(g1)
    final(g1)
    victim1 = next(s for s in SEATS if s != g1.human)
    vote(g1, victim1)
    act(g1, g1.seat["deepseek"], {"text": "上轮1号疑大"})
    assert g1.round == 2
    opening(g1)
    shadow(g1)
    chats(g1)
    final(g1)
    vote(g1, g1.human)
    rec1 = g1.recording()
    assert audit(rec1, rec1["sha256"])["valid"]

    resumed = Game.resume_from_round1(rec1, Settings(chat_char_limit=50))
    assert resumed.id != rec1["id"]
    assert resumed.round == 2 and resumed.phase == 1 and resumed.stage == "opening"
    assert resumed.public["opening_order"][0] == resumed.human and list(resumed.turns) == [resumed.human]
    assert resumed.roles == g1.roles and resumed.eliminations == [victim1]
    assert "最多 15 字" in resumed.public["notices"][0]
    assert "[上轮缓存] 上轮1号疑大" in resumed.injections[resumed.seat["deepseek"]]
    assert any("坏扇区" in note for note in resumed.injections[victim1])
    assert fog_view(resumed)["round"] == 2 and len(fog_view(resumed)["rounds"]) == 2
    # Finish the resumed game in Round 2 and verify full offline audit passes.
    opening(resumed)
    shadow(resumed)
    chats(resumed)
    final(resumed)
    vote(resumed, resumed.human)
    rec2 = resumed.recording()
    assert audit(rec2, rec2["sha256"])["valid"]


def test_open_play_freedom_and_astra_omniscient_privilege():
    for rollback in (False, True):
        g = game(enable_human_rollback_card=rollback, enable_mystery_box=True)
        astra_seat = g.seat["astra"]
        astra_prompt = g.prompt(astra_seat)
        assert "【特权档案 · 全知规则书】" in astra_prompt
        assert "本局上限为 3 轮" in astra_prompt
        assert "刺客（Claude）" in astra_prompt
        assert "DeepSeek" in astra_prompt and "Gemini" in astra_prompt
        assert "坏扇区" not in astra_prompt and "带头投它者的座号与模型名" in astra_prompt
        assert ("隐藏回滚卡" in astra_prompt) is rollback
        assert "盲盒" not in astra_prompt and "vault" not in astra_prompt.lower()
        for other_role in set(AI) - {"astra"} | {"human"}:
            assert f"{g.seat[other_role]}号" not in astra_prompt
        for role in set(AI) - {"astra"}:
            prompt = g.prompt(g.seat[role])
            assert "全知规则" not in prompt
            assert "局内表达完全自由" in prompt
            assert "禁止自报模型名" not in prompt
        round_to(g, "human")
        if not g.finished:
            reboot(g)
            round_to(g, "human")
        rec = g.recording()
        assert audit(rec, g.hash)["valid"]
        # Tampering Astra's privilege or leaking it to another seat must fail offline verification.
        bad_astra = deepcopy(rec)
        brief = next(e for e in bad_astra["events"] if e["kind"] == "brief" and e["seat"] == astra_seat)
        brief["text"] = brief["text"].replace("【特权档案 · 全知规则书】", "【普通档案】")
        assert not audit(bad_astra, g.hash)["valid"]
        bad_other = deepcopy(rec)
        qwen_brief = next(
            e for e in bad_other["events"] if e["kind"] == "brief" and e["seat"] == g.seat["qwen"]
        )
        qwen_brief["text"] += "\n" + astra_prompt.splitlines()[-1]
        assert not audit(bad_other, g.hash)["valid"]
