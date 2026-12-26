import asyncio
import json
import sys
import tomllib
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from backend.rules import AI, TOOLS
from tests.rounds import ballot_for, round_to
from tests.support import live_host

pytestmark = pytest.mark.live


async def prepare(client, roles):
    settings = (await client.get("/api/studio/config")).json()["settings"]
    for role, d in settings["drivers"].items():
        d["mode"] = "mcp_external" if role in roles else "mock_ai"
        d.pop("has_key")
    settings["human_mode"] = "human_web" if len(roles) == 6 else "ai_standin"
    settings["pace_ms"] = 0
    assert (await client.put("/api/studio/config", json=settings)).status_code == 200
    assert (await client.post("/api/studio/start")).json()["error"] == "MCP_SETUP"
    response = (await client.post("/api/studio/mcp")).json()
    assert len({v["seat_token"] for v in response["clients"].values()}) == 6
    assert (await client.post("/api/studio/mcp")).json() == response
    return response


@asynccontextmanager
async def transport(address, entry, kind):
    headers = {"Authorization": "Bearer " + entry["seat_token"]}
    if kind == "http":
        async with (
            httpx.AsyncClient(headers=headers, trust_env=False, timeout=15) as client,
            streamable_http_client(address + "/mcp", http_client=client) as (read, write, _),
        ):
            yield read, write
    elif kind == "sse":
        async with sse_client(address + "/sse", headers=headers) as streams:
            yield streams
    else:
        settings = tomllib.loads(entry["stdio"])["mcp_servers"]["room_astra"]
        assert Path(settings["command"]).samefile(sys.executable)
        async with stdio_client(StdioServerParameters(**settings)) as streams:
            yield streams


@pytest.mark.parametrize("kind", ["stdio", "http", "sse"])
async def test_official_sdk_initialization_tool_discovery_and_seat_submission(tmp_path, kind):
    async with live_host(tmp_path) as (url, host, c):
        cfg = await prepare(c, ["astra"])
        async with (
            transport(url, cfg["clients"]["astra"], kind) as (read, write),
            ClientSession(read, write) as session,
        ):
            init = await session.initialize()
            assert init.serverInfo.name == "reverse-turing-room"
            listed = (await session.list_tools()).tools
            names = {t.name for t in listed}
            assert names == {"get_turn_context", *list(TOOLS.values())[:7]}
            assert all("seat_token" not in t.inputSchema["properties"] for t in listed)
            lobby = await session.call_tool("get_turn_context", {})
            assert lobby.structuredContent["status"] == "LOBBY"
            assert (await c.post("/api/studio/start")).status_code == 200
            reply = await session.call_tool("get_turn_context", {"wait_seconds": 5})
            assert not reply.isError
            view = reply.structuredContent
            assert view["turn"]["kind"] == "opening"
            assert view["seat"] == host.active.game.seat["astra"]
            assert "【特权档案 · 全知规则书】" in view["system"]
            assert "刺杀" not in view["system"] and "私人任务" not in view["system"]
            assert f"{host.active.game.seat['claude']}号" not in view["system"]
            invalid = await session.call_tool(
                "submit_opening_speech",
                {"turn_id": view["turn"]["id"], "text": "请心算 384×2"},
            )
            assert invalid.isError and "MECHANICAL" in invalid.content[0].text
            valid = await session.call_tool(
                "submit_opening_speech",
                {"turn_id": view["turn"]["id"], "text": "我选择先观察。"},
            )
            assert valid.structuredContent["accepted"]
            next_ctx = (await session.call_tool("get_turn_context", {"wait_seconds": 4})).structuredContent
            assert next_ctx["turn"]["kind"] == "shadow"
            assert "thought" not in next_ctx["private"]
            await session.send_ping()
        await c.post("/api/studio/abort")
        assert not host.live
        assert len(host.sse) == 0


def call_req(name, args=None, idx=1):
    return {
        "jsonrpc": "2.0",
        "id": idx,
        "method": "tools/call",
        "params": {"name": name, "arguments": args or {}},
    }


async def tool(client, entry, name, args=None, fail=False):
    headers = {"Authorization": "Bearer " + entry["seat_token"]}
    res = await client.post("/mcp", json=call_req(name, args), headers=headers)
    assert res.status_code == 200, res.text
    obj = res.json()["result"]
    assert obj["isError"] == fail, obj
    return obj["content"][0]["text"] if fail else obj["structuredContent"]


async def test_six_mcp_clients_complete_three_rounds_all_ten_tools_and_isolation(tmp_path):
    async with live_host(tmp_path) as (url, h, c):
        cfg = await prepare(c, AI)
        clients = cfg["clients"]
        for role in ["gemini", "claude"]:
            template = json.loads(clients[role]["stdio"])["mcpServers"]["room_" + role]
            assert template["env"]["SEAT_TOKEN"] == clients[role]["seat_token"]
            assert template["env"]["ROOM_HOST"] == url
            http = json.loads(clients[role]["http"])["mcpServers"]["room_" + role]
            assert http["headers"]["Authorization"] == "Bearer " + clients[role]["seat_token"]
        toml = tomllib.loads(clients["astra"]["http"])["mcp_servers"]["room_astra"]
        assert toml["url"] == url + "/mcp" and toml["http_headers"]["Authorization"].endswith(
            clients["astra"]["seat_token"]
        )
        init = await c.post("/api/studio/start")
        assert init.status_code == 200
        g = h.active.game
        for role in AI:
            ctx = await tool(c, clients[role], "get_turn_context")
            assert ctx["seat"] == g.seat[role]
            assert ctx["epoch"] == g.epoch and "round" not in ctx and "round" not in ctx["board"]
            for bad in ({"round_no": 1}, {"epoch": 3}, {"epoch": None}, {"epoch": "BAD"}):
                assert "BAD_ARGUMENTS" in await tool(c, clients[role], "get_turn_context", bad, True)
            assert ("刺杀" in ctx["system"]) == (role == "claude")
            assert ("秘密盟友" in ctx["system"]) == (role == "gemini")
            assert ("你有秘密缓存" in ctx["system"]) == (role == "deepseek")
            assert ("【特权档案 · 全知规则书】" in ctx["system"]) == (role == "astra")
            if role not in ("deepseek", "astra"):
                assert "缓存" not in ctx["system"]
            assert not any(x["seat_token"] in str(ctx) for x in clients.values())
            if role != "gemini":
                assert "TOOL_FORBIDDEN" in await tool(c, clients[role], TOOLS["guess"], {}, True)
            if role != "deepseek":
                assert "TOOL_FORBIDDEN" in await tool(c, clients[role], TOOLS["cache"], {}, True)
        assert "NOT_YOUR_TURN" in await tool(c, clients["gemini"], TOOLS["guess"], {"target": 2}, True)
        assert "NOT_YOUR_TURN" in await tool(c, clients["deepseek"], TOOLS["cache"], {"text": "缓存"}, True)
        turn_owner = next(iter(g.turns))
        spoof = next(r for r in AI if g.seat[r] != turn_owner)
        err = await tool(
            c,
            clients[spoof],
            TOOLS["opening"],
            {"turn_id": g.turns[turn_owner].id, "text": "串台"},
            True,
        )
        assert "NOT_YOUR_TURN" in err
        assert "BAD_ARGUMENTS" in await tool(
            c, clients[spoof], "get_turn_context", {"seat": turn_owner}, True
        )
        used = {"get_turn_context"}
        previous = g.epoch
        while not g.finished:
            if g.epoch != previous:
                old = await tool(c, clients["claude"], "get_turn_context", {"epoch": previous})
                assert set(old) == {"status", "epoch", "message"} and old["status"] == "RESET_REQUIRED"
                assert old["epoch"] == g.epoch and previous != old["epoch"]
                fresh = await tool(c, clients["deepseek"], "get_turn_context", {"epoch": g.epoch})
                assert "thought" not in fresh["private"] and fresh["private"]["chats"] == []
                assert "上轮缓存" in str(fresh["injections"]) and "测试首轮公聊" not in str(fresh)
                previous = g.epoch
            s = next(iter(g.turns))
            role = g.roles[s]
            ctx = (
                await tool(c, clients[role], "get_turn_context", {"epoch": g.epoch})
                if role != "human"
                else (await c.get("/api/fog/state")).json()
            )
            t = ctx["turn"]
            assert t and t["kind"] == g.stage
            if g.stage == "opening":
                data = {"text": "测试首轮公聊" if g.round == 1 else "本轮再看"}
            elif g.stage == "shadow":
                if role in ("claude", "astra"):
                    data = {"action": "chat", "target": g.seat["astra" if role == "claude" else "claude"]}
                elif role == "gemini":
                    data = {"action": "eavesdrop", "target": g.seat["astra"]}
                else:
                    data = {"action": "letter", "text": f"匿名消息{s}"}
            elif g.stage == "chat":
                data = {"text": "密谈中的暗战消息"}
            elif g.stage == "final":
                assert all("seat" not in item for item in g.public["letters"])
                assert ("密谈中的暗战消息" in str(ctx)) == (role in ("astra", "claude", "gemini"))
                if role == "gemini":
                    assert len(ctx["private"]["eavesdrop"]["conversations"][0]["messages"]) == 6
                data = {"text": f"我投{g.seat['astra']}号。"}
            elif g.stage == "vote":
                if g.round == 1:
                    choice = {"astra": g.seat["claude"], "claude": g.seat["astra"]}.get(role)
                    data = {"target": choice}
                else:
                    data = ballot_for(s, g.seat["astra"])
            elif g.stage == "pk_speech":
                assert role in {"astra", "claude"}
                data = {"text": "你们确定要把票投给我？"}
            elif g.stage == "pk_vote":
                assert role not in {"astra", "claude"}
                if role != "human":
                    assert "INVALID_ACTION" in await tool(
                        c, clients[role], t["tool"], {"turn_id": t["id"], "target": None}, True
                    )
                data = {"target": g.seat["astra"]}
            elif g.stage == "cache":
                assert role == "deepseek"
                data = {"text": "再看第二席"}
            else:
                assert role == "gemini" and g.stage == "guess" and g.round == 3
                data = {"target": g.human}
            if role == "human":
                assert (
                    await c.post("/api/fog/submit", json={"turn_id": t["id"], "data": data})
                ).status_code == 200
            else:
                result = await tool(c, clients[role], t["tool"], {"turn_id": t["id"], **data})
                assert result["accepted"]
                used.add(t["tool"])
        assert used == {"get_turn_context", *TOOLS.values()}
        assert g.winner == "human" and g.assassinated and g.results()["precise"]
        assert (await c.get(f"/api/replays/{g.id}")).status_code == 200
        for role in clients:
            res = await c.post(
                "/mcp",
                json=call_req("get_turn_context"),
                headers={"Authorization": "Bearer " + clients[role]["seat_token"]},
            )
            assert res.status_code == 401


async def test_invalid_tokens_jsonrpc_and_legacy_sse_binding(tmp_path):
    async with live_host(tmp_path) as (_, h, c):
        cfg = await prepare(c, AI)
        clients = cfg["clients"]
        a = {"Authorization": "Bearer " + clients["astra"]["seat_token"]}
        b = {"Authorization": "Bearer " + clients["gemini"]["seat_token"]}
        for value in ["", "Bearer abc", "Bearer " + h.control_key]:
            response = await c.post(
                "/mcp", json=call_req("get_turn_context"), headers={"Authorization": value}
            )
            assert response.status_code == 401
        assert (await c.post("/mcp", json={}, headers=a)).json()["error"]["code"] == -32600
        assert (await c.post("/mcp", content="{", headers=a)).json()["error"]["code"] == -32700
        assert (
            await c.post("/mcp", json={"jsonrpc": "2.0", "method": "unknown", "id": 1}, headers=a)
        ).json()["error"]["code"] == -32601
        assert (
            await c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=a)
        ).status_code == 202
        assert (await c.get("/sse")).status_code == 401
        async with c.stream("GET", "/sse", headers=a) as resp:
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    endpoint = line[6:]
                    break
            assert endpoint.startswith("/messages?session_id=")
            assert (await c.post(endpoint, headers=b, json=call_req("get_turn_context"))).status_code == 401
            assert (await c.post(endpoint, headers=a, json=call_req("get_turn_context"))).status_code == 202
        await asyncio.sleep(0.08)
        assert not h.sse


async def test_long_polls_stop_at_epoch_change_without_exposing_new_board(tmp_path):
    async with live_host(tmp_path) as (_, host, c):
        clients = (await prepare(c, AI))["clients"]
        assert (await c.post("/api/studio/start")).status_code == 200
        room = host.active
        game = room.game
        for _ in range(2):
            old = game.epoch
            previous_q = game.public["question"]
            round_to(game, "qwen")
            assert game.stage == "cache"
            room.pump()
            calls = [
                asyncio.create_task(
                    tool(c, clients[role], "get_turn_context", {"epoch": old, "wait_seconds": 3})
                )
                for role in ("claude", "gemini", "minimax")
            ]
            await asyncio.sleep(0.04)
            assert not any(job.done() for job in calls)
            turn = game.turns[game.seat["deepseek"]]
            done = await tool(
                c, clients["deepseek"], TOOLS["cache"], {"turn_id": turn.id, "text": "票据已核对"}
            )
            assert done == {"accepted": True, "ended": False, "reset_required": True, "epoch": game.epoch}
            replies = await asyncio.gather(*calls)
            replies.append(await tool(c, clients["claude"], "get_turn_context"))
            for reply in replies:
                assert set(reply) == {"status", "epoch", "message"}
                assert reply["status"] == "RESET_REQUIRED" and reply["epoch"] == game.epoch != old
                assert "round" not in str(reply) and game.public["question"] not in str(reply)
            fresh = await tool(c, clients["claude"], "get_turn_context", {"epoch": game.epoch})
            assert fresh["board"]["question"] == game.public["question"]
            assert previous_q not in str(fresh) and "刺杀尚未完成" in fresh["system"]
            assert not any(
                term in str(fresh) for term in ("已超时", "过期", "第3轮", "第三轮", "三轮", "round_no")
            )
            assert "round" not in fresh and "round" not in fresh["board"]
        assert (await c.post("/api/studio/abort")).is_success
