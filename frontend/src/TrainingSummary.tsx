import { useCallback, useState } from "react";
import * as layout from "@/App.styles";
import {
	getTrainingSummary,
	type PeriodMethod,
	type PeriodSummary,
} from "@/api/explorer";
import { distance, duration, localDate, measurement } from "@/format";
import * as styles from "@/TrainingSummary.styles";
import { useRequest } from "@/useRequest";

const displayDate = (day: string) => day.split("-").reverse().join("/");

export function TrainingSummary() {
	const [method, setMethod] = useState<PeriodMethod>("week");
	const [today] = useState(() => localDate(new Date()));
	const [asOf, setAsOf] = useState(today);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const result = useRequest(
		useCallback(
			(signal) => getTrainingSummary(method, asOf, timezone, signal),
			[method, asOf, timezone],
		),
	);
	return (
		<>
			<header className="mb-6">
				<h1 className="text-3xl font-semibold tracking-tight">
					Training summary
				</h1>
				<p className="mt-2 text-sm text-muted">
					Distance, time and frequency across your selected recordings.
				</p>
				<a href="/training/zones" className={`mt-3 ${layout.action}`}>
					Zone settings
				</a>
			</header>
			<div className="mb-5 flex flex-wrap items-end gap-4">
				<fieldset className="flex gap-2">
					<legend className="sr-only">Period</legend>
					{(["week", "month"] as const).map((option) => (
						<button
							key={option}
							type="button"
							aria-pressed={method === option}
							className={`${layout.action} aria-pressed:border-accent aria-pressed:text-accent`}
							onClick={() => setMethod(option)}
						>
							{option === "week" ? "Weekly" : "Monthly"}
						</button>
					))}
				</fieldset>
				<label className="grid gap-1 text-sm">
					Through
					<input
						type="date"
						className={layout.field}
						value={asOf}
						max={today}
						onChange={(event) => {
							const day = event.target.value;
							if (day && day <= today) setAsOf(day);
						}}
					/>
				</label>
			</div>
			{result.phase === "loading" && (
				<p role="status">Calculating training summaries…</p>
			)}
			{result.phase === "failed" && (
				<p role="alert">
					Training summary unavailable. Check the local backend and{" "}
					<a className="underline" href="/training">
						reload
					</a>
					.
				</p>
			)}
			{result.phase === "ready" && (
				<>
					<div className="mb-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
						<span>
							Through {displayDate(result.data.as_of)} · {result.data.timezone}
						</span>
						<span>
							Read{" "}
							<time dateTime={result.data.read_at}>
								{new Date(result.data.read_at).toLocaleString()}
							</time>
						</span>
					</div>
					{(result.data.undated_recordings > 0 ||
						result.data.undated_issues > 0 ||
						result.data.unpublished_operations > 0) && (
						<p className="mb-3 text-sm text-muted">
							{result.data.undated_recordings} undated recordings ·{" "}
							{result.data.undated_issues} undated issues ·{" "}
							{result.data.unpublished_operations} unpublished import operations
							outside period counts.
						</p>
					)}
					<div className={styles.tableFrame}>
						<table className={layout.table}>
							<thead className="bg-panel text-muted">
								<tr>
									{[
										"Period",
										"Distance",
										"Timer time",
										"Elevation gain",
										"Recordings",
										"Running days",
										"Garmin discovery",
									].map((name) => (
										<th scope="col" className={layout.cell} key={name}>
											{name}
										</th>
									))}
								</tr>
							</thead>
							<tbody>
								{result.data.periods.map((period) => (
									<PeriodRow
										key={period.first}
										period={period}
										month={method === "month"}
										current={result.data.as_of === today}
									/>
								))}
							</tbody>
						</table>
					</div>
					<p className={`mt-3 ${styles.captions}`}>
						Measurement counts describe selected recordings. Garmin discovery
						describes checked local dates. Independent inventory completeness
						remains unchecked.
					</p>
				</>
			)}
		</>
	);
}

function Cell({
	metric,
	format,
}: {
	metric: PeriodSummary["distance_m"];
	format: (value: number | null) => string;
}) {
	return (
		<td className={layout.cell}>
			<span className="whitespace-nowrap font-medium">
				{format(metric.value)}
			</span>
			{metric.eligible > 0 && (
				<span className={`block ${styles.captions}`}>
					{metric.value !== null &&
						metric.known < metric.eligible &&
						"Known subtotal · "}
					{metric.known}/{metric.eligible} recordings
				</span>
			)}
		</td>
	);
}

function PeriodRow({
	period,
	month,
	current,
}: {
	period: PeriodSummary;
	month: boolean;
	current: boolean;
}) {
	const query = new URLSearchParams({
		first: period.first,
		last: period.through,
	});
	const label = month
		? new Date(`${period.first}T00:00:00Z`).toLocaleDateString("en-GB", {
				month: "long",
				year: "numeric",
				timeZone: "UTC",
			})
		: `${displayDate(period.first)} – ${displayDate(period.last)}`;
	const coverage = period.coverage;
	return (
		<tr className="align-top">
			<th scope="row" className={layout.cell}>
				<a
					href={`/?${query}`}
					className="whitespace-nowrap text-accent hover:underline"
				>
					{label}
				</a>
				<a
					className="mt-1 block text-sm font-normal text-accent hover:underline"
					href={`/training/intensity?${new URLSearchParams({
						method: month ? "month" : "week",
						as_of: period.through,
					})}`}
					aria-label={`Intensity for ${label}`}
				>
					Intensity
				</a>
				{period.in_progress && (
					<span className={`mt-1 block w-fit ${styles.currentTag}`}>
						{current ? "In progress" : "Partial period"} · through{" "}
						{displayDate(period.through)}
					</span>
				)}
				{period.recordings === 0 && (
					<span className={`block ${styles.captions}`}>
						{period.distance_m.value === 0
							? "Checked empty"
							: "No recordings in the local store"}
					</span>
				)}
			</th>
			<Cell metric={period.distance_m} format={distance} />
			<Cell metric={period.timer_s} format={duration} />
			<Cell
				metric={period.elevation_m}
				format={(value) => measurement(value, "m")}
			/>
			<td className={layout.cell}>{period.recordings}</td>
			<td className={layout.cell}>{period.running_days}</td>
			<td className={layout.cell}>
				<p>{coverage.checked} days checked</p>
				<p className={styles.captions}>
					{coverage.provisional} provisional · {coverage.unchecked} unchecked
					{coverage.unresolved > 0 && ` · ${coverage.unresolved} unresolved`}
				</p>
				<details className="mt-1 min-w-32 text-xs">
					<summary className="cursor-pointer text-accent">
						Coverage details
					</summary>
					<p>
						Oldest check{" "}
						{coverage.oldest_check
							? new Date(coverage.oldest_check).toLocaleString()
							: "unavailable"}
					</p>
					<p>
						Latest check{" "}
						{coverage.newest_check
							? new Date(coverage.newest_check).toLocaleString()
							: "unavailable"}
					</p>
					<p>
						Elapsed time {duration(period.elapsed_s.value)} ·{" "}
						{period.elapsed_s.known}/{period.elapsed_s.eligible} recordings
					</p>
				</details>
			</td>
		</tr>
	);
}
