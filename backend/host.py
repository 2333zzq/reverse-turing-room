"""Cooperative scheduler and host lifecycle. Game mutation never crosses an await."""

from __future__ import annotations

import asyncio
import hmac
import json
import re
import secrets
from pathlib import Path

from .adapters import DriverError, make_adapter
from .config import ROOT, ConfigStore, Settings, atomic_json
from .engine import Game
from .review import rehearsal_report
from .rules import AI, RuleError
from .views import agent_view, fog_view


class Session:
    def __init__(self, game: Game, *, on_complete, tokens=None, factory=make_adapter):
        self.game = game
        self.on_complete = on_complete
        self.fog_key = secrets.token_urlsafe(32)
        self.tokens = tokens or {}
        self.factory = factory
        self.adapters = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.errors = {}
        self.closed = False
        self.generation = None
        self.changed = asyncio.Event()
        self.done = asyncio.Event()
        self.record = None
        self.archive_error = False
        self._last_view = None
        self._public_update = 0

    def signal(self):
        self.changed.set()
        self.changed = asyncio.Event()

    def view(self):
        data = fog_view(self.game)
        data["error"] = next(iter(self.errors.values()), None)
        data["archive_error"] = self.archive_error
        # Skip internal-only updates so the counter cannot reveal private turns.
        if data != self._last_view:
            self._last_view = data
            self._public_update += 1
        return {**data, "update": self._public_update}

    def _reset(self):
        for adapter in self.adapters.values():
            adapter.clear()
        self.adapters.clear()

    def pump(self):
        """Start only outstanding automatic turns. Human and MCP turns stay pending."""
        if self.closed:
            return
        g = self.game
        if g.finished:
            self._reset()
            self.tokens.clear()
            self.record = g.recording()
            try:
                self.on_complete(self.record)
            except OSError:
                self.archive_error = True
            self.done.set()
            self.signal()
            return
        generation = (g.round, g.terminal_reset)
        if self.generation != generation:
            self.generation = generation
            self._reset()
            self.adapters = {s: self.factory(role, g.settings) for s, role in g.roles.items()}
        for seat, turn in g.turns.items():
            if turn.id in self.tasks or turn.id in self.errors:
                continue
            if self.adapters[seat].automatic:
                self.tasks[turn.id] = asyncio.create_task(self._drive(seat, turn))
            elif turn.deadline:
                self.tasks[turn.id] = asyncio.create_task(self._expire(turn))
        self.signal()

    async def _expire(self, turn):
        import time

        try:
            while not self.closed and self.game.turns.get(self.game.human) == turn:
                await asyncio.sleep(max(0, turn.deadline - time.time()))
                if self.game.expire():
                    self.pump()
                    break
        finally:
            self.tasks.pop(turn.id, None)

    async def _drive(self, seat, turn):
        adapter = self.adapters[seat]
        g = self.game
        correction = ""
        try:
            pace = g.settings.pace_ms / 1000
            if turn.kind in {"cache", "guess"}:
                pace *= 1.8
            await asyncio.sleep(pace)
            for attempt in range(3):
                if self.closed or g.turns.get(seat) != turn:
                    return
                try:
                    choice = await adapter.act(agent_view(g, seat), correction)
                    if self.closed:
                        return
                    self.submit(
                        seat, turn.id, choice.payload, reasoning=choice.reasoning, strategy=choice.strategy
                    )
                    return
                except RuleError as err:
                    if err.code == "STALE":
                        return
                    correction = err.message
                    if attempt == 2:
                        self.errors[turn.id] = "REWRITE_LIMIT"
                except DriverError as err:
                    code = str(err)
                    if code == "BAD_JSON":
                        correction = "只提交一个语法正确的 JSON 对象，不要代码块或其他内容。"
                    if (
                        code not in ("BAD_JSON", "PROVIDER_BUSY", "PROVIDER_OFFLINE", "PROVIDER_TIMEOUT")
                        or attempt == 2
                    ):
                        self.errors[turn.id] = code
                        break
                    await asyncio.sleep(0.4 * (attempt + 1))
        except Exception:  # noqa: BLE001 - never forward an unexpected provider exception to the player
            self.errors[turn.id] = "DRIVER_FAILED"
        finally:
            self.tasks.pop(turn.id, None)
            if turn.id in self.errors:
                self.signal()

    def submit(self, seat: int, turn_id: str, data: dict, **kwargs):
        if self.closed:
            raise RuleError("CLOSED")
        try:
            self.game.submit(seat, turn_id, data, **kwargs)
        except RuleError as err:
            if err.code == "TIMEOUT":
                self.pump()
            raise
        task = self.tasks.get(turn_id)
        if task and task is not asyncio.current_task():
            task.cancel()
        self.errors.pop(turn_id, None)
        self.pump()

    def retry(self):
        if self.closed or self.game.finished:
            raise RuleError("CLOSED")
        self.errors.clear()
        self.pump()

    async def stop(self):
        self.closed = True
        self.tokens.clear()
        jobs = tuple(self.tasks.values())
        for task in jobs:
            task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        self.tasks.clear()
        self._reset()
        self.signal()
        self.done.set()


class Studio:
    def __init__(self, root: Path, key: str | None = None):
        self.root = root
        self.config = ConfigStore(root)
        self.control_key = key or secrets.token_urlsafe(32)
        self.pending_tokens: dict[str, str] = {}
        self.active: Session | None = None
        self.batch: asyncio.Task | None = None
        self.batch_session: Session | None = None
        self.batch_status = {"status": "idle"}
        self.replays = root / ".local" / "replays"
        self.examples = ROOT / "examples"
        self.unsaved = {}
        self.sse = {}
        self.stopping = False

    @property
    def live(self):
        return bool(self.active and not self.active.game.finished and not self.active.closed)

    @property
    def running_batch(self):
        return self.batch is not None and not self.batch.done()

    def idle_required(self):
        if self.live or self.running_batch or self.stopping:
            raise RuleError("STUDIO_LOCKED", "对局进行中，配置与复盘入口已锁定。")

    def provision(self):
        self.idle_required()
        if not self.pending_tokens:
            self.pending_tokens = {role: secrets.token_urlsafe(32) for role in AI}
        return dict(self.pending_tokens)

    def token_owner(self, token: str):
        if not token or not token.isascii():
            return None
        current = self.active.tokens if self.live else self.pending_tokens
        return next((role for role, key in current.items() if hmac.compare_digest(token, key)), None)

    def start(self):
        self.idle_required()
        config = self.config.current
        config.ensure_ready()
        external = [role for role, d in config.drivers.items() if d.mode == "mcp_external"]
        if external and not self.pending_tokens:
            raise RuleError("MCP_SETUP", "请先生成本局 MCP 接入配置，交给对应席位后再开局。")
        tokens = {role: self.pending_tokens[role] for role in external}
        self.pending_tokens = {}
        game = Game(config, rehearsal=config.human_mode == "ai_standin")
        config.enable_mystery_box = False
        self.active = Session(game, tokens=tokens, on_complete=self.archive)
        self.active.pump()
        return self.active

    def latest_resumable(self) -> dict | None:
        """Return spoiler-free metadata for the latest saved replay eligible for Round-2 resume."""
        if self.live:
            return None
        paths = sorted(self.replays.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        for game_id in list(reversed(self.unsaved)) + [p.stem for p in paths[:20]]:
            try:
                rec = self.load(game_id)
                events = rec.get("events") or []
                r1_kinds = {e.get("kind") for e in events if e.get("round", 0) <= 1}
                if {"round", "debate", "elimination", "cache", "wipe"}.issubset(r1_kinds):
                    return {"id": game_id, "started_at": rec["started_at"]}
            except (RuleError, KeyError, TypeError):
                continue
        return None

    def resume_round2(self, game_id: str | None = None):
        self.idle_required()
        target_id = game_id
        if target_id is None:
            latest = self.latest_resumable()
            if not latest:
                raise RuleError("RESUME_UNAVAILABLE", "没有可续打第 2 轮的历史录像。")
            target_id = latest["id"]
        rec = self.load(target_id)
        config = self.config.current
        config.ensure_ready()
        external = [role for role, d in config.drivers.items() if d.mode == "mcp_external"]
        if external and not self.pending_tokens:
            raise RuleError("MCP_SETUP", "请先生成本局 MCP 接入配置，交给对应席位后再开局。")
        tokens = {role: self.pending_tokens[role] for role in external}
        self.pending_tokens = {}
        game = Game.resume_from_round1(rec, config)
        self.active = Session(game, tokens=tokens, on_complete=self.archive)
        self.active.pump()
        return self.active

    def archive(self, rec: dict):
        try:
            atomic_json(self.replays / (rec["id"] + ".json"), rec)
        except OSError:
            self.unsaved[rec["id"]] = rec
            raise

    def load(self, game_id):
        if not re.fullmatch("[a-f0-9]{24}", game_id):
            raise RuleError("NOT_FOUND")
        if self.active and self.active.game.id == game_id:
            if not self.active.record:
                raise RuleError("REPLAY_LOCKED", "对局结束后自动解锁。")
            return self.active.record
        if self.live:
            raise RuleError("REPLAY_LOCKED", "对局结束后自动解锁。")
        if game_id in self.unsaved:
            return self.unsaved[game_id]
        try:
            path = self.replays / (game_id + ".json")
            if not path.is_file():
                path = self.examples / "records" / (game_id + ".json")
            return json.loads(path.read_bytes())
        except (OSError, ValueError):
            raise RuleError("NOT_FOUND") from None

    def list_examples(self):
        if self.live:
            raise RuleError("REPLAY_LOCKED")
        try:
            batch = json.loads((self.examples / "report.json").read_bytes())
            return [
                {"id": g["id"], "number": i, "rounds": g["rounds"]}
                for i, g in enumerate(batch["games"], 1)
                if re.fullmatch("[a-f0-9]{24}", g["id"])
                and (self.examples / "records" / (g["id"] + ".json")).is_file()
            ]
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def list_records(self):
        if self.live:
            raise RuleError("REPLAY_LOCKED")
        paths = sorted(self.replays.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
        recent = []
        for game_id in list(reversed(self.unsaved)) + [p.stem for p in paths[:60]]:
            try:
                rec = self.load(game_id)
                recent.append(
                    {
                        "id": game_id,
                        "started_at": rec["started_at"],
                        "rounds": rec["result"]["rounds"],
                        "rehearsal": rec["rehearsal"],
                        "winner": rec["result"]["winner"],
                    }
                )
            except (RuleError, KeyError, TypeError):
                continue
        return recent

    def rehearse(self, count: int, configured: bool = False):
        self.idle_required()
        if count not in range(1, 6):
            raise RuleError("COUNT")
        cfg = self.config.current.model_copy(deep=True)
        cfg.human_mode = "ai_standin"
        cfg.enable_mystery_box = False
        cfg.pace_ms = 0
        if not configured:
            for d in cfg.drivers.values():
                d.mode = "mock_ai"
        elif any(d.mode == "mcp_external" for d in cfg.drivers.values()):
            raise RuleError("MCP_SINGLE", "外部 MCP 席位请用「AI 代打」单局启动，每局单独发放令牌。")
        cfg.ensure_ready()
        self.batch_status = {"status": "running", "count": count, "completed": 0, "configured": configured}
        self.batch = asyncio.create_task(self._batch(cfg, count))

    async def _batch(self, cfg: Settings, count: int):
        records = []
        try:
            for _ in range(count):
                session = Session(Game(cfg, rehearsal=True), on_complete=self.archive)
                self.batch_session = session
                session.pump()
                await session.done.wait()
                if session.closed:
                    return
                records.append(session.record)
                self.batch_status["completed"] += 1
                if session.archive_error:
                    self.batch_status["archive_error"] = True
            self.batch_status.update(status="done", report=rehearsal_report(records))
        except asyncio.CancelledError:
            self.batch_status["status"] = "cancelled"
            raise
        except Exception:  # noqa: BLE001 - isolate each background job and release its resources
            self.batch_status.update(status="error", error="BATCH_FAILED")
        finally:
            if self.batch_session:
                await self.batch_session.stop()
            self.batch_session = None

    def batch_view(self):
        data = dict(self.batch_status)
        if self.batch_session:
            data.update(
                round=self.batch_session.game.round,
                phase=self.batch_session.game.phase,
                error=next(iter(self.batch_session.errors.values()), None),
            )
        return data

    async def stop(self):
        self.stopping = True
        try:
            if self.running_batch:
                self.batch.cancel()
                await asyncio.gather(self.batch, return_exceptions=True)
                self.batch_status["status"] = "cancelled"
            if self.live:
                await self.active.stop()
                self.active = None
            self.pending_tokens.clear()
            for _, queue in self.sse.values():
                if not queue.full():
                    queue.put_nowait(None)
        finally:
            self.stopping = False
