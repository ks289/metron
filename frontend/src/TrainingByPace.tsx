import { useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import {
	getPreparation,
	type PreparationReport,
	type ReferenceTarget,
} from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { ChartAxes, valueAxis, valueTicks } from "@/ChartAxes";
import { distance, duration } from "@/format";
import * as styles from "@/Performance.styles";
import {
	distanceName,
	parseFinish,
	resultLabel,
	resultTime,
} from "@/performanceFormat";
import { difference } from "@/ShapeHistory";
import * as chart from "@/TrainingByPace.styles";
import { useRequest } from "@/useRequest";

const categories = [
	["faster", "Faster"],
	["in_range", "In range"],
	["slower", "Slower"],
] as const;
type Category = (typeof categories)[number][0];
type Session = PreparationReport["distance"]["sessions"][number];
const classified = (w: Session["work"]) => w.faster + w.in_range + w.slower;
const minutes = (seconds: number) => `${(seconds / 60).toFixed(1)} min`;
const pace = (seconds: number | null) =>
	seconds === null ? "—" : `${duration(seconds)}/km`;
const activity = (id: string) => `/activities/${id}`;

function RaceReview({
	review,
}: {
	review: NonNullable<PreparationReport["conversion"]>;
}) {
	const { race, anchor } = review;
	return (
		<section className="space-y-2">
			<h3 className="font-semibold">
				Marathon conversion{" "}
				<CalculationInfo name="Marathon conversion">
					Riegel equivalence uses the earlier finish time multiplied by the
					distance ratio raised to 1.06. The percentage divides the actual minus
					equivalent time by the equivalent time.
				</CalculationInfo>
			</h3>
			<p>
				<strong>
					{race.event_name} · {resultTime(race.finish_ms)}
				</strong>{" "}
				· {race.event_day}
				{race.activity_id && (
					<>
						{" "}
						·{" "}
						<a className={chart.source} href={activity(race.activity_id)}>
							Open race recording
						</a>
					</>
				)}
			</p>
			{anchor && review.equivalent_s !== null ? (
				<>
					<p>
						Reference equivalent{" "}
						<strong>{duration(review.equivalent_s)}</strong> from{" "}
						{resultLabel(anchor)}
						{anchor.activity_id && (
							<>
								{" "}
								·{" "}
								<a className={chart.source} href={activity(anchor.activity_id)}>
									Open reference recording
								</a>
							</>
						)}
					</p>
					<p>
						{review.difference_s === null ? (
							"Comparable finish gap unavailable."
						) : (
							<>
								{difference(review.difference_s)} (
								{review.difference_pct?.toFixed(2)}%)
							</>
						)}
						{" · "}
						{review.reference_age_days} days between races
						{(review.reference_age_days ?? 0) > 84 &&
							" · Reference predates the build"}
					</p>
				</>
			) : (
				<p>No eligible shorter-race reference.</p>
			)}
			{race.conditions && <p>{race.conditions}</p>}
			{race.notes && <p className="whitespace-pre-wrap">{race.notes}</p>}
			{review.alternatives.length > 0 && (
				<details>
					<summary>Other race evidence</summary>
					<ul>
						{review.alternatives.map(([result, reason]) => (
							<li key={result.result_id}>
								{resultLabel(result)} · {reason}
							</li>
						))}
					</ul>
				</details>
			)}
		</section>
	);
}

function Weeks({
	rows,
	category,
	weekly,
	onWeek,
}: {
	rows: PreparationReport["distance"]["weeks"];
	category: Category;
	weekly: string;
	onWeek: (day: string) => void;
}) {
	const axis = valueAxis(
		0,
		Math.max(1, ...rows.map((row) => row.work[category] / 60)),
		{ minimumStep: 1 },
	);
	return (
		<ChartAxes
			xLabel="Week beginning"
			yLabel={`${categories.find(([id]) => id === category)?.[1]} work (min)`}
			xTicks={[0, 5, 11].map((i) => ({
				at: (100 * (i + 0.5)) / 12,
				label: rows[i].first,
			}))}
			yTicks={valueTicks(axis, (v) => 100 * (1 - v / axis.max), String)}
		>
			<div className={chart.bars}>
				{rows.map((w) => (
					<button
						key={w.first}
						className={chart.bar}
						type="button"
						aria-pressed={weekly === w.first}
						onClick={() => onWeek(weekly === w.first ? "" : w.first)}
						aria-label={`Week beginning ${w.first} · ${classified(w.work) ? minutes(w.work[category]) : "No classified work"}`}
						title={`${w.first} · ${classified(w.work) ? minutes(w.work[category]) : "No classified work"}`}
					>
						<span
							className={chart.stack}
							style={{
								height: `${Math.max(1, (100 * w.work[category]) / (60 * axis.max))}%`,
							}}
						>
							{category === "in_range" && w.work.in_range > 0 && (
								<span
									className="bg-accent"
									style={{
										height: `${(100 * w.long_run_s) / w.work.in_range}%`,
									}}
								/>
							)}
						</span>
					</button>
				))}
			</div>
		</ChartAxes>
	);
}

function SessionEvidence({ item }: { item: Session }) {
	const b = item.band;
	return (
		<details className="space-y-2 rounded-md border border-line px-3 py-2">
			<summary>
				<strong>
					{item.day} · {item.title}
				</strong>{" "}
				· {item.purpose ?? "Purpose unavailable"}
				{item.long_run && " · Long run"}
			</summary>
			<p>
				<a className={chart.source} href={activity(item.id)}>
					Open activity
				</a>
				{" · "}
				{item.environment} · {distance(item.distance_m)} recorded ·{" "}
				{duration(item.timer_s)}
				{item.rpe !== null && ` · RPE ${item.rpe}`}
			</p>
			<p>
				{b ? (
					<>
						{b.source === "goal"
							? "Goal pace"
							: b.source === "approved_band"
								? `Approved band v${b.revision}`
								: "Reference pace"}
						{b.pace !== null && ` ${pace(b.pace)}`} · Range {pace(b.low)}–
						{pace(b.high)}
						{b.result && (
							<>
								{" "}
								· {resultLabel(b.result)} ·{" "}
								{Math.round(
									(Date.parse(item.day) - Date.parse(b.result.event_day)) /
										86400000,
								)}{" "}
								days before session
								{b.result.activity_id && (
									<>
										{" "}
										·{" "}
										<a
											className={chart.source}
											href={activity(b.result.activity_id)}
										>
											Open reference
										</a>
									</>
								)}
							</>
						)}
					</>
				) : (
					"No reference"
				)}
			</p>
			<p className={styles.secondary}>
				{minutes(classified(item.work))} classified ·{" "}
				{minutes(item.work.observed_s)} usable pace ·{" "}
				{minutes(item.work.eligible_s)} eligible work ·{" "}
				{minutes(item.work.hr_s)} work HR · {minutes(item.work.paired_hr_s)}{" "}
				paired pace and HR
				{" · "}
				{minutes(item.background.eligible_s)} observed outside main work
			</p>
			{item.timer_s !== null && (
				<p className={styles.secondary}>
					{minutes(
						Math.max(
							0,
							item.timer_s - item.work.eligible_s - item.background.eligible_s,
						),
					)}{" "}
					of recorded timer outside analysed intervals. Includes grouped
					warm-ups, cooldowns and missing data.
				</p>
			)}
			{item.lt2 !== null && (
				<p>
					Dated approved pace zones v{item.threshold_revision} · LT1{" "}
					{pace(item.lt1)} · LT2 {pace(item.lt2)}
				</p>
			)}
			{classified(item.work) > 0 && (
				<p className={styles.secondary}>
					Longest continuous stretch in range · {duration(item.longest_s)}
				</p>
			)}
			{item.late_s !== null && (
				<p>
					In range during final 20 minutes of main work · {minutes(item.late_s)}
				</p>
			)}
			{item.late_pace_change !== null && (
				<p>
					Last vs first comparable rep · {difference(item.late_pace_change)}/km
					{item.late_hr_change !== null &&
						` · ${item.late_hr_change.toFixed(1)} bpm change`}
				</p>
			)}
			<div className={styles.tableFrame}>
				<table className={styles.table} aria-label="Contributing blocks">
					<thead>
						<tr>
							{[
								"Start",
								"Role",
								"Active",
								"Work pace",
								"Band",
								"HR",
								"Source",
							].map((label) => (
								<th key={label}>{label}</th>
							))}
						</tr>
					</thead>
					<tbody>
						{item.blocks.map((w) => (
							<tr key={`${w.recording_id}:${w.first}`}>
								<td>
									<a className={chart.source} href={activity(w.recording_id)}>
										{duration(w.first)}
									</a>
								</td>
								<td>{w.role}</td>
								<td>{duration(w.coverage.eligible_s)}</td>
								<td>{pace(w.pace)}</td>
								<td>
									{categories.find(([id]) => id === w.category)?.[1] ?? "—"}
								</td>
								<td>{w.hr === null ? "—" : Math.round(w.hr)}</td>
								<td>{w.source}</td>
							</tr>
						))}
					</tbody>
				</table>
			</div>
		</details>
	);
}

function PreviousBuild({
	day,
	distance,
	race,
	goal,
	equivalents,
	category,
}: {
	day: string;
	distance: number;
	race: string;
	goal: ReferenceTarget | null;
	equivalents: boolean;
	category: Category;
}) {
	const data = useRequest(
		useCallback(
			(signal) =>
				getPreparation(day, distance, race, goal, equivalents, signal),
			[day, distance, race, goal, equivalents],
		),
	);
	if (data.phase === "loading")
		return <p role="status">Loading previous marathon build…</p>;
	if (data.phase === "failed")
		return <p role="status">Previous marathon build unavailable.</p>;
	const previous = data.data;
	return (
		<p className={styles.secondary}>
			{previous.conversion?.race.event_name} · {previous.first} –{" "}
			{previous.through} ·{" "}
			{classified(previous.distance.work) > 0
				? minutes(previous.distance.work[category])
				: "No classified work"}
			.{" "}
			{goal && (equivalents || goal.distance_mm === distance * 1000)
				? "Same goal range."
				: "Each build uses its own dated ranges. Apply a goal to compare at the same pace."}
		</p>
	);
}

export function TrainingByPace({ day }: { day: string }) {
	const [selected, setSelected] = useState(42195);
	const [race, setRace] = useState("");
	const [goal, setGoal] = useState<ReferenceTarget | null>(null);
	const [equivalents, setEquivalents] = useState(false);
	const [category, setCategory] = useState<Category>("in_range");
	const [week, setWeek] = useState("");
	const [error, setError] = useState(false);
	const [compareRace, setCompareRace] = useState(false);
	const [retry, setRetry] = useState(0);
	const data = useRequest(
		useCallback(
			(signal) => {
				void retry;
				return getPreparation(day, selected, race, goal, equivalents, signal);
			},
			[day, selected, race, goal, equivalents, retry],
		),
	);
	const report = data.phase === "ready" ? data.data : null;
	const maximum = Math.max(
		1,
		...(report?.rows.flatMap((row) =>
			categories.map(([band]) => row.work[band]),
		) ?? []),
	);
	const [knownRaces, setKnownRaces] = useState<PreparationReport["races"]>([]);
	if (report && report.races !== knownRaces) setKnownRaces(report.races);
	const raceDay = report?.conversion?.race.event_day;
	const previousRace = raceDay
		? knownRaces
				.filter((r) => r.event_day < raceDay)
				.toSorted((a, b) => b.event_day.localeCompare(a.event_day))[0]
		: undefined;
	return (
		<section className="space-y-4">
			<h3 className="font-semibold">
				Training by pace{" "}
				<CalculationInfo name="Training by pace">
					Compare active sample pace with the dated race reference, approved
					marathon band or goal range. Faster and Slower are outside the bounds.
					In range includes both bounds. Whole-block pace uses covered seconds
					divided by covered distance. The same work contributes to each
					distance view.
				</CalculationInfo>
			</h3>
			<label className={styles.input}>
				Preparation window
				<select
					className={field}
					value={race}
					onChange={(e) => {
						setRace(e.target.value);
						setCompareRace(false);
						setWeek("");
					}}
				>
					<option value="">Current preparation</option>
					{knownRaces.map((r) => (
						<option key={r.result_id} value={r.result_id}>
							{r.event_name} · {r.event_day}
						</option>
					))}
				</select>
			</label>
			<form
				className={chart.controls}
				onSubmit={(event) => {
					event.preventDefault();
					const finish = parseFinish(
						String(new FormData(event.currentTarget).get("time")),
					);
					setError(!finish);
					if (finish)
						setGoal({ distance_mm: selected * 1000, finish_ms: finish });
				}}
			>
				<label className={styles.input}>
					Goal time for {distanceName(selected)}
					<input className={field} name="time" placeholder="3:00:00" />
				</label>
				<button type="submit" className={action}>
					Compare goal
				</button>
				{goal && (
					<button
						type="button"
						className={styles.link}
						onClick={() => {
							setGoal(null);
							setError(false);
						}}
					>
						Clear goal
					</button>
				)}
			</form>
			{error && <p role="alert">Enter a valid goal time in m:ss or h:mm:ss.</p>}
			{goal && (
				<label className="flex gap-2">
					<input
						type="checkbox"
						checked={equivalents}
						onChange={(e) => setEquivalents(e.target.checked)}
					/>
					Use goal equivalents across the ladder
				</label>
			)}
			{data.phase === "loading" && (
				<p role="status">Loading preparation evidence…</p>
			)}
			{data.phase === "failed" && (
				<p role="status">
					Preparation evidence unavailable.{" "}
					<button
						type="button"
						className={styles.link}
						onClick={() => setRetry(retry + 1)}
					>
						Retry
					</button>
				</p>
			)}
			{report && (
				<>
					<p className={styles.secondary}>
						{report.first} – {report.through} · {report.version}
					</p>
					{report.conversion && <RaceReview review={report.conversion} />}
					<div className={styles.tableFrame}>
						<table className={styles.table} aria-label="Pace band totals">
							<thead>
								<tr>
									<th>Distance</th>
									{categories.map(([id, label]) => (
										<th key={id}>{label}</th>
									))}
									<th>Classified / observed work</th>
								</tr>
							</thead>
							<tbody>
								{report.rows.map((row) => (
									<tr key={row.distance_m}>
										<th scope="row">{distanceName(row.distance_m)}</th>
										{categories.map(([id, label]) => (
											<td key={id}>
												<button
													type="button"
													className={`w-full text-left ${styles.link}`}
													aria-label={`${distanceName(row.distance_m)} ${label} · ${classified(row.work) ? minutes(row.work[id]) : "No classified work"}`}
													aria-pressed={
														selected === row.distance_m && category === id
													}
													onClick={() => {
														setSelected(row.distance_m);
														setCategory(id);
														setWeek("");
													}}
												>
													{classified(row.work) ? minutes(row.work[id]) : "—"}
													<span
														className="block h-1 rounded-full bg-accent/45"
														aria-hidden="true"
														style={{
															width: `${(100 * row.work[id]) / maximum}%`,
														}}
													/>
												</button>
											</td>
										))}
										<td>
											{minutes(classified(row.work))} /{" "}
											{minutes(row.work.observed_s)}
										</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
					<h3 className="font-semibold">
						{distanceName(selected)} ·{" "}
						{categories.find(([id]) => id === category)?.[1]}
					</h3>
					<p className={styles.secondary}>
						{classified(report.distance.work) > 0 && (
							<>
								{minutes(report.distance.work[category])} ·{" "}
								{distance(report.distance.work[`${category}_m`])} estimated ·{" "}
								{
									report.distance.sessions.filter((s) => s.work[category] > 0)
										.length
								}{" "}
								sessions.{" "}
							</>
						)}
						Dated ranges and exact bounds appear with each session.{" "}
						{minutes(
							Math.max(
								0,
								report.distance.work.observed_s -
									classified(report.distance.work),
							),
						)}{" "}
						observed work without a reference.{" "}
						{minutes(report.distance.background.observed_s)} with usable pace
						outside main work, including{" "}
						{minutes(report.distance.background.in_range)} in range.
					</p>
					{report.distance.previous_work && (
						<p>
							Previous 12 weeks at the same goal range ·{" "}
							{classified(report.distance.previous_work)
								? minutes(report.distance.previous_work[category])
								: "No classified work"}
						</p>
					)}
					{previousRace && (
						<>
							<label className="flex gap-2">
								<input
									type="checkbox"
									checked={compareRace}
									onChange={(e) => setCompareRace(e.target.checked)}
								/>
								Compare previous marathon build
							</label>
							{compareRace && (
								<PreviousBuild
									day={day}
									distance={selected}
									race={previousRace.result_id}
									goal={goal}
									equivalents={equivalents}
									category={category}
								/>
							)}
						</>
					)}
					<Weeks
						rows={report.distance.weeks}
						category={category}
						weekly={week}
						onWeek={setWeek}
					/>
					{category === "in_range" && (
						<p className={styles.secondary}>
							Dark fill marks minutes from long runs.
							{selected === 42195 &&
								` ${report.distance.weeks.reduce((n, w) => n + w.sessions, 0)} sessions with at least 20 min in range including a continuous 5 min.`}
						</p>
					)}
					<p className={styles.secondary}>
						{week ? `Week beginning ${week}` : "All weeks"} · Select a session
						to inspect the work and its source.
					</p>
					{report.distance.sessions
						.filter((s) => {
							if (!week) return true;
							const offset = (Date.parse(s.day) - Date.parse(week)) / 86400000;
							return offset >= 0 && offset < 7;
						})
						.toSorted(
							(a, b) =>
								Number(b.work[category] > 0) - Number(a.work[category] > 0) ||
								b.day.localeCompare(a.day),
						)
						.map((item) => (
							<SessionEvidence key={item.id} item={item} />
						))}
					{!report.distance.sessions.length && (
						<p>No training sessions in this window.</p>
					)}
				</>
			)}
		</section>
	);
}
