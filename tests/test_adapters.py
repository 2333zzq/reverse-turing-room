import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from backend.adapters import (
    CLIAdapter,
    Decision,
    DriverError,
    MockAdapter,
    OpenAIAdapter,
    SeatAdapter,
    WaitingAdapter,
    _build_cli_command,
    _check_parents,
    _effective_cli_model,
    _effective_effort,
    _environment,
    _parse_cli_output,
    _task,
    make_adapter,
    parse_answer,
)
from backend.config import CLI_PRESETS, ConfigStore, Driver, Settings, cli_status, resolve_cli
from backend.engine import Game
from backend.host import Session, Studio
from backend.rules import RuleError
from backend.views import agent_view


def context():
    g = Game(Settings())
    return agent_view(g, next(iter(g.turns)))


@pytest.mark.parametrize(
    "text",
    [
        '{"text":"原样"}',
        '答复如下\n\x60\x60\x60json\n{"text":"原样"}\n\x60\x60\x60',
        '\n {"text":"原样"} \n',
        '<think>几行说明</think>{"text":"原样"}',
    ],
)
def test_json_wrappers(text):
    payload, hidden = parse_answer(text)
    assert payload == {"text": "原样"}
    if "<think>" in text:
        assert hidden == "几行说明"


@pytest.mark.parametrize(
    "text",
    [
        "",
        None,
        "[]",
        "{'text':'non-json'}",
        "[{}]",
        "{}{}",
        "{bad}",
        '{"a":1,"a":2}',
        '{"x":NaN}',
        '<think>{"text":"unclosed"}',
        '{"x":"\\ud800"}',
        'before {"text": true} after {"text":true}',
    ],
)
def test_strict_json_errors(text):
    with pytest.raises(DriverError, match="BAD_JSON"):
        parse_answer(text)


async def test_openai_transcript_capture_raw_and_wipe():
    seen = []
    original = "原始供应商返回\n" + "中文思考字段。" * 1200

    async def handler(req):
        assert req.url.path == "/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer local-test-key"
        data = json.loads(req.content)
        assert not data["stream"]
        seen.append(data)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "reasoning_content": original,
                            "content": '\x60\x60\x60json\n{"text":"公开回应"}\n\x60\x60\x60',
                        }
                    }
                ]
            },
        )

    driver = OpenAIAdapter(
        Driver(
            mode="openai_api",
            base_url="https://provider.example/v1/",
            model="mock-gpt",
            api_key="local-test-key",
        ),
        httpx.MockTransport(handler),
    )
    ctx = context()
    decision = await driver.act(ctx)
    assert decision.reasoning == original and decision.payload == {"text": "公开回应"}
    assert seen[0]["reasoning_effort"] == "max"
    assert len(seen[0]["messages"]) == 2 and ctx["turn"]["id"] not in str(seen[0])
    assert all("local-test-key" not in str(s) for s in seen)
    await driver.act(ctx, "请重写")
    assert len(seen[1]["messages"]) == 4
    assert seen[1]["messages"][2]["role"] == "assistant"
    assert "请重写" in seen[1]["messages"][-1]["content"]
    assert original not in str(seen[1]["messages"])
    driver.clear()
    assert driver.messages == []
    await driver.act(ctx)
    assert len(seen[2]["messages"]) == 2
    plain = OpenAIAdapter(
        Driver(
            mode="openai_api",
            base_url="https://provider.example/v1/",
            model="mock-gpt",
            api_key="local-test-key",
            reasoning_effort="",
        ),
        httpx.MockTransport(handler),
    )
    await plain.act(ctx)
    assert "reasoning_effort" not in seen[3]


@pytest.mark.parametrize(
    "response,code",
    [
        (401, "PROVIDER_AUTH"),
        (403, "PROVIDER_AUTH"),
        (404, "PROVIDER_ERROR"),
        (429, "PROVIDER_BUSY"),
        (500, "PROVIDER_ERROR"),
        (307, "PROVIDER_ERROR"),
        (200, "BAD_JSON"),
        ("network", "PROVIDER_OFFLINE"),
        ("timeout", "PROVIDER_TIMEOUT"),
    ],
)
async def test_error_bodies_never_reach_players(response, code):
    async def handler(req):
        if response == "network":
            raise httpx.ConnectError("私密网络路径")
        if response == "timeout":
            raise httpx.ReadTimeout("私密请求体")
        return httpx.Response(response, text="私密模型输出 sk-secret-123")

    driver = OpenAIAdapter(
        Driver(base_url="https://invalid.example/chat/completions", api_key="secret"),
        httpx.MockTransport(handler),
    )
    with pytest.raises(DriverError) as item:
        await driver.act(context())
    assert str(item.value) == code


@pytest.mark.parametrize("key", ["reasoning", "reasoning_details", "thinking"])
async def test_provider_variations(key):
    async def handler(req):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            key: [{"part": "史料"}],
                            "content": [{"type": "text", "text": '{"text":"句子"}'}],
                        }
                    }
                ]
            },
        )

    driver = OpenAIAdapter(Driver(base_url="https://unit.example"), httpx.MockTransport(handler))
    reply = await driver.act(context())
    assert reply.payload["text"] == "句子" and reply.reasoning == [{"part": "史料"}]


async def test_provider_multiple_raw_fields_all_retained_only_for_review():
    part = {"type": "thinking", "thinking": "分段附言"}
    msg = {
        "reasoning_content": "甲" * 1600,
        "reasoning_details": [{"memo": "乙"}],
        "content": [part, {"type": "text", "text": '<think>丙</think>{"text":"结论"}'}],
    }

    def provider(req):
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    d = OpenAIAdapter(Driver(base_url="https://unit.example"), httpx.MockTransport(provider))
    result = await d.act(context())
    assert result.reasoning == {
        "inline": "丙",
        "provider": {
            "reasoning_content": "甲" * 1600,
            "reasoning_details": [{"memo": "乙"}],
            "content_blocks": [part],
        },
    }
    assert "甲" * 10 not in str(d.messages) and "分段附言" not in str(d.messages)


def test_cli_and_api_secret_storage_has_independent_scopes(tmp_path):
    store = ConfigStore(tmp_path)
    config = store.current.public_config()
    config["drivers"]["deepseek"].update(api_key="api-test-only", cli_key="cli-test-only")
    store.update(config)
    d = store.current.public_config()["drivers"]["deepseek"]
    assert d["has_key"] and d["has_cli_key"] and "test-only" not in str(d)
    config = store.current.public_config()
    config["drivers"]["deepseek"].update(mode="headless_cli", cli="gemini")
    store.update(config)
    fresh = ConfigStore(tmp_path).current.drivers["deepseek"]
    assert not fresh.cli_key and fresh.api_key == "api-test-only"
    config = store.current.public_config()
    config["drivers"]["deepseek"].update(api_key="__CLEAR__", cli_key="updated")
    store.update(config)
    assert not store.current.drivers["deepseek"].api_key
    assert store.current.drivers["deepseek"].cli_key == "updated"


def test_cli_presence_preflight_happens_before_drawing_seats(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.config.shutil.which", lambda _: None)
    monkeypatch.setenv("GEMINI_API_KEY", "a-test-credential")
    status = cli_status()
    assert "a-test-credential" not in str(status)
    assert status["gemini"] == {"available": False, "env_configured": True}
    h = Studio(tmp_path)
    h.config.current.drivers["gemini"].mode = "headless_cli"
    with pytest.raises(RuleError, match="CLI_MISSING"):
        h.start()
    assert not h.active


def test_codex_search_prefers_path_then_registered_windows_package(monkeypatch):
    monkeypatch.setattr("backend.config.shutil.which", lambda _: "installed")
    monkeypatch.setattr("backend.config._windows_codex", lambda: "bundled")
    assert resolve_cli("codex") == "installed"
    monkeypatch.setattr("backend.config.shutil.which", lambda _: None)
    assert resolve_cli("codex") == "bundled"
    assert resolve_cli("gemini") is None


async def test_cli_empty_directory_env_and_same_round_history(monkeypatch):
    # Real child process, not a simulated subprocess API. It never calls a vendor.
    probe = """
import os,sys,json,pathlib
data=sys.stdin.buffer.read().decode("utf-8")
body=json.loads(data.split("\\n",1)[1])
r={"work":os.getcwd(),"work_empty":not os.listdir("."),"home":os.environ["HOME"],
   "root":os.environ["USERPROFILE"],"memory":len(body),"last":body[-1]["role"],
   "secret":os.getenv("UNRELATED_SECRET"),"env_api":bool(os.getenv("CODEX_API_KEY")),
   "others":any(os.getenv(k) for k in ("ANTHROPIC_API_KEY","GEMINI_API_KEY","SEAT_TOKEN","NODE_OPTIONS"))}
print(json.dumps(r))
"""
    monkeypatch.setenv("UNRELATED_SECRET", "forbidden")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not_this_role")
    monkeypatch.setenv("SEAT_TOKEN", "no_access")
    monkeypatch.setitem(CLI_PRESETS, "codex", [sys.executable, "-I", "-c", probe])
    d = CLIAdapter(Driver(mode="headless_cli", cli="codex", cli_key="test-key"))
    ctx = context()
    one = (await d.act(ctx)).payload
    two = (await d.act(ctx)).payload
    assert one["memory"] == 2 and two["memory"] == 4
    assert one["work"] != two["work"] and one["work_empty"] and two["work_empty"]
    assert one["home"] == one["root"] != str(Path.home())
    assert not Path(one["work"]).exists() and not Path(one["home"]).exists()
    assert not one["secret"] and one["env_api"] and not one["others"]
    assert one["last"] == "user"
    d.clear()
    assert (await d.act(ctx)).payload["memory"] == 2


async def test_cli_timeout_and_errors(monkeypatch):
    d = CLIAdapter(Driver(mode="headless_cli", cli="codex"))
    monkeypatch.setitem(CLI_PRESETS, "codex", ["nonexistent-room-test-command"])
    with pytest.raises(DriverError, match="CLI_MISSING"):
        await d.act(context())
    monkeypatch.setitem(
        CLI_PRESETS, "codex", [sys.executable, "-c", "import sys;sys.stderr.write('sensitive');sys.exit(1)"]
    )
    with pytest.raises(DriverError, match="^CLI_FAILED$"):
        await d.act(context())
    monkeypatch.setitem(CLI_PRESETS, "codex", [sys.executable, "-c", "import time;time.sleep(12)"])
    d.cfg.timeout = 0.28
    async with asyncio.timeout(4):
        with pytest.raises(DriverError, match="^CLI_TIMEOUT$"):
            await d.act(context())


def test_context_file_in_ancestor_is_blocked(tmp_path):
    (tmp_path / "AGENTS.md").write_text("contamination", encoding="utf-8")
    with pytest.raises(DriverError, match="CLI_CONTEXT"):
        _check_parents(tmp_path / "sub" / "empty")


def test_subscription_cli_command_builder_env_and_parsers(tmp_path, monkeypatch):
    out = tmp_path / "reply.txt"
    codex_cmd, codex_in, codex_parser = _build_cli_command(
        Driver(mode="headless_cli", cli="codex", cli_auth="subscription", cli_model="gpt-6.3-astra", reasoning_effort="max"),
        "hello",
        out,
    )
    assert codex_parser == "codex_json" and codex_in == b"hello"
    assert "-m" in codex_cmd and "gpt-6.3-astra" in codex_cmd
    assert 'model_reasoning_effort="max"' in codex_cmd and "--json" in codex_cmd

    claude_cmd, claude_in, claude_parser = _build_cli_command(
        Driver(mode="headless_cli", cli="claude", cli_auth="subscription", cli_model="opus", reasoning_effort="max"),
        "hello",
        out,
    )
    assert claude_parser == "claude_stream_json" and claude_in == b"hello"
    assert "--bare" not in claude_cmd and "--strict-mcp-config" in claude_cmd
    assert "--verbose" in claude_cmd and "stream-json" in claude_cmd and "--settings" in claude_cmd
    assert "--model" in claude_cmd and "opus" in claude_cmd and "--effort" in claude_cmd

    agy_cmd, agy_in, agy_parser = _build_cli_command(
        Driver(mode="headless_cli", cli="agy", cli_auth="subscription", cli_model="gemini-4-neon-xhigh", reasoning_effort="xhigh"),
        "hello",
        out,
    )
    assert agy_parser == "agy_json" and agy_in == b""
    assert "--model" in agy_cmd and "gemini-4-neon-xhigh" in agy_cmd and "--effort" not in agy_cmd
    assert "--print" in agy_cmd and "hello" in agy_cmd and "--mode" in agy_cmd

    agy_base_cmd, _, _ = _build_cli_command(
        Driver(mode="headless_cli", cli="agy", cli_auth="subscription", cli_model="gemini-4-neon", reasoning_effort="high"),
        "hello",
        out,
    )
    assert "--effort" in agy_base_cmd and "high" in agy_base_cmd

    out.write_text('{"text":"codex回复"}', encoding="utf-8")
    codex_stdout = "\n".join(
        [
            json.dumps({"type": "item.completed", "item": {"type": "reasoning", "text": "内部推演"}}),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": '{"text":"fallback"}'}}),
        ]
    )
    assert _parse_cli_output("codex_json", codex_stdout, out) == ('{"text":"codex回复"}', "内部推演")
    assert _parse_cli_output("agy_json", json.dumps({"status": "SUCCESS", "response": '{"text":"neon"}'}), out) == (
        '{"text":"neon"}',
        None,
    )
    with pytest.raises(DriverError, match="CLI_FAILED"):
        _parse_cli_output("agy_json", json.dumps({"status": "ERROR"}), out)
    assert _parse_cli_output(
        "claude_json", json.dumps({"result": '{"text":"opus"}', "thinking": "暗杀计划", "is_error": False}), out
    ) == ('{"text":"opus"}', "暗杀计划")
    claude_stream = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init"}),
            json.dumps(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            {"type": "thinking", "thinking": "先盯住 2 号 Astra 的刺杀窗口。"},
                            {"type": "text", "text": '{"text":"opus"}'},
                        ]
                    },
                }
            ),
            json.dumps({"type": "result", "is_error": False, "result": '{"text":"opus"}'}),
        ]
    )
    assert _parse_cli_output("claude_stream_json", claude_stream, out) == (
        '{"text":"opus"}',
        "先盯住 2 号 Astra 的刺杀窗口。",
    )
    with pytest.raises(DriverError, match="CLI_FAILED"):
        _parse_cli_output("claude_stream_json", json.dumps({"type": "result", "is_error": True}), out)
    with pytest.raises(DriverError, match="CLI_FAILED"):
        _parse_cli_output("claude_json", json.dumps({"is_error": True, "result": "Not logged in"}), out)

    monkeypatch.setenv("OPENAI_API_KEY", "leak-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "leak-anthropic")
    monkeypatch.setenv("SEAT_TOKEN", "leak-token")
    env = _environment(tmp_path, Driver(mode="headless_cli", cli="gemini", cli_auth="subscription"))
    assert "OPENAI_API_KEY" not in env and "ANTHROPIC_API_KEY" not in env and "SEAT_TOKEN" not in env
    assert env["GEMINI_CLI_TRUST_WORKSPACE"] == "true"
    assert Path(env["TMP"]).parent == tmp_path

    # Smart phase-aware speedup: max/xhigh steps down to high ONLY during shadow & chat when enabled.
    max_drv = Driver(mode="headless_cli", cli="agy", cli_auth="subscription", cli_model="gemini-4-neon-xhigh", reasoning_effort="max")
    assert _effective_effort(max_drv, "opening", True) == "max"
    assert _effective_effort(max_drv, "final", True) == "max"
    assert _effective_effort(max_drv, "vote", True) == "max"
    assert _effective_effort(max_drv, "shadow", True) == "high"
    assert _effective_effort(max_drv, "chat", True) == "high"
    assert _effective_effort(max_drv, "chat", False) == "max"
    assert _effective_cli_model(max_drv, "opening", True) == "gemini-4-neon-xhigh"
    assert _effective_cli_model(max_drv, "chat", True) == "gemini-4-neon-high"
    assert _effective_cli_model(max_drv, "shadow", True) == "gemini-4-neon-high"
    assert _effective_cli_model(max_drv, "chat", False) == "gemini-4-neon-xhigh"
    assert "【字数硬红线】" in _task(context(), "") and "不含标点与空格" in _task(context(), "")
    assert "_thought" in _task(context(), "", inline_think=True)
    assert parse_answer('{"_thought":"怀疑2号","text":"不按"}') == ({"text": "不按"}, "怀疑2号")
    assert Driver().timeout == 1200
    assert Driver(timeout=0).timeout == 0
    assert Driver(timeout=3600).timeout == 3600
    with pytest.raises(ValueError):
        Driver(timeout=3)


def test_factories_are_independent_between_seats():
    cfg = Settings()
    for role, mode, cls in [
        ("astra", "headless_cli", CLIAdapter),
        ("claude", "mcp_external", WaitingAdapter),
        ("deepseek", "openai_api", OpenAIAdapter),
        ("qwen", "mock_ai", MockAdapter),
    ]:
        cfg.drivers[role].mode = mode
        assert isinstance(make_adapter(role, cfg), cls)
    assert not make_adapter("human", cfg).automatic
    cfg.human_mode = "ai_standin"
    assert isinstance(make_adapter("human", cfg), MockAdapter)


async def test_scheduler_retries_rule_violations_and_resets_all_contexts():
    cfg = Settings(pace_ms=0, human_mode="ai_standin")
    g = Game(cfg)
    created = []

    class DriverProbe(SeatAdapter):
        def __init__(self, role):
            self.role = role
            self.n = g.round
            self.epoch = g.epoch
            self.cleared = False
            self.calls = []
            created.append(self)

        def clear(self):
            self.cleared = True

        async def act(self, ctx, correction=""):
            assert not self.cleared
            self.calls.append((ctx, correction))
            k = ctx["turn"]["kind"]
            if k == "opening":
                if not correction:
                    return Decision({"text": "请背诵冷门知识"})
                return Decision({"text": f"专属轮次{self.n}标记"}, "返回记录" * 150)
            if k == "shadow":
                return Decision({"action": "letter", "text": "黑函"})
            if k == "final":
                return Decision({"text": "我坚持判断"})
            if k == "vote":
                from tests.rounds import ballot_for

                return Decision(ballot_for(ctx["seat"], g.seat["astra"]))
            if k == "cache":
                return Decision({"text": "单一缓存"})
            if k == "guess":
                return Decision({"target": g.human})
            raise AssertionError(k)

    archive = []
    session = Session(g, on_complete=archive.append, factory=lambda role, cfg: DriverProbe(role))
    session.pump()
    await asyncio.wait_for(session.done.wait(), 4)
    assert len(created) == 21 and all(d.cleared for d in created)
    assert len(archive) == 1 and g.winner == "human"
    for d in created:
        assert len(d.calls) >= 5
        assert "机械考题" in d.calls[1][1]
        assert f"专属轮次{d.n - 1}标记" not in str(d.calls)
        assert d.calls[0][0]["epoch"] == d.epoch and "round" not in d.calls[0][0]
    assert "返回记录" * 150 in str(archive)
    assert not session.tasks
    await session.stop()


async def test_scheduler_pauses_without_fabricating_and_can_retry():
    class Broken(SeatAdapter):
        async def act(self, context, correction=""):
            raise RuntimeError("fatal SECRET payload must not appear")

    cfg = Settings(pace_ms=0, human_mode="ai_standin")
    g = Game(cfg)
    s = Session(g, on_complete=lambda _: None, factory=lambda *_: Broken())
    s.pump()
    await asyncio.wait_for(s.changed.wait(), 1)
    assert s.view()["error"] == "DRIVER_FAILED"
    assert not s.game.public["opening"]
    assert "SECRET" not in str(s.view())
    s.factory = make_adapter
    s.adapters = {n: MockAdapter(role) for n, role in g.roles.items()}
    s.retry()
    await asyncio.wait_for(s.done.wait(), 4)
    assert s.view()["ended"] and not s.errors
    await s.stop()


def test_config_secret_persistence_redaction_and_cross_endpoint_safety(tmp_path):
    store = ConfigStore(tmp_path)
    data = store.current.model_dump()
    data["drivers"]["deepseek"].update(mode="openai_api", api_key="unit-test-secret")
    store.update(data)
    assert "unit-test-secret" not in str(store.current.public_config())
    assert "unit-test-secret" not in repr(store.current)
    assert ConfigStore(tmp_path).current.drivers["deepseek"].api_key == "unit-test-secret"
    data["drivers"]["deepseek"]["api_key"] = ""
    store.update(data)
    assert store.current.drivers["deepseek"].api_key == "unit-test-secret"
    data["drivers"]["deepseek"]["base_url"] = "https://new-provider.example/v1"
    store.update(data)
    assert store.current.drivers["deepseek"].api_key == ""
    if os.name != "nt":
        assert os.stat(store.path).st_mode & 0o077 == 0


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example",
        "ftp://net.example",
        "file:///etc/config",
        "https://user:key@0.0.0.0/v1",
        "https://provider.example?key=a",
        "https://host:99999/v1",
    ],
)
def test_config_base_url_restrictions(url):
    with pytest.raises(ValueError):
        Driver(base_url=url)
