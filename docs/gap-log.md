# Assumption & Gap Log

This log records ambiguities and unstated requirements discovered in the assignment brief, our chosen resolution, and the rationale.

| ID | Milestone | Gap / Ambiguity in Brief | Resolution Chosen | Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **GAP-01** | M1 | Exact precedence order for multi-source settings is not specified. | `per-run override > CLI flags > env vars / .env > user config file (TOML/JSON) > built-in defaults`. | Matches 12-factor expectations and lets per-run overrides (Stretch) test changes without editing files. |
| **GAP-02** | M1 | Which settings are safe to hot-reload vs require restart is left open. | **Hot-reloadable:** `log_level`, `log_format`, `rate_limit_per_minute`, `llm_timeout_seconds`, `llm_max_retries`, `default_model`. **Restart-required:** `data_dir`, `api_host`, `api_port`, `api_token`, `db_filename`. | Mutating storage paths, network bindings, or auth tokens mid-flight causes split-brain state or dropped connections. |
| **GAP-03** | M1 | Observability folder structure and format are left open. | `<data_dir>/observability/<YYYY-MM-DD>/<run_id>/events.jsonl` + `summary.json`, plus `assistant paths` CLI helper. | Date-partitioned folders keep directories manageable; JSONL is append-safe, streamable, human-inspectable, and tool-friendly without external services. |
| **GAP-04** | M1 | Config validation behavior on typos is implied by Priya's scenario. | Use Pydantic `extra="forbid"` and format errors with `difflib.get_close_matches` suggestions. | Prevents silent misconfiguration when a user mistypes a key in `.env` or `config.toml`. |
| **GAP-05** | M1 | "Models that change over time" (referenced by M2) needs a concrete compatibility mechanism. | Include `schema_version: int = 1` on `DomainModel` plus an explicit `upcast_payload()` registry for reading older saved JSON payloads. | Ensures notes/events saved in v1 continue to open cleanly in v2+ releases. |
