import { useCallback, useId, useState } from "react";
import { action, cell, field, table } from "@/App.styles";
import {
	getTrainingTrends,
	type PeriodMethod,
	type TrendMetric,
	type TrendPoint,
} from "@/api/explorer";
import { ChartAxes, ticks } from "@/ChartAxes";
import { distance, duration } from "@/format";
import * as styles from "@/TrainingTrends.styles";
import { periodEnd } from "@/trainingCalendar";
import { useRequest } from "@/useRequest";

const labels: Record<TrendMetric, string> = {
	distance: "Distance",
	timer: "Timer time",
	rpe: "RPE load",
	trimp: "TRIMP",
};
const numeric = (value: number | null) =>
	value === null
		? "Unavailable"
		: value.toLocaleString(undefined, { maximumFractionDigits: 2 });
const amount = (value: number | null, metric: TrendMetric) =>
	metric === "distance"
		? distance(value)
		: metric === "timer"
			? duration(value)
			: numeric(value);
const range = (p: TrendPoint) => `${p.first} to ${p.through}`;
const coverage = (p: TrendPoint) =>
	`${p.value === null ? "Unavailable" : p.partial ? "Known subtotal" : "Complete"} · ${p.complete_days}/${p.days} complete days`;

function RollingPlot({
	points,
	scale,
	active,
	select,
}: {
	points: TrendPoint[];
	scale: number;
	active: TrendPoint;
	select: (day: string) => void;
}) {
	const gradient = useId();
	const baseline = 164;
	const x = (i: number) => 10 + (780 * i) / Math.max(1, points.length - 1);
	const y = (value: number) => baseline - (152 * value) / scale;
	const segments: Array<Array<[number, number]>> = [];
	let segment: Array<[number, number]> | undefined;
	points.forEach((point, i) => {
		if (point.value === null || point.partial) {
			segment = undefined;
			return;
		}
		if (!segment) {
			segment = [];
			segments.push(segment);
		}
		segment.push([x(i), y(point.value)]);
	});
	const selected = points.indexOf(active);
	return (
		<svg
			viewBox="0 0 800 172"
			preserveAspectRatio="none"
			className={styles.rolling}
			role="img"
			aria-label="Trailing totals. Hollow markers indicate partial data and gaps indicate unavailable totals."
			onPointerMove={(event) => {
				const bounds = event.currentTarget.getBoundingClientRect();
				const plotX = ((event.clientX - bounds.left) / bounds.width) * 800;
				const index = Math.round(((plotX - 10) / 780) * (points.length - 1));
				select(points[Math.max(0, Math.min(index, points.length - 1))].last);
			}}
		>
			<defs>
				<linearGradient id={gradient} x2="0" y2="1">
					<stop offset="0%" className={styles.areaTop} />
					<stop offset="100%" className={styles.areaBottom} />
				</linearGradient>
			</defs>
			{segments.map((steps) => {
				const [firstX] = steps[0];
				const line = `M${steps.map((step) => step.join(",")).join(" L")}`;
				return (
					<g key={firstX}>
						<path
							d={`${line} V${baseline} H${firstX} Z`}
							fill={`url(#${gradient})`}
						/>
						<path
							d={line}
							fill="none"
							className="stroke-accent"
							strokeWidth={2}
							vectorEffect="non-scaling-stroke"
						/>
					</g>
				);
			})}
			<line
				x1={x(selected)}
				x2={x(selected)}
				y1={4}
				y2={baseline}
				className="stroke-accent/50"
				strokeDasharray="4 3"
			/>
			{points.map((p, i) =>
				p.value === null ||
				(!p.partial &&
					p !== active &&
					points.length > 1 &&
					[points[i - 1], points[i + 1]].some(
						(neighbor) =>
							neighbor && neighbor.value !== null && !neighbor.partial,
					)) ? null : (
					<circle
						key={p.last}
						cx={x(i)}
						cy={y(p.value)}
						r={p === active ? 5 : 2.5}
						className={
							p.partial
								? "fill-white stroke-accent"
								: "fill-accent stroke-white"
						}
						strokeWidth={p === active ? 2 : 1}
					/>
				),
			)}
		</svg>
	);
}

function niceScale(max: number) {
	const magnitude = 10 ** Math.floor(Math.log10(max));
	const multiple = [1, 2, 2.5, 5, 10].find((step) => step * magnitude >= max);
	return (multiple ?? 10) * magnitude;
}

function axisValue(value: number, metric: TrendMetric, scale: number) {
	if (metric === "distance")
		return scale < 1000 ? `${numeric(value)} m` : `${numeric(value / 1000)} km`;
	if (metric === "timer")
		return scale < 3600
			? `${numeric(value / 60)} min`
			: `${numeric(value / 3600)} h`;
	return numeric(value);
}

type TrendView = {
	mode: "calendar" | "rolling";
	metric: TrendMetric;
	width: string;
};

function trendView(query: URLSearchParams): TrendView {
	const metric = query.get("measure");
	const width = query.get("window");
	return {
		mode: query.get("view") === "rolling" ? "rolling" : "calendar",
		metric:
			metric === "timer" || metric === "rpe" || metric === "trimp"
				? metric
				: "distance",
		width: width === "28" || width === "90" ? width : "7",
	};
}

function setTrendQuery(query: URLSearchParams, view: TrendView) {
	query.set("view", view.mode);
	query.set("measure", view.metric);
	query.set("window", view.width);
}

export function TrainingTrends({
	method,
	asOf,
	timezone,
	openPeriod,
}: {
	method: PeriodMethod;
	asOf: string;
	timezone: string;
	openPeriod: (day: string) => void;
}) {
	const [view, setView] = useState(() =>
		trendView(new URLSearchParams(location.search)),
	);
	const { mode, metric, width } = view;
	const [selection, select] = useState(
		() => new URLSearchParams(location.search).get("point") ?? "",
	);
	function changeView(change: Partial<TrendView>) {
		const next = { ...view, ...change };
		const query = new URLSearchParams(location.search);
		setTrendQuery(query, next);
		query.delete("point");
		history.replaceState(
			null,
			"",
			`${location.pathname}?${query}${location.hash}`,
		);
		setView(next);
	}

	function recordingsHref(point: TrendPoint) {
		const current = new URLSearchParams(location.search);
		const training = new URLSearchParams({
			period: method,
			end: periodEnd(asOf, method),
			zones: current.get("zones") === "period" ? "period" : "current",
			point: point.last,
		});
		setTrendQuery(training, view);
		return `/?${new URLSearchParams({
			first: point.first,
			last: point.through,
			training: training.toString(),
		})}`;
	}
	const response = useRequest(
		useCallback(
			(signal) =>
				getTrainingTrends(
					{ method, as_of: asOf, timezone, mode, metric, width },
					signal,
				),
			[method, asOf, timezone, mode, metric, width],
		),
	);
	const ready = response.phase === "ready" ? response.data : null;
	const points = ready?.points ?? [];
	const active =
		points.find((point) => point.last === selection) ?? points.at(-1);
	const maxValue = Math.max(0, ...points.map((point) => point.value ?? 0));
	const scale = niceScale(
		maxValue || (metric === "distance" ? 1000 : metric === "timer" ? 3600 : 1),
	);
	const details = active
		? [
				active.through !== active.last && `Scheduled end ${active.last}`,
				active.covered_s !== null &&
					`${duration(active.covered_s)} covered${active.timer_s === null ? "" : ` of ${duration(active.timer_s)} recorded timer time`}`,
				active.profiles.length > 0 &&
					`HR profiles ${active.profiles.join(", ")}`,
			]
				.filter(Boolean)
				.join(" · ")
		: "";
	return (
		<section
			id="training-trends"
			className={styles.panel}
			aria-label="Training trends"
		>
			<div className={styles.controls}>
				<h2 className="mr-auto text-xl font-semibold">Trends</h2>
				<label className={styles.fieldLabel}>
					Trend view
					<select
						className={field}
						value={mode}
						onChange={(e) =>
							changeView({
								mode: e.target.value === "rolling" ? "rolling" : "calendar",
							})
						}
					>
						<option value="calendar">Calendar</option>
						<option value="rolling">Rolling</option>
					</select>
				</label>
				{mode === "rolling" && (
					<label className={styles.fieldLabel}>
						Window
						<select
							className={field}
							value={width}
							onChange={(e) => changeView({ width: e.target.value })}
						>
							{["7", "28", "90"].map((days) => (
								<option value={days} key={days}>
									{days} days
								</option>
							))}
						</select>
					</label>
				)}
				<label className={styles.fieldLabel}>
					Trend measure
					<select
						className={field}
						value={metric}
						onChange={(e) =>
							changeView({ metric: e.target.value as TrendMetric })
						}
					>
						{Object.entries(labels).map(([value, label]) => (
							<option key={value} value={value}>
								{label}
							</option>
						))}
					</select>
				</label>
			</div>
			{response.phase === "loading" && <p role="status">Calculating trends…</p>}
			{response.phase === "failed" && (
				<p className={styles.muted}>Training trends unavailable.</p>
			)}
			{ready && active && (
				<>
					<div className={styles.selected}>
						<span className={styles.muted}>
							{labels[metric]} · {range(active)}
						</span>
						<strong className={styles.selectedValue}>
							{amount(active.value, metric)}
						</strong>
						<span className={styles.muted}>{coverage(active)}</span>
					</div>
					{mode === "calendar" && (
						<p className={styles.muted}>
							Select a bar to view activities in that period.
						</p>
					)}
					<div className={styles.chart}>
						<ChartAxes
							yLabel={
								labels[metric] +
								(metric === "rpe" || metric === "trimp" ? " (AU)" : "")
							}
							xLabel={mode === "calendar" ? "Period ending" : "Through date"}
							yTicks={ticks(
								scale,
								0,
								(v) =>
									mode === "calendar"
										? (100 * (12 + 152 * (1 - v / scale))) / 176
										: (100 * (164 - (152 * v) / scale)) / 172,
								(v) => axisValue(v, metric, scale),
							)}
							xTicks={[
								...new Set([
									0,
									Math.floor((points.length - 1) / 2),
									points.length - 1,
								]),
							].map((i) => ({
								at:
									mode === "calendar"
										? (100 * (i + 0.5)) / points.length
										: 1.25 + (97.5 * i) / Math.max(1, points.length - 1),
								label: mode === "calendar" ? points[i].last : points[i].through,
							}))}
						>
							{mode === "calendar" ? (
								<fieldset
									className={styles.bars}
									aria-label={
										method === "week"
											? "Weekly trend bars"
											: "Monthly trend bars"
									}
								>
									{points.map((p) => (
										<a
											key={p.last}
											href={recordingsHref(p)}
											className={styles.bar}
											aria-current={p.last === active.last ? "true" : undefined}
											aria-label={`View activities: ${range(p)}, ${amount(p.value, metric)}, ${coverage(p)}`}
											title={`${range(p)} · ${amount(p.value, metric)} · ${coverage(p)}`}
											onFocus={() => select(p.last)}
											onMouseEnter={() => select(p.last)}
										>
											{p.value === null ? (
												<span className={styles.empty} />
											) : (
												<span
													className={`w-4/5 rounded-t-sm ${p.partial ? styles.partial : styles.solid}`}
													style={{
														height:
															p.value === 0
																? "2px"
																: `${(100 * p.value) / scale}%`,
													}}
												/>
											)}
										</a>
									))}
								</fieldset>
							) : (
								<RollingPlot
									points={points}
									scale={scale}
									active={active}
									select={select}
								/>
							)}
						</ChartAxes>
					</div>
					<div className={styles.legend}>
						<span>
							<i className={styles.legendSolid} /> Complete
						</span>
						<span>
							<i className={styles.legendPartial} /> Partial
						</span>
						<span>
							<i className={styles.legendEmpty} /> Unavailable
						</span>
					</div>
					{mode === "rolling" && (
						<label className={styles.fieldLabel}>
							Window ending
							<select
								className={field}
								value={active.last}
								onChange={(e) => select(e.target.value)}
							>
								{[...points].reverse().map((p) => (
									<option key={p.last} value={p.last}>
										{p.last}
									</option>
								))}
							</select>
						</label>
					)}
					<div className={styles.controls}>
						{details && <p className={styles.muted}>{details}</p>}
						{mode === "calendar" && (
							<button
								className={action}
								type="button"
								onClick={() => openPeriod(active.last)}
							>
								Open Training summary
							</button>
						)}
						{mode === "rolling" && (
							<a className={action} href={recordingsHref(active)}>
								View activities in window
							</a>
						)}
					</div>
					<details>
						<summary className="cursor-pointer">Trend values</summary>
						<div className="max-h-64 overflow-auto">
							<table className={table} aria-label="Trend values">
								<thead>
									<tr>
										{["Period", labels[metric], "Coverage"].map((label) => (
											<th key={label} scope="col" className={cell}>
												{label}
											</th>
										))}
									</tr>
								</thead>
								<tbody>
									{points.map((p) => (
										<tr key={p.last}>
											<th scope="row" className={cell}>
												<a
													className={styles.periodLink}
													href={recordingsHref(p)}
												>
													{range(p)}
												</a>
											</th>
											<td className={cell}>{amount(p.value, metric)}</td>
											<td className={cell}>{coverage(p)}</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					</details>
					{ready.comparison && (
						<div className="rounded-md border border-line p-3">
							<h3 className="font-semibold">
								Last 7 days versus trailing 28 days
							</h3>
							<p className={styles.muted}>
								The 28-day baseline includes the recent seven days. Both windows
								end on the last complete calendar date.
							</p>
							<p className={styles.muted}>
								7-day daily mean · {numeric(ready.comparison.recent_mean)} (
								{range(ready.comparison.recent)})
							</p>
							<p className={styles.muted}>
								28-day daily mean · {numeric(ready.comparison.baseline_mean)} (
								{range(ready.comparison.baseline)})
							</p>
							<p className={styles.muted}>
								7:28 ratio · {numeric(ready.comparison.ratio)}
							</p>
						</div>
					)}
					{ready.weeks.length > 0 && (
						<details>
							<summary className="cursor-pointer">
								Weekly monotony and strain
							</summary>
							<p className={styles.muted}>
								Weeks with missing data, mixed HR profiles or zero daily
								variance have no score.
							</p>
							<table className={table}>
								<thead>
									<tr>
										{["Week", "Monotony", "Strain"].map((label) => (
											<th key={label} className={cell} scope="col">
												{label}
											</th>
										))}
									</tr>
								</thead>
								<tbody>
									{ready.weeks.map((week) => (
										<tr key={week.point.last}>
											<th className={cell} scope="row">
												{week.point.first} to {week.point.last}
											</th>
											<td className={cell}>{numeric(week.monotony)}</td>
											<td className={cell}>{numeric(week.strain)}</td>
										</tr>
									))}
								</tbody>
							</table>
						</details>
					)}
					{metric === "trimp" && points.every((p) => p.value === null) && (
						<a href="#load-hr-setup" className="text-sm text-accent underline">
							Review TRIMP settings and coverage
						</a>
					)}
					<p className={styles.muted}>
						{ready.version} · {ready.input_method} · {ready.timezone}
					</p>
				</>
			)}
		</section>
	);
}
