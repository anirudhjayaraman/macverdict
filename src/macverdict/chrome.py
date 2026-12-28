"""What Chrome was doing when the Mac slowed down.

Two layers:

1. Breakdown (always on, no permission): how many processes Chrome runs, of which kind,
   and whether one page dwarfs the rest. Process arguments are only checked for their
   type and never stored.
2. Site patterns (off until `macverdict chrome sites on`): which sites are open, asked of
   Chrome through AppleScript. Only site names such as "docs.google.com" ever leave the
   script below: no paths, no titles, nothing from Incognito windows.

Chrome doesn't tell other programs which page uses how much memory, so site patterns are
links between "was open" and "was slow", not measurements.
"""

from __future__ import annotations

import ipaddress
import json
import plistlib
import re
import statistics
import subprocess
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from . import notifier, storage
from .fmt import human_bytes

APP = "Google Chrome"
GB = 1024 ** 3


# --------------------------------------------------------------------------- 1. breakdown

def process_kind(cmdline: list[str]) -> str:
    kind = next((a[7:] for a in cmdline if a.startswith("--type=")), "browser")
    if kind == "renderer":
        if "--extension-process" in cmdline:
            return "extension"
        return "other" if "--top-chrome-webui" in cmdline else "page"  # that flag: Chrome's own toolbar etc.
    return "graphics" if kind == "gpu-process" else "other"


def summarize(rows: list[dict]) -> dict[str, Any] | None:
    """Totals by kind from the process table, or None when Chrome isn't running."""
    mine = [r for r in rows if r["app"] == APP]
    if not mine:
        return None
    sizes = {k: [r["rss"] for r in mine if r.get("kind", "other") == k]
             for k in ("page", "extension", "graphics", "other")}
    return {
        "pages": len(sizes["page"]), "pages_rss": sum(sizes["page"]),
        "largest_page_rss": max(sizes["page"], default=0),
        "extensions": len(sizes["extension"]), "extensions_rss": sum(sizes["extension"]),
        "graphics_rss": sum(sizes["graphics"]), "other_rss": sum(sizes["other"]),
    }


def _usage(row: dict) -> dict | None:
    snap = row.get("snapshot") or {}
    app = next((a for a in snap.get("apps") or [] if a["name"] == APP), None)
    if not app or not app.get("processes"):
        return None
    detail = snap.get("chrome")
    if detail:
        largest = detail["largest_page_rss"] or None
    else:  # samples from before the breakdown existed only kept the five biggest processes
        largest = max((p["rss"] for p in snap.get("top_memory") or []
                       if p["name"].startswith(APP) and "Renderer" in p["name"]), default=None)
    return {"rss": app["rss"], "processes": app["processes"], "largest": largest, "detail": detail}


def _days(rows: list[dict]) -> int:
    return len({datetime.fromtimestamp(r["ts"]).date() for r in rows})


def pattern(slow: list[dict], calm: list[dict]) -> tuple[str, list[str], str, str] | None:
    """(headline, details, advice, brief) on how Chrome differed when the Mac was slow, or None if too little is known."""
    s = [u for u in map(_usage, slow) if u]
    c = [u for u in map(_usage, calm) if u]
    if len(s) < 10 or len(c) < 30:
        return None
    med = statistics.median
    procs, calm_procs = med(u["processes"] for u in s), med(u["processes"] for u in c)
    big = [u["largest"] for u in s if u["largest"]]
    calm_big = [u["largest"] for u in c if u["largest"]]

    def heavy(us: list[dict]) -> float:
        known = [u for u in us if u["largest"]]
        return sum(u["largest"] >= 1.5 * GB or u["largest"] >= 0.4 * u["rss"] for u in known) / len(us)

    details = []
    if heavy(s) >= 0.5 and heavy(s) >= 1.5 * heavy(c):
        brief = "One heavy Chrome page"
        headline = "Your slowdowns come with one very heavy Chrome page, not lots of small ones."
        advice = ("When it's slow, open Chrome's Task Manager (Window menu), sort by memory "
                  "and close the page at the top.")
    elif procs >= 1.3 * calm_procs:
        one_page = big and calm_big and med(big) >= 1.25 * med(calm_big)
        brief = "Many Chrome pages at once"
        headline = ("Your slowdowns come with many Chrome pages open at once"
                    + ("." if one_page or not big else ", not one heavy page."))
        edge = int(sorted(u["processes"] for u in s)[len(s) // 4] // 5 * 5)
        s_hi, c_hi = (sum(u["processes"] >= edge for u in us) for us in (s, c))
        s_lo, c_lo = len(s) - s_hi, len(c) - c_hi
        if edge and s_lo and c_lo and s_hi + c_hi:
            ratio = (s_hi / (s_hi + c_hi)) / (s_lo / (s_lo + c_lo))
            if ratio >= 1.5:
                details.append(f"Slowdowns were {ratio:.1f}× as common with {edge} or more Chrome processes running. "
                               "Each open page, embedded page or extension usually gets its own.")
        advice = ("Close or bookmark tabs you aren't using, or turn on Memory Saver in Chrome's "
                  "Performance settings.")
    else:
        brief = "No clear cause"
        headline = f"{APP} was your biggest app in slowdowns, but it looked much the same the rest of the time."
        advice = "Look at what else was running: Chrome alone doesn't explain these slowdowns."
    details.append(f"In slowdowns: typically {procs:.0f} Chrome processes using {human_bytes(med(u['rss'] for u in s))}. "
                   f"Otherwise: {calm_procs:.0f} using {human_bytes(med(u['rss'] for u in c))}.")
    if big and calm_big:
        details.append(f"Largest single page: typically {human_bytes(med(big))} in slowdowns, "
                       f"{human_bytes(med(calm_big))} otherwise.")
    split = [u["detail"] for u in s if u["detail"]]
    if len(split) >= 10:
        total = sum(d["pages_rss"] + d["extensions_rss"] + d["graphics_rss"] + d["other_rss"] for d in split) or 1
        share = {k: 100 * sum(d[f"{k}_rss"] for d in split) / total for k in ("pages", "extensions", "graphics")}
        details.append(f"Of Chrome's memory in slowdowns, pages took {share['pages']:.0f}%, "
                       f"extensions {share['extensions']:.0f}% and graphics {share['graphics']:.0f}%.")
    details += site_patterns(slow, calm)
    if _days(slow) < 5:
        details.append("The slowdowns fell on only a few days, so treat this as an early read.")
    return headline, details, advice, brief


# --------------------------------------------------------------------------- 2. site patterns

SITES_LEAD = "Sites: "
MIN_SITE_SAMPLES, MIN_SITE_SLOW, MIN_SITE_DAYS = 100, 10, 3
KINDS = {
    "video sites": {"youtube.com", "netflix.com", "twitch.tv", "vimeo.com", "primevideo.com", "hotstar.com",
                    "disneyplus.com", "hulu.com"},
    "online documents": {"docs.google.com", "notion.so", "office.com", "sharepoint.com", "airtable.com"},
    "design tools": {"figma.com", "canva.com", "miro.com"},
    "email and chat": {"mail.google.com", "outlook.live.com", "outlook.office.com", "slack.com",
                       "web.whatsapp.com", "discord.com", "teams.microsoft.com", "web.telegram.org"},
    "video calls": {"meet.google.com", "zoom.us"},
    "social media": {"facebook.com", "instagram.com", "x.com", "twitter.com", "linkedin.com", "reddit.com",
                     "tiktok.com"},
    "AI chat": {"chatgpt.com", "claude.ai", "gemini.google.com", "perplexity.ai"},
}


def _is_kind(host: str, sites: set[str]) -> bool:
    return any(host == s or host.endswith("." + s) for s in sites)


def _sites(row: dict) -> dict[str, int] | None:
    return ((row.get("snapshot") or {}).get("chrome") or {}).get("sites")


def _link(slow: list[dict], calm: list[dict], has, middle: float) -> float | None:
    """How many times as common slowdowns were while `has(sites)`, comparing like with like on tab count.

    Many tabs mean both more slowdowns and more sites open, so any site would look guilty.
    Samples are split at the usual number of tabs and compared within each half
    (a Mantel-Haenszel risk ratio).
    """
    with_, without = 0.0, 0.0
    for busy in (False, True):
        group = [[has(s) for s in side if (sum(s.values()) > middle) == busy] for side in (slow, calm)]
        slow_on, calm_on = sum(group[0]), sum(group[1])
        slow_off, calm_off = len(group[0]) - slow_on, len(group[1]) - calm_on
        on, off = slow_on + calm_on, slow_off + calm_off
        if on and off:
            with_ += slow_on * off / (on + off)
            without += slow_off * on / (on + off)
    return with_ / without if without else None


def site_patterns(slow: list[dict], calm: list[dict]) -> list[str]:
    slow = [r for r in slow if _sites(r)]
    calm_sites = [s for s in map(_sites, calm) if s]
    slow_sites = [_sites(r) for r in slow]
    everything = slow_sites + calm_sites
    if len(everything) < MIN_SITE_SAMPLES or len(slow) < MIN_SITE_SLOW or _days(slow) < MIN_SITE_DAYS:
        return []
    middle = statistics.median(sum(s.values()) for s in everything)
    tests = [(f"{name} were open", lambda s, k=sites: any(_is_kind(h, k) for h in s))
             for name, sites in KINDS.items()]
    for host in {h for s in slow_sites for h in s}:
        tests.append((f"{host} was open", lambda s, h=host: h in s))
        tests.append((f"5 or more {host} tabs were open", lambda s, h=host: s.get(h, 0) >= 5))
    found = []
    for label, has in tests:
        on = sum(map(has, everything))
        slow_on = [r for r in slow if has(_sites(r))]
        # Skip sites seen too rarely, or open nearly always: neither can be compared.
        if min(on, len(everything) - on) < 20 or len(slow_on) < MIN_SITE_SLOW or _days(slow_on) < MIN_SITE_DAYS:
            continue
        ratio = _link(slow_sites, calm_sites, has, middle)
        if ratio and ratio >= 2:
            found.append((ratio, label))
    if not found:
        return [f"{SITES_LEAD}no site or kind of site stands out in slowdowns so far."]
    top = sorted(found, key=lambda f: (-f[0], f[1]))[:3]
    return [f"{SITES_LEAD}slowdowns were {ratio:.1f}× as common while {label}." for ratio, label in top] + [
        "That allows for how many tabs were open, but it's a link, not proof of the cause."]


def site_progress(rows: list[dict]) -> str:
    n = sum(1 for r in rows if _sites(r))
    return (f"{n} samples with sites so far. Patterns need at least {MIN_SITE_SAMPLES}, including "
            f"{MIN_SITE_SLOW} slowdowns over {MIN_SITE_DAYS} days.")


# Reduces every address to its site name before anything leaves the script.
READ_SITES_JS = r"""
function siteNames(chrome) {
  const names = [];
  const windows = chrome.windows;
  for (let i = 0; i < windows.length; i++) {
    if (windows[i].mode() !== "normal") continue;  // never Incognito
    for (const url of windows[i].tabs.url()) {
      const m = /^https?:\/\/(?:[^\/?#]*@)?(\[[^\]]*\]|[^\/?#:]+)/i.exec(url || "");
      if (m) names.push(m[1].toLowerCase());
    }
  }
  return JSON.stringify(names);
}
"""
RUN_JS = 'function run() { return siteNames(Application("com.google.Chrome")); }'


def tidy_host(host: str) -> str:
    host = host.strip("[]").rstrip(".")
    try:
        ipaddress.ip_address(host)
        return "local or private site"
    except ValueError:
        pass
    if "." not in host or host.endswith((".local", ".internal", ".lan", ".home", ".test", ".localhost")):
        return "local or private site"
    return host[4:] if host.startswith("www.") else host


def read_sites(timeout: float = 10) -> dict[str, int]:
    """Open tabs per site. Raises RuntimeError with a readable reason."""
    try:
        res = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", READ_SITES_JS + RUN_JS],
                             capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Chrome didn't answer (is a permission prompt waiting?)") from None
    if res.returncode != 0:
        if "-1743" in res.stderr:
            raise RuntimeError("macOS isn't letting macverdict ask Chrome. Allow it in System Settings > "
                               "Privacy & Security > Automation")
        raise RuntimeError("Chrome couldn't list its tabs")  # stderr could quote an address, so leave it out
    return dict(Counter(tidy_host(h) for h in json.loads(res.stdout)))


# --------------------------------------------------------------------------- settings

def config_path() -> Path:
    return storage.data_dir() / "chrome.json"


def load_config() -> dict[str, Any]:
    try:
        return json.loads(config_path().read_text())
    except (FileNotFoundError, ValueError):
        return {}  # damaged settings mean off


def sites_on() -> bool:
    return load_config().get("sites") is True


def _update(**changes) -> None:
    storage.write_private(config_path(), json.dumps({**load_config(), **changes}, indent=2))


def add_sites(snap: dict) -> None:
    """Called by the recorder: add open sites to a sample, if that's on and Chrome is running."""
    if not sites_on() or not snap.get("chrome"):
        return
    error = None
    try:
        snap["chrome"]["sites"] = read_sites()
    except Exception as e:
        error = str(e) if isinstance(e, RuntimeError) else type(e).__name__
    with storage.lock("chrome"):
        if sites_on():  # it may have been turned off while Chrome was answering
            _update(error=error, **({} if error else {"last_read": time.time()}))


def save_sample(save, snap: dict) -> None:
    """Run `save()`, dropping the sites if they were turned off or forgotten meanwhile."""
    with storage.lock("chrome"):
        if snap.get("chrome") and not sites_on():
            snap["chrome"].pop("sites", None)
        save()


def turn_on_sites() -> None:
    """Ask for macOS's permission as the background app, and turn on only if Chrome answers."""
    if not notifier.is_installed():
        raise RuntimeError("run `macverdict setup` first: site patterns need background recording and its app")
    with open(notifier.app_path() / "Contents" / "Info.plist", "rb") as f:
        if "NSAppleEventsUsageDescription" not in plistlib.load(f):
            notifier.install()  # built by an older version, which macOS would refuse without asking
    with storage.lock("chrome"):
        _update(sites=False, probe=None)
    # Through the app, so that macOS asks about "macverdict" and the answer covers the background job.
    subprocess.run(["open", "-n", "-g", "-W", str(notifier.app_path()), "--args", "--run",
                    storage.stable_python(), "-m", "macverdict", "chrome", "sites", "probe"],
                   capture_output=True, timeout=150)
    answer = load_config().get("probe")
    if answer != "ok":
        raise RuntimeError(answer or "the background app didn't answer")
    with storage.lock("chrome"):
        _update(sites=True, probe=None, error=None)


def probe() -> None:
    """Runs inside the background app: try once, keep nothing but whether it worked."""
    try:
        read_sites(timeout=120)
        answer = "ok"
    except Exception as e:
        answer = str(e) if isinstance(e, RuntimeError) else type(e).__name__
    with storage.lock("chrome"):
        _update(probe=answer)


def turn_off_sites() -> bool:
    with storage.lock("chrome"):
        was_on = sites_on()
        config_path().unlink(missing_ok=True)
    return was_on


REPORT_MARK = "<!-- macverdict: names sites -->"


def forget_sites() -> tuple[int, int]:
    """Turn sites off and delete every stored name. Returns (samples cleaned, reports deleted)."""
    cleaned = 0
    with storage.lock("chrome"):
        config_path().unlink(missing_ok=True)
        conn = storage.connect()
        try:
            conn.execute("PRAGMA secure_delete = ON")
            for row in conn.execute("SELECT ts, snapshot FROM samples WHERE snapshot LIKE '%\"sites\"%'").fetchall():
                snap = json.loads(row["snapshot"])
                if (snap.get("chrome") or {}).pop("sites", None) is not None:
                    conn.execute("UPDATE samples SET snapshot = ? WHERE ts = ?", (json.dumps(snap), row["ts"]))
                    cleaned += 1
            conn.commit()
            conn.execute("VACUUM")
        finally:
            conn.close()
    folder = storage.data_dir()
    deleted = 0
    for path in [folder / "report.html", *(folder / "reports").glob("report-*.html")]:
        if path.exists() and REPORT_MARK in path.read_text():
            path.unlink()
            deleted += 1
    return cleaned, deleted
