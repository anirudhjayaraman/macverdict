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
