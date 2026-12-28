import json
import subprocess
import sys

import pytest

from macverdict import chrome, cli, insights, notifier, report, storage
from macverdict.checks import evaluate
from test_insights import GB, make_rows
from test_macverdict import make_snapshot


def rows_with(slow, calm, slow_when=lambda i: i % 4 == 0, days=14):
    """`slow` and `calm` are (processes, total GB, largest page GB, sites or None)."""
    rows = make_rows(days=days, per_day=24, stress=lambda i: {"pressure": "warn"} if slow_when(i) else {})
    for i, r in enumerate(rows):
        n, total, largest, sites = (slow if slow_when(i) else calm)
        sites = sites(i) if callable(sites) else sites
        r["snapshot"]["apps"] = [{"name": chrome.APP, "rss": total * GB, "cpu_percent": 5.0, "processes": n}]
        r["snapshot"]["chrome"] = {
            "pages": n - 5, "pages_rss": total * GB * 0.8, "largest_page_rss": largest * GB, "extensions": 2,
            "extensions_rss": total * GB * 0.1, "graphics_rss": total * GB * 0.05, "other_rss": total * GB * 0.05,
            **({"sites": sites} if sites else {})}
    return rows


# --- breakdown

@pytest.mark.parametrize("args,kind", [
    ([], "browser"), (["--type=renderer"], "page"), (["--type=renderer", "--extension-process"], "extension"),
    (["--type=renderer", "--top-chrome-webui"], "other"), (["--type=gpu-process"], "graphics"),
    (["--type=utility"], "other"),
])
def test_process_kinds(args, kind):
    assert chrome.process_kind(["/x/Google Chrome", *args]) == ("other" if kind == "browser" else kind)


def test_summary_counts_only_chrome():
    rows = [{"app": chrome.APP, "rss": 3, "kind": "page"}, {"app": chrome.APP, "rss": 5, "kind": "page"},
            {"app": chrome.APP, "rss": 1, "kind": "extension"}, {"app": "Slack", "rss": 99}]
    s = chrome.summarize(rows)
    assert (s["pages"], s["pages_rss"], s["largest_page_rss"], s["extensions"]) == (2, 8, 5, 1)
    assert chrome.summarize(rows[-1:]) is None


def test_many_pages():
    b = insights.slowdown_blame(rows_with((40, 6, 0.5, None), (15, 3, 0.5, None)))
    assert b.headline == "Your slowdowns come with many Chrome pages open at once, not one heavy page."
    assert any("pages took 80%, extensions 10%" in d for d in b.details)
    assert "Memory Saver" in b.action


def test_one_heavy_page():
    b = insights.slowdown_blame(rows_with((15, 6, 3.5, None), (15, 3, 0.5, None)))
    assert "one very heavy Chrome page" in b.headline and "Task Manager" in b.action


def test_chrome_is_not_blamed_when_it_was_no_different():
    b = insights.slowdown_blame(rows_with((20, 3, 0.5, None), (20, 3, 0.5, None)))
    assert "looked much the same" in b.headline


def test_too_little_history_keeps_the_plain_answer():
    b = insights.slowdown_blame(rows_with((40, 6, 0.5, None), (15, 3, 0.5, None), days=1))
    assert b.headline.startswith("Google Chrome was the biggest memory user")


# --- site patterns

def test_site_linked_to_slowdowns_is_named():
    rows = rows_with((20, 4, 0.5, lambda i: {"figma.com": 1, "news.com": 9} if i % 16 else {"news.com": 10}),
                     (20, 4, 0.5, lambda i: {"figma.com": 1, "news.com": 9} if i % 6 == 1 else {"news.com": 10}))
    text = " ".join(insights.slowdown_blame(rows).details)
    assert "while figma.com was open" in text and "design tools" in text
    assert "news.com" not in text       # always open, so there is nothing to compare with
    assert "not proof" in text


def test_site_that_only_comes_with_many_tabs_is_not_blamed():
    # Slowdowns follow the number of tabs; wiki.org is simply likelier to be open when there are many.
    slow_when = lambda i: i % 10 < 4 if i % 2 else i % 20 == 0
    sites = lambda i: ({"a.com": 30, **({"wiki.org": 1} if i % 6 != 1 else {"b.com": 1})} if i % 2 else
                       {"a.com": 3, **({"wiki.org": 1} if i % 6 == 0 else {"b.com": 1})})
    rows = rows_with((20, 4, 0.5, sites), (20, 4, 0.5, sites), slow_when=slow_when, days=30)
    assert "wiki.org" not in " ".join(insights.slowdown_blame(rows).details)


def test_no_site_claims_from_little_data():
    rows = rows_with((20, 4, 0.5, {"figma.com": 1}), (20, 4, 0.5, {"news.com": 1}), days=3)
    assert not any(d.startswith(chrome.SITES_LEAD) for d in insights.slowdown_blame(rows).details)


@pytest.mark.parametrize("host,tidy", [
    ("www.example.com", "example.com"), ("docs.google.com", "docs.google.com"),
    ("192.168.1.4", "local or private site"), ("[::1]", "local or private site"),
    ("localhost", "local or private site"), ("payroll", "local or private site"),
    ("nas.local", "local or private site")])
def test_hosts_are_tidied(host, tidy):
    assert chrome.tidy_host(host) == tidy


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_script_returns_site_names_only_and_skips_incognito():
    """Runs the real script against a pretend Chrome, so no permission is needed."""
    fake = """
    function run() {
      const win = (mode, urls) => ({mode: () => mode, tabs: {url: () => urls}});
      return siteNames({windows: [
        win("normal", ["https://me:pw@Docs.Google.com:8443/secret?token=1#x", "http://a.org", "chrome://settings",
                       "file:///Users/me/private.pdf", null, "https://b.org?q=https://c.org/@d.org"]),
        win("incognito", ["https://hidden.com/"]), win("something new", ["https://unsure.com/"])]});
    }"""
    res = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", chrome.READ_SITES_JS + fake],
                         capture_output=True, text=True, timeout=20)
    assert json.loads(res.stdout) == ["docs.google.com", "a.org", "b.org"], res.stderr


def record(monkeypatch, **chrome_info):
    snap = make_snapshot()
    snap["chrome"] = {"pages": 1, **chrome_info}
    monkeypatch.setattr(cli, "collect", lambda interval: snap)
    assert cli.main(["record", "--quiet"]) == 0
    return storage.load(storage.connect(), 1, full=True)[-1]["snapshot"]["chrome"]


def test_sites_are_never_read_until_turned_on(monkeypatch):
    monkeypatch.setattr(chrome, "read_sites", lambda *a, **k: pytest.fail("asked Chrome while off"))
    assert "sites" not in record(monkeypatch)
    chrome.config_path().write_text("{ damaged")
    assert "sites" not in record(monkeypatch)


def test_sites_are_recorded_when_on_and_problems_never_stop_recording(monkeypatch):
    chrome._update(sites=True)
    monkeypatch.setattr(chrome, "read_sites", lambda *a, **k: {"a.org": 2})
    assert record(monkeypatch)["sites"] == {"a.org": 2}

    def refuse(*a, **k):
        raise RuntimeError("macOS isn't letting macverdict ask Chrome")
    monkeypatch.setattr(chrome, "read_sites", refuse)
    assert "sites" not in record(monkeypatch) and "isn't letting" in chrome.load_config()["error"]


def test_turning_off_mid_read_drops_the_sites(monkeypatch):
    chrome._update(sites=True)
    monkeypatch.setattr(chrome, "read_sites", lambda *a, **k: chrome.turn_off_sites() and {"a.org": 2})
    assert "sites" not in record(monkeypatch) and not chrome.sites_on()


def test_forget_deletes_every_trace(monkeypatch):
    chrome._update(sites=True)
    monkeypatch.setattr(chrome, "read_sites", lambda *a, **k: {"very-private.org": 2})
    record(monkeypatch)
    snap = make_snapshot()
    named = [insights.Insight("blame", "t", "h", "ok", [f"{chrome.SITES_LEAD}very-private.org"])]
    folder = storage.data_dir() / "reports"
    folder.mkdir()
    (folder / "report-2026-12-28.html").write_text(report.build([], snap, evaluate(snap), 7, named))
    (folder / "report-2026-12-21.html").write_text(report.build([], snap, evaluate(snap), 7, []))
    assert chrome.forget_sites() == (1, 1)
    assert [p.name for p in folder.iterdir()] == ["report-2026-12-21.html"]
    left = b"".join(p.read_bytes() for p in storage.data_dir().rglob("*") if p.is_file())
    assert b"very-private" not in left
    kept = storage.load(storage.connect(), 1, full=True)
    assert len(kept) == 1 and kept[0]["snapshot"]["chrome"] == {"pages": 1}


def test_turning_on_needs_a_yes_and_an_answer_from_chrome(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    monkeypatch.setattr(chrome, "turn_on_sites", lambda: asked.append(1))
    assert cli.main(["chrome", "sites", "on"]) == 1 and not asked
    monkeypatch.undo()
    monkeypatch.setenv("MACVERDICT_HOME", str(tmp_path / "data"))
    with pytest.raises(RuntimeError, match="setup"):
        chrome.turn_on_sites()


@pytest.mark.parametrize("answer,on", [("ok", True), ("Chrome couldn't list its tabs", False), (None, False)])
def test_turned_on_only_if_chrome_answered(monkeypatch, answer, on):
    import plistlib
    plist = notifier.app_path() / "Contents" / "Info.plist"
    plist.parent.mkdir(parents=True)
    plist.write_bytes(plistlib.dumps(notifier.info_plist()))
    monkeypatch.setattr(notifier, "is_installed", lambda: True)
    monkeypatch.setattr(chrome.subprocess, "run", lambda *a, **k: chrome._update(probe=answer))
    if on:
        chrome.turn_on_sites()
    else:
        with pytest.raises(RuntimeError):
            chrome.turn_on_sites()
    assert chrome.sites_on() is on
