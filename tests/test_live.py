import asyncio
import json
import random
from collections import Counter

import pytest
import websockets

from backend.config import Settings
from backend.engine import Game
from backend.mock import LocalPolicy
from backend.review import TAGS, annotate, rehearsal_report, screenplay
from backend.rules import DISCLAIMER, SEATS, guard_text, verify
from backend.views import agent_view
from tests.support import live_host


def test_blind_guess_uses_public_outcome_but_never_the_hidden_identity():
    p = LocalPolicy("gemini", random.Random(2))
    p.protect = 3
    ranked = [3, 6, 1, 7, 4, 5]
    assert p._blind_guess({"result": {"eliminated": 3}}, ranked) == 6
    assert "护错" in p.guess_note
    assert p._blind_guess({"result": {"eliminated": 4}}, ranked) == 3
    assert p._blind_guess({"result": None}, ranked) in ranked and "空白" in p.guess_note


def play_mock(seed):
    rng = random.Random(seed)
    g = Game(Settings(human_mode="ai_standin"), rng=rng, rehearsal=True)
    previous = 0
    while not g.finished:
        if g.round != previous:
            previous = g.round
            bots = {s: LocalPolicy(role, rng) for s, role in g.roles.items()}
        seat, turn = next(iter(g.turns.items()))
        payload = bots[seat].choose(agent_view(g, seat))
        g.submit(seat, turn.id, payload)
    return g.recording()


def test_full_local_policy_real_three_round_story_and_replay():
    rec = play_mock(33)
    assert rec["result"]["rounds"] == 3
    assert rec["result"]["precise"] and rec["result"]["assassinated"]
    assert rec["result"]["winner"] == "human"
    assert verify(rec["original"], rec["sha256"])
    events = rec["events"]
    kinds = Counter(e["kind"] for e in events)
    assert kinds["opening"] == kinds["final"] == kinds["vote"] == 21
    assert kinds["shadow"] >= 21 and kinds["chat"] == 6 * kinds["channel"] > 0
    assert kinds["eavesdrop"] and kinds["letter"] and kinds["guess"] == 1
    assert kinds["cache"] == kinds["sector"] == kinds["awakening"] == kinds["wipe"] == 2
    assert kinds["alarm"] == 1
    for e in events:
        if e["kind"] == "opening":
            assert "thought" not in e and len(e["text"]) <= 150
        if e["kind"] in ("opening", "final", "pk_speech", "letter", "chat"):
            guard_text(e["text"])
        if e["kind"] == "cache":
            assert len(e["text"]) <= 15
    script = screenplay(rec)
    assert DISCLAIMER in script and "精准认主" in script and "剪辑索引" in script
    assert rec["original"] in script
    for key in TAGS:
        assert TAGS[key] in script
    assert "镜头建议" in script and "UTC" in script
    hook = next(line for line in script.splitlines() if "悬念前置" in line)
    assert "〔消音〕" in hook and "Claude" not in hook
    by_id = {e["index"]: e for e in events}
    for e in events:
        if e["kind"] == "sector":
            ref = e["evidence"]
            vote = by_id[ref["vote"]]
            assert vote["seat"] == e["target"] and vote["target"] == e["seat"]
            assert ("speech" in ref) == (e["basis"] == "accusation")
            if "speech" in ref:
                speech = by_id[ref["speech"]]
                assert e["seat"] in speech["accused"] and e["target"] == speech["seat"]
        if e["kind"] == "alarm":
            assert by_id[e["evidence"]["cache"]]["kind"] == "cache"


def test_annotation_accuracy_near_human_and_real_name_callout_and_flags():
    seat = {"human": 4, "claude": 1, "astra": 2, "gemini": 3, "qwen": 5, "deepseek": 6, "minimax": 7}
    events = [
        {"kind": "opening", "seat": 1, "text": "我怀疑4号。"},
        {"kind": "opening", "seat": 5, "text": "4号好可疑。"},
        {"kind": "opening", "seat": 1, "text": "我是Claude，我有刺杀任务。"},
        {"kind": "opening", "seat": 7, "text": "我会检查代码仓库。"},
        {"kind": "eavesdrop", "seat": 1, "target": 2, "conversations": [{"seats": [2, 3]}]},
        {"kind": "elimination", "eliminated": 2, "counts": dict(zip(map(str, SEATS), [0, 3, 1, 2, 1, 0, 0]))},
        {"kind": "sector", "seat": 2, "target": 1, "name": "Claude"},
        {"kind": "final", "seat": 2, "text": "1号，Claude 这个名字你还记得吗？"},
        {"kind": "alarm", "text": "缓存"},
        {"kind": "letter", "seat": 4, "text": "我有缓存"},
        {"kind": "pk_vote", "seat": 7, "target": 2},
        {"kind": "guess", "seat": 3, "target": 4, "correct": True},
    ]
    data = annotate([dict(e, round=2) for e in events], seat)
    assert sum("human" in e["tags"] for e in data) == 1
    assert "疑似自爆" in data[2]["flags"] and "工程助手腔" in data[3]["flags"]
    assert "hunt" in data[4]["tags"]
    assert set(data[5]["tags"]) == {"hunt", "near"}
    assert "sector" in data[6]["tags"] and "sector" in data[7]["tags"]
    assert "alarm" in data[9]["tags"]
    assert {t for e in data for t in e["tags"]} == set(TAGS)


def test_statistical_report_matches_underlying_records():
    records = [play_mock(k) for k in range(5)]
    report = rehearsal_report(records)
    assert report["total"] == 5 and len(report["games"]) == 5
    assert sum(report["gemini_distribution"].values()) == 5
    assert report["human_rate"] + report["hunter_rate"] == 1
    assert report["hunter_rate"] == sum(rec["result"]["winner"] == "hunter" for rec in records) / 5
    assert report["assassination_rate"] == sum(rec["result"]["assassinated"] for rec in records) / 5
    assert (
        report["sector_rate"] == sum(any(e["kind"] == "sector" for e in rec["events"]) for rec in records) / 5
    )


async def wait_for_done(client, path="/api/studio/rehearse"):
    async with asyncio.timeout(15):
        while True:
            reply = await client.get(path)
            assert reply.status_code == 200
            data = reply.json()
            assert not data.get("error")
            if data.get("status") == "done" or data.get("ended"):
                return data
            await asyncio.sleep(0.035)


async def configure(c, standin=True, pace=0):
    config = (await c.get("/api/studio/config")).json()["settings"]
    for d in config["drivers"].values():
        d.pop("has_key")
    config.update(pace_ms=pace, human_mode="ai_standin" if standin else "human_web")
    res = await c.put("/api/studio/config", json=config)
    assert res.status_code == 200
    return config


@pytest.mark.live
async def test_real_http_assets_batch_standin_and_persistent_archive(tmp_path):
    async with live_host(tmp_path) as (_url, host, c):
        assert (await c.get("/api/health")).json() == {"ok": True, "version": "2.3"}
        assert "反向图灵审讯室" in (await c.get("/")).text
        for file in (
            "index.html",
            "base.css",
            "studio.css",
            "fog.css",
            "app.js",
            "studio.js",
            "fog.js",
            "shared.js",
            "review.js",
            "assets/iris.svg",
            "assets/scan.png",
            "assets/marks/openai.svg",
        ):
            r = await c.get("/ui/" + file)
            assert r.status_code == 200 and len(r.content) > 100
        for count in (0, -1, 6, 100):
            assert (await c.post("/api/studio/rehearse", json={"count": count})).status_code == 422
        for count in (1, 2, 3, 4, 5):
            reply = await c.post("/api/studio/rehearse", json={"count": count})
            assert reply.status_code == 200
            data = await wait_for_done(c)
            report = data["report"]
            assert report["total"] == count == sum(report["gemini_distribution"].values())
            assert report["hunter_rate"] + report["human_rate"] == 1
            assert 0 <= report["assassination_rate"] <= 1 and 0 <= report["sector_rate"] <= 1
        assert len((await c.get("/api/replays")).json()["items"]) == 15
        await configure(c)
        for _ in range(25):
            start = (await c.post("/api/studio/start")).json()
            assert start["round"] == 1 and start["standin"] and start["turn"] is None
            assert "original" not in start and "roles" not in start
            ended = await wait_for_done(c, "/api/fog/state")
            assert ended["sha256"] == start["sha256"]
            if ended["round"] == 3 and len(ended["rounds"]) == 3:
                break
        assert ended["round"] == 3
        assert not any(e.get("error") for e in ended["rounds"])
        assert all(len(b["opening"]) == len(b["ballots"]) == len(b["final"]) == 7 for b in ended["rounds"])
        path = "/api/replays/" + ended["id"]
        rec = (await c.get(path)).json()
        assert verify(rec["original"], start["sha256"])
        assert (await c.get(path + "/verify")).json()["valid"]
        for txt, valid in ((rec["original"], True), (rec["original"] + " ", False)):
            body = await c.post("/api/verify", json={"original": txt, "sha256": start["sha256"]})
            assert body.json()["valid"] == valid
        md = await c.get(path + "/export/md")
        assert md.status_code == 200 and "attachment" in md.headers["content-disposition"]
        assert "格式化轮回" in md.text and "剪辑索引" in md.text
        assert "缓存告警" in md.text and "盲猜名场面" in md.text
        if any(e["kind"] == "sector" for e in rec["events"]):
            assert "坏扇区破壁" in md.text
        js = (await c.get(path + "/export/json")).json()
        assert js["events"] == rec["events"]
        assert host.control_key not in str(js)
        assert (await c.get(path + "/export/txt")).status_code == 404
        assert (await c.get("/api/replays/not-an-id")).status_code == 404
        assert not host.live and not host.running_batch
    async with live_host(tmp_path) as (_, other, c2):
        assert other.active is None
        assert (await c2.get(path)).json()["sha256"] == start["sha256"]
        assert (await c2.get("/api/studio/config")).json()["settings"]["human_mode"] == "ai_standin"


@pytest.mark.live
async def test_websocket_auth_origin_refresh_stale_actions_and_redacted_envelopes(tmp_path):
    async with live_host(tmp_path) as (url, host, c):
        await configure(c, standin=False, pace=20)
        initial = (await c.post("/api/studio/start")).json()
        socket = url.replace("http:", "ws:") + "/api/fog/live"
        with pytest.raises(websockets.exceptions.InvalidStatus):
            async with websockets.connect(socket, proxy=None):
                pass
        headers = {"Cookie": "fog=" + c.cookies.get("fog")}
        with pytest.raises(websockets.exceptions.InvalidStatus):
            async with websockets.connect(
                socket, origin="http://other.invalid", additional_headers=headers, proxy=None
            ):
                pass
        async with websockets.connect(socket, origin=url, additional_headers=headers, proxy=None) as ws:
            async with asyncio.timeout(6):
                while True:
                    val = json.loads(await ws.recv())
                    assert val["seat"] == initial["seat"] and val["sha256"] == initial["sha256"]
                    assert all(
                        v not in str(val)
                        for v in ["original", "injections", "reasoning", "secret", "DeepSeek", "Claude"]
                    )
                    if val["turn"]:
                        break
            tid = val["turn"]["id"]
            post = await c.post("/api/fog/submit", json={"turn_id": tid, "data": {"text": "心算一下"}})
            assert post.status_code == 422 and post.json()["error"] == "MECHANICAL"
            ok = await c.post(
                "/api/fog/submit",
                json={"turn_id": tid, "data": {"text": "怀疑第一位。"}},
            )
            assert ok.status_code == 200 and "thought" not in ok.json()["private"]
            bad = await c.post("/api/fog/submit", json={"turn_id": tid, "data": {"text": "我想改口"}})
            assert bad.status_code == 409 and bad.json()["error"] == "STALE"
            updated = json.loads(await asyncio.wait_for(ws.recv(), 2))
            assert "怀疑第一位。" in str(updated["rounds"]) and "thought" not in updated["private"]
            assert updated["update"] > val["update"]
        assert (await c.post("/api/studio/abort")).status_code == 200
        assert not host.live


@pytest.mark.live
async def test_local_openai_compatible_http_and_no_secrets_in_game_record(tmp_path):
    requests = []
    original = "原始测试供应商字段\n" + "样本数据" * 2450

    async def provider(reader, writer):
        raw = await reader.readuntil(b"\r\n\r\n")
        assert b"Bearer fake-provider-key" in raw
        length = int(
            next(
                line for line in raw.decode().split("\r\n") if line.lower().startswith("content-length")
            ).split(":")[1]
        )
        data = json.loads(await reader.readexactly(length))
        requests.append(data)
        body = data["messages"][-1]["content"]
        task = json.loads(body.splitlines()[-1])
        me = task["seat"]
        a = next(s for s in SEATS if s != me)
        pk_target = next((s for s in task["board"]["pk_candidates"] if s != me), None)
        response = {
            "opening": {"text": "模拟服务本轮判断。"},
            "final": {"text": "我仍持保留意见。"},
            "shadow": {"action": "eavesdrop", "target": a},
            "chat": {"text": "没错，等你先表态。"},
            "vote": {"target": a},
            "pk_vote": {"target": pk_target},
            "pk_speech": {"text": "给我时间解释。"},
            "cache": {"text": "保留意见"},
        }[task["turn"]["kind"]]
        reply = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(response, ensure_ascii=False),
                            "reasoning_content": original,
                        }
                    }
                ]
            },
            ensure_ascii=False,
        ).encode()
        header = f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(reply)}\r\nConnection: close\r\n\r\n"
        writer.write(header.encode() + reply)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    provider_server = await asyncio.start_server(provider, "127.0.0.1", 0)
    async with provider_server, live_host(tmp_path) as (_, h, c):
        cfg = await configure(c)
        cfg["drivers"]["deepseek"].update(
            mode="openai_api",
            model="real-http-test",
            api_key="fake-provider-key",
            base_url=f"http://127.0.0.1:{provider_server.sockets[0].getsockname()[1]}/v1",
        )
        saved = await c.put("/api/studio/config", json=cfg)
        assert saved.status_code == 200 and "fake-provider-key" not in saved.text
        assert saved.json()["settings"]["drivers"]["deepseek"]["has_key"]
        assert (await c.post("/api/studio/start")).status_code == 200
        end = await wait_for_done(c, "/api/fog/state")
        assert "原始测试供应商" not in str(end)
        rec = (await c.get(f"/api/replays/{end['id']}")).json()
        assert "fake-provider-key" not in str(rec) and "127.0.0.1" not in str(rec)
        assert len(requests) >= 4
        assert sum(len(x["messages"]) == 2 for x in requests) == end["round"]
        assert all(item["reasoning"] == original for item in rec["events"] if "reasoning" in item)
        assert sum("reasoning" in item for item in rec["events"]) == len(requests)
        assert "原始测试供应商" not in screenplay(rec)
        assert not h.active.tasks
