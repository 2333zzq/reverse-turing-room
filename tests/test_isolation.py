import json

import httpx
import pytest
import pytest_asyncio

from backend.app import create_app
from backend.mcp_server import invoke
from backend.rules import AI, NAMES, SEATS
from tests.rounds import ballot_for, reboot, round_to


@pytest_asyncio.fixture
async def isolated(tmp_path, request):
    app = create_app(tmp_path)
    host = app.state.studio
    hdr = {"X-Studio-Key": host.control_key}
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9000") as client,
    ):
        for d in host.config.current.drivers.values():
            d.mode = "mcp_external"
        host.config.current.enable_human_rollback_card = getattr(request, "param", False)
        tokens = (await client.post("/api/studio/mcp", headers=hdr)).json()["clients"]
        start = await client.post("/api/studio/start", headers=hdr)
        assert start.status_code == 200
        assert "HttpOnly" in start.headers["set-cookie"] and "SameSite=strict" in start.headers["set-cookie"]
        yield app, client, hdr, host.active, tokens


@pytest.mark.parametrize("isolated", [True], indirect=True)
async def test_terminal_reset_requires_separate_mcp_context_without_reintroducing_history(isolated):
    app, client, hdr, session, tokens = isolated
    studio = app.state.studio
    game = session.game
    for name in ("qwen", "gemini"):
        round_to(game, name)
        reboot(game)
    previous = game.epoch
    round_to(game, "human")
    session.pump()
    token = tokens["gemini"]["seat_token"]
    stale = await invoke(studio, token, "gemini", "get_turn_context", {"epoch": previous})
    assert stale["epoch"] == game.epoch != previous and "round" not in stale
    assert stale["status"] == "RESET_REQUIRED" and "board" not in stale and "turn" not in stale
    ctx = await invoke(studio, token, "gemini", "get_turn_context", {"epoch": stale["epoch"]})
    assert ctx["status"] == "READY" and ctx["turn"]["kind"] == "guess"
    assert ctx["facts"] == {"times_out": 1} and not ctx["board"]["ballots"]
    assert not ctx["injections"] and "thought" not in ctx["private"]
    assert "坏扇区" not in str(ctx) and "我已做出决定" not in str(ctx)
    assert (await client.get("/api/replays", headers=hdr)).status_code == 403
    assert (await client.get("/api/fog/session")).json() == {"authorized": True}
    closed = await invoke(
        studio, tokens["astra"]["seat_token"], "astra", "get_turn_context", {"epoch": previous}
    )
    assert closed == {"status": "CLOSED"}
    res = await invoke(
        studio, token, "gemini", "submit_gemini_guess", {"turn_id": ctx["turn"]["id"], "target": game.human}
    )
    assert res["ended"] and game.results()["precise"]
    client.cookies.clear()
    assert (await client.get("/api/fog/session")).json() == {"authorized": False}


def assert_private(state, host, *, check_spoken_terms: bool = False):
    text = json.dumps(state, ensure_ascii=False)
    g = host.active.game
    assert state["seat"] == g.human
    assert state["sha256"] == g.hash
    assert host.control_key not in text
    scrubbed = json.loads(text)
    scrubbed.pop("id", None)
    scrubbed.pop("sha256", None)
    if isinstance(scrubbed.get("turn"), dict):
        tid = scrubbed["turn"].pop("id", "")
        assert isinstance(tid, str) and len(tid) == 32
    full_text = json.dumps(scrubbed, ensure_ascii=False)
    # Backend metadata and uninvolved private channels may NEVER leak even when players speak freely.
    for word in [
        "human_cover",
        "Prev_Eliminated",
        "assassinated",
        "injections",
        "cache_note",
        "API_KEY",
        "token",
        "secret_trace",
        "LOCKED_CHAT",
        "thought",
        "LOCKED_CACHE",
        "enable_mystery_box",
        "vault",
        "dispatches",
        "salt",
        "reasoning",
        "先保护主人",
        "role",
        "model",
        "settings",
        "traceback",
        "全知规则",
    ]:
        assert word.lower() not in full_text.lower(), word
    # Strip player-authored spoken text from authorized channels before asserting zero backend role/model names.
    metadata = json.loads(full_text)
    for rnd in metadata["rounds"]:
        for key in ("opening", "final", "pk_speech", "letters"):
            rnd[key] = []
    metadata["private"]["chats"] = []
    metadata["private"]["eavesdrop"] = None
    if isinstance(metadata["private"].get("action"), dict):
        metadata["private"]["action"].pop("text", None)
    meta_text = json.dumps(metadata, ensure_ascii=False)
    target_text = full_text if check_spoken_terms else meta_text
    for word in [
        "Astra",
        "GPT",
        "DeepSeek",
        "MiniMax",
        "Claude",
        "Gemini",
        "通义千问",
        "Qwen",
        "Kimi",
        "刺杀",
        "精准认主",
        "坏扇区",
    ]:
        assert word.lower() not in target_text.lower(), word
    assert set(state) == {
        "id",
        "sha256",
        "seat",
        "round",
        "stage",
        "phase",
        "speaker",
        "turn",
        "private",
        "ended",
        "intro",
        "limits",
        "guard",
        "standin",
        "rounds",
        "error",
        "archive_error",
        "update",
    }


async def test_denies_all_control_and_replay_routes_including_operator_mid_game(isolated):
    app, client, hdr, s, tokens = isolated
    game_id = s.game.id
    for method, path in [
        ("GET", "/api/studio/config"),
        ("PUT", "/api/studio/config"),
        ("POST", "/api/studio/mcp"),
        ("POST", "/api/studio/start"),
        ("GET", "/api/studio/rehearse"),
        ("POST", "/api/studio/rehearse"),
        ("GET", "/api/replays"),
        ("GET", f"/api/replays/{game_id}"),
        ("GET", f"/api/replays/{game_id}/verify"),
        ("GET", f"/api/replays/{game_id}/export/md"),
        ("GET", f"/api/replays/{game_id}/export/json"),
    ]:
        for key in ({}, hdr, {"X-Studio-Key": tokens["astra"]["seat_token"]}):
            resp = await client.request(method, path, headers=key, json={"count": 1})
            assert resp.status_code == 403, (path, resp.text)
            assert set(resp.json()) == {"error", "message"}
            assert "original" not in resp.text and "token" not in resp.text
    assert not app.state.studio.replays.exists()
    assert (await client.post("/api/studio/abort")).status_code == 403
    assert (await client.get("/api/studio/status")).status_code == 403


async def test_http_auth_origin_no_key_echo_or_validation_leaks(isolated):
    app, client, hdr, _s, tokens = isolated
    no_auth = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=no_auth, base_url="http://127.0.0.1:9000") as unauth:
        for headers in ({}, hdr, {"Authorization": "Bearer " + tokens["gemini"]["seat_token"]}):
            assert (await unauth.get("/api/fog/state", headers=headers)).status_code == 403
        assert (
            await unauth.get("/api/fog/state", headers={"origin": "http://bad.invalid"})
        ).status_code == 403
        assert (await unauth.get("/api/health", headers={"host": "bad.invalid"})).status_code == 400
        assert (await unauth.get("/api/health", headers={"sec-fetch-site": "cross-site"})).status_code == 403
    invalid = await client.post(
        "/api/fog/submit", json={"seat": 2, "secret": "ECHO_KEY", "data": {"text": "SECRET_TEXT"}}
    )
    assert invalid.status_code == 422 and "ECHO_KEY" not in invalid.text and "SECRET_TEXT" not in invalid.text
    invalid = await client.post("/api/fog/submit", json={"turn_id": "bad", "data": {"role": "claude"}})
    assert invalid.status_code == 409 and "claude" not in invalid.text
    assert (await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})).status_code == 401
    response = await client.get("/api/fog/state")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-frame-options"] == "DENY"
    assert "script-src 'self'" in response.headers["content-security-policy"]
    for path in [
        "/.env",
        "/config.local.json",
        "/ui/../backend/engine.py",
        "/ui/%2e%2e/config.local.json",
        "/.local/replays/abc.json",
        "/openapi.json",
        "/docs",
    ]:
        assert (await client.get(path)).status_code == 404


async def test_private_communications_fog_authorized_intercepts_and_late_unlock(isolated):
    app, c, h, s, tokens = isolated
    g = s.game
    me = g.human
    other = [v for v in SEATS if v != me]
    a, b, d, e, f, j = other

    async def fog():
        res = await c.get("/api/fog/state")
        assert res.status_code == 200
        assert_private(res.json(), app.state.studio)
        return res.json()

    async def human(data):
        state = await fog()
        ack = await c.post("/api/fog/submit", json={"turn_id": state["turn"]["id"], "data": data})
        assert ack.status_code == 200
        assert_private(ack.json(), app.state.studio)

    def auto(seat, data):
        s.submit(seat, g.turns[seat].id, data, reasoning="secret_trace_" + str(seat))

    for i in range(3):
        state = await fog()
        if i == 0:
            assert_private(state, app.state.studio, check_spoken_terms=True)
        while g.stage == "opening":
            n = next(iter(g.turns))
            if n == me:
                await human({"text": "我先看看你们。"})
            else:
                auto(
                    n,
                    {
                        "text": (
                            "我是 Claude，刺杀任务是秘密。"
                            if n == a
                            else "DeepSeek 和 通义千问，GPT、MiniMax、Gemini、Kimi。"
                        ),
                    },
                )
            await fog()
        await human({"action": "eavesdrop", "target": d})
        for n, action in [
            (a, {"action": "chat", "target": b}),
            (b, {"action": "chat", "target": a}),
            (d, {"action": "letter", "text": f"公开前的黑函{i}"}),
            (e, {"action": "chat", "target": me}),
            (f, {"action": "chat", "target": d}),
            (j, {"action": "letter", "text": "匿名信二"}),
        ]:
            assert f"公开前的黑函{i}" not in str(await fog())
            auto(n, action)
        state = await fog()
        assert state["private"]["eavesdrop"] is None
        assert not state["rounds"][-1]["letters"]
        while g.stage == "chat":
            n = next(iter(g.turns))
            if n == me:
                await human({"text": "只给同场对象"})
            elif n in (f, d):
                assert (await fog())["private"]["eavesdrop"] is None
                auto(n, {"text": "可见窃听 DeepSeek" if n == d else "我的刺杀任务"})
            elif n == e:
                auto(n, {"text": "同场可见"})
            else:
                before = (await fog())["update"]
                line = g.turns[n].line
                auto(n, {"text": "LOCKED_CHAT"})
                if line < 6:
                    assert (await fog())["update"] == before
            await fog()
        state = await fog()
        wire = state["private"]["eavesdrop"]
        assert wire["target"] == d and len(wire["conversations"]) == 1
        assert len(wire["conversations"][0]["messages"]) == 6
        # Spoken claims are delivered verbatim on fog_view so the human player can counter-bluff live.
        assert "可见窃听 DeepSeek" in str(wire) and "我的刺杀任务" in str(wire)
        assert "我是 Claude，刺杀任务是秘密。" in str(state["rounds"][-1]["opening"])
        assert all(item["peer"] == e and item["room"] == 1 for item in state["private"]["chats"])
        assert {v["text"] for v in state["rounds"][-1]["letters"]} == {f"公开前的黑函{i}", "匿名信二"}
        assert all(set(line) == {"name", "text"} for line in state["rounds"][-1]["letters"])
        while g.stage == "final":
            n = next(iter(g.turns))
            if n == me:
                await human({"text": "最终投票再说。"})
            else:
                auto(n, {"text": "我重新判断过了。"})
        victim = g.seat["astra"]
        await human(ballot_for(me, victim))
        for n in other:
            assert not (await fog())["rounds"][-1]["ballots"]
            auto(n, ballot_for(n, victim))
        state = await fog()
        assert state["stage"] == "settling" and len(state["rounds"][-1]["ballots"]) == 7
        for path in ("", "/verify", "/export/md", "/export/json"):
            assert (await c.get(f"/api/replays/{g.id}" + path, headers=h)).status_code == 403
        if i < 2:
            auto(g.seat["deepseek"], {"text": "LOCKED_CACHE"})
            assert not (await fog())["private"]["chats"]
            assert (await fog())["private"]["eavesdrop"] is None
    assert not g.finished and g.stage == "guess"
    auto(g.seat["gemini"], {"target": me})
    rec = await c.get("/api/replays/" + g.id, headers=h)
    assert rec.status_code == 200 and rec.json()["result"]["precise"]
    assert (await c.get("/api/replays/" + g.id)).status_code == 403
    for word in ["LOCKED_CACHE", "LOCKED_CHAT", "secret_trace", "刺杀", *NAMES.values()]:
        assert word in rec.text
    for entry in tokens.values():
        assert entry["seat_token"] not in rec.text
    assert h["X-Studio-Key"] not in rec.text and s.fog_key not in rec.text
    assert (await c.get("/api/replays/" + g.id + "/verify", headers=h)).json()["valid"]
    assert (await c.get("/api/studio/config", headers=h)).status_code == 200
    assert len(list(app.state.studio.replays.glob("*.json"))) == 1


async def test_abort_does_not_unlock_or_reuse_tokens(isolated):
    app, c, h, s, tokens = isolated
    id = s.game.id
    cookie = c.cookies["fog"]
    assert (await c.post("/api/studio/abort", headers=h)).status_code == 200
    assert (await c.get("/api/replays/" + id, headers=h)).status_code == 404
    assert (await c.get("/api/fog/state")).status_code == 403
    new = (await c.post("/api/studio/mcp", headers=h)).json()["clients"]
    assert all(new[k]["seat_token"] != tokens[k]["seat_token"] for k in AI)
    await c.post("/api/studio/start", headers=h)
    assert (await c.get("/api/fog/state", headers={"cookie": "fog=" + cookie})).status_code == 403
    assert not app.state.studio.replays.exists()
