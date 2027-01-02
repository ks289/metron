import type { ReactNode } from "react";
import * as styles from "@/AerobicEfficiency.styles";
import { ChartAxes, ticks, valueAxis, valueTicks } from "@/ChartAxes";

type Coordinate = [number, number];
type Format = (n: number) => string;
const defaultFormat: Format = (n) => Number(n.toFixed(1)).toString();
const olderFill = 15;

export function bestFit(points: Coordinate[]): Coordinate[] {
	if (points.length < 3) return [];
	const meanX = points.reduce((sum, [x]) => sum + x, 0) / points.length;
	const meanY = points.reduce((sum, [, y]) => sum + y, 0) / points.length;
	let variance = 0;
	let covariance = 0;
	for (const [x, y] of points) {
		variance += (x - meanX) ** 2;
		covariance += (x - meanX) * (y - meanY);
	}
	if (variance === 0) return [];
	const slope = covariance / variance;
	const xs = points.map(([x]) => x);
	return [Math.min(...xs), Math.max(...xs)].map((x) => [
		x,
		meanY + slope * (x - meanX),
	]);
}

function scale(min: number, max: number, reverse: boolean) {
	return (n: number) => {
		if (min === max) return 50;
		const fraction = (n - min) / (max - min);
		return 5 + 90 * (reverse ? 1 - fraction : fraction);
	};
}

export function Plot({
	points,
	xLabel,
	yLabel,
	formatX = defaultFormat,
	formatY = defaultFormat,
	fasterUp = false,
	compact = false,
	includeZero = false,
	children,
}: {
	points: Coordinate[];
	xLabel: string;
	yLabel: string;
	formatX?: Format;
	formatY?: Format;
	fasterUp?: boolean;
	compact?: boolean;
	includeZero?: boolean;
	children: (x: FormatPercent, y: FormatPercent) => ReactNode;
}) {
	const xs = points.map(([x]) => x),
		ys = points.map(([, y]) => y);
	const xMin = Math.min(...xs),
		xMax = Math.max(...xs);
	const axis = valueAxis(Math.min(...ys), Math.max(...ys), {
		includeZero,
		minimumStep: includeZero ? 0.1 : 1,
		timeUnit: fasterUp ? 1 : undefined,
	});
	const x = scale(xMin, xMax, false),
		y = scale(axis.min, axis.max, !fasterUp);
	return (
		<ChartAxes
			xLabel={xLabel}
			yLabel={yLabel}
			xTicks={ticks(xMin, xMax, x, formatX)}
			yTicks={valueTicks(axis, y, formatY)}
		>
			<div className={compact ? styles.trace : styles.chart}>
				{children(x, y)}
			</div>
		</ChartAxes>
	);
}
type FormatPercent = (n: number) => number;

export function Scatter({
	data,
	curves = [],
	dateRange,
	xLabel,
	yLabel,
	formatX,
	formatY,
	fasterUp,
	includeZero,
	selected,
	onSelect,
}: {
	data: { id: string; at: Coordinate; label: string; day: string }[];
	curves?: Coordinate[][];
	dateRange: [string, string];
	xLabel: string;
	yLabel: string;
	formatX?: Format;
	formatY?: Format;
	fasterUp?: boolean;
	includeZero?: boolean;
	selected: string;
	onSelect: (id: string) => void;
}) {
	if (!data.length)
		return <p className={styles.muted}>No eligible observations to plot.</p>;
	const coordinates = data.map((d) => d.at);
	const fit = bestFit(coordinates);
	const [start, end] = dateRange.map((day) => Date.parse(day));
	const fraction = (day: string) =>
		end > start
			? Math.min(1, Math.max(0, (Date.parse(day) - start) / (end - start)))
			: 1;
	return (
		<>
			<Plot
				points={[...coordinates, ...fit]}
				{...{ xLabel, yLabel, formatX, formatY, fasterUp, includeZero }}
			>
				{(x, y) => (
					<>
						{(fit.length > 0 || curves.length > 0) && (
							<svg
								aria-hidden="true"
								viewBox="0 0 100 100"
								preserveAspectRatio="none"
								className="pointer-events-none absolute size-full"
							>
								{fit.length > 0 && (
									<polyline
										className={styles.fitLine}
										fill="none"
										stroke="currentColor"
										strokeWidth={1.5}
										strokeDasharray="2 4"
										strokeLinecap="round"
										vectorEffect="non-scaling-stroke"
										points={fit.map(([a, b]) => `${x(a)},${y(b)}`).join(" ")}
									/>
								)}
								{curves.map((curve, i) => (
									<polyline
										key={i === 0 ? "previous" : "recent"}
										fill="none"
										stroke="var(--color-accent)"
										vectorEffect="non-scaling-stroke"
										strokeDasharray={i === 0 ? "4 3" : undefined}
										points={curve.map(([a, b]) => `${x(a)},${y(b)}`).join(" ")}
									/>
								))}
							</svg>
						)}
						{data.map((point) => (
							<button
								key={point.id}
								type="button"
								aria-label={point.label}
								title={point.label}
								aria-pressed={selected === point.id}
								onClick={() => onSelect(point.id)}
								className={`${styles.dot} ${selected === point.id ? styles.selected : ""}`}
								style={{
									left: `${x(point.at[0])}%`,
									top: `${y(point.at[1])}%`,
									backgroundColor: `color-mix(in srgb, var(--color-accent) ${olderFill + (100 - olderFill) * fraction(point.day)}%, white)`,
								}}
							/>
						))}
					</>
				)}
			</Plot>
			<div className={styles.legend}>
				<div className="flex items-center gap-2">
					<span className="sr-only">Recency across the selected dates</span>
					<span>Older</span>
					<span className={styles.recencyScale} aria-hidden="true" />
					<span>Newer</span>
				</div>
				{fit.length > 0 && (
					<span className="inline-flex items-center gap-2">
						<span className={styles.fitKey} aria-hidden="true" />
						Best fit across plotted runs
					</span>
				)}
				{curves.length > 0 && (
					<span>Validated curves · Previous dashed · Recent solid</span>
				)}
			</div>
		</>
	);
}

export function Signal({
	windows,
	shades,
	label,
	format,
	fasterUp,
}: {
	windows: { first: number; end: number; value: number | null }[];
	shades: { first: number; end: number }[];
	label: string;
	format: Format;
	fasterUp?: boolean;
}) {
	const measured = windows.flatMap((row) =>
		row.value === null ? [] : [row.value],
	);
	if (!measured.length)
		return <p className={styles.muted}>{label} unavailable for this trace.</p>;
	const points: Coordinate[] = [
		[windows[0].first, Math.min(...measured)],
		[windows.at(-1)?.end ?? 0, Math.max(...measured)],
	];
	return (
		<Plot
			points={points}
			xLabel="Recording elapsed time (min)"
			yLabel={label}
			formatX={(v) => defaultFormat(v / 60)}
			formatY={format}
			fasterUp={fasterUp}
			compact
		>
			{(x, y) => {
				let last: number | undefined;
				const path = windows
					.map((row) => {
						if (row.value === null) {
							last = undefined;
							return "";
						}
						const line = last === row.first ? "L" : "M";
						last = row.end;
						return `${line}${x(row.first)} ${y(row.value)}H${x(row.end)}`;
					})
					.join(" ");
				return (
					<svg
						aria-hidden="true"
						viewBox="0 0 100 100"
						preserveAspectRatio="none"
						className="absolute size-full"
					>
						{shades.map((w, i) => (
							<rect
								key={w.first}
								x={x(w.first)}
								y={0}
								width={x(w.end) - x(w.first)}
								height={100}
								fill="var(--color-accent)"
								opacity={i === 0 ? 0.1 : 0.2}
							/>
						))}
						<path
							d={path}
							fill="none"
							stroke="var(--color-accent)"
							strokeWidth={2}
							vectorEffect="non-scaling-stroke"
						/>
					</svg>
				);
			}}
		</Plot>
	);
}
