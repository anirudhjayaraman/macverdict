"""Self-contained HTML report (no JavaScript, no CDN) built from stored history."""

from __future__ import annotations

import html
import statistics
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from .chrome import REPORT_MARK, SITES_LEAD
from .fmt import days_label, human_bytes, human_duration
from .insights import APPLE_CYCLES, apps_in, battery_capacity, slow_moments

GB = 1024 ** 3

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1f;--muted:#6e6e73;--line:#e5e5ea;--accent:#2f6fde;
--ok:#1f9d55;--info:#2a7ab0;--warn:#c47f00;--critical:#d1352b;
--usual:#2f6fde;--slow:#d9480f;--fine:#dbe3ec;--some:#f3a76b}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--card:#1e1e21;--ink:#f2f2f4;--muted:#9a9aa0;
--line:#2e2e33;--accent:#6b9cff;--ok:#43c47a;--info:#5aaee0;--warn:#e3a72f;--critical:#ff6b5e;
--usual:#4f86f0;--slow:#e07a2f;--fine:#343a42;--some:#8a5230}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif}
main{max-width:1040px;margin:0 auto;padding:32px 16px 64px}
h1{font-size:28px;margin:0 0 4px;letter-spacing:-.02em}h2{font-size:17px;margin:32px 0 12px}
.sub{color:var(--muted);margin:0 0 24px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:12px}
.tile,.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.tile .k{color:var(--muted);font-size:13px}.tile .v{font-size:26px;font-weight:600;font-variant-numeric:tabular-nums}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px}
@media (min-width:980px){.tiles{grid-template-columns:repeat(4,1fr)}.wide{grid-column:span 2}}
.full{grid-column:1/-1}
.card h3{margin:0 0 4px;font-size:14px}.card .now{color:var(--muted);font-size:13px;margin-bottom:8px}
svg{width:100%;height:auto;display:block}
.f{display:flex;gap:10px;padding:10px 0;border-top:1px solid var(--line)}.f:first-child{border-top:0}
.pill{flex:none;font-size:11px;font-weight:600;text-transform:uppercase;border-radius:6px;padding:2px 7px;
height:fit-content;color:#fff}.ok{background:var(--ok)}.info{background:var(--info)}
.warn{background:var(--warn)}.critical{background:var(--critical)}
.adv{color:var(--muted);font-size:13px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
td,th{text-align:left;padding:6px 4px;border-top:1px solid var(--line);font-size:14px}th{color:var(--muted);font-weight:500}
.ins .k{color:var(--muted);font-size:13px}.ins .hl{font-size:17px;font-weight:600;margin:4px 0 8px;line-height:1.35}
.ok-t{color:var(--ok)}.info-t{color:var(--info)}.warn-t{color:var(--warn)}
.ins ul{margin:0 0 8px;padding-left:18px;font-size:14px}.ins li{margin:3px 0}
.why{color:var(--muted);font-size:13px;margin:6px 0 0;line-height:1.4}.sec{color:var(--muted);margin:-8px 0 12px;font-size:14px}
.top{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:24px 32px}
.top h2{margin:0 0 6px;font-size:24px;line-height:1.2;letter-spacing:-.01em}.top p{margin:0;color:var(--muted)}
.ans{list-style:none;margin:16px 0 0;padding:0}.ans li{display:grid;grid-template-columns:26px 9.5em 1fr;align-items:center;
padding:7px 0;border-top:1px solid var(--line)}.ans span{color:var(--muted);font-size:14px}.ans b{font-weight:600}
.ico{width:18px;height:18px;border-radius:50%;color:#fff;font:700 12px/18px sans-serif;text-align:center}
.top .do{margin:14px 0 0;padding:10px 12px;border-radius:8px;background:var(--bg);color:var(--ink);font-size:14px}
.cap{font-size:14px;font-weight:600;margin:0 0 8px}
.heat{display:grid;gap:2px;align-items:center;font-size:11px;color:var(--muted)}.heat i{height:16px;border-radius:3px}
.heat .off{box-shadow:inset 0 0 0 1px var(--line)}.fine{background:var(--fine)}.some{background:var(--some)}.slow{background:var(--slow)}
.usual{background:var(--usual)}.key{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:10px;font-size:12px;color:var(--muted)}
.key i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.key .off{box-shadow:inset 0 0 0 1px var(--line)}
.meter{position:relative;height:8px;border-radius:4px;background:var(--fine);margin:8px 0}
.meter i{display:block;height:100%;border-radius:4px}.meter u{position:absolute;top:-3px;width:2px;height:14px;background:var(--ink)}
.bars{display:grid;grid-template-columns:minmax(80px,auto) 1fr;gap:10px 12px;align-items:center;font-size:14px}
.bars p{display:flex;align-items:center;gap:8px;margin:0 0 2px;font-size:12px;color:var(--muted);white-space:nowrap}
.bars i{height:10px;border-radius:0 4px 4px 0;min-width:2px}
details{margin-top:32px}summary{cursor:pointer;font-weight:600;font-size:15px;color:var(--accent)}
.ins .sl{margin:0 0 8px;font-size:15px}
footer{margin-top:40px;color:var(--muted);font-size:13px}
"""


GAP_SECONDS = 2 * 3600  # a longer gap between samples means the Mac was asleep or off


def _segments(pts: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
    """Split into runs of consecutive samples, so lines don't bridge sleep."""
    segs = [[pts[0]]]
    for prev, cur in zip(pts, pts[1:]):
        if cur[0] - prev[0] > GAP_SECONDS:
            segs.append([])
        segs[-1].append(cur)
    return segs


def _ticks(t0: float, t1: float) -> list[tuple[float, str]]:
    """Midnight ticks labelled "Mon 19" (thinned for long spans); 6-hour ticks for short ones."""
    start = datetime.fromtimestamp(t0).replace(hour=0, minute=0, second=0, microsecond=0)
    if t1 - t0 < 2 * 86400:
        step, fmt = timedelta(hours=6), "%H:%M"
    else:
        step, fmt = timedelta(days=1), "%a %-d"
    ticks, t = [], start
    while t.timestamp() <= t1:
        if t.timestamp() >= t0:
            ticks.append((t.timestamp(), t.strftime(fmt)))
        t += step
    every = max(1, len(ticks) // 7)
    return ticks[::every]


def _chart(points: list[tuple[float, float]], lo: float = 0, hi: float | None = None,
           unit: str = "", color: str = "var(--accent)",
           bands: list[tuple[float, float]] | None = None) -> str:
    """Line chart with day labels, gaps where the Mac slept, and optional shaded bands."""
    w, plot_h, axis_h, pad, side = 320, 110, 14, 4, 34  # side: room for the scale
    h = plot_h + axis_h
    pts = [(t, v) for t, v in points if v is not None]
    if len(pts) < 2:
        return '<p class="adv">Not enough data yet. Keep recording.</p>'
    t0, t1 = pts[0][0], pts[-1][0]
    hi = hi if hi is not None else max(v for _, v in pts) * 1.1 or 1
    span_t, span_v = (t1 - t0) or 1, (hi - lo) or 1
    base_y = plot_h - pad

    def x_of(t):
        return pad + (t - t0) / span_t * (w - side - pad)

    def y_of(v):
        return plot_h - pad - (min(max(v, lo), hi) - lo) / span_v * (plot_h - 2 * pad)

    shading = "".join(
        f'<rect x="{x_of(a):.1f}" y="{pad}" width="{max(1.5, x_of(b) - x_of(a)):.1f}" '
        f'height="{plot_h - 2 * pad}" fill="var(--warn)" opacity=".18"/>'
        for a, b in bands or [])
    grid = "".join(f'<line x1="0" x2="{w - side}" y1="{y}" y2="{y}" stroke="var(--line)"/>'
                   for y in (pad, plot_h / 2, base_y))
    ticks = "".join(
        f'<line x1="{x_of(t):.1f}" x2="{x_of(t):.1f}" y1="{pad}" y2="{base_y}" stroke="var(--line)" '
        f'stroke-dasharray="2 3"/>'
        f'<text x="{x_of(t):.1f}" y="{h - 2}" text-anchor="middle" font-size="9" fill="var(--muted)">{label}</text>'
        for t, label in _ticks(t0, t1))
    lines = ""
    for seg in _segments(pts):
        coords = " ".join(f"{x_of(t):.1f},{y_of(v):.1f}" for t, v in seg)
        if len(seg) == 1:
            x, y = x_of(seg[0][0]), y_of(seg[0][1])
            lines += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.6" fill="{color}"/>'
            continue
        lines += (f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="1.6" '
                  f'stroke-linejoin="round" stroke-linecap="round"/>')
    labels = (f'<text x="{w}" y="12" text-anchor="end" font-size="10" fill="var(--muted)">{hi:.0f}{unit}</text>'
              f'<text x="{w}" y="{base_y - 3}" text-anchor="end" font-size="10" fill="var(--muted)">{lo:.0f}{unit}</text>')
    return f'<svg viewBox="0 0 {w} {h}" role="img">{shading}{grid}{ticks}{lines}{labels}</svg>'


def _pressure_bands(rows: list[dict]) -> list[tuple[float, float]]:
    """Time spans where memory pressure was elevated (each sample shades until the next)."""
    bands = []
    for i, r in enumerate(rows):
        if r.get("pressure") in ("warn", "critical"):
            nxt = rows[i + 1]["ts"] if i + 1 < len(rows) else r["ts"] + 900
            bands.append((r["ts"], min(nxt, r["ts"] + 900)))
    return bands


def _series(rows: list[dict], key: str, scale: float = 1) -> list[tuple[float, float]]:
    return [(r["ts"], r[key] / scale if r[key] is not None else None) for r in rows]


def _card(title: str, now: str, chart: str, why: str) -> str:
    return (f'<div class="card"><h3>{title}</h3><div class="now">{html.escape(now)}</div>{chart}'
            f'<p class="why">{html.escape(why)}</p></div>')


def _period(days: float) -> str:
    return {1: "day", 7: "week", 30: "month"}.get(days, days_label(days))


ICONS = {"good": ("ok", "✓"), "ok": ("info", "i"), "attention": ("warn", "!")}
QUESTIONS = {"blame": "Slowing you down", "ram": "Need more RAM?", "battery": "Battery", "thermal": "Overheating?"}


def _top(rows: list[dict], previous: list[dict], insights: list, days: float) -> str:
    """The whole report at a glance: a verdict, four short answers, and when it was slow."""
    if not rows:
        return '<div class="card top"><h2>There is no history to report on yet.</h2></div>'
    slow = slow_moments(rows)
    share = 100 * len(slow) / len(rows)
    verdict = ("ran smoothly" if share < 5 else "was mostly fine, with some slow spells" if share < 20
               else "struggled a lot")
    text = f"Slow {share:.0f}% of the time"
    if len(previous) >= 30:
        before = 100 * len(slow_moments(previous)) / len(previous)
        change = ("about the same as" if abs(share - before) < 3 else
                  f"{'up' if share > before else 'down'} from {before:.0f}% in")
        text += f", {change} the {_period(days)} before"
    answers = "".join(
        f'<li><div class="ico {ICONS[i.level][0]}" aria-hidden="true">{ICONS[i.level][1]}</div>'
        f"<span>{QUESTIONS[i.key]}</span><b>{html.escape(i.brief)}</b></li>"
        for i in insights if i.brief and i.key in QUESTIONS)
    todo = " ".join(html.escape(i.action) for i in insights if i.action)
    todo = f"<b>What to do:</b> {todo}" if todo else "There is nothing you need to do."
    return (f'<div class="card top"><div><h2>Your Mac {verdict}.</h2><p>{text}.</p>'
            f'<ul class="ans">{answers}</ul><p class="do">{todo}</p></div>'
            f'<div><p class="cap">When it was slow</p>{_slow_map(rows, slow)}</div></div>')


def _slow_map(rows: list[dict], slow: list[dict]) -> str:
    """A grid of hours (or of days, past five weeks), coloured by how much of each was slow."""
    first, last = (datetime.fromtimestamp(r["ts"]).date() for r in (rows[0], rows[-1]))
    hourly = (last - first).days < 35

    def slot(row: dict):
        t = datetime.fromtimestamp(row["ts"])
        return (t.date(), t.hour) if hourly else t.date()

    seen, bad = Counter(map(slot, rows)), Counter(map(slot, slow))

    def cell(key, name: str) -> str:
        n = seen[key]
        share = bad[key] / n if n else 0
        css = "off" if not n else "fine" if not share else "some" if share < .5 else "slow"
        said = f"slow in {bad[key]} of {n} checks" if n else "asleep or off"
        return f'<i class="{css}" title="{name}: {said}"></i>'

    if hourly:
        columns, body = 24, ""
        for n in range((last - first).days + 1):
            day = first + timedelta(days=n)
            body += f"<span>{day:%a} {day.day}</span>" + "".join(
                cell((day, h), f"{day:%a} {day.day}, {h:02}:00") for h in range(24))
        body += "<span></span>" + "".join(
            f'<span style="grid-column:span 6">{label}</span>' for label in ("midnight", "6 am", "noon", "6 pm"))
    else:
        monday = first - timedelta(days=first.weekday())
        columns, body = (last - monday).days // 7 + 1, ""
        for weekday in range(7):
            body += f"<span>{monday + timedelta(days=weekday):%a}</span>"
            for week in range(columns):
                day = monday + timedelta(days=7 * week + weekday)
                body += cell(day, f"{day:%b} {day.day}, {day.year}")
        body += f'<span></span><span style="grid-column:span {columns}">{first:%b %Y} to {last:%b %Y}</span>'
    key = "".join(f'<span><i class="{c}"></i>{label}</span>' for c, label in
                  (("fine", "Fine"), ("some", "Partly slow"), ("slow", "Mostly slow"), ("off", "Asleep or off")))
    return (f'<div class="heat" style="grid-template-columns:44px repeat({columns},minmax(0,1fr))">{body}</div>'
            f'<div class="key">{key}</div>')


def _app_bars(rows: list[dict]) -> str:
    """Typical memory of the biggest apps, and how that differs when the Mac is slow."""
    slow_ts = {r["ts"] for r in slow_moments(rows)}
    sizes: dict[str, tuple[list, list]] = {}
    snaps = [r for r in rows if r.get("snapshot")]
    for r in snaps:
        for a in apps_in(r["snapshot"], "rss"):
            sizes.setdefault(a["name"], ([], []))[r["ts"] in slow_ts].append(a["rss"])
    # Leave out apps that were rarely open.
    typical = {name: [statistics.median(v) if v else None for v in pair] for name, pair in sizes.items()
               if sum(map(len, pair)) >= len(snaps) / 4}
    top = sorted(typical.items(), key=lambda kv: -max(v or 0 for v in kv[1]))[:5]
    if not top:
        return '<p class="adv">No data yet.</p>'
    most = max(v or 0 for _, pair in top for v in pair) or 1
    body = ""
    for name, pair in top:
        bars = "".join(f'<p><i class="{css}" style="width:{75 * v / most:.1f}%"></i>{human_bytes(v)}</p>'
                       for css, v in zip(("usual", "slow"), pair) if v is not None)
        body += f"<span>{html.escape(name)}</span><div>{bars}</div>"
    key = ('<div class="key"><span><i class="usual"></i>Usually</span>'
           '<span><i class="slow"></i>When your Mac was slow</span></div>') if slow_ts else ""
    return f'<div class="bars">{body}</div>{key}'


def _avg(vals: list[Any]) -> float | None:
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def build(rows: list[dict], latest_snapshot: dict, findings: list, days: float,
          insights: list | None = None, previous: list[dict] | None = None) -> str:
    sysinfo = latest_snapshot["system"]
    last = rows[-1] if rows else {}
    # Count each app at most once per sample, so no app can exceed the sample count.
    snaps = [r["snapshot"] for r in rows if r.get("snapshot")]
    offenders = Counter(name for snap in snaps for name in
                        {a["name"] for a in apps_in(snap, "cpu_percent")[:3] if a["cpu_percent"] >= 10})
    mem_hogs = Counter(name for snap in snaps for name in {a["name"] for a in apps_in(snap, "rss")[:3]})

    def stat(label, value, why, fill=None, level="usual", mark=None):
        """A number, a bar showing it as a percentage, and one line on what it means."""
        meter = "" if fill is None else (
            f'<div class="meter"><i class="{level}" style="width:{min(100, max(0, fill)):.0f}%"></i>'
            + (f'<u style="left:{mark}%"></u>' if mark is not None else "") + "</div>")
        return (f'<div class="tile"><div class="k">{label}</div><div class="v">{value}</div>{meter}'
                f'<p class="why">{why}</p></div>')

    def percent(n: int) -> str:
        return f"{100 * n / len(rows):.0f}%" if rows else "–"

    avg_score = _avg([r.get("score") for r in rows])
    avg_cpu = _avg([r["cpu_percent"] for r in rows])
    peak_swap = max((r["swap_used"] or 0 for r in rows), default=0)
    battery = latest_snapshot.get("battery") or {}
    capacity, cycles = battery_capacity(battery), battery.get("cycle_count")
    strained = sum(r.get("pressure") in ("warn", "critical") for r in rows)
    heat = sum(bool(r["throttled"]) for r in rows)
    n, ram = len(rows) or 1, sysinfo["memory_total"]
    tiles = "".join([
        stat("Health score", f"{avg_score:.0f}" if avg_score is not None else "–",
             "Average, out of 100. Above 85 is healthy.", avg_score,
             "ok" if (avg_score or 0) >= 85 else "warn" if (avg_score or 0) >= 60 else "critical", 85),
        stat("Short of memory", percent(strained), "Share of the time. This is what makes a Mac feel slow.",
             100 * strained / n, "warn"),
        stat("Most swap used", human_bytes(peak_swap),
             f"Memory overflow kept on the disk, which is slower. Bar: compared with your {human_bytes(ram)} of RAM.",
             100 * peak_swap / ram),
        stat("Processor use", f"{avg_cpu:.0f}%" if avg_cpu is not None else "–",
             "Average. Short bursts to 100% are fine.", avg_cpu),
        stat("Slowed by heat", percent(heat), "Share of the time spent slowed down to cool off. 0% is ideal.",
             100 * heat / n, "warn"),
    ] + ([
        stat("Battery capacity", f"{capacity:.0f}%" if capacity is not None else "–",
             "Compared with new. Below the 80% mark, Apple suggests a replacement.", capacity,
             "ok" if (capacity or 0) >= 80 else "warn", 80),
        stat("Charge cycles used", f"{cycles:,} of {APPLE_CYCLES:,}" if cycles is not None else "–",
             "One cycle is one full battery's worth of use.",
             100 * cycles / APPLE_CYCLES if cycles is not None else None),
    ] if battery else []))

    shaded = any(r.get("pressure") in ("warn", "critical") for r in rows)
    charts = "".join([
        _card("Health score", f"now {last.get('score', '–')}",
              _chart(_series(rows, "score"), 0, 100, "", "var(--ok)"),
              "Everything in one number. Look for dips."),
        _card("Memory used", f"now {last.get('mem_percent', 0):.0f}%",
              _chart(_series(rows, "mem_percent"), 0, 100, "%", "var(--info)", _pressure_bands(rows)),
              "High is normal. " + ("Shaded: when it ran short." if shaded else "It never ran short.")),
        _card("Swap used", f"now {human_bytes(last.get('swap_used'))}",
              _chart(_series(rows, "swap_used", GB), 0, None, " GB", "var(--warn)"),
              "A steady climb means too much is open. Restarting clears it."),
        _card("Processor use", f"now {last.get('cpu_percent', 0):.0f}%",
              _chart(_series(rows, "cpu_percent"), 0, 100, "%"),
              "Spikes are fine. Staying high means an app is working hard."),
        _card("Free disk space", f"now {last.get('disk_free_percent', 0):.0f}%",
              _chart(_series(rows, "disk_free_percent"), 0, 100, "%", "var(--info)"),
              "Keep at least 10–15% free."),
    ] + ([
        _card("Battery charge", f"now {last.get('battery_percent') or 0:.0f}%",
              _chart(_series(rows, "battery_percent"), 0, 100, "%", "var(--ok)"),
              "How full it was, not its health."),
        _card("Battery temperature", f"now {last.get('battery_temp_c') or 0:.1f}°C",
              _chart(_series(rows, "battery_temp_c"), 20, 50, "°", "var(--critical)"),
              "Below 35°C is comfortable. Heat ages a battery."),
    ] if battery else []))

    finding_html = "".join(
        f'<div class="f"><span class="pill {f.level}">{f.level}</span><div>{html.escape(f.message)}'
        f'{"<div class=adv>" + html.escape(f.advice) + "</div>" if f.advice else ""}</div></div>'
        for f in findings)

    def table(counter: Counter, label: str) -> str:
        if not counter:
            return '<p class="adv">No data yet.</p>'
        body = "".join(f"<tr><td>{html.escape(n)}</td><td>{c} ({100 * c / len(snaps):.0f}%)</td></tr>"
                       for n, c in counter.most_common(8))
        return f"<table><tr><th>App</th><th>{label}</th></tr>{body}</table>"

    level_class = {"good": "ok", "ok": "info", "attention": "warn"}
    insight_html = "".join(
        f'<div class="card ins"><div class="k">{html.escape(i.title)}</div>'
        f'<div class="hl {level_class[i.level]}-t">{html.escape(i.headline)}</div>'
        f'{"<p class=sl>" + html.escape(i.subline) + "</p>" if i.subline else ""}'
        f'<ul>{"".join(f"<li>{html.escape(d)}</li>" for d in i.details)}</ul>'
        f'<div class="adv">{html.escape(i.confidence)}</div></div>'
        for i in insights or [])
    if any(d.startswith(SITES_LEAD) for i in insights or [] for d in i.details):
        insight_html += REPORT_MARK  # lets `macverdict chrome sites forget` find this report
    insight_section = f'<h2>What macverdict found</h2><div class="grid">{insight_html}</div>' if insight_html else ""
    # Seven charts leave two places free in a row of three; without a battery there are five.
    apps = (f'<div class="card {"wide" if battery else "full"}"><h3>Memory by app</h3>'
            f'<div class="now">typical</div>{_app_bars(rows)}</div>') if rows else ""

    span = f"{len(rows)} samples over the last {days_label(days)}" if rows else "no stored history yet"
    uptime = human_duration(latest_snapshot["timestamp"] - sysinfo["boot_time"])
    generated = datetime.fromtimestamp(time.time()).strftime("%Y-%m-%d %H:%M")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>macverdict report</title>
<style>{CSS}</style></head><body><main>
<h1>Your Mac over the last {_period(days)}</h1>
<p class="sub">{html.escape(sysinfo.get('chip') or '')} · {html.escape(sysinfo.get('model') or '')} · macOS {html.escape(sysinfo.get('macos') or '')}
· {human_bytes(sysinfo['memory_total'])} RAM · up {uptime} · {span}</p>
{_top(rows, previous or [], insights or [], days)}
<h2>Key numbers</h2><div class="tiles">{tiles}</div>
<h2>Charts</h2><div class="grid">{charts}{apps}</div>
<details><summary>Show the details behind this</summary>
{insight_section}
<h2>Which apps use the most</h2>
<p class="sec">How often each app was among the top three. Being here isn't a problem by itself.</p><div class="grid">
<div class="card"><h3>Memory</h3>{table(mem_hogs, f"Checks in the top 3, of {len(snaps)}")}</div>
<div class="card"><h3>Processor</h3>{table(offenders, f"Checks in the top 3, of {len(snaps)}")}</div></div>
<h2>When this report was made</h2><div class="card">{finding_html}</div></details>
<footer>Generated {generated} by macverdict on this Mac. Nothing in it was sent anywhere.</footer>
</main></body></html>"""
