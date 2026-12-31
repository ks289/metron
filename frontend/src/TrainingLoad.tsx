import { useCallback, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import {
	ExplorerError,
	getActivityLoad,
	getLoadPeaks,
	getLoadProfiles,
	getTrainingLoad,
	type LoadProfile,
	type LoadProfileFields,
	type PeriodMethod,
	saveLoadProfile,
	type TrainingLoad,
} from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { distance, duration, localDate, measurement } from "@/format";
import * as styles from "@/TrainingLoad.styles";
import { useRequest } from "@/useRequest";

type Metric = "rpe" | "trimp";
type Grouping = "day" | "purpose";
const names: Record<Metric, string> = { rpe: "RPE load", trimp: "TRIMP" };
const number = (value: number | null) =>
	value === null
		? "Unavailable"
		: value.toLocaleString(undefined, { maximumFractionDigits: 1 });
const periodDay = (day: string) =>
	new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", {
		day: "numeric",
		month: "short",
		timeZone: "UTC",
	});

function LoadMeasures({ report }: { report: TrainingLoad }) {
	const external = [
		{
			label: "Distance",
			text: distance(report.external.distance.value),
			metric: report.external.distance,
		},
		{
			label: "Timer",
			text: duration(report.external.timer.value),
			metric: report.external.timer,
		},
		{
			label: "Ascent",
			text: measurement(report.external.ascent.value, "m"),
			metric: report.external.ascent,
		},
	];
	const sources = report.recordings;
	const grouped = sources.filter(({ rpe }) => rpe.basis === "treadmill_group");
	const uncoveredProfile = sources.some(
		({ trimp }) => trimp.reason === "missing_hr_profile",
	);
	const above = sources.reduce(
		(seconds, source) => seconds + source.trimp.out_of_range_s,
		0,
	);
	const isRecording = sources.length === 1;
	return (
		<>
			{!report.chronological && (
				<p className={styles.muted}>
					Combined load is unavailable until recording times can be reconciled.
				</p>
			)}
			<dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
				{external.map(({ label, text, metric }) => (
					<div className={styles.group} key={label}>
						<dt className={styles.muted}>{label}</dt>
						<dd className="mt-1 font-semibold tabular-nums">{text}</dd>
						{metric.known > 0 && metric.known < metric.eligible && (
							<p className={styles.muted}>
								Known subtotal · {metric.known}/{metric.eligible} recordings
							</p>
						)}
					</div>
				))}
			</dl>
			<dl className="grid gap-3 sm:grid-cols-2">
				{(["rpe", "trimp"] as const).map((metric) => {
					const total = report[metric];
					return (
						<div className={styles.group} key={metric}>
							<dt className={styles.muted}>
								{names[metric]}
								<CalculationInfo name={names[metric]}>
									{metric === "rpe" ? (
										<>
											Multiply timer minutes by perceived effort (1–10). For
											example, 60 minutes at 4 gives 240 load points. A grouped
											treadmill workout uses the treadmill rating for all its
											running minutes, including the runs there and back.
											Unrated time is excluded.
										</>
									) : (
										<>
											Training impulse gives harder minutes more weight. For
											each recording, the fraction of heart rate reserve used is
											f = (time-weighted mean HR − resting HR) / (maximum HR −
											resting HR).
											<span className="my-2 block">
												Banister points = covered minutes × a × f × exp(b × f).
												Men use a = 0.64 and b = 1.92. Women use a = 0.86 and b
												= 1.67.
											</span>
											Each recording needs an HR profile and at least{" "}
											{Math.round(report.coverage_gate * 100)}% of active time
											with usable HR in range. Only covered minutes count. Add
											the scored recordings to get the total.
										</>
									)}
								</CalculationInfo>
							</dt>
							<dd className="mt-1 font-semibold tabular-nums">
								{number(total.value)}
								{total.value !== null && !total.complete
									? " · Known subtotal"
									: ""}
							</dd>
							<p className={styles.muted}>
								{total.scored}/{total.eligible} recordings scored ·{" "}
								{duration(total.covered_s)}{" "}
								{metric === "trimp" ? "HR covered" : "rated"}
							</p>
							{metric === "rpe" && grouped.length > 0 && (
								<p className={styles.muted}>
									Treadmill RPE applied to grouped running time.
								</p>
							)}
							{metric === "trimp" && uncoveredProfile && (
								<p className={styles.muted}>
									An effective HR profile is needed for TRIMP on some
									recordings.
								</p>
							)}
							{metric === "trimp" && above > 0 && (
								<p className={styles.muted}>
									{duration(above)} of HR fell outside the profile range.
								</p>
							)}
							{metric === "trimp" &&
								isRecording &&
								sources[0].trimp.mean_bpm !== null && (
									<p className={styles.muted}>
										Observed average{" "}
										{measurement(sources[0].trimp.mean_bpm, "bpm")}
									</p>
								)}
						</div>
					);
				})}
			</dl>
			{report.profiles.length > 0 && (
				<p className={styles.muted}>
					HR {report.profiles.length === 1 ? "profile" : "profiles"}{" "}
					{report.profiles
						.map(
							(p) =>
								`v${p.revision} (${p.resting_bpm}–${p.maximum_bpm} bpm)${p.garmin_reference ? " · Garmin fixed reference across history" : ""}`,
						)
						.join(", ")}
					.
				</p>
			)}
			<details className={styles.muted}>
				<summary className="cursor-pointer">Methods and sources</summary>
				<p className="mt-2">
					RPE × timer minutes · {report.rpe_method}. Covered active minutes and
					time-weighted heart rate · {report.trimp_method} · minimum{" "}
					{Math.round(report.coverage_gate * 100)}% coverage.
				</p>
				{sources.length > 0 && (
					<ul className="mt-2 space-y-1">
						{sources.map((r) => (
							<li key={r.activity_id}>
								<a
									className="text-accent underline"
									href={`/activities/${r.activity_id}`}
								>
									{r.day ?? "Undated recording"}
								</a>
								{r.rpe.rating !== null && (
									<>
										{" "}
										· {r.rpe.rating}/10{" "}
										{r.rpe.source === "local" ? "local RPE" : "Garmin FIT RPE"}
									</>
								)}
								{r.rpe.basis === "treadmill_group" && r.rating_activity_id && (
									<>
										{" "}
										·{" "}
										<a
											className="text-accent underline"
											href={`/activities/${r.rating_activity_id}`}
										>
											Treadmill rating source
										</a>
									</>
								)}
								{" · "}Selection {r.selection}
								{r.trimp.profile_revision !== null &&
									` · HR profile v${r.trimp.profile_revision}`}
							</li>
						))}
					</ul>
				)}
			</details>
		</>
	);
}

function Doughnut({
	report,
	method,
	metric,
	setMetric,
	grouping,
	setGrouping,
	openSettings,
}: {
	report: TrainingLoad;
	method: PeriodMethod;
	metric: Metric;
	setMetric: (metric: Metric) => void;
	grouping: Grouping;
	setGrouping: (grouping: Grouping) => void;
	openSettings: () => void;
}) {
	const total = report[metric];
	const byPurpose = grouping === "purpose" && report.purposes != null;
	const breakdown = byPurpose
		? (report.purposes ?? []).map((item) => ({
				key: item.purpose,
				value: item[metric],
			}))
		: report.days.map((item) => ({ key: item.day, value: item[metric] }));
	const breakdownLabel = byPurpose ? "Load by purpose" : "Daily contributions";
	const needsProfile =
		metric === "trimp" &&
		total.value === null &&
		report.recordings.some(
			({ trimp }) => trimp.reason === "missing_hr_profile",
		);
	const unspecified = byPurpose
		? report.purposes?.find((item) => item.purpose === "Unspecified")
		: undefined;
	const unknownLoad = unspecified?.[metric].value;
	const unknownShare =
		unknownLoad != null && total.value
			? (100 * unknownLoad) / total.value
			: null;
	const reviewLink =
		report.first && report.through && unspecified
			? `/?${new URLSearchParams({ first: report.first, last: report.through, purpose: "unspecified" })}`
			: null;
	let end = 0;
	const parts = breakdown.map(({ key, value: part }, index) => {
		const start = end;
		const { value, eligible, complete } = part;
		if (value !== null && total.value && value > 0)
			end += (100 * value) / total.value;
		return {
			key,
			eligible,
			value,
			complete,
			start,
			end,
			color:
				byPurpose && key === "Unspecified"
					? styles.unspecifiedColor
					: styles.colors[index % styles.colors.length],
		};
	});
	const slices = parts.filter((part) => part.start < part.end);
	const background = slices.length
		? `conic-gradient(${slices.map((p) => `${p.color} ${p.start}% ${p.end}%`).join(", ")})`
		: "var(--color-panel)";
	return (
		<section className={styles.group} aria-label="Achieved load distribution">
			<div className={styles.controls}>
				<div className="mr-auto flex items-center">
					<h3 className="font-semibold">
						Achieved {method === "week" ? "weekly" : "monthly"} load
					</h3>
					<CalculationInfo name="load distribution">
						Each slice shows the share of known {names[metric]} for one{" "}
						{byPurpose ? "purpose" : "day"}. Divide its points by the period’s
						scored total and multiply by 100. A full ring represents all scored
						load, even when some recordings are missing. It does not represent a
						training target.
					</CalculationInfo>
				</div>
				<label className={styles.label}>
					Load measure
					<select
						className={field}
						value={metric}
						onChange={(e) =>
							setMetric(e.target.value === "trimp" ? "trimp" : "rpe")
						}
					>
						<option value="rpe">RPE load</option>
						<option value="trimp">TRIMP</option>
					</select>
				</label>
				{report.purposes != null && (
					<label className={styles.label}>
						Group by
						<select
							className={field}
							value={grouping}
							onChange={(e) =>
								setGrouping(e.target.value === "purpose" ? "purpose" : "day")
							}
						>
							<option value="day">Day</option>
							<option value="purpose">Purpose</option>
						</select>
					</label>
				)}
			</div>
			{needsProfile && (
				<div className="mt-3 flex flex-wrap items-center gap-2">
					<p className={styles.muted}>
						This period has recordings without an effective HR profile.
					</p>
					<button type="button" className={action} onClick={openSettings}>
						Set up TRIMP
					</button>
				</div>
			)}
			<div className="mt-4 flex flex-wrap items-start gap-4 sm:gap-6">
				<div className={styles.ring} style={{ background }}>
					<div className={styles.center}>
						<p className="text-xl font-semibold tabular-nums">
							{number(total.value)}
						</p>
						<p className={styles.muted}>{names[metric]}</p>
						{total.value !== null && !total.complete && (
							<p className="text-xs text-muted">Known subtotal</p>
						)}
					</div>
				</div>
				<details
					className="max-h-64 min-w-52 flex-1 overflow-auto text-sm"
					open={method === "week" || byPurpose ? true : undefined}
				>
					<summary className="cursor-pointer font-medium">
						{breakdownLabel}
					</summary>
					<table className={table} aria-label={breakdownLabel}>
						<thead>
							<tr>
								<th className={cell} scope="col">
									{byPurpose ? "Purpose" : "Date"}
								</th>
								<th className={cell} scope="col">
									{names[metric]}
								</th>
							</tr>
						</thead>
						<tbody>
							{parts.map((part) => (
								<tr key={part.key}>
									<th scope="row" className={cell}>
										<span
											className="mr-2 inline-block size-2 rounded-full"
											style={{
												backgroundColor: part.value ? part.color : undefined,
											}}
										/>
										{byPurpose ? part.key : periodDay(part.key)}
									</th>
									<td className={cell}>
										{part.value === null && part.eligible === 0
											? "No recordings"
											: number(part.value)}
										{part.value !== null && !part.complete && (
											<span className="ml-2 text-xs text-muted">Partial</span>
										)}
									</td>
								</tr>
							))}
						</tbody>
					</table>
					{reviewLink && (
						<p className="mt-2 space-x-2 px-3 text-sm">
							{unknownShare !== null && (
								<span className="text-muted">
									{number(unknownShare)}% of known load is Unspecified.
								</span>
							)}
							<a className="text-accent underline" href={reviewLink}>
								Review unspecified activities
							</a>
						</p>
					)}
				</details>
			</div>
		</section>
	);
}

function ProfileEditor({
	revisions,
	changed,
	periodStart,
}: {
	revisions: LoadProfile[];
	changed: () => void;
	periodStart: string | null;
}) {
	const latest = revisions.at(-1);
	const [rest, setRest] = useState(latest?.resting_bpm.toString() ?? "");
	const [maximum, setMaximum] = useState(latest?.maximum_bpm.toString() ?? "");
	const [coefficients, setCoefficients] = useState(latest?.coefficients ?? "");
	const [day, setDay] = useState(() => localDate(new Date()));
	const [restSource, setRestSource] = useState(
		latest?.garmin_reference ? "" : (latest?.resting_source ?? ""),
	);
	const [maxSource, setMaxSource] = useState(
		latest?.garmin_reference ? "" : (latest?.maximum_source ?? ""),
	);
	const [busy, setBusy] = useState(false);
	const [message, setMessage] = useState("");

	async function save() {
		if (busy) return;
		if (Number(rest) >= Number(maximum)) {
			setMessage("Resting heart rate must be below maximum heart rate.");
			return;
		}
		setBusy(true);
		setMessage("");
		const fields: LoadProfileFields = {
			resting_bpm: Number(rest),
			maximum_bpm: Number(maximum),
			coefficients,
			effective_day: day,
			resting_source: restSource,
			maximum_source: maxSource,
		};
		try {
			await saveLoadProfile(
				fields,
				latest?.revision ?? 0,
				new AbortController().signal,
			);
			setMessage("HR profile saved.");
			changed();
		} catch (error) {
			setMessage(
				error instanceof ExplorerError && error.status === 409
					? "The profile changed. Reload and review the latest inputs."
					: "Couldn’t save the HR profile.",
			);
		} finally {
			setBusy(false);
		}
	}

	return (
		<>
			<div className={styles.controls}>
				<label className={styles.label}>
					Effective date
					<input
						className={field}
						type="date"
						value={day}
						onChange={(e) => setDay(e.target.value)}
					/>
				</label>
				{periodStart && periodStart !== day && (
					<button
						type="button"
						className={action}
						onClick={() => setDay(periodStart)}
					>
						Use period start ({periodDay(periodStart)})
					</button>
				)}
				<label className={styles.label}>
					Resting HR (bpm)
					<input
						className={field}
						type="number"
						min="1"
						max="299"
						step="1"
						value={rest}
						onChange={(e) => setRest(e.target.value)}
					/>
				</label>
				<label className={styles.label}>
					Maximum HR (bpm)
					<input
						className={field}
						type="number"
						min="2"
						max="300"
						step="1"
						value={maximum}
						onChange={(e) => setMaximum(e.target.value)}
					/>
				</label>
				<label className={styles.label}>
					Banister profile
					<select
						className={field}
						value={coefficients}
						onChange={(e) => setCoefficients(e.target.value)}
					>
						<option value="">Choose coefficients</option>
						<option value="banister_men">Published men's coefficients</option>
						<option value="banister_women">
							Published women's coefficients
						</option>
					</select>
				</label>
				<label className={styles.label}>
					Resting HR source
					<input
						className={field}
						maxLength={200}
						value={restSource}
						onChange={(e) => setRestSource(e.target.value)}
					/>
				</label>
				<label className={styles.label}>
					Maximum HR source
					<input
						className={field}
						maxLength={200}
						value={maxSource}
						onChange={(e) => setMaxSource(e.target.value)}
					/>
				</label>
				<button
					type="button"
					className={action}
					disabled={
						busy ||
						!day ||
						!rest ||
						!maximum ||
						!coefficients ||
						!restSource.trim() ||
						!maxSource.trim()
					}
					onClick={save}
				>
					Save HR profile
				</button>
			</div>
			{message && (
				<p className={styles.muted} role="status">
					{message}
				</p>
			)}
			{revisions.length > 0 && (
				<p className={styles.muted}>
					{revisions.length} saved{" "}
					{revisions.length === 1 ? "version" : "versions"}.
				</p>
			)}
		</>
	);
}

function PeakEvidence({ asOf, maximum }: { asOf: string; maximum?: number }) {
	const result = useRequest(
		useCallback((signal) => getLoadPeaks(asOf, signal), [asOf]),
	);
	if (result.phase === "loading")
		return (
			<p role="status">Reviewing sustained heart rate across your archive…</p>
		);
	if (result.phase === "failed")
		return <p role="status">Peak evidence unavailable.</p>;
	return (
		<div className={styles.muted}>
			<p>
				These are observed sustained peaks and establish lower bounds for
				maximum HR.
			</p>
			{result.data.map((band) => (
				<div key={band.window_s} className="mt-2">
					<p className="font-medium">{band.window_s}-second peaks</p>
					{band.examples.length ? (
						<ul>
							{band.examples.map((e) => (
								<li key={e.activity_id}>
									<a
										className="text-accent underline"
										href={`/activities/${e.activity_id}`}
									>
										{e.day}
									</a>{" "}
									· {e.mean_bpm.toFixed(1)} bpm
									{maximum !== undefined &&
										e.mean_bpm > maximum &&
										" · Above latest profile maximum"}
								</li>
							))}
						</ul>
					) : (
						<p>No eligible sustained intervals.</p>
					)}
				</div>
			))}
		</div>
	);
}

function LoadSettings({
	asOf,
	changed,
	periodStart,
}: {
	asOf: string;
	changed: () => void;
	periodStart: string | null;
}) {
	const [showPeaks, setShowPeaks] = useState(false);
	const focusSettings = useCallback(
		(element: HTMLElement | null) => element?.focus(),
		[],
	);
	const [revision, setRevision] = useState(0);
	const result = useRequest(
		useCallback(
			(signal) => {
				void revision;
				return getLoadProfiles(signal);
			},
			[revision],
		),
	);
	return (
		<section
			id="load-hr-settings"
			tabIndex={-1}
			ref={focusSettings}
			aria-label="HR profile settings"
			className="mt-3 space-y-3"
		>
			<p className={styles.muted}>
				{result.phase === "ready" && result.data.at(-1)?.garmin_reference
					? "Garmin supplies a fixed reference for historical TRIMP. Saving a manual profile takes precedence from its effective date and pauses automatic HR updates."
					: "Enter resting HR, maximum HR and the Banister coefficient profile. For older recordings, choose a date when those inputs apply."}
			</p>
			{result.phase === "ready" && (
				<ProfileEditor
					revisions={result.data}
					periodStart={periodStart}
					changed={() => {
						setRevision((value) => value + 1);
						changed();
					}}
				/>
			)}
			{result.phase === "failed" && (
				<p role="status">HR profiles are unavailable.</p>
			)}
			{result.phase === "loading" && <p role="status">Loading HR profiles…</p>}
			<button
				type="button"
				className={action}
				aria-expanded={showPeaks}
				onClick={() => setShowPeaks(!showPeaks)}
			>
				{showPeaks ? "Hide peak evidence" : "Find sustained HR peaks"}
			</button>
			{showPeaks && (
				<PeakEvidence
					asOf={asOf}
					maximum={
						result.phase === "ready"
							? result.data.at(-1)?.maximum_bpm
							: undefined
					}
				/>
			)}
		</section>
	);
}

export function PeriodTrainingLoad({
	method,
	asOf,
	timezone,
}: {
	method: PeriodMethod;
	asOf: string;
	timezone: string;
}) {
	const [settings, setSettings] = useState(false);
	const [metric, setMetric] = useState<Metric>("rpe");
	const [grouping, setGrouping] = useState<Grouping>("day");
	const [refresh, setRefresh] = useState(0);
	const result = useRequest(
		useCallback(
			(signal) => {
				void refresh;
				return getTrainingLoad(method, asOf, timezone, signal);
			},
			[method, asOf, timezone, refresh],
		),
	);
	return (
		<section
			id="load-hr-setup"
			className={styles.panel}
			aria-label="Training load"
		>
			<div className={styles.controls}>
				<h2 className={`mr-auto ${styles.title}`}>Training load</h2>
				<button
					className={action}
					type="button"
					aria-expanded={settings}
					aria-controls={settings ? "load-hr-settings" : undefined}
					onClick={() => setSettings(!settings)}
				>
					TRIMP settings
				</button>
			</div>
			{settings && (
				<LoadSettings
					asOf={asOf}
					periodStart={result.phase === "ready" ? result.data.first : null}
					changed={() => setRefresh((value) => value + 1)}
				/>
			)}
			{result.phase === "loading" && (
				<p role="status">Calculating training load…</p>
			)}
			{result.phase === "failed" && (
				<p role="status">
					Couldn’t load training load.{" "}
					<button
						className="underline"
						type="button"
						onClick={() => setRefresh((value) => value + 1)}
					>
						Retry load
					</button>
				</p>
			)}
			{result.phase === "ready" && (
				<>
					<Doughnut
						report={result.data}
						method={method}
						metric={metric}
						setMetric={setMetric}
						grouping={grouping}
						setGrouping={setGrouping}
						openSettings={() => setSettings(true)}
					/>
					<LoadMeasures report={result.data} />
					<a className="text-sm text-accent underline" href="#training-zones">
						Pace exposure for this period
					</a>
				</>
			)}
		</section>
	);
}

export function ActivityTrainingLoad({
	id,
	scope,
	revision = 0,
}: {
	id: string;
	scope: "recording" | "session";
	revision?: number;
}) {
	const result = useRequest(
		useCallback(
			(signal) => {
				void revision;
				return getActivityLoad(id, scope, signal);
			},
			[id, scope, revision],
		),
	);
	return (
		<section
			className={styles.panel}
			aria-label={scope === "session" ? "Session load" : "Recording load"}
		>
			<h2 className={styles.title}>
				{scope === "session" ? "Session load" : "Recording load"}
			</h2>
			{result.phase === "loading" && <p role="status">Calculating load…</p>}
			{result.phase === "failed" && (
				<p className={styles.muted}>Load unavailable.</p>
			)}
			{result.phase === "ready" && <LoadMeasures report={result.data} />}
		</section>
	);
}
