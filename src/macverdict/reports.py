"""Scheduled reports, saved on this Mac.

There is no second background job. `macverdict record` calls run_if_due() after each
sample, which compares the clock with the last report's scheduled time ("slot"). A slot
missed while the Mac was off or asleep is made up once, by the next sample.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import insights, report, scheduler, storage
from .checks import evaluate

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
PERIOD_DAYS = {"day": 1, "week": 7, "month": 30}
PERIOD_NAMES = {"day": "daily", "week": "weekly", "month": "monthly"}
DEFAULT_AT = {"day": "09:00", "week": "Mon 09:00", "month": "1 09:00"}
KEEP = 12
REPORT_NAME = re.compile(r"report-\d{4}-\d{2}-\d{2}\.html")

RETRY_FIRST, RETRY_MAX = 15 * 60, 24 * 3600
WARN_AFTER_FAILURES = 3


# --------------------------------------------------------------------------- settings

def config_path() -> Path:
    return storage.data_dir() / "reports.json"


def reports_dir() -> Path:
    return storage.data_dir() / "reports"


def load_config() -> dict[str, Any]:
    path = config_path()
    return json.loads(path.read_text()) if path.exists() else {"enabled": False}


def save_config(cfg: dict[str, Any]) -> None:
    storage.write_private(config_path(), json.dumps(cfg, indent=2))


# --------------------------------------------------------------------------- schedule

def parse_at(every: str, at: str) -> dict[str, int]:
    """"09:00", "Mon 09:00" or "1 09:00" (day of the month), depending on `every`."""
    parts = at.split()
    example = DEFAULT_AT[every]
    clock = re.fullmatch(r"(\d{1,2}):(\d{2})", parts[-1]) if parts else None
    if not clock or int(clock[1]) > 23 or int(clock[2]) > 59 or len(parts) != len(example.split()):
        raise ValueError(f'for --every {every}, --at looks like "{example}"')
    out = {"hour": int(clock[1]), "minute": int(clock[2])}
    if every == "week":
        if parts[0][:3].lower() not in WEEKDAYS:
            raise ValueError(f'"{parts[0]}" is not a weekday; try "{example}"')
        out["weekday"] = WEEKDAYS.index(parts[0][:3].lower())
    elif every == "month":
        if not parts[0].isdigit() or not 1 <= int(parts[0]) <= 28:
            raise ValueError("the day of the month must be 1 to 28, so that every month has one")
        out["day"] = int(parts[0])
    return out


def last_slot(cfg: dict, now: float) -> float:
    """The most recent scheduled time at or before `now`, in local time."""
    t = datetime.fromtimestamp(now)
    slot = t.replace(hour=cfg["hour"], minute=cfg["minute"], second=0, microsecond=0)
    if cfg["every"] == "week":
        slot -= timedelta(days=(slot.weekday() - cfg["weekday"]) % 7)
        back = timedelta(days=7)
    elif cfg["every"] == "month":
        slot = slot.replace(day=cfg["day"])
        back = None
    else:
        back = timedelta(days=1)
    if slot > t:
        slot = slot - back if back else (slot.replace(day=1) - timedelta(days=1)).replace(day=cfg["day"])
    return slot.timestamp()


def next_slot(cfg: dict, now: float) -> float:
    slot = datetime.fromtimestamp(last_slot(cfg, now))
    if cfg["every"] == "month":
        return (slot.replace(day=1) + timedelta(days=32)).replace(day=cfg["day"]).timestamp()
    return (slot + timedelta(days=PERIOD_DAYS[cfg["every"]])).timestamp()


def turn_on(every: str, at: str | None, now: float | None = None) -> dict:
    when = parse_at(every, at or DEFAULT_AT[every])
    now = now or time.time()
    with storage.lock("reports"):
        cfg = load_config()
        for key in ("weekday", "day", "retry_at", "last_error"):
            cfg.pop(key, None)
        cfg.update(when, enabled=True, every=every, failures=0)
        # Start with the next slot rather than making up one from before this was on.
        cfg["saved_slot"] = last_slot(cfg, now)
        save_config(cfg)
    return cfg


def turn_off() -> bool:
    """Stop scheduled reports. Saved ones are kept."""
    with storage.lock("reports"):
        try:
            was_on = bool(load_config().get("enabled"))
        except ValueError:  # damaged settings: turning off must still work
            was_on = True
        config_path().unlink(missing_ok=True)
    return was_on


# --------------------------------------------------------------------------- content

def _load_rows(days: float, skip_days: float = 0) -> list[dict]:
    conn = storage.connect()
    try:
        return storage.load(conn, days, full=True, skip_days=skip_days)
    finally:
        conn.close()


def save_report(rows: list[dict], days: float, now: float, previous: list[dict] | None = None) -> Path:
    snap = rows[-1]["snapshot"]
    found = insights.build(rows, snap["system"]["memory_total"], insights.hardware_model())
    page = report.build(rows, snap, evaluate(snap), days, found, previous)
    folder = reports_dir()
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"report-{datetime.fromtimestamp(now):%Y-%m-%d}.html"
    storage.write_private(path, page)
    # Only ever delete files this function named; dated names sort oldest first.
    for old in sorted(p for p in folder.iterdir() if REPORT_NAME.fullmatch(p.name))[:-KEEP]:
        old.unlink()
    return path


# --------------------------------------------------------------------------- running

def _make(cfg: dict, now: float) -> Path:
    days = PERIOD_DAYS[cfg.get("every", "week")]
    rows = _load_rows(days)
    if not rows:
        raise RuntimeError("there is no history to report on yet")
    path = save_report(rows, days, now, _load_rows(days, skip_days=days))
    for key in ("retry_at", "last_error"):
        cfg.pop(key, None)
    cfg.update(last_saved=now, failures=0)
    if cfg.get("enabled"):
        cfg["saved_slot"] = last_slot(cfg, now)
    save_config(cfg)
    return path


def run_if_due(now: float | None = None, notify: bool = False) -> str | None:
    """Called by the recorder after every sample. Returns an error to log, or None."""
    if not config_path().exists():
        return None
    now = now or time.time()
    with storage.lock("reports"):
        cfg = load_config()
        if (not cfg.get("enabled") or now < cfg.get("retry_at", 0)
                or cfg.get("saved_slot", 0) >= last_slot(cfg, now)):
            return None
        try:
            path = _make(cfg, now)
        except Exception as e:
            cfg["failures"] = cfg.get("failures", 0) + 1
            cfg["retry_at"] = now + min(RETRY_MAX, RETRY_FIRST * 2 ** min(cfg["failures"] - 1, 10))
            cfg["last_error"] = f"{type(e).__name__}: {e}"
            save_config(cfg)
            if notify and cfg["failures"] == WARN_AFTER_FAILURES:
                scheduler.notify("Your Mac report couldn't be made",
                                 "Run `macverdict reports status` to see why.", open_report=False)
            return cfg["last_error"]
    if notify:
        scheduler.notify(f"Your {PERIOD_NAMES[cfg['every']]} Mac report is ready", "Click to open it.",
                         on_click=["/usr/bin/open", str(path)])
    return None


def make_now(now: float | None = None) -> Path:
    """Make a report right away, whether or not the schedule is on."""
    with storage.lock("reports"):
        return _make(load_config(), now or time.time())
