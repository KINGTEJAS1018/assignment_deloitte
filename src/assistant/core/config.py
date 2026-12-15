"""Multi-source configuration with strict validation, precedence, and safe hot-reload."""

from __future__ import annotations

import difflib
import json
import os
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from assistant.core.errors import ConfigError, UnsafeReloadError

# Settings that are safe to change while the application is running.
HOT_RELOADABLE_FIELDS: frozenset[str] = frozenset(
    {
        "log_level",
        "log_format",
        "rate_limit_per_minute",
        "llm_timeout_seconds",
        "llm_max_retries",
        "default_model",
    }
)

# Settings that require a full process restart to take effect safely.
RESTART_REQUIRED_FIELDS: frozenset[str] = frozenset(
    {
        "data_dir",
        "config_file",
        "db_filename",
        "api_host",
        "api_port",
        "api_token",
        "allowed_workspaces",
        "api_version",
    }
)


def _validate_non_protected_dir(value: Path, field_name: str) -> Path:
    """Prevent configuring OS or drive-root folders as assistant storage or workspaces."""
    raw_posix = str(value).replace("\\", "/").strip()
    raw_posix_clean = raw_posix.rstrip("/").lower() or "/"
    protected_posix_prefixes = (
        "/etc",
        "/usr",
        "/bin",
        "/sbin",
        "/system",
        "/library",
    )
    if raw_posix_clean in {"/", "/var"} or any(
        raw_posix_clean == prefix or raw_posix_clean.startswith(prefix + "/")
        for prefix in protected_posix_prefixes
    ):
        raise ValueError(
            f"Protected system directory '{value}' cannot be used for {field_name}. "
            "Choose a dedicated user or project subdirectory instead."
        )

    resolved = value.expanduser().resolve()
    if len(resolved.parts) <= 1:
        raise ValueError(
            f"Drive or filesystem root '{value}' cannot be used for {field_name}. "
            "Choose a dedicated subdirectory instead."
        )

    protected_win_roots = {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "system volume information",
        "$recycle.bin",
    }
    if len(resolved.parts) >= 2 and resolved.parts[1].lower() in protected_win_roots:
        raise ValueError(
            f"Protected Windows system folder '{value}' cannot be used for {field_name}. "
            "Choose a dedicated user or project subdirectory instead."
        )
    return value


class Settings(BaseSettings):
    """Validated application settings.

    Precedence (highest to lowest):
      1. Per-run overrides (passed programmatically / CLI run flags)
      2. CLI arguments
      3. Process environment variables (`ASSISTANT_*`)
      4. `.env` file
      5. User config file (`config.toml` or `config.json`)
      6. Built-in defaults
    """

    model_config = SettingsConfigDict(
        env_prefix="ASSISTANT_",
        extra="forbid",
        case_sensitive=False,
    )

    # Restart-required storage & network settings
    data_dir: Path = Field(default=Path("./data"))
    config_file: Path | None = Field(default=None)
    db_filename: str = Field(default="assistant.db")
    api_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_token: SecretStr = Field(default=SecretStr("change-me-local-dev-token"))
    api_version: str = Field(default="v1")
    allowed_workspaces: list[Path] = Field(default_factory=list)
    max_request_bytes: int = Field(default=1_048_576, ge=1024)

    @field_validator("data_dir")
    @classmethod
    def _reject_protected_os_dirs(cls, value: Path) -> Path:
        return _validate_non_protected_dir(value, "data_dir")

    @field_validator("allowed_workspaces")
    @classmethod
    def _validate_workspaces(cls, values: list[Path]) -> list[Path]:
        return [_validate_non_protected_dir(v, "allowed_workspaces") for v in values]

    # Hot-reloadable runtime settings
    log_level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    log_format: str = Field(default="both", pattern="^(human|json|both)$")
    rate_limit_per_minute: int = Field(default=60, ge=1, le=10000)
    llm_timeout_seconds: float = Field(default=30.0, gt=0.5, le=300.0)
    llm_max_retries: int = Field(default=2, ge=0, le=10)
    default_model: str = Field(default="gpt-4o-mini")

    # Bring-your-own LLM API keys (read from env/.env; never stored in DB/logs)
    openai_api_key: SecretStr | None = Field(default=None)
    anthropic_api_key: SecretStr | None = Field(default=None)
    gemini_api_key: SecretStr | None = Field(default=None)

    @property
    def resolved_data_dir(self) -> Path:
        return self.data_dir.expanduser().resolve()

    @property
    def observability_dir(self) -> Path:
        return self.resolved_data_dir / "observability"

    @property
    def logs_dir(self) -> Path:
        return self.resolved_data_dir / "logs"

    def ensure_data_dirs(self) -> None:
        """Create required local directories inside the user-chosen data_dir."""
        self.resolved_data_dir.mkdir(parents=True, exist_ok=True)
        self.observability_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def secret_values(self) -> list[str]:
        """Return non-empty secret strings so loggers/observability can scrub them."""
        secrets: list[str] = []
        for field_name in ("api_token", "openai_api_key", "anthropic_api_key", "gemini_api_key"):
            val = getattr(self, field_name, None)
            if isinstance(val, SecretStr):
                raw = val.get_secret_value()
                if raw and raw != "change-me-local-dev-token":
                    secrets.append(raw)
        return secrets

    def safe_summary(self) -> dict[str, Any]:
        """Return a display-safe dictionary with all secrets masked."""
        data = self.model_dump()
        for key in ("api_token", "openai_api_key", "anthropic_api_key", "gemini_api_key"):
            if data.get(key) is not None:
                data[key] = "***REDACTED***"
        data["data_dir"] = str(self.resolved_data_dir)
        return data


def _read_config_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    suffix = path.suffix.lower()
    raw_text = path.read_text(encoding="utf-8")
    try:
        if suffix == ".toml":
            data = tomllib.loads(raw_text)
        elif suffix == ".json":
            data = json.loads(raw_text)
        else:
            raise ConfigError(
                f"Unsupported config file format '{suffix}'. Use .toml or .json."
            )
    except (tomllib.TOMLDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Failed to parse config file '{path}': {exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError(f"Config file '{path}' must contain a top-level mapping/object.")
    return data


def _format_validation_error(exc: ValidationError) -> ConfigError:
    valid_keys = sorted(Settings.model_fields.keys())
    messages: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        err_type = err.get("type", "")
        if err_type == "extra_forbidden":
            suggestions = difflib.get_close_matches(loc, valid_keys, n=2, cutoff=0.6)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
            messages.append(f"Unknown setting '{loc}'.{hint}")
        else:
            messages.append(f"Invalid value for '{loc}': {err.get('msg')}")
    return ConfigError(
        "Configuration error: " + "; ".join(messages),
        details={"errors": [str(m) for m in messages]},
    )


def load_settings(
    *,
    config_file: Path | None = None,
    env_file: Path | None = Path(".env"),
    cli_overrides: dict[str, Any] | None = None,
    run_overrides: dict[str, Any] | None = None,
    environ: dict[str, str] | None = None,
) -> Settings:
    """Load and validate settings following the documented precedence order."""
    merged: dict[str, Any] = {}

    # 1. Lowest: user config file (TOML/JSON)
    if config_file is not None:
        file_data = _read_config_file(config_file)
        merged.update({k.lower(): v for k, v in file_data.items()})
        merged["config_file"] = config_file

    # 2. .env file
    if env_file is not None and env_file.exists():
        dotenv_data = dotenv_values(env_file)
        _apply_env_mapping(merged, dotenv_data)

    # 3. Process environment variables
    env_source = environ if environ is not None else dict(os.environ)
    _apply_env_mapping(merged, env_source)

    # 4. CLI overrides
    if cli_overrides:
        merged.update({k.lower(): v for k, v in cli_overrides.items() if v is not None})

    # 5. Highest: per-run overrides
    if run_overrides:
        merged.update({k.lower(): v for k, v in run_overrides.items() if v is not None})

    try:
        # Pass _env_file=None because we already merged env + .env in explicit order.
        settings = Settings.model_validate(merged)
    except ValidationError as exc:
        raise _format_validation_error(exc) from exc

    return settings


def _apply_env_mapping(target: dict[str, Any], mapping: dict[str, str | None]) -> None:
    llm_key_vars = {
        "OPENAI_API_KEY": "openai_api_key",
        "ANTHROPIC_API_KEY": "anthropic_api_key",
        "GEMINI_API_KEY": "gemini_api_key",
    }
    for raw_key, raw_val in mapping.items():
        if raw_val is None or raw_val == "":
            continue
        upper = raw_key.upper()
        if upper in llm_key_vars:
            target[llm_key_vars[upper]] = raw_val
        elif upper.startswith("ASSISTANT_"):
            field_name = upper[len("ASSISTANT_") :].lower()
            target[field_name] = raw_val


class SettingsManager:
    """Manages active settings and enforces safe vs restart-required runtime reloads."""

    def __init__(
        self,
        initial: Settings,
        *,
        env_file: Path | None = Path(".env"),
    ) -> None:
        self._current = initial
        self._env_file = env_file
        self._listeners: list[Callable[[Settings], None]] = []

    @property
    def current(self) -> Settings:
        return self._current

    def on_reload(self, callback: Callable[[Settings], None]) -> None:
        self._listeners.append(callback)

    def reload(
        self,
        *,
        cli_overrides: dict[str, Any] | None = None,
        run_overrides: dict[str, Any] | None = None,
        environ: dict[str, str] | None = None,
    ) -> tuple[Settings, list[str]]:
        """Reload settings from sources without restarting.

        Returns `(updated_settings, changed_fields)` or raises `UnsafeReloadError`
        if any restart-required field changed.
        """
        candidate = load_settings(
            config_file=self._current.config_file,
            env_file=self._env_file,
            cli_overrides=cli_overrides,
            run_overrides=run_overrides,
            environ=environ,
        )

        unsafe_changed: list[str] = []
        safe_changed: list[str] = []
        for field_name in Settings.model_fields:
            old_val = getattr(self._current, field_name)
            new_val = getattr(candidate, field_name)
            if isinstance(old_val, SecretStr) and isinstance(new_val, SecretStr):
                changed = old_val.get_secret_value() != new_val.get_secret_value()
            else:
                changed = old_val != new_val
            if not changed:
                continue
            if field_name in RESTART_REQUIRED_FIELDS:
                unsafe_changed.append(field_name)
            else:
                safe_changed.append(field_name)

        if unsafe_changed:
            raise UnsafeReloadError(unsafe_changed)

        self._current = candidate
        for listener in self._listeners:
            listener(candidate)
        return candidate, safe_changed
