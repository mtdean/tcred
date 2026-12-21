"""Catch-up for missed cron jobs (data/scheduler.py): a digest or briefing missed while the Mac slept
or the server was down runs once on wake, inside its window, and never twice."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from cache import db
from data import scheduler

MON_0730 = datetime(2026, 12, 21, 7, 30)  # a Monday, naive local time like the scheduler uses


class FakeScheduler:
    def __init__(self):
        self.added = []

    def add_job(self, fn, **kw):
        self.added.append(kw["id"])


@pytest.fixture
def sched(monkeypatch, fresh_db):
    fake = FakeScheduler()
    monkeypatch.setattr(scheduler, "_scheduler", fake)
    monkeypatch.setattr(scheduler, "_catch_ups", [
        scheduler.CatchUp("daily_brief", lambda: 0, 7, 5, timedelta(hours=4)),
        scheduler.CatchUp("weekly_briefing", lambda: 0, 7, 30, timedelta(hours=24), frozenset({0})),
    ])
    return fake


def _record_run(job_id: str, local: datetime, status="success", error=None):
    utc = local.astimezone(timezone.utc).replace(tzinfo=None)
    with db.get_conn() as conn:
        conn.execute("INSERT INTO job_runs (job_id, started_at, status, error, triggered_by) "
                     "VALUES (?, ?, ?, ?, 'scheduler')",
                     (job_id, utc.isoformat(timespec="microseconds") + "Z", status, error))


class TestSchedule:
    def test_parse_days(self):
        assert scheduler.parse_days("mon") == {0}
        assert scheduler.parse_days("Mon, Thu") == {0, 3}
        assert scheduler.parse_days("mon-fri") == {0, 1, 2, 3, 4}
        assert scheduler.parse_days("sat-mon") == {5, 6, 0}
        with pytest.raises(ValueError):
            scheduler.parse_days("monday")

    def test_last_due_daily_and_weekly(self):
        daily = scheduler.CatchUp("d", lambda: 0, 7, 5, timedelta(hours=4))
        weekly = scheduler.CatchUp("w", lambda: 0, 7, 30, timedelta(hours=24), frozenset({0}))
        assert scheduler.last_due(daily, datetime(2026, 12, 21, 9, 0)) == datetime(2026, 12, 21, 7, 5)
        assert scheduler.last_due(daily, datetime(2026, 12, 21, 7, 0)) == datetime(2026, 12, 20, 7, 5)
        # Tuesday morning: the last weekly run was due Monday.
        assert scheduler.last_due(weekly, datetime(2026, 12, 22, 6, 0)) == MON_0730
        # Monday before 07:30: a week earlier.
        assert scheduler.last_due(weekly, datetime(2026, 12, 21, 7, 0)) == datetime(2026, 12, 14, 7, 30)


class TestCatchUp:
    def test_missed_runs_start_on_wake(self, sched):
        started = scheduler.catch_up_missed(datetime(2026, 12, 21, 7, 50))
        assert started == ["daily_brief", "weekly_briefing"]
        assert sched.added == ["daily_brief:catch-up", "weekly_briefing:catch-up"]

    def test_on_time_runs_are_left_to_apscheduler(self, sched):
        assert scheduler.catch_up_missed(datetime(2026, 12, 21, 7, 31)) == ["daily_brief"]

    def test_outside_window_is_skipped(self, sched):
        # 11:30 Monday: the digest is 4h25m late (window 4h), the briefing 4h late (window 24h).
        assert scheduler.catch_up_missed(datetime(2026, 12, 21, 11, 30)) == ["weekly_briefing"]
        # Tuesday 08:00: the briefing is 24.5h late; the digest's own 07:05 is inside its window.
        assert scheduler.catch_up_missed(datetime(2026, 12, 22, 8, 0)) == ["daily_brief"]

    def test_runs_that_happened_are_not_repeated(self, sched):
        _record_run("daily_brief", datetime(2026, 12, 21, 7, 5, 0, 4000))  # on time, microseconds past
        _record_run("weekly_briefing", datetime(2026, 12, 21, 7, 40), status="error", error="API down")
        assert scheduler.catch_up_missed(datetime(2026, 12, 21, 8, 0)) == []

    def test_yesterdays_run_does_not_count(self, sched):
        _record_run("daily_brief", datetime(2026, 12, 20, 7, 5))
        assert "daily_brief" in scheduler.catch_up_missed(datetime(2026, 12, 21, 8, 0))

    def test_run_killed_by_a_restart_is_retried(self, sched):
        _record_run("daily_brief", datetime(2026, 12, 21, 7, 5), status="error",
                    error="orphaned: process exited before the job finished")
        assert "daily_brief" in scheduler.catch_up_missed(datetime(2026, 12, 21, 8, 0))


class TestStartup:
    def test_catch_up_registered_from_config(self, monkeypatch, fresh_db):
        import asyncio

        monkeypatch.setattr(scheduler, "catch_up_missed", lambda now=None: [])  # never start a real digest
        monkeypatch.setattr(scheduler, "load_data_sources", lambda: {
            "daily_brief": {"enabled": True, "hour": 6, "minute": 45},
            "weekly_briefing": {"enabled": True, "day_of_week": "mon,thu", "catch_up_hours": 0},
        })

        async def go():
            await scheduler.start_scheduler()
            try:
                return {c.job_id: c for c in scheduler._catch_ups}, scheduler._scheduler.get_job("weekly_briefing")
            finally:
                await scheduler.shutdown_scheduler()

        cups, weekly = asyncio.run(go())
        assert set(cups) == {"daily_brief"}  # catch_up_hours: 0 turns it off; the cron job stays
        assert (cups["daily_brief"].hour, cups["daily_brief"].minute) == (6, 45)
        assert cups["daily_brief"].window == timedelta(hours=4)
        assert weekly is not None
