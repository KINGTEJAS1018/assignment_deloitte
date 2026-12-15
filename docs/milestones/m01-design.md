# Milestone 1 — Design Note: Foundation & Python Core

## Architecture Decisions
1. **Strict Layered Settings (`src/assistant/core/config.py`):**
   - Used `pydantic-settings` with `extra="forbid"` so configuration typos fail immediately with `difflib` suggestions rather than being silently ignored.
   - Partitioned settings into `HOT_RELOADABLE_FIELDS` and `RESTART_REQUIRED_FIELDS` enforced by `SettingsManager.reload()`. Attempting to hot-reload storage paths or auth tokens raises `UnsafeReloadError` and leaves active state untouched.
2. **Relocatable Data Directory & Relative Paths:**
   - All storage paths (`logs`, `observability`) resolve dynamically from `Settings.resolved_data_dir`. Domain models (e.g., `Note.rel_path`) store relative paths so moving `data_dir` to another drive requires zero record rewriting.
3. **Versioned Domain Models (`src/assistant/core/models.py`):**
   - `DomainModel` embeds `schema_version`, timezone-aware UTC timestamps, and an explicit `@register_upcaster` migration hook (`load_versioned_model`) so older persisted payloads remain readable across future releases.
   - `CalendarEvent` validates IANA timezones via `zoneinfo` and supports events crossing midnight cleanly.
4. **Secret-Safe Logging & Local Observability (`logging.py`, `observability.py`):**
   - `SecretScrubber` masks both registered `SecretStr` values and common token/key regexes before anything reaches console logs, `assistant.jsonl`, or per-run observability files.
   - `ObservabilitySystem` writes zero-external-dependency JSONL/JSON records grouped by `<data_dir>/observability/<YYYY-MM-DD>/<run_id>/` with `latest_run.txt` for easy discovery.

## Deviations / Notes
- Used Python stdlib `argparse` in `src/assistant/cli.py` for M1 to keep the initial dependency footprint minimal (`pydantic`, `pydantic-settings`, `tzdata`, `pytest`); will expand with full operational commands in M10.
