from __future__ import annotations

import difflib
import os
import tomllib
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from threading import RLock
from typing import Any, Mapping


class ConfigurationError(ValueError):
    """Raised when configuration is missing, malformed, or invalid."""


class RestartRequiredError(ConfigurationError):
    """Raised when a reload attempts to change restart-required settings."""


def _validate_safe_directory(raw_path: Path | str, field_name: str) -> Path:
    """Resolve a path and reject OS system folders or filesystem/drive roots."""
    raw_posix = str(raw_path).replace("\\", "/").strip()
    raw_clean = raw_posix.rstrip("/").lower() or "/"
    protected_posix = ("/etc", "/usr", "/bin", "/sbin", "/system", "/library")
    if raw_clean in {"/", "/var"} or any(
        raw_clean == p or raw_clean.startswith(p + "/") for p in protected_posix
    ):
        raise ConfigurationError(
            f"Protected system directory '{raw_path}' cannot be used for {field_name}."
        )

    try:
        resolved = Path(raw_path).expanduser().resolve()
    except (TypeError, OSError, RuntimeError) as exc:
        raise ConfigurationError(f"{field_name} must be a valid filesystem path.") from exc

    if len(resolved.parts) <= 1:
        raise ConfigurationError(
            f"Drive or filesystem root '{raw_path}' cannot be used for {field_name}."
        )

    protected_win = {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "system volume information",
        "$recycle.bin",
    }
    if len(resolved.parts) >= 2 and resolved.parts[1].lower() in protected_win:
        raise ConfigurationError(
            f"Protected Windows directory '{raw_path}' cannot be used for {field_name}."
        )
    return resolved


def _parse_bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"true", "1", "yes", "on"}:
            return True
        if norm in {"false", "0", "no", "off"}:
            return False
    raise ConfigurationError(f"{field_name} must be a boolean.")


def _parse_int(value: Any, field_name: str, *, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"{field_name} must be an integer.") from exc
    if parsed < minimum or parsed > maximum:
        raise ConfigurationError(f"{field_name} must be between {minimum} and {maximum}.")
    return parsed


def _parse_float(value: Any, field_name: str, *, minimum: float, maximum: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(f"{field_name} must be a number.") from exc
    if parsed < minimum or parsed > maximum:
        raise ConfigurationError(f"{field_name} must be between {minimum} and {maximum}.")
    return parsed


def _parse_str_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if isinstance(value, str):
        parts = [p.strip() for p in value.replace(";", ",").split(",") if p.strip()]
        return tuple(parts)
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ConfigurationError(f"{field_name} items must be non-empty strings.")
            out.append(item.strip())
        return tuple(out)
    raise ConfigurationError(f"{field_name} must be a list or comma-separated string.")


@dataclass(frozen=True)
class Settings:
    """
    Configuration precedence (highest wins):
        1. Built-in defaults
        2. TOML configuration file
        3. Environment variables (ASSISTANT_*)
        4. Explicit overrides
    """

    app_name: str = "Local Assistant"
    environment: str = "development"
    data_dir: Path = Path.home() / ".local-assistant"
    log_level: str = "INFO"
    observability_enabled: bool = True
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    api_token: str = "change-me-local-dev-token"
    allowed_workspaces: tuple[Path, ...] = ()
    rate_limit_per_minute: int = 120
    max_request_bytes: int = 1_048_576
    max_concurrent_jobs: int = 2
    max_upload_bytes: int = 10_485_760
    llm_default_model: str = "anthropic:claude-haiku-5-5"
    llm_retry_count: int = 2
    llm_retry_backoff_seconds: float = 0.2
    llm_fallback_models: tuple[str, ...] = ()
    llm_fallback_on: tuple[str, ...] = (
        "timeout",
        "rate_limit",
        "server_error",
        "auth_error",
        "invalid_output",
    )

    @classmethod
    def from_sources(
        cls,
        *,
        config_file: Path | str | None = None,
        environ: Mapping[str, str] | None = None,
        overrides: Mapping[str, Any] | None = None,
    ) -> "Settings":
        values: dict[str, Any] = {field.name: field.default for field in fields(cls)}

        if config_file is not None:
            path = Path(config_file).expanduser()
            if not path.is_file():
                raise ConfigurationError(f"Configuration file does not exist: {path}")
            try:
                with path.open("rb") as file:
                    file_values = tomllib.load(file)
            except (OSError, tomllib.TOMLDecodeError) as exc:
                raise ConfigurationError(
                    f"Unable to read configuration file '{path}': {exc}"
                ) from exc
            if not isinstance(file_values, dict):
                raise ConfigurationError("The TOML configuration root must be a table.")
            values.update(file_values)

        env = os.environ if environ is None else environ
        env_mapping = {
            "ASSISTANT_APP_NAME": "app_name",
            "ASSISTANT_ENVIRONMENT": "environment",
            "ASSISTANT_DATA_DIR": "data_dir",
            "ASSISTANT_LOG_LEVEL": "log_level",
            "ASSISTANT_OBSERVABILITY_ENABLED": "observability_enabled",
            "ASSISTANT_API_HOST": "api_host",
            "ASSISTANT_API_PORT": "api_port",
            "ASSISTANT_API_TOKEN": "api_token",
            "ASSISTANT_ALLOWED_WORKSPACES": "allowed_workspaces",
            "ASSISTANT_RATE_LIMIT_PER_MINUTE": "rate_limit_per_minute",
            "ASSISTANT_MAX_REQUEST_BYTES": "max_request_bytes",
            "ASSISTANT_MAX_CONCURRENT_JOBS": "max_concurrent_jobs",
            "ASSISTANT_MAX_UPLOAD_BYTES": "max_upload_bytes",
            "ASSISTANT_LLM_DEFAULT_MODEL": "llm_default_model",
            "ASSISTANT_LLM_RETRY_COUNT": "llm_retry_count",
            "ASSISTANT_LLM_RETRY_BACKOFF_SECONDS": "llm_retry_backoff_seconds",
            "ASSISTANT_LLM_FALLBACK_MODELS": "llm_fallback_models",
            "ASSISTANT_LLM_FALLBACK_ON": "llm_fallback_on",
        }
        for env_key in env:
            if env_key.startswith("ASSISTANT_") and env_key not in env_mapping:
                guess = difflib.get_close_matches(env_key, env_mapping.keys(), n=1)
                hint = f" Did you mean '{guess[0]}'?" if guess else ""
                raise ConfigurationError(f"Unknown environment variable '{env_key}'.{hint}")

        for env_key, setting_name in env_mapping.items():
            if env_key in env:
                values[setting_name] = env[env_key]

        if overrides:
            values.update(overrides)

        return cls._validated(values)

    @classmethod
    def _validated(cls, values: Mapping[str, Any]) -> "Settings":
        known_fields = {field.name for field in fields(cls)}
        unknown_fields = set(values) - known_fields
        if unknown_fields:
            bad = sorted(unknown_fields)
            hints = []
            for key in bad:
                guess = difflib.get_close_matches(key, known_fields, n=1)
                if guess:
                    hints.append(f"{key} -> did you mean '{guess[0]}'?")
            suffix = f" ({'; '.join(hints)})" if hints else ""
            raise ConfigurationError(
                f"Unknown configuration setting(s): {', '.join(bad)}{suffix}"
            )

        app_name = values["app_name"]
        if not isinstance(app_name, str) or not app_name.strip():
            raise ConfigurationError("app_name must be a non-empty string.")

        environment = values["environment"]
        if not isinstance(environment, str):
            raise ConfigurationError("environment must be a string.")
        environment = environment.strip().lower()
        if environment not in {"development", "testing", "production"}:
            raise ConfigurationError(
                "environment must be development, testing, or production."
            )

        log_level = values["log_level"]
        if not isinstance(log_level, str):
            raise ConfigurationError("log_level must be a string.")
        log_level = log_level.strip().upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ConfigurationError(
                "log_level must be DEBUG, INFO, WARNING, ERROR, or CRITICAL."
            )

        observability_enabled = _parse_bool(
            values["observability_enabled"], "observability_enabled"
        )
        resolved_data_dir = _validate_safe_directory(values["data_dir"], "data_dir")

        api_host = str(values["api_host"]).strip()
        if not api_host:
            raise ConfigurationError("api_host must be a non-empty string.")
        api_port = _parse_int(values["api_port"], "api_port", minimum=1, maximum=65535)
        api_token = values["api_token"]
        if not isinstance(api_token, str) or not api_token.strip():
            raise ConfigurationError("api_token must be a non-empty string.")

        raw_ws = values["allowed_workspaces"]
        if isinstance(raw_ws, str):
            ws_items = [item.strip() for item in raw_ws.split(";") if item.strip()]
        else:
            ws_items = list(raw_ws)
        allowed_workspaces = tuple(
            _validate_safe_directory(item, "allowed_workspaces") for item in ws_items
        )

        rate_limit = _parse_int(
            values["rate_limit_per_minute"],
            "rate_limit_per_minute",
            minimum=1,
            maximum=100_000,
        )
        max_bytes = _parse_int(
            values["max_request_bytes"],
            "max_request_bytes",
            minimum=512,
            maximum=50_000_000,
        )
        max_jobs = _parse_int(
            values["max_concurrent_jobs"],
            "max_concurrent_jobs",
            minimum=1,
            maximum=64,
        )
        max_upload = _parse_int(
            values["max_upload_bytes"],
            "max_upload_bytes",
            minimum=1024,
            maximum=500_000_000,
        )
        llm_default_model = values["llm_default_model"]
        if not isinstance(llm_default_model, str) or not llm_default_model.strip():
            raise ConfigurationError("llm_default_model must be a non-empty string.")
        llm_retry_count = _parse_int(
            values["llm_retry_count"], "llm_retry_count", minimum=0, maximum=10
        )
        llm_retry_backoff_seconds = _parse_float(
            values["llm_retry_backoff_seconds"],
            "llm_retry_backoff_seconds",
            minimum=0.0,
            maximum=60.0,
        )
        llm_fallback_models = _parse_str_tuple(
            values["llm_fallback_models"], "llm_fallback_models"
        )
        llm_fallback_on = _parse_str_tuple(values["llm_fallback_on"], "llm_fallback_on")

        return cls(
            app_name=app_name.strip(),
            environment=environment,
            data_dir=resolved_data_dir,
            log_level=log_level,
            observability_enabled=observability_enabled,
            api_host=api_host,
            api_port=api_port,
            api_token=api_token.strip(),
            allowed_workspaces=allowed_workspaces,
            rate_limit_per_minute=rate_limit,
            max_request_bytes=max_bytes,
            max_concurrent_jobs=max_jobs,
            max_upload_bytes=max_upload,
            llm_default_model=llm_default_model.strip(),
            llm_retry_count=llm_retry_count,
            llm_retry_backoff_seconds=llm_retry_backoff_seconds,
            llm_fallback_models=llm_fallback_models,
            llm_fallback_on=llm_fallback_on,
        )


class SettingsManager:
    """Holds active settings and supports atomic runtime reloads."""

    RUNTIME_MUTABLE = frozenset(
        {
            "log_level",
            "observability_enabled",
            "rate_limit_per_minute",
            "max_request_bytes",
            "max_concurrent_jobs",
            "max_upload_bytes",
            "llm_default_model",
            "llm_retry_count",
            "llm_retry_backoff_seconds",
            "llm_fallback_models",
            "llm_fallback_on",
        }
    )

    RESTART_REQUIRED = frozenset(
        {
            "app_name",
            "environment",
            "data_dir",
            "api_host",
            "api_port",
            "api_token",
            "allowed_workspaces",
        }
    )

    def __init__(
        self,
        settings: Settings,
        *,
        config_file: Path | str | None = None,
        environ: Mapping[str, str] | None = None,
        overrides: Mapping[str, Any] | None = None,
    ) -> None:
        self._settings = settings
        self._config_file = config_file
        self._environ = environ
        self._overrides = overrides
        self._lock = RLock()

    @property
    def current(self) -> Settings:
        with self._lock:
            return self._settings

    def reload(self, updates: Mapping[str, Any] | None = None) -> Settings:
        """Re-read sources or apply runtime-safe explicit updates atomically."""
        with self._lock:
            current = self._settings
            if updates is not None:
                merged = asdict(current)
                merged.update(updates)
                candidate = Settings._validated(merged)
            else:
                candidate = Settings.from_sources(
                    config_file=self._config_file,
                    environ=self._environ,
                    overrides=self._overrides,
                )
            changed_restart_required = [
                name
                for name in self.RESTART_REQUIRED
                if getattr(current, name) != getattr(candidate, name)
            ]
            if changed_restart_required:
                changed = ", ".join(sorted(changed_restart_required))
                raise RestartRequiredError(
                    f"The following setting(s) require an application restart: {changed}"
                )
            self._settings = candidate
            if updates is not None:
                base = dict(self._overrides or {})
                base.update(updates)
                self._overrides = base
            return self._settings
