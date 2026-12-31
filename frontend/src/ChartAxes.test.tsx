// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { ChartAxes, dateTicks, TimeAxis, ticks } from "@/ChartAxes";
import { duration } from "@/format";

afterEach(cleanup);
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
