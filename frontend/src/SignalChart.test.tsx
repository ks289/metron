// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { SignalChart } from "@/SignalChart";

afterEach(cleanup);

test("labels an aggregated point as a window median", () => {
	const points = [{ seq: 0, elapsed_s: 6, segment: 0, value: 150 }];
	render(
		<SignalChart
			data={{
				points,
				smoothed_points: points,
				smoothing_window_s: 15,
				start_s: 0,
				end_s: 14,
				examined: 15,
				available: 15,
				sampled: false,
				more: false,
				unit: "bpm",
			}}
			title="Heart rate"
			unit="bpm"
			windowSeconds={15}
			format={String}
		/>,
	);
	const control = screen.getByRole("slider");
	fireEvent.keyDown(control, { key: "Home" });
	expect(control.getAttribute("aria-valuetext")).toBe(
		"0:06 elapsed, 150 bpm, 15-second median",
	);
	expect(screen.getByText("15-second median")).toBeDefined();
});

test.each([
	{ windowSeconds: 15, unit: "bpm", title: "Heart rate", bridges: true },
	{ windowSeconds: null, unit: "bpm", title: "Heart rate", bridges: false },
	{ windowSeconds: 15, unit: "min/km", title: "Pace", bridges: false },
] as const)(
	"draws eligible dashed estimates for $title ($windowSeconds)",
	({ windowSeconds, unit, title, bridges }) => {
		const points = [
			{ seq: 0, elapsed_s: 10, segment: 0, value: 150 },
			{ seq: 1, elapsed_s: 30, segment: 1, value: 110 },
			{ seq: 2, elapsed_s: 36, segment: 1, value: 120 },
			{ seq: 3, elapsed_s: 32, segment: 2, value: 125 },
		];
		render(
			<SignalChart
				data={{
					points,
					smoothed_points: points,
					smoothing_window_s: windowSeconds,
					start_s: 0,
					end_s: 40,
					examined: 4,
					available: 4,
					sampled: false,
					more: false,
					unit,
				}}
				title={title}
				unit={unit}
				windowSeconds={windowSeconds}
				format={String}
			/>,
		);
		const svg = screen.getByRole("img");
		const dashed = svg.querySelectorAll('line[stroke-dasharray="6 5"]');
		expect(dashed).toHaveLength(bridges ? 1 : 0);
		const control = screen.getByRole("slider");
		fireEvent.keyDown(control, { key: "Home" });
		fireEvent.keyDown(control, { key: "ArrowRight" });
		expect(control.getAttribute("aria-valuetext")).toBe(
			bridges
				? "0:20 elapsed, 130 bpm, Estimated across gap · no recorded reading"
				: `0:30 elapsed, 110 ${unit}${windowSeconds ? ", 15-second median" : ""}`,
		);
		expect(
			screen.queryByText("Estimated across gap · no recorded reading"),
		).toEqual(bridges ? expect.anything() : null);
		if (bridges) {
			vi.spyOn(svg, "getBoundingClientRect").mockReturnValue({
				left: 0,
				width: 800,
				right: 800,
				top: 0,
				bottom: 170,
				height: 170,
				x: 0,
				y: 0,
				toJSON: () => null,
			});
			fireEvent(
				svg,
				Object.assign(
					new MouseEvent("pointermove", { bubbles: true, clientX: 302.5 }),
					{ pointerType: "mouse" },
				),
			);
			expect(control.getAttribute("aria-valuetext")).toBe(
				"0:15 elapsed, 140 bpm, Estimated across gap · no recorded reading",
			);
			vi.restoreAllMocks();
		}
	},
);
