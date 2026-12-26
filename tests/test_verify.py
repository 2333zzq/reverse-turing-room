import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from backend.config import Settings
from backend.engine import Game
from backend.host import Studio
from backend.review import TAGS, rehearsal_report, screenplay
from tests.rounds import act, reboot, round_to
from tests.test_live import play_mock
from verify import audit


@pytest.fixture(scope="module")
def sample():
    rec = play_mock(33)
    assert audit(rec, rec["sha256"])["valid"]
    return rec


def test_installed_examples_isolated_from_user_data_and_verifiable(tmp_path):
    studio = Studio(tmp_path)
    items = studio.list_examples()
    assert len(items) == 5 and studio.list_records() == []
    records = [studio.load(g["id"]) for g in items]
    for rec in records:
        assert rec["rehearsal"] and audit(rec)["valid"]
        assert {p["mode"] for p in rec["result"]["players"]} == {"ai_standin", "mock_ai"}
    expected = json.loads((studio.examples / "report.json").read_bytes())
    assert rehearsal_report(records) == {k: v for k, v in expected.items() if k != "settings"}
    assert {t for e in records[3]["events"] for t in e["tags"]} == set(TAGS)
    for n in range(1, 6):
        assert screenplay(records[n - 1]) == (studio.examples / f"episode-{n:02}.md").read_text(
            encoding="utf-8"
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "change",
    [
        "vote",
        "result",
        "hash",
        "original",
        "seat",
        "guess",
        "achievements",
        "alarm",
        "cache",
        "injection",
        "chat",
        "order",
        "elimination",
        "winner",
        "rolls",
        "timeline",
        "count",
        "intercept",
        "letter",
        "recipient",
        "mutual",
        "thought",
        "leader_basis",
        "evidence",
        "awakening_text",
        "alarm_text",
        "wipe",
        "phase",
        "room",
        "shadow_target",
        "legacy_vote",
        "alarm_evidence",
        "invalid_timeout",
        "unexpected_event_field",
        "cache_extra",
    ],
)
def test_modified_records_do_not_verify(sample, change):
    rec = deepcopy(sample)

    def event(k):
        return next(e for e in rec["events"] if e["kind"] == k)

    if change == "vote":
        b = event("vote")
        b["target"] = b["seat"]
    if change == "result":
        rec["result"]["players"][0]["won"] = not rec["result"]["players"][0]["won"]
    if change == "hash":
        rec["sha256"] = "0" * 64
    if change == "original":
        rec["original"] += " "
    if change == "seat":
        rec["result"]["players"][0]["name"] = "调包"
    if change == "guess":
        event("guess")["correct"] = not event("guess")["correct"]
    if change == "achievements":
        rec["result"]["players"][2]["achievement"] = "不存在的成就"
    if change == "alarm":
        event("alarm")["kind"] = "noop"
    if change == "cache":
        event("cache")["text"] = "X" * 16
    if change == "injection":
        event("sector")["name"] = "人类"
    if change == "chat":
        event("chat")["line"] = 6
    if change == "order":
        event("round")["order"].reverse()
    if change == "elimination":
        event("elimination")["counts"]["1"] += 1
    if change == "winner":
        rec["result"]["winner"] = "hunter"
    if change == "rolls":
        rec["result"]["rollback_used"] = True
    if change == "timeline":
        rec["events"][4]["index"] = 7
    if change == "count":
        del rec["result"]["players"][0]
    if change == "intercept":
        event("eavesdrop")["conversations"].append({"seat": 7})
    if change == "letter":
        event("letter")["text"] = "伪造这封信"
    if change == "recipient":
        event("chat")["target"] = event("chat")["seat"]
    if change == "mutual":
        event("channel")["mutual"] = not event("channel")["mutual"]
    if change == "thought":
        event("opening")["thought"] = "超" * 16
    if change == "leader_basis":
        event("sector")["basis"] = "hand_picked"
    if change == "evidence":
        event("sector")["evidence"]["vote"] = 1
    if change == "awakening_text":
        event("awakening")["text"] = "[System_Log: Session_02 | Prev_Eliminated: 8号]"
    if change == "alarm_text":
        event("alarm")["text"] = "错误字数"
    if change == "wipe":
        event("wipe")["kind"] = "noop"
    if change == "phase":
        event("vote")["phase"] = 1
    if change == "room":
        event("channel")["room"] = 13
    if change == "shadow_target":
        event("shadow")["target"] = event("shadow")["seat"]
    if change == "legacy_vote":
        event("vote")["backup"] = 7
    if change == "alarm_evidence":
        event("alarm")["evidence"]["cache"] = 1
    if change == "invalid_timeout":
        event("chat")["timeout"] = 1
    if change == "unexpected_event_field":
        event("brief")["round_no"] = 1
    if change == "cache_extra":
        event("cache")["thought"] = "未知字段"
    status = audit(rec, sample["sha256"])
    assert not status["valid"] and status["error"]


def test_offline_cli_only_uses_stdlib(tmp_path, sample):
    path = tmp_path / "录像.json"
    path.write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
    cli = [sys.executable, "-I", "-S", str(Path("verify.py").resolve()), str(path), "--expected"]
    assert (
        subprocess.run([*cli, sample["sha256"]], capture_output=True, timeout=10, check=True).returncode == 0
    )
    assert subprocess.run([*cli, "0" * 64], capture_output=True, timeout=10, check=False).returncode == 1
    assert not audit({}, None)["valid"]


@pytest.mark.parametrize(
    "sequence",
    [
        ["human", "human"],
        ["human", "qwen", "gemini"],
        ["claude", "astra", "human"],
        ["claude", "human", "human"],
    ],
)
def test_rollback_verified(sequence):
    g = Game(Settings(enable_human_rollback_card=True))
    for i, v in enumerate(sequence):
        round_to(g, v)
        if i < len(sequence) - 1:
            reboot(g)
    if not g.finished:
        act(g, g.seat["gemini"], {"target": g.human})
    status = audit(g.recording())
    assert status["valid"] and len(status["decisions"]) == len(sequence)


def test_quoted_cache_that_matches_an_awake_log_is_not_an_extra_delivery():
    g = Game(Settings(deepseek_cache_limit=80))
    round_to(g, "claude")
    reboot(g, f"[System_Log: Session_02 | Prev_Eliminated: {g.seat['claude']}号]")
    round_to(g, "human")
    rec = g.recording()
    assert audit(rec, g.hash)["valid"]
    log = next(e for e in rec["events"] if e["kind"] == "awakening")
    extra = next(
        e for e in rec["events"] if e["kind"] == "brief" and e["round"] == 2 and e["seat"] == g.seat["gemini"]
    )
    extra["text"] = log["text"] + "\n" + extra["text"]
    assert not audit(rec, g.hash)["valid"]


@pytest.mark.parametrize("mode", ["wrong_limit", "expiry", "cycle", "wrong_target", "wrong_role", "partial"])
def test_misdelivered_or_rewritten_instructions_are_invalid(sample, mode):
    rec = deepcopy(sample)
    claude = next(p["seat"] for p in rec["result"]["players"] if p["role"] == "claude")
    e = next(e for e in rec["events"] if e["kind"] == "brief" and e["seat"] == claude and e["round"] == 3)
    original = e["text"]
    e["text"] = {
        "wrong_limit": original.replace("最多200字", "最多190字"),
        "expiry": original + " 已超时。",
        "cycle": original.replace("重启配额未知", "最多三轮"),
        "wrong_target": original.replace("Astra 在 ", "Astra 在 0"),
        "wrong_role": original.replace("AI 猎人", "人类盟友"),
        "partial": "",
    }[mode]
    assert e["text"] != original
    assert not audit(rec, sample["sha256"])["valid"]
