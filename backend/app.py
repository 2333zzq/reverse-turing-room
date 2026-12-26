"""Loopback-only host. Operator, player, and individual MCP credentials are disjoint."""

from __future__ import annotations

import asyncio
import hmac
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware

from verify import audit

from . import vault
from .config import API_PRESETS, CLI_SUBSCRIPTION_PRESETS, ROOT, cli_status
from .host import Studio
from .mcp_server import routes, templates
from .review import LABELS, SHOTS, TAGS, screenplay
from .rules import COVERS, DISCLAIMER, NAMES, QUESTIONS, RuleError, digest, verify


def _err(code, text="请求未完成。", status=400):
    return JSONResponse({"error": code, "message": text}, status_code=status)


class FrontendFiles(StaticFiles):
    """Never serve config, snapshots, logs or arbitrary local files as UI assets."""

    async def get_response(self, path, scope):
        file = Path(path)
        if file.name != "LICENSE" and file.suffix not in {".html", ".js", ".css", ".svg", ".png"}:
            return Response(status_code=404)
        return await super().get_response(path, scope)


class LocalBoundary:
    """Origin check for HTTP & WS, private responses and generic error envelope."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if (origin and origin != "http://" + headers.get("host", "")) or headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            return await _err("ORIGIN", status=403)(scope, receive, send)
        if scope["type"] == "websocket":
            return await self.app(scope, receive, send)

        async def secure(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                response = MutableHeaders(scope=message)
                response.update(
                    {
                        "X-Content-Type-Options": "nosniff",
                        "Referrer-Policy": "no-referrer",
                        "X-Frame-Options": "DENY",
                        "Cache-Control": "no-store",
                        "Content-Security-Policy": (
                            "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; "
                            "script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                            "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; form-action 'self'"
                        ),
                    }
                )
            await send(message)

        started = False
        try:
            if int(headers.get("content-length", 0)) > 1_000_000:
                return await _err("BODY_LIMIT", status=413)(scope, receive, secure)
            return await self.app(scope, receive, secure)
        except Exception:  # noqa: BLE001 - final boundary must never send a traceback or provider body
            if not started:
                return await _err("HOST_ERROR", status=500)(scope, receive, secure)


class Body(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Play(Body):
    turn_id: str = Field(min_length=1, max_length=100)
    data: dict


class Rehearse(Body):
    count: int = Field(ge=1, le=5)
    configured: bool = False


class Resume(Body):
    game_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}$")


class Verify(Body):
    original: str
    sha256: str


def _matches(value, expected):
    return isinstance(value, str) and value.isascii() and hmac.compare_digest(value, expected)


def create_app(root: Path = ROOT, control_key: str | None = None):
    studio = Studio(root, control_key)

    @asynccontextmanager
    async def lifespan(_):
        yield
        await studio.stop()

    app = FastAPI(
        title="反向图灵审讯室",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
        debug=False,
    )
    app.state.studio = studio
    app.add_middleware(LocalBoundary)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    def operator(request: Request):
        if not _matches(request.headers.get("x-studio-key"), studio.control_key):
            raise RuleError("AUTH", "请从主机启动窗口打开控制链接。")

    def player(request):
        session = studio.active
        if not session or session.closed or not _matches(request.cookies.get("fog"), session.fog_key):
            raise RuleError("FOG_AUTH", "请使用本局主机授权的玩家窗口。")
        return session

    def authorize_fog(value, session):
        response = JSONResponse(value)
        if session:
            response.set_cookie("fog", session.fog_key, httponly=True, samesite="strict", path="/api/fog")
        return response

    @app.exception_handler(RuleError)
    async def rule_error(_request, err: RuleError):
        status = (
            403
            if err.code in ("AUTH", "FOG_AUTH", "REPLAY_LOCKED", "STUDIO_LOCKED")
            else 404
            if err.code == "NOT_FOUND"
            else 409
            if err.code in ("STALE", "TIMEOUT")
            else 422
        )
        return _err(err.code, err.message, status)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation_error(_request, _err_value):
        return _err("INVALID_INPUT", "请核对字段、数字范围与配置格式。", 422)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": "2.3"}

    @app.get("/api/studio/status")
    async def status(request: Request):
        operator(request)
        active = studio.active
        return authorize_fog(
            {
                "live": studio.live,
                "batch": studio.running_batch,
                "last": active.game.id if active else None,
                "resumable": None if studio.live else studio.latest_resumable(),
            },
            active,
        )

    @app.get("/api/studio/config")
    async def get_config(request: Request):
        operator(request)
        studio.idle_required()
        return {
            "settings": studio.config.current.public_config(),
            "covers": COVERS,
            "names": NAMES,
            "presets": API_PRESETS,
            "cli_presets": CLI_SUBSCRIPTION_PRESETS,
            "cli_status": cli_status(),
            "questions": QUESTIONS,
            "resumable": studio.latest_resumable(),
        }

    @app.put("/api/studio/config")
    async def set_config(request: Request, payload: dict):
        operator(request)
        studio.idle_required()
        studio.config.update(payload)
        return {"settings": studio.config.current.public_config()}

    @app.post("/api/studio/mcp")
    async def prepare(request: Request):
        operator(request)
        return templates(studio.provision(), str(request.base_url).rstrip("/"))

    @app.post("/api/studio/start")
    async def start(request: Request):
        operator(request)
        session = studio.start()
        return authorize_fog(session.view(), session)

    @app.post("/api/studio/resume_round2")
    async def resume_round2(request: Request, payload: Resume | None = None):
        operator(request)
        session = studio.resume_round2(payload.game_id if payload else None)
        return authorize_fog(session.view(), session)

    @app.post("/api/studio/abort")
    async def abort(request: Request):
        operator(request)
        await studio.stop()
        response = JSONResponse({"ok": True})
        response.delete_cookie("fog", path="/api/fog")
        return response

    @app.post("/api/studio/retry")
    async def retry(request: Request):
        operator(request)
        session = studio.batch_session or studio.active
        if not session or not session.errors:
            raise RuleError("NOT_PAUSED")
        session.retry()
        return {"ok": True}

    @app.post("/api/studio/rehearse")
    async def batch(request: Request, payload: Rehearse):
        operator(request)
        studio.rehearse(payload.count, payload.configured)
        return studio.batch_view()

    @app.get("/api/studio/rehearse")
    async def report(request: Request):
        operator(request)
        if studio.live:
            raise RuleError("STUDIO_LOCKED")
        return studio.batch_view()

    @app.get("/api/fog/session")
    async def fog_session(request: Request):
        session = studio.active
        return {
            "authorized": bool(
                session and not session.closed and _matches(request.cookies.get("fog"), session.fog_key)
            )
        }

    @app.get("/api/fog/state")
    async def state(request: Request):
        return player(request).view()

    @app.post("/api/fog/submit")
    async def submit(request: Request, payload: Play):
        session = player(request)
        if session.game.settings.human_mode != "human_web":
            raise RuleError("STANDIN")
        session.submit(session.game.human, payload.turn_id, payload.data)
        return session.view()

    @app.websocket("/api/fog/live")
    async def live(ws: WebSocket):
        try:
            session = player(ws)
        except RuleError:
            await ws.close(code=1008)
            return
        await ws.accept()
        previous = None
        listener = asyncio.create_task(ws.receive())
        try:
            while not session.closed and studio.active is session:
                change = session.changed
                view = session.view()
                if previous != view:
                    await ws.send_json(view)
                    previous = view
                if session.game.finished:
                    break
                pulse = asyncio.create_task(change.wait())
                try:
                    ready, _ = await asyncio.wait((pulse, listener), return_when=asyncio.FIRST_COMPLETED)
                    if listener in ready:
                        break
                finally:
                    pulse.cancel()
                    await asyncio.gather(pulse, return_exceptions=True)
            await ws.close()
        except (WebSocketDisconnect, RuntimeError, OSError):
            pass
        finally:
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)

    @app.get("/api/replays")
    async def list_records(request: Request):
        operator(request)
        return {"items": studio.list_records(), "examples": studio.list_examples()}

    @app.get("/api/replays/{game_id}")
    async def replay(request: Request, game_id: str):
        operator(request)
        record = studio.load(game_id)
        show = vault.presentation(record)
        return {
            **record,
            **({"presentation": show} if show else {}),
            "tags": TAGS,
            "labels": LABELS,
            "shots": SHOTS,
            "disclaimer": DISCLAIMER,
        }

    @app.post("/api/verify")
    async def validate_text(payload: Verify):
        return {"valid": verify(payload.original, payload.sha256), "computed": digest(payload.original)}

    @app.get("/api/replays/{game_id}/verify")
    async def check_record(request: Request, game_id: str):
        operator(request)
        rec = studio.load(game_id)
        return audit(rec)

    @app.get("/api/replays/{game_id}/export/{ext}")
    async def export(request: Request, game_id: str, ext: str):
        operator(request)
        record = studio.load(game_id)
        if ext not in ("md", "json"):
            raise RuleError("NOT_FOUND")
        text = screenplay(record) if ext == "md" else json.dumps(record, ensure_ascii=False, indent=2)
        mime = "text/markdown" if ext == "md" else "application/json"
        return Response(
            text,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="interrogation-{game_id}.{ext}"'},
        )

    app.include_router(routes(studio))

    @app.get("/")
    async def index():
        return FileResponse(ROOT / "frontend" / "index.html")

    app.mount("/ui", FrontendFiles(directory=ROOT / "frontend"), name="frontend")
    return app
