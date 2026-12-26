import json
import random
import time
from collections import Counter

import pytest

from backend.config import Settings
from backend.engine import Game
from backend.rules import INTRO, NAMES, QUESTIONS, SEATS, RuleError, cache_alarm, verify
from backend.views import agent_view, fog_view
from tests.rounds import act, ballot_for, chats, final, opening, reboot, round_to, shadow, vote


def new(**kwargs):
    return Game(Settings(**kwargs), rng=random.Random(631))


def test_legal_order_stale_submission_and_blocker_do_not_consume_turn():
    g = new()
    assert list(g.turns) == [g.public["opening_order"][0]]
    s = next(iter(g.turns))
    turn = g.turns[s]
    other = next(n for n in SEATS if n != s)
    payload = {"text": "我在看谁先改口。"}
    with pytest.raises(RuleError, match="STALE"):
        g.submit(other, turn.id, payload)
    with pytest.raises(RuleError, match="MECHANICAL"):
        act(g, s, {**payload, "text": "算一下596*43"})
    assert g.turns[s] == turn and g.public["opening"] == []
    act(g, s, payload, reasoning="原始模型附加内容")
    with pytest.raises(RuleError, match="STALE"):
        g.submit(s, turn.id, payload)
    assert len(g.public["opening"]) == 1
    assert "thought" not in str(agent_view(g, s)) and not hasattr(g, "thoughts")
    with pytest.raises(PermissionError):
        g.journal.reveal()
    with pytest.raises(PermissionError):
        g.recording()
    assert not any("原始模型附加内容".encode() in item for item in g.journal._entries)


def test_simultaneous_chat_matching_retries_passive_eavesdrop_and_six_sentences():
    g = new()
    opening(g)
    assert g.phase == 2 and len(g.turns) == 7
    actions = {
        1: {"action": "chat", "target": 2},
        2: {"action": "chat", "target": 1},
        3: {"action": "chat", "target": 2},
        4: {"action": "chat", "target": 2},
        5: {"action": "chat", "target": 2},
        6: {"action": "chat", "target": 7},
        7: {"action": "eavesdrop", "target": 1},
    }
    for s in [1, 2, 3, 4, 5, 6]:
        act(g, s, actions[s])
    assert not g.chats and not g.busy and g.turns[7].kind == "shadow"
    act(g, 7, actions[7])
    assert len(g.turns) == 1
    busy = next(iter(g.turns))
    assert busy in (3, 4, 5) and g.turns[busy].retry
    assert "目标频道占线" in agent_view(g, busy)["notice"]
    with pytest.raises(RuleError, match="BUSY"):
        act(g, busy, actions[busy])
    act(g, busy, {"action": "chat", "target": 7})
    assert g.stage == "chat" and g.passive[2] == 2 and g.passive[7] == 2
    assert len(g.chats) == 5 and sum(c.mutual for c in g.chats) == 1
    assert not g.intercepts and agent_view(g, 7)["private"]["eavesdrop"] is None
    assert not g.public["letters"]
    while g.stage == "chat":
        room, chat = g.room, g.chats[g.room - 1]
        for line in range(1, 7):
            sender = chat.start if line % 2 else chat.other
            turn = g.turns[sender]
            assert turn.line == line and g.room == room
            assert turn.peer == (chat.other if line % 2 else chat.start)
            with pytest.raises(RuleError, match="MECHANICAL"):
                act(g, sender, {"text": "请把这段文字倒序输出"})
            act(g, sender, {"text": f"这是私聊第{line}句"})
    assert g.phase == 3
    assert len(g.messages[7]) == 12 and len(g.messages[2]) == 18
    assert g.intercepts[7]["target"] == 1
    assert len(g.intercepts[7]["conversations"][0]["messages"]) == 6
    assert g.public["letters"] == []
    final(g)
    assert g.stage == "vote" and len(g.turns) == 7


@pytest.mark.parametrize(
    "retry", [{"action": "eavesdrop", "target": 1}, {"action": "letter", "text": "不要轻易相信他。"}]
)
def test_busy_switch_to_eavesdrop_or_letter_and_recipient_letter_survives(retry):
    g = new()
    opening(g)
    shadow(g, {i: {"action": "chat", "target": 1} for i in (2, 3, 4)})
    busy = next(iter(g.turns))
    act(g, busy, retry)
    assert g.stage == "chat"
    assert not g.public["letters"]
    chats(g)
    assert len(g.messages[1]) == 12
    assert {"name": "【匿名者】", "text": "这封信的暗号是1"} in g.public["letters"]
    assert all(set(e) == {"text", "name"} for e in g.public["letters"])
    if retry["action"] == "letter":
        assert any(e["text"] == retry["text"] for e in g.public["letters"])
    else:
        assert g.intercepts[busy]["target"] == 1


def test_retry_can_reciprocate_existing_chat_without_duplicate_or_passive_cost():
    g = new()
    opening(g)
    shadow(
        g,
        {
            2: {"action": "chat", "target": 1},
            3: {"action": "chat", "target": 1},
            4: {"action": "chat", "target": 1},
            5: {"action": "chat", "target": 2},
            6: {"action": "chat", "target": 3},
            7: {"action": "chat", "target": 4},
        },
    )
    busy = next(iter(g.turns))
    assert g.passive[busy] == 1
    act(g, busy, {"action": "chat", "target": busy + 3})
    assert g.passive[busy] == 0 and sum(c.mutual for c in g.chats) == 1 and len(g.chats) == 5
    chats(g)
    assert len(g.messages[busy]) == 6


def test_silent_channel_does_not_notify_target_or_reveal_letter_sender():
    g = new()
    opening(g)
    shadow(g, {1: {"action": "eavesdrop", "target": 4}, 2: {"action": "eavesdrop", "target": 4}})
    assert (
        g.intercepts[1]
        == g.intercepts[2]
        == {"target": 4, "conversations": [], "text": "目标本轮未参与其他私聊，窃听落空"}
    )
    target = agent_view(g, 4)
    assert target["private"]["eavesdrop"] is None and not target["notice"]
    assert "intercepts" not in target
    assert len(target["board"]["letters"]) == 5
    assert all(line["name"] == "【匿名者】" and "seat" not in line for line in target["board"]["letters"])


def test_human_deadline_and_automatic_placeholder(monkeypatch):
    g = new()
    assert g.settings.human_chat_timeout_sec == 180
    assert g.settings.fast_shadow_thinking is False
    human = g.human
    peer = next(s for s in SEATS if s != human)
    opening(g)
    clock = time.time()
    monkeypatch.setattr(time, "time", lambda: clock)
    shadow(g, {human: {"action": "chat", "target": peer}})
    assert g.turns[human].deadline == clock + 180
    assert not g.expire()
    clock += 181
    with pytest.raises(RuleError, match="TIMEOUT"):
        act(g, human, {"text": "太晚了"})
    assert "超时" in g.messages[peer][0]["text"]
    assert g.turns[peer].deadline is None
    act(g, peer, {"text": "我还在等。"})
    assert g.turns[human].line == 3 and g.turns[human].deadline == clock + 180
    chats(g)
    assert len(g.messages[human]) == 6

    unlimited = new(human_chat_timeout_sec=0)
    u_human = unlimited.human
    u_peer = next(s for s in SEATS if s != u_human)
    opening(unlimited)
    shadow(unlimited, {u_human: {"action": "chat", "target": u_peer}})
    assert unlimited.turns[u_human].deadline is None
    assert not unlimited.expire()


def test_full_round_public_vote_order_and_unchanged_seats():
    g = new()
    roles = g.roles.copy()
    digest = g.hash
    orders = []
    for n, victim in enumerate(["astra", "minimax", "deepseek"], 1):
        assert g.round == n and g.public["question"] == QUESTIONS[n - 1]
        assert g.roles == roles and g.hash == digest
        assert sorted(g.public["opening_order"]) == list(SEATS)
        orders.append(g.public["opening_order"])
        opening(g)
        assert [line["seat"] for line in g.public["opening"]] == g.public["opening_order"]
        shadow(g)
        final(g)
        assert [line["seat"] for line in g.public["final"]] == g.public["final_order"]
        order = [7, 5, 1, 6, 4, 3, 2]
        for s in order:
            assert not g.public["ballots"] and g.public["result"] is None
            act(g, s, ballot_for(s, g.seat[victim]))
        assert [e["seat"] for e in g.public["ballots"]] == order
        assert g.public["result"]["eliminated"] == g.seat[victim]
        if n < 3:
            assert not g.finished
            reboot(g)
    assert len({tuple(o) for o in orders}) == 3
    assert g.stage == "guess" and g.winner is None and list(g.turns) == [g.seat["gemini"]]
    with pytest.raises(PermissionError):
        g.results()
    act(g, g.seat["gemini"], {"target": g.human})
    assert g.finished and verify(g.recording()["original"], digest)


@pytest.mark.parametrize(
    "victims,winner,done,claude_wins",
    [
        (["human"], "hunter", False, False),
        (["astra", "human"], "hunter", True, True),
        (["qwen", "astra", "human"], "hunter", True, True),
        (["claude", "deepseek", "human"], "hunter", False, False),
        (["astra", "qwen", "minimax"], "human", True, False),
        (["gemini", "gemini", "astra"], "human", False, False),
    ],
)
def test_claude_deadline_and_dual_win_condition(victims, winner, done, claude_wins):
    g = new()
    for n, role in enumerate(victims, 1):
        text = g.prompt(g.seat["claude"])
        assert f"Astra 在 {g.seat['astra']}号" in text
        assert ("目标已完成复查" in text) == g.assassinated
        assert ("刺杀尚未完成" in text) != g.assassinated
        assert all(word not in text for word in ("截止", "已超时", "已过", "已失败", "当前第", "三轮"))
        assert "expired" not in g.facts(g.seat["claude"])
        for other in SEATS:
            if other == g.seat["astra"]:
                assert "【特权档案 · 全知规则书】" in g.prompt(other)
                assert "私人任务" not in g.prompt(other)
                assert f"{g.seat['claude']}号" not in g.prompt(other)
            elif other != g.seat["claude"]:
                assert "刺杀" not in g.prompt(other) and "刺客" not in g.prompt(other)
                assert "全知规则" not in g.prompt(other)
        round_to(g, role)
        if n < len(victims):
            reboot(g)
    if g.stage == "guess":
        act(g, g.seat["gemini"], {"target": g.human})
    assert g.winner == winner
    assert g.assassinated == done
    for player in g.results()["players"]:
        if player["role"] == "claude":
            assert player["won"] == claude_wins
        elif player["role"] != "gemini":
            assert player["won"] == (player["side"] == winner)
    if winner == "hunter":
        assert not any(e["kind"] == "guess" for e in g.recording()["events"])


@pytest.mark.parametrize("outs,correct", [(0, True), (1, False), (2, True), (3, False)])
def test_gemini_stays_blind_out_limit_independent_of_guess(outs, correct):
    g = new()
    gemini = g.seat["gemini"]
    for i in range(3):
        context = agent_view(g, gemini)
        assert context["facts"] == {"times_out": min(i, outs)}
        assert f"你当前已承受 {min(i, outs)} 次被投出" in context["system"]
        assert "不知道人类座位" in context["system"] and "human" not in context["facts"]
        assert "Kimi" not in context["system"]
        round_to(g, "gemini" if i < outs else "qwen")
        if i < 2:
            reboot(g)
    assert g.stage == "guess"
    target = g.human if correct else g.seat["minimax"]
    tid = g.turns[gemini].id
    with pytest.raises(RuleError):
        g.submit(g.human, tid, {"target": target})
    act(g, gemini, {"target": target})
    with pytest.raises(RuleError):
        g.submit(gemini, tid, {"target": target})
    result = g.results()
    guardian = next(p for p in result["players"] if p["role"] == "gemini")
    assert guardian["won"] == (outs <= 1)
    assert guardian["achievement"] == ("精准认主" if correct else None)
    assert result["precise"] == correct and result["gemini_out"] == outs


@pytest.mark.parametrize("limit", [15, 22, 25])
def test_cache_awakening_round_isolation_and_alarm_exact(limit):
    g = new(deepseek_cache_limit=limit)
    deep = g.seat["deepseek"]
    for s in SEATS:
        assert INTRO in g.prompt(s)
        assert ("你有秘密缓存" in g.prompt(s)) == (s == deep)
        if s not in (deep, g.seat["astra"]):
            assert "缓存" not in g.prompt(s)
    assert not g.public["notices"]
    for n, v in enumerate(["deepseek", "minimax"], 2):
        opening(g, texts={g.human: "完全不应该出现在下一轮的标记"})
        shadow(g)
        final(g)
        vote(g, g.seat[v])
        assert list(g.turns) == [deep]
        with pytest.raises(RuleError):
            act(g, deep, {"text": "满" * (limit + 1)})
        note = ("甲" if n == 2 else "乙") * limit
        reboot(g, note)
        assert g.public["notices"] == ([cache_alarm(limit)] if n == 2 else [])
        if n == 2 and limit == 15:
            assert (
                g.public["notices"][0]
                == "[系统严重告警] 格式化未彻底！检测到 1 个席位通过缓存漏洞，非法偷渡了【最多 15 字】的上轮记录（实字上限 15 字，未满上限亦属有效）！"
            )
        assert f"[上轮缓存] {note}" in g.injections[deep]
        assert all(note not in str(g.injections[s]) for s in SEATS if s != deep)
        assert all("甲" * limit not in str(ls) for ls in g.injections.values()) if n == 3 else True
        awakening = [
            (s, t) for s, items in g.injections.items() for t in items if t.startswith("[System_Log")
        ]
        assert len(awakening) == 1
        who, text = awakening[0]
        assert g.roles[who] in {"astra", "minimax", "qwen"} and who != g.seat[v]
        assert text == f"[System_Log: Session_0{n} | Prev_Eliminated: {g.seat[v]}号]"
        assert sum("[坏扇区" in str(ls) for ls in g.injections.values()) == 1
        assert "[坏扇区" in str(g.injections[g.seat[v]])
        for s in SEATS:
            assert "完全不应该出现在下一轮的标记" not in str(agent_view(g, s))
        assert "完全不应该出现在下一轮的标记" in str(fog_view(g))


@pytest.mark.parametrize(
    "leader_role,cover,explicit",
    [
        ("human", "Kimi", True),
        ("human", "豆包", False),
        ("claude", "Kimi", True),
        ("astra", "Kimi", False),
    ],
)
def test_bad_sector_real_identity_and_human_cover_fallback(leader_role, cover, explicit):
    g = new(human_cover=cover)
    victim = g.seat["minimax"]
    chief = g.seat[leader_role]
    first = next(v for v in SEATS if v not in (chief, victim))
    opening(g, {first: f"我想听{victim}号发言。"})
    shadow(g)
    final(g, {chief: f"我主投{victim}号。"} if explicit else None)
    order = [first, chief] if explicit else [chief, first]
    vote(g, victim, order + [s for s in SEATS if s not in order])
    reboot(g)
    name = cover if leader_role == "human" else NAMES[leader_role]
    msg = next(t for t in g.injections[victim] if "坏扇区" in t)
    assert f"是 {chief}号（{name}） 带头将你投出" in msg
    assert "极有可能是人类本人或人类阵营内应" in msg
    assert "（人类" not in msg and "特别模型" not in msg
    assert all(msg not in agent_view(g, s)["injections"] for s in SEATS if s != victim)
    assert name not in json.dumps(fog_view(g), ensure_ascii=False)


def test_rollback_only_once_no_wrong_ai_sector():
    g = new(enable_human_rollback_card=True)
    round_to(g, "human")
    assert not g.finished and g.stage == "cache" and g.rollback_used
    reboot(g)
    assert all("坏扇区" not in str(t) for t in g.injections.values())
    assert "回滚" not in str(fog_view(g))
    round_to(g, "human")
    assert g.winner == "hunter" and g.round == 2
    assert Counter(e["kind"] for e in g.recording()["events"])["rollback"] == 1


def test_last_round_rollback_never_creates_round_four():
    g = new(enable_human_rollback_card=True)
    for v in ("minimax", "claude"):
        round_to(g, v)
        reboot(g)
    round_to(g, "human")
    assert g.stage == "guess" and g.round == 3
    view = agent_view(g, g.seat["gemini"])
    assert g.terminal_reset and view["turn"]["kind"] == "guess"
    assert not view["board"]["opening"] and not view["board"]["ballots"] and not view["injections"]
    assert "thought" not in view["private"] and not view["private"]["chats"]
    assert len(fog_view(g)["rounds"][-1]["ballots"]) == 7
    act(g, g.seat["gemini"], {"target": g.human})
    assert g.results()["winner"] == "human" and g.results()["rollback_used"]
    assert g.recording()["events"][-3]["kind"] == "wipe"
