from __future__ import annotations

import json
import os
import secrets
import shutil
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .rules import AI, COVERS, LIMIT_FIELDS, QUESTIONS, RuleError, guard_text, visible_text

ROOT = Path(__file__).resolve().parent.parent
CLI_PRESETS = {
    "codex": [
        "codex",
        "exec",
        "--ephemeral",
        "--ignore-user-config",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "-",
    ],
    "claude": [
        "claude",
        "-p",
        "--bare",
        "--tools",
        "",
        "--no-session-persistence",
        "--output-format",
        "text",
    ],
    "agy": [
        "agy",
        "--disable-slash-commands",
        "--mode",
        "plan",
        "--output-format",
        "json",
    ],
    "gemini": ["gemini", "-p", "仅根据标准输入的局内信息应答，只输出 JSON。", "--output-format", "text"],
}
API_PRESETS = {
    "deepseek": ("https://api.deepseek.com", "deepseek-flash"),
    "minimax": ("https://api.minimax.cn/v1", "MiniMax-M4"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen4-max"),
}
CLI_SUBSCRIPTION_PRESETS = {
    "astra": {"cli": "codex", "cli_auth": "subscription", "cli_model": "gpt-6.3-astra", "reasoning_effort": "max", "timeout": 1200},
    "claude": {"cli": "claude", "cli_auth": "subscription", "cli_model": "opus", "reasoning_effort": "max", "timeout": 1200},
    "gemini": {"cli": "agy", "cli_auth": "subscription", "cli_model": "gemini-4-neon-xhigh", "reasoning_effort": "xhigh", "timeout": 1200},
}
CLI_ENV = {
    "codex": ("CODEX_API_KEY", "OPENAI_API_KEY"),
    "claude": ("ANTHROPIC_API_KEY",),
    "agy": ("AGY_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}


def _windows_codex() -> str | None:
    """Locate standalone or Store-packaged Codex CLI without assuming a version or opening a shell."""
    if os.name != "nt":
        return None
    local_root = Path(os.getenv("LOCALAPPDATA", "")) / "OpenAI" / "Codex" / "bin"
    if local_root.is_dir():
        candidates = sorted(local_root.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            return str(candidates[0])
    import ctypes as ct
    from ctypes import wintypes as win

    try:
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        query = kernel.GetPackagesByPackageFamily
        query.argtypes = [
            win.LPCWSTR,
            ct.POINTER(win.UINT),
            ct.POINTER(win.LPWSTR),
            ct.POINTER(win.UINT),
            win.LPWSTR,
        ]
        locate = kernel.GetPackagePathByFullName
        locate.argtypes = [win.LPCWSTR, ct.POINTER(win.UINT), win.LPWSTR]
        family = "OpenAI.Codex_2p2nqsd0c76g0"
        count, size = win.UINT(), win.UINT()
        if query(family, ct.byref(count), None, ct.byref(size), None) != 122:  # ERROR_INSUFFICIENT_BUFFER
            return None
        names = (win.LPWSTR * count.value)()
        buffer = ct.create_unicode_buffer(size.value)
        if query(family, ct.byref(count), names, ct.byref(size), buffer):
            return None
        for name in names:
            path = ct.create_unicode_buffer(4096)
            length = win.UINT(len(path))
            if name and not locate(name, ct.byref(length), path):
                binary = Path(path.value) / "app" / "resources" / "codex.exe"
                if binary.is_file():
                    return str(binary)
    except (AttributeError, OSError, ValueError):
        return None
    return None


def _windows_claude() -> str | None:
    if os.name != "nt":
        return None
    native = Path.home() / ".local" / "bin" / "claude.exe"
    if native.is_file():
        return str(native)
    data_root = Path(os.getenv("LOCALAPPDATA", "")) / "Claude-Data"
    if data_root.is_dir():
        candidates = sorted(
            data_root.glob("*/claude-code/*/*/claude.exe"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return str(candidates[0])
    return None


def _windows_agy() -> str | None:
    if os.name != "nt":
        return None
    for candidate in (
        Path(os.getenv("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
        Path.home() / ".local" / "bin" / "agy.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def resolve_cli(name: str) -> str | None:
    binary = shutil.which(name)
    if binary:
        return binary
    if name == "codex":
        return _windows_codex()
    if name == "claude":
        return _windows_claude()
    if name == "agy":
        return _windows_agy()
    return None


def cli_status():
    """Local checks only. No commands, credential values or installation paths leave the host."""
    return {
        cli: {
            "available": bool(resolve_cli(command[0])),
            "env_configured": any(bool(os.getenv(key)) for key in CLI_ENV[cli]),
        }
        for cli, command in CLI_PRESETS.items()
    }


class ConfigBase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Driver(ConfigBase):
    mode: Literal["mock_ai", "openai_api", "mcp_external", "headless_cli"] = "mock_ai"
    base_url: str = Field(default="", max_length=512)
    model: str = Field(default="", max_length=140)
    api_key: str = Field(default="", max_length=2048, repr=False)
    cli_key: str = Field(default="", max_length=2048, repr=False)
    cli: Literal["codex", "claude", "agy", "gemini"] = "codex"
    cli_auth: Literal["api_key", "subscription"] = "api_key"
    cli_model: str = Field(default="", max_length=140)
    reasoning_effort: Literal["", "low", "medium", "high", "xhigh", "max"] = "max"
    timeout: int = Field(default=1200, ge=0, le=3600)

    @field_validator("timeout")
    @classmethod
    def valid_timeout(cls, v):
        if 0 < v < 5:
            raise ValueError("use 0 or 5..3600")
        return v

    @field_validator("base_url")
    @classmethod
    def url(cls, url):
        if url:
            parsed = urlsplit(url)
            local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
            if (
                not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
                or (parsed.scheme != "https" and not (local and parsed.scheme == "http"))
                or any(c in url for c in "\\ \r\n\t")
            ):
                raise ValueError("use https or loopback")
            _ = parsed.port
        return url.rstrip("/")

    @field_validator("api_key", "cli_key", "model", "cli_model")
    @classmethod
    def no_line_breaks(cls, v):
        if any(c in v for c in "\r\n\0"):
            raise ValueError("invalid model or key")
        return v


def defaults():
    return {
        k: Driver(
            base_url=API_PRESETS.get(k, ("", ""))[0],
            model=API_PRESETS.get(k, ("", ""))[1],
            cli=k if k in ("claude", "gemini") else "codex",
        )
        for k in AI
    }


class Settings(ConfigBase):
    drivers: dict[str, Driver] = Field(default_factory=defaults)
    human_mode: Literal["human_web", "ai_standin"] = "human_web"
    human_cover: str = "Kimi"
    deepseek_cache_limit: int = Field(default=15, ge=1, le=80)
    enable_human_rollback_card: bool = False
    opening_char_limit: int = Field(default=200, ge=40, le=350, strict=True)
    chat_char_limit: int = Field(default=150, ge=40, le=300, strict=True)
    letter_char_limit: int = Field(default=30, ge=15, le=100, strict=True)
    final_char_limit: int = Field(default=250, ge=50, le=450, strict=True)
    human_chat_timeout_sec: int = Field(default=180, ge=0, le=600, strict=True)
    fast_shadow_thinking: bool = False
    enable_mystery_box: bool = Field(default=False, strict=True)
    questions: tuple[str, str, str] = QUESTIONS
    pace_ms: int = Field(default=1050, ge=0, le=10000)

    @field_validator("drivers")
    @classmethod
    def six(cls, v):
        if set(v) != set(AI):
            raise ValueError("six independent drivers required")
        return v

    @field_validator("human_cover")
    @classmethod
    def valid_cover(cls, v):
        if v not in COVERS:
            raise ValueError("choose a non-playing model")
        return v

    @field_validator("questions")
    @classmethod
    def check_questions(cls, qs):
        qs = tuple(q.replace("\r\n", "\n") for q in qs)
        for text in qs:
            if not visible_text(text) or len(text) > 250:
                raise ValueError("question content or length")
            guard_text(text)
        return qs

    def char_limits(self):
        return {name: getattr(self, name) for name in LIMIT_FIELDS.values()}

    def public_config(self):
        value = self.model_dump(mode="json")
        for options in value["drivers"].values():
            options["has_key"] = bool(options.pop("api_key"))
            options["has_cli_key"] = bool(options.pop("cli_key"))
        return value

    def ensure_ready(self):
        for driver in self.drivers.values():
            if driver.mode == "openai_api" and (
                not driver.base_url or not driver.model or not driver.api_key
            ):
                raise RuleError("API_INCOMPLETE", "请补全 API 地址、模型 ID 和密钥。")
            if driver.mode == "headless_cli" and not resolve_cli(CLI_PRESETS[driver.cli][0]):
                raise RuleError("CLI_MISSING", f"找不到 {driver.cli} 命令，请检查 PATH 或选择其他接入方式。")


def atomic_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{secrets.token_hex(6)}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as file:
            if os.name != "nt":
                os.chmod(temp, 0o600)
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class ConfigStore:
    def __init__(self, root: Path):
        self.path = root / "config.local.json"
        if self.path.exists():
            raw = json.loads(self.path.read_bytes())
            # Seamless migration if an existing config.local.json used the legacy "doubao" seat key.
            if isinstance(raw, dict):
                drivers = raw.get("drivers")
                if isinstance(drivers, dict) and "doubao" in drivers and "qwen" not in drivers:
                    old = drivers.pop("doubao")
                    if isinstance(old, dict) and "volces.com" in str(old.get("base_url", "")):
                        old["base_url"], old["model"] = API_PRESETS["qwen"]
                        old["api_key"] = ""
                    drivers["qwen"] = old
                if raw.get("human_cover") in ("通义千问", "Qwen"):
                    raw["human_cover"] = "Kimi"
            self.current = Settings.model_validate(raw)
        else:
            self.current = Settings()

        # A new host always requires a fresh, deliberate opt-in.
        self.current.enable_mystery_box = False

    def update(self, payload: dict):
        # The browser never receives a saved key. Blank means keep it for the same origin only.
        if isinstance(payload.get("drivers"), dict):
            for item in payload["drivers"].values():
                if isinstance(item, dict):
                    item.pop("has_key", None)
                    item.pop("has_cli_key", None)
        settings = Settings.model_validate(payload)
        for role, d in settings.drivers.items():
            previous = self.current.drivers[role]
            if d.api_key == "__CLEAR__":
                d.api_key = ""
            elif not d.api_key and previous.base_url == d.base_url:
                d.api_key = previous.api_key
            if d.cli_key == "__CLEAR__":
                d.cli_key = ""
            elif not d.cli_key and previous.cli == d.cli:
                d.cli_key = previous.cli_key
        if settings.human_mode != "human_web":
            settings.enable_mystery_box = False
        atomic_json(self.path, settings.model_dump(mode="json", exclude={"enable_mystery_box"}))
        self.current = settings
