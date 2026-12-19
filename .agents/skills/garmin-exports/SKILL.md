---
name: garmin-exports
description: Help collect Garmin Connect running activity exports for Metron, review local sample coverage and compare FIT decoding against Garmin summaries. Use for sample requests, offline export intake and M-002 source audits.
---

# Garmin running activity exports

Match the requested stage. For collection guidance alone, give the shortest
useful export list and location. For a coverage check, inspect only the
athlete-designated samples. Perform parser comparison when requested.
This workflow needs no account access, live sync or database writes.

## Collect

Use the athlete's chosen folder or an inbox under METRON_DATA_DIR (default
~/metron-data/inbox/garmin). Keep originals outside the checkout and separate
from the future immutable archive. If the configured root is inside Git, suggest
an external folder. Use one subfolder per scenario to label files without renaming.

On [Garmin Connect](https://connect.garmin.com/) in a desktop browser, open
Activities → All Activities → the activity → settings gear → Export File
(or Export Original). Keep the download unchanged, including a ZIP wrapper.
The device original is usually FIT. If another format arrives, record it.
See [Garmin export help](https://support.garmin.com/en-US/?faq=W1TvTPW8JZ6LfJSfK512Q8).
A splits CSV can supplement the original for lap comparisons.

Start with available examples. One original suffices to start. Prioritise
an easy outdoor run, structured intervals and a treadmill run with calibration
or correction if available. For one sample ask for displayed distance and units,
time with its exact label and lap count if shown. An optional local note can
record interval structure, pauses or corrections. Never request a password,
token, public share link, route screenshot or full account dump for this task.

For broader coverage, seek a race, long run, missing HR or GPS, pauses and
a split workout. Keep each warm-up, main and cool-down file separate. One
recording may cover multiple scenarios. For identity questions compare repeat
exports or existing before/after revisions in separate folders. Never ask the
athlete to edit a real activity just to manufacture a test case.

## Review locally

- Read [Q-01 and Q-03](../../../docs/open-questions.md) and the
  [ingestion model](../../../docs/data-model.md). Report available, missing
  and uncertain coverage. Folder labels express athlete intent only.
- Preserve original bytes. Inspect ZIP entries without bulk extraction. Skip
  unsafe, encrypted or excessive entries and report the limitation. Keep
  unrelated account data, GPS coordinates, identifiers and private paths out
  of logs, external requests, chat output and tracked reports. Use scenario
  labels and aggregate checks. Use synthetic examples in CI.
- For FIT analysis use the locked spike group from the repo root
  (`uv sync --locked --group spike`). Compare garmin-fit-sdk and fitdecode
  on the same bytes, using [the synthetic probe](../../../tests/integration/test_toolchain.py)
  as a starting point. Check record, lap and session counts, timer vs moving
  vs elapsed time, distances, units, offsets, missing streams, pauses, device
  laps vs workout steps and correction evidence. Reconcile displayed values
  at their shown precision. Distinguish a missing field from a parser error.
- Keep content equality, recording identity and provider revision separate.
  Do not infer a Connect ID from a filename or merge recordings by time.
  Record unresolved differences without choosing a parser prematurely.
- Return a concise coverage matrix, discrepancies and the smallest useful
  follow-up request. For agreed deliverables record de-identified evidence
  under docs/work-items/. Stop before persistence or account integration.
