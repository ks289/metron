// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { LongRuns } from "@/LongRuns";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("filters long runs by composition and includes race context explicitly", async () => {
	const item = {
		id: "sample",
		day: "2026-11-21",
		title: "25 km · Easy long run",
		purpose: "Easy long run",
		environment: "street",
		race: false,
		main_distance_m: 25000,
		main_timer_s: 7200,
		whole_distance_m: 25000,
		whole_timer_s: 7200,
		reasons: ["distance_over_20km"],
		review: null,
		tags: ["Easy aerobic"],
		pace_covered_s: 7200,
		hr_covered_s: 7100,
		rpe_load: 480,
		rpe_complete: true,
		trimp: null,
		trimp_complete: false,
		quality_s: null,
		quality_m: null,
		marathon_s: null,
		late_marathon_s: null,
	};
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (input) => {
			const racers = String(input).includes("include_races=true");
			const items = racers
				? [{ ...item, id: "race", title: "Half marathon", race: true }]
				: [item];
			return Response.json({
				version: "long-run-comparisons-v1",
				as_of: "2026-11-29",
				items,
				total: items.length,
				tags: ["Easy aerobic"],
			});
		});
	render(<LongRuns asOf="2026-11-29" timezone="Europe/London" />);
	const source = await screen.findByRole("link", { name: item.title });
	expect(source.getAttribute("href")).toBe("/activities/sample");
	expect(screen.getByText("Main work over 20 km")).toBeDefined();
	fireEvent.change(screen.getByLabelText("Composition"), {
		target: { value: "Easy aerobic" },
	});
	await screen.findByRole("link", { name: item.title });
	expect(String(fetch.mock.calls.at(-1)?.[0])).toContain("tag=Easy+aerobic");
	fireEvent.click(screen.getByLabelText("Include races and time trials"));
	await screen.findByRole("link", { name: "Half marathon" });
	expect(screen.getByText(/Race or time trial/)).toBeDefined();
});
