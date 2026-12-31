# Race terminology

**Implementation review.** The M-019 vocabulary review found that Current shape and Reference comparison used different names for an athlete-entered race goal. The [shared terminology](../analytics-methodology.md#pace-terminology) reserves workout targets for prescribed steps.

[Reference comparison](../../frontend/src/PerformanceComparison.tsx) now uses Goal distance, Goal time and Goal equivalent throughout the form, validation and results. Renaming API fields would add compatibility risk without changing what athletes see. The two forms keep independent inputs and existing units. M-019 pace bands remain in design review.

[Performance tests](../../frontend/src/Performance.test.tsx) check the renamed controls, goal column, absent goal and existing request payload. Frontend lint, type check, build and 91 tests passed. Overall coverage was 84.32% lines, 70.73% branches and 77.63% functions. No mutation or browser check for this wording change.

## Athlete testing guide

A. Performance → Reference comparison. Choose a marathon goal and enter 3:00:00. Calculate and check the Goal equivalent and Goal pace headings.

B. Choose None for Goal distance, clear Goal time and recalculate with a reference anchor. Goal columns disappear. Under Speed Ladder → Current shape, confirm the same field names. Neither comparison saves a goal.
