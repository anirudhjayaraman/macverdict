"""Insights on simulated history: each scenario should produce the verdict a person would expect."""

from datetime import datetime

import pytest

from macverdict import insights, report
from macverdict.checks import evaluate
from macverdict.collectors import app_name

GB = 1024 ** 3
DAY = 86400


def make_rows(days=14, per_day=96, total_gb=16, stress=lambda i: {}, battery=lambda i, frac: {}):
    """`per_day` samples a day (96 = every 15 minutes); `stress(i)` overrides fields of sample i."""
    n = int(days * per_day)
    # Start at local midnight so sample i always falls at the same time of day, whatever the clock says.
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - days * DAY
    rows = []
    for i in range(n):
        frac = i / max(1, n - 1)
        over = stress(i)
        apps = over.get("apps") or [
            {"name": "Google Chrome", "rss": 3 * GB, "cpu_percent": 8.0, "processes": 25},
            {"name": "Slack", "rss": 1 * GB, "cpu_percent": 2.0, "processes": 6},
            {"name": "Finder", "rss": GB // 4, "cpu_percent": 0.5, "processes": 1},
        ]
        bat = {"percent": 70.0, "cycle_count": 100, "health_percent": 96.0, "max_capacity_percent": 96,
               "temperature_c": 30.0, **battery(i, frac)}
        state = over.get("state", "nominal")
        snap = {
            "system": {"memory_total": total_gb * GB},
            "apps": apps,
            "battery": bat,
            "thermal": {"state": state, "cpu_speed_limit": 100,
                        "throttled": state in ("serious", "critical")},
        }
        rows.append({
            "ts": start + i * DAY / per_day,
            "cpu_percent": over.get("cpu", 10.0),
            "pressure": over.get("pressure", "normal"),
            "swap_used": over.get("swap", 0),
            "throttled": int(state in ("serious", "critical")),
            "battery_temp_c": bat["temperature_c"],
            "snapshot": snap,
        })
    return rows


def by_key(found):
    return {i.key: i for i in found}


def test_light_user_gets_all_clear():
    found = by_key(insights.build(make_rows(), 16 * GB, "MacBook Air"))
    assert found["blame"].level == "good" and "No slowdowns" in found["blame"].headline
    assert found["ram"].level == "good" and "16 GB is plenty" in found["ram"].headline
    assert found["thermal"].level == "good" and "fanless Air" in found["thermal"].headline
    assert "Early read" not in found["ram"].confidence  # two weeks of data is enough


def test_heavy_chrome_user_on_8gb():
    heavy = [{"name": "Google Chrome", "rss": 5 * GB, "cpu_percent": 40.0, "processes": 60},
             {"name": "Slack", "rss": 1 * GB, "cpu_percent": 2.0, "processes": 6}]

    def stress(i):
        if i % 3 == 0:  # a third of the time: memory pressure with swap climbing
            return {"pressure": "warn", "swap": (i % 30) * GB // 2, "apps": heavy}
        return {}

    found = by_key(insights.build(make_rows(total_gb=8, stress=stress), 8 * GB))
    blame = found["blame"]
    assert blame.level == "attention"
    assert blame.headline == "Your slowdowns come with many Chrome pages open at once."
    assert any("Google Chrome: the biggest" in d and "in 100%" in d for d in blame.details)
    assert any("Also contributing: Slack" in d for d in blame.details)
    assert "Memory Saver" in blame.action
    ram = found["ram"]
    assert ram.level == "attention" and "next Mac should have 16 GB" in ram.headline


def test_occasional_pressure_is_just_enough():
    found = by_key(insights.build(make_rows(stress=lambda i: {"pressure": "warn"} if i % 25 == 0 else {}),
                                  16 * GB))
    assert found["ram"].level == "ok" and "just enough" in found["ram"].headline and "briefly" in found["ram"].headline
    assert "24 GB" in " ".join(found["ram"].details)


def test_battery_forecast_with_dated_eta():
    # 30 days, 100 -> 115 cycles (3.5 a week), 90% health: wearing faster than Apple's rating.
    rows = make_rows(days=30, per_day=24,
                     battery=lambda i, frac: {"cycle_count": 100 + round(15 * frac), "health_percent": 90.0,
                                              "max_capacity_percent": 90})
    b = insights.battery_forecast(rows)
    assert "reaches 80% capacity around" in b.subline
    assert any("3.5 cycles a week" in d for d in b.details)
    assert any("faster than Apple's rating" in d for d in b.details)


def test_battery_without_history_is_undated_and_consumed_battery_flagged():
    b = insights.battery_forecast(make_rows(days=1))
    assert b.subline.startswith("Roughly") and "dated forecast" in b.details[-1]
    worn = insights.battery_forecast(make_rows(days=1, battery=lambda i, f: {"health_percent": 78.0,
                                                                             "max_capacity_percent": 78}))
    assert worn.level == "attention" and "consumed" in worn.subline


def test_air_throttling_names_the_busy_app():
    fcp = [{"name": "Final Cut Pro", "rss": 4 * GB, "cpu_percent": 380.0, "processes": 3}]
    rows = make_rows(stress=lambda i: {"state": "serious", "cpu": 95.0, "apps": fcp} if i % 5 == 0 else {})
    t = insights.throttling(rows, "MacBook Air")
    assert t.level == "attention" and t.title == "Is your Air overheating?"
    assert any("Final Cut Pro" in d for d in t.details)
    assert any("no fan" in d for d in t.details)
    assert insights.throttling(rows, "MacBook Pro").title == "Does your Mac overheat?"


def test_old_samples_without_app_totals_still_work():
    rows = make_rows(days=2, stress=lambda i: {"pressure": "warn"} if i % 2 else {})
    for r in rows:
        r["snapshot"].pop("apps")
        r["snapshot"]["top_memory"] = [{"pid": 7, "name": "Google Chrome Helper (Renderer)", "rss": 2 * GB,
                                        "cpu_percent": 1.0}]
        r["snapshot"]["top_cpu"] = []
    blame = insights.slowdown_blame(rows)
    assert blame.headline.startswith("Google Chrome was the biggest memory user")


def test_app_name_grouping():
    exe = "/Applications/Google Chrome.app/Contents/Frameworks/X.framework/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/x"
    assert app_name("Google Chrome Helper (Renderer)", exe) == "Google Chrome"
    assert app_name("Code Helper (Plugin)") == "Code"
    assert app_name("com.apple.WebKit.WebContent") == "Safari & web views"
    assert app_name("python3.12", "/usr/local/bin/python3.12") == "python3.12"


def test_report_shows_insights():
    from test_macverdict import make_snapshot
    rows = make_rows(days=2)
    for r in rows:
        r.update(score=100, mem_percent=50.0, disk_free_percent=50.0, battery_percent=70.0, battery_health=96)
    snap = make_snapshot()
    page = report.build(rows, snap, evaluate(snap), 2, insights.build(rows, 16 * GB, "MacBook Air"))
    assert "What macverdict found" in page and "16 GB is plenty" in page


# --- v0.1.1 regressions, from a real week of data -----------------------------------------

def test_one_heavy_day_does_not_mean_buy_more_ram():
    # Like the real week: a day and a half of Chrome-driven pressure, then six quiet days.
    chrome = lambda gb: [{"name": "Google Chrome", "rss": gb * GB, "cpu_percent": 5.0, "processes": 24},
                         {"name": "Claude", "rss": 2 * GB, "cpu_percent": 3.0, "processes": 13}]

    def stress(i):
        if 30 <= i < 150 and i % 4:     # most of day 1 and part of day 2
            return {"pressure": "warn", "swap": 2 * GB, "apps": chrome(8)}
        return {"apps": chrome(3)}

    ram = insights.ram_verdict(make_rows(days=8, stress=stress), 16 * GB)
    assert ram.level == "ok" and "isn't enough" not in ram.headline
    assert "Google Chrome grows past about" in ram.headline   # 8 GB when it hurt vs 3 GB normally
    assert "ran high on 2 of" in ram.details[0] and "none in the" in ram.details[0]


def test_daily_pressure_most_of_the_time_still_means_more_ram():
    rows = make_rows(days=10, stress=lambda i: {"pressure": "warn"} if i % 4 == 0 else {})
    ram = insights.ram_verdict(rows, 16 * GB)
    assert ram.level == "attention" and "next Mac should have 24 GB" in ram.headline


def test_battery_noise_is_not_reported_as_wear():
    # Capacity readings bounce between 98.2% and 100.1%, as real ones do.
    noisy = [98.2, 99.4, 100.1, 98.9, 99.7]
    rows = make_rows(days=7, per_day=24, battery=lambda i, f: {
        "cycle_count": 74, "max_capacity_percent": 100, "health_percent": noisy[i % len(noisy)]})
    b = insights.battery_forecast(rows)
    assert b.subline == "Healthy, with too little wear to forecast yet."
    assert any("drifts by about" in d for d in b.details)
    assert not any("more cycles" in d for d in [b.headline, b.subline, *b.details])


def _battery_rows(**fields):
    return make_rows(days=30, per_day=24, battery=lambda i, frac: {
        "cycle_count": 85 + round(14 * frac), "max_capacity_percent": 100, **fields})


def _claims_wear(insight):
    return any(s in " ".join([insight.headline, insight.subline, *insight.details]) for s in ("faster than", "reaches 80%"))


def test_disagreeing_capacity_figures_hold_back_the_forecast():
    # From a real M5 Air: raw 96.7%, nominal 99.5%, 99 cycles.
    b = insights.battery_forecast(_battery_rows(health_percent=96.7, nominal_percent=99.5))
    assert "too early to forecast" in b.subline and not _claims_wear(b)
    assert any("96.7%" in d and "nominal capacity says 99.5%" in d for d in b.details)


def test_history_without_nominal_capacity_is_held_back_too():
    b = insights.battery_forecast(_battery_rows(health_percent=96.7))
    assert "too early to forecast" in b.subline and not _claims_wear(b)
    assert any("maximum capacity says 100.0%" in d for d in b.details)


def test_nominal_capacity_takes_over_from_old_samples():
    # Both figures show wear, so a constant 100% maximum capacity must not block the forecast.
    rows = _battery_rows(health_percent=95.0)
    for r in rows[-4:]:
        r["snapshot"]["battery"]["nominal_percent"] = 96.0
    b = insights.battery_forecast(rows)
    assert "reaches 80% capacity around" in b.subline
    assert any("faster than Apple's rating: 4.0%" in d for d in b.details)


def test_fast_wear_needs_both_figures():
    b = insights.battery_forecast(_battery_rows(health_percent=96.0, nominal_percent=98.3))
    assert "reaches 80% capacity around" in b.subline
    assert not any("faster than" in d for d in b.details)
    assert any("1.7% to 4.0%" in d for d in b.details)


@pytest.mark.parametrize("fields,capacity", [
    ({"health_percent": 99.8}, 100),                                            # healthy
    ({"health_percent": 96.7, "nominal_percent": 99.5}, 100),                   # held back
    ({"health_percent": 90.0, "max_capacity_percent": 90}, 90),                 # dated forecast
    ({"health_percent": 78.0, "max_capacity_percent": 78}, 78),                 # consumed
    ({"health_percent": 95.0, "max_capacity_percent": 4500}, 95),               # capacity in mAh
])
def test_battery_always_leads_with_capacity_and_cycles(fields, capacity):
    b = insights.battery_forecast(_battery_rows(**fields))
    assert b.headline == f"Battery health: {capacity}% capacity · 99 of 1,000 rated charge cycles used (10%)"
    assert b.subline


def test_battery_with_missing_cycles_or_capacity():
    b = insights.battery_forecast(_battery_rows(health_percent=95.0, cycle_count=None))
    assert b.headline == "Battery health: 100% capacity · charge cycles unknown"
    b = insights.battery_forecast(_battery_rows(health_percent=None, max_capacity_percent=None))
    assert b.headline.startswith("Battery health: capacity unknown · 99 of 1,000")
    assert insights.battery_forecast(_battery_rows(health_percent=None, max_capacity_percent=None,
                                                   cycle_count=None)) is None


def test_check_and_report_say_what_cycles_are_out_of():
    from test_macverdict import make_snapshot
    snap = make_snapshot(battery__cycle_count=99)
    found = next(f for f in evaluate(snap) if f.area == "battery")
    assert found.message == ("100% capacity · 99 of 1,000 rated charge cycles used (10%). "
                             "Now 80% charged, 30.0°C.")
    assert "99 of 1,000" in report.build([], snap, [], 7)
    bare = make_snapshot(battery__cycle_count=None, battery__temperature_c=None)
    assert "None" not in next(f for f in evaluate(bare) if f.area == "battery").message


def test_collector_records_both_capacity_figures(monkeypatch):
    import plistlib
    from macverdict import collectors
    raw = plistlib.dumps([{"DesignCapacity": 4629, "AppleRawMaxCapacity": 4477, "NominalChargeCapacity": 4604,
                           "MaxCapacity": 100, "CycleCount": 99}]).decode()
    monkeypatch.setattr(collectors, "_run", lambda *a, **k: raw)
    b = collectors.battery()
    assert (b["health_percent"], b["nominal_percent"]) == (96.7, 99.5)


def test_repeat_offenders_never_exceed_sample_count():
    from test_macverdict import make_snapshot
    rows = make_rows(days=1, per_day=48)
    for r in rows:   # three same-named Chrome helpers in every old-style sample
        r["snapshot"].pop("apps")
        r["snapshot"]["top_memory"] = [{"pid": p, "name": "Google Chrome Helper (Renderer)", "rss": GB,
                                        "cpu_percent": 1.0} for p in (1, 2, 3)]
        r["snapshot"]["top_cpu"] = []
        r.update(score=100, mem_percent=50.0, disk_free_percent=50.0, battery_percent=70.0, battery_health=96)
    snap = make_snapshot()
    page = report.build(rows, snap, evaluate(snap), 1)
    assert "<td>Google Chrome</td><td>48 (100%)</td>" in page


def test_charts_break_across_sleep_and_label_days():
    rows = make_rows(days=3, per_day=24)
    rows = [r for i, r in enumerate(rows) if not 20 <= i < 30]   # ~10 hours asleep
    pts = [(r["ts"], 50.0) for r in rows]
    svg = report._chart(pts)
    assert svg.count("<polyline") == 2
    assert len(report._ticks(pts[0][0], pts[-1][0])) >= 2


def test_report_opens_with_a_plain_summary_and_explains_its_numbers():
    from test_macverdict import make_snapshot
    calm, rough = make_rows(days=7, per_day=24), make_rows(
        days=7, per_day=24, stress=lambda i: {"pressure": "warn"} if 48 <= i < 72 else {})
    for r in calm + rough:
        r.update(score=90, mem_percent=50.0, disk_free_percent=50.0, battery_percent=70.0, battery_health=96)
    snap = make_snapshot()

    def page(rows, previous):
        return report.build(rows, snap, [], 7, insights.build(rows, 16 * GB, "MacBook Air"), previous)

    worse = page(rough, calm)
    assert "mostly fine, with some slow spells" in worse and "up from 0% in the week before" in worse
    assert worse.count('<i class="slow" title=') == 24 and "What to do" in worse   # one square per slow hour
    assert "No clear cause" in worse and "When your Mac was slow</span>" in worse
    good = page(calm, rough)
    assert "ran smoothly" in good and "down from 14%" in good and "nothing you need to do" in good
    assert "the week before" not in page(calm, calm[:5])     # too little to compare with
    assert good.count('class="why"') == good.count('class="tile"') + good.count("<svg")
    assert "Battery" not in report.build(calm, make_snapshot(battery=None), [], 7)


def test_slow_map_shows_hours_or_days_and_time_asleep():
    rows = make_rows(days=3, per_day=24, stress=lambda i: {"cpu": 95.0} if i in (5, 6) else {})
    rows = [r for i, r in enumerate(rows) if not 20 <= i < 30]
    page = report._slow_map(rows, insights.slow_moments(rows))
    assert page.count('<i class="slow" title=') == 2 and "05:00: slow in 1 of 1 checks" in page
    assert page.count("asleep or off") == 10
    long = make_rows(days=90, per_day=4)
    page = report._slow_map(long, [])
    assert page.count("slow in 0 of 4 checks") == 90          # one square a day once hours no longer fit


def test_app_bars_skip_rarely_open_apps_and_escape_names():
    rare = [{"name": "Rare", "rss": 9 * GB, "cpu_percent": 1.0, "processes": 1}]
    usual = [{"name": "<b>App</b>", "rss": 2 * GB, "cpu_percent": 1.0, "processes": 1}]
    page = report._app_bars(make_rows(days=1, stress=lambda i: {"apps": rare if i == 0 else usual}))
    assert "Rare" not in page and "&lt;b&gt;App" in page and "2.0 GB" in page
    assert "When your Mac was slow" not in page               # nothing slow, so nothing to compare


def test_every_insight_has_a_brief_answer():
    for stress in (lambda i: {}, lambda i: {"pressure": "warn", "state": "serious", "swap": 5 * GB}):
        for found in insights.build(make_rows(stress=stress), 16 * GB, "MacBook Air"):
            assert 0 < len(found.brief) <= 40, found.key
