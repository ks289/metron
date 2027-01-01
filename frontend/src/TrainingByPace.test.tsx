// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { LADDER } from "@/performanceFormat";
import { TrainingByPace } from "@/TrainingByPace";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("drills into the selected band and clears a temporary goal", async () => {
	const work = {
		faster: 120,
		in_range: 0,
		slower: 0,
		observed_s: 120,
		eligible_s: 120,
		hr_s: 0,
		paired_hr_s: 0,
		faster_m: 500,
		in_range_m: 0,
		slower_m: 0,
	};
	const weeks = Array.from({ length: 12 }, (_, i) => ({
		first: new Date(Date.UTC(2026, 8, 13 + 7 * i)).toISOString().slice(0, 10),
		work,
		long_run_s: 0,
		sessions: 0,
	}));
	const row = (distance_m: number) => ({
		distance_m,
		work,
		background: work,
		weeks,
		previous_work: null,
		sessions: [],
	});
	const requests = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (input) => {
			const url = new URL(String(input), "http://127.0.0.1");
			return Response.json({
				first: weeks[0].first,
				through: "2026-12-05",
				version: "preparation-v1",
				rows: LADDER.map(row),
				distance: row(Number(url.searchParams.get("distance"))),
				races: [],
				conversion: null,
			});
		});
	render(<TrainingByPace day="2026-12-05" />);
	const table = await screen.findByRole("table", { name: "Pace band totals" });
	fireEvent.click(within(table).getByRole("button", { name: /^5 km Faster/ }));
	await screen.findByRole("heading", { name: "5 km · Faster" });
	fireEvent.click(
		screen.getByRole("button", { name: /Week beginning 2026-09-13/ }),
	);
	expect(
		screen.getByText(/Week beginning 2026-09-13 · Select a session/),
	).toBeDefined();
	fireEvent.change(screen.getByLabelText("Goal time for 5 km"), {
		target: { value: "0:20:00" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Compare goal" }));
	await screen.findByRole("table", { name: "Pace band totals" });
	expect(String(requests.mock.calls.at(-1)?.[0])).toContain("goal_ms=1200000");
	fireEvent.click(screen.getByRole("button", { name: "Clear goal" }));
	await screen.findByRole("table", { name: "Pace band totals" });
	expect(String(requests.mock.calls.at(-1)?.[0])).not.toContain("goal_ms");
});
