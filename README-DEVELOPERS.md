# macverdict for developers

The technical companion to the [user README](README.md). Design decisions and open questions are in
[docs/developer-notes.md](docs/developer-notes.md).

One dependency (`psutil`), no sudo, no network access. Python 3.9+, macOS 12+.

## Install without Homebrew

```bash
uv tool install macverdict         # or: pipx install macverdict
macverdict setup
```

For the latest code instead, use `uv tool install git+https://github.com/anirudhjayaraman/macverdict`.

Homebrew also installs zsh completion; if Tab does nothing, add
`autoload -Uz compinit && compinit` to `~/.zshrc`.

## Development

```bash
uv venv && uv pip install -e ".[dev]"
.venv/bin/pytest
```

`uv run macverdict` runs the code in this folder. It shares the installed version's data folder unless you
set `MACVERDICT_HOME`. Be careful with `uv run macverdict setup`: it points the background agent at this copy.

## All commands

```bash
macverdict check --json            # machine-readable snapshot
macverdict insights --json
macverdict report --days 30 --out report.html --no-open
macverdict reports on --every day --at "18:30"    # or: --every month --at "1 09:00"
macverdict reports status | now | off
macverdict chrome --days 30
macverdict chrome sites on | off | status | forget
macverdict history --days 30 | --monthly | --keep-days N    # 0 keeps everything
macverdict export history.csv      # full-detail samples only
macverdict setup --every 5         # minutes between samples
macverdict schedule status         # the launchd agent
macverdict notifier install        # rebuild the alert app
```

## What it checks

| Area | Signals | Why it matters |
|---|---|---|
| CPU | usage, 5-min load vs. core count, runaway processes | sustained load means work is queuing |
| Memory | **macOS memory pressure** (the real signal, not "% used"), swap, biggest apps | the #1 cause of slowdowns on 8–16 GB Macs |
| Disk | free space on the Data volume | macOS needs room for swap and updates |
| Battery | maximum capacity, cycle count, temperature | <80% capacity = service territory; heat = throttling |
| Thermal | macOS's own thermal state, plus CPU speed limit | fanless Airs slow themselves down when hot |
| Uptime | days since restart | long uptimes accumulate swap and leaks |

Each finding comes with plain-English advice, and everything rolls up into a 0–100 health score.

## How it works

- `psutil` for CPU, memory, swap, disk, network and processes
- `sysctl kern.memorystatus_vm_pressure_level` for macOS memory pressure
- `ioreg -rn AppleSmartBattery` for battery capacity, cycles and temperature
- `NSProcessInfo.thermalState` (read via ctypes, no PyObjC) and `pmset -g therm` for throttling
- a per-user `launchd` agent for scheduling
- a tiny Swift app (built locally) for clickable notifications, with `osascript` as a fallback
- Chrome's process arguments, checked for their type only, and AppleScript for site patterns (opt-in)

| Module | Job |
|---|---|
| `collectors.py` | Take one snapshot |
| `checks.py` | Turn a snapshot into findings and a score |
| `storage.py`, `longterm.py` | SQLite history; condense days older than a year |
| `insights.py`, `chrome.py` | Answers from history |
| `report.py`, `reports.py` | The HTML report; making it on a schedule |
| `scheduler.py`, `notifier/` | The launchd agent; the Swift alert app |

## Data

`~/Library/Application Support/macverdict/`, or `MACVERDICT_HOME`:

| File | Holds |
|---|---|
| `history.db` | `samples` (one row per check, about 4 KB) and `daily` (one row per day older than a year) |
| `reports/`, `report.html` | The last 12 scheduled reports; the latest from `macverdict report` |
| `reports.json`, `chrome.json`, `history.json` | Settings |
| `agent.log`, `agent.err.log` | Background agent output |

## Notifications

The background agent only alerts you when something is critical (or about a scheduled report, if you
turn those on), and clicking an alert opens your macverdict report. `macverdict setup` builds the small alert app that makes this work.

It's built from source on your machine (`src/macverdict/notifier/MacverdictNotifier.swift`, about
100 lines) and signed locally, so there's no downloaded binary and no Apple account involved.
It has no Dock icon and only runs for a few seconds when posting an alert or handling a click.

Without it, macverdict falls back to macOS's built-in `osascript`. Those alerts show as coming
from **Script Editor**, and clicking one opens Script Editor. If no banner appears at all, check
System Settings → Notifications (macverdict or Script Editor) and that no Focus mode is on.

## Use it from Python

```python
from macverdict import collect, evaluate, health_score, insights, storage

snap = collect()
findings = evaluate(snap)
print(health_score(findings), [f.message for f in findings if f.level != "ok"])

rows = storage.load(storage.connect(), days=30, full=True)
for i in insights.build(rows, snap["system"]["memory_total"], insights.hardware_model()):
    print(i.title, "→", i.headline)
```

## How it compares

| | Live stats | Keeps history | Tells you *why* & what to do | Price |
|---|---|---|---|---|
| Activity Monitor (built in) | ✅ | ❌ | ❌ | Free |
| [Stats](https://github.com/exelban/stats) | ✅ menu bar | ❌ | ❌ | Free |
| [iStat Menus](https://bjango.com/mac/istatmenus/) | ✅ very detailed | Some | Rule-based alerts | Paid |
| [macmon](https://github.com/vladkens/macmon) / [mactop](https://github.com/anemll/mactop) | ✅ power & GPU | ❌ | ❌ | Free |
| [Glances](https://github.com/nicolargo/glances) | ✅ any OS | Short buffer / export | ❌ | Free |
| [Mole](https://github.com/tw93/mole) `mo status` | ✅ | ❌ | Live health score | Free |
| [coconutBattery](https://www.coconut-flavour.com/coconutbattery/) | Battery only | ✅ battery | ❌ | Free / paid |
| **macverdict** | Snapshot (`macverdict`) | ✅ everything | ✅ **blame, RAM verdict, battery forecast, throttling** | **Free** |

**Use macverdict alongside a live monitor, not instead of one.** If you want to watch GPU power or fan
speed in real time, Stats and macmon are excellent. macverdict answers the questions those tools can't:
what happened over the last few weeks, and what you should change.

## License

MIT
