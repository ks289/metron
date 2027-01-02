// @vitest-environment jsdom
import {
	cleanup,
	fireEvent,
	render,
	screen,
	within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import AerobicEfficiency from "@/AerobicEfficiency";
import { bestFit } from "@/AerobicPlots";
import { AerobicProgress } from "@/AerobicProgress";

afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

test("selects a steady run and opens paired durability evidence", async () => {
	const window = {
		first: 900,
		end: 2100,
		paired_s: 1200,
		pace_s_km: 300,
		hr: 145,
		moving_pace_s_km: 300,
	};
	const point = {
		id: "recording",
		session_id: "session",
		day: "2026-12-20",
		title: "Fixture steady",
		environment: "outdoor",
		terrain: "lower_climbing",
		selection: 1,
		window,
		override_revision: null,
	};
	const run = {
		id: "session",
		recording_id: "recording",
		day: point.day,
		title: point.title,
		main_s: 3600,
		late_elapsed_s: 3600,
		preceding_distance_m: 42400,
		environment: "outdoor",
		tags: ["Easy aerobic"],
		terrain: "lower_climbing",
		drift: {
			early: window,
			late: { ...window, first: 2400, end: 3600, hr: 151 },
			percent: 3.9735,
			pace_fade_s_km: 0,
			pace_change_at_similar_hr: null,
			hr_change_at_similar_pace: 6,
			reason: null,
			qualification: null,
		},
	};
	const report = {
		version: "paired-efficiency-v1",
		periods: {
			previous_first: "2026-09-11",
			recent_first: "2026-11-06",
			through: "2026-12-31",
		},
		milestones: [],
		window_s: 1200,
		environment: "outdoor",
		terrain: "lower_climbing",
		axis: "hr",
		recent: [point],
		previous: [],
		bands: [],
		curves: [],
		excluded: {},
		other_terrain: 0,
		runs: [run],
		matches: {},
	};
	vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
		const url = new URL(String(input), "http://127.0.0.1");
		if (url.pathname.endsWith("/trace"))
			return Response.json({
				recording_id: "recording",
				selection: 1,
				windows: [{ first: 900, end: 960, pace: 300, hr: 145 }],
				gaps: [],
				phases: [],
				rpe: 4,
				garmin_note: null,
				note: "Fixture fuelling note",
			});
		if (url.searchParams.get("environment") === "treadmill")
			return Response.json({
				...report,
				environment: "treadmill",
				recent: [],
				runs: [],
			});
		return Response.json(report);
	});
	render(<AerobicEfficiency />);
	fireEvent.click(
		screen.getByRole("button", { name: "Efficiency", pressed: false }),
	);
	fireEvent.click(
		await screen.findByRole("button", { name: /Fixture steady · Recent/ }),
	);
	expect(
		screen
			.getByRole("link", { name: /Fixture steady · Recent/ })
			.getAttribute("href"),
	).toBe("/activities/recording");
	const view = within(screen.getByRole("group", { name: "View" }));
	expect(
		view.getByRole("button", { name: "Efficiency", pressed: true }),
	).toBeDefined();
	fireEvent.click(
		view.getByRole("button", { name: "Durability", pressed: false }),
	);
	expect(
		view.getByRole("button", { name: "Durability", pressed: true }),
	).toBeDefined();
	const windows = await screen.findByRole("table", {
		name: "Early and late durability windows",
	});
	expect(within(windows).getByText("+6.0 bpm")).toBeDefined();
	await screen.findByText(/Fixture fuelling note/);
	fireEvent.change(screen.getByLabelText("Environment"), {
		target: { value: "treadmill" },
	});
	await screen.findByText(/0 long runs in these periods/);
	expect(
		screen.queryByRole("table", { name: "Early and late durability windows" }),
	).toBeNull();
});

test("switches off either progress measure without moving the other or rescaling", () => {
	const dates = {
		previous_first: "2026-09-11",
		recent_first: "2026-11-06",
		through: "2026-12-31",
	};
	const progress = {
		version: "aerobic-progress-v2",
		baseline_last: "2026-11-05",
		rolling_days: 42,
		minimum_runs: 2,
		duration_bands: [
			{ first: 150, end: 180, baseline_count: 2, recent_count: 1 },
		],
		efficiency: {
			band: [130, 140] as [number, number],
			baseline: 3.2,
			baseline_count: 2,
			samples: [
				{
					id: "easy",
					title: "Easy",
					day: "2026-11-12",
					value: 3.36,
					context: 134,
					change: 5,
					distance_m: null,
					avg_hr_bpm: null,
				},
			],
			rolling: [
				{ day: "2026-11-07", count: 2, change: 1 },
				{ day: "2026-11-14", count: 3, change: 2 },
			],
		},
		durability: {
			band: [150, 180] as [number, number],
			baseline: 98,
			baseline_count: 3,
			samples: [
				{
					id: "long",
					title: "Long",
					day: "2026-11-14",
					value: 97.02,
					context: 153,
					change: -1,
					distance_m: 32000,
					avg_hr_bpm: 145,
				},
			],
			rolling: [],
		},
	};
	const onDurationBand = vi.fn();
	const { container } = render(
		<AerobicProgress
			progress={progress}
			periods={dates}
			durationBand=""
			onDurationBand={onDurationBand}
		/>,
	);
	expect(screen.getByText(/Provisional baseline/)).toBeDefined();
	expect(
		container
			.querySelector('path[stroke-dasharray="2 4"][opacity="0.5"]')
			?.getAttribute("d"),
	).toMatch(/L/);
	fireEvent.change(
		screen.getByRole("combobox", { name: "Durability duration" }),
		{ target: { value: "150" } },
	);
	expect(onDurationBand).toHaveBeenCalledWith("150");
	const efficiency = screen.getByRole("checkbox", {
		name: "Efficiency",
		checked: true,
	});
	const durability = screen.getByRole("checkbox", {
		name: "Durability",
		checked: true,
	});
	const link = screen.getByRole("link", { name: /Durability · 2026-11-14/ });
	const top = link.style.top;
	fireEvent.pointerOver(link);
	const tooltip = within(screen.getByRole("tooltip"));
	expect(tooltip.getByText("Date")).toBeDefined();
	expect(tooltip.getByText("32.00 km")).toBeDefined();
	expect(tooltip.getByText("145 bpm")).toBeDefined();
	fireEvent.pointerOut(link);
	expect(screen.queryByRole("tooltip")).toBeNull();
	fireEvent.focus(link);
	expect(screen.getByRole("tooltip")).toBeDefined();
	fireEvent.keyDown(link, { key: "Escape" });
	expect(screen.queryByRole("tooltip")).toBeNull();
	fireEvent.click(efficiency);
	expect(
		screen.queryByRole("link", { name: /Efficiency · 2026-11-12/ }),
	).toBeNull();
	expect(link.style.top).toBe(top);
	expect(screen.getByText("+6%")).toBeDefined();
	expect(screen.getByText("0%")).toBeDefined();
	fireEvent.click(durability);
	expect(screen.getByText("Select a measure to show its runs.")).toBeDefined();
	fireEvent.click(efficiency);
	expect(
		screen.getByRole("link", { name: /Efficiency · 2026-11-12/ }),
	).toBeDefined();
	fireEvent.focus(
		screen.getByRole("link", { name: /Efficiency · 2026-11-12/ }),
	);
	expect(
		within(screen.getByRole("tooltip")).getAllByText("Unavailable"),
	).toHaveLength(2);
});

test.each<{
	name: string;
	points: [number, number][];
	expected: [number, number][];
}>([
	{
		name: "too few observations",
		points: [
			[1, 1],
			[2, 3],
		],
		expected: [],
	},
	{
		name: "no spread on x",
		points: [
			[1, 1],
			[1, 3],
			[1, 4],
		],
		expected: [],
	},
	{
		name: "flat response",
		points: [
			[1, 2],
			[2, 2],
			[4, 2],
		],
		expected: [
			[1, 2],
			[4, 2],
		],
	},
	{
		name: "least squares over observed x",
		points: [
			[3, 4],
			[2, 1],
			[1, 1],
		],
		expected: [
			[1, 0.5],
			[3, 3.5],
		],
	},
])("fits a scatter with $name", ({ points, expected }) => {
	expect(bestFit(points)).toEqual(expected);
});
