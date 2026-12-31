import { useCallback, useState } from "react";
import { ActivityNotes } from "@/ActivityNotes";
import * as styles from "@/App.styles";
import {
	type Detail,
	ExplorerError,
	getDetail,
	getLaps,
	getStream,
	type Signal,
} from "@/api/explorer";
import { distance, duration, measurement, missing } from "@/format";
import { IndoorPace } from "@/IndoorPace";
import { RecordingIntensity } from "@/Intensity";
import { LongRunEvidence } from "@/LongRuns";
import { RunningSplits } from "@/RunningSplits";
import { SessionPanel } from "@/Sessions";
import { SignalChart } from "@/SignalChart";
import { SimilarWorkouts } from "@/SimilarWorkouts";
import { ActivityTrainingLoad } from "@/TrainingLoad";
import { useRequest } from "@/useRequest";
import { WorkoutStructure } from "@/WorkoutStructure";

function Failure({ error }: { error: unknown }) {
	const changed =
		error instanceof ExplorerError && error.code === "selection_changed";
	return (
		<p role="alert">
			{changed
				? "The selected revision changed."
				: "Recording data is unavailable."}{" "}
			<a className="underline" href={location.href}>
				{changed ? "Reload recording" : "Retry"}
			</a>
		</p>
	);
}

function Plot({ recording }: { recording: Detail["recording"] }) {
	const [signal, setSignal] = useState<Signal>("hr");
	const [start, setStart] = useState(0);
	const { id, selection } = recording;
	const response = useRequest(
		useCallback(
			(request) => getStream(id, selection, signal, start, request),
			[id, selection, signal, start],
		),
	);
	const title = signal === "hr" ? "Heart rate" : "Pace";
	return (
		<section
			className="rounded-lg border border-line p-4 sm:p-6"
			aria-labelledby="plot-title"
		>
			<div className="mb-4 flex flex-wrap items-center justify-between gap-3">
				<h2 id="plot-title" className="text-lg font-semibold">
					Signals
				</h2>
				<label className="text-sm">
					Signal{" "}
					<select
						className={styles.field}
						value={signal}
						onChange={(e) => setSignal(e.target.value === "hr" ? "hr" : "pace")}
					>
						<option value="hr">Heart rate</option>
						<option value="pace">Pace</option>
					</select>
				</label>
			</div>
			{response.phase === "loading" && <p role="status">Loading signal…</p>}
			{response.phase === "failed" && <Failure error={response.error} />}
			{response.phase === "ready" &&
				(() => {
					const data = response.data;
					const { points } = data;
					const windowSeconds = data.smoothed_points?.length
						? (data.smoothing_window_s ?? null)
						: null;
					const display = windowSeconds
						? (data.smoothed_points ?? points)
						: points;
					const needsRestart =
						data.smoothed_points == null || data.smoothing_window_s == null;
					const unit = data.unit === "bpm" ? "bpm" : "min/km";
					const format = (y: number) =>
						signal === "hr" ? String(Math.round(y)) : duration(y);
					const lo = Math.min(...display.map((p) => p.value));
					const hi = Math.max(...display.map((p) => p.value));
					return (
						<>
							{needsRestart && (
								<p role="status" className="mb-3 text-sm text-muted">
									Restart the local backend to use smoothing. Showing the
									original signal.
								</p>
							)}
							{points.length ? (
								<>
									<div className="flex justify-between text-xs text-muted">
										<span>
											{title} ({unit})
										</span>
										<span>
											{format(lo)}–{format(hi)}
										</span>
									</div>
									<SignalChart
										data={{ ...data, points: display }}
										windowSeconds={windowSeconds}
										format={format}
										title={title}
										unit={unit}
									/>
									<div className="flex justify-between text-xs tabular-nums text-muted">
										<span>{duration(data.start_s)}</span>
										<span>Elapsed time</span>
										<span>{duration(data.end_s)}</span>
									</div>
									{!needsRestart && windowSeconds === null && (
										<p role="status">
											Too few samples per window to smooth. Showing the original
											signal.
										</p>
									)}
									<p className="mt-3 text-sm text-muted">
										{data.available} of {data.examined} samples usable in this
										window.{" "}
										{data.sampled && `Showing ${points.length} display points.`}
									</p>
									{windowSeconds !== null && (
										<p className="mt-1 text-sm text-muted">
											Median of {windowSeconds}-second sample windows.{" "}
											{signal === "hr"
												? "Dashed sections estimate heart rate across pauses or gaps."
												: "Watch pauses and longer gaps stay visible."}
										</p>
									)}
									<details className="mt-3 text-sm">
										<summary className="cursor-pointer text-accent">
											View original plotted samples
										</summary>
										<div className="mt-2 max-h-64 overflow-auto">
											<table className={styles.table}>
												<thead>
													<tr>
														<th scope="col">Elapsed</th>
														<th scope="col">
															{title} ({unit})
														</th>
														<th scope="col">Trace segment</th>
													</tr>
												</thead>
												<tbody>
													{points.map((p) => (
														<tr key={p.seq}>
															<td>{duration(p.elapsed_s)}</td>
															<td>{format(p.value)}</td>
															<td>{p.segment + 1}</td>
														</tr>
													))}
												</tbody>
											</table>
										</div>
									</details>
								</>
							) : (
								<p role="status">
									No usable {title.toLowerCase()} samples in this window.
								</p>
							)}
							{(start > 0 || data.more) && (
								<div className="mt-3 flex gap-3">
									{start > 0 && (
										<button
											type="button"
											className={styles.action}
											onClick={() => setStart(start - 21600)}
										>
											Previous window
										</button>
									)}
									{data.more && (
										<button
											type="button"
											className={styles.action}
											onClick={() => setStart(start + 21600)}
										>
											Next window
										</button>
									)}
								</div>
							)}
						</>
					);
				})()}
		</section>
	);
}

function Laps({ recording }: { recording: Detail["recording"] }) {
	const [offset, setOffset] = useState(0);
	const { id, selection } = recording;
	const response = useRequest(
		useCallback(
			(request) => getLaps(id, selection, offset, request),
			[id, selection, offset],
		),
	);
	return (
		<section className="mt-7" aria-labelledby="laps-title">
			<h2 id="laps-title" className="mb-3 text-lg font-semibold">
				Laps
			</h2>
			{response.phase === "loading" && <p role="status">Loading laps…</p>}
			{response.phase === "failed" && <Failure error={response.error} />}
			{response.phase === "ready" &&
				(response.data.items.length ? (
					<>
						<div className="overflow-x-auto rounded-lg border border-line">
							<table className={styles.table}>
								<thead className="bg-panel text-muted">
									<tr>
										{[
											"Lap",
											"Distance",
											"Timer",
											"Elapsed",
											"Timer pace",
											"Avg HR",
											"Cadence",
										].map((label) => (
											<th key={label} className={styles.cell} scope="col">
												{label}
											</th>
										))}
									</tr>
								</thead>
								<tbody>
									{response.data.items.map((lap) => (
										<tr key={lap.seq}>
											{[
												lap.seq + 1,
												distance(lap.distance_m),
												duration(lap.timer_s),
												duration(lap.elapsed_s),
												lap.timer_s && lap.distance_m
													? `${duration((1000 * lap.timer_s) / lap.distance_m)}/km`
													: missing,
												measurement(lap.avg_hr_bpm, "bpm"),
												measurement(lap.avg_cadence_steps_min, "spm"),
											].map((value, i) => (
												<td
													className={styles.cell}
													key={
														i === 0
															? "lap"
															: [
																	"",
																	"distance",
																	"timer",
																	"elapsed",
																	"pace",
																	"hr",
																	"cadence",
																][i]
													}
												>
													{value}
												</td>
											))}
										</tr>
									))}
								</tbody>
							</table>
						</div>
						<div className="mt-3 flex gap-3">
							{offset > 0 && (
								<button
									type="button"
									className={styles.action}
									onClick={() => setOffset(offset - 100)}
								>
									Previous laps
								</button>
							)}
							{response.data.next_offset !== null && (
								<button
									type="button"
									className={styles.action}
									onClick={() => setOffset(response.data.next_offset ?? offset)}
								>
									Next laps
								</button>
							)}
						</div>
					</>
				) : (
					<p>No laps are available.</p>
				))}
		</section>
	);
}

export function ActivityDetail({ id }: { id: string }) {
	const response = useRequest(
		useCallback((request) => getDetail(id, request), [id]),
	);
	const query = new URLSearchParams(location.search);
	const back = query.get("back") ?? "";
	const sessionFirst = query.get("view") === "session";
	return (
		<>
			<a
				className="mb-5 inline-block text-sm text-accent hover:underline"
				href={`/?${new URLSearchParams(back)}`}
			>
				← Activities
			</a>
			{response.phase === "loading" && <p role="status">Loading recording…</p>}
			{response.phase === "failed" && <Failure error={response.error} />}
			{response.phase === "ready" && (
				<RecordingDetail data={response.data} sessionFirst={sessionFirst} />
			)}
		</>
	);
}

function RecordingDetail({
	data,
	sessionFirst,
}: {
	data: Detail;
	sessionFirst: boolean;
}) {
	const { recording: r, summary: s } = data;
	const [changed, setChanged] = useState(0);
	const [annotationChanged, setAnnotationChanged] = useState(0);
	const [paceRevision, setPaceRevision] = useState(0);
	const projection = useRequest(
		useCallback(
			(signal) => (changed ? getDetail(r.id, signal) : Promise.resolve(data)),
			[r.id, changed, data],
		),
	);
	const display = projection.phase === "ready" ? projection.data : data;
	const provenance =
		r.date_source === "selected_listing"
			? "Garmin local date"
			: r.date_source === "fit_offset"
				? "FIT local date"
				: "Local date unavailable";
	const noteLabel: Record<string, string> = {
		absent: "Not recorded",
		unsupported: "Unsupported",
		invalid: "Invalid source value",
		conflicting: "Conflicting evidence",
		not_fetched: "Source unavailable",
		fallback: "Used fallback source",
	};
	const pace =
		s.avg_speed_m_s !== null && s.avg_speed_m_s > 0
			? `${duration(1000 / s.avg_speed_m_s)} min/km`
			: missing;
	const session = (
		<SessionPanel id={r.id} activity annotationRevision={annotationChanged} />
	);
	return (
		<>
			<header className="mb-6">
				<h1 className="text-3xl font-semibold tracking-tight">
					{display.recording.title}
				</h1>
				<p className="mt-2 text-sm text-muted">
					{r.local_date ?? `${r.start_at_utc.slice(0, 10)} UTC`} · {provenance}{" "}
					· Selection {r.selection}
				</p>
				<a
					className="mt-3 inline-block text-sm underline"
					href={`/performance?${new URLSearchParams({ activity: r.id, date: r.local_date ?? "" })}`}
				>
					Record race or time trial
				</a>
				{data.pending && (
					<p role="status" className="mt-2 text-sm font-medium text-accent">
						A source revision is awaiting approval.
					</p>
				)}
			</header>
			{sessionFirst && session}
			<dl className="mb-6 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-4">
				{[
					["Distance", distance(s.distance_m)],
					["Timer", duration(s.timer_duration_s)],
					["Elapsed", duration(s.elapsed_duration_s)],
					["Moving", duration(s.moving_duration_s)],
					["Average HR", measurement(s.avg_hr_bpm, "bpm")],
					["Average pace", pace],
					["Cadence", measurement(s.avg_cadence_steps_min, "spm")],
					["Elevation gain", measurement(s.elevation_gain_m, "m")],
				].map(([label, value]) => (
					<div className="bg-white p-4" key={label}>
						<dt className="text-xs text-muted">{label}</dt>
						<dd className="mt-1 font-semibold tabular-nums">{value}</dd>
					</div>
				))}
			</dl>
			<ActivityNotes
				id={r.id}
				purpose={display.purpose}
				purposeOptions={display.purpose_options}
				onPurposeChange={() => setChanged((value) => value + 1)}
				onSaved={() => setAnnotationChanged((value) => value + 1)}
				garmin={{
					description: data.connect_description ?? null,
					connectEffort: data.connect_rpe_raw,
					fitEffort: s.workout_rpe_raw ?? null,
				}}
			/>
			{!sessionFirst && session}
			<ActivityTrainingLoad
				id={r.id}
				scope="recording"
				revision={annotationChanged}
			/>
			<WorkoutStructure
				analysis={display.workout_analysis}
				pending={display.classification_pending}
			/>
			{data.treadmill && (
				<IndoorPace
					id={r.id}
					selection={r.selection}
					onChange={() => setPaceRevision((v) => v + 1)}
				/>
			)}
			<SimilarWorkouts key={`comparisons-${paceRevision}`} id={r.id} />
			<LongRunEvidence id={r.id} />
			<RecordingIntensity activity={r.id} selection={r.selection} />
			<Plot recording={r} />
			<RunningSplits key={`splits-${paceRevision}`} recording={r} />
			<Laps recording={r} />
			<details className="mt-7 rounded-lg border border-line p-4 text-sm">
				<summary className="cursor-pointer font-medium">
					Data coverage and source
				</summary>
				<p className="mt-3">
					{data.samples} source samples · {data.laps} laps · {data.timer_events}{" "}
					timer events
				</p>
				<p>
					FIT decoder {data.decoder_version} · {data.mapping_version}
					{data.connect_selected && " · Selected Garmin Connect evidence"}
				</p>
				{data.source_title && data.source_title !== display.recording.title && (
					<p>Original Garmin title: {data.source_title}</p>
				)}
				{data.connect_distance_m !== null && (
					<p>
						Connect distance {distance(data.connect_distance_m)} · FIT distance{" "}
						{distance(s.distance_m)}
					</p>
				)}
				<ul className="mt-2 list-inside list-disc text-muted">
					{s.field_notes.map((note) => (
						<li key={`${note.field}-${note.code}-${note.source_field}`}>
							{note.field.replaceAll("_", " ")} ·{" "}
							{noteLabel[note.code] ?? note.code}
						</li>
					))}
				</ul>
			</details>
		</>
	);
}
