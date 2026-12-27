from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from tests.integration.test_m6_m7_prototype import _build_env


def test_m10_monitoring_forecast_quality_crash_reports_and_gaps(tmp_path: Path, monkeypatch) -> None:
    env = _build_env(tmp_path, monkeypatch)
    client: TestClient = env["client"]
    headers = env["headers"]
    try:
        asyncio.run(env["registry"].seed_defaults())
        asyncio.run(env["registry"].set_default_model("mock:echo-mini"))

        # M2 gap: task soft-delete & restore
        t = client.post("/api/v1/tasks", headers=headers, json={"title": "Restore me"})
        assert t.status_code == 201
        tid = t.json()["id"]
        assert client.delete(f"/api/v1/tasks/{tid}", headers=headers).status_code == 200
        restored = client.post(f"/api/v1/tasks/{tid}/restore", headers=headers)
        assert restored.status_code == 200 and restored.json()["deleted_at"] is None

        # M3 gap: natural-language date parse preview
        parsed = client.post("/api/v1/calendar/parse-date", headers=headers, json={
            "text": "next Friday 5pm", "timezone": "UTC",
        })
        assert parsed.status_code == 200
        assert "17:00" in parsed.json()["parsed_at"]
        assert "Friday" in parsed.json()["interpretation"]

        # Generate a real assistant run for lookup & usage report
        chat = client.post("/api/v1/assistants/chat", headers=headers, json={
            "assistant": "general", "message": "Hello world",
        })
        assert chat.status_code == 200
        runs = client.get("/api/v1/monitoring/runs", headers=headers)
        assert runs.status_code == 200 and len(runs.json()) >= 1
        rid = runs.json()[0]["run_id"]
        detail = client.get(f"/api/v1/monitoring/runs/{rid}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["private_data_included"] is False
        assert "prompt" not in detail.json() and "output_text" not in detail.json()

        # Usage report & honest forecast
        report = client.get("/api/v1/monitoring/usage/report?days=30", headers=headers)
        assert report.status_code == 200
        assert report.json()["totals"]["requests"] >= 1
        assert "limitations" in report.json()["forecast"]

        # Budget simulation ("what if my budget is X")
        sim = client.get("/api/v1/monitoring/usage/budget-simulation?budget_usd=5.0&days=30", headers=headers)
        assert sim.status_code == 200
        assert sim.json()["status"] in {"within_budget", "over_budget"}

        # Quality results & prompt comparison (real vs noise)
        for s in (0.50, 0.52, 0.48, 0.51):
            assert client.post("/api/v1/monitoring/quality/results", headers=headers, json={
                "request_type": "summary", "prompt_version": "v1", "score": s,
            }).status_code == 201
        for s in (0.85, 0.88, 0.84, 0.87):
            assert client.post("/api/v1/monitoring/quality/results", headers=headers, json={
                "request_type": "summary", "prompt_version": "v2", "score": s,
            }).status_code == 201
        summary = client.get("/api/v1/monitoring/quality/summary", headers=headers)
        assert summary.status_code == 200 and len(summary.json()) == 2
        cmp_real = client.get("/api/v1/monitoring/quality/compare?request_type=summary&left=v1&right=v2", headers=headers)
        assert cmp_real.status_code == 200
        assert cmp_real.json()["verdict"] == "real_improvement"
        assert cmp_real.json()["is_real_difference"] is True

        # Noise comparison
        for s in (0.50, 0.52, 0.49, 0.51):
            client.post("/api/v1/monitoring/quality/results", headers=headers, json={
                "request_type": "summary", "prompt_version": "v3", "score": s,
            })
        cmp_noise = client.get("/api/v1/monitoring/quality/compare?request_type=summary&left=v1&right=v3", headers=headers)
        assert cmp_noise.status_code == 200 and cmp_noise.json()["verdict"] == "noise"

        # Crash reports off by default, opt-in toggle & preview
        cr = client.get("/api/v1/monitoring/crash-reports/settings", headers=headers)
        assert cr.status_code == 200 and cr.json()["enabled"] is False and cr.json()["default"] is False
        preview = client.get("/api/v1/monitoring/crash-reports/preview", headers=headers)
        assert preview.status_code == 200
        assert "prompts" in preview.json()["excluded_fields"]
        on = client.put("/api/v1/monitoring/crash-reports/settings", headers=headers, json={"enabled": True})
        assert on.status_code == 200 and on.json()["enabled"] is True
    finally:
        asyncio.run(env["engine"].dispose())
