// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "@/App";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
	history.replaceState(null, "", "/");
});

test("Training shows provisional distributions and source evidence by default, without saving", async () => {
	history.replaceState(null, "", "/training?end=2026-01-11");
	const evidence = {
		method: "sustained_near_race_pace",
		range: [138, 148],
		centre: 143,
		stats: {
			observations: 4,
			latest: "2026-01-07",
			effective_count: 3.2,
			older_share: 0.25,
			mean: 143,
			quartiles: [138, 143, 148],
		},
		examples: [
			{
				activity_id: "fixture-run",
				selection: 1,
				day: "2026-01-07",
				start_at: "2026-01-07T13:00:00Z",
				seconds: 1200,
				pace_s_km: 300,
				hr_bpm: 141,
				hr_covered_s: 1200,
				indoor: null,
			},
		],
		note: "Observed comparison",
	};
	const pace = { ...evidence, range: [290, 300], centre: 295 };
	const preview = {
		method: "provisional-zones-v1",
		half_life_days: 120,
		history_first: "2025-01-01",
		as_of: "2026-01-10",
		period_first: "2026-01-05",
		examined: 40,
		steady_recordings: 25,
		undated: 0,
		excluded: {},
		active_seconds: 1800,
		races: [],
		pace: {
			status: "provisional",
			approved: null,
			lt1: pace,
			lt2: { ...pace, range: [235, 241], centre: 239 },
			observed_seconds: 1000,
			distribution: {
				seconds: [700, 200, 100],
				sensitivity: [
					[0.65, 0.75],
					[0.15, 0.25],
					[0.08, 0.12],
				],
			},
		},
		hr: {
			status: "partial",
			approved: null,
			lt1: evidence,
			lt2: null,
			observed_seconds: 1500,
			distribution: null,
		},
	};
	const fetch = vi
		.spyOn(globalThis, "fetch")
		.mockImplementation(async (url) => {
			const period = {
				first: "2026-01-05",
				last: "2026-01-11",
				through: "2026-01-11",
				active_seconds: preview.active_seconds,
				pace: preview.pace,
				hr: preview.hr,
			};
			if (String(url).includes("/zones/reanalysis")) {
				return Response.json({
					method: "current-zone-calendar-v1",
					reference: { ...preview, as_of: "2026-02-01" },
					cached: true,
					weeks: [period],
					months: [],
				});
			}
			if (String(url).includes("/zones/preview")) return Response.json(preview);
			return Response.json({
				method: "week",
				version: "calendar-recordings-v1",
				as_of: "2026-01-10",
				timezone: "Europe/London",
				read_at: "2026-01-10Z",
				undated_recordings: 0,
				undated_issues: 0,
				unpublished_operations: 0,
				periods: [],
			});
		});
	render(<App />);
	const table = await screen.findByRole("table", {
		name: "Pace provisional zones",
	});
	expect(within(table).getByText("65.0%–75.0%")).toBeDefined();
	expect(screen.getByText("Partial evidence")).toBeDefined();
	expect(
		screen.getByText(
			/40 recordings reviewed from 2025-01-01 through 2026-02-01/,
		),
	).toBeDefined();
	expect(
		screen.getByText(/Current zones as of 2026-02-01.*through 2026-01-11/),
	).toBeDefined();
	fireEvent.change(screen.getByLabelText("Zone reference"), {
		target: { value: "period" },
	});
	await screen.findByRole("table", { name: "Pace provisional zones" });
	expect(
		screen
			.getByRole("link", { name: "Recording-date zone breakdown" })
			.getAttribute("href"),
	).toBe("/training/intensity?method=week&as_of=2026-01-11");
	expect(
		fetch.mock.calls.some(([url]) => String(url).includes("/zones/preview?")),
	).toBe(true);
	const sources = screen.getAllByText("Source workouts");
	fireEvent.click(sources[0]);
	expect(
		screen.getAllByRole("link", { name: /2026-01-07/ })[0].getAttribute("href"),
	).toBe("/activities/fixture-run");
	expect(fetch.mock.calls.every(([, init]) => !init?.method)).toBe(true);
});
