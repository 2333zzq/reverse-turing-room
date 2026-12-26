"""Failure recovery at boundaries that could otherwise interrupt a recording."""

import asyncio
import json
import time
from dataclasses import replace

import httpx
import pytest

from backend.adapters import Decision, DriverError, MockAdapter, SeatAdapter, WaitingAdapter
from backend.app import create_app
from backend.config import Settings
from backend.engine import Game
from backend.host import Session, Studio
from backend.rules import SEATS, RuleError
from tests.rounds import opening, shadow
from verify import audit


async def eventually(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.005)


@pytest.mark.parametrize(
    "code", ["PROVIDER_OFFLINE", "PROVIDER_BUSY", "BAD_JSON", "PROVIDER_TIMEOUT", "REWRITE_LIMIT"]
)
async def test_recover_paused_turn_without_disclosing_error_or_replacing_seat(code):
    class Failing(SeatAdapter):
        def __init__(self):
            self.calls = []

        async def act(self, ctx, correction):
            self.calls.append(correction)
            if code == "REWRITE_LIMIT":
                return Decision({"text": "一百乘三百等于几？"})
            raise DriverError(code)

    game = Game(Settings(human_mode="ai_standin", pace_ms=0))
    driver = Failing()
    session = Session(game, on_complete=lambda _: None, factory=lambda *_: driver)
    seat, turn = next(iter(game.turns.items()))
    session.pump()
    await eventually(lambda: session.errors)
    assert session.view()["error"] == code and len(driver.calls) == 3
    assert not game.public["opening"] and game.turns[seat].id == turn.id
    if code == "REWRITE_LIMIT":
        assert "机械考题" in driver.calls[2]
    if code == "BAD_JSON":
        assert "JSON" in driver.calls[2]
    session.adapters = {s: WaitingAdapter("mcp_external") for s in SEATS}
    session.adapters[seat] = MockAdapter(game.roles[seat])
    session.retry()
    await eventually(lambda: game.public["opening"])
    assert len(game.public["opening"]) == 1 and game.public["opening"][0]["seat"] == seat
    assert not session.view()["error"]
    await session.stop()
    with pytest.raises(RuleError, match="CLOSED"):
        session.retry()
    with pytest.raises(RuleError, match="CLOSED"):
        session.submit(seat, turn.id, {})
    session.pump()
    assert not session.tasks


async def test_expiry_runs_once_without_page_or_websocket():
    g = Game(Settings())
    opening(g)
    other = next(s for s in SEATS if s != g.human)
    shadow(g, {g.human: {"action": "chat", "target": other}})
    assert g.stage == "chat"
    g.turns[g.human] = replace(g.turns[g.human], deadline=time.time() + 0.05)
    s = Session(g, on_complete=lambda _: None, factory=lambda *_: WaitingAdapter("mcp_external"))
    s.pump()
    await eventually(lambda: len(g.messages[g.human]) == 1)
    assert "未作答" in g.messages[g.human][0]["text"] and not s.tasks
    assert g.turns[other].line == 2
    await s.stop()


async def test_full_disk_keeps_memory_export_after_unlock_and_allows_later_game(tmp_path, monkeypatch):
    def fail(*_):
        raise OSError("DISK_PRIVATE_INFORMATION")

    monkeypatch.setattr("backend.host.atomic_json", fail)
    host = Studio(tmp_path)
    cfg = host.config.current
    cfg.human_mode = "ai_standin"
    cfg.pace_ms = 0
    session = host.start()
    await asyncio.wait_for(session.done.wait(), 5)
    h = session.game.id
    assert session.view()["archive_error"] and "DISK_PRIVATE_INFORMATION" not in str(session.view())
    assert audit(host.load(h))["valid"]
    assert len(host.list_records()) == 1
    host.rehearse(2)
    await asyncio.wait_for(host.batch, 5)
    assert host.batch_view()["archive_error"] and host.batch_status["completed"] == 2
    assert len(host.list_records()) == 3 and not host.replays.exists()
    new_session = host.start()
    assert new_session.game.id != h
    with pytest.raises(RuleError, match="REPLAY_LOCKED"):
        host.load(h)
    with pytest.raises(RuleError, match="REPLAY_LOCKED"):
        host.list_examples()
    await host.stop()
    assert audit(host.load(h))["valid"]


async def test_configured_batch_pause_retry_cancel_and_local_resume(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    host = app.state.studio
    host.config.current.drivers["deepseek"].mode = "mcp_external"
    with pytest.raises(RuleError, match="MCP_SINGLE"):
        host.rehearse(2, configured=True)
    host.config.current.drivers["deepseek"].mode = "mock_ai"
    count = 0
    original = MockAdapter.act

    async def fail(self, ctx, correction):
        nonlocal count
        count += 1
        raise DriverError("DO_NOT_SHOW_SECRET")

    monkeypatch.setattr(MockAdapter, "act", fail)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            base_url="http://127.0.0.1",
            transport=httpx.ASGITransport(app=app),
            headers={"X-Studio-Key": host.control_key},
        ) as c,
    ):
        assert (await c.post("/api/studio/retry")).status_code == 422
        assert (
            await c.post("/api/studio/rehearse", json={"count": 3, "configured": True})
        ).status_code == 200
        await eventually(lambda: host.batch_view().get("error"))
        view = (await c.get("/api/studio/rehearse")).json()
        assert view["error"] == "DRIVER_FAILED" and "SECRET" not in str(view)
        assert count == 1 and (await c.post("/api/studio/start")).status_code == 403
        assert (await c.post("/api/studio/retry")).status_code == 200
        await eventually(lambda: count == 2)
        assert (await c.post("/api/studio/abort")).status_code == 200
        assert host.batch_view()["status"] == "cancelled" and not host.batch_session
        assert not host.list_records()
        monkeypatch.setattr(MockAdapter, "act", original)
        host.rehearse(1)
        await asyncio.wait_for(host.batch, 5)
        assert len(host.list_records()) == 1 and host.batch_view()["status"] == "done"


async def test_unknown_batch_fault_unlocks_studio_without_trace(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("sensitive details")

    host = Studio(tmp_path)
    monkeypatch.setattr("backend.host.Game", broken)
    host.rehearse(1)
    await asyncio.wait_for(host.batch, 4)
    assert host.batch_status["error"] == "BATCH_FAILED" and "sensitive" not in str(host.batch_status)
    assert not host.running_batch and not host.live
    host.idle_required()
    await host.stop()


async def test_invalid_and_oversized_requests_never_echo_content(tmp_path):
    app = create_app(tmp_path)
    studio = app.state.studio
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            base_url="http://127.0.0.1",
            transport=httpx.ASGITransport(app=app),
            headers={"X-Studio-Key": studio.control_key},
        ) as c,
    ):
        res = await c.put("/api/studio/config", json={"DO_NOT_SHOW": "SECRET"})
        assert res.status_code == 422 and "SECRET" not in res.text
        res = await c.post("/api/fog/submit", content=b"a" * 1000001)
        assert res.status_code == 413 and res.json()["error"] == "BODY_LIMIT"
        assert (await c.get("/ui/config.local.json")).status_code == 404
        for n in (True, "3", 0, 6):
            assert (await c.post("/api/studio/rehearse", json={"count": n})).status_code == 422
        studio.replays.mkdir(parents=True)
        (studio.replays / ("a" * 24 + ".json")).write_text("{}", encoding="utf-8")
        (studio.replays / ("b" * 24 + ".json")).write_text("?", encoding="utf-8")
        assert json.loads((await c.get("/api/replays")).content)["items"] == []
