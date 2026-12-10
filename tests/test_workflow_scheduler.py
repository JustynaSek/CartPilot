"""Unit tests for the punctual Fly.io -> GitHub Actions workflow scheduler."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from src.core.config import Settings
from src.interfaces.api.app import create_app
from src.services.workflow_scheduler import (
    DEFAULT_SCHEDULED_WORKFLOWS,
    ScheduledWorkflow,
    next_run_time,
    run_workflow_scheduler,
    trigger_github_workflow,
)

WARSAW = ZoneInfo("Europe/Warsaw")


class TestNextRunTime:
    def test_same_day_before_trigger_in_cet_winter(self) -> None:
        # Thursday 2026-12-10 05:00 Warsaw (CET = UTC+1) -> 04:00 UTC
        # Target: Thursday 06:15 Warsaw -> 05:15 UTC
        sync_job = DEFAULT_SCHEDULED_WORKFLOWS[0]
        now_utc = datetime(2026, 12, 10, 4, 0, tzinfo=UTC)

        result = next_run_time(sync_job, now_utc)

        assert result == datetime(2026, 12, 10, 5, 15, tzinfo=UTC)
        assert result.astimezone(WARSAW).hour == 6
        assert result.astimezone(WARSAW).minute == 15

    def test_same_day_exact_or_after_trigger_moves_to_next_weekday(self) -> None:
        # Thursday 2026-12-10 06:15 Warsaw (05:15 UTC) -> Monday 2026-12-14 06:15 Warsaw
        sync_job = DEFAULT_SCHEDULED_WORKFLOWS[0]
        now_utc = datetime(2026, 12, 10, 5, 15, tzinfo=UTC)

        result = next_run_time(sync_job, now_utc)

        assert result == datetime(2026, 12, 14, 5, 15, tzinfo=UTC)
        assert result.astimezone(WARSAW).weekday() == 0  # Monday

    def test_cest_summer_dst_preserves_local_0615(self) -> None:
        # Monday 2026-07-06 05:00 Warsaw (CEST = UTC+2 -> 03:00 UTC)
        # Target: Monday 06:15 Warsaw -> 04:15 UTC (not 05:15 UTC!)
        sync_job = DEFAULT_SCHEDULED_WORKFLOWS[0]
        now_utc = datetime(2026, 7, 6, 3, 0, tzinfo=UTC)

        result = next_run_time(sync_job, now_utc)

        assert result == datetime(2026, 7, 6, 4, 15, tzinfo=UTC)
        assert result.astimezone(WARSAW).hour == 6
        assert result.astimezone(WARSAW).minute == 15

    def test_friday_briefing_schedule(self) -> None:
        # Thursday evening -> Friday 07:30 Warsaw (06:30 UTC in winter)
        briefing_job = DEFAULT_SCHEDULED_WORKFLOWS[1]
        now_utc = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)

        result = next_run_time(briefing_job, now_utc)

        assert result == datetime(2026, 12, 11, 6, 30, tzinfo=UTC)
        assert result.astimezone(WARSAW).weekday() == 4  # Friday


class TestTriggerGithubWorkflow:
    @pytest.mark.asyncio
    async def test_sends_expected_dispatch_request(self) -> None:
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("Authorization")
            captured["accept"] = request.headers.get("Accept")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(204)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            status = await trigger_github_workflow(
                repo="JustynaSek/CartPilot",
                workflow_file="sync-flyers.yml",
                token="dummy-github-workflow-token",
                ref="main",
                http_client=client,
            )

        assert status == 204
        assert captured["method"] == "POST"
        assert captured["url"] == (
            "https://api.github.com/repos/JustynaSek/CartPilot/"
            "actions/workflows/sync-flyers.yml/dispatches"
        )
        assert captured["auth"] == "Bearer dummy-github-workflow-token"
        assert captured["accept"] == "application/vnd.github+json"
        assert captured["body"] == {"ref": "main"}

    @pytest.mark.asyncio
    async def test_raises_runtime_error_without_leaking_token_on_failure(self) -> None:
        secret_token = "dummy-secret-workflow-token-value"

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text="Resource not accessible by personal access token")

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(RuntimeError, match="HTTP 403") as exc_info:
                await trigger_github_workflow(
                    repo="JustynaSek/CartPilot",
                    workflow_file="sync-flyers.yml",
                    token=secret_token,
                    http_client=client,
                )

        assert secret_token not in str(exc_info.value)


class TestSchedulerLoop:
    @pytest.mark.asyncio
    async def test_retries_once_on_transient_error_and_does_not_double_fire(self) -> None:
        calls: list[str] = []
        sleeps: list[float] = []
        attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            calls.append(request.url.path)
            if attempts == 1:
                return httpx.Response(502, text="Bad Gateway")
            return httpx.Response(204)

        async def fake_sleep(seconds: float) -> None:
            sleeps.append(seconds)

        # Fixed clock at Thursday 06:10 Warsaw (05:10 UTC) -> 300s until 06:15 Warsaw
        now_utc = datetime(2026, 12, 10, 5, 10, tzinfo=UTC)
        job = ScheduledWorkflow(
            workflow_file="sync-flyers.yml",
            weekdays=(0, 3),
            hour=6,
            minute=15,
        )

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            await run_workflow_scheduler(
                repo="JustynaSek/CartPilot",
                token="dummy-github-workflow-token",
                jobs=(job,),
                now_fn=lambda: now_utc,
                sleep_fn=fake_sleep,
                http_client=client,
                retry_delay_seconds=5.0,
                max_iterations=2,
            )

        # Iteration 1: slept 300s, failed (502), slept 5s retry, succeeded (204).
        # Iteration 2: jumped to Monday (4 days later), did NOT double-fire Thursday!
        assert len(calls) == 3
        assert sleeps[0] == pytest.approx(300.0)
        assert sleeps[1] == pytest.approx(5.0)
        assert sleeps[2] > 3 * 24 * 3600  # Next Monday


class TestFastApiLifespanIntegration:
    def test_lifespan_starts_and_cancels_scheduler_cleanly(self) -> None:
        settings = Settings(
            github_workflow_token=SecretStr("dummy-github-workflow-token"),
            github_repo="JustynaSek/CartPilot",
            scheduler_enabled=True,
        )
        app = create_app(settings, run_telegram_bot=False, run_scheduler=True)

        with TestClient(app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
            assert resp.json() == {"status": "ok"}

    def test_lifespan_without_token_does_not_crash(self) -> None:
        settings = Settings(
            github_workflow_token=None,
            scheduler_enabled=True,
        )
        app = create_app(settings, run_telegram_bot=False, run_scheduler=True)

        with TestClient(app) as client:
            resp = client.get("/health")
            assert resp.status_code == 200
