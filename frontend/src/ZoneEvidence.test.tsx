// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "@/App";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

test("shows the shared ranges and confirms a race link only on explicit action", async () => {
	history.replaceState(null, "", "/training/zones/suggestions");
	const recording = {
		id: "fixture-recording",
		selection: 2,
		processing_id: "processing",
		day: "2026-01-07",
		title: "Synthetic race recording",
		indoor: false,
		distance_m: 21150,
		elapsed_s: 5076,
		timer_s: 5070,
		avg_hr_bpm: 166,
	};
	let linked = false;
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (url, init) => {
			if (init?.method === "POST") {
				linked = true;
				return Response.json({
					result_id: "fixture-race",
					revision: 2,
					saved_at: "2026-01-07Z",
					event_day: "2026-01-07",
					event_name: "Synthetic half",
					kind: "race",
					distance_mm: 21097500,
					finish_ms: 5070000,
					timing: "chip",
					other_official_ms: null,
					activity_id: recording.id,
					reference: null,
					conditions: null,
					notes: null,
				});
			}
			if (String(url).includes("/zones/preview")) {
				const boundary = {
					method: "faster_steady_training_band",
					range: [288, 298],
					centre: 293,
					stats: null,
					examples: [],
					note: "Trial pace band",
				};
				const axis = {
					status: "partial",
					approved: null,
					lt1: null,
					lt2: null,
					observed_seconds: 0,
					distribution: null,
				};
				return Response.json({
					method: "provisional-zones-v1",
					half_life_days: 120,
					history_first: "2025-11-01",
					as_of: "2026-01-07",
					period_first: "2026-01-05",
					examined: 10,
					steady_recordings: 6,
					undated: 0,
					excluded: {},
					active_seconds: 0,
					races: [],
					cached: true,
					calculated_at: "2026-01-07T00:00:00Z",
					pace: { ...axis, lt1: boundary },
					hr: axis,
				});
			}
			return Response.json({
				method: "starting-zone-evidence-v1",
				first: "2025-11-01",
				as_of: "2026-01-07",
				examined: 1,
				qualifying: 1,
				excluded: {},
				races: [
					{
						id: "fixture-race",
						revision: linked ? 2 : 1,
						name: "Synthetic half",
						day: "2026-01-07",
						distance_m: 21097.5,
						finish_s: 5070,
						pace_s_km: 240.31,
						timing: "chip",
						linked: linked ? recording : null,
						candidates: linked ? [] : [recording],
					},
				],
				boundaries: [
					{
						threshold: "LT1",
						axis: "pace",
						reason: "no_verified_staged_assessment",
						range: null,
					},
				],
				observations: [
					{
						recording,
						purpose: null,
						window: {
							start_at: "2026-01-07T12:00:00Z",
							seconds: 1200,
							pace_s_km: 300,
							hr_bpm: 145,
							hr_covered_s: 1199,
							altitude_span_m: null,
							half_speed_difference: 0.02,
						},
					},
				],
			});
		});
	render(<App />);
	await screen.findByText(/Unconfirmed Garmin candidate/);
	expect(await screen.findByText(/4:48–4:58/)).toBeDefined();
	expect(screen.getByText(/Saved preview/)).toBeDefined();
	expect(screen.queryByText(/No threshold values are ready/)).toBeNull();
	expect(screen.getByText("19:59 of 20:00")).toBeDefined();
	expect(fetch.mock.calls.some(([, init]) => init?.method === "POST")).toBe(
		false,
	);
	fireEvent.click(
		screen.getByRole("button", { name: "Confirm recording link" }),
	);
	await screen.findByText(/Linked Garmin recording/);
	const posted = fetch.mock.calls.find(([, init]) => init?.method === "POST");
	expect(String(posted?.[0])).toContain("/fixture-race/confirm-recording");
	expect(JSON.parse(String(posted?.[1]?.body))).toEqual({
		activity_id: recording.id,
		selection: 2,
		expected_revision: 1,
	});
});
