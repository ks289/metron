import { useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import type { ReferenceTarget } from "@/api/explorer";
import { getShape, type ShapeEffort } from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { duration } from "@/format";
import * as styles from "@/Performance.styles";
import {
	distanceName,
	LADDER,
	parseFinish,
	resultTime,
} from "@/performanceFormat";
import { difference, ShapeHistory } from "@/ShapeHistory";
import { useRequest } from "@/useRequest";

function effortLabel(seconds: number[]) {
	return seconds.every((t) => Math.round(t) === Math.round(seconds[0]))
		? `${seconds.length} × ${duration(seconds[0])}`
		: seconds.map(duration).join(" / ");
}
function SetLink({ work }: { work: ShapeEffort | null }) {
	if (!work) return <span className="text-muted">—</span>;
	return (
		<>
			<a className={styles.link} href={`/activities/${work.id}`}>
				{duration(work.pace)}/km · {work.day}
			</a>
			<span className="block text-xs text-muted">
				{work.environment} · {work.corrected ? "Athlete override" : "Garmin"}
			</span>
			<span className="block text-xs">
				{work.hr ? `${Math.round(work.hr)} bpm` : "HR unknown"} · RPE {work.rpe}
			</span>
		</>
	);
}
export function CurrentShape({
	day,
	trials,
}: {
	day: string;
	trials: boolean;
}) {
	const [goal, setGoal] = useState<ReferenceTarget>();
	const [error, setError] = useState(false);
	const [distance, setDistance] = useState(10000);
	const [retry, setRetry] = useState(0);
	const request = useRequest(
		useCallback(
			(signal) => {
				void retry;
				return getShape(day, trials, signal, goal);
			},
			[day, trials, retry, goal],
		),
	);
	if (request.phase === "loading")
		return <p role="status">Comparing training evidence…</p>;
	if (request.phase === "failed")
		return (
			<p role="alert">
				Couldn’t load training evidence.{" "}
				<button
					type="button"
					className={styles.link}
					onClick={() => setRetry(retry + 1)}
				>
					Retry
				</button>
			</p>
		);
	const active =
		request.data.rows.find((r) => r.distance_m === distance) ??
		request.data.rows[0];
	return (
		<div className="space-y-3">
			<h3 className="font-semibold">
				Current shape{" "}
				<CalculationInfo name="Current shape">
					The nearest representative maximal result supplies the Riegel
					reference (distance ratio raised to {request.data.exponent}). Work
					pace uses total rep time divided by work kilometres. We match rep
					count, duration within 15%, moving recovery within 25%, HR within 5
					bpm and RPE within one point. Both surfaces count equally. We use mean
					rep duration to select the row. Missing HR prevents a match.{" "}
					{request.data.version}
				</CalculationInfo>
			</h3>
			<p className={styles.secondary}>
				Dated references and observed work through {day}. Race predictions await
				validation. Each row uses the latest relevant repeat session at RPE 5 or
				above. A session can support several distances. Differences describe
				work pace only.
			</p>
			<form
				className="flex flex-wrap items-end gap-2"
				onSubmit={(e) => {
					e.preventDefault();
					const form = new FormData(e.currentTarget);
					const finish = parseFinish(String(form.get("finish")));
					setError(!finish);
					if (finish)
						setGoal({
							distance_mm: Number(form.get("distance")) * 1000,
							finish_ms: finish,
						});
				}}
			>
				<label className={styles.input}>
					Goal distance
					<select
						name="distance"
						className={field}
						defaultValue={goal ? goal.distance_mm / 1000 : 42195}
					>
						{LADDER.map((d) => (
							<option key={d} value={d}>
								{distanceName(d)}
							</option>
						))}
					</select>
				</label>
				<label className={styles.input}>
					Goal time
					<input
						className={field}
						name="finish"
						placeholder="3:00:00"
						defaultValue={goal ? resultTime(goal.finish_ms) : ""}
					/>
				</label>
				<button type="submit" className={action}>
					Compare goal
				</button>
				{goal && (
					<button
						type="button"
						className={styles.link}
						onClick={() => {
							setGoal(undefined);
							setError(false);
						}}
					>
						Clear goal
					</button>
				)}
				<CalculationInfo name="Reference vs goal">
					This temporary goal uses the same Riegel conversion down to shorter
					distances. Compare the reference pace with goal pace in seconds/km.
					Adjacent gaps subtract the pace at the next shorter distance. A
					positive gap difference means a wider reference gap. No prediction or
					goal is saved.
				</CalculationInfo>
			</form>
			{error && <p role="alert">Enter a valid goal time in m:ss or h:mm:ss.</p>}
			<div className={styles.tableFrame}>
				<table aria-label="Current shape" className={styles.table}>
					<thead className="bg-panel">
						<tr>
							<th>Distance</th>
							<th>Race reference</th>
							{goal && (
								<>
									<th>Goal equivalent</th>
									<th>Reference vs goal / km</th>
									<th>Adjacent gaps · s/km</th>
								</>
							)}
							<th>Latest set</th>
							<th>Work pace</th>
							<th>Earlier match</th>
							<th>Change / km</th>
						</tr>
					</thead>
					<tbody>
						{request.data.rows.map((r) => (
							<tr key={r.distance_m} className={active === r ? "bg-panel" : ""}>
								<th scope="row">
									<button
										type="button"
										aria-pressed={active === r}
										className={styles.link}
										onClick={() => setDistance(r.distance_m)}
									>
										{distanceName(r.distance_m)}
									</button>
									{r.rep_band_s && (
										<span className="block text-xs font-normal text-muted">
											{r.rep_band_s.map(duration).join("–")} reps
										</span>
									)}
								</th>
								<td>
									{r.anchor && r.reference_s !== null ? (
										<>
											<strong>{duration(r.reference_s)}</strong> ·{" "}
											{duration((1000 * r.reference_s) / r.distance_m)}/km
											<span className="block text-xs text-muted">
												{distanceName(r.anchor.distance_mm / 1000)} ·{" "}
												{r.anchor.event_day}
											</span>
										</>
									) : (
										"No maximal result"
									)}
								</td>
								{goal && (
									<>
										<td>
											{r.goal.target_s !== null && r.goal.target_pace !== null
												? `${duration(r.goal.target_s)} · ${duration(r.goal.target_pace)}/km`
												: "—"}
										</td>
										<td>{difference(r.goal.deficit)}</td>
										<td>
											{r.goal.target_gap === null ? (
												"—"
											) : (
												<>
													Ref {r.goal.reference_gap?.toFixed(1) ?? "—"} · Goal{" "}
													{r.goal.target_gap.toFixed(1)}
													<span className="block text-xs">
														Difference{" "}
														{r.goal.gap_difference?.toFixed(1) ?? "—"}
													</span>
												</>
											)}
										</td>
									</>
								)}
								<td>
									{r.latest ? (
										<>
											{effortLabel(r.latest.seconds)}
											<span className="block text-xs text-muted">
												Rest · {effortLabel(r.latest.recovery)}
											</span>
										</>
									) : r.distance_m === 42195 ? (
										"Needs sustained work"
									) : (
										"No eligible set"
									)}
								</td>
								<td>
									<SetLink work={r.latest} />
								</td>
								<td>
									{r.previous ? (
										<>
											<SetLink work={r.previous} />
											<span className="block text-xs text-muted">
												{effortLabel(r.previous.seconds)} · Rest{" "}
												{effortLabel(r.previous.recovery)}
											</span>
										</>
									) : r.latest ? (
										"No close match"
									) : (
										"—"
									)}
								</td>
								<td
									className={
										r.change === null
											? "text-muted"
											: r.change < 0
												? "bg-teal-50 font-medium text-teal-800"
												: "bg-panel"
									}
								>
									{difference(r.change)}
								</td>
							</tr>
						))}
					</tbody>
				</table>
			</div>
			<p className={styles.secondary}>
				Select a distance for history. Latest corrections applied
				retrospectively. Treadmill calibration, incline and outdoor conditions
				may differ. Open a pace to review its recording.
			</p>
			{active && <ShapeHistory row={active} />}
		</div>
	);
}
