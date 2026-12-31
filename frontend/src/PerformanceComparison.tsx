import { type FormEvent, useCallback, useState } from "react";
import { action, field } from "@/App.styles";
import {
	compareResults,
	type PerformanceResult,
	type ReferenceTarget,
} from "@/api/explorer";
import * as styles from "@/Performance.styles";
import {
	clockDuration,
	distanceName,
	LADDER,
	parseFinish,
	resultLabel,
} from "@/performanceFormat";
import { useRequest } from "@/useRequest";

type Selection = {
	anchor: string | null;
	actuals: string[];
	target: ReferenceTarget | null;
};

const time = (seconds: number | null) =>
	seconds === null ? "—" : clockDuration(seconds);
function pace(seconds: number | null, signed = false) {
	if (seconds === null) return "—";
	const rounded = Math.round(Math.abs(seconds) * 100) / 100;
	const sign = signed && rounded !== 0 ? (seconds < 0 ? "−" : "+") : "";
	return `${sign}${rounded.toFixed(2)}`;
}

function ComparisonReport({
	data,
}: {
	data: Awaited<ReturnType<typeof compareResults>>;
}) {
	const { anchor, target } = data;
	return (
		<div className="mt-5 space-y-3">
			<p className={styles.secondary}>
				Riegel reference · exponent {data.exponent} · {data.version}
			</p>
			{anchor && (
				<p className="text-sm">
					Reference anchor · {resultLabel(anchor)} · revision {anchor.revision}.
					Equivalents are more sensitive to the exponent as distance moves
					farther from the anchor.
				</p>
			)}
			{!anchor && (
				<p className={styles.secondary}>
					Choose a reference anchor to calculate equivalents at all six
					distances.
				</p>
			)}
			{target ? (
				<p className="text-sm">
					Entered target · {distanceName(target.distance_mm / 1000)} ·{" "}
					{time(target.finish_ms / 1000)}. Target equivalents extend to shorter
					distances.
				</p>
			) : (
				<p className={styles.secondary}>
					Enter a target distance and finish time, then calculate again to see
					goal comparisons.
				</p>
			)}
			{data.actuals.length > 0 && (
				<ul aria-label="Selected actual results" className={styles.secondary}>
					{data.actuals.map((result) => (
						<li key={result.result_id}>
							{resultLabel(result)} · revision {result.revision}
						</li>
					))}
				</ul>
			)}
			<section
				className={styles.tableFrame}
				// biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users need to scroll wide tables.
				tabIndex={0}
				aria-label="Finish time comparison"
			>
				<table className={styles.table}>
					<caption>Finish times and paces</caption>
					<thead>
						<tr>
							{[
								"Distance",
								"Actual time",
								"Reference equivalent",
								"Actual pace (sec/km)",
								...(target
									? [
											"Target equivalent",
											"Target pace (sec/km)",
											"Actual vs target (sec/km)",
										]
									: []),
							].map((label) => (
								<th key={label} scope="col">
									{label}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{data.rows.map((row) => (
							<tr key={row.distance_m}>
								<th scope="row">{distanceName(row.distance_m)}</th>
								<td>
									{row.actual_s === null
										? "No result selected"
										: time(row.actual_s)}
								</td>
								<td>{time(row.reference_s)}</td>
								<td>{pace(row.actual_pace)}</td>
								{target && (
									<>
										<td>{time(row.target_s)}</td>
										<td>{pace(row.target_pace)}</td>
										<td>{pace(row.deficit, true)}</td>
									</>
								)}
							</tr>
						))}
					</tbody>
				</table>
			</section>
			<section
				className={styles.tableFrame}
				// biome-ignore lint/a11y/noNoninteractiveTabindex: Keyboard users need to scroll wide tables.
				tabIndex={0}
				aria-label="Adjacent distance pace gaps"
			>
				<table className={styles.table}>
					<caption>Adjacent pace gaps (sec/km)</caption>
					<thead>
						<tr>
							{[
								"Distances",
								"Actual gap",
								...(target ? ["Target gap", "Actual minus target gap"] : []),
							].map((label) => (
								<th key={label} scope="col">
									{label}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{data.rows.slice(1).map((row, index) => (
							<tr key={row.distance_m}>
								<th scope="row">
									{distanceName(data.rows[index].distance_m)} →{" "}
									{distanceName(row.distance_m)}
								</th>
								<td>
									{row.actual_gap === null
										? "Need both results"
										: pace(row.actual_gap, true)}
								</td>
								{target && (
									<>
										<td>{pace(row.target_gap, true)}</td>
										<td>{pace(row.gap_difference, true)}</td>
									</>
								)}
							</tr>
						))}
					</tbody>
				</table>
			</section>
			<p className={styles.secondary}>
				Positive actual gaps mean slower pace at the longer distance.
				{target &&
					" Target gaps are available up to the target distance. A dash indicates a missing input for that value."}
			</p>
		</div>
	);
}

export function PerformanceComparison({
	results,
}: {
	results: PerformanceResult[];
}) {
	const eligible = results.filter((row) => row.timing !== "unknown");
	const [selection, setSelection] = useState<Selection>();
	const [invalid, setInvalid] = useState("");
	const report = useRequest(
		useCallback(
			(signal) =>
				selection
					? compareResults(
							selection.anchor,
							selection.actuals,
							selection.target,
							signal,
						)
					: Promise.resolve(null),
			[selection],
		),
	);

	function submit(event: FormEvent<HTMLFormElement>) {
		event.preventDefault();
		const form = new FormData(event.currentTarget);
		const anchor = String(form.get("anchor") ?? "") || null;
		const actuals = LADDER.map((distance) =>
			String(form.get(String(distance)) ?? ""),
		).filter(Boolean);
		const distance = Number(form.get("target-distance"));
		const input = String(form.get("target-time") ?? "").trim();
		const finish = parseFinish(input);
		if ((distance || input) && (!distance || finish === null)) {
			setInvalid("Choose a target distance and enter a valid finish time.");
			return;
		}
		if (!anchor && !actuals.length && !distance) {
			setInvalid("Choose a reference anchor, an actual result or a target.");
			return;
		}
		setInvalid("");
		setSelection({
			anchor,
			actuals,
			target:
				distance && finish !== null
					? { distance_mm: distance * 1000, finish_ms: finish }
					: null,
		});
	}

	return (
		<section className={styles.panel} aria-labelledby="comparison-title">
			<h2 id="comparison-title" className="text-lg font-semibold">
				Reference comparison
			</h2>
			<p className={styles.secondary}>
				Compare chosen performances against a fixed mathematical reference.
				Review course and conditions before choosing comparable efforts. The
				target applies to this comparison only.
			</p>
			<form className="mt-4 space-y-4" onSubmit={submit}>
				<label className={styles.input}>
					Reference anchor
					<select name="anchor" className={field}>
						<option value="">None</option>
						{eligible.map((result) => (
							<option key={result.result_id} value={result.result_id}>
								{resultLabel(result)}
							</option>
						))}
					</select>
				</label>
				<p className={styles.secondary}>
					Select one race or trial as the reference anchor to calculate
					equivalent times at all six distances.
				</p>
				<fieldset
					className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2"
					aria-describedby="actual-distance-hint"
				>
					<legend className="mb-2 text-sm font-medium">Actual results</legend>
					<p
						id="actual-distance-hint"
						className={`sm:col-span-2 ${styles.secondary}`}
					>
						Actual results must match the ladder distance exactly. For a half
						marathon use 21,097.5 m, and for a marathon use 42,195 m.
					</p>
					{LADDER.map((distance) => (
						<label className={styles.input} key={distance}>
							Actual {distanceName(distance)}
							<select name={String(distance)} className={field}>
								<option value="">None</option>
								{eligible
									.filter((result) => result.distance_mm === distance * 1000)
									.map((result) => (
										<option key={result.result_id} value={result.result_id}>
											{resultLabel(result)}
										</option>
									))}
							</select>
						</label>
					))}
				</fieldset>
				<fieldset className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
					<legend className="mb-2 text-sm font-medium">Target</legend>
					<label className={styles.input}>
						Target distance
						<select name="target-distance" className={field}>
							<option value="">None</option>
							{LADDER.map((distance) => (
								<option key={distance} value={distance}>
									{distanceName(distance)}
								</option>
							))}
						</select>
					</label>
					<label className={styles.input}>
						Target finish time
						<input name="target-time" className={field} placeholder="3:00:00" />
					</label>
				</fieldset>
				{invalid && (
					<p role="alert" className="text-sm">
						{invalid}
					</p>
				)}
				<button className={action} type="submit">
					Calculate comparison
				</button>
			</form>
			{selection && report.phase === "loading" && (
				<p role="status">Calculating comparison…</p>
			)}
			{report.phase === "failed" && (
				<p role="alert">
					Couldn’t calculate the comparison. Review your selections and try
					again.
				</p>
			)}
			{report.phase === "ready" && report.data && (
				<ComparisonReport data={report.data} />
			)}
		</section>
	);
}
