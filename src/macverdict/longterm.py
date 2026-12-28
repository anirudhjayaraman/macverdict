"""History for the life of the Mac, without the file growing forever.

Every sample is kept in full for a year (DETAIL_DAYS). Older days are condensed into one
row each in the `daily` table, which is small enough to keep for good. A limit is optional
and off by default: `macverdict history --keep-days N`.

Daily rows never hold site names (see chrome.py), so `chrome sites forget` needn't look here.
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from . import insights, storage

DETAIL_DAYS = 365


def summarize_day(day: str, rows: list[dict], slow: int) -> dict[str, Any]:
    def values(key: str) -> list:
        return [r[key] for r in rows if r.get(key) is not None]

    def median(vals: list) -> float | None:
        return round(statistics.median(vals), 1) if vals else None

    batteries = [(r.get("snapshot") or {}).get("battery") or {} for r in rows]
    biggest = [insights.apps_in(r.get("snapshot") or {}, "rss")[:1] for r in rows]
    top = Counter(a["name"] for apps in biggest for a in apps)
    return {
        "day": day, "samples": len(rows), "slow": slow,
        "score_avg": round(statistics.mean(values("score")), 1) if values("score") else None,
        "score_min": min(values("score"), default=None),
        "cpu_avg": round(statistics.mean(values("cpu_percent")), 1) if values("cpu_percent") else None,
        "pressure": sum(r.get("pressure") in ("warn", "critical") for r in rows),
        "throttled": sum(bool(r.get("throttled")) for r in rows),
        "swap_peak": max(values("swap_used"), default=None),
        "disk_free_percent": rows[-1].get("disk_free_percent"),
        "battery_temp_peak": max(values("battery_temp_c"), default=None),
        "battery_raw": median([b["health_percent"] for b in batteries if b.get("health_percent") is not None]),
        "battery_nominal": median([b["nominal_percent"] for b in batteries if b.get("nominal_percent") is not None]),
        "cycles": max((b["cycle_count"] for b in batteries if b.get("cycle_count") is not None), default=None),
        "top_app": top.most_common(1)[0][0] if top else None,
    }


def _summaries(rows: list[dict]) -> list[dict]:
    slow = {r["ts"] for r in insights.slow_moments(rows)}
    days: dict[str, list[dict]] = {}
    for r in rows:
        days.setdefault(f"{datetime.fromtimestamp(r['ts']):%Y-%m-%d}", []).append(r)
    return [summarize_day(day, rs, sum(r["ts"] in slow for r in rs)) for day, rs in days.items()]


def _samples(conn: sqlite3.Connection, before: float | None = None) -> list[dict]:
    where, args = ("WHERE ts < ?", (before,)) if before else ("", ())
    out = [dict(r) for r in conn.execute(f"SELECT * FROM samples {where} ORDER BY ts", args)]
    for r in out:
        r["snapshot"] = json.loads(r["snapshot"]) if r["snapshot"] else {}
    return out


def _midnight(now: float, days_ago: float) -> float:
    """Start of a local day, so that no day is ever split between the two tables."""
    day = datetime.fromtimestamp(now) - timedelta(days=days_ago)
    return day.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def condense(conn: sqlite3.Connection, now: float | None = None) -> int:
    """Turn days older than DETAIL_DAYS into daily rows. Returns how many days."""
    cutoff = _midnight(now or time.time(), DETAIL_DAYS)
    if not conn.execute("SELECT 1 FROM samples WHERE ts < ? LIMIT 1", (cutoff,)).fetchone():
        return 0
    days = _summaries(_samples(conn, cutoff))
    with conn:  # one transaction: a day is never deleted without its summary
        for d in days:
            conn.execute(f"INSERT OR IGNORE INTO daily ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})",
                         tuple(d.values()))
        conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
    return len(days)


def daily(conn: sqlite3.Connection) -> list[dict]:
    """One row per day for all of history, oldest first."""
    days = {d["day"]: d for d in _summaries(_samples(conn))}
    days.update((r["day"], dict(r)) for r in conn.execute("SELECT * FROM daily"))
    return [days[k] for k in sorted(days)]


def monthly(conn: sqlite3.Connection) -> list[dict]:
    months: dict[str, list[dict]] = {}
    for d in daily(conn):
        months.setdefault(d["day"][:7], []).append(d)

    def med(ds: list[dict], key: str) -> float | None:
        vals = [d[key] for d in ds if d[key] is not None]
        return statistics.median(vals) if vals else None

    out = []
    for month, ds in months.items():
        n = sum(d["samples"] for d in ds)
        scored = [d for d in ds if d["score_avg"] is not None]
        weight = sum(d["samples"] for d in scored)
        out.append({
            "month": month, "samples": n, "slow_percent": 100 * sum(d["slow"] for d in ds) / n,
            "score": sum(d["score_avg"] * d["samples"] for d in scored) / weight if weight else None,
            "swap_peak": max((d["swap_peak"] or 0 for d in ds), default=0),
            "battery_raw": med(ds, "battery_raw"),
            "cycles": max((d["cycles"] for d in ds if d["cycles"] is not None), default=None),
        })
    return out


# --------------------------------------------------------------------------- optional limit

def _config_path():
    return storage.data_dir() / "history.json"


def keep_days() -> float | None:
    """The limit someone set, or None to keep everything. Damaged settings never delete anything."""
    try:
        n = json.loads(_config_path().read_text())["keep_days"]
        return n if isinstance(n, (int, float)) and n >= 1 else None
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


def set_keep_days(days: float | None) -> None:
    storage.write_private(_config_path(), json.dumps({"keep_days": days}))


def older_than(conn: sqlite3.Connection, days: float) -> int:
    """How many days of history a limit of `days` would delete."""
    cutoff = f"{datetime.fromtimestamp(_midnight(time.time(), days)):%Y-%m-%d}"
    return sum(d["day"] < cutoff for d in daily(conn))


def tidy(conn: sqlite3.Connection, limit: float | None = None, now: float | None = None) -> None:
    """Called after every sample: condense old days, and delete only if there's a limit."""
    now = now or time.time()
    condense(conn, now)
    limit = limit if limit is not None else keep_days()
    if limit:
        cutoff = _midnight(now, limit)
        with conn:
            conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
            conn.execute("DELETE FROM daily WHERE day < ?", (f"{datetime.fromtimestamp(cutoff):%Y-%m-%d}",))
