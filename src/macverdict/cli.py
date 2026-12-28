"""Command-line interface: `macverdict check | record | report | history | schedule | export`."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from . import __version__, chrome, insights, longterm, notifier, report, reports, scheduler, storage
from .checks import evaluate, health_score, worst_level
from .collectors import collect
from .fmt import color, days_label, human_bytes, human_duration


def _print_check(snap: dict, findings: list, score: int) -> None:
    s = snap["system"]
    tone = "ok" if score >= 85 else "warn" if score >= 60 else "critical"
    print(color(f"macverdict · {s.get('chip')} · macOS {s.get('macos')} · "
                f"{human_bytes(s['memory_total'])} RAM · up {human_duration(snap['timestamp'] - s['boot_time'])}", "dim"))
    print(f"\nHealth score: {color(str(score), tone)} / 100\n")
    for f in findings:
        print(f"  {color(f.level.upper().ljust(8), f.level)} {f.area.ljust(8)} {f.message}")
        if f.advice and f.level != "ok":
            print(color(f"  {'':8} {'':8} → {f.advice}", "dim"))
    def procs(a: dict) -> str:
        n = a.get("processes", 1)
        return color(f"  ({n} processes)", "dim") if n > 1 else ""

    print(color("\n  Top CPU", "bold"))
    for a in insights.apps_in(snap, "cpu_percent")[:3]:
        print(f"    {a['cpu_percent']:6.1f}%  {a['name']}{procs(a)}")
    print(color("  Top memory", "bold"))
    for a in insights.apps_in(snap, "rss")[:3]:
        print(f"    {human_bytes(a['rss']):>9}  {a['name']}{procs(a)}")
    print()


def cmd_setup(args) -> int:
    """Everything a new user needs, in one command."""
    print("Setting up macverdict on this Mac...\n")
    if storage.legacy_dir().exists():
        if (storage.data_dir() / "history.db").exists():
            print(color("  ✓", "ok"), "Your history from macpulse (macverdict's old name) is here; "
                  "the old folder is kept as a backup.")
        removed = scheduler.remove_legacy()
        if removed:
            print(color("  ✓", "ok"), f"Removed macpulse's old {' and '.join(removed)}.")
    if args.no_notify:
        print(color("  -", "dim"), "Alerts turned off (--no-notify).")
    else:
        try:
            notifier.install()
            print(color("  ✓", "ok"), "Built the macverdict alert app (clicking an alert opens your report).")
        except RuntimeError as e:
            print(color("  -", "dim"), f"Skipped clickable alerts: {e}")
            print(color("    ", "dim"), "Alerts still work; they just open Script Editor when clicked.")
    scheduler.install(args.every, notify=not args.no_notify)
    shown_as = '"macverdict"' if notifier.is_installed() else '"python3"'
    print(color("  ✓", "ok"), f"Recording in the background every {args.every} minutes "
          f"(listed as {shown_as} in System Settings > General > Login Items).")
    if not args.no_notify:
        if notifier.is_installed():
            status = notifier.send("macverdict is set up", "You'll only hear from macverdict when something is "
                                   "critical. Click to see your report.", notifier.report_command(), timeout=60)
            if status == "ok":
                print(color("  ✓", "ok"), "Sent a test alert, and macOS is allowing alerts from macverdict.")
            else:
                print(color("  !", "warn"), f"The test alert didn't go through ({status}).")
                print("    Allow alerts in System Settings > Notifications > macverdict, then run `macverdict notify-test`.")
        else:
            scheduler.notify("macverdict is set up", "You'll only hear from macverdict when something is critical.",
                             open_report=False)
            print(color("  ✓", "ok"), "Sent a test alert.")
    print("\nDone. Try these:")
    print("  macverdict            check your Mac right now")
    print("  macverdict insights   why it was slow, RAM verdict, battery forecast (best after a few days)")
    print("  macverdict report     everything in your browser")
    print("  macverdict uninstall  stop and remove the background parts")
    return 0


def cmd_uninstall(args) -> int:
    if reports.turn_off():
        print(f"Turned off scheduled reports; saved ones are kept in {reports.reports_dir()}.")
    if chrome.turn_off_sites():
        print("Turned off Chrome site patterns. To delete the stored site names too: macverdict chrome sites forget")
    agent = scheduler.uninstall()
    app = notifier.uninstall()
    print("Stopped background recording." if agent else "Background recording wasn't on.")
    if app:
        print("Removed the macverdict alert app.")
    print(f"Your history is kept in {storage.data_dir()}; delete that folder to remove it too.")
    print("To remove the command itself: brew uninstall macverdict, pipx uninstall macverdict, "
          "or uv tool uninstall macverdict (whichever you used).")
    return 0


def cmd_check(args) -> int:
    snap = collect(args.interval)
    findings = evaluate(snap)
    score = health_score(findings)
    if args.json:
        print(json.dumps({"score": score, "findings": [f.to_dict() for f in findings], "snapshot": snap}, indent=2))
    else:
        _print_check(snap, findings, score)
        if not scheduler.status()["installed"]:
            print(color("Tip: run `macverdict setup` to record in the background and unlock `macverdict insights`.\n",
                        "dim"))
    if args.save:
        with storage.connect() as conn:
            storage.save(conn, snap, findings, score)
    return 2 if worst_level(findings) == "critical" else 0


def cmd_record(args) -> int:
    snap = collect(args.interval)
    findings = evaluate(snap)
    score = health_score(findings)
    chrome.add_sites(snap)
    with storage.connect() as conn:
        chrome.save_sample(lambda: storage.save(conn, snap, findings, score), snap)
        longterm.tidy(conn, args.keep_days)
    if args.notify:
        bad = [f for f in findings if f.level in ("warn", "critical")]
        if any(f.level == "critical" for f in bad):
            scheduler.notify(f"macverdict: health {score}/100", "; ".join(f.message for f in bad[:2]))
    try:
        problem = reports.run_if_due(notify=args.notify)
    except Exception as e:  # a report problem must never look like a recording problem
        problem = f"{type(e).__name__}: {e}"
    if problem:
        print(f"{datetime.now():%Y-%m-%d %H:%M} scheduled report failed: {problem}", file=sys.stderr)
    if not args.quiet:
        print(f"recorded: score {score}, cpu {snap['cpu']['percent']:.0f}%, "
              f"pressure {snap['memory']['pressure']['level']}, swap {human_bytes(snap['memory']['swap_used'])}")
    return 0


INSIGHT_STYLE = {"good": "ok", "ok": "info", "attention": "warn"}


def cmd_insights(args) -> int:
    with storage.connect() as conn:
        rows = storage.load(conn, args.days, full=True)
    if not rows:
        print("No history yet. Run `macverdict schedule install` and check back in a day or two.")
        return 0
    memory_total = rows[-1]["snapshot"]["system"]["memory_total"]
    model = insights.hardware_model()
    found = insights.build(rows, memory_total, model)
    if args.json:
        print(json.dumps([i.to_dict() for i in found], indent=2))
        return 0
    print(color(f"macverdict insights · {model or 'Mac'} · {human_bytes(memory_total)} RAM · "
                f"last {days_label(args.days)}", "dim"))
    for i in found:
        style = INSIGHT_STYLE[i.level]
        print(f"\n{color('●', style)} {color(i.title, 'bold')}")
        print(f"  {color(i.headline, style)}")
        if i.subline:
            print(f"  {color(i.subline, style)}")
        for d in i.details:
            print(f"    · {d}")
        if i.action:
            print(f"    → {i.action}")
        if i.confidence:
            print(color(f"    {i.confidence}", "dim"))
    print()
    return 0


def cmd_report(args) -> int:
    snap = collect(args.interval)
    findings = evaluate(snap)
    with storage.connect() as conn:
        storage.save(conn, snap, findings, health_score(findings))
        rows = storage.load(conn, args.days, full=True)
        previous = storage.load(conn, args.days, skip_days=args.days)
    found = insights.build(rows, snap["system"]["memory_total"], insights.hardware_model())
    out = Path(args.out) if args.out else storage.data_dir() / "report.html"
    out.write_text(report.build(rows, snap, findings, args.days, found, previous))
    print(f"Report written to {out}")
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())
    return 0


def _chrome_overview(args) -> None:
    snap = collect(args.interval)
    now = snap["chrome"]
    if now:
        print(color("Chrome right now", "bold"))
        for label, n, rss in (("Pages", now["pages"], now["pages_rss"]),
                              ("Extensions", now["extensions"], now["extensions_rss"]),
                              ("Graphics", None, now["graphics_rss"]), ("Chrome itself", None, now["other_rss"])):
            print(f"  {label:<14}{human_bytes(rss):>9}" + (f"  ({n} processes)" if n is not None else ""))
        print(f"  {'Largest page':<14}{human_bytes(now['largest_page_rss']):>9}")
        print(color("  To see which page that is: Chrome's Window menu > Task Manager.", "dim"))
    else:
        print("Chrome isn't running.")
    with storage.connect() as conn:
        rows = storage.load(conn, args.days, full=True)
    print()
    blame = insights.slowdown_blame(rows) if rows else None
    if blame:
        print(color(f"Slowdowns over the last {days_label(args.days)}", "bold"))
        print(f"  {blame.headline}")
        for d in blame.details:
            print(f"    · {d}")
        if blame.action:
            print(f"    → {blame.action}")
        print(color(f"    {blame.confidence}\n", "dim"))
    _sites_status(rows)


def _sites_status(rows: list[dict]) -> None:
    cfg = chrome.load_config()
    if not chrome.sites_on():
        print("Site patterns are off. To learn which sites are open when it's slow: macverdict chrome sites on")
        return
    print(f"Site patterns are on. {chrome.site_progress(rows)}")
    if cfg.get("last_read"):
        print(f"  Last read: {_when(cfg['last_read'])}")
    if cfg.get("error"):
        print(color(f"  Problem: {cfg['error']}.", "warn"))


SITES_NOTICE = """This lets macverdict ask Chrome which sites are open, each time it records a sample.

  Kept on this Mac:  site names and tab counts, like "docs.google.com: 3"
  Never kept:        full addresses, page titles, anything in Incognito windows
  Worth knowing:     site names can be sensitive, and may appear in reports you share

macOS will ask whether macverdict may control Google Chrome. That permission is broader than
reading tabs, but reading tabs is all macverdict uses it for.
"""


def cmd_chrome(args) -> int:
    try:
        if not args.topic:
            _chrome_overview(args)
        elif args.action == "probe":
            chrome.probe()
        elif args.action == "on":
            if not sys.stdin.isatty():
                print("Run this in a terminal: it asks you to confirm.", file=sys.stderr)
                return 1
            print(SITES_NOTICE)
            if input("Turn on site patterns? Type yes: ").strip().lower() != "yes":
                print("Left off.")
                return 1
            print("Asking Chrome (it needs to be open)...")
            chrome.turn_on_sites()
            print("Site patterns are on, and stay on after restarts. Expect results in a few weeks.\n"
                  "To stop: macverdict chrome sites off. To also delete the names: macverdict chrome sites forget")
        elif args.action == "off":
            print("Turned off site patterns. Stored site names are kept; delete them with "
                  "`macverdict chrome sites forget`." if chrome.turn_off_sites() else "Site patterns weren't on.")
        elif args.action == "forget":
            cleaned, deleted = chrome.forget_sites()
            print(f"Site patterns are off. Deleted site names from {cleaned} samples"
                  + (f", and {deleted} saved report(s) that named sites." if deleted else "."))
        else:
            with storage.connect() as conn:
                _sites_status(storage.load(conn, args.days, full=True))
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(f"macverdict chrome: {e}", file=sys.stderr)
        return 1
    return 0


def _when(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts):%a %d %b %Y, %H:%M}"


def _reports_status() -> None:
    cfg = reports.load_config()
    if not cfg.get("enabled"):
        print("Scheduled reports are off. Turn them on with `macverdict reports on`.")
        return
    print(f"Scheduled reports are on: {reports.PERIOD_NAMES[cfg['every']]}, "
          f"next one {_when(reports.next_slot(cfg, time.time()))}.")
    print(f"  Folder:  {reports.reports_dir()} (keeps the last {reports.KEEP})")
    print(f"  Saved:   {_when(cfg['last_saved']) if cfg.get('last_saved') else 'none yet'}")
    if cfg.get("last_error"):
        print(color(f"  Problem: {cfg['last_error']}", "warn"))
        print(f"           Failed {cfg['failures']} time(s); trying again after {_when(cfg['retry_at'])}.")
    if not scheduler.status()["installed"]:
        print(color("  Background recording is off, so reports won't run. Turn it on with `macverdict setup`.", "warn"))


def cmd_reports(args) -> int:
    try:
        if args.action == "on":
            reports.turn_on(args.every, args.at)
            _reports_status()
        elif args.action == "off":
            print("Turned off scheduled reports. Saved ones are kept." if reports.turn_off()
                  else "Scheduled reports weren't on.")
        elif args.action == "now":
            print(f"Report saved to {reports.make_now()}")
        else:
            _reports_status()
    except (ValueError, RuntimeError, OSError) as e:
        print(f"macverdict reports: {e}", file=sys.stderr)
        return 1
    return 0


def _set_keep_days(days: int) -> int:
    if days < 0:
        print("Use a number of days, or 0 to keep everything.", file=sys.stderr)
        return 1
    if days == 0:
        longterm.set_keep_days(None)
        print("Keeping all history: a year in full detail, then daily summaries for good.")
        return 0
    with storage.connect() as conn:
        lost = longterm.older_than(conn, days)
    if lost:
        print(f"This permanently deletes {lost} day(s) of history older than {days} days.")
        if not sys.stdin.isatty() or input("Type yes to go ahead: ").strip().lower() != "yes":
            print("Nothing was changed.")
            return 1
    longterm.set_keep_days(days)
    print(f"History older than {days} days will be deleted from the next sample on.")
    return 0


def _print_months() -> int:
    with storage.connect() as conn:
        months = longterm.monthly(conn)
    if not months:
        print("No history yet. Run `macverdict setup` to record automatically.")
        return 0
    print(f"  {'month':<10}{'checks':>8}{'slow':>7}{'health':>8}{'peak swap':>11}{'battery*':>10}{'cycles':>8}")
    for m in months:
        def show(v, spec, unit=""):
            return f"{v:{spec}}{unit}" if v is not None else "–"
        print(f"  {m['month']:<10}{m['samples']:>8}{m['slow_percent']:>6.0f}%{show(m['score'], '.0f'):>8}"
              f"{human_bytes(m['swap_peak']):>11}{show(m['battery_raw'], '.1f', '%'):>10}{show(m['cycles'], ','):>8}")
    print("\n  slow: share of checks when your Mac was under strain. cycles: used so far, of 1,000 rated.")
    print("  * the raw reading, good for spotting a trend. It can sit below what System Settings shows.")
    return 0


def cmd_history(args) -> int:
    if args.keep_days is not None:
        return _set_keep_days(args.keep_days)
    if args.monthly:
        return _print_months()
    with storage.connect() as conn:
        rows = storage.load(conn, args.days)
    if not rows:
        print("No history yet. Run `macverdict record`, or `macverdict schedule install` to record automatically.")
        return 0
    metrics = [("score", "Health score", ""), ("cpu_percent", "CPU %", ""), ("mem_percent", "Memory %", ""),
               ("swap_used", "Swap", "bytes"), ("disk_free_percent", "Disk free %", ""),
               ("battery_temp_c", "Battery °C", "")]
    print(f"{len(rows)} samples over the last {days_label(args.days)}\n")
    print(f"  {'metric':<14}{'min':>10}{'avg':>10}{'max':>10}")
    for key, label, kind in metrics:
        vals = [r[key] for r in rows if r[key] is not None]
        if not vals:
            continue
        lo, avg, hi = min(vals), sum(vals) / len(vals), max(vals)
        f = human_bytes if kind == "bytes" else (lambda v: f"{v:.1f}")
        print(f"  {label:<14}{f(lo):>10}{f(avg):>10}{f(hi):>10}")
    pressures = [r["pressure"] for r in rows]
    elevated = sum(p in ("warn", "critical") for p in pressures)
    print(f"\n  Memory pressure elevated in {elevated}/{len(rows)} samples; "
          f"throttled in {sum(r['throttled'] or 0 for r in rows)}/{len(rows)}.")
    return 0


def cmd_schedule(args) -> int:
    if args.action == "install":
        path = scheduler.install(args.every, notify=not args.no_notify)
        print(f"Installed launchd agent ({path}); recording every {args.every} min.")
        print(f"Data: {storage.data_dir()}")
        if not args.no_notify and not notifier.is_installed():
            print("Tip: run `macverdict notifier install` so alerts open your report when clicked.")
    elif args.action == "remove":
        print("Removed launchd agent." if scheduler.uninstall() else "No agent was installed.")
    else:
        st = scheduler.status()
        if not st["installed"]:
            print("Not scheduled. Run `macverdict schedule install`.")
        else:
            print(f"Scheduled every {st['every_minutes']} min · loaded: {st['loaded']} · {st['plist']}")
    return 0


def cmd_notify_test(args) -> int:
    if not notifier.is_installed():
        scheduler.notify("macverdict test", "Notifications work.", open_report=False)
        print("Sent with osascript (shown as Script Editor; clicking opens Script Editor).\n"
              "For banners that open your report when clicked: macverdict notifier install\n"
              "No banner? Allow notifications for Script Editor in System Settings > Notifications.")
        return 0
    status = notifier.send("macverdict test", "Notifications work. Click to open your report.",
                           notifier.report_command(), timeout=60)
    if status == "ok":
        print("Sent. Click the banner to open your macverdict report.")
        return 0
    print(f"The macverdict notifier couldn't post ({status}).\n"
          "Allow it in System Settings > Notifications > macverdict, then run this again.")
    return 1


def cmd_notifier(args) -> int:
    if args.action == "install":
        try:
            path = notifier.install()
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"Built {path}.")
        if scheduler.refresh():
            print("Background agent now runs as \"macverdict\" in System Settings > General > Login Items.")
        print("Run `macverdict notify-test` and click Allow if macOS asks.")
    elif args.action == "remove":
        print("Removed the notifier." if notifier.uninstall() else "The notifier wasn't installed.")
        scheduler.refresh()
    else:
        print(f"Installed at {notifier.app_path()}" if notifier.is_installed()
              else "Not installed. Run `macverdict notifier install` (needs Xcode Command Line Tools).")
    return 0


def cmd_export(args) -> int:
    with storage.connect() as conn:
        rows = storage.load(conn, args.days)
    storage.export_csv(rows, Path(args.out))
    print(f"Exported {len(rows)} rows to {args.out}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="macverdict", description="Performance diagnostics and history for your Mac.")
    p.add_argument("--version", action="version", version=f"macverdict {__version__}")
    sub = p.add_subparsers(dest="command")

    def add(name, func, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(func=func)
        sp.add_argument("--interval", type=float, default=1.0, help="seconds to sample CPU/IO rates (default 1)")
        return sp

    st = sub.add_parser("setup", help="one-step setup: background recording and alerts")
    st.add_argument("--every", type=int, default=15, help="minutes between samples (default 15)")
    st.add_argument("--no-notify", action="store_true", help="never show alerts")
    st.set_defaults(func=cmd_setup)

    un = sub.add_parser("uninstall", help="stop background recording and remove the alert app")
    un.set_defaults(func=cmd_uninstall)

    c = add("check", cmd_check, "diagnose this Mac right now (default)")
    c.add_argument("--json", action="store_true", help="print machine-readable JSON")
    c.add_argument("--save", action="store_true", help="also store this sample in history")

    r = add("record", cmd_record, "take a sample and store it (used by the scheduler)")
    r.add_argument("--notify", action="store_true", help="show a macOS notification on critical findings")
    r.add_argument("--quiet", action="store_true")
    r.add_argument("--keep-days", type=float, help="delete history older than this (default: keep everything)")

    rp = add("report", cmd_report, "build an HTML report with trends and open it")
    rp.add_argument("--days", type=float, default=7)
    rp.add_argument("--out", help="output path (default: data folder/report.html)")
    rp.add_argument("--no-open", action="store_true")

    ch = add("chrome", cmd_chrome, "what Chrome is doing when your Mac slows down")
    ch.add_argument("topic", nargs="?", choices=["sites"], help="site patterns: which sites are open (off by default)")
    ch.add_argument("action", nargs="?", choices=["on", "off", "status", "forget", "probe"], metavar="{on,off,status,forget}",
                    help="turn site patterns on or off, show status (default), or delete all stored site names")
    ch.add_argument("--days", type=float, default=30, help="days of history to use (default 30)")

    rs = sub.add_parser("reports", help="save a report every day, week or month")
    rs.set_defaults(func=cmd_reports)
    ra = rs.add_subparsers(dest="action")
    on = ra.add_parser("on", help="save a report every day, week or month")
    on.add_argument("--every", choices=list(reports.PERIOD_DAYS), default="week", help="how often (default week)")
    on.add_argument("--at", help='when, e.g. "Mon 09:00" (week), "09:00" (day) or "1 09:00" (month)')
    ra.add_parser("status", help="show the schedule and any problem (default)")
    ra.add_parser("now", help="save a report right away")
    ra.add_parser("off", help="stop scheduled reports; saved ones are kept")

    ins = sub.add_parser("insights", help="why your Mac was slow, RAM verdict, battery forecast, throttling")
    ins.add_argument("--days", type=float, default=30)
    ins.add_argument("--json", action="store_true")
    ins.set_defaults(func=cmd_insights)

    h = sub.add_parser("history", help="summarise stored samples in the terminal")
    h.add_argument("--days", type=float, default=7)
    h.add_argument("--monthly", action="store_true", help="one line per month, for all of your history")
    h.add_argument("--keep-days", type=int, metavar="DAYS",
                   help="delete history older than this from now on; 0 keeps everything (the default)")
    h.set_defaults(func=cmd_history)

    s = sub.add_parser("schedule", help="record automatically with launchd")
    s.add_argument("action", choices=["install", "remove", "status"])
    s.add_argument("--every", type=int, default=15, help="minutes between samples (default 15)")
    s.add_argument("--no-notify", action="store_true", help="never show notifications")
    s.set_defaults(func=cmd_schedule)

    n = sub.add_parser("notify-test", help="send a test notification")
    n.set_defaults(func=cmd_notify_test)

    nt = sub.add_parser("notifier", help="build macverdict's own notification app (clickable alerts)")
    nt.add_argument("action", choices=["install", "remove", "status"])
    nt.set_defaults(func=cmd_notifier)

    e = sub.add_parser("export", help="export history to CSV")
    e.add_argument("out")
    e.add_argument("--days", type=float, default=90)
    e.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    if sys.platform != "darwin":
        print("macverdict only supports macOS.", file=sys.stderr)
        return 1
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    commands = {"check", "record", "report", "history", "schedule", "export", "notify-test", "notifier", "insights", "setup", "uninstall",
                "reports", "chrome"}
    # `macverdict` and `macverdict --json` mean `macverdict check ...`.
    if not argv or (argv[0] not in commands and argv[0] not in ("-h", "--help", "--version")
                    and argv[0].startswith("-")):
        argv.insert(0, "check")
    args = parser.parse_args(argv)
    return args.func(args)
