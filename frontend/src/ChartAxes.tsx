import type { ReactNode } from "react";
import * as styles from "@/ChartAxes.styles";
import { duration } from "@/format";

type Tick = { at: number; label: string };

export function valueAxis(
	low: number,
	high: number,
	{
		includeZero = false,
		minimumStep = 0,
		timeUnit,
	}: {
		includeZero?: boolean;
		minimumStep?: number;
		timeUnit?: 1 | 1000;
	} = {},
) {
	const min = includeZero ? Math.min(0, low) : low;
	const max = includeZero ? Math.max(0, high) : high;
	const target = Math.max((max - min) / 5, minimumStep);
	if (min === max) return { min, max, values: [min] };
	const magnitude = 10 ** Math.floor(Math.log10(target));
	const decimalStep =
		([1, 2, 2.5, 5, 10].find((n) => n * magnitude >= target) ?? 10) * magnitude;
	const timeStep =
		timeUnit &&
		[
			1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400,
			28800, 86400,
		]
			.map((seconds) => seconds * timeUnit)
			.find((step) => step >= target);
	const step = timeStep || decimalStep;
	const first = Math.floor(min / step);
	const last = Math.ceil(max / step);
	const values = Array.from({ length: last - first + 1 }, (_, i) =>
		Number(((first + i) * step).toPrecision(12)),
	);
	return { min: values[0], max: values[values.length - 1], values };
}

export function valueTicks(
	axis: ReturnType<typeof valueAxis>,
	position: (value: number) => number,
	format: (value: number) => string,
) {
	return axis.values.map((value) => ({
		at: position(value),
		label: format(value),
	}));
}

// Reuse the plot's coordinate function so insets and constant series stay aligned.
export function ticks(
	first: number,
	last: number,
	position: (n: number) => number,
	format: (n: number) => string,
): Tick[] {
	const tick = (n: number) => ({ at: position(n), label: format(n) });
	const start = tick(first),
		end = tick(last);
	if (first === last) return [start];
	if (start.label === end.label) return [tick((first + last) / 2)];
	const middle = tick((first + last) / 2);
	return middle.label === start.label || middle.label === end.label
		? [start, end]
		: [start, middle, end];
}

export function dateTicks(first: number, span: number, inset: number) {
	return ticks(
		first,
		first + span,
		(day) => (span ? inset + ((100 - 2 * inset) * (day - first)) / span : 50),
		(day) =>
			new Date(Math.round(day / 86400000) * 86400000)
				.toISOString()
				.slice(0, 10),
	);
}

function Axis({ label, marks }: { label: string; marks: Tick[] }) {
	return (
		<div className={styles.horizontal}>
			<div className={styles.baseline}>
				{marks.map(({ at, label }, i) => (
					<span key={at} style={{ left: `${at}%` }} className="absolute top-0">
						<span className={styles.horizontalTick} aria-hidden="true" />
						<span
							className={`absolute whitespace-nowrap ${at < 15 ? "left-0" : at > 85 ? "right-0" : "left-0 -translate-x-1/2"} ${i > 0 && i < marks.length - 1 ? "hidden @xs:block" : ""}`}
						>
							{label}
						</span>
					</span>
				))}
			</div>
			<div className={styles.title}>{label}</div>
		</div>
	);
}

export const elapsedLabel = (end: number) =>
	end >= 3600 ? "Elapsed time (h:mm:ss)" : "Elapsed time (m:ss)";
export function TimeAxis({ end }: { end: number }) {
	return (
		<Axis
			label={elapsedLabel(end)}
			marks={ticks(0, end, (t) => (end ? (100 * t) / end : 0), duration)}
		/>
	);
}
export function ChartAxes({
	xLabel,
	yLabel,
	xTicks,
	yTicks,
	children,
}: {
	xLabel: string;
	yLabel: string;
	xTicks: Tick[];
	yTicks: Tick[];
	children: ReactNode;
}) {
	return (
		<div className={`py-2 ${styles.axisText}`}>
			<div className={`mb-2 ${styles.title}`}>{yLabel}</div>
			<div className="ml-20">
				<div className={styles.vertical}>
					{yTicks.map(({ at, label }) => (
						<div key={at} style={{ top: `${at}%` }} className={styles.gridline}>
							<span className="absolute right-full -translate-y-1/2 whitespace-nowrap pr-2">
								{label}
							</span>
							<span className={styles.verticalTick} aria-hidden="true" />
						</div>
					))}
					<div className="relative">{children}</div>
				</div>
				<Axis label={xLabel} marks={xTicks} />
			</div>
		</div>
	);
}
