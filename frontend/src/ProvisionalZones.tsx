import { useCallback, useState } from "react";
import { action, cell, table } from "@/App.styles";
import {
	getProvisionalPreview,
	type PeriodMethod,
	type ProvisionalPreview,
	type ReanalysisPeriod,
	type ZoneReanalysis,
} from "@/api/explorer";
import { distance, duration, measurement } from "@/format";
import * as styles from "@/Intensity.styles";
import { useRequest } from "@/useRequest";
import { boundaryText, unitFor, zones, zoneValue } from "@/zoneFormat";

type Signal = "pace" | "hr";
type Axis = ProvisionalPreview["pace"];
type Reference = NonNullable<Axis["lt1"]>;
const domain = ["Below LT1", "LT1 to below LT2", "LT2 and above"];
const percent = (fraction: number) => `${(fraction * 100).toFixed(1)}%`;
const valueText = (value: number, signal: Signal) =>
	zoneValue(Math.round(value), signal);
const exclusions: Record<string, string> = {
	race_recording: "Race recording counted through its result",
	no_steady_window: "No qualifying sustained window",
	no_timer_events: "Missing timer events",
	ambiguous_timer_events: "Ambiguous timer events",
	timer_summary_mismatch: "Timer duration mismatch",
};
const referenceNames: Record<string, string> = {
	faster_steady_training_band: "Faster steady running",
	riegel_60_minute_equivalence: "60-minute race equivalents",
	sustained_near_aerobic_pace: "HR in sustained aerobic efforts",
	sustained_near_race_pace: "HR in sustained efforts near race-reference pace",
};

function Boundary({
	reference,
	label,
	signal,
}: {
	reference: Reference;
	label: string;
	signal: Signal;
}) {
	const range = reference.range;
	return (
		<div className="space-y-2 rounded-lg bg-panel p-3">
			<p className="text-xs font-medium text-muted">
				{label} · {referenceNames[reference.method]}
			</p>
			{range ? (
				<p className="text-lg font-semibold tabular-nums">
					{valueText(range[0], signal)}–{valueText(range[1], signal)}{" "}
					<span className="text-sm font-normal">{unitFor(signal)}</span>
				</p>
			) : (
				<p className="text-sm font-semibold">
					{reference.centre === null
						? "Waiting for comparable evidence"
						: `${valueText(reference.centre, signal)} ${unitFor(signal)} benchmark · range unavailable`}
				</p>
			)}
			{range && reference.centre !== null && (
				<p className={styles.small}>
					Preview uses {valueText(reference.centre, signal)} {unitFor(signal)}
				</p>
			)}
			<p className={styles.small}>{reference.note}</p>
			{reference.stats && (
				<p className={styles.small}>
					{reference.stats.observations} inputs ·{" "}
					{reference.stats.effective_count.toFixed(1)} weighted equivalent ·
					latest {reference.stats.latest} ·{" "}
					{percent(reference.stats.older_share)} weight older than 180 days
				</p>
			)}
			{reference.examples.length > 0 && (
				<details className="text-sm">
					<summary className="cursor-pointer font-medium text-accent">
						Source workouts
					</summary>
					<ul className="mt-2 space-y-2">
						{reference.examples.map((e) => (
							<li key={e.activity_id} className={styles.small}>
								<a
									className="text-accent underline"
									href={`/activities/${e.activity_id}`}
								>
									{e.day} ·{" "}
									{new Date(e.start_at).toLocaleTimeString(undefined, {
										hour: "2-digit",
										minute: "2-digit",
									})}
								</a>
								{" · "}
								{duration(e.seconds)} · {valueText(e.pace_s_km, "pace")} /km ·{" "}
								{measurement(e.hr_bpm, "bpm")}
								{" · "}HR {duration(e.hr_covered_s)} covered
								{e.indoor === null && " · Environment unknown"}
							</li>
						))}
					</ul>
				</details>
			)}
		</div>
	);
}

function AxisPreview({
	axis,
	signal,
	active,
}: {
	axis: Axis;
	signal: Signal;
	active: number;
}) {
	const distribution = axis.distribution;
	const total = axis.observed_seconds;
	return (
		<div className={styles.panel}>
			<div className="flex flex-wrap items-center justify-between gap-2">
				<h3 className="text-lg font-semibold">{zones[signal]}</h3>
				<span className="rounded-full bg-panel px-2 py-1 text-xs font-medium text-muted">
					{axis.status === "approved"
						? "Approved"
						: axis.status === "provisional"
							? "Provisional"
							: "Partial evidence"}
				</span>
			</div>
			{axis.approved ? (
				<p className={`mt-3 ${styles.small}`}>
					{boundaryText(axis.approved)} · v{axis.approved.revision} from{" "}
					{axis.approved.effective_day}.{" "}
					<a className="text-accent underline" href="/training/zones">
						Zone settings
					</a>
				</p>
			) : (
				<div className="mt-3 grid gap-2 sm:grid-cols-2">
					{axis.lt1 && (
						<Boundary reference={axis.lt1} label="LT1" signal={signal} />
					)}
					{axis.lt2 && (
						<Boundary reference={axis.lt2} label="LT2" signal={signal} />
					)}
				</div>
			)}
			{(!axis.approved || distribution) && (
				<>
					<p className={`mt-3 ${styles.small}`}>
						{duration(total)} of {duration(active)} verified active time covered
						in this period.
					</p>
					{distribution ? (
						<>
							<div className={`mt-3 ${styles.domainBar}`} aria-hidden="true">
								{distribution.seconds.map((seconds, index) => (
									<span
										key={domain[index]}
										className={styles.domainColors[index]}
										style={{ width: percent(seconds / total) }}
									/>
								))}
							</div>
							<table
								className={`mt-3 ${table}`}
								aria-label={`${zones[signal]} ${axis.approved ? "approved" : "provisional"} zones`}
							>
								<thead>
									<tr>
										<th className={cell} scope="col">
											Domain
										</th>
										<th className={cell} scope="col">
											Time
										</th>
										<th className={cell} scope="col">
											Share
										</th>
										{!axis.approved && (
											<th className={cell} scope="col">
												Sensitivity
											</th>
										)}
									</tr>
								</thead>
								<tbody>
									{distribution.seconds.map((seconds, index) => (
										<tr key={domain[index]}>
											<th className={cell} scope="row">
												{domain[index]}
											</th>
											<td className={cell}>{duration(seconds)}</td>
											<td className={cell}>{percent(seconds / total)}</td>
											{!axis.approved && (
												<td className={cell}>
													{distribution.sensitivity[index]
														.map(percent)
														.join("–")}
												</td>
											)}
										</tr>
									))}
								</tbody>
							</table>
						</>
					) : (
						<p className={`mt-2 ${styles.small}`}>
							{total === 0
								? "No covered time for this signal in the selected period."
								: "Both compatible ranges are needed to show a time-in-zone split."}
						</p>
					)}
				</>
			)}
		</div>
	);
}

export function ProvisionalZones({
	method,
	asOf,
	timezone,
	evidencePage = false,
}: {
	method: PeriodMethod;
	asOf: string;
	timezone: string;
	evidencePage?: boolean;
}) {
	const [load, setLoad] = useState(() => getProvisionalPreview);
	const result = useRequest(
		useCallback(
			(signal) => load(method, asOf, timezone, signal),
			[load, method, asOf, timezone],
		),
	);

	return (
		<section className="mb-8 space-y-3" aria-labelledby="training-zones">
			<h2 id="training-zones" className="text-xl font-semibold tracking-tight">
				{evidencePage ? "Provisional threshold ranges" : "Training zones"}
			</h2>
			{result.phase === "loading" && (
				<p role="status" className={styles.small}>
					Reviewing your training history for pace and heart-rate zones…
				</p>
			)}
			{result.phase === "failed" && (
				<div className={styles.panel}>
					<p className={styles.small}>
						Zone preview unavailable. Training totals are available separately.
					</p>
					<button
						type="button"
						className={`mt-2 ${action}`}
						onClick={() =>
							setLoad(
								() =>
									(...args: Parameters<typeof getProvisionalPreview>) =>
										getProvisionalPreview(...args),
							)
						}
					>
						Retry zone preview
					</button>
				</div>
			)}
			{result.phase === "ready" && (
				<ZoneReport value={result.data} evidencePage={evidencePage} />
			)}
			{!evidencePage && (
				<a
					className="inline-block text-sm text-accent underline"
					href={`/training/intensity?${new URLSearchParams({ method, as_of: asOf })}`}
				>
					Recording-date zone breakdown
				</a>
			)}
		</section>
	);
}

export function CurrentZoneReport({
	calendar,
	period,
}: {
	calendar: ZoneReanalysis;
	period: ReanalysisPeriod;
}) {
	const reference = calendar.reference;
	const value = {
		...reference,
		period_first: period.first,
		as_of: period.through,
		active_seconds: period.active_seconds,
		cached: calendar.cached,
		pace: { ...reference.pace, ...period.pace },
		hr: { ...reference.hr, ...period.hr },
	};
	return (
		<ZoneReport
			value={value}
			evidencePage={false}
			referenceAsOf={reference.as_of}
		/>
	);
}

function ZoneReport({
	value,
	evidencePage,
	referenceAsOf,
}: {
	value: ProvisionalPreview;
	evidencePage: boolean;
	referenceAsOf?: string;
}) {
	return (
		<>
			{referenceAsOf && (
				<p className={styles.small}>
					Current zones as of {referenceAsOf} · Recordings from{" "}
					{value.period_first} through {value.as_of}
				</p>
			)}
			{value.history_first && (
				<p className={styles.small}>
					{value.examined} recordings reviewed from {value.history_first}{" "}
					through {referenceAsOf ?? value.as_of} · {value.half_life_days}-day
					half-life.
					{!referenceAsOf &&
						` Distribution covers ${value.period_first} through ${value.as_of}.`}
				</p>
			)}
			{value.calculated_at && (
				<p className={styles.small}>
					{value.cached ? "Saved preview" : "Preview calculated"} ·{" "}
					{new Date(value.calculated_at).toLocaleString()}
				</p>
			)}
			<div className="grid gap-4 xl:grid-cols-2">
				<AxisPreview
					axis={value.pace}
					signal="pace"
					active={value.active_seconds}
				/>
				<AxisPreview
					axis={value.hr}
					signal="hr"
					active={value.active_seconds}
				/>
			</div>
			{value.pace.status !== "approved" || value.hr.status !== "approved" ? (
				<details className={`mt-3 ${styles.small}`}>
					<summary className="cursor-pointer font-medium text-accent">
						Race anchors and method
					</summary>
					<p className="mt-2">
						{value.method} · {value.steady_recordings} recordings with steady
						windows · {value.undated} undated. The share ranges show how
						changing the provisional boundaries moves the result.
					</p>
					{Object.entries(value.excluded).length > 0 && (
						<ul className="mt-2 space-y-1">
							{Object.entries(value.excluded).map(([reason, count]) => (
								<li key={reason}>
									{exclusions[reason] ?? reason} · {count}
								</li>
							))}
						</ul>
					)}
					{value.races.length > 0 && (
						<ul className="mt-2 space-y-1">
							{value.races.map((r) => (
								<li key={r.id}>
									{r.day} · {r.name} · {distance(r.distance_m)} in{" "}
									{duration(r.finish_s)} · 60-minute equivalent{" "}
									{valueText(r.pace_s_km, "pace")} /km
								</li>
							))}
						</ul>
					)}
					{!evidencePage && (
						<p className="mt-2">
							<a
								className="text-accent underline"
								href={`/training/zones/suggestions?as_of=${encodeURIComponent(referenceAsOf ?? value.as_of)}`}
							>
								Open starting-zone evidence
							</a>
						</p>
					)}
				</details>
			) : null}
		</>
	);
}
