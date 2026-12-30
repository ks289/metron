// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { SimilarWorkouts } from "@/SimilarWorkouts";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("loads close comparisons and discloses why another differs", async () => {
	const workout = {
		id: "earlier",
		day: "2026-11-01",
		title: "Prior 5 × 1 km",
		prescription: {
			shape: "repeats",
			environment: "treadmill",
			pace_basis: "fit_lap",
			work: [1000, 1000, 1000, 1000, 1000],
			work_unit: "metres",
			recovery: [90, 90, 90, 90],
			recovery_type: "moving",
		},
		execution: {
			work_s: 1200,
			work_m: 5000,
			pace_s_km: 240,
			hr: 155,
			hr_s: 1200,
			rpe: 7,
			rep_spread_s_km: 5,
		},
	};
	const match = {
		workout,
		differences: [],
		review_key: "sample",
		review: null,
		pace_delta: -5,
		matched_reps: null,
	};
	const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
		Response.json({
			version: "v1",
			anchor: { ...workout, id: "recent" },
			close: [match],
			excluded: [],
			pace_trend: null,
			work_trend: null,
			rpe_trend: null,
			qualified: [
				{
					...match,
					review_key: "qualified",
					pace_delta: null,
					differences: ["different_recovery_duration"],
				},
			],
		}),
	);
	render(<SimilarWorkouts id="recent" />);
	const trigger = screen.getByText("Compare similar workouts");
	const details = trigger.closest("details");
	if (!details) throw new Error("Missing comparison disclosure");
	details.open = true;
	fireEvent(details, new Event("toggle"));
	expect(await screen.findByText(/5 s\/km faster/)).toBeDefined();
	expect(fetch.mock.calls[0][0]).toContain("similar-workouts?weeks=12");
	const qualified = screen
		.getByText("Other comparisons (1)")
		.closest("details");
	expect(qualified?.open).toBe(false);
	fireEvent.click(screen.getByText("Other comparisons (1)"));
	expect(screen.getByText("Different recovery duration")).toBeDefined();
});
