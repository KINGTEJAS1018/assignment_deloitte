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

Copy `.env.example` to `.env` and customize `ASSISTANT_DATA_DIR` if you want data stored on another drive.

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
`<data_dir>/observability/<YYYY-MM-DD>/<run_id>/events.jsonl` and `summary.json`, with `<data_dir>/observability/latest_run.txt` pointing to the most recent run.

## Running Tests & Demonstrations (100% Offline)

```powershell
pytest
python scripts/demo_m01.py
```
