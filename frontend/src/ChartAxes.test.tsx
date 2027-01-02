// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import {
	ChartAxes,
	dateTicks,
	TimeAxis,
	ticks,
	valueAxis,
	valueTicks,
} from "@/ChartAxes";
import { duration } from "@/format";

afterEach(cleanup);
test.each([
	{
		name: "signed progress",
		min: -4.9,
		max: 6.8,
		options: { includeZero: true },
		values: [-5, -2.5, 0, 2.5, 5, 7.5],
	},
	{
		name: "zero-based totals",
		min: 0,
		max: 87,
		options: {},
		values: [0, 20, 40, 60, 80, 100],
	},
	{
		name: "pace in seconds",
		min: 251,
		max: 329,
		options: { timeUnit: 1 as const },
		values: [240, 270, 300, 330],
	},
	{
		name: "race times in milliseconds",
		min: 239_200,
		max: 252_500,
		options: { timeUnit: 1000 as const },
		values: [235_000, 240_000, 245_000, 250_000, 255_000],
	},
	{
		name: "flat heart rate",
		min: 146,
		max: 146,
		options: { minimumStep: 1 },
		values: [146],
	},
])(
	"uses regular values on the $name scale",
	({ min, max, options, values }) => {
		const axis = valueAxis(min, max, options);
		expect(axis.values).toEqual(values);
		expect(axis.min).toBe(values[0]);
		expect(axis.max).toBe(values.at(-1));
	},
);

test("aligns a single zero tick with the baseline for signed progress", () => {
	const axis = valueAxis(-0.4, 5.6, { includeZero: true });
	const top = (n: number) => (100 * (axis.max - n)) / (axis.max - axis.min);
	render(
		<ChartAxes
			xLabel="Date"
			yLabel="Change (%)"
			xTicks={[]}
			yTicks={valueTicks(axis, top, String)}
		>
			<div />
		</ChartAxes>,
	);
	expect(screen.getByText("0").parentElement?.style.top).toBe("75%");
});

test("flat reference has one labelled tick aligned with the trace", () => {
	render(
		<ChartAxes
			xLabel="Evidence date"
			yLabel="Finish time"
			xTicks={dateTicks(Date.parse("2026-12-31"), 0, 5)}
			yTicks={ticks(308, 308, () => 50, duration)}
		>
			<div />
		</ChartAxes>,
	);
	expect(screen.getByText("5:08").parentElement?.style.top).toBe("50%");
	expect(screen.getByText("2026-12-31").parentElement?.style.left).toBe("50%");
});
test.each([
	[1, ["2026-12-31", "2027-01-01"]],
	[2, ["2026-12-31", "2027-01-01", "2027-01-02"]],
] as const)(
	"UTC date scale spans %i days without repeating labels",
	(days, expected) => {
		const marks = dateTicks(Date.parse("2026-12-31"), 86400000 * days, 5);
		expect(marks.map((m) => m.label)).toEqual(expected);
		expect(marks.map((m) => m.at)).toEqual(days === 1 ? [5, 95] : [5, 50, 95]);
	},
);

test.each([
	[0, "0:00", "0%"],
	[0.3, "0:00", "50%"],
	[3600, "1:00:00", "100%"],
] as const)(
	"elapsed axis handles %s seconds and rounded labels",
	(end, label, position) => {
		render(<TimeAxis end={end} />);
		expect(screen.getByText(label).parentElement?.style.left).toBe(position);
	},
);
