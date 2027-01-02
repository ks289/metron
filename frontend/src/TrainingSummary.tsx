import { useCallback, useRef, useState } from "react";
import * as layout from "@/App.styles";
import {
	getTrainingSummary,
	getZoneReanalysis,
	type PeriodMethod,
	type PeriodSummary,
} from "@/api/explorer";
import { distance, duration, localDate, measurement } from "@/format";
import { LongRuns } from "@/LongRuns";
import { CurrentZoneReport, ProvisionalZones } from "@/ProvisionalZones";
import { TrainingInsights } from "@/TrainingInsights";
import { PeriodTrainingLoad } from "@/TrainingLoad";
import * as styles from "@/TrainingSummary.styles";
import { TrainingTrends } from "@/TrainingTrends";
import { endLabel, periodEnd, previousEnd, validDay } from "@/trainingCalendar";
import { useRequest } from "@/useRequest";

const displayDate = (day: string) => day.split("-").reverse().join("/");

type Basis = "current" | "period";

export function TrainingSummary() {
	const [today] = useState(() => localDate(new Date()));
	const [initial] = useState(() => new URLSearchParams(window.location.search));
	const [method, setMethod] = useState<PeriodMethod>(
		initial.get("period") === "month" ? "month" : "week",
	);
	const [basis, setBasis] = useState<Basis>(
		initial.get("zones") === "period" ? "period" : "current",
	);
	const [anchor, setAnchor] = useState(() => {
		const day = initial.get("end");
		return validDay(day) && day < today ? day : today;
	});
	const totalsHeading = useRef<HTMLHeadingElement>(null);
	const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const end = periodEnd(anchor, method);
	const latest = periodEnd(today, method);
	const asOf = end === latest ? today : end;
	const [loadCalendar, setLoadCalendar] = useState(
		() => (signal: AbortSignal) => getZoneReanalysis(today, timezone, signal),
	);
	const calendar = useRequest(loadCalendar);
	const result = useRequest(
		useCallback(
			(signal) => getTrainingSummary(method, asOf, timezone, signal),
			[method, asOf, timezone],
		),
	);
	const periods =
		calendar.phase === "ready"
			? method === "week"
				? calendar.data.weeks
				: calendar.data.months
			: [];
	const pendingOptions = Array.from({ length: 12 }, (_, index) => {
		let day = latest;
		for (let n = 0; n < index; n++) day = previousEnd(day, method);
		return day;
	});
	const options = Array.from(
		new Set([
			end,
			...(periods.length
				? periods.map((period) => period.last)
				: pendingOptions),
		]),
	)
		.sort()
		.reverse();
	const selection = options.indexOf(end);
	const currentSplit = periods.find((period) => period.last === end);

	function navigate(
		nextMethod: PeriodMethod,
		nextAnchor: string,
		nextBasis = basis,
		fragment = window.location.hash,
	) {
		setMethod(nextMethod);
		setAnchor(nextAnchor > today ? today : nextAnchor);
		setBasis(nextBasis);
		const query = new URLSearchParams(window.location.search);
		query.set("period", nextMethod);
		query.set("end", periodEnd(nextAnchor, nextMethod));
		query.set("zones", nextBasis);
		query.delete("point");
		window.history.replaceState(null, "", `/training?${query}${fragment}`);
	}

	function openPeriodSummary(day: string) {
		navigate(method, day, basis, "#period-summary");
		totalsHeading.current?.focus({ preventScroll: true });
		totalsHeading.current?.scrollIntoView?.({ block: "start" });
	}

	return (
		<>
			<header className="mb-6">
				<h1 className="text-3xl font-semibold tracking-tight">
					Training summary
				</h1>
				<p className="mt-2 text-sm text-muted">
					Distance, time and frequency across your selected recordings.
				</p>
				<a
					href="/training/assessments"
					className={`mt-3 mr-2 ${layout.action}`}
				>
					Assessments
				</a>
				<a
					href="/training/aerobic-efficiency"
					className={`mt-3 mr-2 ${layout.action}`}
				>
					Aerobic efficiency
				</a>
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
							onClick={() => navigate(option, anchor)}
						>
							{option === "week" ? "Weekly" : "Monthly"}
						</button>
					))}
				</fieldset>
				<label className="grid gap-1 text-sm">
					{method === "week" ? "Week ending" : "Month ending"}
					<select
						className={layout.field}
						value={end}
						onChange={(event) => navigate(method, event.target.value)}
					>
						{options.map((day) => (
							<option key={day} value={day}>
								{endLabel(day)}
								{day > today ? " · In progress" : ""}
							</option>
						))}
					</select>
				</label>
				<div className="flex flex-wrap gap-2">
					<button
						type="button"
						className={layout.action}
						disabled={selection === options.length - 1}
						onClick={() => navigate(method, options[selection + 1])}
					>
						Previous
					</button>
					<button
						type="button"
						className={layout.action}
						disabled={selection === 0}
						onClick={() => navigate(method, options[selection - 1])}
					>
						Next
					</button>
					<button
						type="button"
						className={layout.action}
						disabled={end === latest}
						onClick={() => navigate(method, latest)}
					>
						Latest
					</button>
				</div>
				<label className="grid gap-1 text-sm">
					Zone reference
					<select
						className={layout.field}
						value={basis}
						onChange={(event) =>
							navigate(
								method,
								anchor,
								event.target.value === "period" ? "period" : "current",
							)
						}
					>
						<option value="current">Current zones</option>
						<option value="period">Zones at period end</option>
					</select>
				</label>
			</div>
			<TrainingTrends
				method={method}
				asOf={asOf}
				timezone={timezone}
				openPeriod={openPeriodSummary}
			/>
			<TrainingInsights asOf={asOf} timezone={timezone} />
			<LongRuns key={asOf} asOf={asOf} timezone={timezone} />
			<PeriodTrainingLoad method={method} asOf={asOf} timezone={timezone} />
			{basis === "period" ? (
				<ProvisionalZones method={method} asOf={asOf} timezone={timezone} />
			) : (
				<section
					id="training-zones"
					className="mb-8 space-y-3"
					aria-labelledby="current-zone-heading"
				>
					<h2
						id="current-zone-heading"
						className="text-xl font-semibold tracking-tight"
					>
						Training zones
					</h2>
					{calendar.phase === "loading" && (
						<p role="status" className={styles.captions}>
							Reanalysing your training history…
						</p>
					)}
					{calendar.phase === "failed" && (
						<p className={styles.captions}>
							Current-zone reanalysis unavailable.{" "}
							<button
								type="button"
								className="underline"
								onClick={() =>
									setLoadCalendar(
										() => (signal: AbortSignal) =>
											getZoneReanalysis(today, timezone, signal),
									)
								}
							>
								Retry reanalysis
							</button>
						</p>
					)}
					{calendar.phase === "ready" &&
						(currentSplit ? (
							<CurrentZoneReport
								calendar={calendar.data}
								period={currentSplit}
							/>
						) : (
							<p className={styles.captions}>
								No dated recordings in this part of the archive.
							</p>
						))}
				</section>
			)}

			<section id="period-summary" aria-labelledby="period-summary-heading">
				<h2
					id="period-summary-heading"
					ref={totalsHeading}
					tabIndex={-1}
					className={styles.totalsHeading}
				>
					{method === "month" ? "Monthly" : "Weekly"} totals · {endLabel(end)}
				</h2>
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
								Through {displayDate(result.data.as_of)} ·{" "}
								{result.data.timezone}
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
								{result.data.unpublished_operations} unpublished import
								operations outside period counts.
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
											basis={basis}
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
			</section>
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
	basis,
}: {
	period: PeriodSummary;
	month: boolean;
	current: boolean;
	basis: Basis;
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
					href={`/training?${new URLSearchParams({
						period: month ? "month" : "week",
						end: period.last,
						zones: basis,
					})}#training-zones`}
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
