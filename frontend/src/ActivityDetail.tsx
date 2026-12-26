import { useCallback, useState } from "react";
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
import { useRequest } from "@/useRequest";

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
					const unit = data.unit === "bpm" ? "bpm" : "min/km";
					const format = (y: number) =>
						signal === "hr" ? String(Math.round(y)) : duration(y);
					const lo = Math.min(...points.map((p) => p.value));
					const hi = Math.max(...points.map((p) => p.value));
					const x = (t: number) =>
						10 + (780 * (t - data.start_s)) / (data.end_s - data.start_s || 1);
					const y = (v: number) =>
						155 - (hi === lo ? 70 : (135 * (v - lo)) / (hi - lo));
					const path = points
						.map(
							(p, i) =>
								`${points[i - 1]?.segment === p.segment ? "L" : "M"}${x(p.elapsed_s)},${y(p.value)}`,
						)
						.join(" ");
					return (
						<>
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
									<svg
										viewBox="0 0 800 170"
										className="my-2 w-full rounded-md bg-panel text-accent"
										role="img"
										aria-label={`${title} by elapsed time. Gaps indicate discontinuous or missing values.`}
									>
										<title>{title} by elapsed time</title>
										<path
											d="M10,20H790 M10,87.5H790 M10,155H790"
											stroke="var(--color-line)"
											fill="none"
										/>
										<path
											d={path}
											stroke="currentColor"
											strokeWidth="2"
											fill="none"
										/>
										{points
											.filter(
												(p, i) =>
													points[i - 1]?.segment !== p.segment &&
													points[i + 1]?.segment !== p.segment,
											)
											.map((p) => (
												<circle
													key={p.seq}
													cx={x(p.elapsed_s)}
													cy={y(p.value)}
													r="2.5"
													fill="currentColor"
												/>
											))}
									</svg>
									<div className="flex justify-between text-xs tabular-nums text-muted">
										<span>{duration(data.start_s)}</span>
										<span>Elapsed time</span>
										<span>{duration(data.end_s)}</span>
									</div>
									<p className="mt-3 text-sm text-muted">
										{data.available} of {data.examined} samples usable in this
										window.{" "}
										{data.sampled && `Showing ${points.length} display points.`}
									</p>
									<details className="mt-3 text-sm">
										<summary className="cursor-pointer text-accent">
											View plotted samples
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
	const back = new URLSearchParams(location.search).get("back") ?? "";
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
			{response.phase === "ready" && <RecordingDetail data={response.data} />}
		</>
	);
}

function RecordingDetail({ data }: { data: Detail }) {
	const { recording: r, summary: s } = data;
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
	return (
		<>
			<header className="mb-6">
				<h1 className="text-3xl font-semibold tracking-tight">{r.title}</h1>
				<p className="mt-2 text-sm text-muted">
					{r.local_date ?? `${r.start_at_utc.slice(0, 10)} UTC`} · {provenance}{" "}
					· Selection {r.selection}
				</p>
				{data.pending && (
					<p role="status" className="mt-2 text-sm font-medium text-accent">
						A source revision is awaiting approval.
					</p>
				)}
			</header>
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
			<Plot recording={r} />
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
				{data.connect_distance_m !== null && (
					<p>
						Connect distance {distance(data.connect_distance_m)} · FIT distance{" "}
						{distance(s.distance_m)}
					</p>
				)}
				{data.connect_rpe_raw !== null && (
					<p>Garmin effort code {data.connect_rpe_raw} (source scale)</p>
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
