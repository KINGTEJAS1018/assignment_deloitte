# Milestone 1 — Before You Code Plan: Foundation & Python Core

## 1. Objective
Establish the foundational Python package for the Local Desktop Assistant (`src/assistant/`) with reproducible installation, multi-source validated configuration, safe runtime settings reload, shared forward-compatible domain models, secret-safe logging, a local-only per-run observability system, and an offline `pytest` suite.

## 2. Risks Identified
1. **Path lock-in across moves:** If any module stores absolute file paths inside configuration or domain models, moving `data_dir` (e.g., to an external drive) will break existing data.
2. **Windows encoding pitfalls:** Python on Windows defaults `open()` to `cp1252`, risking `UnicodeEncodeError`/`UnicodeDecodeError` when handling emojis, non-Latin scripts, or unusual characters.
3. **Silent configuration typos:** Permissive config parsing silently ignores misspelled keys, leaving users confused about why a setting had no effect.
4. **Secret leakage:** API keys, bearer tokens, or sensitive values could accidentally appear in exception tracebacks, console logs, or observability JSONL files.
5. **Unsafe runtime reloads:** Allowing `data_dir` or `api_token` to mutate mid-flight without restart could split data across two directories or invalidate active sessions unpredictably.

## 3. Assumptions
- Python 3.11+ is available and all data/observability stays strictly local (`data_dir`, no external telemetry tools).
- All timestamps are stored timezone-aware (`UTC` internally, preserving user IANA timezone where applicable) so events crossing midnight or DST boundaries remain accurate.
- User settings files use TOML (stdlib `tomllib` for reading) or JSON so no exotic parsers are needed.

## 4. Brief Ambiguities & Gaps (see `docs/gap-log.md` for full rationale)
- **Settings precedence order:** Not specified -> Defined as: `per-run overrides > CLI arguments > environment variables / .env > config.toml > built-in defaults`.
- **Runtime-safe vs restart-required settings:** Not specified -> Explicitly partitioned in `Settings` metadata (`HOT_RELOADABLE_FIELDS` vs `RESTART_REQUIRED_FIELDS`).
- **Observability storage layout:** Not specified -> `<data_dir>/observability/<YYYY-MM-DD>/<run_id>/events.jsonl` plus `summary.json`, plus a `latest` discovery helper / `assistant paths` CLI command.
- **Shared model evolution:** M2 builds on M1's "models that change over time" -> Every shared domain model carries `schema_version` and an upcasting registry so older saved payloads open cleanly in newer releases.

## 5. Definition of Done
- Fresh environment can install from `pyproject.toml` and run `pytest` offline with zero network/LLM calls.
- Config typos raise clear, actionable errors with closest-match suggestions.
- `data_dir` can be relocated cleanly with zero hardcoded paths.
- Runtime reload succeeds for safe fields and rejects unsafe fields clearly.
- Logs and observability records capture `run_id`, timestamp, duration, cost (if any), and status while redacting all secrets.
- `scripts/demo_m01.py` runs end-to-end cleanly, `m01-design.md` is written, and Git history is clean and tagged `m1`.
