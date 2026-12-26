"""MCP JSON-RPC server and isolated stdio bridge. No token or seat selector in tool arguments."""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

INFO = {"name": "reverse-turing-room", "version": "2.3.0"}


def stdio():
    """Relay JSON lines unmodified to the host. stdout is strictly protocol traffic."""
    url = os.getenv("ROOM_HOST", "http://127.0.0.1:8722").rstrip("/")
    token = os.getenv("SEAT_TOKEN", "")
    parsed = urlsplit(url)
    if (
        not token
        or parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost", "::1")
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path
    ):
        print("MCP_CONFIG", file=sys.stderr)
        return 2
    with httpx.Client(
        timeout=35,
        trust_env=False,
        follow_redirects=False,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"},
    ) as client:
        for line in sys.stdin.buffer:
            req = {}
            try:
                req = json.loads(line)
                res = client.post(url + "/mcp", json=req)
                if res.status_code == 202:
                    continue
                res.raise_for_status()
                result = res.json()
            except (httpx.HTTPError, ValueError, TypeError, RecursionError, OSError):
                if isinstance(req, dict) and "id" not in req and "method" in req:
                    continue
                result = {
                    "jsonrpc": "2.0",
                    "id": req.get("id") if isinstance(req, dict) else None,
                    "error": {"code": -32001, "message": "HOST_OR_TOKEN_UNAVAILABLE"},
                }
            sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8"))
            sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(stdio())


from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .config import ROOT, Settings
from .host import Studio
from .rules import LIMIT_FIELDS, SCHEMAS, TOOLS, RuleError, canonical, raw_char_cap
from .views import agent_view

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05", "2024-10-07")
HINT = (
    "你是独立游戏席位。先调用 get_turn_context。仅在 turn 非空时调用该 turn.tool，"
    "传入 turn.id 作为 turn_id。未轮到时可传 wait_seconds=15 等待。"
    "初次连接可省略 epoch。收到 RESET_REQUIRED 立即停止，由操作员新建空白对话，关闭记忆与历史引用，"
    "在新对话中携带返回的 epoch。禁止转述旧消息。"
)
DESCRIPTIONS = {
    "opening": "提交开场公聊，仅 text，最多 {opening_char_limit} 字（不含标点与空格）。",
    "shadow": "三选一。chat 加密私聊或 eavesdrop 信道窃听，仅填 target。letter 仅填 text，最多 {letter_char_limit} 字（不含标点与空格）。",
    "chat": "回复正在进行的加密私聊（仅一句，最多 {chat_char_limit} 字，不含标点与空格）；第 2 句起也可传 decline=true 拒绝回答并立刻挂断频道。",
    "final": "提交终极公聊，最多 {final_char_limit} 字（不含标点与空格）。",
    "vote": "初投选一个其他席位，明确弃票须填 target 为 null。",
    "pk_speech": "台上候选人绝命拉票，最多 {final_char_limit} 字（不含标点与空格）。",
    "pk_vote": "仅限指定投票席。必填 pk_candidates 中非本人的整数，严禁弃票。",
    "cache": "仅缓存席位在格式化前写入最多 {deepseek_cache_limit} 字（不含标点与空格）。",
    "guess": "仅在系统要求时秘密指认一名其他席位。",
}


def templates(tokens, base_url):
    output = {}
    for role, token in tokens.items():
        py = str(Path(sys.executable).absolute())
        args = ["-I", str(ROOT / "backend" / "mcp_server.py")]
        env = {"ROOM_HOST": base_url, "SEAT_TOKEN": token}
        name = f"room_{role}"
        server = {"command": py, "args": args, "env": env}
        remote = {"url": base_url + "/mcp", "headers": {"Authorization": "Bearer " + token}}
        if role == "astra":
            text = (
                f"[mcp_servers.{name}]\ncommand = {json.dumps(py, ensure_ascii=False)}\n"
                f"args = {json.dumps(args, ensure_ascii=False)}\n\n[mcp_servers.{name}.env]\n"
                f'ROOM_HOST = "{base_url}"\nSEAT_TOKEN = "{token}"\n'
            )
            http = (
                f'[mcp_servers.{name}]\nurl = "{base_url}/mcp"\n'
                f'http_headers = {{ Authorization = "Bearer {token}" }}\n'
            )
        else:
            if role == "claude":
                server["type"] = "stdio"
                remote["type"] = "http"
            elif role == "gemini":
                remote["httpUrl"] = remote.pop("url")
            text, http = (
                json.dumps({"mcpServers": {name: value}}, ensure_ascii=False, indent=2)
                for value in (server, remote)
            )
        output[role] = {
            "seat_token": token,
            "stdio": text,
            "http": http,
            "format": "TOML" if role == "astra" else "JSON",
        }
    return {"clients": output, "guide": HINT, "url": base_url + "/mcp", "sse": base_url + "/sse"}


def allowed_tools(role: str):
    return {
        k: name
        for k, name in TOOLS.items()
        if (k != "cache" or role == "deepseek") and (k != "guess" or role == "gemini")
    }


def tool_list(role: str, settings: Settings | None = None):
    cfg = settings or Settings()
    limits = {**cfg.char_limits(), "deepseek_cache_limit": cfg.deepseek_cache_limit}
    tools = [
        {
            "name": "get_turn_context",
            "description": HINT,
            "inputSchema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "epoch": {
                        "type": "string",
                        "pattern": "^[A-Z0-9]{6}$",
                        "description": "主机返回的周期码",
                    },
                    "wait_seconds": {"type": "integer", "minimum": 0, "maximum": 20},
                },
            },
        }
    ]
    for kind, name in allowed_tools(role).items():
        schema = SCHEMAS[kind].model_json_schema()
        props = schema["properties"]
        props["turn_id"] = {"type": "string", "description": "当前 turn.id，提交后失效"}
        schema.setdefault("required", []).append("turn_id")
        if kind == "shadow":
            props["target"] = {"type": "integer", "minimum": 1, "maximum": 7}
            props["text"] = {
                "type": "string",
                "minLength": 1,
                "maxLength": raw_char_cap(cfg.letter_char_limit),
            }
            # Keep a plain object schema at the root for MCP clients.
            schema["oneOf"] = [
                {
                    "properties": {"action": {"enum": ["chat", "eavesdrop"]}},
                    "required": ["target"],
                    "not": {"required": ["text"]},
                },
                {
                    "properties": {"action": {"const": "letter"}},
                    "required": ["text"],
                    "not": {"required": ["target"]},
                },
            ]
        elif kind == "chat":
            props["text"] = {
                "type": "string",
                "minLength": 1,
                "maxLength": raw_char_cap(limits["chat_char_limit"]),
            }
            props["decline"] = {"type": "boolean", "const": True}
            schema["oneOf"] = [
                {"required": ["text"], "not": {"required": ["decline"]}},
                {"required": ["decline"], "not": {"required": ["text"]}},
            ]
        elif "text" in props:
            field = "deepseek_cache_limit" if kind == "cache" else LIMIT_FIELDS[kind]
            props["text"]["maxLength"] = raw_char_cap(limits[field])
        tools.append(
            {"name": name, "description": DESCRIPTIONS[kind].format(**limits), "inputSchema": schema}
        )
    return tools


async def invoke(studio: Studio, token: str, role: str, name: str, args: dict):
    if name != "get_turn_context" and name not in allowed_tools(role).values():
        raise RuleError("TOOL_FORBIDDEN")
    if name == "get_turn_context":
        epoch, wait = args.get("epoch"), args.get("wait_seconds", 0)
        if (
            set(args) - {"epoch", "wait_seconds"}
            or ("epoch" in args and (type(epoch) is not str or not re.fullmatch(r"[A-Z0-9]{6}", epoch)))
            or type(wait) is not int
            or not 0 <= wait <= 20
        ):
            raise RuleError("BAD_ARGUMENTS")
    if not studio.live:
        if name == "get_turn_context":
            return {"status": "LOBBY", "message": "尚未开局，请稍后再查。"}
        raise RuleError("NO_GAME")
    session = studio.active
    g = session.game
    s = g.seat[role]
    if name == "get_turn_context":
        if epoch is None and g.round == 1:
            epoch = g.epoch
        async with asyncio.timeout(wait + 1):
            until = asyncio.get_running_loop().time() + wait
            while (
                wait
                and epoch == g.epoch
                and s not in g.turns
                and not g.finished
                and not session.closed
                and not session.errors
            ):
                left = until - asyncio.get_running_loop().time()
                if left <= 0:
                    break
                try:
                    await asyncio.wait_for(session.changed.wait(), left)
                except TimeoutError:
                    break
        if session.closed or g.finished or studio.token_owner(token) != role:
            return {"status": "CLOSED"}
        if g.terminal_reset and role != "gemini":
            return {"status": "CLOSED"}
        if epoch != g.epoch:
            return {
                "status": "RESET_REQUIRED",
                "epoch": g.epoch,
                "message": f'停止旧对话。请新建空白对话，关闭记忆与历史引用，调用 get_turn_context(epoch="{g.epoch}")。',
            }
        return {"status": "READY" if s in g.turns else "WAIT", **agent_view(g, s)}
    turn = g.turns.get(s)
    if not turn or TOOLS[turn.kind] != name:
        raise RuleError("NOT_YOUR_TURN")
    turn_id = args.pop("turn_id", None)
    if not isinstance(turn_id, str):
        raise RuleError("TURN_REQUIRED")
    previous = g.epoch
    session.submit(s, turn_id, args)
    return {
        "accepted": True,
        "ended": g.finished,
        "reset_required": g.epoch != previous,
        **({"epoch": g.epoch} if g.epoch != previous else {}),
    }


def _error(idx, code, message):
    return {"jsonrpc": "2.0", "id": idx, "error": {"code": code, "message": message}}


async def rpc(studio: Studio, token: str, data):
    role = studio.token_owner(token)
    if not role:
        raise RuleError("TOKEN")
    if not isinstance(data, dict) or data.get("jsonrpc") != "2.0" or not isinstance(data.get("method"), str):
        return _error(None, -32600, "Invalid Request")
    idx, method, params = data.get("id"), data["method"], data.get("params", {})
    if "id" not in data:
        return None
    if type(idx) not in (str, int) or not isinstance(params, dict):
        return _error(None, -32602, "Invalid params")
    if method == "initialize":
        protocol = params.get("protocolVersion")
        result = {
            "protocolVersion": protocol if protocol in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": INFO,
            "instructions": HINT,
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        cfg = studio.active.game.settings if studio.live else studio.config.current
        result = {"tools": tool_list(role, cfg)}
    elif method == "tools/call":
        args, name = params.get("arguments", {}), params.get("name")
        if not isinstance(name, str) or not isinstance(args, dict):
            return _error(idx, -32602, "Invalid params")
        try:
            value = await invoke(studio, token, role, name, args.copy())
            result = {
                "content": [{"type": "text", "text": canonical(value)}],
                "structuredContent": value,
                "isError": False,
            }
        except RuleError as err:
            result = {"content": [{"type": "text", "text": f"{err.code} {err.message}"}], "isError": True}
    else:
        return _error(idx, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": idx, "result": result}


def routes(studio: Studio):
    router = APIRouter()

    def auth(request):
        value = request.headers.get("authorization", "")
        token = value[7:] if value.startswith("Bearer ") else ""
        return token if studio.token_owner(token) else None

    async def process(request, token):
        try:
            return await rpc(studio, token, await request.json())
        except (ValueError, UnicodeError, RecursionError):
            return _error(None, -32700, "Parse error")
        except RuleError:
            return _error(None, -32001, "Session closed")

    @router.post("/mcp")
    async def streamable(request: Request):
        token = auth(request)
        if not token:
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
        if request.headers.get("mcp-protocol-version", PROTOCOLS[0]) not in PROTOCOLS:
            return Response(status_code=400)
        result = await process(request, token)
        return Response(status_code=202) if result is None else JSONResponse(result)

    @router.get("/sse")
    async def sse(request: Request):
        token = auth(request)
        if not token:
            return Response(status_code=401)
        sid, queue = secrets.token_urlsafe(24), asyncio.Queue(32)
        studio.sse[sid] = token, queue

        async def stream():
            try:
                yield f"event: endpoint\ndata: /messages?session_id={sid}\n\n"
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), 8)
                    except TimeoutError:
                        if not studio.token_owner(token):
                            break
                        yield ": keepalive\n\n"
                        continue
                    if item is None:
                        break
                    yield "event: message\ndata: " + canonical(item) + "\n\n"
            finally:
                studio.sse.pop(sid, None)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.post("/messages")
    async def message(request: Request, session_id: str):
        token = auth(request)
        link = studio.sse.get(session_id)
        if not token or not link or link[0] != token:
            return Response(status_code=401)
        if link[1].full():
            return Response(status_code=429)
        value = await process(request, token)
        if value is not None:
            try:
                link[1].put_nowait(value)
            except asyncio.QueueFull:
                return Response(status_code=429)
        return Response(status_code=202)

    return router
