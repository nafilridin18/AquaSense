"""Database access and the in-memory Recorder (batching, failures, restore, retention)."""
import time
from datetime import datetime, timedelta, timezone

import pytest

from app.config import load_settings
from app.db import READING_COLUMNS, Database, Recorder, normalize_url
from app.faults import FaultState
from helpers import T0, Clock, CountingDB, FlakyDB, make_row

UTC = timezone.utc


@pytest.fixture
def sqlite_url(tmp_path):
    return f"sqlite:///{tmp_path / 'db.sqlite'}"


# ------------------------------------------------------------------- url / settings
@pytest.mark.parametrize("given,expected", [
    ("postgres://u:p@h/db?sslmode=require", "postgresql+psycopg://u:p@h/db?sslmode=require"),
    ("postgresql://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("postgresql+psycopg://u:p@h/db", "postgresql+psycopg://u:p@h/db"),
    ("sqlite:///x.db", "sqlite:///x.db"),
])
def test_normalize_url(given, expected):
    assert normalize_url(given) == expected


def test_default_flush_interval_depends_on_database(monkeypatch):
    monkeypatch.delenv("DB_FLUSH_SECONDS", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x.db")
    assert load_settings().db_flush_seconds == 0                 # local file: write at once
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@ep-x-pooler.neon.tech/db")
    assert load_settings().db_flush_seconds == 1200              # Neon: batches, lets it sleep
    monkeypatch.setenv("DB_FLUSH_SECONDS", "300")
    assert load_settings().db_flush_seconds == 300


# --------------------------------------------------------------------- Database
def test_database_round_trip(sqlite_url):
    db = Database(sqlite_url)
    db.init()
    rows = [make_row(T0 + timedelta(minutes=i), moisture=40 + i, forecast_2h=30.5 if i == 2 else None) for i in range(3)]
    rows.append(make_row(T0 + timedelta(seconds=90), device="other", moisture=11.0))
    state = FaultState(consecutive_failures=2, last_ts=T0, last_alert_ts=T0)
    db.write_batch(rows, [{"ts_utc": T0, "device": "aquasense-1", "kind": "pump_no_effect",
                           "status": "sent", "detail": "ok"}], {"aquasense-1": state.to_dict()})

    newest = db.recent_rows(10)
    assert [r["moisture"] for r in newest] == [42.0, 11.0, 41.0, 40.0]            # newest first
    assert set(newest[0]) == set(READING_COLUMNS) and "id" not in newest[0]
    assert newest[0]["ts_utc"].tzinfo is not None and newest[0]["ts_utc"] == rows[2]["ts_utc"]
    assert newest[0]["forecast_2h"] == 30.5 and newest[0]["fault_flag"] is False
    assert [r["device"] for r in db.recent_rows(10, "other")] == ["other"]
    assert len(db.recent_rows(2)) == 2

    assert [r["moisture"] for r in db.iter_rows(chunk=2)] == [40.0, 41.0, 11.0, 42.0]   # oldest first, streamed

    loaded = db.load_recent_readings(T0 + timedelta(minutes=1))
    assert sorted(m for _, _, m in loaded) == [11.0, 41.0, 42.0]
    restored = db.load_fault_states()["aquasense-1"]
    assert restored == state


def test_fault_state_upsert_updates_in_place(sqlite_url):
    db = Database(sqlite_url); db.init()
    db.write_batch([], [], {"d": FaultState(consecutive_failures=1).to_dict()})
    db.write_batch([], [], {"d": FaultState(consecutive_failures=3).to_dict()})
    states = db.load_fault_states()
    assert len(states) == 1 and states["d"].consecutive_failures == 3


def test_purge_deletes_only_old_rows(sqlite_url):
    db = Database(sqlite_url); db.init()
    db.write_batch([make_row(T0 - timedelta(days=200)), make_row(T0 - timedelta(days=1))], [], {})
    assert db.purge_older_than(T0 - timedelta(days=180)) == 1
    assert len(db.recent_rows(10)) == 1


# --------------------------------------------------------------------- Recorder
def test_rows_are_batched_not_written_one_by_one(sqlite_url):
    db = CountingDB(sqlite_url)
    rec = Recorder(db, flush_seconds=1200, clock=Clock())
    for i in range(5):
        rec.add_row(make_row(T0 + timedelta(seconds=30 * i)))
    assert db.total_calls == 0 and rec.pending_rows() == 5        # nothing touched the database
    assert rec.flush() is True
    assert db.calls["write_batch"] == 1 and rec.pending_rows() == 0
    assert len(db.recent_rows(10)) == 5


def test_idle_flush_does_not_wake_the_database(sqlite_url):
    db = CountingDB(sqlite_url)
    rec = Recorder(db, flush_seconds=1200, clock=Clock())
    rec.add_row(make_row(T0)); rec.flush()                        # first flush also loads state
    before = dict(db.calls)
    for _ in range(5):
        assert rec.flush() is True                                # nothing pending
    assert db.calls == before                                     # so a scale-to-zero DB can sleep


def test_failed_write_keeps_rows_and_retries_without_duplicates(sqlite_url):
    db = FlakyDB(sqlite_url, failures=1)
    rec = Recorder(db, flush_seconds=1200, clock=Clock())
    for i in range(3):
        rec.add_row(make_row(T0 + timedelta(seconds=30 * i), moisture=40 + i))
    rec.fault_state("aquasense-1").consecutive_failures = 2
    rec.mark_fault_dirty("aquasense-1")
    assert rec.flush() is False
    assert rec.pending_rows() == 3 and rec.status()["state"] == "error" and "database is down" in rec.status()["last_error"]
    assert rec.flush() is True and rec.status()["state"] == "ok"
    assert [r["moisture"] for r in db.recent_rows(10)] == [42.0, 41.0, 40.0]   # each exactly once, in order
    assert db.load_fault_states()["aquasense-1"].consecutive_failures == 2


def test_unreachable_postgres_does_not_block_or_lose_rows():
    db = Database("postgresql://u:p@127.0.0.1:1/db", connect_timeout=1)
    rec = Recorder(db, flush_seconds=1200, clock=Clock())
    rec.add_row(make_row(T0))
    started = time.perf_counter()
    assert rec.flush() is False
    assert time.perf_counter() - started < 5
    assert rec.pending_rows() == 1 and rec.latest("aquasense-1")["moisture"] == 40.0
    rows, source = rec.recent(10)
    assert len(rows) == 1 and source == "memory"


def test_history_and_fault_state_are_restored_after_a_restart(sqlite_url):
    db = Database(sqlite_url); db.init()
    old = [make_row(T0 - timedelta(hours=2, minutes=-m), moisture=v) for m, v in ((10, 40.0), (40, 50.0))]
    db.write_batch(old, [], {"aquasense-1": FaultState(consecutive_failures=2).to_dict()})

    rec = Recorder(Database(sqlite_url), flush_seconds=1200, clock=Clock())          # a "new process"
    assert rec.forecast_readings("aquasense-1") == []
    assert rec.flush() is True                                                       # loads on first contact
    history = rec.forecast_readings("aquasense-1")
    assert len(history) == 1 and history[0][1] == pytest.approx(45.0)                 # mean of 40 and 50
    assert rec.fault_state("aquasense-1").consecutive_failures == 2


def test_state_created_before_the_database_answered_is_not_overwritten(sqlite_url):
    db = Database(sqlite_url); db.init()
    db.write_batch([], [], {"d": FaultState(consecutive_failures=1).to_dict()})
    rec = Recorder(Database(sqlite_url), flush_seconds=1200, clock=Clock())
    rec.fault_state("d").consecutive_failures = 5                                    # newer, in memory
    rec.flush()
    assert rec.fault_state("d").consecutive_failures == 5


def test_hourly_buckets_use_asia_dhaka_hours_and_old_hours_are_pruned():
    rec = Recorder(None, clock=Clock())
    base = datetime(2026, 11, 11, 18, 10, tzinfo=UTC)               # 00:10 next day in Dhaka
    rec.observe("d", base, 40.0)
    rec.observe("d", base + timedelta(minutes=30), 50.0)
    (hour, mean), = rec.forecast_readings("d")
    assert hour == datetime(2026, 11, 11, 18, 0, tzinfo=UTC) and mean == 45.0
    rec.observe("d", base + timedelta(hours=Recorder.HISTORY_HOURS + 2), 60.0)
    assert len(rec.forecast_readings("d")) == 1                      # the first hour fell out


def test_pending_rows_are_capped_and_the_oldest_dropped(sqlite_url):
    class Small(Recorder):
        MAX_PENDING_ROWS = 5

    rec = Small(Database(sqlite_url), flush_seconds=1200, clock=Clock())
    for i in range(10):
        rec.add_row(make_row(T0 + timedelta(seconds=i), moisture=float(i)))
    assert rec.pending_rows() == 5 and rec.dropped_rows == 5
    rows, _ = rec.recent(10)
    assert [r["moisture"] for r in rows] == [9.0, 8.0, 7.0, 6.0, 5.0]


def test_recent_and_export_merge_stored_and_pending(sqlite_url):
    db = Database(sqlite_url)
    rec = Recorder(db, flush_seconds=1200, clock=Clock())
    rec.add_row(make_row(T0, moisture=1.0)); rec.flush()
    rec.add_row(make_row(T0 + timedelta(seconds=30), moisture=2.0))                  # still pending
    rows, source = rec.recent(10)
    assert [r["moisture"] for r in rows] == [2.0, 1.0] and source == "database+memory"
    assert [r["moisture"] for r in rec.iter_export()] == [1.0, 2.0]


def test_memory_only_mode_works_without_a_database():
    rec = Recorder(None, clock=Clock())
    rec.add_row(make_row(T0))
    assert rec.flush() is True and rec.status()["mode"] == "memory-only"
    assert rec.recent(5)[1] == "memory" and rec.latest()["moisture"] == 40.0


def test_background_thread_writes_immediately_when_flush_is_zero(sqlite_url):
    db = Database(sqlite_url)
    rec = Recorder(db, flush_seconds=0, clock=Clock())
    rec.start()
    try:
        rec.add_row(make_row(T0))
        deadline = time.time() + 5
        while time.time() < deadline and not (rec.flushes_ok and db.recent_rows(5)):
            time.sleep(0.05)
        assert len(db.recent_rows(5)) == 1
    finally:
        rec.stop()


def test_stop_flushes_what_is_pending(sqlite_url):
    db = Database(sqlite_url)
    rec = Recorder(db, flush_seconds=3600, clock=Clock())
    rec.start()
    rec.add_row(make_row(T0)); rec.add_row(make_row(T0 + timedelta(seconds=30)))
    rec.stop()                                                       # what the shutdown hook does
    assert len(db.recent_rows(10)) == 2


def test_retention_purge_runs_after_a_flush_but_only_once_a_day(sqlite_url):
    db = CountingDB(sqlite_url)
    clock = Clock()
    rec = Recorder(db, flush_seconds=1200, retention_days=30, clock=clock)
    db.init()
    db.write_batch([make_row(T0 - timedelta(days=90))], [], {})
    rec.add_row(make_row(T0)); rec.flush()
    assert db.calls["purge"] == 1 and len(db.recent_rows(10)) == 1
    rec.add_row(make_row(T0 + timedelta(seconds=30))); rec.flush()
    assert db.calls["purge"] == 1                                    # not again within 24 h
    clock.advance(25 * 3600)
    rec.add_row(make_row(clock.now)); rec.flush()
    assert db.calls["purge"] == 2
