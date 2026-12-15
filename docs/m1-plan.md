# M1 — Foundation and Python Core (Revisited Plan)

## Goal
Keep the minimal, easy-to-explain M1 baseline (`config.py`, `logging_setup.py`, `observability.py`), while closing the remaining assignment gaps needed by M2 and M3.

## Assumptions and Decisions
- **Precedence:** built-in defaults < flat TOML file < environment variables (`ASSISTANT_*`) < explicit `overrides`.
- **Safe vs. restart-required reload:** `SettingsManager.reload()` permits runtime updates to `log_level`, `observability_enabled`, `rate_limit_per_minute`, and `max_request_bytes`; rejects changes to `app_name`, `environment`, `data_dir`, `api_host`, `api_port`, `api_token`, and `allowed_workspaces` atomically.
- **Protected directory guard:** Reject drive/filesystem roots (`/`, `C:\`) and OS folders (`C:\Windows`, `C:\Program Files`, `C:\ProgramData`, `/etc`, `/usr`, `/bin`, `/sbin`, `/System`, `/Library`) for `data_dir` and `allowed_workspaces`.
- **Dual timestamps & correlation:** Emit both ISO-8601 UTC and numeric UNIX epoch timestamps in logs (`app.log`) and run traces (`runs/runs.jsonl`), and allow `RunTracker.track(run_id=...)` so M3 HTTP request IDs flow directly into M1 observability.
- **Local-first & secrets:** Zero network calls, zero telemetry; credentials and bearer tokens are scrubbed before writing logs.

## Definition of Done
- Reproducible `.venv` install from `pyproject.toml` + `.env.example` / `config.example.toml` + `.gitignore`.
- Offline unit and integration tests verify precedence, protected OS folder rejection, atomic runtime reload, secret redaction, and run correlation.
