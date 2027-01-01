// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { BaselineSnapshot, PerformanceResult } from "@/api/explorer";
import { BaselineTracking } from "@/BaselineTracking";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("saves an optional goal and compares a reviewed finish with the frozen baseline", async () => {
	const outcome: PerformanceResult = {
		result_id: "official-result",
		revision: 2,
		event_day: "2099-07-18",
		event_name: "Scheduled 5K",
		saved_at: "2099-07-19T12:00:00Z",
		kind: "race",
		distance_mm: 5000000,
		finish_ms: 1190000,
		timing: "chip",
		other_official_ms: null,
		activity_id: null,
		reference: null,
		notes: null,
		conditions: "Windy",
		execution: null,
		tags: null,
		effort: "Controlled",
		relevance: "Context only",
	};
	const snapshot: BaselineSnapshot = {
		snapshot_id: "sample-snapshot",
		saved_at: "2099-07-10T12:00:00Z",
		saved_day: "2099-07-10",
		event_day: outcome.event_day,
		timezone: "UTC",
		distance_mm: 5000000,
		goal_ms: 1160000,
		method: "race-baselines-v1",
		baselines: [
			{
				kind: "fixed_reference",
				source: {
					...outcome,
					event_day: "2099-06-01",
					event_name: "Earlier 5K",
					effort: "Maximal",
				},
				source_age_days: 39,
				time_s: 1200,
				pace_s_km: 240,
				goal_gap_s: 40,
				goal_gap_s_km: 8,
			},
		],
		comparisons: [],
	};
	const requests: unknown[] = [];
	let saved: BaselineSnapshot | undefined;
	vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
		if (init?.method === "PUT") {
			requests.push(JSON.parse(String(init.body)));
			if (String(input).endsWith("/outcome")) {
				saved = {
					...snapshot,
					comparisons: [
						{
							revision: 1,
							compared_at: outcome.saved_at,
							result: outcome,
							errors: [
								{
									kind: "fixed_reference",
									signed_s: -10,
									absolute_s: 10,
									signed_s_km: -2,
								},
							],
						},
					],
				};
			} else saved = snapshot;
			return Response.json(saved);
		}
		return Response.json({ items: saved ? [saved] : [], next_offset: null });
	});
	render(<BaselineTracking results={[outcome]} />);
	fireEvent.click(screen.getByText("Baseline tracking"));
	await screen.findByText("No baseline comparisons saved.");
	fireEvent.change(screen.getByLabelText("Upcoming race date"), {
		target: { value: outcome.event_day },
	});
	fireEvent.change(screen.getByLabelText("Baseline distance"), {
		target: { value: "5000" },
	});
	fireEvent.change(screen.getByLabelText("Optional goal time"), {
		target: { value: "19:20" },
	});
	fireEvent.click(
		screen.getByRole("button", { name: "Save baseline comparison" }),
	);
	await screen.findByText(/Baseline minus goal · \+40.0 s/);
	expect(requests[0]).toMatchObject({
		event_day: outcome.event_day,
		distance_mm: 5000000,
		goal_ms: 1160000,
	});
	fireEvent.change(screen.getByLabelText("Reviewed race result"), {
		target: { value: outcome.result_id },
	});
	fireEvent.click(screen.getByRole("button", { name: "Compare finish" }));
	const comparison = await screen.findByRole("table", {
		name: "Post-race comparison",
	});
	expect(within(comparison).getByText("-10.0")).toBeDefined();
	expect(screen.getByText(/Controlled · Context only/)).toBeDefined();
	expect(requests[1]).toEqual({
		result_id: outcome.result_id,
		result_revision: 2,
		expected_revision: 0,
	});
});
