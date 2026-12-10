"""Lightweight asyncio scheduler that dispatches GitHub Actions workflows on time.

Why this exists:
GitHub Actions' built-in ``schedule`` cron is best-effort and frequently delayed by
hours (or skipped completely during load spikes). Meanwhile, our Fly.io app is
already running 24/7, while heavy flyer scraping (including Biedronka via Playwright
Chromium) runs for free on GitHub's 7 GB runners.

This scheduler runs as a tiny background ``asyncio.Task`` inside the Fly.io FastAPI
process and sends a ``workflow_dispatch`` HTTP POST to GitHub's REST API at exact
Europe/Warsaw wall-clock times (handling CET/CEST transitions automatically).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
DEFAULT_TIMEZONE = "Europe/Warsaw"


@dataclass(frozen=True, slots=True)
class ScheduledWorkflow:
    """Definition of a recurring GitHub Actions workflow trigger in local wall-clock time."""

    workflow_file: str
    weekdays: tuple[int, ...]  # Monday=0 ... Sunday=6
    hour: int
    minute: int
    timezone: str = DEFAULT_TIMEZONE
    inputs: dict[str, str] | None = None


DEFAULT_SCHEDULED_WORKFLOWS: tuple[ScheduledWorkflow, ...] = (
    # Mondays & Thursdays at 06:15 Warsaw time (fresh flyers + email digest)
    ScheduledWorkflow(
        workflow_file="sync-flyers.yml",
        weekdays=(0, 3),
        hour=6,
        minute=15,
        timezone=DEFAULT_TIMEZONE,
    ),
    # Fridays at 07:30 Warsaw time (weekly Telegram proactive briefing)
    ScheduledWorkflow(
        workflow_file="proactive-briefing.yml",
        weekdays=(4,),
        hour=7,
        minute=30,
        timezone=DEFAULT_TIMEZONE,
    ),
)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def next_run_time(job: ScheduledWorkflow, now_utc: datetime) -> datetime:
    """Return the next UTC trigger datetime strictly after ``now_utc`` for ``job``.

    Uses ``ZoneInfo(job.timezone)`` so DST transitions (CET +01:00 <-> CEST +02:00)
    always preserve the intended local wall-clock hour and minute.
    """
    if not job.weekdays:
        raise ValueError(
            f"ScheduledWorkflow {job.workflow_file!r} must specify at least one weekday."
        )

    now_utc = _ensure_utc(now_utc)

    tz = ZoneInfo(job.timezone)
    local_now = now_utc.astimezone(tz)
    base_date = local_now.date()

    for day_offset in range(0, 8):
        candidate_date = base_date + timedelta(days=day_offset)
        if candidate_date.weekday() not in job.weekdays:
            continue
        candidate_local = datetime(
            candidate_date.year,
            candidate_date.month,
            candidate_date.day,
            job.hour,
            job.minute,
            0,
            tzinfo=tz,
        )
        candidate_utc = candidate_local.astimezone(UTC)
        if candidate_utc > now_utc:
            return candidate_utc

    raise RuntimeError(f"Could not compute next run time for {job.workflow_file!r}.")


async def trigger_github_workflow(
    *,
    repo: str,
    workflow_file: str,
    token: str,
    ref: str = "main",
    inputs: dict[str, str] | None = None,
    http_client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 20.0,
) -> int:
    """Dispatch a GitHub Actions workflow via ``workflow_dispatch`` REST API.

    Returns the HTTP status code (``204`` on success) and raises ``RuntimeError``
    on non-2xx responses (without ever logging or leaking the token).
    """
    url = f"{GITHUB_API_BASE}/repos/{repo}/actions/workflows/{workflow_file}/dispatches"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "CartPilot-Scheduler",
    }
    payload: dict[str, object] = {"ref": ref}
    if inputs:
        payload["inputs"] = inputs

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=timeout_seconds)
    try:
        response = await client.post(url, headers=headers, json=payload)
    finally:
        if owns_client:
            await client.aclose()

    if response.status_code not in (200, 201, 204):
        snippet = response.text[:300].strip()
        raise RuntimeError(
            f"GitHub workflow_dispatch failed for {workflow_file} "
            f"(HTTP {response.status_code}): {snippet}"
        )

    return response.status_code


async def _dispatch_with_retry(
    *,
    repo: str,
    job: ScheduledWorkflow,
    token: str,
    ref: str,
    http_client: httpx.AsyncClient | None,
    sleep_fn: Callable[[float], Awaitable[None]],
    retry_delay_seconds: float,
) -> bool:
    """Trigger a single workflow with one automatic retry on transient failures."""
    for attempt in (1, 2):
        try:
            status = await trigger_github_workflow(
                repo=repo,
                workflow_file=job.workflow_file,
                token=token,
                ref=ref,
                inputs=job.inputs,
                http_client=http_client,
            )
            logger.info(
                "Dispatched GitHub workflow %s on %s@%s (HTTP %d, attempt %d).",
                job.workflow_file,
                repo,
                ref,
                status,
                attempt,
            )
            return True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if attempt == 1:
                logger.warning(
                    "Transient error dispatching %s (attempt 1): %s — retrying in %.0fs.",
                    job.workflow_file,
                    exc,
                    retry_delay_seconds,
                )
                await sleep_fn(retry_delay_seconds)
            else:
                logger.error(
                    "Failed to dispatch %s after 2 attempts: %s",
                    job.workflow_file,
                    exc,
                )
    return False


async def run_workflow_scheduler(
    *,
    repo: str,
    token: str,
    ref: str = "main",
    jobs: Sequence[ScheduledWorkflow] = DEFAULT_SCHEDULED_WORKFLOWS,
    now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    http_client: httpx.AsyncClient | None = None,
    retry_delay_seconds: float = 60.0,
    max_iterations: int | None = None,
) -> None:
    """Run an endless resilient background loop dispatching scheduled GitHub workflows."""
    if not jobs:
        logger.info("Workflow scheduler has no jobs configured — exiting.")
        return

    logger.info(
        "Workflow scheduler started for %s@%s (%d scheduled workflows).",
        repo,
        ref,
        len(jobs),
    )

    # Track the latest target timestamp we have already dispatched so waking up a few
    # milliseconds early (or a fast mock clock) can never double-fire the same slot.
    min_after_utc: datetime | None = None
    iterations = 0

    try:
        while max_iterations is None or iterations < max_iterations:
            now_utc = _ensure_utc(now_fn())

            search_from = max(now_utc, min_after_utc) if min_after_utc is not None else now_utc
            scheduled = [(next_run_time(job, search_from), job) for job in jobs]
            next_target_utc = min(ts for ts, _ in scheduled)
            due_jobs = [
                job
                for ts, job in scheduled
                if abs((ts - next_target_utc).total_seconds()) < 1.0
            ]

            delay_seconds = max(0.0, (next_target_utc - now_utc).total_seconds())
            local_display = next_target_utc.astimezone(ZoneInfo(due_jobs[0].timezone))
            logger.info(
                "Next scheduled GitHub dispatch: %s at %s (in %.1f min).",
                ", ".join(j.workflow_file for j in due_jobs),
                local_display.strftime("%Y-%m-%d %H:%M %Z"),
                delay_seconds / 60.0,
            )

            if delay_seconds > 0:
                await sleep_fn(delay_seconds)

            for job in due_jobs:
                await _dispatch_with_retry(
                    repo=repo,
                    job=job,
                    token=token,
                    ref=ref,
                    http_client=http_client,
                    sleep_fn=sleep_fn,
                    retry_delay_seconds=retry_delay_seconds,
                )

            min_after_utc = next_target_utc + timedelta(seconds=1)
            iterations += 1
    except asyncio.CancelledError:
        logger.info("Workflow scheduler cancelled — shutting down cleanly.")
        raise
