"""Timed manual pump override, set from the website.

* ``on`` / ``off`` last ``minutes`` minutes (1 .. MANUAL_MAX_MINUTES, default 30) and then fall
  back to the automatic decision by themselves; ``auto`` cancels an override at once.
* The override lives in memory only. If the server restarts it is gone and the pump is
  automatic again: the safe direction.
* It replaces the server's *decision* (even the 30 / 60 % rules). The answer carries
  ``"manual":1`` so the firmware (v7) can tell it apart; the firmware still enforces its 60 s
  maximum run, the 2 min lock-out and the sensor-error shutdown, so "ON for 10 minutes" means
  repeated 60 s pulses with the lock-out in between, and the device sees the change at its
  next request (every 30 s).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

ON, OFF, AUTO = "on", "off", "auto"


@dataclass(frozen=True)
class Override:
    action: str          # "on" or "off"
    set_at: datetime
    until: datetime


class ManualControl:
    def __init__(self, max_minutes: int = 30):
        self.max_minutes = max_minutes
        self._lock = threading.Lock()
        self._items: dict[str, Override] = {}

    def set(self, device: str, action: str, minutes: int, now: datetime) -> Optional[Override]:
        """Start (on/off) or cancel (auto) an override. Returns the new override or None."""
        if action == AUTO:
            with self._lock:
                self._items.pop(device, None)
            return None
        if action not in (ON, OFF):
            raise ValueError(f"unknown action {action!r}")
        if not 1 <= minutes <= self.max_minutes:
            raise ValueError(f"minutes must be between 1 and {self.max_minutes}")
        item = Override(action, now, now + timedelta(minutes=minutes))
        with self._lock:
            self._items[device] = item
        return item

    def get(self, device: str, now: datetime) -> Optional[Override]:
        """The active override of ``device`` (expired ones are dropped), or None."""
        with self._lock:
            item = self._items.get(device)
            if item is not None and now >= item.until:
                del self._items[device]
                return None
            return item
