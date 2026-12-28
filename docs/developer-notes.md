# Developer notes

## Battery forecast: capacity figures that disagree

**Symptom.** An M5 MacBook Air with 99 cycles was told its battery was "wearing faster than Apple's
rating" (3.5% per 100 cycles) and would reach 80% around July 2029, while also showing 100% capacity.

**Cause.** `ioreg -rn AppleSmartBattery` exposes several capacity figures. On that Mac:

| Field | Value | vs. `DesignCapacity` (4629 mAh) |
|---|---|---|
| `AppleRawMaxCapacity` | 4477 mAh | 96.7% |
| `NominalChargeCapacity` | 4604 mAh | 99.5% |
| `MaxCapacity` | 100 | already a percentage |

The forecast used only the raw figure. Its 3.3 points of wear passed the 1.5-point `WEAR_NOISE`
threshold; the nominal figure's 0.5 would not have.

**Fix.** `collectors.battery()` now also records `nominal_percent`. In `insights.battery_forecast()`:

- Each figure is the median of the last 3 days.
- If only one figure shows wear, there is no forecast and the insight says the figures disagree.
- Once both show wear, the forecast follows the less worn one.
- "Faster than Apple's rating" needs both figures. Otherwise the range is shown.

**Old history.** Stored samples are not rewritten. When the 3-day window has no `nominal_percent`,
the raw figure is compared with `max_capacity_percent` instead. One new sample is enough to switch
to the nominal figure.

**Still unknown.**

- The raw figure is not only noise: it fell steadily from about 99% at 71 cycles to 96.7% at 99.
  We don't know yet whether the nominal figure will follow.
- `MaxCapacity` was exactly 100 in every sample. It may be a constant on Apple silicon. If so, the
  "below 80%" check in `checks.py`, which prefers it, can never fire there. Needs a worn battery to confirm.

## Scheduled reports

`reports.py` has no scheduler of its own. `macverdict record` calls `run_if_due()` after saving each
sample, so a report arrives with the first sample after its scheduled time.

- **Slots.** `last_slot()` is the latest scheduled time that has passed. A report is due when that is
  newer than `saved_slot` in `reports.json`. Several missed slots make one report.
- **Failures.** Retries wait 15 minutes, doubling up to a day. Errors are caught in `cmd_record`,
  after the sample is stored, so they can't stop recording.
- **No email, on purpose.** SMTP was built and dropped before release because it needs an app
  password. Reports are local only.

## Chrome: what slowdowns have in common

"Chrome was the biggest app" is rarely news, so `chrome.pattern()` compares Chrome in slow samples with the
rest: process count, total memory and largest page. If they look alike, it says so and doesn't blame Chrome.

- **Site patterns are links, not measurements.** Chrome gives other programs no memory figure per tab.
- **Tab count is the confounder.** Many tabs mean more slowdowns and more sites open, so every site would look
  guilty. `_link()` splits samples at the usual tab count and compares within each half.
- **Weak evidence is dropped:** at least 100 samples with sites, 10 slowdowns over 3 days, 20 samples both with
  and without the site, and a ratio of 2 or more. Many sites are tested at once, so chance finds are still possible.
- **Privacy.** Addresses are cut to site names inside the script, before macverdict sees them. Only windows whose
  mode is exactly "normal" are read. Errors are reworded, since AppleScript's could quote an address.
- **Permission.** macOS ties it to the app that asks, so `sites on` asks through the alert app, which also runs
  the background agent. Rebuilding that app changes its signature, so macOS may ask again.

## Long-term history

Up to and including 0.2.1, samples were deleted after 90 days. Now nothing is deleted unless `history --keep-days` sets a limit.
Days older than `DETAIL_DAYS` move to the `daily` table in the same transaction that removes their samples.

## The report: numbers and visuals first

The page leads with a verdict, short answers and a map of slow hours, then key numbers and charts. Written
findings are folded into `<details>`. There is still no JavaScript: hover text is plain `title` attributes.

- **Short answers** come from `Insight.brief`. Every insight needs one, in a few words.
- **"Slow" and "Short of memory" differ on purpose.** Slow counts memory pressure, sudden swap growth, a busy
  processor and heat (`slow_moments()`). Short of memory counts pressure alone.
- **The map** has a square per hour, or per day once the history spans more than five weeks.
- **Memory by app** shows medians while an app was open, and skips apps seen in under a quarter of samples.
