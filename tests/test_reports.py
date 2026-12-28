import stat
from datetime import datetime

import pytest

from macverdict import cli, notifier, reports, scheduler, storage
from test_insights import make_rows
from test_macverdict import make_snapshot


def ts(*args):
    return datetime(*args).timestamp()


@pytest.fixture
def world(monkeypatch):
    """A week of history, and a record of the alerts shown."""
    rows = make_rows(days=7, per_day=24)
    base = make_snapshot()
    for r in rows:
        r.update(score=70, mem_percent=50.0, disk_free_percent=50.0, battery_percent=70.0, battery_health=96)
        r["snapshot"] = {**base, **r["snapshot"], "system": base["system"]}
    w = type("World", (), {"rows": rows, "alerts": []})()
    monkeypatch.setattr(reports, "_load_rows", lambda days, skip_days=0: [] if skip_days else w.rows)
    monkeypatch.setattr(reports.insights, "hardware_model", lambda: "MacBook Air")
    monkeypatch.setattr(scheduler, "notify", lambda *a, **k: w.alerts.append((a, k)))
    return w


def saved():
    folder = reports.reports_dir()
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# --- schedule

@pytest.mark.parametrize("every,at,now,last,following", [
    ("week", "Mon 09:00", (2026, 12, 28, 8, 59), (2026, 12, 21, 9), (2026, 12, 28, 9)),
    ("week", "Mon 09:00", (2026, 12, 28, 9, 0), (2026, 12, 28, 9), (2027, 1, 4, 9)),
    ("day", "18:30", (2027, 1, 1, 7, 0), (2026, 12, 31, 18, 30), (2027, 1, 1, 18, 30)),
    ("month", "28 09:00", (2027, 3, 1, 7, 0), (2027, 2, 28, 9), (2027, 3, 28, 9)),
    ("month", "1 09:00", (2027, 1, 1, 7, 0), (2026, 12, 1, 9), (2027, 1, 1, 9)),
])
def test_slots(every, at, now, last, following):
    cfg = {"every": every, **reports.parse_at(every, at)}
    assert reports.last_slot(cfg, ts(*now)) == ts(*last)
    assert reports.next_slot(cfg, ts(*now)) == ts(*following)


@pytest.mark.parametrize("every,at", [("week", "09:00"), ("week", "Xyz 09:00"), ("day", "25:00"),
                                      ("day", "Mon 09:00"), ("month", "31 09:00"), ("week", "")])
def test_bad_times_are_refused(every, at):
    with pytest.raises(ValueError):
        reports.parse_at(every, at)


def test_nothing_runs_until_turned_on(world):
    assert reports.run_if_due(ts(2026, 12, 28, 10)) is None
    assert saved() == []


def test_weekly_report_runs_once_per_slot_and_missed_weeks_make_one(world):
    reports.turn_on("week", None, now=ts(2026, 12, 23, 12))
    reports.run_if_due(ts(2026, 12, 23, 12, 15))
    assert saved() == []                                     # no report for the slot before turning on
    for minute in (5, 20, 35):
        reports.run_if_due(ts(2026, 12, 28, 9, minute), notify=True)
    assert saved() == ["report-2026-12-28.html"] and len(world.alerts) == 1
    assert world.alerts[0][1]["on_click"][0] == "/usr/bin/open"
    reports.run_if_due(ts(2027, 1, 20, 14))                  # three weeks off
    reports.run_if_due(ts(2027, 1, 20, 14, 15))
    assert saved() == ["report-2026-12-28.html", "report-2027-01-20.html"]


def test_files_are_private_and_only_old_reports_are_deleted(world):
    reports.turn_on("day", None, now=ts(2027, 1, 1, 10))
    for day in range(2, 17):
        reports.run_if_due(ts(2027, 1, day, 10))
        if day == 2:
            (reports.reports_dir() / "my-notes.html").write_text("keep me")
    names = saved()
    assert "my-notes.html" in names and len(names) == reports.KEEP + 1
    assert names[1] == "report-2027-01-05.html"
    assert stat.S_IMODE((reports.reports_dir() / names[1]).stat().st_mode) == 0o600
    assert stat.S_IMODE(reports.config_path().stat().st_mode) == 0o600


def test_failed_report_backs_off_warns_once_then_recovers(world):
    reports.turn_on("week", None, now=ts(2026, 12, 23, 12))
    rows, world.rows = world.rows, []
    start = ts(2026, 12, 28, 9, 5)
    tried = [m for m in range(0, 300, 15) if reports.run_if_due(start + m * 60, notify=True)]
    assert tried == [0, 15, 45, 105, 225]
    assert [a[0][0] for a in world.alerts] == ["Your Mac report couldn't be made"]
    world.rows = rows
    assert reports.run_if_due(start + 24 * 3600) is None
    assert saved() == ["report-2026-12-29.html"] and "last_error" not in reports.load_config()


def test_report_on_demand_works_without_a_schedule(world):
    assert reports.make_now(ts(2026, 12, 28, 10)).name == "report-2026-12-28.html"
    assert not reports.load_config()["enabled"]
    assert reports.run_if_due(ts(2027, 1, 20, 10)) is None and len(saved()) == 1


# --- command line

def test_a_broken_report_never_stops_recording(monkeypatch, capsys):
    monkeypatch.setattr(cli, "collect", lambda interval: make_snapshot())
    reports.config_path().write_text("{ not json")
    assert cli.main(["record", "--quiet"]) == 0
    assert "scheduled report failed" in capsys.readouterr().err
    assert len(storage.load(storage.connect(), 1)) == 1
    assert cli.main(["reports", "off"]) == 0 and not reports.config_path().exists()


def test_alert_can_open_a_specific_report(monkeypatch):
    clicks = []
    monkeypatch.setattr(notifier, "is_installed", lambda: True)
    monkeypatch.setattr(notifier, "send", lambda t, m, on_click=None: clicks.append(on_click) or "ok")
    scheduler.notify("t", "m", on_click=["/usr/bin/open", "x.html"])
    assert clicks == [["/usr/bin/open", "x.html"]]
