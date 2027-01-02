import { useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import {
	discoverRaces,
	dismissRace,
	getLadder,
	type PerformanceResult,
	type RaceCandidate,
	type RaceRung,
} from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { ChartAxes, dateTicks, valueAxis, valueTicks } from "@/ChartAxes";
import { CurrentShape } from "@/CurrentShape";
import { localDate } from "@/format";
import * as styles from "@/Performance.styles";
import {
	clockDuration,
	distanceName,
	resultLabel,
	resultTime,
	timingLabel,
} from "@/performanceFormat";
import { RaceMatrix } from "@/RaceMatrix";
import { TrainingByPace } from "@/TrainingByPace";
import { useRequest } from "@/useRequest";

type Review = (r: PerformanceResult) => void;
const gap = (v: number | null) =>
	v === null ? "—" : (v > 0 ? "+" : "") + v.toFixed(2);
function Mark({ result }: { result: PerformanceResult }) {
	const pace = Math.round((result.finish_ms / result.distance_mm) * 1000);
	return (
		<>
			<strong>{resultTime(result.finish_ms)}</strong> · {Math.floor(pace / 60)}:
			{String(pace % 60).padStart(2, "0")}/km
			<p className={styles.secondary}>
				{result.event_day} · {timingLabel(result.timing)}
			</p>
		</>
	);
}

function Progression({
	row,
	onReview,
	known,
}: {
	row: RaceRung;
	onReview: Review;
	known: boolean;
}) {
	const [selected, setSelected] = useState<string>();
	const points = row.history;
	const active =
		points.find((p) => p.result.result_id === selected) ?? points.at(-1);
	if (!active)
		return (
			<p className={styles.secondary}>No eligible finishes at this distance.</p>
		);
	const days = points.map((p) => Date.parse(p.result.event_day));
	const times = points.map((p) => p.result.finish_ms);
	const axis = valueAxis(Math.min(...times), Math.max(...times), {
		timeUnit: 1000,
	});
	const { min: fastest, max: slowest } = axis;
	const span = days[days.length - 1] - days[0];
	const y = (time: number) =>
		fastest === slowest
			? 50
			: 12 + (76 * (time - fastest)) / (slowest - fastest);
	const positions = points.map((p, i) => ({
		...p,
		x: span ? 5 + (90 * (days[i] - days[0])) / span : 50,
		y: y(times[i]),
	}));
	const steps = positions
		.filter((p) => p.personal_best)
		.map((p, i) => (i ? `H${p.x} V${p.y}` : `M${p.x} ${p.y}`))
		.join(" ");
	const r = active.result;
	return (
		<div className="space-y-3">
			<h3 className="font-semibold">
				{distanceName(row.distance_m)} progression{" "}
				<CalculationInfo name="PB progression">
					Dots show eligible finishes by event date. Faster times appear higher.
					The step line changes only on a faster daily best. Equal finishes keep
					the earliest PB date.
				</CalculationInfo>
			</h3>
			<div className="rounded-lg bg-panel p-3">
				<div className="flex justify-between text-xs text-muted">
					<span>Fastest · {resultTime(fastest)}</span>
					<span>
						{points.length} {points.length === 1 ? "finish" : "finishes"}
					</span>
				</div>
				<ChartAxes
					xLabel="Race date"
					xTicks={dateTicks(days[0], span, 5)}
					yLabel="Finish time (h:mm:ss) · Faster ↑"
					yTicks={valueTicks(axis, y, resultTime)}
				>
					<div className="relative h-36">
						<svg
							aria-hidden="true"
							viewBox="0 0 100 100"
							preserveAspectRatio="none"
							className="h-full w-full"
						>
							{points.length > 1 && (
								<path
									d={`${steps} H95`}
									fill="none"
									stroke="var(--color-accent)"
									strokeWidth="2"
									vectorEffect="non-scaling-stroke"
								/>
							)}
						</svg>
						{positions.map((p) => (
							<button
								type="button"
								key={p.result.result_id}
								className={styles.dot}
								style={{ left: `${p.x}%`, top: `${p.y}%` }}
								aria-label={resultLabel(p.result)}
								title={resultLabel(p.result)}
								aria-pressed={p.result.result_id === r.result_id}
								onClick={() => setSelected(p.result.result_id)}
							>
								<span
									className={
										p.personal_best
											? "size-3 rounded-full bg-accent ring-2 ring-white"
											: "size-3 rounded-full border-2 border-accent bg-white"
									}
								/>
							</button>
						))}
					</div>
				</ChartAxes>
			</div>
			<label className={styles.input}>
				Inspect finish
				<select
					className={`${field} min-w-0 max-w-full`}
					value={r.result_id}
					onChange={(e) => setSelected(e.target.value)}
				>
					{points.map((p) => (
						<option key={p.result.result_id} value={p.result.result_id}>
							{resultLabel(p.result)}
							{p.personal_best ? " · PB" : ""}
						</option>
					))}
				</select>
			</label>
			<div aria-live="polite" className={styles.feedback}>
				<div>
					<Mark result={r} />
				</div>
				<p className="wrap-anywhere">
					{[
						r.event_name,
						`Revision ${r.revision}`,
						active.recent ? "In window" : "Outside window",
						r.relevance ?? "Unreviewed",
						r.effort,
						r.execution && `${r.execution}/5`,
						...(r.tags ?? []),
						r.conditions,
						r.notes,
					]
						.filter(Boolean)
						.join(" · ")}
				</p>
				<div className="flex items-center gap-3">
					{!known && (
						<button
							type="button"
							className={action}
							onClick={() => onReview(r)}
						>
							Review result
						</button>
					)}
					{r.activity_id && (
						<a className={styles.link} href={`/activities/${r.activity_id}`}>
							Open activity
						</a>
					)}
				</div>
			</div>
		</div>
	);
}

export function SpeedLadder({ onReview }: { onReview: Review }) {
	const [day, setDay] = useState(() => localDate(new Date()));
	const [view, setView] = useState("race");
	const [months, setMonths] = useState(12);
	const [known, setKnown] = useState(false);
	const [trials, setTrials] = useState(false);
	const [distance, setDistance] = useState<number>();

	const [retry, setRetry] = useState(0);
	const request = useRequest(
		useCallback(
			(signal) => {
				void retry;
				return getLadder(day, months, trials, known, signal);
			},
			[day, months, trials, known, retry],
		),
	);
	const data = request.phase === "ready" ? request.data : null;
	const row =
		data?.rows.find((r) => r.distance_m === distance) ??
		data?.rows.find((r) => r.best);
	const anchors = data?.anchors ?? [];
	return (
		<section className={`${styles.panel} space-y-4`} aria-label="Speed Ladder">
			<h2 className="text-xl font-semibold">
				Speed Ladder{" "}
				<CalculationInfo name="Speed Ladder">
					PB is the fastest exact-distance finish through the chosen date.
					Recent uses the latest result marked Representative in the window.
					Pace divides finish time by kilometres. Gaps subtract the next shorter
					pace in seconds/km and require both finishes. Positive means slower.
				</CalculationInfo>
			</h2>
			<div className="flex flex-wrap gap-3">
				{view !== "preparation" && (
					<label className={styles.input}>
						Evidence
						<select
							className={field}
							value={trials ? "trials" : "race"}
							onChange={(e) => {
								setTrials(e.target.value === "trials");
								setDistance(undefined);
							}}
						>
							<option value="race">Chip and gun races</option>
							<option value="trials">Trials and self-timed</option>
						</select>
					</label>
				)}
				<label className={styles.input}>
					Through
					<input
						type="date"
						className={field}
						value={day}
						max={localDate(new Date())}
						onChange={(e) => {
							if (e.target.value && e.target.validity.valid)
								setDay(e.target.value);
						}}
					/>
				</label>
				{view === "race" && (
					<>
						{" "}
						<label className={styles.input}>
							Recent window
							<select
								className={field}
								value={months}
								onChange={(e) => setMonths(Number(e.target.value))}
							>
								{[3, 6, 12, 18, 24, 36].map((n) => (
									<option value={n} key={n}>
										{n} months
									</option>
								))}
							</select>
						</label>
						<label className={styles.input}>
							History basis
							<select
								className={field}
								value={known ? "saved" : "corrected"}
								onChange={(e) => setKnown(e.target.value === "saved")}
							>
								<option value="corrected">Latest corrections</option>
								<option value="saved">Known by day end (UTC)</option>
							</select>
						</label>
					</>
				)}
			</div>
			<label className={styles.input}>
				Ladder view
				<select
					className={field}
					value={view}
					onChange={(e) => setView(e.target.value)}
				>
					<option value="race">Race history</option>
					<option value="shape">Current shape</option>
					<option value="preparation">Training by pace</option>
				</select>
			</label>
			{view === "preparation" ? (
				<TrainingByPace key={day} day={day} />
			) : view === "shape" ? (
				<CurrentShape day={day} trials={trials} />
			) : (
				<>
					{request.phase === "loading" && <p role="status">Loading ladder…</p>}
					{request.phase === "failed" && (
						<p role="status">
							Ladder unavailable.{" "}
							<button
								type="button"
								className={styles.link}
								onClick={() => setRetry(retry + 1)}
							>
								Retry ladder
							</button>
						</p>
					)}
					{data && (
						<>
							{anchors.length === 0 ? (
								<p>No timed results for this selection.</p>
							) : (
								<>
									<RaceMatrix
										rows={data.rows}
										anchors={anchors}
										exponent={data.exponent}
									/>
									<h3 className="font-semibold">Results and pace gaps</h3>
									<p className={styles.secondary}>
										Recent finishes must be marked Representative since{" "}
										{data.first}. Select a distance to review.
									</p>
									<div className={styles.tableFrame}>
										<table className={styles.table} aria-label="Race ladder">
											<thead>
												<tr>
													<th>Distance</th>
													<th>Personal best</th>
													<th>Recent</th>

													<th>
														PB gap
														<br />
														s/km
													</th>
													<th>
														Recent gap
														<br />
														s/km
													</th>
												</tr>
											</thead>
											<tbody>
												{data.rows.map((item) => {
													const pending = item.history.findLast(
														(p) => p.recent && !p.result.relevance,
													);
													return (
														<tr
															key={item.distance_m}
															className={item === row ? "bg-panel" : ""}
														>
															<th scope="row">
																<button
																	type="button"
																	aria-pressed={item === row}
																	className={styles.link}
																	onClick={() => setDistance(item.distance_m)}
																>
																	{distanceName(item.distance_m)}
																</button>
															</th>
															<td>
																{item.best ? (
																	<Mark result={item.best} />
																) : (
																	"No mark"
																)}
															</td>
															<td>
																{item.selected ? (
																	<Mark result={item.selected} />
																) : pending && !known ? (
																	<button
																		type="button"
																		className={styles.link}
																		onClick={() => onReview(pending.result)}
																	>
																		Review {pending.result.event_day}
																	</button>
																) : (
																	"—"
																)}
															</td>

															<td>{gap(item.best_gap)}</td>
															<td>{gap(item.selected_gap)}</td>
														</tr>
													);
												})}
											</tbody>
										</table>
									</div>
									{row && (
										<Progression
											key={row.distance_m}
											row={row}
											known={known}
											onReview={onReview}
										/>
									)}
								</>
							)}
							<p className="text-xs text-muted">
								{data.version} · {data.reference_version} ·{" "}
								{data.unknown_timing} excluded for unknown timing. Custom
								distances can anchor a reference only.
							</p>
						</>
					)}
				</>
			)}
		</section>
	);
}

export function RaceDiscovery({
	onChoose,
}: {
	onChoose: (candidate: RaceCandidate, match?: PerformanceResult) => void;
}) {
	const [retry, setRetry] = useState(0);
	const [show, setShow] = useState(false);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState(false);
	const request = useRequest(
		useCallback(
			(signal) => {
				void retry;
				return discoverRaces(signal);
			},
			[retry],
		),
	);
	async function toggle(c: RaceCandidate) {
		setBusy(true);
		setError(false);
		try {
			await dismissRace(c.activity_id, !c.dismissed);
			setRetry(retry + 1);
		} catch {
			setError(true);
		} finally {
			setBusy(false);
		}
	}
	if (request.phase === "loading")
		return <p role="status">Checking for races…</p>;
	if (request.phase === "failed")
		return (
			<p role="status">
				Race discovery unavailable.{" "}
				<button
					type="button"
					className={styles.link}
					onClick={() => setRetry(retry + 1)}
				>
					Retry discovery
				</button>
			</p>
		);
	const candidates = request.data.filter((c) => c.dismissed === show);
	return (
		<section className={`${styles.panel} space-y-3`}>
			<div className="flex flex-wrap items-center justify-between gap-2">
				<h2 className="text-lg font-semibold">
					Garmin suggestions · {candidates.length}
				</h2>
				<button className={action} type="button" onClick={() => setShow(!show)}>
					{show ? "Show candidates" : "Show dismissed"}
				</button>
			</div>
			<p className={styles.secondary}>
				Race and time-trial labels are clues. Confirm the event distance and
				finish before adding a result. Recording elapsed time can include
				pauses.
			</p>
			{error && <p role="alert">Couldn’t update the suggestion. Try again.</p>}
			{!candidates.length && (
				<p>
					{show
						? "Nothing dismissed."
						: "No unmatched race or time-trial recordings."}
				</p>
			)}
			{candidates.map((c) => (
				<div
					key={c.activity_id}
					className="flex flex-wrap items-center gap-2 border-t border-line pt-3 text-sm"
				>
					<div className="mr-auto">
						<a className={styles.link} href={`/activities/${c.activity_id}`}>
							{c.name}
						</a>
						<p className={styles.secondary}>
							{c.day ?? "Undated"} · {c.kind === "race" ? "Race" : "Time trial"}{" "}
							·{" "}
							{c.distance_m == null
								? "Unknown distance"
								: `${(c.distance_m / 1000).toFixed(2)} km`}{" "}
							·{" "}
							{c.elapsed_s == null
								? "Unknown elapsed"
								: `${clockDuration(c.elapsed_s)} elapsed`}
						</p>
					</div>
					{!show && (
						<>
							{c.matches.map((m) => (
								<button
									key={m.result_id}
									type="button"
									className={action}
									onClick={() => onChoose(c, m)}
								>
									Link to {resultLabel(m)}
								</button>
							))}
							<button
								className={action}
								type="button"
								onClick={() => onChoose(c)}
							>
								Add result
							</button>
						</>
					)}
					<button
						type="button"
						disabled={busy}
						className={styles.link}
						onClick={() => toggle(c)}
					>
						{show ? "Restore" : "Dismiss"}
					</button>
				</div>
			))}
		</section>
	);
}
