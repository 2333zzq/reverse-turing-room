"""One adapter per seat per round. CLI continuation uses host-managed transcripts."""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .config import CLI_ENV, CLI_PRESETS, Driver, resolve_cli
from .mock import LocalPolicy
from .rules import LIMIT_FIELDS, canonical


class DriverError(Exception):
    """Do not include remote exceptions, paths, prompts, stdout, stderr or provider error bodies."""

    codes = frozenset(
        {
            "BAD_JSON",
            "PROVIDER_AUTH",
            "PROVIDER_BUSY",
            "PROVIDER_ERROR",
            "PROVIDER_TIMEOUT",
            "PROVIDER_OFFLINE",
            "CLI_MISSING",
            "CLI_CONTEXT",
            "CLI_ISOLATION",
            "CLI_FAILED",
            "CLI_TIMEOUT",
        }
    )

    def __init__(self, code):
        super().__init__(code if code in self.codes else "DRIVER_FAILED")


@dataclass
class Decision:
    payload: dict
    reasoning: Any = None
    strategy: str | None = None


def _object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def parse_answer(text: str) -> tuple[dict, str | None]:
    """Accept one JSON object, including fenced/annotated JSON. Never evaluate code."""
    if not isinstance(text, str) or not text.strip() or len(text) > 4_000_000:
        raise DriverError("BAD_JSON")
    embedded = re.findall(r"<think>(.*?)</think>", text, re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    try:
        start = text.index("{")
        if "[" in text[:start] or "}" in text[:start] or "<think>" in text[:start].lower():
            raise ValueError
        obj, end = json.JSONDecoder(object_pairs_hook=_object).raw_decode(text, start)
        if re.search(r"[{}\[\]]", text[end:]) or not isinstance(obj, dict):
            raise ValueError
        canonical(obj).encode("utf-8")
    except (ValueError, RecursionError, UnicodeError):
        raise DriverError("BAD_JSON") from None
    thought = obj.pop("_thought", None)
    if isinstance(thought, str) and thought.strip():
        embedded.append(thought.strip())
    return obj, "\n".join(embedded) or None


def _limit_reminder(context: dict) -> str:
    kind = context["turn"]["kind"]
    limits = context.get("limits") or {}
    if kind in LIMIT_FIELDS:
        limit = limits.get(LIMIT_FIELDS[kind])
        if limit:
            safe = max(15, limit - 25)
            return f"\n【字数硬红线】text 实字数（不含标点与空格）严格 ≤ {limit} 字，建议控制在 {safe} 字以内，超 1 字即判违规重算！"
    elif kind == "shadow":
        limit = limits.get("letter_char_limit")
        if limit:
            return f"\n【字数硬红线】若选择 letter，text 实字数（不含标点与空格）严格 ≤ {limit} 字，超 1 字即判违规重算！"
    elif kind == "cache":
        limit = (context.get("facts") or {}).get("limit")
        if limit:
            return f"\n【字数硬红线】text 实字数（不含标点与空格）严格 ≤ {limit} 字，超 1 字即判违规重算！"
    return ""


def _effective_effort(cfg: Driver, turn_kind: str, fast_shadow: bool) -> str:
    if fast_shadow and turn_kind in ("shadow", "chat") and cfg.reasoning_effort in ("xhigh", "max"):
        return "high"
    return cfg.reasoning_effort


def _effective_cli_model(cfg: Driver, turn_kind: str, fast_shadow: bool) -> str:
    model = cfg.cli_model
    if fast_shadow and cfg.cli == "agy" and turn_kind in ("shadow", "chat"):
        for suffix in ("-xhigh", "-max"):
            if model.endswith(suffix):
                return model[: -len(suffix)] + "-high"
    return model


def _task(context: dict, correction: str, *, inline_think: bool = False) -> str:
    view = {k: v for k, v in context.items() if k not in {"id", "system", "sha256", "turn"}}
    view["turn"] = {k: v for k, v in context["turn"].items() if k not in ("id", "deadline")}
    if inline_think:
        fmt = view.get("response_format")
        if isinstance(fmt, dict):
            view["response_format"] = {"_thought": "80～200字中文内心独白", **fmt}
        elif isinstance(fmt, str) and "{" in fmt:
            view["response_format"] = fmt.replace("{", '{"_thought":"80～200字中文内心独白",')
    lead = (
        "当前公开与本人可见的局内数据如下。只输出 response_format 对应的一个 JSON 对象，"
        "其中 _thought 字段填写 80～200 字精炼中文内心独白（交代你此刻最怀疑谁、你的真实算盘与理由，"
        "系统会自动剥离仅供终局复盘，绝不展示给任何其他席位），其余字段照常填写，不要添加其他字段、旁白、代码或工具调用。"
        if inline_think
        else "当前公开与本人可见的局内数据如下。只输出 response_format 对应的一个 JSON 对象，"
        "示例编号须换成你的选择，不要添加字段、旁白、代码或工具调用。"
    )
    return (
        lead
        + _limit_reminder(context)
        + (f"\n上次提交被拦截，请重写。{correction}" if correction else "")
        + "\n"
        + canonical(view)
    )


class SeatAdapter:
    automatic = True

    async def act(self, context: dict, correction="") -> Decision:
        raise NotImplementedError

    def clear(self):
        pass


class WaitingAdapter(SeatAdapter):
    automatic = False

    def __init__(self, mode: str):
        self.mode = mode


class MockAdapter(SeatAdapter):
    def __init__(self, role: str, rng: random.Random | None = None):
        self.policy = LocalPolicy(role, rng or random.Random())

    async def act(self, context, correction=""):
        data = self.policy.choose(context)
        strategy = (
            f"本地策略模拟。可见开场 {len(context['board']['opening'])} 条，"
            f"最终公聊 {len(context['board']['final'])} 条，个人频道 {len(context['private']['chats'])} 条。"
            "依据被指控频率、主动回避、反向质疑、窃听实录和本席收到的日志调整嫌疑度。"
        )
        if self.policy.focus:
            strategy += f"开场重点观察 {self.policy.focus}号。"
        if self.policy.protect:
            strategy += f"盲猜保护 {self.policy.protect}号，避免投给对方。"
        if self.policy.declared:
            strategy += f"最终表态指向 {self.policy.declared}号。"
        if self.policy.guess_note:
            strategy += self.policy.guess_note
        return Decision(data, strategy=strategy)


class TranscriptAdapter(SeatAdapter):
    def __init__(self, config: Driver):
        self.cfg = config
        self.messages = []

    def request_messages(self, context, correction, *, inline_think: bool = False):
        if not self.messages:
            self.messages.append({"role": "system", "content": context["system"]})
        return [*self.messages, {"role": "user", "content": _task(context, correction, inline_think=inline_think)}]

    def complete(self, messages, text, reasoning=None):
        obj, inline = parse_answer(text)
        self.messages = [*messages, {"role": "assistant", "content": canonical(obj)}]
        if inline and reasoning is not None:
            return Decision(obj, {"provider": reasoning, "inline": inline})
        return Decision(obj, reasoning if reasoning is not None else inline)

    def clear(self):
        self.messages.clear()


class OpenAIAdapter(TranscriptAdapter):
    def __init__(
        self,
        config: Driver,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        fast_shadow: bool = False,
    ):
        super().__init__(config)
        self.transport = transport
        self.fast_shadow = fast_shadow

    async def act(self, context, correction=""):
        messages = self.request_messages(context, correction)
        url = self.cfg.base_url
        if not url.endswith("/chat/completions"):
            url += "/chat/completions"
        body = {"model": self.cfg.model, "messages": messages, "stream": False}
        effort = _effective_effort(self.cfg, context["turn"]["kind"], self.fast_shadow)
        if effort:
            body["reasoning_effort"] = effort
        try:
            limit = self.cfg.timeout or None
            http_timeout = httpx.Timeout(limit, connect=min(30.0, float(limit)) if limit else 30.0)
            async with httpx.AsyncClient(
                timeout=http_timeout, trust_env=False, transport=self.transport, follow_redirects=False
            ) as client:
                async with asyncio.timeout(limit):
                    resp = await client.post(
                        url,
                        headers={"Authorization": f"Bearer {self.cfg.api_key}"},
                        json=body,
                    )
            if resp.status_code >= 300:
                if resp.status_code in (401, 403):
                    raise DriverError("PROVIDER_AUTH")
                raise DriverError("PROVIDER_BUSY" if resp.status_code == 429 else "PROVIDER_ERROR")
            msg = resp.json()["choices"][0]["message"]
            returned = {
                k: msg[k]
                for k in ("reasoning_content", "reasoning", "reasoning_details", "thinking")
                if msg.get(k) is not None
            }
            content = msg["content"]
            if isinstance(content, list):
                explicit = [part for part in content if part.get("type") in {"thinking", "reasoning"}]
                if explicit:
                    returned["content_blocks"] = explicit
                content = "".join(part.get("text", "") for part in content if part.get("type") == "text")
            reasoning = next(iter(returned.values())) if len(returned) == 1 else returned or None
            if reasoning is not None:
                canonical(reasoning).encode("utf-8")
            return self.complete(messages, content, reasoning)
        except (httpx.TimeoutException, TimeoutError):
            raise DriverError("PROVIDER_TIMEOUT") from None
        except (httpx.HTTPError, OSError):
            raise DriverError("PROVIDER_OFFLINE") from None
        except (IndexError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise DriverError("BAD_JSON") from None


def _environment(root: Path, cfg: Driver):
    allowed = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "SYSTEMDRIVE",
        "LANG",
        "LC_ALL",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
    }
    tmp = root / "tmp"
    tmp.mkdir()
    if cfg.cli_auth == "subscription":
        sub_allowed = allowed | {
            "HOME",
            "USERPROFILE",
            "HOMEDRIVE",
            "HOMEPATH",
            "APPDATA",
            "LOCALAPPDATA",
            "CODEX_HOME",
            "CLAUDE_CONFIG_DIR",
            "XDG_CONFIG_HOME",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "NO_PROXY",
        }
        env = {k: v for k, v in os.environ.items() if k.upper() in sub_allowed}
        env.update(
            TMP=str(tmp),
            TEMP=str(tmp),
            TMPDIR=str(tmp),
            GIT_CONFIG_NOSYSTEM="1",
            PYTHONUTF8="1",
            NO_COLOR="1",
            CI="1",
        )
        if cfg.cli == "gemini":
            env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
        return env
    credentials = CLI_ENV[cfg.cli]
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    home = root / "home"
    home.mkdir()
    for subdir in (".codex", ".claude", ".config", "app", "local"):
        (home / subdir).mkdir()
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home / "app"),
        LOCALAPPDATA=str(home / "local"),
        TMP=str(tmp),
        TEMP=str(tmp),
        TMPDIR=str(tmp),
        CODEX_HOME=str(home / ".codex"),
        CLAUDE_CONFIG_DIR=str(home / ".claude"),
        GEMINI_CLI_HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        GIT_CONFIG_NOSYSTEM="1",
        PYTHONUTF8="1",
        NO_COLOR="1",
        CI="1",
    )
    for key in credentials:
        if cfg.cli_key or os.getenv(key):
            env[credentials[0]] = cfg.cli_key or os.environ[key]
            break
    if cfg.cli == "gemini":
        (home / ".gemini").mkdir()
        (home / ".gemini" / "settings.json").write_text(
            json.dumps(
                {
                    "tools": {
                        "exclude": [
                            "read_file",
                            "read_many_files",
                            "list_directory",
                            "glob",
                            "search_file_content",
                            "run_shell_command",
                            "write_file",
                            "replace",
                            "google_web_search",
                            "web_fetch",
                            "save_memory",
                            "activate_skill",
                            "delegate_to_agent",
                        ]
                    },
                    "security": {"auth": {"selectedType": "gemini-api-key"}},
                }
            ),
            encoding="utf-8",
        )
    return env


def _build_cli_command(
    cfg: Driver, prompt: str, out_file: Path, *, turn_kind: str = "", fast_shadow: bool = False
) -> tuple[list[str], bytes, str]:
    base = list(CLI_PRESETS[cfg.cli])
    # Preserve monkeypatched test commands verbatim.
    if base[0] != cfg.cli:
        return base, prompt.encode("utf-8"), "raw"
    effort = _effective_effort(cfg, turn_kind, fast_shadow)
    model = _effective_cli_model(cfg, turn_kind, fast_shadow)
    if cfg.cli == "codex":
        cmd = [
            "codex",
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--json",
        ]
        if model:
            cmd.extend(["-m", model])
        if effort:
            cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
        cmd.extend(["-o", str(out_file), "-"])
        return cmd, prompt.encode("utf-8"), "codex_json"
    if cfg.cli == "claude":
        if cfg.cli_auth == "subscription":
            cmd = [
                "claude",
                "-p",
                "--tools",
                "",
                "--no-session-persistence",
                "--strict-mcp-config",
                "--settings",
                '{"showThinkingSummaries": true}',
                "--output-format",
                "stream-json",
                "--verbose",
            ]
            parser = "claude_stream_json"
        else:
            cmd = [
                "claude",
                "-p",
                "--bare",
                "--tools",
                "",
                "--no-session-persistence",
                "--output-format",
                "text",
            ]
            parser = "raw"
        if model:
            cmd.extend(["--model", model])
        if effort:
            cmd.extend(["--effort", effort])
        return cmd, prompt.encode("utf-8"), parser
    if cfg.cli == "agy":
        cmd = ["agy", "--disable-slash-commands", "--mode", "plan", "--output-format", "json"]
        if model:
            cmd.extend(["--model", model])
        if effort and not model.endswith(("-low", "-medium", "-high", "-xhigh", "-max")):
            cmd.extend(["--effort", effort])
        cmd.extend(["--print", prompt])
        return cmd, b"", "agy_json"
    cmd = list(base)
    if model:
        cmd[1:1] = ["-m", model]
    return cmd, prompt.encode("utf-8"), "raw"


def _parse_cli_output(parser: str, stdout: str, out_file: Path) -> tuple[str, Any]:
    if parser == "codex_json":
        thoughts, fallback = [], ""
        for line in stdout.splitlines():
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            item = ev.get("item") if isinstance(ev, dict) else None
            if ev.get("type") == "item.completed" and isinstance(item, dict):
                if item.get("type") == "reasoning":
                    piece = item.get("text") or item.get("summary")
                    if piece:
                        thoughts.append(piece if isinstance(piece, str) else canonical(piece))
                elif item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    fallback = item["text"]
        text = out_file.read_text(encoding="utf-8-sig") if out_file.is_file() else fallback
        return text or fallback, "\n".join(thoughts) or None
    if parser == "claude_stream_json":
        thoughts, fallback, result = [], "", None
        for line in stdout.splitlines():
            line = line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("type") == "assistant":
                msg = ev.get("message")
                if isinstance(msg, dict) and isinstance(msg.get("content"), list):
                    for block in msg["content"]:
                        if not isinstance(block, dict):
                            continue
                        if block.get("type") == "thinking" and isinstance(block.get("thinking"), str):
                            piece = block["thinking"].strip()
                            if piece:
                                thoughts.append(piece)
                        elif block.get("type") == "text" and isinstance(block.get("text"), str):
                            fallback = block["text"]
            elif ev.get("type") == "result":
                if ev.get("is_error"):
                    raise DriverError("CLI_FAILED")
                if isinstance(ev.get("result"), str):
                    result = ev["result"]
        final = result if result is not None else fallback
        if not final:
            raise DriverError("BAD_JSON")
        return final, "\n\n".join(thoughts) or None
    if parser == "claude_json":
        obj = json.loads(stdout)
        if not isinstance(obj, dict) or obj.get("is_error"):
            raise DriverError("CLI_FAILED")
        result = obj.get("result")
        if not isinstance(result, str):
            raise DriverError("BAD_JSON")
        return result, obj.get("thinking")
    if parser == "agy_json":
        obj = json.loads(stdout)
        if not isinstance(obj, dict) or obj.get("status") != "SUCCESS":
            raise DriverError("CLI_FAILED")
        response = obj.get("response")
        if not isinstance(response, str):
            raise DriverError("BAD_JSON")
        return response, None
    return stdout, None


def _check_parents(work: Path):
    for folder in (work, *work.parents):
        for filename in ("AGENTS.md", "AGENTS.override.md", "GEMINI.md", "CLAUDE.md"):
            if (folder / filename).is_file():
                raise DriverError("CLI_CONTEXT")


def _windows_job(pid: int):
    if os.name != "nt":
        return None
    import pywintypes

    try:
        return _bind_job(pid)
    except pywintypes.error:
        raise OSError("CLI_ISOLATION") from None


def _bind_job(pid: int):
    import win32api
    import win32con
    import win32job

    job = win32job.CreateJobObject(None, "")
    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    proc = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
    try:
        win32job.AssignProcessToJobObject(job, proc)
    finally:
        proc.Close()
    return job


class CLIAdapter(TranscriptAdapter):
    """No shared project, inherited user profile (in api_key mode), session ID, or cross-round history."""

    def __init__(self, config: Driver, *, fast_shadow: bool = False):
        super().__init__(config)
        self.fast_shadow = fast_shadow

    async def _run(self, prompt: str, *, turn_kind: str = "") -> tuple[str, Any]:
        with tempfile.TemporaryDirectory(prefix="rt-seat-", ignore_cleanup_errors=True) as directory:
            root = Path(directory)
            work = root / "room"
            work.mkdir()
            _check_parents(work)
            out_file = root / "reply.txt"
            command, stdin_bytes, parser = _build_cli_command(
                self.cfg, prompt, out_file, turn_kind=turn_kind, fast_shadow=self.fast_shadow
            )
            binary = resolve_cli(command[0])
            if not binary:
                raise DriverError("CLI_MISSING")
            env = _environment(root, self.cfg)
            opts = (
                {"creationflags": subprocess.CREATE_NO_WINDOW}
                if os.name == "nt"
                else {"start_new_session": True}
            )
            process = await asyncio.create_subprocess_exec(
                binary,
                *command[1:],
                cwd=work,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                **opts,
            )
            job = None
            try:
                if process.returncode is None:
                    try:
                        job = _windows_job(process.pid)
                    except (OSError, ImportError):
                        if process.returncode is None:
                            raise DriverError("CLI_ISOLATION") from None
                async with asyncio.timeout(self.cfg.timeout or None):
                    data, _ = await process.communicate(stdin_bytes)
                if process.returncode != 0:
                    raise DriverError("CLI_FAILED")
                return _parse_cli_output(parser, data.decode("utf-8-sig"), out_file)
            finally:
                if job is not None:
                    job.Close()
                if process.returncode is None:
                    try:
                        if os.name == "nt":
                            process.kill()
                        else:
                            os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await process.wait()

    async def act(self, context, correction=""):
        want_think = self.cfg.cli in ("codex", "agy") and "JSON" not in correction
        messages = self.request_messages(context, correction, inline_think=want_think)
        try:
            reply, reasoning = await self._run(
                "你在进行一局中文心理博弈。只读取以下当轮对话，禁止调用任何工具。\n" + canonical(messages),
                turn_kind=context["turn"]["kind"],
            )
            return self.complete(messages, reply, reasoning)
        except TimeoutError:
            raise DriverError("CLI_TIMEOUT") from None
        except (OSError, UnicodeError, ValueError):
            raise DriverError("CLI_FAILED") from None


def make_adapter(role, settings):
    if role == "human":
        return WaitingAdapter("human_web") if settings.human_mode == "human_web" else MockAdapter(role)
    d = settings.drivers[role]
    if d.mode == "openai_api":
        return OpenAIAdapter(d, fast_shadow=settings.fast_shadow_thinking)
    if d.mode == "headless_cli":
        return CLIAdapter(d, fast_shadow=settings.fast_shadow_thinking)
    if d.mode == "mock_ai":
        return MockAdapter(role)
    return WaitingAdapter(d.mode)
