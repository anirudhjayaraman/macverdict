# macverdict

**Find out why your Mac was slow this week, and what to do about it.**

macverdict quietly checks your Mac for about a second every 15 minutes. After a few days, it can tell you:

- **What's slowing it down**, and whether it's too many Chrome tabs or one heavy page
- **Whether you need more memory (RAM)**, based on how you really use your Mac
- **How your battery is ageing**, and roughly when it will need replacing
- **Whether your Mac is overheating**

It's free, works on any Mac with macOS 12 or later, and nothing it records leaves your Mac.

![A macverdict report: short answers, a map of when the Mac was slow, and key numbers](https://raw.githubusercontent.com/anirudhjayaraman/macverdict/main/docs/insights.png)

This is a real week on a MacBook Air. **[See the full report](https://anirudhjayaraman.github.io/macverdict/sample-report.html)**.

![Charts for the week, and memory by app](https://raw.githubusercontent.com/anirudhjayaraman/macverdict/main/docs/trends.png)

## Install

You need [Homebrew](https://brew.sh). Open the Terminal app, then paste these one at a time:

```bash
brew install anirudhjayaraman/tap/macverdict
```

```bash
macverdict setup
```

Click **Allow** if macOS asks about notifications. That's it: macverdict now runs by itself, including
after a restart.

## What to run

Start with these three:

| Type this | To find out |
|---|---|
| `macverdict` | How your Mac is doing right now |
| `macverdict insights` | Why it's been slow and what to do (best after a few days) |
| `macverdict report` | The same at a glance, as a page with key numbers and charts |

And when you want more:

| Type this | What it does |
|---|---|
| `macverdict reports on` | Saves a report every Monday at 9:00 and tells you when it's ready |
| `macverdict chrome` | Shows what Chrome is doing when your Mac slows down |
| `macverdict chrome sites on` | Also learns which websites are open when it's slow. Off unless you turn it on |
| `macverdict history --monthly` | Shows how your Mac has changed, month by month |
| `macverdict uninstall` | Stops macverdict. Then run `brew uninstall macverdict` to remove it |

Add `--help` to any command to see its options, such as `macverdict reports on --help`.

### Finding out which websites are open when it's slow

Open Chrome, then run `macverdict chrome sites on` and type `yes`. macOS asks whether macverdict may
control Google Chrome: click **Allow**. You only do this once, though macOS may ask again after an update.

Results take a few weeks, because macverdict needs enough slow and normal moments to compare. It can tell you
which sites tend to be open when your Mac is slow, but not exactly how much memory each one uses.

- `macverdict chrome sites status` shows how far along it is
- `macverdict chrome sites off` stops it and keeps what it has learned
- `macverdict chrome sites forget` stops it and deletes every website name, including saved reports that show them

## What the numbers mean

| You'll see | What it means | What's good |
|---|---|---|
| Health score | Everything rolled into one number | 85 or more |
| Memory strain (or pressure) | How often macOS was running short of memory. The main reason Macs feel slow | Near 0% |
| Swap | Memory parked on the disk because RAM was full | A little is normal; many GB often is not |
| Processor (CPU) use | How busy the chip is | Short spikes are fine; always high is not |
| Slowed by heat | How often your Mac slowed itself down to cool off | 0% |
| Battery capacity | How much charge the battery holds compared with new | Above 80% |
| Charge cycles | How much the battery has been used, out of about 1,000. **Not** a health percentage | Lower means less used |

High "memory used" is normal on a Mac. Memory strain is the number to watch.

## Your data

- **Where it is:** in `~/Library/Application Support/macverdict/` on your Mac. To open it, choose
  Go > Go to Folder in Finder and paste that. The history is one file, `history.db`, and scheduled
  reports are in the `reports` folder.
- **How big it gets:** about 35 MB a year on a Mac used a few hours a day, and about 140 MB if it's awake
  around the clock. It then levels off, because days older than a year are condensed into tiny summaries.
- **How long it's kept:** for good, so you can see long-term changes. To set a limit, run
  `macverdict history --keep-days 365`, with any number of days.
- **What's in it:** performance numbers and the names of your busiest apps. Website names are recorded only if
  you turn on `macverdict chrome sites on`. It never keeps full addresses, page titles or anything
  from Incognito windows. `macverdict chrome sites forget` deletes the names.
- **Uninstalling** keeps your history. Delete the folder above to remove it too.

## Questions

**Will it slow my Mac down?** No. Each check takes about a second, at low priority.

**Why does macOS say "unidentified developer"?** Part of macverdict is built on your own Mac instead of being
signed with a paid Apple account. That's normal for free tools like this.

**I don't see any alerts.** Run `macverdict notify-test`, then check System Settings > Notifications > macverdict.
macverdict only alerts you when something is critical or a scheduled report is ready. Clickable
alerts need Apple's Command Line Tools: run `xcode-select --install`, then `macverdict setup` again.

**I used it when it was called macpulse.** Run `macverdict setup` once to bring your history across.

---

Technical details, other ways to install, and how to contribute: [README for developers](https://github.com/anirudhjayaraman/macverdict/blob/main/README-DEVELOPERS.md).
MIT licence.
