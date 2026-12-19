# M-002 — Preliminary local sample review

**Complete.** Can both candidate decoders read the supplied originals? Each of the three
ZIPs contained one FIT file. Verified byte equality after exclusive copy to
the private inbox. Read the members in memory without extracting files.
No archive manifest, application import or network access was involved.

The Garmin FIT SDK reported no decoding errors. fitdecode passed strict CRC
checks. Both agreed on session, lap, workout step, event and record counts,
session distance, timer and elapsed durations, average HR and sport fields.
Across all 3,907 paired records, timestamps, HR, distance, cadence, power and
enhanced speed matched in order. This comparison treats absent and null
fields alike. It does not establish correctness against Connect.

| Scenario | Records | Laps | Findings |
|---|---:|---:|---|
| Easy | 2,145 | 1 | Multiple timer stops. A generic interval lap label alone cannot establish workout intent. |
| Intervals | 516 | 12 | Six 20-second efforts, five 40-second recoveries and a final active lap with no workout step index. |
| Treadmill | 1,246 | 6 | Treadmill subtype, no record latitude, final cumulative distance matches the session. |

All files distinguish elapsed and timer time. None supplies a session moving
time value. Preserve missingness. The records include HR throughout, with
some gaps in power and running dynamics. A missing-HR scenario remains open.

## Athlete confirmation and mapping implications

- **Easy run.** The athlete confirmed that distance, timer time and average HR
  match the Garmin Connect display at its shown precision. This check covers
  one summary only. It does not establish a general rounding rule.
- **Strides.** The athlete confirmed six 20-second strides with 40-second
  recoveries between efforts. The last lap was a jog home. Count the six
  efforts in repetition analysis and retain the jog in recording totals.
  Preserve the source active label alongside the athlete's explanation.
  An absent step index alone cannot identify a jog home in another activity.
- **Treadmill.** The athlete confirmed calibration to the treadmill. Agreement
  between final cumulative distance and session distance is internal consistency.
  The original watch estimate, exact console reading and effect on intermediate
  samples remain unverified. Do not rescale the stream based on this report.
- **Equipment.** The athlete reported an external arm HR monitor. Store this
  context separately from evidence of which sensor supplied each sample.

These three examples support initial mapping tests. See [M-002.2](M-002.2.md) and [M-002.3](M-002.3.md) for later source and decoder decisions.
