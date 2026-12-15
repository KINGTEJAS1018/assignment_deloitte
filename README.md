# Local Desktop Assistant — Backend & Agent Layer

A local-first, privacy-preserving backend and agent layer built milestone-by-milestone in Python.

## Ground Rules
- **Local first:** All data, state, logs, and observability records stay on your machine under `ASSISTANT_DATA_DIR`.
- **Only LLM API calls leave the machine:** No analytics, no cloud databases, no external observability SaaS.
- **SQLite only:** No Redis, Celery, Kubernetes, or external database servers.
- **Never commit secrets:** Copy `.env.example` to `.env` locally; `.env` and `data/` are gitignored.

## Quick Setup (Reproducible)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --no-build-isolation -e ".[dev]"
```

Copy `.env.example` to `.env` and customize `ASSISTANT_DATA_DIR` if you want data stored on another drive. Note: protected OS directories (e.g., `C:\Windows`, `C:\Program Files`, `/etc`, `/usr`) and drive roots are blocked by validation for safety.

### Optional Docker Setup
For portable containerized execution with persistent local data:
```powershell
docker build -t local-desktop-assistant:m1 .
docker run --rm -v "${PWD}\data:/app/data" local-desktop-assistant:m1
```

## Configuration Precedence (Highest to Lowest)
1. Per-run overrides (`run_overrides`)
2. CLI flags (`--data-dir`, etc.)
3. Process environment variables (`ASSISTANT_*`, `OPENAI_API_KEY`, etc.)
4. `.env` file
5. User config file (`config.toml` or `config.json`)
6. Built-in defaults

### Safe Runtime Reload vs Restart-Required Settings
- **Hot-reloadable without restart:** `log_level`, `log_format`, `rate_limit_per_minute`, `llm_timeout_seconds`, `llm_max_retries`, `default_model`
- **Restart-required:** `data_dir`, `config_file`, `db_filename`, `api_host`, `api_port`, `api_token`

## Finding Logs & Observability Traces
Run:
```powershell
assistant paths
assistant runs
```
Observability records are written per run under:
`<data_dir>/observability/<YYYY-MM-DD>/<run_id>/events.jsonl` and `summary.json`, with `<data_dir>/observability/latest_run.txt` pointing to the most recent run. Logs and traces include both ISO-8601 UTC timestamps (`timestamp`) and numeric UNIX epoch timestamps (`timestamp_unix`), and M3 FastAPI middleware (`asgi-correlation-id`) bridges HTTP request IDs directly into `run_id`.

## Seed Data Conventions (from `seed_data_info.pdf`)
- Synthetic persona/world for tests & M2+ seed loading: **Meera Iyer**, program manager at **Lumora Systems** (Bengaluru, `Asia/Kolkata`, reference dates in early March 2026, projects **Alpha** and **Beacon**).
- Tests explicitly exercise mixed Hindi-English/UTF-8 snippets, `Asia/Kolkata` timezone math, and synthetic credential scrubbing without committing real user data.

## Running Tests & Demonstrations (100% Offline)

```powershell
pytest
python scripts/demo_m01.py
```
