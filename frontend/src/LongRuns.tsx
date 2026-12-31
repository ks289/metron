import { useCallback, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import {
	getLongRun,
	getLongRuns,
	type LongRunItem,
	type LongRunReport,
	saveLongRun,
} from "@/api/explorer";
import { TimeAxis } from "@/ChartAxes";
import { distance, duration, measurement } from "@/format";
import * as styles from "@/LongRuns.styles";
import { useRequest } from "@/useRequest";

const explanations: Record<string, string> = {
	athlete_included: "Included by you",
	intended_long_run: "Long-run purpose",
	distance_over_20km: "Main work over 20 km",
	time_at_least_two_hours: "At least two hours of main work",
	relative_to_prior_training: "Long relative to the preceding 84 days",
	environment_unknown: "Environment unknown or mixed",
	different_environment: "Different environments",
	different_duration: "Different active duration",
	composition_unknown: "Composition evidence is limited",
	different_composition: "Different composition",
	different_reference: "Different zone references",
	different_work_blocks: "Different work blocks",
	structured_or_race_effort: "Structured pacing or race effort",
	timer_or_stream_unavailable: "Timer or sample data unavailable",
	no_comparable_steady_windows:
		"Two uninterrupted steady windows were unavailable",
	insufficient_paired_coverage:
		"Insufficient paired pace and heart-rate coverage",
	grade_changed: "Grade differed across the selected windows",
	pace_pattern_changed: "Pace differed substantially across the windows",
	grade_unavailable: "Grade coverage is unavailable",
};
const activity = (id: string) => `/activities/${id}`;
const explain = (reason: string) => explanations[reason] ?? reason;
const pace = (value: number | null) =>
	value === null ? "Unavailable" : `${duration(value)}/km`;
const amount = (value: number | null) =>
	value === null
		? "Unavailable"
		: value.toLocaleString(undefined, { maximumFractionDigits: 1 });
const change = (value: number, unit: string) =>
	`${value > 0 ? "+" : ""}${value.toFixed(1)}${unit}`;

function RunLabel({ item }: { item: LongRunItem }) {
	return (
		<>
			<a className={styles.link} href={activity(item.id)}>
				{item.title}
			</a>
			<p className={styles.muted}>
				{item.tags.join(" · ") || "Composition unavailable"}
				{item.race && " · Race or time trial"}
			</p>
		</>
	);
}

export function LongRuns({
	asOf,
	timezone,
}: {
	asOf: string;
	timezone: string;
}) {
	const [races, setRaces] = useState(false);
	const [tag, setTag] = useState("");
	const [offset, setOffset] = useState(0);
	const [retry, setRetry] = useState(0);
	const load = useCallback(
		(signal: AbortSignal) => {
			void retry;
			return getLongRuns(
				{
					as_of: asOf,
					timezone,
					include_races: String(races),
					tag,
					offset: String(offset),
				},
				signal,
			);
		},
		[asOf, timezone, races, tag, offset, retry],
	);
	const result = useRequest(load);
	const [tags, setTags] = useState<string[]>([]);
	if (result.phase === "ready" && result.data.tags.join("|") !== tags.join("|"))
		setTags(result.data.tags);
	return (
		<section className={styles.panel} aria-labelledby="long-runs">
			<h2 className="text-xl font-semibold" id="long-runs">
				Long runs
			</h2>
			<div className="flex flex-wrap items-center gap-4 text-sm">
				<label className="grid gap-1">
					Composition
					<select
						className={field}
						value={tag}
						onChange={(e) => {
							setTag(e.target.value);
							setOffset(0);
						}}
					>
						<option value="">All types</option>
						{[...new Set([...tags, ...(tag ? [tag] : [])])].map((t) => (
							<option key={t}>{t}</option>
						))}
					</select>
				</label>
				<label className="flex items-center gap-2">
					<input
						type="checkbox"
						checked={races}
						onChange={(e) => {
							setRaces(e.target.checked);
							setTag("");
							setOffset(0);
						}}
					/>
					Include races and time trials
				</label>
			</div>
			{result.phase === "loading" && (
				<p role="status">Finding and analysing long runs…</p>
			)}
			{result.phase === "failed" && (
				<button
					className={action}
					type="button"
					onClick={() => setRetry((n) => n + 1)}
				>
					Long runs unavailable. Retry
				</button>
			)}
			{result.phase === "ready" && (
				<>
					<p className={styles.muted}>
						{result.data.total} long runs through {asOf}
					</p>
					{result.data.items.length > 0 && (
						<div className="overflow-x-auto">
							<table className={table} aria-label="Long-run archive">
								<thead>
									<tr>
										{[
											"Run",
											"Main distance",
											"Main time",
											"Quality work",
											"RPE load",
											"TRIMP",
											"Qualification",
										].map((value) => (
											<th scope="col" className={cell} key={value}>
												{value}
											</th>
										))}
									</tr>
								</thead>
								<tbody>
									{result.data.items.map((item) => (
										<tr key={item.id}>
											<th scope="row" className={cell}>
												<RunLabel item={item} />
											</th>
											<td className={cell}>{distance(item.main_distance_m)}</td>
											<td className={cell}>{duration(item.main_timer_s)}</td>
											<td className={cell}>{duration(item.quality_s)}</td>
											<td className={cell}>
												{amount(item.rpe_load)}
												{item.rpe_load !== null &&
													!item.rpe_complete &&
													" (partial)"}
											</td>
											<td className={cell}>
												{amount(item.trimp)}
												{item.trimp !== null &&
													!item.trimp_complete &&
													" (partial)"}
											</td>
											<td className={cell}>
												{item.reasons.map(explain).join(" · ")}
											</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					)}
					{(offset > 0 || offset + 25 < result.data.total) && (
						<div className="flex gap-2">
							<button
								className={action}
								type="button"
								disabled={offset === 0}
								onClick={() => setOffset((v) => v - 25)}
							>
								Previous runs
							</button>
							<button
								className={action}
								type="button"
								disabled={offset + 25 >= result.data.total}
								onClick={() => setOffset((v) => v + 25)}
							>
								Next runs
							</button>
						</div>
					)}
				</>
			)}
		</section>
	);
}

function Membership({ item, saved }: { item: LongRunItem; saved: () => void }) {
	const [choice, setChoice] = useState(item.review?.choice ?? "long_run_auto");
	const [note, setNote] = useState(item.review?.note ?? "");
	const [state, setState] = useState("idle");
	return (
		<details>
			<summary className={styles.details}>Review long-run membership</summary>
			<form
				className="mt-2 flex flex-wrap items-end gap-2"
				onSubmit={async (e) => {
					e.preventDefault();
					setState("saving");
					try {
						await saveLongRun(
							item.id,
							choice === "long_run_auto"
								? null
								: choice === "long_run_included",
							note || null,
							item.review?.revision ?? 0,
						);
						saved();
					} catch {
						setState("failed");
					}
				}}
			>
				<label className="grid gap-1 text-sm">
					Membership
					<select
						className={field}
						value={choice}
						onChange={(e) => setChoice(e.target.value)}
					>
						<option value="long_run_auto">Use qualification rules</option>
						<option value="long_run_included">Include as long run</option>
						<option value="long_run_excluded">Exclude from long runs</option>
					</select>
				</label>
				<label className="grid gap-1 text-sm">
					Note
					<input
						className={field}
						value={note}
						maxLength={500}
						onChange={(e) => setNote(e.target.value)}
					/>
				</label>
				<button className={action} type="submit" disabled={state === "saving"}>
					Save membership
				</button>
				{state === "failed" && (
					<p role="alert">
						Couldn’t save membership. Reopen to refresh the review.
					</p>
				)}
			</form>
		</details>
	);
}

function Measurements({ run }: { run: LongRunReport["run"] }) {
	const { drift, late, item } = run;
	const blocks = new Map<string, typeof run.blocks>();
	for (const b of run.blocks)
		blocks.set(b.recording_id, [...(blocks.get(b.recording_id) ?? []), b]);
	return (
		<>
			<p>
				{distance(item.main_distance_m)} · {duration(item.main_timer_s)} main
				work · {item.environment}
			</p>
			<p className={styles.muted}>
				Whole session · {distance(item.whole_distance_m)} ·{" "}
				{duration(item.whole_timer_s)}
			</p>
			<p className={styles.muted}>
				Covered main work · {duration(item.pace_covered_s)} pace ·{" "}
				{duration(item.hr_covered_s)} HR
			</p>
			<p className={styles.muted}>
				Quality work · {duration(item.quality_s)} · {distance(item.quality_m)}
				{run.pace_revision !== null && ` · pace zone v${run.pace_revision}`}
			</p>
			{run.marathon_revision !== null && (
				<p className={styles.muted}>
					Marathon-pace work · {duration(item.marathon_s)} ·{" "}
					{duration(item.late_marathon_s)} in late work · reference v
					{run.marathon_revision}
					{run.marathon_band && ` · ${run.marathon_band.map(pace).join("–")}`}
				</p>
			)}
			{blocks.size > 0 && (
				<details>
					<summary className={styles.details}>Main-work structure</summary>
					{[...blocks].map(([id, parts]) => {
						const end = Math.max(1, ...parts.map((b) => b.end));
						return (
							<div className="mt-3" key={id}>
								<a href={activity(id)} className={styles.link}>
									Source recording
								</a>
								<div className={styles.timeline} aria-hidden="true">
									{parts.map((b) => (
										<span
											key={`${b.first}-${b.end}-${b.kind}`}
											className={`${styles.block} ${styles.roles[b.kind] ?? "bg-line"}`}
											style={{
												left: `${(100 * b.first) / end}%`,
												width: `${(100 * (b.end - b.first)) / end}%`,
											}}
										/>
									))}
								</div>
								<TimeAxis end={end} />
								<ul className={styles.muted}>
									{parts.map((b) => (
										<li key={`${b.first}-${b.end}-${b.kind}`}>
											{b.kind.replaceAll("_", " ")} · {duration(b.first)}–
											{duration(b.end)}
											{b.pace_s_km !== null && ` · ${pace(b.pace_s_km)}`}
										</li>
									))}
								</ul>
							</div>
						);
					})}
				</details>
			)}
			<h3 className="font-semibold">Steady-effort drift</h3>
			{run.drift_recording && drift.early && (
				<a className={styles.link} href={activity(run.drift_recording)}>
					Drift source recording
				</a>
			)}
			{drift.percent !== null ? (
				<p>
					{change(drift.percent, "%")} speed per bpm loss · positive means lower
					late speed per bpm
				</p>
			) : (
				<p className={styles.muted}>{explain(drift.reason ?? "Unavailable")}</p>
			)}
			{drift.qualification && (
				<p className={styles.muted}>{explain(drift.qualification)}</p>
			)}
			<dl className={styles.list}>
				{[
					["Early", drift.early],
					["Late", drift.late],
				].map(
					([label, w]) =>
						typeof label === "string" &&
						w &&
						typeof w === "object" && (
							<div className={styles.item} key={label}>
								<dt>
									{label} · {duration(w.first)}–{duration(w.end)}
								</dt>
								<dd className={styles.muted}>
									{pace(w.pace_s_km)} · {measurement(w.hr, "bpm")} ·{" "}
									{duration(w.paired_s)} paired
								</dd>
							</div>
						),
				)}
			</dl>
			{drift.pace_fade_s_km !== null && (
				<p className={styles.muted}>
					Late pace change · {change(drift.pace_fade_s_km, " s/km")}
				</p>
			)}
			{drift.pace_change_at_similar_hr !== null && (
				<p className={styles.muted}>
					Pace change at similar HR ·{" "}
					{change(drift.pace_change_at_similar_hr, " s/km")}
				</p>
			)}
			{drift.hr_change_at_similar_pace !== null && (
				<p className={styles.muted}>
					HR change at similar pace ·{" "}
					{change(drift.hr_change_at_similar_pace, " bpm")}
				</p>
			)}
			{late && (
				<p className={styles.muted}>
					Observed final block · {duration(late.first)}–{duration(late.end)} ·{" "}
					{pace(late.moving_pace_s_km)} · {measurement(late.hr, "bpm")}
					{run.late_recording && (
						<>
							{" "}
							·{" "}
							<a className={styles.link} href={activity(run.late_recording)}>
								Source
							</a>
						</>
					)}
				</p>
			)}
		</>
	);
}

function LongRunResult({ id, timezone }: { id: string; timezone: string }) {
	const [revision, setRevision] = useState(0);
	const load = useCallback(
		(signal: AbortSignal) => {
			void revision;
			return getLongRun(id, timezone, signal);
		},
		[id, timezone, revision],
	);
	const state = useRequest(load);
	const reload = () => setRevision((v) => v + 1);
	if (state.phase === "loading")
		return <p role="status">Analysing long-run evidence…</p>;
	if (state.phase === "failed")
		return (
			<button className={action} type="button" onClick={reload}>
				Long-run evidence unavailable. Retry
			</button>
		);
	const report = state.data;
	const item = report.run.item;
	return (
		<div className="space-y-3 pt-3">
			<p>
				{item.reasons.length
					? item.reasons.map(explain).join(" · ")
					: "Outside the current long-run selection"}
				{item.race && " · Race or time trial"}
			</p>
			<Membership item={item} saved={reload} />
			{item.reasons.length > 0 && (
				<>
					<Measurements run={report.run} />
					<h3 className="font-semibold">Preceding load</h3>
					<ul className={styles.muted}>
						{[report.preceding_7, report.preceding_28].map((window) => (
							<li key={window.distance.first}>
								<a
									className={styles.link}
									href={`/?${new URLSearchParams({ first: window.distance.first, last: window.distance.through })}`}
								>
									{window.distance.first} to {window.distance.through}
								</a>{" "}
								· {distance(window.distance.value)} (
								{window.distance.complete_days}/{window.distance.days} covered
								days) · RPE load {amount(window.rpe.value)} (
								{window.rpe.complete_days}/{window.rpe.days}) · TRIMP{" "}
								{amount(window.trimp.value)} ({window.trimp.complete_days}/
								{window.trimp.days})
							</li>
						))}
					</ul>
					<p className={styles.muted}>
						Session load · RPE {amount(report.session_rpe_load)}
						{report.session_rpe_load !== null &&
							!report.session_rpe_complete &&
							" (partial)"}{" "}
						· TRIMP {amount(report.session_trimp)}
						{report.session_trimp !== null &&
							!report.session_trimp_complete &&
							" (partial)"}
						{report.week_distance_share !== null &&
							` · ${(100 * report.week_distance_share).toFixed(1)}% of verified weekly distance`}
					</p>
					<h3 className="font-semibold">Similar long runs</h3>
					{report.close.length > 0 ? (
						<ul className={styles.list}>
							{report.close.map((m) => (
								<li className={styles.item} key={m.workout.id}>
									<RunLabel item={m.workout} />
									<p>
										{distance(m.workout.main_distance_m)} ·{" "}
										{duration(m.workout.main_timer_s)}
										{m.drift_pct !== null &&
											` · ${change(m.drift_pct, "%")} drift`}
									</p>
								</li>
							))}
						</ul>
					) : (
						<p className={styles.muted}>No earlier close matches.</p>
					)}
					{report.qualified.length > 0 && (
						<details>
							<summary className={styles.details}>
								Other long runs ({report.qualified.length})
							</summary>
							<ul className={`mt-2 ${styles.list}`}>
								{report.qualified.map((m) => (
									<li className={styles.item} key={m.workout.id}>
										<RunLabel item={m.workout} />
										<p className={styles.muted}>
											{m.differences.map(explain).join(" · ")}
										</p>
									</li>
								))}
							</ul>
						</details>
					)}
				</>
			)}
		</div>
	);
}

export function LongRunEvidence({ id }: { id: string }) {
	const [open, setOpen] = useState(false);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	return (
		<details
			className={styles.panel}
			onToggle={(event) => setOpen(event.currentTarget.open)}
		>
			<summary className={styles.details}>Long-run evidence</summary>
			{open && <LongRunResult id={id} timezone={timezone} />}
		</details>
	);
}
