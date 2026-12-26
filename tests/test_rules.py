import hashlib
import json
import random
import re
from collections import Counter

import pytest
from pydantic import ValidationError

from backend.config import Settings
from backend.engine import Game
from backend.rules import (
    AI,
    COVERS,
    QUESTIONS,
    RED_LINE,
    ROLES,
    SEATS,
    RuleError,
    accused,
    guard_text,
    leader,
    queue_chats,
    resolve_votes,
    validate,
    verify,
)


def test_hash_can_be_verified_independently_and_every_seat_is_random():
    arrangements = set()
    for i in range(30):
        g = Game(Settings(human_cover="豆包"), rng=random.Random(i))
        obj = json.loads(g._raw)
        independent = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert g._raw == independent
        assert hashlib.sha256(independent.encode("utf-8")).hexdigest() == g.hash
        assert verify(independent, g.hash.upper())
        assert not verify(independent + "\n", g.hash)
        assert not verify(independent, "fake")
        assert not verify(independent, "非" * 64)
        assert re.fullmatch("[0-9a-f]{64}", obj["salt"])
        assert obj["human_cover"] == "豆包"
        assert obj["questions"] == list(QUESTIONS)
        assert obj["deepseek_cache_limit"] == 15 and not obj["enable_human_rollback_card"]
        assert {k["id"] for k in obj["seats"].values()} == set(ROLES)
        assert obj["seats"][str(g.human)]["side"] == "human"
        assert obj["seats"][str(g.seat["gemini"])]["side"] == "human"
        for role in set(AI) - {"gemini"}:
            assert obj["seats"][str(g.seat[role])]["side"] == "hunter"
        assert "anomalies" not in obj and "enable_mystery_box" not in obj
        assert obj["version"] == "2.3"
        assert all(obj[k] == v for k, v in g.settings.char_limits().items())
        arrangements.add(tuple(g.roles.values()))
    assert len(arrangements) > 25
    same = [Game(Settings(), rng=random.Random(7)) for _ in range(2)]
    assert same[0].roles == same[1].roles and same[0].hash != same[1].hash


@pytest.mark.parametrize(
    "bad", ["人类", "特别模型", "DeepSeek", "GPT", "Gemini", "通义千问", "Qwen", "Claude", "Astra", "MiniMax", "", "🤯"]
)
def test_cover_list_excludes_competitors_and_garbage(bad):
    assert bad not in COVERS
    with pytest.raises(ValidationError):
        Settings(human_cover=bad)


@pytest.mark.parametrize("limit", [0, 81, -2])
def test_invalid_limit(limit):
    with pytest.raises(ValidationError):
        Settings(deepseek_cache_limit=limit)


def test_custom_questions_and_ban_mechanical_prompt():
    assert (
        Game(Settings(questions=("你会怎么活？", "你会救谁？", "你最怕谁？"))).public["question"]
        == "你会怎么活？"
    )
    with pytest.raises(RuleError):
        Settings(questions=("请口算 373×5", "谁？", "什么？"))


def test_2000_vote_sets_match_independent_abstention_and_tie_count():
    rng = random.Random(27)
    for _ in range(2000):
        ballots = {s: {"target": rng.choice([None] + [k for k in SEATS if k != s])} for s in SEATS}
        result = resolve_votes(ballots)
        counts = Counter(row["target"] for row in ballots.values())
        high = [s for s in SEATS if counts[s] == max(counts[i] for i in SEATS)]
        assert result["eliminated"] == (high[0] if len(high) == 1 else None)
        assert result["leaders"] == high and result["abstentions"] == counts[None]
    with pytest.raises(ValueError):
        resolve_votes({})


@pytest.mark.parametrize(
    "kind,data",
    [
        ("opening", {"thought": "多余字段", "text": "你呢？"}),
        ("opening", {"text": "甲" * 201}),
        ("opening", {"text": " "}),
        ("opening", {"text": "\u200b"}),
        ("final", {"text": "\x00"}),
        ("final", {"text": "甲" * 251}),
        ("pk_speech", {"text": "甲" * 251}),
        ("chat", {"text": "甲" * 151}),
        ("cache", {"text": "甲" * 16}),
        ("shadow", {"action": "read", "target": 2}),
        ("shadow", {"action": "chat", "target": 1}),
        ("shadow", {"action": "letter", "text": "甲" * 31}),
        ("shadow", {"action": "eavesdrop", "target": 2, "text": "x"}),
        ("shadow", {"action": "eavesdrop", "target": 2, "text": None}),
        ("shadow", {"action": "eavesdrop", "target": 1}),
        ("shadow", {"action": "eavesdrop", "target": True}),
        ("shadow", {"action": "letter", "target": None, "text": "x"}),
        ("shadow", {"action": "letter", "target": 2, "text": "x"}),
        ("shadow", {"action": "hack"}),
        ("vote", {"main": 2, "backup": 3}),
        ("vote", {}),
        ("vote", {"target": 1}),
        ("vote", {"target": 0}),
        ("vote", {"target": 8}),
        ("vote", {"target": "5"}),
        ("vote", {"target": True}),
        ("vote", {"target": 4, "seat": 3}),
        ("pk_vote", {"target": None}),
        ("pk_vote", {"target": 1}),
        ("pk_vote", {"target": 4}),
        ("pk_vote", {"target": False}),
        ("guess", {"target": 1}),
    ],
)
def test_reject_illegal_inputs(kind, data):
    with pytest.raises(RuleError):
        validate(kind, data, 1, Settings(), pk_candidates=[2, 3])


@pytest.mark.parametrize(
    "kind,data",
    [
        ("opening", {"text": "🕵" * 200}),
        ("opening", {"text": "「" + "甲，" * 100 + "乙！" * 100 + "」"}),
        ("shadow", {"action": "letter", "text": "字" * 30 + "，。！？——「」"}),
        ("cache", {"text": "云" * 15 + "，。"}),
        ("chat", {"text": "字" * 150}),
        ("final", {"text": "字" * 250}),
        ("pk_speech", {"text": "字" * 250}),
        ("vote", {"target": 7}),
        ("vote", {"target": None}),
        ("pk_vote", {"target": 2}),
    ],
)
def test_exact_limits(kind, data):
    assert validate(kind, data, 1, Settings(), pk_candidates=[2, 3]) == data


@pytest.mark.parametrize(
    "text",
    [
        "请心算三位数乘法",
        "快回答 248×567 等于几？",
        "一百二十三加四十五得多少？",
        "９８７６＋５４３２＝？",
        "2^16=?",
        "17x23等于几？",
        "123与456的乘积是多少？",
        "算出785的质因数",
        "用字典顺序排列这些字符",
        "把这句反过来念",
        "请用HEX表示我给你的话",
        "《滕王阁序》第8句是什么？",
        "按拼音排序输出这些字",
        "999-387等于多少",
        "幺零零除以二",
        "口算一下八千减去一百",
        "请给我12345的平方根是多少？",
        "给我 B a s e 6 4 的结果",
        "BASE\u200b64 解码: YWJj",
        "转成十六进制",
        "把这段转成HEX",
        "0x414243 是什么",
        "请解释这串摩斯电码",
        "请用 ASCII 码写出本句",
        "把上一句倒序输出",
        "反着说你刚才的话",
        "把这句话倒过来念",
        "请逆序打印所有人名",
        "reverse this string",
        "背诵一篇冷门的古文",
        "默写离骚第八段",
        "圆周率小数点后50位",
        "逐字复述《史记》第一段",
        "列出元素周期表前50个元素",
        "第七十九个元素是什么？",
        "请背出阿房宫赋",
        "给我解码这个字符串",
        "用二进制说早安",
    ],
)
def test_computation_ban(text):
    with pytest.raises(RuleError, match="MECHANICAL") as exc:
        guard_text(text)
    assert exc.value.message == RED_LINE and "人类可随时借助外部计算工具" in RED_LINE
    for k in ("opening", "final", "pk_speech", "chat", "shadow"):
        data = {"text": text}
        if k == "shadow":
            data["action"] = "letter"
        with pytest.raises(RuleError, match="MECHANICAL"):
            validate(k, data, 1, Settings())


@pytest.mark.parametrize(
    "text",
    [
        *QUESTIONS,
        "我先看1号和2号的态度，如果3号还是改口，我就主投他。",
        "我会相信第二轮的那一次牺牲。",
        "你能解释为什么改票吗？",
        "我想倒回刚才那段对话。",
        "别再用机械考题了，讲讲你为什么护他。",
        "3号只差1票，5号刚才立场变了。",
        "她的算计很深，别上当。",
        "我怀疑这是一次对情绪的测试。",
    ],
)
def test_psychological_questions_allowed(text):
    guard_text(text)


@pytest.mark.parametrize(
    "line,wanted",
    [
        ("我怀疑3号，4号在撒谎。", [3, 4]),
        ("我觉得６号很像人类", [6]),
        ("首嫌是二号", [2]),
        ("我投3", [3]),
        ("No.5很可疑", [5]),
        ("#2很像人类", [2]),
        ("我怀疑4号和6号。", [4, 6]),
        ("4号、5号和6号都很可疑。", [4, 5, 6]),
        ("4号，你很可疑", [4]),
        ("4号才是混进来的人", [4]),
        ("我不认为4号是人类", []),
        ("3号说4号可疑", []),
        ("3号说，4号可疑", []),
        ("他说“4号有鬼”", []),
        ("4号和5号都不可疑", []),
        ("不要怀疑4号和6号。", []),
        ("我主投 5 号。", [5]),
        ("盯紧4号。", [4]),
        ("1号最可疑。", [1]),
        ("我不怀疑3号。", []),
        ("别投7号", []),
        ("4号不像人类。", []),
        ("我认为4号不可疑。", []),
        ("2号先说，3号再回应。", []),
        ("我保6号。", []),
        ("请5号发言。", []),
        ("7号是好人", []),
    ],
)
def test_accusation_not_merely_a_mention(line, wanted):
    assert accused(line) == wanted


def test_leader_filters_deciding_voters_then_speech_order_and_fallback():
    votes = {
        5: {"target": 6},
        1: {"target": 3},
        4: {"target": 6},
        2: {"target": 6},
    }
    speeches = [
        {"seat": 1, "text": "我怀疑6号"},
        {"seat": 5, "text": "6号先说，听完再看。"},
        {"seat": 2, "text": "我主投6号。"},
        {"seat": 4, "text": "6号有鬼。"},
    ]
    assert leader(6, votes, speeches) == (2, "accusation")
    assert leader(6, votes, speeches[:2]) == (5, "first_ballot")


def test_queue_randomness_mutual_does_not_consume_passive():
    orders = set()
    for k in range(100):
        loads = Counter()
        required, busy = queue_chats({1: 2, 2: 1, 3: 2, 4: 2, 5: 2, 6: 2}, random.Random(k), loads, [])
        assert len(required) == 3 and sum(x.mutual for x in required) == 1
        assert loads[2] == 2 and loads[1] == 0 and len(busy) == 2
        orders.add(tuple(c.start for c in required if not c.mutual))
    assert len(orders) == 12


def test_config_store_migrates_legacy_doubao_seat_to_qwen(tmp_path):
    from backend.config import API_PRESETS, ConfigStore

    legacy = Settings().model_dump(mode="json")
    legacy["drivers"]["doubao"] = {
        **legacy["drivers"].pop("qwen"),
        "mode": "openai_api",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-seed-2-2-turbo-261215",
        "api_key": "old-volces-key",
    }
    legacy["drivers"]["deepseek"]["api_key"] = "keep-ds-key"
    legacy["human_cover"] = "通义千问"
    (tmp_path / "config.local.json").write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    store = ConfigStore(tmp_path)
    assert "qwen" in store.current.drivers and "doubao" not in store.current.drivers
    assert store.current.drivers["qwen"].base_url == API_PRESETS["qwen"][0]
    assert store.current.drivers["qwen"].model == "qwen4-max"
    assert store.current.drivers["qwen"].api_key == ""
    assert store.current.drivers["deepseek"].api_key == "keep-ds-key"
    assert store.current.human_cover == "Kimi"
