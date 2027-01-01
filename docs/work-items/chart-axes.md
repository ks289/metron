# Chart labels and tick marks

**Complete.** The athlete accepted the chart styling. The athlete accepted M-018 and requested an app-wide correction after finding the flat 1500 m reference difficult to read.

[ChartAxes](../../frontend/src/ChartAxes.tsx) supplies HTML labels and tick marks around existing plots. Using each plot's coordinate function keeps the labels aligned with inset points. Text stays at normal size as the SVG scales. The middle horizontal label hides on narrow charts. A constant series gets one exact value. UTC calendar ticks avoid a local timezone shifting a race date. Maintaining separate scales per screen would duplicate the handling of flat series and rounding. Adding a plotting dependency would replace existing pointer, keyboard and drill-down behaviour for a presentation change.

The shared scales cover reference history, PB progression, activity and session signals, calendar and rolling trends, and workout and long-run timelines. After athlete review, [split bars](../../frontend/src/RunningSplits.tsx) share the pace cell and compact intensity bars rely on the adjacent percentage tables. Separate axes repeated these values and enlarged headers. The [splits test](../../frontend/src/Explorer.test.tsx) checks the four column headings. Doughnuts retain their category legends and amounts. No athlete records, calculation methods or migrations changed.

[Component checks](../../frontend/src/ChartAxes.test.tsx) cover the reported flat reference, single dates, year boundaries, short windows and hour formatting. Frontend lint, type checking, production build and 91 tests passed. Frontend coverage was 84.29% lines, 70.73% branches and 77.52% functions. Verified the live 1500 m view at the December cutoff with a 5:08 tick and dated markers. Other screens and narrow layouts still need visual review. No mutation run for this presentation change.

The shared [axis styling](../../frontend/src/ChartAxes.styles.ts) uses Metron's border colour for baselines and gridlines, short muted ticks, and small medium-weight axis titles. This keeps the frame quiet while making the quantities and units easy to find.

## Athlete testing guide

A. Performance → Speed Ladder → Current shape → 1500 m. With 31 December 2026 selected, the horizontal line should meet 5:08. Blank dates precede the first reference. Check that the thin axis lines match the card borders and the labels remain readable.

B. Performance → Race history. Inspect a finish in PB progression. The race date and finish time should match the selected dot.

C. Activities → a treadmill workout. Check elapsed time under the workout and signals, bpm or min/km beside each trace, and four split headings with bars beside the pace values on desktop, without an axis. Use the arrow keys to check a sample.

D. Training → Trends. Switch between calendar and rolling views. Check dates and units, then open a calendar bar to confirm its range.

E. Training → Intensity and Long runs. Check the percentages in the table under each axis-free distribution and elapsed time on recording segments. Narrow the window and check that labels remain legible. All checks are read-only.
