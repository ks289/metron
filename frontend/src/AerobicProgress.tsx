import { useId, useState } from "react";
import * as styles from "@/AerobicEfficiency.styles";
import { Plot } from "@/AerobicPlots";
import { field } from "@/App.styles";
import type { AerobicReport } from "@/api/explorer";
import { CalculationInfo } from "@/CalculationInfo";
import { distance, duration, measurement } from "@/format";

type Progress = NonNullable<AerobicReport["progress"]>;
type Measure = "efficiency" | "durability";
type Series = Progress[Measure];
const measures = ["efficiency", "durability"] as const;
const names = { efficiency: "Efficiency", durability: "Durability" };
const dateLabel = new Intl.DateTimeFormat(undefined, {
	day: "numeric",
	month: "short",
	timeZone: "UTC",
});
const fullDate = new Intl.DateTimeFormat(undefined, {
	dateStyle: "medium",
	timeZone: "UTC",
});
const percent = (n: number) => `${n > 0 ? "+" : ""}${Number(n.toFixed(1))}%`;

function describe(measure: Measure, value: number) {
	return measure === "efficiency"
		? `${duration(1000 / value)}/km`
		: `${value.toFixed(1)}% retained`;
}

function trendPath(
	rows: Series["rolling"],
	x: (n: number) => number,
	y: (n: number) => number,
	minimum: number,
	provisional: boolean,
) {
	let path = "";
	let connected = false;
	for (let i = 1; i < rows.length; i++) {
		const before = rows[i - 1];
		const after = rows[i];
		if (
			before.change === null ||
			after.change === null ||
			(Math.min(before.count, after.count) === minimum) !== provisional
		) {
			connected = false;
			continue;
		}
		if (!connected) path += `M${x(Date.parse(before.day))} ${y(before.change)}`;
		path += `L${x(Date.parse(after.day))} ${y(after.change)}`;
		connected = true;
	}
	return path;
}

export function AerobicProgress({
	progress,
	periods,
	durationBand,
	onDurationBand,
}: {
	progress: Progress;
	periods: AerobicReport["periods"];
	durationBand: string;
	onDurationBand: (band: string) => void;
}) {
	const [visible, setVisible] = useState({
		efficiency: true,
		durability: true,
	});
	const [hovered, setHovered] = useState<string>();
	const [focused, setFocused] = useState<string>();
	const tooltipId = useId();
	const first = Date.parse(periods.previous_first);
	const last = Date.parse(periods.through);
	const minimum = progress.minimum_runs;
	const durationOptions = progress.duration_bands;
	// Derive scale from both series before applying the presentation filter.
	const values = measures.flatMap((measure) =>
		[...progress[measure].samples, ...progress[measure].rolling].flatMap(
			({ change }) => (change === null ? [] : [change]),
		),
	);
	const points = measures
		.filter((measure) => visible[measure])
		.flatMap((measure) =>
			progress[measure].samples.flatMap((sample) =>
				sample.change === null
					? []
					: [
							{
								measure,
								sample,
								change: sample.change,
								key: `${measure}-${sample.id}`,
							},
						],
			),
		);
	const active = points.find((point) => point.key === (hovered ?? focused));
	return (
		<section className={styles.panel}>
			<h2 className="font-semibold">
				Aerobic progress over time{" "}
				<CalculationInfo name="Aerobic progress">
					Each measure uses its own median from the same baseline dates. Zero is
					that median. Efficiency compares speed in a fixed heart-rate band.
					Durability compares speed per heartbeat retained in a fixed main-run
					duration band. The baseline and each rolling median need at least{" "}
					{minimum} runs. Lines show the trailing {progress.rolling_days} days.
					A two-run median is provisional. Gaps indicate fewer than {minimum}{" "}
					comparable runs.
				</CalculationInfo>
			</h2>
			<p className={styles.muted}>
				Baseline {periods.previous_first} to {progress.baseline_last}. Above
				zero means higher speed or greater retention than your baseline.
			</p>
			<p className={styles.muted}>
				Dots are individual runs. Lines are {progress.rolling_days}-day medians.{" "}
				Faint dotted segments use two runs.
			</p>
			<fieldset>
				<legend className="sr-only">Measures on chart</legend>
				<div className={styles.legend}>
					{measures.map((measure) => (
						<label
							key={measure}
							className={`inline-flex items-center gap-2 ${styles.progressPalette[measure]}`}
						>
							<input
								type="checkbox"
								className="accent-current"
								checked={visible[measure]}
								onChange={(event) =>
									setVisible({ ...visible, [measure]: event.target.checked })
								}
							/>
							<span
								aria-hidden="true"
								className={`w-5 border-t-2 ${measure === "durability" ? "border-dashed" : ""}`}
							/>
							<span className="font-medium">{names[measure]}</span>
						</label>
					))}
				</div>
			</fieldset>
			{(durationOptions.length > 0 || durationBand) && (
				<label className={`${styles.label} w-fit max-w-full`}>
					Durability duration
					<select
						className={field}
						value={durationBand}
						onChange={(event) => onDurationBand(event.target.value)}
					>
						<option value="">Auto (most baseline runs)</option>
						{durationBand &&
							!durationOptions.some(
								(band) => String(band.first) === durationBand,
							) && (
								<option value={durationBand}>
									{durationBand} min and up · No runs in this band
								</option>
							)}
						{durationOptions.map((band) => (
							<option value={band.first} key={band.first}>
								{band.first}–&lt;{band.end} min · {band.baseline_count}{" "}
								baseline, {band.recent_count} recent
							</option>
						))}
					</select>
				</label>
			)}
			{values.length > 0 ? (
				<Plot
					points={[
						[first, 0],
						[last, 0],
						...values.map((n): [number, number] => [first, n]),
					]}
					includeZero
					xLabel="Run date"
					yLabel="Change from personal baseline (%)"
					formatX={(n) => dateLabel.format(n)}
					formatY={percent}
				>
					{(x, y) => (
						<>
							<svg
								aria-hidden="true"
								className="pointer-events-none absolute size-full"
								viewBox="0 0 100 100"
								preserveAspectRatio="none"
							>
								{measures
									.filter((measure) => visible[measure])
									.flatMap((measure) =>
										[false, true].map((provisional) => (
											<path
												key={`${measure}-${provisional}`}
												className={styles.progressPalette[measure]}
												d={trendPath(
													progress[measure].rolling,
													x,
													y,
													minimum,
													provisional,
												)}
												fill="none"
												stroke="currentColor"
												strokeWidth="2"
												opacity={provisional ? 0.5 : 1}
												strokeDasharray={
													provisional
														? "2 4"
														: measure === "durability"
															? "5 4"
															: undefined
												}
												vectorEffect="non-scaling-stroke"
											/>
										)),
									)}
							</svg>
							{points.map(({ measure, sample, change, key }) => {
								const context =
									measure === "efficiency"
										? `${sample.context.toFixed(1)} bpm`
										: `${sample.context.toFixed(1)} min main timer`;
								const label = `${names[measure]} · ${sample.day} · ${sample.title} · ${describe(measure, sample.value)} · ${context} · ${percent(change)} vs baseline`;
								return (
									<a
										key={key}
										href={`/activities/${encodeURIComponent(sample.id)}`}
										className={`${styles.progressDot} ${styles.progressPalette[measure]}`}
										style={{
											left: `${x(Date.parse(sample.day))}%`,
											top: `${y(change)}%`,
										}}
										aria-describedby={
											active?.key === key ? tooltipId : undefined
										}
										onPointerEnter={() => setHovered(key)}
										onPointerLeave={() => setHovered(undefined)}
										onFocus={() => setFocused(key)}
										onBlur={() => setFocused(undefined)}
										onKeyDown={(event) => {
											if (event.key === "Escape") {
												setHovered(undefined);
												setFocused(undefined);
											}
										}}
									>
										<span className="sr-only">{label}</span>
									</a>
								);
							})}
							{active && (
								<div
									id={tooltipId}
									role="tooltip"
									className={`${styles.progressTooltip} ${x(Date.parse(active.sample.day)) > 50 ? "left-2" : "right-2"}`}
								>
									<p className="font-semibold">{active.sample.title}</p>
									<dl className="grid grid-cols-[auto_1fr] gap-x-3">
										<dt>Date</dt>
										<dd>{fullDate.format(Date.parse(active.sample.day))}</dd>
										<dt>Distance</dt>
										<dd>{distance(active.sample.distance_m ?? null)}</dd>
										<dt>Avg HR (recording)</dt>
										<dd>
											{measurement(active.sample.avg_hr_bpm ?? null, "bpm")}
										</dd>
									</dl>
									<p className={styles.progressPalette[active.measure]}>
										{describe(active.measure, active.sample.value)} ·{" "}
										{percent(active.change)} vs baseline
									</p>
								</div>
							)}
						</>
					)}
				</Plot>
			) : (
				<p className={styles.muted}>
					No measure has enough runs for a baseline in these dates.
				</p>
			)}
			{!visible.efficiency && !visible.durability && (
				<p className={styles.muted}>Select a measure to show its runs.</p>
			)}
			<ul className={styles.muted}>
				{measures
					.filter((measure) => visible[measure])
					.map((measure) => {
						const { band, baseline, baseline_count, samples, rolling } =
							progress[measure];
						if (!band)
							return (
								<li key={measure}>{names[measure]} · No qualifying runs.</li>
							);
						const bandLabel = `${band[0]}–<${band[1]} ${measure === "efficiency" ? "bpm" : "min main timer"}`;
						const recentCount = samples.length - baseline_count;
						const latest = rolling.at(-1);
						return (
							<li key={measure}>
								{names[measure]} · {bandLabel} ·{" "}
								{baseline === null
									? `Baseline unavailable (${baseline_count}/${minimum} runs)`
									: `${baseline_count === minimum ? "Provisional baseline" : "Baseline"} ${describe(measure, baseline)} · ${baseline_count} baseline runs · ${recentCount} recent ${recentCount === 1 ? "run" : "runs"}`}
								{latest && latest.change === null && (
									<>
										{" "}
										· Latest window has {latest.count} of {minimum} runs needed
									</>
								)}
							</li>
						);
					})}
			</ul>
		</section>
	);
}
