import json
import time
from datetime import datetime

import pytest

from macverdict import cli, longterm, storage
from test_insights import DAY
from test_macverdict import make_snapshot

NOON = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).timestamp()


def fill(conn, days_ago, n=4, cycles=100, raw=95.0, pressure="normal", sites=None):
    for i in range(n):
        s = make_snapshot(battery__cycle_count=cycles, battery__health_percent=raw,
                          memory__pressure={"level": pressure})
        s["timestamp"] = NOON - days_ago * DAY + i * 900
        s["chrome"] = {"pages": 1, **({"sites": sites} if sites else {})}
        storage.save(conn, s, [], 90)


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_nothing_is_ever_deleted_by_default():
    conn = storage.connect()
    for ago, cycles in ((2000, 10), (800, 60), (400, 90), (100, 99), (0, 100)):
        fill(conn, ago, cycles=cycles)
    longterm.tidy(conn)
    longterm.tidy(conn)
    assert count(conn, "daily") == 3 and count(conn, "samples") == 8    # the last year stays in full
    assert [d["cycles"] for d in longterm.daily(conn)] == [10, 60, 90, 99, 100]
    assert sum(m["samples"] for m in longterm.monthly(conn)) == 20


def test_condensing_keeps_what_matters_and_no_site_names():
    conn = storage.connect()
    fill(conn, 500, raw=97.5, pressure="warn", sites={"very-private.org": 1})
    before = longterm.daily(conn)
    longterm.condense(conn)
    assert longterm.daily(conn) == before                               # same answer either way
    assert (before[0]["samples"], before[0]["slow"], before[0]["battery_raw"]) == (4, 4, 97.5)
    assert "very-private" not in json.dumps([dict(r) for r in conn.execute("SELECT * FROM daily")])


def test_a_day_is_never_split():
    conn = storage.connect()
    fill(conn, longterm.DETAIL_DAYS, n=40)
    longterm.condense(conn, now=NOON + 6 * 3600)
    assert count(conn, "daily") == 0 and count(conn, "samples") == 40


def test_a_limit_deletes_only_what_is_older():
    conn = storage.connect()
    for ago in (800, 100, 0):
        fill(conn, ago)
    longterm.set_keep_days(500)
    longterm.tidy(conn)
    assert len(longterm.daily(conn)) == 2


@pytest.mark.parametrize("text", ["{ damaged", "{}", '{"keep_days": -5}', '{"keep_days": "x"}', "[]"])
def test_damaged_limit_deletes_nothing(text):
    longterm._config_path().write_text(text)
    conn = storage.connect()
    fill(conn, 800)
    longterm.tidy(conn)
    assert len(longterm.daily(conn)) == 1


def test_setting_a_limit_that_loses_history_needs_a_yes(monkeypatch, capsys):
    fill(storage.connect(), 200)
    assert cli.main(["history", "--keep-days", "90"]) == 1 and longterm.keep_days() is None
    assert "permanently deletes 1 day" in capsys.readouterr().out
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    assert cli.main(["history", "--keep-days", "90"]) == 0 and longterm.keep_days() == 90
    assert cli.main(["history", "--keep-days", "0"]) == 0 and longterm.keep_days() is None


def test_monthly_view(capsys):
    fill(storage.connect(), 40, cycles=1234)
    assert cli.main(["history", "--monthly"]) == 0
    out = capsys.readouterr().out
    assert f"{datetime.fromtimestamp(time.time() - 40 * DAY):%Y-%m}" in out and "1,234" in out
