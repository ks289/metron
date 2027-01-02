import { useCallback, useState } from "react";
import * as styles from "@/AerobicEfficiency.styles";
import { Scatter, Signal } from "@/AerobicPlots";
import { AerobicProgress } from "@/AerobicProgress";
import { action, field, table } from "@/App.styles";
import {
	type AerobicReport,
	getAerobicReport,
	getAerobicTrace,
} from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { duration, localDate } from "@/format";
import { useRequest } from "@/useRequest";

const pace = (v: number | null) => (v === null ? "—" : `${duration(v)}/km`);
const bpm = (v: number | null) => (v === null ? "—" : `${v.toFixed(1)} bpm`);
const driftText = (v: number | null) =>
	v === null ? "Unavailable" : `${v.toFixed(1)}%`;
const signed = (v: number, unit: string) =>
	`${v > 0 ? "+" : ""}${v.toFixed(1)} ${unit}`;
const activity = (id: string) => `/activities/${encodeURIComponent(id)}`;
const minutes = (s: number) => `${(s / 60).toFixed(1)} min`;
const reasons: Record<string, string> = {
	short_steady_span: "Steady span too short",
	stale_ranges: "Saved segment requires review",
	changing_pace_or_grade: "Pace or grade changed",
	race_or_structured: "Race, structured effort or unavailable steady segment",
	insufficient_paired_coverage: "Insufficient paired pace and HR",
	no_comparable_steady_windows: "No comparable early and late steady windows",
	structured_or_race_effort: "Structured effort or race",
	grade_changed: "Grade changed between windows",
	grade_unavailable: "Grade unavailable",
	pace_pattern_changed: "Pace changed substantially between windows",
	timer_or_stream_unavailable: "Timer or stream unavailable",
};
type Datum = AerobicReport["recent"][number];
type Run = AerobicReport["runs"][number];
const describe = (point: Datum, period: string) =>
	`${point.day} · ${point.title} · ${period} · ${pace(point.window?.pace_s_km ?? null)} · ${bpm(point.window?.hr ?? null)}`;

function EfficiencyView({ report }: { report: AerobicReport }) {
	const [selected, setSelected] = useState("");
	const hr = report.axis === "hr";
	const periods = [
		{ key: "Previous", items: report.previous },
		{ key: "Recent", items: report.recent },
	];
	const points = periods.flatMap((period) =>
		period.items.map((p) => ({
			...p,
			period: period.key,
		})),
	);
	const focus = points.find((p) => p.session_id === selected);
	const best = report.bands
		.filter((b) => b.change !== null)
		.toSorted(
			(a, b) =>
				Math.min(b.recent_count, b.previous_count) -
					Math.min(a.recent_count, a.previous_count) || a.first - b.first,
		)[0];
	const show = hr ? pace : bpm;
	const showInput = hr ? bpm : pace;
	return (
		<>
			<section className={styles.panel}>
				<h2 className="font-semibold">
					Comparable steady runs{" "}
					<CalculationInfo name="Aerobic efficiency">
						One steady 20-minute window per session after 15 active minutes of
						warm-up. At least 80% paired pace and heart-rate coverage in each
						half. Compare session medians within the same band, terrain and
						environment. A difference needs at least three runs in both periods
						and similar representative effort within the band. The dotted line
						fits all displayed runs together, with equal weight per run.
					</CalculationInfo>
				</h2>
				{best && best.change !== null ? (
					<div className={styles.highlight}>
						<p className="font-semibold">
							{show(best.previous_value)} → {show(best.recent_value)}
						</p>
						<p>
							{hr
								? `${Math.abs(best.change).toFixed(1)} s/km ${best.change < 0 ? "faster" : best.change > 0 ? "slower" : "difference"}`
								: signed(best.change, "bpm")}{" "}
							· {showInput(best.first)} to under {showInput(best.end)}
						</p>
						<p className={styles.muted}>
							{best.previous_count} previous runs · {best.recent_count} recent
							runs
						</p>
					</div>
				) : (
					<p>
						Too few runs at comparable effort for a period difference. Available
						observations appear below.
					</p>
				)}
				<Scatter
					data={points.flatMap((p) => {
						const x = hr ? p.window?.hr : p.window?.pace_s_km,
							y = hr ? p.window?.pace_s_km : p.window?.hr;
						return x == null || y == null
							? []
							: [
									{
										id: p.session_id,
										at: [x, y],
										label: describe(p, p.period),
										day: p.day,
									},
								];
					})}
					curves={report.curves}
					dateRange={[report.periods.previous_first, report.periods.through]}
					xLabel={hr ? "Heart rate (bpm)" : "Pace (min/km)"}
					yLabel={hr ? "Pace (min/km) · Faster ↑" : "Heart rate (bpm)"}
					formatX={(v) => (hr ? v.toFixed(0) : duration(v))}
					formatY={(v) => (hr ? duration(v) : v.toFixed(0))}
					fasterUp={hr}
					selected={selected}
					onSelect={setSelected}
				/>
				{report.curves.length === 0 && (
					<p className={styles.muted}>
						The continuous comparison needs overlapping HR or pace support and
						lower error than the bands on held-out runs.
					</p>
				)}
				{points.length > 0 && (
					<label className={styles.label}>
						Inspect steady run
						<select
							className={field}
							value={focus?.session_id ?? ""}
							onChange={(e) => setSelected(e.target.value)}
						>
							<option value="">Choose an observation</option>
							{points.map((p) => (
								<option key={p.session_id} value={p.session_id}>
									{describe(p, p.period)}
								</option>
							))}
						</select>
					</label>
				)}

				{focus && (
					<div className={styles.highlight} role="status">
						<a className={styles.link} href={activity(focus.id)}>
							{describe(focus, focus.period)}
						</a>
						{focus.window && (
							<p>
								{duration(focus.window.first)}–{duration(focus.window.end)}{" "}
								elapsed · {minutes(focus.window.paired_s)} paired · Selection{" "}
								{focus.selection}
							</p>
						)}
						{focus.override_revision !== null && (
							<p>
								Includes athlete treadmill pace override revision{" "}
								{focus.override_revision}. Other intervals use recorded pace.
							</p>
						)}
					</div>
				)}
			</section>
			<section className={styles.panel}>
				<h2 className="font-semibold">Period benchmarks</h2>
				{report.bands.length > 0 ? (
					<div className={styles.tableFrame}>
						<table className={table} aria-label="Efficiency benchmarks">
							<thead>
								<tr>
									{["Band", "Previous", "Recent", "Change"].map((h) => (
										<th className={styles.cell} key={h}>
											{h}
										</th>
									))}
								</tr>
							</thead>
							<tbody>
								{report.bands.map((b) => {
									const cell = (
										value: number | null,
										input: number | null,
										count: number,
										range: [number, number] | null,
									) =>
										value === null ? (
											"Unavailable"
										) : (
											<>
												{show(value)}{" "}
												<span className={styles.muted}>
													at {showInput(input)} · {count}{" "}
													{count === 1 ? "run" : "runs"}
												</span>
												{range && count > 1 && (
													<span className={`block ${styles.muted}`}>
														Observed {show(range[0])} to {show(range[1])}
													</span>
												)}
											</>
										);
									return (
										<tr key={b.first}>
											<th scope="row" className={styles.cell}>
												{showInput(b.first)} to under {showInput(b.end)}
											</th>
											<td className={styles.cell}>
												{cell(
													b.previous_value,
													b.previous_input,
													b.previous_count,
													b.previous_range,
												)}
											</td>
											<td className={styles.cell}>
												{cell(
													b.recent_value,
													b.recent_input,
													b.recent_count,
													b.recent_range,
												)}
											</td>
											<td className={styles.cell}>
												{b.change === null
													? b.reason === "different_typical_effort"
														? "Typical effort differs"
														: "Too few runs"
													: signed(b.change, hr ? "s/km" : "bpm")}
											</td>
										</tr>
									);
								})}
							</tbody>
						</table>
					</div>
				) : (
					<p>No steady runs in this environment and terrain selection.</p>
				)}
				<p className={styles.muted}>
					{report.previous.length} previous · {report.recent.length} recent ·{" "}
					{report.other_terrain} in other terrain groups
				</p>
				{Object.keys(report.excluded).length > 0 && (
					<details>
						<summary>Why runs were excluded</summary>
						<ul className={styles.muted}>
							{Object.entries(report.excluded).map(([reason, count]) => (
								<li key={reason}>
									{reasons[reason] ?? reason} · {count}
								</li>
							))}
						</ul>
					</details>
				)}
			</section>
		</>
	);
}

function RunTrace({ run }: { run: Run }) {
	const id = run.id,
		recording = run.recording_id;
	const data = useRequest(
		useCallback(
			(signal) =>
				recording
					? getAerobicTrace(id, recording, signal)
					: Promise.resolve(null),
			[id, recording],
		),
	);
	if (!recording)
		return (
			<p className={styles.muted}>
				A source recording for steady windows is unavailable.
			</p>
		);
	if (data.phase === "loading")
		return <p role="status">Loading paired-window evidence…</p>;
	if (data.phase === "failed" || !data.data)
		return <p role="status">Source trace unavailable.</p>;
	const trace = data.data,
		shades = [run.drift.early, run.drift.late].filter((w) => w !== null);
	return (
		<div className="space-y-3">
			<a className={styles.link} href={activity(trace.recording_id)}>
				Open source recording
			</a>
			<p className={styles.muted}>
				Selection {trace.selection} · Shading shows early and late windows.
				Blanks indicate missing or paused time. Traces use short display
				averages.
			</p>
			<Signal
				windows={trace.windows.map((w) => ({ ...w, value: w.pace }))}
				shades={shades}
				label="Pace (min/km) · Faster ↑"
				format={duration}
				fasterUp
			/>
			<Signal
				windows={trace.windows.map((w) => ({ ...w, value: w.hr }))}
				shades={shades}
				label="Heart rate (bpm)"
				format={(v) => v.toFixed(0)}
			/>
			{trace.gaps.length > 0 && (
				<p className={styles.muted}>
					{trace.gaps.length} recording breaks or pauses
				</p>
			)}
			{trace.phases.length > 0 && (
				<p className={styles.muted}>
					{trace.phases
						.map((w) => `${w.kind} ${duration(w.first)}–${duration(w.end)}`)
						.join(" · ")}
				</p>
			)}
			{trace.rpe !== null && <p>RPE {trace.rpe}/10</p>}
			{trace.garmin_note && (
				<p className="whitespace-pre-wrap">Garmin note · {trace.garmin_note}</p>
			)}
			{trace.note && (
				<p className="whitespace-pre-wrap">Local note · {trace.note}</p>
			)}
		</div>
	);
}

function median(numbers: number[]) {
	const sorted = numbers.toSorted((a, b) => a - b),
		middle = Math.floor(sorted.length / 2);
	return sorted.length % 2
		? sorted[middle]
		: (sorted[middle - 1] + sorted[middle]) / 2;
}

function DurabilityView({ report }: { report: AerobicReport }) {
	const [id, setId] = useState("");
	const runs = report.runs;
	const recent = runs.filter((r) => r.day >= report.periods.recent_first);
	const focus =
		runs.find((r) => r.id === id) ??
		recent.find((r) => r.drift.percent !== null) ??
		recent[0] ??
		runs[0];
	const matched = focus
		? runs.filter((r) => report.matches[focus.id]?.includes(r.id))
		: [];
	const driftValues = matched.flatMap((r) =>
		r.drift.percent === null ? [] : [r.drift.percent],
	);
	const a = focus?.drift.early,
		b = focus?.drift.late;
	return (
		<>
			<section className={styles.panel}>
				<h2 className="font-semibold">
					Drift by time on feet{" "}
					<CalculationInfo name="Durability">
						Drift is 100 times one minus the late-to-early ratio of speed per
						heartbeat. A positive result means less speed per heartbeat late in
						the steady effort. Grade, weather, pace, fuelling and coverage can
						affect the observation. The dotted line describes how drift varies
						with elapsed time across the displayed runs.
					</CalculationInfo>
				</h2>
				<Scatter
					data={runs.flatMap((r) =>
						r.drift.percent === null || r.late_elapsed_s === null
							? []
							: [
									{
										id: r.id,
										at: [r.late_elapsed_s / 60, r.drift.percent],
										day: r.day,
										label: `${r.day} · ${r.title} · ${driftText(r.drift.percent)} drift`,
									},
								],
					)}
					dateRange={[report.periods.previous_first, report.periods.through]}
					xLabel="Elapsed time at end of late window (min)"
					yLabel="Pace–HR drift (%)"
					includeZero
					selected={focus?.id ?? ""}
					onSelect={setId}
				/>
				{focus && (
					<label className={styles.label}>
						Long run
						<select
							className={field}
							value={focus.id}
							onChange={(e) => setId(e.target.value)}
						>
							{runs.map((r) => (
								<option key={r.id} value={r.id}>
									{r.day} · {r.title} · {driftText(r.drift.percent)}
								</option>
							))}
						</select>
					</label>
				)}
				<p className={styles.muted}>
					{runs.length} long runs in these periods ·{" "}
					{runs.filter((r) => r.drift.percent === null).length} without a drift
					result
				</p>
			</section>
			{focus && (
				<section className={styles.panel}>
					<h2 className="font-semibold">
						{focus.day} · {focus.title}
					</h2>
					<a className={styles.link} href={activity(focus.id)}>
						Open activity and Long runs evidence
					</a>
					<p>
						{driftText(focus.drift.percent)} drift ·{" "}
						{focus.tags.join(" · ") || "Composition unavailable"}
						{focus.main_s !== null && ` · ${minutes(focus.main_s)} main timer`}
					</p>
					<p className={styles.muted}>
						Previous 7 days ·{" "}
						{focus.preceding_distance_m === null
							? "Recorded running distance unavailable"
							: `${(focus.preceding_distance_m / 1000).toFixed(1)} km recorded running`}
					</p>
					{[focus.drift.reason, focus.drift.qualification]
						.filter(Boolean)
						.map((r) => (
							<p className={styles.muted} key={r}>
								{reasons[r ?? ""] ?? r}
							</p>
						))}
					{a && b && (
						<div className={styles.tableFrame}>
							<table
								aria-label="Early and late durability windows"
								className={table}
							>
								<thead>
									<tr>
										{["Measure", "Early window", "Late window", "Change"].map(
											(h) => (
												<th key={h} className={styles.cell}>
													{h}
												</th>
											),
										)}
									</tr>
								</thead>
								<tbody>
									<tr>
										<th scope="row" className={styles.cell}>
											Recording offsets
										</th>
										<td className={styles.cell}>
											{duration(a.first)}–{duration(a.end)}
										</td>
										<td className={styles.cell}>
											{duration(b.first)}–{duration(b.end)}
										</td>
										<td className={styles.cell}>—</td>
									</tr>
									<tr>
										<th scope="row" className={styles.cell}>
											Active window
										</th>
										<td className={styles.cell}>{minutes(a.end - a.first)}</td>
										<td className={styles.cell}>{minutes(b.end - b.first)}</td>
										<td className={styles.cell}>—</td>
									</tr>
									<tr>
										<th scope="row" className={styles.cell}>
											Paired coverage
										</th>
										<td className={styles.cell}>{minutes(a.paired_s)}</td>
										<td className={styles.cell}>{minutes(b.paired_s)}</td>
										<td className={styles.cell}>—</td>
									</tr>
									<tr>
										<th scope="row" className={styles.cell}>
											Pace
										</th>
										<td className={styles.cell}>{pace(a.pace_s_km)}</td>
										<td className={styles.cell}>{pace(b.pace_s_km)}</td>
										<td className={styles.cell}>
											{a.pace_s_km !== null && b.pace_s_km !== null
												? signed(b.pace_s_km - a.pace_s_km, "s/km")
												: "—"}
										</td>
									</tr>
									<tr>
										<th scope="row" className={styles.cell}>
											Heart rate
										</th>
										<td className={styles.cell}>{bpm(a.hr)}</td>
										<td className={styles.cell}>{bpm(b.hr)}</td>
										<td className={styles.cell}>
											{a.hr !== null && b.hr !== null
												? signed(b.hr - a.hr, "bpm")
												: "—"}
										</td>
									</tr>
								</tbody>
							</table>
						</div>
					)}
					{focus.drift.hr_change_at_similar_pace !== null && (
						<p>
							HR change at similar pace ·{" "}
							{signed(focus.drift.hr_change_at_similar_pace, "bpm")}
						</p>
					)}
					{focus.drift.pace_change_at_similar_hr !== null && (
						<p>
							Pace change at similar HR ·{" "}
							{signed(focus.drift.pace_change_at_similar_hr, "s/km")}
						</p>
					)}
					<RunTrace run={focus} />
					<h3 className="font-semibold">Comparable earlier long runs</h3>
					{matched.length > 0 ? (
						<>
							<p>
								Median drift {driftText(median(driftValues))} · Observed range{" "}
								{driftText(Math.min(...driftValues))} to{" "}
								{driftText(Math.max(...driftValues))} · {matched.length}{" "}
								{matched.length === 1 ? "run" : "runs"}
							</p>
							<ul className={styles.muted}>
								{matched.map((r) => (
									<li key={r.id}>
										<button
											className={styles.link}
											type="button"
											onClick={() => setId(r.id)}
										>
											{r.day} · {r.title}
										</button>{" "}
										· {driftText(r.drift.percent)}
									</li>
								))}
							</ul>
						</>
					) : (
						<p>No earlier close matches in these periods.</p>
					)}
					<p className={styles.muted}>
						Matching uses steady duration, early pace and HR, late-window
						position, terrain, environment and composition. Weather and fuelling
						are context.
					</p>
				</section>
			)}
		</>
	);
}

export default function AerobicEfficiency() {
	const [view, setView] = useState("progress");
	const [through, setThrough] = useState(() => localDate(new Date()));
	const [days, setDays] = useState("56");
	const [environment, setEnvironment] = useState("outdoor");
	const [terrain, setTerrain] = useState("lower_climbing");
	const [axis, setAxis] = useState("hr");
	const [corrected, setCorrected] = useState(false);
	const [durationBand, setDurationBand] = useState("");
	const [retry, setRetry] = useState(0);
	const data = useRequest(
		useCallback(
			(signal) => {
				void retry;
				const query = new URLSearchParams({
					view,
					through,
					days,
					environment,
					terrain,
					axis,
					corrected: String(corrected),
					timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
				});
				if (view === "progress" && durationBand)
					query.set("duration", durationBand);
				return getAerobicReport(query, signal);
			},
			[
				view,
				through,
				days,
				environment,
				terrain,
				axis,
				corrected,
				durationBand,
				retry,
			],
		),
	);
	return (
		<div className="space-y-5">
			<header className="space-y-2">
				<a href="/training" className={styles.link}>
					← Training
				</a>
				<h1 className="text-3xl font-semibold tracking-tight">
					Aerobic efficiency and durability
				</h1>
				<p className={styles.muted}>
					Compare running pace and heart rate under similar recorded conditions.
				</p>
			</header>
			<div className={styles.controls}>
				<fieldset className={styles.label}>
					<legend className="mb-1">View</legend>
					<div className={styles.viewToggle}>
						{(["Progress", "Efficiency", "Durability"] as const).map(
							(label) => {
								const value = label.toLowerCase();
								return (
									<button
										key={value}
										type="button"
										aria-pressed={view === value}
										className={styles.viewButton}
										onClick={() => setView(value)}
									>
										{label}
									</button>
								);
							},
						)}
					</div>
				</fieldset>
				<label className={styles.label}>
					Through
					<input
						type="date"
						className={field}
						max={localDate(new Date())}
						value={through}
						onChange={(e) => {
							if (e.target.value && e.target.validity.valid)
								setThrough(e.target.value);
						}}
					/>
				</label>
				<label className={styles.label}>
					Days per period
					<select
						className={field}
						value={days}
						onChange={(e) => setDays(e.target.value)}
					>
						{[28, 56, 84].map((n) => (
							<option key={n} value={n}>
								{n}
							</option>
						))}
					</select>
				</label>
				<label className={styles.label}>
					Environment
					<select
						className={field}
						value={environment}
						onChange={(e) => setEnvironment(e.target.value)}
					>
						<option value="outdoor">Outdoor</option>
						<option value="treadmill">Treadmill</option>
					</select>
				</label>
				{view !== "durability" && (
					<>
						{environment === "outdoor" && (
							<label className={styles.label}>
								Terrain
								<select
									className={field}
									value={terrain}
									onChange={(e) => setTerrain(e.target.value)}
								>
									<option value="lower_climbing">Lower climbing</option>
									<option value="rolling">Rolling terrain</option>
									<option value="unknown">Grade unavailable</option>
								</select>
							</label>
						)}
						{environment === "treadmill" && (
							<label className={styles.label}>
								{view === "progress" ? "Efficiency pace source" : "Pace source"}
								<select
									className={field}
									value={corrected ? "override" : "recorded"}
									onChange={(e) => setCorrected(e.target.value === "override")}
								>
									<option value="recorded">Recorded pace</option>
									<option value="override">Athlete overrides</option>
								</select>
							</label>
						)}
						{view === "efficiency" && (
							<label className={styles.label}>
								Compare
								<select
									className={field}
									value={axis}
									onChange={(e) => setAxis(e.target.value)}
								>
									<option value="hr">Pace at similar HR</option>
									<option value="pace">HR at similar pace</option>
								</select>
							</label>
						)}
					</>
				)}
			</div>
			{data.phase === "loading" && (
				<p role="status">Loading Garmin evidence…</p>
			)}
			{data.phase === "failed" && (
				<p role="status">
					Aerobic report unavailable.{" "}
					<button
						className={action}
						type="button"
						onClick={() => setRetry((n) => n + 1)}
					>
						Retry
					</button>
				</p>
			)}
			{data.phase === "ready" && (
				<>
					<p className={styles.muted}>
						Previous from {data.data.periods.previous_first} · Recent from{" "}
						{data.data.periods.recent_first} through {data.data.periods.through}{" "}
						· {data.data.version}
					</p>
					<p className={styles.muted}>
						Observed pace and HR depend on conditions and sensor coverage.
						Weather and fuelling are not adjusted. Treadmill grade may be
						unknown.
					</p>
					{view === "progress" && data.data.progress && (
						<AerobicProgress
							progress={data.data.progress}
							periods={data.data.periods}
							durationBand={durationBand}
							onDurationBand={setDurationBand}
						/>
					)}
					{view === "efficiency" && <EfficiencyView report={data.data} />}
					{view === "durability" && <DurabilityView report={data.data} />}
					{data.data.milestones.length > 0 && (
						<section className={styles.panel}>
							<h2 className="font-semibold">Assessment milestones</h2>
							<ul>
								{data.data.milestones.map((r) => (
									<li key={r.id}>
										{r.day} · {r.name} · {r.protocol ?? "Protocol unspecified"}{" "}
										· revision {r.revision}
									</li>
								))}
							</ul>
							<a href="/training/assessments" className={styles.link}>
								Open Assessments
							</a>
						</section>
					)}
				</>
			)}
		</div>
	);
}
