# Kaizen feature coverage

Scope audit of the [2.0 release notes and listing](https://apps.apple.com/gb/app/kaizen-run-training-for-pbs/id1638679224),
[product walkthrough](https://runkaizen.com/how-it-works) and
[pre-race comparison examples](https://runkaizen.com/). These are public
product descriptions. They do not establish model parity or accuracy for Metron.

| Athlete workflow | Metron requirements | Delivery |
|---|---|---|
| Start from prior training and refresh after each run | DATA-01–04, PERF-10 | M-004, M-018 |
| Review and score races, preserve history and compare a previous forecast with the finish | DATA-07, PERF-02, PERF-07, PERF-09–10 | M-017–018 |
| Track current race shape across distances and through a block | PERF-04–06, PERF-09–10 | M-018, M-020 |
| Inspect splits and running time excluding walk and standing rests | DATA-04, TRN-07, TRN-16 | M-005, M-013, M-018a |
| Set a race goal or choose ambition without a race, track distance and load over weeks | TRN-01, TRN-13–15, PLAN-11 | M-012, [M-026](work-items/M-026.md), M-028a |
| See achieved, scheduled and open work on the weekly ring, including distance equivalents | TRN-03, TRN-14–15, PLAN-10 | M-011, M-028a |
| Plan around tune-ups and a primary race, revisit earlier blocks | PLAN-01–03, PLAN-08–09 | M-026–029 |
| Choose a training structure, browse workouts or build a custom week | PLAN-03, PLAN-09 | M-027 |
| Move or swap sessions, preserve fixed runs, refresh suggestions around them | PLAN-06, PLAN-10 | M-027, M-032 |

Keep Garmin as the only initial connected source. Strava, COROS and Apple
Health connections would require a separate product decision. Preserve local
history and explicit plan approval. Keep the requested three load inputs as
a modelling hypothesis. Test a seven-day pre-race snapshot against the latest
estimate as a proposed comparison, keeping forecasts immutable once captured.
