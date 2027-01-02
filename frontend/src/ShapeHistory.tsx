import type { ShapeRow } from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { ChartAxes, dateTicks, valueAxis, valueTicks } from "@/ChartAxes";
import { duration } from "@/format";
import * as styles from "@/Performance.styles";
import { distanceName, resultTime } from "@/performanceFormat";

export function difference(seconds: number | null) {
	return seconds === null
		? "—"
		: Math.abs(seconds) < 0.05
			? "Level"
			: `${Math.abs(seconds).toFixed(1)} s ${seconds < 0 ? "faster" : "slower"}`;
}
function Timeline({ history }: { history: ShapeRow["history"] }) {
	const times = history
		.flatMap((p) => [p.reference_s, p.race_s])
		.filter((n): n is number => n !== null);
	if (!times.length) return <p>No timed reference or finish yet.</p>;
	const first = Date.parse(history[0].day);
	const span = Date.parse(history[history.length - 1].day) - first;
	const axis = valueAxis(Math.min(...times), Math.max(...times), {
		timeUnit: 1,
	});
	const { min, max } = axis;
	const y = (t: number) =>
		max === min ? 55 : 15 + (80 * (t - min)) / (max - min);
	const x = (day: string) =>
		span ? 10 + (580 * (Date.parse(day) - first)) / span : 300;
	let path = "";
	for (const p of history)
		if (p.reference_s !== null)
			path += path
				? `H${x(p.day)} V${y(p.reference_s)}`
				: `M${x(p.day)} ${y(p.reference_s)}`;
	return (
		<div className="rounded-lg bg-panel p-3 text-xs text-muted">
			<p>Reference line · actual finish dots</p>
			<ChartAxes
				xLabel="Evidence date"
				xTicks={dateTicks(first, span, 100 / 60)}
				yLabel="Finish time (min:sec or h:mm:ss) · Faster ↑"
				yTicks={valueTicks(axis, (t) => (100 * y(t)) / 110, duration)}
			>
				<svg
					className="block min-h-32 w-full text-accent"
					preserveAspectRatio="none"
					viewBox="0 0 600 110"
					aria-hidden="true"
				>
					<path
						d={path}
						fill="none"
						stroke="currentColor"
						strokeWidth="2.5"
						strokeLinecap="round"
					/>
					{history.map((p) => (
						<g key={p.day}>
							{p.reference_s !== null && (
								<circle
									cx={x(p.day)}
									cy={y(p.reference_s)}
									r={2}
									fill="currentColor"
								>
									<title>
										{p.day} · {duration(p.reference_s)}
									</title>
								</circle>
							)}
							{p.race_s !== null && (
								<circle
									cx={x(p.day)}
									cy={y(p.race_s)}
									r={5}
									className="fill-teal-600 stroke-white"
									strokeWidth={2}
								>
									<title>
										{p.day} · Finish {duration(p.race_s)}
									</title>
								</circle>
							)}
						</g>
					))}
				</svg>
			</ChartAxes>
			{history[0].reference_s === null && (
				<p>Blank periods have no eligible reference.</p>
			)}
		</div>
	);
}
export function ShapeHistory({ row: r }: { row: ShapeRow }) {
	return (
		<section className={`${styles.panel} space-y-3`}>
			<h3 className="font-semibold">
				{distanceName(r.distance_m)} evidence{" "}
				<CalculationInfo name="Reference history">
					Each Sunday, race date and selected date uses the nearest eligible
					result available by event date with today’s reviews. A step indicates
					a change of source. Four weeks compares the selected reference with
					exactly 28 days earlier. Missing anchors leave gaps. Workouts never
					shift this line.
				</CalculationInfo>
			</h3>
			<div className="grid gap-3 text-sm sm:grid-cols-3">
				<p>
					Personal best
					<strong className="block">
						{r.best ? resultTime(r.best.finish_ms) : "No timed finish"}
					</strong>
					{r.best?.event_day}
				</p>
				<p>
					Reference · four weeks
					<strong className="block">
						{r.four_week_delta_s === null
							? "No comparison"
							: difference(r.four_week_delta_s)}
					</strong>
					{r.anchor_age_days !== null
						? `Source is ${r.anchor_age_days} days old at cutoff`
						: "No reviewed anchor"}
				</p>
				<p>
					Training · last 28 days
					<strong className="block">
						{r.recent_sets} eligible {r.recent_sets === 1 ? "set" : "sets"}
					</strong>
					{r.latest
						? r.latest.hr === null
							? "Missing HR limits matching"
							: `${r.matches.length} earlier matches across history`
						: "No comparable training"}
				</p>
			</div>
			{r.anchor && (
				<p className={styles.secondary}>
					Reference from {r.anchor.event_name} · {r.anchor.event_day} · revision{" "}
					{r.anchor.revision} ·{" "}
					{r.anchor.distance_mm === r.distance_m * 1000
						? "Same distance"
						: "Converted distance"}
					.{" "}
					{r.anchor.activity_id && (
						<a
							className={styles.link}
							href={`/activities/${r.anchor.activity_id}`}
						>
							Open source
						</a>
					)}
				</p>
			)}
			{r.four_week_delta_s !== null && r.four_week_delta_s !== 0 && (
				<p className={styles.secondary}>
					The reference changed because a different race became the source. This
					change alone cannot establish a gain or loss in fitness.
				</p>
			)}
			<Timeline history={r.history} />
			<details>
				<summary className="cursor-pointer text-sm font-medium">
					Reference history and weekly evidence
				</summary>
				<div className="max-h-72 overflow-auto">
					<table className={styles.table}>
						<thead>
							<tr>
								<th>Date</th>
								<th>Reference</th>
								<th>Finish</th>
								<th>Sets · last 7 days</th>
							</tr>
						</thead>
						<tbody>
							{[...r.history].reverse().map((p) => (
								<tr key={p.day}>
									<th scope="row">{p.day}</th>
									<td>{duration(p.reference_s)}</td>
									<td>{p.race_s === null ? "—" : duration(p.race_s)}</td>
									<td>{p.sets}</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			</details>
			{r.matches.length > 0 && (
				<details>
					<summary className="cursor-pointer text-sm font-medium">
						All earlier matches
					</summary>
					{r.matches.map((e) => (
						<a
							key={e.id}
							className={`block py-1 text-sm ${styles.link}`}
							href={`/activities/${e.id}`}
						>
							{e.day} · {duration(e.pace)}/km · {e.environment} · RPE {e.rpe}
							{e.corrected ? " · Athlete override" : ""}
						</a>
					))}
				</details>
			)}
		</section>
	);
}
