import { type PointerEvent, useId, useMemo, useState } from "react";
import type { Stream } from "@/api/explorer";
import {
	ChartAxes,
	elapsedLabel,
	ticks,
	valueAxis,
	valueTicks,
} from "@/ChartAxes";
import { duration } from "@/format";
import * as styles from "@/SignalChart.styles";

type Point = Stream["points"][number];
const WIDTH = 800;
type Gap = { before: Point; after: Point };
type Reading = { point: Point } | { gap: Gap };

function readings(points: Point[], bridgeGaps: boolean): Reading[] {
	return points.flatMap<Reading>((point, index) => {
		const before = points[index - 1];
		if (
			bridgeGaps &&
			before &&
			before.segment !== point.segment &&
			before.elapsed_s < point.elapsed_s &&
			!points.some(
				(sample) =>
					sample.elapsed_s > before.elapsed_s &&
					sample.elapsed_s < point.elapsed_s,
			)
		) {
			return [{ gap: { before, after: point } }, { point }];
		}
		return [{ point }];
	});
}

function interpolate({ before, after }: Gap, elapsed_s: number) {
	const fraction =
		(elapsed_s - before.elapsed_s) / (after.elapsed_s - before.elapsed_s);
	return {
		elapsed_s,
		value: before.value + fraction * (after.value - before.value),
	};
}

// Within a break, select a point only if the pointer is close enough to its mark.
export function pointAt(
	points: Point[],
	x: (t: number) => number,
	cursor: number,
	tolerance: number,
) {
	let nearest = -1;
	let distance = Infinity;
	let onTrace = false;
	for (const [index, point] of points.entries()) {
		const at = x(point.elapsed_s);
		const delta = Math.abs(at - cursor);
		if (delta < distance) {
			distance = delta;
			nearest = index;
		}
		const previous = points[index - 1];
		if (
			previous?.segment === point.segment &&
			cursor >= x(previous.elapsed_s) &&
			cursor <= at
		) {
			onTrace = true;
		}
	}
	return onTrace || distance <= tolerance ? nearest : -1;
}

export function SignalChart({
	data,
	windowSeconds,
	title,
	unit,
	format,
	ranges = [],
}: {
	data: Stream;
	windowSeconds: number | null;
	title: string;
	unit: string;
	format: (value: number) => string;
	ranges?: { start_s: number; end_s: number }[];
}) {
	const [active, setActive] = useState(-1);
	const [pointerTime, setPointerTime] = useState<number>();
	const select = (index: number, time?: number) => {
		setPointerTime(time);
		setActive(index);
	};
	const instructions = useId();
	const { points } = data;
	const values = points.map((p) => p.value);
	const axis = valueAxis(Math.min(...values), Math.max(...values), {
		minimumStep: 1,
		timeUnit: unit === "min/km" ? 1 : undefined,
	});
	const { min: lo, max: hi } = axis;
	const x = (t: number) =>
		10 + (780 * (t - data.start_s)) / (data.end_s - data.start_s || 1);
	const y = (v: number) =>
		155 - (hi === lo ? 70 : (135 * (v - lo)) / (hi - lo));
	const path = points
		.map(
			(point, i) =>
				`${points[i - 1]?.segment === point.segment ? "L" : "M"}${x(point.elapsed_s)},${y(point.value)}`,
		)
		.join(" ");
	const bridgeGaps = windowSeconds !== null && unit === "bpm";
	const entries = useMemo(
		() => readings(points, bridgeGaps),
		[points, bridgeGaps],
	);
	const gaps = entries.flatMap((entry) => ("gap" in entry ? [entry.gap] : []));
	const entry = entries[active];
	const estimate = entry && "gap" in entry ? entry.gap : undefined;
	const selected = estimate
		? interpolate(
				estimate,
				pointerTime ??
					(estimate.before.elapsed_s + estimate.after.elapsed_s) / 2,
			)
		: entry && "point" in entry
			? entry.point
			: undefined;
	const aggregate = estimate
		? "Estimated across gap · no recorded reading"
		: windowSeconds
			? `${windowSeconds}-second median`
			: "";
	const valueText = selected
		? `${duration(selected.elapsed_s)} elapsed, ${format(selected.value)} ${unit}${aggregate ? `, ${aggregate}` : ""}`
		: "No sample selected";

	function selectAt(event: PointerEvent<SVGSVGElement>) {
		const rect = event.currentTarget.getBoundingClientRect();
		if (rect.width <= 0) return;
		const cursor = ((event.clientX - rect.left) * WIDTH) / rect.width;
		const pointIndex = pointAt(points, x, cursor, (8 * WIDTH) / rect.width);
		if (pointIndex >= 0) {
			select(
				entries.findIndex(
					(entry) => "point" in entry && entry.point === points[pointIndex],
				),
			);
			return;
		}
		const time =
			data.start_s + ((cursor - 10) * (data.end_s - data.start_s)) / 780;
		const gapIndex = entries.findIndex(
			(entry) =>
				"gap" in entry &&
				time > entry.gap.before.elapsed_s &&
				time < entry.gap.after.elapsed_s,
		);
		select(gapIndex, time);
	}

	return (
		<div className="my-2 rounded-md bg-panel px-2">
			<ChartAxes
				xLabel={elapsedLabel(data.end_s)}
				xTicks={ticks(
					data.start_s,
					data.end_s,
					(t) => (100 * x(t)) / WIDTH,
					duration,
				)}
				yLabel={`${title} (${unit})`}
				yTicks={valueTicks(axis, (v) => (100 * y(v)) / 170, format)}
			>
				<div className={styles.chart}>
					<div
						className="pointer-events-none absolute inset-0 rounded-md"
						role="slider"
						tabIndex={0}
						aria-label={`Inspect ${title.toLowerCase()} samples`}
						aria-describedby={instructions}
						aria-valuemin={1}
						aria-valuemax={entries.length}
						aria-valuenow={Math.max(1, active + 1)}
						aria-valuetext={valueText}
						onBlur={() => select(-1)}
						onKeyDown={(event) => {
							const last = entries.length - 1;
							const next = {
								ArrowRight: Math.min(active + 1, last),
								ArrowUp: Math.min(active + 1, last),
								ArrowLeft: Math.max(active - 1, 0),
								ArrowDown: Math.max(active - 1, 0),
								Home: 0,
								End: last,
								Escape: -1,
							}[event.key];
							if (next === undefined) return;
							event.preventDefault();
							select(next);
						}}
					></div>
					<span className="sr-only" id={instructions}>
						Use arrow keys to inspect plotted samples. Home and End jump to the
						first and last samples. Escape dismisses the label.
						{gaps.length > 0 &&
							" Dashed sections are estimated. Arrow keys also inspect their midpoints."}
					</span>
					<svg
						viewBox="0 0 800 170"
						className="block min-h-36 w-full rounded-md"
						preserveAspectRatio="none"
						role="img"
						aria-label={`${title} by elapsed time. ${gaps.length ? "Dashed sections are estimated across pauses or missing data." : "Gaps indicate discontinuous or missing values."}`}
						onPointerMove={(event) => {
							if (event.pointerType !== "touch") selectAt(event);
						}}
						onPointerUp={(event) => {
							if (event.pointerType === "touch") selectAt(event);
						}}
						onPointerLeave={(event) => {
							if (event.pointerType !== "touch") select(-1);
						}}
					>
						{ranges.map(({ start_s, end_s }) => {
							const first = Math.max(start_s, data.start_s);
							const last = Math.min(end_s, data.end_s);
							return first < last ? (
								<rect
									key={`${start_s}-${end_s}`}
									x={x(first)}
									y={10}
									width={x(last) - x(first)}
									height={145}
									className="fill-accent/15"
								/>
							) : null;
						})}
						<title>{title} by elapsed time</title>
						<path d={path} stroke="currentColor" strokeWidth="2" fill="none" />
						{gaps.map(({ before, after }) => (
							<line
								key={after.seq}
								x1={x(before.elapsed_s)}
								y1={y(before.value)}
								x2={x(after.elapsed_s)}
								y2={y(after.value)}
								stroke="currentColor"
								strokeWidth="2"
								strokeDasharray="6 5"
								opacity={0.65}
							>
								<title>Estimated across pause or gap</title>
							</line>
						))}
						{points
							.filter(
								(p, i) =>
									points[i - 1]?.segment !== p.segment &&
									points[i + 1]?.segment !== p.segment,
							)
							.map((p) => (
								<circle
									key={p.seq}
									cx={x(p.elapsed_s)}
									cy={y(p.value)}
									r="2.5"
									fill="currentColor"
								/>
							))}
						{selected && (
							<g>
								<line
									x1={x(selected.elapsed_s)}
									x2={x(selected.elapsed_s)}
									y1="8"
									y2="160"
									stroke="currentColor"
									strokeDasharray="5 5"
								/>
								<circle
									cx={x(selected.elapsed_s)}
									cy={y(selected.value)}
									r="5"
									fill="currentColor"
									stroke="white"
									strokeWidth="2"
								/>
							</g>
						)}
					</svg>
					{selected && (
						<div
							aria-hidden="true"
							className={`${styles.tooltip} ${x(selected.elapsed_s) > WIDTH / 2 ? "left-2" : "right-2"}`}
						>
							<span className="font-medium">
								{format(selected.value)} {unit}
							</span>
							{aggregate && (
								<span className="block text-muted">{aggregate}</span>
							)}
							<span className="ml-2 tabular-nums text-muted">
								{duration(selected.elapsed_s)} elapsed
							</span>
						</div>
					)}
				</div>
			</ChartAxes>
		</div>
	);
}
