"""Storage: SQLAlchemy tables, database access and the in-memory Recorder.

Why a Recorder (batched, background writes)?
--------------------------------------------
* ``/predict`` must answer even when the database is slow, asleep or down, and the
  ESP32 waits at most 5 s while the pump is ON. So requests NEVER touch the database:
  they write to memory, and a background thread writes to the database.
* Neon Free gives 100 compute-hours a month and suspends the compute after 5 idle
  minutes. Writing every 30 s would keep it awake 24/7 (~180 CU-h/month at 0.25 CU),
  so rows are written in batches (default every 20 min => ~25 % awake time).
  ``DB_FLUSH_SECONDS=0`` writes each reading immediately (still in the background).
* The price: a crash loses at most one flush interval of readings. A normal shutdown
  flushes first. Nothing is written (and the database is not woken) when nothing is pending.

The hourly history used by the forecast and the pump-fault state live in memory and are
restored from the database once at start-up.

SQLite is for local development and tests only (Render's free disk is ephemeral).
"""
from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterator, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Index, Integer, MetaData, String, Table, Text,
    create_engine, delete, insert, select, update,
)
from sqlalchemy.pool import StaticPool

from .faults import FaultState

log = logging.getLogger("aquasense.db")
TZ = ZoneInfo("Asia/Dhaka")
UTC = timezone.utc

metadata = MetaData()

readings = Table(
    "readings", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts_utc", DateTime(timezone=True), nullable=False),
    Column("device", String(64), nullable=False),
    Column("moisture", Float, nullable=False),
    Column("pump_reported", Integer, nullable=False),
    Column("pump_decision", Integer, nullable=False),
    Column("reason", String(32), nullable=False),
    Column("temp", Float),
    Column("humidity", Float),
    Column("rain_prob", Float),
    Column("p_irrigate", Float),
    Column("forecast_2h", Float),
    Column("forecast_4h", Float),
    Column("forecast_6h", Float),
    Column("forecast_12h", Float),
    Column("eta_below_30_h", Float),
    Column("fault_flag", Boolean, nullable=False, default=False),
    Column("model_versions", String(200)),
    Index("ix_readings_device_ts", "device", "ts_utc"),
    Index("ix_readings_ts", "ts_utc"),
)
READING_COLUMNS = [c.name for c in readings.columns if c.name != "id"]

device_state = Table(
    "device_state", metadata,
    Column("device", String(64), primary_key=True),
    Column("fault_state", Text, nullable=False),          # FaultState as JSON
    Column("updated_at", DateTime(timezone=True)),
)

alerts = Table(
    "alerts", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ts_utc", DateTime(timezone=True), nullable=False),
    Column("device", String(64), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("status", String(24), nullable=False),         # sent / failed / not_configured
    Column("detail", Text),
)


def _aware(value: datetime) -> datetime:
    """SQLite hands back naive datetimes (stored as UTC); Postgres returns aware ones."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_url(url: str) -> str:
    """Accept postgres:// and postgresql:// (what Neon/Render give you) and use psycopg 3."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class Database:
    def __init__(self, url: str, connect_timeout: int = 5):
        self.url = normalize_url(url)
        kwargs: dict = {"pool_pre_ping": True}
        if self.url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
            if ":memory:" in self.url or self.url.rstrip("/") == "sqlite:":
                kwargs["poolclass"] = StaticPool
        else:
            # small pool, recycle before Neon's 5-minute idle suspend, fail fast when unreachable;
            # no server-side prepared statements (safe behind Neon's PgBouncer pooler too)
            kwargs.update(pool_size=2, max_overflow=1, pool_recycle=240,
                          connect_args={"connect_timeout": connect_timeout, "prepare_threshold": None})
        self.engine = create_engine(self.url, **kwargs)

    # ----------------------------------------------------------------- schema
    def init(self) -> None:
        metadata.create_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()

    # ----------------------------------------------------------------- writes
    def write_batch(self, rows: list[dict], alert_rows: list[dict], fault_states: dict[str, dict]) -> None:
        """Everything pending, in ONE transaction (one wake-up of the database)."""
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            if rows:
                conn.execute(insert(readings), rows)
            if alert_rows:
                conn.execute(insert(alerts), alert_rows)
            for device, state in fault_states.items():
                payload = json.dumps(state)
                done = conn.execute(
                    update(device_state).where(device_state.c.device == device)
                    .values(fault_state=payload, updated_at=now)
                )
                if done.rowcount == 0:
                    conn.execute(insert(device_state).values(device=device, fault_state=payload, updated_at=now))

    def purge_older_than(self, cutoff: datetime) -> int:
        with self.engine.begin() as conn:
            return conn.execute(delete(readings).where(readings.c.ts_utc < cutoff)).rowcount or 0

    # ------------------------------------------------------------------ reads
    def load_recent_readings(self, since: datetime) -> list[tuple[str, datetime, float]]:
        with self.engine.connect() as conn:
            result = conn.execute(
                select(readings.c.device, readings.c.ts_utc, readings.c.moisture)
                .where(readings.c.ts_utc >= since).order_by(readings.c.ts_utc)
            )
            return [(d, _aware(ts), float(m)) for d, ts, m in result]

    def load_fault_states(self) -> dict[str, FaultState]:
        with self.engine.connect() as conn:
            result = conn.execute(select(device_state.c.device, device_state.c.fault_state))
            return {d: FaultState.from_dict(json.loads(js)) for d, js in result}

    def recent_rows(self, limit: int, device: Optional[str] = None) -> list[dict]:
        query = select(readings).order_by(readings.c.ts_utc.desc(), readings.c.id.desc()).limit(limit)
        if device:
            query = query.where(readings.c.device == device)
        with self.engine.connect() as conn:
            return [self._row(r) for r in conn.execute(query).mappings()]

    def iter_rows(self, chunk: int = 5000) -> Iterator[dict]:
        """All readings, oldest first, streamed (does not load the table into memory)."""
        query = select(readings).order_by(readings.c.ts_utc, readings.c.id)
        with self.engine.connect() as conn:
            result = conn.execution_options(stream_results=True, yield_per=chunk).execute(query)
            for r in result.mappings():
                yield self._row(r)

    @staticmethod
    def _row(mapping) -> dict:
        row = dict(mapping)
        row.pop("id", None)
        row["ts_utc"] = _aware(row["ts_utc"])
        row["fault_flag"] = bool(row["fault_flag"])
        return row


def _hour_key(ts: datetime) -> datetime:
    """Start of the Asia/Dhaka clock hour that contains ``ts``."""
    return ts.astimezone(TZ).replace(minute=0, second=0, microsecond=0)


class Recorder:
    """In-memory state (latest reading, hourly history, fault state) + background persistence."""

    HISTORY_HOURS = 72
    MAX_PENDING_ROWS = 20000
    EARLY_FLUSH_ROWS = 2000
    RETRY_AFTER_ERROR_S = 60.0
    PURGE_EVERY = timedelta(hours=24)

    def __init__(
        self,
        db: Optional[Database],
        flush_seconds: float = 1200,
        retention_days: int = 180,
        clock: Optional[Callable[[], datetime]] = None,
    ):
        self.db = db
        self.flush_seconds = flush_seconds
        self.retention_days = retention_days
        self.clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._flush_lock = threading.Lock()
        self._load_lock = threading.Lock()
        self._rows: deque[dict] = deque()
        self._alert_rows: deque[dict] = deque()
        self._buckets: dict[str, dict[datetime, list]] = {}      # device -> hour -> [count, sum]
        self._latest: dict[str, dict] = {}
        self._faults: dict[str, FaultState] = {}
        self._dirty: set[str] = set()
        self._loaded = db is None
        self._last_purge: Optional[datetime] = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.dropped_rows = 0
        self.flushes_ok = 0
        self.last_flush_at: Optional[datetime] = None
        self.last_error: Optional[str] = None

    # ------------------------------------------------------- in-memory state
    def observe(self, device: str, ts: datetime, moisture: float) -> None:
        """Add a reading to the hourly history (used by the forecast)."""
        key = _hour_key(ts)
        with self._lock:
            buckets = self._buckets.setdefault(device, {})
            cell = buckets.setdefault(key, [0, 0.0])
            cell[0] += 1
            cell[1] += float(moisture)
            cutoff = key - timedelta(hours=self.HISTORY_HOURS)
            for old in [k for k in buckets if k < cutoff]:
                del buckets[old]

    def forecast_readings(self, device: str) -> list[tuple[datetime, float]]:
        """Hourly means as (hour start in UTC, mean) pairs, oldest first."""
        with self._lock:
            buckets = dict(self._buckets.get(device, {}))
        return [(k.astimezone(UTC), total / count) for k, (count, total) in sorted(buckets.items())]

    def fault_state(self, device: str) -> FaultState:
        with self._lock:
            return self._faults.setdefault(device, FaultState())

    def mark_fault_dirty(self, device: str) -> None:
        with self._lock:
            self._dirty.add(device)

    def add_row(self, row: dict) -> None:
        """Queue one reading for the database and remember it as the latest."""
        with self._lock:
            self._latest[row["device"]] = row
            self._rows.append(row)
            while len(self._rows) > self.MAX_PENDING_ROWS:
                self._rows.popleft()
                self.dropped_rows += 1
            early = self.flush_seconds == 0 or len(self._rows) >= self.EARLY_FLUSH_ROWS
        if early:
            self._wake.set()

    def add_alert(self, row: dict) -> None:
        with self._lock:
            self._alert_rows.append(row)
        if self.flush_seconds == 0:
            self._wake.set()

    def latest(self, device: Optional[str] = None) -> Optional[dict]:
        with self._lock:
            if device:
                return self._latest.get(device)
            return max(self._latest.values(), key=lambda r: r["ts_utc"], default=None)

    def pending_rows(self) -> int:
        with self._lock:
            return len(self._rows)

    def recent(self, limit: int, device: Optional[str] = None) -> tuple[list[dict], str]:
        """Newest first: pending (not yet stored) rows + database rows. Falls back to memory."""
        with self._lock:
            pending = [r for r in reversed(self._rows) if not device or r["device"] == device][:limit]
        source = "memory"
        stored: list[dict] = []
        if self.db is not None:
            try:
                stored = self.db.recent_rows(limit, device)
                source = "database+memory"
            except Exception as exc:
                log.warning("reading logs from the database failed: %s", exc)
        return (pending + stored)[:limit], source

    def iter_export(self) -> Iterator[dict]:
        """Every stored reading oldest first, then the pending ones."""
        if self.db is not None:
            try:
                yield from self.db.iter_rows()
            except Exception as exc:
                log.warning("export from the database failed: %s", exc)
        with self._lock:
            pending = list(self._rows)
        yield from pending

    def status(self) -> dict:
        if self.db is None:
            return {"mode": "memory-only", "state": "ok", "pending_rows": self.pending_rows()}
        state = "error" if self.last_error else ("ok" if self.flushes_ok else "pending")
        return {
            "mode": "database",
            "state": state,
            "pending_rows": self.pending_rows(),
            "flush_seconds": self.flush_seconds,
            "last_flush_utc": self.last_flush_at.isoformat() if self.last_flush_at else None,
            "last_error": self.last_error,
            "dropped_rows": self.dropped_rows,
        }

    # ------------------------------------------------------------ persistence
    def start(self) -> None:
        if self.db is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="db-writer")
        self._thread.start()

    def stop(self, timeout: float = 15.0) -> None:
        """Stop the writer and flush whatever is pending (called on shutdown)."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        self.flush()

    def _run(self) -> None:
        self._ensure_loaded()
        while not self._stop.is_set():
            wait = self.RETRY_AFTER_ERROR_S if self.last_error else (self.flush_seconds or None)
            self._wake.wait(wait)
            self._wake.clear()
            if self._stop.is_set():
                break
            self.flush()

    def _ensure_loaded(self) -> bool:
        """Create tables and restore the hourly history + fault state (once per process)."""
        if self._loaded:
            return True
        with self._load_lock:                           # the writer thread and a flush() can arrive together
            if self._loaded:
                return True
            try:
                self.db.init()
                since = self.clock() - timedelta(hours=self.HISTORY_HOURS)
                recent = self.db.load_recent_readings(since)
                states = self.db.load_fault_states()
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("database not ready: %s", self.last_error)
                return False
            with self._lock:
                for device, ts, moisture in recent:    # nothing was flushed yet, so no double counting
                    cell = self._buckets.setdefault(device, {}).setdefault(_hour_key(ts), [0, 0.0])
                    cell[0] += 1
                    cell[1] += moisture
                for device, state in states.items():
                    self._faults.setdefault(device, state)  # memory is newer than the database
                self._loaded = True
            self.last_error = None
            log.info("restored %d readings and %d fault states from the database", len(recent), len(states))
            return True

    def flush(self) -> bool:
        """Write everything pending in one transaction. Does nothing (no DB call) if idle."""
        if self.db is None:
            return True
        with self._flush_lock:
            if not self._ensure_loaded():
                return False
            with self._lock:
                rows, alert_rows = list(self._rows), list(self._alert_rows)
                states = {d: self._faults[d].to_dict() for d in self._dirty if d in self._faults}
                self._rows.clear()
                self._alert_rows.clear()
                self._dirty.clear()
            if not (rows or alert_rows or states):
                return True
            try:
                self.db.write_batch(rows, alert_rows, states)
            except Exception as exc:
                with self._lock:                        # keep everything, retry later
                    self._rows.extendleft(reversed(rows))
                    self._alert_rows.extendleft(reversed(alert_rows))
                    self._dirty.update(states)
                    while len(self._rows) > self.MAX_PENDING_ROWS:
                        self._rows.popleft()
                        self.dropped_rows += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("database write failed, %d rows kept in memory: %s", len(rows), self.last_error)
                return False
            self.flushes_ok += 1
            self.last_flush_at = self.clock()
            self.last_error = None
            self._maybe_purge()
            return True

    def _maybe_purge(self) -> None:
        now = self.clock()
        if self._last_purge is not None and now - self._last_purge < self.PURGE_EVERY:
            return
        self._last_purge = now
        try:
            removed = self.db.purge_older_than(now - timedelta(days=self.retention_days))
            if removed:
                log.info("retention: deleted %d readings older than %d days", removed, self.retention_days)
        except Exception as exc:
            log.warning("retention purge failed: %s", exc)
