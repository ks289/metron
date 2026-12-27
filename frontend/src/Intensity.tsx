import { useCallback, useState } from "react";
import { action, cell, table } from "@/App.styles";
import {
	ExplorerError,
	getIntensity,
	type IntensityReport,
} from "@/api/explorer";
import { duration, localDate } from "@/format";
import * as styles from "@/Intensity.styles";
import { useRequest } from "@/useRequest";
import { boundaryText, zones } from "@/zoneFormat";

const labels = ["Below LT1", "LT1 to below LT2", "LT2 and above"];
const reasons: Record<string, string> = {
	no_timer_events: "No timer events",
	ambiguous_timer_events: "Ambiguous timer events",
	timer_summary_mismatch: "Timer events disagree with the FIT summary",
	no_recording_date: "No reliable local date",
	no_pace_version: "No applicable pace zones",
	no_hr_version: "No applicable heart-rate zones",
	no_marathon_version: "No applicable marathon-pace band",
};

const percent = (share: number) => `${(share * 100).toFixed(1)}%`;

function exposureText(value: IntensityReport["marathon"]) {
	return value.seconds === null || value.share === null
		? "No applicable band or usable samples"
		: `${duration(value.seconds)} of ${duration(value.eligible_seconds)} eligible · ${percent(value.share)}`;
}

function Distribution({
	signal,
	axis,
	active,
}: {
	signal: "pace" | "hr";
	axis: IntensityReport["pace"];
	active: number | null;
}) {
	const values = axis.domains_seconds;
	const shares = axis.domain_shares;
	return (
		<section className={styles.panel}>
			<h3 className="font-semibold">{zones[signal]}</h3>
			<p className={`mt-1 ${styles.small}`}>
				{duration(axis.usable_seconds)} usable / {duration(active)} verified
				active · {duration(axis.classified_seconds)} classified
			</p>
			{values && shares ? (
				<>
					<div className={`mt-4 ${styles.domainBar}`} aria-hidden="true">
						{shares.map((share, index) => (
							<span
								key={labels[index]}
								className={styles.domainColors[index]}
								style={{ width: `${share * 100}%` }}
							/>
						))}
					</div>
					<table
						className={`mt-3 ${table}`}
						aria-label={`${zones[signal]} intensity domains`}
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
							</tr>
						</thead>
						<tbody>
							{values.map((seconds, index) => (
								<tr key={labels[index]}>
									<th className={cell} scope="row">
										<span
											className={`mr-2 inline-block size-2 rounded-full ${styles.domainColors[index]}`}
											aria-hidden="true"
										/>
										{labels[index]}
									</th>
									<td className={cell}>{duration(seconds)}</td>
									<td className={cell}>{percent(shares[index])}</td>
								</tr>
							))}
						</tbody>
					</table>
				</>
			) : (
				<p className={`mt-4 ${styles.small}`}>
					{axis.usable_seconds > 0
						? "Usable samples found. No approved zones apply to this time."
						: "No usable sample intervals."}
				</p>
			)}
			<dl className={`mt-4 grid grid-cols-[1fr_auto] gap-2 ${styles.small}`}>
				<dt>Near LT1</dt>
				<dd>{exposureText(axis.near_lt1)}</dd>
				<dt>Near LT2</dt>
				<dd>{exposureText(axis.near_lt2)}</dd>
				{axis.zero_speed_seconds > 0 && (
					<>
						<dt>Zero recorded speed</dt>
						<dd>{duration(axis.zero_speed_seconds)}</dd>
					</>
				)}
				{axis.missing_signal_seconds > 0 && (
					<>
						<dt>Missing signal</dt>
						<dd>{duration(axis.missing_signal_seconds)}</dd>
					</>
				)}
			</dl>
		</section>
	);
}

function Breakdown({ value }: { value: IntensityReport }) {
	const discovery = value.discovery;
	return (
		<div className="mt-4 space-y-4">
			<div className={`flex flex-wrap gap-x-5 gap-y-1 ${styles.small}`}>
				{value.scope && (
					<span>
						{value.scope} through {value.through} · {value.timezone}
					</span>
				)}
				<span>
					{value.timed_recordings}/{value.sources.length} recordings with
					verified timer intervals
				</span>
				{value.elapsed_recordings > 0 && (
					<span>
						{duration(value.elapsed_seconds)} recorded elapsed ·{" "}
						{value.elapsed_recordings}/{value.sources.length} recordings
					</span>
				)}
				{value.unobserved_active_seconds !== null && (
					<span>
						{duration(value.unobserved_active_seconds)} active time outside
						usable intervals
					</span>
				)}
			</div>
			{discovery && (
				<p className={styles.small}>
					{discovery.checked} checked Garmin days · {discovery.provisional}{" "}
					provisional · {discovery.unchecked} unchecked · {discovery.unresolved}{" "}
					unresolved · {value.undated_recordings} undated recordings outside the
					period
				</p>
			)}
			<div className="grid gap-4 lg:grid-cols-2">
				<Distribution
					signal="pace"
					axis={value.pace}
					active={value.active_seconds}
				/>
				<Distribution
					signal="hr"
					axis={value.hr}
					active={value.active_seconds}
				/>
			</div>
			<div className={styles.panel}>
				<h3 className="font-semibold">Marathon-pace exposure</h3>
				<p className={styles.small}>{exposureText(value.marathon)}</p>
			</div>
			<details
				className={`rounded-lg border border-line px-4 py-3 ${styles.small}`}
			>
				<summary className="cursor-pointer font-medium text-ink">
					Method, coverage and zone versions
				</summary>
				<p className="mt-2">
					{value.method} · maximum interval {value.max_gap_s} s. Domain shares
					use classified time. Exposure bands can overlap.
				</p>
				<p>
					{value.zone_as_of
						? `Current approved zones as of ${value.zone_as_of}`
						: "Approved zones effective on each recording’s local date"}
				</p>
				{value.versions.length > 0 && (
					<ul className="mt-2 space-y-1">
						{value.versions.map((version) => (
							<li key={`${version.track}-${version.revision}`}>
								{zones[version.track]} v{version.revision} · effective{" "}
								{version.effective_day} · {boundaryText(version)}
							</li>
						))}
					</ul>
				)}
				{Object.entries(value.reasons).length > 0 && (
					<ul className="mt-2 space-y-1">
						{Object.entries(value.reasons).map(([reason, count]) => (
							<li key={reason}>
								{reasons[reason] ?? reason} · {count}
							</li>
						))}
					</ul>
				)}
			</details>
		</div>
	);
}

type Scope = Parameters<typeof getIntensity>[0];

function Intensity({ scope, asOf }: { scope: Scope; asOf: string }) {
	const [current, setCurrent] = useState(false);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const result = useRequest(
		useCallback(
			(signal) => getIntensity(scope, asOf, timezone, current, signal),
			[scope, asOf, timezone, current],
		),
	);
	return (
		<>
			<div className="flex flex-wrap items-center justify-between gap-3">
				<label className="flex items-center gap-2 text-sm">
					<input
						type="checkbox"
						checked={current}
						onChange={(e) => setCurrent(e.target.checked)}
					/>
					Reanalyse with current zones
				</label>
				<a className={action} href="/training/zones">
					Zone settings
				</a>
			</div>
			{result.phase === "loading" && (
				<p role="status" className="mt-3">
					Calculating intensity…
				</p>
			)}
			{result.phase === "failed" && (
				<p role="alert" className="mt-3">
					{result.error instanceof ExplorerError &&
					result.error.code === "selection_changed"
						? "The selected recording changed. Reload to use the latest revision."
						: "Intensity unavailable. Check the local backend and store schema."}
				</p>
			)}
			{result.phase === "ready" && <Breakdown value={result.data} />}
		</>
	);
}

export function RecordingIntensity({
	activity,
	selection,
}: {
	activity: string;
	selection: number;
}) {
	const [opened, setOpened] = useState(false);
	const [today] = useState(() => localDate(new Date()));
	return (
		<details
			className="my-6 rounded-lg border border-line bg-white p-4 sm:p-5"
			onToggle={(event) => setOpened(event.currentTarget.open)}
		>
			<summary className="cursor-pointer font-semibold">
				Training intensity
			</summary>
			{opened && (
				<div className="mt-4">
					<Intensity scope={{ activity, selection }} asOf={today} />
				</div>
			)}
		</details>
	);
}

export function PeriodIntensity() {
	const query = new URLSearchParams(window.location.search);
	const method = query.get("method") === "month" ? "month" : "week";
	const asOf = query.get("as_of") ?? localDate(new Date());
	return (
		<div className="space-y-5">
			<header>
				<a className="text-sm text-accent hover:underline" href="/training">
					Back to Training
				</a>
				<h1 className="mt-3 text-3xl font-semibold tracking-tight">
					{method === "month" ? "Monthly" : "Weekly"} intensity
				</h1>
			</header>
			<Intensity scope={{ method }} asOf={asOf} />
		</div>
	);
}
