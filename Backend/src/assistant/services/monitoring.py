"""M10 monitoring: privacy-safe run lookup, usage/cost forecast, budget simulation, quality comparisons & opt-in crash reports."""
from __future__ import annotations

import json
import math
import platform
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, text

from assistant.db.models import (
    AuditRecordRow,
    LLMModelRow,
    LLMUsageRow,
    QualityEvalResultRow,
    utc_now,
)
from assistant.errors import NotFoundError


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _variance(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = _mean(values)
    return sum((x - m) ** 2 for x in values) / (len(values) - 1)


def _std_dev(values: list[float]) -> float:
    return math.sqrt(_variance(values))


class MonitoringService:
    """Privacy-safe observability, honest forecasting, statistical prompt comparisons & opt-in crash reporting."""

    def __init__(self, sessions: Any, *, run_tracker: Any = None, alembic_revision: str | None = None) -> None:
        self._sessions = sessions
        self._tracker = run_tracker
        self._alembic_revision = alembic_revision

    async def lookup_run(self, run_id: str) -> dict[str, Any]:
        """Look up what assistants did for a run_id with time and cost, WITHOUT private data."""
        async with self._sessions() as session:
            usage_rows = (await session.execute(
                select(LLMUsageRow).where(LLMUsageRow.run_id == run_id).order_by(LLMUsageRow.created_at)
            )).scalars().all()
            audit_rows = (await session.execute(
                select(AuditRecordRow).order_by(AuditRecordRow.sequence.desc()).limit(200)
            )).scalars().all()

        tracker_run = None
        if self._tracker is not None:
            for item in self._tracker.list_runs(limit=200):
                if item.get("run_id") == run_id:
                    tracker_run = {
                        "run_id": item.get("run_id"),
                        "status": item.get("status"),
                        "duration_ms": item.get("duration_ms"),
                        "started_at": item.get("started_at"),
                    }
                    break

        if not usage_rows and tracker_run is None:
            raise NotFoundError("run", run_id)

        steps: list[dict[str, Any]] = []
        total_cost = 0.0
        total_in = 0
        total_out = 0
        assistants: list[str] = []
        models: list[str] = []
        for row in usage_rows:
            total_cost += float(row.cost_usd or 0.0)
            total_in += int(row.input_tokens or 0)
            total_out += int(row.output_tokens or 0)
            if row.assistant_name not in assistants:
                assistants.append(row.assistant_name)
            if row.model_id not in models:
                models.append(row.model_id)
            steps.append({
                "assistant": row.assistant_name,
                "model_id": row.model_id,
                "provider": row.provider,
                "attempt_number": row.attempt_number,
                "status": row.status,
                "prompt_version": row.prompt_version,
                "selected_reason": row.selected_reason,
                "input_tokens": row.input_tokens,
                "output_tokens": row.output_tokens,
                "cost_usd": round(float(row.cost_usd or 0.0), 6),
                "created_at": row.created_at.isoformat() if row.created_at else None,
            })

        return {
            "run_id": run_id,
            "private_data_included": False,
            "status": tracker_run["status"] if tracker_run else (steps[-1]["status"] if steps else "unknown"),
            "duration_ms": tracker_run.get("duration_ms") if tracker_run else None,
            "assistants": assistants,
            "models": models,
            "attempts": len(steps),
            "input_tokens": total_in,
            "output_tokens": total_out,
            "total_cost_usd": round(total_cost, 6),
            "steps": steps,
            "audit_event_count": len(audit_rows),
        }

    async def list_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(LLMUsageRow).order_by(LLMUsageRow.created_at.desc()).limit(limit * 5)
            )).scalars().all()
        grouped: dict[str, dict[str, Any]] = {}
        for row in rows:
            rid = row.run_id or row.id
            entry = grouped.setdefault(rid, {
                "run_id": rid,
                "assistants": [],
                "attempts": 0,
                "total_cost_usd": 0.0,
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            })
            if row.assistant_name not in entry["assistants"]:
                entry["assistants"].append(row.assistant_name)
            entry["attempts"] += 1
            entry["total_cost_usd"] = round(entry["total_cost_usd"] + float(row.cost_usd or 0.0), 6)
        return list(grouped.values())[:limit]

    async def usage_report(self, *, days: int = 30) -> dict[str, Any]:
        cutoff = utc_now() - timedelta(days=days)
        async with self._sessions() as session:
            rows = (await session.execute(
                select(LLMUsageRow).order_by(LLMUsageRow.created_at)
            )).scalars().all()

        daily: dict[str, dict[str, Any]] = defaultdict(lambda: {"requests": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
        by_assistant: dict[str, dict[str, Any]] = defaultdict(lambda: {"requests": 0, "cost_usd": 0.0})
        by_model: dict[str, dict[str, Any]] = defaultdict(lambda: {"requests": 0, "cost_usd": 0.0})
        total_cost = 0.0
        total_requests = 0
        total_in = 0
        total_out = 0

        for row in rows:
            dt = row.created_at
            if dt is not None and dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt is not None and dt < cutoff:
                continue
            day_key = dt.date().isoformat() if dt else "unknown"
            cost = float(row.cost_usd or 0.0)
            daily[day_key]["requests"] += 1
            daily[day_key]["input_tokens"] += int(row.input_tokens or 0)
            daily[day_key]["output_tokens"] += int(row.output_tokens or 0)
            daily[day_key]["cost_usd"] = round(daily[day_key]["cost_usd"] + cost, 6)
            by_assistant[row.assistant_name]["requests"] += 1
            by_assistant[row.assistant_name]["cost_usd"] = round(by_assistant[row.assistant_name]["cost_usd"] + cost, 6)
            by_model[row.model_id]["requests"] += 1
            by_model[row.model_id]["cost_usd"] = round(by_model[row.model_id]["cost_usd"] + cost, 6)
            total_cost += cost
            total_requests += 1
            total_in += int(row.input_tokens or 0)
            total_out += int(row.output_tokens or 0)

        active_days = len(daily)
        avg_daily_cost = (total_cost / max(1, active_days)) if total_requests else 0.0
        forecast_30d = round(avg_daily_cost * 30.0, 6)
        confidence = "insufficient_data" if active_days < 3 else ("low" if active_days < 14 else "medium")
        return {
            "window_days": days,
            "active_days": active_days,
            "totals": {
                "requests": total_requests,
                "input_tokens": total_in,
                "output_tokens": total_out,
                "cost_usd": round(total_cost, 6),
            },
            "daily_series": [{"date": k, **v} for k, v in sorted(daily.items())],
            "by_assistant": [{"assistant": k, **v} for k, v in sorted(by_assistant.items())],
            "by_model": [{"model_id": k, **v} for k, v in sorted(by_model.items())],
            "forecast": {
                "horizon_days": 30,
                "avg_daily_cost_usd": round(avg_daily_cost, 6),
                "projected_cost_usd": forecast_30d,
                "confidence": confidence,
                "limitations": "Linear projection from recent active days only. Cannot predict future traffic spikes, prompt length changes, or provider price updates.",
            },
        }

    async def budget_simulation(self, *, budget_usd: float, days: int = 30) -> dict[str, Any]:
        if budget_usd < 0 or not math.isfinite(budget_usd):
            raise ValueError("budget_usd must be finite and non-negative.")
        report = await self.usage_report(days=days)
        avg_daily = report["forecast"]["avg_daily_cost_usd"]
        projected = report["forecast"]["projected_cost_usd"]
        days_until_exhausted = round(budget_usd / avg_daily, 1) if avg_daily > 0 else None
        daily_allowance = round(budget_usd / 30.0, 6)
        surplus = round(budget_usd - projected, 6)

        cheaper_model = None
        if surplus < 0:
            async with self._sessions() as session:
                models = (await session.execute(
                    select(LLMModelRow).where(LLMModelRow.is_enabled.is_(True))
                )).scalars().all()
            if models:
                cheapest = min(models, key=lambda m: (m.input_cost_per_1k + m.output_cost_per_1k))
                cheaper_model = {
                    "id": cheapest.id,
                    "input_cost_per_1k": cheapest.input_cost_per_1k,
                    "output_cost_per_1k": cheapest.output_cost_per_1k,
                }

        return {
            "budget_usd": round(budget_usd, 6),
            "projected_30d_cost_usd": projected,
            "surplus_or_deficit_usd": surplus,
            "status": "within_budget" if surplus >= 0 else "over_budget",
            "daily_allowance_usd": daily_allowance,
            "current_avg_daily_cost_usd": avg_daily,
            "estimated_days_until_exhausted": days_until_exhausted,
            "recommended_cheaper_model": cheaper_model,
            "confidence": report["forecast"]["confidence"],
            "note": report["forecast"]["limitations"],
        }

    async def record_quality_result(
        self,
        *,
        request_type: str,
        prompt_version: str,
        score: float,
        notes: str = "",
    ) -> dict[str, Any]:
        if not (0.0 <= score <= 1.0):
            raise ValueError("Score must be between 0.0 and 1.0.")
        async with self._sessions() as session:
            row = QualityEvalResultRow(
                id=str(uuid.uuid4()),
                request_type=request_type.strip(),
                prompt_version=prompt_version.strip(),
                score=float(score),
                notes=notes,
            )
            session.add(row)
            await session.commit()
            return {
                "id": row.id,
                "request_type": row.request_type,
                "prompt_version": row.prompt_version,
                "score": row.score,
                "notes": row.notes,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }

    async def quality_summary(self) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (await session.execute(select(QualityEvalResultRow))).scalars().all()
        groups: dict[tuple[str, str], list[float]] = defaultdict(list)
        for row in rows:
            groups[(row.request_type, row.prompt_version)].append(float(row.score))
        return [
            {
                "request_type": rt,
                "prompt_version": pv,
                "count": len(vals),
                "mean_score": round(_mean(vals), 4),
                "std_dev": round(_std_dev(vals), 4),
            }
            for (rt, pv), vals in sorted(groups.items())
        ]

    async def compare_prompts(self, *, request_type: str, left_version: str, right_version: str) -> dict[str, Any]:
        async with self._sessions() as session:
            rows = (await session.execute(
                select(QualityEvalResultRow).where(QualityEvalResultRow.request_type == request_type)
            )).scalars().all()
        left = [float(r.score) for r in rows if r.prompt_version == left_version]
        right = [float(r.score) for r in rows if r.prompt_version == right_version]
        if not left or not right:
            return {
                "request_type": request_type,
                "left_version": left_version,
                "right_version": right_version,
                "left_count": len(left),
                "right_count": len(right),
                "verdict": "insufficient_data",
                "is_real_difference": False,
                "explanation": "Both prompt versions need at least one recorded score.",
            }
        m_l, m_r = _mean(left), _mean(right)
        diff = m_r - m_l
        if len(left) < 3 or len(right) < 3:
            return {
                "request_type": request_type,
                "left_version": left_version,
                "right_version": right_version,
                "left_count": len(left),
                "right_count": len(right),
                "left_mean": round(m_l, 4),
                "right_mean": round(m_r, 4),
                "diff": round(diff, 4),
                "t_stat": None,
                "verdict": "insufficient_data",
                "is_real_difference": False,
                "explanation": "Too few samples (<3 per version) to separate a real difference from noise.",
            }
        se = math.sqrt((_variance(left) / len(left)) + (_variance(right) / len(right)))
        if se == 0.0:
            is_real = abs(diff) > 1e-6
            t_stat = None
        else:
            t_stat = round(diff / se, 3)
            # Conservative threshold (~95% two-sided rule-of-thumb without scipy)
            is_real = abs(t_stat) >= 2.0
        if not is_real:
            verdict = "noise"
            explanation = f"Difference ({diff:+.4f}) is within random variation (could just be noise)."
        elif diff > 0:
            verdict = "real_improvement"
            explanation = f"'{right_version}' outperforms '{left_version}' by {diff:+.4f} (likely a real improvement)."
        else:
            verdict = "real_regression"
            explanation = f"'{right_version}' underperforms '{left_version}' by {diff:+.4f} (likely a real regression)."
        return {
            "request_type": request_type,
            "left_version": left_version,
            "right_version": right_version,
            "left_count": len(left),
            "right_count": len(right),
            "left_mean": round(m_l, 4),
            "right_mean": round(m_r, 4),
            "diff": round(diff, 4),
            "t_stat": t_stat,
            "verdict": verdict,
            "is_real_difference": is_real,
            "explanation": explanation,
        }

    async def crash_report_settings(self, *, enabled: bool | None = None) -> dict[str, Any]:
        async with self._sessions() as session:
            if enabled is not None:
                await session.execute(text("BEGIN IMMEDIATE"))
                await session.execute(
                    text("INSERT INTO safety_state(key,value) VALUES ('crash_reports_enabled',:value) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value"),
                    {"value": json.dumps(bool(enabled))},
                )
                await session.commit()
            value = (await session.execute(
                text("SELECT value FROM safety_state WHERE key='crash_reports_enabled'")
            )).scalar_one_or_none()
        return {"enabled": value == "true", "default": False}

    async def crash_report_preview(self) -> dict[str, Any]:
        settings = await self.crash_report_settings()
        async with self._sessions() as session:
            error_count = (await session.execute(
                select(LLMUsageRow).where(LLMUsageRow.status != "success")
            )).scalars().all()
        return {
            "opt_in_enabled": settings["enabled"],
            "would_send": {
                "app_version": "0.1.0",
                "alembic_revision": self._alembic_revision,
                "python_version": platform.python_version(),
                "os": platform.system(),
                "llm_error_count": len(error_count),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            },
            "excluded_fields": ["prompts", "outputs", "api_tokens", "file_paths", "notes", "tasks", "memory"],
            "note": "Crash reports are OFF by default and never sent automatically without explicit opt-in.",
        }
